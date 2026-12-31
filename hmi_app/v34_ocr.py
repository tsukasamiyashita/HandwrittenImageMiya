"""手書き・スキャンPDF/画像の文字認識（OCR）＆データ化PDF変換機能（完全オフライン: RapidOCR / Windows標準OCR）"""

import copy
import json
import math
import os
import re
import shutil
import subprocess
import tempfile

from PyQt6.QtCore import QBuffer, QIODevice, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QTextCharFormat, QTextFormat
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
)

from hmi_app.constants import FILE_DIALOG_IMAGE_PDF_FILTER
from hmi_app.helpers import _get_pymupdf, _is_qt_alive
from hmi_app.icons import get_svg_icon
from hmi_app.image_io import load_qimage_with_page_count

# Windows 10/11 標準OCRバッチスクリプト（1回のプロセス起動で全ページを連続認識）
_WIN_OCR_BATCH_PS = r"""
param(
    [string]$JobJson,
    [string]$OutJson
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-Op($op, [Type]$resType) {
    $m = $asTaskGeneric.MakeGenericMethod($resType)
    $t = $m.Invoke($null, @($op))
    $t.Wait(-1) | Out-Null
    return $t.Result
}

$jobRaw = [System.IO.File]::ReadAllText($JobJson, [System.Text.Encoding]::UTF8)
$job = $jobRaw | ConvertFrom-Json
$langTag = [string]$job.lang

$engine = $null
if ($langTag) {
    $lang = New-Object Windows.Globalization.Language($langTag)
    if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    }
}
if (-not $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if (-not $engine) {
    throw 'WINDOWS_OCR_ENGINE_UNAVAILABLE'
}

$pagesOut = @()
foreach ($imgPath in $job.images) {
    $file = Await-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync([string]$imgPath)) ([Windows.Storage.StorageFile])
    $stream = Await-Op ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
        $decoder = Await-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bmp = Await-Op ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await-Op ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
        $linesOut = @()
        foreach ($ln in $res.Lines) {
            $wordsOut = @()
            foreach ($wd in $ln.Words) {
                $r = $wd.BoundingRect
                $wordsOut += @{
                    text = [string]$wd.Text
                    x = [double]$r.X
                    y = [double]$r.Y
                    w = [double]$r.Width
                    h = [double]$r.Height
                }
            }
            $linesOut += @{
                text = [string]$ln.Text
                words = $wordsOut
            }
        }
        $pagesOut += @{
            width = [int]$bmp.PixelWidth
            height = [int]$bmp.PixelHeight
            text = [string]$res.Text
            lines = $linesOut
        }
    } finally {
        $stream.Dispose()
    }
}

$payload = @{
    lang = [string]$engine.RecognizerLanguage.LanguageTag
    pages = $pagesOut
}
$jsonOut = $payload | ConvertTo-Json -Depth 8 -Compress
[System.IO.File]::WriteAllText($OutJson, $jsonOut, (New-Object System.Text.UTF8Encoding($false)))
"""

_WIN_OCR_LANGS_PS = r"""
param([string]$OutJson)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$langs = @()
foreach ($l in [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages) {
    $langs += @{ tag = [string]$l.LanguageTag; name = [string]$l.DisplayName }
}
$jsonOut = $langs | ConvertTo-Json -Depth 4 -Compress
[System.IO.File]::WriteAllText($OutJson, $jsonOut, (New-Object System.Text.UTF8Encoding($false)))
"""

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_CJK_SPACE_RE = re.compile(
    r"(?<=[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]) +(?=[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF0-9A-Za-z])"
    r"|(?<=[0-9A-Za-z]) +(?=[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF])"
)
_CJK_CHAR_RE = re.compile(r"[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]")
_PDF_OCR_DPI = 300
_PDF_OCR_MAX_DIM = 3600
_LOW_CONF_THRESHOLD = 0.78

DEFAULT_OCR_CUSTOM_DICT = []
EXAMPLE_LEDGER_OCR_DICT = [
    {"from": "力心一", "to": "カバー"},
    {"from": "可心台", "to": "すべり台"},
    {"from": "り2F台", "to": "リフト台"},
    {"from": "受十", "to": "受け"},
    {"from": "部図", "to": "部品図"},
    {"from": "長于", "to": "長手"},
]


def sanitize_ocr_custom_dict(raw):
    """用語・誤認識辞書リストを検証し、安全な [{'from': ..., 'to': ...}, ...] 形式へ正規化する"""
    if not isinstance(raw, list):
        return []
    out = []
    seen = set()
    for item in raw:
        if isinstance(item, dict):
            src = str(item.get("from", "")).strip()
            dst = str(item.get("to", ""))
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            src = str(item[0]).strip()
            dst = str(item[1])
        else:
            continue
        if not src or src in seen:
            continue
        seen.add(src)
        out.append({"from": src, "to": dst})
        if len(out) >= 500:
            break
    return out


def apply_ocr_custom_dict(text, entries):
    """完全一致（長い変換前文字列優先）で用語・誤認識辞書を適用する"""
    if not text or not entries:
        return text or ""
    clean = sanitize_ocr_custom_dict(entries)
    if not clean:
        return text
    ordered = sorted(clean, key=lambda d: len(d["from"]), reverse=True)
    out = str(text)
    for pair in ordered:
        out = out.replace(pair["from"], pair["to"])
    return out


class OcrCustomDictDialog(QDialog):
    """ユーザー編集可能なOCR用語・誤認識辞書ダイアログ（ライトモード）"""

    def __init__(self, parent, entries=None):
        super().__init__(parent)
        self.setWindowTitle("OCR 用語・誤認識辞書の編集")
        self.setModal(True)
        self.resize(560, 420)
        self.setMinimumSize(460, 320)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        guide = QLabel(
            "よく誤認識される表記（左）と正しい表記（右）を登録すると、文字認識結果へ自動反映できます。"
            "空欄の既定状態では勝手に文字を書き換えません。",
            self,
        )
        guide.setWordWrap(True)
        guide.setStyleSheet("color: #364B63; font-size: 8.6pt;")
        layout.addWidget(guide)

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["誤認識・変換前", "正しい表記・変換後"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(26)
        layout.addWidget(self.table, 1)

        tool_row = QHBoxLayout()
        add_btn = QPushButton("行を追加", self)
        add_btn.clicked.connect(lambda: self._append_row("", "", edit=True))
        del_btn = QPushButton("選択行を削除", self)
        del_btn.clicked.connect(self._remove_selected_rows)
        ex_btn = QPushButton("図面台帳の例を追加", self)
        ex_btn.setToolTip("手書き図面台帳で起きやすい誤読例（長于→長手・部図→部品図・力心一→カバー等）を追記します。")
        ex_btn.clicked.connect(self._add_ledger_examples)
        tool_row.addWidget(add_btn)
        tool_row.addWidget(del_btn)
        tool_row.addWidget(ex_btn)
        tool_row.addStretch(1)
        layout.addLayout(tool_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        ok_btn = QPushButton("OK（反映して閉じる）", self)
        ok_btn.setStyleSheet(
            "QPushButton { background-color: #005FB8; color: #FFFFFF; border: 1px solid #004E98; "
            "border-radius: 5px; font-weight: bold; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #004E98; }"
        )
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("キャンセル", self)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        for pair in sanitize_ocr_custom_dict(entries):
            self._append_row(pair["from"], pair["to"], edit=False)

    def _append_row(self, src, dst, edit=False):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(src))
        self.table.setItem(r, 1, QTableWidgetItem(dst))
        if edit:
            self.table.setCurrentCell(r, 0)
            self.table.editItem(self.table.item(r, 0))

    def _remove_selected_rows(self):
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)

    def _add_ledger_examples(self):
        existing = {
            (self.table.item(r, 0).text().strip() if self.table.item(r, 0) else "")
            for r in range(self.table.rowCount())
        }
        for pair in EXAMPLE_LEDGER_OCR_DICT:
            if pair["from"] not in existing:
                self._append_row(pair["from"], pair["to"], edit=False)
                existing.add(pair["from"])

    def get_entries(self):
        raw = []
        for r in range(self.table.rowCount()):
            it0 = self.table.item(r, 0)
            it1 = self.table.item(r, 1)
            raw.append({
                "from": it0.text() if it0 is not None else "",
                "to": it1.text() if it1 is not None else "",
            })
        return sanitize_ocr_custom_dict(raw)


# おすすめ設定の一元定義（「おすすめ設定に戻す」ボタンと初期状態の両方で共有）
RECOMMENDED_OCR_SETTINGS = {
    "engine": "rapidocr",
    "rapidocr_model": "small",
    "win_lang": "ja",
    "remove_shadow": True,
    "enhance_contrast": True,
    "boost_pencil": True,
    "thicken_pencil": True,
    "auto_deskew": True,
    "high_res_tile": True,
    "disable_cls": True,
    "use_native_pdf": True,
    "clean_num_noise": True,
    "use_custom_dict": True,
    "highlight_low_conf": True,
    "output_mode": "vector",
    "detect_shapes": True,
    "merge_grid": True,
    "align_text": True,
    "uniform_font_size": True,
    "restore_ditto": True,
    "detect_colors": True,
    "clean_font_size": 11,
    "clean_header": True,
    "open_after_save": True,
    "show_compare_preview": True,
}


def _count_separated_rule_bands(indices, min_gap=8):
    """隣接した1本の太線を1本として数え、独立した罫線候補バンド数を返す"""
    if len(indices) == 0:
        return 0
    cnt = 1
    prev = int(indices[0])
    for val in indices[1:]:
        iv = int(val)
        if iv - prev >= min_gap:
            cnt += 1
            prev = iv
    return cnt


def _detect_page_color_and_table_hints(qimg):
    """1ページ画像から赤・青ペン有無・表罫線らしさ・水平罫線本数を軽量numpy解析で高速判定する"""
    if qimg is None or qimg.isNull():
        return False, False, 0
    import numpy as np
    from hmi_app.v34_vectorize import _compute_ink_mask, _qimage_to_rgb_array

    rgb = _qimage_to_rgb_array(qimg, max_edge=640)
    if rgb.size == 0:
        return False, False, 0
    h, w, _ = rgb.shape
    ink = _compute_ink_mask(rgb)
    total_ink = int(np.count_nonzero(ink))
    if total_ink < 30:
        return False, False, 0

    rf = rgb[:, :, 0].astype(np.float32)
    gf = rgb[:, :, 1].astype(np.float32)
    bf = rgb[:, :, 2].astype(np.float32)
    red_px = int(np.count_nonzero(ink & ((rf - np.maximum(gf, bf)) >= 50.0) & (rf >= 125.0)))
    blue_px = int(np.count_nonzero(ink & ((bf - np.maximum(rf, gf)) >= 50.0) & (bf >= 125.0)))
    # 密な黒文字仕様書内のわずかな赤/青注釈も拾える絶対数基準＋ClearType偽色除外
    has_red = red_px >= 20 and red_px >= max(1, int(blue_px * 2.0))
    has_blue = blue_px >= 20 and blue_px >= max(1, int(red_px * 2.0))
    has_color = bool(has_red or has_blue)

    # 表罫線ヒント（文字行は1px水平断面では疎だが、横・縦罫線は高密度に連続する）
    row_hits = np.nonzero(np.sum(ink, axis=1) >= max(40, int(w * 0.46)))[0]
    col_hits = np.nonzero(np.sum(ink, axis=0) >= max(40, int(h * 0.28)))[0]
    h_bands = _count_separated_rule_bands(row_hits, min_gap=max(6, int(h * 0.012)))
    v_bands = _count_separated_rule_bands(col_hits, min_gap=max(6, int(w * 0.012)))
    has_table = bool(h_bands >= 2 or v_bands >= 2)
    return has_color, has_table, h_bands


def analyze_ocr_sources_and_recommend(images, native_pages=None, *, rapidocr_ok=True, rec_medium_cached=False):
    """OCR対象ファイルを事前解析し、そのファイルに最適な設定辞書と日本語の判定理由を返す"""
    cfg = dict(RECOMMENDED_OCR_SETTINGS)
    cfg["engine"] = "rapidocr" if rapidocr_ok else "windows"
    cfg["rapidocr_model"] = "small"

    total = len(images or [])
    if total == 0:
        return {
            "settings": cfg,
            "summary": "対象ファイルを選ぶと自動で最適な設定を判定します",
            "reasons": [],
            "metrics": {"total_pages": 0, "sampled_pages": 0},
        }

    nat_list = list(native_pages or [])
    if total <= 5:
        sample_indices = list(range(total))
    else:
        sample_indices = sorted({int(round(i * (total - 1) / 4.0)) for i in range(5)})

    native_cnt = sum(1 for i in sample_indices if i < len(nat_list) and nat_list[i] is not None)
    all_native = (native_cnt == len(sample_indices))

    if all_native:
        cfg.update({
            "remove_shadow": False,
            "enhance_contrast": False,
            "boost_pencil": False,
            "thicken_pencil": False,
            "auto_deskew": False,
            "high_res_tile": False,
            "disable_cls": True,
            "use_native_pdf": True,
            "clean_num_noise": False,
            "restore_ditto": False,
            "detect_shapes": True,
            "merge_grid": False,
            "align_text": True,
            "uniform_font_size": False,
            "detect_colors": True,
        })
        return {
            "settings": cfg,
            "summary": f"判定: テキスト付きPDF（全 {total} 頁） → 内蔵文字を直接抽出（誤字ゼロ・高速）",
            "reasons": ["内蔵文字を直接抽出", "不要な画像補正を自動OFF"],
            "metrics": {"total_pages": total, "sampled_pages": len(sample_indices), "all_native": True},
        }

    from hmi_app.v31_enhance import enhance_document_qimage, estimate_document_skew_deg
    from hmi_app.v34_vectorize import is_clean_white_background, is_faint_pencil_page

    white_cnt = 0
    shaded_cnt = 0
    faint_cnt = 0
    max_skew = 0.0
    max_h_bands = 0
    has_color = False
    has_table = False
    has_tall = False
    raster_sampled = 0

    for i in sample_indices:
        if i < len(nat_list) and nat_list[i] is not None:
            continue
        qimg = images[i]
        if qimg is None or qimg.isNull():
            continue
        raster_sampled += 1
        pw, ph = qimg.width(), qimg.height()
        if ph >= pw * 1.15 and max(pw, ph) >= 520:
            has_tall = True
        if is_clean_white_background(qimg):
            white_cnt += 1
        else:
            shaded_cnt += 1
        if is_faint_pencil_page(qimg):
            faint_cnt += 1
        skew_src = qimg
        if max(pw, ph) > 1200:
            skew_src = qimg.scaled(
                1200, 1200,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        raw_sk = float(estimate_document_skew_deg(skew_src))
        sk = abs(raw_sk)
        if sk > max_skew:
            max_skew = sk
        # 傾いた表の罫線を見落とさないよう、判定用縮小画像へ傾き補正を適用してから表検出する
        hint_img = skew_src
        if sk >= 0.25:
            hint_img = enhance_document_qimage(
                skew_src,
                brightness=1.0,
                contrast=1.0,
                sharpness=1.0,
                autocontrast=False,
                grayscale=False,
                remove_shadow=False,
                deskew_deg=raw_sk,
            )
        c_hit, t_hit, hb = _detect_page_color_and_table_hints(hint_img)
        has_color = has_color or c_hit
        has_table = has_table or t_hit
        if hb > max_h_bands:
            max_h_bands = hb

    has_skew = max_skew >= 0.25
    is_shaded = shaded_cnt > 0
    # 水平罫線が多数整列した傾きのない白背景表はデジタル仕様書として扱い、細文字潰れ・結合セル貫通を防止
    is_dense_digital_table = (not is_shaded) and (white_cnt > 0) and (not has_skew) and (max_h_bands >= 8)
    is_faint = (faint_cnt > 0) and (not is_dense_digital_table)

    cfg.update({
        "remove_shadow": is_shaded,
        "enhance_contrast": is_shaded,
        "boost_pencil": is_faint,
        "thicken_pencil": is_faint,
        "auto_deskew": has_skew,
        "high_res_tile": has_tall,
        "disable_cls": True,
        "use_native_pdf": True,
        "clean_num_noise": has_table and (not is_dense_digital_table),
        "restore_ditto": has_table and (not is_dense_digital_table),
        "detect_shapes": True,
        "merge_grid": (not is_dense_digital_table) and (has_table or has_skew),
        "align_text": True,
        "uniform_font_size": (not is_dense_digital_table) and (has_table or is_faint),
        # 白黒文書でもClearType偽色除外で安全に保たれるため、小さな赤・青注釈を取りこぼさないよう常にON
        "detect_colors": True,
    })

    if rapidocr_ok and rec_medium_cached and (is_faint or has_tall or is_dense_digital_table):
        cfg["rapidocr_model"] = "rec_medium"
    else:
        cfg["rapidocr_model"] = "small"

    kind_parts = []
    if native_cnt > 0:
        kind_parts.append("テキスト+画像混在")
    if is_dense_digital_table:
        kind_parts.append("白背景・高密度な活字表")
    elif is_shaded:
        kind_parts.append("影ありスキャン/撮影")
    elif white_cnt > 0:
        kind_parts.append("白背景")
    if is_faint:
        kind_parts.append("薄い鉛筆・手書き")
    if has_table and not is_dense_digital_table:
        kind_parts.append("表形式")
    if has_skew:
        kind_parts.append(f"傾き{max_skew:.1f}°")
    if has_color:
        kind_parts.append("赤/青インクあり")

    actions = []
    if is_dense_digital_table:
        actions.append("細文字保護・結合セル罫線維持")
    if is_shaded:
        actions.append("影除去・強調")
    if is_faint:
        actions.append("薄鉛筆補正・太らせ")
    if has_skew:
        actions.append("傾き補正")
    if has_table and not is_dense_digital_table:
        actions.append("二重線統合・〃復元・数値ゴミ除去")
    if has_tall:
        actions.append("分割認識")
    if cfg["rapidocr_model"] == "rec_medium":
        actions.append("rec=medium")
    if not actions:
        actions.append("細文字優先の標準設定")

    hint = ""
    if (is_faint or is_dense_digital_table) and rapidocr_ok and (not rec_medium_cached):
        hint = "（高精度 rec=medium も選択可）"
    sample_note = f"（{len(sample_indices)}/{total}頁判定）" if total > len(sample_indices) else ""
    summary = f"判定: {'・'.join(kind_parts)}{sample_note} → {' / '.join(actions)}{hint}"

    return {
        "settings": cfg,
        "summary": summary,
        "reasons": actions,
        "metrics": {
            "total_pages": total,
            "sampled_pages": len(sample_indices),
            "raster_sampled": raster_sampled,
            "all_native": False,
            "native_cnt": native_cnt,
            "white_cnt": white_cnt,
            "shaded_cnt": shaded_cnt,
            "faint_cnt": faint_cnt,
            "max_skew_deg": round(max_skew, 2),
            "max_h_bands": max_h_bands,
            "is_dense_digital_table": is_dense_digital_table,
            "has_color": has_color,
            "has_table": has_table,
            "has_tall": has_tall,
        },
    }


def _render_pdf_page_for_ocr(page, target_dpi=_PDF_OCR_DPI, max_dim=_PDF_OCR_MAX_DIM):
    """PDFページを高精細（300dpi上限3600px）でOCR用QImageへ安全に描画する"""
    rect = page.rect
    w_pt = max(1.0, float(rect.width))
    h_pt = max(1.0, float(rect.height))
    zoom = float(target_dpi) / 72.0
    max_pt = max(w_pt, h_pt)
    if max_pt * zoom > float(max_dim):
        zoom = float(max_dim) / max_pt
    pymupdf = _get_pymupdf()
    pm = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return QImage(pm.samples, pm.width, pm.height, pm.stride, QImage.Format.Format_RGB888).copy()


def extract_native_pdf_page_data(page):
    """テキスト付きPDFの1ページから内蔵文字・色・太字とベクター罫線/枠を直接抽出する（誤字ゼロ）"""
    rect = page.rect
    pw = max(1.0, float(rect.width))
    ph = max(1.0, float(rect.height))
    try:
        tdict = page.get_text("dict")
    except Exception:
        return None

    lines = []
    char_count = 0
    for blk in (tdict.get("blocks") or []):
        if blk.get("type") != 0:
            continue
        for ln in (blk.get("lines") or []):
            spans = ln.get("spans") or []
            if not spans:
                continue
            # 同一行内の遠いスパン（表セル同士）を別要素へ分ける
            cur_group = []
            groups = []
            for sp in spans:
                txt = str(sp.get("text", "")).replace("\xa0", " ")
                if not txt.strip():
                    continue
                bbox = sp.get("bbox")
                if not bbox or len(bbox) != 4:
                    continue
                if cur_group:
                    prev_b = cur_group[-1].get("bbox")
                    prev_fs = max(4.0, float(cur_group[-1].get("size", 10.0)))
                    if (float(bbox[0]) - float(prev_b[2])) >= prev_fs * 1.4:
                        groups.append(cur_group)
                        cur_group = [sp]
                        continue
                cur_group.append(sp)
            if cur_group:
                groups.append(cur_group)

            for grp in groups:
                merged_txt = "".join(str(s.get("text", "")).replace("\xa0", " ") for s in grp).strip()
                if not merged_txt:
                    continue
                char_count += len(merged_txt.replace(" ", ""))
                x0 = max(0.0, min(1.0, min(float(s["bbox"][0]) for s in grp) / pw))
                y0 = max(0.0, min(1.0, min(float(s["bbox"][1]) for s in grp) / ph))
                x1 = max(x0 + 0.002, min(1.0, max(float(s["bbox"][2]) for s in grp) / pw))
                y1 = max(y0 + 0.002, min(1.0, max(float(s["bbox"][3]) for s in grp) / ph))
                main_sp = max(grp, key=lambda s: len(str(s.get("text", "")).strip()))
                col_int = int(main_sp.get("color", 0))
                col_rgb = (((col_int >> 16) & 0xFF) / 255.0, ((col_int >> 8) & 0xFF) / 255.0, (col_int & 0xFF) / 255.0)
                is_bold = bool(int(main_sp.get("flags", 0)) & 16)
                lines.append({
                    "text": merged_txt,
                    "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                    "color": col_rgb,
                    "bold": is_bold,
                })

    if char_count < 12 or not lines:
        return None
    lines.sort(key=lambda d: (round((d["y0"] + d["y1"]) * 0.5, 3), d["x0"]))

    vec_lines = []
    vec_rects = []
    norm_pt = max(pw, ph)
    try:
        for drw in (page.get_drawings() or []):
            stroke = drw.get("color")
            if stroke is None:
                continue
            lw = float(drw.get("width") or 0.8)
            col = tuple(max(0.0, min(1.0, float(c))) for c in stroke[:3]) if len(stroke) >= 3 else (0.14, 0.18, 0.23)
            for it in (drw.get("items") or []):
                op = it[0]
                if op == "l" and len(it) >= 3:
                    p1, p2 = it[1], it[2]
                    x0 = max(0.0, min(1.0, float(p1.x) / pw))
                    y0 = max(0.0, min(1.0, float(p1.y) / ph))
                    x1 = max(0.0, min(1.0, float(p2.x) / pw))
                    y1 = max(0.0, min(1.0, float(p2.y) / ph))
                    if abs(x1 - x0) > 0.002 or abs(y1 - y0) > 0.002:
                        kind = "h" if abs(y1 - y0) < 0.002 else ("v" if abs(x1 - x0) < 0.002 else "diag")
                        vec_lines.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "width_norm": lw / norm_pt, "color": col, "kind": kind})
                elif op == "re" and len(it) >= 2:
                    rc = it[1]
                    x0 = max(0.0, min(1.0, float(rc.x0) / pw))
                    y0 = max(0.0, min(1.0, float(rc.y0) / ph))
                    x1 = max(0.0, min(1.0, float(rc.x1) / pw))
                    y1 = max(0.0, min(1.0, float(rc.y1) / ph))
                    if x1 - x0 > 0.005 and y1 - y0 > 0.005:
                        vec_rects.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "width_norm": lw / norm_pt, "color": col})
    except Exception:
        pass

    res = {
        "width": int(round(pw * _PDF_OCR_DPI / 72.0)),
        "height": int(round(ph * _PDF_OCR_DPI / 72.0)),
        "text": "\n".join(x["text"] for x in lines),
        "lines": lines,
        "native_pdf": True,
    }
    if vec_lines:
        res["vector_lines"] = vec_lines
    if vec_rects:
        res["vector_rects"] = vec_rects
    return res


def _clean_cjk_spaces(text):
    """Windows OCRが日本語文字間へ挿入する不要な半角空白だけを自然に除去する"""
    if not text:
        return ""
    lines = []
    for raw_ln in str(text).splitlines():
        cleaned = _CJK_SPACE_RE.sub("", raw_ln.strip())
        lines.append(cleaned)
    return "\n".join(lines).strip()


def _estimate_text_width_em(text):
    """文字幅を全角=1.0 / 半角=0.52 で近似する"""
    total = 0.0
    for ch in text:
        total += 1.0 if _CJK_CHAR_RE.match(ch) else 0.52
    return max(0.5, total)


def _wrap_line_for_width(text, max_width_pt, font_size_pt):
    """清書PDF用に日本語・英数字混在の1行を指定幅以内へ折り返す"""
    if not text:
        return [""]
    max_units = max(4.0, float(max_width_pt) / max(4.0, float(font_size_pt)))
    out = []
    cur = []
    cur_w = 0.0
    for ch in text:
        cw = 1.0 if _CJK_CHAR_RE.match(ch) else 0.52
        if cur and (cur_w + cw) > max_units:
            out.append("".join(cur))
            cur = [ch]
            cur_w = cw
        else:
            cur.append(ch)
            cur_w += cw
    if cur or not out:
        out.append("".join(cur))
    return out


def list_windows_ocr_languages():
    """Windows 10/11に導入済みのOCR言語パック一覧 [(tag, display_name), ...] を返す"""
    if os.name != "nt":
        return []
    with tempfile.TemporaryDirectory() as td:
        ps_path = os.path.join(td, "list_langs.ps1")
        out_path = os.path.join(td, "langs.json")
        with open(ps_path, "w", encoding="utf-8-sig") as f:
            f.write(_WIN_OCR_LANGS_PS)
        try:
            proc = subprocess.run(
                [
                    "powershell", "-NoProfile", "-NonInteractive",
                    "-ExecutionPolicy", "Bypass", "-File", ps_path,
                    "-OutJson", out_path,
                ],
                capture_output=True,
                timeout=15,
                creationflags=_CREATE_NO_WINDOW,
            )
            if proc.returncode != 0 or not os.path.exists(out_path):
                return []
            with open(out_path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data = [data]
            return [(str(x.get("tag", "")), str(x.get("name", ""))) for x in data if x.get("tag")]
        except Exception:
            return []


def _extract_win_ocr_lines(rp, fallback_w, fallback_h):
    """Windows OCRの1画像分JSONから行＋表セルspansを正規化座標(0..1)で抽出する"""
    w_img = max(1, int(rp.get("width", fallback_w)))
    h_img = max(1, int(rp.get("height", fallback_h)))
    raw_lines = rp.get("lines") or []
    if isinstance(raw_lines, dict):
        raw_lines = [raw_lines]
    lines = []
    for ln in raw_lines:
        raw_words = ln.get("words") or []
        if isinstance(raw_words, dict):
            raw_words = [raw_words]
        ln_text = _clean_cjk_spaces(ln.get("text", ""))
        if not ln_text:
            continue
        bbox = None
        parsed_words = []
        heights = []
        for wd in raw_words:
            rx = float(wd.get("x", 0.0))
            ry = float(wd.get("y", 0.0))
            rw = float(wd.get("w", 0.0))
            rh = float(wd.get("h", 0.0))
            wt = str(wd.get("text", "")).strip()
            r = (rx, ry, rx + max(1.0, rw), ry + max(1.0, rh))
            if wt:
                parsed_words.append((wt, r))
                heights.append(max(1.0, rh))
            if bbox is None:
                bbox = r
            else:
                bbox = (min(bbox[0], r[0]), min(bbox[1], r[1]), max(bbox[2], r[2]), max(bbox[3], r[3]))
        if bbox is None:
            bbox = (0.0, 0.0, float(w_img), float(h_img))

        spans = []
        if parsed_words:
            parsed_words.sort(key=lambda item: item[1][0])
            avg_h = sum(heights) / max(1, len(heights))
            gap_thresh = max(avg_h * 1.8, 12.0)
            cur_group = [parsed_words[0]]
            for nxt in parsed_words[1:]:
                if (nxt[1][0] - cur_group[-1][1][2]) >= gap_thresh:
                    st = _clean_cjk_spaces(" ".join(t for t, _ in cur_group))
                    sb = (
                        min(r[0] for _, r in cur_group) / w_img,
                        min(r[1] for _, r in cur_group) / h_img,
                        max(r[2] for _, r in cur_group) / w_img,
                        max(r[3] for _, r in cur_group) / h_img,
                    )
                    if st:
                        spans.append({"text": st, "x0": sb[0], "y0": sb[1], "x1": sb[2], "y1": sb[3]})
                    cur_group = [nxt]
                else:
                    cur_group.append(nxt)
            st = _clean_cjk_spaces(" ".join(t for t, _ in cur_group))
            sb = (
                min(r[0] for _, r in cur_group) / w_img,
                min(r[1] for _, r in cur_group) / h_img,
                max(r[2] for _, r in cur_group) / w_img,
                max(r[3] for _, r in cur_group) / h_img,
            )
            if st:
                spans.append({"text": st, "x0": sb[0], "y0": sb[1], "x1": sb[2], "y1": sb[3]})

        line_entry = {
            "text": ln_text,
            "x0": bbox[0] / w_img,
            "y0": bbox[1] / h_img,
            "x1": bbox[2] / w_img,
            "y1": bbox[3] / h_img,
        }
        if len(spans) >= 2:
            line_entry["spans"] = spans
        lines.append(line_entry)
    return lines


def _build_ocr_tile_rects(w, h, *, num_bands=3, overlap_ratio=0.14):
    """縦長高密度画像をオーバーラップ付き水平帯タイルへ分割する"""
    if h <= 0 or w <= 0 or num_bands <= 1:
        return [(0, 0, w, h)]
    band_h = h / float(num_bands)
    pad = int(round(band_h * overlap_ratio))
    rects = []
    for i in range(num_bands):
        y0 = max(0, int(round(i * band_h)) - (pad if i > 0 else 0))
        y1 = min(h, int(round((i + 1) * band_h)) + (pad if i < num_bands - 1 else 0))
        if y1 - y0 >= 32:
            rects.append((0, y0, w, y1))
    return rects or [(0, 0, w, h)]


def _map_tile_lines_to_page(lines, tx0, ty0, tx1, ty1, page_w, page_h):
    """タイル内正規化座標(0..1)を元ページ正規化座標(0..1)へ変換する（端切れ判定付き）"""
    tw = max(1.0, float(tx1 - tx0))
    th = max(1.0, float(ty1 - ty0))
    pw = max(1.0, float(page_w))
    ph = max(1.0, float(page_h))
    mapped = []
    for ln in lines:
        clipped_top = ty0 > 0 and ln["y0"] <= 0.018
        clipped_bot = ty1 < page_h and ln["y1"] >= 0.982
        item = {
            "text": ln["text"],
            "x0": max(0.0, min(1.0, (tx0 + ln["x0"] * tw) / pw)),
            "y0": max(0.0, min(1.0, (ty0 + ln["y0"] * th) / ph)),
            "x1": max(0.0, min(1.0, (tx0 + ln["x1"] * tw) / pw)),
            "y1": max(0.0, min(1.0, (ty0 + ln["y1"] * th) / ph)),
            "_clipped": bool(clipped_top or clipped_bot),
        }
        if "color" in ln:
            item["color"] = ln["color"]
        if "bold" in ln:
            item["bold"] = ln["bold"]
        if ln.get("spans"):
            item["spans"] = [
                {
                    "text": sp["text"],
                    "x0": max(0.0, min(1.0, (tx0 + sp["x0"] * tw) / pw)),
                    "y0": max(0.0, min(1.0, (ty0 + sp["y0"] * th) / ph)),
                    "x1": max(0.0, min(1.0, (tx0 + sp["x1"] * tw) / pw)),
                    "y1": max(0.0, min(1.0, (ty0 + sp["y1"] * th) / ph)),
                }
                for sp in ln["spans"]
            ]
        mapped.append(item)
    return mapped


def _line_bbox_iou(a, b):
    ix0 = max(a["x0"], b["x0"])
    iy0 = max(a["y0"], b["y0"])
    ix1 = min(a["x1"], b["x1"])
    iy1 = min(a["y1"], b["y1"])
    iw = max(0.0, ix1 - ix0)
    ih = max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    aa = max(1e-6, (a["x1"] - a["x0"]) * (a["y1"] - a["y0"]))
    ab = max(1e-6, (b["x1"] - b["x0"]) * (b["y1"] - b["y0"]))
    return inter / max(1e-6, aa + ab - inter)


_OCR_NOISE_CHARS = set("〒亊豈冫乁厂卩")


def _ocr_line_quality_score(ln):
    """日本語・英数字・記号の自然さからOCR行候補の読み取り品質を汎用採点する"""
    txt = str(ln.get("text", "")).strip()
    if not txt:
        return -999
    if ln.get("_clipped"):
        return -200
    compact = txt.replace(" ", "")
    score = len(compact) * 2
    bad = 0
    for ch in compact:
        if ch in _OCR_NOISE_CHARS:
            bad += 2
        elif ch in "&^~`|\\;$#@":
            bad += 1
        elif 0x4E00 <= ord(ch) <= 0x9FFF:
            score += 1
        elif (0x3040 <= ord(ch) <= 0x30FF) or ch.isascii() and ch.isalnum():
            score += 1
    # 不自然な孤立記号や括弧不整合を軽く減点
    if compact.count("(") != compact.count(")") or compact.count("（") != compact.count("）"):
        bad += 1
    score -= bad * 8
    if len(ln.get("spans") or []) >= 2:
        score += 4
    # RapidOCR等の信頼度スコア(0..1)がある場合は高信頼な候補を優先採用
    raw_conf = ln.get("score")
    if isinstance(raw_conf, (int, float)) and math.isfinite(float(raw_conf)):
        score += (max(0.0, min(1.0, float(raw_conf))) - 0.5) * 28.0
    return score


def _merge_ocr_lines_nms(candidates):
    """全体パス＋複数タイルのOCR行候補から重複を排除し、もっとも自然で切れのない行を残す"""
    if not candidates:
        return []

    def _score(entry):
        prio, ln = entry
        return _ocr_line_quality_score(ln) + (prio * 2)

    ordered = sorted(candidates, key=_score, reverse=True)
    kept = []
    for _prio, ln in ordered:
        t_clean = str(ln.get("text", "")).replace(" ", "")
        if not t_clean:
            continue
        cy = 0.5 * (ln["y0"] + ln["y1"])
        lh = max(0.004, ln["y1"] - ln["y0"])
        lw = max(0.004, ln["x1"] - ln["x0"])
        is_dup = False
        for k_ln in kept:
            kcy = 0.5 * (k_ln["y0"] + k_ln["y1"])
            kh = max(0.004, k_ln["y1"] - k_ln["y0"])
            kw = max(0.004, k_ln["x1"] - k_ln["x0"])
            if abs(cy - kcy) > min(lh, kh) * 0.62:
                continue
            ov_x = max(0.0, min(ln["x1"], k_ln["x1"]) - max(ln["x0"], k_ln["x0"]))
            x_cover = ov_x / min(lw, kw)
            iou = _line_bbox_iou(ln, k_ln)
            k_clean = str(k_ln.get("text", "")).replace(" ", "")
            if iou >= 0.36 or (x_cover >= 0.55 and abs(cy - kcy) <= min(lh, kh) * 0.42):
                is_dup = True
                break
            if x_cover >= 0.35 and (t_clean in k_clean or k_clean in t_clean):
                is_dup = True
                break
        if not is_dup:
            cleaned = {k: v for k, v in ln.items() if k != "_clipped"}
            kept.append(cleaned)
    kept.sort(key=lambda d: (round((d["y0"] + d["y1"]) * 0.5, 2), d["x0"]))
    return kept


def _scale_qimage_for_ocr(qimg, max_edge=2600, min_upscale_edge=2200, *, max_scale=2.0):
    """低解像度画像をシャープ加工なしの滑らかな拡大（Windows OCR最強のSmoothTransformation）で拡大する"""
    w, h = qimg.width(), qimg.height()
    cur_max = max(w, h)
    if cur_max <= 0:
        return qimg
    target = cur_max
    if cur_max < min_upscale_edge:
        target = min(max_edge, int(round(min(cur_max * max_scale, float(min_upscale_edge) + 380.0))))
    elif cur_max > max_edge:
        target = max_edge
    if target == cur_max:
        return qimg
    return qimg.scaled(
        target, target,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def run_windows_ocr_batch(qimages, lang_tag="ja", progress_cb=None, high_res_tile=True):
    """複数QImageを1回のWindows標準OCR呼び出しで一括認識（自動拡大＋オーバーラップ帯分割対応）"""
    if os.name != "nt":
        raise RuntimeError("Windows標準OCRはWindows環境でのみ利用できます。")
    if not qimages:
        return []
    total = len(qimages)
    with tempfile.TemporaryDirectory() as td:
        img_paths = []
        # 各ジョブ画像の元ページ紐づけ: (page_idx, priority, tx0, ty0, tx1, ty1, pw, ph)
        job_meta = []
        job_idx = 0
        for idx, qimg in enumerate(qimages):
            if progress_cb is not None and progress_cb(idx, total, f"OCR用画像を準備中... ({idx + 1}/{total})") is False:
                return []
            if qimg.isNull():
                raise RuntimeError(f"{idx + 1} ページ目の画像準備に失敗しました。")
            pw, ph = qimg.width(), qimg.height()

            # 1) 全体パス（安全上限2600pxまでSmooth拡大）
            full_img = _scale_qimage_for_ocr(qimg, max_edge=2600, min_upscale_edge=2200, max_scale=2.0)
            p_full = os.path.join(td, f"job_{job_idx:04d}.png")
            if not full_img.save(p_full, "PNG"):
                raise RuntimeError(f"{idx + 1} ページ目の画像準備に失敗しました。")
            img_paths.append(p_full)
            job_meta.append((idx, 1, 0, 0, pw, ph, pw, ph))
            job_idx += 1

            # 2) 高精細タイル分割パス（各帯を2600px以内で2.0倍Smooth拡大し極小文字の精度を最大化）
            if high_res_tile and max(pw, ph) >= 520:
                num_bands = 3 if ph >= pw * 1.15 else 2
                for tx0, ty0, tx1, ty1 in _build_ocr_tile_rects(pw, ph, num_bands=num_bands, overlap_ratio=0.14):
                    crop = qimg.copy(tx0, ty0, tx1 - tx0, ty1 - ty0)
                    scaled = _scale_qimage_for_ocr(crop, max_edge=2600, min_upscale_edge=2200, max_scale=2.0)
                    p_tile = os.path.join(td, f"job_{job_idx:04d}.png")
                    if scaled.save(p_tile, "PNG"):
                        img_paths.append(p_tile)
                        job_meta.append((idx, 2, tx0, ty0, tx1, ty1, pw, ph))
                        job_idx += 1

        if progress_cb is not None and progress_cb(0, total, f"Windows標準OCRで文字認識中...（全 {total} ページ / {len(img_paths)} 領域）") is False:
            return []

        job_path = os.path.join(td, "job.json")
        out_path = os.path.join(td, "result.json")
        ps_path = os.path.join(td, "ocr_batch.ps1")
        with open(job_path, "w", encoding="utf-8") as f:
            json.dump({"lang": str(lang_tag or "ja"), "images": img_paths}, f, ensure_ascii=False)
        with open(ps_path, "w", encoding="utf-8-sig") as f:
            f.write(_WIN_OCR_BATCH_PS)

        timeout_sec = max(60, len(img_paths) * 20)
        proc = subprocess.run(
            [
                "powershell", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-File", ps_path,
                "-JobJson", job_path,
                "-OutJson", out_path,
            ],
            capture_output=True,
            timeout=timeout_sec,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode != 0 or not os.path.exists(out_path):
            err_txt = (proc.stderr or b"").decode("cp932", errors="replace").strip()
            if "WINDOWS_OCR_ENGINE_UNAVAILABLE" in err_txt:
                raise RuntimeError(
                    "Windows標準OCRの言語パックが見つかりませんでした。\n"
                    "Windowsの「設定」→「時刻と言語」→「言語と地域」から日本語の言語パック（OCR）を追加してください。"
                )
            raise RuntimeError(f"Windows標準OCRの実行に失敗しました。\n{err_txt[:400]}")

        with open(out_path, encoding="utf-8") as f:
            raw = json.load(f)

        raw_pages = raw.get("pages", [])
        if isinstance(raw_pages, dict):
            raw_pages = [raw_pages]

        page_buckets = [[] for _ in range(total)]
        for rp, meta in zip(raw_pages, job_meta, strict=False):
            p_idx, prio, tx0, ty0, tx1, ty1, pw, ph = meta
            extracted = _extract_win_ocr_lines(rp, tx1 - tx0, ty1 - ty0)
            mapped = _map_tile_lines_to_page(extracted, tx0, ty0, tx1, ty1, pw, ph)
            for ln in mapped:
                page_buckets[p_idx].append((prio, ln))

        results = []
        for idx in range(total):
            merged_lines = _merge_ocr_lines_nms(page_buckets[idx])
            full_text = "\n".join(x["text"] for x in merged_lines)
            results.append({
                "width": qimages[idx].width(),
                "height": qimages[idx].height(),
                "text": full_text,
                "lines": merged_lines,
            })
            if progress_cb is not None:
                progress_cb(idx + 1, total, f"文字認識完了 ({idx + 1}/{total})")
        return results


def _qimage_to_jpeg_bytes(qimg, max_edge=2048, quality=88):
    if qimg.isNull():
        return b""
    img = qimg
    if max(img.width(), img.height()) > max_edge:
        img = img.scaled(
            max_edge, max_edge,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    if img.hasAlphaChannel():
        bg = QImage(img.size(), QImage.Format.Format_RGB32)
        bg.fill(QColor(Qt.GlobalColor.white))
        p = QPainter(bg)
        p.drawImage(0, 0, img)
        p.end()
        img = bg
    from PyQt6.QtCore import QByteArray
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG", int(quality))
    buf.close()
    return bytes(ba.data())


def preprocess_image_for_ocr(
    qimg,
    *,
    remove_shadow=True,
    auto_deskew=True,
    enhance_contrast=True,
    boost_pencil=True,
    thicken_pencil=True,
    preserve_clean_white=True,
):
    """スキャン・撮影画像には補正を適用し、白背景のデジタル活字潰れを防ぎつつ薄い鉛筆文字だけ引き締める"""
    if qimg.isNull():
        return qimg
    from hmi_app.v31_enhance import enhance_document_qimage, estimate_document_skew_deg
    from hmi_app.v34_vectorize import (
        boost_faint_pencil_qimage,
        is_clean_white_background,
        is_faint_pencil_page,
        thicken_faint_pencil_qimage,
    )
    skew_deg = 0.0
    if auto_deskew:
        skew_deg = estimate_document_skew_deg(qimg)
        if abs(skew_deg) < 0.25:
            skew_deg = 0.0

    def _apply_pencil_ops(img_in):
        if not (boost_pencil or thicken_pencil):
            return img_in
        if not is_faint_pencil_page(img_in):
            return img_in
        res = img_in
        # 濃くする前に細い鉛筆線だけわずかに補強し、濃い印刷文字の潰れを防ぐ
        if thicken_pencil:
            res = thicken_faint_pencil_qimage(res)
        if boost_pencil:
            res = boost_faint_pencil_qimage(res)
        return res

    out = qimg
    if preserve_clean_white and is_clean_white_background(out):
        if abs(skew_deg) >= 0.25:
            out = enhance_document_qimage(
                out,
                brightness=1.0,
                contrast=1.0,
                sharpness=1.0,
                autocontrast=False,
                grayscale=False,
                remove_shadow=False,
                deskew_deg=skew_deg,
            )
        return _apply_pencil_ops(out)

    if not (remove_shadow or enhance_contrast or abs(skew_deg) >= 0.25):
        return _apply_pencil_ops(out)
    out = enhance_document_qimage(
        out,
        brightness=1.04 if enhance_contrast else 1.0,
        contrast=1.28 if enhance_contrast else 1.0,
        sharpness=1.25 if enhance_contrast else 1.0,
        autocontrast=False,
        grayscale=False,
        remove_shadow=remove_shadow,
        deskew_deg=skew_deg,
    )
    return _apply_pencil_ops(out)


def _align_edited_lines_with_boxes(edited_text, orig_lines):
    """編集後のテキスト行と元の認識座標をできる限り対応付けて返す"""
    new_lines = [ln.strip() for ln in (edited_text or "").splitlines() if ln.strip()]
    if not new_lines:
        return []
    if len(new_lines) == len(orig_lines):
        return [
            {
                "text": txt,
                "x0": orig_lines[i]["x0"],
                "y0": orig_lines[i]["y0"],
                "x1": orig_lines[i]["x1"],
                "y1": orig_lines[i]["y1"],
            }
            for i, txt in enumerate(new_lines)
        ]
    # 行数が変わった場合はページ内へ比例配置して検索・コピー互換を保つ
    n = len(new_lines)
    y_start = orig_lines[0]["y0"] if orig_lines else 0.05
    y_end = orig_lines[-1]["y1"] if orig_lines else 0.95
    span = max(0.25, y_end - y_start)
    step = span / n
    return [
        {"text": txt, "x0": 0.04, "y0": y_start + i * step, "x1": 0.96, "y1": y_start + (i + 0.85) * step}
        for i, txt in enumerate(new_lines)
    ]


def build_searchable_pdf(output_path, page_images, page_ocr_results, edited_texts, *, jpeg_quality=88):
    """元（または補正済み）画像＋透明日本語テキスト層を埋め込んだ検索・コピー可能PDFを生成する"""
    pymupdf = _get_pymupdf()
    doc = pymupdf.open()
    try:
        for idx, qimg in enumerate(page_images):
            if qimg.isNull():
                continue
            w_px, h_px = qimg.width(), qimg.height()
            # 基準解像度 150dpi 相当で適切なPDFポイント寸法に正規化
            scale = 72.0 / 150.0
            page_w = max(72.0, w_px * scale)
            page_h = max(72.0, h_px * scale)
            page = doc.new_page(width=page_w, height=page_h)
            jpg_bytes = _qimage_to_jpeg_bytes(qimg, max_edge=3200, quality=jpeg_quality)
            if jpg_bytes:
                page.insert_image(page.rect, stream=jpg_bytes)

            orig_lines = (page_ocr_results[idx].get("lines") or []) if idx < len(page_ocr_results) else []
            ed_txt = edited_texts[idx] if idx < len(edited_texts) else ""
            lines = _align_edited_lines_with_boxes(ed_txt, orig_lines)
            for ln in lines:
                txt = ln["text"]
                if not txt:
                    continue
                x0 = max(0.0, ln["x0"] * page_w)
                y0 = max(0.0, ln["y0"] * page_h)
                x1 = min(page_w, max(x0 + 6.0, ln["x1"] * page_w))
                y1 = min(page_h, max(y0 + 8.0, ln["y1"] * page_h))
                box_w = x1 - x0
                box_h = y1 - y0
                em_w = _estimate_text_width_em(txt)
                fs = min(box_h * 0.92, box_w / em_w * 1.04)
                fs = max(4.0, min(64.0, fs))
                baseline_y = min(page_h - 1.0, y1 - max(1.0, box_h * 0.12))
                try:
                    page.insert_text(
                        (x0, baseline_y),
                        txt,
                        fontname="japan",
                        fontsize=fs,
                        render_mode=3,
                    )
                except Exception:
                    continue
        doc.save(output_path, garbage=3, deflate=True)
    finally:
        doc.close()


def build_clean_text_pdf(
    output_path,
    edited_texts,
    *,
    title_prefix="",
    font_size_pt=10.5,
    include_header=True,
    page_width=595.0,
    page_height=842.0,
):
    """確認・修正済みのテキストを白背景に美しく組版した清書テキストPDFを生成する"""
    pymupdf = _get_pymupdf()
    doc = pymupdf.open()
    # 標準CJK日本語フォントを使用（通常の半角スペース・正確なUnicode・軽量ファイルサイズを確保）
    fname = "japan"
    margin_x = 46.0
    margin_top = 48.0 if include_header else 40.0
    margin_bottom = 42.0
    fs = max(7.0, min(20.0, float(font_size_pt)))
    line_h = fs * 1.55
    usable_w = max(120.0, page_width - margin_x * 2.0)

    def _new_styled_page(page_num, total_src_pages, sub_idx=0):
        pg = doc.new_page(width=page_width, height=page_height)
        if include_header:
            hdr_parts = []
            if title_prefix:
                hdr_parts.append(title_prefix)
            suffix = f"（続き {sub_idx + 1}）" if sub_idx > 0 else ""
            hdr_parts.append(f"元ページ {page_num} / {total_src_pages}{suffix}")
            hdr_txt = "  |  ".join(hdr_parts)
            pg.insert_text((margin_x, 26.0), hdr_txt, fontname=fname, fontsize=8.5, color=(0.32, 0.39, 0.48))
            pg.draw_line((margin_x, 33.0), (page_width - margin_x, 33.0), color=(0.78, 0.83, 0.89), width=0.7)
        return pg

    try:
        total_src = max(1, len(edited_texts))
        for p_idx, page_text in enumerate(edited_texts):
            wrapped_lines = []
            for raw_ln in (page_text or "").splitlines():
                wrapped_lines.extend(_wrap_line_for_width(raw_ln, usable_w, fs))
            if not wrapped_lines:
                wrapped_lines = ["（認識された文字はありません）"]

            sub_idx = 0
            pg = _new_styled_page(p_idx + 1, total_src, sub_idx=sub_idx)
            y = margin_top + fs
            for ln_txt in wrapped_lines:
                if y > (page_height - margin_bottom):
                    sub_idx += 1
                    pg = _new_styled_page(p_idx + 1, total_src, sub_idx=sub_idx)
                    y = margin_top + fs
                if ln_txt:
                    from hmi_app.v34_vectorize import insert_mixed_text
                    insert_mixed_text(pg, (margin_x, y), ln_txt, fontsize=fs, color=(0.11, 0.14, 0.19))
                y += line_h
        doc.save(output_path, garbage=3, deflate=True)
    finally:
        doc.close()


class _OcrWorkerThread(QThread):
    """UIを固まらせずにOCR前処理＋文字認識を実行するバックグラウンドスレッド"""

    progressUpdated = pyqtSignal(int, int, str)
    finishedOk = pyqtSignal(list, list)
    failed = pyqtSignal(str)

    def __init__(
        self,
        source_images,
        *,
        engine,
        lang_tag,
        remove_shadow,
        auto_deskew,
        enhance_contrast,
        boost_pencil=True,
        thicken_pencil=True,
        high_res_tile=True,
        disable_cls=True,
        rapidocr_model="small",
        native_pdf_pages=None,
        use_native_pdf=True,
        parent=None,
    ):
        super().__init__(parent)
        self._source_images = source_images
        self._engine = engine
        self._lang_tag = lang_tag
        self._remove_shadow = remove_shadow
        self._auto_deskew = auto_deskew
        self._enhance_contrast = enhance_contrast
        self._boost_pencil = boost_pencil
        self._thicken_pencil = thicken_pencil
        self._high_res_tile = high_res_tile
        self._disable_cls = bool(disable_cls)
        self._rapidocr_model = rapidocr_model
        self._native_pdf_pages = list(native_pdf_pages or [])
        self._use_native_pdf = bool(use_native_pdf)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            total = len(self._source_images)
            processed = [None] * total
            final_results = [None] * total
            ocr_indices = []
            ocr_images = []

            for idx, qimg in enumerate(self._source_images):
                if self._cancelled:
                    return
                nat = self._native_pdf_pages[idx] if (self._use_native_pdf and idx < len(self._native_pdf_pages)) else None
                if nat is not None:
                    processed[idx] = qimg
                    final_results[idx] = nat
                    self.progressUpdated.emit(idx + 1, total, f"内蔵テキストを直接抽出中... ({idx + 1}/{total})")
                    continue
                if self._remove_shadow or self._auto_deskew or self._enhance_contrast or self._boost_pencil or self._thicken_pencil:
                    self.progressUpdated.emit(idx, total, f"画像を補正中... ({idx + 1}/{total})")
                    pimg = preprocess_image_for_ocr(
                        qimg,
                        remove_shadow=self._remove_shadow,
                        auto_deskew=self._auto_deskew,
                        enhance_contrast=self._enhance_contrast,
                        boost_pencil=self._boost_pencil,
                        thicken_pencil=self._thicken_pencil,
                    )
                else:
                    pimg = qimg
                processed[idx] = pimg
                ocr_indices.append(idx)
                ocr_images.append(pimg)

            if ocr_images:
                def _cb(cur, tot, msg):
                    if self._cancelled:
                        return False
                    self.progressUpdated.emit(cur, tot, msg)
                    return True

                if self._engine == "rapidocr":
                    from hmi_app.v34_rapidocr import run_rapidocr_batch
                    ocr_results = run_rapidocr_batch(
                        ocr_images, progress_cb=_cb, high_res_tile=self._high_res_tile,
                        model_preset=self._rapidocr_model,
                        disable_cls=self._disable_cls,
                    )
                else:
                    ocr_results = run_windows_ocr_batch(
                        ocr_images, lang_tag=self._lang_tag,
                        progress_cb=_cb, high_res_tile=self._high_res_tile,
                    )
                for src_idx, res in zip(ocr_indices, ocr_results, strict=False):
                    final_results[src_idx] = res

            if self._cancelled:
                return
            for i in range(total):
                if final_results[i] is None:
                    final_results[i] = {"width": 1, "height": 1, "text": "", "lines": []}
            self.finishedOk.emit(processed, final_results)
        except Exception as e:
            if not self._cancelled:
                self.failed.emit(str(e))


class OcrToPdfDialog(QDialog):
    """手書き・スキャンPDF/画像を文字認識（OCR）し、検索可能PDF／清書テキストPDFへ変換する画面"""

    def __init__(
        self,
        parent,
        *,
        active_tab_images=None,
        active_tab_native_pages=None,
        default_base_name="document",
        default_dir="",
        existing_path_checker=None,
        overwrite_protected_checker=None,
        custom_dict=None,
        on_custom_dict_changed=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("手書き・スキャンPDF/画像をデータ化してPDF変換 (OCR)")
        self.setModal(True)
        self.resize(960, 830)
        self.setMinimumSize(820, 700)

        self._active_tab_images = list(active_tab_images or [])
        self._active_tab_native_pages = list(active_tab_native_pages or [None] * len(self._active_tab_images))
        self._external_images = []
        self._external_native_pages = []
        self._source_base_name = os.path.splitext(os.path.basename(default_base_name or "document"))[0] or "document"
        self._default_dir = default_dir or os.path.expanduser("~")
        self._existing_path_checker = existing_path_checker
        self._overwrite_protected_checker = overwrite_protected_checker
        self._custom_dict = sanitize_ocr_custom_dict(custom_dict)
        self._on_custom_dict_changed = on_custom_dict_changed
        self._processed_images = []
        self._raw_ocr_results = []
        self._ocr_results = []
        self._edited_texts = []
        self._user_edited_pages = set()
        self._current_page_idx = 0
        self._last_analyzed_source_sig = None
        self._worker = None
        self._output_pdf_path = ""
        self._open_after_save = True
        self._is_temp_output = False
        self._suggested_title = ""
        from hmi_app.v34_rapidocr import is_rapidocr_available, is_rapidocr_model_cached
        self._rapidocr_ok = is_rapidocr_available()
        self._rec_medium_cached = is_rapidocr_model_cached("rec_medium") if self._rapidocr_ok else False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        # 上部案内
        intro = QFrame(self)
        intro.setStyleSheet("QFrame { background-color: #EAF3FC; border: 1px solid #C5DCF5; border-radius: 6px; }")
        il = QHBoxLayout(intro)
        il.setContentsMargins(10, 7, 10, 7)
        il.setSpacing(8)
        ico = QLabel(intro)
        ico.setPixmap(get_svg_icon("scan_text", color="#005FB8", size=18).pixmap(18, 18))
        ico.setStyleSheet("border: none; background: transparent;")
        il.addWidget(ico)
        intro_lbl = QLabel(
            "手書きやスキャンされたPDF・画像を文字認識し、内容を確認・修正してから「活字・罫線PDF（白紙に活字と整った線で再構成）」「清書テキストPDF」「検索可能PDF」へ新しく変換できます（元ファイルは変更しません）。",
            intro,
        )
        intro_lbl.setWordWrap(True)
        intro_lbl.setStyleSheet("border: none; background: transparent; color: #163B65; font-size: 8.6pt;")
        il.addWidget(intro_lbl, 1)
        layout.addWidget(intro)

        # 1. 入力ソース選択
        src_group = QGroupBox("1. 変換する対象", self)
        sg = QHBoxLayout(src_group)
        sg.setSpacing(10)
        self.src_active_rb = QRadioButton(f"現在のタブ全体（{len(self._active_tab_images)} ページ）", src_group)
        self.src_file_rb = QRadioButton("別のPDF / 画像ファイルを選ぶ", src_group)
        src_bg = QButtonGroup(self)
        src_bg.addButton(self.src_active_rb)
        src_bg.addButton(self.src_file_rb)
        self.src_pick_btn = QPushButton("ファイル選択...", src_group)
        self.src_pick_btn.clicked.connect(self._pick_external_file)
        self.src_info_lbl = QLabel("", src_group)
        self.src_info_lbl.setStyleSheet("color: #4B5B6E; font-size: 8.3pt;")
        if self._active_tab_images:
            self.src_active_rb.setChecked(True)
        else:
            self.src_active_rb.setEnabled(False)
            self.src_file_rb.setChecked(True)
        self.src_active_rb.toggled.connect(self._sync_source_ui)
        sg.addWidget(self.src_active_rb)
        sg.addWidget(self.src_file_rb)
        sg.addWidget(self.src_pick_btn)
        sg.addWidget(self.src_info_lbl, 1)
        layout.addWidget(src_group)

        # 対象ファイル事前解析＆自動設定バー
        auto_bar = QFrame(self)
        auto_bar.setStyleSheet("QFrame { background-color: #F0FDF9; border: 1px solid #99E0CF; border-radius: 6px; }")
        abl = QHBoxLayout(auto_bar)
        abl.setContentsMargins(10, 5, 10, 5)
        abl.setSpacing(8)
        self.auto_cfg_lbl = QLabel("対象ファイルを選ぶと特徴を事前解析し、おすすめ設定を自動適用します。", auto_bar)
        self.auto_cfg_lbl.setWordWrap(True)
        self.auto_cfg_lbl.setStyleSheet("border: none; background: transparent; color: #0F5E57; font-size: 8.4pt;")
        self.auto_cfg_btn = QPushButton("このファイルに合わせて自動設定", auto_bar)
        self.auto_cfg_btn.setIcon(get_svg_icon("sparkles", color="#0F766E", size=13))
        self.auto_cfg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_cfg_btn.setToolTip("現在の対象ファイルを再解析し、薄鉛筆・傾き・影・表形式・テキストPDF有無に応じておすすめ設定を自動選択します（完全オフライン）。")
        self.auto_cfg_btn.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #0F5E57; border: 1px solid #5FB3A2; "
            "border-radius: 4px; font-weight: bold; padding: 3px 10px; font-size: 8.4pt; }"
            "QPushButton:hover { background-color: #CCFBF1; border-color: #0F766E; }"
        )
        self.auto_cfg_btn.clicked.connect(lambda: self._apply_auto_recommended_settings(notify=True))
        abl.addWidget(self.auto_cfg_lbl, 1)
        abl.addWidget(self.auto_cfg_btn)
        layout.addWidget(auto_bar)

        # 2. OCRエンジン & 画像補正
        opt_row = QHBoxLayout()
        opt_row.setSpacing(8)

        eng_group = QGroupBox("2. 文字認識（OCR）方式", self)
        el = QVBoxLayout(eng_group)
        el.setSpacing(4)
        self.eng_rapid_rb = QRadioButton("RapidOCR 高精度日本語（オフライン・無料・推奨）", eng_group)
        self.eng_win_rb = QRadioButton("Windows標準OCR（軽量・オフライン・APIキー不要）", eng_group)
        eng_bg = QButtonGroup(self)
        eng_bg.addButton(self.eng_rapid_rb)
        eng_bg.addButton(self.eng_win_rb)
        if self._rapidocr_ok:
            self.eng_rapid_rb.setChecked(True)
        else:
            self.eng_rapid_rb.setEnabled(False)
            self.eng_rapid_rb.setToolTip("RapidOCR が未導入のため利用できません。")
            self.eng_win_rb.setChecked(True)
        self.eng_rapid_rb.toggled.connect(self._sync_engine_ui)
        self.eng_win_rb.toggled.connect(self._sync_engine_ui)
        el.addWidget(self.eng_rapid_rb)
        rapid_row = QHBoxLayout()
        rapid_row.setContentsMargins(16, 0, 0, 0)
        rapid_row.addWidget(QLabel("精度:", eng_group))
        self.rapid_model_combo = QComboBox(eng_group)
        from hmi_app.v34_rapidocr import RAPIDOCR_MODEL_PRESETS
        for key, label, _det, _rec, _lim in RAPIDOCR_MODEL_PRESETS:
            self.rapid_model_combo.addItem(label, key)
        self.rapid_model_combo.setToolTip(
            "「標準・高速（small）」は本体内蔵・完全オフラインで高速です。\n"
            "「rec=medium」「det+rec=medium」はさらに高精度ですが、初回のみモデルを取得してキャッシュします（2回目以降はオフライン動作）。"
        )
        rapid_row.addWidget(self.rapid_model_combo, 1)
        el.addLayout(rapid_row)
        el.addWidget(self.eng_win_rb)

        win_row = QHBoxLayout()
        win_row.setContentsMargins(16, 0, 0, 0)
        win_row.addWidget(QLabel("認識言語:", eng_group))
        self.win_lang_combo = QComboBox(eng_group)
        langs = list_windows_ocr_languages()
        if langs:
            for tag, name in langs:
                self.win_lang_combo.addItem(f"{name} ({tag})", tag)
            ja_idx = next((i for i, (t, _) in enumerate(langs) if t.lower().startswith("ja")), 0)
            self.win_lang_combo.setCurrentIndex(ja_idx)
        else:
            self.win_lang_combo.addItem("日本語 (ja)", "ja")
            self.win_lang_combo.addItem("英語 (en-US)", "en-US")
        win_row.addWidget(self.win_lang_combo, 1)
        el.addLayout(win_row)
        el.addStretch(1)
        opt_row.addWidget(eng_group, 3)

        pre_group = QGroupBox("3. 認識前の自動補正", self)
        pl = QVBoxLayout(pre_group)
        pl.setContentsMargins(10, 7, 10, 7)
        pl.setSpacing(5)
        pre_grid = QGridLayout()
        pre_grid.setHorizontalSpacing(10)
        pre_grid.setVerticalSpacing(4)
        self.chk_shadow = QCheckBox("影・照明ムラを除去", pre_group)
        self.chk_shadow.setToolTip("背景が白いデジタル資料は細文字が潰れないよう自動緩和します。")
        self.chk_contrast = QCheckBox("くっきり強調", pre_group)
        self.chk_contrast.setToolTip("スキャン・撮影画像のコントラストを強調します（白背景資料は自動緩和）。")
        self.chk_pencil_boost = QCheckBox("薄い鉛筆・薄文字を濃くする", pre_group)
        self.chk_pencil_boost.setToolTip("背景の白さを壊さずに、薄い鉛筆書きや薄コピー文字だけを引き締めて読みやすくします。")
        self.chk_thicken_pencil = QCheckBox("薄い鉛筆線を少し太らせる", pre_group)
        self.chk_thicken_pencil.setToolTip("濃い印刷文字は潰さず、細く途切れやすい薄い鉛筆ストロークだけをわずかに補強します。")
        self.chk_deskew = QCheckBox("傾きを自動補正する", pre_group)
        self.chk_deskew.setToolTip("わずかに傾いたスキャン画像を水平に直してから認識・罫線検出します（二重線防止に有効）。")
        self.chk_high_res = QCheckBox("小文字を拡大・分割認識", pre_group)
        self.chk_disable_cls = QCheckBox("上下反転の誤判定を防ぐ", pre_group)
        self.chk_disable_cls.setToolTip("短い手書き数字などが180度逆向きと誤判定されて崩れる現象（例: 24366→99mh<）を防ぎます。")
        self.chk_native_pdf = QCheckBox("テキストPDFは内蔵文字を使用", pre_group)
        self.chk_native_pdf.setToolTip("文字データ入りPDF（Excel/Word出力等）はOCRを通さず、誤字ゼロで文字と罫線を直接抽出します。")
        pre_grid.addWidget(self.chk_shadow, 0, 0)
        pre_grid.addWidget(self.chk_contrast, 0, 1)
        pre_grid.addWidget(self.chk_pencil_boost, 1, 0)
        pre_grid.addWidget(self.chk_thicken_pencil, 1, 1)
        pre_grid.addWidget(self.chk_deskew, 2, 0)
        pre_grid.addWidget(self.chk_high_res, 2, 1)
        pre_grid.addWidget(self.chk_disable_cls, 3, 0)
        pre_grid.addWidget(self.chk_native_pdf, 3, 1)
        pl.addLayout(pre_grid)
        pl.addStretch(1)
        self.run_btn = QPushButton("文字認識を実行", pre_group)
        self.run_btn.setIcon(get_svg_icon("scan_text", color="#FFFFFF", size=14))
        self.run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_btn.setStyleSheet(
            "QPushButton { background-color: #005FB8; color: #FFFFFF; border: 1px solid #004E98; "
            "border-radius: 5px; font-weight: bold; padding: 6px 14px; font-size: 9.2pt; }"
            "QPushButton:hover { background-color: #004E98; }"
            "QPushButton:disabled { background-color: #B4C3D4; border-color: #A5B4C5; }"
        )
        self.run_btn.clicked.connect(self._start_ocr)
        pl.addWidget(self.run_btn)
        opt_row.addWidget(pre_group, 3)
        layout.addLayout(opt_row)

        # 進捗バー
        prog_row = QHBoxLayout()
        self.prog_bar = QProgressBar(self)
        self.prog_bar.setRange(0, 100)
        self.prog_bar.setValue(0)
        self.prog_bar.hide()
        self.prog_lbl = QLabel("", self)
        self.prog_lbl.setStyleSheet("color: #163B65; font-size: 8.4pt;")
        self.cancel_ocr_btn = QPushButton("中止", self)
        self.cancel_ocr_btn.clicked.connect(self._cancel_ocr)
        self.cancel_ocr_btn.hide()
        prog_row.addWidget(self.prog_bar, 1)
        prog_row.addWidget(self.prog_lbl)
        prog_row.addWidget(self.cancel_ocr_btn)
        layout.addLayout(prog_row)

        # 4. 認識結果の確認・修正エリア（元画像見比べ付き）
        rev_group = QGroupBox("4. 認識結果の確認・手直し（保存前に修正できます）", self)
        rl = QVBoxLayout(rev_group)
        rl.setSpacing(5)
        nav_row = QHBoxLayout()
        self.prev_p_btn = QPushButton("◀ 前のページ", rev_group)
        self.prev_p_btn.clicked.connect(lambda: self._switch_review_page(-1))
        self.page_lbl = QLabel("ページ: - / -", rev_group)
        self.page_lbl.setStyleSheet("font-weight: bold; color: #163B65;")
        self.next_p_btn = QPushButton("次のページ ▶", rev_group)
        self.next_p_btn.clicked.connect(lambda: self._switch_review_page(1))
        self.chk_compare_preview = QCheckBox("元画像を見比べ", rev_group)
        self.chk_compare_preview.setToolTip("右側に元画像の該当行を拡大・赤枠表示して、誤読を素早く見比べながら修正できます。")
        self.chk_compare_preview.toggled.connect(self._sync_compare_preview_visibility)
        self.chk_highlight_low_conf = QCheckBox("要確認行を強調", rev_group)
        self.chk_highlight_low_conf.setToolTip("RapidOCRの信頼度が低い行（78%未満）を淡い黄色で強調表示します。")
        self.chk_highlight_low_conf.toggled.connect(self._update_low_conf_highlights)
        self.copy_txt_btn = QPushButton("全文字をコピー", rev_group)
        self.copy_txt_btn.clicked.connect(self._copy_all_text)
        self.save_txt_btn = QPushButton("TXT保存...", rev_group)
        self.save_txt_btn.clicked.connect(self._save_as_txt)
        nav_row.addWidget(self.prev_p_btn)
        nav_row.addWidget(self.page_lbl)
        nav_row.addWidget(self.next_p_btn)
        nav_row.addSpacing(8)
        nav_row.addWidget(self.chk_compare_preview)
        nav_row.addWidget(self.chk_highlight_low_conf)
        nav_row.addStretch(1)
        nav_row.addWidget(self.copy_txt_btn)
        nav_row.addWidget(self.save_txt_btn)
        rl.addLayout(nav_row)

        post_row = QHBoxLayout()
        post_row.setSpacing(10)
        self.chk_clean_num_noise = QCheckBox("数値列のゴミ記号除去（例: .24369→24369）", rev_group)
        self.chk_clean_num_noise.setToolTip("大部分が4桁以上の数値列（整理番号等）の先頭・末尾に付いた点やゴミ記号だけを安全に取り除きます。")
        self.chk_clean_num_noise.toggled.connect(self._on_postprocess_option_toggled)
        self.chk_use_custom_dict = QCheckBox("用語・誤認識辞書を適用", rev_group)
        self.chk_use_custom_dict.setToolTip("自分で登録した「誤認識→正しい表記」辞書を認識結果へ反映します。")
        self.chk_use_custom_dict.toggled.connect(self._on_postprocess_option_toggled)
        self.dict_edit_btn = QPushButton("", rev_group)
        self.dict_edit_btn.setToolTip("よく使う専門用語や誤認識の置換ルールを自由に編集できます（設定保存で次回起動時も保持）。")
        self.dict_edit_btn.clicked.connect(self._open_custom_dict_dialog)
        self.low_conf_lbl = QLabel("", rev_group)
        self.low_conf_lbl.setStyleSheet("color: #64748B; font-size: 8.1pt;")
        post_row.addWidget(self.chk_clean_num_noise)
        post_row.addWidget(self.chk_use_custom_dict)
        post_row.addWidget(self.dict_edit_btn)
        post_row.addStretch(1)
        post_row.addWidget(self.low_conf_lbl)
        rl.addLayout(post_row)
        self._update_dict_button_label()

        rev_body = QHBoxLayout()
        rev_body.setSpacing(8)
        self.text_edit = QPlainTextEdit(rev_group)
        self.text_edit.setPlaceholderText("「文字認識を実行」を押すと、各ページの認識結果がここに表示されます。行をクリックすると右側に元画像の該当箇所が表示されます。")
        self.text_edit.textChanged.connect(self._on_text_edited)
        self.text_edit.cursorPositionChanged.connect(self._update_compare_preview)
        rev_body.addWidget(self.text_edit, 5)

        self.compare_frame = QFrame(rev_group)
        self.compare_frame.setFixedWidth(280)
        self.compare_frame.setStyleSheet("QFrame { background-color: #F8FAFC; border: 1px solid #CFD8E3; border-radius: 5px; }")
        cfl = QVBoxLayout(self.compare_frame)
        cfl.setContentsMargins(6, 5, 6, 5)
        cfl.setSpacing(4)
        self.compare_title_lbl = QLabel("元画像見比べ（行をクリック）", self.compare_frame)
        self.compare_title_lbl.setStyleSheet("border: none; background: transparent; color: #364B63; font-size: 8.1pt; font-weight: bold;")
        self.compare_img_lbl = QLabel("認識後にここへ元画像を表示します", self.compare_frame)
        self.compare_img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.compare_img_lbl.setWordWrap(True)
        self.compare_img_lbl.setStyleSheet("border: none; background: transparent; color: #64748B; font-size: 8.1pt;")
        cfl.addWidget(self.compare_title_lbl)
        cfl.addWidget(self.compare_img_lbl, 1)
        rev_body.addWidget(self.compare_frame)
        rl.addLayout(rev_body, 1)
        layout.addWidget(rev_group, 1)

        # 5. 新しいPDFの出力形式
        out_group = QGroupBox("5. 新しいPDFの出力形式", self)
        ol = QVBoxLayout(out_group)
        ol.setContentsMargins(10, 8, 10, 8)
        ol.setSpacing(6)
        self.out_vector_rb = QRadioButton("活字・罫線PDF（おすすめ：元画像は貼らず、活字と整った線・枠・丸・矢印で白紙に再構成）", out_group)
        self.out_clean_rb = QRadioButton("清書テキストPDF（修正した文字だけを上から順に文章組版）", out_group)
        self.out_searchable_rb = QRadioButton("検索・コピー可能PDF（元の画像をそのまま残し透明テキストを付与）", out_group)
        out_bg = QButtonGroup(self)
        out_bg.addButton(self.out_vector_rb)
        out_bg.addButton(self.out_clean_rb)
        out_bg.addButton(self.out_searchable_rb)
        self.out_vector_rb.toggled.connect(self._sync_output_ui)
        self.out_clean_rb.toggled.connect(self._sync_output_ui)
        self.out_searchable_rb.toggled.connect(self._sync_output_ui)
        ol.addWidget(self.out_vector_rb)
        ol.addWidget(self.out_clean_rb)
        ol.addWidget(self.out_searchable_rb)

        vec_grid = QGridLayout()
        vec_grid.setContentsMargins(18, 4, 0, 2)
        vec_grid.setHorizontalSpacing(14)
        vec_grid.setVerticalSpacing(6)
        self.vec_shapes_chk = QCheckBox("罫線・枠・丸・矢印を線画化", out_group)
        self.vec_shapes_chk.toggled.connect(self._sync_output_ui)
        self.vec_merge_grid_chk = QCheckBox("二重線を統合・横線を端まで通す", out_group)
        self.vec_merge_grid_chk.setToolTip("わずかな傾きや途中切れで2〜3本にズレた縦・横罫線を1本へ統合し、表の横線を端まで揃えます。")
        self.vec_align_chk = QCheckBox("行・左端を整列", out_group)
        self.vec_uniform_fs_chk = QCheckBox("行間隔に合わせ文字サイズ均一化", out_group)
        self.vec_uniform_fs_chk.setToolTip("手書き数字の特大化や狭い文字の極小化を抑え、表全体を読みやすい文字サイズに揃えます。")
        self.vec_ditto_chk = QCheckBox("繰り返し記号「〃」を自動復元", out_group)
        self.vec_ditto_chk.setToolTip("同じ列で繰り返される「〃」の誤認識（11 / 1 / \" / 2 等）を安全に復元します（整理番号列は対象外）。")
        self.vec_color_chk = QCheckBox("赤・青インク色を反映", out_group)
        vec_grid.addWidget(self.vec_shapes_chk, 0, 0)
        vec_grid.addWidget(self.vec_merge_grid_chk, 0, 1)
        vec_grid.addWidget(self.vec_align_chk, 0, 2)
        vec_grid.addWidget(self.vec_uniform_fs_chk, 1, 0)
        vec_grid.addWidget(self.vec_ditto_chk, 1, 1)
        vec_grid.addWidget(self.vec_color_chk, 1, 2)
        ol.addLayout(vec_grid)

        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(18, 2, 0, 0)
        self.clean_fs_lbl = QLabel("清書文字サイズ:", out_group)
        self.clean_fs_spin = QSpinBox(out_group)
        self.clean_fs_spin.setRange(7, 20)
        self.clean_fs_spin.setSuffix(" pt")
        self.clean_hdr_chk = QCheckBox("ページ番号ヘッダーを入れる", out_group)
        self.open_after_chk = QCheckBox("保存後に新しいタブで開く", out_group)
        sub_row.addWidget(self.clean_fs_lbl)
        sub_row.addWidget(self.clean_fs_spin)
        sub_row.addWidget(self.clean_hdr_chk)
        sub_row.addStretch(1)
        sub_row.addWidget(self.open_after_chk)
        ol.addLayout(sub_row)
        layout.addWidget(out_group)

        # 下部ボタン
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.recommend_btn = QPushButton("おすすめ設定に戻す", self)
        self.recommend_btn.setIcon(get_svg_icon("sparkles", color="#0F766E", size=14))
        self.recommend_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recommend_btn.setToolTip("OCR方式・補正・活字/罫線PDFオプション・見比べ表示をすべておすすめ設定へ即座に復元します。")
        self.recommend_btn.setStyleSheet(
            "QPushButton { background-color: #ECFEFF; color: #0F5E63; border: 1px solid #7CC6C9; "
            "border-radius: 5px; font-weight: bold; padding: 6px 13px; font-size: 9pt; }"
            "QPushButton:hover { background-color: #CFFAFE; border-color: #0F766E; }"
        )
        self.recommend_btn.clicked.connect(lambda: self._apply_recommended_settings(notify=True))
        btn_row.addWidget(self.recommend_btn)
        btn_row.addStretch(1)
        self.open_tab_btn = QPushButton("新しいタブで開く", self)
        self.open_tab_btn.setIcon(get_svg_icon("tab_plus", color="#FFFFFF", size=14))
        self.open_tab_btn.setEnabled(False)
        self.open_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_tab_btn.setToolTip("ファイル保存ダイアログを開かずに、変換結果のPDFを新しいタブですぐ開きます（後から Ctrl+S で保存できます）")
        self.open_tab_btn.setStyleSheet(
            "QPushButton { background-color: #005FB8; color: #FFFFFF; border: 1px solid #004E98; "
            "border-radius: 5px; font-weight: bold; padding: 6px 15px; font-size: 9.2pt; }"
            "QPushButton:hover { background-color: #004E98; }"
            "QPushButton:disabled { background-color: #B4C3D4; border-color: #A5B4C5; }"
        )
        self.open_tab_btn.clicked.connect(self._open_in_new_tab)
        self.export_btn = QPushButton("新しいPDFとして保存...", self)
        self.export_btn.setIcon(get_svg_icon("save_as", color="#FFFFFF", size=14))
        self.export_btn.setEnabled(False)
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.setStyleSheet(
            "QPushButton { background-color: #1F6E43; color: #FFFFFF; border: 1px solid #175433; "
            "border-radius: 5px; font-weight: bold; padding: 6px 16px; font-size: 9.2pt; }"
            "QPushButton:hover { background-color: #175433; }"
            "QPushButton:disabled { background-color: #B4C3D4; border-color: #A5B4C5; }"
        )
        self.export_btn.clicked.connect(self._export_pdf)
        close_btn = QPushButton("閉じる", self)
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.open_tab_btn)
        btn_row.addWidget(self.export_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._apply_settings_dict(RECOMMENDED_OCR_SETTINGS)
        self._sync_source_ui()
        self._sync_engine_ui()
        self._sync_output_ui()
        self._sync_review_controls()
        self._sync_compare_preview_visibility()

    def _apply_settings_dict(self, cfg):
        """設定辞書をOCRダイアログの全コントロールへ一括反映する（固定プリセット・自動判定共通）"""
        if cfg["engine"] == "rapidocr" and self._rapidocr_ok:
            self.eng_rapid_rb.setChecked(True)
        else:
            self.eng_win_rb.setChecked(True)

        m_idx = self.rapid_model_combo.findData(cfg["rapidocr_model"])
        if m_idx >= 0:
            self.rapid_model_combo.setCurrentIndex(m_idx)
        ja_idx = next(
            (i for i in range(self.win_lang_combo.count()) if str(self.win_lang_combo.itemData(i) or "").lower().startswith(cfg["win_lang"])),
            0,
        )
        if self.win_lang_combo.count() > 0:
            self.win_lang_combo.setCurrentIndex(ja_idx)

        self.chk_shadow.setChecked(cfg["remove_shadow"])
        self.chk_contrast.setChecked(cfg["enhance_contrast"])
        self.chk_pencil_boost.setChecked(cfg["boost_pencil"])
        self.chk_thicken_pencil.setChecked(cfg["thicken_pencil"])
        self.chk_deskew.setChecked(cfg["auto_deskew"])
        self.chk_high_res.setChecked(cfg["high_res_tile"])
        self.chk_disable_cls.setChecked(cfg["disable_cls"])
        self.chk_native_pdf.setChecked(cfg["use_native_pdf"])
        self.chk_clean_num_noise.setChecked(cfg["clean_num_noise"])
        self.chk_use_custom_dict.setChecked(cfg["use_custom_dict"])
        self.chk_highlight_low_conf.setChecked(cfg["highlight_low_conf"])

        if cfg["output_mode"] == "vector":
            self.out_vector_rb.setChecked(True)
        elif cfg["output_mode"] == "clean":
            self.out_clean_rb.setChecked(True)
        else:
            self.out_searchable_rb.setChecked(True)

        self.vec_shapes_chk.setChecked(cfg["detect_shapes"])
        self.vec_merge_grid_chk.setChecked(cfg["merge_grid"])
        self.vec_align_chk.setChecked(cfg["align_text"])
        self.vec_uniform_fs_chk.setChecked(cfg["uniform_font_size"])
        self.vec_ditto_chk.setChecked(cfg["restore_ditto"])
        self.vec_color_chk.setChecked(cfg["detect_colors"])
        self.clean_fs_spin.setValue(int(cfg["clean_font_size"]))
        self.clean_hdr_chk.setChecked(cfg["clean_header"])
        self.open_after_chk.setChecked(cfg["open_after_save"])
        self.chk_compare_preview.setChecked(cfg["show_compare_preview"])
        self._sync_engine_ui()
        self._sync_output_ui()
        self._sync_compare_preview_visibility()

    def _apply_recommended_settings(self, notify=False):
        """OCR方式・認識前補正・出力形式・各オプション・見比べ表示をすべて固定のおすすめ設定へ即復元する"""
        self._apply_settings_dict(RECOMMENDED_OCR_SETTINGS)
        if notify:
            self.prog_lbl.setText("おすすめ設定に復元しました")

    def _apply_auto_recommended_settings(self, notify=False):
        """現在の対象ファイルを事前解析し、そのファイル向けのおすすめ設定と判定理由を反映する"""
        images, native_pages = self._get_target_sources()
        if not images:
            self.auto_cfg_lbl.setText("対象ファイルを選ぶと特徴を事前解析し、おすすめ設定を自動適用します。")
            self._last_analyzed_source_sig = None
            if notify:
                self.prog_lbl.setText("先に変換するPDFまたは画像ファイルを選択してください")
            return None
        from hmi_app.v34_rapidocr import is_rapidocr_model_cached
        self._rec_medium_cached = is_rapidocr_model_cached("rec_medium") if self._rapidocr_ok else False
        plan = analyze_ocr_sources_and_recommend(
            images,
            native_pages,
            rapidocr_ok=self._rapidocr_ok,
            rec_medium_cached=self._rec_medium_cached,
        )
        self._apply_settings_dict(plan["settings"])
        self.auto_cfg_lbl.setText(plan["summary"])
        self._last_analyzed_source_sig = (id(images), len(images), id(images[0]), id(images[-1]))
        if notify:
            self.prog_lbl.setText("ファイルの特徴に合わせて自動設定しました")
        return plan

    def _sync_compare_preview_visibility(self):
        self.compare_frame.setVisible(self.chk_compare_preview.isChecked())
        if self.chk_compare_preview.isChecked():
            self._update_compare_preview()

    def _update_compare_preview(self):
        if not self.chk_compare_preview.isChecked():
            return
        src_imgs, _nat = self._get_target_sources()
        qimg = None
        if 0 <= self._current_page_idx < len(self._processed_images):
            # 傾き補正・鉛筆強調後の認識対象画像を使い、赤枠座標の完全一致と視認性を両立
            qimg = self._processed_images[self._current_page_idx]
        elif 0 <= self._current_page_idx < len(src_imgs):
            qimg = src_imgs[self._current_page_idx]
        if qimg is None or qimg.isNull():
            self.compare_img_lbl.clear()
            self.compare_img_lbl.setText("認識後にここへ元画像を表示します")
            self.compare_title_lbl.setText("元画像見比べ（行をクリック）")
            return

        w, h = qimg.width(), qimg.height()
        line_idx = max(0, self.text_edit.textCursor().blockNumber())
        orig_lines = (
            self._ocr_results[self._current_page_idx].get("lines") or []
            if 0 <= self._current_page_idx < len(self._ocr_results)
            else []
        )
        if 0 <= line_idx < len(orig_lines):
            ln = orig_lines[line_idx]
            lx0, ly0, lx1, ly1 = float(ln["x0"]), float(ln["y0"]), float(ln["x1"]), float(ln["y1"])
            # 対象行の前後を広めに切り抜いて位置関係を保ちながら赤枠ハイライト表示
            span_w = max(0.45, (lx1 - lx0) + 0.16)
            cx = 0.5 * (lx0 + lx1)
            vx0 = max(0.0, min(1.0 - span_w, cx - 0.5 * span_w))
            vx1 = min(1.0, vx0 + span_w)
            vy0 = max(0.0, ly0 - 0.06)
            vy1 = min(1.0, ly1 + 0.06)
            px0, py0 = int(vx0 * w), int(vy0 * h)
            pw, ph = max(24, int((vx1 - vx0) * w)), max(24, int((vy1 - vy0) * h))
            crop = qimg.copy(px0, py0, min(w - px0, pw), min(h - py0, ph)).convertToFormat(QImage.Format.Format_ARGB32)
            p = QPainter(crop)
            hx = int(lx0 * w) - px0
            hy = int(ly0 * h) - py0
            hw = max(8, int((lx1 - lx0) * w))
            hh = max(8, int((ly1 - ly0) * h))
            p.fillRect(hx - 2, hy - 2, hw + 4, hh + 4, QColor(220, 38, 38, 28))
            p.setPen(QPen(QColor("#D32F2F"), max(2, int(round(crop.width() / 220.0)))))
            p.drawRect(hx - 2, hy - 2, hw + 4, hh + 4)
            p.end()
            raw_conf = ln.get("score")
            conf_note = ""
            if isinstance(raw_conf, (int, float)) and math.isfinite(float(raw_conf)):
                pct = int(round(max(0.0, min(1.0, float(raw_conf))) * 100.0))
                conf_note = f"・信頼度{pct}%" + ("・要確認" if float(raw_conf) < _LOW_CONF_THRESHOLD else "")
            self.compare_title_lbl.setText(f"元画像見比べ（{line_idx + 1} 行目{conf_note or 'を強調'}）")
        else:
            crop = qimg
            self.compare_title_lbl.setText("元画像見比べ（ページ全体）")

        pm = QPixmap.fromImage(crop)
        target_w = max(180, self.compare_frame.width() - 14)
        target_h = max(100, self.compare_img_lbl.height() - 4)
        self.compare_img_lbl.setText("")
        self.compare_img_lbl.setPixmap(
            pm.scaled(target_w, target_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )

    def _sync_source_ui(self):
        use_file = self.src_file_rb.isChecked()
        self.src_pick_btn.setEnabled(use_file)
        if use_file:
            if self._external_images:
                self.src_info_lbl.setText(f"選択済み: {self._source_base_name}（{len(self._external_images)} ページ）")
            else:
                self.src_info_lbl.setText("ファイルが未選択です")
        else:
            self.src_info_lbl.setText(f"現在タブ: {len(self._active_tab_images)} ページ")
        images, _nat = self._get_target_sources()
        cur_sig = (id(images), len(images), id(images[0]), id(images[-1])) if images else None
        if cur_sig != self._last_analyzed_source_sig:
            self._apply_auto_recommended_settings(notify=False)

    def _sync_engine_ui(self):
        is_rapid = self.eng_rapid_rb.isChecked()
        is_win = self.eng_win_rb.isChecked()
        self.rapid_model_combo.setEnabled(is_rapid and self._rapidocr_ok)
        self.chk_disable_cls.setEnabled(is_rapid and self._rapidocr_ok)
        self.win_lang_combo.setEnabled(is_win)
        if is_rapid:
            self.chk_high_res.setToolTip("300dpiのPDFページを含む縦長・高密度な表や仕様書をオーバーラップ帯分割して細かい文字の取りこぼしを減らします（完全オフライン・無料）")
        else:
            self.chk_high_res.setToolTip("低解像度画像を自動拡大し、帯分割して細かい文字の認識率を高めます（オフライン・無料）")

    def _update_dict_button_label(self):
        self.dict_edit_btn.setText(f"辞書を編集... ({len(self._custom_dict)}件)")

    def _open_custom_dict_dialog(self):
        dlg = OcrCustomDictDialog(self, entries=self._custom_dict)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._custom_dict = dlg.get_entries()
        self._update_dict_button_label()
        if self._on_custom_dict_changed is not None:
            self._on_custom_dict_changed(list(self._custom_dict))
        if self._raw_ocr_results and self.chk_use_custom_dict.isChecked():
            self._apply_postprocess_from_raw(preserve_manual_edits=True)
            self.prog_lbl.setText(f"用語・誤認識辞書を更新し、認識結果へ反映しました（{len(self._custom_dict)}件）")
        else:
            self.prog_lbl.setText(f"用語・誤認識辞書を更新しました（{len(self._custom_dict)}件）")

    def _on_postprocess_option_toggled(self):
        if self._raw_ocr_results:
            self._apply_postprocess_from_raw(preserve_manual_edits=True)

    def _apply_postprocess_from_raw(self, *, preserve_manual_edits=False):
        if not self._raw_ocr_results:
            return
        from hmi_app.v34_vectorize import cleanup_numeric_column_noise

        use_num = self.chk_clean_num_noise.isChecked()
        use_dict = self.chk_use_custom_dict.isChecked() and bool(self._custom_dict)
        processed_results = []
        new_texts = []
        for idx, raw_res in enumerate(self._raw_ocr_results):
            res_copy = copy.deepcopy(raw_res)
            lines = res_copy.get("lines") or []
            is_nat = bool(res_copy.get("native_pdf"))
            if use_num and (not is_nat) and lines:
                lines = cleanup_numeric_column_noise(lines)
            if use_dict and (not is_nat):
                for ln in lines:
                    ln["text"] = apply_ocr_custom_dict(ln.get("text", ""), self._custom_dict)
            res_copy["lines"] = lines
            rebuilt_txt = "\n".join(str(ln.get("text", "")) for ln in lines) if lines else str(res_copy.get("text", ""))
            if use_dict and (not is_nat) and not lines:
                rebuilt_txt = apply_ocr_custom_dict(rebuilt_txt, self._custom_dict)
            res_copy["text"] = rebuilt_txt
            processed_results.append(res_copy)

            if preserve_manual_edits and idx in self._user_edited_pages and idx < len(self._edited_texts):
                cur_txt = self._edited_texts[idx]
                if use_dict and (not is_nat):
                    cur_txt = apply_ocr_custom_dict(cur_txt, self._custom_dict)
                new_texts.append(cur_txt)
            else:
                new_texts.append(rebuilt_txt)

        self._ocr_results = processed_results
        self._edited_texts = new_texts
        self._load_current_review_text()
        self._update_low_conf_highlights()
        self._update_compare_preview()

    def _update_low_conf_highlights(self):
        if not (0 <= self._current_page_idx < len(self._ocr_results)):
            self.text_edit.setExtraSelections([])
            self.low_conf_lbl.setText("")
            return
        orig_lines = self._ocr_results[self._current_page_idx].get("lines") or []
        scored = [
            ln.get("score")
            for ln in orig_lines
            if isinstance(ln.get("score"), (int, float)) and math.isfinite(float(ln.get("score")))
        ]
        if not scored:
            self.text_edit.setExtraSelections([])
            self.low_conf_lbl.setText("")
            return
        low_indices = [
            i for i, ln in enumerate(orig_lines)
            if isinstance(ln.get("score"), (int, float)) and float(ln.get("score")) < _LOW_CONF_THRESHOLD
        ]
        if low_indices:
            self.low_conf_lbl.setText(f"要確認: {len(low_indices)} 行")
            self.low_conf_lbl.setStyleSheet("color: #92400E; font-weight: bold; font-size: 8.1pt;")
        else:
            self.low_conf_lbl.setText("要確認: 0 行")
            self.low_conf_lbl.setStyleSheet("color: #1F6E43; font-size: 8.1pt;")

        if not self.chk_highlight_low_conf.isChecked() or not low_indices:
            self.text_edit.setExtraSelections([])
            return
        doc = self.text_edit.document()
        if doc is None or doc.blockCount() != len(orig_lines):
            self.text_edit.setExtraSelections([])
            return
        selections = []
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#FEF3C7"))
        fmt.setProperty(QTextFormat.Property.FullWidthSelection, True)
        for i in low_indices:
            blk = doc.findBlockByNumber(i)
            if blk.isValid():
                sel = QTextEdit.ExtraSelection()
                cur = self.text_edit.textCursor()
                cur.setPosition(blk.position())
                sel.cursor = cur
                sel.format = fmt
                selections.append(sel)
        self.text_edit.setExtraSelections(selections)

    def _sync_output_ui(self):
        is_vec = self.out_vector_rb.isChecked()
        is_clean = self.out_clean_rb.isChecked()
        for chk in (
            self.vec_shapes_chk,
            self.vec_merge_grid_chk,
            self.vec_align_chk,
            self.vec_uniform_fs_chk,
            self.vec_ditto_chk,
            self.vec_color_chk,
        ):
            chk.setEnabled(is_vec)
        self.vec_merge_grid_chk.setEnabled(is_vec and self.vec_shapes_chk.isChecked())
        self.clean_fs_lbl.setEnabled(is_clean)
        self.clean_fs_spin.setEnabled(is_clean)
        self.clean_hdr_chk.setEnabled(is_clean)

    def _sync_review_controls(self):
        n = len(self._edited_texts)
        has_res = n > 0
        self.open_tab_btn.setEnabled(has_res)
        self.export_btn.setEnabled(has_res)
        self.copy_txt_btn.setEnabled(has_res)
        self.save_txt_btn.setEnabled(has_res)
        self.prev_p_btn.setEnabled(has_res and self._current_page_idx > 0)
        self.next_p_btn.setEnabled(has_res and self._current_page_idx + 1 < n)
        self.page_lbl.setText(f"ページ: {self._current_page_idx + 1} / {n}" if has_res else "ページ: - / -")

    def _pick_external_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "データ化するPDFまたは画像を選択", self._default_dir, FILE_DIALOG_IMAGE_PDF_FILTER
        )
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()
        imgs = []
        native_pages = []
        if ext == ".pdf":
            pymupdf = _get_pymupdf()
            doc = pymupdf.open(path)
            try:
                if doc.needs_pass:
                    QMessageBox.information(self, "案内", "パスワード保護されたPDFは先にメイン画面で開いてから「現在のタブ全体」を選んでください。")
                    return
                for i in range(len(doc)):
                    pg = doc.load_page(i)
                    imgs.append(_render_pdf_page_for_ocr(pg, target_dpi=_PDF_OCR_DPI, max_dim=_PDF_OCR_MAX_DIM))
                    native_pages.append(extract_native_pdf_page_data(pg))
            finally:
                doc.close()
        else:
            first, count = load_qimage_with_page_count(path, page_index=0)
            if first.isNull():
                QMessageBox.warning(self, "読込エラー", "選択された画像を読み込めませんでした。")
                return
            imgs.append(first)
            native_pages.append(None)
            for i in range(1, count):
                qi, _ = load_qimage_with_page_count(path, page_index=i)
                if not qi.isNull():
                    imgs.append(qi)
                    native_pages.append(None)
        self._external_images = imgs
        self._external_native_pages = native_pages
        self._source_base_name = os.path.splitext(os.path.basename(path))[0] or "document"
        self._default_dir = os.path.dirname(path)
        self._sync_source_ui()

    def _get_target_sources(self):
        if self.src_file_rb.isChecked():
            return self._external_images, self._external_native_pages
        return self._active_tab_images, self._active_tab_native_pages

    def _start_ocr(self):
        images, native_pages = self._get_target_sources()
        if not images:
            QMessageBox.information(self, "案内", "先に変換するPDFまたは画像ファイルを選択してください。")
            return
        engine = "rapidocr" if self.eng_rapid_rb.isChecked() else "windows"

        self.run_btn.setEnabled(False)
        self.open_tab_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self.prog_bar.setRange(0, max(1, len(images)))
        self.prog_bar.setValue(0)
        self.prog_bar.show()
        self.prog_lbl.setText("準備中...")
        self.cancel_ocr_btn.show()

        self._worker = _OcrWorkerThread(
            images,
            engine=engine,
            lang_tag=self.win_lang_combo.currentData() or "ja",
            remove_shadow=self.chk_shadow.isChecked(),
            auto_deskew=self.chk_deskew.isChecked(),
            enhance_contrast=self.chk_contrast.isChecked(),
            boost_pencil=self.chk_pencil_boost.isChecked(),
            thicken_pencil=self.chk_thicken_pencil.isChecked(),
            high_res_tile=self.chk_high_res.isChecked(),
            disable_cls=self.chk_disable_cls.isChecked(),
            rapidocr_model=self.rapid_model_combo.currentData() or "small",
            native_pdf_pages=native_pages,
            use_native_pdf=self.chk_native_pdf.isChecked(),
            parent=self,
        )
        self._worker.progressUpdated.connect(self._on_ocr_progress)
        self._worker.finishedOk.connect(self._on_ocr_finished)
        self._worker.failed.connect(self._on_ocr_failed)
        self._worker.start()

    def _cancel_ocr(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.prog_lbl.setText("中止しています...")
            self.cancel_ocr_btn.setEnabled(False)

    def _finish_worker_ui(self):
        self.run_btn.setEnabled(True)
        self.prog_bar.hide()
        self.cancel_ocr_btn.hide()
        self.cancel_ocr_btn.setEnabled(True)
        self._worker = None

    def _on_ocr_progress(self, cur, tot, msg):
        self.prog_bar.setMaximum(max(1, tot))
        self.prog_bar.setValue(max(0, min(tot, cur)))
        self.prog_lbl.setText(msg)

    def _on_ocr_finished(self, processed_images, results):
        self._processed_images = processed_images
        self._raw_ocr_results = [copy.deepcopy(r) for r in results]
        self._user_edited_pages.clear()
        self._current_page_idx = 0
        self._finish_worker_ui()
        self._apply_postprocess_from_raw(preserve_manual_edits=False)
        total_chars = sum(len(t.replace("\n", "")) for t in self._edited_texts)
        native_cnt = sum(1 for r in self._ocr_results if r.get("native_pdf"))
        nat_note = f" / 内蔵文字直接抽出 {native_cnt}頁" if native_cnt > 0 else ""
        self.prog_lbl.setText(f"認識完了（全 {len(self._ocr_results)} ページ / 約 {total_chars} 文字{nat_note}）— 「新しいタブで開く」または保存できます")
        self._sync_review_controls()

    def _on_ocr_failed(self, err_msg):
        self._finish_worker_ui()
        self.prog_lbl.setText("")
        QMessageBox.warning(self, "文字認識エラー", err_msg)

    def _load_current_review_text(self):
        self.text_edit.blockSignals(True)
        try:
            if 0 <= self._current_page_idx < len(self._edited_texts):
                self.text_edit.setPlainText(self._edited_texts[self._current_page_idx])
            else:
                self.text_edit.clear()
        finally:
            self.text_edit.blockSignals(False)

    def _on_text_edited(self):
        if 0 <= self._current_page_idx < len(self._edited_texts):
            self._edited_texts[self._current_page_idx] = self.text_edit.toPlainText()
            self._user_edited_pages.add(self._current_page_idx)
            self._update_low_conf_highlights()

    def _switch_review_page(self, delta):
        if not self._edited_texts:
            return
        nxt = max(0, min(len(self._edited_texts) - 1, self._current_page_idx + delta))
        if nxt != self._current_page_idx:
            self._current_page_idx = nxt
            self._load_current_review_text()
            self._sync_review_controls()
            self._update_low_conf_highlights()
            self._update_compare_preview()

    def _combined_text(self):
        parts = []
        for i, t in enumerate(self._edited_texts):
            if len(self._edited_texts) > 1:
                parts.append(f"--- ページ {i + 1} ---\n{t}")
            else:
                parts.append(t)
        return "\n\n".join(parts)

    def _copy_all_text(self):
        if not self._edited_texts:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._combined_text())
            self.prog_lbl.setText("全ページの認識文字をクリップボードにコピーしました")

    def _save_as_txt(self):
        if not self._edited_texts:
            return
        default_path = os.path.join(self._default_dir, f"{self._source_base_name}_文字データ.txt")
        path, _ = QFileDialog.getSaveFileName(self, "認識文字をTXT保存", default_path, "テキストファイル (*.txt)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write(self._combined_text())
            self.prog_lbl.setText(f"TXT保存しました: {os.path.basename(path)}")
        except Exception as e:
            QMessageBox.warning(self, "保存エラー", f"TXTファイルを保存できませんでした。\n{e}")

    def _suggested_output_filename(self):
        if self.out_vector_rb.isChecked():
            suffix = "_活字清書"
        elif self.out_searchable_rb.isChecked():
            suffix = "_検索可能"
        else:
            suffix = "_清書"
        return f"{self._source_base_name}{suffix}.pdf"

    def _generate_pdf_to_path(self, out_path):
        if self.out_vector_rb.isChecked():
            from hmi_app.v34_vectorize import build_vector_reconstructed_pdf
            build_vector_reconstructed_pdf(
                out_path,
                self._processed_images,
                self._ocr_results,
                self._edited_texts,
                detect_shapes=self.vec_shapes_chk.isChecked(),
                merge_grid=self.vec_merge_grid_chk.isChecked(),
                align_text=self.vec_align_chk.isChecked(),
                uniform_font_size=self.vec_uniform_fs_chk.isChecked(),
                restore_ditto=self.vec_ditto_chk.isChecked(),
                clean_num_noise=self.chk_clean_num_noise.isChecked(),
                detect_colors=self.vec_color_chk.isChecked(),
            )
        elif self.out_searchable_rb.isChecked():
            build_searchable_pdf(out_path, self._processed_images, self._ocr_results, self._edited_texts)
        else:
            build_clean_text_pdf(
                out_path,
                self._edited_texts,
                title_prefix=self._source_base_name,
                font_size_pt=float(self.clean_fs_spin.value()),
                include_header=self.clean_hdr_chk.isChecked(),
            )

    def _open_in_new_tab(self):
        if not self._edited_texts:
            return
        filename = self._suggested_output_filename()
        tmp_dir = tempfile.mkdtemp(prefix="hmi_ocr_")
        tmp_path = os.path.join(tmp_dir, filename)
        try:
            self._generate_pdf_to_path(tmp_path)
        except Exception as e:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            QMessageBox.critical(self, "PDF生成エラー", f"新しいタブ用のPDF作成に失敗しました。\n{e}")
            return
        self._output_pdf_path = tmp_path
        self._suggested_title = filename
        self._is_temp_output = True
        self._open_after_save = True
        self.accept()

    def _export_pdf(self):
        if not self._edited_texts:
            return
        default_path = os.path.join(self._default_dir, self._suggested_output_filename())
        out_path, _ = QFileDialog.getSaveFileName(self, "データ化した新しいPDFを保存", default_path, "PDF (*.pdf)")
        if not out_path:
            return
        if os.path.splitext(out_path)[1].lower() != ".pdf":
            out_path += ".pdf"
        out_path = os.path.abspath(out_path)
        if self._overwrite_protected_checker is not None and self._overwrite_protected_checker(out_path):
            QMessageBox.warning(
                self,
                "上書き禁止",
                f"「{os.path.basename(out_path)}」は上書き禁止が有効なため上書き保存できません。\n\n別のファイル名を指定してください。",
            )
            return
        if self._existing_path_checker is not None and self._existing_path_checker(out_path):
            QMessageBox.warning(
                self,
                "別のファイル名を指定してください",
                f"「{os.path.basename(out_path)}」は現在タブで開かれています。\n元ファイルを保護するため、別のファイル名で保存してください。",
            )
            return
        try:
            self._generate_pdf_to_path(out_path)
        except Exception as e:
            QMessageBox.critical(self, "PDF生成エラー", f"新しいPDFの作成に失敗しました。\n{e}")
            return
        self._output_pdf_path = out_path
        self._suggested_title = os.path.basename(out_path)
        self._is_temp_output = False
        self._open_after_save = self.open_after_chk.isChecked()
        self.accept()

    def get_output_result(self):
        return self._output_pdf_path, self._open_after_save

    def get_output_metadata(self):
        return {
            "path": self._output_pdf_path,
            "open_in_tab": self._open_after_save,
            "is_temp": self._is_temp_output,
            "display_name": self._suggested_title or os.path.basename(self._output_pdf_path),
            "default_dir": self._default_dir,
        }

    def reject(self):
        self._stop_worker()
        super().reject()

    def closeEvent(self, event):
        self._stop_worker()
        super().closeEvent(event)

    def _stop_worker(self):
        if self._worker is not None and _is_qt_alive(self._worker) and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(1500)


def collect_tab_ocr_sources(main_win, tab):
    """現在のタブの全ページから300dpi相当のQImage一覧と、注釈なしテキストPDFページの直接抽出データを返す"""
    if tab is None:
        return [], []
    white = QColor(Qt.GlobalColor.white)
    total = tab.total_page_count()
    images = []
    native_pages = []

    if tab.is_continuous_active and tab.continuous_page_rects:
        for p_idx, pr in enumerate(tab.continuous_page_rects):
            if tab.current_pdf_doc is not None and p_idx < len(tab.current_pdf_doc):
                has_anno = any(
                    it is not tab.scene.bg_item
                    and it.zValue() >= 0
                    and it.data(0) != "transient_ui"
                    and it.sceneBoundingRect().intersects(pr)
                    for it in tab.scene.items()
                )
                if not has_anno:
                    pg = tab.current_pdf_doc.load_page(p_idx)
                    images.append(_render_pdf_page_for_ocr(pg, target_dpi=_PDF_OCR_DPI, max_dim=_PDF_OCR_MAX_DIM))
                    native_pages.append(extract_native_pdf_page_data(pg))
                    continue
            images.append(main_win._render_scene_region_to_image(tab.scene, pr, white))
            native_pages.append(None)
        return images, native_pages

    if tab.current_pdf_doc is not None and total > 1:
        if tab is main_win._active_doc_tab:
            main_win._stash_current_pdf_page_state()
        for p_idx in range(total):
            st = tab.pdf_page_states.get(p_idx)
            if st is not None:
                if st.get("items"):
                    images.append(main_win._render_state_to_image(st, white))
                    native_pages.append(None)
                    continue
                pm = st.get("bg_pixmap")
                if isinstance(pm, QPixmap) and not pm.isNull():
                    pg = tab.current_pdf_doc.load_page(p_idx)
                    images.append(_render_pdf_page_for_ocr(pg, target_dpi=_PDF_OCR_DPI, max_dim=_PDF_OCR_MAX_DIM))
                    native_pages.append(extract_native_pdf_page_data(pg))
                    continue
            pg = tab.current_pdf_doc.load_page(p_idx)
            images.append(_render_pdf_page_for_ocr(pg, target_dpi=_PDF_OCR_DPI, max_dim=_PDF_OCR_MAX_DIM))
            native_pages.append(extract_native_pdf_page_data(pg))
        return images, native_pages

    if tab.scene is not None and tab.scene.bg_item is not None and not tab.scene.bg_item.pixmap().isNull():
        if tab.scene.annotation_item_count() > 0:
            images.append(main_win._render_scene_to_image(tab.scene, white))
            native_pages.append(None)
        elif tab.current_pdf_doc is not None and len(tab.current_pdf_doc) >= 1:
            pg = tab.current_pdf_doc.load_page(0)
            images.append(_render_pdf_page_for_ocr(pg, target_dpi=_PDF_OCR_DPI, max_dim=_PDF_OCR_MAX_DIM))
            native_pages.append(extract_native_pdf_page_data(pg))
        else:
            images.append(tab.scene.bg_item.pixmap().toImage())
            native_pages.append(None)
    return images, native_pages


def collect_tab_page_qimages(main_win, tab):
    """現在のタブ（画像・PDF単頁/連続・.hwi）の全ページを書き込み済み注釈込みでOCR用QImageへ変換する"""
    images, _native = collect_tab_ocr_sources(main_win, tab)
    return images

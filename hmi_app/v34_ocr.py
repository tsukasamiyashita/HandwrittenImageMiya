"""手書き・スキャンPDF/画像の文字認識（OCR）＆データ化PDF変換機能（Windows標準OCR / 任意Gemini API）"""

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request

from PyQt6.QtCore import QBuffer, QIODevice, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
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

# セッション中のみ保持するGemini APIキー（設定ファイルには一切書き込まない）
_SESSION_GEMINI_API_KEY = ""
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_CJK_SPACE_RE = re.compile(
    r"(?<=[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]) +(?=[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF0-9A-Za-z])"
    r"|(?<=[0-9A-Za-z]) +(?=[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF])"
)
_CJK_CHAR_RE = re.compile(r"[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]")
_GEMINI_MODELS = ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-pro")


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


def run_windows_ocr_batch(qimages, lang_tag="ja", progress_cb=None):
    """複数QImageを1回のWindows標準OCR呼び出しで一括認識し、ページ結果辞書リストを返す"""
    if os.name != "nt":
        raise RuntimeError("Windows標準OCRはWindows環境でのみ利用できます。")
    if not qimages:
        return []
    total = len(qimages)
    with tempfile.TemporaryDirectory() as td:
        img_paths = []
        for idx, qimg in enumerate(qimages):
            if progress_cb is not None and progress_cb(idx, total, f"OCR用画像を準備中... ({idx + 1}/{total})") is False:
                return []
            if qimg.isNull():
                raise RuntimeError(f"{idx + 1} ページ目の画像準備に失敗しました。")
            ocr_img = qimg
            if max(ocr_img.width(), ocr_img.height()) > 2600:
                ocr_img = ocr_img.scaled(
                    2600, 2600,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            p = os.path.join(td, f"page_{idx:04d}.png")
            if not ocr_img.save(p, "PNG"):
                raise RuntimeError(f"{idx + 1} ページ目の画像準備に失敗しました。")
            img_paths.append(p)

        if progress_cb is not None and progress_cb(0, total, f"Windows標準OCRで文字認識中...（全 {total} ページ）") is False:
            return []

        job_path = os.path.join(td, "job.json")
        out_path = os.path.join(td, "result.json")
        ps_path = os.path.join(td, "ocr_batch.ps1")
        with open(job_path, "w", encoding="utf-8") as f:
            json.dump({"lang": str(lang_tag or "ja"), "images": img_paths}, f, ensure_ascii=False)
        with open(ps_path, "w", encoding="utf-8-sig") as f:
            f.write(_WIN_OCR_BATCH_PS)

        timeout_sec = max(60, total * 25)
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

        results = []
        for idx, rp in enumerate(raw_pages):
            w_img = max(1, int(rp.get("width", qimages[idx].width())))
            h_img = max(1, int(rp.get("height", qimages[idx].height())))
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

                # 横方向の隙間が大きい単語群（表の別セル等）を spans として保持し、活字PDF再構成時に列位置を忠実再現する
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
            full_text = "\n".join(x["text"] for x in lines)
            results.append({"width": w_img, "height": h_img, "text": full_text, "lines": lines})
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


def _parse_gemini_ocr_json(raw_text, img_w, img_h):
    """GeminiのJSON応答（失敗時はプレーンテキスト）を行＋正規化座標配列へ変換する"""
    txt = (raw_text or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    try:
        parsed = json.loads(txt)
        raw_lines = parsed.get("lines", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        lines = []
        for entry in raw_lines:
            if not isinstance(entry, dict):
                continue
            lt = str(entry.get("text", "")).strip()
            if not lt:
                continue
            ymin = max(0.0, min(1000.0, float(entry.get("ymin", 0.0))))
            xmin = max(0.0, min(1000.0, float(entry.get("xmin", 0.0))))
            ymax = max(ymin + 8.0, min(1000.0, float(entry.get("ymax", ymin + 24.0))))
            xmax = max(xmin + 8.0, min(1000.0, float(entry.get("xmax", xmin + 200.0))))
            lines.append({
                "text": lt,
                "x0": xmin / 1000.0,
                "y0": ymin / 1000.0,
                "x1": xmax / 1000.0,
                "y1": ymax / 1000.0,
            })
        if lines:
            return {"width": img_w, "height": img_h, "text": "\n".join(x["text"] for x in lines), "lines": lines}
    except Exception:
        pass
    # JSONパース不能時はプレーンテキストを行分割して安全にフォールバック
    plain_lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    n = max(1, len(plain_lines))
    step = 0.88 / n
    lines = [
        {"text": lt, "x0": 0.05, "y0": 0.06 + i * step, "x1": 0.95, "y1": 0.06 + (i + 0.85) * step}
        for i, lt in enumerate(plain_lines)
    ]
    return {"width": img_w, "height": img_h, "text": "\n".join(plain_lines), "lines": lines}


def run_gemini_ocr_batch(qimages, api_key, model="gemini-2.5-flash", progress_cb=None):
    """Gemini Vision REST API（標準ライブラリのみ使用）で手書き・活字を高精度認識する"""
    key = (api_key or "").strip()
    if not key:
        raise RuntimeError("Gemini APIキーを入力してください。")
    mdl = (model or "gemini-2.5-flash").strip()
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent"
    prompt = (
        "画像内のすべての文字（手書き文字・メモ・活字・数字・記号を含む）を上から下の読み順で正確に文字起こししてください。"
        "出力は次のJSON形式のみにしてください（説明文やコードブロック記号は不要）:\n"
        '{"lines":[{"text":"認識した1行の文字列","xmin":0,"ymin":0,"xmax":1000,"ymax":50}]}'
        "\n座標は画像全体に対する0〜1000の相対座標で指定してください。"
    )
    results = []
    total = len(qimages)
    for idx, qimg in enumerate(qimages):
        if progress_cb is not None and progress_cb(idx, total, f"Gemini AIで文字認識中... ({idx + 1}/{total})") is False:
            return results
        jpg_bytes = _qimage_to_jpeg_bytes(qimg, max_edge=2048, quality=88)
        if not jpg_bytes:
            results.append({"width": max(1, qimg.width()), "height": max(1, qimg.height()), "text": "", "lines": []})
            continue
        payload = {
            "contents": [{
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpg_bytes).decode("ascii")}},
                ]
            }],
            "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
        }
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise RuntimeError("Gemini APIキーが無効か、アクセス権限がありません。キーを確認してください。") from e
            if e.code == 429:
                raise RuntimeError("Gemini APIの利用上限（レート制限）に達しました。しばらく待ってから再試行してください。") from e
            detail = e.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"Gemini APIエラー (HTTP {e.code}): {detail}") from e
        except Exception as e:
            raise RuntimeError(f"Gemini APIへの通信に失敗しました。\n{e}") from e

        raw_out = ""
        try:
            cands = resp_data.get("candidates", [])
            if cands:
                parts = cands[0].get("content", {}).get("parts", [])
                raw_out = "".join(str(pt.get("text", "")) for pt in parts)
        except Exception:
            raw_out = ""
        results.append(_parse_gemini_ocr_json(raw_out, max(1, qimg.width()), max(1, qimg.height())))
        if progress_cb is not None:
            progress_cb(idx + 1, total, f"Gemini AI認識完了 ({idx + 1}/{total})")
    return results


def preprocess_image_for_ocr(qimg, *, remove_shadow=True, auto_deskew=False, enhance_contrast=True):
    """スキャン・撮影画像に対してOCR認識率と見た目を向上させる前処理を適用する"""
    if qimg.isNull():
        return qimg
    from hmi_app.v31_enhance import enhance_document_qimage, estimate_document_skew_deg
    skew_deg = 0.0
    if auto_deskew:
        skew_deg = estimate_document_skew_deg(qimg)
        if abs(skew_deg) < 0.3:
            skew_deg = 0.0
    if not (remove_shadow or enhance_contrast or abs(skew_deg) >= 0.3):
        return qimg
    return enhance_document_qimage(
        qimg,
        brightness=1.04 if enhance_contrast else 1.0,
        contrast=1.28 if enhance_contrast else 1.0,
        sharpness=1.25 if enhance_contrast else 1.0,
        autocontrast=False,
        grayscale=False,
        remove_shadow=remove_shadow,
        deskew_deg=skew_deg,
    )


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
                    pg.insert_text((margin_x, y), ln_txt, fontname=fname, fontsize=fs, color=(0.11, 0.14, 0.19))
                y += line_h
        doc.save(output_path, garbage=3, deflate=True)
    finally:
        doc.close()


class _OcrWorkerThread(QThread):
    """UIを固まらせずにOCR前処理＋文字認識を実行するバックグラウンドスレッド"""

    progressUpdated = pyqtSignal(int, int, str)
    finishedOk = pyqtSignal(list, list)
    failed = pyqtSignal(str)

    def __init__(self, source_images, *, engine, lang_tag, api_key, gemini_model, remove_shadow, auto_deskew, enhance_contrast, parent=None):
        super().__init__(parent)
        self._source_images = source_images
        self._engine = engine
        self._lang_tag = lang_tag
        self._api_key = api_key
        self._gemini_model = gemini_model
        self._remove_shadow = remove_shadow
        self._auto_deskew = auto_deskew
        self._enhance_contrast = enhance_contrast
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            total = len(self._source_images)
            processed = []
            for idx, qimg in enumerate(self._source_images):
                if self._cancelled:
                    return
                if self._remove_shadow or self._auto_deskew or self._enhance_contrast:
                    self.progressUpdated.emit(idx, total, f"画像を補正中... ({idx + 1}/{total})")
                    processed.append(
                        preprocess_image_for_ocr(
                            qimg,
                            remove_shadow=self._remove_shadow,
                            auto_deskew=self._auto_deskew,
                            enhance_contrast=self._enhance_contrast,
                        )
                    )
                else:
                    processed.append(qimg)

            def _cb(cur, tot, msg):
                if self._cancelled:
                    return False
                self.progressUpdated.emit(cur, tot, msg)
                return True

            if self._engine == "gemini":
                results = run_gemini_ocr_batch(processed, self._api_key, model=self._gemini_model, progress_cb=_cb)
            else:
                results = run_windows_ocr_batch(processed, lang_tag=self._lang_tag, progress_cb=_cb)

            if self._cancelled:
                return
            self.finishedOk.emit(processed, results)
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
        default_base_name="document",
        default_dir="",
        existing_path_checker=None,
        overwrite_protected_checker=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("手書き・スキャンPDF/画像をデータ化してPDF変換 (OCR)")
        self.setModal(True)
        self.resize(840, 710)
        self.setMinimumSize(720, 560)

        self._active_tab_images = list(active_tab_images or [])
        self._external_images = []
        self._source_base_name = os.path.splitext(os.path.basename(default_base_name or "document"))[0] or "document"
        self._default_dir = default_dir or os.path.expanduser("~")
        self._existing_path_checker = existing_path_checker
        self._overwrite_protected_checker = overwrite_protected_checker
        self._processed_images = []
        self._ocr_results = []
        self._edited_texts = []
        self._current_page_idx = 0
        self._worker = None
        self._output_pdf_path = ""
        self._open_after_save = True
        self._is_temp_output = False
        self._suggested_title = ""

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

        # 2. OCRエンジン & 画像補正
        opt_row = QHBoxLayout()
        opt_row.setSpacing(8)

        eng_group = QGroupBox("2. 文字認識（OCR）方式", self)
        el = QVBoxLayout(eng_group)
        el.setSpacing(5)
        self.eng_win_rb = QRadioButton("Windows標準OCR（オフライン・無料・APIキー不要）", eng_group)
        self.eng_gem_rb = QRadioButton("Gemini AI OCR（崩し字・複雑な手書き向け / 要APIキー）", eng_group)
        self.eng_win_rb.setChecked(True)
        eng_bg = QButtonGroup(self)
        eng_bg.addButton(self.eng_win_rb)
        eng_bg.addButton(self.eng_gem_rb)
        self.eng_win_rb.toggled.connect(self._sync_engine_ui)
        el.addWidget(self.eng_win_rb)

        win_row = QHBoxLayout()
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

        el.addWidget(self.eng_gem_rb)
        gem_form = QFormLayout()
        gem_form.setContentsMargins(16, 0, 0, 0)
        gem_form.setSpacing(4)
        self.gem_key_edit = QLineEdit(eng_group)
        self.gem_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.gem_key_edit.setPlaceholderText("Gemini APIキー（設定ファイルには保存しません）")
        self.gem_key_edit.setText(_SESSION_GEMINI_API_KEY)
        self.gem_model_combo = QComboBox(eng_group)
        self.gem_model_combo.setEditable(True)
        self.gem_model_combo.addItems(list(_GEMINI_MODELS))
        gem_form.addRow("APIキー:", self.gem_key_edit)
        gem_form.addRow("モデル:", self.gem_model_combo)
        el.addLayout(gem_form)
        opt_row.addWidget(eng_group, 3)

        pre_group = QGroupBox("3. 認識前の自動補正", self)
        pl = QVBoxLayout(pre_group)
        pl.setSpacing(5)
        self.chk_shadow = QCheckBox("影・照明ムラを除去（背景を白く整える）", pre_group)
        self.chk_shadow.setChecked(True)
        self.chk_contrast = QCheckBox("くっきり強調（コントラスト・シャープ）", pre_group)
        self.chk_contrast.setChecked(True)
        self.chk_deskew = QCheckBox("傾きを自動補正する", pre_group)
        self.chk_deskew.setChecked(False)
        pl.addWidget(self.chk_shadow)
        pl.addWidget(self.chk_contrast)
        pl.addWidget(self.chk_deskew)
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
        opt_row.addWidget(pre_group, 2)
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

        # 4. 認識結果の確認・修正エリア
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
        self.copy_txt_btn = QPushButton("全文字をコピー", rev_group)
        self.copy_txt_btn.clicked.connect(self._copy_all_text)
        self.save_txt_btn = QPushButton("TXT保存...", rev_group)
        self.save_txt_btn.clicked.connect(self._save_as_txt)
        nav_row.addWidget(self.prev_p_btn)
        nav_row.addWidget(self.page_lbl)
        nav_row.addWidget(self.next_p_btn)
        nav_row.addStretch(1)
        nav_row.addWidget(self.copy_txt_btn)
        nav_row.addWidget(self.save_txt_btn)
        rl.addLayout(nav_row)

        self.text_edit = QPlainTextEdit(rev_group)
        self.text_edit.setPlaceholderText("「文字認識を実行」を押すと、各ページの認識結果がここに表示されます。誤認識した手書き文字はこの欄で直接修正できます。")
        self.text_edit.textChanged.connect(self._on_text_edited)
        rl.addWidget(self.text_edit, 1)
        layout.addWidget(rev_group, 1)

        # 5. 新しいPDFの出力形式
        out_group = QGroupBox("5. 新しいPDFの出力形式", self)
        ol = QVBoxLayout(out_group)
        ol.setSpacing(5)
        self.out_vector_rb = QRadioButton("活字・罫線PDF（おすすめ：元画像は貼らず、活字と整った線・枠・丸・矢印で白紙に再構成）", out_group)
        self.out_clean_rb = QRadioButton("清書テキストPDF（修正した文字だけを上から順に文章組版）", out_group)
        self.out_searchable_rb = QRadioButton("検索・コピー可能PDF（元の画像をそのまま残し透明テキストを付与）", out_group)
        self.out_vector_rb.setChecked(True)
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

        vec_row = QHBoxLayout()
        vec_row.setContentsMargins(18, 2, 0, 0)
        self.vec_shapes_chk = QCheckBox("罫線・枠・丸・矢印を直して線画化", out_group)
        self.vec_shapes_chk.setChecked(True)
        self.vec_align_chk = QCheckBox("行・左端・文字サイズを整列", out_group)
        self.vec_align_chk.setChecked(True)
        self.vec_color_chk = QCheckBox("赤・青インク色を反映", out_group)
        self.vec_color_chk.setChecked(True)
        vec_row.addWidget(self.vec_shapes_chk)
        vec_row.addWidget(self.vec_align_chk)
        vec_row.addWidget(self.vec_color_chk)
        vec_row.addStretch(1)
        ol.addLayout(vec_row)

        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(18, 0, 0, 0)
        self.clean_fs_lbl = QLabel("清書文字サイズ:", out_group)
        self.clean_fs_spin = QSpinBox(out_group)
        self.clean_fs_spin.setRange(7, 20)
        self.clean_fs_spin.setValue(11)
        self.clean_fs_spin.setSuffix(" pt")
        self.clean_hdr_chk = QCheckBox("ページ番号ヘッダーを入れる", out_group)
        self.clean_hdr_chk.setChecked(True)
        self.open_after_chk = QCheckBox("保存後に新しいタブで開く", out_group)
        self.open_after_chk.setChecked(True)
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

        self._sync_source_ui()
        self._sync_engine_ui()
        self._sync_output_ui()
        self._sync_review_controls()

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

    def _sync_engine_ui(self):
        is_win = self.eng_win_rb.isChecked()
        self.win_lang_combo.setEnabled(is_win)
        self.gem_key_edit.setEnabled(not is_win)
        self.gem_model_combo.setEnabled(not is_win)

    def _sync_output_ui(self):
        is_vec = self.out_vector_rb.isChecked()
        is_clean = self.out_clean_rb.isChecked()
        self.vec_shapes_chk.setEnabled(is_vec)
        self.vec_align_chk.setEnabled(is_vec)
        self.vec_color_chk.setEnabled(is_vec)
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
        if ext == ".pdf":
            pymupdf = _get_pymupdf()
            doc = pymupdf.open(path)
            try:
                if doc.needs_pass:
                    QMessageBox.information(self, "案内", "パスワード保護されたPDFは先にメイン画面で開いてから「現在のタブ全体」を選んでください。")
                    return
                for i in range(len(doc)):
                    pg = doc.load_page(i)
                    pm = pg.get_pixmap(dpi=200, alpha=False)
                    qimg = QImage(pm.samples, pm.width, pm.height, pm.stride, QImage.Format.Format_RGB888).copy()
                    imgs.append(qimg)
            finally:
                doc.close()
        else:
            first, count = load_qimage_with_page_count(path, page_index=0)
            if first.isNull():
                QMessageBox.warning(self, "読込エラー", "選択された画像を読み込めませんでした。")
                return
            imgs.append(first)
            for i in range(1, count):
                qi, _ = load_qimage_with_page_count(path, page_index=i)
                if not qi.isNull():
                    imgs.append(qi)
        self._external_images = imgs
        self._source_base_name = os.path.splitext(os.path.basename(path))[0] or "document"
        self._default_dir = os.path.dirname(path)
        self._sync_source_ui()

    def _get_target_images(self):
        return self._external_images if self.src_file_rb.isChecked() else self._active_tab_images

    def _start_ocr(self):
        global _SESSION_GEMINI_API_KEY
        images = self._get_target_images()
        if not images:
            QMessageBox.information(self, "案内", "先に変換するPDFまたは画像ファイルを選択してください。")
            return
        engine = "gemini" if self.eng_gem_rb.isChecked() else "windows"
        api_key = self.gem_key_edit.text().strip()
        if engine == "gemini":
            if not api_key:
                QMessageBox.warning(self, "確認", "Gemini AI OCRを使うにはAPIキーを入力してください。\nオフラインで使いたい場合は「Windows標準OCR」を選択してください。")
                self.gem_key_edit.setFocus()
                return
            _SESSION_GEMINI_API_KEY = api_key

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
            api_key=api_key,
            gemini_model=self.gem_model_combo.currentText().strip() or "gemini-2.5-flash",
            remove_shadow=self.chk_shadow.isChecked(),
            auto_deskew=self.chk_deskew.isChecked(),
            enhance_contrast=self.chk_contrast.isChecked(),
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
        self._ocr_results = results
        self._edited_texts = [r.get("text", "") for r in results]
        self._current_page_idx = 0
        self._finish_worker_ui()
        total_chars = sum(len(t.replace("\n", "")) for t in self._edited_texts)
        self.prog_lbl.setText(f"認識完了（全 {len(results)} ページ / 約 {total_chars} 文字）— 「新しいタブで開く」または保存できます")
        self._load_current_review_text()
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

    def _switch_review_page(self, delta):
        if not self._edited_texts:
            return
        nxt = max(0, min(len(self._edited_texts) - 1, self._current_page_idx + delta))
        if nxt != self._current_page_idx:
            self._current_page_idx = nxt
            self._load_current_review_text()
            self._sync_review_controls()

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
                align_text=self.vec_align_chk.isChecked(),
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


def collect_tab_page_qimages(main_win, tab):
    """現在のタブ（画像・PDF単頁/連続・.hwi）の全ページを書き込み済み注釈込みでOCR用QImageへ変換する"""
    if tab is None:
        return []
    white = QColor(Qt.GlobalColor.white)
    total = tab.total_page_count()
    images = []

    # 連続スクロールPDF表示中は各ページ矩形をシーンから描画し、手書き注釈も認識対象に含める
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
                    pm = pg.get_pixmap(dpi=200, alpha=False)
                    images.append(QImage(pm.samples, pm.width, pm.height, pm.stride, QImage.Format.Format_RGB888).copy())
                    continue
            images.append(main_win._render_scene_region_to_image(tab.scene, pr, white))
        return images

    if tab.current_pdf_doc is not None and total > 1:
        if tab is main_win._active_doc_tab:
            main_win._stash_current_pdf_page_state()
        for p_idx in range(total):
            st = tab.pdf_page_states.get(p_idx)
            if st is not None:
                if st.get("items"):
                    images.append(main_win._render_state_to_image(st, white))
                    continue
                pm = st.get("bg_pixmap")
                if isinstance(pm, QPixmap) and not pm.isNull():
                    images.append(pm.toImage())
                    continue
            pg = tab.current_pdf_doc.load_page(p_idx)
            pm = pg.get_pixmap(dpi=200, alpha=False)
            images.append(QImage(pm.samples, pm.width, pm.height, pm.stride, QImage.Format.Format_RGB888).copy())
        return images

    if tab.scene is not None and tab.scene.bg_item is not None and not tab.scene.bg_item.pixmap().isNull():
        if tab.scene.annotation_item_count() > 0:
            images.append(main_win._render_scene_to_image(tab.scene, white))
        else:
            images.append(tab.scene.bg_item.pixmap().toImage())
    return images

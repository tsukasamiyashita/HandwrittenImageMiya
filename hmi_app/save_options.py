"""名前を付けて保存時の容量調整（形式切替・圧縮・縮小・目標サイズ自動調整）ダイアログと共通処理"""

import json
import os
import re
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from hmi_app.helpers import _is_qt_alive, qimage_to_bytes


SAVE_PRESETS = {
    "high": {
        "label": "高画質（標準）",
        "jpeg_quality": 95,
        "scale_pct": 100,
        "pdf_dpi": 150,
        "pdf_recompress_all": False,
        "grayscale": False,
        "png_max_compress": True,
    },
    "balanced": {
        "label": "バランス",
        "jpeg_quality": 80,
        "scale_pct": 100,
        "pdf_dpi": 150,
        "pdf_recompress_all": True,
        "grayscale": False,
        "png_max_compress": True,
    },
    "light": {
        "label": "軽量",
        "jpeg_quality": 60,
        "scale_pct": 75,
        "pdf_dpi": 120,
        "pdf_recompress_all": True,
        "grayscale": False,
        "png_max_compress": True,
    },
    "min": {
        "label": "最小",
        "jpeg_quality": 40,
        "scale_pct": 50,
        "pdf_dpi": 96,
        "pdf_recompress_all": True,
        "grayscale": False,
        "png_max_compress": True,
    },
}

SAVE_FORMAT_OPTIONS = [
    ("JPEG画像 (.jpg)", ".jpg", "JPEG Image (*.jpg)"),
    ("PNG画像 (.png)", ".png", "PNG Image (*.png)"),
    ("PDF文書 (.pdf)", ".pdf", "PDF Document (*.pdf)"),
    ("プロジェクト (.hwi)", ".hwi", "HandwrittenImage Projects (*.hwi)"),
]

PDF_DPI_STEPS = [72, 96, 120, 150, 200, 300]

_INVALID_FILENAME_RE = re.compile(r'[\\/:*?"<>|]+')
_TRAILING_SIZE_TAG_RE = re.compile(r"_(?:\d+(?:\.\d+)?(?:B|KB|MB))$", re.IGNORECASE)


def format_file_size(num_bytes):
    """バイト数を読みやすい B / KB / MB 表記に変換する"""
    val = max(0.0, float(num_bytes))
    if val < 1024.0:
        return f"{int(round(val))} B"
    if val < 1024.0 * 1024.0:
        return f"{val / 1024.0:.1f} KB" if val < 10 * 1024.0 else f"{round(val / 1024.0)} KB"
    return f"{val / (1024.0 * 1024.0):.2f} MB"


def format_size_tag(num_bytes):
    """ファイル名に付与しやすい短い容量タグ（例: 52KB / 1.2MB）を返す"""
    val = max(0.0, float(num_bytes))
    if val < 1024.0:
        return f"{int(round(val))}B"
    if val < 1024.0 * 1024.0:
        return f"{val / 1024.0:.1f}KB" if val < 10 * 1024.0 else f"{round(val / 1024.0)}KB"
    return f"{val / (1024.0 * 1024.0):.1f}MB"


def build_sized_filename(base_stem, ext, estimated_bytes=None):
    """容量タグを含んだ分かりやすい保存ファイル名（例: report_386KB.pdf）を生成する"""
    clean_ext = ext if str(ext).startswith(".") else f".{ext}"
    clean_ext = clean_ext.lower()
    stem = _INVALID_FILENAME_RE.sub("_", str(base_stem or "")).strip(" .")
    if not stem:
        stem = "untitled"
    stem = _TRAILING_SIZE_TAG_RE.sub("", stem).strip(" .") or stem
    if estimated_bytes is not None and estimated_bytes > 0:
        return f"{stem}_{format_size_tag(estimated_bytes)}{clean_ext}"
    return f"{stem}{clean_ext}"


def default_save_options():
    """既定（標準・高画質）の保存オプション辞書を返す"""
    opts = {k: v for k, v in SAVE_PRESETS["high"].items() if k != "label"}
    opts["preset"] = "high"
    return opts


def normalize_save_options(save_opts):
    """任意の保存オプション辞書を安全な範囲へ正規化する"""
    opts = default_save_options()
    if not isinstance(save_opts, dict):
        return opts
    preset = save_opts.get("preset")
    if preset in (*SAVE_PRESETS.keys(), "custom"):
        opts["preset"] = preset
    if "jpeg_quality" in save_opts:
        try:
            opts["jpeg_quality"] = max(20, min(95, int(save_opts["jpeg_quality"])))
        except (TypeError, ValueError):
            pass
    if "scale_pct" in save_opts:
        try:
            opts["scale_pct"] = max(25, min(100, int(save_opts["scale_pct"])))
        except (TypeError, ValueError):
            pass
    if "pdf_dpi" in save_opts:
        try:
            opts["pdf_dpi"] = max(72, min(300, int(save_opts["pdf_dpi"])))
        except (TypeError, ValueError):
            pass
    if "pdf_recompress_all" in save_opts:
        opts["pdf_recompress_all"] = bool(save_opts["pdf_recompress_all"])
    if "grayscale" in save_opts:
        opts["grayscale"] = bool(save_opts["grayscale"])
    if "png_max_compress" in save_opts:
        opts["png_max_compress"] = bool(save_opts["png_max_compress"])
    return opts


def transform_image_for_save(image, *, scale_pct=100, grayscale=False, target_size=None):
    """保存オプションに応じてQImageのリサイズと透過保持グレースケール変換を適用する"""
    if image is None or image.isNull():
        return image
    out = image
    if target_size is not None:
        tw = max(1, int(target_size[0]))
        th = max(1, int(target_size[1]))
        if tw < out.width() or th < out.height():
            out = out.scaled(
                tw,
                th,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
    elif int(scale_pct) < 100:
        pct = max(25, min(100, int(scale_pct))) / 100.0
        nw = max(1, round(out.width() * pct))
        nh = max(1, round(out.height() * pct))
        if nw < out.width() or nh < out.height():
            out = out.scaled(
                nw,
                nh,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
    if grayscale:
        if out.hasAlphaChannel():
            straight = out.convertToFormat(QImage.Format.Format_ARGB32)
            gray = straight.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(QImage.Format.Format_ARGB32)
            gp = QPainter(gray)
            try:
                gp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                gp.drawImage(0, 0, straight)
            finally:
                gp.end()
            out = gray
        else:
            out = out.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(QImage.Format.Format_RGB32)
    return out


class SaveOptionsDialog(QDialog):
    """ライトモード固定の保存サイズ・画質設定ダイアログ（形式切替・容量タグ付きファイル名案・目標自動調整）"""

    def __init__(
        self,
        parent,
        file_path="",
        save_ext=".jpg",
        *,
        base_stem="",
        base_size_bytes=None,
        pixel_size=None,
        total_pages=1,
        has_unmodified_pdf_pages=False,
        estimator=None,
        is_batch=False,
        allow_format_select=False,
        format_provider_factory=None,
    ):
        super().__init__(parent)
        self._file_path = file_path
        self._save_ext = str(save_ext or ".jpg").lower()
        if self._save_ext == ".jpeg":
            self._save_ext = ".jpg"
        self._base_stem = base_stem or (
            os.path.splitext(os.path.basename(file_path))[0] if file_path else "untitled"
        )
        self._allow_format_select = bool(allow_format_select)
        self._format_provider_factory = format_provider_factory
        self._provider_cache = {}
        self._base_size_bytes = int(base_size_bytes) if (base_size_bytes and base_size_bytes > 0) else None
        self._pixel_size = pixel_size
        self._total_pages = max(1, int(total_pages))
        self._has_unmodified_pdf_pages = bool(has_unmodified_pdf_pages)
        self._estimator = estimator
        self._is_batch = bool(is_batch)
        self._syncing = False
        self._is_closing_dlg = False
        self._last_estimated_bytes = None
        self._controls = {}

        self.setWindowTitle("容量を変更して保存")
        self.setModal(True)
        self.setFixedWidth(548)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        # ヘッダー
        header = QFrame(self)
        header.setObjectName("saveOptionsHeader")
        header.setStyleSheet(
            "QFrame#saveOptionsHeader { background-color: #EAF3FC; border: 1px solid #C5DCF5; border-radius: 6px; }"
        )
        hl = QVBoxLayout(header)
        hl.setContentsMargins(12, 8, 12, 8)
        hl.setSpacing(4)
        self._page_badge = None
        if self._allow_format_select:
            title_lbl = QLabel("保存する形式と容量を設定してください", header)
            title_lbl.setStyleSheet("border: none; background: transparent; color: #163B65; font-size: 10pt; font-weight: bold;")
            hl.addWidget(title_lbl)

            fmt_row = QHBoxLayout()
            fmt_row.setSpacing(8)
            fmt_lbl = QLabel("保存形式:", header)
            fmt_lbl.setStyleSheet("border: none; background: transparent; color: #1B2430; font-size: 9pt; font-weight: bold;")
            self.format_combo = QComboBox(header)
            for label, ext_id, _ in SAVE_FORMAT_OPTIONS:
                self.format_combo.addItem(label, ext_id)
            cur_f_idx = self.format_combo.findData(self._save_ext)
            self.format_combo.setCurrentIndex(cur_f_idx if cur_f_idx >= 0 else 0)
            self.format_combo.currentIndexChanged.connect(self._on_format_changed)
            fmt_row.addWidget(fmt_lbl)
            fmt_row.addWidget(self.format_combo, 1)
            self._page_badge = QLabel("", header)
            self._page_badge.setStyleSheet("border: none; background: transparent; color: #3A5575; font-size: 8.5pt;")
            fmt_row.addWidget(self._page_badge)
            hl.addLayout(fmt_row)
        else:
            self.format_combo = None
            name_lbl = QLabel(os.path.basename(file_path), header)
            name_lbl.setStyleSheet("border: none; background: transparent; color: #163B65; font-size: 10pt; font-weight: bold;")
            page_txt = f" / 全 {self._total_pages} ページ" if self._total_pages > 1 else ""
            batch_txt = "（まとめ保存）" if self._is_batch else ""
            ext_label_map = {ext_id: label for label, ext_id, _ in SAVE_FORMAT_OPTIONS}
            fmt_label = ext_label_map.get(self._save_ext, self._save_ext.upper().lstrip("."))
            sub_lbl = QLabel(f"形式: {fmt_label}{page_txt}{batch_txt}", header)
            sub_lbl.setStyleSheet("border: none; background: transparent; color: #3A5575; font-size: 8.5pt;")
            hl.addWidget(name_lbl)
            hl.addWidget(sub_lbl)
        root.addWidget(header)

        # プリセット選択
        preset_box = QGroupBox("容量プリセット（1クリック切替）", self)
        preset_row = QHBoxLayout(preset_box)
        preset_row.setContentsMargins(10, 12, 10, 8)
        preset_row.setSpacing(6)
        self._preset_group = QButtonGroup(self)
        self._preset_group.setExclusive(True)
        self._preset_buttons = {}
        for key in ("high", "balanced", "light", "min"):
            short_label = "高画質" if key == "high" else SAVE_PRESETS[key]["label"]
            btn = QPushButton(short_label, preset_box)
            btn.setToolTip(SAVE_PRESETS[key]["label"])
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { background-color: #FFFFFF; border: 1px solid #CBD4DF; border-radius: 4px; "
                "  padding: 5px 8px; color: #1B2430; font-weight: normal; }"
                "QPushButton:hover { background-color: #E8F1FA; border-color: #7AAEE0; color: #005FB8; }"
                "QPushButton:checked { background-color: #005FB8; border-color: #004E98; color: #FFFFFF; font-weight: bold; }"
            )
            btn.clicked.connect(lambda _c=False, k=key: self._apply_preset(k))
            self._preset_group.addButton(btn)
            preset_row.addWidget(btn, 1)
            self._preset_buttons[key] = btn
        self._preset_buttons["high"].setChecked(True)
        root.addWidget(preset_box)

        # 詳細設定（形式別に重なりゼロのQStackedWidgetで切替）
        detail_box = QGroupBox("詳細設定", self)
        detail_outer = QVBoxLayout(detail_box)
        detail_outer.setContentsMargins(8, 10, 8, 8)
        self._detail_stack = QStackedWidget(detail_box)
        self._stack_index = {}

        for ext_key in (".jpg", ".png", ".pdf", ".hwi"):
            page_w = self._build_detail_page(ext_key)
            self._stack_index[ext_key] = self._detail_stack.addWidget(page_w)
        detail_outer.addWidget(self._detail_stack)
        root.addWidget(detail_box)

        # 目標容量自動調整（品質または縮小調整が効く形式のみ表示）
        self.fit_box = QGroupBox("目標容量以下に自動調整（任意）", self)
        fit_row = QHBoxLayout(self.fit_box)
        fit_row.setContentsMargins(12, 12, 12, 8)
        fit_row.setSpacing(6)
        self.target_spin = QDoubleSpinBox(self.fit_box)
        self.target_spin.setRange(0.1, 9999.0)
        self.target_spin.setDecimals(1)
        self.target_spin.setSingleStep(0.5)
        self.target_spin.setValue(1.0)
        self.target_spin.setMinimumWidth(82)
        self.target_unit_combo = QComboBox(self.fit_box)
        self.target_unit_combo.addItem("MB", 1024.0 * 1024.0)
        self.target_unit_combo.addItem("KB", 1024.0)
        self.target_unit_combo.setCurrentIndex(0)
        self.auto_fit_btn = QPushButton("目標に合わせる", self.fit_box)
        self.auto_fit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_fit_btn.clicked.connect(self._auto_fit_to_target)
        fit_row.addWidget(QLabel("目標:", self.fit_box))
        fit_row.addWidget(self.target_spin)
        fit_row.addWidget(self.target_unit_combo)
        fit_row.addWidget(QLabel("以下", self.fit_box))
        fit_row.addStretch(1)
        fit_row.addWidget(self.auto_fit_btn)
        root.addWidget(self.fit_box)

        # 容量予測＋ファイル名案カード
        size_card = QFrame(self)
        size_card.setObjectName("saveOptionsSizeCard")
        size_card.setStyleSheet(
            "QFrame#saveOptionsSizeCard { background-color: #FFFFFF; border: 1px solid #D5DBE2; border-radius: 6px; }"
        )
        sc_layout = QVBoxLayout(size_card)
        sc_layout.setContentsMargins(12, 8, 12, 8)
        sc_layout.setSpacing(3)
        self.estimate_lbl = QLabel("保存後の予測サイズ: 計算中...", size_card)
        self.estimate_lbl.setStyleSheet("border: none; font-size: 9.5pt; font-weight: bold; color: #163B65;")
        self.base_lbl = QLabel("", size_card)
        self.base_lbl.setStyleSheet("border: none; font-size: 8.2pt; color: #5E6B7D;")
        self.suggested_name_lbl = QLabel("", size_card)
        self.suggested_name_lbl.setStyleSheet("border: none; font-size: 8.4pt; color: #1B2430;")
        self.fit_status_lbl = QLabel("", size_card)
        self.fit_status_lbl.setWordWrap(True)
        self.fit_status_lbl.setStyleSheet("border: none; font-size: 8.2pt; color: #C66A00;")
        self.fit_status_lbl.hide()
        sc_layout.addWidget(self.estimate_lbl)
        sc_layout.addWidget(self.base_lbl)
        sc_layout.addWidget(self.suggested_name_lbl)
        sc_layout.addWidget(self.fit_status_lbl)
        root.addWidget(size_card)

        # 下部ボタン
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        cancel_btn = QPushButton("キャンセル", self)
        cancel_btn.clicked.connect(self.reject)
        save_label = "💾 保存先を選んで保存..." if self._allow_format_select else "💾 この設定で保存"
        self.save_btn = QPushButton(save_label, self)
        self.save_btn.setDefault(True)
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.setStyleSheet(
            "QPushButton { background-color: #005FB8; color: #FFFFFF; border: 1px solid #004E98; "
            "border-radius: 5px; font-size: 9.5pt; font-weight: bold; padding: 7px 16px; }"
            "QPushButton:hover { background-color: #004E98; }"
        )
        self.save_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

        self._est_timer = QTimer(self)
        self._est_timer.setSingleShot(True)
        self._est_timer.setInterval(150)
        self._est_timer.timeout.connect(self._update_estimate)

        self._load_provider_for_ext(self._save_ext)
        self._sync_stack_for_ext(self._save_ext)
        self._update_dim_label()
        self._update_estimate()

    def _make_slider_spin(self, parent, min_v, max_v, val):
        slider = QSlider(Qt.Orientation.Horizontal, parent)
        slider.setRange(min_v, max_v)
        slider.setValue(val)
        spin = QSpinBox(parent)
        spin.setRange(min_v, max_v)
        spin.setValue(val)
        spin.setSuffix(" %")
        spin.setMinimumWidth(84)
        slider.valueChanged.connect(spin.setValue)
        spin.valueChanged.connect(slider.setValue)
        spin.valueChanged.connect(self._on_manual_change)
        row = QHBoxLayout()
        row.addWidget(slider, 1)
        row.addWidget(spin)
        return row, spin

    def _build_detail_page(self, ext_key):
        page = QWidget(self._detail_stack)
        form = QFormLayout(page)
        form.setContentsMargins(6, 4, 6, 4)
        form.setSpacing(8)
        ctrls = {}

        if ext_key == ".pdf":
            q_row, q_spin = self._make_slider_spin(page, 20, 95, 95)
            dpi_combo = QComboBox(page)
            for dpi in PDF_DPI_STEPS:
                dpi_combo.addItem(f"{dpi} DPI", dpi)
            dpi_combo.setCurrentIndex(dpi_combo.findData(150))
            dpi_combo.currentIndexChanged.connect(self._on_manual_change)
            recomp_cb = QCheckBox("未編集のPDFページも再圧縮して容量を小さくする", page)
            recomp_cb.setChecked(False)
            recomp_cb.toggled.connect(self._on_manual_change)
            gray_cb = QCheckBox("グレースケール（白黒）にしてさらに軽量化", page)
            gray_cb.setChecked(False)
            gray_cb.toggled.connect(self._on_manual_change)
            note = QLabel("※ 画質や解像度を下げるほど容量は小さくなります（文字が粗くならないよう予測サイズをご確認ください）。", page)
            note.setWordWrap(True)
            note.setStyleSheet("color: #5E6B7D; font-size: 8pt;")
            form.addRow("JPEG画質:", q_row)
            form.addRow("解像度:", dpi_combo)
            form.addRow("", recomp_cb)
            form.addRow("", gray_cb)
            form.addRow("", note)
            ctrls.update({"quality_spin": q_spin, "dpi_combo": dpi_combo, "recompress_cb": recomp_cb, "gray_cb": gray_cb})
        elif ext_key == ".jpg":
            q_row, q_spin = self._make_slider_spin(page, 20, 95, 95)
            s_row, s_spin = self._make_slider_spin(page, 25, 100, 100)
            dim_lbl = QLabel("", page)
            dim_lbl.setStyleSheet("color: #5E6B7D; font-size: 8.5pt;")
            gray_cb = QCheckBox("グレースケール（白黒）にしてさらに軽量化", page)
            gray_cb.setChecked(False)
            gray_cb.toggled.connect(self._on_manual_change)
            form.addRow("画質:", q_row)
            form.addRow("サイズ縮小:", s_row)
            form.addRow("", dim_lbl)
            form.addRow("", gray_cb)
            ctrls.update({"quality_spin": q_spin, "scale_spin": s_spin, "dim_lbl": dim_lbl, "gray_cb": gray_cb})
        elif ext_key == ".png":
            s_row, s_spin = self._make_slider_spin(page, 25, 100, 100)
            dim_lbl = QLabel("", page)
            dim_lbl.setStyleSheet("color: #5E6B7D; font-size: 8.5pt;")
            png_cb = QCheckBox("最大圧縮を適用する（画質劣化なし・推奨）", page)
            png_cb.setChecked(True)
            png_cb.toggled.connect(self._on_manual_change)
            gray_cb = QCheckBox("グレースケール（白黒）にしてさらに軽量化", page)
            gray_cb.setChecked(False)
            gray_cb.toggled.connect(self._on_manual_change)
            note = QLabel("※ PNGは無劣化形式のため、さらに大幅に容量を減らしたい場合は JPEG (.jpg) での保存が効果的です。", page)
            note.setWordWrap(True)
            note.setStyleSheet("color: #5E6B7D; font-size: 8pt;")
            form.addRow("サイズ縮小:", s_row)
            form.addRow("", dim_lbl)
            form.addRow("", png_cb)
            form.addRow("", gray_cb)
            form.addRow("", note)
            ctrls.update({"scale_spin": s_spin, "dim_lbl": dim_lbl, "png_max_cb": png_cb, "gray_cb": gray_cb})
        else:  # .hwi
            q_row, q_spin = self._make_slider_spin(page, 20, 95, 95)
            note = QLabel("※ 注釈の再編集精度を保つため、座標サイズは変更せず背景画像の画質のみ調整します。", page)
            note.setWordWrap(True)
            note.setStyleSheet("color: #5E6B7D; font-size: 8pt;")
            form.addRow("背景画質:", q_row)
            form.addRow("", note)
            ctrls.update({"quality_spin": q_spin})

        self._controls[ext_key] = ctrls
        return page

    def _active_controls(self):
        return self._controls.get(self._save_ext, self._controls[".jpg"])

    def _load_provider_for_ext(self, ext_key):
        if self._format_provider_factory is None:
            return
        prov = self._provider_cache.get(ext_key)
        if prov is None:
            prov = self._format_provider_factory(ext_key) or {}
            self._provider_cache[ext_key] = prov
        bs = prov.get("base_size_bytes")
        self._base_size_bytes = int(bs) if (bs and bs > 0) else None
        self._pixel_size = prov.get("pixel_size")
        self._total_pages = max(1, int(prov.get("total_pages", self._total_pages)))
        self._has_unmodified_pdf_pages = bool(prov.get("has_unmodified_pdf_pages", False))
        self._estimator = prov.get("estimator")

    def _sync_stack_for_ext(self, ext_key):
        idx = self._stack_index.get(ext_key, self._stack_index[".jpg"])
        self._detail_stack.setCurrentIndex(idx)
        ctrls = self._active_controls()
        if "recompress_cb" in ctrls:
            ctrls["recompress_cb"].setVisible(self._has_unmodified_pdf_pages)
        if "dim_lbl" in ctrls:
            ctrls["dim_lbl"].setVisible(bool(self._pixel_size))
        if self._page_badge is not None:
            if ext_key in (".pdf", ".hwi"):
                badge_txt = f"全 {self._total_pages} ページ" if self._total_pages > 1 else "1 ページ"
            else:
                badge_txt = "現在の1ページ" if self._total_pages > 1 else "1 ページ"
            self._page_badge.setText(badge_txt)
        self.fit_box.setVisible(ext_key in (".pdf", ".jpg", ".hwi"))
        self.fit_status_lbl.hide()

    def _active_preset_key(self):
        for key, btn in self._preset_buttons.items():
            if btn.isChecked():
                return key
        return "custom"

    def _on_format_changed(self):
        if self.format_combo is None:
            return
        new_ext = self.format_combo.currentData()
        if not new_ext or new_ext == self._save_ext:
            return
        if _is_qt_alive(self._est_timer):
            self._est_timer.stop()
        cur_preset = self._active_preset_key()
        self._save_ext = new_ext
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._load_provider_for_ext(new_ext)
        finally:
            QApplication.restoreOverrideCursor()
        self._sync_stack_for_ext(new_ext)
        if cur_preset in SAVE_PRESETS:
            self._apply_preset(cur_preset)
        else:
            self._update_dim_label()
            self._update_estimate()

    def _apply_preset(self, preset_key):
        cfg = SAVE_PRESETS[preset_key]
        ctrls = self._active_controls()
        self._syncing = True
        try:
            if "quality_spin" in ctrls:
                ctrls["quality_spin"].setValue(int(cfg["jpeg_quality"]))
            if "scale_spin" in ctrls:
                ctrls["scale_spin"].setValue(int(cfg["scale_pct"]))
            if "dpi_combo" in ctrls:
                idx = ctrls["dpi_combo"].findData(int(cfg["pdf_dpi"]))
                if idx >= 0:
                    ctrls["dpi_combo"].setCurrentIndex(idx)
            if "recompress_cb" in ctrls:
                ctrls["recompress_cb"].setChecked(bool(cfg["pdf_recompress_all"]))
            if "png_max_cb" in ctrls:
                ctrls["png_max_cb"].setChecked(bool(cfg["png_max_compress"]))
            if "gray_cb" in ctrls:
                ctrls["gray_cb"].setChecked(bool(cfg["grayscale"]))
            self.fit_status_lbl.hide()
            if preset_key in self._preset_buttons:
                self._preset_buttons[preset_key].setChecked(True)
        finally:
            self._syncing = False
        self._update_dim_label()
        self._update_estimate()

    def _on_manual_change(self):
        if self._syncing:
            return
        self._preset_group.setExclusive(False)
        for btn in self._preset_buttons.values():
            btn.setChecked(False)
        self._preset_group.setExclusive(True)
        self.fit_status_lbl.hide()
        self._update_dim_label()
        if not self._is_closing_dlg and _is_qt_alive(self._est_timer):
            self._est_timer.start()

    def _update_dim_label(self):
        ctrls = self._active_controls()
        dim_lbl = ctrls.get("dim_lbl")
        scale_spin = ctrls.get("scale_spin")
        if dim_lbl is None or scale_spin is None or not self._pixel_size:
            return
        w, h = self._pixel_size
        pct = scale_spin.value() / 100.0
        nw = max(1, round(w * pct))
        nh = max(1, round(h * pct))
        dim_lbl.setText(f"出力サイズ: {w} × {h} px → {nw} × {nh} px")

    def get_selected_format(self):
        return self._save_ext

    def get_estimated_bytes(self):
        return self._last_estimated_bytes

    def get_options(self):
        ctrls = self._active_controls()
        return normalize_save_options({
            "preset": self._active_preset_key(),
            "jpeg_quality": ctrls["quality_spin"].value() if "quality_spin" in ctrls else 95,
            "scale_pct": ctrls["scale_spin"].value() if "scale_spin" in ctrls else 100,
            "pdf_dpi": int(ctrls["dpi_combo"].currentData()) if "dpi_combo" in ctrls else 150,
            "pdf_recompress_all": ctrls["recompress_cb"].isChecked() if "recompress_cb" in ctrls else False,
            "grayscale": ctrls["gray_cb"].isChecked() if "gray_cb" in ctrls else False,
            "png_max_compress": ctrls["png_max_cb"].isChecked() if "png_max_cb" in ctrls else True,
        })

    def _estimate_for(self, opts):
        if self._estimator is None:
            return None, False
        try:
            res = self._estimator(opts)
            if isinstance(res, tuple):
                return res[0], bool(res[1])
            return res, False
        except Exception:
            return None, False

    def _update_estimate(self):
        if self._is_closing_dlg:
            return
        opts = self.get_options()
        est_bytes, is_approx = self._estimate_for(opts)
        self._last_estimated_bytes = est_bytes
        prefix = "約 " if is_approx else ""
        suffix = "（概算）" if is_approx else ""
        if est_bytes is None:
            self.estimate_lbl.setText("保存後の予測サイズ: 計算不可")
            self.estimate_lbl.setStyleSheet("border: none; font-size: 9.5pt; font-weight: bold; color: #5E6B7D;")
            self.base_lbl.setText("")
            self.suggested_name_lbl.setText(f"ファイル名案: {build_sized_filename(self._base_stem, self._save_ext)}")
            return

        if self._base_size_bytes and self._base_size_bytes > 0:
            diff_pct = (est_bytes - self._base_size_bytes) / self._base_size_bytes * 100.0
            if diff_pct <= -1.0:
                delta_txt = f"（{diff_pct:.0f}% 削減）"
                color = "#005FB8"
            elif diff_pct >= 1.0:
                delta_txt = f"（+{diff_pct:.0f}%）"
                color = "#B25E00"
            else:
                delta_txt = "（ほぼ同等）"
                color = "#163B65"
            self.estimate_lbl.setText(f"保存後の予測サイズ: {prefix}{format_file_size(est_bytes)} {delta_txt}{suffix}")
            self.estimate_lbl.setStyleSheet(f"border: none; font-size: 9.5pt; font-weight: bold; color: {color};")
            self.base_lbl.setText(f"元／標準の目安サイズ: {format_file_size(self._base_size_bytes)}")
        else:
            self.estimate_lbl.setText(f"保存後の予測サイズ: {prefix}{format_file_size(est_bytes)}{suffix}")
            self.estimate_lbl.setStyleSheet("border: none; font-size: 9.5pt; font-weight: bold; color: #163B65;")
            self.base_lbl.setText("")
        self.suggested_name_lbl.setText(
            f"ファイル名案: {build_sized_filename(self._base_stem, self._save_ext, est_bytes)}"
        )

    def _auto_fit_to_target(self):
        if self._estimator is None:
            return
        target_bytes = int(round(self.target_spin.value() * float(self.target_unit_combo.currentData())))
        if target_bytes <= 0:
            return

        if _is_qt_alive(self._est_timer):
            self._est_timer.stop()

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            cur_est, _ = self._estimate_for(self.get_options())
            if cur_est is not None and cur_est <= target_bytes:
                self._last_estimated_bytes = cur_est
                self._update_estimate()
                self.fit_status_lbl.setText(f"現在の設定で目標（{format_file_size(target_bytes)} 以下）を満たしています。")
                self.fit_status_lbl.setStyleSheet("border: none; font-size: 8.2pt; color: #2E7D32;")
                self.fit_status_lbl.show()
                return

            found_opts = None
            if self._save_ext == ".pdf":
                base_recomp = bool(self._has_unmodified_pdf_pages)
                best_fallback = None
                for dpi in (150, 120, 96, 72):
                    for q in (90, 80, 70, 60, 50, 40, 30, 20):
                        trial = self.get_options()
                        trial["preset"] = "custom"
                        trial["pdf_dpi"] = dpi
                        trial["jpeg_quality"] = q
                        trial["pdf_recompress_all"] = base_recomp
                        est, _ = self._estimate_for(trial)
                        if est is not None:
                            best_fallback = (est, trial)
                            if est <= target_bytes:
                                found_opts = trial
                                break
                    if found_opts is not None:
                        break
                if found_opts is None and best_fallback is not None:
                    found_opts = best_fallback[1]
            elif self._save_ext == ".jpg":
                best_fallback = None
                for scale in (100, 85, 75, 60, 50, 35, 25):
                    for q in (92, 82, 72, 62, 52, 42, 32, 20):
                        trial = self.get_options()
                        trial["preset"] = "custom"
                        trial["scale_pct"] = scale
                        trial["jpeg_quality"] = q
                        est, _ = self._estimate_for(trial)
                        if est is not None:
                            best_fallback = (est, trial)
                            if est <= target_bytes:
                                found_opts = trial
                                break
                    if found_opts is not None:
                        break
                if found_opts is None and best_fallback is not None:
                    found_opts = best_fallback[1]
            elif self._save_ext == ".hwi":
                best_fallback = None
                for q in (90, 80, 70, 60, 50, 40, 30, 20):
                    trial = self.get_options()
                    trial["preset"] = "custom"
                    trial["jpeg_quality"] = q
                    est, _ = self._estimate_for(trial)
                    if est is not None:
                        best_fallback = (est, trial)
                        if est <= target_bytes:
                            found_opts = trial
                            break
                if found_opts is None and best_fallback is not None:
                    found_opts = best_fallback[1]
        finally:
            QApplication.restoreOverrideCursor()

        if found_opts is None:
            return

        ctrls = self._active_controls()
        self._syncing = True
        try:
            if "quality_spin" in ctrls:
                ctrls["quality_spin"].setValue(int(found_opts["jpeg_quality"]))
            if "scale_spin" in ctrls:
                ctrls["scale_spin"].setValue(int(found_opts["scale_pct"]))
            if "dpi_combo" in ctrls:
                idx = ctrls["dpi_combo"].findData(int(found_opts["pdf_dpi"]))
                if idx >= 0:
                    ctrls["dpi_combo"].setCurrentIndex(idx)
            if "recompress_cb" in ctrls and self._has_unmodified_pdf_pages:
                ctrls["recompress_cb"].setChecked(bool(found_opts["pdf_recompress_all"]))
            self._preset_group.setExclusive(False)
            for btn in self._preset_buttons.values():
                btn.setChecked(False)
            self._preset_group.setExclusive(True)
        finally:
            self._syncing = False

        self._update_dim_label()
        self._update_estimate()
        if self._last_estimated_bytes is not None and self._last_estimated_bytes > target_bytes:
            self.fit_status_lbl.setText(
                f"最小設定でも目標（{format_file_size(target_bytes)}）を上回ります。白黒化や別形式もお試しください。"
            )
            self.fit_status_lbl.setStyleSheet("border: none; font-size: 8.2pt; color: #C62828;")
            self.fit_status_lbl.show()
        else:
            self.fit_status_lbl.setText(f"目標（{format_file_size(target_bytes)} 以下）に自動調整しました。")
            self.fit_status_lbl.setStyleSheet("border: none; font-size: 8.2pt; color: #2E7D32;")
            self.fit_status_lbl.show()

    def accept(self):
        if _is_qt_alive(self._est_timer) and self._est_timer.isActive():
            self._est_timer.stop()
            if not self._is_closing_dlg:
                self._update_estimate()
        self._is_closing_dlg = True
        self._provider_cache.clear()
        super().accept()

    def closeEvent(self, event):
        self._is_closing_dlg = True
        if _is_qt_alive(self._est_timer):
            self._est_timer.stop()
        self._provider_cache.clear()
        super().closeEvent(event)

    def reject(self):
        self._is_closing_dlg = True
        if _is_qt_alive(self._est_timer):
            self._est_timer.stop()
        self._provider_cache.clear()
        super().reject()


def estimate_image_bytes(image, save_ext, save_opts):
    """QImageを保存オプションでメモリエンコードし正確なバイト数を返す"""
    opts = normalize_save_options(save_opts)
    processed = transform_image_for_save(image, scale_pct=opts["scale_pct"], grayscale=opts["grayscale"])
    if save_ext in (".jpg", ".jpeg"):
        return len(qimage_to_bytes(processed, "JPEG", opts["jpeg_quality"]))
    if save_ext == ".png":
        png_q = 0 if opts["png_max_compress"] else -1
        return len(qimage_to_bytes(processed, "PNG", png_q))
    if save_ext == ".bmp":
        return len(qimage_to_bytes(processed, "BMP", -1))
    return len(qimage_to_bytes(processed, "PNG", 0))


def estimate_json_bytes(payload):
    """シリアライズ済み辞書（.hwi）のUTF-8バイト数を算出する"""
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

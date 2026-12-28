"""印刷・印刷プレビュー機能（遅延QtPrintSupport読込・プリンター設定統合・ベクター高精細描画対応）"""

import contextlib
import os
import re
import tempfile
from PyQt6.QtCore import QMarginsF, QRectF, QTimer, Qt
from PyQt6.QtGui import QImage, QPageLayout, QPageSize, QPainter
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
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)
from hmi_app.helpers import _get_pymupdf, _is_qt_alive
from hmi_app.scene import AnnotationScene


_FULLWIDTH_TRANS = str.maketrans(
    "０１２３４５６７８９，、－ー〜～　",
    "0123456789,,---- ",
)

PAPER_SIZE_OPTIONS = [
    ("A4 (210 × 297 mm)", "A4"),
    ("A3 (297 × 420 mm)", "A3"),
    ("A5 (148 × 210 mm)", "A5"),
    ("B4 JIS (257 × 364 mm)", "B4"),
    ("B5 JIS (182 × 257 mm)", "B5"),
    ("Letter (216 × 279 mm)", "Letter"),
    ("Legal (216 × 356 mm)", "Legal"),
]

MARGIN_OPTIONS = [
    ("標準 (10 mm)", 10.0),
    ("狭め (5 mm)", 5.0),
    ("なし (0 mm)", 0.0),
    ("広め (20 mm)", 20.0),
]

SCALE_MODE_OPTIONS = [
    ("用紙に収める（縦横比維持）", "fit"),
    ("大きい場合のみ縮小", "shrink"),
    ("実寸（100%・はみ出し切抜）", "actual"),
]

ORIENTATION_OPTIONS = [
    ("自動（先頭ページに合わせる）", "auto"),
    ("縦向き", "portrait"),
    ("横向き", "landscape"),
]

COLOR_MODE_OPTIONS = [
    ("カラー", "color"),
    ("グレースケール（白黒）", "grayscale"),
]

DUPLEX_OPTIONS = [
    ("しない（片面）", "none"),
    ("両面（長辺とじ）", "long"),
    ("両面（短辺とじ）", "short"),
]

_PDF_FILE_TARGET_ID = "__SAVE_AS_PDF__"
_MAX_PREVIEW_CACHE_ITEMS = 32
_MAX_PRINT_PDF_DIM = 4960


def parse_page_range(text, total_pages):
    """ページ範囲文字列（例: '1-3, 5'、全角対応）を0始まりの重複なし昇順リストへ変換する"""
    if total_pages <= 0:
        raise ValueError("印刷できるページがありません。")
    normalized = str(text or "").translate(_FULLWIDTH_TRANS).strip()
    if not normalized:
        raise ValueError(f"ページ番号を入力してください（例: 1-{total_pages}）。")

    pages = set()
    for part in normalized.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            bounds = token.split("-")
            if len(bounds) != 2 or not bounds[0].strip() or not bounds[1].strip():
                raise ValueError(f"範囲の指定が正しくありません: 「{token}」")
            start_s, end_s = bounds[0].strip(), bounds[1].strip()
            if not (re.fullmatch(r"\d+", start_s) and re.fullmatch(r"\d+", end_s)):
                raise ValueError(f"数字で指定してください: 「{token}」")
            start_i = int(start_s)
            end_i = int(end_s)
            if start_i > end_i:
                raise ValueError(f"開始ページが終了ページより大きいです: 「{token}」")
            if start_i < 1 or end_i > total_pages:
                raise ValueError(f"ページ番号は 1〜{total_pages} の範囲で指定してください。")
            pages.update(range(start_i - 1, end_i))
        else:
            if not re.fullmatch(r"\d+", token):
                raise ValueError(f"数字で指定してください: 「{token}」")
            page_i = int(token)
            if page_i < 1 or page_i > total_pages:
                raise ValueError(f"ページ番号は 1〜{total_pages} の範囲で指定してください。")
            pages.add(page_i - 1)

    if not pages:
        raise ValueError(f"ページ番号を入力してください（例: 1-{total_pages}）。")
    return sorted(pages)


def _qt_page_size(size_key):
    """用紙サイズ識別子からQPageSizeを生成する"""
    mapping = {
        "A4": QPageSize.PageSizeId.A4,
        "A3": QPageSize.PageSizeId.A3,
        "A5": QPageSize.PageSizeId.A5,
        "B4": QPageSize.PageSizeId.JisB4,
        "B5": QPageSize.PageSizeId.JisB5,
        "Letter": QPageSize.PageSizeId.Letter,
        "Legal": QPageSize.PageSizeId.Legal,
    }
    return QPageSize(mapping.get(size_key, QPageSize.PageSizeId.A4))


def _calc_target_rect(dest_w, dest_h, src_w, src_h, phys_w_pt, phys_h_pt, dpi, scale_mode, center):
    """印刷領域内での描画先矩形を算出する"""
    safe_src_w = max(1.0, float(src_w))
    safe_src_h = max(1.0, float(src_h))
    safe_phys_w = max(1.0, float(phys_w_pt))
    safe_phys_h = max(1.0, float(phys_h_pt))
    safe_dpi = max(72.0, float(dpi))

    if scale_mode == "actual":
        draw_w = safe_phys_w * safe_dpi / 72.0
        draw_h = safe_phys_h * safe_dpi / 72.0
    elif scale_mode == "shrink":
        nat_w = safe_phys_w * safe_dpi / 72.0
        nat_h = safe_phys_h * safe_dpi / 72.0
        scale = min(1.0, dest_w / nat_w, dest_h / nat_h)
        draw_w = nat_w * scale
        draw_h = nat_h * scale
    else:
        scale = min(dest_w / safe_src_w, dest_h / safe_src_h)
        draw_w = safe_src_w * scale
        draw_h = safe_src_h * scale

    if center:
        dx = (dest_w - draw_w) * 0.5
        dy = (dest_h - draw_h) * 0.5
    else:
        dx = 0.0
        dy = 0.0
    return QRectF(dx, dy, max(1.0, draw_w), max(1.0, draw_h))


def _to_grayscale_image(image):
    """QImageを鮮明なグレースケール(RGB32互換)へ変換する"""
    return image.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(QImage.Format.Format_RGB32)


class PrintPreviewDialog(QDialog):
    """ライトモード固定・プリンター設定統合型のライブ印刷プレビューダイアログ"""

    def __init__(self, owner, initial_scope="current"):
        super().__init__(owner)
        from PyQt6.QtPrintSupport import QPrinter, QPrinterInfo, QPrintPreviewWidget

        self._owner = owner
        self._QPrinter = QPrinter
        self._QPrinterInfo = QPrinterInfo
        self._preview_cache = {}
        self._cached_jobs = []
        self._is_closing_dlg = False
        self._valid_range = True
        self._did_initial_fit = False
        self._printer_info_map = {}

        self.setWindowTitle("印刷プレビュー・印刷")
        self.setModal(True)
        self.resize(1140, 790)
        self.setMinimumSize(860, 580)

        self._active_tab = owner._active_doc_tab
        self._active_page_total = self._active_tab.total_page_count() if self._active_tab is not None else 0
        self._content_tab_count = len(owner._content_tabs())

        self._printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        self._apply_layout_to_printer(self._printer, first_is_landscape=False, options=self._default_options())

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 上部プレビュー操作ツールバー
        tb = QToolBar(self)
        tb.setMovable(False)
        tb.setStyleSheet(
            "QToolBar { background-color: #FFFFFF; border-bottom: 1px solid #D4DCE5; padding: 4px 8px; spacing: 6px; }"
            "QPushButton { background-color: #FFFFFF; border: 1px solid #CBD4DF; border-radius: 4px; "
            "  color: #1B2430; padding: 4px 10px; min-height: 22px; }"
            "QPushButton:hover { background-color: #E8F1FA; border-color: #7AAEE0; color: #005FB8; }"
            "QPushButton:checked { background-color: #DCEBFA; border: 1px solid #005FB8; color: #00458A; font-weight: bold; }"
            "QPushButton:disabled { background-color: #F2F4F7; border-color: #DCE1E8; color: #9AA3AE; }"
        )

        self.btn_prev = QPushButton("◀ 前ページ", tb)
        self.btn_prev.clicked.connect(lambda: self._step_preview_page(-1))
        self.page_status_lbl = QLabel("1 / 1", tb)
        self.page_status_lbl.setMinimumWidth(72)
        self.page_status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_status_lbl.setStyleSheet("color: #163B65; font-weight: bold; padding: 0 4px;")
        self.btn_next = QPushButton("次ページ ▶", tb)
        self.btn_next.clicked.connect(lambda: self._step_preview_page(1))

        self.btn_zoom_out = QPushButton("縮小", tb)
        self.btn_zoom_in = QPushButton("拡大", tb)
        self.btn_fit_width = QPushButton("幅に合わせる", tb)
        self.btn_fit_page = QPushButton("全体表示", tb)

        self.btn_single_view = QPushButton("1ページ", tb)
        self.btn_single_view.setCheckable(True)
        self.btn_single_view.setChecked(True)
        self.btn_facing_view = QPushButton("見開き", tb)
        self.btn_facing_view.setCheckable(True)
        self.btn_overview = QPushButton("一覧", tb)
        self.btn_overview.setCheckable(True)

        view_grp = QButtonGroup(self)
        view_grp.setExclusive(True)
        for b in (self.btn_single_view, self.btn_facing_view, self.btn_overview):
            view_grp.addButton(b)

        for w in (self.btn_prev, self.page_status_lbl, self.btn_next):
            tb.addWidget(w)
        tb.addSeparator()
        for w in (self.btn_zoom_out, self.btn_zoom_in, self.btn_fit_width, self.btn_fit_page):
            tb.addWidget(w)
        tb.addSeparator()
        for w in (self.btn_single_view, self.btn_facing_view, self.btn_overview):
            tb.addWidget(w)
        root.addWidget(tb)

        # 中央（左: プレビューキャンバス / 右: 印刷設定・プリンター選択パネル）
        body = QWidget(self)
        body.setStyleSheet("background-color: #F3F5F8;")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        self.preview_widget = QPrintPreviewWidget(self._printer, body)
        self.preview_widget.setStyleSheet("background-color: #CBD4DF; border: none;")
        self.preview_widget.paintRequested.connect(self._on_paint_requested)
        self.preview_widget.previewChanged.connect(self._sync_preview_nav)
        self.btn_zoom_out.clicked.connect(lambda: self.preview_widget.zoomOut(1.2))
        self.btn_zoom_in.clicked.connect(lambda: self.preview_widget.zoomIn(1.2))
        self.btn_fit_width.clicked.connect(self.preview_widget.fitToWidth)
        self.btn_fit_page.clicked.connect(self.preview_widget.fitInView)
        self.btn_single_view.clicked.connect(self.preview_widget.setSinglePageViewMode)
        self.btn_facing_view.clicked.connect(self.preview_widget.setFacingPagesViewMode)
        self.btn_overview.clicked.connect(self.preview_widget.setAllPagesViewMode)
        body_layout.addWidget(self.preview_widget, 1)

        sidebar = QFrame(body)
        sidebar.setObjectName("printSidebar")
        sidebar.setFixedWidth(332)
        sidebar.setStyleSheet(
            "QFrame#printSidebar { background-color: #F3F5F8; border-left: 1px solid #D4DCE5; }"
            "QScrollArea { background-color: #F3F5F8; border: none; }"
            "QGroupBox { background-color: #FFFFFF; border: 1px solid #D5DBE2; border-radius: 6px; "
            "  margin-top: 10px; padding: 15px 10px 9px 10px; font-weight: bold; color: #163B65; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }"
            "QLabel, QRadioButton, QCheckBox { font-weight: normal; color: #1B2430; background: transparent; }"
            "QRadioButton:disabled, QCheckBox:disabled { color: #9AA3AE; }"
            "QRadioButton::indicator { width: 14px; height: 14px; border-radius: 8px; border: 1.5px solid #7C8B9E; background-color: #FFFFFF; }"
            "QRadioButton::indicator:hover { border-color: #005FB8; }"
            "QRadioButton::indicator:checked { width: 9px; height: 9px; border-radius: 8px; border: 4px solid #005FB8; background-color: #FFFFFF; }"
            "QRadioButton::indicator:disabled { border-color: #CBD2DB; background-color: #F2F4F7; }"
        )
        sb_outer = QVBoxLayout(sidebar)
        sb_outer.setContentsMargins(0, 0, 0, 0)
        sb_outer.setSpacing(0)

        scroll = QScrollArea(sidebar)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_content = QWidget(scroll)
        scroll_content.setStyleSheet("background-color: #F3F5F8;")
        sb_layout = QVBoxLayout(scroll_content)
        sb_layout.setContentsMargins(12, 8, 12, 8)
        sb_layout.setSpacing(6)

        # プリンター・出力設定（OS印刷画面を経由せずプレビューのまま完結）
        printer_box = QGroupBox("プリンター・出力", scroll_content)
        printer_form = QFormLayout(printer_box)
        printer_form.setSpacing(7)

        self.printer_combo = QComboBox(printer_box)
        self._populate_printers()

        self.copies_spin = QSpinBox(printer_box)
        self.copies_spin.setRange(1, 999)
        self.copies_spin.setValue(1)
        self.copies_spin.setSuffix(" 部")

        self.color_combo = QComboBox(printer_box)
        for label, key in COLOR_MODE_OPTIONS:
            self.color_combo.addItem(label, key)

        self.duplex_combo = QComboBox(printer_box)
        for label, key in DUPLEX_OPTIONS:
            self.duplex_combo.addItem(label, key)

        printer_form.addRow("プリンター:", self.printer_combo)
        printer_form.addRow("印刷部数:", self.copies_spin)
        printer_form.addRow("カラー:", self.color_combo)
        printer_form.addRow("両面印刷:", self.duplex_combo)
        sb_layout.addWidget(printer_box)

        # 印刷対象
        scope_box = QGroupBox("印刷対象", scroll_content)
        scope_layout = QVBoxLayout(scope_box)
        scope_layout.setSpacing(5)

        self.scope_current_rb = QRadioButton("現在のページのみ", scope_box)
        self.scope_all_rb = QRadioButton(
            f"このタブの全ページ（{self._active_page_total}ページ）" if self._active_page_total > 1 else "このタブの全ページ",
            scope_box,
        )
        self.scope_all_rb.setEnabled(self._active_page_total > 1)

        self.scope_range_rb = QRadioButton("ページ指定", scope_box)
        self.scope_range_rb.setEnabled(self._active_page_total > 1)

        self.range_edit = QLineEdit(scope_box)
        self.range_edit.setPlaceholderText(f"例: 1-{max(1, self._active_page_total)}" if self._active_page_total > 1 else "1")
        self.range_edit.setText(f"1-{self._active_page_total}" if self._active_page_total > 1 else "1")
        self.range_edit.setEnabled(False)

        self.range_error_lbl = QLabel("", scope_box)
        self.range_error_lbl.setWordWrap(True)
        self.range_error_lbl.setStyleSheet("color: #C62828; font-size: 8pt;")
        self.range_error_lbl.hide()

        self.scope_all_tabs_rb = QRadioButton(
            f"開いている全タブ（{self._content_tab_count}タブ）" if self._content_tab_count > 1 else "開いている全タブ",
            scope_box,
        )
        self.scope_all_tabs_rb.setEnabled(self._content_tab_count > 1)

        if initial_scope == "all" and self._active_page_total > 1:
            self.scope_all_rb.setChecked(True)
        elif initial_scope == "all_tabs" and self._content_tab_count > 1:
            self.scope_all_tabs_rb.setChecked(True)
        else:
            self.scope_current_rb.setChecked(True)

        scope_layout.addWidget(self.scope_current_rb)
        scope_layout.addWidget(self.scope_all_rb)
        scope_layout.addWidget(self.scope_range_rb)
        scope_layout.addWidget(self.range_edit)
        scope_layout.addWidget(self.range_error_lbl)
        scope_layout.addWidget(self.scope_all_tabs_rb)
        sb_layout.addWidget(scope_box)

        # 用紙・レイアウト
        page_box = QGroupBox("用紙・レイアウト", scroll_content)
        page_form = QFormLayout(page_box)
        page_form.setSpacing(7)

        self.paper_combo = QComboBox(page_box)
        for label, key in PAPER_SIZE_OPTIONS:
            self.paper_combo.addItem(label, key)

        self.orient_combo = QComboBox(page_box)
        for label, key in ORIENTATION_OPTIONS:
            self.orient_combo.addItem(label, key)

        self.margin_combo = QComboBox(page_box)
        for label, mm in MARGIN_OPTIONS:
            self.margin_combo.addItem(label, mm)

        self.scale_combo = QComboBox(page_box)
        for label, key in SCALE_MODE_OPTIONS:
            self.scale_combo.addItem(label, key)

        page_form.addRow("用紙サイズ:", self.paper_combo)
        page_form.addRow("向き:", self.orient_combo)
        page_form.addRow("余白:", self.margin_combo)
        page_form.addRow("拡大縮小:", self.scale_combo)
        sb_layout.addWidget(page_box)

        # 配置・背景オプション
        opt_box = QGroupBox("描画オプション", scroll_content)
        opt_layout = QVBoxLayout(opt_box)
        opt_layout.setSpacing(5)
        self.auto_rotate_cb = QCheckBox("向きが違うページを自動で90°回転して収める", opt_box)
        self.auto_rotate_cb.setChecked(True)
        self.auto_rotate_cb.setToolTip(
            "縦と横のページが混在する場合、用紙の向きと異なるページを自動で90°回転し、\n"
            "どのプリンターでも用紙いっぱいの大きさで揃えて印刷します（部数・両面印刷にも対応）"
        )
        self.center_cb = QCheckBox("用紙の中央に配置する", opt_box)
        self.center_cb.setChecked(True)
        self.white_bg_cb = QCheckBox("背景を白で印刷する（透過を白化）", opt_box)
        self.white_bg_cb.setChecked(True)
        opt_layout.addWidget(self.auto_rotate_cb)
        opt_layout.addWidget(self.center_cb)
        opt_layout.addWidget(self.white_bg_cb)
        sb_layout.addWidget(opt_box)

        sb_layout.addStretch(1)
        scroll.setWidget(scroll_content)
        sb_outer.addWidget(scroll, 1)

        # 下部固定アクションエリア（画面の高さが低くても印刷ボタンが必ず見える）
        footer = QFrame(sidebar)
        footer.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border-top: 1px solid #D4DCE5; }"
        )
        f_layout = QVBoxLayout(footer)
        f_layout.setContentsMargins(12, 8, 12, 10)
        f_layout.setSpacing(6)

        self.summary_lbl = QLabel("", footer)
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setStyleSheet("color: #3A5575; font-size: 8.5pt; border: none;")
        f_layout.addWidget(self.summary_lbl)

        self.print_btn = QPushButton("🖨️ 印刷を実行", footer)
        self.print_btn.setDefault(False)
        self.print_btn.setAutoDefault(False)
        self.print_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.print_btn.setStyleSheet(
            "QPushButton { background-color: #005FB8; color: #FFFFFF; border: 1px solid #004E98; "
            "border-radius: 5px; font-size: 10pt; font-weight: bold; padding: 8px 14px; }"
            "QPushButton:hover { background-color: #004E98; }"
            "QPushButton:disabled { background-color: #B8C4D4; border-color: #A8B5C7; color: #F5F7FA; }"
        )
        self.print_btn.clicked.connect(self._on_print_clicked)
        f_layout.addWidget(self.print_btn)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.os_dialog_btn = QPushButton("OS詳細設定...", footer)
        self.os_dialog_btn.setAutoDefault(False)
        self.os_dialog_btn.setToolTip(
            "ドライバー固有の用紙トレイ等を設定したいときに開きます\n"
            "（※Windows 11の仕様により、OS標準の印刷画面側にはプレビューは表示されません）"
        )
        self.os_dialog_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.os_dialog_btn.clicked.connect(self._on_os_dialog_clicked)

        close_btn = QPushButton("閉じる", footer)
        close_btn.setAutoDefault(False)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.os_dialog_btn, 1)
        btn_row.addWidget(close_btn)
        f_layout.addLayout(btn_row)

        sb_outer.addWidget(footer)
        body_layout.addWidget(sidebar)
        root.addWidget(body, 1)

        # 入力変更時の軽量デバウンス更新
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(80)
        self._refresh_timer.timeout.connect(self._refresh_preview)

        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        self.color_combo.currentIndexChanged.connect(self._schedule_refresh)
        for rb in (self.scope_current_rb, self.scope_all_rb, self.scope_range_rb, self.scope_all_tabs_rb):
            rb.toggled.connect(self._on_scope_toggled)
        self.range_edit.textChanged.connect(self._schedule_refresh)
        self.range_edit.returnPressed.connect(self._refresh_preview)
        self.paper_combo.currentIndexChanged.connect(self._schedule_refresh)
        self.orient_combo.currentIndexChanged.connect(self._schedule_refresh)
        self.margin_combo.currentIndexChanged.connect(self._schedule_refresh)
        self.scale_combo.currentIndexChanged.connect(self._schedule_refresh)
        self.auto_rotate_cb.toggled.connect(self._schedule_refresh)
        self.center_cb.toggled.connect(self._schedule_refresh)
        self.white_bg_cb.toggled.connect(self._schedule_refresh)

        self._on_printer_changed()
        self._rebuild_jobs()

    def _populate_printers(self):
        printers = self._QPrinterInfo.availablePrinters()
        default_name = self._QPrinterInfo.defaultPrinterName()
        default_idx = -1
        for info in printers:
            name = info.printerName()
            self._printer_info_map[name] = info
            self.printer_combo.addItem(name, name)
            if name == default_name:
                default_idx = self.printer_combo.count() - 1
        self.printer_combo.addItem("PDFファイルとして保存...", _PDF_FILE_TARGET_ID)
        if default_idx >= 0:
            self.printer_combo.setCurrentIndex(default_idx)
        else:
            self.printer_combo.setCurrentIndex(0)

    def _on_printer_changed(self):
        target = self.printer_combo.currentData()
        is_pdf_save = (target == _PDF_FILE_TARGET_ID) or (
            isinstance(target, str) and target.lower() == "microsoft print to pdf"
        )
        self.copies_spin.setEnabled(not is_pdf_save)
        info = self._printer_info_map.get(target) if isinstance(target, str) else None
        prev_duplex = self.duplex_combo.currentData()
        self.duplex_combo.blockSignals(True)
        try:
            self.duplex_combo.clear()
            if info is not None and not is_pdf_save:
                supported_duplex = set(info.supportedDuplexModes())
                mode_map = {
                    "none": self._QPrinter.DuplexMode.DuplexNone,
                    "long": self._QPrinter.DuplexMode.DuplexLongSide,
                    "short": self._QPrinter.DuplexMode.DuplexShortSide,
                }
                for label, key in DUPLEX_OPTIONS:
                    if key == "none" or mode_map[key] in supported_duplex:
                        self.duplex_combo.addItem(label, key)
                restore_idx = self.duplex_combo.findData(prev_duplex)
                self.duplex_combo.setCurrentIndex(restore_idx if restore_idx >= 0 else 0)
                self.duplex_combo.setEnabled(self.duplex_combo.count() > 1)
            else:
                self.duplex_combo.addItem(DUPLEX_OPTIONS[0][0], DUPLEX_OPTIONS[0][1])
                self.duplex_combo.setCurrentIndex(0)
                self.duplex_combo.setEnabled(False)
        finally:
            self.duplex_combo.blockSignals(False)
        if is_pdf_save:
            self.print_btn.setText("📄 PDFとして出力...")
        else:
            self.print_btn.setText("🖨️ 印刷を実行")

    def showEvent(self, event):
        super().showEvent(event)
        if not self._did_initial_fit:
            self._did_initial_fit = True
            QTimer.singleShot(0, self._fit_initial_preview)

    def _fit_initial_preview(self):
        if not self._is_closing_dlg and _is_qt_alive(self.preview_widget):
            self.preview_widget.fitInView()
            self._sync_preview_nav()

    def _default_options(self):
        return {
            "scope": "current",
            "paper_size": "A4",
            "orientation": "auto",
            "margin_mm": 10.0,
            "scale_mode": "fit",
            "auto_rotate": True,
            "center": True,
            "white_bg": True,
            "color_mode": "color",
            "duplex": "none",
            "copies": 1,
        }

    def get_options(self):
        if self.scope_all_tabs_rb.isChecked():
            scope = "all_tabs"
        elif self.scope_all_rb.isChecked():
            scope = "all"
        elif self.scope_range_rb.isChecked():
            scope = "range"
        else:
            scope = "current"
        return {
            "scope": scope,
            "paper_size": self.paper_combo.currentData(),
            "orientation": self.orient_combo.currentData(),
            "margin_mm": float(self.margin_combo.currentData()),
            "scale_mode": self.scale_combo.currentData(),
            "auto_rotate": self.auto_rotate_cb.isChecked(),
            "center": self.center_cb.isChecked(),
            "white_bg": self.white_bg_cb.isChecked(),
            "color_mode": self.color_combo.currentData(),
            "duplex": self.duplex_combo.currentData(),
            "copies": int(self.copies_spin.value()),
        }

    def _apply_layout_to_printer(self, printer, first_is_landscape, options):
        if options["orientation"] == "landscape":
            orient = QPageLayout.Orientation.Landscape
        elif options["orientation"] == "portrait":
            orient = QPageLayout.Orientation.Portrait
        else:
            orient = QPageLayout.Orientation.Landscape if first_is_landscape else QPageLayout.Orientation.Portrait
        mm = float(options["margin_mm"])
        layout = QPageLayout(
            _qt_page_size(options["paper_size"]),
            orient,
            QMarginsF(mm, mm, mm, mm),
            QPageLayout.Unit.Millimeter,
        )
        printer.setPageLayout(layout)

    def _apply_device_options(self, printer, options):
        if options.get("color_mode") == "grayscale":
            printer.setColorMode(self._QPrinter.ColorMode.GrayScale)
        else:
            printer.setColorMode(self._QPrinter.ColorMode.Color)
        duplex_key = options.get("duplex", "none")
        if duplex_key == "long":
            printer.setDuplex(self._QPrinter.DuplexMode.DuplexLongSide)
        elif duplex_key == "short":
            printer.setDuplex(self._QPrinter.DuplexMode.DuplexShortSide)
        else:
            printer.setDuplex(self._QPrinter.DuplexMode.DuplexNone)
        printer.setCopyCount(max(1, int(options.get("copies", 1))))

    def _on_scope_toggled(self):
        self.range_edit.setEnabled(self.scope_range_rb.isChecked())
        self._schedule_refresh()

    def _schedule_refresh(self):
        if self._is_closing_dlg or not _is_qt_alive(self._refresh_timer):
            return
        self._refresh_timer.start()

    def _rebuild_jobs(self):
        opts = self.get_options()
        page_indices = None
        if opts["scope"] == "range":
            try:
                page_indices = parse_page_range(self.range_edit.text(), self._active_page_total)
                self.range_error_lbl.hide()
                self._valid_range = True
            except ValueError as e:
                self.range_error_lbl.setText(str(e))
                self.range_error_lbl.show()
                self._valid_range = False
                self._cached_jobs = []
                self.print_btn.setEnabled(False)
                self.os_dialog_btn.setEnabled(False)
                self.summary_lbl.setText("ページ指定を修正するとプレビューを更新します。")
                return False
        else:
            self.range_error_lbl.hide()
            self._valid_range = True

        self._cached_jobs = self._owner._collect_print_jobs(opts["scope"], page_indices=page_indices)
        has_jobs = bool(self._cached_jobs)
        self.print_btn.setEnabled(has_jobs)
        self.os_dialog_btn.setEnabled(has_jobs)
        if has_jobs:
            first_rect = self._cached_jobs[0]["source_rect"]
            first_land = first_rect.width() > first_rect.height()
            self._apply_layout_to_printer(self._printer, first_is_landscape=first_land, options=opts)
            self.summary_lbl.setStyleSheet("color: #3A5575; font-size: 8.5pt; border: none;")
            self.summary_lbl.setText(f"印刷予定: 全 {len(self._cached_jobs)} ページ")
        else:
            self.summary_lbl.setStyleSheet("color: #3A5575; font-size: 8.5pt; border: none;")
            self.summary_lbl.setText("印刷対象のページがありません。")
        return has_jobs

    def _refresh_preview(self):
        if self._is_closing_dlg or not _is_qt_alive(self._owner) or self._owner._is_closing or not _is_qt_alive(self.preview_widget):
            return
        if not self._rebuild_jobs():
            self._sync_preview_nav()
            return
        self.preview_widget.updatePreview()
        self._sync_preview_nav()

    def _on_paint_requested(self, printer):
        if self._is_closing_dlg or not _is_qt_alive(self._owner) or self._owner._is_closing or not self._valid_range:
            return
        if not self._cached_jobs:
            self._rebuild_jobs()
        if not self._cached_jobs:
            return
        opts = self.get_options()
        try:
            self._owner._render_print_jobs(
                printer,
                self._cached_jobs,
                opts,
                preview_cache=self._preview_cache,
                is_preview=True,
                respect_printer_layout=False,
            )
        except Exception as e:
            # paintRequested内でのモーダルQMessageBoxは再入クラッシュの原因となるためインライン通知にとどめる
            self.print_btn.setEnabled(False)
            self.summary_lbl.setStyleSheet("color: #C62828; font-size: 8.5pt; border: none;")
            self.summary_lbl.setText(f"プレビュー生成エラー: {e}")

    def _sync_preview_nav(self):
        if not _is_qt_alive(self.preview_widget):
            return
        total = max(0, int(self.preview_widget.pageCount()))
        cur = max(1, min(total, int(self.preview_widget.currentPage()))) if total > 0 else 0
        self.page_status_lbl.setText(f"{cur} / {total}" if total > 0 else "0 / 0")
        self.btn_prev.setEnabled(total > 1 and cur > 1)
        self.btn_next.setEnabled(total > 1 and cur < total)

    def _step_preview_page(self, delta):
        total = int(self.preview_widget.pageCount())
        if total <= 1:
            return
        cur = int(self.preview_widget.currentPage())
        target = max(1, min(total, cur + delta))
        if target != cur:
            self.preview_widget.setCurrentPage(target)
            self._sync_preview_nav()

    def _prompt_pdf_output_path(self, scope):
        base_name = self._owner._build_print_doc_name(scope)
        default_dir = getattr(self._owner, "current_dir", "") or os.path.expanduser("~")
        initial_path = os.path.join(default_dir, f"{base_name}_印刷用.pdf")
        file_path, _ = QFileDialog.getSaveFileName(self, "PDFファイルとして出力", initial_path, "PDF Document (*.pdf)")
        if not file_path:
            return ""
        if not file_path.lower().endswith(".pdf"):
            file_path += ".pdf"
        return file_path

    def _execute_print(self, printer, jobs, opts, respect_printer_layout, toast_text):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._owner._render_print_jobs(
                printer,
                jobs,
                opts,
                preview_cache=None,
                is_preview=False,
                respect_printer_layout=respect_printer_layout,
            )
            self._owner.show_toast(toast_text, 2800)
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "印刷エラー", f"印刷処理中にエラーが発生しました。\n{e}")
        finally:
            QApplication.restoreOverrideCursor()

    def _on_print_clicked(self):
        if not self._rebuild_jobs():
            return
        opts = self.get_options()
        jobs = self._cached_jobs
        target = self.printer_combo.currentData()
        first_rect = jobs[0]["source_rect"]
        first_land = first_rect.width() > first_rect.height()

        print_printer = self._QPrinter(self._QPrinter.PrinterMode.HighResolution)
        self._apply_layout_to_printer(print_printer, first_is_landscape=first_land, options=opts)
        self._apply_device_options(print_printer, opts)
        print_printer.setDocName(self._owner._build_print_doc_name(opts["scope"]))

        is_pdf_save = (target == _PDF_FILE_TARGET_ID) or (
            isinstance(target, str) and target.lower() == "microsoft print to pdf"
        )
        if is_pdf_save:
            pdf_path = self._prompt_pdf_output_path(opts["scope"])
            if not pdf_path:
                return
            norm_target = os.path.normcase(os.path.abspath(pdf_path))
            for tab in self._owner._content_tabs():
                if (
                    tab.current_pdf_doc is not None
                    and tab.current_file_path
                    and os.path.normcase(os.path.abspath(tab.current_file_path)) == norm_target
                ):
                    QMessageBox.warning(
                        self,
                        "出力エラー",
                        "現在開いているPDFと同じファイルには上書き出力できません。\n別のファイル名を指定してください。",
                    )
                    return

            target_dir = os.path.dirname(os.path.abspath(pdf_path))
            os.makedirs(target_dir, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(suffix=".pdf", dir=target_dir)
            os.close(fd)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                print_printer.setOutputFormat(self._QPrinter.OutputFormat.PdfFormat)
                print_printer.setOutputFileName(tmp_path)
                self._owner._render_print_jobs(
                    print_printer,
                    jobs,
                    opts,
                    preview_cache=None,
                    is_preview=False,
                    respect_printer_layout=False,
                    preserve_native_pdf_orient=(opts["orientation"] == "auto"),
                )
                if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
                    raise RuntimeError("印刷用PDFファイルの生成に失敗しました。")
                with open(tmp_path, "rb+") as f:
                    os.fsync(f.fileno())
                os.replace(tmp_path, pdf_path)
                self._owner.show_toast(f"印刷用PDFを出力しました（全{len(jobs)}ページ）", 2800)
                self.accept()
            except Exception as e:
                with contextlib.suppress(OSError):
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                QMessageBox.critical(self, "印刷エラー", f"印刷用PDFの出力中にエラーが発生しました。\n{e}")
            finally:
                QApplication.restoreOverrideCursor()
            return

        if isinstance(target, str) and target:
            print_printer.setPrinterName(target)
        if not print_printer.isValid():
            QMessageBox.warning(
                self,
                "プリンターエラー",
                f"選択したプリンター「{target}」を利用できません。\n別のプリンターまたは「PDFファイルとして保存...」を選択してください。",
            )
            return

        self._execute_print(
            print_printer,
            jobs,
            opts,
            respect_printer_layout=False,
            toast_text=f"「{target}」へ印刷ジョブを送信しました（全{len(jobs)}ページ / {opts['copies']}部）",
        )

    def _on_os_dialog_clicked(self):
        """ドライバー固有設定が必要な場合のみOS標準印刷ダイアログを開く"""
        if not self._rebuild_jobs():
            return
        from PyQt6.QtPrintSupport import QPrintDialog

        opts = self.get_options()
        jobs = self._cached_jobs
        target = self.printer_combo.currentData()
        print_printer = self._QPrinter(self._QPrinter.PrinterMode.HighResolution)
        if isinstance(target, str) and target and target != _PDF_FILE_TARGET_ID:
            print_printer.setPrinterName(target)
        first_rect = jobs[0]["source_rect"]
        self._apply_layout_to_printer(print_printer, first_is_landscape=(first_rect.width() > first_rect.height()), options=opts)
        self._apply_device_options(print_printer, opts)
        print_printer.setDocName(self._owner._build_print_doc_name(opts["scope"]))

        dlg = QPrintDialog(print_printer, self)
        dlg.setWindowTitle("印刷（OS詳細設定）")
        dlg.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, False)
        dlg.setOption(QPrintDialog.PrintDialogOption.PrintSelection, False)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        os_opts = dict(opts)
        os_opts["color_mode"] = (
            "grayscale" if print_printer.colorMode() == self._QPrinter.ColorMode.GrayScale else "color"
        )
        self._execute_print(
            print_printer,
            jobs,
            os_opts,
            respect_printer_layout=True,
            toast_text=f"印刷ジョブを送信しました（全{len(jobs)}ページ）",
        )

    def closeEvent(self, event):
        self._is_closing_dlg = True
        if _is_qt_alive(self._refresh_timer):
            self._refresh_timer.stop()
        self._preview_cache.clear()
        self._cached_jobs.clear()
        super().closeEvent(event)

    def reject(self):
        self._is_closing_dlg = True
        if _is_qt_alive(self._refresh_timer):
            self._refresh_timer.stop()
        self._preview_cache.clear()
        self._cached_jobs.clear()
        super().reject()


class PrintMixin:
    """印刷・印刷プレビューをメインウィンドウへ提供するMixin"""

    def _build_print_doc_name(self, scope):
        if scope == "all_tabs":
            return "HandwrittenImageMiya_全タブ"
        tab = self._active_doc_tab
        if tab is not None and tab.current_filename:
            return tab.current_filename
        return "HandwrittenImageMiya"

    def _make_pdf_page_job(self, tab, page_idx, label):
        orig_rect = tab.current_pdf_doc.load_page(page_idx).rect
        return {
            "label": label,
            "kind": "pdf_page",
            "scene": None,
            "state": None,
            "pdf_doc": tab.current_pdf_doc,
            "pdf_page_index": page_idx,
            "source_rect": QRectF(0.0, 0.0, max(1.0, float(orig_rect.width)), max(1.0, float(orig_rect.height))),
            "phys_width_pt": max(1.0, float(orig_rect.width)),
            "phys_height_pt": max(1.0, float(orig_rect.height)),
        }

    @staticmethod
    def _calc_phys_size_pt(tab, sr, page_idx):
        if tab.current_pdf_doc is not None and page_idx is not None and 0 <= page_idx < len(tab.current_pdf_doc):
            orig_rect = tab.current_pdf_doc.load_page(page_idx).rect
            phys_w = max(1.0, float(orig_rect.width))
            phys_h = max(1.0, float(sr.height()) * (phys_w / max(1.0, float(sr.width()))))
            return phys_w, phys_h
        return max(1.0, float(sr.width()) * 72.0 / 96.0), max(1.0, float(sr.height()) * 72.0 / 96.0)

    def _make_scene_job(self, tab, scene, label, page_idx=None):
        sr = QRectF(scene.sceneRect())
        if sr.isEmpty():
            return None
        phys_w, phys_h = self._calc_phys_size_pt(tab, sr, page_idx)
        return {
            "label": label,
            "kind": "scene",
            "scene": scene,
            "state": None,
            "pdf_doc": None,
            "pdf_page_index": page_idx if page_idx is not None else 0,
            "source_rect": sr,
            "phys_width_pt": phys_w,
            "phys_height_pt": phys_h,
        }

    def _make_state_job(self, tab, state, label, page_idx=None):
        if not isinstance(state, dict):
            return None
        bg_rect = state.get("bg_rect")
        bg_pix = state.get("bg_pixmap")
        if isinstance(bg_rect, QRectF) and not bg_rect.isEmpty():
            sr = QRectF(bg_rect)
        elif bg_pix is not None and not bg_pix.isNull():
            sr = QRectF(bg_pix.rect())
        else:
            return None
        phys_w, phys_h = self._calc_phys_size_pt(tab, sr, page_idx)
        return {
            "label": label,
            "kind": "state",
            "scene": None,
            "state": state,
            "pdf_doc": None,
            "pdf_page_index": page_idx if page_idx is not None else 0,
            "source_rect": sr,
            "phys_width_pt": phys_w,
            "phys_height_pt": phys_h,
        }

    def _collect_jobs_for_tab(self, tab, page_indices=None):
        if tab is None or not _is_qt_alive(tab.scene) or tab.scene.bg_item is None:
            return []
        name = tab.base_display_name()
        total = tab.total_page_count()

        if total > 1:
            self._stash_tab_pdf_page_state(tab)
            target_pages = (
                [p for p in page_indices if 0 <= p < total]
                if page_indices is not None
                else list(range(total))
            )
            jobs = []
            for i in target_pages:
                label = f"{name} ({i + 1}/{total})"
                if (
                    (not tab.is_continuous_active)
                    and i == tab.current_pdf_page
                    and (
                        i in tab.pdf_modified_pages
                        or tab.current_pdf_doc is None
                        or tab.scene.has_unsaved_changes
                    )
                ):
                    job = self._make_scene_job(tab, tab.scene, label, page_idx=i)
                elif i in tab.pdf_modified_pages and i in tab.pdf_page_states:
                    job = self._make_state_job(tab, tab.pdf_page_states[i], label, page_idx=i)
                elif tab.current_pdf_doc is not None and 0 <= i < len(tab.current_pdf_doc):
                    job = self._make_pdf_page_job(tab, i, label)
                elif i in tab.pdf_page_states:
                    job = self._make_state_job(tab, tab.pdf_page_states[i], label, page_idx=i)
                else:
                    job = None
                if job is not None:
                    jobs.append(job)
            return jobs

        if tab.current_pdf_doc is not None and len(tab.current_pdf_doc) == 1 and not tab.has_any_unsaved_changes():
            return [self._make_pdf_page_job(tab, 0, name)]
        job = self._make_scene_job(tab, tab.scene, name, page_idx=0 if tab.current_pdf_doc is not None else None)
        return [job] if job is not None else []

    def _collect_print_jobs(self, scope="current", page_indices=None):
        """指定された印刷スコープに応じて印刷ジョブ一覧を返す"""
        if scope == "all_tabs":
            jobs = []
            for tab in self._content_tabs():
                jobs.extend(self._collect_jobs_for_tab(tab, page_indices=None))
            return jobs

        tab = self._active_doc_tab
        if tab is None:
            return []
        if scope == "current":
            total = tab.total_page_count()
            if total > 1:
                cur = max(0, min(total - 1, tab.current_pdf_page))
                return self._collect_jobs_for_tab(tab, page_indices=[cur])
            return self._collect_jobs_for_tab(tab, page_indices=None)
        if scope == "range":
            return self._collect_jobs_for_tab(tab, page_indices=page_indices or [])
        return self._collect_jobs_for_tab(tab, page_indices=None)

    @staticmethod
    def _render_scene_direct(scene, painter, target_rect, source_rect, white_bg, grayscale=False):
        prev_selected = list(scene.selectedItems())
        prev_export = scene._is_exporting
        prev_blocked = scene.signalsBlocked()
        scene.blockSignals(True)
        try:
            scene.clearSelection()
            scene.set_margin_handles_visible(False)
            scene._is_exporting = True
            if grayscale:
                # 縦横比を維持したまま均一スケールで上限内に収める
                max_sr = max(float(source_rect.width()), float(source_rect.height()), 1.0)
                scale = min(2.0, _MAX_PRINT_PDF_DIM / max_sr)
                w = max(1, round(float(source_rect.width()) * scale))
                h = max(1, round(float(source_rect.height()) * scale))
                img = QImage(w, h, QImage.Format.Format_ARGB32)
                if img.isNull():
                    raise RuntimeError("印刷用一時画像のメモリ確保に失敗しました。")
                img.fill(Qt.GlobalColor.white if white_bg else Qt.GlobalColor.transparent)
                ip = QPainter(img)
                if not ip.isActive():
                    raise RuntimeError("印刷用一時画像への描画を開始できませんでした。")
                try:
                    ip.setRenderHints(
                        QPainter.RenderHint.Antialiasing
                        | QPainter.RenderHint.SmoothPixmapTransform
                        | QPainter.RenderHint.TextAntialiasing
                    )
                    scene.render(ip, QRectF(0.0, 0.0, float(w), float(h)), source_rect, Qt.AspectRatioMode.IgnoreAspectRatio)
                finally:
                    ip.end()
                gray_img = _to_grayscale_image(img)
                if white_bg:
                    painter.fillRect(target_rect, Qt.GlobalColor.white)
                painter.drawImage(target_rect, gray_img, QRectF(gray_img.rect()))
            else:
                if white_bg:
                    painter.fillRect(target_rect, Qt.GlobalColor.white)
                scene.render(painter, target_rect, source_rect, Qt.AspectRatioMode.IgnoreAspectRatio)
        finally:
            scene._is_exporting = prev_export
            scene.set_margin_handles_visible(True)
            for it in prev_selected:
                if it.scene() is scene:
                    it.setSelected(True)
            scene.blockSignals(prev_blocked)
            scene.invalidate_handles()

    @staticmethod
    def _render_pdf_page_image(pdf_doc, page_idx, target_dpi, preview_cache=None):
        dpi_key = int(round(target_dpi))
        cache_key = (id(pdf_doc), page_idx, dpi_key)
        if preview_cache is not None and cache_key in preview_cache:
            return preview_cache[cache_key]
        page = pdf_doc.load_page(page_idx)
        rect = page.rect
        zoom = max(0.5, float(target_dpi) / 72.0)
        max_side = max(float(rect.width), float(rect.height), 1.0)
        if max_side * zoom > _MAX_PRINT_PDF_DIM:
            zoom = _MAX_PRINT_PDF_DIM / max_side
        pix = page.get_pixmap(matrix=_get_pymupdf().Matrix(zoom, zoom), alpha=False)
        if pix.width <= 0 or pix.height <= 0:
            raise RuntimeError(f"PDFページ {page_idx + 1} の描画に失敗しました。")
        samples = pix.samples
        img = QImage(samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        if img.isNull():
            raise RuntimeError(f"PDFページ {page_idx + 1} の画像変換に失敗しました。")
        if preview_cache is not None:
            if len(preview_cache) >= _MAX_PREVIEW_CACHE_ITEMS:
                preview_cache.clear()
            preview_cache[cache_key] = img
        return img

    def _apply_page_orientation(self, printer, job, options, respect_printer_layout):
        orient_mode = options.get("orientation", "auto")
        if respect_printer_layout and orient_mode != "auto":
            return
        cur_layout = printer.pageLayout()
        if orient_mode == "landscape":
            target_orient = QPageLayout.Orientation.Landscape
        elif orient_mode == "portrait":
            target_orient = QPageLayout.Orientation.Portrait
        else:
            sr = job["source_rect"]
            target_orient = QPageLayout.Orientation.Landscape if sr.width() > sr.height() else QPageLayout.Orientation.Portrait
        if cur_layout.orientation() != target_orient:
            mm_margins = cur_layout.margins(QPageLayout.Unit.Millimeter)
            new_layout = QPageLayout(
                cur_layout.pageSize(),
                target_orient,
                mm_margins,
                QPageLayout.Unit.Millimeter,
            )
            printer.setPageLayout(new_layout)

    def _render_print_jobs(
        self,
        printer,
        jobs,
        options,
        preview_cache=None,
        is_preview=False,
        respect_printer_layout=False,
        preserve_native_pdf_orient=False,
    ):
        """ジョブ一覧をQPrinterへ高精細描画する（プレビュー・実印刷共通、自動90°回転対応）"""
        if not jobs:
            return

        white_bg = bool(options.get("white_bg", True))
        grayscale = (options.get("color_mode") == "grayscale")
        scale_mode = options.get("scale_mode", "fit")
        auto_rotate = bool(options.get("auto_rotate", True))
        center = bool(options.get("center", True))
        printer_dpi = max(72.0, float(printer.resolution()))
        pdf_render_dpi = min(150.0, printer_dpi) if is_preview else max(150.0, min(300.0, printer_dpi))

        self._apply_page_orientation(printer, jobs[0], options, respect_printer_layout=respect_printer_layout)

        painter = QPainter()
        if not painter.begin(printer):
            raise RuntimeError("プリンターへの描画を開始できませんでした。プリンターの接続状態を確認してください。")
        try:
            painter.setRenderHints(
                QPainter.RenderHint.Antialiasing
                | QPainter.RenderHint.SmoothPixmapTransform
                | QPainter.RenderHint.TextAntialiasing
            )
            for idx, job in enumerate(jobs):
                if idx > 0:
                    if preserve_native_pdf_orient:
                        self._apply_page_orientation(printer, job, options, respect_printer_layout=respect_printer_layout)
                    if not printer.newPage():
                        raise RuntimeError(f"{idx + 1}ページ目の印刷開始に失敗しました。")

                page_rect_px = printer.pageRect(printer.Unit.DevicePixel)
                dest_w = max(1.0, float(page_rect_px.width()))
                dest_h = max(1.0, float(page_rect_px.height()))
                sr = job["source_rect"]
                is_non_square = abs(float(sr.width()) - float(sr.height())) > 1e-3
                sheet_is_landscape = dest_w > dest_h
                page_is_landscape = float(sr.width()) > float(sr.height())
                should_rotate = (
                    (not preserve_native_pdf_orient)
                    and auto_rotate
                    and is_non_square
                    and (page_is_landscape != sheet_is_landscape)
                )

                painter.save()
                painter.setClipRect(QRectF(0.0, 0.0, dest_w, dest_h))
                if should_rotate:
                    # 縦横混在ページを90°反時計回り（上端が左綴じ側）で用紙いっぱいに配置
                    fit_rect = _calc_target_rect(
                        dest_h,
                        dest_w,
                        sr.width(),
                        sr.height(),
                        job["phys_width_pt"],
                        job["phys_height_pt"],
                        printer_dpi,
                        scale_mode,
                        center=True,
                    )
                    draw_w = fit_rect.width()
                    draw_h = fit_rect.height()
                    cx = dest_w * 0.5 if center else draw_h * 0.5
                    cy = dest_h * 0.5 if center else draw_w * 0.5
                    painter.translate(cx, cy)
                    painter.rotate(-90.0)
                    target_rect = QRectF(-draw_w * 0.5, -draw_h * 0.5, draw_w, draw_h)
                else:
                    target_rect = _calc_target_rect(
                        dest_w,
                        dest_h,
                        sr.width(),
                        sr.height(),
                        job["phys_width_pt"],
                        job["phys_height_pt"],
                        printer_dpi,
                        scale_mode,
                        center,
                    )

                kind = job["kind"]
                if kind == "pdf_page":
                    img = self._render_pdf_page_image(
                        job["pdf_doc"],
                        job["pdf_page_index"],
                        pdf_render_dpi,
                        preview_cache=preview_cache,
                    )
                    if grayscale:
                        img = _to_grayscale_image(img)
                    if white_bg:
                        painter.fillRect(target_rect, Qt.GlobalColor.white)
                    painter.drawImage(target_rect, img, QRectF(img.rect()))
                elif kind == "scene":
                    self._render_scene_direct(job["scene"], painter, target_rect, sr, white_bg, grayscale=grayscale)
                elif kind == "state":
                    temp_scene = AnnotationScene()
                    try:
                        temp_scene.restore_scene_state(job["state"])
                        temp_sr = temp_scene.sceneRect()
                        if not temp_sr.isEmpty():
                            self._render_scene_direct(temp_scene, painter, target_rect, temp_sr, white_bg, grayscale=grayscale)
                    finally:
                        temp_scene.clear()
                        temp_scene.deleteLater()
                painter.restore()
        finally:
            painter.end()

    def open_print_preview(self):
        """プリンター設定統合型のライブ印刷プレビュー画面を開く"""
        if not self._content_tabs():
            QMessageBox.information(self, "案内", "印刷する画像やPDFがまだ開かれていません。")
            return
        self._commit_pending_property_state()
        dlg = PrintPreviewDialog(self, initial_scope="current")
        dlg.exec()

    def print_document(self):
        """OS標準の印刷ダイアログを開く（Windows 11仕様上プレビュー非対応のため通常はopen_print_previewを利用）"""
        jobs = self._collect_print_jobs(scope="current")
        if not jobs:
            QMessageBox.information(self, "案内", "印刷する画像やPDFがまだ開かれていません。")
            return
        self._commit_pending_property_state()
        from PyQt6.QtPrintSupport import QPrintDialog, QPrinter

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        opts = {
            "scope": "current",
            "paper_size": "A4",
            "orientation": "auto",
            "margin_mm": 10.0,
            "scale_mode": "fit",
            "auto_rotate": True,
            "center": True,
            "white_bg": True,
            "color_mode": "color",
            "duplex": "none",
            "copies": 1,
        }
        first_rect = jobs[0]["source_rect"]
        init_orient = (
            QPageLayout.Orientation.Landscape
            if first_rect.width() > first_rect.height()
            else QPageLayout.Orientation.Portrait
        )
        printer.setPageLayout(
            QPageLayout(
                _qt_page_size(opts["paper_size"]),
                init_orient,
                QMarginsF(10.0, 10.0, 10.0, 10.0),
                QPageLayout.Unit.Millimeter,
            )
        )
        printer.setDocName(self._build_print_doc_name("current"))

        dlg = QPrintDialog(printer, self)
        dlg.setWindowTitle("印刷（OS詳細設定）")
        dlg.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, False)
        dlg.setOption(QPrintDialog.PrintDialogOption.PrintSelection, False)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        opts["color_mode"] = "grayscale" if printer.colorMode() == QPrinter.ColorMode.GrayScale else "color"

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._render_print_jobs(
                printer,
                jobs,
                opts,
                preview_cache=None,
                is_preview=False,
                respect_printer_layout=True,
            )
            self.show_toast(f"印刷ジョブを送信しました（全{len(jobs)}ページ）", 2800)
        except Exception as e:
            QMessageBox.critical(self, "印刷エラー", f"印刷処理中にエラーが発生しました。\n{e}")
        finally:
            QApplication.restoreOverrideCursor()

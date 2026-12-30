"""各種ダイアログ・画面撮影・サムネイル・ヘルプパネル"""

import contextlib
import os
from PyQt6.QtCore import QRect, QRectF, QSize, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QRadioButton, QSlider, QSpinBox, QTabWidget, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget
from hmi_app.color_picker import pick_color_simple
from hmi_app.constants import APP_NAME, APP_VERSION, DEFAULT_FONT_FAMILY, FILE_DIALOG_IMAGE_PDF_FILTER, PROJECT_FORMAT_VERSION, QUICK_TEXT_TEMPLATES
from hmi_app.helpers import _is_qt_alive, create_color_icon, find_readme_path, render_pdf_page_to_pixmap, resource_path
from hmi_app.theme import (
    UI_FONT_SCALE_DEFAULT,
    UI_FONT_SCALE_MAX,
    UI_FONT_SCALE_MIN,
    apply_scaled_stylesheet,
    clamp_ui_font_scale_pct,
    get_ui_font_scale_pct,
    localize_button_box,
    make_scaled_ui_font,
    scale_ui_pt,
)


class NewCanvasDialog(QDialog):
    """新規白紙キャンバスのサイズ・背景色を指定するダイアログ"""
    PRESETS = [
        ("カスタム", None, None),
        ("HD (1280 × 720)", 1280, 720),
        ("フルHD (1920 × 1080)", 1920, 1080),
        ("A4 縦 (1240 × 1754)", 1240, 1754),
        ("A4 横 (1754 × 1240)", 1754, 1240),
        ("正方形 (1000 × 1000)", 1000, 1000),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新規キャンバスを作成")
        self.setModal(True)
        self.bg_color = QColor(Qt.GlobalColor.white)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.preset_combo = QComboBox(self)
        for name, _, _ in self.PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.setCurrentIndex(1)
        self.preset_combo.currentIndexChanged.connect(self._apply_preset)
        form.addRow("プリセット:", self.preset_combo)

        self.width_spin = QSpinBox(self)
        self.width_spin.setRange(50, 8000)
        self.width_spin.setValue(1280)
        self.width_spin.setSuffix(" px")
        form.addRow("幅:", self.width_spin)

        self.height_spin = QSpinBox(self)
        self.height_spin.setRange(50, 8000)
        self.height_spin.setValue(720)
        self.height_spin.setSuffix(" px")
        form.addRow("高さ:", self.height_spin)

        color_row = QHBoxLayout()
        self.color_btn = QPushButton("背景色を選択", self)
        self.color_btn.setIcon(create_color_icon(self.bg_color, 16))
        self.color_btn.clicked.connect(self._choose_color)
        color_row.addWidget(self.color_btn)
        color_row.addStretch()
        form.addRow("背景色:", color_row)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        localize_button_box(buttons, ok_text="作成", cancel_text="キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _apply_preset(self, index):
        _, w, h = self.PRESETS[index]
        if w is not None and h is not None:
            self.width_spin.setValue(w)
            self.height_spin.setValue(h)

    def _choose_color(self):
        parent = self.parent()
        if parent is not None and hasattr(parent, "_pick_app_color"):
            color = parent._pick_app_color(
                self.bg_color,
                "新規キャンバスの背景色を選択",
                target_label="新規キャンバスの背景色",
                target_desc="新しく作成する白紙キャンバスの背景の色が変わります",
            )
        else:
            picked = pick_color_simple(
                self,
                self.bg_color,
                title="新規キャンバスの背景色を選択",
                target_label="新規キャンバスの背景色",
                target_desc="新しく作成する白紙キャンバスの背景の色が変わります",
            )
            color = picked if picked is not None else QColor()
        if color.isValid():
            self.bg_color = color
            self.color_btn.setIcon(create_color_icon(self.bg_color, 16))

    def get_values(self):
        return self.width_spin.value(), self.height_spin.value(), self.bg_color

class _SubmitTextEdit(QTextEdit):
    """Ctrl+Enterで即座に確定できるマルチライン入力欄"""
    submitRequested = pyqtSignal()

    def keyPressEvent(self, event):
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        ):
            self.submitRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

def compute_callout_auto_size(font, text):
    """吹き出しの自動フィット枠サイズ (width, height) を算出する共通ヘルパー"""
    fm = QFontMetricsF(font)
    pad_x = 18.0
    pad_y = 12.0
    max_w = 420.0
    bound = fm.boundingRect(
        QRectF(0, 0, max_w, 2000.0),
        int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap),
        text or " ",
    )
    new_w = max(80.0, min(max_w + pad_x * 2.0, bound.width() + pad_x * 2.0 + 10.0))
    new_h = max(42.0, bound.height() + pad_y * 2.0 + 6.0)
    return new_w, new_h


class _TextAnnotationPreview(QWidget):
    """入力中の文字・吹き出しを実物に近い見た目でリアルタイム表示するプレビュー面"""
    _CHECKER_TILE = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(112)
        self.setMaximumHeight(210)
        self._state = {}
        self._mode = "text"
        self._cached_outline_key = None
        self._cached_outline_path = None
        self._cached_metrics_key = None
        self._cached_metrics = None

    @classmethod
    def _get_checker_tile(cls):
        if cls._CHECKER_TILE is None or cls._CHECKER_TILE.isNull():
            tile = QPixmap(20, 20)
            tile.fill(QColor("#F8FAFC"))
            tp = QPainter(tile)
            try:
                tp.fillRect(0, 0, 10, 10, QColor("#EDF1F6"))
                tp.fillRect(10, 10, 10, 10, QColor("#EDF1F6"))
            finally:
                tp.end()
            cls._CHECKER_TILE = tile
        return cls._CHECKER_TILE

    def update_state(self, state, mode="text"):
        self._state = dict(state or {})
        self._mode = mode
        self._cached_metrics_key = None
        self.update()

    def compute_metrics(self, state, mode, avail_size):
        text = state.get("text", "")
        font = QFont(state.get("font", QFont(DEFAULT_FONT_FAMILY, 20)))
        pen_width = max(0.5, float(state.get("pen_width", 3.0)))
        want_bg = bool(state.get("want_bg", False))
        bw_in = float(state.get("box_width", 140.0))
        bh_in = float(state.get("box_height", 60.0))
        key = (
            mode, text, font.family(), font.pointSizeF(), font.bold(), font.italic(),
            round(pen_width, 2), want_bg, round(bw_in, 1), round(bh_in, 1),
            avail_size.width(), avail_size.height(),
        )
        if key == self._cached_metrics_key and self._cached_metrics is not None:
            return self._cached_metrics

        if mode == "callout":
            box_w = max(36.0, bw_in)
            box_h = max(28.0, bh_in)
            obj_w = box_w + pen_width * 2.0 + 12.0
            obj_h = box_h + 18.0 + pen_width * 2.0 + 8.0
        else:
            fm = QFontMetricsF(font)
            display_txt = text if text else "（ここに入力内容が表示されます）"
            lines = display_txt.split("\n")
            box_w = max(24.0, max((fm.horizontalAdvance(ln) for ln in lines), default=0.0) + 12.0)
            box_h = max(20.0, max(fm.height(), fm.lineSpacing() * len(lines)) + 8.0)
            pad_b = pen_width * 2.0 + 8.0 if want_bg else 8.0
            obj_w = box_w + pad_b
            obj_h = box_h + pad_b
        avail_w = max(120.0, float(avail_size.width() - 24))
        avail_h = max(90.0, float(avail_size.height() - 20))
        scale = min(1.0, avail_w / max(1.0, obj_w), avail_h / max(1.0, obj_h))
        result = ((box_w, box_h), int(round(scale * 100.0)), scale)
        self._cached_metrics_key = key
        self._cached_metrics = result
        return result

    def _callout_outline(self, box_w, box_h):
        key = (round(box_w, 1), round(box_h, 1))
        if key != self._cached_outline_key or self._cached_outline_path is None:
            br = QRectF(-box_w * 0.5, -(box_h + 12.0) * 0.5, box_w, box_h)
            rad = min(10.0, br.width() * 0.25, br.height() * 0.25)
            box_path = QPainterPath()
            box_path.addRoundedRect(br, rad, rad)
            tail = QPainterPath()
            tail.moveTo(br.left() + br.width() * 0.28, br.bottom() - 2.0)
            tail.lineTo(br.left() + br.width() * 0.16, br.bottom() + 14.0)
            tail.lineTo(br.left() + br.width() * 0.44, br.bottom() - 2.0)
            tail.closeSubpath()
            self._cached_outline_key = key
            self._cached_outline_path = (br, box_path.united(tail).simplified())
        return self._cached_outline_path

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
            )
            outer = self.rect()
            painter.drawTiledPixmap(outer, self._get_checker_tile())
            painter.setPen(QPen(QColor("#CBD5E1"), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(outer.adjusted(0, 0, -1, -1), 4, 4)

            text = self._state.get("text", "")
            font = QFont(self._state.get("font", QFont(DEFAULT_FONT_FAMILY, 20)))
            text_color = QColor(self._state.get("text_color", QColor("#E53935")))
            pen_color = QColor(self._state.get("pen_color", QColor("#E53935")))
            pen_width = max(0.5, float(self._state.get("pen_width", 3.0)))
            pen_style = self._state.get("pen_style", Qt.PenStyle.SolidLine)
            brush = QBrush(self._state.get("brush", QBrush(Qt.BrushStyle.NoBrush)))
            want_bg = bool(self._state.get("want_bg", False))

            (box_w, box_h), _scale_pct, scale = self.compute_metrics(self._state, self._mode, outer.size())

            painter.save()
            painter.translate(outer.width() * 0.5, outer.height() * 0.5)
            painter.scale(scale, scale)

            if self._mode == "callout":
                br, outline = self._callout_outline(box_w, box_h)

                c_pen = QPen(pen_color)
                c_pen.setWidthF(pen_width)
                c_pen.setStyle(pen_style)
                painter.setPen(c_pen)
                c_brush = brush if brush.style() != Qt.BrushStyle.NoBrush else QBrush(Qt.GlobalColor.white)
                painter.setBrush(c_brush)
                painter.drawPath(outline)

                painter.setFont(font)
                painter.setPen(QPen(text_color if text else QColor("#94A3B8")))
                painter.drawText(
                    br.adjusted(10.0, 6.0, -10.0, -6.0),
                    int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                    text if text else "（入力プレビュー）",
                )
            else:
                tr = QRectF(-box_w * 0.5, -box_h * 0.5, box_w, box_h)
                if want_bg or brush.style() != Qt.BrushStyle.NoBrush:
                    bg_b = brush if brush.style() != Qt.BrushStyle.NoBrush else QBrush(QColor("#FFFFFF"))
                    painter.setBrush(bg_b)
                    if want_bg and pen_style != Qt.PenStyle.NoPen:
                        t_pen = QPen(pen_color)
                        t_pen.setWidthF(pen_width)
                        t_pen.setStyle(pen_style)
                        painter.setPen(t_pen)
                    else:
                        painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawRoundedRect(tr, 4.0, 4.0)
                painter.setFont(font)
                painter.setPen(QPen(text_color if text else QColor("#94A3B8")))
                painter.drawText(
                    tr.adjusted(4.0, 2.0, -4.0, -2.0),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    text if text else "（入力プレビュー）",
                )
            painter.restore()
        finally:
            painter.end()


class QuickTextDialog(QDialog):
    """定型文ボタン・履歴・リアルタイムプレビュー・サイズ/枠調整を備えたテキスト/吹き出し入力ダイアログ"""
    previewChanged = pyqtSignal(dict)

    def __init__(
        self,
        parent=None,
        title="テキスト入力",
        prompt="文字を入力してください (Ctrl+Enterで確定):",
        initial_text="",
        recent_texts=None,
        show_bg_option=False,
        initial_bg_checked=False,
        *,
        mode="text",
        initial_font=None,
        initial_text_color=None,
        initial_pen_color=None,
        initial_pen_width=3.0,
        initial_pen_style=Qt.PenStyle.SolidLine,
        initial_brush=None,
        initial_box_size=None,
        initial_manual_box_size=False,
        show_border_width=None,
        anchor_rect=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self._mode = "callout" if mode == "callout" else "text"
        self._syncing_controls = False
        self._anchor_rect = QRect(anchor_rect) if (isinstance(anchor_rect, QRect) and not anchor_rect.isEmpty()) else None
        self._initial_positioned = False

        base_font = QFont(initial_font) if isinstance(initial_font, QFont) else QFont(DEFAULT_FONT_FAMILY)
        if base_font.pointSizeF() <= 0:
            base_font.setPointSizeF(24.0 if self._mode == "text" else 20.0)
        self._font_family = base_font.family() or DEFAULT_FONT_FAMILY
        self._text_color = QColor(initial_text_color) if (initial_text_color is not None and QColor(initial_text_color).isValid()) else QColor("#E53935")
        self._pen_color = QColor(initial_pen_color) if (initial_pen_color is not None and QColor(initial_pen_color).isValid()) else QColor("#E53935")
        self._pen_style = initial_pen_style if initial_pen_style is not None else Qt.PenStyle.SolidLine
        self._base_brush = QBrush(initial_brush) if isinstance(initial_brush, QBrush) else QBrush(Qt.BrushStyle.NoBrush)
        self._show_bg_option = bool(show_bg_option)
        self._show_border_width = (
            bool(show_border_width)
            if show_border_width is not None
            else (self._mode == "callout" or show_bg_option or self._base_brush.style() != Qt.BrushStyle.NoBrush)
        )

        self.resize(580, 470 if self._mode == "callout" else 425)
        self.setMinimumSize(480, 360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        layout.addWidget(QLabel(prompt, self))

        # 定型文クイックチップ
        tpl_row = QHBoxLayout()
        tpl_row.setSpacing(4)
        for tpl in QUICK_TEXT_TEMPLATES:
            btn = QPushButton(tpl, self)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setStyleSheet(
                "QPushButton { padding: 3px 8px; min-width: 0px; font-size: 9pt; "
                "background-color: #EEF3F8; border: 1px solid #C5D2E0; border-radius: 3px; }"
                "QPushButton:hover { background-color: #005FB8; color: #FFFFFF; border-color: #005FB8; }"
            )
            btn.clicked.connect(lambda checked=False, t=tpl: self._insert_template(t))
            tpl_row.addWidget(btn)
        tpl_row.addStretch()
        layout.addLayout(tpl_row)

        if recent_texts:
            hist_row = QHBoxLayout()
            hist_row.addWidget(QLabel("履歴:", self))
            self.hist_combo = QComboBox(self)
            self.hist_combo.addItem("（最近使った文章から選ぶ）")
            for rt in recent_texts:
                one_line = rt.replace("\n", " / ")
                self.hist_combo.addItem(one_line[:36], rt)
            self.hist_combo.currentIndexChanged.connect(self._apply_history)
            hist_row.addWidget(self.hist_combo, 1)
            layout.addLayout(hist_row)

        self.text_edit = _SubmitTextEdit(self)
        self.text_edit.setPlainText(initial_text)
        self.text_edit.setFont(QFont(DEFAULT_FONT_FAMILY, 10))
        self.text_edit.setMinimumHeight(74)
        self.text_edit.setMaximumHeight(120)
        self.text_edit.submitRequested.connect(self.accept)
        self.text_edit.textChanged.connect(self._emit_live_update)
        layout.addWidget(self.text_edit)

        # リアルタイム見た目調整（文字サイズ・太字・斜体・枠太さ・吹き出し枠サイズ）
        ctrl_frame = QFrame(self)
        ctrl_frame.setObjectName("quickTextCtrlFrame")
        ctrl_frame.setStyleSheet(
            "QFrame#quickTextCtrlFrame { background-color: #F6F8FB; border: 1px solid #D8E0EA; border-radius: 5px; }"
            "QFrame#quickTextCtrlFrame QLabel { border: none; background: transparent; font-size: 8.5pt; color: #2C3E50; }"
            "QFrame#quickTextCtrlFrame QCheckBox { border: none; background: transparent; font-size: 8.5pt; color: #2C3E50; spacing: 5px; }"
        )
        ctrl_v = QVBoxLayout(ctrl_frame)
        ctrl_v.setContentsMargins(8, 6, 8, 6)
        ctrl_v.setSpacing(5)

        style_row = QHBoxLayout()
        style_row.setSpacing(6)
        style_row.addWidget(QLabel("文字サイズ:", ctrl_frame))
        self.font_size_spin = QDoubleSpinBox(ctrl_frame)
        self.font_size_spin.setRange(4.0, 500.0)
        self.font_size_spin.setSingleStep(1.0)
        self.font_size_spin.setDecimals(1)
        self.font_size_spin.setValue(max(4.0, min(500.0, float(base_font.pointSizeF()))))
        self.font_size_spin.setSuffix(" pt")
        self.font_size_spin.setFixedWidth(84)
        self.font_size_spin.valueChanged.connect(self._emit_live_update)
        style_row.addWidget(self.font_size_spin)

        self.bold_cb = QCheckBox("太字", ctrl_frame)
        self.bold_cb.setChecked(bool(base_font.bold()))
        self.bold_cb.toggled.connect(self._emit_live_update)
        style_row.addWidget(self.bold_cb)

        self.italic_cb = QCheckBox("斜体", ctrl_frame)
        self.italic_cb.setChecked(bool(base_font.italic()))
        self.italic_cb.toggled.connect(self._emit_live_update)
        style_row.addWidget(self.italic_cb)

        self.border_width_spin = None
        if self._show_border_width:
            style_row.addSpacing(8)
            self._border_lbl = QLabel("枠の太さ:", ctrl_frame)
            style_row.addWidget(self._border_lbl)
            self.border_width_spin = QDoubleSpinBox(ctrl_frame)
            self.border_width_spin.setRange(0.5, 50.0)
            self.border_width_spin.setSingleStep(0.5)
            self.border_width_spin.setDecimals(1)
            self.border_width_spin.setValue(max(0.5, min(50.0, float(initial_pen_width or 2.0))))
            self.border_width_spin.setSuffix(" px")
            self.border_width_spin.setFixedWidth(78)
            self.border_width_spin.valueChanged.connect(self._emit_live_update)
            style_row.addWidget(self.border_width_spin)

        style_row.addStretch(1)
        ctrl_v.addLayout(style_row)

        self.bg_checkbox = None
        if show_bg_option:
            self.bg_checkbox = QCheckBox("見やすい背景・枠を付ける（塗りつぶしON）", ctrl_frame)
            self.bg_checkbox.setChecked(bool(initial_bg_checked))
            self.bg_checkbox.toggled.connect(self._on_bg_toggled)
            ctrl_v.addWidget(self.bg_checkbox)

        self.auto_fit_cb = None
        self.box_width_spin = None
        self.box_height_spin = None
        if self._mode == "callout":
            box_row = QHBoxLayout()
            box_row.setSpacing(6)
            self.auto_fit_cb = QCheckBox("枠サイズを文字に自動フィット", ctrl_frame)
            self.auto_fit_cb.setChecked(not bool(initial_manual_box_size))
            self.auto_fit_cb.toggled.connect(self._on_auto_fit_toggled)
            box_row.addWidget(self.auto_fit_cb)

            box_row.addSpacing(6)
            box_row.addWidget(QLabel("幅:", ctrl_frame))
            self.box_width_spin = QDoubleSpinBox(ctrl_frame)
            self.box_width_spin.setDecimals(0)
            self.box_width_spin.setRange(60.0, 1600.0)
            self.box_width_spin.setSingleStep(10.0)
            self.box_width_spin.setSuffix(" px")
            self.box_width_spin.setFixedWidth(82)
            box_row.addWidget(self.box_width_spin)

            box_row.addWidget(QLabel("高さ:", ctrl_frame))
            self.box_height_spin = QDoubleSpinBox(ctrl_frame)
            self.box_height_spin.setDecimals(0)
            self.box_height_spin.setRange(36.0, 1200.0)
            self.box_height_spin.setSingleStep(8.0)
            self.box_height_spin.setSuffix(" px")
            self.box_height_spin.setFixedWidth(82)
            box_row.addWidget(self.box_height_spin)

            init_w = float(initial_box_size[0]) if (initial_box_size and len(initial_box_size) == 2) else 160.0
            init_h = float(initial_box_size[1]) if (initial_box_size and len(initial_box_size) == 2) else 64.0
            self.box_width_spin.setValue(max(60.0, min(1600.0, round(init_w))))
            self.box_height_spin.setValue(max(36.0, min(1200.0, round(init_h))))
            self.box_width_spin.valueChanged.connect(self._on_manual_box_changed)
            self.box_height_spin.valueChanged.connect(self._on_manual_box_changed)
            box_row.addStretch(1)
            ctrl_v.addLayout(box_row)

        layout.addWidget(ctrl_frame)

        # リアルタイムプレビュー欄
        prev_header = QHBoxLayout()
        prev_title = QLabel("リアルタイムプレビュー（入力やサイズ変更がすぐ反映されます）", self)
        prev_title.setStyleSheet("font-size: 8.3pt; font-weight: bold; color: #163B65;")
        self._preview_info_lbl = QLabel("", self)
        self._preview_info_lbl.setStyleSheet("font-size: 8.1pt; color: #5E6B7D;")
        prev_header.addWidget(prev_title, 1)
        prev_header.addWidget(self._preview_info_lbl)
        layout.addLayout(prev_header)

        self.preview_widget = _TextAnnotationPreview(self)
        layout.addWidget(self.preview_widget, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("確定 (Ctrl+Enter)")
            ok_btn.setMinimumWidth(148)
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("キャンセル")
            cancel_btn.setMinimumWidth(92)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._sync_border_enabled()
        self._last_preview_state = None
        self._emit_live_update()
        self.text_edit.setFocus()
        if initial_text:
            self.text_edit.selectAll()

    def _sync_border_enabled(self):
        if self.border_width_spin is None or self.bg_checkbox is None:
            return
        enabled = self.bg_checkbox.isChecked()
        self.border_width_spin.setEnabled(enabled)
        if hasattr(self, "_border_lbl"):
            self._border_lbl.setEnabled(enabled)

    def _on_bg_toggled(self, _checked):
        self._sync_border_enabled()
        self._last_preview_state = None
        self._emit_live_update()

    def _on_auto_fit_toggled(self, _checked):
        self._emit_live_update()

    def _on_manual_box_changed(self, _value):
        if self._syncing_controls:
            return
        if self.auto_fit_cb is not None and self.auto_fit_cb.isChecked():
            self._syncing_controls = True
            try:
                self.auto_fit_cb.setChecked(False)
            finally:
                self._syncing_controls = False
        self._emit_live_update()

    def _effective_brush(self):
        if self._mode == "callout":
            if self._base_brush.style() != Qt.BrushStyle.NoBrush:
                return QBrush(self._base_brush)
            return QBrush(Qt.GlobalColor.white)
        if self.bg_checkbox is not None:
            if not self.bg_checkbox.isChecked():
                return QBrush(Qt.BrushStyle.NoBrush)
            if self._base_brush.style() != Qt.BrushStyle.NoBrush:
                return QBrush(self._base_brush)
            return QBrush(Qt.GlobalColor.white)
        return QBrush(self._base_brush)

    def _update_preview_info_label(self, state):
        (rw, rh), scale_pct, _ = self.preview_widget.compute_metrics(
            state, self._mode, self.preview_widget.size()
        )
        scale_note = f"（縮小表示 {scale_pct}%）" if scale_pct < 100 else ""
        self._preview_info_lbl.setText(f"目安サイズ: {round(rw)} × {round(rh)} px{scale_note}")

    def _emit_live_update(self):
        if self._syncing_controls:
            return
        state = self.get_preview_state()
        if self._mode == "callout" and self.auto_fit_cb is not None and self.auto_fit_cb.isChecked():
            self._syncing_controls = True
            try:
                self.box_width_spin.setValue(max(60.0, min(1600.0, round(state["box_width"]))))
                self.box_height_spin.setValue(max(36.0, min(1200.0, round(state["box_height"]))))
            finally:
                self._syncing_controls = False
        self._last_preview_state = state
        self.preview_widget.update_state(state, mode=self._mode)
        self._update_preview_info_label(state)
        self.previewChanged.emit(state)

    def _apply_smart_position(self):
        """編集中アイテムやクリック位置を避けて画面の端・四隅の見やすい位置へ配置する"""
        anchor = self._anchor_rect
        parent = self.parentWidget()
        screen = None
        if anchor is not None:
            screen = QGuiApplication.screenAt(anchor.center())
        if screen is None and parent is not None:
            screen = parent.screen() or QGuiApplication.screenAt(parent.frameGeometry().center())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return

        avail = screen.availableGeometry()
        margin = 16
        fg = self.frameGeometry()
        dlg_w = max(fg.width(), self.width(), self.minimumWidth())
        # 初回show前はタイトルバー高を含まない場合があるため控えめに余裕を見る
        dlg_h = max(fg.height(), self.height() + 34, self.minimumHeight() + 34)

        left_x = avail.left() + margin
        right_x = max(left_x, avail.right() - dlg_w - margin + 1)
        mid_x = max(left_x, min(right_x, avail.center().x() - dlg_w // 2))
        top_y = avail.top() + margin
        bot_y = max(top_y, avail.bottom() - dlg_h - margin + 1)
        mid_y = max(top_y, min(bot_y, avail.center().y() - dlg_h // 2))

        if anchor is None:
            self.move(right_x, bot_y)
            return

        padded = anchor.adjusted(-28, -28, 28, 28)
        candidates = [
            (right_x, bot_y, 0),
            (left_x, bot_y, 1),
            (right_x, top_y, 2),
            (left_x, top_y, 3),
            (right_x, mid_y, 4),
            (left_x, mid_y, 5),
            (mid_x, bot_y, 6),
            (mid_x, top_y, 7),
        ]
        acx, acy = anchor.center().x(), anchor.center().y()
        best_pos = (right_x, bot_y)
        best_score = None
        for cx, cy, tie in candidates:
            cand = QRect(cx, cy, dlg_w, dlg_h)
            inter = cand.intersected(padded)
            overlap = 0 if inter.isEmpty() else inter.width() * inter.height()
            ccx, ccy = cand.center().x(), cand.center().y()
            dist_sq = (ccx - acx) ** 2 + (ccy - acy) ** 2
            score = (overlap, -dist_sq, tie)
            if best_score is None or score < best_score:
                best_score = score
                best_pos = (cx, cy)
        self.move(best_pos[0], best_pos[1])

    def showEvent(self, event):
        if not self._initial_positioned:
            self._initial_positioned = True
            self._apply_smart_position()
        super().showEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        state = getattr(self, "_last_preview_state", None)
        if state is not None and hasattr(self, "preview_widget") and hasattr(self, "_preview_info_lbl"):
            self._update_preview_info_label(state)

    def _insert_template(self, text):
        cur = self.text_edit.toPlainText()
        if not cur.strip():
            self.text_edit.setPlainText(text)
        else:
            self.text_edit.insertPlainText(text)
        self.text_edit.setFocus()

    def _apply_history(self, index):
        if index > 0:
            val = self.hist_combo.itemData(index)
            if val:
                self.text_edit.setPlainText(val)
                self.text_edit.setFocus()

    def get_text(self):
        return self.text_edit.toPlainText()

    def want_background(self):
        return bool(self.bg_checkbox.isChecked()) if self.bg_checkbox is not None else False

    def get_font(self):
        f = QFont(self._font_family)
        f.setPointSizeF(float(self.font_size_spin.value()))
        f.setBold(bool(self.bold_cb.isChecked()))
        f.setItalic(bool(self.italic_cb.isChecked()))
        return f

    def get_pen_width(self):
        if self.border_width_spin is not None:
            return float(self.border_width_spin.value())
        return 2.0

    def get_callout_box_size(self):
        if self._mode != "callout" or self.auto_fit_cb is None:
            return None, None, False
        if self.auto_fit_cb.isChecked():
            aw, ah = compute_callout_auto_size(self.get_font(), self.get_text())
            return aw, ah, False
        return float(self.box_width_spin.value()), float(self.box_height_spin.value()), True

    def get_preview_state(self):
        bw, bh, is_manual = self.get_callout_box_size()
        return {
            "text": self.get_text(),
            "font": self.get_font(),
            "text_color": QColor(self._text_color),
            "pen_color": QColor(self._pen_color),
            "pen_width": self.get_pen_width(),
            "pen_style": self._pen_style,
            "brush": self._effective_brush(),
            "want_bg": self.want_background() if self._show_bg_option else (self._mode == "callout" or self._base_brush.style() != Qt.BrushStyle.NoBrush),
            "box_width": bw if bw is not None else 0.0,
            "box_height": bh if bh is not None else 0.0,
            "manual_box_size": is_manual,
        }

class ColorSwatchButton(QToolButton):
    """ワンクリックで定番色を切り替えられるクイックカラーボタン"""
    leftPicked = pyqtSignal(QColor, bool)   # (color, shift_held)
    rightPicked = pyqtSignal(QColor)

    def __init__(self, name, hex_color, parent=None):
        super().__init__(parent)
        self._color = QColor(hex_color)
        self.setFixedSize(20, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(
            f"{name} ({hex_color})\n"
            "左クリック: 線/枠色（文字選択中は文字色）\n"
            "Shift+左クリック: 文字色 / 右クリック: 背景/塗色"
        )
        border = "#9AA6B5" if hex_color.upper() == "#FFFFFF" else "#4C5866"
        self.setStyleSheet(
            f"QToolButton {{ background-color: {hex_color}; border: 1px solid {border}; "
            f"border-radius: 4px; padding: 0px; min-height: 0px; }}"
            f"QToolButton:hover {{ border: 2px solid #005FB8; }}"
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.rightPicked.emit(QColor(self._color))
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self.leftPicked.emit(QColor(self._color), shift)
            event.accept()
            return
        super().mousePressEvent(event)

class CropActionBar(QFrame):
    """切り抜き範囲確定・キャンセル用のフローティングバー"""
    confirmClicked = pyqtSignal()
    cancelClicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #005FB8; border-radius: 8px; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(8)

        ok_btn = QPushButton("✓ 切り抜き実行 (Enter)", self)
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.setStyleSheet(
            "QPushButton { background-color: #005FB8; color: #FFFFFF; border: none; "
            "border-radius: 5px; padding: 5px 14px; font-weight: bold; font-size: 9pt; min-width: 0px; }"
            "QPushButton:hover { background-color: #004E98; }"
        )
        ok_btn.clicked.connect(self.confirmClicked.emit)
        self.ok_btn = ok_btn

        cancel_btn = QPushButton("✕ キャンセル (Esc)", self)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(
            "QPushButton { background-color: #F3F5F8; color: #2B3645; border: 1px solid #C8D2DE; "
            "border-radius: 5px; padding: 5px 12px; font-size: 9pt; min-width: 0px; }"
            "QPushButton:hover { background-color: #E5ECF4; }"
        )
        cancel_btn.clicked.connect(self.cancelClicked.emit)
        self.cancel_btn = cancel_btn

        layout.addWidget(ok_btn)
        layout.addWidget(cancel_btn)
        self.adjustSize()
        self.hide()

    def reposition(self):
        parent = self.parentWidget()
        if parent is not None:
            self.adjustSize()
            bottom_offset = 40 if (hasattr(parent.window(), "quick_hint_bar") and parent.window().quick_hint_bar.isVisible()) else 16
            x = max(12, (parent.width() - self.width()) // 2)
            y = max(12, parent.height() - self.height() - bottom_offset)
            self.move(x, y)

class StitchImageDialog(QDialog):
    """2枚の画像を左右・上下に並べて1枚の比較画像(Before/After等)に連結するダイアログ"""
    def __init__(self, parent=None, default_dir=""):
        super().__init__(parent)
        self.setWindowTitle("画像を並べて連結 (Before / After 比較)")
        self.setModal(True)
        self.resize(480, 310)
        self._default_dir = default_dir or os.path.expanduser("~")
        self._selected_path = ""

        clipboard = QGuiApplication.clipboard()
        self._clip_pixmap = QPixmap()
        if clipboard and clipboard.mimeData() and clipboard.mimeData().hasImage():
            img = clipboard.image()
            if not img.isNull():
                self._clip_pixmap = QPixmap.fromImage(img)

        layout = QVBoxLayout(self)

        src_group = QGroupBox("追加する2枚目の画像", self)
        src_layout = QVBoxLayout(src_group)

        self.file_radio = QRadioButton("画像 / PDFファイルを選択する", src_group)
        file_row = QHBoxLayout()
        self.path_edit = QLineEdit(src_group)
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlaceholderText("比較・連結したい画像ファイルを選択してください...")
        browse_btn = QPushButton("参照...", src_group)
        browse_btn.clicked.connect(self._browse_file)
        file_row.addWidget(self.path_edit, 1)
        file_row.addWidget(browse_btn)

        has_clip = not self._clip_pixmap.isNull()
        clip_label = (
            f"クリップボードの画像を使う ({self._clip_pixmap.width()} × {self._clip_pixmap.height()} px)"
            if has_clip
            else "クリップボードの画像を使う（現在クリップボードに画像なし）"
        )
        self.clip_radio = QRadioButton(clip_label, src_group)
        self.clip_radio.setEnabled(has_clip)

        if has_clip:
            self.clip_radio.setChecked(True)
        else:
            self.file_radio.setChecked(True)

        src_layout.addWidget(self.file_radio)
        src_layout.addLayout(file_row)
        src_layout.addWidget(self.clip_radio)
        layout.addWidget(src_group)

        form = QFormLayout()
        self.dir_combo = QComboBox(self)
        self.dir_combo.addItem("右側に並べる（横連結：現在=左 / 追加=右）", "right")
        self.dir_combo.addItem("左側に並べる（横連結：追加=左 / 現在=右）", "left")
        self.dir_combo.addItem("下側に並べる（縦連結：現在=上 / 追加=下）", "bottom")
        self.dir_combo.addItem("上側に並べる（縦連結：追加=上 / 現在=下）", "top")
        form.addRow("並べる位置:", self.dir_combo)

        self.gap_spin = QSpinBox(self)
        self.gap_spin.setRange(0, 200)
        self.gap_spin.setValue(16)
        self.gap_spin.setSuffix(" px")
        form.addRow("画像同士の間隔:", self.gap_spin)

        layout.addLayout(form)

        self.match_size_cb = QCheckBox("追加画像の高さ（縦連結時は幅）を現在のキャンバスに自動で揃える", self)
        self.match_size_cb.setChecked(True)
        layout.addWidget(self.match_size_cb)

        self.add_labels_cb = QCheckBox("各画像の左上に「Before」「After」スタンプを自動配置する", self)
        self.add_labels_cb.setChecked(False)
        layout.addWidget(self.add_labels_cb)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        localize_button_box(buttons, ok_text="連結を実行", cancel_text="キャンセル")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "連結する画像またはPDFを選択",
            self._default_dir,
            FILE_DIALOG_IMAGE_PDF_FILTER,
        )
        if path:
            self._selected_path = path
            self.path_edit.setText(path)
            self.file_radio.setChecked(True)

    def _on_accept(self):
        if self.file_radio.isChecked() and not self._selected_path:
            QMessageBox.information(self, "案内", "連結する画像ファイルを選択してください。")
            return
        self.accept()

    def get_options(self):
        return {
            "use_clipboard": self.clip_radio.isChecked(),
            "file_path": self._selected_path,
            "clip_pixmap": self._clip_pixmap,
            "direction": self.dir_combo.currentData(),
            "gap": self.gap_spin.value(),
            "match_size": self.match_size_cb.isChecked(),
            "add_labels": self.add_labels_cb.isChecked(),
        }

class CanvasFrameDialog(QDialog):
    """白背景スクショが資料やチャットに埋もれないよう外周枠線・立体ドロップシャドウを付与するダイアログ"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("外周に枠線・ドロップシャドウを追加")
        self.setModal(True)
        self.resize(430, 210)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.style_combo = QComboBox(self)
        self.style_combo.addItem("枠線 ＋ 立体ドロップシャドウ（おすすめ・資料貼り付け用）", "both")
        self.style_combo.addItem("細いグレー枠線のみ（余白なし・シンプル）", "border")
        self.style_combo.addItem("立体ドロップシャドウ（影）のみ", "shadow")
        self.style_combo.currentIndexChanged.connect(self._sync_controls)
        form.addRow("装飾スタイル:", self.style_combo)

        self.padding_spin = QSpinBox(self)
        self.padding_spin.setRange(10, 80)
        self.padding_spin.setValue(22)
        self.padding_spin.setSuffix(" px")
        form.addRow("影の外側余白:", self.padding_spin)

        layout.addLayout(form)

        self.rounded_cb = QCheckBox("画像の四隅を少し丸くする（角丸 8px）", self)
        self.rounded_cb.setChecked(True)
        layout.addWidget(self.rounded_cb)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        localize_button_box(buttons, ok_text="適用", cancel_text="キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _sync_controls(self):
        is_border_only = (self.style_combo.currentData() == "border")
        self.padding_spin.setEnabled(not is_border_only)

    def get_values(self):
        mode = self.style_combo.currentData()
        has_border = mode in ("both", "border")
        has_shadow = mode in ("both", "shadow")
        pad = 0 if mode == "border" else self.padding_spin.value()
        rounded = self.rounded_cb.isChecked()
        return has_border, has_shadow, pad, rounded

class ScreenCaptureOverlay(QWidget):
    """マルチモニター・異DPI環境でも正確に範囲撮影できる全画面キャプチャオーバーレイ"""
    captured = pyqtSignal(object)  # QPixmap or None

    def __init__(self, screens, initial_index=0):
        super().__init__(None)
        self._screens = list(screens)
        self._screen_index = 0
        self.full_pixmap = QPixmap()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

        self._start_pos = None
        self._current_rect = QRect()
        self._done = False
        self.last_capture_rect = None
        self.last_capture_screen_index = 0
        self._badge_font = QFont(DEFAULT_FONT_FAMILY, 9)
        self._badge_font.setBold(True)
        self._badge_fm = QFontMetricsF(self._badge_font)
        self._banner_font = QFont(DEFAULT_FONT_FAMILY, 10)
        self._banner_font.setBold(True)
        self._banner_fm = QFontMetricsF(self._banner_font)
        self._activate_screen(initial_index)

    def _activate_screen(self, index):
        if not self._screens:
            return
        self._screen_index = index % len(self._screens)
        scr = self._screens[self._screen_index]
        pix = scr.grabWindow(0)
        if pix.isNull():
            return
        self.full_pixmap = pix
        self._start_pos = None
        self._current_rect = QRect()
        # Windowsの異DPIマルチモニター環境で座標ずれを起こさないよう先にScreenをバインド
        self.create()
        wh = self.windowHandle()
        if wh is not None:
            with contextlib.suppress(Exception):
                wh.setScreen(scr)
        self.setGeometry(scr.geometry())
        self.update()

    def _finish(self, result_pixmap):
        if self._done:
            return
        self._done = True
        self.hide()
        self.captured.emit(result_pixmap)
        self.deleteLater()

    def paintEvent(self, event):
        if self.full_pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(self.rect(), self.full_pixmap)

        if not self._current_rect.isNull() and self._current_rect.width() > 1 and self._current_rect.height() > 1:
            dim = QPainterPath()
            dim.setFillRule(Qt.FillRule.OddEvenFill)
            dim.addRect(QRectF(self.rect()))
            dim.addRect(QRectF(self._current_rect))
            painter.fillPath(dim, QColor(0, 0, 0, 110))

            painter.setPen(QPen(QColor("#0078D7"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._current_rect)

            rx = self.full_pixmap.width() / max(1.0, float(self.width()))
            ry = self.full_pixmap.height() / max(1.0, float(self.height()))
            pw = int(round(self._current_rect.width() * rx))
            ph = int(round(self._current_rect.height() * ry))
            label = f"{pw} × {ph} px"
            painter.setFont(self._badge_font)
            bw = int(self._badge_fm.horizontalAdvance(label)) + 16
            bh = int(self._badge_fm.height()) + 8
            bx = self._current_rect.left()
            by = self._current_rect.top() - bh - 6
            if by < 8:
                by = self._current_rect.top() + 6
            badge = QRect(bx, by, bw, bh)
            painter.fillRect(badge, QColor(0, 95, 184, 230))
            painter.setPen(Qt.GlobalColor.white)
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)
        else:
            painter.fillRect(self.rect(), QColor(0, 0, 0, 95))
            multi_hint = f" / Tab: 別モニター切替 ({self._screen_index + 1}/{len(self._screens)})" if len(self._screens) > 1 else ""
            banner_text = f"ドラッグして撮影範囲を選択（Enter: 全画面撮影{multi_hint} / Esc・右クリック: キャンセル）"
            painter.setFont(self._banner_font)
            bw = int(self._banner_fm.horizontalAdvance(banner_text)) + 32
            bh = int(self._banner_fm.height()) + 16
            bx = (self.width() - bw) // 2
            badge = QRect(bx, 24, bw, bh)
            painter.setBrush(QColor(255, 255, 255, 240))
            painter.setPen(QPen(QColor("#005FB8"), 1))
            painter.drawRoundedRect(badge, 6, 6)
            painter.setPen(QColor("#222222"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, banner_text)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self._finish(None)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._start_pos = event.position().toPoint()
            self._current_rect = QRect(self._start_pos, self._start_pos)
            self.update()

    def mouseMoveEvent(self, event):
        if self._start_pos is not None:
            cur = event.position().toPoint()
            self._current_rect = QRect(self._start_pos, cur).normalized().intersected(self.rect())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._start_pos is not None:
            rect = self._current_rect
            self._start_pos = None
            if rect.width() >= 6 and rect.height() >= 6:
                rx = self.full_pixmap.width() / max(1.0, float(self.width()))
                ry = self.full_pixmap.height() / max(1.0, float(self.height()))
                src = QRect(
                    int(round(rect.x() * rx)),
                    int(round(rect.y() * ry)),
                    max(1, int(round(rect.width() * rx))),
                    max(1, int(round(rect.height() * ry))),
                )
                cropped = self.full_pixmap.copy(src)
                cropped.setDevicePixelRatio(1.0)
                self.last_capture_rect = QRect(src)
                self.last_capture_screen_index = int(self._screen_index)
                self._finish(cropped)
            else:
                self._current_rect = QRect()
                self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._finish(None)
        elif event.key() == Qt.Key.Key_Tab and len(self._screens) > 1:
            self._activate_screen(self._screen_index + 1)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            full_copy = self.full_pixmap.copy()
            full_copy.setDevicePixelRatio(1.0)
            self.last_capture_rect = QRect(self.full_pixmap.rect())
            self.last_capture_screen_index = int(self._screen_index)
            self._finish(full_copy)

class ToastBanner(QLabel):
    """作業を中断させずに保存完了や通知をスマートに表示する非モーダル通知"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(
            "QLabel {"
            "  background-color: #1A4B7C;"
            "  color: #FFFFFF;"
            "  border: 1px solid #10355B;"
            "  border-radius: 8px;"
            "  padding: 8px 18px;"
            "  font-size: 9.5pt;"
            "  font-weight: bold;"
            "}"
        )
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text, duration_ms=2500):
        self.setText(text)
        self.adjustSize()
        self._reposition()
        self.show()
        self.raise_()
        self._timer.start(duration_ms)

    def _reposition(self):
        parent = self.parentWidget()
        if parent is not None:
            margin_x = 18
            win = parent.window()
            margin_y = 40 if (hasattr(win, "quick_hint_bar") and win.quick_hint_bar.isVisible()) else 18
            x = max(margin_x, parent.width() - self.width() - margin_x)
            y = max(12, parent.height() - self.height() - margin_y)
            self.move(x, y)

    def mousePressEvent(self, event):
        self.hide()
        self._timer.stop()

class AboutDialog(QDialog):
    """アプリアイコン・バージョン・最新ハイライトを見やすく表示するバージョン情報ダイアログ"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} について")
        self.setModal(True)
        self.setFixedSize(480, 410)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)

        # ヘッダー（アイコン + アプリ名 + バージョンバッジ）
        header = QFrame(self)
        header.setStyleSheet(
            "QFrame { background-color: #EAF3FC; border: 1px solid #C5DCF5; border-radius: 8px; }"
        )
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 14, 16, 14)
        header_layout.setSpacing(14)

        icon_label = QLabel(header)
        icon_label.setStyleSheet("border: none; background: transparent;")
        icon_path = resource_path("icon.ico")
        if os.path.exists(icon_path):
            pix = QIcon(icon_path).pixmap(52, 52)
            icon_label.setPixmap(pix)
        else:
            icon_label.setText("✏️")
            icon_label.setFont(QFont(DEFAULT_FONT_FAMILY, 24))
        header_layout.addWidget(icon_label)

        title_col = QVBoxLayout()
        title_col.setSpacing(4)

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_lbl = QLabel(APP_NAME, header)
        name_lbl.setStyleSheet("border: none; background: transparent; color: #163B65; font-size: 14pt; font-weight: bold;")
        ver_lbl = QLabel(f" {APP_VERSION} ", header)
        ver_lbl.setStyleSheet(
            "background-color: #005FB8; color: #FFFFFF; border: none; "
            "border-radius: 9px; padding: 2px 9px; font-size: 9pt; font-weight: bold;"
        )
        name_row.addWidget(name_lbl)
        name_row.addWidget(ver_lbl)
        name_row.addStretch()
        title_col.addLayout(name_row)

        sub_lbl = QLabel("素早く書いて、相手に早く伝える画像・PDF注釈ツール", header)
        sub_lbl.setStyleSheet("border: none; background: transparent; color: #3A5575; font-size: 9pt;")
        title_col.addWidget(sub_lbl)
        header_layout.addLayout(title_col, 1)
        layout.addWidget(header)

        # バージョンハイライトカード
        info_browser = QTextBrowser(self)
        info_browser.setStyleSheet(
            "QTextBrowser { background-color: #FFFFFF; border: 1px solid #D5DBE2; border-radius: 6px; padding: 6px; }"
        )
        info_browser.setHtml(
            f"""
            <div style="font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: 9pt; color: #222222; line-height: 1.55;">
              <div style="font-weight: bold; color: #005FB8; font-size: 10pt; margin-bottom: 6px;">
                ✨ {APP_VERSION} の主なハイライト
              </div>
              <table width="100%" cellpadding="3" cellspacing="0">
                <tr><td width="24" valign="top">🗂️</td><td><b>PDF・画像の回転 / 分割 / 結合・変換</b>：複数ファイルのPDF結合・画像連結、PDFページ分割・抽出・並べ替え・回転、一括回転・反転・形式変換に対応</td></tr>
                <tr><td valign="top">📱</td><td><b>幅広いファイル形式に対応</b>：iPhone標準の HEIC / HEIF、AVIF、WebP、TIFF（複数ページ対応）、JFIF、ICO、SVG を含む主要形式の読み書きに対応</td></tr>
                <tr><td valign="top">📉</td><td><b>容量を変更して保存</b>：形式・画質・解像度・目標容量を先に設定し、容量入りファイル名で保存後にエクスプローラーで表示</td></tr>
                <tr><td valign="top">🖨️</td><td><b>印刷 ＆ 印刷プレビュー対応</b>：用紙サイズ・向き自動判定・余白・拡大縮小・ページ指定・全タブ一括印刷をライブプレビュー付きで快適に操作可能</td></tr>
                <tr><td valign="top">✨</td><td><b>滑らかな背景表示 ＆ 安定性向上</b>：縮小/拡大時の背景補間を改善し、画像連結・PDF保存・描画リソース管理を強化</td></tr>
                <tr><td valign="top">🔒</td><td><b>上書き保護機能 ＆ 状態バッジ</b>：PDF・画像・.hwi の初期上書き保護を個別設定でき、赤色バッジやタブ🔒で一目で保護状態を確認可能</td></tr>
                <tr><td valign="top">⚡</td><td><b>高速化 ＆ 複数ページPDF対応</b>：連続スクロール二分探索・描画キャッシュ・サムネイル・タブ並べ替えに対応</td></tr>
              </table>
              <hr style="border: none; border-top: 1px solid #E5E9EF; margin: 8px 0;">
              <div style="color: #666666; font-size: 8pt;">
                動作環境: Windows 10 / Windows 11 &nbsp;|&nbsp; プロジェクト形式: .hwi ({PROJECT_FORMAT_VERSION})
              </div>
            </div>
            """
        )
        layout.addWidget(info_browser, 1)

        # フッターボタン
        btn_row = QHBoxLayout()
        help_btn = QPushButton("📖 ヘルプセンターを開く", self)
        help_btn.clicked.connect(self._open_help_from_about)
        close_btn = QPushButton("閉じる", self)
        close_btn.setDefault(True)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(help_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _open_help_from_about(self):
        parent = self.parent()
        self.accept()
        if parent is not None and hasattr(parent, "show_help_center"):
            parent.show_help_center(0)

class UiFontScaleDialog(QDialog):
    """ツールバー・各説明文・メニューの文字サイズをライブ確認しながら調整するダイアログ"""

    def __init__(self, parent=None, current_pct=100, on_preview_cb=None):
        super().__init__(parent)
        self.setWindowTitle("文字サイズの調整（ツールバー・説明文）")
        self.setModal(True)
        self.resize(560, 330)
        self._initial_pct = clamp_ui_font_scale_pct(current_pct)
        self._selected_pct = self._initial_pct
        self._on_preview_cb = on_preview_cb
        self._accepted = False
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(55)
        self._preview_timer.timeout.connect(self._flush_preview)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        desc = QLabel(
            "ツールバー・メニュー・右クリックの説明カード・ヘルプ画面・ヒントバー・ステータスバーの文字サイズをまとめて調整できます。",
            self,
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #344356; font-size: 9pt;")
        layout.addWidget(desc)

        slider_row = QHBoxLayout()
        slider_row.setSpacing(10)
        slider_row.addWidget(QLabel("文字サイズ:", self))
        self.slider = QSlider(Qt.Orientation.Horizontal, self)
        self.slider.setRange(UI_FONT_SCALE_MIN, UI_FONT_SCALE_MAX)
        self.slider.setSingleStep(5)
        self.slider.setPageStep(10)
        self.slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.slider.setTickInterval(10)
        self.slider.setValue(self._initial_pct)
        self.slider.valueChanged.connect(self._on_slider_changed)
        slider_row.addWidget(self.slider, 1)

        self.pct_lbl = QLabel(f"{self._initial_pct}%", self)
        self.pct_lbl.setMinimumWidth(48)
        self.pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pct_lbl.setStyleSheet("color: #005FB8; font-size: 11pt; font-weight: bold;")
        slider_row.addWidget(self.pct_lbl)
        layout.addLayout(slider_row)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        preset_row.addWidget(QLabel("プリセット:", self))
        for pct, lbl in ((85, "小 85%"), (100, "標準 100%"), (120, "大 120%"), (135, "特大 135%"), (150, "最大 150%")):
            b = QPushButton(lbl, self)
            b.setStyleSheet("QPushButton { padding: 3px 8px; min-width: 0px; font-size: 8.5pt; }")
            b.clicked.connect(lambda _c=False, v=pct: self.slider.setValue(v))
            preset_row.addWidget(b)
        preset_row.addStretch(1)
        layout.addLayout(preset_row)

        preview_box = QFrame(self)
        preview_box.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #C5DCF5; border-radius: 6px; }"
        )
        pl = QVBoxLayout(preview_box)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.setSpacing(5)
        self.preview_title = QLabel("プレビュー: 吹き出し（コールアウト）ツール", preview_box)
        self.preview_body = QLabel(
            "指したい場所からドラッグしてコメントを作成します。ツールバーの「保存」「撮影」「編集」や右クリック説明文がこの大きさで表示されます。",
            preview_box,
        )
        self.preview_body.setWordWrap(True)
        pl.addWidget(self.preview_title)
        pl.addWidget(self.preview_body)
        layout.addWidget(preview_box, 1)

        note = QLabel("※ 次回起動時にも同じサイズを使う場合は「設定保存」をクリックしてください。", self)
        note.setStyleSheet("color: #5E6B7D; font-size: 8.2pt;")
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        reset_btn = QPushButton("標準 (100%) に戻す", self)
        reset_btn.clicked.connect(lambda: self.slider.setValue(UI_FONT_SCALE_DEFAULT))
        btn_row.addWidget(reset_btn)
        btn_row.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        localize_button_box(buttons, ok_text="このサイズにする", cancel_text="キャンセル")
        for std_btn in (QDialogButtonBox.StandardButton.Ok, QDialogButtonBox.StandardButton.Cancel):
            b = buttons.button(std_btn)
            if b is not None:
                b.setMinimumWidth(0)
                b.setStyleSheet("QPushButton { padding: 5px 14px; min-width: 0px; }")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        btn_row.addWidget(buttons)
        layout.addLayout(btn_row)

        self._update_preview_labels(self._initial_pct)

    def _update_preview_labels(self, pct):
        self.pct_lbl.setText(f"{pct}%")
        apply_scaled_stylesheet(
            self.preview_title,
            "border: none; color: #163B65; font-size: 9.6pt; font-weight: bold;",
        )
        apply_scaled_stylesheet(
            self.preview_body,
            "border: none; color: #1B2430; font-size: 8.5pt;",
        )

    def _flush_preview(self):
        if callable(self._on_preview_cb):
            self._on_preview_cb(self._selected_pct)

    def _on_slider_changed(self, value):
        pct = clamp_ui_font_scale_pct(value)
        self._selected_pct = pct
        self._update_preview_labels(pct)
        if callable(self._on_preview_cb):
            self._preview_timer.start()

    def accept(self):
        self._preview_timer.stop()
        self._accepted = True
        self._flush_preview()
        super().accept()

    def reject(self):
        self._preview_timer.stop()
        if not self._accepted and callable(self._on_preview_cb) and self._selected_pct != self._initial_pct:
            self._on_preview_cb(self._initial_pct)
        super().reject()

    def closeEvent(self, event):
        self._preview_timer.stop()
        super().closeEvent(event)

    def get_scale_pct(self):
        return self._selected_pct


class HelpCenterDialog(QDialog):
    """検索対応・タブ切替式のわかりやすい統合ヘルプセンター"""

    TOOL_GUIDE_DATA = [
        (
            "取り込み・共有（最短フロー）",
            "#EAF3FC",
            "#005FB8",
            [
                ("📸 画面撮影", "Ctrl+Shift+A", "画面上の好きな範囲をドラッグして撮影し、そのまま編集を始められます（Enterで全画面撮影）。"),
                ("📋 画像コピー", "Ctrl+Shift+C", "完成した注釈画像をクリップボードにコピーします。Teams・Slack・メール・Wordへすぐ貼り付けできます。"),
                ("📂 開く / タブ表示", "Ctrl+O / Ctrl+T", "PNG・JPG・BMP・GIF・WebP・PDF・プロジェクト(.hwi)をタブで複数同時に開けます。ウィンドウへのドラッグ＆ドロップや、タブのドラッグ並べ替えに加え、タブバー右上の「⇅」ボタン・タブ右クリック・「表示」メニューからファイル名・更新日時・種類・サイズ・フォルダ・ページ数（昇順/降順）や逆順で一括並べ替えできます。"),
                ("🖼️ 画像挿入 / 連結", "Ctrl+ドロップ", "別の画像やPDFページを注釈として重ねて配置（右クリックで枠線・影表示も可）。編集メニューから2枚の画像を左右・上下に並べるBefore/After連結も可能です。"),
                ("📄 新規 / 外周枠線・影", "Ctrl+N", "白紙キャンバスの作成に加え、編集メニューから白背景スクショが資料に埋もれない『外周の枠線・ドロップシャドウ』をワンクリックで追加できます。"),
            ],
        ),
        (
            "線・マーカー・図形・目隠し・強調",
            "#EEF8F0",
            "#2E7D32",
            [
                ("📏 直線 / 矢印 / 両矢印", "L / A", "ドラッグで描画します。Shiftキーを押しながら描くと水平・垂直・45°にきれいに揃います。右クリックで実線・破線・点線や両矢印へ変更できます。"),
                ("↪️ カーブ矢印 / 折れ線矢印", "K / J", "途中の文字やボタンを避けて指し示せる曲線矢印・L字/クランク折れ線矢印です。選択して中央のオレンジ丸ハンドルをドラッグすると曲がり具合を自在に変えられます。"),
                ("🖊️ 曲線(手描き) / マーカー", "P / H", "自由な手描き線や半透明の蛍光ペン（マーカー）を引けます。Shiftキーを押しながら引くと真っ直ぐな蛍光マーカーになります。"),
                ("🧹 消しゴム", "E", "ドラッグして触れた手描き線や図形・スタンプをまとめて直感的に消去できます。太さ設定に合わせて消しゴムサイズも変わります。"),
                ("🔲 四角 / 角丸 / 丸 / 三角 / 多角形 / 星 / 雲", "R / O", "枠のみ・塗りつぶし・半透明塗りの3モード対応。作成後は四隅ハンドルで変形、上部緑ハンドルで5°単位（Shiftで15°単位）に回転できます。"),
                ("⌜⌟ カギ括弧 / 角括弧 / 波括弧 / 四隅枠", "図形メニュー", "日本語のカギ括弧「 」（ペア・片方）、角括弧 [ ]（左右/上下・片方）、波括弧 { }（左右/上下・片方）、四隅L字枠をドラッグ1発で配置。範囲や項目のグループ化に便利です。"),
                ("✓ チェック / ✕ バツ", "図形メニュー", "OK・確認済みのチェックマークや、NG・削除箇所を示すバツ印をきれいに描画できます。"),
                ("🔍 ルーペ（拡大鏡）", "Z", "細かい文字やUIボタンを丸型/角丸レンズで2倍〜4倍にクッキリ拡大表示します。水色ハンドルを引き出すと離れた場所を指す引き出しルーペにもなります。"),
                ("🔦 スポットライト", "S", "ドラッグした範囲だけ明るく残し、周囲を暗くして見てほしい場所を一瞬で伝えます。右クリックで周囲の暗さを3段階調整できます。"),
                ("🏁 モザイク / 💧 ぼかし", "M / U", "個人情報や機密部分を四角くドラッグするだけでモザイクまたは滑らかなすりガラス風ぼかしで目隠しできます。後から移動・削除も自由です。"),
                ("🔢 連番 / 🏷️ 定型スタンプ", "N / G", "1, 2, 3... の丸数字スタンプ(N)に加え、『重要』『確認』『OK』『NG』『注意』『済』『👉 ここ』の定型ラベルスタンプ(G)を1クリックで押せます。"),
            ],
        ),
        (
            "文字・吹き出し・色・キャンバス調整",
            "#FFF8EC",
            "#C66A00",
            [
                ("💬 吹き出し", "B", "指したい場所からコメントを置きたい場所へドラッグ→文字入力で、矢印しっぽ付き吹き出しを1発作成。オレンジ丸ハンドルで先端だけ動かせます。"),
                ("🔤 文字入力", "T", "定型文ボタン・入力履歴・Ctrl+Enter即確定に対応。「見やすい背景・枠を付ける」にチェックすれば背景写真の上でもくっきり読めます。"),
                ("🎨 色選択（線・枠 / 文字 / 背景・塗色）", "クリック", "ツールバー2段目に「線・枠の色」「文字の色」「背景・塗色」「塗り」「太さ」「サイズ」を単純な色見本と文字付きで常に表示しています。各色ボタンを押すと16色のミニパレット（＋スポイトで取得した色・最近使った色・お気に入り・「同じ色にする」）が開き、「🎨 もっと細かく選ぶ...」から48色パレットや色コード・不透明度・自由作成タブも使えます。"),
                ("💉 スポイト", "I", "画像上の任意の色を吸い取って最大12色まで候補として保存します（線色や塗色などへすぐには反映されません）。連続で色を取得でき、右クリックまたはEscキーで選択ツールに戻ったあと、各色ボタンの色選択画面や詳細画面から使いたい色を選べます。「設定保存」で次回起動時も保持されます。"),
                ("✂️ 切り抜き", "C", "必要な部分だけをドラッグ選択し、Enterキー・ダブルクリック・下部ボタンでトリミングします。既存注釈も自動で位置補正されます。"),
                ("⏹️ 余白調整", "ドラッグ", "周囲の青いバーを外へドラッグすると余白が広がり、広げた余白は内へドラッグして削れます（元画像自体は保護されます）。"),
            ],
        ),
        (
            "PDF編集・保存・プロジェクト管理",
            "#F5EFFA",
            "#6A1B9A",
            [
                ("📑 複数ページPDF", "移動方法 ▾", "複数ページPDFは初期状態で全ページを縦に並べた連続スクロール表示で滑らかに移動・注釈できます。ツールバー右端の「移動方法 ▾」または「表示」メニューから、連続スクロール・ボタン/番号指定・スクロール端ホイール・Alt+ホイール・常時ホイール・左サムネイル一覧・PageUp/PageDownキーを自由に選べます。また、PDFを開いたときは初期設定で「🔒 上書き禁止」が有効になります。設定を次回も使う場合は「⚙️ 設定保存」ボタンを押してください。"),
                ("⚙️ 設定の保存", "ツールバー / ステータスバー / メニュー", "設定は自動保存されません。ページ移動方法・サムネイル表示・PageUp/PageDown・ヒントバー・グリッド・最近使ったファイル・PDF/画像/プロジェクト(.hwi)を開いたときの上書き禁止初期設定や、線色・文字色・塗色・太さ・フォント等の描画初期設定を次回以降も引き継ぎたい場合は、ツールバー右端または画面右下の「⚙️ 設定保存」ボタン、「ファイル」→「⚙️ 設定を保存」、または上書き保護ボタン横の「▾」メニュー→「⚙️ 設定を保存」をクリックしてください（アプリと同じフォルダの HandwrittenImageMiya_settings.json に保存されます）。"),
                ("🔒 上書き禁止 / 保存 / 名前を付けて保存 / 容量を変更して保存", "Ctrl+S / Shift+S", "PDFを開いたときは初期設定で赤色の「🔒 上書き禁止中」バッジ（ツールバー左端・画面右下ステータスバー）とタブの「🔒」表示が有効になり、元ファイルへの直接上書き（Ctrl+S / Ctrl+P）を防いで「名前を付けて保存」を案内します。通常の「💾 名前を付けて保存」はそのまま標準画質で保存され、隣の「📉 容量を変更して保存」ボタン（「ファイル」メニューにもあり）を押すと、先に形式（JPG / PNG / PDF / .hwi）・プリセット・画質・解像度DPI・サイズ縮小・白黒化・目標容量を設定でき、容量入りファイル名（例: report_386KB.pdf）で保存先を選んで保存すると、完了後に保存先フォルダがエクスプローラーで選択状態として開きます。現在開いているタブだけ上書きを許可したい場合はツールバーまたは右下の「🔒 上書き禁止中」をクリックして「🔓 上書き可」へ切り替えでき、PDF・画像・プロジェクト(.hwi)を開いたときの初期動作自体は「▾」メニュー（または「ファイル」→「🔒 上書き保護の初期設定」）から個別に切り替えて「⚙️ 設定を保存」で保存できます。複数ページPDFは未編集ページを元の高画質のまま維持することも、再圧縮して軽量化することもできます。"),
                ("📦 プロジェクト保存 (.hwi)", "Ctrl+P", "すべての注釈を動かせる状態のまま高速保存します。複数ページPDFを開いている場合も全ページ分の注釈を丸ごと保存・再開できます。"),
                ("📑 全タブをまとめて保存", "Ctrl+Shift+P", "開いている全タブを1つのPDF（閲覧・共有用）または1つの.hwi（全タブと注釈をそのまま復元できる編集用）にまとめて名前を付けて保存できます。"),
                ("🖨️ 印刷 / 印刷プレビュー", "Ctrl+Alt+P", "ツールバーの「🖨️ 印刷」または「ファイル」メニューからライブ印刷プレビュー画面を開き、そのままプリンター選択・部数・カラー/白黒・両面印刷・PDF出力まで完結できます。縦と横のページが混在していても「向きが違うページを自動で90°回転して収める」（初期ON）により、どのプリンターでも用紙いっぱいに揃えて印刷できます（Windows 11標準の印刷画面側にはOS仕様上プレビューが表示されないため、通常はこの画面から直接「印刷を実行」してください）。"),
                ("🗂️ 回転 / 分割 / 結合 / 変換", "ツールバー / ファイルメニュー", "「🗂️ 回転/分割/結合」画面から3つの機能が使えます。(1) 結合・連結: 複数のPDF・画像（HEIC/HEIF/AVIF/WebP/TIFF/JFIF/ICO/SVG含む）を順序・ページ範囲・回転・反転付きで1つのPDF（劣化なし）や縦/横1枚の画像へ結合。(2) PDF分割・抽出・整理: サムネイルを見ながらページごとの回転・順序入替・逆順・削除を行い、1ページずつ分割・指定枚数ごと分割・範囲/選択抽出・整理後PDF保存・画像書き出しを実行。(3) 一括回転・反転・変換: 複数ファイルをまとめて回転・反転・形式変換（PDF / JPG / PNG / WebP / TIFF / AVIF / HEIC / BMP）します（GIF/ICO/SVG維持はPNGで保存）。"),
            ],
        ),
    ]

    SHORTCUT_DATA = [
        (
            "ファイル・画面撮影・すぐ共有",
            [
                ("Ctrl + Shift + A", "画面を範囲選択して撮影し、すぐ編集を開始"),
                ("Ctrl + Shift + C", "完成画像をクリップボードにコピー（チャットや資料へ即貼付）"),
                ("Ctrl + Shift + V", "クリップボードの画像を新規キャンバスとして開く"),
                ("Ctrl + N", "新規白紙キャンバスを作成（新しいタブ）"),
                ("Ctrl + T / Ctrl + W", "新しいタブを開く / 現在のタブを閉じる"),
                ("Ctrl + Tab / Shift+Tab", "次のタブ / 前のタブへ切り替え"),
                ("Ctrl + O", "画像・PDF・プロジェクト(.hwi)をタブで開く"),
                ("Ctrl + S", "上書き保存"),
                ("Ctrl + Shift + S", "名前を付けて保存（JPG / PNG / PDF）"),
                ("Ctrl + P", "再編集用プロジェクト(.hwi)として保存"),
                ("Ctrl + Shift + P", "開いている全タブを1つのPDF / .hwiにまとめて保存"),
                ("Ctrl + Shift + R", "直前と同じ範囲を再撮影"),
                ("Ctrl + F", "PDF内の文字を検索"),
                ("Ctrl + Shift + L", "右側に注釈一覧パネルを表示 / 非表示"),
                ("Ctrl + Shift + G / Ctrl + Alt + G", "選択注釈をグループ化 / グループ解除"),
                ("Ctrl + Alt + C / Ctrl + Alt + V", "選択注釈の書式をコピー / 貼り付け"),
                ("Ctrl + Alt + P", "印刷プレビューを開いて印刷（ページ指定・全タブ印刷対応）"),
            ],
        ),
        (
            "1キーで瞬時にツール切替（文字入力欄以外）",
            [
                ("V / Esc", "選択・移動ツールへ戻る（配置待ち・切り抜きキャンセルも可）"),
                ("X", "PDF文字選択ツール（ドラッグ / ダブルクリックで単語 / トリプルクリックで1行 / Ctrl+Aで全選択 → コピー・マーカー・下線・取消線・目隠し・削除）"),
                ("E", "消しゴムツール（ドラッグで触れた注釈を消去）"),
                ("L / A / K / J", "直線 / 矢印 / カーブ矢印 / 折れ線(L字)矢印"),
                ("P / H", "曲線（フリーハンド） / マーカー（蛍光ペン）"),
                ("R / O", "四角 / 丸・楕円"),
                ("T / B", "文字入力 / 吹き出し（コールアウト）"),
                ("N / G", "連番スタンプ / 定型ラベルスタンプ（重要・確認・OK・NG等）"),
                ("M / U", "モザイク（目隠し） / すりガラス風ぼかし"),
                ("S / Z", "スポットライト（注目枠） / ルーペ（拡大鏡）"),
                ("C / I", "切り抜き（トリミング） / スポイト（色取得）"),
                ("[ / ]", "線の太さを1段階 細く / 太くする"),
            ],
        ),
        (
            "編集・配置・微調整",
            [
                ("Ctrl + Z / Ctrl + Y", "元に戻す / やり直す（Ctrl + Shift + Z も対応）"),
                ("Ctrl + C / Ctrl + X / Ctrl + V", "選択注釈のコピー / 切り取り / 貼り付け（タブ間での移動・複製や外部スクショ貼付にも対応）"),
                ("Ctrl + D", "選択中の注釈を複製"),
                ("Ctrl + A / Delete", "すべての注釈を選択 / 選択中の注釈を削除（Backspaceも可）"),
                ("矢印キー / Shift + 矢印", "選択中の注釈を 1px / 10px ずつ微調整移動"),
                ("Ctrl + B / Ctrl + I", "テキスト・吹き出しの 太字 / 斜体 を切り替え"),
                ("Ctrl + Enter", "テキスト・吹き出し入力ダイアログをすぐ確定"),
                ("Enter", "切り抜き範囲を確定（切り抜きツール中）"),
            ],
        ),
        (
            "表示・ズーム・マウス便利操作",
            [
                ("Ctrl + ホイール", "マウスカーソル位置を中心に拡大・縮小"),
                ("Shift + ホイール", "横スクロール"),
                ("Space + ドラッグ / 中ボタン", "キャンバスを手のひらスクロール（パン移動）"),
                ("Ctrl + + / Ctrl + -", "拡大 / 縮小"),
                ("Ctrl + 0 / Ctrl + 9", "100%表示 / 画面サイズに合わせる"),
                ("Ctrl + G", "位置合わせ用の補助グリッド表示を切り替え"),
                ("PageUp / PageDown", "複数ページPDF / プロジェクトの前・次ページへ移動（表示メニューでON/OFF可）"),
                ("Shift + ドラッグ描画", "線・矢印を水平/垂直/45°固定、図形を正方形/正円に固定"),
                ("ダブルクリック", "文字・吹き出し・連番スタンプの内容をその場で編集"),
                ("Ctrl + ファイルドロップ", "ドロップした画像を注釈として既存キャンバス内へ挿入"),
                ("F1", "このヘルプセンターを開く"),
            ],
        ),
    ]

    TIPS_AND_FAQ_DATA = [
        (
            "⚡ レシピ1：5秒で画面を撮ってチャットに送る",
            "1. ツールバーの「📸 画面撮影」（Ctrl+Shift+A）を押して欲しい範囲をドラッグします。\n"
            "2. 「B」キーで吹き出し、または「A」キーで矢印をサッと描きます。\n"
            "3. 「📋 画像コピー」（Ctrl+Shift+C）を1クリックして、Teams・Slack・メール上で Ctrl+V するだけで完了です！保存ファイルでデスクトップが散らかりません。",
        ),
        (
            "🪄 レシピ2：修正液テクニック（画像上の不要文字を自然に消す）",
            "1. 「I」キーでスポイトを選び、消したい文字の周りの背景色を左クリックして保存します（複数色ある場合は続けて取得できます）。\n"
            "2. 右クリック（またはEscキー）で選択ツールに戻り、「R」キーで四角ツールを選びます。背景・塗色や線・枠色のボタンから「スポイトで取得した色」を選ぶと、背景と同じ色で自然に隠せます。",
        ),
        (
            "🔦 レシピ3：複雑な画面で「ここを見て！」を一瞬で伝える",
            "1. 「S」キー（スポットライト）で注目箇所をドラッグすると周囲が暗くなり視線が一点に集中します。\n"
            "2. 「N」キー（連番スタンプ）で操作順に 1, 2, 3 と番号を打ち、「B」キー（吹き出し）で一言添えると、誰でも迷わない手順書が一瞬で完成します。",
        ),
        (
            "📑 レシピ4：複数ページPDFを劣化させずまとめて注釈保存",
            "PDFを開いてページをめくりながら注釈を入れていくと、全ページの編集内容が自動で記憶されます。"
            "最後に「💾 保存」または「名前を付けて保存（PDF）」を実行すると、編集していないページは元の鮮明な文字データのまま保持して1つのPDFに書き出します。",
        ),
        (
            "❓ Q. 後から文字を直したり矢印を動かしたりしたい",
            "JPGやPNGで保存すると画像として焼き込まれます。後から修正する可能性がある資料は「📦 プロジェクト保存」（Ctrl+P）で .hwi 形式でも保存しておくと、いつでも注釈を編集できる状態で再開できます。",
        ),
        (
            "❓ Q. 余白調整で元画像の内側まで切れないのはなぜ？",
            "「⏹️ 余白調整」はうっかり元画像を削りすぎないよう元画像を保護する設計です。画像自体を切り詰めたい場合は、隣の「✂️ 切り抜き」（Cキー）をお使いください。",
        ),
        (
            "❓ Q. 塗りつぶし図形の内側をクリックしても動かせますか？",
            "はい。塗りつぶし・半透明塗りの図形は内側どこをクリックしても掴んで移動できます。透過（枠のみ）の図形は、枠の中にある別の文字を選びやすいよう枠線部分のみ掴める設計になっています。",
        ),
    ]

    def __init__(self, parent=None, initial_tab=0, initial_query="", on_font_scale_changed=None):
        super().__init__(parent)
        self._on_font_scale_changed = on_font_scale_changed
        self.setWindowTitle(f"{APP_NAME} ヘルプセンター ({APP_VERSION})")
        self.resize(800, 600)
        self.setMinimumSize(640, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(10)

        # 上部ヘッダーバナー＋リアルタイム検索欄
        header = QFrame(self)
        header.setStyleSheet(
            "QFrame { background-color: #EAF3FC; border: 1px solid #C5DCF5; border-radius: 7px; }"
        )
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(14, 10, 14, 10)
        h_layout.setSpacing(12)

        icon_lbl = QLabel(header)
        icon_lbl.setStyleSheet("border: none; background: transparent;")
        icon_path = resource_path("icon.ico")
        if os.path.exists(icon_path):
            icon_lbl.setPixmap(QIcon(icon_path).pixmap(34, 34))
        else:
            icon_lbl.setText("📖")
            icon_lbl.setFont(QFont(DEFAULT_FONT_FAMILY, 18))
        h_layout.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        t_lbl = QLabel(f"{APP_NAME} ヘルプセンター  ({APP_VERSION})", header)
        t_lbl.setStyleSheet("border: none; background: transparent; color: #163B65; font-size: 12pt; font-weight: bold;")
        s_lbl = QLabel("素早く書いて、相手に早く伝えるための操作ガイド", header)
        s_lbl.setStyleSheet("border: none; background: transparent; color: #3A5575; font-size: 9pt;")
        title_box.addWidget(t_lbl)
        title_box.addWidget(s_lbl)
        h_layout.addLayout(title_box, 1)

        self.search_input = QLineEdit(header)
        self.search_input.setPlaceholderText("🔍 キーワード検索（例: 吹き出し, PDF, 色, 切り抜き）")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setFixedWidth(285)
        self.search_input.textChanged.connect(self._on_search_changed)
        h_layout.addWidget(self.search_input)

        layout.addWidget(header)

        # 5つのタブ構成
        self.tabs = QTabWidget(self)
        self.quick_browser = self._make_browser()
        self.guide_browser = self._make_browser()
        self.shortcut_browser = self._make_browser()
        self.tips_browser = self._make_browser()
        self.readme_browser = self._make_browser()

        self.tabs.addTab(self.quick_browser, "🚀 かんたんスタート")
        self.tabs.addTab(self.guide_browser, "🎨 ツール・機能ガイド")
        self.tabs.addTab(self.shortcut_browser, "⌨️ ショートカット一覧")
        self.tabs.addTab(self.tips_browser, "💡 活用コツ・Q&A")
        self.tabs.addTab(self.readme_browser, "📄 Readme")

        layout.addWidget(self.tabs, 1)

        # フッター
        footer = QHBoxLayout()
        footer.setSpacing(6)
        hint = QLabel("F1キーでいつでも開けます。上部検索欄で絞り込めます。", self)
        hint.setStyleSheet("color: #666666; font-size: 8.8pt;")
        footer.addWidget(hint, 1)

        footer.addWidget(QLabel("文字サイズ:", self))
        font_down_btn = QToolButton(self)
        font_down_btn.setText("－")
        font_down_btn.setToolTip("説明文・ツールバーの文字を小さくする (-10%)")
        font_down_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        font_down_btn.clicked.connect(lambda: self._step_ui_font_scale(-10))
        self.help_font_pct_lbl = QLabel(f"{get_ui_font_scale_pct()}%", self)
        self.help_font_pct_lbl.setMinimumWidth(38)
        self.help_font_pct_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.help_font_pct_lbl.setStyleSheet("color: #163B65; font-weight: bold; font-size: 8.6pt;")
        font_up_btn = QToolButton(self)
        font_up_btn.setText("＋")
        font_up_btn.setToolTip("説明文・ツールバーの文字を大きくする (+10%)")
        font_up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        font_up_btn.clicked.connect(lambda: self._step_ui_font_scale(10))
        footer.addWidget(font_down_btn)
        footer.addWidget(self.help_font_pct_lbl)
        footer.addWidget(font_up_btn)

        about_btn = QPushButton("ℹ️ バージョン情報", self)
        about_btn.clicked.connect(self._open_about)
        close_btn = QPushButton("閉じる", self)
        close_btn.setDefault(True)
        close_btn.clicked.connect(self.accept)
        footer.addWidget(about_btn)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

        self._render_quick_start()
        self._render_readme()
        self._apply_filter("")

        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)
        if initial_query:
            self.search_input.setText(str(initial_query))

    def _make_browser(self):
        b = QTextBrowser(self)
        b.setOpenExternalLinks(True)
        b.setFont(make_scaled_ui_font(9.0))
        b.setStyleSheet("QTextBrowser { background-color: #FFFFFF; border: none; padding: 8px; }")
        return b

    def _step_ui_font_scale(self, delta):
        target = clamp_ui_font_scale_pct(get_ui_font_scale_pct() + delta)
        if callable(self._on_font_scale_changed):
            self._on_font_scale_changed(target)
        else:
            from hmi_app.theme import set_ui_font_scale_pct
            set_ui_font_scale_pct(target)
        self.refresh_font_scale()

    def refresh_font_scale(self):
        pct = get_ui_font_scale_pct()
        if hasattr(self, "help_font_pct_lbl"):
            self.help_font_pct_lbl.setText(f"{pct}%")
        base_f = make_scaled_ui_font(9.0)
        for b in (self.quick_browser, self.guide_browser, self.shortcut_browser, self.tips_browser, self.readme_browser):
            b.setFont(base_f)
        self._render_quick_start()
        self._apply_filter(self.search_input.text().strip())

    def _open_about(self):
        dlg = AboutDialog(self.parent() or self)
        dlg.exec()

    def _render_quick_start(self):
        fs9 = scale_ui_pt(9.0)
        fs10 = scale_ui_pt(10.0)
        fs11 = scale_ui_pt(11.0)
        html = f"""
        <div style="font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: {fs9:g}pt; color: #222222;">
          <div style="font-size: {fs11:g}pt; font-weight: bold; color: #163B65; margin-bottom: 8px;">
            最短 3 ステップで「撮って・書いて・すぐ伝える」
          </div>

          <table width="100%" cellpadding="10" cellspacing="6">
            <tr>
              <td width="33%" valign="top" style="background-color: #EEF5FD; border: 1px solid #C6DDF5;">
                <div style="font-size: {fs10:g}pt; font-weight: bold; color: #005FB8; margin-bottom: 4px;">STEP 1. 用意する</div>
                <div>
                  ・<b>📸 画面撮影</b>（Ctrl+Shift+A）で画面を切り取り<br>
                  ・<b>📂 開く</b> またはドラッグ＆ドロップで画像・PDFを開く<br>
                  ・スクショ後に <b>Ctrl+V</b> で即貼り付け
                </div>
              </td>
              <td width="33%" valign="top" style="background-color: #EEF8F0; border: 1px solid #C3E3C8;">
                <div style="font-size: {fs10:g}pt; font-weight: bold; color: #2E7D32; margin-bottom: 4px;">STEP 2. サッと書く</div>
                <div>
                  ・<b>💬 吹き出し (B)</b> や <b>矢印 (A)</b> で指し示す<br>
                  ・<b>🔦 スポットライト (S)</b> で注目箇所を際立たせる<br>
                  ・<b>線・枠の色 / 文字の色 / 背景・塗色</b>で色や透過を変更
                </div>
              </td>
              <td width="33%" valign="top" style="background-color: #FFF6E8; border: 1px solid #F3D4A5;">
                <div style="font-size: {fs10:g}pt; font-weight: bold; color: #C66A00; margin-bottom: 4px;">STEP 3. すぐ送る</div>
                <div>
                  ・<b>📋 画像コピー</b>（Ctrl+Shift+C）を1クリック<br>
                  ・チャットやメール・資料に <b>Ctrl+V</b> で送信完了<br>
                  ・必要なら <b>💾 保存</b> や <b>📦 .hwi保存</b> で残す
                </div>
              </td>
            </tr>
          </table>

          <div style="font-size: {fs10:g}pt; font-weight: bold; color: #163B65; margin-top: 12px; margin-bottom: 6px;">
            よく使うおすすめ機能ピックアップ
          </div>
          <table width="100%" cellpadding="6" cellspacing="0" style="border-collapse: collapse;">
            <tr style="background-color: #F4F6F9;">
              <td width="160" style="border-bottom: 1px solid #E1E5EB;"><b>💬 吹き出し (B)</b></td>
              <td style="border-bottom: 1px solid #E1E5EB;">指したい場所からドラッグしてコメント入力。しっぽ先端は後からオレンジ丸ハンドルで自由に動かせます。</td>
            </tr>
            <tr>
              <td style="border-bottom: 1px solid #E1E5EB;"><b>🔦 スポットライト (S)</b></td>
              <td style="border-bottom: 1px solid #E1E5EB;">見せたい部分だけ明るく残して周囲を暗く強調。複雑な画面でも一目で伝わります。</td>
            </tr>
            <tr style="background-color: #F4F6F9;">
              <td style="border-bottom: 1px solid #E1E5EB;"><b>🏁 モザイク (M)</b></td>
              <td style="border-bottom: 1px solid #E1E5EB;">名前や住所・金額などの機密情報をドラッグするだけで手軽に目隠しできます。</td>
            </tr>
            <tr>
              <td style="border-bottom: 1px solid #E1E5EB;"><b>🔢 連番スタンプ (N)</b></td>
              <td style="border-bottom: 1px solid #E1E5EB;">クリックするだけで 1, 2, 3... の丸数字を順番に配置。手順説明に便利です。</td>
            </tr>
            <tr style="background-color: #F4F6F9;">
              <td style="border-bottom: 1px solid #E1E5EB;"><b>✂️ 切り抜き (C)</b></td>
              <td style="border-bottom: 1px solid #E1E5EB;">不要な余白や周辺部分をカットして、伝えたい部分だけをスッキリ送れます。</td>
            </tr>
            <tr>
              <td style="border-bottom: 1px solid #E1E5EB;"><b>💉 スポイト (I)</b></td>
              <td style="border-bottom: 1px solid #E1E5EB;">左クリックで色を候補として保存（最大12色・連続取得可）。線色等へすぐ反映せず、各色の選択画面から選べます。右クリックで選択に戻り、「☰ 操作メニュー」ボタンから右クリックメニューも開けます。</td>
            </tr>
          </table>
        </div>
        """
        self.quick_browser.setHtml(html)

    def _render_readme(self):
        readme_path = find_readme_path()
        if os.path.exists(readme_path):
            try:
                with open(readme_path, encoding="utf-8") as f:
                    content = f.read()
            except Exception as e:
                content = f"ファイルの読み込みに失敗しました:\n{e}"
        else:
            content = f"READMEファイルが見つかりませんでした。\n検索パス: {readme_path}"
        self.readme_browser.setMarkdown(content)

    def _on_search_changed(self, text):
        query = text.strip()
        g_cnt, s_cnt, t_cnt = self._apply_filter(query)
        if query:
            self.tabs.setTabText(1, f"🎨 ツールガイド ({g_cnt})")
            self.tabs.setTabText(2, f"⌨️ ショートカット ({s_cnt})")
            self.tabs.setTabText(3, f"💡 活用コツ・Q&A ({t_cnt})")
            # かんたんスタートまたはReadmeタブで検索を始めたら最初にヒットしたタブへ自動誘導
            cur = self.tabs.currentIndex()
            if cur in (0, 4):
                if g_cnt > 0:
                    self.tabs.setCurrentIndex(1)
                elif s_cnt > 0:
                    self.tabs.setCurrentIndex(2)
                elif t_cnt > 0:
                    self.tabs.setCurrentIndex(3)
        else:
            self.tabs.setTabText(1, "🎨 ツール・機能ガイド")
            self.tabs.setTabText(2, "⌨️ ショートカット一覧")
            self.tabs.setTabText(3, "💡 活用コツ・Q&A")

    def _apply_filter(self, query):
        q = query.lower()
        fs8 = scale_ui_pt(8.0)
        fs9 = scale_ui_pt(9.0)
        fs10 = scale_ui_pt(10.0)

        # 1. ツールガイド
        guide_parts = [f"<div style=\"font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: {fs9:g}pt; color: #222222;\">"]
        guide_hits = 0
        for cat_title, bg_hex, accent_hex, rows in self.TOOL_GUIDE_DATA:
            matched = [
                r for r in rows
                if not q or q in cat_title.lower() or q in r[0].lower() or q in r[1].lower() or q in r[2].lower()
            ]
            if not matched:
                continue
            guide_hits += len(matched)
            guide_parts.append(
                f"<div style='background-color: {bg_hex}; border-left: 4px solid {accent_hex}; "
                f"padding: 5px 10px; font-weight: bold; color: {accent_hex}; font-size: {fs10:g}pt; margin-top: 8px;'>"
                f"{cat_title}</div>"
                "<table width='100%' cellpadding='6' cellspacing='0' style='border-collapse: collapse; margin-bottom: 6px;'>"
            )
            for name, key_hint, desc in matched:
                guide_parts.append(
                    f"<tr>"
                    f"<td width='165' valign='top' style='border-bottom: 1px solid #E5E9EF;'><b>{name}</b></td>"
                    f"<td width='105' valign='top' style='border-bottom: 1px solid #E5E9EF;'>"
                    f"<span style='background-color: #EEF1F5; border: 1px solid #CFD6DF; padding: 1px 6px; color: #333333; font-size: {fs8:g}pt;'>{key_hint}</span></td>"
                    f"<td valign='top' style='border-bottom: 1px solid #E5E9EF;'>{desc}</td>"
                    f"</tr>"
                )
            guide_parts.append("</table>")
        if guide_hits == 0:
            guide_parts.append("<p style='color: #777777; padding: 16px;'>該当するツール・機能が見つかりませんでした。</p>")
        guide_parts.append("</div>")
        self.guide_browser.setHtml("".join(guide_parts))

        # 2. ショートカット一覧
        sc_parts = [f"<div style=\"font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: {fs9:g}pt; color: #222222;\">"]
        sc_hits = 0
        for cat_title, rows in self.SHORTCUT_DATA:
            matched = [
                r for r in rows
                if not q or q in cat_title.lower() or q in r[0].lower() or q in r[1].lower()
            ]
            if not matched:
                continue
            sc_hits += len(matched)
            sc_parts.append(
                f"<div style='background-color: #F0F4F9; border-left: 4px solid #005FB8; "
                f"padding: 5px 10px; font-weight: bold; color: #163B65; font-size: {fs10:g}pt; margin-top: 8px;'>"
                f"{cat_title}</div>"
                "<table width='100%' cellpadding='5' cellspacing='0' style='border-collapse: collapse; margin-bottom: 6px;'>"
            )
            for idx, (keys, desc) in enumerate(matched):
                row_bg = "#FAFBFD" if idx % 2 == 1 else "#FFFFFF"
                sc_parts.append(
                    f"<tr style='background-color: {row_bg};'>"
                    f"<td width='205' style='border-bottom: 1px solid #E6EAEF;'>"
                    f"<span style='background-color: #EEF2F7; border: 1px solid #C4CEDB; padding: 2px 7px; font-weight: bold; color: #1A3C66;'>{keys}</span></td>"
                    f"<td style='border-bottom: 1px solid #E6EAEF;'>{desc}</td>"
                    f"</tr>"
                )
            sc_parts.append("</table>")
        if sc_hits == 0:
            sc_parts.append("<p style='color: #777777; padding: 16px;'>該当するショートカットが見つかりませんでした。</p>")
        sc_parts.append("</div>")
        self.shortcut_browser.setHtml("".join(sc_parts))

        # 3. 活用コツ・Q&A
        tips_parts = [f"<div style=\"font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: {fs9:g}pt; color: #222222;\">"]
        tips_hits = 0
        for title, body in self.TIPS_AND_FAQ_DATA:
            if q and q not in title.lower() and q not in body.lower():
                continue
            tips_hits += 1
            is_faq = title.startswith("❓")
            bg = "#F8F9FB" if is_faq else "#F2F7FD"
            accent = "#5C6BC0" if is_faq else "#005FB8"
            body_html = body.replace("\n", "<br>")
            tips_parts.append(
                f"<table width='100%' cellpadding='8' cellspacing='0' style='margin-bottom: 8px; background-color: {bg}; border-left: 4px solid {accent}; border-top: 1px solid #E2E7EE; border-right: 1px solid #E2E7EE; border-bottom: 1px solid #E2E7EE;'>"
                f"<tr><td>"
                f"<div style='font-weight: bold; color: #163B65; font-size: {fs10:g}pt; margin-bottom: 4px;'>{title}</div>"
                f"<div style='color: #333333; line-height: 1.5;'>{body_html}</div>"
                f"</td></tr></table>"
            )
        if tips_hits == 0:
            tips_parts.append("<p style='color: #777777; padding: 16px;'>該当する活用コツ・Q&amp;Aが見つかりませんでした。</p>")
        tips_parts.append("</div>")
        self.tips_browser.setHtml("".join(tips_parts))

        return guide_hits, sc_hits, tips_hits

class PageThumbnailPanel(QFrame):
    """複数ページPDF / プロジェクトのページ一覧サムネイルパネル（遅延描画・キャッシュ・右クリック編集付き）"""
    pageSelected = pyqtSignal(int)
    pageActionRequested = pyqtSignal(str, int)
    closeRequested = pyqtSignal()

    THUMB_W = 92
    THUMB_H = 118

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(138)
        self.setStyleSheet(
            "PageThumbnailPanel { background-color: #F7F9FC; border-right: 1px solid #D0D4DA; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame(self)
        header.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border-bottom: 1px solid #E0E4EA; }"
        )
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(8, 4, 4, 4)
        self.title_label = QLabel("ページ", header)
        self.title_label.setStyleSheet("border: none; font-size: 9pt; font-weight: bold; color: #163B65;")
        close_btn = QToolButton(header)
        close_btn.setText("×")
        close_btn.setToolTip("サムネイル一覧を隠す")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            "QToolButton { border: none; color: #666666; font-size: 10pt; font-weight: bold; padding: 0px 4px; min-height: 16px; }"
            "QToolButton:hover { background-color: #E2E6EC; color: #222222; border-radius: 3px; }"
        )
        close_btn.clicked.connect(self.closeRequested.emit)
        h_layout.addWidget(self.title_label, 1)
        h_layout.addWidget(close_btn)
        self.header_frame = header
        self.close_btn = close_btn
        layout.addWidget(header)

        self.list_widget = QListWidget(self)
        self.list_widget.setViewMode(QListView.ViewMode.IconMode)
        self.list_widget.setFlow(QListView.Flow.TopToBottom)
        self.list_widget.setWrapping(False)
        self.list_widget.setMovement(QListView.Movement.Static)
        self.list_widget.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_widget.setIconSize(QSize(self.THUMB_W, self.THUMB_H))
        self.list_widget.setSpacing(6)
        self.list_widget.setUniformItemSizes(False)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setStyleSheet(
            "QListWidget { background-color: #F7F9FC; border: none; outline: none; padding: 4px; }"
            "QListWidget::item { background-color: #FFFFFF; border: 1px solid #D5DBE2; border-radius: 4px; "
            "  padding: 4px; color: #222222; font-size: 8pt; }"
            "QListWidget::item:hover { background-color: #EEF4FB; border-color: #7AAEE0; }"
            "QListWidget::item:selected { background-color: #DCEBFA; border: 2px solid #005FB8; color: #00458A; font-weight: bold; }"
        )
        self.list_widget.currentRowChanged.connect(self._on_row_changed)
        self.list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_widget.customContextMenuRequested.connect(self._show_context_menu)
        layout.addWidget(self.list_widget, 1)

        placeholder_pix = QPixmap(self.THUMB_W, int(self.THUMB_H * 0.72))
        placeholder_pix.fill(QColor("#F1F4F8"))
        self._placeholder_icon = QIcon(placeholder_pix)

        self._tab = None
        self._syncing = False
        self._pending_pages = []
        self._render_timer = QTimer(self)
        self._render_timer.setInterval(25)
        self._render_timer.timeout.connect(self._render_next_batch)

    def _on_row_changed(self, row):
        if self._syncing or row < 0:
            return
        self.pageSelected.emit(row)

    def _show_context_menu(self, pos):
        item = self.list_widget.itemAt(pos)
        if item is None:
            return
        row = self.list_widget.row(item)
        if row < 0:
            return
        total = self.list_widget.count()
        menu = QMenu(self)
        act_rot_r = menu.addAction("↻ 右に90°回転")
        act_rot_l = menu.addAction("↺ 左に90°回転")
        act_rot_180 = menu.addAction("🔄 180°回転")
        menu.addSeparator()
        act_dup = menu.addAction("📄 このページを複製")
        act_blank = menu.addAction("📃 後ろに白紙ページを挿入")
        act_ins = menu.addAction("📎 後ろにファイルからページ挿入...")
        menu.addSeparator()
        act_del = menu.addAction("🗑️ このページを削除")
        act_del.setEnabled(total > 1)
        chosen = menu.exec(self.list_widget.viewport().mapToGlobal(pos))
        mapping = {
            act_rot_r: "rot90",
            act_rot_l: "rot_90",
            act_rot_180: "rot180",
            act_dup: "duplicate",
            act_blank: "insert_blank",
            act_ins: "insert_file",
            act_del: "delete",
        }
        if chosen in mapping:
            self.pageActionRequested.emit(mapping[chosen], row)

    def clear_panel(self):
        self._render_timer.stop()
        self._tab = None
        self._pending_pages.clear()
        self._syncing = True
        self.list_widget.clear()
        self._syncing = False

    def _page_label(self, idx, modified_pages):
        return f"{idx + 1} ●" if idx in modified_pages else str(idx + 1)

    def _make_thumb_icon(self, pixmap):
        if pixmap is None or pixmap.isNull():
            return self._placeholder_icon
        scaled = pixmap.scaled(
            self.THUMB_W,
            self.THUMB_H,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        return QIcon(scaled)

    def _render_single_page_icon(self, tab, idx):
        cache = tab.pdf_thumbnail_cache
        if idx in cache:
            return cache[idx]
        icon = None
        if idx in tab.pdf_page_states:
            bg = tab.pdf_page_states[idx].get("bg_pixmap")
            if isinstance(bg, QPixmap) and not bg.isNull():
                icon = self._make_thumb_icon(bg)
        if (
            icon is None
            and tab.is_continuous_active
            and _is_qt_alive(tab.scene)
            and 0 <= idx < len(tab.scene.continuous_page_bg_items)
        ):
            bg_pix = tab.scene.continuous_page_bg_items[idx].pixmap()
            if not bg_pix.isNull():
                icon = self._make_thumb_icon(bg_pix)
        if icon is None and tab.current_pdf_doc is not None and 0 <= idx < len(tab.current_pdf_doc):
            try:
                page = tab.current_pdf_doc.load_page(idx)
                pix = render_pdf_page_to_pixmap(page, target_dpi=36.0, max_dim=260)
                icon = self._make_thumb_icon(pix)
            except Exception:
                icon = self._placeholder_icon
        if icon is None:
            icon = self._placeholder_icon
        else:
            cache[idx] = icon
        return icon

    def _render_next_batch(self):
        tab = self._tab
        if tab is None or not _is_qt_alive(tab.scene) or not self._pending_pages:
            self._render_timer.stop()
            return
        for _ in range(2):
            if not self._pending_pages:
                break
            idx = self._pending_pages.pop(0)
            if idx < 0 or idx >= self.list_widget.count():
                continue
            item = self.list_widget.item(idx)
            if item is not None:
                icon = self._render_single_page_icon(tab, idx)
                item.setIcon(icon)
        if not self._pending_pages:
            self._render_timer.stop()

    def sync_tab(self, tab):
        """現在のアクティブタブとサムネイル一覧を高速同期する"""
        if tab is None or not _is_qt_alive(tab.scene):
            self.clear_panel()
            return
        total = tab.total_page_count()
        if total <= 1:
            self.clear_panel()
            return

        need_rebuild = (self._tab is not tab) or (self.list_widget.count() != total)
        self._tab = tab
        self.title_label.setText(f"ページ ({total})")

        self._syncing = True
        try:
            if need_rebuild:
                self._render_timer.stop()
                self.list_widget.clear()
                self._pending_pages.clear()
                cache = tab.pdf_thumbnail_cache
                for i in range(total):
                    icon = cache.get(i, self._placeholder_icon)
                    it = QListWidgetItem(icon, self._page_label(i, tab.pdf_modified_pages))
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.list_widget.addItem(it)
                    if i not in cache:
                        self._pending_pages.append(i)
                # 現在表示中のページ周辺を最優先で描画する
                cur = max(0, min(total - 1, tab.current_pdf_page))
                self._pending_pages.sort(key=lambda idx: abs(idx - cur))
                if self._pending_pages:
                    self._render_timer.start()
            else:
                for i in range(total):
                    it = self.list_widget.item(i)
                    if it is not None:
                        lbl = self._page_label(i, tab.pdf_modified_pages)
                        if it.text() != lbl:
                            it.setText(lbl)

            cur = max(0, min(total - 1, tab.current_pdf_page))
            if self.list_widget.currentRow() != cur:
                self.list_widget.setCurrentRow(cur)
                cur_item = self.list_widget.item(cur)
                if cur_item is not None:
                    self.list_widget.scrollToItem(cur_item)
        finally:
            self._syncing = False

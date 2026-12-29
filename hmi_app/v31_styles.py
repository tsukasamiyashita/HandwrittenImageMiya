"""マイスタイル登録（プリセット管理）＆書式コピー／貼り付け機能"""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)
from hmi_app.constants import ALLOWED_PEN_STYLES, DEFAULT_FONT_FAMILY
from hmi_app.helpers import _is_finite_number, _is_strict_int
from hmi_app.items import (
    ArrowItem,
    CalloutItem,
    CurvedArrowItem,
    CustomEllipseItem,
    CustomLineItem,
    CustomPathItem,
    CustomPolygonItem,
    CustomRectItem,
    CustomTextItem,
    DimensionItem,
    LabelStampItem,
    MagnifierItem,
    NumberStampItem,
    SpotlightItem,
)
from hmi_app.serializer import color_to_hex, hex_to_color

MAX_MY_STYLES = 24

DEFAULT_MY_STYLES = [
    {
        "name": "赤枠（透過）",
        "pen_color": "#ffe53935",
        "text_color": "#ffe53935",
        "brush_color": "#ffffffff",
        "fill_mode": 0,
        "pen_width": 4.0,
        "pen_style": int(Qt.PenStyle.SolidLine.value),
        "font_family": DEFAULT_FONT_FAMILY,
        "font_size": 20.0,
        "font_bold": True,
        "font_italic": False,
    },
    {
        "name": "黄色付箋メモ",
        "pen_color": "#fff59e0b",
        "text_color": "#ff1b2430",
        "brush_color": "#fffff9c4",
        "fill_mode": 1,
        "pen_width": 2.0,
        "pen_style": int(Qt.PenStyle.SolidLine.value),
        "font_family": DEFAULT_FONT_FAMILY,
        "font_size": 18.0,
        "font_bold": False,
        "font_italic": False,
    },
    {
        "name": "青破線（案内）",
        "pen_color": "#ff1e88e5",
        "text_color": "#ff0d47a1",
        "brush_color": "#ffe3f2fd",
        "fill_mode": 2,
        "pen_width": 3.0,
        "pen_style": int(Qt.PenStyle.DashLine.value),
        "font_family": DEFAULT_FONT_FAMILY,
        "font_size": 16.0,
        "font_bold": True,
        "font_italic": False,
    },
    {
        "name": "強調白文字（濃赤背景）",
        "pen_color": "#ffb71c1c",
        "text_color": "#ffffffff",
        "brush_color": "#ffd32f2f",
        "fill_mode": 1,
        "pen_width": 2.0,
        "pen_style": int(Qt.PenStyle.SolidLine.value),
        "font_family": DEFAULT_FONT_FAMILY,
        "font_size": 20.0,
        "font_bold": True,
        "font_italic": False,
    },
]


def _style_value(pen_style):
    return int(pen_style.value if hasattr(pen_style, "value") else int(pen_style))


def _sanitize_single_style(raw):
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name", "")).strip()[:40]
    if not name:
        return None
    pen_c = hex_to_color(str(raw.get("pen_color", "#ffe53935")))
    txt_c = hex_to_color(str(raw.get("text_color", "#ffe53935")))
    br_c = hex_to_color(str(raw.get("brush_color", "#ffffffff")))
    if not pen_c.isValid():
        pen_c = QColor("#E53935")
    if not txt_c.isValid():
        txt_c = QColor("#E53935")
    if not br_c.isValid():
        br_c = QColor("#FFFFFF")

    fill_mode = raw.get("fill_mode", 0)
    if not (_is_strict_int(fill_mode) and fill_mode in (0, 1, 2)):
        fill_mode = 0

    pen_w = raw.get("pen_width", 4.0)
    pen_w = max(0.1, min(200.0, float(pen_w))) if _is_finite_number(pen_w) else 4.0

    pen_style_raw = raw.get("pen_style", int(Qt.PenStyle.SolidLine.value))
    pen_style_val = int(Qt.PenStyle.SolidLine.value)
    if _is_strict_int(pen_style_raw):
        try:
            ps = Qt.PenStyle(pen_style_raw)
            if ps in ALLOWED_PEN_STYLES:
                pen_style_val = _style_value(ps)
        except Exception:
            pass

    font_family = raw.get("font_family", DEFAULT_FONT_FAMILY)
    if not isinstance(font_family, str) or not font_family.strip():
        font_family = DEFAULT_FONT_FAMILY

    font_sz = raw.get("font_size", 20.0)
    font_sz = max(1.0, min(500.0, float(font_sz))) if _is_finite_number(font_sz) else 20.0

    return {
        "name": name,
        "pen_color": color_to_hex(pen_c),
        "text_color": color_to_hex(txt_c),
        "brush_color": color_to_hex(br_c),
        "fill_mode": int(fill_mode),
        "pen_width": float(pen_w),
        "pen_style": int(pen_style_val),
        "font_family": font_family,
        "font_size": float(font_sz),
        "font_bold": bool(raw.get("font_bold", False)),
        "font_italic": bool(raw.get("font_italic", False)),
    }


def sanitize_my_styles(raw_list):
    if not isinstance(raw_list, list):
        return [dict(s) for s in DEFAULT_MY_STYLES]
    out = []
    for raw in raw_list:
        cleaned = _sanitize_single_style(raw)
        if cleaned is not None:
            out.append(cleaned)
        if len(out) >= MAX_MY_STYLES:
            break
    return out


def extract_style_from_scene(scene, name="新しいスタイル"):
    return _sanitize_single_style({
        "name": name,
        "pen_color": color_to_hex(scene.current_pen_color),
        "text_color": color_to_hex(scene.current_text_color),
        "brush_color": color_to_hex(scene.current_brush_color),
        "fill_mode": scene.current_fill_mode,
        "pen_width": scene.pen_width,
        "pen_style": _style_value(scene.current_pen_style),
        "font_family": scene.current_font_family,
        "font_size": scene.current_font_size,
        "font_bold": scene.current_font_bold,
        "font_italic": scene.current_font_italic,
    })


def extract_style_from_item(item, scene):
    """選択アイテム（または現在シーン既定値）から再利用可能なスタイル辞書を抽出する"""
    style = extract_style_from_scene(scene, name="コピーした書式")
    if item is None:
        return style
    if isinstance(
        item,
        (
            CustomLineItem,
            ArrowItem,
            CurvedArrowItem,
            DimensionItem,
            CustomRectItem,
            CustomEllipseItem,
            CustomPolygonItem,
            CustomPathItem,
            SpotlightItem,
            MagnifierItem,
        ),
    ):
        pen = item.pen()
        style["pen_color"] = color_to_hex(pen.color())
        style["pen_width"] = max(0.1, float(pen.widthF()))
        if pen.style() in ALLOWED_PEN_STYLES:
            style["pen_style"] = _style_value(pen.style())
        if hasattr(item, "brush"):
            br = item.brush()
            if br.style() == Qt.BrushStyle.NoBrush:
                style["fill_mode"] = 0
            else:
                bc = QColor(br.color())
                style["fill_mode"] = 2 if bc.alpha() < 255 else 1
                bc.setAlpha(255)
                style["brush_color"] = color_to_hex(bc)
    elif isinstance(item, (CustomTextItem, CalloutItem)):
        style["text_color"] = color_to_hex(item.defaultTextColor())
        f = item.font()
        style["font_family"] = f.family()
        if f.pointSizeF() > 0:
            style["font_size"] = float(f.pointSizeF())
        style["font_bold"] = bool(f.bold())
        style["font_italic"] = bool(f.italic())
        pen = item.pen()
        if pen.style() != Qt.PenStyle.NoPen:
            style["pen_color"] = color_to_hex(pen.color())
            style["pen_width"] = max(0.1, float(pen.widthF()))
            if pen.style() in ALLOWED_PEN_STYLES:
                style["pen_style"] = _style_value(pen.style())
        br = item.brush()
        if br.style() == Qt.BrushStyle.NoBrush:
            style["fill_mode"] = 0
        else:
            bc = QColor(br.color())
            style["fill_mode"] = 2 if bc.alpha() < 255 else 1
            bc.setAlpha(255)
            style["brush_color"] = color_to_hex(bc)
    elif isinstance(item, (NumberStampItem, LabelStampItem)):
        style["pen_color"] = color_to_hex(item.bg_color())
        style["text_color"] = color_to_hex(item.text_color())
    return _sanitize_single_style(style)


def apply_style_dict_to_items(style, items_with_pending, scene):
    """スタイル辞書をシーン既定値と選択注釈（配置待ちテキスト含む）へ適用する"""
    s = _sanitize_single_style(style)
    if s is None or scene is None:
        return False

    pen_c = hex_to_color(s["pen_color"])
    txt_c = hex_to_color(s["text_color"])
    br_c = hex_to_color(s["brush_color"])
    fill_mode = s["fill_mode"]
    pen_w = s["pen_width"]
    pen_style = Qt.PenStyle(s["pen_style"])

    scene.current_pen_color = QColor(pen_c)
    scene.current_text_color = QColor(txt_c)
    scene.current_brush_color = QColor(br_c)
    scene.current_fill_mode = fill_mode
    scene.pen_width = pen_w
    scene.current_pen_style = pen_style
    scene.current_font_family = s["font_family"]
    scene.current_font_size = s["font_size"]
    scene.current_font_bold = s["font_bold"]
    scene.current_font_italic = s["font_italic"]

    brush = scene.get_current_brush()
    new_font = QFont(s["font_family"])
    new_font.setPointSizeF(max(1.0, s["font_size"]))
    new_font.setBold(s["font_bold"])
    new_font.setItalic(s["font_italic"])

    changed = False
    for item, is_pending in items_with_pending:
        item_changed = False
        if isinstance(
            item,
            (
                CustomLineItem,
                ArrowItem,
                CurvedArrowItem,
                DimensionItem,
                CustomRectItem,
                CustomEllipseItem,
                CustomPolygonItem,
                CustomPathItem,
                SpotlightItem,
                MagnifierItem,
            ),
        ):
            pen = QPen(item.pen())
            pen.setColor(pen_c)
            pen.setWidthF(pen_w)
            pen.setStyle(pen_style)
            item.setPen(pen)
            item_changed = True
            if hasattr(item, "brush") and isinstance(
                item, (CustomRectItem, CustomEllipseItem, CustomPolygonItem, CustomPathItem)
            ):
                item.setBrush(QBrush(brush))
        elif isinstance(item, CalloutItem):
            pen = QPen(item.pen())
            pen.setColor(pen_c)
            pen.setWidthF(pen_w)
            pen.setStyle(pen_style)
            item.setPen(pen)
            item.setBrush(QBrush(brush))
            item.setDefaultTextColor(txt_c)
            item.setFont(new_font)
            if not item.is_manual_box_size():
                item.fit_box_to_text()
            item_changed = True
        elif isinstance(item, CustomTextItem):
            item.setDefaultTextColor(txt_c)
            item.setFont(new_font)
            item.setBrush(QBrush(brush))
            if scene.use_fill:
                pen = QPen(pen_c)
                pen.setWidthF(pen_w)
                pen.setStyle(pen_style)
                item.setPen(pen)
            else:
                item.setPen(QPen(Qt.PenStyle.NoPen))
            item_changed = True
        elif isinstance(item, (NumberStampItem, LabelStampItem)):
            item.setBgColor(pen_c)
            item.setTextColor(txt_c)
            item_changed = True

        if item_changed and not is_pending:
            changed = True

    if changed:
        scene.has_unsaved_changes = True
        scene.save_state()
        scene.invalidate_handles()
    return changed


class MyStylesDialog(QDialog):
    """マイスタイル（色・太さ・塗り・フォントの組み合わせ）の登録・適用・削除ダイアログ"""

    def __init__(self, parent, styles, current_style_factory, on_apply, on_changed):
        super().__init__(parent)
        self.setWindowTitle("マイスタイル管理（お気に入り書式）")
        self.setModal(True)
        self.resize(440, 360)
        self._styles = [dict(s) for s in styles]
        self._current_style_factory = current_style_factory
        self._on_apply = on_apply
        self._on_changed = on_changed

        layout = QVBoxLayout(self)
        tip = QLabel("よく使う色・太さ・塗り・文字サイズの組み合わせを登録して1クリックで適用できます。（「⚙️ 設定保存」で次回起動時も維持）", self)
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #4B5B6E; font-size: 8.5pt;")
        layout.addWidget(tip)

        self.list_widget = QListWidget(self)
        self.list_widget.itemDoubleClicked.connect(lambda _it: self._apply_selected())
        layout.addWidget(self.list_widget, 1)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("＋ 現在の設定を登録", self)
        add_btn.clicked.connect(self._add_current)
        del_btn = QPushButton("削除", self)
        del_btn.clicked.connect(self._delete_selected)
        apply_btn = QPushButton("選択スタイルを適用", self)
        apply_btn.clicked.connect(self._apply_selected)
        btn_row.addWidget(add_btn)
        btn_row.addWidget(del_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(apply_btn)
        layout.addLayout(btn_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        close_btn = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_btn is not None:
            close_btn.setText("閉じる")
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

        self._refresh_list()

    def _style_summary(self, s):
        fill_names = ("透過", "塗りつぶし", "半透明")
        fn = fill_names[s["fill_mode"]] if s["fill_mode"] in (0, 1, 2) else "透過"
        return f"{s['name']}   [{fn} / 太さ {s['pen_width']:g}px / 文字 {s['font_size']:g}pt]"

    def _refresh_list(self):
        self.list_widget.clear()
        from hmi_app.color_picker import create_role_color_icon
        for s in self._styles:
            it = QListWidgetItem(create_role_color_icon(hex_to_color(s["pen_color"]), "brush", 14), self._style_summary(s))
            self.list_widget.addItem(it)
        if self._styles:
            self.list_widget.setCurrentRow(0)

    def _add_current(self):
        if len(self._styles) >= MAX_MY_STYLES:
            QMessageBox.information(self, "上限", f"マイスタイルは最大 {MAX_MY_STYLES} 件まで登録できます。")
            return
        name, ok = QInputDialog.getText(
            self, "マイスタイル登録", "スタイル名を入力してください:", QLineEdit.EchoMode.Normal, ""
        )
        cleaned_name = (name or "").strip()
        if not ok or not cleaned_name:
            return
        new_style = self._current_style_factory(cleaned_name)
        if new_style is None:
            return
        self._styles.append(new_style)
        self._on_changed(list(self._styles))
        self._refresh_list()
        self.list_widget.setCurrentRow(len(self._styles) - 1)

    def _delete_selected(self):
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._styles):
            self._styles.pop(row)
            self._on_changed(list(self._styles))
            self._refresh_list()

    def _apply_selected(self):
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._styles):
            self._on_apply(dict(self._styles[row]))

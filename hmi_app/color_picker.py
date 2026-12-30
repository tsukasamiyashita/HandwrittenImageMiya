"""日本語・ライトモード固定・変更対象が一目で分かるシンプル色選択ダイアログ"""

import contextlib
from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)
from hmi_app.serializer import color_to_hex, hex_to_color

MAX_RECENT_COLORS = 12
MAX_FAVORITE_COLORS = 12
MAX_EYEDROPPER_COLORS = 12

# 整理された48色の標準パレット（8列×6行：同じ色を探しやすく、注釈・文字・背景すべてを網羅）
CURATED_PALETTE_ROWS = [
    ("モノトーン", [
        ("黒", "#000000"), ("濃灰", "#333333"), ("灰", "#666666"), ("中灰", "#888888"),
        ("薄灰", "#AAAAAA"), ("淡灰", "#CCCCCC"), ("極淡灰", "#E8EBF0"), ("白", "#FFFFFF"),
    ]),
    ("基本の鮮やかな色", [
        ("赤", "#E53935"), ("オレンジ", "#FB8C00"), ("黄", "#FDD835"), ("黄緑", "#7CB342"),
        ("緑", "#2E7D32"), ("水色", "#039BE5"), ("青", "#1E88E5"), ("紫", "#8E24AA"),
    ]),
    ("濃い色（文字・枠）", [
        ("濃赤", "#B71C1C"), ("茶", "#6D4C41"), ("濃黄土", "#F57F17"), ("濃黄緑", "#33691E"),
        ("深緑", "#1B5E20"), ("濃水色", "#01579B"), ("紺", "#0D47A1"), ("濃紫", "#4A148C"),
    ]),
    ("明るい強調色", [
        ("朱赤", "#FF5252"), ("珊瑚", "#FF7043"), ("琥珀", "#FFC107"), ("ライム", "#8BC34A"),
        ("ミント", "#26A69A"), ("スカイ", "#29B6F6"), ("ロイヤル", "#3F51B5"), ("マゼンタ", "#D81B60"),
    ]),
    ("パステル（吹き出し）", [
        ("薄赤", "#FFCDD2"), ("薄橙", "#FFE0B2"), ("薄黄", "#FFF9C4"), ("薄黄緑", "#DCEDC8"),
        ("薄緑", "#C8E6C9"), ("薄水", "#B3E5FC"), ("薄青", "#BBDEFB"), ("薄紫", "#E1BEE7"),
    ]),
    ("淡色（背景・塗色）", [
        ("淡ピンク", "#FCE4EC"), ("淡クリーム", "#FFF3E0"), ("淡レモン", "#FFFDE7"), ("淡グリーン", "#F1F8E9"),
        ("淡シアン", "#E0F7FA"), ("淡ブルー", "#E3F2FD"), ("淡ラベンダー", "#F3E5F5"), ("淡グレー青", "#ECEFF1"),
    ]),
]


def _draw_checkerboard(painter, rect, cell=6):
    c1 = QColor("#FFFFFF")
    c2 = QColor("#DCE1E8")
    x0 = int(rect.left())
    y0 = int(rect.top())
    w = int(rect.width())
    h = int(rect.height())
    painter.save()
    painter.setClipRect(rect)
    painter.fillRect(rect, c1)
    for y in range(0, h + cell, cell):
        row_odd = (y // cell) % 2
        for x in range(0, w + cell, cell):
            if ((x // cell) + row_odd) % 2 == 1:
                painter.fillRect(x0 + x, y0 + y, cell, cell, c2)
    painter.restore()


def _normalize_hex_key(color):
    c = QColor(color)
    if not c.isValid():
        return ""
    return color_to_hex(c).upper()


def create_role_color_icon(color, role_key="brush", size=14):
    """現在の色を単純で分かりやすい単色スウォッチアイコンとして生成する（半透明時は格子模様付き）"""
    qc = QColor(color)
    if not qc.isValid():
        qc = QColor("#000000")
    size = max(4, int(size))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1.0, 1.0, size - 2.0, size - 2.0)
        path = QPainterPath()
        path.addRoundedRect(r, 2.5, 2.5)
        p.save()
        p.setClipPath(path)
        if qc.alpha() < 255:
            _draw_checkerboard(p, r, cell=4)
        p.fillRect(r, qc)
        p.restore()
        border_col = QColor("#8D99A6") if qc.lightness() > 215 else QColor("#6C7886")
        p.setPen(QPen(border_col, 1.0))
        p.drawRoundedRect(r, 2.5, 2.5)
    finally:
        p.end()
    return QIcon(pm)


class _ColorSwatchTile(QWidget):
    """角丸・透過チェッカーボード対応・選択枠付きの見やすいカラースウォッチ"""

    clicked = pyqtSignal(QColor)
    doubleClicked = pyqtSignal(QColor)
    rightClicked = pyqtSignal(QColor)

    def __init__(self, color, tooltip="", *, size=(34, 24), parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self._selected = False
        self._hovered = False
        self.setFixedSize(size[0], size[1])
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        hex_lbl = _normalize_hex_key(self._color)
        self.setToolTip(f"{tooltip} ({hex_lbl})" if tooltip else hex_lbl)

    def color(self):
        return QColor(self._color)

    def set_selected(self, selected):
        val = bool(selected)
        if self._selected != val:
            self._selected = val
            self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(QColor(self._color))
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.rightClicked.emit(QColor(self._color))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.doubleClicked.emit(QColor(self._color))
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
            path = QPainterPath()
            path.addRoundedRect(r, 4.0, 4.0)
            p.save()
            p.setClipPath(path)
            if self._color.alpha() < 255:
                _draw_checkerboard(p, r, cell=5)
            p.fillRect(r, self._color)
            p.restore()

            if self._selected:
                p.setPen(QPen(QColor("#005FB8"), 2.4))
                p.drawRoundedRect(QRectF(self.rect()).adjusted(1.2, 1.2, -1.2, -1.2), 5.0, 5.0)
            elif self._hovered:
                p.setPen(QPen(QColor("#3A85CC"), 1.6))
                p.drawRoundedRect(r, 4.0, 4.0)
            else:
                border_col = QColor("#B4BEC9") if self._color.lightness() > 210 else QColor("#9AA5B1")
                p.setPen(QPen(border_col, 1.0))
                p.drawRoundedRect(r, 4.0, 4.0)
        finally:
            p.end()


class _ColorPreviewBar(QWidget):
    """変更前と新しい色を透過チェッカーボード付きで並べて比較するプレビュー"""

    def __init__(self, initial_color, new_color, parent=None):
        super().__init__(parent)
        self._old_color = QColor(initial_color)
        self._new_color = QColor(new_color)
        self.setFixedHeight(34)
        self.setMinimumWidth(140)

    def set_colors(self, old_color, new_color):
        self._old_color = QColor(old_color)
        self._new_color = QColor(new_color)
        self.update()

    def set_new_color(self, color):
        self._new_color = QColor(color)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            full = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            mid_x = full.center().x()
            clip = QPainterPath()
            clip.addRoundedRect(full, 6.0, 6.0)
            p.save()
            p.setClipPath(clip)
            _draw_checkerboard(p, full, cell=6)
            left_r = QRectF(full.left(), full.top(), mid_x - full.left(), full.height())
            right_r = QRectF(mid_x, full.top(), full.right() - mid_x, full.height())
            p.fillRect(left_r, self._old_color)
            p.fillRect(right_r, self._new_color)
            p.setPen(QPen(QColor(0, 0, 0, 35), 1.0))
            p.drawLine(QPointF(mid_x, full.top()), QPointF(mid_x, full.bottom()))
            p.restore()
            p.setPen(QPen(QColor("#B4BEC9"), 1.0))
            p.drawRoundedRect(full, 6.0, 6.0)
        finally:
            p.end()


class _SatValSquare(QWidget):
    """鮮やかさ（横）と明るさ（縦）をドラッグで直感的に選べる2Dカラーエリア"""

    svChanged = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hue = 0
        self._sat = 255
        self._val = 255
        self._dragging = False
        self._cache_hue = -1
        self._cache_size = QSize()
        self._cache_pm = None
        self.setFixedSize(366, 190)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_hsv(self, hue, sat, val):
        h = max(0, min(359, int(hue)))
        s = max(0, min(255, int(sat)))
        v = max(0, min(255, int(val)))
        if (h, s, v) != (self._hue, self._sat, self._val):
            self._hue, self._sat, self._val = h, s, v
            self.update()

    def _ensure_cache(self):
        if self._cache_pm is not None and self._cache_hue == self._hue and self._cache_size == self.size():
            return
        pm = QPixmap(self.size())
        p = QPainter(pm)
        try:
            g_h = QLinearGradient(0, 0, self.width(), 0)
            g_h.setColorAt(0.0, QColor("#FFFFFF"))
            pure = QColor()
            pure.setHsv(self._hue, 255, 255)
            g_h.setColorAt(1.0, pure)
            p.fillRect(pm.rect(), g_h)

            g_v = QLinearGradient(0, 0, 0, self.height())
            g_v.setColorAt(0.0, QColor(0, 0, 0, 0))
            g_v.setColorAt(1.0, QColor(0, 0, 0, 255))
            p.fillRect(pm.rect(), g_v)
        finally:
            p.end()
        self._cache_pm = pm
        self._cache_hue = self._hue
        self._cache_size = self.size()

    def _pick(self, pos):
        w = max(1, self.width() - 1)
        h = max(1, self.height() - 1)
        x = max(0.0, min(float(w), pos.x()))
        y = max(0.0, min(float(h), pos.y()))
        sat = round(x / w * 255.0)
        val = round((1.0 - y / h) * 255.0)
        self._sat, self._val = sat, val
        self.update()
        self.svChanged.emit(sat, val)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._pick(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._pick(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        self._ensure_cache()
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self._cache_pm is not None:
                p.drawPixmap(0, 0, self._cache_pm)
            p.setPen(QPen(QColor("#B4BEC9"), 1.0))
            p.drawRect(self.rect().adjusted(0, 0, -1, -1))
            cx = self._sat / 255.0 * max(1, self.width() - 1)
            cy = (1.0 - self._val / 255.0) * max(1, self.height() - 1)
            p.setPen(QPen(QColor("#000000"), 2.5))
            p.drawEllipse(QPointF(cx, cy), 6.0, 6.0)
            p.setPen(QPen(QColor("#FFFFFF"), 1.5))
            p.drawEllipse(QPointF(cx, cy), 6.0, 6.0)
        finally:
            p.end()


class _HueBar(QWidget):
    """色相（0〜359°）を縦ドラッグで選ぶレインボーバー"""

    hueChanged = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hue = 0
        self._dragging = False
        self.setFixedSize(28, 190)
        self.setCursor(Qt.CursorShape.SizeVerCursor)

    def set_hue(self, hue):
        h = max(0, min(359, int(hue)))
        if h != self._hue:
            self._hue = h
            self.update()

    def _pick(self, pos):
        h = max(1, self.height() - 1)
        y = max(0.0, min(float(h), pos.y()))
        hue = min(359, round(y / h * 359.0))
        self._hue = hue
        self.update()
        self.hueChanged.emit(hue)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._pick(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._pick(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            grad = QLinearGradient(0, 0, 0, self.height())
            for step in range(7):
                hue = min(359, step * 60)
                col = QColor()
                col.setHsv(hue, 255, 255)
                grad.setColorAt(step / 6.0, col)
            r = self.rect().adjusted(2, 0, -2, -1)
            p.fillRect(r, grad)
            p.setPen(QPen(QColor("#B4BEC9"), 1.0))
            p.drawRect(r)
            cy = int(round(self._hue / 359.0 * max(1, self.height() - 1)))
            p.setPen(QPen(QColor("#000000"), 2.0))
            p.drawRect(0, max(0, cy - 2), self.width() - 1, 4)
            p.setPen(QPen(QColor("#FFFFFF"), 1.0))
            p.drawRect(1, max(1, cy - 1), self.width() - 3, 2)
        finally:
            p.end()


class SimpleColorDialog(QDialog):
    """変更対象（線・枠色 / 文字色 / 背景・塗色）が一目で分かる日本語シンプル色選択ダイアログ"""

    def __init__(
        self,
        initial_color=None,
        parent=None,
        title="色を選択",
        *,
        target_label="",
        target_desc="",
        roles=None,
        initial_role="",
        used_colors=None,
        recent_colors=None,
        favorite_colors=None,
        on_favorites_changed=None,
        eyedropper_colors=None,
        on_eyedropper_changed=None,
    ):
        super().__init__(parent)
        self._syncing = False
        self._on_favorites_changed = on_favorites_changed
        self._on_eyedropper_changed = on_eyedropper_changed

        # 複数ロール（線・枠色 / 文字色 / 背景・塗色）切替モード
        # roles: [{"key": "pen", "label": "線・枠の色", "desc": "...", "color": QColor}, ...]
        self._roles = []
        self._role_initial = {}
        self._role_current = {}
        self._role_buttons = {}
        self._active_role_key = ""

        if roles:
            for item in roles:
                key = str(item["key"])
                col = QColor(item["color"]) if QColor(item["color"]).isValid() else QColor("#E53935")
                self._roles.append({
                    "key": key,
                    "label": str(item["label"]),
                    "desc": str(item.get("desc", "")),
                })
                self._role_initial[key] = QColor(col)
                self._role_current[key] = QColor(col)
            valid_keys = [r["key"] for r in self._roles]
            self._active_role_key = initial_role if initial_role in valid_keys else valid_keys[0]
            self._initial_color = QColor(self._role_initial[self._active_role_key])
            self._color = QColor(self._role_current[self._active_role_key])
        else:
            init_c = QColor(initial_color) if (initial_color is not None and QColor(initial_color).isValid()) else QColor("#E53935")
            self._initial_color = QColor(init_c)
            self._color = QColor(init_c)

        self._single_target_label = target_label or title
        self._single_target_desc = target_desc
        self._used_entries = list(used_colors or [])
        self._recent_hex = [h for h in (recent_colors or []) if isinstance(h, str) and hex_to_color(h).isValid()][:MAX_RECENT_COLORS]
        self._favorite_hex = [h for h in (favorite_colors or []) if isinstance(h, str) and hex_to_color(h).isValid()][:MAX_FAVORITE_COLORS]
        self._eyedropper_hex = [h for h in (eyedropper_colors or []) if isinstance(h, str) and hex_to_color(h).isValid()][:MAX_EYEDROPPER_COLORS]
        self._palette_tiles = []

        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(456)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        # 上部: 変更対象（どの色を変えるか）＋ 変更前/選択中 ＋ 色コード を1カードに集約
        header = QFrame(self)
        header.setObjectName("colorTargetHeader")
        header.setStyleSheet(
            "QFrame#colorTargetHeader { background-color: #EAF3FC; border: 1px solid #C5DCF5; border-radius: 7px; }"
        )
        hl = QVBoxLayout(header)
        hl.setContentsMargins(11, 9, 11, 9)
        hl.setSpacing(6)

        if self._roles:
            cap = QLabel("変更する色を選んでください（青く選択中の色が変わります）", header)
            cap.setStyleSheet("border: none; background: transparent; color: #163B65; font-size: 8.1pt; font-weight: bold;")
            hl.addWidget(cap)

            role_row = QHBoxLayout()
            role_row.setSpacing(5)
            self._role_btn_group = QButtonGroup(self)
            self._role_btn_group.setExclusive(True)
            for rinfo in self._roles:
                key = rinfo["key"]
                btn = QPushButton(rinfo["label"], header)
                btn.setCheckable(True)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setIcon(create_role_color_icon(self._role_current[key], key, 14))
                btn.setIconSize(QSize(14, 14))
                btn.setStyleSheet(
                    "QPushButton { background-color: #FFFFFF; border: 1px solid #BFCBD9; border-radius: 5px; "
                    "color: #2B394A; font-size: 8.5pt; font-weight: normal; padding: 5px 8px; min-width: 0px; }"
                    "QPushButton:hover { background-color: #F2F7FD; border-color: #6BA3DA; color: #005FB8; }"
                    "QPushButton:checked { background-color: #005FB8; border: 1px solid #004A94; "
                    "color: #FFFFFF; font-weight: bold; }"
                )
                btn.clicked.connect(lambda _c=False, k=key: self._switch_active_role(k))
                self._role_btn_group.addButton(btn)
                self._role_buttons[key] = btn
                role_row.addWidget(btn, 1)
            self._role_buttons[self._active_role_key].setChecked(True)
            hl.addLayout(role_row)
        else:
            self._role_btn_group = None
            t_lbl = QLabel(f"変更する色: {self._single_target_label}", header)
            t_lbl.setStyleSheet("border: none; background: transparent; color: #163B65; font-size: 10pt; font-weight: bold;")
            hl.addWidget(t_lbl)

        self.target_desc_lbl = QLabel("", header)
        self.target_desc_lbl.setWordWrap(True)
        self.target_desc_lbl.setStyleSheet("border: none; background: transparent; color: #2D4A6A; font-size: 8pt;")
        hl.addWidget(self.target_desc_lbl)

        # 変更前 / 選択中 + 色コード（同じカード内で一目で確認）
        pv_frame = QFrame(header)
        pv_frame.setObjectName("colorPreviewInner")
        pv_frame.setStyleSheet(
            "QFrame#colorPreviewInner { background-color: #FFFFFF; border: 1px solid #D4DCE5; border-radius: 5px; }"
        )
        pl = QHBoxLayout(pv_frame)
        pl.setContentsMargins(8, 6, 8, 6)
        pl.setSpacing(10)

        pv_col = QVBoxLayout()
        pv_col.setSpacing(1)
        pv_lbl_row = QHBoxLayout()
        l_old = QLabel("変更前", pv_frame)
        l_old.setStyleSheet("border: none; color: #5E6B7D; font-size: 7.7pt;")
        l_old.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l_new = QLabel("変更後", pv_frame)
        l_new.setStyleSheet("border: none; color: #005FB8; font-size: 7.7pt; font-weight: bold;")
        l_new.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pv_lbl_row.addWidget(l_old)
        pv_lbl_row.addWidget(l_new)
        self.preview_bar = _ColorPreviewBar(self._initial_color, self._color, pv_frame)
        pv_col.addLayout(pv_lbl_row)
        pv_col.addWidget(self.preview_bar)
        pl.addLayout(pv_col, 1)

        code_col = QVBoxLayout()
        code_col.setSpacing(3)
        code_top = QHBoxLayout()
        code_top.setSpacing(4)
        code_lbl = QLabel("色コード:", pv_frame)
        code_lbl.setStyleSheet("border: none; color: #344356; font-size: 8.2pt; font-weight: bold;")
        self.hex_edit = QLineEdit(pv_frame)
        self.hex_edit.setFixedWidth(86)
        self.hex_edit.setPlaceholderText("#E53935")
        self.hex_edit.setToolTip("6桁の色コード（例: #E53935）を入力すると同じ色を正確に指定できます")
        self.hex_edit.textEdited.connect(self._on_hex_edited)
        copy_btn = QPushButton("コピー", pv_frame)
        copy_btn.setStyleSheet("QPushButton { padding: 3px 7px; min-width: 0px; font-size: 8pt; }")
        copy_btn.setToolTip("色コードをクリップボードへコピー")
        copy_btn.clicked.connect(self._copy_hex)
        code_top.addWidget(code_lbl)
        code_top.addWidget(self.hex_edit)
        code_top.addWidget(copy_btn)
        code_col.addLayout(code_top)
        self.hex_info_lbl = QLabel("", pv_frame)
        self.hex_info_lbl.setStyleSheet("border: none; color: #5E6B7D; font-size: 7.7pt;")
        code_col.addWidget(self.hex_info_lbl)
        pl.addLayout(code_col)
        hl.addWidget(pv_frame)
        root.addWidget(header)

        # 中央タブ: かんたん選択（既定） / 自由に色を作る
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_simple_tab(), "🎨 かんたん選択")
        self.tabs.addTab(self._build_custom_tab(), "🌈 自由に色を作る")
        root.addWidget(self.tabs)

        # 共通: 不透明度スライダー
        alpha_card = QFrame(self)
        alpha_card.setObjectName("colorAlphaCard")
        alpha_card.setStyleSheet(
            "QFrame#colorAlphaCard { background-color: #FFFFFF; border: 1px solid #D4DCE5; border-radius: 6px; }"
        )
        al = QHBoxLayout(alpha_card)
        al.setContentsMargins(10, 5, 10, 5)
        al.setSpacing(6)
        a_lbl = QLabel("不透明度:", alpha_card)
        a_lbl.setStyleSheet("border: none; color: #344356; font-size: 8.3pt; font-weight: bold;")
        self.alpha_slider = QSlider(Qt.Orientation.Horizontal, alpha_card)
        self.alpha_slider.setRange(0, 100)
        self.alpha_slider.valueChanged.connect(self._on_alpha_changed)
        self.alpha_spin = QSpinBox(alpha_card)
        self.alpha_spin.setRange(0, 100)
        self.alpha_spin.setSuffix(" %")
        self.alpha_spin.setMinimumWidth(68)
        self.alpha_spin.valueChanged.connect(self.alpha_slider.setValue)
        al.addWidget(a_lbl)
        al.addWidget(self.alpha_slider, 1)
        al.addWidget(self.alpha_spin)
        for pct in (100, 70, 50, 30):
            pb = QPushButton(f"{pct}%", alpha_card)
            pb.setStyleSheet("QPushButton { padding: 2px 5px; min-width: 0px; font-size: 7.8pt; }")
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _c=False, v=pct: self.alpha_slider.setValue(v))
            al.addWidget(pb)
        root.addWidget(alpha_card)

        # 下部ボタン
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        fav_btn = QPushButton("★ お気に入りに追加", self)
        fav_btn.setStyleSheet("QPushButton { padding: 5px 10px; min-width: 0px; font-size: 8.4pt; }")
        fav_btn.setToolTip("現在選択中の色をお気に入りに登録して、次回以降も同じ色を1クリックで選べます")
        fav_btn.clicked.connect(self._add_current_to_favorites)
        btn_row.addWidget(fav_btn)
        btn_row.addStretch(1)
        cancel_btn = QPushButton("キャンセル", self)
        cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton("適用する", self)
        self.ok_btn.setDefault(True)
        self.ok_btn.setMinimumWidth(136)
        self.ok_btn.setStyleSheet("QPushButton { padding: 6px 14px; }")
        self.ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.ok_btn)
        root.addLayout(btn_row)

        self._update_target_header()
        self._rebuild_match_other_row()
        self._sync_ui_from_color(update_hex=True)

    def _active_role_info(self):
        for r in self._roles:
            if r["key"] == self._active_role_key:
                return r
        return None

    def _build_simple_tab(self):
        tab = QWidget(self.tabs)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        pal_lbl = QLabel("よく使う色（クリックで選択 / ダブルクリックですぐ決定）", tab)
        pal_lbl.setStyleSheet("color: #344356; font-size: 8.1pt; font-weight: bold;")
        layout.addWidget(pal_lbl)

        grid = QGridLayout()
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(3)
        for r_idx, (row_name, items) in enumerate(CURATED_PALETTE_ROWS):
            for c_idx, (cname, chex) in enumerate(items):
                tile = _ColorSwatchTile(chex, f"{row_name}: {cname}", size=(47, 24), parent=tab)
                tile.clicked.connect(self._pick_swatch)
                tile.doubleClicked.connect(self._pick_and_accept)
                grid.addWidget(tile, r_idx, c_idx)
                self._palette_tiles.append(tile)
        layout.addLayout(grid)

        # 別の部位と色を揃える1クリックコピー行（変更中の対象自身は除外して誤認を防止）
        self._match_section_lbl = QLabel("別の色と同じにする（1クリックコピー）", tab)
        self._match_section_lbl.setStyleSheet("color: #163B65; font-size: 8.1pt; font-weight: bold;")
        self._match_row_host = QWidget(tab)
        self._match_row_layout = QHBoxLayout(self._match_row_host)
        self._match_row_layout.setContentsMargins(0, 0, 0, 0)
        self._match_row_layout.setSpacing(5)
        layout.addWidget(self._match_section_lbl)
        layout.addWidget(self._match_row_host)

        # スポイトで取得した色
        ed_hdr = QHBoxLayout()
        ed_hdr.setContentsMargins(0, 0, 0, 0)
        ed_hdr.setSpacing(6)
        ed_lbl = QLabel("スポイトで取得した色（右クリックで削除）", tab)
        ed_lbl.setToolTip("スポイトツールで吸い取った色です（「設定保存」で次回起動時も保持されます）")
        ed_lbl.setStyleSheet("color: #163B65; font-size: 8.1pt; font-weight: bold;")
        self._ed_clear_btn = QPushButton("クリア", tab)
        self._ed_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ed_clear_btn.setToolTip("スポイトで保存した色をすべて削除します")
        self._ed_clear_btn.setStyleSheet(
            "QPushButton { padding: 1px 8px; min-width: 0px; font-size: 7.7pt; "
            "background-color: #FFFFFF; border: 1px solid #CFD6DF; border-radius: 3px; color: #4A5568; }"
            "QPushButton:hover { background-color: #FDECEC; border-color: #E0A0A0; color: #B42318; }"
        )
        self._ed_clear_btn.clicked.connect(self._clear_eyedropper)
        ed_hdr.addWidget(ed_lbl)
        ed_hdr.addStretch(1)
        ed_hdr.addWidget(self._ed_clear_btn)
        layout.addLayout(ed_hdr)
        self._eyedropper_row_host = QWidget(tab)
        self._eyedropper_row_layout = QHBoxLayout(self._eyedropper_row_host)
        self._eyedropper_row_layout.setContentsMargins(0, 0, 0, 0)
        self._eyedropper_row_layout.setSpacing(3)
        self._rebuild_eyedropper_row()
        layout.addWidget(self._eyedropper_row_host)

        # 最近使った色
        rec_lbl = QLabel("最近使った色", tab)
        rec_lbl.setStyleSheet("color: #344356; font-size: 8.1pt; font-weight: bold;")
        layout.addWidget(rec_lbl)
        self._recent_row_host = QWidget(tab)
        self._recent_row_layout = QHBoxLayout(self._recent_row_host)
        self._recent_row_layout.setContentsMargins(0, 0, 0, 0)
        self._recent_row_layout.setSpacing(3)
        self._rebuild_recent_row()
        layout.addWidget(self._recent_row_host)

        # お気に入りの色
        fav_lbl = QLabel("お気に入りの色（右クリックで削除 /「設定保存」で次回へ保持）", tab)
        fav_lbl.setStyleSheet("color: #344356; font-size: 8.1pt; font-weight: bold;")
        layout.addWidget(fav_lbl)
        self._fav_row_host = QWidget(tab)
        self._fav_row_layout = QHBoxLayout(self._fav_row_host)
        self._fav_row_layout.setContentsMargins(0, 0, 0, 0)
        self._fav_row_layout.setSpacing(3)
        self._rebuild_favorite_row()
        layout.addWidget(self._fav_row_host)
        return tab

    def _build_custom_tab(self):
        tab = QWidget(self.tabs)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.sv_square = _SatValSquare(tab)
        self.sv_square.svChanged.connect(self._on_sv_changed)
        self.hue_bar = _HueBar(tab)
        self.hue_bar.hueChanged.connect(self._on_hue_changed)
        top.addWidget(self.sv_square)
        top.addWidget(self.hue_bar)
        top.addStretch(1)
        layout.addLayout(top)

        form_host = QWidget(tab)
        form = QFormLayout(form_host)
        form.setContentsMargins(2, 2, 2, 0)
        form.setSpacing(7)
        self._rgb_spins = {}
        self._rgb_sliders = {}
        for key, label in (("r", "赤 (R):"), ("g", "緑 (G):"), ("b", "青 (B):")):
            row = QHBoxLayout()
            row.setSpacing(8)
            sl = QSlider(Qt.Orientation.Horizontal, form_host)
            sl.setRange(0, 255)
            sp = QSpinBox(form_host)
            sp.setRange(0, 255)
            sp.setMinimumWidth(72)
            sl.valueChanged.connect(sp.setValue)
            sp.valueChanged.connect(sl.setValue)
            sp.valueChanged.connect(self._on_rgb_changed)
            row.addWidget(sl, 1)
            row.addWidget(sp)
            form.addRow(label, row)
            self._rgb_spins[key] = sp
            self._rgb_sliders[key] = sl

        tip = QLabel("※ 上の四角で鮮やかさ・明るさ、右の虹バーで色合いを選び、下のスライダーで微調整できます。", form_host)
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #5E6B7D; font-size: 7.9pt;")
        form.addRow("", tip)
        layout.addWidget(form_host)
        layout.addStretch(1)
        return tab

    def _clear_hbox(self, hbox):
        while hbox.count():
            item = hbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _rebuild_match_other_row(self):
        self._clear_hbox(self._match_row_layout)
        entries = []
        if self._roles:
            for r in self._roles:
                if r["key"] != self._active_role_key:
                    entries.append((r["key"], f"{r['label']}と同じにする", self._role_current[r["key"]]))
        else:
            for name, col in self._used_entries:
                qc = QColor(col)
                if qc.isValid():
                    entries.append(("brush", f"{name}と同じにする", qc))

        has_any = bool(entries)
        self._match_section_lbl.setVisible(has_any)
        self._match_row_host.setVisible(has_any)
        if not has_any:
            return

        for role_key, label, col in entries:
            btn = QPushButton(label, self._match_row_host)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIcon(create_role_color_icon(col, role_key, 13))
            btn.setIconSize(QSize(13, 13))
            btn.setToolTip(f"現在変更中の色へコピー ({_normalize_hex_key(col)})")
            btn.setStyleSheet(
                "QPushButton { padding: 3px 9px; min-width: 0px; font-size: 8pt; "
                "background-color: #F6F8FB; border: 1px solid #CFD6DF; border-radius: 4px; }"
                "QPushButton:hover { background-color: #E8F1FA; border-color: #7AAEE0; color: #005FB8; }"
            )
            col_copy = QColor(col)
            btn.clicked.connect(lambda _c=False, c=col_copy: self._pick_swatch(c))
            self._match_row_layout.addWidget(btn)
        self._match_row_layout.addStretch(1)

    def _update_target_header(self):
        if self._roles:
            rinfo = self._active_role_info()
            label = rinfo["label"] if rinfo else ""
            desc = rinfo["desc"] if rinfo else ""
            self.target_desc_lbl.setText(f"対象: {desc}" if desc else "")
            self.target_desc_lbl.setVisible(bool(desc))
            changed = self.get_changed_roles()
            if len(changed) >= 2:
                self.ok_btn.setText(f"{len(changed)} 色まとめて適用")
            else:
                self.ok_btn.setText(f"{label}に適用")
            for k, btn in self._role_buttons.items():
                btn.setIcon(create_role_color_icon(self._role_current[k], k, 14))
        else:
            self.target_desc_lbl.setText(self._single_target_desc)
            self.target_desc_lbl.setVisible(bool(self._single_target_desc))
            self.ok_btn.setText(f"{self._single_target_label}にする")

    def _switch_active_role(self, role_key):
        if not self._roles or role_key == self._active_role_key or role_key not in self._role_current:
            return
        self._active_role_key = role_key
        self._initial_color = QColor(self._role_initial[role_key])
        self._color = QColor(self._role_current[role_key])
        self._role_buttons[role_key].setChecked(True)
        self._update_target_header()
        self._rebuild_match_other_row()
        self._sync_ui_from_color(update_hex=True)

    def _commit_active_role_color(self):
        if self._roles and self._active_role_key in self._role_current:
            self._role_current[self._active_role_key] = QColor(self._color)
            self._update_target_header()

    def _rebuild_eyedropper_row(self):
        self._clear_hbox(self._eyedropper_row_layout)
        has_any = bool(self._eyedropper_hex)
        if hasattr(self, "_ed_clear_btn"):
            self._ed_clear_btn.setVisible(has_any)
        if not has_any:
            empty = QLabel("（スポイト「I」で画像から色を取るとここに保存されます）", self._eyedropper_row_host)
            empty.setStyleSheet("color: #8592A3; font-size: 8pt;")
            self._eyedropper_row_layout.addWidget(empty)
            self._eyedropper_row_layout.addStretch(1)
            return
        for h in self._eyedropper_hex:
            c = hex_to_color(h)
            if not c.isValid():
                continue
            tile = _ColorSwatchTile(c, "スポイトで取得した色（右クリックで削除）", size=(29, 22), parent=self._eyedropper_row_host)
            tile.clicked.connect(self._pick_swatch)
            tile.doubleClicked.connect(self._pick_and_accept)
            tile.rightClicked.connect(lambda _c, hx=h: self._remove_eyedropper(hx))
            self._eyedropper_row_layout.addWidget(tile)
        self._eyedropper_row_layout.addStretch(1)

    def _remove_eyedropper(self, hex_str):
        norm = str(hex_str).upper()
        self._eyedropper_hex = [x for x in self._eyedropper_hex if x.upper() != norm]
        self._rebuild_eyedropper_row()
        if self._on_eyedropper_changed is not None:
            self._on_eyedropper_changed(list(self._eyedropper_hex))

    def _clear_eyedropper(self):
        if not self._eyedropper_hex:
            return
        self._eyedropper_hex = []
        self._rebuild_eyedropper_row()
        if self._on_eyedropper_changed is not None:
            self._on_eyedropper_changed([])

    def _rebuild_recent_row(self):
        self._clear_hbox(self._recent_row_layout)
        if not self._recent_hex:
            empty = QLabel("（まだ履歴はありません）", self._recent_row_host)
            empty.setStyleSheet("color: #8592A3; font-size: 8pt;")
            self._recent_row_layout.addWidget(empty)
            self._recent_row_layout.addStretch(1)
            return
        for h in self._recent_hex:
            c = hex_to_color(h)
            if not c.isValid():
                continue
            tile = _ColorSwatchTile(c, "最近使った色", size=(29, 22), parent=self._recent_row_host)
            tile.clicked.connect(self._pick_swatch)
            tile.doubleClicked.connect(self._pick_and_accept)
            self._recent_row_layout.addWidget(tile)
        self._recent_row_layout.addStretch(1)

    def _rebuild_favorite_row(self):
        self._clear_hbox(self._fav_row_layout)
        if not self._favorite_hex:
            empty = QLabel("（下の「★ お気に入りに追加」でよく使う色を登録できます）", self._fav_row_host)
            empty.setStyleSheet("color: #8592A3; font-size: 8pt;")
            self._fav_row_layout.addWidget(empty)
            self._fav_row_layout.addStretch(1)
            return
        for h in self._favorite_hex:
            c = hex_to_color(h)
            if not c.isValid():
                continue
            tile = _ColorSwatchTile(c, "お気に入り（右クリックで削除）", size=(29, 22), parent=self._fav_row_host)
            tile.clicked.connect(self._pick_swatch)
            tile.doubleClicked.connect(self._pick_and_accept)
            tile.rightClicked.connect(lambda _c, hx=h: self._remove_favorite(hx))
            self._fav_row_layout.addWidget(tile)
        self._fav_row_layout.addStretch(1)

    def _add_current_to_favorites(self):
        hx = color_to_hex(self._color)
        norm = hx.upper()
        self._favorite_hex = [x for x in self._favorite_hex if x.upper() != norm]
        self._favorite_hex.insert(0, hx)
        self._favorite_hex = self._favorite_hex[:MAX_FAVORITE_COLORS]
        self._rebuild_favorite_row()
        if self._on_favorites_changed is not None:
            self._on_favorites_changed(list(self._favorite_hex))

    def _remove_favorite(self, hex_str):
        norm = str(hex_str).upper()
        self._favorite_hex = [x for x in self._favorite_hex if x.upper() != norm]
        self._rebuild_favorite_row()
        if self._on_favorites_changed is not None:
            self._on_favorites_changed(list(self._favorite_hex))

    def _pick_swatch(self, color):
        self._color = QColor(color)
        self._commit_active_role_color()
        self._sync_ui_from_color(update_hex=True)

    def _pick_and_accept(self, color):
        self._color = QColor(color)
        self._commit_active_role_color()
        self._sync_ui_from_color(update_hex=True)
        self.accept()

    def _on_hex_edited(self, text):
        if self._syncing:
            return
        raw = str(text or "").strip()
        if not raw.startswith("#"):
            raw = "#" + raw
        if len(raw) in (4, 7):
            c = QColor(raw)
            if c.isValid():
                c.setAlpha(self._color.alpha())
                self._color = c
                self._commit_active_role_color()
                self._sync_ui_from_color(update_hex=False)

    def _copy_hex(self):
        cb = QApplication.clipboard()
        if cb is not None:
            with contextlib.suppress(Exception):
                cb.setText(_normalize_hex_key(self._color))

    def _on_alpha_changed(self, pct):
        if self._syncing:
            return
        alpha = max(0, min(255, round(int(pct) * 255.0 / 100.0)))
        self._color.setAlpha(alpha)
        self._commit_active_role_color()
        self._sync_ui_from_color(update_hex=True)

    def _on_hue_changed(self, hue):
        if self._syncing:
            return
        _, s, v, a = self._color.getHsv()
        c = QColor()
        c.setHsv(max(0, min(359, hue)), max(0, s), max(0, v), a)
        self._color = c
        self._commit_active_role_color()
        self._sync_ui_from_color(update_hex=True)

    def _on_sv_changed(self, sat, val):
        if self._syncing:
            return
        h, _, _, a = self._color.getHsv()
        c = QColor()
        c.setHsv(max(0, h), max(0, min(255, sat)), max(0, min(255, val)), a)
        self._color = c
        self._commit_active_role_color()
        self._sync_ui_from_color(update_hex=True)

    def _on_rgb_changed(self):
        if self._syncing:
            return
        self._color = QColor(
            self._rgb_spins["r"].value(),
            self._rgb_spins["g"].value(),
            self._rgb_spins["b"].value(),
            self._color.alpha(),
        )
        self._commit_active_role_color()
        self._sync_ui_from_color(update_hex=True)

    def _sync_ui_from_color(self, *, update_hex=True):
        self._syncing = True
        try:
            self.preview_bar.set_colors(self._initial_color, self._color)
            pct = round(self._color.alpha() / 255.0 * 100.0)
            self.alpha_slider.setValue(pct)
            self.alpha_spin.setValue(pct)
            if update_hex:
                self.hex_edit.setText(self._color.name(QColor.NameFormat.HexRgb).upper())
            self.hex_info_lbl.setText(
                f"RGB({self._color.red()}, {self._color.green()}, {self._color.blue()}) / 不透明度 {pct}%"
            )

            h, s, v, _ = self._color.getHsv()
            if h < 0:
                h = 0
            self.sv_square.set_hsv(h, s, v)
            self.hue_bar.set_hue(h)
            for key, val in (("r", self._color.red()), ("g", self._color.green()), ("b", self._color.blue())):
                self._rgb_spins[key].setValue(val)
                self._rgb_sliders[key].setValue(val)

            target_rgb = self._color.name(QColor.NameFormat.HexRgb).upper()
            for tile in self._palette_tiles:
                tile_rgb = tile.color().name(QColor.NameFormat.HexRgb).upper()
                tile.set_selected(tile_rgb == target_rgb)
        finally:
            self._syncing = False

    def active_role_key(self):
        return self._active_role_key

    def selected_color(self):
        return QColor(self._color)

    def get_role_colors(self):
        return {k: QColor(v) for k, v in self._role_current.items()}

    def get_changed_roles(self):
        return {
            k: QColor(v)
            for k, v in self._role_current.items()
            if v.rgba() != self._role_initial[k].rgba()
        }

    def get_favorite_colors(self):
        return list(self._favorite_hex)


QUICK_POPUP_ROWS = [
    [
        ("黒", "#000000"), ("濃灰", "#4A5568"), ("赤", "#E53935"), ("オレンジ", "#FB8C00"),
        ("黄", "#FDD835"), ("緑", "#2E7D32"), ("青", "#1E88E5"), ("紫", "#8E24AA"),
    ],
    [
        ("白", "#FFFFFF"), ("薄灰", "#CBD5E1"), ("薄赤", "#FFCDD2"), ("薄橙", "#FFE0B2"),
        ("薄黄", "#FFF9C4"), ("薄緑", "#C8E6C9"), ("薄青", "#BBDEFB"), ("薄紫", "#E1BEE7"),
    ],
]


class ColorPopupMenu(QMenu):
    """色ボタンの真下にサッと開くワンクリック16色＋最近/お気に入り＋詳細画面ポップアップ"""

    colorPicked = pyqtSignal(QColor)
    moreRequested = pyqtSignal()

    def __init__(
        self,
        parent,
        *,
        current_color,
        target_label="色",
        recent_colors=None,
        favorite_colors=None,
        eyedropper_colors=None,
        other_roles=None,
    ):
        super().__init__(parent)
        self.setStyleSheet(
            "QMenu { background-color: #FFFFFF; border: 1px solid #C6D1DE; border-radius: 6px; padding: 0px; }"
        )
        cur_c = QColor(current_color) if (current_color is not None and QColor(current_color).isValid()) else QColor("#E53935")
        cur_rgb = cur_c.name(QColor.NameFormat.HexRgb).upper()

        host = QWidget(self)
        host.setStyleSheet("background-color: #FFFFFF;")
        layout = QVBoxLayout(host)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        hdr = QLabel(f"{target_label}を選択", host)
        hdr.setStyleSheet("color: #163B65; font-size: 8.4pt; font-weight: bold;")
        layout.addWidget(hdr)

        grid = QGridLayout()
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(3)
        for r_idx, items in enumerate(QUICK_POPUP_ROWS):
            for c_idx, (cname, chex) in enumerate(items):
                tile = _ColorSwatchTile(chex, cname, size=(28, 22), parent=host)
                tile.set_selected(QColor(chex).name(QColor.NameFormat.HexRgb).upper() == cur_rgb)
                col_copy = QColor(chex)
                tile.clicked.connect(lambda _c, cc=col_copy: self._emit_and_close(cc))
                grid.addWidget(tile, r_idx, c_idx)
        layout.addLayout(grid)

        ed_items = [h for h in (eyedropper_colors or []) if isinstance(h, str) and hex_to_color(h).isValid()][:MAX_EYEDROPPER_COLORS]
        if ed_items:
            el = QLabel("スポイトで取得した色", host)
            el.setStyleSheet("color: #163B65; font-size: 7.7pt; font-weight: bold;")
            layout.addWidget(el)
            ewrap = QHBoxLayout()
            ewrap.setContentsMargins(0, 0, 0, 0)
            ewrap.setSpacing(0)
            egrid = QGridLayout()
            egrid.setContentsMargins(0, 0, 0, 0)
            egrid.setHorizontalSpacing(3)
            egrid.setVerticalSpacing(3)
            for idx, hx in enumerate(ed_items):
                cc = hex_to_color(hx)
                tile = _ColorSwatchTile(cc, "スポイトで取得した色", size=(24, 20), parent=host)
                tile.clicked.connect(lambda _c, col=cc: self._emit_and_close(col))
                egrid.addWidget(tile, idx // 8, idx % 8)
            ewrap.addLayout(egrid)
            ewrap.addStretch(1)
            layout.addLayout(ewrap)

        rec_items = [h for h in (recent_colors or []) if isinstance(h, str) and hex_to_color(h).isValid()][:8]
        if rec_items:
            rl = QLabel("最近使った色", host)
            rl.setStyleSheet("color: #5E6B7D; font-size: 7.7pt; font-weight: bold;")
            layout.addWidget(rl)
            rrow = QHBoxLayout()
            rrow.setSpacing(3)
            for hx in rec_items:
                cc = hex_to_color(hx)
                tile = _ColorSwatchTile(cc, "最近使った色", size=(24, 20), parent=host)
                tile.clicked.connect(lambda _c, col=cc: self._emit_and_close(col))
                rrow.addWidget(tile)
            rrow.addStretch(1)
            layout.addLayout(rrow)

        fav_items = [h for h in (favorite_colors or []) if isinstance(h, str) and hex_to_color(h).isValid()][:8]
        if fav_items:
            fl = QLabel("お気に入りの色", host)
            fl.setStyleSheet("color: #5E6B7D; font-size: 7.7pt; font-weight: bold;")
            layout.addWidget(fl)
            frow = QHBoxLayout()
            frow.setSpacing(3)
            for hx in fav_items:
                cc = hex_to_color(hx)
                tile = _ColorSwatchTile(cc, "お気に入りの色", size=(24, 20), parent=host)
                tile.clicked.connect(lambda _c, col=cc: self._emit_and_close(col))
                frow.addWidget(tile)
            frow.addStretch(1)
            layout.addLayout(frow)

        if other_roles:
            mrow = QHBoxLayout()
            mrow.setSpacing(4)
            for rkey, rlabel, rcol in other_roles:
                qc = QColor(rcol)
                if not qc.isValid():
                    continue
                chip = QPushButton(f"{rlabel}と同じ", host)
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                chip.setIcon(create_role_color_icon(qc, rkey, 12))
                chip.setIconSize(QSize(12, 12))
                chip.setToolTip(f"{rlabel} ({qc.name(QColor.NameFormat.HexRgb).upper()}) をコピー")
                chip.setStyleSheet(
                    "QPushButton { padding: 2px 6px; min-width: 0px; font-size: 7.8pt; "
                    "background-color: #F6F8FB; border: 1px solid #CFD6DF; border-radius: 4px; color: #2B394A; }"
                    "QPushButton:hover { background-color: #E8F1FA; border-color: #7AAEE0; color: #005FB8; }"
                )
                chip.clicked.connect(lambda _c=False, col=qc: self._emit_and_close(col))
                mrow.addWidget(chip)
            mrow.addStretch(1)
            layout.addLayout(mrow)

        sep = QFrame(host)
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #E4E9EF;")
        layout.addWidget(sep)

        more_btn = QPushButton("🎨 もっと細かく選ぶ...", host)
        more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        more_btn.setStyleSheet(
            "QPushButton { padding: 4px 10px; min-width: 0px; font-size: 8.3pt; font-weight: bold; "
            "background-color: #F2F7FD; border: 1px solid #BDD6F0; border-radius: 4px; color: #005FB8; }"
            "QPushButton:hover { background-color: #E3EEF9; border-color: #005FB8; }"
        )
        more_btn.clicked.connect(self._open_more)
        layout.addWidget(more_btn)

        wa = QWidgetAction(self)
        wa.setDefaultWidget(host)
        self.addAction(wa)
        self._picked_color = None
        self._more_requested = False
        self._in_exec = False

    def exec(self, *args, **kwargs):
        self._picked_color = None
        self._more_requested = False
        self._in_exec = True
        try:
            return super().exec(*args, **kwargs)
        finally:
            self._in_exec = False
            if self._more_requested:
                self.moreRequested.emit()
            elif self._picked_color is not None and self._picked_color.isValid():
                self.colorPicked.emit(QColor(self._picked_color))

    def _emit_and_close(self, color):
        qc = QColor(color)
        self._picked_color = qc
        self._more_requested = False
        self.close()
        if not self._in_exec:
            self.colorPicked.emit(QColor(qc))

    def _open_more(self):
        self._picked_color = None
        self._more_requested = True
        self.close()
        if not self._in_exec:
            self.moreRequested.emit()


def pick_color_simple(
    parent,
    initial_color,
    title="色を選択",
    *,
    target_label="",
    target_desc="",
    used_colors=None,
    recent_colors=None,
    favorite_colors=None,
    on_favorites_changed=None,
    eyedropper_colors=None,
    on_eyedropper_changed=None,
):
    """単一対象向けの日本語シンプル色選択ダイアログを開き、確定色（キャンセル時はNone）を返す"""
    dlg = SimpleColorDialog(
        initial_color,
        parent=parent,
        title=title,
        target_label=target_label,
        target_desc=target_desc,
        used_colors=used_colors,
        recent_colors=recent_colors,
        favorite_colors=favorite_colors,
        on_favorites_changed=on_favorites_changed,
        eyedropper_colors=eyedropper_colors,
        on_eyedropper_changed=on_eyedropper_changed,
    )
    if dlg.exec() == QDialog.DialogCode.Accepted:
        return dlg.selected_color()
    return None

import bisect
import contextlib
import sys
import os
import re
import math
import json
import time
import uuid
import ctypes
import tempfile
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QGraphicsView, QGraphicsScene,
    QToolBar, QFileDialog, QInputDialog, QColorDialog, QFontDialog,
    QGraphicsRectItem, QGraphicsLineItem, QGraphicsTextItem,
    QGraphicsEllipseItem, QGraphicsPolygonItem, QGraphicsPathItem,
    QGraphicsSimpleTextItem, QGraphicsItem, QMessageBox, QLabel, QMenu,
    QComboBox, QWidget, QSizePolicy, QDialog, QVBoxLayout, QTextBrowser,
    QPushButton, QHBoxLayout, QStatusBar, QFormLayout, QSpinBox,
    QDialogButtonBox, QLineEdit, QTextEdit, QCheckBox, QToolButton, QFrame,
    QTabWidget, QRadioButton, QGroupBox, QListWidget, QListWidgetItem, QListView
)
from PyQt6.QtGui import (
    QPixmap, QImage, QPainter, QPen, QColor, QPolygonF, QFont, QAction,
    QActionGroup, QTransform, QPainterPath, QPainterPathStroker, QImageReader,
    QBrush, QPalette, QIcon, QCursor, QDoubleValidator, QKeySequence,
    QGuiApplication, QFontMetricsF
)
from PyQt6 import sip
from PyQt6.QtCore import (
    Qt, QPointF, QRectF, QLineF, QTimer, QBuffer, QByteArray, QIODevice,
    pyqtSignal, QSize, QRect, QLockFile
)

_pymupdf_module = None


def _get_pymupdf():
    """PDF操作時のみPyMuPDFを遅延インポートしてアプリ起動を高速化する"""
    global _pymupdf_module
    if _pymupdf_module is None:
        try:
            import pymupdf as _mod
        except ImportError:
            import fitz as _mod
        _pymupdf_module = _mod
    return _pymupdf_module


def _is_qt_alive(obj):
    """PyQt6ラッパーのC++オブジェクトが破棄されていないか安全に判定する"""
    if obj is None:
        return False
    try:
        return not sip.isdeleted(obj)
    except Exception:
        return False

APP_NAME = "HandwrittenImageMiya"
APP_VERSION = "v2.3.0"
PROJECT_FORMAT_VERSION = "2.1.0"
SINGLE_INSTANCE_MUTEX_NAME = f"Local\\{APP_NAME}_SingleInstance_Mutex_v1"
SINGLE_INSTANCE_LOCK_PATH = os.path.join(tempfile.gettempdir(), f"{APP_NAME}_SingleInstance.lock")


def _get_single_instance_inbox_dir():
    """複数プロセス起動時のファイル受け渡し用ローカルinboxディレクトリを返す"""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, APP_NAME, "inbox")


def _natural_sort_key(file_path):
    """ファイル名を大文字・小文字を区別せず自然順（例: 1, 2, 10）で並べるソートキーを返す"""
    base = os.path.basename(file_path).lower()
    parts = [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", base)]
    return (parts, file_path.lower())
DEFAULT_FONT_FAMILY = "Meiryo UI"
SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
SUPPORTED_OPEN_EXTS = SUPPORTED_IMAGE_EXTS | {".pdf", ".hwi"}
MAX_UNDO_STEPS = 30
MAX_UNDO_MEMORY_BYTES = 256 * 1024 * 1024
MAX_RECENT_FILES = 10
QUICK_COLORS = [
    ("赤", "#E53935"),
    ("オレンジ", "#FB8C00"),
    ("黄", "#FDD835"),
    ("緑", "#2E7D32"),
    ("青", "#1E88E5"),
    ("紫", "#8E24AA"),
    ("黒", "#212121"),
    ("白", "#FFFFFF"),
]
QUICK_TEXT_TEMPLATES = ["ここを確認", "修正お願いします", "OK", "NG", "※注意", "削除"]
STAMP_PRESETS = [
    ("重要", "#D32F2F", "#FFFFFF"),
    ("確認", "#EF6C00", "#FFFFFF"),
    ("OK", "#2E7D32", "#FFFFFF"),
    ("NG", "#C62828", "#FFFFFF"),
    ("注意", "#F9A825", "#212121"),
    ("済", "#1565C0", "#FFFFFF"),
    ("👉 ここ", "#D81B60", "#FFFFFF"),
]
LINE_OPTIONS = [
    ("直線", "line"),
    ("矢印", "arrow"),
    ("両矢印", "double_arrow"),
    ("カーブ矢印", "curve_arrow"),
    ("折れ線矢印", "elbow_arrow"),
    ("曲線(手描き)", "freehand"),
    ("マーカー", "marker"),
]
LINE_TYPES = [lid for _, lid in LINE_OPTIONS]

SHAPE_OPTIONS = [
    ("四角", "rect"),
    ("角丸四角", "rounded_rect"),
    ("丸/楕円", "ellipse"),
    ("三角", "triangle"),
    ("ひし形 ◇", "diamond"),
    ("五角形 ⬠", "pentagon"),
    ("六角形 ⬡", "hexagon"),
    ("星 ★", "star"),
    ("雲 ☁", "cloud"),
    ("カギ括弧 「 」", "jp_corner_bracket"),
    ("カギ括弧 左上「", "jp_corner_open"),
    ("カギ括弧 右下 」", "jp_corner_close"),
    ("角括弧 [ ]", "bracket_lr"),
    ("角括弧 左 [", "bracket_left"),
    ("角括弧 右 ]", "bracket_right"),
    ("角括弧 上下", "bracket_tb"),
    ("角括弧 上 ⊓", "bracket_top"),
    ("角括弧 下 ⊔", "bracket_bottom"),
    ("波括弧 { }", "brace_lr"),
    ("波括弧 左 {", "brace_left"),
    ("波括弧 右 }", "brace_right"),
    ("波括弧 上下", "brace_tb"),
    ("波括弧 上 ︵", "brace_top"),
    ("波括弧 下 ︶", "brace_bottom"),
    ("四隅枠 ⌜ ⌟", "corner_frame"),
    ("チェック ✓", "check"),
    ("バツ ✕", "cross"),
    ("太矢印 →", "block_arrow_right"),
    ("太矢印 ←", "block_arrow_left"),
    ("太矢印 ↑", "block_arrow_up"),
    ("太矢印 ↓", "block_arrow_down"),
    ("モザイク", "mosaic"),
    ("ぼかし", "blur"),
    ("連番スタンプ", "stamp"),
    ("定型スタンプ", "label_stamp"),
    ("スポットライト", "spotlight"),
    ("ルーペ(拡大鏡)", "magnifier"),
]
SHAPE_TYPES = [sid for _, sid in SHAPE_OPTIONS]
OPEN_PATH_SHAPES = {
    "jp_corner_bracket", "jp_corner_open", "jp_corner_close",
    "bracket_lr", "bracket_left", "bracket_right",
    "bracket_tb", "bracket_top", "bracket_bottom",
    "brace_lr", "brace_left", "brace_right",
    "brace_tb", "brace_top", "brace_bottom",
    "corner_frame", "check", "cross",
}
CLOSED_PATH_SHAPES = {
    "diamond", "pentagon", "hexagon", "star", "cloud",
    "block_arrow_right", "block_arrow_left", "block_arrow_up", "block_arrow_down",
}
PATH_SHAPES = OPEN_PATH_SHAPES | CLOSED_PATH_SHAPES


def app_dir():
    """実行ファイル(.exe)またはスクリプト(.py)と同じフォルダを返す（_MEIPASS一時フォルダは使わない）"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


SETTINGS_FILENAME = f"{APP_NAME}_settings.json"
SETTINGS_FORMAT_VERSION = 1
ALLOWED_PDF_NAV_WHEEL_MODES = ("none", "continuous", "edge", "alt", "always")
ALLOWED_PEN_STYLES = (Qt.PenStyle.SolidLine, Qt.PenStyle.DashLine, Qt.PenStyle.DotLine)


def get_settings_file_path():
    """アプリと同じ場所に置く固有の設定ファイルパスを返す"""
    return os.path.join(app_dir(), SETTINGS_FILENAME)


def _is_strict_int(value):
    """boolを除外した厳密な整数判定を行う"""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value):
    """boolやNaN/Infinityを除外した有限数値判定を行う"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _normalize_recent_files(paths):
    """最近使ったファイル一覧を重複除去・件数制限して正規化する"""
    if not isinstance(paths, list):
        return []
    result = []
    seen = set()
    for p in paths:
        if not isinstance(p, str):
            continue
        cleaned = p.strip()
        if not cleaned:
            continue
        norm = os.path.normpath(cleaned)
        key = os.path.normcase(norm)
        if key in seen:
            continue
        seen.add(key)
        result.append(norm)
        if len(result) >= MAX_RECENT_FILES:
            break
    return result


def _write_json_atomic(file_path, payload, *, indent=None, separators=None):
    """JSONデータを一括シリアライズし、一時ファイル+fsync+置換で安全かつ高速に書き出す"""
    target = os.path.abspath(file_path)
    target_dir = os.path.dirname(target)
    os.makedirs(target_dir, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=indent, separators=separators)
    fd, tmp_path = tempfile.mkstemp(suffix=".tmp", dir=target_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(serialized)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except Exception:
        with contextlib.suppress(OSError):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        raise


def resource_path(relative_path):
    """実行時（exe）でも通常時（.py）でも正しいファイルパスを取得する"""
    if hasattr(sys, "_MEIPASS"):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)


def find_readme_path():
    """READMEファイルの大文字・小文字の差異を吸収して探索する"""
    for candidate in ("README.MD", "README.md", "readme.md", "Readme.md"):
        p = resource_path(candidate)
        if os.path.exists(p):
            return p
    return resource_path("README.MD")


def _calc_pdf_page_pixel_size(page, target_dpi=150.0, max_dim=3600):
    """PDFページをレンダリングせずにピクセル寸法(w, h)とzoom倍率を算出する"""
    rect = page.rect
    zoom = target_dpi / 72.0
    max_side = max(float(rect.width), float(rect.height), 1.0)
    if max_side * zoom > max_dim:
        zoom = max_dim / max_side
    zoom = max(0.5, zoom)
    return max(1, int(round(float(rect.width) * zoom))), max(1, int(round(float(rect.height) * zoom))), zoom


def render_pdf_page_to_pixmap(page, target_dpi=150.0, max_dim=3600):
    """PDFページを高精細かつ安全にQPixmapへレンダリングする"""
    _, _, zoom = _calc_pdf_page_pixel_size(page, target_dpi=target_dpi, max_dim=max_dim)
    pix = page.get_pixmap(matrix=_get_pymupdf().Matrix(zoom, zoom), alpha=False)
    samples = pix.samples  # バッファの寿命を明示的に保持
    qimg = QImage(samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


def qimage_to_bytes(image, fmt="JPEG", quality=95):
    """QImageをメモリ上で指定フォーマットのバイト列に変換する"""
    byte_array = QByteArray()
    buffer = QBuffer(byte_array)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, fmt, quality)
    buffer.close()
    return bytes(byte_array.data())


def create_mosaic_pixmap(source_pixmap, block_size=14):
    """指定ピクスマップにモザイク処理（縮小→ニアレスト拡大）を施す"""
    if source_pixmap.isNull() or source_pixmap.width() <= 0 or source_pixmap.height() <= 0:
        return source_pixmap
    w = source_pixmap.width()
    h = source_pixmap.height()
    small_w = max(1, w // max(2, block_size))
    small_h = max(1, h // max(2, block_size))
    small = source_pixmap.scaled(
        small_w, small_h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation
    )
    return small.scaled(
        w, h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation
    )


def create_blur_pixmap(source_pixmap, strength=12):
    """指定ピクスマップに滑らかなすりガラス風ぼかし処理を施す（多段バイリニア補間）"""
    if source_pixmap.isNull() or source_pixmap.width() <= 0 or source_pixmap.height() <= 0:
        return source_pixmap
    w = source_pixmap.width()
    h = source_pixmap.height()
    factor = max(3, int(strength))
    w1 = max(1, int(round(w / (factor * 0.55))))
    h1 = max(1, int(round(h / (factor * 0.55))))
    w2 = max(1, int(round(w / factor)))
    h2 = max(1, int(round(h / factor)))
    p1 = source_pixmap.scaled(
        w1, h1,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    p2 = p1.scaled(
        w2, h2,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    p3 = p2.scaled(
        w1, h1,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    return p3.scaled(
        w, h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


_COLOR_ICON_CACHE = {}


def create_color_icon(color, size=14):
    """現在選択中の色を分かりやすく示すスウォッチアイコンをキャッシュ付きで生成する"""
    key = (color.rgba(), int(size))
    cached = _COLOR_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    # 半透明色も識別できるよう市松模様を下地に描画
    if color.alpha() < 255:
        cell = max(3, size // 4)
        for y in range(0, size, cell):
            for x in range(0, size, cell):
                is_light = ((x // cell) + (y // cell)) % 2 == 0
                painter.fillRect(x, y, cell, cell, QColor("#FFFFFF") if is_light else QColor("#CCCCCC"))

    painter.fillRect(1, 1, size - 2, size - 2, color)
    painter.setPen(QPen(QColor("#555555"), 1))
    painter.drawRect(0, 0, size - 1, size - 1)
    painter.end()
    icon = QIcon(pix)
    if len(_COLOR_ICON_CACHE) >= 256:
        _COLOR_ICON_CACHE.clear()
    _COLOR_ICON_CACHE[key] = icon
    return icon


def snap_line_point(start, end):
    """Shiftキー押下時に直線を0/45/90度単位にスナップさせる"""
    dx = end.x() - start.x()
    dy = end.y() - start.y()
    dist = math.hypot(dx, dy)
    if dist < 1e-6:
        return end
    angle = math.atan2(dy, dx)
    snapped_angle = round(angle / (math.pi / 4.0)) * (math.pi / 4.0)
    return QPointF(start.x() + math.cos(snapped_angle) * dist,
                   start.y() + math.sin(snapped_angle) * dist)


def snap_square_point(anchor, current):
    """Shiftキー押下時に図形の縦横比を1:1（正方形・正円）にスナップさせる"""
    dx = current.x() - anchor.x()
    dy = current.y() - anchor.y()
    side = max(abs(dx), abs(dy))
    sx = 1.0 if dx >= 0 else -1.0
    sy = 1.0 if dy >= 0 else -1.0
    return QPointF(anchor.x() + sx * side, anchor.y() + sy * side)


def build_shape_path(shape_type, rect):
    """指定された矩形内に収まる拡張図形のQPainterPathを生成する"""
    r = QRectF(rect).normalized()
    lf, t, ri, b = r.left(), r.top(), r.right(), r.bottom()
    w, h = r.width(), r.height()
    cx, cy = r.center().x(), r.center().y()
    path = QPainterPath()

    if w < 1e-3 and h < 1e-3:
        path.moveTo(lf, t)
        return path

    if shape_type in ("jp_corner_bracket", "jp_corner_open", "jp_corner_close"):
        if shape_type == "jp_corner_open":
            path.moveTo(ri, t)
            path.lineTo(lf, t)
            path.lineTo(lf, b)
        elif shape_type == "jp_corner_close":
            path.moveTo(lf, b)
            path.lineTo(ri, b)
            path.lineTo(ri, t)
        else:
            arm = max(6.0, min(w, h) * 0.30)
            arm_x = min(arm, w * 0.45)
            arm_y = min(arm, h * 0.45)
            # 左上「
            path.moveTo(lf + arm_x, t)
            path.lineTo(lf, t)
            path.lineTo(lf, t + arm_y)
            # 右下 」
            path.moveTo(ri - arm_x, b)
            path.lineTo(ri, b)
            path.lineTo(ri, b - arm_y)

    elif shape_type in ("bracket_lr", "bracket_left", "bracket_right"):
        if shape_type == "bracket_lr":
            lip = min(w * 0.35, max(8.0, min(w, h) * 0.22))
        else:
            lip = w
        if shape_type in ("bracket_lr", "bracket_left"):
            # 左 [
            path.moveTo(lf + lip, t)
            path.lineTo(lf, t)
            path.lineTo(lf, b)
            path.lineTo(lf + lip, b)
        if shape_type in ("bracket_lr", "bracket_right"):
            # 右 ]
            path.moveTo(ri - lip, t)
            path.lineTo(ri, t)
            path.lineTo(ri, b)
            path.lineTo(ri - lip, b)

    elif shape_type in ("bracket_tb", "bracket_top", "bracket_bottom"):
        if shape_type == "bracket_tb":
            lip = min(h * 0.35, max(8.0, min(w, h) * 0.22))
        else:
            lip = h
        if shape_type in ("bracket_tb", "bracket_top"):
            # 上 ⊓
            path.moveTo(lf, t + lip)
            path.lineTo(lf, t)
            path.lineTo(ri, t)
            path.lineTo(ri, t + lip)
        if shape_type in ("bracket_tb", "bracket_bottom"):
            # 下 ⊔
            path.moveTo(lf, b - lip)
            path.lineTo(lf, b)
            path.lineTo(ri, b)
            path.lineTo(ri, b - lip)

    elif shape_type in ("brace_lr", "brace_left", "brace_right"):
        bw = min(w * 0.32, max(10.0, h * 0.16)) if shape_type == "brace_lr" else w
        mid_off = bw * 0.55
        if shape_type in ("brace_lr", "brace_left"):
            # 左 {
            path.moveTo(lf + bw, t)
            path.cubicTo(lf + mid_off * 0.4, t, lf + mid_off, t + h * 0.08, lf + mid_off, t + h * 0.22)
            path.lineTo(lf + mid_off, cy - h * 0.08)
            path.cubicTo(lf + mid_off, cy - h * 0.02, lf + bw * 0.2, cy, lf, cy)
            path.cubicTo(lf + bw * 0.2, cy, lf + mid_off, cy + h * 0.02, lf + mid_off, cy + h * 0.08)
            path.lineTo(lf + mid_off, b - h * 0.22)
            path.cubicTo(lf + mid_off, b - h * 0.08, lf + mid_off * 0.4, b, lf + bw, b)
        if shape_type in ("brace_lr", "brace_right"):
            # 右 }
            path.moveTo(ri - bw, t)
            path.cubicTo(ri - mid_off * 0.4, t, ri - mid_off, t + h * 0.08, ri - mid_off, t + h * 0.22)
            path.lineTo(ri - mid_off, cy - h * 0.08)
            path.cubicTo(ri - mid_off, cy - h * 0.02, ri - bw * 0.2, cy, ri, cy)
            path.cubicTo(ri - bw * 0.2, cy, ri - mid_off, cy + h * 0.02, ri - mid_off, cy + h * 0.08)
            path.lineTo(ri - mid_off, b - h * 0.22)
            path.cubicTo(ri - mid_off, b - h * 0.08, ri - mid_off * 0.4, b, ri - bw, b)

    elif shape_type in ("brace_tb", "brace_top", "brace_bottom"):
        bh = min(h * 0.32, max(10.0, w * 0.16)) if shape_type == "brace_tb" else h
        mid_off = bh * 0.55
        if shape_type in ("brace_tb", "brace_top"):
            # 上側 波括弧
            path.moveTo(lf, t + bh)
            path.cubicTo(lf, t + mid_off * 0.4, lf + w * 0.08, t + mid_off, lf + w * 0.22, t + mid_off)
            path.lineTo(cx - w * 0.08, t + mid_off)
            path.cubicTo(cx - w * 0.02, t + mid_off, cx, t + bh * 0.2, cx, t)
            path.cubicTo(cx, t + bh * 0.2, cx + w * 0.02, t + mid_off, cx + w * 0.08, t + mid_off)
            path.lineTo(ri - w * 0.22, t + mid_off)
            path.cubicTo(ri - w * 0.08, t + mid_off, ri, t + mid_off * 0.4, ri, t + bh)
        if shape_type in ("brace_tb", "brace_bottom"):
            # 下側 波括弧
            path.moveTo(lf, b - bh)
            path.cubicTo(lf, b - mid_off * 0.4, lf + w * 0.08, b - mid_off, lf + w * 0.22, b - mid_off)
            path.lineTo(cx - w * 0.08, b - mid_off)
            path.cubicTo(cx - w * 0.02, b - mid_off, cx, b - bh * 0.2, cx, b)
            path.cubicTo(cx, b - bh * 0.2, cx + w * 0.02, b - mid_off, cx + w * 0.08, b - mid_off)
            path.lineTo(ri - w * 0.22, b - mid_off)
            path.cubicTo(ri - w * 0.08, b - mid_off, ri, b - mid_off * 0.4, ri, b - bh)

    elif shape_type == "corner_frame":
        arm = max(6.0, min(w, h) * 0.26)
        ax = min(arm, w * 0.4)
        ay = min(arm, h * 0.4)
        # 左上
        path.moveTo(lf + ax, t)
        path.lineTo(lf, t)
        path.lineTo(lf, t + ay)
        # 右上
        path.moveTo(ri - ax, t)
        path.lineTo(ri, t)
        path.lineTo(ri, t + ay)
        # 左下
        path.moveTo(lf + ax, b)
        path.lineTo(lf, b)
        path.lineTo(lf, b - ay)
        # 右下
        path.moveTo(ri - ax, b)
        path.lineTo(ri, b)
        path.lineTo(ri, b - ay)

    elif shape_type == "diamond":
        path.moveTo(cx, t)
        path.lineTo(ri, cy)
        path.lineTo(cx, b)
        path.lineTo(lf, cy)
        path.closeSubpath()

    elif shape_type == "pentagon":
        pts = []
        for i in range(5):
            ang = math.radians(-90 + i * 72)
            pts.append(QPointF(cx + math.cos(ang) * w * 0.5, cy + math.sin(ang) * h * 0.5))
        path.moveTo(pts[0])
        for p in pts[1:]:
            path.lineTo(p)
        path.closeSubpath()

    elif shape_type == "hexagon":
        dx = w * 0.25
        path.moveTo(lf + dx, t)
        path.lineTo(ri - dx, t)
        path.lineTo(ri, cy)
        path.lineTo(ri - dx, b)
        path.lineTo(lf + dx, b)
        path.lineTo(lf, cy)
        path.closeSubpath()

    elif shape_type == "star":
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            scale = 0.5 if i % 2 == 0 else 0.21
            pts.append(QPointF(cx + math.cos(ang) * w * scale, cy + math.sin(ang) * h * scale))
        path.moveTo(pts[0])
        for p in pts[1:]:
            path.lineTo(p)
        path.closeSubpath()

    elif shape_type == "cloud":
        path.moveTo(lf + w * 0.22, t + h * 0.30)
        path.cubicTo(lf + w * 0.22, t + h * 0.04, lf + w * 0.48, t + h * 0.00, lf + w * 0.55, t + h * 0.20)
        path.cubicTo(lf + w * 0.68, t + h * 0.04, lf + w * 0.90, t + h * 0.16, lf + w * 0.85, t + h * 0.38)
        path.cubicTo(lf + w * 1.02, t + h * 0.45, lf + w * 1.02, t + h * 0.72, lf + w * 0.84, t + h * 0.78)
        path.cubicTo(lf + w * 0.85, t + h * 0.98, lf + w * 0.58, t + h * 1.02, lf + w * 0.48, t + h * 0.84)
        path.cubicTo(lf + w * 0.35, t + h * 1.02, lf + w * 0.12, t + h * 0.94, lf + w * 0.16, t + h * 0.76)
        path.cubicTo(lf - w * 0.02, t + h * 0.68, lf + w * 0.00, t + h * 0.36, lf + w * 0.22, t + h * 0.30)
        path.closeSubpath()

    elif shape_type == "check":
        path.moveTo(lf + w * 0.08, t + h * 0.52)
        path.lineTo(lf + w * 0.38, t + h * 0.86)
        path.lineTo(lf + w * 0.92, t + h * 0.14)

    elif shape_type == "cross":
        path.moveTo(lf + w * 0.10, t + h * 0.10)
        path.lineTo(ri - w * 0.10, b - h * 0.10)
        path.moveTo(ri - w * 0.10, t + h * 0.10)
        path.lineTo(lf + w * 0.10, b - h * 0.10)

    elif shape_type == "block_arrow_right":
        head_x = lf + w * 0.58
        sy1, sy2 = t + h * 0.26, b - h * 0.26
        path.moveTo(lf, sy1)
        path.lineTo(head_x, sy1)
        path.lineTo(head_x, t)
        path.lineTo(ri, cy)
        path.lineTo(head_x, b)
        path.lineTo(head_x, sy2)
        path.lineTo(lf, sy2)
        path.closeSubpath()

    elif shape_type == "block_arrow_left":
        head_x = lf + w * 0.42
        sy1, sy2 = t + h * 0.26, b - h * 0.26
        path.moveTo(ri, sy1)
        path.lineTo(head_x, sy1)
        path.lineTo(head_x, t)
        path.lineTo(lf, cy)
        path.lineTo(head_x, b)
        path.lineTo(head_x, sy2)
        path.lineTo(ri, sy2)
        path.closeSubpath()

    elif shape_type == "block_arrow_up":
        head_y = t + h * 0.42
        sx1, sx2 = lf + w * 0.26, ri - w * 0.26
        path.moveTo(sx1, b)
        path.lineTo(sx1, head_y)
        path.lineTo(lf, head_y)
        path.lineTo(cx, t)
        path.lineTo(ri, head_y)
        path.lineTo(sx2, head_y)
        path.lineTo(sx2, b)
        path.closeSubpath()

    elif shape_type == "block_arrow_down":
        head_y = t + h * 0.58
        sx1, sx2 = lf + w * 0.26, ri - w * 0.26
        path.moveTo(sx1, t)
        path.lineTo(sx1, head_y)
        path.lineTo(lf, head_y)
        path.lineTo(cx, b)
        path.lineTo(ri, head_y)
        path.lineTo(sx2, head_y)
        path.lineTo(sx2, t)
        path.closeSubpath()

    return path


def apply_light_theme(app):
    """OSがダークモードであってもアプリ全体を常に完全なライトモードに固定する"""
    app.setStyle("Fusion")
    app.setFont(QFont(DEFAULT_FONT_FAMILY, 9))

    # Qt 6.8以降ではカラースキームも明示的にLightへ固定
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme") and hasattr(Qt, "ColorScheme"):
        with contextlib.suppress(Exception):
            hints.setColorScheme(Qt.ColorScheme.Light)

    palette = QPalette()
    window_bg = QColor("#F3F5F8")
    base_bg = QColor("#FFFFFF")
    alt_bg = QColor("#EEF2F6")
    text_fg = QColor("#1B2430")
    disabled_fg = QColor("#9AA3AE")
    disabled_bg = QColor("#EBEEF2")
    highlight_bg = QColor("#005FB8")
    highlight_fg = QColor("#FFFFFF")
    button_bg = QColor("#FFFFFF")

    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.Window, window_bg)
        palette.setColor(group, QPalette.ColorRole.WindowText, text_fg)
        palette.setColor(group, QPalette.ColorRole.Base, base_bg)
        palette.setColor(group, QPalette.ColorRole.AlternateBase, alt_bg)
        palette.setColor(group, QPalette.ColorRole.ToolTipBase, QColor("#FFFFFF"))
        palette.setColor(group, QPalette.ColorRole.ToolTipText, text_fg)
        palette.setColor(group, QPalette.ColorRole.Text, text_fg)
        palette.setColor(group, QPalette.ColorRole.Button, button_bg)
        palette.setColor(group, QPalette.ColorRole.ButtonText, text_fg)
        palette.setColor(group, QPalette.ColorRole.BrightText, QColor("#CC0000"))
        palette.setColor(group, QPalette.ColorRole.Link, highlight_bg)
        palette.setColor(group, QPalette.ColorRole.Highlight, highlight_bg)
        palette.setColor(group, QPalette.ColorRole.HighlightedText, highlight_fg)
        if hasattr(QPalette.ColorRole, "PlaceholderText"):
            palette.setColor(group, QPalette.ColorRole.PlaceholderText, QColor("#8592A3"))

    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, window_bg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_fg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, disabled_bg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled_fg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, disabled_bg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_fg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, QColor("#B8D4F0"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))

    app.setPalette(palette)

    bg_main = "#F3F5F8"
    bg_toolbar = "#FFFFFF"
    bg_view = "#CBD4DF"
    text_main = "#1B2430"
    text_muted = "#5E6B7D"
    border_toolbar = "#D4DCE5"
    selection_bg = "#005FB8"
    selection_hover = "#004E98"
    selection_pressed = "#003F7D"
    selection_text = "#FFFFFF"
    hover_bg = "#E8F1FA"
    pressed_bg = "#D6E6F7"
    combo_bg = "#FFFFFF"
    dialog_bg = "#F3F5F8"

    style = f"""
    QMainWindow {{
        background-color: {bg_main};
        color: {text_main};
    }}
    QMenuBar {{
        background-color: {bg_toolbar};
        border-bottom: 1px solid {border_toolbar};
        font-size: 9.5pt;
        color: {text_main};
        padding: 1px 4px;
    }}
    QMenuBar::item {{
        background-color: transparent;
        padding: 5px 11px;
        border-radius: 4px;
        margin: 1px 1px;
    }}
    QMenuBar::item:selected {{
        background-color: {hover_bg};
        color: {selection_bg};
    }}
    QMenuBar::item:pressed {{
        background-color: {selection_bg};
        color: {selection_text};
    }}
    QMenu {{
        background-color: {bg_toolbar};
        color: {text_main};
        border: 1px solid #C6D1DE;
        border-radius: 6px;
        font-size: 9.5pt;
        padding: 5px 4px;
    }}
    QMenu::item {{
        padding: 6px 26px 6px 20px;
        border-radius: 4px;
        margin: 1px 2px;
    }}
    QMenu::item:selected {{
        background-color: {selection_bg};
        color: {selection_text};
    }}
    QMenu::item:disabled {{
        color: #A0A8B3;
        background-color: transparent;
    }}
    QMenu::separator {{
        height: 1px;
        background: #E4E9EF;
        margin: 4px 8px;
    }}
    QToolBar {{
        background-color: {bg_toolbar};
        border-bottom: 1px solid {border_toolbar};
        spacing: 2px;
        padding: 3px 5px;
    }}
    QToolBar::separator {{
        width: 1px;
        background-color: #DCE3EC;
        margin: 4px 4px;
    }}
    QToolButton {{
        color: {text_main};
        font-size: 9pt;
        border: 1px solid transparent;
        border-radius: 5px;
        padding: 3px 6px;
        min-height: 20px;
        background-color: transparent;
    }}
    QToolButton:hover {{
        background-color: {hover_bg};
        border: 1px solid #B5CCE5;
    }}
    QToolButton:pressed {{
        background-color: {pressed_bg};
        border: 1px solid #96BCE3;
    }}
    QToolButton:checked {{
        background-color: {selection_bg};
        border: 1px solid {selection_bg};
        color: {selection_text};
        font-weight: bold;
    }}
    QToolButton:checked:hover {{
        background-color: {selection_hover};
        border: 1px solid {selection_hover};
    }}
    QToolButton:disabled {{
        color: #A6B0BC;
        background-color: transparent;
        border: 1px solid transparent;
    }}
    QComboBox {{
        border: 1px solid {border_toolbar};
        border-radius: 5px;
        padding: 2px 6px;
        background-color: {combo_bg};
        color: {text_main};
        font-size: 9pt;
        min-height: 20px;
        min-width: 48px;
    }}
    QComboBox:hover {{
        border: 1px solid #8FB5DE;
        background-color: #FAFCFF;
    }}
    QComboBox:focus {{
        border: 1px solid {selection_bg};
    }}
    QComboBox QAbstractItemView {{
        background-color: {combo_bg};
        color: {text_main};
        selection-background-color: {selection_bg};
        selection-color: {selection_text};
        border: 1px solid #C6D1DE;
        border-radius: 4px;
        padding: 2px;
        outline: none;
    }}
    QToolBar QLabel {{
        color: #344356;
        font-weight: bold;
        padding-left: 3px;
        padding-right: 2px;
        font-size: 9pt;
    }}
    QGraphicsView {{
        background-color: {bg_view};
        border: none;
    }}
    QStatusBar {{
        background-color: {bg_toolbar};
        color: {text_main};
        border-top: 1px solid {border_toolbar};
        font-size: 9pt;
    }}
    QStatusBar::item {{
        border: none;
    }}
    QStatusBar QLabel {{
        color: {text_muted};
        padding: 2px 8px;
        font-size: 9pt;
    }}
    QDialog, QMessageBox, QInputDialog {{
        background-color: {dialog_bg};
        color: {text_main};
    }}
    QDialog QLabel, QMessageBox QLabel, QInputDialog QLabel {{
        color: {text_main};
        font-size: 9.5pt;
        font-weight: normal;
    }}
    QGroupBox {{
        background-color: {combo_bg};
        border: 1px solid {border_toolbar};
        border-radius: 6px;
        margin-top: 10px;
        padding: 12px 10px 10px 10px;
        font-size: 9.5pt;
        font-weight: bold;
        color: #163B65;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 10px;
        padding: 0 5px;
        background-color: {dialog_bg};
        border-radius: 3px;
    }}
    QLineEdit, QSpinBox, QTextEdit, QTextBrowser {{
        background-color: {combo_bg};
        color: {text_main};
        border: 1px solid {border_toolbar};
        border-radius: 5px;
        padding: 4px 7px;
        selection-background-color: {selection_bg};
        selection-color: {selection_text};
    }}
    QLineEdit:hover, QSpinBox:hover, QTextEdit:hover {{
        border: 1px solid #9EBAD9;
    }}
    QLineEdit:focus, QSpinBox:focus, QTextEdit:focus {{
        border: 1px solid {selection_bg};
    }}
    QPushButton {{
        background-color: {combo_bg};
        color: {text_main};
        border: 1px solid #C8D2DE;
        border-radius: 5px;
        padding: 6px 16px;
        min-width: 68px;
        font-size: 9.5pt;
    }}
    QPushButton:hover {{
        background-color: {hover_bg};
        color: {selection_bg};
        border: 1px solid #8FB5DE;
    }}
    QPushButton:pressed {{
        background-color: {pressed_bg};
        border: 1px solid {selection_bg};
    }}
    QPushButton:default {{
        background-color: {selection_bg};
        color: {selection_text};
        border: 1px solid {selection_bg};
        font-weight: bold;
    }}
    QPushButton:default:hover {{
        background-color: {selection_hover};
        border: 1px solid {selection_hover};
    }}
    QPushButton:default:pressed {{
        background-color: {selection_pressed};
        border: 1px solid {selection_pressed};
    }}
    QPushButton:disabled {{
        background-color: #EBEEF2;
        color: #9AA3AE;
        border: 1px solid #DCE1E8;
    }}
    QToolTip {{
        background-color: #FFFFFF;
        color: {text_main};
        border: 1px solid #BFCBD9;
        border-radius: 5px;
        padding: 5px 8px;
        font-size: 9pt;
    }}
    QTabWidget::pane {{
        border: 1px solid {border_toolbar};
        background-color: {combo_bg};
        border-radius: 4px;
        top: -1px;
    }}
    QTabBar {{
        background-color: #EDF1F6;
    }}
    QTabBar::tab {{
        background-color: #E5EBF2;
        color: #485668;
        border: 1px solid {border_toolbar};
        border-bottom: none;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        padding: 6px 13px;
        margin-right: 2px;
        margin-top: 2px;
        font-size: 9pt;
    }}
    QTabBar::tab:hover {{
        background-color: #EEF4FB;
        color: {text_main};
    }}
    QTabBar::tab:selected {{
        background-color: {combo_bg};
        color: {selection_bg};
        font-weight: bold;
        border-top: 2px solid {selection_bg};
        border-bottom: 1px solid {combo_bg};
        margin-top: 0px;
        padding-top: 7px;
    }}
    QCheckBox, QRadioButton {{
        color: {text_main};
        font-size: 9.5pt;
        spacing: 6px;
    }}
    QCheckBox:disabled, QRadioButton:disabled {{
        color: #9AA3AE;
    }}
    QScrollBar:vertical {{
        background: #EEF1F5;
        width: 11px;
        margin: 0px;
    }}
    QScrollBar::handle:vertical {{
        background: #BEC7D2;
        min-height: 28px;
        border-radius: 4px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #92A0B2;
    }}
    QScrollBar::handle:vertical:pressed {{
        background: #6F8299;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: #EEF1F5;
        height: 11px;
        margin: 0px;
    }}
    QScrollBar::handle:horizontal {{
        background: #BEC7D2;
        min-width: 28px;
        border-radius: 4px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: #92A0B2;
    }}
    QScrollBar::handle:horizontal:pressed {{
        background: #6F8299;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}
    """
    app.setStyleSheet(style)


class CustomGraphicsView(QGraphicsView):
    """拡大縮小、横スクロール、パン移動、ドラッグ＆ドロップに対応したカスタムQGraphicsView"""
    zoomChanged = pyqtSignal(float)
    fileDropped = pyqtSignal(str, bool)  # (path, insert_as_annotation)
    filesDropped = pyqtSignal(list, bool)  # (paths, insert_as_annotation)
    pageWheelRequested = pyqtSignal(int)  # (-1: 前ページ, +1: 次ページ)

    MIN_ZOOM = 0.05
    MAX_ZOOM = 20.0

    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setRubberBandSelectionMode(Qt.ItemSelectionMode.IntersectsItemShape)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

        self._panning = False
        self._space_pressed = False
        self._pan_start_pos = None
        self._saved_drag_mode = QGraphicsView.DragMode.NoDrag
        self._saved_cursor = Qt.CursorShape.ArrowCursor
        self._wheel_nav_mode = "none"  # none / edge / alt / always
        self._has_multi_pages = False
        self._last_page_wheel_time = 0.0

    def set_page_wheel_config(self, mode, has_multi_pages):
        self._wheel_nav_mode = mode if mode in ("none", "continuous", "edge", "alt", "always") else "none"
        self._has_multi_pages = bool(has_multi_pages)

    def current_zoom(self):
        t = self.transform()
        return max(1e-6, math.hypot(t.m11(), t.m12()))

    def zoom_by(self, factor):
        cur = self.current_zoom()
        target = max(self.MIN_ZOOM, min(self.MAX_ZOOM, cur * factor))
        actual = target / cur
        if abs(actual - 1.0) > 1e-6:
            self.scale(actual, actual)
            self.zoomChanged.emit(self.current_zoom())

    def reset_zoom(self):
        self.resetTransform()
        self.zoomChanged.emit(self.current_zoom())

    def fit_scene_in_view(self):
        if self.scene() and not self.scene().sceneRect().isEmpty():
            self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self.zoomChanged.emit(self.current_zoom())

    def wheelEvent(self, event):
        modifiers = event.modifiers()

        # Ctrl + 上下スクロール = カーソル中心で拡大・縮小
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            angle = event.angleDelta().y()
            if angle != 0:
                factor = 1.25 if angle > 0 else 0.8
                self.zoom_by(factor)
            event.accept()

        # Shift + 上下スクロール = 横スクロール
        elif modifiers & Qt.KeyboardModifier.ShiftModifier:
            angle = event.angleDelta().y()
            h_bar = self.horizontalScrollBar()
            if h_bar:
                h_bar.setValue(h_bar.value() - angle)
            event.accept()

        # Alt + ホイール、または常時ホイールモードでのページ移動
        elif self._has_multi_pages and (
            (self._wheel_nav_mode == "alt" and (modifiers & Qt.KeyboardModifier.AltModifier))
            or self._wheel_nav_mode == "always"
        ):
            angle = event.angleDelta().y()
            if angle != 0:
                now = time.monotonic()
                if now - self._last_page_wheel_time >= 0.18:
                    self._last_page_wheel_time = now
                    self.pageWheelRequested.emit(-1 if angle > 0 else 1)
            event.accept()

        # スクロール端到達時のホイールで自動ページ移動
        elif self._has_multi_pages and self._wheel_nav_mode == "edge":
            angle = event.angleDelta().y()
            v_bar = self.verticalScrollBar()
            at_top = (v_bar is None) or (v_bar.maximum() <= v_bar.minimum()) or (v_bar.value() <= v_bar.minimum())
            at_bottom = (v_bar is None) or (v_bar.maximum() <= v_bar.minimum()) or (v_bar.value() >= v_bar.maximum())
            if angle > 0 and at_top:
                now = time.monotonic()
                if now - self._last_page_wheel_time >= 0.22:
                    self._last_page_wheel_time = now
                    self.pageWheelRequested.emit(-1)
                event.accept()
            elif angle < 0 and at_bottom:
                now = time.monotonic()
                if now - self._last_page_wheel_time >= 0.22:
                    self._last_page_wheel_time = now
                    self.pageWheelRequested.emit(1)
                event.accept()
            else:
                super().wheelEvent(event)

        else:
            super().wheelEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat() and not self._space_pressed:
            self._space_pressed = True
            self._saved_cursor = self.viewport().cursor().shape()
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat() and self._space_pressed:
            self._space_pressed = False
            if not self._panning:
                self.viewport().setCursor(self._saved_cursor)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        if self._space_pressed or self._panning:
            self._space_pressed = False
            self._panning = False
            self._pan_start_pos = None
            self.setDragMode(self._saved_drag_mode)
            self.viewport().setCursor(self._saved_cursor)
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        # 中ボタンまたは Space + 左ボタンでパン移動
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_pressed
        ):
            self._panning = True
            self._pan_start_pos = event.position()
            self._saved_drag_mode = self.dragMode()
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._panning and self._pan_start_pos is not None:
            delta = event.position() - self._pan_start_pos
            self._pan_start_pos = event.position()
            h_bar = self.horizontalScrollBar()
            v_bar = self.verticalScrollBar()
            if h_bar:
                h_bar.setValue(int(h_bar.value() - delta.x()))
            if v_bar:
                v_bar.setValue(int(v_bar.value() - delta.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._panning and (
            event.button() == Qt.MouseButton.MiddleButton
            or event.button() == Qt.MouseButton.LeftButton
        ):
            self._panning = False
            self._pan_start_pos = None
            self.setDragMode(self._saved_drag_mode)
            if self._space_pressed:
                self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.viewport().setCursor(self._saved_cursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    ext = os.path.splitext(url.toLocalFile())[1].lower()
                    if ext in SUPPORTED_OPEN_EXTS:
                        event.acceptProposedAction()
                        return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            insert_mode = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            matched_paths = []
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    path = url.toLocalFile()
                    ext = os.path.splitext(path)[1].lower()
                    if ext in SUPPORTED_OPEN_EXTS:
                        matched_paths.append(path)
            if matched_paths:
                self.filesDropped.emit(matched_paths, insert_mode)
                event.acceptProposedAction()
                return
        super().dropEvent(event)


class CustomLineItem(QGraphicsLineItem):
    """線を描画し、当たり判定（ドラッグ範囲）をキャッシュ付きで広げたカスタムアイテム"""
    def __init__(self, line, pen):
        super().__init__(line)
        self._cached_shape = None
        self.setPen(pen)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def setLine(self, *args):
        self._cached_shape = None
        super().setLine(*args)

    def setPen(self, pen):
        self._cached_shape = None
        super().setPen(pen)

    def shape(self):
        if self._cached_shape is None:
            path = QPainterPath()
            path.moveTo(self.line().p1())
            path.lineTo(self.line().p2())
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self.pen().widthF() + 12.0, 22.0))
            self._cached_shape = stroker.createStroke(path)
        return self._cached_shape


class ArrowItem(CustomLineItem):
    """矢印（片矢印・両矢印）を描画するカスタムアイテム"""
    def __init__(self, line, pen, double_ended=False):
        self._double_ended = bool(double_ended)
        self._cached_head_polys = None
        self._cached_head_pen = None
        super().__init__(line, pen)

    def setLine(self, *args):
        self._cached_head_polys = None
        super().setLine(*args)

    def setPen(self, pen):
        self._cached_head_polys = None
        self._cached_head_pen = None
        super().setPen(pen)

    def is_double_ended(self):
        return self._double_ended

    def set_double_ended(self, value):
        self.prepareGeometryChange()
        self._double_ended = bool(value)
        self._cached_shape = None
        self._cached_head_polys = None
        self.update()

    def _arrow_size(self):
        return max(12.0, self.pen().widthF() * 3.5)

    def _arrow_head_points(self, tip, from_pt):
        dx = tip.x() - from_pt.x()
        dy = tip.y() - from_pt.y()
        angle = math.atan2(-dy, dx)
        arrow_size = self._arrow_size()
        p1 = tip - QPointF(math.sin(angle + math.pi / 3.0) * arrow_size,
                           math.cos(angle + math.pi / 3.0) * arrow_size)
        p2 = tip - QPointF(math.sin(angle + math.pi - math.pi / 3.0) * arrow_size,
                           math.cos(angle + math.pi - math.pi / 3.0) * arrow_size)
        return p1, p2

    def _head_polygons(self):
        if self._cached_head_polys is None:
            line = self.line()
            if line.length() == 0:
                self._cached_head_polys = ()
            else:
                p1, p2 = self._arrow_head_points(line.p2(), line.p1())
                polys = [QPolygonF([p1, line.p2(), p2])]
                if self._double_ended:
                    q1, q2 = self._arrow_head_points(line.p1(), line.p2())
                    polys.append(QPolygonF([q1, line.p1(), q2]))
                self._cached_head_polys = tuple(polys)
        return self._cached_head_polys

    def boundingRect(self):
        extra = self._arrow_size() + self.pen().widthF() + 4.0
        return super().boundingRect().adjusted(-extra, -extra, extra, extra)

    def shape(self):
        if self._cached_shape is None:
            line = self.line()
            path = QPainterPath()
            path.moveTo(line.p1())
            path.lineTo(line.p2())
            if line.length() > 0:
                p1, p2 = self._arrow_head_points(line.p2(), line.p1())
                path.moveTo(p1)
                path.lineTo(line.p2())
                path.lineTo(p2)
                if self._double_ended:
                    q1, q2 = self._arrow_head_points(line.p1(), line.p2())
                    path.moveTo(q1)
                    path.lineTo(line.p1())
                    path.lineTo(q2)
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self.pen().widthF() + 12.0, 22.0))
            self._cached_shape = stroker.createStroke(path)
        return self._cached_shape

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        polys = self._head_polygons()
        if not polys:
            return
        if self._cached_head_pen is None:
            hp = QPen(self.pen())
            hp.setStyle(Qt.PenStyle.SolidLine)
            self._cached_head_pen = hp
        painter.setPen(self._cached_head_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for poly in polys:
            painter.drawPolyline(poly)


class CustomPathItem(QGraphicsPathItem):
    """フリーハンド・マーカーを描画し、当たり判定をキャッシュ付きで広げたカスタムアイテム"""
    def __init__(self, path, pen):
        super().__init__(path)
        self._cached_shape = None
        self.setPen(pen)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def setPath(self, path):
        self._cached_shape = None
        super().setPath(path)

    def setPen(self, pen):
        self._cached_shape = None
        super().setPen(pen)

    def setBrush(self, brush):
        self._cached_shape = None
        super().setBrush(brush)

    def shape(self):
        if self._cached_shape is None:
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self.pen().widthF() + 12.0, 22.0))
            stroke = stroker.createStroke(self.path())
            if self.brush().style() != Qt.BrushStyle.NoBrush:
                stroke = stroke.united(self.path())
            self._cached_shape = stroke
        return self._cached_shape


class CustomRectItem(QGraphicsRectItem):
    """四角・角丸四角を描画し、当たり判定をキャッシュ・塗りつぶし対応したカスタムアイテム"""
    def __init__(self, rect, pen, corner_radius=0.0):
        super().__init__(rect)
        self._corner_radius = float(corner_radius)
        self._cached_shape = None
        self.setPen(pen)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def corner_radius(self):
        return self._corner_radius

    def setCornerRadius(self, radius):
        self._corner_radius = max(0.0, float(radius))
        self._cached_shape = None
        self.update()

    def setRect(self, *args):
        self._cached_shape = None
        super().setRect(*args)

    def setPen(self, pen):
        self._cached_shape = None
        super().setPen(pen)

    def setBrush(self, brush):
        self._cached_shape = None
        super().setBrush(brush)

    def _effective_radius(self):
        r = self.rect()
        return min(self._corner_radius, r.width() * 0.5, r.height() * 0.5)

    def paint(self, painter, option, widget=None):
        if self._corner_radius > 0.0:
            painter.setPen(self.pen())
            painter.setBrush(self.brush())
            rad = self._effective_radius()
            painter.drawRoundedRect(self.rect(), rad, rad)
            if self.isSelected():
                sel_pen = QPen(QColor(0, 95, 184), 0, Qt.PenStyle.DashLine)
                painter.setPen(sel_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(self.rect())
        else:
            super().paint(painter, option, widget)

    def shape(self):
        if self._cached_shape is None:
            path = QPainterPath()
            if self._corner_radius > 0.0:
                rad = self._effective_radius()
                path.addRoundedRect(self.rect(), rad, rad)
            else:
                path.addRect(self.rect())
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self.pen().widthF() + 12.0, 22.0))
            stroke = stroker.createStroke(path)
            if self.brush().style() != Qt.BrushStyle.NoBrush:
                stroke = stroke.united(path)
            self._cached_shape = stroke
        return self._cached_shape


class CustomEllipseItem(QGraphicsEllipseItem):
    """楕円/丸を描画し、当たり判定をキャッシュ・塗りつぶし対応したカスタムアイテム"""
    def __init__(self, rect, pen):
        super().__init__(rect)
        self._cached_shape = None
        self.setPen(pen)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def setRect(self, *args):
        self._cached_shape = None
        super().setRect(*args)

    def setPen(self, pen):
        self._cached_shape = None
        super().setPen(pen)

    def setBrush(self, brush):
        self._cached_shape = None
        super().setBrush(brush)

    def shape(self):
        if self._cached_shape is None:
            path = QPainterPath()
            path.addEllipse(self.rect())
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self.pen().widthF() + 12.0, 22.0))
            stroke = stroker.createStroke(path)
            if self.brush().style() != Qt.BrushStyle.NoBrush:
                stroke = stroke.united(path)
            self._cached_shape = stroke
        return self._cached_shape


class CustomPolygonItem(QGraphicsPolygonItem):
    """多角形（三角）を描画し、当たり判定をキャッシュ・塗りつぶし対応したカスタムアイテム"""
    def __init__(self, polygon, pen):
        super().__init__(polygon)
        self._cached_shape = None
        self.setPen(pen)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def setPolygon(self, polygon):
        self._cached_shape = None
        super().setPolygon(polygon)

    def setPen(self, pen):
        self._cached_shape = None
        super().setPen(pen)

    def setBrush(self, brush):
        self._cached_shape = None
        super().setBrush(brush)

    def shape(self):
        if self._cached_shape is None:
            path = QPainterPath()
            path.addPolygon(self.polygon())
            path.closeSubpath()
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self.pen().widthF() + 12.0, 22.0))
            stroke = stroker.createStroke(path)
            if self.brush().style() != Qt.BrushStyle.NoBrush:
                stroke = stroke.united(path)
            self._cached_shape = stroke
        return self._cached_shape


class CustomTextItem(QGraphicsTextItem):
    """背景色や枠線を設定でき、ダブルクリックで即編集できるカスタムテキストアイテム"""
    def __init__(self, text):
        super().__init__(text)
        self._bg_brush = QBrush(Qt.BrushStyle.NoBrush)
        self._border_pen = QPen(Qt.PenStyle.NoPen)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def brush(self):
        return self._bg_brush

    def setBrush(self, brush):
        self._bg_brush = brush
        self.update()

    def pen(self):
        return self._border_pen

    def setPen(self, pen):
        self.prepareGeometryChange()
        self._border_pen = pen
        self.update()

    def paint(self, painter, option, widget):
        if self._bg_brush.style() != Qt.BrushStyle.NoBrush or self._border_pen.style() != Qt.PenStyle.NoPen:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setBrush(self._bg_brush)
            painter.setPen(self._border_pen)
            painter.drawRoundedRect(self.boundingRect(), 4.0, 4.0)
            painter.restore()
        super().paint(painter, option, widget)

    def mouseDoubleClickEvent(self, event):
        scene = self.scene()
        if scene and hasattr(scene, "edit_text_item") and scene.current_tool == "select":
            scene.edit_text_item(self)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class CustomPixmapItem(QGraphicsItem):
    """注釈として挿入された画像・モザイク・ぼかしパッチアイテム（枠線・ドロップシャドウ対応）"""
    _SHADOW_LAYERS = (
        (4.0, 6.0, 3.0, QBrush(QColor(15, 23, 42, 16))),
        (3.0, 4.5, 1.5, QBrush(QColor(15, 23, 42, 24))),
        (1.5, 2.5, 0.5, QBrush(QColor(15, 23, 42, 34))),
    )
    _BORDER_PEN = QPen(QColor("#94A3B8"), 1.5)
    _SELECT_PEN = QPen(QColor(0, 95, 184), 0, Qt.PenStyle.DashLine)

    def __init__(self, pixmap, rect, parent=None, has_border=False, has_shadow=False):
        super().__init__(parent)
        self.original_pixmap = pixmap
        self._rect = rect
        self._has_border = bool(has_border)
        self._has_shadow = bool(has_shadow)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def has_border(self):
        return self._has_border

    def setHasBorder(self, value):
        self.prepareGeometryChange()
        self._has_border = bool(value)
        self.update()

    def has_shadow(self):
        return self._has_shadow

    def setHasShadow(self, value):
        self.prepareGeometryChange()
        self._has_shadow = bool(value)
        self.update()

    def boundingRect(self):
        if self._has_shadow or self._has_border:
            return self._rect.adjusted(-8.0, -8.0, 14.0, 14.0)
        return self._rect

    def setRect(self, rect):
        self.prepareGeometryChange()
        self._rect = rect
        self.update()

    def rect(self):
        return self._rect

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self._has_shadow:
            painter.setPen(Qt.PenStyle.NoPen)
            for offset_x, offset_y, grow, shadow_brush in self._SHADOW_LAYERS:
                sr = self._rect.adjusted(-grow + offset_x, -grow + offset_y, grow + offset_x, grow + offset_y)
                painter.setBrush(shadow_brush)
                painter.drawRoundedRect(sr, 3.0, 3.0)

        painter.drawPixmap(self._rect, self.original_pixmap, QRectF(self.original_pixmap.rect()))

        if self._has_border:
            painter.setPen(self._BORDER_PEN)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._rect)

        if self.isSelected():
            painter.setPen(self._SELECT_PEN)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._rect)
        painter.restore()

    def shape(self):
        path = QPainterPath()
        path.addRect(self._rect)
        return path


class NumberStampItem(QGraphicsItem):
    """手順書や資料レビューに便利な連番丸数字スタンプアイテム"""
    _SELECT_PEN = QPen(QColor(0, 95, 184), 0, Qt.PenStyle.DashLine)

    def __init__(self, number, radius=20.0, bg_color=None, text_color=None, parent=None):
        super().__init__(parent)
        self.number = int(number)
        self._radius = max(8.0, float(radius))
        self._bg_color = QColor(bg_color) if bg_color is not None else QColor("#E53935")
        self._text_color = QColor(text_color) if text_color is not None else QColor("#FFFFFF")
        self._cached_shape = None
        self._cached_font = None
        self._cached_border_pen = QPen(QColor("#FFFFFF"), max(1.5, self._radius * 0.12))
        self._cached_bg_brush = QBrush(self._bg_color)
        self._cached_text_pen = QPen(self._text_color)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def radius(self):
        return self._radius

    def setRadius(self, radius):
        self.prepareGeometryChange()
        self._radius = max(8.0, float(radius))
        self._cached_shape = None
        self._cached_font = None
        self._cached_border_pen = QPen(QColor("#FFFFFF"), max(1.5, self._radius * 0.12))
        self.update()

    def bg_color(self):
        return self._bg_color

    def setBgColor(self, color):
        self._bg_color = QColor(color)
        self._cached_bg_brush = QBrush(self._bg_color)
        self.update()

    def text_color(self):
        return self._text_color

    def setTextColor(self, color):
        self._text_color = QColor(color)
        self._cached_text_pen = QPen(self._text_color)
        self.update()

    def setNumber(self, number):
        self.number = int(number)
        self._cached_font = None
        self.update()

    def boundingRect(self):
        pad = 3.0
        r = self._radius + pad
        return QRectF(-r, -r, r * 2.0, r * 2.0)

    def shape(self):
        if self._cached_shape is None:
            path = QPainterPath()
            r = self._radius + 4.0
            path.addEllipse(QRectF(-r, -r, r * 2.0, r * 2.0))
            self._cached_shape = path
        return self._cached_shape

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        circle_rect = QRectF(-self._radius, -self._radius, self._radius * 2.0, self._radius * 2.0)

        painter.setPen(self._cached_border_pen)
        painter.setBrush(self._cached_bg_brush)
        painter.drawEllipse(circle_rect)

        label = str(self.number)
        if self._cached_font is None:
            font = QFont(DEFAULT_FONT_FAMILY)
            font.setBold(True)
            scale_factor = 0.95 if len(label) <= 1 else (0.78 if len(label) == 2 else 0.62)
            font.setPixelSize(max(8, int(self._radius * scale_factor * 1.15)))
            self._cached_font = font
        painter.setFont(self._cached_font)
        painter.setPen(self._cached_text_pen)
        painter.drawText(circle_rect, Qt.AlignmentFlag.AlignCenter, label)

        if self.isSelected():
            painter.setPen(self._SELECT_PEN)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(circle_rect)
        painter.restore()

    def mouseDoubleClickEvent(self, event):
        scene = self.scene()
        if scene and hasattr(scene, "edit_stamp_number") and scene.current_tool == "select":
            scene.edit_stamp_number(self)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class CalloutItem(QGraphicsItem):
    """矢印しっぽ付きの吹き出し（コールアウト）注釈アイテム"""
    _SELECT_PEN = QPen(QColor(0, 95, 184), 0, Qt.PenStyle.DashLine)

    def __init__(self, box_rect, tip_point, text, font, text_color, pen, brush, parent=None, manual_box_size=False):
        super().__init__(parent)
        self._box_rect = QRectF(box_rect).normalized()
        self._tip_point = QPointF(tip_point)
        self._text = str(text)
        self._font = QFont(font)
        self._text_color = QColor(text_color)
        self._text_pen = QPen(self._text_color)
        self._pen = QPen(pen)
        self._brush = QBrush(brush)
        self._manual_box_size = bool(manual_box_size)
        self._cached_outline = None
        self._cached_shape = None
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def _invalidate_cache(self):
        self._cached_outline = None
        self._cached_shape = None

    def is_manual_box_size(self):
        return self._manual_box_size

    def setManualBoxSize(self, value):
        self._manual_box_size = bool(value)

    def box_rect(self):
        return QRectF(self._box_rect)

    def setBoxRect(self, rect):
        self.prepareGeometryChange()
        r = QRectF(rect).normalized()
        if r.width() < 36.0:
            r.setWidth(36.0)
        if r.height() < 28.0:
            r.setHeight(28.0)
        self._box_rect = r
        self._invalidate_cache()
        self.update()

    def tip_point(self):
        return QPointF(self._tip_point)

    def setTipPoint(self, pt):
        self.prepareGeometryChange()
        self._tip_point = QPointF(pt)
        self._invalidate_cache()
        self.update()

    def text(self):
        return self._text

    def setText(self, text):
        self._text = str(text)
        self.update()

    def font(self):
        return QFont(self._font)

    def setFont(self, font):
        self._font = QFont(font)
        self.update()

    def defaultTextColor(self):
        return QColor(self._text_color)

    def setDefaultTextColor(self, color):
        self._text_color = QColor(color)
        self._text_pen = QPen(self._text_color)
        self.update()

    def pen(self):
        return QPen(self._pen)

    def setPen(self, pen):
        self.prepareGeometryChange()
        self._pen = QPen(pen)
        self._invalidate_cache()
        self.update()

    def brush(self):
        return QBrush(self._brush)

    def setBrush(self, brush):
        self._brush = QBrush(brush)
        self.update()

    def fit_box_to_text(self):
        """文字量に合わせて吹き出し枠をちょうど良いサイズへ調整する"""
        self._manual_box_size = False
        fm = QFontMetricsF(self._font)
        pad_x = 18.0
        pad_y = 12.0
        max_w = 420.0
        bound = fm.boundingRect(
            QRectF(0, 0, max_w, 2000.0),
            int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap),
            self._text or " ",
        )
        new_w = max(80.0, min(max_w + pad_x * 2.0, bound.width() + pad_x * 2.0 + 10.0))
        new_h = max(42.0, bound.height() + pad_y * 2.0 + 6.0)
        c = self._box_rect.center()
        self.setBoxRect(QRectF(c.x() - new_w * 0.5, c.y() - new_h * 0.5, new_w, new_h))

    def _outline_path(self):
        if self._cached_outline is None:
            r = self._box_rect
            rad = min(10.0, r.width() * 0.25, r.height() * 0.25)
            box_path = QPainterPath()
            box_path.addRoundedRect(r, rad, rad)
            if not r.contains(self._tip_point):
                center = r.center()
                dx = self._tip_point.x() - center.x()
                dy = self._tip_point.y() - center.y()
                dist = math.hypot(dx, dy)
                if dist > 1e-3:
                    nx = -dy / dist
                    ny = dx / dist
                    hw = min(14.0, max(6.0, min(r.width(), r.height()) * 0.22))
                    b1 = QPointF(center.x() + nx * hw, center.y() + ny * hw)
                    b2 = QPointF(center.x() - nx * hw, center.y() - ny * hw)
                    tail = QPainterPath()
                    tail.moveTo(b1)
                    tail.lineTo(self._tip_point)
                    tail.lineTo(b2)
                    tail.closeSubpath()
                    box_path = box_path.united(tail).simplified()
            self._cached_outline = box_path
        return self._cached_outline

    def boundingRect(self):
        pad = max(4.0, self._pen.widthF() + 4.0)
        return self._outline_path().boundingRect().adjusted(-pad, -pad, pad, pad)

    def shape(self):
        if self._cached_shape is None:
            outline = self._outline_path()
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self._pen.widthF() + 10.0, 18.0))
            self._cached_shape = stroker.createStroke(outline).united(outline)
        return self._cached_shape

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        outline = self._outline_path()
        painter.setPen(self._pen)
        painter.setBrush(self._brush)
        painter.drawPath(outline)

        if self._text:
            text_rect = self._box_rect.adjusted(10.0, 6.0, -10.0, -6.0)
            painter.setFont(self._font)
            painter.setPen(self._text_pen)
            painter.drawText(
                text_rect,
                int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                self._text,
            )

        if self.isSelected():
            painter.setPen(self._SELECT_PEN)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._box_rect)
        painter.restore()

    def mouseDoubleClickEvent(self, event):
        scene = self.scene()
        if scene and hasattr(scene, "edit_callout_item") and scene.current_tool == "select":
            scene.edit_callout_item(self)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class SpotlightItem(QGraphicsItem):
    """指定範囲だけ明るく際立たせ周囲を暗くして注目箇所を一目で伝えるアイテム"""
    _SELECT_PEN = QPen(QColor(0, 150, 255), 0, Qt.PenStyle.DashLine)

    def __init__(self, rect, pen, dim_alpha=115, corner_radius=8.0, parent=None):
        super().__init__(parent)
        self._rect = QRectF(rect).normalized()
        self._pen = QPen(pen)
        self._dim_alpha = max(30, min(220, int(dim_alpha)))
        self._dim_brush = QBrush(QColor(0, 0, 0, self._dim_alpha))
        self._corner_radius = max(0.0, float(corner_radius))
        self._cached_shape = None
        self._cached_dim_key = None
        self._cached_dim_path = None
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )

    def rect(self):
        return QRectF(self._rect)

    def setRect(self, rect):
        self.prepareGeometryChange()
        self._rect = QRectF(rect).normalized()
        self._cached_shape = None
        self._cached_dim_key = None
        self.update()

    def pen(self):
        return QPen(self._pen)

    def setPen(self, pen):
        self.prepareGeometryChange()
        self._pen = QPen(pen)
        self._cached_shape = None
        self.update()

    def dim_alpha(self):
        return self._dim_alpha

    def setDimAlpha(self, alpha):
        self._dim_alpha = max(30, min(220, int(alpha)))
        self._dim_brush = QBrush(QColor(0, 0, 0, self._dim_alpha))
        self.update()

    def corner_radius(self):
        return self._corner_radius

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            self.prepareGeometryChange()
            self._cached_dim_key = None
        return super().itemChange(change, value)

    def _effective_radius(self):
        return min(self._corner_radius, self._rect.width() * 0.5, self._rect.height() * 0.5)

    def _spotlight_cover_rect(self):
        sc = self.scene()
        if sc is None:
            return QRectF()
        if hasattr(sc, "is_continuous_mode") and sc.is_continuous_mode():
            center_scene = self.mapToScene(self._rect.center())
            return self.mapRectFromScene(sc.page_rect_for_point(center_scene))
        if not sc.sceneRect().isEmpty():
            return self.mapRectFromScene(sc.sceneRect())
        return QRectF()

    def boundingRect(self):
        pad = max(6.0, self._pen.widthF() + 4.0)
        base = self._rect
        cover = self._spotlight_cover_rect()
        if not cover.isEmpty():
            base = base.united(cover)
        return base.adjusted(-pad, -pad, pad, pad)

    def shape(self):
        if self._cached_shape is None:
            path = QPainterPath()
            rad = self._effective_radius()
            if rad > 0.0:
                path.addRoundedRect(self._rect, rad, rad)
            else:
                path.addRect(self._rect)
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self._pen.widthF() + 14.0, 24.0))
            self._cached_shape = stroker.createStroke(path)
        return self._cached_shape

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rad = self._effective_radius()

        cover = self._spotlight_cover_rect()
        if not cover.isEmpty():
            dim_key = (
                cover.x(), cover.y(), cover.width(), cover.height(),
                self._rect.x(), self._rect.y(), self._rect.width(), self._rect.height(),
                rad,
            )
            if dim_key != self._cached_dim_key or self._cached_dim_path is None:
                dim_path = QPainterPath()
                dim_path.setFillRule(Qt.FillRule.OddEvenFill)
                dim_path.addRect(cover)
                if rad > 0.0:
                    dim_path.addRoundedRect(self._rect, rad, rad)
                else:
                    dim_path.addRect(self._rect)
                self._cached_dim_key = dim_key
                self._cached_dim_path = dim_path
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._dim_brush)
            painter.drawPath(self._cached_dim_path)

        painter.setPen(self._pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if rad > 0.0:
            painter.drawRoundedRect(self._rect, rad, rad)
        else:
            painter.drawRect(self._rect)

        if self.isSelected():
            painter.setPen(self._SELECT_PEN)
            painter.drawRect(self._rect)
        painter.restore()


class CurvedArrowItem(QGraphicsItem):
    """障害物を避けて視線を誘導できるカーブ矢印・折れ線(L字/クランク)矢印アイテム"""
    _SELECT_PEN = QPen(QColor(0, 95, 184), 0, Qt.PenStyle.DashLine)

    def __init__(self, p1, p2, ctrl=None, pen=None, elbow=False, double_ended=False, parent=None):
        super().__init__(parent)
        self._p1 = QPointF(p1)
        self._p2 = QPointF(p2)
        self._elbow = bool(elbow)
        self._double_ended = bool(double_ended)
        self._pen = QPen(pen) if pen is not None else QPen(QColor("#E53935"), 3)
        self._pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self._pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        self._ctrl = QPointF(ctrl) if ctrl is not None else self.default_ctrl(self._p1, self._p2, self._elbow)
        self._cached_path = None
        self._cached_shape = None
        self._cached_head_polys = None
        self._cached_head_pen = None
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    @staticmethod
    def default_ctrl(p1, p2, elbow=False):
        dx = p2.x() - p1.x()
        dy = p2.y() - p1.y()
        if elbow:
            if abs(dx) >= abs(dy):
                return QPointF(p2.x(), (p1.y() + p2.y()) * 0.5)
            return QPointF((p1.x() + p2.x()) * 0.5, p2.y())
        dist = math.hypot(dx, dy)
        mx = (p1.x() + p2.x()) * 0.5
        my = (p1.y() + p2.y()) * 0.5
        if dist < 1e-3:
            return QPointF(mx, my)
        # 初期描画でも曲線だと一目で分かる緩やかなアーチを付与
        nx = -dy / dist
        ny = dx / dist
        if ny > 0:
            nx, ny = -nx, -ny
        offset = min(90.0, max(18.0, dist * 0.24))
        return QPointF(mx + nx * offset, my + ny * offset)

    def _invalidate(self):
        self._cached_path = None
        self._cached_shape = None
        self._cached_head_polys = None
        self._cached_head_pen = None

    def p1(self):
        return QPointF(self._p1)

    def setP1(self, pt):
        self.prepareGeometryChange()
        self._p1 = QPointF(pt)
        self._invalidate()
        self.update()

    def p2(self):
        return QPointF(self._p2)

    def setP2(self, pt):
        self.prepareGeometryChange()
        self._p2 = QPointF(pt)
        self._invalidate()
        self.update()

    def ctrl(self):
        return QPointF(self._ctrl)

    def setCtrl(self, pt):
        self.prepareGeometryChange()
        self._ctrl = QPointF(pt)
        self._invalidate()
        self.update()

    def setEndpoints(self, p1, p2, reset_ctrl=False):
        self.prepareGeometryChange()
        self._p1 = QPointF(p1)
        self._p2 = QPointF(p2)
        if reset_ctrl:
            self._ctrl = self.default_ctrl(self._p1, self._p2, self._elbow)
        self._invalidate()
        self.update()

    def is_elbow(self):
        return self._elbow

    def set_elbow(self, value):
        new_val = bool(value)
        if new_val != self._elbow:
            self.prepareGeometryChange()
            self._elbow = new_val
            self._ctrl = self.default_ctrl(self._p1, self._p2, self._elbow)
            self._invalidate()
            self.update()

    def is_double_ended(self):
        return self._double_ended

    def set_double_ended(self, value):
        self.prepareGeometryChange()
        self._double_ended = bool(value)
        self._invalidate()
        self.update()

    def pen(self):
        return QPen(self._pen)

    def setPen(self, pen):
        self.prepareGeometryChange()
        self._pen = QPen(pen)
        self._pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self._pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        self._invalidate()
        self.update()

    def _elbow_mode_is_vertical_mid(self):
        """折れ線の中間セグメントが縦方向か横方向かを制御点位置から判定する"""
        min_x, max_x = min(self._p1.x(), self._p2.x()), max(self._p1.x(), self._p2.x())
        min_y, max_y = min(self._p1.y(), self._p2.y()), max(self._p1.y(), self._p2.y())
        dx = abs(self._p2.x() - self._p1.x())
        dy = abs(self._p2.y() - self._p1.y())
        if dx >= dy:
            return not (self._ctrl.y() < min_y - 16.0 or self._ctrl.y() > max_y + 16.0)
        return self._ctrl.x() < min_x - 16.0 or self._ctrl.x() > max_x + 16.0

    def _elbow_points(self):
        if self._elbow_mode_is_vertical_mid():
            raw = [
                self._p1,
                QPointF(self._ctrl.x(), self._p1.y()),
                QPointF(self._ctrl.x(), self._p2.y()),
                self._p2,
            ]
        else:
            raw = [
                self._p1,
                QPointF(self._p1.x(), self._ctrl.y()),
                QPointF(self._p2.x(), self._ctrl.y()),
                self._p2,
            ]
        pts = [raw[0]]
        for pt in raw[1:]:
            if math.hypot(pt.x() - pts[-1].x(), pt.y() - pts[-1].y()) > 0.5:
                pts.append(pt)
        if len(pts) == 1:
            pts.append(QPointF(self._p2))
        return pts

    def handle_point(self):
        """オレンジ制御ハンドルを描画する線上の代表点を返す"""
        if self._elbow:
            if self._elbow_mode_is_vertical_mid():
                return QPointF(self._ctrl.x(), (self._p1.y() + self._p2.y()) * 0.5)
            return QPointF((self._p1.x() + self._p2.x()) * 0.5, self._ctrl.y())
        # 2次ベジェ曲線の t=0.5 上の点
        return QPointF(
            0.25 * self._p1.x() + 0.5 * self._ctrl.x() + 0.25 * self._p2.x(),
            0.25 * self._p1.y() + 0.5 * self._ctrl.y() + 0.25 * self._p2.y(),
        )

    def set_handle_point(self, pt):
        """マウスドラッグ位置を曲線の頂点（または折れ線の屈折位置）として反映する"""
        if self._elbow:
            self.setCtrl(pt)
        else:
            cx = 2.0 * pt.x() - 0.5 * (self._p1.x() + self._p2.x())
            cy = 2.0 * pt.y() - 0.5 * (self._p1.y() + self._p2.y())
            self.setCtrl(QPointF(cx, cy))

    def _arrow_size(self):
        return max(12.0, self._pen.widthF() * 3.5)

    def _arrow_head_points(self, tip, from_pt):
        dx = tip.x() - from_pt.x()
        dy = tip.y() - from_pt.y()
        if math.hypot(dx, dy) < 1e-4:
            return tip, tip
        angle = math.atan2(-dy, dx)
        arrow_size = self._arrow_size()
        a1 = tip - QPointF(math.sin(angle + math.pi / 3.0) * arrow_size,
                           math.cos(angle + math.pi / 3.0) * arrow_size)
        a2 = tip - QPointF(math.sin(angle + math.pi - math.pi / 3.0) * arrow_size,
                           math.cos(angle + math.pi - math.pi / 3.0) * arrow_size)
        return a1, a2

    def _tip_tangents(self):
        if self._elbow:
            pts = self._elbow_points()
            end_from = pts[-2] if len(pts) >= 2 else self._p1
            start_from = pts[1] if len(pts) >= 2 else self._p2
            return start_from, end_from
        end_from = self._ctrl if math.hypot(self._p2.x() - self._ctrl.x(), self._p2.y() - self._ctrl.y()) > 1.0 else self._p1
        start_from = self._ctrl if math.hypot(self._p1.x() - self._ctrl.x(), self._p1.y() - self._ctrl.y()) > 1.0 else self._p2
        return start_from, end_from

    def _curve_path(self):
        if self._cached_path is None:
            path = QPainterPath()
            if self._elbow:
                pts = self._elbow_points()
                path.moveTo(pts[0])
                for pt in pts[1:]:
                    path.lineTo(pt)
            else:
                path.moveTo(self._p1)
                path.quadTo(self._ctrl, self._p2)
            self._cached_path = path
        return self._cached_path

    def boundingRect(self):
        extra = self._arrow_size() + self._pen.widthF() + 8.0
        base = self._curve_path().boundingRect()
        hp = self.handle_point()
        base = base.united(QRectF(hp.x() - 4.0, hp.y() - 4.0, 8.0, 8.0))
        return base.adjusted(-extra, -extra, extra, extra)

    def shape(self):
        if self._cached_shape is None:
            full = QPainterPath(self._curve_path())
            if math.hypot(self._p2.x() - self._p1.x(), self._p2.y() - self._p1.y()) > 1.0:
                start_from, end_from = self._tip_tangents()
                a1, a2 = self._arrow_head_points(self._p2, end_from)
                full.moveTo(a1)
                full.lineTo(self._p2)
                full.lineTo(a2)
                if self._double_ended:
                    b1, b2 = self._arrow_head_points(self._p1, start_from)
                    full.moveTo(b1)
                    full.lineTo(self._p1)
                    full.lineTo(b2)
            stroker = QPainterPathStroker()
            stroker.setWidth(max(self._pen.widthF() + 14.0, 22.0))
            self._cached_shape = stroker.createStroke(full)
        return self._cached_shape

    def _head_polygons(self):
        if self._cached_head_polys is None:
            if math.hypot(self._p2.x() - self._p1.x(), self._p2.y() - self._p1.y()) <= 1.0:
                self._cached_head_polys = ()
            else:
                start_from, end_from = self._tip_tangents()
                a1, a2 = self._arrow_head_points(self._p2, end_from)
                polys = [QPolygonF([a1, self._p2, a2])]
                if self._double_ended:
                    b1, b2 = self._arrow_head_points(self._p1, start_from)
                    polys.append(QPolygonF([b1, self._p1, b2]))
                self._cached_head_polys = tuple(polys)
        return self._cached_head_polys

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = self._curve_path()
        painter.setPen(self._pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        polys = self._head_polygons()
        if polys:
            if self._cached_head_pen is None:
                hp = QPen(self._pen)
                hp.setStyle(Qt.PenStyle.SolidLine)
                self._cached_head_pen = hp
            painter.setPen(self._cached_head_pen)
            for poly in polys:
                painter.drawPolyline(poly)

        if self.isSelected():
            painter.setPen(self._SELECT_PEN)
            painter.drawPath(path)
        painter.restore()


class LabelStampItem(QGraphicsItem):
    """ワンクリックで『重要』『確認』『OK』『NG』などを素早く押せる定型ラベルスタンプアイテム"""
    _SHADOW_BRUSH = QBrush(QColor(15, 23, 42, 55))
    _SELECT_PEN = QPen(QColor(0, 95, 184), 0, Qt.PenStyle.DashLine)

    def __init__(self, label="重要", bg_color="#D32F2F", text_color="#FFFFFF", scale_factor=1.0, parent=None):
        super().__init__(parent)
        self._label = str(label) if str(label).strip() else "重要"
        self._bg_color = QColor(bg_color)
        self._text_color = QColor(text_color)
        self._scale_factor = max(0.45, min(4.5, float(scale_factor)))
        self._cached_rect = None
        self._cached_font = None
        self._cached_shape = None
        self._cached_border_pen = QPen(QColor("#FFFFFF"), max(2.0, 2.4 * self._scale_factor))
        self._cached_bg_brush = QBrush(self._bg_color)
        self._cached_text_pen = QPen(self._text_color)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )

    def label(self):
        return self._label

    def setLabel(self, text):
        cleaned = str(text).strip()
        if cleaned:
            self.prepareGeometryChange()
            self._label = cleaned
            self._cached_rect = None
            self._cached_shape = None
            self.update()

    def bg_color(self):
        return QColor(self._bg_color)

    def setBgColor(self, color):
        self._bg_color = QColor(color)
        self._cached_bg_brush = QBrush(self._bg_color)
        self.update()

    def text_color(self):
        return QColor(self._text_color)

    def setTextColor(self, color):
        self._text_color = QColor(color)
        self._cached_text_pen = QPen(self._text_color)
        self.update()

    def scale_factor(self):
        return self._scale_factor

    def setScaleFactor(self, factor):
        self.prepareGeometryChange()
        self._scale_factor = max(0.45, min(4.5, float(factor)))
        self._cached_rect = None
        self._cached_font = None
        self._cached_shape = None
        self._cached_border_pen = QPen(QColor("#FFFFFF"), max(2.0, 2.4 * self._scale_factor))
        self.update()

    def _font(self):
        if self._cached_font is None:
            font = QFont(DEFAULT_FONT_FAMILY)
            font.setBold(True)
            font.setPixelSize(max(10, round(20.0 * self._scale_factor)))
            self._cached_font = font
        return self._cached_font

    def box_rect(self):
        if self._cached_rect is None:
            fm = QFontMetricsF(self._font())
            tw = fm.horizontalAdvance(self._label)
            th = fm.height()
            pad_x = 14.0 * self._scale_factor
            pad_y = 6.0 * self._scale_factor
            w = max(46.0 * self._scale_factor, tw + pad_x * 2.0)
            h = max(32.0 * self._scale_factor, th + pad_y * 2.0)
            self._cached_rect = QRectF(-w * 0.5, -h * 0.5, w, h)
        return QRectF(self._cached_rect)

    def boundingRect(self):
        pad = 6.0 * self._scale_factor + 4.0
        return self.box_rect().adjusted(-pad, -pad, pad, pad)

    def shape(self):
        if self._cached_shape is None:
            path = QPainterPath()
            r = self.box_rect().adjusted(-3.0, -3.0, 3.0, 3.0)
            rad = min(10.0 * self._scale_factor, r.height() * 0.38)
            path.addRoundedRect(r, rad, rad)
            self._cached_shape = path
        return self._cached_shape

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        r = self.box_rect()
        rad = min(10.0 * self._scale_factor, r.height() * 0.38)

        # どんな背景上でも視認性が高い軽いドロップシャドウ＋白縁取りバッジ
        shadow_rect = r.translated(1.5, 2.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._SHADOW_BRUSH)
        painter.drawRoundedRect(shadow_rect, rad, rad)

        painter.setPen(self._cached_border_pen)
        painter.setBrush(self._cached_bg_brush)
        painter.drawRoundedRect(r, rad, rad)

        painter.setFont(self._font())
        painter.setPen(self._cached_text_pen)
        painter.drawText(r, int(Qt.AlignmentFlag.AlignCenter), self._label)

        if self.isSelected():
            painter.setPen(self._SELECT_PEN)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(r)
        painter.restore()

    def mouseDoubleClickEvent(self, event):
        scene = self.scene()
        if scene and hasattr(scene, "edit_label_stamp") and scene.current_tool == "select":
            scene.edit_label_stamp(self)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class MagnifierItem(QGraphicsItem):
    """細かい文字やボタンをその場（または引き出し先）でクッキリ拡大表示するルーペ(拡大鏡)アイテム"""
    _SHADOW_LAYERS = (
        (3.0, 5.0, 3.0, QBrush(QColor(15, 23, 42, 22))),
        (1.5, 2.5, 1.0, QBrush(QColor(15, 23, 42, 38))),
    )
    _WHITE_BG = QColor("#FFFFFF")
    _SELECT_PEN = QPen(QColor(0, 95, 184), 0, Qt.PenStyle.DashLine)

    def __init__(self, rect, pen, zoom_factor=2.0, is_circle=True, source_offset=None, parent=None):
        super().__init__(parent)
        r = QRectF(rect).normalized()
        if r.width() < 36.0:
            r.setWidth(36.0)
        if r.height() < 36.0:
            r.setHeight(36.0)
        self._rect = r
        self._pen = QPen(pen)
        if self._pen.widthF() < 2.5:
            self._pen.setWidthF(3.0)
        self._zoom_factor = max(1.2, min(6.0, float(zoom_factor)))
        self._is_circle = bool(is_circle)
        self._source_offset = QPointF(source_offset) if source_offset is not None else QPointF(0.0, 0.0)
        self._cached_lens_path = None
        self._cached_shape = None
        self._cached_white_ring = QPen(QColor("#FFFFFF"), self._pen.widthF() + 3.0)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )

    def rect(self):
        return QRectF(self._rect)

    def setRect(self, rect):
        self.prepareGeometryChange()
        r = QRectF(rect).normalized()
        if r.width() < 36.0:
            r.setWidth(36.0)
        if r.height() < 36.0:
            r.setHeight(36.0)
        self._rect = r
        self._cached_lens_path = None
        self._cached_shape = None
        self.update()

    def pen(self):
        return QPen(self._pen)

    def setPen(self, pen):
        self.prepareGeometryChange()
        self._pen = QPen(pen)
        self._cached_white_ring = QPen(QColor("#FFFFFF"), self._pen.widthF() + 3.0)
        self.update()

    def zoom_factor(self):
        return self._zoom_factor

    def setZoomFactor(self, factor):
        self._zoom_factor = max(1.2, min(6.0, float(factor)))
        self.update()

    def is_circle(self):
        return self._is_circle

    def setIsCircle(self, value):
        self.prepareGeometryChange()
        self._is_circle = bool(value)
        self._cached_lens_path = None
        self._cached_shape = None
        self.update()

    def source_offset(self):
        return QPointF(self._source_offset)

    def setSourceOffset(self, offset):
        self.prepareGeometryChange()
        self._source_offset = QPointF(offset)
        self.update()

    def source_point(self):
        return self._rect.center() + self._source_offset

    def setSourcePoint(self, local_pt):
        self.setSourceOffset(local_pt - self._rect.center())

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self.update()
        return super().itemChange(change, value)

    def _lens_path(self, rect=None):
        if rect is None and self._cached_lens_path is not None:
            return self._cached_lens_path
        r = self._rect if rect is None else rect
        path = QPainterPath()
        if self._is_circle:
            path.addEllipse(r)
        else:
            rad = min(14.0, r.width() * 0.2, r.height() * 0.2)
            path.addRoundedRect(r, rad, rad)
        if rect is None:
            self._cached_lens_path = path
        return path

    def boundingRect(self):
        pad = max(12.0, self._pen.widthF() + 10.0)
        base = self._rect.adjusted(-pad, -pad, pad, pad)
        if math.hypot(self._source_offset.x(), self._source_offset.y()) > 2.0:
            sp = self.source_point()
            sr = max(14.0, min(self._rect.width(), self._rect.height()) / (self._zoom_factor * 2.0) + 8.0)
            base = base.united(QRectF(sp.x() - sr, sp.y() - sr, sr * 2.0, sr * 2.0))
        return base

    def shape(self):
        if self._cached_shape is None:
            self._cached_shape = self._lens_path(self._rect.adjusted(-4.0, -4.0, 4.0, 4.0))
        return self._cached_shape

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        center = self._rect.center()
        src_local = self.source_point()
        offset_dist = math.hypot(self._source_offset.x(), self._source_offset.y())

        # 参照元をレンズ外へずらしている場合は引き出し線と参照リングを描画
        min_half = min(self._rect.width(), self._rect.height()) * 0.45
        if offset_dist > min_half:
            ring_r = max(10.0, min(self._rect.width(), self._rect.height()) / (self._zoom_factor * 2.0))
            leader_pen = QPen(self._pen.color(), max(2.0, self._pen.widthF() * 0.75), Qt.PenStyle.SolidLine)
            leader_white = QPen(self._WHITE_BG, leader_pen.widthF() + 2.0)
            painter.setPen(leader_white)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if offset_dist > ring_r + 4.0:
                ux = self._source_offset.x() / offset_dist
                uy = self._source_offset.y() / offset_dist
                edge_end = QPointF(src_local.x() - ux * ring_r, src_local.y() - uy * ring_r)
                painter.drawLine(center, edge_end)
                painter.setPen(leader_pen)
                painter.drawLine(center, edge_end)
            painter.setPen(leader_white)
            painter.drawEllipse(src_local, ring_r, ring_r)
            painter.setPen(leader_pen)
            painter.drawEllipse(src_local, ring_r, ring_r)

        # 外周ドロップシャドウ
        painter.setPen(Qt.PenStyle.NoPen)
        for ox, oy, grow, shadow_brush in self._SHADOW_LAYERS:
            sr = self._rect.adjusted(-grow + ox, -grow + oy, grow + ox, grow + oy)
            painter.setBrush(shadow_brush)
            painter.drawPath(self._lens_path(sr))

        # レンズ内部の拡大描画
        lens_path = self._lens_path()
        painter.save()
        painter.setClipPath(lens_path)
        painter.fillRect(self._rect, self._WHITE_BG)

        sc = self.scene()
        target_scene = self.mapToScene(src_local)
        if sc is not None and hasattr(sc, "bg_item_for_point"):
            bg_item = sc.bg_item_for_point(target_scene)
        else:
            bg_item = getattr(sc, "bg_item", None) if sc is not None else None
        if bg_item is not None and not bg_item.pixmap().isNull():
            bg_pix = bg_item.pixmap()
            bg_pt = target_scene - bg_item.pos()
            src_w = self._rect.width() / self._zoom_factor
            src_h = self._rect.height() / self._zoom_factor
            src_rect = QRectF(
                bg_pt.x() - src_w * 0.5,
                bg_pt.y() - src_h * 0.5,
                src_w,
                src_h,
            )
            painter.translate(center)
            if abs(self.rotation()) > 0.05:
                painter.rotate(-self.rotation())
            dest_rect = QRectF(
                -self._rect.width() * 0.5,
                -self._rect.height() * 0.5,
                self._rect.width(),
                self._rect.height(),
            )
            painter.drawPixmap(dest_rect, bg_pix, src_rect)
        painter.restore()

        # 白い内縁リング＋カラー外枠リングで視認性を確保
        painter.setPen(self._cached_white_ring)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(lens_path)

        painter.setPen(self._pen)
        painter.drawPath(lens_path)

        if self.isSelected():
            painter.setPen(self._SELECT_PEN)
            painter.drawRect(self._rect)
        painter.restore()


class MarginHandleItem(QGraphicsRectItem):
    """余白をドラッグ操作で直感的に追加・削減するための専用ハンドル"""
    SIDE_LABELS = {"top": "上", "bottom": "下", "left": "左", "right": "右"}

    def __init__(self, side, rect, parent_scene):
        super().__init__(rect)
        self.side = side
        self.parent_scene = parent_scene
        self.setAcceptHoverEvents(True)
        self.setBrush(QBrush(QColor(0, 120, 255, 130)))
        self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setZValue(999999)
        self.press_pos = None
        self.orig_rect = None
        self.preview_rect = None
        self.preview_label = None

    def cleanup_preview(self):
        """プレビュー枠・数値ラベルを確実にクリーンアップする"""
        if self.preview_rect is not None:
            if self.preview_rect.scene() is self.parent_scene:
                self.parent_scene.removeItem(self.preview_rect)
            self.preview_rect = None
        if self.preview_label is not None:
            if self.preview_label.scene() is self.parent_scene:
                self.parent_scene.removeItem(self.preview_label)
            self.preview_label = None
        self.press_pos = None

    def hoverEnterEvent(self, event):
        if self.side in ("top", "bottom"):
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setBrush(QBrush(QColor(0, 120, 255, 210)))
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        self.setBrush(QBrush(QColor(0, 120, 255, 130)))
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.cleanup_preview()
            self.press_pos = event.scenePos()
            self.orig_rect = self.parent_scene.sceneRect()

            scale = self.parent_scene.get_view_scale()
            self.preview_rect = QGraphicsRectItem(self.orig_rect)
            self.preview_rect.setPen(QPen(QColor(0, 120, 255), 2.0 / scale, Qt.PenStyle.DashLine))
            self.preview_rect.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self.preview_rect.setData(0, "transient_ui")
            self.preview_rect.setZValue(999998)
            self.parent_scene.addItem(self.preview_rect)

            self.preview_label = QGraphicsSimpleTextItem("")
            font = QFont(DEFAULT_FONT_FAMILY, 11)
            font.setBold(True)
            self.preview_label.setFont(font)
            self.preview_label.setBrush(QBrush(QColor("#005FB8")))
            self.preview_label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            self.preview_label.setData(0, "transient_ui")
            self.preview_label.setZValue(999999)
            self.parent_scene.addItem(self.preview_label)
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton and self.preview_rect:
            self.cleanup_preview()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press_pos is not None and self.preview_rect is not None:
            delta = event.scenePos() - self.press_pos
            new_rect = QRectF(self.orig_rect)
            min_size = 50.0
            orig_img_rect = getattr(self.parent_scene, "original_image_rect", None)

            diff_px = 0
            if self.side == "top":
                new_top = self.orig_rect.top() + delta.y()
                if new_top > self.orig_rect.bottom() - min_size:
                    new_top = self.orig_rect.bottom() - min_size
                if orig_img_rect and not orig_img_rect.isEmpty() and new_top > orig_img_rect.top():
                    new_top = orig_img_rect.top()
                new_rect.setTop(new_top)
                diff_px = int(round(self.orig_rect.top() - new_top))
            elif self.side == "bottom":
                new_bottom = self.orig_rect.bottom() + delta.y()
                if new_bottom < self.orig_rect.top() + min_size:
                    new_bottom = self.orig_rect.top() + min_size
                if orig_img_rect and not orig_img_rect.isEmpty() and new_bottom < orig_img_rect.bottom():
                    new_bottom = orig_img_rect.bottom()
                new_rect.setBottom(new_bottom)
                diff_px = int(round(new_bottom - self.orig_rect.bottom()))
            elif self.side == "left":
                new_left = self.orig_rect.left() + delta.x()
                if new_left > self.orig_rect.right() - min_size:
                    new_left = self.orig_rect.right() - min_size
                if orig_img_rect and not orig_img_rect.isEmpty() and new_left > orig_img_rect.left():
                    new_left = orig_img_rect.left()
                new_rect.setLeft(new_left)
                diff_px = int(round(self.orig_rect.left() - new_left))
            elif self.side == "right":
                new_right = self.orig_rect.right() + delta.x()
                if new_right < self.orig_rect.left() + min_size:
                    new_right = self.orig_rect.left() + min_size
                if orig_img_rect and not orig_img_rect.isEmpty() and new_right < orig_img_rect.right():
                    new_right = orig_img_rect.right()
                new_rect.setRight(new_right)
                diff_px = int(round(new_right - self.orig_rect.right()))

            self.preview_rect.setRect(new_rect)
            sign = "+" if diff_px >= 0 else ""
            side_jp = self.SIDE_LABELS.get(self.side, "")
            label_text = f"{side_jp} {sign}{diff_px} px  ({int(new_rect.width())} × {int(new_rect.height())})"
            if self.preview_label is not None:
                self.preview_label.setText(label_text)
                self.preview_label.setPos(event.scenePos() + QPointF(14.0 / self.parent_scene.get_view_scale(), 0))
            self.parent_scene.statusMessageRequested.emit(f"余白調整中: {label_text}", 0)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.preview_rect is not None:
            final_rect = self.preview_rect.rect()
            self.cleanup_preview()

            top_margin = int(round(self.orig_rect.top() - final_rect.top()))
            bottom_margin = int(round(final_rect.bottom() - self.orig_rect.bottom()))
            left_margin = int(round(self.orig_rect.left() - final_rect.left()))
            right_margin = int(round(final_rect.right() - self.orig_rect.right()))

            if top_margin != 0 or bottom_margin != 0 or left_margin != 0 or right_margin != 0:
                main_win = self.parent_scene.parent()
                if hasattr(main_win, "apply_margin"):
                    color = (
                        self.parent_scene.current_brush_color
                        if self.parent_scene.use_fill
                        else QColor(Qt.GlobalColor.white)
                    )
                    main_win.apply_margin(top_margin, bottom_margin, left_margin, right_margin, color)
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class AnnotationScene(QGraphicsScene):
    """画像と注釈を管理するシーン"""
    stateChanged = pyqtSignal()
    mouseSceneMoved = pyqtSignal(QPointF)
    statusMessageRequested = pyqtSignal(str, int)
    cropSelectionChanged = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_tool = "select"
        self.current_line_type = "line"     # line, arrow, double_arrow, freehand, marker
        self.current_shape_type = "rect"    # rect, rounded_rect, ellipse, triangle, mosaic, stamp, spotlight
        self.current_pen_style = Qt.PenStyle.SolidLine

        # 色管理（ペン・文字・ブラシ）
        self.current_pen_color = QColor(Qt.GlobalColor.red)
        self.current_text_color = QColor(Qt.GlobalColor.red)
        self.current_brush_color = QColor(Qt.GlobalColor.white)
        self.current_fill_mode = 0          # 0: 透過(枠のみ), 1: 塗りつぶし, 2: 半透明塗り

        # 図形線太さと文字サイズを明確に分離
        self.pen_width = 5.0
        self.current_font_size = 24.0
        self.current_font_family = DEFAULT_FONT_FAMILY
        self.current_font_bold = False
        self.current_font_italic = False
        self.next_stamp_number = 1
        self.current_label_stamp = STAMP_PRESETS[0]
        self.recent_texts = []

        self.show_grid = False
        self.grid_size = 50
        self._is_exporting = False
        self._last_handles_rect = QRectF()
        self._badge_font_cache = {}
        self._pix_size_cache = {}

        self.start_point = None
        self.temp_item = None
        self.bg_item = None
        self.continuous_page_rects = []
        self.continuous_page_bg_items = []
        self._continuous_page_tops = []
        self._continuous_page_bottoms = []
        self.pending_text_item = None
        self._last_freehand_point = None
        self._callout_drag_tip = None

        # 切り抜き（トリミング）状態
        self.crop_rect = None
        self._crop_drag_mode = None
        self._crop_drag_start = None
        self._crop_orig_rect = None
        self._last_crop_dirty_rect = QRectF()

        # スポイト状態（中〜高解像度キャッシュ＋超巨大画像オンデマンド自動切替）
        self._eyedropper_image = None
        self._eyedropper_origin = QPointF()
        self._eyedropper_last_px = None
        self._eyedropper_last_color = None
        self._eyedropper_hover_pos = None
        self._eyedropper_hover_color = None
        self._last_eyedropper_rect = QRectF()

        # 消しゴム状態
        self._is_erasing = False
        self._erased_in_stroke = False
        self._eraser_hover_pos = None
        self._last_eraser_rect = QRectF()

        self.resizing_item = None
        self.resize_mode = None
        self.initial_scale = 1.0
        self.initial_dist_x = 1.0
        self.initial_dist_y = 1.0
        self._text_anchor_scene = QPointF()
        self._text_base_size = QPointF(1.0, 1.0)
        self._pixmap_init_rect = QRectF()
        self._pixmap_to_scene = QTransform()
        self._scene_to_pixmap = QTransform()
        self._label_init_dist = 1.0
        self.shape_anchor = None
        self.initial_path = None
        self.initial_rect = None
        self.start_scene_rect = None
        self._drag_initial_positions = {}
        self._rotate_center_scene = None
        self._rotate_start_angle = 0.0
        self._rotate_initial_rotation = 0.0

        self.current_path = None
        self._local_copied_items = []

        self.has_unsaved_changes = False
        self.margin_handles = []
        self.original_image_rect = QRectF()

        self.undo_stack = []
        self.redo_stack = []
        self._state_id_counter = 0
        self._saved_state_id = None
        self.was_modified = False
        self._arrow_key_moved = False

        self.selectionChanged.connect(self._on_selection_changed)

    @property
    def use_fill(self):
        return self.current_fill_mode != 0

    @use_fill.setter
    def use_fill(self, value):
        if value:
            if self.current_fill_mode == 0:
                self.current_fill_mode = 1
        else:
            self.current_fill_mode = 0

    def get_current_brush(self):
        if self.current_fill_mode == 0:
            return QBrush(Qt.BrushStyle.NoBrush)
        color = QColor(self.current_brush_color)
        if self.current_fill_mode == 2 and color.alpha() == 255:
            color.setAlpha(95)
        return QBrush(color)

    def get_view_scale(self):
        if self.views():
            t = self.views()[0].transform()
            scale = math.hypot(t.m11(), t.m12())
            if scale > 1e-6:
                return scale
        return 1.0

    def _on_selection_changed(self):
        if not _is_qt_alive(self):
            return
        self.invalidate_handles()
        self.stateChanged.emit()

    def invalidate_handles(self):
        """選択ハンドルの描画領域だけを高速に再描画する（残像防止）"""
        new_rect = self._compute_handles_bounding_rect()
        dirty = self._last_handles_rect.united(new_rect)
        if not dirty.isEmpty():
            self.invalidate(dirty, QGraphicsScene.SceneLayer.ForegroundLayer)
        self._last_handles_rect = new_rect

    def _compute_handles_bounding_rect(self):
        if self.current_tool != "select":
            return QRectF()
        scale = self.get_view_scale()
        pad = 48.0 / scale
        union_rect = QRectF()
        for item in self.selectedItems():
            if item == self.bg_item or item == self.pending_text_item or isinstance(item, MarginHandleItem):
                continue
            r = item.sceneBoundingRect().adjusted(-pad, -pad, pad, pad)
            union_rect = union_rect.united(r) if not union_rect.isEmpty() else r
        return union_rect

    @staticmethod
    def _is_rotatable_item(item):
        return isinstance(
            item,
            (
                CustomRectItem,
                CustomEllipseItem,
                CustomPolygonItem,
                CustomPathItem,
                CustomPixmapItem,
                CustomTextItem,
                LabelStampItem,
                MagnifierItem,
            ),
        )

    @staticmethod
    def _item_local_box(item):
        if isinstance(item, (CustomRectItem, CustomEllipseItem, CustomPixmapItem, MagnifierItem)):
            return item.rect()
        if isinstance(item, LabelStampItem):
            return item.box_rect()
        return item.boundingRect()

    def _get_rotation_handle_points(self, item):
        """回転ハンドルの（上部接続元ローカル座標, ハンドル本体ローカル座標）を返す"""
        r = self._item_local_box(item)
        scale = self.get_view_scale()
        item_scale = max(1e-3, item.scale())
        offset = 26.0 / (scale * item_scale)
        anchor = QPointF(r.center().x(), r.top())
        handle = QPointF(r.center().x(), r.top() - offset)
        return anchor, handle

    def _ensure_rotation_origin(self, item):
        """回転中心をアイテム中心へ移動し、位置ズレを完全補正する"""
        desired = self._item_local_box(item).center()
        current = item.transformOriginPoint()
        if (desired - current).manhattanLength() < 1e-3:
            return
        old_scene = item.mapToScene(desired)
        item.setTransformOriginPoint(desired)
        new_scene = item.mapToScene(desired)
        item.moveBy(old_scene.x() - new_scene.x(), old_scene.y() - new_scene.y())

    def annotation_item_count(self):
        """背景・ハンドル・一時UIを除いた注釈アイテムの個数のみをソートなしで高速取得する"""
        count = 0
        bg = self.bg_item
        pending = self.pending_text_item
        temp = self.temp_item
        for item in self.items():
            if (
                item.zValue() < 0
                or item is bg
                or item is pending
                or item is temp
                or isinstance(item, MarginHandleItem)
                or item.parentItem() is not None
                or item.data(0) == "transient_ui"
            ):
                continue
            count += 1
        return count

    def annotation_items(self):
        """背景・ハンドル・配置待ち・一時UIを除いた全注釈アイテムをZ値昇順で返す"""
        result = []
        bg = self.bg_item
        pending = self.pending_text_item
        temp = self.temp_item
        for item in self.items():
            if (
                item.zValue() < 0
                or item is bg
                or item is pending
                or item is temp
                or isinstance(item, MarginHandleItem)
                or item.parentItem() is not None
                or item.data(0) == "transient_ui"
            ):
                continue
            result.append(item)
        result.sort(key=lambda it: it.zValue())
        return result

    def get_next_z_value(self):
        """シーン内で最も前面に配置するためのZ値を取得"""
        max_z = 0.0
        bg = self.bg_item
        for item in self.items():
            z = item.zValue()
            if z <= max_z or z >= 900000 or item is bg or isinstance(item, MarginHandleItem):
                continue
            if item.data(0) != "transient_ui":
                max_z = z
        return max_z + 1.0

    def bring_to_front(self, item):
        """指定したアイテムを最前面に移動"""
        if not item or item == self.bg_item or isinstance(item, MarginHandleItem):
            return
        item.setZValue(self.get_next_z_value())
        self.has_unsaved_changes = True
        self.save_state()
        self.update()

    def send_to_back(self, item):
        """指定したアイテムを（背景より前の）最背面に移動"""
        if not item or item == self.bg_item or isinstance(item, MarginHandleItem):
            return
        others = [it for it in self.annotation_items() if it != item]
        item.setZValue(1.0)
        for idx, other in enumerate(others, start=2):
            other.setZValue(float(idx))
        self.has_unsaved_changes = True
        self.save_state()
        self.update()

    def _serialize_item_to_dict(self, item):
        data = None
        if isinstance(item, ArrowItem):
            data = {
                "type": "arrow",
                "line": QLineF(item.line()),
                "pen": QPen(item.pen()),
                "double_ended": item.is_double_ended(),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CurvedArrowItem):
            data = {
                "type": "curve_arrow",
                "p1": QPointF(item.p1()),
                "p2": QPointF(item.p2()),
                "ctrl": QPointF(item.ctrl()),
                "pen": QPen(item.pen()),
                "elbow": item.is_elbow(),
                "double_ended": item.is_double_ended(),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CustomLineItem):
            data = {
                "type": "line",
                "line": QLineF(item.line()),
                "pen": QPen(item.pen()),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CustomRectItem):
            data = {
                "type": "rect",
                "rect": QRectF(item.rect()),
                "pen": QPen(item.pen()),
                "brush": QBrush(item.brush()),
                "corner_radius": item.corner_radius(),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CustomEllipseItem):
            data = {
                "type": "ellipse",
                "rect": QRectF(item.rect()),
                "pen": QPen(item.pen()),
                "brush": QBrush(item.brush()),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CustomPolygonItem):
            data = {
                "type": "polygon",
                "polygon": QPolygonF(item.polygon()),
                "pen": QPen(item.pen()),
                "brush": QBrush(item.brush()),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CustomPathItem):
            data = {
                "type": "path",
                "path": QPainterPath(item.path()),
                "pen": QPen(item.pen()),
                "brush": QBrush(item.brush()),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CustomTextItem):
            data = {
                "type": "text",
                "text": item.toPlainText(),
                "font": QFont(item.font()),
                "color": QColor(item.defaultTextColor()),
                "pen": QPen(item.pen()),
                "brush": QBrush(item.brush()),
                "scale": item.scale(),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CustomPixmapItem):
            data = {
                "type": "pixmap",
                "pixmap": item.original_pixmap,
                "rect": QRectF(item.rect()),
                "has_border": item.has_border(),
                "has_shadow": item.has_shadow(),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, NumberStampItem):
            data = {
                "type": "stamp",
                "number": item.number,
                "radius": item.radius(),
                "bg_color": QColor(item.bg_color()),
                "text_color": QColor(item.text_color()),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, LabelStampItem):
            data = {
                "type": "label_stamp",
                "label": item.label(),
                "bg_color": QColor(item.bg_color()),
                "text_color": QColor(item.text_color()),
                "scale_factor": item.scale_factor(),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, CalloutItem):
            data = {
                "type": "callout",
                "box_rect": QRectF(item.box_rect()),
                "tip_point": QPointF(item.tip_point()),
                "text": item.text(),
                "font": QFont(item.font()),
                "color": QColor(item.defaultTextColor()),
                "pen": QPen(item.pen()),
                "brush": QBrush(item.brush()),
                "manual_box_size": item.is_manual_box_size(),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, SpotlightItem):
            data = {
                "type": "spotlight",
                "rect": QRectF(item.rect()),
                "pen": QPen(item.pen()),
                "dim_alpha": item.dim_alpha(),
                "corner_radius": item.corner_radius(),
                "pos": QPointF(item.pos()),
            }
        elif isinstance(item, MagnifierItem):
            data = {
                "type": "magnifier",
                "rect": QRectF(item.rect()),
                "pen": QPen(item.pen()),
                "zoom_factor": item.zoom_factor(),
                "is_circle": item.is_circle(),
                "source_offset": QPointF(item.source_offset()),
                "pos": QPointF(item.pos()),
            }
        if data is not None and self._is_rotatable_item(item):
            data["rotation"] = float(item.rotation())
            data["origin"] = QPointF(item.transformOriginPoint())
        return data

    def _create_item_from_dict(self, data):
        item_type = data.get("type")
        new_item = None
        if item_type == "arrow":
            new_item = ArrowItem(QLineF(data["line"]), QPen(data["pen"]), data.get("double_ended", False))
        elif item_type == "curve_arrow":
            new_item = CurvedArrowItem(
                QPointF(data["p1"]),
                QPointF(data["p2"]),
                ctrl=QPointF(data["ctrl"]) if "ctrl" in data else None,
                pen=QPen(data["pen"]),
                elbow=data.get("elbow", False),
                double_ended=data.get("double_ended", False),
            )
        elif item_type == "line":
            new_item = CustomLineItem(QLineF(data["line"]), QPen(data["pen"]))
        elif item_type == "rect":
            new_item = CustomRectItem(
                QRectF(data["rect"]), QPen(data["pen"]), data.get("corner_radius", 0.0)
            )
            new_item.setBrush(QBrush(data.get("brush", QBrush(Qt.BrushStyle.NoBrush))))
        elif item_type == "ellipse":
            new_item = CustomEllipseItem(QRectF(data["rect"]), QPen(data["pen"]))
            new_item.setBrush(QBrush(data.get("brush", QBrush(Qt.BrushStyle.NoBrush))))
        elif item_type == "polygon":
            new_item = CustomPolygonItem(QPolygonF(data["polygon"]), QPen(data["pen"]))
            new_item.setBrush(QBrush(data.get("brush", QBrush(Qt.BrushStyle.NoBrush))))
        elif item_type == "path":
            new_item = CustomPathItem(QPainterPath(data["path"]), QPen(data["pen"]))
            new_item.setBrush(QBrush(data.get("brush", QBrush(Qt.BrushStyle.NoBrush))))
        elif item_type == "text":
            new_item = CustomTextItem(data["text"])
            new_item.setFont(QFont(data["font"]))
            new_item.setDefaultTextColor(QColor(data["color"]))
            new_item.setPen(QPen(data.get("pen", QPen(Qt.PenStyle.NoPen))))
            new_item.setBrush(QBrush(data.get("brush", QBrush(Qt.BrushStyle.NoBrush))))
            new_item.setScale(data.get("scale", 1.0))
        elif item_type == "pixmap":
            new_item = CustomPixmapItem(
                data["pixmap"],
                QRectF(data["rect"]),
                has_border=data.get("has_border", False),
                has_shadow=data.get("has_shadow", False),
            )
        elif item_type == "stamp":
            new_item = NumberStampItem(
                data["number"], data.get("radius", 20.0),
                data.get("bg_color", QColor("#E53935")),
                data.get("text_color", QColor("#FFFFFF"))
            )
        elif item_type == "label_stamp":
            new_item = LabelStampItem(
                data.get("label", "重要"),
                data.get("bg_color", QColor("#D32F2F")),
                data.get("text_color", QColor("#FFFFFF")),
                data.get("scale_factor", 1.0),
            )
        elif item_type == "callout":
            new_item = CalloutItem(
                QRectF(data["box_rect"]),
                QPointF(data["tip_point"]),
                data.get("text", ""),
                QFont(data["font"]),
                QColor(data["color"]),
                QPen(data["pen"]),
                QBrush(data["brush"]),
                manual_box_size=data.get("manual_box_size", False),
            )
        elif item_type == "spotlight":
            new_item = SpotlightItem(
                QRectF(data["rect"]),
                QPen(data["pen"]),
                data.get("dim_alpha", 115),
                data.get("corner_radius", 8.0),
            )
        elif item_type == "magnifier":
            new_item = MagnifierItem(
                QRectF(data["rect"]),
                QPen(data["pen"]),
                data.get("zoom_factor", 2.0),
                data.get("is_circle", True),
                QPointF(data.get("source_offset", QPointF(0.0, 0.0))),
            )
        if new_item is not None and "pos" in data:
            new_item.setPos(QPointF(data["pos"]))
        if new_item is not None and self._is_rotatable_item(new_item) and "rotation" in data:
            rot = float(data["rotation"])
            if abs(rot) > 1e-6:
                if "origin" in data:
                    new_item.setTransformOriginPoint(QPointF(data["origin"]))
                else:
                    new_item.setTransformOriginPoint(self._item_local_box(new_item).center())
                new_item.setRotation(rot)
        return new_item

    def _sync_continuous_page_index(self):
        """連続ページのY座標範囲を二分探索用配列へ同期する"""
        self._continuous_page_tops = [r.top() for r in self.continuous_page_rects]
        self._continuous_page_bottoms = [r.bottom() for r in self.continuous_page_rects]

    def _visible_continuous_page_range(self, y_top, y_bottom):
        """指定Y範囲と交差し得る連続ページ番号範囲 [start, end) を O(log P) で返す"""
        bottoms = self._continuous_page_bottoms
        tops = self._continuous_page_tops
        if not bottoms or not tops:
            return 0, 0
        start = bisect.bisect_left(bottoms, y_top)
        end = bisect.bisect_right(tops, y_bottom)
        return start, end

    def is_continuous_mode(self):
        return bool(self.continuous_page_rects)

    def page_index_for_point(self, scene_pos):
        """指定シーン座標が属する（またはY方向で最も近い）連続ページ番号を O(log P) で返す"""
        rects = self.continuous_page_rects
        if not rects:
            return 0
        tops = self._continuous_page_tops
        if len(tops) != len(rects):
            self._sync_continuous_page_index()
            tops = self._continuous_page_tops
        py = scene_pos.y()
        idx = bisect.bisect_right(tops, py) - 1
        if idx < 0:
            return 0
        if idx >= len(rects) - 1:
            return len(rects) - 1
        if py <= rects[idx].bottom():
            return idx
        # ページ間ギャップ上なら前後2ページのうち近い方へ割り当て
        d_prev = abs(py - rects[idx].bottom())
        d_next = abs(rects[idx + 1].top() - py)
        return idx if d_prev <= d_next else idx + 1

    def page_rect_for_point(self, scene_pos):
        if not self.continuous_page_rects:
            return self.sceneRect()
        idx = self.page_index_for_point(scene_pos)
        return QRectF(self.continuous_page_rects[idx])

    def bg_item_for_point(self, scene_pos):
        if not self.continuous_page_bg_items:
            return self.bg_item
        idx = self.page_index_for_point(scene_pos)
        if 0 <= idx < len(self.continuous_page_bg_items):
            return self.continuous_page_bg_items[idx]
        return self.bg_item

    _CONT_BG_COLOR = QColor("#CBD4DF")
    _CONT_SHADOW_COLOR = QColor(15, 23, 42, 42)
    _CONT_BORDER_PEN = QPen(QColor("#B8C2CC"), 1.0)
    _CONT_WHITE = QColor("#FFFFFF")
    _HANDLE_ORANGE_BRUSH = QBrush(QColor(255, 140, 0))
    _HANDLE_CYAN_BRUSH = QBrush(QColor("#00ACC1"))
    _HANDLE_GREEN_BRUSH = QBrush(QColor("#2E7D32"))
    _HANDLE_BLUE_BRUSH = QBrush(QColor(0, 120, 255))
    _CROP_DIM_BRUSH = QBrush(QColor(0, 0, 0, 120))
    _CROP_BADGE_BRUSH = QBrush(QColor(0, 95, 184, 220))
    _ERASER_FILL_BRUSH = QBrush(QColor(229, 57, 53, 35))
    _ROTATE_BADGE_BRUSH = QBrush(QColor(46, 125, 50, 230))
    _EYE_BG_BRUSH = QBrush(QColor(255, 255, 255, 240))

    def drawBackground(self, painter, rect):
        """連続スクロール表示時は可視ページ範囲のみPDFビューアー風の影付き白紙を描画する"""
        rects = self.continuous_page_rects
        if not rects:
            super().drawBackground(painter, rect)
            return
        if len(self._continuous_page_tops) != len(rects):
            self._sync_continuous_page_index()
        painter.save()
        painter.fillRect(rect, self._CONT_BG_COLOR)
        painter.setPen(self._CONT_BORDER_PEN)
        start, end = self._visible_continuous_page_range(rect.top() - 16.0, rect.bottom() + 12.0)
        for idx in range(start, end):
            pr = rects[idx]
            if pr.right() + 14.0 < rect.left() or pr.left() - 12.0 > rect.right():
                continue
            painter.fillRect(pr.translated(3.0, 4.0), self._CONT_SHADOW_COLOR)
            painter.fillRect(pr, self._CONT_WHITE)
            painter.drawRect(pr)
        painter.restore()

    def get_scene_state(self):
        """現在のシーンのアイテム状態をZ値昇順でシリアライズして取得"""
        items_data = []
        for item in self.annotation_items():
            d = self._serialize_item_to_dict(item)
            if d is not None:
                items_data.append(d)

        if self.is_continuous_mode():
            return {
                "items": items_data,
                "bg_pixmap": QPixmap(),
                "bg_rect": QRectF(self.sceneRect()),
                "original_image_rect": QRectF(self.original_image_rect),
                "next_stamp_number": self.next_stamp_number,
                "is_continuous": True,
            }

        bg_pixmap = self.bg_item.pixmap() if self.bg_item else QPixmap()
        bg_rect = QRectF(self.sceneRect())
        original_image_rect = QRectF(self.original_image_rect)

        return {
            "items": items_data,
            "bg_pixmap": bg_pixmap,
            "bg_rect": bg_rect,
            "original_image_rect": original_image_rect,
            "next_stamp_number": self.next_stamp_number,
        }

    def restore_scene_state(self, state):
        """保存された状態からシーンを高速に復元"""
        self._cancel_transient_operations()
        is_cont_state = False
        if isinstance(state, dict):
            items_data = state["items"]
            bg_pixmap = state.get("bg_pixmap")
            bg_rect = state.get("bg_rect")
            original_image_rect = state.get("original_image_rect", QRectF())
            is_cont_state = bool(state.get("is_continuous", False))
            if "next_stamp_number" in state:
                self.next_stamp_number = state["next_stamp_number"]
        else:
            items_data = state
            bg_pixmap = None
            bg_rect = None
            original_image_rect = QRectF()

        cont_bg_set = set(self.continuous_page_bg_items) if (is_cont_state and self.is_continuous_mode()) else set()
        prev_blocked = self.signalsBlocked()
        self.blockSignals(True)
        try:
            for item in list(self.items()):
                if item is not self.bg_item and item not in cont_bg_set and not isinstance(item, MarginHandleItem):
                    self.removeItem(item)
            self.clearSelection()
        finally:
            self.blockSignals(prev_blocked)

        if not (is_cont_state and self.is_continuous_mode()):
            # 背景画像が同一なら再設定をスキップして高速化
            if bg_pixmap is not None and not bg_pixmap.isNull():
                if self.bg_item is None:
                    self.bg_item = self.addPixmap(bg_pixmap)
                    self.bg_item.setZValue(-1.0)
                    self.bg_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                elif self.bg_item.pixmap().cacheKey() != bg_pixmap.cacheKey():
                    self.bg_item.setPixmap(bg_pixmap)
            if bg_rect is not None and not bg_rect.isEmpty() and bg_rect != self.sceneRect():
                self.setSceneRect(bg_rect)
            self.original_image_rect = QRectF(original_image_rect)

        for i, data in enumerate(items_data):
            new_item = self._create_item_from_dict(data)
            if new_item is not None:
                new_item.setZValue(float(i + 1))
                self.addItem(new_item)

        self.update_margin_handles()
        self.invalidate_handles()

    def _cancel_transient_operations(self):
        """一時的なテキスト配置・描画・リサイズ状態を安全に解除する"""
        if self.pending_text_item is not None:
            if self.pending_text_item.scene() is self:
                self.removeItem(self.pending_text_item)
            self.pending_text_item = None
        if self.temp_item is not None:
            if self.temp_item.scene() is self:
                self.removeItem(self.temp_item)
            self.temp_item = None
        self.start_point = None
        self.current_path = None
        self._last_freehand_point = None
        self._callout_drag_tip = None
        self.resizing_item = None
        self.resize_mode = None
        self.shape_anchor = None
        self.initial_path = None
        self.initial_rect = None
        self.start_scene_rect = None
        self._drag_initial_positions.clear()
        self._rotate_center_scene = None
        self._is_erasing = False
        self._erased_in_stroke = False
        self.was_modified = False
        self.clear_crop_selection()
        self.clear_eyedropper()
        self.clear_eraser_cursor()

    def _compute_crop_dirty_rect(self, cr):
        if cr is None or cr.isEmpty():
            return QRectF()
        s = self.get_view_scale()
        return cr.adjusted(-28.0 / s, -48.0 / s, max(28.0 / s, 180.0 / s), 48.0 / s)

    def clear_crop_selection(self):
        had = self.crop_rect is not None
        self.crop_rect = None
        self._crop_drag_mode = None
        self._crop_drag_start = None
        self._crop_orig_rect = None
        self._last_crop_dirty_rect = QRectF()
        if had:
            self.cropSelectionChanged.emit(False)
            self.invalidate(self.sceneRect(), QGraphicsScene.SceneLayer.ForegroundLayer)

    def set_eyedropper_image(self, image=None):
        """スポイト状態を初期化する（実際のスナップショットは初回サンプル時にオンデマンド生成）"""
        self._eyedropper_image = image
        self._eyedropper_origin = QPointF()
        self._eyedropper_last_px = None
        self._eyedropper_last_color = None
        self._eyedropper_hover_pos = None
        self._eyedropper_hover_color = None
        self._last_eyedropper_rect = QRectF()

    def clear_eyedropper(self):
        had = not self._last_eyedropper_rect.isEmpty() or self._eyedropper_hover_pos is not None
        dirty = QRectF(self._last_eyedropper_rect)
        self._eyedropper_image = None
        self._eyedropper_origin = QPointF()
        self._eyedropper_last_px = None
        self._eyedropper_last_color = None
        self._eyedropper_hover_pos = None
        self._eyedropper_hover_color = None
        self._last_eyedropper_rect = QRectF()
        if had:
            target = dirty if not dirty.isEmpty() else self.sceneRect()
            self.invalidate(target, QGraphicsScene.SceneLayer.ForegroundLayer)

    def clear_eraser_cursor(self):
        had = not self._last_eraser_rect.isEmpty() or self._eraser_hover_pos is not None
        dirty = QRectF(self._last_eraser_rect)
        self._eraser_hover_pos = None
        self._last_eraser_rect = QRectF()
        if had:
            target = dirty if not dirty.isEmpty() else self.sceneRect()
            self.invalidate(target, QGraphicsScene.SceneLayer.ForegroundLayer)

    def _eraser_scene_radius(self):
        return max(10.0, self.pen_width * 1.6) / self.get_view_scale()

    def _erase_at(self, scene_pos):
        """消しゴム円と交差する注釈アイテムを検出して消去する"""
        rad = self._eraser_scene_radius()
        hit_rect = QRectF(scene_pos.x() - rad, scene_pos.y() - rad, rad * 2.0, rad * 2.0)
        hit_path = QPainterPath()
        hit_path.addEllipse(hit_rect)
        erased = False
        for item in list(self.annotation_items()):
            if not isinstance(item, SpotlightItem) and not item.sceneBoundingRect().intersects(hit_rect):
                continue
            local_hit = item.mapFromScene(hit_path)
            if item.shape().intersects(local_hit):
                self.removeItem(item)
                erased = True
        if erased:
            self._erased_in_stroke = True
            self.has_unsaved_changes = True
        return erased

    def prune_outside_annotations(self):
        """トリミングや余白縮小後にキャンバス領域外へ完全に外れた注釈を除去する"""
        sr = self.sceneRect()
        if sr.isEmpty():
            return 0
        removed = 0
        for item in self.annotation_items():
            if isinstance(item, (SpotlightItem, MagnifierItem)):
                item_rect = item.mapRectToScene(item.rect())
            else:
                item_rect = item.sceneBoundingRect()
            if not sr.intersects(item_rect):
                self.removeItem(item)
                removed += 1
        return removed

    def remember_recent_text(self, text):
        t = (text or "").strip()
        if not t:
            return
        self.recent_texts = [x for x in self.recent_texts if x != t]
        self.recent_texts.insert(0, t)
        self.recent_texts = self.recent_texts[:6]

    def mark_as_saved(self):
        """現在のUndo先端状態を保存済みとして記録する"""
        if self.undo_stack:
            self._saved_state_id = self.undo_stack[-1].get("_id")
        self.has_unsaved_changes = False
        self.stateChanged.emit()

    def _sync_unsaved_from_stack(self):
        if self.undo_stack and self._saved_state_id is not None:
            self.has_unsaved_changes = (self.undo_stack[-1].get("_id") != self._saved_state_id)
        else:
            self.has_unsaved_changes = True

    def can_undo(self):
        return len(self.undo_stack) > 1

    def can_redo(self):
        return len(self.redo_stack) > 0

    def _estimate_undo_bytes(self):
        """Undoスタック内の重複を除いたピクスマップ総メモリ使用量(概算バイト)をキャッシュ付きで算出する"""
        seen = set()
        total = 0
        size_cache = self._pix_size_cache
        if len(size_cache) > 512:
            size_cache.clear()
        for st in self.undo_stack:
            if not isinstance(st, dict):
                continue
            bg = st.get("bg_pixmap")
            if isinstance(bg, QPixmap) and not bg.isNull():
                k = bg.cacheKey()
                if k not in seen:
                    seen.add(k)
                    sz = size_cache.get(k)
                    if sz is None:
                        sz = bg.width() * bg.height() * 4
                        size_cache[k] = sz
                    total += sz
            for it in st.get("items", ()):
                pix = it.get("pixmap")
                if isinstance(pix, QPixmap) and not pix.isNull():
                    k = pix.cacheKey()
                    if k not in seen:
                        seen.add(k)
                        sz = size_cache.get(k)
                        if sz is None:
                            sz = pix.width() * pix.height() * 4
                            size_cache[k] = sz
                        total += sz
        return total

    def save_state(self):
        """操作のたびに状態をスタックに保存（ステップ数＋メモリ上限の二重ガード）"""
        state = self.get_scene_state()
        self._state_id_counter += 1
        state["_id"] = self._state_id_counter
        self.undo_stack.append(state)
        self.redo_stack.clear()
        while len(self.undo_stack) > MAX_UNDO_STEPS:
            self.undo_stack.pop(0)
        while len(self.undo_stack) > 5 and self._estimate_undo_bytes() > MAX_UNDO_MEMORY_BYTES:
            self.undo_stack.pop(0)
        self.stateChanged.emit()

    def undo(self):
        """元に戻す"""
        if len(self.undo_stack) > 1:
            self.redo_stack.append(self.undo_stack.pop())
            self.restore_scene_state(self.undo_stack[-1])
            self._sync_unsaved_from_stack()
            self.stateChanged.emit()

    def redo(self):
        """やり直す"""
        if self.redo_stack:
            state = self.redo_stack.pop()
            self.undo_stack.append(state)
            self.restore_scene_state(state)
            self._sync_unsaved_from_stack()
            self.stateChanged.emit()

    def set_background(self, pixmap, reset_stamp_counter=True):
        self._cancel_transient_operations()
        self.clear_margin_handles()
        self.continuous_page_rects = []
        self.continuous_page_bg_items = []
        self._continuous_page_tops = []
        self._continuous_page_bottoms = []
        self._pix_size_cache.clear()
        self.clear()
        self.bg_item = self.addPixmap(pixmap)
        self.bg_item.setZValue(-1.0)
        self.bg_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setSceneRect(QRectF(pixmap.rect()))

        self.original_image_rect = QRectF(0, 0, pixmap.width(), pixmap.height())
        if reset_stamp_counter:
            self.next_stamp_number = 1

        self.undo_stack.clear()
        self.redo_stack.clear()
        self.save_state()
        self.mark_as_saved()
        self.update_margin_handles()

    def set_continuous_pages(self, page_rects, page_pixmaps, scene_rect, items_with_offsets, is_modified=False, next_stamp_number=None):
        """複数ページを1つのシーンへ縦連結して連続スクロール表示を構築する"""
        self._cancel_transient_operations()
        self.clear_margin_handles()
        self.clear()
        self.continuous_page_rects = [QRectF(r) for r in page_rects]
        self.continuous_page_bg_items = []
        self._sync_continuous_page_index()

        for r, pix in zip(self.continuous_page_rects, page_pixmaps, strict=False):
            bg_it = self.addPixmap(pix if (pix is not None and not pix.isNull()) else QPixmap())
            bg_it.setPos(r.topLeft())
            bg_it.setZValue(-1.0)
            bg_it.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self.continuous_page_bg_items.append(bg_it)

        self.bg_item = self.continuous_page_bg_items[0] if self.continuous_page_bg_items else None
        self.setSceneRect(QRectF(scene_rect))
        self.original_image_rect = QRectF(scene_rect)
        if next_stamp_number is not None:
            self.next_stamp_number = max(1, int(next_stamp_number))

        z = 1.0
        for data, offset_pt in items_with_offsets:
            new_item = self._create_item_from_dict(data)
            if new_item is not None:
                new_item.moveBy(offset_pt.x(), offset_pt.y())
                new_item.setZValue(z)
                z += 1.0
                self.addItem(new_item)

        self.undo_stack.clear()
        self.redo_stack.clear()
        self.save_state()
        if is_modified:
            self._saved_state_id = None
            self.has_unsaved_changes = True
        else:
            self.mark_as_saved()
        self.stateChanged.emit()

    def load_state_as_clean(self, state, is_modified=False):
        """PDFの別ページなどキャッシュ済み状態をシーンへ復元する"""
        self._cancel_transient_operations()
        self.clear_margin_handles()
        self.continuous_page_rects = []
        self.continuous_page_bg_items = []
        self._continuous_page_tops = []
        self._continuous_page_bottoms = []
        self.clear()
        self.bg_item = None
        self.restore_scene_state(state)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.save_state()
        if is_modified:
            self._saved_state_id = None
            self.has_unsaved_changes = True
        else:
            self.mark_as_saved()
        self.stateChanged.emit()

    def update_margin_handles(self):
        """現在のツールモードとズーム倍率に応じて余白ドラッグハンドルを同期配置する"""
        self.clear_margin_handles()
        if self.current_tool == "margin" and self.bg_item:
            r = self.sceneRect()
            scale = self.get_view_scale()
            thickness = max(12.0, min(80.0, 16.0 / scale))
            half = thickness * 0.5

            top_h = MarginHandleItem("top", QRectF(r.left(), r.top() - half, r.width(), thickness), self)
            bot_h = MarginHandleItem("bottom", QRectF(r.left(), r.bottom() - half, r.width(), thickness), self)
            left_h = MarginHandleItem("left", QRectF(r.left() - half, r.top(), thickness, r.height()), self)
            right_h = MarginHandleItem("right", QRectF(r.right() - half, r.top(), thickness, r.height()), self)

            for h in (top_h, bot_h, left_h, right_h):
                self.addItem(h)
                self.margin_handles.append(h)

    def clear_margin_handles(self):
        """一時的な余白ドラッグハンドルとプレビュー枠をシーンから消去する"""
        for h in self.margin_handles:
            h.cleanup_preview()
            if h.scene() is self:
                self.removeItem(h)
        self.margin_handles.clear()

    def set_margin_handles_visible(self, visible):
        for h in self.margin_handles:
            h.setVisible(visible)

    def _get_badge_font(self, pt_size):
        """オーバーレイバッジ用のQFontとQFontMetricsFをキャッシュ付きで返す"""
        key = round(max(5.0, float(pt_size)), 1)
        cached = self._badge_font_cache.get(key)
        if cached is not None:
            return cached
        font = QFont(DEFAULT_FONT_FAMILY)
        font.setPointSizeF(key)
        font.setBold(True)
        entry = (font, QFontMetricsF(font))
        if len(self._badge_font_cache) >= 64:
            self._badge_font_cache.clear()
        self._badge_font_cache[key] = entry
        return entry

    def _get_item_handles(self, item, rot_points=None):
        """選択アイテムごとのリサイズハンドル座標とカーソル種別を返す"""
        handles = []
        if isinstance(item, CustomPixmapItem):
            r = item.rect()
            handles = [
                ("pixmap_top_left", r.topLeft(), Qt.CursorShape.SizeFDiagCursor),
                ("pixmap_bottom_right", r.bottomRight(), Qt.CursorShape.SizeFDiagCursor),
                ("pixmap_top_right", r.topRight(), Qt.CursorShape.SizeBDiagCursor),
                ("pixmap_bottom_left", r.bottomLeft(), Qt.CursorShape.SizeBDiagCursor),
                ("pixmap_top", QPointF(r.center().x(), r.top()), Qt.CursorShape.SizeVerCursor),
                ("pixmap_bottom", QPointF(r.center().x(), r.bottom()), Qt.CursorShape.SizeVerCursor),
                ("pixmap_left", QPointF(r.left(), r.center().y()), Qt.CursorShape.SizeHorCursor),
                ("pixmap_right", QPointF(r.right(), r.center().y()), Qt.CursorShape.SizeHorCursor),
            ]
        elif isinstance(item, (CustomRectItem, CustomEllipseItem)):
            r = item.rect()
            handles = [
                ("shape_tl", r.topLeft(), Qt.CursorShape.SizeFDiagCursor),
                ("shape_tr", r.topRight(), Qt.CursorShape.SizeBDiagCursor),
                ("shape_bl", r.bottomLeft(), Qt.CursorShape.SizeBDiagCursor),
                ("shape_br", r.bottomRight(), Qt.CursorShape.SizeFDiagCursor),
            ]
        elif isinstance(item, CustomPolygonItem):
            r = item.polygon().boundingRect()
            handles = [
                ("shape_tl", r.topLeft(), Qt.CursorShape.SizeFDiagCursor),
                ("shape_tr", r.topRight(), Qt.CursorShape.SizeBDiagCursor),
                ("shape_bl", r.bottomLeft(), Qt.CursorShape.SizeBDiagCursor),
                ("shape_br", r.bottomRight(), Qt.CursorShape.SizeFDiagCursor),
            ]
        elif isinstance(item, CustomPathItem):
            r = item.path().boundingRect()
            handles = [
                ("path_tl", r.topLeft(), Qt.CursorShape.SizeFDiagCursor),
                ("path_tr", r.topRight(), Qt.CursorShape.SizeBDiagCursor),
                ("path_bl", r.bottomLeft(), Qt.CursorShape.SizeBDiagCursor),
                ("path_br", r.bottomRight(), Qt.CursorShape.SizeFDiagCursor),
            ]
        elif isinstance(item, CustomLineItem):
            handles = [
                ("line_p1", item.line().p1(), Qt.CursorShape.CrossCursor),
                ("line_p2", item.line().p2(), Qt.CursorShape.CrossCursor),
            ]
        elif isinstance(item, CurvedArrowItem):
            handles = [
                ("curve_p1", item.p1(), Qt.CursorShape.CrossCursor),
                ("curve_ctrl", item.handle_point(), Qt.CursorShape.SizeAllCursor),
                ("curve_p2", item.p2(), Qt.CursorShape.CrossCursor),
            ]
        elif isinstance(item, CustomTextItem):
            handles = [("text_scale", item.boundingRect().bottomRight(), Qt.CursorShape.SizeFDiagCursor)]
        elif isinstance(item, NumberStampItem):
            rad = item.radius()
            handles = [("stamp_radius", QPointF(rad, rad), Qt.CursorShape.SizeFDiagCursor)]
        elif isinstance(item, LabelStampItem):
            handles = [("label_stamp_scale", item.box_rect().bottomRight(), Qt.CursorShape.SizeFDiagCursor)]
        elif isinstance(item, CalloutItem):
            r = item.box_rect()
            handles = [
                ("callout_tip", item.tip_point(), Qt.CursorShape.CrossCursor),
                ("callout_tl", r.topLeft(), Qt.CursorShape.SizeFDiagCursor),
                ("callout_tr", r.topRight(), Qt.CursorShape.SizeBDiagCursor),
                ("callout_bl", r.bottomLeft(), Qt.CursorShape.SizeBDiagCursor),
                ("callout_br", r.bottomRight(), Qt.CursorShape.SizeFDiagCursor),
            ]
        elif isinstance(item, SpotlightItem):
            r = item.rect()
            handles = [
                ("shape_tl", r.topLeft(), Qt.CursorShape.SizeFDiagCursor),
                ("shape_tr", r.topRight(), Qt.CursorShape.SizeBDiagCursor),
                ("shape_bl", r.bottomLeft(), Qt.CursorShape.SizeBDiagCursor),
                ("shape_br", r.bottomRight(), Qt.CursorShape.SizeFDiagCursor),
            ]
        elif isinstance(item, MagnifierItem):
            r = item.rect()
            off = item.source_offset()
            src_handle = (
                item.source_point()
                if math.hypot(off.x(), off.y()) > 2.0
                else QPointF(r.center().x(), r.bottom())
            )
            handles = [
                ("magnifier_src", src_handle, Qt.CursorShape.CrossCursor),
                ("shape_tl", r.topLeft(), Qt.CursorShape.SizeFDiagCursor),
                ("shape_tr", r.topRight(), Qt.CursorShape.SizeBDiagCursor),
                ("shape_bl", r.bottomLeft(), Qt.CursorShape.SizeBDiagCursor),
                ("shape_br", r.bottomRight(), Qt.CursorShape.SizeFDiagCursor),
            ]

        if handles and self._is_rotatable_item(item):
            if rot_points is None:
                rot_points = self._get_rotation_handle_points(item)
            handles.append(("rotate", rot_points[1], Qt.CursorShape.OpenHandCursor))
        return handles

    def drawForeground(self, painter, rect):
        """補助グリッドおよび選択アイテムのサイズ変更用ハンドルを描画"""
        super().drawForeground(painter, rect)
        if self._is_exporting:
            return

        # 補助グリッド（表示ONかつキャンバスが存在するときのみ）
        if self.show_grid and self.bg_item and not self.sceneRect().isEmpty():
            sr = self.sceneRect()
            clip = sr.intersected(rect)
            if not clip.isEmpty():
                step = max(10, int(self.grid_size))
                painter.save()
                grid_pen = QPen(QColor(0, 95, 184, 55), 0, Qt.PenStyle.DotLine)
                painter.setPen(grid_pen)
                x = math.floor(clip.left() / step) * step
                while x <= clip.right():
                    if sr.left() <= x <= sr.right():
                        painter.drawLine(QPointF(x, clip.top()), QPointF(x, clip.bottom()))
                    x += step
                y = math.floor(clip.top() / step) * step
                while y <= clip.bottom():
                    if sr.top() <= y <= sr.bottom():
                        painter.drawLine(QPointF(clip.left(), y), QPointF(clip.right(), y))
                    y += step
                painter.restore()

        if self.current_tool == "crop" and self.bg_item and not self.sceneRect().isEmpty():
            sr = self.sceneRect()
            scale = self.get_view_scale()
            painter.save()
            if self.crop_rect is not None and not self.crop_rect.isEmpty():
                cr = self.crop_rect.intersected(sr)
                dim = QPainterPath()
                dim.setFillRule(Qt.FillRule.OddEvenFill)
                dim.addRect(sr)
                dim.addRect(cr)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(self._CROP_DIM_BRUSH)
                painter.drawPath(dim)

                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(Qt.GlobalColor.white, 2.0 / scale))
                painter.drawRect(cr)
                painter.setPen(QPen(QColor(0, 120, 255), 1.5 / scale, Qt.PenStyle.DashLine))
                painter.drawRect(cr)

                hs = 10.0 / scale
                half = hs * 0.5
                painter.setBrush(self._HANDLE_BLUE_BRUSH)
                painter.setPen(QPen(Qt.GlobalColor.white, 1.5 / scale))
                for pt in (cr.topLeft(), cr.topRight(), cr.bottomLeft(), cr.bottomRight()):
                    painter.drawRect(QRectF(pt.x() - half, pt.y() - half, hs, hs))

                # 選択サイズバッジ
                size_text = f"{round(cr.width())} × {round(cr.height())} px"
                font, fm = self._get_badge_font(max(6.0, 10.0 / scale))
                painter.setFont(font)
                tw = fm.horizontalAdvance(size_text) + 12.0 / scale
                th = fm.height() + 6.0 / scale
                bx = cr.left()
                by = cr.top() - th - 4.0 / scale
                if by < sr.top():
                    by = cr.top() + 4.0 / scale
                badge = QRectF(bx, by, tw, th)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(self._CROP_BADGE_BRUSH)
                painter.drawRoundedRect(badge, 3.0 / scale, 3.0 / scale)
                painter.setPen(QPen(Qt.GlobalColor.white))
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, size_text)
            painter.restore()
            return

        if self.current_tool == "eyedropper" and self._eyedropper_hover_pos is not None and self._eyedropper_hover_color is not None:
            scale = self.get_view_scale()
            p = self._eyedropper_hover_pos
            c = self._eyedropper_hover_color
            off = 16.0 / scale
            box_w = 96.0 / scale
            box_h = 28.0 / scale
            box = QRectF(p.x() + off, p.y() - box_h - 6.0 / scale, box_w, box_h)
            painter.save()
            painter.setBrush(self._EYE_BG_BRUSH)
            painter.setPen(QPen(QColor("#555555"), 1.0 / scale))
            painter.drawRoundedRect(box, 4.0 / scale, 4.0 / scale)
            sw = 18.0 / scale
            swatch = QRectF(box.left() + 5.0 / scale, box.top() + 5.0 / scale, sw, sw)
            painter.setBrush(c)
            painter.drawRect(swatch)
            font, _ = self._get_badge_font(max(5.0, 8.5 / scale))
            painter.setFont(font)
            painter.setPen(QPen(QColor("#222222")))
            text_r = QRectF(swatch.right() + 5.0 / scale, box.top(), box.right() - swatch.right() - 6.0 / scale, box.height())
            painter.drawText(text_r, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), c.name().upper())
            painter.restore()
            return

        if self.current_tool == "eraser" and self._eraser_hover_pos is not None:
            scale = self.get_view_scale()
            rad = self._eraser_scene_radius()
            p = self._eraser_hover_pos
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setBrush(self._ERASER_FILL_BRUSH)
            painter.setPen(QPen(QColor("#FFFFFF"), 2.5 / scale))
            painter.drawEllipse(p, rad, rad)
            painter.setPen(QPen(QColor("#E53935"), 1.5 / scale, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(p, rad, rad)
            painter.restore()
            return

        if self.current_tool != "select":
            return

        selected = self.selectedItems()
        if not selected:
            return

        scale = self.get_view_scale()
        handle_size = 10.0 / scale
        half = handle_size * 0.5
        white_pen = QPen(Qt.GlobalColor.white, 1.5 / scale)
        rot_line_pen = QPen(QColor("#2E7D32"), 1.5 / scale)

        painter.save()
        painter.setPen(white_pen)

        for item in selected:
            if item is self.bg_item or item is self.pending_text_item or isinstance(item, MarginHandleItem):
                continue
            rot_points = None
            if self._is_rotatable_item(item):
                rot_points = self._get_rotation_handle_points(item)
                p_anchor = item.mapToScene(rot_points[0])
                p_rot = item.mapToScene(rot_points[1])
                painter.setPen(rot_line_pen)
                painter.drawLine(p_anchor, p_rot)
            painter.setPen(white_pen)
            for mode, local_pt, _ in self._get_item_handles(item, rot_points=rot_points):
                pt = item.mapToScene(local_pt)
                if mode in ("callout_tip", "curve_ctrl"):
                    painter.setBrush(self._HANDLE_ORANGE_BRUSH)
                    painter.drawEllipse(QRectF(pt.x() - half * 1.15, pt.y() - half * 1.15, handle_size * 1.15, handle_size * 1.15))
                elif mode == "magnifier_src":
                    painter.setBrush(self._HANDLE_CYAN_BRUSH)
                    painter.drawEllipse(QRectF(pt.x() - half * 1.2, pt.y() - half * 1.2, handle_size * 1.2, handle_size * 1.2))
                elif mode == "rotate":
                    r_size = handle_size * 1.2
                    r_half = r_size * 0.5
                    painter.setBrush(self._HANDLE_GREEN_BRUSH)
                    painter.drawEllipse(QRectF(pt.x() - r_half, pt.y() - r_half, r_size, r_size))
                    if self.resizing_item is item and self.resize_mode == "rotate":
                        ang = item.rotation() % 360.0
                        if ang > 180.0:
                            ang -= 360.0
                        angle_text = f"{round(ang)}°"
                        font, fm = self._get_badge_font(max(6.0, 9.0 / scale))
                        painter.setFont(font)
                        tw = fm.horizontalAdvance(angle_text) + 10.0 / scale
                        th = fm.height() + 4.0 / scale
                        badge = QRectF(pt.x() + 10.0 / scale, pt.y() - th * 0.5, tw, th)
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(self._ROTATE_BADGE_BRUSH)
                        painter.drawRoundedRect(badge, 3.0 / scale, 3.0 / scale)
                        painter.setPen(QPen(Qt.GlobalColor.white))
                        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, angle_text)
                        painter.setPen(white_pen)
                else:
                    painter.setBrush(self._HANDLE_BLUE_BRUSH)
                    painter.drawRect(QRectF(pt.x() - half, pt.y() - half, handle_size, handle_size))
        painter.restore()

    def _capture_effect_region(self, scene_rect, effect="mosaic"):
        """指定矩形領域の現在キャンバス表示をモザイクまたはぼかし画像化する"""
        w = max(1, int(round(scene_rect.width())))
        h = max(1, int(round(scene_rect.height())))
        if w < 2 or h < 2:
            return QPixmap()

        prev_temp = self.temp_item
        prev_export = self._is_exporting
        if prev_temp is not None:
            prev_temp.setVisible(False)
        self._is_exporting = True
        self.set_margin_handles_visible(False)

        img = QImage(w, h, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.white)
        painter = QPainter(img)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            self.render(painter, QRectF(0, 0, w, h), scene_rect)
        finally:
            painter.end()
            self._is_exporting = prev_export
            self.set_margin_handles_visible(True)
            if prev_temp is not None:
                prev_temp.setVisible(True)

        src_pix = QPixmap.fromImage(img)
        if effect == "blur":
            strength = max(8, int(round(self.pen_width * 2.2)))
            return create_blur_pixmap(src_pix, strength=strength)
        block_size = max(8, int(round(self.pen_width * 2.5)))
        return create_mosaic_pixmap(src_pix, block_size=block_size)

    def _capture_mosaic_region(self, scene_rect):
        return self._capture_effect_region(scene_rect, effect="mosaic")

    def _build_text_item(self, text, want_bg=False):
        """現在のスタイル設定からCustomTextItemを生成する共通ヘルパー"""
        font = QFont(self.current_font_family)
        font.setPointSizeF(max(4.0, self.current_font_size))
        font.setBold(self.current_font_bold)
        font.setItalic(self.current_font_italic)

        if want_bg:
            bg_color = QColor(self.current_brush_color)
            if self.current_fill_mode == 2 and bg_color.alpha() == 255:
                bg_color.setAlpha(95)
            brush = QBrush(bg_color)
            pen = QPen(self.current_pen_color)
            pen.setWidthF(self.pen_width)
            pen.setStyle(self.current_pen_style)
        else:
            brush = QBrush(Qt.BrushStyle.NoBrush)
            pen = QPen(Qt.PenStyle.NoPen)

        text_item = CustomTextItem(text)
        text_item.setFont(font)
        text_item.setDefaultTextColor(self.current_text_color)
        text_item.setBrush(brush)
        text_item.setPen(pen)
        text_item.setZValue(self.get_next_z_value())
        return text_item

    def mousePressEvent(self, event):
        # プレビュー中のテキスト配置確定/キャンセル（確定後も文字ツールに留まり連続配置可能）
        if self.current_tool == "text":
            if self.pending_text_item is not None:
                if event.button() == Qt.MouseButton.LeftButton:
                    self.pending_text_item.setPos(event.scenePos())
                    self.pending_text_item = None
                    self.temp_item = None
                    self.start_point = None
                    self.has_unsaved_changes = True
                    self.save_state()
                    self.clearSelection()
                    self.invalidate_handles()
                    event.accept()
                    return
                if event.button() == Qt.MouseButton.RightButton:
                    self.removeItem(self.pending_text_item)
                    self.pending_text_item = None
                    if hasattr(self.parent(), "set_tool"):
                        self.parent().set_tool("select")
                    event.accept()
                    return
            else:
                if event.button() == Qt.MouseButton.LeftButton:
                    click_pos = event.scenePos()
                    self.temp_item = None
                    self.start_point = None
                    dlg = QuickTextDialog(
                        self.parent(),
                        title="テキスト入力",
                        prompt="クリック位置に配置する文字を入力してください (Ctrl+Enterで確定):",
                        recent_texts=self.recent_texts,
                        show_bg_option=True,
                        initial_bg_checked=self.use_fill,
                    )
                    if dlg.exec() == QDialog.DialogCode.Accepted and dlg.get_text():
                        text = dlg.get_text()
                        self.remember_recent_text(text)
                        text_item = self._build_text_item(text, want_bg=dlg.want_background())
                        text_item.setPos(click_pos)
                        self.addItem(text_item)
                        self.has_unsaved_changes = True
                        self.save_state()
                        self.clearSelection()
                        self.invalidate_handles()
                    event.accept()
                    return
                if event.button() == Qt.MouseButton.RightButton:
                    if hasattr(self.parent(), "set_tool"):
                        self.parent().set_tool("select")
                    event.accept()
                    return

        if self.current_tool == "margin":
            super().mousePressEvent(event)
            return

        if self.current_tool == "eraser":
            if event.button() == Qt.MouseButton.LeftButton:
                self._is_erasing = True
                self._erased_in_stroke = False
                self._erase_at(event.scenePos())
                event.accept()
            return

        if self.current_tool == "eyedropper":
            color = self._sample_eyedropper_color(event.scenePos())
            if color is not None:
                shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                target = "brush" if (event.button() == Qt.MouseButton.RightButton or shift) else "pen"
                main_win = self.parent()
                if hasattr(main_win, "apply_eyedropper_color"):
                    main_win.apply_eyedropper_color(color, target)
            event.accept()
            return

        if self.current_tool == "crop":
            if event.button() == Qt.MouseButton.RightButton:
                self.clear_crop_selection()
                event.accept()
                return
            if event.button() == Qt.MouseButton.LeftButton and self.bg_item:
                pos = event.scenePos()
                sr = self.sceneRect()
                clamped = QPointF(max(sr.left(), min(sr.right(), pos.x())), max(sr.top(), min(sr.bottom(), pos.y())))
                self._crop_drag_start = clamped
                handle_area = 16.0 / self.get_view_scale()

                mode = "new"
                if self.crop_rect is not None and not self.crop_rect.isEmpty():
                    cr = self.crop_rect
                    corners = [
                        ("tl", cr.topLeft()),
                        ("tr", cr.topRight()),
                        ("bl", cr.bottomLeft()),
                        ("br", cr.bottomRight()),
                    ]
                    for m, pt in corners:
                        if (pos - pt).manhattanLength() < handle_area:
                            mode = m
                            break
                    if mode == "new" and cr.contains(pos):
                        mode = "move"

                self._crop_drag_mode = mode
                had_existing_crop = self.crop_rect is not None and not self.crop_rect.isEmpty()
                if mode == "new":
                    self.crop_rect = QRectF(clamped, clamped)
                    self._crop_orig_rect = QRectF(self.crop_rect)
                else:
                    self._crop_orig_rect = QRectF(self.crop_rect)
                self._last_crop_dirty_rect = self._compute_crop_dirty_rect(self.crop_rect)
                self.cropSelectionChanged.emit(False)
                if not had_existing_crop or mode == "new":
                    self.invalidate(sr, QGraphicsScene.SceneLayer.ForegroundLayer)
                else:
                    self.invalidate(self._last_crop_dirty_rect, QGraphicsScene.SceneLayer.ForegroundLayer)
                event.accept()
            return

        if self.current_tool == "select":
            if event.button() == Qt.MouseButton.RightButton:
                super().mousePressEvent(event)
                return

            pos = event.scenePos()
            self.resizing_item = None
            self.resize_mode = None
            self.was_modified = False

            handle_area = 16.0 / self.get_view_scale()
            for item in self.selectedItems():
                if item == self.bg_item or isinstance(item, MarginHandleItem):
                    continue
                for mode, local_pt, _ in self._get_item_handles(item):
                    pt = item.mapToScene(local_pt)
                    if (pos - pt).manhattanLength() < handle_area:
                        self.resizing_item = item
                        self.resize_mode = mode
                        if mode.startswith("pixmap_"):
                            self._pixmap_init_rect = QRectF(item.rect())
                            self._pixmap_to_scene = QTransform(item.sceneTransform())
                            inv_t, ok = self._pixmap_to_scene.inverted()
                            self._scene_to_pixmap = inv_t if ok else QTransform()
                        elif mode in ("shape_br", "shape_tl", "shape_tr", "shape_bl"):
                            src_rect = item.polygon().boundingRect() if isinstance(item, CustomPolygonItem) else item.rect()
                            anchors = {
                                "shape_br": src_rect.topLeft(),
                                "shape_tl": src_rect.bottomRight(),
                                "shape_tr": src_rect.bottomLeft(),
                                "shape_bl": src_rect.topRight(),
                            }
                            self.shape_anchor = anchors[mode]
                        elif mode == "callout_tl":
                            self.shape_anchor = item.box_rect().bottomRight()
                        elif mode == "callout_tr":
                            self.shape_anchor = item.box_rect().bottomLeft()
                        elif mode == "callout_bl":
                            self.shape_anchor = item.box_rect().topRight()
                        elif mode == "callout_br":
                            self.shape_anchor = item.box_rect().topLeft()
                        elif mode in ("path_br", "path_tl", "path_tr", "path_bl"):
                            pr = item.path().boundingRect()
                            anchors = {
                                "path_br": pr.topLeft(),
                                "path_tl": pr.bottomRight(),
                                "path_tr": pr.bottomLeft(),
                                "path_bl": pr.topRight(),
                            }
                            self.shape_anchor = anchors[mode]
                            self.initial_path = QPainterPath(item.path())
                            self.initial_rect = QRectF(pr)
                        elif mode == "rotate":
                            self._ensure_rotation_origin(item)
                            center_scene = item.mapToScene(item.transformOriginPoint())
                            self._rotate_center_scene = center_scene
                            self._rotate_start_angle = math.degrees(
                                math.atan2(pos.y() - center_scene.y(), pos.x() - center_scene.x())
                            )
                            self._rotate_initial_rotation = item.rotation()
                            if self.views():
                                self.views()[0].viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                        elif mode == "text_scale":
                            self.initial_scale = item.scale()
                            self.start_point = pos
                            self._text_anchor_scene = item.mapToScene(QPointF(0.0, 0.0))
                            br = item.boundingRect()
                            self._text_base_size = QPointF(max(1.0, br.width()), max(1.0, br.height()))
                        elif mode == "label_stamp_scale":
                            self.initial_scale = item.scale_factor()
                            lp = item.mapFromScene(pos)
                            self._label_init_dist = max(4.0, math.hypot(lp.x(), lp.y()))
                        event.accept()
                        return

            super().mousePressEvent(event)
            # 実際の移動有無を正確に判定するため初期位置を記録
            self._drag_initial_positions = {
                it: QPointF(it.pos())
                for it in self.selectedItems()
                if it != self.bg_item and not isinstance(it, MarginHandleItem)
            }
            return

        if event.button() == Qt.MouseButton.LeftButton:
            self.start_point = event.scenePos()

            # 吹き出し（コールアウト）ドラッグ開始（始点＝指す先、終点＝吹き出しボックス）
            if self.current_tool == "callout":
                self._callout_drag_tip = QPointF(self.start_point)
                pen = QPen(self.current_pen_color)
                pen.setWidthF(max(2.0, min(self.pen_width, 8.0)))
                pen.setStyle(self.current_pen_style)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                bg_c = QColor(self.current_brush_color) if self.use_fill else QColor(Qt.GlobalColor.white)
                font = QFont(self.current_font_family)
                font.setPointSizeF(max(8.0, self.current_font_size))
                font.setBold(self.current_font_bold)
                font.setItalic(self.current_font_italic)
                init_box = QRectF(self.start_point.x() + 20.0, self.start_point.y() - 70.0, 140.0, 50.0)
                self.temp_item = CalloutItem(
                    init_box, self._callout_drag_tip, "コメント",
                    font, self.current_text_color, pen, QBrush(bg_c)
                )
                self.temp_item.setZValue(self.get_next_z_value())
                self.addItem(self.temp_item)
                return

            # 連番スタンプは1クリックで即配置
            if self.current_tool == "shape" and self.current_shape_type == "stamp":
                radius = max(14.0, min(60.0, self.current_font_size * 0.85))
                stamp = NumberStampItem(
                    self.next_stamp_number,
                    radius=radius,
                    bg_color=self.current_pen_color,
                    text_color=QColor("#FFFFFF")
                )
                stamp.setPos(self.start_point)
                stamp.setZValue(self.get_next_z_value())
                self.addItem(stamp)
                self.next_stamp_number += 1
                self.has_unsaved_changes = True
                self.save_state()
                self.start_point = None
                event.accept()
                return

            # 定型ラベルスタンプも1クリックで即配置
            if self.current_tool == "shape" and self.current_shape_type == "label_stamp":
                lbl, bg_hex, txt_hex = self.current_label_stamp
                sf = max(0.7, min(2.6, self.current_font_size / 22.0))
                lstamp = LabelStampItem(lbl, bg_color=bg_hex, text_color=txt_hex, scale_factor=sf)
                lstamp.setPos(self.start_point)
                lstamp.setZValue(self.get_next_z_value())
                self.addItem(lstamp)
                self.has_unsaved_changes = True
                self.save_state()
                self.start_point = None
                event.accept()
                return

            pen = QPen(self.current_pen_color)
            pen.setWidthF(self.pen_width)
            pen.setStyle(self.current_pen_style)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

            brush = self.get_current_brush()

            if self.current_tool == "line":
                if self.current_line_type == "line":
                    self.temp_item = CustomLineItem(QLineF(self.start_point, self.start_point), pen)
                elif self.current_line_type == "arrow":
                    self.temp_item = ArrowItem(QLineF(self.start_point, self.start_point), pen, double_ended=False)
                elif self.current_line_type == "double_arrow":
                    self.temp_item = ArrowItem(QLineF(self.start_point, self.start_point), pen, double_ended=True)
                elif self.current_line_type in ("curve_arrow", "elbow_arrow"):
                    self.temp_item = CurvedArrowItem(
                        self.start_point,
                        self.start_point,
                        pen=pen,
                        elbow=(self.current_line_type == "elbow_arrow"),
                        double_ended=False,
                    )
                elif self.current_line_type in ("freehand", "marker"):
                    draw_pen = QPen(pen)
                    if self.current_line_type == "marker":
                        mc = QColor(self.current_pen_color)
                        mc.setAlpha(95)
                        draw_pen.setColor(mc)
                        draw_pen.setWidthF(max(self.pen_width * 2.5, 16.0))
                        draw_pen.setStyle(Qt.PenStyle.SolidLine)
                    self.current_path = QPainterPath(self.start_point)
                    self._last_freehand_point = self.start_point
                    self.temp_item = CustomPathItem(self.current_path, draw_pen)
                    if self.current_line_type == "freehand":
                        self.temp_item.setBrush(brush)
                if self.temp_item is not None:
                    self.temp_item.setZValue(self.get_next_z_value())
                    self.addItem(self.temp_item)

            elif self.current_tool == "shape":
                if self.current_shape_type == "rect":
                    self.temp_item = CustomRectItem(QRectF(self.start_point, self.start_point), pen, corner_radius=0.0)
                    self.temp_item.setBrush(brush)
                elif self.current_shape_type == "rounded_rect":
                    self.temp_item = CustomRectItem(QRectF(self.start_point, self.start_point), pen, corner_radius=16.0)
                    self.temp_item.setBrush(brush)
                elif self.current_shape_type == "ellipse":
                    self.temp_item = CustomEllipseItem(QRectF(self.start_point, self.start_point), pen)
                    self.temp_item.setBrush(brush)
                elif self.current_shape_type == "triangle":
                    self.temp_item = CustomPolygonItem(
                        QPolygonF([self.start_point, self.start_point, self.start_point]), pen
                    )
                    self.temp_item.setBrush(brush)
                elif self.current_shape_type in PATH_SHAPES:
                    init_path = build_shape_path(self.current_shape_type, QRectF(self.start_point, self.start_point))
                    self.temp_item = CustomPathItem(init_path, pen)
                    if self.current_shape_type in CLOSED_PATH_SHAPES:
                        self.temp_item.setBrush(brush)
                elif self.current_shape_type in ("mosaic", "blur"):
                    preview_color = QColor("#005FB8") if self.current_shape_type == "mosaic" else QColor("#00897B")
                    preview_pen = QPen(preview_color, max(1.5, 2.0 / self.get_view_scale()), Qt.PenStyle.DashLine)
                    self.temp_item = CustomRectItem(QRectF(self.start_point, self.start_point), preview_pen)
                    fill_c = QColor(preview_color)
                    fill_c.setAlpha(35)
                    self.temp_item.setBrush(QBrush(fill_c))
                elif self.current_shape_type == "spotlight":
                    self.temp_item = SpotlightItem(QRectF(self.start_point, self.start_point), pen)
                elif self.current_shape_type == "magnifier":
                    self.temp_item = MagnifierItem(QRectF(self.start_point, self.start_point), pen, zoom_factor=2.0, is_circle=True)
                if self.temp_item is not None:
                    self.temp_item.setZValue(self.get_next_z_value())
                    self.addItem(self.temp_item)

    def _ensure_eyedropper_snapshot(self, sr):
        """通常解像度ではスポイト中のみ1枚のスナップショットをキャッシュしてO(1)色取得を実現する"""
        if (
            self._eyedropper_image is not None
            and abs(self._eyedropper_origin.x() - sr.left()) < 1e-6
            and abs(self._eyedropper_origin.y() - sr.top()) < 1e-6
        ):
            return True
        w = max(1, int(round(sr.width())))
        h = max(1, int(round(sr.height())))
        # 16Mピクセル（例: 4096x4096）超の超巨大画像はオンデマンド1x1レンダーへフォールバック
        if w * h > 16_777_216:
            return False
        self._eyedropper_origin = QPointF(sr.left(), sr.top())
        if (
            self.annotation_item_count() == 0
            and self.bg_item is not None
            and self.bg_item.pos().isNull()
            and self.bg_item.pixmap().width() == w
            and self.bg_item.pixmap().height() == h
            and abs(sr.left()) < 1e-6
            and abs(sr.top()) < 1e-6
        ):
            self._eyedropper_image = self.bg_item.pixmap().toImage()
            return not self._eyedropper_image.isNull()

        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(Qt.GlobalColor.white)
        prev_export = self._is_exporting
        self._is_exporting = True
        painter = QPainter(img)
        try:
            self.render(painter, QRectF(0.0, 0.0, float(w), float(h)), sr)
        finally:
            painter.end()
            self._is_exporting = prev_export
        self._eyedropper_image = img
        return True

    def _sample_eyedropper_color(self, scene_pos):
        """指定座標のピクセル色をキャッシュまたは1x1オンデマンド描画で高速取得する"""
        if self.bg_item is None:
            return None
        full_sr = self.sceneRect()
        if full_sr.isEmpty() or not full_sr.contains(scene_pos):
            return None
        sr = self.page_rect_for_point(scene_pos) if self.is_continuous_mode() else full_sr
        if sr.isEmpty() or not sr.contains(scene_pos):
            sr = full_sr
        px = int(min(max(sr.left(), math.floor(scene_pos.x())), max(sr.left(), sr.right() - 1.0)))
        py = int(min(max(sr.top(), math.floor(scene_pos.y())), max(sr.top(), sr.bottom() - 1.0)))
        if self._eyedropper_last_px == (px, py) and self._eyedropper_last_color is not None:
            return self._eyedropper_last_color

        if self._ensure_eyedropper_snapshot(sr):
            ix = max(0, min(self._eyedropper_image.width() - 1, int(px - self._eyedropper_origin.x())))
            iy = max(0, min(self._eyedropper_image.height() - 1, int(py - self._eyedropper_origin.y())))
            color = self._eyedropper_image.pixelColor(ix, iy)
        else:
            img = QImage(1, 1, QImage.Format.Format_RGB32)
            img.fill(Qt.GlobalColor.white)
            prev_export = self._is_exporting
            self._is_exporting = True
            painter = QPainter(img)
            try:
                self.render(painter, QRectF(0.0, 0.0, 1.0, 1.0), QRectF(float(px), float(py), 1.0, 1.0))
            finally:
                painter.end()
                self._is_exporting = prev_export
            color = img.pixelColor(0, 0)

        self._eyedropper_last_px = (px, py)
        self._eyedropper_last_color = color
        return color

    def mouseDoubleClickEvent(self, event):
        if self.current_tool == "crop" and self.crop_rect is not None and self.crop_rect.width() >= 10 and self.crop_rect.height() >= 10:
            main_win = self.parent()
            if hasattr(main_win, "confirm_crop"):
                main_win.confirm_crop()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        self.mouseSceneMoved.emit(event.scenePos())

        if self.current_tool == "text" and self.pending_text_item is not None:
            self.pending_text_item.setPos(event.scenePos())
            event.accept()
            return

        if self.current_tool == "margin":
            super().mouseMoveEvent(event)
            return

        if self.current_tool == "eraser":
            pos = event.scenePos()
            self._eraser_hover_pos = pos
            s = self.get_view_scale()
            rad = self._eraser_scene_radius() + 8.0 / s
            new_rect = QRectF(pos.x() - rad, pos.y() - rad, rad * 2.0, rad * 2.0)
            dirty = self._last_eraser_rect.united(new_rect) if not self._last_eraser_rect.isEmpty() else new_rect
            self._last_eraser_rect = new_rect
            self.invalidate(dirty, QGraphicsScene.SceneLayer.ForegroundLayer)
            if self._is_erasing and (event.buttons() & Qt.MouseButton.LeftButton):
                self._erase_at(pos)
            event.accept()
            return

        if self.current_tool == "eyedropper":
            pos = event.scenePos()
            color = self._sample_eyedropper_color(pos)
            self._eyedropper_hover_pos = pos if color is not None else None
            self._eyedropper_hover_color = color
            s = self.get_view_scale()
            new_rect = (
                QRectF(pos.x() - 8.0 / s, pos.y() - 48.0 / s, 132.0 / s, 56.0 / s)
                if color is not None
                else QRectF()
            )
            dirty = self._last_eyedropper_rect.united(new_rect) if not self._last_eyedropper_rect.isEmpty() else new_rect
            self._last_eyedropper_rect = new_rect
            if color is not None:
                self.statusMessageRequested.emit(
                    f"スポイト: {color.name().upper()} (R:{color.red()}, G:{color.green()}, B:{color.blue()})  "
                    f"[左クリック: 線/枠色 / 右クリック: 背景/塗色]",
                    0,
                )
            if not dirty.isEmpty():
                self.invalidate(dirty, QGraphicsScene.SceneLayer.ForegroundLayer)
            event.accept()
            return

        if self.current_tool == "crop":
            sr = self.sceneRect()
            if self._crop_drag_mode is not None and self._crop_drag_start is not None:
                pos = event.scenePos()
                clamped = QPointF(max(sr.left(), min(sr.right(), pos.x())), max(sr.top(), min(sr.bottom(), pos.y())))
                shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                if self._crop_drag_mode == "new":
                    target = snap_square_point(self._crop_drag_start, clamped) if shift_held else clamped
                    self.crop_rect = QRectF(self._crop_drag_start, target).normalized().intersected(sr)
                elif self._crop_drag_mode == "move":
                    delta = clamped - self._crop_drag_start
                    r = QRectF(self._crop_orig_rect)
                    dx = max(sr.left() - r.left(), min(sr.right() - r.right(), delta.x()))
                    dy = max(sr.top() - r.top(), min(sr.bottom() - r.bottom(), delta.y()))
                    r.translate(dx, dy)
                    self.crop_rect = r
                else:
                    anchors = {
                        "tl": self._crop_orig_rect.bottomRight(),
                        "tr": self._crop_orig_rect.bottomLeft(),
                        "bl": self._crop_orig_rect.topRight(),
                        "br": self._crop_orig_rect.topLeft(),
                    }
                    anchor = anchors[self._crop_drag_mode]
                    target = snap_square_point(anchor, clamped) if shift_held else clamped
                    self.crop_rect = QRectF(anchor, target).normalized().intersected(sr)
                new_dirty = self._compute_crop_dirty_rect(self.crop_rect)
                dirty = self._last_crop_dirty_rect.united(new_dirty) if not self._last_crop_dirty_rect.isEmpty() else sr
                self._last_crop_dirty_rect = new_dirty
                self.invalidate(dirty, QGraphicsScene.SceneLayer.ForegroundLayer)
                event.accept()
                return
            if self.crop_rect is not None and self.views():
                pos = event.scenePos()
                handle_area = 16.0 / self.get_view_scale()
                cr = self.crop_rect
                cursor = Qt.CursorShape.CrossCursor
                if (pos - cr.topLeft()).manhattanLength() < handle_area or (pos - cr.bottomRight()).manhattanLength() < handle_area:
                    cursor = Qt.CursorShape.SizeFDiagCursor
                elif (pos - cr.topRight()).manhattanLength() < handle_area or (pos - cr.bottomLeft()).manhattanLength() < handle_area:
                    cursor = Qt.CursorShape.SizeBDiagCursor
                elif cr.contains(pos):
                    cursor = Qt.CursorShape.SizeAllCursor
                vp = self.views()[0].viewport()
                if vp.cursor().shape() != cursor:
                    vp.setCursor(cursor)
            return

        if self.current_tool == "select":
            if event.buttons() == Qt.MouseButton.NoButton:
                pos = event.scenePos()
                view_scale = self.get_view_scale()
                handle_area = 16.0 / view_scale
                coarse_pad = max(handle_area, 40.0 / view_scale)
                on_handle = False
                cursor_shape = Qt.CursorShape.ArrowCursor

                for item in self.selectedItems():
                    if item is self.bg_item or isinstance(item, MarginHandleItem):
                        continue
                    if not item.sceneBoundingRect().adjusted(-coarse_pad, -coarse_pad, coarse_pad, coarse_pad).contains(pos):
                        continue
                    for _, local_pt, cursor in self._get_item_handles(item):
                        pt = item.mapToScene(local_pt)
                        if (pos - pt).manhattanLength() < handle_area:
                            on_handle = True
                            cursor_shape = cursor
                            break
                    if on_handle:
                        break

                if not on_handle:
                    transform = self.views()[0].transform() if self.views() else QTransform()
                    item_under_mouse = self.itemAt(pos, transform)
                    if item_under_mouse and item_under_mouse != self.bg_item and not isinstance(item_under_mouse, MarginHandleItem):
                        cursor_shape = (
                            Qt.CursorShape.SizeAllCursor
                            if item_under_mouse.isSelected()
                            else Qt.CursorShape.PointingHandCursor
                        )

                if self.views():
                    vp = self.views()[0].viewport()
                    if vp.cursor().shape() != cursor_shape:
                        vp.setCursor(cursor_shape)

                super().mouseMoveEvent(event)
                return

            if self.resizing_item is not None:
                pos = event.scenePos()
                item = self.resizing_item
                local_pos = item.mapFromScene(pos)
                shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

                if self.resize_mode.startswith("pixmap_"):
                    mode = self.resize_mode[len("pixmap_"):]
                    start_rect = self._pixmap_init_rect
                    p_init = self._scene_to_pixmap.map(pos)
                    r = start_rect.width() / max(1.0, start_rect.height())
                    min_dim = 8.0

                    if mode == "bottom_right":
                        anchor = start_rect.topLeft()
                        dx = p_init.x() - anchor.x()
                        dy = p_init.y() - anchor.y()
                        val = max(min_dim, abs(dx), abs(dy) * r)
                        sx = 1.0 if dx >= 0 else -1.0
                        sy = 1.0 if dy >= 0 else -1.0
                        new_init_rect = QRectF(anchor, QPointF(anchor.x() + sx * val, anchor.y() + sy * val / r)).normalized()
                    elif mode == "top_left":
                        anchor = start_rect.bottomRight()
                        dx = anchor.x() - p_init.x()
                        dy = anchor.y() - p_init.y()
                        val = max(min_dim, abs(dx), abs(dy) * r)
                        sx = 1.0 if dx >= 0 else -1.0
                        sy = 1.0 if dy >= 0 else -1.0
                        new_init_rect = QRectF(anchor, QPointF(anchor.x() - sx * val, anchor.y() - sy * val / r)).normalized()
                    elif mode == "top_right":
                        anchor = start_rect.bottomLeft()
                        dx = p_init.x() - anchor.x()
                        dy = anchor.y() - p_init.y()
                        val = max(min_dim, abs(dx), abs(dy) * r)
                        sx = 1.0 if dx >= 0 else -1.0
                        sy = 1.0 if dy >= 0 else -1.0
                        new_init_rect = QRectF(anchor, QPointF(anchor.x() + sx * val, anchor.y() - sy * val / r)).normalized()
                    elif mode == "bottom_left":
                        anchor = start_rect.topRight()
                        dx = anchor.x() - p_init.x()
                        dy = p_init.y() - anchor.y()
                        val = max(min_dim, abs(dx), abs(dy) * r)
                        sx = 1.0 if dx >= 0 else -1.0
                        sy = 1.0 if dy >= 0 else -1.0
                        new_init_rect = QRectF(anchor, QPointF(anchor.x() - sx * val, anchor.y() + sy * val / r)).normalized()
                    elif mode == "right":
                        new_w = p_init.x() - start_rect.left()
                        if abs(new_w) < min_dim:
                            new_w = min_dim if new_w >= 0 else -min_dim
                        new_init_rect = QRectF(start_rect.left(), start_rect.top(), new_w, start_rect.height()).normalized()
                    elif mode == "left":
                        new_w = start_rect.right() - p_init.x()
                        if abs(new_w) < min_dim:
                            new_w = min_dim if new_w >= 0 else -min_dim
                        new_init_rect = QRectF(start_rect.right() - new_w, start_rect.top(), new_w, start_rect.height()).normalized()
                    elif mode == "bottom":
                        new_h = p_init.y() - start_rect.top()
                        if abs(new_h) < min_dim:
                            new_h = min_dim if new_h >= 0 else -min_dim
                        new_init_rect = QRectF(start_rect.left(), start_rect.top(), start_rect.width(), new_h).normalized()
                    else:  # top
                        new_h = start_rect.bottom() - p_init.y()
                        if abs(new_h) < min_dim:
                            new_h = min_dim if new_h >= 0 else -min_dim
                        new_init_rect = QRectF(start_rect.left(), start_rect.bottom() - new_h, start_rect.width(), new_h).normalized()

                    target_tl_scene = self._pixmap_to_scene.map(new_init_rect.topLeft())
                    nw = new_init_rect.width()
                    nh = new_init_rect.height()
                    item.setRect(QRectF(0.0, 0.0, nw, nh))
                    if abs(item.rotation()) > 1e-6:
                        item.setTransformOriginPoint(QPointF(nw * 0.5, nh * 0.5))
                    cur_tl_scene = item.mapToScene(QPointF(0.0, 0.0))
                    item.moveBy(target_tl_scene.x() - cur_tl_scene.x(), target_tl_scene.y() - cur_tl_scene.y())

                elif self.resize_mode in ("shape_br", "shape_tl", "shape_tr", "shape_bl"):
                    target_local = snap_square_point(self.shape_anchor, local_pos) if shift_held else local_pos
                    rect = QRectF(self.shape_anchor, target_local).normalized()
                    if isinstance(item, (CustomRectItem, CustomEllipseItem, SpotlightItem, MagnifierItem)):
                        item.setRect(rect)
                    elif isinstance(item, CustomPolygonItem):
                        p1 = QPointF(rect.center().x(), rect.top())
                        p2 = QPointF(rect.left(), rect.bottom())
                        p3 = QPointF(rect.right(), rect.bottom())
                        item.setPolygon(QPolygonF([p1, p2, p3]))

                elif self.resize_mode == "magnifier_src":
                    c = item.rect().center()
                    if math.hypot(local_pos.x() - c.x(), local_pos.y() - c.y()) < 12.0:
                        item.setSourceOffset(QPointF(0.0, 0.0))
                    else:
                        item.setSourcePoint(local_pos)

                elif self.resize_mode == "callout_tip":
                    item.setTipPoint(local_pos)

                elif self.resize_mode in ("callout_br", "callout_tl", "callout_tr", "callout_bl"):
                    rect = QRectF(self.shape_anchor, local_pos).normalized()
                    item.setBoxRect(rect)
                    item.setManualBoxSize(True)

                elif self.resize_mode in ("path_br", "path_tl", "path_tr", "path_bl"):
                    target_local = snap_square_point(self.shape_anchor, local_pos) if shift_held else local_pos
                    rect = QRectF(self.shape_anchor, target_local).normalized()
                    w = max(1.0, self.initial_rect.width())
                    h = max(1.0, self.initial_rect.height())
                    sx = max(0.05, rect.width() / w)
                    sy = max(0.05, rect.height() / h)
                    t = QTransform()
                    t.translate(self.shape_anchor.x(), self.shape_anchor.y())
                    t.scale(sx, sy)
                    t.translate(-self.shape_anchor.x(), -self.shape_anchor.y())
                    item.setPath(t.map(self.initial_path))

                elif self.resize_mode == "line_p1":
                    line = item.line()
                    target = snap_line_point(line.p2(), local_pos) if shift_held else local_pos
                    line.setP1(target)
                    item.setLine(line)

                elif self.resize_mode == "line_p2":
                    line = item.line()
                    target = snap_line_point(line.p1(), local_pos) if shift_held else local_pos
                    line.setP2(target)
                    item.setLine(line)

                elif self.resize_mode == "curve_p1":
                    target = snap_line_point(item.p2(), local_pos) if shift_held else local_pos
                    item.setP1(target)

                elif self.resize_mode == "curve_p2":
                    target = snap_line_point(item.p1(), local_pos) if shift_held else local_pos
                    item.setP2(target)

                elif self.resize_mode == "curve_ctrl":
                    item.set_handle_point(local_pos)

                elif self.resize_mode == "text_scale":
                    vx = pos.x() - self._text_anchor_scene.x()
                    vy = pos.y() - self._text_anchor_scene.y()
                    theta = math.radians(item.rotation())
                    cos_t = math.cos(theta)
                    sin_t = math.sin(theta)
                    unrot_x = vx * cos_t + vy * sin_t
                    unrot_y = -vx * sin_t + vy * cos_t
                    raw_scale = max(
                        unrot_x / self._text_base_size.x(),
                        unrot_y / self._text_base_size.y(),
                    )
                    new_scale = max(0.15, min(20.0, raw_scale))
                    item.setScale(new_scale)
                    cur_tl = item.mapToScene(QPointF(0.0, 0.0))
                    item.moveBy(self._text_anchor_scene.x() - cur_tl.x(), self._text_anchor_scene.y() - cur_tl.y())

                elif self.resize_mode == "label_stamp_scale":
                    cur_dist = math.hypot(local_pos.x(), local_pos.y())
                    item.setScaleFactor(self.initial_scale * (cur_dist / self._label_init_dist))

                elif self.resize_mode == "rotate" and self._rotate_center_scene is not None:
                    cx = self._rotate_center_scene.x()
                    cy = self._rotate_center_scene.y()
                    cur_angle = math.degrees(math.atan2(pos.y() - cy, pos.x() - cx))
                    new_angle = self._rotate_initial_rotation + (cur_angle - self._rotate_start_angle)
                    snap_step = 15.0 if shift_held else 5.0
                    new_angle = round(new_angle / snap_step) * snap_step
                    # -180〜180度の見やすい範囲へ正規化
                    new_angle = ((new_angle + 180.0) % 360.0) - 180.0
                    item.setRotation(new_angle)
                    self.statusMessageRequested.emit(
                        f"回転中: {int(round(new_angle))}°  （通常: 5°単位 / Shiftキー: 15°単位）", 0
                    )

                elif self.resize_mode == "stamp_radius":
                    dist = math.hypot(local_pos.x(), local_pos.y()) / math.sqrt(2.0)
                    item.setRadius(max(10.0, min(150.0, dist)))

                self.has_unsaved_changes = True
                self.was_modified = True
                self.invalidate_handles()
                event.accept()
                return

            super().mouseMoveEvent(event)
            if event.buttons() == Qt.MouseButton.LeftButton and self._drag_initial_positions:
                self.invalidate_handles()
            return

        if self.start_point is not None and self.temp_item is not None:
            end_point = event.scenePos()
            shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

            if self.current_tool == "line":
                if self.current_line_type in ("line", "arrow", "double_arrow"):
                    target = snap_line_point(self.start_point, end_point) if shift_held else end_point
                    self.temp_item.setLine(QLineF(self.start_point, target))
                elif self.current_line_type in ("curve_arrow", "elbow_arrow") and isinstance(self.temp_item, CurvedArrowItem):
                    target = snap_line_point(self.start_point, end_point) if shift_held else end_point
                    self.temp_item.setEndpoints(self.start_point, target, reset_ctrl=True)
                elif self.current_line_type in ("freehand", "marker"):
                    if shift_held:
                        # Shift押下時は始点から直線マーカー/直線フリーハンドとして描画
                        target = snap_line_point(self.start_point, end_point)
                        straight_path = QPainterPath(self.start_point)
                        straight_path.lineTo(target)
                        self.current_path = straight_path
                        self._last_freehand_point = target
                        self.temp_item.setPath(self.current_path)
                    else:
                        # 頂点間引きで軽量＆滑らかに描画
                        min_step = max(1.5, 2.5 / self.get_view_scale())
                        last = self._last_freehand_point or self.start_point
                        dx = end_point.x() - last.x()
                        dy = end_point.y() - last.y()
                        if dx * dx + dy * dy >= min_step * min_step:
                            self.current_path.lineTo(end_point)
                            self._last_freehand_point = end_point
                            self.temp_item.setPath(self.current_path)

            elif self.current_tool == "callout" and isinstance(self.temp_item, CalloutItem):
                box_w = 160.0
                box_h = 56.0
                box = QRectF(end_point.x() - box_w * 0.5, end_point.y() - box_h * 0.5, box_w, box_h)
                self.temp_item.setBoxRect(box)
                self.temp_item.setTipPoint(self._callout_drag_tip)

            elif self.current_tool == "shape":
                target = snap_square_point(self.start_point, end_point) if shift_held else end_point
                rect = QRectF(self.start_point, target).normalized()
                if self.current_shape_type in ("rect", "rounded_rect", "ellipse", "mosaic", "blur", "spotlight", "magnifier"):
                    self.temp_item.setRect(rect)
                elif self.current_shape_type == "triangle":
                    p1 = QPointF(rect.center().x(), rect.top())
                    p2 = QPointF(rect.left(), rect.bottom())
                    p3 = QPointF(rect.right(), rect.bottom())
                    self.temp_item.setPolygon(QPolygonF([p1, p2, p3]))
                elif self.current_shape_type in PATH_SHAPES:
                    self.temp_item.setPath(build_shape_path(self.current_shape_type, rect))

    def mouseReleaseEvent(self, event):
        if self.current_tool == "margin":
            super().mouseReleaseEvent(event)
            return

        if self.current_tool == "eraser":
            if self._is_erasing:
                self._is_erasing = False
                if self._erased_in_stroke:
                    self._erased_in_stroke = False
                    self.save_state()
            event.accept()
            return

        if self.current_tool == "eyedropper":
            event.accept()
            return

        if self.current_tool == "crop":
            if self._crop_drag_mode is not None:
                self._crop_drag_mode = None
                self._crop_drag_start = None
                self._crop_orig_rect = None
                valid = bool(
                    self.crop_rect is not None
                    and self.crop_rect.width() >= 10.0
                    and self.crop_rect.height() >= 10.0
                )
                if not valid:
                    self.crop_rect = None
                self.cropSelectionChanged.emit(valid)
                self.invalidate(self.sceneRect(), QGraphicsScene.SceneLayer.ForegroundLayer)
                event.accept()
            return

        if self.current_tool == "select":
            if self.resizing_item is not None:
                if self.was_modified:
                    self.save_state()
                    self.was_modified = False
                self.resizing_item = None
                self.resize_mode = None
                self.shape_anchor = None
                self.initial_path = None
                self.initial_rect = None
                self.start_scene_rect = None
                self._rotate_center_scene = None
                if self.views():
                    self.views()[0].viewport().setCursor(Qt.CursorShape.ArrowCursor)
                self.invalidate_handles()
                event.accept()
                return

            super().mouseReleaseEvent(event)

            # 実際に位置が変わったアイテムがある場合のみ履歴に保存
            moved = False
            for it, old_pos in self._drag_initial_positions.items():
                if it.scene() is self:
                    diff = it.pos() - old_pos
                    if abs(diff.x()) > 0.01 or abs(diff.y()) > 0.01:
                        moved = True
                        break
            self._drag_initial_positions.clear()

            if moved:
                self.has_unsaved_changes = True
                self.save_state()
                self.invalidate_handles()
            return

        if event.button() == Qt.MouseButton.LeftButton and self.temp_item is not None:
            finished_item = self.temp_item
            self.temp_item = None
            self.start_point = None
            self._last_freehand_point = None

            # 吹き出し（コールアウト）の確定処理（テキスト入力ダイアログを表示）
            if self.current_tool == "callout" and isinstance(finished_item, CalloutItem):
                self._callout_drag_tip = None
                dlg = QuickTextDialog(
                    self.parent(),
                    title="吹き出しテキスト入力",
                    prompt="吹き出しに表示するコメントを入力してください (Ctrl+Enterで確定):",
                    recent_texts=self.recent_texts,
                    show_bg_option=False,
                )
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    txt = dlg.get_text()
                    if txt:
                        self.remember_recent_text(txt)
                        finished_item.setText(txt)
                        finished_item.fit_box_to_text()
                        finished_item.setFlags(
                            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                        )
                        self.has_unsaved_changes = True
                        self.save_state()
                        self.clearSelection()
                        self.invalidate_handles()
                        return
                self.removeItem(finished_item)
                return

            # モザイク・ぼかしツールの確定処理
            if self.current_tool == "shape" and self.current_shape_type in ("mosaic", "blur"):
                effect_rect = finished_item.rect()
                self.removeItem(finished_item)
                if effect_rect.width() >= 4.0 and effect_rect.height() >= 4.0:
                    effect_pix = self._capture_effect_region(effect_rect, effect=self.current_shape_type)
                    if not effect_pix.isNull():
                        patch = CustomPixmapItem(effect_pix, QRectF(0, 0, effect_rect.width(), effect_rect.height()))
                        patch.setPos(effect_rect.topLeft())
                        patch.setZValue(self.get_next_z_value())
                        self.addItem(patch)
                        self.has_unsaved_changes = True
                        self.save_state()
                self.current_path = None
                return

            # ルーペ（拡大鏡）の極小クリック誤作成を除外
            if self.current_tool == "shape" and isinstance(finished_item, MagnifierItem):
                dr = finished_item.rect()
                if dr.width() <= 36.5 and dr.height() <= 36.5 and (event.scenePos() - finished_item.rect().topLeft()).manhattanLength() < 6.0:
                    self.removeItem(finished_item)
                    return

            # スポットライトは他の注釈が暗くならないよう背景のすぐ上へ配置
            if self.current_tool == "shape" and isinstance(finished_item, SpotlightItem):
                r = finished_item.rect()
                if r.width() < 6.0 and r.height() < 6.0:
                    self.removeItem(finished_item)
                    return
                others = [it for it in self.annotation_items() if it != finished_item]
                finished_item.setZValue(1.0)
                for idx, other in enumerate(others, start=2):
                    other.setZValue(float(idx))
                self.has_unsaved_changes = True
                self.save_state()
                self.update()
                return

            # 誤クリックによる0サイズゴミアイテムを自動除外
            is_trivial = False
            if isinstance(finished_item, CustomLineItem):
                if finished_item.line().length() < 2.0:
                    is_trivial = True
            elif isinstance(finished_item, CurvedArrowItem):
                if math.hypot(finished_item.p2().x() - finished_item.p1().x(), finished_item.p2().y() - finished_item.p1().y()) < 2.0:
                    is_trivial = True
            elif isinstance(finished_item, (CustomRectItem, CustomEllipseItem)):
                r = finished_item.rect()
                if r.width() < 2.0 and r.height() < 2.0:
                    is_trivial = True
            elif isinstance(finished_item, CustomPolygonItem):
                r = finished_item.boundingRect()
                if r.width() < 2.0 and r.height() < 2.0:
                    is_trivial = True
            elif isinstance(finished_item, CustomPathItem):
                if self.current_tool == "shape":
                    r = finished_item.path().boundingRect()
                    if r.width() < 2.0 and r.height() < 2.0:
                        is_trivial = True
                # フリーハンドでクリックのみの場合は点として打てるよう極小セグメントを追加
                elif self.current_path is not None and self.current_path.elementCount() <= 1:
                    pt = self.current_path.currentPosition()
                    self.current_path.lineTo(pt + QPointF(0.2, 0.2))
                    finished_item.setPath(self.current_path)

            self.current_path = None

            if is_trivial:
                self.removeItem(finished_item)
                return

            finished_item.setFlags(
                QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            )
            self.has_unsaved_changes = True
            self.save_state()

    def delete_selected_items(self):
        """選択されているアイテムを一括削除する（シグナル連発を抑止して高速化）"""
        targets = [
            item for item in self.selectedItems()
            if item is not self.bg_item and item.zValue() >= 0 and not isinstance(item, MarginHandleItem)
        ]
        if not targets:
            return
        prev_blocked = self.signalsBlocked()
        self.blockSignals(True)
        try:
            for item in targets:
                if item.scene() is self:
                    self.removeItem(item)
        finally:
            self.blockSignals(prev_blocked)
        self.has_unsaved_changes = True
        self.save_state()
        self.invalidate_handles()

    def select_all_items(self):
        """背景以外の全注釈を一括選択する（シグナル連発を抑止して高速化）"""
        items = self.annotation_items()
        if not items:
            return
        prev_blocked = self.signalsBlocked()
        self.blockSignals(True)
        try:
            for item in items:
                item.setSelected(True)
        finally:
            self.blockSignals(prev_blocked)
        self.invalidate_handles()
        self.selectionChanged.emit()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            if self.pending_text_item is not None:
                self.removeItem(self.pending_text_item)
                self.pending_text_item = None
            self.clear_crop_selection()
            self.clear_eyedropper()
            self.clear_eraser_cursor()
            self.clearSelection()
            if hasattr(self.parent(), "set_tool"):
                self.parent().set_tool("select")
            event.accept()
            return

        if (
            key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and self.current_tool == "crop"
            and self.crop_rect is not None
            and self.crop_rect.width() >= 10
            and self.crop_rect.height() >= 10
        ):
            main_win = self.parent()
            if hasattr(main_win, "confirm_crop"):
                main_win.confirm_crop()
            event.accept()
            return

        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected_items()
            event.accept()
            return

        # 矢印キーで選択アイテムを微調整移動（Shift併用で10px）
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            selected = [
                it for it in self.selectedItems()
                if it is not self.bg_item and not isinstance(it, MarginHandleItem)
            ]
            if selected:
                step = 10.0 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 1.0
                dx = -step if key == Qt.Key.Key_Left else (step if key == Qt.Key.Key_Right else 0.0)
                dy = -step if key == Qt.Key.Key_Up else (step if key == Qt.Key.Key_Down else 0.0)
                for it in selected:
                    it.moveBy(dx, dy)
                self.has_unsaved_changes = True
                self._arrow_key_moved = True
                self.invalidate_handles()
                event.accept()
                return

        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if (
            event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down)
            and not event.isAutoRepeat()
            and self._arrow_key_moved
        ):
            self._arrow_key_moved = False
            self.save_state()
        super().keyReleaseEvent(event)

    def contextMenuEvent(self, event):
        if self.current_tool != "select":
            super().contextMenuEvent(event)
            return

        pos = event.scenePos()
        transform = self.views()[0].transform() if self.views() else QTransform()
        target_item = self.itemAt(pos, transform)
        if target_item == self.bg_item or isinstance(target_item, MarginHandleItem):
            target_item = None

        if target_item is not None and not target_item.isSelected():
            self.clearSelection()
            target_item.setSelected(True)

        selected = [
            it for it in self.selectedItems()
            if it != self.bg_item and not isinstance(it, MarginHandleItem)
        ]
        has_target = target_item is not None or bool(selected)

        menu = QMenu()

        bring_front_action = menu.addAction("⏫ 最前面に配置")
        bring_front_action.setEnabled(target_item is not None)
        send_back_action = menu.addAction("⏬ 最背面に配置")
        send_back_action.setEnabled(target_item is not None)

        menu.addSeparator()

        copy_action = menu.addAction("コピー (Ctrl+C)")
        copy_action.setEnabled(has_target)
        cut_action = menu.addAction("切り取り (Ctrl+X)")
        cut_action.setEnabled(has_target)
        duplicate_action = menu.addAction("複製 (Ctrl+D)")
        duplicate_action.setEnabled(has_target)
        paste_action = menu.addAction("貼り付け (Ctrl+V)")
        clipboard = QGuiApplication.clipboard()
        has_clip_image = bool(clipboard and clipboard.mimeData() and clipboard.mimeData().hasImage())
        paste_action.setEnabled(self.has_copied_items() or has_clip_image)

        line_style_actions = {}
        if target_item is not None and isinstance(
            target_item,
            (
                CustomLineItem,
                ArrowItem,
                CurvedArrowItem,
                CustomRectItem,
                CustomEllipseItem,
                CustomPolygonItem,
                CustomPathItem,
                CalloutItem,
                SpotlightItem,
                MagnifierItem,
            ),
        ):
            menu.addSeparator()
            style_menu = menu.addMenu("線スタイル")
            for label, st in (("実線", Qt.PenStyle.SolidLine), ("破線", Qt.PenStyle.DashLine), ("点線", Qt.PenStyle.DotLine)):
                act = style_menu.addAction(label)
                act.setCheckable(True)
                act.setChecked(target_item.pen().style() == st)
                line_style_actions[act] = st

        align_actions = {}
        if len(selected) >= 2:
            menu.addSeparator()
            align_menu = menu.addMenu("📐 整列・等間隔配置")
            for label, mode in (
                ("左揃え", "left"),
                ("左右中央揃え", "hcenter"),
                ("右揃え", "right"),
                ("上揃え", "top"),
                ("上下中央揃え", "vcenter"),
                ("下揃え", "bottom"),
            ):
                align_actions[align_menu.addAction(label)] = mode
            align_menu.addSeparator()
            act_dh = align_menu.addAction("横方向に等間隔へ並べる (3個以上)")
            act_dh.setEnabled(len(selected) >= 3)
            align_actions[act_dh] = "dist_h"
            act_dv = align_menu.addAction("縦方向に等間隔へ並べる (3個以上)")
            act_dv.setEnabled(len(selected) >= 3)
            align_actions[act_dv] = "dist_v"

        toggle_double_arrow_action = None
        toggle_elbow_arrow_action = None
        if isinstance(target_item, (ArrowItem, CurvedArrowItem)):
            menu.addSeparator()
            toggle_double_arrow_action = menu.addAction("↔️ 両矢印にする")
            toggle_double_arrow_action.setCheckable(True)
            toggle_double_arrow_action.setChecked(target_item.is_double_ended())
            if isinstance(target_item, CurvedArrowItem):
                toggle_elbow_arrow_action = menu.addAction(
                    "〰️ なめらか曲線矢印に切替" if target_item.is_elbow() else "📐 折れ線(L字/クランク)矢印に切替"
                )

        edit_text_action = None
        edit_font_action = None
        if isinstance(target_item, CustomTextItem):
            menu.addSeparator()
            edit_text_action = menu.addAction("テキストを編集")
            edit_font_action = menu.addAction("フォント・書式を変更...")

        edit_callout_action = None
        edit_callout_font_action = None
        fit_callout_action = None
        if isinstance(target_item, CalloutItem):
            menu.addSeparator()
            edit_callout_action = menu.addAction("吹き出しの文字を編集")
            edit_callout_font_action = menu.addAction("フォント・書式を変更...")
            fit_callout_action = menu.addAction("枠サイズを文字に合わせる")

        spotlight_dim_actions = {}
        if isinstance(target_item, SpotlightItem):
            menu.addSeparator()
            dim_menu = menu.addMenu("周囲の暗さ")
            for label, alpha in (("薄め", 70), ("標準", 115), ("濃いめ", 165)):
                act = dim_menu.addAction(label)
                act.setCheckable(True)
                act.setChecked(abs(target_item.dim_alpha() - alpha) < 20)
                spotlight_dim_actions[act] = alpha

        magnifier_zoom_actions = {}
        magnifier_shape_actions = {}
        reset_magnifier_offset_action = None
        if isinstance(target_item, MagnifierItem):
            menu.addSeparator()
            zoom_menu = menu.addMenu("🔍 拡大倍率")
            for label, zf in (("1.5倍", 1.5), ("2.0倍 (標準)", 2.0), ("3.0倍", 3.0), ("4.0倍", 4.0)):
                act = zoom_menu.addAction(label)
                act.setCheckable(True)
                act.setChecked(abs(target_item.zoom_factor() - zf) < 0.15)
                magnifier_zoom_actions[act] = zf
            shape_menu = menu.addMenu("レンズ形状")
            for label, is_c in (("丸型レンズ", True), ("角丸四角レンズ", False)):
                act = shape_menu.addAction(label)
                act.setCheckable(True)
                act.setChecked(target_item.is_circle() == is_c)
                magnifier_shape_actions[act] = is_c
            off = target_item.source_offset()
            if math.hypot(off.x(), off.y()) > 2.0:
                reset_magnifier_offset_action = menu.addAction("🎯 参照位置をレンズ中央に戻す")

        edit_stamp_action = None
        if isinstance(target_item, NumberStampItem):
            menu.addSeparator()
            edit_stamp_action = menu.addAction("番号を変更...")

        label_preset_actions = {}
        edit_label_stamp_action = None
        if isinstance(target_item, LabelStampItem):
            menu.addSeparator()
            preset_menu = menu.addMenu("🏷️ スタンプ種別")
            for preset in STAMP_PRESETS:
                p_lbl, _, _ = preset
                act = preset_menu.addAction(p_lbl)
                act.setCheckable(True)
                act.setChecked(target_item.label() == p_lbl)
                label_preset_actions[act] = preset
            edit_label_stamp_action = menu.addAction("スタンプ文字を自由編集...")

        reset_rotation_action = None
        if target_item is not None and self._is_rotatable_item(target_item) and abs(target_item.rotation()) > 0.01:
            menu.addSeparator()
            reset_rotation_action = menu.addAction(f"🔄 回転をリセット ({int(round(target_item.rotation()))}° → 0°)")

        reset_aspect_action = None
        toggle_pix_border_action = None
        toggle_pix_shadow_action = None
        if isinstance(target_item, CustomPixmapItem):
            menu.addSeparator()
            toggle_pix_border_action = menu.addAction("🖼️ 枠線を表示")
            toggle_pix_border_action.setCheckable(True)
            toggle_pix_border_action.setChecked(target_item.has_border())
            toggle_pix_shadow_action = menu.addAction("🌑 ドロップシャドウ(影)を表示")
            toggle_pix_shadow_action.setCheckable(True)
            toggle_pix_shadow_action.setChecked(target_item.has_shadow())
            reset_aspect_action = menu.addAction("🔄 縦横比を元に戻す")

        menu.addSeparator()
        delete_action = menu.addAction("🗑️ 削除 (Del)")
        delete_action.setEnabled(has_target)

        action = menu.exec(event.screenPos())
        if action is None:
            return

        if action == bring_front_action:
            self.bring_to_front(target_item)
        elif action == send_back_action:
            self.send_to_back(target_item)
        elif action == copy_action:
            if self.copy_selected_items(fallback_item=target_item):
                main_win = self.parent()
                if hasattr(main_win, "show_toast"):
                    main_win.show_toast("選択した注釈をコピーしました（別タブへも貼付可）", 1500)
        elif action == cut_action:
            if self.cut_selected_items(fallback_item=target_item):
                main_win = self.parent()
                if hasattr(main_win, "show_toast"):
                    main_win.show_toast("選択した注釈を切り取りました（別タブへも貼付可）", 1500)
        elif action == duplicate_action:
            self.duplicate_selected_items()
        elif action == paste_action:
            main_win = self.parent()
            if hasattr(main_win, "smart_paste"):
                main_win.smart_paste(pos)
            else:
                self.paste_items(pos)
        elif action in line_style_actions:
            st = line_style_actions[action]
            self.apply_pen_style_to_selected(st)
        elif action in align_actions:
            self.align_selected_items(align_actions[action])
        elif toggle_double_arrow_action and action == toggle_double_arrow_action:
            target_item.set_double_ended(not target_item.is_double_ended())
            self.has_unsaved_changes = True
            self.save_state()
        elif toggle_elbow_arrow_action and action == toggle_elbow_arrow_action:
            target_item.set_elbow(not target_item.is_elbow())
            self.has_unsaved_changes = True
            self.save_state()
            self.invalidate_handles()
        elif edit_text_action and action == edit_text_action:
            self.edit_text_item(target_item)
        elif edit_font_action and action == edit_font_action:
            self.edit_text_font(target_item)
        elif edit_callout_action and action == edit_callout_action:
            self.edit_callout_item(target_item)
        elif edit_callout_font_action and action == edit_callout_font_action:
            self.edit_callout_font(target_item)
        elif fit_callout_action and action == fit_callout_action:
            target_item.fit_box_to_text()
            self.has_unsaved_changes = True
            self.save_state()
            self.invalidate_handles()
        elif action in spotlight_dim_actions:
            target_item.setDimAlpha(spotlight_dim_actions[action])
            self.has_unsaved_changes = True
            self.save_state()
        elif action in magnifier_zoom_actions:
            target_item.setZoomFactor(magnifier_zoom_actions[action])
            self.has_unsaved_changes = True
            self.save_state()
        elif action in magnifier_shape_actions:
            target_item.setIsCircle(magnifier_shape_actions[action])
            self.has_unsaved_changes = True
            self.save_state()
        elif reset_magnifier_offset_action and action == reset_magnifier_offset_action:
            target_item.setSourceOffset(QPointF(0.0, 0.0))
            self.has_unsaved_changes = True
            self.save_state()
            self.invalidate_handles()
        elif edit_stamp_action and action == edit_stamp_action:
            self.edit_stamp_number(target_item)
        elif action in label_preset_actions:
            p_lbl, p_bg, p_txt = label_preset_actions[action]
            self.current_label_stamp = (p_lbl, p_bg, p_txt)
            target_item.setLabel(p_lbl)
            target_item.setBgColor(p_bg)
            target_item.setTextColor(p_txt)
            self.has_unsaved_changes = True
            self.save_state()
            self.invalidate_handles()
        elif edit_label_stamp_action and action == edit_label_stamp_action:
            self.edit_label_stamp(target_item)
        elif reset_rotation_action and action == reset_rotation_action:
            self._ensure_rotation_origin(target_item)
            target_item.setRotation(0.0)
            self.has_unsaved_changes = True
            self.save_state()
            self.invalidate_handles()
        elif toggle_pix_border_action and action == toggle_pix_border_action:
            target_item.setHasBorder(not target_item.has_border())
            self.has_unsaved_changes = True
            self.save_state()
        elif toggle_pix_shadow_action and action == toggle_pix_shadow_action:
            target_item.setHasShadow(not target_item.has_shadow())
            self.has_unsaved_changes = True
            self.save_state()
        elif reset_aspect_action and action == reset_aspect_action:
            self.reset_pixmap_aspect(target_item)
        elif action == delete_action:
            self.delete_selected_items()

    def align_selected_items(self, mode):
        """選択中の複数注釈アイテムを指定モードで整列・等間隔配置する"""
        selected = [
            it for it in self.selectedItems()
            if it != self.bg_item and not isinstance(it, MarginHandleItem)
        ]
        min_req = 3 if mode in ("dist_h", "dist_v") else 2
        if len(selected) < min_req:
            self.statusMessageRequested.emit(f"整列には{min_req}個以上のアイテムを選択してください", 3000)
            return False

        def _box_of(it):
            if isinstance(it, (SpotlightItem, MagnifierItem)):
                return it.mapRectToScene(it.rect())
            return it.sceneBoundingRect()

        boxes = [(it, _box_of(it)) for it in selected]
        if mode == "left":
            target = min(b.left() for _, b in boxes)
            for it, b in boxes:
                it.moveBy(target - b.left(), 0.0)
        elif mode == "hcenter":
            target = (min(b.left() for _, b in boxes) + max(b.right() for _, b in boxes)) * 0.5
            for it, b in boxes:
                it.moveBy(target - b.center().x(), 0.0)
        elif mode == "right":
            target = max(b.right() for _, b in boxes)
            for it, b in boxes:
                it.moveBy(target - b.right(), 0.0)
        elif mode == "top":
            target = min(b.top() for _, b in boxes)
            for it, b in boxes:
                it.moveBy(0.0, target - b.top())
        elif mode == "vcenter":
            target = (min(b.top() for _, b in boxes) + max(b.bottom() for _, b in boxes)) * 0.5
            for it, b in boxes:
                it.moveBy(0.0, target - b.center().y())
        elif mode == "bottom":
            target = max(b.bottom() for _, b in boxes)
            for it, b in boxes:
                it.moveBy(0.0, target - b.bottom())
        elif mode == "dist_h":
            boxes.sort(key=lambda pair: pair[1].center().x())
            first_c = boxes[0][1].center().x()
            last_c = boxes[-1][1].center().x()
            step = (last_c - first_c) / float(len(boxes) - 1)
            for i, (it, b) in enumerate(boxes):
                it.moveBy((first_c + step * i) - b.center().x(), 0.0)
        elif mode == "dist_v":
            boxes.sort(key=lambda pair: pair[1].center().y())
            first_c = boxes[0][1].center().y()
            last_c = boxes[-1][1].center().y()
            step = (last_c - first_c) / float(len(boxes) - 1)
            for i, (it, b) in enumerate(boxes):
                it.moveBy(0.0, (first_c + step * i) - b.center().y())
        else:
            return False

        self.has_unsaved_changes = True
        self.save_state()
        self.invalidate_handles()
        return True

    def apply_pen_style_to_selected(self, pen_style):
        self.current_pen_style = pen_style
        changed = False
        for item in self.selectedItems():
            if isinstance(
                item,
                (
                    CustomLineItem,
                    ArrowItem,
                    CurvedArrowItem,
                    CustomRectItem,
                    CustomEllipseItem,
                    CustomPolygonItem,
                    CustomPathItem,
                    CalloutItem,
                    SpotlightItem,
                    MagnifierItem,
                ),
            ) or (isinstance(item, CustomTextItem) and item.pen().style() != Qt.PenStyle.NoPen):
                pen = QPen(item.pen())
                pen.setStyle(pen_style)
                item.setPen(pen)
                changed = True
        if changed:
            self.has_unsaved_changes = True
            self.save_state()

    def reset_pixmap_aspect(self, item):
        """挿入された画像の縦横比をオリジナルに合わせて復元する（回転状態でも位置固定）"""
        if isinstance(item, CustomPixmapItem):
            orig_w = float(item.original_pixmap.width())
            orig_h = float(item.original_pixmap.height())
            if orig_w > 0 and orig_h > 0:
                current_rect = item.rect()
                tl_scene = item.mapToScene(current_rect.topLeft())
                nw = current_rect.width()
                nh = nw * (orig_h / orig_w)
                item.setRect(QRectF(0.0, 0.0, nw, nh))
                if abs(item.rotation()) > 1e-6:
                    item.setTransformOriginPoint(QPointF(nw * 0.5, nh * 0.5))
                cur_tl = item.mapToScene(QPointF(0.0, 0.0))
                item.moveBy(tl_scene.x() - cur_tl.x(), tl_scene.y() - cur_tl.y())
                self.has_unsaved_changes = True
                self.save_state()
                self.invalidate_handles()

    def _get_clipboard_store(self):
        """親ウィンドウのタブ間共有クリップボード辞書を返す（単独利用時はローカルにフォールバック）"""
        main_win = self.parent()
        if main_win is not None and hasattr(main_win, "shared_object_clipboard"):
            return main_win.shared_object_clipboard
        if not hasattr(self, "_local_clipboard_store"):
            self._local_clipboard_store = {
                "items": self._local_copied_items,
                "source_scene_id": None,
                "last_paste_scene_id": None,
                "paste_count": 0,
            }
        return self._local_clipboard_store

    def has_copied_items(self):
        return bool(self._get_clipboard_store().get("items"))

    @property
    def copied_items(self):
        return self._get_clipboard_store().get("items", [])

    @copied_items.setter
    def copied_items(self, value):
        store = self._get_clipboard_store()
        store["items"] = list(value)
        store["source_scene_id"] = id(self)
        store["last_paste_scene_id"] = None
        store["paste_count"] = 0

    def copy_selected_items(self, fallback_item=None):
        """選択中アイテムをすべてタブ間共有クリップボードへコピーする"""
        targets = [
            it for it in self.selectedItems()
            if it != self.bg_item and not isinstance(it, MarginHandleItem)
        ]
        if not targets and fallback_item is not None:
            targets = [fallback_item]
        targets.sort(key=lambda it: it.zValue())

        serialized = []
        for it in targets:
            d = self._serialize_item_to_dict(it)
            if d is not None:
                if isinstance(it, (SpotlightItem, MagnifierItem)):
                    br = it.mapRectToScene(it.rect())
                else:
                    br = it.sceneBoundingRect()
                d["_scene_origin"] = QPointF(br.topLeft())
                d["_scene_rect"] = QRectF(br)
                serialized.append(d)

        if serialized:
            store = self._get_clipboard_store()
            store["items"] = serialized
            store["source_scene_id"] = id(self)
            store["last_paste_scene_id"] = None
            store["paste_count"] = 0
            main_win = self.parent()
            if hasattr(main_win, "mark_clipboard_source_scene"):
                main_win.mark_clipboard_source_scene()
            return True
        return False

    def cut_selected_items(self, fallback_item=None):
        """選択中アイテムをタブ間共有クリップボードへ切り取り（コピー後に削除）する"""
        targets = [
            it for it in self.selectedItems()
            if it != self.bg_item and not isinstance(it, MarginHandleItem)
        ]
        if not targets and fallback_item is not None:
            targets = [fallback_item]
        if not targets:
            return False
        if not self.copy_selected_items(fallback_item=fallback_item):
            return False
        deleted = False
        prev_blocked = self.signalsBlocked()
        self.blockSignals(True)
        try:
            for item in targets:
                if item.scene() is self and item is not self.bg_item and item.zValue() >= 0 and not isinstance(item, MarginHandleItem):
                    self.removeItem(item)
                    deleted = True
        finally:
            self.blockSignals(prev_blocked)
        if deleted:
            self.has_unsaved_changes = True
            self.save_state()
            self.invalidate_handles()
        return deleted

    def paste_items(self, pos=None):
        """共有クリップボードのアイテム群を指定位置（別タブ貼付時は自動位置補正）に貼り付ける"""
        store = self._get_clipboard_store()
        items = store.get("items") or []
        if not items:
            return False

        self.clearSelection()
        group_rect = QRectF()
        for d in items:
            r = d.get("_scene_rect")
            if r is None:
                origin = d.get("_scene_origin", QPointF(0.0, 0.0))
                r = QRectF(origin.x(), origin.y(), 1.0, 1.0)
            group_rect = group_rect.united(r) if not group_rect.isEmpty() else QRectF(r)

        min_x = group_rect.left()
        min_y = group_rect.top()
        same_scene = (store.get("source_scene_id") == id(self))

        if pos is not None:
            offset = QPointF(pos.x() - min_x, pos.y() - min_y)
        else:
            if same_scene:
                if store.get("last_paste_scene_id") == id(self):
                    store["paste_count"] = store.get("paste_count", 0) + 1
                else:
                    store["last_paste_scene_id"] = id(self)
                    store["paste_count"] = 1
                shift = 24.0 * store["paste_count"]
                offset = QPointF(shift, shift)
            else:
                if store.get("last_paste_scene_id") == id(self):
                    store["paste_count"] = store.get("paste_count", 0) + 1
                else:
                    store["last_paste_scene_id"] = id(self)
                    store["paste_count"] = 0
                shift = 24.0 * store["paste_count"]
                sr = self.sceneRect()
                if not sr.isEmpty() and not sr.intersects(group_rect):
                    if self.views():
                        v = self.views()[0]
                        target_center = v.mapToScene(v.viewport().rect().center())
                    else:
                        target_center = sr.center()
                    base_dx = target_center.x() - group_rect.center().x()
                    base_dy = target_center.y() - group_rect.center().y()
                    offset = QPointF(base_dx + shift, base_dy + shift)
                else:
                    offset = QPointF(shift, shift)

        pasted = []
        base_z = self.get_next_z_value()
        prev_blocked = self.signalsBlocked()
        self.blockSignals(True)
        try:
            self.clearSelection()
            for idx_p, data in enumerate(items):
                new_item = self._create_item_from_dict(data)
                if new_item is not None:
                    new_item.moveBy(offset.x(), offset.y())
                    new_item.setZValue(base_z + float(idx_p))
                    self.addItem(new_item)
                    new_item.setSelected(True)
                    pasted.append(new_item)
        finally:
            self.blockSignals(prev_blocked)

        if pasted:
            self.has_unsaved_changes = True
            self.save_state()
            self.invalidate_handles()
            self.selectionChanged.emit()
            return True
        return False

    def duplicate_selected_items(self):
        """選択中アイテムを即複製する"""
        if self.copy_selected_items():
            self.paste_items(pos=None)

    def edit_text_item(self, item):
        if isinstance(item, CustomTextItem):
            current_text = item.toPlainText()
            dlg = QuickTextDialog(
                self.parent(),
                title="テキストの編集",
                prompt="文字を変更してください (Ctrl+Enterで確定):",
                initial_text=current_text,
                recent_texts=self.recent_texts,
                show_bg_option=False,
            )
            if dlg.exec() == QDialog.DialogCode.Accepted:
                new_text = dlg.get_text()
                if new_text and new_text != current_text:
                    self.remember_recent_text(new_text)
                    item.setPlainText(new_text)
                    self.has_unsaved_changes = True
                    self.save_state()
                    self.invalidate_handles()

    def edit_callout_item(self, item):
        if isinstance(item, CalloutItem):
            current_text = item.text()
            dlg = QuickTextDialog(
                self.parent(),
                title="吹き出しの文字を編集",
                prompt="コメントを変更してください (Ctrl+Enterで確定):",
                initial_text=current_text,
                recent_texts=self.recent_texts,
                show_bg_option=False,
            )
            if dlg.exec() == QDialog.DialogCode.Accepted:
                new_text = dlg.get_text()
                if new_text and new_text != current_text:
                    self.remember_recent_text(new_text)
                    item.setText(new_text)
                    if not item.is_manual_box_size():
                        item.fit_box_to_text()
                    self.has_unsaved_changes = True
                    self.save_state()
                    self.invalidate_handles()

    def edit_callout_font(self, item):
        if isinstance(item, CalloutItem):
            font, ok = QFontDialog.getFont(item.font(), self.parent(), "フォントと書式を選択")
            if ok:
                item.setFont(font)
                self.current_font_family = font.family()
                if font.pointSizeF() > 0:
                    self.current_font_size = font.pointSizeF()
                self.current_font_bold = font.bold()
                self.current_font_italic = font.italic()
                self.has_unsaved_changes = True
                self.save_state()
                self.invalidate_handles()

    def edit_text_font(self, item):
        if isinstance(item, CustomTextItem):
            font, ok = QFontDialog.getFont(item.font(), self.parent(), "フォントと書式を選択")
            if ok:
                item.setFont(font)
                self.current_font_family = font.family()
                if font.pointSizeF() > 0:
                    self.current_font_size = font.pointSizeF()
                self.current_font_bold = font.bold()
                self.current_font_italic = font.italic()
                self.has_unsaved_changes = True
                self.save_state()
                self.invalidate_handles()

    def edit_stamp_number(self, item):
        if isinstance(item, NumberStampItem):
            val, ok = QInputDialog.getInt(
                self.parent(), "スタンプ番号の変更", "表示する番号を入力してください:",
                item.number, 1, 999, 1
            )
            if ok and val != item.number:
                item.setNumber(val)
                self.has_unsaved_changes = True
                self.save_state()

    def edit_label_stamp(self, item):
        if isinstance(item, LabelStampItem):
            txt, ok = QInputDialog.getText(
                self.parent(),
                "定型スタンプの文字変更",
                "スタンプに表示する短いラベルを入力してください:",
                QLineEdit.EchoMode.Normal,
                item.label(),
            )
            cleaned = (txt or "").strip()
            if ok and cleaned and cleaned != item.label():
                item.setLabel(cleaned)
                self.current_label_stamp = (cleaned, item.bg_color().name(), item.text_color().name())
                self.has_unsaved_changes = True
                self.save_state()
                self.invalidate_handles()


def color_to_hex(color):
    return color.name(QColor.NameFormat.HexArgb)


def hex_to_color(hex_str):
    return QColor(hex_str)


def serialize_pen(pen):
    return {
        "color": color_to_hex(pen.color()),
        "width": pen.widthF(),
        "style": pen.style().value if hasattr(pen.style(), "value") else int(pen.style()),
        "cap": pen.capStyle().value if hasattr(pen.capStyle(), "value") else int(pen.capStyle()),
        "join": pen.joinStyle().value if hasattr(pen.joinStyle(), "value") else int(pen.joinStyle()),
    }


def deserialize_pen(data):
    pen = QPen(hex_to_color(data.get("color", "#ffff0000")))
    pen.setWidthF(float(data.get("width", 5.0)))
    try:
        pen.setStyle(Qt.PenStyle(data.get("style", 1)))
    except Exception:
        pen.setStyle(Qt.PenStyle.SolidLine)
    try:
        pen.setCapStyle(Qt.PenCapStyle(data.get("cap", 0x20)))
    except Exception:
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    try:
        pen.setJoinStyle(Qt.PenJoinStyle(data.get("join", 0x80)))
    except Exception:
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def serialize_brush(brush):
    return {
        "color": color_to_hex(brush.color()),
        "style": brush.style().value if hasattr(brush.style(), "value") else int(brush.style()),
    }


def deserialize_brush(data):
    brush = QBrush(hex_to_color(data.get("color", "#ffffffff")))
    try:
        brush.setStyle(Qt.BrushStyle(data.get("style", 0)))
    except Exception:
        brush.setStyle(Qt.BrushStyle.NoBrush)
    return brush


def pixmap_to_base64(pixmap, cache=None, allow_jpeg=False):
    if pixmap.isNull():
        return ""
    use_jpeg = bool(allow_jpeg and not pixmap.hasAlphaChannel())
    fmt = "JPEG" if use_jpeg else "PNG"
    key = (pixmap.cacheKey(), fmt)
    if cache is not None and key in cache:
        return cache[key]
    byte_array = QByteArray()
    buffer = QBuffer(byte_array)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if use_jpeg:
        pixmap.save(buffer, "JPEG", 95)
    else:
        pixmap.save(buffer, "PNG")
    buffer.close()
    encoded = byte_array.toBase64().data().decode("utf-8")
    if cache is not None:
        cache[key] = encoded
    return encoded


def base64_to_pixmap(base64_str):
    if not base64_str:
        return QPixmap()
    byte_array = QByteArray.fromBase64(base64_str.encode("utf-8"))
    # PNG / JPEG の両フォーマットをヘッダから自動判別（既存.hwiとも100%後方互換）
    image = QImage.fromData(byte_array)
    return QPixmap.fromImage(image)


def serialize_path(path):
    elements = []
    for i in range(path.elementCount()):
        el = path.elementAt(i)
        elements.append({
            "type": el.type.value if hasattr(el.type, "value") else int(el.type),
            "x": el.x,
            "y": el.y,
        })
    return elements


def deserialize_path(elements):
    path = QPainterPath()
    i = 0
    num_elements = len(elements)
    while i < num_elements:
        el = elements[i]
        t = el["type"]
        if t == 0:
            path.moveTo(el["x"], el["y"])
            i += 1
        elif t == 1:
            path.lineTo(el["x"], el["y"])
            i += 1
        elif t == 2:
            if i + 2 < num_elements:
                ctrl1 = elements[i]
                ctrl2 = elements[i + 1]
                end_pt = elements[i + 2]
                path.cubicTo(ctrl1["x"], ctrl1["y"], ctrl2["x"], ctrl2["y"], end_pt["x"], end_pt["y"])
                i += 3
            else:
                path.lineTo(el["x"], el["y"])
                i += 1
        else:
            i += 1
    return path


def serialize_scene_state_dict(state, pix_cache=None):
    """1ページ分のシーン状態辞書をJSON保存用データへ高速変換する"""
    if pix_cache is None:
        pix_cache = {}
    items_data = state.get("items", [])

    serialized_items = []
    for item in items_data:
        item_type = item["type"]
        s_item = {
            "type": item_type,
            "pos": [item["pos"].x(), item["pos"].y()],
        }

        if "pen" in item:
            s_item["pen"] = serialize_pen(item["pen"])
        if "brush" in item:
            s_item["brush"] = serialize_brush(item["brush"])

        if item_type in ("line", "arrow"):
            line = item["line"]
            s_item["line"] = [line.p1().x(), line.p1().y(), line.p2().x(), line.p2().y()]
            if item_type == "arrow" and item.get("double_ended", False):
                s_item["double_ended"] = True
        elif item_type == "curve_arrow":
            p1 = item["p1"]
            p2 = item["p2"]
            ctrl = item["ctrl"]
            s_item["p1"] = [p1.x(), p1.y()]
            s_item["p2"] = [p2.x(), p2.y()]
            s_item["ctrl"] = [ctrl.x(), ctrl.y()]
            if item.get("elbow", False):
                s_item["elbow"] = True
            if item.get("double_ended", False):
                s_item["double_ended"] = True
        elif item_type in ("rect", "ellipse"):
            rect = item["rect"]
            s_item["rect"] = [rect.x(), rect.y(), rect.width(), rect.height()]
            if item_type == "rect" and item.get("corner_radius", 0.0) > 0.0:
                s_item["corner_radius"] = item["corner_radius"]
        elif item_type == "polygon":
            poly = item["polygon"]
            s_item["polygon"] = [[pt.x(), pt.y()] for pt in poly]
        elif item_type == "path":
            s_item["path"] = serialize_path(item["path"])
        elif item_type == "text":
            s_item["text"] = item["text"]
            font = item["font"]
            size = font.pointSizeF() if font.pointSizeF() > 0 else 24.0
            s_item["font"] = {
                "family": font.family(),
                "size": size,
                "bold": font.bold(),
                "italic": font.italic(),
            }
            s_item["color"] = color_to_hex(item["color"])
            s_item["scale"] = item["scale"]
        elif item_type == "pixmap":
            s_item["pixmap"] = pixmap_to_base64(item["pixmap"], cache=pix_cache, allow_jpeg=False)
            rect = item["rect"]
            s_item["rect"] = [rect.x(), rect.y(), rect.width(), rect.height()]
            if item.get("has_border", False):
                s_item["has_border"] = True
            if item.get("has_shadow", False):
                s_item["has_shadow"] = True
        elif item_type == "stamp":
            s_item["number"] = item["number"]
            s_item["radius"] = item["radius"]
            s_item["bg_color"] = color_to_hex(item["bg_color"])
            s_item["text_color"] = color_to_hex(item["text_color"])
        elif item_type == "label_stamp":
            s_item["label"] = item.get("label", "重要")
            s_item["bg_color"] = color_to_hex(item["bg_color"])
            s_item["text_color"] = color_to_hex(item["text_color"])
            s_item["scale_factor"] = float(item.get("scale_factor", 1.0))
        elif item_type == "callout":
            br = item["box_rect"]
            tp = item["tip_point"]
            s_item["box_rect"] = [br.x(), br.y(), br.width(), br.height()]
            s_item["tip_point"] = [tp.x(), tp.y()]
            s_item["text"] = item["text"]
            font = item["font"]
            size = font.pointSizeF() if font.pointSizeF() > 0 else 20.0
            s_item["font"] = {
                "family": font.family(),
                "size": size,
                "bold": font.bold(),
                "italic": font.italic(),
            }
            s_item["color"] = color_to_hex(item["color"])
            if item.get("manual_box_size", False):
                s_item["manual_box_size"] = True
        elif item_type == "spotlight":
            rect = item["rect"]
            s_item["rect"] = [rect.x(), rect.y(), rect.width(), rect.height()]
            s_item["dim_alpha"] = item.get("dim_alpha", 115)
            s_item["corner_radius"] = item.get("corner_radius", 8.0)
        elif item_type == "magnifier":
            rect = item["rect"]
            so = item.get("source_offset", QPointF(0.0, 0.0))
            s_item["rect"] = [rect.x(), rect.y(), rect.width(), rect.height()]
            s_item["zoom_factor"] = float(item.get("zoom_factor", 2.0))
            s_item["is_circle"] = bool(item.get("is_circle", True))
            s_item["source_offset"] = [so.x(), so.y()]

        rot = float(item.get("rotation", 0.0))
        if abs(rot) > 1e-6:
            s_item["rotation"] = rot
            if "origin" in item:
                o = item["origin"]
                s_item["origin"] = [o.x(), o.y()]

        serialized_items.append(s_item)

    # 不透明な背景画像はJPEG高品質(95)でエンコードして保存速度と容量を大幅改善
    bg_pixmap_base64 = pixmap_to_base64(state["bg_pixmap"], cache=pix_cache, allow_jpeg=True)
    bg_rect = state["bg_rect"]
    original_image_rect = state["original_image_rect"]

    return {
        "bg_pixmap": bg_pixmap_base64,
        "bg_rect": [bg_rect.x(), bg_rect.y(), bg_rect.width(), bg_rect.height()],
        "original_image_rect": [
            original_image_rect.x(), original_image_rect.y(),
            original_image_rect.width(), original_image_rect.height()
        ],
        "next_stamp_number": int(state.get("next_stamp_number", 1)),
        "items": serialized_items,
    }


def serialize_project(scene, page_states=None, current_page=0):
    """単一ページまたは複数ページ全体を.hwiプロジェクト辞書へシリアライズする"""
    pix_cache = {}
    if page_states and len(page_states) > 1:
        pages_json = [serialize_scene_state_dict(st, pix_cache=pix_cache) for st in page_states]
        cur_idx = max(0, min(len(pages_json) - 1, int(current_page)))
        active = pages_json[cur_idx]
        return {
            "version": PROJECT_FORMAT_VERSION,
            "bg_pixmap": active["bg_pixmap"],
            "bg_rect": active["bg_rect"],
            "original_image_rect": active["original_image_rect"],
            "items": active["items"],
            "current_page": cur_idx,
            "pages": pages_json,
        }

    single = serialize_scene_state_dict(scene.get_scene_state(), pix_cache=pix_cache)
    return {
        "version": PROJECT_FORMAT_VERSION,
        "bg_pixmap": single["bg_pixmap"],
        "bg_rect": single["bg_rect"],
        "original_image_rect": single["original_image_rect"],
        "next_stamp_number": single["next_stamp_number"],
        "items": single["items"],
    }


def serialize_workspace_tabs(tab_entries, current_tab_index=0):
    """複数のタブを1つの.hwiワークスペース辞書へシリアライズする"""
    if not tab_entries:
        raise ValueError("保存対象のタブがありません。")
    pix_cache = {}
    serialized_tabs = []
    for entry in tab_entries:
        page_states = entry.get("page_states") or []
        if not page_states:
            continue
        pages_json = [serialize_scene_state_dict(st, pix_cache=pix_cache) for st in page_states]
        cur_page = max(0, min(len(pages_json) - 1, int(entry.get("current_page", 0))))
        serialized_tabs.append({
            "title": str(entry.get("title", "")),
            "filename": str(entry.get("filename", "")),
            "ext": str(entry.get("ext", "")),
            "current_page": cur_page,
            "pages": pages_json,
        })

    if not serialized_tabs:
        raise ValueError("保存対象のタブがありません。")

    cur_tab = max(0, min(len(serialized_tabs) - 1, int(current_tab_index)))
    active_tab_json = serialized_tabs[cur_tab]
    active_page = active_tab_json["pages"][active_tab_json["current_page"]]
    return {
        "version": PROJECT_FORMAT_VERSION,
        "type": "workspace_tabs",
        "current_tab": cur_tab,
        "tabs": serialized_tabs,
        # 旧形式互換フォールバックとしてアクティブタブのアクティブページをルートに格納
        "bg_pixmap": active_page["bg_pixmap"],
        "bg_rect": active_page["bg_rect"],
        "original_image_rect": active_page["original_image_rect"],
        "next_stamp_number": active_page.get("next_stamp_number", 1),
        "items": active_page["items"],
    }


def deserialize_scene_state_dict(page_data):
    """JSON化された1ページ分のデータを検証し、AnnotationScene用のstate辞書へ変換する"""
    if not isinstance(page_data, dict) or "items" not in page_data:
        raise ValueError("プロジェクトファイルの形式が正しくありません。")

    bg_pixmap = base64_to_pixmap(page_data.get("bg_pixmap", ""))
    br = page_data.get("bg_rect")
    if br and len(br) == 4:
        bg_rect = QRectF(br[0], br[1], br[2], br[3])
    else:
        bg_rect = QRectF(bg_pixmap.rect())

    oir = page_data.get("original_image_rect")
    if oir and len(oir) == 4:
        orig_img_rect = QRectF(oir[0], oir[1], oir[2], oir[3])
    else:
        orig_img_rect = QRectF(bg_rect)

    items_state = []
    max_stamp = 0
    for item_data in page_data.get("items", []):
        item_type = item_data.get("type")
        pos_raw = item_data.get("pos", [0.0, 0.0])
        pos = QPointF(pos_raw[0], pos_raw[1])

        pen = deserialize_pen(item_data["pen"]) if "pen" in item_data else QPen(Qt.GlobalColor.red)
        brush = deserialize_brush(item_data["brush"]) if "brush" in item_data else QBrush(Qt.BrushStyle.NoBrush)

        entry = None
        if item_type == "line":
            c = item_data["line"]
            entry = {"type": "line", "line": QLineF(c[0], c[1], c[2], c[3]), "pen": pen, "pos": pos}
        elif item_type == "arrow":
            c = item_data["line"]
            entry = {
                "type": "arrow",
                "line": QLineF(c[0], c[1], c[2], c[3]),
                "pen": pen,
                "double_ended": bool(item_data.get("double_ended", False)),
                "pos": pos,
            }
        elif item_type == "curve_arrow":
            p1 = item_data["p1"]
            p2 = item_data["p2"]
            ctrl = item_data.get("ctrl")
            entry = {
                "type": "curve_arrow",
                "p1": QPointF(p1[0], p1[1]),
                "p2": QPointF(p2[0], p2[1]),
                "ctrl": QPointF(ctrl[0], ctrl[1]) if ctrl and len(ctrl) == 2 else CurvedArrowItem.default_ctrl(
                    QPointF(p1[0], p1[1]), QPointF(p2[0], p2[1]), bool(item_data.get("elbow", False))
                ),
                "pen": pen,
                "elbow": bool(item_data.get("elbow", False)),
                "double_ended": bool(item_data.get("double_ended", False)),
                "pos": pos,
            }
        elif item_type == "rect":
            c = item_data["rect"]
            entry = {
                "type": "rect",
                "rect": QRectF(c[0], c[1], c[2], c[3]),
                "pen": pen,
                "brush": brush,
                "corner_radius": float(item_data.get("corner_radius", 0.0)),
                "pos": pos,
            }
        elif item_type == "ellipse":
            c = item_data["rect"]
            entry = {
                "type": "ellipse",
                "rect": QRectF(c[0], c[1], c[2], c[3]),
                "pen": pen,
                "brush": brush,
                "pos": pos,
            }
        elif item_type == "polygon":
            poly_pts = [QPointF(pt[0], pt[1]) for pt in item_data["polygon"]]
            entry = {
                "type": "polygon",
                "polygon": QPolygonF(poly_pts),
                "pen": pen,
                "brush": brush,
                "pos": pos,
            }
        elif item_type == "path":
            entry = {
                "type": "path",
                "path": deserialize_path(item_data["path"]),
                "pen": pen,
                "brush": brush,
                "pos": pos,
            }
        elif item_type == "text":
            f_data = item_data.get("font", {})
            font = QFont(f_data.get("family", DEFAULT_FONT_FAMILY))
            font.setPointSizeF(max(1.0, float(f_data.get("size", 24.0))))
            font.setBold(bool(f_data.get("bold", False)))
            font.setItalic(bool(f_data.get("italic", False)))
            entry = {
                "type": "text",
                "text": item_data.get("text", ""),
                "font": font,
                "color": hex_to_color(item_data.get("color", "#ffff0000")),
                "pen": deserialize_pen(item_data["pen"]) if "pen" in item_data else QPen(Qt.PenStyle.NoPen),
                "brush": brush,
                "scale": float(item_data.get("scale", 1.0)),
                "pos": pos,
            }
        elif item_type == "pixmap":
            pix = base64_to_pixmap(item_data.get("pixmap", ""))
            c = item_data["rect"]
            entry = {
                "type": "pixmap",
                "pixmap": pix,
                "rect": QRectF(c[0], c[1], c[2], c[3]),
                "has_border": bool(item_data.get("has_border", False)),
                "has_shadow": bool(item_data.get("has_shadow", False)),
                "pos": pos,
            }
        elif item_type == "stamp":
            num = int(item_data.get("number", 1))
            max_stamp = max(max_stamp, num)
            entry = {
                "type": "stamp",
                "number": num,
                "radius": float(item_data.get("radius", 20.0)),
                "bg_color": hex_to_color(item_data.get("bg_color", "#ffe53935")),
                "text_color": hex_to_color(item_data.get("text_color", "#ffffffff")),
                "pos": pos,
            }
        elif item_type == "label_stamp":
            entry = {
                "type": "label_stamp",
                "label": item_data.get("label", "重要"),
                "bg_color": hex_to_color(item_data.get("bg_color", "#ffd32f2f")),
                "text_color": hex_to_color(item_data.get("text_color", "#ffffffff")),
                "scale_factor": float(item_data.get("scale_factor", 1.0)),
                "pos": pos,
            }
        elif item_type == "callout":
            br_c = item_data["box_rect"]
            tp_c = item_data["tip_point"]
            f_data = item_data.get("font", {})
            font = QFont(f_data.get("family", DEFAULT_FONT_FAMILY))
            font.setPointSizeF(max(1.0, float(f_data.get("size", 20.0))))
            font.setBold(bool(f_data.get("bold", False)))
            font.setItalic(bool(f_data.get("italic", False)))
            c_brush = deserialize_brush(item_data["brush"]) if "brush" in item_data else QBrush(Qt.GlobalColor.white)
            entry = {
                "type": "callout",
                "box_rect": QRectF(br_c[0], br_c[1], br_c[2], br_c[3]),
                "tip_point": QPointF(tp_c[0], tp_c[1]),
                "text": item_data.get("text", ""),
                "font": font,
                "color": hex_to_color(item_data.get("color", "#ffff0000")),
                "pen": pen,
                "brush": c_brush,
                "manual_box_size": bool(item_data.get("manual_box_size", False)),
                "pos": pos,
            }
        elif item_type == "spotlight":
            c = item_data["rect"]
            entry = {
                "type": "spotlight",
                "rect": QRectF(c[0], c[1], c[2], c[3]),
                "pen": pen,
                "dim_alpha": int(item_data.get("dim_alpha", 115)),
                "corner_radius": float(item_data.get("corner_radius", 8.0)),
                "pos": pos,
            }
        elif item_type == "magnifier":
            c = item_data["rect"]
            so = item_data.get("source_offset", [0.0, 0.0])
            entry = {
                "type": "magnifier",
                "rect": QRectF(c[0], c[1], c[2], c[3]),
                "pen": pen,
                "zoom_factor": float(item_data.get("zoom_factor", 2.0)),
                "is_circle": bool(item_data.get("is_circle", True)),
                "source_offset": QPointF(so[0], so[1]) if so and len(so) == 2 else QPointF(0.0, 0.0),
                "pos": pos,
            }

        if entry is not None:
            if "rotation" in item_data:
                entry["rotation"] = float(item_data["rotation"])
                if "origin" in item_data and len(item_data["origin"]) == 2:
                    o = item_data["origin"]
                    entry["origin"] = QPointF(o[0], o[1])
            items_state.append(entry)

    saved_next = int(page_data.get("next_stamp_number", 0))
    next_stamp = max(saved_next, max_stamp + 1) if (saved_next > 0 or max_stamp > 0) else 1

    return {
        "items": items_state,
        "bg_pixmap": bg_pixmap,
        "bg_rect": bg_rect,
        "original_image_rect": orig_img_rect,
        "next_stamp_number": next_stamp,
    }


def deserialize_project_pages(project_data):
    """プロジェクト辞書から全ページのstateリストと初期表示ページ番号を復元する"""
    if not isinstance(project_data, dict):
        raise ValueError("プロジェクトファイルの形式が正しくありません。")
    raw_pages = project_data.get("pages")
    if isinstance(raw_pages, list) and len(raw_pages) > 0:
        states = [deserialize_scene_state_dict(p) for p in raw_pages]
        cur_page = max(0, min(len(states) - 1, int(project_data.get("current_page", 0))))
        return states, cur_page
    single_state = deserialize_scene_state_dict(project_data)
    return [single_state], 0


def deserialize_workspace_tabs(project_data):
    """workspace_tabs形式の.hwi辞書から全タブの状態リストと初期表示タブ番号を復元する"""
    if not isinstance(project_data, dict) or project_data.get("type") != "workspace_tabs":
        raise ValueError("まとめ保存プロジェクトの形式が正しくありません。")
    raw_tabs = project_data.get("tabs")
    if not isinstance(raw_tabs, list) or len(raw_tabs) == 0:
        raise ValueError("まとめ保存プロジェクトにタブデータが含まれていません。")
    restored = []
    for tab_data in raw_tabs:
        if not isinstance(tab_data, dict):
            continue
        raw_pages = tab_data.get("pages")
        if not isinstance(raw_pages, list) or len(raw_pages) == 0:
            continue
        states = [deserialize_scene_state_dict(p) for p in raw_pages]
        cur_page = max(0, min(len(states) - 1, int(tab_data.get("current_page", 0))))
        restored.append({
            "title": str(tab_data.get("title", "")),
            "filename": str(tab_data.get("filename", "")),
            "ext": str(tab_data.get("ext", "")),
            "current_page": cur_page,
            "states": states,
        })
    if not restored:
        raise ValueError("復元できるタブデータが見つかりませんでした。")
    cur_tab = max(0, min(len(restored) - 1, int(project_data.get("current_tab", 0))))
    return restored, cur_tab


def deserialize_project(project_data, scene):
    """プロジェクトデータを事前検証・構築してから安全にシーンへ適用する"""
    states, cur_page = deserialize_project_pages(project_data)
    scene.load_state_as_clean(states[cur_page], is_modified=False)
    return states, cur_page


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
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _apply_preset(self, index):
        _, w, h = self.PRESETS[index]
        if w is not None and h is not None:
            self.width_spin.setValue(w)
            self.height_spin.setValue(h)

    def _choose_color(self):
        color = QColorDialog.getColor(
            self.bg_color, self, "キャンバスの背景色を選択",
            QColorDialog.ColorDialogOption.ShowAlphaChannel
        )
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


class QuickTextDialog(QDialog):
    """定型文ボタン・履歴・Ctrl+Enter即確定を備えた高速テキスト入力ダイアログ"""
    def __init__(
        self,
        parent=None,
        title="テキスト入力",
        prompt="文字を入力してください (Ctrl+Enterで確定):",
        initial_text="",
        recent_texts=None,
        show_bg_option=False,
        initial_bg_checked=False,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(440, 260)

        layout = QVBoxLayout(self)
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
        self.text_edit.submitRequested.connect(self.accept)
        layout.addWidget(self.text_edit, 1)

        self.bg_checkbox = None
        if show_bg_option:
            self.bg_checkbox = QCheckBox("見やすい背景・枠を付ける（塗りつぶしON）", self)
            self.bg_checkbox.setChecked(bool(initial_bg_checked))
            layout.addWidget(self.bg_checkbox)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("確定 (Ctrl+Enter)")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.text_edit.setFocus()
        if initial_text:
            self.text_edit.selectAll()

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

        cancel_btn = QPushButton("✕ キャンセル (Esc)", self)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(
            "QPushButton { background-color: #F3F5F8; color: #2B3645; border: 1px solid #C8D2DE; "
            "border-radius: 5px; padding: 5px 12px; font-size: 9pt; min-width: 0px; }"
            "QPushButton:hover { background-color: #E5ECF4; }"
        )
        cancel_btn.clicked.connect(self.cancelClicked.emit)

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
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "連結する画像またはPDFを選択",
            self._default_dir,
            "Images/PDF (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.pdf)",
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
        painter = QPainter(self)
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
                <tr><td width="24" valign="top">⚡</td><td><b>高速化 ＆ 安定性強化</b>：連続スクロール二分探索・描画キャッシュ・アトミック保存に対応</td></tr>
                <tr><td valign="top">⚙️</td><td><b>設定の保存ボタン対応</b>：ツールバー右端等からアプリと同じフォルダへ専用JSON保存</td></tr>
                <tr><td valign="top">📸</td><td><b>画面撮影 ＆ ワンクリック画像コピー</b>：マルチモニター対応、撮って即チャット貼付</td></tr>
                <tr><td valign="top">💬</td><td><b>吹き出し・カーブ/折れ線矢印・定型スタンプ</b>：重要・確認・OK等を1クリック配置</td></tr>
                <tr><td valign="top">🔍</td><td><b>ルーペ拡大鏡・スポットライト・ぼかし/モザイク</b>：強調と機密保護を瞬時に</td></tr>
                <tr><td valign="top">✂️</td><td><b>消しゴム・整列配置・切り抜き・余白調整・複数ページPDF/.hwi完全対応</b></td></tr>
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
                ("🎨 8色クイックカラー", "左/右クリック", "ツールバー上段の8色から1クリックで色変更。左クリックで線/枠色（文字選択中は文字色）、Shift+左で文字色、右クリックで背景/塗色が変わります。"),
                ("💉 スポイト", "I", "画像上の任意の色を吸い取ります。左クリックで線/枠色、右クリック（またはShift+左クリック）で背景/塗色へセットします。"),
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
                ("🔒 上書き禁止 / 保存 / 名前を付けて保存", "Ctrl+S / Shift+S", "PDFを開いたときは初期設定で赤色の「🔒 上書き禁止中」バッジ（ツールバー左端・画面右下ステータスバー）とタブの「🔒」表示が有効になり、元ファイルへの直接上書き（Ctrl+S / Ctrl+P）を防いで「名前を付けて保存」を案内します。現在開いているタブだけ上書きを許可したい場合はツールバーまたは右下の「🔒 上書き禁止中」をクリックして「🔓 上書き可」へ切り替えでき、PDF・画像・プロジェクト(.hwi)を開いたときの初期動作自体は「▾」メニュー（または「ファイル」→「🔒 上書き保護の初期設定」）から個別に切り替えて「⚙️ 設定を保存」で保存できます。複数ページPDFは編集していないページも元の高画質のまま維持して1つのPDFに保存します。"),
                ("📦 プロジェクト保存 (.hwi)", "Ctrl+P", "すべての注釈を動かせる状態のまま高速保存します。複数ページPDFを開いている場合も全ページ分の注釈を丸ごと保存・再開できます。"),
                ("📑 全タブをまとめて保存", "Ctrl+Shift+P", "開いている全タブを1つのPDF（閲覧・共有用）または1つの.hwi（全タブと注釈をそのまま復元できる編集用）にまとめて名前を付けて保存できます。"),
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
            ],
        ),
        (
            "1キーで瞬時にツール切替（文字入力欄以外）",
            [
                ("V / Esc", "選択・移動ツールへ戻る（配置待ち・切り抜きキャンセルも可）"),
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
            "1. 「I」キーでスポイトを選び、消したい文字の周りの背景色を「右クリック」で吸い取ります（背景/塗色が自動設定されます）。\n"
            "2. 「R」キーで四角ツールを選び、線/枠色も背景色に合わせるか細くして、消したい部分を四角く囲めば綺麗に隠せます。",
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

    def __init__(self, parent=None, initial_tab=0):
        super().__init__(parent)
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
        hint = QLabel("ヒント: F1キーでいつでもこのヘルプを開けます。上部検索欄でツールやショートカットを絞り込めます。", self)
        hint.setStyleSheet("color: #666666; font-size: 9pt;")
        footer.addWidget(hint, 1)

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

    def _make_browser(self):
        b = QTextBrowser(self)
        b.setOpenExternalLinks(True)
        b.setFont(QFont(DEFAULT_FONT_FAMILY, 9))
        b.setStyleSheet("QTextBrowser { background-color: #FFFFFF; border: none; padding: 8px; }")
        return b

    def _open_about(self):
        dlg = AboutDialog(self.parent() or self)
        dlg.exec()

    def _render_quick_start(self):
        html = f"""
        <div style="font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: 9pt; color: #222222;">
          <div style="font-size: 11pt; font-weight: bold; color: #163B65; margin-bottom: 8px;">
            最短 3 ステップで「撮って・書いて・すぐ伝える」
          </div>

          <table width="100%" cellpadding="10" cellspacing="6">
            <tr>
              <td width="33%" valign="top" style="background-color: #EEF5FD; border: 1px solid #C6DDF5;">
                <div style="font-size: 10pt; font-weight: bold; color: #005FB8; margin-bottom: 4px;">STEP 1. 用意する</div>
                <div>
                  ・<b>📸 画面撮影</b>（Ctrl+Shift+A）で画面を切り取り<br>
                  ・<b>📂 開く</b> またはドラッグ＆ドロップで画像・PDFを開く<br>
                  ・スクショ後に <b>Ctrl+V</b> で即貼り付け
                </div>
              </td>
              <td width="33%" valign="top" style="background-color: #EEF8F0; border: 1px solid #C3E3C8;">
                <div style="font-size: 10pt; font-weight: bold; color: #2E7D32; margin-bottom: 4px;">STEP 2. サッと書く</div>
                <div>
                  ・<b>💬 吹き出し (B)</b> や <b>矢印 (A)</b> で指し示す<br>
                  ・<b>🔦 スポットライト (S)</b> で注目箇所を際立たせる<br>
                  ・上段の<b>8色パレット</b>で1クリック色変更
                </div>
              </td>
              <td width="33%" valign="top" style="background-color: #FFF6E8; border: 1px solid #F3D4A5;">
                <div style="font-size: 10pt; font-weight: bold; color: #C66A00; margin-bottom: 4px;">STEP 3. すぐ送る</div>
                <div>
                  ・<b>📋 画像コピー</b>（Ctrl+Shift+C）を1クリック<br>
                  ・チャットやメール・資料に <b>Ctrl+V</b> で送信完了<br>
                  ・必要なら <b>💾 保存</b> や <b>📦 .hwi保存</b> で残す
                </div>
              </td>
            </tr>
          </table>

          <div style="font-size: 10pt; font-weight: bold; color: #163B65; margin-top: 12px; margin-bottom: 6px;">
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
              <td style="border-bottom: 1px solid #E1E5EB;">左クリックで線色、右クリックで背景/塗色に画像の色を取得。文字の消し込みにも活躍します。</td>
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

        # 1. ツールガイド
        guide_parts = [f"<div style=\"font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: 9pt; color: #222222;\">"]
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
                f"padding: 5px 10px; font-weight: bold; color: {accent_hex}; font-size: 10pt; margin-top: 8px;'>"
                f"{cat_title}</div>"
                "<table width='100%' cellpadding='6' cellspacing='0' style='border-collapse: collapse; margin-bottom: 6px;'>"
            )
            for name, key_hint, desc in matched:
                guide_parts.append(
                    f"<tr>"
                    f"<td width='165' valign='top' style='border-bottom: 1px solid #E5E9EF;'><b>{name}</b></td>"
                    f"<td width='105' valign='top' style='border-bottom: 1px solid #E5E9EF;'>"
                    f"<span style='background-color: #EEF1F5; border: 1px solid #CFD6DF; padding: 1px 6px; color: #333333; font-size: 8pt;'>{key_hint}</span></td>"
                    f"<td valign='top' style='border-bottom: 1px solid #E5E9EF;'>{desc}</td>"
                    f"</tr>"
                )
            guide_parts.append("</table>")
        if guide_hits == 0:
            guide_parts.append("<p style='color: #777777; padding: 16px;'>該当するツール・機能が見つかりませんでした。</p>")
        guide_parts.append("</div>")
        self.guide_browser.setHtml("".join(guide_parts))

        # 2. ショートカット一覧
        sc_parts = [f"<div style=\"font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: 9pt; color: #222222;\">"]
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
                f"padding: 5px 10px; font-weight: bold; color: #163B65; font-size: 10pt; margin-top: 8px;'>"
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
        tips_parts = [f"<div style=\"font-family: '{DEFAULT_FONT_FAMILY}', sans-serif; font-size: 9pt; color: #222222;\">"]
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
                f"<div style='font-weight: bold; color: #163B65; font-size: 10pt; margin-bottom: 4px;'>{title}</div>"
                f"<div style='color: #333333; line-height: 1.5;'>{body_html}</div>"
                f"</td></tr></table>"
            )
        if tips_hits == 0:
            tips_parts.append("<p style='color: #777777; padding: 16px;'>該当する活用コツ・Q&amp;Aが見つかりませんでした。</p>")
        tips_parts.append("</div>")
        self.tips_browser.setHtml("".join(tips_parts))

        return guide_hits, sc_hits, tips_hits


class PageThumbnailPanel(QFrame):
    """複数ページPDF / プロジェクトのページ一覧サムネイルパネル（遅延描画・キャッシュ付き）"""
    pageSelected = pyqtSignal(int)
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


class DocumentTab:
    """1つのタブごとに独立したキャンバス・注釈・PDF・保存状態を保持する管理クラス"""
    def __init__(self, scene, view):
        self.scene = scene
        self.view = view
        self.current_pdf_doc = None
        self.current_pdf_page = 0
        self.virtual_page_count = 0
        self.pdf_page_states = {}
        self.pdf_modified_pages = set()
        self.pdf_thumbnail_cache = {}
        self.is_continuous_active = False
        self.continuous_page_rects = []
        self.continuous_loaded_pages = set()
        self.continuous_page_signatures = {}
        self.current_filename = ""
        self.current_dir = ""
        self.current_ext = ""
        self.current_file_path = ""
        self.custom_title = ""
        self.confirm_overwrite_original = False
        self.overwrite_protected = False

    def clear_continuous_meta(self):
        self.is_continuous_active = False
        self.continuous_page_rects = []
        self.continuous_loaded_pages.clear()
        self.continuous_page_signatures.clear()

    def total_page_count(self):
        if self.current_pdf_doc is not None and len(self.current_pdf_doc) > 0:
            return len(self.current_pdf_doc)
        if self.virtual_page_count > 1:
            return self.virtual_page_count
        return 0

    def has_any_unsaved_changes(self):
        return self.scene.has_unsaved_changes or bool(self.pdf_modified_pages)

    def is_empty(self):
        return (
            self.scene.bg_item is None
            and not self.current_file_path
            and not self.custom_title
            and not self.has_any_unsaved_changes()
            and self.current_pdf_doc is None
        )

    def base_display_name(self):
        if self.current_file_path:
            return os.path.basename(self.current_file_path)
        if self.custom_title:
            return self.custom_title
        if self.scene.bg_item is not None:
            return "無題キャンバス"
        return "新規タブ"

    def display_title(self):
        total = self.total_page_count()
        name = self.base_display_name()
        if (self.current_file_path or self.custom_title) and (total > 1 or self.current_pdf_doc is not None):
            shown_total = total if total > 0 else 1
            title = f"{name} ({self.current_pdf_page + 1}/{shown_total})"
        else:
            title = name
        if self.overwrite_protected:
            title = f"🔒 {title}"
        if self.has_any_unsaved_changes():
            title = f"* {title}"
        return title


class AdvancedAnnotationApp(QMainWindow):
    TOOL_HINTS = {
        "select": "クリックで選択・移動 / ダブルクリックで文字編集 / 複数選択→右クリックで整列 / 上部緑丸で回転",
        "line": "ドラッグで描画 / Shiftで水平・垂直・45°固定 / カーブ・折れ線矢印は選択後に中央オレンジ丸で変形",
        "shape": "ドラッグで描画（連番・定型スタンプはクリック配置）/ Shiftで正方形・正円 / ルーペは水色丸で引き出し拡大",
        "text": "左クリックで文字を配置（そのままクリック位置に連続追加可 / 右クリックまたはEscキーで選択に戻る）",
        "callout": "指したい場所から吹き出しを置きたい場所へドラッグ → コメント入力で連続作成（Escで選択に戻る）",
        "eraser": "左ドラッグで触れた注釈アイテムをまとめて消去（太さ変更で消しゴムサイズ調整 / Escで選択に戻る）",
        "crop": "残したい範囲をドラッグして選択 → Enterキーまたは下のボタンで切り抜き確定（Escでキャンセル）",
        "margin": "周囲の青いバーを外へドラッグで余白拡張・内へドラッグで余白削減（色は背景/塗色）",
        "eyedropper": "左クリックで線/枠色に色を取得 / 右クリック(またはShift+左クリック)で背景/塗色に取得",
    }

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setGeometry(100, 100, 1280, 820)

        icon_path = resource_path("icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self._is_loading_settings = True
        self._settings_dirty = False
        self._app_settings = self._default_app_settings_dict()
        loaded_settings = self._read_settings_file()
        if loaded_settings is not None:
            self._app_settings.update(loaded_settings)
        self.recent_files = _normalize_recent_files(self._app_settings.get("recent_files", []))

        # タブ間共有の注釈オブジェクトクリップボード
        self.shared_object_clipboard = {
            "items": [],
            "source_scene_id": None,
            "last_paste_scene_id": None,
            "paste_count": 0,
        }
        self._tab_map = {}  # QWidget(view) -> DocumentTab
        self._active_doc_tab = None
        self._is_closing = False
        self._last_coords_text = None
        self._last_coords_pair = None
        self._last_canvas_text = None
        self._last_window_title = None
        self._has_system_clipboard_image = False

        self.pdf_nav_wheel_mode = self._app_settings["pdf_nav_wheel_mode"]
        if self.pdf_nav_wheel_mode not in ALLOWED_PDF_NAV_WHEEL_MODES:
            self.pdf_nav_wheel_mode = "continuous"
        self.pdf_nav_thumbnails = bool(self._app_settings["pdf_nav_thumbnails"])
        self.pdf_nav_page_keys = bool(self._app_settings["pdf_nav_page_keys"])
        self.pdf_overwrite_protected = bool(self._app_settings.get("pdf_overwrite_protected", True))
        self.image_overwrite_protected = bool(self._app_settings.get("image_overwrite_protected", False))
        self.hwi_overwrite_protected = bool(self._app_settings.get("hwi_overwrite_protected", False))
        self._continuous_scroll_syncing = False
        self._continuous_render_timer = QTimer(self)
        self._continuous_render_timer.setSingleShot(True)
        self._continuous_render_timer.setInterval(45)
        self._continuous_render_timer.timeout.connect(self._flush_continuous_visible_render)

        central_container = QWidget(self)
        central_layout = QVBoxLayout(central_container)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)

        workspace_row = QWidget(central_container)
        workspace_layout = QHBoxLayout(workspace_row)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)

        # 複数ページPDF用サムネイル一覧パネル（設定ONかつ複数ページ時のみ表示）
        self.thumbnail_panel = PageThumbnailPanel(workspace_row)
        self.thumbnail_panel.pageSelected.connect(self.go_to_page)
        self.thumbnail_panel.closeRequested.connect(lambda: self.set_pdf_nav_thumbnails(False))
        self.thumbnail_panel.hide()
        workspace_layout.addWidget(self.thumbnail_panel)

        # 複数ファイル用タブウィジェット
        self.doc_tabs = QTabWidget(workspace_row)
        self.doc_tabs.setDocumentMode(True)
        self.doc_tabs.setTabsClosable(True)
        self.doc_tabs.setMovable(True)
        self.doc_tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.doc_tabs.setUsesScrollButtons(True)
        self.doc_tabs.tabBar().setExpanding(False)
        self.doc_tabs.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.doc_tabs.tabBar().customContextMenuRequested.connect(self._show_tab_context_menu)

        self.tab_sort_menu = self._build_tab_sort_menu(self)

        corner_widget = QWidget(self.doc_tabs)
        corner_layout = QHBoxLayout(corner_widget)
        corner_layout.setContentsMargins(0, 0, 2, 0)
        corner_layout.setSpacing(1)

        self.tab_sort_btn = QToolButton(corner_widget)
        self.tab_sort_btn.setText("⇅")
        self.tab_sort_btn.setToolTip("タブの順番を並べ替え（昇順・降順・更新日時・種類など）")
        self.tab_sort_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_sort_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tab_sort_btn.setMenu(self.tab_sort_menu)
        self.tab_sort_btn.setEnabled(False)
        self.tab_sort_btn.setStyleSheet(
            "QToolButton { font-size: 10pt; font-weight: bold; padding: 2px 7px; "
            "color: #163B65; border: none; border-radius: 3px; min-height: 20px; }"
            "QToolButton:hover { background-color: #E3EEF9; color: #005FB8; }"
            "QToolButton:disabled { color: #A6ABB2; background-color: transparent; }"
            "QToolButton::menu-indicator { image: none; width: 0px; }"
        )
        corner_layout.addWidget(self.tab_sort_btn)

        add_tab_btn = QToolButton(corner_widget)
        add_tab_btn.setText("＋")
        add_tab_btn.setToolTip("新しいタブを開く (Ctrl+T)")
        add_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_tab_btn.setStyleSheet(
            "QToolButton { font-size: 11pt; font-weight: bold; padding: 2px 9px; "
            "color: #005FB8; border: none; border-radius: 3px; min-height: 20px; }"
            "QToolButton:hover { background-color: #E3EEF9; }"
        )
        add_tab_btn.clicked.connect(lambda: self.new_empty_tab(switch=True))
        corner_layout.addWidget(add_tab_btn)

        self.doc_tabs.setCornerWidget(corner_widget, Qt.Corner.TopRightCorner)

        workspace_layout.addWidget(self.doc_tabs, 1)
        central_layout.addWidget(workspace_row, 1)

        self.quick_hint_bar = self._build_quick_hint_bar(central_container)
        central_layout.addWidget(self.quick_hint_bar)

        show_hints = bool(self._app_settings["show_quick_hint_bar"])
        self.quick_hint_bar.setVisible(show_hints)

        self.setCentralWidget(central_container)

        # 最初のタブを生成
        self._create_document_tab(switch=True)

        self.toast = ToastBanner(central_container)
        self.crop_bar = CropActionBar(central_container)
        self.crop_bar.confirmClicked.connect(self.confirm_crop)
        self.crop_bar.cancelClicked.connect(self.cancel_crop)

        self.doc_tabs.currentChanged.connect(self._on_tab_changed)
        self.doc_tabs.tabCloseRequested.connect(self.close_tab)

        self._prev_tool_before_eyedropper = "select"
        self._capture_overlay = None
        self._capture_insert_mode = False
        self._capture_was_maximized = False

        # クリップボードの直近コピー元（アプリ内アイテム vs OSクリップボード）を追跡
        self._clipboard_source = "system"
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            mime = clipboard.mimeData()
            self._has_system_clipboard_image = bool(mime and mime.hasImage())
            clipboard.dataChanged.connect(self._on_system_clipboard_changed)

        # 線太さ・文字サイズの手入力時デバウンスUndo保存タイマー
        self._pen_width_save_timer = QTimer(self)
        self._pen_width_save_timer.setSingleShot(True)
        self._pen_width_save_timer.setInterval(450)
        self._pen_width_save_timer.timeout.connect(self._commit_pending_property_state)
        self._pending_property_commit = False

        # エクスプローラー等から連続して届く複数ファイルをまとめて自然順ソートして開くタイマー
        self._pending_external_files = []
        self._pending_external_activate = False
        self._is_opening_external_batch = False
        self._external_batch_started_at = 0.0
        self._external_open_timer = QTimer(self)
        self._external_open_timer.setSingleShot(True)
        self._external_open_timer.setInterval(260)
        self._external_open_timer.timeout.connect(self._flush_external_files)

        self._init_core_actions()
        self.init_menubar()
        self.init_toolbar()
        self.init_statusbar()

        self._apply_scene_settings(self.scene, self._app_settings)
        self._sync_toolbar_from_active_scene()
        self.set_tool("select")
        self.update_color_icons()
        self.update_ui_state()
        self._is_loading_settings = False

    # --- アクティブタブ状態への透過プロパティ（既存コードと完全整合） ---
    def _active_tab(self):
        return self._active_doc_tab

    @property
    def scene(self):
        return self._active_doc_tab.scene if self._active_doc_tab is not None else None

    @property
    def view(self):
        return self._active_doc_tab.view if self._active_doc_tab is not None else None

    @property
    def current_pdf_doc(self):
        return self._active_doc_tab.current_pdf_doc if self._active_doc_tab is not None else None

    @current_pdf_doc.setter
    def current_pdf_doc(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_pdf_doc = value

    @property
    def current_pdf_page(self):
        return self._active_doc_tab.current_pdf_page if self._active_doc_tab is not None else 0

    @current_pdf_page.setter
    def current_pdf_page(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_pdf_page = value

    @property
    def virtual_page_count(self):
        return self._active_doc_tab.virtual_page_count if self._active_doc_tab is not None else 0

    @virtual_page_count.setter
    def virtual_page_count(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.virtual_page_count = value

    @property
    def pdf_page_states(self):
        return self._active_doc_tab.pdf_page_states if self._active_doc_tab is not None else {}

    @pdf_page_states.setter
    def pdf_page_states(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.pdf_page_states = value

    @property
    def pdf_modified_pages(self):
        return self._active_doc_tab.pdf_modified_pages if self._active_doc_tab is not None else set()

    @pdf_modified_pages.setter
    def pdf_modified_pages(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.pdf_modified_pages = value

    @property
    def current_filename(self):
        return self._active_doc_tab.current_filename if self._active_doc_tab is not None else ""

    @current_filename.setter
    def current_filename(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_filename = value

    @property
    def current_dir(self):
        return self._active_doc_tab.current_dir if self._active_doc_tab is not None else ""

    @current_dir.setter
    def current_dir(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_dir = value

    @property
    def current_ext(self):
        return self._active_doc_tab.current_ext if self._active_doc_tab is not None else ""

    @current_ext.setter
    def current_ext(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_ext = value

    @property
    def current_file_path(self):
        return self._active_doc_tab.current_file_path if self._active_doc_tab is not None else ""

    @current_file_path.setter
    def current_file_path(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_file_path = value

    @property
    def _confirm_overwrite_original(self):
        return self._active_doc_tab.confirm_overwrite_original if self._active_doc_tab is not None else False

    @_confirm_overwrite_original.setter
    def _confirm_overwrite_original(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.confirm_overwrite_original = bool(value)

    @property
    def _overwrite_protected(self):
        return self._active_doc_tab.overwrite_protected if self._active_doc_tab is not None else False

    @_overwrite_protected.setter
    def _overwrite_protected(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.overwrite_protected = bool(value)

    def _find_overwrite_protected_tab(self, file_path):
        """指定パスを開いていて上書き禁止が有効なタブがあれば返す"""
        if not file_path:
            return None
        norm = os.path.normcase(os.path.abspath(file_path))
        for i in range(self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            tab = self._tab_map.get(w)
            if (
                tab is not None
                and tab.overwrite_protected
                and tab.current_file_path
                and os.path.normcase(os.path.abspath(tab.current_file_path)) == norm
            ):
                return tab
        return None

    def _create_document_tab(self, switch=True):
        """新しい独立したドキュメントタブ（Scene + View）を生成して追加する"""
        prev_tab = self._active_doc_tab
        new_scene = AnnotationScene(self)
        new_view = CustomGraphicsView(new_scene, self.doc_tabs)

        # 現在の描画ツール・色・太さ・フォント設定を新タブへ引き継ぐ
        if prev_tab is not None and prev_tab.scene is not None:
            ps = prev_tab.scene
            new_scene.current_line_type = ps.current_line_type
            new_scene.current_shape_type = ps.current_shape_type
            new_scene.current_pen_style = ps.current_pen_style
            new_scene.current_pen_color = QColor(ps.current_pen_color)
            new_scene.current_text_color = QColor(ps.current_text_color)
            new_scene.current_brush_color = QColor(ps.current_brush_color)
            new_scene.current_fill_mode = ps.current_fill_mode
            new_scene.pen_width = ps.pen_width
            new_scene.current_font_size = ps.current_font_size
            new_scene.current_font_family = ps.current_font_family
            new_scene.current_font_bold = ps.current_font_bold
            new_scene.current_font_italic = ps.current_font_italic
            new_scene.current_label_stamp = ps.current_label_stamp
            new_scene.show_grid = ps.show_grid
            new_scene.recent_texts = list(ps.recent_texts)

        tab = DocumentTab(new_scene, new_view)
        self._tab_map[new_view] = tab

        new_scene.selectionChanged.connect(lambda t=tab: self._on_tab_selection_changed(t))
        new_scene.stateChanged.connect(lambda t=tab: self._on_tab_state_changed(t))
        new_scene.mouseSceneMoved.connect(lambda p, t=tab: self._on_tab_mouse_moved(t, p))
        new_scene.statusMessageRequested.connect(lambda msg, ms, t=tab: self._on_tab_status_message(t, msg, ms))
        new_scene.cropSelectionChanged.connect(lambda has_v, t=tab: self._on_tab_crop_selection_changed(t, has_v))
        new_view.zoomChanged.connect(lambda z, t=tab: self._on_tab_zoom_changed(t, z))
        new_view.filesDropped.connect(self._on_files_dropped)
        new_view.pageWheelRequested.connect(lambda d, t=tab: self._on_tab_page_wheel(t, d))
        if new_view.verticalScrollBar() is not None:
            new_view.verticalScrollBar().valueChanged.connect(lambda _v, t=tab: self._on_tab_vertical_scroll(t))

        idx = self.doc_tabs.addTab(new_view, self._escape_tab_label(tab.display_title()))
        if self._active_doc_tab is None or switch:
            self._active_doc_tab = tab
            self.doc_tabs.setCurrentIndex(idx)
        return tab

    @staticmethod
    def _safe_disconnect_signal(sig):
        with contextlib.suppress(Exception):
            sig.disconnect()

    def _disconnect_tab_signals(self, tab):
        """タブ破棄・アプリ終了時にシーン/ビューからのシグナル発火によるRuntimeErrorを防止する"""
        if tab is None:
            return
        sc = tab.scene
        if _is_qt_alive(sc):
            sc.blockSignals(True)
            for sig in (
                sc.selectionChanged,
                sc.stateChanged,
                sc.mouseSceneMoved,
                sc.statusMessageRequested,
                sc.cropSelectionChanged,
            ):
                self._safe_disconnect_signal(sig)
        vw = tab.view
        if _is_qt_alive(vw):
            for sig in (vw.zoomChanged, vw.fileDropped, vw.filesDropped, vw.pageWheelRequested):
                self._safe_disconnect_signal(sig)
            if vw.verticalScrollBar() is not None:
                self._safe_disconnect_signal(vw.verticalScrollBar().valueChanged)

    def _on_tab_selection_changed(self, tab):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self.sync_properties_from_selection()

    def _on_tab_state_changed(self, tab):
        if self._is_closing or not _is_qt_alive(tab.scene):
            return
        self._update_tab_title(tab)
        if tab is self._active_doc_tab:
            self.update_ui_state()

    def _on_tab_mouse_moved(self, tab, scene_pos):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self._update_cursor_coords(scene_pos)

    def _on_tab_status_message(self, tab, text, timeout_ms):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self._show_status_hint(text, timeout_ms)

    def _on_tab_crop_selection_changed(self, tab, has_valid):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self._on_crop_selection_changed(has_valid)

    def _on_tab_zoom_changed(self, tab, zoom_factor):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.view):
            return
        self._on_zoom_changed(zoom_factor)

    def _on_tab_page_wheel(self, tab, delta):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self.change_page(delta)

    def _flush_continuous_visible_render(self):
        tab = self._active_doc_tab
        if self._is_closing or tab is None or not tab.is_continuous_active:
            return
        self._ensure_continuous_visible_pages(tab)

    def _on_tab_vertical_scroll(self, tab):
        if self._is_closing or tab is not self._active_doc_tab or not tab.is_continuous_active:
            return
        if not _is_qt_alive(tab.view) or not _is_qt_alive(tab.scene):
            return
        if not self._continuous_scroll_syncing:
            self._update_current_page_from_scroll(tab)
        # 未読込PDFページがあるときのみ軽量デバウンスで高精細レンダリング（高速スクロール時の引っかかりを防止）
        if tab.current_pdf_doc is not None and len(tab.continuous_loaded_pages) < len(tab.continuous_page_rects):
            self._continuous_render_timer.start()

    def _tab_index_of(self, tab):
        return self.doc_tabs.indexOf(tab.view) if tab is not None else -1

    @staticmethod
    def _escape_tab_label(text):
        """ファイル名に&が含まれていてもQtのニーモニック誤解釈を防ぐ"""
        return text.replace("&", "&&")

    @staticmethod
    def _format_tab_tooltip(tab, raw_title):
        base_tip = tab.current_file_path if tab.current_file_path else raw_title
        if tab.overwrite_protected:
            return f"{base_tip}\n状態: 🔒 上書き禁止中（元のファイルを保護）"
        return base_tip

    def _update_tab_title(self, tab):
        idx = self._tab_index_of(tab)
        if idx >= 0:
            raw_title = tab.display_title()
            label = self._escape_tab_label(raw_title)
            if self.doc_tabs.tabText(idx) != label:
                self.doc_tabs.setTabText(idx, label)
            tip = self._format_tab_tooltip(tab, raw_title)
            if self.doc_tabs.tabToolTip(idx) != tip:
                self.doc_tabs.setTabToolTip(idx, tip)

    def _update_all_tab_titles(self):
        for i in range(self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            tab = self._tab_map.get(w)
            if tab is not None:
                raw_title = tab.display_title()
                label = self._escape_tab_label(raw_title)
                if self.doc_tabs.tabText(i) != label:
                    self.doc_tabs.setTabText(i, label)
                tip = self._format_tab_tooltip(tab, raw_title)
                if self.doc_tabs.tabToolTip(i) != tip:
                    self.doc_tabs.setTabToolTip(i, tip)

    def _sync_overlays_to_active_view(self):
        if hasattr(self, "toast") and self.toast is not None and self.toast.isVisible():
            self.toast._reposition()
            self.toast.raise_()
        if hasattr(self, "crop_bar") and self.crop_bar is not None and self.crop_bar.isVisible():
            self.crop_bar.reposition()
            self.crop_bar.raise_()

    def _sync_toolbar_from_active_scene(self):
        """アクティブタブの描画設定をツールバー表示へ同期する"""
        if self.scene is None or not hasattr(self, "width_combo"):
            return
        sc = self.scene
        self.width_combo.blockSignals(True)
        self.width_combo.setCurrentText(str(round(sc.pen_width, 1)))
        self.width_combo.blockSignals(False)

        self.font_size_combo.blockSignals(True)
        self.font_size_combo.setCurrentText(str(round(sc.current_font_size, 1)))
        self.font_size_combo.blockSignals(False)

        self.fill_combo.blockSignals(True)
        self.fill_combo.setCurrentIndex(sc.current_fill_mode)
        self.fill_combo.blockSignals(False)

        if sc.current_line_type in LINE_TYPES:
            self.line_combo.blockSignals(True)
            self.line_combo.setCurrentIndex(LINE_TYPES.index(sc.current_line_type))
            self.line_combo.blockSignals(False)
        if sc.current_shape_type in SHAPE_TYPES:
            self.shape_combo.blockSignals(True)
            self.shape_combo.setCurrentIndex(SHAPE_TYPES.index(sc.current_shape_type))
            self.shape_combo.blockSignals(False)

        if hasattr(self, "pen_style_actions") and sc.current_pen_style in self.pen_style_actions:
            self.pen_style_actions[sc.current_pen_style].setChecked(True)
        if hasattr(self, "bold_action"):
            self.bold_action.setChecked(sc.current_font_bold)
        if hasattr(self, "italic_action"):
            self.italic_action.setChecked(sc.current_font_italic)
        if hasattr(self, "grid_action"):
            self.grid_action.setChecked(sc.show_grid)
        if hasattr(self, "tool_actions"):
            for tid, action in self.tool_actions.items():
                action.setChecked(tid == sc.current_tool)
        self._sync_view_mode_for_tool(self._active_doc_tab)
        self.update_color_icons()

    def _sync_view_mode_for_tool(self, tab):
        """現在のツールに応じてビューのドラッグモード（ラバーバンド範囲選択等）とカーソルを同期する"""
        if tab is None or tab.view is None or tab.scene is None:
            return
        tool_id = tab.scene.current_tool
        if tool_id == "select":
            tab.view.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
            tab.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        elif tool_id == "margin":
            tab.view.setDragMode(QGraphicsView.DragMode.NoDrag)
            tab.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        else:
            tab.view.setDragMode(QGraphicsView.DragMode.NoDrag)
            tab.view.viewport().setCursor(Qt.CursorShape.CrossCursor)

    def _on_tab_changed(self, index):
        if index < 0:
            return
        self._commit_pending_property_state()
        prev_tab = self._active_doc_tab
        widget = self.doc_tabs.widget(index)
        new_tab = self._tab_map.get(widget)
        if new_tab is None:
            return
        if prev_tab is not None and prev_tab is not new_tab:
            prev_tab.scene.clear_eyedropper()
            prev_tab.scene.clear_eraser_cursor()
            if prev_tab.scene.pending_text_item is not None:
                prev_tab.scene.removeItem(prev_tab.scene.pending_text_item)
                prev_tab.scene.pending_text_item = None
                prev_tab.scene.current_tool = "select"
            elif prev_tab.scene.current_tool == "eyedropper":
                prev_tab.scene.current_tool = "select"
            # 直前タブのツール・色・太さ等の描画設定を新タブへ引き継ぐ（切り抜き/余白調整中は選択に戻す）
            ps = prev_tab.scene
            ns = new_tab.scene
            ns.current_line_type = ps.current_line_type
            ns.current_shape_type = ps.current_shape_type
            ns.current_pen_style = ps.current_pen_style
            ns.current_pen_color = QColor(ps.current_pen_color)
            ns.current_text_color = QColor(ps.current_text_color)
            ns.current_brush_color = QColor(ps.current_brush_color)
            ns.current_fill_mode = ps.current_fill_mode
            ns.pen_width = ps.pen_width
            ns.current_font_size = ps.current_font_size
            ns.current_font_family = ps.current_font_family
            ns.current_font_bold = ps.current_font_bold
            ns.current_font_italic = ps.current_font_italic
            ns.current_label_stamp = ps.current_label_stamp
            ns.recent_texts = list(ps.recent_texts)
            if ns.current_tool in ("crop", "margin", "eyedropper", "eraser") and ns.bg_item is None:
                ns.current_tool = "select"

        self._active_doc_tab = new_tab
        self._sync_overlays_to_active_view()
        self._sync_toolbar_from_active_scene()

        if (
            hasattr(self, "status_coords_label")
            and new_tab.scene.bg_item is None
            and self._last_coords_text != "X: -, Y: -"
        ):
            self._last_coords_pair = None
            self._last_coords_text = "X: -, Y: -"
            self.status_coords_label.setText("X: -, Y: -")

        if hasattr(self, "status_zoom_label"):
            pct = int(round(new_tab.view.current_zoom() * 100.0))
            self.status_zoom_label.setText(f"ズーム: {pct}%")
        if hasattr(self, "status_hint_label"):
            self.status_hint_label.setText(self.TOOL_HINTS.get(new_tab.scene.current_tool, ""))
        if hasattr(self, "crop_bar"):
            has_valid_crop = bool(
                new_tab.scene.current_tool == "crop"
                and new_tab.scene.crop_rect is not None
                and new_tab.scene.crop_rect.width() >= 10.0
                and new_tab.scene.crop_rect.height() >= 10.0
            )
            if has_valid_crop:
                self.crop_bar.reposition()
                self.crop_bar.show()
                self.crop_bar.raise_()
            else:
                self.crop_bar.hide()

        self.update_ui_state()
        new_tab.view.setFocus()

    def new_empty_tab(self, switch=True):
        """新しい空タブを追加する"""
        tab = self._create_document_tab(switch=switch)
        self.update_ui_state()
        return tab

    def _prepare_tab_for_new_document(self):
        """新規ファイルを開く際、現在のタブが空なら再利用し、そうでなければ新タブを作成する"""
        cur = self._active_doc_tab
        if cur is None or not cur.is_empty():
            return self._create_document_tab(switch=True)
        return cur

    def _find_tab_by_path(self, file_path):
        norm = os.path.normcase(os.path.abspath(file_path))
        for i in range(self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            tab = self._tab_map.get(w)
            if (
                tab is not None
                and tab.current_file_path
                and os.path.normcase(os.path.abspath(tab.current_file_path)) == norm
            ):
                return i, tab
        return -1, None

    def _close_tab_pdf(self, tab):
        if tab is not None and tab.current_pdf_doc is not None:
            with contextlib.suppress(Exception):
                tab.current_pdf_doc.close()
            tab.current_pdf_doc = None
        if tab is not None:
            tab.current_pdf_page = 0
            tab.virtual_page_count = 0
            tab.pdf_page_states.clear()
            tab.pdf_modified_pages.clear()
            tab.pdf_thumbnail_cache.clear()
            tab.clear_continuous_meta()

    def _confirm_discard_tab(self, tab):
        if tab is None:
            return True
        if tab is self._active_doc_tab:
            self._commit_pending_property_state()
        if tab.has_any_unsaved_changes():
            name = tab.base_display_name()
            reply = QMessageBox.question(
                self, "確認",
                f"「{name}」に保存されていない変更があります。\n変更を破棄して閉じてもよろしいですか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            return reply == QMessageBox.StandardButton.Yes
        return True

    def close_tab(self, index=None):
        """指定したインデックス（省略時はアクティブタブ）のタブを閉じる"""
        if index is None:
            index = self.doc_tabs.currentIndex()
        if index < 0 or index >= self.doc_tabs.count():
            return False
        widget = self.doc_tabs.widget(index)
        tab = self._tab_map.get(widget)
        if tab is None:
            return False
        if not self._confirm_discard_tab(tab):
            return False

        self.thumbnail_panel.clear_panel()
        self._close_tab_pdf(tab)
        self._disconnect_tab_signals(tab)
        old_scene = tab.scene

        # 最後の1タブを閉じる場合は空のタブに差し替えて常に操作可能状態を維持
        if self.doc_tabs.count() <= 1:
            self._tab_map.pop(widget, None)
            self._create_document_tab(switch=True)
            old_idx = self.doc_tabs.indexOf(widget)
            if old_idx >= 0:
                self.doc_tabs.removeTab(old_idx)
            widget.setScene(None)
            widget.deleteLater()
            old_scene.deleteLater()
            self._sync_overlays_to_active_view()
            self.update_ui_state()
            return True

        self._tab_map.pop(widget, None)
        self.doc_tabs.removeTab(index)
        widget.setScene(None)
        widget.deleteLater()
        old_scene.deleteLater()

        new_idx = self.doc_tabs.currentIndex()
        if new_idx >= 0:
            cur_w = self.doc_tabs.widget(new_idx)
            if self._tab_map.get(cur_w) is not self._active_doc_tab:
                self._on_tab_changed(new_idx)
            else:
                self.update_ui_state()
        return True

    def close_other_tabs(self, keep_index):
        """指定タブ以外のすべてのタブを閉じる"""
        if keep_index < 0 or keep_index >= self.doc_tabs.count():
            return
        keep_widget = self.doc_tabs.widget(keep_index)
        targets = [self.doc_tabs.widget(i) for i in range(self.doc_tabs.count()) if self.doc_tabs.widget(i) is not keep_widget]
        for w in targets:
            idx = self.doc_tabs.indexOf(w)
            if idx >= 0 and not self.close_tab(idx):
                break

    def switch_tab_relative(self, delta):
        """次のタブ / 前のタブへ循環切替する"""
        count = self.doc_tabs.count()
        if count <= 1:
            return
        nxt = (self.doc_tabs.currentIndex() + delta) % count
        self.doc_tabs.setCurrentIndex(nxt)

    def _build_tab_sort_menu(self, parent=None):
        """複数タブの並べ替え条件（昇順・降順・更新日時・種類など）を選ぶ共通メニュー"""
        menu = QMenu("⇅ タブを並べ替え", parent)
        groups = [
            [
                ("ファイル名（昇順: A→Z / 1→10）", "name", False),
                ("ファイル名（降順: Z→A / 10→1）", "name", True),
            ],
            [
                ("更新日時（新しい順 / 降順）", "mtime", True),
                ("更新日時（古い順 / 昇順）", "mtime", False),
            ],
            [
                ("種類・拡張子（昇順）", "type", False),
                ("種類・拡張子（降順）", "type", True),
            ],
            [
                ("ファイルサイズ（大きい順 / 降順）", "size", True),
                ("ファイルサイズ（小さい順 / 昇順）", "size", False),
            ],
            [
                ("フォルダ順（昇順）", "folder", False),
                ("フォルダ順（降順）", "folder", True),
            ],
            [
                ("ページ数（多い順 / 降順）", "page_count", True),
                ("ページ数（少ない順 / 昇順）", "page_count", False),
            ],
            [
                ("現在の順番を逆にする", "reverse", False),
            ],
        ]
        for g_idx, items in enumerate(groups):
            if g_idx > 0:
                menu.addSeparator()
            for label, by, desc in items:
                act = QAction(label, menu)
                act.triggered.connect(lambda checked=False, b=by, d=desc: self.sort_tabs(by=b, descending=d, notify=True))
                menu.addAction(act)
        return menu

    def _show_tab_context_menu(self, pos):
        bar = self.doc_tabs.tabBar()
        idx = bar.tabAt(pos)
        menu = QMenu(self)
        new_act = menu.addAction("＋ 新しいタブ (Ctrl+T)")
        close_act = menu.addAction("タブを閉じる (Ctrl+W)")
        close_act.setEnabled(idx >= 0)
        close_others_act = menu.addAction("他のタブをすべて閉じる")
        close_others_act.setEnabled(idx >= 0 and self.doc_tabs.count() > 1)
        menu.addSeparator()
        sort_menu_act = menu.addMenu(self.tab_sort_menu)
        sort_menu_act.setEnabled(self.doc_tabs.count() > 1)
        menu.addSeparator()
        save_all_act = menu.addAction("📑 全タブをまとめて保存... (Ctrl+Shift+P)")
        save_all_act.setEnabled(bool(self._content_tabs()))
        chosen = menu.exec(bar.mapToGlobal(pos))
        if chosen == new_act:
            self.new_empty_tab(switch=True)
        elif chosen == close_act and idx >= 0:
            self.close_tab(idx)
        elif chosen == close_others_act and idx >= 0:
            self.close_other_tabs(idx)
        elif chosen == save_all_act:
            self.save_all_tabs_as()

    def _active_undo(self):
        if self.scene is not None:
            self.scene.undo()

    def _active_redo(self):
        if self.scene is not None:
            self.scene.redo()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.toast.isVisible():
            self.toast._reposition()
        if self.crop_bar.isVisible():
            self.crop_bar.reposition()

    def keyPressEvent(self, event):
        """テキスト入力中でなければ1キーでツールや太さを瞬時に切り替える"""
        if not self._is_text_input_focused():
            mods = event.modifiers()
            if mods == Qt.KeyboardModifier.NoModifier:
                key = event.key()
                if key == Qt.Key.Key_V:
                    self.set_tool("select")
                    event.accept()
                    return
                if key == Qt.Key.Key_L:
                    self._select_line_combo_type("line")
                    event.accept()
                    return
                if key == Qt.Key.Key_A:
                    self._select_line_combo_type("arrow")
                    event.accept()
                    return
                if key == Qt.Key.Key_K:
                    self._select_line_combo_type("curve_arrow")
                    event.accept()
                    return
                if key == Qt.Key.Key_J:
                    self._select_line_combo_type("elbow_arrow")
                    event.accept()
                    return
                if key == Qt.Key.Key_P:
                    self._select_line_combo_type("freehand")
                    event.accept()
                    return
                if key == Qt.Key.Key_H:
                    self._select_line_combo_type("marker")
                    event.accept()
                    return
                if key == Qt.Key.Key_R:
                    self._select_shape_combo_type("rect")
                    event.accept()
                    return
                if key == Qt.Key.Key_O:
                    self._select_shape_combo_type("ellipse")
                    event.accept()
                    return
                if key == Qt.Key.Key_M:
                    self._select_shape_combo_type("mosaic")
                    event.accept()
                    return
                if key == Qt.Key.Key_U:
                    self._select_shape_combo_type("blur")
                    event.accept()
                    return
                if key == Qt.Key.Key_N:
                    self._select_shape_combo_type("stamp")
                    event.accept()
                    return
                if key == Qt.Key.Key_G:
                    self._select_shape_combo_type("label_stamp")
                    event.accept()
                    return
                if key == Qt.Key.Key_S:
                    self._select_shape_combo_type("spotlight")
                    event.accept()
                    return
                if key == Qt.Key.Key_Z:
                    self._select_shape_combo_type("magnifier")
                    event.accept()
                    return
                if key == Qt.Key.Key_E:
                    self.set_tool("eraser")
                    event.accept()
                    return
                if key == Qt.Key.Key_T:
                    self.set_tool("text")
                    event.accept()
                    return
                if key == Qt.Key.Key_B:
                    self.set_tool("callout")
                    event.accept()
                    return
                if key == Qt.Key.Key_C:
                    self.set_tool("crop")
                    event.accept()
                    return
                if key == Qt.Key.Key_I:
                    self.set_tool("eyedropper")
                    event.accept()
                    return
                if key == Qt.Key.Key_BracketLeft:
                    self._step_pen_width(-1)
                    event.accept()
                    return
                if key == Qt.Key.Key_BracketRight:
                    self._step_pen_width(1)
                    event.accept()
                    return
                if self.pdf_nav_page_keys and self._total_page_count() > 1:
                    if key == Qt.Key.Key_PageUp:
                        self.change_page(-1)
                        event.accept()
                        return
                    if key == Qt.Key.Key_PageDown:
                        self.change_page(1)
                        event.accept()
                        return
        super().keyPressEvent(event)

    def _select_line_combo_type(self, line_type):
        if line_type in LINE_TYPES:
            idx = LINE_TYPES.index(line_type)
            self.line_combo.blockSignals(True)
            self.line_combo.setCurrentIndex(idx)
            self.line_combo.blockSignals(False)
            self.scene.current_line_type = line_type
            self.set_tool("line")

    def _select_shape_combo_type(self, shape_type):
        if shape_type in SHAPE_TYPES:
            idx = SHAPE_TYPES.index(shape_type)
            self.shape_combo.blockSignals(True)
            self.shape_combo.setCurrentIndex(idx)
            self.shape_combo.blockSignals(False)
            self.scene.current_shape_type = shape_type
            self.set_tool("shape")

    def _step_pen_width(self, delta):
        steps = [0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0, 30.0, 50.0]
        cur = self.scene.pen_width
        nearest = min(range(len(steps)), key=lambda i: abs(steps[i] - cur))
        nxt = max(0, min(len(steps) - 1, nearest + delta))
        new_val = steps[nxt]
        self.width_combo.blockSignals(True)
        self.width_combo.setCurrentText(str(new_val))
        self.width_combo.blockSignals(False)
        self.change_pen_width(new_val)
        self._commit_pending_property_state()
        self.show_toast(f"線の太さ: {new_val} px", 1000)

    def _on_system_clipboard_changed(self):
        self._clipboard_source = "system"
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData() if clipboard is not None else None
        self._has_system_clipboard_image = bool(mime and mime.hasImage())
        if hasattr(self, "paste_action"):
            self.update_ui_state()

    def mark_clipboard_source_scene(self):
        self._clipboard_source = "scene"
        if hasattr(self, "paste_action"):
            self.update_ui_state()

    def _add_recent_file(self, file_path):
        norm = os.path.normpath(file_path)
        updated = [p for p in self.recent_files if os.path.normcase(p) != os.path.normcase(norm)]
        updated.insert(0, norm)
        self.recent_files = _normalize_recent_files(updated)
        self._update_app_settings({"recent_files": list(self.recent_files)})
        self._rebuild_recent_menu()

    def _rebuild_recent_menu(self):
        if not hasattr(self, "recent_menu"):
            return
        self.recent_menu.clear()
        if not self.recent_files:
            empty_act = self.recent_menu.addAction("（履歴なし）")
            empty_act.setEnabled(False)
            return
        for path in self.recent_files:
            act = self.recent_menu.addAction(os.path.basename(path))
            act.setToolTip(path)
            act.triggered.connect(lambda checked=False, p=path: self.open_file_path(p))
        self.recent_menu.addSeparator()
        clear_act = self.recent_menu.addAction("履歴をクリア")
        clear_act.triggered.connect(self._clear_recent_files)

    def _clear_recent_files(self):
        self.recent_files.clear()
        self._update_app_settings({"recent_files": []})
        self._rebuild_recent_menu()

    def _init_core_actions(self):
        """メニューバーとツールバーで同一インスタンスを共有する主要QActionを一元生成する"""
        self.open_action = QAction("📂 開く", self)
        self.open_action.setShortcut(QKeySequence("Ctrl+O"))
        self.open_action.setToolTip("画像・PDF・プロジェクトファイルを開く (Ctrl+O)")
        self.open_action.triggered.connect(self.open_file)

        self.save_action = QAction("💾 保存", self)
        self.save_action.setShortcut(QKeySequence("Ctrl+S"))
        self.save_action.setToolTip("上書き保存 (Ctrl+S)")
        self.save_action.triggered.connect(self.save_file)

        self.save_as_action = QAction("💾 名前を付けて保存", self)
        self.save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.save_as_action.setToolTip("画像やPDFとして別名保存 (Ctrl+Shift+S)")
        self.save_as_action.triggered.connect(self.save_file_as)

        self.save_project_action = QAction("📦 プロジェクト保存", self)
        self.save_project_action.setShortcut(QKeySequence("Ctrl+P"))
        self.save_project_action.setToolTip("再編集可能なプロジェクト(.hwi)として保存 (Ctrl+P)")
        self.save_project_action.triggered.connect(self.save_project)

        self.save_all_tabs_action = QAction("📑 まとめ保存", self)
        self.save_all_tabs_action.setShortcut(QKeySequence("Ctrl+Shift+P"))
        self.save_all_tabs_action.setToolTip("開いている全タブを1つのPDFまたはプロジェクト(.hwi)にまとめて保存 (Ctrl+Shift+P)")
        self.save_all_tabs_action.triggered.connect(self.save_all_tabs_as)

        self.save_settings_action = QAction("⚙️ 設定を保存", self)
        self.save_settings_action.setToolTip(
            f"現在の表示・移動方法・上書き保護・描画初期設定をアプリと同じ場所に保存します ({SETTINGS_FILENAME})"
        )
        self.save_settings_action.triggered.connect(lambda: self.save_app_settings(notify=True))

        self.overwrite_protect_action = QAction("🔒 このタブを上書き禁止にする", self)
        self.overwrite_protect_action.setCheckable(True)
        self.overwrite_protect_action.setChecked(False)
        self.overwrite_protect_action.setToolTip("現在のタブへの上書き保存を禁止します")
        self.overwrite_protect_action.triggered.connect(self.toggle_overwrite_protection)

        self.pdf_overwrite_default_action = QAction("PDFを開いたときの初期設定: 🔒 上書き禁止にする", self)
        self.pdf_overwrite_default_action.setCheckable(True)
        self.pdf_overwrite_default_action.setChecked(self.pdf_overwrite_protected)
        self.pdf_overwrite_default_action.setToolTip(
            "オンにすると、PDFファイルを開いたときに自動で「🔒 上書き禁止中」が有効になります（「⚙️ 設定保存」で次回起動時も維持）"
        )
        self.pdf_overwrite_default_action.triggered.connect(self.set_pdf_overwrite_default)

        self.image_overwrite_default_action = QAction("画像を開いたときの初期設定: 🔒 上書き禁止にする", self)
        self.image_overwrite_default_action.setCheckable(True)
        self.image_overwrite_default_action.setChecked(self.image_overwrite_protected)
        self.image_overwrite_default_action.setToolTip(
            "オンにすると、PNG/JPG等の画像を開いたときも自動で「🔒 上書き禁止中」が有効になります（「⚙️ 設定保存」で次回起動時も維持）"
        )
        self.image_overwrite_default_action.triggered.connect(self.set_image_overwrite_default)

        self.hwi_overwrite_default_action = QAction("プロジェクト(.hwi)を開いたときの初期設定: 🔒 上書き禁止にする", self)
        self.hwi_overwrite_default_action.setCheckable(True)
        self.hwi_overwrite_default_action.setChecked(self.hwi_overwrite_protected)
        self.hwi_overwrite_default_action.setToolTip(
            "オンにすると、プロジェクトファイル(.hwi)を開いたときも自動で「🔒 上書き禁止中」が有効になり上書きを防ぎます（「⚙️ 設定保存」で次回起動時も維持）"
        )
        self.hwi_overwrite_default_action.triggered.connect(self.set_hwi_overwrite_default)

        self.overwrite_protect_menu = QMenu(self)
        self.overwrite_protect_menu.addAction(self.pdf_overwrite_default_action)
        self.overwrite_protect_menu.addAction(self.image_overwrite_default_action)
        self.overwrite_protect_menu.addAction(self.hwi_overwrite_default_action)
        self.overwrite_protect_menu.addSeparator()
        self.overwrite_protect_menu.addAction(self.save_settings_action)

        self.undo_action = QAction("↩️ 戻る", self)
        self.undo_action.setShortcut(QKeySequence("Ctrl+Z"))
        self.undo_action.setToolTip("直前の操作を取り消す (Ctrl+Z)")
        self.undo_action.triggered.connect(self._active_undo)

        self.redo_action = QAction("↪️ 進む", self)
        self.redo_action.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.redo_action.setToolTip("取り消した操作をやり直す (Ctrl+Y / Ctrl+Shift+Z)")
        self.redo_action.triggered.connect(self._active_redo)

        self.copy_action = QAction("📄 コピー", self)
        self.copy_action.setShortcut(QKeySequence("Ctrl+C"))
        self.copy_action.setToolTip("選択中の注釈をコピー（別タブへも貼付可） (Ctrl+C)")
        self.copy_action.triggered.connect(self._shortcut_copy)

        self.cut_action = QAction("✂ 切取", self)
        self.cut_action.setShortcut(QKeySequence("Ctrl+X"))
        self.cut_action.setToolTip("選択中の注釈を切り取り（別タブへも貼付可） (Ctrl+X)")
        self.cut_action.triggered.connect(self._shortcut_cut)

        self.paste_action = QAction("📥 貼付", self)
        self.paste_action.setShortcut(QKeySequence("Ctrl+V"))
        self.paste_action.setToolTip("コピー/切り取りした注釈やクリップボード画像を貼り付け (Ctrl+V)")
        self.paste_action.triggered.connect(self._shortcut_paste)

        self.delete_action = QAction("🗑️ 削除", self)
        self.delete_action.setToolTip("選択中の注釈を削除 (Delete)")
        self.delete_action.triggered.connect(self._safe_delete_selected)

    def init_menubar(self):
        """メニューバーを構築する"""
        menubar = self.menuBar()

        # --- ファイルメニュー ---
        file_menu = menubar.addMenu("ファイル")

        new_canvas_act = QAction("新規キャンバス作成...", self)
        new_canvas_act.setShortcut(QKeySequence("Ctrl+N"))
        new_canvas_act.triggered.connect(self.create_new_canvas)
        file_menu.addAction(new_canvas_act)

        new_tab_act = QAction("新しいタブを開く", self)
        new_tab_act.setShortcut(QKeySequence("Ctrl+T"))
        new_tab_act.triggered.connect(lambda: self.new_empty_tab(switch=True))
        file_menu.addAction(new_tab_act)

        close_tab_act = QAction("現在のタブを閉じる", self)
        close_tab_act.setShortcut(QKeySequence("Ctrl+W"))
        close_tab_act.triggered.connect(lambda _checked=False: self.close_tab())
        file_menu.addAction(close_tab_act)

        file_menu.addAction(self.open_action)

        open_clip_act = QAction("クリップボードから新規作成", self)
        open_clip_act.setShortcut(QKeySequence("Ctrl+Shift+V"))
        open_clip_act.triggered.connect(self.open_from_clipboard)
        file_menu.addAction(open_clip_act)

        capture_act = QAction("画面を撮影して開く (範囲選択)", self)
        capture_act.setShortcut(QKeySequence("Ctrl+Shift+A"))
        capture_act.triggered.connect(lambda: self.start_screen_capture(insert_as_annotation=False))
        file_menu.addAction(capture_act)

        capture_ins_act = QAction("画面を撮影して注釈画像として挿入", self)
        capture_ins_act.triggered.connect(lambda: self.start_screen_capture(insert_as_annotation=True))
        file_menu.addAction(capture_ins_act)

        self.recent_menu = file_menu.addMenu("最近使ったファイル")
        self._rebuild_recent_menu()

        file_menu.addSeparator()

        file_menu.addAction(self.save_action)
        file_menu.addAction(self.overwrite_protect_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addAction(self.save_project_action)

        save_proj_as_act = QAction("名前を付けてプロジェクト保存...", self)
        save_proj_as_act.triggered.connect(self.save_project_as)
        file_menu.addAction(save_proj_as_act)

        file_menu.addAction(self.save_all_tabs_action)

        file_menu.addSeparator()

        self.copy_canvas_action = QAction("完成画像をクリップボードにコピー", self)
        self.copy_canvas_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.copy_canvas_action.triggered.connect(self.copy_canvas_to_clipboard)
        file_menu.addAction(self.copy_canvas_action)

        file_menu.addSeparator()

        overwrite_default_menu = file_menu.addMenu("🔒 上書き保護の初期設定")
        overwrite_default_menu.addAction(self.pdf_overwrite_default_action)
        overwrite_default_menu.addAction(self.image_overwrite_default_action)
        overwrite_default_menu.addAction(self.hwi_overwrite_default_action)
        overwrite_default_menu.addSeparator()
        overwrite_default_menu.addAction(self.save_settings_action)

        file_menu.addAction(self.save_settings_action)

        file_menu.addSeparator()

        exit_act = QAction("終了", self)
        exit_act.setShortcut(QKeySequence("Alt+F4"))
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        # --- 編集メニュー ---
        edit_menu = menubar.addMenu("編集")

        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)

        edit_menu.addSeparator()

        edit_menu.addAction(self.copy_action)
        edit_menu.addAction(self.cut_action)
        edit_menu.addAction(self.paste_action)

        dup_act = QAction("複製", self)
        dup_act.setShortcut(QKeySequence("Ctrl+D"))
        dup_act.triggered.connect(self._shortcut_duplicate)
        edit_menu.addAction(dup_act)

        sel_all_act = QAction("すべて選択", self)
        sel_all_act.setShortcut(QKeySequence("Ctrl+A"))
        sel_all_act.triggered.connect(self._shortcut_select_all)
        edit_menu.addAction(sel_all_act)

        edit_menu.addAction(self.delete_action)

        align_menu = edit_menu.addMenu("選択アイテムの整列・配置")
        for label, mode in (
            ("左揃え", "left"),
            ("左右中央揃え", "hcenter"),
            ("右揃え", "right"),
            ("上揃え", "top"),
            ("上下中央揃え", "vcenter"),
            ("下揃え", "bottom"),
            ("横方向に等間隔へ並べる (3個以上)", "dist_h"),
            ("縦方向に等間隔へ並べる (3個以上)", "dist_v"),
        ):
            act = QAction(label, self)
            act.triggered.connect(lambda checked=False, m=mode: self.scene.align_selected_items(m))
            align_menu.addAction(act)

        edit_menu.addSeparator()

        crop_menu_act = QAction("切り抜き (トリミング) (C)", self)
        crop_menu_act.triggered.connect(lambda: self.set_tool("crop"))
        edit_menu.addAction(crop_menu_act)

        stitch_act = QAction("画像を並べて連結 (Before / After 比較)...", self)
        stitch_act.triggered.connect(self.stitch_canvas_image)
        edit_menu.addAction(stitch_act)

        frame_shadow_act = QAction("外周に枠線・ドロップシャドウを追加...", self)
        frame_shadow_act.triggered.connect(self.add_canvas_frame_and_shadow)
        edit_menu.addAction(frame_shadow_act)

        rotate_menu = edit_menu.addMenu("キャンバスを回転")
        rot_cw = QAction("右に90°回転", self)
        rot_cw.triggered.connect(lambda: self.rotate_canvas(90))
        rotate_menu.addAction(rot_cw)

        rot_ccw = QAction("左に90°回転", self)
        rot_ccw.triggered.connect(lambda: self.rotate_canvas(-90))
        rotate_menu.addAction(rot_ccw)

        rot_180 = QAction("180°回転", self)
        rot_180.triggered.connect(lambda: self.rotate_canvas(180))
        rotate_menu.addAction(rot_180)

        edit_menu.addSeparator()

        stamp_num_act = QAction("連番スタンプの次番号を設定...", self)
        stamp_num_act.triggered.connect(self.configure_next_stamp_number)
        edit_menu.addAction(stamp_num_act)

        preset_stamp_menu = edit_menu.addMenu("定型スタンプの種類を選択")
        for preset in STAMP_PRESETS:
            p_lbl, _, _ = preset
            p_act = QAction(p_lbl, self)
            p_act.triggered.connect(lambda checked=False, pr=preset: self._choose_label_stamp_preset(pr))
            preset_stamp_menu.addAction(p_act)

        # --- 描画メニュー ---
        draw_menu = menubar.addMenu("描画")

        style_menu = draw_menu.addMenu("線スタイル")
        self.pen_style_group = QActionGroup(self)
        self.pen_style_group.setExclusive(True)
        self.pen_style_actions = {}
        for label, style in (
            ("実線", Qt.PenStyle.SolidLine),
            ("破線", Qt.PenStyle.DashLine),
            ("点線", Qt.PenStyle.DotLine),
        ):
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(style == Qt.PenStyle.SolidLine)
            act.triggered.connect(lambda checked=False, st=style: self.change_pen_style(st))
            self.pen_style_group.addAction(act)
            style_menu.addAction(act)
            self.pen_style_actions[style] = act

        draw_menu.addSeparator()

        font_act = QAction("テキストのフォント設定...", self)
        font_act.triggered.connect(self.choose_default_font)
        draw_menu.addAction(font_act)

        self.bold_action = QAction("太字", self)
        self.bold_action.setCheckable(True)
        self.bold_action.setShortcut(QKeySequence("Ctrl+B"))
        self.bold_action.triggered.connect(self.toggle_text_bold)
        draw_menu.addAction(self.bold_action)

        self.italic_action = QAction("斜体", self)
        self.italic_action.setCheckable(True)
        self.italic_action.setShortcut(QKeySequence("Ctrl+I"))
        self.italic_action.triggered.connect(self.toggle_text_italic)
        draw_menu.addAction(self.italic_action)

        # --- 表示メニュー ---
        view_menu = menubar.addMenu("表示")

        zi_act = QAction("拡大", self)
        zi_act.setShortcuts([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        zi_act.triggered.connect(self.zoom_in)
        view_menu.addAction(zi_act)

        zo_act = QAction("縮小", self)
        zo_act.setShortcut(QKeySequence("Ctrl+-"))
        zo_act.triggered.connect(self.zoom_out)
        view_menu.addAction(zo_act)

        zr_act = QAction("100%表示", self)
        zr_act.setShortcut(QKeySequence("Ctrl+0"))
        zr_act.triggered.connect(self.zoom_reset)
        view_menu.addAction(zr_act)

        zf_act = QAction("画面に合わせる", self)
        zf_act.setShortcut(QKeySequence("Ctrl+9"))
        zf_act.triggered.connect(self.fit_to_view)
        view_menu.addAction(zf_act)

        view_menu.addSeparator()

        self.grid_action = QAction("補助グリッドを表示", self)
        self.grid_action.setCheckable(True)
        self.grid_action.setShortcut(QKeySequence("Ctrl+G"))
        self.grid_action.triggered.connect(self.toggle_grid)
        view_menu.addAction(self.grid_action)

        self.hint_bar_action = QAction("操作ヒントバーを表示", self)
        self.hint_bar_action.setCheckable(True)
        self.hint_bar_action.setChecked(self.quick_hint_bar.isVisible())
        self.hint_bar_action.triggered.connect(self.toggle_quick_hint_bar)
        view_menu.addAction(self.hint_bar_action)

        # 複数ページPDFのページ移動方法サブメニュー（ツールバーのボタンと同一メニューを共有）
        self.page_nav_menu = self._build_page_nav_menu(self)
        view_menu.addMenu(self.page_nav_menu)

        view_menu.addSeparator()

        next_tab_act = QAction("次のタブへ切り替え", self)
        next_tab_act.setShortcut(QKeySequence("Ctrl+Tab"))
        next_tab_act.triggered.connect(lambda: self.switch_tab_relative(1))
        view_menu.addAction(next_tab_act)

        prev_tab_act = QAction("前のタブへ切り替え", self)
        prev_tab_act.setShortcut(QKeySequence("Ctrl+Shift+Tab"))
        prev_tab_act.triggered.connect(lambda: self.switch_tab_relative(-1))
        view_menu.addAction(prev_tab_act)

        self.tab_sort_menu_action = view_menu.addMenu(self.tab_sort_menu)
        self.tab_sort_menu_action.setEnabled(self.doc_tabs.count() > 1)

        # --- ヘルプメニュー ---
        help_menu = menubar.addMenu("ヘルプ")

        help_center_action = QAction("📖 使い方ガイド / ヘルプセンター", self)
        help_center_action.setShortcut(QKeySequence("F1"))
        help_center_action.triggered.connect(lambda: self.show_help_center(0))
        help_menu.addAction(help_center_action)

        tool_guide_action = QAction("🎨 ツール・機能ガイド", self)
        tool_guide_action.triggered.connect(lambda: self.show_help_center(1))
        help_menu.addAction(tool_guide_action)

        shortcuts_action = QAction("⌨️ キーボードショートカット一覧", self)
        shortcuts_action.triggered.connect(self.show_shortcuts_dialog)
        help_menu.addAction(shortcuts_action)

        tips_action = QAction("💡 素早く伝えるコツ・Q&A", self)
        tips_action.triggered.connect(lambda: self.show_help_center(3))
        help_menu.addAction(tips_action)

        readme_action = QAction("📄 Readmeを表示", self)
        readme_action.triggered.connect(self.show_readme)
        help_menu.addAction(readme_action)

        help_menu.addSeparator()

        version_action = QAction("ℹ️ バージョン情報", self)
        version_action.triggered.connect(self.show_version_info)
        help_menu.addAction(version_action)

    def show_help_center(self, initial_tab=0):
        """検索対応・タブ切替式の統合ヘルプセンターを開く"""
        dialog = HelpCenterDialog(self, initial_tab=initial_tab)
        dialog.exec()

    def show_shortcuts_dialog(self):
        """統合ヘルプセンターのショートカット一覧タブを開く"""
        self.show_help_center(2)

    def show_readme(self):
        """統合ヘルプセンターのReadmeタブを開く"""
        self.show_help_center(4)

    def show_version_info(self):
        """リッチなバージョン情報ダイアログを表示する"""
        dialog = AboutDialog(self)
        dialog.exec()

    def init_toolbar(self):
        # ＝＝＝ 1段目のツールバー（ファイル操作、表示、ページ遷移） ＝＝＝
        toolbar1 = QToolBar("File and View Toolbar")
        toolbar1.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar1)

        # 1. ファイル操作（メニューバーと同一QActionインスタンスを共有）
        toolbar1.addAction(self.save_action)
        self.overwrite_protect_btn = QToolButton(toolbar1)
        self.overwrite_protect_btn.setCheckable(True)
        self.overwrite_protect_btn.setChecked(False)
        self.overwrite_protect_btn.setText("🔓 上書き可")
        self.overwrite_protect_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.overwrite_protect_btn.setMenu(self.overwrite_protect_menu)
        self.overwrite_protect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.overwrite_protect_btn.clicked.connect(self.toggle_overwrite_protection)
        toolbar1.addWidget(self.overwrite_protect_btn)
        toolbar1.addAction(self.save_as_action)
        toolbar1.addAction(self.save_project_action)
        toolbar1.addAction(self.save_all_tabs_action)
        toolbar1.addAction(self.open_action)

        capture_toolbar_action = QAction("📸 画面撮影", self)
        capture_toolbar_action.setToolTip("画面の任意範囲を撮影してすぐ編集 (Ctrl+Shift+A)")
        capture_toolbar_action.triggered.connect(lambda: self.start_screen_capture(insert_as_annotation=False))
        toolbar1.addAction(capture_toolbar_action)

        copy_img_toolbar_action = QAction("📋 画像コピー", self)
        copy_img_toolbar_action.setToolTip("完成画像をクリップボードへコピーして即貼り付け共有 (Ctrl+Shift+C)")
        copy_img_toolbar_action.triggered.connect(self.copy_canvas_to_clipboard)
        toolbar1.addAction(copy_img_toolbar_action)

        toolbar1.addSeparator()

        # Undo/Redo（メニューバーと同一QActionインスタンスを共有）
        toolbar1.addAction(self.undo_action)
        toolbar1.addAction(self.redo_action)

        toolbar1.addSeparator()

        # ズーム操作
        zoom_out_action = QAction("🔍- 縮小", self)
        zoom_out_action.setToolTip("表示を縮小 (Ctrl+- / Ctrl+ホイール下)")
        zoom_out_action.triggered.connect(self.zoom_out)
        toolbar1.addAction(zoom_out_action)

        zoom_in_action = QAction("🔍+ 拡大", self)
        zoom_in_action.setToolTip("表示を拡大 (Ctrl++ / Ctrl+ホイール上)")
        zoom_in_action.triggered.connect(self.zoom_in)
        toolbar1.addAction(zoom_in_action)

        zoom_reset_action = QAction("🔍 100%", self)
        zoom_reset_action.setToolTip("等倍(100%)表示に戻す (Ctrl+0)")
        zoom_reset_action.triggered.connect(self.zoom_reset)
        toolbar1.addAction(zoom_reset_action)

        zoom_fit_action = QAction("🖥️ 全体表示", self)
        zoom_fit_action.setToolTip("画面サイズに合わせて全体を表示 (Ctrl+9)")
        zoom_fit_action.triggered.connect(self.fit_to_view)
        toolbar1.addAction(zoom_fit_action)

        toolbar1.addSeparator()

        # クイックカラーパレット（1クリック色切替）＋ スポイト
        palette_widget = QWidget(self)
        palette_layout = QHBoxLayout(palette_widget)
        palette_layout.setContentsMargins(2, 0, 2, 0)
        palette_layout.setSpacing(3)
        for cname, chex in QUICK_COLORS:
            sw = ColorSwatchButton(cname, chex, palette_widget)
            sw.leftPicked.connect(self._apply_quick_color_left)
            sw.rightPicked.connect(self._apply_quick_color_right)
            palette_layout.addWidget(sw)
        toolbar1.addWidget(palette_widget)

        self.tool_actions = {}
        act_eyedropper = QAction("💉 スポイト", self)
        act_eyedropper.setCheckable(True)
        act_eyedropper.setToolTip("画像上の色を取得 (I) [左クリック: 線/枠色 / 右クリック: 背景/塗色]")
        act_eyedropper.triggered.connect(lambda checked: self.set_tool("eyedropper"))
        toolbar1.addAction(act_eyedropper)
        self.tool_actions["eyedropper"] = act_eyedropper

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar1.addWidget(spacer)

        # ページ遷移
        self.prev_page_action = QAction("◀ 前ページ", self)
        self.prev_page_action.setToolTip("PDFの前のページへ移動")
        self.prev_page_action.triggered.connect(lambda: self.change_page(-1))
        self.prev_page_action.setEnabled(False)
        toolbar1.addAction(self.prev_page_action)

        self.page_jump_action = QAction("", self)
        self.page_jump_action.setToolTip("クリックしてページ番号を指定移動")
        self.page_jump_action.triggered.connect(self.jump_to_pdf_page)
        self.page_jump_action.setVisible(False)
        toolbar1.addAction(self.page_jump_action)

        self.next_page_action = QAction("次ページ ▶", self)
        self.next_page_action.setToolTip("PDFの次のページへ移動")
        self.next_page_action.triggered.connect(lambda: self.change_page(1))
        self.next_page_action.setEnabled(False)
        toolbar1.addAction(self.next_page_action)

        self.page_nav_btn = QToolButton(self)
        self.page_nav_btn.setText("移動方法 ▾")
        self.page_nav_btn.setToolTip("複数ページの移動方法（サムネイル・ホイール・キー）を選択")
        self.page_nav_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.page_nav_btn.setMenu(self.page_nav_menu)
        self.page_nav_btn_action = toolbar1.addWidget(self.page_nav_btn)
        self.page_nav_btn_action.setVisible(False)

        toolbar1.addSeparator()

        self.toolbar_save_settings_btn = QToolButton(self)
        self.toolbar_save_settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toolbar_save_settings_btn.clicked.connect(lambda: self.save_app_settings(notify=True))
        self._update_save_settings_button_ui()
        toolbar1.addWidget(self.toolbar_save_settings_btn)

        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)

        # ＝＝＝ 2段目のツールバー（描画ツール、色、太さ・サイズ） ＝＝＝
        toolbar2 = QToolBar("Draw Toolbar")
        toolbar2.setMovable(False)
        toolbar2.setIconSize(QSize(14, 14))
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar2)

        act_sel = QAction("↖️ 選択/移動", self)
        act_sel.setCheckable(True)
        act_sel.setToolTip("注釈の選択・移動・リサイズ (V / Esc)")
        act_sel.triggered.connect(lambda checked: self.set_tool("select"))
        toolbar2.addAction(act_sel)
        self.tool_actions["select"] = act_sel

        toolbar2.addSeparator()

        act_line = QAction("📏 線", self)
        act_line.setCheckable(True)
        act_line.setToolTip("直線・矢印・カーブ矢印・折れ線矢印・曲線・マーカー (L / A / K / J / P / H)")
        act_line.triggered.connect(lambda checked: self.set_tool("line"))
        toolbar2.addAction(act_line)
        self.tool_actions["line"] = act_line

        self.line_combo = QComboBox(self)
        self.line_combo.addItems([label for label, _ in LINE_OPTIONS])
        self.line_combo.setMaximumWidth(112)
        self.line_combo.setToolTip("線の種類を選択（カーブ矢印・折れ線矢印も選択可）")
        self.line_combo.currentIndexChanged.connect(self.change_line_type)
        toolbar2.addWidget(self.line_combo)

        act_shape = QAction("🔲 図形", self)
        act_shape.setCheckable(True)
        act_shape.setToolTip("図形・モザイク・ぼかし・連番/定型スタンプ・スポットライト・ルーペ (R/O/M/U/N/G/S/Z)")
        act_shape.triggered.connect(lambda checked: self.set_tool("shape"))
        toolbar2.addAction(act_shape)
        self.tool_actions["shape"] = act_shape

        self.shape_combo = QComboBox(self)
        self.shape_combo.addItems([label for label, _ in SHAPE_OPTIONS])
        self.shape_combo.setMaxVisibleItems(18)
        self.shape_combo.setMaximumWidth(142)
        self.shape_combo.setToolTip("図形・括弧・記号・モザイク・ぼかし・スタンプ・注目枠・ルーペを選択")
        self.shape_combo.currentIndexChanged.connect(self.change_shape_type)
        toolbar2.addWidget(self.shape_combo)

        act_text = QAction("🔤 文字", self)
        act_text.setCheckable(True)
        act_text.setToolTip("テキストを入力して好きな位置へ配置 (T)")
        act_text.triggered.connect(lambda checked: self.set_tool("text"))
        toolbar2.addAction(act_text)
        self.tool_actions["text"] = act_text

        act_callout = QAction("💬 吹き出し", self)
        act_callout.setCheckable(True)
        act_callout.setToolTip("矢印しっぽ付き吹き出しをドラッグで一発作成 (B)")
        act_callout.triggered.connect(lambda checked: self.set_tool("callout"))
        toolbar2.addAction(act_callout)
        self.tool_actions["callout"] = act_callout

        act_insert_img = QAction("🖼️ 画像挿入", self)
        act_insert_img.setToolTip("別の画像やPDFページを注釈として挿入")
        act_insert_img.triggered.connect(self.insert_image)
        toolbar2.addAction(act_insert_img)

        act_crop = QAction("✂️ 切り抜き", self)
        act_crop.setCheckable(True)
        act_crop.setToolTip("必要な範囲だけをドラッグしてトリミング (C)")
        act_crop.triggered.connect(lambda checked: self.set_tool("crop"))
        toolbar2.addAction(act_crop)
        self.tool_actions["crop"] = act_crop

        act_add_margin = QAction("⏹️ 余白調整", self)
        act_add_margin.setCheckable(True)
        act_add_margin.setToolTip("周囲の青いバーをドラッグして余白を拡張・削減")
        act_add_margin.triggered.connect(lambda checked: self.set_tool("margin"))
        toolbar2.addAction(act_add_margin)
        self.tool_actions["margin"] = act_add_margin

        self.tool_actions["select"].setChecked(True)
        toolbar2.addSeparator()

        act_eraser = QAction("🧹 消しゴム", self)
        act_eraser.setCheckable(True)
        act_eraser.setToolTip("ドラッグして触れた注釈をまとめて消去 (E)")
        act_eraser.triggered.connect(lambda checked: self.set_tool("eraser"))
        toolbar2.addAction(act_eraser)
        self.tool_actions["eraser"] = act_eraser

        toolbar2.addAction(self.copy_action)
        toolbar2.addAction(self.cut_action)
        toolbar2.addAction(self.paste_action)
        toolbar2.addAction(self.delete_action)

        toolbar2.addSeparator()

        # 色設定（現在の選択色をスウォッチアイコンで可視化）
        self.pen_color_action = QAction("線/枠色", self)
        self.pen_color_action.setToolTip("線・枠線・吹き出し枠・スタンプの色を選択")
        self.pen_color_action.triggered.connect(self.choose_pen_color)
        toolbar2.addAction(self.pen_color_action)

        self.text_color_action = QAction("文字色", self)
        self.text_color_action.setToolTip("テキスト・吹き出しの文字色を選択")
        self.text_color_action.triggered.connect(self.choose_text_color)
        toolbar2.addAction(self.text_color_action)

        self.brush_color_action = QAction("背景/塗色", self)
        self.brush_color_action.setToolTip("図形・吹き出し・文字背景・余白の塗りつぶし色を選択")
        self.brush_color_action.triggered.connect(self.choose_brush_color)
        toolbar2.addAction(self.brush_color_action)

        self.fill_combo = QComboBox(self)
        self.fill_combo.addItems(["透過(枠)", "塗りつぶし", "半透明塗り"])
        self.fill_combo.setMaximumWidth(98)
        self.fill_combo.setToolTip("図形やテキスト背景の塗りつぶしモードを選択")
        self.fill_combo.currentIndexChanged.connect(self.change_fill_mode)
        toolbar2.addWidget(self.fill_combo)

        toolbar2.addSeparator()

        # --- 図形・線の太さコントロール (分離・狭幅画面でも溢れないコンパクト幅) ---
        toolbar2.addWidget(QLabel("🖊️ 太さ:"))
        self.width_combo = QComboBox(self)
        self.width_combo.setEditable(True)
        self.width_combo.setMaximumWidth(64)
        self.width_combo.setValidator(QDoubleValidator(0.1, 200.0, 1, self.width_combo))
        width_options = ["0.5", "1.0", "1.5", "2.0", "3.0", "4.0", "5.0", "6.0", "8.0", "10.0", "12.0", "15.0", "20.0", "30.0", "50.0"]
        self.width_combo.addItems(width_options)
        self.width_combo.setCurrentText(str(float(self.scene.pen_width)))
        self.width_combo.setToolTip("線・図形枠・消しゴムの太さを指定 ([ / ] キーでも増減)")
        self.width_combo.activated.connect(self._on_width_combo_activated)
        self.width_combo.currentTextChanged.connect(self.change_pen_width_text)
        if self.width_combo.lineEdit():
            self.width_combo.lineEdit().editingFinished.connect(self._commit_pending_property_state)
        toolbar2.addWidget(self.width_combo)

        # --- 文字のフォントサイズコントロール (分離・コンパクト幅) ---
        toolbar2.addWidget(QLabel("🔤 文字:"))
        self.font_size_combo = QComboBox(self)
        self.font_size_combo.setEditable(True)
        self.font_size_combo.setMaximumWidth(64)
        self.font_size_combo.setValidator(QDoubleValidator(1.0, 500.0, 1, self.font_size_combo))
        font_size_options = ["8", "10", "12", "14", "16", "18", "20", "24", "28", "32", "36", "48", "60", "72", "96", "120"]
        self.font_size_combo.addItems(font_size_options)
        self.font_size_combo.setCurrentText(str(int(self.scene.current_font_size)))
        self.font_size_combo.setToolTip("テキストの文字サイズ(pt)を指定")
        self.font_size_combo.activated.connect(self._on_font_size_combo_activated)
        self.font_size_combo.currentTextChanged.connect(self.change_font_size_text)
        if self.font_size_combo.lineEdit():
            self.font_size_combo.lineEdit().editingFinished.connect(self._commit_pending_property_state)
        toolbar2.addWidget(self.font_size_combo)

    def _build_quick_hint_bar(self, parent):
        """キャンバスの邪魔にならないコンパクトな操作ヒントバーを生成する"""
        bar = QFrame(parent)
        bar.setObjectName("quickHintBar")
        bar.setStyleSheet(
            "QFrame#quickHintBar {"
            "  background-color: #F6F8FB;"
            "  border-top: 1px solid #D4DCE5;"
            "}"
        )
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 2, 6, 2)
        layout.setSpacing(10)

        hints = [
            ("ホイール", "上下スクロール"),
            ("Shift+ホイール", "左右スクロール"),
            ("Ctrl+ホイール", "拡大/縮小"),
            ("Space+ドラッグ", "画面移動"),
            ("Esc", "選択/移動に戻る"),
            ("Shift+ドラッグ", "角度/正方形固定"),
            ("Ctrl+Z", "戻る"),
            ("Del", "削除"),
        ]
        for key_label, desc in hints:
            item_html = (
                f"<span style='background-color: #FFFFFF; border: 1px solid #C8D0DA; "
                f"color: #2C3E50; padding: 1px 4px; font-size: 8pt; font-weight: bold;'>{key_label}</span>"
                f"<span style='color: #5C6672; font-size: 8pt;'> {desc}</span>"
            )
            lbl = QLabel(item_html, bar)
            lbl.setTextFormat(Qt.TextFormat.RichText)
            lbl.setStyleSheet("background: transparent; border: none;")
            layout.addWidget(lbl)

        layout.addStretch(1)

        help_btn = QToolButton(bar)
        help_btn.setText("F1 全操作")
        help_btn.setToolTip("ヘルプセンター（ショートカット・操作一覧）を開く")
        help_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        help_btn.setStyleSheet(
            "QToolButton { background: transparent; border: 1px solid transparent; "
            "color: #005FB8; font-size: 8pt; font-weight: bold; padding: 1px 6px; min-height: 16px; border-radius: 3px; }"
            "QToolButton:hover { background-color: #E3EEF9; border-color: #B5D0EB; }"
        )
        help_btn.clicked.connect(lambda: self.show_help_center(2))
        layout.addWidget(help_btn)

        close_btn = QToolButton(bar)
        close_btn.setText("×")
        close_btn.setToolTip("操作ヒントバーを隠す（表示メニューから再表示できます）")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            "QToolButton { background: transparent; border: none; color: #777E88; "
            "font-size: 10pt; font-weight: bold; padding: 0px 5px; min-height: 16px; border-radius: 3px; }"
            "QToolButton:hover { background-color: #E2E6EC; color: #222222; }"
        )
        close_btn.clicked.connect(lambda: self.toggle_quick_hint_bar(False))
        layout.addWidget(close_btn)

        bar.setFixedHeight(24)
        return bar

    def _default_app_settings_dict(self):
        """アプリ既定の設定辞書を返す（JSON設定ファイルの単一スキーマ）"""
        solid_val = Qt.PenStyle.SolidLine.value if hasattr(Qt.PenStyle.SolidLine, "value") else int(Qt.PenStyle.SolidLine)
        return {
            "app_name": APP_NAME,
            "version": APP_VERSION,
            "settings_format_version": SETTINGS_FORMAT_VERSION,
            "show_quick_hint_bar": True,
            "show_grid": False,
            "pdf_nav_wheel_mode": "continuous",
            "pdf_nav_thumbnails": False,
            "pdf_nav_page_keys": True,
            "pdf_overwrite_protected": True,
            "image_overwrite_protected": False,
            "hwi_overwrite_protected": False,
            "pen_color": color_to_hex(QColor(Qt.GlobalColor.red)),
            "text_color": color_to_hex(QColor(Qt.GlobalColor.red)),
            "brush_color": color_to_hex(QColor(Qt.GlobalColor.white)),
            "fill_mode": 0,
            "pen_width": 5.0,
            "pen_style": int(solid_val),
            "line_type": "line",
            "shape_type": "rect",
            "font_family": DEFAULT_FONT_FAMILY,
            "font_size": 24.0,
            "font_bold": False,
            "font_italic": False,
            "label_stamp": list(STAMP_PRESETS[0]),
            "recent_files": [],
        }

    def _sanitize_settings_dict(self, raw_data):
        """読み込んだJSON辞書を厳格に型・範囲検証し、安全な設定値のみを抽出する"""
        if not isinstance(raw_data, dict):
            return None
        # 別アプリの設定ファイルを誤読しないよう識別子をチェック
        saved_app = raw_data.get("app_name")
        if saved_app is not None and saved_app != APP_NAME:
            return None

        cleaned = {}
        for bool_key in (
            "show_quick_hint_bar",
            "show_grid",
            "pdf_nav_thumbnails",
            "pdf_nav_page_keys",
            "pdf_overwrite_protected",
            "image_overwrite_protected",
            "hwi_overwrite_protected",
            "font_bold",
            "font_italic",
        ):
            if isinstance(raw_data.get(bool_key), bool):
                cleaned[bool_key] = raw_data[bool_key]

        wheel_mode = raw_data.get("pdf_nav_wheel_mode")
        if wheel_mode in ALLOWED_PDF_NAV_WHEEL_MODES:
            cleaned["pdf_nav_wheel_mode"] = wheel_mode

        for color_key in ("pen_color", "text_color", "brush_color"):
            val = raw_data.get(color_key)
            if isinstance(val, str):
                col = hex_to_color(val)
                if col.isValid():
                    cleaned[color_key] = color_to_hex(col)

        fill_mode = raw_data.get("fill_mode")
        if _is_strict_int(fill_mode) and fill_mode in (0, 1, 2):
            cleaned["fill_mode"] = fill_mode

        pen_w = raw_data.get("pen_width")
        if _is_finite_number(pen_w) and 0.1 <= float(pen_w) <= 200.0:
            cleaned["pen_width"] = float(pen_w)

        pen_style = raw_data.get("pen_style")
        if _is_strict_int(pen_style):
            try:
                parsed_style = Qt.PenStyle(pen_style)
                if parsed_style in ALLOWED_PEN_STYLES:
                    cleaned["pen_style"] = int(parsed_style.value if hasattr(parsed_style, "value") else int(parsed_style))
            except Exception:
                pass

        line_type = raw_data.get("line_type")
        if line_type in LINE_TYPES:
            cleaned["line_type"] = line_type

        shape_type = raw_data.get("shape_type")
        if shape_type in SHAPE_TYPES:
            cleaned["shape_type"] = shape_type

        font_family = raw_data.get("font_family")
        if isinstance(font_family, str) and font_family.strip():
            cleaned["font_family"] = font_family

        font_size = raw_data.get("font_size")
        if _is_finite_number(font_size) and 1.0 <= float(font_size) <= 500.0:
            cleaned["font_size"] = float(font_size)

        lstamp = raw_data.get("label_stamp")
        if (
            isinstance(lstamp, (list, tuple))
            and len(lstamp) == 3
            and all(isinstance(x, str) for x in lstamp)
            and lstamp[0].strip()
            and QColor(lstamp[1]).isValid()
            and QColor(lstamp[2]).isValid()
        ):
            cleaned["label_stamp"] = [lstamp[0], lstamp[1], lstamp[2]]

        if "recent_files" in raw_data:
            cleaned["recent_files"] = _normalize_recent_files(raw_data.get("recent_files"))

        return cleaned

    def _read_settings_file(self, file_path=None):
        """アプリと同じ場所の専用JSON設定ファイルが存在すれば読み込んで検証済み辞書を返す"""
        target = os.path.abspath(file_path) if file_path else get_settings_file_path()
        if not os.path.exists(target):
            return None
        try:
            with open(target, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return None
        return self._sanitize_settings_dict(data)

    def _apply_scene_settings(self, sc, settings_data):
        """検証済み設定辞書をシーンの描画初期値・グリッド設定へ反映する"""
        if sc is None or not isinstance(settings_data, dict):
            return
        if isinstance(settings_data.get("show_grid"), bool):
            sc.show_grid = settings_data["show_grid"]

        for key, attr in (
            ("pen_color", "current_pen_color"),
            ("text_color", "current_text_color"),
            ("brush_color", "current_brush_color"),
        ):
            val = settings_data.get(key)
            if isinstance(val, str):
                col = hex_to_color(val)
                if col.isValid():
                    setattr(sc, attr, col)

        fill_mode = settings_data.get("fill_mode")
        if _is_strict_int(fill_mode) and fill_mode in (0, 1, 2):
            sc.current_fill_mode = fill_mode

        pen_w = settings_data.get("pen_width")
        if _is_finite_number(pen_w) and 0.1 <= float(pen_w) <= 200.0:
            sc.pen_width = float(pen_w)

        pen_style = settings_data.get("pen_style")
        if _is_strict_int(pen_style):
            try:
                parsed_style = Qt.PenStyle(pen_style)
                if parsed_style in ALLOWED_PEN_STYLES:
                    sc.current_pen_style = parsed_style
            except Exception:
                pass

        line_type = settings_data.get("line_type")
        if line_type in LINE_TYPES:
            sc.current_line_type = line_type
        shape_type = settings_data.get("shape_type")
        if shape_type in SHAPE_TYPES:
            sc.current_shape_type = shape_type

        font_family = settings_data.get("font_family")
        if isinstance(font_family, str) and font_family.strip():
            sc.current_font_family = font_family
        font_size = settings_data.get("font_size")
        if _is_finite_number(font_size) and 1.0 <= float(font_size) <= 500.0:
            sc.current_font_size = float(font_size)
        if isinstance(settings_data.get("font_bold"), bool):
            sc.current_font_bold = settings_data["font_bold"]
        if isinstance(settings_data.get("font_italic"), bool):
            sc.current_font_italic = settings_data["font_italic"]

        lstamp = settings_data.get("label_stamp")
        if (
            isinstance(lstamp, (list, tuple))
            and len(lstamp) == 3
            and all(isinstance(x, str) for x in lstamp)
            and lstamp[0].strip()
            and QColor(lstamp[1]).isValid()
            and QColor(lstamp[2]).isValid()
        ):
            sc.current_label_stamp = (lstamp[0], lstamp[1], lstamp[2])

    def _write_app_settings_file(self, data, file_path=None, notify=True):
        """設定辞書をアプリと同じ場所の専用JSONファイルへアトミックに保存する"""
        target = os.path.abspath(file_path) if file_path else get_settings_file_path()
        payload = self._default_app_settings_dict()
        if isinstance(data, dict):
            payload.update(data)
        payload["app_name"] = APP_NAME
        payload["version"] = APP_VERSION
        payload["settings_format_version"] = SETTINGS_FORMAT_VERSION
        payload["recent_files"] = _normalize_recent_files(payload.get("recent_files", []))

        try:
            _write_json_atomic(target, payload, indent=2)

            if file_path is None:
                self._settings_dirty = False
                self._update_save_settings_button_ui()
            if notify:
                self.show_toast(f"設定を保存しました: {os.path.basename(target)}", 2500)
            return True
        except Exception as e:
            if notify:
                QMessageBox.warning(
                    self,
                    "設定保存エラー",
                    f"設定ファイルを保存できませんでした。\n保存先: {target}\n{e}",
                )
            return False

    def _update_save_settings_button_ui(self):
        """未保存の設定変更があるかどうかに応じて設定保存ボタン・メニューの表示を同期更新する"""
        base_tip = f"現在の表示・移動方法・上書き保護初期設定・履歴・描画初期設定をアプリと同じ場所へ保存します\n{get_settings_file_path()}"
        if self._settings_dirty:
            btn_text = "⚙️ 設定保存 ●"
            act_text = "⚙️ 設定を保存 ●"
            tip = f"{base_tip}\n（未保存の設定変更があります）"
            style = (
                "QToolButton { background-color: #EBF4FC; border: 1px solid #005FB8; "
                "border-radius: 3px; color: #005FB8; font-size: 8.5pt; font-weight: bold; "
                "padding: 1px 7px; min-height: 18px; }"
                "QToolButton:hover { background-color: #DCEBFA; border-color: #004A94; color: #004A94; }"
            )
        else:
            btn_text = "⚙️ 設定保存"
            act_text = "⚙️ 設定を保存"
            tip = base_tip
            style = (
                "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D0DA; "
                "border-radius: 3px; color: #163B65; font-size: 8.5pt; padding: 1px 7px; min-height: 18px; }"
                "QToolButton:hover { background-color: #E3EEF9; border-color: #005FB8; color: #005FB8; }"
            )

        for attr in ("toolbar_save_settings_btn", "status_save_settings_btn"):
            btn = getattr(self, attr, None)
            if _is_qt_alive(btn):
                btn.setText(btn_text)
                btn.setToolTip(tip)
                btn.setStyleSheet(style)

        act = getattr(self, "save_settings_action", None)
        if _is_qt_alive(act):
            act.setText(act_text)
            act.setToolTip(tip)

    def _update_app_settings(self, updates):
        """メモリ上の設定のみ更新し、実際のファイル保存は保存ボタン押下時のみ行う"""
        if not hasattr(self, "_app_settings") or not isinstance(self._app_settings, dict):
            self._app_settings = self._default_app_settings_dict()
        self._app_settings.update(updates)
        if not self._is_loading_settings:
            self._settings_dirty = True
            self._update_save_settings_button_ui()

    def _apply_quick_hint_bar_ui(self, visible):
        visible = bool(visible)
        self.quick_hint_bar.setVisible(visible)
        if hasattr(self, "hint_bar_action"):
            self.hint_bar_action.blockSignals(True)
            self.hint_bar_action.setChecked(visible)
            self.hint_bar_action.blockSignals(False)

    def toggle_quick_hint_bar(self, checked):
        visible = bool(checked)
        self._apply_quick_hint_bar_ui(visible)
        self._update_app_settings({"show_quick_hint_bar": visible})

    def _collect_app_settings_dict(self):
        """現在の表示・PDF移動・履歴・描画設定を保存用辞書へまとめる"""
        base = self._default_app_settings_dict()
        if hasattr(self, "_app_settings") and isinstance(self._app_settings, dict):
            base.update(self._app_settings)
        base.update({
            "app_name": APP_NAME,
            "version": APP_VERSION,
            "settings_format_version": SETTINGS_FORMAT_VERSION,
            "show_quick_hint_bar": bool(self.quick_hint_bar.isVisible()),
            "pdf_nav_wheel_mode": self.pdf_nav_wheel_mode,
            "pdf_nav_thumbnails": bool(self.pdf_nav_thumbnails),
            "pdf_nav_page_keys": bool(self.pdf_nav_page_keys),
            "pdf_overwrite_protected": bool(self.pdf_overwrite_protected),
            "image_overwrite_protected": bool(self.image_overwrite_protected),
            "hwi_overwrite_protected": bool(self.hwi_overwrite_protected),
            "recent_files": _normalize_recent_files(self.recent_files),
        })
        sc = self.scene
        if sc is not None:
            style_val = sc.current_pen_style.value if hasattr(sc.current_pen_style, "value") else int(sc.current_pen_style)
            if sc.current_pen_style not in ALLOWED_PEN_STYLES:
                style_val = Qt.PenStyle.SolidLine.value if hasattr(Qt.PenStyle.SolidLine, "value") else int(Qt.PenStyle.SolidLine)
            pen_w = float(sc.pen_width) if _is_finite_number(sc.pen_width) else 5.0
            pen_w = max(0.1, min(200.0, pen_w))
            font_sz = float(sc.current_font_size) if _is_finite_number(sc.current_font_size) else 24.0
            font_sz = max(1.0, min(500.0, font_sz))
            base.update({
                "show_grid": bool(sc.show_grid),
                "pen_color": color_to_hex(sc.current_pen_color),
                "text_color": color_to_hex(sc.current_text_color),
                "brush_color": color_to_hex(sc.current_brush_color),
                "fill_mode": int(sc.current_fill_mode) if sc.current_fill_mode in (0, 1, 2) else 0,
                "pen_width": pen_w,
                "pen_style": int(style_val),
                "line_type": sc.current_line_type if sc.current_line_type in LINE_TYPES else "line",
                "shape_type": sc.current_shape_type if sc.current_shape_type in SHAPE_TYPES else "rect",
                "font_family": sc.current_font_family if isinstance(sc.current_font_family, str) and sc.current_font_family.strip() else DEFAULT_FONT_FAMILY,
                "font_size": font_sz,
                "font_bold": bool(sc.current_font_bold),
                "font_italic": bool(sc.current_font_italic),
                "label_stamp": list(sc.current_label_stamp),
            })
        return base

    def save_app_settings(self, file_path=None, notify=True):
        """現在の全設定をアプリと同じ場所の専用JSONファイルへ安全に保存する"""
        data = self._collect_app_settings_dict()
        ok = self._write_app_settings_file(data, file_path=file_path, notify=notify)
        if ok and file_path is None:
            self._app_settings = dict(data)
        return ok

    def _load_and_apply_settings_file(self, file_path=None):
        """アプリと同じ場所の専用JSON設定ファイルが存在すれば読み込んでUIへ反映する"""
        data = self._read_settings_file(file_path=file_path)
        if data is None:
            return False

        prev_loading = self._is_loading_settings
        self._is_loading_settings = True
        try:
            self._app_settings.update(data)
            if "recent_files" in data:
                self.recent_files = _normalize_recent_files(data["recent_files"])
                self._rebuild_recent_menu()
            if isinstance(data.get("show_quick_hint_bar"), bool):
                self._apply_quick_hint_bar_ui(data["show_quick_hint_bar"])

            wheel_mode = data.get("pdf_nav_wheel_mode")
            if wheel_mode in ALLOWED_PDF_NAV_WHEEL_MODES:
                self.pdf_nav_wheel_mode = wheel_mode
                if hasattr(self, "page_wheel_actions"):
                    for m, act in self.page_wheel_actions.items():
                        act.blockSignals(True)
                        act.setChecked(m == wheel_mode)
                        act.blockSignals(False)
            if isinstance(data.get("pdf_nav_thumbnails"), bool):
                self.pdf_nav_thumbnails = data["pdf_nav_thumbnails"]
                if hasattr(self, "pdf_thumbnails_action"):
                    self.pdf_thumbnails_action.blockSignals(True)
                    self.pdf_thumbnails_action.setChecked(self.pdf_nav_thumbnails)
                    self.pdf_thumbnails_action.blockSignals(False)
            if isinstance(data.get("pdf_nav_page_keys"), bool):
                self.pdf_nav_page_keys = data["pdf_nav_page_keys"]
                if hasattr(self, "pdf_page_keys_action"):
                    self.pdf_page_keys_action.blockSignals(True)
                    self.pdf_page_keys_action.setChecked(self.pdf_nav_page_keys)
                    self.pdf_page_keys_action.blockSignals(False)
            for key, attr, act_attr in (
                ("pdf_overwrite_protected", "pdf_overwrite_protected", "pdf_overwrite_default_action"),
                ("image_overwrite_protected", "image_overwrite_protected", "image_overwrite_default_action"),
                ("hwi_overwrite_protected", "hwi_overwrite_protected", "hwi_overwrite_default_action"),
            ):
                if isinstance(data.get(key), bool):
                    setattr(self, attr, data[key])
                    act = getattr(self, act_attr, None)
                    if act is not None:
                        act.blockSignals(True)
                        try:
                            act.setChecked(data[key])
                        finally:
                            act.blockSignals(False)

            self._apply_scene_settings(self.scene, data)
            if hasattr(self, "grid_action") and self.scene is not None:
                self.grid_action.blockSignals(True)
                self.grid_action.setChecked(self.scene.show_grid)
                self.grid_action.blockSignals(False)
            self._sync_toolbar_from_active_scene()
            self.update_ui_state()
        finally:
            self._is_loading_settings = prev_loading
        return True

    def init_statusbar(self):
        """現在のツール・座標・キャンバスサイズ・ズーム率を表示するステータスバーを構築"""
        sb = QStatusBar(self)
        self.setStatusBar(sb)

        self.status_hint_label = QLabel(self.TOOL_HINTS["select"])
        self.status_hint_label.setStyleSheet("color: #333333; padding: 2px 6px;")
        sb.addWidget(self.status_hint_label, 1)

        self.status_coords_label = QLabel("X: -, Y: -")
        sb.addPermanentWidget(self.status_coords_label)

        self.status_canvas_label = QLabel("キャンバス: なし")
        sb.addPermanentWidget(self.status_canvas_label)

        self.status_zoom_label = QLabel("ズーム: 100%")
        sb.addPermanentWidget(self.status_zoom_label)

        self.status_overwrite_btn = QToolButton(sb)
        self.status_overwrite_btn.setCheckable(True)
        self.status_overwrite_btn.setChecked(False)
        self.status_overwrite_btn.setText("🔓 上書き可")
        self.status_overwrite_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_overwrite_btn.clicked.connect(self.toggle_overwrite_protection)
        sb.addPermanentWidget(self.status_overwrite_btn)

        self.status_fit_btn = QToolButton(sb)
        self.status_fit_btn.setText("🖥️ 全体表示")
        self.status_fit_btn.setToolTip("画面サイズに合わせて全体を表示 (Ctrl+9)")
        self.status_fit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_fit_btn.setEnabled(False)
        self.status_fit_btn.setStyleSheet(
            "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D0DA; "
            "border-radius: 3px; color: #163B65; font-size: 8.5pt; padding: 1px 7px; min-height: 18px; }"
            "QToolButton:hover { background-color: #E3EEF9; border-color: #005FB8; color: #005FB8; }"
            "QToolButton:disabled { background-color: #F2F4F7; color: #9AA0A6; border-color: #DCE1E8; }"
        )
        self.status_fit_btn.clicked.connect(self.fit_to_view)
        sb.addPermanentWidget(self.status_fit_btn)

        self.status_save_settings_btn = QToolButton(sb)
        self.status_save_settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_save_settings_btn.clicked.connect(lambda: self.save_app_settings(notify=True))
        self._update_save_settings_button_ui()
        sb.addPermanentWidget(self.status_save_settings_btn)

    def _update_cursor_coords(self, scene_pos):
        if self.scene is not None and self.scene.bg_item is not None:
            pair = (round(scene_pos.x()), round(scene_pos.y()))
            if pair == self._last_coords_pair:
                return
            self._last_coords_pair = pair
            txt = f"X: {pair[0]}, Y: {pair[1]}"
        else:
            if self._last_coords_pair is None and self._last_coords_text == "X: -, Y: -":
                return
            self._last_coords_pair = None
            txt = "X: -, Y: -"
        if txt != self._last_coords_text:
            self._last_coords_text = txt
            self.status_coords_label.setText(txt)

    def _show_status_hint(self, text, timeout_ms=0):
        if timeout_ms > 0:
            self.statusBar().showMessage(text, timeout_ms)
        else:
            self.status_hint_label.setText(text)

    def _on_zoom_changed(self, zoom_factor):
        pct = int(round(zoom_factor * 100.0))
        self.status_zoom_label.setText(f"ズーム: {pct}%")
        if self.scene.current_tool == "margin":
            self.scene.update_margin_handles()
        self.scene.invalidate_handles()

    def _on_file_dropped(self, file_path, insert_as_annotation):
        self._on_files_dropped([file_path], insert_as_annotation)

    def _on_files_dropped(self, file_paths, insert_as_annotation):
        ordered = sorted(file_paths, key=_natural_sort_key)
        opened_any = False
        for file_path in ordered:
            if insert_as_annotation and self.scene.bg_item is not None and os.path.splitext(file_path)[1].lower() != ".hwi":
                self._insert_image_from_path(file_path)
            else:
                self.open_file_path(file_path)
                opened_any = True
        if opened_any:
            self.sort_tabs_by_filename()

    def update_color_icons(self):
        """ツールバーの色ボタンに現在の選択色をリアルタイム反映する"""
        self.pen_color_action.setIcon(create_color_icon(self.scene.current_pen_color, 14))
        self.text_color_action.setIcon(create_color_icon(self.scene.current_text_color, 14))
        self.brush_color_action.setIcon(create_color_icon(self.scene.current_brush_color, 14))

    def _total_page_count(self):
        if self.current_pdf_doc is not None and len(self.current_pdf_doc) > 0:
            return len(self.current_pdf_doc)
        if self.virtual_page_count > 1:
            return self.virtual_page_count
        return 0

    def _has_any_unsaved_changes(self):
        return self.scene.has_unsaved_changes or bool(self.pdf_modified_pages)

    def update_window_title(self):
        base = APP_NAME
        total = self._total_page_count()
        tab = self._active_doc_tab
        if self.current_file_path:
            name = os.path.basename(self.current_file_path)
            if total > 1 or self.current_pdf_doc is not None:
                shown_total = total if total > 0 else 1
                title = f"{base} - {name} (Page {self.current_pdf_page + 1}/{shown_total})"
            else:
                title = f"{base} - {name}"
        elif tab is not None and tab.custom_title:
            if total > 1:
                title = f"{base} - {tab.custom_title} (Page {self.current_pdf_page + 1}/{total})"
            else:
                title = f"{base} - {tab.custom_title}"
        elif self.scene.bg_item is not None:
            title = f"{base} - 無題キャンバス"
        else:
            title = base

        if self._has_any_unsaved_changes():
            title = f"* {title}"
        if self._overwrite_protected:
            title = f"{title} [🔒 上書き禁止中]"
        if title != self._last_window_title:
            self._last_window_title = title
            self.setWindowTitle(title)
        self._update_tab_title(self._active_doc_tab)

    def update_ui_state(self):
        """ボタンの有効状態・タイトル・キャンバス情報表示を一括同期する"""
        if self._is_closing or not _is_qt_alive(self.scene):
            return
        self.undo_action.setEnabled(self.scene.can_undo())
        self.redo_action.setEnabled(self.scene.can_redo())

        has_selection = any(
            it != self.scene.bg_item and not isinstance(it, MarginHandleItem)
            for it in self.scene.selectedItems()
        )
        self.delete_action.setEnabled(has_selection)
        if hasattr(self, "copy_action"):
            self.copy_action.setEnabled(has_selection)
        if hasattr(self, "cut_action"):
            self.cut_action.setEnabled(has_selection)
        if hasattr(self, "paste_action"):
            self.paste_action.setEnabled(
                bool(self.shared_object_clipboard.get("items")) or self._has_system_clipboard_image
            )

        rect = self.scene.sceneRect()
        has_canvas = self.scene.bg_item is not None and not rect.isEmpty()
        if hasattr(self, "status_fit_btn"):
            self.status_fit_btn.setEnabled(has_canvas)
        if has_canvas:
            item_count = self.scene.annotation_item_count()
            canvas_txt = f"サイズ: {int(round(rect.width()))} × {int(round(rect.height()))} px  (注釈: {item_count})"
        else:
            canvas_txt = "キャンバス: なし"
        if canvas_txt != self._last_canvas_text:
            self._last_canvas_text = canvas_txt
            self.status_canvas_label.setText(canvas_txt)

        has_any_content = bool(self._content_tabs())
        if hasattr(self, "save_all_tabs_action"):
            self.save_all_tabs_action.setEnabled(has_any_content)

        total = self._total_page_count()
        has_multi = total > 1
        if total > 0:
            self.prev_page_action.setEnabled(self.current_pdf_page > 0)
            self.next_page_action.setEnabled(self.current_pdf_page < total - 1)
            self.page_jump_action.setText(f"{self.current_pdf_page + 1} / {total}")
            self.page_jump_action.setVisible(True)
        else:
            self.prev_page_action.setEnabled(False)
            self.next_page_action.setEnabled(False)
            self.page_jump_action.setVisible(False)

        if hasattr(self, "page_nav_btn_action"):
            self.page_nav_btn_action.setVisible(has_multi)
        if _is_qt_alive(self.view):
            self.view.set_page_wheel_config(self.pdf_nav_wheel_mode, has_multi)
        if hasattr(self, "thumbnail_panel") and _is_qt_alive(self.thumbnail_panel):
            if self.pdf_nav_thumbnails and has_multi:
                self.thumbnail_panel.sync_tab(self._active_doc_tab)
                if not self.thumbnail_panel.isVisible():
                    self.thumbnail_panel.show()
            else:
                self.thumbnail_panel.hide()
                if not has_multi:
                    self.thumbnail_panel.clear_panel()

        has_multi_tabs = self.doc_tabs.count() > 1
        if hasattr(self, "tab_sort_btn"):
            self.tab_sort_btn.setEnabled(has_multi_tabs)
        if hasattr(self, "tab_sort_menu_action"):
            self.tab_sort_menu_action.setEnabled(has_multi_tabs)
        if hasattr(self, "tab_sort_menu"):
            self.tab_sort_menu.setEnabled(has_multi_tabs)

        self._sync_overwrite_protect_ui()
        self.update_window_title()

    def _sync_overwrite_protect_ui(self):
        """上書き禁止の現在状態をツールバー・ステータスバー・メニュー・保存ボタンへ分かりやすく同期"""
        has_tab = self._active_doc_tab is not None
        is_protected = self._overwrite_protected

        if is_protected:
            btn_text = "🔒 上書き禁止中"
            tip_text = "上書き禁止中: 元のファイルへの上書きは禁止されています（クリックで許可に切替 / 右「▾」で初期設定変更）"
            tb_style = (
                "QToolButton { background-color: #C62828; border: 1px solid #991B1B; border-radius: 5px; "
                "color: #FFFFFF; font-size: 9pt; font-weight: bold; padding: 3px 20px 3px 7px; min-height: 20px; }"
                "QToolButton:hover { background-color: #B71C1C; border-color: #7F1D1D; }"
                "QToolButton::menu-button { width: 16px; border-left: 1px solid rgba(255, 255, 255, 0.38); "
                "border-top-right-radius: 5px; border-bottom-right-radius: 5px; }"
                "QToolButton::menu-button:hover { background-color: rgba(255, 255, 255, 0.22); }"
            )
            sb_style = (
                "QToolButton { background-color: #FDECEA; border: 1px solid #E57373; border-radius: 3px; "
                "color: #B71C1C; font-size: 8.5pt; font-weight: bold; padding: 1px 7px; min-height: 18px; }"
                "QToolButton:hover { background-color: #FADBD8; border-color: #C62828; }"
            )
        else:
            btn_text = "🔓 上書き可"
            tip_text = "上書き許可中: Ctrl+S等で上書き保存できます（クリックでこのタブを上書き禁止 / 右「▾」で初期設定変更）"
            tb_style = (
                "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D0DA; border-radius: 5px; "
                "color: #4A5568; font-size: 9pt; font-weight: normal; padding: 3px 20px 3px 7px; min-height: 20px; }"
                "QToolButton:hover { background-color: #E8F1FA; border-color: #8FB5DE; color: #1B2430; }"
                "QToolButton::menu-button { width: 16px; border-left: 1px solid #D0D7DE; "
                "border-top-right-radius: 5px; border-bottom-right-radius: 5px; }"
                "QToolButton::menu-button:hover { background-color: rgba(0, 95, 184, 0.14); }"
            )
            sb_style = (
                "QToolButton { background-color: #F6F8FA; border: 1px solid #D0D7DE; border-radius: 3px; "
                "color: #57606A; font-size: 8.5pt; font-weight: normal; padding: 1px 7px; min-height: 18px; }"
                "QToolButton:hover { background-color: #E8F1FA; border-color: #8FB5DE; color: #1B2430; }"
            )

        if hasattr(self, "overwrite_protect_action"):
            self.overwrite_protect_action.setEnabled(has_tab)
            self.overwrite_protect_action.blockSignals(True)
            try:
                self.overwrite_protect_action.setChecked(is_protected)
            finally:
                self.overwrite_protect_action.blockSignals(False)
            self.overwrite_protect_action.setToolTip(tip_text)

        for attr, st in (("overwrite_protect_btn", tb_style), ("status_overwrite_btn", sb_style)):
            btn = getattr(self, attr, None)
            if _is_qt_alive(btn):
                btn.setEnabled(has_tab)
                btn.blockSignals(True)
                try:
                    btn.setChecked(is_protected)
                finally:
                    btn.blockSignals(False)
                btn.setText(btn_text)
                btn.setToolTip(tip_text)
                btn.setStyleSheet(st)

        if hasattr(self, "save_action"):
            if is_protected and self.current_file_path:
                self.save_action.setToolTip("上書き禁止中のため「名前を付けて保存」を案内します (Ctrl+S)")
            else:
                self.save_action.setToolTip("上書き保存 (Ctrl+S)")

    def toggle_overwrite_protection(self, checked=None):
        """現在アクティブなタブの上書き禁止状態を切り替える"""
        tab = self._active_doc_tab
        if tab is None:
            return
        tab.overwrite_protected = (not tab.overwrite_protected) if checked is None else bool(checked)
        self.update_ui_state()
        if tab.overwrite_protected:
            self.show_toast("🔒 このタブを上書き禁止にしました")
        elif self.current_ext in (".pdf", ".hwi"):
            kind = "PDF" if self.current_ext == ".pdf" else "プロジェクト(.hwi)"
            self.show_toast(f"🔓 このタブの上書き禁止を解除しました（{kind}既定の変更は「▾」→設定保存）", 3000)
        else:
            self.show_toast("🔓 このタブの上書き禁止を解除しました")

    def _abort_if_overwrite_protected(self, file_path):
        """保存先に上書き禁止中の開かれたファイルがあれば警告を出してTrueを返す"""
        protected_tab = self._find_overwrite_protected_tab(file_path)
        if protected_tab is None:
            return False
        QMessageBox.warning(
            self,
            "上書き禁止",
            f"「{os.path.basename(file_path)}」は上書き禁止が有効なため上書き保存できません。\n\n"
            "別のファイル名を指定して保存するか、対象タブの「🔒 上書き禁止」を解除してください。",
        )
        return True

    def _set_overwrite_default_flag(self, attr_name, setting_key, action_attr, kind_label, enabled, persist=True):
        """PDF/画像を開いたときの初期上書き禁止フラグを一元的に更新する"""
        val = bool(enabled)
        setattr(self, attr_name, val)
        act = getattr(self, action_attr, None)
        if act is not None:
            act.blockSignals(True)
            try:
                act.setChecked(val)
            finally:
                act.blockSignals(False)
        if persist:
            self._update_app_settings({setting_key: val})
            state_txt = "有効" if val else "無効"
            self.show_toast(f"{kind_label}を開いたときの初期上書き禁止を{state_txt}にしました（「⚙️ 設定保存」で確定）", 3000)

    def set_pdf_overwrite_default(self, enabled, persist=True):
        """PDFを開いたときの初期上書き禁止設定を変更する"""
        self._set_overwrite_default_flag(
            "pdf_overwrite_protected",
            "pdf_overwrite_protected",
            "pdf_overwrite_default_action",
            "PDF",
            enabled,
            persist=persist,
        )

    def set_image_overwrite_default(self, enabled, persist=True):
        """画像を開いたときの初期上書き禁止設定を変更する"""
        self._set_overwrite_default_flag(
            "image_overwrite_protected",
            "image_overwrite_protected",
            "image_overwrite_default_action",
            "画像",
            enabled,
            persist=persist,
        )

    def set_hwi_overwrite_default(self, enabled, persist=True):
        """プロジェクト(.hwi)を開いたときの初期上書き禁止設定を変更する"""
        self._set_overwrite_default_flag(
            "hwi_overwrite_protected",
            "hwi_overwrite_protected",
            "hwi_overwrite_default_action",
            "プロジェクト(.hwi)",
            enabled,
            persist=persist,
        )

    def _handle_protected_overwrite_attempt(self, target_ext=""):
        """上書き禁止が有効な元ファイルへの上書き保存を阻止し、別名保存を案内する（阻止時はTrue）"""
        if not (self.current_file_path and self._overwrite_protected):
            return False
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("上書き禁止")
        box.setText(f"「{os.path.basename(self.current_file_path)}」は上書き禁止に設定されています。")
        box.setInformativeText(
            "元のファイルを保護するため、直接の上書き保存はできません。\n"
            "別ファイルとして「名前を付けて保存」を行うか、ツールバーの「🔒 上書き禁止」を解除してください。"
        )
        save_as_btn = box.addButton("名前を付けて保存...", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_as_btn)
        box.exec()
        if box.clickedButton() == save_as_btn:
            if target_ext == ".hwi" or self.current_ext == ".hwi":
                self.save_project_as()
            else:
                self.save_file_as()
        return True

    def _is_text_input_focused(self):
        w = QApplication.focusWidget()
        return isinstance(w, (QLineEdit, QTextEdit, QSpinBox))

    def _safe_delete_selected(self):
        if not self._is_text_input_focused():
            self.scene.delete_selected_items()

    def _shortcut_copy(self):
        if self._is_text_input_focused():
            w = QApplication.focusWidget()
            if hasattr(w, "copy"):
                w.copy()
            return
        if self.scene.copy_selected_items():
            self.show_toast("選択した注釈をコピーしました（別タブへも貼付可）", 1500)

    def _shortcut_cut(self):
        if self._is_text_input_focused():
            w = QApplication.focusWidget()
            if hasattr(w, "cut"):
                w.cut()
            return
        if self.scene.cut_selected_items():
            self.show_toast("選択した注釈を切り取りました（別タブへも貼付可）", 1500)

    def _shortcut_paste(self):
        if self._is_text_input_focused():
            w = QApplication.focusWidget()
            if hasattr(w, "paste"):
                w.paste()
            return
        self.smart_paste()

    def _shortcut_duplicate(self):
        if not self._is_text_input_focused():
            self.scene.duplicate_selected_items()

    def _shortcut_select_all(self):
        if self._is_text_input_focused():
            w = QApplication.focusWidget()
            if hasattr(w, "selectAll"):
                w.selectAll()
            return
        self.set_tool("select")
        self.scene.select_all_items()

    def _ensure_canvas_for_annotation_paste(self):
        """空タブに注釈を貼り付ける場合、保存可能な白紙キャンバスを自動生成する"""
        if self.scene.bg_item is None:
            blank = QPixmap(1280, 720)
            blank.fill(Qt.GlobalColor.white)
            self._load_pixmap_as_new_canvas(blank, "canvas")
            self.show_toast("白紙キャンバス (1280 × 720 px) を自動作成して貼り付けました", 2000)

    def smart_paste(self, scene_pos=None):
        """直近のコピー元に応じてシーン内注釈またはクリップボード画像を賢く貼り付ける"""
        clipboard = QGuiApplication.clipboard()
        has_clip_image = bool(clipboard and clipboard.mimeData() and clipboard.mimeData().hasImage())

        if self._clipboard_source == "scene" and self.scene.copied_items:
            self._ensure_canvas_for_annotation_paste()
            self.scene.paste_items(scene_pos)
            return

        if has_clip_image:
            img = clipboard.image()
            if not img.isNull():
                pixmap = QPixmap.fromImage(img)
                if self.scene.bg_item is None:
                    self._load_pixmap_as_new_canvas(pixmap, "クリップボード画像")
                else:
                    self._insert_pixmap_annotation(pixmap, scene_pos)
                return

        if self.scene.copied_items:
            self._ensure_canvas_for_annotation_paste()
            self.scene.paste_items(scene_pos)

    def set_tool(self, tool_id):
        if tool_id != "text" and self.scene.pending_text_item is not None:
            self.scene.removeItem(self.scene.pending_text_item)
            self.scene.pending_text_item = None

        if tool_id != "crop":
            self.scene.clear_crop_selection()
            self.crop_bar.hide()

        if tool_id != "eyedropper":
            self.scene.clear_eyedropper()

        if tool_id != "eraser":
            self.scene.clear_eraser_cursor()

        if tool_id in ("margin", "crop") and self._active_doc_tab is not None and self._active_doc_tab.is_continuous_active:
            label = "切り抜き" if tool_id == "crop" else "余白調整"
            if not self._ensure_single_page_for_canvas_op(label):
                for tid, action in self.tool_actions.items():
                    action.setChecked(tid == self.scene.current_tool)
                return
        if tool_id in ("margin", "crop", "eyedropper", "eraser") and self.scene.bg_item is None:
            tool_names = {"margin": "余白調整", "crop": "切り抜き", "eyedropper": "スポイト", "eraser": "消しゴム"}
            QMessageBox.information(
                self, "案内",
                f"{tool_names[tool_id]}を使うには、先に画像やPDFを開くか画面撮影・新規キャンバス作成を行ってください。"
            )
            tool_id = "select"

        if tool_id == "eyedropper":
            if self.scene.current_tool not in ("eyedropper", "crop", "margin", "eraser"):
                self._prev_tool_before_eyedropper = self.scene.current_tool
            self.scene.set_eyedropper_image(None)

        if tool_id in ("line", "shape", "text", "callout") and self.scene.bg_item is None:
            blank = QPixmap(1280, 720)
            blank.fill(Qt.GlobalColor.white)
            self._load_pixmap_as_new_canvas(blank, "canvas")
            self.show_toast("白紙キャンバス (1280 × 720 px) を自動作成しました", 2000)

        if tool_id == "text":
            dlg = QuickTextDialog(
                self,
                title="テキスト入力",
                prompt="キャンバスに配置する文字を入力してください (Ctrl+Enterで確定):",
                recent_texts=self.scene.recent_texts,
                show_bg_option=True,
                initial_bg_checked=self.scene.use_fill,
            )
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.get_text():
                text = dlg.get_text()
                self.scene.remember_recent_text(text)
                text_item = self.scene._build_text_item(text, want_bg=dlg.want_background())

                # 最初から現在のカーソル位置付近に表示して違和感をなくす
                vp_pos = self.view.viewport().mapFromGlobal(QCursor.pos())
                if self.view.viewport().rect().contains(vp_pos):
                    init_pos = self.view.mapToScene(vp_pos)
                else:
                    init_pos = self.view.mapToScene(self.view.viewport().rect().center())
                text_item.setPos(init_pos)

                self.scene.addItem(text_item)
                self.scene.pending_text_item = text_item
            else:
                self.set_tool("select")
                return

        self.scene.current_tool = tool_id
        for tid, action in self.tool_actions.items():
            action.setChecked(tid == tool_id)

        self.scene.update_margin_handles()
        self.scene.invalidate_handles()

        if tool_id != "select":
            self.scene.clearSelection()
        self._sync_view_mode_for_tool(self._active_doc_tab)

        self.status_hint_label.setText(self.TOOL_HINTS.get(tool_id, ""))
        self.view.setFocus()

    def change_line_type(self, index):
        if 0 <= index < len(LINE_TYPES):
            self.scene.current_line_type = LINE_TYPES[index]
            self.set_tool("line")

    def change_shape_type(self, index):
        if 0 <= index < len(SHAPE_TYPES):
            self.scene.current_shape_type = SHAPE_TYPES[index]
            self.set_tool("shape")

    def change_pen_style(self, pen_style):
        self.scene.apply_pen_style_to_selected(pen_style)
        act = self.pen_style_actions.get(pen_style)
        if act:
            act.setChecked(True)

    def choose_default_font(self):
        current = QFont(self.scene.current_font_family)
        current.setPointSizeF(max(4.0, self.scene.current_font_size))
        current.setBold(self.scene.current_font_bold)
        current.setItalic(self.scene.current_font_italic)

        font, ok = QFontDialog.getFont(current, self, "テキストのフォント設定")
        if ok:
            self.scene.current_font_family = font.family()
            if font.pointSizeF() > 0:
                self.scene.current_font_size = font.pointSizeF()
                self.font_size_combo.blockSignals(True)
                self.font_size_combo.setCurrentText(str(round(self.scene.current_font_size, 1)))
                self.font_size_combo.blockSignals(False)
            self.scene.current_font_bold = font.bold()
            self.scene.current_font_italic = font.italic()
            self.bold_action.setChecked(font.bold())
            self.italic_action.setChecked(font.italic())

            changed = False
            for item in self.scene.selectedItems():
                if isinstance(item, (CustomTextItem, CalloutItem)):
                    item.setFont(font)
                    changed = True
            if changed:
                self.scene.has_unsaved_changes = True
                self.scene.save_state()
                self.scene.invalidate_handles()

    def toggle_text_bold(self, checked):
        self.scene.current_font_bold = bool(checked)
        changed = False
        for item in self.scene.selectedItems():
            if isinstance(item, (CustomTextItem, CalloutItem)):
                f = item.font()
                f.setBold(bool(checked))
                item.setFont(f)
                changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.scene.invalidate_handles()

    def toggle_text_italic(self, checked):
        self.scene.current_font_italic = bool(checked)
        changed = False
        for item in self.scene.selectedItems():
            if isinstance(item, (CustomTextItem, CalloutItem)):
                f = item.font()
                f.setItalic(bool(checked))
                item.setFont(f)
                changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.scene.invalidate_handles()

    def toggle_grid(self, checked):
        enabled = bool(checked)
        self.scene.show_grid = enabled
        self.scene.invalidate(self.scene.sceneRect(), QGraphicsScene.SceneLayer.ForegroundLayer)
        self._update_app_settings({"show_grid": enabled})

    def configure_next_stamp_number(self):
        val, ok = QInputDialog.getInt(
            self, "連番スタンプの開始番号",
            "次に配置する連番スタンプの番号を入力してください:",
            self.scene.next_stamp_number, 1, 999, 1
        )
        if ok:
            self.scene.next_stamp_number = val
            self.show_toast(f"次のスタンプ番号を {val} に設定しました", 2000)

    def _choose_label_stamp_preset(self, preset):
        lbl, bg_hex, txt_hex = preset
        self.scene.current_label_stamp = (lbl, bg_hex, txt_hex)
        self._select_shape_combo_type("label_stamp")
        self.show_toast(f"定型スタンプ「{lbl}」を選択しました（クリックで配置）", 1800)

    def zoom_in(self):
        self.view.zoom_by(1.25)

    def zoom_out(self):
        self.view.zoom_by(0.8)

    def zoom_reset(self):
        self.view.reset_zoom()

    def fit_to_view(self):
        """画面サイズに合わせて全体（連続スクロール中は現在ページ全体）を表示する"""
        tab = self._active_doc_tab
        if tab is not None and tab.is_continuous_active and tab.continuous_page_rects:
            cur = max(0, min(len(tab.continuous_page_rects) - 1, tab.current_pdf_page))
            pr = tab.continuous_page_rects[cur]
            vp_rect = self.view.viewport().rect()
            if vp_rect.width() > 20 and vp_rect.height() > 20 and pr.width() > 0 and pr.height() > 0:
                scale_x = (vp_rect.width() - 36.0) / pr.width()
                scale_y = (vp_rect.height() - 24.0) / pr.height()
                target_zoom = max(
                    CustomGraphicsView.MIN_ZOOM,
                    min(CustomGraphicsView.MAX_ZOOM, scale_x, scale_y),
                )
                self.view.resetTransform()
                self.view.scale(target_zoom, target_zoom)
                self.view.zoomChanged.emit(self.view.current_zoom())
            self._scroll_to_continuous_page(tab, cur)
            self._ensure_continuous_visible_pages(tab)
            return
        self.view.fit_scene_in_view()

    def sync_properties_from_selection(self):
        """選択アイテムからの各種プロパティ（色・線スタイル・太さ・文字サイズ・書式）同期処理"""
        if self._is_closing or not _is_qt_alive(self.scene):
            return
        items = [
            it for it in self.scene.selectedItems()
            if it != self.scene.bg_item and not isinstance(it, MarginHandleItem)
        ]
        if not items:
            return

        item = items[-1]

        self.width_combo.blockSignals(True)
        self.font_size_combo.blockSignals(True)
        self.fill_combo.blockSignals(True)
        try:
            if isinstance(
                item,
                (
                    CustomLineItem,
                    ArrowItem,
                    CurvedArrowItem,
                    CustomRectItem,
                    CustomEllipseItem,
                    CustomPolygonItem,
                    CustomPathItem,
                    SpotlightItem,
                    MagnifierItem,
                ),
            ):
                pen = item.pen()
                self.scene.current_pen_color = pen.color()
                self.scene.pen_width = max(0.5, pen.widthF())
                self.scene.current_pen_style = pen.style()
                if pen.style() in self.pen_style_actions:
                    self.pen_style_actions[pen.style()].setChecked(True)
                self.width_combo.setCurrentText(str(round(self.scene.pen_width, 1)))

                if hasattr(item, "brush"):
                    brush = item.brush()
                    if brush.style() != Qt.BrushStyle.NoBrush:
                        bc = QColor(brush.color())
                        if bc.alpha() < 255:
                            self.scene.current_fill_mode = 2
                            self.fill_combo.setCurrentIndex(2)
                            bc.setAlpha(255)
                        else:
                            self.scene.current_fill_mode = 1
                            self.fill_combo.setCurrentIndex(1)
                        self.scene.current_brush_color = bc
                    else:
                        self.scene.current_fill_mode = 0
                        self.fill_combo.setCurrentIndex(0)

            elif isinstance(item, (CustomTextItem, CalloutItem)):
                self.scene.current_text_color = item.defaultTextColor()
                font = item.font()
                self.scene.current_font_family = font.family()
                if font.pointSizeF() > 0:
                    self.scene.current_font_size = font.pointSizeF()
                self.scene.current_font_bold = font.bold()
                self.scene.current_font_italic = font.italic()
                self.bold_action.setChecked(font.bold())
                self.italic_action.setChecked(font.italic())
                self.font_size_combo.setCurrentText(str(round(self.scene.current_font_size, 1)))

                pen = item.pen()
                if pen.style() != Qt.PenStyle.NoPen:
                    self.scene.current_pen_color = pen.color()
                    self.scene.pen_width = max(0.5, pen.widthF())
                    self.scene.current_pen_style = pen.style()
                    if pen.style() in self.pen_style_actions:
                        self.pen_style_actions[pen.style()].setChecked(True)
                    self.width_combo.setCurrentText(str(round(self.scene.pen_width, 1)))

                brush = item.brush()
                if brush.style() != Qt.BrushStyle.NoBrush:
                    bc = QColor(brush.color())
                    if bc.alpha() < 255:
                        bc.setAlpha(255)
                    self.scene.current_brush_color = bc
                # テキスト・吹き出し選択時はメインウィンドウの塗りつぶしモードを変更しない

            elif isinstance(item, (NumberStampItem, LabelStampItem)):
                self.scene.current_pen_color = QColor(item.bg_color())
                self.scene.current_text_color = QColor(item.text_color())
        finally:
            self.width_combo.blockSignals(False)
            self.font_size_combo.blockSignals(False)
            self.fill_combo.blockSignals(False)
        self.update_color_icons()

    def _apply_quick_color_left(self, color, shift_held):
        selected = [
            it for it in self.scene.selectedItems()
            if it != self.scene.bg_item and not isinstance(it, MarginHandleItem)
        ]
        if shift_held or (selected and all(isinstance(it, CustomTextItem) for it in selected)):
            self._apply_text_color_value(color)
            self.show_toast(f"文字色を {color.name().upper()} に変更しました", 1200)
        else:
            self._apply_pen_color_value(color)
            self.show_toast(f"線/枠色を {color.name().upper()} に変更しました", 1200)

    def _apply_quick_color_right(self, color):
        self._apply_brush_color_value(color, enable_fill_if_needed=True)
        self.show_toast(f"背景/塗色を {color.name().upper()} に変更しました", 1200)

    def apply_eyedropper_color(self, color, target="pen"):
        if target == "brush":
            self._apply_brush_color_value(color, enable_fill_if_needed=True)
            self.show_toast(f"スポイト: 背景/塗色に {color.name().upper()} を取得しました", 2000)
        else:
            self._apply_pen_color_value(color)
            self.show_toast(f"スポイト: 線/枠色に {color.name().upper()} を取得しました", 2000)
        self.set_tool(self._prev_tool_before_eyedropper or "select")

    def _apply_pen_color_value(self, color):
        self.scene.current_pen_color = QColor(color)
        self.update_color_icons()
        changed = False
        for item in self.scene.selectedItems():
            if isinstance(
                item,
                (
                    CustomLineItem,
                    ArrowItem,
                    CurvedArrowItem,
                    CustomRectItem,
                    CustomEllipseItem,
                    CustomPolygonItem,
                    CustomPathItem,
                    CalloutItem,
                    SpotlightItem,
                    MagnifierItem,
                ),
            ):
                pen = QPen(item.pen())
                pen.setColor(color)
                item.setPen(pen)
                changed = True
            elif isinstance(item, CustomTextItem):
                if item.pen().style() != Qt.PenStyle.NoPen:
                    pen = QPen(item.pen())
                    pen.setColor(color)
                    item.setPen(pen)
                    changed = True
            elif isinstance(item, (NumberStampItem, LabelStampItem)):
                item.setBgColor(color)
                changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()

    def _apply_text_color_value(self, color):
        self.scene.current_text_color = QColor(color)
        self.update_color_icons()
        changed = False
        for item in self.scene.selectedItems():
            if isinstance(item, (CustomTextItem, CalloutItem)):
                item.setDefaultTextColor(color)
                changed = True
            elif isinstance(item, (NumberStampItem, LabelStampItem)):
                item.setTextColor(color)
                changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()

    def _apply_brush_color_value(self, color, enable_fill_if_needed=False):
        self.scene.current_brush_color = QColor(color)
        if enable_fill_if_needed and not self.scene.use_fill:
            self.scene.current_fill_mode = 1
            self.fill_combo.blockSignals(True)
            self.fill_combo.setCurrentIndex(1)
            self.fill_combo.blockSignals(False)
        self.update_color_icons()
        changed = False
        for item in self.scene.selectedItems():
            if (
                isinstance(item, (CustomRectItem, CustomEllipseItem, CustomPolygonItem, CustomPathItem, CustomTextItem, CalloutItem))
                and (item.brush().style() != Qt.BrushStyle.NoBrush or self.scene.use_fill)
            ):
                item.setBrush(self.scene.get_current_brush())
                changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()

    def choose_pen_color(self):
        """線や枠・スタンプの色を変更"""
        color = QColorDialog.getColor(
            self.scene.current_pen_color, self, "線・枠の色を選択",
            QColorDialog.ColorDialogOption.ShowAlphaChannel
        )
        if color.isValid():
            self._apply_pen_color_value(color)

    def choose_text_color(self):
        """文字の色を変更"""
        color = QColorDialog.getColor(
            self.scene.current_text_color, self, "文字の色を選択",
            QColorDialog.ColorDialogOption.ShowAlphaChannel
        )
        if color.isValid():
            self._apply_text_color_value(color)

    def choose_brush_color(self):
        """背景や塗りつぶしの色を変更"""
        color = QColorDialog.getColor(
            self.scene.current_brush_color, self, "背景・塗りつぶしの色を選択",
            QColorDialog.ColorDialogOption.ShowAlphaChannel
        )
        if color.isValid():
            self._apply_brush_color_value(color)

    def change_fill_mode(self, index):
        """透過モード・塗りつぶしモード・半透明塗りを切り替え"""
        self.scene.current_fill_mode = index
        brush = self.scene.get_current_brush()
        changed = False
        for item in self.scene.selectedItems():
            if isinstance(item, (CustomRectItem, CustomEllipseItem, CustomPolygonItem, CustomPathItem, CalloutItem)):
                item.setBrush(brush)
                changed = True
            elif isinstance(item, CustomTextItem):
                item.setBrush(brush)
                if self.scene.use_fill:
                    pen = QPen(self.scene.current_pen_color)
                    pen.setWidthF(self.scene.pen_width)
                    pen.setStyle(self.scene.current_pen_style)
                    item.setPen(pen)
                else:
                    item.setPen(QPen(Qt.PenStyle.NoPen))
                changed = True

        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()

    def _commit_pending_property_state(self):
        self._pen_width_save_timer.stop()
        if self._pending_property_commit:
            self._pending_property_commit = False
            self.scene.has_unsaved_changes = True
            self.scene.save_state()

    def _on_width_combo_activated(self, _index):
        self._commit_pending_property_state()

    def _on_font_size_combo_activated(self, _index):
        self._commit_pending_property_state()

    def change_pen_width_text(self, text):
        """線の太さ（図形/線）用コンボボックスの変更ハンドラ"""
        try:
            value = float(text)
            if value < 0.1:
                value = 0.1
            self.change_pen_width(value)
        except ValueError:
            pass

    def change_pen_width(self, value):
        """図形や線の太さ（枠線）を更新（手入力時はUndo履歴をデバウンス）"""
        self.scene.pen_width = value
        changed = False
        for item in self.scene.selectedItems():
            if isinstance(
                item,
                (
                    CustomLineItem,
                    ArrowItem,
                    CurvedArrowItem,
                    CustomRectItem,
                    CustomEllipseItem,
                    CustomPolygonItem,
                    CustomPathItem,
                    CalloutItem,
                    SpotlightItem,
                    MagnifierItem,
                ),
            ):
                pen = QPen(item.pen())
                pen.setWidthF(value)
                item.setPen(pen)
                changed = True
            elif isinstance(item, CustomTextItem):
                if item.pen().style() != Qt.PenStyle.NoPen:
                    pen = QPen(item.pen())
                    pen.setWidthF(value)
                    item.setPen(pen)
                    changed = True
        if changed:
            self._pending_property_commit = True
            self._pen_width_save_timer.start()

    def change_font_size_text(self, text):
        """文字サイズ（テキスト）用コンボボックスの変更ハンドラ"""
        try:
            value = float(text)
            if value < 1.0:
                value = 1.0
            self.change_font_size(value)
        except ValueError:
            pass

    def change_font_size(self, value):
        """テキスト・吹き出しのフォントサイズを更新（図形の太さとは独立）"""
        self.scene.current_font_size = value
        changed = False
        for item in self.scene.selectedItems():
            if isinstance(item, (CustomTextItem, CalloutItem)):
                font = item.font()
                font.setPointSizeF(value)
                item.setFont(font)
                changed = True
        if changed:
            self._pending_property_commit = True
            self._pen_width_save_timer.start()
            self.scene.invalidate_handles()

    def check_unsaved_changes(self):
        self._commit_pending_property_state()
        if self._has_any_unsaved_changes():
            reply = QMessageBox.question(
                self, "確認", "保存されていない変更があります。\n現在の変更を破棄してもよろしいですか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            return reply == QMessageBox.StandardButton.Yes
        return True

    def _close_current_pdf(self):
        if self.current_pdf_doc is not None:
            with contextlib.suppress(Exception):
                self.current_pdf_doc.close()
            self.current_pdf_doc = None
        self.current_pdf_page = 0
        self.virtual_page_count = 0
        self.pdf_page_states.clear()
        self.pdf_modified_pages.clear()

    def _load_pixmap_as_new_canvas(self, pixmap, display_name=""):
        self._close_current_pdf()
        self.current_file_path = ""
        self.current_filename = display_name
        self.current_ext = ""
        if self._active_doc_tab is not None:
            self._active_doc_tab.custom_title = ""
        self._confirm_overwrite_original = False
        self._overwrite_protected = False
        self.zoom_reset()
        self.scene.set_background(pixmap)
        self.fit_to_view()
        self.update_ui_state()

    def create_new_canvas(self):
        """新規白紙キャンバスを新しいタブ（空タブがあれば再利用）で作成する"""
        dialog = NewCanvasDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            w, h, bg_color = dialog.get_values()
            self._prepare_tab_for_new_document()
            pixmap = QPixmap(w, h)
            pixmap.fill(bg_color)
            self._load_pixmap_as_new_canvas(pixmap, "canvas")
            self.show_toast(f"新規キャンバス ({w} × {h} px) を作成しました")

    def open_from_clipboard(self):
        """クリップボードにある画像を新しいタブ（空タブがあれば再利用）で開く"""
        clipboard = QGuiApplication.clipboard()
        if not clipboard or not clipboard.mimeData() or not clipboard.mimeData().hasImage():
            QMessageBox.information(self, "案内", "クリップボードに画像が見つかりませんでした。")
            return
        img = clipboard.image()
        if img.isNull():
            QMessageBox.warning(self, "エラー", "クリップボードから画像を読み込めませんでした。")
            return
        self._prepare_tab_for_new_document()
        self._load_pixmap_as_new_canvas(QPixmap.fromImage(img), "clipboard")
        self.show_toast("クリップボードの画像を開きました")

    def open_file(self):
        default_dir = self.current_dir if self.current_dir else os.path.expanduser("~")
        file_paths, _ = QFileDialog.getOpenFileNames(
            self, "ファイルを開く（複数選択可）", default_dir,
            "Supported Files (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.pdf *.hwi);;"
            "Images/PDF (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.pdf);;"
            "HandwrittenImage Projects (*.hwi)"
        )
        if file_paths:
            for file_path in sorted(file_paths, key=_natural_sort_key):
                self.open_file_path(file_path, skip_confirm=True)
            self.sort_tabs_by_filename()

    def _rollback_failed_new_tab(self, created_new_tab, target_tab, prev_tab):
        """ファイル読み込み失敗時に新規作成した空タブを閉じ、元のタブへ正確に戻す"""
        if created_new_tab:
            self.close_tab(self._tab_index_of(target_tab))
            prev_idx = self._tab_index_of(prev_tab)
            if prev_idx >= 0:
                self.doc_tabs.setCurrentIndex(prev_idx)

    def open_file_path(self, file_path, skip_confirm=False):
        file_path = os.path.abspath(file_path)
        if not os.path.exists(file_path):
            QMessageBox.warning(self, "エラー", f"ファイルが見つかりませんでした。\n{file_path}")
            self.recent_files = [p for p in self.recent_files if os.path.normcase(p) != os.path.normcase(file_path)]
            self._update_app_settings({"recent_files": list(self.recent_files)})
            self._rebuild_recent_menu()
            return

        # すでに別タブで開いているファイルならそのタブへ切り替える
        existing_idx, _ = self._find_tab_by_path(file_path)
        if existing_idx >= 0:
            self.doc_tabs.setCurrentIndex(existing_idx)
            self.show_toast(f"既に開いているタブを表示しました: {os.path.basename(file_path)}", 1800)
            return

        ext = os.path.splitext(file_path)[1].lower()
        if ext not in SUPPORTED_OPEN_EXTS:
            QMessageBox.warning(self, "エラー", f"未対応のファイル形式です: {ext}")
            return

        prev_tab = self._active_doc_tab
        created_new_tab = False
        target_tab = self._prepare_tab_for_new_document()
        if target_tab is not prev_tab:
            created_new_tab = True

        try:
            if ext == ".hwi":
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    with open(file_path, encoding="utf-8") as f:
                        project_data = json.load(f)

                    if isinstance(project_data, dict) and project_data.get("type") == "workspace_tabs":
                        restored_tabs, active_rel_idx = deserialize_workspace_tabs(project_data)
                        created_widgets = []
                        base_dir = os.path.dirname(file_path)
                        for i, tdata in enumerate(restored_tabs):
                            if i == 0:
                                tab = target_tab
                            else:
                                tab = self._create_document_tab(switch=True)
                                created_widgets.append(tab.view)
                            self._close_tab_pdf(tab)
                            tab.view.reset_zoom()
                            states = tdata["states"]
                            cur_pg = tdata["current_page"]
                            tab.scene.load_state_as_clean(states[cur_pg], is_modified=False)
                            if len(states) > 1:
                                tab.virtual_page_count = len(states)
                                tab.current_pdf_page = cur_pg
                                tab.pdf_page_states = dict(enumerate(states))
                                tab.pdf_modified_pages.clear()
                            tab.current_file_path = ""
                            tab.current_dir = base_dir
                            tab.current_filename = tdata["filename"]
                            tab.current_ext = tdata["ext"]
                            tab.custom_title = tdata["title"] or (tdata["filename"] + tdata["ext"] if tdata["filename"] else "")
                            tab.confirm_overwrite_original = False
                            tab.overwrite_protected = False
                            tab.view.fit_scene_in_view()
                            self._update_tab_title(tab)
                        if created_widgets or target_tab is not None:
                            all_restored_views = [target_tab.view, *created_widgets]
                            target_view = all_restored_views[active_rel_idx]
                            target_idx = self.doc_tabs.indexOf(target_view)
                            if target_idx >= 0:
                                self.doc_tabs.setCurrentIndex(target_idx)
                        if self.pdf_nav_wheel_mode == "continuous":
                            for v in [target_tab.view, *created_widgets]:
                                rt = self._tab_map.get(v)
                                if rt is not None and rt.total_page_count() > 1:
                                    self._enter_continuous_mode(rt)
                        self._add_recent_file(file_path)
                        self.update_ui_state()
                        self.show_toast(f"{len(restored_tabs)}個のタブを復元しました")
                        return

                    self._close_current_pdf()
                    self.zoom_reset()
                    states, cur_idx = deserialize_project(project_data, self.scene)
                    if len(states) > 1:
                        self.virtual_page_count = len(states)
                        self.current_pdf_page = cur_idx
                        self.pdf_page_states = dict(enumerate(states))
                        self.pdf_modified_pages.clear()
                    self.current_file_path = file_path
                    self.current_dir = os.path.dirname(file_path)
                    self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                    self.current_ext = ".hwi"
                    if self._active_doc_tab is not None:
                        self._active_doc_tab.custom_title = ""
                    self._confirm_overwrite_original = False
                    self._overwrite_protected = self.hwi_overwrite_protected
                    if len(states) > 1 and self.pdf_nav_wheel_mode == "continuous":
                        self._enter_continuous_mode(self._active_doc_tab)
                    else:
                        self.fit_to_view()
                    self._add_recent_file(file_path)
                    self.update_ui_state()
                    if self._overwrite_protected:
                        self.show_toast("🔒 「上書き禁止中」で開きました（元ファイルを保護します）", 2800)
                finally:
                    QApplication.restoreOverrideCursor()

            elif ext == ".pdf":
                doc = _get_pymupdf().open(file_path)
                if doc.needs_pass:
                    pw, ok = QInputDialog.getText(
                        self, "パスワード保護されたPDF", "PDFを開くパスワードを入力してください:",
                        QLineEdit.EchoMode.Password
                    )
                    if not ok or not doc.authenticate(pw):
                        doc.close()
                        if ok:
                            QMessageBox.warning(self, "エラー", "パスワードが正しくありません。")
                        self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
                        return
                if len(doc) == 0:
                    doc.close()
                    QMessageBox.warning(self, "エラー", "このPDFにはページが含まれていません。")
                    self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
                    return

                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    self._close_current_pdf()
                    self.current_pdf_doc = doc
                    self.current_pdf_page = 0
                    self.current_file_path = file_path
                    self.current_dir = os.path.dirname(file_path)
                    self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                    self.current_ext = ".pdf"
                    self._confirm_overwrite_original = True
                    self._overwrite_protected = self.pdf_overwrite_protected
                    self.zoom_reset()
                    self.load_pdf_page()
                        self.show_toast("🔒 「上書き禁止中」で開きました（元ファイルを保護します）", 2800)
                finally:
                    QApplication.restoreOverrideCursor()

            else:
                reader = QImageReader(file_path)
                reader.setAutoTransform(True)
                image = reader.read()
                if image.isNull():
                    QMessageBox.warning(self, "エラー", f"画像の読み込みに失敗しました。\n{reader.errorString()}")
                    self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
                    return
                self._close_current_pdf()
                self.current_file_path = file_path
                self.current_dir = os.path.dirname(file_path)
                self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                self.current_ext = ext
                self._confirm_overwrite_original = True
                self._overwrite_protected = self.image_overwrite_protected
                self.zoom_reset()
                self.scene.set_background(QPixmap.fromImage(image))
                self.fit_to_view()
                self._add_recent_file(file_path)
                self.update_ui_state()
                if self._overwrite_protected:
                    self.show_toast("🔒 「上書き禁止中」で開きました（元ファイルを保護します）", 2800)

        except Exception as e:
            self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
            QMessageBox.warning(self, "エラー", f"ファイルの読み込みに失敗しました。\n{e}")

    def _stash_current_pdf_page_state(self):
        """現在のページ（PDFまたは複数ページ.hwi）の注釈状態をメモリへ退避する"""
        tab = self._active_doc_tab
        if tab is not None and tab.is_continuous_active:
            self._sync_continuous_to_page_states(tab)
            return
        if self._total_page_count() <= 0 or self.scene.bg_item is None:
            return
        self._commit_pending_property_state()
        if (
            self.scene.has_unsaved_changes
            or self.current_pdf_page in self.pdf_modified_pages
            or (self.current_pdf_doc is None and self.virtual_page_count > 1)
        ):
            self.pdf_page_states[self.current_pdf_page] = self.scene.get_scene_state()
            if self.scene.has_unsaved_changes:
                self.pdf_modified_pages.add(self.current_pdf_page)

    @staticmethod
    def _page_items_signature(items_list):
        """連続スクロール時の各ページ編集有無を高速判定する比較用シグネチャを返す"""
        if not items_list:
            return ""
        parts = []
        for d in items_list:
            item_type = d.get("type", "")
            pos = d.get("pos", QPointF())
            pieces = [f"t={item_type}", f"p={pos.x():.2f},{pos.y():.2f}", f"r={d.get('rotation', 0.0):.2f}"]
            if "line" in d:
                ln = d["line"]
                pieces.append(f"l={ln.p1().x():.2f},{ln.p1().y():.2f},{ln.p2().x():.2f},{ln.p2().y():.2f}")
            if "p1" in d and "p2" in d:
                c = d.get("ctrl", QPointF())
                pieces.append(
                    f"c={d['p1'].x():.2f},{d['p1'].y():.2f},{d['p2'].x():.2f},{d['p2'].y():.2f},{c.x():.2f},{c.y():.2f},{d.get('elbow', False)},{d.get('double_ended', False)}"
                )
            if "rect" in d:
                rc = d["rect"]
                pieces.append(f"rc={rc.x():.2f},{rc.y():.2f},{rc.width():.2f},{rc.height():.2f},{d.get('corner_radius', 0.0):.2f}")
            if "box_rect" in d:
                rc = d["box_rect"]
                tp = d.get("tip_point", QPointF())
                pieces.append(f"br={rc.x():.2f},{rc.y():.2f},{rc.width():.2f},{rc.height():.2f},{tp.x():.2f},{tp.y():.2f}")
            if "polygon" in d:
                pts = ";".join(f"{pt.x():.1f},{pt.y():.1f}" for pt in d["polygon"])
                pieces.append(f"pg={pts}")
            if "path" in d:
                path = d["path"]
                el_sig = f"{path.elementCount()}:{path.boundingRect().x():.1f},{path.boundingRect().y():.1f},{path.boundingRect().width():.1f},{path.boundingRect().height():.1f}"
                pieces.append(f"pa={el_sig}")
            if "text" in d:
                pieces.append(f"tx={d['text']!r}")
            if "label" in d:
                pieces.append(f"lb={d['label']!r},{d.get('scale_factor', 1.0):.2f}")
            if "number" in d:
                pieces.append(f"num={d['number']},{d.get('radius', 20.0):.2f}")
            if "pen" in d:
                pen = d["pen"]
                pieces.append(f"pen={pen.color().rgba()},{pen.widthF():.2f},{pen.style()}")
            if "brush" in d:
                br = d["brush"]
                pieces.append(f"b={br.color().rgba()},{br.style()}")
            if "font" in d:
                ft = d["font"]
                pieces.append(f"f={ft.family()},{ft.pointSizeF():.2f},{ft.bold()},{ft.italic()}")
            if "color" in d:
                pieces.append(f"col={d['color'].rgba()}")
            if "scale" in d:
                pieces.append(f"sc={d['scale']:.3f}")
            if "pixmap" in d and isinstance(d["pixmap"], QPixmap):
                pieces.append(f"px={d['pixmap'].cacheKey()},{d.get('has_border', False)},{d.get('has_shadow', False)}")
            if "dim_alpha" in d:
                pieces.append(f"da={d['dim_alpha']}")
            if "zoom_factor" in d:
                so = d.get("source_offset", QPointF())
                pieces.append(f"zf={d['zoom_factor']:.2f},{d.get('is_circle', True)},{so.x():.1f},{so.y():.1f}")
            parts.append("|".join(pieces))
        return "\n".join(parts)

    def _enter_continuous_mode(self, tab):
        """複数ページPDF / .hwi タブの全ページを縦に並べた連続スクロールモードへ切り替える"""
        if tab is None or tab.is_continuous_active:
            return
        total = tab.total_page_count()
        if total <= 1:
            return

        self._stash_tab_pdf_page_state(tab)

        dims = []
        for i in range(total):
            if i in tab.pdf_page_states:
                bg = tab.pdf_page_states[i].get("bg_pixmap")
                if isinstance(bg, QPixmap) and not bg.isNull():
                    dims.append((float(bg.width()), float(bg.height())))
                    continue
            if tab.current_pdf_doc is not None and i < len(tab.current_pdf_doc):
                w, h, _ = _calc_pdf_page_pixel_size(tab.current_pdf_doc.load_page(i))
                dims.append((float(w), float(h)))
            else:
                dims.append((800.0, 1100.0))

        gap = 28.0
        max_w = max(w for w, _ in dims)
        total_h = gap
        page_rects = []
        for w, h in dims:
            x = gap + (max_w - w) * 0.5
            page_rects.append(QRectF(x, total_h, w, h))
            total_h += h + gap
        scene_rect = QRectF(0.0, 0.0, max_w + gap * 2.0, total_h)

        page_pixmaps = []
        loaded_pages = set()
        items_with_offsets = []
        page_sigs = {}
        max_next_stamp = 1

        for i in range(total):
            st = tab.pdf_page_states.get(i)
            if st is not None:
                bg = st.get("bg_pixmap")
                if isinstance(bg, QPixmap) and not bg.isNull():
                    page_pixmaps.append(bg)
                    loaded_pages.add(i)
                else:
                    page_pixmaps.append(QPixmap())
                page_items = st.get("items", [])
                page_sigs[i] = self._page_items_signature(page_items)
                max_next_stamp = max(max_next_stamp, int(st.get("next_stamp_number", 1)))
                offset = page_rects[i].topLeft()
                items_with_offsets.extend((d, offset) for d in page_items)
            else:
                page_pixmaps.append(QPixmap())
                page_sigs[i] = ""

        tab.continuous_page_rects = page_rects
        tab.continuous_loaded_pages = loaded_pages
        tab.continuous_page_signatures = page_sigs
        tab.is_continuous_active = True

        was_modified = bool(tab.pdf_modified_pages)
        tab.scene.set_continuous_pages(
            page_rects,
            page_pixmaps,
            scene_rect,
            items_with_offsets,
            is_modified=was_modified,
            next_stamp_number=max_next_stamp,
        )

        # 現在表示中のページ周辺を最優先でレンダリングし、見やすい幅で表示する
        if tab is self._active_doc_tab:
            self.fit_to_view()
        self._ensure_continuous_visible_pages(tab)

    def _ensure_continuous_visible_pages(self, tab):
        """連続スクロール中でビューポート内に見えてきた未読込ページを高精細レンダリングする"""
        if tab is None or not tab.is_continuous_active or tab.current_pdf_doc is None:
            return
        if not _is_qt_alive(tab.view) or not _is_qt_alive(tab.scene):
            return
        rects = tab.continuous_page_rects
        bg_items = tab.scene.continuous_page_bg_items
        if not rects or not bg_items:
            return

        vp = tab.view.viewport().rect()
        if vp.isEmpty():
            return
        vis_scene = tab.view.mapToScene(vp).boundingRect().adjusted(0.0, -320.0, 0.0, 320.0)
        start, end = tab.scene._visible_continuous_page_range(vis_scene.top(), vis_scene.bottom())
        indices = set(range(start, end))
        cur = tab.current_pdf_page
        if 0 <= cur < len(rects):
            indices.add(cur)
        for i in sorted(indices):
            if i in tab.continuous_loaded_pages:
                continue
            pr = rects[i]
            if i == cur or pr.intersects(vis_scene):
                try:
                    page = tab.current_pdf_doc.load_page(i)
                    pix = render_pdf_page_to_pixmap(page)
                    if i < len(bg_items):
                        bg_items[i].setPixmap(pix)
                    tab.continuous_loaded_pages.add(i)
                except Exception:
                    pass

    def _update_current_page_from_scroll(self, tab):
        """連続スクロール位置から現在ページ番号をリアルタイム更新する"""
        if not tab.is_continuous_active or not tab.continuous_page_rects:
            return
        vp = tab.view.viewport().rect()
        if vp.isEmpty():
            return
        center_scene = tab.view.mapToScene(vp.center())
        new_page = tab.scene.page_index_for_point(center_scene)
        if new_page != tab.current_pdf_page:
            tab.current_pdf_page = new_page
            total = tab.total_page_count()
            self.prev_page_action.setEnabled(new_page > 0)
            self.next_page_action.setEnabled(new_page < total - 1)
            self.page_jump_action.setText(f"{new_page + 1} / {total}")
            if hasattr(self, "thumbnail_panel") and self.pdf_nav_thumbnails and self.thumbnail_panel.isVisible():
                self.thumbnail_panel.sync_tab(tab)
            self.update_window_title()

    def _scroll_to_continuous_page(self, tab, page_idx):
        """連続スクロールモード内で指定ページの上端へスクロール移動する"""
        if tab is None or not tab.is_continuous_active or not tab.continuous_page_rects:
            return
        idx = max(0, min(len(tab.continuous_page_rects) - 1, int(page_idx)))
        pr = tab.continuous_page_rects[idx]
        self._continuous_scroll_syncing = True
        try:
            view = tab.view
            top_vp_y = view.mapFromScene(QPointF(pr.left(), pr.top())).y()
            v_bar = view.verticalScrollBar()
            if v_bar is not None:
                v_bar.setValue(max(v_bar.minimum(), min(v_bar.maximum(), v_bar.value() + top_vp_y - 12)))
            h_bar = view.horizontalScrollBar()
            if h_bar is not None:
                cx_vp = view.mapFromScene(QPointF(pr.center().x(), pr.top())).x()
                target_h = h_bar.value() + cx_vp - view.viewport().width() // 2
                h_bar.setValue(max(h_bar.minimum(), min(h_bar.maximum(), target_h)))
        finally:
            self._continuous_scroll_syncing = False
        self._ensure_continuous_visible_pages(tab)

    @staticmethod
    def _shift_item_dict(data, dx, dy):
        """シリアライズ済み注釈辞書の位置を (dx, dy) シフトした新しい辞書を返す"""
        nd = dict(data)
        nd["pos"] = QPointF(data.get("pos", QPointF())) + QPointF(dx, dy)
        return nd

    def _sync_continuous_to_page_states(self, tab):
        """連続スクロールシーン上の注釈を各ページの単ページ座標系へ反映する（未編集ページは保護）"""
        if tab is None or not tab.is_continuous_active:
            return
        if tab is self._active_doc_tab:
            self._commit_pending_property_state()
        total = tab.total_page_count()
        rects = tab.continuous_page_rects
        bg_items = tab.scene.continuous_page_bg_items
        if total <= 0 or not rects:
            return

        per_page = {i: [] for i in range(total)}
        for item in tab.scene.annotation_items():
            d = tab.scene._serialize_item_to_dict(item)
            if d is None:
                continue
            if isinstance(item, (SpotlightItem, MagnifierItem)):
                center_scene = item.mapRectToScene(item.rect()).center()
            else:
                center_scene = item.sceneBoundingRect().center()
            p_idx = max(0, min(total - 1, tab.scene.page_index_for_point(center_scene)))
            pr = rects[p_idx]
            per_page[p_idx].append(self._shift_item_dict(d, -pr.left(), -pr.top()))

        for i in range(total):
            page_items = per_page[i]
            new_sig = self._page_items_signature(page_items)
            old_sig = tab.continuous_page_signatures.get(i, "")
            changed = (new_sig != old_sig)
            if not changed and i not in tab.pdf_page_states:
                # 未編集のまま一度も退避していないPDFページはそのまま元の品質を維持する
                continue
            if changed:
                bg_pix = bg_items[i].pixmap() if (i < len(bg_items) and not bg_items[i].pixmap().isNull()) else QPixmap()
                if bg_pix.isNull() and i in tab.pdf_page_states:
                    bg_pix = tab.pdf_page_states[i].get("bg_pixmap", QPixmap())
                if bg_pix.isNull() and tab.current_pdf_doc is not None and i < len(tab.current_pdf_doc):
                    bg_pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(i))
                pr = rects[i]
                page_rect = QRectF(0.0, 0.0, pr.width(), pr.height())
                tab.pdf_page_states[i] = {
                    "items": page_items,
                    "bg_pixmap": bg_pix,
                    "bg_rect": page_rect,
                    "original_image_rect": QRectF(page_rect),
                    "next_stamp_number": tab.scene.next_stamp_number,
                }
                tab.pdf_modified_pages.add(i)
                tab.continuous_page_signatures[i] = new_sig
            elif i in tab.pdf_page_states:
                # 未変更でも読み込み済み背景があればキャッシュ維持
                if i < len(bg_items) and not bg_items[i].pixmap().isNull():
                    tab.pdf_page_states[i]["bg_pixmap"] = bg_items[i].pixmap()

    def _exit_continuous_mode(self, tab):
        """連続スクロールモードを解除し、現在ページの単ページ表示へ戻す"""
        if tab is None or not tab.is_continuous_active:
            return
        self._sync_continuous_to_page_states(tab)
        cur = max(0, min(max(0, tab.total_page_count() - 1), tab.current_pdf_page))
        tab.clear_continuous_meta()
        tab.current_pdf_page = cur
        if cur in tab.pdf_page_states:
            tab.scene.load_state_as_clean(tab.pdf_page_states[cur], is_modified=(cur in tab.pdf_modified_pages))
        elif tab.current_pdf_doc is not None and cur < len(tab.current_pdf_doc):
            pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(cur))
            tab.scene.set_background(pix, reset_stamp_counter=False)
        if tab is self._active_doc_tab:
            self.fit_to_view()

    def _ensure_single_page_for_canvas_op(self, op_label):
        """切り抜き・余白調整・回転・連結など1ページ専用操作の前に安全確認する"""
        tab = self._active_doc_tab
        if tab is None or not tab.is_continuous_active:
            return True
        reply = QMessageBox.question(
            self,
            "1ページ表示へ切り替え",
            f"「{op_label}」は1ページ単位の操作です。\n現在のページ（{tab.current_pdf_page + 1}ページ目）を1ページ表示に切り替えて続行しますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False
        self.set_pdf_nav_wheel_mode("none", persist=False)
        return True

    def load_pdf_page(self):
        if self._total_page_count() <= 0:
            return
        tab = self._active_doc_tab
        if tab is not None and tab.total_page_count() > 1 and self.pdf_nav_wheel_mode == "continuous":
            if tab.is_continuous_active:
                self._scroll_to_continuous_page(tab, tab.current_pdf_page)
            else:
                self._enter_continuous_mode(tab)
            self.update_ui_state()
            return
        if self.current_pdf_page in self.pdf_page_states:
            state = self.pdf_page_states[self.current_pdf_page]
            self.scene.load_state_as_clean(state, is_modified=(self.current_pdf_page in self.pdf_modified_pages))
        elif self.current_pdf_doc is not None:
            page = self.current_pdf_doc.load_page(self.current_pdf_page)
            pixmap = render_pdf_page_to_pixmap(page)
            self.scene.set_background(pixmap, reset_stamp_counter=False)
        self.fit_to_view()
        self.update_ui_state()

    def _build_page_nav_menu(self, parent=None):
        """複数ページPDFの移動方法を選択できる共通メニューを構築する"""
        menu = QMenu("複数ページの移動方法", parent)
        self.page_wheel_group = QActionGroup(self)
        self.page_wheel_group.setExclusive(True)
        self.page_wheel_actions = {}
        wheel_options = [
            ("continuous", "連続スクロール（縦に並べて表示）"),
            ("none", "ボタン / 番号指定のみ（1ページ表示）"),
            ("edge", "スクロール端でホイール移動（1ページ表示）"),
            ("alt", "Alt + ホイールでページ移動（1ページ表示）"),
            ("always", "ホイールで常にページ移動（1ページ表示）"),
        ]
        for mode_id, label in wheel_options:
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(self.pdf_nav_wheel_mode == mode_id)
            act.triggered.connect(lambda checked=False, m=mode_id: self.set_pdf_nav_wheel_mode(m))
            self.page_wheel_group.addAction(act)
            menu.addAction(act)
            self.page_wheel_actions[mode_id] = act

        menu.addSeparator()

        self.pdf_thumbnails_action = QAction("左側にサムネイル一覧を表示", menu)
        self.pdf_thumbnails_action.setCheckable(True)
        self.pdf_thumbnails_action.setChecked(self.pdf_nav_thumbnails)
        self.pdf_thumbnails_action.triggered.connect(self.set_pdf_nav_thumbnails)
        menu.addAction(self.pdf_thumbnails_action)

        self.pdf_page_keys_action = QAction("PageUp / PageDown キーで移動", menu)
        self.pdf_page_keys_action.setCheckable(True)
        self.pdf_page_keys_action.setChecked(self.pdf_nav_page_keys)
        self.pdf_page_keys_action.triggered.connect(self.set_pdf_nav_page_keys)
        menu.addAction(self.pdf_page_keys_action)

        if hasattr(self, "save_settings_action"):
            menu.addSeparator()
            menu.addAction(self.save_settings_action)
        return menu

    def set_pdf_nav_wheel_mode(self, mode, persist=True):
        if mode not in ALLOWED_PDF_NAV_WHEEL_MODES:
            mode = "continuous"
        prev_mode = self.pdf_nav_wheel_mode
        self.pdf_nav_wheel_mode = mode
        if persist:
            self._update_app_settings({"pdf_nav_wheel_mode": mode})
        if hasattr(self, "page_wheel_actions"):
            for m, act in self.page_wheel_actions.items():
                act.blockSignals(True)
                act.setChecked(m == mode)
                act.blockSignals(False)

        # 開いている全複数ページタブを連続モード <-> 単ページモードへ安全に同期
        if (prev_mode == "continuous") != (mode == "continuous"):
            for i in range(self.doc_tabs.count()):
                w = self.doc_tabs.widget(i)
                tab = self._tab_map.get(w)
                if tab is None or tab.total_page_count() <= 1:
                    continue
                if mode == "continuous" and not tab.is_continuous_active:
                    self._enter_continuous_mode(tab)
                elif mode != "continuous" and tab.is_continuous_active:
                    self._exit_continuous_mode(tab)

        self.update_ui_state()
        labels = {
            "continuous": "連続スクロール（縦に並べて表示）",
            "none": "ボタン / 番号指定のみ",
            "edge": "スクロール端でホイール移動",
            "alt": "Alt + ホイールでページ移動",
            "always": "ホイールで常にページ移動",
        }
        self.show_toast(f"ページ移動方法: {labels[mode]}", 1800)

    def set_pdf_nav_thumbnails(self, enabled):
        val = bool(enabled)
        self.pdf_nav_thumbnails = val
        self._update_app_settings({"pdf_nav_thumbnails": val})
        if hasattr(self, "pdf_thumbnails_action"):
            self.pdf_thumbnails_action.blockSignals(True)
            self.pdf_thumbnails_action.setChecked(val)
            self.pdf_thumbnails_action.blockSignals(False)
        self.update_ui_state()
        msg = "サムネイル一覧を表示しました" if val else "サムネイル一覧を隠しました"
        self.show_toast(msg, 1500)

    def set_pdf_nav_page_keys(self, enabled):
        val = bool(enabled)
        self.pdf_nav_page_keys = val
        self._update_app_settings({"pdf_nav_page_keys": val})
        if hasattr(self, "pdf_page_keys_action"):
            self.pdf_page_keys_action.blockSignals(True)
            self.pdf_page_keys_action.setChecked(val)
            self.pdf_page_keys_action.blockSignals(False)
        msg = "PageUp / PageDown でのページ移動を有効にしました" if val else "PageUp / PageDown でのページ移動を無効にしました"
        self.show_toast(msg, 1500)

    def go_to_page(self, page_index):
        """指定された0始まりページ番号へ移動する"""
        total = self._total_page_count()
        if total <= 0:
            return
        target = max(0, min(total - 1, int(page_index)))
        tab = self._active_doc_tab
        if tab is not None and tab.is_continuous_active:
            tab.current_pdf_page = target
            self._scroll_to_continuous_page(tab, target)
            self.update_ui_state()
            return
        if target != self.current_pdf_page:
            self._stash_current_pdf_page_state()
            self.current_pdf_page = target
            self.load_pdf_page()

    def change_page(self, delta):
        total = self._total_page_count()
        if total <= 0:
            return
        new_page = self.current_pdf_page + delta
        if 0 <= new_page < total:
            tab = self._active_doc_tab
            if tab is not None and tab.is_continuous_active:
                tab.current_pdf_page = new_page
                self._scroll_to_continuous_page(tab, new_page)
                self.update_ui_state()
                return
            self._stash_current_pdf_page_state()
            self.current_pdf_page = new_page
            self.load_pdf_page()
            v_bar = self.view.verticalScrollBar() if _is_qt_alive(self.view) else None
            if v_bar is not None:
                v_bar.setValue(v_bar.minimum() if delta > 0 else v_bar.maximum())

    def jump_to_pdf_page(self):
        total = self._total_page_count()
        if total <= 1:
            return
        val, ok = QInputDialog.getInt(
            self, "ページ移動", f"移動先のページ番号を入力してください (1〜{total}):",
            self.current_pdf_page + 1, 1, total, 1
        )
        if ok and (val - 1) != self.current_pdf_page:
            self.go_to_page(val - 1)

    def insert_image(self):
        """外部画像またはPDFページを注釈としてキャンバスの中に挿入する"""
        default_dir = self.current_dir if self.current_dir else os.path.expanduser("~")
        file_path, _ = QFileDialog.getOpenFileName(
            self, "挿入する画像またはPDFを選択", default_dir,
            "Images/PDF (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.pdf)"
        )
        if file_path:
            self._insert_image_from_path(file_path)

    def _insert_image_from_path(self, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        pixmap = None

        try:
            if ext == ".pdf":
                doc = _get_pymupdf().open(file_path)
                try:
                    if doc.needs_pass:
                        pw, ok = QInputDialog.getText(
                            self, "パスワード保護されたPDF", "PDFのパスワードを入力してください:",
                            QLineEdit.EchoMode.Password
                        )
                        if not ok or not doc.authenticate(pw):
                            if ok:
                                QMessageBox.warning(self, "エラー", "パスワードが正しくありません。")
                            return
                    if len(doc) > 0:
                        page_num = 0
                        if len(doc) > 1:
                            val, ok = QInputDialog.getInt(
                                self, "ページ選択", f"挿入するPDFのページ番号を入力してください (1-{len(doc)}):",
                                1, 1, len(doc), 1
                            )
                            if ok:
                                page_num = val - 1
                            else:
                                return
                        page = doc.load_page(page_num)
                        pixmap = render_pdf_page_to_pixmap(page)
                finally:
                    doc.close()
            else:
                reader = QImageReader(file_path)
                reader.setAutoTransform(True)
                image = reader.read()
                if not image.isNull():
                    pixmap = QPixmap.fromImage(image)

            if pixmap and not pixmap.isNull():
                self._insert_pixmap_annotation(pixmap)
            else:
                QMessageBox.warning(self, "エラー", "ファイルの読み込みに失敗しました。")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"画像の挿入中にエラーが発生しました。\n{e}")

    def _insert_pixmap_annotation(self, pixmap, scene_pos=None):
        if scene_pos is None:
            view_rect = self.view.viewport().rect()
            scene_pos = self.view.mapToScene(view_rect.center())

        w = float(pixmap.width())
        h = float(pixmap.height())
        max_size = 320.0
        if w > max_size or h > max_size:
            ratio = min(max_size / w, max_size / h)
            w *= ratio
            h *= ratio

        rect = QRectF(0.0, 0.0, w, h)
        item = CustomPixmapItem(pixmap, rect)
        item.setPos(scene_pos - QPointF(w * 0.5, h * 0.5))
        item.setZValue(self.scene.get_next_z_value())
        self.scene.addItem(item)

        self.scene.clearSelection()
        item.setSelected(True)
        self.scene.has_unsaved_changes = True
        self.scene.save_state()
        self.set_tool("select")

    def rotate_canvas(self, angle_deg):
        """背景画像とすべての注釈を90度単位で回転する（Undo完全対応）"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "回転する画像が開かれていません。")
            return
        if not self._ensure_single_page_for_canvas_op("キャンバスを回転"):
            return

        bg = self.scene.bg_item.pixmap()
        old_w = float(bg.width())
        old_h = float(bg.height())
        if old_w <= 0 or old_h <= 0:
            return

        t_img = QTransform().rotate(angle_deg)
        new_bg = bg.transformed(t_img, Qt.TransformationMode.SmoothTransformation)

        def rot_pt(p):
            if angle_deg == 90:
                return QPointF(old_h - p.y(), p.x())
            if angle_deg == -90:
                return QPointF(p.y(), old_w - p.x())
            return QPointF(old_w - p.x(), old_h - p.y())

        t_scene = QTransform()
        if angle_deg == 90:
            t_scene.translate(old_h, 0.0)
            t_scene.rotate(90.0)
        elif angle_deg == -90:
            t_scene.translate(0.0, old_w)
            t_scene.rotate(-90.0)
        else:
            t_scene.translate(old_w, old_h)
            t_scene.rotate(180.0)

        for item in self.scene.annotation_items():
            if self.scene._is_rotatable_item(item) and abs(item.rotation()) > 1e-6:
                self.scene._ensure_rotation_origin(item)
                c = item.mapToScene(item.transformOriginPoint())
                new_c = rot_pt(c)
                if isinstance(item, CustomPixmapItem):
                    new_c_delta = new_c - c
                    item.moveBy(new_c_delta.x(), new_c_delta.y())
                else:
                    delta = new_c - c
                    item.moveBy(delta.x(), delta.y())
                new_rot = ((item.rotation() + angle_deg + 180.0) % 360.0) - 180.0
                item.setRotation(new_rot)
                continue
            if isinstance(item, CustomLineItem):
                p1 = rot_pt(item.mapToScene(item.line().p1()))
                p2 = rot_pt(item.mapToScene(item.line().p2()))
                item.setPos(QPointF(0, 0))
                item.setLine(QLineF(p1, p2))
            elif isinstance(item, CurvedArrowItem):
                p1 = rot_pt(item.mapToScene(item.p1()))
                p2 = rot_pt(item.mapToScene(item.p2()))
                ctrl = rot_pt(item.mapToScene(item.ctrl()))
                item.setPos(QPointF(0, 0))
                item.setP1(p1)
                item.setP2(p2)
                item.setCtrl(ctrl)
            elif isinstance(item, (CustomRectItem, CustomEllipseItem, SpotlightItem, MagnifierItem)):
                src_scene = rot_pt(item.mapToScene(item.source_point())) if isinstance(item, MagnifierItem) else None
                tl = rot_pt(item.mapToScene(item.rect().topLeft()))
                br = rot_pt(item.mapToScene(item.rect().bottomRight()))
                item.setPos(QPointF(0, 0))
                item.setRect(QRectF(tl, br).normalized())
                if isinstance(item, MagnifierItem) and src_scene is not None:
                    item.setSourcePoint(src_scene)
            elif isinstance(item, CalloutItem):
                tl = rot_pt(item.mapToScene(item.box_rect().topLeft()))
                br = rot_pt(item.mapToScene(item.box_rect().bottomRight()))
                tp = rot_pt(item.mapToScene(item.tip_point()))
                item.setPos(QPointF(0, 0))
                item.setBoxRect(QRectF(tl, br).normalized())
                item.setTipPoint(tp)
            elif isinstance(item, CustomPolygonItem):
                new_pts = [rot_pt(item.mapToScene(pt)) for pt in item.polygon()]
                item.setPos(QPointF(0, 0))
                item.setPolygon(QPolygonF(new_pts))
            elif isinstance(item, CustomPathItem):
                scene_path = item.path().translated(item.pos())
                item.setPos(QPointF(0, 0))
                item.setPath(t_scene.map(scene_path))
            elif isinstance(item, CustomPixmapItem):
                tl = rot_pt(item.mapToScene(item.rect().topLeft()))
                br = rot_pt(item.mapToScene(item.rect().bottomRight()))
                nr = QRectF(tl, br).normalized()
                item.original_pixmap = item.original_pixmap.transformed(
                    t_img, Qt.TransformationMode.SmoothTransformation
                )
                item.setPos(nr.topLeft())
                item.setRect(QRectF(0, 0, nr.width(), nr.height()))
            elif isinstance(item, (CustomTextItem, NumberStampItem, LabelStampItem)):
                center = item.sceneBoundingRect().center()
                new_center = rot_pt(center)
                delta = new_center - center
                item.moveBy(delta.x(), delta.y())

        self.scene.bg_item.setPixmap(new_bg)
        self.scene.setSceneRect(QRectF(new_bg.rect()))
        if not self.scene.original_image_rect.isEmpty():
            r = self.scene.original_image_rect
            self.scene.original_image_rect = QRectF(rot_pt(r.topLeft()), rot_pt(r.bottomRight())).normalized()

        self.scene.update_margin_handles()
        self.scene.has_unsaved_changes = True
        self.scene.save_state()
        self.fit_to_view()
        self.show_toast(f"キャンバスを {angle_deg}° 回転しました", 1800)

    def _on_crop_selection_changed(self, has_valid):
        if has_valid and self.scene.current_tool == "crop":
            self.crop_bar.reposition()
            self.crop_bar.show()
            self.crop_bar.raise_()
        else:
            self.crop_bar.hide()

    def confirm_crop(self):
        if self.scene.crop_rect is not None and self.scene.crop_rect.width() >= 10 and self.scene.crop_rect.height() >= 10:
            self.apply_crop(QRectF(self.scene.crop_rect))

    def cancel_crop(self):
        self.scene.clear_crop_selection()
        self.crop_bar.hide()
        self.set_tool("select")

    def apply_crop(self, crop_rect):
        """指定範囲で背景画像と注釈を切り抜く（Undo完全対応）"""
        if self.scene.bg_item is None:
            return
        try:
            sr = self.scene.sceneRect()
            clamped = crop_rect.intersected(sr)
            x = int(round(clamped.left() - sr.left()))
            y = int(round(clamped.top() - sr.top()))
            w = max(10, int(round(clamped.width())))
            h = max(10, int(round(clamped.height())))

            bg = self.scene.bg_item.pixmap()
            x = max(0, min(bg.width() - 1, x))
            y = max(0, min(bg.height() - 1, y))
            w = min(bg.width() - x, w)
            h = min(bg.height() - y, h)
            if w < 10 or h < 10:
                return

            cropped_bg = bg.copy(x, y, w, h)
            for item in self.scene.annotation_items():
                item.moveBy(float(-x), float(-y))

            self.scene.bg_item.setPixmap(cropped_bg)
            self.scene.setSceneRect(QRectF(cropped_bg.rect()))
            self.scene.original_image_rect = QRectF(cropped_bg.rect())
            self.scene.prune_outside_annotations()
            self.scene.clear_crop_selection()
            self.crop_bar.hide()
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.set_tool("select")
            self.fit_to_view()
            self.update_ui_state()
            self.show_toast(f"切り抜きました ({w} × {h} px)")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"切り抜き処理中にエラーが発生しました。\n{e}")

    def _load_pixmap_from_any_path(self, file_path):
        """画像ファイルまたはPDF指定ページをQPixmapとして読み込む"""
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".pdf":
            doc = _get_pymupdf().open(file_path)
            try:
                if doc.needs_pass:
                    pw, ok = QInputDialog.getText(
                        self, "パスワード保護されたPDF", "PDFのパスワードを入力してください:",
                        QLineEdit.EchoMode.Password,
                    )
                    if not ok or not doc.authenticate(pw):
                        return QPixmap()
                if len(doc) == 0:
                    return QPixmap()
                page_num = 0
                if len(doc) > 1:
                    val, ok = QInputDialog.getInt(
                        self, "ページ選択", f"連結するPDFのページ番号を入力してください (1〜{len(doc)}):",
                        1, 1, len(doc), 1,
                    )
                    if not ok:
                        return QPixmap()
                    page_num = val - 1
                return render_pdf_page_to_pixmap(doc.load_page(page_num))
            finally:
                doc.close()
        reader = QImageReader(file_path)
        reader.setAutoTransform(True)
        img = reader.read()
        return QPixmap.fromImage(img) if not img.isNull() else QPixmap()

    def stitch_canvas_image(self):
        """現在のキャンバスにもう1枚の画像を左右または上下に並べて連結する（Undo完全対応）"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "先に1枚目となる画像やPDFを開くか画面撮影を行ってください。")
            return
        if not self._ensure_single_page_for_canvas_op("画像を並べて連結"):
            return

        dlg = StitchImageDialog(self, default_dir=self.current_dir)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        opts = dlg.get_options()
        if opts["use_clipboard"]:
            second_pix = opts["clip_pixmap"]
        else:
            second_pix = self._load_pixmap_from_any_path(opts["file_path"])

        if second_pix is None or second_pix.isNull():
            QMessageBox.warning(self, "エラー", "2枚目の画像を読み込めませんでした。")
            return

        try:
            first_pix = self.scene.bg_item.pixmap()
            w1, h1 = first_pix.width(), first_pix.height()
            w2, h2 = second_pix.width(), second_pix.height()
            direction = opts["direction"]
            gap = int(opts["gap"])

            if opts["match_size"]:
                total_h = max(h1, h2)
                y1 = (total_h - h1) // 2
                y2 = (total_h - h2) // 2
                if direction == "right":
                    x1, x2 = 0, w1 + gap
                else:
                    x2, x1 = 0, w2 + gap
            else:
                total_w = max(w1, w2)
                total_h = h1 + gap + h2
                x1 = (total_w - w1) // 2
                x2 = (total_w - w2) // 2
                if direction == "bottom":
                    y1, y2 = 0, h1 + gap
                else:
                    y2, y1 = 0, h2 + gap

            bg_fill = self.scene.current_brush_color if self.scene.use_fill else QColor(Qt.GlobalColor.white)
            combined = QPixmap(total_w, total_h)
            combined.fill(bg_fill)

            painter = QPainter(combined)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(x1, y1, first_pix)
            painter.drawPixmap(x2, y2, second_pix)
            painter.end()

            for item in self.scene.annotation_items():
                item.moveBy(float(x1), float(y1))

            self.scene.bg_item.setPixmap(combined)
            self.scene.setSceneRect(QRectF(combined.rect()))
            self.scene.original_image_rect = QRectF(combined.rect())

            if opts["add_labels"]:
                sf = max(0.85, min(2.2, min(total_w, total_h) / 720.0))
                if direction in ("right", "bottom"):
                    pos_before = QPointF(x1 + 54.0 * sf, y1 + 30.0 * sf)
                    pos_after = QPointF(x2 + 50.0 * sf, y2 + 30.0 * sf)
                else:
                    pos_before = QPointF(x2 + 54.0 * sf, y2 + 30.0 * sf)
                    pos_after = QPointF(x1 + 50.0 * sf, y1 + 30.0 * sf)
                b_item = LabelStampItem("Before", bg_color="#1565C0", text_color="#FFFFFF", scale_factor=sf)
                b_item.setPos(pos_before)
                b_item.setZValue(self.scene.get_next_z_value())
                self.scene.addItem(b_item)

                a_item = LabelStampItem("After", bg_color="#2E7D32", text_color="#FFFFFF", scale_factor=sf)
                a_item.setPos(pos_after)
                a_item.setZValue(self.scene.get_next_z_value())
                self.scene.addItem(a_item)

            self.scene.update_margin_handles()
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.fit_to_view()
            self.show_toast(f"2枚の画像を連結しました ({total_w} × {total_h} px)")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"画像の連結処理中にエラーが発生しました。\n{e}")

    def add_canvas_frame_and_shadow(self):
        """現在のキャンバス外周に見やすい枠線・立体ドロップシャドウを追加する（Undo完全対応）"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "先に画像やPDFを開くか画面撮影を行ってください。")
            return
        if not self._ensure_single_page_for_canvas_op("外周に枠線・ドロップシャドウを追加"):
            return

        dlg = CanvasFrameDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        has_border, has_shadow, pad, rounded = dlg.get_values()
        try:
            src_pix = self.scene.bg_item.pixmap()
            w, h = src_pix.width(), src_pix.height()
            new_w = w + pad * 2
            new_h = h + pad * 2
            rad = 8.0 if rounded else 0.0

            out_pix = QPixmap(new_w, new_h)
            out_pix.fill(QColor(Qt.GlobalColor.white))

            if has_shadow and pad > 0:
                # 黒シルエットを多段バイリニアぼかしで滑らかな自然ドロップシャドウに変換
                shadow_canvas = QPixmap(new_w, new_h)
                shadow_canvas.fill(QColor(Qt.GlobalColor.white))
                sp = QPainter(shadow_canvas)
                sp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                sp.setPen(Qt.PenStyle.NoPen)
                sp.setBrush(QBrush(QColor(15, 23, 42, 115)))
                shadow_rect = QRectF(float(pad), float(pad) + max(2.0, pad * 0.16), float(w), float(h))
                if rad > 0.0:
                    sp.drawRoundedRect(shadow_rect, rad, rad)
                else:
                    sp.drawRect(shadow_rect)
                sp.end()
                out_pix = create_blur_pixmap(shadow_canvas, strength=max(8, int(round(pad * 0.65))))

            painter = QPainter(out_pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

            img_rect = QRectF(float(pad), float(pad), float(w), float(h))
            clip_path = QPainterPath()
            if rad > 0.0:
                clip_path.addRoundedRect(img_rect, rad, rad)
            else:
                clip_path.addRect(img_rect)

            painter.save()
            painter.setClipPath(clip_path)
            painter.drawPixmap(img_rect, src_pix, QRectF(src_pix.rect()))
            painter.restore()

            if has_border:
                border_pen = QPen(QColor("#CBD5E1"), 1.5)
                painter.setPen(border_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                inset = img_rect.adjusted(0.75, 0.75, -0.75, -0.75)
                if rad > 0.0:
                    painter.drawRoundedRect(inset, rad, rad)
                else:
                    painter.drawRect(inset)
            painter.end()

            if pad != 0:
                for item in self.scene.annotation_items():
                    item.moveBy(float(pad), float(pad))

            self.scene.bg_item.setPixmap(out_pix)
            self.scene.setSceneRect(QRectF(out_pix.rect()))
            self.scene.original_image_rect = QRectF(out_pix.rect())
            self.scene.update_margin_handles()
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.fit_to_view()
            self.show_toast("外周に枠線・ドロップシャドウを追加しました")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"外周装飾の追加中にエラーが発生しました。\n{e}")

    def start_screen_capture(self, insert_as_annotation=False):
        """ウィンドウを一時的に隠してデスクトップ画面の任意範囲を撮影する"""
        if insert_as_annotation and self.scene.bg_item is None:
            insert_as_annotation = False

        self._capture_insert_mode = insert_as_annotation
        self._capture_was_maximized = self.isMaximized()
        self.hide()
        QApplication.processEvents()
        QTimer.singleShot(280, self._launch_capture_overlay)

    def _launch_capture_overlay(self):
        try:
            screens = QGuiApplication.screens()
            if not screens:
                self._restore_after_capture()
                QMessageBox.warning(self, "エラー", "画面の取得に失敗しました。")
                return
            target_screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen() or screens[0]
            init_idx = screens.index(target_screen) if target_screen in screens else 0
            self._capture_overlay = ScreenCaptureOverlay(screens, initial_index=init_idx)
            if self._capture_overlay.full_pixmap.isNull():
                self._capture_overlay.deleteLater()
                self._capture_overlay = None
                self._restore_after_capture()
                QMessageBox.warning(self, "エラー", "スクリーンショットの取得に失敗しました。")
                return
            self._capture_overlay.captured.connect(self._on_capture_finished)
            self._capture_overlay.show()
            self._capture_overlay.raise_()
            self._capture_overlay.activateWindow()
        except Exception as e:
            self._restore_after_capture()
            QMessageBox.critical(self, "エラー", f"画面撮影の開始に失敗しました。\n{e}")

    def _restore_after_capture(self):
        if self._capture_was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_capture_finished(self, pixmap):
        self._capture_overlay = None
        self._restore_after_capture()
        if pixmap is None or pixmap.isNull():
            return
        if self._capture_insert_mode and self.scene.bg_item is not None:
            self._insert_pixmap_annotation(pixmap)
            self.show_toast("撮影した画像を注釈として挿入しました")
        else:
            self._prepare_tab_for_new_document()
            self._load_pixmap_as_new_canvas(pixmap, "screenshot")
            self.show_toast(f"画面を撮影しました ({pixmap.width()} × {pixmap.height()} px)")

    def apply_margin(self, top, bottom, left, right, color):
        """余白を作成・削減して背景画像に適用し、既存の注釈をシフトして位置を補正する"""
        if self.scene.bg_item is None:
            return
        try:
            current_bg_pixmap = self.scene.bg_item.pixmap()
            orig_w = current_bg_pixmap.width()
            orig_h = current_bg_pixmap.height()

            new_w = max(10, orig_w + left + right)
            new_h = max(10, orig_h + top + bottom)

            new_pixmap = QPixmap(new_w, new_h)
            new_pixmap.fill(color)

            src_x = -left if left < 0 else 0
            src_y = -top if top < 0 else 0
            src_w = max(1, orig_w - (-left if left < 0 else 0) - (-right if right < 0 else 0))
            src_h = max(1, orig_h - (-top if top < 0 else 0) - (-bottom if bottom < 0 else 0))

            dest_x = left if left >= 0 else 0
            dest_y = top if top >= 0 else 0

            painter = QPainter(new_pixmap)
            painter.drawPixmap(dest_x, dest_y, current_bg_pixmap, src_x, src_y, src_w, src_h)
            painter.end()

            for item in self.scene.annotation_items():
                item.moveBy(float(left), float(top))

            self.scene.bg_item.setPixmap(new_pixmap)
            self.scene.setSceneRect(QRectF(new_pixmap.rect()))

            if not self.scene.original_image_rect.isEmpty():
                self.scene.original_image_rect.translate(float(left), float(top))

            if left < 0 or right < 0 or top < 0 or bottom < 0:
                self.scene.prune_outside_annotations()

            self.scene.update_margin_handles()
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.fit_to_view()

        except Exception as e:
            QMessageBox.critical(self, "エラー", f"余白追加・削減の実行中にエラーが発生しました。\n{e}")

    def _render_scene_region_to_image(self, scene, rect, bg_fill_color):
        """指定シーンの任意矩形をハンドル・選択枠・グリッドなしで安全にQImageへ書き出す"""
        w = max(1, round(rect.width()))
        h = max(1, round(rect.height()))

        prev_selected = list(scene.selectedItems())
        prev_export = scene._is_exporting
        prev_blocked = scene.signalsBlocked()
        scene.blockSignals(True)
        try:
            scene.clearSelection()
            scene.set_margin_handles_visible(False)
            scene._is_exporting = True
            image = QImage(w, h, QImage.Format.Format_ARGB32)
            image.fill(bg_fill_color)
            painter = QPainter(image)
            try:
                painter.setRenderHints(
                    QPainter.RenderHint.Antialiasing
                    | QPainter.RenderHint.SmoothPixmapTransform
                    | QPainter.RenderHint.TextAntialiasing
                )
                scene.render(painter, QRectF(0, 0, w, h), rect)
            finally:
                painter.end()
        finally:
            scene._is_exporting = prev_export
            scene.set_margin_handles_visible(True)
            for it in prev_selected:
                if it.scene() is scene:
                    it.setSelected(True)
            scene.blockSignals(prev_blocked)
            scene.invalidate_handles()
        return image

    def _render_scene_to_image(self, scene, bg_fill_color):
        """指定シーンをハンドル・選択枠・グリッドなしで高画質にQImageへ書き出す"""
        return self._render_scene_region_to_image(scene, scene.sceneRect(), bg_fill_color)

    def _render_state_to_image(self, state, bg_fill_color):
        """退避されたPDFページ状態をオフスクリーンシーンで高画質にQImageへ書き出す"""
        temp_scene = AnnotationScene()
        temp_scene.restore_scene_state(state)
        return self._render_scene_to_image(temp_scene, bg_fill_color)

    def copy_canvas_to_clipboard(self):
        """注釈済みの完成画像をそのままクリップボードにコピーする（連続スクロール中は現在ページのみ）"""
        tab = self._active_doc_tab
        rect = self.scene.sceneRect()
        if tab is not None and tab.is_continuous_active and tab.continuous_page_rects:
            cur = max(0, min(len(tab.continuous_page_rects) - 1, tab.current_pdf_page))
            self._ensure_continuous_visible_pages(tab)
            rect = tab.continuous_page_rects[cur]
        if rect.isEmpty() or rect.width() <= 0 or rect.height() <= 0:
            QMessageBox.warning(self, "エラー", "コピーする内容がありません。")
            return
        self._commit_pending_property_state()
        image = self._render_scene_region_to_image(self.scene, rect, Qt.GlobalColor.white)
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setImage(image)
            self._clipboard_source = "system"
            self._has_system_clipboard_image = True
            if tab is not None and tab.is_continuous_active:
                self.show_toast(f"{tab.current_pdf_page + 1}ページ目の完成画像をクリップボードにコピーしました")
            else:
                self.show_toast("完成画像をクリップボードにコピーしました")

    def save_file(self):
        """開いたファイル形式と同じ形式で上書き保存（上書き禁止または初回確認で元ファイルを保護）"""
        if not self.current_file_path:
            return self.save_file_as()
        if self._handle_protected_overwrite_attempt():
            return None
        if self._confirm_overwrite_original and self.current_ext != ".hwi":
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("元ファイルの上書き確認")
            box.setText(
                f"元のファイル「{os.path.basename(self.current_file_path)}」に直接上書き保存しますか？\n"
                "（元の画像・PDFを残したい場合は「別名で保存」をおすすめします）"
            )
            save_as_btn = box.addButton("別名で保存 (推奨)", QMessageBox.ButtonRole.AcceptRole)
            overwrite_btn = box.addButton("このまま上書き保存", QMessageBox.ButtonRole.DestructiveRole)
            cancel_btn = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(save_as_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked == cancel_btn:
                return None
            if clicked == save_as_btn:
                return self.save_file_as()
            if clicked == overwrite_btn:
                self._confirm_overwrite_original = False
        self.perform_actual_save(self.current_file_path)
        return None

    def save_file_as(self):
        """名前を付けて保存（エクスポート専用、デフォルトは.jpg）"""
        default_ext = ".jpg"
        initial_name = f"{self.current_filename}_After{default_ext}" if self.current_filename else f"untitled{default_ext}"
        initial_path = os.path.join(self.current_dir, initial_name) if self.current_dir else initial_name

        filter_str = "JPEG Image (*.jpg);;PNG Image (*.png);;PDF Document (*.pdf)"
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, "名前を付けて保存", initial_path, filter_str
        )
        if not file_path:
            return

        if not os.path.splitext(file_path)[1]:
            if "*.png" in selected_filter:
                file_path += ".png"
            elif "*.pdf" in selected_filter:
                file_path += ".pdf"
            else:
                file_path += ".jpg"

        self.perform_actual_save(file_path)

    def save_project(self):
        """プロジェクト（.hwi）を上書き保存"""
        if self.current_file_path and self.current_ext == ".hwi":
            if self._handle_protected_overwrite_attempt(target_ext=".hwi"):
                return
            self.perform_actual_save(self.current_file_path)
        else:
            self.save_project_as()

    def save_project_as(self):
        """名前を付けてプロジェクト（.hwi）を保存"""
        default_ext = ".hwi"
        initial_name = f"{self.current_filename}{default_ext}" if self.current_filename else f"untitled{default_ext}"
        initial_path = os.path.join(self.current_dir, initial_name) if self.current_dir else initial_name

        filter_str = "HandwrittenImage Projects (*.hwi)"
        file_path, _ = QFileDialog.getSaveFileName(
            self, "プロジェクトを保存", initial_path, filter_str
        )
        if not file_path:
            return
        if not file_path.lower().endswith(".hwi"):
            file_path += ".hwi"

        self.perform_actual_save(file_path)

    def _content_tabs(self):
        """背景キャンバスを持つ保存対象のタブをタブバーの左から順に返す"""
        tabs = []
        for i in range(self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            tab = self._tab_map.get(w)
            if tab is not None and _is_qt_alive(tab.scene) and tab.scene.bg_item is not None:
                tabs.append(tab)
        return tabs

    def _stash_tab_pdf_page_state(self, tab):
        """指定タブの現在ページ（PDFまたは複数ページ.hwi）の注釈状態をメモリへ退避する"""
        if tab is None or tab.total_page_count() <= 0 or tab.scene.bg_item is None:
            return
        if tab.is_continuous_active:
            self._sync_continuous_to_page_states(tab)
            return
        if tab is self._active_doc_tab:
            self._commit_pending_property_state()
        if (
            tab.scene.has_unsaved_changes
            or tab.current_pdf_page in tab.pdf_modified_pages
            or (tab.current_pdf_doc is None and tab.virtual_page_count > 1)
        ):
            tab.pdf_page_states[tab.current_pdf_page] = tab.scene.get_scene_state()
            if tab.scene.has_unsaved_changes:
                tab.pdf_modified_pages.add(tab.current_pdf_page)

    def _collect_tab_page_states(self, tab):
        """指定タブの全ページ分のscene stateリストを返す（.hwiまとめ保存用）"""
        if tab.scene.pending_text_item is not None:
            tab.scene.removeItem(tab.scene.pending_text_item)
            tab.scene.pending_text_item = None
        total_pages = tab.total_page_count()
        if total_pages > 1:
            self._stash_tab_pdf_page_state(tab)
            all_states = []
            for i in range(total_pages):
                if (not tab.is_continuous_active) and i == tab.current_pdf_page:
                    st = tab.scene.get_scene_state()
                elif i in tab.pdf_page_states:
                    st = tab.pdf_page_states[i]
                elif tab.current_pdf_doc is not None:
                    page = tab.current_pdf_doc.load_page(i)
                    pix = render_pdf_page_to_pixmap(page)
                    st = {
                        "items": [],
                        "bg_pixmap": pix,
                        "bg_rect": QRectF(pix.rect()),
                        "original_image_rect": QRectF(pix.rect()),
                        "next_stamp_number": 1,
                    }
                else:
                    continue
                all_states.append(st)
            return all_states
        return [tab.scene.get_scene_state()]

    def save_all_tabs_as(self):
        """開いている全タブを1つのPDFまたはプロジェクト(.hwi)にまとめて名前を付けて保存する"""
        tabs = self._content_tabs()
        if not tabs:
            QMessageBox.information(self, "案内", "保存対象となる開いているタブがありません。")
            return

        base_name = tabs[0].current_filename or APP_NAME
        initial_name = f"{base_name}_まとめ.pdf"
        default_dir = self.current_dir or tabs[0].current_dir or os.path.expanduser("~")
        initial_path = os.path.join(default_dir, initial_name)

        filter_str = "PDF Document (*.pdf);;HandwrittenImage Workspace (*.hwi)"
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, "開いているタブをまとめて保存", initial_path, filter_str
        )
        if not file_path:
            return

        if not os.path.splitext(file_path)[1]:
            if "*.hwi" in selected_filter:
                file_path += ".hwi"
            else:
                file_path += ".pdf"

        self.save_all_tabs_to_file(file_path)

    def save_all_tabs_to_file(self, file_path):
        """開いている全タブを指定パス（.pdf または .hwi）へ1つのファイルとして保存する"""
        self._commit_pending_property_state()
        tabs = self._content_tabs()
        if not tabs:
            QMessageBox.warning(self, "エラー", "保存対象のタブがありません。")
            return False

        save_ext = os.path.splitext(file_path)[1].lower()
        if save_ext not in (".pdf", ".hwi"):
            QMessageBox.warning(self, "エラー", f"まとめ保存は .pdf または .hwi 形式に対応しています: {save_ext}")
            return False

        if self._abort_if_overwrite_protected(file_path):
            return False

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if save_ext == ".hwi":
                active_idx = 0
                tab_entries = []
                for idx, tab in enumerate(tabs):
                    if tab is self._active_doc_tab:
                        active_idx = idx
                    page_states = self._collect_tab_page_states(tab)
                    tab_entries.append({
                        "title": tab.base_display_name(),
                        "filename": tab.current_filename,
                        "ext": tab.current_ext,
                        "current_page": tab.current_pdf_page,
                        "page_states": page_states,
                    })
                project_data = serialize_workspace_tabs(tab_entries, current_tab_index=active_idx)
                _write_json_atomic(file_path, project_data, separators=(",", ":"))

                total_pages = sum(len(e["page_states"]) for e in tab_entries)
                for tab in tabs:
                    tab.pdf_modified_pages.clear()
                    tab.scene.mark_as_saved()
                self._add_recent_file(file_path)
                self._update_all_tab_titles()
                self.update_ui_state()
                self.show_toast(
                    f"{len(tab_entries)}個のタブ（全{total_pages}ページ）を .hwi としてまとめて保存しました"
                )
                return True

            # PDFまとめ保存
            pdf_mod = _get_pymupdf()
            out_doc = pdf_mod.open()
            total_pages_written = 0
            try:
                for tab in tabs:
                    if tab.scene.pending_text_item is not None:
                        tab.scene.removeItem(tab.scene.pending_text_item)
                        tab.scene.pending_text_item = None
                    if tab.current_pdf_doc is not None and len(tab.current_pdf_doc) > 0:
                        self._stash_tab_pdf_page_state(tab)
                        for i in range(len(tab.current_pdf_doc)):
                            if i in tab.pdf_modified_pages:
                                if (not tab.is_continuous_active) and i == tab.current_pdf_page:
                                    img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                                else:
                                    img = self._render_state_to_image(tab.pdf_page_states[i], Qt.GlobalColor.white)
                                img_bytes = qimage_to_bytes(img, "JPEG", 95)
                                orig_rect = tab.current_pdf_doc.load_page(i).rect
                                scale_pt = orig_rect.width / max(1.0, float(img.width()))
                                page_w = orig_rect.width
                                page_h = float(img.height()) * scale_pt
                                new_page = out_doc.new_page(width=page_w, height=page_h)
                                new_page.insert_image(new_page.rect, stream=img_bytes)
                            else:
                                out_doc.insert_pdf(tab.current_pdf_doc, from_page=i, to_page=i)
                            total_pages_written += 1
                    elif tab.virtual_page_count > 1:
                        self._stash_tab_pdf_page_state(tab)
                        for i in range(tab.virtual_page_count):
                            if (not tab.is_continuous_active) and i == tab.current_pdf_page:
                                img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                            else:
                                img = self._render_state_to_image(tab.pdf_page_states[i], Qt.GlobalColor.white)
                            img_bytes = qimage_to_bytes(img, "JPEG", 95)
                            new_page = out_doc.new_page(width=float(img.width()), height=float(img.height()))
                            new_page.insert_image(new_page.rect, stream=img_bytes)
                            total_pages_written += 1
                    else:
                        img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                        img_bytes = qimage_to_bytes(img, "JPEG", 95)
                        new_page = out_doc.new_page(width=float(img.width()), height=float(img.height()))
                        new_page.insert_image(new_page.rect, stream=img_bytes)
                        total_pages_written += 1

                norm_target = os.path.normcase(os.path.abspath(file_path))
                conflicting_tabs = [
                    t for t in tabs
                    if t.current_pdf_doc is not None
                    and t.current_file_path
                    and os.path.normcase(os.path.abspath(t.current_file_path)) == norm_target
                ]
                if conflicting_tabs:
                    target_dir = os.path.dirname(os.path.abspath(file_path))
                    os.makedirs(target_dir, exist_ok=True)
                    fd, tmp_path = tempfile.mkstemp(suffix=".pdf", dir=target_dir)
                    os.close(fd)
                    saved_pages = [(t, t.current_pdf_page) for t in conflicting_tabs]
                    try:
                        out_doc.save(tmp_path, deflate=True)
                        out_doc.close()
                        out_doc = None
                        for t in conflicting_tabs:
                            t.current_pdf_doc.close()
                            t.current_pdf_doc = None
                        os.replace(tmp_path, file_path)
                        for t, kp in saved_pages:
                            t.current_pdf_doc = pdf_mod.open(file_path)
                            t.current_pdf_page = min(kp, len(t.current_pdf_doc) - 1)
                    except Exception:
                        with contextlib.suppress(OSError):
                            if os.path.exists(tmp_path):
                                os.remove(tmp_path)
                        for t, _ in saved_pages:
                            if t.current_pdf_doc is None and os.path.exists(file_path):
                                t.current_pdf_doc = pdf_mod.open(file_path)
                        raise
                else:
                    target_dir = os.path.dirname(os.path.abspath(file_path))
                    os.makedirs(target_dir, exist_ok=True)
                    out_doc.save(file_path, deflate=True)
                    out_doc.close()
                    out_doc = None
            finally:
                if out_doc is not None:
                    out_doc.close()

            self._add_recent_file(file_path)
            self.show_toast(
                f"{len(tabs)}個のタブ（全{total_pages_written}ページ）をPDFとしてまとめて保存しました"
            )
            return True

        except Exception as e:
            QMessageBox.critical(self, "エラー", f"タブのまとめ保存中にエラーが発生しました。\n{e}")
            return False
        finally:
            QApplication.restoreOverrideCursor()

    def _save_pdf_file(self, file_path):
        """オンメモリ処理と全ページ維持に対応した安全なPDF保存"""
        pdf_mod = _get_pymupdf()
        out_doc = pdf_mod.open()
        was_continuous = bool(self._active_doc_tab is not None and self._active_doc_tab.is_continuous_active)
        try:
            if self.current_pdf_doc is not None and len(self.current_pdf_doc) > 0:
                self._stash_current_pdf_page_state()
                total_pages = len(self.current_pdf_doc)

                for i in range(total_pages):
                    if i in self.pdf_modified_pages:
                        if (not was_continuous) and i == self.current_pdf_page:
                            img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                        else:
                            img = self._render_state_to_image(self.pdf_page_states[i], Qt.GlobalColor.white)
                        img_bytes = qimage_to_bytes(img, "JPEG", 95)

                        orig_page = self.current_pdf_doc.load_page(i)
                        orig_rect = orig_page.rect
                        # 余白変更による縦横比変化があれば反映
                        scale_pt = orig_rect.width / max(1.0, float(img.width()))
                        page_w = orig_rect.width
                        page_h = float(img.height()) * scale_pt
                        new_page = out_doc.new_page(width=page_w, height=page_h)
                        new_page.insert_image(new_page.rect, stream=img_bytes)
                    else:
                        out_doc.insert_pdf(self.current_pdf_doc, from_page=i, to_page=i)
            elif self.virtual_page_count > 1:
                self._stash_current_pdf_page_state()
                for i in range(self.virtual_page_count):
                    if (not was_continuous) and i == self.current_pdf_page:
                        img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                    else:
                        img = self._render_state_to_image(self.pdf_page_states[i], Qt.GlobalColor.white)
                    img_bytes = qimage_to_bytes(img, "JPEG", 95)
                    new_page = out_doc.new_page(width=float(img.width()), height=float(img.height()))
                    new_page.insert_image(new_page.rect, stream=img_bytes)
            else:
                img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                img_bytes = qimage_to_bytes(img, "JPEG", 95)
                new_page = out_doc.new_page(width=float(img.width()), height=float(img.height()))
                new_page.insert_image(new_page.rect, stream=img_bytes)

            # 現在開いているPDFと同一パスへの上書き時は一時ファイル経由で安全置換
            is_same_open_pdf = (
                self.current_pdf_doc is not None
                and self.current_file_path
                and os.path.normcase(os.path.abspath(file_path)) == os.path.normcase(os.path.abspath(self.current_file_path))
            )

            if is_same_open_pdf:
                target_dir = os.path.dirname(os.path.abspath(file_path))
                fd, tmp_path = tempfile.mkstemp(suffix=".pdf", dir=target_dir)
                os.close(fd)
                try:
                    out_doc.save(tmp_path, deflate=True)
                    out_doc.close()
                    out_doc = None

                    keep_page = self.current_pdf_page
                    self.current_pdf_doc.close()
                    self.current_pdf_doc = None
                    os.replace(tmp_path, file_path)
                    self.current_pdf_doc = pdf_mod.open(file_path)
                    self.current_pdf_page = min(keep_page, len(self.current_pdf_doc) - 1)
                except Exception:
                    with contextlib.suppress(OSError):
                        if os.path.exists(tmp_path):
                            os.remove(tmp_path)
                    if self.current_pdf_doc is None and os.path.exists(file_path):
                        self.current_pdf_doc = pdf_mod.open(file_path)
                    raise
            else:
                out_doc.save(file_path, deflate=True)
                out_doc.close()
                out_doc = None

                # 別名PDF保存した場合は新しいPDFを開き直して整合性を維持
                keep_page = self.current_pdf_page if self.current_pdf_doc is not None else 0
                self._close_current_pdf()
                self.current_pdf_doc = pdf_mod.open(file_path)
                self.current_pdf_page = min(keep_page, len(self.current_pdf_doc) - 1)
        finally:
            if out_doc is not None:
                out_doc.close()

        self.pdf_page_states.clear()
        self.pdf_modified_pages.clear()
        if was_continuous and self._active_doc_tab is not None:
            self._active_doc_tab.clear_continuous_meta()
            self._active_doc_tab.pdf_thumbnail_cache.clear()
            if self._total_page_count() > 1:
                self._enter_continuous_mode(self._active_doc_tab)
        else:
            self.scene.mark_as_saved()
        self.current_file_path = file_path
        self.current_dir = os.path.dirname(file_path)
        self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
        self.current_ext = ".pdf"
        self._confirm_overwrite_original = False
        self._overwrite_protected = False
        self._add_recent_file(file_path)
        self.update_ui_state()
        self.show_toast("PDFとして保存しました")

    def perform_actual_save(self, file_path):
        """指定されたパスに実際に保存処理を行う"""
        self._commit_pending_property_state()
        if self._abort_if_overwrite_protected(file_path):
            return
        save_ext = os.path.splitext(file_path)[1].lower()
        rect = self.scene.sceneRect()
        if rect.isEmpty() or rect.width() <= 0 or rect.height() <= 0:
            QMessageBox.warning(self, "エラー", "保存する内容がありません（画面サイズが無効です）。")
            return

        try:
            if self.scene.pending_text_item is not None:
                self.scene.removeItem(self.scene.pending_text_item)
                self.scene.pending_text_item = None
                self.set_tool("select")

            if save_ext == ".hwi":
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                was_continuous = bool(self._active_doc_tab is not None and self._active_doc_tab.is_continuous_active)
                try:
                    total_pages = self._total_page_count()
                    if total_pages > 1:
                        all_states = self._collect_tab_page_states(self._active_doc_tab)
                        project_data = serialize_project(
                            self.scene,
                            page_states=all_states,
                            current_page=self.current_pdf_page,
                        )
                    else:
                        all_states = None
                        project_data = serialize_project(self.scene)

                    _write_json_atomic(file_path, project_data, separators=(",", ":"))
                finally:
                    QApplication.restoreOverrideCursor()

                keep_page = self.current_pdf_page
                self._close_current_pdf()
                if all_states is not None and len(all_states) > 1:
                    self.virtual_page_count = len(all_states)
                    self.current_pdf_page = keep_page
                    self.pdf_page_states = dict(enumerate(all_states))
                self.pdf_modified_pages.clear()
                if was_continuous and all_states is not None and len(all_states) > 1:
                    self._active_doc_tab.clear_continuous_meta()
                    self._enter_continuous_mode(self._active_doc_tab)
                else:
                    self.scene.mark_as_saved()
                self.current_file_path = file_path
                self.current_dir = os.path.dirname(file_path)
                self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                self.current_ext = ".hwi"
                self._confirm_overwrite_original = False
                self._overwrite_protected = False
                self._add_recent_file(file_path)
                self.update_ui_state()
                page_info = f"（全{len(all_states)}ページ保持）" if (all_states and len(all_states) > 1) else ""
                self.show_toast(f"プロジェクトファイル (.hwi) として保存しました{page_info}")
                return

            if save_ext == ".pdf":
                self._save_pdf_file(file_path)
                return

            # 画像保存（JPEGは白背景＋高品質95で透過黒化を防止、PNGは透過維持）
            is_jpeg = save_ext in (".jpg", ".jpeg")
            bg_fill = Qt.GlobalColor.white if is_jpeg else Qt.GlobalColor.transparent
            tab = self._active_doc_tab
            if tab is not None and tab.is_continuous_active and tab.continuous_page_rects:
                cur = max(0, min(len(tab.continuous_page_rects) - 1, tab.current_pdf_page))
                self._ensure_continuous_visible_pages(tab)
                pr = tab.continuous_page_rects[cur]
                image = self._render_scene_region_to_image(self.scene, pr, bg_fill)
            else:
                image = self._render_scene_to_image(self.scene, bg_fill)

            saved = image.save(file_path, "JPEG", 95) if is_jpeg else image.save(file_path)
            if saved:
                # 複数ページドキュメントを編集中に単ページ画像へエクスポートした場合はページ状態を壊さない
                if self._total_page_count() <= 1:
                    self._close_current_pdf()
                    self.scene.mark_as_saved()
                    self.current_file_path = file_path
                    self.current_dir = os.path.dirname(file_path)
                    self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                    self.current_ext = save_ext
                    self._confirm_overwrite_original = False
                    self._overwrite_protected = False
                    self._add_recent_file(file_path)
                self.update_ui_state()
                self.show_toast(f"{save_ext.upper()} として保存しました")
            else:
                QMessageBox.warning(self, "エラー", "保存に失敗しました。")

        except Exception as e:
            QMessageBox.critical(self, "致命的なエラー", f"保存処理中にエラーが発生しました。\n{e}")

    def bring_window_to_front(self):
        """最小化・背面にあるウィンドウを前面に表示する"""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        if not self.isVisible():
            self.showMaximized()
        self.raise_()
        self.activateWindow()

    def sort_tabs(self, by="name", descending=False, notify=True):
        """開いている複数タブを指定された条件（名前・更新日時・種類・サイズ・フォルダ・ページ数・逆順）で並べ替える"""
        count = self.doc_tabs.count()
        if count <= 1:
            return False

        widgets = [self.doc_tabs.widget(idx) for idx in range(count)]
        if by == "reverse":
            desired = list(reversed(widgets))
            label = "現在の順番を逆順"
        else:
            valid_items = []
            missing_items = []
            no_file_items = []

            for idx, w in enumerate(widgets):
                tab = self._tab_map.get(w)
                path = tab.current_file_path if tab is not None else ""
                if not path:
                    no_file_items.append(w)
                    continue
                name_key = _natural_sort_key(path)
                ext = os.path.splitext(path)[1].lower()
                folder_key = os.path.normcase(os.path.dirname(os.path.abspath(path)))
                page_count = max(1, tab.total_page_count()) if (tab is not None and tab.scene.bg_item is not None) else 0

                if by in ("mtime", "size"):
                    try:
                        st = os.stat(path)
                        metric = st.st_mtime if by == "mtime" else st.st_size
                        valid_items.append((metric, name_key, idx, w))
                    except OSError:
                        missing_items.append((name_key, idx, w))
                elif by == "type":
                    valid_items.append((ext, name_key, idx, w))
                elif by == "folder":
                    valid_items.append((folder_key, name_key, idx, w))
                elif by == "page_count":
                    valid_items.append((page_count, name_key, idx, w))
                else:
                    valid_items.append((name_key, name_key, idx, w))

            # 同値時は常にファイル名自然順の昇順になるよう先に安定ソートしておく
            valid_items.sort(key=lambda item: (item[1], item[2]))
            valid_items.sort(key=lambda item: item[0], reverse=bool(descending))
            missing_items.sort(key=lambda item: (item[0], item[1]))
            desired = (
                [item[3] for item in valid_items]
                + [item[2] for item in missing_items]
                + no_file_items
            )
            labels = {
                ("name", False): "ファイル名（昇順）",
                ("name", True): "ファイル名（降順）",
                ("mtime", True): "更新日時（新しい順）",
                ("mtime", False): "更新日時（古い順）",
                ("type", False): "種類・拡張子（昇順）",
                ("type", True): "種類・拡張子（降順）",
                ("size", True): "ファイルサイズ（大きい順）",
                ("size", False): "ファイルサイズ（小さい順）",
                ("folder", False): "フォルダ順（昇順）",
                ("folder", True): "フォルダ順（降順）",
                ("page_count", True): "ページ数（多い順）",
                ("page_count", False): "ページ数（少ない順）",
            }
            label = labels.get((by, bool(descending)), "ファイル名（昇順）")

        changed = desired != widgets
        if changed:
            bar = self.doc_tabs.tabBar()
            for target_idx, widget in enumerate(desired):
                cur_idx = self.doc_tabs.indexOf(widget)
                if cur_idx != target_idx and cur_idx >= 0:
                    bar.moveTab(cur_idx, target_idx)

        if notify:
            if changed:
                self.show_toast(f"タブを並べ替えました: {label}", 2000)
            else:
                self.show_toast(f"すでに {label} で並んでいます", 1600)
        return changed

    def sort_tabs_by_filename(self):
        """ファイル付きタブをファイル名の昇順（自然順）に並べ替える"""
        self.sort_tabs(by="name", descending=False, notify=False)

    def queue_external_files(self, file_paths, activate=True):
        """別プロセスから届いたファイルを短時間バッファリングして昇順で一括オープンする"""
        if activate:
            self._pending_external_activate = True
        existing_norm = {os.path.normcase(os.path.abspath(p)) for p in self._pending_external_files}
        added_any = False
        for raw_path in file_paths:
            if not raw_path:
                continue
            abs_path = os.path.abspath(raw_path)
            norm = os.path.normcase(abs_path)
            if norm not in existing_norm:
                existing_norm.add(norm)
                self._pending_external_files.append(abs_path)
                added_any = True

        if not self._pending_external_files:
            if self._pending_external_activate:
                self._pending_external_activate = False
                self.bring_window_to_front()
            return

        if self._is_opening_external_batch:
            return

        now = time.monotonic()
        if not self._external_open_timer.isActive():
            self._external_batch_started_at = now
            self._external_open_timer.start(260)
        elif added_any:
            # 連続到着中は260ms延長（ただし初回到着から最大1.2秒で開き始める）
            elapsed_ms = int((now - self._external_batch_started_at) * 1000.0)
            if elapsed_ms < 1200:
                remaining_cap = max(50, 1200 - elapsed_ms)
                self._external_open_timer.start(min(260, remaining_cap))

    def _flush_external_files(self):
        if self._is_closing or self._is_opening_external_batch:
            return
        if not self._pending_external_files:
            if self._pending_external_activate:
                self._pending_external_activate = False
                self.bring_window_to_front()
            return
        batch = self._pending_external_files
        self._pending_external_files = []
        should_activate = self._pending_external_activate
        self._pending_external_activate = False
        self._is_opening_external_batch = True
        try:
            self.open_files_from_external(batch, activate=should_activate)
        finally:
            self._is_opening_external_batch = False
            if (self._pending_external_files or self._pending_external_activate) and not self._is_closing:
                self._external_batch_started_at = time.monotonic()
                self._external_open_timer.start(120)

    def open_files_from_external(self, file_paths, activate=True):
        """別プロセス（エクスプローラー起動等）から渡されたファイルをファイル名昇順のタブで開く"""
        if activate:
            self.bring_window_to_front()
        ordered = sorted((p for p in file_paths if p and os.path.exists(p)), key=_natural_sort_key)
        is_batch = len(ordered) > 1
        for raw_path in ordered:
            if is_batch:
                existing_idx, _ = self._find_tab_by_path(raw_path)
                if existing_idx >= 0:
                    continue
            self.open_file_path(raw_path, skip_confirm=True)
        if ordered:
            self.sort_tabs_by_filename()
            # 複数ファイル同時オープン時は一番左（先頭のファイル名）のタブを表示しておくと分かりやすい
            if is_batch:
                first_idx, _ = self._find_tab_by_path(ordered[0])
                if first_idx >= 0:
                    self.doc_tabs.setCurrentIndex(first_idx)
        if activate:
            self.bring_window_to_front()

    def show_toast(self, text, duration_ms=2500):
        """操作をブロックせずに完了メッセージを表示する"""
        self.toast.show_message(text, duration_ms)
        self.statusBar().showMessage(text, duration_ms)

    def closeEvent(self, event):
        self._commit_pending_property_state()
        if not self._is_closing:
            unsaved_tabs = []
            for i in range(self.doc_tabs.count()):
                w = self.doc_tabs.widget(i)
                tab = self._tab_map.get(w)
                if tab is not None and tab.has_any_unsaved_changes():
                    unsaved_tabs.append(tab)

            if unsaved_tabs:
                if len(unsaved_tabs) == 1:
                    name = unsaved_tabs[0].base_display_name()
                    msg = f"「{name}」に保存されていない変更があります。\n変更を破棄して終了してもよろしいですか？"
                else:
                    names = "\n".join(
                        f"・{t.base_display_name()}"
                        for t in unsaved_tabs[:8]
                    )
                    if len(unsaved_tabs) > 8:
                        names += f"\n（他 {len(unsaved_tabs) - 8} 件）"
                    msg = f"以下のタブに保存されていない変更があります。\n{names}\n\n変更を破棄して終了してもよろしいですか？"
                reply = QMessageBox.question(
                    self, "確認", msg,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No
                )
                if reply != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return

        self._continuous_render_timer.stop()
        self._is_closing = True
        self.thumbnail_panel.clear_panel()
        for tab in list(self._tab_map.values()):
            self._disconnect_tab_signals(tab)
            self._close_tab_pdf(tab)
        event.accept()


def _collect_startup_files(raw_args):
    """コマンドライン引数から開くべきファイルパス一覧（絶対パス）を昇順で抽出する"""
    files = []
    seen = set()
    for raw_arg in raw_args:
        candidate = raw_arg.strip().strip('"')
        if not candidate:
            continue
        if candidate.startswith("-") and not os.path.exists(candidate):
            continue
        abs_path = os.path.abspath(candidate)
        norm = os.path.normcase(abs_path)
        if norm not in seen:
            seen.add(norm)
            files.append(abs_path)
    files.sort(key=_natural_sort_key)
    return files


class _SingleInstanceGuard:
    """OSレベルの排他ロック（WindowsはカーネルNamed Mutex、他OSはQLockFile）を保持する"""
    _WAIT_OBJECT_0 = 0x00000000
    _WAIT_ABANDONED = 0x00000080

    def __init__(self, mutex_name=SINGLE_INSTANCE_MUTEX_NAME, lock_path=SINGLE_INSTANCE_LOCK_PATH):
        self._mutex_name = mutex_name
        self._lock_path = lock_path
        self._win_handle = None
        self._qlock = None
        self._acquired = False

    def _try_acquire_windows(self):
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
        kernel32.ReleaseMutex.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        handle = kernel32.CreateMutexW(None, False, self._mutex_name)
        if not handle:
            return False
        res = kernel32.WaitForSingleObject(handle, 0)
        if res in (self._WAIT_OBJECT_0, self._WAIT_ABANDONED):
            self._win_handle = handle
            self._acquired = True
            return True
        kernel32.CloseHandle(handle)
        return False

    def _try_acquire_posix(self):
        lock = QLockFile(self._lock_path)
        lock.setStaleLockTime(30000)
        if lock.tryLock(0):
            self._qlock = lock
            self._acquired = True
            return True
        return False

    def try_acquire(self):
        if self._acquired:
            return True
        if os.name == "nt":
            try:
                return self._try_acquire_windows()
            except Exception:
                return self._try_acquire_posix()
        return self._try_acquire_posix()

    def release(self):
        if not self._acquired:
            return
        self._acquired = False
        if self._win_handle is not None:
            try:
                from ctypes import wintypes
                kernel32 = ctypes.windll.kernel32
                kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
                kernel32.ReleaseMutex.restype = wintypes.BOOL
                kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                kernel32.CloseHandle.restype = wintypes.BOOL
                kernel32.ReleaseMutex(self._win_handle)
                kernel32.CloseHandle(self._win_handle)
            except Exception:
                pass
            self._win_handle = None
        if self._qlock is not None:
            try:
                if self._qlock.isLocked():
                    self._qlock.unlock()
            except Exception:
                pass
            self._qlock = None


def _write_inbox_ticket(inbox_dir, file_paths, activate=True):
    """ファイルパス一覧をアトミックなJSONチケットとしてinboxディレクトリへ書き出す"""
    os.makedirs(inbox_dir, exist_ok=True)
    stem = f"{int(time.time() * 1000)}_{os.getpid()}_{uuid.uuid4().hex}"
    tmp_path = os.path.join(inbox_dir, f"{stem}.tmp")
    final_path = os.path.join(inbox_dir, f"{stem}.json")
    payload = {
        "files": list(file_paths),
        "activate": bool(activate),
        "created_at": time.time(),
    }
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, final_path)
    return final_path


def _drain_inbox_tickets(inbox_dir, seen_tickets=None, max_age_seconds=60.0):
    """inboxディレクトリ内の全チケットを回収・削除し、(file_paths, activate) を返す"""
    if not os.path.isdir(inbox_dir):
        return [], False
    now = time.time()
    collected_files = []
    should_activate = False
    try:
        with os.scandir(inbox_dir) as it:
            entries = list(it)
    except OSError:
        return [], False

    entries.sort(key=lambda e: e.name)
    for entry in entries:
        name = entry.name
        full_path = entry.path
        if name.endswith(".tmp"):
            try:
                if now - entry.stat().st_mtime > max_age_seconds:
                    os.remove(full_path)
            except OSError:
                pass
            continue
        if not name.endswith(".json"):
            continue
        if seen_tickets is not None and name in seen_tickets:
            try:
                os.remove(full_path)
                seen_tickets.discard(name)
            except OSError:
                pass
            continue
        try:
            with open(full_path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            # 読み取りに失敗した破損チケットのみ削除（古ければ破棄）
            try:
                if now - entry.stat().st_mtime > 5.0:
                    os.remove(full_path)
            except OSError:
                pass
            continue

        if seen_tickets is not None:
            seen_tickets.add(name)
        try:
            os.remove(full_path)
            if seen_tickets is not None:
                seen_tickets.discard(name)
        except OSError:
            pass

        if not isinstance(data, dict):
            continue
        created_at = float(data.get("created_at", now))
        if now - created_at > max_age_seconds:
            continue
        if data.get("activate", True):
            should_activate = True
        files = data.get("files", [])
        if isinstance(files, list):
            collected_files.extend(p for p in files if isinstance(p, str) and p)
    return collected_files, should_activate


def _forward_to_primary_or_acquire(guard, inbox_dir, file_paths, wait_seconds=2.5):
    """セカンダリ時はチケットをinboxへアトミック配置し、プライマリ生存中は回収確認後に終了する。
    プライマリがちょうど終了した直後などで未回収のままロック取得できた場合は True（プライマリ昇格）を返す。"""
    ticket_path = _write_inbox_ticket(inbox_dir, file_paths, activate=True)
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if not os.path.exists(ticket_path):
            # プライマリが確実にチケットを回収した
            return False
        if guard.try_acquire():
            # プライマリ終了直後と競合した場合は自分がプライマリへ昇格し、自分のチケットも含めて開く
            return True
        time.sleep(0.05)
    # 2.5秒以上経ってもプライマリが起動中（重い初期化中等）ならチケットを残したまま安全に終了
    return bool(guard.try_acquire())


def _setup_inbox_watcher(inbox_dir, window, seen_tickets=None, interval_ms=100):
    """inboxディレクトリを軽量ポーリングし、別プロセスから届いたファイルを確実に取り込む"""
    os.makedirs(inbox_dir, exist_ok=True)
    if seen_tickets is None:
        seen_tickets = set()
    timer = QTimer(window)
    timer.setInterval(interval_ms)

    def _poll():
        if not _is_qt_alive(window) or window._is_closing:
            return
        files, activate = _drain_inbox_tickets(inbox_dir, seen_tickets=seen_tickets)
        if files or activate:
            window.queue_external_files(files, activate=activate)

    timer.timeout.connect(_poll)
    timer.start()
    return timer


if __name__ == "__main__":
    # QApplication生成前にOS排他ロックで複数ファイル同時起動の分裂・取りこぼしを完全に防止する
    startup_files = _collect_startup_files(sys.argv[1:])
    inbox_dir = _get_single_instance_inbox_dir()
    instance_guard = _SingleInstanceGuard()

    if not instance_guard.try_acquire():
        promoted = _forward_to_primary_or_acquire(instance_guard, inbox_dir, startup_files)
        if not promoted:
            sys.exit(0)

    app = QApplication(sys.argv)
    apply_light_theme(app)

    seen_tickets = set()
    window = AdvancedAnnotationApp()
    inbox_timer = _setup_inbox_watcher(inbox_dir, window, seen_tickets=seen_tickets, interval_ms=100)

    def _cleanup_instance():
        if _is_qt_alive(inbox_timer):
            inbox_timer.stop()
        instance_guard.release()

    app.aboutToQuit.connect(_cleanup_instance)
    window.showMaximized()

    # 初回起動ファイルと同時起動セカンダリのチケットをまとめて自然順ソートで開く
    if startup_files:
        window.queue_external_files(startup_files, activate=True)
    queued_files, queued_activate = _drain_inbox_tickets(inbox_dir, seen_tickets=seen_tickets)
    if queued_files or queued_activate:
        window.queue_external_files(queued_files, activate=queued_activate)

    sys.exit(app.exec())

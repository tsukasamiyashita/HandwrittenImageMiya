"""定数・オプション定義"""

import os
import tempfile
from PyQt6.QtCore import Qt


APP_NAME = "HandwrittenImageMiya"
APP_VERSION = "v3.4.0"
PROJECT_FORMAT_VERSION = "2.1.0"
SINGLE_INSTANCE_MUTEX_NAME = f"Local\\{APP_NAME}_SingleInstance_Mutex_v1"
SINGLE_INSTANCE_LOCK_PATH = os.path.join(tempfile.gettempdir(), f"{APP_NAME}_SingleInstance.lock")
DEFAULT_FONT_FAMILY = "Meiryo UI"
SUPPORTED_IMAGE_EXTS = {
    ".png", ".jpg", ".jpeg", ".jfif", ".bmp", ".gif", ".webp",
    ".heic", ".heif", ".avif", ".tif", ".tiff", ".ico", ".svg", ".svgz",
}
SUPPORTED_OPEN_EXTS = SUPPORTED_IMAGE_EXTS | {".pdf", ".hwi"}
IMAGE_FILTER_PATTERNS = (
    "*.png *.jpg *.jpeg *.jfif *.bmp *.gif *.webp "
    "*.heic *.heif *.avif *.tif *.tiff *.ico *.svg *.svgz"
)
FILE_DIALOG_OPEN_FILTER = (
    f"対応ファイル ({IMAGE_FILTER_PATTERNS} *.pdf *.hwi);;"
    f"画像/PDF ({IMAGE_FILTER_PATTERNS} *.pdf);;"
    "iPhone・高効率画像 (*.heic *.heif *.avif *.webp);;"
    "スキャン/TIFF (*.tif *.tiff);;"
    "HandwrittenImage Projects (*.hwi)"
)
FILE_DIALOG_IMAGE_PDF_FILTER = (
    f"画像/PDF ({IMAGE_FILTER_PATTERNS} *.pdf);;"
    "iPhone・高効率画像 (*.heic *.heif *.avif *.webp);;"
    "スキャン/TIFF (*.tif *.tiff)"
)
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
    ("寸法・計測線", "dimension"),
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
SETTINGS_FILENAME = f"{APP_NAME}_settings.json"
SETTINGS_FORMAT_VERSION = 1
ALLOWED_PDF_NAV_WHEEL_MODES = ("none", "continuous", "edge", "alt", "always")
ALLOWED_PEN_STYLES = (Qt.PenStyle.SolidLine, Qt.PenStyle.DashLine, Qt.PenStyle.DotLine)
PDF_TEXT_ANNO_KINDS = ("marker", "underline", "strike", "redact")
PDF_TEXT_ANNO_LABELS = {
    "marker": "マーカー",
    "underline": "下線",
    "strike": "取消線",
    "redact": "目隠し",
}

"""共通ユーティリティ・画像/PDF処理・図形パス生成"""

import contextlib
import json
import math
import os
import re
import sys
import tempfile
from PyQt6 import sip
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from hmi_app.constants import APP_NAME, MAX_RECENT_FILES, SETTINGS_FILENAME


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


def create_progress_dialog(parent, title, label, maximum):
    """大きなPDF処理等で使用する日本語キャンセル対応の軽量進捗ダイアログを作成する"""
    from PyQt6.QtWidgets import QProgressDialog

    dlg = QProgressDialog(label, "キャンセル", 0, max(1, int(maximum)), parent)
    dlg.setWindowTitle(title)
    dlg.setWindowModality(Qt.WindowModality.WindowModal)
    dlg.setMinimumDuration(350)
    dlg.setAutoClose(True)
    dlg.setAutoReset(True)
    dlg.setMinimumWidth(360)
    return dlg

def _get_single_instance_inbox_dir():
    """複数プロセス起動時のファイル受け渡し用ローカルinboxディレクトリを返す"""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, APP_NAME, "inbox")

def _natural_sort_key(file_path):
    """ファイル名を大文字・小文字を区別せず自然順（例: 1, 2, 10）で並べるソートキーを返す"""
    base = os.path.basename(file_path).lower()
    parts = [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", base)]
    return (parts, file_path.lower())

def app_dir():
    """実行ファイル(.exe)またはスクリプト(.py)と同じフォルダを返す（_MEIPASS一時フォルダは使わない）"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resolve_app_dir():
    """app.app_dir がテスト等で差し替えられていればそちらを優先し、通常時は app_dir() を返す"""
    app_mod = sys.modules.get("app")
    custom = getattr(app_mod, "app_dir", None) if app_mod is not None else None
    if callable(custom) and custom is not app_dir:
        return custom()
    return app_dir()

def get_settings_file_path():
    """アプリと同じ場所に置く固有の設定ファイルパスを返す"""
    return os.path.join(resolve_app_dir(), SETTINGS_FILENAME)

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
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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
    if image is None or image.isNull():
        raise RuntimeError("無効な画像は変換できません。")
    byte_array = QByteArray()
    buffer = QBuffer(byte_array)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise RuntimeError("画像変換用バッファを開けませんでした。")
    try:
        ok = image.save(buffer, fmt, quality)
    finally:
        buffer.close()
    if not ok or byte_array.isEmpty():
        raise RuntimeError(f"画像の {fmt} エンコードに失敗しました。")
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
    try:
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
    finally:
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

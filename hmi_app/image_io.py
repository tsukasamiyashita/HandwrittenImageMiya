"""iPhone写真(.heic/.heif)・AVIF・WebP・TIFF(複数頁対応)・JFIF・ICO・SVG等の統合画像I/O

起動速度を維持するため、Pillow と pillow-heif は非Qt形式の読み書き時のみ遅延インポートします。
"""

import contextlib
import os
import tempfile

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QImageIOHandler, QImageReader, QPainter

_QT_NATIVE_READ_EXTS = {".png", ".jpg", ".jpeg", ".jfif", ".bmp", ".gif", ".ico", ".svg", ".svgz"}
_QT_NATIVE_WRITE_EXTS = {".png", ".jpg", ".jpeg", ".jfif", ".bmp"}
_PILLOW_WRITE_EXTS = {".webp", ".avif", ".tif", ".tiff", ".heic", ".heif"}
MULTIPAGE_IMAGE_EXTS = {".tif", ".tiff"}
HEIF_EXTS = {".heic", ".heif"}

_pillow_state = {"loaded": False, "Image": None, "ImageOps": None, "heif_ok": False, "heif_error": ""}


def _get_pillow(*, need_heif=False):
    """Pillow（および必要に応じて pillow-heif）を遅延ロードして返す"""
    if not _pillow_state["loaded"]:
        from PIL import Image, ImageOps

        _pillow_state["Image"] = Image
        _pillow_state["ImageOps"] = ImageOps
        _pillow_state["loaded"] = True

    if need_heif and not _pillow_state["heif_ok"]:
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
            _pillow_state["heif_ok"] = True
            _pillow_state["heif_error"] = ""
        except Exception as e:
            _pillow_state["heif_error"] = str(e)
            raise RuntimeError(
                "HEIC / HEIF（iPhone標準写真）の読み書きには「pillow-heif」が必要です。\n"
                f"詳細: {e}"
            ) from e

    return _pillow_state["Image"], _pillow_state["ImageOps"]


def is_heif_available():
    """現在の実行環境で HEIC / HEIF 読み書きが可能か判定する"""
    if _pillow_state["heif_ok"]:
        return True
    try:
        _get_pillow(need_heif=True)
        return True
    except Exception:
        return False


def pil_image_to_qimage(pil_img):
    """Pillow Image（EXIF補正済）を安全に独立バッファの QImage へ変換する"""
    _image_mod, ImageOps = _get_pillow()
    img = pil_img
    with contextlib.suppress(Exception):
        img = ImageOps.exif_transpose(img)

    # 16bitグレースケールTIFF等を8bitへ安全に正規化
    if img.mode in ("I;16", "I;16L", "I;16B", "I", "F"):
        try:
            extrema = img.getextrema()
            hi = float(extrema[1]) if extrema else 65535.0
            lo = float(extrema[0]) if extrema else 0.0
            if hi <= lo:
                img = img.point(lambda _v: 0).convert("L")
            elif hi <= 255.0 and lo >= 0.0:
                img = img.convert("L")
            else:
                span = hi - lo
                img = img.point(lambda v, _lo=lo, _s=span: int(max(0, min(255, round((float(v) - _lo) * 255.0 / _s))))).convert("L")
        except Exception:
            img = img.convert("L")
    elif img.mode == "P":
        has_tr = "transparency" in img.info
        img = img.convert("RGBA" if has_tr else "RGB")
    elif img.mode in ("LA", "PA", "RGBa"):
        img = img.convert("RGBA")
    elif img.mode == "1":
        img = img.convert("L")
    elif img.mode not in ("RGB", "RGBA", "L"):
        has_alpha = "A" in img.getbands()
        img = img.convert("RGBA" if has_alpha else "RGB")

    if img.mode == "RGBA":
        raw = img.tobytes("raw", "RGBA")
        qimg = QImage(raw, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888).copy()
    elif img.mode == "L":
        raw = img.tobytes("raw", "L")
        qimg = QImage(raw, img.width, img.height, img.width, QImage.Format.Format_Grayscale8).copy()
    else:
        if img.mode != "RGB":
            img = img.convert("RGB")
        raw = img.tobytes("raw", "RGB")
        qimg = QImage(raw, img.width, img.height, img.width * 3, QImage.Format.Format_RGB888).copy()

    if qimg.isNull():
        raise ValueError("画像の内部変換に失敗しました。")
    return qimg


def qimage_to_pil_image(qimg, *, force_rgb=False):
    """QImage をゼロ余分コピー経路（BGRX/BGRA/RGB直接参照）で高速・安全に Pillow Image へ変換する"""
    Image, _ = _get_pillow()
    if qimg is None or qimg.isNull():
        raise ValueError("空の画像は変換できません。")

    if force_rgb or not qimg.hasAlphaChannel():
        src = qimg
        if src.hasAlphaChannel():
            bg = QImage(src.size(), QImage.Format.Format_RGB32)
            bg.fill(Qt.GlobalColor.white)
            painter = QPainter(bg)
            try:
                painter.drawImage(0, 0, src)
            finally:
                painter.end()
            src = bg
        fmt = src.format()
        if fmt == QImage.Format.Format_RGB32:
            conv, raw_mode = src, "BGRX"
        elif fmt == QImage.Format.Format_RGB888:
            conv, raw_mode = src, "RGB"
        else:
            conv, raw_mode = src.convertToFormat(QImage.Format.Format_RGB888), "RGB"
        ptr = conv.constBits()
        ptr.setsize(conv.sizeInBytes())
        return Image.frombuffer("RGB", (conv.width(), conv.height()), ptr, "raw", raw_mode, conv.bytesPerLine(), 1).copy()

    fmt = qimg.format()
    if fmt == QImage.Format.Format_ARGB32:
        conv, raw_mode = qimg, "BGRA"
    elif fmt == QImage.Format.Format_RGBA8888:
        conv, raw_mode = qimg, "RGBA"
    else:
        conv, raw_mode = qimg.convertToFormat(QImage.Format.Format_RGBA8888), "RGBA"
    ptr = conv.constBits()
    ptr.setsize(conv.sizeInBytes())
    return Image.frombuffer("RGBA", (conv.width(), conv.height()), ptr, "raw", raw_mode, conv.bytesPerLine(), 1).copy()


def _flatten_alpha_on_white(img):
    if not img.hasAlphaChannel():
        return img
    bg = QImage(img.size(), QImage.Format.Format_RGB32)
    bg.fill(Qt.GlobalColor.white)
    painter = QPainter(bg)
    try:
        painter.drawImage(0, 0, img)
    finally:
        painter.end()
    return bg


def _load_with_pillow_with_count(file_path, page_index=0):
    ext = os.path.splitext(file_path)[1].lower()
    Image, _ = _get_pillow(need_heif=(ext in HEIF_EXTS))
    with Image.open(file_path) as im:
        n_frames = max(1, int(getattr(im, "n_frames", 1)))
        if page_index < 0 or page_index >= n_frames:
            raise IndexError(f"ページ番号が範囲外です: {page_index + 1} / {n_frames}")
        if n_frames > 1:
            im.seek(page_index)
        frame = im.copy()
    return pil_image_to_qimage(frame), n_frames


def _load_with_pillow(file_path, page_index=0):
    img, _ = _load_with_pillow_with_count(file_path, page_index=page_index)
    return img


def save_multipage_tiff_atomic(qimgs, file_path):
    """複数ページのQImageリストを1つの可逆圧縮TIFFへアトミック保存する"""
    if not qimgs:
        raise ValueError("保存するページがありません。")
    _get_pillow(need_heif=False)
    pil_frames = [qimage_to_pil_image(im, force_rgb=False) for im in qimgs]
    target_dir = os.path.dirname(os.path.abspath(file_path))
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix=".tif", dir=target_dir)
    os.close(fd)
    try:
        pil_frames[0].save(
            tmp_path,
            format="TIFF",
            save_all=True,
            append_images=pil_frames[1:],
            compression="tiff_deflate",
        )
        with open(tmp_path, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp_path, file_path)
    except Exception:
        with contextlib.suppress(OSError):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        raise


def load_qimage_with_page_count(file_path, page_index=0):
    """画像を1回だけ開いて (QImage, ページ数) を返す（複数ページTIFFの二重オープンを防止）"""
    ext = os.path.splitext(file_path)[1].lower()
    if ext in _QT_NATIVE_READ_EXTS and page_index == 0:
        reader = QImageReader(file_path)
        reader.setAutoTransform(True)
        # SVG等で極端に小さい/巨大な論理サイズを安全かつ見やすい解像度(1024〜4096px)へ調整する
        if ext in (".svg", ".svgz"):
            sz = reader.size()
            max_side = max(sz.width(), sz.height()) if sz.isValid() else 0
            if 0 < max_side < 1024:
                reader.setScaledSize(sz * (1024.0 / max_side))
            elif max_side > 4096:
                reader.setScaledSize(sz * (4096.0 / max_side))
        img = reader.read()
        if not img.isNull():
            return img, 1
        qt_err = reader.errorString() or "読み込み失敗"
        if ext in (".svg", ".svgz"):
            raise ValueError(f"SVG画像を読み込めませんでした ({os.path.basename(file_path)}): {qt_err}")
        # CMYK JPEG や特殊なPNG等は Pillow へフォールバック
        try:
            return _load_with_pillow_with_count(file_path, page_index=page_index)
        except Exception:
            raise ValueError(f"画像を読み込めませんでした ({os.path.basename(file_path)}): {qt_err}") from None

    return _load_with_pillow_with_count(file_path, page_index=page_index)


def load_qimage_any(file_path, page_index=0):
    """あらゆる対応画像形式（HEIC/HEIF/AVIF/WebP/TIFF/JFIF/ICO/SVG/PNG/JPG/BMP/GIF）をEXIF補正付きで読み込む"""
    img, _ = load_qimage_with_page_count(file_path, page_index=page_index)
    return img


def get_image_page_count(file_path):
    """画像のページ数（複数ページTIFF対応、通常画像は1）を高速に返す"""
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in MULTIPAGE_IMAGE_EXTS:
        return 1
    try:
        Image, _ = _get_pillow(need_heif=False)
        with Image.open(file_path) as im:
            return max(1, int(getattr(im, "n_frames", 1)))
    except Exception:
        return 1


def inspect_image_header(file_path):
    """画素全体を展開せずに画像の幅・高さ・ページ数を高速取得する"""
    ext = os.path.splitext(file_path)[1].lower()
    if ext in _QT_NATIVE_READ_EXTS:
        reader = QImageReader(file_path)
        reader.setAutoTransform(True)
        sz = reader.size()
        if sz.isValid() and sz.width() > 0 and sz.height() > 0:
            w, h = sz.width(), sz.height()
            if reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
                w, h = h, w
            return w, h, 1
    try:
        Image, _ = _get_pillow(need_heif=(ext in HEIF_EXTS))
        with Image.open(file_path) as im:
            w, h = im.size
            n_frames = max(1, int(getattr(im, "n_frames", 1)))
            orient = None
            with contextlib.suppress(Exception):
                exif = im.getexif()
                if exif:
                    orient = exif.get(274)
            if orient in (5, 6, 7, 8):
                w, h = h, w
            return int(w), int(h), n_frames
    except Exception:
        return 0, 0, 1


def iter_image_pages_qimages(file_path, page_indices=None):
    """単一画像または複数ページTIFFを1回だけ開き、1ページずつ省メモリで (idx, total, QImage) を返す"""
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in MULTIPAGE_IMAGE_EXTS:
        yield 0, 1, load_qimage_any(file_path, page_index=0)
        return
    Image, _ = _get_pillow(need_heif=False)
    with Image.open(file_path) as im:
        n_frames = max(1, int(getattr(im, "n_frames", 1)))
        if callable(page_indices):
            indices = list(page_indices(n_frames))
        elif page_indices is None:
            indices = list(range(n_frames))
        else:
            indices = list(page_indices)
        total = len(indices)
        for pos, idx in enumerate(indices):
            if idx < 0 or idx >= n_frames:
                raise IndexError(f"ページ番号が範囲外です: {idx + 1} / {n_frames}")
            if n_frames > 1:
                im.seek(idx)
            yield pos, total, pil_image_to_qimage(im.copy())


def load_image_pages_qimages(file_path, page_indices=None):
    """単一画像または複数ページTIFFの指定ページを QImage リストで返す"""
    return [img for _pos, _total, img in iter_image_pages_qimages(file_path, page_indices=page_indices)]


def save_qimage_any_atomic(qimg, file_path, ext=None, *, jpeg_quality=92):
    """対応する画像形式（JPG/JPEG/JFIF/PNG/BMP/WebP/AVIF/TIFF/HEIC/HEIF）でアトミック保存する"""
    ext_l = str(ext if ext is not None else os.path.splitext(file_path)[1]).lower()
    if ext_l and not ext_l.startswith("."):
        ext_l = f".{ext_l}"
    q = max(20, min(95, int(jpeg_quality)))

    target_dir = os.path.dirname(os.path.abspath(file_path))
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix=ext_l or ".png", dir=target_dir)
    os.close(fd)
    try:
        if ext_l in _QT_NATIVE_WRITE_EXTS:
            out_img = qimg
            if ext_l in (".jpg", ".jpeg", ".jfif"):
                fmt, qt_q = "JPEG", q
                out_img = _flatten_alpha_on_white(qimg)
            elif ext_l == ".bmp":
                fmt, qt_q = "BMP", -1
                out_img = _flatten_alpha_on_white(qimg)
            else:
                fmt, qt_q = "PNG", 0
            if not out_img.save(tmp_path, fmt, qt_q):
                raise RuntimeError(f"画像の保存に失敗しました: {os.path.basename(file_path)}")
        elif ext_l in _PILLOW_WRITE_EXTS:
            _get_pillow(need_heif=(ext_l in HEIF_EXTS))
            if ext_l == ".webp":
                pil_im = qimage_to_pil_image(qimg, force_rgb=False)
                pil_im.save(tmp_path, format="WEBP", quality=q, method=4)
            elif ext_l == ".avif":
                pil_im = qimage_to_pil_image(qimg, force_rgb=False)
                pil_im.save(tmp_path, format="AVIF", quality=q)
            elif ext_l in (".tif", ".tiff"):
                pil_im = qimage_to_pil_image(qimg, force_rgb=False)
                pil_im.save(tmp_path, format="TIFF", compression="tiff_deflate")
            elif ext_l in HEIF_EXTS:
                pil_im = qimage_to_pil_image(qimg, force_rgb=True)
                pil_im.save(tmp_path, format="HEIF", quality=q)
        else:
            if not qimg.save(tmp_path):
                raise RuntimeError(f"画像の保存に失敗しました（未対応の書き込み形式: {ext_l}）")

        with open(tmp_path, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp_path, file_path)
    except Exception:
        with contextlib.suppress(OSError):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        raise

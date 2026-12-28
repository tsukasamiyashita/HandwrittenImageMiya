"""PDF・JPEG・その他画像ファイルの回転・反転・分割・抽出・並べ替え・結合・変換ツール"""

import contextlib
import os
import re
import subprocess
import sys
import tempfile

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QImage, QPainter, QPixmap, QTransform
from PyQt6.QtWidgets import (
    QAbstractItemView,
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
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from hmi_app.constants import FILE_DIALOG_IMAGE_PDF_FILTER, SUPPORTED_IMAGE_EXTS
from hmi_app.helpers import (
    _calc_pdf_page_pixel_size,
    _get_pymupdf,
    _natural_sort_key,
    qimage_to_bytes,
)
from hmi_app.image_io import (
    MULTIPAGE_IMAGE_EXTS,
    inspect_image_header,
    iter_image_pages_qimages,
    load_qimage_any,
    save_multipage_tiff_atomic,
    save_qimage_any_atomic,
)
from hmi_app.save_options import format_file_size

SUPPORTED_TOOL_EXTS = SUPPORTED_IMAGE_EXTS | {".pdf"}
_WRITABLE_IMAGE_EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".webp", ".avif", ".tif", ".tiff", ".heic", ".heif"}
_MAX_MERGED_IMAGE_DIM = 16384
_INVALID_NAME_RE = re.compile(r'[\\/:*?"<>|]+')
_FULLWIDTH_TRANS = str.maketrans("０１２３４５６７８９－ー―−，、", "0123456789----,,")

ROTATION_CHOICES = [
    ("変更なし (0°)", 0),
    ("右に 90°", 90),
    ("左に 90°", -90),
    ("180° 回転", 180),
]

FLIP_CHOICES = [
    ("なし", "none"),
    ("左右反転", "horizontal"),
    ("上下反転", "vertical"),
]

BATCH_FORMAT_CHOICES = [
    ("元の形式のまま（GIF/ICO/SVG→PNG）", "keep"),
    ("PDF文書 (.pdf)", ".pdf"),
    ("JPEG画像 (.jpg)", ".jpg"),
    ("PNG画像 (.png)", ".png"),
    ("WebP画像 (.webp)", ".webp"),
    ("TIFF画像 (.tif)", ".tif"),
    ("AVIF画像 (.avif)", ".avif"),
    ("HEIC画像 / iPhone (.heic)", ".heic"),
    ("BMP画像 (.bmp)", ".bmp"),
]

FILE_OPEN_FILTER = FILE_DIALOG_IMAGE_PDF_FILTER

PDF_DPI_CHOICES = [72, 96, 120, 150, 200, 300]


def _sanitize_stem(name, fallback="output"):
    stem = _INVALID_NAME_RE.sub("_", str(name or "")).strip(" .")
    return stem or fallback


def _unique_output_path(folder, stem, ext, *, reserved=None):
    clean_ext = ext if str(ext).startswith(".") else f".{ext}"
    clean_ext = clean_ext.lower()
    safe_stem = _sanitize_stem(stem)
    os.makedirs(folder, exist_ok=True)
    reserved_norm = reserved if reserved is not None else set()
    candidate = os.path.join(folder, f"{safe_stem}{clean_ext}")
    norm = os.path.normcase(os.path.abspath(candidate))
    if not os.path.exists(candidate) and norm not in reserved_norm:
        reserved_norm.add(norm)
        return candidate
    idx = 2
    while True:
        candidate = os.path.join(folder, f"{safe_stem}_{idx}{clean_ext}")
        norm = os.path.normcase(os.path.abspath(candidate))
        if not os.path.exists(candidate) and norm not in reserved_norm:
            reserved_norm.add(norm)
            return candidate
        idx += 1


def _reveal_in_explorer(target_path, *, select_file=True):
    if sys.platform != "win32" or not target_path or not os.path.exists(target_path):
        return False
    norm_path = os.path.normpath(os.path.abspath(target_path))
    with contextlib.suppress(Exception):
        if select_file and os.path.isfile(norm_path):
            subprocess.Popen(f'explorer.exe /select,"{norm_path}"')
        else:
            folder = norm_path if os.path.isdir(norm_path) else os.path.dirname(norm_path)
            subprocess.Popen(f'explorer.exe "{folder}"')
        return True
    return False


def parse_page_spec(text, total_pages, *, preserve_order=True):
    """ページ範囲文字列（例: '1-3, 5'、空欄や'すべて'で全ページ、全角対応）を0始まりリストへ変換する"""
    if total_pages <= 0:
        raise ValueError("対象のページがありません。")
    raw = str(text or "").translate(_FULLWIDTH_TRANS).strip()
    if not raw or raw.lower() in ("all", "すべて", "全ページ"):
        return list(range(total_pages))

    result = []
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            bounds = token.split("-")
            if len(bounds) != 2 or not bounds[0].strip() or not bounds[1].strip():
                raise ValueError(f"ページ範囲の指定が正しくありません: 「{token}」")
            start_s, end_s = bounds[0].strip(), bounds[1].strip()
            if not (re.fullmatch(r"\d+", start_s) and re.fullmatch(r"\d+", end_s)):
                raise ValueError(f"数字で指定してください: 「{token}」")
            start_i, end_i = int(start_s), int(end_s)
            if start_i < 1 or end_i < 1 or start_i > total_pages or end_i > total_pages:
                raise ValueError(f"ページ番号は 1〜{total_pages} の範囲で指定してください。")
            if start_i <= end_i:
                result.extend(range(start_i - 1, end_i))
            elif preserve_order:
                result.extend(range(start_i - 1, end_i - 2, -1))
            else:
                raise ValueError(f"開始ページが終了ページより大きいです: 「{token}」")
        else:
            if not re.fullmatch(r"\d+", token):
                raise ValueError(f"数字で指定してください: 「{token}」")
            page_i = int(token)
            if page_i < 1 or page_i > total_pages:
                raise ValueError(f"ページ番号は 1〜{total_pages} の範囲で指定してください。")
            result.append(page_i - 1)

    if not result:
        raise ValueError(f"ページ番号を入力してください（例: 1-{total_pages}）。")
    if preserve_order:
        return result
    return sorted(set(result))


def _open_pdf_safe(file_path, password_provider=None):
    """パスワード保護にも対応した安全なPDFオープン（失敗・キャンセル時は例外送出＆確実にclose）"""
    doc = _get_pymupdf().open(file_path)
    ok_hand_off = False
    try:
        if doc.needs_pass:
            if password_provider is None:
                raise PermissionError(f"パスワード保護されたPDFです: {os.path.basename(file_path)}")
            while doc.needs_pass:
                pw = password_provider(file_path)
                if pw is None:
                    raise PermissionError(f"パスワード入力がキャンセルされました: {os.path.basename(file_path)}")
                if doc.authenticate(pw):
                    break
                if not hasattr(password_provider, "allow_retry"):
                    raise PermissionError(f"パスワードが正しくありません: {os.path.basename(file_path)}")
        if len(doc) == 0:
            raise ValueError(f"ページが含まれていないPDFです: {os.path.basename(file_path)}")
        ok_hand_off = True
        return doc
    finally:
        if not ok_hand_off:
            with contextlib.suppress(Exception):
                doc.close()


def _load_qimage_auto(file_path):
    """EXIFの回転情報を反映してあらゆる対応画像をQImageへ読み込む"""
    return load_qimage_any(file_path, page_index=0)


def _transform_qimage(img, rotation_deg=0, flip_mode="none"):
    """QImageへ回転（90°単位等）と左右/上下反転を適用する"""
    if img is None or img.isNull():
        return img
    out = img
    rot = int(rotation_deg) % 360
    if rot:
        t_rot = QTransform()
        t_rot.rotate(float(rot))
        out = out.transformed(t_rot, Qt.TransformationMode.SmoothTransformation)
    flip = str(flip_mode or "none").lower()
    if flip in ("horizontal", "vertical", "both"):
        sx = -1.0 if flip in ("horizontal", "both") else 1.0
        sy = -1.0 if flip in ("vertical", "both") else 1.0
        t_flip = QTransform()
        t_flip.scale(sx, sy)
        out = out.transformed(t_flip, Qt.TransformationMode.SmoothTransformation)
    return out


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


def _save_qimage_atomic_ext(img, file_path, ext, jpeg_quality=92):
    save_qimage_any_atomic(img, file_path, ext, jpeg_quality=jpeg_quality)


def _save_pdf_atomic(out_doc, file_path):
    target_dir = os.path.dirname(os.path.abspath(file_path))
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix=".pdf", dir=target_dir)
    os.close(fd)
    try:
        out_doc.save(tmp_path, deflate=True, garbage=4, clean=True)
        out_doc.close()
        with open(tmp_path, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp_path, file_path)
    except Exception:
        with contextlib.suppress(OSError):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        raise


def _render_pdf_page_to_qimage(page, dpi=150, max_dim=3600):
    _, _, zoom = _calc_pdf_page_pixel_size(page, target_dpi=dpi, max_dim=max_dim)
    pix = page.get_pixmap(matrix=_get_pymupdf().Matrix(zoom, zoom), alpha=False)
    if pix.width <= 0 or pix.height <= 0:
        raise RuntimeError("PDFページの画像化に失敗しました。")
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
    if img.isNull():
        raise RuntimeError("PDFページの画像変換に失敗しました。")
    return img


def _insert_qimage_as_pdf_page(out_doc, img, rotation_deg=0, flip_mode="none", jpeg_quality=92):
    proc = _transform_qimage(img, rotation_deg=rotation_deg, flip_mode=flip_mode)
    proc = _flatten_alpha_on_white(proc)
    q = max(20, min(95, int(jpeg_quality)))
    img_bytes = qimage_to_bytes(proc, "JPEG", q)
    new_page = out_doc.new_page(width=float(max(1, proc.width())), height=float(max(1, proc.height())))
    new_page.insert_image(new_page.rect, stream=img_bytes)


def inspect_media_file(file_path, password_provider=None):
    """ファイル形式・容量・ページ数または画像解像度を高速に取得する"""
    ext = os.path.splitext(file_path)[1].lower()
    size_bytes = 0
    with contextlib.suppress(OSError):
        size_bytes = os.path.getsize(file_path)
    if ext == ".pdf":
        doc = _open_pdf_safe(file_path, password_provider=password_provider)
        try:
            pages = len(doc)
            r = doc.load_page(0).rect
            return {
                "path": file_path,
                "ext": ext,
                "size_bytes": size_bytes,
                "pages": pages,
                "width": round(float(r.width)),
                "height": round(float(r.height)),
                "summary": f"PDF / 全{pages}ページ / {format_file_size(size_bytes)}",
            }
        finally:
            doc.close()
    w, h, pages = inspect_image_header(file_path)
    dim_txt = f"{w}×{h}px / " if (w > 0 and h > 0) else ""
    page_txt = f"全{pages}ページ / " if pages > 1 else ""
    return {
        "path": file_path,
        "ext": ext,
        "size_bytes": size_bytes,
        "pages": pages,
        "width": w,
        "height": h,
        "summary": f"{ext.upper().lstrip('.')} / {page_txt}{dim_txt}{format_file_size(size_bytes)}",
    }


def merge_files_to_pdf(
    entries,
    output_path,
    *,
    jpeg_quality=92,
    password_provider=None,
    progress_cb=None,
    before_replace_cb=None,
):
    """複数のPDF・画像ファイルを指定順序・ページ範囲・回転で1つのPDFに結合する（PDFはベクター維持）"""
    if not entries:
        raise ValueError("結合するファイルを追加してください。")
    pdf_mod = _get_pymupdf()
    out_doc = pdf_mod.open()
    total_pages = 0
    try:
        total_entries = len(entries)
        for idx, entry in enumerate(entries):
            path = entry["path"]
            ext = os.path.splitext(path)[1].lower()
            rot = int(entry.get("rotation_deg", 0)) % 360
            flip = entry.get("flip_mode", "none")
            prange = entry.get("page_range", "")

            if ext == ".pdf":
                src = _open_pdf_safe(path, password_provider=password_provider)
                try:
                    page_indices = parse_page_spec(prange, len(src), preserve_order=True)
                    for p_idx in page_indices:
                        out_doc.insert_pdf(src, from_page=p_idx, to_page=p_idx)
                        if rot:
                            pg = out_doc.load_page(len(out_doc) - 1)
                            pg.set_rotation((pg.rotation + rot) % 360)
                        total_pages += 1
                finally:
                    src.close()
            elif ext in MULTIPAGE_IMAGE_EXTS:
                for _pos, _tot, img in iter_image_pages_qimages(
                    path,
                    page_indices=lambda n, _pr=prange: parse_page_spec(_pr, n, preserve_order=True),
                ):
                    _insert_qimage_as_pdf_page(out_doc, img, rotation_deg=rot, flip_mode=flip, jpeg_quality=jpeg_quality)
                    total_pages += 1
            else:
                img = _load_qimage_auto(path)
                _insert_qimage_as_pdf_page(out_doc, img, rotation_deg=rot, flip_mode=flip, jpeg_quality=jpeg_quality)
                total_pages += 1

            if progress_cb is not None:
                progress_cb(idx + 1, total_entries, os.path.basename(path))

        if total_pages == 0:
            raise ValueError("結合対象となるページがありません。")

        if before_replace_cb is not None:
            before_replace_cb(output_path)
        _save_pdf_atomic(out_doc, output_path)
        out_doc = None
        return total_pages
    finally:
        if out_doc is not None and not getattr(out_doc, "is_closed", False):
            out_doc.close()


def merge_files_to_image(
    entries,
    output_path,
    *,
    direction="vertical",
    match_size=True,
    spacing=0,
    pdf_dpi=150,
    jpeg_quality=92,
    password_provider=None,
):
    """複数の画像・PDFページを縦または横に1枚の画像（JPG/PNG/BMP）へ連結する"""
    if not entries:
        raise ValueError("連結するファイルを追加してください。")
    images = []
    for entry in entries:
        path = entry["path"]
        ext = os.path.splitext(path)[1].lower()
        rot = int(entry.get("rotation_deg", 0)) % 360
        flip = entry.get("flip_mode", "none")
        prange = entry.get("page_range", "")

        if ext == ".pdf":
            src = _open_pdf_safe(path, password_provider=password_provider)
            try:
                page_indices = parse_page_spec(prange, len(src), preserve_order=True)
                for p_idx in page_indices:
                    im = _render_pdf_page_to_qimage(src.load_page(p_idx), dpi=pdf_dpi)
                    images.append(_transform_qimage(im, rotation_deg=rot, flip_mode=flip))
            finally:
                src.close()
        elif ext in MULTIPAGE_IMAGE_EXTS:
            for _pos, _tot, im in iter_image_pages_qimages(
                path,
                page_indices=lambda n, _pr=prange: parse_page_spec(_pr, n, preserve_order=True),
            ):
                images.append(_transform_qimage(im, rotation_deg=rot, flip_mode=flip))
        else:
            im = _load_qimage_auto(path)
            images.append(_transform_qimage(im, rotation_deg=rot, flip_mode=flip))

    if not images:
        raise ValueError("連結できる画像がありません。")

    is_horiz = direction == "horizontal"
    gap = max(0, int(spacing))
    scaled = []
    if match_size:
        target_cross = max(im.height() if is_horiz else im.width() for im in images)
        target_cross = max(1, min(_MAX_MERGED_IMAGE_DIM, target_cross))
        for im in images:
            if is_horiz and im.height() != target_cross:
                scaled.append(im.scaledToHeight(target_cross, Qt.TransformationMode.SmoothTransformation))
            elif (not is_horiz) and im.width() != target_cross:
                scaled.append(im.scaledToWidth(target_cross, Qt.TransformationMode.SmoothTransformation))
            else:
                scaled.append(im)
    else:
        scaled = images

    if is_horiz:
        total_w = sum(im.width() for im in scaled) + gap * max(0, len(scaled) - 1)
        total_h = max(im.height() for im in scaled)
    else:
        total_w = max(im.width() for im in scaled)
        total_h = sum(im.height() for im in scaled) + gap * max(0, len(scaled) - 1)

    if total_w > _MAX_MERGED_IMAGE_DIM or total_h > _MAX_MERGED_IMAGE_DIM:
        raise ValueError(
            f"連結後の画像サイズ（{total_w}×{total_h} px）が大きすぎます。\n"
            f"{_MAX_MERGED_IMAGE_DIM} px 以下になるよう解像度（DPI）を下げるか、「1つのPDFに結合」をご利用ください。"
        )

    out_ext = os.path.splitext(output_path)[1].lower()
    bg_color = Qt.GlobalColor.transparent if out_ext == ".png" else Qt.GlobalColor.white
    canvas = QImage(total_w, total_h, QImage.Format.Format_ARGB32)
    canvas.fill(bg_color)
    painter = QPainter(canvas)
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pos = 0
        for im in scaled:
            if is_horiz:
                y = (total_h - im.height()) // 2
                painter.drawImage(pos, y, im)
                pos += im.width() + gap
            else:
                x = (total_w - im.width()) // 2
                painter.drawImage(x, pos, im)
                pos += im.height() + gap
    finally:
        painter.end()

    _save_qimage_atomic_ext(canvas, output_path, out_ext, jpeg_quality=jpeg_quality)
    return len(scaled), total_w, total_h


def split_pdf_pages(
    pdf_path,
    page_specs,
    output_mode,
    output_target,
    *,
    chunk_size=1,
    prefix="",
    image_ext=".jpg",
    pdf_dpi=150,
    jpeg_quality=92,
    password_provider=None,
    progress_cb=None,
    overwrite_existing=False,
    before_replace_cb=None,
):
    """PDFをページ単位・指定枚数単位・抽出・並べ替え/回転・画像書き出しで処理する"""
    if not page_specs:
        raise ValueError("出力対象のページがありません。")
    pdf_mod = _get_pymupdf()
    src = _open_pdf_safe(pdf_path, password_provider=password_provider)
    created = []
    reserved = set()
    base_prefix = _sanitize_stem(prefix or os.path.splitext(os.path.basename(pdf_path))[0], fallback="split")
    total_src = len(src)

    try:
        valid_specs = []
        for orig_idx, delta_rot in page_specs:
            idx = int(orig_idx)
            if idx < 0 or idx >= total_src:
                raise ValueError(f"ページ番号が範囲外です: {idx + 1}")
            valid_specs.append((idx, int(delta_rot) % 360))

        if output_mode in ("extract", "organize"):
            out_doc = pdf_mod.open()
            try:
                for step, (idx, rot) in enumerate(valid_specs):
                    out_doc.insert_pdf(src, from_page=idx, to_page=idx)
                    if rot:
                        pg = out_doc.load_page(len(out_doc) - 1)
                        pg.set_rotation((pg.rotation + rot) % 360)
                    if progress_cb is not None:
                        progress_cb(step + 1, len(valid_specs), f"{idx + 1}ページ")
                src.close()
                src = None
                if before_replace_cb is not None:
                    before_replace_cb(output_target)
                _save_pdf_atomic(out_doc, output_target)
                out_doc = None
                created.append(output_target)
            finally:
                if out_doc is not None and not getattr(out_doc, "is_closed", False):
                    out_doc.close()

        elif output_mode == "per_page":
            os.makedirs(output_target, exist_ok=True)
            pad = max(2, len(str(len(valid_specs))))
            for seq, (idx, rot) in enumerate(valid_specs, start=1):
                stem = f"{base_prefix}_p{seq:0{pad}d}"
                out_path = os.path.join(output_target, f"{stem}.pdf") if overwrite_existing else _unique_output_path(output_target, stem, ".pdf", reserved=reserved)
                out_doc = pdf_mod.open()
                try:
                    out_doc.insert_pdf(src, from_page=idx, to_page=idx)
                    if rot:
                        pg = out_doc.load_page(0)
                        pg.set_rotation((pg.rotation + rot) % 360)
                    _save_pdf_atomic(out_doc, out_path)
                    out_doc = None
                finally:
                    if out_doc is not None and not getattr(out_doc, "is_closed", False):
                        out_doc.close()
                created.append(out_path)
                if progress_cb is not None:
                    progress_cb(seq, len(valid_specs), os.path.basename(out_path))

        elif output_mode == "chunk":
            os.makedirs(output_target, exist_ok=True)
            step_n = max(1, int(chunk_size))
            groups = [valid_specs[i:i + step_n] for i in range(0, len(valid_specs), step_n)]
            pad = max(2, len(str(len(groups))))
            for g_idx, grp in enumerate(groups, start=1):
                start_seq = (g_idx - 1) * step_n + 1
                end_seq = start_seq + len(grp) - 1
                range_lbl = f"p{start_seq}" if start_seq == end_seq else f"p{start_seq}-{end_seq}"
                stem = f"{base_prefix}_{g_idx:0{pad}d}_{range_lbl}"
                out_path = os.path.join(output_target, f"{stem}.pdf") if overwrite_existing else _unique_output_path(output_target, stem, ".pdf", reserved=reserved)
                out_doc = pdf_mod.open()
                try:
                    for idx, rot in grp:
                        out_doc.insert_pdf(src, from_page=idx, to_page=idx)
                        if rot:
                            pg = out_doc.load_page(len(out_doc) - 1)
                            pg.set_rotation((pg.rotation + rot) % 360)
                    _save_pdf_atomic(out_doc, out_path)
                    out_doc = None
                finally:
                    if out_doc is not None and not getattr(out_doc, "is_closed", False):
                        out_doc.close()
                created.append(out_path)
                if progress_cb is not None:
                    progress_cb(g_idx, len(groups), os.path.basename(out_path))

        elif output_mode == "images":
            os.makedirs(output_target, exist_ok=True)
            ext_l = image_ext if str(image_ext).startswith(".") else f".{image_ext}"
            ext_l = ext_l.lower()
            if ext_l not in (".jpg", ".png"):
                ext_l = ".jpg"
            pad = max(2, len(str(len(valid_specs))))
            for seq, (idx, rot) in enumerate(valid_specs, start=1):
                stem = f"{base_prefix}_p{seq:0{pad}d}"
                out_path = os.path.join(output_target, f"{stem}{ext_l}") if overwrite_existing else _unique_output_path(output_target, stem, ext_l, reserved=reserved)
                im = _render_pdf_page_to_qimage(src.load_page(idx), dpi=pdf_dpi)
                im = _transform_qimage(im, rotation_deg=rot)
                _save_qimage_atomic_ext(im, out_path, ext_l, jpeg_quality=jpeg_quality)
                created.append(out_path)
                if progress_cb is not None:
                    progress_cb(seq, len(valid_specs), os.path.basename(out_path))
        else:
            raise ValueError(f"未対応の出力モードです: {output_mode}")

        return created
    finally:
        if src is not None and not getattr(src, "is_closed", False):
            src.close()


def batch_transform_files(
    file_paths,
    output_dir,
    *,
    rotation_deg=0,
    flip_mode="none",
    output_format="keep",
    suffix="_処理済",
    pdf_dpi=150,
    jpeg_quality=92,
    password_provider=None,
    is_protected_fn=None,
    overwrite_existing=False,
    progress_cb=None,
):
    """複数のPDF・画像ファイルを一括で回転・反転・形式変換して保存する"""
    if not file_paths:
        raise ValueError("処理するファイルを追加してください。")
    os.makedirs(output_dir, exist_ok=True)
    rot = int(rotation_deg) % 360
    flip = str(flip_mode or "none").lower()
    fmt = str(output_format or "keep").lower()
    suf = _INVALID_NAME_RE.sub("_", str(suffix or ""))

    succeeded = []
    skipped = []
    failed = []
    notes = []
    reserved = set()
    noted_non_writable = False
    noted_pdf_flip = False
    pdf_mod = None
    total = len(file_paths)

    for idx, src_path in enumerate(file_paths, start=1):
        base_name = os.path.basename(src_path)
        stem, src_ext = os.path.splitext(base_name)
        src_ext = src_ext.lower()
        try:
            if not os.path.exists(src_path):
                skipped.append((src_path, "ファイルが見つかりません"))
                continue
            if src_ext not in SUPPORTED_TOOL_EXTS:
                skipped.append((src_path, f"未対応形式 ({src_ext})"))
                continue

            if fmt == "keep":
                if src_ext == ".pdf":
                    target_ext = ".pdf"
                elif src_ext in _WRITABLE_IMAGE_EXTS:
                    target_ext = src_ext
                else:
                    target_ext = ".png"
                    if not noted_non_writable:
                        notes.append("GIF / ICO / SVG は形式維持での書き出しに非対応のため PNG (.png) で保存しました。")
                        noted_non_writable = True
            else:
                target_ext = fmt

            out_stem = f"{stem}{suf}" if suf else stem
            outs = []

            if src_ext == ".pdf" and target_ext == ".pdf":
                if flip != "none" and not noted_pdf_flip:
                    notes.append("PDF同士の処理ではベクター品質を保つため回転のみ適用し、反転は画像出力時のみ適用されます。")
                    noted_pdf_flip = True
                out_path = os.path.join(output_dir, f"{_sanitize_stem(out_stem)}.pdf")
                if not overwrite_existing:
                    out_path = _unique_output_path(output_dir, out_stem, ".pdf", reserved=reserved)
                elif is_protected_fn is not None and is_protected_fn(out_path):
                    skipped.append((src_path, "上書き禁止中のタブと同一パスのためスキップ"))
                    continue
                if pdf_mod is None:
                    pdf_mod = _get_pymupdf()
                src_doc = _open_pdf_safe(src_path, password_provider=password_provider)
                out_doc = pdf_mod.open()
                try:
                    for p_i in range(len(src_doc)):
                        out_doc.insert_pdf(src_doc, from_page=p_i, to_page=p_i)
                        if rot:
                            pg = out_doc.load_page(p_i)
                            pg.set_rotation((pg.rotation + rot) % 360)
                    src_doc.close()
                    src_doc = None
                    _save_pdf_atomic(out_doc, out_path)
                    out_doc = None
                finally:
                    if src_doc is not None and not getattr(src_doc, "is_closed", False):
                        src_doc.close()
                    if out_doc is not None and not getattr(out_doc, "is_closed", False):
                        out_doc.close()
                outs.append(out_path)

            elif src_ext == ".pdf" and target_ext != ".pdf":
                src_doc = _open_pdf_safe(src_path, password_provider=password_provider)
                try:
                    n_pages = len(src_doc)
                    pad = max(2, len(str(n_pages)))
                    planned = []
                    protected_hit = False
                    for p_i in range(n_pages):
                        p_stem = out_stem if n_pages == 1 else f"{out_stem}_p{p_i + 1:0{pad}d}"
                        out_path = os.path.join(output_dir, f"{_sanitize_stem(p_stem)}{target_ext}")
                        if not overwrite_existing:
                            out_path = _unique_output_path(output_dir, p_stem, target_ext, reserved=reserved)
                        elif is_protected_fn is not None and is_protected_fn(out_path):
                            protected_hit = True
                            break
                        planned.append((p_i, out_path))
                    if protected_hit:
                        skipped.append((src_path, "上書き禁止中のタブと同一パスのためスキップ"))
                        continue
                    for p_i, out_path in planned:
                        im = _render_pdf_page_to_qimage(src_doc.load_page(p_i), dpi=pdf_dpi)
                        im = _transform_qimage(im, rotation_deg=rot, flip_mode=flip)
                        _save_qimage_atomic_ext(im, out_path, target_ext, jpeg_quality=jpeg_quality)
                        outs.append(out_path)
                finally:
                    src_doc.close()

            elif src_ext in SUPPORTED_IMAGE_EXTS and target_ext == ".pdf":
                out_path = os.path.join(output_dir, f"{_sanitize_stem(out_stem)}.pdf")
                if not overwrite_existing:
                    out_path = _unique_output_path(output_dir, out_stem, ".pdf", reserved=reserved)
                elif is_protected_fn is not None and is_protected_fn(out_path):
                    skipped.append((src_path, "上書き禁止中のタブと同一パスのためスキップ"))
                    continue
                if pdf_mod is None:
                    pdf_mod = _get_pymupdf()
                out_doc = pdf_mod.open()
                try:
                    for _pos, _tot, img in iter_image_pages_qimages(src_path):
                        _insert_qimage_as_pdf_page(out_doc, img, rotation_deg=rot, flip_mode=flip, jpeg_quality=jpeg_quality)
                    _save_pdf_atomic(out_doc, out_path)
                    out_doc = None
                finally:
                    if out_doc is not None and not getattr(out_doc, "is_closed", False):
                        out_doc.close()
                outs.append(out_path)

            else:
                out_ext = ".jpg" if target_ext == ".jpeg" else target_ext
                if src_ext in MULTIPAGE_IMAGE_EXTS and target_ext in MULTIPAGE_IMAGE_EXTS:
                    out_path = os.path.join(output_dir, f"{_sanitize_stem(out_stem)}{out_ext}")
                    if not overwrite_existing:
                        out_path = _unique_output_path(output_dir, out_stem, out_ext, reserved=reserved)
                    elif is_protected_fn is not None and is_protected_fn(out_path):
                        skipped.append((src_path, "上書き禁止中のタブと同一パスのためスキップ"))
                        continue
                    imgs = [_transform_qimage(im, rotation_deg=rot, flip_mode=flip) for _pos, _tot, im in iter_image_pages_qimages(src_path)]
                    save_multipage_tiff_atomic(imgs, out_path)
                    outs.append(out_path)
                elif src_ext in MULTIPAGE_IMAGE_EXTS and target_ext not in MULTIPAGE_IMAGE_EXTS:
                    if overwrite_existing and is_protected_fn is not None:
                        _, _, n_check = inspect_image_header(src_path)
                        pad_c = max(2, len(str(n_check)))
                        if any(
                            is_protected_fn(os.path.join(output_dir, f"{_sanitize_stem(out_stem if n_check == 1 else f'{out_stem}_p{k + 1:0{pad_c}d}')}{out_ext}"))
                            for k in range(n_check)
                        ):
                            skipped.append((src_path, "上書き禁止中のタブと同一パスのためスキップ"))
                            continue
                    for pos, n_pages, img in iter_image_pages_qimages(src_path):
                        pad = max(2, len(str(n_pages)))
                        p_stem = out_stem if n_pages == 1 else f"{out_stem}_p{pos + 1:0{pad}d}"
                        out_path = os.path.join(output_dir, f"{_sanitize_stem(p_stem)}{out_ext}")
                        if not overwrite_existing:
                            out_path = _unique_output_path(output_dir, p_stem, out_ext, reserved=reserved)
                        img = _transform_qimage(img, rotation_deg=rot, flip_mode=flip)
                        _save_qimage_atomic_ext(img, out_path, out_ext, jpeg_quality=jpeg_quality)
                        outs.append(out_path)
                else:
                    out_path = os.path.join(output_dir, f"{_sanitize_stem(out_stem)}{out_ext}")
                    if not overwrite_existing:
                        out_path = _unique_output_path(output_dir, out_stem, out_ext, reserved=reserved)
                    elif is_protected_fn is not None and is_protected_fn(out_path):
                        skipped.append((src_path, "上書き禁止中のタブと同一パスのためスキップ"))
                        continue
                    img = _load_qimage_auto(src_path)
                    img = _transform_qimage(img, rotation_deg=rot, flip_mode=flip)
                    _save_qimage_atomic_ext(img, out_path, out_ext, jpeg_quality=jpeg_quality)
                    outs.append(out_path)

            if outs:
                succeeded.append((src_path, outs))
        except Exception as e:
            failed.append((src_path, str(e)))
        finally:
            if progress_cb is not None:
                progress_cb(idx, total, base_name)

    return {
        "succeeded": succeeded,
        "skipped": skipped,
        "failed": failed,
        "notes": notes,
    }


class _DroppableFileListWidget(QListWidget):
    """ファイルドロップを受け付けるリストウィジェット"""

    filesDropped = pyqtSignal(list)

    def __init__(self, parent=None, allowed_exts=None):
        super().__init__(parent)
        self._allowed_exts = set(allowed_exts) if allowed_exts is not None else set(SUPPORTED_TOOL_EXTS)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            paths = []
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    p = url.toLocalFile()
                    if os.path.isfile(p) and os.path.splitext(p)[1].lower() in self._allowed_exts:
                        paths.append(os.path.abspath(p))
            if paths:
                self.filesDropped.emit(sorted(paths, key=_natural_sort_key))
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class FileToolsDialog(QDialog):
    """ライトモード固定のPDF・JPEG・画像ファイル 回転/反転/分割/抽出/結合/変換ダイアログ"""

    def __init__(
        self,
        parent=None,
        *,
        initial_tab=0,
        open_file_entries=None,
        active_file_path="",
        active_has_unsaved=False,
        is_protected_fn=None,
        prepare_overwrite_cb=None,
        refresh_open_tabs_cb=None,
        open_result_cb=None,
    ):
        super().__init__(parent)
        self._open_file_entries = list(open_file_entries or [])
        self._active_file_path = active_file_path or ""
        self._active_has_unsaved = bool(active_has_unsaved)
        self._is_protected_fn = is_protected_fn
        self._prepare_overwrite_cb = prepare_overwrite_cb
        self._refresh_open_tabs_cb = refresh_open_tabs_cb
        self._open_result_cb = open_result_cb

        self._merge_entries = []  # [{"path", "summary", "pages", "ext", "page_range", "rotation_deg", "flip_mode"}]
        self._split_pdf_path = ""
        self._split_page_items = []  # [{"orig_idx", "orig_rot", "delta_rot", "width", "height", "base_thumb"}]
        self._batch_files = []  # [abs_path]

        self.setWindowTitle("PDF・画像の回転 / 分割 / 結合 / 変換")
        self.setModal(True)
        self.resize(980, 700)
        self.setMinimumSize(880, 600)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        # ヘッダー
        header = QFrame(self)
        header.setObjectName("fileToolsHeader")
        header.setStyleSheet(
            "QFrame#fileToolsHeader { background-color: #EAF3FC; border: 1px solid #C5DCF5; border-radius: 6px; }"
        )
        hl = QVBoxLayout(header)
        hl.setContentsMargins(14, 9, 14, 9)
        hl.setSpacing(2)
        title = QLabel("PDF・画像の回転 / 分割 / 結合 / 変換", header)
        title.setStyleSheet("border: none; background: transparent; color: #163B65; font-size: 11.5pt; font-weight: bold;")
        sub = QLabel(
            "複数ファイルのPDF結合・画像連結、PDFのページ分割・抽出・並べ替え・回転、一括回転・反転・形式変換を行えます。",
            header,
        )
        sub.setStyleSheet("border: none; background: transparent; color: #3A5575; font-size: 8.6pt;")
        hl.addWidget(title)
        hl.addWidget(sub)
        root.addWidget(header)

        # タブ本体
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_merge_tab(), "📎 結合・連結")
        self.tabs.addTab(self._build_split_tab(), "✂️ PDF分割・抽出・整理")
        self.tabs.addTab(self._build_batch_tab(), "🔄 一括回転・反転・変換")
        root.addWidget(self.tabs, 1)

        # 下部ステータス＋進捗＋閉じる
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setFixedWidth(180)
        self.progress_bar.setVisible(False)
        self.status_lbl = QLabel("ファイルを追加するか、開いているタブから読み込んでください。", self)
        self.status_lbl.setStyleSheet("color: #4A5568; font-size: 8.6pt;")
        close_btn = QPushButton("閉じる", self)
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(self.progress_bar)
        bottom.addWidget(self.status_lbl, 1)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

        if self._active_file_path and os.path.splitext(self._active_file_path)[1].lower() == ".pdf" and os.path.exists(self._active_file_path):
            self._load_split_pdf(self._active_file_path, silent_error=True)

        self.tabs.setCurrentIndex(max(0, min(2, int(initial_tab))))

    def _ask_pdf_password(self, file_path):
        pw, ok = QInputDialog.getText(
            self,
            "パスワード保護されたPDF",
            f"「{os.path.basename(file_path)}」を開くパスワードを入力してください:",
            QLineEdit.EchoMode.Password,
        )
        return pw if ok else None

    def _make_compact_button(self, text, slot, parent, tooltip=""):
        btn = QPushButton(text, parent)
        btn.setStyleSheet("QPushButton { padding: 4px 10px; }")
        if tooltip:
            btn.setToolTip(tooltip)
        btn.clicked.connect(slot)
        return btn

    def _make_primary_button(self, text, slot):
        btn = QPushButton(text, self)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(
            "QPushButton { background-color: #005FB8; color: #FFFFFF; border: 1px solid #004E98; "
            "border-radius: 5px; font-size: 9.5pt; font-weight: bold; padding: 7px 16px; }"
            "QPushButton:hover { background-color: #004E98; }"
            "QPushButton:disabled { background-color: #C8D0DA; border-color: #B4BEC9; color: #FFFFFF; }"
        )
        btn.clicked.connect(slot)
        return btn

    def _set_progress(self, cur, total, label=""):
        if total > 0:
            self.progress_bar.setVisible(True)
            self.progress_bar.setMaximum(total)
            self.progress_bar.setValue(cur)
        if label:
            self.status_lbl.setText(f"処理中 ({cur}/{total}): {label}")
        QApplication.processEvents()

    def _reset_progress(self, message=""):
        self.progress_bar.setVisible(False)
        self.progress_bar.setValue(0)
        if message:
            self.status_lbl.setText(message)

    def _check_output_conflict(self, target_path):
        if self._is_protected_fn is not None and self._is_protected_fn(target_path):
            QMessageBox.warning(
                self,
                "上書き禁止",
                f"「{os.path.basename(target_path)}」は上書き禁止が有効なため上書きできません。\n別のファイル名を指定してください。",
            )
            return False
        return True

    def _open_or_reveal(self, created_paths, *, open_in_tab=False, reveal=True):
        if not created_paths:
            return
        if open_in_tab and self._open_result_cb is not None:
            self._open_result_cb(created_paths[0])
        if reveal:
            if len(created_paths) == 1:
                _reveal_in_explorer(created_paths[0], select_file=True)
            else:
                _reveal_in_explorer(os.path.dirname(created_paths[0]), select_file=False)

    # ============================================================
    # Tab 1: 結合・連結
    # ============================================================
    def _build_merge_tab(self):
        tab = QWidget(self.tabs)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)

        # 追加・並び替えボタンバー
        top_bar = QHBoxLayout()
        top_bar.setSpacing(5)
        add_btn = self._make_compact_button("＋ 追加...", self._merge_add_files_dialog, tab, "結合するPDF・画像ファイルを追加")
        add_tabs_btn = self._make_compact_button("📑 タブ追加", self._merge_add_open_tabs, tab, "開いているタブのファイルをすべて追加")
        add_tabs_btn.setEnabled(bool(self._open_file_entries))
        up_btn = self._make_compact_button("▲ 上へ", lambda: self._merge_move(-1), tab)
        down_btn = self._make_compact_button("▼ 下へ", lambda: self._merge_move(1), tab)
        sort_asc = self._make_compact_button("↑ 昇順", lambda: self._merge_sort(reverse=False), tab)
        sort_desc = self._make_compact_button("↓ 降順", lambda: self._merge_sort(reverse=True), tab)
        del_btn = self._make_compact_button("削除", self._merge_remove_selected, tab)
        clr_btn = self._make_compact_button("クリア", self._merge_clear, tab)
        for b in (add_btn, add_tabs_btn, up_btn, down_btn, sort_asc, sort_desc, del_btn, clr_btn):
            top_bar.addWidget(b)
        top_bar.addStretch(1)
        layout.addLayout(top_bar)

        # 中央: ファイルリスト + 選択ファイル設定
        mid = QHBoxLayout()
        mid.setSpacing(10)
        self.merge_list = _DroppableFileListWidget(tab)
        self.merge_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.merge_list.filesDropped.connect(self._merge_add_paths)
        self.merge_list.currentRowChanged.connect(self._merge_on_row_changed)
        mid.addWidget(self.merge_list, 1)

        item_box = QGroupBox("選択ファイルの設定", tab)
        item_box.setFixedWidth(268)
        if_form = QFormLayout(item_box)
        if_form.setContentsMargins(10, 12, 10, 10)
        if_form.setSpacing(8)
        self.merge_item_name_lbl = QLabel("（未選択）", item_box)
        self.merge_item_name_lbl.setWordWrap(True)
        self.merge_item_name_lbl.setStyleSheet("color: #163B65; font-weight: bold;")
        self.merge_range_edit = QLineEdit(item_box)
        self.merge_range_edit.setPlaceholderText("例: 1-3, 5 (空欄=全頁)")
        self.merge_range_edit.textEdited.connect(self._merge_apply_item_settings)
        self.merge_rot_combo = QComboBox(item_box)
        for lbl, deg in ROTATION_CHOICES:
            self.merge_rot_combo.addItem(lbl, deg)
        self.merge_rot_combo.currentIndexChanged.connect(self._merge_apply_item_settings)
        self.merge_flip_combo = QComboBox(item_box)
        for lbl, mode in FLIP_CHOICES:
            self.merge_flip_combo.addItem(lbl, mode)
        self.merge_flip_combo.currentIndexChanged.connect(self._merge_apply_item_settings)
        self.merge_item_note = QLabel("※ PDF/画像をこのリストへドラッグ＆ドロップしても追加できます。", item_box)
        self.merge_item_note.setWordWrap(True)
        self.merge_item_note.setStyleSheet("color: #5E6B7D; font-size: 8pt;")
        if_form.addRow("ファイル:", self.merge_item_name_lbl)
        if_form.addRow("対象ページ:", self.merge_range_edit)
        if_form.addRow("回転:", self.merge_rot_combo)
        if_form.addRow("反転(画像):", self.merge_flip_combo)
        if_form.addRow("", self.merge_item_note)
        mid.addWidget(item_box)
        layout.addLayout(mid, 1)

        # 出力設定
        out_box = QGroupBox("出力形式とオプション", tab)
        ol = QVBoxLayout(out_box)
        ol.setContentsMargins(12, 10, 12, 10)
        ol.setSpacing(6)
        mode_row = QHBoxLayout()
        self.merge_mode_group = QButtonGroup(out_box)
        self.merge_pdf_rb = QRadioButton("1つのPDFに結合（PDFは劣化なし）", out_box)
        self.merge_vimg_rb = QRadioButton("縦に連結して1枚の画像にする", out_box)
        self.merge_himg_rb = QRadioButton("横に連結して1枚の画像にする", out_box)
        self.merge_pdf_rb.setChecked(True)
        for rb in (self.merge_pdf_rb, self.merge_vimg_rb, self.merge_himg_rb):
            self.merge_mode_group.addButton(rb)
            rb.toggled.connect(self._merge_sync_output_controls)
            mode_row.addWidget(rb)
        mode_row.addStretch(1)
        ol.addLayout(mode_row)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(10)
        self.merge_img_fmt_lbl = QLabel("画像形式:", out_box)
        self.merge_img_fmt_combo = QComboBox(out_box)
        self.merge_img_fmt_combo.addItem("JPEG (.jpg)", ".jpg")
        self.merge_img_fmt_combo.addItem("PNG (.png)", ".png")
        self.merge_img_fmt_combo.addItem("BMP (.bmp)", ".bmp")
        self.merge_match_cb = QCheckBox("幅/高さを揃える", out_box)
        self.merge_match_cb.setChecked(True)
        self.merge_dpi_lbl = QLabel("PDF→画像DPI:", out_box)
        self.merge_dpi_combo = QComboBox(out_box)
        for d in PDF_DPI_CHOICES:
            self.merge_dpi_combo.addItem(f"{d} DPI", d)
        self.merge_dpi_combo.setCurrentIndex(self.merge_dpi_combo.findData(150))
        self.merge_q_lbl = QLabel("JPEG画質:", out_box)
        self.merge_q_spin = QSpinBox(out_box)
        self.merge_q_spin.setRange(40, 95)
        self.merge_q_spin.setValue(92)
        self.merge_q_spin.setSuffix(" %")
        self.merge_q_spin.setMinimumWidth(78)
        for w in (
            self.merge_img_fmt_lbl, self.merge_img_fmt_combo, self.merge_match_cb,
            self.merge_dpi_lbl, self.merge_dpi_combo, self.merge_q_lbl, self.merge_q_spin,
        ):
            opt_row.addWidget(w)
        opt_row.addStretch(1)
        ol.addLayout(opt_row)

        exec_row = QHBoxLayout()
        self.merge_summary_lbl = QLabel("登録: 0 ファイル", out_box)
        self.merge_summary_lbl.setStyleSheet("color: #163B65; font-weight: bold;")
        self.merge_open_cb = QCheckBox("保存後にタブで開く", out_box)
        self.merge_reveal_cb = QCheckBox("保存後にフォルダを開く", out_box)
        self.merge_reveal_cb.setChecked(True)
        self.merge_exec_btn = self._make_primary_button("📎 結合して保存...", self._run_merge)
        exec_row.addWidget(self.merge_summary_lbl)
        exec_row.addStretch(1)
        exec_row.addWidget(self.merge_open_cb)
        exec_row.addWidget(self.merge_reveal_cb)
        exec_row.addWidget(self.merge_exec_btn)
        ol.addLayout(exec_row)
        layout.addWidget(out_box)

        self._merge_sync_output_controls()
        self._merge_on_row_changed(-1)
        return tab

    def _merge_sync_output_controls(self):
        is_img = not self.merge_pdf_rb.isChecked()
        for w in (self.merge_img_fmt_lbl, self.merge_img_fmt_combo, self.merge_match_cb, self.merge_dpi_lbl, self.merge_dpi_combo):
            w.setEnabled(is_img)

    def _merge_add_files_dialog(self):
        start_dir = os.path.dirname(self._merge_entries[-1]["path"]) if self._merge_entries else (
            os.path.dirname(self._active_file_path) if self._active_file_path else os.path.expanduser("~")
        )
        paths, _ = QFileDialog.getOpenFileNames(self, "結合するPDF・画像を選択", start_dir, FILE_OPEN_FILTER)
        if paths:
            self._merge_add_paths(sorted(paths, key=_natural_sort_key))

    def _merge_add_open_tabs(self):
        paths = [p for p in self._open_file_entries if p and os.path.exists(p) and os.path.splitext(p)[1].lower() in SUPPORTED_TOOL_EXTS]
        if not paths:
            QMessageBox.information(self, "案内", "追加できるファイル（PDF・画像）を開いているタブがありません。")
            return
        self._merge_add_paths(paths)

    def _merge_add_paths(self, paths):
        added = 0
        total = len(paths)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for idx, p in enumerate(paths, start=1):
                if total >= 3:
                    self._set_progress(idx, total, os.path.basename(p))
                try:
                    info = inspect_media_file(p, password_provider=self._ask_pdf_password)
                except Exception as e:
                    QMessageBox.warning(self, "読み込みエラー", f"「{os.path.basename(p)}」を追加できませんでした。\n{e}")
                    continue
                self._merge_entries.append({
                    "path": p,
                    "summary": info["summary"],
                    "pages": info["pages"],
                    "ext": info["ext"],
                    "page_range": "",
                    "rotation_deg": 0,
                    "flip_mode": "none",
                })
                added += 1
        finally:
            QApplication.restoreOverrideCursor()
        if total >= 3:
            self._reset_progress(f"{added} ファイルを追加しました。")
        self._merge_refresh_list(select_row=len(self._merge_entries) - 1 if added else self.merge_list.currentRow())

    def _merge_format_row(self, entry):
        name = os.path.basename(entry["path"])
        tags = []
        if (entry["ext"] == ".pdf" or entry["ext"] in MULTIPAGE_IMAGE_EXTS) and entry["page_range"].strip():
            tags.append(f"p:{entry['page_range'].strip()}")
        if entry["rotation_deg"]:
            tags.append(f"回転{entry['rotation_deg']}°")
        if entry["ext"] != ".pdf" and entry["flip_mode"] != "none":
            tags.append("左右反転" if entry["flip_mode"] == "horizontal" else "上下反転")
        tag_str = f"  [{', '.join(tags)}]" if tags else ""
        return f"{name}  —  {entry['summary']}{tag_str}"

    def _merge_refresh_list(self, select_row=-1):
        self.merge_list.blockSignals(True)
        try:
            self.merge_list.clear()
            for entry in self._merge_entries:
                it = QListWidgetItem(self._merge_format_row(entry))
                it.setToolTip(entry["path"])
                self.merge_list.addItem(it)
            if 0 <= select_row < len(self._merge_entries):
                self.merge_list.setCurrentRow(select_row)
        finally:
            self.merge_list.blockSignals(False)
        total_pages = sum(e["pages"] for e in self._merge_entries)
        self.merge_summary_lbl.setText(f"登録: {len(self._merge_entries)} ファイル（約 {total_pages} ページ）")
        self._merge_on_row_changed(self.merge_list.currentRow())

    def _merge_on_row_changed(self, row):
        valid = 0 <= row < len(self._merge_entries)
        for w in (self.merge_range_edit, self.merge_rot_combo, self.merge_flip_combo):
            w.setEnabled(valid)
        if not valid:
            self.merge_item_name_lbl.setText("（未選択）")
            self.merge_range_edit.clear()
            return
        entry = self._merge_entries[row]
        self.merge_item_name_lbl.setText(os.path.basename(entry["path"]))
        is_paged = entry["ext"] == ".pdf" or entry["ext"] in MULTIPAGE_IMAGE_EXTS
        self.merge_range_edit.setEnabled(is_paged)
        self.merge_flip_combo.setEnabled(entry["ext"] != ".pdf")
        self.merge_range_edit.blockSignals(True)
        self.merge_rot_combo.blockSignals(True)
        self.merge_flip_combo.blockSignals(True)
        try:
            self.merge_range_edit.setText(entry["page_range"])
            r_idx = self.merge_rot_combo.findData(entry["rotation_deg"])
            self.merge_rot_combo.setCurrentIndex(max(0, r_idx))
            f_idx = self.merge_flip_combo.findData(entry["flip_mode"])
            self.merge_flip_combo.setCurrentIndex(max(0, f_idx))
        finally:
            self.merge_range_edit.blockSignals(False)
            self.merge_rot_combo.blockSignals(False)
            self.merge_flip_combo.blockSignals(False)

    def _merge_apply_item_settings(self):
        row = self.merge_list.currentRow()
        if not (0 <= row < len(self._merge_entries)):
            return
        entry = self._merge_entries[row]
        entry["page_range"] = self.merge_range_edit.text().strip()
        entry["rotation_deg"] = int(self.merge_rot_combo.currentData() or 0)
        entry["flip_mode"] = str(self.merge_flip_combo.currentData() or "none")
        it = self.merge_list.item(row)
        if it is not None:
            it.setText(self._merge_format_row(entry))

    def _merge_move(self, delta):
        row = self.merge_list.currentRow()
        target = row + delta
        if not (0 <= row < len(self._merge_entries) and 0 <= target < len(self._merge_entries)):
            return
        self._merge_entries[row], self._merge_entries[target] = self._merge_entries[target], self._merge_entries[row]
        self._merge_refresh_list(select_row=target)

    def _merge_sort(self, *, reverse=False):
        if len(self._merge_entries) < 2:
            return
        self._merge_entries.sort(key=lambda e: _natural_sort_key(e["path"]), reverse=reverse)
        self._merge_refresh_list(select_row=0)

    def _merge_remove_selected(self):
        row = self.merge_list.currentRow()
        if 0 <= row < len(self._merge_entries):
            del self._merge_entries[row]
            next_row = min(row, len(self._merge_entries) - 1)
            self._merge_refresh_list(select_row=next_row)

    def _merge_clear(self):
        self._merge_entries.clear()
        self._merge_refresh_list(select_row=-1)

    def _run_merge(self):
        if not self._merge_entries:
            QMessageBox.information(self, "案内", "先に結合するファイルを追加してください。")
            return
        first_dir = os.path.dirname(self._merge_entries[0]["path"])
        first_stem = os.path.splitext(os.path.basename(self._merge_entries[0]["path"]))[0]
        is_pdf = self.merge_pdf_rb.isChecked()
        if is_pdf:
            init_path = os.path.join(first_dir, f"{_sanitize_stem(first_stem)}_結合.pdf")
            flt = "PDF文書 (*.pdf)"
            req_ext = ".pdf"
        else:
            req_ext = str(self.merge_img_fmt_combo.currentData() or ".jpg")
            flt_map = {".jpg": "JPEG画像 (*.jpg)", ".png": "PNG画像 (*.png)", ".bmp": "BMP画像 (*.bmp)"}
            init_path = os.path.join(first_dir, f"{_sanitize_stem(first_stem)}_連結{req_ext}")
            flt = flt_map[req_ext]

        out_path, _ = QFileDialog.getSaveFileName(self, "結合結果の保存先を選択", init_path, flt)
        if not out_path:
            return
        cur_ext = os.path.splitext(out_path)[1].lower()
        if not (cur_ext == ".jpeg" and req_ext == ".jpg") and cur_ext != req_ext:
            out_path += req_ext
        if not self._check_output_conflict(out_path):
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        prepared_targets = []
        try:
            def _before_replace(target):
                prepared_targets.append(target)
                if self._prepare_overwrite_cb is not None:
                    self._prepare_overwrite_cb(target)

            if is_pdf:
                n_pages = merge_files_to_pdf(
                    self._merge_entries,
                    out_path,
                    jpeg_quality=self.merge_q_spin.value(),
                    password_provider=self._ask_pdf_password,
                    progress_cb=self._set_progress,
                    before_replace_cb=_before_replace,
                )
                msg = f"PDF結合が完了しました（全 {n_pages} ページ / {os.path.basename(out_path)}）"
            else:
                direction = "horizontal" if self.merge_himg_rb.isChecked() else "vertical"
                n_imgs, tw, th = merge_files_to_image(
                    self._merge_entries,
                    out_path,
                    direction=direction,
                    match_size=self.merge_match_cb.isChecked(),
                    pdf_dpi=int(self.merge_dpi_combo.currentData() or 150),
                    jpeg_quality=self.merge_q_spin.value(),
                    password_provider=self._ask_pdf_password,
                )
                msg = f"画像連結が完了しました（{n_imgs}枚 → {tw}×{th}px / {os.path.basename(out_path)}）"

            self._reset_progress(msg)
            self._open_or_reveal([out_path], open_in_tab=self.merge_open_cb.isChecked(), reveal=self.merge_reveal_cb.isChecked())
        except Exception as e:
            self._reset_progress("エラーが発生しました。")
            QMessageBox.critical(self, "結合エラー", f"結合処理中にエラーが発生しました。\n{e}")
        finally:
            if prepared_targets and self._refresh_open_tabs_cb is not None:
                for pt in prepared_targets:
                    with contextlib.suppress(Exception):
                        self._refresh_open_tabs_cb(pt)
            QApplication.restoreOverrideCursor()

    # ============================================================
    # Tab 2: PDF分割・抽出・整理
    # ============================================================
    def _build_split_tab(self):
        tab = QWidget(self.tabs)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)

        # 対象PDF選択行
        src_row = QHBoxLayout()
        src_row.setSpacing(6)
        self.split_path_edit = QLineEdit(tab)
        self.split_path_edit.setReadOnly(True)
        self.split_path_edit.setPlaceholderText("対象PDFファイルを選択してください...")
        pick_btn = QPushButton("📂 PDFを開く...", tab)
        pick_btn.clicked.connect(self._split_choose_pdf)
        use_cur_btn = QPushButton("現在のタブのPDFを使用", tab)
        has_active_pdf = bool(self._active_file_path and os.path.splitext(self._active_file_path)[1].lower() == ".pdf" and os.path.exists(self._active_file_path))
        use_cur_btn.setEnabled(has_active_pdf)
        use_cur_btn.clicked.connect(lambda: self._load_split_pdf(self._active_file_path))
        src_row.addWidget(QLabel("対象PDF:", tab))
        src_row.addWidget(self.split_path_edit, 1)
        src_row.addWidget(pick_btn)
        src_row.addWidget(use_cur_btn)
        layout.addLayout(src_row)

        self.split_unsaved_lbl = QLabel(
            "※ 元のPDFファイルを直接処理します。現在タブ上の未保存の注釈を含めたい場合は、先に保存してから実行してください。",
            tab,
        )
        self.split_unsaved_lbl.setStyleSheet("color: #B25E00; font-size: 8.2pt;")
        self.split_unsaved_lbl.setVisible(self._active_has_unsaved and has_active_pdf)
        layout.addWidget(self.split_unsaved_lbl)

        # ページ操作ツールバー
        pbar = QHBoxLayout()
        pbar.setSpacing(5)
        for text, slot in (
            ("↻ 右90°", lambda: self._split_rotate_selected(90)),
            ("↺ 左90°", lambda: self._split_rotate_selected(-90)),
            ("🔄 180°", lambda: self._split_rotate_selected(180)),
            ("▲ 上へ", lambda: self._split_move_selected(-1)),
            ("▼ 下へ", lambda: self._split_move_selected(1)),
            ("⇅ 逆順", self._split_reverse_all),
            ("🗑️ 削除", self._split_delete_selected),
            ("↩️ リセット", self._split_reset_pages),
        ):
            pbar.addWidget(self._make_compact_button(text, slot, tab))
        pbar.addStretch(1)
        self.split_count_lbl = QLabel("0 ページ", tab)
        self.split_count_lbl.setStyleSheet("color: #163B65; font-weight: bold;")
        pbar.addWidget(self.split_count_lbl)
        layout.addLayout(pbar)

        # サムネイル付きページ一覧
        self.split_list = _DroppableFileListWidget(tab, allowed_exts={".pdf"})
        self.split_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.split_list.setIconSize(QSize(124, 124))
        self.split_list.setGridSize(QSize(144, 178))
        self.split_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.split_list.setMovement(QListWidget.Movement.Static)
        self.split_list.setWordWrap(True)
        self.split_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.split_list.filesDropped.connect(lambda ps: self._load_split_pdf(ps[0]) if ps else None)
        layout.addWidget(self.split_list, 1)

        # 出力モード設定
        out_box = QGroupBox("分割・抽出・保存方法", tab)
        ol = QVBoxLayout(out_box)
        ol.setContentsMargins(12, 10, 12, 10)
        ol.setSpacing(6)

        row1 = QHBoxLayout()
        self.split_mode_group = QButtonGroup(out_box)
        self.sp_per_page_rb = QRadioButton("1ページずつ分割", out_box)
        self.sp_chunk_rb = QRadioButton("指定枚数ごとに分割", out_box)
        self.sp_extract_rb = QRadioButton("選択/範囲を1つのPDFに抽出", out_box)
        self.sp_organize_rb = QRadioButton("全ページを整理して1つのPDFに保存", out_box)
        self.sp_images_rb = QRadioButton("各ページを画像に書き出し", out_box)
        self.sp_per_page_rb.setChecked(True)
        for rb in (self.sp_per_page_rb, self.sp_chunk_rb, self.sp_extract_rb, self.sp_organize_rb, self.sp_images_rb):
            self.split_mode_group.addButton(rb)
            rb.toggled.connect(self._split_sync_controls)
            row1.addWidget(rb)
        row1.addStretch(1)
        ol.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.sp_chunk_lbl = QLabel("分割枚数:", out_box)
        self.sp_chunk_spin = QSpinBox(out_box)
        self.sp_chunk_spin.setRange(1, 500)
        self.sp_chunk_spin.setValue(2)
        self.sp_chunk_spin.setSuffix(" ページ")
        self.sp_range_lbl = QLabel("抽出範囲:", out_box)
        self.sp_range_edit = QLineEdit(out_box)
        self.sp_range_edit.setPlaceholderText("例: 1-3, 5（空欄=リストで選択中）")
        self.sp_range_edit.setMinimumWidth(210)
        self.sp_img_fmt_lbl = QLabel("形式:", out_box)
        self.sp_img_fmt_combo = QComboBox(out_box)
        self.sp_img_fmt_combo.addItem("JPEG (.jpg)", ".jpg")
        self.sp_img_fmt_combo.addItem("PNG (.png)", ".png")
        self.sp_img_dpi_lbl = QLabel("DPI:", out_box)
        self.sp_img_dpi_combo = QComboBox(out_box)
        for d in PDF_DPI_CHOICES:
            self.sp_img_dpi_combo.addItem(str(d), d)
        self.sp_img_dpi_combo.setCurrentIndex(self.sp_img_dpi_combo.findData(150))
        self.sp_img_q_lbl = QLabel("画質:", out_box)
        self.sp_img_q_spin = QSpinBox(out_box)
        self.sp_img_q_spin.setRange(40, 95)
        self.sp_img_q_spin.setValue(92)
        self.sp_img_q_spin.setSuffix(" %")
        for w in (
            self.sp_chunk_lbl, self.sp_chunk_spin,
            self.sp_range_lbl, self.sp_range_edit,
            self.sp_img_fmt_lbl, self.sp_img_fmt_combo,
            self.sp_img_dpi_lbl, self.sp_img_dpi_combo,
            self.sp_img_q_lbl, self.sp_img_q_spin,
        ):
            row2.addWidget(w)
        row2.addStretch(1)
        ol.addLayout(row2)

        row3 = QHBoxLayout()
        self.split_reveal_cb = QCheckBox("完了後に保存先フォルダを開く", out_box)
        self.split_reveal_cb.setChecked(True)
        self.split_exec_btn = self._make_primary_button("✂️ 分割・保存を実行...", self._run_split)
        row3.addStretch(1)
        row3.addWidget(self.split_reveal_cb)
        row3.addWidget(self.split_exec_btn)
        ol.addLayout(row3)
        layout.addWidget(out_box)

        self._split_sync_controls()
        return tab

    def _split_sync_controls(self):
        is_chunk = self.sp_chunk_rb.isChecked()
        is_extract = self.sp_extract_rb.isChecked()
        is_img = self.sp_images_rb.isChecked()
        self.sp_chunk_lbl.setVisible(is_chunk)
        self.sp_chunk_spin.setVisible(is_chunk)
        self.sp_range_lbl.setVisible(is_extract)
        self.sp_range_edit.setVisible(is_extract)
        for w in (self.sp_img_fmt_lbl, self.sp_img_fmt_combo, self.sp_img_dpi_lbl, self.sp_img_dpi_combo, self.sp_img_q_lbl, self.sp_img_q_spin):
            w.setVisible(is_img)

    def _split_choose_pdf(self):
        start_dir = os.path.dirname(self._split_pdf_path) if self._split_pdf_path else (
            os.path.dirname(self._active_file_path) if self._active_file_path else os.path.expanduser("~")
        )
        path, _ = QFileDialog.getOpenFileName(self, "分割・整理するPDFを選択", start_dir, "PDF文書 (*.pdf)")
        if path:
            self._load_split_pdf(path)

    def _load_split_pdf(self, path, *, silent_error=False):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            doc = _open_pdf_safe(path, password_provider=self._ask_pdf_password)
            try:
                items = []
                n = len(doc)
                thumb_max = 128 if n <= 60 else 96
                for i in range(n):
                    if n >= 10 and (i == 0 or (i + 1) % 5 == 0 or i + 1 == n):
                        self._set_progress(i + 1, n, f"サムネイル生成 {i + 1}/{n} ページ")
                    pg = doc.load_page(i)
                    r = pg.rect
                    scale = min(1.0, thumb_max / max(1.0, float(max(r.width, r.height))))
                    pix = pg.get_pixmap(matrix=_get_pymupdf().Matrix(scale, scale), alpha=False)
                    im = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
                    items.append({
                        "orig_idx": i,
                        "orig_rot": int(pg.rotation) % 360,
                        "delta_rot": 0,
                        "width": round(float(r.width)),
                        "height": round(float(r.height)),
                        "base_thumb": QPixmap.fromImage(im),
                    })
            finally:
                doc.close()
        except Exception as e:
            if not silent_error:
                QMessageBox.warning(self, "PDF読み込みエラー", f"PDFを開けませんでした。\n{e}")
            return
        finally:
            QApplication.restoreOverrideCursor()

        self._split_pdf_path = os.path.abspath(path)
        self._split_page_items = items
        self.split_path_edit.setText(self._split_pdf_path)
        same_active = bool(
            self._active_file_path
            and os.path.normcase(os.path.abspath(self._active_file_path)) == os.path.normcase(self._split_pdf_path)
        )
        self.split_unsaved_lbl.setVisible(self._active_has_unsaved and same_active)
        self._split_refresh_list()
        self._reset_progress(f"PDF読み込み完了: {os.path.basename(path)}（全 {len(items)} ページ）")

    def _split_make_icon(self, pinfo):
        pm = pinfo["base_thumb"]
        delta = int(pinfo["delta_rot"]) % 360
        if delta:
            t = QTransform()
            t.rotate(float(delta))
            pm = pm.transformed(t, Qt.TransformationMode.SmoothTransformation)
        # 縦横や回転後サイズが混在しても全サムネイルが同じ高さに美しく揃うよう正方形キャンバスへ中央配置
        box = 124
        canvas = QPixmap(box, box)
        canvas.fill(Qt.GlobalColor.transparent)
        scaled = pm.scaled(box - 8, box - 8, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        x = (box - scaled.width()) // 2
        y = (box - scaled.height()) // 2
        painter = QPainter(canvas)
        try:
            painter.setPen(Qt.GlobalColor.lightGray)
            painter.fillRect(x, y, scaled.width(), scaled.height(), Qt.GlobalColor.white)
            painter.drawPixmap(x, y, scaled)
            painter.drawRect(x, y, max(1, scaled.width() - 1), max(1, scaled.height() - 1))
        finally:
            painter.end()
        return QIcon(canvas)

    def _split_format_label(self, pos_idx, pinfo):
        rot = int(pinfo["delta_rot"]) % 360
        rot_txt = f"\n↻ +{rot}°" if rot else ""
        if pinfo["orig_idx"] + 1 != pos_idx:
            return f"#{pos_idx} (元P.{pinfo['orig_idx'] + 1}){rot_txt}"
        return f"P.{pos_idx}{rot_txt}"

    def _split_refresh_list(self, keep_rows=None):
        self.split_list.blockSignals(True)
        try:
            self.split_list.clear()
            for seq, pinfo in enumerate(self._split_page_items, start=1):
                it = QListWidgetItem(self._split_make_icon(pinfo), self._split_format_label(seq, pinfo))
                it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
                it.setToolTip(f"元ページ {pinfo['orig_idx'] + 1} / {pinfo['width']}×{pinfo['height']} pt")
                self.split_list.addItem(it)
            if keep_rows:
                for r in keep_rows:
                    if 0 <= r < self.split_list.count():
                        self.split_list.item(r).setSelected(True)
        finally:
            self.split_list.blockSignals(False)
        self.split_count_lbl.setText(f"{len(self._split_page_items)} ページ")

    def _split_selected_rows(self):
        return sorted({self.split_list.row(it) for it in self.split_list.selectedItems()})

    def _split_rotate_selected(self, delta_deg):
        if not self._split_page_items:
            return
        rows = self._split_selected_rows()
        targets = rows if rows else list(range(len(self._split_page_items)))
        for r in targets:
            self._split_page_items[r]["delta_rot"] = (self._split_page_items[r]["delta_rot"] + delta_deg) % 360
        self._split_refresh_list(keep_rows=rows)

    def _split_move_selected(self, delta):
        rows = self._split_selected_rows()
        if not rows:
            return
        items = self._split_page_items
        new_rows = []
        if delta < 0:
            if rows[0] == 0:
                return
            for r in rows:
                items[r - 1], items[r] = items[r], items[r - 1]
                new_rows.append(r - 1)
        else:
            if rows[-1] >= len(items) - 1:
                return
            for r in reversed(rows):
                items[r + 1], items[r] = items[r], items[r + 1]
                new_rows.append(r + 1)
        self._split_refresh_list(keep_rows=sorted(new_rows))

    def _split_reverse_all(self):
        if len(self._split_page_items) < 2:
            return
        self._split_page_items.reverse()
        self._split_refresh_list()

    def _split_delete_selected(self):
        rows = self._split_selected_rows()
        if not rows:
            return
        if len(rows) >= len(self._split_page_items):
            QMessageBox.information(self, "案内", "すべてのページを削除することはできません（最低1ページ必要です）。")
            return
        for r in reversed(rows):
            del self._split_page_items[r]
        self._split_refresh_list()

    def _split_reset_pages(self):
        if self._split_pdf_path:
            self._load_split_pdf(self._split_pdf_path)

    def _run_split(self):
        if not self._split_pdf_path or not self._split_page_items:
            QMessageBox.information(self, "案内", "先に対象のPDFファイルを開いてください。")
            return
        src_dir = os.path.dirname(self._split_pdf_path)
        src_stem = os.path.splitext(os.path.basename(self._split_pdf_path))[0]

        if self.sp_per_page_rb.isChecked():
            mode = "per_page"
            target = QFileDialog.getExistingDirectory(self, "分割PDFの保存先フォルダを選択", src_dir)
            if not target:
                return
            specs = [(p["orig_idx"], p["delta_rot"]) for p in self._split_page_items]
        elif self.sp_chunk_rb.isChecked():
            mode = "chunk"
            target = QFileDialog.getExistingDirectory(self, "分割PDFの保存先フォルダを選択", src_dir)
            if not target:
                return
            specs = [(p["orig_idx"], p["delta_rot"]) for p in self._split_page_items]
        elif self.sp_images_rb.isChecked():
            mode = "images"
            target = QFileDialog.getExistingDirectory(self, "画像ファイルの保存先フォルダを選択", src_dir)
            if not target:
                return
            specs = [(p["orig_idx"], p["delta_rot"]) for p in self._split_page_items]
        elif self.sp_extract_rb.isChecked():
            mode = "extract"
            range_txt = self.sp_range_edit.text().strip()
            if range_txt:
                try:
                    pos_indices = parse_page_spec(range_txt, len(self._split_page_items), preserve_order=True)
                except ValueError as e:
                    QMessageBox.warning(self, "ページ指定エラー", str(e))
                    return
                specs = [(self._split_page_items[i]["orig_idx"], self._split_page_items[i]["delta_rot"]) for i in pos_indices]
            else:
                sel = self._split_selected_rows()
                if not sel:
                    QMessageBox.information(self, "案内", "抽出するページをリストで選択するか、範囲（例: 1-3, 5）を入力してください。")
                    return
                specs = [(self._split_page_items[i]["orig_idx"], self._split_page_items[i]["delta_rot"]) for i in sel]
            init_p = os.path.join(src_dir, f"{_sanitize_stem(src_stem)}_抽出.pdf")
            target, _ = QFileDialog.getSaveFileName(self, "抽出PDFの保存先を選択", init_p, "PDF文書 (*.pdf)")
            if not target:
                return
            if os.path.splitext(target)[1].lower() != ".pdf":
                target += ".pdf"
            if not self._check_output_conflict(target):
                return
        else:
            mode = "organize"
            specs = [(p["orig_idx"], p["delta_rot"]) for p in self._split_page_items]
            init_p = os.path.join(src_dir, f"{_sanitize_stem(src_stem)}_整理済.pdf")
            target, _ = QFileDialog.getSaveFileName(self, "整理後PDFの保存先を選択", init_p, "PDF文書 (*.pdf)")
            if not target:
                return
            if os.path.splitext(target)[1].lower() != ".pdf":
                target += ".pdf"
            if not self._check_output_conflict(target):
                return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        prepared_targets = []
        try:
            def _before_replace(path):
                prepared_targets.append(path)
                if self._prepare_overwrite_cb is not None:
                    self._prepare_overwrite_cb(path)

            created = split_pdf_pages(
                self._split_pdf_path,
                specs,
                mode,
                target,
                chunk_size=self.sp_chunk_spin.value(),
                prefix=src_stem,
                image_ext=str(self.sp_img_fmt_combo.currentData() or ".jpg"),
                pdf_dpi=int(self.sp_img_dpi_combo.currentData() or 150),
                jpeg_quality=self.sp_img_q_spin.value(),
                password_provider=self._ask_pdf_password,
                progress_cb=self._set_progress,
                before_replace_cb=_before_replace,
            )
            msg = f"完了しました（{len(created)} ファイルを保存）"
            self._reset_progress(msg)
            # 元PDF自身を上書き保存した場合はサムネイルと回転差分を最新状態へ同期し二重回転を防止
            overwrote_self = (
                mode in ("extract", "organize")
                and bool(self._split_pdf_path)
                and os.path.normcase(os.path.abspath(target)) == os.path.normcase(os.path.abspath(self._split_pdf_path))
            )
            if overwrote_self:
                self._load_split_pdf(target, silent_error=True)
                self._reset_progress(msg)
            self._open_or_reveal(created, open_in_tab=False, reveal=self.split_reveal_cb.isChecked())
        except Exception as e:
            self._reset_progress("エラーが発生しました。")
            QMessageBox.critical(self, "分割・整理エラー", f"処理中にエラーが発生しました。\n{e}")
        finally:
            if prepared_targets and self._refresh_open_tabs_cb is not None:
                for pt in prepared_targets:
                    with contextlib.suppress(Exception):
                        self._refresh_open_tabs_cb(pt)
            QApplication.restoreOverrideCursor()

    # ============================================================
    # Tab 3: 一括回転・反転・変換
    # ============================================================
    def _build_batch_tab(self):
        tab = QWidget(self.tabs)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        add_btn = QPushButton("＋ ファイルを追加...", tab)
        add_btn.clicked.connect(self._batch_add_dialog)
        add_cur = QPushButton("現在のタブを追加", tab)
        add_cur.setEnabled(bool(self._active_file_path and os.path.exists(self._active_file_path) and os.path.splitext(self._active_file_path)[1].lower() in SUPPORTED_TOOL_EXTS))
        add_cur.clicked.connect(lambda: self._batch_add_paths([self._active_file_path]))
        add_all = QPushButton("開いている全タブを追加", tab)
        add_all.setEnabled(bool(self._open_file_entries))
        add_all.clicked.connect(lambda: self._batch_add_paths(self._open_file_entries))
        del_btn = QPushButton("選択を削除", tab)
        del_btn.clicked.connect(self._batch_remove_selected)
        clr_btn = QPushButton("クリア", tab)
        clr_btn.clicked.connect(self._batch_clear)
        for b in (add_btn, add_cur, add_all, del_btn, clr_btn):
            bar.addWidget(b)
        bar.addStretch(1)
        layout.addLayout(bar)

        self.batch_list = _DroppableFileListWidget(tab)
        self.batch_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.batch_list.filesDropped.connect(self._batch_add_paths)
        layout.addWidget(self.batch_list, 1)

        opt_box = QGroupBox("変換・回転・保存オプション", tab)
        form = QFormLayout(opt_box)
        form.setContentsMargins(12, 10, 12, 10)
        form.setSpacing(8)

        tf_row = QHBoxLayout()
        self.batch_rot_combo = QComboBox(opt_box)
        for lbl, deg in ROTATION_CHOICES:
            self.batch_rot_combo.addItem(lbl, deg)
        self.batch_flip_combo = QComboBox(opt_box)
        for lbl, mode in FLIP_CHOICES:
            self.batch_flip_combo.addItem(lbl, mode)
        tf_row.addWidget(self.batch_rot_combo)
        tf_row.addSpacing(12)
        tf_row.addWidget(QLabel("反転（画像のみ）:", opt_box))
        tf_row.addWidget(self.batch_flip_combo)
        tf_row.addStretch(1)
        form.addRow("回転:", tf_row)

        fmt_row = QHBoxLayout()
        self.batch_fmt_combo = QComboBox(opt_box)
        for lbl, fid in BATCH_FORMAT_CHOICES:
            self.batch_fmt_combo.addItem(lbl, fid)
        self.batch_fmt_combo.setMinimumWidth(250)
        self.batch_fmt_combo.currentIndexChanged.connect(self._batch_sync_controls)
        self.batch_dpi_lbl = QLabel("PDF→画像DPI:", opt_box)
        self.batch_dpi_combo = QComboBox(opt_box)
        for d in PDF_DPI_CHOICES:
            self.batch_dpi_combo.addItem(f"{d} DPI", d)
        self.batch_dpi_combo.setCurrentIndex(self.batch_dpi_combo.findData(150))
        self.batch_q_lbl = QLabel("JPEG画質:", opt_box)
        self.batch_q_spin = QSpinBox(opt_box)
        self.batch_q_spin.setRange(40, 95)
        self.batch_q_spin.setValue(92)
        self.batch_q_spin.setSuffix(" %")
        self.batch_q_spin.setMinimumWidth(78)
        self.batch_q_slider = QSlider(Qt.Orientation.Horizontal, opt_box)
        self.batch_q_slider.setRange(40, 95)
        self.batch_q_slider.setValue(92)
        self.batch_q_slider.setFixedWidth(100)
        self.batch_q_slider.valueChanged.connect(self.batch_q_spin.setValue)
        self.batch_q_spin.valueChanged.connect(self.batch_q_slider.setValue)
        fmt_row.addWidget(self.batch_fmt_combo, 1)
        fmt_row.addWidget(self.batch_dpi_lbl)
        fmt_row.addWidget(self.batch_dpi_combo)
        fmt_row.addWidget(self.batch_q_lbl)
        fmt_row.addWidget(self.batch_q_slider)
        fmt_row.addWidget(self.batch_q_spin)
        form.addRow("出力形式:", fmt_row)

        name_row = QHBoxLayout()
        self.batch_suffix_edit = QLineEdit("_回転済", opt_box)
        self.batch_suffix_edit.setFixedWidth(150)
        self.batch_suffix_edit.setPlaceholderText("例: _回転済 / _変換済")
        self.batch_note_lbl = QLabel("※ 同名ファイルがある場合は連番を付けて元ファイルを保護します。", opt_box)
        self.batch_note_lbl.setStyleSheet("color: #5E6B7D; font-size: 8.2pt;")
        name_row.addWidget(self.batch_suffix_edit)
        name_row.addWidget(self.batch_note_lbl, 1)
        form.addRow("ファイル名末尾:", name_row)

        exec_row = QHBoxLayout()
        self.batch_count_lbl = QLabel("対象: 0 ファイル", opt_box)
        self.batch_count_lbl.setStyleSheet("color: #163B65; font-weight: bold;")
        self.batch_reveal_cb = QCheckBox("完了後に保存先フォルダを開く", opt_box)
        self.batch_reveal_cb.setChecked(True)
        self.batch_exec_btn = self._make_primary_button("🔄 一括変換・保存を実行...", self._run_batch)
        exec_row.addWidget(self.batch_count_lbl)
        exec_row.addStretch(1)
        exec_row.addWidget(self.batch_reveal_cb)
        exec_row.addWidget(self.batch_exec_btn)
        form.addRow("", exec_row)
        layout.addWidget(opt_box)
        self._batch_sync_controls()
        return tab

    def _batch_sync_controls(self):
        fmt = str(self.batch_fmt_combo.currentData() or "keep")
        enable_dpi = fmt in (".jpg", ".png", ".bmp", ".webp", ".tif", ".avif", ".heic")
        enable_q = fmt in ("keep", ".pdf", ".jpg", ".webp", ".avif", ".heic")
        for w in (self.batch_dpi_lbl, self.batch_dpi_combo):
            w.setEnabled(enable_dpi)
        for w in (self.batch_q_lbl, self.batch_q_slider, self.batch_q_spin):
            w.setEnabled(enable_q)

    def _batch_add_dialog(self):
        start_dir = os.path.dirname(self._batch_files[-1]) if self._batch_files else (
            os.path.dirname(self._active_file_path) if self._active_file_path else os.path.expanduser("~")
        )
        paths, _ = QFileDialog.getOpenFileNames(self, "一括処理するPDF・画像を選択", start_dir, FILE_OPEN_FILTER)
        if paths:
            self._batch_add_paths(sorted(paths, key=_natural_sort_key))

    def _batch_add_paths(self, paths):
        existing = {os.path.normcase(os.path.abspath(p)) for p in self._batch_files}
        for p in paths:
            if not p or not os.path.exists(p):
                continue
            ap = os.path.abspath(p)
            if os.path.splitext(ap)[1].lower() not in SUPPORTED_TOOL_EXTS:
                continue
            norm = os.path.normcase(ap)
            if norm not in existing:
                existing.add(norm)
                self._batch_files.append(ap)
        self._batch_refresh_list()

    def _batch_refresh_list(self):
        self.batch_list.clear()
        for p in self._batch_files:
            ext = os.path.splitext(p)[1].lower().upper().lstrip(".")
            sz_txt = ""
            with contextlib.suppress(OSError):
                sz_txt = f" / {format_file_size(os.path.getsize(p))}"
            it = QListWidgetItem(f"{os.path.basename(p)}  —  {ext}{sz_txt}")
            it.setToolTip(p)
            self.batch_list.addItem(it)
        self.batch_count_lbl.setText(f"対象: {len(self._batch_files)} ファイル")

    def _batch_remove_selected(self):
        rows = sorted({self.batch_list.row(it) for it in self.batch_list.selectedItems()}, reverse=True)
        for r in rows:
            if 0 <= r < len(self._batch_files):
                del self._batch_files[r]
        self._batch_refresh_list()

    def _batch_clear(self):
        self._batch_files.clear()
        self._batch_refresh_list()

    def _run_batch(self):
        if not self._batch_files:
            QMessageBox.information(self, "案内", "先に処理するファイルを追加してください。")
            return
        start_dir = os.path.dirname(self._batch_files[0])
        out_dir = QFileDialog.getExistingDirectory(self, "保存先フォルダを選択", start_dir)
        if not out_dir:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = batch_transform_files(
                self._batch_files,
                out_dir,
                rotation_deg=int(self.batch_rot_combo.currentData() or 0),
                flip_mode=str(self.batch_flip_combo.currentData() or "none"),
                output_format=str(self.batch_fmt_combo.currentData() or "keep"),
                suffix=self.batch_suffix_edit.text(),
                pdf_dpi=int(self.batch_dpi_combo.currentData() or 150),
                jpeg_quality=self.batch_q_spin.value(),
                password_provider=self._ask_pdf_password,
                is_protected_fn=self._is_protected_fn,
                overwrite_existing=False,
                progress_cb=self._set_progress,
            )
            ok_cnt = len(res["succeeded"])
            out_cnt = sum(len(outs) for _, outs in res["succeeded"])
            sk_cnt = len(res["skipped"])
            fl_cnt = len(res["failed"])
            summary = f"一括処理完了: 成功 {ok_cnt} 件（出力 {out_cnt} ファイル）"
            if sk_cnt:
                summary += f" / スキップ {sk_cnt} 件"
            if fl_cnt:
                summary += f" / 失敗 {fl_cnt} 件"
            self._reset_progress(summary)

            lines = [summary]
            if res["notes"]:
                lines.append("")
                lines.extend(f"・{n}" for n in res["notes"])
            if res["skipped"]:
                lines.append("\n[スキップ]")
                lines.extend(f"・{os.path.basename(p)}: {r}" for p, r in res["skipped"][:10])
            if res["failed"]:
                lines.append("\n[失敗]")
                lines.extend(f"・{os.path.basename(p)}: {r}" for p, r in res["failed"][:10])

            if fl_cnt or sk_cnt or res["notes"]:
                QMessageBox.information(self, "一括処理結果", "\n".join(lines))

            if ok_cnt > 0 and self.batch_reveal_cb.isChecked():
                first_out = res["succeeded"][0][1][0]
                _reveal_in_explorer(first_out, select_file=(out_cnt == 1))
        except Exception as e:
            self._reset_progress("エラーが発生しました。")
            QMessageBox.critical(self, "一括処理エラー", f"一括処理中にエラーが発生しました。\n{e}")
        finally:
            QApplication.restoreOverrideCursor()

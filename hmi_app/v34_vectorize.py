"""手書き・スキャン・デジタル仕様書画像から罫線・枠・円・矢印をベクター抽出し、活字と整った線だけのPDFへ再構成するモジュール"""

from collections import deque
import math
import re

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage

from hmi_app.helpers import _get_pymupdf

_CJK_CHAR_RE = re.compile(r"[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]")
_DEFAULT_TEXT_COLOR = (0.07, 0.09, 0.12)
_DEFAULT_STROKE_COLOR = (0.14, 0.18, 0.23)

_NAMED_COLORS = {
    "black": (0.07, 0.09, 0.12),
    "dark": (0.14, 0.18, 0.23),
    "gray": (0.40, 0.45, 0.52),
    "grey": (0.40, 0.45, 0.52),
    "red": (0.78, 0.16, 0.16),
    "blue": (0.11, 0.31, 0.85),
    "green": (0.11, 0.50, 0.26),
    "orange": (0.82, 0.38, 0.08),
}


def resolve_named_or_rgb_color(value, default_color=_DEFAULT_TEXT_COLOR):
    """色名文字列や#RRGGBB、RGBタプルをPyMuPDF用RGB(0..1)へ安全に変換する"""
    if isinstance(value, (tuple, list)) and len(value) == 3:
        try:
            vals = [float(v) for v in value]
            if max(vals) > 1.0:
                vals = [v / 255.0 for v in vals]
            return tuple(max(0.0, min(1.0, v)) for v in vals)
        except Exception:
            return default_color
    if isinstance(value, str):
        s = value.strip().lower()
        if s in _NAMED_COLORS:
            return _NAMED_COLORS[s]
        if s.startswith("#") and len(s) == 7:
            try:
                return (int(s[1:3], 16) / 255.0, int(s[3:5], 16) / 255.0, int(s[5:7], 16) / 255.0)
            except Exception:
                return default_color
    return default_color


def _split_ascii_cjk_runs(text):
    """印刷可能ASCIIランと日本語・全角記号ランに分割し、半角英数字の不要な全角幅間延びを防ぐ"""
    if not text:
        return []
    runs = []
    cur = []
    cur_ascii = None
    for ch in text:
        code = ord(ch)
        is_ascii = 0x20 <= code <= 0x7E
        if cur_ascii is None:
            cur_ascii = is_ascii
            cur.append(ch)
        elif is_ascii == cur_ascii:
            cur.append(ch)
        else:
            runs.append((cur_ascii, "".join(cur)))
            cur_ascii = is_ascii
            cur = [ch]
    if cur:
        runs.append((bool(cur_ascii), "".join(cur)))
    return runs


def measure_mixed_text_width(text, fontsize, *, pymupdf_mod=None):
    """ASCII=helv（半角プロポーショナル）/ 日本語=japan（全角）の混在描画幅(pt)を正確に求める"""
    if not text:
        return 0.0
    pm = pymupdf_mod or _get_pymupdf()
    fs = max(1.0, float(fontsize))
    total = 0.0
    for is_ascii, seg in _split_ascii_cjk_runs(text):
        if is_ascii:
            try:
                total += float(pm.get_text_length(seg, fontname="helv", fontsize=fs))
            except Exception:
                total += len(seg) * fs * 0.52
        else:
            # PyMuPDF組み込みjapanフォントは全角文字がほぼ1.0em幅
            for ch in seg:
                total += fs * (1.0 if (ord(ch) >= 0x2000 or _CJK_CHAR_RE.match(ch)) else 0.58)
    return total


def insert_mixed_text(page, origin, text, *, fontsize, color=_DEFAULT_TEXT_COLOR, render_mode=0, bold=False):
    """半角英数字をhelv（またはhebo）、日本語をjapanで混在描画し、間延びのない正確な活字PDFを出力する"""
    if not text:
        return 0.0
    pm = _get_pymupdf()
    fs = max(1.0, float(fontsize))
    x, y = float(origin[0]), float(origin[1])
    start_x = x
    for is_ascii, seg in _split_ascii_cjk_runs(text):
        if not seg:
            continue
        if is_ascii:
            fn = "hebo" if bold else "helv"
            try:
                seg_w = float(pm.get_text_length(seg, fontname=fn, fontsize=fs))
            except Exception:
                seg_w = len(seg) * fs * 0.52
            page.insert_text((x, y), seg, fontname=fn, fontsize=fs, color=color, render_mode=render_mode)
        else:
            seg_w = 0.0
            for ch in seg:
                seg_w += fs * (1.0 if (ord(ch) >= 0x2000 or _CJK_CHAR_RE.match(ch)) else 0.58)
            if bold and render_mode == 0:
                page.insert_text(
                    (x, y), seg, fontname="japan", fontsize=fs, color=color, fill=color,
                    render_mode=2, border_width=max(0.02, fs * 0.026),
                )
            else:
                page.insert_text((x, y), seg, fontname="japan", fontsize=fs, color=color, render_mode=render_mode)
        x += seg_w
    return x - start_x


def _qimage_to_rgb_array(qimg, max_edge=1800):
    """QImageをRGBのnumpy配列(H, W, 3) uint8へ安全に変換する"""
    if qimg is None or qimg.isNull():
        return np.zeros((0, 0, 3), dtype=np.uint8)
    img = qimg
    if max(img.width(), img.height()) > max_edge:
        img = img.scaled(
            max_edge,
            max_edge,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    rgb = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h = rgb.width(), rgb.height()
    if w <= 0 or h <= 0:
        return np.zeros((0, 0, 3), dtype=np.uint8)
    bpl = rgb.bytesPerLine()
    ptr = rgb.constBits()
    raw = ptr.asstring(bpl * h)
    arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, bpl))
    return arr[:, : w * 3].reshape((h, w, 3)).copy()


def is_clean_white_background(qimg):
    """影・照明ムラのない白背景デジタル資料（仕様書JPG/PDF等）かを高速判定する"""
    rgb = _qimage_to_rgb_array(qimg, max_edge=480)
    if rgb.size == 0:
        return False
    rf = rgb[:, :, 0].astype(np.float32)
    gf = rgb[:, :, 1].astype(np.float32)
    bf = rgb[:, :, 2].astype(np.float32)
    gray = 0.299 * rf + 0.587 * gf + 0.114 * bf
    p80 = float(np.percentile(gray, 80))
    bright_ratio = float(np.mean(gray >= 232.0))
    bg_pixels = gray[gray >= 220.0]
    bg_std = float(np.std(bg_pixels)) if bg_pixels.size > 0 else 99.0
    return p80 >= 238.0 and bright_ratio >= 0.52 and bg_std <= 11.5


def is_faint_pencil_page(qimg):
    """白背景ながら薄い鉛筆・薄コピー文字が多く含まれるページかを輝度分布から判定する（AAエッジ偽陽性を除外）"""
    rgb = _qimage_to_rgb_array(qimg, max_edge=1200)
    if rgb.size == 0:
        return False
    rf = rgb[:, :, 0].astype(np.float32)
    gf = rgb[:, :, 1].astype(np.float32)
    bf = rgb[:, :, 2].astype(np.float32)
    gray = 0.299 * rf + 0.587 * gf + 0.114 * bf
    bg = float(np.percentile(gray, 90))
    if bg < 215.0:
        return False
    # 濃い文字の周囲1pxにあるアンチエイリアス中間調を除外し、本当に薄い筆跡・文字画素だけを数える
    vd = gray < 110.0
    h, w = vd.shape
    near_vd = vd.copy()
    if h >= 3 and w >= 3:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                y0s, y0e = max(0, -dy), min(h, h - dy)
                x0s, x0e = max(0, -dx), min(w, w - dx)
                y1s, y1e = max(0, dy), min(h, h + dy)
                x1s, x1e = max(0, dx), min(w, w + dx)
                near_vd[y1s:y1e, x1s:x1e] |= vd[y0s:y0e, x0s:x0e]
    faint = (gray >= 155.0) & (gray <= (bg - 18.0)) & (~near_vd)
    dark = gray < 145.0
    n_faint = int(np.count_nonzero(faint))
    n_dark = int(np.count_nonzero(dark))
    total_px = max(1, gray.size)
    if n_faint < max(200, int(total_px * 0.0020)):
        return False
    return (n_faint / max(1, n_faint + n_dark)) >= 0.40


def thicken_faint_pencil_qimage(qimg):
    """濃い印刷文字は潰さず、細く途切れやすい薄い鉛筆ストロークだけをわずかに太らせる"""
    if qimg is None or qimg.isNull():
        return qimg
    rgb = qimg.convertToFormat(QImage.Format.Format_RGB888)
    w, h = rgb.width(), rgb.height()
    if w < 3 or h < 3:
        return qimg
    bpl = rgb.bytesPerLine()
    raw = rgb.constBits().asstring(bpl * h)
    arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, bpl))[:, : w * 3].reshape((h, w, 3)).astype(np.float32)
    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    bg = float(np.percentile(gray, 90))
    if bg < 200.0:
        return qimg

    # 3x3十字近傍の最小輝度（細い鉛筆線を1px弱だけ滑らかに太らせる軽量侵食）
    padded = np.pad(gray, 1, mode="edge")
    cross_min = np.minimum.reduce([
        gray,
        padded[:-2, 1:-1],
        padded[2:, 1:-1],
        padded[1:-1, :-2],
        padded[1:-1, 2:],
    ])
    # 濃い・中間の印刷文字(<155)や細い漢字の内側隙間は絶対に潰さず、本当に薄い鉛筆域(155..bg-14)のみ穏やかに補強
    faint_edge = (cross_min >= 155.0) & (cross_min <= (bg - 14.0)) & (gray > cross_min + 4.0)
    blended_gray = np.where(faint_edge, cross_min * 0.62 + gray * 0.38, gray)
    ratio = np.where(gray > 1.0, blended_gray / np.maximum(1.0, gray), 1.0)
    out = np.clip(arr * ratio[:, :, None], 0.0, 255.0).astype(np.uint8)
    return QImage(out.tobytes(), w, h, w * 3, QImage.Format.Format_RGB888).copy()


def boost_faint_pencil_qimage(qimg):
    """背景の白さを維持したまま、薄い鉛筆書き・薄文字だけを濃く引き締めるソフトレベル/ガンマ補正"""
    if qimg is None or qimg.isNull():
        return qimg
    rgb = qimg.convertToFormat(QImage.Format.Format_RGB888)
    w, h = rgb.width(), rgb.height()
    if w <= 0 or h <= 0:
        return qimg
    bpl = rgb.bytesPerLine()
    raw = rgb.constBits().asstring(bpl * h)
    arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, bpl))[:, : w * 3].reshape((h, w, 3)).astype(np.float32)
    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    # 紙の白さは90パーセンタイルを基準に白く固定し、薄いインク（gray < white_pt）をガンマで強調
    white_pt = float(max(210.0, min(252.0, np.percentile(gray, 90) - 8.0)))
    black_pt = 45.0
    norm = np.clip((gray - black_pt) / max(1.0, (white_pt - black_pt)), 0.0, 1.0)
    # 薄い鉛筆域(norm=0.6..0.95)をより濃く押し下げ、色味は輝度比で維持
    new_gray = (np.power(norm, 2.15)) * 255.0
    # 背景ノイズを増やさないため、元から白に近い領域(norm >= 0.96)はそのまま255へ滑らかに戻す
    new_gray = np.where(norm >= 0.96, 255.0, new_gray)
    ratio = np.where(gray > 1.0, new_gray / np.maximum(1.0, gray), 1.0)
    out = np.clip(arr * ratio[:, :, None], 0.0, 255.0).astype(np.uint8)
    out_bytes = out.tobytes()
    return QImage(out_bytes, w, h, w * 3, QImage.Format.Format_RGB888).copy()


def _compute_ink_mask(rgb, *, gray_drop=36.0, sat_thresh=58.0, sat_drop=16.0):
    """影ムラ・色インク（赤ペン/青ペン/黒ペン）に強い二値インクマスクを生成する"""
    if rgb.size == 0:
        return np.zeros((0, 0), dtype=bool)
    rf = rgb[:, :, 0].astype(np.float32)
    gf = rgb[:, :, 1].astype(np.float32)
    bf = rgb[:, :, 2].astype(np.float32)
    gray = 0.299 * rf + 0.587 * gf + 0.114 * bf
    mx = np.maximum(np.maximum(rf, gf), bf)
    mn = np.minimum(np.minimum(rf, gf), bf)
    sat = mx - mn

    bg = float(max(120.0, np.percentile(gray, 88)))
    return (bg - gray >= gray_drop) | ((sat >= sat_thresh) & (bg - gray >= sat_drop))


def _normalize_ink_color(rgb_pixels, *, default_color=_DEFAULT_STROKE_COLOR):
    """インク画素群の中央値RGBから、見やすい活字/罫線用の正規化RGB(0..1)を返す"""
    if rgb_pixels is None or len(rgb_pixels) == 0:
        return default_color
    med = np.median(rgb_pixels.astype(np.float32), axis=0)
    r, g, b = float(med[0]), float(med[1]), float(med[2])
    mx = max(r, g, b)
    mn = min(r, g, b)
    sat = mx - mn
    if sat < 40.0:
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        if lum > 165.0:
            return (0.42, 0.46, 0.52)
        return default_color
    if r >= g + 34.0 and r >= b + 34.0:
        return (0.78, 0.16, 0.16)
    if b >= r + 34.0 and b >= g + 15.0:
        return (0.11, 0.31, 0.85)
    if g >= r + 30.0 and g >= b + 20.0:
        return (0.11, 0.50, 0.26)
    scale = min(1.0, 190.0 / max(1.0, mx))
    return (max(0.05, r * scale / 255.0), max(0.05, g * scale / 255.0), max(0.05, b * scale / 255.0))


def sample_text_ink_color(qimg, bbox, *, default_color=_DEFAULT_TEXT_COLOR):
    """指定テキスト領域内のインク画素から活字色を推定する（ClearType黒文字の偽色を防ぎ本物の赤・青字だけ反映）"""
    if qimg is None or qimg.isNull() or not bbox:
        return default_color
    w, h = qimg.width(), qimg.height()
    if w <= 0 or h <= 0:
        return default_color
    x0 = max(0, min(w - 1, int(math.floor(bbox[0] * w))))
    y0 = max(0, min(h - 1, int(math.floor(bbox[1] * h))))
    x1 = max(x0 + 1, min(w, int(math.ceil(bbox[2] * w))))
    y1 = max(y0 + 1, min(h, int(math.ceil(bbox[3] * h))))
    crop = qimg.copy(x0, y0, x1 - x0, y1 - y0)
    rgb = _qimage_to_rgb_array(crop, max_edge=280)
    if rgb.size == 0:
        return default_color
    ink = _compute_ink_mask(rgb)
    px = rgb[ink]
    if len(px) < 5:
        return default_color
    # ClearTypeサブピクセル由来の偽色（黒文字の左右に出るわずかなRGBにじみ）を排除
    pf = px.astype(np.float32)
    sat = np.max(pf, axis=1) - np.min(pf, axis=1)
    vivid = pf[sat >= 65.0]
    if len(vivid) < max(5, int(len(px) * 0.35)):
        return default_color
    return _normalize_ink_color(vivid, default_color=default_color)


def _dilate_vertical(mask, radius):
    """縦方向に±radius pxの簡易maxプーリング膨張を行う（手書き線のわずかな波打ち許容）"""
    if radius <= 0:
        return mask
    h, _w = mask.shape
    out = mask.copy()
    for d in range(1, radius + 1):
        out[d:, :] |= mask[: h - d, :]
        out[: h - d, :] |= mask[d:, :]
    return out


def _horizontal_window_sum(mask, win):
    """各ピクセルを中心とした水平幅winの合計をcumsumで高速計算する"""
    h, w = mask.shape
    if win <= 1 or w < win:
        return np.zeros((h, w), dtype=np.int32)
    padded = np.zeros((h, w + 1), dtype=np.int32)
    padded[:, 1:] = np.cumsum(mask.astype(np.int32), axis=1)
    half = win // 2
    cols = np.arange(w)
    c0 = np.clip(cols - half, 0, w)
    c1 = np.clip(cols + (win - half), 0, w)
    return padded[:, c1] - padded[:, c0]


def _connected_components_sparse(mask, *, min_pixels=8, max_components=600, bbox_only=False):
    """スパース二値マスクから8近傍連結成分を高速に列挙する（scipy不要）"""
    ys_all, xs_all = np.nonzero(mask)
    total_px = len(ys_all)
    if total_px == 0 or total_px > 320000:
        return []
    h, w = mask.shape
    visited = np.zeros((h, w), dtype=bool)
    comps = []
    for start_y, start_x in zip(ys_all.tolist(), xs_all.tolist(), strict=False):
        if visited[start_y, start_x]:
            continue
        visited[start_y, start_x] = True
        q = deque([(start_y, start_x)])
        c_ys = []
        c_xs = []
        min_y = max_y = start_y
        min_x = max_x = start_x
        while q:
            cy, cx = q.popleft()
            if not bbox_only:
                c_ys.append(cy)
                c_xs.append(cx)
            else:
                if cy < min_y:
                    min_y = cy
                elif cy > max_y:
                    max_y = cy
                if cx < min_x:
                    min_x = cx
                elif cx > max_x:
                    max_x = cx
            y0 = cy - 1 if cy > 0 else 0
            y1 = cy + 2 if cy + 2 < h else h
            x0 = cx - 1 if cx > 0 else 0
            x1 = cx + 2 if cx + 2 < w else w
            for ny in range(y0, y1):
                for nx in range(x0, x1):
                    if mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        q.append((ny, nx))
        if bbox_only:
            comps.append((min_x, min_y, max_x, max_y))
        elif len(c_ys) >= min_pixels:
            comps.append((np.asarray(c_ys, dtype=np.int32), np.asarray(c_xs, dtype=np.int32)))
        if len(comps) >= max_components:
            break
    return comps


def _is_line_inside_text_artifact(x0, y0, x1, y1, text_boxes_px, *, axis="h"):
    """文字の画（「一」「ロ」「十」「L」など）を誤って罫線扱いしていないか判定する"""
    if not text_boxes_px:
        return False
    ln_len = max(1.0, abs(x1 - x0)) if axis == "h" else max(1.0, abs(y1 - y0))
    y_mid = 0.5 * (y0 + y1)
    x_mid = 0.5 * (x0 + x1)

    for bx0, by0, bx1, by1 in text_boxes_px:
        bw = max(1.0, bx1 - bx0)
        bh = max(1.0, by1 - by0)
        if axis == "h":
            if not (by0 - 2.0 <= y_mid <= by1 + 2.0):
                continue
            ov_x = min(x1, bx1) - max(x0, bx0)
            if ov_x <= 0.0:
                continue
            is_underline = y_mid >= by0 + bh * 0.72 and ln_len >= bw * 0.88
            extends_far = (x0 <= bx0 - bh * 1.1) or (x1 >= bx1 + bh * 1.1) or (ln_len >= bw * 1.45)
            if is_underline or extends_far:
                continue
            if ov_x / ln_len >= 0.52 and ln_len < bw * 1.12:
                return True
        else:
            if not (bx0 - 2.0 <= x_mid <= bx1 + 2.0):
                continue
            ov_y = min(y1, by1) - max(y0, by0)
            if ov_y <= 0.0:
                continue
            extends_far = (y0 <= by0 - bh * 0.8) or (y1 >= by1 + bh * 0.8) or (ln_len >= bh * 2.1)
            if extends_far:
                continue
            if ov_y / ln_len >= 0.52 and ln_len < bh * 1.7:
                return True
    return False


def _is_true_single_stroke_band(sub_ink, *, white_bg=False):
    """候補領域が「1本の連続罫線」か「未認識の文字行（上下に分かれた短画の集合）」かを厳密判定する"""
    if sub_ink.size == 0:
        return False
    sh, sw = sub_ink.shape
    col_has = np.any(sub_ink, axis=0)
    nz_cols = int(np.count_nonzero(col_has))
    if nz_cols < 8:
        return False

    # 1) 各列における縦方向 0→1 遷移数（文字の列は2段以上に分かれる箇所が多発する）
    if sh >= 2:
        padded = np.zeros((sh + 1, sw), dtype=np.int8)
        padded[1:, :] = sub_ink.astype(np.int8)
        transitions = np.sum(np.diff(padded, axis=0) == 1, axis=0)
    else:
        transitions = col_has.astype(np.int32)
    multi_seg_ratio = float(np.count_nonzero(transitions[col_has] >= 2)) / float(nz_cols)
    max_multi = 0.14 if white_bg else 0.18
    if multi_seg_ratio > max_multi:
        return False

    # 2) 各列でのインク連続率（実インク画素数 / その列の上下スパン）
    col_counts = np.sum(sub_ink, axis=0)
    valid = col_has
    y_idx = np.arange(sh, dtype=np.int32)[:, None]
    y_min = np.min(np.where(sub_ink, y_idx, sh), axis=0)[valid]
    y_max = np.max(np.where(sub_ink, y_idx, -1), axis=0)[valid]
    y_span = np.maximum(1, y_max - y_min + 1)
    solid_ratios = col_counts[valid].astype(np.float32) / y_span.astype(np.float32)
    min_solid = 0.78 if white_bg else 0.72
    if float(np.mean(solid_ratios)) < min_solid:
        return False

    return True


def _detect_axis_lines(ink, rgb, text_boxes_px, *, axis="h", detect_colors=True, white_bg=False):
    """手書き波打ち線と1〜2pxの細いデジタル表罫線の双方に強く、かつ文字行を絶対に線と誤認しない軸線検出"""
    if axis == "v":
        work_ink = ink.T
        work_rgb = np.swapaxes(rgb, 0, 1)
        work_boxes = [(by0, bx0, by1, bx1) for (bx0, by0, bx1, by1) in text_boxes_px]
    else:
        work_ink = ink
        work_rgb = rgb
        work_boxes = text_boxes_px

    h, w = work_ink.shape
    if h < 16 or w < 32:
        return [], np.zeros_like(ink, dtype=bool)

    min_len = max(36, int(round(w * (0.040 if white_bg else 0.045))))
    # 白背景デジタル仕様書では文字行同士の結合を防ぐため縦膨張を最小1pxに抑える
    band_r = 1 if white_bg else max(2, min(4, int(round(h * 0.0032))))
    win = max(16, min(48, int(round(min_len * 0.42))))

    v_dil = _dilate_vertical(work_ink, radius=band_r)
    h_sum = _horizontal_window_sum(v_dil, win)
    seed = v_dil & (h_sum >= int(math.ceil(win * (0.68 if white_bg else 0.62))))

    # 縦方向に極端に厚すぎる塊（ベタ塗り帯・写真・未認識の縦密文字ブロック）を除外
    v_thick_win = max(11, min(25, int(round(h * 0.020))))
    if h > v_thick_win:
        v_pad = np.zeros((h + 1, w), dtype=np.int32)
        v_pad[1:, :] = np.cumsum(work_ink.astype(np.int32), axis=0)
        rows = np.arange(h)
        r0 = np.clip(rows - v_thick_win // 2, 0, h)
        r1 = np.clip(rows + (v_thick_win - v_thick_win // 2), 0, h)
        v_sum = v_pad[r1, :] - v_pad[r0, :]
        seed &= v_sum <= max(10, int(round(v_thick_win * 0.62)))

    # 白背景の細かい表で1pxの細い線から生まれる多数の線分も確実に拾う
    if white_bg:
        # 縦方向の1pxデジタル罫線と交わる部分を少しだけ切り離さずに追うため膨張済みシードを使用
        strict_line_row = _horizontal_window_sum(work_ink, max(24, min(64, int(round(w * 0.065)))))
        seed |= work_ink & (strict_line_row >= int(math.ceil(max(24, min(64, int(round(w * 0.065)))) * 0.88)))

    comps = _connected_components_sparse(seed, min_pixels=max(18, min_len), max_components=500, bbox_only=True)
    detected = []
    used_mask = np.zeros_like(work_ink, dtype=bool)

    for min_x, min_y, max_x, max_y in comps:
        span_x = max_x - min_x + 1
        span_y = max_y - min_y + 1
        if span_x < min_len:
            continue
        if span_y > max(22, int(span_x * 0.20)):
            continue

        ry0 = max(0, min_y - band_r)
        ry1 = min(h, max_y + band_r + 1)
        rx0 = max(0, min_x)
        rx1 = min(w, max_x + 1)
        sub_ink = work_ink[ry0:ry1, rx0:rx1]
        if sub_ink.size == 0:
            continue

        # 実際の元インクでの列占有率・単一線らしさチェック（未認識文字行を100%排除）
        col_has = np.any(sub_ink, axis=0)
        fill_ratio = float(np.count_nonzero(col_has)) / float(max(1, span_x))
        if fill_ratio < (0.72 if white_bg else 0.62):
            continue

        col_counts = np.sum(sub_ink, axis=0)
        nz_counts = col_counts[col_counts > 0]
        if len(nz_counts) == 0:
            continue
        med_thick = float(np.median(nz_counts))
        if med_thick > max(10.0, min(h, w) * 0.015):
            continue

        # 1本連続線判定（文字の行は上下に分かれる列が多くここで確実に落とす）
        if not _is_true_single_stroke_band(sub_ink, white_bg=white_bg):
            continue

        # デジタル仕様書における「細い線のみ」の列（交差部や端を除く）のy位置精度検証
        y_indices = np.arange(ry0, ry1, dtype=np.float32)[:, None]
        denom = np.maximum(1, col_counts).astype(np.float32)
        y_cent = np.sum(sub_ink.astype(np.float32) * y_indices, axis=0) / denom
        xs_fit = np.arange(rx0, rx1, dtype=np.float32)[col_has]
        ys_fit = y_cent[col_has]
        if len(xs_fit) < 10:
            continue

        y_med = float(np.median(ys_fit))
        y_std = float(np.std(ys_fit))
        if y_std > max(10.0, span_x * 0.075):
            continue

        # 罫線としての上下エッジの均一性チェック（文字の行は縦厚が暴れる）
        if len(nz_counts) >= 12:
            p90_thick = float(np.percentile(nz_counts, 90))
            if med_thick <= 3.0 and p90_thick > 9.0:
                # 交差縦線によるわずかなスパイクは許容するため p75 でも確認
                if float(np.percentile(nz_counts, 75)) > 6.5:
                    continue

        x_mean = float(np.mean(xs_fit))
        y_mean = float(np.mean(ys_fit))
        var_x = float(np.sum((xs_fit - x_mean) ** 2))
        slope = float(np.sum((xs_fit - x_mean) * (ys_fit - y_mean)) / max(1.0, var_x))
        intercept = y_mean - slope * x_mean
        resid = ys_fit - (slope * xs_fit + intercept)
        rms = float(np.sqrt(np.mean(resid ** 2)))
        if rms > max(3.6 if white_bg else 5.5, span_x * 0.025):
            continue

        # ほぼ水平（または垂直）なら完全に軸平行の線へスナップ
        if abs(slope) <= 0.06:
            near = np.abs(ys_fit - y_med) <= max(3.0, med_thick * 1.4)
            y_snap = float(np.median(ys_fit[near])) if np.any(near) else y_med
            lx0, ly0, lx1, ly1 = float(rx0), y_snap, float(rx1 - 1), y_snap
            is_diag = False
        elif abs(slope) <= 0.35 and rms <= max(3.8, span_x * 0.02):
            lx0 = float(rx0)
            ly0 = slope * lx0 + intercept
            lx1 = float(rx1 - 1)
            ly1 = slope * lx1 + intercept
            is_diag = True
        else:
            continue

        if _is_line_inside_text_artifact(lx0, ly0, lx1, ly1, work_boxes, axis="h"):
            continue

        color = _DEFAULT_STROKE_COLOR
        if detect_colors:
            px_rgb = work_rgb[ry0:ry1, rx0:rx1][sub_ink]
            color = _normalize_ink_color(px_rgb, default_color=_DEFAULT_STROKE_COLOR)

        pad_t = max(2, int(math.ceil(med_thick * 0.9 + 2)))
        my0 = max(0, int(round(min(ly0, ly1))) - pad_t)
        my1 = min(h, int(round(max(ly0, ly1))) + pad_t + 1)
        used_mask[my0:my1, rx0:rx1] = True

        item = {
            "x0": lx0, "y0": ly0, "x1": lx1, "y1": ly1,
            "thick": max(0.8, min(8.0, med_thick)),
            "color": color,
            "kind": "diag" if is_diag else "h",
        }
        if axis == "v":
            detected.append({
                "x0": item["y0"], "y0": item["x0"], "x1": item["y1"], "y1": item["x1"],
                "thick": item["thick"], "color": item["color"],
                "kind": "diag" if is_diag else "v",
            })
        else:
            detected.append(item)

    if axis == "v":
        used_mask = used_mask.T
    return detected, used_mask


def _detect_thin_table_rules(ink, rgb, text_boxes_px, *, axis="h", detect_colors=True):
    """白背景仕様書の極細1〜2px罫線を1行ごとの連続ランから高速・確実に救済検出する"""
    if axis == "v":
        work_ink = ink.T
        work_rgb = np.swapaxes(rgb, 0, 1)
        work_boxes = [(by0, bx0, by1, bx1) for (bx0, by0, bx1, by1) in text_boxes_px]
    else:
        work_ink = ink
        work_rgb = rgb
        work_boxes = text_boxes_px

    h, w = work_ink.shape
    min_run = max(55, int(round(w * 0.085)))
    # 各行（または列）の中で一定以上の連続インクが走る箇所を抽出
    row_sums = np.sum(work_ink, axis=1)
    cand_rows = np.nonzero(row_sums >= min_run)[0]
    if len(cand_rows) == 0:
        return []

    found = []
    max_gap = max(2, int(round(w * 0.0025)))
    for y in cand_rows.tolist():
        row = work_ink[y, :]
        # 上下1px以内も考慮して細線の微小なアンチエイリアス途切れを連結
        if y > 0:
            row_ext = row | work_ink[y - 1, :]
        else:
            row_ext = row
        if y + 1 < h:
            row_ext = row_ext | work_ink[y + 1, :]
        xs = np.nonzero(row_ext)[0]
        if len(xs) < min_run:
            continue
        # 連続セグメント抽出（微小ギャップ許容）
        breaks = np.nonzero(np.diff(xs) > max_gap)[0]
        starts = np.concatenate(([0], breaks + 1))
        ends = np.concatenate((breaks, [len(xs) - 1]))
        for s_i, e_i in zip(starts.tolist(), ends.tolist(), strict=False):
            x0, x1 = int(xs[s_i]), int(xs[e_i])
            span = x1 - x0 + 1
            if span < min_run:
                continue
            # 文字の横並びを排除するため、元画像のy行単体での占有率と上下分離をチェック
            ry0, ry1 = max(0, y - 2), min(h, y + 3)
            sub = work_ink[ry0:ry1, x0:x1 + 1]
            # 行 y 自体で本当に80%以上連続しているか
            if float(np.count_nonzero(work_ink[y, x0:x1 + 1])) / float(span) < 0.80:
                continue
            if not _is_true_single_stroke_band(sub, white_bg=True):
                continue
            # 上下3pxの外側が文字でぎっしり埋まっていないことを確認（文字行の真ん中の横棒排除）
            if y >= 4 and y + 4 < h:
                above_cnt = float(np.mean(work_ink[y - 4:y - 2, x0:x1 + 1]))
                below_cnt = float(np.mean(work_ink[y + 3:y + 5, x0:x1 + 1]))
                if above_cnt > 0.32 and below_cnt > 0.32:
                    continue
            if _is_line_inside_text_artifact(float(x0), float(y), float(x1), float(y), work_boxes, axis="h"):
                continue

            col_counts = np.sum(sub, axis=0)
            nz = col_counts[col_counts > 0]
            med_t = float(np.median(nz)) if len(nz) else 1.0
            if med_t > 6.0:
                continue
            color = _DEFAULT_STROKE_COLOR
            if detect_colors:
                color = _normalize_ink_color(work_rgb[ry0:ry1, x0:x1 + 1][sub], default_color=_DEFAULT_STROKE_COLOR)
            if axis == "v":
                found.append({
                    "x0": float(y), "y0": float(x0), "x1": float(y), "y1": float(x1),
                    "thick": max(0.8, min(4.0, med_t)), "color": color, "kind": "v",
                })
            else:
                found.append({
                    "x0": float(x0), "y0": float(y), "x1": float(x1), "y1": float(y),
                    "thick": max(0.8, min(4.0, med_t)), "color": color, "kind": "h",
                })
    return found


def _merge_collinear_lines(lines, *, axis="h", img_w=1000, img_h=1000, white_bg=False):
    """同一直線上にある近接・重複の水平線/垂直線断片を1本に統合する"""
    if not lines:
        return []
    pos_tol = max(3.5, (img_h if axis == "h" else img_w) * (0.0045 if white_bg else 0.0085))
    gap_tol = max(8.0, (img_w if axis == "h" else img_h) * (0.012 if white_bg else 0.016))

    sorted_lines = sorted(
        lines,
        key=lambda d: (
            (d["y0"] + d["y1"]) * 0.5 if axis == "h" else (d["x0"] + d["x1"]) * 0.5,
            min(d["x0"], d["x1"]) if axis == "h" else min(d["y0"], d["y1"]),
        ),
    )
    groups = []
    for ln in sorted_lines:
        pos = (ln["y0"] + ln["y1"]) * 0.5 if axis == "h" else (ln["x0"] + ln["x1"]) * 0.5
        a0 = min(ln["x0"], ln["x1"]) if axis == "h" else min(ln["y0"], ln["y1"])
        a1 = max(ln["x0"], ln["x1"]) if axis == "h" else max(ln["y0"], ln["y1"])
        placed = False
        for g in groups:
            if abs(pos - g["pos"]) <= pos_tol and ln["color"] == g["color"]:
                if a0 <= g["a1"] + gap_tol and a1 >= g["a0"] - gap_tol:
                    new_w = a1 - a0
                    tot_w = g["weight"] + new_w
                    g["pos"] = (g["pos"] * g["weight"] + pos * new_w) / max(1.0, tot_w)
                    g["thick"] = (g["thick"] * g["weight"] + ln["thick"] * new_w) / max(1.0, tot_w)
                    g["a0"] = min(g["a0"], a0)
                    g["a1"] = max(g["a1"], a1)
                    g["weight"] = tot_w
                    placed = True
                    break
        if not placed:
            groups.append({
                "pos": pos, "a0": a0, "a1": a1,
                "thick": ln["thick"], "color": ln["color"],
                "weight": max(1.0, a1 - a0),
            })

    out = []
    for g in groups:
        if axis == "h":
            out.append({
                "x0": g["a0"], "y0": g["pos"], "x1": g["a1"], "y1": g["pos"],
                "thick": g["thick"], "color": g["color"], "kind": "h",
            })
        else:
            out.append({
                "x0": g["pos"], "y0": g["a0"], "x1": g["pos"], "y1": g["a1"],
                "thick": g["thick"], "color": g["color"], "kind": "v",
            })
    return out


def _snap_line_intersections(h_lines, v_lines, *, tol=14.0):
    """水平線と垂直線の端点が近い箇所を厳密な交点へスナップし、表・囲み枠の角をピタッと揃える"""
    for hl in h_lines:
        hy = hl["y0"]
        for vl in v_lines:
            vx = vl["x0"]
            if vl["y0"] - tol <= hy <= vl["y1"] + tol and hl["x0"] - tol <= vx <= hl["x1"] + tol:
                if abs(hl["x0"] - vx) <= tol:
                    hl["x0"] = vx
                if abs(hl["x1"] - vx) <= tol:
                    hl["x1"] = vx
                if abs(vl["y0"] - hy) <= tol:
                    vl["y0"] = hy
                if abs(vl["y1"] - hy) <= tol:
                    vl["y1"] = hy


def _extract_closed_rects(h_lines, v_lines, *, tol=6.0):
    """ぴったり角で接続された4辺の独立四角枠をrect要素へ昇格し、継ぎ目のない角で描く"""
    used_h = set()
    used_v = set()
    rects = []
    for i, top in enumerate(h_lines):
        if i in used_h:
            continue
        for j, bot in enumerate(h_lines):
            if j <= i or j in used_h or bot["color"] != top["color"]:
                continue
            if abs(top["x0"] - bot["x0"]) > tol or abs(top["x1"] - bot["x1"]) > tol:
                continue
            y0, y1 = min(top["y0"], bot["y0"]), max(top["y0"], bot["y0"])
            if y1 - y0 < 18.0:
                continue
            x0, x1 = top["x0"], top["x1"]
            left_idx = None
            right_idx = None
            for k, vl in enumerate(v_lines):
                if k in used_v or vl["color"] != top["color"]:
                    continue
                if abs(vl["y0"] - y0) <= tol and abs(vl["y1"] - y1) <= tol:
                    if left_idx is None and abs(vl["x0"] - x0) <= tol:
                        left_idx = k
                    elif right_idx is None and abs(vl["x0"] - x1) <= tol:
                        right_idx = k
            if left_idx is not None and right_idx is not None:
                rects.append({
                    "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                    "thick": (top["thick"] + bot["thick"] + v_lines[left_idx]["thick"] + v_lines[right_idx]["thick"]) * 0.25,
                    "color": top["color"],
                })
                used_h.update((i, j))
                used_v.update((left_idx, right_idx))
                break
    rem_h = [hl for idx, hl in enumerate(h_lines) if idx not in used_h]
    rem_v = [vl for idx, vl in enumerate(v_lines) if idx not in used_v]
    return rects, rem_h, rem_v


def _detect_ellipses_first(ink, rgb, *, detect_colors=True):
    """罫線検出より先に、中抜けの円・楕円（丸印・囲み丸）を連結成分から検出し、マスクを返す"""
    h, w = ink.shape
    min_dim = min(h, w)
    step = 2 if max(h, w) > 850 else 1
    if step == 2:
        hh = (h // 2) * 2
        ww = (w // 2) * 2
        small = ink[:hh, :ww].reshape(hh // 2, 2, ww // 2, 2).any(axis=(1, 3))
    else:
        small = ink

    comps = _connected_components_sparse(small, min_pixels=max(16, 48 // (step * step)), max_components=320)
    ellipses = []
    used_mask = np.zeros_like(ink, dtype=bool)

    for cy_arr, cx_arr in comps:
        ys = cy_arr.astype(np.float32) * step
        xs = cx_arr.astype(np.float32) * step
        bx0, bx1 = float(xs.min()), float(xs.max())
        by0, by1 = float(ys.min()), float(ys.max())
        bw = bx1 - bx0 + step
        bh = by1 - by0 + step
        if bw < max(26.0, min_dim * 0.032) or bh < max(26.0, min_dim * 0.032):
            continue
        aspect = bw / max(1.0, bh)
        if not (0.50 <= aspect <= 2.0):
            continue
        if bw > w * 0.72 and bh > h * 0.72:
            continue

        cx_e = 0.5 * (bx0 + bx1)
        cy_e = 0.5 * (by0 + by1)
        rx = max(10.0, 0.5 * bw)
        ry = max(10.0, 0.5 * bh)
        norm_r = np.sqrt(((xs - cx_e) / rx) ** 2 + ((ys - cy_e) / ry) ** 2)
        r_med = float(np.median(norm_r))
        r_std = float(np.std(norm_r))
        r_p95 = float(np.percentile(norm_r, 95))
        if not (0.84 <= r_med <= 1.15) or r_std > 0.14 or r_p95 > 1.24:
            continue
        in_inner = int(np.count_nonzero(norm_r <= 0.58))
        if in_inner > max(1, int(len(xs) * 0.07)):
            continue
        angles = np.arctan2((ys - cy_e) / ry, (xs - cx_e) / rx)
        sectors = np.clip(((angles + math.pi) / (2.0 * math.pi) * 12).astype(np.int32), 0, 11)
        if len(np.unique(sectors)) < 11:
            continue

        yi = np.clip(ys.astype(np.int32), 0, h - 1)
        xi = np.clip(xs.astype(np.int32), 0, w - 1)
        color = _DEFAULT_STROKE_COLOR
        if detect_colors:
            color = _normalize_ink_color(rgb[yi, xi], default_color=_DEFAULT_STROKE_COLOR)
        a_r = rx * r_med
        b_r = ry * r_med
        h_val = ((a_r - b_r) ** 2) / max(1.0, (a_r + b_r) ** 2)
        perim = math.pi * (a_r + b_r) * (1.0 + (3.0 * h_val) / (10.0 + math.sqrt(max(0.0, 4.0 - 3.0 * h_val))))
        est_area = float(len(xs)) * float(step * step)
        thick = max(1.8, min(6.0, est_area / max(1.0, perim)))
        ellipses.append({"cx": cx_e, "cy": cy_e, "rx": a_r, "ry": b_r, "thick": thick, "color": color})
        pad = max(2, int(round(thick * 1.1)))
        for py_v, px_v in zip(yi.tolist(), xi.tolist(), strict=False):
            used_mask[max(0, py_v - pad):min(h, py_v + pad + 1), max(0, px_v - pad):min(w, px_v + pad + 1)] = True

    return ellipses, used_mask


def _detect_remaining_shapes(ink, rgb, exclude_mask, *, detect_colors=True):
    """水平/垂直罫線とテキストを除外した残りインクから斜め直線・手書き丸/楕円を抽出する"""
    rem = ink & (~exclude_mask)
    if int(np.count_nonzero(rem)) < 20:
        return [], []

    h, w = rem.shape
    min_dim = min(h, w)
    step = 2 if max(h, w) > 850 else 1
    if step == 2:
        hh = (h // 2) * 2
        ww = (w // 2) * 2
        small = rem[:hh, :ww].reshape(hh // 2, 2, ww // 2, 2).any(axis=(1, 3))
    else:
        small = rem

    comps = _connected_components_sparse(small, min_pixels=max(8, 22 // (step * step)), max_components=240)
    diag_lines = []
    ellipses = []

    for cy_arr, cx_arr in comps:
        ys = cy_arr.astype(np.float32) * step
        xs = cx_arr.astype(np.float32) * step
        if len(xs) < 10:
            continue
        bx0, bx1 = float(xs.min()), float(xs.max())
        by0, by1 = float(ys.min()), float(ys.max())
        bw = bx1 - bx0 + step
        bh = by1 - by0 + step
        if max(bw, bh) < max(22.0, min_dim * 0.030):
            continue

        mx, my = float(xs.mean()), float(ys.mean())
        dx = xs - mx
        dy = ys - my
        pts = np.vstack([dx, dy])
        cov = (pts @ pts.T) / max(1.0, float(len(xs)))
        evals, evecs = np.linalg.eigh(cov)
        lam_min = max(0.2, float(evals[0]))
        lam_max = max(0.2, float(evals[1]))
        axis_ratio = math.sqrt(lam_max / lam_min)

        if axis_ratio >= 5.8 and math.sqrt(lam_max) * 3.4 >= max(30.0, min_dim * 0.042):
            v_maj = evecs[:, 1]
            v_min = evecs[:, 0]
            proj_maj = dx * v_maj[0] + dy * v_maj[1]
            proj_min = dx * v_min[0] + dy * v_min[1]
            t0, t1 = float(proj_maj.min()), float(proj_maj.max())
            line_len = t1 - t0
            if line_len >= max(30.0, min_dim * 0.042) and float(np.std(proj_min)) <= max(3.6, line_len * 0.03):
                bins = np.clip(((proj_maj - t0) / max(1.0, line_len) * 20).astype(np.int32), 0, 19)
                if int(len(np.unique(bins))) >= 13:
                    p0x = mx + float(v_maj[0]) * t0
                    p0y = my + float(v_maj[1]) * t0
                    p1x = mx + float(v_maj[0]) * t1
                    p1y = my + float(v_maj[1]) * t1
                    color = _DEFAULT_STROKE_COLOR
                    if detect_colors:
                        yi = np.clip(ys.astype(np.int32), 0, h - 1)
                        xi = np.clip(xs.astype(np.int32), 0, w - 1)
                        color = _normalize_ink_color(rgb[yi, xi], default_color=_DEFAULT_STROKE_COLOR)
                    diag_lines.append({
                        "x0": p0x, "y0": p0y, "x1": p1x, "y1": p1y,
                        "thick": max(1.2, min(5.0, float(np.std(proj_min)) * 2.1)),
                        "color": color, "kind": "diag",
                    })
                    continue

        if bw >= 24.0 and bh >= 24.0 and 0.48 <= (bw / max(1.0, bh)) <= 2.1:
            cx_e = 0.5 * (bx0 + bx1)
            cy_e = 0.5 * (by0 + by1)
            rx = max(6.0, 0.5 * bw)
            ry = max(6.0, 0.5 * bh)
            norm_r = np.sqrt(((xs - cx_e) / rx) ** 2 + ((ys - cy_e) / ry) ** 2)
            r_med = float(np.median(norm_r))
            r_std = float(np.std(norm_r))
            if 0.80 <= r_med <= 1.18 and r_std <= 0.18:
                in_inner = int(np.count_nonzero(norm_r <= 0.55))
                if in_inner <= max(1, int(len(xs) * 0.08)):
                    angles = np.arctan2((ys - cy_e) / ry, (xs - cx_e) / rx)
                    sectors = np.clip(((angles + math.pi) / (2.0 * math.pi) * 12).astype(np.int32), 0, 11)
                    if len(np.unique(sectors)) >= 10:
                        color = _DEFAULT_STROKE_COLOR
                        if detect_colors:
                            yi = np.clip(ys.astype(np.int32), 0, h - 1)
                            xi = np.clip(xs.astype(np.int32), 0, w - 1)
                            color = _normalize_ink_color(rgb[yi, xi], default_color=_DEFAULT_STROKE_COLOR)
                        ellipses.append({
                            "cx": cx_e, "cy": cy_e, "rx": rx * r_med, "ry": ry * r_med,
                            "thick": max(1.5, min(5.0, float(np.std(norm_r) * max(rx, ry) * 1.15))),
                            "color": color,
                        })
    return diag_lines, ellipses


def _score_arrow_tip(tx, ty, dir_x, dir_y, head_len, side_reach, ink, exclude_text_mask, w, h):
    """先端から後方へ斜めに広がる両側ウィングのみを矢印ヘッドとして高信頼採点する（T字交差を除外）"""
    sx0 = max(0, int(math.floor(tx - head_len * 1.45)))
    sx1 = min(w, int(math.ceil(tx + head_len * 1.45)))
    sy0 = max(0, int(math.floor(ty - head_len * 1.45)))
    sy1 = min(h, int(math.ceil(ty + head_len * 1.45)))
    sub = ink[sy0:sy1, sx0:sx1] & (~exclude_text_mask[sy0:sy1, sx0:sx1])
    ys, xs = np.nonzero(sub)
    if len(xs) < 10:
        return 0.0
    rx = (xs.astype(np.float32) + sx0) - tx
    ry = (ys.astype(np.float32) + sy0) - ty
    along = rx * dir_x + ry * dir_y
    perp = rx * (-dir_y) + ry * dir_x
    abs_perp = np.abs(perp)

    t_cross = int(np.count_nonzero((np.abs(along) <= 4.5) & (abs_perp > side_reach * 0.92)))
    if t_cross >= 4:
        return 0.0
    beyond = int(np.count_nonzero((along > 4.5) & (along <= 13.0) & (abs_perp <= 5.5)))
    if beyond >= 6:
        return 0.0

    wing_band = (along <= -2.0) & (along >= -head_len * 1.1) & (abs_perp >= 3.0) & (abs_perp <= side_reach)
    pos_n = int(np.count_nonzero(wing_band & (perp > 0)))
    neg_n = int(np.count_nonzero(wing_band & (perp < 0)))
    if pos_n < 5 or neg_n < 5:
        return 0.0
    ratio = min(pos_n, neg_n) / max(1.0, float(max(pos_n, neg_n)))
    if ratio < 0.38:
        return 0.0

    back_dist = -along[wing_band]
    wp = abs_perp[wing_band]
    if np.std(back_dist) < 1.5 or np.std(wp) < 1.5:
        return 0.0
    corr = float(np.corrcoef(back_dist, wp)[0, 1])
    if not math.isfinite(corr) or corr < 0.38:
        return 0.0
    return float(pos_n + neg_n) * ratio * corr


def _is_endpoint_on_structure(px, py, rects, h_lines, v_lines, own_ln, tol=10.0):
    """端点が別の罫線や四角枠上にある（＝表や図形の内部罫線）場合はTrueを返す"""
    for r in rects:
        on_v = (abs(px - r["x0"]) <= tol or abs(px - r["x1"]) <= tol) and (r["y0"] - tol <= py <= r["y1"] + tol)
        on_h = (abs(py - r["y0"]) <= tol or abs(py - r["y1"]) <= tol) and (r["x0"] - tol <= px <= r["x1"] + tol)
        if on_v or on_h:
            return True
    for hl in h_lines:
        if hl is own_ln:
            continue
        if abs(py - hl["y0"]) <= tol and (hl["x0"] - tol <= px <= hl["x1"] + tol):
            return True
    for vl in v_lines:
        if vl is own_ln:
            continue
        if abs(px - vl["x0"]) <= tol and (vl["y0"] - tol <= py <= vl["y1"] + tol):
            return True
    return False


def _promote_arrows_from_lines(lines, ink, exclude_text_mask, *, rects=None, h_lines=None, v_lines=None):
    """直線端に対称な二股インク（手書き矢印ヘッド）がある場合、綺麗なベクター矢印へ昇格する"""
    if not lines or ink.size == 0:
        return lines, []
    h, w = ink.shape
    rects = rects or []
    h_lines = h_lines or []
    v_lines = v_lines or []
    normal_lines = []
    arrows = []
    for ln in lines:
        x0, y0, x1, y1 = ln["x0"], ln["y0"], ln["x1"], ln["y1"]
        dx = x1 - x0
        dy = y1 - y0
        length = math.hypot(dx, dy)
        if length < 32.0:
            normal_lines.append(ln)
            continue
        ux, uy = dx / length, dy / length
        head_len = max(12.0, min(32.0, length * 0.20))
        side_reach = head_len * 0.85

        s_end = 0.0
        if not _is_endpoint_on_structure(x1, y1, rects, h_lines, v_lines, ln):
            s_end = _score_arrow_tip(x1, y1, ux, uy, head_len, side_reach, ink, exclude_text_mask, w, h)
        s_start = 0.0
        if not _is_endpoint_on_structure(x0, y0, rects, h_lines, v_lines, ln):
            s_start = _score_arrow_tip(x0, y0, -ux, -uy, head_len, side_reach, ink, exclude_text_mask, w, h)

        if max(s_end, s_start) >= 12.0:
            if s_end >= s_start:
                arrows.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "thick": ln["thick"], "color": ln["color"], "kind": "arrow"})
            else:
                arrows.append({"x0": x1, "y0": y1, "x1": x0, "y1": y0, "thick": ln["thick"], "color": ln["color"], "kind": "arrow"})
        else:
            normal_lines.append(ln)
    return normal_lines, arrows


def _filter_isolated_stray_rules(h_lines, v_lines, text_boxes_px, img_w, img_h, *, white_bg=False):
    """表の縦線・枠線に接続せず宙に浮いた短い水平線（JPEG劣化文字行や余白のゴミ横線）を除去する"""
    if not h_lines:
        return h_lines
    tol = max(10.0, min(img_w, img_h) * 0.015)
    min_free_span = img_w * (0.30 if white_bg else 0.26)
    min_tiny_free = img_w * 0.22
    kept = []
    for hl in h_lines:
        hl_len = abs(hl["x1"] - hl["x0"])
        hy = 0.5 * (hl["y0"] + hl["y1"])
        # 有彩色（赤・青・緑等の強調下線）は意図的な手書き・装飾線の可能性が高いため保持
        col = hl.get("color", _DEFAULT_STROKE_COLOR)
        is_colored = (max(col) - min(col)) >= 0.25
        v_touch_count = sum(
            1
            for vl in v_lines
            if (vl["y0"] - tol <= hy <= vl["y1"] + tol) and (hl["x0"] - tol <= vl["x0"] <= hl["x1"] + tol)
        )
        # 2本以上の縦罫線とつながる本物の表罫線・有彩色線・十分長い横線のみ保持
        if v_touch_count >= 2 or is_colored or hl_len >= min_free_span:
            kept.append(hl)
            continue
        # 宙に浮いた短い無彩色横線（縦線1本だけに接続したゴミ横線を含む）を除去
        near_text = any(
            (by0 - 4.0 <= hy <= by1 + 4.0) and (min(hl["x1"], bx1) - max(hl["x0"], bx0) > 4.0)
            for bx0, by0, bx1, by1 in text_boxes_px
        )
        if near_text or hl_len < min_tiny_free:
            continue
        kept.append(hl)
    return kept


def _merge_parallel_table_lines(lines, *, axis="v", img_w=1000, img_h=1000):
    """わずかな傾きや途切れで2〜3本にズレて分裂した同軸の表罫線断片を1本の直線へ統合する"""
    if len(lines) < 2:
        return lines
    # 水平線は高密度表の別行同士を巻き込んで文字を横切らないよう厳格な許容幅にし、縦線は二重線統合幅を確保
    if axis == "v":
        pos_tol = max(10.0, img_w * 0.015)
        gap_tol = max(36.0, img_h * 0.10)
    else:
        pos_tol = max(4.0, img_h * 0.0045)
        gap_tol = max(24.0, img_w * 0.06)

    def _is_grayish(col):
        return (max(col) - min(col)) < 0.25

    sorted_lines = sorted(
        lines,
        key=lambda d: (
            (d["x0"] + d["x1"]) * 0.5 if axis == "v" else (d["y0"] + d["y1"]) * 0.5,
            min(d["y0"], d["y1"]) if axis == "v" else min(d["x0"], d["x1"]),
        ),
    )
    groups = []
    for ln in sorted_lines:
        pos = (ln["x0"] + ln["x1"]) * 0.5 if axis == "v" else (ln["y0"] + ln["y1"]) * 0.5
        a0 = min(ln["y0"], ln["y1"]) if axis == "v" else min(ln["x0"], ln["x1"])
        a1 = max(ln["y0"], ln["y1"]) if axis == "v" else max(ln["x0"], ln["x1"])
        col = ln.get("color", _DEFAULT_STROKE_COLOR)
        placed = False
        for g in groups:
            same_col_family = (col == g["color"]) or (_is_grayish(col) and _is_grayish(g["color"]))
            if same_col_family and abs(pos - g["pos"]) <= pos_tol:
                if a0 <= g["a1"] + gap_tol and a1 >= g["a0"] - gap_tol:
                    ln_len = max(1.0, a1 - a0)
                    tot_w = g["weight"] + ln_len
                    # 元の長い本線を優先して位置が引っ張られすぎないように重み付け平均
                    g["pos"] = (g["pos"] * g["weight"] + pos * ln_len) / max(1.0, tot_w)
                    g["thick"] = (g["thick"] * g["weight"] + ln["thick"] * ln_len) / max(1.0, tot_w)
                    g["a0"] = min(g["a0"], a0)
                    g["a1"] = max(g["a1"], a1)
                    g["weight"] = tot_w
                    placed = True
                    break
        if not placed:
            groups.append({
                "pos": pos, "a0": a0, "a1": a1,
                "thick": ln["thick"], "color": col,
                "weight": max(1.0, a1 - a0),
            })

    out = []
    for g in groups:
        if axis == "v":
            out.append({
                "x0": g["pos"], "y0": g["a0"], "x1": g["pos"], "y1": g["a1"],
                "thick": g["thick"], "color": g["color"], "kind": "v",
            })
        else:
            out.append({
                "x0": g["a0"], "y0": g["pos"], "x1": g["a1"], "y1": g["pos"],
                "thick": g["thick"], "color": g["color"], "kind": "h",
            })
    return out


def _segment_crosses_text_box(x0, x1, y, text_boxes_px, pad_y=1.0):
    """延長予定の水平線区間が認識済みテキスト領域を横切る場合はTrueを返す"""
    if not text_boxes_px or x1 <= x0 + 2.0:
        return False
    for bx0, by0, bx1, by1 in text_boxes_px:
        if (by0 - pad_y) <= y <= (by1 + pad_y):
            if min(x1, bx1) - max(x0, bx0) > 3.0:
                return True
    return False


def _extend_table_horizontal_rules(h_lines, v_lines, img_w, img_h, *, text_boxes_px=None):
    """途中切れの水平罫線だけを、結合セル境界や文字を横切らない範囲で最左〜最右の縦罫線まで通す"""
    if not h_lines or len(v_lines) < 2:
        return h_lines
    tol = max(10.0, min(img_w, img_h) * 0.015)
    for hl in h_lines:
        col = hl.get("color", _DEFAULT_STROKE_COLOR)
        if (max(col) - min(col)) >= 0.25:
            continue
        hy = 0.5 * (hl["y0"] + hl["y1"])
        covering_vs = [vl for vl in v_lines if (vl["y0"] - tol) <= hy <= (vl["y1"] + tol)]
        if len(covering_vs) < 2:
            continue
        min_vx = min(vl["x0"] for vl in covering_vs)
        max_vx = max(vl["x0"] for vl in covering_vs)
        table_w = max_vx - min_vx
        if table_w < img_w * 0.30:
            continue
        hl_len = abs(hl["x1"] - hl["x0"])
        if hl_len < table_w * 0.40 or hl["x0"] < min_vx - tol or hl["x1"] > max_vx + tol:
            continue

        # 結合セルの小見出し区切り線（端点がすでに別の縦罫線上にピッタリ止まっている線）は延長しない
        left_on_v = any(abs(hl["x0"] - vl["x0"]) <= tol for vl in covering_vs)
        right_on_v = any(abs(hl["x1"] - vl["x0"]) <= tol for vl in covering_vs)
        if hl["x0"] > min_vx + tol and not left_on_v:
            if not _segment_crosses_text_box(min_vx, hl["x0"], hy, text_boxes_px):
                hl["x0"] = min_vx
        if hl["x1"] < max_vx - tol and not right_on_v:
            if not _segment_crosses_text_box(hl["x1"], max_vx, hy, text_boxes_px):
                hl["x1"] = max_vx
    return h_lines


def extract_vector_primitives(qimg, text_boxes=None, *, detect_shapes=True, detect_colors=True, merge_grid=True):
    """画像から整った水平/垂直罫線・斜め直線・四角枠・円/楕円・矢印を正規化座標(0..1)で抽出する"""
    empty = {"lines": [], "rects": [], "ellipses": [], "arrows": []}
    rgb = _qimage_to_rgb_array(qimg, max_edge=1800)
    if rgb.size == 0:
        return empty
    h, w, _ = rgb.shape
    white_bg = is_clean_white_background(qimg)
    ink = _compute_ink_mask(rgb)
    # JPEG圧縮された白背景仕様書で文字のにじみを拾わないよう、細罫線感度を適切に抑える
    rule_ink = _compute_ink_mask(rgb, gray_drop=28.0, sat_thresh=52.0, sat_drop=15.0) if white_bg else ink
    if int(np.count_nonzero(rule_ink)) < 30:
        return empty

    text_boxes_px = []
    text_mask = np.zeros((h, w), dtype=bool)
    for tb in (text_boxes or []):
        bx0 = max(0.0, min(float(w - 1), float(tb[0]) * w))
        by0 = max(0.0, min(float(h - 1), float(tb[1]) * h))
        bx1 = max(bx0 + 1.0, min(float(w), float(tb[2]) * w))
        by1 = max(by0 + 1.0, min(float(h), float(tb[3]) * h))
        text_boxes_px.append((bx0, by0, bx1, by1))
        text_mask[max(0, int(by0) - 2):min(h, int(math.ceil(by1)) + 2), max(0, int(bx0) - 2):min(w, int(math.ceil(bx1)) + 2)] = True

    ellipses = []
    ellipse_mask = np.zeros_like(ink, dtype=bool)
    if detect_shapes:
        ellipses, ellipse_mask = _detect_ellipses_first(ink, rgb, detect_colors=detect_colors)

    line_ink = rule_ink & (~ellipse_mask)
    h_raw, h_used = _detect_axis_lines(line_ink, rgb, text_boxes_px, axis="h", detect_colors=detect_colors, white_bg=white_bg)
    v_raw, v_used = _detect_axis_lines(line_ink, rgb, text_boxes_px, axis="v", detect_colors=detect_colors, white_bg=white_bg)

    if white_bg:
        h_raw.extend(_detect_thin_table_rules(line_ink, rgb, text_boxes_px, axis="h", detect_colors=detect_colors))
        v_raw.extend(_detect_thin_table_rules(line_ink, rgb, text_boxes_px, axis="v", detect_colors=detect_colors))

    h_diag = [d for d in h_raw if d["kind"] == "diag"]
    v_diag = [d for d in v_raw if d["kind"] == "diag"]
    h_lines = _merge_collinear_lines([d for d in h_raw if d["kind"] == "h"], axis="h", img_w=w, img_h=h, white_bg=white_bg)
    v_lines = _merge_collinear_lines([d for d in v_raw if d["kind"] == "v"], axis="v", img_w=w, img_h=h, white_bg=white_bg)

    if merge_grid:
        # わずかな傾きや途中切れによる二重・三重縦線と分割横線を1本の表罫線へ統合（結合セルと文字は保護）
        v_lines = _merge_parallel_table_lines(v_lines, axis="v", img_w=w, img_h=h)
        h_lines = _merge_parallel_table_lines(h_lines, axis="h", img_w=w, img_h=h)
        h_lines = _extend_table_horizontal_rules(h_lines, v_lines, w, h, text_boxes_px=text_boxes_px)

    _snap_line_intersections(h_lines, v_lines, tol=max(8.0 if white_bg else 12.0, min(w, h) * 0.015))
    h_lines = _merge_collinear_lines(h_lines, axis="h", img_w=w, img_h=h, white_bg=white_bg)
    v_lines = _merge_collinear_lines(v_lines, axis="v", img_w=w, img_h=h, white_bg=white_bg)
    _snap_line_intersections(h_lines, v_lines, tol=max(6.0, min(w, h) * 0.010))
    # 表や縦罫線に接続せず宙に浮いた短い誤検出横線を完全除去
    h_lines = _filter_isolated_stray_rules(h_lines, v_lines, text_boxes_px, w, h, white_bg=white_bg)
    rects, h_lines, v_lines = _extract_closed_rects(h_lines, v_lines, tol=max(5.0, min(w, h) * 0.008))

    diag_lines = list(h_diag) + list(v_diag)
    if detect_shapes:
        exclude_all = ellipse_mask | h_used | v_used | text_mask
        more_diags, more_ellipses = _detect_remaining_shapes(ink, rgb, exclude_all, detect_colors=detect_colors)
        diag_lines.extend(more_diags)
        ellipses.extend(more_ellipses)

    arrows = []
    if detect_shapes:
        h_lines, h_arr = _promote_arrows_from_lines(h_lines, ink & (~ellipse_mask), text_mask, rects=rects, h_lines=h_lines, v_lines=v_lines)
        v_lines, v_arr = _promote_arrows_from_lines(v_lines, ink & (~ellipse_mask), text_mask, rects=rects, h_lines=h_lines, v_lines=v_lines)
        diag_lines, d_arr = _promote_arrows_from_lines(diag_lines, ink & (~ellipse_mask), text_mask, rects=rects, h_lines=h_lines, v_lines=v_lines)
        arrows.extend(h_arr)
        arrows.extend(v_arr)
        arrows.extend(d_arr)

    norm_scale = float(max(w, h))

    def _norm_line(d):
        return {
            "x0": max(0.0, min(1.0, d["x0"] / w)),
            "y0": max(0.0, min(1.0, d["y0"] / h)),
            "x1": max(0.0, min(1.0, d["x1"] / w)),
            "y1": max(0.0, min(1.0, d["y1"] / h)),
            "width_norm": d["thick"] / norm_scale,
            "color": d["color"],
            "kind": d.get("kind", "h"),
        }

    return {
        "lines": [_norm_line(d) for d in (h_lines + v_lines + diag_lines)],
        "rects": [
            {
                "x0": max(0.0, min(1.0, r["x0"] / w)),
                "y0": max(0.0, min(1.0, r["y0"] / h)),
                "x1": max(0.0, min(1.0, r["x1"] / w)),
                "y1": max(0.0, min(1.0, r["y1"] / h)),
                "width_norm": r["thick"] / norm_scale,
                "color": r["color"],
            }
            for r in rects
        ],
        "ellipses": [
            {
                "cx": max(0.0, min(1.0, e["cx"] / w)),
                "cy": max(0.0, min(1.0, e["cy"] / h)),
                "rx": max(0.005, min(0.5, e["rx"] / w)),
                "ry": max(0.005, min(0.5, e["ry"] / h)),
                "width_norm": e["thick"] / norm_scale,
                "color": e["color"],
            }
            for e in ellipses
        ],
        "arrows": [_norm_line(a) for a in arrows],
    }


def align_text_entries(entries, *, page_w, page_h, snap_rows=True, snap_columns=True):
    """手書きのわずかな行ズレ・左端ズレ・文字サイズムラを整えて活字らしく揃える"""
    if not entries:
        return []
    items = [dict(e) for e in entries]
    if snap_rows and len(items) > 1:
        order = sorted(range(len(items)), key=lambda i: (items[i]["y0"] + items[i]["y1"]) * 0.5)
        row_groups = []
        for idx in order:
            it = items[idx]
            cy = 0.5 * (it["y0"] + it["y1"]) * page_h
            bh = max(5.0, (it["y1"] - it["y0"]) * page_h)
            placed = False
            for grp in row_groups:
                if abs(cy - grp["cy"]) <= min(bh, grp["h"]) * 0.36:
                    grp["ids"].append(idx)
                    n = len(grp["ids"])
                    grp["cy"] = (grp["cy"] * (n - 1) + cy) / n
                    grp["h"] = (grp["h"] * (n - 1) + bh) / n
                    placed = True
                    break
            if not placed:
                row_groups.append({"ids": [idx], "cy": cy, "h": bh})
        for grp in row_groups:
            if len(grp["ids"]) >= 2:
                med_y1 = float(np.median([items[i]["y1"] for i in grp["ids"]]))
                med_h = float(np.median([items[i]["y1"] - items[i]["y0"] for i in grp["ids"]]))
                for i in grp["ids"]:
                    cur_h = max(0.005, items[i]["y1"] - items[i]["y0"])
                    if 0.78 <= cur_h / max(0.005, med_h) <= 1.28:
                        items[i]["y1"] = med_y1
                        items[i]["y0"] = max(0.0, med_y1 - med_h)

    if snap_columns and len(items) >= 2:
        col_tol = max(0.008, 7.0 / max(1.0, page_w))
        order_x = sorted(range(len(items)), key=lambda i: items[i]["x0"])
        col_groups = []
        for idx in order_x:
            x0 = items[idx]["x0"]
            placed = False
            for grp in col_groups:
                if abs(x0 - grp["x0"]) <= col_tol:
                    grp["ids"].append(idx)
                    grp["x0"] = float(np.median([items[i]["x0"] for i in grp["ids"]]))
                    placed = True
                    break
            if not placed:
                col_groups.append({"ids": [idx], "x0": x0})
        for grp in col_groups:
            if len(grp["ids"]) >= 2:
                snap_x = float(np.median([items[i]["x0"] for i in grp["ids"]]))
                for i in grp["ids"]:
                    dx = snap_x - items[i]["x0"]
                    items[i]["x0"] = snap_x
                    items[i]["x1"] = min(1.0, max(snap_x + 0.008, items[i]["x1"] + dx))

    return items


def _resolve_text_entries_for_page(edited_text, orig_lines):
    """編集後のテキスト行とOCR座標（表セルspans・色・太字情報を含む）を対応付ける"""
    new_lines = [ln.strip() for ln in (edited_text or "").splitlines() if ln.strip()]
    if not new_lines:
        return []
    entries = []
    if len(new_lines) == len(orig_lines):
        for i, txt in enumerate(new_lines):
            ol = orig_lines[i]
            spans = ol.get("spans") or []
            orig_txt = str(ol.get("text", "")).strip()
            meta = {"color": ol.get("color"), "bold": bool(ol.get("bold", False))}
            if len(spans) >= 2 and txt == orig_txt:
                for sp in spans:
                    st = str(sp.get("text", "")).strip()
                    if st:
                        entries.append({
                            "text": st,
                            "x0": float(sp["x0"]), "y0": float(sp["y0"]),
                            "x1": float(sp["x1"]), "y1": float(sp["y1"]),
                            **meta,
                        })
            else:
                entries.append({
                    "text": txt,
                    "x0": float(ol["x0"]), "y0": float(ol["y0"]),
                    "x1": float(ol["x1"]), "y1": float(ol["y1"]),
                    **meta,
                })
        return entries

    n = len(new_lines)
    y_start = float(orig_lines[0]["y0"]) if orig_lines else 0.06
    y_end = float(orig_lines[-1]["y1"]) if orig_lines else 0.92
    span = max(0.28, y_end - y_start)
    step = span / n
    for i, txt in enumerate(new_lines):
        entries.append({
            "text": txt, "x0": 0.06, "y0": y_start + i * step,
            "x1": 0.94, "y1": y_start + (i + 0.78) * step,
            "color": None, "bold": False,
        })
    return entries


def _draw_arrow_head(shape, x0, y0, x1, y1, width_pt, color):
    """きれいな三角形のベクター矢印ヘッドを描画する"""
    dx = x1 - x0
    dy = y1 - y0
    length = math.hypot(dx, dy)
    if length < 4.0:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    head_len = max(5.5, min(14.0, max(width_pt * 4.5, length * 0.14)))
    head_w = head_len * 0.56
    bx = x1 - ux * head_len
    by = y1 - uy * head_len
    p1 = (x1, y1)
    p2 = (bx + nx * head_w, by + ny * head_w)
    p3 = (bx - nx * head_w, by - ny * head_w)
    shape.draw_polyline([p1, p2, p3, p1])
    shape.finish(color=color, fill=color, width=max(0.4, width_pt * 0.5), closePath=True)


def _merge_external_shapes(primitives, ocr_page):
    """テキスト付きPDF等から直接抽出した構造化図形（線・枠・円・矢印）を画像検出結果へ重複なく統合する"""
    for key in ("lines", "rects", "ellipses", "arrows"):
        ext_items = ocr_page.get(f"vector_{key}") or []
        for item in ext_items:
            if not isinstance(item, dict):
                continue
            if key == "rects":
                dup = any(
                    abs(r["x0"] - item["x0"]) < 0.015 and abs(r["y0"] - item["y0"]) < 0.015
                    and abs(r["x1"] - item["x1"]) < 0.015 and abs(r["y1"] - item["y1"]) < 0.015
                    for r in primitives["rects"]
                )
            elif key == "ellipses":
                dup = any(
                    abs(e["cx"] - item["cx"]) < 0.02 and abs(e["cy"] - item["cy"]) < 0.02
                    for e in primitives["ellipses"]
                )
            else:
                dup = any(
                    abs(ln["x0"] - item["x0"]) < 0.015 and abs(ln["y0"] - item["y0"]) < 0.015
                    and abs(ln["x1"] - item["x1"]) < 0.015 and abs(ln["y1"] - item["y1"]) < 0.015
                    for ln in primitives[key]
                )
            if not dup:
                primitives[key].append(item)


def sample_text_color_runs(qimg, bbox, text, *, default_color=_DEFAULT_TEXT_COLOR):
    """テキスト行全体または一部だけ赤い/青い区間（例:『300mm』『φ100→φ140』）を検出し、(文字列, RGB)ラン配列を返す"""
    if not text:
        return []
    if qimg is None or qimg.isNull() or not bbox:
        return [(text, default_color)]
    w, h = qimg.width(), qimg.height()
    if w <= 0 or h <= 0:
        return [(text, default_color)]
    x0 = max(0, min(w - 1, int(math.floor(bbox[0] * w))))
    y0 = max(0, min(h - 1, int(math.floor(bbox[1] * h))))
    x1 = max(x0 + 1, min(w, int(math.ceil(bbox[2] * w))))
    y1 = max(y0 + 1, min(h, int(math.ceil(bbox[3] * h))))
    crop = qimg.copy(x0, y0, x1 - x0, y1 - y0)
    rgb = _qimage_to_rgb_array(crop, max_edge=420)
    if rgb.size == 0:
        return [(text, default_color)]
    ink = _compute_ink_mask(rgb)
    ch_h, ch_w, _ = rgb.shape
    rf = rgb[:, :, 0].astype(np.float32)
    gf = rgb[:, :, 1].astype(np.float32)
    bf = rgb[:, :, 2].astype(np.float32)
    # ClearTypeサブピクセル由来の偽色（黒文字の左右に赤と青が同数で乗る現象）を物理的に排除する
    red_mask = ink & ((rf - np.maximum(gf, bf)) >= 50.0) & (rf >= 125.0)
    blue_mask = ink & ((bf - np.maximum(rf, gf)) >= 50.0) & (bf >= 125.0)
    total_ink = int(np.count_nonzero(ink))
    if total_ink < 5:
        return [(text, default_color)]

    red_total = int(np.count_nonzero(red_mask))
    blue_total = int(np.count_nonzero(blue_mask))
    if red_total < 4 and blue_total < 4:
        return [(text, default_color)]

    # 本物の赤インク/青インクは他方のサブピクセル色より圧倒的に多い（ClearTypeは赤と青がほぼ1:1）
    red_dom = red_total >= max(5, int(blue_total * 2.5))
    blue_dom = blue_total >= max(5, int(red_total * 2.5))
    if not (red_dom or blue_dom):
        return [(text, default_color)]

    red_col = (0.78, 0.16, 0.16)
    blue_col = (0.11, 0.31, 0.85)
    # 行全体が赤または青なら1ランで高速返す
    if red_dom and red_total >= max(6, int(total_ink * 0.30)):
        return [(text, red_col)]
    if blue_dom and blue_total >= max(6, int(total_ink * 0.30)):
        return [(text, blue_col)]

    # 文字幅比率に沿って部分的な赤字・青字区間を判定
    weights = [1.0 if (ord(c) >= 0x2000 or _CJK_CHAR_RE.match(c)) else 0.54 for c in text]
    w_sum = max(0.5, sum(weights))
    acc = 0.0
    char_colors = []
    any_colored = False
    for c, cw in zip(text, weights, strict=False):
        c0 = max(0, min(ch_w - 1, int(round((acc / w_sum) * ch_w))))
        acc += cw
        c1 = max(c0 + 1, min(ch_w, int(round((acc / w_sum) * ch_w))))
        seg_ink = int(np.count_nonzero(ink[:, c0:c1]))
        seg_red = int(np.count_nonzero(red_mask[:, c0:c1]))
        seg_blue = int(np.count_nonzero(blue_mask[:, c0:c1]))
        col = default_color
        if c.strip() and seg_ink >= 2:
            if red_dom and seg_red >= max(3, int(seg_blue * 2.2)) and (seg_red / seg_ink) >= 0.30:
                col = red_col
                any_colored = True
            elif blue_dom and seg_blue >= max(3, int(seg_red * 2.2)) and (seg_blue / seg_ink) >= 0.30:
                col = blue_col
                any_colored = True
        char_colors.append((c, col))

    if not any_colored:
        return [(text, default_color)]

    runs = []
    cur_txt = [char_colors[0][0]]
    cur_col = char_colors[0][1]
    for c, col in char_colors[1:]:
        if col == cur_col:
            cur_txt.append(c)
        else:
            runs.append(("".join(cur_txt), cur_col))
            cur_txt = [c]
            cur_col = col
    runs.append(("".join(cur_txt), cur_col))
    return runs


def _collect_vertical_boundaries_pt(primitives, page_w, page_h):
    """表の縦罫線および四角枠の左右辺を (x_pt, y0_pt, y1_pt) リストで収集しセル右端フィットへ使う"""
    bounds = []
    for r in primitives.get("rects") or []:
        ry0, ry1 = r["y0"] * page_h, r["y1"] * page_h
        bounds.append((r["x0"] * page_w, ry0, ry1))
        bounds.append((r["x1"] * page_w, ry0, ry1))
    for ln in primitives.get("lines") or []:
        if ln.get("kind") == "v" or abs(ln["x1"] - ln["x0"]) < 0.004:
            lx = 0.5 * (ln["x0"] + ln["x1"]) * page_w
            ly0 = min(ln["y0"], ln["y1"]) * page_h
            ly1 = max(ln["y0"], ln["y1"]) * page_h
            bounds.append((lx, ly0, ly1))
    return bounds


def _constrain_text_to_cell_bounds(x0, y0, y1, avail_w, v_bounds_pt):
    """左縦罫線からのクリアランスと、右隣の縦罫線までの内側幅を精密計算して枠線はみ出しを防ぐ"""
    if not v_bounds_pt:
        return x0, avail_w
    y_mid = 0.5 * (y0 + y1)
    # テキスト高さと重なる縦罫線を抽出
    active_xs = [bx for bx, by0, by1 in v_bounds_pt if (by0 - 3.0) <= y_mid <= (by1 + 3.0)]
    if not active_xs:
        return x0, avail_w
    # 左縦線に食い込みそうな場合はわずかに内側へ寄せる
    left_hits = [bx for bx in active_xs if x0 - 2.0 <= bx <= x0 + 1.5]
    if left_hits:
        x0 = max(left_hits) + 2.5
    # 右側にある最も近い縦罫線（セル右境界）を上限幅にする
    right_candidates = [bx for bx in active_xs if bx > x0 + 10.0]
    if right_candidates:
        cell_right = min(right_candidates)
        cell_avail = cell_right - x0 - 3.5
        if cell_avail >= 10.0:
            avail_w = min(avail_w, cell_avail)
    return x0, avail_w


_DITTO_STRONG = {
    "〃", '"', "”", "“", "''", "’’", "′", "11", "１１", "ll", "II", "||", "//", "ノノ", "″", "〝", "〞",
}
_DITTO_WEAK = {"1", "１", "2", "２", "I", "l", "1万", "'", "’", "`"}


_NUM_NOISE_LEAD_RE = re.compile(r"^[\.\,\'’·・。、:\-_\s]+")
_NUM_NOISE_TRAIL_RE = re.compile(r"[\.\,\'’·・。、:\-_\s]+$")


def cleanup_numeric_column_noise(entries):
    """整理番号などの4桁以上数値列に付着した先頭・末尾のゴミ記号（例: '.24369' → '24369'）を安全に除去する"""
    if len(entries) < 3:
        return entries
    items = [dict(e) for e in entries]
    col_groups = []
    for idx, it in enumerate(items):
        xc = 0.5 * (it["x0"] + it["x1"])
        placed = False
        for grp in col_groups:
            if abs(xc - grp["xc"]) <= 0.055:
                grp["ids"].append(idx)
                grp["xc"] = float(np.median([0.5 * (items[i]["x0"] + items[i]["x1"]) for i in grp["ids"]]))
                placed = True
                break
        if not placed:
            col_groups.append({"xc": xc, "ids": [idx]})

    for grp in col_groups:
        ids = grp["ids"]
        if len(ids) < 3:
            continue
        num_like = 0
        candidates = []
        for i in ids:
            raw = str(items[i].get("text", "")).strip()
            core = _NUM_NOISE_TRAIL_RE.sub("", _NUM_NOISE_LEAD_RE.sub("", raw))
            if re.fullmatch(r"\d{4,}", core):
                num_like += 1
                if core != raw:
                    candidates.append((i, core))
        # 列全体（見出し除く目安として半分以上）が4桁以上の純数値列である場合のみ除去を実行
        if num_like >= max(2, int(len(ids) * 0.50)):
            for i, core in candidates:
                items[i]["text"] = core
    return items


def restore_ditto_marks(entries):
    """表の同じ列で連続する繰り返し記号「〃」の誤認識（11 / 1 / " / 2 等）を安全に復元する"""
    if len(entries) < 3:
        return entries
    items = [dict(e) for e in entries]
    # 列グループ化（x中心が近い要素を同じ縦列としてまとめる）
    col_groups = []
    for idx, it in enumerate(items):
        xc = 0.5 * (it["x0"] + it["x1"])
        placed = False
        for grp in col_groups:
            if abs(xc - grp["xc"]) <= 0.055:
                grp["ids"].append(idx)
                grp["xc"] = float(np.median([0.5 * (items[i]["x0"] + items[i]["x1"]) for i in grp["ids"]]))
                placed = True
                break
        if not placed:
            col_groups.append({"xc": xc, "ids": [idx]})

    for grp in col_groups:
        ids = sorted(grp["ids"], key=lambda i: items[i]["y0"])
        if len(ids) < 3:
            continue
        # 整理番号列・数値列（4桁以上の数字が3割以上）は絶対に触らない
        long_num_cnt = sum(1 for i in ids if re.fullmatch(r"[\d,\-\.]+", items[i]["text"].strip()) and len(items[i]["text"].strip()) >= 4)
        if long_num_cnt >= max(2, int(len(ids) * 0.30)):
            continue

        strong_ids = set()
        for i in ids:
            t = items[i]["text"].strip()
            bw = items[i]["x1"] - items[i]["x0"]
            if t in _DITTO_STRONG and bw <= 0.065:
                strong_ids.add(i)
        if len(strong_ids) < 2:
            continue

        # 強い候補が2個以上ある列で、直上か近くに通常文字（見出し/項目名）がある位置より下のみを「〃」化
        first_header_y = None
        for i in ids:
            t = items[i]["text"].strip()
            if t not in _DITTO_STRONG and t not in _DITTO_WEAK and len(t) >= 2:
                first_header_y = items[i]["y0"]
                break
        if first_header_y is None:
            continue

        for pos, i in enumerate(ids):
            if items[i]["y0"] <= first_header_y:
                continue
            t = items[i]["text"].strip()
            bw = items[i]["x1"] - items[i]["x0"]
            if bw > 0.065:
                continue
            if i in strong_ids:
                items[i]["text"] = "〃"
            elif t in _DITTO_WEAK:
                # 弱い候補（1, 2等）は直前または直後2行以内に強い「〃」候補がある場合のみ復元
                has_neighbor = any(
                    ids[j] in strong_ids
                    for j in range(max(0, pos - 2), min(len(ids), pos + 3))
                    if j != pos
                )
                if has_neighbor:
                    items[i]["text"] = "〃"
    return items


def _estimate_row_pitch_pt(entries, page_h):
    """同一ページ内の行間隔中央値から、手書き・活字混在表でも自然な標準行ピッチ(pt)を求める"""
    if len(entries) < 4:
        return None
    ys = sorted(0.5 * (e["y0"] + e["y1"]) * page_h for e in entries)
    # 同一行セル同士の微小差(<6pt)や大きなセクション空白(>36pt)を除外
    diffs = [ys[i + 1] - ys[i] for i in range(len(ys) - 1) if 6.0 <= (ys[i + 1] - ys[i]) <= 36.0]
    if len(diffs) < 3:
        return None
    return float(np.median(diffs))


def build_vector_reconstructed_pdf(
    output_path,
    page_images,
    page_ocr_results,
    edited_texts,
    *,
    detect_shapes=True,
    merge_grid=True,
    align_text=True,
    uniform_font_size=True,
    restore_ditto=True,
    clean_num_noise=True,
    detect_colors=True,
):
    """元の手書き画像を一切貼らず、活字（ASCII半角/日本語混在）と整った線・枠・円・矢印だけで白紙に新しいPDFを構築する"""
    pymupdf = _get_pymupdf()
    doc = pymupdf.open()
    try:
        total = max(len(page_images), len(edited_texts))
        for idx in range(total):
            qimg = page_images[idx] if idx < len(page_images) else None
            if qimg is not None and not qimg.isNull():
                scale = 72.0 / 150.0
                page_w = max(72.0, qimg.width() * scale)
                page_h = max(72.0, qimg.height() * scale)
            else:
                page_w, page_h = 595.0, 842.0
            page = doc.new_page(width=page_w, height=page_h)
            norm_pt = max(page_w, page_h)

            ocr_page = page_ocr_results[idx] if idx < len(page_ocr_results) else {}
            orig_lines = ocr_page.get("lines") or []
            ed_txt = edited_texts[idx] if idx < len(edited_texts) else ""
            raw_entries = _resolve_text_entries_for_page(ed_txt, orig_lines)
            text_boxes = [(e["x0"], e["y0"], e["x1"], e["y1"]) for e in raw_entries]

            is_native_pdf = bool(ocr_page.get("native_pdf"))
            primitives = (
                extract_vector_primitives(
                    qimg,
                    text_boxes=text_boxes,
                    detect_shapes=detect_shapes,
                    detect_colors=detect_colors,
                    merge_grid=merge_grid,
                )
                if (detect_shapes and not is_native_pdf and qimg is not None and not qimg.isNull())
                else {"lines": [], "rects": [], "ellipses": [], "arrows": []}
            )

            if detect_shapes and ocr_page:
                _merge_external_shapes(primitives, ocr_page)

            # 1. 図形を白紙ページへシャープなベクターとして描画
            for r in primitives["rects"]:
                sh = page.new_shape()
                lw = max(0.45, min(3.0, r["width_norm"] * norm_pt * 0.90))
                sh.draw_rect(pymupdf.Rect(r["x0"] * page_w, r["y0"] * page_h, r["x1"] * page_w, r["y1"] * page_h))
                sh.finish(color=r["color"], width=lw, lineJoin=0)
                sh.commit()

            for ln in primitives["lines"]:
                sh = page.new_shape()
                lw = max(0.45, min(2.8, ln["width_norm"] * norm_pt * 0.88))
                sh.draw_line((ln["x0"] * page_w, ln["y0"] * page_h), (ln["x1"] * page_w, ln["y1"] * page_h))
                sh.finish(color=ln["color"], width=lw, lineCap=1)
                sh.commit()

            for el in primitives["ellipses"]:
                sh = page.new_shape()
                lw = max(0.7, min(3.0, el["width_norm"] * norm_pt * 0.92))
                rect = pymupdf.Rect(
                    (el["cx"] - el["rx"]) * page_w,
                    (el["cy"] - el["ry"]) * page_h,
                    (el["cx"] + el["rx"]) * page_w,
                    (el["cy"] + el["ry"]) * page_h,
                )
                sh.draw_oval(rect)
                sh.finish(color=el["color"], width=lw)
                sh.commit()

            for ar in primitives["arrows"]:
                sh = page.new_shape()
                lw = max(0.75, min(3.0, ar["width_norm"] * norm_pt * 0.95))
                x0, y0 = ar["x0"] * page_w, ar["y0"] * page_h
                x1, y1 = ar["x1"] * page_w, ar["y1"] * page_h
                dx, dy = x1 - x0, y1 - y0
                length = max(1.0, math.hypot(dx, dy))
                head_len = max(5.5, min(14.0, max(lw * 4.5, length * 0.14)))
                sx1 = x1 - (dx / length) * (head_len * 0.7) if length > head_len else x1
                sy1 = y1 - (dy / length) * (head_len * 0.7) if length > head_len else y1
                sh.draw_line((x0, y0), (sx1, sy1))
                sh.finish(color=ar["color"], width=lw, lineCap=1)
                _draw_arrow_head(sh, x0, y0, x1, y1, lw, ar["color"])
                sh.commit()

            # 2. 活字（半角ASCII=helv/hebo + 日本語=japan）の行・左端・サイズ・繰り返し記号を整えて白紙へ描画
            entries = (
                align_text_entries(raw_entries, page_w=page_w, page_h=page_h, snap_rows=True, snap_columns=True)
                if align_text
                else raw_entries
            )
            if clean_num_noise and (not is_native_pdf) and entries:
                entries = cleanup_numeric_column_noise(entries)
            if restore_ditto and (not is_native_pdf) and entries:
                entries = restore_ditto_marks(entries)
            if not entries:
                continue

            v_bounds_pt = _collect_vertical_boundaries_pt(primitives, page_w, page_h)
            raw_fs_list = []
            for e in entries:
                box_w = max(8.0, (e["x1"] - e["x0"]) * page_w)
                box_h = max(6.0, (e["y1"] - e["y0"]) * page_h)
                unit_w = max(0.4, measure_mixed_text_width(e["text"], 1.0, pymupdf_mod=pymupdf))
                fs = min(box_h * 0.88, box_w / unit_w * 1.05)
                fs = max(4.8, min(42.0, fs))
                raw_fs_list.append(fs)
            if (align_text or uniform_font_size) and len(raw_fs_list) >= 4:
                med_fs = float(np.median(raw_fs_list))
                row_pitch = _estimate_row_pitch_pt(entries, page_h) if uniform_font_size else None
                base_fs = med_fs
                if row_pitch is not None:
                    # 活字と手書きが混在する台帳でも行ピッチに見合った自然な標準文字サイズへ寄せる
                    pitch_cap = max(6.2, min(11.8, row_pitch * 0.68))
                    base_fs = min(med_fs, pitch_cap) if med_fs > pitch_cap * 1.15 else med_fs
                norm_fs = []
                for e, fs in zip(entries, raw_fs_list, strict=False):
                    txt_s = e["text"].strip()
                    is_header_title = (e["y0"] <= 0.14) and ((e["x1"] - e["x0"]) >= 0.22)
                    if uniform_font_size and (not is_header_title):
                        if fs > base_fs * 1.18:
                            # 手書き整理番号（24382等）や特大行を自然な表文字サイズへ抑制
                            norm_fs.append(base_fs * 1.06)
                        elif fs < base_fs * 0.78 and len(txt_s) <= 8:
                            norm_fs.append(base_fs * 0.90)
                        elif 0.78 <= (fs / max(1.0, base_fs)) <= 1.18:
                            norm_fs.append(base_fs)
                        else:
                            norm_fs.append(fs)
                    elif 0.84 <= (fs / max(1.0, med_fs)) <= 1.20:
                        norm_fs.append(med_fs)
                    elif (not is_header_title) and len(txt_s) <= 4 and fs > med_fs * 1.24:
                        norm_fs.append(med_fs * 1.05)
                    else:
                        norm_fs.append(fs)
                raw_fs_list = norm_fs

            for e, fs in zip(entries, raw_fs_list, strict=False):
                txt = e["text"]
                if not txt:
                    continue
                x0 = max(3.0, e["x0"] * page_w)
                y0 = max(2.0, e["y0"] * page_h)
                y1 = min(page_h - 2.0, max(y0 + fs, e["y1"] * page_h))
                box_h = y1 - y0
                avail_w = max(18.0, page_w - x0 - 4.0)
                if not is_native_pdf:
                    x0, avail_w = _constrain_text_to_cell_bounds(x0, y0, y1, avail_w, v_bounds_pt)
                est_w = measure_mixed_text_width(txt, fs, pymupdf_mod=pymupdf)
                if est_w > avail_w:
                    fs = max(4.2, fs * (avail_w / est_w))
                if uniform_font_size and box_h > fs * 1.45:
                    # 縦長の拡大手書き文字を均一サイズへ縮小した際、下線に張り付かず行中央へ揃える
                    baseline_y = min(page_h - 1.5, 0.5 * (y0 + y1) + fs * 0.34)
                else:
                    baseline_y = min(page_h - 1.5, y1 - max(1.0, box_h * 0.14))
                explicit_col = e.get("color")
                if not detect_colors:
                    color_runs = [(txt, _DEFAULT_TEXT_COLOR)]
                elif explicit_col:
                    color_runs = [(txt, resolve_named_or_rgb_color(explicit_col, default_color=_DEFAULT_TEXT_COLOR))]
                elif qimg is not None and not qimg.isNull():
                    color_runs = sample_text_color_runs(
                        qimg, (e["x0"], e["y0"], e["x1"], e["y1"]), txt, default_color=_DEFAULT_TEXT_COLOR
                    )
                else:
                    color_runs = [(txt, _DEFAULT_TEXT_COLOR)]
                try:
                    cur_x = x0
                    is_bold = bool(e.get("bold", False))
                    for seg_txt, seg_col in color_runs:
                        if seg_txt:
                            adv = insert_mixed_text(
                                page,
                                (cur_x, baseline_y),
                                seg_txt,
                                fontsize=fs,
                                color=seg_col,
                                render_mode=0,
                                bold=is_bold,
                            )
                            cur_x += adv
                except Exception:
                    continue

        doc.save(output_path, garbage=3, deflate=True)
    finally:
        doc.close()

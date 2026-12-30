"""手書き・スキャン画像から直線・罫線・四角枠・円・矢印をベクター抽出し、活字と整った線だけのPDFへ再構成するモジュール"""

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


def _estimate_text_width_em(text):
    """文字幅を全角=1.0 / 半角=0.52 で近似する"""
    total = 0.0
    for ch in text:
        total += 1.0 if _CJK_CHAR_RE.match(ch) else 0.52
    return max(0.5, total)


def _qimage_to_rgb_array(qimg, max_edge=1400):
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


def _compute_ink_mask(rgb):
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

    # 背景輝度の推定（明るい紙を基準に安全域を確保）
    bg = float(max(120.0, np.percentile(gray, 88)))
    ink = (bg - gray >= 36.0) | ((sat >= 58.0) & (bg - gray >= 16.0))
    return ink


def _normalize_ink_color(rgb_pixels, *, default_color=_DEFAULT_STROKE_COLOR):
    """インク画素群の中央値RGBから、見やすい活字/罫線用の正規化RGB(0..1)を返す"""
    if rgb_pixels is None or len(rgb_pixels) == 0:
        return default_color
    med = np.median(rgb_pixels.astype(np.float32), axis=0)
    r, g, b = float(med[0]), float(med[1]), float(med[2])
    mx = max(r, g, b)
    mn = min(r, g, b)
    sat = mx - mn
    if sat < 42.0:
        # 無彩色（黒・鉛筆・グレー）は読みやすい濃グレー/黒へ統一
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        if lum > 150.0:
            return (0.42, 0.46, 0.52)
        return default_color
    # 色付きペンは鮮やかで落ち着いた文書カラーへ整える
    if r >= g + 35.0 and r >= b + 35.0:
        return (0.78, 0.16, 0.16)
    if b >= r + 35.0 and b >= g + 15.0:
        return (0.11, 0.31, 0.85)
    if g >= r + 30.0 and g >= b + 20.0:
        return (0.11, 0.50, 0.26)
    # 橙・茶などのその他有彩色は少し濃く補正
    scale = min(1.0, 190.0 / max(1.0, mx))
    return (max(0.05, r * scale / 255.0), max(0.05, g * scale / 255.0), max(0.05, b * scale / 255.0))


def sample_text_ink_color(qimg, bbox, *, default_color=_DEFAULT_TEXT_COLOR):
    """指定テキスト領域内のインク画素から活字色を推定する"""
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
    if int(np.count_nonzero(ink)) < 6:
        return default_color
    return _normalize_ink_color(rgb[ink], default_color=default_color)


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
    if total_px == 0 or total_px > 260000:
        return []
    h, w = mask.shape
    visited = np.zeros((h, w), dtype=bool)
    comps = []
    # 行方向ラン結合で高速BFSする代わりに、連結領域をキュー走査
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
            # 文字ボックスの縦範囲に重なっているか
            if not (by0 - 2.0 <= y_mid <= by1 + 2.0):
                continue
            ov_x = min(x1, bx1) - max(x0, bx0)
            if ov_x <= 0.0:
                continue
            # 文字行のすぐ下端付近（下線）またはボックス外へ長く伸びる罫線は残す
            is_underline = y_mid >= by0 + bh * 0.72 and ln_len >= bw * 0.88
            extends_far = (x0 <= bx0 - bh * 1.1) or (x1 >= bx1 + bh * 1.1) or (ln_len >= bw * 1.45)
            if is_underline or extends_far:
                continue
            if ov_x / ln_len >= 0.55 and ln_len < bw * 1.08:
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
            if ov_y / ln_len >= 0.55 and ln_len < bh * 1.65:
                return True
    return False


def _detect_axis_lines(ink, rgb, text_boxes_px, *, axis="h", detect_colors=True):
    """手書きのわずかな波打ち・傾きに強い水平線（または転置による垂直線）検出"""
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

    min_len = max(36, int(round(w * 0.045)))
    band_r = max(2, min(5, int(round(h * 0.0038))))
    win = max(15, min(48, int(round(min_len * 0.42))))

    # 縦方向にわずかに膨張したマスク上で水平連続密度を見ることで、波打ち手書き線を1本に捉える
    v_dil = _dilate_vertical(work_ink, radius=band_r)
    h_sum = _horizontal_window_sum(v_dil, win)
    seed = v_dil & (h_sum >= int(math.ceil(win * 0.62)))

    # 縦方向に極端に厚すぎる塊（ベタ塗り帯・写真）を除外
    v_thick_win = max(15, min(31, int(round(h * 0.025))))
    if h > v_thick_win:
        v_pad = np.zeros((h + 1, w), dtype=np.int32)
        v_pad[1:, :] = np.cumsum(work_ink.astype(np.int32), axis=0)
        rows = np.arange(h)
        r0 = np.clip(rows - v_thick_win // 2, 0, h)
        r1 = np.clip(rows + (v_thick_win - v_thick_win // 2), 0, h)
        v_sum = v_pad[r1, :] - v_pad[r0, :]
        seed &= v_sum <= max(14, int(round(v_thick_win * 0.72)))

    comps = _connected_components_sparse(seed, min_pixels=max(20, min_len), max_components=300, bbox_only=True)
    detected = []
    used_mask = np.zeros_like(work_ink, dtype=bool)

    for min_x, min_y, max_x, max_y in comps:
        span_x = max_x - min_x + 1
        span_y = max_y - min_y + 1
        if span_x < min_len:
            continue
        if span_y > max(26, int(span_x * 0.22)):
            continue

        ry0 = max(0, min_y - band_r)
        ry1 = min(h, max_y + band_r + 1)
        rx0 = max(0, min_x)
        rx1 = min(w, max_x + 1)
        sub_ink = work_ink[ry0:ry1, rx0:rx1]
        if sub_ink.size == 0:
            continue

        # 実際の元インクでの列占有率・重心追跡
        col_has = np.any(sub_ink, axis=0)
        fill_ratio = float(np.count_nonzero(col_has)) / float(max(1, span_x))
        if fill_ratio < 0.62:
            continue

        # 線厚の中央値が太すぎるものは塗りつぶし図形とみなし除外
        col_counts = np.sum(sub_ink, axis=0)
        nz_counts = col_counts[col_counts > 0]
        if len(nz_counts) == 0:
            continue
        med_thick = float(np.median(nz_counts))
        if med_thick > max(12.0, min(h, w) * 0.018):
            continue

        # 各列のインク重心で単線形回帰（わずかな傾きや手書きブレを判定）
        y_indices = np.arange(ry0, ry1, dtype=np.float32)[:, None]
        denom = np.maximum(1, col_counts).astype(np.float32)
        y_cent = np.sum(sub_ink.astype(np.float32) * y_indices, axis=0) / denom
        valid_cols = col_has
        xs_fit = np.arange(rx0, rx1, dtype=np.float32)[valid_cols]
        ys_fit = y_cent[valid_cols]
        if len(xs_fit) < 10:
            continue

        # 両端の外れ値（交差する縦線等）の影響を抑えるため中央値寄りの傾きフィット
        y_med = float(np.median(ys_fit))
        y_std = float(np.std(ys_fit))
        if y_std > max(11.0, span_x * 0.08):
            continue

        x_mean = float(np.mean(xs_fit))
        y_mean = float(np.mean(ys_fit))
        var_x = float(np.sum((xs_fit - x_mean) ** 2))
        slope = float(np.sum((xs_fit - x_mean) * (ys_fit - y_mean)) / max(1.0, var_x))
        intercept = y_mean - slope * x_mean
        resid = ys_fit - (slope * xs_fit + intercept)
        rms = float(np.sqrt(np.mean(resid ** 2)))
        if rms > max(5.5, span_x * 0.025):
            continue

        # ほぼ水平（または垂直）なら完全に軸平行の線へスナップ
        if abs(slope) <= 0.06:
            # 交差縦線での重心引っ張りを除外して正確な行位置を再取得
            y_snap = float(np.median(ys_fit[np.abs(ys_fit - y_med) <= max(3.5, med_thick * 1.5)])) if np.any(
                np.abs(ys_fit - y_med) <= max(3.5, med_thick * 1.5)
            ) else y_med
            lx0, ly0, lx1, ly1 = float(rx0), y_snap, float(rx1 - 1), y_snap
            is_diag = False
        elif abs(slope) <= 0.35 and rms <= max(4.2, span_x * 0.02):
            lx0 = float(rx0)
            ly0 = slope * lx0 + intercept
            lx1 = float(rx1 - 1)
            ly1 = slope * lx1 + intercept
            is_diag = True
        else:
            continue

        # 文字ボックス内の画（「一」「ロ」「十」等）の誤検出を除外
        if _is_line_inside_text_artifact(lx0, ly0, lx1, ly1, work_boxes, axis="h"):
            continue

        # 元の色を取得
        color = _DEFAULT_STROKE_COLOR
        if detect_colors:
            px_rgb = work_rgb[ry0:ry1, rx0:rx1][sub_ink]
            color = _normalize_ink_color(px_rgb, default_color=_DEFAULT_STROKE_COLOR)

        # 使用済み線近傍マスクを記録（後段の斜め線・円検出との重複を防ぐ）
        pad_t = max(2, int(math.ceil(med_thick * 0.9 + 2)))
        my0 = max(0, int(round(min(ly0, ly1))) - pad_t)
        my1 = min(h, int(round(max(ly0, ly1))) + pad_t + 1)
        used_mask[my0:my1, rx0:rx1] = True

        item = {
            "x0": lx0,
            "y0": ly0,
            "x1": lx1,
            "y1": ly1,
            "thick": max(1.0, min(8.0, med_thick)),
            "color": color,
            "kind": "diag" if is_diag else "h",
        }
        if axis == "v":
            detected.append({
                "x0": item["y0"],
                "y0": item["x0"],
                "x1": item["y1"],
                "y1": item["x1"],
                "thick": item["thick"],
                "color": item["color"],
                "kind": "diag" if is_diag else "v",
            })
        else:
            detected.append(item)

    if axis == "v":
        used_mask = used_mask.T
    return detected, used_mask


def _merge_collinear_lines(lines, *, axis="h", img_w=1000, img_h=1000):
    """同一直線上にある近接・重複の水平線/垂直線断片を1本に統合する"""
    if not lines:
        return []
    pos_tol = max(6.0, (img_h if axis == "h" else img_w) * 0.0085)
    gap_tol = max(10.0, (img_w if axis == "h" else img_h) * 0.016)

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
                "pos": pos,
                "a0": a0,
                "a1": a1,
                "thick": ln["thick"],
                "color": ln["color"],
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
            # 縦線が横線の近くにあるか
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
            # 左辺・右辺となる垂直線（ちょうど同じ高さの2本）を探す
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
                # 他の水平線・垂直線が内側を貫く表（格子）は線同士の方が綺麗に描画できるため、
                # 単純な独立外枠も rect として追加して四辺を消費する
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

    comps = _connected_components_sparse(small, min_pixels=max(16, 48 // (step * step)), max_components=300)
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
        # ページ全体枠や巨大な外接領域は円とみなさない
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
        # 四角形は角の正規化距離が sqrt(2)≈1.41 になるため p95 <= 1.24 で数学的に明確分離できる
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
        # 楕円周長（ラマヌジャン近似）と実際のインク面積から線幅を物理推定する（真円でも細くならない）
        a_r = rx * r_med
        b_r = ry * r_med
        h_val = ((a_r - b_r) ** 2) / max(1.0, (a_r + b_r) ** 2)
        perim = math.pi * (a_r + b_r) * (1.0 + (3.0 * h_val) / (10.0 + math.sqrt(max(0.0, 4.0 - 3.0 * h_val))))
        est_area = float(len(xs)) * float(step * step)
        thick = max(1.8, min(6.0, est_area / max(1.0, perim)))
        ellipses.append({
            "cx": cx_e, "cy": cy_e, "rx": a_r, "ry": b_r,
            "thick": thick, "color": color,
        })
        # 検出した楕円の周辺リングのみをマスク（内部の文字は絶対に消さない！）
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
    # 高速化のため2x2で最大プーリングして連結成分探索（元座標へ戻してフィット）
    step = 2 if max(h, w) > 800 else 1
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
        if max(bw, bh) < max(20.0, min_dim * 0.028):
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

        # 1) 斜め直線候補（細長く、直交残差が小さい）
        if axis_ratio >= 5.8 and math.sqrt(lam_max) * 3.4 >= max(28.0, min_dim * 0.042):
            v_maj = evecs[:, 1]
            v_min = evecs[:, 0]
            proj_maj = dx * v_maj[0] + dy * v_maj[1]
            proj_min = dx * v_min[0] + dy * v_min[1]
            t0, t1 = float(proj_maj.min()), float(proj_maj.max())
            line_len = t1 - t0
            if line_len >= max(28.0, min_dim * 0.042) and float(np.std(proj_min)) <= max(3.6, line_len * 0.03):
                # 軸方向の隙間が多すぎない（連続した線である）ことを確認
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

        # 2) 手書きの円・楕円候補（中が抜けたリング状で角度カバレッジが広い）
        if bw >= 22.0 and bh >= 22.0 and 0.48 <= (bw / max(1.0, bh)) <= 2.1:
            cx_e = 0.5 * (bx0 + bx1)
            cy_e = 0.5 * (by0 + by1)
            rx = max(6.0, 0.5 * bw)
            ry = max(6.0, 0.5 * bh)
            norm_r = np.sqrt(((xs - cx_e) / rx) ** 2 + ((ys - cy_e) / ry) ** 2)
            r_med = float(np.median(norm_r))
            r_std = float(np.std(norm_r))
            if 0.80 <= r_med <= 1.18 and r_std <= 0.19:
                # 内部（半径 <= 0.55）が空いているか確認（黒塗りや複雑文字を弾く）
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
                            "thick": max(1.2, min(5.0, float(np.std(norm_r) * max(rx, ry) * 1.15))),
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
    along = rx * dir_x + ry * dir_y  # 正なら先端のさらに先、負なら軸の内側
    perp = rx * (-dir_y) + ry * dir_x
    abs_perp = np.abs(perp)

    # T字交差点（先端位置 |along| <= 4.5 に直交する長い罫線がある）は明確に除外
    t_cross = int(np.count_nonzero((np.abs(along) <= 4.5) & (abs_perp > side_reach * 0.92)))
    if t_cross >= 4:
        return 0.0
    # 軸線の直先へ突き抜けている線（十字交差）のみを除外（少し離れた指し先の枠線は許容）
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

    # 本物の矢印ヘッドは先端から後方(-along)へ離れるほど |perp| が大きくなる（斜めV字）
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


def extract_vector_primitives(qimg, text_boxes=None, *, detect_shapes=True, detect_colors=True):
    """画像から整った水平/垂直罫線・斜め直線・四角枠・円/楕円・矢印を正規化座標(0..1)で抽出する"""
    empty = {"lines": [], "rects": [], "ellipses": [], "arrows": []}
    rgb = _qimage_to_rgb_array(qimg, max_edge=1400)
    if rgb.size == 0:
        return empty
    h, w, _ = rgb.shape
    ink = _compute_ink_mask(rgb)
    if int(np.count_nonzero(ink)) < 30:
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
        # 円・楕円を先に検出して外周をマスクすることで、丸の上下が誤って水平線に分割されるのを防ぐ
        ellipses, ellipse_mask = _detect_ellipses_first(ink, rgb, detect_colors=detect_colors)

    line_ink = ink & (~ellipse_mask)
    h_raw, h_used = _detect_axis_lines(line_ink, rgb, text_boxes_px, axis="h", detect_colors=detect_colors)
    v_raw, v_used = _detect_axis_lines(line_ink, rgb, text_boxes_px, axis="v", detect_colors=detect_colors)

    h_diag = [d for d in h_raw if d["kind"] == "diag"]
    v_diag = [d for d in v_raw if d["kind"] == "diag"]
    h_lines = _merge_collinear_lines([d for d in h_raw if d["kind"] == "h"], axis="h", img_w=w, img_h=h)
    v_lines = _merge_collinear_lines([d for d in v_raw if d["kind"] == "v"], axis="v", img_w=w, img_h=h)

    # 表・囲み枠の角を厳密スナップし、同軸の分割断片も統合してから独立4辺長方形を rects へ昇格
    _snap_line_intersections(h_lines, v_lines, tol=max(12.0, min(w, h) * 0.018))
    h_lines = _merge_collinear_lines(h_lines, axis="h", img_w=w, img_h=h)
    v_lines = _merge_collinear_lines(v_lines, axis="v", img_w=w, img_h=h)
    _snap_line_intersections(h_lines, v_lines, tol=max(8.0, min(w, h) * 0.012))
    rects, h_lines, v_lines = _extract_closed_rects(h_lines, v_lines, tol=max(6.0, min(w, h) * 0.010))

    diag_lines = list(h_diag) + list(v_diag)
    if detect_shapes:
        exclude_all = ellipse_mask | h_used | v_used | text_mask
        more_diags, more_ellipses = _detect_remaining_shapes(ink, rgb, exclude_all, detect_colors=detect_colors)
        diag_lines.extend(more_diags)
        ellipses.extend(more_ellipses)

    # 矢印ヘッドを検出できた直線をきれいなベクター矢印へ昇格（T字交差点や表罫線は除外）
    arrows = []
    if detect_shapes:
        h_lines, h_arr = _promote_arrows_from_lines(h_lines, line_ink, text_mask, rects=rects, h_lines=h_lines, v_lines=v_lines)
        v_lines, v_arr = _promote_arrows_from_lines(v_lines, line_ink, text_mask, rects=rects, h_lines=h_lines, v_lines=v_lines)
        diag_lines, d_arr = _promote_arrows_from_lines(diag_lines, line_ink, text_mask, rects=rects, h_lines=h_lines, v_lines=v_lines)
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
        # ベースライン（y1）と高さが近いセル同士を同じ水平ラインに揃える
        order = sorted(range(len(items)), key=lambda i: (items[i]["y0"] + items[i]["y1"]) * 0.5)
        row_groups = []
        for idx in order:
            it = items[idx]
            cy = 0.5 * (it["y0"] + it["y1"]) * page_h
            bh = max(6.0, (it["y1"] - it["y0"]) * page_h)
            placed = False
            for grp in row_groups:
                if abs(cy - grp["cy"]) <= min(bh, grp["h"]) * 0.42:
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
                    cur_h = max(0.008, items[i]["y1"] - items[i]["y0"])
                    # 極端に高さが違う見出し文字と本文は高さを強制統一しない
                    if 0.72 <= cur_h / max(0.008, med_h) <= 1.38:
                        items[i]["y1"] = med_y1
                        items[i]["y0"] = max(0.0, med_y1 - med_h)

    if snap_columns and len(items) >= 2:
        col_tol = max(0.012, 10.0 / max(1.0, page_w))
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
                    items[i]["x1"] = min(1.0, max(snap_x + 0.01, items[i]["x1"] + dx))

    return items


def _resolve_text_entries_for_page(edited_text, orig_lines):
    """編集後のテキスト行とOCR座標（および表セルspans）を対応付ける"""
    new_lines = [ln.strip() for ln in (edited_text or "").splitlines() if ln.strip()]
    if not new_lines:
        return []
    entries = []
    if len(new_lines) == len(orig_lines):
        for i, txt in enumerate(new_lines):
            ol = orig_lines[i]
            spans = ol.get("spans") or []
            # 未編集（元テキストと一致）かつ複数セルスパンを持つ場合はセル座標で配置して表レイアウトを完全維持
            orig_txt = str(ol.get("text", "")).strip()
            if len(spans) >= 2 and txt == orig_txt:
                for sp in spans:
                    st = str(sp.get("text", "")).strip()
                    if st:
                        entries.append({
                            "text": st,
                            "x0": float(sp["x0"]),
                            "y0": float(sp["y0"]),
                            "x1": float(sp["x1"]),
                            "y1": float(sp["y1"]),
                        })
            else:
                entries.append({
                    "text": txt,
                    "x0": float(ol["x0"]),
                    "y0": float(ol["y0"]),
                    "x1": float(ol["x1"]),
                    "y1": float(ol["y1"]),
                })
        return entries

    # 行数が編集で変化した場合はページ縦範囲に比例配置
    n = len(new_lines)
    y_start = float(orig_lines[0]["y0"]) if orig_lines else 0.06
    y_end = float(orig_lines[-1]["y1"]) if orig_lines else 0.92
    span = max(0.28, y_end - y_start)
    step = span / n
    for i, txt in enumerate(new_lines):
        entries.append({
            "text": txt,
            "x0": 0.06,
            "y0": y_start + i * step,
            "x1": 0.94,
            "y1": y_start + (i + 0.78) * step,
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


def build_vector_reconstructed_pdf(
    output_path,
    page_images,
    page_ocr_results,
    edited_texts,
    *,
    detect_shapes=True,
    align_text=True,
    detect_colors=True,
):
    """元の手書き画像を一切貼らず、活字（ベクターテキスト）と整った線・枠・円・矢印だけで白紙に新しいPDFを構築する"""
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

            orig_lines = (page_ocr_results[idx].get("lines") or []) if idx < len(page_ocr_results) else []
            ed_txt = edited_texts[idx] if idx < len(edited_texts) else ""
            raw_entries = _resolve_text_entries_for_page(ed_txt, orig_lines)
            text_boxes = [(e["x0"], e["y0"], e["x1"], e["y1"]) for e in raw_entries]

            # 1. 元画像から罫線・四角枠・斜め線・丸・矢印を抽出（背景画像自体は一切貼らない）
            primitives = (
                extract_vector_primitives(
                    qimg,
                    text_boxes=text_boxes,
                    detect_shapes=detect_shapes,
                    detect_colors=detect_colors,
                )
                if (detect_shapes and qimg is not None and not qimg.isNull())
                else {"lines": [], "rects": [], "ellipses": [], "arrows": []}
            )

            # Gemini OCR等から追加のベクター図形情報が渡されている場合も統合
            if idx < len(page_ocr_results):
                for ext_ln in (page_ocr_results[idx].get("vector_lines") or []):
                    primitives["lines"].append(ext_ln)

            # 2. 図形を白紙ページへシャープなベクターとして描画
            for r in primitives["rects"]:
                sh = page.new_shape()
                lw = max(0.7, min(3.2, r["width_norm"] * norm_pt * 0.95))
                sh.draw_rect(pymupdf.Rect(r["x0"] * page_w, r["y0"] * page_h, r["x1"] * page_w, r["y1"] * page_h))
                sh.finish(color=r["color"], width=lw, lineJoin=0)
                sh.commit()

            for ln in primitives["lines"]:
                sh = page.new_shape()
                lw = max(0.6, min(3.0, ln["width_norm"] * norm_pt * 0.92))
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
                lw = max(0.8, min(3.0, ar["width_norm"] * norm_pt * 0.95))
                x0, y0 = ar["x0"] * page_w, ar["y0"] * page_h
                x1, y1 = ar["x1"] * page_w, ar["y1"] * page_h
                dx, dy = x1 - x0, y1 - y0
                length = max(1.0, math.hypot(dx, dy))
                head_len = max(5.5, min(14.0, max(lw * 4.5, length * 0.14)))
                # 軸線が矢印先端から突き抜けないよう先端少し手前で止める
                sx1 = x1 - (dx / length) * (head_len * 0.7) if length > head_len else x1
                sy1 = y1 - (dy / length) * (head_len * 0.7) if length > head_len else y1
                sh.draw_line((x0, y0), (sx1, sy1))
                sh.finish(color=ar["color"], width=lw, lineCap=1)
                _draw_arrow_head(sh, x0, y0, x1, y1, lw, ar["color"])
                sh.commit()

            # 3. 活字（テキスト）の行・左端・サイズを整えて白紙へ描画
            entries = (
                align_text_entries(raw_entries, page_w=page_w, page_h=page_h, snap_rows=True, snap_columns=True)
                if align_text
                else raw_entries
            )
            if not entries:
                continue

            # まず各エントリの生フォントサイズを計算し、本文同士のわずかな手書きサイズムラを滑らかに統一
            raw_fs_list = []
            for e in entries:
                box_w = max(8.0, (e["x1"] - e["x0"]) * page_w)
                box_h = max(8.0, (e["y1"] - e["y0"]) * page_h)
                em_w = _estimate_text_width_em(e["text"])
                fs = min(box_h * 0.86, box_w / em_w * 1.08)
                fs = max(6.0, min(42.0, fs))
                raw_fs_list.append(fs)
            if align_text and len(raw_fs_list) >= 3:
                med_fs = float(np.median(raw_fs_list))
                raw_fs_list = [
                    med_fs if (0.82 <= (fs / max(1.0, med_fs)) <= 1.22) else fs
                    for fs in raw_fs_list
                ]

            for e, fs in zip(entries, raw_fs_list, strict=False):
                txt = e["text"]
                if not txt:
                    continue
                x0 = max(4.0, e["x0"] * page_w)
                y0 = max(2.0, e["y0"] * page_h)
                y1 = min(page_h - 2.0, max(y0 + fs, e["y1"] * page_h))
                box_h = y1 - y0
                # 右端はみ出し防止
                est_w = _estimate_text_width_em(txt) * fs
                avail_w = max(24.0, page_w - x0 - 6.0)
                if est_w > avail_w:
                    fs = max(5.5, fs * (avail_w / est_w))
                baseline_y = min(page_h - 2.0, y1 - max(1.2, box_h * 0.14))
                color = (
                    sample_text_ink_color(qimg, (e["x0"], e["y0"], e["x1"], e["y1"]), default_color=_DEFAULT_TEXT_COLOR)
                    if (detect_colors and qimg is not None and not qimg.isNull())
                    else _DEFAULT_TEXT_COLOR
                )
                try:
                    page.insert_text(
                        (x0, baseline_y),
                        txt,
                        fontname="japan",
                        fontsize=fs,
                        render_mode=0,
                        color=color,
                    )
                except Exception:
                    continue

        doc.save(output_path, garbage=3, deflate=True)
    finally:
        doc.close()

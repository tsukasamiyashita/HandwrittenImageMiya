"""RapidOCR（PP-OCRv6 内蔵ONNXモデル）を用いた完全オフライン高精度日本語OCRモジュール"""

import hashlib
import os
import pathlib
import threading
import urllib.request

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage

_ENGINE_LOCK = threading.Lock()
_CACHED_ENGINES = {}

# RapidOCR 精度プリセット (key, UI表示名, det_model_type, rec_model_type, limit_side_len)
RAPIDOCR_MODEL_PRESETS = (
    ("small", "標準・高速（small・内蔵モデル）", "small", "small", 1920),
    ("rec_medium", "認識強化（rec=medium・バランス高精度）", "small", "medium", 1920),
    ("medium", "最高精度（det+rec=medium・極小文字向け）", "medium", "medium", 1920),
)

# 日本語JIS常用漢字には使われない中国語簡体字のみを安全に日本の新字体へ変換するテーブル
# （日本語で正当に使う漢字: 机・面・後・台・云・里・別・干・谷・回・松・板・注・余・制・表・並・豊 等は絶対に含めない）
_SIMPLIFIED_TO_JP_MAP = str.maketrans({
    "专": "専",
    "业": "業",
    "东": "東",
    "乐": "楽",
    "书": "書",
    "买": "買",
    "产": "産",
    "优": "優",
    "传": "伝",
    "伤": "傷",
    "伪": "偽",
    "偿": "償",
    "储": "儲",
    "关": "関",
    "兴": "興",
    "养": "養",
    "净": "浄",
    "减": "減",
    "则": "則",
    "刚": "剛",
    "创": "創",
    "剂": "剤",
    "务": "務",
    "动": "動",
    "劲": "勁",
    "劳": "労",
    "势": "勢",
    "协": "協",
    "单": "単",
    "卖": "売",
    "压": "圧",
    "县": "県",
    "发": "発",
    "变": "変",
    "员": "員",
    "响": "響",
    "团": "団",
    "围": "囲",
    "图": "図",
    "场": "場",
    "坚": "堅",
    "处": "処",
    "备": "備",
    "头": "頭",
    "实": "実",
    "对": "対",
    "应": "応",
    "开": "開",
    "异": "異",
    "张": "張",
    "弹": "弾",
    "态": "態",
    "总": "総",
    "戶": "戸",
    "执": "執",
    "扩": "拡",
    "扫": "掃",
    "扬": "揚",
    "护": "護",
    "报": "報",
    "拟": "擬",
    "择": "択",
    "损": "損",
    "换": "換",
    "时": "時",
    "显": "顕",
    "权": "権",
    "构": "構",
    "查": "査",
    "标": "標",
    "栏": "欄",
    "树": "樹",
    "样": "様",
    "桥": "橋",
    "检": "検",
    "毁": "毀",
    "洁": "潔",
    "测": "測",
    "济": "済",
    "涂": "塗",
    "润": "潤",
    "涩": "渋",
    "满": "満",
    "灵": "霊",
    "炼": "練",
    "烧": "焼",
    "热": "熱",
    "爱": "愛",
    "狮": "獅",
    "玛": "瑪",
    "环": "環",
    "现": "現",
    "电": "電",
    "畅": "暢",
    "盘": "盤",
    "矿": "鉱",
    "码": "碼",
    "硕": "碩",
    "确": "確",
    "离": "離",
    "种": "種",
    "积": "積",
    "稳": "穏",
    "竞": "競",
    "筹": "籌",
    "简": "簡",
    "类": "類",
    "紧": "緊",
    "约": "約",
    "级": "級",
    "纯": "純",
    "纲": "綱",
    "纳": "納",
    "纵": "縦",
    "纸": "紙",
    "纹": "紋",
    "线": "線",
    "练": "練",
    "组": "組",
    "细": "細",
    "织": "織",
    "终": "終",
    "经": "経",
    "结": "結",
    "绘": "絵",
    "给": "給",
    "绝": "絶",
    "统": "統",
    "继": "継",
    "绩": "績",
    "绪": "緒",
    "续": "続",
    "维": "維",
    "综": "総",
    "绿": "緑",
    "缓": "緩",
    "编": "編",
    "缘": "縁",
    "缝": "縫",
    "缩": "縮",
    "职": "職",
    "联": "連",
    "肃": "粛",
    "胜": "勝",
    "节": "節",
    "荣": "栄",
    "荫": "陰",
    "获": "獲",
    "营": "営",
    "蓝": "藍",
    "虽": "雖",
    "虾": "蝦",
    "蚁": "蟻",
    "补": "補",
    "见": "見",
    "观": "観",
    "规": "規",
    "视": "視",
    "览": "覧",
    "觉": "覚",
    "计": "計",
    "订": "訂",
    "认": "認",
    "讨": "討",
    "让": "譲",
    "训": "訓",
    "议": "議",
    "讯": "訊",
    "记": "記",
    "讲": "講",
    "许": "許",
    "论": "論",
    "设": "設",
    "访": "訪",
    "证": "証",
    "评": "評",
    "识": "識",
    "诉": "訴",
    "词": "詞",
    "译": "訳",
    "试": "試",
    "诗": "詩",
    "话": "話",
    "询": "詢",
    "该": "該",
    "详": "詳",
    "语": "語",
    "误": "誤",
    "说": "説",
    "请": "請",
    "诸": "諸",
    "读": "読",
    "课": "課",
    "谁": "誰",
    "调": "調",
    "谅": "諒",
    "谈": "談",
    "谋": "謀",
    "谐": "諧",
    "谢": "謝",
    "谨": "謹",
    "负": "負",
    "财": "財",
    "责": "責",
    "账": "帳",
    "货": "貨",
    "质": "質",
    "购": "購",
    "贮": "貯",
    "贴": "貼",
    "贷": "貸",
    "费": "費",
    "资": "資",
    "赔": "賠",
    "赞": "賛",
    "趋": "趨",
    "车": "車",
    "转": "転",
    "轮": "輪",
    "软": "軟",
    "轴": "軸",
    "轻": "軽",
    "载": "載",
    "较": "較",
    "辈": "輩",
    "辉": "輝",
    "辑": "輯",
    "输": "輸",
    "边": "辺",
    "达": "達",
    "迁": "遷",
    "过": "過",
    "迈": "邁",
    "运": "運",
    "还": "還",
    "这": "這",
    "进": "進",
    "远": "遠",
    "违": "違",
    "连": "連",
    "迟": "遅",
    "适": "適",
    "选": "選",
    "遗": "遺",
    "邮": "郵",
    "邻": "隣",
    "郑": "鄭",
    "释": "釈",
    "针": "針",
    "钟": "鐘",
    "钢": "鋼",
    "铁": "鉄",
    "铃": "鈴",
    "铅": "鉛",
    "铆": "鋲",
    "银": "銀",
    "链": "鎖",
    "锁": "鎖",
    "锅": "鍋",
    "锐": "鋭",
    "错": "錯",
    "锡": "錫",
    "锤": "槌",
    "锻": "鍛",
    "镀": "鍍",
    "镜": "鏡",
    "长": "長",
    "门": "門",
    "闪": "閃",
    "闭": "閉",
    "问": "問",
    "闲": "閑",
    "间": "間",
    "阀": "弁",
    "阁": "閣",
    "阅": "閲",
    "队": "隊",
    "阳": "陽",
    "阴": "陰",
    "阵": "陣",
    "阶": "階",
    "际": "際",
    "陆": "陸",
    "陈": "陳",
    "险": "険",
    "隐": "隠",
    "难": "難",
    "雾": "霧",
    "项": "項",
    "顺": "順",
    "须": "須",
    "顽": "頑",
    "顾": "顧",
    "顿": "頓",
    "预": "予",
    "领": "領",
    "颇": "頗",
    "频": "頻",
    "题": "題",
    "颜": "顔",
    "额": "額",
    "风": "風",
    "飞": "飛",
    "饭": "飯",
    "饮": "飲",
    "饰": "飾",
    "馆": "館",
    "马": "馬",
    "驱": "駆",
    "驻": "駐",
    "驾": "駕",
    "验": "験",
    "鱼": "魚",
    "鲜": "鮮",
    "黃": "黄",
    "齐": "斉",
    "齿": "歯",
    "龙": "竜",
    "龟": "亀",
})


def normalize_japanese_ocr_text(text):
    """多言語ONNXモデルが稀に出力する中国語簡体字グリフを安全な日本語新字体へ整える"""
    if not text:
        return ""
    out = str(text).translate(_SIMPLIFIED_TO_JP_MAP)
    return out.strip()


def is_rapidocr_available():
    """RapidOCR（ONNX Runtime同梱モデル）が利用可能か高速に確認する"""
    try:
        import importlib.util
        return (
            importlib.util.find_spec("rapidocr") is not None
            and importlib.util.find_spec("onnxruntime") is not None
        )
    except Exception:
        return False


def is_rapidocr_model_cached(model_preset="small"):
    """指定プリセットのONNXモデルがローカルに存在するか（通信・エンジン初期化なし）高速確認する"""
    if not is_rapidocr_available():
        return False
    preset_info = next((p for p in RAPIDOCR_MODEL_PRESETS if p[0] == model_preset), None)
    if preset_info is None:
        return False
    _key, _lbl, det_name, rec_name, _lim = preset_info
    if det_name == "small" and rec_name == "small":
        return True
    try:
        import importlib.util
        spec = importlib.util.find_spec("rapidocr")
        if spec is None or not spec.origin:
            return False
        pkg_models = pathlib.Path(spec.origin).parent / "models"
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        cache_dir = pathlib.Path(base) / "HandwrittenImageMiya" / "rapidocr_models"
        needed = []
        if det_name != "small":
            needed.append(f"PP-OCRv6_det_{det_name}.onnx")
        if rec_name != "small":
            needed.append(f"PP-OCRv6_rec_{rec_name}.onnx")
        return all((pkg_models / fn).is_file() or (cache_dir / fn).is_file() for fn in needed)
    except Exception:
        return False


def _user_model_cache_dir():
    """PyInstaller EXE環境でも永続保存できるユーザー単位のRapidOCRモデルキャッシュ先を返す"""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "HandwrittenImageMiya", "rapidocr_models")
    os.makedirs(path, exist_ok=True)
    return path


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _resolve_model_path(section, model_type, progress_cb=None):
    """同梱modelsフォルダ→永続キャッシュ→SHA256検証付き初回ダウンロードの順でONNXパスを解決する"""
    import rapidocr
    import yaml

    pkg_models = pathlib.Path(rapidocr.__file__).parent / "models"
    cfg_path = pathlib.Path(rapidocr.__file__).parent / "default_models.yaml"
    fname = f"PP-OCRv6_{section}_{model_type}.onnx"
    bundled = pkg_models / fname
    if bundled.is_file():
        return str(bundled)

    cache_path = pathlib.Path(_user_model_cache_dir()) / fname
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    meta_key = f"multi_PP-OCRv6_{section}_{model_type}"
    info = ((cfg.get("onnxruntime") or {}).get("PP-OCRv6") or {}).get(section, {}).get(meta_key, {})
    url = str(info.get("model_dir", "")).strip()
    expected_sha = str(info.get("SHA256", "")).strip().lower()

    if cache_path.is_file():
        if not expected_sha or _sha256_file(cache_path) == expected_sha:
            return str(cache_path)

    if not url:
        raise RuntimeError(f"RapidOCR {model_type} モデル（{fname}）の取得先が見つかりませんでした。")
    if progress_cb is not None and progress_cb(0, 1, f"高精度モデル（{fname}）を初回取得中...") is False:
        raise RuntimeError("モデル取得を中止しました。")

    tmp_path = str(cache_path) + ".part"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "HandwrittenImageMiya/4.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp_path, "wb") as out:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        if expected_sha and _sha256_file(tmp_path) != expected_sha:
            raise RuntimeError(f"モデルファイルの検証に失敗しました（{fname}）。")
        os.replace(tmp_path, str(cache_path))
        return str(cache_path)
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise RuntimeError(
            f"高精度モデル（{fname}）の初回ダウンロードに失敗しました。\n"
            "インターネット接続を確認するか、「標準・高速（small・内蔵モデル）」を選んでください。\n"
            f"詳細: {e}"
        ) from e


def get_rapidocr_engine(model_preset="small", progress_cb=None):
    """指定プリセット（small / rec_medium / medium）のPP-OCRv6エンジンをキャッシュ付きで返す"""
    preset_info = next((p for p in RAPIDOCR_MODEL_PRESETS if p[0] == model_preset), RAPIDOCR_MODEL_PRESETS[0])
    key, _lbl, det_name, rec_name, det_limit = preset_info
    cached = _CACHED_ENGINES.get(key)
    if cached is not None:
        return cached
    with _ENGINE_LOCK:
        cached = _CACHED_ENGINES.get(key)
        if cached is not None:
            return cached
        from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

        det_enum = ModelType.MEDIUM if det_name == "medium" else ModelType.SMALL
        rec_enum = ModelType.MEDIUM if rec_name == "medium" else ModelType.SMALL
        params = {
            "Det.engine_type": EngineType.ONNXRUNTIME,
            "Rec.engine_type": EngineType.ONNXRUNTIME,
            "Cls.engine_type": EngineType.ONNXRUNTIME,
            "Det.ocr_version": OCRVersion.PPOCRV6,
            "Det.model_type": det_enum,
            "Rec.lang_type": LangRec.JAPAN,
            "Rec.ocr_version": OCRVersion.PPOCRV6,
            "Rec.model_type": rec_enum,
            "Det.limit_side_len": int(det_limit),
            "Det.limit_type": "max",
        }
        # medium選択時は永続ユーザーキャッシュ経由で解決（PyInstaller EXE再起動後もオフライン維持）
        if det_name != "small":
            params["Det.model_path"] = _resolve_model_path("det", det_name, progress_cb=progress_cb)
        if rec_name != "small":
            params["Rec.model_path"] = _resolve_model_path("rec", rec_name, progress_cb=progress_cb)
        eng = RapidOCR(params=params)
        _CACHED_ENGINES[key] = eng
        return eng


def _qimage_to_bgr_array(qimg):
    """QImageをRapidOCR/OpenCV用のBGR numpy配列(H, W, 3) uint8へ安全に変換する"""
    rgb = qimg.convertToFormat(QImage.Format.Format_RGB888)
    w, h = rgb.width(), rgb.height()
    if w <= 0 or h <= 0:
        return np.zeros((0, 0, 3), dtype=np.uint8)
    bpl = rgb.bytesPerLine()
    raw = rgb.constBits().asstring(bpl * h)
    arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, bpl))[:, : w * 3].reshape((h, w, 3))
    return arr[:, :, ::-1].copy()


def _extract_rapidocr_lines(res, img_w, img_h):
    """RapidOCRの返却結果から正規化座標(0..1)と信頼度スコア付きの行リストを返す"""
    if res is None:
        return []
    boxes = getattr(res, "boxes", None)
    txts = getattr(res, "txts", None)
    scores = getattr(res, "scores", None)
    if boxes is None or txts is None:
        return []
    pw = max(1.0, float(img_w))
    ph = max(1.0, float(img_h))
    score_list = list(scores) if scores is not None else []
    lines = []
    for i, (box, raw_txt) in enumerate(zip(boxes, txts, strict=False)):
        txt = normalize_japanese_ocr_text(raw_txt)
        if not txt:
            continue
        pts = np.asarray(box, dtype=np.float32).reshape(-1, 2)
        if pts.shape[0] < 2:
            continue
        x0 = max(0.0, min(1.0, float(pts[:, 0].min()) / pw))
        y0 = max(0.0, min(1.0, float(pts[:, 1].min()) / ph))
        x1 = max(x0 + 0.002, min(1.0, float(pts[:, 0].max()) / pw))
        y1 = max(y0 + 0.002, min(1.0, float(pts[:, 1].max()) / ph))
        try:
            sc = float(score_list[i]) if i < len(score_list) else 1.0
        except (TypeError, ValueError):
            sc = 1.0
        if not np.isfinite(sc):
            sc = 1.0
        lines.append({"text": txt, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "score": round(max(0.0, min(1.0, sc)), 4)})
    lines.sort(key=lambda d: (round((d["y0"] + d["y1"]) * 0.5, 2), d["x0"]))
    return lines


def _upscale_tile_for_rapidocr(crop, *, max_scale=1.8, max_edge=2200):
    """帯分割タイルを滑らかに拡大し、極小文字（8〜11px）の認識精度を引き上げる"""
    cw, ch = crop.width(), crop.height()
    cur_max = max(cw, ch)
    if cur_max <= 0 or cur_max >= max_edge:
        return crop
    target = min(max_edge, int(round(cur_max * max_scale)))
    if target <= cur_max:
        return crop
    return crop.scaled(
        target, target,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def run_rapidocr_batch(qimages, progress_cb=None, high_res_tile=True, model_preset="small", disable_cls=True):
    """複数QImageを高精度オフライン日本語OCR（RapidOCR PP-OCRv6）で一括認識する"""
    if not qimages:
        return []
    if progress_cb is not None and progress_cb(0, len(qimages), "高精度オフラインOCR（RapidOCR）を準備中...") is False:
        return []
    os.environ.setdefault("TQDM_DISABLE", "1")
    engine = get_rapidocr_engine(model_preset=model_preset, progress_cb=progress_cb)
    use_cls_flag = not bool(disable_cls)

    from hmi_app.v34_ocr import _build_ocr_tile_rects, _map_tile_lines_to_page, _merge_ocr_lines_nms

    results = []
    total = len(qimages)
    for idx, qimg in enumerate(qimages):
        if progress_cb is not None and progress_cb(idx, total, f"高精度オフラインOCRで文字認識中... ({idx + 1}/{total})") is False:
            return results
        if qimg is None or qimg.isNull():
            results.append({"width": 1, "height": 1, "text": "", "lines": []})
            continue
        pw, ph = qimg.width(), qimg.height()
        full_bgr = _qimage_to_bgr_array(qimg)
        if full_bgr.size == 0:
            results.append({"width": max(1, pw), "height": max(1, ph), "text": "", "lines": []})
            continue

        # 1) 全体認識パス（disable_cls=True時は180度反転の誤判定による数字崩れを防止）
        full_res = engine(full_bgr, use_cls=use_cls_flag)
        cands = [(1, ln) for ln in _extract_rapidocr_lines(full_res, pw, ph)]

        # 2) 高密度・300dpi PDFを含む縦長ページでオーバーラップ帯分割し、細かい手書き・極小文字を補完
        if high_res_tile and ph >= pw * 1.15 and max(pw, ph) >= 520:
            num_bands = 3 if ph > 2600 else 2
            rects = _build_ocr_tile_rects(pw, ph, num_bands=num_bands, overlap_ratio=0.14)
            for b_i, (tx0, ty0, tx1, ty1) in enumerate(rects):
                if progress_cb is not None and progress_cb(
                    idx, total, f"高精度オフラインOCRで細文字を拡大確認中... ({idx + 1}/{total} - 領域{b_i + 1}/{len(rects)})"
                ) is False:
                    return results
                crop = qimg.copy(tx0, ty0, tx1 - tx0, ty1 - ty0)
                up_crop = _upscale_tile_for_rapidocr(crop, max_scale=1.8, max_edge=2200)
                crop_bgr = _qimage_to_bgr_array(up_crop)
                if crop_bgr.size == 0:
                    continue
                tile_res = engine(crop_bgr, use_cls=use_cls_flag)
                tile_lines = _extract_rapidocr_lines(tile_res, up_crop.width(), up_crop.height())
                for ln in _map_tile_lines_to_page(tile_lines, tx0, ty0, tx1, ty1, pw, ph):
                    cands.append((1, ln))

        merged = _merge_ocr_lines_nms(cands)
        results.append({
            "width": pw,
            "height": ph,
            "text": "\n".join(x["text"] for x in merged),
            "lines": merged,
        })
        if progress_cb is not None:
            progress_cb(idx + 1, total, f"文字認識完了 ({idx + 1}/{total})")
    return results

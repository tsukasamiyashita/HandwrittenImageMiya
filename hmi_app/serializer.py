"""プロジェクト(.hwi)のシリアライズ・デシリアライズ処理"""

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainterPath, QPen, QPixmap, QPolygonF
from hmi_app.constants import DEFAULT_FONT_FAMILY, PROJECT_FORMAT_VERSION
from hmi_app.items import CurvedArrowItem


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

def pixmap_to_base64(pixmap, cache=None, allow_jpeg=False, jpeg_quality=95):
    if pixmap.isNull():
        return ""
    use_jpeg = bool(allow_jpeg and not pixmap.hasAlphaChannel())
    q = max(20, min(95, int(jpeg_quality)))
    fmt = "JPEG" if use_jpeg else "PNG"
    key = (pixmap.cacheKey(), fmt, q if use_jpeg else 0)
    if cache is not None and key in cache:
        return cache[key]
    byte_array = QByteArray()
    buffer = QBuffer(byte_array)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if use_jpeg:
        pixmap.save(buffer, "JPEG", q)
    else:
        pixmap.save(buffer, "PNG", 0)
    buffer.close()
    encoded = byte_array.toBase64().data().decode("utf-8")
    if cache is not None:
        cache[key] = encoded
    return encoded

def base64_to_pixmap(base64_str):
    if not isinstance(base64_str, str) or not base64_str:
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

def serialize_scene_state_dict(state, pix_cache=None, jpeg_quality=95):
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

        if item_type in ("line", "arrow", "dimension"):
            line = item["line"]
            s_item["line"] = [line.p1().x(), line.p1().y(), line.p2().x(), line.p2().y()]
            if item_type == "arrow" and item.get("double_ended", False):
                s_item["double_ended"] = True
            if item_type == "dimension" and item.get("custom_label"):
                s_item["custom_label"] = str(item["custom_label"])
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

        gid = item.get("group_id")
        if gid:
            s_item["group_id"] = str(gid)

        pdf_anno_kind = item.get("pdf_anno_kind")
        if pdf_anno_kind:
            s_item["pdf_anno_kind"] = str(pdf_anno_kind)

        serialized_items.append(s_item)

    # 不透明な背景画像はJPEGでエンコードして保存速度と容量を大幅改善
    bg_pixmap_base64 = pixmap_to_base64(state["bg_pixmap"], cache=pix_cache, allow_jpeg=True, jpeg_quality=jpeg_quality)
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
        "dimension_scale": float(state.get("dimension_scale", 1.0)),
        "dimension_unit": str(state.get("dimension_unit", "px")),
        "items": serialized_items,
    }

def serialize_project(scene, page_states=None, current_page=0, jpeg_quality=95):
    """単一ページまたは複数ページ全体を.hwiプロジェクト辞書へシリアライズする"""
    pix_cache = {}
    if page_states and len(page_states) > 1:
        pages_json = [serialize_scene_state_dict(st, pix_cache=pix_cache, jpeg_quality=jpeg_quality) for st in page_states]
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

    single = serialize_scene_state_dict(scene.get_scene_state(), pix_cache=pix_cache, jpeg_quality=jpeg_quality)
    return {
        "version": PROJECT_FORMAT_VERSION,
        "bg_pixmap": single["bg_pixmap"],
        "bg_rect": single["bg_rect"],
        "original_image_rect": single["original_image_rect"],
        "next_stamp_number": single["next_stamp_number"],
        "items": single["items"],
    }

def serialize_workspace_tabs(tab_entries, current_tab_index=0, jpeg_quality=95):
    """複数のタブを1つの.hwiワークスペース辞書へシリアライズする"""
    if not tab_entries:
        raise ValueError("保存対象のタブがありません。")
    pix_cache = {}
    serialized_tabs = []
    for entry in tab_entries:
        page_states = entry.get("page_states") or []
        if not page_states:
            continue
        pages_json = [serialize_scene_state_dict(st, pix_cache=pix_cache, jpeg_quality=jpeg_quality) for st in page_states]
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
        elif item_type == "dimension":
            c = item_data["line"]
            entry = {
                "type": "dimension",
                "line": QLineF(c[0], c[1], c[2], c[3]),
                "pen": pen,
                "custom_label": str(item_data.get("custom_label", "")),
                "pos": pos,
            }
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
            if item_data.get("group_id"):
                entry["group_id"] = str(item_data["group_id"])
            if item_data.get("pdf_anno_kind"):
                entry["pdf_anno_kind"] = str(item_data["pdf_anno_kind"])
            items_state.append(entry)

    saved_next = int(page_data.get("next_stamp_number", 0))
    next_stamp = max(saved_next, max_stamp + 1) if (saved_next > 0 or max_stamp > 0) else 1

    return {
        "items": items_state,
        "bg_pixmap": bg_pixmap,
        "bg_rect": bg_rect,
        "original_image_rect": orig_img_rect,
        "next_stamp_number": next_stamp,
        "dimension_scale": float(page_data.get("dimension_scale", 1.0)) if page_data.get("dimension_scale", 1.0) else 1.0,
        "dimension_unit": str(page_data.get("dimension_unit", "px")) if page_data.get("dimension_unit") in ("px", "mm", "cm", "m") else "px",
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

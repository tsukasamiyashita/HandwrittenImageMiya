"""描画・編集・Undo履歴を管理するグラフィックスシーン"""

import bisect
import math
import time
import uuid
from PyQt6.QtCore import QLineF, QPointF, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PyQt6.QtWidgets import QApplication, QDialog, QFontDialog, QGraphicsItem, QGraphicsScene, QInputDialog, QLineEdit, QMenu
from hmi_app.constants import CLOSED_PATH_SHAPES, DEFAULT_FONT_FAMILY, MAX_UNDO_MEMORY_BYTES, MAX_UNDO_STEPS, PATH_SHAPES, PDF_TEXT_ANNO_KINDS, STAMP_PRESETS
from hmi_app.helpers import _is_qt_alive, build_shape_path, create_blur_pixmap, create_mosaic_pixmap, snap_line_point, snap_square_point
from hmi_app.items import ArrowItem, CalloutItem, CurvedArrowItem, CustomEllipseItem, CustomLineItem, CustomPathItem, CustomPixmapItem, CustomPolygonItem, CustomRectItem, CustomTextItem, DimensionItem, LabelStampItem, MagnifierItem, MarginHandleItem, NumberStampItem, SpotlightItem
from hmi_app.dialogs import QuickTextDialog


class AnnotationScene(QGraphicsScene):
    """画像と注釈を管理するシーン"""
    stateChanged = pyqtSignal()
    mouseSceneMoved = pyqtSignal(QPointF)
    statusMessageRequested = pyqtSignal(str, int)
    cropSelectionChanged = pyqtSignal(bool)
    pdfTextSelectionChanged = pyqtSignal(bool, object)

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
        self.show_snap_guides = True
        self.dimension_scale = 1.0
        self.dimension_unit = "px"
        self._snap_guides = []
        self._expanding_group_selection = False
        self._search_highlights = []
        self._pdf_text_cache = {}
        self._pdf_sel_anchor = None
        self._pdf_sel_end = None
        self._pdf_sel_rects = []
        self._pdf_sel_text = ""
        self._pdf_sel_dragging = False
        self._last_pdf_sel_dirty = QRectF()
        self._pdf_last_dbl_time = 0.0
        self._pdf_last_dbl_pos = QPointF()
        self._suppress_context_menu_until = 0.0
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
        if not self._expanding_group_selection and self.current_tool == "select":
            sel = self.selectedItems()
            gids = {
                str(it.data(1)) for it in sel
                if it is not self.bg_item and it.data(1)
            }
            if gids:
                to_select = [
                    it for it in self.annotation_items()
                    if it.data(1) and str(it.data(1)) in gids and not it.isSelected()
                ]
                if to_select:
                    self._expanding_group_selection = True
                    prev_blocked = self.signalsBlocked()
                    self.blockSignals(True)
                    try:
                        for it in to_select:
                            it.setSelected(True)
                    finally:
                        self.blockSignals(prev_blocked)
                        self._expanding_group_selection = False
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
        elif isinstance(item, DimensionItem):
            data = {
                "type": "dimension",
                "line": QLineF(item.line()),
                "pen": QPen(item.pen()),
                "custom_label": item.custom_label(),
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
        if data is not None and item.data(1):
            data["group_id"] = str(item.data(1))
        if data is not None and item.data(2):
            data["pdf_anno_kind"] = str(item.data(2))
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
        elif item_type == "dimension":
            new_item = DimensionItem(QLineF(data["line"]), QPen(data["pen"]), data.get("custom_label", ""))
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
        if new_item is not None and data.get("group_id"):
            new_item.setData(1, str(data["group_id"]))
        if new_item is not None and data.get("pdf_anno_kind"):
            new_item.setData(2, str(data["pdf_anno_kind"]))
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
                "dimension_scale": self.dimension_scale,
                "dimension_unit": self.dimension_unit,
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
            "dimension_scale": self.dimension_scale,
            "dimension_unit": self.dimension_unit,
        }

    def _add_bg_pixmap_item(self, pixmap, pos=None):
        """滑らかな補間モードを有効にした背景QGraphicsPixmapItemを生成してシーンへ追加する"""
        bg_it = self.addPixmap(pixmap)
        if pos is not None:
            bg_it.setPos(pos)
        bg_it.setZValue(-1.0)
        bg_it.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        bg_it.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        return bg_it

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
            if "dimension_scale" in state:
                self.dimension_scale = max(1e-6, float(state["dimension_scale"]))
            if state.get("dimension_unit") in ("px", "mm", "cm", "m"):
                self.dimension_unit = state["dimension_unit"]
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
                    self.bg_item = self._add_bg_pixmap_item(bg_pixmap)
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
        self._snap_guides.clear()
        self._rotate_center_scene = None
        self._is_erasing = False
        self._erased_in_stroke = False
        self.was_modified = False
        self.clear_crop_selection()
        self.clear_eyedropper()
        self.clear_eraser_cursor()
        self.clear_pdf_text_selection()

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

    def save_state(self, label=""):
        """操作のたびに状態をスタックに保存（ステップ数＋メモリ上限の二重ガード・操作名付き）"""
        state = self.get_scene_state()
        self._state_id_counter += 1
        state["_id"] = self._state_id_counter
        resolved = str(label or "").strip()
        if not resolved:
            if not self.undo_stack:
                resolved = "初期状態"
            else:
                prev_cnt = len(self.undo_stack[-1].get("items", ()))
                cur_cnt = len(state.get("items", ()))
                if cur_cnt > prev_cnt:
                    resolved = "注釈の追加"
                elif cur_cnt < prev_cnt:
                    resolved = "注釈の削除"
                else:
                    resolved = "編集操作"
        state["label"] = resolved
        self.undo_stack.append(state)
        self.redo_stack.clear()
        while len(self.undo_stack) > MAX_UNDO_STEPS:
            self.undo_stack.pop(0)
        while len(self.undo_stack) > 5 and self._estimate_undo_bytes() > MAX_UNDO_MEMORY_BYTES:
            self.undo_stack.pop(0)
        self.stateChanged.emit()

    def undo_count(self):
        return max(0, len(self.undo_stack) - 1)

    def redo_count(self):
        return len(self.redo_stack)

    def undo_label(self):
        if len(self.undo_stack) > 1:
            return str(self.undo_stack[-1].get("label", "") or "直前の操作")
        return ""

    def redo_label(self):
        if self.redo_stack:
            return str(self.redo_stack[-1].get("label", "") or "取り消した操作")
        return ""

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
        self.bg_item = self._add_bg_pixmap_item(pixmap)
        self.setSceneRect(QRectF(pixmap.rect()))

        self.original_image_rect = QRectF(0, 0, pixmap.width(), pixmap.height())
        if reset_stamp_counter:
            self.next_stamp_number = 1

        self.undo_stack.clear()
        self.redo_stack.clear()
        self._pdf_text_cache.clear()
        self.clear_pdf_text_selection()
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
            bg_it = self._add_bg_pixmap_item(
                pix if (pix is not None and not pix.isNull()) else QPixmap(),
                pos=r.topLeft(),
            )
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
        self._pdf_text_cache.clear()
        self.clear_pdf_text_selection()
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
        self._pdf_text_cache.clear()
        self.clear_pdf_text_selection()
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

    def clear_pdf_text_selection(self):
        had = bool(self._pdf_sel_rects) or self._pdf_sel_text or self._pdf_sel_anchor is not None
        dirty = QRectF(self._last_pdf_sel_dirty)
        self._pdf_sel_anchor = None
        self._pdf_sel_end = None
        self._pdf_sel_rects = []
        self._pdf_sel_text = ""
        self._pdf_sel_dragging = False
        self._last_pdf_sel_dirty = QRectF()
        if had:
            self.invalidate(dirty if not dirty.isEmpty() else self.sceneRect(), QGraphicsScene.SceneLayer.ForegroundLayer)
            self.pdfTextSelectionChanged.emit(False, QRectF())

    def has_pdf_text_selection(self):
        return bool(self._pdf_sel_text)

    def get_selected_pdf_text(self):
        return self._pdf_sel_text

    def get_selected_pdf_rects(self):
        return [QRectF(r) for r in self._pdf_sel_rects]

    def get_selected_pdf_page_rects(self):
        """選択中のPDF文字の行矩形を (page_idx, page_local_rect) のリストで返す"""
        if self._pdf_sel_anchor is None or self._pdf_sel_end is None:
            return []
        from hmi_app.v31_pdf_extras import build_pdf_selection
        p0, c0 = self._pdf_sel_anchor
        p1, c1 = self._pdf_sel_end
        if (p1, c1) < (p0, c0):
            p0, c0, p1, c1 = p1, c1, p0, c0
        out = []
        for pi in range(p0, p1 + 1):
            chars = self._get_pdf_page_chars(pi)
            if not chars:
                continue
            a = (pi, c0) if pi == p0 else (pi, 0)
            b = (pi, c1) if pi == p1 else (pi, len(chars) - 1)
            rects, _ = build_pdf_selection({pi: chars}, a, b, {pi: (0.0, 0.0)})
            for rc in rects:
                out.append((pi, rc))
        return out

    def find_pdf_text_annotations_in_selection(self):
        """選択中のPDF文字範囲と重なるPDF注釈（マーカー・下線・取消線・目隠し）を返す"""
        if self._pdf_sel_anchor is None or self._pdf_sel_end is None or not self._pdf_sel_text:
            return []
        tagged = [
            it for it in self.items()
            if it is not self.bg_item and it.zValue() >= 0 and it.data(0) != "transient_ui" and it.data(2) in PDF_TEXT_ANNO_KINDS
        ]
        if not tagged:
            return []
        page_rects = self.get_selected_pdf_page_rects()
        if not page_rects:
            return []
        p_lo = min(p for p, _ in page_rects)
        p_hi = max(p for p, _ in page_rects)
        offsets = self._pdf_page_offsets_map(p_lo, p_hi)
        sel_scene_rects = [
            rc.translated(*offsets.get(p_idx, (0.0, 0.0)))
            for p_idx, rc in page_rects
        ]
        matched = []
        for item in tagged:
            kind = str(item.data(2))
            ir = item.sceneBoundingRect()
            hit = False
            for src in sel_scene_rects:
                if kind == "underline":
                    check_rc = src.adjusted(-1.0, -1.0, 1.0, 3.0)
                    inter = ir.intersected(check_rc)
                    if inter.width() >= 2.0 and inter.height() >= 1.0:
                        hit = True
                        break
                else:
                    inter = ir.intersected(src)
                    min_h = min(4.0, max(1.5, min(src.height(), ir.height()) * 0.35))
                    if inter.width() >= 2.0 and inter.height() >= min_h:
                        hit = True
                        break
            if hit:
                matched.append(item)
        return matched

    def delete_pdf_text_annotations_in_selection(self):
        """選択中のPDF文字範囲と重なるPDF注釈を削除し、(削除件数, 種別件数辞書) を返す"""
        targets = self.find_pdf_text_annotations_in_selection()
        if not targets:
            return 0, {}
        counts = {}
        prev_blocked = self.signalsBlocked()
        self.blockSignals(True)
        try:
            for item in targets:
                kind = str(item.data(2))
                counts[kind] = counts.get(kind, 0) + 1
                if item.scene() is self:
                    self.removeItem(item)
        finally:
            self.blockSignals(prev_blocked)
        self.clear_pdf_text_selection()
        self.has_unsaved_changes = True
        self.save_state("PDF注釈の削除")
        self.invalidate_handles()
        return len(targets), counts

    def _emit_pdf_selection_state(self):
        if self._pdf_sel_rects and self._pdf_sel_text:
            u = QRectF(self._pdf_sel_rects[0])
            for r in self._pdf_sel_rects[1:]:
                u = u.united(r)
            self.pdfTextSelectionChanged.emit(True, u)
        else:
            self.pdfTextSelectionChanged.emit(False, QRectF())

    def _get_active_pdf_doc_and_page(self):
        main_win = self.parent()
        tab = getattr(main_win, "_active_doc_tab", None) if main_win is not None else None
        if tab is None or getattr(tab, "scene", None) is not self:
            return None, 0
        doc = getattr(tab, "current_pdf_doc", None)
        cur_p = int(getattr(tab, "current_pdf_page", 0))
        return doc, cur_p

    @staticmethod
    def _pdf_char_script_class(ch):
        """ダブルクリック単語選択用に日本語文字種・英数字・記号を分類する"""
        if not ch or ch.isspace():
            return "space"
        code = ord(ch)
        if ("0" <= ch <= "9") or ("A" <= ch <= "Z") or ("a" <= ch <= "z") or ch in ("_", "-"):
            return "ascii_word"
        if 0x3040 <= code <= 0x309F:
            return "hiragana"
        if 0x30A0 <= code <= 0x30FF or 0xFF66 <= code <= 0xFF9F or ch == "ー":
            return "katakana"
        if 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF or ch == "々":
            return "kanji"
        if 0xFF10 <= code <= 0xFF19 or 0xFF21 <= code <= 0xFF3A or 0xFF41 <= code <= 0xFF5A:
            return "full_alnum"
        return "punct"

    def _get_pdf_page_chars_and_lines(self, page_idx):
        doc, _ = self._get_active_pdf_doc_and_page()
        if doc is None or not (0 <= page_idx < len(doc)):
            return [], []
        try:
            rot = int(doc.load_page(page_idx).rotation) % 360
        except Exception:
            return [], []
        key = (id(doc), page_idx, rot)
        cached = self._pdf_text_cache.get(key)
        if cached is not None:
            return cached
        from hmi_app.v31_pdf_extras import extract_pdf_page_chars
        chars = extract_pdf_page_chars(doc, page_idx)
        lines = []
        if chars:
            cur_lk = chars[0][2]
            start_i = 0
            cur_rc = QRectF(chars[0][1])
            for idx in range(1, len(chars)):
                _c, rc, lk = chars[idx]
                if lk != cur_lk:
                    lines.append((cur_rc, start_i, idx - 1))
                    cur_lk = lk
                    start_i = idx
                    cur_rc = QRectF(rc)
                else:
                    cur_rc = cur_rc.united(rc)
            lines.append((cur_rc, start_i, len(chars) - 1))
        entry = (chars, lines)
        if len(self._pdf_text_cache) > 16:
            self._pdf_text_cache.clear()
        self._pdf_text_cache[key] = entry
        return entry

    def _get_pdf_page_chars(self, page_idx):
        return self._get_pdf_page_chars_and_lines(page_idx)[0]

    def _pdf_page_pos_info(self, scene_pos):
        doc, cur_p = self._get_active_pdf_doc_and_page()
        if doc is None:
            return None, None
        if self.is_continuous_mode() and self.continuous_page_rects:
            p_idx = self.page_index_for_point(scene_pos)
            p_idx = max(0, min(len(doc) - 1, p_idx))
            pr = self.continuous_page_rects[p_idx]
            return p_idx, QPointF(scene_pos.x() - pr.left(), scene_pos.y() - pr.top())
        return cur_p, QPointF(scene_pos)

    def _pdf_page_offsets_map(self, p0, p1):
        offsets = {}
        if self.is_continuous_mode() and self.continuous_page_rects:
            for p_idx in range(min(p0, p1), max(p0, p1) + 1):
                if 0 <= p_idx < len(self.continuous_page_rects):
                    pr = self.continuous_page_rects[p_idx]
                    offsets[p_idx] = (pr.left(), pr.top())
        else:
            for p_idx in range(min(p0, p1), max(p0, p1) + 1):
                offsets[p_idx] = (0.0, 0.0)
        return offsets

    def _hit_pdf_char(self, page_idx, local_pos):
        chars, lines = self._get_pdf_page_chars_and_lines(page_idx)
        if not chars:
            return None
        px, py = local_pos.x(), local_pos.y()
        # 1. 行矩形インデックスで該当行（±4px）だけを高速走査
        best_same = None
        best_same_d = float("inf")
        best_line_idx = 0
        best_line_d = float("inf")
        for li, (lrc, s_i, e_i) in enumerate(lines):
            if lrc.adjusted(-2.0, -4.0, 2.0, 4.0).contains(px, py):
                for idx in range(s_i, e_i + 1):
                    rc = chars[idx][1]
                    if rc.adjusted(-1.5, -1.5, 1.5, 1.5).contains(px, py):
                        return idx
                    dx = max(rc.left() - px, 0.0, px - rc.right())
                    if dx < best_same_d:
                        best_same_d = dx
                        best_same = idx
            elif lrc.top() - 4.0 <= py <= lrc.bottom() + 4.0:
                dx = max(lrc.left() - px, 0.0, px - lrc.right())
                if dx < best_same_d:
                    best_same_d = dx
                    best_same = s_i if px <= lrc.left() else e_i
            ldx = max(lrc.left() - px, 0.0, px - lrc.right())
            ldy = max(lrc.top() - py, 0.0, py - lrc.bottom())
            ld = ldx * ldx + ldy * ldy
            if ld < best_line_d:
                best_line_d = ld
                best_line_idx = li
        if best_same is not None:
            return best_same
        # 2. 該当行がない場合は最も近い行内の最近傍文字だけを探索
        _lrc, s_i, e_i = lines[best_line_idx]
        best_any = s_i
        best_any_d = float("inf")
        for idx in range(s_i, e_i + 1):
            rc = chars[idx][1]
            dx = max(rc.left() - px, 0.0, px - rc.right())
            dy = max(rc.top() - py, 0.0, py - rc.bottom())
            d = dx * dx + dy * dy
            if d < best_any_d:
                best_any_d = d
                best_any = idx
        return best_any

    def _update_pdf_text_selection_visual(self):
        if self._pdf_sel_anchor is None or self._pdf_sel_end is None:
            self.clear_pdf_text_selection()
            return
        from hmi_app.v31_pdf_extras import build_pdf_selection
        p0, _ = self._pdf_sel_anchor
        p1, _ = self._pdf_sel_end
        lo_p, hi_p = min(p0, p1), max(p0, p1)
        chars_map = {pi: self._get_pdf_page_chars(pi) for pi in range(lo_p, hi_p + 1)}
        offsets = self._pdf_page_offsets_map(lo_p, hi_p)
        rects, text = build_pdf_selection(chars_map, self._pdf_sel_anchor, self._pdf_sel_end, offsets)
        self._pdf_sel_rects = rects
        self._pdf_sel_text = text
        new_dirty = QRectF()
        for r in rects:
            new_dirty = r if new_dirty.isEmpty() else new_dirty.united(r)
        if not new_dirty.isEmpty():
            new_dirty = new_dirty.adjusted(-4.0, -4.0, 4.0, 4.0)
        dirty = self._last_pdf_sel_dirty.united(new_dirty) if not self._last_pdf_sel_dirty.isEmpty() else new_dirty
        self._last_pdf_sel_dirty = new_dirty
        if not dirty.isEmpty():
            self.invalidate(dirty, QGraphicsScene.SceneLayer.ForegroundLayer)

    def select_all_pdf_text_on_page(self):
        doc, cur_p = self._get_active_pdf_doc_and_page()
        if doc is None:
            return False
        chars = self._get_pdf_page_chars(cur_p)
        if not chars:
            return False
        self._pdf_sel_anchor = (cur_p, 0)
        self._pdf_sel_end = (cur_p, len(chars) - 1)
        self._update_pdf_text_selection_visual()
        self._emit_pdf_selection_state()
        return bool(self._pdf_sel_text)

    def set_search_highlights(self, highlights):
        """PDF検索一致箇所のハイライト矩形リスト [(QRectF, is_active), ...] を更新する"""
        self._search_highlights = list(highlights or [])
        self.invalidate(self.sceneRect(), QGraphicsScene.SceneLayer.ForegroundLayer)

    def clear_snap_guides(self):
        if self._snap_guides:
            dirty = QRectF()
            for gl in self._snap_guides:
                gr = QRectF(gl.p1(), gl.p2()).normalized().adjusted(-4.0, -4.0, 4.0, 4.0)
                dirty = dirty.united(gr) if not dirty.isEmpty() else gr
            self._snap_guides.clear()
            if not dirty.isEmpty():
                self.invalidate(dirty, QGraphicsScene.SceneLayer.ForegroundLayer)

    def _apply_snap_during_drag(self):
        """ドラッグ中の選択アイテムを他注釈やページ端・中央へ吸着させガイド線領域のみ再描画する"""
        if not self.show_snap_guides or not self._drag_initial_positions:
            self.clear_snap_guides()
            return
        moving = [it for it in self._drag_initial_positions if it.scene() is self]
        if not moving:
            self.clear_snap_guides()
            return
        moving_set = set(moving)

        def _box_of(it):
            if isinstance(it, (SpotlightItem, MagnifierItem)):
                return it.mapRectToScene(it.rect())
            return it.sceneBoundingRect()

        m_rect = QRectF()
        for it in moving:
            b = _box_of(it)
            m_rect = m_rect.united(b) if not m_rect.isEmpty() else b
        if m_rect.isEmpty():
            return

        # 連続スクロール中は現在ページ内を基準にして巨大PDFでもO(ページ内注釈数)に抑える
        ref_rect = self.page_rect_for_point(m_rect.center()) if self.is_continuous_mode() else self.sceneRect()
        scan_rect = ref_rect.adjusted(-24.0, -24.0, 24.0, 24.0) if not ref_rect.isEmpty() else QRectF()

        ref_xs = []
        ref_ys = []
        if not ref_rect.isEmpty():
            ref_xs.extend([ref_rect.left(), ref_rect.center().x(), ref_rect.right()])
            ref_ys.extend([ref_rect.top(), ref_rect.center().y(), ref_rect.bottom()])
        for other in self.annotation_items():
            if other in moving_set:
                continue
            ob = _box_of(other)
            if not scan_rect.isEmpty() and not scan_rect.intersects(ob):
                continue
            ref_xs.extend([ob.left(), ob.center().x(), ob.right()])
            ref_ys.extend([ob.top(), ob.center().y(), ob.bottom()])

        tol = max(3.0, 6.0 / self.get_view_scale())
        best_dx = None
        best_x_line = None
        for mx in (m_rect.left(), m_rect.center().x(), m_rect.right()):
            for rx in ref_xs:
                diff = rx - mx
                if abs(diff) <= tol and (best_dx is None or abs(diff) < abs(best_dx)):
                    best_dx = diff
                    best_x_line = rx

        best_dy = None
        best_y_line = None
        for my in (m_rect.top(), m_rect.center().y(), m_rect.bottom()):
            for ry in ref_ys:
                diff = ry - my
                if abs(diff) <= tol and (best_dy is None or abs(diff) < abs(best_dy)):
                    best_dy = diff
                    best_y_line = ry

        dx = best_dx if best_dx is not None else 0.0
        dy = best_dy if best_dy is not None else 0.0
        if abs(dx) > 1e-3 or abs(dy) > 1e-3:
            for it in moving:
                it.moveBy(dx, dy)

        guides = []
        if best_x_line is not None:
            top = ref_rect.top() if not ref_rect.isEmpty() else m_rect.top() - 200.0
            bot = ref_rect.bottom() if not ref_rect.isEmpty() else m_rect.bottom() + 200.0
            guides.append(QLineF(best_x_line, top, best_x_line, bot))
        if best_y_line is not None:
            lf = ref_rect.left() if not ref_rect.isEmpty() else m_rect.left() - 200.0
            ri = ref_rect.right() if not ref_rect.isEmpty() else m_rect.right() + 200.0
            guides.append(QLineF(lf, best_y_line, ri, best_y_line))

        if guides != self._snap_guides:
            dirty = QRectF()
            for gl in (*self._snap_guides, *guides):
                gr = QRectF(gl.p1(), gl.p2()).normalized().adjusted(-4.0, -4.0, 4.0, 4.0)
                dirty = dirty.united(gr) if not dirty.isEmpty() else gr
            self._snap_guides = guides
            if not dirty.isEmpty():
                self.invalidate(dirty, QGraphicsScene.SceneLayer.ForegroundLayer)

    def drawForeground(self, painter, rect):
        """補助グリッドおよび選択アイテムのサイズ変更用ハンドルを描画"""
        super().drawForeground(painter, rect)
        if self._is_exporting:
            return

        # PDF検索ハイライト
        if self._pdf_sel_rects:
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(0, 95, 184, 72)))
            for s_rect in self._pdf_sel_rects:
                if s_rect.intersects(rect):
                    painter.drawRect(s_rect)
            painter.restore()

        if self._search_highlights:
            painter.save()
            for h_rect, is_active in self._search_highlights:
                if not h_rect.intersects(rect):
                    continue
                if is_active:
                    painter.setBrush(QBrush(QColor(255, 140, 0, 125)))
                    painter.setPen(QPen(QColor(230, 81, 0), 1.5))
                else:
                    painter.setBrush(QBrush(QColor(255, 235, 59, 105)))
                    painter.setPen(QPen(QColor(249, 168, 37), 1.0))
                painter.drawRect(h_rect)
            painter.restore()

        # スナップ吸着ガイド線
        if self._snap_guides:
            painter.save()
            snap_pen = QPen(QColor(216, 27, 96, 210), 1.2 / self.get_view_scale(), Qt.PenStyle.DashLine)
            painter.setPen(snap_pen)
            for gl in self._snap_guides:
                painter.drawLine(gl)
            painter.restore()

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

    def _current_default_font(self):
        f = QFont(self.current_font_family)
        f.setPointSizeF(max(4.0, self.current_font_size))
        f.setBold(self.current_font_bold)
        f.setItalic(self.current_font_italic)
        return f

    def _current_preview_brush(self, want_bg=True):
        if not want_bg:
            return QBrush(Qt.BrushStyle.NoBrush)
        c = QColor(self.current_brush_color)
        if self.current_fill_mode == 2 and c.alpha() == 255:
            c.setAlpha(95)
        return QBrush(c)

    def _apply_dialog_font_defaults(self, font, pen_width=None):
        self.current_font_family = font.family()
        if font.pointSizeF() > 0:
            self.current_font_size = font.pointSizeF()
        self.current_font_bold = font.bold()
        self.current_font_italic = font.italic()
        if pen_width is not None:
            self.pen_width = max(0.5, float(pen_width))
        main_win = self.parent()
        if hasattr(main_win, "_sync_toolbar_from_active_scene"):
            main_win._sync_toolbar_from_active_scene()

    @staticmethod
    def _apply_callout_state(item, state):
        item.setText(state["text"])
        item.setFont(state["font"])
        pen = QPen(item.pen())
        pen.setWidthF(max(0.5, float(state["pen_width"])))
        item.setPen(pen)
        if state.get("manual_box_size"):
            item.setManualBoxSize(True)
            c = item.box_rect().center()
            bw = max(60.0, float(state["box_width"]))
            bh = max(36.0, float(state["box_height"]))
            item.setBoxRect(QRectF(c.x() - bw * 0.5, c.y() - bh * 0.5, bw, bh))
        else:
            item.fit_box_to_text()

    def _screen_rect_for_scene_rect(self, scene_rect):
        """シーン座標矩形を現在のビュー上のグローバル画面座標QRectへ変換する"""
        if not self.views() or scene_rect is None:
            return None
        view = self.views()[0]
        vp = view.viewport()
        if vp is None:
            return None
        r = QRectF(scene_rect).normalized()
        pts = [
            vp.mapToGlobal(view.mapFromScene(r.topLeft())),
            vp.mapToGlobal(view.mapFromScene(r.topRight())),
            vp.mapToGlobal(view.mapFromScene(r.bottomLeft())),
            vp.mapToGlobal(view.mapFromScene(r.bottomRight())),
        ]
        min_x = min(p.x() for p in pts)
        max_x = max(p.x() for p in pts)
        min_y = min(p.y() for p in pts)
        max_y = max(p.y() for p in pts)
        return QRect(min_x, min_y, max(1, max_x - min_x), max(1, max_y - min_y))

    def _build_text_item(self, text, want_bg=False, *, font=None, pen_width=None):
        """現在のスタイル設定（または入力画面で調整した書式）からCustomTextItemを生成する共通ヘルパー"""
        use_font = QFont(font) if isinstance(font, QFont) else self._current_default_font()
        use_pw = float(pen_width) if pen_width is not None else self.pen_width

        if want_bg:
            brush = self._current_preview_brush(True)
            pen = QPen(self.current_pen_color)
            pen.setWidthF(max(0.5, use_pw))
            pen.setStyle(self.current_pen_style)
        else:
            brush = QBrush(Qt.BrushStyle.NoBrush)
            pen = QPen(Qt.PenStyle.NoPen)

        text_item = CustomTextItem(text)
        text_item.setFont(use_font)
        text_item.setDefaultTextColor(self.current_text_color)
        text_item.setBrush(brush)
        text_item.setPen(pen)
        text_item.setZValue(self.get_next_z_value())
        return text_item

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._suppress_context_menu_until = 0.0

        # 選択以外のツール中に右クリックしたら、進行中の操作を安全に取り消して選択ツールへ戻る
        if self.current_tool != "select" and event.button() == Qt.MouseButton.RightButton:
            self._cancel_transient_operations()
            self._suppress_context_menu_until = time.monotonic() + 0.35
            main_win = self.parent()
            if hasattr(main_win, "set_tool"):
                main_win.set_tool("select")
            else:
                self.current_tool = "select"
            event.accept()
            return

        # プレビュー中のテキスト配置確定（確定後も文字ツールに留まり連続配置可能）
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
                        mode="text",
                        initial_font=self._current_default_font(),
                        initial_text_color=self.current_text_color,
                        initial_pen_color=self.current_pen_color,
                        initial_pen_width=self.pen_width,
                        initial_pen_style=self.current_pen_style,
                        initial_brush=self._current_preview_brush(True),
                        anchor_rect=self._screen_rect_for_scene_rect(QRectF(click_pos.x() - 40.0, click_pos.y() - 25.0, 80.0, 50.0)),
                    )
                    if dlg.exec() == QDialog.DialogCode.Accepted and dlg.get_text():
                        text = dlg.get_text()
                        chosen_font = dlg.get_font()
                        want_bg = dlg.want_background()
                        chosen_pw = dlg.get_pen_width() if want_bg else None
                        self.remember_recent_text(text)
                        self._apply_dialog_font_defaults(chosen_font, pen_width=chosen_pw)
                        text_item = self._build_text_item(text, want_bg=want_bg, font=chosen_font, pen_width=chosen_pw)
                        text_item.setPos(click_pos)
                        self.addItem(text_item)
                        self.has_unsaved_changes = True
                        self.save_state()
                        self.clearSelection()
                        self.invalidate_handles()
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

        if self.current_tool == "pdf_text_select":
            if event.button() == Qt.MouseButton.LeftButton:
                p_idx, local_pos = self._pdf_page_pos_info(event.scenePos())
                if p_idx is None:
                    self.statusMessageRequested.emit("PDFファイルを開いているときに文字を選択できます（右クリックで選択に戻る）", 2600)
                    event.accept()
                    return
                chars = self._get_pdf_page_chars(p_idx)
                if not chars:
                    self.clear_pdf_text_selection()
                    self.statusMessageRequested.emit("このページには選択できる文字データがありません（スキャン画像の可能性があります）", 3000)
                    event.accept()
                    return
                c_idx = self._hit_pdf_char(p_idx, local_pos)
                if c_idx is not None:
                    now = time.monotonic()
                    dbl_win = max(0.25, QApplication.doubleClickInterval() / 1000.0)
                    dist_sq = (event.scenePos().x() - self._pdf_last_dbl_pos.x()) ** 2 + (event.scenePos().y() - self._pdf_last_dbl_pos.y()) ** 2
                    if (now - self._pdf_last_dbl_time) <= dbl_win and dist_sq <= 64.0:
                        target_lk = chars[c_idx][2]
                        lo = c_idx
                        while lo > 0 and chars[lo - 1][2] == target_lk:
                            lo -= 1
                        hi = c_idx
                        while hi + 1 < len(chars) and chars[hi + 1][2] == target_lk:
                            hi += 1
                        self._pdf_last_dbl_time = 0.0
                        self._pdf_sel_anchor = (p_idx, lo)
                        self._pdf_sel_end = (p_idx, hi)
                        self._pdf_sel_dragging = False
                        self._update_pdf_text_selection_visual()
                        self._emit_pdf_selection_state()
                    else:
                        self._pdf_sel_anchor = (p_idx, c_idx)
                        self._pdf_sel_end = (p_idx, c_idx)
                        self._pdf_sel_dragging = True
                        self._update_pdf_text_selection_visual()
                        self.pdfTextSelectionChanged.emit(False, QRectF())
            event.accept()
            return

        if self.current_tool == "eyedropper":
            if event.button() == Qt.MouseButton.LeftButton:
                color = self._sample_eyedropper_color(event.scenePos())
                if color is not None:
                    main_win = self.parent()
                    if hasattr(main_win, "apply_eyedropper_color"):
                        main_win.apply_eyedropper_color(color)
            event.accept()
            return

        if self.current_tool == "crop":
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
                elif self.current_line_type == "dimension":
                    self.temp_item = DimensionItem(QLineF(self.start_point, self.start_point), pen)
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
        w = max(1, int(round(sr.width())))
        h = max(1, int(round(sr.height())))
        if (
            self._eyedropper_image is not None
            and self._eyedropper_image.width() == w
            and self._eyedropper_image.height() == h
            and abs(self._eyedropper_origin.x() - sr.left()) < 1e-6
            and abs(self._eyedropper_origin.y() - sr.top()) < 1e-6
        ):
            return True
        self._eyedropper_last_px = None
        self._eyedropper_last_color = None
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
        snap_ok = self._ensure_eyedropper_snapshot(sr)
        if self._eyedropper_last_px == (px, py) and self._eyedropper_last_color is not None:
            return self._eyedropper_last_color

        if snap_ok:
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
        if self.current_tool == "pdf_text_select":
            p_idx, local_pos = self._pdf_page_pos_info(event.scenePos())
            if p_idx is not None:
                chars = self._get_pdf_page_chars(p_idx)
                c_idx = self._hit_pdf_char(p_idx, local_pos)
                if chars and c_idx is not None:
                    target_lk = chars[c_idx][2]
                    target_cls = self._pdf_char_script_class(chars[c_idx][0])
                    lo = c_idx
                    while lo > 0 and chars[lo - 1][2] == target_lk and self._pdf_char_script_class(chars[lo - 1][0]) == target_cls:
                        lo -= 1
                    hi = c_idx
                    while hi + 1 < len(chars) and chars[hi + 1][2] == target_lk and self._pdf_char_script_class(chars[hi + 1][0]) == target_cls:
                        hi += 1
                    self._pdf_sel_anchor = (p_idx, lo)
                    self._pdf_sel_end = (p_idx, hi)
                    self._pdf_sel_dragging = False
                    self._pdf_last_dbl_time = time.monotonic()
                    self._pdf_last_dbl_pos = QPointF(event.scenePos())
                    self._update_pdf_text_selection_visual()
                    self._emit_pdf_selection_state()
                    if self._pdf_sel_text:
                        self.statusMessageRequested.emit(
                            f"選択中: {len(self._pdf_sel_text)} 文字（Ctrl+C でコピー / トリプルクリックで1行選択 / 右クリックで選択に戻る）", 0
                        )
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

        if self.current_tool == "pdf_text_select":
            if self._pdf_sel_dragging and (event.buttons() & Qt.MouseButton.LeftButton):
                p_idx, local_pos = self._pdf_page_pos_info(event.scenePos())
                if p_idx is not None:
                    c_idx = self._hit_pdf_char(p_idx, local_pos)
                    if c_idx is not None and (p_idx, c_idx) != self._pdf_sel_end:
                        self._pdf_sel_end = (p_idx, c_idx)
                        self._update_pdf_text_selection_visual()
                        if self._pdf_sel_text:
                            self.statusMessageRequested.emit(
                                f"選択中: {len(self._pdf_sel_text)} 文字（Ctrl+C でコピー / 右クリックで選択に戻る）", 0
                            )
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
                    f"[左クリック: 色を保存（連続取得可） / 右クリック: 選択に戻る]",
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
                self._apply_snap_during_drag()
                self.invalidate_handles()
            return

        if self.start_point is not None and self.temp_item is not None:
            end_point = event.scenePos()
            shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

            if self.current_tool == "line":
                if self.current_line_type in ("line", "arrow", "double_arrow", "dimension"):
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

        if self.current_tool == "pdf_text_select":
            self._pdf_sel_dragging = False
            self._emit_pdf_selection_state()
            if self._pdf_sel_text:
                self.statusMessageRequested.emit(
                    f"選択中: {len(self._pdf_sel_text)} 文字（Ctrl+C でコピー / バーからマーカー・下線・目隠し・削除可）", 0
                )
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
            self.clear_snap_guides()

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
                init_br = finished_item.box_rect()
                dlg = QuickTextDialog(
                    self.parent(),
                    title="吹き出しテキスト入力",
                    prompt="吹き出しに表示するコメントを入力してください (Ctrl+Enterで確定):",
                    recent_texts=self.recent_texts,
                    show_bg_option=False,
                    mode="callout",
                    initial_font=finished_item.font(),
                    initial_text_color=finished_item.defaultTextColor(),
                    initial_pen_color=finished_item.pen().color(),
                    initial_pen_width=finished_item.pen().widthF(),
                    initial_pen_style=finished_item.pen().style(),
                    initial_brush=finished_item.brush(),
                    initial_box_size=(init_br.width(), init_br.height()),
                    initial_manual_box_size=False,
                    anchor_rect=self._screen_rect_for_scene_rect(finished_item.sceneBoundingRect()),
                )
                dlg.previewChanged.connect(lambda st, it=finished_item: self._apply_callout_state(it, st))
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    txt = dlg.get_text()
                    if txt:
                        state = dlg.get_preview_state()
                        self.remember_recent_text(txt)
                        self._apply_callout_state(finished_item, state)
                        self._apply_dialog_font_defaults(state["font"], pen_width=state["pen_width"])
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
            if self.current_tool == "pdf_text_select" and self.has_pdf_text_selection():
                main_win = self.parent()
                if hasattr(main_win, "delete_pdf_text_selection_annotations"):
                    main_win.delete_pdf_text_selection_annotations()
                else:
                    self.delete_pdf_text_annotations_in_selection()
            else:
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
        if self._suppress_context_menu_until > 0.0:
            now = time.monotonic()
            suppressed = now <= self._suppress_context_menu_until
            self._suppress_context_menu_until = 0.0
            if suppressed:
                event.accept()
                return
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

        self.show_annotation_context_menu(event.screenPos(), target_item=target_item, scene_pos=pos)

    def show_annotation_context_menu(self, screen_pos, target_item=None, scene_pos=None):
        """右クリックメニュー（最前面/整列/書式/図形固有操作/グループ/削除等）を表示する共通メソッド"""
        pos = QPointF(scene_pos) if scene_pos is not None else self.sceneRect().center()
        selected = [
            it for it in self.selectedItems()
            if it != self.bg_item and not isinstance(it, MarginHandleItem)
        ]
        if target_item is None and selected:
            target_item = selected[-1]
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

        group_act = None
        ungroup_act = None
        if len(selected) >= 2:
            menu.addSeparator()
            group_act = menu.addAction("🔗 グループ化 (Ctrl+Shift+G)")
        if any(it.data(1) for it in selected):
            if len(selected) < 2:
                menu.addSeparator()
            ungroup_act = menu.addAction("🔓 グループ解除 (Ctrl+Alt+G)")

        menu.addSeparator()
        delete_action = menu.addAction("🗑️ 削除 (Del)")
        delete_action.setEnabled(has_target)

        action = menu.exec(screen_pos)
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
        elif group_act and action == group_act:
            self.group_selected_items()
        elif ungroup_act and action == ungroup_act:
            self.ungroup_selected_items()
        elif action == delete_action:
            self.delete_selected_items()

    def group_selected_items(self):
        """選択中の2個以上の注釈をグループ化する（連動して選択・移動可能）"""
        selected = [
            it for it in self.selectedItems()
            if it is not self.bg_item and not isinstance(it, MarginHandleItem)
        ]
        if len(selected) < 2:
            self.statusMessageRequested.emit("グループ化には2個以上の注釈を選択してください", 2500)
            return False
        gid = f"grp_{uuid.uuid4().hex[:10]}"
        for it in selected:
            it.setData(1, gid)
        self.has_unsaved_changes = True
        self.save_state()
        self.statusMessageRequested.emit(f"{len(selected)} 個の注釈をグループ化しました", 2000)
        return True

    def ungroup_selected_items(self):
        """選択中の注釈からグループを解除する"""
        selected = [
            it for it in self.selectedItems()
            if it is not self.bg_item and not isinstance(it, MarginHandleItem) and it.data(1)
        ]
        if not selected:
            return False
        for it in selected:
            it.setData(1, None)
        self.has_unsaved_changes = True
        self.save_state()
        self.statusMessageRequested.emit("グループを解除しました", 2000)
        return True

    def edit_dimension_label(self, item):
        if isinstance(item, DimensionItem):
            txt, ok = QInputDialog.getText(
                self.parent(),
                "寸法ラベルの編集",
                "表示する文字列を入力してください（空欄にすると自動計測値へ戻ります）:",
                QLineEdit.EchoMode.Normal,
                item.custom_label(),
            )
            if ok:
                item.setCustomLabel(txt.strip())
                self.has_unsaved_changes = True
                self.save_state()
                self.invalidate_handles()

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
        targets = list(self.selectedItems())
        pending = self.pending_text_item
        if pending is not None and pending.scene() is self and pending not in targets:
            targets.append(pending)
        changed = False
        for item in targets:
            if (
                isinstance(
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
                )
                or (isinstance(item, CustomTextItem) and item.pen().style() != Qt.PenStyle.NoPen)
            ) and item.pen().style() != pen_style:
                pen = QPen(item.pen())
                pen.setStyle(pen_style)
                item.setPen(pen)
                if item is not pending:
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
        group_remap = {}
        prev_blocked = self.signalsBlocked()
        self.blockSignals(True)
        try:
            self.clearSelection()
            for idx_p, data in enumerate(items):
                new_item = self._create_item_from_dict(data)
                if new_item is not None:
                    old_gid = data.get("group_id")
                    if old_gid:
                        if old_gid not in group_remap:
                            group_remap[old_gid] = f"grp_{uuid.uuid4().hex[:10]}"
                        new_item.setData(1, group_remap[old_gid])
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
            main_win = self.parent()
            if hasattr(main_win, "_commit_pending_property_state"):
                main_win._commit_pending_property_state()
            orig_text = item.toPlainText()
            orig_font = QFont(item.font())
            orig_pen = QPen(item.pen())
            orig_brush = QBrush(item.brush())
            has_border = orig_pen.style() != Qt.PenStyle.NoPen

            dlg = QuickTextDialog(
                main_win,
                title="テキストの編集",
                prompt="文字やサイズを変更してください (Ctrl+Enterで確定):",
                initial_text=orig_text,
                recent_texts=self.recent_texts,
                show_bg_option=False,
                mode="text",
                initial_font=orig_font,
                initial_text_color=item.defaultTextColor(),
                initial_pen_color=orig_pen.color() if has_border else self.current_pen_color,
                initial_pen_width=orig_pen.widthF() if has_border else self.pen_width,
                initial_pen_style=orig_pen.style() if has_border else Qt.PenStyle.NoPen,
                initial_brush=orig_brush,
                show_border_width=has_border,
                anchor_rect=self._screen_rect_for_scene_rect(item.sceneBoundingRect()),
            )

            def _preview_text(st):
                item.setPlainText(st["text"])
                item.setFont(st["font"])
                if has_border:
                    np = QPen(orig_pen)
                    np.setWidthF(max(0.5, float(st["pen_width"])))
                    item.setPen(np)
                self.invalidate_handles()

            dlg.previewChanged.connect(_preview_text)
            accepted = (dlg.exec() == QDialog.DialogCode.Accepted)
            if accepted and dlg.get_text():
                st = dlg.get_preview_state()
                _preview_text(st)
                changed = (
                    st["text"] != orig_text
                    or st["font"] != orig_font
                    or (has_border and abs(item.pen().widthF() - orig_pen.widthF()) > 1e-6)
                )
                if changed:
                    self.remember_recent_text(st["text"])
                    self._apply_dialog_font_defaults(st["font"], pen_width=st["pen_width"] if has_border else None)
                    self.has_unsaved_changes = True
                    self.save_state()
                    self.invalidate_handles()
                return
            item.setPlainText(orig_text)
            item.setFont(orig_font)
            item.setPen(orig_pen)
            item.setBrush(orig_brush)
            self.invalidate_handles()

    def edit_callout_item(self, item):
        if isinstance(item, CalloutItem):
            main_win = self.parent()
            if hasattr(main_win, "_commit_pending_property_state"):
                main_win._commit_pending_property_state()
            orig_text = item.text()
            orig_font = QFont(item.font())
            orig_pen = QPen(item.pen())
            orig_box = QRectF(item.box_rect())
            orig_manual = item.is_manual_box_size()

            dlg = QuickTextDialog(
                main_win,
                title="吹き出しの文字・サイズを編集",
                prompt="コメントや文字サイズ・枠サイズを変更してください (Ctrl+Enterで確定):",
                initial_text=orig_text,
                recent_texts=self.recent_texts,
                show_bg_option=False,
                mode="callout",
                initial_font=orig_font,
                initial_text_color=item.defaultTextColor(),
                initial_pen_color=orig_pen.color(),
                initial_pen_width=orig_pen.widthF(),
                initial_pen_style=orig_pen.style(),
                initial_brush=item.brush(),
                initial_box_size=(orig_box.width(), orig_box.height()),
                initial_manual_box_size=orig_manual,
                anchor_rect=self._screen_rect_for_scene_rect(item.sceneBoundingRect()),
            )

            def _preview_callout(st):
                self._apply_callout_state(item, st)
                self.invalidate_handles()

            dlg.previewChanged.connect(_preview_callout)
            accepted = (dlg.exec() == QDialog.DialogCode.Accepted)
            if accepted and dlg.get_text():
                st = dlg.get_preview_state()
                _preview_callout(st)
                changed = (
                    st["text"] != orig_text
                    or st["font"] != orig_font
                    or abs(item.pen().widthF() - orig_pen.widthF()) > 1e-6
                    or item.is_manual_box_size() != orig_manual
                    or abs(item.box_rect().width() - orig_box.width()) > 0.5
                    or abs(item.box_rect().height() - orig_box.height()) > 0.5
                )
                if changed:
                    self.remember_recent_text(st["text"])
                    self._apply_dialog_font_defaults(st["font"], pen_width=st["pen_width"])
                    self.has_unsaved_changes = True
                    self.save_state()
                    self.invalidate_handles()
                return
            item.setText(orig_text)
            item.setFont(orig_font)
            item.setPen(orig_pen)
            item.setManualBoxSize(orig_manual)
            item.setBoxRect(orig_box)
            self.invalidate_handles()

    def edit_callout_font(self, item):
        if isinstance(item, CalloutItem):
            font, ok = QFontDialog.getFont(item.font(), self.parent(), "フォントと書式を選択")
            if ok:
                main_win = self.parent()
                if hasattr(main_win, "_commit_pending_property_state"):
                    main_win._commit_pending_property_state()
                item.setFont(font)
                if not item.is_manual_box_size():
                    item.fit_box_to_text()
                self.current_font_family = font.family()
                if font.pointSizeF() > 0:
                    self.current_font_size = font.pointSizeF()
                self.current_font_bold = font.bold()
                self.current_font_italic = font.italic()
                if hasattr(main_win, "_sync_toolbar_from_active_scene"):
                    main_win._sync_toolbar_from_active_scene()
                self.has_unsaved_changes = True
                self.save_state()
                self.invalidate_handles()

    def edit_text_font(self, item):
        if isinstance(item, CustomTextItem):
            font, ok = QFontDialog.getFont(item.font(), self.parent(), "フォントと書式を選択")
            if ok:
                main_win = self.parent()
                if hasattr(main_win, "_commit_pending_property_state"):
                    main_win._commit_pending_property_state()
                item.setFont(font)
                self.current_font_family = font.family()
                if font.pointSizeF() > 0:
                    self.current_font_size = font.pointSizeF()
                self.current_font_bold = font.bold()
                self.current_font_italic = font.italic()
                if hasattr(main_win, "_sync_toolbar_from_active_scene"):
                    main_win._sync_toolbar_from_active_scene()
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

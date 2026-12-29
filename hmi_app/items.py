"""描画・注釈グラフィックアイテム群"""

import math
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF
from PyQt6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem, QGraphicsLineItem, QGraphicsPathItem, QGraphicsPolygonItem, QGraphicsRectItem, QGraphicsSimpleTextItem, QGraphicsTextItem
from hmi_app.constants import DEFAULT_FONT_FAMILY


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
        self.prepareGeometryChange()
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
        self._bg_brush = QBrush(brush)
        self.update()

    def pen(self):
        return self._border_pen

    def setPen(self, pen):
        self.prepareGeometryChange()
        self._border_pen = QPen(pen)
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


class DimensionItem(CustomLineItem):
    """2点間の距離（px または基準縮尺換算の実寸 mm/cm/m）を寸法線＋ラベルで表示する計測アイテム"""

    def __init__(self, line, pen, custom_label=""):
        self._custom_label = str(custom_label or "")
        super().__init__(line, pen)

    def custom_label(self):
        return self._custom_label

    def setCustomLabel(self, text):
        self.prepareGeometryChange()
        self._custom_label = str(text or "")
        self.update()

    def display_text(self):
        if self._custom_label:
            return self._custom_label
        px_len = self.line().length()
        sc = self.scene()
        scale = float(getattr(sc, "dimension_scale", 1.0)) if sc is not None else 1.0
        unit = str(getattr(sc, "dimension_unit", "px")) if sc is not None else "px"
        val = px_len * scale
        if unit == "px":
            return f"{round(val)} px"
        return f"{val:.1f} {unit}"

    def _geometry_metrics(self):
        line = self.line()
        dx = line.p2().x() - line.p1().x()
        dy = line.p2().y() - line.p1().y()
        length = math.hypot(dx, dy)
        if length < 1e-4:
            return None
        ux, uy = dx / length, dy / length
        nx, ny = -uy, ux
        return ux, uy, nx, ny, length

    def boundingRect(self):
        extra = max(36.0, self.pen().widthF() * 4.0 + 28.0)
        return super().boundingRect().adjusted(-extra, -extra, extra, extra)

    def paint(self, painter, option, widget=None):
        metrics = self._geometry_metrics()
        if metrics is None:
            return
        ux, uy, nx, ny, _ = metrics
        line = self.line()
        p1, p2 = line.p1(), line.p2()
        pen = QPen(self.pen())
        tick = max(8.0, pen.widthF() * 3.0)
        arrow_len = max(9.0, pen.widthF() * 3.2)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # 本体線
        painter.setPen(pen)
        painter.drawLine(line)

        # 両端の垂直目盛線・矢尻（実線）
        solid = QPen(pen)
        solid.setStyle(Qt.PenStyle.SolidLine)
        painter.setPen(solid)
        painter.drawLine(QPointF(p1.x() - nx * tick, p1.y() - ny * tick), QPointF(p1.x() + nx * tick, p1.y() + ny * tick))
        painter.drawLine(QPointF(p2.x() - nx * tick, p2.y() - ny * tick), QPointF(p2.x() + nx * tick, p2.y() + ny * tick))

        hw = arrow_len * 0.42
        painter.drawPolyline(QPolygonF([
            QPointF(p1.x() + ux * arrow_len + nx * hw, p1.y() + uy * arrow_len + ny * hw),
            p1,
            QPointF(p1.x() + ux * arrow_len - nx * hw, p1.y() + uy * arrow_len - ny * hw),
        ]))
        painter.drawPolyline(QPolygonF([
            QPointF(p2.x() - ux * arrow_len + nx * hw, p2.y() - uy * arrow_len + ny * hw),
            p2,
            QPointF(p2.x() - ux * arrow_len - nx * hw, p2.y() - uy * arrow_len - ny * hw),
        ]))

        # 中央ラベル
        label = self.display_text()
        font = QFont(DEFAULT_FONT_FAMILY)
        font.setBold(True)
        font.setPixelSize(max(11, int(round(12 + pen.widthF() * 0.8))))
        fm = QFontMetricsF(font)
        tw = fm.horizontalAdvance(label) + 10.0
        th = fm.height() + 4.0
        mid = QPointF((p1.x() + p2.x()) * 0.5, (p1.y() + p2.y()) * 0.5)
        box = QRectF(mid.x() - tw * 0.5, mid.y() - th * 0.5, tw, th)
        painter.setBrush(QBrush(QColor(255, 255, 255, 238)))
        painter.setPen(QPen(pen.color(), 1.2))
        painter.drawRoundedRect(box, 3.0, 3.0)
        painter.setFont(font)
        painter.setPen(QPen(pen.color()))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)

        if self.isSelected():
            painter.setPen(QPen(QColor(0, 95, 184), 0, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(line)
        painter.restore()

    def mouseDoubleClickEvent(self, event):
        sc = self.scene()
        if sc and hasattr(sc, "edit_dimension_label") and sc.current_tool == "select":
            sc.edit_dimension_label(self)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

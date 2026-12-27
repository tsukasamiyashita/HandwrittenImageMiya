"""ズーム・スクロール・D&D対応ビュー"""

import math
import os
import time
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QGraphicsView
from hmi_app.constants import SUPPORTED_OPEN_EXTS


class CustomGraphicsView(QGraphicsView):
    """拡大縮小、横スクロール、パン移動、ドラッグ＆ドロップに対応したカスタムQGraphicsView"""
    zoomChanged = pyqtSignal(float)
    fileDropped = pyqtSignal(str, bool)  # (path, insert_as_annotation)
    filesDropped = pyqtSignal(list, bool)  # (paths, insert_as_annotation)
    pageWheelRequested = pyqtSignal(int)  # (-1: 前ページ, +1: 次ページ)

    MIN_ZOOM = 0.05
    MAX_ZOOM = 20.0

    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setRubberBandSelectionMode(Qt.ItemSelectionMode.IntersectsItemShape)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

        self._panning = False
        self._space_pressed = False
        self._pan_start_pos = None
        self._saved_drag_mode = QGraphicsView.DragMode.NoDrag
        self._saved_cursor = Qt.CursorShape.ArrowCursor
        self._wheel_nav_mode = "none"  # none / edge / alt / always
        self._has_multi_pages = False
        self._last_page_wheel_time = 0.0

    def set_page_wheel_config(self, mode, has_multi_pages):
        self._wheel_nav_mode = mode if mode in ("none", "continuous", "edge", "alt", "always") else "none"
        self._has_multi_pages = bool(has_multi_pages)

    def current_zoom(self):
        t = self.transform()
        return max(1e-6, math.hypot(t.m11(), t.m12()))

    def zoom_by(self, factor):
        cur = self.current_zoom()
        target = max(self.MIN_ZOOM, min(self.MAX_ZOOM, cur * factor))
        actual = target / cur
        if abs(actual - 1.0) > 1e-6:
            self.scale(actual, actual)
            self.zoomChanged.emit(self.current_zoom())

    def reset_zoom(self):
        self.resetTransform()
        self.zoomChanged.emit(self.current_zoom())

    def fit_scene_in_view(self):
        if self.scene() and not self.scene().sceneRect().isEmpty():
            self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self.zoomChanged.emit(self.current_zoom())

    def wheelEvent(self, event):
        modifiers = event.modifiers()

        # Ctrl + 上下スクロール = カーソル中心で拡大・縮小
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            angle = event.angleDelta().y()
            if angle != 0:
                factor = 1.25 if angle > 0 else 0.8
                self.zoom_by(factor)
            event.accept()

        # Shift + 上下スクロール = 横スクロール
        elif modifiers & Qt.KeyboardModifier.ShiftModifier:
            angle = event.angleDelta().y()
            h_bar = self.horizontalScrollBar()
            if h_bar:
                h_bar.setValue(h_bar.value() - angle)
            event.accept()

        # Alt + ホイール、または常時ホイールモードでのページ移動
        elif self._has_multi_pages and (
            (self._wheel_nav_mode == "alt" and (modifiers & Qt.KeyboardModifier.AltModifier))
            or self._wheel_nav_mode == "always"
        ):
            angle = event.angleDelta().y()
            if angle != 0:
                now = time.monotonic()
                if now - self._last_page_wheel_time >= 0.18:
                    self._last_page_wheel_time = now
                    self.pageWheelRequested.emit(-1 if angle > 0 else 1)
            event.accept()

        # スクロール端到達時のホイールで自動ページ移動
        elif self._has_multi_pages and self._wheel_nav_mode == "edge":
            angle = event.angleDelta().y()
            v_bar = self.verticalScrollBar()
            at_top = (v_bar is None) or (v_bar.maximum() <= v_bar.minimum()) or (v_bar.value() <= v_bar.minimum())
            at_bottom = (v_bar is None) or (v_bar.maximum() <= v_bar.minimum()) or (v_bar.value() >= v_bar.maximum())
            if angle > 0 and at_top:
                now = time.monotonic()
                if now - self._last_page_wheel_time >= 0.22:
                    self._last_page_wheel_time = now
                    self.pageWheelRequested.emit(-1)
                event.accept()
            elif angle < 0 and at_bottom:
                now = time.monotonic()
                if now - self._last_page_wheel_time >= 0.22:
                    self._last_page_wheel_time = now
                    self.pageWheelRequested.emit(1)
                event.accept()
            else:
                super().wheelEvent(event)

        else:
            super().wheelEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat() and not self._space_pressed:
            self._space_pressed = True
            self._saved_cursor = self.viewport().cursor().shape()
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat() and self._space_pressed:
            self._space_pressed = False
            if not self._panning:
                self.viewport().setCursor(self._saved_cursor)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        if self._space_pressed or self._panning:
            self._space_pressed = False
            self._panning = False
            self._pan_start_pos = None
            self.setDragMode(self._saved_drag_mode)
            self.viewport().setCursor(self._saved_cursor)
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        # 中ボタンまたは Space + 左ボタンでパン移動
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_pressed
        ):
            self._panning = True
            self._pan_start_pos = event.position()
            self._saved_drag_mode = self.dragMode()
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._panning and self._pan_start_pos is not None:
            delta = event.position() - self._pan_start_pos
            self._pan_start_pos = event.position()
            h_bar = self.horizontalScrollBar()
            v_bar = self.verticalScrollBar()
            if h_bar:
                h_bar.setValue(int(h_bar.value() - delta.x()))
            if v_bar:
                v_bar.setValue(int(v_bar.value() - delta.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._panning and (
            event.button() == Qt.MouseButton.MiddleButton
            or event.button() == Qt.MouseButton.LeftButton
        ):
            self._panning = False
            self._pan_start_pos = None
            self.setDragMode(self._saved_drag_mode)
            if self._space_pressed:
                self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.viewport().setCursor(self._saved_cursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    ext = os.path.splitext(url.toLocalFile())[1].lower()
                    if ext in SUPPORTED_OPEN_EXTS:
                        event.acceptProposedAction()
                        return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            insert_mode = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            matched_paths = []
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    path = url.toLocalFile()
                    ext = os.path.splitext(path)[1].lower()
                    if ext in SUPPORTED_OPEN_EXTS:
                        matched_paths.append(path)
            if matched_paths:
                self.filesDropped.emit(matched_paths, insert_mode)
                event.acceptProposedAction()
                return
        super().dropEvent(event)

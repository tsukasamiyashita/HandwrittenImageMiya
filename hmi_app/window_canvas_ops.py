"""ツール切替・色/プロパティ調整・画像挿入・変形・画面撮影・コピー機能"""

import math
import os
from PyQt6.QtCore import QLineF, QPoint, QPointF, QRect, QRectF, QTimer, Qt
from PyQt6.QtGui import QBrush, QColor, QCursor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PyQt6.QtWidgets import QAbstractSpinBox, QApplication, QDialog, QFileDialog, QFontDialog, QGraphicsScene, QInputDialog, QLineEdit, QMessageBox, QTextEdit
from hmi_app.color_picker import (
    MAX_EYEDROPPER_COLORS,
    MAX_RECENT_COLORS,
    ColorPopupMenu,
    SimpleColorDialog,
    create_role_color_icon,
    pick_color_simple,
)
from hmi_app.constants import FILE_DIALOG_IMAGE_PDF_FILTER, LINE_TYPES, SHAPE_TYPES
from hmi_app.helpers import _get_pymupdf, _is_qt_alive, create_blur_pixmap, create_mosaic_pixmap, create_progress_dialog, render_pdf_page_to_pixmap
from hmi_app.image_io import load_qimage_any
from hmi_app.serializer import color_to_hex
from hmi_app.theme import apply_scaled_stylesheet
from hmi_app.items import ArrowItem, CalloutItem, CurvedArrowItem, CustomEllipseItem, CustomLineItem, CustomPathItem, CustomPixmapItem, CustomPolygonItem, CustomRectItem, CustomTextItem, DimensionItem, LabelStampItem, MagnifierItem, MarginHandleItem, NumberStampItem, SpotlightItem
from hmi_app.view import CustomGraphicsView
from hmi_app.dialogs import CanvasFrameDialog, QuickTextDialog, ScreenCaptureOverlay, StitchImageDialog
from hmi_app.scene import AnnotationScene
from hmi_app.v31_enhance import DimensionScaleDialog, DocumentEnhanceDialog, auto_crop_document_margins_rect, enhance_document_qimage
from hmi_app.v31_pdf_extras import SensitiveInfoDialog
from hmi_app.v31_stamps import DateStampDialog, SavedStampsDialog, WatermarkDialog, render_watermark_pixmap
from hmi_app.v31_styles import MyStylesDialog, apply_style_dict_to_items, extract_style_from_item, extract_style_from_scene


class CanvasOpsMixin:
    """ツール切替・色/プロパティ調整・画像挿入・変形・画面撮影・コピー機能"""

    def _active_undo(self):
        if self.scene is not None:
            self._commit_pending_property_state()
            self.scene.undo()
    def _active_redo(self):
        if self.scene is not None:
            self._commit_pending_property_state()
            self.scene.redo()
    def _property_target_items(self):
        """選択中アイテムに加え、配置待ちテキスト(pending_text_item)を (item, is_pending) で返す"""
        pending = self.scene.pending_text_item if self.scene is not None else None
        targets = []
        seen = set()
        if self.scene is not None:
            for item in self.scene.selectedItems():
                targets.append((item, item is pending))
                seen.add(id(item))
        if pending is not None and pending.scene() is self.scene and id(pending) not in seen:
            targets.append((pending, True))
        return targets
    def _select_line_combo_type(self, line_type):
        if line_type in LINE_TYPES:
            idx = LINE_TYPES.index(line_type)
            self.line_combo.blockSignals(True)
            self.line_combo.setCurrentIndex(idx)
            self.line_combo.blockSignals(False)
            self.scene.current_line_type = line_type
            self.set_tool("line")
    def _select_shape_combo_type(self, shape_type):
        if shape_type in SHAPE_TYPES:
            idx = SHAPE_TYPES.index(shape_type)
            self.shape_combo.blockSignals(True)
            self.shape_combo.setCurrentIndex(idx)
            self.shape_combo.blockSignals(False)
            self.scene.current_shape_type = shape_type
            self.set_tool("shape")
    @staticmethod
    def _set_numeric_combo_text(combo, value):
        """数値コンボボックスを末尾スクロールや不要な.0なしで読みやすく更新する"""
        try:
            num = float(value)
        except (TypeError, ValueError):
            return
        if not math.isfinite(num):
            return
        txt = f"{round(num, 1):g}"
        prev = combo.signalsBlocked()
        combo.blockSignals(True)
        try:
            combo.setCurrentText(txt)
            le = combo.lineEdit()
            if le is not None:
                le.setCursorPosition(0)
        finally:
            combo.blockSignals(prev)
    def _step_pen_width(self, delta):
        steps = [0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0, 30.0, 50.0]
        cur = self.scene.pen_width
        nearest = min(range(len(steps)), key=lambda i: abs(steps[i] - cur))
        nxt = max(0, min(len(steps) - 1, nearest + delta))
        new_val = steps[nxt]
        self._set_numeric_combo_text(self.width_combo, new_val)
        self.change_pen_width(new_val)
        self._commit_pending_property_state()
        self.show_toast(f"線の太さ: {new_val:g} px", 1000)
    def step_pen_width_delta(self, direction):
        """太さの上下トグル操作（長押し対応）で選択注釈と既定値をリアルタイム増減する"""
        if self.scene is None or direction == 0:
            return
        try:
            cur = float(self.scene.pen_width)
        except (TypeError, ValueError):
            cur = 5.0
        if not math.isfinite(cur):
            cur = 5.0
        cur = max(0.1, min(200.0, cur))
        if direction > 0:
            step = 0.5 if cur < 2.0 else (1.0 if cur < 20.0 else (2.0 if cur < 50.0 else 5.0))
            new_val = min(200.0, round(cur + step, 1))
        else:
            step = 0.1 if cur <= 0.5 else (0.5 if cur <= 2.0 else (1.0 if cur <= 20.0 else (2.0 if cur <= 50.0 else 5.0)))
            new_val = max(0.1, round(cur - step, 1))
        if abs(new_val - cur) < 1e-6:
            return
        self._set_numeric_combo_text(self.width_combo, new_val)
        self.change_pen_width(new_val)
    def step_font_size_delta(self, direction):
        """文字サイズの上下トグル操作（長押し対応）で選択注釈と既定値をリアルタイム増減する"""
        if self.scene is None or direction == 0:
            return
        try:
            cur = float(self.scene.current_font_size)
        except (TypeError, ValueError):
            cur = 24.0
        if not math.isfinite(cur):
            cur = 24.0
        cur = max(1.0, min(500.0, cur))
        if direction > 0:
            step = 1.0 if cur < 20.0 else (2.0 if cur < 60.0 else (4.0 if cur < 120.0 else 10.0))
            new_val = min(500.0, round(cur + step, 1))
        else:
            step = 1.0 if cur <= 20.0 else (2.0 if cur <= 60.0 else (4.0 if cur <= 120.0 else 10.0))
            new_val = max(1.0, round(cur - step, 1))
        if abs(new_val - cur) < 1e-6:
            return
        self._set_numeric_combo_text(self.font_size_combo, new_val)
        self.change_font_size(new_val)
    def _on_system_clipboard_changed(self):
        self._clipboard_source = "system"
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData() if clipboard is not None else None
        self._has_system_clipboard_image = bool(mime and mime.hasImage())
        if hasattr(self, "paste_action"):
            self.update_ui_state()
    def mark_clipboard_source_scene(self):
        self._clipboard_source = "scene"
        if hasattr(self, "paste_action"):
            self.update_ui_state()
    def _update_context_toolbar(self):
        """色・背景・透過・太さ・サイズを常時表示しつつ、現在のツールや選択注釈に合う項目を分かりやすく強調する"""
        if self._is_closing or not hasattr(self, "_ctx_actions") or not _is_qt_alive(self.scene):
            return
        tool = self.scene.current_tool
        relevant = set()
        hint_text = "色・背景・塗り・太さ・サイズはいつでも変更できます"
        pen_label = "線・枠の色"
        brush_label = "背景・塗色"
        pen_icon_role = "pen"

        if tool == "line":
            relevant = {"pen_color", "width_lbl", "width_combo"}
            pen_label = "線の色"
        elif tool == "shape":
            st = self.scene.current_shape_type
            if st in ("mosaic", "blur"):
                hint_text = "ドラッグで範囲を指定"
            elif st in ("stamp", "label_stamp"):
                pen_label = "スタンプ色"
                pen_icon_role = "brush"
                relevant = {"pen_color", "text_color"}
            elif st in ("spotlight", "magnifier"):
                pen_label = "枠の色"
                relevant = {"pen_color", "width_lbl", "width_combo"}
            else:
                pen_label = "枠の色"
                brush_label = "塗りの色"
                relevant = {"pen_color", "width_lbl", "width_combo", "brush_color", "fill_lbl", "fill_combo"}
        elif tool == "text":
            brush_label = "背景の色"
            relevant = {"text_color", "size_lbl", "size_combo", "brush_color", "fill_lbl", "fill_combo"}
            pending = self.scene.pending_text_item
            if pending is not None:
                if pending.pen().style() != Qt.PenStyle.NoPen:
                    pen_label = "枠の色"
                    relevant |= {"pen_color", "width_lbl", "width_combo"}
            elif self.scene.use_fill:
                pen_label = "枠の色"
                relevant |= {"pen_color", "width_lbl", "width_combo"}
        elif tool == "callout":
            pen_label = "枠の色"
            brush_label = "背景の色"
            relevant = {"text_color", "size_lbl", "size_combo", "pen_color", "brush_color", "fill_lbl", "fill_combo"}
        elif tool == "margin":
            brush_label = "余白の色"
            relevant = {"brush_color", "fill_lbl", "fill_combo"}
        elif tool == "eraser":
            relevant = {"width_lbl", "width_combo"}
            hint_text = "ドラッグで触れた注釈を消去"
        elif tool == "pdf_text_select":
            hint_text = "PDF上の文字をドラッグ選択して Ctrl+C でコピー"
        elif tool == "crop":
            hint_text = "残したい範囲をドラッグして選択"
        elif tool == "eyedropper":
            hint_text = "左: 線/枠色 ・ 右: 背景/塗色"
        else:
            sel_items = [
                it for it in self.scene.selectedItems()
                if it != self.scene.bg_item and not isinstance(it, MarginHandleItem)
            ]
            for it in sel_items:
                if isinstance(it, (CustomLineItem, ArrowItem, CurvedArrowItem)):
                    if "pen_color" not in relevant:
                        pen_label = "線の色"
                    relevant |= {"pen_color", "width_lbl", "width_combo"}
                elif isinstance(it, (SpotlightItem, MagnifierItem)):
                    pen_label = "枠の色"
                    relevant |= {"pen_color", "width_lbl", "width_combo"}
                elif isinstance(it, (CustomRectItem, CustomEllipseItem, CustomPolygonItem, CustomPathItem)):
                    pen_label = "枠の色"
                    brush_label = "塗りの色"
                    relevant |= {"pen_color", "width_lbl", "width_combo", "brush_color", "fill_lbl", "fill_combo"}
                elif isinstance(it, CalloutItem):
                    pen_label = "枠の色"
                    brush_label = "背景の色"
                    relevant |= {"text_color", "size_lbl", "size_combo", "pen_color", "brush_color", "fill_lbl", "fill_combo"}
                elif isinstance(it, CustomTextItem):
                    brush_label = "背景の色"
                    relevant |= {"text_color", "size_lbl", "size_combo", "brush_color", "fill_lbl", "fill_combo"}
                    if it.pen().style() != Qt.PenStyle.NoPen:
                        pen_label = "枠の色"
                        relevant |= {"pen_color", "width_lbl", "width_combo"}
                elif isinstance(it, (NumberStampItem, LabelStampItem)):
                    if "pen_color" not in relevant:
                        pen_label = "スタンプ色"
                        pen_icon_role = "brush"
                    relevant |= {"pen_color", "text_color"}

        btn_normal = getattr(self, "_color_btn_style_normal", "")
        btn_active = getattr(self, "_color_btn_style_active", "")
        lbl_normal = getattr(self, "_style_lbl_normal", "")
        lbl_active = getattr(self, "_style_lbl_active", "")

        pen_btn = getattr(self, "_ctx_pen_btn", None)
        if _is_qt_alive(pen_btn):
            pen_btn.setText(pen_label)
            pen_btn.setProperty("color_role_base_tip", f"{pen_label}を変更")
            pen_btn.setProperty("color_icon_role", pen_icon_role)
            if btn_normal and btn_active:
                apply_scaled_stylesheet(pen_btn, btn_active if "pen_color" in relevant else btn_normal)

        text_btn = getattr(self, "_ctx_text_btn", None)
        if _is_qt_alive(text_btn) and btn_normal and btn_active:
            apply_scaled_stylesheet(text_btn, btn_active if "text_color" in relevant else btn_normal)

        brush_btn = getattr(self, "_ctx_brush_btn", None)
        if _is_qt_alive(brush_btn):
            brush_btn.setText(brush_label)
            brush_btn.setProperty("color_role_base_tip", f"{brush_label}を変更")
            if btn_normal and btn_active:
                apply_scaled_stylesheet(brush_btn, btn_active if "brush_color" in relevant else btn_normal)

        for lbl_attr, key in (
            ("_ctx_fill_lbl", "fill_lbl"),
            ("_ctx_width_lbl", "width_lbl"),
            ("_ctx_size_lbl", "size_lbl"),
        ):
            lbl = getattr(self, lbl_attr, None)
            if _is_qt_alive(lbl) and lbl_normal and lbl_active:
                apply_scaled_stylesheet(lbl, lbl_active if key in relevant else lbl_normal)

        hint_lbl = getattr(self, "_ctx_hint_lbl", None)
        if _is_qt_alive(hint_lbl):
            hint_lbl.setText(hint_text)

        for act in self._ctx_actions.values():
            if _is_qt_alive(act) and not act.isVisible():
                act.setVisible(True)
        self.update_color_icons()

    def _show_color_popup(self, role_key, anchor_btn):
        """色ボタン真下にワンクリック16色＋最近/お気に入り＋詳細画面ポップアップを開く"""
        if self.scene is None or not _is_qt_alive(anchor_btn):
            return
        cur_map = {
            "pen": (self.scene.current_pen_color, self._ctx_pen_btn.text() if _is_qt_alive(getattr(self, "_ctx_pen_btn", None)) else "線・枠の色"),
            "text": (self.scene.current_text_color, "文字の色"),
            "brush": (self.scene.current_brush_color, self._ctx_brush_btn.text() if _is_qt_alive(getattr(self, "_ctx_brush_btn", None)) else "塗りの色"),
        }
        cur_col, target_label = cur_map.get(role_key, cur_map["pen"])
        role_defs = [
            ("pen", "線・枠色", self.scene.current_pen_color),
            ("text", "文字色", self.scene.current_text_color),
            ("brush", "塗色", self.scene.current_brush_color),
        ]
        other_roles = [(k, lbl, c) for k, lbl, c in role_defs if k != role_key]

        menu = ColorPopupMenu(
            self,
            current_color=cur_col,
            target_label=target_label,
            recent_colors=getattr(self, "recent_colors", []),
            favorite_colors=getattr(self, "favorite_colors", []),
            eyedropper_colors=getattr(self, "eyedropper_colors", []),
            other_roles=other_roles,
        )

        def _apply_one(picked_color):
            self._record_recent_color(picked_color)
            if role_key == "pen":
                self._apply_pen_color_value(picked_color)
            elif role_key == "text":
                self._apply_text_color_value(picked_color)
            else:
                self._apply_brush_color_value(picked_color, enable_fill_if_needed=True)

        menu.colorPicked.connect(_apply_one)
        menu.moreRequested.connect(lambda: self._open_role_color_dialog(role_key))
        pos = anchor_btn.mapToGlobal(QPoint(0, anchor_btn.height() + 2))
        menu.exec(pos)

    def update_color_icons(self):
        """メニューおよびコンテキスト欄の全色ボタンへ役割別アイコン（枠 / A / 塗り）と現在色コードを同期反映する"""
        pen_c = self.scene.current_pen_color
        txt_c = self.scene.current_text_color
        br_c = self.scene.current_brush_color
        pen_icon_role = "pen"
        ctx_pen = getattr(self, "_ctx_pen_btn", None)
        if _is_qt_alive(ctx_pen):
            pen_icon_role = ctx_pen.property("color_icon_role") or "pen"
        pen_icon = create_role_color_icon(pen_c, pen_icon_role, 15)
        menu_pen_icon = create_role_color_icon(pen_c, "pen", 15)
        txt_icon = create_role_color_icon(txt_c, "text", 15)
        br_icon = create_role_color_icon(br_c, "brush", 15)

        self.pen_color_action.setIcon(menu_pen_icon)
        self.text_color_action.setIcon(txt_icon)
        self.brush_color_action.setIcon(br_icon)

        for attr, icon, col in (
            ("_pen_color_btns", pen_icon, pen_c),
            ("_text_color_btns", txt_icon, txt_c),
            ("_brush_color_btns", br_icon, br_c),
        ):
            hx = col.name(QColor.NameFormat.HexRgb).upper()
            alpha_note = f" / 不透明度 {round(col.alpha() / 255.0 * 100.0)}%" if col.alpha() < 255 else ""
            for btn in getattr(self, attr, ()):
                if _is_qt_alive(btn):
                    btn.setIcon(icon)
                    base_tip = btn.property("color_role_base_tip") or ""
                    if base_tip:
                        btn.setToolTip(f"{base_tip}（現在: {hx}{alpha_note}）")
    def _is_text_input_focused(self):
        w = QApplication.focusWidget()
        return isinstance(w, (QLineEdit, QTextEdit, QAbstractSpinBox))
    def _safe_delete_selected(self):
        if not self._is_text_input_focused():
            if self.scene.current_tool == "pdf_text_select" and self.scene.has_pdf_text_selection():
                self.delete_pdf_text_selection_annotations()
                return
            self._commit_pending_property_state()
            self.scene.delete_selected_items()
    def _shortcut_copy(self):
        if self._is_text_input_focused():
            w = QApplication.focusWidget()
            if hasattr(w, "copy"):
                w.copy()
            return
        if self.scene.current_tool == "pdf_text_select" and self.scene.has_pdf_text_selection():
            txt = self.scene.get_selected_pdf_text()
            cb = QGuiApplication.clipboard()
            if cb is not None:
                cb.setText(txt)
                self.show_toast(f"PDFの文字をコピーしました（{len(txt)} 文字）", 1800)
            return
        if self.scene.copy_selected_items():
            self.show_toast("選択した注釈をコピーしました（別タブへも貼付可）", 1500)
    def _shortcut_cut(self):
        if self._is_text_input_focused():
            w = QApplication.focusWidget()
            if hasattr(w, "cut"):
                w.cut()
            return
        self._commit_pending_property_state()
        if self.scene.cut_selected_items():
            self.show_toast("選択した注釈を切り取りました（別タブへも貼付可）", 1500)
    def _shortcut_paste(self):
        if self._is_text_input_focused():
            w = QApplication.focusWidget()
            if hasattr(w, "paste"):
                w.paste()
            return
        self.smart_paste()
    def _shortcut_duplicate(self):
        if not self._is_text_input_focused():
            self.scene.duplicate_selected_items()
    def _shortcut_select_all(self):
        if self._is_text_input_focused():
            w = QApplication.focusWidget()
            if hasattr(w, "selectAll"):
                w.selectAll()
            return
        if self.scene.current_tool == "pdf_text_select":
            if self.scene.select_all_pdf_text_on_page():
                txt = self.scene.get_selected_pdf_text()
                self.show_toast(f"ページ内の全文字を選択しました（{len(txt)} 文字 / Ctrl+C でコピー）", 2000)
            return
        self.set_tool("select")
        self.scene.select_all_items()
    def _ensure_canvas_for_annotation_paste(self):
        """空タブに注釈を貼り付ける場合、保存可能な白紙キャンバスを自動生成する"""
        if self.scene.bg_item is None:
            blank = QPixmap(1280, 720)
            blank.fill(Qt.GlobalColor.white)
            self._load_pixmap_as_new_canvas(blank, "canvas")
            self.show_toast("白紙キャンバス (1280 × 720 px) を自動作成して貼り付けました", 2000)
    def smart_paste(self, scene_pos=None):
        """直近のコピー元に応じてシーン内注釈またはクリップボード画像を賢く貼り付ける"""
        clipboard = QGuiApplication.clipboard()
        has_clip_image = bool(clipboard and clipboard.mimeData() and clipboard.mimeData().hasImage())

        if self._clipboard_source == "scene" and self.scene.copied_items:
            self._ensure_canvas_for_annotation_paste()
            self.scene.paste_items(scene_pos)
            return

        if has_clip_image:
            img = clipboard.image()
            if not img.isNull():
                pixmap = QPixmap.fromImage(img)
                if self.scene.bg_item is None:
                    self._load_pixmap_as_new_canvas(pixmap, "クリップボード画像")
                else:
                    self._insert_pixmap_annotation(pixmap, scene_pos)
                return

        if self.scene.copied_items:
            self._ensure_canvas_for_annotation_paste()
            self.scene.paste_items(scene_pos)
    def set_tool(self, tool_id):
        self._commit_pending_property_state()
        if tool_id != "text" and self.scene.pending_text_item is not None:
            self.scene.removeItem(self.scene.pending_text_item)
            self.scene.pending_text_item = None

        if tool_id != "crop":
            self.scene.clear_crop_selection()
            self.crop_bar.hide()

        if tool_id != "eyedropper":
            self.scene.clear_eyedropper()

        if tool_id != "eraser":
            self.scene.clear_eraser_cursor()

        if tool_id in ("margin", "crop") and self._active_doc_tab is not None and self._active_doc_tab.is_continuous_active:
            label = "切り抜き" if tool_id == "crop" else "余白調整"
            if not self._ensure_single_page_for_canvas_op(label):
                for tid, action in self.tool_actions.items():
                    action.setChecked(tid == self.scene.current_tool)
                return
        if tool_id in ("margin", "crop", "eyedropper", "eraser") and self.scene.bg_item is None:
            tool_names = {"margin": "余白調整", "crop": "切り抜き", "eyedropper": "スポイト", "eraser": "消しゴム"}
            QMessageBox.information(
                self, "案内",
                f"{tool_names[tool_id]}を使うには、先に画像やPDFを開くか画面撮影・新規キャンバス作成を行ってください。"
            )
            tool_id = "select"

        if tool_id == "eyedropper":
            if self.scene.current_tool not in ("eyedropper", "crop", "margin", "eraser"):
                self._prev_tool_before_eyedropper = self.scene.current_tool
            self.scene.set_eyedropper_image(None)

        if tool_id in ("line", "shape", "text", "callout") and self.scene.bg_item is None:
            blank = QPixmap(1280, 720)
            blank.fill(Qt.GlobalColor.white)
            self._load_pixmap_as_new_canvas(blank, "canvas")
            self.show_toast("白紙キャンバス (1280 × 720 px) を自動作成しました", 2000)

        if tool_id == "text":
            vp_pos = self.view.viewport().mapFromGlobal(QCursor.pos())
            if self.view.viewport().rect().contains(vp_pos):
                init_pos = self.view.mapToScene(vp_pos)
            else:
                init_pos = self.view.mapToScene(self.view.viewport().rect().center())
            dlg = QuickTextDialog(
                self,
                title="テキスト入力",
                prompt="キャンバスに配置する文字を入力してください (Ctrl+Enterで確定):",
                recent_texts=self.scene.recent_texts,
                show_bg_option=True,
                initial_bg_checked=self.scene.use_fill,
                mode="text",
                initial_font=self.scene._current_default_font(),
                initial_text_color=self.scene.current_text_color,
                initial_pen_color=self.scene.current_pen_color,
                initial_pen_width=self.scene.pen_width,
                initial_pen_style=self.scene.current_pen_style,
                initial_brush=self.scene._current_preview_brush(True),
                anchor_rect=self.scene._screen_rect_for_scene_rect(QRectF(init_pos.x() - 40.0, init_pos.y() - 25.0, 80.0, 50.0)),
            )
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.get_text():
                text = dlg.get_text()
                chosen_font = dlg.get_font()
                want_bg = dlg.want_background()
                chosen_pw = dlg.get_pen_width() if want_bg else None
                self.scene.remember_recent_text(text)
                self.scene._apply_dialog_font_defaults(chosen_font, pen_width=chosen_pw)
                text_item = self.scene._build_text_item(text, want_bg=want_bg, font=chosen_font, pen_width=chosen_pw)
                text_item.setPos(init_pos)

                self.scene.addItem(text_item)
                self.scene.pending_text_item = text_item
            else:
                self.set_tool("select")
                return

        self.scene.current_tool = tool_id
        if tool_id != "pdf_text_select":
            self.scene.clear_pdf_text_selection()
        for tid, action in self.tool_actions.items():
            action.setChecked(tid == tool_id)

        self.scene.update_margin_handles()
        self.scene.invalidate_handles()

        if tool_id != "select":
            self.scene.clearSelection()
        self._sync_view_mode_for_tool(self._active_doc_tab)
        self._update_context_toolbar()

        self._show_status_hint(self.TOOL_HINTS.get(tool_id, ""))
        self.view.setFocus()
    def change_line_type(self, index):
        if 0 <= index < len(LINE_TYPES):
            self.scene.current_line_type = LINE_TYPES[index]
            self.set_tool("line")
    def change_shape_type(self, index):
        if 0 <= index < len(SHAPE_TYPES):
            self.scene.current_shape_type = SHAPE_TYPES[index]
            self.set_tool("shape")
    def change_pen_style(self, pen_style):
        self._commit_pending_property_state()
        self.scene.apply_pen_style_to_selected(pen_style)
        act = self.pen_style_actions.get(pen_style)
        if act:
            act.setChecked(True)
    def choose_default_font(self):
        self._commit_pending_property_state()
        current = QFont(self.scene.current_font_family)
        current.setPointSizeF(max(4.0, self.scene.current_font_size))
        current.setBold(self.scene.current_font_bold)
        current.setItalic(self.scene.current_font_italic)

        font, ok = QFontDialog.getFont(current, self, "テキストのフォント設定")
        if ok:
            self.scene.current_font_family = font.family()
            if font.pointSizeF() > 0:
                self.scene.current_font_size = font.pointSizeF()
                self._set_numeric_combo_text(self.font_size_combo, self.scene.current_font_size)
            self.scene.current_font_bold = font.bold()
            self.scene.current_font_italic = font.italic()
            self.bold_action.setChecked(font.bold())
            self.italic_action.setChecked(font.italic())

            changed = False
            for item, is_pending in self._property_target_items():
                if isinstance(item, (CustomTextItem, CalloutItem)) and item.font() != font:
                    item.setFont(font)
                    if isinstance(item, CalloutItem) and not item.is_manual_box_size():
                        item.fit_box_to_text()
                    if not is_pending:
                        changed = True
            if changed:
                self.scene.has_unsaved_changes = True
                self.scene.save_state()
                self.scene.invalidate_handles()
    def toggle_text_bold(self, checked):
        self._commit_pending_property_state()
        val = bool(checked)
        self.scene.current_font_bold = val
        changed = False
        for item, is_pending in self._property_target_items():
            if isinstance(item, (CustomTextItem, CalloutItem)):
                f = item.font()
                if f.bold() != val:
                    f.setBold(val)
                    item.setFont(f)
                    if isinstance(item, CalloutItem) and not item.is_manual_box_size():
                        item.fit_box_to_text()
                    if not is_pending:
                        changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.scene.invalidate_handles()
    def toggle_text_italic(self, checked):
        self._commit_pending_property_state()
        val = bool(checked)
        self.scene.current_font_italic = val
        changed = False
        for item, is_pending in self._property_target_items():
            if isinstance(item, (CustomTextItem, CalloutItem)):
                f = item.font()
                if f.italic() != val:
                    f.setItalic(val)
                    item.setFont(f)
                    if isinstance(item, CalloutItem) and not item.is_manual_box_size():
                        item.fit_box_to_text()
                    if not is_pending:
                        changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.scene.invalidate_handles()
    def toggle_grid(self, checked):
        enabled = bool(checked)
        self.scene.show_grid = enabled
        self.scene.invalidate(self.scene.sceneRect(), QGraphicsScene.SceneLayer.ForegroundLayer)
        self._update_app_settings({"show_grid": enabled})
    def configure_next_stamp_number(self):
        val, ok = QInputDialog.getInt(
            self, "連番スタンプの開始番号",
            "次に配置する連番スタンプの番号を入力してください:",
            self.scene.next_stamp_number, 1, 999, 1
        )
        if ok:
            self.scene.next_stamp_number = val
            self.show_toast(f"次のスタンプ番号を {val} に設定しました", 2000)
    def _choose_label_stamp_preset(self, preset):
        lbl, bg_hex, txt_hex = preset
        self.scene.current_label_stamp = (lbl, bg_hex, txt_hex)
        self._select_shape_combo_type("label_stamp")
        self.show_toast(f"定型スタンプ「{lbl}」を選択しました（クリックで配置）", 1800)
    def zoom_in(self):
        self.view.zoom_by(1.25)
    def zoom_out(self):
        self.view.zoom_by(0.8)
    def zoom_reset(self):
        self.view.reset_zoom()
    def fit_to_view(self):
        """画面サイズに合わせて全体（連続スクロール中は現在ページ全体）を表示する"""
        tab = self._active_doc_tab
        if tab is not None and tab.is_continuous_active and tab.continuous_page_rects:
            cur = max(0, min(len(tab.continuous_page_rects) - 1, tab.current_pdf_page))
            pr = tab.continuous_page_rects[cur]
            vp_rect = self.view.viewport().rect()
            if vp_rect.width() > 20 and vp_rect.height() > 20 and pr.width() > 0 and pr.height() > 0:
                scale_x = (vp_rect.width() - 36.0) / pr.width()
                scale_y = (vp_rect.height() - 24.0) / pr.height()
                target_zoom = max(
                    CustomGraphicsView.MIN_ZOOM,
                    min(CustomGraphicsView.MAX_ZOOM, scale_x, scale_y),
                )
                self.view.resetTransform()
                self.view.scale(target_zoom, target_zoom)
                self.view.zoomChanged.emit(self.view.current_zoom())
            self._scroll_to_continuous_page(tab, cur)
            self._ensure_continuous_visible_pages(tab)
            return
        self.view.fit_scene_in_view()
    def sync_properties_from_selection(self):
        """選択アイテムからの各種プロパティ（色・線スタイル・太さ・文字サイズ・書式）同期処理"""
        if self._is_closing or not _is_qt_alive(self.scene):
            return
        self._commit_pending_property_state()
        items = [
            it for it in self.scene.selectedItems()
            if it != self.scene.bg_item and not isinstance(it, MarginHandleItem)
        ]
        if not items:
            self._update_context_toolbar()
            return

        item = items[-1]

        self.width_combo.blockSignals(True)
        self.font_size_combo.blockSignals(True)
        self.fill_combo.blockSignals(True)
        try:
            if isinstance(
                item,
                (
                    CustomLineItem,
                    ArrowItem,
                    CurvedArrowItem,
                    CustomRectItem,
                    CustomEllipseItem,
                    CustomPolygonItem,
                    CustomPathItem,
                    SpotlightItem,
                    MagnifierItem,
                ),
            ):
                pen = item.pen()
                self.scene.current_pen_color = pen.color()
                self.scene.pen_width = max(0.5, pen.widthF())
                self.scene.current_pen_style = pen.style()
                if pen.style() in self.pen_style_actions:
                    self.pen_style_actions[pen.style()].setChecked(True)
                self._set_numeric_combo_text(self.width_combo, self.scene.pen_width)

                if hasattr(item, "brush"):
                    brush = item.brush()
                    if brush.style() != Qt.BrushStyle.NoBrush:
                        bc = QColor(brush.color())
                        if bc.alpha() < 255:
                            self.scene.current_fill_mode = 2
                            self.fill_combo.setCurrentIndex(2)
                            bc.setAlpha(255)
                        else:
                            self.scene.current_fill_mode = 1
                            self.fill_combo.setCurrentIndex(1)
                        self.scene.current_brush_color = bc
                    else:
                        self.scene.current_fill_mode = 0
                        self.fill_combo.setCurrentIndex(0)

            elif isinstance(item, (CustomTextItem, CalloutItem)):
                self.scene.current_text_color = item.defaultTextColor()
                font = item.font()
                self.scene.current_font_family = font.family()
                if font.pointSizeF() > 0:
                    self.scene.current_font_size = font.pointSizeF()
                self.scene.current_font_bold = font.bold()
                self.scene.current_font_italic = font.italic()
                self.bold_action.setChecked(font.bold())
                self.italic_action.setChecked(font.italic())
                self._set_numeric_combo_text(self.font_size_combo, self.scene.current_font_size)

                pen = item.pen()
                if pen.style() != Qt.PenStyle.NoPen:
                    self.scene.current_pen_color = pen.color()
                    self.scene.pen_width = max(0.5, pen.widthF())
                    self.scene.current_pen_style = pen.style()
                    if pen.style() in self.pen_style_actions:
                        self.pen_style_actions[pen.style()].setChecked(True)
                    self._set_numeric_combo_text(self.width_combo, self.scene.pen_width)

                brush = item.brush()
                if brush.style() != Qt.BrushStyle.NoBrush:
                    bc = QColor(brush.color())
                    if bc.alpha() < 255:
                        bc.setAlpha(255)
                    self.scene.current_brush_color = bc
                # テキスト・吹き出し選択時はメインウィンドウの塗りつぶしモードを変更しない

            elif isinstance(item, (NumberStampItem, LabelStampItem)):
                self.scene.current_pen_color = QColor(item.bg_color())
                self.scene.current_text_color = QColor(item.text_color())
        finally:
            self.width_combo.blockSignals(False)
            self.font_size_combo.blockSignals(False)
            self.fill_combo.blockSignals(False)
        self.update_color_icons()
        self._update_context_toolbar()
    def _apply_quick_color_left(self, color, shift_held):
        selected = [
            it for it in self.scene.selectedItems()
            if it != self.scene.bg_item and not isinstance(it, MarginHandleItem)
        ]
        if (
            shift_held
            or (selected and all(isinstance(it, CustomTextItem) for it in selected))
            or (not selected and self.scene.current_tool == "text")
        ):
            self._apply_text_color_value(color)
            self.show_toast(f"文字色を {color.name().upper()} に変更しました", 1200)
        else:
            self._apply_pen_color_value(color)
            self.show_toast(f"線/枠色を {color.name().upper()} に変更しました", 1200)
    def _apply_quick_color_right(self, color):
        self._apply_brush_color_value(color, enable_fill_if_needed=True)
        self.show_toast(f"背景/塗色を {color.name().upper()} に変更しました", 1200)
    def apply_eyedropper_color(self, color, target=None):
        """スポイトで取得した色を各色へ即座に反映せず、色候補リストへ保存する（連続取得可）"""
        _ = target
        qc = QColor(color)
        if not qc.isValid():
            return
        hx = color_to_hex(qc)
        norm = hx.upper()
        cur = list(getattr(self, "eyedropper_colors", []))
        updated = [hx, *[x for x in cur if x.upper() != norm]][:MAX_EYEDROPPER_COLORS]
        if updated != cur:
            self.eyedropper_colors = updated
            self._update_app_settings({"eyedropper_colors": list(updated)})
        disp_hex = qc.name().upper()
        if qc.alpha() < 255:
            disp_hex = f"{disp_hex} ({round(qc.alpha() * 100 / 255)}%)"
        self.show_toast(
            f"スポイト: {disp_hex} を保存（{len(updated)}/{MAX_EYEDROPPER_COLORS}色・各色選択から選べます）",
            2200,
        )
    def _apply_pen_color_value(self, color):
        qc = QColor(color)
        if not qc.isValid():
            return False
        self._commit_pending_property_state()
        self.scene.current_pen_color = qc
        self.update_color_icons()
        changed = False
        for item, is_pending in self._property_target_items():
            if isinstance(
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
            ):
                if item.pen().color().rgba() != qc.rgba():
                    pen = QPen(item.pen())
                    pen.setColor(qc)
                    item.setPen(pen)
                    if not is_pending:
                        changed = True
            elif isinstance(item, CustomTextItem):
                if item.pen().style() != Qt.PenStyle.NoPen and item.pen().color().rgba() != qc.rgba():
                    pen = QPen(item.pen())
                    pen.setColor(qc)
                    item.setPen(pen)
                    if not is_pending:
                        changed = True
            elif isinstance(item, (NumberStampItem, LabelStampItem)):
                if item.bg_color().rgba() != qc.rgba():
                    item.setBgColor(qc)
                    if not is_pending:
                        changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
        return changed
    def _apply_text_color_value(self, color):
        qc = QColor(color)
        if not qc.isValid():
            return False
        self._commit_pending_property_state()
        self.scene.current_text_color = qc
        self.update_color_icons()
        changed = False
        for item, is_pending in self._property_target_items():
            if isinstance(item, (CustomTextItem, CalloutItem)):
                if item.defaultTextColor().rgba() != qc.rgba():
                    item.setDefaultTextColor(qc)
                    if not is_pending:
                        changed = True
            elif isinstance(item, (NumberStampItem, LabelStampItem)):
                if item.text_color().rgba() != qc.rgba():
                    item.setTextColor(qc)
                    if not is_pending:
                        changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
        return changed
    def _apply_brush_color_value(self, color, enable_fill_if_needed=False):
        qc = QColor(color)
        if not qc.isValid():
            return False
        self._commit_pending_property_state()
        self.scene.current_brush_color = qc
        fill_toggled = False
        if enable_fill_if_needed and not self.scene.use_fill:
            self.scene.current_fill_mode = 1
            self.fill_combo.blockSignals(True)
            self.fill_combo.setCurrentIndex(1)
            self.fill_combo.blockSignals(False)
            fill_toggled = True
        self.update_color_icons()
        if fill_toggled and self.scene.current_tool == "text":
            self._update_context_toolbar()
        new_brush = self.scene.get_current_brush()
        changed = False
        for item, is_pending in self._property_target_items():
            if (
                isinstance(item, (CustomRectItem, CustomEllipseItem, CustomPolygonItem, CustomPathItem, CustomTextItem, CalloutItem))
                and (item.brush().style() != Qt.BrushStyle.NoBrush or self.scene.use_fill)
            ):
                cur_brush = item.brush()
                if cur_brush.style() != new_brush.style() or cur_brush.color().rgba() != new_brush.color().rgba():
                    item.setBrush(new_brush)
                    if not is_pending:
                        changed = True
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
        return changed
    def _set_favorite_colors(self, fav_list):
        self.favorite_colors = self._normalize_color_hex_list(fav_list)
        self._update_app_settings({"favorite_colors": list(self.favorite_colors)})

    def _set_eyedropper_colors(self, color_list):
        self.eyedropper_colors = self._normalize_color_hex_list(color_list, max_count=MAX_EYEDROPPER_COLORS)
        self._update_app_settings({"eyedropper_colors": list(self.eyedropper_colors)})

    def _record_recent_color(self, color):
        qc = QColor(color)
        if not qc.isValid():
            return
        hx = color_to_hex(qc)
        norm = hx.upper()
        cur = list(getattr(self, "recent_colors", []))
        updated = [hx, *[x for x in cur if x.upper() != norm]][:MAX_RECENT_COLORS]
        self.recent_colors = updated
        self._update_app_settings({"recent_colors": list(updated)})

    def _pick_app_color(self, initial_color, title="色を選択", *, target_label="", target_desc=""):
        """単一対象向けの日本語シンプル色選択ダイアログを開く"""
        used = []
        if self.scene is not None:
            used = [
                ("線/枠色", self.scene.current_pen_color),
                ("文字色", self.scene.current_text_color),
                ("背景/塗色", self.scene.current_brush_color),
            ]
        color = pick_color_simple(
            self,
            initial_color,
            title=title,
            target_label=target_label,
            target_desc=target_desc,
            used_colors=used,
            recent_colors=getattr(self, "recent_colors", []),
            favorite_colors=getattr(self, "favorite_colors", []),
            on_favorites_changed=self._set_favorite_colors,
            eyedropper_colors=getattr(self, "eyedropper_colors", []),
            on_eyedropper_changed=self._set_eyedropper_colors,
        )
        if color is not None and color.isValid():
            self._record_recent_color(color)
            return color
        return QColor()

    def _open_role_color_dialog(self, initial_role):
        """線・枠色 / 文字色 / 背景・塗色を1画面で明示切替しながら変更できる色選択ダイアログを開く"""
        roles = [
            {
                "key": "pen",
                "label": "線・枠の色",
                "desc": "矢印・直線・図形の枠線・吹き出しの枠・スタンプ背景の色が変わります",
                "color": self.scene.current_pen_color,
            },
            {
                "key": "text",
                "label": "文字の色",
                "desc": "テキスト・吹き出しの文字・スタンプ文字の色が変わります",
                "color": self.scene.current_text_color,
            },
            {
                "key": "brush",
                "label": "背景・塗色",
                "desc": "図形や吹き出しの中・文字の背景・余白の塗りつぶし色が変わります",
                "color": self.scene.current_brush_color,
            },
        ]
        dlg = SimpleColorDialog(
            parent=self,
            title="色の変更（線・枠 / 文字 / 背景・塗色）",
            roles=roles,
            initial_role=initial_role,
            recent_colors=getattr(self, "recent_colors", []),
            favorite_colors=getattr(self, "favorite_colors", []),
            on_favorites_changed=self._set_favorite_colors,
            eyedropper_colors=getattr(self, "eyedropper_colors", []),
            on_eyedropper_changed=self._set_eyedropper_colors,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        changed = dlg.get_changed_roles()
        if not changed:
            active_key = dlg.active_role_key()
            active_col = dlg.selected_color()
            applied = False
            if active_key == "pen":
                applied = self._apply_pen_color_value(active_col)
            elif active_key == "text":
                applied = self._apply_text_color_value(active_col)
            elif active_key == "brush":
                applied = self._apply_brush_color_value(active_col, enable_fill_if_needed=True)
            if applied:
                self._record_recent_color(active_col)
            return
        for role_key, col in changed.items():
            self._record_recent_color(col)
            if role_key == "pen":
                self._apply_pen_color_value(col)
            elif role_key == "text":
                self._apply_text_color_value(col)
            elif role_key == "brush":
                self._apply_brush_color_value(col, enable_fill_if_needed=True)

    def choose_pen_color(self):
        """線や枠・スタンプの色を変更"""
        self._open_role_color_dialog("pen")

    def choose_text_color(self):
        """文字の色を変更"""
        self._open_role_color_dialog("text")

    def choose_brush_color(self):
        """背景や塗りつぶしの色を変更"""
        self._open_role_color_dialog("brush")
    def change_fill_mode(self, index):
        """透過モード・塗りつぶしモード・半透明塗りを切り替え"""
        self._commit_pending_property_state()
        self.scene.current_fill_mode = index
        brush = self.scene.get_current_brush()
        changed = False
        for item, is_pending in self._property_target_items():
            if isinstance(item, (CustomRectItem, CustomEllipseItem, CustomPolygonItem, CustomPathItem, CalloutItem)):
                cur_b = item.brush()
                if cur_b.style() != brush.style() or cur_b.color().rgba() != brush.color().rgba():
                    item.setBrush(brush)
                    if not is_pending:
                        changed = True
            elif isinstance(item, CustomTextItem):
                cur_b = item.brush()
                item_changed = cur_b.style() != brush.style() or cur_b.color().rgba() != brush.color().rgba()
                item.setBrush(brush)
                if self.scene.use_fill:
                    pen = QPen(self.scene.current_pen_color)
                    pen.setWidthF(self.scene.pen_width)
                    pen.setStyle(self.scene.current_pen_style)
                else:
                    pen = QPen(Qt.PenStyle.NoPen)
                cur_p = item.pen()
                pen_diff = (
                    cur_p.style() != pen.style()
                    or (
                        pen.style() != Qt.PenStyle.NoPen
                        and (
                            cur_p.color().rgba() != pen.color().rgba()
                            or abs(cur_p.widthF() - pen.widthF()) > 1e-6
                        )
                    )
                )
                if pen_diff:
                    item.setPen(pen)
                    item_changed = True
                if item_changed and not is_pending:
                    changed = True

        self._update_context_toolbar()
        if changed:
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
    def _commit_pending_property_state(self):
        self._pen_width_save_timer.stop()
        if self._pending_property_commit:
            self._pending_property_commit = False
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
    def _on_width_combo_activated(self, _index):
        self._commit_pending_property_state()
    def _on_font_size_combo_activated(self, _index):
        self._commit_pending_property_state()
    def change_pen_width_text(self, text):
        """線の太さ（図形/線）用コンボボックスの変更ハンドラ"""
        try:
            value = float(text)
            if value < 0.1:
                value = 0.1
            self.change_pen_width(value)
        except ValueError:
            pass
    def change_pen_width(self, value):
        """図形や線の太さ（枠線）を更新（手入力時はUndo履歴をデバウンス）"""
        self.scene.pen_width = value
        changed = False
        for item, is_pending in self._property_target_items():
            if isinstance(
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
            ):
                if abs(item.pen().widthF() - value) > 1e-6:
                    pen = QPen(item.pen())
                    pen.setWidthF(value)
                    item.setPen(pen)
                    if not is_pending:
                        changed = True
            elif isinstance(item, CustomTextItem):
                if item.pen().style() != Qt.PenStyle.NoPen and abs(item.pen().widthF() - value) > 1e-6:
                    pen = QPen(item.pen())
                    pen.setWidthF(value)
                    item.setPen(pen)
                    if not is_pending:
                        changed = True
        if changed:
            self._pending_property_commit = True
            self._pen_width_save_timer.start()
            self.scene.invalidate_handles()
    def change_font_size_text(self, text):
        """文字サイズ（テキスト）用コンボボックスの変更ハンドラ"""
        try:
            value = float(text)
            if value < 1.0:
                value = 1.0
            self.change_font_size(value)
        except ValueError:
            pass
    def change_font_size(self, value):
        """テキスト・吹き出しのフォントサイズを更新（図形の太さとは独立）"""
        self.scene.current_font_size = value
        changed = False
        for item, is_pending in self._property_target_items():
            if isinstance(item, (CustomTextItem, CalloutItem)):
                font = item.font()
                if abs(font.pointSizeF() - value) > 1e-6:
                    font.setPointSizeF(value)
                    item.setFont(font)
                    if isinstance(item, CalloutItem) and not item.is_manual_box_size():
                        item.fit_box_to_text()
                    if not is_pending:
                        changed = True
        if changed:
            self._pending_property_commit = True
            self._pen_width_save_timer.start()
            self.scene.invalidate_handles()
    def insert_image(self):
        """外部画像またはPDFページを注釈としてキャンバスの中に挿入する"""
        default_dir = self.current_dir if self.current_dir else os.path.expanduser("~")
        file_path, _ = QFileDialog.getOpenFileName(
            self, "挿入する画像またはPDFを選択", default_dir, FILE_DIALOG_IMAGE_PDF_FILTER
        )
        if file_path:
            self._insert_image_from_path(file_path)
    def _insert_image_from_path(self, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        pixmap = None

        try:
            if ext == ".pdf":
                doc = _get_pymupdf().open(file_path)
                try:
                    if doc.needs_pass:
                        pw, ok = QInputDialog.getText(
                            self, "パスワード保護されたPDF", "PDFのパスワードを入力してください:",
                            QLineEdit.EchoMode.Password
                        )
                        if not ok or not doc.authenticate(pw):
                            if ok:
                                QMessageBox.warning(self, "エラー", "パスワードが正しくありません。")
                            return
                    if len(doc) > 0:
                        page_num = 0
                        if len(doc) > 1:
                            val, ok = QInputDialog.getInt(
                                self, "ページ選択", f"挿入するPDFのページ番号を入力してください (1-{len(doc)}):",
                                1, 1, len(doc), 1
                            )
                            if ok:
                                page_num = val - 1
                            else:
                                return
                        page = doc.load_page(page_num)
                        pixmap = render_pdf_page_to_pixmap(page)
                finally:
                    doc.close()
            else:
                image = load_qimage_any(file_path, page_index=0)
                if not image.isNull():
                    pixmap = QPixmap.fromImage(image)

            if pixmap and not pixmap.isNull():
                self._insert_pixmap_annotation(pixmap)
            else:
                QMessageBox.warning(self, "エラー", "ファイルの読み込みに失敗しました。")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"画像の挿入中にエラーが発生しました。\n{e}")
    def _insert_pixmap_annotation(self, pixmap, scene_pos=None):
        if scene_pos is None:
            view_rect = self.view.viewport().rect()
            scene_pos = self.view.mapToScene(view_rect.center())

        w = float(pixmap.width())
        h = float(pixmap.height())
        max_size = 320.0
        if w > max_size or h > max_size:
            ratio = min(max_size / w, max_size / h)
            w *= ratio
            h *= ratio

        rect = QRectF(0.0, 0.0, w, h)
        item = CustomPixmapItem(pixmap, rect)
        item.setPos(scene_pos - QPointF(w * 0.5, h * 0.5))
        item.setZValue(self.scene.get_next_z_value())
        self.scene.addItem(item)

        self.scene.clearSelection()
        item.setSelected(True)
        self.scene.has_unsaved_changes = True
        self.scene.save_state()
        self.set_tool("select")
    @staticmethod
    def _rotate_scene_contents(scene, angle_deg):
        """指定シーンの背景画像と全注釈を90度単位で回転する（回転ボタン・サムネイル操作共用）"""
        if scene is None or scene.bg_item is None:
            return False
        bg = scene.bg_item.pixmap()
        old_w = float(bg.width())
        old_h = float(bg.height())
        if old_w <= 0 or old_h <= 0:
            return False

        t_img = QTransform().rotate(angle_deg)
        new_bg = bg.transformed(t_img, Qt.TransformationMode.SmoothTransformation)

        def rot_pt(p):
            if angle_deg == 90:
                return QPointF(old_h - p.y(), p.x())
            if angle_deg == -90:
                return QPointF(p.y(), old_w - p.x())
            return QPointF(old_w - p.x(), old_h - p.y())

        t_scene = QTransform()
        if angle_deg == 90:
            t_scene.translate(old_h, 0.0)
            t_scene.rotate(90.0)
        elif angle_deg == -90:
            t_scene.translate(0.0, old_w)
            t_scene.rotate(-90.0)
        else:
            t_scene.translate(old_w, old_h)
            t_scene.rotate(180.0)

        for item in scene.annotation_items():
            if scene._is_rotatable_item(item) and abs(item.rotation()) > 1e-6:
                scene._ensure_rotation_origin(item)
                c = item.mapToScene(item.transformOriginPoint())
                new_c = rot_pt(c)
                delta = new_c - c
                item.moveBy(delta.x(), delta.y())
                new_rot = ((item.rotation() + angle_deg + 180.0) % 360.0) - 180.0
                item.setRotation(new_rot)
                continue
            if isinstance(item, CustomLineItem):
                p1 = rot_pt(item.mapToScene(item.line().p1()))
                p2 = rot_pt(item.mapToScene(item.line().p2()))
                item.setPos(QPointF(0, 0))
                item.setLine(QLineF(p1, p2))
            elif isinstance(item, CurvedArrowItem):
                p1 = rot_pt(item.mapToScene(item.p1()))
                p2 = rot_pt(item.mapToScene(item.p2()))
                ctrl = rot_pt(item.mapToScene(item.ctrl()))
                item.setPos(QPointF(0, 0))
                item.setP1(p1)
                item.setP2(p2)
                item.setCtrl(ctrl)
            elif isinstance(item, (CustomRectItem, CustomEllipseItem, SpotlightItem, MagnifierItem)):
                src_scene = rot_pt(item.mapToScene(item.source_point())) if isinstance(item, MagnifierItem) else None
                tl = rot_pt(item.mapToScene(item.rect().topLeft()))
                br = rot_pt(item.mapToScene(item.rect().bottomRight()))
                item.setPos(QPointF(0, 0))
                item.setRect(QRectF(tl, br).normalized())
                if isinstance(item, MagnifierItem) and src_scene is not None:
                    item.setSourcePoint(src_scene)
            elif isinstance(item, CalloutItem):
                tl = rot_pt(item.mapToScene(item.box_rect().topLeft()))
                br = rot_pt(item.mapToScene(item.box_rect().bottomRight()))
                tp = rot_pt(item.mapToScene(item.tip_point()))
                item.setPos(QPointF(0, 0))
                item.setBoxRect(QRectF(tl, br).normalized())
                item.setTipPoint(tp)
            elif isinstance(item, CustomPolygonItem):
                new_pts = [rot_pt(item.mapToScene(pt)) for pt in item.polygon()]
                item.setPos(QPointF(0, 0))
                item.setPolygon(QPolygonF(new_pts))
            elif isinstance(item, CustomPathItem):
                scene_path = item.path().translated(item.pos())
                item.setPos(QPointF(0, 0))
                item.setPath(t_scene.map(scene_path))
            elif isinstance(item, CustomPixmapItem):
                tl = rot_pt(item.mapToScene(item.rect().topLeft()))
                br = rot_pt(item.mapToScene(item.rect().bottomRight()))
                nr = QRectF(tl, br).normalized()
                item.original_pixmap = item.original_pixmap.transformed(
                    t_img, Qt.TransformationMode.SmoothTransformation
                )
                item.setPos(nr.topLeft())
                item.setRect(QRectF(0, 0, nr.width(), nr.height()))
            elif isinstance(item, (CustomTextItem, NumberStampItem, LabelStampItem)):
                center = item.sceneBoundingRect().center()
                new_center = rot_pt(center)
                delta = new_center - center
                item.moveBy(delta.x(), delta.y())

        scene.bg_item.setPixmap(new_bg)
        scene.setSceneRect(QRectF(new_bg.rect()))
        if not scene.original_image_rect.isEmpty():
            r = scene.original_image_rect
            scene.original_image_rect = QRectF(rot_pt(r.topLeft()), rot_pt(r.bottomRight())).normalized()
        return True

    def rotate_canvas(self, angle_deg):
        """背景画像とすべての注釈を90度単位で回転する（Undo完全対応）"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "回転する画像が開かれていません。")
            return
        if not self._ensure_single_page_for_canvas_op("キャンバスを回転"):
            return
        if not self._rotate_scene_contents(self.scene, angle_deg):
            return
        self.scene.update_margin_handles()
        self.scene.has_unsaved_changes = True
        self.scene.save_state()
        self.fit_to_view()
        self.show_toast(f"キャンバスを {angle_deg}° 回転しました", 1800)
    def _on_crop_selection_changed(self, has_valid):
        if has_valid and self.scene.current_tool == "crop":
            self.crop_bar.reposition()
            self.crop_bar.show()
            self.crop_bar.raise_()
        else:
            self.crop_bar.hide()
    def confirm_crop(self):
        if self.scene.crop_rect is not None and self.scene.crop_rect.width() >= 10 and self.scene.crop_rect.height() >= 10:
            self.apply_crop(QRectF(self.scene.crop_rect))
    def cancel_crop(self):
        self.scene.clear_crop_selection()
        self.crop_bar.hide()
        self.set_tool("select")
    def apply_crop(self, crop_rect):
        """指定範囲で背景画像と注釈を切り抜く（Undo完全対応）"""
        if self.scene.bg_item is None:
            return
        try:
            sr = self.scene.sceneRect()
            clamped = crop_rect.intersected(sr)
            x = int(round(clamped.left() - sr.left()))
            y = int(round(clamped.top() - sr.top()))
            w = max(10, int(round(clamped.width())))
            h = max(10, int(round(clamped.height())))

            bg = self.scene.bg_item.pixmap()
            x = max(0, min(bg.width() - 1, x))
            y = max(0, min(bg.height() - 1, y))
            w = min(bg.width() - x, w)
            h = min(bg.height() - y, h)
            if w < 10 or h < 10:
                return

            cropped_bg = bg.copy(x, y, w, h)
            for item in self.scene.annotation_items():
                item.moveBy(float(-x), float(-y))

            self.scene.bg_item.setPixmap(cropped_bg)
            self.scene.setSceneRect(QRectF(cropped_bg.rect()))
            self.scene.original_image_rect = QRectF(cropped_bg.rect())
            self.scene.prune_outside_annotations()
            self.scene.clear_crop_selection()
            self.crop_bar.hide()
            self.scene.has_unsaved_changes = True
            self.scene.save_state("切り抜き")
            self.set_tool("select")
            self.fit_to_view()
            self.update_ui_state()
            self.show_toast(f"切り抜きました ({w} × {h} px)")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"切り抜き処理中にエラーが発生しました。\n{e}")
    def _load_pixmap_from_any_path(self, file_path):
        """画像ファイルまたはPDF指定ページをQPixmapとして読み込む"""
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".pdf":
            doc = _get_pymupdf().open(file_path)
            try:
                if doc.needs_pass:
                    pw, ok = QInputDialog.getText(
                        self, "パスワード保護されたPDF", "PDFのパスワードを入力してください:",
                        QLineEdit.EchoMode.Password,
                    )
                    if not ok or not doc.authenticate(pw):
                        return QPixmap()
                if len(doc) == 0:
                    return QPixmap()
                page_num = 0
                if len(doc) > 1:
                    val, ok = QInputDialog.getInt(
                        self, "ページ選択", f"連結するPDFのページ番号を入力してください (1〜{len(doc)}):",
                        1, 1, len(doc), 1,
                    )
                    if not ok:
                        return QPixmap()
                    page_num = val - 1
                return render_pdf_page_to_pixmap(doc.load_page(page_num))
            finally:
                doc.close()
        img = load_qimage_any(file_path, page_index=0)
        return QPixmap.fromImage(img) if not img.isNull() else QPixmap()
    def stitch_canvas_image(self):
        """現在のキャンバスにもう1枚の画像を左右または上下に並べて連結する（Undo完全対応）"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "先に1枚目となる画像やPDFを開くか画面撮影を行ってください。")
            return
        if not self._ensure_single_page_for_canvas_op("画像を並べて連結"):
            return

        dlg = StitchImageDialog(self, default_dir=self.current_dir)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        opts = dlg.get_options()
        if opts["use_clipboard"]:
            second_pix = opts["clip_pixmap"]
        else:
            second_pix = self._load_pixmap_from_any_path(opts["file_path"])

        if second_pix is None or second_pix.isNull():
            QMessageBox.warning(self, "エラー", "2枚目の画像を読み込めませんでした。")
            return

        try:
            first_pix = self.scene.bg_item.pixmap()
            w1, h1 = first_pix.width(), first_pix.height()
            w2, h2 = second_pix.width(), second_pix.height()
            direction = opts["direction"]
            gap = int(opts["gap"])
            is_horizontal = direction in ("right", "left")

            if opts["match_size"]:
                if is_horizontal and h2 > 0 and h2 != h1:
                    second_pix = second_pix.scaledToHeight(h1, Qt.TransformationMode.SmoothTransformation)
                elif (not is_horizontal) and w2 > 0 and w2 != w1:
                    second_pix = second_pix.scaledToWidth(w1, Qt.TransformationMode.SmoothTransformation)
                if second_pix.isNull():
                    raise RuntimeError("2枚目の画像のリサイズに失敗しました。")
                w2, h2 = second_pix.width(), second_pix.height()

            if is_horizontal:
                total_w = max(1, w1 + gap + w2)
                total_h = max(1, h1, h2)
                y1 = (total_h - h1) // 2
                y2 = (total_h - h2) // 2
                if direction == "right":
                    x1, x2 = 0, w1 + gap
                else:
                    x2, x1 = 0, w2 + gap
            else:
                total_w = max(1, w1, w2)
                total_h = max(1, h1 + gap + h2)
                x1 = (total_w - w1) // 2
                x2 = (total_w - w2) // 2
                if direction == "bottom":
                    y1, y2 = 0, h1 + gap
                else:
                    y2, y1 = 0, h2 + gap

            bg_fill = self.scene.current_brush_color if self.scene.use_fill else QColor(Qt.GlobalColor.white)
            combined = QPixmap(total_w, total_h)
            if combined.isNull():
                raise RuntimeError("連結キャンバスの作成に失敗しました（画像サイズが大きすぎる可能性があります）。")
            combined.fill(bg_fill)

            painter = QPainter(combined)
            try:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.drawPixmap(x1, y1, first_pix)
                painter.drawPixmap(x2, y2, second_pix)
            finally:
                painter.end()

            for item in self.scene.annotation_items():
                item.moveBy(float(x1), float(y1))

            self.scene.bg_item.setPixmap(combined)
            self.scene.setSceneRect(QRectF(combined.rect()))
            self.scene.original_image_rect = QRectF(combined.rect())

            if opts["add_labels"]:
                sf = max(0.85, min(2.2, min(total_w, total_h) / 720.0))
                if direction in ("right", "bottom"):
                    pos_before = QPointF(x1 + 54.0 * sf, y1 + 30.0 * sf)
                    pos_after = QPointF(x2 + 50.0 * sf, y2 + 30.0 * sf)
                else:
                    pos_before = QPointF(x2 + 54.0 * sf, y2 + 30.0 * sf)
                    pos_after = QPointF(x1 + 50.0 * sf, y1 + 30.0 * sf)
                b_item = LabelStampItem("Before", bg_color="#1565C0", text_color="#FFFFFF", scale_factor=sf)
                b_item.setPos(pos_before)
                b_item.setZValue(self.scene.get_next_z_value())
                self.scene.addItem(b_item)

                a_item = LabelStampItem("After", bg_color="#2E7D32", text_color="#FFFFFF", scale_factor=sf)
                a_item.setPos(pos_after)
                a_item.setZValue(self.scene.get_next_z_value())
                self.scene.addItem(a_item)

            self.scene.update_margin_handles()
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.fit_to_view()
            self.show_toast(f"2枚の画像を連結しました ({total_w} × {total_h} px)")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"画像の連結処理中にエラーが発生しました。\n{e}")
    def add_canvas_frame_and_shadow(self):
        """現在のキャンバス外周に見やすい枠線・立体ドロップシャドウを追加する（Undo完全対応）"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "先に画像やPDFを開くか画面撮影を行ってください。")
            return
        if not self._ensure_single_page_for_canvas_op("外周に枠線・ドロップシャドウを追加"):
            return

        dlg = CanvasFrameDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        has_border, has_shadow, pad, rounded = dlg.get_values()
        try:
            src_pix = self.scene.bg_item.pixmap()
            w, h = src_pix.width(), src_pix.height()
            new_w = w + pad * 2
            new_h = h + pad * 2
            rad = 8.0 if rounded else 0.0

            out_pix = QPixmap(new_w, new_h)
            if out_pix.isNull():
                raise RuntimeError("装飾キャンバスの作成に失敗しました（画像サイズが大きすぎる可能性があります）。")
            out_pix.fill(QColor(Qt.GlobalColor.white))

            if has_shadow and pad > 0:
                # 黒シルエットを多段バイリニアぼかしで滑らかな自然ドロップシャドウに変換
                shadow_canvas = QPixmap(new_w, new_h)
                if shadow_canvas.isNull():
                    raise RuntimeError("影描画用キャンバスの作成に失敗しました。")
                shadow_canvas.fill(QColor(Qt.GlobalColor.white))
                sp = QPainter(shadow_canvas)
                try:
                    sp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    sp.setPen(Qt.PenStyle.NoPen)
                    sp.setBrush(QBrush(QColor(15, 23, 42, 115)))
                    shadow_rect = QRectF(float(pad), float(pad) + max(2.0, pad * 0.16), float(w), float(h))
                    if rad > 0.0:
                        sp.drawRoundedRect(shadow_rect, rad, rad)
                    else:
                        sp.drawRect(shadow_rect)
                finally:
                    sp.end()
                out_pix = create_blur_pixmap(shadow_canvas, strength=max(8, int(round(pad * 0.65))))

            painter = QPainter(out_pix)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

                img_rect = QRectF(float(pad), float(pad), float(w), float(h))
                clip_path = QPainterPath()
                if rad > 0.0:
                    clip_path.addRoundedRect(img_rect, rad, rad)
                else:
                    clip_path.addRect(img_rect)

                painter.save()
                painter.setClipPath(clip_path)
                painter.drawPixmap(img_rect, src_pix, QRectF(src_pix.rect()))
                painter.restore()

                if has_border:
                    border_pen = QPen(QColor("#CBD5E1"), 1.5)
                    painter.setPen(border_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    inset = img_rect.adjusted(0.75, 0.75, -0.75, -0.75)
                    if rad > 0.0:
                        painter.drawRoundedRect(inset, rad, rad)
                    else:
                        painter.drawRect(inset)
            finally:
                painter.end()

            if pad != 0:
                for item in self.scene.annotation_items():
                    item.moveBy(float(pad), float(pad))

            self.scene.bg_item.setPixmap(out_pix)
            self.scene.setSceneRect(QRectF(out_pix.rect()))
            self.scene.original_image_rect = QRectF(out_pix.rect())
            self.scene.update_margin_handles()
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.fit_to_view()
            self.show_toast("外周に枠線・ドロップシャドウを追加しました")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"外周装飾の追加中にエラーが発生しました。\n{e}")
    def start_screen_capture(self, insert_as_annotation=False):
        """ウィンドウを一時的に隠してデスクトップ画面の任意範囲を撮影する"""
        if self._is_closing or not _is_qt_alive(self):
            return
        if insert_as_annotation and self.scene.bg_item is None:
            insert_as_annotation = False

        self._capture_insert_mode = insert_as_annotation
        self._capture_was_maximized = self.isMaximized()
        self.hide()
        QApplication.processEvents()
        QTimer.singleShot(280, self._launch_capture_overlay)
    def _launch_capture_overlay(self):
        if self._is_closing or not _is_qt_alive(self):
            return
        if _is_qt_alive(getattr(self, "_capture_overlay", None)):
            self._capture_overlay.close()
            self._capture_overlay.deleteLater()
            self._capture_overlay = None
        try:
            screens = QGuiApplication.screens()
            if not screens:
                self._restore_after_capture()
                QMessageBox.warning(self, "エラー", "画面の取得に失敗しました。")
                return
            target_screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen() or screens[0]
            init_idx = screens.index(target_screen) if target_screen in screens else 0
            self._capture_overlay = ScreenCaptureOverlay(screens, initial_index=init_idx)
            if self._capture_overlay.full_pixmap.isNull():
                self._capture_overlay.deleteLater()
                self._capture_overlay = None
                self._restore_after_capture()
                QMessageBox.warning(self, "エラー", "スクリーンショットの取得に失敗しました。")
                return
            self._capture_overlay.captured.connect(self._on_capture_finished)
            self._capture_overlay.show()
            self._capture_overlay.raise_()
            self._capture_overlay.activateWindow()
        except Exception as e:
            self._restore_after_capture()
            QMessageBox.critical(self, "エラー", f"画面撮影の開始に失敗しました。\n{e}")
    def _restore_after_capture(self):
        if self._is_closing or not _is_qt_alive(self):
            return
        if self._capture_was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
    def _on_capture_finished(self, pixmap):
        overlay = self._capture_overlay
        if overlay is not None and getattr(overlay, "last_capture_rect", None) is not None and pixmap is not None and not pixmap.isNull():
            self._last_capture_rect = QRect(overlay.last_capture_rect)
            self._last_capture_screen_index = int(getattr(overlay, "last_capture_screen_index", 0))
        self._capture_overlay = None
        self._restore_after_capture()
        if pixmap is None or pixmap.isNull():
            return
        if self._capture_insert_mode and self.scene.bg_item is not None:
            self._insert_pixmap_annotation(pixmap)
            self.show_toast("撮影した画像を注釈として挿入しました")
        else:
            self._prepare_tab_for_new_document()
            self._load_pixmap_as_new_canvas(pixmap, "screenshot")
            self.show_toast(f"画面を撮影しました ({pixmap.width()} × {pixmap.height()} px)")
    def recapture_last_region(self):
        """直前に撮影したモニター・範囲をそのまま再撮影する"""
        if self._is_closing or not _is_qt_alive(self):
            return
        rect = getattr(self, "_last_capture_rect", None)
        if rect is None or rect.isEmpty():
            QMessageBox.information(
                self, "案内",
                "まだ画面撮影の範囲が記録されていません。\n先に「📸 撮影」（Ctrl+Shift+A）で撮影範囲を指定してください。"
            )
            return
        self._capture_was_maximized = self.isMaximized()
        self.hide()
        QApplication.processEvents()
        QTimer.singleShot(280, self._execute_recapture_last_region)
    def _execute_recapture_last_region(self):
        if self._is_closing or not _is_qt_alive(self):
            return
        pixmap = None
        try:
            screens = QGuiApplication.screens()
            rect = getattr(self, "_last_capture_rect", None)
            idx = int(getattr(self, "_last_capture_screen_index", 0))
            if screens and rect is not None and not rect.isEmpty():
                scr = screens[idx] if 0 <= idx < len(screens) else (QGuiApplication.primaryScreen() or screens[0])
                full = scr.grabWindow(0)
                if not full.isNull():
                    clipped = rect.intersected(full.rect())
                    if not clipped.isEmpty():
                        pixmap = full.copy(clipped)
                        pixmap.setDevicePixelRatio(1.0)
        except Exception as e:
            self._restore_after_capture()
            QMessageBox.warning(self, "再撮影エラー", f"再撮影に失敗しました。\n{e}")
            return
        self._restore_after_capture()
        if pixmap is None or pixmap.isNull():
            QMessageBox.warning(self, "再撮影エラー", "直前の撮影範囲を取得できませんでした。")
            return
        self._prepare_tab_for_new_document()
        self._load_pixmap_as_new_canvas(pixmap, "screenshot")
        self.show_toast(f"直前の範囲を再撮影しました ({pixmap.width()} × {pixmap.height()} px)")
    def apply_margin(self, top, bottom, left, right, color):
        """余白を作成・削減して背景画像に適用し、既存の注釈をシフトして位置を補正する"""
        if self.scene.bg_item is None:
            return
        try:
            current_bg_pixmap = self.scene.bg_item.pixmap()
            orig_w = current_bg_pixmap.width()
            orig_h = current_bg_pixmap.height()

            new_w = max(10, orig_w + left + right)
            new_h = max(10, orig_h + top + bottom)

            new_pixmap = QPixmap(new_w, new_h)
            new_pixmap.fill(color)

            src_x = -left if left < 0 else 0
            src_y = -top if top < 0 else 0
            src_w = max(1, orig_w - (-left if left < 0 else 0) - (-right if right < 0 else 0))
            src_h = max(1, orig_h - (-top if top < 0 else 0) - (-bottom if bottom < 0 else 0))

            dest_x = left if left >= 0 else 0
            dest_y = top if top >= 0 else 0

            painter = QPainter(new_pixmap)
            try:
                painter.drawPixmap(dest_x, dest_y, current_bg_pixmap, src_x, src_y, src_w, src_h)
            finally:
                painter.end()

            for item in self.scene.annotation_items():
                item.moveBy(float(left), float(top))

            self.scene.bg_item.setPixmap(new_pixmap)
            self.scene.setSceneRect(QRectF(new_pixmap.rect()))

            if not self.scene.original_image_rect.isEmpty():
                self.scene.original_image_rect.translate(float(left), float(top))

            if left < 0 or right < 0 or top < 0 or bottom < 0:
                self.scene.prune_outside_annotations()

            self.scene.update_margin_handles()
            self.scene.has_unsaved_changes = True
            self.scene.save_state()
            self.fit_to_view()

        except Exception as e:
            QMessageBox.critical(self, "エラー", f"余白追加・削減の実行中にエラーが発生しました。\n{e}")
    def _render_scene_region_to_image(self, scene, rect, bg_fill_color):
        """指定シーンの任意矩形をハンドル・選択枠・グリッドなしで安全にQImageへ書き出す"""
        w = max(1, round(rect.width()))
        h = max(1, round(rect.height()))

        prev_selected = list(scene.selectedItems())
        prev_export = scene._is_exporting
        prev_blocked = scene.signalsBlocked()
        scene.blockSignals(True)
        try:
            scene.clearSelection()
            scene.set_margin_handles_visible(False)
            scene._is_exporting = True
            image = QImage(w, h, QImage.Format.Format_ARGB32)
            image.fill(bg_fill_color)
            painter = QPainter(image)
            try:
                painter.setRenderHints(
                    QPainter.RenderHint.Antialiasing
                    | QPainter.RenderHint.SmoothPixmapTransform
                    | QPainter.RenderHint.TextAntialiasing
                )
                scene.render(painter, QRectF(0, 0, w, h), rect)
            finally:
                painter.end()
        finally:
            scene._is_exporting = prev_export
            scene.set_margin_handles_visible(True)
            for it in prev_selected:
                if it.scene() is scene:
                    it.setSelected(True)
            scene.blockSignals(prev_blocked)
            scene.invalidate_handles()
        return image
    def _render_scene_to_image(self, scene, bg_fill_color):
        """指定シーンをハンドル・選択枠・グリッドなしで高画質にQImageへ書き出す"""
        return self._render_scene_region_to_image(scene, scene.sceneRect(), bg_fill_color)
    def _render_state_to_image(self, state, bg_fill_color):
        """退避されたPDFページ状態をオフスクリーンシーンで高画質にQImageへ書き出す"""
        temp_scene = AnnotationScene()
        temp_scene.restore_scene_state(state)
        return self._render_scene_to_image(temp_scene, bg_fill_color)
    def copy_canvas_to_clipboard(self):
        """注釈済みの完成画像をそのままクリップボードにコピーする（連続スクロール中は現在ページのみ）"""
        tab = self._active_doc_tab
        rect = self.scene.sceneRect()
        if tab is not None and tab.is_continuous_active and tab.continuous_page_rects:
            cur = max(0, min(len(tab.continuous_page_rects) - 1, tab.current_pdf_page))
            self._ensure_continuous_visible_pages(tab)
            rect = tab.continuous_page_rects[cur]
        if rect.isEmpty() or rect.width() <= 0 or rect.height() <= 0:
            QMessageBox.warning(self, "エラー", "コピーする内容がありません。")
            return
        self._commit_pending_property_state()
        image = self._render_scene_region_to_image(self.scene, rect, Qt.GlobalColor.white)
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setImage(image)
            self._clipboard_source = "system"
            self._has_system_clipboard_image = True
            if tab is not None and tab.is_continuous_active:
                self.show_toast(f"{tab.current_pdf_page + 1}ページ目の完成画像をクリップボードにコピーしました")
            else:
                self.show_toast("完成画像をクリップボードにコピーしました")
    def toggle_snap_guides(self, checked):
        """図形・文字移動時のスナップ吸着ガイド表示を切り替える"""
        enabled = bool(checked)
        for tab in self._tab_map.values():
            if _is_qt_alive(tab.scene):
                tab.scene.show_snap_guides = enabled
                if not enabled:
                    tab.scene.clear_snap_guides()
        self._update_app_settings({"show_snap_guides": enabled})
        self.show_toast("スナップガイドを表示します" if enabled else "スナップガイドをオフにしました", 1500)
    def set_autosave_enabled(self, checked):
        """作業中データの自動バックアップON/OFFを切り替える"""
        enabled = bool(checked)
        self.autosave_enabled = enabled
        self._update_app_settings({"autosave_enabled": enabled})
        if not enabled:
            from hmi_app.v31_backup import clear_autosave_snapshot
            clear_autosave_snapshot()
        self.show_toast("自動バックアップを有効にしました" if enabled else "自動バックアップをオフにしました", 1800)
    def group_selected_items(self):
        if self.scene is None:
            return
        if self.scene.group_selected_items():
            self.show_toast("選択した注釈をグループ化しました", 1600)
        else:
            self.show_toast("グループ化には2個以上の注釈を選択してください", 2000)
    def ungroup_selected_items(self):
        if self.scene is None:
            return
        if self.scene.ungroup_selected_items():
            self.show_toast("グループを解除しました", 1600)
        else:
            self.show_toast("グループ化された注釈が選択されていません", 2000)
    def copy_selected_style(self):
        """選択中の注釈（未選択時は現在の描画設定）の書式をコピーする"""
        if self.scene is None:
            return
        targets = self._property_target_items()
        item = targets[-1][0] if targets else None
        self._copied_style = extract_style_from_item(item, self.scene)
        self.show_toast("書式をコピーしました（Ctrl+Alt+V で他の注釈に貼り付け）", 1800)
    def paste_style_to_selected(self):
        """コピー済みの書式を選択注釈および現在の描画設定へ貼り付ける"""
        if self.scene is None:
            return
        style = getattr(self, "_copied_style", None)
        if not style:
            QMessageBox.information(self, "案内", "先に書式をコピーしてください（Ctrl+Alt+C）。")
            return
        self._commit_pending_property_state()
        apply_style_dict_to_items(style, self._property_target_items(), self.scene)
        self._sync_toolbar_from_active_scene()
        self.show_toast("書式を貼り付けました", 1500)
    def open_my_styles_dialog(self):
        """マイスタイル（お気に入り書式）管理・適用ダイアログを開く"""
        def _on_apply(style):
            self._commit_pending_property_state()
            apply_style_dict_to_items(style, self._property_target_items(), self.scene)
            self._sync_toolbar_from_active_scene()
            self.show_toast(f"スタイル「{style['name']}」を適用しました", 1600)

        def _on_changed(new_list):
            self.my_styles = list(new_list)
            self._update_app_settings({"my_styles": list(self.my_styles)})

        dlg = MyStylesDialog(
            self,
            styles=getattr(self, "my_styles", []),
            current_style_factory=lambda name: extract_style_from_scene(self.scene, name=name),
            on_apply=_on_apply,
            on_changed=_on_changed,
        )
        dlg.exec()
    def _ensure_canvas_for_overlay(self):
        if self.scene.bg_item is None:
            blank = QPixmap(1280, 720)
            blank.fill(Qt.GlobalColor.white)
            self._load_pixmap_as_new_canvas(blank, "canvas")
    def open_saved_stamps_dialog(self):
        """署名・はんこ画像の登録・押印ダイアログを開く"""
        def _on_insert(pm):
            self._ensure_canvas_for_overlay()
            self._insert_pixmap_annotation(pm)
            self.show_toast("署名・はんこ画像を配置しました", 1600)

        def _on_changed(new_list):
            self.saved_stamps = list(new_list)
            self._update_app_settings({"saved_stamps": list(self.saved_stamps)})

        dlg = SavedStampsDialog(
            self,
            stamps=getattr(self, "saved_stamps", []),
            on_insert=_on_insert,
            on_changed=_on_changed,
        )
        dlg.exec()
    def open_date_stamp_dialog(self):
        """確認印・検印などの日付印を作成して配置する"""
        dlg = DateStampDialog(self, initial_color=self.scene.current_pen_color)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        pm, target_sz = dlg.build_pixmap()
        if pm.isNull():
            return
        self._ensure_canvas_for_overlay()
        view_rect = self.view.viewport().rect()
        scene_pos = self.view.mapToScene(view_rect.center())
        item = CustomPixmapItem(pm, QRectF(0.0, 0.0, target_sz, target_sz))
        item.setPos(scene_pos - QPointF(target_sz * 0.5, target_sz * 0.5))
        item.setZValue(self.scene.get_next_z_value())
        self.scene.addItem(item)
        self.scene.clearSelection()
        item.setSelected(True)
        self.scene.has_unsaved_changes = True
        self.scene.save_state()
        self.set_tool("select")
        self.show_toast("日付印を配置しました", 1600)
    def open_watermark_dialog(self):
        """現在ページまたは複数ページ全体へ半透明透かしを追加する"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "先に画像やPDFを開くか新規キャンバスを作成してください。")
            return
        tab = self._active_doc_tab
        total = tab.total_page_count() if tab is not None else 0
        dlg = WatermarkDialog(self, has_multi_pages=(total > 1))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        opts = dlg.get_options()
        self._commit_pending_property_state()

        if opts["all_pages"] and tab is not None and total > 1:
            was_cont = tab.is_continuous_active
            self._stash_current_pdf_page_state()
            if was_cont:
                self._exit_continuous_mode(tab)
            for p_idx in range(total):
                if p_idx not in tab.pdf_page_states:
                    if tab.current_pdf_doc is not None and p_idx < len(tab.current_pdf_doc):
                        bg_pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(p_idx))
                    else:
                        continue
                    pr = QRectF(bg_pix.rect())
                    tab.pdf_page_states[p_idx] = {
                        "items": [],
                        "bg_pixmap": bg_pix,
                        "bg_rect": pr,
                        "original_image_rect": QRectF(pr),
                        "next_stamp_number": 1,
                    }
                st = tab.pdf_page_states[p_idx]
                bg_pix = st.get("bg_pixmap")
                if not isinstance(bg_pix, QPixmap) or bg_pix.isNull():
                    continue
                wm_pm = render_watermark_pixmap(
                    opts["text"],
                    (bg_pix.width(), bg_pix.height()),
                    opts["color"],
                    opacity_pct=opts["opacity_pct"],
                    angle=opts["angle"],
                    font_size=opts["font_size"],
                    tiled=opts["tiled"],
                )
                tmp = AnnotationScene()
                tmp.restore_scene_state(st)
                wm_item = CustomPixmapItem(wm_pm, QRectF(0.0, 0.0, float(bg_pix.width()), float(bg_pix.height())))
                wm_item.setPos(QPointF(0.0, 0.0))
                wm_item.setZValue(0.2)
                tmp.addItem(wm_item)
                tab.pdf_page_states[p_idx] = tmp.get_scene_state()
                tab.pdf_modified_pages.add(p_idx)
            self.load_pdf_page()
            if was_cont and self.pdf_nav_wheel_mode == "continuous":
                self._enter_continuous_mode(tab)
            tab.scene.has_unsaved_changes = True
            self.update_ui_state()
            self.show_toast(f"全 {total} ページに透かしを追加しました", 2200)
            return

        # 単一ページ / 現在表示中のページ
        rect = self.scene.sceneRect()
        if tab is not None and tab.is_continuous_active and tab.continuous_page_rects:
            cur = max(0, min(len(tab.continuous_page_rects) - 1, tab.current_pdf_page))
            rect = tab.continuous_page_rects[cur]
        wm_pm = render_watermark_pixmap(
            opts["text"],
            (rect.width(), rect.height()),
            opts["color"],
            opacity_pct=opts["opacity_pct"],
            angle=opts["angle"],
            font_size=opts["font_size"],
            tiled=opts["tiled"],
        )
        wm_item = CustomPixmapItem(wm_pm, QRectF(0.0, 0.0, rect.width(), rect.height()))
        wm_item.setPos(rect.topLeft())
        wm_item.setZValue(0.2)
        self.scene.addItem(wm_item)
        self.scene.clearSelection()
        wm_item.setSelected(True)
        self.scene.has_unsaved_changes = True
        self.scene.save_state()
        self.set_tool("select")
        self.show_toast(f"透かし「{opts['text']}」を追加しました", 1800)
    def auto_crop_document_margins(self):
        """外周の白余白やスキャン黒枠をnumpyで自動検出し、Undo対応で切り抜く"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "先に画像やPDFを開いてください。")
            return
        if not self._ensure_single_page_for_canvas_op("余白を自動トリミング"):
            return
        rect = auto_crop_document_margins_rect(self.scene.bg_item.pixmap().toImage())
        if rect is None:
            self.show_toast("切り抜ける余白は見つかりませんでした", 2000)
            return
        self.apply_crop(rect)
        self.show_toast(f"余白を自動トリミングしました ({int(round(rect.width()))} × {int(round(rect.height()))} px)", 2200)

    def _build_pdf_rect_item(self, bg_pix, clipped, kind, mode, pen_col, marker_col):
        """PDF上の1矩形に対するマーカー・下線・取消線・目隠しアイテムを生成する共通ヘルパー"""
        item = None
        if kind == "marker":
            pad_r = clipped.adjusted(-1.0, -1.0, 1.0, 1.0).intersected(QRectF(bg_pix.rect()))
            item = CustomRectItem(QRectF(0.0, 0.0, pad_r.width(), pad_r.height()), QPen(Qt.PenStyle.NoPen))
            item.setBrush(QBrush(marker_col))
            item.setPos(pad_r.topLeft())
        elif kind in ("underline", "strike"):
            y_pos = clipped.bottom() - 1.0 if kind == "underline" else clipped.center().y()
            l_pen = QPen(pen_col, max(2.0, clipped.height() * 0.11))
            l_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            item = CustomLineItem(QLineF(clipped.left(), y_pos, clipped.right(), y_pos), l_pen)
        elif mode in ("black", "white"):
            col = QColor(Qt.GlobalColor.black if mode == "black" else Qt.GlobalColor.white)
            item = CustomRectItem(QRectF(0.0, 0.0, clipped.width(), clipped.height()), QPen(Qt.PenStyle.NoPen))
            item.setBrush(QBrush(col))
            item.setPos(clipped.topLeft())
        else:
            aligned = clipped.toAlignedRect().intersected(bg_pix.rect())
            if aligned.isEmpty():
                return None
            sub = bg_pix.copy(aligned)
            if sub.isNull():
                return None
            fx = create_blur_pixmap(sub, strength=14) if mode == "blur" else create_mosaic_pixmap(sub, block_size=12)
            if fx.isNull():
                return None
            item = CustomPixmapItem(fx, QRectF(0.0, 0.0, clipped.width(), clipped.height()))
            item.setPos(clipped.topLeft())
        if item is not None:
            item.setData(2, kind)
        return item

    def _apply_pdf_rects_annotation(self, page_rects, kind, *, mode="mosaic", state_label=""):
        """(page_idx, page_local_rect) 群へマーカー・下線・取消線・目隠しを一括追加する（単頁/連続・Undo完全対応）"""
        tab = self._active_doc_tab
        if tab is None or tab.current_pdf_doc is None or not page_rects:
            return 0
        self._commit_pending_property_state()

        grouped = {}
        for p_idx, rc in page_rects:
            grouped.setdefault(int(p_idx), []).append(QRectF(rc))

        pen_col = QColor(self.scene.current_pen_color) if self.scene is not None else QColor("#E53935")
        marker_col = QColor(255, 235, 59, 115)
        applied_count = 0

        # 連続スクロールモード中はシーンへ直接追加（画面チラつき・スクロール飛びなし・Ctrl+Z完全対応）
        if tab.is_continuous_active and tab.continuous_page_rects:
            base_z = tab.scene.get_next_z_value()
            z_off = 0
            bg_items = getattr(tab.scene, "continuous_page_bg_items", [])
            for p_idx, rects in grouped.items():
                if not (0 <= p_idx < len(tab.current_pdf_doc)) or p_idx >= len(tab.continuous_page_rects):
                    continue
                pr = tab.continuous_page_rects[p_idx]
                bg_pix = None
                if p_idx < len(bg_items) and bg_items[p_idx] is not None:
                    cand = bg_items[p_idx].pixmap()
                    if not cand.isNull():
                        bg_pix = cand
                if bg_pix is None:
                    bg_pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(p_idx))
                if bg_pix is None or bg_pix.isNull():
                    continue
                page_bounds = QRectF(0.0, 0.0, float(bg_pix.width()), float(bg_pix.height()))
                page_added = False
                for rc in rects:
                    clipped = rc.intersected(page_bounds)
                    if clipped.width() < 2.0 or clipped.height() < 2.0:
                        continue
                    item = self._build_pdf_rect_item(bg_pix, clipped, kind, mode, pen_col, marker_col)
                    if item is None:
                        continue
                    item.moveBy(pr.left(), pr.top())
                    item.setZValue(base_z + z_off)
                    z_off += 1
                    tab.scene.addItem(item)
                    applied_count += 1
                    page_added = True
                if page_added:
                    tab.pdf_modified_pages.add(p_idx)
            if applied_count > 0:
                tab.scene.has_unsaved_changes = True
                tab.scene.save_state(state_label or "PDF注釈の追加")
                self.update_ui_state()
            return applied_count

        # 単ページ表示モード: 現在ページはシーンへ直接追加（Undo完全対応）、他ページはpdf_page_statesへ反映
        cur_p = tab.current_pdf_page
        cur_page_added = False
        for p_idx, rects in grouped.items():
            if not (0 <= p_idx < len(tab.current_pdf_doc)):
                continue
            if p_idx == cur_p and tab.scene.bg_item is not None and not tab.scene.bg_item.pixmap().isNull():
                bg_pix = tab.scene.bg_item.pixmap()
                page_bounds = QRectF(bg_pix.rect())
                base_z = tab.scene.get_next_z_value()
                z_off = 0
                for rc in rects:
                    clipped = rc.intersected(page_bounds)
                    if clipped.width() < 2.0 or clipped.height() < 2.0:
                        continue
                    item = self._build_pdf_rect_item(bg_pix, clipped, kind, mode, pen_col, marker_col)
                    if item is None:
                        continue
                    item.setZValue(base_z + z_off)
                    z_off += 1
                    tab.scene.addItem(item)
                    applied_count += 1
                    cur_page_added = True
                if cur_page_added:
                    tab.pdf_modified_pages.add(p_idx)
                continue

            if p_idx not in tab.pdf_page_states:
                bg_pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(p_idx))
                pr = QRectF(bg_pix.rect())
                tab.pdf_page_states[p_idx] = {
                    "items": [],
                    "bg_pixmap": bg_pix,
                    "bg_rect": pr,
                    "original_image_rect": QRectF(pr),
                    "next_stamp_number": 1,
                }
            st = tab.pdf_page_states[p_idx]
            bg_pix = st.get("bg_pixmap")
            if not isinstance(bg_pix, QPixmap) or bg_pix.isNull():
                continue
            tmp = AnnotationScene()
            tmp.restore_scene_state(st)
            base_z = tmp.get_next_z_value()
            z_off = 0
            page_added = False
            for rc in rects:
                clipped = rc.intersected(QRectF(bg_pix.rect()))
                if clipped.width() < 2.0 or clipped.height() < 2.0:
                    continue
                item = self._build_pdf_rect_item(bg_pix, clipped, kind, mode, pen_col, marker_col)
                if item is None:
                    continue
                item.setZValue(base_z + z_off)
                z_off += 1
                tmp.addItem(item)
                applied_count += 1
                page_added = True
            if page_added:
                tab.pdf_page_states[p_idx] = tmp.get_scene_state()
                tab.pdf_modified_pages.add(p_idx)

        if cur_page_added:
            tab.scene.has_unsaved_changes = True
            tab.scene.save_state(state_label or "PDF注釈の追加")
        elif applied_count > 0:
            tab.scene.has_unsaved_changes = True
        if applied_count > 0:
            self.update_ui_state()
        return applied_count

    def annotate_pdf_text_selection(self, kind, mode="mosaic"):
        """PDF文字選択（X）で選択中の範囲へ1クリックでマーカー・下線・取消線・目隠しを追加する"""
        if self.scene is None or not self.scene.has_pdf_text_selection():
            return
        page_rects = self.scene.get_selected_pdf_page_rects()
        if not page_rects:
            return
        label_map = {
            "marker": ("PDFマーカー", "蛍光マーカーを引きました"),
            "underline": ("PDF下線", "下線を引きました"),
            "strike": ("PDF取消線", "取り消し線を引きました"),
            "redact": ("PDF目隠し", "目隠しを追加しました"),
        }
        st_lbl, msg = label_map.get(kind, ("PDF注釈", "注釈を追加しました"))
        self.scene.clear_pdf_text_selection()
        cnt = self._apply_pdf_rects_annotation(page_rects, kind, mode=mode, state_label=st_lbl)
        if cnt > 0:
            self.show_toast(f"選択箇所へ{msg}（{cnt} 箇所 / 再選択して「削除」または Ctrl+Z で消せます）", 2600)

    def delete_pdf_text_selection_annotations(self):
        """PDF文字選択範囲と重なるマーカー・下線・取消線・目隠しをUndo対応で削除する"""
        if self.scene is None or not self.scene.has_pdf_text_selection():
            return 0
        self._commit_pending_property_state()
        cnt, counts = self.scene.delete_pdf_text_annotations_in_selection()
        if cnt > 0:
            self.update_ui_state()
            detail = self._format_pdf_anno_counts(counts)
            self.show_toast(f"選択箇所の注釈を削除しました（{detail or f'{cnt} 件'} / Ctrl+Z で戻せます）", 2400)
        return cnt

    def annotate_pdf_search_matches(self, kind, mode="mosaic"):
        """PDF検索バー（Ctrl+F）で一致した全箇所へ一括でマーカーまたは目隠しを適用する"""
        matches = list(getattr(self, "_pdf_search_matches", []))
        if not matches:
            return
        st_lbl = "検索結果一括マーカー" if kind == "marker" else "検索結果一括目隠し"
        cnt = self._apply_pdf_rects_annotation(matches, kind, mode=mode, state_label=st_lbl)
        if cnt > 0:
            action_txt = "蛍光マーカー" if kind == "marker" else "目隠し"
            self.show_toast(f"検索ヒット {cnt} 箇所すべてに{action_txt}を適用しました（Ctrl+Z で戻せます）", 2600)

    def open_document_enhance_dialog(self):
        """書類・写真の明るさ/コントラスト/シャープ/影除去/白黒/傾き/余白カットを補正する（Undo・PDF全頁対応）"""
        if self.scene.bg_item is None:
            QMessageBox.information(self, "案内", "先に画像やPDFを開いてください。")
            return
        tab = self._active_doc_tab
        total_pages = self._total_page_count()
        if not self._ensure_single_page_for_canvas_op("書類を見やすく補正"):
            return
        dlg = DocumentEnhanceDialog(self, self.scene.bg_item.pixmap(), total_pages=total_pages)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        params = dlg.get_params()
        want_crop = dlg.want_auto_crop()
        apply_all = dlg.want_apply_all_pages()

        if apply_all and tab is not None and tab.current_pdf_doc is not None and total_pages > 1:
            self._commit_pending_property_state()
            self._stash_current_pdf_page_state()
            prog = create_progress_dialog(self, "全ページ補正中", "PDFの全ページへ書類補正を適用しています...", total_pages)
            done_pages = 0
            try:
                for p_idx in range(total_pages):
                    prog.setLabelText(f"書類補正を適用中... ({p_idx + 1} / {total_pages} ページ)")
                    prog.setValue(p_idx)
                    QApplication.processEvents()
                    if prog.wasCanceled():
                        break
                    if p_idx not in tab.pdf_page_states:
                        bg_pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(p_idx))
                        pr = QRectF(bg_pix.rect())
                        tab.pdf_page_states[p_idx] = {
                            "items": [], "bg_pixmap": bg_pix,
                            "bg_rect": pr, "original_image_rect": QRectF(pr),
                            "next_stamp_number": 1,
                        }
                    st = tab.pdf_page_states[p_idx]
                    bg_pix = st.get("bg_pixmap")
                    if not isinstance(bg_pix, QPixmap) or bg_pix.isNull():
                        continue
                    out_img = enhance_document_qimage(bg_pix.toImage(), **params)
                    if want_crop:
                        cr = auto_crop_document_margins_rect(out_img)
                        if cr is not None:
                            out_img = out_img.copy(cr.toAlignedRect())
                    new_pm = QPixmap.fromImage(out_img)
                    if not new_pm.isNull():
                        st = dict(st)
                        st["bg_pixmap"] = new_pm
                        st["bg_rect"] = QRectF(new_pm.rect())
                        st["original_image_rect"] = QRectF(new_pm.rect())
                        tab.pdf_page_states[p_idx] = st
                        tab.pdf_modified_pages.add(p_idx)
                        done_pages += 1
            finally:
                prog.close()
            tab.pdf_thumbnail_cache.clear()
            self.load_pdf_page()
            self.scene.has_unsaved_changes = True
            self.scene.save_state("全ページ書類補正")
            self.update_ui_state()
            self.show_toast(f"{done_pages} ページに書類補正を適用しました", 2400)
            return

        out_pix = dlg.render_full_pixmap()
        if out_pix.isNull():
            return
        self.scene.bg_item.setPixmap(out_pix)
        if want_crop:
            cr = auto_crop_document_margins_rect(out_pix.toImage())
            if cr is not None:
                self.apply_crop(cr)
                self.show_toast("書類補正と余白自動カットを適用しました（Ctrl+Z で戻せます）", 2200)
                return
        self.scene.has_unsaved_changes = True
        self.scene.save_state("書類補正")
        self.update_ui_state()
        self.show_toast("書類・画像の補正を適用しました（Ctrl+Z で戻せます）", 2200)
    def open_dimension_scale_dialog(self):
        """寸法・計測線の基準縮尺（px → mm/cm/m）を設定する"""
        px_hint = 100.0
        for it in self.scene.selectedItems():
            if isinstance(it, DimensionItem) and it.line().length() >= 1.0:
                px_hint = it.line().length()
                break
        dlg = DimensionScaleDialog(
            self,
            current_px=px_hint,
            current_scale=getattr(self.scene, "dimension_scale", 1.0),
            current_unit=getattr(self.scene, "dimension_unit", "px"),
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        scale, unit = dlg.get_scale_and_unit()
        self.scene.dimension_scale = scale
        self.scene.dimension_unit = unit
        self.scene.update()
        self.scene.has_unsaved_changes = True
        self.scene.save_state()
        self.show_toast(f"寸法の単位を {unit} に設定しました", 1800)
    def open_sensitive_info_dialog(self):
        """テキスト付きPDFから個人情報・機密候補を検出して一括目隠しする"""
        tab = self._active_doc_tab
        if tab is None or tab.current_pdf_doc is None:
            QMessageBox.information(
                self, "案内",
                "この機能はテキスト情報を含むPDFファイルで使用できます。\n画像ファイルの場合は「モザイク (M)」や「ぼかし (U)」をご利用ください。"
            )
            return
        dlg = SensitiveInfoDialog(self, tab.current_pdf_doc)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        entries, mode = dlg.get_selected_redactions()
        if not entries:
            return
        page_rects = [(int(e["page"]), e["rect"]) for e in entries]
        applied_count = self._apply_pdf_rects_annotation(
            page_rects, "redact", mode=mode, state_label="個人情報一括目隠し"
        )
        if applied_count > 0:
            self.show_toast(f"{applied_count} 箇所に目隠し（{mode}）を適用しました（Ctrl+Z で戻せます）", 2400)

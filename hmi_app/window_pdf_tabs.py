"""複数タブ管理・並べ替え・複数ページPDF連続スクロール/ナビゲーション機能"""

import contextlib
import os
import shutil
import tempfile
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QAction, QActionGroup, QColor, QPixmap
from PyQt6.QtWidgets import QGraphicsView, QInputDialog, QMenu, QMessageBox
from hmi_app.constants import ALLOWED_PDF_NAV_WHEEL_MODES, LINE_TYPES, SHAPE_TYPES
from hmi_app.helpers import _calc_pdf_page_pixel_size, _is_qt_alive, _natural_sort_key, render_pdf_page_to_pixmap
from hmi_app.items import MagnifierItem, SpotlightItem
from hmi_app.view import CustomGraphicsView
from hmi_app.scene import AnnotationScene


class DocumentTab:
    """1つのタブごとに独立したキャンバス・注釈・PDF・保存状態を保持する管理クラス"""
    def __init__(self, scene, view):
        self.scene = scene
        self.view = view
        self.current_pdf_doc = None
        self.current_pdf_page = 0
        self.virtual_page_count = 0
        self.pdf_page_states = {}
        self.pdf_modified_pages = set()
        self.pdf_thumbnail_cache = {}
        self.is_continuous_active = False
        self.continuous_page_rects = []
        self.continuous_loaded_pages = set()
        self.continuous_page_signatures = {}
        self.current_filename = ""
        self.current_dir = ""
        self.current_ext = ""
        self.current_file_path = ""
        self.custom_title = ""
        self.confirm_overwrite_original = False
        self.overwrite_protected = False
        self.temp_source_path = ""

    def clear_continuous_meta(self):
        self.is_continuous_active = False
        self.continuous_page_rects = []
        self.continuous_loaded_pages.clear()
        self.continuous_page_signatures.clear()

    def total_page_count(self):
        if self.current_pdf_doc is not None and len(self.current_pdf_doc) > 0:
            return len(self.current_pdf_doc)
        if self.virtual_page_count > 1:
            return self.virtual_page_count
        return 0

    def has_any_unsaved_changes(self):
        return self.scene.has_unsaved_changes or bool(self.pdf_modified_pages)

    def is_empty(self):
        return (
            self.scene.bg_item is None
            and not self.current_file_path
            and not self.custom_title
            and not self.has_any_unsaved_changes()
            and self.current_pdf_doc is None
        )

    def base_display_name(self):
        if self.current_file_path:
            return os.path.basename(self.current_file_path)
        if self.custom_title:
            return self.custom_title
        if self.scene.bg_item is not None:
            return "無題キャンバス"
        return "新規タブ"

    def display_title(self):
        total = self.total_page_count()
        name = self.base_display_name()
        if (self.current_file_path or self.custom_title) and (total > 1 or self.current_pdf_doc is not None):
            shown_total = total if total > 0 else 1
            title = f"{name} ({self.current_pdf_page + 1}/{shown_total})"
        else:
            title = name
        if self.overwrite_protected:
            title = f"🔒 {title}"
        if self.has_any_unsaved_changes():
            title = f"* {title}"
        return title


class PdfAndTabMixin:
    """複数タブ管理・並べ替え・複数ページPDF連続スクロール/ナビゲーション機能"""

    def _create_document_tab(self, switch=True):
        """新しい独立したドキュメントタブ（Scene + View）を生成して追加する"""
        prev_tab = self._active_doc_tab
        new_scene = AnnotationScene(self)
        new_view = CustomGraphicsView(new_scene, self.doc_tabs)

        # 現在の描画ツール・色・太さ・フォント設定を新タブへ引き継ぐ
        if prev_tab is not None and prev_tab.scene is not None:
            ps = prev_tab.scene
            new_scene.current_line_type = ps.current_line_type
            new_scene.current_shape_type = ps.current_shape_type
            new_scene.current_pen_style = ps.current_pen_style
            new_scene.current_pen_color = QColor(ps.current_pen_color)
            new_scene.current_text_color = QColor(ps.current_text_color)
            new_scene.current_brush_color = QColor(ps.current_brush_color)
            new_scene.current_fill_mode = ps.current_fill_mode
            new_scene.pen_width = ps.pen_width
            new_scene.current_font_size = ps.current_font_size
            new_scene.current_font_family = ps.current_font_family
            new_scene.current_font_bold = ps.current_font_bold
            new_scene.current_font_italic = ps.current_font_italic
            new_scene.current_label_stamp = ps.current_label_stamp
            new_scene.show_grid = ps.show_grid
            new_scene.show_snap_guides = ps.show_snap_guides
            new_scene.recent_texts = list(ps.recent_texts)

        tab = DocumentTab(new_scene, new_view)
        self._tab_map[new_view] = tab

        new_scene.selectionChanged.connect(lambda t=tab: self._on_tab_selection_changed(t))
        new_scene.stateChanged.connect(lambda t=tab: self._on_tab_state_changed(t))
        new_scene.mouseSceneMoved.connect(lambda p, t=tab: self._on_tab_mouse_moved(t, p))
        new_scene.statusMessageRequested.connect(lambda msg, ms, t=tab: self._on_tab_status_message(t, msg, ms))
        new_scene.cropSelectionChanged.connect(lambda has_v, t=tab: self._on_tab_crop_selection_changed(t, has_v))
        new_scene.pdfTextSelectionChanged.connect(lambda has_s, rect, t=tab: self._on_tab_pdf_text_selection_changed(t, has_s, rect))
        new_view.zoomChanged.connect(lambda z, t=tab: self._on_tab_zoom_changed(t, z))
        new_view.filesDropped.connect(self._on_files_dropped)
        new_view.pageWheelRequested.connect(lambda d, t=tab: self._on_tab_page_wheel(t, d))
        if new_view.verticalScrollBar() is not None:
            new_view.verticalScrollBar().valueChanged.connect(lambda _v, t=tab: self._on_tab_vertical_scroll(t))

        idx = self.doc_tabs.addTab(new_view, self._escape_tab_label(tab.display_title()))
        if self._active_doc_tab is None or switch:
            self._active_doc_tab = tab
            self.doc_tabs.setCurrentIndex(idx)
        return tab
    @staticmethod
    def _safe_disconnect_signal(sig):
        with contextlib.suppress(Exception):
            sig.disconnect()
    def _disconnect_tab_signals(self, tab):
        """タブ破棄・アプリ終了時にシーン/ビューからのシグナル発火によるRuntimeErrorを防止する"""
        if tab is None:
            return
        sc = tab.scene
        if _is_qt_alive(sc):
            sc.blockSignals(True)
            for sig in (
                sc.selectionChanged,
                sc.stateChanged,
                sc.mouseSceneMoved,
                sc.statusMessageRequested,
                sc.cropSelectionChanged,
                sc.pdfTextSelectionChanged,
            ):
                self._safe_disconnect_signal(sig)
        vw = tab.view
        if _is_qt_alive(vw):
            for sig in (vw.zoomChanged, vw.fileDropped, vw.filesDropped, vw.pageWheelRequested):
                self._safe_disconnect_signal(sig)
            if vw.verticalScrollBar() is not None:
                self._safe_disconnect_signal(vw.verticalScrollBar().valueChanged)
    def _on_tab_selection_changed(self, tab):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self.sync_properties_from_selection()
    def _on_tab_state_changed(self, tab):
        if self._is_closing or not _is_qt_alive(tab.scene):
            return
        self._update_tab_title(tab)
        if tab is self._active_doc_tab:
            self.update_ui_state()
            if hasattr(self, "annotation_panel") and _is_qt_alive(self.annotation_panel) and self.annotation_panel.isVisible():
                self.refresh_annotation_panel()
    def _on_tab_mouse_moved(self, tab, scene_pos):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self._update_cursor_coords(scene_pos)
    def _on_tab_status_message(self, tab, text, timeout_ms):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self._show_status_hint(text, timeout_ms)
    def _on_tab_crop_selection_changed(self, tab, has_valid):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self._on_crop_selection_changed(has_valid)
    def _on_tab_zoom_changed(self, tab, zoom_factor):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.view):
            return
        self._on_zoom_changed(zoom_factor)
        if hasattr(self, "pdf_sel_bar") and _is_qt_alive(self.pdf_sel_bar) and self.pdf_sel_bar.isVisible():
            tab.scene._emit_pdf_selection_state()
    def _on_tab_page_wheel(self, tab, delta):
        if self._is_closing or tab is not self._active_doc_tab or not _is_qt_alive(tab.scene):
            return
        self.change_page(delta)
    def _flush_continuous_visible_render(self):
        tab = self._active_doc_tab
        if self._is_closing or tab is None or not tab.is_continuous_active:
            return
        self._ensure_continuous_visible_pages(tab)
    def _on_tab_vertical_scroll(self, tab):
        if self._is_closing or tab is not self._active_doc_tab:
            return
        if hasattr(self, "pdf_sel_bar") and _is_qt_alive(self.pdf_sel_bar) and self.pdf_sel_bar.isVisible() and _is_qt_alive(tab.scene):
            tab.scene._emit_pdf_selection_state()
        if not tab.is_continuous_active:
            return
        if not _is_qt_alive(tab.view) or not _is_qt_alive(tab.scene):
            return
        if not self._continuous_scroll_syncing:
            self._update_current_page_from_scroll(tab)
        # 未読込PDFページがあるときのみ軽量デバウンスで高精細レンダリング（高速スクロール時の引っかかりを防止）
        if tab.current_pdf_doc is not None and len(tab.continuous_loaded_pages) < len(tab.continuous_page_rects):
            self._continuous_render_timer.start()
    def _tab_index_of(self, tab):
        return self.doc_tabs.indexOf(tab.view) if tab is not None else -1
    @staticmethod
    def _escape_tab_label(text):
        """ファイル名に&が含まれていてもQtのニーモニック誤解釈を防ぐ"""
        return text.replace("&", "&&")
    @staticmethod
    def _format_tab_tooltip(tab, raw_title):
        if tab.temp_source_path and not tab.current_file_path:
            return f"{raw_title}\n状態: 未保存（OCR変換結果 — Ctrl+S または「名前を付けて保存」で保存できます）"
        base_tip = tab.current_file_path if tab.current_file_path else raw_title
        if tab.overwrite_protected:
            return f"{base_tip}\n状態: 🔒 上書き禁止中（元のファイルを保護）"
        return base_tip
    def _update_tab_title(self, tab):
        idx = self._tab_index_of(tab)
        if idx >= 0:
            raw_title = tab.display_title()
            label = self._escape_tab_label(raw_title)
            if self.doc_tabs.tabText(idx) != label:
                self.doc_tabs.setTabText(idx, label)
            tip = self._format_tab_tooltip(tab, raw_title)
            if self.doc_tabs.tabToolTip(idx) != tip:
                self.doc_tabs.setTabToolTip(idx, tip)
    def _update_all_tab_titles(self):
        for i in range(self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            tab = self._tab_map.get(w)
            if tab is not None:
                raw_title = tab.display_title()
                label = self._escape_tab_label(raw_title)
                if self.doc_tabs.tabText(i) != label:
                    self.doc_tabs.setTabText(i, label)
                tip = self._format_tab_tooltip(tab, raw_title)
                if self.doc_tabs.tabToolTip(i) != tip:
                    self.doc_tabs.setTabToolTip(i, tip)
    def _sync_overlays_to_active_view(self):
        if hasattr(self, "toast") and self.toast is not None and self.toast.isVisible():
            self.toast._reposition()
            self.toast.raise_()
        if hasattr(self, "crop_bar") and self.crop_bar is not None and self.crop_bar.isVisible():
            self.crop_bar.reposition()
            self.crop_bar.raise_()
    def _sync_toolbar_from_active_scene(self):
        """アクティブタブの描画設定をツールバー表示へ同期する"""
        if self.scene is None or not hasattr(self, "width_combo"):
            return
        sc = self.scene
        self._set_numeric_combo_text(self.width_combo, sc.pen_width)
        self._set_numeric_combo_text(self.font_size_combo, sc.current_font_size)

        self.fill_combo.blockSignals(True)
        self.fill_combo.setCurrentIndex(sc.current_fill_mode)
        self.fill_combo.blockSignals(False)

        if sc.current_line_type in LINE_TYPES:
            self.line_combo.blockSignals(True)
            self.line_combo.setCurrentIndex(LINE_TYPES.index(sc.current_line_type))
            self.line_combo.blockSignals(False)
        if sc.current_shape_type in SHAPE_TYPES:
            self.shape_combo.blockSignals(True)
            self.shape_combo.setCurrentIndex(SHAPE_TYPES.index(sc.current_shape_type))
            self.shape_combo.blockSignals(False)

        if hasattr(self, "pen_style_actions") and sc.current_pen_style in self.pen_style_actions:
            self.pen_style_actions[sc.current_pen_style].setChecked(True)
        if hasattr(self, "bold_action"):
            self.bold_action.setChecked(sc.current_font_bold)
        if hasattr(self, "italic_action"):
            self.italic_action.setChecked(sc.current_font_italic)
        if hasattr(self, "grid_action"):
            self.grid_action.setChecked(sc.show_grid)
        if hasattr(self, "tool_actions"):
            for tid, action in self.tool_actions.items():
                action.setChecked(tid == sc.current_tool)
        self._sync_view_mode_for_tool(self._active_doc_tab)
        self.update_color_icons()
        self._update_context_toolbar()
    def _sync_view_mode_for_tool(self, tab):
        """現在のツールに応じてビューのドラッグモード（ラバーバンド範囲選択等）とカーソルを同期する"""
        if tab is None or tab.view is None or tab.scene is None:
            return
        tool_id = tab.scene.current_tool
        if tool_id == "select":
            tab.view.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
            tab.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        elif tool_id == "margin":
            tab.view.setDragMode(QGraphicsView.DragMode.NoDrag)
            tab.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        elif tool_id == "pdf_text_select":
            tab.view.setDragMode(QGraphicsView.DragMode.NoDrag)
            tab.view.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        else:
            tab.view.setDragMode(QGraphicsView.DragMode.NoDrag)
            tab.view.viewport().setCursor(Qt.CursorShape.CrossCursor)
    def _on_tab_changed(self, index):
        if index < 0:
            return
        self._commit_pending_property_state()
        prev_tab = self._active_doc_tab
        widget = self.doc_tabs.widget(index)
        new_tab = self._tab_map.get(widget)
        if new_tab is None:
            return
        if prev_tab is not None and prev_tab is not new_tab:
            prev_tab.scene.clear_eyedropper()
            prev_tab.scene.clear_eraser_cursor()
            prev_tab.scene.clear_snap_guides()
            prev_tab.scene.set_search_highlights([])
            prev_tab.scene.clear_pdf_text_selection()
            if hasattr(self, "pdf_sel_bar") and _is_qt_alive(self.pdf_sel_bar):
                self.pdf_sel_bar.hide()
            if prev_tab.scene.pending_text_item is not None:
                prev_tab.scene.removeItem(prev_tab.scene.pending_text_item)
                prev_tab.scene.pending_text_item = None
                prev_tab.scene.current_tool = "select"
            elif prev_tab.scene.current_tool == "eyedropper":
                prev_tab.scene.current_tool = "select"
            # 直前タブのツール・色・太さ等の描画設定を新タブへ引き継ぐ（切り抜き/余白調整中は選択に戻す）
            ps = prev_tab.scene
            ns = new_tab.scene
            ns.current_line_type = ps.current_line_type
            ns.current_shape_type = ps.current_shape_type
            ns.current_pen_style = ps.current_pen_style
            ns.current_pen_color = QColor(ps.current_pen_color)
            ns.current_text_color = QColor(ps.current_text_color)
            ns.current_brush_color = QColor(ps.current_brush_color)
            ns.current_fill_mode = ps.current_fill_mode
            ns.pen_width = ps.pen_width
            ns.current_font_size = ps.current_font_size
            ns.current_font_family = ps.current_font_family
            ns.current_font_bold = ps.current_font_bold
            ns.current_font_italic = ps.current_font_italic
            ns.current_label_stamp = ps.current_label_stamp
            ns.recent_texts = list(ps.recent_texts)
            if ns.current_tool in ("crop", "margin", "eyedropper", "eraser") and ns.bg_item is None:
                ns.current_tool = "select"

        self._active_doc_tab = new_tab
        self._sync_overlays_to_active_view()
        self._sync_toolbar_from_active_scene()

        if (
            hasattr(self, "status_coords_label")
            and new_tab.scene.bg_item is None
            and self._last_coords_text != "X: -, Y: -"
        ):
            self._last_coords_pair = None
            self._last_coords_text = "X: -, Y: -"
            self.status_coords_label.setText("X: -, Y: -")

        if hasattr(self, "status_zoom_label"):
            pct = int(round(new_tab.view.current_zoom() * 100.0))
            self.status_zoom_label.setText(f"ズーム: {pct}%")
        if hasattr(self, "status_hint_label"):
            self._show_status_hint(self.TOOL_HINTS.get(new_tab.scene.current_tool, ""))
        if hasattr(self, "crop_bar"):
            has_valid_crop = bool(
                new_tab.scene.current_tool == "crop"
                and new_tab.scene.crop_rect is not None
                and new_tab.scene.crop_rect.width() >= 10.0
                and new_tab.scene.crop_rect.height() >= 10.0
            )
            if has_valid_crop:
                self.crop_bar.reposition()
                self.crop_bar.show()
                self.crop_bar.raise_()
            else:
                self.crop_bar.hide()

        self.update_ui_state()
        if hasattr(self, "pdf_search_bar") and _is_qt_alive(self.pdf_search_bar) and self.pdf_search_bar.isVisible():
            self._on_pdf_search_query(self.pdf_search_bar.edit.text())
        if hasattr(self, "annotation_panel") and _is_qt_alive(self.annotation_panel) and self.annotation_panel.isVisible():
            self.refresh_annotation_panel()
        new_tab.view.setFocus()
    def new_empty_tab(self, switch=True):
        """新しい空タブを追加する"""
        tab = self._create_document_tab(switch=switch)
        self.update_ui_state()
        return tab
    def _prepare_tab_for_new_document(self):
        """新規ファイルを開く際、現在のタブが空なら再利用し、そうでなければ新タブを作成する"""
        cur = self._active_doc_tab
        if cur is None or not cur.is_empty():
            return self._create_document_tab(switch=True)
        return cur
    def _find_tab_by_path(self, file_path):
        norm = os.path.normcase(os.path.abspath(file_path))
        for i in range(self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            tab = self._tab_map.get(w)
            if (
                tab is not None
                and tab.current_file_path
                and os.path.normcase(os.path.abspath(tab.current_file_path)) == norm
            ):
                return i, tab
        return -1, None
    @staticmethod
    def _cleanup_tab_temp_source(tab):
        """OCR一時生成PDFなどのタブ紐づき一時ファイル（と専用一時フォルダ）を安全に削除する"""
        if tab is None:
            return
        tmp_path = getattr(tab, "temp_source_path", "")
        if not tmp_path:
            return
        tab.temp_source_path = ""
        with contextlib.suppress(OSError):
            if os.path.isfile(tmp_path):
                os.remove(tmp_path)
        parent_dir = os.path.dirname(os.path.abspath(tmp_path))
        tmp_root = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
        parent_norm = os.path.normcase(parent_dir)
        base_name = os.path.basename(parent_dir)
        if base_name.startswith("hmi_ocr_") and parent_norm.startswith(tmp_root + os.sep):
            shutil.rmtree(parent_dir, ignore_errors=True)
    def _close_tab_pdf(self, tab):
        if tab is not None and tab.current_pdf_doc is not None:
            with contextlib.suppress(Exception):
                tab.current_pdf_doc.close()
            tab.current_pdf_doc = None
        if tab is not None:
            tab.current_pdf_page = 0
            tab.virtual_page_count = 0
            tab.pdf_page_states.clear()
            tab.pdf_modified_pages.clear()
            tab.pdf_thumbnail_cache.clear()
            tab.clear_continuous_meta()
            self._cleanup_tab_temp_source(tab)
    def _confirm_discard_tab(self, tab):
        if tab is None:
            return True
        if tab is self._active_doc_tab:
            self._commit_pending_property_state()
        if tab.has_any_unsaved_changes():
            name = tab.base_display_name()
            reply = QMessageBox.question(
                self, "確認",
                f"「{name}」に保存されていない変更があります。\n変更を破棄して閉じてもよろしいですか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            return reply == QMessageBox.StandardButton.Yes
        return True
    def close_tab(self, index=None):
        """指定したインデックス（省略時はアクティブタブ）のタブを閉じる"""
        if index is None:
            index = self.doc_tabs.currentIndex()
        if index < 0 or index >= self.doc_tabs.count():
            return False
        widget = self.doc_tabs.widget(index)
        tab = self._tab_map.get(widget)
        if tab is None:
            return False
        if not self._confirm_discard_tab(tab):
            return False

        self.thumbnail_panel.clear_panel()
        self._close_tab_pdf(tab)
        self._disconnect_tab_signals(tab)
        old_scene = tab.scene

        # 最後の1タブを閉じる場合は空のタブに差し替えて常に操作可能状態を維持
        if self.doc_tabs.count() <= 1:
            self._tab_map.pop(widget, None)
            self._create_document_tab(switch=True)
            old_idx = self.doc_tabs.indexOf(widget)
            if old_idx >= 0:
                self.doc_tabs.removeTab(old_idx)
            widget.setScene(None)
            widget.deleteLater()
            old_scene.deleteLater()
            self._sync_overlays_to_active_view()
            self.update_ui_state()
            return True

        self._tab_map.pop(widget, None)
        self.doc_tabs.removeTab(index)
        widget.setScene(None)
        widget.deleteLater()
        old_scene.deleteLater()

        new_idx = self.doc_tabs.currentIndex()
        if new_idx >= 0:
            cur_w = self.doc_tabs.widget(new_idx)
            if self._tab_map.get(cur_w) is not self._active_doc_tab:
                self._on_tab_changed(new_idx)
            else:
                self.update_ui_state()
        return True
    def close_other_tabs(self, keep_index):
        """指定タブ以外のすべてのタブを閉じる"""
        if keep_index < 0 or keep_index >= self.doc_tabs.count():
            return
        keep_widget = self.doc_tabs.widget(keep_index)
        targets = [self.doc_tabs.widget(i) for i in range(self.doc_tabs.count()) if self.doc_tabs.widget(i) is not keep_widget]
        for w in targets:
            idx = self.doc_tabs.indexOf(w)
            if idx >= 0 and not self.close_tab(idx):
                break
    def switch_tab_relative(self, delta):
        """次のタブ / 前のタブへ循環切替する"""
        count = self.doc_tabs.count()
        if count <= 1:
            return
        nxt = (self.doc_tabs.currentIndex() + delta) % count
        self.doc_tabs.setCurrentIndex(nxt)
    def _build_tab_sort_menu(self, parent=None):
        """複数タブの並べ替え条件（昇順・降順・更新日時・種類など）を選ぶ共通メニュー"""
        menu = QMenu("⇅ タブを並べ替え", parent)
        groups = [
            [
                ("ファイル名（昇順: A→Z / 1→10）", "name", False),
                ("ファイル名（降順: Z→A / 10→1）", "name", True),
            ],
            [
                ("更新日時（新しい順 / 降順）", "mtime", True),
                ("更新日時（古い順 / 昇順）", "mtime", False),
            ],
            [
                ("種類・拡張子（昇順）", "type", False),
                ("種類・拡張子（降順）", "type", True),
            ],
            [
                ("ファイルサイズ（大きい順 / 降順）", "size", True),
                ("ファイルサイズ（小さい順 / 昇順）", "size", False),
            ],
            [
                ("フォルダ順（昇順）", "folder", False),
                ("フォルダ順（降順）", "folder", True),
            ],
            [
                ("ページ数（多い順 / 降順）", "page_count", True),
                ("ページ数（少ない順 / 昇順）", "page_count", False),
            ],
            [
                ("現在の順番を逆にする", "reverse", False),
            ],
        ]
        for g_idx, items in enumerate(groups):
            if g_idx > 0:
                menu.addSeparator()
            for label, by, desc in items:
                act = QAction(label, menu)
                act.triggered.connect(lambda checked=False, b=by, d=desc: self.sort_tabs(by=b, descending=d, notify=True))
                menu.addAction(act)
        return menu
    def _show_tab_context_menu(self, pos):
        bar = self.doc_tabs.tabBar()
        idx = bar.tabAt(pos)
        menu = QMenu(self)
        new_act = menu.addAction("＋ 新しいタブ (Ctrl+T)")
        close_act = menu.addAction("タブを閉じる (Ctrl+W)")
        close_act.setEnabled(idx >= 0)
        close_others_act = menu.addAction("他のタブをすべて閉じる")
        close_others_act.setEnabled(idx >= 0 and self.doc_tabs.count() > 1)
        menu.addSeparator()
        sort_menu_act = menu.addMenu(self.tab_sort_menu)
        sort_menu_act.setEnabled(self.doc_tabs.count() > 1)
        menu.addSeparator()
        save_all_act = menu.addAction("📑 全タブをまとめて保存... (Ctrl+Shift+P)")
        save_all_act.setEnabled(bool(self._content_tabs()))
        chosen = menu.exec(bar.mapToGlobal(pos))
        if chosen == new_act:
            self.new_empty_tab(switch=True)
        elif chosen == close_act and idx >= 0:
            self.close_tab(idx)
        elif chosen == close_others_act and idx >= 0:
            self.close_other_tabs(idx)
        elif chosen == save_all_act:
            self.save_all_tabs_as()
    def _total_page_count(self):
        if self.current_pdf_doc is not None and len(self.current_pdf_doc) > 0:
            return len(self.current_pdf_doc)
        if self.virtual_page_count > 1:
            return self.virtual_page_count
        return 0
    def _has_any_unsaved_changes(self):
        return self.scene.has_unsaved_changes or bool(self.pdf_modified_pages)
    def _stash_current_pdf_page_state(self):
        """現在のページ（PDFまたは複数ページ.hwi）の注釈状態をメモリへ退避する"""
        tab = self._active_doc_tab
        if tab is not None and tab.is_continuous_active:
            self._sync_continuous_to_page_states(tab)
            return
        if self._total_page_count() <= 0 or self.scene.bg_item is None:
            return
        self._commit_pending_property_state()
        if (
            self.scene.has_unsaved_changes
            or self.current_pdf_page in self.pdf_modified_pages
            or (self.current_pdf_doc is None and self.virtual_page_count > 1)
        ):
            self.pdf_page_states[self.current_pdf_page] = self.scene.get_scene_state()
            if self.scene.has_unsaved_changes:
                self.pdf_modified_pages.add(self.current_pdf_page)
    @staticmethod
    def _page_items_signature(items_list):
        """連続スクロール時の各ページ編集有無を高速判定する比較用シグネチャを返す"""
        if not items_list:
            return ""
        parts = []
        for d in items_list:
            item_type = d.get("type", "")
            pos = d.get("pos", QPointF())
            pieces = [f"t={item_type}", f"p={pos.x():.2f},{pos.y():.2f}", f"r={d.get('rotation', 0.0):.2f}"]
            if "line" in d:
                ln = d["line"]
                pieces.append(f"l={ln.p1().x():.2f},{ln.p1().y():.2f},{ln.p2().x():.2f},{ln.p2().y():.2f}")
            if "p1" in d and "p2" in d:
                c = d.get("ctrl", QPointF())
                pieces.append(
                    f"c={d['p1'].x():.2f},{d['p1'].y():.2f},{d['p2'].x():.2f},{d['p2'].y():.2f},{c.x():.2f},{c.y():.2f},{d.get('elbow', False)},{d.get('double_ended', False)}"
                )
            if "rect" in d:
                rc = d["rect"]
                pieces.append(f"rc={rc.x():.2f},{rc.y():.2f},{rc.width():.2f},{rc.height():.2f},{d.get('corner_radius', 0.0):.2f}")
            if "box_rect" in d:
                rc = d["box_rect"]
                tp = d.get("tip_point", QPointF())
                pieces.append(f"br={rc.x():.2f},{rc.y():.2f},{rc.width():.2f},{rc.height():.2f},{tp.x():.2f},{tp.y():.2f}")
            if "polygon" in d:
                pts = ";".join(f"{pt.x():.1f},{pt.y():.1f}" for pt in d["polygon"])
                pieces.append(f"pg={pts}")
            if "path" in d:
                path = d["path"]
                el_sig = f"{path.elementCount()}:{path.boundingRect().x():.1f},{path.boundingRect().y():.1f},{path.boundingRect().width():.1f},{path.boundingRect().height():.1f}"
                pieces.append(f"pa={el_sig}")
            if "text" in d:
                pieces.append(f"tx={d['text']!r}")
            if "label" in d:
                pieces.append(f"lb={d['label']!r},{d.get('scale_factor', 1.0):.2f}")
            if "custom_label" in d:
                pieces.append(f"cl={d['custom_label']!r}")
            if "group_id" in d:
                pieces.append(f"g={d['group_id']}")
            if "number" in d:
                pieces.append(f"num={d['number']},{d.get('radius', 20.0):.2f}")
            if "pen" in d:
                pen = d["pen"]
                pieces.append(f"pen={pen.color().rgba()},{pen.widthF():.2f},{pen.style()}")
            if "brush" in d:
                br = d["brush"]
                pieces.append(f"b={br.color().rgba()},{br.style()}")
            if "font" in d:
                ft = d["font"]
                pieces.append(f"f={ft.family()},{ft.pointSizeF():.2f},{ft.bold()},{ft.italic()}")
            if "color" in d:
                pieces.append(f"col={d['color'].rgba()}")
            if "scale" in d:
                pieces.append(f"sc={d['scale']:.3f}")
            if "pixmap" in d and isinstance(d["pixmap"], QPixmap):
                pieces.append(f"px={d['pixmap'].cacheKey()},{d.get('has_border', False)},{d.get('has_shadow', False)}")
            if "dim_alpha" in d:
                pieces.append(f"da={d['dim_alpha']}")
            if "zoom_factor" in d:
                so = d.get("source_offset", QPointF())
                pieces.append(f"zf={d['zoom_factor']:.2f},{d.get('is_circle', True)},{so.x():.1f},{so.y():.1f}")
            parts.append("|".join(pieces))
        return "\n".join(parts)
    def _enter_continuous_mode(self, tab, *, stash_current=True):
        """複数ページPDF / .hwi タブの全ページを縦に並べた連続スクロールモードへ切り替える"""
        if tab is None or tab.is_continuous_active:
            return
        total = tab.total_page_count()
        if total <= 1:
            return

        if stash_current:
            self._stash_tab_pdf_page_state(tab)

        dims = []
        for i in range(total):
            if i in tab.pdf_page_states:
                bg = tab.pdf_page_states[i].get("bg_pixmap")
                if isinstance(bg, QPixmap) and not bg.isNull():
                    dims.append((float(bg.width()), float(bg.height())))
                    continue
            if tab.current_pdf_doc is not None and i < len(tab.current_pdf_doc):
                w, h, _ = _calc_pdf_page_pixel_size(tab.current_pdf_doc.load_page(i))
                dims.append((float(w), float(h)))
            else:
                dims.append((800.0, 1100.0))

        gap = 28.0
        max_w = max(w for w, _ in dims)
        total_h = gap
        page_rects = []
        for w, h in dims:
            x = gap + (max_w - w) * 0.5
            page_rects.append(QRectF(x, total_h, w, h))
            total_h += h + gap
        scene_rect = QRectF(0.0, 0.0, max_w + gap * 2.0, total_h)

        page_pixmaps = []
        loaded_pages = set()
        items_with_offsets = []
        page_sigs = {}
        max_next_stamp = 1

        for i in range(total):
            st = tab.pdf_page_states.get(i)
            if st is not None:
                bg = st.get("bg_pixmap")
                if isinstance(bg, QPixmap) and not bg.isNull():
                    page_pixmaps.append(bg)
                    loaded_pages.add(i)
                else:
                    page_pixmaps.append(QPixmap())
                page_items = st.get("items", [])
                page_sigs[i] = self._page_items_signature(page_items)
                max_next_stamp = max(max_next_stamp, int(st.get("next_stamp_number", 1)))
                offset = page_rects[i].topLeft()
                items_with_offsets.extend((d, offset) for d in page_items)
            else:
                page_pixmaps.append(QPixmap())
                page_sigs[i] = ""

        tab.continuous_page_rects = page_rects
        tab.continuous_loaded_pages = loaded_pages
        tab.continuous_page_signatures = page_sigs
        tab.is_continuous_active = True

        was_modified = bool(tab.pdf_modified_pages)
        tab.scene.set_continuous_pages(
            page_rects,
            page_pixmaps,
            scene_rect,
            items_with_offsets,
            is_modified=was_modified,
            next_stamp_number=max_next_stamp,
        )

        # 現在表示中のページ周辺を最優先でレンダリングし、見やすい幅で表示する
        if tab is self._active_doc_tab:
            self.fit_to_view()
        self._ensure_continuous_visible_pages(tab)
    def _ensure_continuous_visible_pages(self, tab):
        """連続スクロール中でビューポート内に見えてきた未読込ページを高精細レンダリングする"""
        if tab is None or not tab.is_continuous_active or tab.current_pdf_doc is None:
            return
        if not _is_qt_alive(tab.view) or not _is_qt_alive(tab.scene):
            return
        rects = tab.continuous_page_rects
        bg_items = tab.scene.continuous_page_bg_items
        if not rects or not bg_items:
            return

        vp = tab.view.viewport().rect()
        if vp.isEmpty():
            return
        vis_scene = tab.view.mapToScene(vp).boundingRect().adjusted(0.0, -320.0, 0.0, 320.0)
        start, end = tab.scene._visible_continuous_page_range(vis_scene.top(), vis_scene.bottom())
        indices = set(range(start, end))
        cur = tab.current_pdf_page
        if 0 <= cur < len(rects):
            indices.add(cur)
        for i in sorted(indices):
            if i in tab.continuous_loaded_pages:
                continue
            pr = rects[i]
            if i == cur or pr.intersects(vis_scene):
                try:
                    page = tab.current_pdf_doc.load_page(i)
                    pix = render_pdf_page_to_pixmap(page)
                    if i < len(bg_items):
                        bg_items[i].setPixmap(pix)
                    tab.continuous_loaded_pages.add(i)
                except Exception:
                    pass
    def _update_current_page_from_scroll(self, tab):
        """連続スクロール位置から現在ページ番号をリアルタイム更新する"""
        if not tab.is_continuous_active or not tab.continuous_page_rects:
            return
        vp = tab.view.viewport().rect()
        if vp.isEmpty():
            return
        center_scene = tab.view.mapToScene(vp.center())
        new_page = tab.scene.page_index_for_point(center_scene)
        if new_page != tab.current_pdf_page:
            tab.current_pdf_page = new_page
            total = tab.total_page_count()
            self.prev_page_action.setEnabled(new_page > 0)
            self.next_page_action.setEnabled(new_page < total - 1)
            self.page_jump_action.setText(f"{new_page + 1} / {total}")
            if hasattr(self, "_sync_menubar_corner_width"):
                self._sync_menubar_corner_width()
            if hasattr(self, "thumbnail_panel") and self.pdf_nav_thumbnails and self.thumbnail_panel.isVisible():
                self.thumbnail_panel.sync_tab(tab)
            self.update_window_title()
    def _scroll_to_continuous_page(self, tab, page_idx):
        """連続スクロールモード内で指定ページの上端へスクロール移動する"""
        if tab is None or not tab.is_continuous_active or not tab.continuous_page_rects:
            return
        idx = max(0, min(len(tab.continuous_page_rects) - 1, int(page_idx)))
        pr = tab.continuous_page_rects[idx]
        self._continuous_scroll_syncing = True
        try:
            view = tab.view
            top_vp_y = view.mapFromScene(QPointF(pr.left(), pr.top())).y()
            v_bar = view.verticalScrollBar()
            if v_bar is not None:
                v_bar.setValue(max(v_bar.minimum(), min(v_bar.maximum(), v_bar.value() + top_vp_y - 12)))
            h_bar = view.horizontalScrollBar()
            if h_bar is not None:
                cx_vp = view.mapFromScene(QPointF(pr.center().x(), pr.top())).x()
                target_h = h_bar.value() + cx_vp - view.viewport().width() // 2
                h_bar.setValue(max(h_bar.minimum(), min(h_bar.maximum(), target_h)))
        finally:
            self._continuous_scroll_syncing = False
        self._ensure_continuous_visible_pages(tab)
    @staticmethod
    def _shift_item_dict(data, dx, dy):
        """シリアライズ済み注釈辞書の位置を (dx, dy) シフトした新しい辞書を返す"""
        nd = dict(data)
        nd["pos"] = QPointF(data.get("pos", QPointF())) + QPointF(dx, dy)
        return nd
    def _sync_continuous_to_page_states(self, tab):
        """連続スクロールシーン上の注釈を各ページの単ページ座標系へ反映する（未編集ページは保護）"""
        if tab is None or not tab.is_continuous_active:
            return
        if tab is self._active_doc_tab:
            self._commit_pending_property_state()
        total = tab.total_page_count()
        rects = tab.continuous_page_rects
        bg_items = tab.scene.continuous_page_bg_items
        if total <= 0 or not rects:
            return

        per_page = {i: [] for i in range(total)}
        for item in tab.scene.annotation_items():
            d = tab.scene._serialize_item_to_dict(item)
            if d is None:
                continue
            if isinstance(item, (SpotlightItem, MagnifierItem)):
                center_scene = item.mapRectToScene(item.rect()).center()
            else:
                center_scene = item.sceneBoundingRect().center()
            p_idx = max(0, min(total - 1, tab.scene.page_index_for_point(center_scene)))
            pr = rects[p_idx]
            per_page[p_idx].append(self._shift_item_dict(d, -pr.left(), -pr.top()))

        for i in range(total):
            page_items = per_page[i]
            new_sig = self._page_items_signature(page_items)
            old_sig = tab.continuous_page_signatures.get(i, "")
            changed = (new_sig != old_sig)
            if not changed and i not in tab.pdf_page_states:
                # 未編集のまま一度も退避していないPDFページはそのまま元の品質を維持する
                continue
            if changed:
                bg_pix = bg_items[i].pixmap() if (i < len(bg_items) and not bg_items[i].pixmap().isNull()) else QPixmap()
                if bg_pix.isNull() and i in tab.pdf_page_states:
                    bg_pix = tab.pdf_page_states[i].get("bg_pixmap", QPixmap())
                if bg_pix.isNull() and tab.current_pdf_doc is not None and i < len(tab.current_pdf_doc):
                    bg_pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(i))
                pr = rects[i]
                page_rect = QRectF(0.0, 0.0, pr.width(), pr.height())
                tab.pdf_page_states[i] = {
                    "items": page_items,
                    "bg_pixmap": bg_pix,
                    "bg_rect": page_rect,
                    "original_image_rect": QRectF(page_rect),
                    "next_stamp_number": tab.scene.next_stamp_number,
                }
                tab.pdf_modified_pages.add(i)
                tab.continuous_page_signatures[i] = new_sig
            elif i in tab.pdf_page_states:
                # 未変更でも読み込み済み背景があればキャッシュ維持
                if i < len(bg_items) and not bg_items[i].pixmap().isNull():
                    tab.pdf_page_states[i]["bg_pixmap"] = bg_items[i].pixmap()
    def _exit_continuous_mode(self, tab):
        """連続スクロールモードを解除し、現在ページの単ページ表示へ戻す"""
        if tab is None or not tab.is_continuous_active:
            return
        self._sync_continuous_to_page_states(tab)
        cur = max(0, min(max(0, tab.total_page_count() - 1), tab.current_pdf_page))
        tab.clear_continuous_meta()
        tab.current_pdf_page = cur
        if cur in tab.pdf_page_states:
            tab.scene.load_state_as_clean(tab.pdf_page_states[cur], is_modified=(cur in tab.pdf_modified_pages))
        elif tab.current_pdf_doc is not None and cur < len(tab.current_pdf_doc):
            pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(cur))
            tab.scene.set_background(pix, reset_stamp_counter=False)
        if tab is self._active_doc_tab:
            self.fit_to_view()
    def _ensure_single_page_for_canvas_op(self, op_label):
        """切り抜き・余白調整・回転・連結など1ページ専用操作の前に安全確認する"""
        tab = self._active_doc_tab
        if tab is None or not tab.is_continuous_active:
            return True
        reply = QMessageBox.question(
            self,
            "1ページ表示へ切り替え",
            f"「{op_label}」は1ページ単位の操作です。\n現在のページ（{tab.current_pdf_page + 1}ページ目）を1ページ表示に切り替えて続行しますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False
        self.set_pdf_nav_wheel_mode("none", persist=False)
        return True
    def load_pdf_page(self):
        if self._total_page_count() <= 0:
            return
        tab = self._active_doc_tab
        if tab is not None and tab.total_page_count() > 1 and self.pdf_nav_wheel_mode == "continuous":
            if tab.is_continuous_active:
                self._scroll_to_continuous_page(tab, tab.current_pdf_page)
            else:
                self._enter_continuous_mode(tab)
            self.update_ui_state()
            return
        if self.current_pdf_page in self.pdf_page_states:
            state = self.pdf_page_states[self.current_pdf_page]
            self.scene.load_state_as_clean(state, is_modified=(self.current_pdf_page in self.pdf_modified_pages))
        elif self.current_pdf_doc is not None:
            page = self.current_pdf_doc.load_page(self.current_pdf_page)
            pixmap = render_pdf_page_to_pixmap(page)
            self.scene.set_background(pixmap, reset_stamp_counter=False)
        self.fit_to_view()
        self.update_ui_state()
    def _build_page_nav_menu(self, parent=None):
        """複数ページPDFの移動方法を選択できる共通メニューを構築する"""
        menu = QMenu("複数ページの移動方法", parent)
        self.page_wheel_group = QActionGroup(self)
        self.page_wheel_group.setExclusive(True)
        self.page_wheel_actions = {}
        wheel_options = [
            ("continuous", "連続スクロール（縦に並べて表示）"),
            ("none", "ボタン / 番号指定のみ（1ページ表示）"),
            ("edge", "スクロール端でホイール移動（1ページ表示）"),
            ("alt", "Alt + ホイールでページ移動（1ページ表示）"),
            ("always", "ホイールで常にページ移動（1ページ表示）"),
        ]
        for mode_id, label in wheel_options:
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(self.pdf_nav_wheel_mode == mode_id)
            act.triggered.connect(lambda checked=False, m=mode_id: self.set_pdf_nav_wheel_mode(m))
            self.page_wheel_group.addAction(act)
            menu.addAction(act)
            self.page_wheel_actions[mode_id] = act

        menu.addSeparator()

        self.pdf_thumbnails_action = QAction("左側にサムネイル一覧を表示", menu)
        self.pdf_thumbnails_action.setCheckable(True)
        self.pdf_thumbnails_action.setChecked(self.pdf_nav_thumbnails)
        self.pdf_thumbnails_action.triggered.connect(self.set_pdf_nav_thumbnails)
        menu.addAction(self.pdf_thumbnails_action)

        self.pdf_page_keys_action = QAction("PageUp / PageDown キーで移動", menu)
        self.pdf_page_keys_action.setCheckable(True)
        self.pdf_page_keys_action.setChecked(self.pdf_nav_page_keys)
        self.pdf_page_keys_action.triggered.connect(self.set_pdf_nav_page_keys)
        menu.addAction(self.pdf_page_keys_action)

        if hasattr(self, "save_settings_action"):
            menu.addSeparator()
            menu.addAction(self.save_settings_action)
        return menu
    def set_pdf_nav_wheel_mode(self, mode, persist=True):
        if mode not in ALLOWED_PDF_NAV_WHEEL_MODES:
            mode = "continuous"
        prev_mode = self.pdf_nav_wheel_mode
        self.pdf_nav_wheel_mode = mode
        if persist:
            self._update_app_settings({"pdf_nav_wheel_mode": mode})
        if hasattr(self, "page_wheel_actions"):
            for m, act in self.page_wheel_actions.items():
                act.blockSignals(True)
                act.setChecked(m == mode)
                act.blockSignals(False)

        # 開いている全複数ページタブを連続モード <-> 単ページモードへ安全に同期
        if (prev_mode == "continuous") != (mode == "continuous"):
            for i in range(self.doc_tabs.count()):
                w = self.doc_tabs.widget(i)
                tab = self._tab_map.get(w)
                if tab is None or tab.total_page_count() <= 1:
                    continue
                if mode == "continuous" and not tab.is_continuous_active:
                    self._enter_continuous_mode(tab)
                elif mode != "continuous" and tab.is_continuous_active:
                    self._exit_continuous_mode(tab)

        self.update_ui_state()
        labels = {
            "continuous": "連続スクロール（縦に並べて表示）",
            "none": "ボタン / 番号指定のみ",
            "edge": "スクロール端でホイール移動",
            "alt": "Alt + ホイールでページ移動",
            "always": "ホイールで常にページ移動",
        }
        self.show_toast(f"ページ移動方法: {labels[mode]}", 1800)
    def set_pdf_nav_thumbnails(self, enabled):
        val = bool(enabled)
        self.pdf_nav_thumbnails = val
        self._update_app_settings({"pdf_nav_thumbnails": val})
        if hasattr(self, "pdf_thumbnails_action"):
            self.pdf_thumbnails_action.blockSignals(True)
            self.pdf_thumbnails_action.setChecked(val)
            self.pdf_thumbnails_action.blockSignals(False)
        self.update_ui_state()
        msg = "サムネイル一覧を表示しました" if val else "サムネイル一覧を隠しました"
        self.show_toast(msg, 1500)
    def set_pdf_nav_page_keys(self, enabled):
        val = bool(enabled)
        self.pdf_nav_page_keys = val
        self._update_app_settings({"pdf_nav_page_keys": val})
        if hasattr(self, "pdf_page_keys_action"):
            self.pdf_page_keys_action.blockSignals(True)
            self.pdf_page_keys_action.setChecked(val)
            self.pdf_page_keys_action.blockSignals(False)
        msg = "PageUp / PageDown でのページ移動を有効にしました" if val else "PageUp / PageDown でのページ移動を無効にしました"
        self.show_toast(msg, 1500)
    def go_to_page(self, page_index):
        """指定された0始まりページ番号へ移動する"""
        total = self._total_page_count()
        if total <= 0:
            return
        target = max(0, min(total - 1, int(page_index)))
        tab = self._active_doc_tab
        if tab is not None and tab.is_continuous_active:
            tab.current_pdf_page = target
            self._scroll_to_continuous_page(tab, target)
            self.update_ui_state()
            return
        if target != self.current_pdf_page:
            self._stash_current_pdf_page_state()
            self.current_pdf_page = target
            self.load_pdf_page()
    def change_page(self, delta):
        total = self._total_page_count()
        if total <= 0:
            return
        new_page = self.current_pdf_page + delta
        if 0 <= new_page < total:
            tab = self._active_doc_tab
            if tab is not None and tab.is_continuous_active:
                tab.current_pdf_page = new_page
                self._scroll_to_continuous_page(tab, new_page)
                self.update_ui_state()
                return
            self._stash_current_pdf_page_state()
            self.current_pdf_page = new_page
            self.load_pdf_page()
            v_bar = self.view.verticalScrollBar() if _is_qt_alive(self.view) else None
            if v_bar is not None:
                v_bar.setValue(v_bar.minimum() if delta > 0 else v_bar.maximum())
    def jump_to_pdf_page(self):
        total = self._total_page_count()
        if total <= 1:
            return
        val, ok = QInputDialog.getInt(
            self, "ページ移動", f"移動先のページ番号を入力してください (1〜{total}):",
            self.current_pdf_page + 1, 1, total, 1
        )
        if ok and (val - 1) != self.current_pdf_page:
            self.go_to_page(val - 1)
    def sort_tabs(self, by="name", descending=False, notify=True):
        """開いている複数タブを指定された条件（名前・更新日時・種類・サイズ・フォルダ・ページ数・逆順）で並べ替える"""
        count = self.doc_tabs.count()
        if count <= 1:
            return False

        widgets = [self.doc_tabs.widget(idx) for idx in range(count)]
        if by == "reverse":
            desired = list(reversed(widgets))
            label = "現在の順番を逆順"
        else:
            valid_items = []
            missing_items = []
            no_file_items = []

            for idx, w in enumerate(widgets):
                tab = self._tab_map.get(w)
                path = tab.current_file_path if tab is not None else ""
                if not path:
                    no_file_items.append(w)
                    continue
                name_key = _natural_sort_key(path)
                ext = os.path.splitext(path)[1].lower()
                folder_key = os.path.normcase(os.path.dirname(os.path.abspath(path)))
                page_count = max(1, tab.total_page_count()) if (tab is not None and tab.scene.bg_item is not None) else 0

                if by in ("mtime", "size"):
                    try:
                        st = os.stat(path)
                        metric = st.st_mtime if by == "mtime" else st.st_size
                        valid_items.append((metric, name_key, idx, w))
                    except OSError:
                        missing_items.append((name_key, idx, w))
                elif by == "type":
                    valid_items.append((ext, name_key, idx, w))
                elif by == "folder":
                    valid_items.append((folder_key, name_key, idx, w))
                elif by == "page_count":
                    valid_items.append((page_count, name_key, idx, w))
                else:
                    valid_items.append((name_key, name_key, idx, w))

            # 同値時は常にファイル名自然順の昇順になるよう先に安定ソートしておく
            valid_items.sort(key=lambda item: (item[1], item[2]))
            valid_items.sort(key=lambda item: item[0], reverse=bool(descending))
            missing_items.sort(key=lambda item: (item[0], item[1]))
            desired = (
                [item[3] for item in valid_items]
                + [item[2] for item in missing_items]
                + no_file_items
            )
            labels = {
                ("name", False): "ファイル名（昇順）",
                ("name", True): "ファイル名（降順）",
                ("mtime", True): "更新日時（新しい順）",
                ("mtime", False): "更新日時（古い順）",
                ("type", False): "種類・拡張子（昇順）",
                ("type", True): "種類・拡張子（降順）",
                ("size", True): "ファイルサイズ（大きい順）",
                ("size", False): "ファイルサイズ（小さい順）",
                ("folder", False): "フォルダ順（昇順）",
                ("folder", True): "フォルダ順（降順）",
                ("page_count", True): "ページ数（多い順）",
                ("page_count", False): "ページ数（少ない順）",
            }
            label = labels.get((by, bool(descending)), "ファイル名（昇順）")

        changed = desired != widgets
        if changed:
            bar = self.doc_tabs.tabBar()
            for target_idx, widget in enumerate(desired):
                cur_idx = self.doc_tabs.indexOf(widget)
                if cur_idx != target_idx and cur_idx >= 0:
                    bar.moveTab(cur_idx, target_idx)

        if notify:
            if changed:
                self.show_toast(f"タブを並べ替えました: {label}", 2000)
            else:
                self.show_toast(f"すでに {label} で並んでいます", 1600)
        return changed
    def sort_tabs_by_filename(self):
        """ファイル付きタブをファイル名の昇順（自然順）に並べ替える"""
        self.sort_tabs(by="name", descending=False, notify=False)
    def handle_thumbnail_page_action(self, action, page_idx):
        """左サムネイル右クリックからPDF/複数ページ.hwiのページを直接編集する"""
        tab = self._active_doc_tab
        if tab is None or not _is_qt_alive(tab.scene):
            return
        total = tab.total_page_count()
        if total <= 0 or not (0 <= page_idx < total):
            return
        self._commit_pending_property_state()
        was_continuous = tab.is_continuous_active
        self._stash_current_pdf_page_state()
        if was_continuous:
            self._exit_continuous_mode(tab)

        from PyQt6.QtWidgets import QFileDialog, QInputDialog, QLineEdit
        from hmi_app.constants import FILE_DIALOG_IMAGE_PDF_FILTER
        from hmi_app.helpers import _get_pymupdf, qimage_to_bytes, render_pdf_page_to_pixmap
        from hmi_app.image_io import load_qimage_any

        fitz = _get_pymupdf()
        doc = tab.current_pdf_doc

        def _remap_states_insert(at_idx, new_state=None, count=1):
            if count <= 0:
                return
            new_states = {}
            new_mod = set()
            for k, v in tab.pdf_page_states.items():
                new_states[k + count if k >= at_idx else k] = v
            for k in tab.pdf_modified_pages:
                new_mod.add(k + count if k >= at_idx else k)
            if isinstance(new_state, list):
                for offset, st in enumerate(new_state):
                    if st is not None:
                        new_states[at_idx + offset] = st
            elif new_state is not None:
                new_states[at_idx] = new_state
            for offset in range(count):
                new_mod.add(at_idx + offset)
            tab.pdf_page_states = new_states
            tab.pdf_modified_pages = new_mod

        def _auth_inserted_pdf(ins_doc):
            if not ins_doc.needs_pass:
                return True
            pw, ok = QInputDialog.getText(
                self, "パスワード保護されたPDF", "挿入するPDFのパスワードを入力してください:",
                QLineEdit.EchoMode.Password,
            )
            if not ok or not ins_doc.authenticate(pw):
                if ok:
                    QMessageBox.warning(self, "エラー", "パスワードが正しくありません。")
                return False
            return True

        def _remap_states_delete(del_idx):
            new_states = {}
            new_mod = set()
            for k, v in tab.pdf_page_states.items():
                if k == del_idx:
                    continue
                new_states[k - 1 if k > del_idx else k] = v
            for k in tab.pdf_modified_pages:
                if k == del_idx:
                    continue
                new_mod.add(k - 1 if k > del_idx else k)
            tab.pdf_page_states = new_states
            tab.pdf_modified_pages = new_mod

        def _rotate_state_dict(st, angle_deg):
            if not st:
                return st
            tmp = AnnotationScene()
            tmp.restore_scene_state(st)
            if self._rotate_scene_contents(tmp, angle_deg):
                return tmp.get_scene_state()
            return dict(st)

        def _copy_state_dict(st):
            if not st:
                return None
            out = dict(st)
            if "items" in out and isinstance(out["items"], list):
                out["items"] = [dict(d) for d in out["items"]]
            bg = out.get("bg_pixmap")
            if isinstance(bg, QPixmap) and not bg.isNull():
                out["bg_pixmap"] = bg.copy()
            return out

        target_page = page_idx
        action_completed = False
        try:
            if action in ("rot90", "rot_90", "rot180"):
                angle = 90 if action == "rot90" else (-90 if action == "rot_90" else 180)
                if doc is not None:
                    pg = doc.load_page(page_idx)
                    pg.set_rotation((pg.rotation + angle) % 360)
                if page_idx in tab.pdf_page_states:
                    tab.pdf_page_states[page_idx] = _rotate_state_dict(tab.pdf_page_states[page_idx], angle)
                tab.pdf_modified_pages.add(page_idx)
                tab.pdf_thumbnail_cache.pop(page_idx, None)
                self.show_toast(f"{page_idx + 1} ページ目を回転しました", 1800)

            elif action == "duplicate":
                if doc is not None:
                    tmp_doc = fitz.open()
                    try:
                        tmp_doc.insert_pdf(doc, from_page=page_idx, to_page=page_idx)
                        doc.insert_pdf(tmp_doc, start_at=page_idx + 1)
                    finally:
                        tmp_doc.close()
                else:
                    tab.virtual_page_count += 1
                dup_state = _copy_state_dict(tab.pdf_page_states[page_idx]) if page_idx in tab.pdf_page_states else None
                _remap_states_insert(page_idx + 1, dup_state)
                tab.pdf_thumbnail_cache.clear()
                target_page = page_idx + 1
                self.show_toast(f"{page_idx + 1} ページ目を複製しました", 1800)

            elif action == "insert_blank":
                if doc is not None:
                    ref_r = doc.load_page(page_idx).rect
                    doc.new_page(pno=page_idx + 1, width=ref_r.width, height=ref_r.height)
                    _remap_states_insert(page_idx + 1, None)
                else:
                    ref_bg = tab.pdf_page_states.get(page_idx, {}).get("bg_pixmap")
                    w = ref_bg.width() if isinstance(ref_bg, QPixmap) and not ref_bg.isNull() else 1240
                    h = ref_bg.height() if isinstance(ref_bg, QPixmap) and not ref_bg.isNull() else 1754
                    blank = QPixmap(w, h)
                    blank.fill(Qt.GlobalColor.white)
                    tab.virtual_page_count += 1
                    _remap_states_insert(page_idx + 1, {
                        "items": [], "bg_pixmap": blank,
                        "bg_rect": QRectF(blank.rect()), "original_image_rect": QRectF(blank.rect()),
                        "next_stamp_number": 1,
                    })
                tab.pdf_thumbnail_cache.clear()
                target_page = page_idx + 1
                self.show_toast(f"{page_idx + 2} ページ目に白紙を挿入しました", 1800)

            elif action == "insert_file":
                path, _ = QFileDialog.getOpenFileName(
                    self, "挿入するPDFまたは画像を選択", self.current_dir or os.path.expanduser("~"), FILE_DIALOG_IMAGE_PDF_FILTER
                )
                if not path:
                    return
                ext = os.path.splitext(path)[1].lower()
                if doc is not None:
                    if ext == ".pdf":
                        ins_doc = fitz.open(path)
                        try:
                            if not _auth_inserted_pdf(ins_doc):
                                return
                            n = len(ins_doc)
                            if n <= 0:
                                return
                            doc.insert_pdf(ins_doc, start_at=page_idx + 1)
                            _remap_states_insert(page_idx + 1, None, count=n)
                        finally:
                            ins_doc.close()
                    else:
                        qimg = load_qimage_any(path, page_index=0)
                        if qimg.isNull():
                            QMessageBox.warning(self, "エラー", "画像を読み込めませんでした。")
                            return
                        img_bytes = qimage_to_bytes(qimg, "PNG", 95)
                        pg = doc.new_page(pno=page_idx + 1, width=float(qimg.width()) * 0.75, height=float(qimg.height()) * 0.75)
                        pg.insert_image(pg.rect, stream=img_bytes)
                        _remap_states_insert(page_idx + 1, None)
                elif ext == ".pdf":
                    ins_doc = fitz.open(path)
                    try:
                        if not _auth_inserted_pdf(ins_doc):
                            return
                        n = len(ins_doc)
                        if n <= 0:
                            return
                        inserted_states = []
                        for p_i in range(n):
                            pm = render_pdf_page_to_pixmap(ins_doc.load_page(p_i))
                            inserted_states.append({
                                "items": [], "bg_pixmap": pm,
                                "bg_rect": QRectF(pm.rect()), "original_image_rect": QRectF(pm.rect()),
                                "next_stamp_number": 1,
                            })
                        tab.virtual_page_count += n
                        _remap_states_insert(page_idx + 1, inserted_states, count=n)
                    finally:
                        ins_doc.close()
                else:
                    qimg = load_qimage_any(path, page_index=0)
                    if qimg.isNull():
                        QMessageBox.warning(self, "エラー", "画像を読み込めませんでした。")
                        return
                    pm = QPixmap.fromImage(qimg)
                    tab.virtual_page_count += 1
                    _remap_states_insert(page_idx + 1, {
                        "items": [], "bg_pixmap": pm,
                        "bg_rect": QRectF(pm.rect()), "original_image_rect": QRectF(pm.rect()),
                        "next_stamp_number": 1,
                    })
                tab.pdf_thumbnail_cache.clear()
                target_page = page_idx + 1
                self.show_toast("ページを挿入しました", 1800)

            elif action == "delete":
                if total <= 1:
                    QMessageBox.information(self, "案内", "最後の1ページは削除できません。")
                    return
                if doc is not None:
                    doc.delete_page(page_idx)
                else:
                    tab.virtual_page_count -= 1
                _remap_states_delete(page_idx)
                tab.pdf_thumbnail_cache.clear()
                target_page = max(0, min(tab.total_page_count() - 1, page_idx))
                self.show_toast(f"{page_idx + 1} ページ目を削除しました", 1800)
            else:
                return

            action_completed = True
            tab.current_pdf_page = max(0, min(max(0, tab.total_page_count() - 1), target_page))
            if was_continuous and self.pdf_nav_wheel_mode == "continuous" and tab.total_page_count() > 1:
                self._enter_continuous_mode(tab, stash_current=False)
                self._scroll_to_continuous_page(tab, tab.current_pdf_page)
            else:
                self.load_pdf_page()
            tab.scene.has_unsaved_changes = True
            if hasattr(self, "pdf_search_bar") and _is_qt_alive(self.pdf_search_bar) and self.pdf_search_bar.isVisible():
                self._on_pdf_search_query(self.pdf_search_bar.edit.text())
            self.update_ui_state()
        except Exception as e:
            QMessageBox.warning(self, "ページ操作エラー", f"ページ操作中にエラーが発生しました。\n{e}")
        finally:
            if (
                not action_completed
                and was_continuous
                and self.pdf_nav_wheel_mode == "continuous"
                and tab.total_page_count() > 1
            ):
                self._enter_continuous_mode(tab, stash_current=False)

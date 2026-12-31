"""ファイル入出力・上書き保護制御・まとめ保存・外部オープン・終了処理"""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPixmap
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QLineEdit, QMessageBox
from hmi_app.constants import APP_NAME, FILE_DIALOG_OPEN_FILTER, SUPPORTED_OPEN_EXTS
from hmi_app.icons import get_svg_icon
from hmi_app.theme import apply_scaled_stylesheet
from hmi_app.image_io import load_qimage_with_page_count, save_qimage_any_atomic
from hmi_app.helpers import (
    _calc_pdf_page_pixel_size,
    _get_pymupdf,
    _is_qt_alive,
    _natural_sort_key,
    _normalize_recent_files,
    _write_json_atomic,
    create_progress_dialog,
    qimage_to_bytes,
    render_pdf_page_to_pixmap,
)
from hmi_app.dialogs import NewCanvasDialog
from hmi_app.file_tools import FileToolsDialog, SUPPORTED_TOOL_EXTS
from hmi_app.save_options import (
    SAVE_FORMAT_OPTIONS,
    SaveOptionsDialog,
    build_sized_filename,
    default_save_options,
    estimate_image_bytes,
    estimate_json_bytes,
    format_file_size,
    normalize_save_options,
    transform_image_for_save,
)
from hmi_app.serializer import (
    deserialize_project,
    deserialize_workspace_tabs,
    serialize_project,
    serialize_scene_state_dict,
    serialize_workspace_tabs,
)


class FileOpsMixin:
    """ファイル入出力・上書き保護制御・まとめ保存・外部オープン・終了処理"""

    def _find_overwrite_protected_tab(self, file_path):
        """指定パスを開いていて上書き禁止が有効なタブがあれば返す"""
        if not file_path:
            return None
        norm = os.path.normcase(os.path.abspath(file_path))
        for i in range(self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            tab = self._tab_map.get(w)
            if (
                tab is not None
                and tab.overwrite_protected
                and tab.current_file_path
                and os.path.normcase(os.path.abspath(tab.current_file_path)) == norm
            ):
                return tab
        return None
    def _add_recent_file(self, file_path):
        norm = os.path.normpath(file_path)
        updated = [p for p in self.recent_files if os.path.normcase(p) != os.path.normcase(norm)]
        updated.insert(0, norm)
        self.recent_files = _normalize_recent_files(updated)
        self._update_app_settings({"recent_files": list(self.recent_files)})
        self._rebuild_recent_menu()
    def _rebuild_recent_menu(self):
        if not hasattr(self, "recent_menu"):
            return
        self.recent_menu.clear()
        if not self.recent_files:
            empty_act = self.recent_menu.addAction("（履歴なし）")
            empty_act.setEnabled(False)
            return
        for path in self.recent_files:
            act = self.recent_menu.addAction(os.path.basename(path))
            act.setToolTip(path)
            act.triggered.connect(lambda checked=False, p=path: self.open_file_path(p))
        self.recent_menu.addSeparator()
        clear_act = self.recent_menu.addAction("履歴をクリア")
        clear_act.triggered.connect(self._clear_recent_files)
    def _clear_recent_files(self):
        self.recent_files.clear()
        self._update_app_settings({"recent_files": []})
        self._rebuild_recent_menu()
    def _on_file_dropped(self, file_path, insert_as_annotation):
        self._on_files_dropped([file_path], insert_as_annotation)
    def _on_files_dropped(self, file_paths, insert_as_annotation):
        ordered = sorted(file_paths, key=_natural_sort_key)
        opened_any = False
        for file_path in ordered:
            if insert_as_annotation and self.scene.bg_item is not None and os.path.splitext(file_path)[1].lower() != ".hwi":
                self._insert_image_from_path(file_path)
            else:
                self.open_file_path(file_path)
                opened_any = True
        if opened_any:
            self.sort_tabs_by_filename()
    def _sync_overwrite_protect_ui(self):
        """上書き禁止の現在状態をツールバー・ステータスバー・メニュー・保存ボタンへ分かりやすく同期"""
        has_tab = self._active_doc_tab is not None
        is_protected = self._overwrite_protected

        if is_protected:
            btn_text = "上書き禁止中"
            tip_text = "上書き禁止中: 元のファイルへの上書きは禁止されています（クリックで許可に切替 / 右「▾」で初期設定変更）"
            tb_icon = get_svg_icon("lock", color="#FFFFFF", active_color="#FFFFFF", size=14)
            sb_icon = get_svg_icon("lock", color="#B71C1C", active_color="#B71C1C", size=13)
            tb_style = (
                "QToolButton { background-color: #C62828; border: 1px solid #991B1B; border-radius: 4px; "
                "color: #FFFFFF; font-size: 8.5pt; font-weight: bold; padding: 1px 18px 1px 5px; min-height: 18px; }"
                "QToolButton:hover { background-color: #B71C1C; border-color: #7F1D1D; }"
                "QToolButton::menu-button { width: 15px; border-left: 1px solid rgba(255, 255, 255, 0.38); "
                "border-top-right-radius: 4px; border-bottom-right-radius: 4px; }"
                "QToolButton::menu-button:hover { background-color: rgba(255, 255, 255, 0.22); }"
            )
            sb_style = (
                "QToolButton { background-color: #FDECEA; border: 1px solid #E57373; border-radius: 3px; "
                "color: #B71C1C; font-size: 8pt; font-weight: bold; padding: 0px 6px; min-height: 15px; }"
                "QToolButton:hover { background-color: #FADBD8; border-color: #C62828; }"
            )
        else:
            btn_text = "上書き可"
            tip_text = "上書き許可中: Ctrl+S等で上書き保存できます（クリックでこのタブを上書き禁止 / 右「▾」で初期設定変更）"
            tb_icon = get_svg_icon("unlock", color="#4A5568", active_color="#4A5568", size=14)
            sb_icon = get_svg_icon("unlock", color="#57606A", active_color="#57606A", size=13)
            tb_style = (
                "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D0DA; border-radius: 4px; "
                "color: #4A5568; font-size: 8.5pt; font-weight: normal; padding: 1px 18px 1px 5px; min-height: 18px; }"
                "QToolButton:hover { background-color: #E8F1FA; border-color: #8FB5DE; color: #1B2430; }"
                "QToolButton::menu-button { width: 15px; border-left: 1px solid #D0D7DE; "
                "border-top-right-radius: 4px; border-bottom-right-radius: 4px; }"
                "QToolButton::menu-button:hover { background-color: rgba(0, 95, 184, 0.14); }"
            )
            sb_style = (
                "QToolButton { background-color: #F6F8FA; border: 1px solid #D0D7DE; border-radius: 3px; "
                "color: #57606A; font-size: 8pt; font-weight: normal; padding: 0px 6px; min-height: 15px; }"
                "QToolButton:hover { background-color: #E8F1FA; border-color: #8FB5DE; color: #1B2430; }"
            )

        if hasattr(self, "overwrite_protect_action"):
            self.overwrite_protect_action.setEnabled(has_tab)
            self.overwrite_protect_action.blockSignals(True)
            try:
                self.overwrite_protect_action.setChecked(is_protected)
            finally:
                self.overwrite_protect_action.blockSignals(False)
            self.overwrite_protect_action.setToolTip(tip_text)

        for attr, st, ic in (("overwrite_protect_btn", tb_style, tb_icon), ("status_overwrite_btn", sb_style, sb_icon)):
            btn = getattr(self, attr, None)
            if _is_qt_alive(btn):
                btn.setEnabled(has_tab)
                btn.blockSignals(True)
                try:
                    btn.setChecked(is_protected)
                finally:
                    btn.blockSignals(False)
                btn.setText(btn_text)
                btn.setIcon(ic)
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                btn.setToolTip(tip_text)
                apply_scaled_stylesheet(btn, st)

        if hasattr(self, "save_action"):
            if is_protected and self.current_file_path:
                self.save_action.setToolTip("上書き禁止中のため「名前を付けて保存」を案内します (Ctrl+S)")
            else:
                self.save_action.setToolTip("上書き保存 (Ctrl+S)")
    def toggle_overwrite_protection(self, checked=None):
        """現在アクティブなタブの上書き禁止状態を切り替える"""
        tab = self._active_doc_tab
        if tab is None:
            return
        tab.overwrite_protected = (not tab.overwrite_protected) if checked is None else bool(checked)
        self.update_ui_state()
        if tab.overwrite_protected:
            self.show_toast("🔒 このタブを上書き禁止にしました")
        elif self.current_ext in (".pdf", ".hwi"):
            kind = "PDF" if self.current_ext == ".pdf" else "プロジェクト(.hwi)"
            self.show_toast(f"🔓 このタブの上書き禁止を解除しました（{kind}既定の変更は「▾」→設定保存）", 3000)
        else:
            self.show_toast("🔓 このタブの上書き禁止を解除しました")
    def _abort_if_overwrite_protected(self, file_path):
        """保存先に上書き禁止中の開かれたファイルがあれば警告を出してTrueを返す"""
        protected_tab = self._find_overwrite_protected_tab(file_path)
        if protected_tab is None:
            return False
        QMessageBox.warning(
            self,
            "上書き禁止",
            f"「{os.path.basename(file_path)}」は上書き禁止が有効なため上書き保存できません。\n\n"
            "別のファイル名を指定して保存するか、対象タブの「🔒 上書き禁止」を解除してください。",
        )
        return True
    def _set_overwrite_default_flag(self, attr_name, setting_key, action_attr, kind_label, enabled, persist=True):
        """PDF/画像を開いたときの初期上書き禁止フラグを一元的に更新する"""
        val = bool(enabled)
        setattr(self, attr_name, val)
        act = getattr(self, action_attr, None)
        if act is not None:
            act.blockSignals(True)
            try:
                act.setChecked(val)
            finally:
                act.blockSignals(False)
        if persist:
            self._update_app_settings({setting_key: val})
            state_txt = "有効" if val else "無効"
            self.show_toast(f"{kind_label}を開いたときの初期上書き禁止を{state_txt}にしました（「⚙️ 設定保存」で確定）", 3000)
    def set_pdf_overwrite_default(self, enabled, persist=True):
        """PDFを開いたときの初期上書き禁止設定を変更する"""
        self._set_overwrite_default_flag(
            "pdf_overwrite_protected",
            "pdf_overwrite_protected",
            "pdf_overwrite_default_action",
            "PDF",
            enabled,
            persist=persist,
        )
    def set_image_overwrite_default(self, enabled, persist=True):
        """画像を開いたときの初期上書き禁止設定を変更する"""
        self._set_overwrite_default_flag(
            "image_overwrite_protected",
            "image_overwrite_protected",
            "image_overwrite_default_action",
            "画像",
            enabled,
            persist=persist,
        )
    def set_hwi_overwrite_default(self, enabled, persist=True):
        """プロジェクト(.hwi)を開いたときの初期上書き禁止設定を変更する"""
        self._set_overwrite_default_flag(
            "hwi_overwrite_protected",
            "hwi_overwrite_protected",
            "hwi_overwrite_default_action",
            "プロジェクト(.hwi)",
            enabled,
            persist=persist,
        )
    def _handle_protected_overwrite_attempt(self, target_ext=""):
        """上書き禁止が有効な元ファイルへの上書き保存を阻止し、別名保存を案内する（阻止時はTrue）"""
        if not (self.current_file_path and self._overwrite_protected):
            return False
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("上書き禁止")
        box.setText(f"「{os.path.basename(self.current_file_path)}」は上書き禁止に設定されています。")
        box.setInformativeText(
            "元のファイルを保護するため、直接の上書き保存はできません。\n"
            "別ファイルとして「名前を付けて保存」を行うか、ツールバーの「🔒 上書き禁止」を解除してください。"
        )
        save_as_btn = box.addButton("名前を付けて保存...", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_as_btn)
        box.exec()
        if box.clickedButton() == save_as_btn:
            if target_ext == ".hwi" or self.current_ext == ".hwi":
                self.save_project_as()
            else:
                self.save_file_as()
        return True
    def check_unsaved_changes(self):
        self._commit_pending_property_state()
        if self._has_any_unsaved_changes():
            reply = QMessageBox.question(
                self, "確認", "保存されていない変更があります。\n現在の変更を破棄してもよろしいですか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            return reply == QMessageBox.StandardButton.Yes
        return True
    def _close_current_pdf(self):
        if self.current_pdf_doc is not None:
            with contextlib.suppress(Exception):
                self.current_pdf_doc.close()
            self.current_pdf_doc = None
        self.current_pdf_page = 0
        self.virtual_page_count = 0
        self.pdf_page_states.clear()
        self.pdf_modified_pages.clear()
    def _load_pixmap_as_new_canvas(self, pixmap, display_name=""):
        self._close_current_pdf()
        self.current_file_path = ""
        self.current_filename = display_name
        self.current_ext = ""
        if self._active_doc_tab is not None:
            self._active_doc_tab.custom_title = ""
        self._confirm_overwrite_original = False
        self._overwrite_protected = False
        self.zoom_reset()
        self.scene.set_background(pixmap)
        self.fit_to_view()
        self.update_ui_state()
    def create_new_canvas(self):
        """新規白紙キャンバスを新しいタブ（空タブがあれば再利用）で作成する"""
        dialog = NewCanvasDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            w, h, bg_color = dialog.get_values()
            self._prepare_tab_for_new_document()
            pixmap = QPixmap(w, h)
            pixmap.fill(bg_color)
            self._load_pixmap_as_new_canvas(pixmap, "canvas")
            self.show_toast(f"新規キャンバス ({w} × {h} px) を作成しました")
    def open_from_clipboard(self):
        """クリップボードにある画像を新しいタブ（空タブがあれば再利用）で開く"""
        clipboard = QGuiApplication.clipboard()
        if not clipboard or not clipboard.mimeData() or not clipboard.mimeData().hasImage():
            QMessageBox.information(self, "案内", "クリップボードに画像が見つかりませんでした。")
            return
        img = clipboard.image()
        if img.isNull():
            QMessageBox.warning(self, "エラー", "クリップボードから画像を読み込めませんでした。")
            return
        self._prepare_tab_for_new_document()
        self._load_pixmap_as_new_canvas(QPixmap.fromImage(img), "clipboard")
        self.show_toast("クリップボードの画像を開きました")
    def open_file(self):
        default_dir = self.current_dir if self.current_dir else os.path.expanduser("~")
        file_paths, _ = QFileDialog.getOpenFileNames(
            self, "ファイルを開く（複数選択可）", default_dir, FILE_DIALOG_OPEN_FILTER
        )
        if file_paths:
            for file_path in sorted(file_paths, key=_natural_sort_key):
                self.open_file_path(file_path, skip_confirm=True)
            self.sort_tabs_by_filename()
    def _finalize_opened_document(self, file_path):
        """ファイル読み込み成功後の履歴登録・UI同期・保護通知を共通実行する"""
        self._add_recent_file(file_path)
        self.update_ui_state()
        if self._overwrite_protected:
            self.show_toast("🔒 「上書き禁止中」で開きました（元ファイルを保護します）", 2800)
    def _rollback_failed_new_tab(self, created_new_tab, target_tab, prev_tab):
        """ファイル読み込み失敗時に新規作成した空タブを閉じ、元のタブへ正確に戻す"""
        if created_new_tab:
            self.close_tab(self._tab_index_of(target_tab))
            prev_idx = self._tab_index_of(prev_tab)
            if prev_idx >= 0:
                self.doc_tabs.setCurrentIndex(prev_idx)
    def open_file_path(self, file_path, skip_confirm=False):
        file_path = os.path.abspath(file_path)
        if not os.path.exists(file_path):
            QMessageBox.warning(self, "エラー", f"ファイルが見つかりませんでした。\n{file_path}")
            self.recent_files = [p for p in self.recent_files if os.path.normcase(p) != os.path.normcase(file_path)]
            self._update_app_settings({"recent_files": list(self.recent_files)})
            self._rebuild_recent_menu()
            return

        # すでに別タブで開いているファイルならそのタブへ切り替える
        existing_idx, _ = self._find_tab_by_path(file_path)
        if existing_idx >= 0:
            self.doc_tabs.setCurrentIndex(existing_idx)
            self.show_toast(f"既に開いているタブを表示しました: {os.path.basename(file_path)}", 1800)
            return

        ext = os.path.splitext(file_path)[1].lower()
        if ext not in SUPPORTED_OPEN_EXTS:
            QMessageBox.warning(self, "エラー", f"未対応のファイル形式です: {ext}")
            return

        prev_tab = self._active_doc_tab
        created_new_tab = False
        target_tab = self._prepare_tab_for_new_document()
        if target_tab is not prev_tab:
            created_new_tab = True

        try:
            if ext == ".hwi":
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    with open(file_path, encoding="utf-8") as f:
                        project_data = json.load(f)

                    if isinstance(project_data, dict) and project_data.get("type") == "workspace_tabs":
                        restored_tabs, active_rel_idx = deserialize_workspace_tabs(project_data)
                        created_widgets = []
                        base_dir = os.path.dirname(file_path)
                        for i, tdata in enumerate(restored_tabs):
                            if i == 0:
                                tab = target_tab
                            else:
                                tab = self._create_document_tab(switch=True)
                                created_widgets.append(tab.view)
                            self._close_tab_pdf(tab)
                            tab.view.reset_zoom()
                            states = tdata["states"]
                            cur_pg = tdata["current_page"]
                            tab.scene.load_state_as_clean(states[cur_pg], is_modified=False)
                            if len(states) > 1:
                                tab.virtual_page_count = len(states)
                                tab.current_pdf_page = cur_pg
                                tab.pdf_page_states = dict(enumerate(states))
                                tab.pdf_modified_pages.clear()
                            tab.current_file_path = ""
                            tab.current_dir = base_dir
                            tab.current_filename = tdata["filename"]
                            tab.current_ext = tdata["ext"]
                            tab.custom_title = tdata["title"] or (tdata["filename"] + tdata["ext"] if tdata["filename"] else "")
                            tab.confirm_overwrite_original = False
                            tab.overwrite_protected = False
                            tab.view.fit_scene_in_view()
                            self._update_tab_title(tab)
                        if created_widgets or target_tab is not None:
                            all_restored_views = [target_tab.view, *created_widgets]
                            target_view = all_restored_views[active_rel_idx]
                            target_idx = self.doc_tabs.indexOf(target_view)
                            if target_idx >= 0:
                                self.doc_tabs.setCurrentIndex(target_idx)
                        if self.pdf_nav_wheel_mode == "continuous":
                            for v in [target_tab.view, *created_widgets]:
                                rt = self._tab_map.get(v)
                                if rt is not None and rt.total_page_count() > 1:
                                    self._enter_continuous_mode(rt)
                        self._add_recent_file(file_path)
                        self.update_ui_state()
                        self.show_toast(f"{len(restored_tabs)}個のタブを復元しました")
                        return

                    self._close_current_pdf()
                    self.zoom_reset()
                    states, cur_idx = deserialize_project(project_data, self.scene)
                    if len(states) > 1:
                        self.virtual_page_count = len(states)
                        self.current_pdf_page = cur_idx
                        self.pdf_page_states = dict(enumerate(states))
                        self.pdf_modified_pages.clear()
                    self.current_file_path = file_path
                    self.current_dir = os.path.dirname(file_path)
                    self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                    self.current_ext = ".hwi"
                    if self._active_doc_tab is not None:
                        self._active_doc_tab.custom_title = ""
                    self._confirm_overwrite_original = False
                    self._overwrite_protected = self.hwi_overwrite_protected
                    if len(states) > 1 and self.pdf_nav_wheel_mode == "continuous":
                        self._enter_continuous_mode(self._active_doc_tab)
                    else:
                        self.fit_to_view()
                    self._finalize_opened_document(file_path)
                finally:
                    QApplication.restoreOverrideCursor()

            elif ext == ".pdf":
                doc = _get_pymupdf().open(file_path)
                doc_handed_off = False
                try:
                    if doc.needs_pass:
                        pw, ok = QInputDialog.getText(
                            self, "パスワード保護されたPDF", "PDFを開くパスワードを入力してください:",
                            QLineEdit.EchoMode.Password
                        )
                        if not ok or not doc.authenticate(pw):
                            if ok:
                                QMessageBox.warning(self, "エラー", "パスワードが正しくありません。")
                            self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
                            return
                    if len(doc) == 0:
                        QMessageBox.warning(self, "エラー", "このPDFにはページが含まれていません。")
                        self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
                        return

                    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                    try:
                        self._close_current_pdf()
                        self.current_pdf_doc = doc
                        doc_handed_off = True
                        self.current_pdf_page = 0
                        self.current_file_path = file_path
                        self.current_dir = os.path.dirname(file_path)
                        self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                        self.current_ext = ".pdf"
                        self._confirm_overwrite_original = True
                        self._overwrite_protected = self.pdf_overwrite_protected
                        self.zoom_reset()
                        self.load_pdf_page()
                        self._finalize_opened_document(file_path)
                    finally:
                        QApplication.restoreOverrideCursor()
                finally:
                    if not doc_handed_off:
                        with contextlib.suppress(Exception):
                            doc.close()

            else:
                image, tif_pages = load_qimage_with_page_count(file_path, page_index=0)
                if image.isNull():
                    QMessageBox.warning(self, "エラー", "画像の読み込みに失敗しました。")
                    self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
                    return
                self._close_current_pdf()
                self.current_file_path = file_path
                self.current_dir = os.path.dirname(file_path)
                self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                self.current_ext = ext
                self._confirm_overwrite_original = True
                self._overwrite_protected = self.image_overwrite_protected
                self.zoom_reset()
                self.scene.set_background(QPixmap.fromImage(image))
                self.fit_to_view()
                self._finalize_opened_document(file_path)
                if tif_pages > 1:
                    self.show_toast(
                        f"全{tif_pages}ページのTIFFの先頭を表示しました（全頁処理は「回転/分割/結合」をご利用ください）",
                        3800,
                    )

        except Exception as e:
            self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
            QMessageBox.warning(self, "エラー", f"ファイルの読み込みに失敗しました。\n{e}")
    def save_file(self):
        """開いたファイル形式と同じ形式で上書き保存（上書き禁止または初回確認で元ファイルを保護）"""
        if not self.current_file_path:
            return self.save_file_as()
        if self._handle_protected_overwrite_attempt():
            return None
        if self._confirm_overwrite_original and self.current_ext != ".hwi":
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("元ファイルの上書き確認")
            box.setText(
                f"元のファイル「{os.path.basename(self.current_file_path)}」に直接上書き保存しますか？\n"
                "（元の画像・PDFを残したい場合は「別名で保存」をおすすめします）"
            )
            save_as_btn = box.addButton("別名で保存 (推奨)", QMessageBox.ButtonRole.AcceptRole)
            overwrite_btn = box.addButton("このまま上書き保存", QMessageBox.ButtonRole.DestructiveRole)
            cancel_btn = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(save_as_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked == cancel_btn:
                return None
            if clicked == save_as_btn:
                return self.save_file_as()
            if clicked == overwrite_btn:
                self._confirm_overwrite_original = False
        self.perform_actual_save(self.current_file_path)
        return None
    @staticmethod
    def _safe_file_size_suffix(file_path):
        with contextlib.suppress(OSError):
            return f"（{format_file_size(os.path.getsize(file_path))}）"
        return ""

    @staticmethod
    def _render_pdf_page_qimage(page, target_dpi, max_dim=3600):
        _, _, zoom = _calc_pdf_page_pixel_size(page, target_dpi=target_dpi, max_dim=max_dim)
        pix = page.get_pixmap(matrix=_get_pymupdf().Matrix(zoom, zoom), alpha=False)
        if pix.width <= 0 or pix.height <= 0:
            raise RuntimeError("PDFページの画像化に失敗しました。")
        samples = pix.samples
        img = QImage(samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        if img.isNull():
            raise RuntimeError("PDFページの画像変換に失敗しました。")
        return img

    @staticmethod
    def _encode_pdf_image_bytes(image, opts, orig_rect=None):
        dpi = int(opts["pdf_dpi"])
        target_size = None
        if orig_rect is not None:
            tw = max(16, round(float(orig_rect.width) * dpi / 72.0))
            if tw < image.width():
                th = max(16, round(float(image.height()) * (tw / max(1.0, float(image.width())))))
                target_size = (tw, th)
        elif dpi < 150:
            scale = dpi / 150.0
            target_size = (max(16, round(image.width() * scale)), max(16, round(image.height() * scale)))
        processed = transform_image_for_save(image, grayscale=opts["grayscale"], target_size=target_size)
        return qimage_to_bytes(processed, "JPEG", opts["jpeg_quality"]), processed

    def _render_current_export_image(self, save_ext):
        is_jpeg = save_ext in (".jpg", ".jpeg")
        bg_fill = Qt.GlobalColor.white if is_jpeg else Qt.GlobalColor.transparent
        tab = self._active_doc_tab
        if tab is not None and tab.is_continuous_active and tab.continuous_page_rects:
            cur = max(0, min(len(tab.continuous_page_rects) - 1, tab.current_pdf_page))
            self._ensure_continuous_visible_pages(tab)
            pr = tab.continuous_page_rects[cur]
            return self._render_scene_region_to_image(self.scene, pr, bg_fill)
        return self._render_scene_to_image(self.scene, bg_fill)

    @staticmethod
    def _reveal_file_in_explorer(file_path):
        """保存したファイルのフォルダをWindowsエクスプローラーで開き、対象ファイルを選択状態にする"""
        if sys.platform != "win32" or not file_path or not os.path.exists(file_path):
            return False
        norm_path = os.path.normpath(os.path.abspath(file_path))
        with contextlib.suppress(Exception):
            subprocess.Popen(f'explorer.exe /select,"{norm_path}"')
            return True
        return False

    def _build_format_save_provider(self, save_ext, is_batch=False):
        """指定形式の容量見積もり器・基準サイズ・画素数情報を返す"""
        tabs = self._content_tabs() if is_batch else ([self._active_doc_tab] if self._active_doc_tab is not None else [])
        if not tabs:
            return {"base_size_bytes": None, "pixel_size": None, "total_pages": 1, "has_unmodified_pdf_pages": False, "estimator": None}

        total_pages = 0
        has_unmodified_pdf = False
        for t in tabs:
            tp = max(1, t.total_page_count())
            total_pages += tp
            if t.current_pdf_doc is not None and len(t.pdf_modified_pages) < len(t.current_pdf_doc):
                has_unmodified_pdf = True

        base_size = None
        pixel_size = None
        estimator = None

        if save_ext in (".jpg", ".jpeg", ".png", ".bmp"):
            if self.scene.bg_item is None:
                return {"base_size_bytes": None, "pixel_size": None, "total_pages": 1, "has_unmodified_pdf_pages": False, "estimator": None}
            if self.scene.pending_text_item is not None:
                self.scene.removeItem(self.scene.pending_text_item)
                self.scene.pending_text_item = None
                self.set_tool("select")
            sample_img = self._render_current_export_image(save_ext)
            pixel_size = (sample_img.width(), sample_img.height())
            base_size = estimate_image_bytes(sample_img, save_ext, default_save_options())

            def _est_img(opts, _img=sample_img, _ext=save_ext):
                return estimate_image_bytes(_img, _ext, opts), False

            estimator = _est_img

        elif save_ext == ".pdf":
            samples = []
            unmod_cache = {}
            for t in tabs:
                if t.current_pdf_doc is not None and len(t.current_pdf_doc) > 0:
                    self._stash_tab_pdf_page_state(t)
                    for i in range(len(t.current_pdf_doc)):
                        orig_r = t.current_pdf_doc.load_page(i).rect
                        if i in t.pdf_modified_pages:
                            if (not t.is_continuous_active) and i == t.current_pdf_page:
                                im = self._render_scene_to_image(t.scene, Qt.GlobalColor.white)
                                samples.append(("mod_img", im, orig_r))
                            elif i in t.pdf_page_states:
                                im = self._render_state_to_image(t.pdf_page_states[i], Qt.GlobalColor.white)
                                samples.append(("mod_img", im, orig_r))
                            else:
                                samples.append(("unmod_pdf", (t.current_pdf_doc, i), orig_r))
                        else:
                            samples.append(("unmod_pdf", (t.current_pdf_doc, i), orig_r))
                        if len(samples) >= 2:
                            break
                elif t.virtual_page_count > 1:
                    self._stash_tab_pdf_page_state(t)
                    i = max(0, min(t.virtual_page_count - 1, t.current_pdf_page))
                    if (not t.is_continuous_active) and i == t.current_pdf_page:
                        im = self._render_scene_to_image(t.scene, Qt.GlobalColor.white)
                    else:
                        im = self._render_state_to_image(t.pdf_page_states[i], Qt.GlobalColor.white)
                    samples.append(("mod_img", im, None))
                else:
                    im = self._render_scene_to_image(t.scene, Qt.GlobalColor.white)
                    samples.append(("mod_img", im, None))
                if len(samples) >= 2:
                    break

            src_file_size = None
            if (not is_batch) and self.current_ext == ".pdf" and self.current_file_path and os.path.exists(self.current_file_path):
                with contextlib.suppress(OSError):
                    src_file_size = os.path.getsize(self.current_file_path)

            def _est_pdf(opts, _samples=samples, _total=total_pages, _cache=unmod_cache, _src_size=src_file_size):
                if not _samples:
                    return None, False
                per_sample = []
                for kind, data, orig_r in _samples:
                    if kind == "mod_img":
                        b, _ = self._encode_pdf_image_bytes(data, opts, orig_rect=orig_r)
                        per_sample.append(len(b) + 1200)
                    else:
                        doc_obj, p_idx = data
                        if opts["pdf_recompress_all"]:
                            ck = (id(doc_obj), p_idx, int(opts["pdf_dpi"]))
                            im = _cache.get(ck)
                            if im is None:
                                im = self._render_pdf_page_qimage(doc_obj.load_page(p_idx), opts["pdf_dpi"])
                                _cache[ck] = im
                            b, _ = self._encode_pdf_image_bytes(im, opts, orig_rect=orig_r)
                            per_sample.append(len(b) + 1200)
                        elif _src_size is not None and _total > 0:
                            per_sample.append(_src_size / _total)
                        else:
                            tmp_d = _get_pymupdf().open()
                            try:
                                tmp_d.insert_pdf(doc_obj, from_page=p_idx, to_page=p_idx)
                                per_sample.append(len(tmp_d.tobytes(deflate=True, garbage=4)))
                            finally:
                                tmp_d.close()
                avg = sum(per_sample) / len(per_sample)
                return max(512, int(round(avg * _total))), (_total > len(_samples))

            base_est, _ = _est_pdf(default_save_options())
            base_size = src_file_size if src_file_size else base_est
            estimator = _est_pdf

        elif save_ext == ".hwi":
            first_tab = tabs[0]
            if first_tab.total_page_count() > 1:
                self._stash_tab_pdf_page_state(first_tab)
                cur_i = max(0, min(first_tab.total_page_count() - 1, first_tab.current_pdf_page))
                if (not first_tab.is_continuous_active) and cur_i == first_tab.current_pdf_page:
                    st = first_tab.scene.get_scene_state()
                elif cur_i in first_tab.pdf_page_states:
                    st = first_tab.pdf_page_states[cur_i]
                elif first_tab.current_pdf_doc is not None:
                    px = render_pdf_page_to_pixmap(first_tab.current_pdf_doc.load_page(cur_i))
                    st = {"items": [], "bg_pixmap": px, "bg_rect": QRectF(px.rect()), "original_image_rect": QRectF(px.rect()), "next_stamp_number": 1}
                else:
                    st = first_tab.scene.get_scene_state()
            else:
                st = first_tab.scene.get_scene_state()

            def _est_hwi(opts, _st=st, _total=total_pages):
                payload = serialize_scene_state_dict(_st, jpeg_quality=opts["jpeg_quality"])
                est = estimate_json_bytes(payload) * _total
                return max(128, int(est)), (_total > 1)

            base_size, _ = _est_hwi(default_save_options())
            estimator = _est_hwi

        return {
            "base_size_bytes": base_size,
            "pixel_size": pixel_size,
            "total_pages": total_pages,
            "has_unmodified_pdf_pages": has_unmodified_pdf,
            "estimator": estimator,
        }

    def _prompt_save_options(self, file_path, is_batch=False):
        """固定パスに対する容量・画質調整ダイアログを開き、確定オプション（キャンセル時None）を返す"""
        save_ext = os.path.splitext(file_path)[1].lower()
        prov = self._build_format_save_provider(save_ext, is_batch=is_batch)
        dlg = SaveOptionsDialog(
            self,
            file_path,
            save_ext,
            base_size_bytes=prov["base_size_bytes"],
            pixel_size=prov["pixel_size"],
            total_pages=prov["total_pages"],
            has_unmodified_pdf_pages=prov["has_unmodified_pdf_pages"],
            estimator=prov["estimator"],
            is_batch=is_batch,
            allow_format_select=False,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return dlg.get_options()

    def save_file_with_size_options(self):
        """先に容量・画質設定画面を表示し、容量入りファイル名で保存先を選んで保存後エクスプローラーで開く"""
        self._commit_pending_property_state()
        rect = self.scene.sceneRect()
        if self.scene.bg_item is None or rect.isEmpty():
            QMessageBox.warning(self, "エラー", "保存する内容がありません。")
            return False

        # 現在のタブ形式に合わせて初期保存形式を選択
        if self.current_ext in (".pdf", ".png", ".hwi"):
            init_ext = self.current_ext
        else:
            init_ext = ".jpg"

        base_stem = self.current_filename or "untitled"
        dlg = SaveOptionsDialog(
            self,
            "",
            init_ext,
            base_stem=base_stem,
            allow_format_select=True,
            format_provider_factory=lambda ext_key: self._build_format_save_provider(ext_key, is_batch=False),
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False

        chosen_ext = dlg.get_selected_format()
        save_opts = dlg.get_options()
        est_bytes = dlg.get_estimated_bytes()

        filter_map = {ext_id: flt for _, ext_id, flt in SAVE_FORMAT_OPTIONS}
        filter_str = filter_map.get(chosen_ext, "JPEG Image (*.jpg)")
        initial_name = build_sized_filename(base_stem, chosen_ext, est_bytes)
        default_dir = self.current_dir or os.path.expanduser("~")
        initial_path = os.path.join(default_dir, initial_name)

        file_path, _ = QFileDialog.getSaveFileName(
            self, "容量を変更して保存（保存先を選択）", initial_path, filter_str
        )
        if not file_path:
            return False
        cur_ext = os.path.splitext(file_path)[1].lower()
        if not (cur_ext == ".jpeg" and chosen_ext == ".jpg") and cur_ext != chosen_ext:
            file_path += chosen_ext

        if self._abort_if_overwrite_protected(file_path):
            return False

        saved_ok = self.perform_actual_save(file_path, save_opts=save_opts)
        if saved_ok:
            self._reveal_file_in_explorer(file_path)
        return bool(saved_ok)

    def open_file_tools_dialog(self, initial_tab=None):
        """PDF・JPEG・画像ファイルの回転・反転・分割・抽出・並べ替え・結合・変換ダイアログを開く"""
        open_entries = []
        for tab in self._content_tabs():
            fp = tab.current_file_path
            if fp and os.path.exists(fp) and os.path.splitext(fp)[1].lower() in SUPPORTED_TOOL_EXTS:
                open_entries.append(os.path.abspath(fp))

        active_fp = self.current_file_path if (self.current_file_path and os.path.exists(self.current_file_path)) else ""
        active_unsaved = bool(self._active_doc_tab is not None and self._active_doc_tab.has_any_unsaved_changes())
        if initial_tab is None:
            initial_tab = 1 if (active_fp and os.path.splitext(active_fp)[1].lower() == ".pdf") else 0

        closed_pdf_tabs = {}  # norm_path -> [(tab, keep_page, was_cont)]

        def _is_protected(target_path):
            return self._find_overwrite_protected_tab(target_path) is not None

        def _prepare_overwrite(target_path):
            norm = os.path.normcase(os.path.abspath(target_path))
            matches = []
            for tab in self._content_tabs():
                if (
                    tab.current_pdf_doc is not None
                    and tab.current_file_path
                    and os.path.normcase(os.path.abspath(tab.current_file_path)) == norm
                ):
                    matches.append((tab, tab.current_pdf_page, tab.is_continuous_active))
                    with contextlib.suppress(Exception):
                        tab.current_pdf_doc.close()
                    tab.current_pdf_doc = None
            if matches:
                closed_pdf_tabs[norm] = matches

        def _refresh_open_tabs(target_path):
            norm = os.path.normcase(os.path.abspath(target_path))
            entries = closed_pdf_tabs.pop(norm, None)
            if not entries:
                return
            pdf_mod = _get_pymupdf()
            for tab, keep_page, was_cont in entries:
                if os.path.exists(target_path):
                    with contextlib.suppress(Exception):
                        tab.current_pdf_doc = pdf_mod.open(target_path)
                        tab.current_pdf_page = max(0, min(keep_page, len(tab.current_pdf_doc) - 1))
                        self._refresh_reopened_pdf_tab(tab, was_cont)

        dlg = FileToolsDialog(
            self,
            initial_tab=initial_tab,
            open_file_entries=open_entries,
            active_file_path=active_fp,
            active_has_unsaved=active_unsaved,
            is_protected_fn=_is_protected,
            prepare_overwrite_cb=_prepare_overwrite,
            refresh_open_tabs_cb=_refresh_open_tabs,
            open_result_cb=lambda p: self.open_file_path(p, skip_confirm=True),
        )
        dlg.exec()

    def open_ocr_pdf_in_new_tab(self, pdf_path, *, display_name="", temp_source=False, default_dir=""):
        """OCR変換したPDFを既存タブを上書きせず新しいタブとして開く（一時生成PDFはタブ終了時に自動削除）"""
        if not pdf_path or not os.path.exists(pdf_path):
            return False
        abs_path = os.path.abspath(pdf_path)
        if not temp_source:
            existing_idx, _ = self._find_tab_by_path(abs_path)
            if existing_idx >= 0:
                self.doc_tabs.setCurrentIndex(existing_idx)
                self.show_toast(f"既に開いているタブを表示しました: {os.path.basename(abs_path)}", 1800)
                return True

        prev_tab = self._active_doc_tab
        target_tab = self._create_document_tab(switch=True)
        doc_handed_off = False
        try:
            doc = _get_pymupdf().open(abs_path)
            try:
                if len(doc) == 0:
                    QMessageBox.warning(self, "エラー", "このPDFにはページが含まれていません。")
                    if temp_source:
                        target_tab.temp_source_path = abs_path
                        self._cleanup_tab_temp_source(target_tab)
                    self._rollback_failed_new_tab(True, target_tab, prev_tab)
                    return False
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    self._close_current_pdf()
                    target_tab.current_pdf_doc = doc
                    doc_handed_off = True
                    target_tab.current_pdf_page = 0
                    shown_name = display_name or os.path.basename(abs_path)
                    if temp_source:
                        target_tab.current_file_path = ""
                        target_tab.current_dir = default_dir or self.current_dir or os.path.expanduser("~")
                        target_tab.current_filename = os.path.splitext(shown_name)[0] or "ocr_document"
                        target_tab.current_ext = ".pdf"
                        target_tab.custom_title = shown_name
                        target_tab.temp_source_path = abs_path
                        target_tab.confirm_overwrite_original = False
                        target_tab.overwrite_protected = False
                    else:
                        target_tab.current_file_path = abs_path
                        target_tab.current_dir = os.path.dirname(abs_path)
                        target_tab.current_filename = os.path.splitext(os.path.basename(abs_path))[0]
                        target_tab.current_ext = ".pdf"
                        target_tab.custom_title = ""
                        target_tab.confirm_overwrite_original = True
                        target_tab.overwrite_protected = self.pdf_overwrite_protected
                    self.zoom_reset()
                    self.load_pdf_page()
                    if temp_source:
                        self.update_ui_state()
                        self.show_toast(
                            f"OCR変換結果を新しいタブで開きました: {shown_name}（保存は Ctrl+S）",
                            3200,
                        )
                    else:
                        self._finalize_opened_document(abs_path)
                    return True
                finally:
                    QApplication.restoreOverrideCursor()
            finally:
                if not doc_handed_off:
                    with contextlib.suppress(Exception):
                        doc.close()
        except Exception as e:
            if temp_source and not doc_handed_off:
                target_tab.temp_source_path = abs_path
                self._cleanup_tab_temp_source(target_tab)
            self._rollback_failed_new_tab(True, target_tab, prev_tab)
            QMessageBox.warning(self, "エラー", f"変換したPDFを開けませんでした。\n{e}")
            return False

    def open_ocr_to_pdf_dialog(self):
        """手書き・スキャンPDF/画像を文字認識し、検索可能PDFまたは清書テキストPDFへ新しく変換する"""
        from hmi_app.v34_ocr import OcrToPdfDialog, collect_tab_ocr_sources
        self._commit_pending_property_state()
        tab = self._active_doc_tab
        tab_images, tab_native_pages = collect_tab_ocr_sources(self, tab) if tab is not None else ([], [])
        default_name = tab.base_display_name() if tab is not None else "document"
        default_dir = (
            os.path.dirname(tab.current_file_path)
            if (tab is not None and tab.current_file_path)
            else (self.current_dir or os.path.expanduser("~"))
        )
        cur_dict = list((getattr(self, "_app_settings", None) or {}).get("ocr_custom_dict") or [])

        def _save_custom_dict(entries):
            self._update_app_settings({"ocr_custom_dict": list(entries)})

        dlg = OcrToPdfDialog(
            self,
            active_tab_images=tab_images,
            active_tab_native_pages=tab_native_pages,
            default_base_name=default_name,
            default_dir=default_dir,
            existing_path_checker=lambda p: self._find_tab_by_path(p)[0] >= 0,
            overwrite_protected_checker=lambda p: self._find_overwrite_protected_tab(p) is not None,
            custom_dict=cur_dict,
            on_custom_dict_changed=_save_custom_dict,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            meta = dlg.get_output_metadata()
            out_path = meta["path"]
            if out_path and os.path.exists(out_path):
                if meta["is_temp"]:
                    self.open_ocr_pdf_in_new_tab(
                        out_path,
                        display_name=meta["display_name"],
                        temp_source=True,
                        default_dir=meta["default_dir"],
                    )
                else:
                    self.show_toast(f"データ化PDFを作成しました: {os.path.basename(out_path)}", 3000)
                    if meta["open_in_tab"]:
                        self.open_ocr_pdf_in_new_tab(
                            out_path,
                            display_name=meta["display_name"],
                            temp_source=False,
                            default_dir=meta["default_dir"],
                        )

    def save_file_as(self, adjust_size=False):
        """名前を付けて保存（adjust_size=True 時は容量設定を先に表示する専用フローを実行）"""
        if adjust_size:
            return self.save_file_with_size_options()
        self._commit_pending_property_state()
        rect = self.scene.sceneRect()
        if self.scene.bg_item is None or rect.isEmpty():
            QMessageBox.warning(self, "エラー", "保存する内容がありません。")
            return False
        is_unsaved_pdf = (
            self.current_pdf_doc is not None
            and not self.current_file_path
            and self.current_ext == ".pdf"
        )
        if is_unsaved_pdf:
            default_ext = ".pdf"
            initial_name = f"{self.current_filename or 'document'}{default_ext}"
            filter_str = "PDF Document (*.pdf);;JPEG Image (*.jpg);;PNG Image (*.png)"
        else:
            default_ext = ".jpg"
            initial_name = f"{self.current_filename}_After{default_ext}" if self.current_filename else f"untitled{default_ext}"
            filter_str = "JPEG Image (*.jpg);;PNG Image (*.png);;PDF Document (*.pdf)"
        initial_path = os.path.join(self.current_dir, initial_name) if self.current_dir else initial_name

        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, "名前を付けて保存", initial_path, filter_str
        )
        if not file_path:
            return False

        if not os.path.splitext(file_path)[1]:
            if "*.png" in selected_filter:
                file_path += ".png"
            elif "*.pdf" in selected_filter:
                file_path += ".pdf"
            else:
                file_path += ".jpg"

        if self._abort_if_overwrite_protected(file_path):
            return False
        return bool(self.perform_actual_save(file_path, save_opts=None))
    def save_project(self):
        """プロジェクト（.hwi）を上書き保存"""
        if self.current_file_path and self.current_ext == ".hwi":
            if self._handle_protected_overwrite_attempt(target_ext=".hwi"):
                return
            self.perform_actual_save(self.current_file_path)
        else:
            self.save_project_as()
    def save_project_as(self, adjust_size=False):
        """名前を付けてプロジェクト（.hwi）を保存"""
        self._commit_pending_property_state()
        rect = self.scene.sceneRect()
        if self.scene.bg_item is None or rect.isEmpty():
            QMessageBox.warning(self, "エラー", "保存する内容がありません。")
            return
        default_ext = ".hwi"
        initial_name = f"{self.current_filename}{default_ext}" if self.current_filename else f"untitled{default_ext}"
        initial_path = os.path.join(self.current_dir, initial_name) if self.current_dir else initial_name

        filter_str = "HandwrittenImage Projects (*.hwi)"
        file_path, _ = QFileDialog.getSaveFileName(
            self, "プロジェクトを保存", initial_path, filter_str
        )
        if not file_path:
            return
        if not file_path.lower().endswith(".hwi"):
            file_path += ".hwi"

        if self._abort_if_overwrite_protected(file_path):
            return
        save_opts = None
        if adjust_size:
            save_opts = self._prompt_save_options(file_path, is_batch=False)
            if save_opts is None:
                return
        self.perform_actual_save(file_path, save_opts=save_opts)
    def _content_tabs(self):
        """背景キャンバスを持つ保存対象のタブをタブバーの左から順に返す"""
        tabs = []
        for i in range(self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            tab = self._tab_map.get(w)
            if tab is not None and _is_qt_alive(tab.scene) and tab.scene.bg_item is not None:
                tabs.append(tab)
        return tabs
    def _stash_tab_pdf_page_state(self, tab):
        """指定タブの現在ページ（PDFまたは複数ページ.hwi）の注釈状態をメモリへ退避する"""
        if tab is None or tab.total_page_count() <= 0 or tab.scene.bg_item is None:
            return
        if tab.is_continuous_active:
            self._sync_continuous_to_page_states(tab)
            return
        if tab is self._active_doc_tab:
            self._commit_pending_property_state()
        if (
            tab.scene.has_unsaved_changes
            or tab.current_pdf_page in tab.pdf_modified_pages
            or (tab.current_pdf_doc is None and tab.virtual_page_count > 1)
        ):
            tab.pdf_page_states[tab.current_pdf_page] = tab.scene.get_scene_state()
            if tab.scene.has_unsaved_changes:
                tab.pdf_modified_pages.add(tab.current_pdf_page)
    def _collect_tab_page_states(self, tab):
        """指定タブの全ページ分のscene stateリストを返す（.hwiまとめ保存用）"""
        if tab.scene.pending_text_item is not None:
            tab.scene.removeItem(tab.scene.pending_text_item)
            tab.scene.pending_text_item = None
        total_pages = tab.total_page_count()
        if total_pages > 1:
            self._stash_tab_pdf_page_state(tab)
            all_states = []
            for i in range(total_pages):
                if (not tab.is_continuous_active) and i == tab.current_pdf_page:
                    st = tab.scene.get_scene_state()
                elif i in tab.pdf_page_states:
                    st = tab.pdf_page_states[i]
                elif tab.current_pdf_doc is not None:
                    page = tab.current_pdf_doc.load_page(i)
                    pix = render_pdf_page_to_pixmap(page)
                    st = {
                        "items": [],
                        "bg_pixmap": pix,
                        "bg_rect": QRectF(pix.rect()),
                        "original_image_rect": QRectF(pix.rect()),
                        "next_stamp_number": 1,
                    }
                else:
                    continue
                all_states.append(st)
            return all_states
        return [tab.scene.get_scene_state()]
    def save_all_tabs_as(self, adjust_size=False):
        """開いている全タブを1つのPDFまたはプロジェクト(.hwi)にまとめて名前を付けて保存する"""
        tabs = self._content_tabs()
        if not tabs:
            QMessageBox.information(self, "案内", "保存対象となる開いているタブがありません。")
            return

        base_name = tabs[0].current_filename or APP_NAME
        initial_name = f"{base_name}_まとめ.pdf"
        default_dir = self.current_dir or tabs[0].current_dir or os.path.expanduser("~")
        initial_path = os.path.join(default_dir, initial_name)

        filter_str = "PDF Document (*.pdf);;HandwrittenImage Workspace (*.hwi)"
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, "開いているタブをまとめて保存", initial_path, filter_str
        )
        if not file_path:
            return

        if not os.path.splitext(file_path)[1]:
            if "*.hwi" in selected_filter:
                file_path += ".hwi"
            else:
                file_path += ".pdf"

        if self._abort_if_overwrite_protected(file_path):
            return
        save_opts = None
        if adjust_size:
            save_opts = self._prompt_save_options(file_path, is_batch=True)
            if save_opts is None:
                return
        self.save_all_tabs_to_file(file_path, save_opts=save_opts)
    @staticmethod
    def _save_pdf_doc_atomic(out_doc, file_path, before_replace=None, after_replace=None, on_error=None):
        """PDFドキュメントを一時ファイル+fsync+os.replaceで安全に書き出す"""
        target_dir = os.path.dirname(os.path.abspath(file_path))
        os.makedirs(target_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(suffix=".pdf", dir=target_dir)
        os.close(fd)
        try:
            out_doc.save(tmp_path, deflate=True, garbage=4, clean=True)
            out_doc.close()
            with open(tmp_path, "rb+") as f:
                os.fsync(f.fileno())
            if before_replace is not None:
                before_replace()
            os.replace(tmp_path, file_path)
            if after_replace is not None:
                after_replace()
        except Exception:
            with contextlib.suppress(OSError):
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            if on_error is not None:
                with contextlib.suppress(Exception):
                    on_error()
            raise

    @staticmethod
    def _save_qimage_atomic(image, file_path, save_ext, save_opts=None):
        """QImageを容量オプション対応＋一時ファイル+fsync+os.replaceで安全に書き出す"""
        opts = normalize_save_options(save_opts)
        out_img = transform_image_for_save(
            image,
            scale_pct=opts["scale_pct"],
            grayscale=opts["grayscale"],
        )
        ext_l = str(save_ext or "").lower()
        if ext_l in (".webp", ".avif", ".tif", ".tiff", ".heic", ".heif", ".jfif"):
            save_qimage_any_atomic(out_img, file_path, ext_l, jpeg_quality=opts["jpeg_quality"])
            return True
        if ext_l in (".jpg", ".jpeg"):
            fmt, quality = "JPEG", opts["jpeg_quality"]
        elif ext_l == ".png":
            fmt, quality = "PNG", (0 if opts["png_max_compress"] else -1)
        elif ext_l == ".bmp":
            fmt, quality = "BMP", -1
        elif ext_l == ".gif":
            fmt, quality = "GIF", -1
        else:
            fmt, quality = None, -1

        target_dir = os.path.dirname(os.path.abspath(file_path))
        os.makedirs(target_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(suffix=save_ext or ".png", dir=target_dir)
        os.close(fd)
        try:
            if fmt is not None:
                saved = out_img.save(tmp_path, fmt, quality)
            else:
                saved = out_img.save(tmp_path)
            if not saved:
                with contextlib.suppress(OSError):
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                return False
            with open(tmp_path, "rb+") as f:
                os.fsync(f.fileno())
            os.replace(tmp_path, file_path)
            return True
        except Exception:
            with contextlib.suppress(OSError):
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            raise

    def _refresh_reopened_pdf_tab(self, tab, was_tab_cont):
        """上書き保存後に開き直したPDFタブのキャッシュ・サムネイル・表示を安全に再構築する"""
        tab.pdf_page_states.clear()
        tab.pdf_modified_pages.clear()
        tab.pdf_thumbnail_cache.clear()
        tab.clear_continuous_meta()
        if tab.current_pdf_doc is not None and len(tab.current_pdf_doc) > 0:
            if tab is self._active_doc_tab:
                if was_tab_cont and len(tab.current_pdf_doc) > 1:
                    self._enter_continuous_mode(tab)
                else:
                    self.load_pdf_page()
            else:
                pix = render_pdf_page_to_pixmap(tab.current_pdf_doc.load_page(tab.current_pdf_page))
                tab.scene.set_background(pix, reset_stamp_counter=False)
                self._update_tab_title(tab)

    def save_all_tabs_to_file(self, file_path, save_opts=None):
        """開いている全タブを指定パス（.pdf または .hwi）へ1つのファイルとして保存する"""
        opts = normalize_save_options(save_opts)
        self._commit_pending_property_state()
        tabs = self._content_tabs()
        if not tabs:
            QMessageBox.warning(self, "エラー", "保存対象のタブがありません。")
            return False

        save_ext = os.path.splitext(file_path)[1].lower()
        if save_ext not in (".pdf", ".hwi"):
            QMessageBox.warning(self, "エラー", f"まとめ保存は .pdf または .hwi 形式に対応しています: {save_ext}")
            return False

        if self._abort_if_overwrite_protected(file_path):
            return False

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if save_ext == ".hwi":
                active_idx = 0
                tab_entries = []
                for idx, tab in enumerate(tabs):
                    if tab is self._active_doc_tab:
                        active_idx = idx
                    page_states = self._collect_tab_page_states(tab)
                    tab_entries.append({
                        "title": tab.base_display_name(),
                        "filename": tab.current_filename,
                        "ext": tab.current_ext,
                        "current_page": tab.current_pdf_page,
                        "page_states": page_states,
                    })
                project_data = serialize_workspace_tabs(
                    tab_entries,
                    current_tab_index=active_idx,
                    jpeg_quality=opts["jpeg_quality"],
                )
                _write_json_atomic(file_path, project_data, separators=(",", ":"))

                total_pages = sum(len(e["page_states"]) for e in tab_entries)
                for tab in tabs:
                    tab.pdf_modified_pages.clear()
                    tab.scene.mark_as_saved()
                self._add_recent_file(file_path)
                self._update_all_tab_titles()
                self.update_ui_state()
                size_txt = self._safe_file_size_suffix(file_path)
                self.show_toast(
                    f"{len(tab_entries)}個のタブ（全{total_pages}ページ）を .hwi としてまとめて保存しました{size_txt}"
                )
                return True

            # PDFまとめ保存
            pdf_mod = _get_pymupdf()
            out_doc = pdf_mod.open()
            total_pages_written = 0
            est_total_pages = sum(max(1, t.total_page_count()) for t in tabs)
            prog = create_progress_dialog(self, "まとめPDF保存中", "複数タブをPDFへ書き出しています...", est_total_pages) if est_total_pages >= 8 else None
            cancelled = False
            try:
                for tab in tabs:
                    if cancelled:
                        break
                    if tab.scene.pending_text_item is not None:
                        tab.scene.removeItem(tab.scene.pending_text_item)
                        tab.scene.pending_text_item = None
                    if tab.current_pdf_doc is not None and len(tab.current_pdf_doc) > 0:
                        self._stash_tab_pdf_page_state(tab)
                        for i in range(len(tab.current_pdf_doc)):
                            if prog is not None:
                                prog.setLabelText(f"PDFへ書き出し中... ({total_pages_written + 1} / {est_total_pages} ページ)")
                                prog.setValue(total_pages_written)
                                QApplication.processEvents()
                                if prog.wasCanceled():
                                    cancelled = True
                                    break
                            orig_rect = tab.current_pdf_doc.load_page(i).rect
                            if i in tab.pdf_modified_pages:
                                if (not tab.is_continuous_active) and i == tab.current_pdf_page:
                                    img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                                elif i in tab.pdf_page_states:
                                    img = self._render_state_to_image(tab.pdf_page_states[i], Qt.GlobalColor.white)
                                else:
                                    out_doc.insert_pdf(tab.current_pdf_doc, from_page=i, to_page=i)
                                    total_pages_written += 1
                                    continue
                                img_bytes, processed = self._encode_pdf_image_bytes(img, opts, orig_rect=orig_rect)
                                scale_pt = orig_rect.width / max(1.0, float(processed.width()))
                                page_w = orig_rect.width
                                page_h = float(processed.height()) * scale_pt
                                new_page = out_doc.new_page(width=page_w, height=page_h)
                                new_page.insert_image(new_page.rect, stream=img_bytes)
                            elif opts["pdf_recompress_all"]:
                                img = self._render_pdf_page_qimage(tab.current_pdf_doc.load_page(i), opts["pdf_dpi"])
                                img_bytes, _ = self._encode_pdf_image_bytes(img, opts, orig_rect=orig_rect)
                                new_page = out_doc.new_page(width=orig_rect.width, height=orig_rect.height)
                                new_page.insert_image(new_page.rect, stream=img_bytes)
                            else:
                                out_doc.insert_pdf(tab.current_pdf_doc, from_page=i, to_page=i)
                            total_pages_written += 1
                    elif tab.virtual_page_count > 1:
                        self._stash_tab_pdf_page_state(tab)
                        for i in range(tab.virtual_page_count):
                            if prog is not None:
                                prog.setLabelText(f"PDFへ書き出し中... ({total_pages_written + 1} / {est_total_pages} ページ)")
                                prog.setValue(total_pages_written)
                                QApplication.processEvents()
                                if prog.wasCanceled():
                                    cancelled = True
                                    break
                            if (not tab.is_continuous_active) and i == tab.current_pdf_page:
                                img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                            else:
                                img = self._render_state_to_image(tab.pdf_page_states[i], Qt.GlobalColor.white)
                            img_bytes, processed = self._encode_pdf_image_bytes(img, opts, orig_rect=None)
                            new_page = out_doc.new_page(width=float(processed.width()), height=float(processed.height()))
                            new_page.insert_image(new_page.rect, stream=img_bytes)
                            total_pages_written += 1
                    else:
                        if prog is not None:
                            prog.setLabelText(f"PDFへ書き出し中... ({total_pages_written + 1} / {est_total_pages} ページ)")
                            prog.setValue(total_pages_written)
                            QApplication.processEvents()
                            if prog.wasCanceled():
                                cancelled = True
                                break
                        img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                        img_bytes, processed = self._encode_pdf_image_bytes(img, opts, orig_rect=None)
                        new_page = out_doc.new_page(width=float(processed.width()), height=float(processed.height()))
                        new_page.insert_image(new_page.rect, stream=img_bytes)
                        total_pages_written += 1

                if cancelled:
                    self.show_toast("まとめPDFの保存をキャンセルしました", 2000)
                    return False

                norm_target = os.path.normcase(os.path.abspath(file_path))
                conflicting_tabs = [
                    t for t in tabs
                    if t.current_pdf_doc is not None
                    and t.current_file_path
                    and os.path.normcase(os.path.abspath(t.current_file_path)) == norm_target
                ]
                if conflicting_tabs:
                    saved_pages = [(t, t.current_pdf_page) for t in conflicting_tabs]

                    def _close_conflicting():
                        for t in conflicting_tabs:
                            if t.current_pdf_doc is not None:
                                with contextlib.suppress(Exception):
                                    t.current_pdf_doc.close()
                                t.current_pdf_doc = None

                    def _reopen_conflicting():
                        for t, kp in saved_pages:
                            t.current_pdf_doc = pdf_mod.open(file_path)
                            t.current_pdf_page = max(0, min(kp, len(t.current_pdf_doc) - 1))

                    def _restore_conflicting():
                        for t, _ in saved_pages:
                            if t.current_pdf_doc is None and os.path.exists(file_path):
                                with contextlib.suppress(Exception):
                                    t.current_pdf_doc = pdf_mod.open(file_path)

                    self._save_pdf_doc_atomic(
                        out_doc,
                        file_path,
                        before_replace=_close_conflicting,
                        after_replace=_reopen_conflicting,
                        on_error=_restore_conflicting,
                    )
                    out_doc = None
                    # まとめ保存で上書きされた開中タブの旧ページキャッシュ・サムネイルを破棄して整合性を維持
                    for t in conflicting_tabs:
                        self._refresh_reopened_pdf_tab(t, t.is_continuous_active)
                else:
                    self._save_pdf_doc_atomic(out_doc, file_path)
                    out_doc = None
            finally:
                if prog is not None:
                    prog.close()
                if out_doc is not None and not getattr(out_doc, "is_closed", False):
                    out_doc.close()

            self._add_recent_file(file_path)
            size_txt = self._safe_file_size_suffix(file_path)
            self.show_toast(
                f"{len(tabs)}個のタブ（全{total_pages_written}ページ）をPDFとしてまとめて保存しました{size_txt}"
            )
            return True

        except Exception as e:
            QMessageBox.critical(self, "エラー", f"タブのまとめ保存中にエラーが発生しました。\n{e}")
            return False
        finally:
            QApplication.restoreOverrideCursor()
    def _save_pdf_file(self, file_path, save_opts=None):
        """オンメモリ処理・容量調整・全ページ維持に対応した安全なPDF保存"""
        opts = normalize_save_options(save_opts)
        pdf_mod = _get_pymupdf()
        out_doc = pdf_mod.open()
        was_continuous = bool(self._active_doc_tab is not None and self._active_doc_tab.is_continuous_active)
        try:
            if self.current_pdf_doc is not None and len(self.current_pdf_doc) > 0:
                self._stash_current_pdf_page_state()
                total_pages = len(self.current_pdf_doc)
                prog = create_progress_dialog(self, "PDF保存中", "PDFページを書き出しています...", total_pages) if total_pages >= 8 else None
                try:
                    for i in range(total_pages):
                        if prog is not None:
                            prog.setLabelText(f"PDF保存中... ({i + 1} / {total_pages} ページ)")
                            prog.setValue(i)
                            QApplication.processEvents()
                            if prog.wasCanceled():
                                self.show_toast("PDFの保存をキャンセルしました", 2000)
                                return False
                        orig_page = self.current_pdf_doc.load_page(i)
                        orig_rect = orig_page.rect
                        if i in self.pdf_modified_pages:
                            if (not was_continuous) and i == self.current_pdf_page:
                                img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                            elif i in self.pdf_page_states:
                                img = self._render_state_to_image(self.pdf_page_states[i], Qt.GlobalColor.white)
                            else:
                                out_doc.insert_pdf(self.current_pdf_doc, from_page=i, to_page=i)
                                continue
                            img_bytes, processed = self._encode_pdf_image_bytes(img, opts, orig_rect=orig_rect)

                            # 余白変更による縦横比変化があれば反映
                            scale_pt = orig_rect.width / max(1.0, float(processed.width()))
                            page_w = orig_rect.width
                            page_h = float(processed.height()) * scale_pt
                            new_page = out_doc.new_page(width=page_w, height=page_h)
                            new_page.insert_image(new_page.rect, stream=img_bytes)
                        elif opts["pdf_recompress_all"]:
                            img = self._render_pdf_page_qimage(orig_page, opts["pdf_dpi"])
                            img_bytes, _ = self._encode_pdf_image_bytes(img, opts, orig_rect=orig_rect)
                            new_page = out_doc.new_page(width=orig_rect.width, height=orig_rect.height)
                            new_page.insert_image(new_page.rect, stream=img_bytes)
                        else:
                            out_doc.insert_pdf(self.current_pdf_doc, from_page=i, to_page=i)
                finally:
                    if prog is not None:
                        prog.close()
            elif self.virtual_page_count > 1:
                self._stash_current_pdf_page_state()
                prog = create_progress_dialog(self, "PDF保存中", "PDFページを書き出しています...", self.virtual_page_count) if self.virtual_page_count >= 8 else None
                try:
                    for i in range(self.virtual_page_count):
                        if prog is not None:
                            prog.setLabelText(f"PDF保存中... ({i + 1} / {self.virtual_page_count} ページ)")
                            prog.setValue(i)
                            QApplication.processEvents()
                            if prog.wasCanceled():
                                self.show_toast("PDFの保存をキャンセルしました", 2000)
                                return False
                        if (not was_continuous) and i == self.current_pdf_page:
                            img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                        else:
                            img = self._render_state_to_image(self.pdf_page_states[i], Qt.GlobalColor.white)
                        img_bytes, processed = self._encode_pdf_image_bytes(img, opts, orig_rect=None)
                        new_page = out_doc.new_page(width=float(processed.width()), height=float(processed.height()))
                        new_page.insert_image(new_page.rect, stream=img_bytes)
                finally:
                    if prog is not None:
                        prog.close()
            else:
                img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                img_bytes, processed = self._encode_pdf_image_bytes(img, opts, orig_rect=None)
                new_page = out_doc.new_page(width=float(processed.width()), height=float(processed.height()))
                new_page.insert_image(new_page.rect, stream=img_bytes)

            # 現在開いているPDF（自タブまたは他タブ）と同一パスへの上書き時はロック解除して安全置換
            norm_target = os.path.normcase(os.path.abspath(file_path))
            is_same_open_pdf = (
                self.current_pdf_doc is not None
                and self.current_file_path
                and os.path.normcase(os.path.abspath(self.current_file_path)) == norm_target
            )
            other_conflicting_tabs = [
                t for t in self._content_tabs()
                if t is not self._active_doc_tab
                and t.current_pdf_doc is not None
                and t.current_file_path
                and os.path.normcase(os.path.abspath(t.current_file_path)) == norm_target
            ]

            if is_same_open_pdf or other_conflicting_tabs:
                saved_self_page = self.current_pdf_page if is_same_open_pdf else 0
                saved_other_pages = [(t, t.current_pdf_page) for t in other_conflicting_tabs]

                def _close_target_pdfs():
                    if is_same_open_pdf and self.current_pdf_doc is not None:
                        with contextlib.suppress(Exception):
                            self.current_pdf_doc.close()
                        self.current_pdf_doc = None
                    for t in other_conflicting_tabs:
                        if t.current_pdf_doc is not None:
                            with contextlib.suppress(Exception):
                                t.current_pdf_doc.close()
                            t.current_pdf_doc = None

                def _reopen_target_pdfs():
                    if is_same_open_pdf:
                        self.current_pdf_doc = pdf_mod.open(file_path)
                        self.current_pdf_page = max(0, min(saved_self_page, len(self.current_pdf_doc) - 1))
                    for t, kp in saved_other_pages:
                        t.current_pdf_doc = pdf_mod.open(file_path)
                        t.current_pdf_page = max(0, min(kp, len(t.current_pdf_doc) - 1))

                def _restore_target_pdfs():
                    if is_same_open_pdf and self.current_pdf_doc is None and os.path.exists(file_path):
                        with contextlib.suppress(Exception):
                            self.current_pdf_doc = pdf_mod.open(file_path)
                    for t, _ in saved_other_pages:
                        if t.current_pdf_doc is None and os.path.exists(file_path):
                            with contextlib.suppress(Exception):
                                t.current_pdf_doc = pdf_mod.open(file_path)

                self._save_pdf_doc_atomic(
                    out_doc,
                    file_path,
                    before_replace=_close_target_pdfs,
                    after_replace=_reopen_target_pdfs,
                    on_error=_restore_target_pdfs,
                )
                out_doc = None
                for t in other_conflicting_tabs:
                    self._refresh_reopened_pdf_tab(t, t.is_continuous_active)
                if not is_same_open_pdf:
                    new_doc = pdf_mod.open(file_path)
                    try:
                        keep_page = self.current_pdf_page if self.current_pdf_doc is not None else 0
                        self._close_current_pdf()
                        self.current_pdf_doc = new_doc
                        self.current_pdf_page = max(0, min(keep_page, len(new_doc) - 1))
                        new_doc = None
                    finally:
                        if new_doc is not None:
                            with contextlib.suppress(Exception):
                                new_doc.close()
            else:
                self._save_pdf_doc_atomic(out_doc, file_path)
                out_doc = None

                # 別名PDF保存した場合は新しいPDFを先に開いて成功を確認してから旧PDFを閉じる
                new_doc = pdf_mod.open(file_path)
                try:
                    keep_page = self.current_pdf_page if self.current_pdf_doc is not None else 0
                    self._close_current_pdf()
                    self.current_pdf_doc = new_doc
                    self.current_pdf_page = max(0, min(keep_page, len(new_doc) - 1))
                    new_doc = None
                finally:
                    if new_doc is not None:
                        with contextlib.suppress(Exception):
                            new_doc.close()
        finally:
            if out_doc is not None and not getattr(out_doc, "is_closed", False):
                out_doc.close()

        self.pdf_page_states.clear()
        self.pdf_modified_pages.clear()
        if self._active_doc_tab is not None:
            self._active_doc_tab.pdf_thumbnail_cache.clear()
        if was_continuous and self._active_doc_tab is not None:
            self._active_doc_tab.clear_continuous_meta()
            if self._total_page_count() > 1:
                self._enter_continuous_mode(self._active_doc_tab)
        else:
            self.scene.mark_as_saved()
        self.current_file_path = file_path
        self.current_dir = os.path.dirname(file_path)
        self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
        self.current_ext = ".pdf"
        if self._active_doc_tab is not None:
            self._active_doc_tab.custom_title = ""
            self._cleanup_tab_temp_source(self._active_doc_tab)
        self._confirm_overwrite_original = False
        self._overwrite_protected = False
        self._add_recent_file(file_path)
        self.update_ui_state()
        size_txt = self._safe_file_size_suffix(file_path)
        self.show_toast(f"PDFとして保存しました{size_txt}")
        return True
    def perform_actual_save(self, file_path, save_opts=None):
        """指定されたパスに実際に保存処理を行い、成功時はTrueを返す"""
        opts = normalize_save_options(save_opts)
        self._commit_pending_property_state()
        if self._abort_if_overwrite_protected(file_path):
            return False
        save_ext = os.path.splitext(file_path)[1].lower()
        rect = self.scene.sceneRect()
        if rect.isEmpty() or rect.width() <= 0 or rect.height() <= 0:
            QMessageBox.warning(self, "エラー", "保存する内容がありません（画面サイズが無効です）。")
            return False

        try:
            if self.scene.pending_text_item is not None:
                self.scene.removeItem(self.scene.pending_text_item)
                self.scene.pending_text_item = None
                self.set_tool("select")

            if save_ext == ".hwi":
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                was_continuous = bool(self._active_doc_tab is not None and self._active_doc_tab.is_continuous_active)
                try:
                    total_pages = self._total_page_count()
                    if total_pages > 1:
                        all_states = self._collect_tab_page_states(self._active_doc_tab)
                        project_data = serialize_project(
                            self.scene,
                            page_states=all_states,
                            current_page=self.current_pdf_page,
                            jpeg_quality=opts["jpeg_quality"],
                        )
                    else:
                        all_states = None
                        project_data = serialize_project(self.scene, jpeg_quality=opts["jpeg_quality"])

                    _write_json_atomic(file_path, project_data, separators=(",", ":"))
                finally:
                    QApplication.restoreOverrideCursor()

                keep_page = self.current_pdf_page
                self._close_current_pdf()
                if all_states is not None and len(all_states) > 1:
                    self.virtual_page_count = len(all_states)
                    self.current_pdf_page = max(0, min(keep_page, len(all_states) - 1))
                    self.pdf_page_states = dict(enumerate(all_states))
                self.pdf_modified_pages.clear()
                if was_continuous and all_states is not None and len(all_states) > 1:
                    self._active_doc_tab.clear_continuous_meta()
                    self._enter_continuous_mode(self._active_doc_tab)
                else:
                    self.scene.mark_as_saved()
                self.current_file_path = file_path
                self.current_dir = os.path.dirname(file_path)
                self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                self.current_ext = ".hwi"
                if self._active_doc_tab is not None:
                    self._active_doc_tab.custom_title = ""
                    self._cleanup_tab_temp_source(self._active_doc_tab)
                self._confirm_overwrite_original = False
                self._overwrite_protected = False
                self._add_recent_file(file_path)
                self.update_ui_state()
                size_txt = self._safe_file_size_suffix(file_path)
                page_info = f"（全{len(all_states)}ページ保持）" if (all_states and len(all_states) > 1) else ""
                self.show_toast(f"プロジェクトファイル (.hwi) として保存しました{page_info}{size_txt}")
                return True

            if save_ext == ".pdf":
                return bool(self._save_pdf_file(file_path, save_opts=opts))

            # 画像保存（JPEGは白背景で透過黒化を防止、PNGは透過維持）
            image = self._render_current_export_image(save_ext)
            saved = self._save_qimage_atomic(image, file_path, save_ext, save_opts=opts)
            if saved:
                # 複数ページドキュメントを編集中に単ページ画像へエクスポートした場合はページ状態を壊さない
                if self._total_page_count() <= 1:
                    self._close_current_pdf()
                    self.scene.mark_as_saved()
                    self.current_file_path = file_path
                    self.current_dir = os.path.dirname(file_path)
                    self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                    self.current_ext = save_ext
                    if self._active_doc_tab is not None:
                        self._active_doc_tab.custom_title = ""
                        self._cleanup_tab_temp_source(self._active_doc_tab)
                    self._confirm_overwrite_original = False
                    self._overwrite_protected = False
                    self._add_recent_file(file_path)
                self.update_ui_state()
                size_txt = self._safe_file_size_suffix(file_path)
                self.show_toast(f"{save_ext.upper()} として保存しました{size_txt}")
                return True
            QMessageBox.warning(self, "エラー", "保存に失敗しました。")
            return False

        except Exception as e:
            QMessageBox.critical(self, "致命的なエラー", f"保存処理中にエラーが発生しました。\n{e}")
            return False
    def queue_external_files(self, file_paths, activate=True):
        """別プロセスから届いたファイルを短時間バッファリングして昇順で一括オープンする"""
        if activate:
            self._pending_external_activate = True
        existing_norm = {os.path.normcase(os.path.abspath(p)) for p in self._pending_external_files}
        added_any = False
        for raw_path in file_paths:
            if not raw_path:
                continue
            abs_path = os.path.abspath(raw_path)
            norm = os.path.normcase(abs_path)
            if norm not in existing_norm:
                existing_norm.add(norm)
                self._pending_external_files.append(abs_path)
                added_any = True

        if not self._pending_external_files:
            if self._pending_external_activate:
                self._pending_external_activate = False
                self.bring_window_to_front()
            return

        if self._is_opening_external_batch:
            return

        now = time.monotonic()
        if not self._external_open_timer.isActive():
            self._external_batch_started_at = now
            self._external_open_timer.start(260)
        elif added_any:
            # 連続到着中は260ms延長（ただし初回到着から最大1.2秒で開き始める）
            elapsed_ms = int((now - self._external_batch_started_at) * 1000.0)
            if elapsed_ms < 1200:
                remaining_cap = max(50, 1200 - elapsed_ms)
                self._external_open_timer.start(min(260, remaining_cap))
    def _flush_external_files(self):
        if self._is_closing or self._is_opening_external_batch:
            return
        if not self._pending_external_files:
            if self._pending_external_activate:
                self._pending_external_activate = False
                self.bring_window_to_front()
            return
        batch = self._pending_external_files
        self._pending_external_files = []
        should_activate = self._pending_external_activate
        self._pending_external_activate = False
        self._is_opening_external_batch = True
        try:
            self.open_files_from_external(batch, activate=should_activate)
        finally:
            self._is_opening_external_batch = False
            if (self._pending_external_files or self._pending_external_activate) and not self._is_closing:
                self._external_batch_started_at = time.monotonic()
                self._external_open_timer.start(120)
    def open_files_from_external(self, file_paths, activate=True):
        """別プロセス（エクスプローラー起動等）から渡されたファイルをファイル名昇順のタブで開く"""
        if activate:
            self.bring_window_to_front()
        ordered = sorted((p for p in file_paths if p and os.path.exists(p)), key=_natural_sort_key)
        is_batch = len(ordered) > 1
        for raw_path in ordered:
            if is_batch:
                existing_idx, _ = self._find_tab_by_path(raw_path)
                if existing_idx >= 0:
                    continue
            self.open_file_path(raw_path, skip_confirm=True)
        if ordered:
            self.sort_tabs_by_filename()
            # 複数ファイル同時オープン時は一番左（先頭のファイル名）のタブを表示しておくと分かりやすい
            if is_batch:
                first_idx, _ = self._find_tab_by_path(ordered[0])
                if first_idx >= 0:
                    self.doc_tabs.setCurrentIndex(first_idx)
        if activate:
            self.bring_window_to_front()
    def closeEvent(self, event):
        self._commit_pending_property_state()
        if not self._is_closing:
            unsaved_tabs = []
            for i in range(self.doc_tabs.count()):
                w = self.doc_tabs.widget(i)
                tab = self._tab_map.get(w)
                if tab is not None and tab.has_any_unsaved_changes():
                    unsaved_tabs.append(tab)

            if unsaved_tabs:
                if len(unsaved_tabs) == 1:
                    name = unsaved_tabs[0].base_display_name()
                    msg = f"「{name}」に保存されていない変更があります。\n変更を破棄して終了してもよろしいですか？"
                else:
                    names = "\n".join(
                        f"・{t.base_display_name()}"
                        for t in unsaved_tabs[:8]
                    )
                    if len(unsaved_tabs) > 8:
                        names += f"\n（他 {len(unsaved_tabs) - 8} 件）"
                    msg = f"以下のタブに保存されていない変更があります。\n{names}\n\n変更を破棄して終了してもよろしいですか？"
                reply = QMessageBox.question(
                    self, "確認", msg,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No
                )
                if reply != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return

        if hasattr(self, "_continuous_render_timer") and _is_qt_alive(self._continuous_render_timer):
            self._continuous_render_timer.stop()
        if hasattr(self, "_external_open_timer") and _is_qt_alive(self._external_open_timer):
            self._external_open_timer.stop()
        if hasattr(self, "_autosave_timer") and _is_qt_alive(self._autosave_timer):
            self._autosave_timer.stop()
        if hasattr(self, "_pdf_search_timer") and _is_qt_alive(self._pdf_search_timer):
            self._pdf_search_timer.stop()
        if hasattr(self, "_status_temp_timer") and _is_qt_alive(self._status_temp_timer):
            self._status_temp_timer.stop()
        if hasattr(self, "_pen_width_save_timer") and _is_qt_alive(self._pen_width_save_timer):
            self._pen_width_save_timer.stop()
        if hasattr(self, "toast") and _is_qt_alive(self.toast) and _is_qt_alive(self.toast._timer):
            self.toast._timer.stop()
        from hmi_app.v31_backup import clear_autosave_snapshot
        clear_autosave_snapshot()
        self._is_closing = True
        self.thumbnail_panel.clear_panel()
        for tab in list(self._tab_map.values()):
            self._disconnect_tab_signals(tab)
            self._close_tab_pdf(tab)
        event.accept()

"""ファイル入出力・上書き保護制御・まとめ保存・外部オープン・終了処理"""

import contextlib
import json
import os
import tempfile
import time
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QGuiApplication, QImageReader, QPixmap
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QLineEdit, QMessageBox
from hmi_app.constants import APP_NAME, SUPPORTED_OPEN_EXTS
from hmi_app.helpers import _get_pymupdf, _is_qt_alive, _natural_sort_key, _normalize_recent_files, _write_json_atomic, qimage_to_bytes, render_pdf_page_to_pixmap
from hmi_app.dialogs import NewCanvasDialog
from hmi_app.serializer import deserialize_project, deserialize_workspace_tabs, serialize_project, serialize_workspace_tabs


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
            btn_text = "🔒 上書き禁止中"
            tip_text = "上書き禁止中: 元のファイルへの上書きは禁止されています（クリックで許可に切替 / 右「▾」で初期設定変更）"
            tb_style = (
                "QToolButton { background-color: #C62828; border: 1px solid #991B1B; border-radius: 5px; "
                "color: #FFFFFF; font-size: 9pt; font-weight: bold; padding: 3px 20px 3px 7px; min-height: 20px; }"
                "QToolButton:hover { background-color: #B71C1C; border-color: #7F1D1D; }"
                "QToolButton::menu-button { width: 16px; border-left: 1px solid rgba(255, 255, 255, 0.38); "
                "border-top-right-radius: 5px; border-bottom-right-radius: 5px; }"
                "QToolButton::menu-button:hover { background-color: rgba(255, 255, 255, 0.22); }"
            )
            sb_style = (
                "QToolButton { background-color: #FDECEA; border: 1px solid #E57373; border-radius: 3px; "
                "color: #B71C1C; font-size: 8.5pt; font-weight: bold; padding: 1px 7px; min-height: 18px; }"
                "QToolButton:hover { background-color: #FADBD8; border-color: #C62828; }"
            )
        else:
            btn_text = "🔓 上書き可"
            tip_text = "上書き許可中: Ctrl+S等で上書き保存できます（クリックでこのタブを上書き禁止 / 右「▾」で初期設定変更）"
            tb_style = (
                "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D0DA; border-radius: 5px; "
                "color: #4A5568; font-size: 9pt; font-weight: normal; padding: 3px 20px 3px 7px; min-height: 20px; }"
                "QToolButton:hover { background-color: #E8F1FA; border-color: #8FB5DE; color: #1B2430; }"
                "QToolButton::menu-button { width: 16px; border-left: 1px solid #D0D7DE; "
                "border-top-right-radius: 5px; border-bottom-right-radius: 5px; }"
                "QToolButton::menu-button:hover { background-color: rgba(0, 95, 184, 0.14); }"
            )
            sb_style = (
                "QToolButton { background-color: #F6F8FA; border: 1px solid #D0D7DE; border-radius: 3px; "
                "color: #57606A; font-size: 8.5pt; font-weight: normal; padding: 1px 7px; min-height: 18px; }"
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

        for attr, st in (("overwrite_protect_btn", tb_style), ("status_overwrite_btn", sb_style)):
            btn = getattr(self, attr, None)
            if _is_qt_alive(btn):
                btn.setEnabled(has_tab)
                btn.blockSignals(True)
                try:
                    btn.setChecked(is_protected)
                finally:
                    btn.blockSignals(False)
                btn.setText(btn_text)
                btn.setToolTip(tip_text)
                btn.setStyleSheet(st)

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
            self, "ファイルを開く（複数選択可）", default_dir,
            "Supported Files (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.pdf *.hwi);;"
            "Images/PDF (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.pdf);;"
            "HandwrittenImage Projects (*.hwi)"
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
                if doc.needs_pass:
                    pw, ok = QInputDialog.getText(
                        self, "パスワード保護されたPDF", "PDFを開くパスワードを入力してください:",
                        QLineEdit.EchoMode.Password
                    )
                    if not ok or not doc.authenticate(pw):
                        doc.close()
                        if ok:
                            QMessageBox.warning(self, "エラー", "パスワードが正しくありません。")
                        self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
                        return
                if len(doc) == 0:
                    doc.close()
                    QMessageBox.warning(self, "エラー", "このPDFにはページが含まれていません。")
                    self._rollback_failed_new_tab(created_new_tab, target_tab, prev_tab)
                    return

                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    self._close_current_pdf()
                    self.current_pdf_doc = doc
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

            else:
                reader = QImageReader(file_path)
                reader.setAutoTransform(True)
                image = reader.read()
                if image.isNull():
                    QMessageBox.warning(self, "エラー", f"画像の読み込みに失敗しました。\n{reader.errorString()}")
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
    def save_file_as(self):
        """名前を付けて保存（エクスポート専用、デフォルトは.jpg）"""
        default_ext = ".jpg"
        initial_name = f"{self.current_filename}_After{default_ext}" if self.current_filename else f"untitled{default_ext}"
        initial_path = os.path.join(self.current_dir, initial_name) if self.current_dir else initial_name

        filter_str = "JPEG Image (*.jpg);;PNG Image (*.png);;PDF Document (*.pdf)"
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, "名前を付けて保存", initial_path, filter_str
        )
        if not file_path:
            return

        if not os.path.splitext(file_path)[1]:
            if "*.png" in selected_filter:
                file_path += ".png"
            elif "*.pdf" in selected_filter:
                file_path += ".pdf"
            else:
                file_path += ".jpg"

        self.perform_actual_save(file_path)
    def save_project(self):
        """プロジェクト（.hwi）を上書き保存"""
        if self.current_file_path and self.current_ext == ".hwi":
            if self._handle_protected_overwrite_attempt(target_ext=".hwi"):
                return
            self.perform_actual_save(self.current_file_path)
        else:
            self.save_project_as()
    def save_project_as(self):
        """名前を付けてプロジェクト（.hwi）を保存"""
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

        self.perform_actual_save(file_path)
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
    def save_all_tabs_as(self):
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

        self.save_all_tabs_to_file(file_path)
    @staticmethod
    def _save_pdf_doc_atomic(out_doc, file_path, before_replace=None, after_replace=None, on_error=None):
        """PDFドキュメントを一時ファイル+fsync+os.replaceで安全に書き出す"""
        target_dir = os.path.dirname(os.path.abspath(file_path))
        os.makedirs(target_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(suffix=".pdf", dir=target_dir)
        os.close(fd)
        try:
            out_doc.save(tmp_path, deflate=True)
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
    def _save_qimage_atomic(image, file_path, save_ext):
        """QImageを一時ファイル+fsync+os.replaceで安全に書き出す"""
        fmt_map = {
            ".jpg": ("JPEG", 95),
            ".jpeg": ("JPEG", 95),
            ".png": ("PNG", -1),
            ".bmp": ("BMP", -1),
            ".webp": ("WEBP", 95),
            ".gif": ("GIF", -1),
        }
        fmt, quality = fmt_map.get(save_ext, (None, -1))
        target_dir = os.path.dirname(os.path.abspath(file_path))
        os.makedirs(target_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(suffix=save_ext or ".png", dir=target_dir)
        os.close(fd)
        try:
            if fmt is not None:
                saved = image.save(tmp_path, fmt, quality)
            else:
                saved = image.save(tmp_path)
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

    def save_all_tabs_to_file(self, file_path):
        """開いている全タブを指定パス（.pdf または .hwi）へ1つのファイルとして保存する"""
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
                project_data = serialize_workspace_tabs(tab_entries, current_tab_index=active_idx)
                _write_json_atomic(file_path, project_data, separators=(",", ":"))

                total_pages = sum(len(e["page_states"]) for e in tab_entries)
                for tab in tabs:
                    tab.pdf_modified_pages.clear()
                    tab.scene.mark_as_saved()
                self._add_recent_file(file_path)
                self._update_all_tab_titles()
                self.update_ui_state()
                self.show_toast(
                    f"{len(tab_entries)}個のタブ（全{total_pages}ページ）を .hwi としてまとめて保存しました"
                )
                return True

            # PDFまとめ保存
            pdf_mod = _get_pymupdf()
            out_doc = pdf_mod.open()
            total_pages_written = 0
            try:
                for tab in tabs:
                    if tab.scene.pending_text_item is not None:
                        tab.scene.removeItem(tab.scene.pending_text_item)
                        tab.scene.pending_text_item = None
                    if tab.current_pdf_doc is not None and len(tab.current_pdf_doc) > 0:
                        self._stash_tab_pdf_page_state(tab)
                        for i in range(len(tab.current_pdf_doc)):
                            if i in tab.pdf_modified_pages:
                                if (not tab.is_continuous_active) and i == tab.current_pdf_page:
                                    img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                                else:
                                    img = self._render_state_to_image(tab.pdf_page_states[i], Qt.GlobalColor.white)
                                img_bytes = qimage_to_bytes(img, "JPEG", 95)
                                orig_rect = tab.current_pdf_doc.load_page(i).rect
                                scale_pt = orig_rect.width / max(1.0, float(img.width()))
                                page_w = orig_rect.width
                                page_h = float(img.height()) * scale_pt
                                new_page = out_doc.new_page(width=page_w, height=page_h)
                                new_page.insert_image(new_page.rect, stream=img_bytes)
                            else:
                                out_doc.insert_pdf(tab.current_pdf_doc, from_page=i, to_page=i)
                            total_pages_written += 1
                    elif tab.virtual_page_count > 1:
                        self._stash_tab_pdf_page_state(tab)
                        for i in range(tab.virtual_page_count):
                            if (not tab.is_continuous_active) and i == tab.current_pdf_page:
                                img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                            else:
                                img = self._render_state_to_image(tab.pdf_page_states[i], Qt.GlobalColor.white)
                            img_bytes = qimage_to_bytes(img, "JPEG", 95)
                            new_page = out_doc.new_page(width=float(img.width()), height=float(img.height()))
                            new_page.insert_image(new_page.rect, stream=img_bytes)
                            total_pages_written += 1
                    else:
                        img = self._render_scene_to_image(tab.scene, Qt.GlobalColor.white)
                        img_bytes = qimage_to_bytes(img, "JPEG", 95)
                        new_page = out_doc.new_page(width=float(img.width()), height=float(img.height()))
                        new_page.insert_image(new_page.rect, stream=img_bytes)
                        total_pages_written += 1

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
                        was_tab_cont = t.is_continuous_active
                        t.pdf_page_states.clear()
                        t.pdf_modified_pages.clear()
                        t.pdf_thumbnail_cache.clear()
                        t.clear_continuous_meta()
                        if t.current_pdf_doc is not None and len(t.current_pdf_doc) > 0:
                            if t is self._active_doc_tab:
                                if was_tab_cont and len(t.current_pdf_doc) > 1:
                                    self._enter_continuous_mode(t)
                                else:
                                    self.load_pdf_page()
                            else:
                                pix = render_pdf_page_to_pixmap(t.current_pdf_doc.load_page(t.current_pdf_page))
                                t.scene.set_background(pix, reset_stamp_counter=False)
                                self._update_tab_title(t)
                else:
                    self._save_pdf_doc_atomic(out_doc, file_path)
                    out_doc = None
            finally:
                if out_doc is not None and not getattr(out_doc, "is_closed", False):
                    out_doc.close()

            self._add_recent_file(file_path)
            self.show_toast(
                f"{len(tabs)}個のタブ（全{total_pages_written}ページ）をPDFとしてまとめて保存しました"
            )
            return True

        except Exception as e:
            QMessageBox.critical(self, "エラー", f"タブのまとめ保存中にエラーが発生しました。\n{e}")
            return False
        finally:
            QApplication.restoreOverrideCursor()
    def _save_pdf_file(self, file_path):
        """オンメモリ処理と全ページ維持に対応した安全なPDF保存"""
        pdf_mod = _get_pymupdf()
        out_doc = pdf_mod.open()
        was_continuous = bool(self._active_doc_tab is not None and self._active_doc_tab.is_continuous_active)
        try:
            if self.current_pdf_doc is not None and len(self.current_pdf_doc) > 0:
                self._stash_current_pdf_page_state()
                total_pages = len(self.current_pdf_doc)

                for i in range(total_pages):
                    if i in self.pdf_modified_pages:
                        if (not was_continuous) and i == self.current_pdf_page:
                            img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                        else:
                            img = self._render_state_to_image(self.pdf_page_states[i], Qt.GlobalColor.white)
                        img_bytes = qimage_to_bytes(img, "JPEG", 95)

                        orig_page = self.current_pdf_doc.load_page(i)
                        orig_rect = orig_page.rect
                        # 余白変更による縦横比変化があれば反映
                        scale_pt = orig_rect.width / max(1.0, float(img.width()))
                        page_w = orig_rect.width
                        page_h = float(img.height()) * scale_pt
                        new_page = out_doc.new_page(width=page_w, height=page_h)
                        new_page.insert_image(new_page.rect, stream=img_bytes)
                    else:
                        out_doc.insert_pdf(self.current_pdf_doc, from_page=i, to_page=i)
            elif self.virtual_page_count > 1:
                self._stash_current_pdf_page_state()
                for i in range(self.virtual_page_count):
                    if (not was_continuous) and i == self.current_pdf_page:
                        img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                    else:
                        img = self._render_state_to_image(self.pdf_page_states[i], Qt.GlobalColor.white)
                    img_bytes = qimage_to_bytes(img, "JPEG", 95)
                    new_page = out_doc.new_page(width=float(img.width()), height=float(img.height()))
                    new_page.insert_image(new_page.rect, stream=img_bytes)
            else:
                img = self._render_scene_to_image(self.scene, Qt.GlobalColor.white)
                img_bytes = qimage_to_bytes(img, "JPEG", 95)
                new_page = out_doc.new_page(width=float(img.width()), height=float(img.height()))
                new_page.insert_image(new_page.rect, stream=img_bytes)

            # 現在開いているPDFと同一パスへの上書き時は一時ファイル経由で安全置換
            is_same_open_pdf = (
                self.current_pdf_doc is not None
                and self.current_file_path
                and os.path.normcase(os.path.abspath(file_path)) == os.path.normcase(os.path.abspath(self.current_file_path))
            )

            if is_same_open_pdf:
                keep_page = self.current_pdf_page

                def _close_open_pdf():
                    self.current_pdf_doc.close()
                    self.current_pdf_doc = None

                def _reopen_open_pdf():
                    self.current_pdf_doc = pdf_mod.open(file_path)
                    self.current_pdf_page = max(0, min(keep_page, len(self.current_pdf_doc) - 1))

                def _restore_open_pdf():
                    if self.current_pdf_doc is None and os.path.exists(file_path):
                        with contextlib.suppress(Exception):
                            self.current_pdf_doc = pdf_mod.open(file_path)

                self._save_pdf_doc_atomic(
                    out_doc,
                    file_path,
                    before_replace=_close_open_pdf,
                    after_replace=_reopen_open_pdf,
                    on_error=_restore_open_pdf,
                )
                out_doc = None
            else:
                self._save_pdf_doc_atomic(out_doc, file_path)
                out_doc = None

                # 別名PDF保存した場合は新しいPDFを開き直して整合性を維持
                keep_page = self.current_pdf_page if self.current_pdf_doc is not None else 0
                self._close_current_pdf()
                self.current_pdf_doc = pdf_mod.open(file_path)
                self.current_pdf_page = max(0, min(keep_page, len(self.current_pdf_doc) - 1))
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
        self._confirm_overwrite_original = False
        self._overwrite_protected = False
        self._add_recent_file(file_path)
        self.update_ui_state()
        self.show_toast("PDFとして保存しました")
    def perform_actual_save(self, file_path):
        """指定されたパスに実際に保存処理を行う"""
        self._commit_pending_property_state()
        if self._abort_if_overwrite_protected(file_path):
            return
        save_ext = os.path.splitext(file_path)[1].lower()
        rect = self.scene.sceneRect()
        if rect.isEmpty() or rect.width() <= 0 or rect.height() <= 0:
            QMessageBox.warning(self, "エラー", "保存する内容がありません（画面サイズが無効です）。")
            return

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
                        )
                    else:
                        all_states = None
                        project_data = serialize_project(self.scene)

                    _write_json_atomic(file_path, project_data, separators=(",", ":"))
                finally:
                    QApplication.restoreOverrideCursor()

                keep_page = self.current_pdf_page
                self._close_current_pdf()
                if all_states is not None and len(all_states) > 1:
                    self.virtual_page_count = len(all_states)
                    self.current_pdf_page = keep_page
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
                self._confirm_overwrite_original = False
                self._overwrite_protected = False
                self._add_recent_file(file_path)
                self.update_ui_state()
                page_info = f"（全{len(all_states)}ページ保持）" if (all_states and len(all_states) > 1) else ""
                self.show_toast(f"プロジェクトファイル (.hwi) として保存しました{page_info}")
                return

            if save_ext == ".pdf":
                self._save_pdf_file(file_path)
                return

            # 画像保存（JPEGは白背景＋高品質95で透過黒化を防止、PNGは透過維持）
            is_jpeg = save_ext in (".jpg", ".jpeg")
            bg_fill = Qt.GlobalColor.white if is_jpeg else Qt.GlobalColor.transparent
            tab = self._active_doc_tab
            if tab is not None and tab.is_continuous_active and tab.continuous_page_rects:
                cur = max(0, min(len(tab.continuous_page_rects) - 1, tab.current_pdf_page))
                self._ensure_continuous_visible_pages(tab)
                pr = tab.continuous_page_rects[cur]
                image = self._render_scene_region_to_image(self.scene, pr, bg_fill)
            else:
                image = self._render_scene_to_image(self.scene, bg_fill)

            saved = self._save_qimage_atomic(image, file_path, save_ext)
            if saved:
                # 複数ページドキュメントを編集中に単ページ画像へエクスポートした場合はページ状態を壊さない
                if self._total_page_count() <= 1:
                    self._close_current_pdf()
                    self.scene.mark_as_saved()
                    self.current_file_path = file_path
                    self.current_dir = os.path.dirname(file_path)
                    self.current_filename = os.path.splitext(os.path.basename(file_path))[0]
                    self.current_ext = save_ext
                    self._confirm_overwrite_original = False
                    self._overwrite_protected = False
                    self._add_recent_file(file_path)
                self.update_ui_state()
                self.show_toast(f"{save_ext.upper()} として保存しました")
            else:
                QMessageBox.warning(self, "エラー", "保存に失敗しました。")

        except Exception as e:
            QMessageBox.critical(self, "致命的なエラー", f"保存処理中にエラーが発生しました。\n{e}")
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
        self._is_closing = True
        self.thumbnail_panel.clear_panel()
        for tab in list(self._tab_map.values()):
            self._disconnect_tab_signals(tab)
            self._close_tab_pdf(tab)
        event.accept()

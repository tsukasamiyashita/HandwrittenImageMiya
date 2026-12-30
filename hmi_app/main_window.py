"""メインウィンドウとUI構築・制御"""

import os
import time
from PyQt6.QtCore import QRect, QSize, QTimer, Qt
from PyQt6.QtGui import QAction, QActionGroup, QDoubleValidator, QGuiApplication, QIcon, QKeySequence
from PyQt6.QtWidgets import QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox, QStatusBar, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget
from hmi_app.constants import ALLOWED_PDF_NAV_WHEEL_MODES, APP_NAME, LINE_OPTIONS, SETTINGS_FILENAME, SHAPE_OPTIONS, STAMP_PRESETS
from hmi_app.helpers import _is_qt_alive, _normalize_recent_files, create_progress_dialog, resource_path
from hmi_app.icons import get_svg_icon
from hmi_app.items import (
    ArrowItem,
    CalloutItem,
    CurvedArrowItem,
    CustomEllipseItem,
    CustomLineItem,
    CustomPathItem,
    CustomPixmapItem,
    CustomPolygonItem,
    CustomRectItem,
    CustomTextItem,
    DimensionItem,
    LabelStampItem,
    MagnifierItem,
    MarginHandleItem,
    NumberStampItem,
    SpotlightItem,
)
from hmi_app.dialogs import AboutDialog, CropActionBar, HelpCenterDialog, PageThumbnailPanel, ToastBanner
from hmi_app.v31_backup import clear_autosave_snapshot, has_autosave_snapshot, load_autosave_snapshot, save_autosave_snapshot
from hmi_app.v31_panels import AnnotationListPanel
from hmi_app.v31_pdf_extras import PdfSearchBar, PdfTextSelectionBar, search_pdf_matches
from hmi_app.v31_stamps import sanitize_saved_stamps
from hmi_app.v31_styles import sanitize_my_styles

from hmi_app.window_canvas_ops import CanvasOpsMixin
from hmi_app.window_file_ops import FileOpsMixin
from hmi_app.window_pdf_tabs import PdfAndTabMixin
from hmi_app.window_print import PrintMixin
from hmi_app.window_settings import SettingsMixin


class AdvancedAnnotationApp(PdfAndTabMixin, CanvasOpsMixin, FileOpsMixin, PrintMixin, SettingsMixin, QMainWindow):
    TOOL_HINTS = {
        "select": "クリックで選択・移動 / ダブルクリックで文字編集 / 複数選択→右クリックまたは「操作メニュー」で整列 / 上部緑丸で回転",
        "pdf_text_select": "PDF上の文字をドラッグ選択（ダブルクリックで単語・Ctrl+Aで全選択）→ Ctrl+C でコピー / 右クリックまたはEscで選択に戻る",
        "line": "ドラッグで描画 / Shiftで水平・垂直・45°固定 / カーブ・折れ線矢印は選択後に中央オレンジ丸で変形 / 右クリックで選択に戻る",
        "shape": "ドラッグで描画（連番・定型スタンプはクリック配置）/ Shiftで正方形・正円 / ルーペは水色丸で引き出し拡大 / 右クリックで選択に戻る",
        "text": "左クリックで文字を配置（そのままクリック位置に連続追加可 / 右クリックまたはEscキーで選択に戻る）",
        "callout": "指したい場所から吹き出しを置きたい場所へドラッグ → コメント入力で連続作成（右クリックまたはEscで選択に戻る）",
        "eraser": "左ドラッグで触れた注釈アイテムをまとめて消去（太さ変更で消しゴムサイズ調整 / 右クリックまたはEscで選択に戻る）",
        "crop": "残したい範囲をドラッグして選択 → Enterキーまたは下のボタンで切り抜き確定（右クリックまたはEscで選択に戻る）",
        "margin": "周囲の青いバーを外へドラッグで余白拡張・内へドラッグで余白削減（色は背景/塗色 / 右クリックで選択に戻る）",
        "eyedropper": "左クリックで色を保存（連続取得可・各色の選択から選べます） / 右クリックまたはEscで選択に戻る",
    }

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setGeometry(100, 100, 1280, 820)

        icon_path = resource_path("icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self._is_loading_settings = True
        self._settings_dirty = False
        self._app_settings = self._default_app_settings_dict()
        loaded_settings = self._read_settings_file()
        if loaded_settings is not None:
            self._app_settings.update(loaded_settings)
        self.recent_files = _normalize_recent_files(self._app_settings.get("recent_files", []))
        self.recent_colors = self._normalize_color_hex_list(self._app_settings.get("recent_colors", []))
        self.favorite_colors = self._normalize_color_hex_list(self._app_settings.get("favorite_colors", []))
        self.eyedropper_colors = self._normalize_color_hex_list(self._app_settings.get("eyedropper_colors", []))
        self.my_styles = sanitize_my_styles(self._app_settings.get("my_styles"))
        self.saved_stamps = sanitize_saved_stamps(self._app_settings.get("saved_stamps", []))
        self.autosave_enabled = bool(self._app_settings.get("autosave_enabled", True))
        self._copied_style = None
        self._last_capture_rect = None
        self._last_capture_screen_index = 0
        self._pdf_search_matches = []
        self._pdf_search_index = -1

        saved_geo = self._app_settings.get("window_geometry")
        saved_max = bool(self._app_settings.get("window_maximized", False))
        self._startup_should_maximize = True
        if saved_geo is not None:
            self._startup_should_maximize = saved_max
            self._restore_window_geometry_if_visible(saved_geo)

        # タブ間共有の注釈オブジェクトクリップボード
        self.shared_object_clipboard = {
            "items": [],
            "source_scene_id": None,
            "last_paste_scene_id": None,
            "paste_count": 0,
        }
        self._tab_map = {}  # QWidget(view) -> DocumentTab
        self._active_doc_tab = None
        self._is_closing = False
        self._last_coords_text = None
        self._last_coords_pair = None
        self._last_canvas_text = None
        self._last_window_title = None
        self._has_system_clipboard_image = False

        self.pdf_nav_wheel_mode = self._app_settings["pdf_nav_wheel_mode"]
        if self.pdf_nav_wheel_mode not in ALLOWED_PDF_NAV_WHEEL_MODES:
            self.pdf_nav_wheel_mode = "continuous"
        self.pdf_nav_thumbnails = bool(self._app_settings["pdf_nav_thumbnails"])
        self.pdf_nav_page_keys = bool(self._app_settings["pdf_nav_page_keys"])
        self.pdf_overwrite_protected = bool(self._app_settings.get("pdf_overwrite_protected", True))
        self.image_overwrite_protected = bool(self._app_settings.get("image_overwrite_protected", False))
        self.hwi_overwrite_protected = bool(self._app_settings.get("hwi_overwrite_protected", False))
        self._continuous_scroll_syncing = False
        self._continuous_render_timer = QTimer(self)
        self._continuous_render_timer.setSingleShot(True)
        self._continuous_render_timer.setInterval(45)
        self._continuous_render_timer.timeout.connect(self._flush_continuous_visible_render)

        central_container = QWidget(self)
        central_layout = QVBoxLayout(central_container)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)

        # PDF内文字検索バー（Ctrl+Fで表示、初期は非表示で画面を広く保つ）
        self._pdf_search_pending_query = ""
        self._pdf_search_timer = QTimer(self)
        self._pdf_search_timer.setSingleShot(True)
        self._pdf_search_timer.setInterval(160)
        self._pdf_search_timer.timeout.connect(self._flush_pdf_search_query)

        self.pdf_search_bar = PdfSearchBar(central_container)
        self.pdf_search_bar.queryChanged.connect(self._schedule_pdf_search_query)
        self.pdf_search_bar.nextRequested.connect(lambda: self._jump_pdf_search(1))
        self.pdf_search_bar.prevRequested.connect(lambda: self._jump_pdf_search(-1))
        self.pdf_search_bar.closeRequested.connect(self._close_pdf_search)
        self.pdf_search_bar.matchIndexSelected.connect(self._focus_pdf_search_match)
        self.pdf_search_bar.highlightAllRequested.connect(lambda: self.annotate_pdf_search_matches("marker"))
        self.pdf_search_bar.redactAllRequested.connect(lambda m: self.annotate_pdf_search_matches("redact", mode=m))
        central_layout.addWidget(self.pdf_search_bar)

        workspace_row = QWidget(central_container)
        workspace_layout = QHBoxLayout(workspace_row)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)

        # 複数ページPDF用サムネイル一覧パネル（設定ONかつ複数ページ時のみ表示）
        self.thumbnail_panel = PageThumbnailPanel(workspace_row)
        self.thumbnail_panel.pageSelected.connect(self.go_to_page)
        self.thumbnail_panel.pageActionRequested.connect(self.handle_thumbnail_page_action)
        self.thumbnail_panel.closeRequested.connect(lambda: self.set_pdf_nav_thumbnails(False))
        self.thumbnail_panel.hide()
        workspace_layout.addWidget(self.thumbnail_panel)

        # 複数ファイル用タブウィジェット
        self.doc_tabs = QTabWidget(workspace_row)
        self.doc_tabs.setObjectName("docTabs")
        self.doc_tabs.setDocumentMode(True)
        self.doc_tabs.setTabsClosable(True)
        self.doc_tabs.setMovable(True)
        self.doc_tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.doc_tabs.setUsesScrollButtons(True)
        self.doc_tabs.tabBar().setExpanding(False)
        self.doc_tabs.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.doc_tabs.tabBar().customContextMenuRequested.connect(self._show_tab_context_menu)

        self.tab_sort_menu = self._build_tab_sort_menu(self)

        corner_widget = QWidget(self.doc_tabs)
        corner_layout = QHBoxLayout(corner_widget)
        corner_layout.setContentsMargins(0, 0, 2, 0)
        corner_layout.setSpacing(1)

        self.canvas_menu_btn = QToolButton(corner_widget)
        self.canvas_menu_btn.setText("操作メニュー")
        self.canvas_menu_btn.setIcon(get_svg_icon("menu", color="#163B65", size=13))
        self.canvas_menu_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.canvas_menu_btn.setToolTip("右クリックと同じ操作メニュー（最前面/最背面・整列・図形固有設定・グループ・削除など）を表示")
        self.canvas_menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.canvas_menu_btn.setStyleSheet(
            "QToolButton { font-size: 8.2pt; font-weight: bold; padding: 0px 6px; "
            "color: #163B65; border: 1px solid #C8D2DE; border-radius: 3px; background-color: #FFFFFF; min-height: 18px; }"
            "QToolButton:hover { background-color: #E3EEF9; border-color: #005FB8; color: #005FB8; }"
        )
        self.canvas_menu_btn.clicked.connect(self.show_canvas_context_menu_from_button)
        corner_layout.addWidget(self.canvas_menu_btn)

        self.tab_sort_btn = QToolButton(corner_widget)
        self.tab_sort_btn.setIcon(get_svg_icon("sort", color="#163B65", disabled_color="#A6ABB2", size=13))
        self.tab_sort_btn.setToolTip("タブの順番を並べ替え（昇順・降順・更新日時・種類など）")
        self.tab_sort_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_sort_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tab_sort_btn.setMenu(self.tab_sort_menu)
        self.tab_sort_btn.setEnabled(False)
        self.tab_sort_btn.setStyleSheet(
            "QToolButton { font-size: 9.5pt; font-weight: bold; padding: 0px 6px; "
            "color: #163B65; border: none; border-radius: 3px; min-height: 18px; }"
            "QToolButton:hover { background-color: #E3EEF9; color: #005FB8; }"
            "QToolButton:disabled { color: #A6ABB2; background-color: transparent; }"
            "QToolButton::menu-indicator { image: none; width: 0px; }"
        )
        corner_layout.addWidget(self.tab_sort_btn)

        add_tab_btn = QToolButton(corner_widget)
        add_tab_btn.setIcon(get_svg_icon("plus", color="#005FB8", size=13, stroke_width=2.3))
        add_tab_btn.setToolTip("新しいタブを開く (Ctrl+T)")
        add_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_tab_btn.setStyleSheet(
            "QToolButton { font-size: 10pt; font-weight: bold; padding: 0px 7px; "
            "color: #005FB8; border: none; border-radius: 3px; min-height: 18px; }"
            "QToolButton:hover { background-color: #E3EEF9; }"
        )
        add_tab_btn.clicked.connect(lambda: self.new_empty_tab(switch=True))
        corner_layout.addWidget(add_tab_btn)

        self.doc_tabs.setCornerWidget(corner_widget, Qt.Corner.TopRightCorner)

        workspace_layout.addWidget(self.doc_tabs, 1)

        # 右側 注釈一覧パネル（Ctrl+Shift+L または表示メニューで切替、初期は非表示）
        self._last_annotation_panel_sig = None
        self.annotation_panel = AnnotationListPanel(workspace_row)
        self.annotation_panel.entryActivated.connect(self._on_annotation_entry_activated)
        self.annotation_panel.refresh_btn.clicked.connect(lambda: self.refresh_annotation_panel(force=True))
        self.annotation_panel.closeRequested.connect(lambda: self.toggle_annotation_panel(False))
        self.annotation_panel.hide()
        workspace_layout.addWidget(self.annotation_panel)

        central_layout.addWidget(workspace_row, 1)

        self.quick_hint_bar = self._build_quick_hint_bar(central_container)
        central_layout.addWidget(self.quick_hint_bar)

        show_hints = bool(self._app_settings["show_quick_hint_bar"])
        self.quick_hint_bar.setVisible(show_hints)

        self.setCentralWidget(central_container)

        # 最初のタブを生成
        self._create_document_tab(switch=True)

        self.toast = ToastBanner(central_container)
        self.crop_bar = CropActionBar(central_container)
        self.crop_bar.confirmClicked.connect(self.confirm_crop)
        self.crop_bar.cancelClicked.connect(self.cancel_crop)

        self.pdf_sel_bar = PdfTextSelectionBar(central_container)
        self.pdf_sel_bar.copyRequested.connect(self._shortcut_copy)
        self.pdf_sel_bar.markerRequested.connect(lambda: self.annotate_pdf_text_selection("marker"))
        self.pdf_sel_bar.underlineRequested.connect(lambda: self.annotate_pdf_text_selection("underline"))
        self.pdf_sel_bar.strikeRequested.connect(lambda: self.annotate_pdf_text_selection("strike"))
        self.pdf_sel_bar.redactRequested.connect(lambda m: self.annotate_pdf_text_selection("redact", mode=m))

        self.doc_tabs.currentChanged.connect(self._on_tab_changed)
        self.doc_tabs.tabCloseRequested.connect(self.close_tab)

        self._prev_tool_before_eyedropper = "select"
        self._capture_overlay = None
        self._capture_insert_mode = False
        self._capture_was_maximized = False

        # クリップボードの直近コピー元（アプリ内アイテム vs OSクリップボード）を追跡
        self._clipboard_source = "system"
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            mime = clipboard.mimeData()
            self._has_system_clipboard_image = bool(mime and mime.hasImage())
            clipboard.dataChanged.connect(self._on_system_clipboard_changed)

        # 線太さ・文字サイズの手入力時デバウンスUndo保存タイマー
        self._pen_width_save_timer = QTimer(self)
        self._pen_width_save_timer.setSingleShot(True)
        self._pen_width_save_timer.setInterval(450)
        self._pen_width_save_timer.timeout.connect(self._commit_pending_property_state)
        self._pending_property_commit = False

        # エクスプローラー等から連続して届く複数ファイルをまとめて自然順ソートして開くタイマー
        self._pending_external_files = []
        self._pending_external_activate = False
        self._is_opening_external_batch = False
        self._external_batch_started_at = 0.0
        self._external_open_timer = QTimer(self)
        self._external_open_timer.setSingleShot(True)
        self._external_open_timer.setInterval(260)
        self._external_open_timer.timeout.connect(self._flush_external_files)

        self._init_core_actions()
        self.init_menubar()
        self.init_toolbar()
        self.init_statusbar()

        self._apply_scene_settings(self.scene, self._app_settings)
        self._sync_toolbar_from_active_scene()
        self.set_tool("select")
        self.update_color_icons()
        self.update_ui_state()
        self._is_loading_settings = False

        # 作業中データの自動バックアップ（60秒周期、未保存タブがある時のみ一時退避）
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(60000)
        self._autosave_timer.timeout.connect(self._run_autosave_tick)
        self._autosave_timer.start()
        self._skip_startup_recovery_prompt = False
        QTimer.singleShot(250, self._check_autosave_recovery)
    def _active_tab(self):
        return self._active_doc_tab
    @property
    def scene(self):
        return self._active_doc_tab.scene if self._active_doc_tab is not None else None
    @property
    def view(self):
        return self._active_doc_tab.view if self._active_doc_tab is not None else None
    @property
    def current_pdf_doc(self):
        return self._active_doc_tab.current_pdf_doc if self._active_doc_tab is not None else None
    @current_pdf_doc.setter
    def current_pdf_doc(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_pdf_doc = value
    @property
    def current_pdf_page(self):
        return self._active_doc_tab.current_pdf_page if self._active_doc_tab is not None else 0
    @current_pdf_page.setter
    def current_pdf_page(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_pdf_page = value
    @property
    def virtual_page_count(self):
        return self._active_doc_tab.virtual_page_count if self._active_doc_tab is not None else 0
    @virtual_page_count.setter
    def virtual_page_count(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.virtual_page_count = value
    @property
    def pdf_page_states(self):
        return self._active_doc_tab.pdf_page_states if self._active_doc_tab is not None else {}
    @pdf_page_states.setter
    def pdf_page_states(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.pdf_page_states = value
    @property
    def pdf_modified_pages(self):
        return self._active_doc_tab.pdf_modified_pages if self._active_doc_tab is not None else set()
    @pdf_modified_pages.setter
    def pdf_modified_pages(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.pdf_modified_pages = value
    @property
    def current_filename(self):
        return self._active_doc_tab.current_filename if self._active_doc_tab is not None else ""
    @current_filename.setter
    def current_filename(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_filename = value
    @property
    def current_dir(self):
        return self._active_doc_tab.current_dir if self._active_doc_tab is not None else ""
    @current_dir.setter
    def current_dir(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_dir = value
    @property
    def current_ext(self):
        return self._active_doc_tab.current_ext if self._active_doc_tab is not None else ""
    @current_ext.setter
    def current_ext(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_ext = value
    @property
    def current_file_path(self):
        return self._active_doc_tab.current_file_path if self._active_doc_tab is not None else ""
    @current_file_path.setter
    def current_file_path(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.current_file_path = value
    @property
    def _confirm_overwrite_original(self):
        return self._active_doc_tab.confirm_overwrite_original if self._active_doc_tab is not None else False
    @_confirm_overwrite_original.setter
    def _confirm_overwrite_original(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.confirm_overwrite_original = bool(value)
    @property
    def _overwrite_protected(self):
        return self._active_doc_tab.overwrite_protected if self._active_doc_tab is not None else False
    @_overwrite_protected.setter
    def _overwrite_protected(self, value):
        if self._active_doc_tab is not None:
            self._active_doc_tab.overwrite_protected = bool(value)
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.toast.isVisible():
            self.toast._reposition()
        if self.crop_bar.isVisible():
            self.crop_bar.reposition()
        if hasattr(self, "pdf_sel_bar") and _is_qt_alive(self.pdf_sel_bar) and self.pdf_sel_bar.isVisible() and _is_qt_alive(self.scene):
            self.scene._emit_pdf_selection_state()
    def keyPressEvent(self, event):
        """テキスト入力中でなければ1キーでツールや太さを瞬時に切り替える"""
        if not self._is_text_input_focused():
            mods = event.modifiers()
            if mods == Qt.KeyboardModifier.NoModifier:
                key = event.key()
                if key == Qt.Key.Key_V:
                    self.set_tool("select")
                    event.accept()
                    return
                if key == Qt.Key.Key_X:
                    self.set_tool("pdf_text_select")
                    event.accept()
                    return
                if key == Qt.Key.Key_L:
                    self._select_line_combo_type("line")
                    event.accept()
                    return
                if key == Qt.Key.Key_A:
                    self._select_line_combo_type("arrow")
                    event.accept()
                    return
                if key == Qt.Key.Key_K:
                    self._select_line_combo_type("curve_arrow")
                    event.accept()
                    return
                if key == Qt.Key.Key_J:
                    self._select_line_combo_type("elbow_arrow")
                    event.accept()
                    return
                if key == Qt.Key.Key_P:
                    self._select_line_combo_type("freehand")
                    event.accept()
                    return
                if key == Qt.Key.Key_H:
                    self._select_line_combo_type("marker")
                    event.accept()
                    return
                if key == Qt.Key.Key_R:
                    self._select_shape_combo_type("rect")
                    event.accept()
                    return
                if key == Qt.Key.Key_O:
                    self._select_shape_combo_type("ellipse")
                    event.accept()
                    return
                if key == Qt.Key.Key_M:
                    self._select_shape_combo_type("mosaic")
                    event.accept()
                    return
                if key == Qt.Key.Key_U:
                    self._select_shape_combo_type("blur")
                    event.accept()
                    return
                if key == Qt.Key.Key_N:
                    self._select_shape_combo_type("stamp")
                    event.accept()
                    return
                if key == Qt.Key.Key_G:
                    self._select_shape_combo_type("label_stamp")
                    event.accept()
                    return
                if key == Qt.Key.Key_S:
                    self._select_shape_combo_type("spotlight")
                    event.accept()
                    return
                if key == Qt.Key.Key_Z:
                    self._select_shape_combo_type("magnifier")
                    event.accept()
                    return
                if key == Qt.Key.Key_E:
                    self.set_tool("eraser")
                    event.accept()
                    return
                if key == Qt.Key.Key_T:
                    self.set_tool("text")
                    event.accept()
                    return
                if key == Qt.Key.Key_B:
                    self.set_tool("callout")
                    event.accept()
                    return
                if key == Qt.Key.Key_C:
                    self.set_tool("crop")
                    event.accept()
                    return
                if key == Qt.Key.Key_I:
                    self.set_tool("eyedropper")
                    event.accept()
                    return
                if key == Qt.Key.Key_BracketLeft:
                    self._step_pen_width(-1)
                    event.accept()
                    return
                if key == Qt.Key.Key_BracketRight:
                    self._step_pen_width(1)
                    event.accept()
                    return
                if self.pdf_nav_page_keys and self._total_page_count() > 1:
                    if key == Qt.Key.Key_PageUp:
                        self.change_page(-1)
                        event.accept()
                        return
                    if key == Qt.Key.Key_PageDown:
                        self.change_page(1)
                        event.accept()
                        return
        super().keyPressEvent(event)
    def _init_core_actions(self):
        """メニューバーとツールバーで同一インスタンスを共有する主要QActionを一元生成する"""
        self.open_action = QAction("開く", self)
        self.open_action.setIcon(get_svg_icon("folder_open", size=14))
        self.open_action.setShortcut(QKeySequence("Ctrl+O"))
        self.open_action.setToolTip("画像・PDF・プロジェクトファイルを開く (Ctrl+O)")
        self.open_action.triggered.connect(self.open_file)

        self.save_action = QAction("保存", self)
        self.save_action.setIcon(get_svg_icon("save", size=14))
        self.save_action.setShortcut(QKeySequence("Ctrl+S"))
        self.save_action.setToolTip("上書き保存 (Ctrl+S)")
        self.save_action.triggered.connect(self.save_file)

        self.save_as_action = QAction("名前を付けて保存", self)
        self.save_as_action.setIcon(get_svg_icon("save_as", size=14))
        self.save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.save_as_action.setToolTip("画像やPDFとして別名保存 (Ctrl+Shift+S)")
        self.save_as_action.triggered.connect(lambda _checked=False: self.save_file_as(adjust_size=False))

        self.save_as_resize_action = QAction("容量を変更して保存", self)
        self.save_as_resize_action.setIcon(get_svg_icon("shrink", size=14))
        self.save_as_resize_action.setToolTip(
            "先に形式・画質・解像度・目標容量を設定し、容量入りファイル名で保存先を選んで保存後、エクスプローラーで開きます"
        )
        self.save_as_resize_action.triggered.connect(self.save_file_with_size_options)

        self.save_project_action = QAction("プロジェクト保存", self)
        self.save_project_action.setIcon(get_svg_icon("package", size=14))
        self.save_project_action.setShortcut(QKeySequence("Ctrl+P"))
        self.save_project_action.setToolTip("再編集可能なプロジェクト(.hwi)として保存 (Ctrl+P)")
        self.save_project_action.triggered.connect(self.save_project)

        self.save_all_tabs_action = QAction("まとめ保存", self)
        self.save_all_tabs_action.setIcon(get_svg_icon("layers", size=14))
        self.save_all_tabs_action.setShortcut(QKeySequence("Ctrl+Shift+P"))
        self.save_all_tabs_action.setToolTip("開いている全タブを1つのPDFまたはプロジェクト(.hwi)にまとめて保存 (Ctrl+Shift+P)")
        self.save_all_tabs_action.triggered.connect(self.save_all_tabs_as)

        self.file_tools_action = QAction("回転/分割/結合", self)
        self.file_tools_action.setIcon(get_svg_icon("split_merge", size=14))
        self.file_tools_action.setToolTip(
            "PDF・JPEG・PNG等の回転・反転・ページ分割・抽出・並べ替え・結合・形式変換を行います"
        )
        self.file_tools_action.triggered.connect(lambda _checked=False: self.open_file_tools_dialog())

        self.print_preview_action = QAction("印刷", self)
        self.print_preview_action.setIcon(get_svg_icon("printer", size=14))
        self.print_preview_action.setShortcut(QKeySequence("Ctrl+Alt+P"))
        self.print_preview_action.setToolTip("ライブ印刷プレビュー画面でプリンター・部数・用紙を選んで印刷 (Ctrl+Alt+P)")
        self.print_preview_action.triggered.connect(self.open_print_preview)

        self.print_direct_action = QAction("OSの印刷画面（詳細設定）...", self)
        self.print_direct_action.setIcon(get_svg_icon("printer", size=14))
        self.print_direct_action.setToolTip("Windows標準の印刷画面を開きます（OS仕様により画面内にプレビューは表示されません）")
        self.print_direct_action.triggered.connect(self.print_document)

        self.save_settings_action = QAction("設定を保存", self)
        self.save_settings_action.setIcon(get_svg_icon("settings", size=14))
        self.save_settings_action.setToolTip(
            f"現在の表示・移動方法・上書き保護・描画初期設定をアプリと同じ場所に保存します ({SETTINGS_FILENAME})"
        )
        self.save_settings_action.triggered.connect(lambda: self.save_app_settings(notify=True))

        self.pen_color_action = QAction("線・枠の色...", self)
        self.pen_color_action.setToolTip("線・枠線・吹き出し枠・スタンプの色を選択")
        self.pen_color_action.triggered.connect(self.choose_pen_color)

        self.text_color_action = QAction("文字の色...", self)
        self.text_color_action.setToolTip("テキスト・吹き出しの文字色を選択")
        self.text_color_action.triggered.connect(self.choose_text_color)

        self.brush_color_action = QAction("背景・塗色...", self)
        self.brush_color_action.setToolTip("図形・吹き出し・文字背景・余白の塗りつぶし色を選択")
        self.brush_color_action.triggered.connect(self.choose_brush_color)

        self.overwrite_protect_action = QAction("このタブを上書き禁止にする", self)
        self.overwrite_protect_action.setIcon(get_svg_icon("lock", size=14))
        self.overwrite_protect_action.setCheckable(True)
        self.overwrite_protect_action.setChecked(False)
        self.overwrite_protect_action.setToolTip("現在のタブへの上書き保存を禁止します")
        self.overwrite_protect_action.triggered.connect(self.toggle_overwrite_protection)

        self.pdf_overwrite_default_action = QAction("PDFを開いたときの初期設定: 上書き禁止にする", self)
        self.pdf_overwrite_default_action.setCheckable(True)
        self.pdf_overwrite_default_action.setChecked(self.pdf_overwrite_protected)
        self.pdf_overwrite_default_action.setToolTip(
            "オンにすると、PDFファイルを開いたときに自動で「上書き禁止中」が有効になります（「設定保存」で次回起動時も維持）"
        )
        self.pdf_overwrite_default_action.triggered.connect(self.set_pdf_overwrite_default)

        self.image_overwrite_default_action = QAction("画像を開いたときの初期設定: 上書き禁止にする", self)
        self.image_overwrite_default_action.setCheckable(True)
        self.image_overwrite_default_action.setChecked(self.image_overwrite_protected)
        self.image_overwrite_default_action.setToolTip(
            "オンにすると、PNG/JPG等の画像を開いたときも自動で「上書き禁止中」が有効になります（「設定保存」で次回起動時も維持）"
        )
        self.image_overwrite_default_action.triggered.connect(self.set_image_overwrite_default)

        self.hwi_overwrite_default_action = QAction("プロジェクト(.hwi)を開いたときの初期設定: 上書き禁止にする", self)
        self.hwi_overwrite_default_action.setCheckable(True)
        self.hwi_overwrite_default_action.setChecked(self.hwi_overwrite_protected)
        self.hwi_overwrite_default_action.setToolTip(
            "オンにすると、プロジェクトファイル(.hwi)を開いたときも自動で「上書き禁止中」が有効になり上書きを防ぎます（「設定保存」で次回起動時も維持）"
        )
        self.hwi_overwrite_default_action.triggered.connect(self.set_hwi_overwrite_default)

        self.overwrite_protect_menu = QMenu(self)
        self.overwrite_protect_menu.addAction(self.pdf_overwrite_default_action)
        self.overwrite_protect_menu.addAction(self.image_overwrite_default_action)
        self.overwrite_protect_menu.addAction(self.hwi_overwrite_default_action)
        self.overwrite_protect_menu.addSeparator()
        self.overwrite_protect_menu.addAction(self.save_settings_action)

        self.undo_action = QAction("戻る", self)
        self.undo_action.setIcon(get_svg_icon("undo", size=14))
        self.undo_action.setShortcut(QKeySequence("Ctrl+Z"))
        self.undo_action.setToolTip("直前の操作を取り消す (Ctrl+Z)")
        self.undo_action.triggered.connect(self._active_undo)

        self.redo_action = QAction("進む", self)
        self.redo_action.setIcon(get_svg_icon("redo", size=14))
        self.redo_action.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.redo_action.setToolTip("取り消した操作をやり直す (Ctrl+Y / Ctrl+Shift+Z)")
        self.redo_action.triggered.connect(self._active_redo)

        self.copy_action = QAction("コピー", self)
        self.copy_action.setIcon(get_svg_icon("copy", size=14))
        self.copy_action.setShortcut(QKeySequence("Ctrl+C"))
        self.copy_action.setToolTip("選択中の注釈（またはPDF文字選択時は文字）をコピー (Ctrl+C)")
        self.copy_action.triggered.connect(self._shortcut_copy)

        self.cut_action = QAction("切取", self)
        self.cut_action.setIcon(get_svg_icon("scissors", size=14))
        self.cut_action.setShortcut(QKeySequence("Ctrl+X"))
        self.cut_action.setToolTip("選択中の注釈を切り取り（別タブへも貼付可） (Ctrl+X)")
        self.cut_action.triggered.connect(self._shortcut_cut)

        self.paste_action = QAction("貼付", self)
        self.paste_action.setIcon(get_svg_icon("paste", size=14))
        self.paste_action.setShortcut(QKeySequence("Ctrl+V"))
        self.paste_action.setToolTip("コピー/切り取りした注釈やクリップボード画像を貼り付け (Ctrl+V)")
        self.paste_action.triggered.connect(self._shortcut_paste)

        self.delete_action = QAction("削除", self)
        self.delete_action.setIcon(get_svg_icon("trash", size=14))
        self.delete_action.setToolTip("選択中の注釈を削除 (Delete)")
        self.delete_action.triggered.connect(self._safe_delete_selected)
    def init_menubar(self):
        """メニューバーを構築する"""
        menubar = self.menuBar()

        # --- ファイルメニュー ---
        file_menu = menubar.addMenu("ファイル")

        new_canvas_act = QAction("新規キャンバス作成...", self)
        new_canvas_act.setIcon(get_svg_icon("file_plus", size=14))
        new_canvas_act.setShortcut(QKeySequence("Ctrl+N"))
        new_canvas_act.triggered.connect(self.create_new_canvas)
        file_menu.addAction(new_canvas_act)

        new_tab_act = QAction("新しいタブを開く", self)
        new_tab_act.setIcon(get_svg_icon("tab_plus", size=14))
        new_tab_act.setShortcut(QKeySequence("Ctrl+T"))
        new_tab_act.triggered.connect(lambda: self.new_empty_tab(switch=True))
        file_menu.addAction(new_tab_act)

        close_tab_act = QAction("現在のタブを閉じる", self)
        close_tab_act.setIcon(get_svg_icon("tab_close", size=14))
        close_tab_act.setShortcut(QKeySequence("Ctrl+W"))
        close_tab_act.triggered.connect(lambda _checked=False: self.close_tab())
        file_menu.addAction(close_tab_act)

        file_menu.addAction(self.open_action)

        open_clip_act = QAction("クリップボードから新規作成", self)
        open_clip_act.setIcon(get_svg_icon("clipboard_in", size=14))
        open_clip_act.setShortcut(QKeySequence("Ctrl+Shift+V"))
        open_clip_act.triggered.connect(self.open_from_clipboard)
        file_menu.addAction(open_clip_act)

        capture_act = QAction("画面を撮影して開く (範囲選択)", self)
        capture_act.setIcon(get_svg_icon("camera", size=14))
        capture_act.setShortcut(QKeySequence("Ctrl+Shift+A"))
        capture_act.triggered.connect(lambda: self.start_screen_capture(insert_as_annotation=False))
        file_menu.addAction(capture_act)

        capture_ins_act = QAction("画面を撮影して注釈画像として挿入", self)
        capture_ins_act.setIcon(get_svg_icon("image_plus", size=14))
        capture_ins_act.triggered.connect(lambda: self.start_screen_capture(insert_as_annotation=True))
        file_menu.addAction(capture_ins_act)

        recapture_act = QAction("直前と同じ範囲を再撮影", self)
        recapture_act.setIcon(get_svg_icon("camera", size=14))
        recapture_act.setShortcut(QKeySequence("Ctrl+Shift+R"))
        recapture_act.triggered.connect(self.recapture_last_region)
        file_menu.addAction(recapture_act)

        self.recent_menu = file_menu.addMenu("最近使ったファイル")
        self._rebuild_recent_menu()

        file_menu.addSeparator()

        file_menu.addAction(self.save_action)
        file_menu.addAction(self.overwrite_protect_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addAction(self.save_as_resize_action)
        file_menu.addAction(self.save_project_action)

        save_proj_as_act = QAction("名前を付けてプロジェクト保存...", self)
        save_proj_as_act.setIcon(get_svg_icon("package", size=14))
        save_proj_as_act.triggered.connect(self.save_project_as)
        file_menu.addAction(save_proj_as_act)

        file_menu.addAction(self.save_all_tabs_action)

        file_menu.addAction(self.file_tools_action)

        sensitive_act = QAction("PDFの個人情報・機密候補チェック...", self)
        sensitive_act.setIcon(get_svg_icon("shield", size=14))
        sensitive_act.triggered.connect(self.open_sensitive_info_dialog)
        file_menu.addAction(sensitive_act)

        file_menu.addSeparator()

        self.copy_canvas_action = QAction("完成画像をクリップボードにコピー", self)
        self.copy_canvas_action.setIcon(get_svg_icon("clipboard_copy", size=14))
        self.copy_canvas_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.copy_canvas_action.triggered.connect(self.copy_canvas_to_clipboard)
        file_menu.addAction(self.copy_canvas_action)

        file_menu.addSeparator()

        file_menu.addAction(self.print_preview_action)
        file_menu.addAction(self.print_direct_action)

        file_menu.addSeparator()

        overwrite_default_menu = file_menu.addMenu("上書き保護の初期設定")
        overwrite_default_menu.setIcon(get_svg_icon("lock", size=14))
        overwrite_default_menu.addAction(self.pdf_overwrite_default_action)
        overwrite_default_menu.addAction(self.image_overwrite_default_action)
        overwrite_default_menu.addAction(self.hwi_overwrite_default_action)
        overwrite_default_menu.addSeparator()
        overwrite_default_menu.addAction(self.save_settings_action)

        self.autosave_action = QAction("作業中データの自動バックアップを有効にする", self)
        self.autosave_action.setCheckable(True)
        self.autosave_action.setChecked(self.autosave_enabled)
        self.autosave_action.triggered.connect(self.set_autosave_enabled)
        file_menu.addAction(self.autosave_action)

        file_menu.addAction(self.save_settings_action)

        file_menu.addSeparator()

        exit_act = QAction("終了", self)
        exit_act.setIcon(get_svg_icon("log_out", size=14))
        exit_act.setShortcut(QKeySequence("Alt+F4"))
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        # --- 編集メニュー ---
        edit_menu = menubar.addMenu("編集")

        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)

        edit_menu.addSeparator()

        edit_menu.addAction(self.copy_action)
        edit_menu.addAction(self.cut_action)
        edit_menu.addAction(self.paste_action)

        dup_act = QAction("複製", self)
        dup_act.setIcon(get_svg_icon("copy_plus", size=14))
        dup_act.setShortcut(QKeySequence("Ctrl+D"))
        dup_act.triggered.connect(self._shortcut_duplicate)
        edit_menu.addAction(dup_act)

        sel_all_act = QAction("すべて選択", self)
        sel_all_act.setIcon(get_svg_icon("check_square", size=14))
        sel_all_act.setShortcut(QKeySequence("Ctrl+A"))
        sel_all_act.triggered.connect(self._shortcut_select_all)
        edit_menu.addAction(sel_all_act)

        edit_menu.addAction(self.delete_action)

        edit_menu.addSeparator()

        group_act = QAction("選択した注釈をグループ化", self)
        group_act.setIcon(get_svg_icon("group", size=14))
        group_act.setShortcut(QKeySequence("Ctrl+Shift+G"))
        group_act.triggered.connect(self.group_selected_items)
        edit_menu.addAction(group_act)

        ungroup_act = QAction("グループ解除", self)
        ungroup_act.setIcon(get_svg_icon("ungroup", size=14))
        ungroup_act.setShortcut(QKeySequence("Ctrl+Alt+G"))
        ungroup_act.triggered.connect(self.ungroup_selected_items)
        edit_menu.addAction(ungroup_act)

        copy_style_act = QAction("書式をコピー", self)
        copy_style_act.setIcon(get_svg_icon("palette", size=14))
        copy_style_act.setShortcut(QKeySequence("Ctrl+Alt+C"))
        copy_style_act.triggered.connect(self.copy_selected_style)
        edit_menu.addAction(copy_style_act)

        paste_style_act = QAction("書式を貼り付け", self)
        paste_style_act.setIcon(get_svg_icon("brush_style", size=14))
        paste_style_act.setShortcut(QKeySequence("Ctrl+Alt+V"))
        paste_style_act.triggered.connect(self.paste_style_to_selected)
        edit_menu.addAction(paste_style_act)

        align_menu = edit_menu.addMenu("選択アイテムの整列・配置")
        align_menu.setIcon(get_svg_icon("align", size=14))
        for label, mode in (
            ("左揃え", "left"),
            ("左右中央揃え", "hcenter"),
            ("右揃え", "right"),
            ("上揃え", "top"),
            ("上下中央揃え", "vcenter"),
            ("下揃え", "bottom"),
            ("横方向に等間隔へ並べる (3個以上)", "dist_h"),
            ("縦方向に等間隔へ並べる (3個以上)", "dist_v"),
        ):
            act = QAction(label, self)
            act.triggered.connect(lambda checked=False, m=mode: self.scene.align_selected_items(m))
            align_menu.addAction(act)

        edit_menu.addSeparator()

        crop_menu_act = QAction("切り抜き (トリミング) (C)", self)
        crop_menu_act.triggered.connect(lambda: self.set_tool("crop"))
        edit_menu.addAction(crop_menu_act)

        auto_crop_act = QAction("余白を自動トリミング", self)
        auto_crop_act.setIcon(get_svg_icon("crop", size=14))
        auto_crop_act.triggered.connect(self.auto_crop_document_margins)
        edit_menu.addAction(auto_crop_act)

        pdf_text_sel_act = QAction("PDF文字選択・コピー (X)", self)
        pdf_text_sel_act.setIcon(get_svg_icon("pdf_text", size=14))
        pdf_text_sel_act.triggered.connect(lambda: self.set_tool("pdf_text_select"))
        edit_menu.addAction(pdf_text_sel_act)

        stitch_act = QAction("画像を並べて連結 (Before / After 比較)...", self)
        stitch_act.setIcon(get_svg_icon("columns", size=14))
        stitch_act.triggered.connect(self.stitch_canvas_image)
        edit_menu.addAction(stitch_act)

        frame_shadow_act = QAction("外周に枠線・ドロップシャドウを追加...", self)
        frame_shadow_act.setIcon(get_svg_icon("frame", size=14))
        frame_shadow_act.triggered.connect(self.add_canvas_frame_and_shadow)
        edit_menu.addAction(frame_shadow_act)

        enhance_act = QAction("書類を見やすく補正（明るさ・コントラスト・傾き）...", self)
        enhance_act.setIcon(get_svg_icon("sparkles", size=14))
        enhance_act.triggered.connect(self.open_document_enhance_dialog)
        edit_menu.addAction(enhance_act)

        rotate_menu = edit_menu.addMenu("キャンバスを回転")
        rotate_menu.setIcon(get_svg_icon("rotate_cw", size=14))
        rot_cw = QAction("右に90°回転", self)
        rot_cw.setIcon(get_svg_icon("rotate_cw", size=14))
        rot_cw.triggered.connect(lambda: self.rotate_canvas(90))
        rotate_menu.addAction(rot_cw)

        rot_ccw = QAction("左に90°回転", self)
        rot_ccw.setIcon(get_svg_icon("rotate_ccw", size=14))
        rot_ccw.triggered.connect(lambda: self.rotate_canvas(-90))
        rotate_menu.addAction(rot_ccw)

        rot_180 = QAction("180°回転", self)
        rot_180.setIcon(get_svg_icon("rotate_cw", size=14))
        rot_180.triggered.connect(lambda: self.rotate_canvas(180))
        rotate_menu.addAction(rot_180)

        edit_menu.addSeparator()

        stamp_num_act = QAction("連番スタンプの次番号を設定...", self)
        stamp_num_act.setIcon(get_svg_icon("hash", size=14))
        stamp_num_act.triggered.connect(self.configure_next_stamp_number)
        edit_menu.addAction(stamp_num_act)

        preset_stamp_menu = edit_menu.addMenu("定型スタンプの種類を選択")
        preset_stamp_menu.setIcon(get_svg_icon("tag", size=14))
        for preset in STAMP_PRESETS:
            p_lbl, _, _ = preset
            p_act = QAction(p_lbl, self)
            p_act.triggered.connect(lambda checked=False, pr=preset: self._choose_label_stamp_preset(pr))
            preset_stamp_menu.addAction(p_act)

        # ツールバー「✏️ 編集 ▾」ボタン用の共有メニュー（個別ボタン未表示の編集項目を一元集約）
        self.edit_extra_menu = QMenu(self)
        self.edit_extra_menu.addAction(dup_act)
        self.edit_extra_menu.addAction(sel_all_act)
        self.edit_extra_menu.addSeparator()
        self.edit_extra_menu.addAction(group_act)
        self.edit_extra_menu.addAction(ungroup_act)
        self.edit_extra_menu.addAction(copy_style_act)
        self.edit_extra_menu.addAction(paste_style_act)
        self.edit_extra_menu.addMenu(align_menu)
        self.edit_extra_menu.addSeparator()
        self.edit_extra_menu.addAction(stitch_act)
        self.edit_extra_menu.addAction(frame_shadow_act)
        self.edit_extra_menu.addAction(enhance_act)
        self.edit_extra_menu.addAction(auto_crop_act)
        self.edit_extra_menu.addAction(pdf_text_sel_act)
        self.edit_extra_menu.addMenu(rotate_menu)
        self.edit_extra_menu.addSeparator()
        self.edit_extra_menu.addAction(stamp_num_act)
        self.edit_extra_menu.addMenu(preset_stamp_menu)

        # --- 描画メニュー ---
        draw_menu = menubar.addMenu("描画")

        draw_menu.addAction(self.pen_color_action)
        draw_menu.addAction(self.text_color_action)
        draw_menu.addAction(self.brush_color_action)
        draw_menu.addSeparator()

        style_menu = draw_menu.addMenu("線スタイル")
        self.pen_style_group = QActionGroup(self)
        self.pen_style_group.setExclusive(True)
        self.pen_style_actions = {}
        for label, style in (
            ("実線", Qt.PenStyle.SolidLine),
            ("破線", Qt.PenStyle.DashLine),
            ("点線", Qt.PenStyle.DotLine),
        ):
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(style == Qt.PenStyle.SolidLine)
            act.triggered.connect(lambda checked=False, st=style: self.change_pen_style(st))
            self.pen_style_group.addAction(act)
            style_menu.addAction(act)
            self.pen_style_actions[style] = act

        draw_menu.addSeparator()

        font_act = QAction("テキストのフォント設定...", self)
        font_act.triggered.connect(self.choose_default_font)
        draw_menu.addAction(font_act)

        self.bold_action = QAction("太字", self)
        self.bold_action.setCheckable(True)
        self.bold_action.setShortcut(QKeySequence("Ctrl+B"))
        self.bold_action.triggered.connect(self.toggle_text_bold)
        draw_menu.addAction(self.bold_action)

        self.italic_action = QAction("斜体", self)
        self.italic_action.setCheckable(True)
        self.italic_action.setShortcut(QKeySequence("Ctrl+I"))
        self.italic_action.triggered.connect(self.toggle_text_italic)
        draw_menu.addAction(self.italic_action)

        draw_menu.addSeparator()

        my_styles_act = QAction("マイスタイル管理（お気に入り書式）...", self)
        my_styles_act.setIcon(get_svg_icon("palette", size=14))
        my_styles_act.triggered.connect(self.open_my_styles_dialog)
        draw_menu.addAction(my_styles_act)

        saved_stamps_act = QAction("署名・はんこ画像の登録 / 押印...", self)
        saved_stamps_act.setIcon(get_svg_icon("stamp", size=14))
        saved_stamps_act.triggered.connect(self.open_saved_stamps_dialog)
        draw_menu.addAction(saved_stamps_act)

        date_stamp_act = QAction("日付印（確認印・検印）を作成...", self)
        date_stamp_act.setIcon(get_svg_icon("calendar", size=14))
        date_stamp_act.triggered.connect(self.open_date_stamp_dialog)
        draw_menu.addAction(date_stamp_act)

        watermark_act = QAction("透かし（ウォーターマーク）を追加...", self)
        watermark_act.setIcon(get_svg_icon("droplet", size=14))
        watermark_act.triggered.connect(self.open_watermark_dialog)
        draw_menu.addAction(watermark_act)

        dim_scale_act = QAction("寸法・計測の縮尺設定...", self)
        dim_scale_act.setIcon(get_svg_icon("ruler", size=14))
        dim_scale_act.triggered.connect(self.open_dimension_scale_dialog)
        draw_menu.addAction(dim_scale_act)

        # --- 表示メニュー ---
        view_menu = menubar.addMenu("表示")

        zi_act = QAction("拡大", self)
        zi_act.setIcon(get_svg_icon("zoom_in", size=14))
        zi_act.setShortcuts([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        zi_act.triggered.connect(self.zoom_in)
        view_menu.addAction(zi_act)

        zo_act = QAction("縮小", self)
        zo_act.setIcon(get_svg_icon("zoom_out", size=14))
        zo_act.setShortcut(QKeySequence("Ctrl+-"))
        zo_act.triggered.connect(self.zoom_out)
        view_menu.addAction(zo_act)

        zr_act = QAction("100%表示", self)
        zr_act.setShortcut(QKeySequence("Ctrl+0"))
        zr_act.triggered.connect(self.zoom_reset)
        view_menu.addAction(zr_act)

        zf_act = QAction("画面に合わせる", self)
        zf_act.setIcon(get_svg_icon("fit", size=14))
        zf_act.setShortcut(QKeySequence("Ctrl+9"))
        zf_act.triggered.connect(self.fit_to_view)
        view_menu.addAction(zf_act)

        view_menu.addSeparator()

        self.grid_action = QAction("補助グリッドを表示", self)
        self.grid_action.setIcon(get_svg_icon("grid", size=14))
        self.grid_action.setCheckable(True)
        self.grid_action.setShortcut(QKeySequence("Ctrl+G"))
        self.grid_action.triggered.connect(self.toggle_grid)
        view_menu.addAction(self.grid_action)

        self.snap_guides_action = QAction("図形・文字の吸着（スナップ）ガイドを表示", self)
        self.snap_guides_action.setIcon(get_svg_icon("magnet", size=14))
        self.snap_guides_action.setCheckable(True)
        self.snap_guides_action.setChecked(bool(self._app_settings.get("show_snap_guides", True)))
        self.snap_guides_action.triggered.connect(self.toggle_snap_guides)
        view_menu.addAction(self.snap_guides_action)

        search_pdf_act = QAction("PDF内の文字を検索...", self)
        search_pdf_act.setIcon(get_svg_icon("search", size=14))
        search_pdf_act.setShortcut(QKeySequence("Ctrl+F"))
        search_pdf_act.triggered.connect(self.open_pdf_search)
        view_menu.addAction(search_pdf_act)

        self.annotation_panel_action = QAction("注釈一覧パネルを表示", self)
        self.annotation_panel_action.setIcon(get_svg_icon("list_panel", size=14))
        self.annotation_panel_action.setCheckable(True)
        self.annotation_panel_action.setShortcut(QKeySequence("Ctrl+Shift+L"))
        self.annotation_panel_action.triggered.connect(self.toggle_annotation_panel)
        view_menu.addAction(self.annotation_panel_action)

        self.hint_bar_action = QAction("操作ヒントバーを表示", self)
        self.hint_bar_action.setCheckable(True)
        self.hint_bar_action.setChecked(self.quick_hint_bar.isVisible())
        self.hint_bar_action.triggered.connect(self.toggle_quick_hint_bar)
        view_menu.addAction(self.hint_bar_action)

        # 複数ページPDFのページ移動方法サブメニュー（ツールバーのボタンと同一メニューを共有）
        self.page_nav_menu = self._build_page_nav_menu(self)
        view_menu.addMenu(self.page_nav_menu)

        view_menu.addSeparator()

        next_tab_act = QAction("次のタブへ切り替え", self)
        next_tab_act.setShortcut(QKeySequence("Ctrl+Tab"))
        next_tab_act.triggered.connect(lambda: self.switch_tab_relative(1))
        view_menu.addAction(next_tab_act)

        prev_tab_act = QAction("前のタブへ切り替え", self)
        prev_tab_act.setShortcut(QKeySequence("Ctrl+Shift+Tab"))
        prev_tab_act.triggered.connect(lambda: self.switch_tab_relative(-1))
        view_menu.addAction(prev_tab_act)

        self.tab_sort_menu_action = view_menu.addMenu(self.tab_sort_menu)
        self.tab_sort_menu_action.setEnabled(self.doc_tabs.count() > 1)

        # --- ヘルプメニュー ---
        help_menu = menubar.addMenu("ヘルプ")

        help_center_action = QAction("使い方ガイド / ヘルプセンター", self)
        help_center_action.setIcon(get_svg_icon("book", size=14))
        help_center_action.setShortcut(QKeySequence("F1"))
        help_center_action.triggered.connect(lambda: self.show_help_center(0))
        help_menu.addAction(help_center_action)

        tool_guide_action = QAction("ツール・機能ガイド", self)
        tool_guide_action.setIcon(get_svg_icon("palette", size=14))
        tool_guide_action.triggered.connect(lambda: self.show_help_center(1))
        help_menu.addAction(tool_guide_action)

        shortcuts_action = QAction("キーボードショートカット一覧", self)
        shortcuts_action.setIcon(get_svg_icon("keyboard", size=14))
        shortcuts_action.triggered.connect(self.show_shortcuts_dialog)
        help_menu.addAction(shortcuts_action)

        tips_action = QAction("素早く伝えるコツ・Q&A", self)
        tips_action.setIcon(get_svg_icon("lightbulb", size=14))
        tips_action.triggered.connect(lambda: self.show_help_center(3))
        help_menu.addAction(tips_action)

        readme_action = QAction("Readmeを表示", self)
        readme_action.setIcon(get_svg_icon("book", size=14))
        readme_action.triggered.connect(self.show_readme)
        help_menu.addAction(readme_action)

        help_menu.addSeparator()

        version_action = QAction("バージョン情報", self)
        version_action.setIcon(get_svg_icon("info", size=14))
        version_action.triggered.connect(self.show_version_info)
        help_menu.addAction(version_action)
    def show_help_center(self, initial_tab=0):
        """検索対応・タブ切替式の統合ヘルプセンターを開く"""
        dialog = HelpCenterDialog(self, initial_tab=initial_tab)
        dialog.exec()
    def show_shortcuts_dialog(self):
        """統合ヘルプセンターのショートカット一覧タブを開く"""
        self.show_help_center(2)
    def show_readme(self):
        """統合ヘルプセンターのReadmeタブを開く"""
        self.show_help_center(4)
    def show_version_info(self):
        """リッチなバージョン情報ダイアログを表示する"""
        dialog = AboutDialog(self)
        dialog.exec()
    def init_toolbar(self):
        # ＝＝＝ メニューバー右端（ズーム・ページ移動・設定保存） ＝＝＝
        mb_corner = QWidget(self.menuBar())
        mb_corner.setStyleSheet("background: transparent;")
        mb_layout = QHBoxLayout(mb_corner)
        mb_layout.setContentsMargins(0, 1, 6, 1)
        mb_layout.setSpacing(2)

        def _add_mb_btn(text, tip, slot, icon_name=None):
            b = QToolButton(mb_corner)
            b.setText(text)
            if icon_name:
                b.setIcon(get_svg_icon(icon_name, color="#1B2430", size=13))
                b.setIconSize(QSize(13, 13))
                if text:
                    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QToolButton { padding: 0px 5px; font-size: 8.1pt; min-height: 17px; "
                "border: 1px solid transparent; border-radius: 3px; color: #1B2430; }"
                "QToolButton:hover { background-color: #E8F1FA; border-color: #B5CCE5; color: #005FB8; }"
                "QToolButton:pressed { background-color: #D6E6F7; }"
            )
            b.clicked.connect(slot)
            mb_layout.addWidget(b)
            return b

        _add_mb_btn("", "表示を縮小 (Ctrl+- / Ctrl+ホイール下)", self.zoom_out, icon_name="zoom_out")
        _add_mb_btn("", "表示を拡大 (Ctrl++ / Ctrl+ホイール上)", self.zoom_in, icon_name="zoom_in")
        _add_mb_btn("100%", "等倍(100%)表示に戻す (Ctrl+0)", self.zoom_reset)
        _add_mb_btn("全体", "画面サイズに合わせて全体を表示 (Ctrl+9)", self.fit_to_view)

        mb_sep0 = QFrame(mb_corner)
        mb_sep0.setFrameShape(QFrame.Shape.VLine)
        mb_sep0.setStyleSheet("color: #DCE3EC;")
        mb_sep0.setFixedHeight(15)
        mb_layout.addWidget(mb_sep0)

        self.prev_page_action = QAction("前", self)
        self.prev_page_action.setIcon(get_svg_icon("chevron_left", size=12))
        self.prev_page_action.setToolTip("PDFの前のページへ移動")
        self.prev_page_action.triggered.connect(lambda: self.change_page(-1))
        self.prev_page_action.setEnabled(False)
        self.prev_page_btn = QToolButton(mb_corner)
        self.prev_page_btn.setDefaultAction(self.prev_page_action)
        self.prev_page_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.prev_page_btn.setIconSize(QSize(12, 12))
        self.prev_page_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mb_layout.addWidget(self.prev_page_btn)

        self.page_jump_action = QAction("", self)
        self.page_jump_action.setToolTip("クリックしてページ番号を指定移動")
        self.page_jump_action.triggered.connect(self.jump_to_pdf_page)
        self.page_jump_action.setVisible(False)
        self.page_jump_btn = QToolButton(mb_corner)
        self.page_jump_btn.setDefaultAction(self.page_jump_action)
        self.page_jump_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.page_jump_btn.setVisible(False)
        mb_layout.addWidget(self.page_jump_btn)

        self.next_page_action = QAction("次", self)
        self.next_page_action.setIcon(get_svg_icon("chevron_right", size=12))
        self.next_page_action.setToolTip("PDFの次のページへ移動")
        self.next_page_action.triggered.connect(lambda: self.change_page(1))
        self.next_page_action.setEnabled(False)
        self.next_page_btn = QToolButton(mb_corner)
        self.next_page_btn.setDefaultAction(self.next_page_action)
        self.next_page_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.next_page_btn.setIconSize(QSize(12, 12))
        self.next_page_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mb_layout.addWidget(self.next_page_btn)

        self.page_nav_btn = QToolButton(mb_corner)
        self.page_nav_btn.setText("移動方法 ▾")
        self.page_nav_btn.setToolTip("複数ページの移動方法（サムネイル・ホイール・キー）を選択")
        self.page_nav_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.page_nav_btn.setMenu(self.page_nav_menu)
        self.page_nav_btn.setVisible(False)
        self.page_nav_btn_action = None
        mb_layout.addWidget(self.page_nav_btn)

        mb_sep = QFrame(mb_corner)
        mb_sep.setFrameShape(QFrame.Shape.VLine)
        mb_sep.setStyleSheet("color: #DCE3EC;")
        mb_sep.setFixedHeight(15)
        mb_layout.addWidget(mb_sep)

        self.toolbar_save_settings_btn = QToolButton(mb_corner)
        self.toolbar_save_settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toolbar_save_settings_btn.clicked.connect(lambda: self.save_app_settings(notify=True))
        self._update_save_settings_button_ui()
        mb_layout.addWidget(self.toolbar_save_settings_btn)

        self._mb_corner = mb_corner
        self.menuBar().setCornerWidget(mb_corner, Qt.Corner.TopRightCorner)

        def _add_compact_action_btn(tb, action, text):
            btn = QToolButton(tb)
            btn.setText(text)
            if not action.icon().isNull():
                btn.setIcon(action.icon())
                btn.setIconSize(QSize(13, 13))
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setToolTip(action.toolTip() or action.text())
            btn.setEnabled(action.isEnabled())
            btn.setVisible(action.isVisible())
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QToolButton { padding: 1px 2px; font-size: 8.0pt; min-height: 18px; }"
            )
            btn.clicked.connect(action.trigger)

            def _sync_btn(b=btn, a=action):
                b.setEnabled(a.isEnabled())
                b.setToolTip(a.toolTip() or a.text())
                b.setVisible(a.isVisible())

            action.changed.connect(_sync_btn)
            tb.addWidget(btn)
            return btn

        # ＝＝＝ 1段目のツールバー（ファイル操作・編集・ズーム） ＝＝＝
        toolbar1 = QToolBar("File and View Toolbar")
        toolbar1.setMovable(False)
        toolbar1.setIconSize(QSize(13, 13))
        toolbar1.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toolbar1.setStyleSheet(
            "QToolBar { spacing: 0px; padding: 1px 2px; }"
            "QToolButton { padding: 1px 2px; font-size: 8.0pt; min-height: 18px; }"
        )
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar1)

        # 1. ファイル操作（メニューバーと同一QActionインスタンスを共有し、長い表示名のみ短縮）
        toolbar1.addAction(self.save_action)
        self.overwrite_protect_btn = QToolButton(toolbar1)
        self.overwrite_protect_btn.setCheckable(True)
        self.overwrite_protect_btn.setChecked(False)
        self.overwrite_protect_btn.setText("上書き可")
        self.overwrite_protect_btn.setIcon(get_svg_icon("unlock", color="#4A5568", size=13))
        self.overwrite_protect_btn.setIconSize(QSize(13, 13))
        self.overwrite_protect_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.overwrite_protect_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.overwrite_protect_btn.setMenu(self.overwrite_protect_menu)
        self.overwrite_protect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.overwrite_protect_btn.clicked.connect(self.toggle_overwrite_protection)
        toolbar1.addWidget(self.overwrite_protect_btn)
        _add_compact_action_btn(toolbar1, self.save_as_action, "別名保存")
        _add_compact_action_btn(toolbar1, self.save_as_resize_action, "容量変更")
        _add_compact_action_btn(toolbar1, self.save_project_action, "プロジェクト")
        _add_compact_action_btn(toolbar1, self.save_all_tabs_action, "まとめ")
        _add_compact_action_btn(toolbar1, self.file_tools_action, "分割/結合")
        toolbar1.addAction(self.open_action)

        capture_toolbar_action = QAction("撮影", self)
        capture_toolbar_action.setIcon(get_svg_icon("camera", size=14))
        capture_toolbar_action.setToolTip("画面の任意範囲を撮影してすぐ編集 (Ctrl+Shift+A)")
        capture_toolbar_action.triggered.connect(lambda: self.start_screen_capture(insert_as_annotation=False))
        toolbar1.addAction(capture_toolbar_action)

        copy_img_toolbar_action = QAction("画像コピー", self)
        copy_img_toolbar_action.setIcon(get_svg_icon("clipboard_copy", size=14))
        copy_img_toolbar_action.setToolTip("完成画像をクリップボードへコピーして即貼り付け共有 (Ctrl+Shift+C)")
        copy_img_toolbar_action.triggered.connect(self.copy_canvas_to_clipboard)
        toolbar1.addAction(copy_img_toolbar_action)

        toolbar1.addAction(self.print_preview_action)

        toolbar1.addSeparator()

        # Undo/Redo + 編集操作
        toolbar1.addAction(self.undo_action)
        toolbar1.addAction(self.redo_action)
        toolbar1.addSeparator()
        toolbar1.addAction(self.copy_action)
        toolbar1.addAction(self.cut_action)
        toolbar1.addAction(self.paste_action)
        toolbar1.addAction(self.delete_action)

        self.edit_extra_btn = QToolButton(toolbar1)
        self.edit_extra_btn.setText("編集 ▾")
        self.edit_extra_btn.setIcon(get_svg_icon("edit_sliders", color="#163B65", size=13))
        self.edit_extra_btn.setIconSize(QSize(13, 13))
        self.edit_extra_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.edit_extra_btn.setToolTip(
            "その他の編集機能（複製・すべて選択・グループ化/解除・書式コピー/貼付・整列・画像連結・枠線/影・書類補正・回転・連番・定型スタンプ）"
        )
        self.edit_extra_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.edit_extra_btn.setMenu(self.edit_extra_menu)
        self.edit_extra_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_extra_btn.setStyleSheet(
            "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D2DE; border-radius: 3px; "
            "color: #163B65; font-size: 8.0pt; font-weight: bold; padding: 1px 4px; min-height: 18px; margin-left: 2px; }"
            "QToolButton:hover { background-color: #E8F1FA; border-color: #005FB8; color: #005FB8; }"
            "QToolButton:pressed { background-color: #D6E6F7; }"
            "QToolButton::menu-indicator { image: none; width: 0px; }"
        )
        toolbar1.addWidget(self.edit_extra_btn)

        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)

        # ＝＝＝ 2段目のツールバー（描画ツール＋線種/図形種＋色・背景・透過・太さ・サイズ・スポイト） ＝＝＝
        toolbar2 = QToolBar("Draw Toolbar")
        toolbar2.setMovable(False)
        toolbar2.setIconSize(QSize(12, 12))
        toolbar2.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toolbar2.setStyleSheet(
            "QToolBar { spacing: 0px; padding: 1px 1px; }"
            "QToolBar::separator { width: 1px; background-color: #DCE3EC; margin: 3px 1px; }"
            "QToolButton { padding: 1px 1px; font-size: 7.7pt; min-height: 18px; }"
            "QToolBar QLabel { font-size: 7.6pt; padding-left: 1px; padding-right: 0px; }"
        )
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar2)

        self.tool_actions = {}

        # 左側: 固定の基本ツール一覧（線種・図形種も常に表示）
        act_sel = QAction("選択", self)
        act_sel.setIcon(get_svg_icon("cursor", size=12))
        act_sel.setCheckable(True)
        act_sel.setToolTip("注釈の選択・移動・リサイズ (V / Esc)")
        act_sel.triggered.connect(lambda checked: self.set_tool("select"))
        toolbar2.addAction(act_sel)
        self.tool_actions["select"] = act_sel

        act_pdf_text = QAction("文字選択", self)
        act_pdf_text.setIcon(get_svg_icon("pdf_text", size=12))
        act_pdf_text.setCheckable(True)
        act_pdf_text.setToolTip("PDF上の文字をドラッグ選択してコピー (X / Ctrl+C)")
        act_pdf_text.triggered.connect(lambda checked: self.set_tool("pdf_text_select"))
        toolbar2.addAction(act_pdf_text)
        self.tool_actions["pdf_text_select"] = act_pdf_text

        act_line = QAction("線", self)
        act_line.setIcon(get_svg_icon("line", size=12))
        act_line.setCheckable(True)
        act_line.setToolTip("直線・矢印・カーブ矢印・折れ線矢印・曲線・マーカー (L / A / K / J / P / H)")
        act_line.triggered.connect(lambda checked: self.set_tool("line"))
        toolbar2.addAction(act_line)
        self.tool_actions["line"] = act_line

        self.line_combo = QComboBox(self)
        self.line_combo.addItems([label for label, _ in LINE_OPTIONS])
        self.line_combo.setStyleSheet(
            "QComboBox { min-width: 68px; max-width: 78px; font-size: 7.7pt; padding: 1px 2px; }"
            "QComboBox::drop-down { width: 11px; }"
        )
        self.line_combo.setToolTip("線の種類を選択（カーブ矢印・折れ線矢印も選択可）")
        self.line_combo.currentIndexChanged.connect(self.change_line_type)
        toolbar2.addWidget(self.line_combo)

        act_shape = QAction("図形", self)
        act_shape.setIcon(get_svg_icon("shapes", size=12))
        act_shape.setCheckable(True)
        act_shape.setToolTip("図形・モザイク・ぼかし・連番/定型スタンプ・スポットライト・ルーペ (R/O/M/U/N/G/S/Z)")
        act_shape.triggered.connect(lambda checked: self.set_tool("shape"))
        toolbar2.addAction(act_shape)
        self.tool_actions["shape"] = act_shape

        self.shape_combo = QComboBox(self)
        self.shape_combo.addItems([label for label, _ in SHAPE_OPTIONS])
        self.shape_combo.setMaxVisibleItems(18)
        self.shape_combo.setStyleSheet(
            "QComboBox { min-width: 58px; max-width: 70px; font-size: 7.7pt; padding: 1px 2px; }"
            "QComboBox::drop-down { width: 11px; }"
        )
        self.shape_combo.setToolTip("図形・括弧・記号・モザイク・ぼかし・スタンプ・注目枠・ルーペを選択")
        self.shape_combo.currentIndexChanged.connect(self.change_shape_type)
        toolbar2.addWidget(self.shape_combo)

        act_text = QAction("文字", self)
        act_text.setIcon(get_svg_icon("type", size=12))
        act_text.setCheckable(True)
        act_text.setToolTip("テキストを入力して好きな位置へ配置 (T)")
        act_text.triggered.connect(lambda checked: self.set_tool("text"))
        toolbar2.addAction(act_text)
        self.tool_actions["text"] = act_text

        act_callout = QAction("吹出", self)
        act_callout.setIcon(get_svg_icon("callout", size=12))
        act_callout.setCheckable(True)
        act_callout.setToolTip("矢印しっぽ付き吹き出しをドラッグで一発作成 (B)")
        act_callout.triggered.connect(lambda checked: self.set_tool("callout"))
        toolbar2.addAction(act_callout)
        self.tool_actions["callout"] = act_callout

        act_insert_img = QAction("挿入", self)
        act_insert_img.setIcon(get_svg_icon("image_plus", size=12))
        act_insert_img.setToolTip("別の画像やPDFページを注釈として挿入")
        act_insert_img.triggered.connect(self.insert_image)
        toolbar2.addAction(act_insert_img)

        act_crop = QAction("切抜", self)
        act_crop.setIcon(get_svg_icon("crop", size=12))
        act_crop.setCheckable(True)
        act_crop.setToolTip("必要な範囲だけをドラッグしてトリミング (C)")
        act_crop.triggered.connect(lambda checked: self.set_tool("crop"))
        toolbar2.addAction(act_crop)
        self.tool_actions["crop"] = act_crop

        act_add_margin = QAction("余白", self)
        act_add_margin.setIcon(get_svg_icon("margin", size=12))
        act_add_margin.setCheckable(True)
        act_add_margin.setToolTip("周囲の青いバーをドラッグして余白を拡張・削減")
        act_add_margin.triggered.connect(lambda checked: self.set_tool("margin"))
        toolbar2.addAction(act_add_margin)
        self.tool_actions["margin"] = act_add_margin

        act_eraser = QAction("消去", self)
        act_eraser.setIcon(get_svg_icon("eraser", size=12))
        act_eraser.setCheckable(True)
        act_eraser.setToolTip("消しゴム: ドラッグして触れた注釈をまとめて消去 (E)")
        act_eraser.triggered.connect(lambda checked: self.set_tool("eraser"))
        toolbar2.addAction(act_eraser)
        self.tool_actions["eraser"] = act_eraser

        self.tool_actions["select"].setChecked(True)

        toolbar2.addSeparator()

        self._color_btn_style_normal = (
            "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D2DE; border-radius: 4px; "
            "color: #1B2430; font-size: 7.7pt; padding: 1px 2px; min-height: 18px; }"
            "QToolButton:hover { background-color: #E8F1FA; border: 1px solid #005FB8; color: #005FB8; }"
            "QToolButton:pressed { background-color: #D6E6F7; border: 1px solid #004E98; }"
        )
        self._color_btn_style_active = (
            "QToolButton { background-color: #EAF3FC; border: 1px solid #6FA8DC; border-radius: 4px; "
            "color: #0E4278; font-size: 7.7pt; font-weight: bold; padding: 1px 2px; min-height: 18px; }"
            "QToolButton:hover { background-color: #DCEBFA; border: 1px solid #005FB8; color: #004E98; }"
            "QToolButton:pressed { background-color: #CCE0F5; border: 1px solid #004E98; }"
        )
        self._style_lbl_normal = "color: #344356; font-weight: normal; font-size: 7.6pt; padding-left: 1px; padding-right: 0px;"
        self._style_lbl_active = "color: #0E4278; font-weight: bold; font-size: 7.6pt; padding-left: 1px; padding-right: 0px;"

        def _make_ctx_color_btn(role_key, text, min_w):
            btn = QToolButton(toolbar2)
            btn.setText(text)
            btn.setMinimumWidth(min_w)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setIconSize(QSize(12, 12))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("color_role_key", role_key)
            btn.setProperty("color_role_base_tip", f"{text}を変更")
            btn.setStyleSheet(self._color_btn_style_normal)
            btn.clicked.connect(lambda _c=False, rk=role_key, b=btn: self._show_color_popup(rk, b))
            return btn

        self._ctx_actions = {}

        self._ctx_pen_btn = _make_ctx_color_btn("pen", "線・枠の色", 64)
        self._ctx_actions["pen_color"] = toolbar2.addWidget(self._ctx_pen_btn)

        self._ctx_text_btn = _make_ctx_color_btn("text", "文字の色", 56)
        self._ctx_actions["text_color"] = toolbar2.addWidget(self._ctx_text_btn)

        self._ctx_brush_btn = _make_ctx_color_btn("brush", "背景・塗色", 64)
        self._ctx_actions["brush_color"] = toolbar2.addWidget(self._ctx_brush_btn)

        self._pen_color_btns = [self._ctx_pen_btn]
        self._text_color_btns = [self._ctx_text_btn]
        self._brush_color_btns = [self._ctx_brush_btn]

        self._ctx_fill_lbl = QLabel("塗り:")
        self._ctx_fill_lbl.setStyleSheet(self._style_lbl_normal)
        self._ctx_actions["fill_lbl"] = toolbar2.addWidget(self._ctx_fill_lbl)
        self.fill_combo = QComboBox(self)
        self.fill_combo.addItems(["透過(枠)", "塗りつぶし", "半透明塗り"])
        self.fill_combo.setStyleSheet(
            "QComboBox { min-width: 58px; max-width: 66px; font-size: 7.7pt; padding: 1px 2px; }"
            "QComboBox::drop-down { width: 11px; }"
        )
        self.fill_combo.setToolTip("図形やテキスト背景の塗りつぶし/透過モードを選択")
        self.fill_combo.currentIndexChanged.connect(self.change_fill_mode)
        self._ctx_actions["fill_combo"] = toolbar2.addWidget(self.fill_combo)

        def _wrap_combo_with_stepper(combo, step_fn, up_tip, down_tip):
            """コンボボックス右横に長押し対応の上下トグルボタン（▲/▼）を結合する"""
            box = QWidget(toolbar2)
            hl = QHBoxLayout(box)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(1)
            hl.addWidget(combo)

            btn_col = QVBoxLayout()
            btn_col.setContentsMargins(0, 0, 0, 0)
            btn_col.setSpacing(0)
            btn_style_top = (
                "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D2DE; "
                "border-top-left-radius: 2px; border-top-right-radius: 2px; border-bottom: none; "
                "color: #163B65; font-size: 5.5pt; padding: 0px; margin: 0px; }"
                "QToolButton:hover { background-color: #E8F1FA; border-color: #005FB8; color: #005FB8; }"
                "QToolButton:pressed { background-color: #CCE0F5; }"
            )
            btn_style_bot = (
                "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D2DE; "
                "border-bottom-left-radius: 2px; border-bottom-right-radius: 2px; "
                "color: #163B65; font-size: 5.5pt; padding: 0px; margin: 0px; }"
                "QToolButton:hover { background-color: #E8F1FA; border-color: #005FB8; color: #005FB8; }"
                "QToolButton:pressed { background-color: #CCE0F5; }"
            )
            up_btn = QToolButton(box)
            up_btn.setText("▲")
            up_btn.setFixedSize(16, 11)
            up_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            up_btn.setAutoRepeat(True)
            up_btn.setAutoRepeatDelay(300)
            up_btn.setAutoRepeatInterval(60)
            up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            up_btn.setToolTip(up_tip)
            up_btn.setStyleSheet(btn_style_top)
            up_btn.clicked.connect(lambda _c=False, fn=step_fn: fn(1))

            down_btn = QToolButton(box)
            down_btn.setText("▼")
            down_btn.setFixedSize(16, 11)
            down_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            down_btn.setAutoRepeat(True)
            down_btn.setAutoRepeatDelay(300)
            down_btn.setAutoRepeatInterval(60)
            down_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            down_btn.setToolTip(down_tip)
            down_btn.setStyleSheet(btn_style_bot)
            down_btn.clicked.connect(lambda _c=False, fn=step_fn: fn(-1))

            btn_col.addWidget(up_btn)
            btn_col.addWidget(down_btn)
            hl.addLayout(btn_col)
            return box, up_btn, down_btn

        self._ctx_width_lbl = QLabel("太さ:")
        self._ctx_width_lbl.setStyleSheet(self._style_lbl_normal)
        self._ctx_actions["width_lbl"] = toolbar2.addWidget(self._ctx_width_lbl)
        self.width_combo = QComboBox(self)
        self.width_combo.setEditable(True)
        self.width_combo.setStyleSheet(
            "QComboBox { min-width: 44px; max-width: 48px; font-size: 7.9pt; padding: 1px 2px; }"
            "QComboBox::drop-down { width: 12px; }"
        )
        self.width_combo.setValidator(QDoubleValidator(0.1, 200.0, 1, self.width_combo))
        width_options = ["0.5", "1.0", "1.5", "2.0", "3.0", "4.0", "5.0", "6.0", "8.0", "10.0", "12.0", "15.0", "20.0", "30.0", "50.0"]
        self.width_combo.addItems(width_options)
        self._set_numeric_combo_text(self.width_combo, self.scene.pen_width)
        self.width_combo.setToolTip("線・図形枠・消しゴムの太さ(px)を指定（右の▲▼長押し / [ ] キーでも増減）")
        self.width_combo.activated.connect(self._on_width_combo_activated)
        self.width_combo.currentTextChanged.connect(self.change_pen_width_text)
        if self.width_combo.lineEdit():
            self.width_combo.lineEdit().setCursorPosition(0)
            self.width_combo.lineEdit().editingFinished.connect(self._commit_pending_property_state)
        width_stepper, self.width_up_btn, self.width_down_btn = _wrap_combo_with_stepper(
            self.width_combo,
            self.step_pen_width_delta,
            "太さを上げる（長押しで連続変更）",
            "太さを下げる（長押しで連続変更）",
        )
        self._ctx_actions["width_combo"] = toolbar2.addWidget(width_stepper)

        self._ctx_size_lbl = QLabel("サイズ:")
        self._ctx_size_lbl.setStyleSheet(self._style_lbl_normal)
        self._ctx_actions["size_lbl"] = toolbar2.addWidget(self._ctx_size_lbl)
        self.font_size_combo = QComboBox(self)
        self.font_size_combo.setEditable(True)
        self.font_size_combo.setStyleSheet(
            "QComboBox { min-width: 44px; max-width: 48px; font-size: 7.9pt; padding: 1px 2px; }"
            "QComboBox::drop-down { width: 12px; }"
        )
        self.font_size_combo.setValidator(QDoubleValidator(1.0, 500.0, 1, self.font_size_combo))
        font_size_options = ["8", "10", "12", "14", "16", "18", "20", "24", "28", "32", "36", "48", "60", "72", "96", "120"]
        self.font_size_combo.addItems(font_size_options)
        self._set_numeric_combo_text(self.font_size_combo, self.scene.current_font_size)
        self.font_size_combo.setToolTip("テキストの文字サイズ(pt)を指定（右の▲▼長押しでも増減）")
        self.font_size_combo.activated.connect(self._on_font_size_combo_activated)
        self.font_size_combo.currentTextChanged.connect(self.change_font_size_text)
        if self.font_size_combo.lineEdit():
            self.font_size_combo.lineEdit().setCursorPosition(0)
            self.font_size_combo.lineEdit().editingFinished.connect(self._commit_pending_property_state)
        size_stepper, self.font_size_up_btn, self.font_size_down_btn = _wrap_combo_with_stepper(
            self.font_size_combo,
            self.step_font_size_delta,
            "文字サイズを大きくする（長押しで連続変更）",
            "文字サイズを小さくする（長押しで連続変更）",
        )
        self._ctx_actions["size_combo"] = toolbar2.addWidget(size_stepper)

        toolbar2.addSeparator()

        act_eyedropper = QAction("スポイト", self)
        act_eyedropper.setIcon(get_svg_icon("eyedropper", size=14))
        act_eyedropper.setCheckable(True)
        act_eyedropper.setToolTip("画像上の色を保存して各色選択で使えるようにします (I) [左クリック: 保存（連続取得可） / 右クリック: 選択に戻る]")
        act_eyedropper.triggered.connect(lambda checked: self.set_tool("eyedropper"))
        toolbar2.addAction(act_eyedropper)
        self.tool_actions["eyedropper"] = act_eyedropper

        self._ctx_hint_lbl = None
    def _build_quick_hint_bar(self, parent):
        """キャンバスの邪魔にならないコンパクトな操作ヒントバーを生成する"""
        bar = QFrame(parent)
        bar.setObjectName("quickHintBar")
        bar.setStyleSheet(
            "QFrame#quickHintBar {"
            "  background-color: #F6F8FB;"
            "  border-top: 1px solid #D4DCE5;"
            "}"
        )
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(8, 1, 4, 1)
        layout.setSpacing(8)

        hints = [
            ("ホイール", "上下スクロール"),
            ("Shift+ホイール", "左右スクロール"),
            ("Ctrl+ホイール", "拡大/縮小"),
            ("Space+ドラッグ", "画面移動"),
            ("Esc", "選択/移動に戻る"),
            ("Shift+ドラッグ", "角度/正方形固定"),
            ("Ctrl+Z", "戻る"),
            ("Del", "削除"),
        ]
        for key_label, desc in hints:
            item_html = (
                f"<span style='background-color: #FFFFFF; border: 1px solid #C8D0DA; "
                f"color: #2C3E50; padding: 0px 4px; font-size: 7.8pt; font-weight: bold;'>{key_label}</span>"
                f"<span style='color: #5C6672; font-size: 7.8pt;'> {desc}</span>"
            )
            lbl = QLabel(item_html, bar)
            lbl.setTextFormat(Qt.TextFormat.RichText)
            lbl.setStyleSheet("background: transparent; border: none;")
            layout.addWidget(lbl)

        layout.addStretch(1)

        help_btn = QToolButton(bar)
        help_btn.setText("F1 全操作")
        help_btn.setToolTip("ヘルプセンター（ショートカット・操作一覧）を開く")
        help_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        help_btn.setStyleSheet(
            "QToolButton { background: transparent; border: 1px solid transparent; "
            "color: #005FB8; font-size: 7.8pt; font-weight: bold; padding: 0px 5px; min-height: 15px; border-radius: 3px; }"
            "QToolButton:hover { background-color: #E3EEF9; border-color: #B5D0EB; }"
        )
        help_btn.clicked.connect(lambda: self.show_help_center(2))
        layout.addWidget(help_btn)

        close_btn = QToolButton(bar)
        close_btn.setText("×")
        close_btn.setToolTip("操作ヒントバーを隠す（表示メニューから再表示できます）")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            "QToolButton { background: transparent; border: none; color: #777E88; "
            "font-size: 9.5pt; font-weight: bold; padding: 0px 4px; min-height: 15px; border-radius: 3px; }"
            "QToolButton:hover { background-color: #E2E6EC; color: #222222; }"
        )
        close_btn.clicked.connect(lambda: self.toggle_quick_hint_bar(False))
        layout.addWidget(close_btn)

        bar.setFixedHeight(20)
        return bar
    def init_statusbar(self):
        """現在のツール・座標・キャンバスサイズ・ズーム率を表示するステータスバーを構築"""
        sb = QStatusBar(self)
        self.setStatusBar(sb)

        self._status_base_hint = self.TOOL_HINTS["select"]
        self._status_temp_timer = QTimer(self)
        self._status_temp_timer.setSingleShot(True)
        self._status_temp_timer.timeout.connect(self._restore_status_hint)

        self.status_hint_label = QLabel(self._status_base_hint)
        self.status_hint_label.setStyleSheet("color: #333333; padding: 1px 5px;")
        sb.addWidget(self.status_hint_label, 1)

        self.status_coords_label = QLabel("X: -, Y: -")
        sb.addPermanentWidget(self.status_coords_label)

        self.status_canvas_label = QLabel("キャンバス: なし")
        sb.addPermanentWidget(self.status_canvas_label)

        self.status_zoom_label = QLabel("ズーム: 100%")
        sb.addPermanentWidget(self.status_zoom_label)

        self.status_overwrite_btn = QToolButton(sb)
        self.status_overwrite_btn.setCheckable(True)
        self.status_overwrite_btn.setChecked(False)
        self.status_overwrite_btn.setText("上書き可")
        self.status_overwrite_btn.setIcon(get_svg_icon("unlock", color="#57606A", size=13))
        self.status_overwrite_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.status_overwrite_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_overwrite_btn.clicked.connect(self.toggle_overwrite_protection)
        sb.addPermanentWidget(self.status_overwrite_btn)

        self.status_fit_btn = QToolButton(sb)
        self.status_fit_btn.setText("全体表示")
        self.status_fit_btn.setIcon(get_svg_icon("fit", color="#163B65", disabled_color="#9AA0A6", size=13))
        self.status_fit_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.status_fit_btn.setToolTip("画面サイズに合わせて全体を表示 (Ctrl+9)")
        self.status_fit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_fit_btn.setEnabled(False)
        self.status_fit_btn.setStyleSheet(
            "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D0DA; "
            "border-radius: 3px; color: #163B65; font-size: 8pt; padding: 0px 6px; min-height: 15px; }"
            "QToolButton:hover { background-color: #E3EEF9; border-color: #005FB8; color: #005FB8; }"
            "QToolButton:disabled { background-color: #F2F4F7; color: #9AA0A6; border-color: #DCE1E8; }"
        )
        self.status_fit_btn.clicked.connect(self.fit_to_view)
        sb.addPermanentWidget(self.status_fit_btn)

        self.status_save_settings_btn = QToolButton(sb)
        self.status_save_settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_save_settings_btn.clicked.connect(lambda: self.save_app_settings(notify=True))
        self._update_save_settings_button_ui()
        sb.addPermanentWidget(self.status_save_settings_btn)
    def _update_cursor_coords(self, scene_pos):
        if self.scene is not None and self.scene.bg_item is not None:
            pair = (round(scene_pos.x()), round(scene_pos.y()))
            if pair == self._last_coords_pair:
                return
            self._last_coords_pair = pair
            txt = f"X: {pair[0]}, Y: {pair[1]}"
        else:
            if self._last_coords_pair is None and self._last_coords_text == "X: -, Y: -":
                return
            self._last_coords_pair = None
            txt = "X: -, Y: -"
        if txt != self._last_coords_text:
            self._last_coords_text = txt
            self.status_coords_label.setText(txt)
    def _restore_status_hint(self):
        if _is_qt_alive(getattr(self, "status_hint_label", None)):
            self.status_hint_label.setText(getattr(self, "_status_base_hint", ""))
    def _show_status_hint(self, text, timeout_ms=0):
        """ステータスバー左欄のテキスト重なりを防ぎつつ一時メッセージと常時ヒントを切り替える"""
        if not _is_qt_alive(getattr(self, "status_hint_label", None)):
            return
        if timeout_ms > 0:
            self.status_hint_label.setText(text)
            if hasattr(self, "_status_temp_timer"):
                self._status_temp_timer.start(int(timeout_ms))
        else:
            self._status_base_hint = text
            if hasattr(self, "_status_temp_timer") and self._status_temp_timer.isActive():
                self._status_temp_timer.stop()
            self.status_hint_label.setText(text)
    def _on_zoom_changed(self, zoom_factor):
        pct = int(round(zoom_factor * 100.0))
        self.status_zoom_label.setText(f"ズーム: {pct}%")
        if self.scene.current_tool == "margin":
            self.scene.update_margin_handles()
        self.scene.invalidate_handles()
    def update_window_title(self):
        base = APP_NAME
        total = self._total_page_count()
        tab = self._active_doc_tab
        if self.current_file_path:
            name = os.path.basename(self.current_file_path)
            if total > 1 or self.current_pdf_doc is not None:
                shown_total = total if total > 0 else 1
                title = f"{base} - {name} (Page {self.current_pdf_page + 1}/{shown_total})"
            else:
                title = f"{base} - {name}"
        elif tab is not None and tab.custom_title:
            if total > 1:
                title = f"{base} - {tab.custom_title} (Page {self.current_pdf_page + 1}/{total})"
            else:
                title = f"{base} - {tab.custom_title}"
        elif self.scene.bg_item is not None:
            title = f"{base} - 無題キャンバス"
        else:
            title = base

        if self._has_any_unsaved_changes():
            title = f"* {title}"
        if self._overwrite_protected:
            title = f"{title} [🔒 上書き禁止中]"
        if title != self._last_window_title:
            self._last_window_title = title
            self.setWindowTitle(title)
        self._update_tab_title(self._active_doc_tab)
    def _sync_menubar_corner_width(self):
        """メニューバー右端コーナーの必要幅を再計算してボタン切れや省略(...)を防ぐ"""
        mb_corner = getattr(self, "_mb_corner", None)
        if not _is_qt_alive(mb_corner):
            return
        mb_layout = mb_corner.layout()
        if mb_layout is None:
            return
        mb_layout.invalidate()
        mb_layout.activate()
        want_w = mb_layout.sizeHint().width()
        if want_w > 0 and (mb_corner.width() != want_w or mb_corner.minimumWidth() != want_w):
            mb_corner.setFixedWidth(want_w)
            self.menuBar().setCornerWidget(mb_corner, Qt.Corner.TopRightCorner)
    def update_ui_state(self):
        """ボタンの有効状態・タイトル・キャンバス情報表示を一括同期する"""
        if self._is_closing or not _is_qt_alive(self.scene):
            return
        self.undo_action.setEnabled(self.scene.can_undo())
        self.redo_action.setEnabled(self.scene.can_redo())
        if self.scene.can_undo():
            self.undo_action.setToolTip(
                f"戻る: {self.scene.undo_label()}（残り {self.scene.undo_count()} 件） (Ctrl+Z)"
            )
        else:
            self.undo_action.setToolTip("直前の操作を取り消す (Ctrl+Z)")
        if self.scene.can_redo():
            self.redo_action.setToolTip(
                f"進む: {self.scene.redo_label()}（残り {self.scene.redo_count()} 件） (Ctrl+Y / Ctrl+Shift+Z)"
            )
        else:
            self.redo_action.setToolTip("取り消した操作をやり直す (Ctrl+Y / Ctrl+Shift+Z)")

        has_selection = any(
            it != self.scene.bg_item and not isinstance(it, MarginHandleItem)
            for it in self.scene.selectedItems()
        )
        has_pdf_text_sel = self.scene.current_tool == "pdf_text_select" and self.scene.has_pdf_text_selection()
        self.delete_action.setEnabled(has_selection)
        if hasattr(self, "copy_action"):
            self.copy_action.setEnabled(has_selection or has_pdf_text_sel)
        if hasattr(self, "cut_action"):
            self.cut_action.setEnabled(has_selection)
        if hasattr(self, "paste_action"):
            self.paste_action.setEnabled(
                bool(self.shared_object_clipboard.get("items")) or self._has_system_clipboard_image
            )

        rect = self.scene.sceneRect()
        has_canvas = self.scene.bg_item is not None and not rect.isEmpty()
        if hasattr(self, "status_fit_btn"):
            self.status_fit_btn.setEnabled(has_canvas)
        if has_canvas:
            item_count = self.scene.annotation_item_count()
            canvas_txt = f"サイズ: {int(round(rect.width()))} × {int(round(rect.height()))} px  (注釈: {item_count})"
        else:
            canvas_txt = "キャンバス: なし"
        if canvas_txt != self._last_canvas_text:
            self._last_canvas_text = canvas_txt
            self.status_canvas_label.setText(canvas_txt)

        has_any_content = bool(self._content_tabs())
        if hasattr(self, "save_all_tabs_action"):
            self.save_all_tabs_action.setEnabled(has_any_content)
        if hasattr(self, "print_preview_action"):
            self.print_preview_action.setEnabled(has_any_content)
        if hasattr(self, "print_direct_action"):
            self.print_direct_action.setEnabled(has_any_content)

        total = self._total_page_count()
        has_multi = total > 1
        if total > 0:
            self.prev_page_action.setEnabled(self.current_pdf_page > 0)
            self.next_page_action.setEnabled(self.current_pdf_page < total - 1)
            self.page_jump_action.setText(f"{self.current_pdf_page + 1} / {total}")
            self.page_jump_action.setVisible(True)
        else:
            self.prev_page_action.setEnabled(False)
            self.next_page_action.setEnabled(False)
            self.page_jump_action.setVisible(False)

        if hasattr(self, "page_jump_btn") and _is_qt_alive(self.page_jump_btn):
            self.page_jump_btn.setVisible(total > 0)
        if hasattr(self, "page_nav_btn") and _is_qt_alive(self.page_nav_btn):
            self.page_nav_btn.setVisible(has_multi)
        if getattr(self, "page_nav_btn_action", None) is not None:
            self.page_nav_btn_action.setVisible(has_multi)
        self._sync_menubar_corner_width()
        if _is_qt_alive(self.view):
            self.view.set_page_wheel_config(self.pdf_nav_wheel_mode, has_multi)
        if hasattr(self, "thumbnail_panel") and _is_qt_alive(self.thumbnail_panel):
            if self.pdf_nav_thumbnails and has_multi:
                self.thumbnail_panel.sync_tab(self._active_doc_tab)
                if not self.thumbnail_panel.isVisible():
                    self.thumbnail_panel.show()
            else:
                self.thumbnail_panel.hide()
                if not has_multi:
                    self.thumbnail_panel.clear_panel()

        has_multi_tabs = self.doc_tabs.count() > 1
        if hasattr(self, "tab_sort_btn"):
            self.tab_sort_btn.setEnabled(has_multi_tabs)
        if hasattr(self, "tab_sort_menu_action"):
            self.tab_sort_menu_action.setEnabled(has_multi_tabs)
        if hasattr(self, "tab_sort_menu"):
            self.tab_sort_menu.setEnabled(has_multi_tabs)

        self._sync_overwrite_protect_ui()
        self.update_window_title()
    def bring_window_to_front(self):
        """最小化・背面にあるウィンドウを前面に表示する"""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        if not self.isVisible():
            self.showMaximized()
        self.raise_()
        self.activateWindow()
    def show_toast(self, text, duration_ms=2500):
        """操作をブロックせずに完了メッセージを表示する"""
        self.toast.show_message(text, duration_ms)
        self._show_status_hint(text, duration_ms)
    def show_canvas_context_menu_from_button(self):
        """タブバー右端のボタンからキャンバス右クリックと同じ操作メニューを表示する"""
        sc = self.scene
        vw = self.view
        if sc is None or vw is None or not _is_qt_alive(sc) or not _is_qt_alive(vw):
            return
        scene_pos = vw.mapToScene(vw.viewport().rect().center())
        btn = getattr(self, "canvas_menu_btn", None)
        if _is_qt_alive(btn):
            screen_pos = btn.mapToGlobal(btn.rect().bottomLeft())
        else:
            screen_pos = vw.mapToGlobal(vw.viewport().rect().center())
        sc._suppress_context_menu_until = 0.0
        sc.show_annotation_context_menu(screen_pos, target_item=None, scene_pos=scene_pos)
    def _restore_window_geometry_if_visible(self, geo):
        """保存済みウィンドウ位置・サイズが利用可能な画面内にある場合のみ復元する"""
        if not (isinstance(geo, (list, tuple)) and len(geo) == 4):
            return False
        target = QRect(int(geo[0]), int(geo[1]), int(geo[2]), int(geo[3]))
        if target.width() < 640 or target.height() < 400:
            return False
        screens = QGuiApplication.screens()
        if not screens:
            return False
        visible = any(s.availableGeometry().intersects(target) for s in screens)
        if not visible:
            return False
        self.setGeometry(target)
        return True
    def open_pdf_search(self):
        """PDF内の文字検索バー（Ctrl+F）を表示して入力欄へフォーカスする"""
        if self.current_pdf_doc is None:
            self.show_toast("PDF検索はPDFファイルを開いているときに使用できます", 2000)
            return
        self.pdf_search_bar.open_and_focus()
        if self.pdf_search_bar.edit.text().strip():
            self._on_pdf_search_query(self.pdf_search_bar.edit.text())
    def _on_tab_pdf_text_selection_changed(self, tab, has_sel, scene_rect):
        if self._is_closing or tab is not self._active_doc_tab or not hasattr(self, "pdf_sel_bar") or not _is_qt_alive(self.pdf_sel_bar):
            return
        if not has_sel or scene_rect is None or scene_rect.isEmpty() or not _is_qt_alive(tab.view):
            self.pdf_sel_bar.hide()
            if hasattr(self, "copy_action"):
                self.update_ui_state()
            return
        vp = tab.view.viewport()
        central = self.centralWidget()
        if vp is None or central is None:
            self.pdf_sel_bar.hide()
            return
        pts = [
            central.mapFromGlobal(vp.mapToGlobal(tab.view.mapFromScene(scene_rect.topLeft()))),
            central.mapFromGlobal(vp.mapToGlobal(tab.view.mapFromScene(scene_rect.bottomRight()))),
        ]
        x0 = min(p.x() for p in pts)
        y0 = min(p.y() for p in pts)
        x1 = max(p.x() for p in pts)
        y1 = max(p.y() for p in pts)
        self.pdf_sel_bar.show_near_rect(QRect(x0, y0, max(1, x1 - x0), max(1, y1 - y0)))
        if hasattr(self, "copy_action"):
            self.copy_action.setEnabled(True)

    def _apply_search_highlights_to_active_scene(self, update_menu=False):
        tab = self._active_doc_tab
        if tab is None or not _is_qt_alive(tab.scene):
            return
        matches = self._pdf_search_matches
        if not matches:
            tab.scene.set_search_highlights([])
            self.pdf_search_bar.set_match_status(-1, 0, matches=[] if update_menu else None)
            return
        active_idx = max(0, min(len(matches) - 1, self._pdf_search_index))
        self._pdf_search_index = active_idx
        self.pdf_search_bar.set_match_status(active_idx, len(matches), matches=matches if update_menu else None)

        highlights = []
        if tab.is_continuous_active and tab.continuous_page_rects:
            for idx, (p_idx, rc) in enumerate(matches):
                if 0 <= p_idx < len(tab.continuous_page_rects):
                    pr = tab.continuous_page_rects[p_idx]
                    highlights.append((rc.translated(pr.topLeft()), idx == active_idx))
        else:
            cur_p = tab.current_pdf_page
            for idx, (p_idx, rc) in enumerate(matches):
                if p_idx == cur_p:
                    highlights.append((rc, idx == active_idx))
        tab.scene.set_search_highlights(highlights)
    def _schedule_pdf_search_query(self, query):
        """入力ごとの全ページ検索で操作が重くならないよう軽量デバウンスする"""
        self._pdf_search_pending_query = query
        self._pdf_search_timer.start()
    def _flush_pdf_search_query(self):
        if self._pdf_search_timer.isActive():
            self._pdf_search_timer.stop()
        self._on_pdf_search_query(self._pdf_search_pending_query)
    def _on_pdf_search_query(self, query):
        if self._pdf_search_timer.isActive():
            self._pdf_search_timer.stop()
        self._pdf_search_pending_query = query
        tab = self._active_doc_tab
        if tab is None or tab.current_pdf_doc is None:
            self._pdf_search_matches = []
            self._pdf_search_index = -1
            if tab is not None and _is_qt_alive(tab.scene):
                tab.scene.set_search_highlights([])
            self.pdf_search_bar.set_match_status(-1, 0, matches=[])
            return
        total_p = len(tab.current_pdf_doc)
        prog = create_progress_dialog(self, "PDF検索中", "PDF内の文字を検索しています...", total_p) if (total_p >= 15 and (query or "").strip()) else None

        def _prog_cb(p_idx, tot):
            if prog is None:
                return True
            prog.setLabelText(f"PDF内を検索中... ({p_idx + 1} / {tot} ページ)")
            prog.setValue(p_idx)
            QApplication.processEvents()
            return not prog.wasCanceled()

        try:
            self._pdf_search_matches = search_pdf_matches(tab.current_pdf_doc, query, progress_cb=_prog_cb)
        finally:
            if prog is not None:
                prog.close()
        self._pdf_search_index = 0 if self._pdf_search_matches else -1
        self._apply_search_highlights_to_active_scene(update_menu=True)
        if self._pdf_search_matches:
            self._focus_pdf_search_match(0)
    def _focus_pdf_search_match(self, match_idx):
        tab = self._active_doc_tab
        if tab is None or not self._pdf_search_matches:
            return
        idx = match_idx % len(self._pdf_search_matches)
        self._pdf_search_index = idx
        p_idx, rc = self._pdf_search_matches[idx]
        if tab.is_continuous_active and tab.continuous_page_rects:
            tab.current_pdf_page = p_idx
            target = rc.translated(tab.continuous_page_rects[p_idx].topLeft())
            self._ensure_continuous_visible_pages(tab)
            tab.view.centerOn(target.center())
        else:
            if p_idx != tab.current_pdf_page:
                self.go_to_page(p_idx)
            tab.view.centerOn(rc.center())
        self._apply_search_highlights_to_active_scene()
    def _jump_pdf_search(self, delta):
        if self._pdf_search_timer.isActive():
            self._flush_pdf_search_query()
            return
        if not self._pdf_search_matches:
            return
        self._focus_pdf_search_match(self._pdf_search_index + int(delta))
    def _close_pdf_search(self):
        if self._pdf_search_timer.isActive():
            self._pdf_search_timer.stop()
        self._pdf_search_pending_query = ""
        self._pdf_search_matches = []
        self._pdf_search_index = -1
        if self.scene is not None:
            self.scene.set_search_highlights([])
        self.pdf_search_bar.hide()
        if self.view is not None:
            self.view.setFocus()
    def toggle_annotation_panel(self, checked=None):
        """右側の注釈一覧パネルの表示・非表示を切り替える"""
        show = (not self.annotation_panel.isVisible()) if checked is None else bool(checked)
        self.annotation_panel.setVisible(show)
        if hasattr(self, "annotation_panel_action"):
            self.annotation_panel_action.blockSignals(True)
            self.annotation_panel_action.setChecked(show)
            self.annotation_panel_action.blockSignals(False)
        if show:
            self.refresh_annotation_panel(force=True)
    @staticmethod
    def _summarize_scene_item(item):
        """画像・パス等のコピーを行わずに注釈種別と要約文字列だけを高速取得する"""
        if isinstance(item, ArrowItem):
            return "arrow", ""
        if isinstance(item, CurvedArrowItem):
            return "curve_arrow", ""
        if isinstance(item, DimensionItem):
            return "dimension", (item.custom_label().strip() or item.display_text())
        if isinstance(item, CustomLineItem):
            return "line", ""
        if isinstance(item, CustomRectItem):
            return "rect", ""
        if isinstance(item, CustomEllipseItem):
            return "ellipse", ""
        if isinstance(item, CustomPolygonItem):
            return "polygon", ""
        if isinstance(item, CustomPathItem):
            return "path", ""
        if isinstance(item, CustomTextItem):
            return "text", item.toPlainText().replace("\n", " ").strip()[:80]
        if isinstance(item, CalloutItem):
            return "callout", item.text().replace("\n", " ").strip()[:80]
        if isinstance(item, NumberStampItem):
            return "stamp", f"#{item.number}"
        if isinstance(item, LabelStampItem):
            return "label_stamp", str(item.label())
        if isinstance(item, CustomPixmapItem):
            return "pixmap", ""
        if isinstance(item, SpotlightItem):
            return "spotlight", ""
        if isinstance(item, MagnifierItem):
            return "magnifier", ""
        return "", ""
    @staticmethod
    def _summarize_annotation_dict(d):
        if not isinstance(d, dict):
            return ""
        t = d.get("type", "")
        if t in ("text", "callout"):
            return str(d.get("text", "")).replace("\n", " ").strip()[:80]
        if t == "stamp":
            return f"#{d.get('number', '')}"
        if t == "label_stamp":
            return str(d.get("label", ""))
        if t == "dimension":
            return str(d.get("custom_label", "")).strip() or "自動計測"
        return ""
    def refresh_annotation_panel(self, force=False):
        """アクティブタブ全ページの注釈を軽量収集し、変化があるときのみ一覧パネルを再描画する"""
        if not hasattr(self, "annotation_panel") or not _is_qt_alive(self.annotation_panel):
            return
        if not force and not self.annotation_panel.isVisible():
            return
        tab = self._active_doc_tab
        if tab is None or not _is_qt_alive(tab.scene):
            if force or self._last_annotation_panel_sig is not None:
                self._last_annotation_panel_sig = None
                self.annotation_panel.set_entries([])
            return
        entries = []
        sig = [id(tab)]
        total = tab.total_page_count()
        if tab.is_continuous_active and tab.continuous_page_rects:
            for item in tab.scene.annotation_items():
                item_type, summary = self._summarize_scene_item(item)
                if not item_type:
                    continue
                br = item.sceneBoundingRect()
                p_idx = max(0, min(total - 1, tab.scene.page_index_for_point(br.center()))) if total > 0 else 0
                entries.append({
                    "page": p_idx,
                    "type": item_type,
                    "summary": summary,
                    "item_ref": item,
                    "scene_pos": br.center(),
                })
        else:
            if total > 1:
                for p_idx in sorted(tab.pdf_page_states.keys()):
                    if p_idx == tab.current_pdf_page:
                        continue
                    for d in tab.pdf_page_states[p_idx].get("items", []):
                        entries.append({
                            "page": p_idx,
                            "type": d.get("type", ""),
                            "summary": self._summarize_annotation_dict(d),
                            "item_ref": None,
                            "scene_pos": d.get("pos"),
                        })
            cur_p = tab.current_pdf_page if total > 1 else 0
            for item in tab.scene.annotation_items():
                item_type, summary = self._summarize_scene_item(item)
                if not item_type:
                    continue
                entries.append({
                    "page": cur_p,
                    "type": item_type,
                    "summary": summary,
                    "item_ref": item,
                    "scene_pos": item.sceneBoundingRect().center(),
                })
        entries.sort(key=lambda e: int(e.get("page", 0)))
        sig.extend((e["page"], e["type"], e["summary"], id(e["item_ref"])) for e in entries)
        sig_tuple = tuple(sig)
        if not force and sig_tuple == self._last_annotation_panel_sig:
            return
        self._last_annotation_panel_sig = sig_tuple
        self.annotation_panel.set_entries(entries)
    def _on_annotation_entry_activated(self, entry):
        """注釈一覧でクリックされたページ・アイテムへジャンプして選択する"""
        tab = self._active_doc_tab
        if tab is None or not _is_qt_alive(tab.scene):
            return
        p_idx = int(entry.get("page", 0))
        if tab.total_page_count() > 1 and p_idx != tab.current_pdf_page:
            self.go_to_page(p_idx)
        item_ref = entry.get("item_ref")
        if item_ref is not None and item_ref.scene() is tab.scene:
            tab.scene.clearSelection()
            item_ref.setSelected(True)
            tab.view.centerOn(item_ref)
            return
        pos = entry.get("scene_pos")
        if pos is not None:
            tab.view.centerOn(pos)
    def _run_autosave_tick(self):
        """未保存タブがある場合のみ一時領域へ自動バックアップする（元ファイル非変更）"""
        if self._is_closing or not getattr(self, "autosave_enabled", True):
            return
        dirty_tabs = []
        active_idx = 0
        for i in range(self.doc_tabs.count()):
            tab = self._tab_map.get(self.doc_tabs.widget(i))
            if tab is None or not tab.has_any_unsaved_changes():
                continue
            if tab is self._active_doc_tab:
                active_idx = len(dirty_tabs)
            dirty_tabs.append(tab)
        if not dirty_tabs:
            clear_autosave_snapshot()
            return
        try:
            entries = []
            for tab in dirty_tabs:
                total_pages = tab.total_page_count()
                if tab.current_pdf_doc is not None and total_pages > 6:
                    # 大容量PDFで未編集の全ページを毎分描画・退避して固まるのを防止する
                    self._stash_tab_pdf_page_state(tab)
                    target_pages = sorted(tab.pdf_modified_pages)
                    if not target_pages:
                        target_pages = [max(0, min(total_pages - 1, tab.current_pdf_page))]
                    page_states = []
                    for p_idx in target_pages:
                        if (not tab.is_continuous_active) and p_idx == tab.current_pdf_page:
                            page_states.append(tab.scene.get_scene_state())
                        elif p_idx in tab.pdf_page_states:
                            page_states.append(tab.pdf_page_states[p_idx])
                    if not page_states:
                        continue
                    cur_pos = target_pages.index(tab.current_pdf_page) if tab.current_pdf_page in target_pages else 0
                    title = f"{tab.base_display_name()}（編集ページ復元）"
                else:
                    page_states = self._collect_tab_page_states(tab)
                    cur_pos = tab.current_pdf_page
                    title = tab.base_display_name()
                entries.append({
                    "title": title,
                    "filename": tab.current_filename,
                    "ext": tab.current_ext,
                    "current_page": cur_pos,
                    "page_states": page_states,
                })
            save_autosave_snapshot(entries, current_tab_index=active_idx)
        except Exception:
            pass
    def _check_autosave_recovery(self):
        """起動時に前回異常終了の自動バックアップがあれば復元確認ダイアログを表示する"""
        if self._is_closing or getattr(self, "_skip_startup_recovery_prompt", False):
            return
        if not has_autosave_snapshot():
            return
        loaded = load_autosave_snapshot()
        if not loaded:
            clear_autosave_snapshot()
            return
        restored_tabs, cur_idx, ts = loaded
        if not restored_tabs:
            clear_autosave_snapshot()
            return
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts > 0 else "前回作業時"
        reply = QMessageBox.question(
            self,
            "自動バックアップの復元",
            f"前回正常終了されなかった作業データが見つかりました。\n"
            f"保存日時: {when}（{len(restored_tabs)} タブ）\n\n"
            "作業内容を復元しますか？（「いいえ」を選ぶと破棄します）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                self._restore_workspace_tabs_data(restored_tabs, cur_idx)
                self.show_toast(f"バックアップから {len(restored_tabs)} タブを復元しました", 2600)
            except Exception as e:
                QMessageBox.warning(self, "復元エラー", f"バックアップの復元に失敗しました。\n{e}")
        clear_autosave_snapshot()
    def _restore_workspace_tabs_data(self, restored_tabs, active_index=0):
        """deserialize_workspace_tabs の結果から複数タブを安全に復元する"""
        created = []
        for entry in restored_tabs:
            tab = self._prepare_tab_for_new_document()
            self._close_tab_pdf(tab)
            tab.custom_title = entry.get("title", "") or "復元データ"
            tab.current_filename = entry.get("filename", "")
            tab.current_ext = entry.get("ext", "")
            page_states = entry.get("states") or []
            if len(page_states) > 1:
                tab.virtual_page_count = len(page_states)
                for p_i, st in enumerate(page_states):
                    tab.pdf_page_states[p_i] = st
                    tab.pdf_modified_pages.add(p_i)
                tab.current_pdf_page = max(0, min(len(page_states) - 1, int(entry.get("current_page", 0))))
                if self.pdf_nav_wheel_mode == "continuous":
                    self._enter_continuous_mode(tab)
                else:
                    tab.scene.load_state_as_clean(tab.pdf_page_states[tab.current_pdf_page], is_modified=True)
            elif page_states:
                tab.scene.load_state_as_clean(page_states[0], is_modified=True)
            tab.scene.has_unsaved_changes = True
            self._update_tab_title(tab)
            created.append(tab)
        if created:
            target = created[max(0, min(len(created) - 1, int(active_index)))]
            idx = self._tab_index_of(target)
            if idx >= 0:
                self.doc_tabs.setCurrentIndex(idx)
            self.update_ui_state()

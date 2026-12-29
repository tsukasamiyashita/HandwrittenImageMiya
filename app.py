"""HandwrittenImageMiya アプリケーション・エントリポイント

互換性のため主要定数・クラス・関数を再エクスポートし、直接実行時は単一起動制御を行ってウィンドウを起動します。
"""

import sys

from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from hmi_app.constants import (
    ALLOWED_PDF_NAV_WHEEL_MODES,
    ALLOWED_PEN_STYLES,
    APP_NAME,
    APP_VERSION,
    CLOSED_PATH_SHAPES,
    DEFAULT_FONT_FAMILY,
    LINE_OPTIONS,
    LINE_TYPES,
    MAX_RECENT_FILES,
    MAX_UNDO_MEMORY_BYTES,
    MAX_UNDO_STEPS,
    OPEN_PATH_SHAPES,
    PATH_SHAPES,
    PROJECT_FORMAT_VERSION,
    QUICK_COLORS,
    QUICK_TEXT_TEMPLATES,
    SETTINGS_FILENAME,
    SETTINGS_FORMAT_VERSION,
    SHAPE_OPTIONS,
    SHAPE_TYPES,
    SINGLE_INSTANCE_LOCK_PATH,
    SINGLE_INSTANCE_MUTEX_NAME,
    STAMP_PRESETS,
    SUPPORTED_IMAGE_EXTS,
    SUPPORTED_OPEN_EXTS,
)
from hmi_app.dialogs import (
    AboutDialog,
    CanvasFrameDialog,
    ColorSwatchButton,
    CropActionBar,
    HelpCenterDialog,
    NewCanvasDialog,
    PageThumbnailPanel,
    QuickTextDialog,
    ScreenCaptureOverlay,
    StitchImageDialog,
    ToastBanner,
    _SubmitTextEdit,
)
from hmi_app.helpers import (
    _calc_pdf_page_pixel_size,
    _get_pymupdf,
    _get_single_instance_inbox_dir,
    _is_finite_number,
    _is_qt_alive,
    _is_strict_int,
    _natural_sort_key,
    _normalize_recent_files,
    _write_json_atomic,
    app_dir,
    build_shape_path,
    create_blur_pixmap,
    create_color_icon,
    create_mosaic_pixmap,
    find_readme_path,
    get_settings_file_path,
    qimage_to_bytes,
    render_pdf_page_to_pixmap,
    resolve_app_dir,
    resource_path,
    snap_line_point,
    snap_square_point,
)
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
from hmi_app.main_window import AdvancedAnnotationApp
from hmi_app.scene import AnnotationScene
from hmi_app.serializer import (
    base64_to_pixmap,
    color_to_hex,
    deserialize_brush,
    deserialize_path,
    deserialize_pen,
    deserialize_project,
    deserialize_project_pages,
    deserialize_scene_state_dict,
    deserialize_workspace_tabs,
    hex_to_color,
    pixmap_to_base64,
    serialize_brush,
    serialize_path,
    serialize_pen,
    serialize_project,
    serialize_scene_state_dict,
    serialize_workspace_tabs,
)
from hmi_app.single_instance import (
    _collect_startup_files,
    _drain_inbox_tickets,
    _forward_to_primary_or_acquire,
    _setup_inbox_watcher,
    _SingleInstanceGuard,
    _write_inbox_ticket,
)
from hmi_app.theme import apply_light_theme
from hmi_app.view import CustomGraphicsView
from hmi_app.window_pdf_tabs import DocumentTab

__all__ = [
    "ALLOWED_PDF_NAV_WHEEL_MODES",
    "ALLOWED_PEN_STYLES",
    "APP_NAME",
    "APP_VERSION",
    "CLOSED_PATH_SHAPES",
    "DEFAULT_FONT_FAMILY",
    "LINE_OPTIONS",
    "LINE_TYPES",
    "MAX_RECENT_FILES",
    "MAX_UNDO_MEMORY_BYTES",
    "MAX_UNDO_STEPS",
    "OPEN_PATH_SHAPES",
    "PATH_SHAPES",
    "PROJECT_FORMAT_VERSION",
    "QUICK_COLORS",
    "QUICK_TEXT_TEMPLATES",
    "SETTINGS_FILENAME",
    "SETTINGS_FORMAT_VERSION",
    "SHAPE_OPTIONS",
    "SHAPE_TYPES",
    "SINGLE_INSTANCE_LOCK_PATH",
    "SINGLE_INSTANCE_MUTEX_NAME",
    "STAMP_PRESETS",
    "SUPPORTED_IMAGE_EXTS",
    "SUPPORTED_OPEN_EXTS",
    "AboutDialog",
    "AdvancedAnnotationApp",
    "AnnotationScene",
    "ArrowItem",
    "CalloutItem",
    "CanvasFrameDialog",
    "ColorSwatchButton",
    "CropActionBar",
    "CurvedArrowItem",
    "CustomEllipseItem",
    "CustomGraphicsView",
    "CustomLineItem",
    "CustomPathItem",
    "CustomPixmapItem",
    "CustomPolygonItem",
    "CustomRectItem",
    "CustomTextItem",
    "DimensionItem",
    "DocumentTab",
    "HelpCenterDialog",
    "LabelStampItem",
    "MagnifierItem",
    "MarginHandleItem",
    "NewCanvasDialog",
    "NumberStampItem",
    "PageThumbnailPanel",
    "QApplication",
    "QFileDialog",
    "QGuiApplication",
    "QInputDialog",
    "QMessageBox",
    "QuickTextDialog",
    "ScreenCaptureOverlay",
    "SpotlightItem",
    "StitchImageDialog",
    "ToastBanner",
    "_SingleInstanceGuard",
    "_SubmitTextEdit",
    "_calc_pdf_page_pixel_size",
    "_collect_startup_files",
    "_drain_inbox_tickets",
    "_forward_to_primary_or_acquire",
    "_get_pymupdf",
    "_get_single_instance_inbox_dir",
    "_is_finite_number",
    "_is_qt_alive",
    "_is_strict_int",
    "_natural_sort_key",
    "_normalize_recent_files",
    "_setup_inbox_watcher",
    "_write_inbox_ticket",
    "_write_json_atomic",
    "app_dir",
    "apply_light_theme",
    "base64_to_pixmap",
    "build_shape_path",
    "color_to_hex",
    "create_blur_pixmap",
    "create_color_icon",
    "create_mosaic_pixmap",
    "deserialize_brush",
    "deserialize_path",
    "deserialize_pen",
    "deserialize_project",
    "deserialize_project_pages",
    "deserialize_scene_state_dict",
    "deserialize_workspace_tabs",
    "find_readme_path",
    "get_settings_file_path",
    "hex_to_color",
    "pixmap_to_base64",
    "qimage_to_bytes",
    "render_pdf_page_to_pixmap",
    "resolve_app_dir",
    "resource_path",
    "serialize_brush",
    "serialize_path",
    "serialize_pen",
    "serialize_project",
    "serialize_scene_state_dict",
    "serialize_workspace_tabs",
    "snap_line_point",
    "snap_square_point",
]


if __name__ == "__main__":
    # QApplication生成前にOS排他ロックで複数ファイル同時起動の分裂・取りこぼしを完全に防止する
    startup_files = _collect_startup_files(sys.argv[1:])
    inbox_dir = _get_single_instance_inbox_dir()
    instance_guard = _SingleInstanceGuard()

    if not instance_guard.try_acquire():
        promoted = _forward_to_primary_or_acquire(instance_guard, inbox_dir, startup_files)
        if not promoted:
            sys.exit(0)

    app = QApplication(sys.argv)
    apply_light_theme(app)

    seen_tickets = set()
    window = AdvancedAnnotationApp()
    inbox_timer = _setup_inbox_watcher(inbox_dir, window, seen_tickets=seen_tickets, interval_ms=100)

    def _cleanup_instance():
        if _is_qt_alive(inbox_timer):
            inbox_timer.stop()
        instance_guard.release()

    app.aboutToQuit.connect(_cleanup_instance)
    if getattr(window, "_startup_should_maximize", True):
        window.showMaximized()
    else:
        window.show()

    # 初回起動ファイルと同時起動セカンダリのチケットをまとめて自然順ソートで開く
    if startup_files:
        window.queue_external_files(startup_files, activate=True)
    queued_files, queued_activate = _drain_inbox_tickets(inbox_dir, seen_tickets=seen_tickets)
    if queued_files or queued_activate:
        window.queue_external_files(queued_files, activate=queued_activate)

    sys.exit(app.exec())

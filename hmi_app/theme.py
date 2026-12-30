"""ライトモード固定テーマ定義"""

import atexit
import contextlib
import re
import weakref
from PyQt6.QtCore import QEvent, QLibraryInfo, QObject, QTranslator, Qt
from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QDialogButtonBox, QMessageBox
from hmi_app.constants import DEFAULT_FONT_FAMILY

UI_FONT_SCALE_PRESETS = (85, 90, 100, 110, 120, 135, 150)
UI_FONT_SCALE_MIN = 80
UI_FONT_SCALE_MAX = 150
UI_FONT_SCALE_DEFAULT = 100
_CURRENT_UI_FONT_SCALE_PCT = UI_FONT_SCALE_DEFAULT
_BASE_APP_QSS = ""
_FONT_SIZE_RE = re.compile(r"(font-size\s*:\s*)(\d+(?:\.\d+)?)(pt|px)", re.IGNORECASE)


def clamp_ui_font_scale_pct(pct):
    try:
        val = round(float(pct))
    except (TypeError, ValueError):
        return UI_FONT_SCALE_DEFAULT
    return max(UI_FONT_SCALE_MIN, min(UI_FONT_SCALE_MAX, val))


def get_ui_font_scale_pct():
    return int(_CURRENT_UI_FONT_SCALE_PCT)


def get_ui_font_scale():
    return _CURRENT_UI_FONT_SCALE_PCT / 100.0


def set_ui_font_scale_pct(pct):
    global _CURRENT_UI_FONT_SCALE_PCT
    _CURRENT_UI_FONT_SCALE_PCT = clamp_ui_font_scale_pct(pct)
    return _CURRENT_UI_FONT_SCALE_PCT


def scale_ui_pt(base_pt, pct=None):
    scale = get_ui_font_scale() if pct is None else (clamp_ui_font_scale_pct(pct) / 100.0)
    return max(5.0, round(float(base_pt) * scale, 1))


def make_scaled_ui_font(base_pt=9.0, pct=None):
    f = QFont(DEFAULT_FONT_FAMILY)
    f.setPointSizeF(scale_ui_pt(base_pt, pct=pct))
    return f


def scale_qss_fonts(qss, pct=None):
    """QSS内のfont-size値を基準倍率でスケーリングする（100%時は無変換）"""
    if not qss:
        return ""
    scale = get_ui_font_scale() if pct is None else (clamp_ui_font_scale_pct(pct) / 100.0)
    if abs(scale - 1.0) < 1e-4:
        return qss

    def _repl(match):
        prefix, num_str, unit = match.group(1), match.group(2), match.group(3)
        scaled = max(5.0, round(float(num_str) * scale, 1))
        return f"{prefix}{scaled:g}{unit}"

    return _FONT_SIZE_RE.sub(_repl, qss)


def apply_scaled_stylesheet(widget, base_qss):
    """元QSSを保持したまま現在UI文字サイズ倍率でスタイルを適用する（累積誤差なし）"""
    if widget is None:
        return
    widget.setProperty("_hmi_base_qss", base_qss or "")
    widget.setStyleSheet(scale_qss_fonts(base_qss or ""))

_STD_BTN_JA = {
    "cancel": "キャンセル",
    "close": "閉じる",
    "yes": "はい",
    "no": "いいえ",
    "yes to all": "すべてはい",
    "no to all": "すべていいえ",
    "apply": "適用",
    "reset": "リセット",
    "discard": "破棄",
    "save": "保存",
    "open": "開く",
    "help": "ヘルプ",
    "retry": "再試行",
    "ignore": "無視",
    "abort": "中止",
}


class _JapaneseButtonFilter(QObject):
    """Qt標準の英語ボタン表記（Cancel/Yes/No/Close等）を表示時に自動日本語化するイベントフィルタ"""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, (QDialogButtonBox, QMessageBox)):
            for btn in obj.buttons():
                raw = (btn.text() or "").replace("&", "").strip().lower()
                ja = _STD_BTN_JA.get(raw)
                if ja:
                    btn.setText(ja)
        return False


def localize_button_box(button_box, *, ok_text=None, cancel_text="キャンセル", close_text="閉じる"):
    """QDialogButtonBoxの標準ボタンを明示的に日本語表記へ揃える"""
    if button_box is None:
        return
    if ok_text is not None:
        b = button_box.button(QDialogButtonBox.StandardButton.Ok)
        if b is not None:
            b.setText(ok_text)
    if cancel_text is not None:
        b = button_box.button(QDialogButtonBox.StandardButton.Cancel)
        if b is not None:
            b.setText(cancel_text)
    if close_text is not None:
        b = button_box.button(QDialogButtonBox.StandardButton.Close)
        if b is not None:
            b.setText(close_text)


def apply_light_theme(app, font_scale_pct=None):
    """OSがダークモードであってもアプリ全体を常に完全なライトモードに固定する"""
    if font_scale_pct is not None:
        set_ui_font_scale_pct(font_scale_pct)
    app.setStyle("Fusion")
    app.setFont(make_scaled_ui_font(9.0))

    # Qt標準ダイアログ・メッセージボックスのボタンを日本語へ統一（PyInstaller環境でも確実動作）
    if not hasattr(app, "_hmi_jp_translator"):
        tr = QTranslator(app)
        tdir = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if tdir and tr.load("qtbase_ja", tdir):
            app.installTranslator(tr)
        app._hmi_jp_translator = tr
    if not hasattr(app, "_hmi_jp_btn_filter"):
        flt = _JapaneseButtonFilter(app)
        app.installEventFilter(flt)
        app._hmi_jp_btn_filter = flt
        app_ref = weakref.ref(app)
        flt_ref = weakref.ref(flt)

        def _cleanup_jp_filter():
            with contextlib.suppress(Exception):
                from hmi_app.helpers import _is_qt_alive
                a = app_ref()
                f = flt_ref()
                if a is not None and f is not None and _is_qt_alive(a) and _is_qt_alive(f):
                    a.removeEventFilter(f)
            with contextlib.suppress(Exception):
                from hmi_app.icons import clear_icon_cache
                clear_icon_cache()
            with contextlib.suppress(Exception):
                from hmi_app.v31_stamps import StampImportPreviewDialog
                StampImportPreviewDialog._CHECKER_TILE = None

        app.aboutToQuit.connect(_cleanup_jp_filter)
        atexit.register(_cleanup_jp_filter)

    # Qt 6.8以降ではカラースキームも明示的にLightへ固定
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme") and hasattr(Qt, "ColorScheme"):
        with contextlib.suppress(Exception):
            hints.setColorScheme(Qt.ColorScheme.Light)

    palette = QPalette()
    window_bg = QColor("#F3F5F8")
    base_bg = QColor("#FFFFFF")
    alt_bg = QColor("#EEF2F6")
    text_fg = QColor("#1B2430")
    disabled_fg = QColor("#9AA3AE")
    disabled_bg = QColor("#EBEEF2")
    highlight_bg = QColor("#005FB8")
    highlight_fg = QColor("#FFFFFF")
    button_bg = QColor("#FFFFFF")

    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.Window, window_bg)
        palette.setColor(group, QPalette.ColorRole.WindowText, text_fg)
        palette.setColor(group, QPalette.ColorRole.Base, base_bg)
        palette.setColor(group, QPalette.ColorRole.AlternateBase, alt_bg)
        palette.setColor(group, QPalette.ColorRole.ToolTipBase, QColor("#FFFFFF"))
        palette.setColor(group, QPalette.ColorRole.ToolTipText, text_fg)
        palette.setColor(group, QPalette.ColorRole.Text, text_fg)
        palette.setColor(group, QPalette.ColorRole.Button, button_bg)
        palette.setColor(group, QPalette.ColorRole.ButtonText, text_fg)
        palette.setColor(group, QPalette.ColorRole.BrightText, QColor("#CC0000"))
        palette.setColor(group, QPalette.ColorRole.Link, highlight_bg)
        palette.setColor(group, QPalette.ColorRole.Highlight, highlight_bg)
        palette.setColor(group, QPalette.ColorRole.HighlightedText, highlight_fg)
        if hasattr(QPalette.ColorRole, "PlaceholderText"):
            palette.setColor(group, QPalette.ColorRole.PlaceholderText, QColor("#8592A3"))

    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, window_bg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_fg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, disabled_bg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled_fg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, disabled_bg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_fg)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, QColor("#B8D4F0"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))

    app.setPalette(palette)

    bg_main = "#F3F5F8"
    bg_toolbar = "#FFFFFF"
    bg_view = "#CBD4DF"
    text_main = "#1B2430"
    text_muted = "#5E6B7D"
    border_toolbar = "#D4DCE5"
    selection_bg = "#005FB8"
    selection_hover = "#004E98"
    selection_pressed = "#003F7D"
    selection_text = "#FFFFFF"
    hover_bg = "#E8F1FA"
    pressed_bg = "#D6E6F7"
    combo_bg = "#FFFFFF"
    dialog_bg = "#F3F5F8"

    style = f"""
    QMainWindow {{
        background-color: {bg_main};
        color: {text_main};
    }}
    QMenuBar {{
        background-color: {bg_toolbar};
        border-bottom: 1px solid {border_toolbar};
        font-size: 8.8pt;
        color: {text_main};
        padding: 0px 3px;
    }}
    QMenuBar::item {{
        background-color: transparent;
        padding: 3px 9px;
        border-radius: 3px;
        margin: 0px 1px;
    }}
    QMenuBar::item:selected {{
        background-color: {hover_bg};
        color: {selection_bg};
    }}
    QMenuBar::item:pressed {{
        background-color: {selection_bg};
        color: {selection_text};
    }}
    QMenu {{
        background-color: {bg_toolbar};
        color: {text_main};
        border: 1px solid #C6D1DE;
        border-radius: 6px;
        font-size: 9.5pt;
        padding: 5px 4px;
    }}
    QMenu::item {{
        padding: 6px 26px 6px 20px;
        border-radius: 4px;
        margin: 1px 2px;
    }}
    QMenu::item:selected {{
        background-color: {selection_bg};
        color: {selection_text};
    }}
    QMenu::item:disabled {{
        color: #A0A8B3;
        background-color: transparent;
    }}
    QMenu::separator {{
        height: 1px;
        background: #E4E9EF;
        margin: 4px 8px;
    }}
    QToolBar {{
        background-color: {bg_toolbar};
        border-bottom: 1px solid {border_toolbar};
        spacing: 1px;
        padding: 1px 4px;
    }}
    QToolBar::separator {{
        width: 1px;
        background-color: #DCE3EC;
        margin: 3px 3px;
    }}
    QToolButton {{
        color: {text_main};
        font-size: 8.5pt;
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 1px 4px;
        min-height: 18px;
        background-color: transparent;
    }}
    QToolButton:hover {{
        background-color: {hover_bg};
        border: 1px solid #B5CCE5;
    }}
    QToolButton:pressed {{
        background-color: {pressed_bg};
        border: 1px solid #96BCE3;
    }}
    QToolButton:checked {{
        background-color: {selection_bg};
        border: 1px solid {selection_bg};
        color: {selection_text};
        font-weight: bold;
    }}
    QToolButton:checked:hover {{
        background-color: {selection_hover};
        border: 1px solid {selection_hover};
    }}
    QToolButton:disabled {{
        color: #A6B0BC;
        background-color: transparent;
        border: 1px solid transparent;
    }}
    QComboBox {{
        border: 1px solid {border_toolbar};
        border-radius: 4px;
        padding: 1px 5px;
        background-color: {combo_bg};
        color: {text_main};
        font-size: 8.5pt;
        min-height: 18px;
        min-width: 48px;
    }}
    QComboBox:hover {{
        border: 1px solid #8FB5DE;
        background-color: #FAFCFF;
    }}
    QComboBox:focus {{
        border: 1px solid {selection_bg};
    }}
    QComboBox QAbstractItemView {{
        background-color: {combo_bg};
        color: {text_main};
        selection-background-color: {selection_bg};
        selection-color: {selection_text};
        border: 1px solid #C6D1DE;
        border-radius: 4px;
        padding: 2px;
        outline: none;
    }}
    QToolBar QLabel {{
        color: #344356;
        font-weight: bold;
        padding-left: 2px;
        padding-right: 1px;
        font-size: 8.5pt;
    }}
    QGraphicsView {{
        background-color: {bg_view};
        border: none;
    }}
    QStatusBar {{
        background-color: {bg_toolbar};
        color: {text_main};
        border-top: 1px solid {border_toolbar};
        font-size: 8.2pt;
    }}
    QStatusBar::item {{
        border: none;
    }}
    QStatusBar QLabel {{
        color: {text_muted};
        padding: 1px 6px;
        font-size: 8.2pt;
    }}
    QDialog, QMessageBox, QInputDialog {{
        background-color: {dialog_bg};
        color: {text_main};
    }}
    QDialog QLabel, QMessageBox QLabel, QInputDialog QLabel {{
        color: {text_main};
        font-size: 9.5pt;
        font-weight: normal;
    }}
    QGroupBox {{
        background-color: {combo_bg};
        border: 1px solid {border_toolbar};
        border-radius: 6px;
        margin-top: 10px;
        padding: 12px 10px 10px 10px;
        font-size: 9.5pt;
        font-weight: bold;
        color: #163B65;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 10px;
        padding: 0 5px;
        background-color: {dialog_bg};
        border-radius: 3px;
    }}
    QLineEdit, QTextEdit, QTextBrowser {{
        background-color: {combo_bg};
        color: {text_main};
        border: 1px solid {border_toolbar};
        border-radius: 5px;
        padding: 4px 7px;
        selection-background-color: {selection_bg};
        selection-color: {selection_text};
    }}
    QLineEdit:hover, QTextEdit:hover {{
        border: 1px solid #9EBAD9;
    }}
    QLineEdit:focus, QTextEdit:focus {{
        border: 1px solid {selection_bg};
    }}
    QPushButton {{
        background-color: {combo_bg};
        color: {text_main};
        border: 1px solid #C8D2DE;
        border-radius: 5px;
        padding: 6px 16px;
        min-width: 68px;
        font-size: 9.5pt;
    }}
    QPushButton:hover {{
        background-color: {hover_bg};
        color: {selection_bg};
        border: 1px solid #8FB5DE;
    }}
    QPushButton:pressed {{
        background-color: {pressed_bg};
        border: 1px solid {selection_bg};
    }}
    QPushButton:default {{
        background-color: {selection_bg};
        color: {selection_text};
        border: 1px solid {selection_bg};
        font-weight: bold;
    }}
    QPushButton:default:hover {{
        background-color: {selection_hover};
        border: 1px solid {selection_hover};
    }}
    QPushButton:default:pressed {{
        background-color: {selection_pressed};
        border: 1px solid {selection_pressed};
    }}
    QPushButton:disabled {{
        background-color: #EBEEF2;
        color: #9AA3AE;
        border: 1px solid #DCE1E8;
    }}
    QToolTip {{
        background-color: #FFFFFF;
        color: {text_main};
        border: 1px solid #BFCBD9;
        border-radius: 5px;
        padding: 5px 8px;
        font-size: 9pt;
    }}
    QTabWidget::pane {{
        border: 1px solid {border_toolbar};
        background-color: {combo_bg};
        border-radius: 4px;
        top: -1px;
    }}
    QTabBar {{
        background-color: #EDF1F6;
    }}
    QTabBar::tab {{
        background-color: #E5EBF2;
        color: #485668;
        border: 1px solid {border_toolbar};
        border-bottom: none;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        padding: 6px 13px;
        margin-right: 2px;
        margin-top: 2px;
        font-size: 9pt;
    }}
    QTabBar::tab:hover {{
        background-color: #EEF4FB;
        color: {text_main};
    }}
    QTabBar::tab:selected {{
        background-color: {combo_bg};
        color: {selection_bg};
        font-weight: bold;
        border-top: 2px solid {selection_bg};
        border-bottom: 1px solid {combo_bg};
        margin-top: 0px;
        padding-top: 7px;
    }}
    QTabWidget#docTabs > QTabBar::tab {{
        padding: 3px 10px;
        margin-right: 2px;
        margin-top: 1px;
        font-size: 8.5pt;
        border-top-left-radius: 5px;
        border-top-right-radius: 5px;
    }}
    QTabWidget#docTabs > QTabBar::tab:selected {{
        padding-top: 4px;
        margin-top: 0px;
    }}
    QCheckBox, QRadioButton {{
        color: {text_main};
        font-size: 9.5pt;
        spacing: 6px;
    }}
    QCheckBox:disabled, QRadioButton:disabled {{
        color: #9AA3AE;
    }}
    QScrollBar:vertical {{
        background: #EEF1F5;
        width: 11px;
        margin: 0px;
    }}
    QScrollBar::handle:vertical {{
        background: #BEC7D2;
        min-height: 28px;
        border-radius: 4px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #92A0B2;
    }}
    QScrollBar::handle:vertical:pressed {{
        background: #6F8299;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: #EEF1F5;
        height: 11px;
        margin: 0px;
    }}
    QScrollBar::handle:horizontal {{
        background: #BEC7D2;
        min-width: 28px;
        border-radius: 4px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: #92A0B2;
    }}
    QScrollBar::handle:horizontal:pressed {{
        background: #6F8299;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}
    """
    global _BASE_APP_QSS
    _BASE_APP_QSS = style
    app.setStyleSheet(scale_qss_fonts(style))


def apply_ui_font_scale_to_app(app, font_scale_pct):
    """パレットや翻訳器を再生成せず、グローバルフォントとキャッシュ済みQSSのみ高速に倍率更新する"""
    pct = set_ui_font_scale_pct(font_scale_pct)
    if not _BASE_APP_QSS:
        apply_light_theme(app, font_scale_pct=pct)
        return pct
    app.setFont(make_scaled_ui_font(9.0, pct=pct))
    app.setStyleSheet(scale_qss_fonts(_BASE_APP_QSS, pct=pct))
    return pct

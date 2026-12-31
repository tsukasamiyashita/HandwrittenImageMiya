"""アプリ設定(JSON)の検証・読込・手動保存・UI同期機能"""

import json
import os
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QMessageBox
from hmi_app.constants import ALLOWED_PDF_NAV_WHEEL_MODES, ALLOWED_PEN_STYLES, APP_NAME, APP_VERSION, DEFAULT_FONT_FAMILY, LINE_TYPES, SETTINGS_FORMAT_VERSION, SHAPE_TYPES, STAMP_PRESETS
from hmi_app.helpers import _is_finite_number, _is_qt_alive, _is_strict_int, _normalize_recent_files, _write_json_atomic, get_settings_file_path
from hmi_app.icons import get_svg_icon
from hmi_app.serializer import color_to_hex, hex_to_color
from hmi_app.theme import UI_FONT_SCALE_MAX, UI_FONT_SCALE_MIN, apply_scaled_stylesheet, get_ui_font_scale_pct
from hmi_app.v31_stamps import sanitize_saved_stamps
from hmi_app.v31_styles import DEFAULT_MY_STYLES, sanitize_my_styles


class SettingsMixin:
    """アプリ設定(JSON)の検証・読込・手動保存・UI同期機能"""

    def _default_app_settings_dict(self):
        """アプリ既定の設定辞書を返す（JSON設定ファイルの単一スキーマ）"""
        solid_val = Qt.PenStyle.SolidLine.value if hasattr(Qt.PenStyle.SolidLine, "value") else int(Qt.PenStyle.SolidLine)
        return {
            "app_name": APP_NAME,
            "version": APP_VERSION,
            "settings_format_version": SETTINGS_FORMAT_VERSION,
            "show_quick_hint_bar": True,
            "ui_font_scale_pct": 100,
            "show_grid": False,
            "show_snap_guides": True,
            "autosave_enabled": True,
            "window_geometry": None,
            "window_maximized": True,
            "pdf_nav_wheel_mode": "continuous",
            "pdf_nav_thumbnails": False,
            "pdf_nav_page_keys": True,
            "pdf_overwrite_protected": True,
            "image_overwrite_protected": False,
            "hwi_overwrite_protected": False,
            "pen_color": color_to_hex(QColor(Qt.GlobalColor.red)),
            "text_color": color_to_hex(QColor(Qt.GlobalColor.red)),
            "brush_color": color_to_hex(QColor(Qt.GlobalColor.white)),
            "fill_mode": 0,
            "pen_width": 5.0,
            "pen_style": int(solid_val),
            "line_type": "line",
            "shape_type": "rect",
            "font_family": DEFAULT_FONT_FAMILY,
            "font_size": 24.0,
            "font_bold": False,
            "font_italic": False,
            "label_stamp": list(STAMP_PRESETS[0]),
            "recent_files": [],
            "recent_colors": [],
            "favorite_colors": [],
            "eyedropper_colors": [],
            "my_styles": [dict(s) for s in DEFAULT_MY_STYLES],
            "saved_stamps": [],
            "ocr_custom_dict": [],
        }

    @staticmethod
    def _normalize_color_hex_list(raw_list, max_count=12):
        if not isinstance(raw_list, list):
            return []
        out = []
        seen = set()
        for item in raw_list:
            if not isinstance(item, str):
                continue
            col = hex_to_color(item)
            if not col.isValid():
                continue
            hx = color_to_hex(col)
            norm = hx.upper()
            if norm not in seen:
                seen.add(norm)
                out.append(hx)
            if len(out) >= max_count:
                break
        return out
    def _sanitize_settings_dict(self, raw_data):
        """読み込んだJSON辞書を厳格に型・範囲検証し、安全な設定値のみを抽出する"""
        if not isinstance(raw_data, dict):
            return None
        # 別アプリの設定ファイルを誤読しないよう識別子をチェック
        saved_app = raw_data.get("app_name")
        if saved_app is not None and saved_app != APP_NAME:
            return None

        cleaned = {}
        for bool_key in (
            "show_quick_hint_bar",
            "show_grid",
            "show_snap_guides",
            "autosave_enabled",
            "window_maximized",
            "pdf_nav_thumbnails",
            "pdf_nav_page_keys",
            "pdf_overwrite_protected",
            "image_overwrite_protected",
            "hwi_overwrite_protected",
            "font_bold",
            "font_italic",
        ):
            if isinstance(raw_data.get(bool_key), bool):
                cleaned[bool_key] = raw_data[bool_key]

        wg = raw_data.get("window_geometry")
        if (
            isinstance(wg, (list, tuple))
            and len(wg) == 4
            and all(_is_strict_int(v) for v in wg)
            and 640 <= wg[2] <= 10000
            and 400 <= wg[3] <= 8000
        ):
            cleaned["window_geometry"] = [int(v) for v in wg]

        if "my_styles" in raw_data:
            cleaned["my_styles"] = sanitize_my_styles(raw_data.get("my_styles"))
        if "saved_stamps" in raw_data:
            cleaned["saved_stamps"] = sanitize_saved_stamps(raw_data.get("saved_stamps"))
        if "ocr_custom_dict" in raw_data:
            from hmi_app.v34_ocr import sanitize_ocr_custom_dict
            cleaned["ocr_custom_dict"] = sanitize_ocr_custom_dict(raw_data.get("ocr_custom_dict"))

        wheel_mode = raw_data.get("pdf_nav_wheel_mode")
        if wheel_mode in ALLOWED_PDF_NAV_WHEEL_MODES:
            cleaned["pdf_nav_wheel_mode"] = wheel_mode

        for color_key in ("pen_color", "text_color", "brush_color"):
            val = raw_data.get(color_key)
            if isinstance(val, str):
                col = hex_to_color(val)
                if col.isValid():
                    cleaned[color_key] = color_to_hex(col)

        for list_key in ("recent_colors", "favorite_colors", "eyedropper_colors"):
            if isinstance(raw_data.get(list_key), list):
                cleaned[list_key] = self._normalize_color_hex_list(raw_data[list_key])

        fill_mode = raw_data.get("fill_mode")
        if _is_strict_int(fill_mode) and fill_mode in (0, 1, 2):
            cleaned["fill_mode"] = fill_mode

        ui_scale = raw_data.get("ui_font_scale_pct")
        if _is_strict_int(ui_scale) and UI_FONT_SCALE_MIN <= ui_scale <= UI_FONT_SCALE_MAX:
            cleaned["ui_font_scale_pct"] = int(ui_scale)

        pen_w = raw_data.get("pen_width")
        if _is_finite_number(pen_w) and 0.1 <= float(pen_w) <= 200.0:
            cleaned["pen_width"] = float(pen_w)

        pen_style = raw_data.get("pen_style")
        if _is_strict_int(pen_style):
            try:
                parsed_style = Qt.PenStyle(pen_style)
                if parsed_style in ALLOWED_PEN_STYLES:
                    cleaned["pen_style"] = int(parsed_style.value if hasattr(parsed_style, "value") else int(parsed_style))
            except Exception:
                pass

        line_type = raw_data.get("line_type")
        if line_type in LINE_TYPES:
            cleaned["line_type"] = line_type

        shape_type = raw_data.get("shape_type")
        if shape_type in SHAPE_TYPES:
            cleaned["shape_type"] = shape_type

        font_family = raw_data.get("font_family")
        if isinstance(font_family, str) and font_family.strip():
            cleaned["font_family"] = font_family

        font_size = raw_data.get("font_size")
        if _is_finite_number(font_size) and 1.0 <= float(font_size) <= 500.0:
            cleaned["font_size"] = float(font_size)

        lstamp = raw_data.get("label_stamp")
        if (
            isinstance(lstamp, (list, tuple))
            and len(lstamp) == 3
            and all(isinstance(x, str) for x in lstamp)
            and lstamp[0].strip()
            and QColor(lstamp[1]).isValid()
            and QColor(lstamp[2]).isValid()
        ):
            cleaned["label_stamp"] = [lstamp[0], lstamp[1], lstamp[2]]

        if "recent_files" in raw_data:
            cleaned["recent_files"] = _normalize_recent_files(raw_data.get("recent_files"))

        return cleaned
    def _read_settings_file(self, file_path=None):
        """アプリと同じ場所の専用JSON設定ファイルが存在すれば読み込んで検証済み辞書を返す"""
        target = os.path.abspath(file_path) if file_path else get_settings_file_path()
        if not os.path.exists(target):
            return None
        try:
            with open(target, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return None
        return self._sanitize_settings_dict(data)
    def _apply_scene_settings(self, sc, settings_data):
        """検証済み設定辞書をシーンの描画初期値・グリッド設定へ反映する"""
        if sc is None or not isinstance(settings_data, dict):
            return
        if isinstance(settings_data.get("show_grid"), bool):
            sc.show_grid = settings_data["show_grid"]
        if isinstance(settings_data.get("show_snap_guides"), bool):
            sc.show_snap_guides = settings_data["show_snap_guides"]

        for key, attr in (
            ("pen_color", "current_pen_color"),
            ("text_color", "current_text_color"),
            ("brush_color", "current_brush_color"),
        ):
            val = settings_data.get(key)
            if isinstance(val, str):
                col = hex_to_color(val)
                if col.isValid():
                    setattr(sc, attr, col)

        fill_mode = settings_data.get("fill_mode")
        if _is_strict_int(fill_mode) and fill_mode in (0, 1, 2):
            sc.current_fill_mode = fill_mode

        pen_w = settings_data.get("pen_width")
        if _is_finite_number(pen_w) and 0.1 <= float(pen_w) <= 200.0:
            sc.pen_width = float(pen_w)

        pen_style = settings_data.get("pen_style")
        if _is_strict_int(pen_style):
            try:
                parsed_style = Qt.PenStyle(pen_style)
                if parsed_style in ALLOWED_PEN_STYLES:
                    sc.current_pen_style = parsed_style
            except Exception:
                pass

        line_type = settings_data.get("line_type")
        if line_type in LINE_TYPES:
            sc.current_line_type = line_type
        shape_type = settings_data.get("shape_type")
        if shape_type in SHAPE_TYPES:
            sc.current_shape_type = shape_type

        font_family = settings_data.get("font_family")
        if isinstance(font_family, str) and font_family.strip():
            sc.current_font_family = font_family
        font_size = settings_data.get("font_size")
        if _is_finite_number(font_size) and 1.0 <= float(font_size) <= 500.0:
            sc.current_font_size = float(font_size)
        if isinstance(settings_data.get("font_bold"), bool):
            sc.current_font_bold = settings_data["font_bold"]
        if isinstance(settings_data.get("font_italic"), bool):
            sc.current_font_italic = settings_data["font_italic"]

        lstamp = settings_data.get("label_stamp")
        if (
            isinstance(lstamp, (list, tuple))
            and len(lstamp) == 3
            and all(isinstance(x, str) for x in lstamp)
            and lstamp[0].strip()
            and QColor(lstamp[1]).isValid()
            and QColor(lstamp[2]).isValid()
        ):
            sc.current_label_stamp = (lstamp[0], lstamp[1], lstamp[2])
    def _write_app_settings_file(self, data, file_path=None, notify=True):
        """設定辞書をアプリと同じ場所の専用JSONファイルへアトミックに保存する"""
        target = os.path.abspath(file_path) if file_path else get_settings_file_path()
        payload = self._default_app_settings_dict()
        if isinstance(data, dict):
            payload.update(data)
        payload["app_name"] = APP_NAME
        payload["version"] = APP_VERSION
        payload["settings_format_version"] = SETTINGS_FORMAT_VERSION
        payload["recent_files"] = _normalize_recent_files(payload.get("recent_files", []))

        try:
            _write_json_atomic(target, payload, indent=2)

            if file_path is None:
                self._settings_dirty = False
                self._update_save_settings_button_ui()
            if notify:
                self.show_toast(f"設定を保存しました: {os.path.basename(target)}", 2500)
            return True
        except Exception as e:
            if notify:
                QMessageBox.warning(
                    self,
                    "設定保存エラー",
                    f"設定ファイルを保存できませんでした。\n保存先: {target}\n{e}",
                )
            return False
    def _update_save_settings_button_ui(self):
        """未保存の設定変更があるかどうかに応じて設定保存ボタン・メニューの表示を同期更新する"""
        base_tip = f"現在の表示・移動方法・上書き保護初期設定・履歴・描画初期設定をアプリと同じ場所へ保存します\n{get_settings_file_path()}"
        if self._settings_dirty:
            btn_text = "設定保存 ●"
            act_text = "設定を保存 ●"
            btn_icon = get_svg_icon("settings", color="#005FB8", active_color="#005FB8", size=13)
            tip = f"{base_tip}\n（未保存の設定変更があります）"
            style = (
                "QToolButton { background-color: #EBF4FC; border: 1px solid #005FB8; "
                "border-radius: 3px; color: #005FB8; font-size: 8pt; font-weight: bold; "
                "padding: 0px 6px; min-height: 15px; }"
                "QToolButton:hover { background-color: #DCEBFA; border-color: #004A94; color: #004A94; }"
            )
        else:
            btn_text = "設定保存"
            act_text = "設定を保存"
            btn_icon = get_svg_icon("settings", color="#163B65", active_color="#163B65", size=13)
            tip = base_tip
            style = (
                "QToolButton { background-color: #FFFFFF; border: 1px solid #C8D0DA; "
                "border-radius: 3px; color: #163B65; font-size: 8pt; padding: 0px 6px; min-height: 15px; }"
                "QToolButton:hover { background-color: #E3EEF9; border-color: #005FB8; color: #005FB8; }"
            )

        for attr in ("toolbar_save_settings_btn", "status_save_settings_btn"):
            btn = getattr(self, attr, None)
            if _is_qt_alive(btn):
                btn.setText(btn_text)
                btn.setIcon(btn_icon)
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                btn.setToolTip(tip)
                apply_scaled_stylesheet(btn, style)

        act = getattr(self, "save_settings_action", None)
        if _is_qt_alive(act):
            act.setText(act_text)
            act.setIcon(btn_icon)
            act.setToolTip(tip)
        if hasattr(self, "_sync_menubar_corner_width"):
            self._sync_menubar_corner_width()
    def _update_app_settings(self, updates):
        """メモリ上の設定のみ更新し、実際のファイル保存は保存ボタン押下時のみ行う"""
        if not hasattr(self, "_app_settings") or not isinstance(self._app_settings, dict):
            self._app_settings = self._default_app_settings_dict()
        self._app_settings.update(updates)
        if not self._is_loading_settings:
            self._settings_dirty = True
            self._update_save_settings_button_ui()
    def _apply_quick_hint_bar_ui(self, visible):
        visible = bool(visible)
        self.quick_hint_bar.setVisible(visible)
        if hasattr(self, "hint_bar_action"):
            self.hint_bar_action.blockSignals(True)
            self.hint_bar_action.setChecked(visible)
            self.hint_bar_action.blockSignals(False)
    def toggle_quick_hint_bar(self, checked):
        visible = bool(checked)
        self._apply_quick_hint_bar_ui(visible)
        self._update_app_settings({"show_quick_hint_bar": visible})
    def _collect_app_settings_dict(self):
        """現在の表示・PDF移動・履歴・描画設定を保存用辞書へまとめる"""
        base = self._default_app_settings_dict()
        if hasattr(self, "_app_settings") and isinstance(self._app_settings, dict):
            base.update(self._app_settings)
        base.update({
            "app_name": APP_NAME,
            "version": APP_VERSION,
            "settings_format_version": SETTINGS_FORMAT_VERSION,
            "show_quick_hint_bar": bool(self.quick_hint_bar.isVisible()),
            "ui_font_scale_pct": int(get_ui_font_scale_pct()),
            "pdf_nav_wheel_mode": self.pdf_nav_wheel_mode,
            "pdf_nav_thumbnails": bool(self.pdf_nav_thumbnails),
            "pdf_nav_page_keys": bool(self.pdf_nav_page_keys),
            "pdf_overwrite_protected": bool(self.pdf_overwrite_protected),
            "image_overwrite_protected": bool(self.image_overwrite_protected),
            "hwi_overwrite_protected": bool(self.hwi_overwrite_protected),
            "recent_files": _normalize_recent_files(self.recent_files),
            "recent_colors": self._normalize_color_hex_list(getattr(self, "recent_colors", [])),
            "favorite_colors": self._normalize_color_hex_list(getattr(self, "favorite_colors", [])),
            "eyedropper_colors": self._normalize_color_hex_list(getattr(self, "eyedropper_colors", [])),
            "my_styles": sanitize_my_styles(getattr(self, "my_styles", None)),
            "saved_stamps": sanitize_saved_stamps(getattr(self, "saved_stamps", [])),
            "ocr_custom_dict": list((getattr(self, "_app_settings", None) or {}).get("ocr_custom_dict") or []),
            "show_snap_guides": bool(self.scene.show_snap_guides) if self.scene is not None else True,
            "autosave_enabled": bool(getattr(self, "autosave_enabled", True)),
            "window_maximized": bool(self.isMaximized()),
            "window_geometry": [
                int(self.normalGeometry().x()),
                int(self.normalGeometry().y()),
                int(max(640, self.normalGeometry().width())),
                int(max(400, self.normalGeometry().height())),
            ],
        })
        sc = self.scene
        if sc is not None:
            style_val = sc.current_pen_style.value if hasattr(sc.current_pen_style, "value") else int(sc.current_pen_style)
            if sc.current_pen_style not in ALLOWED_PEN_STYLES:
                style_val = Qt.PenStyle.SolidLine.value if hasattr(Qt.PenStyle.SolidLine, "value") else int(Qt.PenStyle.SolidLine)
            pen_w = float(sc.pen_width) if _is_finite_number(sc.pen_width) else 5.0
            pen_w = max(0.1, min(200.0, pen_w))
            font_sz = float(sc.current_font_size) if _is_finite_number(sc.current_font_size) else 24.0
            font_sz = max(1.0, min(500.0, font_sz))
            base.update({
                "show_grid": bool(sc.show_grid),
                "pen_color": color_to_hex(sc.current_pen_color),
                "text_color": color_to_hex(sc.current_text_color),
                "brush_color": color_to_hex(sc.current_brush_color),
                "fill_mode": int(sc.current_fill_mode) if sc.current_fill_mode in (0, 1, 2) else 0,
                "pen_width": pen_w,
                "pen_style": int(style_val),
                "line_type": sc.current_line_type if sc.current_line_type in LINE_TYPES else "line",
                "shape_type": sc.current_shape_type if sc.current_shape_type in SHAPE_TYPES else "rect",
                "font_family": sc.current_font_family if isinstance(sc.current_font_family, str) and sc.current_font_family.strip() else DEFAULT_FONT_FAMILY,
                "font_size": font_sz,
                "font_bold": bool(sc.current_font_bold),
                "font_italic": bool(sc.current_font_italic),
                "label_stamp": list(sc.current_label_stamp),
            })
        return base
    def save_app_settings(self, file_path=None, notify=True):
        """現在の全設定をアプリと同じ場所の専用JSONファイルへ安全に保存する"""
        data = self._collect_app_settings_dict()
        ok = self._write_app_settings_file(data, file_path=file_path, notify=notify)
        if ok and file_path is None:
            self._app_settings = dict(data)
        return ok
    def _load_and_apply_settings_file(self, file_path=None):
        """アプリと同じ場所の専用JSON設定ファイルが存在すれば読み込んでUIへ反映する"""
        data = self._read_settings_file(file_path=file_path)
        if data is None:
            return False

        prev_loading = self._is_loading_settings
        self._is_loading_settings = True
        try:
            self._app_settings.update(data)
            if "recent_files" in data:
                self.recent_files = _normalize_recent_files(data["recent_files"])
                self._rebuild_recent_menu()
            if "recent_colors" in data:
                self.recent_colors = self._normalize_color_hex_list(data["recent_colors"])
            if "favorite_colors" in data:
                self.favorite_colors = self._normalize_color_hex_list(data["favorite_colors"])
            if "eyedropper_colors" in data:
                self.eyedropper_colors = self._normalize_color_hex_list(data["eyedropper_colors"])
            if "my_styles" in data:
                self.my_styles = sanitize_my_styles(data["my_styles"])
            if "saved_stamps" in data:
                self.saved_stamps = sanitize_saved_stamps(data["saved_stamps"])
            if isinstance(data.get("autosave_enabled"), bool):
                self.autosave_enabled = data["autosave_enabled"]
                if hasattr(self, "autosave_action"):
                    self.autosave_action.blockSignals(True)
                    self.autosave_action.setChecked(self.autosave_enabled)
                    self.autosave_action.blockSignals(False)
            if isinstance(data.get("show_snap_guides"), bool) and hasattr(self, "snap_guides_action"):
                self.snap_guides_action.blockSignals(True)
                self.snap_guides_action.setChecked(data["show_snap_guides"])
                self.snap_guides_action.blockSignals(False)
            if isinstance(data.get("show_quick_hint_bar"), bool):
                self._apply_quick_hint_bar_ui(data["show_quick_hint_bar"])
            if _is_strict_int(data.get("ui_font_scale_pct")) and hasattr(self, "apply_ui_font_scale_pct"):
                self.apply_ui_font_scale_pct(data["ui_font_scale_pct"], mark_dirty=False)

            wheel_mode = data.get("pdf_nav_wheel_mode")
            if wheel_mode in ALLOWED_PDF_NAV_WHEEL_MODES:
                self.pdf_nav_wheel_mode = wheel_mode
                if hasattr(self, "page_wheel_actions"):
                    for m, act in self.page_wheel_actions.items():
                        act.blockSignals(True)
                        act.setChecked(m == wheel_mode)
                        act.blockSignals(False)
            if isinstance(data.get("pdf_nav_thumbnails"), bool):
                self.pdf_nav_thumbnails = data["pdf_nav_thumbnails"]
                if hasattr(self, "pdf_thumbnails_action"):
                    self.pdf_thumbnails_action.blockSignals(True)
                    self.pdf_thumbnails_action.setChecked(self.pdf_nav_thumbnails)
                    self.pdf_thumbnails_action.blockSignals(False)
            if isinstance(data.get("pdf_nav_page_keys"), bool):
                self.pdf_nav_page_keys = data["pdf_nav_page_keys"]
                if hasattr(self, "pdf_page_keys_action"):
                    self.pdf_page_keys_action.blockSignals(True)
                    self.pdf_page_keys_action.setChecked(self.pdf_nav_page_keys)
                    self.pdf_page_keys_action.blockSignals(False)
            for key, attr, act_attr in (
                ("pdf_overwrite_protected", "pdf_overwrite_protected", "pdf_overwrite_default_action"),
                ("image_overwrite_protected", "image_overwrite_protected", "image_overwrite_default_action"),
                ("hwi_overwrite_protected", "hwi_overwrite_protected", "hwi_overwrite_default_action"),
            ):
                if isinstance(data.get(key), bool):
                    setattr(self, attr, data[key])
                    act = getattr(self, act_attr, None)
                    if act is not None:
                        act.blockSignals(True)
                        try:
                            act.setChecked(data[key])
                        finally:
                            act.blockSignals(False)

            self._apply_scene_settings(self.scene, data)
            if hasattr(self, "grid_action") and self.scene is not None:
                self.grid_action.blockSignals(True)
                self.grid_action.setChecked(self.scene.show_grid)
                self.grid_action.blockSignals(False)
            self._sync_toolbar_from_active_scene()
            self.update_ui_state()
        finally:
            self._is_loading_settings = prev_loading
        return True

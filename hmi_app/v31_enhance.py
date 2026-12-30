"""書類見やすく補正（明るさ・コントラスト・シャープ・白黒・傾き微調整）＆寸法縮尺ダイアログ"""

from PyQt6.QtCore import QRectF, QTimer, Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
)
from hmi_app.icons import get_svg_icon
from hmi_app.image_io import pil_image_to_qimage, qimage_to_pil_image
from hmi_app.theme import localize_button_box


def _remove_uneven_lighting_pil(pil):
    """numpyとPillowで照明ムラ・影を推定して紙面を均一な明るさへ補正する"""
    import numpy as np
    from PIL import Image, ImageFilter

    has_alpha = pil.mode == "RGBA"
    alpha_ch = pil.getchannel("A") if has_alpha else None
    rgb_pil = pil.convert("RGB")
    w, h = rgb_pil.size
    if min(h, w) < 24:
        return pil

    gray_pil = rgb_pil.convert("L")
    scale = min(1.0, 200.0 / float(max(h, w)))
    sw = max(8, int(round(w * scale)))
    sh = max(8, int(round(h * scale)))
    bg_small = gray_pil.resize((sw, sh), Image.Resampling.BILINEAR)
    bg_small = bg_small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(radius=6.0))
    bg_full = bg_small.resize((w, h), Image.Resampling.BILINEAR)

    rgb_arr = np.asarray(rgb_pil, dtype=np.float32)
    bg_arr = np.maximum(np.asarray(bg_full, dtype=np.float32), 48.0)
    norm = np.clip(rgb_arr * (252.0 / bg_arr[..., None]), 0.0, 255.0).astype(np.uint8)
    out = Image.fromarray(norm, mode="RGB")
    if has_alpha and alpha_ch is not None:
        out.putalpha(alpha_ch)
    return out


def estimate_document_skew_deg(qimage, max_angle=12.0):
    """numpy投影プロファイル（行ごとの分散最大化）で書類の傾き角度を自動推定する"""
    if qimage is None or qimage.isNull():
        return 0.0
    import numpy as np
    from PIL import Image
    from hmi_app.image_io import qimage_to_pil_image

    pil = qimage_to_pil_image(qimage)
    if pil is None:
        return 0.0
    gray = pil.convert("L")
    w, h = gray.size
    if min(w, h) < 40:
        return 0.0
    scale = min(1.0, 320.0 / float(max(w, h)))
    gray = gray.resize((max(24, int(round(w * scale))), max(24, int(round(h * scale)))), Image.Resampling.BILINEAR)
    arr = np.asarray(gray, dtype=np.float32)
    lo = float(np.percentile(arr, 1))
    hi = float(np.percentile(arr, 95))
    if hi - lo < 18.0:
        return 0.0
    thr = lo + (hi - lo) * 0.55
    ink = (arr < thr).astype(np.uint8) * 255
    if float(np.mean(ink)) < 0.25:
        return 0.0
    ink_pil = Image.fromarray(ink, mode="L")

    def _score(deg):
        rot = ink_pil.rotate(float(deg), resample=Image.Resampling.NEAREST, expand=False, fillcolor=0)
        row_sums = np.asarray(rot, dtype=np.float32).sum(axis=1)
        return float(np.var(row_sums))

    base_score = _score(0.0)
    best_deg = 0.0
    best_score = base_score

    coarse = -float(max_angle)
    while coarse <= float(max_angle) + 1e-6:
        sc = _score(coarse)
        if sc > best_score:
            best_score = sc
            best_deg = coarse
        coarse += 0.8

    fine_start = max(-float(max_angle), best_deg - 0.8)
    fine_end = min(float(max_angle), best_deg + 0.8)
    fine = fine_start
    while fine <= fine_end + 1e-6:
        sc = _score(fine)
        if sc > best_score:
            best_score = sc
            best_deg = fine
        fine += 0.1

    if best_score < base_score * 1.04:
        return 0.0
    return round(float(best_deg), 1)


def auto_crop_document_margins_rect(qimage, tol=22, pad=8):
    """外周の背景色（白余白やスキャン黒枠等）をnumpyで検出し、残すべき領域のQRectFを返す"""
    if qimage is None or qimage.isNull():
        return None
    import numpy as np
    from hmi_app.image_io import qimage_to_pil_image

    pil = qimage_to_pil_image(qimage)
    if pil is None:
        return None
    rgb = np.asarray(pil.convert("RGB"), dtype=np.float32)
    h, w = rgb.shape[:2]
    if min(h, w) < 32:
        return None

    bw = max(1, min(6, min(h, w) // 16))
    border = np.concatenate(
        [
            rgb[:bw, :, :].reshape(-1, 3),
            rgb[-bw:, :, :].reshape(-1, 3),
            rgb[:, :bw, :].reshape(-1, 3),
            rgb[:, -bw:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_rgb = np.median(border, axis=0)
    dist = np.max(np.abs(rgb - bg_rgb), axis=2)
    fg = dist > float(tol)

    row_hits = np.sum(fg, axis=1)
    col_hits = np.sum(fg, axis=0)
    min_row = max(2, int(w * 0.003))
    min_col = max(2, int(h * 0.003))
    ys = np.nonzero(row_hits >= min_row)[0]
    xs = np.nonzero(col_hits >= min_col)[0]
    if ys.size == 0 or xs.size == 0:
        return None

    x0 = max(0, int(xs[0]) - int(pad))
    y0 = max(0, int(ys[0]) - int(pad))
    x1 = min(w, int(xs[-1]) + 1 + int(pad))
    y1 = min(h, int(ys[-1]) + 1 + int(pad))
    cw = x1 - x0
    ch = y1 - y0
    if cw < 16 or ch < 16:
        return None
    if x0 < 8 and y0 < 8 and (w - x1) < 8 and (h - y1) < 8:
        return None
    return QRectF(float(x0), float(y0), float(cw), float(ch))


def enhance_document_qimage(
    qimage,
    *,
    brightness=1.0,
    contrast=1.0,
    sharpness=1.0,
    autocontrast=False,
    grayscale=False,
    remove_shadow=False,
    deskew_deg=0.0,
):
    """Pillow/numpyを用いて書類や写真の影ムラ・明るさ・コントラスト・シャープ・傾きを補正する"""
    if qimage is None or qimage.isNull():
        return qimage
    from PIL import Image, ImageEnhance, ImageOps

    pil = qimage_to_pil_image(qimage)
    if pil is None:
        return qimage
    if pil.mode not in ("RGB", "RGBA", "L"):
        pil = pil.convert("RGB")
    if remove_shadow:
        pil = _remove_uneven_lighting_pil(pil)
    if grayscale:
        if pil.mode == "RGBA":
            alpha_ch = pil.getchannel("A")
            pil = pil.convert("L").convert("RGB")
            pil.putalpha(alpha_ch)
        else:
            pil = pil.convert("L").convert("RGB")
    if autocontrast:
        if pil.mode == "RGBA":
            rgb = ImageOps.autocontrast(pil.convert("RGB"), cutoff=1)
            rgb.putalpha(pil.getchannel("A"))
            pil = rgb
        else:
            pil = ImageOps.autocontrast(pil, cutoff=1)
    if abs(brightness - 1.0) > 1e-3:
        pil = ImageEnhance.Brightness(pil).enhance(max(0.2, min(2.5, float(brightness))))
    if abs(contrast - 1.0) > 1e-3:
        pil = ImageEnhance.Contrast(pil).enhance(max(0.2, min(3.0, float(contrast))))
    if abs(sharpness - 1.0) > 1e-3:
        pil = ImageEnhance.Sharpness(pil).enhance(max(0.0, min(3.5, float(sharpness))))
    if abs(deskew_deg) > 0.05:
        fill = (255, 255, 255, 255) if pil.mode == "RGBA" else (255, 255, 255)
        pil = pil.rotate(
            float(deskew_deg),
            resample=Image.Resampling.BICUBIC,
            expand=False,
            fillcolor=fill,
        )
    return pil_image_to_qimage(pil)


class DocumentEnhanceDialog(QDialog):
    """書類・写真の明るさ/コントラスト/シャープ/傾きをプレビューしながら補正するダイアログ"""

    def __init__(self, parent, source_pixmap, *, total_pages=1):
        super().__init__(parent)
        self.setWindowTitle("書類を見やすく補正（明るさ・コントラスト・傾き）")
        self.setModal(True)
        self.resize(700, 500)
        self._source_pixmap = source_pixmap
        self._src_image = source_pixmap.toImage()
        self._total_pages = max(1, int(total_pages))
        self._comparing_orig = False
        # プレビュー用は高速化のため長辺560pxに縮小して即時反映
        self._preview_src = self._src_image.scaled(
            560, 420, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        self._preview_src_pixmap = QPixmap.fromImage(self._preview_src)
        self._last_preview_pixmap = self._preview_src_pixmap
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(55)
        self._preview_timer.timeout.connect(self._update_preview)

        layout = QVBoxLayout(self)
        body = QHBoxLayout()

        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        self.preview_lbl = QLabel(self)
        self.preview_lbl.setMinimumSize(360, 320)
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setStyleSheet("background-color: #E2E7EE; border: 1px solid #C8D2DE; border-radius: 6px;")
        left_col.addWidget(self.preview_lbl, 1)

        cmp_row = QHBoxLayout()
        self.compare_btn = QPushButton("元画像と比較（長押し）", self)
        self.compare_btn.setIcon(get_svg_icon("compare", color="#163B65", size=14))
        self.compare_btn.setToolTip("ボタンを押している間だけ補正前の元画像を表示して違いを確認できます")
        self.compare_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compare_btn.pressed.connect(self._show_original_preview)
        self.compare_btn.released.connect(self._restore_enhanced_preview)
        cmp_row.addWidget(self.compare_btn)
        cmp_row.addStretch(1)
        left_col.addLayout(cmp_row)
        body.addLayout(left_col, 1)

        ctrl = QVBoxLayout()
        preset_row = QHBoxLayout()
        for label, fn in (
            ("書類くっきり", self._preset_doc),
            ("白黒スキャン", self._preset_bw),
            ("リセット", self._preset_reset),
        ):
            b = QPushButton(label, self)
            b.clicked.connect(fn)
            preset_row.addWidget(b)
        ctrl.addLayout(preset_row)

        form = QFormLayout()
        self.bright_sl, bright_row = self._make_slider(50, 180, 100, "%")
        self.contrast_sl, contrast_row = self._make_slider(50, 220, 100, "%")
        self.sharp_sl, sharp_row = self._make_slider(0, 260, 100, "%")
        form.addRow("明るさ:", bright_row)
        form.addRow("コントラスト:", contrast_row)
        form.addRow("くっきり(シャープ):", sharp_row)

        deskew_row = QHBoxLayout()
        self.deskew_spin = QDoubleSpinBox(self)
        self.deskew_spin.setRange(-15.0, 15.0)
        self.deskew_spin.setSingleStep(0.2)
        self.deskew_spin.setDecimals(1)
        self.deskew_spin.setValue(0.0)
        self.deskew_spin.setSuffix(" °")
        self.deskew_spin.valueChanged.connect(lambda _v: self._schedule_preview())
        auto_deskew_btn = QPushButton("傾き自動検出", self)
        auto_deskew_btn.setToolTip("文字行の角度を自動解析して傾き補正値を設定します")
        auto_deskew_btn.clicked.connect(self._run_auto_deskew)
        deskew_row.addWidget(self.deskew_spin, 1)
        deskew_row.addWidget(auto_deskew_btn)
        form.addRow("傾き微調整:", deskew_row)

        self.shadow_cb = QCheckBox("影・ムラを除去（スキャン風白背景化）", self)
        self.shadow_cb.toggled.connect(lambda _c: self._update_preview())
        form.addRow("", self.shadow_cb)

        self.auto_cb = QCheckBox("自動コントラスト最適化", self)
        self.auto_cb.toggled.connect(lambda _c: self._update_preview())
        form.addRow("", self.auto_cb)

        self.gray_cb = QCheckBox("白黒（グレースケール）にする", self)
        self.gray_cb.toggled.connect(lambda _c: self._update_preview())
        form.addRow("", self.gray_cb)

        self.auto_crop_cb = QCheckBox("周囲の余白を自動カット", self)
        self.auto_crop_cb.toggled.connect(lambda _c: self._update_preview())
        form.addRow("", self.auto_crop_cb)

        self.apply_all_pages_cb = QCheckBox(f"PDFの全 {self._total_pages} ページに一括適用", self)
        self.apply_all_pages_cb.setVisible(self._total_pages > 1)
        form.addRow("", self.apply_all_pages_cb)

        ctrl.addLayout(form)
        ctrl.addStretch(1)
        body.addLayout(ctrl)
        layout.addLayout(body, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        localize_button_box(buttons, ok_text="この補正を適用", cancel_text="キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_preview()

    def _make_slider(self, lo, hi, val, suffix):
        row = QHBoxLayout()
        sl = QSlider(Qt.Orientation.Horizontal, self)
        sl.setRange(lo, hi)
        sl.setValue(val)
        lbl = QLabel(f"{val}{suffix}", self)
        lbl.setFixedWidth(44)
        sl.valueChanged.connect(lambda v, lb=lbl, sf=suffix: (lb.setText(f"{v}{sf}"), self._schedule_preview()))
        row.addWidget(sl, 1)
        row.addWidget(lbl)
        return sl, row

    def _run_auto_deskew(self):
        deg = estimate_document_skew_deg(self._src_image)
        self.deskew_spin.setValue(deg)
        self._update_preview()

    def _preset_doc(self):
        self.bright_sl.setValue(108)
        self.contrast_sl.setValue(132)
        self.sharp_sl.setValue(140)
        self.shadow_cb.setChecked(True)
        self.auto_cb.setChecked(True)
        self.gray_cb.setChecked(False)

    def _preset_bw(self):
        self.bright_sl.setValue(112)
        self.contrast_sl.setValue(155)
        self.sharp_sl.setValue(160)
        self.shadow_cb.setChecked(True)
        self.auto_cb.setChecked(True)
        self.gray_cb.setChecked(True)

    def _preset_reset(self):
        self.bright_sl.setValue(100)
        self.contrast_sl.setValue(100)
        self.sharp_sl.setValue(100)
        self.deskew_spin.setValue(0.0)
        self.shadow_cb.setChecked(False)
        self.auto_cb.setChecked(False)
        self.gray_cb.setChecked(False)
        self.auto_crop_cb.setChecked(False)

    def _show_original_preview(self):
        self._comparing_orig = True
        self._set_preview_pixmap(self._preview_src_pixmap)

    def _restore_enhanced_preview(self):
        self._comparing_orig = False
        self._set_preview_pixmap(self._last_preview_pixmap)

    def _set_preview_pixmap(self, pm):
        if pm is None or pm.isNull():
            return
        self.preview_lbl.setPixmap(
            pm.scaled(self.preview_lbl.size() * 0.96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )

    def get_params(self):
        return self._params()

    def want_auto_crop(self):
        return bool(self.auto_crop_cb.isChecked())

    def want_apply_all_pages(self):
        return bool(self._total_pages > 1 and self.apply_all_pages_cb.isChecked())

    def _params(self):
        return {
            "brightness": self.bright_sl.value() / 100.0,
            "contrast": self.contrast_sl.value() / 100.0,
            "sharpness": self.sharp_sl.value() / 100.0,
            "autocontrast": self.auto_cb.isChecked(),
            "grayscale": self.gray_cb.isChecked(),
            "remove_shadow": self.shadow_cb.isChecked(),
            "deskew_deg": float(self.deskew_spin.value()),
        }

    def _schedule_preview(self):
        self._preview_timer.start()

    def _update_preview(self):
        if self._preview_timer.isActive():
            self._preview_timer.stop()
        out = enhance_document_qimage(self._preview_src, **self._params())
        if self.auto_crop_cb.isChecked():
            cr = auto_crop_document_margins_rect(out, tol=22, pad=4)
            if cr is not None:
                out = out.copy(cr.toAlignedRect())
        self._last_preview_pixmap = QPixmap.fromImage(out)
        if not self._comparing_orig:
            self._set_preview_pixmap(self._last_preview_pixmap)

    def _is_noop(self, params):
        return (
            abs(params["brightness"] - 1.0) <= 1e-3
            and abs(params["contrast"] - 1.0) <= 1e-3
            and abs(params["sharpness"] - 1.0) <= 1e-3
            and not params["autocontrast"]
            and not params["grayscale"]
            and not params["remove_shadow"]
            and abs(params["deskew_deg"]) <= 0.05
            and not self.auto_crop_cb.isChecked()
        )

    def render_full_pixmap(self):
        params = self._params()
        if self._is_noop(params):
            return self._source_pixmap
        img = enhance_document_qimage(self._src_image, **params)
        return QPixmap.fromImage(img)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._set_preview_pixmap(self._preview_src_pixmap if self._comparing_orig else self._last_preview_pixmap)

    def closeEvent(self, event):
        if self._preview_timer.isActive():
            self._preview_timer.stop()
        super().closeEvent(event)

    def reject(self):
        if self._preview_timer.isActive():
            self._preview_timer.stop()
        super().reject()


class DimensionScaleDialog(QDialog):
    """寸法・計測線の基準長さ（px → mm/cm/m）を設定するダイアログ"""

    def __init__(self, parent, current_px=100.0, current_scale=1.0, current_unit="px"):
        super().__init__(parent)
        self.setWindowTitle("寸法・計測の縮尺設定")
        self.setModal(True)
        self.resize(380, 220)

        layout = QVBoxLayout(self)
        tip = QLabel("図面や写真上の基準となる長さ（選択中の寸法線があれば自動入力されます）と、実際の長さを入力してください。", self)
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #4B5B6E; font-size: 8.5pt;")
        layout.addWidget(tip)

        form = QFormLayout()
        self.px_spin = QDoubleSpinBox(self)
        self.px_spin.setRange(1.0, 50000.0)
        self.px_spin.setDecimals(1)
        self.px_spin.setValue(max(1.0, float(current_px)))
        self.px_spin.setSuffix(" px")
        form.addRow("画面上の長さ:", self.px_spin)

        real_default = float(current_px) * float(current_scale) if current_unit != "px" else float(current_px)
        self.real_spin = QDoubleSpinBox(self)
        self.real_spin.setRange(0.01, 1000000.0)
        self.real_spin.setDecimals(2)
        self.real_spin.setValue(max(0.01, real_default))
        form.addRow("実際の長さ:", self.real_spin)

        self.unit_combo = QComboBox(self)
        self.unit_combo.addItems(["px", "mm", "cm", "m"])
        if current_unit in ("px", "mm", "cm", "m"):
            self.unit_combo.setCurrentText(current_unit)
        form.addRow("単位:", self.unit_combo)
        layout.addLayout(form)

        reset_btn = QPushButton("等倍（px表示）に戻す", self)
        reset_btn.clicked.connect(lambda: (self.unit_combo.setCurrentText("px"), self.real_spin.setValue(self.px_spin.value())))
        layout.addWidget(reset_btn)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        localize_button_box(buttons, ok_text="設定を適用", cancel_text="キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_scale_and_unit(self):
        unit = self.unit_combo.currentText()
        if unit == "px":
            return 1.0, "px"
        scale = max(1e-6, self.real_spin.value() / max(1e-6, self.px_spin.value()))
        return scale, unit

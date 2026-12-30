"""署名・はんこ画像登録・日付印（確認印）・透かし（ウォーターマーク）機能"""

import os
from PyQt6.QtCore import QBuffer, QByteArray, QDate, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
)
from hmi_app.color_picker import create_role_color_icon, pick_color_simple
from hmi_app.constants import DEFAULT_FONT_FAMILY, FILE_DIALOG_IMAGE_PDF_FILTER
from hmi_app.image_io import load_qimage_any
from hmi_app.serializer import base64_to_pixmap

MAX_SAVED_STAMPS = 20
MAX_STAMP_EDGE = 512


def remove_white_background(
    qimage,
    threshold=230,
    *,
    auto_crop=True,
    remove_shadow=True,
    clean_speckles=True,
):
    """スキャンした印影・署名画像の影・ムラ・紙色を取り除き、numpyで高精度に透過・余白整理する"""
    if qimage is None or qimage.isNull():
        return QImage()
    import numpy as np
    from PIL import Image, ImageFilter
    from hmi_app.image_io import pil_image_to_qimage, qimage_to_pil_image

    pil = qimage_to_pil_image(qimage)
    if pil.mode != "RGBA":
        pil = pil.convert("RGBA")
    arr = np.asarray(pil, dtype=np.float32)
    h, w = arr.shape[:2]
    rgb = arr[..., :3].copy()
    orig_a = arr[..., 3] / 255.0

    # 1. 照明ムラ・影の正規化（最大フィルタでインクを潰して紙面輝度を滑らかに推定）
    if remove_shadow and min(h, w) >= 24:
        gray_pil = pil.convert("L")
        scale = min(1.0, 160.0 / float(max(h, w)))
        sw = max(8, int(round(w * scale)))
        sh = max(8, int(round(h * scale)))
        bg_small = gray_pil.resize((sw, sh), Image.Resampling.BILINEAR)
        bg_small = bg_small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(radius=5.0))
        bg_full = bg_small.resize((w, h), Image.Resampling.BILINEAR)
        bg_arr = np.maximum(np.asarray(bg_full, dtype=np.float32), 64.0)
        # 極端に暗い箇所まで白飛びさせないよう穏やかに正規化
        rgb = np.clip(rgb * (252.0 / bg_arr[..., None]), 0.0, 255.0)

    # 2. 外周4辺のピクセル中央値から実際の紙の色味（白・クリーム・薄灰）を推定
    bw = max(1, min(4, min(h, w) // 8))
    border_pixels = np.concatenate(
        [
            rgb[:bw, :, :].reshape(-1, 3),
            rgb[-bw:, :, :].reshape(-1, 3),
            rgb[:, :bw, :].reshape(-1, 3),
            rgb[:, -bw:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    paper_rgb = np.median(border_pixels, axis=0)
    if float(np.mean(paper_rgb)) < 160.0:
        paper_rgb = np.array([255.0, 255.0, 255.0], dtype=np.float32)

    # 3. 輝度＋紙色距離による滑らかなアルファ透過（朱肉の赤や細い筆跡の欠け・白縁を抑止）
    thr = float(max(120, min(252, int(threshold))))
    soft = 28.0
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    diff = rgb - paper_rgb
    dist = np.sqrt(0.30 * diff[..., 0] ** 2 + 0.59 * diff[..., 1] ** 2 + 0.11 * diff[..., 2] ** 2)

    lum_alpha = np.clip((thr - lum) / soft, 0.0, 1.0)
    dist_lo = max(8.0, (255.0 - thr) * 0.55)
    dist_hi = dist_lo + 26.0
    dist_alpha = np.clip((dist - dist_lo) / (dist_hi - dist_lo), 0.0, 1.0)
    new_a = np.maximum(lum_alpha, dist_alpha)
    # 明確に明るく紙色に近い領域は完全透明へスナップして薄い残りを解消
    paper_like = (lum >= thr - 2.0) & (dist <= dist_lo + 4.0)
    new_a = np.where(paper_like, 0.0, new_a)
    alpha = np.minimum(orig_a, new_a)

    # 4. 孤立1pxゴミ（スキャン埃など）を3x3近傍カウントで除去
    if clean_speckles and min(h, w) >= 5:
        solid = (alpha > 0.15).astype(np.uint8)
        padded = np.pad(solid, 1, mode="constant", constant_values=0)
        neighbors = (
            padded[:-2, :-2] + padded[:-2, 1:-1] + padded[:-2, 2:]
            + padded[1:-1, :-2] + padded[1:-1, 2:]
            + padded[2:, :-2] + padded[2:, 1:-1] + padded[2:, 2:]
        )
        speckle = (solid == 1) & ((neighbors == 0) | ((neighbors == 1) & (alpha < 0.85)))
        alpha = np.where(speckle, 0.0, alpha)

    # 5. 半透明エッジの白フリンジ軽減（カラーデコンタミネーション）
    edge = (alpha > 0.05) & (alpha < 0.92)
    if np.any(edge):
        denom = np.maximum(alpha[edge, None], 0.25)
        dehalo = (rgb[edge] - (1.0 - alpha[edge, None]) * paper_rgb) / denom
        rgb[edge] = np.clip(dehalo, 0.0, 255.0)

    out_arr = np.empty((h, w, 4), dtype=np.uint8)
    out_arr[..., :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    out_arr[..., 3] = np.clip(np.round(alpha * 255.0), 0, 255).astype(np.uint8)

    # 6. 透明余白の自動トリミング
    if auto_crop:
        ys, xs = np.nonzero(out_arr[..., 3] > 12)
        if xs.size > 0 and ys.size > 0:
            pad = 4
            x0 = max(0, int(xs.min()) - pad)
            y0 = max(0, int(ys.min()) - pad)
            x1 = min(w, int(xs.max()) + 1 + pad)
            y1 = min(h, int(ys.max()) + 1 + pad)
            if (x1 - x0) >= 8 and (y1 - y0) >= 8:
                out_arr = out_arr[y0:y1, x0:x1]

    out_pil = Image.fromarray(out_arr, mode="RGBA")
    return pil_image_to_qimage(out_pil)


def qimage_to_png_base64(qimage):
    if qimage is None or qimage.isNull():
        return ""
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    try:
        qimage.save(buf, "PNG")
    finally:
        buf.close()
    return ba.toBase64().data().decode("utf-8")


def sanitize_saved_stamps(raw_list):
    if not isinstance(raw_list, list):
        return []
    out = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()[:40]
        data = item.get("png_base64", "")
        if not name or not isinstance(data, str) or not data:
            continue
        out.append({"name": name, "png_base64": data})
        if len(out) >= MAX_SAVED_STAMPS:
            break
    return out


def render_date_stamp_pixmap(top_text, date_text, bottom_text, color, diameter=220):
    """丸枠の日本語日付印（確認印・検印・承認印）を透過PNG相当のQPixmapで描画する"""
    d = max(96, min(600, int(diameter)))
    pm = QPixmap(d, d)
    pm.fill(Qt.GlobalColor.transparent)
    qc = QColor(color) if QColor(color).isValid() else QColor("#D32F2F")
    p = QPainter(pm)
    try:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        margin = max(6.0, d * 0.04)
        outer = QRectF(margin, margin, d - margin * 2.0, d - margin * 2.0)
        pen_w = max(3.0, d * 0.032)
        p.setPen(QPen(qc, pen_w))
        p.setBrush(QColor(255, 255, 255, 200))
        p.drawEllipse(outer)

        # 上下の水平区切り線
        cx, cy = d * 0.5, d * 0.5
        rad = outer.width() * 0.5
        off_y = rad * 0.34
        half_x = (max(1.0, rad * rad - off_y * off_y)) ** 0.5
        thin_pen = QPen(qc, max(1.8, d * 0.016))
        p.setPen(thin_pen)
        p.drawLine(QPointF(cx - half_x, cy - off_y), QPointF(cx + half_x, cy - off_y))
        p.drawLine(QPointF(cx - half_x, cy + off_y), QPointF(cx + half_x, cy + off_y))

        # 上段（確認/検印等）
        top_r = QRectF(cx - rad * 0.72, outer.top() + rad * 0.14, rad * 1.44, rad * 0.52)
        f_top = QFont(DEFAULT_FONT_FAMILY)
        f_top.setBold(True)
        top_len = max(1, len(top_text))
        f_top.setPixelSize(max(10, int(d * (0.16 if top_len <= 2 else (0.13 if top_len <= 3 else 0.105)))))
        p.setFont(f_top)
        p.setPen(qc)
        p.drawText(top_r, Qt.AlignmentFlag.AlignCenter, top_text)

        # 中段（日付）
        mid_r = QRectF(outer.left() + pen_w, cy - off_y, outer.width() - pen_w * 2.0, off_y * 2.0)
        f_mid = QFont(DEFAULT_FONT_FAMILY)
        f_mid.setBold(True)
        mid_len = max(1, len(date_text))
        f_mid.setPixelSize(max(9, int(d * (0.125 if mid_len <= 10 else 0.10))))
        p.setFont(f_mid)
        p.drawText(mid_r, Qt.AlignmentFlag.AlignCenter, date_text)

        # 下段（名前・部署）
        bot_r = QRectF(cx - rad * 0.72, cy + off_y + 2.0, rad * 1.44, rad * 0.52)
        f_bot = QFont(DEFAULT_FONT_FAMILY)
        f_bot.setBold(True)
        bot_len = max(1, len(bottom_text))
        f_bot.setPixelSize(max(9, int(d * (0.15 if bot_len <= 3 else (0.12 if bot_len <= 5 else 0.095)))))
        p.setFont(f_bot)
        p.drawText(bot_r, Qt.AlignmentFlag.AlignCenter, bottom_text)
    finally:
        p.end()
    return pm


def render_watermark_pixmap(text, canvas_size, color, opacity_pct=22, angle=-30, font_size=56, tiled=False):
    """単一中央または全面タイル状の半透明透かしQPixmapを生成する"""
    w = max(120, min(4000, int(round(canvas_size[0]))))
    h = max(120, min(4000, int(round(canvas_size[1]))))
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    qc = QColor(color) if QColor(color).isValid() else QColor("#B71C1C")
    alpha = max(8, min(220, round(int(opacity_pct) * 255.0 / 100.0)))
    qc.setAlpha(alpha)

    label = (text or "").strip() or "社外秘"
    font = QFont(DEFAULT_FONT_FAMILY)
    font.setBold(True)
    font.setPixelSize(max(12, min(420, int(font_size))))

    p = QPainter(pm)
    try:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p.setFont(font)
        p.setPen(qc)
        if tiled:
            step_x = max(160, int(font.pixelSize() * max(3.5, len(label) * 1.15)))
            step_y = max(120, int(font.pixelSize() * 2.8))
            for y in range(-step_y, h + step_y * 2, step_y):
                for x in range(-step_x, w + step_x * 2, step_x):
                    p.save()
                    p.translate(float(x), float(y))
                    p.rotate(float(angle))
                    p.drawText(QRectF(-step_x * 0.5, -step_y * 0.5, float(step_x), float(step_y)), Qt.AlignmentFlag.AlignCenter, label)
                    p.restore()
        else:
            p.translate(w * 0.5, h * 0.5)
            p.rotate(float(angle))
            diag = (w * w + h * h) ** 0.5
            p.drawText(QRectF(-diag * 0.5, -font.pixelSize() * 1.2, diag, font.pixelSize() * 2.4), Qt.AlignmentFlag.AlignCenter, label)
    finally:
        p.end()
    return pm


class SavedStampsDialog(QDialog):
    """よく使う署名・はんこ画像の登録・背景白透過・1クリック押印ダイアログ"""

    def __init__(self, parent, stamps, on_insert, on_changed):
        super().__init__(parent)
        self.setWindowTitle("署名・はんこ画像の登録と押印")
        self.setModal(True)
        self.resize(500, 390)
        self._stamps = [dict(s) for s in stamps]
        self._on_insert = on_insert
        self._on_changed = on_changed

        layout = QVBoxLayout(self)
        tip = QLabel("署名や印影の画像を登録しておくと、いつでも1クリックでキャンバスに押印できます。（白背景を自動透過する機能付き。「⚙️ 設定保存」で次回起動時も保持）", self)
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #4B5B6E; font-size: 8.5pt;")
        layout.addWidget(tip)

        self.list_widget = QListWidget(self)
        self.list_widget.setIconSize(self.list_widget.iconSize() * 2)
        self.list_widget.itemDoubleClicked.connect(lambda _it: self._insert_selected())
        layout.addWidget(self.list_widget, 1)

        opt_row = QHBoxLayout()
        self.transparent_cb = QCheckBox("登録時に白い背景・影を自動透過（印影・署名向け）", self)
        self.transparent_cb.setChecked(True)
        self.auto_crop_cb = QCheckBox("余白を自動カット", self)
        self.auto_crop_cb.setChecked(True)
        self.transparent_cb.toggled.connect(self.auto_crop_cb.setEnabled)
        opt_row.addWidget(self.transparent_cb)
        opt_row.addWidget(self.auto_crop_cb)
        opt_row.addStretch(1)
        layout.addLayout(opt_row)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("＋ 画像を登録...", self)
        add_btn.clicked.connect(self._register_image)
        del_btn = QPushButton("削除", self)
        del_btn.clicked.connect(self._delete_selected)
        ins_btn = QPushButton("選択した画像を配置", self)
        ins_btn.clicked.connect(self._insert_selected)
        btn_row.addWidget(add_btn)
        btn_row.addWidget(del_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(ins_btn)
        layout.addLayout(btn_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        close_btn = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_btn is not None:
            close_btn.setText("閉じる")
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

        self._refresh_list()

    def _refresh_list(self):
        self.list_widget.clear()
        for entry in self._stamps:
            pm = base64_to_pixmap(entry["png_base64"])
            icon = QIcon(pm.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)) if not pm.isNull() else QIcon()
            it = QListWidgetItem(icon, entry["name"])
            self.list_widget.addItem(it)
        if self._stamps:
            self.list_widget.setCurrentRow(0)

    def _register_image(self):
        if len(self._stamps) >= MAX_SAVED_STAMPS:
            QMessageBox.information(self, "上限", f"署名・はんこ画像は最大 {MAX_SAVED_STAMPS} 件まで登録できます。")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "登録する署名・はんこ画像を選択", os.path.expanduser("~"), FILE_DIALOG_IMAGE_PDF_FILTER
        )
        if not path:
            return
        if os.path.splitext(path)[1].lower() == ".pdf":
            QMessageBox.information(self, "案内", "署名・はんこ登録は画像ファイル（PNG/JPG等）を選択してください。")
            return
        img = load_qimage_any(path, page_index=0)
        if img.isNull():
            QMessageBox.warning(self, "エラー", "画像を読み込めませんでした。")
            return
        if img.width() > MAX_STAMP_EDGE or img.height() > MAX_STAMP_EDGE:
            img = img.scaled(
                MAX_STAMP_EDGE, MAX_STAMP_EDGE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        if self.transparent_cb.isChecked():
            img = remove_white_background(
                img,
                threshold=230,
                auto_crop=self.auto_crop_cb.isChecked(),
                remove_shadow=True,
                clean_speckles=True,
            )
        b64 = qimage_to_png_base64(img)
        if not b64:
            QMessageBox.warning(self, "エラー", "画像の変換に失敗しました。")
            return
        default_name = os.path.splitext(os.path.basename(path))[0][:30]
        name, ok = QInputDialog.getText(self, "登録名", "分かりやすい名前を入力してください:", QLineEdit.EchoMode.Normal, default_name)
        cleaned = (name or "").strip()
        if not ok or not cleaned:
            return
        self._stamps.append({"name": cleaned, "png_base64": b64})
        self._on_changed(list(self._stamps))
        self._refresh_list()
        self.list_widget.setCurrentRow(len(self._stamps) - 1)

    def _delete_selected(self):
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._stamps):
            self._stamps.pop(row)
            self._on_changed(list(self._stamps))
            self._refresh_list()

    def _insert_selected(self):
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._stamps):
            pm = base64_to_pixmap(self._stamps[row]["png_base64"])
            if not pm.isNull():
                self._on_insert(pm)
                self.accept()


class DateStampDialog(QDialog):
    """確認印・検印・承認印など日付入り丸スタンプを作成して配置するダイアログ"""

    def __init__(self, parent, initial_color=None):
        super().__init__(parent)
        self.setWindowTitle("日付印（確認印・検印）を作成")
        self.setModal(True)
        self.resize(400, 320)
        self._color = QColor(initial_color) if (initial_color is not None and QColor(initial_color).isValid()) else QColor("#D32F2F")

        layout = QVBoxLayout(self)
        top_row = QHBoxLayout()
        form = QFormLayout()

        self.top_edit = QComboBox(self)
        self.top_edit.setEditable(True)
        self.top_edit.addItems(["確認", "検印", "承認", "済", "受領", "回覧"])
        self.top_edit.currentTextChanged.connect(self._update_preview)
        form.addRow("上段の文字:", self.top_edit)

        self.date_edit = QDateEdit(QDate.currentDate(), self)
        self.date_edit.setDisplayFormat("yyyy.MM.dd")
        self.date_edit.setCalendarPopup(True)
        self.date_edit.dateChanged.connect(self._update_preview)
        form.addRow("日付:", self.date_edit)

        self.bottom_edit = QLineEdit(self)
        self.bottom_edit.setPlaceholderText("例: 宮下 / 品質管理")
        self.bottom_edit.textChanged.connect(self._update_preview)
        form.addRow("下段（名前等）:", self.bottom_edit)

        self.size_spin = QSpinBox(self)
        self.size_spin.setRange(72, 320)
        self.size_spin.setValue(140)
        self.size_spin.setSuffix(" px")
        form.addRow("配置サイズ:", self.size_spin)

        self.color_btn = QPushButton("色を変更", self)
        self.color_btn.setIcon(create_role_color_icon(self._color, "brush", 14))
        self.color_btn.clicked.connect(self._pick_color)
        form.addRow("印影の色:", self.color_btn)

        top_row.addLayout(form, 1)
        self.preview_lbl = QLabel(self)
        self.preview_lbl.setFixedSize(128, 128)
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setStyleSheet("background-color: #FFFFFF; border: 1px solid #D4DCE5; border-radius: 6px;")
        top_row.addWidget(self.preview_lbl)
        layout.addLayout(top_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok_b = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_b is not None:
            ok_b.setText("キャンバスに配置")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_preview()

    def _pick_color(self):
        parent = self.parent()
        if parent is not None and hasattr(parent, "_pick_app_color"):
            c = parent._pick_app_color(self._color, "日付印の色を選択", target_label="日付印の色")
        else:
            c = pick_color_simple(self, self._color, title="日付印の色を選択", target_label="日付印の色")
        if c is not None and c.isValid():
            self._color = c
            self.color_btn.setIcon(create_role_color_icon(self._color, "brush", 14))
            self._update_preview()

    def _update_preview(self):
        pm = render_date_stamp_pixmap(
            self.top_edit.currentText().strip() or "確認",
            self.date_edit.date().toString("yyyy.MM.dd"),
            self.bottom_edit.text().strip(),
            self._color,
            diameter=220,
        )
        self.preview_lbl.setPixmap(pm.scaled(116, 116, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def build_pixmap(self):
        pm = render_date_stamp_pixmap(
            self.top_edit.currentText().strip() or "確認",
            self.date_edit.date().toString("yyyy.MM.dd"),
            self.bottom_edit.text().strip(),
            self._color,
            diameter=max(160, self.size_spin.value() * 2),
        )
        return pm, float(self.size_spin.value())


class WatermarkDialog(QDialog):
    """現在ページまたは全ページへ半透明透かし（社外秘/DRAFT/COPY等）を追加するダイアログ"""

    def __init__(self, parent, has_multi_pages=False):
        super().__init__(parent)
        self.setWindowTitle("透かし（ウォーターマーク）を追加")
        self.setModal(True)
        self.resize(440, 340)
        self._color = QColor("#B71C1C")

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.text_combo = QComboBox(self)
        self.text_combo.setEditable(True)
        self.text_combo.addItems(["社外秘", "CONFIDENTIAL", "DRAFT", "COPY", "済", "サンプル", "関係者外秘"])
        form.addRow("透かし文字:", self.text_combo)

        op_row = QHBoxLayout()
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.opacity_slider.setRange(5, 65)
        self.opacity_slider.setValue(22)
        self.opacity_lbl = QLabel("22%", self)
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_lbl.setText(f"{v}%"))
        op_row.addWidget(self.opacity_slider, 1)
        op_row.addWidget(self.opacity_lbl)
        form.addRow("濃さ（不透明度）:", op_row)

        self.angle_spin = QSpinBox(self)
        self.angle_spin.setRange(-90, 90)
        self.angle_spin.setValue(-30)
        self.angle_spin.setSuffix(" °")
        form.addRow("角度:", self.angle_spin)

        self.size_spin = QSpinBox(self)
        self.size_spin.setRange(18, 240)
        self.size_spin.setValue(72)
        self.size_spin.setSuffix(" px")
        form.addRow("文字サイズ:", self.size_spin)

        self.color_btn = QPushButton("色を変更", self)
        self.color_btn.setIcon(create_role_color_icon(self._color, "brush", 14))
        self.color_btn.clicked.connect(self._pick_color)
        form.addRow("文字の色:", self.color_btn)

        self.tiled_cb = QCheckBox("ページ全体に斜めタイル状で繰り返し配置する", self)
        form.addRow("", self.tiled_cb)

        self.all_pages_cb = QCheckBox("複数ページの全ページへ一括で追加する", self)
        self.all_pages_cb.setEnabled(bool(has_multi_pages))
        form.addRow("", self.all_pages_cb)

        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok_b = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_b is not None:
            ok_b.setText("透かしを追加")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _pick_color(self):
        parent = self.parent()
        if parent is not None and hasattr(parent, "_pick_app_color"):
            c = parent._pick_app_color(self._color, "透かしの色を選択", target_label="透かしの色")
        else:
            c = pick_color_simple(self, self._color, title="透かしの色を選択", target_label="透かしの色")
        if c is not None and c.isValid():
            self._color = c
            self.color_btn.setIcon(create_role_color_icon(self._color, "brush", 14))

    def get_options(self):
        return {
            "text": self.text_combo.currentText().strip() or "社外秘",
            "color": QColor(self._color),
            "opacity_pct": int(self.opacity_slider.value()),
            "angle": int(self.angle_spin.value()),
            "font_size": int(self.size_spin.value()),
            "tiled": bool(self.tiled_cb.isChecked()),
            "all_pages": bool(self.all_pages_cb.isChecked() and self.all_pages_cb.isEnabled()),
        }

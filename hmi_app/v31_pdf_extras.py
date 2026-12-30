"""PDF内文字検索バー＆個人情報・機密候補チェック（目隠し支援）機能"""

import re
from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
)
from hmi_app.helpers import _calc_pdf_page_pixel_size

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:0\d{1,4}-\d{1,4}-\d{3,4}|0[789]0\d{8}|0\d{9})(?!\d)")
_POSTAL_RE = re.compile(r"(?:〒\s*)?\b\d{3}-\d{4}\b")
_CARD_RE = re.compile(r"(?<!\d)(?:\d{4}[-\s]?){3}\d{4}(?!\d)")
_MYNUM_RE = re.compile(r"(?<!\d)\d{4}[-\s]?\d{4}[-\s]?\d{4}(?!\d)")


def _luhn_ok(digits):
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (total % 10) == 0


def _pdf_rect_to_scene(rc, page, zoom):
    """回転済みPDFページでも表示座標と完全一致するQRectFへ変換する"""
    if page.rotation % 360 != 0:
        rc = (rc * page.rotation_matrix).normalize()
    return QRectF(rc.x0 * zoom, rc.y0 * zoom, (rc.x1 - rc.x0) * zoom, (rc.y1 - rc.y0) * zoom)


def _bbox_tuple_to_scene(bbox, page, zoom):
    """(x0, y0, x1, y1) タプルを回転補正込みのシーン座標QRectFへ変換する"""
    x0, y0, x1, y1 = bbox
    if page.rotation % 360 != 0:
        from hmi_app.helpers import _get_pymupdf
        rc = (_get_pymupdf().Rect(x0, y0, x1, y1) * page.rotation_matrix).normalize()
        x0, y0, x1, y1 = rc.x0, rc.y0, rc.x1, rc.y1
    return QRectF(x0 * zoom, y0 * zoom, max(1.0, (x1 - x0) * zoom), max(1.0, (y1 - y0) * zoom))


def extract_pdf_page_chars(pdf_doc, page_idx):
    """PDF指定ページの各文字と表示座標（ページローカル座標）を読み順で抽出する"""
    if pdf_doc is None or not (0 <= page_idx < len(pdf_doc)):
        return []
    page = pdf_doc.load_page(page_idx)
    _, _, zoom = _calc_pdf_page_pixel_size(page)
    try:
        raw = page.get_text("rawdict")
    except Exception:
        return []
    chars = []
    for b_idx, block in enumerate(raw.get("blocks", ())):
        if block.get("type", 0) != 0:
            continue
        for l_idx, line in enumerate(block.get("lines", ())):
            line_key = (b_idx, l_idx)
            for span in line.get("spans", ()):
                for ch_info in span.get("chars", ()):
                    c = ch_info.get("c", "")
                    bbox = ch_info.get("bbox")
                    if not c or not bbox:
                        continue
                    rect = _bbox_tuple_to_scene(bbox, page, zoom)
                    chars.append((c, rect, line_key))
    return chars


def build_pdf_selection(page_chars_map, anchor, end, page_offsets):
    """(page_idx, char_idx) の始点・終点から行結合済みハイライト矩形群とコピー用文字列を生成する"""
    if anchor is None or end is None:
        return [], ""
    p0, c0 = anchor
    p1, c1 = end
    if (p1, c1) < (p0, c0):
        p0, c0, p1, c1 = p1, c1, p0, c0

    rects = []
    text_parts = []
    prev_page = None
    prev_line = None

    for p_idx in range(p0, p1 + 1):
        chars = page_chars_map.get(p_idx)
        if not chars:
            continue
        lo = c0 if p_idx == p0 else 0
        hi = c1 if p_idx == p1 else (len(chars) - 1)
        lo = max(0, min(len(chars) - 1, lo))
        hi = max(0, min(len(chars) - 1, hi))
        if hi < lo:
            continue
        ox, oy = page_offsets.get(p_idx, (0.0, 0.0))

        cur_line_key = None
        cur_rect = None
        for idx in range(lo, hi + 1):
            ch, rc, line_key = chars[idx]
            if prev_page is not None and p_idx != prev_page:
                text_parts.append("\n")
                prev_line = None
            elif prev_line is not None and line_key != prev_line:
                text_parts.append("\n")
            text_parts.append(ch)
            prev_page = p_idx
            prev_line = line_key

            s_rc = rc.translated(ox, oy)
            if line_key != cur_line_key:
                if cur_rect is not None:
                    rects.append(cur_rect)
                cur_line_key = line_key
                cur_rect = QRectF(s_rc)
            else:
                cur_rect = cur_rect.united(s_rc)
        if cur_rect is not None:
            rects.append(cur_rect)

    return rects, "".join(text_parts)


def search_pdf_matches(pdf_doc, query, max_matches=500):
    """PDF全ページからqueryに一致する矩形群をレンダー倍率のQRectFで返す"""
    q = (query or "").strip()
    if pdf_doc is None or not q:
        return []
    results = []
    for page_idx in range(len(pdf_doc)):
        page = pdf_doc.load_page(page_idx)
        _, _, zoom = _calc_pdf_page_pixel_size(page)
        try:
            rects = page.search_for(q)
        except Exception:
            continue
        for rc in rects:
            results.append((page_idx, _pdf_rect_to_scene(rc, page, zoom)))
            if len(results) >= max_matches:
                return results
    return results


def detect_sensitive_items_in_pdf(pdf_doc, custom_keywords=None, max_items=300):
    """テキスト付きPDFからメール・電話・郵便番号・カード番号候補・任意キーワードの矩形を抽出する"""
    if pdf_doc is None:
        return []
    custom_list = [k.strip() for k in (custom_keywords or []) if k and k.strip()]
    results = []
    seen = set()

    def _add(page_idx, category, text, rect_scene):
        key = (page_idx, round(rect_scene.x(), 1), round(rect_scene.y(), 1), text)
        if key in seen or len(results) >= max_items:
            return
        seen.add(key)
        results.append({
            "page": page_idx,
            "category": category,
            "text": text,
            "rect": QRectF(
                rect_scene.x() - 2.0,
                rect_scene.y() - 1.0,
                max(6.0, rect_scene.width() + 4.0),
                max(6.0, rect_scene.height() + 2.0),
            ),
        })

    for page_idx in range(len(pdf_doc)):
        page = pdf_doc.load_page(page_idx)
        _, _, zoom = _calc_pdf_page_pixel_size(page)
        try:
            text = page.get_text("text") or ""
        except Exception:
            continue

        candidates = []
        seen_snippets = set()

        def _push(cat, snip, _seen=seen_snippets, _cands=candidates):
            key = (cat, snip)
            if snip and key not in _seen:
                _seen.add(key)
                _cands.append(key)

        for m in _EMAIL_RE.finditer(text):
            _push("メール", m.group(0))
        for m in _PHONE_RE.finditer(text):
            _push("電話番号", m.group(0))
        for m in _POSTAL_RE.finditer(text):
            _push("郵便番号", m.group(0))
        for m in _CARD_RE.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if _luhn_ok(digits):
                _push("カード番号候補", m.group(0))
        for m in _MYNUM_RE.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if len(digits) == 12 and not _luhn_ok(digits):
                _push("12桁番号候補", m.group(0))
        for kw in custom_list:
            _push("指定語句", kw)

        for category, snippet in candidates:
            if len(results) >= max_items:
                return results
            try:
                rects = page.search_for(snippet)
            except Exception:
                continue
            for rc in rects:
                _add(page_idx, category, snippet, _pdf_rect_to_scene(rc, page, zoom))
                if len(results) >= max_items:
                    return results
    return results


class PdfSearchBar(QFrame):
    """PDF内の文字検索（Ctrl+F）用のスリムな検索バー"""

    queryChanged = pyqtSignal(str)
    nextRequested = pyqtSignal()
    prevRequested = pyqtSignal()
    closeRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pdfSearchBar")
        self.setStyleSheet(
            "QFrame#pdfSearchBar { background-color: #F6F8FB; border-bottom: 1px solid #D4DCE5; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 6, 3)
        layout.setSpacing(5)

        lbl = QLabel("🔍 PDF検索:", self)
        lbl.setStyleSheet("border: none; color: #163B65; font-size: 8.5pt; font-weight: bold;")
        layout.addWidget(lbl)

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("探したい文字を入力して Enter...")
        self.edit.setFixedWidth(240)
        self.edit.textChanged.connect(self.queryChanged.emit)
        self.edit.returnPressed.connect(self.nextRequested.emit)
        layout.addWidget(self.edit)

        self.count_lbl = QLabel("0 件", self)
        self.count_lbl.setMinimumWidth(58)
        self.count_lbl.setStyleSheet("border: none; color: #5E6B7D; font-size: 8.2pt;")
        layout.addWidget(self.count_lbl)

        prev_btn = QToolButton(self)
        prev_btn.setText("▲ 前へ")
        prev_btn.setToolTip("前の候補へ移動 (Shift+Enter)")
        prev_btn.clicked.connect(self.prevRequested.emit)
        layout.addWidget(prev_btn)

        next_btn = QToolButton(self)
        next_btn.setText("▼ 次へ")
        next_btn.setToolTip("次の候補へ移動 (Enter)")
        next_btn.clicked.connect(self.nextRequested.emit)
        layout.addWidget(next_btn)

        layout.addStretch(1)

        close_btn = QToolButton(self)
        close_btn.setText("×")
        close_btn.setToolTip("検索バーを閉じる (Esc)")
        close_btn.clicked.connect(self.closeRequested.emit)
        layout.addWidget(close_btn)

        self.hide()

    def set_match_status(self, current_idx, total):
        if total <= 0:
            self.count_lbl.setText("0 件")
        else:
            self.count_lbl.setText(f"{current_idx + 1} / {total}")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.closeRequested.emit()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.prevRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def open_and_focus(self):
        self.show()
        self.edit.setFocus()
        self.edit.selectAll()


class SensitiveInfoDialog(QDialog):
    """テキスト付きPDFから個人情報・機密候補を検出し、確認しながら一括目隠しするダイアログ"""

    def __init__(self, parent, pdf_doc):
        super().__init__(parent)
        self.setWindowTitle("PDFの個人情報・機密候補チェック（一括目隠し）")
        self.setModal(True)
        self.resize(640, 440)
        self._pdf_doc = pdf_doc
        self._items = []

        layout = QVBoxLayout(self)
        tip = QLabel("PDF内の文字データからメール・電話番号・郵便番号・カード番号候補・指定語句を検出します。確認してチェックを入れた箇所だけを目隠しします（Undo可能）。", self)
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #4B5B6E; font-size: 8.5pt;")
        layout.addWidget(tip)

        top = QHBoxLayout()
        self.kw_edit = QLineEdit(self)
        self.kw_edit.setPlaceholderText("追加で探す語句（カンマ区切り、例: 担当者名, 社名）")
        scan_btn = QPushButton("🔍 スキャン実行", self)
        scan_btn.clicked.connect(self._scan)
        top.addWidget(self.kw_edit, 1)
        top.addWidget(scan_btn)
        layout.addLayout(top)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["対象", "ページ", "種別", "検出内容"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 50)
        self.table.setColumnWidth(1, 64)
        self.table.setColumnWidth(2, 110)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table, 1)

        opt_row = QHBoxLayout()
        sel_all_btn = QPushButton("すべて選択", self)
        sel_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        sel_none_btn = QPushButton("すべて解除", self)
        sel_none_btn.clicked.connect(lambda: self._set_all_checked(False))
        opt_row.addWidget(sel_all_btn)
        opt_row.addWidget(sel_none_btn)
        opt_row.addStretch(1)
        opt_row.addWidget(QLabel("目隠し方式:", self))
        self.mode_combo = QComboBox(self)
        self.mode_combo.addItem("モザイク", "mosaic")
        self.mode_combo.addItem("ぼかし", "blur")
        self.mode_combo.addItem("黒塗り", "black")
        self.mode_combo.addItem("白塗り", "white")
        opt_row.addWidget(self.mode_combo)
        layout.addLayout(opt_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok_b = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_b is not None:
            ok_b.setText("選択項目を目隠し")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._scan()

    def _scan(self):
        kws = [x.strip() for x in self.kw_edit.text().replace("、", ",").split(",") if x.strip()]
        self._items = detect_sensitive_items_in_pdf(self._pdf_doc, custom_keywords=kws)
        self.table.setRowCount(len(self._items))
        for r, entry in enumerate(self._items):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(r, 0, chk)
            self.table.setItem(r, 1, QTableWidgetItem(f"{entry['page'] + 1} P"))
            cat_it = QTableWidgetItem(entry["category"])
            cat_it.setForeground(QColor("#B71C1C") if entry["category"] in ("カード番号候補", "12桁番号候補") else QColor("#163B65"))
            self.table.setItem(r, 2, cat_it)
            self.table.setItem(r, 3, QTableWidgetItem(entry["text"]))
        if not self._items:
            QMessageBox.information(self, "結果", "該当する候補は見つかりませんでした。")

    def _set_all_checked(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is not None:
                it.setCheckState(state)

    def get_selected_redactions(self):
        selected = []
        for r, entry in enumerate(self._items):
            it = self.table.item(r, 0)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                selected.append(entry)
        return selected, self.mode_combo.currentData()

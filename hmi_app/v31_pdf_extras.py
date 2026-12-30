"""PDF内文字検索バー＆個人情報・機密候補チェック（目隠し支援）機能"""

import re
from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
)
from hmi_app.helpers import _calc_pdf_page_pixel_size, create_progress_dialog
from hmi_app.icons import get_svg_icon
from hmi_app.theme import localize_button_box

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


def search_pdf_matches(pdf_doc, query, max_matches=500, progress_cb=None):
    """PDF全ページからqueryに一致する矩形群をレンダー倍率のQRectFで返す"""
    q = (query or "").strip()
    if pdf_doc is None or not q:
        return []
    results = []
    total_pages = len(pdf_doc)
    for page_idx in range(total_pages):
        if progress_cb is not None and progress_cb(page_idx, total_pages) is False:
            break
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


def detect_sensitive_items_in_pdf(pdf_doc, custom_keywords=None, max_items=300, progress_cb=None):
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

    total_pages = len(pdf_doc)
    for page_idx in range(total_pages):
        if progress_cb is not None and progress_cb(page_idx, total_pages) is False:
            break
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
    """PDF内の文字検索（Ctrl+F）用のスリムな検索バー（一覧ジャンプ・一括マーカー・一括目隠し対応）"""

    queryChanged = pyqtSignal(str)
    nextRequested = pyqtSignal()
    prevRequested = pyqtSignal()
    closeRequested = pyqtSignal()
    matchIndexSelected = pyqtSignal(int)
    highlightAllRequested = pyqtSignal()
    redactAllRequested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pdfSearchBar")
        self.setStyleSheet(
            "QFrame#pdfSearchBar { background-color: #F6F8FB; border-bottom: 1px solid #D4DCE5; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 6, 3)
        layout.setSpacing(5)

        ico_lbl = QLabel(self)
        ico_lbl.setPixmap(get_svg_icon("search", color="#163B65", size=14).pixmap(14, 14))
        ico_lbl.setStyleSheet("border: none;")
        layout.addWidget(ico_lbl)

        lbl = QLabel("PDF検索:", self)
        lbl.setStyleSheet("border: none; color: #163B65; font-size: 8.5pt; font-weight: bold;")
        layout.addWidget(lbl)

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("探したい文字を入力して Enter...")
        self.edit.setFixedWidth(220)
        self.edit.textChanged.connect(self.queryChanged.emit)
        self.edit.returnPressed.connect(self.nextRequested.emit)
        layout.addWidget(self.edit)

        self.count_lbl = QLabel("0 件", self)
        self.count_lbl.setMinimumWidth(56)
        self.count_lbl.setStyleSheet("border: none; color: #5E6B7D; font-size: 8.2pt;")
        layout.addWidget(self.count_lbl)

        prev_btn = QToolButton(self)
        prev_btn.setText("前へ")
        prev_btn.setIcon(get_svg_icon("chevron_left", size=12))
        prev_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        prev_btn.setToolTip("前の候補へ移動 (Shift+Enter)")
        prev_btn.clicked.connect(self.prevRequested.emit)
        layout.addWidget(prev_btn)
        self.prev_btn = prev_btn

        next_btn = QToolButton(self)
        next_btn.setText("次へ")
        next_btn.setIcon(get_svg_icon("chevron_right", size=12))
        next_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        next_btn.setToolTip("次の候補へ移動 (Enter)")
        next_btn.clicked.connect(self.nextRequested.emit)
        layout.addWidget(next_btn)
        self.next_btn = next_btn

        self.matches_menu = QMenu(self)
        self.matches_list_btn = QToolButton(self)
        self.matches_list_btn.setText("一覧 ▾")
        self.matches_list_btn.setIcon(get_svg_icon("list_ul", color="#163B65", size=13))
        self.matches_list_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.matches_list_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.matches_list_btn.setMenu(self.matches_menu)
        self.matches_list_btn.setToolTip("ページ別のヒット件数一覧から直接ジャンプ")
        self.matches_list_btn.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0px; }")
        self.matches_list_btn.setEnabled(False)
        layout.addWidget(self.matches_list_btn)

        self.highlight_all_btn = QToolButton(self)
        self.highlight_all_btn.setText("全マーカー")
        self.highlight_all_btn.setIcon(get_svg_icon("highlighter", color="#B7791F", size=13))
        self.highlight_all_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.highlight_all_btn.setToolTip("検索に一致した全箇所へ一括で蛍光マーカーを引きます")
        self.highlight_all_btn.clicked.connect(self.highlightAllRequested.emit)
        self.highlight_all_btn.setEnabled(False)
        layout.addWidget(self.highlight_all_btn)

        redact_menu = QMenu(self)
        act_mos = QAction("モザイクで一括目隠し", self)
        act_mos.triggered.connect(lambda: self.redactAllRequested.emit("mosaic"))
        act_blk = QAction("黒塗りで一括目隠し", self)
        act_blk.triggered.connect(lambda: self.redactAllRequested.emit("black"))
        act_wht = QAction("白塗りで一括目隠し", self)
        act_wht.triggered.connect(lambda: self.redactAllRequested.emit("white"))
        redact_menu.addAction(act_mos)
        redact_menu.addAction(act_blk)
        redact_menu.addAction(act_wht)

        self.redact_all_btn = QToolButton(self)
        self.redact_all_btn.setText("全目隠し ▾")
        self.redact_all_btn.setIcon(get_svg_icon("eye_off", color="#B71C1C", size=13))
        self.redact_all_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.redact_all_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.redact_all_btn.setMenu(redact_menu)
        self.redact_all_btn.setToolTip("検索に一致した全箇所をモザイク・黒塗り・白塗りで一括目隠しします")
        self.redact_all_btn.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0px; }")
        self.redact_all_btn.setEnabled(False)
        layout.addWidget(self.redact_all_btn)

        layout.addStretch(1)

        close_btn = QToolButton(self)
        close_btn.setText("×")
        close_btn.setToolTip("検索バーを閉じる (Esc)")
        close_btn.clicked.connect(self.closeRequested.emit)
        layout.addWidget(close_btn)
        self.close_btn = close_btn

        self.hide()

    def set_match_status(self, current_idx, total, matches=None):
        has_any = total > 0
        if not has_any:
            self.count_lbl.setText("0 件")
        else:
            self.count_lbl.setText(f"{current_idx + 1} / {total}")
        self.matches_list_btn.setEnabled(has_any)
        self.highlight_all_btn.setEnabled(has_any)
        self.redact_all_btn.setEnabled(has_any)
        if matches is not None:
            self.matches_menu.clear()
            by_page = {}
            for idx, (p_idx, _rc) in enumerate(matches):
                by_page.setdefault(p_idx, []).append(idx)
            for p_idx in sorted(by_page.keys()):
                idxs = by_page[p_idx]
                first_idx = idxs[0]
                act = QAction(f"ページ {p_idx + 1}（{len(idxs)} 件）", self.matches_menu)
                act.triggered.connect(lambda _c=False, mi=first_idx: self.matchIndexSelected.emit(mi))
                self.matches_menu.addAction(act)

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


class PdfTextSelectionBar(QFrame):
    """PDF文字選択（X）の直後に表示される1クリック注釈・コピー連携フローティングバー"""

    copyRequested = pyqtSignal()
    markerRequested = pyqtSignal()
    underlineRequested = pyqtSignal()
    strikeRequested = pyqtSignal()
    redactRequested = pyqtSignal(str)
    deleteRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pdfTextSelectionBar")
        self.setStyleSheet(
            "QFrame#pdfTextSelectionBar { background-color: #FFFFFF; border: 1px solid #9CB8D9; "
            "border-radius: 6px; }"
            "QFrame#pdfTextSelectionBar QToolButton { background-color: transparent; border: 1px solid transparent; "
            "border-radius: 4px; color: #1B2430; font-size: 8.1pt; font-weight: bold; padding: 3px 6px; min-height: 20px; }"
            "QFrame#pdfTextSelectionBar QToolButton:hover { background-color: #E8F1FA; border-color: #8FB5DE; color: #005FB8; }"
            "QFrame#pdfTextSelectionBar QToolButton:disabled { color: #9AA5B1; background-color: transparent; border-color: transparent; }"
            "QFrame#pdfTextSelectionBar QToolButton::menu-indicator { image: none; width: 0px; }"
        )
        hl = QHBoxLayout(self)
        hl.setContentsMargins(5, 3, 5, 3)
        hl.setSpacing(2)

        def _mk(text, icon_name, color, tip, slot):
            b = QToolButton(self)
            b.setText(text)
            b.setIcon(get_svg_icon(icon_name, color=color, disabled_color="#B4BDC7", size=13))
            b.setIconSize(QSize(13, 13))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(slot)
            hl.addWidget(b)
            return b

        self.copy_btn = _mk("コピー", "copy", "#005FB8", "選択文字をコピー (Ctrl+C)", self.copyRequested.emit)
        self.marker_btn = _mk("マーカー", "highlighter", "#B7791F", "選択箇所へ蛍光マーカーを引く", self.markerRequested.emit)
        self.underline_btn = _mk("下線", "underline", "#1E88E5", "選択箇所へ下線を引く", self.underlineRequested.emit)
        self.strike_btn = _mk("取消線", "strikethrough", "#C62828", "選択箇所へ取り消し線を引く", self.strikeRequested.emit)

        redact_menu = QMenu(self)
        a_mos = QAction("モザイクで目隠し", self)
        a_mos.triggered.connect(lambda: self.redactRequested.emit("mosaic"))
        a_blk = QAction("黒塗りで目隠し", self)
        a_blk.triggered.connect(lambda: self.redactRequested.emit("black"))
        a_wht = QAction("白塗りで目隠し", self)
        a_wht.triggered.connect(lambda: self.redactRequested.emit("white"))
        redact_menu.addAction(a_mos)
        redact_menu.addAction(a_blk)
        redact_menu.addAction(a_wht)

        redact_btn = QToolButton(self)
        redact_btn.setText("目隠し ▾")
        redact_btn.setIcon(get_svg_icon("eye_off", color="#B71C1C", size=13))
        redact_btn.setIconSize(QSize(13, 13))
        redact_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        redact_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        redact_btn.setMenu(redact_menu)
        redact_btn.setToolTip("選択箇所をモザイク・黒塗り・白塗りで目隠し")
        redact_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        hl.addWidget(redact_btn)
        self.redact_btn = redact_btn

        sep = QFrame(self)
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFixedWidth(1)
        sep.setFixedHeight(18)
        sep.setStyleSheet("background-color: #D8E0EA; border: none; margin: 0px 2px;")
        hl.addWidget(sep)

        self.delete_btn = _mk(
            "削除",
            "trash",
            "#C62828",
            "この選択範囲に削除できるマーカー・下線・取消線・目隠しはありません",
            self.deleteRequested.emit,
        )
        self.delete_btn.setEnabled(False)
        self.delete_btn.setCursor(Qt.CursorShape.ArrowCursor)

        self.hide()

    def set_delete_state(self, count, detail_text=""):
        enabled = int(count) > 0
        self.delete_btn.setEnabled(enabled)
        self.delete_btn.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)
        if enabled:
            detail = detail_text or f"{count} 件"
            self.delete_btn.setToolTip(f"選択箇所の注釈を削除（{detail} / Delete）")
        else:
            self.delete_btn.setToolTip("この選択範囲に削除できるマーカー・下線・取消線・目隠しはありません")

    def show_near_rect(self, anchor_rect):
        parent = self.parentWidget()
        if parent is None or anchor_rect is None or anchor_rect.isEmpty():
            self.hide()
            return
        self.adjustSize()
        bw, bh = self.width(), self.height()
        pw, ph = parent.width(), parent.height()
        x = round(anchor_rect.center().x() - bw * 0.5)
        x = max(8, min(max(8, pw - bw - 8), x))
        # 上側に余裕があれば選択文字の真上、なければ真下へ配置して文字を隠さない
        y = round(anchor_rect.top() - bh - 10)
        if y < 8:
            y = round(anchor_rect.bottom() + 10)
        if y + bh > ph - 8:
            y = max(8, ph - bh - 8)
        self.move(x, y)
        self.show()
        self.raise_()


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
        localize_button_box(buttons, ok_text="選択項目を目隠し", cancel_text="キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._scan()

    def _scan(self):
        kws = [x.strip() for x in self.kw_edit.text().replace("、", ",").split(",") if x.strip()]
        total_p = len(self._pdf_doc) if self._pdf_doc is not None else 0
        prog = create_progress_dialog(self, "スキャン中", "PDF内の個人情報・機密候補を検索しています...", total_p) if total_p >= 12 else None

        def _prog_cb(p_idx, tot):
            if prog is None:
                return True
            prog.setLabelText(f"PDF内をスキャン中... ({p_idx + 1} / {tot} ページ)")
            prog.setValue(p_idx)
            QApplication.processEvents()
            return not prog.wasCanceled()

        try:
            self._items = detect_sensitive_items_in_pdf(self._pdf_doc, custom_keywords=kws, progress_cb=_prog_cb)
        finally:
            if prog is not None:
                prog.close()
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

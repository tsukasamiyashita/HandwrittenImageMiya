"""右側の注釈一覧パネル（ジャンプ選択＆指摘リストのテキスト/CSV出力）"""

import csv
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
)
from PyQt6.QtGui import QGuiApplication


_TYPE_LABELS = {
    "text": "文字",
    "callout": "吹出",
    "stamp": "連番",
    "label_stamp": "スタンプ",
    "line": "直線",
    "arrow": "矢印",
    "curve_arrow": "カーブ矢印",
    "dimension": "寸法線",
    "rect": "四角",
    "ellipse": "楕円",
    "polygon": "多角形",
    "path": "線/図形",
    "pixmap": "画像/目隠し",
    "spotlight": "注目枠",
    "magnifier": "ルーペ",
    "pdf_marker": "PDFマーカー",
    "pdf_underline": "PDF下線",
    "pdf_strike": "PDF取消線",
    "pdf_redact": "PDF目隠し",
}


class AnnotationListPanel(QFrame):
    """全ページの注釈・コメント・連番を一覧表示し、クリックジャンプ＆CSV/テキスト出力できるパネル"""

    entryActivated = pyqtSignal(dict)
    closeRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(240)
        self.setStyleSheet(
            "AnnotationListPanel { background-color: #F7F9FC; border-left: 1px solid #D0D4DA; }"
        )
        self._entries = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame(self)
        header.setStyleSheet("QFrame { background-color: #FFFFFF; border-bottom: 1px solid #E0E4EA; }")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(8, 4, 4, 4)
        self.title_lbl = QLabel("注釈一覧 (0)", header)
        self.title_lbl.setStyleSheet("border: none; font-size: 9pt; font-weight: bold; color: #163B65;")
        btn_style = (
            "QToolButton { background: transparent; border: none; border-radius: 3px; "
            "color: #4A5568; font-size: 9.5pt; padding: 1px 4px; min-width: 22px; min-height: 20px; }"
            "QToolButton:hover { background-color: #E3EEF9; color: #005FB8; }"
        )
        refresh_btn = QToolButton(header)
        refresh_btn.setText("↻")
        refresh_btn.setToolTip("一覧を更新")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.setStyleSheet(btn_style)
        refresh_btn.clicked.connect(self._emit_refresh_placeholder)
        self.refresh_btn = refresh_btn
        close_btn = QToolButton(header)
        close_btn.setText("×")
        close_btn.setToolTip("注釈一覧パネルを隠す")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(btn_style)
        close_btn.clicked.connect(self.closeRequested.emit)
        hl.addWidget(self.title_lbl, 1)
        hl.addWidget(refresh_btn)
        hl.addWidget(close_btn)
        self.header_frame = header
        self.close_btn = close_btn
        layout.addWidget(header)

        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText("絞り込み...")
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.filter_edit.setStyleSheet("QLineEdit { margin: 4px 6px; padding: 2px 5px; font-size: 8.3pt; }")
        layout.addWidget(self.filter_edit)

        self.list_widget = QListWidget(self)
        self.list_widget.setStyleSheet(
            "QListWidget { background-color: #FFFFFF; border: none; outline: none; font-size: 8.3pt; }"
            "QListWidget::item { padding: 5px 6px; border-bottom: 1px solid #EEF1F5; }"
            "QListWidget::item:selected { background-color: #DCEBFA; color: #0E4278; font-weight: bold; }"
        )
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self.list_widget, 1)

        footer = QFrame(self)
        footer.setStyleSheet("QFrame { background-color: #FFFFFF; border-top: 1px solid #E0E4EA; }")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(6, 5, 6, 5)
        fl.setSpacing(4)
        copy_btn = QPushButton("📋 コピー", footer)
        copy_btn.setToolTip("一覧をテキスト形式でクリップボードへコピー")
        copy_btn.setStyleSheet("QPushButton { padding: 3px 6px; min-width: 0px; font-size: 8pt; }")
        copy_btn.clicked.connect(self.copy_as_text)
        self.copy_btn = copy_btn
        csv_btn = QPushButton("📄 CSV保存", footer)
        csv_btn.setToolTip("一覧をExcel対応CSV(UTF-8 BOM付)として保存")
        csv_btn.setStyleSheet("QPushButton { padding: 3px 6px; min-width: 0px; font-size: 8pt; }")
        csv_btn.clicked.connect(self.export_as_csv)
        self.csv_btn = csv_btn
        fl.addWidget(copy_btn, 1)
        fl.addWidget(csv_btn, 1)
        self.footer_frame = footer
        layout.addWidget(footer)

    def _emit_refresh_placeholder(self):
        pass

    def set_entries(self, entries):
        """entries: list of dicts {page: int, type: str, summary: str, item_ref: object|None, scene_pos: QPointF|None}"""
        self._entries = list(entries or [])
        self._apply_filter(self.filter_edit.text())

    def _apply_filter(self, query):
        q = (query or "").strip().lower()
        self.list_widget.clear()
        shown = 0
        for entry in self._entries:
            t_lbl = _TYPE_LABELS.get(entry.get("type", ""), entry.get("type", "注釈"))
            summary = entry.get("summary", "") or ""
            page_txt = f"P{entry.get('page', 0) + 1}"
            line = f"[{page_txt} / {t_lbl}] {summary}".strip()
            if q and q not in line.lower():
                continue
            it = QListWidgetItem(line)
            it.setData(Qt.ItemDataRole.UserRole, entry)
            it.setToolTip(line)
            self.list_widget.addItem(it)
            shown += 1
        self.title_lbl.setText(f"注釈一覧 ({shown})")

    def _on_item_clicked(self, item):
        entry = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(entry, dict):
            self.entryActivated.emit(entry)

    def format_as_text(self):
        lines = []
        for entry in self._entries:
            t_lbl = _TYPE_LABELS.get(entry.get("type", ""), entry.get("type", "注釈"))
            summary = (entry.get("summary", "") or "").replace("\n", " ")
            lines.append(f"P{entry.get('page', 0) + 1}\t{t_lbl}\t{summary}")
        return "\n".join(lines)

    def copy_as_text(self):
        if not self._entries:
            QMessageBox.information(self, "案内", "コピーする注釈がありません。")
            return
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(self.format_as_text())

    def export_as_csv(self):
        if not self._entries:
            QMessageBox.information(self, "案内", "書き出す注釈がありません。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "注釈一覧をCSV保存", "annotations_list.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["ページ", "種別", "内容"])
                for entry in self._entries:
                    t_lbl = _TYPE_LABELS.get(entry.get("type", ""), entry.get("type", "注釈"))
                    writer.writerow([entry.get("page", 0) + 1, t_lbl, entry.get("summary", "") or ""])
        except Exception as e:
            QMessageBox.warning(self, "保存エラー", f"CSVファイルを保存できませんでした。\n{e}")

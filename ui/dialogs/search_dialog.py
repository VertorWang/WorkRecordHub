"""全文搜索对话框：输入关键字 → 结果显示文件/行号/内容，双击用编辑器打开。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QAbstractItemView,
)

from config.i18n import I18n
from core import note_ops
from core.search_ops import search


class SearchDialog(QDialog):
    """全局文本搜索。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(I18n.tr("search.title"))
        self.resize(900, 560)
        self._results = []

        layout = QVBoxLayout(self)

        row = QHBoxLayout()
        self.ed_keyword = QLineEdit()
        self.ed_keyword.setPlaceholderText(I18n.tr("search.placeholder"))
        self.btn_search = QPushButton(I18n.tr("search.button"))
        self.btn_search.setDefault(True)
        row.addWidget(self.ed_keyword, 1)
        row.addWidget(self.btn_search)
        layout.addLayout(row)

        self.lbl_result = QLabel("")
        layout.addWidget(self.lbl_result)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([
            I18n.tr("search.col.file"),
            I18n.tr("search.col.line"),
            I18n.tr("search.col.content"),
        ])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 300)
        layout.addWidget(self.table)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton(I18n.tr("config.button.cancel"))
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.btn_search.clicked.connect(self._on_search)
        self.ed_keyword.returnPressed.connect(self._on_search)
        self.table.cellDoubleClicked.connect(self._on_open)

    def _on_search(self):
        keyword = self.ed_keyword.text().strip()
        if not keyword:
            self._results = []
            self.table.setRowCount(0)
            self.lbl_result.setText("")
            return

        self._results = search(keyword)
        self.table.setRowCount(len(self._results))
        for i, r in enumerate(self._results):
            file_item = QTableWidgetItem(f"{r['label']}/{r['rel']}")
            file_item.setToolTip(r["path"])
            self.table.setItem(i, 0, file_item)
            line_item = QTableWidgetItem(str(r["line"]))
            line_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(i, 1, line_item)
            self.table.setItem(i, 2, QTableWidgetItem(r["text"]))

        if self._results:
            self.lbl_result.setText(
                I18n.tr("search.result_count", count=len(self._results)))
        else:
            self.lbl_result.setText(I18n.tr("search.empty"))

    def _on_open(self, row: int, _column: int):
        if not (0 <= row < len(self._results)):
            return
        path = self._results[row]["path"]
        if not note_ops.open_in_editor(path):
            QMessageBox.warning(self, I18n.tr("error.title"),
                                I18n.tr("editor.not_configured"))

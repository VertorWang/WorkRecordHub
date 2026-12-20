"""发布周报页：日报汇总、AI 生成、可编辑预览与正式发布。"""
import os
from datetime import date

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from core import note_ops
from core.ai_weekly import generate_weekly_report
from core.weekly_ops import (
    create_or_update_weekly, get_daily_summary, get_manual_notes,
    publish_target_path, publish_weekly, set_manual_notes, weekly_path_for,
)
from ui.components import Card, PageHeader, show_toast


class _AIWorker(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, records: str, friday: date):
        super().__init__()
        self._records = records
        self._friday = friday

    def run(self):
        try:
            self.succeeded.emit(generate_weekly_report(self._records, self._friday))
        except Exception as exc:
            self.failed.emit(str(exc))


class PublishPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker = None
        self._selected_friday = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(16)
        root.addWidget(PageHeader(
            I18n.tr("weekly.page.title"), I18n.tr("weekly.page.subtitle")
        ))

        week_row = QHBoxLayout()
        week_row.setSpacing(8)
        week_row.addWidget(QLabel(I18n.tr("weekly.page.week")))
        self.week_combo = QComboBox()
        self.week_combo.setMinimumWidth(220)
        self.week_combo.activated.connect(self._on_week_selected)
        week_row.addWidget(self.week_combo)
        self.refresh_btn = QPushButton(I18n.tr("weekly.page.refresh"))
        self.refresh_btn.setProperty("role", "ghost")
        self.refresh_btn.clicked.connect(self._refresh_daily)
        week_row.addWidget(self.refresh_btn)
        self.open_btn = QPushButton(I18n.tr("weekly.page.open"))
        self.open_btn.setProperty("role", "ghost")
        self.open_btn.clicked.connect(self._open_weekly)
        week_row.addWidget(self.open_btn)
        week_row.addStretch()
        root.addLayout(week_row)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        daily_card = Card(I18n.tr("weekly.page.daily_title"))
        self.daily_edit = QPlainTextEdit()
        self.daily_edit.setReadOnly(True)
        self.daily_edit.setPlaceholderText(I18n.tr("weekly.page.daily_placeholder"))
        daily_card.body.addWidget(self.daily_edit)
        splitter.addWidget(daily_card)

        notes_card = Card(I18n.tr("weekly.page.notes_title"))
        self.ai_btn = QPushButton(I18n.tr("weekly.page.ai_generate"))
        self.ai_btn.clicked.connect(self._generate_ai)
        notes_card.add_header_action(self.ai_btn)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText(I18n.tr("weekly.page.notes_placeholder"))
        notes_card.body.addWidget(self.notes_edit)
        splitter.addWidget(notes_card)
        splitter.setSizes([480, 480])
        root.addWidget(splitter, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.status_label = QLabel()
        self.status_label.setObjectName("Muted")
        footer.addWidget(self.status_label, 1)
        self.save_btn = QPushButton(I18n.tr("weekly.page.save"))
        self.save_btn.clicked.connect(lambda: self._save_notes())
        footer.addWidget(self.save_btn)
        self.publish_btn = QPushButton(I18n.tr("weekly.page.publish"))
        self.publish_btn.setProperty("role", "primary")
        self.publish_btn.clicked.connect(self._publish)
        footer.addWidget(self.publish_btn)
        root.addLayout(footer)

        self._reload_weeks()
        self._load_selected_week()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if self._worker is not None:
            return
        self._reload_weeks()
        if self.notes_edit.document().isModified():
            path = weekly_path_for(self._selected_friday)
            if os.path.exists(path):
                self.daily_edit.setPlainText(get_daily_summary(path))
        else:
            self._load_selected_week()

    def _reload_weeks(self):
        from ui.dialogs.weekly_dialogs import _week_choices

        previous = self._selected_friday
        self.week_combo.blockSignals(True)
        self.week_combo.clear()
        for friday in _week_choices():
            week = int(friday.strftime("%W"))
            self.week_combo.addItem(f"{friday.isoformat()}  ·  W{week}", friday)
        index = self.week_combo.findData(previous) if previous else 0
        self.week_combo.setCurrentIndex(index if index >= 0 else 0)
        self._selected_friday = self.week_combo.currentData()
        self.week_combo.blockSignals(False)

    def _on_week_selected(self, index: int):
        selected = self.week_combo.itemData(index)
        if selected == self._selected_friday:
            return
        previous = self._selected_friday
        if not self._confirm_unsaved():
            self.week_combo.blockSignals(True)
            self.week_combo.setCurrentIndex(self.week_combo.findData(previous))
            self.week_combo.blockSignals(False)
            return
        self._selected_friday = selected
        self._load_selected_week()

    def _confirm_unsaved(self) -> bool:
        if not self.notes_edit.document().isModified():
            return True
        reply = QMessageBox.question(
            self,
            I18n.tr("weekly.page.unsaved_title"),
            I18n.tr("weekly.page.unsaved_confirm"),
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if reply == QMessageBox.Save:
            return self._save_notes()
        return reply == QMessageBox.Discard

    def _load_selected_week(self):
        if self._selected_friday is None:
            return
        path = weekly_path_for(self._selected_friday)
        if os.path.exists(path):
            self.daily_edit.setPlainText(get_daily_summary(path))
            self.notes_edit.setPlainText(get_manual_notes(path))
            self._set_status(I18n.tr("weekly.page.loaded", name=os.path.basename(path)))
        else:
            self.daily_edit.clear()
            self.notes_edit.clear()
            self._set_status(I18n.tr("weekly.page.missing"))
        self.notes_edit.document().setModified(False)

    def _refresh_daily(self) -> bool:
        if self._selected_friday is None:
            return False
        try:
            path = create_or_update_weekly(self._selected_friday)
            self.daily_edit.setPlainText(get_daily_summary(path))
            self._set_status(I18n.tr("weekly.page.refreshed"))
            return True
        except Exception as exc:
            self._show_error(str(exc))
            return False

    def _open_weekly(self):
        if not self._refresh_daily():
            return
        path = weekly_path_for(self._selected_friday)
        if not note_ops.open_in_editor(path):
            self._show_error(I18n.tr("today.error.no_editor"))

    def _generate_ai(self):
        if self._worker is not None:
            return
        if self.notes_edit.toPlainText().strip():
            reply = QMessageBox.question(
                self,
                I18n.tr("weekly.page.ai_generate"),
                I18n.tr("weekly.page.confirm_ai_replace"),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
        if not self._refresh_daily():
            return
        records = self.daily_edit.toPlainText().strip()
        if not records:
            self._show_error(I18n.tr("weekly.no_daily"))
            return

        self._set_busy(True)
        self._set_status(I18n.tr("weekly.page.generating"))
        worker = _AIWorker(records, self._selected_friday)
        self._worker = worker
        worker.succeeded.connect(self._on_ai_succeeded)
        worker.failed.connect(self._on_ai_failed)
        worker.finished.connect(self._on_ai_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_ai_succeeded(self, content: str):
        self.notes_edit.setPlainText(content)
        self.notes_edit.document().setModified(True)
        self._set_status(I18n.tr("weekly.page.generated"))
        show_toast(self, I18n.tr("weekly.page.generated"))

    def _on_ai_failed(self, message: str):
        self._set_status(I18n.tr("weekly.page.failed"))
        QMessageBox.warning(
            self, I18n.tr("weekly.page.ai_failed_title"), message
        )

    def _on_ai_finished(self):
        self._worker = None
        self._set_busy(False)

    def _set_busy(self, busy: bool):
        for widget in (
            self.week_combo, self.refresh_btn, self.open_btn, self.ai_btn,
            self.save_btn, self.publish_btn,
        ):
            widget.setEnabled(not busy)
        self.notes_edit.setReadOnly(busy)

    def _save_notes(self, notify: bool = True) -> bool:
        if self._selected_friday is None:
            return False
        try:
            path = create_or_update_weekly(self._selected_friday)
            set_manual_notes(path, self.notes_edit.toPlainText())
            self.notes_edit.document().setModified(False)
            self._set_status(I18n.tr("weekly.page.saved"))
            if notify:
                show_toast(self, I18n.tr("weekly.page.saved"))
            return True
        except Exception as exc:
            self._show_error(str(exc))
            return False

    def _publish(self):
        if self._selected_friday is None or self._worker is not None:
            return
        if not self.notes_edit.toPlainText().strip():
            reply = QMessageBox.question(
                self,
                I18n.tr("weekly.page.publish"),
                I18n.tr("weekly.page.empty_action"),
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Cancel:
                return
            if reply == QMessageBox.Yes:
                self._generate_ai()
                return

        try:
            out_path = publish_target_path(self._selected_friday)
        except Exception as exc:
            self._show_error(str(exc))
            return
        if os.path.exists(out_path):
            reply = QMessageBox.question(
                self,
                I18n.tr("weekly.page.publish"),
                I18n.tr("weekly.confirm_overwrite", name=os.path.basename(out_path)),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
        if not self._save_notes(notify=False):
            return
        try:
            out_path = publish_weekly(
                weekly_path_for(self._selected_friday), self._selected_friday
            )
            message = I18n.tr("weekly.published", name=os.path.basename(out_path))
            self._set_status(message)
            show_toast(self, message)
        except Exception as exc:
            self._show_error(I18n.tr("weekly.publish_failed", error=str(exc)))

    def save_state(self):
        """语言切换重建页面前保留正在编辑的正文。"""
        if self._worker is None and self.notes_edit.document().isModified():
            self._save_notes(notify=False)

    def _set_status(self, text: str):
        self.status_label.setText(text)
        self.status_label.setToolTip(text)

    def _show_error(self, message: str):
        QMessageBox.warning(self, I18n.tr("error.title"), message)

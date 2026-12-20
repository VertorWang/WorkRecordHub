"""统一搜索页：本周任务 + 笔记标题 + 笔记内容命中，输入即搜。"""
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from config.settings import AppSettings
from core import note_ops
from core.search_ops import search as full_text_search
from core.task_manager import current_week_task_path
from services.task_service import TaskService
from ui.components import (
    Card, ClickableFrame, ElidedLabel, EmptyState, PageHeader, Pill,
)

_STATUS_TONE = {
    "⏳": "warning", "🔵": "brand", "⏸": "neutral",
    "🔴": "danger", "✅": "success", "❌": "neutral",
}
_STATUS_KEYS = {
    "⏳": "todo", "🔵": "doing", "⏸": "pause",
    "🔴": "blocked", "✅": "done", "❌": "canceled",
}
_PRIORITY_TONE = {"P0": "danger", "P1": "warning", "P2": "brand"}
_KIND_KEYS = {
    "daily": "note.kind.daily", "weekly": "note.kind.weekly",
    "meeting": "note.kind.meeting", "bug": "note.kind.bug",
    "project": "note.kind.project",
}


class SearchPage(QWidget):
    """任务与笔记的统一搜索。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._service = TaskService.instance()
        self._s = AppSettings()
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(260)
        self._debounce.timeout.connect(self._run_search)
        self._initial_keyword = str(self._s.get("ui.search.keyword", ""))
        self._build_ui()
        self._service.changed.connect(self._run_search)

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)

        header = PageHeader(I18n.tr("search.page.title"), I18n.tr("search.page.subtitle"))
        full_btn = QPushButton(I18n.tr("search.page.open_full"))
        full_btn.setProperty("role", "ghost")
        full_btn.clicked.connect(self._open_full_search)
        header.add_action(full_btn)
        root.addWidget(header)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._input = QLineEdit()
        self._input.setPlaceholderText(I18n.tr("search.page.placeholder"))
        self._input.setClearButtonEnabled(True)
        self._input.setMinimumHeight(36)
        self._input.textChanged.connect(self._on_text_changed)
        self._input.returnPressed.connect(self._run_search)
        row.addWidget(self._input, 1)
        root.addLayout(row)

        self._summary = QLabel(I18n.tr("search.page.hint"))
        self._summary.setObjectName("Muted")
        root.addWidget(self._summary)

        self._scroll = QScrollArea()
        self._scroll.setObjectName("PageScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(self._scroll, 1)

        if self._initial_keyword:
            self._input.blockSignals(True)
            self._input.setText(self._initial_keyword)
            self._input.blockSignals(False)
            self._run_search()
        else:
            self._render_idle()

    # ------------------------------------------------------------------
    # 搜索
    # ------------------------------------------------------------------
    def refresh(self):
        self._run_search()

    def apply_theme(self):
        self._run_search()

    def hideEvent(self, event):  # noqa: N802
        super().hideEvent(event)
        self.save_state()

    def save_state(self):
        """记住搜索关键字，语言切换重建页面后恢复。"""
        self._s.set("ui.search.keyword", self._input.text())
        self._s.save()

    def _on_text_changed(self, _text: str):
        self._debounce.start()

    def _run_search(self):
        self._debounce.stop()
        keyword = self._input.text().strip()
        if not keyword:
            self._summary.setText(I18n.tr("search.page.hint"))
            self._render_idle()
            return

        needle = keyword.lower()
        tasks = [
            task for task in self._service.all_tasks()
            if needle in " ".join((
                task.get("name", ""), task.get("tags", ""), task.get("remark", ""),
            )).lower()
        ][:20]
        notes = [
            note for note in self._service.recent_notes(None, 300)
            if needle in (note.get("title") or "").lower()
        ][:20]
        try:
            hits = full_text_search(keyword, limit=50)
        except Exception:
            hits = []

        total = len(tasks) + len(notes) + len(hits)
        self._summary.setText(I18n.tr("search.page.count", count=total))
        self._render_results(tasks, notes, hits)

    # ------------------------------------------------------------------
    # 结果
    # ------------------------------------------------------------------
    def _render_idle(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch()
        layout.addWidget(EmptyState(
            "search", I18n.tr("search.page.idle"), I18n.tr("search.page.idle_hint")
        ))
        layout.addStretch()
        self._scroll.setWidget(page)

    def _render_results(self, tasks: list, notes: list, hits: list):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        if tasks:
            card = Card(I18n.tr("search.page.tasks"))
            for task in tasks:
                card.body.addWidget(self._task_row(task))
            layout.addWidget(card)

        if notes:
            card = Card(I18n.tr("search.page.notes"))
            for note in notes:
                card.body.addWidget(self._note_row(note))
            layout.addWidget(card)

        if hits:
            card = Card(I18n.tr("search.page.content"))
            for hit in hits:
                card.body.addWidget(self._hit_row(hit))
            layout.addWidget(card)

        if not (tasks or notes or hits):
            layout.addStretch()
            layout.addWidget(EmptyState("search", I18n.tr("search.page.none")))
            layout.addStretch()
        else:
            layout.addStretch()
        self._scroll.setWidget(page)

    def _task_row(self, task: dict) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        status = task.get("status", "⏳")
        layout.addWidget(Pill(
            I18n.tr("task.status." + _STATUS_KEYS.get(status, "todo")),
            _STATUS_TONE.get(status, "neutral"),
        ))
        priority = (task.get("priority") or "").strip().upper()
        if priority:
            layout.addWidget(Pill(priority, _PRIORITY_TONE.get(priority, "neutral")))

        name = ElidedLabel(task.get("name") or I18n.tr("task.unnamed"))
        name.setObjectName("TaskName")
        layout.addWidget(name, 1)

        week = task.get("week", "")
        if week and task.get("path") != current_week_task_path():
            layout.addWidget(Pill(week, "neutral"))
        if task.get("deadline"):
            layout.addWidget(Pill(task["deadline"], "neutral"))
        row.clicked.connect(lambda t=task: self._open_task(t))
        return row

    def _note_row(self, note: dict) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        layout.addWidget(Pill(I18n.tr(_KIND_KEYS.get(note.get("kind"), "note.kind.daily")),
                              "brand"))
        title = ElidedLabel(note.get("title") or "")
        title.setObjectName("TaskName")
        title.setToolTip(note.get("path", ""))
        layout.addWidget(title, 1)

        modified = datetime.fromtimestamp(note.get("mtime_ns", 0) / 1e9)
        layout.addWidget(_muted(modified.strftime("%m-%d %H:%M")))

        path = note.get("path", "")
        row.clicked.connect(lambda p=path: self._open_note(p))
        return row

    def _hit_row(self, hit: dict) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        source = ElidedLabel(f"{hit.get('label', '')}/{hit.get('rel', '')}")
        source.setObjectName("Muted")
        source.setMinimumWidth(120)
        source.setMaximumWidth(220)
        source.setToolTip(hit.get("path", ""))
        layout.addWidget(source)

        layout.addWidget(Pill(f"L{hit.get('line', 0)}", "neutral"))

        text = ElidedLabel(hit.get("text", ""))
        layout.addWidget(text, 1)

        path = hit.get("path", "")
        row.clicked.connect(lambda p=path: self._open_note(p))
        return row

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def _open_task(self, task: dict):
        window = self.window()
        if not hasattr(window, "navigate"):
            return
        window.navigate("tasks")
        page = window.page("tasks") if hasattr(window, "page") else None
        if page is not None and hasattr(page, "open_task"):
            page.open_task(task)

    def _open_note(self, path: str):
        if note_ops.open_in_editor(path):
            return
        QMessageBox.warning(self, I18n.tr("error.title"),
                            I18n.tr("today.error.no_editor"))

    def _open_full_search(self):
        from ui.dialogs.search_dialog import SearchDialog
        SearchDialog(self.window()).exec()


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    return label

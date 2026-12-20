"""日历页：按月查看跨周任务截止与当天笔记。"""
from datetime import date, datetime

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor, QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget, QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from core import note_ops
from services.task_service import TaskService
from ui import theme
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
_CLOSED = ("✅", "❌")
_KIND_KEYS = {
    "daily": "note.kind.daily", "weekly": "note.kind.weekly",
    "meeting": "note.kind.meeting", "bug": "note.kind.bug",
    "project": "note.kind.project",
}


def _parse_date(value: str):
    text = (value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _note_date(note: dict):
    """笔记所属日期：优先文件名中的日期，其次修改时间。"""
    title = note.get("title") or ""
    kind = note.get("kind")
    try:
        if kind in ("daily", "weekly"):
            return date.fromisoformat(title[:10])
        if kind in ("meeting", "bug"):
            return datetime.strptime(title.split("-", 1)[1][:8], "%Y%m%d").date()
        if kind == "project":
            return datetime.strptime(title.split("-", 1)[1][:8], "%Y%m%d").date()
    except (ValueError, IndexError):
        pass
    mtime = note.get("mtime_ns")
    if mtime:
        return datetime.fromtimestamp(mtime / 1e9).date()
    return None


def _clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class CalendarPage(QScrollArea):
    """任务截止与笔记的月视图。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PageScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._selected = date.today()
        self._tasks = []
        self._by_task_date = {}
        self._by_note_date = {}
        self._day_layout = None
        self._calendar = None
        self.setWidget(self._build_content())
        TaskService.instance().changed.connect(self.refresh)

    def refresh(self):
        if self._calendar is not None:
            selected = self._calendar.selectedDate()
            if selected.isValid():
                self._selected = selected.toPython()
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        self.setWidget(self._build_content())

    def apply_theme(self):
        self.refresh()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if self._calendar is not None:
            self._calendar.setSelectedDate(QDate.currentDate())

    # ------------------------------------------------------------------
    # 数据
    # ------------------------------------------------------------------
    def _load_data(self):
        tasks = TaskService.instance().all_tasks()
        seen = set()
        deduped = []
        for task in tasks:
            key = (task.get("name"), task.get("create_time"), task.get("deadline"))
            if key in seen:
                continue
            seen.add(key)
            deduped.append(task)
        self._tasks = deduped

        by_task_date = {}
        for task in deduped:
            deadline = _parse_date(task.get("deadline", ""))
            if deadline:
                by_task_date.setdefault(deadline, []).append(task)
        self._by_task_date = by_task_date

        by_note_date = {}
        for note in TaskService.instance().recent_notes(None, 1000):
            note_day = _note_date(note)
            if note_day:
                by_note_date.setdefault(note_day, []).append(note)
        self._by_note_date = by_note_date

    # ------------------------------------------------------------------
    # 布局
    # ------------------------------------------------------------------
    def _build_content(self) -> QWidget:
        self._load_data()
        today = date.today()

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(20)

        header = PageHeader(I18n.tr("calendar.page.title"),
                            I18n.tr("calendar.page.subtitle"))
        today_btn = QPushButton(I18n.tr("calendar.page.today"))
        today_btn.clicked.connect(self._go_today)
        refresh_btn = QPushButton(I18n.tr("calendar.page.refresh"))
        refresh_btn.setProperty("role", "ghost")
        refresh_btn.clicked.connect(self.refresh)
        header.add_action(refresh_btn)
        header.add_action(today_btn)
        root.addWidget(header)

        body = QHBoxLayout()
        body.setSpacing(16)

        cal_card = Card(I18n.tr("calendar.page.month_title"))
        calendar = QCalendarWidget()
        calendar.setGridVisible(False)
        calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        if self._selected:
            calendar.setSelectedDate(QDate(self._selected.year,
                                           self._selected.month,
                                           self._selected.day))
        calendar.selectionChanged.connect(self._on_selection_changed)
        cal_card.body.addWidget(calendar)
        self._calendar = calendar
        self._apply_marks()
        body.addWidget(cal_card, 3)

        right = QWidget()
        self._day_layout = QVBoxLayout(right)
        self._day_layout.setContentsMargins(0, 0, 0, 0)
        self._day_layout.setSpacing(16)
        body.addWidget(right, 2)

        root.addLayout(body, 1)
        hint = QLabel(I18n.tr("calendar.page.hint"))
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._render_day()
        return content

    def _apply_marks(self):
        for task_day, items in self._by_task_date.items():
            note_count = len(self._by_note_date.get(task_day, []))
            open_overdue = any(
                t.get("status") not in _CLOSED and task_day < date.today()
                for t in items
            )
            all_done = all(t.get("status") in _CLOSED for t in items)
            if open_overdue:
                bg, fg = "danger_soft", "danger"
            elif all_done:
                bg, fg = "success_soft", "success"
            else:
                bg, fg = "brand_soft", "brand_text"
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(theme.color(bg)))
            fmt.setForeground(QColor(theme.color(fg)))
            fmt.setFontWeight(600)
            fmt.setToolTip(I18n.tr("calendar.page.tooltip",
                                   tasks=len(items), notes=note_count))
            self._calendar.setDateTextFormat(task_day, fmt)

        for note_day in self._by_note_date:
            if note_day in self._by_task_date:
                continue
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(theme.color("text_muted")))
            fmt.setFontUnderline(True)
            fmt.setToolTip(I18n.tr("calendar.page.tooltip",
                                   tasks=0, notes=len(self._by_note_date[note_day])))
            self._calendar.setDateTextFormat(note_day, fmt)

    def _render_day(self):
        if self._day_layout is None:
            return
        _clear_layout(self._day_layout)
        self._day_layout.addWidget(self._tasks_card(self._selected))
        self._day_layout.addWidget(self._notes_card(self._selected))
        self._day_layout.addStretch()

    # ------------------------------------------------------------------
    # 卡片
    # ------------------------------------------------------------------
    def _tasks_card(self, day: date) -> Card:
        card = Card(I18n.tr("calendar.page.tasks_title", date=day.isoformat()))
        items = self._by_task_date.get(day, [])
        if not items:
            card.body.addWidget(EmptyState("tasks", I18n.tr("calendar.page.no_tasks")))
            return card
        for task in items:
            card.body.addWidget(self._task_row(task))
        return card

    def _notes_card(self, day: date) -> Card:
        card = Card(I18n.tr("calendar.page.notes_title", date=day.isoformat()))
        items = self._by_note_date.get(day, [])
        if not items:
            card.body.addWidget(EmptyState("book", I18n.tr("calendar.page.no_notes")))
            return card
        for note in items:
            card.body.addWidget(self._note_row(note))
        return card

    def _task_row(self, task: dict) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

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

        if task.get("tags"):
            tags = QLabel(task["tags"])
            tags.setObjectName("Muted")
            layout.addWidget(tags)

        row.clicked.connect(lambda t=task: self._edit_task(t))
        return row

    def _note_row(self, note: dict) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        layout.addWidget(Pill(
            I18n.tr(_KIND_KEYS.get(note.get("kind"), "note.kind.daily")), "brand"
        ))
        title = ElidedLabel(note.get("title") or "")
        title.setObjectName("TaskName")
        title.setToolTip(note.get("path", ""))
        layout.addWidget(title, 1)

        path = note.get("path", "")
        row.clicked.connect(lambda p=path: self._open_note(p))
        return row

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def _on_selection_changed(self):
        selected = self._calendar.selectedDate()
        if selected.isValid():
            self._selected = selected.toPython()
        self._render_day()

    def _go_today(self):
        self._calendar.setSelectedDate(QDate.currentDate())

    def _edit_task(self, task: dict):
        """历史周任务直接打开编辑框；缺少文件信息时回退任务页按名称筛选。"""
        path = task.get("path")
        index = task.get("_index")
        if not path or index is None:
            self._focus_task(task)
            return
        from ui.dialogs.task_dialogs import TaskEditDialog
        dialog = TaskEditDialog("update", task=task, parent=self.window())
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            TaskService.instance().update(index, path=path, **dialog.result_data)
        except Exception as exc:
            QMessageBox.warning(self, I18n.tr("error.title"), str(exc))

    def _focus_task(self, task: dict):
        window = self.window()
        if not hasattr(window, "navigate"):
            return
        window.navigate("tasks")
        page = window.page("tasks") if hasattr(window, "page") else None
        if page is not None and hasattr(page, "focus_task"):
            page.focus_task(task.get("name", ""))

    def _open_note(self, path: str):
        if note_ops.open_in_editor(path):
            return
        QMessageBox.warning(self, I18n.tr("error.title"),
                            I18n.tr("today.error.no_editor"))

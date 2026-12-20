"""今日页：今天要推进的任务、本周进度与最近笔记。"""
import os
from datetime import date, datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from config.settings import AppSettings
from core import note_ops
from core.task_manager import priority_rank
from services.task_service import TaskService
from ui.components import (
    Card, ClickableFrame, ElidedLabel, EmptyState, PageHeader, Pill, StatTile,
)

_STATUS = {
    "⏳": ("task.status.todo", "warning"),
    "🔵": ("task.status.doing", "brand"),
    "⏸": ("task.status.pause", "neutral"),
    "🔴": ("task.status.blocked", "danger"),
    "✅": ("task.status.done", "success"),
    "❌": ("task.status.canceled", "neutral"),
}
_TODO_STATUSES = {"⏳", "🔵", "🔴"}
_PRIORITY_TONE = {"P0": "danger", "P1": "warning", "P2": "brand"}
_RECENT_KINDS = [
    ("daily", "note.kind.daily"),
    ("weekly", "note.kind.weekly"),
    ("meeting", "note.kind.meeting"),
    ("bug", "note.kind.bug"),
    ("project", "note.kind.project"),
]
_WEEKDAYS = [
    "today.weekday.mon", "today.weekday.tue", "today.weekday.wed",
    "today.weekday.thu", "today.weekday.fri", "today.weekday.sat",
    "today.weekday.sun",
]


def _parse_deadline(value: str):
    text = (value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


class TodayPage(QScrollArea):
    """主窗口的默认页面。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PageScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWidget(self._build_content())
        TaskService.instance().changed.connect(self.refresh)

    def refresh(self):
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        self.setWidget(self._build_content())

    def apply_theme(self):
        self.refresh()

    # ------------------------------------------------------------------
    # 数据
    # ------------------------------------------------------------------
    @staticmethod
    def _tasks() -> list:
        return TaskService.instance().list_tasks()

    @staticmethod
    def _recent_notes(limit: int = 5) -> list:
        settings = AppSettings()
        base = settings.get("paths.base", "")
        if not base:
            return []
        subdirs = settings.get("paths.subdirs", {}) or {}
        items = []
        for key, label_key in _RECENT_KINDS:
            folder = os.path.join(base, subdirs.get(key, key.capitalize()))
            if not os.path.isdir(folder):
                continue
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for name in names:
                if not name.lower().endswith(".md"):
                    continue
                path = os.path.join(folder, name)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                items.append({"path": path, "label_key": label_key, "mtime": mtime})
        items.sort(key=lambda item: item["mtime"], reverse=True)
        return items[:limit]

    # ------------------------------------------------------------------
    # 布局
    # ------------------------------------------------------------------
    def _build_content(self) -> QWidget:
        today = date.today()
        tasks = self._tasks()
        todo = [t for t in tasks if t.get("status") in _TODO_STATUSES]
        deadline_map = {id(t): _parse_deadline(t.get("deadline", "")) for t in todo}
        overdue = [t for t in todo if deadline_map[id(t)] and deadline_map[id(t)] < today]
        due_today = [t for t in todo if deadline_map[id(t)] == today]
        doing = [t for t in tasks if t.get("status") == "🔵"]
        done = [t for t in tasks if t.get("status") == "✅"]
        total = len([t for t in tasks if t.get("status") != "❌"])

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(20)

        header = PageHeader(self._greeting(), self._subtitle(today))
        btn_new_task = QPushButton(I18n.tr("today.action.new_task"))
        btn_new_task.setProperty("role", "ghost")
        btn_new_task.clicked.connect(self._new_task)
        btn_new_daily = QPushButton(I18n.tr("today.action.new_daily"))
        btn_new_daily.setProperty("role", "primary")
        btn_new_daily.clicked.connect(self._new_daily)
        header.add_action(btn_new_task)
        header.add_action(btn_new_daily)
        root.addWidget(header)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        stats.addWidget(StatTile(I18n.tr("today.stat.doing"), str(len(doing)),
                                 "brand" if doing else "neutral"))
        stats.addWidget(StatTile(I18n.tr("today.stat.due_today"), str(len(due_today)),
                                 "warning" if due_today else "neutral"))
        stats.addWidget(StatTile(I18n.tr("today.stat.overdue"), str(len(overdue)),
                                 "danger" if overdue else "neutral"))
        stats.addWidget(StatTile(I18n.tr("today.stat.done_week"), str(len(done)), "success"))
        root.addLayout(stats)

        body = QHBoxLayout()
        body.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(16)
        left.addWidget(self._task_card(todo, deadline_map, today))

        right = QVBoxLayout()
        right.setSpacing(16)
        right.addWidget(self._progress_card(len(done), total))
        right.addWidget(self._recent_card(), 1)

        body.addLayout(left, 3)
        body.addLayout(right, 2)
        root.addLayout(body, 1)
        return content

    # ------------------------------------------------------------------
    # 卡片
    # ------------------------------------------------------------------
    def _task_card(self, todo: list, deadline_map: dict, today: date) -> Card:
        card = Card(I18n.tr("today.tasks.title"))
        more = QPushButton(I18n.tr("ui.common.more"))
        more.setProperty("role", "ghost")
        more.clicked.connect(self._open_task_viewer)
        card.add_header_action(more)

        if not todo:
            card.body.addWidget(EmptyState(
                "check", I18n.tr("today.tasks.empty"), I18n.tr("today.tasks.empty_hint")
            ))
            card.body.addStretch()
            return card

        ordered = sorted(todo, key=lambda t: (
            deadline_map[id(t)] is None,
            deadline_map[id(t)] or date.max,
            priority_rank(t.get("priority", "")),
            t.get("name", ""),
        ))
        for task in ordered[:6]:
            card.body.addWidget(self._task_row(task, deadline_map[id(task)], today))
        rest = len(ordered) - 6
        if rest > 0:
            extra = QLabel(I18n.tr("today.tasks.more", count=rest))
            extra.setObjectName("Muted")
            card.body.addWidget(extra)
        card.body.addStretch()
        return card

    def _task_row(self, task: dict, deadline: date, today: date) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(12)

        status = task.get("status", "⏳")
        status_key, tone = _STATUS.get(status, ("task.status.todo", "neutral"))
        layout.addWidget(Pill(I18n.tr(status_key), tone))

        priority = (task.get("priority") or "").strip().upper()
        if priority:
            layout.addWidget(Pill(priority, _PRIORITY_TONE.get(priority, "neutral")))

        name = task.get("name") or I18n.tr("task.unnamed")
        name_label = ElidedLabel(name)
        name_label.setObjectName("TaskName")
        layout.addWidget(name_label, 1)
        layout.addStretch()

        if deadline is None:
            deadline_label = QLabel(I18n.tr("today.tasks.no_deadline"))
            deadline_label.setObjectName("Muted")
            layout.addWidget(deadline_label)
        else:
            layout.addWidget(Pill(I18n.tr("today.tasks.deadline",
                                          date=deadline.isoformat()), "neutral"))
            days_left = (deadline - today).days
            if days_left < 0:
                text, tone = I18n.tr("today.tasks.overdue_days", days=-days_left), "danger"
            elif days_left == 0:
                text, tone = I18n.tr("today.tasks.due_today"), "warning"
            else:
                text, tone = I18n.tr("today.tasks.remaining_days", days=days_left), "neutral"
            layout.addWidget(Pill(text, tone))

        row.clicked.connect(self._open_task_viewer)
        return row

    def _progress_card(self, done: int, total: int) -> Card:
        card = Card(I18n.tr("today.progress.title"))
        percent = int(round(done * 100 / total)) if total else 0

        row = QHBoxLayout()
        row.setSpacing(8)
        value = QLabel(f"{percent}%")
        value.setObjectName("StatValue")
        row.addWidget(value)
        summary = QLabel(I18n.tr("today.progress.summary", done=done, total=total))
        summary.setObjectName("Muted")
        row.addWidget(summary)
        row.addStretch()
        card.body.addLayout(row)

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(percent)
        bar.setTextVisible(False)
        bar.setFixedHeight(8)
        card.body.addWidget(bar)
        return card

    def _recent_card(self) -> Card:
        card = Card(I18n.tr("today.recent.title"))
        notes = self._recent_notes()
        if not notes:
            card.body.addWidget(EmptyState("book", I18n.tr("today.recent.empty")))
            card.body.addStretch()
            return card

        for note in notes:
            row = ClickableFrame()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(8, 8, 8, 8)
            layout.setSpacing(10)
            layout.addWidget(Pill(I18n.tr(note["label_key"]), "brand"))

            name = ElidedLabel(os.path.basename(note["path"]))
            name.setObjectName("TaskName")
            name.setToolTip(note["path"])
            layout.addWidget(name, 1)

            modified = QLabel(datetime.fromtimestamp(note["mtime"]).strftime("%m-%d %H:%M"))
            modified.setObjectName("Muted")
            layout.addWidget(modified)

            path = note["path"]
            row.clicked.connect(lambda p=path: self._open_note(p))
            card.body.addWidget(row)
        card.body.addStretch()
        return card

    # ------------------------------------------------------------------
    # 文案与动作
    # ------------------------------------------------------------------
    @staticmethod
    def _greeting() -> str:
        hour = datetime.now().hour
        if hour < 12:
            return I18n.tr("today.greeting.morning")
        if hour < 18:
            return I18n.tr("today.greeting.afternoon")
        return I18n.tr("today.greeting.evening")

    @staticmethod
    def _subtitle(today: date) -> str:
        weekday = I18n.tr(_WEEKDAYS[today.weekday()])
        date_text = I18n.tr("today.date", year=today.year, month=today.month,
                            day=today.day, weekday=weekday)
        return f"{date_text} · {I18n.tr('today.subtitle')}"

    def _new_daily(self):
        try:
            path = note_ops.create_note("daily")
        except Exception as exc:
            QMessageBox.warning(self, I18n.tr("error.title"), str(exc))
            return
        if not note_ops.open_in_editor(path):
            QMessageBox.warning(self, I18n.tr("error.title"),
                                I18n.tr("today.error.no_editor"))
        TaskService.instance().reload()

    def _new_task(self):
        from ui.dialogs.task_dialogs import open_add_task
        open_add_task(self)

    def _open_task_viewer(self):
        """任务详情统一在新任务工作台查看。"""
        window = self.window()
        if hasattr(window, "navigate"):
            window.navigate("tasks")
            return
        from ui.dialogs.task_dialogs import TaskViewerDialog
        TaskViewerDialog(self).exec()
        TaskService.instance().reload()

    def _open_note(self, path: str):
        if not note_ops.open_in_editor(path):
            QMessageBox.warning(self, I18n.tr("error.title"),
                                I18n.tr("today.error.no_editor"))

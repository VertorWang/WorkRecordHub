"""提醒中心：逾期与临期任务集中处理，支持完成与稍后提醒。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from config.i18n import I18n
from core.task_manager import current_week_task_path
from services import reminder_service
from services.task_service import TaskService
from ui.components import (
    Card, ClickableFrame, ElidedLabel, EmptyState, PageHeader, Pill, StatTile,
)

_STATUS_TONE = {
    "⏳": "warning", "🔵": "brand", "⏸": "neutral",
    "🔴": "danger", "✅": "success", "❌": "neutral",
}
_PRIORITY_TONE = {"P0": "danger", "P1": "warning", "P2": "brand"}


class RemindersPage(QScrollArea):
    """提醒中心主页面。"""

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
    # 布局
    # ------------------------------------------------------------------
    def _build_content(self) -> QWidget:
        items = reminder_service.collect()

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(20)

        header = PageHeader(I18n.tr("reminders.title"), I18n.tr("reminders.subtitle"))
        snooze_all = QPushButton(I18n.tr("reminders.snooze.all"))
        snooze_all.setProperty("role", "ghost")
        snooze_all.setEnabled(bool(items))
        snooze_all.clicked.connect(self._snooze_all)
        refresh_btn = QPushButton(I18n.tr("stats.action.refresh"))
        refresh_btn.setProperty("role", "ghost")
        refresh_btn.clicked.connect(self.refresh)
        header.add_action(snooze_all)
        header.add_action(refresh_btn)
        root.addWidget(header)

        overdue = [item for item in items if item["kind"] == "overdue"]
        due_today = [item for item in items if item["kind"] == "today"]
        soon = [item for item in items if item["kind"] == "soon"]

        stats = QHBoxLayout()
        stats.setSpacing(12)
        stats.addWidget(StatTile(I18n.tr("reminders.stat.overdue"), str(len(overdue)),
                                 "danger" if overdue else "neutral"))
        stats.addWidget(StatTile(I18n.tr("reminders.stat.today"), str(len(due_today)),
                                 "warning" if due_today else "neutral"))
        stats.addWidget(StatTile(I18n.tr("reminders.stat.soon"), str(len(soon)),
                                 "brand" if soon else "neutral"))
        root.addLayout(stats)

        card = Card(I18n.tr("reminders.list.title"))
        if not items:
            card.body.addWidget(EmptyState(
                "bell", I18n.tr("reminders.empty.title"), I18n.tr("reminders.empty.hint")
            ))
        else:
            for item in items:
                card.body.addWidget(self._make_row(item))
        root.addWidget(card)

        footer = QLabel(I18n.tr("reminders.footer"))
        footer.setObjectName("Muted")
        footer.setWordWrap(True)
        root.addWidget(footer)
        root.addStretch()
        return content

    def _make_row(self, item: dict) -> ClickableFrame:
        task = item["task"]
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        status = task.get("status", "⏳")
        layout.addWidget(Pill(_status_text(status), _STATUS_TONE.get(status, "neutral")))
        priority = (task.get("priority") or "").strip().upper()
        if priority:
            layout.addWidget(Pill(priority, _PRIORITY_TONE.get(priority, "neutral")))

        name = task.get("name") or I18n.tr("task.unnamed")
        name_label = ElidedLabel(name)
        name_label.setObjectName("TaskName")
        layout.addWidget(name_label, 1)

        week = task.get("week", "")
        if week and task.get("path") != current_week_task_path():
            layout.addWidget(Pill(week, "neutral"))

        layout.addWidget(Pill(I18n.tr("reminders.deadline",
                                      date=item["deadline"].isoformat()), "neutral"))
        days_left = item["days_left"]
        if days_left < 0:
            day_text, tone = I18n.tr("reminders.overdue_days", days=-days_left), "danger"
        elif days_left == 0:
            day_text, tone = I18n.tr("reminders.due_today"), "warning"
        else:
            day_text, tone = I18n.tr("reminders.remaining_days", days=days_left), "neutral"
        layout.addWidget(Pill(day_text, tone))

        snooze_btn = QPushButton(I18n.tr("reminders.snooze"))
        snooze_btn.setProperty("role", "ghost")
        snooze_btn.clicked.connect(lambda _c=False, b=snooze_btn, n=name: self._snooze(b, n))
        layout.addWidget(snooze_btn)

        finish_btn = QPushButton(I18n.tr("reminders.finish"))
        finish_btn.setProperty("role", "ghost")
        finish_btn.clicked.connect(lambda _c=False, t=task: self._finish(t))
        layout.addWidget(finish_btn)

        row.clicked.connect(lambda t=task: self._open_task(t))
        return row

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def _finish(self, task: dict):
        index = task.get("_index")
        if index is None:
            return
        TaskService.instance().set_status(
            [index], "✅", path=task.get("path") or current_week_task_path()
        )

    def _snooze(self, button: QPushButton, name: str):
        menu = QMenu(self)
        hour = menu.addAction(I18n.tr("reminders.snooze.hour"))
        tomorrow = menu.addAction(I18n.tr("reminders.snooze.tomorrow"))
        chosen = menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        if chosen is hour:
            reminder_service.snooze(name, reminder_service.next_hour())
        elif chosen is tomorrow:
            reminder_service.snooze(name, reminder_service.tomorrow_morning())
        else:
            return
        self.refresh()

    def _snooze_all(self):
        items = reminder_service.collect()
        names = [item["task"].get("name", "") for item in items]
        reminder_service.snooze_all(names, reminder_service.tomorrow_morning())
        self.refresh()

    def _open_task(self, task: dict):
        window = self.window()
        if not hasattr(window, "navigate"):
            return
        window.navigate("tasks")
        page = window.page("tasks") if hasattr(window, "page") else None
        if page is not None and hasattr(page, "open_task"):
            page.open_task(task)


def _status_text(status: str) -> str:
    keys = {
        "⏳": "todo", "🔵": "doing", "⏸": "pause",
        "🔴": "blocked", "✅": "done", "❌": "canceled",
    }
    return I18n.tr("task.status." + keys.get(status, "todo"))

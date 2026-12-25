"""任务工作台：列表、看板、日历三种视图，支持筛选、批量操作与撤销。"""
import json
from datetime import date, datetime, timedelta

from PySide6.QtCore import (
    QAbstractTableModel, QDate, QMimeData, QModelIndex, QPoint, Qt, Signal,
)
from PySide6.QtGui import (
    QColor, QDrag, QKeySequence, QShortcut, QTextCharFormat,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCalendarWidget, QComboBox,
    QDateEdit, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
    QStackedWidget, QTableView, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from config.settings import AppSettings
from core.task_manager import (
    PRIORITY_OPTIONS, STATUS_OPTIONS, current_week_task_path, priority_rank,
    task_path_for,
)
from services.task_service import TaskService
from ui import theme
from ui.components import (
    Card, ClickableFrame, ElidedLabel, EmptyState, PageHeader, Pill,
)

TASK_MIME = "application/x-workrecordhub-task"

_STATUS_KEYS = {
    "⏳": "todo", "🔵": "doing", "⏸": "pause",
    "🔴": "blocked", "✅": "done", "❌": "canceled",
}
_STATUS_TONE = {
    "⏳": "warning", "🔵": "brand", "⏸": "neutral",
    "🔴": "danger", "✅": "success", "❌": "neutral",
}
_PRIORITY_TONE = {"P0": "danger", "P1": "warning", "P2": "brand"}
_TONE_TOKEN = {
    "danger": "danger", "warning": "warning", "success": "success",
    "brand": "brand_text", "neutral": "text_muted",
}
_BOARD_STATUSES = ["⏳", "🔵", "⏸", "🔴"]
_STATUS_RANK = {status: i for i, status in enumerate(STATUS_OPTIONS)}

_COLUMNS = [
    ("name", "tasks.col.name", Qt.AlignLeft | Qt.AlignVCenter),
    ("status", "tasks.col.status", Qt.AlignCenter),
    ("deadline", "tasks.col.deadline", Qt.AlignCenter),
    ("end_time", "tasks.col.end_time", Qt.AlignCenter),
    ("priority", "tasks.col.priority", Qt.AlignCenter),
    ("tags", "tasks.col.tags", Qt.AlignLeft | Qt.AlignVCenter),
    ("estimate", "tasks.col.estimate", Qt.AlignCenter),
    ("remark", "tasks.col.remark", Qt.AlignLeft | Qt.AlignVCenter),
]


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def parse_deadline(value: str):
    """解析 YYYY-MM-DD，失败返回 None。"""
    text = (value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def split_tags(value: str) -> list:
    return [t.strip() for t in (value or "").replace("，", ",").split(",") if t.strip()]


def status_label(status: str) -> str:
    return I18n.tr("task.status." + _STATUS_KEYS.get(status, "todo"))


def _clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


def _week_end(today: date) -> date:
    return today + timedelta(days=6 - today.weekday())


# ---------------------------------------------------------------------------
# 列表模型
# ---------------------------------------------------------------------------
class TaskTableModel(QAbstractTableModel):
    """任务表格模型：只读展示，双击进入编辑对话框。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._today = date.today()

    def set_tasks(self, tasks: list):
        self.beginResetModel()
        self._rows = list(tasks)
        self._today = date.today()
        self.endResetModel()

    def task_at(self, row: int) -> dict:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return {}

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(_COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return I18n.tr(_COLUMNS[section][1])
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole:
            return int(_COLUMNS[section][2])
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        task = self._rows[index.row()]
        key = _COLUMNS[index.column()][0]
        if role == Qt.TextAlignmentRole:
            return int(_COLUMNS[index.column()][2])
        if role == Qt.DisplayRole:
            return self._display(task, key)
        if role == Qt.ToolTipRole:
            if key != "name":
                return None
            name = task.get("name") or I18n.tr("task.unnamed")
            remark = task.get("remark") or ""
            return f"{name}\n{remark}" if remark else name
        if role == Qt.ForegroundRole:
            color = self._foreground(task, key)
            return QColor(theme.color(color)) if color else None
        if role == Qt.UserRole:
            return task.get("_index")
        return None

    @staticmethod
    def _display(task: dict, key: str) -> str:
        if key == "name":
            return task.get("name") or I18n.tr("task.unnamed")
        if key == "status":
            status = task.get("status", "⏳")
            return f"{status} {status_label(status)}"
        if key == "priority":
            return task.get("priority") or "—"
        if key == "tags":
            return task.get("tags") or ""
        if key == "deadline":
            return task.get("deadline") or "—"
        if key == "estimate":
            return task.get("estimate") or "—"
        if key == "end_time":
            return (task.get("end_time") or "")[:10] or "—"
        if key == "remark":
            return task.get("remark") or ""
        return ""

    def _foreground(self, task: dict, key: str):
        if key == "status":
            return _TONE_TOKEN.get(_STATUS_TONE.get(task.get("status"), "neutral"))
        if key == "priority":
            return _TONE_TOKEN.get(_PRIORITY_TONE.get(task.get("priority"), "neutral"))
        if key == "deadline" and task.get("deadline"):
            deadline = parse_deadline(task["deadline"])
            status = task.get("status")
            if not deadline or status in ("✅", "❌"):
                return None
            if deadline < self._today:
                return "danger"
            if deadline == self._today:
                return "warning"
        return None


# ---------------------------------------------------------------------------
# 看板
# ---------------------------------------------------------------------------
class _BoardCard(ClickableFrame):
    """看板中的任务卡片：可点击编辑，可拖拽到其他列。"""

    def __init__(self, task: dict, parent=None):
        super().__init__(parent)
        self.task = task
        self._press_pos = QPoint()
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        name = ElidedLabel(task.get("name") or I18n.tr("task.unnamed"))
        name.setObjectName("TaskName")
        top.addWidget(name, 1)
        priority = (task.get("priority") or "").strip().upper()
        if priority:
            top.addWidget(Pill(priority, _PRIORITY_TONE.get(priority, "neutral")))
        layout.addLayout(top)

        meta = QHBoxLayout()
        meta.setSpacing(6)
        deadline = parse_deadline(task.get("deadline", ""))
        if deadline:
            today = date.today()
            if task.get("status") not in ("✅", "❌") and deadline < today:
                tone = "danger"
            elif deadline == today:
                tone = "warning"
            else:
                tone = "neutral"
            meta.addWidget(Pill(deadline.isoformat(), tone))
        tags = task.get("tags") or ""
        if tags:
            tag_label = QLabel(tags)
            tag_label.setObjectName("Muted")
            meta.addWidget(tag_label, 1)
        end_time = (task.get("end_time") or "").strip()
        if end_time:
            end_label = QLabel(f"✓ {end_time[:10]}")
            end_label.setObjectName("Muted")
            meta.addWidget(end_label)
        meta.addStretch()
        layout.addLayout(meta)

        self.setToolTip(
            f"{task.get('name') or I18n.tr('task.unnamed')}\n{task.get('remark')}"
            if task.get("remark") else (task.get("name") or I18n.tr("task.unnamed"))
        )
        self.setCursor(Qt.OpenHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press_pos = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.LeftButton):
            return
        if (event.pos() - self._press_pos).manhattanLength() < 8:
            return
        mime = QMimeData()
        payload = json.dumps({
            "path": self.task.get("path", ""),
            "index": self.task.get("_index", -1),
        })
        mime.setData(TASK_MIME, payload.encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.MoveAction)

    def _show_context_menu(self, pos: QPoint):
        menu = QMenu(self)
        act_copy = menu.addAction(I18n.tr("tasks.action.copy"))
        act_paste = menu.addAction(I18n.tr("tasks.action.paste"))
        chosen = menu.exec(self.mapToGlobal(pos))
        if chosen is act_copy:
            QApplication.clipboard().setText(
                self.task.get("name") or I18n.tr("task.unnamed")
            )
        elif chosen is act_paste:
            self._paste_new_task()

    def _paste_new_task(self):
        text = QApplication.clipboard().text().strip()
        if not text:
            return
        page = self._find_tasks_page()
        if page is not None:
            page._paste_as_new_task(text)

    def _find_tasks_page(self):
        """向上遍历父控件，找到 TasksPage 实例。"""
        widget = self.parentWidget()
        while widget is not None:
            if isinstance(widget, TasksPage):
                return widget
            widget = widget.parentWidget()
        return None


class _BoardColumn(QFrame):
    """看板的一列：按状态收卡片，接受拖拽改状态。"""

    task_dropped = Signal(dict)
    task_opened = Signal(dict)

    def __init__(self, status: str, parent=None):
        super().__init__(parent)
        self.status = status
        self.setObjectName("Card")
        self.setAcceptDrops(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(Pill(status_label(status), _STATUS_TONE.get(status, "neutral")))
        header.addStretch()
        self._count = QLabel("0")
        self._count.setObjectName("Muted")
        header.addWidget(self._count)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setObjectName("BoardScroll")
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._container = QWidget()
        self._body = QVBoxLayout(self._container)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(8)
        self._body.addStretch()
        scroll.setWidget(self._container)
        root.addWidget(scroll, 1)

    def set_tasks(self, tasks: list):
        _clear_layout(self._body)
        self._count.setText(str(len(tasks)))
        if not tasks:
            hint = QLabel(I18n.tr("tasks.board.empty"))
            hint.setObjectName("Muted")
            hint.setAlignment(Qt.AlignCenter)
            self._body.addWidget(hint)
        for task in tasks:
            card = _BoardCard(task)
            card.clicked.connect(lambda t=task: self.task_opened.emit(t))
            self._body.addWidget(card)
        self._body.addStretch()

    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasFormat(TASK_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):  # noqa: N802
        if event.mimeData().hasFormat(TASK_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802
        if not event.mimeData().hasFormat(TASK_MIME):
            return
        raw = bytes(event.mimeData().data(TASK_MIME)).decode("utf-8", "ignore")
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return
        if not isinstance(data, dict):
            return
        try:
            index = int(data.get("index", -1))
        except (ValueError, TypeError):
            return
        event.acceptProposedAction()
        if index >= 0:
            self.task_dropped.emit({
                "path": str(data.get("path", "")),
                "_index": index,
            })


# ---------------------------------------------------------------------------
# 批量设置截止时间
# ---------------------------------------------------------------------------
class _DeadlineDialog(QDialog):
    """给选中的任务统一设置截止日期，或清空截止。"""

    def __init__(self, count: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(I18n.tr("tasks.batch.deadline_title"))
        self.setMinimumWidth(360)
        self.result_deadline = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        hint = QLabel(I18n.tr("tasks.batch.deadline_hint", count=count))
        hint.setObjectName("Muted")
        root.addWidget(hint)

        self.ed_date = QDateEdit(QDate.currentDate())
        self.ed_date.setCalendarPopup(True)
        self.ed_date.setDisplayFormat("yyyy-MM-dd")
        root.addWidget(self.ed_date)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(I18n.tr("config.button.save"))
        buttons.button(QDialogButtonBox.Cancel).setText(I18n.tr("config.button.cancel"))
        clear_btn = buttons.addButton(
            I18n.tr("tasks.batch.clear_deadline"), QDialogButtonBox.ResetRole
        )
        clear_btn.clicked.connect(self._on_clear)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _on_clear(self):
        self.result_deadline = ""
        self.accept()

    def _on_accept(self):
        self.result_deadline = self.ed_date.date().toString("yyyy-MM-dd")
        self.accept()


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------
class TasksPage(QWidget):
    """任务工作台主页面。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._service = TaskService.instance()
        self._s = AppSettings()
        self._all_tasks = []
        self._filtered = []
        self._marked_dates = []
        self._by_date = {}
        self._filter_state = self._s.get("ui.tasks.filters", {}) or {}
        if not isinstance(self._filter_state, dict):
            self._filter_state = {}
        self._tag_restored = False
        self._week_entries = []
        self._week_label = str(self._s.get("ui.tasks.week", "") or "")
        self._view_mode = self._s.get("ui.tasks.view", "list")
        if self._view_mode not in ("list", "board", "calendar"):
            self._view_mode = "list"

        self._build_ui()
        self._service.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 16, 28, 16)
        root.setSpacing(10)

        header = PageHeader(I18n.tr("tasks.title"), I18n.tr("tasks.subtitle"))
        quick = QPushButton(I18n.tr("tasks.action.quick_add"))
        quick.setProperty("role", "primary")
        quick.clicked.connect(self._quick_add)
        new_btn = QPushButton(I18n.tr("tasks.action.new"))
        new_btn.clicked.connect(self._new_task)
        legacy = QPushButton(I18n.tr("tasks.action.legacy"))
        legacy.setProperty("role", "ghost")
        legacy.clicked.connect(self._open_legacy)
        header.add_action(new_btn)
        header.add_action(quick)
        header.add_action(legacy)
        root.addWidget(header)

        root.addLayout(self._build_toolbar())

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_list())
        self._stack.addWidget(self._build_board())
        self._stack.addWidget(self._build_calendar())
        root.addWidget(self._stack, 1)
        self._apply_view_mode()

    def _build_toolbar(self) -> QVBoxLayout:
        toolbar = QVBoxLayout()
        toolbar.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        self._view_group = QButtonGroup(self)
        self._view_group.setExclusive(True)
        self._view_buttons = {}
        for key, text_key in (
            ("list", "tasks.view.list"),
            ("board", "tasks.view.board"),
            ("calendar", "tasks.view.calendar"),
        ):
            button = QPushButton(I18n.tr(text_key))
            button.setProperty("role", "segment")
            button.setCheckable(True)
            button.clicked.connect(lambda _c=False, k=key: self._set_view_mode(k))
            self._view_group.addButton(button)
            self._view_buttons[key] = button
            top.addWidget(button)
        top.addStretch()

        self._cmb_week = QComboBox()
        self._cmb_week.setMinimumWidth(168)
        self._cmb_week.setToolTip(I18n.tr("tasks.week.tooltip"))
        self._cmb_week.currentIndexChanged.connect(self._on_week_changed)
        top.addWidget(self._cmb_week)

        self._ed_search = QLineEdit()
        self._ed_search.setPlaceholderText(I18n.tr("tasks.filter.search"))
        self._ed_search.setClearButtonEnabled(True)
        self._ed_search.setMinimumWidth(160)
        self._ed_search.setMaximumWidth(240)
        self._ed_search.textChanged.connect(self._on_filter_changed)
        top.addWidget(self._ed_search)

        self._btn_columns = QPushButton(I18n.tr("tasks.columns.button"))
        self._btn_columns.setProperty("role", "ghost")
        self._btn_columns.setMinimumWidth(56)
        self._btn_columns.clicked.connect(self._show_columns_menu)
        top.addWidget(self._btn_columns)
        toolbar.addLayout(top)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self._cmb_status = self._make_filter_combo(128)
        self._cmb_status.addItem(I18n.tr("tasks.filter.all_status"), "")
        self._cmb_status.setToolTip(I18n.tr("tasks.filter.tip.status"))
        for status in STATUS_OPTIONS:
            self._cmb_status.addItem(
                f"{status} {status_label(status)}", status
            )
        filters.addWidget(self._cmb_status)

        self._cmb_priority = self._make_filter_combo(128)
        self._cmb_priority.addItem(I18n.tr("tasks.filter.all_priority"), "")
        self._cmb_priority.setToolTip(I18n.tr("tasks.filter.tip.priority"))
        for priority in PRIORITY_OPTIONS:
            if priority:
                self._cmb_priority.addItem(priority, priority)
        self._cmb_priority.addItem(I18n.tr("task.priority.none"), "__none__")
        filters.addWidget(self._cmb_priority)

        self._cmb_tag = self._make_filter_combo(128)
        self._cmb_tag.addItem(I18n.tr("tasks.filter.all_tag"), "")
        self._cmb_tag.setToolTip(I18n.tr("tasks.filter.tip.tag"))
        filters.addWidget(self._cmb_tag)

        self._cmb_time = self._make_filter_combo(128)
        self._cmb_time.setToolTip(I18n.tr("tasks.filter.tip.time"))
        for key, text_key in (
            ("all", "tasks.filter.all_time"),
            ("overdue", "tasks.filter.overdue"),
            ("today", "tasks.filter.today"),
            ("week", "tasks.filter.week"),
            ("none", "tasks.filter.no_deadline"),
        ):
            self._cmb_time.addItem(I18n.tr(text_key), key)
        filters.addWidget(self._cmb_time)

        filters.addStretch()
        self._lbl_count = QLabel("")
        self._lbl_count.setObjectName("Muted")
        filters.addWidget(self._lbl_count)
        toolbar.addLayout(filters)

        for combo in (self._cmb_status, self._cmb_priority, self._cmb_tag, self._cmb_time):
            combo.currentIndexChanged.connect(self._on_filter_changed)
        self._restore_basic_filters()
        return toolbar

    def _restore_basic_filters(self):
        """恢复上次的状态 / 优先级 / 时间筛选与搜索关键字（语言切换后保持）。"""
        for combo, key in (
            (self._cmb_status, "status"),
            (self._cmb_priority, "priority"),
            (self._cmb_time, "time"),
        ):
            value = self._filter_state.get(key, "")
            index = combo.findData(value) if value else 0
            combo.blockSignals(True)
            combo.setCurrentIndex(index if index >= 0 else 0)
            combo.blockSignals(False)
        keyword = str(self._filter_state.get("search", ""))
        if keyword:
            self._ed_search.blockSignals(True)
            self._ed_search.setText(keyword)
            self._ed_search.blockSignals(False)

    def _restore_tag_filter(self):
        if self._tag_restored:
            return
        self._tag_restored = True
        tag = str(self._filter_state.get("tag", ""))
        if not tag:
            return
        index = self._cmb_tag.findData(tag)
        if index >= 0:
            self._cmb_tag.blockSignals(True)
            self._cmb_tag.setCurrentIndex(index)
            self._cmb_tag.blockSignals(False)

    def save_state(self):
        """把当前筛选条件与周次写入配置，供语言切换重建后恢复。"""
        self._s.set("ui.tasks.filters", {
            "status": self._cmb_status.currentData() or "",
            "priority": self._cmb_priority.currentData() or "",
            "tag": self._cmb_tag.currentData() or "",
            "time": self._cmb_time.currentData() or "all",
            "search": self._ed_search.text(),
        })
        self._s.set("ui.tasks.week", self._week_label or "")
        if getattr(self, "_table", None) is not None:
            self._s.set("ui.tasks.name_width", self._table.columnWidth(0))
        self._s.save()

    # ---------------- 周次 ----------------
    def _current_path(self) -> str:
        data = self._cmb_week.currentData() if self._cmb_week is not None else None
        return data or current_week_task_path()

    def _label_for_path(self, path: str) -> str:
        for label, item_path in self._week_entries:
            if item_path == path:
                return label
        return ""

    def _sync_week_options(self):
        """重建周次下拉，尽量保持上次选择；默认显示本周。"""
        entries = self._service.weeks()
        wanted = self._week_label or self._current_path()
        self._week_entries = entries
        self._cmb_week.blockSignals(True)
        self._cmb_week.clear()
        current_path = current_week_task_path()
        for label, path in entries:
            text = label
            if path == current_path:
                text = f"{label} · {I18n.tr('tasks.week.current')}"
            self._cmb_week.addItem(text, path)
        index = -1
        for i, (label, path) in enumerate(entries):
            if label == wanted or path == wanted:
                index = i
                break
        if index < 0 and entries:
            index = 0
        self._cmb_week.setCurrentIndex(index)
        self._cmb_week.blockSignals(False)
        self._week_label = self._label_for_path(self._cmb_week.currentData())

    def _on_week_changed(self, *_args):
        self._week_label = self._label_for_path(self._cmb_week.currentData())
        self._s.set("ui.tasks.week", self._week_label or "")
        self._s.save()
        self._reload_tasks()

    @staticmethod
    def _make_filter_combo(width: int) -> QComboBox:
        combo = QComboBox()
        combo.setMinimumWidth(width)
        return combo

    # ---------------- 列表 ----------------
    def _build_list(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self._batch_bar = QFrame()
        self._batch_bar.setObjectName("Card")
        batch = QHBoxLayout(self._batch_bar)
        batch.setContentsMargins(12, 8, 12, 8)
        batch.setSpacing(8)
        self._lbl_selected = QLabel("")
        self._lbl_selected.setObjectName("Muted")
        batch.addWidget(self._lbl_selected)
        batch.addStretch()
        for text_key, status in (
            ("tasks.batch.finish", "✅"),
            ("tasks.batch.doing", "🔵"),
            ("tasks.batch.todo", "⏳"),
        ):
            button = QPushButton(I18n.tr(text_key))
            button.clicked.connect(lambda _c=False, s=status: self._batch_status(s))
            batch.addWidget(button)
        deadline_btn = QPushButton(I18n.tr("tasks.batch.deadline"))
        deadline_btn.clicked.connect(self._batch_deadline)
        batch.addWidget(deadline_btn)
        delete_btn = QPushButton(I18n.tr("tasks.batch.delete"))
        delete_btn.clicked.connect(self._batch_delete)
        batch.addWidget(delete_btn)
        self._batch_bar.setVisible(False)
        layout.addWidget(self._batch_bar)

        self._model = TaskTableModel(self)
        self._table = QTableView()
        self._table.setModel(self._model)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setShowGrid(False)
        self._table.setWordWrap(False)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(30)
        self._table.doubleClicked.connect(self._open_row)
        self._table.setContextMenuPolicy(Qt.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._show_row_menu)

        header = self._table.horizontalHeader()
        header.setMinimumSectionSize(48)
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        # 列顺序: 0名称 1状态 2截止 3完成时间 4优先级 5标签 6耗时 7备注
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        for col in (2, 3, 4, 5, 6):
            header.setSectionResizeMode(col, QHeaderView.Interactive)
        header.setSectionResizeMode(7, QHeaderView.Stretch)
        try:
            name_width = int(self._s.get("ui.tasks.name_width", 360) or 360)
        except (TypeError, ValueError):
            name_width = 360
        self._table.setColumnWidth(0, max(160, name_width))
        self._table.setColumnWidth(2, 100)
        self._table.setColumnWidth(3, 100)
        self._table.setColumnWidth(4, 72)
        self._table.setColumnWidth(5, 120)
        self._table.setColumnWidth(6, 72)

        self._column_visible = self._load_column_state()
        self._apply_column_visibility()

        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.addStretch()
        empty_layout.addWidget(EmptyState(
            "tasks", I18n.tr("tasks.empty.title"), I18n.tr("tasks.empty.hint")
        ))
        empty_layout.addStretch()

        self._list_stack = QStackedWidget()
        self._list_stack.addWidget(self._table)
        self._list_stack.addWidget(empty)
        layout.addWidget(self._list_stack, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(6)
        footer.addStretch()
        self._undo_btn = QPushButton(I18n.tr("tasks.action.undo"))
        self._undo_btn.setProperty("role", "ghost")
        self._undo_btn.clicked.connect(self._on_undo)
        footer.addWidget(self._undo_btn)
        refresh_btn = QPushButton(I18n.tr("tasks.action.refresh"))
        refresh_btn.setProperty("role", "ghost")
        refresh_btn.clicked.connect(self.refresh)
        footer.addWidget(refresh_btn)
        layout.addLayout(footer)

        self._table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self._shortcut_copy = QShortcut(QKeySequence.Copy, self._table)
        self._shortcut_copy.setContext(Qt.WidgetWithChildrenShortcut)
        self._shortcut_copy.activated.connect(self._copy_selected_task_name)
        self._shortcut_paste = QShortcut(QKeySequence.Paste, self._table)
        self._shortcut_paste.setContext(Qt.WidgetWithChildrenShortcut)
        self._shortcut_paste.activated.connect(self._paste_from_clipboard)
        return page

    # ---------------- 看板 ----------------
    def _build_board(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self._board_columns = {}
        for status in _BOARD_STATUSES:
            column = _BoardColumn(status)
            column.task_dropped.connect(
                lambda task, s=status: self._set_status_tasks([task], s)
            )
            column.task_opened.connect(self._edit_task)
            layout.addWidget(column, 1)
            self._board_columns[status] = column
        return page

    # ---------------- 日历 ----------------
    def _build_calendar(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        card = Card(I18n.tr("tasks.calendar.title"))
        self._calendar = QCalendarWidget()
        self._calendar.setGridVisible(False)
        self._calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self._calendar.selectionChanged.connect(self._on_calendar_selection)
        card.body.addWidget(self._calendar)
        layout.addWidget(card, 3)

        self._cal_card = Card()
        self._cal_title = QLabel(
            I18n.tr("tasks.calendar.selected", date=date.today().isoformat())
        )
        self._cal_title.setObjectName("CardTitle")
        self._cal_card.body.addWidget(self._cal_title)
        self._cal_body = QVBoxLayout()
        self._cal_body.setSpacing(4)
        self._cal_card.body.addLayout(self._cal_body)
        layout.addWidget(self._cal_card, 2)
        return page

    # ------------------------------------------------------------------
    # 刷新
    # ------------------------------------------------------------------
    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if self._calendar is not None:
            self._calendar.setSelectedDate(QDate.currentDate())

    def hideEvent(self, event):  # noqa: N802
        super().hideEvent(event)
        self.save_state()

    def refresh(self):
        self._sync_week_options()
        self._reload_tasks()

    def _reload_tasks(self):
        tasks = self._service.list_tasks(self._current_path())
        self._all_tasks = tasks
        self._sync_tag_options(tasks)
        self._restore_tag_filter()
        self._filtered = self._apply_filters(tasks)
        self._refresh_list(self._filtered)
        self._refresh_board(self._filtered)
        self._refresh_calendar(self._filtered)
        depth = self._service.undo_depth()
        self._undo_btn.setEnabled(depth > 0)
        if depth:
            self._undo_btn.setText(f"{I18n.tr('tasks.action.undo')} ({depth})")
        else:
            self._undo_btn.setText(I18n.tr("tasks.action.undo"))

    def apply_theme(self):
        self.refresh()

    def _apply_filters(self, tasks: list) -> list:
        today = date.today()
        week_end = _week_end(today)
        status = self._cmb_status.currentData()
        priority = self._cmb_priority.currentData()
        tag = self._cmb_tag.currentData()
        time_key = self._cmb_time.currentData()
        text = self._ed_search.text().strip().lower()

        result = []
        for task in tasks:
            if status and task.get("status") != status:
                continue
            task_priority = (task.get("priority") or "").strip().upper()
            if priority == "__none__":
                if task_priority:
                    continue
            elif priority and task_priority != priority:
                continue
            if tag and tag not in split_tags(task.get("tags", "")):
                continue
            deadline = parse_deadline(task.get("deadline", ""))
            if time_key == "overdue":
                if not deadline or deadline >= today or task.get("status") in ("✅", "❌"):
                    continue
            elif time_key == "today":
                if deadline != today:
                    continue
            elif time_key == "week":
                if not deadline or deadline < today or deadline > week_end:
                    continue
            elif time_key == "none":
                if deadline:
                    continue
            if text:
                haystack = " ".join((
                    task.get("name", ""), task.get("tags", ""), task.get("remark", ""),
                )).lower()
                if text not in haystack:
                    continue
            result.append(task)

        result.sort(key=lambda t: (
            _STATUS_RANK.get(t.get("status"), 9),
            priority_rank(t.get("priority", "")),
            parse_deadline(t.get("deadline", "")) or date.max,
            t.get("name", ""),
        ))
        return result

    def _sync_tag_options(self, tasks: list):
        tags = sorted({tag for task in tasks for tag in split_tags(task.get("tags", ""))})
        current = self._cmb_tag.currentData()
        self._cmb_tag.blockSignals(True)
        self._cmb_tag.clear()
        self._cmb_tag.addItem(I18n.tr("tasks.filter.all_tag"), "")
        for tag in tags:
            self._cmb_tag.addItem(tag, tag)
        idx = self._cmb_tag.findData(current) if current else 0
        self._cmb_tag.setCurrentIndex(idx if idx >= 0 else 0)
        self._cmb_tag.blockSignals(False)

    def _refresh_list(self, tasks: list):
        self._model.set_tasks(tasks)
        self._list_stack.setCurrentIndex(0 if tasks else 1)
        total = len(self._all_tasks)
        self._lbl_count.setText(I18n.tr("tasks.count", count=len(tasks), total=total))
        self._batch_bar.setVisible(bool(self._selected_rows()))

    def _refresh_board(self, tasks: list):
        for status, column in self._board_columns.items():
            column.set_tasks([t for t in tasks if t.get("status") == status])

    def _refresh_calendar(self, tasks: list):
        for marked in self._marked_dates:
            self._calendar.setDateTextFormat(marked, QTextCharFormat())
        self._marked_dates = []

        by_date = {}
        for task in tasks:
            deadline = parse_deadline(task.get("deadline", ""))
            if deadline:
                by_date.setdefault(deadline, []).append(task)

        for deadline, items in by_date.items():
            all_done = all(t.get("status") in ("✅", "❌") for t in items)
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(theme.color("success_soft" if all_done else "brand_soft")))
            fmt.setForeground(QColor(theme.color("success" if all_done else "brand_text")))
            fmt.setFontWeight(600)
            fmt.setToolTip(I18n.tr("tasks.calendar.count", count=len(items)))
            self._calendar.setDateTextFormat(deadline, fmt)
            self._marked_dates.append(deadline)

        self._by_date = by_date
        self._render_calendar_day()

    def _render_calendar_day(self):
        selected = self._calendar.selectedDate().toPython()
        self._cal_title.setText(
            I18n.tr("tasks.calendar.selected", date=selected.isoformat())
        )
        _clear_layout(self._cal_body)
        items = self._by_date.get(selected, [])
        if not items:
            self._cal_body.addWidget(EmptyState(
                "calendar", I18n.tr("tasks.calendar.empty")
            ))
            self._cal_body.addStretch()
            return
        for task in items:
            self._cal_body.addWidget(self._make_task_row(task))
        self._cal_body.addStretch()

    # ------------------------------------------------------------------
    # 行 / 交互
    # ------------------------------------------------------------------
    def _make_task_row(self, task: dict) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        status = task.get("status", "⏳")
        layout.addWidget(Pill(status_label(status), _STATUS_TONE.get(status, "neutral")))
        priority = (task.get("priority") or "").strip().upper()
        if priority:
            layout.addWidget(Pill(priority, _PRIORITY_TONE.get(priority, "neutral")))
        name = ElidedLabel(task.get("name") or I18n.tr("task.unnamed"))
        name.setObjectName("TaskName")
        layout.addWidget(name, 1)
        end_time = (task.get("end_time") or "").strip()
        if end_time:
            end_label = QLabel(end_time[:10])
            end_label.setObjectName("Muted")
            layout.addWidget(end_label)
        row.setContextMenuPolicy(Qt.CustomContextMenu)
        row.customContextMenuRequested.connect(
            lambda pos, t=task, r=row: self._show_calendar_row_menu(t, r, pos)
        )
        row.clicked.connect(lambda t=task: self._edit_task(t))
        return row

    def _selected_rows(self) -> list:
        model = self._table.selectionModel()
        if model is None:
            return []
        return [index.row() for index in model.selectedRows()]

    def _selected_tasks(self) -> list:
        return [self._model.task_at(row) for row in self._selected_rows()]

    def _on_selection_changed(self, *_args):
        count = len(self._selected_rows())
        self._batch_bar.setVisible(count > 0 and self._view_mode == "list")
        if count:
            self._lbl_selected.setText(I18n.tr("tasks.selected", count=count))

    def _show_row_menu(self, pos):
        row = self._table.rowAt(pos.y())
        if row < 0:
            return
        if row not in self._selected_rows():
            self._table.selectRow(row)
        task = self._model.task_at(row)
        menu = QMenu(self)
        act_copy = menu.addAction(I18n.tr("tasks.action.copy"))
        act_paste = menu.addAction(I18n.tr("tasks.action.paste"))
        menu.addSeparator()
        act_edit = menu.addAction(I18n.tr("task.viewer.update"))
        act_done = menu.addAction(I18n.tr("tasks.batch.finish"))
        act_delete = menu.addAction(I18n.tr("tasks.batch.delete"))
        chosen = menu.exec(self._table.viewport().mapToGlobal(pos))
        if chosen is act_copy:
            self._copy_task_name(task)
        elif chosen is act_paste:
            self._paste_from_clipboard()
        elif chosen is act_edit:
            self._edit_task(task)
        elif chosen is act_done:
            self._set_status_tasks([task], "✅")
        elif chosen is act_delete:
            self._delete_tasks([task])

    def _copy_task_name(self, task: dict):
        name = task.get("name") or I18n.tr("task.unnamed")
        QApplication.clipboard().setText(name)

    def _copy_selected_task_name(self):
        rows = self._selected_rows()
        if not rows:
            return
        self._copy_task_name(self._model.task_at(rows[0]))

    def _paste_from_clipboard(self):
        text = QApplication.clipboard().text().strip()
        if not text:
            QMessageBox.information(
                self, I18n.tr("tasks.action.paste"),
                I18n.tr("tasks.paste.empty"),
            )
            return
        self._paste_as_new_task(text)

    def _paste_as_new_task(self, name: str):
        """把剪贴板文本预填为新任务名，弹出编辑框让用户补全其他字段。"""
        from ui.dialogs.task_dialogs import TaskEditDialog
        path = self._target_add_path()
        if not path:
            return
        dialog = TaskEditDialog("add", task={"name": name}, parent=self.window())
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self._service.add(path=path, **dialog.result_data)
        except Exception as exc:
            QMessageBox.warning(self, I18n.tr("error.title"), str(exc))

    def _show_calendar_row_menu(self, task: dict, row: QWidget, pos: QPoint):
        menu = QMenu(self)
        act_copy = menu.addAction(I18n.tr("tasks.action.copy"))
        act_paste = menu.addAction(I18n.tr("tasks.action.paste"))
        menu.addSeparator()
        act_edit = menu.addAction(I18n.tr("task.viewer.update"))
        chosen = menu.exec(row.mapToGlobal(pos))
        if chosen is act_copy:
            self._copy_task_name(task)
        elif chosen is act_paste:
            self._paste_from_clipboard()
        elif chosen is act_edit:
            self._edit_task(task)

    def _open_row(self, index: QModelIndex):
        task = self._model.task_at(index.row())
        if task:
            self._edit_task(task)

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def _set_view_mode(self, mode: str):
        if mode not in ("list", "board", "calendar"):
            mode = "list"
        self._view_mode = mode
        self._apply_view_mode()
        self._s.set("ui.tasks.view", mode)
        self._s.save()
        self._batch_bar.setVisible(bool(self._selected_rows()) and mode == "list")

    def _apply_view_mode(self):
        index = {"list": 0, "board": 1, "calendar": 2}[self._view_mode]
        self._stack.setCurrentIndex(index)
        self._view_buttons[self._view_mode].setChecked(True)

    # ------------------------------------------------------------------
    # 列显示/隐藏
    # ------------------------------------------------------------------
    def _load_column_state(self) -> dict:
        state = {key: True for key, _label, _align in _COLUMNS}
        saved = self._s.get("ui.tasks.columns", None)
        if isinstance(saved, list):
            for key in state:
                state[key] = key == "name" or key in saved
        return state

    def _apply_column_visibility(self):
        for index, (key, _label, _align) in enumerate(_COLUMNS):
            self._table.setColumnHidden(index, not self._column_visible.get(key, True))

    def _show_columns_menu(self):
        menu = QMenu(self)
        for key, label_key, _align in _COLUMNS:
            action = menu.addAction(I18n.tr(label_key))
            action.setCheckable(True)
            action.setChecked(self._column_visible.get(key, True))
            action.setEnabled(key != "name")
            action.toggled.connect(
                lambda checked, k=key: self._set_column_visible(k, checked)
            )
        menu.addSeparator()
        reset = menu.addAction(I18n.tr("tasks.columns.reset"))
        reset.triggered.connect(self._reset_columns)
        menu.exec(self._btn_columns.mapToGlobal(self._btn_columns.rect().bottomLeft()))

    def _reset_columns(self):
        self._column_visible = {key: True for key, _label, _align in _COLUMNS}
        self._apply_column_visibility()
        self._s.set("ui.tasks.columns", [key for key, _label, _align in _COLUMNS])
        self._s.save()

    def _set_column_visible(self, key: str, visible: bool):
        self._column_visible[key] = visible
        self._apply_column_visibility()
        self._s.set("ui.tasks.columns",
                    [k for k, ok in self._column_visible.items() if ok])
        self._s.save()

    def _on_filter_changed(self, *_args):
        self._filtered = self._apply_filters(self._all_tasks)
        self._refresh_list(self._filtered)
        self._refresh_board(self._filtered)
        self._refresh_calendar(self._filtered)

    def _target_add_path(self):
        """返回新建任务的写入文件；补录历史周前要求确认。"""
        path = self._current_path()
        if path == current_week_task_path():
            return path
        week = self._label_for_path(path) or path
        reply = QMessageBox.question(
            self, I18n.tr("quick.title"),
            I18n.tr("tasks.history.add_confirm", week=week),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        return path if reply == QMessageBox.Yes else None

    def _quick_add(self):
        from ui.quick_add import run_quick_add
        path = self._target_add_path()
        if path:
            run_quick_add(self, path=path)

    def _new_task(self):
        from ui.dialogs.task_dialogs import TaskEditDialog
        path = self._target_add_path()
        if not path:
            return
        dialog = TaskEditDialog("add", parent=self.window())
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self._service.add(path=path, **dialog.result_data)
        except Exception as exc:
            QMessageBox.warning(self, I18n.tr("error.title"), str(exc))

    def _edit_task(self, task: dict):
        if not task or task.get("_index") is None:
            return
        from ui.dialogs.task_dialogs import TaskEditDialog
        dialog = TaskEditDialog("update", task=task, parent=self.window())
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self._service.update(
                task["_index"], path=task.get("path") or self._current_path(),
                **dialog.result_data,
            )
        except Exception as exc:
            QMessageBox.warning(self, I18n.tr("error.title"), str(exc))

    def open_task(self, task: dict):
        """供其他页面跳转后直接打开某个任务的编辑框。"""
        self._edit_task(task)

    def focus_task(self, name: str):
        """按任务名筛选列表，供日历等页面跳转定位。"""
        if self._view_mode != "list":
            self._set_view_mode("list")
        self._ed_search.setText(name or "")

    def focus_date(self, day):
        """切到 day 所属周并选中该日期，供日历与热力图跳转使用。"""
        if self._view_mode != "calendar":
            self._set_view_mode("calendar")
        index = self._cmb_week.findData(task_path_for(day))
        if index >= 0 and index != self._cmb_week.currentIndex():
            self._cmb_week.setCurrentIndex(index)
        self._calendar.setSelectedDate(QDate(day.year, day.month, day.day))
        self._render_calendar_day()

    def _group_by_path(self, tasks: list) -> dict:
        """按任务所属周文件分组，兼容「全部任务」跨周视图的批量操作。"""
        groups = {}
        for task in tasks:
            index = task.get("_index")
            if index is None:
                continue
            path = task.get("path") or self._current_path()
            groups.setdefault(path, []).append(index)
        return groups

    def _set_status_tasks(self, tasks, status: str):
        for path, indices in self._group_by_path(tasks).items():
            self._service.set_status(indices, status, path=path)

    def _batch_status(self, status: str):
        self._set_status_tasks(self._selected_tasks(), status)

    def _batch_deadline(self):
        tasks = self._selected_tasks()
        groups = self._group_by_path(tasks)
        if not groups:
            return
        count = sum(len(indices) for indices in groups.values())
        dialog = _DeadlineDialog(count, self)
        if dialog.exec() != QDialog.Accepted:
            return
        for path, indices in groups.items():
            self._service.set_deadline(
                indices, dialog.result_deadline, path=path
            )

    def _batch_delete(self):
        self._delete_tasks(self._selected_tasks())

    def _delete_tasks(self, tasks):
        groups = self._group_by_path(tasks)
        if not groups:
            return
        count = sum(len(indices) for indices in groups.values())
        reply = QMessageBox.question(
            self, I18n.tr("tasks.batch.delete"),
            I18n.tr("tasks.batch.delete_confirm", count=count),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            for path, indices in groups.items():
                self._service.remove(indices, path=path)

    def _on_undo(self):
        self._service.undo()

    def _open_legacy(self):
        from ui.dialogs.task_dialogs import TaskViewerDialog
        TaskViewerDialog(self.window()).exec()
        self._service.reload()

    def _on_calendar_selection(self):
        self._render_calendar_day()

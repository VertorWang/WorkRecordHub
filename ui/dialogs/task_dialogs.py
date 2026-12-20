"""任务管理 UI：查看任务（含历史周）、添加任务（含日历）、更新任务、结束任务。"""
import os
from datetime import date, datetime
from math import ceil

from PySide6.QtCore import Qt, QDate, QDateTime, QTime, QEvent
from PySide6.QtWidgets import (
    QApplication, QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QTableWidget,
    QTableWidgetItem, QHeaderView, QPushButton, QLineEdit, QComboBox, QTextEdit,
    QCalendarWidget, QDialogButtonBox, QLabel, QMessageBox, QWidget, QDateEdit,
    QDateTimeEdit, QAbstractSpinBox, QMenu,
)
from PySide6.QtGui import QColor

from config.i18n import I18n
from core import task_manager as tm
from core.task_manager import (
    parse_tasks, add_task, update_task, finish_task,
    STATUS_OPTIONS, PRIORITY_OPTIONS, current_week_task_path,
)
from ui.components import show_toast

# 状态 emoji → i18n key 后缀（Task 文件中的状态本身固定为 emoji，不随语言变化）
_STATUS_KEYS = {
    "⏳": "todo", "🔵": "doing", "⏸": "pause",
    "🔴": "blocked", "✅": "done", "❌": "canceled",
}


class _CalendarDefaultsToToday:
    """混入类：日历弹窗打开时，若当前值为"空哨兵"（表格里显示"(无)"的空单元格），
    把日历页翻到当前月份，避免默认停在 2000 年。

    空单元格用一个较早的哨兵值（2000-01-01）配合 specialValueText 显示"(无)"，
    导致弹出的日历定位到该年份；此混入类在弹窗显示时纠正为今天所在月份。
    """

    def setCalendarPopup(self, enable):  # noqa: N802 (Qt 命名)
        super().setCalendarPopup(enable)
        if enable:
            cw = self.calendarWidget()
            if cw is not None:
                cw.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.calendarWidget() and event.type() == QEvent.Show:
            if self.date() == self.minimumDate():  # 处于空哨兵状态
                today = QDate.currentDate()
                obj.setCurrentPage(today.year(), today.month())
        return super().eventFilter(obj, event)


class _NoWheelDateTimeEdit(_CalendarDefaultsToToday, QDateTimeEdit):
    """屏蔽滚轮事件的 QDateTimeEdit（避免鼠标悬停时误改日期/时间）。"""
    def wheelEvent(self, event):
        event.ignore()


class _NoWheelDateEdit(_CalendarDefaultsToToday, QDateEdit):
    """屏蔽滚轮事件的 QDateEdit。"""
    def wheelEvent(self, event):
        event.ignore()


class _EndTimeDateTimeEdit(_NoWheelDateTimeEdit):
    """结束时间编辑器。

    - 从日历弹窗选日期后，时间部分自动填为当前时间（避免停在 00:00:00）
    - 右键菜单可清空单元格（回到"(无)"）或直接设为当前时间
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._cal_connected = False
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def setCalendarPopup(self, enable):  # noqa: N802
        super().setCalendarPopup(enable)
        if enable and not self._cal_connected:
            cw = self.calendarWidget()
            if cw is not None:
                cw.clicked.connect(self._on_calendar_date_picked)
                self._cal_connected = True

    def _on_calendar_date_picked(self, _qdate):
        self.setTime(QTime.currentTime())

    def clear_value(self):
        """清空：回到空哨兵（表格显示"(无)"），会触发 dirty 标记。"""
        self.setDateTime(self.minimumDateTime())

    def set_now(self):
        """设为当前时间。"""
        self.setDateTime(QDateTime.currentDateTime())

    def _show_context_menu(self, pos):
        menu = QMenu(self)
        act_now = menu.addAction(I18n.tr("task.viewer.set_now"))
        menu.addSeparator()
        act_clear = menu.addAction(I18n.tr("task.viewer.clear"))
        chosen = menu.exec(self.mapToGlobal(pos))
        if chosen is act_now:
            self.set_now()
        elif chosen is act_clear:
            self.clear_value()


# ---------------------------------------------------------------------------
# 添加 / 更新任务对话框（含日历选择截至时间）
# ---------------------------------------------------------------------------
class TaskEditDialog(QDialog):
    """添加或更新任务。mode: 'add' | 'update'"""

    def __init__(self, mode: str = "add", task: dict = None, parent=None):
        super().__init__(parent)
        self._mode = mode
        self._task = task or {}
        if mode == "add":
            self.setWindowTitle(I18n.tr("task.dialog.add_title"))
        else:
            self.setWindowTitle(I18n.tr("task.dialog.update_title"))
        self.setMinimumWidth(480)

        layout = QFormLayout(self)

        self.ed_name = QLineEdit(self._task.get("name", ""))
        layout.addRow(I18n.tr("task.field.name"), self.ed_name)

        # 截至时间：日历 + 日期输入
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        deadline = self._task.get("deadline", "")
        if deadline:
            try:
                y, m, d = [int(x) for x in deadline.split("-")]
                self.calendar.setSelectedDate(date(y, m, d))
            except (ValueError, IndexError):
                self.calendar.setSelectedDate(date.today())
        else:
            self.calendar.setSelectedDate(date.today())
        self.ed_deadline = QLineEdit(deadline)
        self.ed_deadline.setPlaceholderText("YYYY-MM-DD")
        self.calendar.clicked.connect(
            lambda qd: self.ed_deadline.setText(qd.toString("yyyy-MM-dd"))
        )
        layout.addRow(I18n.tr("task.field.deadline"), self.ed_deadline)
        layout.addRow(I18n.tr("task.field.deadline_calendar"), self.calendar)

        # 状态
        self.cmb_status = QComboBox()
        for s in STATUS_OPTIONS:
            self.cmb_status.addItem(f"{s} {I18n.tr('task.status.' + _STATUS_KEYS[s])}", s)
        cur_status = self._task.get("status", "⏳")
        idx = self.cmb_status.findData(cur_status)
        if idx >= 0:
            self.cmb_status.setCurrentIndex(idx)
        layout.addRow(I18n.tr("task.field.status"), self.cmb_status)

        # 优先级
        self.cmb_priority = QComboBox()
        for p in PRIORITY_OPTIONS:
            if p:
                self.cmb_priority.addItem(f"{p} {I18n.tr('task.priority.' + p.lower())}", p)
            else:
                self.cmb_priority.addItem(I18n.tr("task.priority.none"), "")
        cur_priority = (self._task.get("priority") or "").strip().upper()
        pidx = self.cmb_priority.findData(cur_priority)
        if pidx >= 0:
            self.cmb_priority.setCurrentIndex(pidx)
        layout.addRow(I18n.tr("task.field.priority"), self.cmb_priority)

        # 标签
        self.ed_tags = QLineEdit(self._task.get("tags", ""))
        self.ed_tags.setPlaceholderText(I18n.tr("task.field.tags_hint"))
        layout.addRow(I18n.tr("task.field.tags"), self.ed_tags)

        # 预计耗时
        self.ed_estimate = QLineEdit(self._task.get("estimate", ""))
        self.ed_estimate.setPlaceholderText(I18n.tr("task.field.estimate_hint"))
        layout.addRow(I18n.tr("task.field.estimate"), self.ed_estimate)

        # 备注
        self.ed_remark = QTextEdit(self._task.get("remark", ""))
        self.ed_remark.setMaximumHeight(80)
        layout.addRow(I18n.tr("task.field.remark"), self.ed_remark)

        # 按钮
        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setText(I18n.tr("config.button.save"))
        btns.button(QDialogButtonBox.Cancel).setText(I18n.tr("config.button.cancel"))
        btns.accepted.connect(self._on_save)
        btns.rejected.connect(self.reject)
        layout.addRow(btns)

    def _on_save(self):
        name = self.ed_name.text().strip()
        if not name:
            QMessageBox.warning(self, I18n.tr("error.title"),
                                I18n.tr("task.error.name_required"))
            return
        deadline = self.ed_deadline.text().strip()
        if deadline:
            try:
                y, m, d = [int(x) for x in deadline.split("-")]
                date(y, m, d)
            except (ValueError, IndexError):
                QMessageBox.warning(self, I18n.tr("error.title"),
                                    I18n.tr("task.error.date_format"))
                return
        self.result_data = {
            "name": name,
            "deadline": deadline,
            "status": self.cmb_status.currentData(),
            "priority": self.cmb_priority.currentData(),
            "tags": self.ed_tags.text().strip(),
            "estimate": self.ed_estimate.text().strip(),
            "remark": self.ed_remark.toPlainText().strip(),
        }
        self.accept()


# ---------------------------------------------------------------------------
# 任务查看对话框（表格展示 + 操作按钮）
# ---------------------------------------------------------------------------
class TaskViewerDialog(QDialog):
    """查看本周任务，表格内联编辑：状态下拉、时间日历选择、行背景色按状态着色。

    保存策略:
      - cellWidget 变更只标记 dirty，不立即写文件
      - 用户点击「保存」按钮统一持久化
      - 关闭对话框时若有 dirty，弹窗提示保存/丢弃/取消
    """

    # 空值占位日期（配合 specialValueText 显示 "(无)"）
    _EMPTY_DATE = QDate(2000, 1, 1)
    _EMPTY_DATETIME = QDateTime(_EMPTY_DATE, QTime(0, 0))

    # 状态 → 行背景色（浅色）+ 状态格强调色
    _STATUS_BG = {
        "✅": "#E8F5E9",   # 浅绿
        "❌": "#ECEFF1",   # 浅灰
        "🔴": "#FFEBEE",   # 浅红
        "🔵": "#E3F2FD",   # 浅蓝
        "⏳": "#FFF8E1",   # 浅黄
        "⏸": "#F3E5F5",   # 浅紫
    }
    _STATUS_FG = {
        "✅": "#1B5E20",
        "❌": "#424242",
        "🔴": "#B71C1C",
        "🔵": "#0D47A1",
        "⏳": "#F57F17",
        "⏸": "#6A1B9A",
    }
    _DARK_STATUS_BG = {
        "✅": "#14301F",
        "❌": "#242A33",
        "🔴": "#3A1A1A",
        "🔵": "#16293F",
        "⏳": "#33270F",
        "⏸": "#2C203A",
    }
    _DARK_STATUS_FG = {
        "✅": "#6EE7A0",
        "❌": "#B6BFCB",
        "🔴": "#FCA5A5",
        "🔵": "#93C5FD",
        "⏳": "#FBBF24",
        "⏸": "#D8B4FE",
    }

    @classmethod
    def _status_palette(cls):
        """按当前主题返回 (背景表, 前景表)。"""
        from ui import theme
        if theme.is_dark():
            return cls._DARK_STATUS_BG, cls._DARK_STATUS_FG
        return cls._STATUS_BG, cls._STATUS_FG

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(I18n.tr("task.viewer.title"))
        # 按可用屏幕自适应：小屏笔记本也能放下，大屏最多 1500x760
        self.setMinimumSize(900, 480)
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.resize(min(geo.width() - 80, 1500), min(geo.height() - 100, 760))
        self._task_path = current_week_task_path()
        # 装配阶段禁用信号触发 dirty
        self._suspend_signals = False
        # 未保存的行集合
        self._dirty_rows = set()
        # 默认列宽比例（名称:备注 = 3:1）是否已在首次显示时应用
        self._ratio_applied = False
        self._build_ui()
        self._load_week_options()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # 周选择（可查看历史周任务）
        week_row = QHBoxLayout()
        week_row.addWidget(QLabel(I18n.tr("task.viewer.week")))
        self.cmb_week = QComboBox()
        self.cmb_week.setMinimumWidth(180)
        self.cmb_week.currentIndexChanged.connect(self._on_week_changed)
        week_row.addWidget(self.cmb_week)
        week_row.addStretch()
        layout.addLayout(week_row)

        # 路径提示
        self.lbl_path = QLabel()
        self.lbl_path.setObjectName("Muted")
        layout.addWidget(self.lbl_path)

        # 任务状态统计
        self.lbl_stats = QLabel()
        self.lbl_stats.setObjectName("TaskStats")
        layout.addWidget(self.lbl_stats)

        # 表格
        self.table = QTableWidget()
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels([
            I18n.tr("task.col.name"),
            I18n.tr("task.col.create_time"),
            I18n.tr("task.col.deadline"),
            I18n.tr("task.col.status"),
            I18n.tr("task.col.priority"),
            I18n.tr("task.col.tags"),
            I18n.tr("task.col.estimate"),
            I18n.tr("task.col.remaining"),
            I18n.tr("task.col.end_time"),
            I18n.tr("task.col.remark"),
        ])
        # 列宽策略:
        # - 名称: Interactive 可拖拽右侧边缘调整宽度
        # - 日期/时间/剩余/标签/耗时列: Fixed 固定宽度，用户无法拖拽
        # - 状态/优先级: ResizeToContents 自适应内容宽度
        # - 备注: Stretch 自动填充剩余空间
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(9, QHeaderView.Stretch)
        # 各列初始宽度（日期列足够显示 "2026-10-13 14:30:00"）
        self.table.setColumnWidth(0, 260)  # name
        self.table.setColumnWidth(1, 180)  # create_time
        self.table.setColumnWidth(2, 130)  # deadline
        self.table.setColumnWidth(5, 140)  # tags
        self.table.setColumnWidth(6, 110)  # estimate
        self.table.setColumnWidth(7, 100)  # remaining
        self.table.setColumnWidth(8, 180)  # end_time
        # 关闭换行显示（任务名才几个字不需要多行）
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        # 文本单元格（任务名/备注）可双击或按 F2/任意键进入编辑
        self.table.setEditTriggers(
            QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed |
            QTableWidget.AnyKeyPressed
        )
        # 文本单元格变更 → 标记 dirty（不直接持久化）
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table)

        # 按钮（保存按钮高亮显示 dirty 状态）
        btn_row = QHBoxLayout()
        self.btn_add = QPushButton(I18n.tr("task.viewer.add"))
        self.btn_delete = QPushButton(I18n.tr("task.viewer.delete"))
        self.btn_finish = QPushButton(I18n.tr("task.viewer.finish"))
        self.btn_save = QPushButton(I18n.tr("task.viewer.save"))
        self.btn_save.setStyleSheet("font-weight: bold;")
        self.btn_refresh = QPushButton(I18n.tr("task.viewer.refresh"))
        for b in (self.btn_add, self.btn_delete, self.btn_finish,
                  self.btn_save, self.btn_refresh):
            btn_row.addWidget(b)
        btn_row.addStretch()
        close_btn = QPushButton(I18n.tr("config.button.cancel"))
        close_btn.clicked.connect(self._on_close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.btn_add.clicked.connect(self._on_add_inline)
        self.btn_delete.clicked.connect(self._on_delete)
        self.btn_finish.clicked.connect(self._on_finish)
        self.btn_save.clicked.connect(self._on_save)
        self.btn_refresh.clicked.connect(self._on_refresh)

    def _load_week_options(self):
        """填充周下拉框，选中当前 _task_path。"""
        self.cmb_week.blockSignals(True)
        self.cmb_week.clear()
        for label, path in tm.list_task_weeks():
            self.cmb_week.addItem(label, path)
        idx = self.cmb_week.findData(self._task_path)
        if idx < 0:
            label = os.path.basename(self._task_path).replace("-Task.md", "")
            self.cmb_week.addItem(label, self._task_path)
            idx = self.cmb_week.count() - 1
        self.cmb_week.setCurrentIndex(idx)
        self.cmb_week.blockSignals(False)

    def _on_week_changed(self, _index: int):
        """切换任务周期；有未保存改动时先确认。"""
        path = self.cmb_week.currentData()
        if not path or path == self._task_path:
            return
        if self._dirty_rows:
            reply = QMessageBox.question(
                self, I18n.tr("task.viewer.unsaved_title"),
                I18n.tr("task.viewer.unsaved_confirm"),
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes
            )
            if reply == QMessageBox.Yes:
                self._on_save()
            elif reply == QMessageBox.Cancel:
                self._load_week_options()  # 回到原来的周
                return
            # No → 丢弃改动后切换
        self._task_path = path
        self.refresh()

    def showEvent(self, event):  # noqa: N802 (Qt 命名)
        """首次显示时按 3:1 设置名称列与备注列的默认宽度。"""
        super().showEvent(event)
        if not self._ratio_applied:
            self._apply_name_remark_ratio()
            self._ratio_applied = True

    def _apply_name_remark_ratio(self):
        """名称列(Interactive) 与 备注列(Stretch) 默认宽度按 3:1 分配。

        从表格视口实际宽度中扣除其余固定/自适应列所占像素，
        剩余空间 3/4 给名称列，备注列 Stretch 自动占 1/4。
        """
        # 非名称/备注列：1 创建时间, 2 截至时间, 3 状态, 4 剩余时间, 5 结束时间
        occupied = sum(self.table.columnWidth(c) for c in (1, 2, 3, 4, 5))
        avail = self.table.viewport().width() - occupied
        if avail >= 120:
            self.table.setColumnWidth(0, int(avail * 0.75))

    # ------------------------------------------------------------------
    # 装配 / 刷新
    # ------------------------------------------------------------------
    def refresh(self):
        """从文件重新加载表格。会丢弃未保存改动。"""
        self._suspend_signals = True
        self._dirty_rows.clear()
        try:
            self.lbl_path.setText(f"{I18n.tr('task.viewer.file')}: {self._task_path}")
            from core.task_manager import get_task_stats, stats_summary_text
            stats = get_task_stats(self._task_path)
            self.lbl_stats.setText(stats_summary_text(stats, I18n.current_lang()))
            tasks = parse_tasks(self._task_path)
            self.table.setRowCount(len(tasks))
            for i, t in enumerate(tasks):
                self._set_row_widgets(i, t)
        finally:
            self._suspend_signals = False
            self._update_save_button()

    def _set_row_widgets(self, row: int, task: dict):
        """为某行装配各列 cellWidget。空值用 specialValueText 显示 '(无)'。"""
        # col 0: 任务名（文本，垂直居中）
        name_item = QTableWidgetItem(task["name"])
        name_item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.table.setItem(row, 0, name_item)

        # col 1: 创建时间（生成后只读不可变，屏蔽滚轮）
        cdt = self._make_datetime_edit(task["create_time"], read_only=True)
        self.table.setCellWidget(row, 1, cdt)

        # col 2: 截至时间（可空，屏蔽滚轮）
        ddt = _NoWheelDateEdit()
        ddt.setCalendarPopup(True)
        ddt.setDisplayFormat("yyyy-MM-dd")
        ddt.setMinimumDate(self._EMPTY_DATE)
        ddt.setSpecialValueText(I18n.tr("task.viewer.empty_value"))
        d = self._parse_qdate(task["deadline"])
        ddt.setDate(d if d else self._EMPTY_DATE)
        ddt.dateChanged.connect(lambda *_: self._on_deadline_changed(row))
        self.table.setCellWidget(row, 2, ddt)

        # col 3: 状态（下拉）
        cmb = QComboBox()
        for s in STATUS_OPTIONS:
            cmb.addItem(f"{s} {I18n.tr('task.status.' + _STATUS_KEYS[s])}", s)
        idx = cmb.findData(task["status"])
        if idx >= 0:
            cmb.setCurrentIndex(idx)
        cmb.currentIndexChanged.connect(
            lambda *_: self._on_status_changed(row)
        )
        self.table.setCellWidget(row, 3, cmb)

        # col 4: 优先级（下拉）
        pcmb = QComboBox()
        for p in PRIORITY_OPTIONS:
            if p:
                pcmb.addItem(f"{p} {I18n.tr('task.priority.' + p.lower())}", p)
            else:
                pcmb.addItem(I18n.tr("task.priority.none"), "")
        pidx = pcmb.findData((task.get("priority") or "").strip().upper())
        if pidx >= 0:
            pcmb.setCurrentIndex(pidx)
        pcmb.currentIndexChanged.connect(lambda *_: self._on_priority_changed(row))
        self.table.setCellWidget(row, 4, pcmb)

        # col 5: 标签（文本，逗号分隔）
        tags_item = QTableWidgetItem(task.get("tags", ""))
        tags_item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.table.setItem(row, 5, tags_item)

        # col 6: 预计耗时（文本，如 2h / 30m）
        estimate_item = QTableWidgetItem(task.get("estimate", ""))
        estimate_item.setTextAlignment(Qt.AlignCenter)
        self.table.setItem(row, 6, estimate_item)

        # col 7: 剩余时间（UI 实时计算，不写入文件；仅进行中显示，按紧迫性着色）
        rem_item = QTableWidgetItem("")
        rem_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        rem_item.setTextAlignment(Qt.AlignCenter)
        self.table.setItem(row, 7, rem_item)

        # col 8: 结束时间（可空）
        edt = self._make_datetime_edit(task["end_time"], end_time=True)
        edt.dateTimeChanged.connect(lambda *_: self._mark_dirty(row))
        self.table.setCellWidget(row, 8, edt)

        # col 9: 备注（文本，垂直居中）
        remark_item = QTableWidgetItem(task["remark"])
        remark_item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.table.setItem(row, 9, remark_item)

        # 行背景色按状态着色 + 计算剩余时间
        self._apply_row_color(row, task["status"])
        self._update_remaining(row, task["status"])

    def _make_datetime_edit(self, value: str, read_only: bool = False,
                            end_time: bool = False) -> QDateTimeEdit:
        """生成支持空值的 QDateTimeEdit，屏蔽滚轮事件。

        Args:
            value: 时间字符串，空则显示 '(无)'
            read_only: True 则只读（创建时间生成后不可变）
            end_time: True 则用结束时间编辑器（选日期补当前时间 + 右键清空）
        """
        edt = _EndTimeDateTimeEdit() if end_time else _NoWheelDateTimeEdit()
        edt.setCalendarPopup(True)
        edt.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        edt.setMinimumDateTime(self._EMPTY_DATETIME)
        edt.setSpecialValueText(I18n.tr("task.viewer.empty_value"))
        dt = self._parse_qdatetime(value)
        edt.setDateTime(dt if dt else self._EMPTY_DATETIME)
        if read_only:
            # 只读：不允许编辑、无上下按钮、无日历弹窗
            edt.setReadOnly(True)
            edt.setButtonSymbols(QAbstractSpinBox.NoButtons)
            edt.setCalendarPopup(False)
        return edt

    # ------------------------------------------------------------------
    # 剩余时间（UI 实时计算，不落盘）
    # ------------------------------------------------------------------
    @staticmethod
    def _remaining_days(deadline_str: str):
        """剩余整天数（向上补满）。无有效截至时间返回 None。

        规则（以截至日当天 23:59:59 为终点）:
          - 不足一整天（含当天到期、已过期）: 0
          - 超过一天不满整数天: 向上补满（如 1.58 → 2）
        """
        if not deadline_str:
            return None
        try:
            y, m, d = [int(x) for x in deadline_str.split("-")]
            dl = date(y, m, d)
        except (ValueError, IndexError):
            return None
        end = datetime(dl.year, dl.month, dl.day, 23, 59, 59)
        diff_days = (end - datetime.now()).total_seconds() / 86400.0
        if diff_days < 1:
            return 0
        return ceil(diff_days)

    @classmethod
    def _remaining_style(cls, days: int):
        """按紧迫性返回 (背景色, 前景色): 0=红，1-2=橙，3-5=黄，>5=绿。"""
        from ui import theme
        if theme.is_dark():
            if days <= 0:
                return "#3A1A1A", "#FCA5A5"
            if days <= 2:
                return "#3A2A12", "#FBBF24"
            if days <= 5:
                return "#332E10", "#FDE68A"
            return "#14301F", "#6EE7A0"
        if days <= 0:
            return "#FFCDD2", "#B71C1C"
        if days <= 2:
            return "#FFE0B2", "#E65100"
        if days <= 5:
            return "#FFF9C4", "#F57F17"
        return "#C8E6C9", "#1B5E20"

    def _on_deadline_changed(self, row: int):
        """截至时间变更：标记 dirty 并重算剩余时间。"""
        if self._suspend_signals:
            return
        self._mark_dirty(row)
        self._update_remaining(row)

    def _update_remaining(self, row: int, status: str = None):
        """刷新某行「剩余时间」格。

        - 仅状态为「进行中」(🔵) 才显示天数；其它状态（含已完成）该格清空
        - 数字按紧迫性着色（0=红，1-2=橙，3-5=黄，>5=绿）
        """
        item = self.table.item(row, 7)
        if item is None:
            item = QTableWidgetItem("")
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 7, item)

        if status is None:
            cmb = self.table.cellWidget(row, 3)
            status = cmb.currentData() if cmb else "⏳"

        if status != "🔵":
            # 非进行中：不做时间管理，清空该格（背景融入行色）
            item.setText("")
            bg_map, fg_map = self._status_palette()
            bg = bg_map.get(status)
            if bg:
                item.setBackground(QColor(bg))
            item.setForeground(QColor(fg_map.get(status, "#424242")))
            return

        ddt = self.table.cellWidget(row, 2)
        deadline = ""
        if ddt and ddt.date() != self._EMPTY_DATE:
            deadline = ddt.date().toString("yyyy-MM-dd")
        days = self._remaining_days(deadline)
        if days is None:
            # 无有效截至时间：清空并融入行背景
            item.setText("")
            bg_map, fg_map = self._status_palette()
            bg = bg_map.get(status)
            if bg:
                item.setBackground(QColor(bg))
            item.setForeground(QColor(fg_map.get(status, "#424242")))
            return
        item.setText(I18n.tr("task.remaining.days", days=days))
        bg, fg = self._remaining_style(days)
        item.setBackground(QColor(bg))
        item.setForeground(QColor(fg))

    def _apply_row_color(self, row: int, status: str):
        """按状态给整行上背景色。

        - 文本格（任务名/备注）：用 setBackground 着色
        - 状态格（QComboBox）：用 stylesheet 着色（无日历弹窗，不受影响）
        - 日期/时间格（QDateTimeEdit/QDateEdit）：不着色，避免 stylesheet
          影响日历弹窗顶部的年/月标签可读性
        """
        bg_map, fg_map = self._status_palette()
        bg = bg_map.get(status)
        fg = fg_map.get(status)
        if not bg:
            return
        bg_color = QColor(bg)
        # 文本格
        for col in (0, 9):
            item = self.table.item(row, col)
            if item:
                item.setBackground(bg_color)
        # 只给状态格（QComboBox）设 stylesheet，它没有日历弹窗
        cmb = self.table.cellWidget(row, 3)
        if cmb:
            if fg:
                cmb.setStyleSheet(
                    f"QComboBox {{ background-color: {bg}; color: {fg}; font-weight: bold; }}"
                )
            else:
                cmb.setStyleSheet(
                    f"QComboBox {{ background-color: {bg}; }}"
                )

    # ------------------------------------------------------------------
    # 工具：字符串 ↔ QDate/QDateTime
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_qdate(s: str):
        if not s:
            return None
        d = QDate.fromString(s, "yyyy-MM-dd")
        return d if d.isValid() else None

    @staticmethod
    def _parse_qdatetime(s: str):
        if not s:
            return None
        dt = QDateTime.fromString(s, "yyyy-MM-dd HH:mm:ss")
        if not dt.isValid():
            dt = QDateTime.fromString(s, "yyyy-MM-dd HH:mm")
        return dt if dt.isValid() else None

    # ------------------------------------------------------------------
    # dirty 跟踪 / 保存
    # ------------------------------------------------------------------
    def _on_item_changed(self, item: QTableWidgetItem):
        """文本单元格变更 → 标记 dirty。"""
        if self._suspend_signals:
            return
        self._mark_dirty(item.row())

    def _mark_dirty(self, row: int):
        """标记某行为已修改未保存。"""
        if self._suspend_signals:
            return
        self._dirty_rows.add(row)
        self._update_save_button()

    def _on_status_changed(self, row: int):
        """状态变化：立即重新着色 + 联动 end_time。"""
        if self._suspend_signals:
            return
        cmb = self.table.cellWidget(row, 3)
        if not cmb:
            return
        new_status = cmb.currentData()
        self._apply_row_color(row, new_status)
        # 重算剩余时间：非进行中时该格清空
        self._update_remaining(row, new_status)

        # 联动 end_time：切到 ✅/❌ 且空 → 填当前时间；切回其他 → 清空
        edt = self.table.cellWidget(row, 8)
        if not edt:
            return
        self._suspend_signals = True
        try:
            if new_status in ("✅", "❌"):
                if edt.dateTime() == self._EMPTY_DATETIME:
                    edt.setDateTime(QDateTime.currentDateTime())
            else:
                if edt.dateTime() != self._EMPTY_DATETIME:
                    edt.setDateTime(self._EMPTY_DATETIME)
        finally:
            self._suspend_signals = False
        self._mark_dirty(row)

    def _on_priority_changed(self, row: int):
        """优先级变化：只标记 dirty，保存时统一写回。"""
        if self._suspend_signals:
            return
        self._mark_dirty(row)

    def _update_save_button(self):
        """根据 dirty 状态更新保存按钮文本与样式。"""
        if self._dirty_rows:
            self.btn_save.setText(f"{I18n.tr('task.viewer.save')} ({len(self._dirty_rows)} *)")
            self.btn_save.setStyleSheet(
                "font-weight: bold; background-color: #FFE0B2;"
            )
        else:
            self.btn_save.setText(I18n.tr("task.viewer.save"))
            self.btn_save.setStyleSheet("font-weight: bold;")

    def _read_row(self, row: int) -> dict:
        """读取某行所有 cellWidget 当前值。空值返回空字符串。"""
        name_item = self.table.item(row, 0)
        name = name_item.text().strip() if name_item else ""

        cdt = self.table.cellWidget(row, 1)
        create_time = ""
        if cdt and cdt.dateTime() != self._EMPTY_DATETIME:
            create_time = cdt.dateTime().toString("yyyy-MM-dd HH:mm:ss")

        ddt = self.table.cellWidget(row, 2)
        deadline = ""
        if ddt and ddt.date() != self._EMPTY_DATE:
            deadline = ddt.date().toString("yyyy-MM-dd")

        cmb = self.table.cellWidget(row, 3)
        status = cmb.currentData() if cmb else "⏳"

        pcmb = self.table.cellWidget(row, 4)
        priority = pcmb.currentData() if pcmb else ""

        tags_item = self.table.item(row, 5)
        tags = tags_item.text() if tags_item else ""

        estimate_item = self.table.item(row, 6)
        estimate = estimate_item.text() if estimate_item else ""

        edt = self.table.cellWidget(row, 8)
        end_time = ""
        if edt and edt.dateTime() != self._EMPTY_DATETIME:
            end_time = edt.dateTime().toString("yyyy-MM-dd HH:mm:ss")

        remark_item = self.table.item(row, 9)
        remark = remark_item.text() if remark_item else ""

        return {
            "name": name or I18n.tr("task.unnamed"),
            "create_time": create_time,
            "deadline": deadline,
            "status": status,
            "priority": priority,
            "tags": tags,
            "estimate": estimate,
            "end_time": end_time,
            "remark": remark,
        }

    def _on_save(self):
        """把当前表格所有行一次性写回文件。"""
        if not self._dirty_rows:
            return
        # 读全部行（不只是 dirty，确保文件结构一致）
        all_tasks = [self._read_row(r) for r in range(self.table.rowCount())]
        from core.task_manager import _write_tasks
        _write_tasks(self._task_path, all_tasks)
        self._dirty_rows.clear()
        self._update_save_button()
        # 更新统计
        from core.task_manager import get_task_stats, stats_summary_text
        stats = get_task_stats(self._task_path)
        self.lbl_stats.setText(stats_summary_text(stats, I18n.current_lang()))
        show_toast(self, I18n.tr("task.viewer.saved"))

    def _on_refresh(self):
        """刷新：若有未保存改动，先确认。"""
        if self._dirty_rows:
            reply = QMessageBox.question(
                self, I18n.tr("task.viewer.unsaved_title"),
                I18n.tr("task.viewer.unsaved_confirm"),
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes
            )
            if reply == QMessageBox.Yes:
                self._on_save()
            elif reply == QMessageBox.Cancel:
                return
            # No → 丢弃改动继续刷新
        self.refresh()

    def _on_close(self):
        """关闭按钮：若有 dirty，提示保存。"""
        if not self._dirty_rows:
            self.reject()
            return
        reply = QMessageBox.question(
            self, I18n.tr("task.viewer.unsaved_title"),
            I18n.tr("task.viewer.unsaved_confirm"),
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
            QMessageBox.Yes
        )
        if reply == QMessageBox.Yes:
            self._on_save()
            self.reject()
        elif reply == QMessageBox.No:
            self.reject()
        # Cancel → 保持打开

    # ------------------------------------------------------------------
    # 按钮槽
    # ------------------------------------------------------------------
    def _on_add_inline(self):
        """直接添加一个默认任务（create_time=now），刷新后表格末行可内联编辑。

        deadline 与 end_time 留空，由用户后续填写。
        """
        # 先保存当前未保存改动，避免被新行冲掉
        if self._dirty_rows:
            self._on_save()
        # add_task 内部 create_time = now（写入时刻即任务创建时刻）
        add_task(self._task_path, name="新任务",
                 deadline="", status="⏳", remark="")
        self.refresh()
        last = self.table.rowCount() - 1
        if last >= 0:
            self.table.selectRow(last)
            item = self.table.item(last, 0)
            if item:
                self.table.editItem(item)
                # 用户改完名字后保存按钮会亮起，提示需手动保存

    def _on_delete(self):
        row = self._selected_row()
        if row < 0:
            return
        reply = QMessageBox.question(
            self, I18n.tr("task.viewer.finish_confirm_title"),
            I18n.tr("task.viewer.delete_confirm"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            # 先保存其他未保存改动
            if self._dirty_rows:
                self._on_save()
            tasks = parse_tasks(self._task_path)
            if 0 <= row < len(tasks):
                del tasks[row]
                from core.task_manager import _write_tasks
                _write_tasks(self._task_path, tasks)
                self.refresh()

    def _on_finish(self):
        """结束任务：直接置 status=✅ 并填 end_time=now，立即写文件。"""
        row = self._selected_row()
        if row < 0:
            return
        reply = QMessageBox.question(
            self, I18n.tr("task.viewer.finish_confirm_title"),
            I18n.tr("task.viewer.finish_confirm"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            if self._dirty_rows:
                self._on_save()
            finish_task(self._task_path, row)
            self.refresh()

    def _selected_row(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, I18n.tr("info.title"),
                                    I18n.tr("task.error.select_task"))
            return -1
        return rows[0].row()

    @staticmethod
    def _color_status(item: QTableWidgetItem, status: str):
        """旧接口保留（兼容外部调用），现已被 _apply_row_color 取代。"""
        if status == "✅":
            item.setForeground(QColor("#2E7D32"))
        elif status in ("🔴",):
            item.setForeground(QColor("#C62828"))
        elif status == "❌":
            item.setForeground(QColor("#757575"))


# ---------------------------------------------------------------------------
# 便捷入口：直接打开添加/更新/结束对话框
# ---------------------------------------------------------------------------
def open_add_task(parent=None) -> bool:
    """打开添加任务对话框，并统一通过任务服务写入本周。"""
    dlg = TaskEditDialog("add", parent=parent)
    if dlg.exec() == QDialog.Accepted:
        from services.task_service import TaskService
        TaskService.instance().add(**dlg.result_data)
        return True
    return False


def open_update_task(parent=None) -> bool:
    """打开更新任务对话框（先选择任务）。"""
    path = current_week_task_path()
    tasks = parse_tasks(path)
    if not tasks:
        QMessageBox.information(parent, I18n.tr("info.title"),
                                I18n.tr("task.error.no_tasks"))
        return False
    # 用一个简单选择对话框
    from PySide6.QtWidgets import QInputDialog
    names = [f"{t['name']} ({t['status']})" for t in tasks]
    choice, ok = QInputDialog.getItem(
        parent, I18n.tr("task.dialog.update_title"),
        I18n.tr("task.viewer.select_task"), names, 0, False
    )
    if not ok:
        return False
    idx = names.index(choice)
    dlg = TaskEditDialog("update", task=tasks[idx], parent=parent)
    if dlg.exec() == QDialog.Accepted:
        update_task(path, idx, **dlg.result_data)
        from services.task_service import TaskService
        TaskService.instance().reload()
        return True
    return False


def open_finish_task(parent=None) -> bool:
    """结束任务：选择任务并标记完成。"""
    path = current_week_task_path()
    tasks = parse_tasks(path)
    if not tasks:
        QMessageBox.information(parent, I18n.tr("info.title"),
                                I18n.tr("task.error.no_tasks"))
        return False
    from PySide6.QtWidgets import QInputDialog
    names = [f"{t['name']} ({t['status']})" for t in tasks]
    choice, ok = QInputDialog.getItem(
        parent, I18n.tr("task.viewer.finish_confirm_title"),
        I18n.tr("task.viewer.select_task"), names, 0, False
    )
    if not ok:
        return False
    idx = names.index(choice)
    reply = QMessageBox.question(
        parent, I18n.tr("task.viewer.finish_confirm_title"),
        I18n.tr("task.viewer.finish_confirm"),
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No
    )
    if reply == QMessageBox.Yes:
        finish_task(path, idx)
        from services.task_service import TaskService
        TaskService.instance().reload()
        return True
    return False

"""统计页：完成趋势、状态/优先级/标签分布与近 4 周完成对比。"""
import csv
import os
from collections import Counter
from datetime import date, datetime, timedelta

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLabel, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QToolTip, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from config.settings import AppSettings
from core.task_manager import (
    STATUS_OPTIONS, current_week_task_path, format_minutes,
    parse_estimate_minutes,
)
from services.task_service import TaskService
from ui import theme
from ui.components import Card, EmptyState, PageHeader, StatTile, show_toast

_STATUS_KEYS = {
    "⏳": "todo", "🔵": "doing", "⏸": "pause",
    "🔴": "blocked", "✅": "done", "❌": "canceled",
}
_STATUS_TONE = {
    "⏳": "warning", "🔵": "brand", "⏸": "neutral",
    "🔴": "danger", "✅": "success", "❌": "neutral",
}
_PRIORITY_TONE = {"P0": "danger", "P1": "warning", "P2": "brand", "": "neutral"}
_CLOSED = ("✅", "❌")


def _parse_date(value: str):
    text = (value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _split_tags(value: str) -> list:
    return [t.strip() for t in (value or "").replace("，", ",").split(",") if t.strip()]


def _status_label(status: str) -> str:
    return I18n.tr("task.status." + _STATUS_KEYS.get(status, "todo"))


class _TrendChart(QWidget):
    """轻量折线图：只依赖 QPainter，颜色全部取主题令牌。"""

    def __init__(self, points: list, parent=None):
        super().__init__(parent)
        self._points = points
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        width = self.width()
        height = self.height()
        left, right, top, bottom = 10, 10, 12, 26
        plot_w = max(1, width - left - right)
        plot_h = max(1, height - top - bottom)

        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)

        grid_pen = QPen(QColor(theme.color("border")))
        grid_pen.setWidth(1)
        for i in range(3):
            y = top + plot_h * i / 2
            painter.setPen(grid_pen)
            painter.drawLine(left, int(y), left + plot_w, int(y))

        if not self._points:
            painter.setPen(QColor(theme.color("text_muted")))
            painter.drawText(self.rect(), Qt.AlignCenter, I18n.tr("stats.trend.empty"))
            return

        peak = max((count for _day, count in self._points), default=0)
        scale = max(1, peak)
        count = len(self._points)
        step = plot_w / max(1, count - 1)
        points = []
        for i, (_day, value) in enumerate(self._points):
            x = left + step * i
            y = top + plot_h * (1 - value / scale)
            points.append(QPointF(x, y))

        area = QPainterPath(QPointF(points[0].x(), top + plot_h))
        for point in points:
            area.lineTo(point)
        area.lineTo(points[-1].x(), top + plot_h)
        area.closeSubpath()
        fill = QColor(theme.color("brand_soft"))
        painter.fillPath(area, fill)

        line = QPainterPath(points[0])
        for point in points[1:]:
            line.lineTo(point)
        pen = QPen(QColor(theme.color("brand")))
        pen.setWidth(2)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(line)

        if count <= 10:
            painter.setBrush(QColor(theme.color("brand")))
            for point in points:
                painter.drawEllipse(point, 3, 3)
            painter.setBrush(Qt.NoBrush)

        painter.setPen(QColor(theme.color("text_muted")))
        metrics = painter.fontMetrics()
        for index in sorted({0, count // 2, count - 1}):
            day = self._points[index][0]
            text = day.strftime("%m-%d")
            text_w = metrics.horizontalAdvance(text)
            x = left + step * index - text_w / 2
            x = min(max(left, x), left + plot_w - text_w)
            painter.drawText(int(x), height - 8, text)


class _Heatmap(QWidget):
    """近 52 周完成密度网格：颜色越深，当天完成越多。"""

    WEEKS = 52
    _GAP = 3
    _HEIGHT = 116

    day_clicked = Signal(object)

    def __init__(self, by_day: dict, parent=None):
        super().__init__(parent)
        self._by_day = by_day
        self._cells = []
        self.setFixedHeight(self._HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def _cell_at(self, pos):
        for rect, day, count in reversed(self._cells):
            if rect.contains(QPointF(pos)):
                return day, count
        return None

    def mouseMoveEvent(self, event):  # noqa: N802
        hit = self._cell_at(event.position() if hasattr(event, "position") else event.pos())
        if hit is None:
            QToolTip.hideText()
            return
        day, count = hit
        QToolTip.showText(
            event.globalPosition().toPoint() if hasattr(event, "globalPosition")
            else event.globalPos(),
            I18n.tr("stats.heatmap.tooltip", date=day.isoformat(), count=count),
            self,
        )

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        hit = self._cell_at(event.position() if hasattr(event, "position") else event.pos())
        if hit is not None:
            self.day_clicked.emit(hit[0])

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        width = max(200, self.width() - 2)
        height = self.height()
        cell = min(
            (width - self._GAP * (self.WEEKS - 1)) / self.WEEKS,
            (height - 12 - self._GAP * 6) / 7,
        )
        cell = max(3.0, cell)
        grid_h = 7 * (cell + self._GAP) - self._GAP
        top = max(2.0, (height - grid_h) / 2)
        today = date.today()
        week_end = today + timedelta(days=6 - today.weekday())
        start = week_end - timedelta(days=self.WEEKS * 7 - 1)
        start -= timedelta(days=start.weekday())

        empty = QColor(theme.color("surface_alt"))
        brand = QColor(theme.color("brand"))
        self._cells = []
        painter.setPen(Qt.NoPen)
        for column in range(self.WEEKS):
            for row in range(7):
                day = start + timedelta(days=column * 7 + row)
                if day > today:
                    continue
                count = self._by_day.get(day, 0)
                if count:
                    color = QColor(brand)
                    color.setAlpha({1: 70, 2: 120, 3: 175}.get(min(count, 3), 230))
                else:
                    color = empty
                painter.setBrush(color)
                rect = QRectF(column * (cell + self._GAP) + 1,
                              top + row * (cell + self._GAP), cell, cell)
                painter.drawRoundedRect(rect, 2, 2)
                self._cells.append((rect, day, count))


def _bar_block(items: list) -> QWidget:
    """把 [(label, value, tone)] 画成一组横向条形。"""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)
    peak = max((value for _label, value, _tone in items), default=0) or 1
    for label, value, tone in items:
        row = QHBoxLayout()
        row.setSpacing(10)
        name = QLabel(label)
        name.setMinimumWidth(88)
        name.setMaximumWidth(120)
        row.addWidget(name)

        bar = QProgressBar()
        bar.setRange(0, peak)
        bar.setValue(value)
        bar.setTextVisible(False)
        bar.setFixedHeight(8)
        bar.setProperty("tone", tone)
        bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row.addWidget(bar, 1)

        count = QLabel(str(value))
        count.setObjectName("Muted")
        count.setMinimumWidth(28)
        count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(count)
        layout.addLayout(row)
    return box


class StatsPage(QScrollArea):
    """统计页：全部任务记录的可视化汇总。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PageScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._s = AppSettings()
        self._range = int(self._s.get("ui.stats.range", 7) or 7)
        if self._range not in (7, 30):
            self._range = 7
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
        return TaskService.instance().all_tasks()

    def _completed_by_day(self, tasks: list) -> dict:
        counts = {}
        for task in tasks:
            if task.get("status") != "✅":
                continue
            done = _parse_date(task.get("end_time", ""))
            if done:
                counts[done] = counts.get(done, 0) + 1
        return counts

    # ------------------------------------------------------------------
    # 布局
    # ------------------------------------------------------------------
    def _build_content(self) -> QWidget:
        today = date.today()
        tasks = self._tasks()
        done = sum(1 for t in tasks if t.get("status") == "✅")
        canceled = sum(1 for t in tasks if t.get("status") == "❌")
        overdue = sum(
            1 for t in tasks
            if t.get("status") not in _CLOSED
            and (_parse_date(t.get("deadline", "")) or date.max) < today
        )
        week_start = today - timedelta(days=today.weekday())
        done_week = sum(
            1 for t in tasks
            if t.get("status") == "✅"
            and week_start <= (_parse_date(t.get("end_time", "")) or date.min) <= today
        )
        denominator = max(1, len(tasks) - canceled)
        rate = int(round(done * 100 / denominator))

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(20)

        header = PageHeader(I18n.tr("stats.title"), I18n.tr("stats.subtitle"))
        export_btn = QPushButton(I18n.tr("stats.action.export"))
        export_btn.setProperty("role", "ghost")
        export_btn.clicked.connect(self._export)
        refresh_btn = QPushButton(I18n.tr("stats.action.refresh"))
        refresh_btn.setProperty("role", "ghost")
        refresh_btn.clicked.connect(self.refresh)
        header.add_action(export_btn)
        header.add_action(refresh_btn)
        root.addWidget(header)

        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        tiles.addWidget(StatTile(I18n.tr("stats.tile.total"), str(len(tasks)), "brand"))
        rate_tone = "neutral" if not tasks else ("success" if rate >= 60 else "warning")
        tiles.addWidget(StatTile(I18n.tr("stats.tile.rate"), f"{rate}%", rate_tone))
        tiles.addWidget(StatTile(I18n.tr("stats.tile.done_week"), str(done_week), "success"))
        tiles.addWidget(StatTile(I18n.tr("stats.tile.overdue"), str(overdue),
                                  "danger" if overdue else "neutral"))
        root.addLayout(tiles)

        if not tasks:
            root.addWidget(EmptyState(
                "stats", I18n.tr("stats.empty.title"), I18n.tr("stats.empty.hint")
            ))
            root.addStretch()
            return content

        body = QHBoxLayout()
        body.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(16)
        left.addWidget(self._trend_card(tasks))
        left.addWidget(self._heatmap_card(tasks))
        left.addWidget(self._weeks_card(tasks, today))
        left.addWidget(self._workload_card())
        left.addStretch()

        right = QVBoxLayout()
        right.setSpacing(16)
        right.addWidget(self._status_card(tasks))
        right.addWidget(self._priority_card(tasks))
        right.addWidget(self._tags_card(tasks))
        right.addStretch()

        body.addLayout(left, 3)
        body.addLayout(right, 2)
        root.addLayout(body)
        root.addStretch()
        return content

    def _trend_card(self, tasks: list) -> Card:
        card = Card(I18n.tr("stats.trend.title"))
        group = QButtonGroup(card)
        group.setExclusive(True)
        for value, key in ((7, "stats.range.7"), (30, "stats.range.30")):
            button = QPushButton(I18n.tr(key))
            button.setProperty("role", "segment")
            button.setCheckable(True)
            button.setChecked(self._range == value)
            button.clicked.connect(lambda _c=False, v=value: self._set_range(v))
            group.addButton(button)
            card.add_header_action(button)

        by_day = self._completed_by_day(tasks)
        today = date.today()
        points = [
            (today - timedelta(days=offset),
             by_day.get(today - timedelta(days=offset), 0))
            for offset in range(self._range - 1, -1, -1)
        ]
        card.body.addWidget(_TrendChart(points))
        return card

    def _heatmap_card(self, tasks: list) -> Card:
        card = Card(I18n.tr("stats.heatmap.title"))
        heatmap = _Heatmap(self._completed_by_day(tasks))
        heatmap.day_clicked.connect(self._open_day)
        card.body.addWidget(heatmap)
        hint = QLabel(I18n.tr("stats.heatmap.hint"))
        hint.setObjectName("Muted")
        card.body.addWidget(hint)
        return card

    def _open_day(self, day):
        """点击热力图日期跳转任务页日历视图并选中当天。"""
        window = self.window()
        if not hasattr(window, "navigate"):
            return
        window.navigate("tasks")
        page = window.page("tasks") if hasattr(window, "page") else None
        if page is not None and hasattr(page, "focus_date"):
            page.focus_date(day)

    def _workload_card(self) -> Card:
        """本周任务预计耗时汇总：总量 / 已完成 / 剩余。"""
        card = Card(I18n.tr("stats.workload.title"))
        tasks = TaskService.instance().list_tasks(current_week_task_path())
        total = done = 0
        for task in tasks:
            minutes = parse_estimate_minutes(task.get("estimate"))
            if not minutes:
                continue
            total += minutes
            if task.get("status") == "✅":
                done += minutes
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(StatTile(
            I18n.tr("stats.workload.total"), format_minutes(total), "brand"
        ))
        row.addWidget(StatTile(
            I18n.tr("stats.workload.done"), format_minutes(done), "success"
        ))
        row.addWidget(StatTile(
            I18n.tr("stats.workload.left"), format_minutes(max(0, total - done)),
            "warning" if total > done else "neutral",
        ))
        card.body.addLayout(row)
        hint = QLabel(I18n.tr("stats.workload.hint"))
        hint.setObjectName("Muted")
        card.body.addWidget(hint)
        return card

    def _weeks_card(self, tasks: list, today: date) -> Card:
        card = Card(I18n.tr("stats.weeks.title"))
        by_day = self._completed_by_day(tasks)
        monday = today - timedelta(days=today.weekday())
        row = QHBoxLayout()
        row.setSpacing(12)
        for offset in range(3, -1, -1):
            start = monday - timedelta(days=7 * offset)
            end = start + timedelta(days=6)
            count = sum(value for day, value in by_day.items() if start <= day <= end)
            label = (I18n.tr("stats.weeks.this") if offset == 0
                     else start.strftime("%m-%d"))
            row.addWidget(StatTile(label, str(count), "brand" if offset == 0 else "neutral"))
        card.body.addLayout(row)
        return card

    def _status_card(self, tasks: list) -> Card:
        card = Card(I18n.tr("stats.status.title"))
        counts = Counter(t.get("status", "") for t in tasks)
        items = [
            (_status_label(status), counts.get(status, 0), _STATUS_TONE.get(status, "neutral"))
            for status in STATUS_OPTIONS
        ]
        card.body.addWidget(_bar_block(items))
        return card

    def _priority_card(self, tasks: list) -> Card:
        card = Card(I18n.tr("stats.priority.title"))
        counts = Counter((t.get("priority") or "").strip().upper() for t in tasks)
        items = []
        for level in ("P0", "P1", "P2"):
            items.append((level, counts.get(level, 0), _PRIORITY_TONE[level]))
        items.append((I18n.tr("task.priority.none"), counts.get("", 0), "neutral"))
        card.body.addWidget(_bar_block(items))
        return card

    def _tags_card(self, tasks: list) -> Card:
        card = Card(I18n.tr("stats.tags.title"))
        counter = Counter()
        for task in tasks:
            for tag in _split_tags(task.get("tags", "")):
                counter[tag] += 1
        if not counter:
            hint = QLabel(I18n.tr("stats.tags.empty"))
            hint.setObjectName("Muted")
            card.body.addWidget(hint)
            return card
        items = [(tag, count, "brand") for tag, count in counter.most_common(8)]
        card.body.addWidget(_bar_block(items))
        return card

    def _set_range(self, value: int):
        if value == self._range:
            return
        self._range = value
        self._s.set("ui.stats.range", value)
        self._s.save()
        self.refresh()

    def _export(self):
        tasks = self._tasks()
        if not tasks:
            show_toast(self, I18n.tr("stats.export.empty"), "neutral")
            return
        default_name = f"workrecordhub-tasks-{date.today().isoformat()}.csv"
        path, _ = QFileDialog.getSaveFileName(
            self.window(), I18n.tr("stats.export.title"), default_name, "CSV (*.csv)"
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        columns = [
            ("task.col.name", "name"),
            ("task.col.status", "status"),
            ("task.col.priority", "priority"),
            ("task.col.tags", "tags"),
            ("task.col.deadline", "deadline"),
            ("task.col.estimate", "estimate"),
            ("task.col.estimate_minutes", "estimate_minutes"),
            ("task.col.create_time", "create_time"),
            ("task.col.end_time", "end_time"),
            ("task.col.remark", "remark"),
        ]
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([I18n.tr(key) for key, _field in columns])
                for task in tasks:
                    row = []
                    for _key, field in columns:
                        if field == "estimate_minutes":
                            minutes = parse_estimate_minutes(task.get("estimate"))
                            row.append(minutes or "")
                            continue
                        value = task.get(field, "") or ""
                        if field == "status":
                            value = _status_label(value)
                        row.append(value)
                    writer.writerow(row)
        except OSError as exc:
            show_toast(self, I18n.tr("stats.export.failed", error=str(exc)), "danger")
            return
        show_toast(self, I18n.tr("stats.export.done", name=os.path.basename(path)),
                   "success")

"""快速添加任务：一行输入，自动识别日期、#标签 与 !P0 优先级。"""
import re
from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout,
)

from config.i18n import I18n
from services.task_service import TaskService

_WEEKDAY_CHARS = {
    "一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
}
_FULL_DATE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_SHORT_DATE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})$")
_CN_DATE = re.compile(r"^(\d{1,2})月(\d{1,2})[日号]?$")
_DAYS_LATER = re.compile(r"^(\d{1,3})天后?$")
_WEEKS_LATER = re.compile(r"^(\d{1,2})周(?:后|以后)$")
_STRIP_CHARS = "，,。.;；、"
_DEFAULT_STATUS = "🔵"
_STATUS_KEYS = {
    "⏳": "todo", "🔵": "doing", "⏸": "pause",
    "🔴": "blocked", "✅": "done", "❌": "canceled",
}


def parse_quick_input(text: str, today: date = None) -> dict:
    """解析一行输入，返回 {name, deadline, status, tags, priority}。

    支持的写法:
      - 日期: 今天 / 明天 / 后天 / 周五 / 星期五 / 下周一 / 下周三 / 月底 /
        12-25 / 2026-12-25 / 12月25日 / 3天后 / 2周后
      - 标签: #前端 #bug
      - 优先级: !P0 !p1 !P2
    未指定日期时默认次日截止，状态默认为进行中。
    """
    today = today or date.today()
    raw = (text or "").strip()
    name_parts, tags = [], []
    deadline, priority = "", ""

    for token in raw.split():
        token = token.strip(_STRIP_CHARS)
        if not token:
            continue
        if token.startswith("#") and len(token) > 1:
            tag = token[1:]
            if tag not in tags:
                tags.append(tag)
            continue
        if token.startswith("!") and token[1:].upper() in ("P0", "P1", "P2"):
            priority = token[1:].upper()
            continue
        if not deadline:
            parsed = _parse_date_token(token, today)
            if parsed is not None:
                deadline = parsed.isoformat()
                continue
        name_parts.append(token)

    name = " ".join(name_parts).strip()
    if not name:
        name = raw
    if not deadline:
        deadline = (today + timedelta(days=1)).isoformat()
    return {
        "name": name,
        "deadline": deadline,
        "status": _DEFAULT_STATUS,
        "tags": ", ".join(tags),
        "priority": priority,
    }


def _parse_date_token(token: str, today: date):
    lowered = token.lower()
    if token in ("今天", "今日") or lowered == "today":
        return today
    if token in ("明天", "明日") or lowered == "tomorrow":
        return today + timedelta(days=1)
    if token in ("后天", "后日"):
        return today + timedelta(days=2)

    for prefix in ("周", "星期", "礼拜"):
        if token.startswith(prefix) and len(token) == len(prefix) + 1:
            char = token[-1]
            if char in _WEEKDAY_CHARS:
                delta = (_WEEKDAY_CHARS[char] - today.weekday()) % 7
                return today + timedelta(days=delta)

    for prefix in ("下周", "下星期", "下礼拜"):
        if token == prefix:
            return today + timedelta(days=7 - today.weekday())
        if token.startswith(prefix) and len(token) == len(prefix) + 1:
            char = token[-1]
            if char in _WEEKDAY_CHARS:
                next_monday = today + timedelta(days=7 - today.weekday())
                return next_monday + timedelta(days=_WEEKDAY_CHARS[char])

    if token in ("月底", "月末"):
        next_month = date(today.year + today.month // 12, today.month % 12 + 1, 1)
        return next_month - timedelta(days=1)

    match = _WEEKS_LATER.match(token)
    if match:
        return today + timedelta(days=int(match.group(1)) * 7)

    match = _DAYS_LATER.match(token)
    if match:
        return today + timedelta(days=int(match.group(1)))

    match = _FULL_DATE.match(token)
    if match:
        return _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))

    match = _SHORT_DATE.match(token)
    if match:
        return _safe_date(today.year, int(match.group(1)), int(match.group(2)))

    match = _CN_DATE.match(token)
    if match:
        return _safe_date(today.year, int(match.group(1)), int(match.group(2)))

    return None


def _safe_date(year: int, month: int, day: int):
    try:
        return date(year, month, day)
    except ValueError:
        return None


class QuickAddDialog(QDialog):
    """轻量输入框：输入即预览解析结果，回车直接添加。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(I18n.tr("quick.title"))
        self.setMinimumWidth(520)
        self.result_data = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)

        title = QLabel(I18n.tr("quick.title"))
        title.setObjectName("CardTitle")
        root.addWidget(title)

        self.ed_input = QLineEdit()
        self.ed_input.setPlaceholderText(I18n.tr("quick.placeholder"))
        self.ed_input.setClearButtonEnabled(True)
        self.ed_input.setMinimumHeight(36)
        self.ed_input.textChanged.connect(self._update_preview)
        self.ed_input.returnPressed.connect(self._on_accept)
        root.addWidget(self.ed_input)

        hint = QLabel(I18n.tr("quick.hint"))
        hint.setObjectName("Muted")
        root.addWidget(hint)

        self.lbl_preview = QLabel()
        self.lbl_preview.setObjectName("Muted")
        self.lbl_preview.setWordWrap(True)
        root.addWidget(self.lbl_preview)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton(I18n.tr("config.button.cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.btn_add = QPushButton(I18n.tr("quick.action.add"))
        self.btn_add.setProperty("role", "primary")
        self.btn_add.setDefault(True)
        self.btn_add.clicked.connect(self._on_accept)
        buttons.addWidget(self.btn_add)
        root.addLayout(buttons)

        self._update_preview()

    def showEvent(self, event):
        super().showEvent(event)
        self.ed_input.setFocus(Qt.OtherFocusReason)

    def _update_preview(self):
        data = parse_quick_input(self.ed_input.text())
        self.btn_add.setEnabled(bool(data["name"]))
        if not data["name"]:
            self.lbl_preview.setText(I18n.tr("quick.error.empty"))
            return
        parts = [I18n.tr("quick.preview.name", name=data["name"])]
        if data["deadline"]:
            parts.append(I18n.tr("quick.deadline", date=data["deadline"]))
        else:
            parts.append(I18n.tr("quick.no_date"))
        status_key = _STATUS_KEYS.get(data.get("status"), "todo")
        parts.append(I18n.tr("quick.status", status=I18n.tr("task.status." + status_key)))
        if data["tags"]:
            parts.append(I18n.tr("quick.tags", tags=data["tags"]))
        if data["priority"]:
            parts.append(I18n.tr("quick.priority", level=data["priority"]))
        self.lbl_preview.setText(" · ".join(parts))

    def _on_accept(self):
        data = parse_quick_input(self.ed_input.text())
        if not data["name"]:
            return
        self.result_data = data
        self.accept()


def run_quick_add(parent=None, path: str = None) -> bool:
    """打开快速添加对话框并写入任务；成功返回 True。"""
    dialog = QuickAddDialog(parent)
    if dialog.exec() != QDialog.Accepted:
        return False
    data = dialog.result_data
    try:
        TaskService.instance().add(path=path, **data)
    except Exception as exc:
        QMessageBox.warning(parent, I18n.tr("error.title"), str(exc))
        return False
    return True

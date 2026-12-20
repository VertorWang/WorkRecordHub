"""周报周次选择对话框：用于新建/更新或发布指定周的周报（支持补录历史周）。"""
import os
import re
from datetime import date, timedelta

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from config.i18n import I18n
from core.note_ops import _friday_of_week, _subdir, _week_info
from core.weekly_ops import weekly_path_for

# 默认列出最近若干周；更早的历史周从日报 / 周报目录中已有的文件补充
_RECENT_WEEKS = 16
_WEEKLY_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-W\d+\.md$")
_DAILY_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-W\d+-D[1-7]\.md$")


def _dates_in_dir(dir_path: str, pattern, to_friday: bool) -> set:
    """从目录内文件名解析日期集合（失败项忽略）。"""
    try:
        names = os.listdir(dir_path)
    except OSError:
        return set()
    dates = set()
    for name in names:
        m = pattern.match(name)
        if not m:
            continue
        try:
            d = date.fromisoformat(m.group(1))
        except ValueError:
            continue
        dates.add(_friday_of_week(d) if to_friday else d)
    return dates


def _week_choices() -> list:
    """返回可选周（以该周周五日期表示），由近到远。"""
    today = date.today()
    fridays = {_friday_of_week(today) - timedelta(days=7 * i)
               for i in range(_RECENT_WEEKS)}

    # 已有周报的周（便于重新发布）
    fridays |= _dates_in_dir(
        os.path.dirname(weekly_path_for(today)), _WEEKLY_FILE_RE, to_friday=False)
    # 仅有日报的周（漏做的周报），确保任意写过日报的周都可补录
    fridays |= _dates_in_dir(_subdir("daily"), _DAILY_FILE_RE, to_friday=True)

    return sorted(fridays, reverse=True)


class WeekPickerDialog(QDialog):
    """选择周报所属周，下拉项附带该周周报是否已创建。"""

    def __init__(self, parent=None, ok_text_key: str = ""):
        super().__init__(parent)
        self.setWindowTitle(I18n.tr("weekly.pick.title"))
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(I18n.tr("weekly.pick.hint")))

        self.combo = QComboBox()
        for friday in _week_choices():
            week, _ = _week_info(friday)
            exists = os.path.exists(weekly_path_for(friday))
            status = I18n.tr("weekly.pick.exists" if exists else "weekly.pick.missing")
            self.combo.addItem(f"{friday.isoformat()}  W{week}  ·  {status}", friday)
        layout.addWidget(self.combo)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        if ok_text_key:
            buttons.button(QDialogButtonBox.Ok).setText(I18n.tr(ok_text_key))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_date(self) -> date:
        return self.combo.currentData()


def pick_week(parent=None, ok_text_key: str = ""):
    """弹出周次选择框；确认返回所选周的周五日期，取消返回 None。"""
    dlg = WeekPickerDialog(parent, ok_text_key)
    if dlg.exec() == QDialog.Accepted:
        return dlg.selected_date()
    return None

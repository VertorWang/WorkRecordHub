"""提醒：临期任务 + 周五周报。

无状态计算，由 UI 层决定何时弹、一天弹几次。
"""
import os
from datetime import date, datetime

from core.task_manager import parse_tasks, list_task_weeks
from core.weekly_ops import weekly_path_for, get_manual_notes

# 只有未完成的状态需要提醒
REMIND_STATUSES = {"⏳", "🔵"}


def due_tasks(target_date: date = None, within_days: int = 1) -> list:
    """返回临期未完成任务：[(name, deadline, days_left)]，按紧迫程度排序。

    days_left 为到期日与今天的差值（负数表示已逾期）。
    """
    today = target_date or date.today()
    result = []
    for _week, path in list_task_weeks():
        for task in parse_tasks(path):
            if task.get("status") not in REMIND_STATUSES:
                continue
            deadline = (task.get("deadline") or "")[:10]
            try:
                due = datetime.strptime(deadline, "%Y-%m-%d").date()
            except ValueError:
                continue
            days_left = (due - today).days
            if days_left <= within_days:
                result.append((task.get("name", ""), deadline, days_left))
    result.sort(key=lambda item: item[2])
    return result


def weekly_due(target_date: date = None) -> bool:
    """周五 16:00 之后仍未写（或 Manual Notes 为空）周报时返回 True。"""
    today = target_date or date.today()
    if target_date is None and datetime.now().hour < 16:
        return False
    if today.weekday() < 4:  # 周一~周四不提醒
        return False
    path = weekly_path_for(today)
    if not os.path.exists(path):
        return True
    return not get_manual_notes(path).strip()

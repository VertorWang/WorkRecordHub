"""提醒服务：聚合逾期/临期任务，并持久化「稍后提醒」。

稍后提醒按任务名存储到 config.json 的 reminder.snoozed，
到点后自动消失（读取时清理过期项），不污染任务文件。
"""
from datetime import date, datetime, timedelta

from config.settings import AppSettings
from core.task_manager import priority_rank
from services.task_service import TaskService

SNOOZE_KEY = "reminder.snoozed"
_CLOSED_STATUSES = ("✅", "❌")


def parse_deadline(value: str):
    """解析 YYYY-MM-DD，失败返回 None。"""
    text = (value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def collect(today: date = None, within_days: int = 3,
            include_snoozed: bool = False) -> list:
    """聚合逾期与临期任务。

    返回 [{task, deadline, days_left, kind}]，kind 为 overdue / today / soon；
    按优先级、剩余天数排序。默认过滤仍在稍后提醒期内的任务。
    """
    today = today or date.today()
    now = datetime.now()
    snoozed = _prune(snoozed_map(), now)
    items = []
    for task in TaskService.instance().all_tasks():
        if task.get("status") in _CLOSED_STATUSES:
            continue
        deadline = parse_deadline(task.get("deadline", ""))
        if deadline is None:
            continue
        days_left = (deadline - today).days
        if days_left > within_days:
            continue
        name = task.get("name", "")
        if not include_snoozed and name in snoozed:
            continue
        items.append({
            "task": task,
            "deadline": deadline,
            "days_left": days_left,
            "kind": "overdue" if days_left < 0 else ("today" if days_left == 0 else "soon"),
        })
    items.sort(key=lambda item: (
        priority_rank(item["task"].get("priority", "")), item["days_left"],
    ))
    return items


# ---------------------------------------------------------------------------
# 稍后提醒
# ---------------------------------------------------------------------------
def snoozed_map() -> dict:
    data = AppSettings().get(SNOOZE_KEY, {})
    return dict(data) if isinstance(data, dict) else {}


def is_snoozed(name: str, now: datetime = None) -> bool:
    now = now or datetime.now()
    return name in _prune(snoozed_map(), now)


def snooze(name: str, until: datetime):
    """把单个任务推迟到 until 之后再次提醒。"""
    data = snoozed_map()
    data[name] = until.strftime("%Y-%m-%d %H:%M:%S")
    _save(data)


def snooze_all(names, until: datetime) -> int:
    """批量推迟，返回写入条数。"""
    data = snoozed_map()
    stamp = until.strftime("%Y-%m-%d %H:%M:%S")
    count = 0
    for name in names:
        if name:
            data[name] = stamp
            count += 1
    if count:
        _save(data)
    return count


def unsnooze(name: str):
    data = snoozed_map()
    if data.pop(name, None) is not None:
        _save(data)


def next_hour(now: datetime = None) -> datetime:
    now = now or datetime.now()
    return now + timedelta(hours=1)


def tomorrow_morning(now: datetime = None) -> datetime:
    now = now or datetime.now()
    return (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)


# ---------------------------------------------------------------------------
# 内部
# ---------------------------------------------------------------------------
def _save(data: dict):
    settings = AppSettings()
    settings.set(SNOOZE_KEY, data)
    settings.save()


def _prune(data: dict, now: datetime) -> dict:
    """清理已到期的稍后提醒，返回仍生效的映射。"""
    clean = {
        name: until for name, until in data.items()
        if (_parse_time(until) or datetime.min) > now
    }
    if clean != data:
        _save(clean)
    return clean


def _parse_time(value):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None

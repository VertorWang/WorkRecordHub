"""任务管理：解析本周 Task 文件、增删改任务、完成任务。

Task 文件格式 (Markdown 表格):
| Task | 创建时间 | DeadLine | 完成度 | 优先级 | 标签 | 预计耗时 | 结束时间 | 备注 |
| --- | :---: | :---: | :---: | :---: | --- | :---: | :---: | --- |
| 任务名 | 2026-10-13 10:00:00 | 2026-10-30 | ⏳ | P1 | 前端, 汇报 | 2h | | 备注 |
"""
import os
import re
from datetime import datetime
from typing import List, Dict, Optional

from core.note_ops import (
    _subdir, _friday_of_week, _week_info, _create_file,
    TASK_COLUMNS, TASK_COL_IDX, TASK_SEPARATOR, MIN_TASK_LINES,
    normalize_task_cells,
)
from config.settings import AppSettings
from core.logger import get_logger

_log = get_logger(__name__)


# 状态 emoji 列表
STATUS_OPTIONS = ["⏳", "🔵", "⏸", "🔴", "✅", "❌"]
STATUS_LABELS = {
    "⏳": "待处理",
    "🔵": "进行中",
    "⏸": "暂缓",
    "🔴": "阻塞",
    "✅": "已完成",
    "❌": "已取消",
}

# 优先级：空字符串表示未设置
PRIORITY_OPTIONS = ["", "P0", "P1", "P2"]
_PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2}


def priority_rank(value: str) -> int:
    """优先级排序权重，未设置排最后。"""
    return _PRIORITY_RANK.get((value or "").strip().upper(), 9)


def normalize_tags(value: str) -> str:
    """标签统一为逗号分隔、去重、去空。"""
    parts = []
    for item in (value or "").replace("，", ",").split(","):
        tag = item.strip().lstrip("#").strip()
        if tag and tag not in parts:
            parts.append(tag)
    return ", ".join(parts)

DATETIME_FMT = "%Y-%m-%d %H:%M:%S"


def get_task_stats(task_path: str = None) -> Dict:
    """统计当前任务周期各状态的任务数量（不存储，实时计算）。

    返回: {total, 待处理, 进行中, 暂缓, 阻塞, 已完成, 已取消}
    """
    if task_path is None:
        task_path = current_week_task_path()
    tasks = parse_tasks(task_path)
    stats = {"total": len(tasks)}
    for s in STATUS_OPTIONS:
        stats[s] = 0
    for t in tasks:
        if t["status"] in stats:
            stats[t["status"]] += 1
    return stats


def stats_summary_text(stats: Dict, lang: str = "zh_CN") -> str:
    """生成统计摘要文本。"""
    if lang == "en_US":
        parts = [f"Total: {stats['total']}"]
        label_map = {"⏳": "Todo", "🔵": "Doing", "⏸": "Pause",
                     "🔴": "Blocked", "✅": "Done", "❌": "Canceled"}
    else:
        parts = [f"共 {stats['total']} 个任务"]
        label_map = {"⏳": "待处理", "🔵": "进行中", "⏸": "暂缓",
                     "🔴": "阻塞", "✅": "已完成", "❌": "已取消"}
    for s in STATUS_OPTIONS:
        if stats.get(s, 0) > 0:
            parts.append(f"{label_map[s]} {stats[s]}")
    return " | ".join(parts)


_ESTIMATE_UNITS = {
    "h": 60, "hr": 60, "hrs": 60, "hour": 60, "hours": 60, "小时": 60,
    "m": 1, "min": 1, "mins": 1, "minute": 1, "minutes": 1,
    "分钟": 1, "分": 1,
    "d": 480, "day": 480, "days": 480, "天": 480,
}
_ESTIMATE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([a-zA-Z\u4e00-\u9fa5]*)")


def parse_estimate_minutes(value) -> int:
    """解析预计耗时为分钟数。

    支持 2h / 1.5h / 30m / 90min / 2小时 / 30分钟 / 1h30m / 2天；
    纯数字按分钟处理；无法识别或为空返回 0。
    """
    text = str(value or "").strip().lower()
    if not text:
        return 0
    total = 0.0
    matched = False
    for number, unit in _ESTIMATE_RE.findall(text):
        unit = unit or ""
        if not unit:
            factor = 1
        else:
            factor = _ESTIMATE_UNITS.get(unit)
            if factor is None:
                for key in sorted(_ESTIMATE_UNITS, key=len, reverse=True):
                    if unit.startswith(key):
                        factor = _ESTIMATE_UNITS[key]
                        break
            if factor is None:
                continue
        try:
            total += float(number) * factor
        except ValueError:
            continue
        matched = True
    if not matched:
        return 0
    return int(round(total))


def format_minutes(minutes: int) -> str:
    """把分钟数格式化为 2h30m / 45m，0 返回占位符。"""
    minutes = int(minutes or 0)
    if minutes <= 0:
        return "—"
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours}h{mins}m"
    if hours:
        return f"{hours}h"
    return f"{mins}m"


def week_label_for(day) -> str:
    """返回日期所属周的任务周次标签，如 2026-12-18-W51。"""
    friday = _friday_of_week(day)
    week, _ = _week_info(friday)
    return f"{friday.isoformat()}-W{week}"


def task_path_for(day) -> str:
    """返回指定日期所属周的 Task 文件路径（不创建）。"""
    return os.path.join(_subdir("task"), f"{week_label_for(day)}-Task.md")


def current_week_task_path() -> str:
    """返回本周 Task 文件路径（不创建）。"""
    from datetime import date
    return task_path_for(date.today())


_TASK_SUFFIX = "-Task.md"


def list_task_weeks() -> List[tuple]:
    """列出所有历史 Task 文件，返回 [(label, path)]，按周倒序（最新在前）。

    label 形如 "2026-10-30-W44"；本周即使文件不存在也会出现在列表中。
    """
    task_dir = _subdir("task")
    items = []
    if os.path.isdir(task_dir):
        for name in os.listdir(task_dir):
            if name.endswith(_TASK_SUFFIX):
                items.append((name[:-len(_TASK_SUFFIX)], os.path.join(task_dir, name)))

    current = current_week_task_path()
    if not any(path == current for _, path in items):
        items.append((os.path.basename(current)[:-len(_TASK_SUFFIX)], current))
    items.sort(key=lambda kv: kv[0], reverse=True)
    return items


def _read_task_text(task_path: str) -> str:
    """读取任务文件文本。

    优先 UTF-8（含 BOM），失败时按 GBK 兼容（Typora/记事本可能存成 ANSI），
    最后兜底 errors='replace'，避免个别文件编码异常导致整个程序启动崩溃。
    """
    with open(task_path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    _log.warning(
        "任务文件编码异常，已按 UTF-8 容错读取: %s (size=%d, head=%s)",
        task_path, len(raw), raw[:48].hex(),
    )
    return raw.decode("utf-8", errors="replace")


def parse_tasks(task_path: str) -> List[Dict]:
    """解析 Task 文件，返回任务列表。

    每个任务为 dict: {name, create_time, deadline, status, end_time, remark, _line}
    """
    if not os.path.exists(task_path):
        return []
    lines = _read_task_text(task_path).splitlines(keepends=True)

    tasks = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.startswith("| ---") or stripped.startswith("|---"):
            continue
        if "Task" in stripped and "DeadLine" in stripped:
            continue
        cells = normalize_task_cells(stripped.strip("|").split("|"))
        if cells is None:
            continue
        tasks.append({
            "name": cells[TASK_COL_IDX["Task"]],
            "create_time": cells[TASK_COL_IDX["创建时间"]],
            "deadline": cells[TASK_COL_IDX["DeadLine"]],
            "status": cells[TASK_COL_IDX["完成度"]],
            "priority": cells[TASK_COL_IDX["优先级"]],
            "tags": cells[TASK_COL_IDX["标签"]],
            "estimate": cells[TASK_COL_IDX["预计耗时"]],
            "end_time": cells[TASK_COL_IDX["结束时间"]],
            "remark": cells[TASK_COL_IDX["备注"]],
            "_line": stripped,
        })
    return tasks


def _sanitize_cell(value) -> str:
    """清洗单元格内容：Markdown 表格不能包含换行与竖线。"""
    text = str(value or "").replace("\r", " ").replace("\n", " ")
    return text.replace("|", "｜")


def _write_tasks(task_path: str, tasks: List[Dict]):
    """将任务列表写回 Task 文件（保留表格外的内容，原子写入）。"""
    original = ""
    if os.path.exists(task_path):
        with open(task_path, "r", encoding="utf-8") as f:
            original = f.read()

    # 找到表格区域
    lines = original.split("\n")
    table_start = -1
    table_end = -1
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("|") and "Task" in stripped and "DeadLine" in stripped:
            table_start = i
        if table_start != -1 and i > table_start:
            if stripped.startswith("|"):
                table_end = i
            elif stripped == "":
                continue
            else:
                break

    header = "| " + " | ".join(TASK_COLUMNS) + " |"
    sep = TASK_SEPARATOR
    rows = [
        f"| {_sanitize_cell(t['name'])} | {_sanitize_cell(t['create_time'])} "
        f"| {_sanitize_cell(t['deadline'])} | {_sanitize_cell(t['status'])} "
        f"| {_sanitize_cell(t.get('priority', ''))} | {_sanitize_cell(t.get('tags', ''))} "
        f"| {_sanitize_cell(t.get('estimate', ''))} | {_sanitize_cell(t['end_time'])} "
        f"| {_sanitize_cell(t['remark'])} |"
        for t in tasks
    ]

    if table_start == -1:
        # 没有表格，追加表头并写入全部任务
        new_lines = lines + [header, sep] + rows
    else:
        # 替换表格内容（始终使用 9 列新表头，实现格式自动迁移）
        new_lines = lines[:table_start]  # 表格前的内容（标题、状态对照表等）
        new_lines.append(header)
        new_lines.append(sep)
        new_lines.extend(rows)
        if table_end != -1:
            new_lines.extend(lines[table_end + 1:])

    # 保证文件至少有 MIN_TASK_LINES 行（用户填任务的空白下限）
    while len(new_lines) < MIN_TASK_LINES:
        new_lines.append("")

    # 原子写入：先写临时文件再替换，避免进程中断留下损坏的表格
    tmp_path = task_path + ".tmp"
    try:
        os.makedirs(os.path.dirname(task_path) or ".", exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines) + "\n")
        os.replace(tmp_path, task_path)
    except OSError as e:
        _log.error("写入任务文件失败: %s (%s)", task_path, e)
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def add_task(task_path: str, name: str, deadline: str, status: str = "⏳",
             remark: str = "", priority: str = "", tags: str = "",
             estimate: str = "") -> Dict:
    """添加一个新任务。创建时间为当前时间，结束时间为空。"""
    tasks = parse_tasks(task_path)
    task = {
        "name": name,
        "create_time": datetime.now().strftime(DATETIME_FMT),
        "deadline": deadline,
        "status": status,
        "priority": (priority or "").strip().upper(),
        "tags": normalize_tags(tags),
        "estimate": (estimate or "").strip(),
        "end_time": "",
        "remark": remark,
    }
    tasks.append(task)
    _write_tasks(task_path, tasks)
    return task


def update_task(task_path: str, index: int, name: str = None, deadline: str = None,
                status: str = None, remark: str = None, priority: str = None,
                tags: str = None, estimate: str = None) -> Optional[Dict]:
    """更新指定索引的任务。返回更新后的任务，索引越界返回 None。"""
    tasks = parse_tasks(task_path)
    if index < 0 or index >= len(tasks):
        return None
    t = tasks[index]
    if name is not None:
        t["name"] = name
    if deadline is not None:
        t["deadline"] = deadline
    if status is not None:
        t["status"] = status
        # 如果变更为已完成/已取消，设置结束时间
        if status in ("✅", "❌") and not t["end_time"]:
            t["end_time"] = datetime.now().strftime(DATETIME_FMT)
        elif status not in ("✅", "❌"):
            t["end_time"] = ""
    if remark is not None:
        t["remark"] = remark
    if priority is not None:
        t["priority"] = (priority or "").strip().upper()
    if tags is not None:
        t["tags"] = normalize_tags(tags)
    if estimate is not None:
        t["estimate"] = (estimate or "").strip()
    _write_tasks(task_path, tasks)
    return t


def finish_task(task_path: str, index: int) -> Optional[Dict]:
    """将任务标记为已完成，设置结束时间。"""
    return update_task(task_path, index, status="✅")

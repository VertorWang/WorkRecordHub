"""6 种笔记创建 + Task 周继承。

笔记类型:
  - daily   {YYYY-MM-DD}-W{周数}-D{星期}.md
  - weekly  {本周五日期}-W{周数}.md
  - meeting Meeting-{YYYYMMDD-HHmmss}.md
  - bug     Bug-{YYYYMMDD-HHmmss}.md
  - project Project-{YYYYMMDD}.md
  - task    {本周五日期}-W{周数}-Task.md  (自动继承未完成任务)
"""
import os
import subprocess
from datetime import date, datetime, timedelta

from config.settings import AppSettings
from core.logger import get_logger

_log = get_logger(__name__)


# ---------------------------------------------------------------------------
# 日期工具
# ---------------------------------------------------------------------------
def _week_info(d: date) -> tuple:
    """返回 (周数, 星期几 1=Mon..7=Sun)。

    周数采用 strftime("%W") 算法: 周一为一周起始，
    1 月首个周一之前的日期为第 0 周（与旧工具 workRecord.py 行为一致，
    非 ISO 8601；ISO 在元旦为周四的年份会比 %W 多 1）。
    """
    week = int(d.strftime("%W"))
    weekday = d.weekday() + 1  # 1=Mon .. 7=Sun (与 isocalendar()[2] 一致)
    return week, weekday


def _friday_of_week(d: date) -> date:
    """返回 d 所在周的周五日期。"""
    weekday = d.isocalendar()[2]  # 1=Mon .. 7=Sun
    monday = d - timedelta(days=weekday - 1)
    return monday + timedelta(days=4)


def _last_week_friday(d: date) -> date:
    """返回 d 所在上一周的周五日期。"""
    return _friday_of_week(d - timedelta(days=7))


# ---------------------------------------------------------------------------
# 路径工具
# ---------------------------------------------------------------------------
def _subdir(subdir_key: str) -> str:
    subdirs = AppSettings().get("paths.subdirs", {})
    name = subdirs.get(subdir_key, subdir_key.capitalize())
    base = AppSettings().get("paths.base", "")
    return os.path.join(base, name)


def _ensure_dir(path: str):
    os.makedirs(path, exist_ok=True)


def open_in_editor(filepath: str) -> bool:
    """用配置的编辑器非阻塞打开文件。

    Returns:
        True 表示已成功调起编辑器；False 表示未配置编辑器或启动失败。
    """
    editor = AppSettings().get("editor.path", "")
    if not editor or not os.path.exists(editor):
        _log.warning("编辑器未配置或路径不存在，无法打开: %s", filepath)
        return False
    try:
        subprocess.Popen([editor, filepath])
        return True
    except OSError as e:
        _log.error("启动编辑器失败: %s (%s)", editor, e)
        return False


# ---------------------------------------------------------------------------
# Task 周继承
# ---------------------------------------------------------------------------
# 继承状态: ✅已完成 ❌已取消 不继承; ⏳待处理 🔵进行中 ⏸暂缓 🔴阻塞 继承
_INHERIT_STATUSES = {"⏳", "🔵", "⏸", "🔴"}

# Task 表格列定义:
# Task | 创建时间 | DeadLine | 完成度 | 优先级 | 标签 | 预计耗时 | 结束时间 | 备注
TASK_COLUMNS = [
    "Task", "创建时间", "DeadLine", "完成度",
    "优先级", "标签", "预计耗时", "结束时间", "备注",
]
TASK_COL_IDX = {name: i for i, name in enumerate(TASK_COLUMNS)}
TASK_SEPARATOR = "| --- | :---: | :---: | :---: | :---: | --- | :---: | :---: | --- |"

# Task 文件最少行数（含表头与状态对照表；用户后续填任务的空间下限）
MIN_TASK_LINES = 20


def normalize_task_cells(cells: list):
    """把旧版 4 列 / 6 列 / 新版 9 列任务行统一成 9 列。

    返回 None 表示列数无法识别，调用方应跳过该行。
    """
    cells = [str(c).strip() for c in cells]
    count = len(cells)
    if count == len(TASK_COLUMNS):
        return cells
    if count == 6:
        # 旧版: Task | 创建时间 | DeadLine | 完成度 | 结束时间 | 备注
        return [cells[0], cells[1], cells[2], cells[3], "", "", "", cells[4], cells[5]]
    if count == 4:
        # 更早版本: Task | DeadLine | 完成度 | 备注
        return [cells[0], "", cells[1], cells[2], "", "", "", "", cells[3]]
    return None


def _extract_pending_tasks(prev_task_path: str) -> list:
    """从上周 Task 文件提取未完成任务行。

    Task 文件为 Markdown 表格:
      | Task | 创建时间 | DeadLine | 完成度 | 优先级 | 标签 | 预计耗时 | 结束时间 | 备注 |
      | --- | :---: | :---: | :---: | :---: | --- | :---: | :---: | --- |
      | 某任务名称 | 2026-10-13 10:00:00 | 2026-10-30 | ⏳ | P1 | 前端, 汇报 | 2h | | |
    """
    if not os.path.exists(prev_task_path):
        return []
    try:
        with open(prev_task_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []

    pending = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.startswith("| ---") or stripped.startswith("|---"):
            continue
        # 跳过表头
        if "Task" in stripped and "DeadLine" in stripped:
            continue
        cells = normalize_task_cells(stripped.strip("|").split("|"))
        if cells is None:
            continue
        status = cells[TASK_COL_IDX["完成度"]]
        if status in _INHERIT_STATUSES:
            # 继承时保留创建时间与扩展字段，清空结束时间
            cells[TASK_COL_IDX["结束时间"]] = ""
            pending.append("| " + " | ".join(cells) + " |")
    return pending


def _build_task_content(name_stem: str, pending: list) -> str:
    """构建 Task 文件内容，保证至少 MIN_TASK_LINES 行（含表头/状态表）。

    用户后续可在表格下方空白处直接续写新任务行。
    """
    lines = [
        f"### {name_stem}",
        "",
        "任务状态对照表",
        "",
        "```",
        "已完成    进行中   待处理   阻塞   暂缓   取消   风险",
        "✅       🔵      ⏳      🔴     ⏸     ❌    🔴",
        "```",
        "",
        "| " + " | ".join(TASK_COLUMNS) + " |",
        TASK_SEPARATOR,
    ]
    lines.extend(pending)
    # 补足空行到 MIN_TASK_LINES，再追加一个空行占位以便用户输入
    while len(lines) < MIN_TASK_LINES:
        lines.append("")
    lines.append("")
    # 末尾换行符确保编辑器识别为完整的一行
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 6 种笔记创建
# ---------------------------------------------------------------------------
def create_note(note_type: str) -> str:
    """创建笔记文件，返回文件绝对路径。已存在则返回现有路径。

    note_type: daily / weekly / meeting / bug / project / task
    """
    today = date.today()
    now = datetime.now()

    if note_type == "daily":
        week, weekday = _week_info(today)
        filename = f"{today.isoformat()}-W{week}-D{weekday}.md"
        content = f"# Daily {today.isoformat()} (W{week} D{weekday})\n\n"
        path = _create_file(_subdir("daily"), filename, content)

    elif note_type == "weekly":
        friday = _friday_of_week(today)
        week, _ = _week_info(friday)
        filename = f"{friday.isoformat()}-W{week}.md"
        content = (
            f"# Weekly {friday.isoformat()} (W{week})\n\n"
            f"## Daily Summary\n\n"
            f"## Manual Notes\n\n"
        )
        path = _create_file(_subdir("weekly"), filename, content)

    elif note_type == "meeting":
        ts = now.strftime("%Y%m%d-%H%M%S")
        filename = f"Meeting-{ts}.md"
        content = f"# Meeting {ts}\n\n时间: {now.strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        path = _create_file(_subdir("meeting"), filename, content)

    elif note_type == "bug":
        ts = now.strftime("%Y%m%d-%H%M%S")
        filename = f"Bug-{ts}.md"
        content = f"# Bug Record {ts}\n\n时间: {now.strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        path = _create_file(_subdir("bug"), filename, content)

    elif note_type == "project":
        filename = f"Project-{today.strftime('%Y%m%d')}.md"
        content = f"# Project Record {today.isoformat()}\n\n"
        path = _create_file(_subdir("project"), filename, content)

    elif note_type == "task":
        friday = _friday_of_week(today)
        week, _ = _week_info(friday)
        filename = f"{friday.isoformat()}-W{week}-Task.md"
        name_stem = f"{friday.isoformat()}-W{week}-Task"
        # 从上周 Task 文件继承未完成任务
        last_friday = _last_week_friday(today)
        last_week, _ = _week_info(last_friday)
        prev_task = os.path.join(_subdir("task"), f"{last_friday.isoformat()}-W{last_week}-Task.md")
        pending = _extract_pending_tasks(prev_task)
        content = _build_task_content(name_stem, pending)
        path = _create_file(_subdir("task"), filename, content)

    else:
        raise ValueError(f"Unknown note type: {note_type}")

    return path


def _create_file(directory: str, filename: str, content: str, overwrite: bool = False) -> str:
    """创建文件。已存在时不覆盖（除非 overwrite=True）。返回文件路径。"""
    _ensure_dir(directory)
    path = os.path.join(directory, filename)
    if not os.path.exists(path) or overwrite:
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    return path

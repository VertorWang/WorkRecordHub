"""服务层：统一任务读写入口，屏蔽文件细节并广播变更事件。"""
import json
import os
from datetime import datetime

from PySide6.QtCore import QObject, Signal

from config.settings import AppSettings
from core import task_manager as tm
from core.logger import get_logger
from data.index_db import IndexDB

_log = get_logger(__name__)


class TaskService(QObject):
    """任务读写服务。

    - 读取优先走 SQLite 索引，索引异常时回退直接解析 Markdown
    - 写入统一走 task_manager 的原子写与单元格清洗
    - 每次写入后广播 changed，页面据此刷新
    - 保留最近 10 次撤销快照，覆盖连续误操作
    """

    changed = Signal()

    MAX_UNDO = 10

    _instance = None

    def __init__(self, db: IndexDB = None, parent=None):
        super().__init__(parent)
        self._db = db or IndexDB()
        self._undo_stack = self._load_undo()

    @classmethod
    def instance(cls) -> "TaskService":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ------------------------------------------------------------------
    # 读取
    # ------------------------------------------------------------------
    def list_tasks(self, path: str = None) -> list:
        """任务列表（含 _index 文件行号）。索引失败时回退文件解析。"""
        path = path or tm.current_week_task_path()
        rows = self._db.tasks_for(path)
        if rows is not None:
            return rows
        tasks = tm.parse_tasks(path)
        week = os.path.basename(path or "")
        if week.endswith("-Task.md"):
            week = week[:-len("-Task.md")]
        for i, task in enumerate(tasks):
            task["_index"] = i
            task["path"] = path
            task["week"] = week
        return tasks

    def weeks(self) -> list:
        """历史任务周期 [(label, path)]，最新在前。"""
        return tm.list_task_weeks()

    def all_tasks(self) -> list:
        """全部历史周任务（跨周汇总）；索引不可用时逐周解析回退。"""
        rows = self._db.all_tasks()
        if rows is not None:
            return rows
        tasks = []
        for _label, path in self.weeks():
            tasks.extend(self.list_tasks(path))
        return tasks

    def recent_notes(self, kind: str = None, limit: int = 50) -> list:
        """最近笔记（按修改时间倒序）；索引不可用时直接扫描目录。"""
        rows = self._db.notes(kind, limit)
        if rows is not None:
            return rows
        from data.index_db import scan_notes
        return scan_notes(kind, limit)

    def ensure_current_week(self) -> int:
        """本周文件不存在时创建并继承上周未完成任务，返回继承数量。"""
        path = tm.current_week_task_path()
        if os.path.exists(path):
            return 0
        from core import note_ops
        note_ops.create_note("task")
        count = len(tm.parse_tasks(path))
        self._after_write(path)
        return count

    def auto_carry_current_week(self) -> int:
        """每周自动继承一次；本周已有文件时只记录检查周次，不改内容。"""
        settings = AppSettings()
        if not settings.get("tasks.auto_carry_over", True):
            return 0
        path = tm.current_week_task_path()
        week = os.path.basename(path)
        if week.endswith("-Task.md"):
            week = week[:-len("-Task.md")]
        if settings.get("tasks.last_auto_carry_week", "") == week:
            return 0
        count = self.ensure_current_week()
        settings.set("tasks.last_auto_carry_week", week)
        settings.save()
        return count

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def undo_depth(self) -> int:
        """当前可撤销步数。"""
        return len(self._undo_stack)

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------
    def add(self, name: str, deadline: str = "", status: str = "⏳",
            remark: str = "", priority: str = "", tags: str = "",
            estimate: str = "", path: str = None) -> dict:
        path = path or tm.current_week_task_path()
        if path == tm.current_week_task_path() and not os.path.exists(path):
            self.ensure_current_week()
        self._snapshot(path)
        task = tm.add_task(path, name=name, deadline=deadline, status=status,
                           remark=remark, priority=priority, tags=tags,
                           estimate=estimate)
        self._after_write(path)
        return task

    def update(self, index: int, path: str = None, **fields):
        path = path or tm.current_week_task_path()
        self._snapshot(path)
        task = tm.update_task(path, index, **fields)
        self._after_write(path)
        return task

    def set_status(self, indices, status: str, path: str = None) -> int:
        """批量修改状态，返回实际修改条数。"""
        path = path or tm.current_week_task_path()
        indices = sorted({int(i) for i in indices})
        tasks = tm.parse_tasks(path)
        original = [dict(t) for t in tasks]
        changed = 0
        for i in indices:
            if 0 <= i < len(tasks):
                self._apply_status(tasks[i], status)
                changed += 1
        if not changed:
            return 0
        self._snapshot_tasks(path, original)
        tm._write_tasks(path, tasks)
        self._after_write(path)
        return changed

    def set_deadline(self, indices, deadline: str, path: str = None) -> int:
        """批量设置截止时间（传空字符串表示清空），返回实际修改条数。"""
        path = path or tm.current_week_task_path()
        indices = sorted({int(i) for i in indices})
        tasks = tm.parse_tasks(path)
        original = [dict(t) for t in tasks]
        changed = 0
        for i in indices:
            if 0 <= i < len(tasks):
                tasks[i]["deadline"] = (deadline or "").strip()
                changed += 1
        if not changed:
            return 0
        self._snapshot_tasks(path, original)
        tm._write_tasks(path, tasks)
        self._after_write(path)
        return changed

    def remove(self, indices, path: str = None) -> int:
        """批量删除任务，返回实际删除条数。"""
        path = path or tm.current_week_task_path()
        indices = {int(i) for i in indices}
        tasks = tm.parse_tasks(path)
        keep = [t for i, t in enumerate(tasks) if i not in indices]
        removed = len(tasks) - len(keep)
        if not removed:
            return 0
        self._snapshot_tasks(path, tasks)
        tm._write_tasks(path, keep)
        self._after_write(path)
        return removed

    def undo(self) -> bool:
        """撤销最近一次任务写操作（最多回退 MAX_UNDO 步，重启后仍保留）。"""
        if not self._undo_stack:
            return False
        path, tasks = self._undo_stack[-1]
        tm._write_tasks(path, tasks)
        self._undo_stack.pop()
        self._save_undo()
        self._after_write(path)
        return True

    # ------------------------------------------------------------------
    # 外部变更（旧对话框直接写文件后调用）
    # ------------------------------------------------------------------
    def reload(self, path: str = None):
        path = path or tm.current_week_task_path()
        self._db.invalidate(path)
        self.changed.emit()

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    @staticmethod
    def _apply_status(task: dict, status: str):
        task["status"] = status
        if status in ("✅", "❌"):
            if not task.get("end_time"):
                task["end_time"] = datetime.now().strftime(tm.DATETIME_FMT)
        else:
            task["end_time"] = ""

    def _snapshot(self, path: str):
        try:
            self._snapshot_tasks(path, tm.parse_tasks(path))
        except OSError:
            _log.warning("撤销快照读取失败: %s", path)

    def _snapshot_tasks(self, path: str, tasks: list):
        self._undo_stack.append((path, [dict(t) for t in tasks]))
        del self._undo_stack[:-self.MAX_UNDO]
        self._save_undo()

    def _undo_file(self) -> str:
        base = os.path.dirname(AppSettings().path)
        return os.path.join(base or ".", "undo_history.json")

    def _load_undo(self) -> list:
        """读取上次退出前的撤销快照；文件损坏时忽略，不影响启动。"""
        try:
            with open(self._undo_file(), "r", encoding="utf-8") as f:
                data = json.load(f)
            items = data.get("items", [])
            stack = [
                (item["path"], item["tasks"])
                for item in items
                if isinstance(item.get("path"), str) and isinstance(item.get("tasks"), list)
            ]
            return stack[-self.MAX_UNDO:]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []

    def _save_undo(self):
        """原子保存撤销快照，失败只记日志，不阻塞任务操作。"""
        path = self._undo_file()
        tmp_path = path + ".tmp"
        data = {
            "version": 1,
            "items": [{"path": p, "tasks": tasks} for p, tasks in self._undo_stack],
        }
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp_path, path)
        except (OSError, TypeError, ValueError) as e:
            _log.warning("保存撤销记录失败: %s", e)
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass

    def _after_write(self, path: str, emit: bool = True):
        self._db.invalidate(path)
        if emit:
            self.changed.emit()

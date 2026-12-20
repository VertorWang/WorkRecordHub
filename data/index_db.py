"""SQLite 索引缓存：任务与笔记的只读加速层。

设计原则:
  - Markdown 始终是唯一数据源，索引可随时删除重建
  - 以 (mtime_ns, size) 判断文件是否变化，变化才重新解析
  - 任何异常都返回 None / False，由上层回退到直接解析 Markdown
  - 文件删除时同步清理索引行，不保留孤儿数据
"""
import os
import sqlite3
import threading

from config.settings import AppSettings
from core import task_manager as tm
from core.logger import get_logger

_log = get_logger(__name__)

SCHEMA_VERSION = "1"
_NOTE_KINDS = ("daily", "weekly", "meeting", "bug", "project")
_TASK_SUFFIX = "-Task.md"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    mtime_ns INTEGER NOT NULL,
    size INTEGER NOT NULL,
    kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    path TEXT NOT NULL,
    row_idx INTEGER NOT NULL,
    week TEXT,
    name TEXT,
    create_time TEXT,
    deadline TEXT,
    status TEXT,
    priority TEXT,
    tags TEXT,
    estimate TEXT,
    end_time TEXT,
    remark TEXT,
    PRIMARY KEY (path, row_idx)
);
CREATE INDEX IF NOT EXISTS idx_tasks_week ON tasks(week);
CREATE INDEX IF NOT EXISTS idx_tasks_deadline ON tasks(deadline);
CREATE TABLE IF NOT EXISTS notes (
    path TEXT PRIMARY KEY,
    kind TEXT,
    title TEXT,
    mtime_ns INTEGER,
    size INTEGER
);
CREATE INDEX IF NOT EXISTS idx_notes_kind ON notes(kind);
"""


def default_db_path() -> str:
    """索引库位置：与 config.json 同目录（便携，随程序走）。"""
    base = os.path.dirname(AppSettings().path)
    return os.path.join(base or ".", "workrecordhub_index.db")


def index_enabled() -> bool:
    """索引缓存开关（设置页可关闭，关闭后全部回退文件解析）。"""
    return bool(AppSettings().get("index.enabled", True))


def scan_notes(kind: str = None, limit: int = 50) -> list:
    """直接扫描笔记目录（索引不可用时的回退），按修改时间倒序。"""
    kinds = [kind] if kind else list(_NOTE_KINDS)
    items = []
    for current in kinds:
        folder = _note_dir(current)
        if not os.path.isdir(folder):
            continue
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if not name.lower().endswith(".md"):
                continue
            path = os.path.join(folder, name)
            key = _stat_key(path)
            if key is None:
                continue
            items.append({
                "path": path,
                "kind": current,
                "title": os.path.splitext(name)[0],
                "mtime_ns": key[0],
                "size": key[1],
            })
    items.sort(key=lambda item: item["mtime_ns"], reverse=True)
    return items[:limit]


def _stat_key(path: str):
    """返回 (mtime_ns, size)，文件不存在返回 None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _week_label(path: str) -> str:
    name = os.path.basename(path)
    return name[:-len(_TASK_SUFFIX)] if name.endswith(_TASK_SUFFIX) else name


def _note_dir(kind: str) -> str:
    subdirs = AppSettings().get("paths.subdirs", {}) or {}
    base = AppSettings().get("paths.base", "")
    return os.path.join(base, subdirs.get(kind, kind.capitalize()))


class IndexDB:
    """SQLite 索引库。所有公开方法在失败时返回 None / False，不抛异常。"""

    def __init__(self, path: str = None):
        self._path = path or default_db_path()
        self._conn = None
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # 连接与建表
    # ------------------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        conn = sqlite3.connect(self._path, timeout=3)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(_SCHEMA)
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        if row is None or row["value"] != SCHEMA_VERSION:
            # 结构升级：直接清空重建，索引本身可丢弃
            conn.executescript(
                "DELETE FROM tasks; DELETE FROM files; DELETE FROM notes;"
            )
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (SCHEMA_VERSION,),
            )
            conn.commit()
        self._conn = conn
        return conn

    def close(self):
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None

    # ------------------------------------------------------------------
    # 任务
    # ------------------------------------------------------------------
    def tasks_for(self, path: str) -> list:
        """返回单个 Task 文件的索引行（含 _index）；失败返回 None。"""
        if not path or not index_enabled():
            return None
        try:
            with self._lock:
                conn = self._connect()
                key = _stat_key(path)
                row = conn.execute(
                    "SELECT mtime_ns, size FROM files WHERE path = ?", (path,)
                ).fetchone()
                if key is None:
                    if row is not None:
                        with conn:
                            conn.execute("DELETE FROM tasks WHERE path = ?", (path,))
                            conn.execute("DELETE FROM files WHERE path = ?", (path,))
                    return []
                if row is None or row["mtime_ns"] != key[0] or row["size"] != key[1]:
                    self._index_task_file(conn, path, key)
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE path = ? ORDER BY row_idx", (path,)
                ).fetchall()
                return [self._task_dict(r) for r in rows]
        except (sqlite3.Error, OSError) as e:
            _log.warning("读取任务索引失败，回退文件解析: %s (%s)", path, e)
            return None

    @staticmethod
    def _task_dict(row: sqlite3.Row) -> dict:
        return {
            "_index": row["row_idx"],
            "path": row["path"],
            "week": row["week"] or "",
            "name": row["name"] or "",
            "create_time": row["create_time"] or "",
            "deadline": row["deadline"] or "",
            "status": row["status"] or "",
            "priority": row["priority"] or "",
            "tags": row["tags"] or "",
            "estimate": row["estimate"] or "",
            "end_time": row["end_time"] or "",
            "remark": row["remark"] or "",
        }

    def _index_task_file(self, conn: sqlite3.Connection, path: str, key: tuple):
        tasks = tm.parse_tasks(path)
        week = _week_label(path)
        rows = [
            (
                path, i, week, t.get("name", ""), t.get("create_time", ""),
                t.get("deadline", ""), t.get("status", ""), t.get("priority", ""),
                t.get("tags", ""), t.get("estimate", ""), t.get("end_time", ""),
                t.get("remark", ""),
            )
            for i, t in enumerate(tasks)
        ]
        with conn:
            conn.execute("DELETE FROM tasks WHERE path = ?", (path,))
            conn.executemany(
                "INSERT INTO tasks(path, row_idx, week, name, create_time, deadline,"
                " status, priority, tags, estimate, end_time, remark)"
                " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            conn.execute(
                "INSERT OR REPLACE INTO files(path, mtime_ns, size, kind)"
                " VALUES(?, ?, ?, 'task')",
                (path, key[0], key[1]),
            )

    def all_tasks(self) -> list:
        """全部任务（跨周），失败返回 None。"""
        if not index_enabled() or not self.ensure_fresh():
            return None
        try:
            with self._lock:
                conn = self._connect()
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY week DESC, row_idx"
                ).fetchall()
                return [self._task_dict(r) for r in rows]
        except (sqlite3.Error, OSError) as e:
            _log.warning("读取全部任务索引失败: %s", e)
            return None

    def task_weeks(self) -> list:
        """已索引的任务周期标签（新→旧），失败返回 None。"""
        if not self.ensure_fresh():
            return None
        try:
            with self._lock:
                conn = self._connect()
                rows = conn.execute(
                    "SELECT week, COUNT(*) AS count FROM tasks"
                    " GROUP BY week ORDER BY week DESC"
                ).fetchall()
                return [{"week": r["week"], "count": r["count"]} for r in rows]
        except (sqlite3.Error, OSError) as e:
            _log.warning("读取任务周期失败: %s", e)
            return None

    # ------------------------------------------------------------------
    # 笔记
    # ------------------------------------------------------------------
    def notes(self, kind: str = None, limit: int = 50) -> list:
        """最近笔记列表（按修改时间倒序），失败返回 None。"""
        if not index_enabled() or not self.ensure_fresh():
            return None
        try:
            with self._lock:
                conn = self._connect()
                if kind:
                    rows = conn.execute(
                        "SELECT * FROM notes WHERE kind = ?"
                        " ORDER BY mtime_ns DESC LIMIT ?",
                        (kind, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM notes ORDER BY mtime_ns DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                return [dict(r) for r in rows]
        except (sqlite3.Error, OSError) as e:
            _log.warning("读取笔记索引失败: %s", e)
            return None

    # ------------------------------------------------------------------
    # 增量同步
    # ------------------------------------------------------------------
    def ensure_fresh(self, force: bool = False) -> bool:
        """按 (mtime_ns, size) 增量重建索引；成功返回 True。"""
        if not index_enabled():
            return False
        try:
            with self._lock:
                conn = self._connect()
                self._sync_tasks(conn, force)
                self._sync_notes(conn, force)
                return True
        except (sqlite3.Error, OSError) as e:
            _log.warning("索引同步失败，回退文件解析: %s", e)
            return False

    def _sync_tasks(self, conn: sqlite3.Connection, force: bool):
        task_dir = _task_dir()
        if not os.path.isdir(task_dir):
            return
        known = {
            row["path"]: (row["mtime_ns"], row["size"])
            for row in conn.execute(
                "SELECT path, mtime_ns, size FROM files WHERE kind = 'task'"
            ).fetchall()
        }
        seen = set()
        for name in os.listdir(task_dir):
            if not name.endswith(_TASK_SUFFIX):
                continue
            path = os.path.join(task_dir, name)
            key = _stat_key(path)
            if key is None:
                continue
            seen.add(path)
            if force or known.get(path) != key:
                self._index_task_file(conn, path, key)
        stale = [p for p in known if p not in seen]
        if stale:
            with conn:
                for path in stale:
                    conn.execute("DELETE FROM tasks WHERE path = ?", (path,))
                    conn.execute("DELETE FROM files WHERE path = ?", (path,))

    def _sync_notes(self, conn: sqlite3.Connection, force: bool):
        for kind in _NOTE_KINDS:
            folder = _note_dir(kind)
            if not os.path.isdir(folder):
                # 目录不存在（如外部磁盘未挂载）时保留已有索引，不清空
                continue
            known = {
                row["path"]: (row["mtime_ns"], row["size"])
                for row in conn.execute(
                    "SELECT path, mtime_ns, size FROM notes WHERE kind = ?", (kind,)
                ).fetchall()
            }
            seen = set()
            for name in os.listdir(folder):
                if not name.lower().endswith(".md"):
                    continue
                path = os.path.join(folder, name)
                key = _stat_key(path)
                if key is None:
                    continue
                seen.add(path)
                if force or known.get(path) != key:
                    with conn:
                        conn.execute(
                            "INSERT OR REPLACE INTO notes(path, kind, title,"
                            " mtime_ns, size) VALUES(?, ?, ?, ?, ?)",
                            (path, kind, os.path.splitext(name)[0], key[0], key[1]),
                        )
            stale = [p for p in known if p not in seen]
            if stale:
                with conn:
                    for path in stale:
                        conn.execute("DELETE FROM notes WHERE path = ?", (path,))

    def invalidate(self, path: str = None):
        """让指定文件（或全部）下次查询时重新解析。"""
        if not index_enabled():
            return
        try:
            with self._lock:
                conn = self._connect()
                with conn:
                    if path:
                        conn.execute("DELETE FROM files WHERE path = ?", (path,))
                        conn.execute("DELETE FROM tasks WHERE path = ?", (path,))
                    else:
                        conn.execute("DELETE FROM files")
                        conn.execute("DELETE FROM tasks")
                        conn.execute("DELETE FROM notes")
        except (sqlite3.Error, OSError) as e:
            _log.warning("索引失效标记失败: %s", e)


def _task_dir() -> str:
    from core.note_ops import _subdir
    return _subdir("task")

"""JSON 配置读写，点分隔路径访问，默认值合并。

用法:
    s = AppSettings()
    s.get("general.auto_start")         # -> False
    s.set("general.auto_start", True)
    s.save()
"""
import json
import os
import copy
import sys

from core.logger import get_logger

_log = get_logger(__name__)


# 默认配置（首次运行无 config.json 时使用）
DEFAULT_CONFIG = {
    "general": {
        "auto_start": False,
        "check_update_on_start": True,
        "notify_level": "errors_only",
    },
    "appearance": {
        # 界面主题：light / dark
        "theme": "light",
    },
    "ui": {
        # 主窗口几何信息（saveGeometry 的 base64）
        "window": {"geometry": ""},
        # 启动时打开主窗口（默认只在首次运行时展示）
        "open_on_start": False,
        # 关闭窗口时隐藏到托盘（关闭则直接退出程序）
        "close_to_tray": True,
    },
    "index": {
        # SQLite 索引缓存开关；关闭后每次直接解析 Markdown
        "enabled": True,
    },
    "update": {
        # 远程 version.json 地址；为空则不做更新检查
        "remote_url": "",
    },
    "reminder": {
        # 到期任务与周报提醒总开关
        "enabled": True,
    },
    "tasks": {
        # 新一周首次启动时继承上周未完成任务，并记录已处理的周次
        "auto_carry_over": True,
        "last_auto_carry_week": "",
    },
    "backup": {
        "enabled": False,
        "keep": 7,
        # 最近一次自动备份日期（YYYY-MM-DD），用于每天只备份一次
        "last_date": "",
        "dir": "",
    },
    "editor": {
        "path": r"D:\Program Files\Typora\Typora.exe",
        "auto_open": True,
    },
    "paths": {
        "base": r"E:\Docuement\Note\WorkRecordHub",
        "report_base": r"E:\Docuement\Note\周报",
        "merge_base": r"E:\Docuement\Note\WorkRecordHub\Merge",
        "git_repo": r"E:\Docuement\Note",
        "knowledge_base": r"E:\Docuement\Note\知识库",
        "subdirs": {
            "daily": "Daily",
            "weekly": "Weekly",
            "meeting": "Meeting",
            "bug": "Bug",
            "project": "Project",
            "task": "Task",
            "merge": "Merge",
        },
    },
    "language": "zh_CN",
    "ai": {
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "deepseek-chat",
        "timeout": 120,
    },
    "git": {
        "commit_template": "Update weekly report {date}",
    },
    "author": "",
}


def _exe_dir() -> str:
    """返回 exe / 主脚本所在目录（便携设计：config.json 与 exe 同目录）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(sys.argv[0]))


class AppSettings:
    """配置管理：单例式读写 config.json。"""

    _instance = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, path: str = None):
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self._path = path or os.path.join(_exe_dir(), "config.json")
        self._data = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    # ---- 内部工具 ----
    @staticmethod
    def _navigate(data: dict, parts: list, create: bool = False):
        cur = data
        for i, p in enumerate(parts):
            if p not in cur or not isinstance(cur[p], dict) and i < len(parts) - 1:
                if create:
                    cur[p] = {}
                else:
                    return cur.get(p) if p in cur else None
            cur = cur[p]
        return cur

    @staticmethod
    def _merge_defaults(target: dict, defaults: dict):
        """递归合并默认值：保留用户已有键，补齐缺失键。"""
        for k, v in defaults.items():
            if k not in target:
                target[k] = copy.deepcopy(v)
            elif isinstance(v, dict) and isinstance(target.get(k), dict):
                AppSettings._merge_defaults(target[k], v)

    # ---- 公共接口 ----
    @property
    def path(self) -> str:
        return self._path

    def load(self):
        """从磁盘读取 config.json，与默认值合并。"""
        if not os.path.exists(self._path):
            self._data = copy.deepcopy(DEFAULT_CONFIG)
            # 首次运行生成默认配置文件
            self.save()
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                user_data = json.load(f)
            self._data = copy.deepcopy(DEFAULT_CONFIG)
            self._merge_defaults(user_data, DEFAULT_CONFIG)
            self._data = user_data
        except (json.JSONDecodeError, OSError) as e:
            _log.warning("读取配置失败，使用默认值: %s (%s)", self._path, e)
            self._data = copy.deepcopy(DEFAULT_CONFIG)

    def save(self):
        """原子写入配置：先写临时文件再替换，避免中途崩溃留下半截 JSON。"""
        tmp_path = self._path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self._path)
            return True
        except OSError as e:
            _log.error("保存配置失败: %s (%s)", self._path, e)
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            return False

    def get(self, dotted_key: str, default=None):
        """get("general.auto_start") -> bool"""
        parts = dotted_key.split(".")
        cur = self._data
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                return default
        return cur

    def set(self, dotted_key: str, value):
        """set("general.auto_start", True)"""
        parts = dotted_key.split(".")
        cur = self._data
        for p in parts[:-1]:
            if p not in cur or not isinstance(cur[p], dict):
                cur[p] = {}
            cur = cur[p]
        cur[parts[-1]] = value

    def all(self) -> dict:
        return copy.deepcopy(self._data)

    def reload(self):
        self.load()

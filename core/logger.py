"""应用日志：滚动写入 logs/app.log，并安装全局未捕获异常钩子。

日志目录优先使用程序所在目录下的 logs/；该目录不可写时退到
%LOCALAPPDATA%/WorkRecordHub/logs（避免装在 Program Files 时静默丢日志）。
"""
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

_ROOT_LOGGER_NAME = "workrecordhub"
_setup_done = False


def _app_dir() -> str:
    """程序所在目录（打包后为 exe 目录，开发时为项目根目录）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write_test")
        with open(probe, "w", encoding="utf-8"):
            pass
        os.remove(probe)
        return True
    except OSError:
        return False


def _log_dir() -> str:
    candidates = [
        os.path.join(_app_dir(), "logs"),
        os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                     "WorkRecordHub", "logs"),
    ]
    for path in candidates:
        if _writable(path):
            return path
    return candidates[-1]


def _excepthook(exc_type, exc, tb):
    """记录未捕获异常；开发模式下同时保留控制台输出。"""
    get_logger().critical("未捕获异常", exc_info=(exc_type, exc, tb))
    if not getattr(sys, "frozen", False):
        sys.__excepthook__(exc_type, exc, tb)


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """初始化日志（只执行一次）。"""
    global _setup_done
    logger = get_logger()
    if _setup_done:
        return logger
    _setup_done = True

    logger.setLevel(level)
    logger.propagate = False
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S"
    )
    try:
        handler = RotatingFileHandler(
            os.path.join(_log_dir(), "app.log"),
            maxBytes=1_000_000, backupCount=3, encoding="utf-8",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    except OSError:
        pass

    sys.excepthook = _excepthook
    return logger


def get_logger(name: str = "") -> logging.Logger:
    """获取日志器。模块内使用 get_logger(__name__)。"""
    if name:
        return logging.getLogger(f"{_ROOT_LOGGER_NAME}.{name}")
    return logging.getLogger(_ROOT_LOGGER_NAME)

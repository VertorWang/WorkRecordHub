"""文件合并: 多选文件按文件名中的日期自动排序，合并输出到 Merge 目录。"""
import os
import re
from datetime import datetime

from config.settings import AppSettings
from config.i18n import I18n
from core.note_ops import _subdir, _create_file


_DATE_PATTERNS = [
    # 2026-10-13 / 2026-10-13-W41-D2
    re.compile(r"(\d{4})-(\d{2})-(\d{2})"),
    # 2026.10.13
    re.compile(r"(\d{4})\.(\d{2})\.(\d{2})"),
    # 2026_10_13
    re.compile(r"(\d{4})_(\d{2})_(\d{2})"),
    # 20261013 / Meeting-20261013-120000
    re.compile(r"(\d{4})(\d{2})(\d{2})"),
]

# YYYYMMDD-HHMMSS（Meeting / Bug 记录）
_TIME_PATTERN = re.compile(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})")


def _extract_datetime(filename: str):
    """从文件名提取日期时间，返回 datetime 或 None。"""
    name = os.path.basename(filename)
    # 优先匹配带时间的（YYYYMMDD-HHMMSS）
    tm = _TIME_PATTERN.search(name)
    if tm:
        try:
            return datetime(int(tm.group(1)), int(tm.group(2)), int(tm.group(3)),
                            int(tm.group(4)), int(tm.group(5)), int(tm.group(6)))
        except ValueError:
            pass
    for pat in _DATE_PATTERNS:
        m = pat.search(name)
        if m:
            try:
                return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
    return None


def _extract_date_key(filename: str) -> str:
    """从文件名提取日期作为排序键。无法提取则返回空串。"""
    dt = _extract_datetime(filename)
    if dt is None:
        return ""
    # 带时间则用完整时间，否则只到日
    if dt.hour or dt.minute or dt.second:
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return dt.strftime("%Y-%m-%d")


def _read_text(path: str) -> str:
    """读取文件内容，UTF-8 失败时回退 GBK，失败信息以文本形式返回。"""
    for enc in ("utf-8-sig", "gbk"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
        except OSError as e:
            return I18n.tr("merge.read_failed", error=e) + "\n"
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as e:
        return I18n.tr("merge.read_failed", error=e) + "\n"


def merge_files(filepaths: list) -> str:
    """合并给定文件，按日期排序输出到 Merge 目录。返回输出文件路径。

    filepaths: 用户多选的文件绝对路径列表。
    """
    if not filepaths:
        raise ValueError("No files to merge")

    # 排序：有日期的按日期升序，无日期的排到最后
    sorted_files = sorted(filepaths, key=lambda p: (_extract_date_key(p) == "", _extract_date_key(p), p))

    merge_dir = _subdir("merge")
    merge_base = AppSettings().get("paths.merge_base", "")
    if merge_base:
        merge_dir = merge_base

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_name = f"Merged-{timestamp}.md"
    os.makedirs(merge_dir, exist_ok=True)
    out_path = os.path.join(merge_dir, out_name)

    parts = [f"# {I18n.tr('merge.title')} {timestamp}\n\n"]
    for fp in sorted_files:
        name = os.path.basename(fp)
        dt = _extract_datetime(name)
        # 分节标题用日期（与 workRecord.py 一致），无日期则回退到文件名 stem
        if dt:
            title = dt.strftime("%Y-%m-%d %H:%M:%S") if (dt.hour or dt.minute or dt.second) else dt.strftime("%Y-%m-%d")
        else:
            title = os.path.splitext(name)[0]
        parts.append(f"\n---\n\n## {title}\n\n")
        parts.append(_read_text(fp))
        parts.append("\n")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    return out_path

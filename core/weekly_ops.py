"""周报汇总 / 发布。

汇总: 收集本周所有日报内容，写入周报的 Daily Summary 章节。
发布: 提取 Manual Notes 内容，生成正式周报到独立目录。
旧版 AUTO_START / AUTO_END 区域会在再次汇总时自动迁移为普通章节。
"""
import os
import re
from datetime import date

from config.settings import AppSettings
from config.i18n import I18n
from core.note_ops import _week_info, _friday_of_week, _subdir, _create_file
from core.logger import get_logger

_log = get_logger(__name__)

# 仅用于读取和迁移旧周报，新建周报不再写入这两个标记。
AUTO_START = "<!-- AUTO_START -->"
AUTO_END = "<!-- AUTO_END -->"
DAILY_SUMMARY_HEADER = "## Daily Summary"
MANUAL_NOTES_HEADER = "## Manual Notes"


# ---------------------------------------------------------------------------
# 日报汇总
# ---------------------------------------------------------------------------
def _daily_files_of_week(target_date: date) -> list:
    """返回本周所有日报文件路径（按日期升序）。

    日报文件名: {YYYY-MM-DD}-W{周数}-D{星期}.md
    """
    week, _ = _week_info(target_date)
    year = target_date.year  # 使用日历年（与 %W 算法一致）
    daily_dir = _subdir("daily")
    if not os.path.isdir(daily_dir):
        return []
    pattern = re.compile(rf"^\d{{4}}-\d{{2}}-\d{{2}}-W{week}-D[1-7]\.md$")
    files = []
    for name in os.listdir(daily_dir):
        if pattern.match(name):
            # 校验日历周数归属与文件名一致（%W 算法）
            try:
                d = date.fromisoformat(name[:10])
                d_week, _ = _week_info(d)
                if d.year == year and d_week == week:
                    files.append(os.path.join(daily_dir, name))
            except ValueError:
                continue
    files.sort()
    return files


def _read_file(path: str) -> str:
    """读取文件，UTF-8 失败时回退 GBK（中文 Windows 编辑器常写 GBK）。

    注意 UnicodeDecodeError 继承自 ValueError 而非 OSError，必须单独捕获，
    否则单个非 UTF-8 的日报会导致整个周报汇总失败。
    """
    for enc in ("utf-8-sig", "gbk"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
        except OSError:
            return ""
    # 最终兜底：忽略无法解码的字节，保证汇总不会因此中断
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def weekly_path_for(target_date: date = None) -> str:
    """返回指定日期所在周的周报路径（不创建）。"""
    friday = _friday_of_week(target_date or date.today())
    week, _ = _week_info(friday)
    return os.path.join(_subdir("weekly"), f"{friday.isoformat()}-W{week}.md")


def get_daily_summary(weekly_path: str) -> str:
    """读取 Daily Summary；尚未迁移的旧 AUTO 文件也可直接读取。"""
    text = _read_file(weekly_path)
    legacy = re.search(
        rf"{re.escape(AUTO_START)}(.*?){re.escape(AUTO_END)}", text, re.DOTALL
    )
    if legacy is not None:
        return legacy.group(1).strip()
    return _extract_section(text, DAILY_SUMMARY_HEADER)


def get_manual_notes(weekly_path: str) -> str:
    """返回周报中 Manual Notes 区域的内容（供发布前检查是否为空）。"""
    return _extract_manual_notes(weekly_path)


def publish_target_path(target_date: date = None) -> str:
    """返回发布后的周报输出路径（不写文件）。"""
    friday = _friday_of_week(target_date or date.today())
    week, _ = _week_info(friday)
    author = AppSettings().get("author", "")
    report_base = AppSettings().get("paths.report_base", "")
    if not report_base:
        raise ValueError("Report base path not configured")
    name = f"{friday.isoformat()}-W{week}-{I18n.tr('weekly.file_suffix')}"
    if author:
        name += f"-{author}"
    return os.path.join(report_base, f"{name}.md")


def create_or_update_weekly(target_date: date = None) -> str:
    """创建或更新本周周报，将本周日报汇总到 Daily Summary。返回周报路径。"""
    today = target_date or date.today()
    friday = _friday_of_week(today)
    week, _ = _week_info(friday)

    weekly_dir = _subdir("weekly")
    filename = f"{friday.isoformat()}-W{week}.md"
    weekly_path = os.path.join(weekly_dir, filename)

    if os.path.exists(weekly_path):
        _aggregate_into_existing(weekly_path, today)
    else:
        content = (
            f"# {I18n.tr('weekly.title')} {friday.isoformat()} (W{week})\n\n"
            f"{DAILY_SUMMARY_HEADER}\n\n"
            f"{MANUAL_NOTES_HEADER}\n\n"
        )
        weekly_path = _create_file(weekly_dir, filename, content)
        _aggregate_into_existing(weekly_path, today)
    return weekly_path


def _section_range(text: str, header: str):
    """返回二级章节的标题匹配和正文结束位置；章节到下一个二级标题为止。"""
    match = re.search(rf"(?m)^{re.escape(header)}[ \t]*\r?$", text)
    if match is None:
        return None
    next_h2 = re.search(r"(?m)^##[ \t]+", text[match.end():])
    end = match.end() + next_h2.start() if next_h2 else len(text)
    return match, end


def _extract_section(text: str, header: str) -> str:
    section = _section_range(text, header)
    if section is None:
        return ""
    match, end = section
    return text[match.end():end].strip()


def _replace_section(text: str, header: str, content: str) -> str:
    """替换普通二级章节正文，保留标题及其他章节。"""
    section = _section_range(text, header)
    if section is None:
        raise ValueError(f"Section not found: {header}")
    match, end = section
    prefix = text[:match.end()].rstrip()
    suffix = text[end:].lstrip("\r\n")
    result = f"{prefix}\n\n{content.strip()}\n"
    if suffix:
        result += "\n" + suffix
    return result


def _aggregate_into_existing(weekly_path: str, target_date: date):
    """更新 Daily Summary；旧 AUTO 区域会同时迁移为普通 Markdown 章节。"""
    daily_files = _daily_files_of_week(target_date)
    aggregated = []
    for fp in daily_files:
        stem = os.path.splitext(os.path.basename(fp))[0]
        body = _read_file(fp).strip()
        aggregated.append(f"### {stem}\n\n{body}\n")
    auto_content = "\n".join(aggregated).strip()

    text = _read_file(weekly_path)
    legacy = re.search(
        rf"{re.escape(AUTO_START)}.*?{re.escape(AUTO_END)}", text, re.DOTALL
    )
    if legacy is not None:
        prefix = text[:legacy.start()].rstrip()
        suffix = text[legacy.end():].lstrip("\r\n")
        new_text = f"{prefix}\n\n" if prefix else ""
        new_text += f"{DAILY_SUMMARY_HEADER}\n\n{auto_content}\n"
        if suffix:
            new_text += "\n" + suffix
    elif _section_range(text, DAILY_SUMMARY_HEADER) is not None:
        new_text = _replace_section(text, DAILY_SUMMARY_HEADER, auto_content)
    else:
        block = f"{DAILY_SUMMARY_HEADER}\n\n{auto_content}\n\n"
        manual = _section_range(text, MANUAL_NOTES_HEADER)
        if manual is not None:
            prefix = text[:manual[0].start()].rstrip()
            new_text = f"{prefix}\n\n" if prefix else ""
            new_text += block + text[manual[0].start():]
        else:
            prefix = text.rstrip()
            new_text = f"{prefix}\n\n" if prefix else ""
            new_text += block
    try:
        with open(weekly_path, "w", encoding="utf-8") as f:
            f.write(new_text)
    except OSError as e:
        _log.error("写入周报失败: %s (%s)", weekly_path, e)
        raise


# ---------------------------------------------------------------------------
# 发布
# ---------------------------------------------------------------------------
def _extract_manual_notes(weekly_path: str) -> str:
    """提取 Manual Notes 区域的内容（到下一个二级标题或文件尾）。"""
    return _extract_section(_read_file(weekly_path), MANUAL_NOTES_HEADER)


def set_manual_notes(weekly_path: str, notes: str) -> str:
    """保存可编辑的周报正文到 Manual Notes，不改动日报汇总。"""
    if not os.path.exists(weekly_path):
        raise FileNotFoundError(weekly_path)
    text = _read_file(weekly_path)
    if _section_range(text, MANUAL_NOTES_HEADER) is not None:
        new_text = _replace_section(text, MANUAL_NOTES_HEADER, notes)
    else:
        new_text = f"{text.rstrip()}\n\n{MANUAL_NOTES_HEADER}\n\n{notes.strip()}\n"
    try:
        with open(weekly_path, "w", encoding="utf-8") as f:
            f.write(new_text)
    except OSError as e:
        _log.error("写入周报正文失败: %s (%s)", weekly_path, e)
        raise
    return weekly_path


def publish_weekly(weekly_path: str = None, target_date: date = None) -> str:
    """提取 Manual Notes，生成正式周报到周报输出目录并返回文件路径。"""
    today = target_date or date.today()
    friday = _friday_of_week(today)
    week, _ = _week_info(friday)

    if weekly_path is None:
        weekly_path = weekly_path_for(today)
    if not os.path.exists(weekly_path):
        raise FileNotFoundError(weekly_path)

    notes = _extract_manual_notes(weekly_path)
    author = AppSettings().get("author", "")
    report_base = AppSettings().get("paths.report_base", "")
    if not report_base:
        raise ValueError("Report base path not configured")

    out_path = publish_target_path(today)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    header = f"# {I18n.tr('weekly.title')} {friday.isoformat()} (W{week})\n\n"
    if author:
        header += f"> {I18n.tr('weekly.author_line', author=author)}\n\n"
    content = header + f"{notes}\n"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(content)

    return out_path

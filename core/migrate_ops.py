"""文件打包迁移: 收集所有笔记目录的文件，打包为 zip 备份以便迁移到其他电脑。

收集范围:
  - paths.base 下的各子目录 (Daily / Weekly / Meeting / Bug / Project / Task)
  - Merge 目录 (paths.merge_base 优先，否则 paths.base/Merge)
  - 周报输出目录 (paths.report_base)
  - 知识库目录 (paths.knowledge_base，含索引文件)

zip 内保留顶层分类标签，便于在目标电脑手动解压到对应位置。
"""
import os
import shutil
import zipfile
from datetime import date, datetime

from config.settings import AppSettings
from core.logger import get_logger

_log = get_logger(__name__)


# 与 settings.py 中 subdirs 默认键保持一致顺序
_SUBDIR_KEYS = ["daily", "weekly", "meeting", "bug", "project", "task", "merge"]


def _collect_dirs(require_exists: bool = True) -> list:
    """返回 [(label, abs_path), ...] 待打包/待恢复目录列表，按规范顺序。

    Args:
        require_exists: 为 False 时也返回配置了但尚不存在的目录（恢复备份时用）。
    """
    s = AppSettings()
    base = s.get("paths.base", "") or ""
    merge_base = s.get("paths.merge_base", "") or ""
    report_base = s.get("paths.report_base", "") or ""
    knowledge_base = s.get("paths.knowledge_base", "") or ""
    subdirs = s.get("paths.subdirs", {}) or {}

    dirs = []
    seen_real = set()

    def _push(label: str, path: str):
        if not path:
            return
        if require_exists and not os.path.isdir(path):
            return
        real = os.path.realpath(path)
        if real in seen_real:
            return
        seen_real.add(real)
        dirs.append((label, path))

    for key in _SUBDIR_KEYS:
        name = subdirs.get(key, key.capitalize())
        # merge 优先使用 merge_base；其余按 base/subdir_name
        if key == "merge" and merge_base:
            path = merge_base
        else:
            path = os.path.join(base, name) if base else ""
        _push(name, path)

    # 周报输出目录单独处理（可能位于 base 之外）
    if report_base:
        label = os.path.basename(report_base.rstrip("/\\")) or "Reports"
        # 防止与子目录标签冲突
        if label.lower() in {d[0].lower() for d in dirs}:
            label = "Reports"
        _push(label, report_base)

    # 知识库目录单独处理（独立于 base，含索引文件）
    if knowledge_base:
        label = os.path.basename(knowledge_base.rstrip("/\\")) or "Knowledge"
        if label.lower() in {d[0].lower() for d in dirs}:
            label = "Knowledge"
        _push(label, knowledge_base)

    return dirs


def package_notes(output_path: str) -> tuple:
    """打包所有笔记目录到 zip 文件。

    Args:
        output_path: 用户选定的输出 zip 路径（已含 .zip 后缀）。

    Returns:
        (output_path, file_count) - 文件数 0 时仍会生成空 zip 占位（调用方决定如何提示）。
    """
    dirs = _collect_dirs()
    file_count = 0

    # 确保父目录存在
    parent = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(parent, exist_ok=True)

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for label, dir_path in dirs:
            for root, _, files in os.walk(dir_path):
                for fn in files:
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, dir_path)
                    # zip 内使用正斜杠（跨平台）
                    arc = f"{label}/{rel}".replace("\\", "/")
                    zf.write(full, arc)
                    file_count += 1

        # 写入打包清单，便于用户在目标电脑核对
        try:
            manifest = _build_manifest(dirs, file_count)
            zf.writestr("__manifest.txt", manifest)
        except OSError:
            pass

    return output_path, file_count


def _build_manifest(dirs: list, file_count: int) -> str:
    """生成 zip 内的清单文本，列出每类目录及文件数。"""
    lines = [
        f"WorkRecordHub Backup Manifest",
        f"Created: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Total files: {file_count}",
        "",
        "Per-directory file counts:",
    ]
    for label, dir_path in dirs:
        n = 0
        for _root, _d, files in os.walk(dir_path):
            n += len(files)
        lines.append(f"  {label}: {n}  ({dir_path})")
    return "\n".join(lines) + "\n"


def default_zip_name() -> str:
    """默认 zip 文件名: WorkRecordHub-Backup-YYYYMMDD-HHMMSS.zip"""
    return f"WorkRecordHub-Backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"


# ---------------------------------------------------------------------------
# 自动备份
# ---------------------------------------------------------------------------
def backup_dir() -> str:
    """自动备份目录：优先 backup.dir；否则放在笔记根目录的上一级，避免被再次打包。"""
    s = AppSettings()
    custom = (s.get("backup.dir", "") or "").strip()
    if custom:
        return custom
    base = (s.get("paths.base", "") or "").strip()
    if base:
        return os.path.join(os.path.dirname(os.path.abspath(base)), "WorkRecordHubBackups")
    return os.path.join(os.path.expanduser("~"), "Documents", "WorkRecordHubBackups")


def _prune_backups(directory: str, keep: int):
    """只保留最近 keep 份 Auto-Backup-*.zip。"""
    try:
        items = [
            os.path.join(directory, n) for n in os.listdir(directory)
            if n.startswith("Auto-Backup-") and n.lower().endswith(".zip")
        ]
    except OSError:
        return
    items.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for path in items[max(keep, 1):]:
        try:
            os.remove(path)
        except OSError as e:
            _log.warning("清理旧备份失败: %s (%s)", path, e)


def auto_backup() -> str:
    """每天自动备份一次，返回备份 zip 路径；无需备份时返回空串。"""
    s = AppSettings()
    if not s.get("backup.enabled", True):
        return ""
    today = date.today().isoformat()
    if s.get("backup.last_date", "") == today:
        return ""

    directory = backup_dir()
    os.makedirs(directory, exist_ok=True)
    out_path = os.path.join(directory, f"Auto-Backup-{datetime.now():%Y%m%d-%H%M%S}.zip")
    _, count = package_notes(out_path)
    if count == 0:
        try:
            os.remove(out_path)
        except OSError:
            pass
        _log.info("自动备份跳过：没有可备份的文件")
        return ""

    s.set("backup.last_date", today)
    s.save()
    _prune_backups(directory, int(s.get("backup.keep", 7)))
    _log.info("自动备份完成: %s (%d 个文件)", out_path, count)
    return out_path


# ---------------------------------------------------------------------------
# 从备份恢复
# ---------------------------------------------------------------------------
def restore_from_zip(zip_path: str) -> tuple:
    """把备份 zip 恢复到当前配置的目录（同名文件会被覆盖）。

    zip 内顶层目录名（label）按当前配置的子目录名匹配，因此换机器、
    路径不同也能恢复。__manifest.txt 等无顶层分类的条目会被忽略。

    Returns:
        (restored_count, skipped_labels) - 恢复的文件数与被跳过（无匹配目录）的顶层标签集合。
    """
    if not os.path.isfile(zip_path):
        raise FileNotFoundError(zip_path)

    mapping = {label.lower(): path for label, path in _collect_dirs(require_exists=False)}
    restored = 0
    skipped = set()

    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            arc = info.filename.replace("\\", "/")
            if "/" not in arc:
                continue  # 如 __manifest.txt，无分类信息
            label, rel = arc.split("/", 1)
            target_dir = mapping.get(label.lower())
            parts = rel.split("/")
            if not target_dir or not rel or ".." in parts:
                skipped.add(label)
                continue
            dest = os.path.join(target_dir, *parts)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
            restored += 1

    _log.info("从备份恢复完成: %s (%d 个文件)", zip_path, restored)
    return restored, skipped

"""知识管理：独立知识库目录 + 索引文件。

存储方案:
  - 知识条目: 知识库目录（含各级子目录）下的任意文件
      * Markdown 文档沿用命名约定 `{名字}-{YYYY-MM-DD}.md`，新建时按此创建
      * 其他格式（html / pdf / 图片等）直接纳入索引，仅用于浏览与打开
  - 索引文件: `<knowledge_base>/.knowledge_index.json`
      * 含全部条目与属性 (name/file/created/modified_ts/pinned/favorite/tags)
      * 条目 file 为相对知识库根目录的路径（POSIX 分隔符），可含子目录
      * 打开界面读索引 + 校验磁盘文件集合与 mtime，正常不重读正文
      * 文件增删改 或 手动刷新 才全量递归扫描重建
  - md 文档只写 `# {名字}`，属性不写入文档

索引是缓存 + 属性库；磁盘文件仍是唯一真实来源。
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime

from config.settings import AppSettings
from core.logger import get_logger

_log = get_logger(__name__)


INDEX_FILENAME = ".knowledge_index.json"
INDEX_VERSION = 1
# 用户未配置时的兜底目录
DEFAULT_KNOWLEDGE_DIR = r"E:\Docuement\Note\知识库"

_ILLEGAL_CHARS = set('\\/:*?"<>|')
_DATE_SUFFIX_RE = re.compile(r"-(\d{4}-\d{2}-\d{2})$")
_TITLE_RE = re.compile(r"^#\s+(.+?)\s*$")

# 可解析正文标题的纯文本格式；其余格式按文件名取名
TEXT_EXTS = {".md", ".markdown", ".txt"}
# 递归扫描时跳过的目录名 / 文件
_SKIP_DIR_NAMES = {"__pycache__"}
_SKIP_FILE_NAMES = {"desktop.ini", "thumbs.db"}


class KnowledgeExistsError(Exception):
    """同名知识已存在（唯一标识为名字，忽略大小写）。"""

    def __init__(self, file: str):
        super().__init__(file)
        self.file = file


# ---------------------------------------------------------------------------
# 目录 / 索引
# ---------------------------------------------------------------------------
def knowledge_dir() -> str:
    """知识库目录（自动创建）。

    统一返回绝对路径；配置里如果是相对路径，转成相对于配置文件所在目录的绝对路径。
    否则用户换工作目录后同一配置会指向不同位置（explorer /select 也会解析错）。
    """
    path = (AppSettings().get("paths.knowledge_base", "") or "").strip()
    if not path:
        path = DEFAULT_KNOWLEDGE_DIR
    if not os.path.isabs(path):
        # 相对路径按配置文件所在目录解析
        cfg_dir = os.path.dirname(AppSettings().path) or os.getcwd()
        path = os.path.abspath(os.path.join(cfg_dir, path))
    path = os.path.abspath(os.path.normpath(path))
    os.makedirs(path, exist_ok=True)
    return path


def index_path() -> str:
    return os.path.join(knowledge_dir(), INDEX_FILENAME)


def abs_path(file: str) -> str:
    """条目相对路径 → 绝对路径（兼容 `/` 与 `\\` 分隔符）。"""
    rel = (file or "").replace("/", os.sep).replace("\\", os.sep)
    return os.path.normpath(os.path.join(knowledge_dir(), rel))


def file_ext(file: str) -> str:
    """条目文件扩展名（小写、含点）；无扩展名返回空串。"""
    return os.path.splitext(file or "")[1].lower()


def is_text_file(file: str) -> bool:
    return file_ext(file) in TEXT_EXTS


def folder_of(file: str) -> str:
    """条目所在相对目录（POSIX 分隔符）；根目录返回空串。"""
    return os.path.dirname((file or "").replace("\\", "/"))


def _empty_index() -> dict:
    return {"version": INDEX_VERSION, "last_scan": 0.0, "dir_mtime": 0.0, "items": []}


def load_index() -> dict:
    """读索引；不存在/损坏时返回空索引。"""
    try:
        with open(index_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return _empty_index()
    if not isinstance(data, dict):
        return _empty_index()
    data["version"] = data.get("version", INDEX_VERSION)
    data["last_scan"] = float(data.get("last_scan", 0.0) or 0.0)
    data["dir_mtime"] = float(data.get("dir_mtime", 0.0) or 0.0)
    if not isinstance(data.get("items"), list):
        data["items"] = []
    return data


def save_index(index: dict) -> None:
    """索引落盘（写失败静默忽略，不改动磁盘知识文件）。"""
    index["version"] = INDEX_VERSION
    try:
        with open(index_path(), "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _dir_mtime() -> float:
    try:
        return os.path.getmtime(knowledge_dir())
    except OSError:
        return 0.0


# ---------------------------------------------------------------------------
# 命名 / 解析
# ---------------------------------------------------------------------------
def sanitize_name(name: str) -> str:
    """文件名净化：非法字符替换为 `_`，去掉首尾空白。"""
    cleaned = "".join("_" if ch in _ILLEGAL_CHARS else ch for ch in (name or ""))
    return cleaned.strip()


def build_filename(name: str, d: date) -> str:
    return f"{sanitize_name(name)}-{d.isoformat()}.md"


def _stem(filename: str) -> str:
    """去掉任意扩展名（含子目录时取最后一段）。"""
    return os.path.splitext(os.path.basename(filename))[0]


def _name_from_filename(filename: str) -> str:
    stem = _stem(filename)
    m = _DATE_SUFFIX_RE.search(stem)
    if m:
        stem = stem[:m.start()]
    return stem


def _created_from_filename(filename: str):
    """从文件名末尾的 ISO 日期解析创建日期；取不到返回 None。"""
    m = _DATE_SUFFIX_RE.search(_stem(filename))
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def parse_name(filepath: str) -> str:
    """取名字：纯文本文件优先读正文首个 `# 标题` 行，否则回退「文件名去日期后缀」。"""
    if is_text_file(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                for _ in range(20):
                    line = f.readline()
                    if not line:
                        break
                    m = _TITLE_RE.match(line.strip())
                    if m:
                        return m.group(1).strip()
        except (OSError, UnicodeDecodeError):
            pass
    return _name_from_filename(os.path.basename(filepath))


# ---------------------------------------------------------------------------
# 扫描 / 列举
# ---------------------------------------------------------------------------
def _iter_files():
    """递归遍历知识库，产出 (相对路径, 绝对路径, mtime)。

    相对路径使用 POSIX 分隔符；跳过隐藏文件/目录、索引本身与系统垃圾文件。
    """
    base = knowledge_dir()
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs
                         if not d.startswith(".") and d not in _SKIP_DIR_NAMES)
        for fn in sorted(files):
            low = fn.lower()
            if fn.startswith(".") or fn.startswith("~$") or low in _SKIP_FILE_NAMES:
                continue
            full = os.path.join(root, fn)
            try:
                mt = os.path.getmtime(full)
            except OSError:
                continue
            rel = os.path.relpath(full, base).replace(os.sep, "/")
            yield rel, full, mt


def _fs_state() -> dict:
    """当前磁盘状态: {相对路径: mtime}。"""
    return {rel: mt for rel, _full, mt in _iter_files()}


def _items_from_state(state: dict) -> list:
    """按磁盘状态生成条目列表（属性用默认值）。"""
    base = knowledge_dir()
    items = []
    for rel, mt in state.items():
        full = os.path.join(base, rel.replace("/", os.sep))
        created = _created_from_filename(rel)
        if created is None:
            created = datetime.fromtimestamp(mt).date()
        items.append({
            "name": parse_name(full),
            "file": rel,
            "created": created.isoformat(),
            "modified_ts": mt,
            "pinned": False,
            "favorite": False,
            "tags": [],
        })
    return items


def scan_dir() -> list:
    """全量递归扫描知识库，返回条目列表（属性默认值）。"""
    return _items_from_state(_fs_state())


def _carry_over(new_items: list, old_items: list) -> list:
    """全量扫描后，按相对路径（其次按名字）继承旧索引中的属性。

    否则「刷新」会清空置顶/收藏/标签；外部重命名时也可按名字找回属性。
    """
    by_file = {it.get("file"): it for it in old_items if it.get("file")}
    by_name = {}
    for it in old_items:
        key = (it.get("name") or "").strip().casefold()
        if key:
            by_name.setdefault(key, it)
    for it in new_items:
        src = by_file.get(it.get("file"))
        if src is None:
            src = by_name.get((it.get("name") or "").strip().casefold())
        if src is not None:
            it["pinned"] = bool(src.get("pinned"))
            it["favorite"] = bool(src.get("favorite"))
            it["tags"] = list(src.get("tags") or [])
    return new_items


def _rebuild_index(state: dict = None) -> list:
    """全量递归扫描并覆盖索引（属性按文件/名字继承）。"""
    old_items = load_index().get("items") or []
    items = _carry_over(
        _items_from_state(state if state is not None else _fs_state()), old_items)
    save_index({
        "version": INDEX_VERSION,
        "last_scan": datetime.now().timestamp(),
        "dir_mtime": _dir_mtime(),
        "items": items,
    })
    return items


def list_knowledge(force_scan: bool = False) -> list:
    """返回条目列表（含各级子目录）。

    默认读索引 + 校验磁盘文件集合与 mtime（不读正文）；
    索引缺失 / 文件增删或 mtime 变化 / force_scan 时全量扫描重建。
    """
    idx = load_index()
    if force_scan or idx["last_scan"] <= 0:
        return _rebuild_index()

    state = _fs_state()
    indexed = {it.get("file"): it for it in idx["items"] if it.get("file")}
    if set(state) != set(indexed):
        # 文件被新增/删除/移动（含子目录变化） → 全量重建
        return _rebuild_index(state)

    items, changed = [], False
    for rel, mt in state.items():
        it = indexed[rel]
        if abs(mt - float(it.get("modified_ts") or 0.0)) > 1e-6:
            it["modified_ts"] = mt
            changed = True
        items.append(it)
    if changed or len(items) != len(idx["items"]):
        idx["items"] = items
        save_index(idx)
    return items


def all_tags(items: list = None) -> list:
    """所有出现过的标签（去重、忽略大小写排序）。"""
    if items is None:
        items = list_knowledge()
    tags = set()
    for it in items:
        for t in it.get("tags") or []:
            t = (t or "").strip()
            if t:
                tags.add(t)
    return sorted(tags, key=lambda s: s.casefold())


def all_folders(items: list = None) -> list:
    """所有出现过的相对目录（含多级，去根目录，忽略大小写排序）。"""
    if items is None:
        items = list_knowledge()
    folders = {folder_of(it.get("file")) for it in items}
    folders.discard("")
    return sorted(folders, key=lambda s: s.casefold())


# ---------------------------------------------------------------------------
# 增删改（写穿透：改磁盘 + 同步索引）
# ---------------------------------------------------------------------------
def find_by_name(name: str):
    """忽略大小写查重，命中返回文件名（相对知识库目录），否则 None。"""
    target = (name or "").strip().casefold()
    if not target:
        return None
    return find_in(list_knowledge(), target)


def find_in(items: list, name: str, exclude_file: str = None):
    """在给定条目列表中查重（忽略大小写）。"""
    target = (name or "").strip().casefold()
    if not target:
        return None
    for it in items:
        if exclude_file and it.get("file") == exclude_file:
            continue
        if (it.get("name") or "").strip().casefold() == target:
            return it.get("file")
    return None


def _add_index_entry(entry: dict) -> None:
    """登记新条目：先确保索引基线最新，再追加并落盘。"""
    list_knowledge()
    idx = load_index()
    idx["items"] = [it for it in idx["items"] if it.get("file") != entry["file"]]
    idx["items"].append(entry)
    idx["last_scan"] = datetime.now().timestamp()
    idx["dir_mtime"] = _dir_mtime()
    save_index(idx)


def create_knowledge(name: str, folder: str = "") -> str:
    """创建知识文档，返回绝对路径；重名抛 KnowledgeExistsError。

    folder 为相对知识库根目录的子目录（可为多级），不存在时自动创建。
    """
    clean = sanitize_name(name)
    if not clean:
        raise ValueError("empty name")

    existing = find_by_name(clean)
    if existing:
        raise KnowledgeExistsError(existing)

    parts = [p for p in (folder or "").replace("\\", "/").split("/")
             if p and p not in (".", "..")]
    rel_dir = "/".join(parts)

    d = os.path.join(knowledge_dir(), *parts) if parts else knowledge_dir()
    os.makedirs(d, exist_ok=True)

    today = date.today()
    stem = build_filename(clean, today)[:-3]
    full = os.path.join(d, f"{stem}.md")
    seq = 2
    while os.path.exists(full):
        full = os.path.join(d, f"{stem}-{seq}.md")
        seq += 1

    with open(full, "w", encoding="utf-8") as f:
        f.write(f"# {clean}\n\n")

    try:
        mt = os.path.getmtime(full)
    except OSError:
        mt = datetime.now().timestamp()
    filename = os.path.basename(full)
    _add_index_entry({
        "name": clean,
        "file": f"{rel_dir}/{filename}" if rel_dir else filename,
        "created": today.isoformat(),
        "modified_ts": mt,
        "pinned": False,
        "favorite": False,
        "tags": [],
    })
    return full


def update_meta(file: str, **fields) -> None:
    """更新属性（pinned / favorite / tags）并写回索引。"""
    list_knowledge()
    idx = load_index()
    for it in idx["items"]:
        if it.get("file") == file:
            for key in ("pinned", "favorite", "tags"):
                if key in fields:
                    it[key] = fields[key]
            break
    save_index(idx)


def _rewrite_title(filepath: str, name: str) -> None:
    """把正文首个标题行改写为 `# {name}`（没有则插入为首行）。"""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            lines = f.read().split("\n")
    except OSError:
        return
    for i, line in enumerate(lines):
        if _TITLE_RE.match(line.strip()):
            lines[i] = f"# {name}"
            break
    else:
        lines.insert(0, f"# {name}")
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except OSError:
        pass


def rename_knowledge(file: str, new_name: str) -> str:
    """按新名字重命名（保留所在子目录、扩展名、创建日期与属性），返回新相对路径。

    重名（忽略大小写，排除自身）抛 KnowledgeExistsError。
    """
    clean = sanitize_name(new_name)
    if not clean:
        raise ValueError("empty name")

    items = list_knowledge()
    existing = find_in(items, clean, exclude_file=file)
    if existing:
        raise KnowledgeExistsError(existing)

    src = abs_path(file)
    if not os.path.exists(src):
        raise FileNotFoundError(src)

    ext = os.path.splitext(file)[1] or ".md"
    created = _created_from_filename(file) or date.today()
    stem = f"{clean}-{created.isoformat()}"
    dst_dir = os.path.dirname(src)
    dst = os.path.join(dst_dir, f"{stem}{ext}")
    seq = 2
    while os.path.exists(dst) and os.path.realpath(dst) != os.path.realpath(src):
        dst = os.path.join(dst_dir, f"{stem}-{seq}{ext}")
        seq += 1

    os.rename(src, dst)
    if ext.lower() in TEXT_EXTS:
        _rewrite_title(dst, clean)

    new_file = os.path.relpath(dst, knowledge_dir()).replace(os.sep, "/")
    idx = load_index()
    for it in idx["items"]:
        if it.get("file") == file:
            it["file"] = new_file
            it["name"] = clean
            try:
                it["modified_ts"] = os.path.getmtime(dst)
            except OSError:
                pass
            break
    idx["dir_mtime"] = _dir_mtime()
    save_index(idx)
    return new_file


def _send_to_recycle_bin(path: str) -> None:
    """移入系统回收站；不可用时回退物理删除。"""
    if not os.path.exists(path):
        return
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _SHFILEOPSTRUCTW(ctypes.Structure):
                _fields_ = [
                    ("hwnd", wintypes.HWND),
                    ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_ushort),
                    ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR),
                ]

            FO_DELETE = 3
            FOF_SILENT = 0x0004
            FOF_NOCONFIRMATION = 0x0010
            FOF_ALLOWUNDO = 0x0040

            op = _SHFILEOPSTRUCTW()
            op.wFunc = FO_DELETE
            # pFrom 需以双 NULL 结尾的路径列表
            op.pFrom = os.path.abspath(path) + "\0\0"
            op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT
            ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            if not os.path.exists(path):
                return
        except Exception:
            pass
    try:
        os.remove(path)
    except OSError:
        pass


def delete_knowledge(file: str) -> None:
    """删除知识（移入回收站）并从索引移除该条目。"""
    _send_to_recycle_bin(abs_path(file))
    list_knowledge()  # 确保索引基线最新
    idx = load_index()
    idx["items"] = [it for it in idx["items"] if it.get("file") != file]
    idx["dir_mtime"] = _dir_mtime()
    idx["last_scan"] = datetime.now().timestamp()
    save_index(idx)


def reveal_in_explorer(file: str) -> bool:
    """在资源管理器中定位该文件。

    返回值: True 成功；False 文件不存在或无法定位（此时已降级为打开知识库目录）。
    explorer /select 对不存在路径会静默退到桌面，所以这里前置 exists 检查，
    避免打开用户完全意想不到的目录。
    """
    import subprocess

    kb = knowledge_dir()
    full = abs_path(file) if file else ""

    if os.name == "nt":
        if not full or not os.path.exists(full):
            # 文件不存在 → 打开知识库目录（explorer /select 会默认选中目录）
            _log.warning("reveal_in_explorer: 文件不存在，降级打开目录 %s", full or "(空)")
            subprocess.Popen(["explorer", f"/select,{kb}"])
            return False
        # `/select,` 与路径必须作为两个独立 argv，否则 explorer 会把逗号拼在路径里解析错
        subprocess.Popen(["explorer", "/select,", full])
        return True

    # 非 Windows：没有 /select 语义，直接打开目录
    subprocess.Popen(["xdg-open", kb])
    return True


def open_knowledge(file: str) -> bool:
    """打开知识条目：纯文本用配置的编辑器，其他格式交给系统默认程序。

    返回是否成功调起。
    """
    full = abs_path(file)
    if is_text_file(file):
        from core.note_ops import open_in_editor
        return open_in_editor(full)

    try:
        if os.name == "nt":
            os.startfile(full)  # noqa: S606 - 交给系统默认程序
        else:
            import subprocess
            subprocess.Popen(["xdg-open", full])
        return True
    except OSError as e:
        _log.error("打开知识文件失败: %s (%s)", full, e)
        return False

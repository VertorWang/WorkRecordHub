"""工具箱核心逻辑：文件匹配、代码清理与文件 Hash 计算。"""
import codecs
import fnmatch
import hashlib
import os
import re

MATCH_MODES = ("extension", "wildcard", "regex", "all")

# 清理时视为文本的编码：UTF-8（含 BOM）、UTF-16（含 BOM）、GB18030（兼容 GBK）
_TEXT_ENCODINGS = ("utf-8", "gb18030")


def validate_pattern(mode: str, pattern: str):
    """校验匹配规则，无效时抛出 ValueError / re.error。"""
    if mode not in MATCH_MODES:
        raise ValueError(f"unsupported match mode: {mode}")
    if mode == "all":
        return
    text = (pattern or "").strip()
    if not text:
        raise ValueError("empty pattern")
    if mode == "extension":
        tokens = [t for t in re.split(r"[\s,;]+", text) if t]
        if not tokens:
            raise ValueError("empty pattern")
    elif mode == "wildcard":
        tokens = [t.strip() for t in re.split(r"[,;\n]+", pattern) if t.strip()]
        if not tokens:
            raise ValueError("empty pattern")
    elif mode == "regex":
        re.compile(pattern, re.IGNORECASE)


def _build_matcher(mode: str, pattern: str):
    validate_pattern(mode, pattern)
    if mode == "all":
        return lambda _name: True
    if mode == "extension":
        extensions = []
        for token in re.split(r"[\s,;]+", (pattern or "").strip()):
            if not token:
                continue
            token = token.lower().lstrip("*")
            if token and not token.startswith("."):
                token = "." + token
            if token:
                extensions.append(token)
        suffixes = tuple(extensions)
        return lambda name: name.lower().endswith(suffixes)
    if mode == "wildcard":
        patterns = [
            t.strip().lower() for t in re.split(r"[,;\n]+", pattern or "") if t.strip()
        ]
        return lambda name: any(fnmatch.fnmatch(name.lower(), p) for p in patterns)
    regex = re.compile(pattern, re.IGNORECASE)
    return lambda name: bool(regex.search(name))


def collect_files(root: str, mode: str = "extension", pattern: str = "",
                  recursive: bool = True, excluded=None) -> list:
    """按匹配规则扫描文件夹，返回排序后的文件绝对路径列表。

    excluded 为不参与清理的文件或文件夹绝对路径集合，命中文件夹时跳过整棵子树。
    """
    if not root or not os.path.isdir(root):
        raise ValueError("folder not found")
    matcher = _build_matcher(mode, pattern)
    excluded_keys = {
        os.path.normcase(os.path.abspath(p)) for p in (excluded or ()) if p
    }
    if os.path.normcase(os.path.abspath(root)) in excluded_keys:
        return []
    paths = []
    if recursive:
        for current, dirs, files in os.walk(root):
            dirs.sort()
            dirs[:] = [
                d for d in dirs
                if os.path.normcase(os.path.abspath(os.path.join(current, d)))
                not in excluded_keys
            ]
            for name in sorted(files):
                full = os.path.join(current, name)
                if os.path.normcase(os.path.abspath(full)) in excluded_keys:
                    continue
                if matcher(name):
                    paths.append(full)
    else:
        for name in sorted(os.listdir(root)):
            full = os.path.join(root, name)
            if os.path.normcase(os.path.abspath(full)) in excluded_keys:
                continue
            if os.path.isfile(full) and matcher(name):
                paths.append(full)
    return paths


def _decode_source(data: bytes):
    """识别文本编码并解码，返回 (text, encoding, bom)；无法识别返回 None。"""
    if data.startswith(codecs.BOM_UTF8):
        try:
            return data[len(codecs.BOM_UTF8):].decode("utf-8"), "utf-8", codecs.BOM_UTF8
        except UnicodeDecodeError:
            return None
    for bom, codec in (
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if data.startswith(bom):
            try:
                return data[len(bom):].decode(codec), codec, bom
            except UnicodeDecodeError:
                return None
    for encoding in _TEXT_ENCODINGS:
        try:
            return data.decode(encoding), encoding, b""
        except UnicodeDecodeError:
            continue
    return None


def _split_ending(line: str):
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith("\n"):
        return line[:-1], "\n"
    if line.endswith("\r"):
        return line[:-1], "\r"
    return line, ""


def clean_text(text: str, strip_trailing: bool = True,
               replace_tabs: bool = True, tab_width: int = 4):
    """清理文本内容，返回 (新文本, 清理了行末空白的行数, 替换的 TAB 个数)。"""
    tabs = 0
    if replace_tabs:
        tabs = text.count("\t")
        if tabs:
            text = text.replace("\t", " " * max(1, int(tab_width)))
    trailing = 0
    if strip_trailing:
        lines = []
        for line in text.splitlines(keepends=True):
            body, ending = _split_ending(line)
            stripped = body.rstrip(" \t")
            if stripped != body:
                trailing += 1
                body = stripped
            lines.append(body + ending)
        text = "".join(lines)
    return text, trailing, tabs


def clean_file(path: str, strip_trailing: bool = True,
               replace_tabs: bool = True, tab_width: int = 4,
               write: bool = False) -> dict:
    """清理单个文件；write=False 时仅预览。

    返回字典字段：path、status（changed / unchanged / skipped / error）、
    trailing、tabs、reason、error。
    """
    result = {
        "path": path, "status": "unchanged",
        "trailing": 0, "tabs": 0, "reason": "", "error": "",
    }
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as exc:
        result["status"] = "error"
        result["error"] = str(exc)
        return result
    if b"\x00" in data:
        result["status"] = "skipped"
        result["reason"] = "binary"
        return result
    decoded = _decode_source(data)
    if decoded is None:
        result["status"] = "skipped"
        result["reason"] = "encoding"
        return result
    text, encoding, bom = decoded
    new_text, trailing, tabs = clean_text(
        text, strip_trailing=strip_trailing,
        replace_tabs=replace_tabs, tab_width=tab_width,
    )
    result["trailing"] = trailing
    result["tabs"] = tabs
    if new_text == text:
        return result
    result["status"] = "changed"
    if write:
        try:
            with open(path, "wb") as f:
                f.write(bom + new_text.encode(encoding))
        except (OSError, UnicodeEncodeError) as exc:
            result["status"] = "error"
            result["error"] = str(exc)
    return result


def clean_files(paths: list, strip_trailing: bool = True,
                replace_tabs: bool = True, tab_width: int = 4,
                write: bool = False, progress=None) -> list:
    """批量清理文件；progress(done, total) 可选，用于汇报进度。"""
    results = []
    total = len(paths)
    for index, path in enumerate(paths):
        results.append(clean_file(
            path, strip_trailing=strip_trailing, replace_tabs=replace_tabs,
            tab_width=tab_width, write=write,
        ))
        if progress is not None:
            progress(index + 1, total)
    return results


def hash_file(path: str, algorithm: str, chunk_size: int = 1024 * 1024):
    """流式计算单个文件 Hash，返回 (hex 摘要, 文件字节数)。"""
    digest = hashlib.new(algorithm)
    size = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def hash_files(paths: list, algorithm: str, progress=None) -> list:
    """批量计算文件 Hash；progress(done, total) 可选，用于汇报进度。"""
    hashlib.new(algorithm)  # 提前校验算法名，无效时直接抛错
    results = []
    total = len(paths)
    for index, path in enumerate(paths):
        if progress is not None:
            progress(index, total)
        try:
            digest, size = hash_file(path, algorithm)
            results.append({
                "path": path, "hash": digest, "size": size, "error": "",
            })
        except OSError as exc:
            results.append({
                "path": path, "hash": "", "size": 0, "error": str(exc),
            })
    if progress is not None:
        progress(total, total)
    return results

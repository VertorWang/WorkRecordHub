"""全文检索：在笔记 / 报告 / 合并 / 知识库目录中按关键字搜索。"""
import os

from core.migrate_ops import _collect_dirs

_TEXT_EXTENSIONS = (".md", ".markdown", ".txt")


def search(keyword: str, limit: int = 300) -> list:
    """按关键字搜索所有文本笔记，返回命中行列表。

    Returns:
        [{label, path, rel, line, text}, ...]；命中上限 limit，避免超大结果。
    """
    kw = (keyword or "").strip().lower()
    if not kw:
        return []

    results = []
    for label, root in _collect_dirs():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filenames:
                if not name.lower().endswith(_TEXT_EXTENSIONS):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, root)
                try:
                    with open(path, "r", encoding="utf-8", errors="ignore") as f:
                        for line_no, line in enumerate(f, 1):
                            text = line.strip()
                            if kw in text.lower():
                                results.append({
                                    "label": label,
                                    "path": path,
                                    "rel": rel,
                                    "line": line_no,
                                    "text": text,
                                })
                                if len(results) >= limit:
                                    return results
                except OSError:
                    continue
    return results

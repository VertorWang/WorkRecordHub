"""关于对话框：版本号 + 变更日志 + 作者 + 仓库信息。"""
import json
import os
import sys

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextBrowser, QFileDialog, QMessageBox,
)

from config.i18n import I18n
from config.settings import AppSettings
from ui import icons
from version import get_version, APP_NAME_ZH, APP_NAME


def _resources_dir() -> str:
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(sys._MEIPASS, "resources")
    # about_dialog.py 位于项目根目录，resources/ 与其同级
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "resources")


def _load_changelog() -> list:
    """返回 changelog.json 的 versions 列表。"""
    try:
        path = os.path.join(_resources_dir(), "changelog.json")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("versions", [])
    except (OSError, json.JSONDecodeError):
        return []


# 变更类型标签和颜色（与 git_sync_dialog 保持一致的视觉风格）
_TYPE_META = {
    "feat":  ("新功能", "#569A37"),  # 绿
    "fix":   ("修复",   "#E04545"),  # 红
    "refactor": ("优化", "#2B7CD3"),  # 蓝
    "perf":  ("性能",   "#D29922"),  # 橙
    "doc":   ("文档",   "#797EAD"),  # 紫
    "style": ("样式",   "#8C8C8C"),  # 灰
    "chore": ("杂项",   "#8C8C8C"),  # 灰
}


def _changelog_html(versions: list) -> str:
    """把 versions 数据渲染成 HTML，方便 QTextBrowser 富文本展示。"""
    if not versions:
        return ""
    parts = ['<div style="font-family: Microsoft YaHei, Segoe UI, sans-serif;">']
    for v in versions:
        ver = v.get("version", "")
        date = v.get("date", "")
        title = v.get("title", "")
        changes = v.get("changes", [])

        parts.append(
            f'<h3 style="margin:18px 0 6px 0; padding-bottom:4px;'
            f'border-bottom:1px solid #e0e0e0; color:#2B7CD3;">'
            f'v{ver}'
            f'<span style="font-weight:normal; font-size:12px; color:#888;'
            f' margin-left:10px;">{date}</span>'
            f'</h3>'
        )
        if title:
            parts.append(
                f'<div style="margin:0 0 6px 0; color:#555; font-size:13px;">{title}</div>'
            )
        if changes:
            parts.append('<ul style="margin:4px 0 4px 0; padding-left:20px;">')
            for c in changes:
                t = c.get("type", "")
                text = c.get("text", "")
                label, color = _TYPE_META.get(t, (t or "变更", "#333"))
                parts.append(
                    f'<li style="margin:2px 0; line-height:1.6;">'
                    f'<span style="display:inline-block; padding:0 6px;'
                    f' background:{color}; color:#fff; border-radius:3px;'
                    f' font-size:11px; margin-right:6px;">{label}</span>'
                    f'{text}</li>'
                )
            parts.append('</ul>')
    parts.append('</div>')
    return "\n".join(parts)


class AboutDialog(QDialog):
    """关于对话框。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._s = AppSettings()
        self.setWindowTitle(I18n.tr("about.title"))
        self.resize(560, 560)

        root = QVBoxLayout(self)

        # —— 顶部：图标 + 名称 + 版本 ——
        header = QHBoxLayout()
        header.setSpacing(14)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(icons.app_logo(64).pixmap(64, 64))
        header.addWidget(icon_lbl)

        text_box = QVBoxLayout()
        name_lbl = QLabel(f"<b style='font-size:18px;'>{APP_NAME_ZH}</b>")
        text_box.addWidget(name_lbl)
        ver_lbl = QLabel(
            I18n.tr("about.version_label") + f": v{get_version()}"
        )
        ver_lbl.setStyleSheet("color:#555;")
        text_box.addWidget(ver_lbl)
        author = self._s.get("author", "")
        if author:
            aut_lbl = QLabel(
                I18n.tr("about.author_label") + f": {author}"
            )
            aut_lbl.setStyleSheet("color:#555;")
            text_box.addWidget(aut_lbl)
        repo_path = self._s.get("paths.git_repo", "")
        if repo_path:
            repo_lbl = QLabel(
                I18n.tr("about.repo_label") + f": {repo_path}"
            )
            repo_lbl.setStyleSheet("color:#888; font-size:11px;")
            repo_lbl.setWordWrap(True)
            text_box.addWidget(repo_lbl)
        text_box.addStretch(1)
        header.addLayout(text_box, 1)

        root.addLayout(header)

        # —— 变更日志标题 ——
        cl_title = QLabel(I18n.tr("about.changelog_title"))
        cl_title.setStyleSheet("font-weight:bold; color:#2B7CD3; margin-top:6px;")
        root.addWidget(cl_title)

        # —— 变更日志 ——
        self._browser = QTextBrowser()
        self._browser.setOpenExternalLinks(True)
        html = _changelog_html(_load_changelog())
        if html:
            self._browser.setHtml(html)
        else:
            self._browser.setPlainText(I18n.tr("about.no_changelog"))
        root.addWidget(self._browser, 1)

        # —— 底部按钮 ——
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close_btn = QPushButton(I18n.tr("config.button.cancel"))
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

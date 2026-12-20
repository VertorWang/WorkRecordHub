"""知识管理 UI：新建知识 + 打开/管理知识（合并同一对话框）。"""
from __future__ import annotations

import os
from datetime import date, datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QHeaderView,
)

from config.i18n import I18n
from config.settings import AppSettings
from core import knowledge_ops as kop


# ---------------------------------------------------------------------------
# 新建知识
# ---------------------------------------------------------------------------
class KnowledgeCreateDialog(QDialog):
    """新建知识：名称 → `{名字}-{YYYY-MM-DD}.md`，重名禁止创建。"""

    def __init__(self, parent=None, folder: str = ""):
        super().__init__(parent)
        self.created_path = None
        self._existing_file = None
        self._folder = (folder or "").replace("\\", "/").strip("/")
        self._items = kop.list_knowledge()

        self.setWindowTitle(I18n.tr("knowledge.new.title"))
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText(I18n.tr("knowledge.field.name"))
        form.addRow(I18n.tr("knowledge.field.name"), self.ed_name)
        self.lbl_preview = QLabel("")
        form.addRow(I18n.tr("knowledge.field.preview"), self.lbl_preview)
        layout.addLayout(form)

        self.lbl_warn = QLabel("")
        self.lbl_warn.setStyleSheet("color: #B71C1C;")
        self.lbl_warn.setVisible(False)
        layout.addWidget(self.lbl_warn)

        btns = QDialogButtonBox()
        self.btn_open_existing = btns.addButton(
            I18n.tr("knowledge.button.open_existing"), QDialogButtonBox.ActionRole)
        self.btn_open_existing.setVisible(False)
        self.btn_create = btns.addButton(
            I18n.tr("knowledge.button.create"), QDialogButtonBox.AcceptRole)
        btns.addButton(I18n.tr("config.button.cancel"), QDialogButtonBox.RejectRole)
        layout.addWidget(btns)

        self.btn_create.clicked.connect(self._on_create)
        self.btn_open_existing.clicked.connect(self._on_open_existing)
        btns.rejected.connect(self.reject)
        self.ed_name.textChanged.connect(self._on_text_changed)

        self._on_text_changed()

    def _preview_text(self, clean: str) -> str:
        """预览将创建的文件相对路径（含目标子目录）。"""
        if not clean:
            return ""
        name = kop.build_filename(clean, date.today())
        return f"{self._folder}/{name}" if self._folder else name

    def _on_text_changed(self):
        """实时预览文件名并做查重。"""
        clean = kop.sanitize_name(self.ed_name.text())
        self.lbl_preview.setText(self._preview_text(clean))
        self._existing_file = kop.find_in(self._items, clean) if clean else None
        if self._existing_file:
            self._show_warn(I18n.tr("knowledge.error.duplicate"))
            self.btn_open_existing.setVisible(True)
            self.btn_create.setEnabled(False)
        else:
            self.lbl_warn.setVisible(False)
            self.btn_open_existing.setVisible(False)
            self.btn_create.setEnabled(bool(clean))

    def _show_warn(self, text: str):
        self.lbl_warn.setText(text)
        self.lbl_warn.setVisible(True)

    def _on_create(self):
        if not kop.sanitize_name(self.ed_name.text()):
            self._show_warn(I18n.tr("knowledge.error.name_required"))
            return
        try:
            path = kop.create_knowledge(self.ed_name.text(), folder=self._folder)
        except kop.KnowledgeExistsError as e:
            self._existing_file = e.file
            self._show_warn(I18n.tr("knowledge.error.duplicate"))
            self.btn_open_existing.setVisible(True)
            return
        except Exception as e:  # noqa: BLE001 - 统一兜底提示
            QMessageBox.warning(self, I18n.tr("error.title"), str(e))
            return

        self.created_path = path
        rel = os.path.relpath(path, kop.knowledge_dir()).replace(os.sep, "/")
        if AppSettings().get("editor.auto_open", True):
            if not kop.open_knowledge(rel):
                QMessageBox.warning(self, I18n.tr("error.title"),
                                    I18n.tr("editor.not_configured"))
        self.accept()

    def _on_open_existing(self):
        if self._existing_file:
            if not kop.open_knowledge(self._existing_file):
                QMessageBox.warning(self, I18n.tr("error.title"),
                                    I18n.tr("editor.not_configured"))
            self.reject()


# ---------------------------------------------------------------------------
# 打开 / 管理知识（合并对话框）
# ---------------------------------------------------------------------------
class KnowledgeBrowserDialog(QDialog):
    """浏览知识列表。mode='open'（快捷编辑）| 'manage'（总览维护）。"""

    # 列序与表头映射（index → 字段 key / 默认方向）
    _COLUMN_FIELDS = [
        ("name", False),     # 名称 → 默认升序
        ("type", False),     # 类型 → 默认升序
        ("tags", False),     # 标签 → 默认升序
        ("created", True),   # 创建日期 → 默认降序（最新在前）
        ("modified", True),  # 修改日期 → 默认降序（最近修改在前）
    ]

    # 目录树节点（相对目录 → 节点），每次渲染重建

    def __init__(self, mode: str = "manage", parent=None):
        super().__init__(parent)
        self._mode = mode
        self._items = []
        self._suspend = False
        self._rendered = False   # 首次渲染时全部展开
        self._folder_items = {}

        # 排序状态（表头点击维护）
        self._sort_col = 4       # 默认按修改日期
        self._sort_asc = False   # 默认降序

        self.setWindowTitle(I18n.tr(
            "knowledge.browser.title" if mode == "manage" else "knowledge.browser.title_open"))
        self.setMinimumWidth(880)
        self.setMinimumHeight(480)

        layout = QVBoxLayout(self)

        # 顶部：搜索 / 筛选 / 刷新（排序已移到表头）
        top = QHBoxLayout()
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText(I18n.tr("knowledge.search.placeholder"))
        self.ed_search.textChanged.connect(self._render)
        top.addWidget(self.ed_search, 1)

        self.chk_fav = QCheckBox(I18n.tr("knowledge.filter.favorites_only"))
        self.chk_fav.stateChanged.connect(self._render)
        top.addWidget(self.chk_fav)

        self.cmb_folder = QComboBox()
        self.cmb_folder.setMinimumWidth(150)
        self.cmb_folder.currentIndexChanged.connect(self._render)
        top.addWidget(self.cmb_folder)

        self.cmb_tag = QComboBox()
        self.cmb_tag.currentIndexChanged.connect(self._render)
        top.addWidget(self.cmb_tag)

        self.btn_refresh = QPushButton(I18n.tr("knowledge.btn.refresh"))
        self.btn_refresh.clicked.connect(lambda: self._load(force_scan=True))
        top.addWidget(self.btn_refresh)
        layout.addLayout(top)

        # 列表（树形：目录嵌套，文件为叶子节点）
        self.table = QTreeWidget()
        self.table.setColumnCount(5)
        self.table.setHeaderLabels([
            I18n.tr("knowledge.col.name"),
            I18n.tr("knowledge.col.type"),
            I18n.tr("knowledge.col.tags"),
            I18n.tr("knowledge.col.created"),
            I18n.tr("knowledge.col.modified"),
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setRootIsDecorated(True)
        self.table.setIndentation(16)
        self.table.setUniformRowHeights(True)
        header = self.table.header()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(self._sort_col,
                                Qt.AscendingOrder if self._sort_asc else Qt.DescendingOrder)
        header.sectionClicked.connect(self._on_header_clicked)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(1, 90)
        self.table.setColumnWidth(3, 110)
        self.table.setColumnWidth(4, 150)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_context_menu)
        self.table.itemDoubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self.table)

        # 底部按钮
        btns = QHBoxLayout()
        self.btn_new = QPushButton(I18n.tr("knowledge.btn.new"))
        self.btn_edit = QPushButton(I18n.tr("knowledge.btn.edit"))
        self.btn_pin = QPushButton(I18n.tr("knowledge.btn.pin"))
        self.btn_fav = QPushButton(I18n.tr("knowledge.btn.favorite"))
        self.btn_tags = QPushButton(I18n.tr("knowledge.btn.tags"))
        self.btn_rename = QPushButton(I18n.tr("knowledge.btn.rename"))
        self.btn_delete = QPushButton(I18n.tr("knowledge.btn.delete"))
        self.btn_reveal = QPushButton(I18n.tr("knowledge.btn.reveal"))
        for b in (self.btn_new, self.btn_edit, self.btn_pin, self.btn_fav,
                  self.btn_tags, self.btn_rename, self.btn_delete, self.btn_reveal):
            btns.addWidget(b)
        btns.addStretch()
        close_btn = QPushButton(I18n.tr("config.button.cancel"))
        close_btn.clicked.connect(self.accept)
        btns.addWidget(close_btn)
        layout.addLayout(btns)

        if mode == "open":
            # 快捷编辑模式不做文件级维护操作
            for b in (self.btn_tags, self.btn_rename, self.btn_delete, self.btn_reveal):
                b.setVisible(False)

        self.btn_new.clicked.connect(self._on_new)
        self.btn_edit.clicked.connect(self._open_selected)
        self.btn_pin.clicked.connect(self._on_toggle_pin)
        self.btn_fav.clicked.connect(self._on_toggle_fav)
        self.btn_tags.clicked.connect(self._on_edit_tags)
        self.btn_rename.clicked.connect(self._on_rename)
        self.btn_delete.clicked.connect(self._on_delete)
        self.btn_reveal.clicked.connect(self._on_reveal)

        self._load()

    # ------------------------------------------------------------------
    # 加载 / 渲染
    # ------------------------------------------------------------------
    def _load(self, force_scan: bool = False):
        self._items = kop.list_knowledge(force_scan=force_scan)
        self._refresh_filters()
        self._render()

    def _refresh_filters(self):
        """刷新目录 / 标签下拉（保留当前选择）。"""
        prev_folder = self.cmb_folder.currentData()
        prev_tag = self.cmb_tag.currentData()
        self._suspend = True
        self.cmb_folder.clear()
        self.cmb_folder.addItem(I18n.tr("knowledge.filter.all_folders"), None)
        self.cmb_folder.addItem(I18n.tr("knowledge.filter.root_folder"), "")
        for folder in kop.all_folders(self._items):
            self.cmb_folder.addItem(folder, folder)
        self.cmb_tag.clear()
        self.cmb_tag.addItem(I18n.tr("knowledge.filter.all_tags"), None)
        for t in kop.all_tags(self._items):
            self.cmb_tag.addItem(t, t)
        self._suspend = False

        if prev_folder is not None:
            idx = self.cmb_folder.findData(prev_folder)
            self.cmb_folder.setCurrentIndex(idx if idx >= 0 else 0)
        if prev_tag is not None:
            idx = self.cmb_tag.findData(prev_tag)
            self.cmb_tag.setCurrentIndex(idx if idx >= 0 else 0)

    def _render(self):
        """按搜索/筛选/排序重建目录树。置顶项单独成组，目录按层级嵌套。"""
        if self._suspend:
            return
        query = self.ed_search.text().strip().casefold()
        fav_only = self.chk_fav.isChecked()
        tag = self.cmb_tag.currentData()
        folder = self.cmb_folder.currentData()

        rows = []
        for it in self._items:
            it_folder = kop.folder_of(it.get("file"))
            if query and query not in (it.get("name") or "").casefold() \
                    and query not in it_folder.casefold():
                continue
            if fav_only and not it.get("favorite"):
                continue
            if tag and tag not in (it.get("tags") or []):
                continue
            if folder is not None:
                # 根目录只匹配根下文件；具体目录包含其各级子目录
                if folder == "":
                    if it_folder:
                        continue
                elif it_folder != folder and not it_folder.startswith(folder + "/"):
                    continue
            rows.append(it)

        field = self._COLUMN_FIELDS[self._sort_col][0]
        asc = self._sort_asc

        def sort_key(it):
            if field == "name":
                # 去掉 📌 / ⭐ 前缀，避免 emoji 参与排序
                return (it.get("name") or "").casefold()
            if field == "type":
                return kop.file_ext(it.get("file"))
            if field == "tags":
                return " ".join(it.get("tags") or []).casefold()
            if field == "created":
                return it.get("created") or ""
            return float(it.get("modified_ts") or 0.0)

        pinned = sorted([it for it in rows if it.get("pinned")],
                        key=sort_key, reverse=not asc)
        files = sorted([it for it in rows if not it.get("pinned")],
                       key=sort_key, reverse=not asc)

        # 过滤条件下自动展开，便于看到命中项
        auto_expand = (not self._rendered or bool(query) or fav_only
                       or tag is not None or folder is not None)
        expanded = {p for p, node in self._folder_items.items() if node.isExpanded()}

        # 各目录下的条目数（用于目录节点展示）
        counts = {}
        for it in files:
            d = kop.folder_of(it.get("file"))
            while d:
                counts[d] = counts.get(d, 0) + 1
                d = d.rsplit("/", 1)[0] if "/" in d else ""

        self._folder_items = {}
        self.table.clear()

        if pinned:
            group = QTreeWidgetItem(self.table)
            group.setText(0, "📌 " + I18n.tr("knowledge.filter.pinned_group"))
            group.setText(1, I18n.tr("knowledge.folder.items", count=len(pinned)))
            for it in pinned:
                self._add_file_item(group, it, show_pin=False)
            group.setExpanded(True)

        # 先按层级、再按名称建立目录节点，保证父目录先于子目录
        depths = sorted({p.count("/") for p in counts})
        for depth in depths:
            level = [p for p in counts if p.count("/") == depth]
            level.sort(key=lambda p: p.rsplit("/", 1)[-1].casefold(),
                       reverse=(field == "name" and not asc))
            for path in level:
                self._folder_node(path, counts)

        for it in files:
            self._add_file_item(self._folder_node(kop.folder_of(it.get("file")), counts), it)

        for path, node in self._folder_items.items():
            node.setExpanded(auto_expand or path in expanded)
        self._rendered = True

    def _folder_node(self, rel_dir: str, counts: dict):
        """按层级创建（或复用）目录节点，返回父节点；根目录返回不可见根。"""
        if not rel_dir:
            return self.table.invisibleRootItem()
        if rel_dir in self._folder_items:
            return self._folder_items[rel_dir]
        parent_dir = rel_dir.rsplit("/", 1)[0] if "/" in rel_dir else ""
        parent = self._folder_node(parent_dir, counts)
        node = QTreeWidgetItem(parent)
        node.setText(0, "📁 " + rel_dir.rsplit("/", 1)[-1])
        node.setText(1, I18n.tr("knowledge.folder.items", count=counts.get(rel_dir, 0)))
        node.setToolTip(0, rel_dir)
        self._folder_items[rel_dir] = node
        return node

    def _add_file_item(self, parent, it: dict, show_pin: bool = True):
        """在目录节点下追加文件条目。"""
        prefix = ("📌 " if show_pin and it.get("pinned") else "") + \
                 ("⭐ " if it.get("favorite") else "")
        item = QTreeWidgetItem(parent)
        item.setText(0, prefix + (it.get("name") or ""))
        item.setData(0, Qt.UserRole, it.get("file"))
        item.setToolTip(0, it.get("file") or "")
        item.setText(1, kop.file_ext(it.get("file")).lstrip(".").upper() or "—")
        item.setText(2, " ".join(f"#{t}" for t in (it.get("tags") or [])))
        item.setText(3, it.get("created") or "")
        item.setText(4, self._fmt_ts(it.get("modified_ts")))
        return item

    def _on_header_clicked(self, col: int):
        """表头点击排序：同列切换升/降，换列则用该列默认方向。"""
        if col < 0 or col >= len(self._COLUMN_FIELDS):
            return
        if col == self._sort_col:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_col = col
            self._sort_asc = self._COLUMN_FIELDS[col][1]
        self.table.header().setSortIndicator(
            self._sort_col,
            Qt.AscendingOrder if self._sort_asc else Qt.DescendingOrder)
        self._render()

    @staticmethod
    def _fmt_ts(ts):
        try:
            return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError, OSError):
            return ""

    # ------------------------------------------------------------------
    # 选中项
    # ------------------------------------------------------------------
    def _current_file(self):
        item = self.table.currentItem()
        if item is None:
            return None
        return item.data(0, Qt.UserRole) or None

    def _current_entry(self):
        file = self._current_file()
        if not file:
            return None
        for it in self._items:
            if it.get("file") == file:
                return it
        return None

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def _open_selected(self):
        file = self._current_file()
        if file and not kop.open_knowledge(file):
            QMessageBox.warning(self, I18n.tr("error.title"),
                                I18n.tr("editor.not_configured"))

    def _on_new(self):
        folder = self.cmb_folder.currentData()
        dlg = KnowledgeCreateDialog(self, folder=folder or "")
        if dlg.exec() == QDialog.Accepted:
            self._load()

    def _on_toggle_pin(self):
        it = self._current_entry()
        if it:
            kop.update_meta(it["file"], pinned=not it.get("pinned"))
            self._load()

    def _on_toggle_fav(self):
        it = self._current_entry()
        if it:
            kop.update_meta(it["file"], favorite=not it.get("favorite"))
            self._load()

    def _on_edit_tags(self):
        it = self._current_entry()
        if not it:
            return
        current = ", ".join(it.get("tags") or [])
        text, ok = QInputDialog.getText(
            self, I18n.tr("knowledge.tags.title"),
            I18n.tr("knowledge.tags.prompt"), text=current)
        if not ok:
            return
        tags = [t.strip() for t in text.replace("，", ",").split(",") if t.strip()]
        kop.update_meta(it["file"], tags=tags)
        self._load()

    def _on_rename(self):
        it = self._current_entry()
        if not it:
            return
        new_name, ok = QInputDialog.getText(
            self, I18n.tr("knowledge.rename.title"),
            I18n.tr("knowledge.field.name"), text=it.get("name") or "")
        if not ok or not new_name.strip():
            return
        try:
            kop.rename_knowledge(it["file"], new_name)
        except kop.KnowledgeExistsError:
            QMessageBox.warning(self, I18n.tr("error.title"),
                               I18n.tr("knowledge.error.duplicate"))
            return
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, I18n.tr("error.title"), str(e))
            return
        self._load()

    def _on_delete(self):
        it = self._current_entry()
        if not it:
            return
        reply = QMessageBox.question(
            self, I18n.tr("knowledge.delete.title"), I18n.tr("knowledge.delete.confirm"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        kop.delete_knowledge(it["file"])
        self._load()

    def _on_reveal(self):
        file = self._current_file()
        if not file:
            QMessageBox.information(self, I18n.tr("app.title"),
                                    I18n.tr("knowledge.reveal.no_selection"))
            return
        ok = kop.reveal_in_explorer(file)
        if not ok:
            QMessageBox.warning(self, I18n.tr("error.title"),
                                I18n.tr("knowledge.reveal.missing"))
            # 刷新列表，把索引中这条悬挂条目剔除（磁盘侧最新事实）
            self._load(force_scan=True)

    def _on_item_double_clicked(self, item, _col):
        """双击文件打开；目录的展开/收起由 QTreeWidget 默认行为处理。"""
        if item is not None and item.data(0, Qt.UserRole):
            self._open_selected()

    def _on_context_menu(self, pos):
        item = self.table.itemAt(pos)
        if item is None or not item.data(0, Qt.UserRole):
            return
        self.table.setCurrentItem(item)

        menu = QMenu(self)
        act_open = menu.addAction(f"📄 {I18n.tr('knowledge.btn.edit')}")
        act_pin = menu.addAction(f"📌 {I18n.tr('knowledge.btn.pin')}")
        act_fav = menu.addAction(f"⭐ {I18n.tr('knowledge.btn.favorite')}")
        if self._mode == "manage":
            menu.addSeparator()
            act_tags = menu.addAction(f"🏷 {I18n.tr('knowledge.btn.tags')}")
            act_rename = menu.addAction(f"✏️ {I18n.tr('knowledge.btn.rename')}")
            act_delete = menu.addAction(f"🗑 {I18n.tr('knowledge.btn.delete')}")
            act_reveal = menu.addAction(f"📁 {I18n.tr('knowledge.btn.reveal')}")

        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is act_open:
            self._open_selected()
        elif chosen is act_pin:
            self._on_toggle_pin()
        elif chosen is act_fav:
            self._on_toggle_fav()
        elif self._mode == "manage":
            if chosen is act_tags:
                self._on_edit_tags()
            elif chosen is act_rename:
                self._on_rename()
            elif chosen is act_delete:
                self._on_delete()
            elif chosen is act_reveal:
                self._on_reveal()


# ---------------------------------------------------------------------------
# 便捷入口（供 tray.py 调用）
# ---------------------------------------------------------------------------
def open_create_knowledge(parent=None):
    """打开新建知识对话框；创建成功返回文件绝对路径，否则 None。"""
    dlg = KnowledgeCreateDialog(parent)
    if dlg.exec() == QDialog.Accepted:
        return dlg.created_path
    return None


def open_knowledge_browser(mode: str = "manage", parent=None):
    """打开知识浏览/管理对话框。"""
    dlg = KnowledgeBrowserDialog(mode=mode, parent=parent)
    dlg.exec()

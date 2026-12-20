"""知识库页：按笔记类型查看最近更新，并快速新建。"""
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from core import knowledge_ops, note_ops
from services.task_service import TaskService
from ui.components import (
    Card, ClickableFrame, ElidedLabel, PageHeader, show_toast,
)

_GROUPS = [
    ("daily", "note.kind.daily"),
    ("weekly", "note.kind.weekly"),
    ("meeting", "note.kind.meeting"),
    ("bug", "note.kind.bug"),
    ("project", "note.kind.project"),
]
_RECENT_LIMIT = 5
_KNOWLEDGE_LIMIT = 6


class KnowledgePage(QScrollArea):
    """知识库首页：五个笔记分组 + 最近条目。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PageScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._service = TaskService.instance()
        self.setWidget(self._build_content())
        self._service.changed.connect(self.refresh)

    def refresh(self):
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        self.setWidget(self._build_content())

    def apply_theme(self):
        self.refresh()

    # ------------------------------------------------------------------
    # 布局
    # ------------------------------------------------------------------
    def _build_content(self) -> QWidget:
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(20)

        header = PageHeader(I18n.tr("knowledge.page.title"),
                            I18n.tr("knowledge.page.subtitle"))
        manage_btn = QPushButton(I18n.tr("knowledge.page.manage"))
        manage_btn.setProperty("role", "ghost")
        manage_btn.clicked.connect(self._manage)
        new_btn = QPushButton(I18n.tr("knowledge.page.new"))
        new_btn.setProperty("role", "primary")
        new_btn.clicked.connect(self._create_knowledge)
        header.add_action(manage_btn)
        header.add_action(new_btn)
        root.addWidget(header)
        root.addWidget(self._knowledge_card())

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(16)
        for index, (kind, label_key) in enumerate(_GROUPS):
            grid.addWidget(self._group_card(kind, label_key), index // 2, index % 2)
        root.addLayout(grid)
        root.addStretch()
        return content

    def _knowledge_card(self) -> Card:
        """知识库目录中的最近条目（含「新建知识」创建的内容）。"""
        card = Card(I18n.tr("knowledge.page.recent"))

        items = sorted(
            knowledge_ops.list_knowledge(),
            key=lambda item: float(item.get("modified_ts") or 0.0),
            reverse=True,
        )[: _KNOWLEDGE_LIMIT]
        if not items:
            hint = QLabel(I18n.tr("knowledge.page.empty"))
            hint.setObjectName("Muted")
            card.body.addWidget(hint)
            return card
        for item in items:
            card.body.addWidget(self._knowledge_row(item))
        return card

    def _knowledge_row(self, item: dict) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        name = ElidedLabel(item.get("name") or item.get("file") or "")
        name.setObjectName("TaskName")
        name.setToolTip(item.get("file", ""))
        layout.addWidget(name, 1)

        folder = knowledge_ops.folder_of(item.get("file"))
        if folder:
            folder_label = QLabel(folder)
            folder_label.setObjectName("Muted")
            layout.addWidget(folder_label)

        modified = datetime.fromtimestamp(float(item.get("modified_ts") or 0))
        stamp = QLabel(modified.strftime("%m-%d %H:%M"))
        stamp.setObjectName("Muted")
        layout.addWidget(stamp)

        file = item.get("file", "")
        row.clicked.connect(lambda f=file: self._open_knowledge(f))
        return row

    def _group_card(self, kind: str, label_key: str) -> Card:
        card = Card(I18n.tr(label_key))
        new_btn = QPushButton(I18n.tr("knowledge.page.new_item"))
        new_btn.setProperty("role", "ghost")
        new_btn.clicked.connect(lambda _c=False, k=kind: self._create_note(k))
        card.add_header_action(new_btn)

        notes = self._service.recent_notes(kind, _RECENT_LIMIT)
        if not notes:
            hint = QLabel(I18n.tr("knowledge.page.empty"))
            hint.setObjectName("Muted")
            card.body.addWidget(hint)
            return card

        for note in notes:
            card.body.addWidget(self._note_row(note))
        return card

    def _note_row(self, note: dict) -> ClickableFrame:
        row = ClickableFrame()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        title = ElidedLabel(note.get("title") or "")
        title.setObjectName("TaskName")
        title.setToolTip(note.get("path", ""))
        layout.addWidget(title, 1)

        modified = datetime.fromtimestamp(note.get("mtime_ns", 0) / 1e9)
        stamp = QLabel(modified.strftime("%m-%d %H:%M"))
        stamp.setObjectName("Muted")
        layout.addWidget(stamp)

        path = note.get("path", "")
        row.clicked.connect(lambda p=path: self._open_note(p))
        return row

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def _create_note(self, kind: str):
        try:
            if kind == "weekly":
                # 周报必须走汇总流程，否则会生成没有 AUTO 区的空周报
                from core.weekly_ops import create_or_update_weekly
                from ui.dialogs.weekly_dialogs import pick_week
                target = pick_week(ok_text_key="weekly.pick.ok_create", parent=self.window())
                if target is None:
                    return
                path = create_or_update_weekly(target)
            else:
                path = note_ops.create_note(kind)
        except Exception as exc:
            QMessageBox.warning(self, I18n.tr("error.title"), str(exc))
            return
        if not note_ops.open_in_editor(path):
            show_toast(self, I18n.tr("today.error.no_editor"), "danger")
        self._service.reload()

    def _create_knowledge(self):
        from ui.dialogs.knowledge_dialogs import open_create_knowledge
        path = open_create_knowledge(self.window())
        if path:
            self._service.reload()

    def _open_note(self, path: str):
        if note_ops.open_in_editor(path):
            return
        QMessageBox.warning(self, I18n.tr("error.title"),
                            I18n.tr("today.error.no_editor"))

    def _open_knowledge(self, file: str):
        if knowledge_ops.open_knowledge(file):
            return
        QMessageBox.warning(self, I18n.tr("error.title"),
                            I18n.tr("today.error.no_editor"))

    def _manage(self):
        from ui.dialogs.knowledge_dialogs import open_knowledge_browser
        open_knowledge_browser(mode="manage", parent=self.window())
        self._service.reload()

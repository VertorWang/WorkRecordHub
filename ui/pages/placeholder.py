"""占位页：功能尚未迁移的导航项，给出明确预期与现有入口。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from config.i18n import I18n
from ui import icons, theme
from ui.components import Pill


class PlaceholderPage(QWidget):
    def __init__(self, icon_name: str, title_key: str, desc_key: str,
                 tag_key: str = "ui.common.coming_soon",
                 action_key: str = None, action=None, parent=None):
        super().__init__(parent)
        self._icon_name = icon_name

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 32, 32, 32)
        root.setSpacing(12)
        root.addStretch()

        self._icon = QLabel()
        self._icon.setAlignment(Qt.AlignCenter)
        root.addWidget(self._icon, 0, Qt.AlignCenter)

        title = QLabel(I18n.tr(title_key))
        title.setObjectName("PlaceholderTitle")
        title.setAlignment(Qt.AlignCenter)
        root.addWidget(title)

        desc = QLabel(I18n.tr(desc_key))
        desc.setObjectName("Muted")
        desc.setAlignment(Qt.AlignCenter)
        desc.setWordWrap(True)
        desc.setMaximumWidth(460)
        root.addWidget(desc, 0, Qt.AlignCenter)

        tag_row = QHBoxLayout()
        tag_row.addStretch()
        tag_row.addWidget(Pill(I18n.tr(tag_key), "brand"))
        tag_row.addStretch()
        root.addLayout(tag_row)

        if action_key and action:
            button_row = QHBoxLayout()
            button_row.addStretch()
            button = QPushButton(I18n.tr(action_key))
            button.setProperty("role", "primary")
            button.clicked.connect(action)
            button_row.addWidget(button)
            button_row.addStretch()
            root.addLayout(button_row)

        root.addStretch()
        self.apply_theme()

    def apply_theme(self):
        self._icon.setPixmap(
            icons.icon(self._icon_name, theme.color("text_muted"), 52).pixmap(52, 52)
        )

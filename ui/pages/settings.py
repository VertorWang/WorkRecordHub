"""设置页：外观切换 + 复用原有 5 组配置项。"""
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from config.settings import AppSettings
from ui.dialogs.settings_panel import SettingsPanel
from services.task_service import TaskService
from ui import theme
from ui.components import Card, PageHeader, show_toast


class SettingsPage(QScrollArea):
    language_changed = Signal()
    saved = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PageScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._s = AppSettings()
        self.setWidget(self._build_content())

    def _build_content(self) -> QWidget:
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(20)

        root.addWidget(PageHeader(
            I18n.tr("settings.title"), I18n.tr("settings.subtitle")
        ))

        # 外观
        appearance = Card(I18n.tr("settings.appearance.title"))
        row = QHBoxLayout()
        row.setSpacing(12)
        desc = QLabel(I18n.tr("settings.appearance.desc"))
        desc.setObjectName("Muted")
        row.addWidget(desc)
        row.addStretch()

        self._btn_light = QPushButton(I18n.tr("settings.appearance.light"))
        self._btn_light.setProperty("role", "segment")
        self._btn_light.setCheckable(True)
        self._btn_dark = QPushButton(I18n.tr("settings.appearance.dark"))
        self._btn_dark.setProperty("role", "segment")
        self._btn_dark.setCheckable(True)
        group = QButtonGroup(self)
        group.setExclusive(True)
        group.addButton(self._btn_light)
        group.addButton(self._btn_dark)
        self._btn_light.clicked.connect(lambda: self._set_theme("light"))
        self._btn_dark.clicked.connect(lambda: self._set_theme("dark"))
        row.addWidget(self._btn_light)
        row.addWidget(self._btn_dark)
        appearance.body.addLayout(row)
        root.addWidget(appearance)

        # 行为
        behavior = Card(I18n.tr("settings.behavior.title"))
        for key, text_key, default in (
            ("ui.open_on_start", "settings.behavior.open_on_start", False),
            ("ui.close_to_tray", "settings.behavior.close_to_tray", True),
            ("index.enabled", "settings.behavior.index", True),
        ):
            checkbox = QCheckBox(I18n.tr(text_key))
            checkbox.setChecked(bool(self._s.get(key, default)))
            checkbox.toggled.connect(lambda checked, k=key: self._save_flag(k, checked))
            behavior.body.addWidget(checkbox)
            if key == "index.enabled":
                self._chk_index = checkbox

        rebuild_row = QHBoxLayout()
        rebuild_row.setSpacing(8)
        rebuild = QPushButton(I18n.tr("settings.behavior.rebuild"))
        rebuild.setEnabled(self._chk_index.isChecked())
        rebuild.clicked.connect(self._rebuild_index)
        self._chk_index.toggled.connect(rebuild.setEnabled)
        rebuild_row.addWidget(rebuild)
        rebuild_row.addStretch()
        behavior.body.addLayout(rebuild_row)

        shortcuts = QLabel(I18n.tr("settings.behavior.shortcuts"))
        shortcuts.setObjectName("Muted")
        shortcuts.setWordWrap(True)
        behavior.body.addWidget(shortcuts)
        root.addWidget(behavior)

        # 原有配置项
        self._panel = SettingsPanel()
        self._panel.setMinimumHeight(420)
        root.addWidget(self._panel, 1)

        footer = QHBoxLayout()
        self._save_status = QLabel()
        self._save_status.setObjectName("SaveStatus")
        self._save_status.setVisible(False)
        footer.addWidget(self._save_status)
        footer.addStretch()
        self._save_btn = QPushButton(I18n.tr("config.button.save"))
        self._save_btn.setProperty("role", "primary")
        self._save_btn.clicked.connect(self._on_save)
        footer.addWidget(self._save_btn)
        root.addLayout(footer)

        self._save_feedback_timer = QTimer(self)
        self._save_feedback_timer.setSingleShot(True)
        self._save_feedback_timer.timeout.connect(self._reset_save_button)

        self.apply_theme()
        return content

    def apply_theme(self):
        dark = theme.is_dark()
        self._btn_dark.setChecked(dark)
        self._btn_light.setChecked(not dark)

    def _set_theme(self, mode: str):
        if theme.mode() == mode:
            return
        theme.apply_theme(QApplication.instance(), mode, persist=True)

    def _set_save_status(self, text: str, tone: str):
        self._save_status.setText(text)
        if self._save_status.property("tone") != tone:
            self._save_status.setProperty("tone", tone)
            self._save_status.style().unpolish(self._save_status)
            self._save_status.style().polish(self._save_status)
        self._save_status.setVisible(True)

    def _reset_save_button(self):
        self._save_btn.setText(I18n.tr("config.button.save"))

    def _on_save(self):
        self._save_feedback_timer.stop()
        old_lang = I18n.current_lang()
        if not self._panel.save():
            self._set_save_status(I18n.tr("settings.save_failed"), "danger")
            self._save_btn.setText(I18n.tr("settings.save_failed_short"))
            self._save_feedback_timer.start(4000)
            show_toast(self, I18n.tr("settings.save_failed"), "danger")
            return
        TaskService.instance().reload()
        new_lang = self._s.get("language", old_lang)
        if new_lang != old_lang:
            I18n.reload()
            self.language_changed.emit()
        self.saved.emit()
        saved_at = datetime.now().strftime("%H:%M:%S")
        self._set_save_status(I18n.tr("settings.saved_at", time=saved_at), "success")
        self._save_btn.setText(I18n.tr("settings.saved_short"))
        self._save_feedback_timer.start(4000)

    def _save_flag(self, key: str, value: bool):
        self._s.set(key, value)
        self._s.save()

    def _rebuild_index(self):
        from data.index_db import IndexDB
        db = IndexDB()
        db.invalidate()
        if db.ensure_fresh():
            TaskService.instance().reload()
            show_toast(self, I18n.tr("settings.behavior.rebuilt"))
        else:
            show_toast(self, I18n.tr("settings.behavior.rebuild_failed"), "danger")

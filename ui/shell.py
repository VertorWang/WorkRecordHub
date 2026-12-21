"""主窗口：左侧导航 + 页面栈，页面按需加载。"""
from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QPlainTextEdit, QPushButton, QStackedWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from config.settings import AppSettings
from ui import icons, theme
from version import get_version

_NAV = [
    ("today", "today", "ui.nav.today"),
    ("tasks", "tasks", "ui.nav.tasks"),
    ("reminders", "bell", "ui.nav.reminders"),
    ("calendar", "calendar", "ui.nav.calendar"),
    ("knowledge", "book", "ui.nav.knowledge"),
    ("search", "search", "ui.nav.search"),
    ("stats", "stats", "ui.nav.stats"),
    ("publish", "publish", "ui.nav.publish"),
    ("toolbox", "toolbox", "ui.nav.toolbox"),
]

_LABEL_KEYS = {key: label_key for key, _icon, label_key in _NAV}
_LABEL_KEYS["settings"] = "ui.nav.settings"


class MainWindow(QMainWindow):
    """应用主窗口。

    关闭时隐藏到托盘而不是退出；窗口几何信息保存在 config.json。
    """

    settings_saved = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._s = AppSettings()
        self._pages = {}
        self._nav_buttons = {}
        self._icon_names = {}
        self._current_key = "today"

        self.setWindowTitle(I18n.tr("app.title"))
        self.setMinimumSize(980, 620)
        self.setWindowIcon(icons.app_logo(32))

        self._build_ui()
        self._restore_geometry()
        theme.on_theme_changed(self._on_theme_changed)
        self.navigate("today")

        # 应用内快捷键：Ctrl+N 新建任务，Ctrl+Shift+N 快速添加
        self._new_shortcut = QShortcut(QKeySequence("Ctrl+N"), self)
        self._new_shortcut.setContext(Qt.WindowShortcut)
        self._new_shortcut.activated.connect(self._new_task)
        self._quick_shortcut = QShortcut(QKeySequence("Ctrl+Shift+N"), self)
        self._quick_shortcut.setContext(Qt.WindowShortcut)
        self._quick_shortcut.activated.connect(self._quick_add)

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    def _build_ui(self):
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(212)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 18, 14, 16)
        side.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self._logo = QLabel()
        self._logo.setPixmap(icons.app_logo(28).pixmap(28, 28))
        brand_row.addWidget(self._logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        app_name = QLabel(I18n.tr("app.title"))
        app_name.setObjectName("BrandName")
        version = QLabel(f"v{get_version()}")
        version.setObjectName("BrandVersion")
        brand_text.addWidget(app_name)
        brand_text.addWidget(version)
        brand_row.addLayout(brand_text)
        brand_row.addStretch()
        side.addLayout(brand_row)
        side.addSpacing(14)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for key, icon_name, label_key in _NAV:
            button = self._make_nav_button(key, icon_name, label_key)
            self._group.addButton(button)
            side.addWidget(button)

        side.addStretch()

        self._theme_btn = QPushButton()
        self._theme_btn.setProperty("role", "ghost")
        self._theme_btn.setCursor(Qt.PointingHandCursor)
        self._theme_btn.setIconSize(QSize(16, 16))
        self._theme_btn.clicked.connect(self._toggle_theme)
        side.addWidget(self._theme_btn)

        settings_btn = self._make_nav_button("settings", "settings", "ui.nav.settings")
        self._group.addButton(settings_btn)
        side.addWidget(settings_btn)

        self._stack = QStackedWidget()
        root.addWidget(sidebar)
        root.addWidget(self._stack, 1)
        self.setCentralWidget(central)

    def _make_nav_button(self, key: str, icon_name: str, label_key: str) -> QPushButton:
        button = QPushButton(I18n.tr(label_key))
        button.setProperty("role", "nav")
        button.setCheckable(True)
        button.setCursor(Qt.PointingHandCursor)
        button.setIconSize(QSize(18, 18))
        button.clicked.connect(lambda _checked=False, k=key: self.navigate(k))
        self._nav_buttons[key] = button
        self._icon_names[key] = icon_name
        return button

    # ------------------------------------------------------------------
    # 页面
    # ------------------------------------------------------------------
    def navigate(self, key: str):
        if key not in _LABEL_KEYS:
            key = "today"
        page = self._ensure_page(key)
        if page is None:
            return
        self._stack.setCurrentWidget(page)
        self._current_key = key
        if key in self._nav_buttons:
            self._nav_buttons[key].setChecked(True)
        self._refresh_nav_icons()
        self.setWindowTitle(f"{I18n.tr('app.title')} · {I18n.tr(_LABEL_KEYS[key])}")

    def _ensure_page(self, key: str):
        if key in self._pages:
            return self._pages[key]
        page = self._create_page(key)
        if page is None:
            return None
        self._pages[key] = page
        self._stack.addWidget(page)
        return page

    def page(self, key: str):
        """取页面实例（不存在则创建），供跨页面跳转使用。"""
        if key not in _LABEL_KEYS:
            return None
        return self._ensure_page(key)

    def _create_page(self, key: str):
        if key == "today":
            from ui.pages.today import TodayPage
            return TodayPage()
        if key == "settings":
            from ui.pages.settings import SettingsPage
            page = SettingsPage()
            page.language_changed.connect(self._on_language_changed)
            page.saved.connect(self.settings_saved)
            return page
        if key == "tasks":
            from ui.pages.tasks import TasksPage
            return TasksPage()
        if key == "reminders":
            from ui.pages.reminders import RemindersPage
            return RemindersPage()
        if key == "knowledge":
            from ui.pages.knowledge import KnowledgePage
            return KnowledgePage()
        if key == "search":
            from ui.pages.search import SearchPage
            return SearchPage()
        if key == "stats":
            from ui.pages.stats import StatsPage
            return StatsPage()
        if key == "calendar":
            from ui.pages.calendar import CalendarPage
            return CalendarPage()
        if key == "publish":
            from ui.pages.publish import PublishPage
            return PublishPage()
        if key == "toolbox":
            from ui.pages.toolbox import ToolboxPage
            return ToolboxPage()
        from ui.pages.placeholder import PlaceholderPage
        return None

    # ------------------------------------------------------------------
    # 现有功能入口
    # ------------------------------------------------------------------
    @staticmethod
    def _text_input_focused() -> bool:
        focus = QApplication.focusWidget()
        return isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

    def _new_task(self):
        """Ctrl+N：使用与托盘共用的完整新建任务窗口。"""
        if self._text_input_focused():
            return
        from ui.dialogs.task_dialogs import open_add_task
        if not open_add_task(self):
            return
        tray = getattr(QApplication.instance(), "_tray", None)
        if tray is not None:
            tray._refresh_tooltip()

    def _quick_add(self):
        """Ctrl+Shift+N：快速添加任务，页面通过服务事件自动刷新。"""
        if self._text_input_focused():
            return
        from ui.quick_add import run_quick_add
        if not run_quick_add(self):
            return
        tray = getattr(QApplication.instance(), "_tray", None)
        if tray is not None:
            tray._refresh_tooltip()

    # ------------------------------------------------------------------
    # 主题 / 语言
    # ------------------------------------------------------------------
    def _toggle_theme(self):
        target = "light" if theme.is_dark() else "dark"
        theme.apply_theme(QApplication.instance(), target, persist=True)

    def _on_theme_changed(self, _mode: str):
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icons.app_logo(64))
        self._logo.setPixmap(icons.app_logo(28).pixmap(28, 28))
        self._refresh_nav_icons()
        self._refresh_theme_button()
        for page in self._pages.values():
            if hasattr(page, "apply_theme"):
                page.apply_theme()

    def _refresh_nav_icons(self):
        tokens = theme.colors()
        for key, button in self._nav_buttons.items():
            color = tokens["brand_text"] if button.isChecked() else tokens["text_muted"]
            button.setIcon(icons.icon(self._icon_names.get(key, "settings"), color, 18))

    def _refresh_theme_button(self):
        color = theme.color("text_muted")
        if theme.is_dark():
            self._theme_btn.setText(I18n.tr("ui.theme.to_light"))
            self._theme_btn.setIcon(icons.icon("sun", color, 16))
        else:
            self._theme_btn.setText(I18n.tr("ui.theme.to_dark"))
            self._theme_btn.setIcon(icons.icon("moon", color, 16))

    def _on_language_changed(self):
        QTimer.singleShot(0, self._reload_for_language)

    def _reload_for_language(self):
        key = self._current_key
        for page in self._pages.values():
            if hasattr(page, "save_state"):
                page.save_state()
        for nav_key, button in self._nav_buttons.items():
            button.setText(I18n.tr(_LABEL_KEYS[nav_key]))
        self.setWindowTitle(f"{I18n.tr('app.title')} · {I18n.tr(_LABEL_KEYS[key])}")
        self._refresh_theme_button()

        while self._stack.count():
            page = self._stack.widget(0)
            self._stack.removeWidget(page)
            page.deleteLater()
        self._pages.clear()
        self.navigate(key)

    # ------------------------------------------------------------------
    # 窗口行为
    # ------------------------------------------------------------------
    def show_and_activate(self, page: str = None):
        if page:
            self.navigate(page)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def _restore_geometry(self):
        data = self._s.get("ui.window.geometry", "")
        restored = False
        if data:
            try:
                restored = self.restoreGeometry(
                    QByteArray.fromBase64(data.encode("ascii"))
                )
            except Exception:
                restored = False
        if not restored or not self._is_on_screen():
            self.resize(1120, 740)
            self._center_on_screen()

    def _is_on_screen(self) -> bool:
        rect = self.geometry()
        if rect.width() <= 0 or rect.height() <= 0:
            return False
        return any(screen.availableGeometry().intersects(rect)
                   for screen in QGuiApplication.screens())

    def _center_on_screen(self):
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        frame = self.frameGeometry()
        frame.moveCenter(screen.availableGeometry().center())
        self.move(frame.topLeft())

    def _save_geometry(self):
        data = bytes(self.saveGeometry().toBase64()).decode("ascii")
        self._s.set("ui.window.geometry", data)
        self._s.save()

    def closeEvent(self, event):
        self._save_geometry()
        if self._s.get("ui.close_to_tray", True):
            self.hide()
            event.ignore()
            return
        event.accept()
        QApplication.quit()

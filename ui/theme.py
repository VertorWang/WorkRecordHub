"""设计令牌与全局样式。

所有界面颜色、圆角、字号都从这里取，禁止在页面里散落内联 setStyleSheet。
切换主题时统一改写 QApplication 的 palette 与 stylesheet，并通知监听者重绘图标。
"""
from string import Template

from PySide6.QtGui import QColor, QPalette

from config.settings import AppSettings

LIGHT = {
    "bg": "#F3F6FA",
    "surface": "#FFFFFF",
    "surface_alt": "#F7F9FC",
    "sidebar": "#FBFCFE",
    "border": "#E3E8EF",
    "text": "#1D2433",
    "text_muted": "#667085",
    "brand": "#2B7CD3",
    "brand_hover": "#1E6BC0",
    "brand_soft": "#E8F1FB",
    "brand_text": "#1B5A9E",
    "brand_on": "#FFFFFF",
    "hover": "#F0F4F9",
    "selected": "#E3EEFB",
    "scroll": "#C9D2DE",
    "scroll_hover": "#AEB9C7",
    "success": "#15803D",
    "success_soft": "#E7F7EE",
    "warning": "#B45309",
    "warning_soft": "#FEF3E2",
    "danger": "#B91C1C",
    "danger_soft": "#FDECEC",
    "neutral_soft": "#EEF1F6",
}

DARK = {
    "bg": "#0F1319",
    "surface": "#171C24",
    "surface_alt": "#1E242E",
    "sidebar": "#141920",
    "border": "#2A323D",
    "text": "#E8ECF3",
    "text_muted": "#98A2B3",
    "brand": "#4C9AFF",
    "brand_hover": "#6AAEFF",
    "brand_soft": "#1B2C42",
    "brand_text": "#A8CEFF",
    "brand_on": "#0B1220",
    "hover": "#212933",
    "selected": "#22354C",
    "scroll": "#39424F",
    "scroll_hover": "#4C5868",
    "success": "#4ADE80",
    "success_soft": "#12301F",
    "warning": "#FBBF24",
    "warning_soft": "#33270F",
    "danger": "#F87171",
    "danger_soft": "#3A1A1A",
    "neutral_soft": "#232A34",
}

_THEMES = {"light": LIGHT, "dark": DARK}
_mode = "light"
_listeners = []


def mode() -> str:
    return _mode


def is_dark() -> bool:
    return _mode == "dark"


def colors() -> dict:
    """返回当前主题的完整令牌副本。"""
    return dict(_THEMES[_mode])


def color(name: str) -> str:
    return _THEMES[_mode].get(name, "#000000")


def on_theme_changed(callback):
    """注册主题变化回调（回调参数为主题名）。"""
    if callback not in _listeners:
        _listeners.append(callback)


def _build_palette(tokens: dict) -> QPalette:
    """同步原生控件配色，避免深色主题下日历、菜单出现白底。"""
    p = QPalette()
    p.setColor(QPalette.Window, QColor(tokens["bg"]))
    p.setColor(QPalette.WindowText, QColor(tokens["text"]))
    p.setColor(QPalette.Base, QColor(tokens["surface"]))
    p.setColor(QPalette.AlternateBase, QColor(tokens["surface_alt"]))
    p.setColor(QPalette.Text, QColor(tokens["text"]))
    p.setColor(QPalette.Button, QColor(tokens["surface"]))
    p.setColor(QPalette.ButtonText, QColor(tokens["text"]))
    p.setColor(QPalette.BrightText, QColor(tokens["danger"]))
    p.setColor(QPalette.Highlight, QColor(tokens["brand"]))
    p.setColor(QPalette.HighlightedText, QColor(tokens["brand_on"]))
    p.setColor(QPalette.ToolTipBase, QColor(tokens["surface"]))
    p.setColor(QPalette.ToolTipText, QColor(tokens["text"]))
    p.setColor(QPalette.PlaceholderText, QColor(tokens["text_muted"]))
    p.setColor(QPalette.Link, QColor(tokens["brand"]))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(tokens["text_muted"]))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(tokens["text_muted"]))
    p.setColor(QPalette.Disabled, QPalette.WindowText, QColor(tokens["text_muted"]))
    return p


_QSS = """
/* ---------- 基础 ---------- */
QWidget {
    color: $text;
    font-size: 13px;
}
QMainWindow, QDialog {
    background: $bg;
}
QToolTip {
    background: $surface;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 4px 8px;
}
QLabel {
    background: transparent;
}

/* ---------- 布局容器 ---------- */
QFrame#Sidebar {
    background: $sidebar;
    border: none;
    border-right: 1px solid $border;
}
QFrame#Card {
    background: $surface;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame#TaskRow {
    background: transparent;
    border: none;
    border-radius: 8px;
}
QFrame#TaskRow:hover {
    background: $hover;
}
QFrame#Separator {
    background: $border;
    max-height: 1px;
    border: none;
}
QScrollArea#PageScroll {
    background: transparent;
    border: none;
}
QScrollArea#PageScroll > QWidget > QWidget {
    background: transparent;
}
QScrollArea#BoardScroll {
    background: transparent;
    border: none;
}
QScrollArea#BoardScroll > QWidget > QWidget {
    background: transparent;
}
QStackedWidget {
    background: transparent;
}

/* ---------- 文本层级 ---------- */
QLabel#PageTitle {
    font-size: 22px;
    font-weight: 600;
}
QLabel#PageSubtitle {
    color: $text_muted;
}
QLabel#CardTitle {
    font-size: 14px;
    font-weight: 600;
}
QLabel#StatValue {
    font-size: 26px;
    font-weight: 600;
}
QLabel#StatValue[tone="brand"] { color: $brand_text; }
QLabel#StatValue[tone="success"] { color: $success; }
QLabel#StatValue[tone="warning"] { color: $warning; }
QLabel#StatValue[tone="danger"] { color: $danger; }
QLabel#StatLabel {
    color: $text_muted;
    font-size: 12px;
}
QLabel#Muted {
    color: $text_muted;
}
QLabel#TaskStats {
    background: $surface_alt;
    color: $brand_text;
    border-radius: 6px;
    padding: 6px 10px;
    font-weight: 600;
}
QLabel#TaskName {
    font-weight: 500;
}
QLabel#BrandName {
    font-size: 15px;
    font-weight: 600;
}
QLabel#BrandVersion {
    color: $text_muted;
    font-size: 11px;
}
QLabel#PlaceholderTitle {
    font-size: 18px;
    font-weight: 600;
}
QLabel#EmptyTitle {
    font-size: 14px;
    font-weight: 500;
}

/* ---------- 徽章 ---------- */
QLabel#Pill {
    border-radius: 10px;
    padding: 2px 8px;
    font-size: 12px;
}
QLabel#Pill[tone="neutral"] { background: $neutral_soft; color: $text_muted; }
QLabel#Pill[tone="brand"] { background: $brand_soft; color: $brand_text; }
QLabel#Pill[tone="success"] { background: $success_soft; color: $success; }
QLabel#Pill[tone="warning"] { background: $warning_soft; color: $warning; }
QLabel#Pill[tone="danger"] { background: $danger_soft; color: $danger; }

/* ---------- 按钮 ---------- */
QPushButton {
    background: $surface;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 6px 12px;
    color: $text;
}
QPushButton:hover {
    background: $hover;
}
QPushButton:pressed {
    background: $selected;
}
QPushButton:disabled {
    color: $text_muted;
    background: $surface_alt;
}
QPushButton[role="primary"] {
    background: $brand;
    border-color: $brand;
    color: $brand_on;
}
QPushButton[role="primary"]:hover {
    background: $brand_hover;
    border-color: $brand_hover;
}
QPushButton[role="ghost"] {
    background: transparent;
    border: none;
    padding: 6px 8px;
    color: $text_muted;
}
QPushButton[role="ghost"]:hover {
    background: $hover;
    color: $text;
}
QPushButton[role="nav"] {
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 9px 12px;
    text-align: left;
    color: $text_muted;
}
QPushButton[role="nav"]:hover {
    background: $hover;
    color: $text;
}
QPushButton[role="nav"]:checked {
    background: $brand_soft;
    color: $brand_text;
    font-weight: 600;
}
QPushButton[role="segment"] {
    background: transparent;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 6px 18px;
}
QPushButton[role="segment"]:checked {
    background: $brand_soft;
    border-color: $brand;
    color: $brand_text;
    font-weight: 600;
}

/* ---------- 输入控件 ---------- */
QLineEdit, QComboBox, QSpinBox, QDateEdit, QDateTimeEdit,
QTextEdit, QPlainTextEdit {
    background: $surface;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 6px 10px;
    selection-background-color: $brand;
    selection-color: $brand_on;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus,
QDateTimeEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid $brand;
}
QComboBox QAbstractItemView {
    background: $surface;
    border: 1px solid $border;
    selection-background-color: $brand_soft;
    selection-color: $brand_text;
    outline: none;
}
QCheckBox, QRadioButton {
    spacing: 6px;
}

/* ---------- 表格 ---------- */
QTableView, QTableWidget {
    background: $surface;
    alternate-background-color: $surface_alt;
    border: 1px solid $border;
    border-radius: 8px;
    gridline-color: $border;
    selection-background-color: $brand_soft;
    selection-color: $text;
}
QHeaderView::section {
    background: $surface_alt;
    color: $text_muted;
    border: none;
    border-bottom: 1px solid $border;
    padding: 6px 8px;
    font-weight: 600;
}
QTableCornerButton::section {
    background: $surface_alt;
    border: none;
}

/* ---------- 滚动条 ---------- */
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: $scroll;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: $scroll_hover;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: $scroll;
    border-radius: 5px;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background: $scroll_hover;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent;
}

/* ---------- 菜单 ---------- */
QMenu {
    background: $surface;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 10px;
    border-radius: 6px;
}
QMenu::item:selected {
    background: $brand_soft;
    color: $brand_text;
}
QMenu::separator {
    height: 1px;
    background: $border;
    margin: 4px 8px;
}

/* ---------- 其他 ---------- */
QProgressBar {
    background: $surface_alt;
    border: none;
    border-radius: 4px;
    height: 8px;
    text-align: center;
}
QProgressBar::chunk {
    background: $brand;
    border-radius: 4px;
}
QProgressBar[tone="brand"]::chunk { background: $brand; }
QProgressBar[tone="success"]::chunk { background: $success; }
QProgressBar[tone="warning"]::chunk { background: $warning; }
QProgressBar[tone="danger"]::chunk { background: $danger; }
QProgressBar[tone="neutral"]::chunk { background: $text_muted; }
QTabWidget::pane {
    border: 1px solid $border;
    border-radius: 8px;
    background: $surface;
}
QTabBar::tab {
    background: transparent;
    color: $text_muted;
    padding: 6px 12px;
    margin-right: 4px;
    border-radius: 6px;
}
QTabBar::tab:selected {
    background: $brand_soft;
    color: $brand_text;
    font-weight: 600;
}
QSplitter::handle {
    background: $border;
}
QGroupBox {
    border: 1px solid $border;
    border-radius: 8px;
    margin-top: 10px;
    padding-top: 8px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: $text_muted;
}
QLabel#Toast {
    background: $brand;
    color: $brand_on;
    border-radius: 16px;
    padding: 8px 18px;
    font-weight: 600;
}
QLabel#Toast[tone="danger"] {
    background: $danger;
    color: $brand_on;
}
QLabel#Toast[tone="success"] {
    background: $success;
    color: $brand_on;
}
QLabel#SaveStatus {
    border-radius: 6px;
    padding: 7px 12px;
    font-weight: 600;
}
QLabel#SaveStatus[tone="success"] {
    background: $success_soft;
    color: $success;
}
QLabel#SaveStatus[tone="danger"] {
    background: $danger_soft;
    color: $danger;
}
"""


def build_qss(tokens: dict = None) -> str:
    return Template(_QSS).substitute(tokens or colors())


def apply_theme(app, new_mode: str, persist: bool = False):
    """应用主题：palette + 全局 QSS + 通知监听者。"""
    global _mode
    if new_mode not in _THEMES:
        new_mode = "light"
    _mode = new_mode
    tokens = colors()
    app.setPalette(_build_palette(tokens))
    app.setStyleSheet(build_qss(tokens))
    if persist:
        s = AppSettings()
        s.set("appearance.theme", _mode)
        s.save()
    for callback in list(_listeners):
        try:
            callback(_mode)
        except Exception:
            from core.logger import get_logger
            get_logger(__name__).exception("主题监听回调失败")


def init_theme(app, settings: AppSettings = None):
    """启动时按配置初始化主题与基础字体。"""
    settings = settings or AppSettings()
    font = app.font()
    font.setFamilies(["Segoe UI", "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC"])
    font.setPixelSize(13)
    app.setFont(font)
    apply_theme(app, settings.get("appearance.theme", "light"))

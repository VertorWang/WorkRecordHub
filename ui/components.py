"""通用界面组件：页头、卡片、统计块、徽章、空状态、轻提示。"""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

from ui import icons, theme


class PageHeader(QWidget):
    """页面标题区：标题 + 副标题 + 右侧操作按钮。"""

    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(4)
        self._title = QLabel(title)
        self._title.setObjectName("PageTitle")
        left.addWidget(self._title)
        self._subtitle = QLabel(subtitle)
        self._subtitle.setObjectName("PageSubtitle")
        left.addWidget(self._subtitle)
        root.addLayout(left)
        self._subtitle.setVisible(bool(subtitle))
        root.addStretch()

        self._actions = QHBoxLayout()
        self._actions.setSpacing(8)
        root.addLayout(self._actions)

    def add_action(self, widget: QWidget):
        self._actions.addWidget(widget)

    def set_subtitle(self, text: str):
        self._subtitle.setText(text)
        self._subtitle.setVisible(bool(text))


class Card(QFrame):
    """带标题的卡片容器，内容加到 body 布局。"""

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(16, 16, 16, 16)
        self._root.setSpacing(12)
        self._header = None
        if title:
            row = QHBoxLayout()
            row.setSpacing(8)
            label = QLabel(title)
            label.setObjectName("CardTitle")
            row.addWidget(label)
            row.addStretch()
            self._header = row
            self._root.addLayout(row)
        self.body = QVBoxLayout()
        self.body.setSpacing(4)
        self._root.addLayout(self.body)

    def add_header_action(self, widget: QWidget):
        if self._header is not None:
            self._header.addWidget(widget)


class StatTile(QFrame):
    """统计数字块。"""

    def __init__(self, label: str, value: str = "0", tone: str = "neutral", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(2)
        self._value = QLabel(str(value))
        self._value.setObjectName("StatValue")
        self._value.setProperty("tone", tone)
        self._label = QLabel(label)
        self._label.setObjectName("StatLabel")
        layout.addWidget(self._value)
        layout.addWidget(self._label)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_value(self, value, tone: str = None):
        self._value.setText(str(value))
        if tone:
            self._value.setProperty("tone", tone)
            self._value.style().unpolish(self._value)
            self._value.style().polish(self._value)


class Pill(QLabel):
    """状态徽章。"""

    def __init__(self, text: str, tone: str = "neutral", parent=None):
        super().__init__(text, parent)
        self.setObjectName("Pill")
        self.setProperty("tone", tone)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)


class ClickableFrame(QFrame):
    """可点击的行容器（任务行、笔记行）。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TaskRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class ElidedLabel(QLabel):
    """单行省略标签：按当前宽度绘制省略号，不修改控件文本。

    不在 resizeEvent 里改写文本，避免文本尺寸变化反复触发布局计算；
    同时使用 Preferred 策略，保证布局尊重最小宽度，避免同行控件重叠。
    """

    def __init__(self, text: str = "", parent=None):
        super().__init__(text or "", parent)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.setMinimumWidth(40)
        self.setToolTip(text or "")

    def setText(self, text: str):
        super().setText(text or "")
        self.setToolTip(text or "")

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(
            self.text(), Qt.ElideRight, max(0, rect.width())
        )
        alignment = int(self.alignment()) or int(Qt.AlignLeft | Qt.AlignVCenter)
        painter.drawText(rect, alignment, text)


class EmptyState(QWidget):
    """空状态：图标 + 标题 + 说明。"""

    def __init__(self, icon_name: str, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        self._icon_name = icon_name
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 24, 16, 24)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignCenter)

        self._icon = QLabel()
        self._icon.setAlignment(Qt.AlignCenter)
        self._icon.setPixmap(icons.icon(icon_name, theme.color("text_muted"), 36).pixmap(36, 36))
        layout.addWidget(self._icon, 0, Qt.AlignCenter)

        title_label = QLabel(title)
        title_label.setObjectName("EmptyTitle")
        title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_label)

        if subtitle:
            subtitle_label = QLabel(subtitle)
            subtitle_label.setObjectName("Muted")
            subtitle_label.setAlignment(Qt.AlignCenter)
            subtitle_label.setWordWrap(True)
            layout.addWidget(subtitle_label)

    def apply_theme(self):
        self._icon.setPixmap(
            icons.icon(self._icon_name, theme.color("text_muted"), 36).pixmap(36, 36)
        )


def show_toast(parent: QWidget, text: str, tone: str = "brand", duration: int = 2400):
    """在窗口底部居中显示一条轻提示。

    同一个窗口只保留一个提示标签，后续提示直接复用并重置计时器，
    避免连续操作时堆叠出多条提示；窗口未显示或尺寸尚未确定时直接跳过，
    避免提示被定位到窗口左上角。
    """
    if parent is None:
        return
    win = parent.window()
    if win is None or not win.isVisible():
        return
    if win.width() <= 0 or win.height() <= 0:
        return

    label = getattr(win, "_active_toast", None)
    if label is not None:
        try:
            label.objectName()
        except RuntimeError:
            label = None
            win._active_toast = None

    if label is None:
        label = QLabel(win)
        label.setObjectName("Toast")
        label.setAlignment(Qt.AlignCenter)
        label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        timer = QTimer(label)
        timer.setSingleShot(True)
        timer.timeout.connect(label.hide)
        label._hide_timer = timer
        win._active_toast = label

    label.setText(text)
    if label.property("tone") != tone:
        label.setProperty("tone", tone)
        label.style().unpolish(label)
        label.style().polish(label)

    label.adjustSize()
    width = max(label.width(), 120)
    height = max(label.height(), 32)
    label.setGeometry(
        max(16, (win.width() - width) // 2),
        max(16, win.height() - height - 40),
        width,
        height,
    )
    label.show()
    label.raise_()
    timer = getattr(label, "_hide_timer", None)
    if timer is not None:
        timer.start(duration)

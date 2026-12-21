"""内置线性图标：用 SVG 渲染成 QIcon，颜色跟随主题。"""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui import theme

_PATHS = {
    "today": (
        '<path d="M4 10.2 12 3.5l8 6.7"/>'
        '<path d="M6.2 9.2V20a1 1 0 0 0 1 1h9.6a1 1 0 0 0 1-1V9.2"/>'
        '<path d="M9.8 14h4.4"/>'
    ),
    "tasks": (
        '<path d="M10 6h10M10 12h10M10 18h10"/>'
        '<path d="M4 6l1.5 1.5L8 5M4 12l1.5 1.5L8 11M4 18l1.5 1.5L8 17"/>'
    ),
    "calendar": (
        '<rect x="4" y="5" width="16" height="16" rx="3"/>'
        '<path d="M8 3v4M16 3v4M4 10h16"/>'
    ),
    "book": (
        '<path d="M5 5.5A2.5 2.5 0 0 1 7.5 3H19v18H7.5A2.5 2.5 0 0 1 5 18.5z"/>'
        '<path d="M19 17H7.5A2.5 2.5 0 0 0 5 19.5"/>'
    ),
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>',
    "stats": '<path d="M5 20V10M12 20V4M19 20v-7"/>',
    "publish": '<path d="M12 16V3M7 8l5-5 5 5M5 14v6h14v-6"/>',
    "settings": (
        '<path d="M5 7h14M5 12h14M5 17h14"/>'
        '<circle cx="9" cy="7" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="9" cy="17" r="2"/>'
    ),
    "sun": (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4'
        'M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'
    ),
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/>',
    "bell": (
        '<path d="M18 8a6 6 0 1 0-12 0c0 7-3 7-3 7h18s-3 0-3-7"/>'
        '<path d="M13.7 21a2 2 0 0 1-3.4 0"/>'
    ),
    "check": '<path d="M5 12.5l4.5 4.5L19 7"/>',
    "toolbox": (
        '<rect x="3.5" y="8" width="17" height="11" rx="2"/>'
        '<path d="M9 8V6.5A1.5 1.5 0 0 1 10.5 5h3A1.5 1.5 0 0 1 15 6.5V8"/>'
        '<path d="M3.5 12.5h17M10 12.5v2h4v-2"/>'
    ),
}

_cache = {}


def _render(svg: str, size: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return pix


def icon(name: str, color: str = None, size: int = 20) -> QIcon:
    """按名称取图标；color 为空时使用当前主题的次要文字色。"""
    color = color or theme.color("text_muted")
    key = (name, color, size)
    if key in _cache:
        return _cache[key]
    paths = _PATHS.get(name)
    if not paths:
        return QIcon()
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="1.7" '
        f'stroke-linecap="round" stroke-linejoin="round">{paths}</svg>'
    )
    result = QIcon(_render(svg, size))
    _cache[key] = result
    return result


_APP_LOGO_SVG = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
  <defs>
    <linearGradient id="bg" x1="36" y1="24" x2="224" y2="236" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#4C9AFF"/>
      <stop offset="0.52" stop-color="#2B7CD3"/>
      <stop offset="1" stop-color="#1B5A9E"/>
    </linearGradient>
    <linearGradient id="page" x1="88" y1="52" x2="174" y2="208" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#FFFFFF"/>
      <stop offset="1" stop-color="#F0F6FF"/>
    </linearGradient>
  </defs>
  <rect x="12" y="12" width="232" height="232" rx="56" fill="url(#bg)"/>
  <path d="M68 12H188C219 12 244 37 244 68V76C198 53 151 43 103 47C69 50 40 59 12 76V68C12 37 37 12 68 12Z" fill="#FFFFFF" opacity="0.09"/>
  <path d="M72 48H155L190 83V190C190 200 182 208 172 208H72C62 208 54 200 54 190V66C54 56 62 48 72 48Z" fill="url(#page)"/>
  <path d="M155 48V76C155 80 159 83 163 83H190L155 48Z" fill="#BFDBFE"/>
  <path d="M82 112H133M82 139H154M82 166H116" fill="none" stroke="#2B7CD3" stroke-width="10" stroke-linecap="round"/>
  <circle cx="176" cy="174" r="46" fill="#1B5A9E" stroke="#FFFFFF" stroke-width="7"/>
  <path d="M155 174L170 189L199 157" fill="none" stroke="#FFFFFF" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def app_logo(size: int = 24) -> QIcon:
    """应用图标：蓝色渐变文档与勾选标记，适配窗口和托盘小尺寸。"""
    key = ("__logo__", size)
    if key not in _cache:
        _cache[key] = QIcon(_render(_APP_LOGO_SVG, size))
    return _cache[key]

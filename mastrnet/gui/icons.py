"""SVG-иконки интерфейса. Шаблоны перекрашиваются под текущую тему."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from mastrnet.config.paths import assets_dir
from mastrnet.gui import theme as theme_module


@lru_cache(maxsize=512)
def _render(name: str, color: str, size: int) -> QIcon:
    path = assets_dir() / "icons" / f"{name}.svg"
    icon = QIcon()
    if not path.is_file():
        return icon
    try:
        template = path.read_text(encoding="utf-8-sig")
    except OSError:
        return icon
    svg = template.replace("currentColor", color).encode("utf-8")
    renderer = QSvgRenderer(QByteArray(svg))
    if not renderer.isValid():
        return icon
    for scale in (1, 2):
        pixmap = QPixmap(size * scale, size * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
        painter.end()
        pixmap.setDevicePixelRatio(float(scale))
        icon.addPixmap(pixmap)
    return icon


def icon(name: str, *, color: str | None = None, tone: str = "text", size: int = 20) -> QIcon:
    """Возвращает иконку. tone — роль цвета из текущей темы."""
    colors = theme_module.colors()
    chosen = color or colors.get(tone, colors["text"])
    return _render(name, chosen, int(size))


def clear_cache() -> None:
    _render.cache_clear()


@lru_cache(maxsize=16)
def _logo(size: int) -> QPixmap:
    path = assets_dir() / "logo.svg"
    renderer = QSvgRenderer(str(path))
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size * 2, size * 2))
    painter.end()
    pixmap.setDevicePixelRatio(2.0)
    return pixmap


def logo_pixmap(size: int = 44) -> QPixmap:
    return _logo(int(size))


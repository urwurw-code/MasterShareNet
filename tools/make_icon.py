"""Создаёт mastrnet/assets/mastrnet.ico из SVG-логотипа.

Запуск:  python tools/make_icon.py
Требования: PySide6 (рендеринг SVG) и Pillow (упаковка ICO).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    try:
        from PIL import Image
        from PySide6.QtCore import QByteArray, QRectF, Qt
        from PySide6.QtGui import QGuiApplication, QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer
    except ImportError as exc:
        print("Для генерации иконки нужны PySide6 и Pillow:", exc)
        return 1
    app = QGuiApplication.instance() or QGuiApplication([])
    svg = (ROOT / "mastrnet" / "assets" / "logo.svg").read_bytes()
    renderer = QSvgRenderer(QByteArray(svg))
    if not renderer.isValid():
        print("Не удалось прочитать logo.svg")
        return 1
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    images = []
    for size in sizes:
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        tmp = ROOT / "mastrnet" / "assets" / f".icon-{size}.png"
        image.save(str(tmp), "PNG")
        images.append(Image.open(tmp).convert("RGBA"))
        images[-1].load()
        tmp.unlink()
    out = ROOT / "mastrnet" / "assets" / "mastrnet.ico"
    # Pillow сам выбирает размеры из переданных изображений.
    images[-1].save(out, format="ICO", sizes=[(s, s) for s in sizes])
    print(f"Иконка сохранена: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

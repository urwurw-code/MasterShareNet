"""Точка входа GUI: QApplication, тема, контекст и главное окно."""

from __future__ import annotations

import os
import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from msn import APP_ID, APP_NAME, APP_VERSION
from msn.config.paths import icon_file
from msn.core.context import AppContext
from msn.gui import icons
from msn.gui import theme as theme_module
from msn.gui.main_window import MainWindow


def run(argv: list[str] | None = None) -> int:
    """Запускает приложение. Возвращает код выхода QApplication."""
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(list(argv if argv is not None else sys.argv))
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName("MSN")
    if icon_file().is_file():
        app.setWindowIcon(QIcon(str(icon_file())))
    else:
        app.setWindowIcon(QIcon(icons.logo_pixmap(64)))

    if os.name != "nt":
        QMessageBox.critical(
            None,
            APP_NAME,
            "Программа «Мастер сети» предназначена для Windows 10 и Windows 11 (64-bit). "
            "Системные функции Windows на этой платформе недоступны.",
        )
        return 2

    try:
        ctx = AppContext()
    except Exception as exc:
        QMessageBox.critical(
            None,
            f"Не удалось запустить {APP_NAME}",
            f"Ошибка инициализации: {exc}\n\n{traceback.format_exc(limit=4)}",
        )
        return 1

    theme = ctx.settings.theme if ctx.settings.theme in ("light", "dark") else "light"
    theme_module.apply_theme(app, theme)
    icons.clear_cache()
    window = MainWindow(ctx)
    app._main_window = window  # type: ignore[attr-defined]
    app._ctx = ctx  # type: ignore[attr-defined]
    window.show()
    try:
        return app.exec()
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(run())

"""Базовый класс страницы."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget


class BasePage(QWidget):
    def __init__(self, ctx, main_window) -> None:
        super().__init__()
        self.ctx = ctx
        self.main = main_window
        self._task_runner = None

    def refresh(self) -> None:
        """Вызывается при переходе на страницу."""

    def on_journal_event(self, event) -> None:
        """Вызывается в GUI-потоке при добавлении события журнала."""

    def toast(self, title: str, message: str = "", tone: str = "info", duration: int = 4500) -> None:
        self.main.show_toast(title, message, tone=tone, duration=duration)

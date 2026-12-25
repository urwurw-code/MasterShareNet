"""Фоновые задачи без зависания интерфейса.

Системные вызовы и сетевые проверки выполняются в daemon-потоках. Результат
возвращается в главный поток через Qt-сигнал, поэтому виджеты обновляются
только в потоке GUI. Для длительных операций показывается модальное окно
ожидания, которое нельзя закрыть до завершения.
"""

from __future__ import annotations

import threading
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from mastrnet.core.errors import AdminRequiredError


class _TaskToken(QObject):
    """Сигнальный объект одной задачи. Создаётся в главном потоке."""

    done = Signal(str, object, object)


class TaskRunner(QObject):
    """Выполняет функции в отдельных потоках и вызывает callbacks в GUI-потоке."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tokens: set[_TaskToken] = set()

    def run(
        self,
        fn: Callable[[], Any],
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        token = _TaskToken()
        token._success = on_success  # type: ignore[attr-defined]
        token._error = on_error  # type: ignore[attr-defined]
        token._finished = on_finished  # type: ignore[attr-defined]
        self._tokens.add(token)
        token.done.connect(self._on_done)

        def worker() -> None:
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001 - исключение передаётся в GUI
                token.done.emit("error", traceback.format_exc(), exc)
            else:
                token.done.emit("ok", result, None)

        threading.Thread(target=worker, name="mastrnet-task", daemon=True).start()

    def _on_done(self, kind: str, result: object, error: object) -> None:
        token = self.sender()
        if not isinstance(token, _TaskToken):
            return
        self._tokens.discard(token)
        success = getattr(token, "_success", None)
        failure = getattr(token, "_error", None)
        finished = getattr(token, "_finished", None)
        try:
            if kind == "ok":
                if callable(success):
                    success(result)
            else:
                if callable(failure):
                    failure(error if isinstance(error, Exception) else RuntimeError(str(error)))
                else:
                    traceback.print_exc()
        except Exception:
            traceback.print_exc()
        finally:
            try:
                if callable(finished):
                    finished()
            except Exception:
                traceback.print_exc()


def get_runner(owner: QObject) -> TaskRunner:
    runner = getattr(owner, "_task_runner", None)
    if not isinstance(runner, TaskRunner):
        runner = TaskRunner(owner)
        setattr(owner, "_task_runner", runner)
    return runner


def exception_text(exc: BaseException) -> str:
    return str(getattr(exc, "message", "") or exc or "Неизвестная ошибка")


def ensure_admin_for(parent, action_label: str) -> bool:
    """Проверяет права администратора и при необходимости запускает копию с правами.

    Возвращает True, если можно продолжать действие. Если запущен перезапуск
    с повышением прав (UAC) или административная копия через помощника,
    текущий экземпляр завершается и возвращается False.
    """
    from mastrnet.security.elevation import (
        admin_broker_available,
        is_admin,
        relaunch_as_admin,
        request_admin_handoff,
    )

    if is_admin():
        return True
    window = parent.window() if hasattr(parent, "window") else parent
    data_dir = _admin_data_dir()
    broker_active = admin_broker_available(data_dir)
    if broker_active:
        question = (
            f"Действие «{action_label}» изменяет системные параметры Windows.\n\n"
            "В этой среде обычный запуск программы не может получить права администратора "
            "напрямую. Будет открыта административная копия «Мастера сети»; текущее окно "
            "закроется. После открытия нового окна повторите действие — введённые данные "
            "мастера не сохраняются.\n\nОткрыть административную копию?"
        )
    else:
        question = (
            f"Действие «{action_label}» изменяет системные параметры Windows.\n\n"
            "Для него нужны права администратора. Программа будет перезапущена с "
            "запросом UAC. После перезапуска повторите действие — введённые данные "
            "мастера не сохраняются.\n\nПерезапустить от имени администратора?"
        )
    answer = QMessageBox.question(
        window,
        "Требуются права администратора",
        question,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False
    if broker_active:
        if request_admin_handoff(data_dir):
            app = QApplication.instance()
            if app is not None:
                app.quit()
            return False
        QMessageBox.warning(
            window,
            "Административный помощник не ответил",
            "Не удалось получить подтверждение от административного помощника. "
            "Повторите попытку или запустите tools\\start_admin.ps1 из PowerShell "
            "с правами администратора.",
        )
        return False
    try:
        relaunch_as_admin()
    except Exception as exc:  # AdminRequiredError или ошибка ShellExecute
        QMessageBox.warning(window, "Не удалось запросить права", exception_text(exc))
        return False
    app = QApplication.instance()
    if app is not None:
        app.quit()
    return False


def _admin_data_dir():
    """Каталог данных текущего экземпляра (для обмена с административным помощником)."""
    from pathlib import Path

    app = QApplication.instance()
    ctx = getattr(app, "_ctx", None) if app is not None else None
    if ctx is not None and hasattr(ctx, "paths"):
        return Path(ctx.paths.data_dir)
    try:
        from mastrnet.config.paths import default_data_dir

        return default_data_dir()
    except Exception:
        return Path.cwd()


def handle_error(parent, exc: BaseException, *, action: str = "Операция") -> None:
    """Показывает пользователю понятную ошибку; при нехватке прав предлагает UAC."""
    window = parent.window() if hasattr(parent, "window") else parent
    if isinstance(exc, AdminRequiredError):
        ensure_admin_for(parent, action)
        return
    QMessageBox.warning(window, "Не удалось выполнить действие", exception_text(exc))


def run_task(
    owner: QObject,
    fn: Callable[[], Any],
    *,
    on_success: Callable[[Any], None],
    on_error: Callable[[Exception], None] | None = None,
    on_finished: Callable[[], None] | None = None,
    busy_text: str | None = None,
    busy_title: str = "Выполняется…",
) -> None:
    """Запускает задачу; при busy_text показывает защищённое от закрытия окно."""
    dialog = None
    window = owner.window() if hasattr(owner, "window") else owner
    if busy_text:
        from mastrnet.gui.widgets import BusyDialog

        dialog = BusyDialog(window, busy_title, busy_text)
        dialog.show_centered()

    def close_dialog() -> None:
        if dialog is not None:
            dialog.finish()

    def error_proxy(exc: Exception) -> None:
        close_dialog()
        if on_error is not None:
            on_error(exc)
        else:
            handle_error(owner, exc)

    def success_proxy(result: Any) -> None:
        close_dialog()
        on_success(result)

    def finished_proxy() -> None:
        close_dialog()
        if on_finished is not None:
            on_finished()

    get_runner(owner).run(fn, success_proxy, error_proxy, finished_proxy)

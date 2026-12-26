"""Понятные пользователю исключения приложения."""

from __future__ import annotations


class MastrError(Exception):
    """Базовая ошибка с безопасным для показа сообщением."""

    def __init__(self, message: str, *, details: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class AdminRequiredError(MastrError):
    """Операция изменяет систему, но процесс запущен без прав администратора."""


class ValidationError(MastrError):
    """Введённые данные не прошли проверку."""


class PlatformError(MastrError):
    """Программа запущена вне поддерживаемой Windows."""


class PowerShellError(MastrError):
    """Ошибка запуска или выполнения сценария Windows PowerShell."""


class SystemOperationError(MastrError):
    """Системная операция Windows завершилась ошибкой."""


class BackupError(MastrError):
    """Ошибка резервного копирования или восстановления."""


class SMBError(MastrError):
    """Ошибка SMB, сетевого подключения или диспетчера учётных данных."""

    def __init__(self, message: str, *, code: int | None = None, details: str | None = None) -> None:
        super().__init__(message, details=details)
        self.code = code

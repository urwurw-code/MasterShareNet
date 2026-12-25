"""Пути к ресурсам программы и пользовательским данным.

Пользовательские данные (журнал, резервные копии, состояние опубликованных
папок) по умолчанию хранятся в %LOCALAPPDATA%\\MastrNet. Если этот каталог
недоступен для записи (ограничения песочницы, политик или прав), программа
автоматически выбирает следующий доступный: %APPDATA%\\MastrNet, для
собранного EXE — папка MastrNetData рядом с EXE, затем %TEMP%\\MastrNet.
Переменная окружения MASTERNET_DATA_DIR позволяет направить данные в свой
каталог. Пароли в этих файлах не сохраняются.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

APP_DIR_NAME = "MastrNet"


def _package_root() -> Path:
    """Каталог пакета mastrnet как в исходниках, так и в сборке PyInstaller."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "mastrnet"
    return Path(__file__).resolve().parents[1]


def resource_dir() -> Path:
    return _package_root()


def scripts_dir() -> Path:
    return _package_root() / "scripts"


def assets_dir() -> Path:
    return _package_root() / "assets"


def icon_file() -> Path:
    return assets_dir() / "mastrnet.ico"


def _is_writable_dir(path: Path) -> bool:
    """Проверяет запись в каталог, не изменяя существующие данные."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write-test-{os.getpid()}"
        with open(probe, "wb") as handle:
            handle.write(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _data_dir_candidates() -> list[Path]:
    """Кандидаты каталога данных в порядке приоритета."""
    candidates: list[Path] = []
    portable_existing: Path | None = None
    portable_dir: Path | None = None
    if getattr(sys, "frozen", False):
        try:
            portable_dir = Path(sys.executable).resolve().parent / f"{APP_DIR_NAME}Data"
            if portable_dir.is_dir() and any(portable_dir.iterdir()):
                # Портативные данные уже использовались (например, при
                # запуске в песочнице с ограниченной записью в LocalAppData).
                # Держимся этого каталога и после обычного запуска, чтобы
                # состояние и резервные копии не «переезжали» между запусками.
                portable_existing = portable_dir
        except OSError:
            portable_existing = None
    override = os.environ.get("MASTERNET_DATA_DIR")
    if override:
        candidates.append(Path(override).expanduser())
    if portable_existing is not None:
        candidates.append(portable_existing)
    local = os.environ.get("LOCALAPPDATA")
    roaming = os.environ.get("APPDATA")
    if local:
        candidates.append(Path(local) / APP_DIR_NAME)
    if roaming:
        candidates.append(Path(roaming) / APP_DIR_NAME)
    if portable_dir is not None:
        # Портативный запасной вариант: папка рядом с EXE (например, на
        # рабочем столе или в распакованном архиве), куда точно можно писать.
        try:
            candidates.append(portable_dir)
        except OSError:
            pass
    try:
        candidates.append(Path.home() / APP_DIR_NAME)
    except RuntimeError:
        pass
    try:
        candidates.append(Path(tempfile.gettempdir()) / APP_DIR_NAME)
    except Exception:
        pass
    # Убираем повторы, сохраняя порядок.
    unique: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.normcase(os.path.abspath(str(candidate)))
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def _choose_data_dir(candidates: list[Path]) -> Path:
    for candidate in candidates:
        if _is_writable_dir(candidate):
            return candidate
    return candidates[0] if candidates else Path.home() / f".{APP_DIR_NAME.lower()}"


def default_data_dir() -> Path:
    """Первый доступный для записи каталог данных."""
    return _choose_data_dir(_data_dir_candidates())


class AppPaths:
    """Набор путей одного экземпляра приложения."""

    def __init__(self, data_dir: str | os.PathLike[str] | None = None) -> None:
        self.data_dir = Path(data_dir).expanduser() if data_dir else default_data_dir()
        self.logs_dir = self.data_dir / "logs"
        self.backups_dir = self.data_dir / "backups"
        self.exports_dir = self.data_dir / "exports"
        self.settings_file = self.data_dir / "settings.json"
        self.state_file = self.data_dir / "state.json"

    def ensure(self) -> "AppPaths":
        """Создаёт каталоги данных; вызывается до первого обращения к файлам."""
        for folder in (self.data_dir, self.logs_dir, self.backups_dir, self.exports_dir):
            folder.mkdir(parents=True, exist_ok=True)
        return self

    def asset(self, relative: str) -> Path:
        return assets_dir() / relative

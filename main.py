"""Запуск программы «Мастер сети» (Windows Network Master)."""

from __future__ import annotations

import sys
from pathlib import Path


def _bootstrap() -> None:
    # При запуске «python main.py» из произвольного каталога пакет mastrnet
    # должен быть доступен. В собранном EXE PyInstaller решает это сам.
    root = Path(__file__).resolve().parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    # Локальная папка .deps используется только при разработке (psutil для
    # запуска из исходников без установки в системный Python).
    deps = root / ".deps"
    if deps.is_dir() and str(deps) not in sys.path:
        sys.path.append(str(deps))


if __name__ == "__main__":
    _bootstrap()
    try:
        from mastrnet.gui.app import run
    except ModuleNotFoundError as exc:
        sys.stderr.write(
            "Не найдены зависимости: "
            + str(exc)
            + "\nУстановите их командой:  py -3.12 -m pip install -r requirements.txt\n"
        )
        raise SystemExit(1) from exc
    raise SystemExit(run())

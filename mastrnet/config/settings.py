"""Пользовательские настройки интерфейса (без секретов)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class AppSettings:
    theme: str = "light"          # "light" | "dark"
    last_page: str = "home"
    deep_discovery: bool = True   # бережный ARP-поиск в пределах локальной /24
    window_width: int = 1320
    window_height: int = 900


def load_settings(path: Path) -> AppSettings:
    """Читает настройки, игнорируя повреждённый файл и неизвестные ключи."""
    settings = AppSettings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key, value in data.items():
                if hasattr(settings, key):
                    setattr(settings, key, value)
    except (OSError, ValueError, TypeError):
        pass

    if settings.theme not in ("light", "dark"):
        settings.theme = "light"
    if not isinstance(settings.deep_discovery, bool):
        settings.deep_discovery = True
    try:
        settings.window_width = max(1080, min(2400, int(settings.window_width)))
        settings.window_height = max(720, min(1600, int(settings.window_height)))
    except (TypeError, ValueError):
        settings.window_width, settings.window_height = 1320, 900
    if not isinstance(settings.last_page, str):
        settings.last_page = "home"
    return settings


def save_settings(path: Path, settings: AppSettings) -> None:
    """Атомарно сохраняет настройки в JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

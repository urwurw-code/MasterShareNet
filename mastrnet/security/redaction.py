"""Удаление секретов из данных, которые попадают в журнал."""

from __future__ import annotations

import re
from typing import Any

_SENSITIVE_KEY = re.compile(
    r"(pass(word|wd)?|pwd|secret|token|credential|api[_-]?key|пароль|секрет)", re.I
)


def is_sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_KEY.search(str(key)))


def redact_details(value: Any, *, depth: int = 0) -> Any:
    """Рекурсивно заменяет значения секретных полей на «***»."""
    if depth > 8:
        return "…"
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if is_sensitive_key(key_text):
                result[key_text] = "***"
            else:
                result[key_text] = redact_details(item, depth=depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [redact_details(item, depth=depth + 1) for item in value[:200]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)

"""Надёжный журнал операций на основе стандартного модуля logging.

Пакет называется mastrnet.journal, а не logging, чтобы не перекрывать
стандартный модуль Python logging. Файл events.log хранит по одной
JSON-записи на строку и ротируется. Пароли в журнал не попадают.
"""

from __future__ import annotations

import json
import logging as py_logging
import os
import threading
import uuid
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable

from mastrnet.core.models import JournalEvent
from mastrnet.security.redaction import redact_details


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class _JsonFormatter(py_logging.Formatter):
    def format(self, record: py_logging.LogRecord) -> str:
        return record.getMessage()


class Journal:
    """Потокобезопасный журнал с подписчиками и экспортом в TXT/LOG."""

    def __init__(self, log_file: Path, max_events: int = 5000) -> None:
        self.log_file = Path(log_file)
        self._lock = threading.RLock()
        self._events: deque[JournalEvent] = deque(maxlen=max_events)
        self._subscribers: list[Callable[[JournalEvent], None]] = []
        self._logger = py_logging.getLogger(f"mastrnet.journal.{uuid.uuid4().hex}")
        self._logger.setLevel(py_logging.INFO)
        self._logger.propagate = False
        self.init_warning = ""
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                self.log_file, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
            )
            handler.setFormatter(_JsonFormatter())
            self._logger.addHandler(handler)
        except OSError as exc:
            # Ошибка доступа к журналу не должна мешать запуску программы.
            # Пробуем отдельный файл в том же каталоге, затем работаем только
            # в памяти (события всё равно доступны в интерфейсе и экспорте).
            self.init_warning = f"Не удалось открыть {self.log_file}: {exc}"
            try:
                alt = self.log_file.with_name(f"events-{os.getpid()}.log")
                handler = RotatingFileHandler(
                    alt, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"
                )
                handler.setFormatter(_JsonFormatter())
                self._logger.addHandler(handler)
                self.log_file = alt
                self.init_warning += f". Используется {alt}"
            except OSError as alt_exc:
                self.init_warning += f". Журнал хранится только в памяти: {alt_exc}"
        self._load_existing()

    def _load_existing(self) -> None:
        try:
            if not self.log_file.exists():
                return
            # Читаем только хвост файла, чтобы не замедлять запуск.
            lines = self.log_file.read_text(encoding="utf-8", errors="replace").splitlines()
            for line in lines[-2000:]:
                try:
                    raw = json.loads(line)
                    if isinstance(raw, dict):
                        self._events.append(JournalEvent.from_dict(raw))
                except (ValueError, TypeError):
                    continue
        except OSError:
            pass

    def subscribe(self, callback: Callable[[JournalEvent], None]) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[JournalEvent], None]) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def record(
        self,
        action: str,
        summary: str,
        *,
        level: str = "INFO",
        result: str = "info",
        changes: list[str] | None = None,
        error: str = "",
        details: dict[str, Any] | None = None,
    ) -> JournalEvent:
        event = JournalEvent(
            timestamp=now_iso(),
            level=level.upper(),
            action=action,
            summary=summary,
            result=result,
            changes=list(changes or []),
            error=error,
            details=redact_details(details or {}),
            event_id=uuid.uuid4().hex,
        )
        line = json.dumps(event.to_dict(), ensure_ascii=False)
        with self._lock:
            self._events.append(event)
            try:
                self._logger.info(line)
            except Exception:
                # Ошибка записи на диск не должна прерывать работу программы:
                # событие остаётся в памяти до конца сеанса.
                pass
            subscribers = list(self._subscribers)
        for callback in subscribers:
            try:
                callback(event)
            except Exception:
                pass
        return event

    def operation(
        self,
        action: str,
        summary: str,
        *,
        changes: list[str] | None = None,
        result: str = "success",
        error: str = "",
        details: dict[str, Any] | None = None,
    ) -> JournalEvent:
        level = "ERROR" if result == "failed" else ("WARNING" if result == "warning" else "INFO")
        return self.record(
            action,
            summary,
            level=level,
            result=result,
            changes=changes,
            error=error,
            details=details,
        )

    def info(self, action: str, summary: str, **kwargs: Any) -> JournalEvent:
        return self.record(action, summary, result="info", **kwargs)

    def warning(self, action: str, summary: str, **kwargs: Any) -> JournalEvent:
        kwargs.setdefault("result", "warning")
        kwargs.setdefault("level", "WARNING")
        return self.record(action, summary, **kwargs)

    def error(self, action: str, summary: str, error: str = "", **kwargs: Any) -> JournalEvent:
        kwargs.setdefault("result", "failed")
        kwargs.setdefault("level", "ERROR")
        return self.record(action, summary, error=error, **kwargs)

    def events(self, limit: int | None = None) -> list[JournalEvent]:
        with self._lock:
            data = list(self._events)
        return data[-limit:] if limit else data

    def export(self, path: str | Path, fmt: str) -> Path:
        """Экспортирует журнал в читаемый TXT или построчный LOG."""
        fmt = (fmt or "").lower().lstrip(".")
        if fmt not in ("txt", "log"):
            raise ValueError("Поддерживаются только форматы TXT и LOG.")
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        events = self.events()
        if fmt == "txt":
            lines = ["Журнал «Мастер сети»", f"Экспортировано: {now_iso()}", "=" * 72, ""]
            for e in events:
                lines.append(f"[{e.timestamp}] {e.level} / {e.result.upper()}")
                lines.append(f"Операция: {e.action}")
                lines.append(f"Описание: {e.summary}")
                if e.changes:
                    lines.append("Изменения:")
                    lines.extend(f"  • {c}" for c in e.changes)
                if e.error:
                    lines.append(f"Ошибка: {e.error}")
                if e.details:
                    lines.append(
                        "Данные: " + json.dumps(e.details, ensure_ascii=False, sort_keys=True)
                    )
                lines.append("-" * 72)
            content = "\n".join(lines) + "\n"
        else:
            lines = []
            for e in events:
                changes = "; ".join(e.changes).replace("\r", " ").replace("\n", " ")
                summary = e.summary.replace("\r", " ").replace("\n", " ")
                error = e.error.replace("\r", " ").replace("\n", " ")
                lines.append(
                    f"{e.timestamp} | {e.level} | {e.result} | {e.action} | "
                    f"{summary} | changes={changes} | error={error}"
                )
            content = "\n".join(lines) + ("\n" if lines else "")
        destination.write_text(
            content,
            encoding="utf-8-sig" if fmt == "txt" else "utf-8",
            newline="\r\n",
        )
        return destination

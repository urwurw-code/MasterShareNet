"""Потокобезопасное локальное состояние программы.

В state.json хранятся только имена опубликованных ресурсов, выбранные
учётные записи, учтённые ACE-правила NTFS, история подключений и краткий
перечень операций. Паролей и хешей паролей здесь нет.
"""

from __future__ import annotations

import copy
import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from mastrnet.config.defaults import STATE_SCHEMA
from mastrnet.core.models import ConnectionRecord, ShareRecord


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class StateStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self.load_warning = ""
        self._data: dict[str, Any] = {
            "schema": STATE_SCHEMA,
            "managed_shares": {},
            "connections": [],
            "created_accounts": [],
            "history": [],
        }
        self._load()

    # ------------------------------------------------------------------ load/save
    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Корень файла состояния должен быть объектом")
            self._data["managed_shares"] = (
                data.get("managed_shares") if isinstance(data.get("managed_shares"), dict) else {}
            )
            self._data["connections"] = (
                data.get("connections") if isinstance(data.get("connections"), list) else []
            )
            self._data["history"] = (
                data.get("history") if isinstance(data.get("history"), list) else []
            )
            self._data["created_accounts"] = (
                data.get("created_accounts") if isinstance(data.get("created_accounts"), list) else []
            )
        except (OSError, ValueError) as exc:
            # Повреждённый файл не должен мешать запуску. Сохраняем его рядом
            # для ручного анализа, а состояние начинаем с чистого листа.
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            try:
                broken = self.path.with_name(f"state.corrupt-{stamp}.json")
                os.replace(self.path, broken)
                self.load_warning = (
                    f"Файл состояния был повреждён и перемещён в {broken.name}: {exc}"
                )
            except OSError:
                self.load_warning = f"Не удалось прочитать файл состояния: {exc}"

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(self.path.suffix + ".tmp")
        temp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temp, self.path)

    # ---------------------------------------------------------------- управляемые папки
    def managed_shares(self) -> dict[str, ShareRecord]:
        with self._lock:
            result: dict[str, ShareRecord] = {}
            for key, raw in self._data["managed_shares"].items():
                if isinstance(raw, dict):
                    result[str(key).casefold()] = ShareRecord.from_dict(raw)
            return result

    def managed_share_list(self) -> list[ShareRecord]:
        return list(self.managed_shares().values())

    def get_share(self, name: str) -> ShareRecord | None:
        with self._lock:
            raw = self._data["managed_shares"].get(name.casefold())
            return ShareRecord.from_dict(raw) if isinstance(raw, dict) else None

    def save_share(self, record: ShareRecord) -> None:
        with self._lock:
            self._data["managed_shares"][record.name.casefold()] = record.to_dict()
            self._save()

    def remove_share(self, name: str) -> None:
        with self._lock:
            self._data["managed_shares"].pop(name.casefold(), None)
            self._save()

    # ---------------------------------------------- созданные учётные записи
    def created_accounts(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {"name": str(item.get("name") or ""), "sid": str(item.get("sid") or ""),
                 "created_at": str(item.get("created_at") or "")}
                for item in self._data.get("created_accounts", [])
                if isinstance(item, dict) and item.get("name")
            ]

    def add_created_account(self, name: str, sid: str = "") -> None:
        with self._lock:
            items = [
                item for item in self._data.get("created_accounts", [])
                if isinstance(item, dict) and str(item.get("name", "")).casefold() != name.casefold()
            ]
            items.append({"name": name, "sid": sid, "created_at": now_iso()})
            self._data["created_accounts"] = items
            self._save()

    def remove_created_account(self, name: str) -> None:
        with self._lock:
            self._data["created_accounts"] = [
                item for item in self._data.get("created_accounts", [])
                if isinstance(item, dict) and str(item.get("name", "")).casefold() != name.casefold()
            ]
            self._save()

    # --------------------------------------------------------------------- подключения
    def connections(self) -> list[ConnectionRecord]:
        with self._lock:
            result = []
            for raw in self._data["connections"]:
                if isinstance(raw, dict):
                    result.append(ConnectionRecord.from_dict(raw))
            return result

    def add_connection(self, record: ConnectionRecord) -> None:
        with self._lock:
            items = [
                c
                for c in self._data["connections"]
                if not (
                    str(c.get("unc", "")).casefold() == record.unc.casefold()
                    and str(c.get("drive", "")).casefold() == record.drive.casefold()
                )
            ]
            items.append(record.to_dict())
            self._data["connections"] = items
            self._save()

    def remove_connection(self, unc: str, drive: str = "") -> None:
        with self._lock:
            self._data["connections"] = [
                c
                for c in self._data["connections"]
                if not (
                    str(c.get("unc", "")).casefold() == unc.casefold()
                    and str(c.get("drive", "")).casefold() == drive.casefold()
                )
            ]
            self._save()

    # ------------------------------------------------------------------------ история
    def append_history(
        self,
        action: str,
        summary: str,
        *,
        result: str,
        changes: list[str] | None = None,
        backup_id: str = "",
        error: str = "",
    ) -> None:
        with self._lock:
            history: list[dict[str, Any]] = self._data["history"]
            history.append(
                {
                    "timestamp": now_iso(),
                    "action": action,
                    "summary": summary,
                    "result": result,
                    "changes": list(changes or []),
                    "backup_id": backup_id,
                    "error": error,
                }
            )
            del history[:-500]
            self._save()

    def history(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._data["history"])

    def snapshot_state(self) -> dict[str, Any]:
        """Копия состояния для резервной копии (без каких-либо секретов)."""
        with self._lock:
            return copy.deepcopy(self._data)

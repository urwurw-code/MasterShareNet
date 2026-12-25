"""Управление сетевыми подключениями, дисками и сохранёнными учётными данными."""

from __future__ import annotations

import os
import threading
from datetime import datetime
from typing import Any

from mastrnet.config.defaults import SHARE_NAME_MAX
from mastrnet.core.errors import AdminRequiredError, SMBError, ValidationError
from mastrnet.core.models import ConnectionRecord, RemoteShare
from mastrnet.core.state import StateStore
from mastrnet.security.credentials import CredentialStore
from mastrnet.security.validation import normalize_host, validate_drive_letter
from mastrnet.smb import win32_net
from mastrnet.smb.remote import enumerate_shares, is_valid_remote_share_name


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class ConnectionManager:
    def __init__(
        self,
        state: StateStore,
        credentials: CredentialStore | None = None,
        *,
        is_admin: bool = False,
    ) -> None:
        self.state = state
        self.credentials = credentials or CredentialStore()
        self._lock = threading.RLock()
        self.is_admin = is_admin

    # -------------------------------------------------------------- enumerate
    def list_remote_shares(
        self, host: str, *, username: str = "", password: str = ""
    ) -> list[RemoteShare]:
        return enumerate_shares(host, username=username, password=password)

    # ----------------------------------------------------------------- connect
    def connect(
        self,
        host: str,
        share: str,
        *,
        drive: str = "",
        username: str = "",
        password: str = "",
        save_credential: bool = False,
        auto_reconnect: bool = False,
        label: str = "",
    ) -> ConnectionRecord:
        """Подключает сетевую папку и возвращает запись о подключении.

        Пароль используется только в памяти и (при явном согласии) передаётся
        в Windows Credential Manager. В state.json он не записывается.
        """
        with self._lock:
            host = normalize_host(host)
            share = (share or "").strip()
            if not is_valid_remote_share_name(share):
                raise ValidationError("Укажите корректное имя общей папки без символов \\ и /.")
            if len(share) > SHARE_NAME_MAX:
                raise ValidationError("Слишком длинное имя общей папки.")
            drive = validate_drive_letter(drive)
            username = (username or "").strip()
            if password and not username:
                raise ValidationError(
                    "Укажите имя пользователя (учётную запись компьютера, к которому "
                    "вы подключаетесь) вместе с паролем."
                )
            effective_save = bool(save_credential and username and password)
            if auto_reconnect and password and not effective_save:
                raise ValidationError(
                    "Автоматическое переподключение с паролем возможно только при "
                    "сохранении учётных данных в Диспетчере учётных данных Windows."
                )
            unc = f"\\\\{host}\\{share}"

            # Проверяем букву диска до любых изменений.
            mappings = win32_net.get_mapped_drives()
            if drive:
                if drive in mappings and mappings[drive].casefold() != unc.casefold():
                    raise SMBError(
                        f"Буква {drive} уже занята ресурсом {mappings[drive]}. Выберите другую букву "
                        "или отключите существующий диск.",
                        code=85,
                    )
                if drive not in mappings and os.path.exists(drive + "\\"):
                    raise SMBError(
                        f"Буква {drive} уже используется локальным диском. Выберите другую букву.",
                        code=85,
                    )

            # 1. Сначала устанавливаем подключение. В Credential Manager пароль
            # записывается только ПОСЛЕ успеха: Windows не возвращает пароль из
            # записи CRED_TYPE_DOMAIN_PASSWORD, поэтому «откатить» перезапись
            # сохранённого пароля было бы невозможно.
            win32_net.add_connection(
                unc,
                username=username,
                password=password,
                local_drive=drive,
                persistent=bool(auto_reconnect),
            )
            # 2. Если пользователь попросил сохранить пароль — сохраняем его в
            # Диспетчер учётных данных. При ошибке сохранения отключаем только
            # что созданное подключение, чтобы не оставить пользователя с
            # неожиданным «временным» подключением.
            if effective_save:
                try:
                    self.credentials.write(host, username, password)
                except SMBError:
                    try:
                        win32_net.cancel_connection(
                            drive or unc, force=False, update_profile=True
                        )
                    except SMBError:
                        pass
                    raise
            record = ConnectionRecord(
                host=host,
                share=share,
                unc=unc,
                drive=drive,
                username=username,
                save_credential=effective_save,
                auto_reconnect=bool(auto_reconnect),
                connected_at=now_iso(),
                label=label.strip(),
            )
            self.state.add_connection(record)
            return record

    # -------------------------------------------------------------- disconnect
    def disconnect(self, record: ConnectionRecord) -> None:
        """Отключает ресурс и (если он больше не нужен) сохранённый пароль."""
        with self._lock:
            target = record.drive or record.unc
            disconnected = False
            try:
                win32_net.cancel_connection(target, force=False)
                disconnected = True
            except SMBError as exc:
                if exc.code == win32_net.ERROR_NOT_CONNECTED:
                    disconnected = True
                elif record.drive:
                    # Диск мог быть отключён вручную; проверяем UNC.
                    try:
                        win32_net.cancel_connection(record.unc, force=False)
                        disconnected = True
                    except SMBError as inner:
                        if inner.code != win32_net.ERROR_NOT_CONNECTED:
                            raise
                        disconnected = True
                if not disconnected:
                    raise
            self.state.remove_connection(record.unc, record.drive)
            # Удаляем сохранённый пароль, только если на этот сервер больше нет
            # подключений, созданных с сохранением учётных данных.
            still_saved = any(
                c.host.casefold() == record.host.casefold() and c.save_credential
                for c in self.state.connections()
            )
            if record.save_credential and not still_saved:
                try:
                    self.credentials.delete(record.host)
                except SMBError:
                    pass

    # ----------------------------------------------------------------- helpers
    def free_drive_letters(self) -> list[str]:
        mappings = win32_net.get_mapped_drives()
        free: list[str] = []
        for letter in "ZYXWVUTSRQPONMLKJIHGFED":
            drive = letter + ":"
            if drive in mappings:
                continue
            try:
                if os.path.exists(drive + "\\"):
                    continue
            except OSError:
                continue
            free.append(drive)
        return free

    def credentials_saved(self, host: str) -> bool:
        try:
            return self.credentials.exists(host)
        except Exception:
            return False

    @staticmethod
    def open_in_explorer(record: ConnectionRecord) -> None:
        """Открывает сетевую папку (диск или UNC) в Проводнике Windows."""
        if os.name != "nt":
            raise SMBError("Открытие в Проводнике доступно только в Windows.")
        path = record.drive + "\\" if record.drive else record.unc
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except OSError as exc:
            raise SMBError(f"Не удалось открыть папку в Проводнике: {exc}") from exc

    def current_mappings(self) -> dict[str, str]:
        return win32_net.get_mapped_drives()

"""Сборка всех сервисов приложения в один контекст (без зависимости от Qt)."""

from __future__ import annotations

from typing import Any

from mastrnet import APP_VERSION
from mastrnet.backup.manager import BackupManager
from mastrnet.config.paths import AppPaths
from mastrnet.config.settings import AppSettings, load_settings, save_settings
from mastrnet.core.models import NetworkHost
from mastrnet.core.operations import Operations
from mastrnet.core.powershell import PowerShellRunner
from mastrnet.core.state import StateStore
from mastrnet.diagnostics.engine import DiagnosticEngine
from mastrnet.journal.event_log import Journal
from mastrnet.network.discovery import NetworkDiscovery
from mastrnet.network.inspector import SystemInspector
from mastrnet.security.credentials import CredentialStore
from mastrnet.security.elevation import is_admin
from mastrnet.sharing.accounts import LocalAccountManager
from mastrnet.sharing.manager import ShareManager
from mastrnet.smb.connections import ConnectionManager


class AppContext:
    """Контейнер сервисов. Создаётся один раз при запуске приложения."""

    def __init__(
        self,
        data_dir: str | None = None,
        *,
        runner: PowerShellRunner | None = None,
        credentials: CredentialStore | None = None,
    ) -> None:
        self.paths = AppPaths(data_dir).ensure()
        self.settings: AppSettings = load_settings(self.paths.settings_file)
        self.journal = Journal(self.paths.logs_dir / "events.log")
        self.state = StateStore(self.paths.state_file)
        self.runner = runner or PowerShellRunner()
        self.inspector = SystemInspector(self.runner)
        self.backup = BackupManager(self.paths, self.inspector, self.state, self.runner)
        self.accounts = LocalAccountManager(self.inspector, self.runner)
        self.share_manager = ShareManager(self.state, self.inspector, self.runner)
        self.connections = ConnectionManager(
            self.state, credentials or CredentialStore(), is_admin=is_admin()
        )
        self.discovery = NetworkDiscovery(self.inspector)
        self.last_hosts: list[NetworkHost] | None = None
        self.operations = Operations(self)
        self.diagnostics = DiagnosticEngine(
            self.inspector,
            self.share_manager,
            peer_collector=self._collect_peers_for_diagnostics,
        )

        if self.state.load_warning:
            self.journal.warning(
                "state_load",
                "Файл состояния программы был повреждён",
                details={"warning": self.state.load_warning},
            )
        self.journal.info(
            "startup",
            "«Мастер сети» запущен",
            details={
                "version": APP_VERSION,
                "admin": is_admin(),
                "data_dir": str(self.paths.data_dir),
            },
        )
        if self.journal.init_warning:
            self.journal.warning(
                "journal_init",
                "Основной файл журнала недоступен для записи",
                details={"warning": self.journal.init_warning},
            )

    # ------------------------------------------------------------------ admin
    @property
    def is_admin(self) -> bool:
        return is_admin()

    def refresh_admin(self) -> None:
        self.connections.is_admin = is_admin()

    # -------------------------------------------------------------- settings
    def save_settings(self, settings: AppSettings | None = None) -> None:
        if settings is not None:
            self.settings = settings
        save_settings(self.paths.settings_file, self.settings)

    # ------------------------------------------------------------- discovery
    def _collect_peers_for_diagnostics(self) -> list[NetworkHost]:
        if self.last_hosts is not None:
            return list(self.last_hosts)
        inspection = self.inspector.inspect(use_cache=True)
        adapter = inspection.primary_adapter
        if adapter is None:
            self.last_hosts = []
            return []
        discovery = NetworkDiscovery(self.inspector, share_counter=lambda _ip: [])
        hosts = discovery.discover(adapter, deep=False)
        self.last_hosts = hosts
        return list(hosts)

    def remember_hosts(self, hosts: list[NetworkHost]) -> None:
        self.last_hosts = list(hosts)

    # ------------------------------------------------------------- principal
    def list_principals(self) -> dict[str, Any]:
        return self.accounts.list_principals()

    def resolve_principals(self, principals: list[str]) -> dict[str, Any]:
        return self.accounts.resolve(principals)

    # ---------------------------------------------------------------- backup
    def list_backups(self) -> list[dict[str, Any]]:
        return self.backup.list_backups()

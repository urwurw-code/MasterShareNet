"""Неизменяемые настройки и справочники «Мастера сети».

Здесь собраны данные, которые должны быть одинаковыми для всех модулей:
имена служб, групп правил брандмауэра, уровни доступа и ограничения
безопасности. Значения не содержат паролей и не зависят от состояния системы.
"""

from __future__ import annotations

# --- Службы, которые использует программа ---------------------------------
# Ключ — имя службы Windows, значение — понятное пользователю имя.
SERVICES: dict[str, str] = {
    "LanmanServer": "Сервер (общий доступ к файлам)",
    "LanmanWorkstation": "Рабочая станция (клиент SMB)",
    "FDResPub": "Публикация ресурсов обнаружения функции",
    "fdPHost": "Узел поставщика обнаружения функции",
    "SSDPSRV": "Служба обнаружения SSDP",
    "upnphost": "Узел UPnP-устройств",
}

# Службы, которые включает режим «Общий доступ к файлам и принтерам».
FILE_SHARING_SERVICES = ("LanmanServer", "LanmanWorkstation")

# Службы, которые включает сетевое обнаружение.
DISCOVERY_SERVICES = ("FDResPub", "fdPHost", "SSDPSRV", "upnphost")

# --- Брандмауэр -------------------------------------------------------------
# Группы встроенных правил Windows. Группы задаются языконезависимыми
# идентификаторами, поэтому код работает и в русской, и в английской Windows.
FILE_SHARING_FIREWALL_GROUP = "@FirewallAPI.dll,-28502"
DISCOVERY_FIREWALL_GROUP = "@FirewallAPI.dll,-32752"

# Собственные правила программы. Они имеют префикс и профиль Private.
OWN_RULE_PREFIX = "MSN-"
OWN_FIREWALL_RULES: dict[str, dict[str, object]] = {
    "MSN-SMB-TCP445-In": {
        "display_name": "Мастер сети: SMB (TCP 445, только локальная подсеть)",
        "description": (
            "Разрешает входящие подключения к общим папкам по SMB только "
            "в частных сетях и только из локальной подсети."
        ),
        "protocol": "TCP",
        "local_port": "445",
        "remote_address": "LocalSubnet",
        "profile": "Private",
        "direction": "Inbound",
        "action": "Allow",
    },
}

# --- Общий доступ ------------------------------------------------------------
SMB_PORT = 445
NETBIOS_PORT = 139

# Единый уровень разрешений для всех выбранных пользователей.
# SMB-права и NTFS-права подбираются так, чтобы SMB всегда оставался
# ограничивающим слоем (принцип наименьших привилегий).
SHARE_ACCESS_LABELS: dict[str, str] = {
    "read": "Только чтение",
    "change": "Чтение и запись",
    "full": "Полный доступ",
}

# Числовые маски FileSystemRights .NET (включая Synchronize).
NTFS_RIGHTS: dict[str, int] = {
    "read": 0x001200A9,   # ReadAndExecute | Synchronize
    "change": 0x001301BF, # Modify | Synchronize
    "full": 0x001F01FF,   # FullControl
}

# Права SMB в терминах PowerShell Grant-SmbShareAccess.
SMB_ACCESS_RIGHTS: dict[str, str] = {
    "read": "Read",
    "change": "Change",
    "full": "Full",
}

# Известные SID, которым опасно давать запись/полный доступ.
EVERYONE_SID = "S-1-1-0"
GUESTS_SID = "S-1-5-32-546"
ANONYMOUS_SID = "S-1-5-7"
DANGEROUS_WRITE_SIDS = {EVERYONE_SID, GUESTS_SID, ANONYMOUS_SID}

# Ограничение длины имени сетевого ресурса (взято из практики SMB/Windows).
SHARE_NAME_MAX = 80
LOCAL_USERNAME_MAX = 20
MIN_PASSWORD_LENGTH = 10

# --- Сеть и обнаружение ------------------------------------------------------
PROBE_TIMEOUT = 1.2
DISCOVERY_MAX_HOSTS = 254
SMB_EVENTS_LOOKBACK_HOURS = 24

# --- Резервное копирование ---------------------------------------------------
# Новое имя схемы после переименования проекта. Старое имя принимается при
# чтении, чтобы резервные копии, созданные до переименования, не пропали.
BACKUP_SCHEMA = "msn.backup.v1"
LEGACY_BACKUP_SCHEMA = "mastrnet.backup.v1"
STATE_SCHEMA = 1
KEEP_BACKUPS = 50

# --- Интерфейс ---------------------------------------------------------------
PAGE_TITLES: list[tuple[str, str, str]] = [
    ("home", "Главная", "home"),
    ("computer", "Этот компьютер", "monitor"),
    ("shares", "Мои папки", "folder-share"),
    ("connect", "Подключение", "link"),
    ("search", "Поиск компьютеров", "radar"),
    ("diagnostics", "Диагностика", "pulse"),
    ("backups", "Резервные копии", "archive"),
    ("journal", "Журнал событий", "list"),
]

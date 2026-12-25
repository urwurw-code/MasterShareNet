"""Страница «Подключиться к другому компьютеру»: сохранённые подключения."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mastrnet.core.models import ConnectionRecord
from mastrnet.gui.pages.base import BasePage
from mastrnet.gui.tasks import handle_error, run_task
from mastrnet.gui.widgets import (
    Banner,
    Card,
    EmptyState,
    PageHeading,
    button,
    label,
)
from mastrnet.smb.connections import ConnectionManager


class ConnectPage(BasePage):
    def __init__(self, ctx, main_window) -> None:
        super().__init__(ctx, main_window)
        self.records: list[ConnectionRecord] = []
        self._task_runner = None
        self._build()
        self._reload()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 28)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(
            PageHeading(
                "Подключиться к другому компьютеру",
                "Найдите компьютер в локальной сети, выберите его общую папку и подключите "
                "её как сетевой диск или откройте по UNC-пути.",
            ),
            1,
        )
        self.new_button = button("Новое подключение", kind="primary", icon_name="plus")
        self.new_button.clicked.connect(self.start_connect_wizard)
        header.addWidget(self.new_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        intro = Card(margins=(18, 14, 18, 14), spacing=8)
        intro_row = QHBoxLayout()
        intro_row.setSpacing(14)
        intro_text = QVBoxLayout()
        intro_text.setSpacing(3)
        intro_text.addWidget(label("Как подключить чужую папку", "cardTitle"))
        intro_text.addWidget(
            label(
                "Мастер проверит компьютер и SMB-порт 445, поможет ввести логин и пароль "
                "учётной записи удалённого компьютера, покажет его общие папки и создаст "
                "подключение. Пароль можно сохранить в Диспетчере учётных данных Windows "
                "или не сохранять; в файлы программы он не записывается.",
                "muted",
                wrap=True,
            )
        )
        intro_row.addLayout(intro_text, 1)
        search_button = button("Найти компьютер", kind="secondary", icon_name="radar")
        search_button.clicked.connect(lambda: self.main.navigate("search"))
        intro_row.addWidget(search_button, 0, Qt.AlignmentFlag.AlignVCenter)
        intro.body.addLayout(intro_row)
        root.addWidget(intro)

        if self.ctx.is_admin:
            self.admin_banner = Banner(
                "Сетевые диски, созданные из процесса с правами администратора, могут быть "
                "не видны в обычном Проводнике Windows. Сохранённые учётные данные и открытие "
                "папки по UNC-пути работают. Для создания видимого сетевого диска запустите "
                "«Мастер сети» обычным способом, без повышения прав: настройка этого компьютера "
                "уже сохранена в системе.",
                tone="warning",
                title="Программа запущена от имени администратора",
            )
            root.addWidget(self.admin_banner)

        self.error_banner = Banner("", tone="danger")
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        self.stack = QStackedWidget()
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Ресурс", "Сетевой путь", "Диск", "Учётные данные", "Автоподключение"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.setMinimumHeight(220)
        self.stack.addWidget(self.table)

        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.addWidget(
            EmptyState(
                "link",
                "Сохранённых подключений пока нет",
                "Нажмите «Новое подключение», укажите имя или IP-адрес другого компьютера, "
                "проверьте его доступность и выберите общую папку.",
            )
        )
        self.empty_button = button("Подключиться к компьютеру", kind="primary", icon_name="link")
        self.empty_button.clicked.connect(self.start_connect_wizard)
        empty_layout.addWidget(self.empty_button, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(14)
        self.stack.addWidget(empty)
        root.addWidget(self.stack, 1)

        self.detail_card = Card()
        detail_top = QHBoxLayout()
        detail_top.addWidget(label("Выбранное подключение", "sectionTitle"))
        detail_top.addStretch(1)
        self.open_button = button("Открыть в Проводнике", kind="primary", icon_name="external")
        self.open_button.clicked.connect(self._open_selected)
        self.disconnect_button = button("Отключить", kind="danger", icon_name="x")
        self.disconnect_button.clicked.connect(self._disconnect_selected)
        detail_top.addWidget(self.open_button)
        detail_top.addWidget(self.disconnect_button)
        self.detail_card.body.addLayout(detail_top)
        self.detail_summary = label("", "muted", wrap=True, selectable=True)
        self.detail_card.body.addWidget(self.detail_summary)
        self.detail_note = label("", "small", wrap=True)
        self.detail_card.body.addWidget(self.detail_note)
        root.addWidget(self.detail_card)
        root.addStretch(1)
        self.detail_card.setVisible(False)

    # ---------------------------------------------------------------- helpers
    def _selected(self) -> ConnectionRecord | None:
        row = self.table.currentRow()
        if 0 <= row < len(self.records):
            return self.records[row]
        return None

    def _reload(self) -> None:
        previous = self._selected()
        previous_key = (previous.unc.casefold(), previous.drive.casefold()) if previous else None
        self.records = sorted(
            self.ctx.state.connections(), key=lambda r: (r.host.casefold(), r.share.casefold())
        )
        self.error_banner.setVisible(False)
        if not self.records:
            self.stack.setCurrentIndex(1)
            self.stack.setMinimumHeight(290)
            self.detail_card.setVisible(False)
            return
        self.stack.setCurrentIndex(0)
        self.stack.setMinimumHeight(230)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.records))
        for row, record in enumerate(self.records):
            if record.save_credential:
                creds = f"{record.username}: сохранены" if record.username else "сохранены"
            elif record.username:
                creds = record.username
            else:
                creds = "текущая учётная запись Windows"
            values = [
                f"{record.host}\\{record.share}",
                record.unc,
                record.drive or "—",
                creds,
                "Да" if record.auto_reconnect else "Нет",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column == 0:
                    font = item.font()
                    from PySide6.QtGui import QFont
                    font.setWeight(QFont.Weight.DemiBold)
                    item.setFont(font)
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        select_row = 0
        for row, record in enumerate(self.records):
            if (record.unc.casefold(), record.drive.casefold()) == previous_key:
                select_row = row
                break
        self.table.selectRow(select_row)
        self._selection_changed()

    def _selection_changed(self) -> None:
        record = self._selected()
        if record is None:
            self.detail_card.setVisible(False)
            return
        self.detail_card.setVisible(True)
        lines = [f"Сетевой путь: {record.unc}"]
        if record.drive:
            lines.append(f"Диск: {record.drive}")
        if record.username:
            lines.append(f"Пользователь: {record.username}")
        lines.append("Пароль: " + ("сохранён в Диспетчере учётных данных Windows" if record.save_credential else "не сохранялся"))
        self.detail_summary.setText("\n".join(lines))
        if record.auto_reconnect:
            note = "Подключение будет восстанавливаться при входе в Windows (если сохранённые учётные данные действительны)."
        elif record.save_credential:
            note = "Пароль сохранён в Диспетчере учётных данных Windows; автоматическое переподключение не включено."
        else:
            note = "Пароль не сохранялся. После выхода из Windows подключение может потребоваться создать заново."
        self.detail_note.setText(note)

    # --------------------------------------------------------------- actions
    def refresh(self) -> None:
        self._reload()

    def start_connect_wizard(self, initial_host: str = "", initial_name: str = "") -> None:
        from mastrnet.gui.wizards import ConnectWizard

        wizard = ConnectWizard(self, self.ctx, initial_host=initial_host, initial_name=initial_name)
        if wizard.exec() != QDialog.DialogCode.Accepted or wizard.outcome is None:
            return
        self.register_connection(wizard.outcome)

    def register_connection(self, record: ConnectionRecord) -> None:
        """Журналирует и показывает успешное подключение (вызывается мастером)."""
        changes = [
            f"Подключён сетевой ресурс {record.unc}.",
            "Буква диска: " + (record.drive or "не назначалась") + ".",
            "Учётные данные: " + (
                "сохранены в Диспетчере учётных данных Windows"
                if record.save_credential
                else "не сохранялись"
            ) + ".",
            "Автоматическое переподключение: " + ("включено" if record.auto_reconnect else "выключено") + ".",
        ]
        self.ctx.journal.operation(
            "share_connect",
            f"Подключена сетевая папка {record.unc}",
            changes=changes,
            result="success",
            details={
                "host": record.host,
                "share": record.share,
                "drive": record.drive,
                "username": record.username,
                "save_credential": record.save_credential,
                "auto_reconnect": record.auto_reconnect,
            },
        )
        self.ctx.state.append_history(
            "share_connect", f"Подключение {record.unc}", result="success", changes=changes
        )
        self.toast("Подключение выполнено", record.unc, "success", duration=5500)
        self._reload()
        self.main.refresh_header(force=True)

    def _open_selected(self) -> None:
        record = self._selected()
        if record is None:
            return
        try:
            mappings = self.ctx.connections.current_mappings()
            if record.drive and mappings.get(record.drive, "").casefold() != record.unc.casefold():
                fallback = ConnectionRecord(
                    host=record.host, share=record.share, unc=record.unc, drive="",
                    username=record.username, save_credential=record.save_credential,
                    auto_reconnect=record.auto_reconnect, connected_at=record.connected_at,
                )
                ConnectionManager.open_in_explorer(fallback)
                self.toast("Открываем UNC-путь", "Сетевой диск не сопоставлен; папка открывается напрямую по сети.", "info", 4000)
            else:
                ConnectionManager.open_in_explorer(record)
        except Exception as exc:
            self.error_banner.set_tone("danger")
            self.error_banner.set_title("Не удалось открыть папку")
            self.error_banner.set_message(getattr(exc, "message", str(exc)))
            self.error_banner.setVisible(True)
            self.toast("Не удалось открыть папку", getattr(exc, "message", str(exc)), "danger")

    def _disconnect_selected(self) -> None:
        record = self._selected()
        if record is None:
            return
        answer = QMessageBox.question(
            self,
            "Отключить сетевую папку?",
            f"Отключить {record.unc}" + (f" (диск {record.drive})" if record.drive else "") + "?\n\n"
            "Файлы на удалённом компьютере не удаляются. Если сохранённый пароль больше не "
            "используется другими подключениями к этому компьютеру, он будет удалён из "
            "Диспетчера учётных данных Windows.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def success(_result) -> None:
            changes = [f"Отключён сетевой ресурс {record.unc}."]
            if record.drive:
                changes.append(f"Сетевой диск {record.drive} отключён.")
            if record.save_credential:
                changes.append("Сохранённые учётные данные удалены, если они больше не используются.")
            self.ctx.journal.operation(
                "share_disconnect",
                f"Отключена сетевая папка {record.unc}",
                changes=changes,
                result="success",
                details={"host": record.host, "share": record.share, "drive": record.drive},
            )
            self.ctx.state.append_history(
                "share_disconnect", f"Отключение {record.unc}", result="success", changes=changes
            )
            self.toast("Подключение отключено", record.unc, "success")
            self._reload()
            self.main.refresh_header(force=True)

        def failure(exc) -> None:
            self.error_banner.set_tone("danger")
            self.error_banner.set_title("Не удалось отключить подключение")
            self.error_banner.set_message(getattr(exc, "message", str(exc)))
            self.error_banner.setVisible(True)
            handle_error(self, exc, action="Отключение сетевого подключения")

        run_task(
            self,
            lambda: self.ctx.connections.disconnect(record),
            on_success=success,
            on_error=failure,
            busy_text="Отключаем сетевой ресурс…",
            busy_title="Отключение подключения",
        )

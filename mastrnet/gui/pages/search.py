"""Страница «Поиск компьютеров»: бережное обнаружение в локальной сети."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QProgressBar,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mastrnet.gui.pages.base import BasePage
from mastrnet.gui.tasks import get_runner, handle_error
from mastrnet.gui.widgets import (
    ActionCard,
    Banner,
    EmptyState,
    PageHeading,
    button,
    copy_to_clipboard,
    label,
)


class SearchPage(BasePage):
    progress_changed = Signal(str, int)

    def __init__(self, ctx, main_window) -> None:
        super().__init__(ctx, main_window)
        self.hosts = list(ctx.last_hosts or [])
        self.inspection = None
        self._searching = False
        self._cancel_event: threading.Event | None = None
        self._was_cancelled = False
        self._has_searched = ctx.last_hosts is not None
        self._task_runner = None
        self._build()
        self.progress_changed.connect(self._on_progress)
        if self._has_searched:
            self._render_hosts()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 28)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(
            PageHeading(
                "Поиск компьютеров",
                "Автоматически найдите компьютеры и устройства в вашей локальной сети. "
                "Поиск бережно относится к сети и не перебирает порты.",
            ),
            1,
        )
        self.stop_button = button("Остановить", kind="secondary", icon_name="x")
        self.stop_button.clicked.connect(self._cancel_search)
        self.stop_button.setVisible(False)
        header.addWidget(self.stop_button, 0, Qt.AlignmentFlag.AlignTop)
        self.search_button = button("Обновить список", kind="primary", icon_name="refresh")
        self.search_button.clicked.connect(self._start_search)
        header.addWidget(self.search_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        root.addWidget(
            Banner(
                "Используются список «Сеть» Windows, WS-Discovery, NetBIOS, DNS/ARP-кэш и "
                "ARP-запросы только в пределах вашей подсети (не более 254 адресов, один запрос "
                "на адрес). Затем для найденных устройств проверяется только TCP 445. "
                "Никакого перебора портов и повторяющихся «штормов» пакетов нет.",
                tone="info",
                title="Как работает поиск",
            )
        )

        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.deep_check = QCheckBox("Глубокий поиск в локальной подсети (ARP, до 254 адресов)")
        self.deep_check.setChecked(bool(self.ctx.settings.deep_discovery))
        self.deep_check.setToolTip(
            "Если выключено, используются только уже известные соседи, список сети Windows, "
            "WS-Discovery и широковещательный NetBIOS-запрос."
        )
        self.deep_check.toggled.connect(self._deep_toggled)
        controls.addWidget(self.deep_check)
        controls.addStretch(1)
        self.progress_label = label("", "small", wrap=True)
        controls.addWidget(self.progress_label, 1)
        root.addLayout(controls)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        self.error_banner = Banner("", tone="danger")
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        self.summary_label = label("", "muted", wrap=True)
        root.addWidget(self.summary_label)

        self.stack = QStackedWidget()
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Компьютер", "IP-адрес", "Доступность", "SMB", "Общих папок", "Источник"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._connect_selected())
        self.table.setMinimumHeight(320)
        self.stack.addWidget(self.table)

        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.addWidget(
            EmptyState(
                "radar",
                "Нажмите «Обновить список»",
                "Поиск займёт несколько секунд и покажет компьютеры, которые отвечают в вашей "
                "локальной сети. Убедитесь, что устройства включены и подключены к той же сети.",
            )
        )
        self.empty_button = button("Начать поиск", kind="primary", icon_name="radar")
        self.empty_button.clicked.connect(self._start_search)
        empty_layout.addWidget(self.empty_button, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(16)
        self.stack.addWidget(empty)
        self.stack.setMinimumHeight(330)
        root.addWidget(self.stack, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.hint_label = label(
            "Выберите компьютер в списке или дважды щёлкните по строке, чтобы перейти к подключению.",
            "small",
            wrap=True,
        )
        actions.addWidget(self.hint_label, 1)
        self.copy_button = button("Копировать IP", kind="ghost", icon_name="copy")
        self.copy_button.clicked.connect(self._copy_ip)
        self.copy_button.setEnabled(False)
        actions.addWidget(self.copy_button)
        self.connect_button = button("Подключиться к выбранному…", kind="primary", icon_name="link")
        self.connect_button.clicked.connect(self._connect_selected)
        self.connect_button.setEnabled(False)
        actions.addWidget(self.connect_button)
        root.addLayout(actions)
        root.addStretch(1)

        if not self._has_searched:
            self.summary_label.setText(
                "Поиск ещё не выполнялся. Используйте кнопку «Обновить список» или «Начать поиск»."
            )

    # ---------------------------------------------------------------- helpers
    def refresh(self) -> None:
        if not self._has_searched and self.ctx.last_hosts is not None:
            self._has_searched = True
            self.hosts = list(self.ctx.last_hosts)
            self._render_hosts()

    def _deep_toggled(self, checked: bool) -> None:
        self.ctx.settings.deep_discovery = bool(checked)
        self.ctx.save_settings()

    def _selected_host(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.hosts):
            return self.hosts[row]
        return None

    def _render_hosts(self) -> None:
        if not self.hosts:
            self.table.setRowCount(0)
            self.stack.setCurrentIndex(1)
            self.connect_button.setEnabled(False)
            self.copy_button.setEnabled(False)
            if self._has_searched:
                self.summary_label.setText(
                    "Компьютеры не найдены. Проверьте, что другие устройства включены, находятся "
                    "в той же подсети и не блокируют обнаружение."
                )
            return
        self.stack.setCurrentIndex(0)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.hosts))
        for row, host in enumerate(self.hosts):
            source = ", ".join(host.sources) or "—"
            values = [
                host.display_name,
                host.ip,
                host.availability_text,
                host.smb_text,
                host.shares_text,
                source + (f" · {host.note}" if host.note else ""),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column == 0:
                    font = item.font()
                    font.setWeight(QFont.Weight.DemiBold)
                    item.setFont(font)
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        smb_count = sum(1 for h in self.hosts if h.smb_open)
        shares_count = sum(h.shares_count or 0 for h in self.hosts)
        text = f"Найдено устройств: {len(self.hosts)} · SMB доступен: {smb_count} · общих папок найдено: {shares_count}"
        if self.inspection is not None:
            adapter = self.inspection.primary_adapter
            if adapter is not None:
                text += f" · интерфейс: {adapter.name} ({adapter.ipv4}), {adapter.network_label}"
        self.summary_label.setText(text)
        self.connect_button.setEnabled(False)
        self.copy_button.setEnabled(False)

    def _selection_changed(self) -> None:
        host = self._selected_host()
        enabled = host is not None and not self._searching
        self.connect_button.setEnabled(enabled)
        self.copy_button.setEnabled(enabled)

    def _copy_ip(self) -> None:
        host = self._selected_host()
        if host is None:
            return
        copy_to_clipboard(host.ip)
        self.toast("IP-адрес скопирован", host.ip, "success", duration=3000)

    # ------------------------------------------------------------------ search
    def _start_search(self) -> None:
        if self._searching:
            return
        self._set_searching(True)
        self._was_cancelled = False
        self._cancel_event = threading.Event()
        cancel_event = self._cancel_event
        deep = bool(self.deep_check.isChecked())
        self.error_banner.setVisible(False)
        self.progress_label.setText("Начинаем поиск…")
        self.progress.setValue(0)
        self.summary_label.setText("Ищем компьютеры в локальной сети…")

        def work():
            inspection = self.ctx.inspector.inspect()
            adapter = inspection.primary_adapter
            if adapter is None or not adapter.ipv4:
                return inspection, []
            hosts = self.ctx.discovery.discover(
                adapter,
                deep=deep,
                cancel_event=cancel_event,
                progress=lambda text, percent: self.progress_changed.emit(text, int(percent)),
            )
            return inspection, hosts

        def success(result) -> None:
            inspection, hosts = result
            self.inspection = inspection
            self.hosts = list(hosts)
            self._has_searched = True
            self.ctx.remember_hosts(self.hosts)
            self._render_hosts()
            if self._was_cancelled:
                self.progress_label.setText("Поиск остановлен. Показаны уже найденные устройства.")
                self.toast("Поиск остановлен", f"Найдено устройств: {len(self.hosts)}.", "info")
            elif not self.hosts:
                self.progress_label.setText("Поиск завершён: компьютеры не найдены.")
                self.toast(
                    "Компьютеры не найдены",
                    "Проверьте подключение к сети и сетевое обнаружение на других компьютерах.",
                    "warning",
                )
            else:
                self.progress_label.setText("Поиск завершён.")
                self.toast("Поиск завершён", f"Найдено устройств: {len(self.hosts)}.", "success")

        def failed(exc) -> None:
            self.error_banner.set_tone("danger")
            self.error_banner.set_title("Не удалось выполнить поиск")
            self.error_banner.set_message(getattr(exc, "message", str(exc)))
            self.error_banner.setVisible(True)
            self.progress_label.setText("Поиск прерван из-за ошибки.")
            self.toast("Ошибка поиска", getattr(exc, "message", str(exc)), "danger")

        get_runner(self).run(work, success, failed, self._search_finished)

    def _on_progress(self, text: str, percent: int) -> None:
        if self._searching:
            self.progress_label.setText(text)
            self.progress.setValue(max(0, min(100, percent)))

    def _set_searching(self, searching: bool) -> None:
        self._searching = searching
        self.search_button.setEnabled(not searching)
        self.deep_check.setEnabled(not searching)
        self.stop_button.setVisible(searching)
        self.stop_button.setEnabled(searching)
        self.progress.setVisible(searching)
        self.connect_button.setEnabled((not searching) and self._selected_host() is not None)
        self.copy_button.setEnabled((not searching) and self._selected_host() is not None)

    def _search_finished(self) -> None:
        self._set_searching(False)
        if self._was_cancelled:
            self.progress_label.setText("Поиск остановлен.")

    def _cancel_search(self) -> None:
        if not self._searching or self._cancel_event is None:
            return
        self._was_cancelled = True
        self._cancel_event.set()
        self.stop_button.setEnabled(False)
        self.progress_label.setText("Останавливаем поиск…")

    # --------------------------------------------------------------- connect
    def _connect_selected(self) -> None:
        host = self._selected_host()
        if host is None or self._searching:
            return
        from mastrnet.gui.wizards import ConnectWizard

        wizard = ConnectWizard(self, self.ctx, initial_host=host.ip, initial_name=host.display_name)
        if wizard.exec() == QDialog.DialogCode.Accepted and wizard.outcome is not None:
            record = wizard.outcome
            self.main.navigate("connect")
            self.main.pages["connect"].register_connection(record)

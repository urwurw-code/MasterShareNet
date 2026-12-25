"""Страница «Настройка этого компьютера»."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from mastrnet.gui.pages.base import BasePage
from mastrnet.gui.readiness import build_readiness
from mastrnet.gui.tasks import run_task
from mastrnet.gui.widgets import (
    Badge,
    Banner,
    Card,
    IconTile,
    PageHeading,
    ValueRow,
    button,
    icon_label,
    label,
)


class ComputerPage(BasePage):
    def __init__(self, ctx, main_window) -> None:
        super().__init__(ctx, main_window)
        self.inspection = None
        self._loading = False
        self._selected_index: int | None = None
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 28)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(
            PageHeading(
                "Настройка этого компьютера",
                "Проверьте текущее состояние и запустите пошаговый мастер. Изменения "
                "вносятся только после подтверждения.",
            ),
            1,
        )
        self.refresh_button = button("Проверить снова", kind="secondary", icon_name="refresh")
        self.refresh_button.clicked.connect(self._manual_refresh)
        header.addWidget(self.refresh_button, 0, Qt.AlignmentFlag.AlignTop)
        self.setup_button = button("Настроить компьютер", kind="primary", icon_name="sparkles")
        self.setup_button.clicked.connect(self.start_setup_wizard)
        header.addWidget(self.setup_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        self.error_banner = Banner("", tone="danger")
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        top = QHBoxLayout()
        top.setSpacing(16)

        # ------------------------------------------------ current state card
        self.state_card = Card()
        state_header = QHBoxLayout()
        state_header.setSpacing(10)
        state_header.addWidget(label("Текущее состояние", "sectionTitle"))
        self.profile_badge = Badge("…", "neutral")
        state_header.addWidget(self.profile_badge)
        state_header.addStretch(1)
        self.adapter_combo = QComboBox()
        self.adapter_combo.setMinimumWidth(285)
        self.adapter_combo.setToolTip("Сетевой адаптер, для которого показываются параметры")
        self.adapter_combo.currentIndexChanged.connect(self._adapter_changed)
        state_header.addWidget(self.adapter_combo)
        self.state_card.body.addLayout(state_header)
        self.host_row = ValueRow("Компьютер", "…")
        self.adapter_row = ValueRow("Адаптер", "…")
        self.ip_row = ValueRow("IPv4-адрес", "…")
        self.mask_row = ValueRow("Маска подсети", "…")
        self.gateway_row = ValueRow("Основной шлюз", "…")
        self.dns_row = ValueRow("DNS-серверы", "…")
        self.dhcp_row = ValueRow("Получение адреса", "…")
        for row in (
            self.host_row, self.adapter_row, self.ip_row, self.mask_row,
            self.gateway_row, self.dns_row, self.dhcp_row,
        ):
            self.state_card.body.addWidget(row)
        self.state_card.body.addStretch(1)
        top.addWidget(self.state_card, 3)

        # --------------------------------------------------- readiness card
        self.readiness_card = Card()
        readiness_header = QHBoxLayout()
        readiness_header.addWidget(label("Готовность к обмену файлами", "sectionTitle"))
        readiness_header.addStretch(1)
        self.readiness_badge = Badge("…", "neutral")
        readiness_header.addWidget(self.readiness_badge)
        self.readiness_card.body.addLayout(readiness_header)
        self.readiness_body = QVBoxLayout()
        self.readiness_body.setSpacing(10)
        self.readiness_card.body.addLayout(self.readiness_body)
        self.readiness_placeholder = label("Получаем сведения о Windows…", "muted", wrap=True)
        self.readiness_body.addWidget(self.readiness_placeholder)
        self.readiness_card.body.addStretch(1)
        top.addWidget(self.readiness_card, 2)
        root.addLayout(top)

        # ---------------------------------------------------------- safety card
        safety = Card(margins=(20, 16, 20, 16), spacing=10)
        safety_top = QHBoxLayout()
        safety_top.setSpacing(14)
        safety_top.addWidget(IconTile("shield-check", size=42, icon_size=22))
        safety_text = QVBoxLayout()
        safety_text.setSpacing(3)
        safety_text.addWidget(label("Безопасная настройка", "cardTitle"))
        safety_text.addWidget(
            label(
                "Мастер может переключить доверенную сеть в частный профиль, включить сетевое "
                "обнаружение и общий доступ к файлам и принтерам, SMB 2/3 и правила брандмауэра "
                "только для частной сети и локальной подсети. Брандмауэр не отключается, SMBv1 "
                "не включается. Перед изменениями автоматически создаётся резервная копия, "
                "а все шаги показываются заранее.",
                "muted",
                wrap=True,
            )
        )
        safety_top.addLayout(safety_text, 1)
        safety.body.addLayout(safety_top)
        self.safety_changes = label(
            "Профиль сети → сетевое обнаружение → общий доступ → правила брандмауэра",
            "small",
            wrap=True,
        )
        safety.body.addWidget(self.safety_changes)
        root.addWidget(safety)

        self.diag_link = button("Открыть полную диагностику", kind="link", icon_name="pulse")
        self.diag_link.clicked.connect(lambda: self.main.navigate("diagnostics"))
        root.addWidget(self.diag_link, 0, Qt.AlignmentFlag.AlignLeft)
        root.addStretch(1)

    # ---------------------------------------------------------------- actions
    def refresh(self) -> None:
        self._load_status()

    def _manual_refresh(self) -> None:
        self._load_status(manual=True)

    def _load_status(self, *, manual: bool = False) -> None:
        if self._loading:
            return
        self._loading = True
        self.refresh_button.setEnabled(False)
        self.error_banner.setVisible(False)

        def done(inspection) -> None:
            self.inspection = inspection
            self._populate_adapter_combo(inspection)
            self._render()
            if manual:
                self.toast("Проверка завершена", "Параметры компьютера обновлены.", "success")

        def failed(exc) -> None:
            self.error_banner.set_title("Не удалось получить состояние")
            self.error_banner.set_message(getattr(exc, "message", str(exc)))
            self.error_banner.setVisible(True)
            self.readiness_badge.set_state("Нет данных", "warning")
            if manual:
                self.toast("Ошибка проверки", getattr(exc, "message", str(exc)), "danger")

        def finished() -> None:
            self._loading = False
            self.refresh_button.setEnabled(True)

        run_task(
            self,
            lambda: self.ctx.inspector.inspect(),
            on_success=done,
            on_error=failed,
            on_finished=finished,
        )

    def _populate_adapter_combo(self, inspection) -> None:
        previous = self._selected_index
        self.adapter_combo.blockSignals(True)
        self.adapter_combo.clear()
        primary = inspection.primary_adapter
        target = previous if previous is not None else (primary.interface_index if primary else None)
        selected_pos = 0
        for pos, adapter in enumerate(inspection.adapters):
            suffix = " · основной" if adapter.is_primary else ""
            self.adapter_combo.addItem(adapter.display_label + suffix, adapter.interface_index)
            if adapter.interface_index == target:
                selected_pos = pos
        if self.adapter_combo.count():
            self.adapter_combo.setCurrentIndex(selected_pos)
            self._selected_index = int(self.adapter_combo.currentData())
        else:
            self._selected_index = None
        self.adapter_combo.setEnabled(self.adapter_combo.count() > 0)
        self.adapter_combo.blockSignals(False)

    def _adapter_changed(self, _index: int) -> None:
        data = self.adapter_combo.currentData()
        self._selected_index = int(data) if data is not None else None
        self._render()

    def _current_adapter(self):
        if self.inspection is None:
            return None
        if self._selected_index is not None:
            adapter = self.inspection.adapter_by_index(int(self._selected_index))
            if adapter is not None:
                return adapter
        return self.inspection.primary_adapter

    def _render(self) -> None:
        if self.inspection is None:
            return
        adapter = self._current_adapter()
        self.host_row.set_value(self.inspection.hostname or "—")
        if adapter is None:
            self.profile_badge.set_state("Нет подключения", "danger")
            self.adapter_row.set_value("не найден")
            for row in (self.ip_row, self.mask_row, self.gateway_row, self.dns_row, self.dhcp_row):
                row.set_value("—")
            self.setup_button.setEnabled(False)
        else:
            self.setup_button.setEnabled(True)
            category = adapter.network_category
            if category == "Private":
                self.profile_badge.set_state("Частная сеть", "success")
            elif category == "Public":
                self.profile_badge.set_state("Общедоступная сеть", "warning")
            elif category == "DomainAuthenticated":
                self.profile_badge.set_state("Доменная сеть", "info")
            else:
                self.profile_badge.set_state("Профиль не определён", "neutral")
            self.adapter_row.set_value(adapter.name + (f" · {adapter.link_speed}" if adapter.link_speed else ""))
            self.ip_row.set_value(adapter.ipv4 or "не получен")
            self.mask_row.set_value(
                f"{adapter.subnet_mask} (/ {adapter.prefix_length})" if adapter.prefix_length is not None else "—"
            )
            self.gateway_row.set_value(", ".join(adapter.gateways) or "не указан")
            self.dns_row.set_value(", ".join(adapter.dns_servers) or "не указаны")
            self.dhcp_row.set_value(
                "автоматически (DHCP)" if adapter.dhcp == "Enabled" else "вручную / статически"
            )
        self._render_readiness()

    def _render_readiness(self) -> None:
        while self.readiness_body.count():
            item = self.readiness_body.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        items = build_readiness(self.inspection)
        if not items:
            self.readiness_placeholder = label("Получаем сведения о Windows…", "muted", wrap=True)
            self.readiness_body.addWidget(self.readiness_placeholder)
            self.readiness_badge.set_state("Проверяем…", "neutral")
            return
        ready = sum(1 for item in items if item.ready)
        self.readiness_badge.set_state(
            "Всё готово" if ready == len(items) else f"Готово {ready} из {len(items)}",
            "success" if ready == len(items) else "warning",
        )
        for item in items:
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(10)
            layout.addWidget(
                icon_label(
                    "check-circle" if item.ready else "alert-triangle",
                    tone="success" if item.ready else "warning",
                    size=19,
                )
            )
            text_box = QVBoxLayout()
            text_box.setSpacing(1)
            text_box.addWidget(label(item.title, "bannerTitle", wrap=True))
            text_box.addWidget(label(item.detail, "tiny", wrap=True))
            layout.addLayout(text_box, 1)
            row.setToolTip(item.hint)
            self.readiness_body.addWidget(row)
        self.readiness_body.addStretch(1)

    def start_setup_wizard(self) -> None:
        if self.inspection is not None and self._current_adapter() is not None:
            self._open_wizard(self.inspection, self._current_adapter().interface_index)
            return
        run_task(
            self,
            lambda: self.ctx.inspector.inspect(),
            on_success=self._open_wizard_after_inspect,
            on_error=lambda exc: self._wizard_failed(exc),
            busy_text="Проверяем сетевой адаптер и текущие параметры…",
            busy_title="Подготовка мастера",
        )

    def _open_wizard_after_inspect(self, inspection) -> None:
        adapter = inspection.adapter_by_index(self._selected_index) if self._selected_index is not None else inspection.primary_adapter
        if adapter is None:
            adapter = inspection.primary_adapter
        if adapter is None:
            QMessageBox.information(
                self, "Нет подключения",
                "Активный сетевой адаптер с IPv4-адресом не найден. Подключитесь к сети и повторите.",
            )
            return
        self.inspection = inspection
        self._populate_adapter_combo(inspection)
        self._render()
        self._open_wizard(inspection, adapter.interface_index)

    def _wizard_failed(self, exc) -> None:
        if getattr(exc, "message", ""):
            self.toast("Не удалось открыть мастер", str(getattr(exc, "message")), "danger")
        else:
            from mastrnet.gui.tasks import handle_error
            handle_error(self, exc, action="Настройка компьютера")

    def _open_wizard(self, inspection, adapter_index: int) -> None:
        from mastrnet.gui.wizards import SetupWizard

        wizard = SetupWizard(self, self.ctx, inspection, adapter_index)
        if wizard.exec() == wizard.DialogCode.Accepted and wizard.outcome is not None:
            outcome = wizard.outcome
            self.toast("Компьютер настроен", outcome.message, "success", duration=5500)
            if outcome.warnings:
                self.main.show_toast("Обратите внимание", outcome.warnings[0], "warning", duration=6000)
            self.main.refresh_header(force=True)
            self._load_status()

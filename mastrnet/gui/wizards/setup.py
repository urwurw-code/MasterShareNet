"""Мастер настройки этого компьютера (2 шага)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from mastrnet.gui.tasks import ensure_admin_for, exception_text, handle_error, run_task
from mastrnet.gui.widgets import (
    Banner,
    Card,
    SubtleCard,
    button,
    bullets_html,
    label,
)
from mastrnet.gui.wizards.base import WizardDialog, WizardPage


class _OptionsPage(WizardPage):
    def __init__(self, wizard: "SetupWizard") -> None:
        super().__init__(wizard)
        self.setup_wizard = wizard
        self.add_header(
            "Шаг 1 из 2 · Параметры",
            "Что настроить на этом компьютере?",
            "Выберите сетевой адаптер и шаги. Все изменения будут показаны на следующем шаге "
            "до подтверждения.",
        )

        adapter_card = Card(margins=(18, 14, 18, 14), spacing=8)
        adapter_card.body.addWidget(label("Сетевой адаптер", "bannerTitle"))
        self.adapter_combo = QComboBox()
        self.adapter_combo.setAccessibleName("Сетевой адаптер")
        for adapter in wizard.inspection.adapters:
            self.adapter_combo.addItem(adapter.display_label + (" · основной" if adapter.is_primary else ""), adapter.interface_index)
        adapter_card.body.addWidget(self.adapter_combo)
        self.adapter_summary = label("", "small", wrap=True)
        adapter_card.body.addWidget(self.adapter_summary)
        self.adapter_combo.currentIndexChanged.connect(self._adapter_changed)
        self.root.addWidget(adapter_card)

        steps = Card(margins=(18, 14, 18, 14), spacing=10)
        steps.body.addWidget(label("Шаги настройки", "sectionTitle"))
        self.private_check = QCheckBox("Переключить сеть в частный профиль")
        self.discovery_check = QCheckBox("Включить сетевое обнаружение")
        self.sharing_check = QCheckBox("Включить общий доступ к файлам и принтерам")
        for checkbox, hint in (
            (self.private_check, "Только для доверенной домашней или офисной сети. В общедоступной сети Windows блокирует обнаружение и общий доступ."),
            (self.discovery_check, "Правила брандмауэра частной сети и службы обнаружения помогут видеть другие компьютеры и быть видимым."),
            (self.sharing_check, "SMB 2/3, службы Server и Workstation, правила брандмауэра частной сети и SMB только для локальной подсети."),
        ):
            steps.body.addWidget(checkbox)
            hint_label = label(hint, "small", wrap=True)
            steps.body.addWidget(hint_label)
            checkbox.toggled.connect(self._option_changed)
        self.root.addWidget(steps)
        self.root.addWidget(
            Banner(
                "Мастер не отключает брандмауэр Windows, не включает SMBv1, не меняет IP-адрес "
                "и не ослабляет правила для общедоступных сетей.",
                tone="info",
            )
        )
        self.error_label = label("", "small", wrap=True)
        self.error_label.setVisible(False)
        self.error_label.setProperty("ui_role", "errorText")
        self.root.addWidget(self.error_label)
        self.root.addStretch(1)

        self._fill_adapter_combo()
        first_index = 0
        for pos, adapter in enumerate(wizard.inspection.adapters):
            if adapter.interface_index == wizard.adapter_index:
                first_index = pos
                break
        self.adapter_combo.blockSignals(True)
        self.adapter_combo.setCurrentIndex(first_index)
        self.adapter_combo.blockSignals(False)
        self._apply_adapter(first_index, initial=True)

    def _fill_adapter_combo(self) -> None:
        # Содержимое уже заполнено в конструкторе; метод оставлен для ясности.
        pass

    def _adapter(self):
        data = self.adapter_combo.currentData()
        if data is None:
            return None
        return self.setup_wizard.inspection.adapter_by_index(int(data))

    def _adapter_changed(self, _index: int) -> None:
        self._apply_adapter(self.adapter_combo.currentIndex(), initial=False)

    def _apply_adapter(self, combo_index: int, *, initial: bool = False) -> None:
        adapter = self._adapter()
        if adapter is None:
            return
        self.setup_wizard.adapter_index = adapter.interface_index
        self.adapter_summary.setText(
            f"{adapter.name} · {adapter.ipv4 or 'нет IPv4'} · {adapter.network_label}"
            + (f" · шлюз {adapter.gateways[0]}" if adapter.gateways else "")
        )
        category = adapter.network_category
        if category == "DomainAuthenticated":
            self.private_check.setEnabled(False)
            self.private_check.setChecked(False)
            self.private_check.setText("Профиль доменной сети (управляется администратором домена)")
            self.private_check.setToolTip("Доменная сеть не переключается этой программой.")
        else:
            self.private_check.setEnabled(True)
            self.private_check.setText("Переключить сеть в частный профиль")
            self.private_check.setToolTip("")
            if initial:
                self.private_check.setChecked(category != "Private")
            elif category == "Public" and not self.private_check.isChecked():
                # Не навязываем переключение при смене адаптера, только подсказываем.
                self.private_check.setToolTip(
                    "Сейчас сеть общедоступна. Включите этот шаг, если доверяете этой сети."
                )
        if initial:
            self.discovery_check.setChecked(True)
            self.sharing_check.setChecked(True)
        self._option_changed()

    def _option_changed(self, *_args) -> None:
        self.error_label.setVisible(False)
        self.setup_wizard.update_footer()

    def validate(self) -> bool:
        if not any((self.setup_wizard_wants_private(), self.discovery_check.isChecked(), self.sharing_check.isChecked())):
            self.error_label.setText("Выберите хотя бы один шаг настройки.")
            self.error_label.setVisible(True)
            return False
        self.error_label.setVisible(False)
        self.setup_wizard.make_private = self.setup_wizard_wants_private()
        self.setup_wizard.enable_discovery = self.discovery_check.isChecked()
        self.setup_wizard.enable_file_sharing = self.sharing_check.isChecked()
        return True

    def setup_wizard_wants_private(self) -> bool:
        return self.private_check.isEnabled() and self.private_check.isChecked()


class _PreviewPage(WizardPage):
    def __init__(self, wizard: "SetupWizard") -> None:
        super().__init__(wizard)
        self.setup_wizard = wizard
        self.plan = None
        self._loading = False
        self._applying = False
        self._request = 0
        self.add_header(
            "Шаг 2 из 2 · Подтверждение",
            "Проверьте изменения",
            "Ниже — что именно будет сделано, зачем и какой результат ожидается. До нажатия "
            "кнопки «Применить изменения» ничего не меняется.",
        )
        self.loading_box = SubtleCard(margins=(14, 12, 14, 12), spacing=8)
        self.loading_label = label("Готовим предварительный просмотр…", "muted", wrap=True)
        self.loading_box.body.addWidget(self.loading_label)
        self.loading_bar = QProgressBar()
        self.loading_bar.setRange(0, 0)
        self.loading_bar.setTextVisible(False)
        self.loading_box.body.addWidget(self.loading_bar)
        self.root.addWidget(self.loading_box)

        self.error_banner = Banner("", tone="danger", title="Не удалось подготовить предпросмотр")
        self.error_banner.setVisible(False)
        self.root.addWidget(self.error_banner)
        self.retry_button = button("Повторить", kind="secondary", icon_name="refresh")
        self.retry_button.clicked.connect(self._load_preview)
        self.retry_row = QWidget()
        retry_layout = QHBoxLayout(self.retry_row)
        retry_layout.setContentsMargins(0, 0, 0, 0)
        retry_layout.addWidget(self.retry_button)
        retry_layout.addStretch(1)
        self.retry_row.setVisible(False)
        self.root.addWidget(self.retry_row)

        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(10)
        self.plan_title = label("", "sectionTitle", wrap=True)
        self.content_layout.addWidget(self.plan_title)
        self.plan_what = label("", "", wrap=True)
        self.content_layout.addWidget(self.plan_what)
        self.content_layout.addWidget(label("ЗАЧЕМ ЭТО НУЖНО", "step"))
        self.plan_why = label("", "muted", wrap=True)
        self.content_layout.addWidget(self.plan_why)
        self.content_layout.addWidget(label("ЧТО БУДЕТ СДЕЛАНО", "step"))
        self.changes_box = SubtleCard(margins=(14, 10, 14, 10), spacing=0)
        self.changes_label = label("", "muted", wrap=True)
        self.changes_label.setTextFormat(Qt.TextFormat.RichText)
        self.changes_label.setStyleSheet("font-size: 13px;")
        self.changes_box.body.addWidget(self.changes_label)
        self.content_layout.addWidget(self.changes_box)
        self.content_layout.addWidget(label("ОЖИДАЕМЫЙ РЕЗУЛЬТАТ", "step"))
        self.plan_expected = label("", "muted", wrap=True)
        self.content_layout.addWidget(self.plan_expected)
        self.warnings_layout = QVBoxLayout()
        self.warnings_layout.setSpacing(8)
        self.content_layout.addLayout(self.warnings_layout)
        self.confirm_check = QCheckBox("Я ознакомился(ась) с изменениями и подтверждаю их применение")
        self.confirm_check.toggled.connect(self.setup_wizard.update_footer)
        self.content_layout.addSpacing(4)
        self.content_layout.addWidget(self.confirm_check)
        self.backup_banner = Banner("", tone="info")
        self.backup_banner.set_title("Резервная копия")
        self.backup_banner.set_message(
            "Перед изменениями автоматически создаётся резервная копия. Её можно найти в "
            "разделе «Резервные копии» и восстановить прежние параметры."
        )
        self.content_layout.addWidget(self.backup_banner)
        self.content.setVisible(False)
        self.root.addWidget(self.content)
        self.root.addStretch(1)

    def on_show(self) -> None:
        if self.plan is None and not self._loading:
            self._load_preview()

    def _load_preview(self) -> None:
        if self._loading or self._applying:
            return
        self._request += 1
        request_id = self._request
        self._loading = True
        self.plan = None
        self.content.setVisible(False)
        self.error_banner.setVisible(False)
        self.retry_row.setVisible(False)
        self.loading_box.setVisible(True)
        self.loading_label.setText("Готовим предварительный просмотр…")
        self.setup_wizard.update_footer()
        wiz = self.setup_wizard

        def work():
            return wiz.ctx.operations.preview_computer_setup(
                wiz.adapter_index,
                make_private=wiz.make_private,
                enable_discovery=wiz.enable_discovery,
                enable_file_sharing=wiz.enable_file_sharing,
            )

        def success(plan) -> None:
            self._loading = False
            if request_id != self._request or self.wizard._closed:
                return
            self.plan = plan
            self._render_plan(plan)
            self.setup_wizard.update_footer()

        def failure(exc) -> None:
            self._loading = False
            if request_id != self._request or self.wizard._closed:
                return
            self.loading_box.setVisible(False)
            self.error_banner.set_tone("danger")
            self.error_banner.set_title("Не удалось подготовить предпросмотр")
            self.error_banner.set_message(exception_text(exc))
            self.error_banner.setVisible(True)
            self.retry_row.setVisible(True)
            self.setup_wizard.update_footer()

        run_task(wiz, work, on_success=success, on_error=failure)

    def _render_plan(self, plan) -> None:
        while self.warnings_layout.count():
            item = self.warnings_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.loading_box.setVisible(False)
        self.error_banner.setVisible(False)
        self.retry_row.setVisible(False)
        self.plan_title.setText(plan.title)
        self.plan_what.setText(plan.what)
        self.plan_why.setText(plan.why)
        self.changes_label.setText(bullets_html(plan.changes))
        self.plan_expected.setText(plan.expected)
        for warning in plan.warnings:
            self.warnings_layout.addWidget(Banner(warning, tone="warning"))
        self.confirm_check.blockSignals(True)
        self.confirm_check.setChecked(False)
        self.confirm_check.blockSignals(False)
        self.content.setVisible(True)

    def next_text(self) -> str:
        return "Применить изменения"

    def next_enabled(self) -> bool:
        return bool(self.plan is not None and self.confirm_check.isChecked() and not self._loading and not self._applying)

    def on_back(self) -> None:
        self._request += 1
        self._loading = False
        self.plan = None
        self.content.setVisible(False)
        self.loading_box.setVisible(False)
        self.error_banner.setVisible(False)
        self.retry_row.setVisible(False)
        self.confirm_check.setChecked(False)

    def validate(self) -> bool:
        return self.next_enabled()

    def on_finish(self) -> None:
        if self.plan is None or self._applying:
            return
        if not ensure_admin_for(self.wizard, "Настройка компьютера"):
            return
        self._applying = True
        self.setup_wizard.update_footer()
        wiz = self.setup_wizard

        def success(outcome) -> None:
            self._applying = False
            wiz.outcome = outcome
            wiz.accept()

        def failure(exc) -> None:
            self._applying = False
            self.setup_wizard.update_footer()
            handle_error(wiz, exc, action="Настройка компьютера")

        run_task(
            wiz,
            lambda: wiz.ctx.operations.apply_computer_setup(
                wiz.adapter_index,
                make_private=wiz.make_private,
                enable_discovery=wiz.enable_discovery,
                enable_file_sharing=wiz.enable_file_sharing,
            ),
            on_success=success,
            on_error=failure,
            busy_text="Создаём резервную копию и применяем параметры Windows…",
            busy_title="Настройка компьютера",
        )


class SetupWizard(WizardDialog):
    def __init__(self, parent, ctx, inspection, adapter_index: int) -> None:
        super().__init__(parent, "Мастер настройки этого компьютера", width=900, height=740)
        self.ctx = ctx
        self.inspection = inspection
        self.adapter_index = int(adapter_index)
        self.make_private = False
        self.enable_discovery = True
        self.enable_file_sharing = True
        self.options_page = _OptionsPage(self)
        self.preview_page = _PreviewPage(self)
        self.add_page(self.options_page)
        self.add_page(self.preview_page)
        self.go_to(0)

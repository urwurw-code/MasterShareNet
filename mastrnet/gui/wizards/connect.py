"""Мастер подключения к общей папке другого компьютера (3 шага)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from mastrnet.core.errors import SMBError, ValidationError
from mastrnet.core.models import RemoteShare
from mastrnet.gui import icons
from mastrnet.gui.tasks import exception_text, handle_error, run_task
from mastrnet.gui.widgets import (
    Banner,
    Card,
    SubtleCard,
    button,
    label,
)
from mastrnet.gui.wizards.base import WizardDialog, WizardPage
from mastrnet.network.probe import check_host
from mastrnet.security.validation import normalize_host


class _HostPage(WizardPage):
    def __init__(self, wizard: "ConnectWizard") -> None:
        super().__init__(wizard)
        self.connect_wizard = wizard
        self._checking = False
        self._discovering = False
        self._setting_host = False
        self._auto_check_done = False
        self.host_check = None
        self.add_header(
            "Шаг 1 из 3 · Компьютер",
            "К какому компьютеру подключиться?",
            "Введите имя компьютера или его IPv4-адрес в локальной сети. Мастер проверит "
            "доступность компьютера и SMB-порт TCP 445.",
        )
        self.root.addWidget(
            Banner(
                "Можно найти компьютеры автоматически. Поиск бережный: без перебора портов, "
                "только необходимые запросы в локальной сети.",
                tone="info",
            )
        )

        host_card = Card(margins=(18, 14, 18, 14), spacing=8)
        host_card.body.addWidget(label("Имя компьютера или IP-адрес", "bannerTitle"))
        host_row = QHBoxLayout()
        host_row.setSpacing(8)
        self.host_edit = QLineEdit()
        self.host_edit.setPlaceholderText("Например, 192.168.1.100 или PC-NAME")
        self.host_edit.setAccessibleName("Имя компьютера или IP-адрес")
        self.host_edit.returnPressed.connect(self._check_host)
        self.host_edit.textChanged.connect(self._host_changed)
        host_row.addWidget(self.host_edit, 1)
        self.check_button = button("Проверить", kind="primary", icon_name="search")
        self.check_button.clicked.connect(self._check_host)
        host_row.addWidget(self.check_button)
        host_card.body.addLayout(host_row)
        host_card.body.addWidget(label("Поддерживаются имена компьютеров и IPv4-адреса. Символы «\\\", «/» и порт указывать не нужно.", "tiny", wrap=True))
        self.root.addWidget(host_card)

        self.result_banner = Banner("", tone="info")
        self.result_banner.setVisible(False)
        self.root.addWidget(self.result_banner)
        self.busy_label = label("", "small", wrap=True)
        self.busy_label.setVisible(False)
        self.root.addWidget(self.busy_label)

        discover_card = Card(margins=(18, 14, 18, 14), spacing=8)
        discover_card.body.addWidget(label("Найти компьютеры в сети", "bannerTitle"))
        discover_row = QHBoxLayout()
        discover_row.setSpacing(8)
        self.find_button = button("Найти компьютеры", kind="secondary", icon_name="radar")
        self.find_button.clicked.connect(self._find_computers)
        discover_row.addWidget(self.find_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.found_combo = QComboBox()
        self.found_combo.setVisible(False)
        self.found_combo.setMinimumWidth(360)
        self.found_combo.setToolTip("Найденные компьютеры и устройства в локальной сети")
        self.found_combo.activated.connect(self._found_selected)
        discover_row.addWidget(self.found_combo, 1)
        discover_card.body.addLayout(discover_row)
        self.discover_status = label(
            "Поиск выполняется по списку «Сеть» Windows, WS-Discovery, NetBIOS, DNS/ARP-кэшу "
            "и ARP-запросам в вашей подсети.",
            "small",
            wrap=True,
        )
        discover_card.body.addWidget(self.discover_status)
        self.root.addWidget(discover_card)
        self.error_label = label("", "small", wrap=True)
        self.error_label.setVisible(False)
        self.error_label.setProperty("ui_role", "errorText")
        self.root.addWidget(self.error_label)
        self.root.addStretch(1)

        if wizard.initial_host:
            self.host_edit.blockSignals(True)
            self.host_edit.setText(wizard.initial_host)
            self.host_edit.blockSignals(False)

    def on_show(self) -> None:
        if self.connect_wizard.initial_host and not self._auto_check_done and self.host_check is None:
            self._auto_check_done = True
            QTimer.singleShot(60, self._check_host)
        self.connect_wizard.update_footer()

    def _host_changed(self, *_args) -> None:
        if self._setting_host:
            return
        self.host_check = None
        self.result_banner.setVisible(False)
        self.error_label.setVisible(False)
        self.connect_wizard.host_check = None
        self.found_combo.blockSignals(True)
        if self.found_combo.count():
            self.found_combo.setCurrentIndex(0)
        self.found_combo.blockSignals(False)
        wiz = self.connect_wizard
        wiz.shares_signature = None
        wiz.shares_attempted = None
        wiz.shares = []
        wiz.share = None
        self.connect_wizard.update_footer()

    def _show_result(self, check) -> None:
        self.host_check = check
        self.connect_wizard.host_check = check
        self.result_banner.setVisible(True)
        if not check.ip:
            self.result_banner.set_tone("danger")
            self.result_banner.set_title("Компьютер не найден")
            self.result_banner.set_message(check.error or check.summary)
        elif check.smb_open:
            self.result_banner.set_tone("success")
            self.result_banner.set_title("Компьютер доступен по SMB")
            self.result_banner.set_message(
                f"IP-адрес: {check.ip}\nSMB-порт TCP 445: открыт"
                + (f"\nИмя компьютера: {check.name}" if check.name else "")
            )
        elif check.ping_ok:
            self.result_banner.set_tone("warning")
            self.result_banner.set_title("Компьютер отвечает, но SMB-порт TCP 445 недоступен")
            self.result_banner.set_message(
                f"IP-адрес: {check.ip}\n{check.summary}\n\n"
                "Проверьте на удалённом компьютере службу Server, общий доступ к файлам и "
                "правила брандмауэра. Подключиться к общим папкам сейчас нельзя."
            )
        else:
            self.result_banner.set_tone("danger")
            self.result_banner.set_title("Компьютер не отвечает")
            self.result_banner.set_message(
                f"IP-адрес: {check.ip}\n{check.summary}\n\n"
                "Проверьте, что компьютер включён, подключён к той же сети и не блокирует запросы."
            )

    def _check_host(self) -> None:
        if self._checking or self._discovering:
            return
        text = self.host_edit.text().strip()
        self.error_label.setVisible(False)
        self.result_banner.setVisible(False)
        if not text:
            self.error_label.setText("Введите имя компьютера или IPv4-адрес.")
            self.error_label.setVisible(True)
            self.host_check = None
            self.connect_wizard.host_check = None
            self.connect_wizard.update_footer()
            return
        self._checking = True
        self.check_button.setEnabled(False)
        self.find_button.setEnabled(False)
        self.host_edit.setEnabled(False)
        self.busy_label.setText("Проверяем компьютер, DNS-имя и SMB-порт TCP 445…")
        self.busy_label.setVisible(True)
        self.host_check = None
        self.connect_wizard.update_footer()
        self._checking_text = text
        runner = self.connect_wizard

        def success(result) -> None:
            self._checking = False
            if self.host_edit.text().strip() != self._checking_text:
                return
            self._show_result(result)
            if result.ip and result.smb_open:
                self.busy_label.setVisible(False)
            else:
                self.busy_label.setVisible(False)
            self.connect_wizard.update_footer()

        def failure(exc) -> None:
            self._checking = False
            self.busy_label.setVisible(False)
            self.result_banner.set_tone("danger")
            self.result_banner.set_title("Не удалось проверить компьютер")
            self.result_banner.set_message(exception_text(exc))
            self.result_banner.setVisible(True)
            self.host_check = None
            self.connect_wizard.host_check = None
            self.connect_wizard.update_footer()

        def finished() -> None:
            self.check_button.setEnabled(True)
            self.find_button.setEnabled(True)
            self.host_edit.setEnabled(True)
            self.busy_label.setVisible(False)
            self.busy_label.setText("")

        run_task(runner, lambda: check_host(text), on_success=success, on_error=failure, on_finished=finished)

    def _find_computers(self) -> None:
        if self._discovering or self._checking:
            return
        self._discovering = True
        self.find_button.setEnabled(False)
        self.check_button.setEnabled(False)
        self.found_combo.setVisible(False)
        self.discover_status.setText("Ищем компьютеры в локальной сети…")
        self.result_banner.setVisible(False)
        self.connect_wizard.update_footer()
        wiz = self.connect_wizard
        deep = bool(wiz.ctx.settings.deep_discovery)

        def work():
            inspection = wiz.ctx.inspector.inspect()
            adapter = inspection.primary_adapter
            if adapter is None or not adapter.ipv4:
                return []
            return wiz.ctx.discovery.discover(adapter, deep=deep)

        def success(hosts) -> None:
            self._discovering = False
            self.find_button.setEnabled(True)
            self.check_button.setEnabled(True)
            usable = [h for h in hosts if h.reachable or h.smb_open]
            self.found_combo.blockSignals(True)
            self.found_combo.clear()
            self.found_combo.addItem("Выберите найденный компьютер…", "")
            for host in usable:
                text = f"{host.display_name} — {host.ip}"
                if not host.smb_open:
                    text += " · SMB закрыт"
                self.found_combo.addItem(text, host.ip)
            self.found_combo.blockSignals(False)
            self.found_combo.setVisible(bool(usable))
            if not usable:
                self.discover_status.setText(
                    "Компьютеры не найдены. Проверьте, что устройства включены и находятся в "
                    "вашей локальной сети. Можно ввести IP-адрес вручную."
                )
                self.connect_wizard.update_footer()
                return
            self.discover_status.setText(
                f"Найдено устройств: {len(usable)}. Выберите компьютер в списке — мастер "
                "сразу проверит его доступность."
            )
            # Автоматически выбираем первый компьютер с открытым SMB, если он есть.
            choose = next((i for i in range(1, self.found_combo.count())
                           if "SMB закрыт" not in self.found_combo.itemText(i)), 1)
            self.found_combo.setCurrentIndex(choose)
            self._found_selected(choose)

        def failure(exc) -> None:
            self._discovering = False
            self.find_button.setEnabled(True)
            self.check_button.setEnabled(True)
            self.discover_status.setText("Не удалось выполнить автоматический поиск.")
            handle_error(self.wizard, exc, action="Поиск компьютеров")
            self.connect_wizard.update_footer()

        run_task(
            wiz,
            work,
            on_success=success,
            on_error=failure,
            busy_text="Ищем компьютеры в локальной сети. Обычно это занимает несколько секунд…",
            busy_title="Поиск компьютеров",
        )

    def _found_selected(self, index: int) -> None:
        ip = self.found_combo.itemData(index) if index >= 0 else ""
        if not ip:
            return
        self._setting_host = True
        self.host_edit.setText(str(ip))
        self._setting_host = False
        self._host_changed()
        self._check_host()

    def next_enabled(self) -> bool:
        return bool(
            self.host_check is not None and self.host_check.smb_open
            and not self._checking and not self._discovering
        )

    def validate(self) -> bool:
        if not self.next_enabled():
            return False
        check = self.host_check
        self.connect_wizard.host_check = check
        self.connect_wizard.host_input = self.host_edit.text().strip()
        return True


class _SharesPage(WizardPage):
    def __init__(self, wizard: "ConnectWizard") -> None:
        super().__init__(wizard)
        self.connect_wizard = wizard
        self._loading = False
        self._populating = False
        self.add_header(
            "Шаг 2 из 3 · Общие папки",
            "Учётные данные и доступные папки",
            "Укажите логин и пароль учётной записи, которая существует на удалённом компьютере. "
            "Мастер покажет его общие папки — выберите нужную.",
        )
        self.root.addWidget(
            Banner(
                "Логин и пароль нужны от учётной записи на удалённом компьютере, а не от вашей "
                "учётной записи в Windows. Если удалённый компьютер использует ваши текущие "
                "учётные данные или разрешает гостевой доступ, поля можно оставить пустыми. "
                "Пароль не записывается в журнал и файлы программы.",
                tone="info",
            )
        )
        self.host_card = SubtleCard(margins=(14, 10, 14, 10), spacing=3)
        self.host_card.body.addWidget(label("Подключаемся к компьютеру", "tiny"))
        self.host_label = label("", "mono", wrap=True, selectable=True)
        self.host_card.body.addWidget(self.host_label)
        self.root.addWidget(self.host_card)

        cred_card = Card(margins=(18, 12, 18, 12), spacing=7)
        cred_card.body.addWidget(label("Учётные данные на удалённом компьютере", "sectionTitle"))
        cred_row = QHBoxLayout()
        cred_row.setSpacing(10)
        user_box = QVBoxLayout()
        user_box.setSpacing(3)
        user_box.addWidget(label("Имя пользователя", "small"))
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("Например, PC-NAME\\User или User")
        self.username_edit.setAccessibleName("Имя пользователя на удалённом компьютере")
        self.username_edit.textChanged.connect(self._credentials_changed)
        user_box.addWidget(self.username_edit)
        cred_row.addLayout(user_box, 1)
        pass_box = QVBoxLayout()
        pass_box.setSpacing(3)
        pass_box.addWidget(label("Пароль", "small"))
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("Пароль на удалённом компьютере")
        self.password_edit.setAccessibleName("Пароль на удалённом компьютере")
        self.password_edit.textChanged.connect(self._credentials_changed)
        self.password_edit.returnPressed.connect(self._load_shares)
        pass_box.addWidget(self.password_edit)
        cred_row.addLayout(pass_box, 1)
        cred_card.body.addLayout(cred_row)
        self.show_password = QCheckBox("Показать пароль")
        self.show_password.toggled.connect(self._toggle_password)
        cred_card.body.addWidget(self.show_password)
        self.root.addWidget(cred_card)

        self.error_banner = Banner("", tone="warning")
        self.error_banner.setVisible(False)
        self.root.addWidget(self.error_banner)

        shares_card = Card(margins=(18, 12, 18, 12), spacing=7)
        shares_top = QHBoxLayout()
        shares_top.addWidget(label("Общие папки компьютера", "sectionTitle"), 1)
        self.load_button = button("Показать общие папки", kind="primary", icon_name="refresh")
        self.load_button.clicked.connect(self._load_shares)
        shares_top.addWidget(self.load_button)
        shares_card.body.addLayout(shares_top)
        self.loading_bar = QProgressBar()
        self.loading_bar.setRange(0, 0)
        self.loading_bar.setTextVisible(False)
        self.loading_bar.setVisible(False)
        shares_card.body.addWidget(self.loading_bar)
        self.status_label = label("", "small", wrap=True)
        shares_card.body.addWidget(self.status_label)
        self.shares_list = QListWidget()
        self.shares_list.setMinimumHeight(140)
        self.shares_list.itemSelectionChanged.connect(self._share_selected)
        shares_card.body.addWidget(self.shares_list)
        self.root.addWidget(shares_card)
        self.root.addStretch(1)

    def _toggle_password(self, checked: bool) -> None:
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)

    def _signature(self) -> tuple[str, str, str]:
        check = self.connect_wizard.host_check
        host = check.ip if check is not None else ""
        return host, self.username_edit.text().strip(), self.password_edit.text()

    def _credentials_changed(self, *_args) -> None:
        wiz = self.connect_wizard
        if wiz.shares_signature is not None and self._signature() != wiz.shares_signature:
            self._clear_shares()
            wiz.shares_signature = None
        wiz.shares_attempted = None
        self.error_banner.setVisible(False)
        wiz.update_footer()

    def _clear_shares(self) -> None:
        wiz = self.connect_wizard
        self._populating = True
        self.shares_list.blockSignals(True)
        self.shares_list.clear()
        self.shares_list.blockSignals(False)
        self._populating = False
        wiz.shares = []
        wiz.share = None
        self.status_label.setText("")

    def _load_shares(self) -> None:
        if self._loading:
            return
        wiz = self.connect_wizard
        if wiz.host_check is None or not wiz.host_check.ip:
            self._show_error("Сначала проверьте компьютер на предыдущем шаге.")
            return
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        if password and not username:
            self._show_error("Укажите имя пользователя вместе с паролем.")
            return
        self.error_banner.setVisible(False)
        self._loading = True
        self._clear_shares()
        wiz.shares_signature = None
        self.load_button.setEnabled(False)
        self.username_edit.setEnabled(False)
        self.password_edit.setEnabled(False)
        self.loading_bar.setVisible(True)
        self.status_label.setText("Получаем список общих папок…")
        wiz.update_footer()
        host = wiz.host_check.ip
        signature = (host, username, password)

        def success(shares) -> None:
            self._loading = False
            self.loading_bar.setVisible(False)
            self.load_button.setEnabled(True)
            self.username_edit.setEnabled(True)
            self.password_edit.setEnabled(True)
            if self._signature() != signature:
                return
            wiz.shares = list(shares)
            wiz.shares_signature = signature
            wiz.shares_attempted = signature
            wiz.share = None
            self._fill_shares(wiz.shares)
            if not wiz.shares:
                self.status_label.setText("Доступных общих папок не найдено.")
            elif len(wiz.shares) == 1:
                self.status_label.setText("Найдена одна общая папка — она уже выбрана.")
            else:
                self.status_label.setText(
                    f"Найдено общих папок: {len(wiz.shares)}. Выберите нужную в списке."
                )
            wiz.update_footer()

        def failure(exc) -> None:
            self._loading = False
            self.loading_bar.setVisible(False)
            self.load_button.setEnabled(True)
            self.username_edit.setEnabled(True)
            self.password_edit.setEnabled(True)
            wiz.shares = []
            wiz.share = None
            wiz.shares_signature = None
            wiz.shares_attempted = signature
            self.status_label.setText("Список общих папок не получен.")
            code = getattr(exc, "code", None)
            if code == 1219:
                tone, title = "warning", "Уже есть подключение к этому компьютеру"
            elif code == 5 or "доступ" in exception_text(exc).casefold():
                tone, title = "warning", "Нужны учётные данные"
            else:
                tone, title = "danger", "Не удалось получить список общих папок"
            self._show_error(exception_text(exc), tone=tone, title=title)
            wiz.update_footer()

        run_task(
            wiz,
            lambda: wiz.ctx.connections.list_remote_shares(host, username=username, password=password),
            on_success=success,
            on_error=failure,
        )

    def _fill_shares(self, shares: list[RemoteShare]) -> None:
        wiz = self.connect_wizard
        self._populating = True
        self.shares_list.blockSignals(True)
        self.shares_list.clear()
        for share in shares:
            text = share.name + (f"  —  {share.comment}" if share.comment else "")
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, share)
            item.setToolTip(share.comment or share.name)
            self.shares_list.addItem(item)
        self.shares_list.blockSignals(False)
        self._populating = False
        if shares:
            self.shares_list.setCurrentRow(0)
            self._share_selected()
        else:
            wiz.share = None
            wiz.update_footer()

    def _share_selected(self) -> None:
        if self._populating:
            return
        wiz = self.connect_wizard
        item = self.shares_list.currentItem()
        if item is None:
            wiz.share = None
        else:
            wiz.share = item.data(Qt.ItemDataRole.UserRole)
        wiz.update_footer()

    def _show_error(self, text: str, *, tone: str = "warning", title: str = "") -> None:
        self.error_banner.set_tone(tone)
        if title:
            self.error_banner.set_title(title)
        else:
            self.error_banner.set_title("")
        self.error_banner.set_message(text)
        self.error_banner.setVisible(True)

    def on_show(self) -> None:
        wiz = self.connect_wizard
        check = wiz.host_check
        if check is not None:
            self.host_label.setText(
                f"{check.ip}" + (f"  ·  {check.name}" if check.name else "")
            )
        self._load_button_state()
        if (
            wiz.shares_signature is None
            and wiz.shares_attempted is None
            and not self._loading
        ):
            # Первая попытка — с текущими учётными данными Windows. Если нужен вход,
            # пользователь увидит понятное сообщение и введёт логин с паролем.
            QTimer.singleShot(80, self._load_shares)
        wiz.update_footer()

    def _load_button_state(self) -> None:
        self.load_button.setText("Обновить список" if self.connect_wizard.shares else "Показать общие папки")
        self.load_button.setIcon(icons.icon("refresh", tone="on_accent", size=17))

    def next_enabled(self) -> bool:
        wiz = self.connect_wizard
        return bool(
            wiz.share is not None and wiz.shares_signature is not None and not self._loading
        )

    def validate(self) -> bool:
        if not self.next_enabled():
            if wiz_has_no_shares(self.connect_wizard):
                self._show_error(
                    "Список общих папок ещё не получен. Нажмите «Показать общие папки»."
                )
            return False
        wiz = self.connect_wizard
        wiz.username = self.username_edit.text().strip()
        wiz.password = self.password_edit.text()
        if wiz.password and not wiz.username:
            self._show_error("Укажите имя пользователя вместе с паролем.")
            return False
        self.error_banner.setVisible(False)
        return True

    def on_back(self) -> None:
        self.error_banner.setVisible(False)


def wiz_has_no_shares(wizard) -> bool:
    return not wizard.shares


class _OptionsPage(WizardPage):
    def __init__(self, wizard: "ConnectWizard") -> None:
        super().__init__(wizard)
        self.connect_wizard = wizard
        self._connecting = False
        self._sync_options = False
        self.add_header(
            "Шаг 3 из 3 · Подключение",
            "Параметры подключения",
            "Проверьте сетевой путь, выберите букву диска и решите, сохранять ли пароль и "
            "переподключаться автоматически.",
        )
        summary_card = Card(margins=(18, 14, 18, 14), spacing=5)
        summary_card.body.addWidget(label("Что будет подключено", "sectionTitle"))
        self.path_label = label("", "mono", wrap=True, selectable=True)
        summary_card.body.addWidget(self.path_label)
        self.summary_label = label("", "muted", wrap=True)
        summary_card.body.addWidget(self.summary_label)
        self.root.addWidget(summary_card)

        options_card = Card(margins=(18, 12, 18, 12), spacing=7)
        options_card.body.addWidget(label("Буква сетевого диска", "bannerTitle"))
        self.drive_combo = QComboBox()
        self.drive_combo.setMinimumWidth(220)
        self.drive_combo.setToolTip("Буква, под которой папка появится в Проводнике Windows")
        self.drive_combo.currentIndexChanged.connect(self._options_changed)
        options_card.body.addWidget(self.drive_combo)
        self.drive_hint = label("", "small", wrap=True)
        options_card.body.addWidget(self.drive_hint)
        options_card.body.addSpacing(4)
        self.save_check = QCheckBox("Сохранить пароль в Диспетчере учётных данных Windows")
        self.save_check.toggled.connect(self._save_toggled)
        options_card.body.addWidget(self.save_check)
        self.auto_check = QCheckBox("Автоматически подключать при входе в Windows")
        self.auto_check.toggled.connect(self._auto_toggled)
        options_card.body.addWidget(self.auto_check)
        self.credential_hint = label("", "tiny", wrap=True)
        options_card.body.addWidget(self.credential_hint)
        self.root.addWidget(options_card)

        if self.wizard.ctx.is_admin:
            self.root.addWidget(
                Banner(
                    "Приложение запущено с правами администратора. Сетевой диск, созданный "
                    "сейчас, может быть не виден в обычном Проводнике Windows. Папка по "
                    "UNC-пути откроется, а сохранённые учётные данные будут работать. "
                    "Для видимого сетевого диска запустите «Мастер сети» обычным способом.",
                    tone="warning",
                    title="Ограничение прав администратора",
                )
            )
        self.root.addWidget(
            Banner(
                "Пароль передаётся Windows только в памяти и (если вы отметили сохранение) "
                "в Диспетчер учётных данных Windows. В файлы программы он не записывается. "
                "Снять сохранение можно, отключив подключение и создав его заново без пароля.",
                tone="info",
            )
        )
        self.root.addStretch(1)
        if not self.wizard.password:
            self.save_check.setEnabled(False)
            self.credential_hint.setText(
                "Пароль не введён. Параметр «Сохранить пароль» недоступен; при необходимости "
                "вернитесь на шаг назад и введите пароль."
            )
        else:
            self.save_check.setChecked(True)
            self.credential_hint.setText(
                "Сохранённый пароль будет доступен только вашей учётной записи Windows и "
                "будет использоваться Windows для повторного подключения."
            )

    def _fill_drives(self) -> None:
        wiz = self.connect_wizard
        self.drive_combo.blockSignals(True)
        self.drive_combo.clear()
        self.drive_combo.addItem("Без буквы диска (открывать по сетевому пути)", "")
        try:
            letters = wiz.ctx.connections.free_drive_letters()
        except Exception:
            letters = []
        for drive in letters:
            self.drive_combo.addItem(f"Сетевой диск {drive}", drive)
        if wiz.drive and self.drive_combo.findData(wiz.drive) >= 0:
            self.drive_combo.setCurrentIndex(self.drive_combo.findData(wiz.drive))
        elif letters:
            self.drive_combo.setCurrentIndex(1)
        else:
            self.drive_combo.setCurrentIndex(0)
        self.drive_combo.blockSignals(False)
        self._options_changed()

    def on_show(self) -> None:
        wiz = self.connect_wizard
        share = wiz.share
        host = wiz.host_check.ip if wiz.host_check is not None else ""
        share_name = share.name if share is not None else ""
        unc = f"\\\\{host}\\{share_name}"
        self.path_label.setText(unc)
        creds = wiz.username or "текущая учётная запись Windows"
        self.summary_label.setText(
            f"Компьютер: {host}" + (f" ({wiz.host_check.name})" if wiz.host_check and wiz.host_check.name else "")
            + f"\nОбщая папка: {share_name}"
            + f"\nУчётные данные: {creds}"
        )
        self._fill_drives()
        self._update_drive_hint()
        self._sync_option_state()
        wiz.update_footer()

    def _current_drive(self) -> str:
        data = self.drive_combo.currentData()
        return str(data or "")

    def _update_drive_hint(self) -> None:
        drive = self._current_drive()
        if drive:
            self.drive_hint.setText(
                f"Папка появится в Проводнике как {drive} и будет доступна по пути {drive}\\."
            )
        else:
            self.drive_hint.setText(
                "Сетевой диск не создаётся. Папку можно открыть по UNC-пути в Проводнике."
            )

    def _options_changed(self, *_args) -> None:
        self._update_drive_hint()
        self._store_options()

    def _save_toggled(self, checked: bool) -> None:
        if self._sync_options:
            return
        if not checked and self.auto_check.isChecked():
            self._sync_options = True
            self.auto_check.setChecked(False)
            self._sync_options = False
        self._store_options()

    def _auto_toggled(self, checked: bool) -> None:
        if self._sync_options:
            return
        if checked and self.wizard.password and not self.save_check.isChecked():
            self._sync_options = True
            self.save_check.setChecked(True)
            self._sync_options = False
        self._store_options()

    def _store_options(self) -> None:
        wiz = self.connect_wizard
        wiz.drive = self._current_drive()
        wiz.save_credential = bool(self.save_check.isChecked() and self.save_check.isEnabled())
        wiz.auto_reconnect = bool(self.auto_check.isChecked())
        wiz.update_footer()

    def _sync_option_state(self) -> None:
        # При возврате на страницу сохраняем ранее выбранные параметры.
        wiz = self.connect_wizard
        self._sync_options = True
        if wiz.drive:
            index = self.drive_combo.findData(wiz.drive)
            if index >= 0:
                self.drive_combo.setCurrentIndex(index)
        self._sync_options = False
        self._store_options()

    def next_text(self) -> str:
        return "Подключить"

    def next_enabled(self) -> bool:
        return bool(self.connect_wizard.share is not None and not self._connecting)

    def validate(self) -> bool:
        wiz = self.connect_wizard
        if wiz.share is None or wiz.host_check is None:
            return False
        self._store_options()
        if wiz.auto_reconnect and wiz.password and not wiz.save_credential:
            QMessageBox.information(
                self.wizard,
                "Нужно сохранить пароль",
                "Для автоматического переподключения с паролем отметьте «Сохранить пароль в "
                "Диспетчере учётных данных Windows» или снимите автоматическое переподключение.",
            )
            return False
        return True

    def on_back(self) -> None:
        self._store_options()

    def on_finish(self) -> None:
        wiz = self.connect_wizard
        if not self.validate() or wiz.host_check is None or wiz.share is None:
            return
        self._connecting = True
        wiz.update_footer()
        host = wiz.host_check.ip
        share = wiz.share.name
        unc = f"\\\\{host}\\{share}"
        username = wiz.username
        password = wiz.password
        drive = wiz.drive
        save = wiz.save_credential
        auto = wiz.auto_reconnect

        def success(record) -> None:
            self._connecting = False
            wiz.password = ""
            wiz.password_edit.clear()
            wiz.outcome = record
            wiz.accept()

        def failure(exc) -> None:
            self._connecting = False
            message = exception_text(exc)
            wiz.ctx.journal.operation(
                "share_connect",
                f"Не удалось подключить сетевую папку {unc}",
                result="failed",
                error=message,
                details={"host": host, "share": share, "drive": drive},
            )
            wiz.ctx.state.append_history(
                "share_connect", f"Не подключена папка {unc}", result="failed", error=message
            )
            QMessageBox.warning(wiz, "Не удалось подключиться", message)
            wiz.update_footer()

        run_task(
            wiz,
            lambda: wiz.ctx.connections.connect(
                host,
                share,
                drive=drive,
                username=username,
                password=password,
                save_credential=save,
                auto_reconnect=auto,
                label=wiz.initial_name,
            ),
            on_success=success,
            on_error=failure,
            busy_text="Подключаем сетевую папку и сохраняем параметры…",
            busy_title="Подключение к другому компьютеру",
        )


class ConnectWizard(WizardDialog):
    def __init__(
        self,
        parent,
        ctx,
        *,
        initial_host: str = "",
        initial_name: str = "",
    ) -> None:
        super().__init__(parent, "Мастер подключения к другому компьютеру", width=940, height=800)
        self.ctx = ctx
        self.initial_host = initial_host.strip()
        self.initial_name = initial_name.strip()
        self.host_check = None
        self.host_input = ""
        self.username = ""
        self.password = ""
        self.share: RemoteShare | None = None
        self.shares: list[RemoteShare] = []
        self.shares_signature: tuple[str, str, str] | None = None
        self.shares_attempted: tuple[str, str, str] | None = None
        self.drive = ""
        self.save_credential = False
        self.auto_reconnect = False
        self.host_page = _HostPage(self)
        self.shares_page = _SharesPage(self)
        self.options_page = _OptionsPage(self)
        self.password_edit = self.shares_page.password_edit
        self.add_page(self.host_page)
        self.add_page(self.shares_page)
        self.add_page(self.options_page)
        self.go_to(0)

    def done(self, result: int) -> None:
        self.password = ""
        try:
            self.password_edit.clear()
        except RuntimeError:
            pass
        super().done(result)

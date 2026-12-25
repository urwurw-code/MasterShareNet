"""Мастер публикации и изменения общей папки (3 шага)."""

from __future__ import annotations

import os
import re
import socket
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from mastrnet.config.defaults import (
    DANGEROUS_WRITE_SIDS,
    SHARE_ACCESS_LABELS,
)
from mastrnet.core.errors import ValidationError
from mastrnet.core.models import ShareRecord
from mastrnet.gui.tasks import ensure_admin_for, exception_text, run_task
from mastrnet.gui.widgets import (
    Banner,
    Card,
    SubtleCard,
    button,
    bullets_html,
    label,
)
from mastrnet.gui.wizards.account import LocalAccountDialog
from mastrnet.gui.wizards.base import WizardDialog, WizardPage
from mastrnet.security.validation import (
    validate_publish_folder,
    validate_share_access,
    validate_share_name,
)
from mastrnet.sharing.manager import ShareDraft


def suggest_share_name(folder: str) -> str:
    base = Path(folder).name or "Shared"
    base = re.sub(r"[^\w.-]+", "_", base, flags=re.UNICODE).strip("._- ")
    if not base:
        base = "Shared"
    if not base[0].isalnum():
        base = "Shared_" + base
    if base.endswith("."):
        base = base.rstrip(".")
    return (base[:80] or "Shared")


def _set_invalid(widget: QWidget, invalid: bool) -> None:
    widget.setProperty("invalid", "true" if invalid else "false")
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _leaf(principal: str) -> str:
    return principal.replace("/", "\\").rsplit("\\", 1)[-1].casefold()


class _FolderPage(WizardPage):
    def __init__(self, wizard: "ShareWizard") -> None:
        super().__init__(wizard)
        self.share_wizard = wizard
        self.add_header(
            "Шаг 1 из 3 · Папка и описание",
            "Какую папку предоставить?",
            "Выберите локальную папку, задайте имя сетевого ресурса и, при желании, описание. "
            "Сетевой путь UNC сформируется автоматически.",
        )

        card = Card(margins=(18, 14, 18, 14), spacing=7)
        card.body.addWidget(label("Папка на этом компьютере", "bannerTitle"))
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlaceholderText("Например, C:\\Users\\Имя\\Documents\\Общая")
        self.path_edit.setAccessibleName("Путь к папке для публикации")
        path_row.addWidget(self.path_edit, 1)
        self.browse_button = button("Выбрать папку…", kind="secondary", icon_name="folder-open")
        self.browse_button.clicked.connect(self._browse)
        path_row.addWidget(self.browse_button)
        card.body.addLayout(path_row)
        self.path_hint = label(
            "Системные каталоги Windows, корень диска и корень профиля пользователя публиковать нельзя.",
            "tiny",
            wrap=True,
        )
        card.body.addWidget(self.path_hint)

        card.body.addSpacing(5)
        card.body.addWidget(label("Имя сетевого ресурса", "bannerTitle"))
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(80)
        self.name_edit.setPlaceholderText("Например, Shared")
        self.name_edit.setAccessibleName("Имя сетевого ресурса")
        self.name_edit.textChanged.connect(self._name_changed)
        card.body.addWidget(self.name_edit)
        card.body.addWidget(label("Буквы, цифры, пробелы, точка, дефис, подчёркивание. Имя не должно заканчиваться на «$».", "tiny", wrap=True))
        card.body.addSpacing(5)
        card.body.addWidget(label("Описание (необязательно)", "bannerTitle"))
        self.description_edit = QLineEdit()
        self.description_edit.setMaxLength(256)
        self.description_edit.setPlaceholderText("Например, Документы для работы")
        self.description_edit.setAccessibleName("Описание общей папки")
        self.description_edit.textChanged.connect(self._clear_error)
        card.body.addWidget(self.description_edit)
        self.root.addWidget(card)

        self.unc_card = SubtleCard(margins=(14, 10, 14, 10), spacing=4)
        self.unc_card.body.addWidget(label("Сетевой путь для других компьютеров", "tiny"))
        self.unc_label = label("", "mono", wrap=True, selectable=True)
        self.unc_card.body.addWidget(self.unc_label)
        self.root.addWidget(self.unc_card)
        if wizard.editing is not None:
            self.root.addWidget(
                Banner(
                    "Имя ресурса и папка у существующей публикации не изменяются. Здесь можно "
                    "изменить только описание; разрешения настраиваются на следующем шаге. "
                    "Чтобы опубликовать другую папку, закройте мастер и начните публикацию заново.",
                    tone="info",
                )
            )
        self.error_label = label("", "small", wrap=True)
        self.error_label.setVisible(False)
        self.error_label.setProperty("ui_role", "errorText")
        self.root.addWidget(self.error_label)
        self.root.addStretch(1)

        if wizard.editing is not None:
            self.browse_button.setEnabled(False)
            self.name_edit.setEnabled(False)
            self.path_hint.setText(
                "Папка уже опубликована. Путь и имя зафиксированы, чтобы не нарушить существующие права."
            )

    def _browse(self) -> None:
        start = self.share_wizard._path or QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        selected = QFileDialog.getExistingDirectory(
            self.wizard, "Выберите папку для публикации", start, QFileDialog.Option.ShowDirsOnly
        )
        if selected:
            self.path_edit.setText(selected)
            current_name = self.name_edit.text().strip()
            if not current_name or current_name == getattr(self, "_last_suggestion", ""):
                suggestion = suggest_share_name(selected)
                self.name_edit.setText(suggestion)
                self._last_suggestion = suggestion
            self._clear_error()
            self._update_unc()

    def _name_changed(self, *_args) -> None:
        self._clear_error()
        self._update_unc()

    def _clear_error(self, *_args) -> None:
        self.error_label.setVisible(False)
        _set_invalid(self.path_edit, False)
        _set_invalid(self.name_edit, False)
        _set_invalid(self.description_edit, False)

    def _show_error(self, message: str, field: QLineEdit) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        _set_invalid(field, True)
        field.setFocus()

    def _update_unc(self) -> None:
        name = self.name_edit.text().strip() or "Имя_ресурса"
        self.unc_label.setText(f"\\\\{self.share_wizard.hostname}\\{name}")

    def on_show(self) -> None:
        wiz = self.share_wizard
        self.path_edit.setText(wiz._path)
        self.name_edit.setText(wiz._name)
        self.description_edit.setText(wiz._description)
        if wiz.editing is None:
            self.browse_button.setEnabled(True)
            self.name_edit.setEnabled(True)
        else:
            self.browse_button.setEnabled(False)
            self.name_edit.setEnabled(False)
        self.path_edit.setReadOnly(True)
        self._clear_error()
        self._update_unc()
        self.wizard.update_footer()

    def validate(self) -> bool:
        self._clear_error()
        wiz = self.share_wizard
        path = self.path_edit.text().strip()
        name = self.name_edit.text().strip()
        description = self.description_edit.text().strip()
        try:
            if wiz.editing is None:
                path = validate_publish_folder(path)
                name = validate_share_name(name)
            else:
                path = wiz.editing.path
                name = wiz.editing.name
            if len(description) > 256:
                raise ValidationError("Описание не должно превышать 256 символов.")
        except ValidationError as exc:
            if "папк" in exc.message.casefold() or "каталог" in exc.message.casefold() or "путь" in exc.message.casefold():
                field = self.path_edit
            else:
                field = self.name_edit
            self._show_error(exc.message, field)
            return False
        wiz._path = path
        wiz._name = name
        wiz._description = description
        self.path_edit.setText(path)
        self.name_edit.setText(name)
        self._update_unc()
        return True


class _AccessPage(WizardPage):
    def __init__(self, wizard: "ShareWizard") -> None:
        super().__init__(wizard)
        self.share_wizard = wizard
        self._loading = False
        self._resolving = False
        self._populating = False
        self.add_header(
            "Шаг 2 из 3 · Доступ",
            "Кто и что сможет делать?",
            "Выберите один уровень доступа и отметьте пользователей или группы. Права SMB и "
            "NTFS будут настроены согласованно.",
        )
        self.root.addWidget(
            Banner(
                "Полный доступ и запись не выдаются группе «Все» и группе «Гости». По умолчанию "
                "выбрана только ваша учётная запись с правом чтения. Другие компьютеры должны "
                "входить под учётной записью, существующей на этом компьютере.",
                tone="info",
            )
        )

        access_card = Card(margins=(18, 12, 18, 12), spacing=3)
        access_card.body.addWidget(label("Уровень доступа", "sectionTitle"))
        self.access_group = QButtonGroup(self)
        self.access_group.setExclusive(True)
        self.access_buttons: dict[str, QRadioButton] = {}
        descriptions = {
            "read": "Просмотр, открытие и копирование файлов. Изменять и удалять файлы нельзя.",
            "change": "Просмотр, создание, изменение и удаление файлов, но без изменения разрешений.",
            "full": "Все возможности изменения, включая смену разрешений и владельца. Только для доверенных администраторов.",
        }
        for access in ("read", "change", "full"):
            radio = QRadioButton(SHARE_ACCESS_LABELS[access])
            radio.setProperty("access_value", access)
            self.access_group.addButton(radio)
            self.access_buttons[access] = radio
            radio.toggled.connect(self._access_toggled)
            access_card.body.addWidget(radio)
            desc = label(descriptions[access], "small", wrap=True)
            access_card.body.addWidget(desc)
        self.root.addWidget(access_card)

        users_card = Card(margins=(18, 12, 18, 12), spacing=7)
        users_top = QHBoxLayout()
        users_top.addWidget(label("Кому разрешить доступ", "sectionTitle"), 1)
        self.create_account_button = button("Создать учётную запись…", kind="secondary", icon_name="user")
        self.create_account_button.clicked.connect(self._create_account)
        users_top.addWidget(self.create_account_button)
        self.add_principal_button = button("Другая запись…", kind="ghost", icon_name="plus")
        self.add_principal_button.clicked.connect(self._add_principal)
        users_top.addWidget(self.add_principal_button)
        users_card.body.addLayout(users_top)
        self.users_status = label("Загружаем пользователей и группы…", "small", wrap=True)
        users_card.body.addWidget(self.users_status)
        self.users_list = QListWidget()
        self.users_list.setMinimumHeight(170)
        self.users_list.setAlternatingRowColors(False)
        self.users_list.itemChanged.connect(self._item_changed)
        users_card.body.addWidget(self.users_list)
        users_card.body.addWidget(
            label(
                "Учётная запись для сети создаётся отдельно, без прав администратора. Её пароль "
                "нигде не сохраняется — передайте логин и пароль пользователям доверенных компьютеров.",
                "tiny",
                wrap=True,
            )
        )
        self.root.addWidget(users_card)
        self.error_label = label("", "small", wrap=True)
        self.error_label.setVisible(False)
        self.error_label.setProperty("ui_role", "errorText")
        self.root.addWidget(self.error_label)
        self.root.addStretch(1)

    # ----------------------------------------------------------- loading data
    def _load_principals(self, *, force: bool = False, extra_select: list[str] | None = None) -> None:
        if self._loading:
            return
        wiz = self.share_wizard
        if wiz._principals_data is not None and not force:
            self._populate_list(extra_select=extra_select)
            return
        self._loading = True
        self.users_status.setText("Загружаем пользователей и группы этого компьютера…")
        self.users_list.setEnabled(False)
        self.add_principal_button.setEnabled(False)
        self.create_account_button.setEnabled(False)

        def success(data) -> None:
            self._loading = False
            if wiz._closed:
                return
            wiz._principals_data = data
            if not wiz._selection_initialized:
                wiz._principals = [str(data.get("current_user") or "")]
                wiz._selection_initialized = True
            if extra_select:
                for extra in extra_select:
                    if extra and not any(_leaf(p) == _leaf(extra) for p in wiz._principals):
                        wiz._principals.append(extra)
            self.users_list.setEnabled(True)
            self.add_principal_button.setEnabled(True)
            self.create_account_button.setEnabled(True)
            self._populate_list()

        def failure(exc) -> None:
            self._loading = False
            self.users_list.setEnabled(True)
            self.add_principal_button.setEnabled(True)
            self.create_account_button.setEnabled(True)
            self.users_status.setText("Не удалось загрузить список пользователей: " + exception_text(exc))
            self.toast_or_error("Не удалось загрузить пользователей", exception_text(exc))

        run_task(wiz, lambda: wiz.ctx.list_principals(), on_success=success, on_error=failure)

    def toast_or_error(self, title: str, text: str) -> None:
        QMessageBox.warning(self.wizard, title, text)

    def _user_principal(self, user: dict, data: dict) -> str:
        if user.get("is_current"):
            return str(data.get("current_user") or user.get("name") or "")
        current = str(data.get("current_user") or "")
        prefix = current.rsplit("\\", 1)[0] if "\\" in current else ""
        name = str(user.get("name") or "")
        return f"{prefix}\\{name}" if prefix else name

    def _populate_list(self, extra_select: list[str] | None = None) -> None:
        wiz = self.share_wizard
        data = wiz._principals_data or {}
        if extra_select:
            for extra in extra_select:
                if extra and not any(_leaf(p) == _leaf(extra) for p in wiz._principals):
                    wiz._principals.append(extra)
        self._populating = True
        self.users_list.blockSignals(True)
        self.users_list.clear()
        users = list(data.get("users") or [])
        groups = list(data.get("groups") or [])
        entries: list[dict] = []
        current = next((u for u in users if u.get("is_current")), None)
        if current:
            entries.append({
                "text": f"{current.get('name')}  ·  вы",
                "principal": self._user_principal(current, data),
                "sid": current.get("sid") or data.get("current_sid") or "",
                "kind": "user",
                "tip": "Ваша текущая учётная запись на этом компьютере.",
            })
        for user in users:
            if user.get("is_current"):
                continue
            entries.append({
                "text": f"{user.get('name')}  ·  пользователь",
                "principal": self._user_principal(user, data),
                "sid": user.get("sid") or "",
                "kind": "user",
                "tip": str(user.get("description") or user.get("full_name") or "Локальная учётная запись"),
            })
        well_known_order = {"S-1-1-0": 0, "S-1-5-32-545": 1, "S-1-5-11": 2, "S-1-5-32-546": 3}
        groups.sort(key=lambda g: (well_known_order.get(str(g.get("sid") or ""), 10), str(g.get("name") or "").casefold()))
        for group in groups:
            entries.append({
                "text": f"{group.get('name')}  ·  группа",
                "principal": str(group.get("name") or ""),
                "sid": group.get("sid") or "",
                "kind": "group",
                "tip": str(group.get("description") or "Группа пользователей"),
            })
        # Сохранённые в мастере имена, которых нет в стандартном списке.
        covered = {_leaf(item["principal"]) for item in entries}
        for principal in wiz._principals:
            if _leaf(principal) not in covered:
                entries.append({
                    "text": f"{principal}  ·  добавлено вручную",
                    "principal": principal,
                    "sid": "",
                    "kind": "custom",
                    "tip": "Учётная запись или группа, указанная вручную.",
                })
                covered.add(_leaf(principal))
        for extra in (wiz._custom_principals or []):
            if _leaf(extra.get("name") or "") not in covered:
                entries.append({
                    "text": f"{extra.get('name')}  ·  добавлено вручную",
                    "principal": str(extra.get("name") or ""),
                    "sid": str(extra.get("sid") or ""),
                    "kind": "custom",
                    "tip": "Учётная запись или группа, указанная вручную.",
                })
                covered.add(_leaf(extra.get("name") or ""))
        selected_leaves = {_leaf(p) for p in wiz._principals}
        for entry in entries:
            item = QListWidgetItem(entry["text"])
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            item.setData(Qt.ItemDataRole.UserRole, {
                "principal": entry["principal"], "sid": entry["sid"], "kind": entry["kind"]
            })
            item.setToolTip(entry["tip"])
            item.setCheckState(
                Qt.CheckState.Checked if _leaf(entry["principal"]) in selected_leaves else Qt.CheckState.Unchecked
            )
            self.users_list.addItem(item)
        self.users_list.blockSignals(False)
        self._populating = False
        self._apply_access_selection()
        self._apply_custom_checks()
        self.users_status.setText(
            "Отметьте нужных пользователей или группы. Добавленные вручную записи должны существовать в Windows."
        )
        self.wizard.update_footer()

    def _apply_access_selection(self) -> None:
        wiz = self.share_wizard
        value = wiz._access if wiz._access in self.access_buttons else "read"
        for key, radio in self.access_buttons.items():
            radio.blockSignals(True)
            radio.setChecked(key == value)
            radio.blockSignals(False)

    def _apply_custom_checks(self) -> None:
        # Выбранные вручную имена, не совпавшие по короткому имени, отмечаем как отмеченные.
        wiz = self.share_wizard
        selected_leaves = {_leaf(p) for p in wiz._principals}
        self.users_list.blockSignals(True)
        for index in range(self.users_list.count()):
            item = self.users_list.item(index)
            data = item.data(Qt.ItemDataRole.UserRole) or {}
            if str(data.get("kind")) == "custom" and _leaf(str(data.get("principal") or "")) in selected_leaves:
                item.setCheckState(Qt.CheckState.Checked)
        self.users_list.blockSignals(False)

    def on_show(self) -> None:
        wiz = self.share_wizard
        if wiz._principals_data is None:
            self._load_principals()
        else:
            self._populate_list()

    # -------------------------------------------------------------- handlers
    def _access_toggled(self, checked: bool) -> None:
        if not checked or self._populating:
            return
        self._sync_state()

    def _item_changed(self, _item) -> None:
        if not self._populating:
            self._sync_state()

    def _collect_principals(self) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for index in range(self.users_list.count()):
            item = self.users_list.item(index)
            if item.checkState() != Qt.CheckState.Checked:
                continue
            data = item.data(Qt.ItemDataRole.UserRole) or {}
            principal = str(data.get("principal") or "").strip()
            if principal and principal.casefold() not in seen:
                seen.add(principal.casefold())
                result.append(principal)
        return result

    def _checked_items(self) -> list[dict]:
        result = []
        for index in range(self.users_list.count()):
            item = self.users_list.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                data = item.data(Qt.ItemDataRole.UserRole) or {}
                result.append(dict(data))
        return result

    def _sync_state(self) -> None:
        wiz = self.share_wizard
        access = next((key for key, radio in self.access_buttons.items() if radio.isChecked()), "read")
        try:
            wiz._access = validate_share_access(access)
        except ValidationError:
            wiz._access = "read"
        wiz._principals = self._collect_principals()
        self.error_label.setVisible(False)
        self.wizard.update_footer()

    def _clear_error(self) -> None:
        self.error_label.setVisible(False)

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    def _create_account(self) -> None:
        if self._loading:
            return
        self._sync_state()
        dialog = LocalAccountDialog(self.wizard, self.share_wizard.ctx)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.created_name:
            return
        self._load_principals(force=True, extra_select=[dialog.created_name])
        QMessageBox.information(
            self.wizard,
            "Учётная запись создана",
            f"Локальная учётная запись «{dialog.created_name}» создана без прав администратора "
            "и отмечена в списке. Пароль не сохранён — передайте его пользователям доверенных "
            "компьютеров. Резервная копия создана автоматически.",
        )

    def _add_principal(self) -> None:
        if self._loading or self._resolving:
            return
        text, accepted = QInputDialog.getText(
            self.wizard,
            "Добавить учётную запись или группу",
            "Введите имя пользователя или группы Windows.\n"
            "Примеры: PC-NAME\\User, DOMAIN\\User, DOMAIN\\Domain Users:",
            QLineEdit.EchoMode.Normal,
            "",
        )
        if not accepted or not text.strip():
            return
        text = text.strip()
        wiz = self.share_wizard
        self._resolving = True
        self.add_principal_button.setEnabled(False)
        self.users_status.setText(f"Проверяем учётную запись «{text}»…")

        def success(result) -> None:
            self._resolving = False
            self.add_principal_button.setEnabled(True)
            errors = result.get("errors") or []
            resolved = result.get("resolved") or []
            if errors or not resolved:
                detail = errors[0].get("error") if errors and isinstance(errors[0], dict) else "имя не найдено"
                self.users_status.setText("Учётная запись не найдена. Проверьте имя и повторите.")
                QMessageBox.warning(
                    self.wizard, "Учётная запись не найдена",
                    f"Windows не удалось найти «{text}»: {detail}\n\nПроверьте имя или создайте локальную учётную запись.",
                )
                return
            entry = resolved[0]
            canonical = str(entry.get("name") or text)
            sid = str(entry.get("sid") or "")
            self._sync_state()
            wiz._custom_principals.append({"name": canonical, "sid": sid})
            if not any(_leaf(p) == _leaf(canonical) for p in wiz._principals):
                wiz._principals.append(canonical)
            self._populate_list()
            self._sync_state()

        def failure(exc) -> None:
            self._resolving = False
            self.add_principal_button.setEnabled(True)
            self.users_status.setText("Не удалось проверить учётную запись.")
            QMessageBox.warning(self.wizard, "Ошибка проверки", exception_text(exc))

        run_task(wiz, lambda: wiz.ctx.resolve_principals([text]), on_success=success, on_error=failure)

    def validate(self) -> bool:
        self._sync_state()
        wiz = self.share_wizard
        if self._loading or wiz._principals_data is None:
            self._show_error("Список пользователей ещё загружается. Дождитесь окончания загрузки.")
            return False
        if not wiz._principals:
            self._show_error("Отметьте хотя бы одного пользователя или группу для доступа.")
            return False
        access = wiz._access
        if access != "read":
            forbidden = []
            for data in self._checked_items():
                principal = str(data.get("principal") or "")
                sid = str(data.get("sid") or "")
                if (
                    sid in DANGEROUS_WRITE_SIDS
                    or _leaf(principal) in {"everyone", "все", "guests", "гости", "anonymous logon", "анонимный вход"}
                ):
                    forbidden.append(principal)
            if forbidden:
                self._show_error(
                    "Группе «Все» и группе «Гости» нельзя давать запись или полный доступ. "
                    "Снимите отметку с этих групп или выберите уровень «Только чтение»."
                )
                return False
        self.error_label.setVisible(False)
        return True


class _SharePreviewPage(WizardPage):
    def __init__(self, wizard: "ShareWizard") -> None:
        super().__init__(wizard)
        self.share_wizard = wizard
        self.plan = None
        self.validated_draft: ShareDraft | None = None
        self._loading = False
        self._applying = False
        self._request = 0
        self.add_header(
            "Шаг 3 из 3 · Подтверждение",
            "Проверьте изменения",
            "Показаны SMB- и NTFS-разрешения, которые будут применены. До подтверждения "
            "ничего не изменяется.",
        )
        self.loading_box = SubtleCard(margins=(14, 12, 14, 12), spacing=8)
        self.loading_label = label("Готовим предварительный просмотр…", "muted", wrap=True)
        self.loading_box.body.addWidget(self.loading_label)
        self.loading_bar = QProgressBar()
        self.loading_bar.setRange(0, 0)
        self.loading_bar.setTextVisible(False)
        self.loading_box.body.addWidget(self.loading_bar)
        self.root.addWidget(self.loading_box)
        self.error_banner = Banner("", tone="danger")
        self.error_banner.setVisible(False)
        self.root.addWidget(self.error_banner)
        self.retry_button = button("Повторить", kind="secondary", icon_name="refresh")
        self.retry_button.clicked.connect(self._load_preview)
        self.retry_button.setVisible(False)
        self.root.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignLeft)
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
        changes_box = SubtleCard(margins=(14, 10, 14, 10), spacing=0)
        self.changes_label = label("", "muted", wrap=True)
        self.changes_label.setTextFormat(Qt.TextFormat.RichText)
        self.changes_label.setStyleSheet("font-size: 13px;")
        changes_box.body.addWidget(self.changes_label)
        self.content_layout.addWidget(changes_box)
        self.content_layout.addWidget(label("ОЖИДАЕМЫЙ РЕЗУЛЬТАТ", "step"))
        self.plan_expected = label("", "muted", wrap=True)
        self.content_layout.addWidget(self.plan_expected)
        self.warnings_layout = QVBoxLayout()
        self.warnings_layout.setSpacing(8)
        self.content_layout.addLayout(self.warnings_layout)
        self.confirm_check = QCheckBox("Я ознакомился(ась) с изменениями и подтверждаю их применение")
        self.confirm_check.toggled.connect(self.share_wizard.update_footer)
        self.content_layout.addWidget(self.confirm_check)
        backup = Banner("", tone="info")
        backup.set_title("Резервная копия")
        backup.set_message(
            "Перед изменениями создаётся резервная копия. Если что-то пойдёт не так, "
            "прежние настройки можно вернуть в разделе «Резервные копии»."
        )
        self.content_layout.addWidget(backup)
        self.content.setVisible(False)
        self.root.addWidget(self.content)
        self.root.addStretch(1)

    def on_show(self) -> None:
        if self.plan is None and not self._loading:
            self._load_preview()

    def _draft(self) -> ShareDraft:
        wiz = self.share_wizard
        return ShareDraft(
            name=wiz._name,
            path=wiz._path,
            description=wiz._description,
            access=wiz._access,
            principals=list(wiz._principals),
            editing_name=wiz.editing.name if wiz.editing is not None else "",
        )

    def _load_preview(self) -> None:
        if self._loading or self._applying:
            return
        self._request += 1
        request_id = self._request
        self._loading = True
        self.plan = None
        self.validated_draft = None
        self.error_banner.setVisible(False)
        self.retry_button.setVisible(False)
        self.content.setVisible(False)
        self.loading_box.setVisible(True)
        self.loading_label.setText("Готовим предварительный просмотр…")
        self.share_wizard.update_footer()
        wiz = self.share_wizard
        draft = self._draft()

        def success(result) -> None:
            self._loading = False
            if request_id != self._request or self.wizard._closed:
                return
            validated, plan = result
            self.validated_draft = validated
            self.plan = plan
            self._render_plan(plan)
            self.share_wizard.update_footer()

        def failure(exc) -> None:
            self._loading = False
            if request_id != self._request or self.wizard._closed:
                return
            self.loading_box.setVisible(False)
            self.error_banner.set_tone("danger")
            self.error_banner.set_title("Не удалось подготовить предпросмотр")
            self.error_banner.set_message(exception_text(exc))
            self.error_banner.setVisible(True)
            self.retry_button.setVisible(True)
            self.share_wizard.update_footer()

        run_task(wiz, lambda: wiz.ctx.operations.preview_share_apply(draft), on_success=success, on_error=failure)

    def _render_plan(self, plan) -> None:
        while self.warnings_layout.count():
            item = self.warnings_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.loading_box.setVisible(False)
        self.error_banner.setVisible(False)
        self.retry_button.setVisible(False)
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
        if self.share_wizard.editing is not None:
            return "Сохранить изменения"
        return "Опубликовать папку"

    def next_enabled(self) -> bool:
        return bool(
            self.plan is not None and self.validated_draft is not None
            and self.confirm_check.isChecked() and not self._loading and not self._applying
        )

    def validate(self) -> bool:
        return self.next_enabled()

    def on_back(self) -> None:
        self._request += 1
        self._loading = False
        self.plan = None
        self.validated_draft = None
        self.content.setVisible(False)
        self.loading_box.setVisible(False)
        self.error_banner.setVisible(False)
        self.retry_button.setVisible(False)
        self.confirm_check.setChecked(False)

    def on_finish(self) -> None:
        if not self.next_enabled() or self.validated_draft is None:
            return
        wiz = self.share_wizard
        action_label = "Изменение общего доступа" if wiz.editing is not None else "Публикация общей папки"
        if not ensure_admin_for(wiz, action_label):
            return
        self._applying = True
        wiz.update_footer()
        draft = self.validated_draft

        def success(outcome) -> None:
            self._applying = False
            wiz.outcome = outcome
            wiz.accept()

        def failure(exc) -> None:
            self._applying = False
            QMessageBox.warning(wiz, "Не удалось выполнить операцию", exception_text(exc))
            wiz.update_footer()

        run_task(
            wiz,
            lambda: wiz.ctx.operations.apply_share(draft),
            on_success=success,
            on_error=failure,
            busy_text="Создаём резервную копию, настраиваем SMB- и NTFS-разрешения…",
            busy_title="Публикация общей папки" if wiz.editing is None else "Изменение общего доступа",
        )


class ShareWizard(WizardDialog):
    def __init__(self, parent, ctx, editing: ShareRecord | None = None) -> None:
        title = "Изменение общего доступа" if editing is not None else "Мастер публикации папки"
        super().__init__(parent, title, width=940, height=800)
        self.ctx = ctx
        self.editing = editing
        self.hostname = os.environ.get("COMPUTERNAME") or socket.gethostname()
        self._path = editing.path if editing is not None else ""
        self._name = editing.name if editing is not None else ""
        self._description = editing.description if editing is not None else ""
        self._access = editing.access if editing is not None else "read"
        self._principals = list(editing.principals) if editing is not None else []
        self._principals_data = None
        self._custom_principals: list[dict] = []
        self._selection_initialized = editing is not None
        self.folder_page = _FolderPage(self)
        self.access_page = _AccessPage(self)
        self.preview_page = _SharePreviewPage(self)
        self.add_page(self.folder_page)
        self.add_page(self.access_page)
        self.add_page(self.preview_page)
        self.go_to(0)

"""Диалог создания отдельной локальной учётной записи для сетевого доступа."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
)

from mastrnet.gui.tasks import ensure_admin_for, handle_error, run_task
from mastrnet.gui.widgets import (
    Banner,
    Card,
    IconTile,
    button,
    label,
)
from mastrnet.core.errors import ValidationError
from mastrnet.security.validation import (
    validate_local_username,
    validate_password_strength,
)


class LocalAccountDialog(QDialog):
    def __init__(self, parent, ctx) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.created_name = ""
        self._busy = False
        self._task_runner = None
        self.setWindowTitle("Новая локальная учётная запись")
        self.setModal(True)
        self.setMinimumWidth(590)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 22, 26, 20)
        outer.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(IconTile("user", size=44, icon_size=23))
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label("Учётная запись для сетевого доступа", "sectionTitle", wrap=True))
        titles.addWidget(label("Отдельный логин и пароль для подключения к вашим папкам с других компьютеров.", "muted", wrap=True))
        top.addLayout(titles, 1)
        outer.addLayout(top)

        outer.addWidget(
            Banner(
                "Создаётся обычная локальная учётная запись без прав администратора. Она не "
                "добавляется в группы администраторов. Пароль передаётся Windows и нигде не "
                "сохраняется — ни в файлах, ни в журнале. Срок действия пароля не истекает, "
                "чтобы сетевой доступ не прекратился неожиданно; пароль можно сменить в "
                "управлении учётными записями Windows.",
                tone="info",
            )
        )

        card = Card(margins=(18, 14, 18, 14), spacing=8)
        card.body.addWidget(label("Имя учётной записи", "bannerTitle"))
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("Например, netuser")
        self.username_edit.setMaxLength(20)
        self.username_edit.setAccessibleName("Имя локальной учётной записи")
        self.username_edit.textChanged.connect(self._clear_error)
        card.body.addWidget(self.username_edit)
        card.body.addWidget(label("Латинские или русские буквы, цифры, точка, дефис, подчёркивание. До 20 символов.", "tiny", wrap=True))

        card.body.addSpacing(4)
        card.body.addWidget(label("Пароль", "bannerTitle"))
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("Не менее 10 символов: буквы разного регистра, цифры или знаки")
        self.password_edit.setAccessibleName("Пароль")
        self.password_edit.textChanged.connect(self._clear_error)
        card.body.addWidget(self.password_edit)
        self.show_check = QCheckBox("Показать пароль")
        self.show_check.toggled.connect(self._toggle_echo)
        card.body.addWidget(self.show_check)

        card.body.addWidget(label("Повторите пароль", "bannerTitle"))
        self.confirm_edit = QLineEdit()
        self.confirm_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_edit.setAccessibleName("Подтверждение пароля")
        self.confirm_edit.textChanged.connect(self._clear_error)
        self.confirm_edit.returnPressed.connect(self._create)
        card.body.addWidget(self.confirm_edit)
        self.error_label = label("", "small", wrap=True)
        self.error_label.setVisible(False)
        self.error_label.setProperty("ui_role", "errorText")
        card.body.addWidget(self.error_label)
        outer.addWidget(card)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        bottom.addStretch(1)
        self.cancel_button = button("Отмена", kind="secondary")
        self.cancel_button.clicked.connect(self.reject)
        self.create_button = button("Создать учётную запись", kind="primary", icon_name="user")
        self.create_button.clicked.connect(self._create)
        bottom.addWidget(self.cancel_button)
        bottom.addWidget(self.create_button)
        outer.addLayout(bottom)
        self.username_edit.setFocus()

    def _toggle_echo(self, checked: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        self.password_edit.setEchoMode(mode)
        self.confirm_edit.setEchoMode(mode)

    def _clear_error(self, *_args) -> None:
        self.error_label.setVisible(False)
        for edit in (self.username_edit, self.password_edit, self.confirm_edit):
            edit.setProperty("invalid", "false")
            self._repolish(edit)

    @staticmethod
    def _repolish(widget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()

    def _show_error(self, text: str, field: QLineEdit | None = None) -> None:
        self.error_label.setText(text)
        self.error_label.setVisible(True)
        if field is not None:
            field.setProperty("invalid", "true")
            self._repolish(field)
            field.setFocus()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.create_button.setEnabled(not busy)
        self.cancel_button.setEnabled(not busy)
        self.username_edit.setEnabled(not busy)
        self.password_edit.setEnabled(not busy)
        self.confirm_edit.setEnabled(not busy)
        self.show_check.setEnabled(not busy)

    def _create(self) -> None:
        if self._busy:
            return
        try:
            username = validate_local_username(self.username_edit.text())
            validate_password_strength(username, self.password_edit.text())
        except ValidationError as exc:
            target = self.username_edit if "учётной записи" in exc.message or "учётную запись" in exc.message else self.password_edit
            self._show_error(exc.message, target)
            return
        if self.password_edit.text() != self.confirm_edit.text():
            self._show_error("Пароли не совпадают. Введите одинаковый пароль в оба поля.", self.confirm_edit)
            return
        self._clear_error()
        if not ensure_admin_for(self, "Создание локальной учётной записи"):
            return
        password = self.password_edit.text()
        self._set_busy(True)

        def success(outcome) -> None:
            self._set_busy(False)
            self.created_name = username
            self.password_edit.clear()
            self.confirm_edit.clear()
            self.accept()

        def failure(exc) -> None:
            self._set_busy(False)
            self._show_error(getattr(exc, "message", str(exc)))

        run_task(
            self,
            lambda: self.ctx.operations.create_network_account(username, password),
            on_success=success,
            on_error=failure,
            busy_text="Создаём локальную учётную запись без прав администратора…",
            busy_title="Создание учётной записи",
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        self.password_edit.clear()
        self.confirm_edit.clear()
        super().closeEvent(event)

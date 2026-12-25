"""Страница «Мои папки»: список опубликованных ресурсов и действия с ними."""

from __future__ import annotations

import os
import socket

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

from mastrnet.config.defaults import SHARE_ACCESS_LABELS
from mastrnet.gui.pages.base import BasePage
from mastrnet.gui.tasks import ensure_admin_for, handle_error, run_task
from mastrnet.gui.widgets import (
    Badge,
    Banner,
    Card,
    ConfirmPreviewDialog,
    EmptyState,
    PageHeading,
    button,
    copy_to_clipboard,
    icon_button,
    label,
)
from mastrnet.sharing.manager import ShareDraft


class SharesPage(BasePage):
    def __init__(self, ctx, main_window) -> None:
        super().__init__(ctx, main_window)
        self.records = []
        self._task_runner = None
        self._testing = False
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
                "Мои папки",
                "Предоставьте свои папки другим компьютерам. Права SMB и NTFS настраиваются "
                "согласованно, а папка никогда не удаляется при закрытии общего доступа.",
            ),
            1,
        )
        self.refresh_button = icon_button("refresh", tooltip="Обновить список папок")
        self.refresh_button.clicked.connect(self._reload)
        header.addWidget(self.refresh_button, 0, Qt.AlignmentFlag.AlignTop)
        self.publish_button = button("Опубликовать папку", kind="primary", icon_name="plus")
        self.publish_button.clicked.connect(self.start_new_share)
        header.addWidget(self.publish_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        root.addWidget(
            Banner(
                "Для каждой папки программа настраивает и сетевой ресурс SMB, и NTFS-разрешения. "
                "По умолчанию выбирается только чтение для вашей учётной записи; полный доступ "
                "всем пользователям не выдаётся. Перед изменениями создаётся резервная копия.",
                tone="info",
                title="Два уровня защиты доступа",
            )
        )
        self.error_banner = Banner("", tone="danger")
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        # ----------------------------------------------------- table / empty
        self.stack = QStackedWidget()
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Сетевой ресурс", "Доступ", "Папка", "Пользователи"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.setMinimumHeight(210)
        self.stack.addWidget(self.table)

        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.setSpacing(4)
        empty_layout.addWidget(
            EmptyState(
                "folder-open",
                "Пока нет опубликованных папок",
                "Выберите папку, укажите пользователей и уровень доступа — мастер сделает "
                "остальное. Для других компьютеров папка будет доступна по сетевому пути UNC.",
            )
        )
        self.empty_button = button("Опубликовать первую папку", kind="primary", icon_name="plus")
        self.empty_button.clicked.connect(self.start_new_share)
        empty_layout.addWidget(self.empty_button, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(14)
        self.stack.addWidget(empty)
        root.addWidget(self.stack, 1)

        # ---------------------------------------------------- selected details
        self.detail_card = Card()
        detail_top = QHBoxLayout()
        detail_top.addWidget(label("Выбранный ресурс", "sectionTitle"))
        detail_top.addStretch(1)
        self.access_badge = Badge("", "neutral")
        detail_top.addWidget(self.access_badge)
        self.detail_card.body.addLayout(detail_top)

        unc_row = QHBoxLayout()
        unc_row.setSpacing(8)
        unc_row.addWidget(label("Сетевой путь", "muted"))
        self.unc_label = label("", "mono", selectable=True, wrap=True)
        unc_row.addWidget(self.unc_label, 1)
        self.copy_button = icon_button("copy", tooltip="Копировать сетевой путь")
        self.copy_button.clicked.connect(self._copy_unc)
        unc_row.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignTop)
        self.detail_card.body.addLayout(unc_row)

        self.detail_summary = label("", "muted", wrap=True, selectable=True)
        self.detail_card.body.addWidget(self.detail_summary)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.test_button = button("Проверить доступность", kind="secondary", icon_name="check-circle")
        self.test_button.clicked.connect(self._test_selected)
        self.edit_button = button("Изменить", kind="secondary", icon_name="edit")
        self.edit_button.clicked.connect(self._edit_selected)
        self.remove_button = button("Удалить общий доступ", kind="danger", icon_name="trash")
        self.remove_button.clicked.connect(self._remove_selected)
        actions.addWidget(self.test_button)
        actions.addWidget(self.edit_button)
        actions.addStretch(1)
        actions.addWidget(self.remove_button)
        self.detail_card.body.addLayout(actions)
        self.test_result = Banner("", tone="info")
        self.test_result.setVisible(False)
        self.detail_card.body.addWidget(self.test_result)
        root.addWidget(self.detail_card)
        root.addStretch(1)
        self.detail_card.setVisible(False)

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _hostname() -> str:
        return os.environ.get("COMPUTERNAME") or socket.gethostname()

    def _selected_record(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.records):
            return self.records[row]
        return None

    def _reload(self) -> None:
        previous_name = self._selected_record().name if self._selected_record() else ""
        self.records = sorted(
            self.ctx.state.managed_share_list(), key=lambda r: r.name.casefold()
        )
        self.error_banner.setVisible(False)
        if not self.records:
            self.stack.setCurrentIndex(1)
            self.detail_card.setVisible(False)
            self.stack.setMinimumHeight(280)
            return
        self.stack.setCurrentIndex(0)
        self.stack.setMinimumHeight(220)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.records))
        for row, record in enumerate(self.records):
            name_item = QTableWidgetItem(record.name)
            name_item.setToolTip(record.name)
            access_item = QTableWidgetItem(SHARE_ACCESS_LABELS.get(record.access, record.access))
            path_item = QTableWidgetItem(record.path)
            path_item.setToolTip(record.path)
            users_item = QTableWidgetItem(", ".join(record.principals))
            users_item.setToolTip("\n".join(record.principals))
            for column, item in enumerate((name_item, access_item, path_item, users_item)):
                if column == 0:
                    font = item.font()
                    font.setWeight(font.Weight.DemiBold)
                    item.setFont(font)
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        select_row = 0
        for row, record in enumerate(self.records):
            if record.name == previous_name:
                select_row = row
                break
        self.table.selectRow(select_row)
        self._update_detail()

    def _selection_changed(self) -> None:
        self.test_result.setVisible(False)
        self._update_detail()

    def _update_detail(self) -> None:
        record = self._selected_record()
        if record is None:
            self.detail_card.setVisible(False)
            return
        self.detail_card.setVisible(True)
        self.access_badge.set_state(SHARE_ACCESS_LABELS.get(record.access, record.access), "info")
        unc = self.ctx.share_manager.unc_for(record, self._hostname())
        self.unc_label.setText(unc)
        parts = [f"Папка: {record.path}"]
        if record.description:
            parts.append(f"Описание: {record.description}")
        parts.append("Пользователи: " + ", ".join(record.principals))
        self.detail_summary.setText("\n".join(parts))

    # --------------------------------------------------------------- refresh
    def refresh(self) -> None:
        self._reload()

    # --------------------------------------------------------------- actions
    def start_new_share(self) -> None:
        from mastrnet.gui.wizards import ShareWizard

        wizard = ShareWizard(self, self.ctx)
        if wizard.exec() == QDialog.DialogCode.Accepted and wizard.outcome is not None:
            self._after_change(wizard.outcome)

    def _edit_selected(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        from mastrnet.gui.wizards import ShareWizard

        wizard = ShareWizard(self, self.ctx, editing=record)
        if wizard.exec() == QDialog.DialogCode.Accepted and wizard.outcome is not None:
            self._after_change(wizard.outcome)

    def _after_change(self, outcome) -> None:
        self.toast("Готово", outcome.message, "success", duration=5500)
        warnings = list(getattr(outcome, "warnings", []) or [])
        if warnings:
            self.main.show_toast("Обратите внимание", warnings[0], "warning", duration=6500)
        self._reload()
        self.main.refresh_header(force=True)

    def _copy_unc(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        unc = self.ctx.share_manager.unc_for(record, self._hostname())
        copy_to_clipboard(unc)
        self.toast("Путь скопирован", unc, "success", duration=3000)

    def _test_selected(self) -> None:
        record = self._selected_record()
        if record is None or self._testing:
            return
        self._testing = True
        self.test_button.setEnabled(False)
        self.test_result.set_tone("info")
        self.test_result.set_title("Проверяем доступность…")
        self.test_result.set_message("Windows пытается открыть сетевой путь с локального компьютера.")
        self.test_result.setVisible(True)

        def success(result) -> None:
            if result.get("accessible") and result.get("path_exists"):
                self.test_result.set_tone("success")
                self.test_result.set_title("Ресурс доступен")
                self.test_result.set_message(
                    f"{result.get('unc') or self.ctx.share_manager.unc_for(record, self._hostname())} "
                    "открывается по локальному UNC-пути. Проверьте доступ и с другого компьютера."
                )
                self.toast("Ресурс доступен", record.name, "success")
            elif not result.get("exists"):
                self.test_result.set_tone("danger")
                self.test_result.set_title("Ресурс не найден в Windows")
                self.test_result.set_message(
                    "Общий доступ был удалён вне программы. Закройте устаревшую запись и опубликуйте папку снова."
                )
                self.toast("Ресурс не найден", record.name, "danger")
            elif not result.get("path_exists"):
                self.test_result.set_tone("danger")
                self.test_result.set_title("Папка ресурса не найдена")
                self.test_result.set_message("Папка была перемещена или удалена. Верните её на место или измените публикацию.")
                self.toast("Папка не найдена", record.path, "danger")
            else:
                detail = str(result.get("error") or "").strip()
                self.test_result.set_tone("warning")
                self.test_result.set_title("Ресурс создан, но локальная проверка не открыла его")
                self.test_result.set_message(
                    "Это может быть связано с правами, службой Server или брандмауэром. "
                    + (detail or "Проверьте раздел «Диагностика» и повторите проверку с другого компьютера.")
                )
                self.toast("Нужна проверка", "Локальный UNC-путь не открылся.", "warning")

        def failed(exc) -> None:
            self.test_result.set_tone("danger")
            self.test_result.set_title("Не удалось проверить ресурс")
            self.test_result.set_message(getattr(exc, "message", str(exc)))
            self.toast("Ошибка проверки", getattr(exc, "message", str(exc)), "danger")

        def finished() -> None:
            self._testing = False
            self.test_button.setEnabled(True)

        run_task(
            self,
            lambda: self.ctx.operations.test_share(record.name),
            on_success=success,
            on_error=failed,
            on_finished=finished,
        )

    def _remove_selected(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        try:
            plan = self.ctx.operations.preview_share_remove(record.name)
        except Exception as exc:
            handle_error(self, exc, action="Удаление общего доступа")
            return
        dialog = ConfirmPreviewDialog(self, plan)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if not ensure_admin_for(self, "Удаление общего доступа"):
            return
        run_task(
            self,
            lambda: self.ctx.operations.remove_share(record.name),
            on_success=self._after_change,
            on_error=lambda exc: handle_error(self, exc, action="Удаление общего доступа"),
            busy_text="Закрываем общий доступ и возвращаем прежние права NTFS…",
            busy_title="Удаление общего доступа",
        )

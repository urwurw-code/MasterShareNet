"""Страница «Резервные копии»: копии, восстановление, JSON и история изменений."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from mastrnet.gui import theme as theme_module
from mastrnet.gui.pages.base import BasePage
from mastrnet.gui.tasks import ensure_admin_for, handle_error, run_task
from mastrnet.gui.widgets import (
    Banner,
    Card,
    ConfirmPreviewDialog,
    PageHeading,
    button,
    format_datetime,
    label,
)


class BackupsPage(BasePage):
    def __init__(self, ctx, main_window) -> None:
        super().__init__(ctx, main_window)
        self.backups: list[dict] = []
        self._task_runner = None
        self._build()
        self._reload()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 28)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.addWidget(
            PageHeading(
                "Резервные копии",
                "Перед каждым изменением автоматически создаётся копия. Здесь можно "
                "восстановить прежние настройки, экспортировать или импортировать "
                "конфигурацию в JSON.",
            ),
            1,
        )
        self.create_button = button("Создать копию", kind="primary", icon_name="save")
        self.create_button.clicked.connect(self._create_backup)
        header.addWidget(self.create_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        root.addWidget(
            Banner(
                "Копия сохраняет сетевые параметры, состояние служб, сетевой профиль, параметры "
                "общего доступа, брандмауэр, опубликованные программой папки и их разрешения. "
                "Пароли не сохраняются. При восстановлении возвращаются только настройки, "
                "которые изменяет программа; IP-адреса и DNS не переписываются, чтобы не "
                "разорвать соединение.",
                tone="info",
                title="Что сохраняется и что восстанавливается",
            )
        )
        self.error_banner = Banner("", tone="danger")
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        main_row = QHBoxLayout()
        main_row.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(8)
        list_title = QHBoxLayout()
        list_title.addWidget(label("Сохранённые копии", "sectionTitle"))
        list_title.addStretch(1)
        self.refresh_button = button("Обновить", kind="ghost", icon_name="refresh")
        self.refresh_button.clicked.connect(self._reload)
        list_title.addWidget(self.refresh_button)
        left.addLayout(list_title)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Дата и время", "Описание", "Папок"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.setMinimumHeight(250)
        left.addWidget(self.table)
        main_row.addLayout(left, 3)

        self.detail_card = Card()
        self.detail_title = label("Выберите копию", "cardTitle", wrap=True)
        self.detail_card.body.addWidget(self.detail_title)
        self.detail_meta = label("", "small", wrap=True, selectable=True)
        self.detail_card.body.addWidget(self.detail_meta)
        self.detail_body = label("", "muted", wrap=True, selectable=True)
        self.detail_card.body.addWidget(self.detail_body)
        self.detail_body.setSizePolicy(self.detail_body.sizePolicy().horizontalPolicy(), self.detail_body.sizePolicy().verticalPolicy())
        self.detail_card.body.addStretch(1)
        self.restore_button = button("Восстановить настройки", kind="primary", icon_name="refresh")
        self.restore_button.clicked.connect(self._restore_selected)
        self.restore_button.setEnabled(False)
        self.export_button = button("Экспорт в JSON", kind="secondary", icon_name="download")
        self.export_button.clicked.connect(self._export_selected)
        self.export_button.setEnabled(False)
        self.detail_card.body.addWidget(self.restore_button)
        self.detail_card.body.addWidget(self.export_button)
        main_row.addWidget(self.detail_card, 2)
        root.addLayout(main_row)

        # --------------------------------------------------------- JSON controls
        json_card = Card(margins=(16, 10, 16, 10), spacing=8)
        json_row = QHBoxLayout()
        json_row.setSpacing(8)
        json_row.addWidget(label("Конфигурация в JSON", "bannerTitle"))
        json_row.addStretch(1)
        self.export_current_button = button("Экспортировать текущую", kind="secondary", icon_name="upload")
        self.export_current_button.clicked.connect(self._export_current)
        self.import_button = button("Импортировать файл…", kind="secondary", icon_name="download")
        self.import_button.clicked.connect(self._import_config)
        json_row.addWidget(self.export_current_button)
        json_row.addWidget(self.import_button)
        json_card.body.addLayout(json_row)
        root.addWidget(json_card)

        # --------------------------------------------------------------- history
        history_title = label("История изменений", "sectionTitle")
        root.addWidget(history_title)
        self.history_table = QTableWidget(0, 4)
        self.history_table.setHorizontalHeaderLabels(
            ["Дата и время", "Операция", "Результат", "Резервная копия"]
        )
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.setShowGrid(False)
        self.history_table.setAlternatingRowColors(True)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.verticalHeader().setDefaultSectionSize(38)
        self.history_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.history_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.setMinimumHeight(180)
        root.addWidget(self.history_table)
        root.addStretch(1)

    # --------------------------------------------------------------- helpers
    def refresh(self) -> None:
        self._reload()

    def _selected_id(self) -> str | None:
        row = self.table.currentRow()
        if 0 <= row < len(self.backups):
            return str(self.backups[row].get("id") or "")
        return None

    def _reload(self, select_id: str | None = None) -> None:
        try:
            self.backups = self.ctx.list_backups()
        except Exception as exc:
            self.error_banner.set_tone("danger")
            self.error_banner.set_title("Не удалось получить список резервных копий")
            self.error_banner.set_message(getattr(exc, "message", str(exc)))
            self.error_banner.setVisible(True)
            self.backups = []
        self.error_banner.setVisible(False) if self.backups else None
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.backups))
        for row, item in enumerate(self.backups):
            values = [
                format_datetime(str(item.get("created_at") or "")),
                str(item.get("description") or "Резервная копия"),
                str(item.get("managed_count", 0)),
            ]
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                self.table.setItem(row, column, cell)
        self.table.blockSignals(False)
        if not self.backups:
            self._selection_changed()
        else:
            wanted = 0
            if select_id:
                for row, item in enumerate(self.backups):
                    if str(item.get("id")) == select_id:
                        wanted = row
                        break
            self.table.selectRow(wanted)
            self._selection_changed()
        self._load_history()

    def _selection_changed(self) -> None:
        backup_id = self._selected_id()
        if not backup_id:
            self.detail_title.setText("Резервных копий пока нет")
            self.detail_meta.setText(
                "Нажмите «Создать копию» или выполните любое изменение — копия создастся автоматически."
            )
            self.detail_body.setText("")
            self.restore_button.setEnabled(False)
            self.export_button.setEnabled(False)
            return
        try:
            data = self.ctx.backup.load(backup_id)
        except Exception as exc:
            self.detail_title.setText("Не удалось прочитать копию")
            self.detail_meta.setText(getattr(exc, "message", str(exc)))
            self.detail_body.setText("")
            self.restore_button.setEnabled(False)
            self.export_button.setEnabled(False)
            return
        self.detail_title.setText(str(data.get("description") or "Резервная копия"))
        self.detail_meta.setText(
            f"{format_datetime(str(data.get('created_at') or ''))}\n"
            f"Компьютер: {data.get('computer') or '—'}\n"
            f"ID: {backup_id}"
        )
        adapters = data.get("adapters") or []
        managed = data.get("managed_shares") or []
        services = data.get("services") or {}
        accounts = data.get("created_accounts") or []
        lines = [
            f"Профиль сети: {', '.join(str(a.get('network_category') or '—') for a in adapters) or '—'}",
            f"Служб в копии: {len(services)} · правил брандмауэра: {len((data.get('firewall') or {}).get('group_rules') or []) + len((data.get('firewall') or {}).get('own_rules') or [])}",
            "Опубликованные программой папки: " + (", ".join(str(m.get('name')) for m in managed) if managed else "нет"),
            f"Учётные записи программы: {len(accounts)}",
            "Пароли в копии не хранятся.",
        ]
        self.detail_body.setText("\n".join(lines))
        self.restore_button.setEnabled(True)
        self.export_button.setEnabled(True)

    def _load_history(self) -> None:
        history = list(reversed(self.ctx.state.history()))[:40]
        colors = theme_module.colors()
        self.history_table.setRowCount(len(history))
        for row, item in enumerate(history):
            result = str(item.get("result") or "")
            labels = {"success": "Успешно", "failed": "Ошибка", "warning": "Предупреждение"}
            values = [
                format_datetime(str(item.get("timestamp") or "")),
                str(item.get("summary") or item.get("action") or ""),
                labels.get(result, result or "—"),
                str(item.get("backup_id") or "—"),
            ]
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if column == 2:
                    cell.setForeground(
                        QColor(colors["success"] if result == "success" else colors["danger"] if result == "failed" else colors["warning"])
                    )
                self.history_table.setItem(row, column, cell)

    # --------------------------------------------------------------- actions
    def _create_backup(self) -> None:
        def success(outcome) -> None:
            self.toast("Резервная копия создана", outcome.message, "success", 5000)
            self._reload(select_id=outcome.backup_id)

        run_task(
            self,
            lambda: self.ctx.operations.create_backup("Ручная резервная копия"),
            on_success=success,
            on_error=lambda exc: handle_error(self, exc, action="Создание резервной копии"),
            busy_text="Сохраняем параметры сети, служб, брандмауэра и общих папок…",
            busy_title="Создание резервной копии",
        )

    def _restore_selected(self) -> None:
        backup_id = self._selected_id()
        if not backup_id:
            return
        try:
            plan = self.ctx.operations.preview_restore_backup(backup_id)
        except Exception as exc:
            handle_error(self, exc, action="Восстановление настроек")
            return
        dialog = ConfirmPreviewDialog(self, plan)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if not ensure_admin_for(self, "Восстановление настроек"):
            return

        def success(outcome) -> None:
            self.toast(
                "Настройки восстановлены",
                "Рекомендуется повторить диагностику сети. Страховочная копия сохранена в списке.",
                "success",
                6000,
            )
            if outcome.warnings:
                self.main.show_toast("Обратите внимание", outcome.warnings[0], "warning", 6500)
            self.main.refresh_header(force=True)
            self._reload(select_id=outcome.backup_id or backup_id)

        run_task(
            self,
            lambda: self.ctx.operations.restore_backup(backup_id),
            on_success=success,
            on_error=lambda exc: handle_error(self, exc, action="Восстановление настроек"),
            busy_text="Создаём страховочную копию и восстанавливаем настройки…",
            busy_title="Восстановление настроек",
        )

    def _default_documents_dir(self) -> str:
        location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        return location or str(Path.home())

    def _export_selected(self) -> None:
        backup_id = self._selected_id()
        if not backup_id:
            return
        default = str(Path(self._default_documents_dir()) / f"mastrnet-backup-{backup_id}.json")
        path, _selected = QFileDialog.getSaveFileName(
            self, "Экспорт резервной копии в JSON", default, "JSON (*.json)"
        )
        if not path:
            return

        def success(result_path) -> None:
            self.toast("Копия экспортирована", str(result_path), "success", 5500)
            self._load_history()

        run_task(
            self,
            lambda: self.ctx.operations.export_backup(backup_id, path),
            on_success=success,
            on_error=lambda exc: handle_error(self, exc, action="Экспорт резервной копии"),
            busy_text="Записываем JSON-файл…",
            busy_title="Экспорт резервной копии",
        )

    def _export_current(self) -> None:
        default = str(Path(self._default_documents_dir()) / "mastrnet-config.json")
        path, _selected = QFileDialog.getSaveFileName(
            self, "Экспорт текущей конфигурации", default, "JSON (*.json)"
        )
        if not path:
            return

        def success(result_path) -> None:
            self.toast("Конфигурация экспортирована", str(result_path), "success", 5500)
            self._load_history()

        run_task(
            self,
            lambda: self.ctx.operations.export_current(path),
            on_success=success,
            on_error=lambda exc: handle_error(self, exc, action="Экспорт конфигурации"),
            busy_text="Собираем текущую конфигурацию и записываем JSON…",
            busy_title="Экспорт конфигурации",
        )

    def _import_config(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self, "Импорт конфигурации JSON", self._default_documents_dir(), "JSON (*.json)"
        )
        if not path:
            return

        def success(meta) -> None:
            backup_id = str(meta.get("id") or "")
            self.toast(
                "Конфигурация импортирована",
                "Копия добавлена в список. Проверьте её описание и нажмите «Восстановить настройки».",
                "success",
                6500,
            )
            self._reload(select_id=backup_id)

        run_task(
            self,
            lambda: self.ctx.operations.import_backup(path),
            on_success=success,
            on_error=lambda exc: handle_error(self, exc, action="Импорт конфигурации"),
            busy_text="Проверяем JSON и добавляем копию в список…",
            busy_title="Импорт конфигурации",
        )

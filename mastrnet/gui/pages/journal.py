"""Страница «Журнал событий»: фильтр, подробности и экспорт в TXT/LOG."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from mastrnet.gui import theme as theme_module
from mastrnet.gui.pages.base import BasePage
from mastrnet.gui.tasks import handle_error, run_task
from mastrnet.gui.widgets import (
    Banner,
    Card,
    PageHeading,
    button,
    format_datetime,
    label,
)


RESULT_LABELS = {
    "success": "Успешно",
    "failed": "Ошибка",
    "warning": "Предупреждение",
    "info": "Информация",
}


class JournalPage(BasePage):
    def __init__(self, ctx, main_window) -> None:
        super().__init__(ctx, main_window)
        self.filtered: list = []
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
                "Журнал событий",
                "Дата и время, выполненная операция, изменённые параметры, результат и текст "
                "ошибки. Пароли и другие секреты в журнал не записываются.",
            ),
            1,
        )
        self.export_txt_button = button("Экспорт TXT", kind="secondary", icon_name="download")
        self.export_txt_button.clicked.connect(lambda: self._export("txt"))
        self.export_log_button = button("Экспорт LOG", kind="secondary", icon_name="download")
        self.export_log_button.clicked.connect(lambda: self._export("log"))
        header.addWidget(self.export_txt_button, 0, Qt.AlignmentFlag.AlignTop)
        header.addWidget(self.export_log_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        filters = QHBoxLayout()
        filters.setSpacing(10)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск по операциям, изменениям и ошибкам…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_filter)
        filters.addWidget(self.search_edit, 1)
        self.result_combo = QComboBox()
        self.result_combo.addItem("Все результаты", "all")
        self.result_combo.addItem("Успешные", "success")
        self.result_combo.addItem("Ошибки", "failed")
        self.result_combo.addItem("Предупреждения", "warning")
        self.result_combo.addItem("Информационные", "info")
        self.result_combo.setMinimumWidth(190)
        self.result_combo.currentIndexChanged.connect(self._apply_filter)
        filters.addWidget(self.result_combo)
        self.refresh_button = button("Обновить", kind="ghost", icon_name="refresh")
        self.refresh_button.clicked.connect(self._reload)
        filters.addWidget(self.refresh_button)
        root.addLayout(filters)
        self.count_label = label("", "small")
        root.addWidget(self.count_label)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Дата и время", "Операция", "Результат", "Описание", "Ошибка"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.setMinimumHeight(290)
        root.addWidget(self.table, 1)

        self.detail_card = Card()
        detail_top = QHBoxLayout()
        detail_top.addWidget(label("Подробности события", "sectionTitle"))
        detail_top.addStretch(1)
        self.detail_time = label("", "small")
        detail_top.addWidget(self.detail_time)
        self.detail_card.body.addLayout(detail_top)
        self.detail_title = label("Выберите событие в таблице", "cardTitle", wrap=True, selectable=True)
        self.detail_card.body.addWidget(self.detail_title)
        self.detail_summary = label("", "muted", wrap=True, selectable=True)
        self.detail_card.body.addWidget(self.detail_summary)
        self.detail_changes = label("", "", wrap=True, selectable=True)
        self.detail_card.body.addWidget(self.detail_changes)
        self.detail_error = label("", "", wrap=True, selectable=True)
        self.detail_error.setProperty("ui_role", "errorText")
        self.detail_card.body.addWidget(self.detail_error)
        self.detail_json = QPlainTextEdit()
        self.detail_json.setReadOnly(True)
        self.detail_json.setMaximumHeight(110)
        self.detail_json.setPlaceholderText("Дополнительные данные события")
        self.detail_card.body.addWidget(self.detail_json)
        root.addWidget(self.detail_card)
        root.addStretch(1)

    # ---------------------------------------------------------------- data
    def refresh(self) -> None:
        self._reload()

    def on_journal_event(self, event) -> None:
        current = self._selected_event()
        self._reload(select_event_id=current.event_id if current else None)

    def _reload(self, select_event_id: str | None = None) -> None:
        events = list(reversed(self.ctx.journal.events()))
        by_id = {event.event_id: event for event in events}
        self.all_events = events
        self._apply_filter(select_event_id=select_event_id)

    def _apply_filter(self, *_args, select_event_id: str | None = None) -> None:
        if not hasattr(self, "all_events"):
            return
        previous = select_event_id
        if previous is None:
            selected = self._selected_event()
            previous = selected.event_id if selected else None
        query = self.search_edit.text().strip().casefold()
        wanted_result = self.result_combo.currentData() or "all"
        filtered = []
        for event in self.all_events:
            if wanted_result != "all" and event.result != wanted_result:
                continue
            if query:
                blob = " ".join(
                    [event.action, event.summary, event.error, *event.changes, event.result, event.level]
                ).casefold()
                if query not in blob:
                    continue
            filtered.append(event)
        self.filtered = filtered
        self.count_label.setText(
            f"Показано событий: {len(filtered)} из {len(self.all_events)}"
        )
        colors = theme_module.colors()
        self.table.blockSignals(True)
        self.table.setRowCount(len(filtered))
        for row, event in enumerate(filtered):
            values = [
                format_datetime(event.timestamp),
                event.action,
                RESULT_LABELS.get(event.result, event.result),
                event.summary,
                event.error or "—",
            ]
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if column == 2:
                    cell.setForeground(
                        QColor(
                            colors["success"]
                            if event.result == "success"
                            else colors["danger"]
                            if event.result == "failed"
                            else colors["warning"]
                            if event.result == "warning"
                            else colors["muted"]
                        )
                    )
                self.table.setItem(row, column, cell)
        self.table.blockSignals(False)
        if not filtered:
            self.table.clearSelection()
            self._show_event(None)
            return
        row_to_select = 0
        if previous:
            for row, event in enumerate(filtered):
                if event.event_id == previous:
                    row_to_select = row
                    break
        self.table.selectRow(row_to_select)
        self._show_event(filtered[row_to_select])

    def _selected_event(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.filtered):
            return self.filtered[row]
        return None

    def _selection_changed(self) -> None:
        self._show_event(self._selected_event())

    def _show_event(self, event) -> None:
        if event is None:
            self.detail_time.setText("")
            self.detail_title.setText("Выберите событие в таблице")
            self.detail_summary.setText("")
            self.detail_changes.setText("")
            self.detail_error.setText("")
            self.detail_json.setPlainText("")
            return
        self.detail_time.setText(format_datetime(event.timestamp))
        self.detail_title.setText(f"{event.action} · {RESULT_LABELS.get(event.result, event.result)}")
        self.detail_summary.setText(event.summary)
        changes_text = "\n".join("• " + change for change in event.changes)
        self.detail_changes.setText(("Изменения:\n" + changes_text) if changes_text else "")
        self.detail_error.setText(("Ошибка: " + event.error) if event.error else "")
        self.detail_json.setPlainText(
            json.dumps(event.details, ensure_ascii=False, indent=2) if event.details else ""
        )

    # ---------------------------------------------------------------- export
    def _export(self, fmt: str) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        directory = location or str(Path.home())
        default = str(Path(directory) / f"mastrnet-journal-{stamp}.{fmt}")
        file_filter = "Текстовый файл (*.txt)" if fmt == "txt" else "Файл журнала (*.log)"
        path, _selected = QFileDialog.getSaveFileName(self, f"Экспорт журнала в {fmt.upper()}", default, file_filter)
        if not path:
            return

        def work():
            result_path = self.ctx.journal.export(path, fmt)
            self.ctx.journal.info(
                "journal_export",
                f"Журнал экспортирован в {fmt.upper()}",
                result="success",
                details={"file": str(result_path), "format": fmt},
            )
            return result_path

        def success(result_path) -> None:
            self.toast("Журнал экспортирован", str(result_path), "success", 5500)
            self._reload()

        run_task(
            self,
            work,
            on_success=success,
            on_error=lambda exc: handle_error(self, exc, action="Экспорт журнала"),
            busy_text="Формируем файл журнала…",
            busy_title="Экспорт журнала",
        )

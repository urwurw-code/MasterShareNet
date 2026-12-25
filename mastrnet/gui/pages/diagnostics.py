"""Страница «Диагностика сети»: проблемы, причины, рекомендации и исправления."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from mastrnet.core.models import DiagnosticFinding
from mastrnet.gui.pages.base import BasePage
from mastrnet.gui.tasks import ensure_admin_for, handle_error, run_task
from mastrnet.gui.widgets import (
    Badge,
    Banner,
    Card,
    ConfirmPreviewDialog,
    PageHeading,
    button,
    icon_label,
    label,
)


SEVERITY_META = {
    "critical": ("danger", "x-circle", "Критично"),
    "warning": ("warning", "alert-triangle", "Важно"),
    "ok": ("success", "check-circle", "Норма"),
    "info": ("info", "info", "Информация"),
}


class FindingCard(QFrame):
    """Карточка проблемы с причиной, рекомендацией и кнопкой исправления."""

    def __init__(self, finding: DiagnosticFinding, on_fix, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.finding = finding
        self.setProperty("ui_role", "card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(9)
        top = QHBoxLayout()
        top.setSpacing(10)
        tone, icon_name, text = SEVERITY_META.get(finding.severity, SEVERITY_META["warning"])
        top.addWidget(icon_label(icon_name, tone=tone, size=22), 0, Qt.AlignmentFlag.AlignTop)
        title = label(finding.title, "cardTitle", wrap=True)
        top.addWidget(title, 1)
        top.addWidget(Badge(text, tone), 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)
        if finding.evidence:
            evidence = label(finding.evidence, "small", wrap=True, selectable=True)
            evidence.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(evidence)

        def add_block(caption: str, text: str) -> None:
            if not text:
                return
            cap = label(caption, "tiny")
            font = cap.font()
            from PySide6.QtGui import QFont
            font.setWeight(QFont.Weight.DemiBold)
            cap.setFont(font)
            layout.addWidget(cap)
            value = label(text, "muted", wrap=True, selectable=True)
            layout.addWidget(value)

        add_block("ПРИЧИНА", finding.cause)
        add_block("КАК ИСПРАВИТЬ", finding.recommendation)
        if finding.details:
            add_block("ПОДРОБНОСТИ", "\n".join(finding.details))
        footer = QHBoxLayout()
        footer.addStretch(1)
        fix = button("Исправить автоматически", kind="primary", icon_name="sparkles")
        if finding.fix_action:
            fix.setToolTip("Показать изменения и выполнить исправление после подтверждения")
            fix.clicked.connect(lambda: on_fix(finding))
        else:
            fix.setEnabled(False)
            fix.setToolTip(
                "Для этой проблемы автоматическое исправление не предусмотрено. "
                "Выполните рекомендацию вручную."
            )
        footer.addWidget(fix)
        layout.addLayout(footer)


class DiagnosticsPage(BasePage):
    def __init__(self, ctx, main_window) -> None:
        super().__init__(ctx, main_window)
        self.report = None
        self._running = False
        self._task_runner = None
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 28)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.addWidget(
            PageHeading(
                "Диагностика сети",
                "Автоматическая проверка подключения, адресации, служб, SMB, сетевого "
                "обнаружения и брандмауэра. Диагностика сама ничего не меняет.",
            ),
            1,
        )
        self.run_button = button("Проверить снова", kind="primary", icon_name="refresh")
        self.run_button.clicked.connect(lambda: self._run_diagnostics(manual=True))
        header.addWidget(self.run_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        root.addWidget(
            Banner(
                "Каждое исправление сначала показывает, что и зачем будет изменено. Без вашего "
                "подтверждения ничего не выполняется. Перед исправлением автоматически создаётся "
                "резервная копия, а брандмауэр Windows целиком не отключается.",
                tone="info",
            )
        )

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_total, self.stat_total_value = self._stat("Проверок", "—", "neutral")
        self.stat_critical, self.stat_critical_value = self._stat("Критических", "—", "danger")
        self.stat_warning, self.stat_warning_value = self._stat("Предупреждений", "—", "warning")
        for card in (self.stat_total, self.stat_critical, self.stat_warning):
            stats.addWidget(card, 1)
        root.addLayout(stats)

        self.error_banner = Banner("", tone="danger")
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        self.results_title = label("Результаты проверки", "sectionTitle")
        root.addWidget(self.results_title)
        self.results_layout = QVBoxLayout()
        self.results_layout.setSpacing(10)
        root.addLayout(self.results_layout)
        self.placeholder = label(
            "Проверяем параметры компьютера. Это может занять несколько секунд…",
            "muted",
            wrap=True,
        )
        self.results_layout.addWidget(self.placeholder)
        root.addStretch(1)

    @staticmethod
    def _stat(title: str, value: str, tone: str) -> tuple[QFrame, object]:
        card = Card(margins=(18, 12, 18, 12), spacing=2)
        top = QHBoxLayout()
        top.addWidget(label(title, "small"))
        top.addStretch(1)
        card.body.addLayout(top)
        value_label = label(value, "sectionTitle")
        font = value_label.font()
        font.setPointSizeF(19)
        value_label.setFont(font)
        card.body.addWidget(value_label)
        return card, value_label

    # --------------------------------------------------------------- lifecycle
    def refresh(self) -> None:
        if not self._running:
            self._run_diagnostics(manual=False)

    def _clear_results(self) -> None:
        while self.results_layout.count():
            item = self.results_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            else:
                child = item.layout()
                if child is not None:
                    while child.count():
                        sub = child.takeAt(0)
                        if sub.widget() is not None:
                            sub.widget().deleteLater()

    def _run_diagnostics(self, *, manual: bool = False) -> None:
        if self._running:
            return
        self._running = True
        self.run_button.setEnabled(False)
        self.error_banner.setVisible(False)
        if self.report is None:
            self.results_title.setText("Результаты проверки")

        def work():
            return self.ctx.diagnostics.run(
                peers=self.ctx.last_hosts,
                include_events=True,
                collect_peers=True,
            )

        def success(report) -> None:
            self.report = report
            self._render_report()
            if manual:
                problems = len(report.problems)
                if problems:
                    self.toast("Проверка завершена", f"Найдено проблем: {problems}.", "warning")
                else:
                    self.toast("Проверка завершена", "Проблем не обнаружено.", "success")

        def failed(exc) -> None:
            self.error_banner.set_tone("danger")
            self.error_banner.set_title("Не удалось выполнить диагностику")
            self.error_banner.set_message(getattr(exc, "message", str(exc)))
            self.error_banner.setVisible(True)
            self._clear_results()
            self.placeholder = label(
                "Проверка не выполнена. Исправьте ошибку и нажмите «Проверить снова».",
                "muted",
                wrap=True,
            )
            self.results_layout.addWidget(self.placeholder)
            self.toast("Ошибка диагностики", getattr(exc, "message", str(exc)), "danger")

        def finished() -> None:
            self._running = False
            self.run_button.setEnabled(True)

        run_task(
            self,
            work,
            on_success=success,
            on_error=failed,
            on_finished=finished,
            busy_text="Проверяем подключение, адресацию, службы, SMB, сетевое обнаружение и брандмауэр…",
            busy_title="Диагностика сети",
        )

    # ------------------------------------------------------------------ render
    def _render_report(self) -> None:
        report = self.report
        if report is None:
            return
        findings = report.findings
        problems = [f for f in findings if f.is_problem]
        healthy = [f for f in findings if not f.is_problem]
        self.stat_total_value.setText(str(len(findings)))
        self.stat_critical_value.setText(str(report.critical_count))
        self.stat_warning_value.setText(str(report.warning_count))
        self.results_title.setText("Результаты проверки")
        self._clear_results()

        if not problems:
            self.results_layout.addWidget(
                Banner(
                    "Все проверенные параметры в порядке. Если доступ к папкам всё ещё не работает, "
                    "проверьте сетевое обнаружение, общий доступ и учётные записи на другом компьютере.",
                    tone="success",
                    title="Проблем не обнаружено",
                )
            )
        else:
            self.results_layout.addWidget(
                label(
                    f"Требуют внимания: {len(problems)}. Исправляйте по одному — после каждого "
                    "исправления диагностика запустится снова.",
                    "muted",
                    wrap=True,
                )
            )
            for finding in problems:
                self.results_layout.addWidget(FindingCard(finding, self._fix_finding))

        if healthy:
            spacer = QWidget()
            spacer.setFixedHeight(4)
            self.results_layout.addWidget(spacer)
            self.results_layout.addWidget(
                label(f"Остальные проверки · {len(healthy)}", "sectionTitle")
            )
            card = Card(margins=(8, 6, 8, 6), spacing=0)
            for index, finding in enumerate(healthy):
                if index:
                    line = QFrame()
                    line.setProperty("ui_role", "separator")
                    line.setFixedHeight(1)
                    card.body.addWidget(line)
                card.body.addWidget(self._healthy_row(finding))
            self.results_layout.addWidget(card)

    def _healthy_row(self, finding: DiagnosticFinding) -> QWidget:
        tone, icon_name, text = SEVERITY_META.get(finding.severity, SEVERITY_META["ok"])
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)
        layout.addWidget(icon_label(icon_name, tone=tone, size=18), 0, Qt.AlignmentFlag.AlignTop)
        text_box = QVBoxLayout()
        text_box.setSpacing(1)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(label(finding.title, "bannerTitle", wrap=True), 1)
        title_row.addWidget(Badge(text, tone), 0, Qt.AlignmentFlag.AlignTop)
        text_box.addLayout(title_row)
        if finding.evidence:
            text_box.addWidget(label(finding.evidence, "small", wrap=True, selectable=True))
        if finding.recommendation:
            text_box.addWidget(label("Рекомендация: " + finding.recommendation, "small", wrap=True))
        layout.addLayout(text_box, 1)
        return row

    # -------------------------------------------------------------------- fix
    def _fix_finding(self, finding: DiagnosticFinding) -> None:
        if not finding.fix_action:
            return
        adapter_index = self.report.adapter.interface_index if self.report and self.report.adapter else None
        run_task(
            self,
            lambda: self.ctx.operations.preview_fix(finding.fix_action, adapter_index),
            on_success=lambda plan: self._confirm_and_apply(finding, plan, adapter_index),
            on_error=lambda exc: handle_error(self, exc, action="Автоматическое исправление"),
            busy_text="Готовим предварительный просмотр исправления…",
            busy_title="Подготовка исправления",
        )

    def _confirm_and_apply(self, finding: DiagnosticFinding, plan, adapter_index) -> None:
        dialog = ConfirmPreviewDialog(self, plan)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if not ensure_admin_for(self, plan.title):
            return

        def success(outcome) -> None:
            self.toast("Исправление выполнено", outcome.message, "success", duration=5000)
            if outcome.warnings:
                self.main.show_toast("Обратите внимание", outcome.warnings[0], "warning", 6000)
            self.main.refresh_header(force=True)
            # on_finished текущей задачи сбросит _running уже после success-callback.
            QTimer.singleShot(0, lambda: self._run_diagnostics(manual=False))

        def failed(exc) -> None:
            handle_error(self, exc, action=plan.title)
            self.main.refresh_header(force=True)

        run_task(
            self,
            lambda: self.ctx.operations.apply_fix(finding.fix_action, adapter_index),
            on_success=success,
            on_error=failed,
            busy_text="Создаём резервную копию и применяем исправление…",
            busy_title=plan.title,
        )

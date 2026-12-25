"""Главная страница: три больших действия и краткая сводка состояния."""

from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from mastrnet.gui import icons
from mastrnet.gui.pages.base import BasePage
from mastrnet.gui.readiness import build_readiness
from mastrnet.gui.tasks import get_runner, handle_error
from mastrnet.gui.widgets import (
    ActionCard,
    Badge,
    Card,
    IconTile,
    PageHeading,
    ValueRow,
    button,
    format_datetime,
    icon_label,
    label,
)


class HomePage(BasePage):
    def __init__(self, ctx, main_window) -> None:
        super().__init__(ctx, main_window)
        self.inspection = None
        self._loading = False
        self._task_runner = None
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 20, 30, 28)
        root.setSpacing(18)

        # ------------------------------------------------------------ hero
        hero = QHBoxLayout()
        hero.setSpacing(24)
        hero_left = QVBoxLayout()
        hero_left.setSpacing(10)
        hero_left.addWidget(label("ДОБРО ПОЖАЛОВАТЬ", "step"))
        title = label("Сеть между компьютерами — просто", "heroTitle", wrap=True)
        hero_left.addWidget(title)
        subtitle = label(
            "Настройте обмен файлами между компьютерами Windows за несколько шагов. "
            "«Мастер сети» проверит параметры, покажет будущие изменения и сделает "
            "нужное только после вашего подтверждения.",
            "subtitle",
            wrap=True,
        )
        subtitle.setMaximumWidth(680)
        hero_left.addWidget(subtitle)
        trust_row = QHBoxLayout()
        trust_row.setSpacing(8)
        trust_row.addWidget(Badge("Только после подтверждения", "success"))
        trust_row.addWidget(Badge("Резервная копия перед изменениями", "info"))
        trust_row.addWidget(Badge("Без SMBv1", "neutral"))
        trust_row.addStretch(1)
        hero_left.addSpacing(2)
        hero_left.addLayout(trust_row)
        hero.addLayout(hero_left, 1)

        # --------------------------------------------------- network summary
        self.net_card = Card(margins=(18, 16, 18, 16), spacing=10)
        self.net_card.setFixedWidth(318)
        card_top = QHBoxLayout()
        card_top.setSpacing(10)
        card_top.addWidget(IconTile("wifi", size=40, icon_size=21))
        net_titles = QVBoxLayout()
        net_titles.setSpacing(1)
        net_titles.addWidget(label("Этот компьютер", "cardTitle"))
        net_titles.addWidget(label("Текущее сетевое подключение", "tiny"))
        card_top.addLayout(net_titles, 1)
        self.net_card.body.addLayout(card_top)
        self.host_row = ValueRow("Компьютер", "…")
        self.ip_row = ValueRow("IP-адрес", "…")
        self.profile_row = ValueRow("Профиль сети", "…")
        self.net_card.body.addWidget(self.host_row)
        self.net_card.body.addWidget(self.ip_row)
        self.net_card.body.addWidget(self.profile_row)
        diag_link = button("Открыть диагностику", kind="link", icon_name="pulse")
        diag_link.clicked.connect(lambda: self.main.navigate("diagnostics"))
        self.net_card.body.addWidget(diag_link, 0, Qt.AlignmentFlag.AlignLeft)
        hero.addWidget(self.net_card, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(hero)

        # -------------------------------------------------- three big actions
        cards_row = QHBoxLayout()
        cards_row.setSpacing(16)
        self.card_setup = ActionCard(
            "Настроить этот компьютер",
            "Включить сетевое обнаружение, общий доступ к файлам и принтерам, "
            "нужные правила брандмауэра и частный профиль сети.",
            "monitor",
            "Мастер настройки · 2 шага",
        )
        self.card_connect = ActionCard(
            "Подключиться к другому компьютеру",
            "Найти компьютер в сети, выбрать общую папку, ввести логин и пароль "
            "и подключить её как сетевой диск.",
            "link",
            "Мастер подключения · 3 шага",
        )
        self.card_share = ActionCard(
            "Предоставить свои папки",
            "Открыть доступ к выбранной папке для конкретных пользователей — "
            "с согласованными правами SMB и NTFS.",
            "folder-share",
            "Мастер публикации · 3 шага",
        )
        for card in (self.card_setup, self.card_connect, self.card_share):
            cards_row.addWidget(card, 1)
        self.card_setup.clicked.connect(self._start_computer)
        self.card_connect.clicked.connect(self._start_connect)
        self.card_share.clicked.connect(self._start_share)
        root.addLayout(cards_row)

        # ------------------------------------------------- readiness + activity
        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        self.readiness_card = Card()
        readiness_header = QHBoxLayout()
        readiness_header.addWidget(label("Готовность к обмену файлами", "sectionTitle"))
        readiness_header.addStretch(1)
        self.readiness_badge = Badge("Проверяем…", "neutral")
        readiness_header.addWidget(self.readiness_badge)
        self.readiness_card.body.addLayout(readiness_header)
        self.readiness_body = QVBoxLayout()
        self.readiness_body.setSpacing(7)
        self.readiness_card.body.addLayout(self.readiness_body)
        self.readiness_placeholder = label(
            "Получаем сведения о сети и службах Windows…", "muted", wrap=True
        )
        self.readiness_body.addWidget(self.readiness_placeholder)
        check_all = button("Проверить всё и исправить", kind="link", icon_name="pulse")
        check_all.clicked.connect(lambda: self.main.navigate("diagnostics"))
        self.readiness_card.body.addWidget(check_all, 0, Qt.AlignmentFlag.AlignLeft)
        bottom.addWidget(self.readiness_card, 3)

        self.activity_card = Card()
        activity_header = QHBoxLayout()
        activity_header.addWidget(label("Последние операции", "sectionTitle"))
        activity_header.addStretch(1)
        all_log = button("Весь журнал", kind="link")
        all_log.clicked.connect(lambda: self.main.navigate("journal"))
        activity_header.addWidget(all_log)
        self.activity_card.body.addLayout(activity_header)
        self.activity_body = QVBoxLayout()
        self.activity_body.setSpacing(9)
        self.activity_card.body.addLayout(self.activity_body)
        self.activity_card.body.addStretch(1)
        bottom.addWidget(self.activity_card, 2)
        root.addLayout(bottom)
        root.addStretch(1)

        self._render_activity()

    # ------------------------------------------------------------- navigation
    def _start_computer(self) -> None:
        self.main.navigate("computer")
        page = self.main.pages.get("computer")
        if page is not None:
            QTimer.singleShot(80, page.start_setup_wizard)

    def _start_connect(self) -> None:
        self.main.navigate("connect")
        page = self.main.pages.get("connect")
        if page is not None:
            QTimer.singleShot(80, page.start_connect_wizard)

    def _start_share(self) -> None:
        self.main.navigate("shares")
        page = self.main.pages.get("shares")
        if page is not None:
            QTimer.singleShot(80, page.start_new_share)

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        self._load_status()
        self._render_activity()

    def _load_status(self) -> None:
        if self._loading:
            return
        self._loading = True
        self._set_readiness_message("Получаем сведения о сети и службах Windows…", "Проверяем…", "neutral")
        runner = get_runner(self)
        runner.run(
            lambda: self.ctx.inspector.inspect(use_cache=True),
            self._on_status,
            self._on_status_error,
            self._on_status_finished,
        )

    def _on_status_finished(self) -> None:
        self._loading = False

    def _on_status_error(self, exc: Exception) -> None:
        self._set_readiness_message(
            "Не удалось получить состояние сети. Откройте раздел «Диагностика» и повторите проверку.",
            "Нет данных",
            "warning",
        )
        self.profile_row.set_value("—")

    def _set_readiness_message(self, text: str, badge_text: str, badge_tone: str) -> None:
        while self.readiness_body.count():
            item = self.readiness_body.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.readiness_placeholder = label(text, "muted", wrap=True)
        self.readiness_body.addWidget(self.readiness_placeholder)
        self.readiness_badge.set_state(badge_text, badge_tone)

    def _on_status(self, inspection) -> None:
        self.inspection = inspection
        adapter = inspection.primary_adapter
        hostname = inspection.hostname or os.environ.get("COMPUTERNAME", "Компьютер")
        self.host_row.set_value(hostname)
        if adapter is None:
            self.ip_row.set_value("нет подключения")
            self.profile_row.set_value("—")
        else:
            self.ip_row.set_value(adapter.ipv4 or "нет IPv4")
            self.profile_row.set_value(adapter.network_label.replace(" сеть", ""))
        self._render_readiness()

    def _render_readiness(self) -> None:
        while self.readiness_body.count():
            item = self.readiness_body.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        items = build_readiness(self.inspection)
        if not items:
            self.readiness_placeholder = label("Не удалось получить сведения о готовности.", "muted", wrap=True)
            self.readiness_body.addWidget(self.readiness_placeholder)
            self.readiness_badge.set_state("Нет данных", "warning")
            return
        ready_count = sum(1 for item in items if item.ready)
        if ready_count == len(items):
            self.readiness_badge.set_state("Всё готово", "success")
        elif ready_count >= 2:
            self.readiness_badge.set_state(f"Готово {ready_count} из {len(items)}", "warning")
        else:
            self.readiness_badge.set_state("Нужна настройка", "warning")
        for item in items:
            self.readiness_body.addWidget(self._readiness_row(item))

    def _readiness_row(self, item) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(10)
        layout.addWidget(
            icon_label("check-circle" if item.ready else "alert-triangle",
                       tone="success" if item.ready else "warning", size=18)
        )
        text_box = QVBoxLayout()
        text_box.setSpacing(1)
        text_box.addWidget(label(item.title, "bannerTitle", wrap=True))
        detail = label(item.detail, "tiny", wrap=True)
        text_box.addWidget(detail)
        layout.addLayout(text_box, 1)
        layout.addWidget(Badge("Готово" if item.ready else "Настроить", "ok" if item.ready else "warning"))
        if item.hint:
            row.setToolTip(item.hint)
        return row

    def _render_activity(self) -> None:
        while self.activity_body.count():
            item = self.activity_body.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        events = list(reversed(self.ctx.journal.events(limit=3)))
        # Первое событие — запуск программы; показываем последние полезные действия.
        useful = [e for e in events if e.action != "startup"]
        if not useful:
            useful = events
        if not useful:
            self.activity_body.addWidget(
                label("Здесь появятся выполненные операции и результаты проверок.", "muted", wrap=True)
            )
            return
        for event in useful:
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(9)
            if event.result == "failed":
                icon_name, tone = "x-circle", "danger"
            elif event.result == "warning":
                icon_name, tone = "alert-triangle", "warning"
            elif event.result == "success":
                icon_name, tone = "check-circle", "success"
            else:
                icon_name, tone = "info", "info"
            layout.addWidget(icon_label(icon_name, tone=tone, size=17), 0, Qt.AlignmentFlag.AlignTop)
            text_box = QVBoxLayout()
            text_box.setSpacing(1)
            summary = label(event.summary, "", wrap=True)
            summary.setToolTip(event.summary)
            text_box.addWidget(summary)
            time_label = label(format_datetime(event.timestamp), "tiny")
            text_box.addWidget(time_label)
            layout.addLayout(text_box, 1)
            self.activity_body.addWidget(row)

    def on_journal_event(self, event) -> None:
        if hasattr(self, "activity_body"):
            self._render_activity()

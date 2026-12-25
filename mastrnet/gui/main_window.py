"""Главное окно «Мастер сети»: боковая панель, шапка, страницы и журнал."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mastrnet import APP_NAME, APP_VERSION
from mastrnet.config.defaults import PAGE_TITLES
from mastrnet.config.paths import icon_file
from mastrnet.gui import icons
from mastrnet.gui import theme as theme_module
from mastrnet.gui.tasks import ensure_admin_for, get_runner
from mastrnet.gui.widgets import (
    ToastManager,
    button,
    format_datetime,
    icon_button,
    icon_label,
    label,
)


class _JournalBridge(QObject):
    event = Signal(object)


class MainWindow(QMainWindow):
    def __init__(self, ctx, *, page_key: str | None = None) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(APP_NAME)
        if icon_file().is_file():
            self.setWindowIcon(QIcon(str(icon_file())))
        else:
            self.setWindowIcon(QIcon(icons.logo_pixmap(64)))
        self.setMinimumSize(1120, 720)
        self.resize(ctx.settings.window_width, ctx.settings.window_height)
        self._task_runner = None
        self._theme_switching = False
        self._header_loading = False
        self._header_time = 0.0
        self._header_ok = False
        self.inspection = None
        self._startup_events_seen = {e.event_id for e in ctx.journal.events(limit=1)}
        self.pages: dict[str, QWidget] = {}
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        self._build_ui()
        self.toast_manager = ToastManager(self)
        self._journal_bridge = _JournalBridge(self)
        self._journal_bridge.event.connect(self._on_journal_event)
        self.ctx.journal.subscribe(self._journal_callback)
        self._build_pages()
        self._update_last_event_label()
        valid_keys = {key for key, _title, _icon in PAGE_TITLES}
        start = page_key or self.ctx.settings.last_page or "home"
        if start not in valid_keys:
            start = "home"
        self.navigate(start)
        QTimer.singleShot(40, lambda: self.refresh_header(force=True))

    # ------------------------------------------------------------------ UI build
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("AppRoot")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ---------------------------------------------------------- sidebar
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(236)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 18, 14, 14)
        side.setSpacing(3)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(9)
        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(40))
        logo.setFixedSize(40, 40)
        brand_row.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_text.addWidget(label("Мастер сети", "brand"))
        brand_text.addWidget(label("Windows Network Master", "brandSub"))
        brand_row.addLayout(brand_text, 1)
        side.addLayout(brand_row)
        side.addSpacing(16)

        for key, title, icon_name in PAGE_TITLES:
            btn = QPushButton(title)
            btn.setProperty("kind", "nav")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIconSize(QSize(20, 20))
            btn.setFixedHeight(42)
            btn.setIcon(icons.icon(icon_name, tone="muted", size=20))
            btn.setAccessibleName(title)
            self._nav_group.addButton(btn)
            self.nav_buttons[key] = btn
            btn.clicked.connect(lambda _checked=False, page=key: self.navigate(page))
            side.addWidget(btn)
        self._nav_icons = {key: icon_name for key, _title, icon_name in PAGE_TITLES}
        side.addStretch(1)

        # нижний блок: тема и версия
        self.theme_button = QPushButton()
        self.theme_button.setProperty("kind", "ghost")
        self.theme_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_button.setFixedHeight(38)
        self.theme_button.setIconSize(QSize(18, 18))
        self.theme_button.setStyleSheet("text-align: left; padding-left: 10px;")
        self.theme_button.clicked.connect(self._toggle_theme)
        side.addWidget(self.theme_button)
        version = label(f"Версия {APP_VERSION} · Windows 10/11 x64", "tiny", wrap=True)
        side.addWidget(version)
        layout.addWidget(sidebar)

        # ------------------------------------------------------------ right
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._build_header())

        self.content_stack = QStackedWidget()
        self.content_stack.setObjectName("ContentStack")
        right_layout.addWidget(self.content_stack, 1)

        # нижняя строка с последним событием журнала
        bottom = QWidget()
        bottom_layout = QHBoxLayout(bottom)
        bottom_layout.setContentsMargins(30, 4, 24, 10)
        bottom_layout.setSpacing(8)
        self.last_event_icon = QLabel()
        self.last_event_icon.setFixedSize(16, 16)
        bottom_layout.addWidget(self.last_event_icon)
        self.last_event_label = label("", "small")
        self.last_event_label.setSizePolicy(
            self.last_event_label.sizePolicy().horizontalPolicy(),
            self.last_event_label.sizePolicy().verticalPolicy(),
        )
        bottom_layout.addWidget(self.last_event_label, 1)
        self.open_journal_link = button("Журнал событий", kind="link")
        self.open_journal_link.clicked.connect(lambda: self.navigate("journal"))
        bottom_layout.addWidget(self.open_journal_link)
        right_layout.addWidget(bottom)
        layout.addWidget(right, 1)
        self._update_theme_button()

    def _build_header(self) -> QWidget:
        header = QWidget()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(72)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(28, 12, 24, 8)
        layout.setSpacing(16)

        # индикатор сети
        self.network_chip = QFrame()
        self.network_chip.setProperty("ui_role", "subtleCard")
        chip_layout = QHBoxLayout(self.network_chip)
        chip_layout.setContentsMargins(11, 7, 12, 7)
        chip_layout.setSpacing(8)
        self.network_dot = QLabel("●")
        self.network_dot.setStyleSheet("font-size: 13px; color: #8A8A8A; background: transparent;")
        chip_layout.addWidget(self.network_dot)
        self.net_status_label = label("Проверяем сеть…", "small")
        chip_layout.addWidget(self.net_status_label)
        layout.addWidget(self.network_chip)
        layout.addStretch(1)

        host_box = QVBoxLayout()
        host_box.setSpacing(0)
        host_box.addWidget(label("КОМПЬЮТЕР", "tiny"))
        self.header_host = label("—", "value")
        self.header_host.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        host_box.addWidget(self.header_host)
        layout.addLayout(host_box)

        ip_box = QVBoxLayout()
        ip_box.setSpacing(0)
        ip_box.addWidget(label("IP-АДРЕС", "tiny"))
        self.header_ip = label("—", "value")
        self.header_ip.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ip_box.addWidget(self.header_ip)
        layout.addLayout(ip_box)

        self.admin_button = QPushButton("Права администратора")
        self.admin_button.setProperty("kind", "chip")
        self.admin_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.admin_button.setIconSize(QSize(17, 17))
        self.admin_button.clicked.connect(self._admin_clicked)
        layout.addWidget(self.admin_button)
        self._update_admin_chip()
        return header

    def _build_pages(self) -> None:
        from mastrnet.gui.pages.backups import BackupsPage
        from mastrnet.gui.pages.computer import ComputerPage
        from mastrnet.gui.pages.connect import ConnectPage
        from mastrnet.gui.pages.diagnostics import DiagnosticsPage
        from mastrnet.gui.pages.home import HomePage
        from mastrnet.gui.pages.journal import JournalPage
        from mastrnet.gui.pages.search import SearchPage
        from mastrnet.gui.pages.shares import SharesPage

        classes = {
            "home": HomePage,
            "computer": ComputerPage,
            "shares": SharesPage,
            "connect": ConnectPage,
            "search": SearchPage,
            "diagnostics": DiagnosticsPage,
            "backups": BackupsPage,
            "journal": JournalPage,
        }
        self._page_index: dict[str, int] = {}
        for key, _title, _icon in PAGE_TITLES:
            page = classes[key](self.ctx, self)
            self.pages[key] = page
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self._page_index[key] = self.content_stack.addWidget(scroll)

    # ----------------------------------------------------------------- header
    def refresh_header(self, *, force: bool = False) -> None:
        if self._header_loading:
            return
        if not force and self._header_ok and (time.monotonic() - self._header_time) < 4.0:
            return
        self._header_loading = True
        self.ctx.refresh_admin()
        self._update_admin_chip()

        def success(inspection) -> None:
            self.inspection = inspection
            self._header_ok = True
            self._header_time = time.monotonic()
            self._apply_header(inspection)

        def failure(exc) -> None:
            self._header_ok = False
            c = theme_module.colors()
            self.network_dot.setStyleSheet(f"font-size: 13px; color: {c['danger']}; background: transparent;")
            self.net_status_label.setText("Нет данных о сети")
            self.header_host.setText("—")
            self.header_ip.setText("—")

        def finished() -> None:
            self._header_loading = False

        get_runner(self).run(
            lambda: self.ctx.inspector.inspect(use_cache=False),
            success,
            failure,
            finished,
        )

    def _apply_header(self, inspection) -> None:
        c = theme_module.colors()
        adapter = inspection.primary_adapter
        self.header_host.setText(inspection.hostname or "—")
        self._update_admin_chip()
        if adapter is None or not adapter.is_up:
            color, status, ip = c["danger"], "Нет подключения", "—"
        elif not adapter.ipv4:
            color, status, ip = c["warning"], "Сеть без IPv4-адреса", "—"
        elif adapter.network_category == "Public":
            color, status, ip = c["warning"], "Сеть активна · общедоступный профиль", adapter.ipv4
        elif adapter.network_category == "Private":
            color, status, ip = c["success"], "Сеть активна · частный профиль", adapter.ipv4
        elif adapter.network_category == "DomainAuthenticated":
            color, status, ip = c["success"], "Сеть активна · доменная", adapter.ipv4
        else:
            color, status, ip = c["warning"], "Сеть активна · профиль не определён", adapter.ipv4
        self.network_dot.setStyleSheet(f"font-size: 13px; color: {color}; background: transparent;")
        self.net_status_label.setText(status)
        self.network_chip.setToolTip(f"{adapter.name}: {status}" if adapter else status)
        self.header_ip.setText(ip)

    def _update_admin_chip(self) -> None:
        admin = self.ctx.is_admin
        self.admin_button.setText("Администратор" if admin else "Обычные права")
        self.admin_button.setIcon(
            icons.icon("shield-check" if admin else "shield-alert", tone="success" if admin else "warning", size=17)
        )
        self.admin_button.setToolTip(
            "Программа запущена с правами администратора: системные изменения доступны."
            if admin
            else "Программа запущена без прав администратора. Для системных изменений потребуется подтверждение UAC и перезапуск."
        )

    def _admin_clicked(self) -> None:
        if self.ctx.is_admin:
            self.show_toast("Права администратора уже есть", "Системные изменения доступны.", "info", 3500)
            return
        ensure_admin_for(self, "Запуск с правами администратора")

    def _update_theme_button(self) -> None:
        dark = theme_module.current_theme() == "dark"
        self.theme_button.setText("Светлая тема" if dark else "Тёмная тема")
        self.theme_button.setIcon(icons.icon("sun" if dark else "moon", tone="muted", size=18))
        self.theme_button.setToolTip(
            "Переключить тему оформления на светлую" if dark else "Переключить тему оформления на тёмную"
        )

    def _toggle_theme(self) -> None:
        if self._theme_switching:
            return
        new_theme = "dark" if theme_module.current_theme() == "light" else "light"
        settings = self.ctx.settings
        settings.theme = new_theme
        settings.last_page = self._current_key if hasattr(self, "_current_key") else "home"
        settings.window_width = max(1120, self.width())
        settings.window_height = max(720, self.height())
        self.ctx.save_settings()
        self._theme_switching = True
        app = QApplication.instance()
        theme_module.apply_theme(app, new_theme)
        icons.clear_cache()
        app.processEvents()
        new_window = MainWindow(self.ctx, page_key=settings.last_page)
        app._main_window = new_window  # type: ignore[attr-defined]
        new_window.show()
        self.close()

    # ---------------------------------------------------------------- navigation
    def navigate(self, key: str) -> None:
        if key not in self._page_index:
            return
        self._current_key = key
        self.content_stack.setCurrentIndex(self._page_index[key])
        for nav_key, btn in self.nav_buttons.items():
            btn.setChecked(nav_key == key)
            icon_name = self._nav_icons[nav_key]
            btn.setIcon(icons.icon(icon_name, tone="accent" if nav_key == key else "muted", size=20))
        self.nav_buttons[key].setFocus(Qt.FocusReason.OtherFocusReason)
        self.ctx.settings.last_page = key
        page = self.pages.get(key)
        if page is not None:
            page.refresh()
        self._close_welcome_toasts()

    def current_key(self) -> str:
        return getattr(self, "_current_key", "home")

    def _close_welcome_toasts(self) -> None:
        # Уведомления не должны перекрывать навигацию дольше нескольких секунд.
        pass

    # --------------------------------------------------------------- journal
    def _journal_callback(self, event) -> None:
        try:
            self._journal_bridge.event.emit(event)
        except RuntimeError:
            pass

    def _on_journal_event(self, event) -> None:
        self._update_last_event_label(event)
        page = self.pages.get(self.current_key())
        handler = getattr(page, "on_journal_event", None)
        if callable(handler):
            try:
                handler(event)
            except Exception:
                pass

    def _update_last_event_label(self, event=None) -> None:
        if event is None:
            events = self.ctx.journal.events(limit=1)
            event = events[-1] if events else None
        if event is None:
            self.last_event_icon.clear()
            self.last_event_label.setText("Событий пока нет.")
            return
        if event.result == "failed":
            icon_name, tone = "x-circle", "danger"
        elif event.result == "warning":
            icon_name, tone = "alert-triangle", "warning"
        elif event.result == "success":
            icon_name, tone = "check-circle", "success"
        else:
            icon_name, tone = "info", "info"
        self.last_event_icon.setPixmap(icons.icon(icon_name, tone=tone, size=14).pixmap(14, 14))
        summary = event.summary.replace("\n", " ")
        if len(summary) > 120:
            summary = summary[:117] + "…"
        self.last_event_label.setText(
            f"Последнее событие: {format_datetime(event.timestamp)} · {summary}"
        )
        self.last_event_label.setToolTip(event.summary)

    # -------------------------------------------------------------------- toasts
    def show_toast(
        self,
        title: str,
        message: str = "",
        *,
        tone: str = "info",
        duration: int = 4500,
    ) -> None:
        self.toast_manager.show(title, message, tone=tone, duration=duration)

    # ------------------------------------------------------------------ window
    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "toast_manager"):
            self.toast_manager.reposition()

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.ctx.journal.unsubscribe(self._journal_callback)
        except Exception:
            pass
        if not self._theme_switching:
            settings = self.ctx.settings
            settings.window_width = max(1120, self.width())
            settings.window_height = max(720, self.height())
            settings.last_page = self.current_key()
            try:
                self.ctx.save_settings()
            except OSError:
                pass
            try:
                self.ctx.journal.info("shutdown", "«Мастер сети» закрыт")
            except Exception:
                pass
        super().closeEvent(event)

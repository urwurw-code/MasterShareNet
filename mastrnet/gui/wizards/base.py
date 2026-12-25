"""Каркас пошаговых мастеров: страницы, навигация и кнопки подвала."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mastrnet.gui import icons
from mastrnet.gui.tasks import TaskRunner, get_runner
from mastrnet.gui.widgets import button, hline, label


class WizardPage(QWidget):
    """Страница мастера. Наследники переопределяют validate/on_show/on_finish."""

    def __init__(self, wizard: "WizardDialog") -> None:
        super().__init__()
        self.wizard = wizard
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(30, 22, 30, 22)
        self.root.setSpacing(12)

    def add_header(self, step: str, title: str, subtitle: str = "") -> None:
        self.root.addWidget(label(step.upper(), "step"))
        self.root.addWidget(label(title, "pageTitle", wrap=True))
        if subtitle:
            self.root.addWidget(label(subtitle, "subtitle", wrap=True))
        self.root.addSpacing(2)

    def on_show(self) -> None:
        """Вызывается при входе на страницу."""

    def validate(self) -> bool:
        """Проверка перед переходом далее или запуском операции."""
        return True

    def on_finish(self) -> None:
        """Вызывается кнопкой «Далее» на последней странице."""

    def next_text(self) -> str:
        return "Далее"

    def next_enabled(self) -> bool:
        return True

    def back_visible(self) -> bool:
        return self.wizard.current_index > 0

    def back_enabled(self) -> bool:
        return True

    def on_back(self) -> None:
        """Вызывается перед возвратом на предыдущую страницу."""


class WizardDialog(QDialog):
    """Модальный мастер с прокручиваемыми страницами и фиксированным подвалом."""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        *,
        width: int = 900,
        height: int = 720,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumSize(820, 610)
        self.resize(width, height)
        self.outcome = None
        self._task_runner: TaskRunner | None = None
        self._pages: list[WizardPage] = []
        self._index = 0
        self._closed = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        outer.addWidget(hline())

        footer = QWidget()
        self.footer_layout = QHBoxLayout(footer)
        self.footer_layout.setContentsMargins(24, 12, 24, 16)
        self.footer_layout.setSpacing(10)
        self.back_button = button("Назад", kind="secondary", icon_name="chevron-left")
        self.back_button.clicked.connect(self._on_back)
        self.cancel_button = button("Отмена", kind="ghost")
        self.cancel_button.clicked.connect(self.reject)
        self.next_button = button("Далее", kind="primary", icon_name="arrow-right")
        self.next_button.setMinimumWidth(140)
        self.next_button.clicked.connect(self._on_next)
        self.footer_layout.addWidget(self.back_button)
        self.footer_layout.addStretch(1)
        self.footer_layout.addWidget(self.cancel_button)
        self.footer_layout.addWidget(self.next_button)
        outer.addWidget(footer)

        self._scrolled_pages: list[QScrollArea] = []
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

    @property
    def current_index(self) -> int:
        return self._index

    def add_page(self, page: WizardPage) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        self._pages.append(page)
        self._scrolled_pages.append(scroll)
        self.stack.addWidget(scroll)

    def current_page(self) -> WizardPage | None:
        if 0 <= self._index < len(self._pages):
            return self._pages[self._index]
        return None

    def go_to(self, index: int) -> None:
        if not (0 <= index < len(self._pages)):
            return
        self._index = index
        self.stack.setCurrentIndex(index)
        self._scrolled_pages[index].verticalScrollBar().setValue(0)
        page = self._pages[index]
        page.on_show()
        self.update_footer()

    def update_footer(self) -> None:
        page = self.current_page()
        if page is None:
            return
        text = page.next_text()
        self.next_button.setText(text)
        self.next_button.setIcon(
            icons.icon("check" if text != "Далее" else "arrow-right", tone="on_accent", size=17)
        )
        self.next_button.setEnabled(bool(page.next_enabled()))
        self.back_button.setVisible(page.back_visible())
        self.back_button.setEnabled(bool(page.back_enabled()))
        self.next_button.setDefault(True)

    def _on_next(self) -> None:
        page = self.current_page()
        if page is None or not page.next_enabled():
            return
        if not page.validate():
            self.update_footer()
            return
        if self._index >= len(self._pages) - 1:
            page.on_finish()
        else:
            self.go_to(self._index + 1)

    def _on_back(self) -> None:
        page = self.current_page()
        if page is None or not page.back_enabled():
            return
        page.on_back()
        if self._index > 0:
            self.go_to(self._index - 1)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            window = parent.window()
            if window is not None and window.isVisible():
                self.move(window.frameGeometry().center() - self.rect().center())
        self.update_footer()

    def done(self, result: int) -> None:
        self._closed = True
        super().done(result)

"""Общие элементы интерфейса: карточки, баннеры, тосты, диалоги, крупные кнопки."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Iterable, Sequence

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpacerItem,
    QVBoxLayout,
    QWidget,
    QAbstractButton,
)

from mastrnet.core.models import PreviewPlan
from mastrnet.gui import icons


# --------------------------------------------------------------------------- helpers
def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def set_kind(widget: QWidget, kind: str) -> None:
    widget.setProperty("kind", kind)
    repolish(widget)


def label(
    text: str = "",
    role: str = "",
    *,
    wrap: bool = False,
    selectable: bool = False,
    parent: QWidget | None = None,
) -> QLabel:
    widget = QLabel(text, parent)
    if role:
        widget.setProperty("ui_role", role)
    if wrap:
        widget.setWordWrap(True)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def button(
    text: str,
    *,
    kind: str = "secondary",
    icon_name: str | None = None,
    tooltip: str = "",
    parent: QWidget | None = None,
) -> QPushButton:
    widget = QPushButton(text, parent)
    widget.setProperty("kind", kind)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        widget.setIcon(icons.icon(icon_name, tone="on_accent" if kind == "primary" else "text", size=17))
        widget.setIconSize(QSize(17, 17))
    if tooltip:
        widget.setToolTip(tooltip)
    return widget


def icon_button(
    icon_name: str,
    *,
    tooltip: str,
    tone: str = "muted",
    size: int = 19,
    parent: QWidget | None = None,
) -> QPushButton:
    widget = QPushButton(parent)
    widget.setProperty("kind", "icon")
    widget.setIcon(icons.icon(icon_name, tone=tone, size=size))
    widget.setIconSize(QSize(size, size))
    widget.setFixedSize(size + 14, size + 14)
    widget.setToolTip(tooltip)
    widget.setAccessibleName(tooltip)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def icon_label(icon_name: str, *, tone: str = "accent", size: int = 22) -> QLabel:
    widget = QLabel()
    widget.setPixmap(icons.icon(icon_name, tone=tone, size=size).pixmap(size, size))
    widget.setFixedSize(size + 2, size + 2)
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return widget


def hline() -> QFrame:
    line = QFrame()
    line.setProperty("ui_role", "separator")
    line.setFrameShape(QFrame.Shape.NoFrame)
    line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return line


def spacer(width: int = 0, height: int = 0) -> QSpacerItem:
    return QSpacerItem(width, height, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)


def format_datetime(value: str, *, with_time: bool = True) -> str:
    """Переводит ISO-строку в привычный русский формат; ошибки не ломают UI."""
    if not value:
        return "—"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone()
        return parsed.strftime("%d.%m.%Y, %H:%M:%S" if with_time else "%d.%m.%Y")
    except (ValueError, TypeError):
        return value[:19]


def copy_to_clipboard(text: str) -> None:
    QGuiApplication.clipboard().setText(text)


def bullets_html(items: Iterable[str]) -> str:
    """Безопасный HTML-список для QLabel."""
    parts = [
        "<ul style='margin-left: 18px; margin-top: 4px; margin-bottom: 4px;'>"
        + "".join(
            f"<li style='margin-bottom: 7px;'>{html.escape(str(item))}</li>" for item in items
        )
        + "</ul>"
    ]
    return "".join(parts)


def plain_bullets(items: Sequence[str]) -> str:
    return "\n".join(f"• {item}" for item in items)


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()


# --------------------------------------------------------------------------- surfaces
class Card(QFrame):
    def __init__(self, parent: QWidget | None = None, *, margins: tuple[int, int, int, int] = (20, 18, 20, 18), spacing: int = 12) -> None:
        super().__init__(parent)
        self.setProperty("ui_role", "card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(spacing)


class SubtleCard(QFrame):
    def __init__(self, parent: QWidget | None = None, *, margins: tuple[int, int, int, int] = (14, 12, 14, 12), spacing: int = 8) -> None:
        super().__init__(parent)
        self.setProperty("ui_role", "subtleCard")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(spacing)


class IconTile(QFrame):
    def __init__(self, icon_name: str, *, size: int = 44, icon_size: int = 23, tone: str = "accent", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("ui_role", "iconTile")
        self.setFixedSize(size, size)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(icon_label(icon_name, tone=tone, size=icon_size), alignment=Qt.AlignmentFlag.AlignCenter)


class Badge(QLabel):
    TONES = {"ok": "success", "success": "success", "warning": "warning", "critical": "danger", "danger": "danger", "info": "info", "neutral": "neutral"}

    def __init__(self, text: str = "", tone: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setProperty("ui_role", "pill")
        self.set_tone(tone)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def set_tone(self, tone: str) -> None:
        self.setProperty("tone", self.TONES.get(tone, tone))
        repolish(self)

    def set_state(self, text: str, tone: str) -> None:
        self.setText(text)
        self.set_tone(tone)


class Banner(QFrame):
    """Информационная плашка с иконкой, заголовком и текстом."""

    def __init__(
        self,
        text: str = "",
        *,
        tone: str = "info",
        title: str = "",
        icon_name: str | None = None,
        parent: QWidget | None = None,
        rich: bool = False,
    ) -> None:
        super().__init__(parent)
        self._tone = "info"
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(12, 10, 12, 10)
        self._layout.setSpacing(10)
        self._icon = QLabel()
        self._icon.setFixedSize(22, 22)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self._layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)
        self._title = label("", "bannerTitle", wrap=True)
        self._text = label("", "small", wrap=True)
        self._text.setTextFormat(
            Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText
        )
        self._text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text_layout.addWidget(self._title)
        text_layout.addWidget(self._text)
        self._layout.addLayout(text_layout, 1)
        self.set_tone(tone, icon_name=icon_name)
        self.set_text(text, title=title)

    def set_tone(self, tone: str, *, icon_name: str | None = None) -> None:
        self._tone = tone
        mapping = {
            "info": ("infoBanner", "info", "info"),
            "warning": ("warningBanner", "alert-triangle", "warning"),
            "danger": ("dangerBanner", "x-circle", "danger"),
            "success": ("successBanner", "check-circle", "success"),
        }
        role, default_icon, icon_tone = mapping.get(tone, mapping["info"])
        self.setProperty("ui_role", role)
        repolish(self)
        self._icon.setPixmap(icons.icon(icon_name or default_icon, tone=icon_tone, size=18).pixmap(18, 18))

    def set_text(self, text: str, *, title: str = "", rich: bool = False) -> None:
        self._text.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
        self._text.setText(text)
        self._title.setText(title)
        self._title.setVisible(bool(title))

    def set_title(self, title: str) -> None:
        self._title.setText(title)
        self._title.setVisible(bool(title))

    def set_message(self, text: str, *, rich: bool = False) -> None:
        self._text.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
        self._text.setText(text)


class PageHeading(QWidget):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        title_label = label(title, "pageTitle", wrap=True)
        layout.addWidget(title_label)
        if subtitle:
            subtitle_label = label(subtitle, "subtitle", wrap=True)
            layout.addWidget(subtitle_label)


class ActionCard(QPushButton):
    """Большая кликабельная карточка для главного экрана."""

    def __init__(
        self,
        title: str,
        description: str,
        icon_name: str,
        caption: str = "Открыть",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("kind", "actionCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(214)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)
        self.setToolTip(description)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        top = QHBoxLayout()
        tile = IconTile(icon_name, size=48, icon_size=25)
        top.addWidget(tile, 0, Qt.AlignmentFlag.AlignLeft)
        top.addStretch(1)
        arrow = icon_label("arrow-right", tone="accent", size=20)
        top.addWidget(arrow, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)
        self.title_label = label(title, "cardTitle", wrap=True)
        font = self.title_label.font()
        font.setPointSizeF(12.5)
        font.setWeight(QFont.Weight.DemiBold)
        self.title_label.setFont(font)
        layout.addWidget(self.title_label)
        self.desc_label = label(description, "muted", wrap=True)
        self.desc_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.desc_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.desc_label, 1)
        self.caption_label = label(caption, "tiny")
        layout.addWidget(self.caption_label)
        # Дочерние виджеты не должны перехватывать клики у QPushButton.
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


class EmptyState(QWidget):
    def __init__(
        self,
        icon_name: str,
        title: str,
        text: str,
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 34, 24, 34)
        layout.setSpacing(8)
        tile = IconTile(icon_name, size=54, icon_size=28)
        layout.addWidget(tile, 0, Qt.AlignmentFlag.AlignHCenter)
        title_label = label(title, "cardTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title_label)
        text_label = label(text, "muted", wrap=True)
        text_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text_label.setMaximumWidth(580)
        text_label.setMinimumWidth(520)
        # QLabel с переносом слов внутри вложенного layout не всегда получает
        # достаточную высоту через sizeHint, поэтому резервируем её по числу строк.
        approx_chars_per_line = 72
        lines = max(1, (len(text) + approx_chars_per_line - 1) // approx_chars_per_line)
        text_label.setMinimumHeight(lines * 20 + 4)
        layout.addWidget(text_label, 0, Qt.AlignmentFlag.AlignHCenter)


class ValueRow(QWidget):
    """Строка «параметр — значение» для карточек состояния."""

    def __init__(self, name: str, value: str = "", *, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.name_label = label(name, "muted", wrap=True)
        self.name_label.setMinimumWidth(125)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.value_label = label(value, "value", wrap=True, selectable=True)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.name_label)
        layout.addWidget(self.value_label, 1)

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)


# --------------------------------------------------------------------------- dialogs
class ConfirmPreviewDialog(QDialog):
    """Предварительный просмотр изменений с явным подтверждением пользователя."""

    def __init__(self, parent: QWidget | None, plan: PreviewPlan, *, note: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Подтверждение изменений")
        self.setModal(True)
        self.setMinimumWidth(660)
        self.setMaximumWidth(760)
        self._plan = plan
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 20)
        outer.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(IconTile("shield-check", size=46, icon_size=25))
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_box.addWidget(label("Предварительный просмотр", "step"))
        title_box.addWidget(label(plan.title, "sectionTitle", wrap=True))
        top.addLayout(title_box, 1)
        outer.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMaximumHeight(480)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(12)

        what = label(plan.what, "", wrap=True, selectable=True)
        what.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(what)

        why_title = label("Зачем это нужно", "bannerTitle")
        body.addWidget(why_title)
        why = label(plan.why, "muted", wrap=True)
        body.addWidget(why)

        changes_title = label("Какие изменения будут внесены", "bannerTitle")
        body.addWidget(changes_title)
        changes_card = SubtleCard(margins=(14, 10, 14, 10))
        changes_label = label("", "muted", wrap=True, selectable=True)
        changes_label.setTextFormat(Qt.TextFormat.RichText)
        changes_label.setText(bullets_html(plan.changes))
        changes_label.setStyleSheet("font-size: 13px;")
        changes_card.body.addWidget(changes_label)
        body.addWidget(changes_card)

        expected_title = label("Ожидаемый результат", "bannerTitle")
        body.addWidget(expected_title)
        expected = label(plan.expected, "muted", wrap=True)
        body.addWidget(expected)

        for warning in plan.warnings:
            banner = Banner(warning, tone="warning")
            body.addWidget(banner)

        backup_note = note or plan.backup_note
        if backup_note:
            banner = QFrame()
            banner.setProperty("ui_role", "infoBanner")
            bl = QHBoxLayout(banner)
            bl.setContentsMargins(12, 9, 12, 9)
            bl.setSpacing(9)
            bl.addWidget(icon_label("archive", tone="info", size=18))
            note_label = label(backup_note, "small", wrap=True)
            bl.addWidget(note_label, 1)
            body.addWidget(banner)
        body.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        cancel = button("Отмена", kind="secondary")
        cancel.clicked.connect(self.reject)
        confirm = button(plan.confirm_label, kind="primary", icon_name="check")
        confirm.setDefault(True)
        confirm.clicked.connect(self.accept)
        bottom.addStretch(1)
        bottom.addWidget(cancel)
        bottom.addWidget(confirm)
        outer.addLayout(bottom)
        cancel.setFocus()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        parent = self.parentWidget()
        if parent:
            window = parent.window()
            if window:
                self.adjustSize()
                self.move(
                    window.frameGeometry().center() - self.rect().center()
                )


class BusyDialog(QDialog):
    """Модальное окно ожидания, которое нельзя закрыть до конца операции."""

    def __init__(self, parent: QWidget | None, title: str, text: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(430)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(IconTile("refresh", size=42, icon_size=22))
        top.addWidget(label(title, "cardTitle", wrap=True), 1)
        layout.addLayout(top)
        self.text_label = label(text, "muted", wrap=True)
        layout.addWidget(self.text_label)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        layout.addWidget(label("Пожалуйста, не закрывайте окно. Обычно это занимает несколько секунд.", "tiny", wrap=True))

    def show_centered(self) -> None:
        self.show()
        parent = self.parentWidget()
        if parent:
            window = parent.window()
            if window:
                self.adjustSize()
                center = window.frameGeometry().center()
                self.move(center - self.rect().center())
        self.raise_()
        self.activateWindow()

    def finish(self) -> None:
        self.done(QDialog.DialogCode.Accepted)

    def closeEvent(self, event) -> None:  # noqa: N802
        event.ignore()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)


# --------------------------------------------------------------------------- toasts
class Toast(QFrame):
    dismissed = Signal(object)

    def __init__(
        self,
        parent: QWidget,
        title: str,
        message: str,
        *,
        tone: str = "info",
        duration: int = 4500,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setProperty("tone", tone)
        self._tone = tone
        self.setFixedWidth(430)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 8, 12)
        layout.setSpacing(10)
        icon_name, icon_tone = {
            "success": ("check-circle", "success"),
            "danger": ("x-circle", "danger"),
            "warning": ("alert-triangle", "warning"),
            "info": ("info", "info"),
        }.get(tone, ("info", "info"))
        layout.addWidget(icon_label(icon_name, tone=icon_tone, size=20), 0, Qt.AlignmentFlag.AlignTop)
        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(2)
        self.title_label = label(title, "bannerTitle", wrap=True)
        self.message_label = label(message, "small", wrap=True)
        text_box.addWidget(self.title_label)
        text_box.addWidget(self.message_label)
        layout.addLayout(text_box, 1)
        close = icon_button("x", tooltip="Закрыть уведомление", size=15)
        close.clicked.connect(self.dismiss)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._timer.start(duration)

    def dismiss(self) -> None:
        self._timer.stop()
        self.dismissed.emit(self)


class ToastManager:
    """Стек всплывающих уведомлений поверх основного окна."""

    def __init__(self, window: QWidget) -> None:
        self.window = window
        self._toasts: list[Toast] = []

    def show(
        self,
        title: str,
        message: str = "",
        *,
        tone: str = "info",
        duration: int = 4500,
    ) -> None:
        if len(self._toasts) >= 3:
            self._remove(self._toasts[0])
        toast = Toast(self.window, title, message, tone=tone, duration=duration)
        toast.dismissed.connect(self._remove)
        self._toasts.append(toast)
        toast.adjustSize()
        self._reposition()
        toast.show()
        toast.raise_()

    def _remove(self, toast: Toast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
        toast.hide()
        toast.deleteLater()
        self._reposition()

    def _reposition(self) -> None:
        y = 94
        right = self.window.width() - 24
        for toast in self._toasts:
            toast.adjustSize()
            x = max(16, right - toast.width())
            toast.move(x, y)
            y += toast.height() + 10
            toast.raise_()

    def reposition(self) -> None:
        self._reposition()

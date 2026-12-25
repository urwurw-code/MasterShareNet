"""Светлая и тёмная темы «Мастера сети».

Тема — это набор цветов и единая таблица стилей (QSS). Все страницы
используют одни и те же роли (карточка, заголовок, основная кнопка и т. д.),
поэтому переключение темы меняет оформление всего окна без перезапуска.
"""

from __future__ import annotations

from pathlib import Path
from string import Template

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

from mastrnet.config.paths import assets_dir

LIGHT: dict[str, str] = {
    "bg": "#F3F3F3",
    "surface": "#FFFFFF",
    "surface_alt": "#F9F9F9",
    "sidebar": "#F7F7F7",
    "border": "#E4E4E4",
    "border_strong": "#C9C9C9",
    "text": "#1B1B1B",
    "muted": "#5F5F5F",
    "faint": "#8A8A8A",
    "accent": "#0067C0",
    "accent_hover": "#005A9E",
    "accent_soft": "#E5F2FC",
    "accent_border": "#B7DCF5",
    "on_accent": "#FFFFFF",
    "success": "#0F7B0F",
    "success_bg": "#E1F5DE",
    "success_border": "#B7DFB0",
    "warning": "#845B00",
    "warning_bg": "#FFF4CE",
    "warning_border": "#EDD48A",
    "danger": "#C42B1C",
    "danger_bg": "#FDE7E9",
    "danger_border": "#F0B7BC",
    "info_bg": "#EAF3FB",
    "info_border": "#C4DDF1",
    "input_bg": "#FFFFFF",
    "hover": "#F0F0F0",
    "pressed": "#E5E5E5",
    "nav_checked": "#E6F2FB",
    "nav_hover": "#ECECEC",
    "disabled": "#A0A0A0",
    "scroll": "#C8C8C8",
    "scroll_hover": "#A6A6A6",
    "shadow": "#000000",
    "selection": "#CCE4F7",
    "icon_ok": "#0F7B0F",
}

DARK: dict[str, str] = {
    "bg": "#1C1C1C",
    "surface": "#272727",
    "surface_alt": "#2E2E2E",
    "sidebar": "#171717",
    "border": "#3A3A3A",
    "border_strong": "#565656",
    "text": "#F2F2F2",
    "muted": "#B6B6B6",
    "faint": "#8E8E8E",
    "accent": "#60CDFF",
    "accent_hover": "#86DBFF",
    "accent_soft": "#1D3A4D",
    "accent_border": "#2F5C76",
    "on_accent": "#00243A",
    "success": "#6CCB5F",
    "success_bg": "#1F3A20",
    "success_border": "#365F38",
    "warning": "#F3D36B",
    "warning_bg": "#3B3115",
    "warning_border": "#6A5926",
    "danger": "#FF99A4",
    "danger_bg": "#47252A",
    "danger_border": "#733F46",
    "info_bg": "#213344",
    "info_border": "#38536A",
    "input_bg": "#2C2C2C",
    "hover": "#333333",
    "pressed": "#3D3D3D",
    "nav_checked": "#20384A",
    "nav_hover": "#282828",
    "disabled": "#6A6A6A",
    "scroll": "#4A4A4A",
    "scroll_hover": "#666666",
    "shadow": "#000000",
    "selection": "#284B65",
    "icon_ok": "#6CCB5F",
}

COLORS: dict[str, dict[str, str]] = {"light": LIGHT, "dark": DARK}
_current = "light"


def current_theme() -> str:
    return _current


def colors(theme: str | None = None) -> dict[str, str]:
    return COLORS.get(theme or _current, LIGHT)


def set_current_theme(theme: str) -> None:
    global _current
    _current = theme if theme in COLORS else "light"


def _asset_url(name: str) -> str:
    return (assets_dir() / name).resolve().as_posix()


_QSS_TEMPLATE = Template(
    r"""
* {
    outline: none;
}
QWidget {
    color: ${text};
    font-size: 14px;
    selection-background-color: ${selection};
    selection-color: ${text};
}
QMainWindow, QDialog, QWizard, QWidget#AppRoot {
    background-color: ${bg};
}
QWidget#Sidebar {
    background-color: ${sidebar};
    border-right: 1px solid ${border};
}
QWidget#HeaderBar {
    background-color: ${bg};
}
QWidget#PageContent {
    background-color: ${bg};
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QAbstractScrollArea::corner {
    background: transparent;
}
QLabel {
    background: transparent;
}
QLabel[ui_role="heroTitle"] {
    font-size: 30px;
    font-weight: 700;
}
QLabel[ui_role="pageTitle"] {
    font-size: 24px;
    font-weight: 700;
}
QLabel[ui_role="subtitle"] {
    font-size: 13px;
    color: ${muted};
}
QLabel[ui_role="sectionTitle"] {
    font-size: 17px;
    font-weight: 650;
}
QLabel[ui_role="cardTitle"] {
    font-size: 16px;
    font-weight: 650;
}
QLabel[ui_role="muted"] {
    color: ${muted};
}
QLabel[ui_role="small"] {
    font-size: 12px;
    color: ${muted};
}
QLabel[ui_role="tiny"] {
    font-size: 11px;
    color: ${muted};
}
QLabel[ui_role="value"] {
    font-size: 15px;
    font-weight: 600;
}
QLabel[ui_role="brand"] {
    font-size: 18px;
    font-weight: 700;
}
QLabel[ui_role="brandSub"] {
    font-size: 10px;
    color: ${muted};
}
QLabel[ui_role="mono"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 13px;
}
QLabel[ui_role="step"] {
    font-size: 12px;
    color: ${accent};
    font-weight: 600;
}
QLabel[ui_role="errorText"] {
    color: ${danger};
    font-size: 12px;
}
QLabel[ui_role="bannerTitle"] {
    font-weight: 600;
}
QLabel[ui_role="pill"] {
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[ui_role="pill"][tone="success"] {
    color: ${success};
    background: ${success_bg};
}
QLabel[ui_role="pill"][tone="warning"] {
    color: ${warning};
    background: ${warning_bg};
}
QLabel[ui_role="pill"][tone="danger"] {
    color: ${danger};
    background: ${danger_bg};
}
QLabel[ui_role="pill"][tone="info"] {
    color: ${accent};
    background: ${accent_soft};
}
QLabel[ui_role="pill"][tone="neutral"] {
    color: ${muted};
    background: ${hover};
}
QFrame[ui_role="card"] {
    background-color: ${surface};
    border: 1px solid ${border};
    border-radius: 14px;
}
QFrame[ui_role="subtleCard"] {
    background-color: ${surface_alt};
    border: 1px solid ${border};
    border-radius: 10px;
}
QFrame[ui_role="infoBanner"] {
    background-color: ${info_bg};
    border: 1px solid ${info_border};
    border-radius: 10px;
}
QFrame[ui_role="warningBanner"] {
    background-color: ${warning_bg};
    border: 1px solid ${warning_border};
    border-radius: 10px;
}
QFrame[ui_role="dangerBanner"] {
    background-color: ${danger_bg};
    border: 1px solid ${danger_border};
    border-radius: 10px;
}
QFrame[ui_role="successBanner"] {
    background-color: ${success_bg};
    border: 1px solid ${success_border};
    border-radius: 10px;
}
QFrame[ui_role="separator"] {
    background-color: ${border};
    border: none;
    max-height: 1px;
    min-height: 1px;
}
QFrame[ui_role="iconTile"] {
    background-color: ${accent_soft};
    border: 1px solid ${accent_border};
    border-radius: 12px;
}
QFrame[ui_role="listRow"] {
    background-color: ${surface};
    border: 1px solid ${border};
    border-radius: 12px;
}
QFrame[ui_role="listRow"]:hover {
    border-color: ${accent_border};
}
QFrame#Toast {
    background-color: ${surface};
    border: 1px solid ${border_strong};
    border-radius: 12px;
}
QFrame#Toast[tone="success"] {
    border-left: 4px solid ${success};
}
QFrame#Toast[tone="danger"] {
    border-left: 4px solid ${danger};
}
QFrame#Toast[tone="warning"] {
    border-left: 4px solid ${warning};
}
QFrame#Toast[tone="info"] {
    border-left: 4px solid ${accent};
}
QPushButton {
    background-color: ${surface};
    color: ${text};
    border: 1px solid ${border_strong};
    border-radius: 8px;
    padding: 8px 16px;
    font-weight: 600;
    min-height: 20px;
}
QPushButton:hover {
    background-color: ${hover};
    border-color: ${faint};
}
QPushButton:pressed {
    background-color: ${pressed};
}
QPushButton:focus {
    border: 1px solid ${accent};
}
QPushButton:disabled {
    color: ${disabled};
    background-color: ${surface_alt};
    border-color: ${border};
}
QPushButton[kind="primary"] {
    background-color: ${accent};
    color: ${on_accent};
    border: 1px solid ${accent};
}
QPushButton[kind="primary"]:hover {
    background-color: ${accent_hover};
    border-color: ${accent_hover};
}
QPushButton[kind="primary"]:pressed {
    background-color: ${accent_hover};
}
QPushButton[kind="primary"]:disabled {
    color: ${disabled};
    background-color: ${surface_alt};
    border-color: ${border};
}
QPushButton[kind="danger"] {
    background-color: ${danger_bg};
    color: ${danger};
    border: 1px solid ${danger_border};
}
QPushButton[kind="danger"]:hover {
    background-color: ${danger_bg};
    border-color: ${danger};
}
QPushButton[kind="ghost"] {
    background-color: transparent;
    border: 1px solid transparent;
    color: ${text};
}
QPushButton[kind="ghost"]:hover {
    background-color: ${hover};
    border-color: ${border};
}
QPushButton[kind="link"] {
    background-color: transparent;
    border: none;
    padding: 4px 2px;
    color: ${accent};
    font-weight: 600;
    min-height: 18px;
}
QPushButton[kind="link"]:hover {
    color: ${accent_hover};
    text-decoration: underline;
}
QPushButton[kind="icon"] {
    background-color: transparent;
    border: none;
    border-radius: 8px;
    padding: 5px;
    min-height: 20px;
    min-width: 20px;
}
QPushButton[kind="icon"]:hover {
    background-color: ${hover};
}
QPushButton[kind="nav"] {
    background-color: transparent;
    border: none;
    border-radius: 8px;
    text-align: left;
    padding: 10px 12px;
    color: ${muted};
    font-weight: 500;
    font-size: 14px;
}
QPushButton[kind="nav"]:hover {
    background-color: ${nav_hover};
    color: ${text};
}
QPushButton[kind="nav"]:checked {
    background-color: ${nav_checked};
    color: ${accent};
    font-weight: 650;
}
QPushButton[kind="nav"]:focus {
    border: 1px solid ${accent_border};
}
QPushButton[kind="actionCard"] {
    background-color: ${surface};
    border: 1px solid ${border};
    border-radius: 16px;
    padding: 0px;
    text-align: left;
    font-weight: 400;
    min-height: 208px;
    max-height: 208px;
}
QPushButton[kind="actionCard"]:hover {
    background-color: ${surface_alt};
    border: 1px solid ${accent};
}
QPushButton[kind="actionCard"]:pressed {
    background-color: ${hover};
}
QPushButton[kind="actionCard"]:focus {
    border: 2px solid ${accent};
}
QPushButton[kind="chip"] {
    border-radius: 15px;
    padding: 6px 13px;
    font-size: 13px;
    font-weight: 500;
    background-color: ${surface};
    border: 1px solid ${border};
}
QPushButton[kind="chip"]:hover {
    background: ${hover};
    border-color: ${border_strong};
}
QPushButton[kind="chip"]:checked {
    background: ${accent_soft};
    border-color: ${accent_border};
    color: ${accent};
    font-weight: 600;
}
QPushButton[kind="tableAction"] {
    padding: 3px 8px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
    background: transparent;
    border: 1px solid transparent;
    color: ${accent};
    min-height: 20px;
}
QPushButton[kind="tableAction"]:hover {
    background: ${accent_soft};
    border-color: ${accent_border};
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {
    background-color: ${input_bg};
    color: ${text};
    border: 1px solid ${border_strong};
    border-radius: 8px;
    padding: 8px 10px;
    min-height: 20px;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QPlainTextEdit:hover {
    border-color: ${faint};
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border: 1px solid ${accent};
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QPlainTextEdit:disabled {
    color: ${disabled};
    background-color: ${surface_alt};
    border-color: ${border};
}
QLineEdit[invalid="true"] {
    border: 1px solid ${danger};
}
QComboBox {
    padding-right: 28px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 28px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url(${chevron_down});
    width: 12px;
    height: 12px;
}
QComboBox QAbstractItemView {
    background-color: ${surface};
    color: ${text};
    border: 1px solid ${border_strong};
    border-radius: 6px;
    padding: 4px;
    selection-background-color: ${accent_soft};
    selection-color: ${text};
    outline: none;
}
QCheckBox, QRadioButton {
    spacing: 8px;
    color: ${text};
}
QCheckBox {
    padding: 3px 0px;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border: 1px solid ${border_strong};
    border-radius: 4px;
    background-color: ${input_bg};
}
QCheckBox::indicator:hover {
    border-color: ${accent};
}
QCheckBox::indicator:checked {
    background-color: ${accent};
    border-color: ${accent};
    image: url(${check_icon});
}
QCheckBox::indicator:disabled {
    background-color: ${surface_alt};
    border-color: ${border};
}
QRadioButton::indicator {
    width: 17px;
    height: 17px;
    border-radius: 9px;
    border: 1px solid ${border_strong};
    background-color: ${input_bg};
}
QRadioButton::indicator:hover {
    border-color: ${accent};
}
QRadioButton::indicator:checked {
    border: 1px solid ${accent};
    background-color: ${accent};
    image: url(${dot_icon});
}
QTableWidget {
    background-color: ${surface};
    alternate-background-color: ${surface_alt};
    color: ${text};
    border: 1px solid ${border};
    border-radius: 12px;
    gridline-color: transparent;
    selection-background-color: ${accent_soft};
    selection-color: ${text};
    outline: none;
}
QTableWidget::item {
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid ${border};
}
QTableWidget::item:selected {
    background-color: ${accent_soft};
    color: ${text};
}
QTableWidget::item:hover {
    background-color: ${surface_alt};
}
QHeaderView {
    background-color: transparent;
    border: none;
}
QHeaderView::section {
    background-color: ${surface_alt};
    color: ${muted};
    padding: 9px 10px;
    border: none;
    border-bottom: 1px solid ${border};
    font-weight: 600;
    font-size: 12px;
}
QTableCornerButton::section {
    background-color: ${surface_alt};
    border: none;
    border-bottom: 1px solid ${border};
}
QListWidget {
    background-color: ${input_bg};
    color: ${text};
    border: 1px solid ${border};
    border-radius: 8px;
    padding: 4px;
    outline: none;
}
QListWidget::item {
    padding: 7px 8px;
    border-radius: 6px;
}
QListWidget::item:hover {
    background-color: ${nav_hover};
}
QListWidget::item:selected {
    background-color: ${accent_soft};
    color: ${text};
}
QProgressBar {
    border: none;
    border-radius: 3px;
    background-color: ${hover};
    min-height: 6px;
    max-height: 6px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    border-radius: 3px;
    background-color: ${accent};
}
QScrollBar:vertical {
    background: transparent;
    width: 12px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: ${scroll};
    min-height: 30px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: ${scroll_hover};
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: transparent;
    height: 12px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: ${scroll};
    min-width: 30px;
    border-radius: 4px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QSplitter::handle {
    background: transparent;
    width: 8px;
}
QWizard {
    background-color: ${bg};
}
QWizardPage {
    background-color: transparent;
}
QWizard QPushButton {
    min-width: 96px;
}
QToolTip {
    background-color: ${surface};
    color: ${text};
    border: 1px solid ${border_strong};
    padding: 5px 8px;
    border-radius: 4px;
}
QMenu {
    background-color: ${surface};
    color: ${text};
    border: 1px solid ${border_strong};
    border-radius: 8px;
    padding: 4px;
}
QMenu::item {
    padding: 7px 24px 7px 10px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: ${accent_soft};
}
"""
)


def build_stylesheet(theme: str) -> str:
    c = colors(theme)
    suffix = "dark" if theme == "dark" else "light"
    values = dict(c)
    values.update(
        {
            "check_icon": _asset_url(f"check_{suffix}.svg"),
            "dot_icon": _asset_url(f"dot_{suffix}.svg"),
            "chevron_down": _asset_url(f"chevron_down_{suffix}.svg"),
        }
    )
    return _QSS_TEMPLATE.substitute(values)


def choose_font_family() -> str:
    families = set(QFontDatabase.families())
    for candidate in ("Segoe UI Variable Text", "Segoe UI", "Inter", "Arial"):
        if candidate in families:
            return candidate
    return QFont().defaultFamily()


def apply_theme(app: QApplication, theme: str) -> None:
    """Применяет QSS, палитру и шрифт к QApplication."""
    set_current_theme(theme)
    c = colors(theme)
    app.setStyle("Fusion")
    app.setStyleSheet(build_stylesheet(theme))
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(c["bg"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(c["input_bg"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(c["surface_alt"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(c["surface"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(c["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(c["on_accent"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["surface"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["faint"]))
    app.setPalette(palette)
    font = QFont(choose_font_family())
    font.setPointSizeF(10.0)
    app.setFont(font)

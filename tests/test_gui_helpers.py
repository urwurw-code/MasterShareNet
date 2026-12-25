from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from mastrnet.config.paths import assets_dir
from mastrnet.gui.readiness import build_readiness
from mastrnet.gui.theme import build_stylesheet
from mastrnet.gui.wizards.share import suggest_share_name
from tests.builders import make_inspection


def test_suggest_share_name() -> None:
    assert suggest_share_name(r"C:\Users\Иван\Documents\Общая папка") == "Общая_папка"
    assert suggest_share_name(r"E:\MastrNet\my-docs.v2") == "my-docs.v2"
    assert suggest_share_name(r"C:\folder ending in dollar$") == "folder_ending_in_dollar"
    assert suggest_share_name("   ") == "Shared"
    assert len(suggest_share_name("a" * 200)) == 80
    assert suggest_share_name(r"C:\Документы 2026!")[0].isalnum()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_theme_stylesheet_is_complete(theme: str) -> None:
    qss = build_stylesheet(theme)
    assert "${" not in qss
    assert len(qss) > 4000
    assert "QPushButton[kind=\"primary\"]" in qss
    assert "QPushButton[kind=\"actionCard\"]" in qss
    assert "min-height: 208px" in qss
    assert "check_light.svg" in qss if theme == "light" else "check_dark.svg" in qss


def test_required_assets_exist_and_svg_is_valid_xml() -> None:
    assets = assets_dir()
    for name in (
        "logo.svg", "mastrnet.ico", "check_light.svg", "check_dark.svg",
        "dot_light.svg", "dot_dark.svg", "chevron_down_light.svg", "chevron_down_dark.svg",
    ):
        assert (assets / name).is_file(), name
    icons_dir = assets / "icons"
    files = sorted(icons_dir.glob("*.svg"))
    assert len(files) >= 45
    required = {
        "home", "monitor", "folder-share", "link", "radar", "pulse", "archive", "list",
        "sun", "moon", "shield", "shield-check", "shield-alert", "refresh", "copy",
        "folder-open", "radar", "sparkles", "user", "users", "link", "external",
    }
    names = {path.stem for path in files}
    assert required <= names
    for path in files:
        root = ET.fromstring(path.read_text(encoding="utf-8-sig"))
        assert root.tag.endswith("svg")
        assert "currentColor" in path.read_text(encoding="utf-8-sig")


def test_readiness_all_ready() -> None:
    items = build_readiness(make_inspection())
    assert len(items) == 5
    assert all(item.ready for item in items)
    keys = {item.key for item in items}
    assert keys == {"profile", "services", "smb", "firewall", "discovery"}


def test_readiness_reports_not_ready_items() -> None:
    inspection = make_inspection(
        category="Public",
        server_status="Stopped",
        smb2=False,
        file_rules_enabled=False,
        discovery_services={"upnphost": "Stopped"},
    )
    items = {item.key: item for item in build_readiness(inspection)}
    assert items["profile"].ready is False
    assert items["profile"].detail == "Общедоступная сеть"
    assert items["services"].ready is False
    assert items["smb"].ready is False
    assert items["firewall"].ready is False
    assert items["discovery"].ready is False
    assert items["profile"].hint
    assert build_readiness(None) == []

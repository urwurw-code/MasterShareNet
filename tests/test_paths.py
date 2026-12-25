from __future__ import annotations

from mastrnet.config import paths


def test_writable_data_dir_choice_skips_unwritable_candidates(tmp_path) -> None:
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("file", encoding="utf-8")
    good = tmp_path / "writable-data"
    assert paths._is_writable_dir(good) is True
    assert paths._is_writable_dir(blocked) is False
    assert paths._choose_data_dir([blocked, good]) == good
    # Если ни один кандидат не подходит, возвращается первый — ошибка будет
    # показана пользователю с понятным контекстом, без падения внутри выбора.
    assert paths._choose_data_dir([blocked]) == blocked


def test_data_dir_candidates_include_override_and_fallbacks(monkeypatch, tmp_path) -> None:
    override = tmp_path / "custom"
    local = tmp_path / "local"
    roaming = tmp_path / "roaming"
    monkeypatch.setenv("MASTERNET_DATA_DIR", str(override))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    candidates = paths._data_dir_candidates()
    strings = [str(item) for item in candidates]
    assert strings[0] == str(override)
    assert str(local / paths.APP_DIR_NAME) in strings
    assert str(roaming / paths.APP_DIR_NAME) in strings
    assert len(strings) == len(set(strings))

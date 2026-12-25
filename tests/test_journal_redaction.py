from __future__ import annotations

import json

from mastrnet.journal.event_log import Journal
from mastrnet.security.redaction import redact_details


def test_redaction_removes_nested_secrets() -> None:
    raw = {
        "username": "user",
        "password": "secret-value",
        "nested": {
            "user_password": "nested-secret",
            "PasswordHint": "hint",
            "token": "abc",
            "list": [{"secret": "x", "safe": 1}],
            "api_key": "key",
        },
        "ok": "visible",
    }
    cleaned = redact_details(raw)
    assert cleaned["username"] == "user"
    assert cleaned["password"] == "***"
    assert cleaned["nested"]["user_password"] == "***"
    assert cleaned["nested"]["PasswordHint"] == "***"
    assert cleaned["nested"]["token"] == "***"
    assert cleaned["nested"]["api_key"] == "***"
    assert cleaned["nested"]["list"][0] == {"secret": "***", "safe": 1}
    assert cleaned["ok"] == "visible"
    assert "secret-value" not in json.dumps(cleaned)


def test_journal_records_and_filters_without_secrets(tmp_path) -> None:
    journal = Journal(tmp_path / "logs" / "events.log")
    seen = []
    journal.subscribe(seen.append)
    event = journal.operation(
        "account_create",
        "Создана учётная запись",
        changes=["Пользователь создан"],
        result="success",
        details={"username": "netuser", "password": "NeverLogMe1!", "nested": {"secret": "hidden"}},
    )
    assert event.result == "success"
    assert event.timestamp
    assert event.changes == ["Пользователь создан"]
    assert event.details["password"] == "***"
    assert event.details["nested"]["secret"] == "***"
    assert len(seen) == 1 and seen[0].event_id == event.event_id
    journal.operation(
        "share_publish", "Ошибка публикации", result="failed", error="Доступ запрещён"
    )
    raw_file = (tmp_path / "logs" / "events.log").read_text(encoding="utf-8")
    assert "NeverLogMe1!" not in raw_file
    assert "hidden" not in raw_file
    parsed_lines = [json.loads(line) for line in raw_file.splitlines()]
    assert len(parsed_lines) == 2
    assert parsed_lines[0]["details"]["password"] == "***"
    assert parsed_lines[1]["error"] == "Доступ запрещён"
    assert len(journal.events()) == 2
    assert journal.events(limit=1)[0].action == "share_publish"


def test_journal_persists_and_exports_txt_log(tmp_path) -> None:
    log_path = tmp_path / "logs" / "events.log"
    journal = Journal(log_path)
    journal.info("startup", "Запуск", details={"version": "1.0.0"})
    journal.operation(
        "share_publish",
        "Папка опубликована",
        changes=["Создан ресурс Docs", "Выдан доступ пользователю TESTPC\\User"],
        result="success",
        details={"share": "Docs"},
    )
    journal.operation("share_remove", "Ошибка", result="failed", error="Ресурс не найден")
    # Новый экземпляр читает сохранённые строки JSONL.
    loaded = Journal(log_path)
    assert [e.action for e in loaded.events()] == ["startup", "share_publish", "share_remove"]
    assert loaded.events()[1].changes[0] == "Создан ресурс Docs"
    txt = loaded.export(tmp_path / "journal.txt", "txt")
    log = loaded.export(tmp_path / "journal.log", "log")
    text = txt.read_text(encoding="utf-8-sig")
    assert "Журнал «Мастер сети»" in text
    assert "Описание: Папка опубликована" in text
    assert "Создан ресурс Docs" in text
    assert "Ошибка: Ресурс не найден" in text
    log_text = log.read_text(encoding="utf-8")
    assert "| success | share_publish |" in log_text
    assert "| failed | share_remove |" in log_text
    assert len(log_text.splitlines()) == 3


def test_journal_corrupt_lines_are_ignored(tmp_path) -> None:
    path = tmp_path / "events.log"
    path.write_text('not-json\n{"timestamp":"2026-01-01T00:00:00+00:00","action":"a","summary":"b"}\n', encoding="utf-8")
    journal = Journal(path)
    assert len(journal.events()) == 1
    assert journal.events()[0].action == "a"


def test_journal_warning_error_levels(tmp_path) -> None:
    journal = Journal(tmp_path / "events.log")
    warning = journal.warning("test", "Предупреждение")
    error = journal.error("test", "Ошибка", error="Текст")
    assert warning.level == "WARNING" and warning.result == "warning"
    assert error.level == "ERROR" and error.result == "failed" and error.error == "Текст"


def test_journal_does_not_crash_when_log_path_is_unwritable(tmp_path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("this is a file, not a directory", encoding="utf-8")
    journal = Journal(blocked / "events.log")
    assert journal.init_warning
    event = journal.operation("test", "Событие в памяти", result="success")
    assert event.action == "test"
    assert [item.action for item in journal.events()] == ["test"]
    exported = journal.export(tmp_path / "fallback-export.txt", "txt")
    assert "Событие в памяти" in exported.read_text(encoding="utf-8-sig")

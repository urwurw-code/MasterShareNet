from __future__ import annotations

import os
import json
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from mastrnet.core.errors import PowerShellError
from mastrnet.gui.tasks import TaskRunner
from mastrnet.security.elevation import (
    ADMIN_ACK_FILE,
    ADMIN_BROKER_HEARTBEAT,
    ADMIN_REQUEST_FILE,
    admin_broker_available,
    current_integrity_level,
    is_admin,
    request_admin_handoff,
)


def test_task_runner_passes_exception_object_to_error_callback() -> None:
    """Ошибка должна приходить объектом исключения, а не текстом traceback."""
    app = QCoreApplication.instance() or QCoreApplication([])
    runner = TaskRunner()
    got: dict[str, object] = {}
    loop = QEventLoop()

    def work():
        raise PowerShellError("Отказано в доступе", details="details")

    def on_error(exc):
        got["error"] = exc

    runner.run(work, on_error=on_error, on_finished=loop.quit)
    QTimer.singleShot(4000, loop.quit)
    loop.exec()
    assert isinstance(got.get("error"), PowerShellError)
    error = got["error"]
    assert error.message == "Отказано в доступе"
    assert "Traceback" not in error.message


@pytest.mark.skipif(os.name != "nt", reason="Win32 token API доступен только в Windows")
def test_integrity_level_is_readable_and_admin_is_boolean() -> None:
    level = current_integrity_level()
    assert level is None or (isinstance(level, int) and level >= 0)
    assert isinstance(is_admin(), bool)


def test_admin_broker_heartbeat_and_handoff_roundtrip(tmp_path) -> None:
    assert admin_broker_available(tmp_path) is False
    (tmp_path / ADMIN_BROKER_HEARTBEAT).write_text(
        json.dumps({"pid": 1, "admin": True, "timestamp": time.time()}), encoding="utf-8"
    )
    assert admin_broker_available(tmp_path) is True
    (tmp_path / ADMIN_BROKER_HEARTBEAT).write_text(
        json.dumps({"pid": 1, "admin": True, "timestamp": time.time() - 60}), encoding="utf-8"
    )
    assert admin_broker_available(tmp_path) is False

    seen: dict[str, str] = {}

    def responder() -> None:
        request = tmp_path / ADMIN_REQUEST_FILE
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not request.exists():
            time.sleep(0.02)
        data = json.loads(request.read_text(encoding="utf-8"))
        seen["action"] = data["action"]
        (tmp_path / ADMIN_ACK_FILE).write_text(
            json.dumps({"ok": True, "request_id": data["request_id"], "pid": 1}), encoding="utf-8"
        )

    thread = threading.Thread(target=responder, daemon=True)
    thread.start()
    assert request_admin_handoff(tmp_path, timeout=3.0) is True
    thread.join(timeout=2)
    assert seen["action"] == "launch_admin_gui"
    assert not (tmp_path / ADMIN_REQUEST_FILE).exists()


def test_admin_handoff_times_out_cleanly(tmp_path) -> None:
    started = time.monotonic()
    assert request_admin_handoff(tmp_path, timeout=0.25) is False
    assert time.monotonic() - started < 2.0
    assert not (tmp_path / ADMIN_REQUEST_FILE).exists()

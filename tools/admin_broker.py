"""Высокоцелостный административный помощник для особых сред.

Запускается планировщиком задач (tools/install_admin_broker.ps1) от имени
пользователя с наивысшими правами. Он не выполняет произвольные команды:
единственное действие — запустить эту же программу (main.py) от имени
администратора и сообщить о результате через файл подтверждения.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "dist" / "MastrNetData"
HEARTBEAT = DATA_DIR / "admin_broker.json"
REQUEST = DATA_DIR / "admin_request.json"
ACK = DATA_DIR / "admin_ack.json"
LOCK_FILE = DATA_DIR / "admin_broker.lock"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _find_running_gui() -> int | None:
    try:
        import psutil
        me = os.getpid()
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if proc.pid == me:
                    continue
                if (proc.info.get("name") or "").lower() != "pythonw.exe":
                    continue
                args = proc.info.get("cmdline") or []
                if any(Path(str(arg)).name.lower() == "main.py" for arg in args[1:]):
                    return int(proc.pid)
            except (psutil.Error, OSError):
                continue
    except Exception:
        pass
    return None


def _bring_to_front(pid: int) -> None:
    """Показывает окно только что запущенной административной копии."""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        found: list[int] = []

        def callback(hwnd, _lparam):
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and user32.IsWindowVisible(hwnd):
                found.append(int(hwnd))
            return True

        user32.EnumWindows(callback_type(callback), 0)
        for hwnd in found:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _launch_gui() -> tuple[int | None, bool]:
    existing = _find_running_gui()
    if existing is not None:
        _bring_to_front(existing)
        return existing, False
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    if not pythonw.is_file():
        pythonw = python
    env = os.environ.copy()
    env["MASTERNET_DATA_DIR"] = str(DATA_DIR)
    env["PYTHONPATH"] = str(ROOT)
    proc = subprocess.Popen(
        [str(pythonw), str(ROOT / "main.py")],
        cwd=str(ROOT),
        env=env,
        close_fds=True,
    )
    time.sleep(1.2)
    _bring_to_front(proc.pid)
    return proc.pid, True


def _acquire_lock():
    try:
        import msvcrt

        handle = open(LOCK_FILE, "a+b")
        handle.seek(0)
        if handle.tell() == 0:
            handle.write(b"1")
            handle.flush()
            handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return handle
    except OSError:
        return None


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = _acquire_lock()
    if lock is None:
        return 0
    from mastrnet.security.elevation import is_admin

    if not is_admin():
        # Не запускаемся без реальных прав; heartbeat не создаём.
        return 2
    started = time.time()
    try:
        while True:
            _write_json(
                HEARTBEAT,
                {"pid": os.getpid(), "admin": True, "timestamp": time.time(), "started": started},
            )
            if REQUEST.exists():
                request_path = REQUEST
                try:
                    payload = json.loads(request_path.read_text(encoding="utf-8"))
                    request_path.unlink(missing_ok=True)
                    if payload.get("action") != "launch_admin_gui":
                        raise ValueError("unsupported action")
                    pid, launched = _launch_gui()
                    _write_json(
                        ACK,
                        {
                            "ok": True,
                            "request_id": payload.get("request_id"),
                            "pid": pid,
                            "launched": launched,
                            "time": time.time(),
                        },
                    )
                except Exception as exc:  # noqa: BLE001
                    try:
                        _write_json(
                            ACK,
                            {
                                "ok": False,
                                "request_id": payload.get("request_id") if "payload" in locals() else None,
                                "error": str(exc),
                                "time": time.time(),
                            },
                        )
                    except Exception:
                        pass
            time.sleep(0.3)
    finally:
        try:
            lock.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Opsis desktop window.

Starts the FastAPI app on a free port in a daemon thread, then opens a pywebview
window (WebView2) pointed at it. The stdio guard runs before any third-party
import: in a windowed build sys.stdout/stderr are None, and libraries that write
to them crash the server thread with no traceback.
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

PORT_CANDIDATES = (8765, 8766, 8767, 8768, 8769)
WINDOW_TITLE = "Opsis"


def _guard_stdio() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if sys.stdin is None:
        sys.stdin = open(os.devnull, "r", encoding="utf-8")


_guard_stdio()


def data_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) / "Opsis" if local else Path.home() / "AppData" / "Local" / "Opsis"
    base.mkdir(parents=True, exist_ok=True)
    return base


def pick_port() -> int:
    for port in PORT_CANDIDATES:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.3)
            if probe.connect_ex(("127.0.0.1", port)) != 0:
                return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def serve(port: int) -> None:
    import uvicorn

    from opsis import config, server

    cfg = config.load()
    cfg.ensure_dirs()
    uvicorn.run(server.create_app(cfg), host="127.0.0.1", port=port, log_level="warning")


def main() -> int:
    port = pick_port()
    crash_log = data_dir() / "crash.log"
    failure: list[str] = []

    def runner() -> None:
        try:
            serve(port)
        except BaseException:  # noqa: BLE001 - a dead server must leave evidence
            failure.append(traceback.format_exc())
            crash_log.write_text(failure[0], encoding="utf-8")

    threading.Thread(target=runner, name="opsis-server", daemon=True).start()

    for _ in range(200):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.3)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                break
        if failure:
            print(failure[0], file=sys.stderr)
            return 1
        time.sleep(0.15)
    else:
        print("server did not come up; see " + str(crash_log), file=sys.stderr)
        return 1

    import webview

    webview.create_window(
        WINDOW_TITLE,
        f"http://127.0.0.1:{port}/",
        width=1280,
        height=900,
        min_size=(880, 600),
    )
    webview.start()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        (data_dir() / "crash.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise

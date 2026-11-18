"""A heartbeat that keeps ticking while a job runs.

The heartbeat used to be written once when the worker claimed a job and once when it
finished. A render takes minutes, so every status reader - the window's engine pill,
the worker-liveness check - called a healthy, busy worker "offline" for the whole
length of the job. That is the worst possible lie for a long batch: you cannot tell
"rendering" from "died".
"""
from __future__ import annotations

import os
import socket
import threading
import time

BEAT_SECONDS = 5.0


def payload(worker_id: str, job: dict | None, *, kind: str | None = None,
            project: str | None = None) -> dict:
    body = {
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "worker": worker_id,
        "job": (job or {}).get("id"),
        "at": time.time(),
    }
    if job:
        body["kind"] = kind or job.get("kind")
        body["project"] = project or (job.get("project") or "")
        body["targets"] = job.get("targets") or []
    return body


class Beat(threading.Thread):
    """Writes the heartbeat every few seconds until stopped."""

    def __init__(self, data_dir, body: dict, interval: float = BEAT_SECONDS):
        super().__init__(daemon=True, name="opsis-heartbeat")
        self.data_dir = data_dir
        self.body = body
        self.interval = interval
        # Not `_stop`: Thread already has a _stop() method, and shadowing it with an
        # Event makes the thread raise "'Event' object is not callable" on join.
        self._halt = threading.Event()

    def run(self) -> None:
        from . import worker  # imported late: worker owns the file format

        while not self._halt.is_set():
            self.body["at"] = time.time()
            worker._write_heartbeat(self.data_dir, dict(self.body))
            if self._halt.wait(self.interval):
                return

    def stop(self) -> None:
        self._halt.set()
        if self.is_alive():
            self.join(timeout=2.0)

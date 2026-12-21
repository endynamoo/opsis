"""The one way to change a part's `shots.json`.

Four writers used to load, change and save the whole file on their own: the beat
editor in the app, the Director and narration in the worker, and the pipeline's
own scripts. Whichever saved last undid the others. Every write now goes through
`update()`, which holds a lock across threads and processes, re-reads the file
under it, applies one change to that fresh copy, and replaces the file atomically.

The file stays a plain list of shots, so every reader of the pipeline format is
unaffected. Stdlib only: narration runs this under its own interpreter.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

SHOTS_NAME = "shots.json"
LOCK_WAIT_SECONDS = 10.0
LOCK_STALE_SECONDS = 60.0   # a holder that died leaves its lock; no change takes this long
# On Windows a file another process has open cannot be replaced, and a file being
# deleted cannot be re-created, for a moment: both surface as PermissionError.
IO_ATTEMPTS = 6
_THREAD_LOCK = threading.RLock()


class ShotsMissing(FileNotFoundError):
    """The folder has no shots.json to change."""


def path_in(folder: Path) -> Path:
    """A part workspace's shots file."""
    return Path(folder) / SHOTS_NAME


@contextmanager
def _locked(path: Path):
    lock = path.with_name(path.name + ".lock")
    with _THREAD_LOCK:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(handle, str(os.getpid()).encode())
                os.close(handle)
                break
            except (FileExistsError, PermissionError):
                try:
                    if time.time() - lock.stat().st_mtime > LOCK_STALE_SECONDS:
                        lock.unlink(missing_ok=True)
                        continue
                except OSError:
                    continue
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{path.name} is locked by another process: {lock}")
                time.sleep(0.05)
        try:
            yield
        finally:
            lock.unlink(missing_ok=True)


def _retry(action):
    for attempt in range(IO_ATTEMPTS):
        try:
            return action()
        except PermissionError:
            if attempt == IO_ATTEMPTS - 1:
                raise
            time.sleep(0.02 * (attempt + 1))


def load(path: Path) -> list[dict]:
    """The shots, read now. Raises ShotsMissing, or ValueError for a file that is not JSON."""
    path = Path(path)
    if not path.exists():
        raise ShotsMissing(f"no {path.name} at {path}")
    shots = json.loads(_retry(lambda: path.read_text(encoding="utf-8")))
    if not isinstance(shots, list):
        raise ValueError(f"{path} is not a list of shots")
    return shots


def _save(path: Path, shots: list[dict]) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    tmp.write_text(json.dumps(shots, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        _retry(lambda: os.replace(tmp, path))
    finally:
        tmp.unlink(missing_ok=True)


def create(path: Path, shots: list[dict]) -> None:
    """Write a new shots file; FileExistsError if one is already there."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(path):
        if path.exists():
            raise FileExistsError(f"{path} already exists")
        _save(path, shots)


def update(path: Path, change: Callable[[list[dict]], object]):
    """Apply `change` to a fresh copy of the shots file and save it, all under its lock.

    `path` is the shots file itself (`path_in(folder)` for a part workspace).
    `change` edits the list in place and may return a value, which is returned.
    If it raises, nothing is written.
    """
    path = Path(path)
    if not path.exists():
        raise ShotsMissing(f"no {path.name} at {path}")
    with _locked(path):
        shots = load(path)
        result = change(shots)
        _save(path, shots)
        return result

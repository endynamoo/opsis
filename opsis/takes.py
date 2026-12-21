"""Takes: which rendered candidate a beat plays.

Files live beside the bare clip in `motion/`:

    m03_2.mp4          the original render (take 0 when there is no takes.json)
    m03_2_t1.mp4       another candidate for the same beat
    takes.json         { "03_2": { "current": 1, "takes": [ {...}, {...} ] } }

`takes.json` is the only pointer that moves: switching a take never renames a
file, so a name always means the same render. `assemble.py` reads this file to
decide what each beat plays.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path

TAKES_NAME = "takes.json"
LOCK_NAME = "takes.json.lock"
LOCK_WAIT_SECONDS = 10.0
LOCK_STALE_SECONDS = 60.0   # a holder that died leaves its lock; nobody holds one this long
# On Windows a file another process has open cannot be replaced, and a file being
# deleted cannot be re-created, for a moment: both surface as PermissionError.
IO_ATTEMPTS = 6
_THREAD_LOCK = threading.RLock()


@contextmanager
def editing(workspace: Path):
    """Hold takes.json for a read-modify-write, across threads and processes.

    The worker adds takes while the app switches them; each loads, changes and
    saves the whole file, so without a lock one change silently undoes the other.
    """
    lock = Path(workspace) / LOCK_NAME
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(handle, str(os.getpid()).encode())
                os.close(handle)
                break
            except (FileExistsError, PermissionError):
                # PermissionError: the last holder's lock is still being deleted.
                try:
                    if time.time() - lock.stat().st_mtime > LOCK_STALE_SECONDS:
                        lock.unlink(missing_ok=True)
                        continue
                except OSError:
                    continue
                if time.monotonic() > deadline:
                    raise TimeoutError(f"takes.json is locked by another process: {lock}")
                time.sleep(0.05)
        try:
            yield
        finally:
            lock.unlink(missing_ok=True)


def key(shot: int, beat: int) -> str:
    return f"{int(shot):02d}_{int(beat)}"


def load(workspace: Path, *, strict: bool = False) -> dict:
    """takes.json as a dict; {} when there is none.

    A reader that cannot open the file gets {} and moves on. A writer passes
    `strict`: inside a read-modify-write, a read that failed is not an empty file,
    and saving {} on top of it would throw away every take of the part.
    """
    path = Path(workspace) / TAKES_NAME
    if not path.exists():
        return {}
    try:
        text = _retry(lambda: path.read_text(encoding="utf-8"))
    except OSError:
        if strict:
            raise
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def save(workspace: Path, data: dict) -> Path:
    path = Path(workspace) / TAKES_NAME
    tmp = path.with_name(f"{TAKES_NAME}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    try:
        _retry(lambda: os.replace(tmp, path))
    finally:
        tmp.unlink(missing_ok=True)
    return path


def _retry(action):
    """Run `action`, retrying a Windows sharing violation a few times."""
    for attempt in range(IO_ATTEMPTS):
        try:
            return action()
        except PermissionError:
            if attempt == IO_ATTEMPTS - 1:
                raise
            time.sleep(0.02 * (attempt + 1))


def add(workspace: Path, shot: int, beat: int, file: str, *,
        secs: float | None = None, seed: int | None = None,
        params: dict | None = None) -> int:
    """Record a candidate render. Returns its index (existing files are reused)."""
    with editing(workspace):
        return _add(workspace, shot, beat, file, secs=secs, seed=seed, params=params)


def _add(workspace, shot, beat, file, *, secs, seed, params) -> int:
    data = load(workspace, strict=True)
    entry = data.setdefault(key(shot, beat), {"current": 0, "takes": []})
    entry.setdefault("takes", [])
    for index, take in enumerate(entry["takes"]):
        if take.get("file") == file:
            return index
    entry["takes"].append({
        "file": file,
        "secs": round(secs, 3) if isinstance(secs, (int, float)) else None,
        "seed": seed,
        "params": params or {},
    })
    save(workspace, data)
    return len(entry["takes"]) - 1


def set_current(workspace: Path, shot: int, beat: int, index: int) -> dict:
    """Point a beat at one of its takes. Raises ValueError for an unknown index."""
    with editing(workspace):
        return _set_current(workspace, shot, beat, index)


def _set_current(workspace, shot, beat, index) -> dict:
    data = load(workspace, strict=True)
    entry = data.get(key(shot, beat))
    if not entry or not entry.get("takes"):
        raise ValueError(f"no takes recorded for shot {shot} beat {beat}")
    count = len(entry["takes"])
    if not 0 <= int(index) < count:
        raise ValueError(f"take {index} does not exist (0..{count - 1})")
    entry["current"] = int(index)
    save(workspace, data)
    return entry


def beat_view(data: dict, motion_dir: Path, shot: int, beat: int) -> dict:
    """What the UI needs for one beat: its takes and which one is current."""
    motion_dir = Path(motion_dir)
    entry = data.get(key(shot, beat)) or {}
    listing = []
    for index, take in enumerate(entry.get("takes") or []):
        name = take.get("file")
        if not name:
            continue
        listing.append({
            "index": index,
            "file": name,
            "secs": take.get("secs"),
            "seed": take.get("seed"),
            "exists": (motion_dir / name).exists(),
        })

    if not listing:
        bare = f"m{int(shot):02d}_{int(beat)}.mp4"
        if (motion_dir / bare).exists():
            listing = [{"index": 0, "file": bare, "secs": None, "seed": None,
                        "exists": True, "implicit": True}]

    current = int(entry.get("current", 0) or 0)
    if listing:
        current = max(0, min(len(listing) - 1, current))
    else:
        current = 0
    return {"takes": listing, "current": current}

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
from pathlib import Path

TAKES_NAME = "takes.json"


def key(shot: int, beat: int) -> str:
    return f"{int(shot):02d}_{int(beat)}"


def load(workspace: Path) -> dict:
    path = Path(workspace) / TAKES_NAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(workspace: Path, data: dict) -> Path:
    path = Path(workspace) / TAKES_NAME
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return path


def add(workspace: Path, shot: int, beat: int, file: str, *,
        secs: float | None = None, seed: int | None = None,
        params: dict | None = None) -> int:
    """Record a candidate render. Returns its index (existing files are reused)."""
    data = load(workspace)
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
    data = load(workspace)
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

"""Read a part workspace into a timeline.

A workspace is the pipeline's on-disk layout, unchanged:

    shots.json        the storyboard (shots, beats, narration, camera)
    frames/           shotNN_bK.png keyframes
    audio/            shotNN.wav narration
    motion/           mNN_K.mp4 beat clips
    <tag>.mp4         the assembled film

The timeline's clock comes from the narration: `segcut.plan()` cuts each shot at
its spoken pauses, so "wanted seconds" is what the beat must fill on screen.
Reading is cheap and side-effect free; probing is cached by (path, mtime).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
from pathlib import Path

from .pipeline import segcut
from .proc import run
from . import takes as takes_store

FPS = 24
_SECONDS_CACHE: dict[tuple[str, float], float] = {}


def probe_seconds(path: Path) -> float | None:
    """Duration of a media file, or None. Cached until the file's mtime changes."""
    path = Path(path)
    if not path.exists():
        return None
    key = (str(path), path.stat().st_mtime)
    if key in _SECONDS_CACHE:
        return _SECONDS_CACHE[key]
    result = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                  "-of", "csv=p=0", str(path)], check=False)
    try:
        seconds = float((result.stdout or "").strip())
    except ValueError:
        seconds = None
    if seconds is not None:
        _SECONDS_CACHE[key] = seconds
    return seconds


def _handling(wanted: float, have: float | None, edit: dict | None = None) -> dict:
    """How assemble will fit the current take to its beat, as `edits.json` says.

    `have` is the length of the clip assemble will play. A trim shortens it before anything else, and
    a handling set in `edits.json` wins over the automatic choice, as in assemble.
    """
    edit = edit or {}
    if have is None:
        return {"kind": "missing", "label": "no clip", "ratio": None}
    trim = edit.get("trim")
    if have > 0 and isinstance(trim, (list, tuple)) and len(trim) == 2:
        try:
            start, end = max(0.0, float(trim[0])), min(have, float(trim[1]))
            have = max(0.0, end - start)
        except (TypeError, ValueError):
            pass
    if have <= 0:
        return {"kind": "missing", "label": "empty clip", "ratio": None}
    ratio = wanted / have
    forced = edit.get("handling", "auto")
    if forced == "freeze":
        return {"kind": "freeze", "label": "holds last frame", "ratio": ratio}
    if forced == "slow":
        return {"kind": "slow", "label": f"×{ratio:.2f} slow (set)", "ratio": ratio}
    if forced == "pingpong":
        return {"kind": "pingpong", "label": f"×{ratio:.2f} ping-pong (set)", "ratio": ratio}
    if ratio <= 1.04:
        return {"kind": "fits", "label": "fits", "ratio": ratio}
    if ratio <= 1.9:
        return {"kind": "slow", "label": f"×{ratio:.2f} slow", "ratio": ratio}
    return {"kind": "pingpong", "label": f"×{ratio:.2f} ping-pong", "ratio": ratio}


def _load_edits(workspace: Path) -> dict:
    """`edits.json`, or nothing when it is missing or unreadable (as assemble treats it)."""
    try:
        data = json.loads((workspace / "edits.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _beat_text(shot: dict, k: int) -> str:
    beats = shot.get("beats") or []
    if 0 <= k < len(beats) and beats[k]:
        return str(beats[k])
    return str(shot.get("scene") or "")


def read_timeline(workspace: Path, part: dict | None = None) -> dict:
    """Timeline for one part workspace. Raises FileNotFoundError without shots.json."""
    workspace = Path(workspace)
    shots_path = workspace / "shots.json"
    if not shots_path.exists():
        raise FileNotFoundError(f"no shots.json in {workspace}")

    shots = json.loads(shots_path.read_text(encoding="utf-8"))
    frames = workspace / "frames"
    audio = workspace / "audio"
    motion = workspace / "motion"

    rows = segcut.plan(shots, frames, audio, fps=FPS)
    takes_data = takes_store.load(workspace)
    edits = _load_edits(workspace)
    by_shot: dict[int, dict] = {}
    for (shot, k, image, n_frames, clip_len, narr_secs) in rows:
        wanted = round(n_frames / FPS, 3)
        view = takes_store.beat_view(takes_data, motion, shot["i"], k)
        current = view["takes"][view["current"]] if view["takes"] else None
        # A clip can exist and still be unprobeable (a half-written or corrupt file); that
        # is a bad beat, not a reason to lose the whole timeline.
        # A take can be recorded in takes.json while its file is gone (deleted, or a
        # render that never wrote it): probe_seconds() then returns None.
        current_secs = probe_seconds(motion / current["file"]) if current else None
        # What assemble will play: the current take's file, else the bare clip.
        played_secs = current_secs
        if not (current and (motion / current["file"]).exists()):
            bare = motion / f"m{shot['i']:02d}_{k}.mp4"
            played_secs = probe_seconds(bare) if bare.exists() else None
        entry = by_shot.setdefault(shot["i"], {
            "i": shot["i"],
            "camera": shot.get("camera", "static"),
            "narration": (shot.get("narration") or "").strip(),
            "audio_secs": round(narr_secs, 3),
            "beats": [],
        })
        entry["beats"].append({
            "k": k,
            "wanted_secs": wanted,
            "has_keyframe": Path(image).exists(),
            "clip": current["file"] if current else None,
            "clip_secs": round(current_secs, 3) if current_secs is not None else None,
            "handling": _handling(wanted, played_secs, edits.get(f"{shot['i']:02d}_{k}")),
            "takes": view["takes"],
            "current_take": view["current"],
            "text": _beat_text(shot, k),
        })

    timeline_shots = [by_shot[key] for key in sorted(by_shot)]
    total = round(sum(b["wanted_secs"] for s in timeline_shots for b in s["beats"]), 3)

    film_path = workspace / f"{workspace.name}.mp4"
    film = None
    if film_path.exists():
        stat = film_path.stat()
        film = {"name": film_path.name, "bytes": stat.st_size,
                "mtime": stat.st_mtime, "secs": probe_seconds(film_path)}

    return {
        "part": part or {},
        "workspace": str(workspace),
        "fps": FPS,
        "total_secs": total,
        "shots": timeline_shots,
        "beat_count": sum(len(s["beats"]) for s in timeline_shots),
        "film": film,
        "missing_clips": sum(1 for s in timeline_shots for b in s["beats"]
                             if b["clip"] is None),
        "stretched": sum(1 for s in timeline_shots for b in s["beats"]
                         if b["handling"]["kind"] in ("slow", "pingpong")),
    }


def part_progress(folder: Path, part: dict | None = None) -> dict:
    """How much of one part is filmed, for a board of tiles.

    Cheap by design: the same read as the timeline, whose probes are cached by mtime, and
    only the parts that have a workspace are ever asked.
    """
    try:
        timeline = read_timeline(folder, part)
    except FileNotFoundError:
        return {"state": "unreadable", "scenes": 0, "filmed": 0}
    beats = [beat for shot in timeline["shots"] for beat in shot["beats"]]
    filmed = sum(1 for beat in beats if beat.get("clip"))
    takes = sum(len(beat.get("takes") or []) for beat in beats)
    return {
        "state": "ready" if filmed and filmed == len(beats) else ("part" if filmed else "empty"),
        "scenes": len(beats),
        "filmed": filmed,
        "takes": takes,
        "shots": len(timeline["shots"]),
        "secs": round(timeline.get("total_secs") or 0, 1),
    }


PARTS_DIR = "parts"
_FOLDER_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class ImportRefused(ValueError):
    """A workspace could not be copied into the project; the message says why."""


def resolve(project_dir: Path, raw: str) -> Path:
    """A stored workspace path as a real one.

    A workspace the project owns is stored relative to the project folder
    (`parts/ch01-p1`), so the project can move or be backed up whole; one attached
    from elsewhere is stored absolute, as it always was.
    """
    path = Path(raw)
    return path if path.is_absolute() else Path(project_dir) / path


def workspace_for(project, part_id: str) -> Path | None:
    """The workspace attached to a part, if any."""
    raw = (project.data.get("workspaces") or {}).get(part_id)
    if not raw:
        return None
    path = resolve(project.dir, raw)
    return path if path.exists() else None


def folder_name(part_id: str) -> str:
    """A part id as a folder name inside `parts/`."""
    return _FOLDER_NAME.sub("_", part_id).strip("._")[:80] or "part"


def import_into(project_dir: Path, part_id: str, source: Path) -> str:
    """Copy a workspace into `<project>/parts/<part>/`; return the path to store.

    The source is only read, never moved or changed. The copy lands under a temporary
    name and is renamed into place at the end, so a half-finished copy is never the
    one a part points at.
    """
    source = Path(source).expanduser()
    if not source.is_dir():
        raise ImportRefused("that path is not a folder")
    if not (source / "shots.json").exists():
        raise ImportRefused("that folder has no shots.json — not a workspace")
    source = source.resolve()
    project_dir = Path(project_dir).resolve()
    if source == project_dir or project_dir in source.parents:
        raise ImportRefused("that workspace is already inside this project")
    root = project_dir / PARTS_DIR
    name = folder_name(part_id)
    dest = root / name
    if dest.exists():
        raise ImportRefused(f"{PARTS_DIR}/{name} already exists in this project")
    root.mkdir(parents=True, exist_ok=True)
    staging = root / f".{name}.importing-{secrets.token_hex(4)}"
    try:
        shutil.copytree(source, staging)
        os.replace(staging, dest)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return f"{PARTS_DIR}/{name}"

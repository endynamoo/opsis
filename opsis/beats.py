"""Manual directing: a person writes the beats, no model involved.

The Director asks a language model to turn a passage into filmable beats. That is
the right default, but it is not the only way to work: someone who cannot load a
second model, or who simply has a better idea, should be able to type the beats
themselves and have the pipeline treat them exactly like generated ones.

Writing is journaled the same way a Director run is - the previous `shots.json`
goes into `archive/` first - so a manual edit and an automatic rewrite leave the
same trail.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import shotfile
from .pipeline.director import backup

WORD_LIMIT = 40


class BeatError(ValueError):
    """The submitted beats cannot be saved."""


def clean(beats) -> list[str]:
    """Normalise what a person typed: strip, drop blanks, refuse non-strings."""
    if beats is None:
        raise BeatError("no beats given")
    if isinstance(beats, str):
        beats = [line for line in beats.splitlines()]
    if not isinstance(beats, (list, tuple)):
        raise BeatError("beats must be a list of strings")
    out = []
    for beat in beats:
        if not isinstance(beat, str):
            raise BeatError(f"a beat must be text, not {type(beat).__name__}")
        text = " ".join(beat.split())
        if text:
            out.append(text)
    if not out:
        raise BeatError("at least one beat is needed")
    return out


def too_long(beats: list[str]) -> list[str]:
    """Beats over the word limit - a warning, never a refusal."""
    return [b for b in beats if len(b.split()) > WORD_LIMIT]


def artifacts(folder: Path, shot_number: int) -> dict:
    """What already exists for this shot, so the app can say what is now stale."""
    folder = Path(folder)
    frames = []
    index = 0
    while True:
        path = folder / "frames" / f"shot{shot_number:02d}_b{index}.png"
        if not path.exists():
            break
        frames.append(path.name)
        index += 1
    clips = sorted(p.name for p in (folder / "motion").glob(f"m{shot_number:02d}_*.mp4"))
    audio = folder / "audio" / f"shot{shot_number:02d}.wav"
    return {"frames": frames, "clips": clips,
            "audio": audio.name if audio.exists() else None}


def save(folder: Path, shot_number: int, beats, *,
         limit: int = WORD_LIMIT) -> dict:
    """Replace one shot's beats, keeping a copy of the file that had them."""
    folder = Path(folder)
    shots_path = folder / "shots.json"
    if not shots_path.exists():
        raise BeatError(f"no shots.json in {folder}")
    shots = json.loads(shots_path.read_text(encoding="utf-8"))
    shot = next((s for s in shots if s.get("i") == shot_number), None)
    if shot is None:
        raise BeatError(f"shot {shot_number} is not in this workspace")

    new_beats = clean(beats)
    over = [b for b in new_beats if len(b.split()) > limit]
    if over:
        raise BeatError(f"{len(over)} beat(s) run past {limit} words; split them up")

    def change(current: list[dict]) -> Path:
        # Under the lock, on the file as it is now: a Director or narration write that
        # landed since the read above is kept.
        target = next((s for s in current if s.get("i") == shot_number), None)
        if target is None:
            raise BeatError(f"shot {shot_number} is not in this workspace")
        saved = backup(shots_path)
        target["beats"] = new_beats
        return saved

    saved = shotfile.update(shots_path, change)
    return {"shot": shot_number, "beats": new_beats, "backup": str(saved),
            "artifacts": artifacts(folder, shot_number)}

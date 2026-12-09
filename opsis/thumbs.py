"""A still for a part tile, made on the CPU.

A board of text is a table. A board of pictures is a film: the tile shows one frame of the
part, so a wall of them reads without a word. Source order is cheapest-first - the first
keyframe already on disk, else a frame from the first take - and the result is cached until
the source changes.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from . import proc

SIZE = (320, 180)
QUALITY = 82


def _keyframe(workspace: Path) -> Path | None:
    """The first keyframe of the part, which is the frame the part opens on."""
    shots_path = workspace / "shots.json"
    if not shots_path.exists():
        return None
    try:
        shots = json.loads(shots_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for shot in shots:
        for beat in range(len(shot.get("beats") or [])):
            candidate = workspace / "frames" / f"shot{int(shot.get('i', 0)):02d}_b{beat}.png"
            if candidate.exists():
                return candidate
    return None


def _first_take(workspace: Path) -> Path | None:
    motion = workspace / "motion"
    if not motion.exists():
        return None
    clips = sorted(p for p in motion.glob("m*.mp4") if p.is_file())
    return clips[0] if clips else None


def source_for(workspace: Path) -> Path | None:
    return _keyframe(workspace) or _first_take(workspace)


def thumb_for(workspace: Path, out: Path, *, ffmpeg: str = "ffmpeg") -> Path | None:
    """Write (or reuse) a 320x180 JPEG for this part. None when there is nothing to show."""
    workspace = Path(workspace)
    source = source_for(workspace)
    if source is None:
        return None
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_mtime >= source.stat().st_mtime:
        return out

    if source.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        try:
            with Image.open(source) as image:
                image = image.convert("RGB")
                image.thumbnail(SIZE, Image.LANCZOS)
                canvas = Image.new("RGB", SIZE, (10, 14, 20))
                canvas.paste(image, ((SIZE[0] - image.width) // 2,
                                     (SIZE[1] - image.height) // 2))
                canvas.save(out, "JPEG", quality=QUALITY)
            return out
        except (OSError, ValueError):
            return None

    result = proc.run(
        [ffmpeg, "-v", "error", "-ss", "0.3", "-i", str(source), "-frames:v", "1",
         "-vf", f"scale={SIZE[0]}:{SIZE[1]}:force_original_aspect_ratio=decrease,"
                f"pad={SIZE[0]}:{SIZE[1]}:(ow-iw)/2:(oh-ih)/2:color=0x0a0e14",
         "-y", str(out)],
        check=False, timeout=120)
    if result.returncode != 0 or not out.exists():
        return None
    return out

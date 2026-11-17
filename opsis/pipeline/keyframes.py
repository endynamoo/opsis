"""Identity-locked keyframes (FLUX.2 klein), parameterised for Opsis.

    python -m opsis.pipeline.keyframes shots.json frames_dir \
        [--portrait ref.png] [--identity "..."] [--style "..."] \
        [--seeds 42,17] [--only 3,7] [--steps 4] [--width 832] [--height 464] \
        [--force]

Every beat frame is generated with the project's identity block and, when the
project has a reference image, that image as a second reference, so the same
person appears across the whole part.

Re-rendering a frame archives the old one under `frames/archive/`; nothing is
overwritten in place, and a new frame makes the beat's motion visibly stale
because the clip is now older than its keyframe.

Runs under the keyframes interpreter (config `klein_python`), not Opsis's own.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

DEFAULT_IDENTITY = "One single adult figure only, consistent face and clothing."
DEFAULT_STYLE = ("hand-painted cel animation, gouache painting style, warm amber "
                 "tones, subtle film grain, no text, no watermark")


def archive_previous(frame: Path, archive: Path) -> Path | None:
    """Move an existing frame aside so a re-render never destroys it."""
    if not frame.exists():
        return None
    archive.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(frame.stat().st_mtime))
    target = archive / f"{frame.stem}_{stamp}{frame.suffix}"
    index = 2
    while target.exists():
        target = archive / f"{frame.stem}_{stamp}-{index}{frame.suffix}"
        index += 1
    shutil.move(str(frame), str(target))
    return target


def _wanted(shots: list[dict], only: set[int] | None) -> list[tuple[dict, int, str]]:
    wanted = []
    for shot in shots:
        if only and shot["i"] not in only:
            continue
        beats = shot.get("beats") or [None]
        for k, beat in enumerate(beats):
            wanted.append((shot, k, beat or shot.get("scene") or ""))
    return wanted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="identity-locked keyframes")
    parser.add_argument("shots")
    parser.add_argument("outdir")
    parser.add_argument("--portrait", default=None)
    parser.add_argument("--identity", default=DEFAULT_IDENTITY)
    parser.add_argument("--style", default=DEFAULT_STYLE)
    parser.add_argument("--seeds", default="42")
    parser.add_argument("--only", default=None, help="comma list of shot numbers")
    parser.add_argument("--steps", type=int, default=4)
    parser.add_argument("--width", type=int, default=832)
    parser.add_argument("--height", type=int, default=464)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    archive = outdir / "archive"
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    only = {int(x) for x in args.only.split(",")} if args.only else None

    import torch
    from PIL import Image
    from diffusers import Flux2KleinPipeline

    shots = json.loads(Path(args.shots).read_text(encoding="utf-8"))
    wanted = _wanted(shots, only)

    import os
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

    pipe = Flux2KleinPipeline.from_pretrained("black-forest-labs/FLUX.2-klein-4B",
                                              torch_dtype=torch.bfloat16)
    pipe.enable_model_cpu_offload()
    refs = [Image.open(args.portrait).convert("RGB")] if args.portrait else None

    made = 0
    for shot, k, description in wanted:
        out = outdir / f"shot{shot['i']:02d}_b{k}.png"
        if out.exists() and not args.force:
            print(f"skip {out.name}", flush=True)
            continue
        archive_previous(out, archive)
        prompt = f"{args.identity} {args.style} SCENE: {description}"
        image = pipe(prompt=prompt, image=refs, height=args.height, width=args.width,
                     num_inference_steps=args.steps, guidance_scale=1.0,
                     generator=torch.Generator("cpu").manual_seed(
                         seeds[(shot["i"] + k) % len(seeds)])).images[0]
        image.save(out)
        made += 1
        print(f"shot {shot['i']:02d} b{k} -> {out.name}", flush=True)

    print(f"KEYFRAMES DONE {made} rendered", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

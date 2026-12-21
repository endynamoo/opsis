"""Build a throwaway project and queue one motion job, to measure a real render.

    python tools/vram_probe.py [--frames 81] [--steps 4] [--swap 30]

Makes `%LOCALAPPDATA%\\Opsis\\projects\\vram-probe\\` with one shot and one beat,
copies a real keyframe from the Faraday workspace, synthesises a short narration
so the beat has a wanted length, and queues a `motion` job with the given params.

Then start the worker and watch `<project>/jobs/<id>.json`:
peak VRAM is in `comfy/server_*.log` ("Max allocated memory"), and the take that
appears in `motion/` is the proof the graph ran.

Delete the project afterwards: the app has a DELETE route, or remove the folder.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from opsis import config, jobs, proc, store  # noqa: E402

FARADAY = Path(r"C:\Apps\FaradayFilm\batch\ch01_1-13")


def _keyframe_source() -> Path:
    for candidate in (FARADAY / "frames" / "shot03_b0.png",
                      FARADAY / "frames" / "shot01_b0.png"):
        if candidate.exists():
            return candidate
    raise SystemExit("no keyframe to copy; point FARADAY at a workspace with frames/")


def build(cfg, *, frames: int, steps: int, swap: int, seconds: float,
          quant: str | None = None, model: str | None = None,
          clean: bool = False) -> tuple[Path, dict]:
    if clean:                       # a throwaway: clear old probes, tolerating open logs
        for old in cfg.projects_dir.glob("vram-probe*"):
            shutil.rmtree(old, ignore_errors=True)
    # A fresh name each run: Comfy keeps its log handle inside the project, so
    # reusing a name means trying to delete a file another process has open.
    project = store.create(cfg.projects_dir, f"VRAM probe {time.strftime('%H%M%S')}")
    folder = project.dir / "workspace"
    for name in ("frames", "audio", "motion"):
        (folder / name).mkdir(parents=True, exist_ok=True)

    shots = [{
        "i": 1, "paras": [1], "camera": "static",
        "narration": "A copper loop moves above a plate that glows faintly.",
        "scene": "Faraday at the bench.",
        "beats": ["A hand adjusts a copper loop above a glowing plate."],
    }]
    (folder / "shots.json").write_text(json.dumps(shots), encoding="utf-8")
    shutil.copyfile(_keyframe_source(), folder / "frames" / "shot01_b0.png")

    # A tone with one gap: silencedetect needs a pause to cut a beat.
    proc.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds + 1}",
              "-af", "volume=enable='between(t,2.4,3.0)':volume=0", "-ar", "24000",
              str(folder / "audio" / "shot01.wav")])

    project.data["parts"] = [{"id": "probe-p1", "chapter": "probe", "from": 1, "to": 1}]
    project.data["workspaces"] = {"probe-p1": str(folder)}
    project.data["look"] = {"image": None, "voice": None,
                            "style": "1940s cel animation, warm amber, film grain",
                            "subject": "Faraday at the bench"}
    project.save()

    params = {"frames": frames, "steps": steps, "blocks_to_swap": swap}
    if quant:
        params["quant"] = quant
    if model:
        params["model"] = model
    job = jobs.create(project.dir, "motion", ["01_0"], part_id="probe-p1",
                      params=params)
    return project.dir, job


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=81)
    parser.add_argument("--steps", type=int, default=4)
    parser.add_argument("--swap", type=int, default=30)
    parser.add_argument("--seconds", type=float, default=4.5)
    parser.add_argument("--quant", default=None,
                        help="model quant suffix, e.g. Q3_K_M (default: the config's files)")
    parser.add_argument("--model", default=None,
                        help="a14b (the only motion model; kept so old command lines still parse)")
    parser.add_argument("--clean", action="store_true", help="delete older probe projects first")
    args = parser.parse_args()

    cfg = config.load()
    cfg.ensure_dirs()
    project_dir, job = build(cfg, frames=args.frames, steps=args.steps,
                             swap=args.swap, seconds=args.seconds, quant=args.quant,
                             model=args.model, clean=args.clean)
    print(f"project: {project_dir}")
    print(f"job:     {job['id']}  frames={args.frames} steps={args.steps} "
          f"swap={args.swap} quant={args.quant or 'default'} "
          f"model={args.model or 'a14b'}")
    print(f"watch:   {project_dir / 'jobs' / (job['id'] + '.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

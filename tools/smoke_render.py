"""One real render, end to end, on the card - the check that no unit test can make.

CI has no GPU, so every test in `tests/` is allowed to prove only that a job is
described, queued and reported correctly. Nothing there can tell you whether Comfy
actually survives a render, which is the failure that cost four half-finished
batches. This script is that check, and it is meant to be run by hand twice in a row
after any change to the render path: one pass proves nothing, two in a row proves the
path is not flaky.

What it does, all through the app's own API (`POST .../jobs`, the worker, the queue):

  1. reads the engine status and refuses to start if a job is already running
  2. records how many ComfyUI processes exist and how much VRAM is free
  3. queues ONE beat of ONE kind and waits for it to leave the queue
  4. asserts the state is `done`, the take file exists, and ffprobe gives it a duration
  5. reports peak VRAM, the number of Comfy instances still alive, and the job log

Usage:
    python tools/smoke_render.py --beat 01_0
    python tools/smoke_render.py --beat 03_0 --kind motion --base http://127.0.0.1:8792
    python tools/smoke_render.py --list          # which beats and takes exist

Exit code 0 only when the render succeeded and left exactly one ComfyUI instance
(the supervisor's contract) or none, when the card is free again.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from opsis import config, store, workspace  # noqa: E402

DEFAULT_BASE = "http://127.0.0.1:8792"
DEFAULT_PROJECT = "faraday-researches"
DEFAULT_PART = "ch00-p1"
POLL_SECONDS = 5.0


def get(base: str, path: str, timeout: float = 30.0):
    url = base.rstrip("/") + path
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def post(base: str, path: str, fields: dict):
    data = urllib.parse.urlencode(fields).encode("utf-8")
    request = urllib.request.Request(base.rstrip("/") + path, data=data, method="POST")
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def ffprobe_seconds(path: Path) -> float | None:
    """Duration of a media file, or None when ffprobe cannot read it."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        return float(out.stdout.strip())
    except ValueError:
        return None


def comfy_instances() -> list[int]:
    """Pids of ComfyUI *servers* alive now.

    A uv venv's python.exe is a trampoline: it spawns the base interpreter with the same
    command line, so one server shows up as two processes. Counting those as two
    "instances" is how a healthy box looks broken, so a match whose parent is also a
    match is folded into it.
    """
    if sys.platform != "win32":
        return []
    script = (
        "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and "
        "$_.ProcessId -ne $PID -and "
        "$_.CommandLine -like '*main.py --port*' } | ForEach-Object { "
        "$_.ProcessId; $_.ParentProcessId }"
    )
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                         capture_output=True, text=True, timeout=60)
    numbers = [int(line) for line in out.stdout.split() if line.strip().isdigit()]
    pairs = list(zip(numbers[0::2], numbers[1::2]))
    pids = {pid for pid, _ in pairs}
    return [pid for pid, parent in pairs if parent not in pids]


def vram_free_mb(cfg) -> int | None:
    python = Path((cfg.paths or {}).get("comfy_python") or "")
    if not python.exists():
        return None
    code = ("import torch;f,t=torch.cuda.mem_get_info();print(int(f//1048576))")
    out = subprocess.run([str(python), "-c", code], capture_output=True,
                         text=True, timeout=180)
    try:
        return int(out.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def take_path(workspace_dir: Path, beat: str) -> Path:
    """Where the newest take of that beat lives, per the renderer's naming."""
    folder = Path(workspace_dir) / "motion"
    shot, index = beat.split("_")
    stem = f"m{int(shot):02d}_{int(index)}"
    candidates = sorted(folder.glob(f"{stem}*.mp4"),
                        key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0] if candidates else folder / f"{stem}.mp4"


def beat_text(beat) -> str:
    """Beats are dicts in an Opsis workspace and plain strings in an adopted one."""
    if isinstance(beat, dict):
        return str(beat.get("text") or "")
    return str(beat)


def list_beats(workspace_dir: Path) -> int:
    shots = json.loads((Path(workspace_dir) / "shots.json").read_text("utf-8"))
    total = 0
    for shot in shots:
        beats = shot.get("beats") or []
        for index, beat in enumerate(beats):
            total += 1
            have = take_path(workspace_dir, f"{shot['i']:02d}_{index}")
            mark = "take" if have.exists() else "----"
            print(f"  {shot['i']:02d}_{index}  {mark}  {beat_text(beat)[:60]}")
    return total


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--project", default=DEFAULT_PROJECT)
    parser.add_argument("--part", default=DEFAULT_PART)
    parser.add_argument("--beat", help="e.g. 01_0")
    parser.add_argument("--kind", default="motion",
                        choices=["motion", "keyframes", "voice"])
    parser.add_argument("--list", action="store_true", help="show beats and exit")
    parser.add_argument("--timeout", type=float, default=3600.0)
    args = parser.parse_args()

    cfg = config.load()
    project = store.load(Path(cfg.projects_dir), args.project)
    project_dir = Path(cfg.projects_dir) / args.project
    folder = workspace.workspace_for(project, args.part)
    if folder is None:
        print(f"no workspace is attached to {args.part}; attach one in the app first")
        return 2

    if args.list or not args.beat:
        print(f"{args.project} {args.part}  ({folder})")
        list_beats(folder)
        if not args.beat:
            print("\npass --beat NN_K to render one")
            return 0
        return 0

    engine_status = get(args.base, "/api/engine")
    print(f"engine: {engine_status['state']}  worker: {engine_status['worker']['alive']}  "
          f"queued: {engine_status['queued']}")
    if engine_status["state"] == "working":
        print("a job is already running; wait or cancel it first")
        return 2
    if not engine_status["worker"]["alive"]:
        print("worker is not running: start the OpsisWorker task first")
        return 2

    before_instances = comfy_instances()
    before_free = vram_free_mb(cfg)
    print(f"before: {len(before_instances)} comfy instance(s), "
          f"VRAM free {before_free} MB" if before_free else
          f"before: {len(before_instances)} comfy instance(s)")

    before_path = take_path(folder, args.beat)
    before_mtime = before_path.stat().st_mtime if before_path.exists() else 0.0

    job = post(args.base,
               f"/api/projects/{args.project}/parts/{args.part}/jobs",
               {"kind": args.kind, "targets": args.beat, "params": "{}"})
    print(f"queued {args.kind} job {job['id']} for {args.beat}")

    started = time.time()
    state = "queued"
    while time.time() - started < args.timeout:
        time.sleep(POLL_SECONDS)
        listed = get(args.base, f"/api/projects/{args.project}/jobs")
        mine = [item for item in listed if item["id"] == job["id"]]
        if not mine:
            continue
        state = mine[0]["state"]
        if state in ("done", "failed", "cancelled"):
            detail = (mine[0].get("detail") or "").strip()
            break
    elapsed = time.time() - started

    after_instances = comfy_instances()
    after_free = vram_free_mb(cfg)
    ok = state == "done"
    # Re-resolve: a render appends a NEW take (m01_2_t2.mp4), it does not overwrite the
    # one that was current when the job was queued. Comparing against the old path made
    # a successful render report "no new take appeared".
    target = take_path(folder, args.beat)
    fresh = target.exists() and (target.name != before_path.name
                                 or target.stat().st_mtime > before_mtime)
    seconds = ffprobe_seconds(target)

    print(f"\n{args.kind} {args.beat}: {state} in {elapsed / 60:.1f} min")
    print(f"take: {target.name}  fresh: {fresh}  duration: {seconds}")
    print(f"after: {len(after_instances)} comfy instance(s)"
          + (f", VRAM free {after_free} MB" if after_free else ""))
    if state != "done":
        print(f"detail: {detail}")

    problems = []
    if state != "done":
        problems.append(f"job ended {state}")
    if not fresh:
        problems.append("no new take appeared")
    if seconds is None or seconds <= 0.5:
        problems.append("the take has no readable duration")
    if len(after_instances) > 1:
        problems.append(f"{len(after_instances)} ComfyUI instances are alive, expected at most 1")
    if problems:
        print("\nFAIL: " + "; ".join(problems))
        return 1
    print("\nPASS: one beat rendered and the take is readable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

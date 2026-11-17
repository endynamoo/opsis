"""Real job executors.

Only `assemble` is wired so far: it is CPU-only and already proven. The rendering
kinds need the vendored renderers (keyframes via klein, motion via Comfy/WanVideo,
voice via Chatterbox) and they land with the M4 extent that can be exercised on
the GPU — until then they fail with a clear reason instead of pretending.
"""
from __future__ import annotations

import sys
from pathlib import Path

from . import jobs, proc, store, workspace

REPO = Path(__file__).resolve().parents[1]


class ExecutorUnavailable(RuntimeError):
    """The stage is not wired up yet, or its backend is missing."""


def _load(project_dir: Path) -> store.Project:
    project_dir = Path(project_dir)
    return store.load(project_dir.parent, project_dir.name)


def _workspace(project_dir: Path, part_id: str) -> Path:
    project = _load(project_dir)
    folder = workspace.workspace_for(project, part_id)
    if folder is None:
        raise ExecutorUnavailable(f"no workspace attached to part {part_id}")
    return folder


def assemble(project_dir: Path, job: dict, cfg) -> str:
    """Cut the part's film from what is on disk. Honours takes.json and edits.json."""
    folder = _workspace(project_dir, job.get("part") or "")
    shots = folder / "shots.json"
    if not shots.exists():
        raise ExecutorUnavailable(f"{folder} has no shots.json")
    out = folder / f"{folder.name}.mp4"
    log = jobs.log_path(project_dir, job)
    proc.run([sys.executable, "-m", "opsis.pipeline.assemble",
              str(shots), str(folder / "frames"), str(folder / "audio"),
              str(out), str(folder / "motion")],
             cwd=REPO, log_path=log)
    return f"assembled {out.name}"


def _pending(kind: str):
    def executor(project_dir: Path, job: dict, cfg):
        raise ExecutorUnavailable(
            f"{kind} rendering is not wired yet: it needs the vendored renderer "
            f"and the GPU worker")
    return executor


EXECUTORS = {
    "assemble": assemble,
    "keyframes": _pending("keyframes"),
    "motion": _pending("motion"),
    "voice": _pending("voice"),
}


def build(cfg):
    """The executor the worker runs: one callable dispatching on job kind."""
    def execute(project_dir: Path, job: dict, cfg=cfg):
        kind = job.get("kind")
        handler = EXECUTORS.get(kind)
        if handler is None:
            raise ExecutorUnavailable(f"unknown job kind: {kind}")
        return handler(project_dir, job, cfg)
    return execute

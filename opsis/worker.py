"""The worker: the only process allowed to hold the GPU.

It runs outside the app (started through a scheduled task, so closing the window
or losing the editor session cannot kill a render), claims one job at a time from
any project, and writes both the job state and a heartbeat the cockpit reads.

An executor is a callable `(project_dir, job, cfg) -> str`. Real ones live in
`opsis.executors`; tests pass a stub.
"""
from __future__ import annotations

import json
import os
import socket
import time
import traceback
from pathlib import Path

from . import jobs

HEARTBEAT = "worker.json"
STOP_FILE = "worker.stop"
HEARTBEAT_STALE_SECONDS = 20


def heartbeat_path(data_dir: Path) -> Path:
    return Path(data_dir) / HEARTBEAT


def _write_heartbeat(data_dir: Path, payload: dict) -> None:
    path = heartbeat_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_heartbeat(data_dir: Path) -> dict | None:
    path = heartbeat_path(data_dir)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def alive(data_dir: Path, stale_after: float = HEARTBEAT_STALE_SECONDS) -> bool:
    beat = read_heartbeat(data_dir)
    if not beat:
        return False
    return (time.time() - float(beat.get("at", 0))) < stale_after


def _append(log: Path, text: str) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8", errors="replace") as handle:
        handle.write(text.rstrip() + "\n")


def run_once(cfg, executor, worker_id: str = "worker", log_tail: int = 400) -> dict | None:
    """Claim and run one job. Returns the finished job, or None if the queue is empty."""
    claimed = jobs.claim_any(cfg.projects_dir, worker_id)
    if claimed is None:
        return None
    project_dir, job = claimed
    log = jobs.log_path(project_dir, job)
    _write_heartbeat(cfg.data_dir, {
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "worker": worker_id,
        "job": job["id"],
        "kind": job["kind"],
        "project": Path(project_dir).name,
        "at": time.time(),
    })
    _append(log, f"=== {job['kind']} {job['id']} targets={','.join(job['targets'])} "
                 f"params={json.dumps(job.get('params') or {})}")

    try:
        detail = executor(project_dir, job, cfg) or "ok"
        finished = jobs.finish(project_dir, job, "done", str(detail)[:log_tail])
        _append(log, f"=== done: {detail}")
    except Exception as exc:  # noqa: BLE001 - a job must fail loudly, not kill the worker
        trace = traceback.format_exc()
        _append(log, trace)
        detail = f"{type(exc).__name__}: {exc}"
        finished = jobs.finish(project_dir, job, "failed", detail[:log_tail])
        _append(log, f"=== failed: {detail}")
    finally:
        jobs.release_claim(project_dir, job["id"])

    _write_heartbeat(cfg.data_dir, {
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "worker": worker_id,
        "job": None,
        "at": time.time(),
    })
    return finished


def stop_requested(cfg) -> bool:
    return (Path(cfg.data_dir) / STOP_FILE).exists()


def request_stop(cfg) -> Path:
    path = Path(cfg.data_dir) / STOP_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(time.time()), encoding="utf-8")
    return path


def clear_stop(cfg) -> None:
    (Path(cfg.data_dir) / STOP_FILE).unlink(missing_ok=True)


def run_forever(cfg, executor, *, poll: float = 2.0, max_jobs: int | None = None,
                worker_id: str = "worker", on_idle=None) -> int:
    """The worker loop. Exits on the stop file, max_jobs, or Ctrl-C."""
    done = 0
    try:
        while True:
            if stop_requested(cfg):
                break
            job = run_once(cfg, executor, worker_id)
            if job is None:
                if on_idle:
                    on_idle()
                time.sleep(poll)
                continue
            done += 1
            if max_jobs is not None and done >= max_jobs:
                break
    except KeyboardInterrupt:
        pass
    finally:
        _write_heartbeat(cfg.data_dir, {
            "pid": os.getpid(), "host": socket.gethostname(),
            "worker": worker_id, "job": None, "at": 0,
        })
    return done

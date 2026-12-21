"""Render jobs: what to render, and where that request lives.

A job is a JSON file under `<project>/jobs/<id>.json`. The app writes it; a worker
outside the app claims it, runs it and writes the state back. Nothing about a job
touches the GPU inside the web process.

States: queued -> running -> done | failed, plus cancelled from any non-final
state. Claiming is atomic across processes via an O_EXCL claim file, so two
workers can never run the same job.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

# Writes are serialised inside a process (threads racing for one job) and retried
# across processes: on Windows an os.replace can fail while another reader holds
# the destination open, which shows up as WinError 5.
_WRITE_LOCK = threading.Lock()
ROTATE_ATTEMPTS = 6

KINDS = ("storyboard", "keyframes", "motion", "voice", "assemble", "director", "continuity")
FINISHED = ("done", "failed", "cancelled")


class Cancelled(RuntimeError):
    """Raised by a running job that noticed its own record was cancelled."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def jobs_dir(project_dir: Path) -> Path:
    return Path(project_dir) / "jobs"


_JOB_ID = re.compile(r"[0-9a-f]{8}")


def _path(project_dir: Path, job_id: str) -> Path:
    """A job's record. Ids are `secrets.token_hex(4)`; nothing else names a job."""
    if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
        raise FileNotFoundError(job_id)
    return jobs_dir(project_dir) / f"{job_id}.json"


def create(project_dir: Path, kind: str, targets: list[str], *,
           part_id: str = "", params: dict | None = None) -> dict:
    """Queue a job. `targets` are beat keys ('03_2') or shot numbers as strings."""
    if kind not in KINDS:
        raise ValueError(f"unknown job kind: {kind}")
    targets = [str(t) for t in targets]
    if not targets:
        raise ValueError("a job needs at least one target")

    project_dir = Path(project_dir)
    folder = jobs_dir(project_dir)
    folder.mkdir(parents=True, exist_ok=True)
    job_id = secrets.token_hex(4)
    seq = max((j.get("seq", 0) for j in list_for(project_dir)), default=0) + 1
    job = {
        "id": job_id,
        "kind": kind,
        "part": part_id,
        "targets": targets,
        "params": params or {},
        "state": "queued",
        "detail": "",
        "log": f"jobs/{job_id}.log",
        "created": _now(),
        "created_ns": time.time_ns(),
        "seq": seq,
        "started": None,
        "ended": None,
        "worker": None,
    }
    _write(project_dir, job)
    return job


def _write(project_dir: Path, job: dict) -> None:
    """Replace a job record atomically.

    The temp name is unique per writer: the app (cancel) and the worker (finish)
    are different processes, so a shared `<id>.json.tmp` let one replace move the
    other's half-written file, or fail on a file the other had already moved.
    """
    path = _path(project_dir, job["id"])
    tmp = path.with_name(f"{job['id']}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    payload = json.dumps(job, indent=1, ensure_ascii=False)
    with _WRITE_LOCK:
        tmp.write_text(payload, encoding="utf-8")
        try:
            for attempt in range(ROTATE_ATTEMPTS):
                try:
                    os.replace(tmp, path)
                    return
                except PermissionError:
                    if attempt == ROTATE_ATTEMPTS - 1:
                        raise
                    time.sleep(0.02 * (attempt + 1))
        finally:
            tmp.unlink(missing_ok=True)


def load(project_dir: Path, job_id: str) -> dict:
    path = _path(project_dir, job_id)
    if not path.exists():
        raise FileNotFoundError(job_id)
    return json.loads(path.read_text(encoding="utf-8"))


def list_for(project_dir: Path) -> list[dict]:
    folder = jobs_dir(project_dir)
    if not folder.exists():
        return []
    jobs = []
    for path in sorted(folder.glob("*.json")):
        try:
            jobs.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(jobs, key=lambda j: (j.get("seq", 0), j.get("created_ns") or 0, j.get("id", "")))


def active_for(project_dir: Path) -> list[dict]:
    return [j for j in list_for(project_dir) if j.get("state") not in FINISHED]


def _cancel_marker(project_dir: Path, job_id: str) -> Path:
    return _path(project_dir, job_id).with_suffix(".cancel")


def cancel_requested(project_dir: Path, job_id: str) -> bool:
    """True once anyone has asked to cancel this job.

    The marker file is the authority: the job record can be rewritten by a worker
    that read it a moment before the cancel landed, but nothing removes the marker.
    """
    try:
        if _cancel_marker(project_dir, job_id).exists():
            return True
        return load(project_dir, job_id).get("state") == "cancelled"
    except (FileNotFoundError, OSError, ValueError):
        return False


def cancel(project_dir: Path, job_id: str) -> dict:
    job = load(project_dir, job_id)
    if job["state"] in FINISHED:
        return job
    # Marker first, record second: a claim or a running job that misses the record
    # still finds the marker on its next check.
    _cancel_marker(project_dir, job_id).write_text(_now(), encoding="utf-8")
    job = load(project_dir, job_id)
    if job["state"] in FINISHED:
        return job
    job.update(state="cancelled", ended=_now(), detail="cancelled before it finished")
    _write(project_dir, job)
    return job


def finish(project_dir: Path, job: dict, state: str, detail: str = "") -> dict:
    job.update(state=state, ended=_now(), detail=detail)
    _write(project_dir, job)
    return job


def claim(project_dir: Path, worker_id: str) -> dict | None:
    """Atomically take the oldest queued job of one project for this worker."""
    project_dir = Path(project_dir)
    for job in list_for(project_dir):
        if job.get("state") != "queued":
            continue
        claimed = _claim_one(project_dir, job, worker_id)
        if claimed:
            return claimed
    return None


def _claim_one(project_dir: Path, job: dict, worker_id: str) -> dict | None:
    """Take this one queued job, or None if another worker or a cancel got it first."""
    claim_path = jobs_dir(project_dir) / f"{job['id']}.claim"
    try:
        handle = os.open(claim_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return None  # another worker got there first
    except OSError:
        return None
    os.close(handle)
    try:
        claim_path.write_text(worker_id, encoding="utf-8")
        # Read it again under the claim: a cancel that landed after the listing
        # must win, not be overwritten with "running".
        job = load(project_dir, job["id"])
        if job.get("state") != "queued" or cancel_requested(project_dir, job["id"]):
            claim_path.unlink(missing_ok=True)
            return None
        job.update(state="running", started=_now(), worker=worker_id)
        _write(project_dir, job)
        # A cancel can land between that read and this write. Its marker is still
        # there, so give the job back as cancelled instead of running it.
        if cancel_requested(project_dir, job["id"]):
            finish(project_dir, job, "cancelled", "cancelled before it started")
            claim_path.unlink(missing_ok=True)
            return None
    except BaseException:
        # A claim file with a queued job behind it blocks that job for good.
        claim_path.unlink(missing_ok=True)
        raise
    return job


def scan(projects_root: Path) -> list[Path]:
    """Every project directory under a root that has a project.json."""
    root = Path(projects_root)
    if not root.exists():
        return []
    return sorted(p for p in root.iterdir() if (p / "project.json").exists())


def claim_any(projects_root: Path, worker_id: str) -> tuple[Path, dict] | None:
    """Claim the oldest queued job across every project (one GPU, one queue).

    Oldest by creation time, not by project name: walking projects in name order let
    a busy project early in the alphabet starve every project after it.
    """
    queued = [(job.get("created_ns") or 0, str(project_dir), job.get("seq", 0), project_dir, job)
              for project_dir in scan(projects_root)
              for job in list_for(project_dir)
              if job.get("state") == "queued"]
    queued.sort(key=lambda row: row[:3])
    for _ns, _name, _seq, project_dir, job in queued:
        claimed = _claim_one(project_dir, job, worker_id)
        if claimed:
            return project_dir, claimed
    return None


def recover_orphans(projects_root: Path, reason: str) -> list[dict]:
    """Fail every job left `running` by a worker that is gone.

    Only the single worker that owns the queue may call this, at start-up: any job
    still marked running then belongs to a process that was killed or crashed, and
    would otherwise show as "working" forever.
    """
    recovered = []
    for project_dir in scan(projects_root):
        for job in list_for(project_dir):
            if job.get("state") != "running":
                continue
            try:
                recovered.append(finish(project_dir, job, "failed", reason))
            except (OSError, ValueError):
                continue
            release_claim(project_dir, job["id"])
    return recovered


def release_claim(project_dir: Path, job_id: str) -> None:
    claim = jobs_dir(Path(project_dir)) / f"{job_id}.claim"
    claim.unlink(missing_ok=True)


def log_path(project_dir: Path, job: dict) -> Path:
    return Path(project_dir) / job.get("log", f"jobs/{job['id']}.log")

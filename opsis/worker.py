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
import sys
import threading
import time
import traceback
from pathlib import Path

from . import heartbeat, jobs

HEARTBEAT = "worker.json"
LOCK = "worker.lock"
STOP_FILE = "worker.stop"
HEARTBEAT_STALE_SECONDS = 20


def heartbeat_path(data_dir: Path) -> Path:
    return Path(data_dir) / HEARTBEAT


_LOCK_HANDLE = None


def claim_single_instance(cfg) -> bool:
    """Become the machine's only worker; False when another one already is.

    The lock is held by an open handle, so the OS releases it when this process dies -
    no stale-pid guessing. Two workers must never coexist: with hotswap on, one job
    stops ComfyUI to free the card while the other is rendering on it.
    """
    global _LOCK_HANDLE
    path = Path(cfg.data_dir) / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("0", encoding="utf-8")
    handle = open(path, "r+")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:  # pragma: no cover - the app ships for Windows, but keep it portable
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    if _LOCK_HANDLE is not None:  # a claim on another data dir replaces this one
        release_single_instance()
    _LOCK_HANDLE = handle          # keep it open for the life of the process
    return True


def release_single_instance() -> None:
    """Give the lock back (tests, and a clean exit)."""
    global _LOCK_HANDLE
    handle, _LOCK_HANDLE = _LOCK_HANDLE, None
    if handle is None:
        return
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    handle.close()


def _write_heartbeat(data_dir: Path, payload: dict) -> None:
    """Write the heartbeat, tolerating a reader holding the file open.

    Windows refuses the replace while another process reads the destination, and a
    status file must never be the reason the worker dies — so the final failure is
    swallowed rather than raised.
    """
    path = heartbeat_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    # The beat thread and the main thread both write it; one temp name each.
    tmp = path.with_name(f"{path.stem}.{threading.get_ident()}.tmp")
    text = json.dumps(payload, indent=1)
    for attempt in range(6):
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            return
        except OSError:
            if attempt == 5:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                return
            time.sleep(0.02 * (attempt + 1))


def read_heartbeat(data_dir: Path, attempts: int = 8) -> dict | None:
    """Read the heartbeat, or None if there is none.

    The beat thread replaces the file every few seconds, and on Windows opening it
    in the middle of that replace fails. Treating that moment as "no heartbeat"
    made a busy worker look offline, so a failed read is retried briefly first.
    """
    path = heartbeat_path(data_dir)
    for attempt in range(attempts):
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            if attempt == attempts - 1:
                return None
            time.sleep(0.005 * (attempt + 1))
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
    # Keep saying "I am alive and this is what I am on" for the whole render, not
    # just at the start: a minutes-long job is exactly when the status matters.
    beat = heartbeat.Beat(cfg.data_dir, heartbeat.payload(
        worker_id, job, kind=job["kind"], project=Path(project_dir).name))
    beat.start()
    _append(log, f"=== {job['kind']} {job['id']} targets={','.join(job['targets'])} "
                 f"params={json.dumps(job.get('params') or {})}")

    state, detail, interrupted = "done", "", None
    try:
        detail = str(executor(project_dir, job, cfg) or "ok")[:log_tail]
        state = "done"
    except Exception as exc:  # noqa: BLE001 - a job must fail loudly, not kill the worker
        trace = traceback.format_exc()
        _append(log, trace)
        detail = f"{type(exc).__name__}: {exc}"[:log_tail]
        state = "failed"
    except BaseException as exc:  # Ctrl-C, SystemExit: record it, then let it stop us
        interrupted = exc
        detail = f"interrupted ({type(exc).__name__}) - the worker stopped mid-job"
        state = "failed"
    finally:
        beat.stop()
        jobs.release_claim(project_dir, job["id"])

    # A cancel can land while the job runs. It wins: overwriting it with done or
    # failed would tell the person who cancelled that the work still happened.
    try:
        current = jobs.load(project_dir, job["id"])
    except (OSError, ValueError):
        current = {}
    if current.get("state") == "cancelled":
        _append(log, "=== cancelled while running; the job record stays cancelled")
        finished = current
    elif jobs.cancel_requested(project_dir, job["id"]):
        # The cancel's marker landed but its record write lost to ours: still a cancel.
        _append(log, "=== cancelled while running")
        finished = jobs.finish(project_dir, job, "cancelled", "cancelled while running")
    else:
        _append(log, f"=== {state}: {detail}")
        finished = jobs.finish(project_dir, job, state, detail)

    _write_heartbeat(cfg.data_dir, {
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "worker": worker_id,
        "job": None,
        "at": time.time(),
    })
    if interrupted is not None:
        raise interrupted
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

    def beat(job_id: str | None = None) -> None:
        _write_heartbeat(cfg.data_dir, {
            "pid": os.getpid(), "host": socket.gethostname(),
            "worker": worker_id, "job": job_id, "at": time.time(),
        })

    beat()  # an idle worker is alive: the cockpit must not call it dead between jobs
    try:
        while True:
            if stop_requested(cfg):
                break
            try:
                job = run_once(cfg, executor, worker_id)
            except Exception:  # noqa: BLE001 - one bad file must not end the worker
                print("worker: " + traceback.format_exc().rstrip(), file=sys.stderr, flush=True)
                beat()
                time.sleep(poll)
                continue
            if job is None:
                if on_idle:
                    on_idle()
                beat()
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

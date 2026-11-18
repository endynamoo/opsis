"""What the engine is doing, in one object the window can render.

The UI must never guess: "idle" and "nothing loaded" and "a render died ten minutes
ago" look identical from the outside, and that ambiguity is what makes a long batch
feel broken. Everything here is measured, not inferred from a clock:

- worker liveness comes from the heartbeat the worker writes while it holds the queue
  lock, so a killed worker goes stale in seconds rather than at the next poll
- "loaded" comes from the port each model server actually listens on
- "working" comes from the job the worker says it is running, with its own start time
- "error" comes from the newest finished job, and only when it finished badly
"""
from __future__ import annotations

import json
import socket
from datetime import datetime
from pathlib import Path

from . import jobs, worker

# A job that failed longer ago than this stops colouring the whole engine red.
ERROR_MEMORY_SECONDS = 1800.0

STATE_OFFLINE = "offline"
STATE_ERROR = "error"
STATE_WORKING = "working"
STATE_IDLE = "idle"
STATE_UNLOADED = "unloaded"


def _parse(moment) -> datetime | None:
    if moment in (None, ""):
        return None
    if isinstance(moment, datetime):
        return moment
    if isinstance(moment, (int, float)):
        return datetime.fromtimestamp(float(moment))
    try:
        return datetime.fromisoformat(str(moment))
    except ValueError:
        return None


def _seconds_since(moment, now: datetime) -> float | None:
    stamp = _parse(moment)
    if stamp is None:
        return None
    return max(0.0, (now - stamp).total_seconds())


def _listening(port: int | None, host: str = "127.0.0.1") -> bool:
    """True when something accepts connections on that port right now."""
    if not port:
        return False
    try:
        with socket.create_connection((host, int(port)), timeout=0.4):
            return True
    except OSError:
        return False


def _comfy_port(cfg) -> int | None:
    base = (cfg.paths or {}).get("comfy_url") or "http://127.0.0.1:8189"
    tail = str(base).rstrip("/").rsplit(":", 1)
    try:
        return int(tail[1])
    except (IndexError, ValueError):
        return 8189


def models(cfg, probe=None) -> dict:
    """Which model servers are up. Presence of a port is the whole test."""
    probe = probe or _listening
    lane = None
    try:
        lane = (cfg.paths or {}).get("director_port") or 8091
    except AttributeError:
        lane = 8091
    return {
        "comfy": {"port": _comfy_port(cfg), "up": probe(_comfy_port(cfg))},
        "director": {"port": lane, "up": probe(lane)},
    }


def _latest_across(projects_root: Path) -> dict | None:
    newest = None
    for folder in jobs.scan(projects_root):
        for job in jobs.list_for(folder):
            if newest is None or job.get("seq", 0) > newest.get("seq", 0):
                newest = {**job, "project_dir": str(folder)}
    return newest


def status(cfg, now: datetime | None = None, probe=None) -> dict:
    """One object: state, why, what is loaded, and the job in hand."""
    now = now or datetime.now()
    projects_root = Path(cfg.projects_dir)
    beat = worker.read_heartbeat(cfg.data_dir)
    alive = worker.alive(cfg.data_dir)
    loaded = models(cfg, probe=probe)

    running = None
    queued = 0
    for folder in jobs.scan(projects_root):
        for job in jobs.list_for(folder):
            if job.get("state") == "running":
                running = {**job, "project_dir": str(folder)}
            elif job.get("state") == "queued":
                queued += 1

    body = {
        "state": STATE_OFFLINE,
        "worker": {
            "alive": alive,
            "pid": (beat or {}).get("pid"),
            "name": (beat or {}).get("worker"),
            "seen_ago": _seconds_since((beat or {}).get("at"), now) if beat else None,
        },
        "models": loaded,
        "any_model_up": any(model["up"] for model in loaded.values()),
        "queued": queued,
        "job": None,
        "error": None,
        "checked_at": now.isoformat(timespec="seconds"),
    }

    if running:
        started = running.get("started") or running.get("created")
        body["job"] = {
            "id": running["id"],
            "kind": running.get("kind"),
            "project": Path(str(running.get("project_dir", ""))).name,
            "targets": running.get("targets") or [],
            "elapsed": _seconds_since(started, now),
            "detail": running.get("detail") or "",
        }

    if not alive:
        body["state"] = STATE_OFFLINE
        return body

    if running or queued:
        body["state"] = STATE_WORKING
        return body

    newest = _latest_across(projects_root)
    if newest and newest.get("state") == "failed":
        # jobs.finish() writes "ended"; earlier records used "finished"/"updated".
        # Reading only the last two made a failure colour the engine red forever.
        age = _seconds_since(newest.get("ended") or newest.get("finished")
                             or newest.get("updated"), now)
        if age is None or age <= ERROR_MEMORY_SECONDS:
            body["state"] = STATE_ERROR
            body["error"] = {
                "id": newest["id"],
                "kind": newest.get("kind"),
                "detail": (newest.get("detail") or "").strip(),
                "ago": age,
            }
            return body

    body["state"] = STATE_IDLE if body["any_model_up"] else STATE_UNLOADED
    return body


def dumps(cfg, now: datetime | None = None) -> str:
    return json.dumps(status(cfg, now))

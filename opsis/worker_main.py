"""Worker entry point: `python -m opsis.worker_main [--once] [--jobs N]`.

Runs outside the app. scripts/run_worker.ps1 registers it as a scheduled task so
closing the window (or losing the editor session) cannot kill a render.

One worker per machine, enforced by an OS-held lock: two workers used to start, and
with hotswap enabled they fought over the GPU - one job's "make room for Comfy"
stopped the very server the other job was rendering on.
"""
from __future__ import annotations

import argparse
import os
import socket

from . import config, executors, jobs, worker


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opsis render worker")
    parser.add_argument("--once", action="store_true", help="run at most one job and exit")
    parser.add_argument("--jobs", type=int, default=None, help="stop after N jobs")
    parser.add_argument("--poll", type=float, default=2.0, help="seconds between queue checks")
    parser.add_argument("--id", default=None, help="worker id (defaults to host-pid)")
    args = parser.parse_args(argv)

    cfg = config.load()
    cfg.ensure_dirs()
    name = args.id or f"{socket.gethostname()}-{os.getpid()}"
    execute = executors.build(cfg)

    if not worker.claim_single_instance(cfg):
        print("another worker already owns this queue; exiting")
        return 0

    # This process owns the queue now, so a job still marked running was left by
    # a worker that died; and a stop file from before this start is stale - starting
    # the worker is the newer request.
    for job in jobs.recover_orphans(cfg.projects_dir, "the worker stopped while this job was running"):
        print(f"recovered {job['kind']} {job['id']}: marked failed")
    worker.clear_stop(cfg)

    if args.once:
        finished = worker.run_once(cfg, execute, name)
        if finished is None:
            print("no jobs queued")
            return 0
        print(f"{finished['kind']} {finished['id']}: {finished['state']} — {finished['detail']}")
        return 0 if finished["state"] == "done" else 1

    count = worker.run_forever(cfg, execute, poll=args.poll,
                               max_jobs=args.jobs, worker_id=name)
    print(f"worker {name} stopped after {count} job(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""The only module allowed to spawn a process.

`tests/test_spawn_guard.py` fails if any other module in `opsis/` (outside the
vendored `opsis/pipeline/`) calls subprocess/os.system directly. Keeping one door
means windowed builds never flash a console and every job has one log file.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000
FLAGS = CREATE_NO_WINDOW if IS_WIN else 0


class Stopped(RuntimeError):
    """`should_stop` asked for it: the child (and its children) were killed."""


class TimedOut(RuntimeError):
    """The timeout passed: the child (and its children) were killed."""


def kill_tree(pid: int) -> None:
    """Kill a child and everything it started. Best effort; never raises."""
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=30, creationflags=FLAGS)
        else:  # pragma: no cover - the app ships for Windows
            os.kill(pid, 9)
    except (OSError, subprocess.SubprocessError):
        pass


def _supervise(cmd, kwargs, stdout, stderr, timeout, should_stop, poll):
    """Popen and wait, killing the tree on timeout or when asked to stop.

    A job's child can run for hours; `subprocess.run` would block through a cancel
    and forever on a hang, with the worker still beating "working".
    """
    child = subprocess.Popen(cmd, stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL,
                             cwd=kwargs["cwd"], env=kwargs["env"],
                             creationflags=kwargs["creationflags"])
    deadline = time.monotonic() + timeout if timeout else None
    while True:
        try:
            code = child.wait(timeout=poll)
            return subprocess.CompletedProcess(cmd, code)
        except subprocess.TimeoutExpired:
            pass
        reason = None
        if should_stop is not None:
            try:
                if should_stop():
                    reason = "stopped"
            except Exception:  # noqa: BLE001 - a broken check must not orphan the child
                reason = None
        if reason is None and deadline is not None and time.monotonic() > deadline:
            reason = "timeout"
        if reason is None:
            continue
        kill_tree(child.pid)
        try:
            child.wait(timeout=30)
        except subprocess.TimeoutExpired:
            child.kill()
        if reason == "timeout":
            raise TimedOut(f"ran past {timeout:.0f}s: {' '.join(cmd[:3])}")
        raise Stopped(f"stopped: {' '.join(cmd[:3])}")


def run(cmd, *, cwd=None, log_path=None, timeout=None, check=True, env=None,
        should_stop=None, poll=1.0):
    """Run a command with no console window.

    With ``log_path`` both streams are appended to that file (jobs read them);
    without it both are captured and returned. With ``should_stop`` (log_path
    only) the child is polled, and killed with its children as soon as
    should_stop() is true (`Stopped`) or the timeout passes (`TimedOut`).
    """
    cmd = [str(c) for c in cmd]
    kwargs = {
        "cwd": str(cwd) if cwd else None,
        "env": env,
        "timeout": timeout,
        "check": False,
        "creationflags": FLAGS,
    }
    if log_path:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8", errors="replace") as fh:
            fh.write("\n=== " + " ".join(cmd) + " ===\n")
            fh.flush()
            if should_stop is not None:
                r = _supervise(cmd, kwargs, fh, subprocess.STDOUT, timeout, should_stop, poll)
            else:
                r = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, **kwargs)
    else:
        r = subprocess.run(cmd, capture_output=True, text=True, **kwargs)

    if check and r.returncode:
        detail = ""
        if not log_path:
            tail = (r.stderr or r.stdout or "").strip()[-600:]
            detail = f"\n{tail}" if tail else ""
        raise RuntimeError(
            f"command failed ({r.returncode}): {' '.join(cmd)}{detail}"
        )
    return r


def spawn(cmd, *, cwd=None, log_path=None, env=None):
    """Start a long-lived child (a server) and return at once.

    `run()` waits for the command to finish, which is wrong for anything that
    stays up: ComfyUI never exits, so waiting on it blocks the caller forever.
    """
    cmd = [str(c) for c in cmd]
    handle = None
    if log_path:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        handle = open(log_path, "a", encoding="utf-8", errors="replace")
        handle.write("\n=== " + " ".join(cmd) + " ===\n")
        handle.flush()
    try:
        return subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle or subprocess.DEVNULL,
            stderr=subprocess.STDOUT if handle else subprocess.DEVNULL,
            creationflags=FLAGS,
        )
    finally:
        if handle:
            handle.close()


def which(exe: str) -> str | None:
    """Resolved path of an executable, or None. Never spawns anything."""
    return shutil.which(exe)


# -- who is on the machine ------------------------------------------------
# The Comfy supervisor needs to tell its own server from a stray one, and to name
# a process that is holding the card. These are read-only queries, but they are
# still processes, so they live behind the same door as everything else.

def processes() -> list[tuple[int, str]]:
    """(pid, command line) for every process that has a command line."""
    if not IS_WIN:
        return []
    script = ('Get-CimInstance Win32_Process | Where-Object { $_.CommandLine } | '
              'ForEach-Object { "$($_.ProcessId)|$($_.CommandLine)" }')
    result = run(["powershell", "-NoProfile", "-Command", script], check=False, timeout=60)
    found = []
    for line in (result.stdout or "").splitlines():
        head, _, command = line.partition("|")
        head = head.strip()
        if head.isdigit():
            found.append((int(head), command.strip()))
    return found


def parents() -> dict[int, int]:
    """pid -> parent pid for every process. One call, used to avoid killing a family.

    A uv venv's python.exe is a trampoline: it starts the base interpreter with the
    same command line, so one server appears twice. Killing "the other copy" therefore
    kills the parent of the instance you meant to keep, and the child dies with it.
    """
    if not IS_WIN:
        return {}
    script = ('Get-CimInstance Win32_Process | '
              'ForEach-Object { "$($_.ProcessId)|$($_.ParentProcessId)" }')
    result = run(["powershell", "-NoProfile", "-Command", script], check=False, timeout=60)
    table: dict[int, int] = {}
    for line in (result.stdout or "").splitlines():
        head, _, tail = line.partition("|")
        if head.strip().isdigit() and tail.strip().isdigit():
            table[int(head)] = int(tail)
    return table


def ancestors(pid: int, table: dict[int, int] | None = None) -> set[int]:
    """Every ancestor of `pid`, nearest first. Empty when it cannot be read."""
    table = parents() if table is None else table
    seen: set[int] = set()
    current = table.get(int(pid))
    while current and current not in seen and current > 4:
        seen.add(current)
        current = table.get(current)
    return seen


def port_owner(port: int) -> int | None:
    """The pid listening on `port`, or None when nothing is.

    netstat, not Get-NetTCPConnection: the cmdlet walks the whole CIM connection
    table and measured 12.5 s on this box (17k sockets in TIME_WAIT at the time seen
    during the investigation), where netstat answers in under 0.3 s. This runs on
    every start and every stop, so the difference matters.
    """
    if not IS_WIN:
        return None
    result = run(["netstat", "-ano", "-p", "tcp"], check=False, timeout=30)
    suffix = f":{int(port)}"
    for line in (result.stdout or "").splitlines():
        bits = line.split()
        if len(bits) < 5 or bits[0].upper() != "TCP":
            continue
        if not bits[1].endswith(suffix) or bits[3].upper() != "LISTENING":
            continue
        if bits[4].isdigit():
            return int(bits[4])
    return None


def kill_pid(pid: int) -> bool:
    """Terminate one process. True when the kill was issued (it may be gone).

    Refuses to touch this process or its parents: a filter that matches by command
    line will happily match the shell that typed it, and killing your own shell (or
    the worker that owns the render) is a self-inflicted outage that looks exactly
    like a crash. That mistake cost an afternoon on 2026-11-18.
    """
    pid = int(pid)
    if pid <= 4 or pid in ancestors(os.getpid()) | {os.getpid()}:
        return False
    if not IS_WIN:
        return False
    result = run(["powershell", "-NoProfile", "-Command",
                  f"Stop-Process -Id {int(pid)} -Force -EA SilentlyContinue"],
                 check=False, timeout=60)
    return result.returncode == 0

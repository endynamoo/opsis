"""The only module allowed to spawn a process.

`tests/test_spawn_guard.py` fails if any other module in `opsis/` (outside the
vendored `opsis/pipeline/`) calls subprocess/os.system directly. Keeping one door
means windowed builds never flash a console and every job has one log file.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000
FLAGS = CREATE_NO_WINDOW if IS_WIN else 0


def run(cmd, *, cwd=None, log_path=None, timeout=None, check=True, env=None):
    """Run a command with no console window.

    With ``log_path`` both streams are appended to that file (jobs read them);
    without it both are captured and returned.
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


def which(exe: str) -> str | None:
    """Resolved path of an executable, or None. Never spawns anything."""
    return shutil.which(exe)

"""Kills must be aimed, and a filter must never match the shell that wrote it.

Two self-inflicted outages on 2026-11-18 came from the same shape of mistake:

- `Get-CimInstance ... -like '*opsis.worker_main*'` matches the PowerShell command that
  contains that pattern, so the cleanup script terminated itself (exit code 4294967295).
- A uv venv's `python.exe` is a trampoline: it starts the base interpreter with the same
  command line, so one ComfyUI appears twice. Reaping "the other copy" killed the parent
  of the server that was meant to be kept, and the server died with it - TerminateProcess,
  no traceback, four lost renders.

These tests pin both: a kill never touches this process or its ancestors, and a reap
keeps the whole trampoline family of the pid it was told to keep.
"""
import unittest
from pathlib import Path
from unittest import mock

from opsis import comfy, proc


class KillGuardTest(unittest.TestCase):
    def test_kill_refuses_its_own_pid(self):
        self.assertFalse(proc.kill_pid(0))
        self.assertFalse(proc.kill_pid(4))

    def test_kill_refuses_this_process_and_its_parents(self):
        me = proc.os.getpid()
        with mock.patch.object(proc, "ancestors", return_value={me + 1, me + 2}), \
                mock.patch.object(proc, "run") as run:
            self.assertFalse(proc.kill_pid(me))
            self.assertFalse(proc.kill_pid(me + 1))
            run.assert_not_called()


class ReapFamilyTest(unittest.TestCase):
    """Reaping keeps a trampoline pair; only the genuinely stray port is killed."""

    def build(self, *, processes, parents, ancestors, killed):
        client = comfy.Comfy(
            base_url="http://127.0.0.1:8189",
            comfy_root=Path("C:/comfy"),
            python=Path("C:/comfy/.venv/Scripts/python.exe"),
            get_json=lambda *a, **k: {"system": {}},
            processes=processes,
            port_owner=lambda port: 500,
            kill=killed.append,
        )
        client.supervisor.ancestors = lambda pid: ancestors
        client.supervisor.parents = lambda: parents
        return client.supervisor

    def test_a_trampoline_parent_is_kept_when_its_child_is_the_listener(self):
        killed = []
        # 400 is the trampoline, 500 the base interpreter that actually listens.
        supervisor = self.build(
            processes=lambda: [(400, "python main.py --port 8189"),
                               (500, "python main.py --port 8189"),
                               (900, "python main.py --port 8189")],
            parents={400: 1, 500: 400, 900: 1},
            ancestors={400, 1},
            killed=killed,
        )
        kept = supervisor.reap(keep=500)
        self.assertEqual(kept, [900], "only the unrelated instance is a stray")
        self.assertEqual(killed, [900])

    def test_a_child_of_the_kept_pid_is_kept_too(self):
        killed = []
        supervisor = self.build(
            processes=lambda: [(400, "python main.py --port 8189"),
                               (700, "python main.py --port 8189")],
            parents={400: 1, 700: 400},
            ancestors={1},
            killed=killed,
        )
        supervisor.reap(keep=400)
        self.assertEqual(killed, [], "the server behind the trampoline is not a stray")


if __name__ == "__main__":
    unittest.main()

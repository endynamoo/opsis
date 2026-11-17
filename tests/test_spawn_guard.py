"""Fails if anything outside opsis/proc.py spawns a process.

One door means: no console flashes in a windowed build, every job has one log,
and the spawn guard from Rhapsode's tests carries over unchanged in spirit.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "opsis"
ALLOWED_PARTS = {"proc.py"}
ALLOWED_DIRS = {"pipeline"}  # vendored pipeline scripts spawn ffmpeg themselves

PATTERN = re.compile(
    r"\b(subprocess\.(run|Popen|call|check_output|check_call|getoutput)|os\.system|os\.popen)\b"
)


class SpawnGuardTest(unittest.TestCase):
    def test_no_direct_spawn_outside_proc(self):
        offenders = []
        for py in ROOT.rglob("*.py"):
            rel = py.relative_to(ROOT)
            if py.name in ALLOWED_PARTS or rel.parts[0] in ALLOWED_DIRS:
                continue
            text = py.read_text(encoding="utf-8", errors="replace")
            if PATTERN.search(text):
                offenders.append(str(rel))
        self.assertEqual(offenders, [], f"spawn outside proc.py: {offenders}")

    def test_guard_sees_the_allowed_module(self):
        self.assertTrue((ROOT / "proc.py").exists())

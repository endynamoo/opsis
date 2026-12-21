"""shots.json has one way in: `shotfile.update`, under a lock, on a fresh read.

Four writers used to load, change and save the whole file on their own, so the
last to save undid the others - including the Director, which holds its copy
through minutes of model calls.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from opsis import beats, shotfile
from opsis.pipeline import director, narration
from tests.test_director import GOOD, FakeLane, _shot

REPO = Path(__file__).resolve().parents[1]


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = shotfile.path_in(self.dir)
        self.path.write_text(json.dumps([_shot(1), _shot(2)]), encoding="utf-8")

    def test_a_change_is_applied_to_a_fresh_read_and_saved(self):
        def change(shots):
            shots[1]["dur"] = 4.5
            return "ok"

        self.assertEqual(shotfile.update(self.path, change), "ok")
        self.assertEqual(shotfile.load(self.path)[1]["dur"], 4.5)
        self.assertFalse(self.path.with_name("shots.json.lock").exists())
        self.assertEqual(list(self.dir.glob("*.tmp")), [])

    def test_a_change_that_raises_writes_nothing(self):
        before = self.path.read_text(encoding="utf-8")

        def change(shots):
            shots[0]["beats"] = []
            raise ValueError("no")

        with self.assertRaises(ValueError):
            shotfile.update(self.path, change)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertFalse(self.path.with_name("shots.json.lock").exists())

    def test_a_missing_file_is_said_plainly(self):
        with self.assertRaises(shotfile.ShotsMissing):
            shotfile.update(self.dir / "nope" / "shots.json", lambda shots: None)

    def test_writers_in_separate_processes_all_land(self):
        shots = [{"i": i, "beats": []} for i in range(1, 4)]
        self.path.write_text(json.dumps(shots), encoding="utf-8")
        code = ("import sys; from pathlib import Path; from opsis import shotfile\n"
                "i = int(sys.argv[2])\n"
                "for n in range(15):\n"
                "    shotfile.update(Path(sys.argv[1]), lambda s: next(x for x in s if x['i'] == i)"
                "['beats'].append(n))")
        env = dict(os.environ, PYTHONPATH=str(REPO))
        children = [subprocess.Popen([sys.executable, "-c", code, str(self.path), str(i)],
                                     cwd=REPO, env=env) for i in (1, 2, 3)]
        for child in children:
            self.assertEqual(child.wait(timeout=120), 0)
        for shot in shotfile.load(self.path):
            self.assertEqual(shot["beats"], list(range(15)))


class WritersShareTheLockTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = shotfile.path_in(self.dir)
        self.path.write_text(json.dumps([_shot(1), _shot(2)]), encoding="utf-8")

    def test_a_hand_edit_made_while_the_director_works_is_kept(self):
        hand = ["Faraday sets the brass disc on the bench and watches the coil."]

        class EditingLane(FakeLane):
            def chat(lane, messages, **kwargs):
                if not lane.calls:      # the first shot is being rewritten: edit it by hand
                    beats.save(self.dir, 1, hand)
                return super().chat(messages, **kwargs)

        lane = EditingLane([json.dumps(GOOD), json.dumps(GOOD)])
        report = director.rewrite(self.path, lane=lane, subject="Faraday", style="cel")
        written = shotfile.load(self.path)
        self.assertEqual(written[0]["beats"], hand)
        self.assertEqual(written[1]["beats"], GOOD)
        self.assertEqual(report["changed"], 1)
        self.assertIn("edited while the Director worked", report["problems"][1][0])

    def test_a_duration_written_meanwhile_survives_a_beat_edit(self):
        narration.record_duration(self.path, 2, 7.25)
        beats.save(self.dir, 1, ["Faraday lifts the brass disc toward the window."])
        written = shotfile.load(self.path)
        self.assertEqual(written[1]["dur"], 7.25)
        self.assertEqual(written[0]["beats"], ["Faraday lifts the brass disc toward the window."])


if __name__ == "__main__":
    unittest.main()

"""The board: how much of each part is filmed, and nothing else.

A board is only useful if the state on a tile is true. So this reads each part's workspace
through the same timeline the cockpit uses, rather than keeping a second count that could
drift, and it reports a part with no workspace as untouched instead of guessing.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from opsis import store, workspace

HERE = Path(__file__).resolve().parent
SAMPLE = HERE / "test_workspace.py"


class PartProgressTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="opsis-progress-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def make_part(self, beats_with_clips: int, beats_without: int) -> Path:
        folder = self.dir / "ws"
        (folder / "motion").mkdir(parents=True, exist_ok=True)
        (folder / "frames").mkdir(exist_ok=True)
        (folder / "audio").mkdir(exist_ok=True)
        shots = [{
            "i": 1,
            "camera": "static",
            "narration": "narration",
            "beats": [f"beat {k}" for k in range(beats_with_clips + beats_without)],
            "segments": [],
        }]
        (folder / "shots.json").write_text(json.dumps(shots), encoding="utf-8")
        # A one-frame stand-in is enough: the probe runs against the file, not its content.
        clip = folder / "motion" / "m01_0.mp4"
        clip.write_bytes(b"\x00" * 32)
        return folder

    def test_a_part_whose_shots_cannot_be_read_says_so(self):
        empty = self.dir / "nothing"
        empty.mkdir()
        result = workspace.part_progress(empty)
        self.assertEqual(result["state"], "unreadable")
        self.assertEqual(result["filmed"], 0)

    def test_filmed_counts_only_beats_that_have_a_clip(self):
        folder = self.make_part(beats_with_clips=1, beats_without=2)
        result = workspace.part_progress(folder)
        self.assertEqual(result["scenes"], 3)
        self.assertEqual(result["filmed"], 1)
        self.assertEqual(result["state"], "part")

    def test_a_fully_filmed_part_is_ready(self):
        folder = self.make_part(beats_with_clips=1, beats_without=0)
        self.assertEqual(workspace.part_progress(folder)["state"], "ready")


if __name__ == "__main__":
    unittest.main()

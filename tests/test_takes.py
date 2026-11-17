import json
import tempfile
import unittest
from pathlib import Path

from opsis import takes


class TakesTest(unittest.TestCase):
    def setUp(self):
        self.ws = Path(tempfile.mkdtemp())
        (self.ws / "motion").mkdir()

    def touch(self, name: str) -> Path:
        path = self.ws / "motion" / name
        path.write_bytes(b"x")
        return path

    def test_missing_file_is_empty(self):
        self.assertEqual(takes.load(self.ws), {})

    def test_add_records_and_returns_index(self):
        index = takes.add(self.ws, 3, 2, "m03_2_t1.mp4", secs=6.083, seed=61)
        self.assertEqual(index, 0)
        data = takes.load(self.ws)
        self.assertEqual(data["03_2"]["takes"][0]["file"], "m03_2_t1.mp4")
        self.assertEqual(data["03_2"]["takes"][0]["seed"], 61)

    def test_add_same_file_twice_is_idempotent(self):
        first = takes.add(self.ws, 3, 2, "m03_2_t1.mp4")
        second = takes.add(self.ws, 3, 2, "m03_2_t1.mp4")
        self.assertEqual((first, second), (0, 0))
        self.assertEqual(len(takes.load(self.ws)["03_2"]["takes"]), 1)

    def test_set_current_moves_the_pointer_only(self):
        takes.add(self.ws, 3, 2, "m03_2.mp4")
        takes.add(self.ws, 3, 2, "m03_2_t1.mp4")
        takes.set_current(self.ws, 3, 2, 1)
        data = takes.load(self.ws)
        self.assertEqual(data["03_2"]["current"], 1)
        self.assertEqual([t["file"] for t in data["03_2"]["takes"]],
                         ["m03_2.mp4", "m03_2_t1.mp4"])

    def test_set_current_rejects_out_of_range(self):
        takes.add(self.ws, 3, 2, "m03_2.mp4")
        with self.assertRaises(ValueError):
            takes.set_current(self.ws, 3, 2, 4)

    def test_set_current_rejects_beat_without_takes(self):
        with self.assertRaises(ValueError):
            takes.set_current(self.ws, 9, 9, 0)

    def test_beat_view_synthesises_a_bare_clip(self):
        self.touch("m05_1.mp4")
        view = takes.beat_view({}, self.ws / "motion", 5, 1)
        self.assertEqual(view["current"], 0)
        self.assertEqual(len(view["takes"]), 1)
        self.assertEqual(view["takes"][0]["file"], "m05_1.mp4")
        self.assertTrue(view["takes"][0]["implicit"])

    def test_beat_view_lists_recorded_takes_and_flags_missing_files(self):
        takes.add(self.ws, 5, 1, "m05_1.mp4")
        takes.add(self.ws, 5, 1, "m05_1_t1.mp4")
        self.touch("m05_1.mp4")  # only the first exists on disk
        view = takes.beat_view(takes.load(self.ws), self.ws / "motion", 5, 1)
        self.assertEqual(len(view["takes"]), 2)
        self.assertTrue(view["takes"][0]["exists"])
        self.assertFalse(view["takes"][1]["exists"])

    def test_beat_view_clamps_a_stale_current(self):
        takes.add(self.ws, 5, 1, "m05_1.mp4")
        data = takes.load(self.ws)
        data["05_1"]["current"] = 9
        takes.save(self.ws, data)
        view = takes.beat_view(takes.load(self.ws), self.ws / "motion", 5, 1)
        self.assertEqual(view["current"], 0)

    def test_file_is_valid_json(self):
        takes.add(self.ws, 1, 0, "m01_0.mp4")
        raw = json.loads((self.ws / "takes.json").read_text(encoding="utf-8"))
        self.assertIn("01_0", raw)


if __name__ == "__main__":
    unittest.main()

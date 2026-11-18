"""Manual directing: beats typed by a person, saved with the same journal a run leaves."""
import json
import tempfile
import unittest
from pathlib import Path

from opsis import beats


def _workspace(beats_list=None) -> Path:
    root = Path(tempfile.mkdtemp())
    (root / "frames").mkdir()
    (root / "motion").mkdir()
    (root / "audio").mkdir()
    (root / "shots.json").write_text(json.dumps([
        {"i": 1, "paras": [1], "beats": beats_list or ["Faraday lifts the plate."]},
        {"i": 2, "paras": [2], "beats": ["He writes in his notebook."]},
    ]), encoding="utf-8")
    return root


class CleanTest(unittest.TestCase):
    def test_whitespace_is_collapsed_and_blanks_dropped(self):
        self.assertEqual(beats.clean(["  he   lifts\nthe plate ", "", "  "]),
                         ["he lifts the plate"])

    def test_a_block_of_text_becomes_one_beat_per_line(self):
        self.assertEqual(beats.clean("one\n\ntwo\n"), ["one", "two"])

    def test_nothing_at_all_is_refused(self):
        for value in (None, [], "", ["   "]):
            with self.assertRaises(beats.BeatError):
                beats.clean(value)

    def test_non_string_beats_are_refused(self):
        with self.assertRaises(beats.BeatError):
            beats.clean([{"text": "no"}])

    def test_the_word_limit_is_reported_not_enforced(self):
        long = "word " * 50
        self.assertEqual(beats.too_long([long.strip()]), [long.strip()])
        self.assertEqual(beats.too_long(["short beat"]), [])


class SaveTest(unittest.TestCase):
    def test_beats_are_replaced_and_the_old_file_kept(self):
        root = _workspace()
        result = beats.save(root, 1, ["Faraday turns the coil.", "He watches the plate."])
        self.assertEqual(result["shot"], 1)
        self.assertEqual(result["beats"], ["Faraday turns the coil.",
                                           "He watches the plate."])
        shots = json.loads((root / "shots.json").read_text(encoding="utf-8"))
        self.assertEqual(shots[0]["beats"], result["beats"])
        self.assertEqual(shots[1]["beats"], ["He writes in his notebook."])   # untouched
        backup = Path(result["backup"])
        self.assertTrue(backup.exists())
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))[0]["beats"],
                         ["Faraday lifts the plate."])

    def test_a_long_beat_is_refused_rather_than_saved(self):
        root = _workspace()
        with self.assertRaises(beats.BeatError) as ctx:
            beats.save(root, 1, ["word " * 60])
        self.assertIn("40 words", str(ctx.exception))
        shots = json.loads((root / "shots.json").read_text(encoding="utf-8"))
        self.assertEqual(shots[0]["beats"], ["Faraday lifts the plate."])

    def test_an_unknown_shot_says_so(self):
        root = _workspace()
        with self.assertRaises(beats.BeatError) as ctx:
            beats.save(root, 9, ["anything at all"])
        self.assertIn("shot 9", str(ctx.exception))

    def test_a_missing_workspace_says_so(self):
        with self.assertRaises(beats.BeatError):
            beats.save(Path(tempfile.mkdtemp()), 1, ["beat"])

    def test_what_already_exists_is_reported_so_the_ui_can_flag_it(self):
        root = _workspace()
        (root / "frames" / "shot01_b0.png").write_bytes(b"x")
        (root / "frames" / "shot01_b1.png").write_bytes(b"x")
        (root / "motion" / "m01_0_t1.mp4").write_bytes(b"x")
        (root / "audio" / "shot01.wav").write_bytes(b"x")
        result = beats.save(root, 1, ["Faraday lifts the plate again."])
        self.assertEqual(result["artifacts"]["frames"], ["shot01_b0.png", "shot01_b1.png"])
        self.assertEqual(result["artifacts"]["clips"], ["m01_0_t1.mp4"])
        self.assertEqual(result["artifacts"]["audio"], "shot01.wav")


if __name__ == "__main__":
    unittest.main()

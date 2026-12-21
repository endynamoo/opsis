import json
import shutil
import tempfile
import unittest
from pathlib import Path

from opsis import workspace
from opsis.proc import run

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _make_workspace(root: Path, *, clips=True) -> Path:
    """A two-beat, one-shot workspace with a real WAV, PNGs and tiny mp4 clips."""
    (root / "frames").mkdir(parents=True)
    (root / "audio").mkdir()
    (root / "motion").mkdir()

    shots = [{
        "i": 1,
        "paras": [1],
        "narration": "Induction is the power of causing an opposite state.",
        "camera": "push-in",
        "scene": "Faraday at the bench.",
        "beats": ["Hands adjust a copper loop.", "A plate glows faintly."],
    }]
    (root / "shots.json").write_text(json.dumps(shots), encoding="utf-8")

    # 10 s of tone with a 0.6 s gap at 4.8-5.4 s: silencedetect finds one pause,
    # so segcut.plan cuts the shot into two beats of roughly 5 s each.
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
         "-af", "volume=enable='between(t,4.8,5.4)':volume=0", "-ar", "24000",
         str(root / "audio" / "shot01.wav")])

    for k in range(2):
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=gray:s=64x36:d=1",
             "-frames:v", "1", str(root / "frames" / f"shot01_b{k}.png")])
    if clips:
        for k, seconds in ((0, 5.0), (1, 2.0)):
            run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=black:s=64x36:d={seconds}",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 str(root / "motion" / f"m01_{k}.mp4")])
    return root


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg and ffprobe")
class TimelineTest(unittest.TestCase):
    def setUp(self):
        self.root = _make_workspace(Path(tempfile.mkdtemp()) / "ch01_1-13")

    def test_shape(self):
        timeline = workspace.read_timeline(self.root)
        self.assertEqual(len(timeline["shots"]), 1)
        self.assertEqual(timeline["beat_count"], 2)
        self.assertGreater(timeline["total_secs"], 9)

    def test_beats_carry_wanted_seconds_and_clips(self):
        timeline = workspace.read_timeline(self.root)
        beats = timeline["shots"][0]["beats"]
        first, second = beats[0], beats[1]
        self.assertEqual(first["clip"], "m01_0.mp4")
        self.assertAlmostEqual(first["clip_secs"], 5.0, delta=0.2)
        self.assertAlmostEqual(first["wanted_secs"], 5.0, delta=1.5)
        self.assertEqual(first["handling"]["kind"], "fits")

    def test_short_clip_is_flagged(self):
        timeline = workspace.read_timeline(self.root)
        second = timeline["shots"][0]["beats"][1]
        self.assertIn(second["handling"]["kind"], ("slow", "pingpong"))
        self.assertEqual(timeline["stretched"], 1)

    def test_handling_is_judged_on_the_current_take_not_the_bare_clip(self):
        """The bare 2 s clip is take 0; a 7 s take 1 is current, so the beat fits."""
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x36:d=7",
             "-c:v", "libx264", "-pix_fmt", "yuv420p",
             str(self.root / "motion" / "m01_1_t1.mp4")])
        (self.root / "takes.json").write_text(json.dumps({"01_1": {"current": 1, "takes": [
            {"file": "m01_1.mp4", "secs": None, "seed": None, "params": {}},
            {"file": "m01_1_t1.mp4", "secs": 7.0, "seed": 7, "params": {}}]}}),
            encoding="utf-8")
        second = workspace.read_timeline(self.root)["shots"][0]["beats"][1]
        self.assertEqual(second["clip"], "m01_1_t1.mp4")
        self.assertEqual(second["handling"]["kind"], "fits")

    def test_a_current_take_with_no_file_is_judged_on_the_bare_clip(self):
        """assemble plays the bare clip when the current take's file is gone."""
        (self.root / "takes.json").write_text(json.dumps({"01_0": {"current": 1, "takes": [
            {"file": "m01_0.mp4", "secs": None, "seed": None, "params": {}},
            {"file": "m01_0_t1.mp4", "secs": None, "seed": 7, "params": {}}]}}),
            encoding="utf-8")
        first = workspace.read_timeline(self.root)["shots"][0]["beats"][0]
        self.assertEqual(first["handling"]["kind"], "fits")

    def test_a_handling_set_in_edits_wins(self):
        (self.root / "edits.json").write_text(json.dumps({"01_1": {"handling": "freeze"}}),
                                              encoding="utf-8")
        second = workspace.read_timeline(self.root)["shots"][0]["beats"][1]
        self.assertEqual(second["handling"]["kind"], "freeze")

    def test_missing_clip_is_flagged(self):
        root = _make_workspace(Path(tempfile.mkdtemp()) / "ch01_1-13", clips=False)
        timeline = workspace.read_timeline(root)
        self.assertEqual(timeline["missing_clips"], 2)
        self.assertEqual(timeline["shots"][0]["beats"][0]["handling"]["kind"], "missing")

    def test_narration_and_camera_come_through(self):
        timeline = workspace.read_timeline(self.root)
        shot = timeline["shots"][0]
        self.assertIn("Induction", shot["narration"])
        self.assertEqual(shot["camera"], "push-in")

    def test_no_shots_json_raises(self):
        empty = Path(tempfile.mkdtemp())
        with self.assertRaises(FileNotFoundError):
            workspace.read_timeline(empty)

    def test_film_is_reported_when_present(self):
        film = self.root / f"{self.root.name}.mp4"
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x36:d=1",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(film)])
        timeline = workspace.read_timeline(self.root)
        self.assertIsNotNone(timeline["film"])
        self.assertEqual(timeline["film"]["name"], film.name)

    def test_current_take_with_missing_file_does_not_crash(self):
        from opsis import takes

        takes.add(self.root, 1, 0, "m01_0.mp4")
        takes.add(self.root, 1, 0, "m01_0_t1.mp4")   # recorded, never written
        takes.set_current(self.root, 1, 0, 1)
        timeline = workspace.read_timeline(self.root)
        first = timeline["shots"][0]["beats"][0]
        self.assertEqual(first["clip"], "m01_0_t1.mp4")
        self.assertIsNone(first["clip_secs"])


class HandlingTest(unittest.TestCase):
    """The label must say what assemble will do with the current take."""

    def test_auto_follows_the_ratio(self):
        self.assertEqual(workspace._handling(5.0, 5.0)["kind"], "fits")
        self.assertEqual(workspace._handling(6.0, 4.0)["kind"], "slow")
        self.assertEqual(workspace._handling(9.0, 3.0)["kind"], "pingpong")

    def test_a_trim_shortens_the_take_first(self):
        result = workspace._handling(5.0, 6.0, {"trim": [1.0, 3.5]})
        self.assertEqual(result["kind"], "pingpong")
        self.assertAlmostEqual(result["ratio"], 2.0)

    def test_a_set_handling_wins_over_the_ratio(self):
        self.assertEqual(workspace._handling(5.0, 5.0, {"handling": "pingpong"})["kind"],
                         "pingpong")
        self.assertEqual(workspace._handling(9.0, 3.0, {"handling": "slow"})["kind"], "slow")
        self.assertEqual(workspace._handling(5.0, 2.0, {"handling": "freeze"})["kind"],
                         "freeze")

    def test_no_take_is_missing_whatever_edits_say(self):
        self.assertEqual(workspace._handling(5.0, None, {"handling": "freeze"})["kind"],
                         "missing")


if __name__ == "__main__":
    unittest.main()

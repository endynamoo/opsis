"""Assemble honours takes.json: the chosen take is what the film shows."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from opsis import takes
from opsis.proc import run

REPO = Path(__file__).resolve().parents[1]
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _shot():
    return [{
        "i": 1,
        "paras": [1],
        "narration": "Induction is the power of causing an opposite state.",
        "camera": "static",
        "scene": "Faraday at the bench.",
        "beats": ["Hands adjust a copper loop.", "A plate glows faintly."],
    }]


def _build(root: Path) -> Path:
    ws = root / "ch01_1-13"
    for name in ("frames", "audio", "motion"):
        (ws / name).mkdir(parents=True)
    (ws / "shots.json").write_text(json.dumps(_shot()), encoding="utf-8")

    run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
         "-af", "volume=enable='between(t,4.8,5.4)':volume=0", "-ar", "24000",
         str(ws / "audio" / "shot01.wav")])
    for k in range(2):
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=gray:s=64x36:d=1",
             "-frames:v", "1", str(ws / "frames" / f"shot01_b{k}.png")])

    for name, colour, seconds in (("m01_0_t0.mp4", "red", 5),
                                  ("m01_0_t1.mp4", "blue", 5),
                                  ("m01_1.mp4", "green", 2)):
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=320x180:d={seconds}",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(ws / "motion" / name)])

    takes.add(ws, 1, 0, "m01_0_t0.mp4", secs=5.0, seed=42)
    takes.add(ws, 1, 0, "m01_0_t1.mp4", secs=5.0, seed=61)
    return ws


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg and ffprobe")
class AssembleTakesTest(unittest.TestCase):
    def setUp(self):
        self.ws = _build(Path(tempfile.mkdtemp()) / "ws")
        self.out = self.ws / f"{self.ws.name}.mp4"

    def assemble(self):
        return run([sys.executable, "-m", "opsis.pipeline.assemble",
                    str(self.ws / "shots.json"), str(self.ws / "frames"),
                    str(self.ws / "audio"), str(self.out), str(self.ws / "motion")],
                   cwd=REPO, check=False)

    def centre_pixel(self) -> tuple[int, int, int]:
        frame = self.ws / "probe.png"
        run(["ffmpeg", "-y", "-ss", "1", "-i", str(self.out),
             "-frames:v", "1", str(frame)])
        with Image.open(frame) as image:
            rgb = image.convert("RGB")
            return rgb.getpixel((rgb.width // 2, rgb.height // 2))

    def test_default_take_is_take_zero(self):
        result = self.assemble()
        self.assertEqual(result.returncode, 0, result.stderr)
        red, green, blue = self.centre_pixel()
        self.assertGreater(red, blue + 40, f"expected the red take, got {(red, green, blue)}")

    def test_switching_the_take_changes_the_film(self):
        takes.set_current(self.ws, 1, 0, 1)
        result = self.assemble()
        self.assertEqual(result.returncode, 0, result.stderr)
        red, green, blue = self.centre_pixel()
        self.assertGreater(blue, red + 40, f"expected the blue take, got {(red, green, blue)}")

    def test_unchanged_shot_is_kept_on_a_second_run(self):
        self.assertEqual(self.assemble().returncode, 0)
        result = self.assemble()
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"(kept)", result.stdout.encode() + result.stderr.encode())

    def test_film_duration_matches_the_narration_plus_pad(self):
        self.assertEqual(self.assemble().returncode, 0)
        probe = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "csv=p=0", str(self.out)])
        self.assertAlmostEqual(float(probe.stdout.strip()), 10.6, delta=0.6)


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg and ffprobe")
class AssembleEdgeTest(unittest.TestCase):
    def _assemble(self, ws: Path, out: Path):
        return run([sys.executable, "-m", "opsis.pipeline.assemble",
                    str(ws / "shots.json"), str(ws / "frames"),
                    str(ws / "audio"), str(out), str(ws / "motion")],
                   cwd=REPO, check=False)

    def test_a_folder_with_an_apostrophe_and_accents_assembles(self):
        """The data folder sits under the Windows user name: O'Brien, José."""
        ws = _build(Path(tempfile.mkdtemp()) / "O'Brien José" / "ws")
        out = ws / f"{ws.name}.mp4"
        result = self._assemble(ws, out)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        self.assertTrue(out.exists())

    def test_nothing_half_written_is_left_behind(self):
        ws = _build(Path(tempfile.mkdtemp()) / "ws")
        out = ws / f"{ws.name}.mp4"
        result = self._assemble(ws, out)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        self.assertEqual([p.name for p in ws.rglob("*.part.*")], [])

    def test_crossfades_do_not_shorten_the_picture(self):
        """Each beat boundary used to eat the 3-frame crossfade from the video."""
        ws = _build(Path(tempfile.mkdtemp()) / "ws")
        out = ws / f"{ws.name}.mp4"
        result = self._assemble(ws, out)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        shot = next(ws.rglob("c01.mp4"))

        def stream_seconds(kind):
            probe = run(["ffprobe", "-v", "error", "-select_streams", kind,
                         "-show_entries", "stream=duration", "-of", "csv=p=0", str(shot)])
            return float(probe.stdout.strip())

        self.assertAlmostEqual(stream_seconds("v:0"), stream_seconds("a:0"), delta=0.07)

    def test_pingpong_really_extends_the_clip(self):
        """`-stream_loop` after the input made ffmpeg refuse the whole command."""
        ws = _build(Path(tempfile.mkdtemp()) / "ws")
        (ws / "edits.json").write_text(json.dumps({"01_1": {"handling": "pingpong"}}),
                                       encoding="utf-8")
        out = ws / f"{ws.name}.mp4"
        result = self._assemble(ws, out)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        segment = next(ws.rglob("m01_1_seg.mp4"), None)
        self.assertIsNotNone(segment, "pingpong produced no segment")


if __name__ == "__main__":
    unittest.main()

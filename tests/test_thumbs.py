"""A still per part, so the board reads without words.

The source of truth is what is already on disk: the part's first keyframe, else a frame of
its first take. Both are CPU work (Pillow, or ffmpeg), and the result is cached until the
source changes.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from opsis import thumbs


class ThumbTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="opsis-thumbs-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.ws = self.dir / "ws"
        (self.ws / "frames").mkdir(parents=True)
        (self.ws / "motion").mkdir(parents=True)
        (self.ws / "shots.json").write_text(json.dumps([
            {"i": 1, "beats": ["a", "b"]},
            {"i": 2, "beats": ["c"]},
        ]), encoding="utf-8")

    def paint(self, name: str, size=(800, 1200)) -> Path:
        path = self.ws / "frames" / name
        Image.new("RGB", size, (200, 120, 40)).save(path)
        return path

    def test_the_first_keyframe_is_the_source(self):
        first = self.paint("shot01_b0.png")
        self.paint("shot02_b0.png")
        self.assertEqual(thumbs.source_for(self.ws), first)

    def test_a_missing_first_beat_falls_back_to_the_next_keyframe(self):
        self.paint("shot01_b1.png")
        self.assertTrue(str(thumbs.source_for(self.ws)).endswith("shot01_b1.png"))

    def test_a_part_with_no_keyframe_uses_its_first_take(self):
        clip = self.ws / "motion" / "m01_0.mp4"
        clip.write_bytes(b"\x00")
        self.assertEqual(thumbs.source_for(self.ws), clip)

    def test_a_part_with_nothing_to_show_has_no_still(self):
        self.assertIsNone(thumbs.source_for(self.ws))
        self.assertIsNone(thumbs.thumb_for(self.ws, self.dir / "out" / "p1.jpg"))

    def test_the_still_is_320x180_and_cached(self):
        self.paint("shot01_b0.png")
        out = self.dir / "thumbs" / "p1.jpg"
        made = thumbs.thumb_for(self.ws, out)
        self.assertIsNotNone(made)
        with Image.open(made) as image:
            self.assertEqual(image.size, (320, 180))
            self.assertEqual(image.format, "JPEG")
        first = out.stat().st_mtime_ns
        # a second call with an unchanged source does not rewrite the file
        self.assertEqual(thumbs.thumb_for(self.ws, out), out)
        self.assertEqual(out.stat().st_mtime_ns, first)


if __name__ == "__main__":
    unittest.main()

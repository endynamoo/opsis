"""The scene transport: next/previous scene, play, stop.

Scene stepping exists because fixing a beat and watching the film are different jobs.
These tests pin the two things that would silently break: that the four controls exist
with their ids (other code and the keyboard bind to them), and that "next scene" is
defined by shot, not by beat index.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


class TransportTest(unittest.TestCase):
    def test_the_four_transport_controls_exist(self):
        html = read("index.html")
        for button in ("t-prev", "t-play", "t-stop", "t-next"):
            self.assertIn(f'id="{button}"', html)

    def test_next_scene_is_a_shot_boundary_not_a_beat_step(self):
        js = read("app.js")
        body = re.search(r"function sceneList\(\) \{(.*?)\n\}", js, re.S)
        self.assertIsNotNone(body)
        self.assertIn("entry.shot.i", body.group(1))
        # stepping beats must not be reused for scene moves
        goto = re.search(r"function gotoScene\((.*?)\n\}", js, re.S)
        self.assertIsNotNone(goto)
        self.assertNotIn("stepBeat", goto.group(1))

    def test_next_scene_plays_what_it_selects(self):
        js = read("app.js")
        goto = re.search(r"function gotoScene\((.*?)\n\}", js, re.S)
        self.assertIn("playVideo", goto.group(1))

    def test_the_transport_buttons_are_wired(self):
        js = read("app.js")
        for name in ("t-prev", "t-play", "t-stop", "t-next"):
            self.assertIn(f'"#{name}"', js)

    def test_scene_keys_do_not_collide_with_beat_stepping(self):
        js = read("app.js")
        self.assertIn('event.key === "n"', js)
        self.assertIn('event.key === "b"', js)
        self.assertIn('event.key === "s"', js)


if __name__ == "__main__":
    unittest.main()

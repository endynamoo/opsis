"""The review screen: every take of every beat, playable, and the take switch.

Hermetic like the other server tests: a temp project, a temp workspace and the
ffmpeg lavfi fixtures from `test_workspace`. No GPU, no Comfy, no network.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from opsis import config, server, takes
from tests.test_server import BOOK
from tests.test_workspace import HAS_FFMPEG, _make_workspace


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg and ffprobe")
class ReviewPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.tmp / "config.json", data_dir=self.tmp / "data")
        self.cfg.ensure_dirs()
        self.client = TestClient(server.create_app(self.cfg))
        self.project = self.client.post("/api/projects", data={
            "title": "Review", "text": BOOK, "part_size": 1}).json()
        self.part = self.project["parts"][0]
        self.part_id = self.part["id"]
        self.folder = _make_workspace(self.tmp / "ws" / "ch01_1-13")

    def attach(self):
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/workspaces',
            data={"part_id": self.part_id, "path": str(self.folder)})
        self.assertEqual(response.status_code, 200, response.text)

    def record_two_takes(self):
        """Beat 01_0 gets two recorded takes, the second one current."""
        shutil.copyfile(self.folder / "motion" / "m01_0.mp4",
                        self.folder / "motion" / "m01_0_t1.mp4")
        takes.add(self.folder, 1, 0, "m01_0.mp4", secs=5.0, seed=42)
        takes.add(self.folder, 1, 0, "m01_0_t1.mp4", secs=5.0, seed=61)
        takes.set_current(self.folder, 1, 0, 1)

    def review(self, **params):
        params.setdefault("pid", self.project["id"])
        params.setdefault("part_id", self.part_id)
        return self.client.get("/review", params=params)

    # -- the route ---------------------------------------------------
    def test_review_lists_every_beat_grouped_by_shot(self):
        self.attach()
        self.record_two_takes()
        response = self.review()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("text/html", response.headers["content-type"])
        body = response.text
        self.assertIn("Shot 01", body)
        self.assertIn("Beat 0", body)
        self.assertIn("Beat 1", body)
        # the shot group heading carries the camera and the beat count
        self.assertIn("push-in", body)
        self.assertIn("2 beats", body)

    def test_every_take_has_a_player_through_api_media(self):
        self.attach()
        self.record_two_takes()
        body = self.review().text
        self.assertIn("rel=motion%2Fm01_0.mp4", body)
        self.assertIn("rel=motion%2Fm01_0_t1.mp4", body)
        self.assertIn("rel=motion%2Fm01_1.mp4", body)
        self.assertEqual(body.count("<video"), 3)
        # take numbers and durations, from takes.json
        self.assertIn("take 0", body)
        self.assertIn("take 1", body)
        self.assertIn("5.00 s", body)

    def test_no_filesystem_paths_reach_the_page(self):
        self.attach()
        self.record_two_takes()
        body = self.review().text
        self.assertNotIn(str(self.folder), body)
        self.assertNotIn(str(self.tmp), body)

    def test_the_current_take_is_marked_and_the_others_offer_the_switch(self):
        self.attach()
        self.record_two_takes()
        body = self.review().text
        self.assertIn("current", body)
        # exactly one switched-away take carries a button
        self.assertEqual(body.count("Use this take"), 1)
        self.assertIn('data-index="0"', body)

    def test_an_unrecorded_clip_in_motion_is_listed_but_not_switchable(self):
        self.attach()
        self.record_two_takes()
        shutil.copyfile(self.folder / "motion" / "m01_0.mp4",
                        self.folder / "motion" / "m01_0_t9.mp4")
        body = self.review().text
        self.assertIn("rel=motion%2Fm01_0_t9.mp4", body)
        self.assertIn("not in takes.json", body)
        self.assertEqual(body.count("Use this take"), 1)

    def test_review_says_so_when_the_beat_has_no_clip(self):
        self.attach()
        (self.folder / "motion" / "m01_1.mp4").unlink()
        body = self.review().text
        self.assertIn("no takes yet", body)

    def test_review_says_so_when_the_workspace_has_no_clips(self):
        empty = _make_workspace(self.tmp / "ws" / "ch02_1-13", clips=False)
        self.client.post(
            f'/api/projects/{self.project["id"]}/workspaces',
            data={"part_id": self.part_id, "path": str(empty)})
        body = self.review().text
        self.assertIn("No clips yet", body)

    def test_review_says_so_when_no_workspace_is_attached(self):
        response = self.review()
        self.assertEqual(response.status_code, 200)
        self.assertIn("No workspace attached", response.text)

    def test_review_says_so_when_the_workspace_has_no_storyboard(self):
        self.attach()
        (self.folder / "shots.json").unlink()
        body = self.review().text
        self.assertIn("no shots.json", body)
        self.assertNotIn(str(self.folder), body)

    def test_review_escapes_beat_text(self):
        self.attach()
        shots_path = self.folder / "shots.json"
        shots = json.loads(shots_path.read_text(encoding="utf-8"))
        shots[0]["beats"][0] = "A <script>alert(1)</script> & a copper loop."
        shots_path.write_text(json.dumps(shots), encoding="utf-8")
        body = self.review().text
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

    # -- errors ------------------------------------------------------
    def test_unknown_part_is_404(self):
        response = self.client.get(
            "/review", params={"pid": self.project["id"], "part_id": "nope-p1"})
        self.assertEqual(response.status_code, 404)

    def test_unknown_project_is_404(self):
        response = self.client.get(
            "/review", params={"pid": "nope", "part_id": self.part_id})
        self.assertEqual(response.status_code, 404)

    def test_missing_query_is_422(self):
        self.assertEqual(self.client.get("/review").status_code, 422)

    # -- switching a take through the screen's API -------------------
    def test_the_switch_moves_takes_json_and_the_page_follows(self):
        self.attach()
        self.record_two_takes()
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/takes/current',
            data={"shot": 1, "beat": 0, "index": 0})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(takes.load(self.folder)["01_0"]["current"], 0)
        body = self.review().text
        self.assertIn('data-index="1"', body)
        self.assertNotIn('data-index="0"', body)


if __name__ == "__main__":
    unittest.main()

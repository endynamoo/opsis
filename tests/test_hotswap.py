"""Hotswap: only the model a job needs stays on the card."""
import tempfile
import unittest
from pathlib import Path

from opsis import config, hotswap


class FakeLane:
    def __init__(self):
        self.started = 0
        self.stops = 0

    def ensure(self):
        self.started += 1
        return self

    def stop(self):
        self.stops += 1


class FakeComfy:
    def __init__(self, running=True):
        self.running = running
        self.ensured = 0
        self.stops = 0

    def ensure(self):
        self.ensured += 1

    def stop(self):
        self.stops += 1
        was = self.running
        self.running = False
        return was


class StageTest(unittest.TestCase):
    def test_text_jobs_are_the_text_stage(self):
        self.assertEqual(hotswap.stage_for("director"), "text")
        self.assertEqual(hotswap.stage_for("continuity"), "text")

    def test_motion_is_the_comfy_stage(self):
        self.assertEqual(hotswap.stage_for("motion"), "comfy")

    def test_renderers_that_load_their_own_model_are_image(self):
        for kind in ("keyframes", "voice"):
            self.assertEqual(hotswap.stage_for(kind), "image")

    def test_assemble_needs_no_model(self):
        self.assertEqual(hotswap.stage_for("assemble"), "cpu")


class MakeRoomTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.root / "data" / "config.json",
                               data_dir=self.root / "data")
        self.cfg.ensure_dirs()

    def test_motion_stops_the_lane_and_lifts_comfy(self):
        lane, comfy = FakeLane(), FakeComfy()
        stopped = hotswap.make_room(self.cfg, "motion", lane=lane, comfy=comfy)
        self.assertEqual(lane.stops, 1)
        self.assertEqual(comfy.ensured, 1)
        self.assertEqual(stopped, ["lane"])

    def test_a_text_job_stops_comfy_and_lifts_the_lane(self):
        lane, comfy = FakeLane(), FakeComfy()
        stopped = hotswap.make_room(self.cfg, "director", lane=lane, comfy=comfy)
        self.assertEqual(comfy.stops, 1)
        self.assertEqual(lane.started, 1)
        self.assertEqual(stopped, ["comfy"])

    def test_a_stopped_comfy_is_not_reported_twice(self):
        stopped = hotswap.make_room(self.cfg, "director", lane=FakeLane(),
                                    comfy=FakeComfy(running=False))
        self.assertEqual(stopped, [])

    def test_keyframes_clear_both_models(self):
        lane, comfy = FakeLane(), FakeComfy()
        stopped = hotswap.make_room(self.cfg, "keyframes", lane=lane, comfy=comfy)
        self.assertEqual((lane.stops, comfy.stops), (1, 1))
        self.assertEqual(sorted(stopped), ["comfy", "lane"])

    def test_voice_clears_both_models(self):
        lane, comfy = FakeLane(), FakeComfy()
        hotswap.make_room(self.cfg, "voice", lane=lane, comfy=comfy)
        self.assertEqual((lane.stops, comfy.stops), (1, 1))

    def test_the_cpu_stage_touches_no_model(self):
        lane, comfy = FakeLane(), FakeComfy()
        self.assertEqual(hotswap.make_room(self.cfg, "assemble", lane=lane,
                                           comfy=comfy), [])
        self.assertEqual((lane.stops, lane.started, comfy.stops, comfy.ensured),
                         (0, 0, 0, 0))

    def test_a_job_can_opt_out(self):
        lane, comfy = FakeLane(), FakeComfy()
        self.assertEqual(hotswap.make_room(self.cfg, "motion", lane=lane, comfy=comfy,
                                           params={"hotswap": False}), [])
        self.assertEqual((lane.stops, comfy.ensured), (0, 0))

    def test_the_box_can_opt_out(self):
        self.cfg.hotswap = False
        lane, comfy = FakeLane(), FakeComfy()
        self.assertEqual(hotswap.make_room(self.cfg, "motion", lane=lane,
                                           comfy=comfy), [])
        self.assertEqual(lane.stops, 0)

    def test_what_it_stopped_is_written_to_the_job_log(self):
        log = self.root / "job.log"
        hotswap.make_room(self.cfg, "motion", lane=FakeLane(), comfy=FakeComfy(),
                          log=log)
        self.assertIn("stopped lane", log.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

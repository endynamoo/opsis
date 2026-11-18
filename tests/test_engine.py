"""The engine object the window renders: idle, working, error, unloaded, offline.

The point of these tests is that each state is decided by evidence - a heartbeat, a
listening port, a job record - not by guessing from elapsed time.
"""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from opsis import config, engine, jobs, store, worker


class EngineStatusTest(unittest.TestCase):
    def setUp(self):
        worker.release_single_instance()
        self.root = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.root / "data" / "config.json",
                               data_dir=self.root / "data")
        self.cfg.ensure_dirs()
        self.project = store.create(self.cfg.projects_dir, "Engine Book")
        self.now = datetime.now()   # the heartbeat clock is wall-clock, so tests use it too

    def tearDown(self):
        worker.release_single_instance()

    def _heartbeat(self, *, job=None, age=1.0):
        worker._write_heartbeat(self.cfg.data_dir, {
            "pid": 4242, "host": "box", "worker": "box-4242", "job": job,
            "at": (self.now - timedelta(seconds=age)).timestamp(),
        })

    def test_without_a_heartbeat_the_engine_is_offline(self):
        body = engine.status(self.cfg, now=self.now, probe=lambda port: False)
        self.assertEqual(body["state"], "offline")
        self.assertFalse(body["worker"]["alive"])

    def test_a_stale_heartbeat_is_offline_not_idle(self):
        self._heartbeat(age=worker.HEARTBEAT_STALE_SECONDS + 30)
        self.assertEqual(engine.status(self.cfg, now=self.now, probe=lambda port: False)["state"], "offline")

    def test_a_live_worker_with_nothing_queued_is_unloaded(self):
        self._heartbeat()
        # No model server can be up in a test process: both ports are closed.
        self.assertEqual(engine.status(self.cfg, now=self.now, probe=lambda port: False)["state"], "unloaded")

    def test_a_running_job_makes_it_working_and_names_the_job(self):
        self._heartbeat()
        job = jobs.create(self.project.dir, "motion", ["01_0"], part_id="ch00-p1")
        jobs.claim(self.project.dir, "box-4242")
        running = [j for j in jobs.list_for(self.project.dir) if j["state"] == "running"]
        self.assertEqual(len(running), 1)

        body = engine.status(self.cfg, now=self.now, probe=lambda port: False)
        self.assertEqual(body["state"], "working")
        self.assertEqual(body["job"]["id"], job["id"])
        self.assertEqual(body["job"]["kind"], "motion")
        self.assertEqual(body["job"]["targets"], ["01_0"])

    def test_a_queued_job_also_counts_as_working(self):
        self._heartbeat()
        jobs.create(self.project.dir, "keyframes", ["1"], part_id="ch00-p1")
        self.assertEqual(engine.status(self.cfg, now=self.now, probe=lambda port: False)["state"], "working")

    def test_the_newest_failure_colours_the_state_red_with_its_reason(self):
        self._heartbeat()
        job = jobs.create(self.project.dir, "motion", ["01_0"], part_id="ch00-p1")
        claimed = jobs.claim(self.project.dir, "box-4242")
        jobs.finish(self.project.dir, claimed, "failed", "Comfy stopped answering")

        body = engine.status(self.cfg, now=self.now, probe=lambda port: False)
        self.assertEqual(body["state"], "error")
        self.assertEqual(body["error"]["id"], job["id"])
        self.assertIn("Comfy stopped answering", body["error"]["detail"])

    def test_an_old_failure_stops_colouring_the_state(self):
        self._heartbeat()
        claimed = jobs.claim(self.project.dir, "box-4242") if jobs.create(
            self.project.dir, "motion", ["01_0"], part_id="ch00-p1") else None
        jobs.finish(self.project.dir, claimed, "failed", "boom")
        # Rewrite the finish time to be well outside the memory window. A real
        # finish writes "ended" and nothing else, so this is the shape that has
        # to expire.
        old = self.now - timedelta(seconds=engine.ERROR_MEMORY_SECONDS + 60)
        raw = jobs.load(self.project.dir, claimed["id"])
        raw["ended"] = old.isoformat(timespec="seconds")
        raw.pop("finished", None)
        raw.pop("updated", None)
        jobs._write(self.project.dir, raw)

        self.assertEqual(engine.status(self.cfg, now=self.now, probe=lambda port: False)["state"], "unloaded")

    def test_a_successful_job_does_not_look_like_an_error(self):
        self._heartbeat()
        claimed = jobs.claim(self.project.dir, "box-4242") if jobs.create(
            self.project.dir, "assemble", ["ch00-p1"], part_id="ch00-p1") else None
        jobs.finish(self.project.dir, claimed, "done")
        self.assertEqual(engine.status(self.cfg, now=self.now, probe=lambda port: False)["state"], "unloaded")

    def test_the_payload_survives_json(self):
        self._heartbeat()
        text = engine.dumps(self.cfg, now=self.now)
        self.assertIn('"state"', text)
        self.assertIn('"models"', text)


if __name__ == "__main__":
    unittest.main()

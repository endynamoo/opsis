import json
import tempfile
import unittest
from pathlib import Path

from opsis import config, executors, jobs, store, worker


def _cfg(root: Path) -> config.Config:
    cfg = config.load(root / "data" / "config.json", data_dir=root / "data")
    cfg.ensure_dirs()
    return cfg


def _project(cfg) -> Path:
    project = store.create(cfg.projects_dir, "Worker Test")
    return project.dir


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg = _cfg(self.root)
        self.project_dir = _project(self.cfg)

    def test_idle_worker_returns_none(self):
        self.assertIsNone(worker.run_once(self.cfg, lambda *a: "ok"))

    def test_job_runs_and_lands_done(self):
        job = jobs.create(self.project_dir, "motion", ["01_0"])
        finished = worker.run_once(self.cfg, lambda project_dir, job, cfg: "rendered 1 beat")
        self.assertEqual(finished["state"], "done")
        self.assertEqual(finished["detail"], "rendered 1 beat")
        self.assertEqual(jobs.load(self.project_dir, job["id"])["state"], "done")

    def test_executor_gets_the_project_dir_and_cfg(self):
        seen = {}

        def executor(project_dir, job, cfg):
            seen["dir"] = Path(project_dir)
            seen["kind"] = job["kind"]
            seen["cfg"] = cfg
            return "ok"

        jobs.create(self.project_dir, "voice", ["01"])
        worker.run_once(self.cfg, executor)
        self.assertEqual(seen["dir"], self.project_dir)
        self.assertEqual(seen["kind"], "voice")
        self.assertIs(seen["cfg"], self.cfg)

    def test_failure_is_recorded_not_raised(self):
        def explode(project_dir, job, cfg):
            raise RuntimeError("Comfy went away")

        job = jobs.create(self.project_dir, "motion", ["01_0"])
        finished = worker.run_once(self.cfg, explode)
        self.assertEqual(finished["state"], "failed")
        self.assertIn("Comfy went away", finished["detail"])
        log = (self.project_dir / "jobs" / f"{job['id']}.log").read_text(encoding="utf-8")
        self.assertIn("Traceback", log)
        self.assertIn("Comfy went away", log)

    def test_log_records_the_run(self):
        job = jobs.create(self.project_dir, "keyframes", ["01_0"],
                          params={"seed": 42})
        worker.run_once(self.cfg, lambda *a: "ok")
        log = (self.project_dir / "jobs" / f"{job['id']}.log").read_text(encoding="utf-8")
        self.assertIn("keyframes", log)
        self.assertIn("01_0", log)
        self.assertIn("seed", log)

    def test_heartbeat_is_written_and_then_times_out(self):
        jobs.create(self.project_dir, "motion", ["01_0"])
        worker.run_once(self.cfg, lambda *a: "ok")
        beat = worker.read_heartbeat(self.cfg.data_dir)
        self.assertIsNotNone(beat)
        self.assertIsNone(beat["job"])
        self.assertTrue(worker.alive(self.cfg.data_dir))
        self.assertFalse(worker.alive(self.cfg.data_dir, stale_after=-1))

    def test_heartbeat_names_the_running_job(self):
        observed = {}

        def executor(project_dir, job, cfg):
            observed.update(worker.read_heartbeat(cfg.data_dir) or {})
            return "ok"

        job = jobs.create(self.project_dir, "motion", ["01_0"])
        worker.run_once(self.cfg, executor)
        self.assertEqual(observed["job"], job["id"])
        self.assertEqual(observed["kind"], "motion")

    def test_claim_is_released_after_a_job(self):
        job = jobs.create(self.project_dir, "motion", ["01_0"])
        worker.run_once(self.cfg, lambda *a: "ok")
        self.assertFalse((self.project_dir / "jobs" / f"{job['id']}.claim").exists())

    def test_a_job_cancelled_while_running_stays_cancelled(self):
        holder = {}

        def executor(project_dir, job, cfg):
            jobs.cancel(project_dir, holder["id"])
            return "finished anyway"

        job = jobs.create(self.project_dir, "continuity", ["all"], part_id="ch01-p1")
        holder["id"] = job["id"]
        finished = worker.run_once(self.cfg, executor)
        self.assertEqual(finished["state"], "cancelled")
        self.assertEqual(jobs.load(self.project_dir, job["id"])["state"], "cancelled")
        log = (self.project_dir / "jobs" / f"{job['id']}.log").read_text(encoding="utf-8")
        self.assertIn("cancelled", log)

    def test_a_cancelled_job_that_then_raises_is_still_cancelled(self):
        holder = {}

        def executor(project_dir, job, cfg):
            jobs.cancel(project_dir, holder["id"])
            raise jobs.Cancelled("stopped between beats")

        job = jobs.create(self.project_dir, "continuity", ["all"], part_id="ch01-p1")
        holder["id"] = job["id"]
        finished = worker.run_once(self.cfg, executor)
        self.assertEqual(finished["state"], "cancelled")

    def test_a_cancel_whose_record_write_was_lost_is_still_a_cancel(self):
        """Only the cancel marker survived (the record still says running)."""
        holder = {}

        def executor(project_dir, job, cfg):
            jobs._cancel_marker(project_dir, holder["id"]).write_text("now", encoding="utf-8")
            raise jobs.Cancelled("stopped between beats")

        job = jobs.create(self.project_dir, "continuity", ["all"], part_id="ch01-p1")
        holder["id"] = job["id"]
        finished = worker.run_once(self.cfg, executor)
        self.assertEqual(finished["state"], "cancelled")
        self.assertEqual(jobs.load(self.project_dir, job["id"])["state"], "cancelled")

    def test_run_forever_drains_the_queue_and_stops(self):
        for beat in ("01_0", "01_1", "01_2"):
            jobs.create(self.project_dir, "motion", [beat])
        count = worker.run_forever(self.cfg, lambda *a: "ok", poll=0.01, max_jobs=3)
        self.assertEqual(count, 3)
        self.assertTrue(all(j["state"] == "done" for j in jobs.list_for(self.project_dir)))

    def test_stop_file_ends_the_loop(self):
        worker.request_stop(self.cfg)
        count = worker.run_forever(self.cfg, lambda *a: "ok", poll=0.01, max_jobs=5)
        self.assertEqual(count, 0)
        worker.clear_stop(self.cfg)
        self.assertFalse(worker.stop_requested(self.cfg))

    def test_an_idle_worker_still_beats(self):
        """Between jobs the cockpit must see it alive; on exit it must see it dead."""
        import threading
        import time

        worker.clear_stop(self.cfg)
        thread = threading.Thread(target=worker.run_forever,
                                  args=(self.cfg, lambda *a: "ok"),
                                  kwargs={"poll": 0.02}, daemon=True)
        thread.start()
        alive_during = False
        deadline = time.time() + 2
        while time.time() < deadline:
            beat = worker.read_heartbeat(self.cfg.data_dir)
            if beat and beat.get("at"):
                alive_during = worker.alive(self.cfg.data_dir)
                break
            time.sleep(0.02)
        worker.request_stop(self.cfg)
        thread.join(timeout=5)
        self.assertTrue(alive_during, "an idle worker looked dead")
        self.assertFalse(worker.alive(self.cfg.data_dir), "a stopped worker still looked alive")

    def test_jobs_from_several_projects_are_served_by_one_worker(self):
        second = store.create(self.cfg.projects_dir, "Second Book")
        jobs.create(self.project_dir, "motion", ["01_0"])
        jobs.create(second.dir, "motion", ["02_0"])
        worker.run_forever(self.cfg, lambda *a: "ok", poll=0.01, max_jobs=2)
        self.assertEqual(jobs.list_for(self.project_dir)[0]["state"], "done")
        self.assertEqual(jobs.list_for(second.dir)[0]["state"], "done")


class ExecutorDispatchTest(unittest.TestCase):
    def test_unknown_kind_is_a_clear_failure(self):
        root = Path(tempfile.mkdtemp())
        cfg = _cfg(root)
        project_dir = _project(cfg)
        job = jobs.create(project_dir, "assemble", ["ch01-p1"])
        job["kind"] = "mystery"
        execute = executors.build(cfg)
        with self.assertRaises(executors.ExecutorUnavailable):
            execute(project_dir, job, cfg)

    def test_render_kinds_need_a_workspace_first(self):
        root = Path(tempfile.mkdtemp())
        cfg = _cfg(root)
        project_dir = _project(cfg)
        execute = executors.build(cfg)
        for kind in ("keyframes", "motion", "voice"):
            job = jobs.create(project_dir, kind, ["01_0"])
            with self.assertRaises(executors.ExecutorUnavailable) as ctx:
                execute(project_dir, job, cfg)
            self.assertIn("workspace", str(ctx.exception))

    def test_assemble_without_a_workspace_says_so(self):
        root = Path(tempfile.mkdtemp())
        cfg = _cfg(root)
        project_dir = _project(cfg)
        job = jobs.create(project_dir, "assemble", ["ch01-p1"], part_id="ch01-p1")
        with self.assertRaises(executors.ExecutorUnavailable) as ctx:
            executors.build(cfg)(project_dir, job, cfg)
        self.assertIn("no workspace", str(ctx.exception))

    def test_job_record_survives_a_json_round_trip(self):
        root = Path(tempfile.mkdtemp())
        cfg = _cfg(root)
        project_dir = _project(cfg)
        job = jobs.create(project_dir, "motion", ["01_0"], params={"frames": 97})
        raw = json.loads((project_dir / "jobs" / f"{job['id']}.json")
                         .read_text(encoding="utf-8"))
        self.assertEqual(raw["params"]["frames"], 97)


if __name__ == "__main__":
    unittest.main()

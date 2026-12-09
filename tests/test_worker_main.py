import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opsis import config, jobs, store, worker, worker_main

ROOT = Path(__file__).resolve().parents[1]


class WorkerMainTest(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp()) / "data"
        self.env = mock.patch.dict(os.environ, {"OPSIS_DATA_DIR": str(self.data)})
        self.env.start()

    def tearDown(self):
        worker.release_single_instance()
        self.env.stop()

    def test_a_job_left_running_by_a_dead_worker_is_failed_at_start(self):
        cfg = config.load()
        cfg.ensure_dirs()
        project = store.create(cfg.projects_dir, "Orphan Book")
        job = jobs.create(project.dir, "motion", ["01_0"])
        job.update(state="running", worker="dead-host-1")
        jobs._write(project.dir, job)
        (jobs.jobs_dir(project.dir) / f"{job['id']}.claim").write_text("dead-host-1")
        self.assertEqual(worker_main.main(["--once"]), 0)
        after = jobs.load(project.dir, job["id"])
        self.assertEqual(after["state"], "failed")
        self.assertIn("worker stopped", after["detail"])
        self.assertFalse((jobs.jobs_dir(project.dir) / f"{job['id']}.claim").exists())

    def test_a_stale_stop_request_does_not_stop_a_fresh_worker(self):
        cfg = config.load()
        cfg.ensure_dirs()
        worker.request_stop(cfg)
        project = store.create(cfg.projects_dir, "Stop Book")
        jobs.create(project.dir, "motion", ["01_0"])
        with mock.patch("opsis.executors.build", return_value=lambda *a: "stub ok"):
            self.assertEqual(worker_main.main(["--jobs", "1", "--poll", "0.01"]), 0)
        self.assertEqual(jobs.list_for(project.dir)[0]["state"], "done")

    def test_once_with_an_empty_queue_exits_zero(self):
        self.assertEqual(worker_main.main(["--once"]), 0)

    def test_once_runs_a_job_and_reports_its_state(self):
        cfg = config.load()
        cfg.ensure_dirs()
        project = store.create(cfg.projects_dir, "CLI Book")
        jobs.create(project.dir, "assemble", ["ch01-p1"], part_id="ch01-p1")
        # assemble fails without a workspace, which is a clean "failed" exit 1
        code = worker_main.main(["--once"])
        self.assertEqual(code, 1)
        state = jobs.list_for(project.dir)[0]["state"]
        self.assertEqual(state, "failed")

    def test_jobs_flag_drains_a_queue(self):
        cfg = config.load()
        cfg.ensure_dirs()
        project = store.create(cfg.projects_dir, "Queue Book")
        for beat in ("01_0", "01_1"):
            jobs.create(project.dir, "motion", [beat])
        with mock.patch("opsis.executors.build", return_value=lambda *a: "stub ok"):
            code = worker_main.main(["--jobs", "2", "--poll", "0.01"])
        self.assertEqual(code, 0)
        self.assertTrue(all(j["state"] == "done" for j in jobs.list_for(project.dir)))


class ScriptTest(unittest.TestCase):
    def test_scripts_are_ascii(self):
        for name in ("run_worker.ps1", "install_worker_task.ps1"):
            data = (ROOT / "scripts" / name).read_bytes()
            self.assertEqual([b for b in data if b > 127], [], f"{name} is not ASCII")

    def test_worker_script_runs_the_module(self):
        text = (ROOT / "scripts" / "run_worker.ps1").read_text(encoding="utf-8")
        self.assertIn("opsis.worker_main", text)
        self.assertIn("worker.stop", text)

    def test_task_script_registers_an_interactive_task(self):
        text = (ROOT / "scripts" / "install_worker_task.ps1").read_text(encoding="utf-8")
        self.assertIn("/IT", text)
        self.assertIn("OpsisWorker", text)

    def test_task_script_leaves_exactly_one_worker(self):
        """A stale worker keeps serving old modules; Comfy then 'renders' in 0.01 s."""
        text = (ROOT / "scripts" / "install_worker_task.ps1").read_text(encoding="utf-8")
        self.assertIn("opsis.worker_main", text)
        self.assertIn("Stop-Process", text)
        self.assertIn("/End", text)


if __name__ == "__main__":
    unittest.main()

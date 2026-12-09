"""The queue survives crashes, races and failed writes without stranding a job."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opsis import config, jobs, lane, store, worker


class _Cfg:
    def __init__(self, root: Path):
        self.cfg = config.load(root / "config.json", data_dir=root / "data")
        self.cfg.ensure_dirs()


class JobFailureTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _Cfg(Path(tempfile.mkdtemp())).cfg
        self.project = store.create(self.cfg.projects_dir, "Fail Book")

    def tearDown(self):
        worker.release_single_instance()

    def _job(self):
        return jobs.create(self.project.dir, "motion", ["01_0"])

    def test_a_failed_write_while_claiming_leaves_the_job_claimable(self):
        job = self._job()
        with mock.patch.object(jobs, "_write", side_effect=PermissionError("held open")):
            with self.assertRaises(PermissionError):
                jobs.claim(self.project.dir, "w1")
        self.assertFalse((jobs.jobs_dir(self.project.dir) / f"{job['id']}.claim").exists())
        claimed = jobs.claim(self.project.dir, "w1")
        self.assertEqual(claimed["id"], job["id"])

    def test_a_cancel_between_listing_and_claiming_wins(self):
        job = self._job()
        real_list = jobs.list_for

        def list_then_cancel(project_dir):
            listing = real_list(project_dir)
            jobs.cancel(project_dir, job["id"])
            return listing

        with mock.patch.object(jobs, "list_for", list_then_cancel):
            self.assertIsNone(jobs.claim(self.project.dir, "w1"))
        self.assertEqual(jobs.load(self.project.dir, job["id"])["state"], "cancelled")
        self.assertFalse((jobs.jobs_dir(self.project.dir) / f"{job['id']}.claim").exists())

    def test_writes_leave_no_temp_files(self):
        job = self._job()
        jobs.cancel(self.project.dir, job["id"])
        leftovers = [p.name for p in jobs.jobs_dir(self.project.dir).iterdir()
                     if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])

    def test_a_failed_replace_cleans_its_temp_file(self):
        job = self._job()
        with mock.patch.object(jobs.os, "replace", side_effect=PermissionError("held")), \
                mock.patch.object(jobs.time, "sleep"):
            with self.assertRaises(PermissionError):
                jobs.cancel(self.project.dir, job["id"])
        leftovers = [p.name for p in jobs.jobs_dir(self.project.dir).iterdir()
                     if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])

    def test_ctrl_c_mid_job_records_the_job_as_failed(self):
        job = self._job()

        def interrupted(*_args):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            worker.run_once(self.cfg, interrupted, "w1")
        after = jobs.load(self.project.dir, job["id"])
        self.assertEqual(after["state"], "failed")
        self.assertIn("interrupted", after["detail"])

    def test_one_bad_iteration_does_not_end_the_worker(self):
        job = self._job()
        calls = []
        real = worker.run_once

        def flaky(cfg, executor, worker_id="worker"):
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError("job file held open")
            return real(cfg, executor, worker_id)

        with mock.patch.object(worker, "run_once", flaky):
            done = worker.run_forever(self.cfg, lambda *a: "ok", poll=0.01, max_jobs=1)
        self.assertEqual(done, 1)
        self.assertEqual(jobs.load(self.project.dir, job["id"])["state"], "done")

    def test_recover_only_touches_running_jobs(self):
        queued = self._job()
        running = self._job()
        running.update(state="running", worker="gone")
        jobs._write(self.project.dir, running)
        recovered = jobs.recover_orphans(self.cfg.projects_dir, "worker died")
        self.assertEqual([j["id"] for j in recovered], [running["id"]])
        self.assertEqual(jobs.load(self.project.dir, queued["id"])["state"], "queued")

    def test_a_new_claim_closes_the_old_lock_handle(self):
        other = config.load(self.cfg.data_dir / "x.json", data_dir=self.cfg.data_dir / "other")
        other.ensure_dirs()
        self.assertTrue(worker.claim_single_instance(self.cfg))
        first = worker._LOCK_HANDLE
        self.assertTrue(worker.claim_single_instance(other))
        self.assertTrue(first.closed)

    def test_heartbeat_survives_any_os_error(self):
        with mock.patch.object(Path, "write_text", side_effect=OSError("disk full")), \
                mock.patch.object(worker.time, "sleep"):
            worker._write_heartbeat(self.cfg.data_dir, {"at": 1})  # must not raise


class _Child:
    def __init__(self, code=None):
        self.returncode = code
        self.killed = False

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


class LaneStartupTest(unittest.TestCase):
    def _lane(self):
        tmp = Path(tempfile.mkdtemp())
        exe, model = tmp / "llama-server.exe", tmp / "m.gguf"
        exe.write_bytes(b""), model.write_bytes(b"")
        return lane.Lane(exe=exe, model=model, get_json=lambda url: (_ for _ in ()).throw(OSError()))

    def test_a_lane_that_never_answers_is_killed(self):
        child = _Child()
        with mock.patch("opsis.lane.proc.spawn", return_value=child), \
                mock.patch("opsis.lane.time.sleep"):
            with self.assertRaises(lane.LaneError):
                self._lane().ensure(timeout=0.05)
        self.assertTrue(child.killed)

    def test_a_lane_that_exits_is_reported_at_once(self):
        child = _Child(code=3)
        with mock.patch("opsis.lane.proc.spawn", return_value=child):
            with self.assertRaises(lane.LaneError) as ctx:
                self._lane().ensure(timeout=60)
        self.assertIn("code 3", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import threading
import unittest
from pathlib import Path

from opsis import jobs


class JobStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()) / "proj"
        self.dir.mkdir()

    def test_create_queues_a_job(self):
        job = jobs.create(self.dir, "motion", ["01_0", "01_1"], part_id="ch01-p1",
                          params={"tier": "fast"})
        self.assertEqual(job["state"], "queued")
        self.assertEqual(job["targets"], ["01_0", "01_1"])
        self.assertTrue((self.dir / "jobs" / f"{job['id']}.json").exists())

    def test_unknown_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            jobs.create(self.dir, "interpretive-dance", ["01_0"])

    def test_empty_targets_rejected(self):
        with self.assertRaises(ValueError):
            jobs.create(self.dir, "motion", [])

    def test_load_and_list(self):
        first = jobs.create(self.dir, "motion", ["01_0"])
        second = jobs.create(self.dir, "voice", ["01"])
        listed = jobs.list_for(self.dir)
        self.assertEqual([j["id"] for j in listed], [first["id"], second["id"]])
        self.assertEqual(jobs.load(self.dir, first["id"])["kind"], "motion")

    def test_list_of_missing_dir_is_empty(self):
        self.assertEqual(jobs.list_for(Path(tempfile.mkdtemp()) / "nope"), [])

    def test_finish_records_state_and_detail(self):
        job = jobs.create(self.dir, "motion", ["01_0"])
        done = jobs.finish(self.dir, job, "failed", "boom")
        self.assertEqual(done["state"], "failed")
        self.assertEqual(done["detail"], "boom")
        self.assertIsNotNone(done["ended"])

    def test_cancel_and_cancel_is_idempotent(self):
        job = jobs.create(self.dir, "motion", ["01_0"])
        self.assertEqual(jobs.cancel(self.dir, job["id"])["state"], "cancelled")
        again = jobs.cancel(self.dir, job["id"])
        self.assertEqual(again["state"], "cancelled")

    def test_cancel_leaves_finished_jobs_alone(self):
        job = jobs.create(self.dir, "motion", ["01_0"])
        jobs.finish(self.dir, job, "done", "ok")
        self.assertEqual(jobs.cancel(self.dir, job["id"])["state"], "done")

    def test_active_excludes_finished(self):
        first = jobs.create(self.dir, "motion", ["01_0"])
        second = jobs.create(self.dir, "motion", ["01_1"])
        jobs.finish(self.dir, first, "done", "ok")
        self.assertEqual([j["id"] for j in jobs.active_for(self.dir)], [second["id"]])

    def test_claim_takes_the_oldest_queued_job(self):
        first = jobs.create(self.dir, "motion", ["01_0"])
        jobs.create(self.dir, "voice", ["01"])
        claimed = jobs.claim(self.dir, "worker-a")
        self.assertEqual(claimed["id"], first["id"])
        self.assertEqual(claimed["state"], "running")
        self.assertEqual(claimed["worker"], "worker-a")

    def test_claim_skips_jobs_already_taken(self):
        jobs.create(self.dir, "motion", ["01_0"])
        self.assertIsNotNone(jobs.claim(self.dir, "worker-a"))
        self.assertIsNone(jobs.claim(self.dir, "worker-b"))

    def test_two_threads_cannot_claim_the_same_job(self):
        jobs.create(self.dir, "motion", ["01_0"])
        results = []
        lock = threading.Lock()

        def contender(name):
            got = jobs.claim(self.dir, name)
            with lock:
                results.append(got)

        threads = [threading.Thread(target=contender, args=(f"w{i}",)) for i in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        claimed = [r for r in results if r]
        self.assertEqual(len(claimed), 1, f"double claim: {claimed}")

    def test_claim_any_spans_projects_oldest_first(self):
        root = Path(tempfile.mkdtemp())
        first = root / "proj-a"
        second = root / "proj-b"
        for project_dir in (first, second):
            project_dir.mkdir()
            (project_dir / "project.json").write_text("{}", encoding="utf-8")
        jobs.create(second, "motion", ["01_0"])
        claimed = jobs.claim_any(root, "worker")
        self.assertIsNotNone(claimed)
        project_dir, _job = claimed
        self.assertTrue(str(project_dir).endswith("proj-b"))

    def test_claim_any_takes_the_oldest_job_not_the_first_project_by_name(self):
        """proj-z's job is older, so it runs before proj-a's newer one."""
        root = Path(tempfile.mkdtemp())
        early, late = root / "proj-a", root / "proj-z"
        for project_dir in (early, late):
            project_dir.mkdir()
            (project_dir / "project.json").write_text("{}", encoding="utf-8")
        older = jobs.create(late, "motion", ["01_0"])
        newer = jobs.create(early, "motion", ["01_0"])
        self.assertLess(older["created_ns"], newer["created_ns"])
        project_dir, job = jobs.claim_any(root, "worker")
        self.assertEqual(job["id"], older["id"])
        self.assertTrue(str(project_dir).endswith("proj-z"))
        project_dir, job = jobs.claim_any(root, "worker")
        self.assertEqual(job["id"], newer["id"])

    def test_a_cancel_between_the_reread_and_the_running_write_still_wins(self):
        """The claim re-reads 'queued', a cancel lands, then the claim writes 'running'."""
        from unittest import mock

        job = jobs.create(self.dir, "motion", ["01_0"])
        real_write = jobs._write

        def write_after_a_cancel(project_dir, record):
            if record.get("state") == "running" and not getattr(write_after_a_cancel, "done", False):
                write_after_a_cancel.done = True
                jobs.cancel(project_dir, record["id"])
            real_write(project_dir, record)

        with mock.patch.object(jobs, "_write", side_effect=write_after_a_cancel):
            self.assertIsNone(jobs.claim(self.dir, "worker"))
        self.assertEqual(jobs.load(self.dir, job["id"])["state"], "cancelled")
        self.assertFalse((self.dir / "jobs" / f"{job['id']}.claim").exists())

    def test_a_cancelled_job_is_never_claimed(self):
        job = jobs.create(self.dir, "motion", ["01_0"])
        jobs.cancel(self.dir, job["id"])
        self.assertIsNone(jobs.claim(self.dir, "worker"))
        self.assertTrue(jobs.cancel_requested(self.dir, job["id"]))

    def test_cancelling_a_finished_job_changes_nothing(self):
        job = jobs.create(self.dir, "motion", ["01_0"])
        jobs.finish(self.dir, job, "done", "ok")
        self.assertEqual(jobs.cancel(self.dir, job["id"])["state"], "done")
        self.assertFalse(jobs.cancel_requested(self.dir, job["id"]))

    def test_claim_any_with_nothing_queued(self):
        self.assertIsNone(jobs.claim_any(self.dir.parent, "worker"))

    def test_release_claim_allows_a_retry(self):
        job = jobs.create(self.dir, "motion", ["01_0"])
        jobs.claim(self.dir, "worker")
        jobs.release_claim(self.dir, job["id"])
        jobs.finish(self.dir, job, "failed", "retry please")
        self.assertTrue((self.dir / "jobs" / f"{job['id']}.json").exists())

    def test_log_path_follows_the_job_record(self):
        job = jobs.create(self.dir, "motion", ["01_0"])
        self.assertEqual(jobs.log_path(self.dir, job).name, f"{job['id']}.log")

    def test_json_is_readable_by_eye(self):
        job = jobs.create(self.dir, "motion", ["01_0"])
        raw = json.loads((self.dir / "jobs" / f"{job['id']}.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["kind"], "motion")


if __name__ == "__main__":
    unittest.main()

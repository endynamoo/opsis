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

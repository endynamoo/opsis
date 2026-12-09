"""Cancel stops the work, not just the queue: child processes, Comfy renders, takes."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from opsis import comfy, executors, jobs, proc, store, takes
from tests.test_executors import FakeComfy, _workspace_with_shots

SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


class StoppableRunTest(unittest.TestCase):
    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "job.log"

    def test_should_stop_kills_the_child(self):
        started = time.monotonic()
        with self.assertRaises(proc.Stopped):
            proc.run(SLEEPER, log_path=self.log, should_stop=lambda: True, poll=0.1)
        self.assertLess(time.monotonic() - started, 20)

    def test_a_timeout_kills_the_child(self):
        started = time.monotonic()
        with self.assertRaises(proc.TimedOut):
            proc.run(SLEEPER, log_path=self.log, timeout=0.5,
                     should_stop=lambda: False, poll=0.1)
        self.assertLess(time.monotonic() - started, 20)

    def test_a_child_that_finishes_reports_its_code(self):
        result = proc.run([sys.executable, "-c", "print('hi')"], log_path=self.log,
                          check=False, should_stop=lambda: False, poll=0.1)
        self.assertEqual(result.returncode, 0)
        self.assertIn("hi", self.log.read_text(encoding="utf-8"))

    def test_a_failing_child_still_raises_with_check(self):
        with self.assertRaises(RuntimeError):
            proc.run([sys.executable, "-c", "raise SystemExit(3)"], log_path=self.log,
                     should_stop=lambda: False, poll=0.1)


class ChildJobCancelTest(unittest.TestCase):
    def test_cancelling_a_running_child_job_raises_cancelled(self):
        root = Path(tempfile.mkdtemp())
        project = store.create(root, "Cancel Book")
        job = jobs.create(project.dir, "assemble", ["ch01-p1"], part_id="ch01-p1")
        jobs.cancel(project.dir, job["id"])
        with mock.patch.object(executors, "REPO", root):
            with self.assertRaises(jobs.Cancelled):
                executors._run_child(SLEEPER, project.dir, job, root / "job.log")

    def test_a_job_timeout_is_a_clean_failure(self):
        root = Path(tempfile.mkdtemp())
        project = store.create(root, "Slow Book")
        job = jobs.create(project.dir, "assemble", ["ch01-p1"], part_id="ch01-p1",
                          params={"timeout": 0.5})
        with self.assertRaises(executors.ExecutorUnavailable) as ctx:
            executors._run_child(SLEEPER, project.dir, job, root / "job.log")
        self.assertIn("ran past", str(ctx.exception))


class ComfyWaitTest(unittest.TestCase):
    def _client(self, posted):
        client = comfy.Comfy(get_json=lambda *a, **k: {},
                             post_json=lambda url, payload: posted.append((url, payload)) or {})
        client.supervisor.poll = lambda: None
        return client

    def test_a_stop_takes_the_prompt_out_of_comfy(self):
        posted = []
        with self.assertRaises(comfy.Interrupted):
            self._client(posted).wait("p1", should_stop=lambda: True, poll=0.01)
        urls = [url for url, _ in posted]
        self.assertTrue(any(url.endswith("/queue") for url in urls))
        self.assertTrue(any(url.endswith("/interrupt") for url in urls))

    def test_a_timeout_also_frees_the_gpu(self):
        posted = []
        with self.assertRaises(comfy.ComfyError):
            self._client(posted).wait("p1", timeout=0.05, poll=0.01)
        self.assertTrue(any(url.endswith("/interrupt") for url, _ in posted))


class MotionCancelTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg, self.folder = _workspace_with_shots(self.root)
        self.project_dir = store.list_all(self.cfg.projects_dir)[0].dir
        self.produced = self.root / "produced.mp4"
        self.produced.write_bytes(b"video")

    def test_a_cancel_during_the_render_commits_no_take(self):
        job = jobs.create(self.project_dir, "motion", ["01_1"], part_id="ch01-p1")
        project_dir = self.project_dir

        class CancelledMidRender(FakeComfy):
            def wait(self, prompt_id, **_):
                jobs.cancel(project_dir, job["id"])
                return self.produced

        with self.assertRaises(jobs.Cancelled):
            executors.motion(self.project_dir, job, self.cfg,
                             client=CancelledMidRender(self.produced),
                             transcode=lambda s, d: Path(d).write_bytes(b"x"))
        self.assertNotIn("01_1", takes.load(self.folder))

    def test_an_interrupted_render_is_a_cancel(self):
        job = jobs.create(self.project_dir, "motion", ["01_1"], part_id="ch01-p1")

        class Interrupting(FakeComfy):
            def wait(self, prompt_id, should_stop=None, **_):
                raise comfy.Interrupted("stopped")

        with self.assertRaises(jobs.Cancelled):
            executors.motion(self.project_dir, job, self.cfg,
                             client=Interrupting(self.produced),
                             transcode=lambda s, d: Path(d).write_bytes(b"x"))


if __name__ == "__main__":
    unittest.main()

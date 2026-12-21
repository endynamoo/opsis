"""Two edits at once must both land: project.json in the app, takes.json across processes."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from opsis import config, server, store, takes

REPO = Path(__file__).resolve().parents[1]


class ProjectLockTest(unittest.TestCase):
    def test_concurrent_edits_to_one_project_all_survive(self):
        tmp = Path(tempfile.mkdtemp())
        cfg = config.load(tmp / "config.json", data_dir=tmp / "data")
        cfg.ensure_dirs()
        client = TestClient(server.create_app(cfg))
        client.post("/api/projects", data={"title": "Race", "text": "Hello.\n"})

        real_load = store.load

        def slow_load(*args, **kwargs):
            project = real_load(*args, **kwargs)
            time.sleep(0.05)  # widen the window between load and save
            return project

        fields = ("style", "subject", "identity", "image", "voice")
        with mock.patch.object(store, "load", slow_load):
            threads = [threading.Thread(target=lambda f=f: client.patch(
                "/api/projects/race/look", data={f: f"{f}-value"})) for f in fields]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        look = client.get("/api/projects/race").json()["look"]
        for field in fields:
            self.assertEqual(look.get(field), f"{field}-value", look)
        leftovers = [p.name for p in (cfg.projects_dir / "race").iterdir() if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])


class TakesLockTest(unittest.TestCase):
    def setUp(self):
        self.ws = Path(tempfile.mkdtemp())

    def test_concurrent_adds_from_threads_all_land(self):
        threads = [threading.Thread(target=takes.add, args=(self.ws, 1, 0, f"m01_0_t{i}.mp4"))
                   for i in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(takes.load(self.ws)["01_0"]["takes"]), 12)
        self.assertFalse((self.ws / takes.LOCK_NAME).exists())

    def test_concurrent_adds_from_processes_all_land(self):
        code = ("import sys; from pathlib import Path; from opsis import takes\n"
                "for i in range(15): takes.add(Path(sys.argv[1]), 1, 0, f'{sys.argv[2]}_{i}.mp4')")
        env = dict(os.environ, PYTHONPATH=str(REPO))
        children = [subprocess.Popen([sys.executable, "-c", code, str(self.ws), name],
                                     cwd=REPO, env=env) for name in ("a", "b", "c")]
        for child in children:
            self.assertEqual(child.wait(timeout=120), 0)
        self.assertEqual(len(takes.load(self.ws)["01_0"]["takes"]), 45)

    def test_a_stale_lock_from_a_dead_process_is_broken(self):
        lock = self.ws / takes.LOCK_NAME
        lock.write_text("12345")
        old = time.time() - takes.LOCK_STALE_SECONDS - 5
        os.utime(lock, (old, old))
        self.assertEqual(takes.add(self.ws, 1, 0, "m01_0.mp4"), 0)

    def test_a_live_lock_times_out_instead_of_hanging(self):
        (self.ws / takes.LOCK_NAME).write_text("12345")
        with mock.patch.object(takes, "LOCK_WAIT_SECONDS", 0.2):
            with self.assertRaises(TimeoutError):
                takes.add(self.ws, 1, 0, "m01_0.mp4")


class TakesWindowsSharingTest(unittest.TestCase):
    """Windows answers PermissionError while another process has the file open or is
    deleting it. Each case below is a moment that crashed a writer or lost takes."""

    def setUp(self):
        self.ws = Path(tempfile.mkdtemp())

    def test_a_lock_still_being_deleted_is_waited_for(self):
        real_open = os.open
        calls = []

        def busy_once(path, flags, *args):
            if str(path).endswith(takes.LOCK_NAME) and not calls:
                calls.append(1)
                raise PermissionError(13, "delete pending", str(path))
            return real_open(path, flags, *args)

        with mock.patch.object(takes.os, "open", side_effect=busy_once):
            self.assertEqual(takes.add(self.ws, 1, 0, "m01_0.mp4"), 0)
        self.assertEqual(calls, [1])

    def test_save_retries_while_a_reader_holds_the_file(self):
        real_replace = os.replace
        calls = []

        def held_once(src, dst):
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError(5, "access denied", str(dst))
            return real_replace(src, dst)

        with mock.patch.object(takes.os, "replace", side_effect=held_once), \
                mock.patch.object(takes.time, "sleep"):
            takes.add(self.ws, 1, 0, "m01_0.mp4")
        self.assertEqual(len(takes.load(self.ws)["01_0"]["takes"]), 1)
        self.assertEqual([p.name for p in self.ws.glob("*.tmp")], [])

    def test_a_writer_that_cannot_read_never_saves_an_empty_file(self):
        takes.add(self.ws, 1, 0, "m01_0.mp4")
        takes.add(self.ws, 1, 0, "m01_0_t1.mp4")
        real_read = Path.read_text

        def unreadable(path, *args, **kwargs):
            if path.name == takes.TAKES_NAME:
                raise PermissionError(5, "access denied", str(path))
            return real_read(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", unreadable), \
                mock.patch.object(takes.time, "sleep"):
            with self.assertRaises(PermissionError):
                takes.add(self.ws, 1, 0, "m01_0_t2.mp4")
            self.assertEqual(takes.load(self.ws), {})        # a reader just gets nothing
        self.assertEqual(len(takes.load(self.ws)["01_0"]["takes"]), 2)



if __name__ == "__main__":
    unittest.main()

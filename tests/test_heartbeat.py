"""The heartbeat must tick during a job, not only at its edges.

A render takes minutes; if the heartbeat is written only when the job starts and when
it ends, every reader calls a busy worker "offline" for those minutes - which is how a
working batch looks broken.
"""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from opsis import config, heartbeat, worker


class BeatTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.root / "data" / "config.json",
                               data_dir=self.root / "data")
        self.cfg.ensure_dirs()

    def test_the_beat_writes_while_it_runs(self):
        beat = heartbeat.Beat(self.cfg.data_dir,
                              heartbeat.payload("box-1", {"id": "j1", "kind": "motion",
                                                          "targets": ["01_0"]}),
                              interval=0.05)
        beat.start()
        time.sleep(0.18)
        seen = worker.read_heartbeat(self.cfg.data_dir)
        beat.stop()
        self.assertIsNotNone(seen)
        self.assertEqual(seen["job"], "j1")
        self.assertEqual(seen["kind"], "motion")

    def test_the_beat_keeps_the_timestamp_fresh(self):
        beat = heartbeat.Beat(self.cfg.data_dir, heartbeat.payload("box-1", None),
                              interval=0.05)
        beat.start()
        time.sleep(0.12)
        first = worker.read_heartbeat(self.cfg.data_dir)["at"]
        time.sleep(0.15)
        second = worker.read_heartbeat(self.cfg.data_dir)["at"]
        beat.stop()
        self.assertGreater(second, first)

    def test_stopping_leaves_the_worker_alive_reading_stale(self):
        """After the beat stops, the heartbeat ages out - that is the whole point."""
        beat = heartbeat.Beat(self.cfg.data_dir, heartbeat.payload("box-1", None),
                              interval=0.05)
        beat.start()
        time.sleep(0.1)
        beat.stop()
        seen = worker.read_heartbeat(self.cfg.data_dir)
        seen["at"] = time.time() - worker.HEARTBEAT_STALE_SECONDS - 5
        worker._write_heartbeat(self.cfg.data_dir, seen)
        self.assertFalse(worker.alive(self.cfg.data_dir))


class ReadDuringReplaceTest(unittest.TestCase):
    """Reading while the beat thread replaces the file must not report "no worker".

    On Windows, opening the heartbeat mid-replace fails. read_heartbeat used to turn
    that into None, so the cockpit flickered a busy worker to offline, and the
    worker test that reads the heartbeat from inside a job failed now and then in CI.
    """

    def setUp(self):
        self.data = Path(tempfile.mkdtemp())
        worker._write_heartbeat(self.data, {"job": "j1", "at": time.time()})

    def test_a_transient_read_failure_is_retried(self):
        real = Path.read_text
        failures = {"left": 2}

        def flaky(path, *args, **kwargs):
            if path.name == worker.heartbeat_path(self.data).name and failures["left"]:
                failures["left"] -= 1
                raise PermissionError(13, "being replaced")
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", flaky):
            seen = worker.read_heartbeat(self.data)
        self.assertEqual(failures["left"], 0)
        self.assertIsNotNone(seen)
        self.assertEqual(seen["job"], "j1")

    def test_a_read_that_keeps_failing_still_gives_up(self):
        with mock.patch.object(Path, "read_text",
                               side_effect=PermissionError(13, "locked")):
            self.assertIsNone(worker.read_heartbeat(self.data))

    def test_reads_never_miss_while_the_file_is_rewritten(self):
        stop = threading.Event()

        def write():
            while not stop.is_set():
                worker._write_heartbeat(self.data, {"job": "j1", "at": time.time()})

        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        misses = 0
        try:
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                if worker.read_heartbeat(self.data) is None:
                    misses += 1
        finally:
            stop.set()
            writer.join(timeout=5)
        self.assertEqual(misses, 0)


if __name__ == "__main__":
    unittest.main()

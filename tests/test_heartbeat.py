"""The heartbeat must tick during a job, not only at its edges.

A render takes minutes; if the heartbeat is written only when the job starts and when
it ends, every reader calls a busy worker "offline" for those minutes - which is how a
working batch looks broken.
"""
import tempfile
import time
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()

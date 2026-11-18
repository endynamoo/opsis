"""One worker per machine, enforced by an OS-held lock.

Two workers used to run at once - a restarted scheduled task next to the original.
With hotswap enabled that is destructive: the second worker's "make room for ComfyUI"
stopped the server the first worker was rendering on, and the job died with
"Comfy stopped answering while ... was rendering".
"""
import tempfile
import unittest
from pathlib import Path

from opsis import config, worker


class SingleInstanceTest(unittest.TestCase):
    def setUp(self):
        worker.release_single_instance()
        self.root = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.root / "data" / "config.json",
                               data_dir=self.root / "data")
        self.cfg.ensure_dirs()

    def tearDown(self):
        worker.release_single_instance()

    def test_the_first_worker_gets_the_queue(self):
        self.assertTrue(worker.claim_single_instance(self.cfg))
        # The locked byte cannot be read back while it is held - that is the point.
        self.assertTrue((self.cfg.data_dir / "worker.lock").exists())
        self.assertFalse(worker.claim_single_instance(self.cfg))

    def test_a_second_worker_is_refused(self):
        self.assertTrue(worker.claim_single_instance(self.cfg))
        self.assertFalse(worker.claim_single_instance(self.cfg))

    def test_the_lock_can_be_given_back(self):
        self.assertTrue(worker.claim_single_instance(self.cfg))
        worker.release_single_instance()
        self.assertTrue(worker.claim_single_instance(self.cfg))


if __name__ == "__main__":
    unittest.main()

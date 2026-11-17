import json
import tempfile
import unittest
from pathlib import Path

from opsis import config


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg_path = self.tmp / "config.json"

    def test_defaults_point_at_this_box(self):
        cfg = config.load(self.cfg_path)
        self.assertTrue(str(cfg.paths["faraday_root"]).endswith("FaradayFilm"))
        self.assertEqual(cfg.part_size, config.DEFAULT_PART_SIZE)

    def test_missing_path_reported_not_raised(self):
        cfg = config.load(self.cfg_path, paths={"comfy_root": self.tmp / "nope"})
        health = cfg.health()
        self.assertFalse(health["comfy_root"]["ok"])
        self.assertIn("missing", health["comfy_root"]["detail"])
        self.assertIn("comfy_root", cfg.missing())

    def test_existing_path_is_ok(self):
        cfg = config.load(self.cfg_path, paths={"faraday_root": self.tmp})
        self.assertTrue(cfg.health()["faraday_root"]["ok"])

    def test_roundtrip(self):
        cfg = config.load(self.cfg_path, part_size=7, paths={"faraday_root": self.tmp})
        cfg.save()
        raw = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["part_size"], 7)
        again = config.load(self.cfg_path)
        self.assertEqual(again.part_size, 7)
        self.assertEqual(again.paths["faraday_root"], self.tmp)

    def test_explicit_args_beat_file(self):
        cfg = config.load(self.cfg_path, part_size=9)
        cfg.save()
        override = config.load(self.cfg_path, part_size=4)
        self.assertEqual(override.part_size, 4)

    def test_data_dir_creates_projects_dir(self):
        cfg = config.load(self.tmp / "data" / "config.json")
        cfg.ensure_dirs()
        self.assertTrue(cfg.projects_dir.is_dir())


if __name__ == "__main__":
    unittest.main()

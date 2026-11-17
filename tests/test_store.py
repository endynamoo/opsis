import json
import tempfile
import unittest
from pathlib import Path

from opsis import store


class SlugTest(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(store.slugify("Faraday's Researches"), "faraday-s-researches")

    def test_accents_and_punctuation(self):
        self.assertEqual(store.slugify("Über: Die Elektrizität!"), "uber-die-elektrizitat")

    def test_empty_falls_back(self):
        self.assertEqual(store.slugify("   "), "untitled")

    def test_long_title_is_capped(self):
        self.assertLessEqual(len(store.slugify("x" * 200)), 48)


class ProjectStoreTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "projects"
        self.root.mkdir()

    def test_create_writes_json(self):
        p = store.create(self.root, "Faraday's Researches", author="Michael Faraday")
        data = json.loads((p.dir / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(data["title"], "Faraday's Researches")
        self.assertEqual(data["author"], "Michael Faraday")
        self.assertEqual(data["parts"], [])
        self.assertEqual(data["chapters"], [])
        self.assertEqual(data["id"], p.dir.name)
        self.assertEqual(data["part_size"], 13)
        self.assertIn("look", data)
        self.assertIn("prompts", data)

    def test_part_size_is_stored(self):
        p = store.create(self.root, "Book", part_size=7)
        self.assertEqual(p.data["part_size"], 7)

    def test_duplicate_slug_refused(self):
        store.create(self.root, "Book")
        with self.assertRaises(FileExistsError):
            store.create(self.root, "Book")

    def test_load_roundtrip(self):
        created = store.create(self.root, "Book")
        loaded = store.load(self.root, created.id)
        self.assertEqual(loaded.title, "Book")

    def test_load_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            store.load(self.root, "nope")

    def test_list_all_ignores_junk(self):
        store.create(self.root, "One")
        store.create(self.root, "Two")
        (self.root / "not-a-project").mkdir()
        (self.root / "not-a-project" / "readme.txt").write_text("x", encoding="utf-8")
        self.assertEqual(len(store.list_all(self.root)), 2)

    def test_list_all_missing_root_is_empty(self):
        self.assertEqual(store.list_all(self.root / "absent"), [])

    def test_save_is_atomic_and_updates(self):
        p = store.create(self.root, "Book")
        p.data["part_size"] = 5
        p.save()
        self.assertEqual(store.load(self.root, p.id).data["part_size"], 5)
        self.assertFalse((p.dir / "project.json.tmp").exists())


if __name__ == "__main__":
    unittest.main()

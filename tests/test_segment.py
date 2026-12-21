import json
import tempfile
import unittest
from pathlib import Path

from opsis import segment, store


def _para(n: int, text: str = "A paragraph of the book.") -> dict:
    return {"n": n, "start": 0, "text": text}


def _chapter(cid: str, numbers: list[int]) -> dict:
    return {"id": cid, "title": cid.upper(), "paragraphs": [_para(n) for n in numbers]}


class GuessHeadingTest(unittest.TestCase):
    def test_chapter_lines_detected(self):
        raw = "\n\n".join(
            ["CHAPTER I", "Body one.", "CHAPTER II", "Body two.",
             "CHAPTER III", "Body three.", "CHAPTER IV", "Body four."])
        self.assertIsNotNone(segment.guess_heading_regex(raw))

    def test_plain_prose_is_one_chapter(self):
        raw = "\n\n".join(f"Paragraph number {i} of plain prose without headings." for i in range(6))
        self.assertIsNone(segment.guess_heading_regex(raw))

    def test_roman_titles_detected(self):
        raw = "\n\n".join(["SERIES I. EXPERIMENTAL RESEARCHES", "Body.", "SERIES II. MORE",
                           "Body.", "SERIES III. MORE STILL", "Body."])
        self.assertIsNotNone(segment.guess_heading_regex(raw))


class SegmentTextTest(unittest.TestCase):
    def test_generic_single_chapter(self):
        chapters = segment.segment_text("One.\n\nTwo.\n\nThree.", auto=False)
        self.assertEqual(len(chapters), 1)
        self.assertEqual(chapters[0]["id"], "text")
        self.assertEqual([p["n"] for p in chapters[0]["paragraphs"]], [1, 2, 3])

    def test_heading_split(self):
        raw = "CHAPTER I\n\nFirst body.\n\nCHAPTER II\n\nSecond body.\n\nCHAPTER III\n\nThird body."
        chapters = segment.segment_text(raw)
        self.assertEqual(len(chapters), 3)
        self.assertEqual(chapters[0]["id"], "ch01")
        self.assertIn("First body.", chapters[0]["paragraphs"][0]["text"])


class PlanPartsTest(unittest.TestCase):
    def test_short_chapter_is_one_part(self):
        parts = segment.plan_parts(_chapter("ch01", list(range(1, 16))), per_part=13)
        self.assertEqual(len(parts), 1)
        self.assertEqual((parts[0]["from"], parts[0]["to"]), (1, 15))

    def test_long_chapter_splits_evenly_under_the_cap(self):
        parts = segment.plan_parts(_chapter("ch01", list(range(1, 140))), per_part=13)
        self.assertEqual(len(parts), 11)  # ceil(139/13)
        for part in parts:
            self.assertLessEqual(part["count"], 13)
        self.assertEqual(parts[0]["from"], 1)
        self.assertEqual(parts[-1]["to"], 139)

    def test_parts_are_contiguous(self):
        parts = segment.plan_parts(_chapter("ch01", list(range(1, 41))), per_part=13)
        for earlier, later in zip(parts, parts[1:]):
            self.assertEqual(earlier["to"] + 1, later["from"])

    def test_parts_cover_every_paragraph(self):
        numbers = list(range(1, 140))
        parts = segment.plan_parts(_chapter("ch01", numbers), per_part=13)
        covered = []
        for part in parts:
            covered.extend(range(part["from"], part["to"] + 1))
        self.assertEqual(covered, numbers)

    def test_part_size_shrinks_parts(self):
        parts = segment.plan_parts(_chapter("ch01", list(range(1, 140))), per_part=5)
        self.assertGreater(len(parts), 11)
        for part in parts:
            self.assertLessEqual(part["count"], 5)

    def test_empty_chapter_has_no_parts(self):
        self.assertEqual(segment.plan_parts({"id": "ch01", "paragraphs": []}), [])


class WriteChaptersTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "projects"
        self.project = store.create(self.root, "Book")

    def test_writes_pipeline_shape_and_parts(self):
        chapters = [_chapter("ch01", list(range(1, 40))), _chapter("ch02", [40, 41])]
        path = segment.write_chapters(self.project, chapters, per_part=13)
        self.assertTrue(path.exists())
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw[0]["id"], "ch01")
        self.assertIn("paragraphs", raw[0])

        reloaded = store.load(self.root, self.project.id)
        self.assertEqual(len(reloaded.data["chapters"]), 2)
        self.assertEqual(reloaded.data["part_size"], 13)
        self.assertEqual(len(reloaded.data["parts"]), 4)  # 3 for ch01 + 1 for ch02

    def test_load_chapters_roundtrip(self):
        chapters = [_chapter("ch01", [1, 2, 3])]
        segment.write_chapters(self.project, chapters)
        self.assertEqual(segment.load_chapters(self.project), chapters)

    def test_load_missing_is_empty(self):
        self.assertEqual(segment.load_chapters(self.project), [])



class CarryWorkspacesTest(unittest.TestCase):
    """A part id is a position; after a re-split a workspace follows its text."""

    OLD = [{"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 13},
           {"id": "ch01-p2", "chapter": "ch01", "from": 14, "to": 26}]

    def test_a_workspace_follows_the_part_with_the_same_paragraphs(self):
        new = [{"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 6},
               {"id": "ch01-p2", "chapter": "ch01", "from": 7, "to": 13},
               {"id": "ch01-p3", "chapter": "ch01", "from": 14, "to": 26}]
        kept, detached = segment.carry_workspaces(self.OLD, new, {"ch01-p2": "C:/w/b"})
        self.assertEqual(kept, {"ch01-p3": "C:/w/b"})
        self.assertEqual(detached, {})

    def test_a_workspace_whose_paragraphs_changed_is_detached_not_repointed(self):
        new = [{"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 26}]
        kept, detached = segment.carry_workspaces(self.OLD, new, {"ch01-p1": "C:/w/a"})
        self.assertEqual(kept, {})
        self.assertEqual(detached, {"ch01-p1": "C:/w/a"})

if __name__ == "__main__":
    unittest.main()

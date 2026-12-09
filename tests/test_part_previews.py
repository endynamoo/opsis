"""A part is a bundle of pages, and the bundle shows the page you would read.

"¶105–117" is eleven numerals; eleven numerals are not recognisable when you are choosing
which part of a book to film. The first paragraph of the part is, so the project payload
carries a preview per part and the UI puts it on the front sheet of a stack.
"""
import unittest

from opsis.server import _part_previews

CHAPTERS = [
    {"id": "ch00", "title": "Front matter", "paragraphs": [
        {"n": 1, "start": 0, "text": "  The Project Gutenberg eBook,\n of Faraday. "},
        {"n": 2, "start": 0, "text": "Licence boilerplate."},
        {"n": 3, "start": 0, "text": "Third paragraph."},
    ]},
    {"id": "ch01", "title": "Body", "paragraphs": [
        {"n": 4, "start": 0, "text": "An experiment on the magnet."},
    ]},
]

PARTS = [
    {"id": "ch00-p1", "chapter": "ch00", "from": 1, "to": 2, "count": 2, "label": "¶1–2"},
    {"id": "ch00-p2", "chapter": "ch00", "from": 3, "to": 3, "count": 1, "label": "¶3"},
    {"id": "ch01-p1", "chapter": "ch01", "from": 4, "to": 4, "count": 1, "label": "¶4"},
    {"id": "ch09-p1", "chapter": "ch09", "from": 99, "to": 99, "count": 1, "label": "¶99"},
]


class PartPreviewTest(unittest.TestCase):
    def test_a_part_shows_the_paragraph_it_starts_with(self):
        previews = _part_previews(CHAPTERS, PARTS)
        self.assertEqual(previews["ch00-p1"], "The Project Gutenberg eBook, of Faraday.")
        self.assertEqual(previews["ch01-p1"], "An experiment on the magnet.")
        self.assertEqual(previews["ch00-p2"], "Third paragraph.")

    def test_whitespace_is_collapsed_so_the_card_does_not_jump(self):
        previews = _part_previews(CHAPTERS, PARTS)
        self.assertNotIn("\n", previews["ch00-p1"])
        self.assertNotIn("  ", previews["ch00-p1"])

    def test_a_part_with_no_readable_paragraph_is_simply_absent(self):
        previews = _part_previews(CHAPTERS, PARTS)
        self.assertNotIn("ch09-p1", previews, "the UI falls back to the paragraph count")

    def test_previews_are_bounded(self):
        long_chapters = [{"id": "ch00", "paragraphs": [
            {"n": 1, "start": 0, "text": "word " * 400}]}]
        previews = _part_previews(long_chapters, [PARTS[0]], limit=80)
        self.assertLessEqual(len(previews["ch00-p1"]), 80)

    def test_gutenberg_italics_are_not_shown_as_markup(self):
        chapters = [{"id": "ch00", "paragraphs": [
            {"n": 1, "start": 0, "text": "268. _Tension._--When a *voltaic* battery"}]}]
        previews = _part_previews(chapters, [PARTS[0]])
        self.assertEqual(previews["ch00-p1"], "268. Tension.--When a voltaic battery")


if __name__ == "__main__":
    unittest.main()

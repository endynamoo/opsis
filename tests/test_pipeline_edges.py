"""Input that used to come out wrong: prose read as headings, lost EPUB chapters,
RTF codes in the text, odd model replies, and subtitle times."""
import tempfile
import unittest
import zipfile
from pathlib import Path

from opsis import ingest, segment
from opsis.pipeline import director, narration, subs


class HeadingGuessTest(unittest.TestCase):
    def test_first_person_lines_are_not_chapter_headings(self):
        raw = ("It was cold.\n\nI know.\n\nShe left.\n\nI said nothing.\n\n"
               "Then night came.\n\nI waited there.\n\nMorning.")
        self.assertIsNone(segment.guess_heading_regex(raw))

    def test_real_roman_headings_are_still_found(self):
        for raw in ("I. Dawn\n\nText a.\n\nII. Noon\n\nText b.\n\nIII. Dusk\n\nText c.",
                    "I The Dawn\n\nText a.\n\nII The Noon\n\nText b.\n\nIII The Dusk\n\nText c."):
            with self.subTest(raw=raw[:12]):
                pattern = segment.guess_heading_regex(raw)
                self.assertIsNotNone(pattern)
                chapters = segment.segment_text(raw, pattern)
                self.assertGreaterEqual(len(chapters), 3)


class EpubHrefTest(unittest.TestCase):
    def test_encoded_and_relative_hrefs_are_found(self):
        path = Path(tempfile.mkdtemp()) / "book.epub"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("META-INF/container.xml",
                             '<container><rootfiles><rootfile full-path="OEBPS/c.opf"/>'
                             '</rootfiles></container>')
            archive.writestr("OEBPS/c.opf",
                             '<package><manifest>'
                             '<item id="a" href="Text/ch%201.xhtml"/>'
                             '<item id="b" href="../OEBPS/Text/two.xhtml"/>'
                             '<item id="c" href="Text/three.xhtml#top"/>'
                             '</manifest><spine><itemref idref="a"/><itemref idref="b"/>'
                             '<itemref idref="c"/></spine></package>')
            archive.writestr("OEBPS/Text/ch 1.xhtml", "<p>Chapter one text.</p>")
            archive.writestr("OEBPS/Text/two.xhtml", "<p>Chapter two text.</p>")
            archive.writestr("OEBPS/Text/three.xhtml", "<p>Chapter three text.</p>")
        text = ingest.extract(path)
        for word in ("one", "two", "three"):
            self.assertIn(f"Chapter {word} text.", text)


class RtfTest(unittest.TestCase):
    def test_tables_and_numeric_arguments_do_not_leak(self):
        path = Path(tempfile.mkdtemp()) / "a.rtf"
        path.write_text(r"{\rtf1\ansi{\fonttbl\f0\fswiss Helvetica;}{\colortbl;\red0\green0\blue0;}"
                        r"{\*\generator Writer 1.0;}\f0\fs24 Hello world\par\li-360 Second line}",
                        encoding="utf-8")
        self.assertEqual(ingest.extract(path), "Hello world\nSecond line")


class DirectorReplyTest(unittest.TestCase):
    def test_null_and_non_string_replies_are_empty_not_crashes(self):
        self.assertEqual(director.parse_beats(None), [])
        self.assertEqual(director.parse_beats('{"beats": 1}'), [])
        self.assertEqual(director.parse_beats('[["a"], null, 3, " b "]'), ["b"])

    def test_a_blank_subject_is_no_subject(self):
        self.assertIsInstance(director.vet(["Hands at the bench.", "A glow."], "   "), list)


class SrtTimeTest(unittest.TestCase):
    def test_times_round_and_carry(self):
        self.assertEqual(subs.ts(1.001), "00:00:01,001")
        self.assertEqual(subs.ts(1.9996), "00:00:02,000")
        self.assertEqual(subs.ts(3599.9999), "01:00:00,000")
        self.assertEqual(subs.ts(-0.5), "00:00:00,000")

    def test_a_zero_length_cue_never_ends_before_it_starts(self):
        out = Path(tempfile.mkdtemp()) / "a.srt"
        subs.write_srt([(5.0, 5.0, "A line."), (5.0, 8.0, "Another line.")], out)
        for block in out.read_text(encoding="utf-8").strip().split("\n\n"):
            start, end = block.splitlines()[1].split(" --> ")
            self.assertLessEqual(start, end)


class NarrationDurationTest(unittest.TestCase):
    def test_each_shot_is_recorded_as_soon_as_it_is_voiced(self):
        import json
        path = Path(tempfile.mkdtemp()) / "shots.json"
        path.write_text(json.dumps([{"i": 1, "dur": 4.0, "beats": ["a"]},
                                    {"i": 2, "dur": 5.0, "beats": ["b"]}]), encoding="utf-8")
        narration.record_duration(path, 2, 7.25)
        shots = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([s["dur"] for s in shots], [4.0, 7.25])
        self.assertEqual(shots[1]["beats"], ["b"])
        self.assertEqual([p.name for p in path.parent.iterdir()], ["shots.json"])


if __name__ == "__main__":
    unittest.main()

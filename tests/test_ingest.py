import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from opsis import ingest, ocr

HAS_OCR = ocr.available()


def _make_pdf(text: str) -> bytes:
    """A minimal one-page PDF with a real text layer, xref offsets computed."""
    content = f"BT /F1 24 Tf 40 120 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<</Type /Catalog /Pages 2 0 R>>",
        b"<</Type /Pages /Kids [3 0 R] /Count 1>>",
        b"<</Type /Page /Parent 2 0 R /MediaBox [0 0 612 200] "
        b"/Resources <</Font <</F1 4 0 R>>>> /Contents 5 0 R>>",
        b"<</Type /Font /Subtype /Type1 /BaseFont /Helvetica>>",
        b"<</Length " + str(len(content)).encode() + b">>stream\n" + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    return bytes(out)


def _make_epub(path: Path) -> None:
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
 <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    opf = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
 <manifest>
  <item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>
  <item id="c2" href="c2.xhtml" media-type="application/xhtml+xml"/>
 </manifest>
 <spine><itemref idref="c2"/><itemref idref="c1"/></spine>
</package>"""
    page = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>{}</p></body></html>'
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        archive.writestr("OEBPS/c1.xhtml", page.format("First chapter about induction."))
        archive.writestr("OEBPS/c2.xhtml", page.format("Second chapter opens the argument."))


GUTENBERG = """The Project Gutenberg eBook, Experimental Researches in Electricity,
Volume 1, by Michael Faraday

This eBook is for the use of anyone anywhere at no cost and with
almost no restrictions whatsoever.

Title: Experimental Researches in Electricity, Volume 1

***START OF THE PROJECT GUTENBERG EBOOK EXPERIMENTAL RESEARCHES IN
ELECTRICITY***

Produced by a volunteer.

1. The power which electricity of tension possesses of causing an opposite
electrical state in its vicinity has been expressed by the general term Induction.

2. It is with this meaning that I purpose using it in the present paper.

End of the Project Gutenberg EBook of Experimental Researches in Electricity

***END OF THE PROJECT GUTENBERG EBOOK EXPERIMENTAL RESEARCHES IN ELECTRICITY***

Section 1. General Terms of Use and Redistributing Project Gutenberg-tm electronic works
"""


class GutenbergTest(unittest.TestCase):
    def test_only_the_book_between_the_markers_is_kept(self):
        text = ingest.strip_gutenberg(GUTENBERG)
        self.assertTrue(text.startswith("Produced by a volunteer."))
        self.assertIn("1. The power which electricity of tension", text)
        self.assertTrue(text.endswith("in the present paper."))
        for boilerplate in ("anyone anywhere", "Title:", "START OF", "END OF",
                            "End of the Project Gutenberg", "Terms of Use"):
            self.assertNotIn(boilerplate, text)

    def test_text_without_markers_is_unchanged(self):
        plain = "CHAPTER I\n\nIt was a dark night. Project Gutenberg is mentioned here."
        self.assertEqual(ingest.strip_gutenberg(plain), plain)

    def test_a_start_marker_without_its_closing_stars_takes_nothing(self):
        broken = "*** START OF THE PROJECT GUTENBERG EBOOK THE BOOK\n\nThe book.\n\n*** END"
        self.assertEqual(ingest.strip_gutenberg(broken), broken)

    def test_the_older_this_marker_and_no_end_marker(self):
        text = ("Header.\n\n*** START OF THIS PROJECT GUTENBERG EBOOK A TALE ***\n\n"
                "It was the best of times.")
        self.assertEqual(ingest.strip_gutenberg(text), "It was the best of times.")


class ExtractTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def _write(self, name: str, data) -> Path:
        path = self.dir / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def test_txt(self):
        path = self._write("a.txt", "First para.\n\nSecond para.\n")
        self.assertEqual(ingest.extract(path), "First para.\n\nSecond para.")

    def test_markdown(self):
        path = self._write("a.md", "# Title\n\nBody text here.\n")
        self.assertIn("Body text here.", ingest.extract(path))

    def test_html(self):
        path = self._write("a.html", "<html><body><article><h1>Induction</h1>"
                                      "<p>A long enough paragraph about electric currents and the "
                                      "power of induction in coils.</p></article></body></html>")
        text = ingest.extract(path)
        self.assertIn("induction", text.lower())

    def test_docx(self):
        import docx

        document = docx.Document()
        document.add_paragraph("Hello from a docx file.")
        document.add_paragraph("Second paragraph.")
        path = self.dir / "a.docx"
        document.save(str(path))
        text = ingest.extract(path)
        self.assertIn("Hello from a docx file.", text)
        self.assertIn("Second paragraph.", text)

    def test_epub_follows_spine_order(self):
        path = self.dir / "a.epub"
        _make_epub(path)
        text = ingest.extract(path)
        self.assertLess(text.index("Second chapter"), text.index("First chapter"))

    def test_rtf(self):
        path = self._write("a.rtf", r"{\rtf1\ansi Induction begins here.\par Second line.}")
        text = ingest.extract(path)
        self.assertIn("Induction begins here.", text)
        self.assertIn("Second line.", text)

    def test_pdf_text_layer(self):
        path = self._write("a.pdf", _make_pdf("Hello Opsis PDF"))
        self.assertIn("Hello Opsis PDF", ingest.extract(path))

    @unittest.skipUnless(HAS_OCR, "no OCR backend")
    def test_pdf_without_text_layer_uses_ocr(self):
        from PIL import Image, ImageDraw, ImageFont

        font = ImageFont.load_default(size=64)
        image = Image.new("RGB", (1000, 260), "white")
        ImageDraw.Draw(image).text((40, 90), "SCANNED OPSIS", fill="black", font=font)
        path = self.dir / "scan.pdf"
        image.save(str(path), "PDF")
        text = ingest.extract(path).upper()
        self.assertIn("OPSIS", "".join(ch for ch in text if ch.isalnum()))

    @unittest.skipUnless(HAS_OCR, "no OCR backend")
    def test_image_goes_through_ocr(self):
        from PIL import Image, ImageDraw, ImageFont

        font = ImageFont.load_default(size=72)
        image = Image.new("RGB", (900, 240), "white")
        ImageDraw.Draw(image).text((30, 80), "IMAGE TEXT", fill="black", font=font)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        path = self._write("a.png", buffer.getvalue())
        text = "".join(ch for ch in ingest.extract(path).upper() if ch.isalnum())
        self.assertIn("IMAGETEXT", text)

    def test_short_text_layer_survives_without_ocr(self):
        """CI has no OCR: a page with a few characters must keep them."""
        path = self._write("title.pdf", _make_pdf("Title Page"))
        with mock.patch.object(ingest.ocr, "available", return_value=False):
            self.assertIn("Title Page", ingest.extract(path))

    def test_scan_without_ocr_says_so(self):
        from PIL import Image

        path = self.dir / "scan.pdf"
        Image.new("RGB", (200, 200), "white").save(str(path), "PDF")
        with mock.patch.object(ingest.ocr, "available", return_value=False):
            with self.assertRaises(ingest.NeedsOcr):
                ingest.extract(path)

    def test_unsupported_suffix(self):
        path = self._write("a.xyz", "whatever")
        with self.assertRaises(ingest.ExtractError):
            ingest.extract(path)

    def test_missing_file(self):
        with self.assertRaises(ingest.ExtractError):
            ingest.extract(self.dir / "nope.txt")


class UrlTest(unittest.TestCase):
    def test_localhost_refused(self):
        with self.assertRaises(ingest.ExtractError):
            ingest.extract_url("http://127.0.0.1:8188/")

    def test_link_local_refused(self):
        with self.assertRaises(ingest.ExtractError):
            ingest.extract_url("http://169.254.169.254/latest/meta-data/")

    def test_bad_scheme_refused(self):
        with self.assertRaises(ingest.ExtractError):
            ingest.extract_url("ftp://example.com/book.txt")

    def test_private_range_refused(self):
        with self.assertRaises(ingest.ExtractError):
            ingest.extract_url("http://192.168.1.10/")


if __name__ == "__main__":
    unittest.main()

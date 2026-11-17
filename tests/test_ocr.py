import io
import unittest

from opsis import ocr

HAS_OCR = ocr.available()


def _png_of(text: str = "OPSIS TEST", size: int = 96) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=size)
    image = Image.new("RGB", (900, 260), "white")
    ImageDraw.Draw(image).text((30, 60), text, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class OcrBasicTest(unittest.TestCase):
    def test_empty_input_is_empty(self):
        self.assertEqual(ocr.recognize_bytes(b""), "")

    def test_backend_name_is_known(self):
        self.assertIn(ocr.backend_name(), ("windows", "none"))

    def test_available_matches_backend(self):
        self.assertEqual(HAS_OCR, ocr.backend_name() == "windows")


@unittest.skipUnless(HAS_OCR, "no OCR backend on this machine")
class WindowsOcrTest(unittest.TestCase):
    def test_reads_rendered_text(self):
        text = ocr.recognize_bytes(_png_of("OPSIS TEST"))
        cleaned = "".join(ch for ch in text.upper() if ch.isalnum())
        self.assertIn("OPSIS", cleaned)

    def test_garbage_bytes_do_not_crash(self):
        with self.assertRaises(ocr.OCRUnavailable):
            ocr.recognize_bytes(b"not an image")


if __name__ == "__main__":
    unittest.main()

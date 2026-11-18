"""Opening web/index.html from disk must say so, not look broken.

Double-clicking the file in a file manager is a reasonable thing to do, and it produces
a page with no API behind it: no book, no timeline, and no clip that can play. A blank or
half-painted cockpit at that point reads as "the app is broken", which cost an afternoon
once already.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


class BootNoteTest(unittest.TestCase):
    def test_a_file_url_is_caught_before_anything_is_fetched(self):
        js = read("app.js")
        guard = js.index('location.protocol === "file:"')
        boot = js.index("wire();", guard)
        self.assertLess(guard, boot, "the guard has to run before the app wires itself up")

    def test_the_note_names_the_address_to_open(self):
        js = read("app.js")
        self.assertIn('const LIVE_URL = "http://127.0.0.1:8792/"', js)
        self.assertIn("source file, not the app", js)

    def test_the_note_has_styles(self):
        self.assertIn(".boot-note{", read("style.css"))

    def test_opening_the_app_is_one_click(self):
        """A shortcut exists so nobody has to guess the port."""
        script = (ROOT / "scripts" / "open_opsis.ps1").read_text(encoding="utf-8")
        self.assertIn("OpsisServer", script)
        self.assertIn("http://127.0.0.1:8792/", script)
        self.assertTrue((ROOT / "scripts" / "install_shortcut.ps1").exists())


if __name__ == "__main__":
    unittest.main()

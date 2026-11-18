import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


class WebAssetsTest(unittest.TestCase):
    def test_required_files_exist(self):
        for name in ("index.html", "app.js", "style.css"):
            self.assertTrue((WEB / name).is_file(), f"missing web/{name}")

    def test_every_local_asset_reference_resolves(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        refs = re.findall(r'(?:src|href)="([^"]+)"', html)
        self.assertTrue(refs, "index.html references nothing")
        for ref in refs:
            if ref.startswith(("http://", "https://", "//", "#")):
                continue
            path = WEB / ref.replace("/web/", "")
            self.assertTrue(path.is_file(), f"index.html points at a missing file: {ref}")

    def test_no_external_network_references(self):
        """The UI must load nothing from the internet: local assets and our API only."""
        html = (WEB / "index.html").read_text(encoding="utf-8")
        for ref in re.findall(r'(?:src|href)="([^"]+)"', html):
            self.assertFalse(ref.startswith(("http://", "https://", "//")),
                             f"index.html loads a remote asset: {ref}")
        js = (WEB / "app.js").read_text(encoding="utf-8")
        for target in re.findall(r"fetch\(\s*[`'\"]([^`'\"]+)", js):
            self.assertTrue(target.startswith("/"), f"app.js fetches off-box: {target}")

    def test_launcher_has_the_part_size_control(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="part-size"', html)
        self.assertIn("Paragraphs per part", html)

    def test_app_js_talks_to_the_api_paths_we_serve(self):
        js = (WEB / "app.js").read_text(encoding="utf-8")
        for route in ("/api/health", "/api/projects"):
            self.assertIn(route, js)

    def test_the_director_panel_and_button_exist(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        js = (WEB / "app.js").read_text(encoding="utf-8")
        for element in ("look-subject", "look-identity", "look-style", "look-save"):
            self.assertIn(f'id="{element}"', html)
        # The rewrite belongs on the Story tab, where the words are.
        self.assertIn("Rewrite every shot", html)
        self.assertIn("director", js)
        self.assertIn("/look", js)

    def test_the_continuity_surface_exists(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        js = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="c-continuity"', html)
        self.assertIn("Check continuity", js)
        self.assertIn("/continuity", js)
        self.assertIn("data-src", js)


if __name__ == "__main__":
    unittest.main()

"""The Takes tab is a view of this app, not a page embedded in it.

It used to be an <iframe> of /review, which meant two headers, two stylesheets and two
scrollbars inside one window - the tab looked like a different application. The review
screen still exists at /review for a wall of the whole part; the tab is now native and
stays on one shot.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


class NativeTakesTest(unittest.TestCase):
    def test_no_iframe_inside_the_cockpit(self):
        html = read("index.html")
        self.assertNotIn("<iframe", html,
                         "a second document inside the cockpit repeats the header and "
                         "the scrollbars; render the view natively instead")

    def test_the_tab_hosts_its_own_rail_and_beat_rows(self):
        html = read("index.html")
        for hook in ("k-rail", "k-beats", "k-summary", "k-status"):
            self.assertIn(f'id="{hook}"', html)

    def test_switching_a_tab_renders_the_takes_view(self):
        js = read("app.js")
        self.assertIn('if (name === "takes") renderTakesTab();', js)
        self.assertIn("function renderTakesTab()", js)

    def test_the_view_stays_on_one_shot(self):
        js = read("app.js")
        body = js[js.index("function renderTakesTab"):]
        body = body[:body.index("async function switchTake")]
        self.assertIn("cockpit.takesShot", body)
        self.assertIn("take-row", body)

    def test_tile_thumbnails_load_a_few_at_a_time(self):
        """Fourteen videos asking at once starve the next API call of connections."""
        js = read("app.js")
        self.assertIn("function loadTakeThumbs", js)
        self.assertIn("queue.splice(0, 3)", js)
        self.assertIn('preload="none"', js)


if __name__ == "__main__":
    unittest.main()

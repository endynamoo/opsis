"""The cockpit window at 568x574: the layout has to fit, and states have to be legible.

These pin the decisions that are cheap to lose in a later edit: the timeline lane
cannot be squeezed away, the details sheet does not open on its own, the type scale
is the scale, and every animation has a still twin.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


class CockpitLayoutTest(unittest.TestCase):
    def test_the_timeline_lane_cannot_be_squeezed_away(self):
        css = read("style.css")
        rule = re.search(r"\.timeline\{([^}]*)\}", css)
        self.assertIsNotNone(rule)
        # It grows into the space it has, but never below a usable height.
        self.assertIn("flex:1 1 auto", rule.group(1))
        self.assertIn("min-height:96px", rule.group(1))
        lane = re.search(r"\.tl-lane\{([^}]*)\}", css)
        self.assertIsNotNone(lane)
        self.assertIn("min-height:52px", lane.group(1))

    def test_the_four_focus_tabs_are_declared_once(self):
        html = read("index.html")
        self.assertEqual(re.findall(r'data-tab="([a-z]+)"', html),
                         ["story", "timeline", "takes", "film"])

    def test_the_details_sheet_does_not_open_on_selection(self):
        js = read("app.js")
        body = re.search(r"function selectBeat\(index\) \{(.*?)\n\}", js, re.S)
        self.assertIsNotNone(body)
        self.assertNotIn("openSheet", body.group(1))
        self.assertIn('id="c-details"', read("index.html"))

    def test_a_beat_without_a_clip_says_so(self):
        self.assertIn('id="c-empty"', read("index.html"))
        self.assertIn("No clip for shot", read("app.js"))

    def test_the_engine_pill_is_always_on_screen(self):
        html = read("index.html")
        js = read("app.js")
        self.assertIn('id="engine-pill"', html)
        self.assertIn('id="engine-sheet"', html)
        self.assertIn("/api/engine", js)

    def test_the_type_scale_is_a_scale(self):
        css = read("style.css")
        for token in ("--fs-1:11.5px", "--fs-2:12.5px", "--fs-3:14px", "--fs-4:18px"):
            self.assertIn(token, css)
        self.assertIn("font:var(--fs-2)/1.45", css)

    def test_every_animation_has_a_still_twin(self):
        css = read("style.css")
        reduced = re.search(r"@media \(prefers-reduced-motion:reduce\)\{(.*?)\n\}",
                            css, re.S)
        self.assertIsNotNone(reduced, "no prefers-reduced-motion block")
        block = reduced.group(1)
        for selector in (".ctab.enter", ".pane", ".engine .dot"):
            self.assertIn(selector, block)

    def test_a_hidden_window_stops_looping(self):
        self.assertIn(".doc-hidden .engine .dot{animation-play-state:paused}",
                      read("style.css"))
        js = read("app.js")
        self.assertIn('addEventListener("visibilitychange"', js)
        self.assertIn("document.hidden", js)


if __name__ == "__main__":
    unittest.main()

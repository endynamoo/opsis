"""The shell: one rail, one topbar, one stage, one now bar.

This is the shape Rhapsode proved and the user asked Opsis to adopt: navigation stays put
in a rail, the stage is the only thing that scrolls, the view toggle lives in the topbar,
and what you are working on - beat, clip, transport - never leaves the screen.

These tests are about placement, because placement is what was wrong: the transport used
to live inside the Timeline tab, the tab strip restyled the whole page, and navigation was
two separate screens.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def html() -> str:
    return (WEB / "index.html").read_text(encoding="utf-8")


def js() -> str:
    return (WEB / "app.js").read_text(encoding="utf-8")


def css() -> str:
    return (WEB / "style.css").read_text(encoding="utf-8")


def inside(text: str, opener: str, closer: str, needle: str) -> bool:
    """True when `needle` sits between the first `opener` and the matching `closer`."""
    start = text.find(opener)
    if start == -1:
        return False
    end = text.find(closer, start)
    if end == -1:
        return False
    return needle in text[start:end]


class ShellTest(unittest.TestCase):
    def test_the_window_is_a_rail_and_a_main(self):
        text = html()
        self.assertIn('class="shell"', text)
        self.assertIn('id="rail"', text)
        self.assertIn('class="main"', text)

    def test_navigation_lives_in_the_rail(self):
        text = html()
        self.assertIn('id="rail-tabs"', text)
        self.assertIn('id="rail-body"', text)
        self.assertTrue(inside(text, 'id="rail"', "</aside>", 'data-rail="films"'))
        self.assertTrue(inside(text, 'id="rail"', "</aside>", 'data-rail="parts"'))

    def test_the_view_toggle_is_in_the_topbar(self):
        text = html()
        self.assertTrue(inside(text, '<header class="topbar">', "</header>", 'id="c-tabs"'))
        self.assertTrue(inside(text, '<header class="topbar">', "</header>", 'id="engine-pill"'))

    def test_the_transport_never_leaves_the_screen(self):
        text = html()
        self.assertTrue(inside(text, '<footer class="nowbar"', "</footer>", 'id="c-transport"'))
        self.assertTrue(inside(text, '<footer class="nowbar"', "</footer>", 'id="c-beat-id"'))
        # the picture itself still belongs to the timeline
        self.assertTrue(inside(text, 'id="tab-timeline"', "</section>", 'id="c-video"'))

    def test_the_stage_is_the_only_scrolling_part(self):
        styles = css()
        self.assertIn("body{overflow:hidden}", styles)
        self.assertRegex(styles, r"\.stagewrap\{[^}]*overflow:auto")
        self.assertRegex(styles, r"\.rail-body\{[^}]*overflow:auto")

    def test_the_rail_is_built_from_the_project(self):
        source = js()
        self.assertIn("function renderRail()", source)
        self.assertIn('rail.tab = "parts"', source)
        self.assertIn("renderRail();", source)
        # a deep link has no film list, so opening a cockpit has to fetch it
        self.assertIn("await loadProjects()", source)


class TheRailCanBePutAwayTest(unittest.TestCase):
    def test_the_rail_never_wears_a_scrollbar(self):
        styles = css()
        body = re.search(r"\.rail-body\{([^}]*)\}", styles)
        self.assertIsNotNone(body)
        self.assertIn("scrollbar-width:none", body.group(1))
        self.assertIn(".rail-body::-webkit-scrollbar{width:0;height:0}", styles)

    def test_the_rail_can_be_hidden_and_comes_back(self):
        text = html()
        self.assertIn('id="rail-toggle"', text)
        self.assertIn('id="rail-show"', text)
        styles = css()
        self.assertIn(".shell.rail-hidden{grid-template-columns:0 minmax(0,1fr)}", styles)
        # main must stay in the second column, or it slides into the empty first one
        self.assertIn(".rail{grid-column:1}", styles)
        self.assertIn(".main{grid-column:2}", styles)

    def test_the_choice_is_remembered_and_has_a_key(self):
        source = js()
        self.assertIn('localStorage.setItem("opsis.rail"', source)
        self.assertIn('event.key !== "["', source)


class OneChapterAtATimeTest(unittest.TestCase):
    """191 bundles at once was a wall you scrolled; six titles and one chapter is a shelf."""

    def test_the_rail_expands_only_the_open_chapter(self):
        source = js()
        body = source[source.index("function renderRail()"):source.index("function partCard(")]
        self.assertIn("rail.chapter", body)
        self.assertIn('data-chapter="', body)
        self.assertIn("if (!open) return;", body)

    def test_the_stage_shows_a_chapter_strip(self):
        source = js()
        self.assertIn("chapter-strip", source)
        self.assertIn("chapter-tab", source)

    def test_opening_a_part_selects_its_chapter_everywhere(self):
        source = js()
        self.assertIn("rail.chapter = opened.chapter", source)

    def test_a_grid_item_may_not_be_widened_by_a_nowrap_strip(self):
        styles = css()
        self.assertIn(".stagewrap main>*{min-width:0}", styles)


class OneHomeForTakesTest(unittest.TestCase):
    """A decision with two homes has one of them out of date."""

    def test_the_beat_sheet_links_to_the_takes_tab_instead_of_repeating_it(self):
        source = js()
        self.assertIn("function takesLine(entry)", source)
        self.assertIn("open takes", source)
        self.assertNotIn('<div class="takes">', source)
        self.assertNotIn("function renderTakes(entry)", source)
        self.assertNotIn("async function pickTake(", source)

    def test_the_link_opens_the_tab_on_the_right_shot(self):
        source = js()
        self.assertIn("cockpit.takesShot = entry.shot.i", source)
        self.assertIn('showTab("takes")', source)


if __name__ == "__main__":
    unittest.main()

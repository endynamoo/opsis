"""The board is the app's simple mode: chapters, a window of parts, three steps per part.

These pin the shape rather than the pixels, because the shape is what was decided: a board
of tiles you recognise, state read from the same timeline the cockpit uses, and the cockpit
still reachable behind a door instead of deleted.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def html() -> str:
    return (WEB / "index.html").read_text(encoding="utf-8")


def board() -> str:
    return (WEB / "board.js").read_text(encoding="utf-8")


def app() -> str:
    return (WEB / "app.js").read_text(encoding="utf-8")


class BoardMarkupTest(unittest.TestCase):
    def test_the_board_is_a_view_of_its_own(self):
        text = html()
        self.assertIn('id="board"', text)
        for hook in ("board-strip", "board-window", "board-grid", "board-count", "board-fix"):
            self.assertIn(f'id="{hook}"', text)

    def test_the_part_sheet_has_three_steps(self):
        text = html()
        for step in ("part-words", "part-pictures", "part-film"):
            self.assertIn(f'id="{step}"', text)
        self.assertIn('id="part-primary"', text)

    def test_the_board_script_loads_before_the_app(self):
        text = html()
        self.assertLess(text.index("/web/board.js"), text.index("/web/app.js"))


class BoardBehaviourTest(unittest.TestCase):
    def test_a_tile_is_a_page_you_can_recognise(self):
        source = board()
        self.assertIn("previews[part.id]", source, "the preview line is what makes a tile recognisable")
        self.assertIn('class="p-tile', source)
        self.assertIn("filmed}/${total} shots", source)

    def test_state_comes_from_the_timeline_not_a_second_count(self):
        source = board()
        self.assertIn("/progress", source)
        self.assertNotIn("localStorage", source)

    def test_one_primary_button_per_sheet(self):
        source = board()
        self.assertEqual(source.count('id="part-primary"'), 0, "created in markup, not in JS")
        self.assertIn("primary.textContent", source)

    def test_the_cockpit_survives_behind_the_fix_door(self):
        source = board()
        self.assertIn("fix something", html())
        self.assertIn("/c/${part.id}/timeline", source)

    def test_escape_goes_back_and_enter_acts(self):
        source = board()
        self.assertIn('event.key === "Escape"', source)
        self.assertIn('event.key === "Enter"', source)


class BoardRouteTest(unittest.TestCase):
    def test_the_board_has_its_own_route(self):
        source = app()
        self.assertIn(r"/^\/b\/([^/]+)$/", source)
        self.assertIn("show(\"#board\")", source)

    def test_the_board_hides_the_cockpit_chrome(self):
        source = app()
        self.assertIn('const boardView = view === "#board"', source)
        self.assertIn('$("#nowbar").hidden = !cockpitView', source)


if __name__ == "__main__":
    unittest.main()

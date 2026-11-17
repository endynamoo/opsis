import pathlib
import py_compile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class EntryPointTest(unittest.TestCase):
    def test_launch_ps1_is_ascii(self):
        data = (ROOT / "launch.ps1").read_bytes()
        offending = [b for b in data if b > 127]
        self.assertEqual(offending, [], "launch.ps1 must stay ASCII (PowerShell 5.1)")

    def test_app_guards_stdio_before_third_party_imports(self):
        text = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("_guard_stdio()", text)
        guard_at = text.index("_guard_stdio()")
        for library in ("import uvicorn", "import webview"):
            self.assertGreater(text.index(library), guard_at,
                               f"{library} is imported before the stdio guard")

    def test_app_compiles(self):
        py_compile.compile(str(ROOT / "app.py"), doraise=True)

    def test_app_serves_inside_the_loopback_range(self):
        text = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("127.0.0.1", text)
        self.assertNotIn("0.0.0.0", text)


if __name__ == "__main__":
    unittest.main()

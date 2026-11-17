import pathlib
import tempfile
import unittest

from opsis import proc


class ProcTest(unittest.TestCase):
    def test_run_captures_output(self):
        r = proc.run(["cmd", "/c", "echo hello"])
        self.assertEqual(r.returncode, 0)
        self.assertIn("hello", r.stdout.lower())

    def test_run_appends_to_log(self):
        log = pathlib.Path(tempfile.mkdtemp()) / "job" / "run.log"
        proc.run(["cmd", "/c", "echo first"], log_path=log)
        proc.run(["cmd", "/c", "echo second"], log_path=log)
        text = log.read_text(encoding="utf-8")
        self.assertIn("first", text)
        self.assertIn("second", text)
        self.assertIn("===", text)

    def test_failure_raises_with_command(self):
        with self.assertRaises(RuntimeError) as ctx:
            proc.run(["cmd", "/c", "exit 7"])
        self.assertIn("7", str(ctx.exception))

    def test_check_false_returns_code(self):
        r = proc.run(["cmd", "/c", "exit 3"], check=False)
        self.assertEqual(r.returncode, 3)

    def test_which_finds_python(self):
        self.assertIsNotNone(proc.which("python"))

    def test_which_missing_is_none(self):
        self.assertIsNone(proc.which("definitely-not-a-real-exe-xyz"))


if __name__ == "__main__":
    unittest.main()

import importlib.util
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "ci_failures", Path(__file__).resolve().parents[1] / "tools" / "ci_failures.py")
ci_failures = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ci_failures)

LOG = """test_a (tests.x.T.test_a) ... ok
======================================================================
FAIL: test_b (tests.x.T.test_b)
----------------------------------------------------------------------
Traceback (most recent call last):
AssertionError: 1 != 2

======================================================================
ERROR: test_c (tests.x.T.test_c)
----------------------------------------------------------------------
OSError: 50% gone

----------------------------------------------------------------------
Ran 3 tests in 0.1s
"""


class CiFailuresTest(unittest.TestCase):
    def test_each_failure_is_named_with_its_traceback(self):
        found = ci_failures.failures(LOG)
        self.assertEqual([(k, t) for k, t, _ in found],
                         [("FAIL", "tests.x.T.test_b"), ("ERROR", "tests.x.T.test_c")])
        self.assertIn("1 != 2", found[0][2])

    def test_annotation_text_is_escaped(self):
        self.assertEqual(ci_failures.escape("50%\nx"), "50%25%0Ax")


if __name__ == "__main__":
    unittest.main()

"""Unit: scripts/annotate-test-failures.py turns unittest failures into GitHub annotations,
so a failing job can be read without access to its log."""

import importlib.util
import unittest

from tests.support.gitenv import REPO_ROOT

_spec = importlib.util.spec_from_file_location("annotate", REPO_ROOT / "scripts" / "annotate-test-failures.py")
annotate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(annotate)

OUTPUT = """test_a (tests.x.A.test_a) ... ok
test_b (tests.x.A.test_b) ... FAIL

======================================================================
FAIL: test_b (tests.x.A.test_b)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "t.py", line 3, in test_b
AssertionError: 100% wrong

======================================================================
ERROR: test_c (tests.x.A.test_c)
----------------------------------------------------------------------
OSError: boom

----------------------------------------------------------------------
Ran 3 tests in 0.1s

FAILED (failures=1, errors=1)
"""


class Annotate(unittest.TestCase):
    def test_one_error_annotation_per_failure(self):
        self.assertEqual(annotate.annotations(OUTPUT), [
            "::error title=FAIL test_b (tests.x.A.test_b)::Traceback (most recent call last):%0A"
            '  File "t.py", line 3, in test_b%0AAssertionError: 100%25 wrong',
            "::error title=ERROR test_c (tests.x.A.test_c)::OSError: boom",
        ])

    def test_nothing_for_a_clean_run(self):
        self.assertEqual(annotate.annotations("Ran 3 tests in 0.1s\n\nOK\n"), [])

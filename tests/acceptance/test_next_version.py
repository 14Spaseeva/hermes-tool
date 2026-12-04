"""Acceptance: `next-version <component>` on the base fixture (spec rules 1-9).

Expected values are worked out by hand from make-fixture.sh; this file is their single source
of truth (AGENTS.md).
"""

import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, run_cli


class NextVersionOnBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.repo = build_fixture("base", Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_core_major_from_breaking_footer(self):
        # Since core/v1.4.0: two fixes, one non-conventional commit, and a refactor whose
        # only breaking signal is the BREAKING CHANGE footer.
        result = run_cli(self.repo, "next-version", "core")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "2.0.0\n")

    def test_core_warns_about_non_conventional_commit_on_stderr(self):
        result = run_cli(self.repo, "next-version", "core")
        self.assertIn("ac1e42b", result.stderr)
        self.assertIn("Update stuff", result.stderr)
        self.assertNotIn("Update stuff", result.stdout)

    def test_cli_major_counts_commits_by_path_not_scope(self):
        # "feat(core): add --dry-run flag" only touches cli; "feat(cli)!" is breaking.
        result = run_cli(self.repo, "next-version", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "3.0.0\n")
        self.assertEqual(result.stderr, "", "cli has no non-conventional commits to warn about")

    def test_web_needs_no_release_for_docs_and_chore(self):
        result = run_cli(self.repo, "next-version", "web")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "none\n")

    def test_agent_without_tags_starts_at_zero(self):
        result = run_cli(self.repo, "next-version", "agent")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "0.1.0\n")

    def test_unknown_component_is_a_usage_error(self):
        result = run_cli(self.repo, "next-version", "nope")
        self.assertEqual(result.code, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("nope", result.stderr)
        for known in ("agent", "cli", "core", "web"):
            self.assertIn(known, result.stderr)

    def test_missing_component_argument_is_a_usage_error(self):
        result = run_cli(self.repo, "next-version")
        self.assertEqual(result.code, 2)
        self.assertEqual(result.stdout, "")


class NextVersionOutsideARepository(unittest.TestCase):
    def test_not_a_git_repository_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_cli(Path(tmp), "next-version", "core")
        self.assertEqual(result.code, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("not a git repository", result.stderr)


if __name__ == "__main__":
    unittest.main()

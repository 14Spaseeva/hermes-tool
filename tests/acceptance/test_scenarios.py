"""Acceptance: `next-version` on the hotfix and prerelease scenarios of make-fixture.sh."""

import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, run_cli


class _Scenario(unittest.TestCase):
    scenario = ""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.repo = build_fixture(cls.scenario, Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def next_version(self, component):
        return run_cli(self.repo, "next-version", component)


class Hotfix(_Scenario):
    """HEAD is on release/core-1.x, branched at core/v1.4.0; core/v2.0.0 is only on main."""

    scenario = "hotfix"

    def test_core_patches_the_1x_line_ignoring_unreachable_2_0_0(self):
        result = self.next_version("core")
        self.assertEqual((result.code, result.stdout), (0, "1.4.1\n"), result.stderr)

    def test_cli_has_nothing_on_this_branch(self):
        result = self.next_version("cli")
        self.assertEqual((result.code, result.stdout), (0, "none\n"), result.stderr)

    def test_agent_does_not_exist_at_head(self):
        # components/agent was added on main after the branch point (Git pitfall 7).
        result = self.next_version("agent")
        self.assertEqual(result.code, 2)
        self.assertIn("unknown component 'agent'", result.stderr)
        self.assertIn("core", result.stderr)


class Prerelease(_Scenario):
    """core/v2.0.0-rc.1 .. rc.10 on main, then one more fix."""

    scenario = "prerelease"

    def test_core_finalises_the_release_candidate(self):
        # rc.10 is the current version (not rc.9, not lexically-largest rc.9), and a fix on
        # top of it finalises 2.0.0 (ADR 0006).
        result = self.next_version("core")
        self.assertEqual((result.code, result.stdout), (0, "2.0.0\n"), result.stderr)
        self.assertEqual(result.stderr, "")

    def test_cli_is_unaffected_by_core_prereleases(self):
        result = self.next_version("cli")
        self.assertEqual((result.code, result.stdout), (0, "3.0.0\n"), result.stderr)

    def test_agent_shares_a_commit_with_core_rc1_but_has_no_tag(self):
        result = self.next_version("agent")
        self.assertEqual((result.code, result.stdout), (0, "0.1.0\n"), result.stderr)


if __name__ == "__main__":
    unittest.main()

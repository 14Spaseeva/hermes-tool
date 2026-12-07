"""Acceptance: `changelog <component>` (spec rule 10, layout from ADR 0004)."""

import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, git, run_cli


class _Fixture(unittest.TestCase):
    scenario = "base"

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.repo = build_fixture(cls.scenario, Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def changelog(self, component):
        return run_cli(self.repo, "changelog", component)


class ChangelogOnBase(_Fixture):
    def test_core(self):
        result = self.changelog("core")
        self.assertEqual(result.code, 0, result.stderr)
        # The breaking refactor is listed (footer only); "Update stuff" is not; no Features
        # section because core has no features since v1.4.0; newest first.
        self.assertEqual(result.stdout, (
            "## core 2.0.0\n"
            "\n"
            "### Breaking changes\n"
            "- drop legacy config loader (60d871e)\n"
            "\n"
            "### Fixes\n"
            "- normalize path separators (60cf586)\n"
            "- retry on HTTP 503 (64d8d3b)\n"
        ))

    def test_core_warning_stays_on_stderr(self):
        result = self.changelog("core")
        self.assertIn("ac1e42b", result.stderr)
        self.assertNotIn("Update stuff", result.stdout)

    def test_cli_breaking_feat_is_listed_once(self):
        result = self.changelog("cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, (
            "## cli 3.0.0\n"
            "\n"
            "### Breaking changes\n"
            "- rename --out to --output (33b29f0)\n"
            "\n"
            "### Features\n"
            "- add --dry-run flag (36a73fa)\n"
            "\n"
            "### Fixes\n"
            "- normalize path separators (60cf586)\n"
        ))
        self.assertEqual(result.stderr, "")

    def test_agent_from_zero(self):
        result = self.changelog("agent")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, (
            "## agent 0.1.0\n"
            "\n"
            "### Features\n"
            "- initial agent skeleton (53e9dc3)\n"
        ))

    def test_web_has_nothing_to_release(self):
        result = self.changelog("web")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "", "stdout must stay empty so scripts can test for it")
        self.assertIn("no release needed for web", result.stderr)

    def test_unknown_component(self):
        result = self.changelog("nope")
        self.assertEqual((result.code, result.stdout), (2, ""))


class ChangelogOnHotfix(_Fixture):
    scenario = "hotfix"

    def test_core_patch_on_the_maintenance_branch(self):
        head = git(self.repo, "rev-parse", "--short", "HEAD")
        result = self.changelog("core")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, (
            "## core 1.4.1\n"
            "\n"
            "### Fixes\n"
            f"- patch CVE in YAML parser ({head})\n"
        ))


class ChangelogOnPrerelease(_Fixture):
    scenario = "prerelease"

    def test_core_lists_every_commit_since_the_last_final_release(self):  # ADR 0008
        head = git(self.repo, "rev-parse", "--short", "HEAD")
        # The fixture tags each stabilisation round as the next candidate.
        rounds = {i: git(self.repo, "rev-parse", "--short", f"core/v2.0.0-rc.{i}^{{commit}}")
                  for i in range(2, 11)}
        result = self.changelog("core")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, (
            "## core 2.0.0\n"
            "\n"
            "### Breaking changes\n"
            "- drop legacy config loader (60d871e)\n"
            "\n"
            "### Fixes\n"
            f"- final polish before 2.0.0 ({head})\n"
            + "".join(f"- stabilisation round {i} ({rounds[i]})\n" for i in range(10, 1, -1))
            + "- normalize path separators (60cf586)\n"
            "- retry on HTTP 503 (64d8d3b)\n"
        ))

    def test_core_warns_about_skipped_commits_in_the_listed_range(self):  # ADR 0008
        result = self.changelog("core")
        self.assertIn("ac1e42b", result.stderr)
        self.assertNotIn("Update stuff", result.stdout)


if __name__ == "__main__":
    unittest.main()

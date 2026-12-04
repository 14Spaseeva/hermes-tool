"""The fixture scenarios are what every acceptance test stands on: check they are what we think."""

import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, git


class FixtureScenarios(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_base_is_deterministic(self):
        repo = build_fixture("base", self.tmp)
        # Acceptance tests assert short hashes literally; this only holds if the fixture
        # ignores the machine's git config and clock.
        self.assertEqual(git(repo, "rev-parse", "--short", "HEAD"), "53e9dc3")
        self.assertEqual(git(repo, "log", "-1", "--format=%s"), "feat(agent): initial agent skeleton")
        tags = git(repo, "tag", "--list").splitlines()
        self.assertEqual(len(tags), 10)
        self.assertIn("core/v1.4.0", tags)

    def test_base_tags_are_annotated(self):
        repo = build_fixture("base", self.tmp)
        self.assertEqual(git(repo, "cat-file", "-t", "core/v1.4.0"), "tag")

    def test_hotfix_head_is_on_the_maintenance_branch(self):
        repo = build_fixture("hotfix", self.tmp)
        self.assertEqual(git(repo, "branch", "--show-current"), "release/core-1.x")
        self.assertEqual(git(repo, "log", "-1", "--format=%s"), "fix(core): patch CVE in YAML parser")
        self.assertEqual(git(repo, "tag", "--list", "core/v2.0.0"), "core/v2.0.0")
        # The 2.0.0 tag exists but is not reachable from HEAD: the point of the scenario.
        self.assertEqual(git(repo, "tag", "--merged", "HEAD", "--list", "core/v2*"), "")

    def test_prerelease_has_ten_release_candidates(self):
        repo = build_fixture("prerelease", self.tmp)
        rcs = git(repo, "tag", "--list", "core/v2.0.0-rc.*").splitlines()
        self.assertEqual(len(rcs), 10)
        self.assertEqual(git(repo, "log", "-1", "--format=%s"), "fix(core): final polish before 2.0.0")

    def test_copies_are_independent(self):
        first = build_fixture("base", self.tmp / "a")
        second = build_fixture("base", self.tmp / "b")
        git(first, "tag", "-a", "core/v9.9.9", "-m", "only in the first copy")
        self.assertEqual(git(second, "tag", "--list", "core/v9.9.9"), "")


if __name__ == "__main__":
    unittest.main()

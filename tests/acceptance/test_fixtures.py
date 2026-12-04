"""The fixture scenarios are what every acceptance test stands on: check they are what we think."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.support.gitenv import build_fixture, git, isolated_env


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


class HarnessIsolation(unittest.TestCase):
    """Pitfall 12: the developer's git config must not reach any git process in the tests."""

    def test_hostile_global_config_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            config = "[core]\n\tabbrev = 12\n[tag]\n\tgpgSign = true\n"
            # All three places a developer's global config can live: $GIT_CONFIG_GLOBAL,
            # ~/.gitconfig and $XDG_CONFIG_HOME/git/config (default ~/.config/git/config).
            hostile = tmp / "hostile.gitconfig"
            hostile.write_text(config)
            (tmp / ".gitconfig").write_text(config)
            (tmp / ".config" / "git").mkdir(parents=True)
            (tmp / ".config" / "git" / "config").write_text(config)
            repo = build_fixture("base", tmp)
            with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(hostile), "HOME": str(tmp),
                                          "XDG_CONFIG_HOME": str(tmp / ".config")}):
                origins = subprocess.run(
                    ["git", "-C", str(repo), "config", "--list", "--show-origin"],
                    env=isolated_env(), capture_output=True, text=True, check=True,
                ).stdout.splitlines()
                short = git(repo, "rev-parse", "--short", "HEAD")
                # GIT_CONFIG_GLOBAL already replaces ~/.gitconfig; HOME isolation is what keeps
                # the global ignore file out, which would make `git add -A` in tests skip files.
                (tmp / ".config" / "git" / "ignore").write_text("*.txt\n")
                ignored = subprocess.run(
                    ["git", "-C", str(repo), "check-ignore", "-q", "components/core/new.txt"],
                    env=isolated_env(),
                ).returncode
        self.assertEqual(ignored, 1, "the developer's global ignore file leaked in")
        sources = {line.split("\t", 1)[0] for line in origins}
        self.assertLessEqual(sources, {"command line:", "file:.git/config"}, origins)
        self.assertEqual(len(short), 7, "core.abbrev from the hostile config leaked in")


if __name__ == "__main__":
    unittest.main()

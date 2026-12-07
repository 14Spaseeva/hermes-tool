"""Acceptance: `status [--json]`, every component's current and next version (S6, ADR 0009).

Expected values are worked out by hand from make-fixture.sh; this file is their single source
of truth (AGENTS.md). `commits` counts the Conventional Commits that decide the next version.
"""

import json
import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import RepoBuilder, build_fixture, git, isolated_env, run_cli


class _Fixture(unittest.TestCase):
    scenario = "base"

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.repo = build_fixture(cls.scenario, Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def status_json(self) -> dict:
        result = run_cli(self.repo, "status", "--json")
        self.assertEqual(result.code, 0, result.stderr)
        return json.loads(result.stdout)

    def components(self) -> dict[str, dict]:
        return {c["component"]: c for c in self.status_json()["components"]}


class StatusOnBase(_Fixture):
    def test_table_lists_every_component_sorted_with_current_and_next(self):
        result = run_cli(self.repo, "status")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            "component  current  next\n"
            "agent      -        0.1.0\n"
            "cli        2.0.1    3.0.0\n"
            "core       1.4.0    2.0.0\n"
            "web        1.1.0    none\n",
        )

    def test_table_warns_about_non_conventional_commits_on_stderr(self):
        result = run_cli(self.repo, "status")
        self.assertIn("ac1e42b", result.stderr)
        self.assertIn("Update stuff", result.stderr)

    def test_json_head_is_the_short_hash_of_head(self):
        self.assertEqual(self.status_json()["head"], git(self.repo, "rev-parse", "--short", "HEAD"))

    def test_json_components(self):
        self.assertEqual(
            self.components(),
            {
                "agent": {"component": "agent", "current": None, "next": "0.1.0", "commits": 1, "skipped": []},
                "cli": {"component": "cli", "current": "2.0.1", "next": "3.0.0", "commits": 3, "skipped": []},
                "core": {
                    "component": "core",
                    "current": "1.4.0",
                    "next": "2.0.0",
                    "commits": 3,
                    "skipped": [{"hash": "ac1e42b", "subject": "Update stuff"}],
                },
                "web": {"component": "web", "current": "1.1.0", "next": None, "commits": 2, "skipped": []},
            },
        )

    def test_json_components_are_sorted_by_name(self):
        names = [c["component"] for c in self.status_json()["components"]]
        self.assertEqual(names, ["agent", "cli", "core", "web"])

    def test_json_reports_a_clean_tree(self):
        self.assertEqual(self.status_json()["dirty"], [])


class StatusOnHotfix(_Fixture):
    scenario = "hotfix"

    def test_only_tags_reachable_from_the_maintenance_branch_count(self):
        # core/v2.0.0 sits on main; HEAD is on release/core-1.x. agent doesn't exist there.
        found = self.components()
        self.assertEqual(sorted(found), ["cli", "core", "web"])
        self.assertEqual((found["core"]["current"], found["core"]["next"]), ("1.4.0", "1.4.1"))
        self.assertEqual(found["core"]["commits"], 1)
        self.assertEqual((found["cli"]["next"], found["cli"]["commits"]), (None, 0))


class StatusOnPrerelease(_Fixture):
    scenario = "prerelease"

    def test_current_is_the_highest_prerelease_and_next_finalises_it(self):
        core = self.components()["core"]
        self.assertEqual((core["current"], core["next"]), ("2.0.0-rc.10", "2.0.0"))
        self.assertEqual(core["commits"], 1)


class StatusIdentity(_Fixture):
    """A UI disables Release up front when `release --apply` would fail (pitfall 12)."""

    _n = int(isolated_env()["GIT_CONFIG_COUNT"])
    NO_IDENTITY = {
        "GIT_AUTHOR_NAME": None, "GIT_AUTHOR_EMAIL": None,
        "GIT_COMMITTER_NAME": None, "GIT_COMMITTER_EMAIL": None,
        "EMAIL": None,
        "GIT_CONFIG_COUNT": str(_n + 1),
        f"GIT_CONFIG_KEY_{_n}": "user.useConfigOnly",
        f"GIT_CONFIG_VALUE_{_n}": "true",
    }

    def test_identity_is_true_when_git_can_tag(self):
        self.assertIs(self.status_json()["identity"], True)

    def test_identity_is_false_without_one_and_status_still_succeeds(self):
        result = run_cli(self.repo, "status", "--json", env=self.NO_IDENTITY)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIs(json.loads(result.stdout)["identity"], False)


class StatusReadsOnly(_Fixture):
    def test_status_creates_no_tags_and_changes_nothing(self):  # ADR 0009
        refs = git(self.repo, "for-each-ref")
        run_cli(self.repo, "status")
        run_cli(self.repo, "status", "--json")
        self.assertEqual(git(self.repo, "for-each-ref"), refs)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")


class StatusEdgeCases(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = RepoBuilder(Path(self._tmp.name) / "repo")

    def tearDown(self):
        self._tmp.cleanup()

    def test_no_components_prints_only_the_header(self):
        self.repo.commit("chore: init", "README.md")
        result = run_cli(self.repo.path, "status")
        self.assertEqual((result.code, result.stdout), (0, "component  current  next\n"))
        result = run_cli(self.repo.path, "status", "--json")
        self.assertEqual(json.loads(result.stdout)["components"], [])

    def test_lightweight_and_non_semver_tags_are_not_a_release(self):  # pitfalls 1 and 3
        self.repo.commit("feat: start", "components/a/x.txt")
        self.repo.tag("a/v1.0.0", annotated=False)
        self.repo.tag("a/vnext")
        found = json.loads(run_cli(self.repo.path, "status", "--json").stdout)["components"]
        self.assertEqual((found[0]["current"], found[0]["next"]), (None, "0.1.0"))

    def test_a_non_conventional_commit_in_several_components_is_warned_about_once(self):
        # Domain rule 2: one commit can belong to several components.
        shared = self.repo.commit("Update both", "components/a/x.txt", "components/b/x.txt")
        result = run_cli(self.repo.path, "status")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stderr.count(shared), 1, result.stderr)


class StatusDirtyTree(unittest.TestCase):
    def test_dirty_tracked_files_are_listed_and_status_still_succeeds(self):
        # status only reads; the dirty tree is reported so a UI can disable Release (ADR 0003).
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_fixture("base", Path(tmp))
            (repo / "README.md").write_text("changed\n", encoding="utf-8")
            (repo / "untracked.txt").write_text("new\n", encoding="utf-8")
            result = run_cli(repo, "status", "--json")
            self.assertEqual(result.code, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["dirty"], ["README.md"])


if __name__ == "__main__":
    unittest.main()

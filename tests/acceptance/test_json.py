"""Acceptance: `--json` on `next-version`, `changelog` and `release` (S6, ADR 0009).

`--json` changes stdout only: warnings and errors stay on stderr, exit codes stay the same,
and stdout is empty on an error. Expected values are worked out by hand from make-fixture.sh.
"""

import json
import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, git, isolated_env, run_cli


class _Base(unittest.TestCase):
    scenario = "base"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = build_fixture(self.scenario, Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def json_of(self, *args: str) -> dict:
        result = run_cli(self.repo, *args, "--json")
        self.assertEqual(result.code, 0, result.stderr)
        return json.loads(result.stdout)


class NextVersionJson(_Base):
    def test_core(self):
        self.assertEqual(
            self.json_of("next-version", "core"),
            {
                "component": "core",
                "current": "1.4.0",
                "next": "2.0.0",
                "commits": 3,
                "skipped": [{"hash": "ac1e42b", "subject": "Update stuff"}],
            },
        )

    def test_never_released_and_nothing_to_release_are_null(self):
        agent = self.json_of("next-version", "agent")
        self.assertEqual((agent["current"], agent["next"]), (None, "0.1.0"))
        web = self.json_of("next-version", "web")
        self.assertEqual((web["current"], web["next"]), ("1.1.0", None))

    def test_same_object_as_the_status_entry(self):
        status = self.json_of("status")["components"]
        for entry in status:
            self.assertEqual(self.json_of("next-version", entry["component"]), entry)

    def test_warnings_stay_on_stderr_and_stdout_is_only_json(self):
        result = run_cli(self.repo, "next-version", "core", "--json")
        self.assertIn("warning: ignoring non-conventional commit ac1e42b", result.stderr)
        self.assertNotIn("warning", result.stdout)
        self.assertEqual(json.loads(result.stdout)["next"], "2.0.0")


class ChangelogJson(_Base):
    def test_markdown_is_the_text_changelog(self):
        text = run_cli(self.repo, "changelog", "cli").stdout
        self.assertEqual(
            self.json_of("changelog", "cli"),
            {"component": "cli", "next": "3.0.0", "markdown": text},
        )

    def test_nothing_to_release_is_null_and_the_note_stays_on_stderr(self):
        result = run_cli(self.repo, "changelog", "web", "--json")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout), {"component": "web", "next": None, "markdown": None}
        )
        self.assertIn("no release needed for web", result.stderr)


class ReleaseJson(_Base):
    def test_dry_run_then_apply_then_already_released(self):
        head = git(self.repo, "rev-parse", "--short", "HEAD")
        expected = {"component": "core", "tag": "core/v2.0.0", "head": head}
        self.assertEqual(
            self.json_of("release", "core"), {**expected, "outcome": "would_create"}
        )
        self.assertEqual(git(self.repo, "tag", "-l", "core/v2.0.0"), "")
        self.assertEqual(
            self.json_of("release", "core", "--apply"), {**expected, "outcome": "created"}
        )
        self.assertEqual(git(self.repo, "tag", "-l", "core/v2.0.0"), "core/v2.0.0")
        self.assertEqual(
            self.json_of("release", "core", "--apply"),
            {**expected, "outcome": "already_released"},
        )

    def test_nothing_to_release_has_no_tag(self):
        head = git(self.repo, "rev-parse", "--short", "HEAD")
        self.assertEqual(
            self.json_of("release", "web"),
            {"component": "web", "tag": None, "head": head, "outcome": "nothing_to_release"},
        )

    def test_a_refusal_keeps_its_exit_code_and_leaves_stdout_empty(self):
        (self.repo / "README.md").write_text("changed\n", encoding="utf-8")
        result = run_cli(self.repo, "release", "core", "--json")
        self.assertEqual((result.code, result.stdout), (1, ""))
        self.assertIn("uncommitted changes", result.stderr)


class JsonOnHotfix(_Base):
    scenario = "hotfix"

    def test_only_the_maintenance_line_counts(self):
        # core/v2.0.0 sits on main, not reachable from release/core-1.x.
        core = self.json_of("next-version", "core")
        self.assertEqual((core["current"], core["next"], core["commits"]), ("1.4.0", "1.4.1", 1))
        self.assertEqual(
            self.json_of("changelog", "core"),
            {"component": "core", "next": "1.4.1", "markdown": run_cli(self.repo, "changelog", "core").stdout},
        )
        self.assertEqual(self.json_of("release", "core")["tag"], "core/v1.4.1")

    def test_version_tag_on_another_branch_exits_1_with_empty_stdout(self):
        (self.repo / "components" / "core" / "src" / "yaml.txt").write_text("v2 parser\n")
        git(self.repo, "commit", "-q", "-am", "feat(core)!: new parser")
        result = run_cli(self.repo, "release", "core", "--apply", "--json")
        self.assertEqual((result.code, result.stdout), (1, ""))
        self.assertIn("core/v2.0.0 already exists", result.stderr)


class JsonOnPrerelease(_Base):
    scenario = "prerelease"

    def test_current_is_the_prerelease_and_the_changelog_is_the_wide_range(self):  # ADR 0008
        core = self.json_of("next-version", "core")
        self.assertEqual((core["current"], core["next"]), ("2.0.0-rc.10", "2.0.0"))
        markdown = self.json_of("changelog", "core")["markdown"]
        self.assertEqual(markdown, run_cli(self.repo, "changelog", "core").stdout)
        self.assertIn("drop legacy config loader", markdown)
        self.assertEqual(self.json_of("release", "core")["tag"], "core/v2.0.0")


class RefusalsWithJson(_Base):
    _n = int(isolated_env()["GIT_CONFIG_COUNT"])
    NO_IDENTITY = {
        "GIT_AUTHOR_NAME": None, "GIT_AUTHOR_EMAIL": None,
        "GIT_COMMITTER_NAME": None, "GIT_COMMITTER_EMAIL": None,
        "EMAIL": None,
        "GIT_CONFIG_COUNT": str(_n + 1),
        f"GIT_CONFIG_KEY_{_n}": "user.useConfigOnly",
        f"GIT_CONFIG_VALUE_{_n}": "true",
    }

    def test_missing_identity_exits_1_with_empty_stdout(self):
        for flags in ((), ("--apply",)):
            with self.subTest(flags=flags):
                result = run_cli(self.repo, "release", "core", *flags, "--json", env=self.NO_IDENTITY)
                self.assertEqual((result.code, result.stdout), (1, ""))
                self.assertIn("user.name", result.stderr)

    def test_shallow_clone_exits_1_with_empty_stdout(self):  # pitfall 10
        clone = Path(self._tmp.name) / "shallow"
        git(Path(self._tmp.name), "clone", "-q", "--depth", "1", self.repo.as_uri(), str(clone))
        for args in (("next-version", "core"), ("changelog", "core"), ("release", "core"), ("status",)):
            with self.subTest(args=args):
                result = run_cli(clone, *args, "--json")
                self.assertEqual((result.code, result.stdout), (1, ""))
                self.assertIn("shallow", result.stderr)


class UsageErrorsWithJson(_Base):
    def test_unknown_component_is_still_exit_2_with_empty_stdout(self):
        for command in ("next-version", "changelog", "release"):
            with self.subTest(command=command):
                result = run_cli(self.repo, command, "nope", "--json")
                self.assertEqual((result.code, result.stdout), (2, ""))
                self.assertIn("nope", result.stderr)


if __name__ == "__main__":
    unittest.main()

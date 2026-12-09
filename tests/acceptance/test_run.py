"""Acceptance: `hermes run <c> [--apply] [--json]`, the default pipeline (S7b, ADR 0009).

With no pipeline config, `run` must behave exactly like `release`: same outcome, tag, head,
exit code and tags created, on all three fixtures (ADR 0009: "With no config, the pipeline is
exactly today's `release --apply`"). The expected values for `release` live in
test_release.py; here `release` itself is the oracle.
"""

import json
import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, git, isolated_env, run_cli

_n = int(isolated_env()["GIT_CONFIG_COUNT"])
NO_IDENTITY = {
    "GIT_AUTHOR_NAME": None, "GIT_AUTHOR_EMAIL": None,
    "GIT_COMMITTER_NAME": None, "GIT_COMMITTER_EMAIL": None,
    "EMAIL": None,
    "GIT_CONFIG_COUNT": str(_n + 1),
    f"GIT_CONFIG_KEY_{_n}": "user.useConfigOnly",
    f"GIT_CONFIG_VALUE_{_n}": "true",
}

DEFAULT_STEPS = [
    ["preflight", "check-shallow"],
    ["preflight", "check-tree"],
    ["preflight", "check-identity"],
    ["plan", "plan"],
    ["tag", "tag"],
]


def tags(repo):
    return git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/tags")


def components(repo):
    return git(repo, "ls-tree", "-d", "--name-only", "HEAD", "components/").replace("components/", "").split()


class SameAsRelease(unittest.TestCase):
    """Two copies of each fixture: `release` in one, `run` in the other."""

    def check_scenario(self, scenario):
        with tempfile.TemporaryDirectory() as tmp:
            by_release = build_fixture(scenario, Path(tmp) / "a")
            by_run = build_fixture(scenario, Path(tmp) / "b")
            for apply in ((), ("--apply",)):
                for component in components(by_release):
                    with self.subTest(scenario=scenario, component=component, apply=apply):
                        expected = run_cli(by_release, "release", component, *apply, "--json")
                        actual = run_cli(by_run, "run", component, *apply, "--json")
                        self.assertEqual(actual.code, expected.code, actual.stderr)
                        report = json.loads(actual.stdout)
                        self.assertEqual(
                            {k: report[k] for k in ("component", "outcome", "tag", "head")},
                            json.loads(expected.stdout),
                        )
            self.assertEqual(tags(by_run), tags(by_release))

    def test_base(self):
        self.check_scenario("base")

    def test_hotfix(self):
        self.check_scenario("hotfix")

    def test_prerelease(self):
        self.check_scenario("prerelease")


class _Base(unittest.TestCase):
    scenario = "base"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = build_fixture(self.scenario, Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def runs_dir(self):
        return self.repo / ".git" / "hermes" / "runs"


class TextOutput(_Base):
    def test_one_line_per_step_then_the_release_line(self):
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                expected = run_cli(self.repo, "release", "core", *apply) if not apply else None
                result = run_cli(self.repo, "run", "core", *apply)
                self.assertEqual(result.code, 0, result.stderr)
                lines = result.stdout.splitlines()
                self.assertEqual([line.split()[:2] for line in lines[:-1]], DEFAULT_STEPS)
                if expected is not None:
                    self.assertEqual(lines[-1] + "\n", expected.stdout)
                else:
                    head = git(self.repo, "rev-parse", "--short", "HEAD")
                    self.assertEqual(lines[-1], f"created tag core/v2.0.0 at {head}")

    def test_warnings_go_to_stderr_once(self):
        result = run_cli(self.repo, "run", "core")
        self.assertEqual(result.stderr.count("warning: ignoring non-conventional commit ac1e42b"), 1)
        self.assertNotIn("warning", result.stdout)

    def test_nothing_to_release_ends_after_plan(self):
        result = run_cli(self.repo, "run", "web")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "nothing to release for web")
        report = json.loads(run_cli(self.repo, "run", "web", "--json").stdout)
        self.assertEqual([s["status"] for s in report["steps"]],
                         ["passed", "passed", "passed", "stopped", "not_run"])


class JsonOutput(_Base):
    def test_report(self):
        report = json.loads(run_cli(self.repo, "run", "core", "--json").stdout)
        self.assertEqual([[s["stage"], s["name"]] for s in report["steps"]], DEFAULT_STEPS)
        self.assertEqual({s["status"] for s in report["steps"]}, {"passed"})
        self.assertIsNone(report["point_of_no_return"])
        self.assertIn("2.0.0", report["steps"][3]["summary"])

    def test_a_failed_run_still_prints_its_report_and_exits_1(self):
        (self.repo / "README.md").write_text("changed\n", encoding="utf-8")
        result = run_cli(self.repo, "run", "core", "--json")
        self.assertEqual(result.code, 1)
        report = json.loads(result.stdout)
        self.assertEqual((report["outcome"], report["failed_step"]), ("failed", "check-tree"))
        self.assertIn("uncommitted changes", result.stderr)


class ChecksKeepTheReleaseRules(_Base):
    def dirty(self):
        (self.repo / "README.md").write_text("changed\n", encoding="utf-8")

    def test_dirty_tree_refuses_like_release(self):  # ADR 0003
        self.dirty()
        expected = run_cli(self.repo, "release", "core")
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                result = run_cli(self.repo, "run", "core", *apply)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.stderr, expected.stderr)
        self.assertEqual(git(self.repo, "tag", "-l", "core/v2.0.0"), "")

    def test_a_dirty_tree_doesnt_block_a_release_that_writes_nothing(self):  # ADR 0007
        run_cli(self.repo, "release", "core", "--apply")
        self.dirty()
        for component, outcome in (("core", "already_released"), ("web", "nothing_to_release")):
            with self.subTest(component=component):
                result = run_cli(self.repo, "run", component, "--apply", "--json")
                self.assertEqual(result.code, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["outcome"], outcome)

    def test_missing_identity_refuses(self):
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                result = run_cli(self.repo, "run", "core", *apply, env=NO_IDENTITY)
                self.assertEqual(result.code, 1)
                self.assertIn("user.name", result.stderr)
        self.assertEqual(git(self.repo, "tag", "-l", "core/v2.0.0"), "")

    def test_unknown_component_is_a_usage_error(self):
        result = run_cli(self.repo, "run", "nope")
        self.assertEqual((result.code, result.stdout), (2, ""))
        self.assertIn("nope", result.stderr)


class SameErrorsAsRelease(_Base):
    """Errors and stderr match `release`, in `release`'s check order (ADR 0007)."""

    def tag_elsewhere(self):
        # core/v2.0.0 on a side branch, not reachable from HEAD: releasing core needs that name.
        git(self.repo, "switch", "-q", "-c", "side")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "chore: side work")
        git(self.repo, "tag", "-a", "core/v2.0.0", "-m", "Release core/v2.0.0")
        git(self.repo, "switch", "-q", "main")

    def assertSameAsRelease(self, *args, env=None):
        expected = run_cli(self.repo, "release", "core", *args, env=env)
        result = run_cli(self.repo, "run", "core", *args, env=env)
        self.assertEqual((result.code, result.stderr), (expected.code, expected.stderr))

    def test_tag_elsewhere_is_reported_before_a_missing_identity(self):
        self.tag_elsewhere()
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                self.assertSameAsRelease(*apply, env=NO_IDENTITY)

    def test_a_refusal_prints_no_commit_warnings(self):
        # core has a non-conventional commit; `release` refuses before warning about it.
        self.tag_elsewhere()
        self.assertSameAsRelease("--apply")


class TagOnAnotherBranch(_Base):
    scenario = "hotfix"

    def test_refused_with_the_release_message(self):
        (self.repo / "components" / "core" / "src" / "yaml.txt").write_text("v2 parser\n")
        git(self.repo, "commit", "-q", "-am", "feat(core)!: new parser")
        expected = run_cli(self.repo, "release", "core", "--apply")
        result = run_cli(self.repo, "run", "core", "--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.stderr, expected.stderr)


class RunRecords(_Base):
    def records(self):
        return sorted(self.runs_dir().glob("*.json")) if self.runs_dir().is_dir() else []

    def test_apply_keeps_a_record_inside_git_and_the_tree_stays_clean(self):
        run_cli(self.repo, "run", "core", "--apply")
        [record] = self.records()
        data = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual((data["component"], data["tag"], data["status"]), ("core", "core/v2.0.0", "passed"))
        self.assertEqual(list(data["passed"]), [n for _, n in DEFAULT_STEPS])
        self.assertEqual(git(self.repo, "status", "--porcelain", "--untracked-files=all"), "")

    def test_a_dry_run_keeps_no_record(self):
        run_cli(self.repo, "run", "core")
        self.assertEqual(self.records(), [])

    def test_records_are_found_from_a_subdirectory(self):
        run_cli(self.repo / "components" / "core", "run", "core", "--apply")
        self.assertEqual(len(self.records()), 1)

    def test_a_retry_continues_after_the_tag_was_made(self):
        # An earlier attempt made the tag and then failed in a later step (as a `publish`
        # step will in S8). The retry must continue that release, not stop at "already released".
        self.assertEqual(run_cli(self.repo, "run", "core", "--apply").code, 0)
        [record] = self.records()
        data = json.loads(record.read_text(encoding="utf-8"))
        data["status"] = "failed"
        record.write_text(json.dumps(data), encoding="utf-8")
        result = run_cli(self.repo, "run", "core", "--apply", "--json")
        self.assertEqual(result.code, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["outcome"], "created")
        self.assertEqual({s["name"]: s["status"] for s in report["steps"]}["tag"], "passed_earlier")

    def test_rerun_all_starts_a_new_attempt(self):
        run_cli(self.repo, "run", "core", "--apply")
        [record] = self.records()
        data = json.loads(record.read_text(encoding="utf-8"))
        data["status"] = "failed"
        record.write_text(json.dumps(data), encoding="utf-8")
        result = run_cli(self.repo, "run", "core", "--apply", "--rerun", "all", "--json")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["outcome"], "already_released")

    def test_rerun_of_an_unknown_step_is_a_usage_error(self):
        result = run_cli(self.repo, "run", "core", "--apply", "--rerun", "nope")
        self.assertEqual((result.code, result.stdout), (2, ""))
        self.assertIn("nope", result.stderr)


if __name__ == "__main__":
    unittest.main()

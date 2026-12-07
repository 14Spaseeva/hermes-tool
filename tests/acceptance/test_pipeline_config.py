"""Acceptance: command steps from `.hermes/pipeline.toml` (S8, ADRs 0009 and 0010).

Each test writes a config into a fresh base fixture and commits it (the commit touches no
component, so versions don't change). Commands write to $OUT, a folder outside the repository,
so the tree stays clean and the tests can count how often each step ran.
"""

import json
import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, git, run_cli


class _Config(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.repo = build_fixture("base", tmp / "fx")
        self.out = tmp / "out"
        self.out.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def use(self, body: str):
        (self.repo / ".hermes").mkdir(exist_ok=True)
        (self.repo / ".hermes" / "pipeline.toml").write_text("schema = 1\n" + body, encoding="utf-8")
        git(self.repo, "add", ".hermes")
        git(self.repo, "commit", "-q", "-m", "chore: release pipeline config")

    def hermes(self, *args):
        return run_cli(self.repo, *args, env={"OUT": str(self.out)})

    def report(self, *args):
        result = self.hermes("run", *args, "--json")
        return result, json.loads(result.stdout)

    def count(self, name):
        path = self.out / f"{name}.count"
        return len(path.read_text().splitlines()) if path.exists() else 0

    def statuses(self, report):
        return {s["name"]: s["status"] for s in report["steps"]}


class RetryAfterAFailedPublish(_Config):
    """The S8 definition of done (proposal 0001)."""

    CONFIG = """
[[step]]
name = "changelog"
stage = "prepare"
run = 'echo x >> "$OUT/changelog.count"; echo "## {tag}" >> CHANGELOG.md; git add CHANGELOG.md; git commit -q -m "chore(release): {tag}"'

[[step]]
name = "test"
stage = "verify"
run = 'echo x >> "$OUT/test.count"'

[[step]]
name = "upload"
stage = "publish"
run = 'echo x >> "$OUT/upload.count"; test -f "$OUT/allow" || { echo "registry down" >&2; exit 1; }'
"""

    def test_the_retry_runs_only_what_didnt_pass(self):
        self.use(self.CONFIG)
        result, report = self.report("core", "--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual(report["failed_step"], "upload")
        self.assertIn("registry down", result.stderr)
        # Nothing irreversible ran, so the tag was undone; the release commit stays.
        self.assertEqual(git(self.repo, "tag", "-l", "core/v2.0.0"), "")
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "chore(release): core/v2.0.0")

        (self.out / "allow").touch()
        result, report = self.report("core", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(report["outcome"], "created")
        self.assertEqual(
            {k: v for k, v in self.statuses(report).items() if k in ("changelog", "test", "upload")},
            {"changelog": "passed_earlier", "test": "passed_earlier", "upload": "passed"},
        )
        self.assertEqual([self.count(n) for n in ("changelog", "test", "upload")], [1, 1, 2])
        # One release commit, and the tag is on it.
        self.assertEqual(git(self.repo, "log", "--format=%s").count("chore(release)"), 1)
        self.assertEqual(git(self.repo, "rev-parse", "core/v2.0.0^{commit}"), git(self.repo, "rev-parse", "HEAD"))


class WhatACommandGets(_Config):
    def test_environment_changelog_file_outputs_and_placeholders(self):
        self.use("""
[[step]]
name = "env"
stage = "verify"
run = 'env | grep "^HERMES_" | grep -v "^HERMES_OUTPUT=" | grep -v "^HERMES_CHANGELOG_FILE=" | sort > "$OUT/env"; cp "$HERMES_CHANGELOG_FILE" "$OUT/changelog"; echo "url=https://example.invalid/{version}" >> "$HERMES_OUTPUT"'

[[step]]
name = "use"
stage = "notify"
run = 'echo "{steps.env.url} {component} {tag}" > "$OUT/use"'
""")
        head = git(self.repo, "rev-parse", "HEAD")
        result, _ = self.report("core", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(
            (self.out / "env").read_text().splitlines(),
            ["HERMES_COMPONENT=core", "HERMES_DRY_RUN=false", f"HERMES_HEAD={head}",
             "HERMES_TAG=core/v2.0.0", "HERMES_VERSION=2.0.0"],
        )
        self.assertIn("## core 2.0.0", (self.out / "changelog").read_text())
        self.assertEqual((self.out / "use").read_text(), "https://example.invalid/2.0.0 core core/v2.0.0\n")

    def test_commands_run_from_the_repository_top(self):
        self.use("""
[[step]]
name = "where"
stage = "verify"
# `pwd -W` is Git Bash's Windows form (C:/...); plain `pwd` there prints /c/...
run = '(pwd -W 2>/dev/null || pwd) > "$OUT/where"'
""")
        run_cli(self.repo / "components" / "core", "run", "core", env={"OUT": str(self.out)})
        self.assertFalse((self.out / "where").exists(), "a dry run doesn't run `run`")
        run_cli(self.repo / "components" / "core", "run", "core", "--apply", env={"OUT": str(self.out)})
        self.assertEqual(Path((self.out / "where").read_text().strip()).resolve(), self.repo.resolve())


class DryRun(_Config):
    def test_only_preview_commands_run(self):
        self.use("""
[[step]]
name = "deploy"
stage = "publish"
run = 'touch "$OUT/deployed"'
preview = 'echo "$HERMES_DRY_RUN" > "$OUT/previewed"; echo would deploy {version}'

[[step]]
name = "announce"
stage = "notify"
run = 'touch "$OUT/announced"'
""")
        result, report = self.report("core")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(report["outcome"], "would_create")
        self.assertEqual((self.out / "previewed").read_text(), "true\n")
        self.assertFalse((self.out / "deployed").exists())
        self.assertFalse((self.out / "announced").exists())
        summaries = {s["name"]: s["summary"] for s in report["steps"]}
        self.assertEqual(summaries["deploy"], "would deploy 2.0.0")
        self.assertIn("touch", summaries["announce"])
        self.assertIn("would run", summaries["announce"])

    def test_a_failing_preview_fails_the_dry_run(self):
        self.use("""
[[step]]
name = "deploy"
stage = "publish"
run = "true"
preview = "echo cluster unreachable >&2; exit 3"
""")
        result, report = self.report("core")
        self.assertEqual((result.code, report["failed_step"]), (1, "deploy"))
        self.assertIn("cluster unreachable", result.stderr)


class Conditions(_Config):
    def test_when_component(self):
        self.use("""
[[step]]
name = "web-only"
stage = "verify"
when = { component = ["web"] }
run = 'touch "$OUT/web"'
""")
        _, report = self.report("core", "--apply")
        self.assertEqual(self.statuses(report)["web-only"], "not_applicable")
        self.assertFalse((self.out / "web").exists())


class Failures(_Config):
    def test_a_failing_step_stops_the_run_and_on_failure_hears_about_it(self):
        self.use("""
[[step]]
name = "test"
stage = "verify"
run = "echo 2 tests failed >&2; exit 4"

[[step]]
name = "alert"
stage = "on-failure"
run = 'echo "{failed_step}" > "$OUT/alert"'
""")
        result, report = self.report("core", "--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual((report["outcome"], report["failed_step"]), ("failed", "test"))
        self.assertIn("test", result.stderr)
        self.assertIn("2 tests failed", result.stderr)
        self.assertIn("exit 4", result.stderr)
        self.assertEqual((self.out / "alert").read_text(), "test\n")
        self.assertEqual(git(self.repo, "tag", "-l", "core/v2.0.0"), "")

    def test_a_step_that_runs_too_long_fails(self):
        self.use("""
[[step]]
name = "slow"
stage = "verify"
run = "sleep 5"
timeout = "1s"
""")
        result, report = self.report("core", "--apply")
        self.assertEqual((result.code, report["failed_step"]), (1, "slow"))
        self.assertIn("timed out", result.stderr)

    def test_a_version_change_after_prepare_is_refused(self):
        # The `prepare` commit is itself a breaking change to agent: 0.1.0 would become 1.0.0.
        self.use("""
[[step]]
name = "bump"
stage = "prepare"
run = 'echo x >> components/agent/src/main.txt; git commit -q -am "feat(agent)!: surprise"'
""")
        result, report = self.report("agent", "--apply")
        self.assertEqual((result.code, report["failed_step"]), (1, "tag"))
        self.assertIn("agent/v0.1.0", result.stderr)
        self.assertIn("agent/v1.0.0", result.stderr)
        self.assertEqual(git(self.repo, "tag", "-l", "agent/*"), "")


class DefaultStepConfig(_Config):
    def test_check_identity_can_be_switched_off(self):
        self.use('[[step]]\nname = "check-identity"\nenabled = false\n')
        _, report = self.report("core")
        self.assertNotIn("check-identity", self.statuses(report))

    def test_a_bad_config_is_a_usage_error(self):
        self.use('[[step]]\nname = "check-tree"\nenabled = false\n')
        result = self.hermes("run", "core")
        self.assertEqual((result.code, result.stdout), (2, ""))
        self.assertIn(".hermes/pipeline.toml", result.stderr)
        self.assertIn("check-tree", result.stderr)

    def test_before_and_after_can_name_a_default_step(self):
        self.use("""
[[step]]
name = "licence"
stage = "tag"
before = "tag"
run = "true"
""")
        _, report = self.report("core")
        names = [s["name"] for s in report["steps"]]
        self.assertEqual(names[names.index("licence") + 1], "tag")


if __name__ == "__main__":
    unittest.main()

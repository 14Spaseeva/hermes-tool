"""Acceptance: "Release all" (proposal 0001): one run per component, one at a time, in name order.

On the base fixture: agent (never released) -> 0.1.0, cli 2.0.1 -> 3.0.0, core 1.4.0 -> 2.0.0,
web has nothing to release.
"""

import json
import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, git, run_cli

FAIL_CLI_ONCE = """
[[step]]
name = "test"
stage = "verify"
when = { component = ["cli"] }
run = 'test -f "$FLAG"'
"""


class _All(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.repo = build_fixture("base", self.tmp / "fx")
        self.flag = self.tmp / "fixed"

    def tearDown(self):
        self._tmp.cleanup()

    def use(self, body: str):
        (self.repo / ".hermes").mkdir(exist_ok=True)
        (self.repo / ".hermes" / "pipeline.toml").write_text("schema = 1\n" + body, encoding="utf-8")
        git(self.repo, "add", ".hermes")
        git(self.repo, "commit", "-q", "-m", "chore: release pipeline config")

    def hermes(self, *args):
        return run_cli(self.repo, "run", "--all", *args, env={"FLAG": str(self.flag)})

    def json(self, *args):
        result = self.hermes(*args, "--json")
        self.assertTrue(result.stdout, result.stderr)
        return result, json.loads(result.stdout)

    def outcomes(self, report):
        return {r["component"]: r["outcome"] for r in report["runs"]}

    def tags(self):
        return set(git(self.repo, "tag", "--points-at", "HEAD").split())


class ReleaseAll(_All):
    def test_dry_run_previews_every_component_in_name_order(self):
        result = self.hermes()
        self.assertEqual(result.code, 0, result.stderr)
        head = git(self.repo, "rev-parse", "--short", "HEAD")
        lines = result.stdout.splitlines()
        self.assertEqual([l for l in lines if l.startswith("== ")], ["== agent", "== cli", "== core", "== web"])
        self.assertIn(f"would create tag core/v2.0.0 at {head} (dry run; use --apply)", lines)
        self.assertIn("nothing to release for web", lines)
        self.assertEqual(lines[-1], "would release 3 components; 1 has nothing to release")
        self.assertEqual(self.tags(), set())

    def test_apply_releases_every_component(self):
        result = self.hermes("--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(self.tags(), {"agent/v0.1.0", "cli/v3.0.0", "core/v2.0.0"})
        self.assertEqual(result.stdout.splitlines()[-1], "released 3 components; 1 has nothing to release")

    def test_each_run_starts_where_the_last_one_left_head(self):
        # agent's release commits its changelog; cli, released next, must build on that commit.
        self.use('[[step]]\nname = "changelog-file"\nstage = "prepare"\nuses = "hermes/changelog-file"\n'
                 'when = { component = ["agent"] }\n'
                 '[[step]]\nname = "seen"\nstage = "preflight"\nrun = \'echo "{component} {head}" >> "$FLAG.heads"\'\n')
        result = self.hermes("--apply")
        self.assertEqual(result.code, 0, result.stderr)
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "chore(release): agent/v0.1.0")
        for tag in ("agent/v0.1.0", "cli/v3.0.0", "core/v2.0.0"):
            self.assertEqual(git(self.repo, "rev-parse", f"{tag}^{{commit}}"), head, tag)
        seen = dict(line.split() for line in Path(f"{self.flag}.heads").read_text().splitlines())
        self.assertEqual(seen["cli"], head)  # {head}, HERMES_HEAD and the run record's key

    def test_json(self):
        result, report = self.json()
        self.assertEqual(result.code, 0)
        self.assertEqual(self.outcomes(report), {"agent": "would_create", "cli": "would_create",
                                                 "core": "would_create", "web": "nothing_to_release"})
        self.assertEqual(report["outcome"], "passed")
        self.assertEqual(report["runs"][2]["tag"], "core/v2.0.0")

    def test_a_failure_stops_only_that_component(self):
        self.use(FAIL_CLI_ONCE)
        result, report = self.json("--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual(self.outcomes(report), {"agent": "created", "cli": "failed",
                                                 "core": "created", "web": "nothing_to_release"})
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("error: cli: step test failed (exit 1)", result.stderr)
        self.assertEqual(self.tags(), {"agent/v0.1.0", "core/v2.0.0"})

    def test_stop_on_failure_stops_the_rest(self):
        self.use(FAIL_CLI_ONCE)
        result, report = self.json("--apply", "--stop-on-failure")
        self.assertEqual(result.code, 1)
        self.assertEqual(self.outcomes(report), {"agent": "created", "cli": "failed",
                                                 "core": "not_started", "web": "not_started"})
        self.assertEqual(self.tags(), {"agent/v0.1.0"})

    def test_clicking_again_after_a_failure_finishes_what_is_left(self):
        self.use(FAIL_CLI_ONCE)
        self.hermes("--apply")
        self.flag.touch()
        result, report = self.json("--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(self.outcomes(report), {"agent": "already_released", "cli": "created",
                                                 "core": "already_released", "web": "nothing_to_release"})
        self.assertEqual(self.tags(), {"agent/v0.1.0", "cli/v3.0.0", "core/v2.0.0"})

    def test_a_refused_release_refuses_every_component(self):
        (self.repo / "components" / "core" / "x.txt").write_text("x")
        git(self.repo, "add", ".")
        result, report = self.json("--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual(set(self.outcomes(report).values()), {"failed", "nothing_to_release"})
        self.assertEqual(self.tags(), set())


class Usage(_All):
    def test_a_component_or_all_not_both(self):
        for args in (("run", "core", "--all"), ("run",)):
            with self.subTest(args=args):
                result = run_cli(self.repo, *args)
                self.assertEqual(result.code, 2)
                self.assertIn("--all", result.stderr)

    def test_stop_on_failure_needs_all(self):
        result = run_cli(self.repo, "run", "core", "--stop-on-failure")
        self.assertEqual(result.code, 2)

    def test_a_broken_config_is_a_usage_error_before_anything_runs(self):
        self.use('[[step]]\nname = "x"\nstage = "nowhere"\nrun = "true"\n')
        result = self.hermes("--apply")
        self.assertEqual(result.code, 2)
        self.assertEqual(self.tags(), set())


if __name__ == "__main__":
    unittest.main()

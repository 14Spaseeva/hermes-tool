"""Acceptance: component dependencies declared in `components/<c>/lib.toml` (ADR 0010).

In the base fixture cli's next version is 3.0.0 and core's is 2.0.0, with core/v2.0.0 not
released yet: the example from the requirement. Each test commits a manifest on top of a
fresh fixture; the commit is a `chore`, so it doesn't change any next version.
"""

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hermes import cli
from tests.support.gitenv import build_fixture, git, isolated_env, run_cli


class _Tty(io.StringIO):
    def isatty(self):
        return True


class _Interrupted(_Tty):
    def readline(self, *args):
        raise KeyboardInterrupt


class _Deps(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = build_fixture("base", Path(tmp.name))
        self._clock = 1_800_000_000

    def manifest(self, component, text):
        path = self.repo / "components" / component / "lib.toml"
        path.write_text(text, encoding="utf-8", newline="\n")
        self._clock += 60
        git(self.repo, "add", "-A", clock=self._clock)
        git(self.repo, "commit", "-q", "-m", f"chore({component}): declare dependencies", clock=self._clock)

    def requires(self, version, component="cli", on="core"):
        self.manifest(component, f'[dependencies]\n{on} = "{version}"\n')

    def run_cli(self, *args, **kwargs):
        return run_cli(self.repo, *args, **kwargs)

    def tags(self):
        return sorted(git(self.repo, "tag", "--list").splitlines())

    def main(self, answer, *, tty=True, stdin=None):
        """`release cli --apply` in-process: the prompt needs a terminal, so fake one."""
        stdin = stdin or (_Tty(answer) if tty else io.StringIO(answer))
        stdout, stderr = io.StringIO(), io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        # The same isolated git config as every other test (pitfall 12).
        with mock.patch.dict(os.environ, isolated_env(), clear=True), \
                mock.patch.multiple(sys, stdin=stdin, stdout=stdout, stderr=stderr):
            code = cli.main(["release", "cli", "--apply"])
        return code, stdout.getvalue(), stderr.getvalue()

    def assertRefusedWithoutAsking(self, answer="y\n"):
        before = self.tags()
        code, out, err = self.main(answer)
        self.assertEqual(code, 1, err)
        self.assertNotIn("[y/N]", err)
        self.assertEqual(out, "")
        self.assertEqual(self.tags(), before)
        return err

    def head(self):
        return git(self.repo, "rev-parse", "--short", "HEAD")


class UnreleasedDependency(_Deps):
    def setUp(self):
        super().setUp()
        self.requires("2.0.0")

    def test_apply_without_approval_refuses_and_tags_nothing(self):
        before = self.tags()
        result = self.run_cli("release", "cli", "--apply")
        self.assertEqual(result.code, 1, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("not ready for release", result.stderr)
        self.assertIn("core/v2.0.0", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.tags(), before)

    def test_dry_run_warns_on_stderr_and_succeeds(self):
        before = self.tags()
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, f"would create tag cli/v3.0.0 at {self.head()} (dry run; use --apply)\n")
        self.assertIn("warning: dependency core/v2.0.0 is not released", result.stderr)
        self.assertIn("--apply will ask to release it first", result.stderr)
        self.assertEqual(self.tags(), before)

    def test_next_version_and_changelog_ignore_dependencies(self):
        self.assertEqual(self.run_cli("next-version", "cli").stdout, "3.0.0\n")
        result = self.run_cli("changelog", "cli")
        self.assertEqual(result.code, 0)
        self.assertNotIn("core/v2.0.0", result.stdout + result.stderr)


class ReleasedDependency(_Deps):
    def setUp(self):
        super().setUp()
        self.requires("2.0.0")
        self.assertEqual(self.run_cli("release", "core", "--apply").code, 0)

    def test_dry_run_has_no_dependency_warning(self):
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertNotIn("dependency", result.stderr)

    def test_apply_creates_the_tag_and_records_the_requirement(self):
        result = self.run_cli("release", "cli", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, f"created tag cli/v3.0.0 at {self.head()}\n")
        message = git(self.repo, "tag", "--list", "--format=%(contents)", "cli/v3.0.0")
        self.assertIn("Requires: core/v2.0.0", message)
        self.assertIn("## cli 3.0.0", message)


class MismatchedRequirement(_Deps):
    def setUp(self):
        super().setUp()
        self.requires("1.5.0")  # core/v1.5.0 doesn't exist, and core's next is 2.0.0

    def test_dry_run_warns_that_apply_will_refuse(self):
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("warning: cli needs core/v1.5.0 but core's next version is 2.0.0", result.stderr)
        self.assertIn("--apply will refuse", result.stderr)


class ApprovedWithYes(_Deps):
    """S7: approval releases the dependency first, then the component (ADR 0010 rule (d))."""

    def setUp(self):
        super().setUp()
        self.requires("2.0.0")

    def test_releases_the_dependency_then_the_component(self):
        head = self.head()
        result = self.run_cli("release", "cli", "--apply", "--yes")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, f"created tag core/v2.0.0 at {head}\ncreated tag cli/v3.0.0 at {head}\n")
        self.assertEqual(sorted(git(self.repo, "tag", "--points-at", "HEAD").splitlines()),
                         ["cli/v3.0.0", "core/v2.0.0"])
        self.assertEqual(git(self.repo, "cat-file", "-t", "core/v2.0.0"), "tag")
        self.assertIn("## core 2.0.0", git(self.repo, "tag", "--list", "--format=%(contents)", "core/v2.0.0"))

    def test_running_again_is_safe(self):
        self.run_cli("release", "cli", "--apply", "--yes")
        before = self.tags()
        result = self.run_cli("release", "cli", "--apply", "--yes")
        self.assertEqual((result.code, result.stdout), (0, f"already released cli/v3.0.0 at HEAD ({self.head()})\n"))
        self.assertEqual(self.tags(), before)

    def test_dry_run_with_yes_still_changes_nothing(self):
        before = self.tags()
        result = self.run_cli("release", "cli", "--yes")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("would create tag cli/v3.0.0", result.stdout)
        self.assertIn("warning: dependency core/v2.0.0 is not released", result.stderr)
        self.assertEqual(self.tags(), before)

    def test_dependency_warnings_from_core_still_go_to_stderr(self):
        result = self.run_cli("release", "cli", "--apply", "--yes")
        self.assertIn("ac1e42b", result.stderr)  # core's non-conventional "Update stuff"
        self.assertNotIn("Update stuff", result.stdout)

    def test_dirty_tree_refuses_before_any_dependency_is_released(self):  # rule (g)
        (self.repo / "components/web/src/main.txt").write_text("edited\n", encoding="utf-8")
        before = self.tags()
        result = self.run_cli("release", "cli", "--apply", "--yes")
        self.assertEqual(result.code, 1)
        self.assertIn("uncommitted changes", result.stderr)
        self.assertEqual(self.tags(), before)


class RefusedEvenWithYes(_Deps):
    def test_mismatched_requirement(self):  # rule (e)
        self.requires("1.5.0")
        before = self.tags()
        result = self.run_cli("release", "cli", "--apply", "--yes")
        self.assertEqual(result.code, 1, result.stderr)
        self.assertIn("cli needs core/v1.5.0 but core's next version is 2.0.0", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.tags(), before)

    def test_dependency_with_nothing_to_release(self):  # rule (e): next is none
        self.requires("9.0.0", on="web")
        result = self.run_cli("release", "cli", "--apply", "--yes")
        self.assertEqual(result.code, 1, result.stderr)
        self.assertIn("cli needs web/v9.0.0 but web's next version is none", result.stderr)

    def test_cycle(self):  # rule (h)
        self.requires("2.0.0")                        # cli -> core
        self.requires("3.0.0", component="core", on="cli")  # core -> cli
        before = self.tags()
        result = self.run_cli("release", "cli", "--apply", "--yes")
        self.assertEqual(result.code, 1, result.stderr)
        self.assertIn("cycle", result.stderr)
        self.assertIn("cli -> core -> cli", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.tags(), before)


class InteractivePrompt(_Deps):
    """The prompt needs a terminal, so this runs `cli.main` in-process with a fake one."""

    def setUp(self):
        super().setUp()
        self.requires("2.0.0")

    def test_yes_releases_the_dependency_first(self):
        code, out, err = self.main("y\n")
        self.assertEqual(code, 0, err)
        self.assertIn("core/v2.0.0 is not released. Release it first? [y/N]", err)
        self.assertNotIn("[y/N]", out)  # stdout stays usable in scripts
        self.assertEqual(out.splitlines(), [f"created tag core/v2.0.0 at {self.head()}",
                                            f"created tag cli/v3.0.0 at {self.head()}"])

    def test_no_refuses_and_tags_nothing(self):
        before = self.tags()
        for answer in ("n\n", "\n", "", "maybe\n"):
            with self.subTest(answer=answer):
                code, out, err = self.main(answer)
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn("not ready for release", err)
                self.assertEqual(self.tags(), before)

    def test_no_terminal_means_no_prompt_and_no_approval(self):
        code, out, err = self.main("y\n", tty=False)
        self.assertEqual(code, 1)
        self.assertNotIn("[y/N]", err)
        self.assertIn("--yes", err)  # tells a CI user how to approve


class WhatCountsAsReleased(_Deps):
    """Rule (c): the same tags as the current version: annotated, reachable from HEAD."""

    def setUp(self):
        super().setUp()
        self.requires("2.0.0")

    def assertStillUnreleased(self):
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("warning: dependency core/v2.0.0 is not released", result.stderr)

    def test_lightweight_tag_does_not_count(self):  # pitfall 1
        git(self.repo, "tag", "core/v2.0.0")
        self.assertStillUnreleased()

    def test_tag_on_a_branch_head_cannot_reach_does_not_count(self):  # pitfall 2
        git(self.repo, "checkout", "-q", "-b", "side")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "chore: elsewhere", clock=1_800_001_000)
        git(self.repo, "tag", "-a", "core/v2.0.0", "-m", "elsewhere")
        git(self.repo, "checkout", "-q", "main")
        self.assertStillUnreleased()


class MoreRefusals(_Deps):
    def test_dry_run_warns_when_the_dependency_has_nothing_to_release(self):  # rule (e)
        self.requires("9.0.0", on="web")
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("warning: cli needs web/v9.0.0 but web's next version is none; --apply will refuse",
                      result.stderr)

    def test_self_dependency_is_a_cycle(self):  # rule (h)
        self.requires("3.0.0", on="cli")
        for flags in ((), ("--apply", "--yes")):
            with self.subTest(flags=flags):
                before = self.tags()
                result = self.run_cli("release", "cli", *flags)
                self.assertEqual(result.code, 1, result.stderr)
                self.assertIn("dependency cycle: cli -> cli", result.stderr)
                self.assertEqual(self.tags(), before)


class EveryRefusalBeforeTheFirstQuestion(_Deps):
    """Rule (g): nothing is asked that a later check would make pointless (review of S7)."""

    def test_dirty_tree(self):
        self.requires("2.0.0")
        (self.repo / "components/web/src/main.txt").write_text("edited\n", encoding="utf-8")
        self.assertIn("uncommitted changes", self.assertRefusedWithoutAsking())

    def test_mismatch(self):
        self.requires("1.5.0")
        self.assertIn("cli needs core/v1.5.0", self.assertRefusedWithoutAsking())

    def test_mismatch_in_a_dependency_of_a_dependency(self):
        self.requires("2.0.0")                               # cli -> core, releasable
        self.requires("9.0.0", component="core", on="web")   # core -> web, web has nothing to release
        err = self.assertRefusedWithoutAsking()
        self.assertIn("core needs web/v9.0.0 but web's next version is none", err)

    def test_dry_run_warns_about_a_dependency_of_a_dependency(self):
        self.requires("2.0.0")
        self.requires("9.0.0", component="core", on="web")
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("warning: dependency core/v2.0.0 is not released", result.stderr)
        self.assertIn("warning: core needs web/v9.0.0 but web's next version is none; --apply will refuse",
                      result.stderr)


class SeveralDependencies(_Deps):
    """cli -> core, cli -> web, core -> web: a diamond. web gets a fix so it has a release."""

    def setUp(self):
        super().setUp()
        (self.repo / "components/web/src/fix.txt").write_text("fix\n", encoding="utf-8")
        git(self.repo, "add", "-A", clock=1_800_000_030)
        git(self.repo, "commit", "-q", "-m", "fix(web): status page typo", clock=1_800_000_030)
        self.web = self.run_cli("next-version", "web").stdout.strip()
        self.manifest("cli", f'[dependencies]\ncore = "2.0.0"\nweb = "{self.web}"\n')
        self.requires(self.web, component="core", on="web")

    def test_each_dependency_is_asked_once_and_tagged_in_order(self):
        code, out, err = self.main("y\ny\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(err.count("[y/N]"), 2, err)
        self.assertIn(f"web/v{self.web} is not released", err)
        self.assertIn("core/v2.0.0 is not released", err)
        head = self.head()
        # web before core: core needs web.
        self.assertEqual(out.splitlines(), [f"created tag web/v{self.web} at {head}",
                                            f"created tag core/v2.0.0 at {head}",
                                            f"created tag cli/v3.0.0 at {head}"])

    def test_a_dependency_released_on_the_way_records_its_own_requirements(self):
        code, _, err = self.main("y\ny\n")
        self.assertEqual(code, 0, err)
        message = git(self.repo, "tag", "--list", "--format=%(contents)", "core/v2.0.0")
        self.assertIn(f"Requires: web/v{self.web}", message)

    def test_saying_no_to_a_later_question_tags_nothing(self):
        before = self.tags()
        code, out, err = self.main("y\nn\n")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("not ready for release", err)
        self.assertEqual(self.tags(), before)


class ConflictingRequirements(_Deps):
    def test_two_versions_of_one_dependency_are_both_checked(self):
        # core -> web X is fine and is visited first; cli -> web 9.0.0 can't be satisfied.
        (self.repo / "components/web/src/fix.txt").write_text("fix\n", encoding="utf-8")
        git(self.repo, "add", "-A", clock=1_800_000_030)
        git(self.repo, "commit", "-q", "-m", "fix(web): status page typo", clock=1_800_000_030)
        web = self.run_cli("next-version", "web").stdout.strip()
        self.manifest("cli", '[dependencies]\ncore = "2.0.0"\nweb = "9.0.0"\n')
        self.requires(web, component="core", on="web")
        err = self.assertRefusedWithoutAsking()
        self.assertIn("cli needs web/v9.0.0", err)


class RequiredTagOnAnotherBranch(_Deps):
    """The required tag exists, but HEAD can't reach it: releasing it now would clash."""

    def setUp(self):
        super().setUp()
        self.requires("2.0.0")
        git(self.repo, "checkout", "-q", "-b", "side")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "chore: elsewhere", clock=1_800_001_000)
        git(self.repo, "tag", "-a", "core/v2.0.0", "-m", "elsewhere")
        self.elsewhere = git(self.repo, "rev-parse", "--short", "HEAD")
        git(self.repo, "checkout", "-q", "main")

    def test_dry_run_warns_that_apply_will_refuse(self):
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn(f"warning: dependency core/v2.0.0 is not released, but a tag with that name already "
                      f"exists on {self.elsewhere} (lightweight, or not reachable from HEAD); --apply will refuse",
                      result.stderr)
        self.assertNotIn("will ask", result.stderr)

    def test_apply_refuses_before_asking(self):
        err = self.assertRefusedWithoutAsking()
        self.assertIn(f"tag core/v2.0.0 already exists on {self.elsewhere}", err)


class Interrupted(_Deps):
    def test_ctrl_c_at_the_prompt_refuses_cleanly(self):
        self.requires("2.0.0")
        before = self.tags()
        code, out, err = self.main("", stdin=_Interrupted())
        self.assertIn("[y/N]", err)  # the interrupt really came at the prompt
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        self.assertIn("not ready for release", err)
        self.assertEqual(self.tags(), before)


class BadManifest(_Deps):
    def test_unknown_dependency_component(self):
        self.requires("1.0.0", on="nope")
        for flags in ((), ("--apply",)):
            with self.subTest(flags=flags):
                result = self.run_cli("release", "cli", *flags)
                self.assertEqual(result.code, 1, result.stderr)
                self.assertIn("unknown component 'nope'", result.stderr)
                self.assertIn("components/cli/lib.toml", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_malformed_manifest(self):
        self.manifest("cli", "[dependencies\n")
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 1, result.stderr)
        self.assertIn("components/cli/lib.toml", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_manifest_only_on_disk_is_ignored(self):  # pitfall 7: HEAD's tree
        (self.repo / "components/cli/lib.toml").write_text('[dependencies]\ncore = "2.0.0"\n', encoding="utf-8")
        result = self.run_cli("release", "cli")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertNotIn("dependency", result.stderr)


if __name__ == "__main__":
    unittest.main()

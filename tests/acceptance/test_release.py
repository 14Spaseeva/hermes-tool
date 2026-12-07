"""Acceptance: `release <component> [--apply]` (spec rule 11, ADRs 0003 and 0005).

Every test gets its own fixture: release changes the repository.
"""

import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import build_fixture, git, isolated_env, run_cli


class _Release(unittest.TestCase):
    scenario = "base"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = build_fixture(self.scenario, Path(tmp.name))

    def release(self, component, *flags):
        return run_cli(self.repo, "release", component, *flags)

    def tags(self):
        return git(self.repo, "tag", "--list").splitlines()

    def head(self, short=True):
        return git(self.repo, "rev-parse", *(["--short"] if short else []), "HEAD")


class DryRunAndApply(_Release):
    def test_dry_run_shows_the_tag_and_changes_nothing(self):
        before = self.tags()
        result = self.release("core")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "would create tag core/v2.0.0 at 53e9dc3 (dry run; use --apply)\n")
        self.assertEqual(self.tags(), before)

    def test_apply_creates_an_annotated_tag_on_head(self):
        result = self.release("core", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "created tag core/v2.0.0 at 53e9dc3\n")
        self.assertEqual(git(self.repo, "cat-file", "-t", "core/v2.0.0"), "tag")
        self.assertEqual(git(self.repo, "rev-parse", "core/v2.0.0^{commit}"), self.head(short=False))

    def test_tag_message_is_the_changelog_with_markdown_headings_intact(self):
        self.release("core", "--apply")
        message = git(self.repo, "tag", "--list", "--format=%(contents)", "core/v2.0.0")
        # git's default "strip" cleanup would delete every line starting with '#'.
        self.assertIn("## core 2.0.0", message)
        self.assertIn("### Breaking changes\n- drop legacy config loader (60d871e)", message)

    def test_warnings_go_to_stderr(self):
        result = self.release("core")
        self.assertIn("ac1e42b", result.stderr)
        self.assertNotIn("Update stuff", result.stdout)


class Idempotent(_Release):
    def test_second_apply_does_nothing(self):
        self.assertEqual(self.release("core", "--apply").code, 0)
        before = self.tags()
        result = self.release("core", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "already released core/v2.0.0 at HEAD (53e9dc3)\n")
        self.assertEqual(self.tags(), before)
        self.assertEqual(run_cli(self.repo, "next-version", "core").stdout, "none\n")

    def test_dry_run_after_release_says_already_released(self):
        self.release("core", "--apply")
        result = self.release("core")
        self.assertEqual((result.code, result.stdout),
                         (0, "already released core/v2.0.0 at HEAD (53e9dc3)\n"))

    def test_other_components_can_still_be_released_on_the_same_commit(self):
        self.release("core", "--apply")
        result = self.release("cli", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, "created tag cli/v3.0.0 at 53e9dc3\n")
        self.assertEqual(sorted(git(self.repo, "tag", "--points-at", "HEAD").splitlines()),
                         ["cli/v3.0.0", "core/v2.0.0"])

    def test_any_release_tag_of_the_component_on_head_counts(self):
        git(self.repo, "tag", "-a", "agent/v0.0.9-beta.1", "-m", "manual")
        result = self.release("agent", "--apply")
        self.assertEqual((result.code, result.stdout),
                         (0, "already released agent/v0.0.9-beta.1 at HEAD (53e9dc3)\n"))

    def test_lightweight_tag_on_head_is_not_a_release_but_blocks_the_name(self):
        git(self.repo, "tag", "core/v2.0.0")  # lightweight: pitfall 1
        result = self.release("core", "--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("core/v2.0.0 already exists", result.stderr)
        self.assertNotIn("fatal:", result.stderr)


class DirtyTree(_Release):
    """ADR 0003: tracked changes refuse, staged or not; untracked files don't count."""

    def assertRefused(self, *flags):
        before = self.tags()
        result = self.release("core", *flags)
        self.assertEqual(result.code, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("uncommitted changes", result.stderr)
        self.assertEqual(self.tags(), before)

    def test_modified_tracked_file_refuses_apply_and_dry_run(self):
        (self.repo / "components" / "core" / "src" / "main.txt").write_text("edited\n")
        self.assertRefused("--apply")
        self.assertRefused()

    def test_staged_change_refuses(self):
        (self.repo / "README.md").write_text("staged\n")
        git(self.repo, "add", "README.md")
        self.assertRefused("--apply")

    def test_deleted_tracked_file_refuses(self):
        (self.repo / "README.md").unlink()
        self.assertRefused("--apply")

    def test_untracked_file_does_not_block(self):
        (self.repo / ".DS_Store").write_text("finder\n")
        (self.repo / "components" / "core" / "new.txt").write_text("untracked\n")
        result = self.release("core", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("core/v2.0.0", self.tags())

    def test_already_released_wins_over_a_dirty_tree(self):  # ADR 0007
        self.release("core", "--apply")
        (self.repo / "README.md").write_text("edited\n")
        result = self.release("core", "--apply")
        self.assertEqual((result.code, result.stdout),
                         (0, "already released core/v2.0.0 at HEAD (53e9dc3)\n"), result.stderr)

    def test_nothing_to_release_wins_over_a_dirty_tree(self):  # ADR 0007
        (self.repo / "README.md").write_text("edited\n")
        result = self.release("web", "--apply")
        self.assertEqual((result.code, result.stdout), (0, "nothing to release for web\n"), result.stderr)

    def test_refusal_names_the_files(self):
        (self.repo / "README.md").write_text("edited\n")
        self.assertIn("README.md", self.release("core").stderr)

    def test_worktree_rename_is_listed_once_by_its_new_name(self):
        # An intent-to-add file makes git report the rename in the Y column (" R new\0old").
        (self.repo / "README.md").rename(self.repo / "README2.md")
        git(self.repo, "add", "--intent-to-add", "README2.md")
        stderr = self.release("core").stderr
        listed = [line.strip() for line in stderr.splitlines() if line.startswith("  ")]
        self.assertEqual(listed, ["README2.md"], stderr)

    def test_staged_rename_is_listed_once_by_its_new_name(self):
        # porcelain -z puts a rename's old path in an extra entry (pitfall 6).
        git(self.repo, "mv", "README.md", "README2.md")
        stderr = self.release("core").stderr
        listed = [line.strip() for line in stderr.splitlines() if line.startswith("  ")]
        self.assertEqual(listed, ["README2.md"], stderr)


class Identity(_Release):
    """Pitfall 12: without a committer identity, say so in our words, before any change."""

    # Append to the isolated env's config list rather than assuming its length.
    _n = int(isolated_env()["GIT_CONFIG_COUNT"])
    NO_IDENTITY = {
        "GIT_AUTHOR_NAME": None, "GIT_AUTHOR_EMAIL": None,
        "GIT_COMMITTER_NAME": None, "GIT_COMMITTER_EMAIL": None,
        "EMAIL": None,
        # Stop git from inventing user@hostname, as many CI images and fresh machines do.
        "GIT_CONFIG_COUNT": str(_n + 1),
        f"GIT_CONFIG_KEY_{_n}": "user.useConfigOnly",
        f"GIT_CONFIG_VALUE_{_n}": "true",
    }

    def test_missing_identity_is_reported_clearly_in_dry_run_and_apply(self):
        before = self.tags()
        for flags in ((), ("--apply",)):
            with self.subTest(flags=flags):
                result = run_cli(self.repo, "release", "core", *flags, env=self.NO_IDENTITY)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn("user.name", result.stderr)
                self.assertNotIn("fatal:", result.stderr)
        self.assertEqual(self.tags(), before)


class NothingToRelease(_Release):
    def test_web_reports_and_exits_zero(self):  # ADR 0005
        before = self.tags()
        for flags in ((), ("--apply",)):
            with self.subTest(flags=flags):
                result = self.release("web", *flags)
                self.assertEqual((result.code, result.stdout), (0, "nothing to release for web\n"))
        self.assertEqual(self.tags(), before)

    def test_unknown_component(self):
        result = self.release("nope", "--apply")
        self.assertEqual((result.code, result.stdout), (2, ""))


class OnHotfix(_Release):
    scenario = "hotfix"

    def test_patch_release_on_the_maintenance_branch(self):
        result = self.release("core", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(git(self.repo, "rev-parse", "core/v1.4.1^{commit}"), self.head(short=False))
        self.assertEqual(git(self.repo, "branch", "--show-current"), "release/core-1.x")

    def test_version_tag_existing_on_another_branch_is_refused(self):
        # A breaking change on the 1.x branch would need 2.0.0, which main already released.
        (self.repo / "components" / "core" / "src" / "yaml.txt").write_text("v2 parser\n")
        git(self.repo, "commit", "-q", "-am", "feat(core)!: new parser")
        main_commit = git(self.repo, "rev-parse", "--short", "core/v2.0.0^{commit}")
        before = self.tags()
        result = self.release("core", "--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn(f"core/v2.0.0 already exists on {main_commit}", result.stderr)
        self.assertNotIn("fatal:", result.stderr)
        self.assertEqual(self.tags(), before)


class OnPrerelease(_Release):
    scenario = "prerelease"

    def test_finalises_the_release_candidates(self):
        result = self.release("core", "--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stdout, f"created tag core/v2.0.0 at {self.head()}\n")
        self.assertEqual(run_cli(self.repo, "next-version", "core").stdout, "none\n")

    def test_tag_message_has_the_changes_since_the_last_final_release(self):  # ADR 0008
        self.assertEqual(self.release("core", "--apply").code, 0)
        message = git(self.repo, "tag", "-l", "--format=%(contents)", "core/v2.0.0")
        self.assertIn("- drop legacy config loader (60d871e)", message)
        self.assertIn("- final polish before 2.0.0", message)


if __name__ == "__main__":
    unittest.main()

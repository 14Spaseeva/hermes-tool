"""Git history edge cases for version resolution: one test per pitfall in AGENTS.md.

Observable behaviour only: each test runs the CLI and checks stdout, stderr and the exit code.
"""

import tempfile
import unittest
from pathlib import Path

from hermes.git import SubprocessGit
from tests.support.gitenv import RepoBuilder, build_fixture, git, run_cli


class _GitCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def base(self) -> RepoBuilder:
        """A private copy of the base fixture, ready for extra commits and tags."""
        return RepoBuilder(build_fixture("base", self.tmp), init=False)

    def fresh(self) -> RepoBuilder:
        return RepoBuilder(self.tmp / "repo")

    def assertNext(self, repo, component, expected, cwd=None):
        result = run_cli(cwd or repo.path, "next-version", component)
        self.assertEqual((result.code, result.stdout), (0, f"{expected}\n"), result.stderr)
        return result


class Tags(_GitCase):
    def test_lightweight_tag_is_not_a_release(self):  # pitfall 1
        repo = self.base()
        repo.tag("core/v9.0.0", annotated=False)
        self.assertNext(repo, "core", "2.0.0")

    def test_tags_that_are_not_semver_are_skipped(self):  # pitfall 3
        repo = self.base()
        for name in ("core/vnext", "core/v1.2", "core/v01.0.0", "core/v3.0.0+build", "core/latest"):
            repo.tag(name)
        self.assertNext(repo, "core", "2.0.0")

    def test_odd_characters_in_a_tag_name_do_not_crash(self):  # pitfall 3
        repo = self.base()
        # U+2028 is a valid ref character and a line separator for str.splitlines().
        repo.tag("core/v5.0.0 x")
        self.assertNext(repo, "core", "2.0.0")

    def test_tags_of_several_components_on_one_commit(self):
        repo = self.base()
        repo.tag("core/v2.0.0")
        repo.tag("cli/v3.0.0")
        self.assertNext(repo, "core", "none")
        self.assertNext(repo, "cli", "none")
        self.assertNext(repo, "agent", "0.1.0")

    def test_release_and_its_candidate_on_the_same_commit(self):  # ADR 0002
        repo = self.fresh()
        repo.commit("chore: init", "components/core/a.txt")
        repo.tag("core/v1.0.0-rc.1")
        repo.tag("core/v1.0.0")
        repo.commit("fix: x", "components/core/a.txt")
        # rc.1 as current would finalise to 1.0.0; 1.0.0 as current gives 1.0.1.
        self.assertNext(repo, "core", "1.0.1")

    def test_annotated_tag_on_a_tree_is_skipped(self):  # pitfall 3
        repo = self.base()
        repo.git("tag", "-a", "core/v9.0.0", "-m", "not a commit", "HEAD^{tree}")
        self.assertNext(repo, "core", "2.0.0")

    def test_tag_of_a_tag_is_peeled_to_its_commit(self):
        repo = self.fresh()
        repo.commit("chore: init", "components/core/a.txt")
        repo.tag("inner")
        repo.git("tag", "-a", "core/v1.0.0", "-m", "points at a tag object", "inner")
        repo.commit("fix: x", "components/core/a.txt")
        self.assertNext(repo, "core", "1.0.1")

    def test_adapter_reports_the_commit_behind_a_tag_of_a_tag(self):
        # git peels inside `A..HEAD` by itself, so the CLI test above can't see this; release
        # (S4) compares these hashes with HEAD, so the adapter must return the commit.
        repo = self.fresh()
        repo.commit("chore: init", "components/core/a.txt")
        repo.tag("inner")
        repo.git("tag", "-a", "core/v1.0.0", "-m", "points at a tag object", "inner")
        tags = SubprocessGit(repo.path).annotated_tags("core")
        self.assertEqual([(t.name, t.commit) for t in tags],
                         [("core/v1.0.0", repo.git("rev-parse", "HEAD"))])

    def test_tag_on_another_branch_is_not_reachable(self):  # pitfall 2
        repo = self.fresh()
        repo.commit("chore: init", "components/core/a.txt")
        repo.tag("core/v1.0.0")
        repo.git("switch", "-q", "-c", "next")
        repo.commit("feat!: big", "components/core/a.txt")
        repo.tag("core/v2.0.0")
        repo.git("switch", "-q", "main")
        repo.commit("fix: small", "components/core/a.txt")
        self.assertNext(repo, "core", "1.0.1")

    def test_hotfix_merged_back_is_not_released_again(self):  # pitfall 5
        # The hotfix is older than core/v2.0.0's commit, so it falls inside v2.0.0..HEAD;
        # core/v1.0.1 being reachable is what says it has shipped.
        repo = self.fresh()
        repo.commit("chore: init", "components/core/a.txt")
        repo.tag("core/v1.0.0")
        repo.git("switch", "-q", "-c", "release/core-1.x")
        repo.git("switch", "-q", "main")
        repo.commit("feat!: big", "components/core/b.txt")
        repo.tag("core/v2.0.0")
        repo.git("switch", "-q", "release/core-1.x")
        repo.commit("fix: cve", "components/core/a.txt")
        repo.tag("core/v1.0.1")
        repo.git("switch", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "release/core-1.x", "-m", "Merge release/core-1.x")
        self.assertNext(repo, "core", "none")
        repo.commit("fix: after merge", "components/core/b.txt")
        self.assertNext(repo, "core", "2.0.1")
        changelog = run_cli(repo.path, "changelog", "core")
        self.assertNotIn("cve", changelog.stdout)

    def test_candidate_without_new_commits_is_not_finalised(self):  # ADR 0008
        # The changelog counts from 1.0.0, but whether to release counts from the candidate.
        repo = self.fresh()
        repo.commit("chore: init", "components/core/a.txt", "components/web/w.txt")
        repo.tag("core/v1.0.0")
        repo.commit("feat!: big", "components/core/a.txt")
        repo.tag("core/v2.0.0-rc.1")
        repo.commit("fix: web only", "components/web/w.txt")
        self.assertNext(repo, "core", "none")
        repo.commit("fix: core", "components/core/a.txt")
        self.assertNext(repo, "core", "2.0.0")
        changelog = run_cli(repo.path, "changelog", "core").stdout
        self.assertIn("- big (", changelog)
        self.assertIn("- core (", changelog)


class Paths(_GitCase):
    def test_component_prefix_does_not_leak(self):  # pitfall 4
        repo = self.fresh()
        repo.commit("chore: init", "components/core/a.txt", "components/core-utils/b.txt")
        repo.tag("core/v1.0.0")
        repo.tag("core-utils/v5.0.0")
        repo.commit("feat: utils only", "components/core-utils/b.txt")
        repo.commit("fix: core only", "components/core/a.txt")
        self.assertNext(repo, "core", "1.0.1")
        self.assertNext(repo, "core-utils", "5.1.0")

    def test_empty_commit_and_commit_outside_components_belong_to_no_component(self):
        repo = self.fresh()
        repo.commit("chore: init", "components/core/a.txt")
        repo.tag("core/v1.0.0")
        repo.commit("feat: touches nothing")
        repo.commit("feat: root readme", "README.md")
        result = self.assertNext(repo, "core", "none")
        self.assertEqual(result.stderr, "")

    def test_component_deleted_at_head_is_unknown_even_if_on_disk(self):  # pitfall 7
        repo = self.base()
        repo.git("rm", "-r", "-q", "components/web")
        repo.commit("chore: remove web")
        (repo.path / "components" / "web").mkdir()
        (repo.path / "components" / "web" / "leftover.txt").write_text("untracked\n")
        (repo.path / "components" / "ghost").mkdir()
        (repo.path / "components" / "ghost" / "x.txt").write_text("untracked\n")
        for component in ("web", "ghost"):
            with self.subTest(component):
                result = run_cli(repo.path, "next-version", component)
                self.assertEqual(result.code, 2)
                self.assertIn(f"unknown component '{component}'", result.stderr)


class Merges(_GitCase):
    def setUp(self):
        super().setUp()
        self.repo = self.fresh()
        self.repo.commit("chore: init", "components/core/a.txt", "components/web/w.txt")
        self.repo.tag("core/v1.0.0")

    def test_feature_merged_with_no_ff_bumps_without_a_merge_warning(self):  # pitfall 5
        repo = self.repo
        repo.git("switch", "-q", "-c", "side")
        repo.commit("feat(core): from side", "components/core/side.txt")
        repo.git("switch", "-q", "main")
        repo.commit("chore(web): meanwhile", "components/web/w.txt")
        repo.git("merge", "-q", "--no-ff", "side", "-m", "Merge branch 'side'")
        result = self.assertNext(repo, "core", "1.1.0")
        self.assertEqual(result.stderr, "", "merge commits must not be reported as non-conventional")
        changelog = run_cli(repo.path, "changelog", "core")
        self.assertEqual(changelog.stdout.count("from side"), 1, changelog.stdout)
        self.assertNotIn("Merge", changelog.stdout)

    def test_side_change_discarded_by_the_merge_still_counts(self):  # pitfall 5
        # The merge keeps main's tree, so default history simplification would hide the side
        # commit; --full-history keeps it. It is in HEAD's history and touched core.
        repo = self.repo
        repo.git("switch", "-q", "-c", "side")
        repo.commit("feat(core): reverted in merge", "components/core/a.txt")
        repo.git("switch", "-q", "main")
        repo.commit("chore(web): meanwhile", "components/web/w.txt")
        repo.git("merge", "-q", "-s", "ours", "side", "-m", "Merge branch 'side'")
        self.assertNext(repo, "core", "1.1.0")


class Checkout(_GitCase):
    def test_run_from_a_subdirectory(self):  # pitfall 4
        repo = self.base()
        self.assertNext(repo, "core", "2.0.0", cwd=repo.path / "components" / "core" / "src")

    def test_detached_head(self):  # pitfall 11
        repo = self.base()
        repo.git("checkout", "-q", "--detach", "HEAD")
        self.assertNext(repo, "core", "2.0.0")

    def test_detached_at_a_release_tag(self):
        repo = self.base()
        repo.git("checkout", "-q", "--detach", "core/v1.4.0")
        self.assertNext(repo, "core", "none")
        self.assertEqual(run_cli(repo.path, "next-version", "agent").code, 2)

    def test_shallow_clone_is_refused(self):  # pitfall 10
        source = self.base()
        clone = self.tmp / "shallow"
        git(self.tmp, "clone", "-q", "--depth", "1", source.path.as_uri(), str(clone))
        result = run_cli(clone, "next-version", "core")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("shallow", result.stderr)

    def test_git_missing_from_path_is_a_failure_not_a_usage_error(self):  # exit-code rule 8
        repo = self.base()
        result = run_cli(repo.path, "next-version", "core", env={"PATH": str(self.tmp / "no-git")})
        self.assertEqual(result.code, 1, result.stderr)
        self.assertIn("git not found", result.stderr)
        self.assertNotIn("not a git repository", result.stderr)

    def test_orphan_branch_without_commits_is_empty(self):
        repo = self.base()
        repo.git("checkout", "-q", "--orphan", "fresh")
        result = run_cli(repo.path, "next-version", "core")
        self.assertEqual(result.code, 2)
        self.assertIn("no commits", result.stderr)

    def test_unresolvable_head_is_a_failure_not_empty(self):
        repo = self.base()
        # HEAD names a branch whose ref file holds garbage: broken, not empty.
        (repo.path / ".git" / "refs" / "heads" / "main").write_text("not-a-hash\n")
        result = run_cli(repo.path, "next-version", "core")
        self.assertEqual(result.code, 1, result.stderr)
        self.assertNotIn("no commits", result.stderr)

    def test_repository_without_commits(self):
        repo = self.fresh()
        result = run_cli(repo.path, "next-version", "core")
        self.assertEqual(result.code, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("no commits", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class Messages(_GitCase):
    def setUp(self):
        super().setUp()
        self.repo = self.fresh()
        self.repo.commit("chore: init", "components/core/a.txt")
        self.repo.tag("core/v1.0.0")

    def test_crlf_message_with_hyphenated_breaking_footer(self):  # pitfall 6
        self.repo.commit("fix: x\r\n\r\nBREAKING-CHANGE: y\r\n", "components/core/a.txt")
        self.assertNext(self.repo, "core", "2.0.0")

    def test_breaking_footer_after_a_multi_paragraph_body(self):  # pitfall 6: %B, not %s
        self.repo.commit("refactor: x\n\nfirst\n\nsecond\n\nBREAKING CHANGE: y", "components/core/a.txt")
        self.assertNext(self.repo, "core", "2.0.0")

    def test_non_ascii_survives_into_the_warning(self):  # pitfall 6
        self.repo.commit("Ünïcödé stüff ☕", "components/core/a.txt")
        result = self.assertNext(self.repo, "core", "none")
        self.assertIn("Ünïcödé stüff ☕", result.stderr)


class FilesAtHead(_GitCase):
    """Dependency manifests come from HEAD's tree, like components (pitfall 7, ADR 0010)."""

    def setUp(self):
        super().setUp()
        self.repo = self.fresh()
        (self.repo.path / "components/cli").mkdir(parents=True)
        # newline="\n": on Windows the default would commit CRLF, and read_at_head returns exact bytes.
        (self.repo.path / "components/cli/lib.toml").write_text(
            '[dependencies]\ncore = "1.0.0"\n', encoding="utf-8", newline="\n")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "chore: add manifest")

    def test_reads_the_committed_file_not_the_disk(self):
        (self.repo.path / "components/cli/lib.toml").write_text('[dependencies]\ncore = "9.9.9"\n', encoding="utf-8")
        text = SubprocessGit(self.repo.path).read_at_head("components/cli/lib.toml")
        self.assertEqual(text, '[dependencies]\ncore = "1.0.0"\n')

    def test_missing_file_is_none(self):
        git = SubprocessGit(self.repo.path)
        self.assertIsNone(git.read_at_head("components/core/lib.toml"))
        self.assertIsNone(git.read_at_head("components/cli"))  # a directory is not a file

    def test_uncommitted_file_is_none(self):
        (self.repo.path / "components/core").mkdir(parents=True)
        (self.repo.path / "components/core/lib.toml").write_text("", encoding="utf-8")
        self.assertIsNone(SubprocessGit(self.repo.path).read_at_head("components/core/lib.toml"))


if __name__ == "__main__":
    unittest.main()

import unittest

from hermes.core.commits import RawCommit
from hermes.core.semver import SemVer
from hermes.core.versioning import TagRef, current_release, plan_release, releases, with_changes


class CurrentRelease(unittest.TestCase):
    def test_no_tags_means_none(self):
        self.assertIsNone(current_release("core", []))

    def test_highest_semver_wins_not_the_input_order(self):
        tags = [TagRef("core/v1.10.0", "c1"), TagRef("core/v1.9.0", "c2"), TagRef("core/v1.2.0", "c3")]
        self.assertEqual(current_release("core", tags), (SemVer(1, 10, 0), "c1"))

    def test_release_beats_its_own_release_candidate(self):
        tags = [TagRef("core/v1.0.0-rc.1", "same"), TagRef("core/v1.0.0", "same")]
        self.assertEqual(current_release("core", tags)[0], SemVer(1, 0, 0))

    def test_ignores_other_components_and_bad_names(self):
        tags = [TagRef("core-utils/v9.0.0", "x"), TagRef("core/vnext", "x"),
                TagRef("core/v1.2", "x"), TagRef("core/1.0.0", "x"), TagRef("core/v01.0.0", "x"),
                TagRef("core/v1.1.0", "good")]
        self.assertEqual(current_release("core", tags), (SemVer(1, 1, 0), "good"))


class Releases(unittest.TestCase):
    def test_every_release_and_prerelease_of_the_component_only(self):
        # The commit range excludes all of these, so a bad name here would hide commits.
        tags = [TagRef("core/v2.0.0", "c1"), TagRef("core/v1.4.1", "c2"),
                TagRef("core/v2.1.0-rc.1", "c3"), TagRef("core-utils/v1.0.0", "x"),
                TagRef("core/vnext", "x")]
        self.assertEqual(releases("core", tags), [
            (SemVer(2, 0, 0), "c1"), (SemVer(1, 4, 1), "c2"), (SemVer.parse("2.1.0-rc.1"), "c3"),
        ])


class PlanRelease(unittest.TestCase):
    def test_biggest_bump_wins(self):
        plan = plan_release(SemVer(1, 4, 0), [
            RawCommit("a1", "fix: one"),
            RawCommit("a2", "refactor: two\n\nBREAKING CHANGE: gone"),
            RawCommit("a3", "feat: three"),
        ])
        self.assertEqual(plan.next, SemVer(2, 0, 0))

    def test_only_docs_and_chore_needs_no_release(self):
        plan = plan_release(SemVer(1, 1, 0), [RawCommit("b1", "docs: x"), RawCommit("b2", "chore: y")])
        self.assertIsNone(plan.next)

    def test_no_commits_needs_no_release(self):
        self.assertIsNone(plan_release(SemVer(1, 1, 0), []).next)

    def test_non_conventional_commits_are_skipped_and_reported(self):
        plan = plan_release(SemVer(1, 0, 0), [RawCommit("c1", "Update stuff\n\nmore"), RawCommit("c2", "fix: y")])
        self.assertEqual(plan.next, SemVer(1, 0, 1))
        self.assertEqual([(s.short_hash, s.subject) for s in plan.skipped], [("c1", "Update stuff")])
        self.assertEqual([c.short_hash for c in plan.commits], ["c2"])


class WithChanges(unittest.TestCase):
    def test_keeps_the_version_and_lists_the_wider_range(self):  # ADR 0008
        narrow = plan_release(SemVer.parse("2.0.0-rc.1"), [RawCommit("n1", "fix: late")])
        wide = with_changes(narrow, [RawCommit("n1", "fix: late"), RawCommit("w1", "feat!: big"),
                                     RawCommit("w2", "Update stuff")])
        self.assertEqual((wide.current, wide.next), (narrow.current, SemVer(2, 0, 0)))
        self.assertEqual([c.short_hash for c in wide.commits], ["n1", "w1"])
        self.assertEqual([s.short_hash for s in wide.skipped], ["w2"])


if __name__ == "__main__":
    unittest.main()

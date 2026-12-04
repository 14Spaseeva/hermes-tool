import unittest

from hermes.core.changelog import render
from hermes.core.commits import RawCommit
from hermes.core.semver import SemVer
from hermes.core.versioning import plan_release


def changelog(*messages, current=SemVer(1, 0, 0)):
    commits = [RawCommit(f"h{i}", m) for i, m in enumerate(messages)]
    return render("core", plan_release(current, commits))


class Render(unittest.TestCase):
    def test_sections_in_fixed_order_and_entries_in_input_order(self):
        self.assertEqual(
            changelog("fix: f1", "feat: a1", "fix: f2", "feat!: b1", "feat: a2"),
            "## core 2.0.0\n\n"
            "### Breaking changes\n- b1 (h3)\n\n"
            "### Features\n- a1 (h1)\n- a2 (h4)\n\n"
            "### Fixes\n- f1 (h0)\n- f2 (h2)\n",
        )

    def test_empty_sections_are_left_out(self):
        self.assertEqual(changelog("fix: only"), "## core 1.0.1\n\n### Fixes\n- only (h0)\n")

    def test_other_types_appear_only_when_breaking(self):
        out = changelog("docs: readme", "chore: deps", "refactor: x\n\nBREAKING CHANGE: y", "perf: faster")
        self.assertEqual(out, "## core 2.0.0\n\n### Breaking changes\n- x (h2)\n")

    def test_breaking_fix_is_listed_once(self):
        out = changelog("fix!: changed default")
        self.assertEqual(out.count("changed default"), 1)
        self.assertNotIn("### Fixes", out)

    def test_skipped_commits_are_not_listed(self):
        self.assertNotIn("Update stuff", changelog("Update stuff", "fix: real"))

    def test_descriptions_are_copied_verbatim_not_escaped(self):
        # ADR 0004: the entry is the commit's description. Escaping would mangle `code`,
        # which authors use on purpose; this records that choice.
        out = changelog("fix: handle `*_[x](y)` and <b>")
        self.assertIn("- handle `*_[x](y)` and <b> (h0)\n", out)

    def test_nothing_to_release_is_an_error_for_the_caller(self):
        with self.assertRaises(ValueError):
            changelog("docs: only")


if __name__ == "__main__":
    unittest.main()

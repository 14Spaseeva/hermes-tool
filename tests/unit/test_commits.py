import unittest

from hermes.core.commits import RawCommit, parse_commit
from hermes.core.semver import Bump


def parse(message: str):
    return parse_commit(RawCommit("abc1234", message))


class Header(unittest.TestCase):
    def test_valid_headers(self):
        cases = {
            "fix(core): retry on HTTP 503": ("fix", "core", "retry on HTTP 503", False),
            "fix: normalize path separators": ("fix", None, "normalize path separators", False),
            "feat(cli)!: rename --out to --output": ("feat", "cli", "rename --out to --output", True),
            "feat!: drop python 2": ("feat", None, "drop python 2", True),
            "docs(web): update README": ("docs", "web", "update README", False),
            # The spec says types are case-insensitive; we normalise to lower case.
            "Feat(core): shout": ("feat", "core", "shout", False),
            "fix(a-b_c.d): odd scope": ("fix", "a-b_c.d", "odd scope", False),
        }
        for message, (type_, scope, description, breaking) in cases.items():
            with self.subTest(message):
                commit = parse(message)
                self.assertIsNotNone(commit)
                self.assertEqual(
                    (commit.type, commit.scope, commit.description, commit.breaking),
                    (type_, scope, description, breaking),
                )

    def test_not_conventional(self):
        for message in ("Update stuff", "", "feat:", "feat: ", "feat:no space", "feat (core): x",
                        "feat(core) : x", "feat(): empty scope", "(core): no type",
                        "Merge pull request #1 from x/y", "feat(core)!:x", "fix!!: twice"):
            with self.subTest(message=message):
                self.assertIsNone(parse(message))


class BreakingFooter(unittest.TestCase):
    def test_breaking_change_footer(self):
        commit = parse("refactor(core): drop legacy config loader\n\n"
                       "The INI loader has been deprecated since 1.2.\n\n"
                       "BREAKING CHANGE: legacy INI configuration files are no longer read.\n")
        self.assertTrue(commit.breaking)
        self.assertEqual(commit.description, "drop legacy config loader")

    def test_hyphenated_footer_is_the_same(self):
        self.assertTrue(parse("fix: x\n\nBREAKING-CHANGE: y").breaking)

    def test_crlf_message(self):
        commit = parse("fix: x\r\n\r\nBREAKING CHANGE: y\r\n")
        self.assertTrue(commit.breaking)
        self.assertEqual(commit.description, "x")

    def test_footer_token_must_be_upper_case_and_start_a_line(self):
        self.assertFalse(parse("fix: x\n\nbreaking change: y").breaking)
        self.assertFalse(parse("fix: x\n\nThis is not a BREAKING CHANGE: really").breaking)

    def test_footer_in_the_header_does_not_count(self):
        self.assertFalse(parse("fix: mention BREAKING CHANGE: in text").breaking)


class BumpLevel(unittest.TestCase):
    def test_bump_per_commit(self):
        cases = {
            "feat: a": Bump.MINOR,
            "fix: a": Bump.PATCH,
            "docs: a": Bump.NONE,
            "chore(web): a": Bump.NONE,
            "refactor: a\n\nBREAKING CHANGE: b": Bump.MAJOR,
            "docs!: a": Bump.MAJOR,
            "perf: a": Bump.NONE,
        }
        for message, expected in cases.items():
            with self.subTest(message):
                self.assertEqual(parse(message).bump, expected)


if __name__ == "__main__":
    unittest.main()

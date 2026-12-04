import unittest

from hermes.core.semver import Bump, SemVer


class Parse(unittest.TestCase):
    def test_valid(self):
        cases = {
            "0.0.0": (0, 0, 0, ()),
            "1.4.0": (1, 4, 0, ()),
            "10.20.30": (10, 20, 30, ()),
            "2.0.0-rc.10": (2, 0, 0, ("rc", 10)),
            "1.0.0-alpha-1.0a": (1, 0, 0, ("alpha-1", "0a")),
            "1.0.0-0.3.7": (1, 0, 0, (0, 3, 7)),
        }
        for text, (major, minor, patch, pre) in cases.items():
            with self.subTest(text):
                self.assertEqual(SemVer.parse(text), SemVer(major, minor, patch, pre))

    def test_invalid_returns_none(self):
        # Tags with these names exist in the wild; they must be skipped, not crash the tool.
        for text in ("", "1.2", "1.2.3.4", "v1.2.3", "01.0.0", "1.02.0", "1.0.0-01",
                     "1.0.0-", "1.0.0-rc..1", "1.0.0+build", "next", "\u0661.0.0", " 1.0.0", "1.0.0\n"):
            with self.subTest(text=text):
                self.assertIsNone(SemVer.parse(text))

    def test_str_round_trips(self):
        for text in ("0.1.0", "2.0.0-rc.10", "1.0.0-alpha.beta.1"):
            with self.subTest(text):
                self.assertEqual(str(SemVer.parse(text)), text)


class Precedence(unittest.TestCase):
    def test_semver_spec_example_order(self):
        # semver.org, item 11, plus rc.2 < rc.10 (numeric, not lexical).
        ordered = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                   "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0-rc.2",
                   "1.0.0-rc.10", "1.0.0", "1.0.1", "1.1.0", "2.0.0"]
        versions = [SemVer.parse(v) for v in ordered]
        self.assertEqual(sorted(reversed(versions)), versions)

    def test_max_picks_rc10_over_rc9(self):
        versions = [SemVer.parse(f"2.0.0-rc.{i}") for i in range(1, 11)]
        self.assertEqual(str(max(versions)), "2.0.0-rc.10")


class BumpFromRelease(unittest.TestCase):
    def test_table(self):
        cases = [
            ("1.4.0", Bump.MAJOR, "2.0.0"),
            ("1.4.0", Bump.MINOR, "1.5.0"),
            ("1.4.0", Bump.PATCH, "1.4.1"),
            ("2.0.1", Bump.MAJOR, "3.0.0"),
            # Below 1.0.0 the same rules apply (spec rule 7).
            ("0.0.0", Bump.MINOR, "0.1.0"),
            ("0.3.2", Bump.MAJOR, "1.0.0"),
            ("0.3.2", Bump.PATCH, "0.3.3"),
        ]
        for current, bump, expected in cases:
            with self.subTest(f"{current} + {bump.name}"):
                self.assertEqual(str(SemVer.parse(current).bump(bump)), expected)

    def test_none_is_rejected(self):
        with self.assertRaises(ValueError):
            SemVer.parse("1.0.0").bump(Bump.NONE)


class BumpFromPrerelease(unittest.TestCase):
    """ADR 0006: finalise the prerelease when the bump fits inside its target."""

    def test_table(self):
        cases = [
            ("2.0.0-rc.10", Bump.PATCH, "2.0.0"),
            ("2.0.0-rc.10", Bump.MINOR, "2.0.0"),
            ("2.0.0-rc.1", Bump.MAJOR, "2.0.0"),
            ("1.0.0-rc.1", Bump.MAJOR, "1.0.0"),
            ("1.2.0-rc.1", Bump.MINOR, "1.2.0"),
            ("1.2.0-rc.1", Bump.MAJOR, "2.0.0"),
            ("1.2.3-rc.1", Bump.PATCH, "1.2.3"),
            ("1.2.3-rc.1", Bump.MINOR, "1.3.0"),
            ("1.2.3-rc.1", Bump.MAJOR, "2.0.0"),
            # 0.0.0 means "never released", so a 0.0.0 prerelease is never finalised to it.
            ("0.0.0-rc.1", Bump.PATCH, "0.0.1"),
            ("0.0.0-rc.1", Bump.MINOR, "0.1.0"),
            ("0.0.0-rc.1", Bump.MAJOR, "1.0.0"),
        ]
        for current, bump, expected in cases:
            with self.subTest(f"{current} + {bump.name}"):
                self.assertEqual(str(SemVer.parse(current).bump(bump)), expected)


if __name__ == "__main__":
    unittest.main()

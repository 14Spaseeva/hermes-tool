"""Acceptance: the tool's own version and release (README "Install", CI package job).

hermes releases itself as GitHub Releases on a vX.Y.Z tag. These tests keep the version, the
tag check that guards publishing, and the README's download link in step.
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import hermes
from tests.support.gitenv import REPO_ROOT, _bash, run_cli

CHECK_TAG = REPO_ROOT / "scripts" / "check-release-tag.sh"
DEV_VERSION = REPO_ROOT / "scripts" / "dev-version.sh"


class Version(unittest.TestCase):
    def test_version_is_semver(self):
        self.assertRegex(hermes.__version__, r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")

    def test_cli_prints_its_version_outside_any_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_cli(Path(tmp), "--version")
        self.assertEqual((result.code, result.stdout), (0, f"hermes {hermes.__version__}\n"))

    def test_pyproject_takes_the_version_from_the_package(self):
        # One place to bump: pyproject.toml must not carry its own copy.
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('dynamic = ["version"]', pyproject)
        self.assertIn('version = { attr = "hermes.__version__" }', pyproject)
        self.assertIsNone(re.search(r'(?m)^version\s*=\s*"', pyproject))


class ReleaseTagCheck(unittest.TestCase):
    """scripts/check-release-tag.sh decides whether CI may publish a Release."""

    def check(self, tag):
        return subprocess.run([_bash(), CHECK_TAG.as_posix(), tag], capture_output=True, text=True)

    def test_matching_tag_passes(self):
        result = self.check(f"v{hermes.__version__}")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_other_tags_are_refused(self):
        for tag in ("v9.9.9", hermes.__version__, f"core/v{hermes.__version__}",
                    f"v{hermes.__version__}-rc.1", ""):
            with self.subTest(tag=tag):
                result = self.check(tag)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(hermes.__version__, result.stderr)


class DevVersion(unittest.TestCase):
    """scripts/dev-version.sh names the dev build CI publishes as a container image.

    The next minor after the last release, with the build number as a numeric prerelease
    identifier, so semver orders dev.10 after dev.9.
    """

    def dev_version(self, *args):
        return subprocess.run([_bash(), DEV_VERSION.as_posix(), *args], capture_output=True, text=True)

    def test_next_minor_with_the_build_number(self):
        major, minor, _ = (int(part) for part in hermes.__version__.split("."))
        result = self.dev_version("42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"{major}.{minor + 1}.0-dev.42\n")

    def test_bad_build_numbers_are_refused(self):
        for bad in ("", "abc", "07", "-1", "1.2"):
            with self.subTest(build=bad):
                result = self.dev_version(bad)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertIn("build number", result.stderr)

    def test_missing_build_number_is_refused(self):
        result = self.dev_version()
        self.assertEqual((result.returncode, result.stdout), (1, ""))


class ReadmeDownload(unittest.TestCase):
    def test_readme_links_the_wheel_of_the_current_version(self):
        version = hermes.__version__
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(
            f"https://github.com/14Spaseeva/hermes-tool/releases/download/v{version}/"
            f"hermes_release-{version}-py3-none-any.whl",
            readme,
        )

    def test_readme_explains_how_to_get_the_latest_release(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("releases/latest", readme)


if __name__ == "__main__":
    unittest.main()

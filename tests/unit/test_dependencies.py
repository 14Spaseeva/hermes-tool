import unittest

from hermes.core.dependencies import ManifestError, is_released, parse_manifest
from hermes.core.semver import SemVer
from hermes.core.versioning import TagRef


class ParseManifest(unittest.TestCase):
    def test_dependencies_map_component_to_required_version(self):
        text = '[dependencies]\ncore = "2.0.0"\nweb = "1.0.0-rc.1"\n'
        self.assertEqual(parse_manifest(text), {"core": SemVer(2, 0, 0), "web": SemVer(1, 0, 0, ("rc", 1))})

    def test_empty_file_or_missing_section_means_no_dependencies(self):
        self.assertEqual(parse_manifest(""), {})
        self.assertEqual(parse_manifest('[package]\nname = "cli"\n'), {})

    def test_bad_toml_is_a_manifest_error(self):
        with self.assertRaisesRegex(ManifestError, "TOML"):
            parse_manifest("[dependencies\ncore = 2")

    def test_version_must_be_a_string(self):
        with self.assertRaisesRegex(ManifestError, "core"):
            parse_manifest("[dependencies]\ncore = 2\n")

    def test_version_must_be_strict_semver(self):
        for bad in ("v2.0.0", "2.0", "^2.0.0", "2.0.0+build"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ManifestError, "core"):
                parse_manifest(f'[dependencies]\ncore = "{bad}"\n')

    def test_dependencies_must_be_a_table(self):
        with self.assertRaises(ManifestError):
            parse_manifest('dependencies = "core"\n')


class IsReleased(unittest.TestCase):
    def test_exact_release_tag_counts(self):
        tags = [TagRef("core/v1.4.0", "a"), TagRef("core/v2.0.0", "b")]
        self.assertTrue(is_released("core", SemVer(2, 0, 0), tags))

    def test_other_version_does_not_count(self):
        tags = [TagRef("core/v1.4.0", "a"), TagRef("core/v2.1.0", "b")]
        self.assertFalse(is_released("core", SemVer(2, 0, 0), tags))

    def test_prerelease_is_not_the_release(self):
        tags = [TagRef("core/v2.0.0-rc.1", "a")]
        self.assertFalse(is_released("core", SemVer(2, 0, 0), tags))

    def test_other_components_tags_do_not_count(self):
        tags = [TagRef("core-utils/v2.0.0", "a")]
        self.assertFalse(is_released("core", SemVer(2, 0, 0), tags))

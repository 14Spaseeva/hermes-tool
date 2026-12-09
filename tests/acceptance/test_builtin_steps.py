"""Acceptance: optional built-in steps and package steps (S10, ADR 0009, proposal 0001).

- `hermes/changelog-file` writes the changelog into the component and commits it (and can
  undo its own commit);
- `hermes/push-tag` pushes the tag (and the branch) to a remote: a local bare repository here;
- `hermes/github-release` runs `gh`: a fake `gh` on PATH here, which logs its arguments;
- `uses = "<owner>/<name>"` loads a step from an installed package (entry point `hermes.steps`).
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support.gitenv import REPO_ROOT, build_fixture, git, run_cli

_FAKE_GH = """#!/usr/bin/env bash
# A stand-in for the GitHub CLI: logs each call; `release view` finds only what was created.
echo "$*" >> "$GH_LOG"
if [ "$1 $2" = "release view" ]; then
  grep -qx "created $3" "$GH_LOG" || { echo "release not found" >&2; exit 1; }
  exit 0
fi
if [ "$1 $2" = "release create" ]; then
  for arg in "$@"; do
    if [ -n "${next:-}" ]; then cp "$arg" "$GH_NOTES"; next=; fi
    [ "$arg" = "--notes-file" ] && next=1
  done
  echo "created $3" >> "$GH_LOG"
  echo "https://github.example/acme/repo/releases/tag/$3"
  exit 0
fi
exit 2
"""

_PLUGIN = '''
from dataclasses import dataclass, field

from hermes.pipeline import BaseStep, StepResult


@dataclass
class Sbom(BaseStep):
    settings: dict = field(default_factory=dict)

    def preview(self, ctx):
        return StepResult(f"would write a {self.settings['format']} SBOM for {ctx.tag}")

    def run(self, ctx):
        return StepResult(f"wrote a {self.settings['format']} SBOM for {ctx.tag}", {"file": "sbom.json"})


def make(spec):
    return Sbom(name=spec.name, stage=spec.stage, before=spec.before, after=spec.after,
                irreversible=spec.irreversible, always=spec.always, settings=dict(spec.settings))
'''


class _Steps(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.repo = build_fixture("base", self.tmp / "fx")
        self.origin = self.tmp / "origin.git"
        git(self.tmp, "init", "-q", "--bare", str(self.origin))
        git(self.repo, "remote", "add", "origin", str(self.origin))
        git(self.repo, "push", "-q", "origin", "main", "--tags")
        self.env = {}

    def tearDown(self):
        self._tmp.cleanup()

    def use(self, body: str):
        (self.repo / ".hermes").mkdir(exist_ok=True)
        (self.repo / ".hermes" / "pipeline.toml").write_text("schema = 1\n" + body, encoding="utf-8")
        git(self.repo, "add", ".hermes")
        git(self.repo, "commit", "-q", "-m", "chore: release pipeline config")
        self.base = git(self.repo, "rev-parse", "HEAD")

    def hermes(self, *args):
        return run_cli(self.repo, *args, env=self.env)

    def report(self, *args):
        result = self.hermes("run", "core", *args, "--json")
        self.assertTrue(result.stdout, result.stderr)
        return result, json.loads(result.stdout)

    def step(self, report, name):
        return next(s for s in report["steps"] if s["name"] == name)

    def tag_commit(self, tag, repo=None):
        return git(repo or self.repo, "rev-parse", f"refs/tags/{tag}^{{commit}}")


CHANGELOG_FILE = """
[[step]]
name = "changelog-file"
stage = "prepare"
uses = "hermes/changelog-file"
with = { path = "components/{component}/CHANGELOG.md", commit = true, message = "chore(release): {tag}" }
"""


class ChangelogFile(_Steps):
    def test_preview_says_what_it_would_write_and_changes_nothing(self):
        self.use(CHANGELOG_FILE)
        result, report = self.report()
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(self.step(report, "changelog-file")["summary"],
                         'would write components/core/CHANGELOG.md and commit "chore(release): core/v2.0.0"')
        self.assertFalse((self.repo / "components" / "core" / "CHANGELOG.md").exists())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)

    def test_writes_commits_and_the_tag_goes_on_that_commit(self):
        self.use(CHANGELOG_FILE)
        result, report = self.report("--apply")
        self.assertEqual((result.code, report["outcome"]), (0, "created"), result.stderr)
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), self.base)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "chore(release): core/v2.0.0")
        self.assertEqual(self.tag_commit("core/v2.0.0"), head)
        text = (self.repo / "components" / "core" / "CHANGELOG.md").read_text()
        self.assertTrue(text.startswith("## core 2.0.0\n"), text)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_an_existing_changelog_is_kept_below_the_new_section(self):
        (self.repo / "components" / "core" / "CHANGELOG.md").write_text("## core 1.4.0\n\nolder\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "docs(core): changelog so far")
        self.use(CHANGELOG_FILE)
        self.report("--apply")
        text = (self.repo / "components" / "core" / "CHANGELOG.md").read_text()
        self.assertTrue(text.startswith("## core 2.0.0\n"))
        self.assertTrue(text.endswith("\n## core 1.4.0\n\nolder\n"), text)

    def test_a_failed_verify_undoes_its_commit(self):
        self.use(CHANGELOG_FILE + '\n[[step]]\nname = "test"\nstage = "verify"\nrun = "exit 1"\n')
        result, report = self.report("--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual(self.step(report, "changelog-file")["status"], "undone")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)
        self.assertFalse((self.repo / "components" / "core" / "CHANGELOG.md").exists())
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_running_it_again_adds_nothing(self):
        flag = self.tmp / "fixed"
        self.env = {"FLAG": str(flag)}
        # The failure comes after an irreversible step, so the commit stays (nothing before
        # the point of no return is undone) and the rerun finds the section already there.
        self.use(CHANGELOG_FILE + '\n[[step]]\nname = "upload"\nstage = "publish"\nirreversible = true\nrun = "true"\n'
                 '\n[[step]]\nname = "up"\nstage = "notify"\nrun = \'test -f "$FLAG"\'\n')
        self.assertEqual(self.report("--apply")[0].code, 1)
        flag.touch()
        result, report = self.report("--apply", "--rerun", "changelog-file")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(self.step(report, "changelog-file")["summary"],
                         "components/core/CHANGELOG.md already has core/v2.0.0")
        text = (self.repo / "components" / "core" / "CHANGELOG.md").read_text()
        self.assertEqual(text.count("## core 2.0.0"), 1)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), self.base)

    def test_a_path_outside_the_repository_is_refused(self):
        self.use(CHANGELOG_FILE.replace("components/{component}/CHANGELOG.md", "../CHANGELOG.md"))
        result, report = self.report()
        self.assertEqual(result.code, 1)
        self.assertIn("inside the repository", self.step(report, "changelog-file")["summary"])

    def test_unknown_settings_are_a_config_error(self):
        self.use(CHANGELOG_FILE.replace("commit = true", "comit = true"))
        result = self.hermes("run", "core")
        self.assertEqual(result.code, 2)
        self.assertIn("'comit'", result.stderr)


PUSH_TAG = """
[[step]]
name = "push-tag"
stage = "publish"
uses = "hermes/push-tag"
with = { remote = "origin", branch = true }
"""


class PushTag(_Steps):
    def test_is_the_point_of_no_return_without_saying_so(self):
        self.use(PUSH_TAG)
        _, report = self.report()
        self.assertEqual(report["point_of_no_return"], "push-tag")
        self.assertEqual(self.step(report, "push-tag")["summary"],
                         f"would push core/v2.0.0 and main to origin ({self.origin})")

    def test_pushes_the_release_commit_and_the_tag(self):
        self.use(CHANGELOG_FILE + PUSH_TAG)
        result, report = self.report("--apply")
        self.assertEqual((result.code, report["outcome"]), (0, "created"), result.stderr)
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(self.tag_commit("core/v2.0.0", self.origin), head)
        self.assertEqual(git(self.origin, "rev-parse", "refs/heads/main"), head)
        # An annotated tag, not a lightweight one (pitfall 1).
        self.assertEqual(git(self.origin, "cat-file", "-t", "refs/tags/core/v2.0.0"), "tag")

    def test_only_the_tag_without_branch(self):
        self.use(PUSH_TAG.replace(", branch = true", ""))
        before = git(self.origin, "rev-parse", "refs/heads/main")
        self.report("--apply")
        self.assertEqual(self.tag_commit("core/v2.0.0", self.origin), git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(git(self.origin, "rev-parse", "refs/heads/main"), before)

    def test_an_unknown_remote_fails_the_preview(self):
        self.use(PUSH_TAG.replace('remote = "origin"', 'remote = "upstream"'))
        result, report = self.report()
        self.assertEqual(result.code, 1)
        self.assertIn("no remote 'upstream'", self.step(report, "push-tag")["summary"])

    def test_branch_on_a_detached_head_fails_the_preview(self):
        self.use(PUSH_TAG)
        git(self.repo, "checkout", "-q", "--detach")
        result, report = self.report()
        self.assertEqual(result.code, 1)
        self.assertIn("detached", self.step(report, "push-tag")["summary"])

    def test_a_retry_after_a_later_failure_doesnt_push_again(self):
        flag = self.tmp / "fixed"
        self.env = {"FLAG": str(flag)}
        self.use(PUSH_TAG + '\n[[step]]\nname = "after"\nstage = "notify"\nrun = \'test -f "$FLAG"\'\n')
        result, _ = self.report("--apply")
        self.assertEqual(result.code, 1)
        self.assertEqual(self.tag_commit("core/v2.0.0", self.origin), git(self.repo, "rev-parse", "HEAD"))
        flag.touch()
        result, report = self.report("--apply")
        self.assertEqual((result.code, self.step(report, "push-tag")["status"]), (0, "passed_earlier"))


GITHUB_RELEASE = """
[[step]]
name = "github-release"
stage = "publish"
uses = "hermes/github-release"
with = { title = "{component} {version}", notes = "changelog" }
"""


class _WithGh(_Steps):
    def setUp(self):
        super().setUp()
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(_FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.log = self.tmp / "gh.log"
        self.notes = self.tmp / "notes.md"
        self.env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                    "GH_LOG": str(self.log), "GH_NOTES": str(self.notes)}

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []


@unittest.skipIf(os.name == "nt", "the fake gh is a bash script")
class GithubRelease(_WithGh):

    def test_preview_runs_no_gh_command(self):
        self.use(GITHUB_RELEASE)
        result, report = self.report()
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(self.step(report, "github-release")["summary"],
                         'would create GitHub release core/v2.0.0 "core 2.0.0" with the changelog')
        self.assertEqual(report["point_of_no_return"], "github-release")
        self.assertEqual(self.calls(), [])

    def test_creates_the_release_with_the_changelog(self):
        self.use(GITHUB_RELEASE)
        result, report = self.report("--apply")
        self.assertEqual((result.code, report["outcome"]), (0, "created"), result.stderr)
        self.assertIn("release create core/v2.0.0 --verify-tag --title core 2.0.0 --notes-file", self.calls()[1])
        self.assertTrue(self.notes.read_text().startswith("## core 2.0.0\n"))
        self.assertEqual(self.step(report, "github-release")["summary"],
                         "https://github.example/acme/repo/releases/tag/core/v2.0.0")

    def test_an_existing_release_isnt_created_again(self):
        self.use(GITHUB_RELEASE)
        self.log.write_text("created core/v2.0.0\n")
        result, report = self.report("--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(self.step(report, "github-release")["summary"], "GitHub release core/v2.0.0 already exists")
        self.assertFalse(any(c.startswith("release create") for c in self.calls()))

    def test_without_gh_the_preview_fails(self):
        self.use(GITHUB_RELEASE)
        # Only git on PATH: dropping folders that hold a `gh` would also drop /usr/bin's git.
        only_git = self.tmp / "only-git"
        only_git.mkdir()
        (only_git / "git").symlink_to(shutil.which("git"))
        self.env["PATH"] = str(only_git)
        result, report = self.report()
        self.assertEqual(result.code, 1)
        self.assertIn("`gh`", self.step(report, "github-release")["summary"])


class PackageSteps(_Steps):
    SBOM = """
[[step]]
name = "sbom"
stage = "publish"
uses = "acme/sbom"
with = { format = "cyclonedx" }
"""

    def install_plugin(self):
        """A package on PYTHONPATH with an entry point, as `pip install` would leave it."""
        site = self.tmp / "site"
        (site / "acme_sbom.py").parent.mkdir()
        (site / "acme_sbom.py").write_text(_PLUGIN)
        info = site / "acme_sbom-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Metadata-Version: 2.1\nName: acme-sbom\nVersion: 1.0\n")
        (info / "entry_points.txt").write_text("[hermes.steps]\nacme/sbom = acme_sbom:make\n")
        self.env["PYTHONPATH"] = os.pathsep.join((str(REPO_ROOT), str(site)))

    def test_a_step_from_an_installed_package(self):
        self.install_plugin()
        self.use(self.SBOM)
        _, report = self.report()
        self.assertEqual(self.step(report, "sbom")["summary"], "would write a cyclonedx SBOM for core/v2.0.0")
        result, report = self.report("--apply")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(self.step(report, "sbom")["summary"], "wrote a cyclonedx SBOM for core/v2.0.0")

    def test_a_package_step_that_isnt_installed_is_a_config_error(self):
        self.use(self.SBOM)
        result = self.hermes("run", "core")
        self.assertEqual(result.code, 2)
        self.assertIn("acme/sbom", result.stderr)
        self.assertIn("hermes.steps", result.stderr)

    def test_a_switched_off_package_step_needs_no_package(self):
        self.use(self.SBOM + "enabled = false\n")
        result, report = self.report()
        self.assertEqual(result.code, 0, result.stderr)
        self.assertNotIn("sbom", [s["name"] for s in report["steps"]])

    def test_an_unknown_built_in_lists_the_built_ins(self):
        self.use('[[step]]\nname = "x"\nstage = "publish"\nuses = "hermes/push-tags"\n')
        result = self.hermes("run", "core")
        self.assertEqual(result.code, 2)
        self.assertIn("hermes/changelog-file, hermes/github-release, hermes/push-tag", result.stderr)


@unittest.skipIf(os.name == "nt", "the fake gh is a bash script")
class TheExampleConfig(_WithGh):
    """docs/examples/pipeline.toml (the config of the user's fixture-pipeline) loads and previews."""

    def test_previews_on_the_fixture(self):
        self.use((REPO_ROOT / "docs" / "examples" / "pipeline.toml").read_text().replace("schema = 1\n", "", 1))
        result, report = self.report()
        self.assertEqual((result.code, report["outcome"]), (0, "would_create"), result.stderr)
        self.assertEqual(report["point_of_no_return"], "push-tag")
        names = [s["name"] for s in report["steps"]]
        for name in ("changelog-file", "push-tag", "github-release", "licence-headers"):
            self.assertIn(name, names)
        self.assertNotIn("sbom", names)  # switched off


if __name__ == "__main__":
    unittest.main()

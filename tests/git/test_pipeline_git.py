"""Git: what the pipeline needs from the GitPort (S7b): where run records live, undoing a tag."""

import os
import tempfile
import unittest
from pathlib import Path

from hermes.git import SubprocessGit
from hermes.pipeline import BaseStep, RunContext, Stage, StepFailed, StepResult, run_pipeline
from hermes.pipeline.commands import CommandStep
from hermes.pipeline.defaults import default_steps
from tests.support.gitenv import RepoBuilder, build_fixture, git, isolated_env


class _Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._env = dict(os.environ)
        os.environ.update(isolated_env())  # SubprocessGit runs git with this process's env

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()

    def repo(self):
        repo = RepoBuilder(self.tmp / "repo")
        repo.commit("feat: start", "components/a/x.txt")
        return repo


class GitDir(_Case):
    def test_absolute_even_from_a_subdirectory(self):
        repo = self.repo()
        found = SubprocessGit.discover(repo.path / "components" / "a").git_dir()
        self.assertTrue(found.is_absolute())
        self.assertEqual(found.resolve(), (repo.path / ".git").resolve())

    def test_a_linked_worktree_shares_the_main_git_dir(self):
        # Records of one repository stay in one place, whichever worktree runs the release.
        repo = self.repo()
        other = self.tmp / "other"
        git(repo.path, "worktree", "add", "-q", "--detach", str(other))
        self.assertEqual(SubprocessGit.discover(other).git_dir().resolve(), (repo.path / ".git").resolve())


class DeleteTag(_Case):
    def test_deletes_the_tag(self):
        repo = self.repo()
        repo.tag("a/v0.1.0")
        SubprocessGit.discover(repo.path).delete_tag("a/v0.1.0")
        self.assertEqual(git(repo.path, "tag", "-l"), "")


class _FailingPublish(BaseStep):
    def run(self, ctx):
        raise StepFailed("upload failed")


class UndoTheTag(_Case):
    """A step after `tag` fails and nothing irreversible ran: the new tag is removed (ADR 0009)."""

    def test_a_failure_after_the_tag_deletes_it(self):
        repo = build_fixture("base", self.tmp)
        port = SubprocessGit.discover(repo)
        steps = default_steps(port, "core") + [_FailingPublish("upload", Stage.PUBLISH)]
        report = run_pipeline(steps, RunContext("core", port.head()), apply=True)
        self.assertEqual((report.outcome, report.failed_step), ("failed", "upload"))
        self.assertEqual({s.name: s.status for s in report.steps}["tag"], "undone")
        self.assertEqual(git(repo, "tag", "-l", "core/v2.0.0"), "")

    def test_an_irreversible_step_keeps_the_tag(self):
        repo = build_fixture("base", self.tmp)
        port = SubprocessGit.discover(repo)

        class Push(BaseStep):
            def run(self, ctx):
                return StepResult("pushed")

        steps = default_steps(port, "core") + [
            Push("push", Stage.PUBLISH, irreversible=True),
            _FailingPublish("upload", Stage.PUBLISH),
        ]
        run_pipeline(steps, RunContext("core", port.head()), apply=True)
        self.assertEqual(git(repo, "tag", "-l", "core/v2.0.0"), "core/v2.0.0")


class RerunTheTagOnAResumedRelease(_Case):
    def test_the_tag_this_release_made_is_still_undone(self):
        # The attempt made the tag, then a later step failed. The retry repeats `tag`
        # (--rerun tag) and fails again: the tag is this release's, so it's removed.
        from hermes.pipeline import FileRecords

        repo = build_fixture("base", self.tmp)
        port = SubprocessGit.discover(repo)
        records = FileRecords(port.git_dir() / "hermes" / "runs")
        steps = default_steps(port, "core") + [_FailingPublish("upload", Stage.PUBLISH)]
        # First attempt: interrupted after `tag` (the record says `running`).
        first = default_steps(port, "core")
        report = run_pipeline(first, RunContext("core", port.head()), apply=True, records=records)
        self.assertEqual(report.outcome, "passed")
        [path] = records.directory.glob("*.json")
        path.write_text(path.read_text().replace('"status": "passed"', '"status": "running"'))
        report = run_pipeline(steps, RunContext("core", port.head()), apply=True, records=records,
                              rerun=frozenset({"tag"}))
        self.assertEqual(report.failed_step, "upload")
        self.assertEqual(git(repo, "tag", "-l", "core/v2.0.0"), "")


if __name__ == "__main__":
    unittest.main()


class WindowsBash(unittest.TestCase):
    """On Windows a bare "bash" starts WSL's bash.exe in System32 (CreateProcess looks there
    before PATH), which can't read C:/ paths. Command steps must run Git for Windows' bash."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = build_fixture("base", Path(self._tmp.name))
        self.git = SubprocessGit.discover(self.repo)

    def tearDown(self):
        self._tmp.cleanup()

    def test_bash_is_the_one_that_comes_with_git_on_windows(self):
        bash = self.git.bash()
        if os.name == "nt":
            self.assertTrue(Path(bash).is_file(), bash)
            self.assertNotIn("system32", bash.lower())
        else:
            self.assertEqual(bash, "bash")

    def test_a_command_step_runs_with_that_bash(self):
        step = CommandStep(name="where", stage=Stage.VERIFY, command="echo ran in $OSTYPE",
                           top=self.repo, git=self.git)
        result = step.run(RunContext(component="core", head=self.git.head()))
        self.assertTrue(result.summary.startswith("ran in "), result.summary)
        if os.name == "nt":
            self.assertIn(result.summary, ("ran in msys", "ran in cygwin"))

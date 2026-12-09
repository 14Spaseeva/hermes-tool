"""Optional built-in steps, used with `uses = "hermes/<name>"` (S10, ADR 0009, proposal 0001).

They follow the step contract like any other step: `preview` changes nothing and fails if `run`
would, `run` is safe to run again. Settings come from `with`; strings may hold placeholders.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar

from hermes.pipeline.commands import fill
from hermes.pipeline.config import StepSpec
from hermes.pipeline.model import BaseStep, ConfigError, RunContext, StepFailed, StepResult


@dataclass
class _BuiltIn(BaseStep):
    settings: dict = field(default_factory=dict)
    when: tuple[str, ...] = ()
    git: Any = field(default=None, repr=False)
    top: Path | None = field(default=None, repr=False)

    # Each built-in's settings: name -> (type, default).
    SETTINGS: ClassVar[dict[str, tuple[type, Any]]] = {}
    IRREVERSIBLE: ClassVar[bool] = False

    def applies(self, ctx: RunContext) -> bool:
        return not self.when or ctx.component in self.when

    def setting(self, key: str, ctx: RunContext) -> Any:
        value = self.settings.get(key, self.SETTINGS[key][1])
        return fill(value, ctx) if isinstance(value, str) else value


@dataclass
class ChangelogFile(_BuiltIn):
    """Puts the release's changelog section at the top of a file and (by default) commits it."""

    SETTINGS = {
        "path": (str, "components/{component}/CHANGELOG.md"),
        "commit": (bool, True),
        "message": (str, "chore(release): {tag}"),
    }
    undoable = True

    def preview(self, ctx: RunContext) -> StepResult:
        path = self._path(ctx)
        if self.setting("commit", ctx):
            return StepResult(f'would write {path} and commit "{self.setting("message", ctx)}"')
        return StepResult(f"would write {path}")

    def run(self, ctx: RunContext) -> StepResult:
        path = self._path(ctx)
        file = self.top / path
        before = file.read_text(encoding="utf-8") if file.is_file() else None
        section = ctx.changelog or ""
        outputs = {"path": path}
        # Already there (a retry that got this far): don't add the section twice.
        if not (before or "").startswith(section):
            file.parent.mkdir(parents=True, exist_ok=True)
            with open(file, "w", encoding="utf-8", newline="") as out:  # "\n", also on Windows
                out.write(section + ("\n" + before if before else ""))
        self._before = before
        if not self.setting("commit", ctx):
            return StepResult(f"wrote {path}", outputs)
        if path not in self.git.dirty_paths() and before is not None and before.startswith(section):
            return StepResult(f"{path} already has {ctx.tag}", outputs)
        ctx.head = self.git.commit_paths([path], self.setting("message", ctx))
        outputs["commit"] = ctx.head
        return StepResult(f"wrote {path}, committed {self.git.short(ctx.head)}", outputs)

    def undo(self, ctx: RunContext) -> None:
        made = ctx.outputs.get(self.name, {}).get("commit")
        if made:
            if self.git.head() != made:
                raise StepFailed(f"HEAD moved past the changelog commit {self.git.short(made)}; left it in place")
            self.git.reset_keep(self.git.parent(made))
            ctx.head = self.git.head()
            return
        if not self.setting("commit", ctx) and hasattr(self, "_before"):
            file = self.top / self._path(ctx)
            if self._before is None:
                file.unlink(missing_ok=True)
            else:
                with open(file, "w", encoding="utf-8", newline="") as out:
                    out.write(self._before)

    def _path(self, ctx: RunContext) -> str:
        path = PurePosixPath(self.setting("path", ctx))
        if path.is_absolute() or ".." in path.parts or not path.parts or ":" in path.parts[0]:
            raise StepFailed(f"step {self.name}: path {str(path)!r} must be inside the repository")
        return str(path)


@dataclass
class PushTag(_BuiltIn):
    """Pushes the tag (and with `branch = true` the current branch) to a remote, atomically."""

    SETTINGS = {"remote": (str, "origin"), "branch": (bool, False)}
    IRREVERSIBLE = True

    def _targets(self, ctx: RunContext) -> tuple[str, str, str | None]:
        remote = self.setting("remote", ctx)
        url = self.git.remote_url(remote)
        if url is None:
            raise StepFailed(f"step {self.name}: no remote {remote!r} in this repository")
        branch = None
        if self.setting("branch", ctx):
            branch = self.git.current_branch()
            if branch is None:
                raise StepFailed(f"step {self.name}: HEAD is detached; `branch = true` needs a branch to push")
        return remote, url, branch

    def _what(self, ctx: RunContext, branch: str | None) -> str:
        return f"{ctx.tag} and {branch}" if branch else f"{ctx.tag}"

    def preview(self, ctx: RunContext) -> StepResult:
        remote, url, branch = self._targets(ctx)
        return StepResult(f"would push {self._what(ctx, branch)} to {remote} ({url})")

    def run(self, ctx: RunContext) -> StepResult:
        remote, _, branch = self._targets(ctx)
        refspecs = [f"refs/tags/{ctx.tag}"] + ([f"HEAD:refs/heads/{branch}"] if branch else [])
        self.git.push(remote, refspecs)
        return StepResult(f"pushed {self._what(ctx, branch)} to {remote}", {"remote": remote})


@dataclass
class GithubRelease(_BuiltIn):
    """Creates a GitHub release for the tag with the `gh` CLI (which must be logged in)."""

    SETTINGS = {
        "title": (str, "{tag}"),
        "notes": (str, "changelog"),  # "changelog", or the notes themselves
        "draft": (bool, False),
        "repo": (str, ""),  # OWNER/REPO; empty: the one `gh` finds from the remotes
    }
    IRREVERSIBLE = True
    _TIMEOUT: ClassVar[float] = 300.0

    def preview(self, ctx: RunContext) -> StepResult:
        self._gh()
        notes = "the changelog" if self.setting("notes", ctx) == "changelog" else "the given notes"
        return StepResult(f'would create GitHub release {ctx.tag} "{self.setting("title", ctx)}" with {notes}')

    def run(self, ctx: RunContext) -> StepResult:
        repo = ["--repo", self.setting("repo", ctx)] if self.setting("repo", ctx) else []
        if self._call(["release", "view", ctx.tag, *repo]).returncode == 0:
            return StepResult(f"GitHub release {ctx.tag} already exists")
        notes = self.setting("notes", ctx)
        with tempfile.TemporaryDirectory(prefix="hermes-gh-") as tmp:
            notes_file = Path(tmp) / "notes.md"
            notes_file.write_text(ctx.changelog or "" if notes == "changelog" else notes, encoding="utf-8")
            args = ["release", "create", ctx.tag, "--verify-tag", "--title", self.setting("title", ctx),
                    "--notes-file", str(notes_file)]
            args += ["--draft"] if self.setting("draft", ctx) else []
            done = self._call(args + repo)
        stdout = done.stdout.decode("utf-8", errors="replace").strip()
        if done.returncode != 0:
            said = done.stderr.decode("utf-8", errors="replace").strip().splitlines()
            raise StepFailed(f"step {self.name}: gh release create failed" + (f": {said[-1]}" if said else ""))
        url = stdout.splitlines()[-1] if stdout else ""
        return StepResult(url or f"created GitHub release {ctx.tag}", {"url": url})

    def _gh(self) -> str:
        found = shutil.which("gh")
        if found is None:
            raise StepFailed(f"step {self.name}: `gh` (the GitHub CLI) is not installed: https://cli.github.com")
        return found

    def _call(self, args: list[str]) -> subprocess.CompletedProcess:
        try:
            return subprocess.run([self._gh(), *args], cwd=self.top, env=dict(os.environ),
                                  capture_output=True, timeout=self._TIMEOUT)
        except subprocess.TimeoutExpired:
            raise StepFailed(f"step {self.name}: gh timed out after {self._TIMEOUT:g}s") from None


BUILT_INS: dict[str, type[_BuiltIn]] = {
    "hermes/changelog-file": ChangelogFile,
    "hermes/github-release": GithubRelease,
    "hermes/push-tag": PushTag,
}


def built_in(spec: StepSpec, git: Any, top: Path) -> BaseStep:
    cls = BUILT_INS.get(spec.uses)
    if cls is None:
        raise ConfigError(f"step {spec.name!r}: no built-in step {spec.uses!r} "
                          f"(built-ins: {', '.join(sorted(BUILT_INS))})")
    for key, value in spec.settings.items():
        if key not in cls.SETTINGS:
            raise ConfigError(f"step {spec.name!r} ({spec.uses}): unknown setting {key!r} "
                              f"(settings: {', '.join(sorted(cls.SETTINGS))})")
        kind = cls.SETTINGS[key][0]
        if not isinstance(value, kind) or (kind is not bool and isinstance(value, bool)):
            raise ConfigError(f"step {spec.name!r} ({spec.uses}): `with.{key}` must be a {kind.__name__}")
    return cls(
        name=spec.name, stage=spec.stage, before=spec.before, after=spec.after,
        irreversible=spec.irreversible or cls.IRREVERSIBLE, always=spec.always,
        settings=dict(spec.settings), when=spec.when, git=git, top=top,
    )

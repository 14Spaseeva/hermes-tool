"""Command steps: a `run` (and optional `preview`) shell command from `.hermes/pipeline.toml`.

Commands come from the repository, so they're trusted the way a Makefile is (ADR 0009); the
preview shows each one with its placeholders filled in before it runs.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from hermes import app
from hermes.pipeline.model import BaseStep, RunContext, StepFailed, StepResult

from hermes.pipeline.config import PLACEHOLDER as _PLACEHOLDER


@dataclass
class CommandStep(BaseStep):
    # What the step does, so its fingerprint changes when one of these changes.
    command: str = ""
    preview_command: str | None = None
    when: tuple[str, ...] = ()
    shell: str = "bash"
    # How it runs; left out of the fingerprint.
    timeout: float = field(default=600.0, repr=False)
    top: Path | None = field(default=None, repr=False)
    git: app.GitPort | None = field(default=None, repr=False)

    def applies(self, ctx: RunContext) -> bool:
        return not self.when or ctx.component in self.when

    def preview(self, ctx: RunContext) -> StepResult:
        if self.preview_command is None:
            return StepResult(f"would run: {fill(self.command, ctx)}")
        return self._execute(self.preview_command, ctx)

    def run(self, ctx: RunContext) -> StepResult:
        result = self._execute(self.command, ctx)
        # A `prepare` step may have committed: later steps, and the tag, follow HEAD.
        ctx.head = self.git.head()
        return result

    def _shell(self) -> str:
        # Plain "bash" means Git's bash on Windows; a path or another shell is used as given.
        return self.git.bash() if self.shell == "bash" and self.git is not None else self.shell

    def _execute(self, template: str, ctx: RunContext) -> StepResult:
        command = fill(template, ctx)
        with tempfile.TemporaryDirectory(prefix="hermes-step-") as tmp:
            changelog = Path(tmp) / "changelog.md"
            changelog.write_text(ctx.changelog or "", encoding="utf-8")
            output = Path(tmp) / "output"
            output.touch()
            try:
                done = subprocess.run(
                    [self._shell(), "-c", command],
                    cwd=self.top,
                    env=_environment(ctx, changelog, output),
                    capture_output=True,
                    timeout=self.timeout,
                )
            except subprocess.TimeoutExpired:
                raise StepFailed(f"step {self.name}: timed out after {self.timeout:g}s: {command}") from None
            except OSError as error:  # the shell itself is missing
                raise StepFailed(f"step {self.name}: can't start {self.shell!r}: {error}") from None
            stdout = done.stdout.decode("utf-8", errors="replace")
            stderr = done.stderr.decode("utf-8", errors="replace")
            if done.returncode != 0:
                said = _last_line(stderr) or _last_line(stdout)
                raise StepFailed(
                    f"step {self.name} failed (exit {done.returncode})" + (f": {said}" if said else "")
                )
            outputs = _outputs(output.read_text(encoding="utf-8", errors="replace"))
        return StepResult(_last_line(stdout) or f"ran: {command}", outputs)


def fill(template: str, ctx: RunContext) -> str:
    """Placeholders as the config allows them (checked when it's read); unset values are ""."""

    def value(match: re.Match) -> str:
        name = match[1]
        if name == "component":
            return ctx.component
        if name in ("version", "tag", "failed_step"):
            return getattr(ctx, name) or ""
        if name == "head":
            return ctx.head
        _, step, key = name.split(".")
        return ctx.outputs.get(step, {}).get(key, "")

    return _PLACEHOLDER.sub(value, template)


def _environment(ctx: RunContext, changelog: Path, output: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        HERMES_COMPONENT=ctx.component,
        HERMES_VERSION=ctx.version or "",
        HERMES_TAG=ctx.tag or "",
        HERMES_HEAD=ctx.head,
        HERMES_DRY_RUN="true" if ctx.dry_run else "false",
        HERMES_CHANGELOG_FILE=str(changelog),
        HERMES_OUTPUT=str(output),
    )
    if ctx.failed_step:
        env["HERMES_FAILED_STEP"] = ctx.failed_step
    return env


def _outputs(text: str) -> dict[str, str]:
    """`key=value` lines, like $GITHUB_OUTPUT; later lines win."""
    found = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip():
            found[key.strip()] = value
    return found


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""

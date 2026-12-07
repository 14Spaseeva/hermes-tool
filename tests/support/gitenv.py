"""Test support: isolated git environment, fixture builder and CLI runner.

The tool reads git history, so a test result must not depend on the developer's machine.
Every git process started here (fixture script, test helpers, the CLI under test) gets an
environment with the global and system config pointed at an empty file, fixed identity and
dates, and hooks and signing turned off. See "Git pitfalls" in AGENTS.md.
"""

from __future__ import annotations

import atexit
import functools
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_SCRIPT = REPO_ROOT / "make-fixture.sh"
SCENARIOS = ("base", "hotfix", "prerelease")

# One scratch folder per test process for the empty config file, an empty hooks folder and
# the cached fixture templates. Removed at exit, so nothing leaks between runs.
_SCRATCH = Path(tempfile.mkdtemp(prefix="hermes-tests-"))
atexit.register(shutil.rmtree, _SCRATCH, ignore_errors=True)
_EMPTY_CONFIG = _SCRATCH / "empty.gitconfig"
_EMPTY_CONFIG.touch()
_NO_HOOKS = _SCRATCH / "no-hooks"
_NO_HOOKS.mkdir()
# Git also reads ~/.config/git/{config,attributes,ignore}; give it an empty home.
_HOME = _SCRATCH / "home"
_HOME.mkdir()

# Commits that tests add themselves are dated after the fixture's last commit (early 2026),
# so `git log` order stays the order in which a test made them.
_TEST_CLOCK_START = 1_800_000_000


def isolated_env(clock: int = _TEST_CLOCK_START) -> dict[str, str]:
    """Environment for any git process in the tests."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    date = f"@{clock} +0000"
    # LC_ALL is deliberately left alone: the tool must not depend on git's locale (pitfall 6).
    overrides = {
        "HOME": str(_HOME),
        "XDG_CONFIG_HOME": str(_HOME / ".config"),
        # An empty file, not /dev/null: Windows has no /dev/null.
        "GIT_CONFIG_GLOBAL": str(_EMPTY_CONFIG),
        "GIT_CONFIG_SYSTEM": str(_EMPTY_CONFIG),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test Bot",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Bot",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "4",
        "GIT_CONFIG_KEY_0": "core.hooksPath",
        "GIT_CONFIG_VALUE_0": str(_NO_HOOKS),
        "GIT_CONFIG_KEY_1": "commit.gpgSign",
        "GIT_CONFIG_VALUE_1": "false",
        "GIT_CONFIG_KEY_2": "tag.gpgSign",
        "GIT_CONFIG_VALUE_2": "false",
        "GIT_CONFIG_KEY_3": "init.defaultBranch",
        "GIT_CONFIG_VALUE_3": "main",
    }
    env.update(overrides)
    return env


def git(repo: Path, *args: str, clock: int = _TEST_CLOCK_START) -> str:
    """Run git in `repo` and return stdout without the trailing newline. Raises on failure."""
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        env=isolated_env(clock),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed ({result.returncode}) in {repo}:\n{result.stderr}"
        )
    return result.stdout.rstrip("\n")


@functools.cache
def _bash() -> str:
    """The bash that comes with Git.

    On Windows a bare "bash" can resolve to WSL's bash.exe in System32, which has its own git
    and can't read C:/ paths. Git for Windows ships bash two levels above `git --exec-path`
    (<git>/mingw64/libexec/git-core -> <git>/bin/bash.exe).
    """
    if os.name != "nt":
        return "bash"
    exec_path = subprocess.run(
        ["git", "--exec-path"], capture_output=True, text=True, check=True
    ).stdout.strip()
    for root in Path(exec_path).parents:
        candidate = root / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("bash")
    if found is None:
        raise AssertionError("bash not found; install Git for Windows")
    return found


@functools.cache
def _template(scenario: str) -> Path:
    """Build each scenario once per test process; tests get copies."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}")
    target = _SCRATCH / "templates" / scenario
    target.parent.mkdir(exist_ok=True)
    # bash is called explicitly: on Windows the script's shebang means nothing.
    # as_posix() because Git Bash understands C:/x but not every C:\x.
    result = subprocess.run(
        [_bash(), FIXTURE_SCRIPT.as_posix(), target.as_posix(), scenario],
        env=isolated_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.returncode != 0:
        raise AssertionError(f"make-fixture.sh {scenario} failed:\n{result.stderr}")
    return target


def build_fixture(scenario: str, parent: Path) -> Path:
    """A fresh, private copy of a make-fixture.sh scenario at `parent/repo`."""
    dest = Path(parent) / "repo"
    shutil.copytree(_template(scenario), dest, symlinks=True)
    return dest


@dataclass(frozen=True)
class CliResult:
    code: int
    stdout: str
    stderr: str


def cli_env(env: dict[str, str | None] | None = None) -> dict[str, str]:
    """The environment `python -m hermes` runs with in the tests: isolated git, this checkout."""
    full_env = isolated_env()
    full_env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(REPO_ROOT), full_env.get("PYTHONPATH", "")) if p
    )
    for key, value in (env or {}).items():
        if value is None:
            full_env.pop(key, None)  # None removes the variable
        else:
            full_env[key] = value
    return full_env


def start_cli(cwd: Path, *args: str, env: dict[str, str | None] | None = None) -> subprocess.Popen:
    """Start `python -m hermes <args>` in the background (a server); stdout is a text pipe."""
    return subprocess.Popen(
        [sys.executable, "-m", "hermes", *args],
        cwd=cwd,
        env=cli_env(env),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


def run_cli(cwd: Path, *args: str, env: dict[str, str | None] | None = None) -> CliResult:
    """Run `python -m hermes <args>` in `cwd`, with stdout and stderr kept apart.

    Output is decoded from raw bytes, not read in text mode: text mode turns \r\n into \n,
    which would hide a Windows line ending that breaks `v=$(hermes next-version core)`.
    """
    result = subprocess.run(
        [sys.executable, "-m", "hermes", *args],
        cwd=cwd,
        env=cli_env(env),
        capture_output=True,
    )
    return CliResult(
        result.returncode, result.stdout.decode("utf-8"), result.stderr.decode("utf-8")
    )


class RepoBuilder:
    """Hand-built repositories for git edge cases (pitfalls in AGENTS.md).

    Every commit gets the next tick of a fixed clock, so `git log` order is the order a test
    made its commits, and nothing depends on the machine's time.
    """

    def __init__(self, path: Path, *, init: bool = True):
        self.path = Path(path)
        self._clock = _TEST_CLOCK_START
        if init:
            self.path.mkdir(parents=True, exist_ok=True)
            self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        self._clock += 60
        return git(self.path, *args, clock=self._clock)

    def commit(self, message: str, *paths: str) -> str:
        """Change each path (append a line), commit with the exact message, return the short hash."""
        for rel in paths:
            file = self.path / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(f"{self._clock}\n")
        self.git("add", "-A")
        # verbatim: keep CRLF and blank lines exactly as given. --allow-empty only when no
        # paths were given, so a path that failed to stage fails the test instead of hiding.
        empty = () if paths else ("--allow-empty",)
        self.git("commit", "-q", *empty, "--cleanup=verbatim", "-m", message)
        return self.git("rev-parse", "--short", "HEAD")

    def tag(self, name: str, *, annotated: bool = True, ref: str = "HEAD") -> None:
        if annotated:
            self.git("tag", "-a", name, "-m", f"Release {name}", ref)
        else:
            self.git("tag", name, ref)

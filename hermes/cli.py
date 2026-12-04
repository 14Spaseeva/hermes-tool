"""Command line: arguments in, results on stdout, warnings and errors on stderr, exit code.

Exit codes (AGENTS.md domain rule 8): 0 success, 1 refused or git failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hermes import app
from hermes.core.changelog import render
from hermes.core.versioning import ReleasePlan
from hermes.git import EmptyRepository, GitError, NotARepository, SubprocessGit

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


def _warn_skipped(plan: ReleasePlan) -> None:
    for skipped in plan.skipped:
        print(
            f"warning: ignoring non-conventional commit {skipped.short_hash}: {skipped.subject}",
            file=sys.stderr,
        )


def _next_version(git: SubprocessGit, args: argparse.Namespace) -> int:
    plan = app.plan(git, args.component)
    _warn_skipped(plan)
    print(plan.next if plan.next else "none")
    return EXIT_OK


def _changelog(git: SubprocessGit, args: argparse.Namespace) -> int:
    plan = app.plan(git, args.component)
    _warn_skipped(plan)
    if plan.next is None:
        # Empty stdout lets a script test for "nothing to release" (ADR 0004).
        print(f"no release needed for {args.component}", file=sys.stderr)
        return EXIT_OK
    print(render(args.component, plan), end="")
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hermes",
        description="Version, changelog and release tags for components of a git monorepo.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    next_version = commands.add_parser("next-version", help="print the next version, or 'none'")
    next_version.add_argument("component")
    next_version.set_defaults(handler=_next_version)
    changelog = commands.add_parser("changelog", help="print the Markdown changelog for the next version")
    changelog.add_argument("component")
    changelog.set_defaults(handler=_changelog)
    return parser


def main(argv: list[str] | None = None) -> int:
    # Commit descriptions can be any language; don't let a Windows console code page decide.
    # "\n" newlines so `v=$(hermes next-version core)` has no trailing \r on Windows.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n")
    args = _parser().parse_args(argv)  # exits with 2 on bad arguments
    try:
        git = SubprocessGit.discover(Path.cwd())
        return args.handler(git, args)
    except (NotARepository, EmptyRepository, app.UnknownComponent) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE
    except GitError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED

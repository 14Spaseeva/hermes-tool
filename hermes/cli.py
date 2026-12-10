"""Command line: arguments in, results on stdout, warnings and errors on stderr, exit code.

Exit codes (AGENTS.md domain rule 8): 0 success, 1 refused or git failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hermes import __version__, app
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
    plan = app.changelog_plan(git, args.component)
    _warn_skipped(plan)
    if plan.next is None:
        # Empty stdout lets a script test for "nothing to release" (ADR 0004).
        print(f"no release needed for {args.component}", file=sys.stderr)
        return EXIT_OK
    print(render(args.component, plan), end="")
    return EXIT_OK


def _warn_pending(result: app.ReleaseResult) -> None:
    for dep in result.pending_deps:
        if dep.exists_on is not None:
            print(
                f"warning: dependency {dep.tag} is not released, but a tag with that name already "
                f"exists on {dep.exists_on} (lightweight, or not reachable from HEAD); "
                "--apply will refuse",
                file=sys.stderr,
            )
        elif dep.releasable:
            print(
                f"warning: dependency {dep.tag} is not released; "
                "--apply will ask to release it first",
                file=sys.stderr,
            )
        else:
            print(
                f"warning: {dep.dependent} needs {dep.tag} but {dep.component}'s next version "
                f"is {dep.next or 'none'}; --apply will refuse",
                file=sys.stderr,
            )


def _approver(yes: bool) -> app.Approve:
    """ADR 0010 rule (d): --yes approves ahead of time; otherwise only a person at a terminal can."""

    def approve(dep: app.PendingDependency) -> bool:
        if yes:
            return True
        if not sys.stdin.isatty():
            return False
        # On stderr, not via input(): input() writes the prompt to stdout.
        print(f"{dep.tag} is not released. Release it first? [y/N] ", end="", file=sys.stderr, flush=True)
        try:
            answer = sys.stdin.readline()
        except KeyboardInterrupt:
            # Nothing is tagged before every question is answered, so Ctrl-C is just "no".
            print(file=sys.stderr)
            return False
        return answer.strip().lower() in ("y", "yes")

    return approve


def _report(result: app.ReleaseResult, component: str) -> None:
    for dep in result.released_deps:
        _report(dep, dep.tag.split("/v", 1)[0])
    _warn_skipped(result.plan)
    if result.outcome is app.Outcome.ALREADY_RELEASED:
        print(f"already released {result.tag} at HEAD ({result.head})")
    elif result.outcome is app.Outcome.NOTHING_TO_RELEASE:
        print(f"nothing to release for {component}")
    elif result.outcome is app.Outcome.WOULD_CREATE:
        print(f"would create tag {result.tag} at {result.head} (dry run; use --apply)")
        _warn_pending(result)
    else:
        print(f"created tag {result.tag} at {result.head}")


def _release(git: SubprocessGit, args: argparse.Namespace) -> int:
    result = app.release(git, args.component, apply=args.apply, approve=_approver(args.yes))
    _report(result, args.component)
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hermes",
        description="Version, changelog and release tags for components of a git monorepo.",
    )
    parser.add_argument("--version", action="version", version=f"hermes {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    next_version = commands.add_parser("next-version", help="print the next version, or 'none'")
    next_version.add_argument("component")
    next_version.set_defaults(handler=_next_version)
    changelog = commands.add_parser("changelog", help="print the Markdown changelog for the next version")
    changelog.add_argument("component")
    changelog.set_defaults(handler=_changelog)
    release = commands.add_parser(
        "release", help="create the release tag on HEAD (dry run unless --apply)"
    )
    release.add_argument("component")
    release.add_argument("--apply", action="store_true", help="create the tag")
    release.add_argument(
        "--yes",
        action="store_true",
        help="with --apply, release unreleased dependencies first without asking (lib.toml)",
    )
    release.set_defaults(handler=_release)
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
    except app.DirtyTree as error:
        print(f"error: {error}:", file=sys.stderr)
        for path in error.paths:
            print(f"  {path}", file=sys.stderr)
        return EXIT_FAILED
    except app.DependencyNotReady as error:
        print(f"error: {error}", file=sys.stderr)
        print("hint: approve releasing it at the prompt, or pass --yes", file=sys.stderr)
        return EXIT_FAILED
    except (app.TagExists, app.BadManifest, app.DependencyMismatch, app.DependencyCycle, GitError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED

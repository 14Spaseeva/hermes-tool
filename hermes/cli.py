"""Command line: arguments in, results on stdout, warnings and errors on stderr, exit code.

Exit codes (AGENTS.md domain rule 8): 0 success, 1 refused or git failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hermes import __version__, app
from hermes.pipeline import ALL, ConfigError, FileRecords, RunContext, RunReport, StepFailed, run_pipeline
from hermes.pipeline.build import pipeline_steps
from hermes.core.changelog import render
from hermes.core.versioning import ReleasePlan
from hermes.git import EmptyRepository, GitError, NotARepository, SubprocessGit

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


def _warn_skipped(*plans: ReleasePlan) -> None:
    # One commit can belong to several components (domain rule 2); warn about it once.
    warned = set()
    for plan in plans:
        for skipped in plan.skipped:
            if skipped.short_hash in warned:
                continue
            warned.add(skipped.short_hash)
            print(
                f"warning: ignoring non-conventional commit {skipped.short_hash}: {skipped.subject}",
                file=sys.stderr,
            )


def _print_json(value: dict) -> None:
    print(json.dumps(value, indent=2))


def _version(version: object | None) -> str | None:
    return str(version) if version is not None else None


def _component_json(status: app.ComponentStatus) -> dict:
    plan = status.plan
    return {
        "component": status.name,
        "current": str(plan.current) if status.released else None,
        "next": _version(plan.next),
        "commits": len(plan.commits),
        "skipped": [{"hash": s.short_hash, "subject": s.subject} for s in plan.skipped],
    }


def _next_version(git: SubprocessGit, args: argparse.Namespace) -> int:
    if args.json:
        status = app.component_status(git, args.component)
        _warn_skipped(status.plan)
        _print_json(_component_json(status))
        return EXIT_OK
    plan = app.plan(git, args.component)
    _warn_skipped(plan)
    print(plan.next if plan.next else "none")
    return EXIT_OK


def _changelog(git: SubprocessGit, args: argparse.Namespace) -> int:
    plan = app.changelog_plan(git, args.component)
    _warn_skipped(plan)
    markdown = render(args.component, plan) if plan.next is not None else None
    if plan.next is None:
        # Empty stdout lets a script test for "nothing to release" (ADR 0004).
        print(f"no release needed for {args.component}", file=sys.stderr)
    if args.json:
        _print_json({"component": args.component, "next": _version(plan.next), "markdown": markdown})
    elif markdown is not None:
        print(markdown, end="")
    return EXIT_OK


def _release(git: SubprocessGit, args: argparse.Namespace) -> int:
    result = app.release(git, args.component, apply=args.apply)
    _warn_skipped(result.plan)
    if args.json:
        _print_json(
            {
                "component": args.component,
                "outcome": result.outcome.name.lower(),
                "tag": result.tag,
                "head": result.head,
            }
        )
    elif result.outcome is app.Outcome.ALREADY_RELEASED:
        print(f"already released {result.tag} at HEAD ({result.head})")
    elif result.outcome is app.Outcome.NOTHING_TO_RELEASE:
        print(f"nothing to release for {args.component}")
    elif result.outcome is app.Outcome.WOULD_CREATE:
        print(f"would create tag {result.tag} at {result.head} (dry run; use --apply)")
    else:
        print(f"created tag {result.tag} at {result.head}")
    return EXIT_OK


def _status(git: SubprocessGit, args: argparse.Namespace) -> int:
    result = app.status(git)
    _warn_skipped(*(component.plan for component in result.components))
    if args.json:
        _print_json(
            {
                "head": result.head,
                "dirty": result.dirty,
                "identity": result.identity,
                "components": [_component_json(c) for c in result.components],
            }
        )
        return EXIT_OK
    rows = [("component", "current", "next")] + [
        (
            c.name,
            str(c.plan.current) if c.released else "-",
            str(c.plan.next) if c.plan.next else "none",
        )
        for c in result.components
    ]
    widths = [max(len(row[i]) for row in rows) for i in range(2)]
    for name, current, next_version in rows:
        print(f"{name:<{widths[0]}}  {current:<{widths[1]}}  {next_version}")
    return EXIT_OK


_STATUS_WORD = {
    "passed": "ok", "passed_earlier": "skip", "failed": "FAIL", "undone": "undo",
    "not_applicable": "n/a", "not_run": "-", "stopped": "stop",
}


def _run(git: SubprocessGit, args: argparse.Namespace) -> int:
    app.require_component(git, args.component)
    steps = pipeline_steps(git, args.component)
    names = {step.name for step in steps}
    rerun = args.rerun or []
    unknown = sorted(set(rerun) - names - {"all"})
    if unknown:
        print(f"error: --rerun: no step named {', '.join(unknown)} (steps: {', '.join(sorted(names))})",
              file=sys.stderr)
        return EXIT_USAGE
    ctx = RunContext(component=args.component, head=git.head())
    records = FileRecords(git.git_dir() / "hermes" / "runs") if args.apply else None
    report = run_pipeline(
        steps, ctx, apply=args.apply, records=records,
        rerun=ALL if "all" in rerun else frozenset(rerun),
    )
    warned = set()
    # Like `release`, a refused run gives only its error, not the plan's commit warnings.
    step_warnings = [] if report.outcome == "failed" else [w for s in report.steps for w in s.warnings]
    for warning in step_warnings + report.warnings:
        if warning not in warned:
            warned.add(warning)
            print(f"warning: {warning}", file=sys.stderr)
    outcome, tag = _run_outcome(report, ctx, apply=args.apply)
    head = git.short(git.head())
    if args.json:
        _print_json(
            {
                "component": args.component,
                "outcome": outcome,
                "tag": tag,
                "head": head,
                "point_of_no_return": report.point_of_no_return,
                "failed_step": report.failed_step,
                "steps": [
                    {"stage": s.stage.value, "name": s.name, "status": s.status, "summary": s.summary}
                    for s in report.steps
                ],
            }
        )
    else:
        width = max(len(s.name) for s in report.steps)
        for s in report.steps:
            print(f"{s.stage.value:<10} {s.name:<{width}}  {_STATUS_WORD[s.status]:<4}  {s.summary}".rstrip())
    if outcome == "failed":
        # The step's own error, so the message and exit code are the ones `release` gives.
        error = report.error
        raise getattr(error, "cause", None) or error
    if not args.json:
        print(_run_line(outcome, tag, head, report))
    return EXIT_OK


def _run_outcome(report: RunReport, ctx: RunContext, *, apply: bool) -> tuple[str, str | None]:
    if report.outcome == "failed":
        return "failed", ctx.tag
    if report.outcome != "passed":  # a Stop: already_released, nothing_to_release
        return report.outcome, report.details.get("tag")
    made = ctx.outputs.get("tag", {})
    if not apply:
        return "would_create", made.get("tag") or ctx.tag
    return ("created" if made.get("created") == "yes" else "already_released"), made.get("tag") or ctx.tag


def _run_line(outcome: str, tag: str | None, head: str, report: RunReport) -> str:
    if outcome == "would_create":
        return f"would create tag {tag} at {head} (dry run; use --apply)"
    if outcome == "created":
        return f"created tag {tag} at {head}"
    if outcome == "already_released" and report.outcome == "passed":
        return f"already released {tag} at HEAD ({head})"
    return report.message


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hermes",
        description="Version, changelog and release tags for components of a git monorepo.",
    )
    parser.add_argument("--version", action="version", version=f"hermes {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    next_version = commands.add_parser("next-version", help="print the next version, or 'none'")
    next_version.add_argument("component")
    next_version.add_argument("--json", action="store_true", help="print JSON")
    next_version.set_defaults(handler=_next_version)
    changelog = commands.add_parser("changelog", help="print the Markdown changelog for the next version")
    changelog.add_argument("component")
    changelog.add_argument("--json", action="store_true", help="print JSON")
    changelog.set_defaults(handler=_changelog)
    release = commands.add_parser(
        "release", help="create the release tag on HEAD (dry run unless --apply)"
    )
    release.add_argument("component")
    release.add_argument("--apply", action="store_true", help="create the tag")
    release.add_argument("--json", action="store_true", help="print JSON")
    release.set_defaults(handler=_release)
    run = commands.add_parser(
        "run", help="run the release pipeline for a component (dry run unless --apply)"
    )
    run.add_argument("component")
    run.add_argument("--apply", action="store_true", help="run the steps for real")
    run.add_argument("--json", action="store_true", help="print the run report as JSON")
    run.add_argument(
        "--rerun", action="append", metavar="STEP",
        help="run STEP again even if it passed earlier in this release; `all` starts afresh",
    )
    run.set_defaults(handler=_run)
    status = commands.add_parser("status", help="list every component with its current and next version")
    status.add_argument("--json", action="store_true", help="print JSON instead of a table")
    status.set_defaults(handler=_status)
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
    except (NotARepository, EmptyRepository, app.UnknownComponent, ConfigError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE
    except app.DirtyTree as error:
        print(f"error: {error}:", file=sys.stderr)
        for path in error.paths:
            print(f"  {path}", file=sys.stderr)
        return EXIT_FAILED
    except (app.TagExists, GitError, StepFailed) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED

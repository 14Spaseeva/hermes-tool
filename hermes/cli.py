"""Command line: arguments in, results on stdout, warnings and errors on stderr, exit code.

Exit codes (AGENTS.md domain rule 8): 0 success, 1 refused or git failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from pathlib import Path

from hermes import __version__, app
from hermes.pipeline import ALL, ConfigError, FileRecords, RunContext, StepFailed, run_pipeline
from hermes.pipeline import views
from hermes.pipeline.batch import run_all, step_names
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


def _next_version(git: SubprocessGit, args: argparse.Namespace) -> int:
    if args.json:
        status = app.component_status(git, args.component)
        _warn_skipped(status.plan)
        _print_json(views.component_json(status))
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
        _print_json({"component": args.component, "next": str(plan.next) if plan.next else None, "markdown": markdown})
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
        _print_json(views.status_json(result))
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


def _print_steps(report) -> None:
    width = max(len(s.name) for s in report.steps)
    for s in report.steps:
        print(f"{s.stage.value:<10} {s.name:<{width}}  {_STATUS_WORD[s.status]:<4}  {s.summary}".rstrip())


def _run_all(git: SubprocessGit, args: argparse.Namespace) -> int:
    rerun = args.rerun or []
    if rerun:
        names = step_names(git)
        unknown = sorted(set(rerun) - names - {"all"})
        if unknown:
            print(f"error: --rerun: no step named {', '.join(unknown)} (steps: {', '.join(sorted(names))})",
                  file=sys.stderr)
            return EXIT_USAGE
    runs = run_all(git, apply=args.apply, rerun=rerun, stop_on_failure=args.stop_on_failure)
    result = views.all_json(runs, apply=args.apply)
    warned = []
    for run in runs:
        if run.report is None:
            continue
        for warning in views.run_warnings(run.report):
            if warning not in warned:
                warned.append(warning)
                print(f"warning: {warning}", file=sys.stderr)
        if run.failed:
            print(f"error: {run.component}: {views.error_message(run.report.error)}", file=sys.stderr)
    if args.json:
        _print_json(result)
    else:
        for run, shown in zip(runs, result["runs"]):
            print(f"== {run.component}")
            if run.report is None:
                print("not started: an earlier component failed (--stop-on-failure)")
                continue
            _print_steps(run.report)
            if not run.failed:
                print(views.run_message(shown["outcome"], shown["tag"], run.head, run.report))
            print()
        print(views.all_message(result, apply=args.apply))
    return EXIT_FAILED if result["outcome"] == "failed" else EXIT_OK


def _run(git: SubprocessGit, args: argparse.Namespace) -> int:
    if (args.component is None) == (not args.all):
        print("error: give a component or --all, not both", file=sys.stderr) if args.all else \
            print("error: give a component, or --all for every component", file=sys.stderr)
        return EXIT_USAGE
    if args.stop_on_failure and not args.all:
        print("error: --stop-on-failure goes with --all", file=sys.stderr)
        return EXIT_USAGE
    if args.all:
        return _run_all(git, args)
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
    for warning in views.run_warnings(report):
        print(f"warning: {warning}", file=sys.stderr)
    head = git.short(git.head())
    result = views.run_json(args.component, report, ctx, apply=args.apply, head=head)
    if args.json:
        _print_json(result)
    else:
        _print_steps(report)
    if result["outcome"] == "failed":
        # The step's own error, so the message and exit code are the ones `release` gives.
        error = report.error
        raise getattr(error, "cause", None) or error
    if not args.json:
        print(views.run_message(result["outcome"], result["tag"], head, report))
    return EXIT_OK


def _ui(git: SubprocessGit, args: argparse.Namespace) -> int:
    from hermes.ui.server import MIN_TOKEN, Ui, make_server, new_token

    token = os.environ.get("HERMES_UI_TOKEN") or new_token()
    if len(token) < MIN_TOKEN:
        print(f"error: HERMES_UI_TOKEN must be at least {MIN_TOKEN} characters", file=sys.stderr)
        return EXIT_USAGE
    try:
        server = make_server(Ui(git, token=token, read_only=args.read_only), args.host, args.port)
    except OSError as error:
        print(f"error: can't listen on {args.host}:{args.port}: {error}", file=sys.stderr)
        return EXIT_FAILED
    port = server.server_address[1]
    host = f"[{args.host}]" if ":" in args.host else args.host
    url = f"http://{host}:{port}/?token={token}"
    # The URL is the only line on stdout, so a script can read it; flushed, as stdout is a pipe there.
    print(url, flush=True)
    if args.host in ("0.0.0.0", "::"):
        print(f"listening on every address: open http://localhost:{port}/?token=... on this machine, "
              "or the published port of the container", file=sys.stderr, flush=True)
    if args.read_only:
        print("read-only: previews only, no releases", file=sys.stderr, flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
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
    run.add_argument("component", nargs="?")
    run.add_argument("--all", action="store_true",
                     help="every component, one run each, in name order (Release all)")
    run.add_argument("--stop-on-failure", action="store_true",
                     help="with --all: stop at the first component that fails")
    run.add_argument("--apply", action="store_true", help="run the steps for real")
    run.add_argument("--json", action="store_true", help="print the run report as JSON")
    run.add_argument(
        "--rerun", action="append", metavar="STEP",
        help="run STEP again even if it passed earlier in this release; `all` starts afresh",
    )
    run.set_defaults(handler=_run)
    ui = commands.add_parser("ui", help="start the release UI in the browser (local only by default)")
    ui.add_argument("--host", default="127.0.0.1",
                    help="address to listen on (default 127.0.0.1; 0.0.0.0 inside a container)")
    ui.add_argument("--port", type=int, default=0, help="port (default: any free port)")
    ui.add_argument("--open", action="store_true", help="open the page in the browser")
    ui.add_argument("--read-only", action="store_true", help="previews only: no release can be started")
    ui.set_defaults(handler=_ui)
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

"""JSON shapes shared by `hermes ... --json` and the UI's API (proposal 0001: the API reuses them)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from hermes import app
from hermes.pipeline.model import RunContext, RunReport, StepRecord


def component_json(status: app.ComponentStatus) -> dict:
    plan = status.plan
    return {
        "component": status.name,
        "current": str(plan.current) if status.released else None,
        "next": str(plan.next) if plan.next is not None else None,
        "commits": len(plan.commits),
        "skipped": [{"hash": s.short_hash, "subject": s.subject} for s in plan.skipped],
    }


def status_json(result: app.RepoStatus) -> dict:
    return {
        "head": result.head,
        "dirty": result.dirty,
        "identity": result.identity,
        "components": [component_json(c) for c in result.components],
    }


def repo_status(git: app.GitPort) -> tuple[dict, list[str]]:
    """`hermes status --json` and its warnings (skipped commits, each once), for the UI."""
    result = app.status(git)
    warnings: list[str] = []
    for component in result.components:
        for skipped in component.plan.skipped:
            line = f"ignoring non-conventional commit {skipped.short_hash}: {skipped.subject}"
            if line not in warnings:
                warnings.append(line)
    return status_json(result), warnings


def web_url(remote: str | None) -> str | None:
    """The web page of a remote (git@host:owner/repo.git -> https://host/owner/repo), or None
    for a local path. Credentials in the URL are dropped: the page shows the link to anyone."""
    if not remote:
        return None
    scp = re.fullmatch(r"[\w.-]+@([\w.-]+):(?!/)(.+?)(?:\.git)?/?", remote)
    if scp:
        return f"https://{scp[1]}/{scp[2]}"
    parts = urlsplit(remote)
    if parts.scheme not in ("http", "https", "ssh") or not parts.hostname:
        return None
    path = re.sub(r"(?:\.git)?/?$", "", parts.path)
    scheme = "https" if parts.scheme == "ssh" else parts.scheme
    return f"{scheme}://{parts.hostname}{path}" if path.strip("/") else None


def commit_url(page: str | None) -> str | None:
    """A link template for one commit on the repository's web page; the UI fills in {hash}."""
    if page is None:
        return None
    host = urlsplit(page).hostname or ""
    if "gitlab" in host:
        return f"{page}/-/commit/{{hash}}"
    if "bitbucket" in host:
        return f"{page}/commits/{{hash}}"
    return f"{page}/commit/{{hash}}"  # GitHub, Gitea, Forgejo


def step_json(record: StepRecord) -> dict:
    return {"stage": record.stage.value, "name": record.name, "status": record.status, "summary": record.summary}


def run_outcome(report: RunReport, ctx: RunContext, *, apply: bool) -> tuple[str, str | None]:
    """The outcome `release` would give (created, would_create, already_released, ...) and the tag."""
    if report.outcome == "failed":
        return "failed", ctx.tag
    if report.outcome != "passed":  # a Stop: already_released, nothing_to_release
        return report.outcome, report.details.get("tag")
    made = ctx.outputs.get("tag", {})
    if not apply:
        return "would_create", made.get("tag") or ctx.tag
    return ("created" if made.get("created") == "yes" else "already_released"), made.get("tag") or ctx.tag


def run_json(component: str, report: RunReport, ctx: RunContext, *, apply: bool, head: str) -> dict:
    outcome, tag = run_outcome(report, ctx, apply=apply)
    return {
        "component": component,
        "outcome": outcome,
        "tag": tag,
        "head": head,
        "point_of_no_return": report.point_of_no_return,
        "failed_step": report.failed_step,
        "steps": [step_json(s) for s in report.steps],
    }


def run_message(outcome: str, tag: str | None, head: str, report: RunReport) -> str:
    """The one line `release` prints for the same outcome."""
    if outcome == "would_create":
        return f"would create tag {tag} at {head} (dry run; use --apply)"
    if outcome == "created":
        return f"created tag {tag} at {head}"
    if outcome == "already_released" and report.outcome == "passed":
        return f"already released {tag} at HEAD ({head})"
    if outcome == "failed":
        return error_message(report.error)
    return report.message


def error_message(error: BaseException | None) -> str:
    cause = getattr(error, "cause", None) or error
    paths = getattr(cause, "paths", None)
    if paths:  # a dirty tree: say which files, as the CLI does on stderr
        return f"{cause}: {', '.join(paths)}"
    return str(cause) if cause is not None else ""


def run_warnings(report: RunReport) -> list[str]:
    """Warnings worth showing once. Like `release`, a refused run gives only its error."""
    found: list[str] = []
    steps = [] if report.outcome == "failed" else [w for s in report.steps for w in s.warnings]
    for warning in steps + report.warnings:
        if warning not in found:
            found.append(warning)
    return found


def all_json(runs, *, apply: bool) -> dict:
    """"Release all": every component's run, in name order; `not_started` after a stop."""
    found = []
    for run in runs:
        if run.report is None:
            found.append({"component": run.component, "outcome": "not_started", "tag": None, "head": None,
                          "point_of_no_return": None, "failed_step": None, "steps": []})
        else:
            found.append(run_json(run.component, run.report, run.ctx, apply=apply, head=run.head))
    failed = any(r["outcome"] == "failed" for r in found)
    return {"outcome": "failed" if failed else "passed", "runs": found}


def all_message(result: dict, *, apply: bool) -> str:
    """One line for "Release all": how many released, already released, nothing, failed."""
    count = {}
    for run in result["runs"]:
        count[run["outcome"]] = count.get(run["outcome"], 0) + 1
    done = count.get("created" if apply else "would_create", 0)
    parts = [f"{'released' if apply else 'would release'} {done} component{'' if done == 1 else 's'}"]
    for outcome, words in (("already_released", "already released"),
                           ("nothing_to_release", "nothing to release"),
                           ("failed", "failed"), ("not_started", "not started")):
        n = count.get(outcome, 0)
        if n and outcome == "nothing_to_release":
            parts.append(f"{n} {'has' if n == 1 else 'have'} nothing to release")
        elif n:
            parts.append(f"{n} {words}")
    return "; ".join(parts)

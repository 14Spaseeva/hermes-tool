""""Release all" (proposal 0001): one run per component, one at a time, in name order.

Each component gets its own run, so its own preview, point of no return, run record and retry.
A failure stops only that component unless `stop_on_failure`. Clicking again after a failure is
safe: released components are "already released" and passed steps don't run again.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from hermes import app
from hermes.pipeline.build import pipeline_steps
from hermes.pipeline.model import RunContext, RunReport, StepRecord
from hermes.pipeline.records import FileRecords
from hermes.pipeline.runner import ALL, run_pipeline


@dataclass
class ComponentRun:
    component: str
    report: RunReport | None = None  # None: not started (an earlier one failed, stop_on_failure)
    ctx: RunContext | None = None
    head: str | None = None  # short HEAD right after this component's run

    @property
    def failed(self) -> bool:
        return self.report is not None and self.report.outcome == "failed"


def run_all(
    git: app.GitPort,
    *,
    apply: bool,
    rerun: list[str] = (),
    stop_on_failure: bool = False,
    on_start: Callable[[str], None] | None = None,
    on_step: Callable[[str, StepRecord], None] | None = None,
) -> list[ComponentRun]:
    """Raises ConfigError before anything runs if the config can't be used for every component."""
    components = sorted(git.components())
    steps = {c: pipeline_steps(git, c) for c in components}
    records = FileRecords(git.git_dir() / "hermes" / "runs") if apply else None
    chosen = ALL if "all" in rerun else frozenset(rerun)
    runs = [ComponentRun(c) for c in components]
    for run in runs:
        if stop_on_failure and any(r.failed for r in runs):
            break
        if on_start is not None:
            on_start(run.component)
        # Each run starts where the last one left HEAD: a `prepare` commit moves it.
        run.ctx = RunContext(component=run.component, head=git.head())
        run.report = run_pipeline(
            steps[run.component], run.ctx, apply=apply, records=records, rerun=chosen,
            on_step=(lambda record, c=run.component: on_step(c, record)) if on_step else None,
        )
        run.head = git.short(git.head())
    return runs


def step_names(git: app.GitPort) -> set[str]:
    return {s.name for c in git.components() for s in pipeline_steps(git, c)}

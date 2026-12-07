"""Preview or run a release pipeline (ADR 0009).

- Preview: every applicable step's `preview`, nothing else; no records are read or written.
- Apply: run each step; skip steps that passed earlier in the same attempt; on failure undo
  back to the most recent irreversible step, then run `on-failure`, then `finally`.
"""

from __future__ import annotations

from collections.abc import Sequence

from hermes.pipeline.model import (
    MAIN_STAGES,
    BaseStep,
    RunContext,
    RunReport,
    Stage,
    StepRecord,
    Stop,
)
from hermes.pipeline.order import order_steps
from hermes.pipeline.records import Attempt, PassedStep, Records


class _AllSteps:
    def __contains__(self, name: object) -> bool:
        return True

    def __repr__(self) -> str:
        return "ALL"


ALL = _AllSteps()  # `--rerun all`: start a fresh attempt


def run_pipeline(
    steps: Sequence[BaseStep],
    ctx: RunContext,
    *,
    apply: bool,
    records: Records | None = None,
    rerun: frozenset[str] | _AllSteps = frozenset(),
) -> RunReport:
    ordered = order_steps(steps)
    main = [s for s in ordered if s.stage in MAIN_STAGES]
    ctx.dry_run = not apply
    point = next((s.name for s in main if s.irreversible and s.applies(ctx)), None)
    if not apply:
        return _preview(main, ctx, point)
    return _Run(ordered, ctx, records, rerun, point).execute()


def _preview(main: list[BaseStep], ctx: RunContext, point: str | None) -> RunReport:
    report = RunReport("passed", [StepRecord(s.name, s.stage, "not_run") for s in main],
                       point_of_no_return=point)
    for record, step in zip(report.steps, main):
        if not step.applies(ctx):
            record.status = "not_applicable"
            continue
        try:
            result = step.preview(ctx)
        except Stop as stop:
            record.status, record.summary = "stopped", str(stop)
            report.outcome, report.message = stop.outcome, str(stop)
            break
        except Exception as error:  # a step may fail in any way; report it, don't crash
            record.status, record.summary = "failed", str(error)
            report.outcome, report.failed_step, report.error = "failed", step.name, error
            break
        record.status, record.summary, record.warnings = "passed", result.summary, result.warnings
        ctx.outputs[step.name] = dict(result.outputs)
    return report


class _Run:
    def __init__(self, ordered, ctx, records, rerun, point):
        self.ordered = ordered
        self.ctx = ctx
        self.records = records
        self.rerun = rerun
        self.by_name = {s.name: s for s in ordered}
        self.report = RunReport(
            "passed", [StepRecord(s.name, s.stage, "not_run") for s in ordered],
            point_of_no_return=point,
        )
        self.record_of = {r.name: r for r in self.report.steps}
        self.start_head = ctx.head
        # A failed attempt that HEAD continues; trusted only once the tag is known to match.
        self.earlier = None
        if records is not None and not isinstance(rerun, _AllSteps):
            self.earlier = records.unfinished(ctx.component, ctx.head)
        if self.earlier is not None:
            ctx.resume_tag = self.earlier.tag
        self.attempt = self.earlier or Attempt.start(ctx.component, ctx.head)
        self.passed_this_run: list[str] = []

    def execute(self) -> RunReport:
        for step in (s for s in self.ordered if s.stage in MAIN_STAGES):
            if not self._main_step(step):
                break
        if self.report.outcome == "failed":
            self._undo()
            self.ctx.failed_step = self.report.failed_step
            for step in self._stage(Stage.ON_FAILURE):
                self._side_step(step)
        for step in self._stage(Stage.FINALLY):
            if not self._side_step(step) and self.report.outcome != "failed":
                self.report.outcome = "failed"
                self.report.failed_step = step.name
                self.report.error = self.report.error or Exception(self.record_of[step.name].summary)
        self.attempt.status = (
            self.report.outcome if self.report.outcome in ("passed", "failed") else "stopped"
        )
        self._save()
        return self.report

    def _stage(self, stage: Stage) -> list[BaseStep]:
        return [s for s in self.ordered if s.stage is stage]

    def _main_step(self, step: BaseStep) -> bool:
        """Run one main step; False ends the main stages."""
        record = self.record_of[step.name]
        if not step.applies(self.ctx):
            record.status = "not_applicable"
            return True
        earlier = self._passed_earlier(step)
        if earlier is not None:
            record.status, record.summary = "passed_earlier", f"passed earlier ({self.attempt.id})"
            self.ctx.outputs[step.name] = dict(earlier.outputs)
            return True
        before = self.ctx.head
        try:
            result = step.run(self.ctx)
        except Stop as stop:
            record.status, record.summary = "stopped", str(stop)
            self.report.outcome, self.report.message = stop.outcome, str(stop)
            return False
        except Exception as error:  # a step may fail in any way; report it, don't crash
            record.status, record.summary = "failed", str(error)
            self.report.outcome = "failed"
            self.report.failed_step, self.report.error = step.name, error
            return False
        record.status, record.summary, record.warnings = "passed", result.summary, result.warnings
        self.ctx.outputs[step.name] = dict(result.outputs)
        self._passed(step, before, result.outputs)
        return True

    def _passed_earlier(self, step: BaseStep) -> PassedStep | None:
        if step.always or step.name in self.rerun or self.earlier is None:
            return None
        # Same release means same tag: until the tag is known, nothing counts as passed.
        if self.ctx.tag is None or self.ctx.tag != self.earlier.tag:
            return None
        earlier = self.attempt.passed.get(step.name)
        if earlier is None or earlier.fingerprint != step.fingerprint():
            return None
        return earlier

    def _passed(self, step: BaseStep, before: str, outputs: dict[str, str]) -> None:
        self._follow_tag()
        self.attempt.passed.pop(step.name, None)  # re-insert: dict order is passing order
        self.attempt.passed[step.name] = PassedStep(step.fingerprint(), before, self.ctx.head, dict(outputs))
        self.passed_this_run.append(step.name)
        self._save()

    def _follow_tag(self) -> None:
        """Once the tag is known: a different tag than the earlier attempt's is a new release."""
        if self.ctx.tag is None or self.attempt.tag == self.ctx.tag:
            return
        if self.attempt is self.earlier:
            fresh = Attempt.start(self.ctx.component, self.start_head)
            fresh.passed = {n: self.attempt.passed[n] for n in self.passed_this_run}
            self.attempt, self.earlier = fresh, None
            self.ctx.resume_tag = None
        self.attempt.tag = self.ctx.tag

    def _undo(self) -> None:
        for name in reversed(list(self.attempt.passed)):
            step = self.by_name.get(name)
            if step is None:
                continue
            if step.irreversible:
                break
            record = self.record_of[name]
            try:
                step.undo(self.ctx)
            except Exception as error:  # best effort: report and carry on undoing
                record.warnings.append(f"undo failed: {error}")
                continue
            record.status = "undone"
            del self.attempt.passed[name]

    def _side_step(self, step: BaseStep) -> bool:
        """An `on-failure` or `finally` step: always runs, never skipped, never undone."""
        record = self.record_of[step.name]
        if not step.applies(self.ctx):
            record.status = "not_applicable"
            return True
        try:
            result = step.run(self.ctx)
        except Exception as error:  # report it; the other side steps still run
            record.status, record.summary = "failed", str(error)
            return False
        record.status, record.summary, record.warnings = "passed", result.summary, result.warnings
        return True

    def _save(self) -> None:
        if self.records is not None:
            self.records.save(self.attempt)

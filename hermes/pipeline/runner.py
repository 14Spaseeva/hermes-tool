"""Preview or run a release pipeline (ADR 0009).

- Preview: every applicable step's `preview`, nothing else; no records are read or written.
- Apply: run each step; skip steps that passed earlier in the same attempt; on failure undo
  back to the most recent irreversible step, then run `on-failure`, then `finally`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from hermes.pipeline.model import (
    MAIN_STAGES,
    BaseStep,
    RunContext,
    RunReport,
    Stage,
    StepFailed,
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
    on_step: Callable[[StepRecord], None] | None = None,
) -> RunReport:
    """`on_step` is called with a step's record as it starts and as it ends, so a UI can show
    the run (or a dry run: the preview) live."""
    ordered = order_steps(steps)
    main = [s for s in ordered if s.stage in MAIN_STAGES]
    ctx.dry_run = not apply
    point = next((s.name for s in main if s.irreversible and _applies_or_true(s, ctx)), None)
    if not apply:
        return _preview(main, ctx, point, on_step)
    return _Run(ordered, ctx, records, rerun, point, on_step).execute()


def _applies_or_true(step: BaseStep, ctx: RunContext) -> bool:
    try:
        return step.applies(ctx)
    except Exception:  # the run itself reports it; for the preview's marker, assume it applies
        return True


def _preview(main: list[BaseStep], ctx: RunContext, point: str | None, on_step=None) -> RunReport:
    report = RunReport("passed", [StepRecord(s.name, s.stage, "not_run") for s in main],
                       point_of_no_return=point)

    def emit(record: StepRecord) -> None:
        if on_step is not None:
            try:
                on_step(record)
            except Exception:  # a display problem must never change the result
                pass

    for record, step in zip(report.steps, main):
        try:
            if not step.applies(ctx):
                record.status = "not_applicable"
                emit(record)
                continue
            record.status = "running"
            emit(record)
            result = step.preview(ctx)
        except Stop as stop:
            record.status, record.summary, record.warnings = "stopped", str(stop), stop.warnings
            report.outcome, report.message, report.details = stop.outcome, str(stop), stop.details
            emit(record)
            break
        except Exception as error:  # a step may fail in any way; report it, don't crash
            record.status, record.summary = "failed", str(error)
            report.outcome, report.failed_step, report.error = "failed", step.name, error
            emit(record)
            break
        record.status, record.summary, record.warnings = "passed", result.summary, result.warnings
        ctx.outputs[step.name] = dict(result.outputs)
        emit(record)
    return report


class _Run:
    def __init__(self, ordered, ctx, records, rerun, point, on_step=None):
        self.ordered = ordered
        self.on_step = on_step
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
        self.led_here = _led_to(self.earlier, ctx.head)

    def execute(self) -> RunReport:
        for step in (s for s in self.ordered if s.stage in MAIN_STAGES):
            if not self._main_step(step):
                break
        # The release's own result; a failing `finally` step doesn't reopen a finished release.
        main_outcome = self.report.outcome
        if main_outcome == "failed":
            self._undo()
            self.ctx.failed_step = self.report.failed_step
            for step in self._stage(Stage.ON_FAILURE):
                self._side_step(step)
        for step in self._stage(Stage.FINALLY):
            if not self._side_step(step) and self.report.outcome != "failed":
                self.report.outcome = "failed"
                self.report.failed_step = step.name
                self.report.error = StepFailed(self.record_of[step.name].summary)
        self.attempt.status = main_outcome if main_outcome in ("passed", "failed") else "stopped"
        self._save()
        return self.report

    def _stage(self, stage: Stage) -> list[BaseStep]:
        return [s for s in self.ordered if s.stage is stage]

    def _main_step(self, step: BaseStep) -> bool:
        """Run one main step; False ends the main stages."""
        record = self.record_of[step.name]
        try:
            applies = step.applies(self.ctx)
        except Exception as error:  # a broken condition fails the step, not the whole run
            return self._failed(step, record, error)
        if not applies:
            record.status = "not_applicable"
            self._emit(record)
            return True
        earlier = self._passed_earlier(step)
        if earlier is not None:
            record.status, record.summary = "passed_earlier", f"passed earlier ({self.attempt.id})"
            self.ctx.outputs[step.name] = dict(earlier.outputs)
            self._emit(record)
            return True
        before = self.ctx.head
        self._start(record)
        try:
            result = step.run(self.ctx)
        except Stop as stop:
            record.status, record.summary, record.warnings = "stopped", str(stop), stop.warnings
            self.report.outcome, self.report.message = stop.outcome, str(stop)
            self.report.details = stop.details
            self._emit(record)
            return False
        except Exception as error:  # a step may fail in any way; report it, don't crash
            return self._failed(step, record, error)
        record.status, record.summary, record.warnings = "passed", result.summary, result.warnings
        self.ctx.outputs[step.name] = dict(result.outputs)
        self._passed(step, before, result.outputs)
        self._emit(record)
        return True

    def _start(self, record: StepRecord) -> None:
        record.status = "running"
        self._emit(record)

    def _emit(self, record: StepRecord) -> None:
        if self.on_step is None:
            return
        try:
            self.on_step(record)
        except Exception:  # a display problem must never change the release
            pass

    def _failed(self, step: BaseStep, record: StepRecord, error: Exception) -> bool:
        record.status, record.summary = "failed", str(error)
        self.report.outcome = "failed"
        self.report.failed_step, self.report.error = step.name, error
        self._emit(record)
        return False

    def _passed_earlier(self, step: BaseStep) -> PassedStep | None:
        if step.always or step.name in self.rerun or self.earlier is None:
            return None
        # Same release means same tag: until the tag is known, nothing counts as passed.
        if self.ctx.tag is None or self.ctx.tag != self.earlier.tag:
            return None
        earlier = self.attempt.passed.get(step.name)
        if earlier is None or earlier.fingerprint != step.fingerprint():
            return None
        # Only steps whose work led to where this run started: from any other commit, a step's
        # effect (a commit) is missing.
        if step.name not in self.led_here:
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
        # Pipeline order, not passing order: a step that ran again on a retry is still before
        # an irreversible step that passed in an earlier run.
        for step in reversed([s for s in self.ordered if s.stage in MAIN_STAGES]):
            if step.name not in self.attempt.passed:
                continue
            if step.irreversible:
                break
            if not step.undoable:
                continue
            record = self.record_of[step.name]
            try:
                step.undo(self.ctx)
            except Exception as error:
                # Stop here: undoing earlier steps (a commit) under one that's still in place
                # (a tag) would leave it pointing at a commit that's gone.
                record.warnings.append(f"undo failed: {error}")
                break
            record.status = "undone"
            del self.attempt.passed[step.name]
            self._emit(record)

    def _side_step(self, step: BaseStep) -> bool:
        """An `on-failure` or `finally` step: always runs, never skipped, never undone."""
        record = self.record_of[step.name]
        try:
            if not step.applies(self.ctx):
                record.status = "not_applicable"
                self._emit(record)
                return True
            self._start(record)
            result = step.run(self.ctx)
        except Exception as error:  # report it; the other side steps still run
            record.status, record.summary = "failed", str(error)
            self._emit(record)
            return False
        record.status, record.summary, record.warnings = "passed", result.summary, result.warnings
        self._emit(record)
        return True

    def _save(self) -> None:
        if self.records is None:
            return
        try:
            self.records.save(self.attempt)
        except OSError as error:
            # Without the record a retry repeats steps, which is safe; crashing mid-release isn't.
            warning = f"run record not saved: {error}"
            if warning not in self.report.warnings:
                self.report.warnings.append(warning)


def _led_to(attempt: Attempt | None, head: str) -> set[str]:
    """The passed steps of `attempt` whose work led to `head`.

    Steps passed in order, each leaving HEAD on some commit. Those up to the last one that left
    HEAD on `head` (or, from the base commit, those before the first commit) led here; the steps
    after it built on a commit this run doesn't have.
    """
    if attempt is None:
        return set()
    passed = list(attempt.passed.items())
    last = max((i for i, (_, step) in enumerate(passed) if step.after == head), default=-1)
    return {name for name, _ in passed[: last + 1]}

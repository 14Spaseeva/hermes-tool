"""Unit: the pipeline engine (S7a, ADR 0009), with fake steps and no git.

The engine orders steps, previews or runs them, undoes on failure back to the last
irreversible step, and skips steps that passed earlier in the same attempt.
"""

from __future__ import annotations

import unittest
from dataclasses import dataclass, field

from hermes.pipeline import (
    ALL,
    BaseStep,
    ConfigError,
    MemoryRecords,
    RunContext,
    Stage,
    Stop,
    StepFailed,
    StepResult,
    order_steps,
    run_pipeline,
)


@dataclass
class Fake(BaseStep):
    """A step that logs each call to `log`; behaviour is set per test."""

    log: list = field(default_factory=list, repr=False, compare=False)
    fail: bool = False  # run() fails
    fail_preview: bool = False
    stop: str | None = None  # run() and preview() stop the release with this message
    outputs: dict = field(default_factory=dict)
    commit_to: str | None = None  # run() moves HEAD here, like a `prepare` commit
    sets_tag: str | None = None  # like the default `plan` step
    only_for: tuple = ()

    def applies(self, ctx):
        return not self.only_for or ctx.component in self.only_for

    def _result(self, ctx):
        if self.sets_tag:
            ctx.tag = self.sets_tag
        if self.stop:
            raise Stop(self.stop)
        return StepResult(f"{self.name} done", dict(self.outputs))

    def preview(self, ctx):
        self.log.append(f"preview {self.name}")
        if self.fail_preview:
            raise StepFailed(f"{self.name} would fail")
        return self._result(ctx)

    def run(self, ctx):
        self.log.append(f"run {self.name}")
        if self.fail:
            raise StepFailed(f"{self.name} failed")
        if self.commit_to:
            ctx.head = self.commit_to
        return self._result(ctx)

    def undo(self, ctx):
        self.log.append(f"undo {self.name}")


def steps(log, *specs):
    """specs: (name, stage, {extra fields})."""
    return [Fake(name=n, stage=s, log=log, **(extra[0] if extra else {})) for n, s, *extra in specs]


def ctx(head="c1", component="core"):
    return RunContext(component=component, head=head)


P, PL, PR, V, T, PU, N, F, FIN = (
    Stage.PREFLIGHT, Stage.PLAN, Stage.PREPARE, Stage.VERIFY, Stage.TAG, Stage.PUBLISH,
    Stage.NOTIFY, Stage.ON_FAILURE, Stage.FINALLY,
)


class Order(unittest.TestCase):
    def names(self, *specs):
        return [s.name for s in order_steps(steps([], *specs))]

    def test_stage_order_wins_over_listed_order(self):
        self.assertEqual(
            self.names(("n", N), ("t", T), ("p", P), ("v", V), ("pu", PU), ("pl", PL), ("pr", PR)),
            ["p", "pl", "pr", "v", "t", "pu", "n"],
        )

    def test_listed_order_inside_a_stage(self):
        self.assertEqual(self.names(("b", V), ("a", V), ("c", V)), ["b", "a", "c"])

    def test_before_and_after_place_a_step_next_to_another(self):
        self.assertEqual(
            self.names(("tag", T), ("sign", T, {"after": "tag"}), ("lint", T, {"before": "tag"})),
            ["lint", "tag", "sign"],
        )

    def test_several_steps_after_the_same_one_keep_their_listed_order(self):
        self.assertEqual(
            self.names(("tag", T), ("x", T, {"after": "tag"}), ("y", T, {"after": "tag"}), ("z", T)),
            ["tag", "x", "y", "z"],
        )

    def test_a_chain_of_anchors(self):
        self.assertEqual(
            self.names(("b", T, {"after": "a"}), ("a", T, {"after": "tag"}), ("tag", T)),
            ["tag", "a", "b"],
        )

    def test_on_failure_and_finally_are_not_main_stages(self):
        self.assertEqual(self.names(("fin", FIN), ("f", F), ("t", T)), ["t", "f", "fin"])

    def test_config_errors(self):
        cases = {
            "duplicate name": [("a", T), ("a", V)],
            "unknown anchor": [("a", T, {"after": "nope"})],
            "anchor in another stage": [("a", T), ("b", V, {"before": "a"})],
            "both before and after": [("a", T), ("b", T, {"before": "a", "after": "a"})],
            "cycle": [("a", T, {"after": "b"}), ("b", T, {"after": "a"})],
        }
        for label, specs in cases.items():
            with self.subTest(label):
                with self.assertRaises(ConfigError):
                    order_steps(steps([], *specs))


class Preview(unittest.TestCase):
    def test_previews_every_applicable_step_and_runs_nothing(self):
        log = []
        report = run_pipeline(
            steps(log, ("a", P), ("b", V, {"only_for": ("web",)}), ("c", T), ("f", F), ("fin", FIN)),
            ctx(), apply=False,
        )
        self.assertEqual(report.outcome, "passed")
        self.assertEqual(log, ["preview a", "preview c"])
        self.assertEqual([(s.name, s.status) for s in report.steps],
                         [("a", "passed"), ("b", "not_applicable"), ("c", "passed")])

    def test_point_of_no_return_is_the_first_irreversible_step(self):
        report = run_pipeline(
            steps([], ("t", T), ("push", PU, {"irreversible": True}), ("gh", PU, {"irreversible": True})),
            ctx(), apply=False,
        )
        self.assertEqual(report.point_of_no_return, "push")

    def test_a_preview_failure_stops_and_reports_the_step(self):
        log = []
        report = run_pipeline(steps(log, ("a", P), ("b", V, {"fail_preview": True}), ("c", T)),
                              ctx(), apply=False)
        self.assertEqual((report.outcome, report.failed_step), ("failed", "b"))
        self.assertEqual(str(report.error), "b would fail")
        self.assertEqual(log, ["preview a", "preview b"])


class Apply(unittest.TestCase):
    def test_runs_in_order_and_collects_outputs(self):
        log = []
        c = ctx()
        report = run_pipeline(steps(log, ("b", T), ("a", P, {"outputs": {"url": "x"}})), c, apply=True)
        self.assertEqual(report.outcome, "passed")
        self.assertEqual(log, ["run a", "run b"])
        self.assertEqual(c.outputs, {"a": {"url": "x"}, "b": {}})

    def test_stop_ends_the_release_successfully_and_still_runs_finally(self):
        log = []
        report = run_pipeline(
            steps(log, ("plan", PL, {"stop": "nothing to release for web"}), ("t", T),
                  ("f", F), ("fin", FIN)),
            ctx(), apply=True,
        )
        self.assertEqual((report.outcome, report.message), ("stopped", "nothing to release for web"))
        self.assertEqual(log, ["run plan", "run fin"])


class Failure(unittest.TestCase):
    def test_undo_in_reverse_then_on_failure_then_finally(self):
        log = []
        c = ctx()
        report = run_pipeline(
            steps(log, ("a", PR), ("b", V), ("c", V, {"fail": True}), ("d", T),
                  ("alert", F), ("fin", FIN)),
            c, apply=True,
        )
        self.assertEqual((report.outcome, report.failed_step), ("failed", "c"))
        self.assertEqual(log, ["run a", "run b", "run c", "undo b", "undo a", "run alert", "run fin"])
        self.assertEqual(c.failed_step, "c")
        self.assertEqual({s.name: s.status for s in report.steps},
                         {"a": "undone", "b": "undone", "c": "failed", "d": "not_run",
                          "alert": "passed", "fin": "passed"})

    def test_undo_stops_at_the_most_recent_irreversible_step(self):
        log = []
        run_pipeline(
            steps(log, ("a", PR), ("t", T), ("push", PU, {"irreversible": True}),
                  ("gh", PU), ("slack", N, {"fail": True})),
            ctx(), apply=True,
        )
        self.assertEqual(log, ["run a", "run t", "run push", "run gh", "run slack", "undo gh"])


class PassedStepsDontRunAgain(unittest.TestCase):
    """ADR 0009: same component, tag and base commit -> steps that passed are skipped."""

    def pipeline(self, log, *, fail_slack=True, push_extra=None):
        return steps(
            log,
            ("check", P, {"always": True}),
            ("plan", PL, {"always": True, "sets_tag": "core/v2.0.0"}),
            ("changelog", PR, {"commit_to": "c2"}),
            ("test", V),
            ("tag", T),
            ("push", PU, {"irreversible": True, **(push_extra or {})}),
            ("slack", N, {"fail": fail_slack}),
            ("fin", FIN),
        )

    def first_failed_run(self, records):
        log = []
        report = run_pipeline(self.pipeline(log), ctx("c1"), apply=True, records=records)
        self.assertEqual(report.outcome, "failed")
        return log

    def test_retry_skips_what_passed_and_runs_always_steps_and_finally(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        # HEAD is now the commit the `changelog` step left.
        report = run_pipeline(self.pipeline(log, fail_slack=False), ctx("c2"), apply=True, records=records)
        self.assertEqual(report.outcome, "passed")
        self.assertEqual(log, ["run check", "run plan", "run slack", "run fin"])
        self.assertEqual({s.name: s.status for s in report.steps}["changelog"], "passed_earlier")

    def test_an_always_step_after_plan_runs_on_every_retry(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        pipeline = self.pipeline(log, fail_slack=False)
        pipeline[3].always = True  # `test`
        records.attempts[next(iter(records.attempts))].passed["test"].fingerprint = pipeline[3].fingerprint()
        run_pipeline(pipeline, ctx("c2"), apply=True, records=records)
        self.assertIn("run test", log)
        self.assertNotIn("run changelog", log)

    def test_retry_from_the_base_commit_also_continues(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False), ctx("c1"), apply=True, records=records)
        self.assertNotIn("run changelog", log)

    def test_outputs_of_skipped_steps_are_restored(self):
        records = MemoryRecords()
        log = []
        run_pipeline(self.pipeline(log, push_extra={"outputs": {"url": "u"}}), ctx("c1"),
                     apply=True, records=records)
        c = ctx("c2")
        log = []
        report = run_pipeline(self.pipeline(log, fail_slack=False, push_extra={"outputs": {"url": "u"}}),
                              c, apply=True, records=records)
        self.assertNotIn("run push", log)
        self.assertEqual({s.name: s.status for s in report.steps}["push"], "passed_earlier")
        self.assertEqual(c.outputs["push"], {"url": "u"})

    def test_a_new_commit_runs_everything_again(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False), ctx("c9"), apply=True, records=records)
        self.assertIn("run changelog", log)
        self.assertIn("run push", log)

    def test_a_different_tag_is_a_different_release(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        pipeline = self.pipeline(log, fail_slack=False)
        pipeline[1].sets_tag = "core/v3.0.0"
        run_pipeline(pipeline, ctx("c2"), apply=True, records=records)
        self.assertIn("run push", log)

    def test_a_changed_step_runs_again(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False, push_extra={"outputs": {"new": "1"}}),
                     ctx("c2"), apply=True, records=records)
        self.assertIn("run push", log)
        self.assertNotIn("run test", log)

    def test_rerun_one_step_or_all(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False), ctx("c2"), apply=True, records=records,
                     rerun=frozenset({"test"}))
        self.assertIn("run test", log)
        self.assertNotIn("run changelog", log)

        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False), ctx("c2"), apply=True, records=records,
                     rerun=ALL)
        self.assertIn("run changelog", log)

    def test_undone_steps_are_not_passed(self):
        records = MemoryRecords()
        log = []
        pipeline = self.pipeline(log)
        pipeline[3].fail = True  # `test` fails: `changelog` is undone, HEAD goes back to c1
        run_pipeline(pipeline, ctx("c1"), apply=True, records=records)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False), ctx("c1"), apply=True, records=records)
        self.assertIn("run changelog", log)

    def test_a_finished_release_is_not_continued(self):
        records = MemoryRecords()
        run_pipeline(self.pipeline([], fail_slack=False), ctx("c1"), apply=True, records=records)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False), ctx("c2"), apply=True, records=records)
        self.assertIn("run test", log)

    def test_the_resumed_attempt_is_offered_to_the_plan_step(self):
        # The default `plan` step needs it: on a retry the tag may already be on HEAD.
        records = MemoryRecords()
        self.first_failed_run(records)
        c = ctx("c2")
        run_pipeline(self.pipeline([], fail_slack=False), c, apply=True, records=records)
        self.assertEqual(c.resume_tag, "core/v2.0.0")

    def test_preview_reads_no_records_and_writes_none(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        saved = len(records.attempts)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False), ctx("c2"), apply=False, records=records)
        self.assertIn("preview changelog", log)
        self.assertEqual(len(records.attempts), saved)


if __name__ == "__main__":
    unittest.main()

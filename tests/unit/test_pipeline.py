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

    undoable = True

    log: list = field(default_factory=list, repr=False, compare=False)
    fail: bool = False  # run() fails
    fail_preview: bool = False
    stop: str | None = None  # run() and preview() stop the release with this message
    outputs: dict = field(default_factory=dict)
    commit_to: str | None = field(default=None, repr=False)  # run() moves HEAD, like a commit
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

    def test_stop_keeps_its_outcome_warnings_and_details(self):
        class Stopper(Fake):
            def run(self, ctx):
                raise Stop("already released core/v2.0.0 at HEAD (abc1234)", "already_released",
                           warnings=["w"], details={"tag": "core/v2.0.0"})

            preview = run

        for apply in (False, True):
            with self.subTest(apply=apply):
                report = run_pipeline([Stopper(name="plan", stage=PL)], ctx(), apply=apply)
                self.assertEqual(report.outcome, "already_released")
                self.assertEqual(report.details, {"tag": "core/v2.0.0"})
                self.assertEqual(report.steps[0].warnings, ["w"])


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

    def test_a_step_with_nothing_to_undo_stays_passed(self):
        # A command step (a `prepare` commit, tests) has no undo: it isn't "undone", so a
        # retry doesn't repeat it.
        class NoUndo(BaseStep):
            def run(self, ctx):
                return StepResult("done")

        log = []
        steps_ = [NoUndo(name="commit", stage=PR)] + steps(log, ("t", T), ("up", PU, {"fail": True}))
        records = MemoryRecords()
        report = run_pipeline(steps_, ctx(), apply=True, records=records)
        self.assertEqual({s.name: s.status for s in report.steps}["commit"], "passed")
        self.assertIn("undo t", log)
        [attempt] = records.attempts.values()
        self.assertIn("commit", attempt.passed)

    def test_undo_stops_at_the_most_recent_irreversible_step(self):
        log = []
        run_pipeline(
            steps(log, ("a", PR), ("t", T), ("push", PU, {"irreversible": True}),
                  ("gh", PU), ("slack", N, {"fail": True})),
            ctx(), apply=True,
        )
        self.assertEqual(log, ["run a", "run t", "run push", "run gh", "run slack", "undo gh"])


class Robustness(unittest.TestCase):
    def test_an_exception_in_applies_is_a_step_failure(self):
        class Bad(Fake):
            def applies(self, ctx):
                raise RuntimeError("bad condition")

        log = []
        steps_ = steps(log, ("a", PR), ("f", F), ("fin", FIN))
        steps_.insert(1, Bad(name="b", stage=V, log=log))
        report = run_pipeline(steps_, ctx(), apply=True)
        self.assertEqual((report.outcome, report.failed_step), ("failed", "b"))
        self.assertEqual(log, ["run a", "undo a", "run f", "run fin"])

    def test_undo_stops_at_the_first_undo_that_fails(self):
        class CantUndo(Fake):
            def undo(self, ctx):
                raise RuntimeError("tag is protected")

        log = []
        steps_ = steps(log, ("a", PR), ("c", V, {"fail": True}))
        steps_.insert(1, CantUndo(name="t", stage=PR, log=log))
        report = run_pipeline(steps_, ctx(), apply=True)
        self.assertNotIn("undo a", log)
        self.assertEqual({s.name: s.status for s in report.steps}["a"], "passed")
        self.assertIn("undo failed: tag is protected", {s.name: s for s in report.steps}["t"].warnings)

    def test_failures_in_on_failure_and_finally_dont_skip_the_others(self):
        log = []
        report = run_pipeline(
            steps(log, ("c", V, {"fail": True}), ("f1", F, {"fail": True}), ("f2", F),
                  ("fin1", FIN, {"fail": True}), ("fin2", FIN)),
            ctx(), apply=True,
        )
        self.assertEqual(log, ["run c", "run f1", "run f2", "run fin1", "run fin2"])
        self.assertEqual(report.failed_step, "c")

    def test_several_steps_before_the_same_one_keep_their_listed_order(self):
        names = [s.name for s in order_steps(steps([], ("tag", T), ("x", T, {"before": "tag"}),
                                                   ("y", T, {"before": "tag"})))]
        self.assertEqual(names, ["x", "y", "tag"])

    def test_the_fingerprint_ignores_placement_and_flags(self):
        a = Fake(name="s", stage=V)
        b = Fake(name="s", stage=V, after="x", always=True, irreversible=True)
        self.assertEqual(a.fingerprint(), b.fingerprint())
        self.assertNotEqual(a.fingerprint(), Fake(name="s", stage=V, outputs={"k": "v"}).fingerprint())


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

    def test_retry_from_the_base_commit_redoes_the_step_that_moved_head(self):
        # HEAD is back on c1, so the `changelog` commit isn't there: skipping it would release
        # the wrong commit. A step counts as passed only where it left HEAD.
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        pipeline = self.pipeline(log, fail_slack=False)
        pipeline[2].commit_to = "c3"  # a new commit gets a new hash
        run_pipeline(pipeline, ctx("c1"), apply=True, records=records)
        self.assertIn("run changelog", log)
        self.assertIn("run test", log)  # it passed on c2; HEAD is c3 now

    def test_a_step_that_passed_before_the_commit_isnt_repeated_after_it(self):
        # `lint` passed on c1, then `changelog` committed c2, then `slack` failed. HEAD is c2,
        # which `lint`'s run led to: it counts as passed. From c1 it does too; `changelog` doesn't.
        def pipeline(log):
            p = self.pipeline(log, fail_slack=False)
            p.insert(2, Fake(name="lint", stage=PR, log=log))
            return p

        for head, runs_changelog in (("c2", False), ("c1", True)):
            with self.subTest(head=head):
                records = MemoryRecords()
                first = pipeline([])
                first[-2].fail = True  # `slack`
                run_pipeline(first, ctx("c1"), apply=True, records=records)
                log = []
                run_pipeline(pipeline(log), ctx(head), apply=True, records=records)
                self.assertNotIn("run lint", log)
                self.assertEqual("run changelog" in log, runs_changelog)

    def test_undo_follows_pipeline_order_even_after_a_step_ran_again(self):
        # Retry runs `changelog` again (--rerun), then `slack` fails after `push`: nothing
        # before the irreversible `push` may be undone.
        records = MemoryRecords()
        self.first_failed_run(records)
        log = []
        run_pipeline(self.pipeline(log), ctx("c2"), apply=True, records=records,
                     rerun=frozenset({"changelog"}))
        self.assertIn("run changelog", log)
        self.assertNotIn("undo changelog", log)

    def test_a_newer_finished_attempt_hides_an_older_failed_one(self):
        records = MemoryRecords()
        self.first_failed_run(records)
        run_pipeline(self.pipeline([], fail_slack=False), ctx("c2"), apply=True, records=records,
                     rerun=ALL)
        log = []
        c = ctx("c2")
        run_pipeline(self.pipeline(log, fail_slack=False), c, apply=True, records=records)
        self.assertIsNone(c.resume_tag)
        self.assertIn("run push", log)

    def test_an_interrupted_attempt_can_be_continued(self):
        records = MemoryRecords()
        log = []
        pipeline = self.pipeline(log)

        def interrupt(ctx):
            raise KeyboardInterrupt

        pipeline[4].run = interrupt  # `tag`
        with self.assertRaises(KeyboardInterrupt):
            run_pipeline(pipeline, ctx("c1"), apply=True, records=records)
        log = []
        run_pipeline(self.pipeline(log, fail_slack=False), ctx("c2"), apply=True, records=records)
        self.assertNotIn("run changelog", log)
        self.assertIn("run tag", log)

    def test_a_failing_finally_reports_a_step_failure(self):
        pipeline = self.pipeline([], fail_slack=False)
        pipeline[-1].fail = True
        report = run_pipeline(pipeline, ctx("c1"), apply=True)
        self.assertIsInstance(report.error, StepFailed)

    def test_a_failing_finally_doesnt_reopen_a_finished_release(self):
        records = MemoryRecords()
        pipeline = self.pipeline([], fail_slack=False)
        pipeline[-1].fail = True  # `fin`
        report = run_pipeline(pipeline, ctx("c1"), apply=True, records=records)
        self.assertEqual((report.outcome, report.failed_step), ("failed", "fin"))
        [attempt] = records.attempts.values()
        self.assertEqual(attempt.status, "passed")

    def test_a_record_that_cant_be_saved_is_a_warning_not_a_crash(self):
        class Broken(MemoryRecords):
            def save(self, attempt):
                raise OSError("disk full")

        log = []
        report = run_pipeline(self.pipeline(log, fail_slack=False), ctx("c1"), apply=True,
                              records=Broken())
        self.assertEqual(report.outcome, "passed")
        self.assertIn("run fin", log)
        self.assertTrue(any("disk full" in w for w in report.warnings))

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


class Events(unittest.TestCase):
    """`on_step` lets the UI stream a run live (S9): each step as it starts and as it ends."""

    def test_each_step_is_reported_when_it_starts_and_when_it_ends(self):
        events = []
        run_pipeline(
            steps([], ("a", P), ("b", V, {"fail": True}), ("t", T), ("alert", F)),
            ctx(), apply=True,
            on_step=lambda record: events.append((record.name, record.status)),
        )
        self.assertEqual(events, [
            ("a", "running"), ("a", "passed"),
            ("b", "running"), ("b", "failed"),
            ("a", "undone"),
            ("alert", "running"), ("alert", "passed"),
        ])

    def test_skipped_steps_are_reported_once(self):
        class Kept(Fake):
            undoable = False

        def pipeline():
            return [Fake(name="p", stage=PL, sets_tag="core/v1.0.0"), Kept(name="k", stage=PR),
                    Fake(name="a", stage=V, only_for=("web",))]

        records = MemoryRecords()
        run_pipeline(pipeline() + [Fake(name="up", stage=PU, fail=True)], ctx(), apply=True, records=records)
        events = []
        run_pipeline(pipeline() + [Fake(name="up", stage=PU)], ctx(), apply=True, records=records,
                     on_step=lambda record: events.append((record.name, record.status)))
        self.assertEqual(events, [
            ("p", "running"), ("p", "passed"), ("k", "passed_earlier"), ("a", "not_applicable"),
            ("up", "running"), ("up", "passed"),
        ])

    def test_a_broken_listener_doesnt_break_the_release(self):
        def boom(record):
            raise RuntimeError("listener bug")

        report = run_pipeline(steps([], ("a", P), ("t", T)), ctx(), apply=True, on_step=boom)
        self.assertEqual(report.outcome, "passed")


class PreviewEvents(unittest.TestCase):
    """A dry run in the UI streams the preview like a run (on_step also when apply=False)."""

    def test_each_previewed_step_is_reported(self):
        events = []
        run_pipeline(
            steps([], ("a", P), ("w", V, {"only_for": ("web",)}), ("b", T, {"fail_preview": True}), ("c", PU)),
            ctx(), apply=False,
            on_step=lambda record: events.append((record.name, record.status)),
        )
        self.assertEqual(events, [
            ("a", "running"), ("a", "passed"), ("w", "not_applicable"), ("b", "running"), ("b", "failed"),
        ])

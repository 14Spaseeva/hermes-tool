"""The default steps (ADR 0009): always in the pipeline, built on `app`, so ADRs 0002–0008 hold.

    preflight  check-shallow, check-tree, check-identity
    plan       plan
    tag        tag

ADR 0007: "already released" and "nothing to release" come before every check. So the tree
and identity checks pass when the release would write nothing, and `plan` stops the run.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from hermes import app
from hermes.pipeline.model import BaseStep, RunContext, Stage, StepFailed, StepResult, Stop

NOT_NEEDED = "not needed: nothing will be written"


class _Release:
    """What the default steps of one run share: the GitPort, and the no-op check, once per HEAD."""

    def __init__(self, git: app.GitPort, component: str):
        self.git = git
        self.component = component
        self._noop: tuple[str, app.ReleaseResult | None] | None = None

    def noop(self, ctx: RunContext) -> app.ReleaseResult | None:
        """The outcome that writes nothing, unless this run continues the attempt that made it."""
        if self._noop is None or self._noop[0] != ctx.head:
            self._noop = (ctx.head, app.release_noop(self.git, self.component))
        found = self._noop[1]
        if self.resumes(ctx, found):
            return None
        return found

    @staticmethod
    def resumes(ctx: RunContext, found: app.ReleaseResult | None) -> bool:
        # A retry after a later step failed: the tag this attempt made is already on HEAD.
        return (
            found is not None
            and found.outcome is app.Outcome.ALREADY_RELEASED
            and ctx.resume_tag is not None
            and found.tag == ctx.resume_tag
        )


@dataclass
class _Default(BaseStep):
    release: _Release | None = field(default=None, repr=False)

    def preview(self, ctx: RunContext) -> StepResult:
        return self.run(ctx)  # the default checks only read


@dataclass
class CheckShallow(_Default):
    def run(self, ctx: RunContext) -> StepResult:
        # SubprocessGit.discover already refused a shallow clone (pitfall 10); a run that got
        # here has the full history. The step makes that rule visible in every run.
        return StepResult("full history")


@dataclass
class CheckTree(_Default):
    def run(self, ctx: RunContext) -> StepResult:
        if self.release.noop(ctx) is not None:
            return StepResult(NOT_NEEDED)
        dirty = self.release.git.dirty_paths()
        if dirty:
            raise app.DirtyTree(dirty)  # ADR 0003
        return StepResult("clean")


@dataclass
class CheckIdentity(_Default):
    def run(self, ctx: RunContext) -> StepResult:
        if self.release.noop(ctx) is not None:
            return StepResult(NOT_NEEDED)
        # `release`'s own dry run: its checks, in its order (ADR 0007) - uncommitted changes,
        # the version tag on another commit, then the identity - so the first refusal is the
        # one `release` would give.
        result = app.release(self.release.git, self.release.component, apply=False)
        if result.outcome is app.Outcome.WOULD_CREATE:
            return StepResult("committer identity set")
        return StepResult(NOT_NEEDED)


@dataclass
class Plan(_Default):
    def run(self, ctx: RunContext) -> StepResult:
        git, component = self.release.git, self.release.component
        release_plan = app.changelog_plan(git, component)
        warnings = [
            f"ignoring non-conventional commit {s.short_hash}: {s.subject}" for s in release_plan.skipped
        ]
        noop = self.release.noop(ctx)
        if noop is not None and noop.outcome is app.Outcome.ALREADY_RELEASED:
            raise Stop(f"already released {noop.tag} at HEAD ({noop.head})", "already_released",
                       warnings=warnings, details={"tag": noop.tag})
        if noop is not None:
            raise Stop(f"nothing to release for {component}", "nothing_to_release", warnings=warnings)
        if ctx.resume_tag is not None and release_plan.next is None:
            # Continuing an attempt whose tag is on HEAD: that tag is the release.
            ctx.tag = ctx.resume_tag
            ctx.version = ctx.resume_tag.split("/v", 1)[1]
            return StepResult(f"continuing {ctx.tag}", {"version": ctx.version, "tag": ctx.tag}, warnings)
        ctx.plan = release_plan
        ctx.version = str(release_plan.next)
        ctx.tag = f"{component}/v{release_plan.next}"
        ctx.changelog = app.changelog_text(component, release_plan)
        return StepResult(
            f"{release_plan.current} -> {release_plan.next}",
            {"version": ctx.version, "tag": ctx.tag},
            warnings,
        )


@dataclass
class Tag(_Default):
    undoable = True
    def preview(self, ctx: RunContext) -> StepResult:
        return self._release(ctx, apply=False)

    def run(self, ctx: RunContext) -> StepResult:
        return self._release(ctx, apply=True)

    def _release(self, ctx: RunContext, *, apply: bool) -> StepResult:
        git, component = self.release.git, self.release.component
        # A `prepare` step may have committed since `plan`. Tag only the version that was
        # planned and previewed: if HEAD now gives another, refuse rather than tag it.
        check = app.release(git, component, apply=False)
        if check.tag != ctx.tag:
            now = check.tag or "nothing to release"
            raise StepFailed(
                f"the version changed after `plan`: it planned {ctx.tag}, HEAD now gives {now} "
                "(did a `prepare` step commit a change to the component?); nothing was tagged"
            )
        result = app.release(git, component, apply=True) if apply else check
        outputs = {"tag": result.tag or "", "head": result.head}
        if result.outcome is app.Outcome.CREATED:
            return StepResult(f"created tag {result.tag} at {result.head}", {**outputs, "created": "yes"})
        if result.outcome is app.Outcome.WOULD_CREATE:
            return StepResult(f"would create tag {result.tag} at {result.head}", {**outputs, "created": "no"})
        # Continuing an attempt whose tag is already on HEAD (see Plan): this release made it,
        # so a later failure still undoes it.
        made = "yes" if result.tag == ctx.resume_tag else "no"
        return StepResult(f"{result.tag} already on HEAD ({result.head})", {**outputs, "created": made})

    def undo(self, ctx: RunContext) -> None:
        made = ctx.outputs.get(self.name, {})
        if made.get("created") == "yes":
            self.release.git.delete_tag(made["tag"])


def default_steps(git: app.GitPort, component: str) -> list[BaseStep]:
    shared = _Release(git, component)
    return [
        CheckShallow("check-shallow", Stage.PREFLIGHT, always=True, release=shared),
        CheckTree("check-tree", Stage.PREFLIGHT, always=True, release=shared),
        CheckIdentity("check-identity", Stage.PREFLIGHT, always=True, release=shared),
        Plan("plan", Stage.PLAN, always=True, release=shared),
        Tag("tag", Stage.TAG, release=shared),
    ]

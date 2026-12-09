"""The pipeline's vocabulary: stages, the step contract, the run context and results (ADR 0009)."""

from __future__ import annotations

import enum
import hashlib
import json
from dataclasses import dataclass, field, fields
from typing import Any, ClassVar


class Stage(enum.Enum):
    PREFLIGHT = "preflight"
    PLAN = "plan"
    PREPARE = "prepare"
    VERIFY = "verify"
    TAG = "tag"
    PUBLISH = "publish"
    NOTIFY = "notify"
    ON_FAILURE = "on-failure"
    FINALLY = "finally"


# The order is a public contract (ADR 0009): a step added to a stage knows what has happened.
MAIN_STAGES = (
    Stage.PREFLIGHT, Stage.PLAN, Stage.PREPARE, Stage.VERIFY, Stage.TAG, Stage.PUBLISH, Stage.NOTIFY,
)


class ConfigError(Exception):
    """The steps can't be put in order: duplicate names, unknown or cyclic `before`/`after`."""


class StepFailed(Exception):
    """A step can't be done. `cause` keeps the original error, so the CLI can map its exit code."""

    def __init__(self, message: str, cause: Exception | None = None):
        super().__init__(message)
        self.cause = cause


class Stop(Exception):
    """Ends the release early, successfully: "nothing to release", "already released"."""

    def __init__(self, message: str, outcome: str = "stopped", *,
                 warnings: list[str] | tuple = (), details: dict | None = None):
        super().__init__(message)
        self.outcome = outcome
        self.warnings = list(warnings)
        self.details = dict(details or {})


@dataclass
class StepResult:
    summary: str
    outputs: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class RunContext:
    component: str
    head: str  # full hash; a `prepare` step that commits moves it
    dry_run: bool = True
    plan: Any = None  # the app's ReleasePlan, set by the `plan` step
    version: str | None = None
    tag: str | None = None
    changelog: str | None = None
    outputs: dict[str, dict[str, str]] = field(default_factory=dict)
    failed_step: str | None = None
    # The tag of an unfinished attempt this run may continue: on a retry, the default `plan`
    # step finds that tag already on HEAD and must carry on rather than stop.
    resume_tag: str | None = None


@dataclass
class BaseStep:
    """A step: override `preview` and `run` (and `undo` if it can be undone).

    Every step follows three rules: `preview` has no side effects and fails if `run` would;
    `run` is safe to run again; warnings are returned as data, not printed.
    """

    name: str
    stage: Stage
    before: str | None = None
    after: str | None = None
    irreversible: bool = False
    always: bool = False  # run on every retry, even after it passed

    def applies(self, ctx: RunContext) -> bool:
        return True

    def preview(self, ctx: RunContext) -> StepResult:
        raise NotImplementedError

    def run(self, ctx: RunContext) -> StepResult:
        raise NotImplementedError

    def undo(self, ctx: RunContext) -> None:
        """Best effort. Override it, and set `undoable`, if the step can be undone."""

    # A step with nothing to undo stays passed after a failure, so a retry doesn't repeat it.
    undoable: ClassVar[bool] = False

    def fingerprint(self) -> str:
        """Changes when what the step does changes, so a changed step runs again.

        Placement and flags (`before`, `after`, `always`, `irreversible`) don't change what it
        does. Fields with `repr=False` (a GitPort, shared state) are left out too: their `str()`
        would differ on every run.
        """
        data = {
            f.name: _plain(getattr(self, f.name))
            for f in fields(self)
            if f.repr and f.name not in _NOT_FINGERPRINTED
        }
        return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:16]


_NOT_FINGERPRINTED = frozenset({"before", "after", "always", "irreversible"})


def _plain(value: Any) -> Any:
    return value.value if isinstance(value, enum.Enum) else value


@dataclass
class StepRecord:
    name: str
    stage: Stage
    status: str  # running, passed, passed_earlier, failed, undone, not_applicable, not_run, stopped
    summary: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass
class RunReport:
    outcome: str  # passed, stopped, failed (or a Stop's own outcome)
    steps: list[StepRecord]
    message: str = ""
    failed_step: str | None = None
    error: Exception | None = None
    point_of_no_return: str | None = None
    details: dict = field(default_factory=dict)  # from a Stop, e.g. the tag already on HEAD
    warnings: list[str] = field(default_factory=list)  # about the run itself, not a step

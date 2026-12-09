"""Run records: which steps passed in which attempt, so a retry doesn't repeat them (ADR 0009).

An attempt is one release: component, tag and base commit (HEAD's full hash when it started).
Records are local and never shared between machines; every step is safe to run again anyway.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol


@dataclass
class PassedStep:
    fingerprint: str
    before: str  # HEAD when the step started
    after: str  # HEAD when it finished
    outputs: dict[str, str] = field(default_factory=dict)


@dataclass
class Attempt:
    id: str
    component: str
    base: str
    tag: str | None = None
    status: str = "running"  # running, failed, passed, stopped
    started: str = ""
    passed: dict[str, PassedStep] = field(default_factory=dict)  # in the order they passed

    @classmethod
    def start(cls, component: str, base: str) -> Attempt:
        now = datetime.now(timezone.utc)
        return cls(
            # Microseconds, so two attempts in the same second still sort by age.
            id=f"{now:%Y%m%dT%H%M%S%fZ}-{uuid.uuid4().hex[:8]}",
            component=component,
            base=base,
            started=now.isoformat(timespec="seconds"),
        )

    @property
    def left(self) -> str:
        """The commit the last passed step left: where a retry after a `prepare` commit is."""
        return next(reversed(self.passed.values())).after if self.passed else self.base

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> Attempt:
        passed = {name: PassedStep(**step) for name, step in data.pop("passed", {}).items()}
        return cls(**data, passed=passed)


class Records(Protocol):
    def unfinished(self, component: str, head: str) -> Attempt | None:
        """The attempt a run at `head` continues: the newest attempt for `component` at that
        commit, if it failed or was interrupted (`running`). A newer finished attempt hides
        older failed ones, so a finished release is never reopened."""

    def save(self, attempt: Attempt) -> None: ...


def _at(attempt: Attempt, component: str, head: str) -> bool:
    return attempt.component == component and head in (attempt.base, attempt.left)


def _open(attempt: Attempt | None) -> Attempt | None:
    return attempt if attempt is not None and attempt.status in ("failed", "running") else None


class MemoryRecords:
    def __init__(self) -> None:
        self.attempts: dict[str, Attempt] = {}

    def unfinished(self, component: str, head: str) -> Attempt | None:
        found = [a for a in self.attempts.values() if _at(a, component, head)]
        newest = _open(found[-1]) if found else None
        return Attempt.from_json(json.loads(json.dumps(newest.to_json()))) if newest else None

    def save(self, attempt: Attempt) -> None:
        self.attempts[attempt.id] = Attempt.from_json(json.loads(json.dumps(attempt.to_json())))


class FileRecords:
    """One JSON file per attempt in `<git dir>/hermes/runs/`: local, never committed."""

    def __init__(self, directory: Path):
        self.directory = directory

    def unfinished(self, component: str, head: str) -> Attempt | None:
        if not self.directory.is_dir():
            return None
        # Ids start with a UTC timestamp, so name order is age order.
        for path in sorted(self.directory.glob("*.json"), reverse=True):
            try:
                attempt = Attempt.from_json(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                continue  # a damaged record only costs a re-run of its steps
            if _at(attempt, component, head):
                return _open(attempt)
        return None

    def history(self, limit: int = 50) -> list[Attempt]:
        """The newest attempts first, for the UI's History tab; damaged records are left out."""
        if not self.directory.is_dir():
            return []
        found = []
        for path in sorted(self.directory.glob("*.json"), reverse=True):
            try:
                found.append(Attempt.from_json(json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                continue
            if len(found) == limit:
                break
        return found

    def save(self, attempt: Attempt) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{attempt.id}.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(attempt.to_json(), indent=2), encoding="utf-8")
        os.replace(temporary, path)  # never leave a half-written record behind

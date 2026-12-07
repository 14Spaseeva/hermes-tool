"""From tags and commits to the next version. Pure: no I/O."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from hermes.core.commits import ConventionalCommit, RawCommit, parse_commit
from hermes.core.semver import Bump, SemVer


@dataclass(frozen=True)
class TagRef:
    """An annotated tag reachable from HEAD, as the git layer reports it."""

    name: str
    commit: str


@dataclass(frozen=True)
class SkippedCommit:
    """A commit that isn't a Conventional Commit; reported as a warning (spec rule 8)."""

    short_hash: str
    subject: str


@dataclass(frozen=True)
class ReleasePlan:
    current: SemVer
    next: SemVer | None
    commits: tuple[ConventionalCommit, ...]
    skipped: tuple[SkippedCommit, ...]


def releases(component: str, tags: Iterable[TagRef]) -> list[tuple[SemVer, str]]:
    """Each `<component>/vX.Y.Z[-pre]` tag as (version, commit); other names are skipped."""
    prefix = f"{component}/v"
    found = []
    for tag in tags:
        if not tag.name.startswith(prefix):
            continue
        version = SemVer.parse(tag.name[len(prefix):])
        if version is not None:
            found.append((version, tag.commit))
    return found


def current_release(component: str, tags: Iterable[TagRef]) -> tuple[SemVer, str] | None:
    """The highest `<component>/vX.Y.Z[-pre]` tag and its commit (ADR 0002), or None."""
    return max(releases(component, tags), key=lambda release: release[0], default=None)


def plan_release(current: SemVer, raw_commits: Iterable[RawCommit]) -> ReleasePlan:
    commits: list[ConventionalCommit] = []
    skipped: list[SkippedCommit] = []
    for raw in raw_commits:
        parsed = parse_commit(raw)
        if parsed is None:
            skipped.append(SkippedCommit(raw.short_hash, raw.subject))
        else:
            commits.append(parsed)
    bump = max((c.bump for c in commits), default=Bump.NONE)
    next_version = None if bump is Bump.NONE else current.bump(bump)
    return ReleasePlan(current, next_version, tuple(commits), tuple(skipped))

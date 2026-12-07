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


def _parse_all(
    raw_commits: Iterable[RawCommit],
) -> tuple[tuple[ConventionalCommit, ...], tuple[SkippedCommit, ...]]:
    commits: list[ConventionalCommit] = []
    skipped: list[SkippedCommit] = []
    for raw in raw_commits:
        parsed = parse_commit(raw)
        if parsed is None:
            skipped.append(SkippedCommit(raw.short_hash, raw.subject))
        else:
            commits.append(parsed)
    return tuple(commits), tuple(skipped)


def plan_release(current: SemVer, raw_commits: Iterable[RawCommit]) -> ReleasePlan:
    commits, skipped = _parse_all(raw_commits)
    bump = max((c.bump for c in commits), default=Bump.NONE)
    next_version = None if bump is Bump.NONE else current.bump(bump)
    return ReleasePlan(current, next_version, commits, skipped)


def with_changes(plan: ReleasePlan, raw_commits: Iterable[RawCommit]) -> ReleasePlan:
    """The same release, listing `raw_commits` instead (ADR 0008: the changelog's range)."""
    commits, skipped = _parse_all(raw_commits)
    return ReleasePlan(plan.current, plan.next, commits, skipped)

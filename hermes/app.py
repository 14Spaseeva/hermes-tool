"""Use cases. Knows the order of steps; leaves git to the GitPort and the rules to core."""

from __future__ import annotations

from typing import Protocol

from hermes.core.commits import RawCommit
from hermes.core.semver import SemVer
from hermes.core.versioning import ReleasePlan, TagRef, current_release, plan_release


class GitPort(Protocol):
    def components(self) -> list[str]: ...

    def annotated_tags(self, component: str) -> list[TagRef]: ...

    def commits_since(self, component: str, since_commit: str | None) -> list[RawCommit]: ...


class UnknownComponent(Exception):
    def __init__(self, component: str, known: list[str]):
        self.component = component
        self.known = known
        listed = ", ".join(known) or "none"
        super().__init__(f"unknown component '{component}' (known: {listed})")


def plan(git: GitPort, component: str) -> ReleasePlan:
    known = sorted(git.components())
    if component not in known:
        raise UnknownComponent(component, known)
    found = current_release(component, git.annotated_tags(component))
    current, since = found if found else (SemVer(0, 0, 0), None)
    return plan_release(current, git.commits_since(component, since))

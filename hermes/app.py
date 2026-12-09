"""Use cases. Knows the order of steps; leaves git to the GitPort and the rules to core."""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from hermes.core.changelog import render
from hermes.core.commits import RawCommit
from hermes.core.semver import SemVer
from hermes.core.versioning import ReleasePlan, TagRef, current_release, plan_release, releases, with_changes


class GitPort(Protocol):
    top: Path  # the repository's top folder

    def components(self) -> list[str]: ...

    def annotated_tags(self, component: str) -> list[TagRef]: ...

    def annotated_tags_at_head(self, component: str) -> list[TagRef]: ...

    def unreleased_commits(self, component: str, released: list[str]) -> list[RawCommit]: ...

    def head(self) -> str: ...

    def short(self, commit: str) -> str: ...

    def dirty_paths(self) -> list[str]: ...

    def tag_commit(self, name: str) -> str | None: ...

    def check_identity(self) -> None: ...

    def has_identity(self) -> bool: ...

    def git_dir(self) -> Path: ...

    def delete_tag(self, name: str) -> None: ...

    def bash(self) -> str: ...  # the bash command steps run with (Git's own on Windows)

    # Used only by the optional built-in steps (S10).
    def commit_paths(self, paths: list[str], message: str) -> str: ...

    def reset_keep(self, commit: str) -> None: ...

    def parent(self, commit: str) -> str: ...

    def remote_url(self, remote: str) -> str | None: ...

    def current_branch(self) -> str | None: ...

    def push(self, remote: str, refspecs: list[str]) -> None: ...

    def create_tag(self, name: str, message: str, commit: str) -> None: ...


class UnknownComponent(Exception):
    def __init__(self, component: str, known: list[str]):
        self.component = component
        self.known = known
        listed = ", ".join(known) or "none"
        super().__init__(f"unknown component '{component}' (known: {listed})")


class DirtyTree(Exception):
    """Spec rule 11: release refuses on uncommitted changes to tracked files (ADR 0003)."""

    def __init__(self, paths: list[str]):
        self.paths = paths
        super().__init__("uncommitted changes in tracked files; commit or stash them first")


class TagExists(Exception):
    """The version tag already exists, but not as a release on HEAD (pitfall 9)."""

    def __init__(self, name: str, commit: str):
        self.name = name
        self.commit = commit
        super().__init__(f"tag {name} already exists on {commit}; not overwriting it")


class Outcome(enum.Enum):
    ALREADY_RELEASED = "already released"
    NOTHING_TO_RELEASE = "nothing to release"
    WOULD_CREATE = "would create"
    CREATED = "created"


@dataclass(frozen=True)
class ComponentStatus:
    name: str
    released: bool  # False: no release tag yet, so `plan.current` is the 0.0.0 default
    plan: ReleasePlan


@dataclass(frozen=True)
class RepoStatus:
    head: str  # short hash
    dirty: list[str]
    identity: bool  # False: `release --apply` would fail, so a UI can disable Release up front
    components: list[ComponentStatus]


@dataclass(frozen=True)
class ReleaseResult:
    outcome: Outcome
    plan: ReleasePlan
    head: str  # short hash
    tag: str | None = None


def changelog_text(component: str, release_plan: ReleasePlan) -> str:
    """The Markdown changelog of a release (ADR 0004), for layers above `app`."""
    return render(component, release_plan)


def plan(git: GitPort, component: str) -> ReleasePlan:
    """Whether to release, and the version (ADRs 0002 and 0006)."""
    return _plan(git, component, for_changelog=False)[0]


def component_status(git: GitPort, component: str) -> ComponentStatus:
    """The plan, and whether the component was released before (`next-version --json`)."""
    release_plan, released = _plan(git, component, for_changelog=False)
    return ComponentStatus(component, released, release_plan)


def status(git: GitPort) -> RepoStatus:
    """Every component's plan, and the dirty tree, for a dashboard. Reads only (ADR 0009)."""
    components = [component_status(git, name) for name in sorted(git.components())]
    return RepoStatus(git.short(git.head()), git.dirty_paths(), git.has_identity(), components)


def changelog_plan(git: GitPort, component: str) -> ReleasePlan:
    """The same release, listing every change since the last final release (ADR 0008)."""
    return _plan(git, component, for_changelog=True)[0]


def require_component(git: GitPort, component: str) -> None:
    known = sorted(git.components())
    if component not in known:
        raise UnknownComponent(component, known)


def _plan(git: GitPort, component: str, *, for_changelog: bool) -> tuple[ReleasePlan, bool]:
    """The plan, and whether the component has been released before."""
    require_component(git, component)
    tags = git.annotated_tags(component)
    found = current_release(component, tags)
    current = found[0] if found else SemVer(0, 0, 0)
    # Every reachable release, not only the highest: a hotfix released on a maintenance
    # branch and merged back is older than the highest tag but has shipped already (ADR 0002).
    all_releases = releases(component, tags)
    released = [commit for _, commit in all_releases]
    release_plan = plan_release(current, git.unreleased_commits(component, released))
    finals = [commit for version, commit in all_releases if not version.prerelease]
    if not for_changelog or release_plan.next is None or finals == released:
        return release_plan, found is not None
    return with_changes(release_plan, git.unreleased_commits(component, finals)), found is not None


def release_noop(git: GitPort, component: str) -> ReleaseResult | None:
    """The outcomes that write nothing: already released at HEAD, or nothing to release.

    ADR 0007: they come before every check, so a loop over all components stays idempotent;
    the dirty-tree and identity checks only guard a tag that is about to be made.
    """
    return _noop(git, component, changelog_plan(git, component), git.short(git.head()))


def _noop(git: GitPort, component: str, release_plan: ReleasePlan, head: str) -> ReleaseResult | None:
    on_head = current_release(component, git.annotated_tags_at_head(component))
    if on_head is not None:
        return ReleaseResult(Outcome.ALREADY_RELEASED, release_plan, head, f"{component}/v{on_head[0]}")
    if release_plan.next is None:
        return ReleaseResult(Outcome.NOTHING_TO_RELEASE, release_plan, head)
    return None


def release(git: GitPort, component: str, *, apply: bool) -> ReleaseResult:
    """Spec rule 11. Dry run unless `apply`; safe to run again."""
    release_plan = changelog_plan(git, component)
    head_commit = git.head()
    head = git.short(head_commit)
    noop = _noop(git, component, release_plan, head)
    if noop is not None:
        return noop
    dirty = git.dirty_paths()
    if dirty:
        raise DirtyTree(dirty)

    tag = f"{component}/v{release_plan.next}"
    existing = git.tag_commit(tag)
    if existing is not None:
        raise TagExists(tag, git.short(existing))
    # In the dry run too: "would create" should mean --apply will work.
    git.check_identity()
    if not apply:
        return ReleaseResult(Outcome.WOULD_CREATE, release_plan, head, tag)
    git.create_tag(tag, f"Release {tag}\n\n{render(component, release_plan)}", head_commit)
    return ReleaseResult(Outcome.CREATED, release_plan, head, tag)

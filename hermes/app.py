"""Use cases. Knows the order of steps; leaves git to the GitPort and the rules to core."""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Callable, Protocol

from hermes.core.changelog import render
from hermes.core.commits import RawCommit
from hermes.core.dependencies import ManifestError, is_released, parse_manifest
from hermes.core.semver import SemVer
from hermes.core.versioning import ReleasePlan, TagRef, current_release, plan_release, releases, with_changes


class GitPort(Protocol):
    def components(self) -> list[str]: ...

    def annotated_tags(self, component: str) -> list[TagRef]: ...

    def annotated_tags_at_head(self, component: str) -> list[TagRef]: ...

    def unreleased_commits(self, component: str, released: list[str]) -> list[RawCommit]: ...

    def read_at_head(self, path: str) -> str | None: ...

    def head(self) -> str: ...

    def short(self, commit: str) -> str: ...

    def dirty_paths(self) -> list[str]: ...

    def tag_commit(self, name: str) -> str | None: ...

    def check_identity(self) -> None: ...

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


class BadManifest(Exception):
    """A component's lib.toml can't be used (ADR 0010)."""

    def __init__(self, path: str, reason: str):
        self.path = path
        super().__init__(f"{path}: {reason}")


class DependencyNotReady(Exception):
    """ADR 0010: a required release isn't tagged and the user didn't approve releasing it."""

    def __init__(self, component: str, tags: list[str]):
        self.component = component
        self.tags = tags
        listed = ", ".join(tags)
        super().__init__(
            f"{component} is not ready for release: dependency {listed} is not released"
        )


class DependencyMismatch(Exception):
    """ADR 0010 rule (e): releasing the dependency now would not give the required version."""

    def __init__(self, pending: list[PendingDependency]):
        self.pending = pending
        super().__init__("; ".join(
            f"{dep.dependent} needs {dep.tag} but {dep.component}'s next version is {dep.next or 'none'}"
            for dep in pending
        ))


class DependencyCycle(Exception):
    """ADR 0010 rule (h): no order of releases can satisfy a cycle."""

    def __init__(self, chain: list[str]):
        self.chain = chain
        super().__init__(f"dependency cycle: {' -> '.join(chain)}")


@dataclass(frozen=True)
class PendingDependency:
    """A required release that isn't tagged yet, and what the dependency would release now."""

    dependent: str
    component: str
    required: SemVer
    next: SemVer | None
    # Where a tag with the required name already is, though it doesn't count as released
    # (lightweight, or not reachable from HEAD): tagging it now would clash.
    exists_on: str | None = None

    @property
    def tag(self) -> str:
        return f"{self.component}/v{self.required}"

    @property
    def releasable(self) -> bool:
        """ADR 0010 rule (e): approving only helps if the next release is the required one
        and its tag name is still free."""
        return self.next == self.required and self.exists_on is None


class Outcome(enum.Enum):
    ALREADY_RELEASED = "already released"
    NOTHING_TO_RELEASE = "nothing to release"
    WOULD_CREATE = "would create"
    CREATED = "created"


@dataclass(frozen=True)
class ReleaseResult:
    outcome: Outcome
    plan: ReleasePlan
    head: str  # short hash
    tag: str | None = None
    pending_deps: tuple[PendingDependency, ...] = ()
    # Dependencies released first, with the user's approval, in the order they were tagged.
    released_deps: tuple[ReleaseResult, ...] = ()


Approve = Callable[[PendingDependency], bool]


def _never(_: PendingDependency) -> bool:
    return False


def plan(git: GitPort, component: str) -> ReleasePlan:
    """Whether to release, and the version (ADRs 0002 and 0006)."""
    return _plan(git, component, for_changelog=False)


def changelog_plan(git: GitPort, component: str) -> ReleasePlan:
    """The same release, listing every change since the last final release (ADR 0008)."""
    return _plan(git, component, for_changelog=True)


def _plan(git: GitPort, component: str, *, for_changelog: bool) -> ReleasePlan:
    known = sorted(git.components())
    if component not in known:
        raise UnknownComponent(component, known)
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
        return release_plan
    return with_changes(release_plan, git.unreleased_commits(component, finals))


def manifest_path(component: str) -> str:
    return f"components/{component}/lib.toml"


def dependencies(git: GitPort, component: str) -> dict[str, SemVer]:
    """What `component` requires, from lib.toml in HEAD's tree (ADR 0010, pitfall 7)."""
    path = manifest_path(component)
    text = git.read_at_head(path)
    if text is None:
        return {}
    try:
        required = parse_manifest(text)
    except ManifestError as error:
        raise BadManifest(path, str(error)) from None
    known = set(git.components())
    for name in required:
        if name not in known:
            raise BadManifest(path, f"unknown component '{name}' in [dependencies]")
    return required


def check_cycles(git: GitPort, component: str) -> None:
    """Fail before anything is asked or tagged if the manifests form a cycle."""
    _check_cycles(git, component, (), set())


def _check_cycles(git: GitPort, component: str, chain: tuple[str, ...], done: set[str]) -> None:
    # `done` holds components whose whole subgraph was already checked: without it a graph
    # with many shared dependencies is walked once per path.
    chain = (*chain, component)
    for name in sorted(dependencies(git, component)):
        if name in chain:
            raise DependencyCycle([*chain[chain.index(name):], name])
        if name not in done:
            _check_cycles(git, name, chain, done)
    done.add(component)


def pending_dependencies(
    git: GitPort, component: str, required: dict[str, SemVer]
) -> list[PendingDependency]:
    """Required releases that have no tag reachable from HEAD (ADR 0010 rule (c))."""
    pending = []
    for name, version in sorted(required.items()):
        if not is_released(name, version, git.annotated_tags(name)):
            existing = git.tag_commit(f"{name}/v{version}")
            exists_on = git.short(existing) if existing is not None else None
            pending.append(PendingDependency(component, name, version, plan(git, name).next, exists_on))
    return pending


def all_pending_dependencies(
    git: GitPort, component: str, required: dict[str, SemVer]
) -> list[PendingDependency]:
    """Every unreleased dependency, including those of unreleased dependencies, each once,
    in an order that can be tagged: a dependency comes after the ones it needs.

    Collected before anything is asked, so every refusal can come first (ADR 0010 rule (g)).
    Call `check_cycles` first: this walk assumes there are none.
    """
    order: list[PendingDependency] = []
    seen: set[tuple[str, SemVer]] = set()

    def visit(name: str, needs: dict[str, SemVer]) -> None:
        for dep in pending_dependencies(git, name, needs):
            # Keyed by version too: two different requirements on one component must both
            # be checked, and at most one of them can be its next version.
            key = (dep.component, dep.required)
            if key in seen:
                continue
            seen.add(key)
            visit(dep.component, dependencies(git, dep.component))
            order.append(dep)

    visit(component, required)
    return order


def release(git: GitPort, component: str, *, apply: bool, approve: Approve = _never) -> ReleaseResult:
    """Spec rule 11. Dry run unless `apply`; safe to run again."""
    release_plan = changelog_plan(git, component)
    head_commit = git.head()
    head = git.short(head_commit)

    # ADR 0007: the outcomes that write nothing come first, so a loop over all components
    # stays idempotent; the dirty-tree check only guards a tag that is about to be made.
    on_head = current_release(component, git.annotated_tags_at_head(component))
    if on_head is not None:
        return ReleaseResult(Outcome.ALREADY_RELEASED, release_plan, head, f"{component}/v{on_head[0]}")
    if release_plan.next is None:
        return ReleaseResult(Outcome.NOTHING_TO_RELEASE, release_plan, head)
    dirty = git.dirty_paths()
    if dirty:
        raise DirtyTree(dirty)

    tag = f"{component}/v{release_plan.next}"
    existing = git.tag_commit(tag)
    if existing is not None:
        raise TagExists(tag, git.short(existing))
    # In the dry run too: "would create" should mean --apply will work.
    git.check_identity()
    # ADR 0010 rule (g): after every check of this component's own tag, so a dirty tree or
    # a clash refuses before anyone is asked to release a dependency.
    required = dependencies(git, component)
    check_cycles(git, component)
    pending = tuple(all_pending_dependencies(git, component, required))
    if not apply:
        return ReleaseResult(Outcome.WOULD_CREATE, release_plan, head, tag, pending)
    # Every refusal, then every question, then the first tag: answering "y" is never
    # wasted, and answering "n" to any question leaves no tags behind.
    for dep in pending:
        if dep.exists_on is not None:
            raise TagExists(dep.tag, dep.exists_on)
    mismatched = [dep for dep in pending if not dep.releasable]
    if mismatched:
        raise DependencyMismatch(mismatched)
    for dep in pending:
        if not approve(dep):
            raise DependencyNotReady(component, [dep.tag])
    # `pending` lists a dependency after the ones it needs, so each of these finds its own
    # dependencies already tagged and has nothing left to ask.
    released = [release(git, dep.component, apply=True) for dep in pending]
    requires = "".join(f"Requires: {name}/v{version}\n" for name, version in sorted(required.items()))
    header = f"Release {tag}\n\n" + (f"{requires}\n" if requires else "")
    git.create_tag(tag, header + render(component, release_plan), head_commit)
    return ReleaseResult(Outcome.CREATED, release_plan, head, tag, released_deps=tuple(released))

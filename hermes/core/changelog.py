"""Markdown changelog for the next version (spec rule 10, ADR 0004). Pure: no I/O."""

from __future__ import annotations

from hermes.core.commits import ConventionalCommit
from hermes.core.versioning import ReleasePlan


def _section(commit: ConventionalCommit) -> str | None:
    # A breaking commit is listed only under Breaking changes, whatever its type (ADR 0004).
    if commit.breaking:
        return "Breaking changes"
    return {"feat": "Features", "fix": "Fixes"}.get(commit.type)


_ORDER = ("Breaking changes", "Features", "Fixes")


def render(component: str, plan: ReleasePlan) -> str:
    if plan.next is None:
        raise ValueError(f"no release needed for {component}; there is no changelog to render")
    sections: dict[str, list[str]] = {title: [] for title in _ORDER}
    # plan.commits is in git log order (newest first), and entries keep that order.
    for commit in plan.commits:
        title = _section(commit)
        if title is not None:
            sections[title].append(f"- {commit.description} ({commit.short_hash})")
    blocks = [f"## {component} {plan.next}"]
    blocks += [f"### {title}\n" + "\n".join(lines) for title, lines in sections.items() if lines]
    return "\n\n".join(blocks) + "\n"

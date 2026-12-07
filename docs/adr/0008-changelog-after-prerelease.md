# 0008. The changelog of a release lists every change since the last final release

Status: accepted
Date: 2026-12-07

## Context
The commit range starts after the commits of the reachable release tags, prereleases
included. In the prerelease scenario `2.0.0-rc.10` is reachable, so the changelog for `2.0.0`
lists only the fix made after rc.10. The breaking change that made it a major release is
missing from the final release notes. A review raised this.

## Decision
Two ranges, one for each question:
- **Whether to release, and the bump:** commits in none of the reachable releases,
  prereleases included (unchanged). Then ADR 0006 applies.
- **What the changelog lists:** commits in none of the reachable **final** releases
  (`X.Y.Z` without a prerelease part). Prerelease tags don't cut the changelog.

Example: `2.0.0-rc.10` + fix → `2.0.0`. The changelog lists the fix and everything since
`1.4.0`, including the breaking change.

## Considered
- **From the last prerelease (the behaviour so far):** each changelog stays short and repeats
  nothing, but readers of the final release miss what the candidates contained.
- **One wide range for both questions:** with HEAD on rc.10 and only unrelated commits after
  it, the commits since `1.4.0` would propose `2.0.0` without any new change to the
  component. That moves finalising from "a new commit arrived" (ADR 0006) to "always".

## Consequences
- The release notes of `X.Y.Z` are complete without reading the candidates' notes.
- Changes already listed in a candidate's tag message appear again in the final one.
- The tool never creates prerelease tags (ADR 0006), so every changelog it writes is for a
  final version, and the wide range always applies.
- The prerelease acceptance test changes its expected changelog: it now includes the
  commits since `core/v1.4.0`.

## History
- 2026-12-07: proposed.
- 2026-12-07: accepted.

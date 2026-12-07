# 0002. The current version is the highest semver among annotated tags reachable from HEAD

Status: accepted
Date: 2026-12-04

## Context
Spec rule 4 says "the most recent release tag that is reachable from HEAD". "Most recent" could
mean the nearest tag in the history (as `git describe` finds it), the newest by date, or the
highest version.

## Decision
Take every **annotated** tag `<component>/vX.Y.Z[-pre]` reachable from HEAD
(`for-each-ref --merged=HEAD`). Ignore lightweight tags and names that aren't strict semver.
The current version is the highest of them by semver precedence. With none, it is `0.0.0`.
The commit range for the next version is HEAD minus the commits of **every** such tag
(`git log HEAD ^<tag-commit>...`), not only the highest one (proposal 1).

## Considered
- **Nearest tag (`git describe`):** it depends on the shape of the history. After a merge it
  can pick an older version from a side branch.
- **Newest tag by date:** clock skew and re-tagging make it unreliable.

## Consequences
- In the hotfix scenario `core/v2.0.0` isn't reachable, so the current version is 1.4.0 and the
  next is 1.4.1.
- With prereleases, `2.0.0-rc.10` beats `rc.9` and `rc.2`. A tag `X.Y.Z` beats `X.Y.Z-rc.N` on
  the same commit.
- If a lower version is tagged after a higher one on the same line, the higher one still wins.
  That only happens through a mistake, and this choice keeps versions from going backwards.

## Proposal 1 (2026-12-07): the range excludes every reachable release

Status: accepted

### Problem
A review found a bug in the range `<highest-tag>..HEAD`: it releases a hotfix twice.
`core/v2.0.0` is on main, `core/v1.4.1` with `fix: cve` is released on `release/core-1.x`, and
that branch is merged into main. The hotfix commit is not an ancestor of `core/v2.0.0`, so it
falls inside `core/v2.0.0..HEAD`, and the tool proposes `2.0.1` with the already released fix
in its changelog.

### Change
Replace the last sentence of the Decision with: the commit range for the next version is HEAD
minus the commits of **every** such tag (`git log HEAD ^<tag-commit>...`), not only the
highest one. A merged-back hotfix then counts as released. The current version is unchanged.

### Consequences
- Test: `test_hotfix_merged_back_is_not_released_again` in `tests/git/test_history.py`.
- Which of these tags limit the **changelog** (finals only, or prereleases too) is decided in
  [ADR 0008](0008-changelog-after-prerelease.md).

## History
- 2026-12-04: accepted.
- 2026-12-07: proposal 1 added (bug: a merged-back hotfix was released again).
- 2026-12-07: proposal 1 accepted and merged into the Decision.

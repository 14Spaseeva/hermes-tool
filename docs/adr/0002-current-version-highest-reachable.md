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
The commit range for the next version starts at the commit that tag points to.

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

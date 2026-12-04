# 0006. A bump after a prerelease finalises it when it fits inside the prerelease's target

Status: proposed
Date: 2026-12-04

## Context
In the prerelease scenario, core is at `2.0.0-rc.10` and one more `fix` lands. Semver doesn't
say what comes next. Plausible answers are `2.0.0`, `2.0.1` and `2.0.0-rc.11`.

## Decision
When the current version has a prerelease part, compute the bump as usual from its release
part (`X.Y.Z`), then:
- If the bump stays within the line the prerelease is heading for, the result is that release
  version without the prerelease part. A major bump stays within `X.0.0-pre`. A minor bump
  stays within `X.Y.0-pre`. A patch always does.
- Otherwise bump normally from `X.Y.Z`.

Examples: `2.0.0-rc.10` + fix → `2.0.0`; `2.0.0-rc.1` + breaking → `2.0.0`;
`1.2.0-rc.1` + breaking → `2.0.0`; `1.2.3-rc.1` + feat → `1.3.0`.

Exception: `0.0.0-<pre>` is never finalised to `0.0.0`, because `0.0.0` means "never released"
(spec rule 4). It bumps normally from `0.0.0`: fix → `0.0.1`, feat → `0.1.0`, breaking →
`1.0.0`. Confirmed by the human after review.

## Considered
- **`2.0.1`:** treats an unreleased version as released and skips 2.0.0 entirely.
- **`2.0.0-rc.11`:** keeps the line in prerelease until someone promotes it. It needs a promote
  command or flag that the brief doesn't ask for. It's a likely candidate for a live-session
  extension, and a separate ADR when that happens.

## Consequences
- The tool never creates prerelease tags itself; it only reads them.
- This matches how semantic-release and standard-version finalise prereleases.

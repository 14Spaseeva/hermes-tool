# 0007. `release` reports "already released" and "nothing to release" before checking the tree

Status: accepted
Date: 2026-12-04

## Context
Spec rule 11 says `release` refuses when the working tree has uncommitted changes, and also
that running it twice is safe: if HEAD already has a release tag, it says so and does nothing.
With a modified tracked file and an already-tagged HEAD, the two rules collide. The same
question applies to "nothing to release" (ADR 0005). The S4 review raised it.

## Decision
Check in this order: unknown component (exit 2), already released on HEAD (exit 0), nothing
to release (exit 0), dirty tree (exit 1), version tag exists elsewhere (exit 1), committer
identity (exit 1), then dry run or create.

## Considered
- **Dirty tree first:** a literal reading of "refuses to run". But then a CI loop running
  `release` over every component fails on an unrelated modified file for components where
  nothing would be written, which breaks the "safe to run twice" promise.

## Consequences
- The dirty check guards exactly the case it exists for: a tag about to be created.
- `release` over all components can run in any state, and only fails where a tag would be
  made from a dirty tree.

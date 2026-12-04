# 0005. `release` with nothing to release reports it and exits 0

Status: proposed
Date: 2026-12-04

## Context
The brief doesn't say what `release <c>` does when the next version is `none` (for example web:
only `docs` and `chore` since its last release).

## Decision
Print `nothing to release for <component>` and exit 0, with or without `--apply`. No tag is
created.

## Considered
- **Fail with a non-zero exit:** a pipeline would notice, but looping `release` over every
  component in CI would then need special-casing.

## Consequences
- It behaves the same way as "already released": safe to run repeatedly and in a loop.
- A pipeline that needs to know whether something was released reads `next-version` first.

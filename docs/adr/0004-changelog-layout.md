# 0004. Changelog layout

Status: accepted
Date: 2026-12-04

## Context
Spec rule 10 fixes the sections (*Breaking changes*, *Features*, *Fixes*, empty ones left out)
and the entry content (description plus short hash). It doesn't fix the heading, the order,
what happens to a breaking `feat`, or the output when there's nothing to release.

## Decision
```
## <component> X.Y.Z

### Breaking changes
- <description> (<short hash>)

### Features
- ...

### Fixes
- ...
```
- Entries are listed newest first, in git log order.
- A breaking commit is listed **only** under *Breaking changes*, whatever its type.
- Other types (`docs`, `chore`, `refactor`, …) are only listed when they are breaking.
- The description is the Conventional Commit description, not the footer text.
- With no release needed, stdout is empty, a note goes to stderr, and the exit code is 0.

## Considered
- **A breaking `feat` under Features too:** it duplicates the entry, and readers scan *Breaking
  changes* first anyway.
- **Oldest first:** it reads like a story, but most changelogs and `git log` list newest first.

## Consequences
- The output is stable and can be asserted exactly in tests.
- A breaking `refactor` (core's legacy config loader) shows up, which is what a reader needs.

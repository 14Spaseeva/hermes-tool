# 0003. `release` refuses on uncommitted changes to tracked files; untracked files don't count

Status: accepted
Date: 2026-12-04

## Context
Spec rule 11 says `release` "refuses to run when the working tree has uncommitted changes". It
doesn't say whether untracked files count. In practice, untracked `.DS_Store` files appear in
working copies on macOS.

The human confirmed that "uncommitted changes in the working tree" means tracked files only.

## Decision
Refuse (exit 1) when a tracked file is modified, staged or unstaged:
`git status --porcelain=v1 -z --untracked-files=no` is not empty. Untracked files are ignored.

## Considered
- **Untracked files count too:** stricter, but a stray editor or OS file would block every
  release. An untracked file can't end up in a tag anyway, because the tag points at a commit.

## Consequences
- Releasing with an untracked build artefact lying around works.
- Ignored files are never considered.

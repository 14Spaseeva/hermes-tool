# AGENTS.md

## What this repo is

A release tool for a git monorepo. It works out the next semver version for each
component from Conventional Commits, writes a changelog, and creates annotated tags named
`<component>/vX.Y.Z`. The full brief is in `ASSIGNMENT.md` and is the source of truth: if
this file disagrees with it, say so instead of picking one.

Commands: `next-version <c>` (prints `X.Y.Z` or `none`), `changelog <c>` (Markdown, with
sections *Breaking changes* / *Features* / *Fixes*), `release <c> [--apply]` (dry run by
default; refuses on a dirty tree; does nothing if HEAD already has a tag for that component).

## Where things live

| Path | What |
|---|---|
| `ASSIGNMENT.md` | the brief (spec rules 1-13) |
| `README.md` | deliverable: how to install, run and test the tool *(empty; filled in as slices land)* |
| `make-fixture.sh` | builds the test repo: `./make-fixture.sh <dir> [base\|hotfix\|prerelease]`. A verbatim copy of the script supplied with the brief, committed so tests and CI can run it; don't edit it |
| `docs/adr/` | design decisions; `README.md` is the index, copy `template.md` |
| `docs/plan.md` | the approved plan and its slices *(not yet created: written after the plan is approved)* |
| `AI-USAGE.md` | deliverable about how AI was used; has a running log *(not yet created)* |
| `docs/diary.md` | the human's detailed work diary, written in English *(not yet created; the human owns it, don't write to it unless asked)* |
| `scripts/export-transcripts.sh` | copies Claude Code transcripts into `ai-transcripts/` *(not yet created)* |
| `.claude/` | `agents/reviewer.md` subagent, `skills/adr/` skill |
| `/fixture/`, `ai-transcripts/` | gitignored; tests must not use `fixture/`, transcripts are reviewed by hand before sharing |

A file marked *not yet created* is planned. If you need one before it exists, say so; don't
create it as a side effect of other work.

## Stack and CI/CD

- **Stack:** Python 3 (developed on 3.14.5) and bash.
- **CI/CD:** GitHub Actions.
  - Every build gets an incrementing build number.
  - Tests run on macOS, Linux and Windows. On Windows, run `make-fixture.sh` through Git Bash
    (`shell: bash`); the brief only requires Linux and macOS.
  - Every build is published. Open point for the plan: GitHub Packages has no Python (PyPI)
    registry, so choose between a container image on `ghcr.io` and assets attached to a
    GitHub Release.
  - The tool's own release tags follow semver (`vX.Y.Z`).

## Commands

These are settled in the plan and recorded here once they exist. Until then, there is no test
command, and "tests pass" can't be claimed.

| What | Command |
|---|---|
| Run all tests | *not yet decided* |
| Lint | *not yet decided* |
| Build a fixture by hand | `./make-fixture.sh fixture [base\|hotfix\|prerelease]` |


## Architecture

Dependencies point down only. The package names are a proposal, to be settled in the plan.

| Layer | Responsibility | May use |
|---|---|---|
| `cli` | parse arguments, choose the exit code, print results to stdout and warnings to stderr | `app` |
| `app` | use cases: next version, changelog, release (dry run / apply) | `core`, the `GitPort` interface |
| `core` | pure logic: Conventional Commit parser, `SemVer` and its ordering, bump calculation, changelog rendering. No I/O, no git, no printing | nothing |
| `git` | `GitPort` and its `subprocess`-based implementation (runs the `git` CLI, no git library): list components, tags reachable from HEAD, commits per path, tree status, create a tag | `core` value types |

- `core` returns warnings as data (e.g. commits it skipped); only `cli` decides where they are printed.
- Tests: `core` gets fast unit tests with no git. `app` and `cli` get integration tests on a
  fresh `make-fixture.sh` repo in a temporary folder.

## Domain rules that are easy to get wrong

1. Components are the directories under `components/` in the **git tree at HEAD**, not on disk.
2. **Commits are attributed to components by the paths they change, never by their scope.**
   One commit can belong to several components.
3. The current version comes from the component's **annotated** tags **reachable from HEAD**
   only. With no tag it is `0.0.0`. Several components' tags can sit on the same commit.
   Whether "most recent" means the highest reachable semver or the nearest tag in the history
   is still an open question (see `docs/adr/README.md`); the working assumption is highest
   semver.
4. Breaking = `!` after the type or scope, or a `BREAKING CHANGE:` / `BREAKING-CHANGE:` footer
   (the Conventional Commits spec treats the two footer spellings as the same).
   Breaking means major, `feat` means minor, `fix` means patch, and the largest bump wins.
   Same rules below 1.0.0.
5. Commit messages that aren't Conventional Commits are skipped, with a warning on **stderr**;
   stdout must stay usable in scripts.
6. Compare versions with real semver precedence (`rc.10` is greater than `rc.2`).
7. Behaviour the brief leaves open is decided in ADRs. Open questions are listed in
   `docs/adr/README.md` (dirty tree, changelog layout, `release` with nothing to release,
   bumping after a prerelease). When the code reaches one with no accepted ADR yet, stop
   and propose one; don't decide it silently in code. Once an ADR is accepted, follow it;
   don't re-decide.

The expected results for the fixture scenarios live in the integration tests, which are the single source of truth for them.

## How we work

Human gates are marked ✋. Don't go past one without the human's OK.

1. **Plan.** Write the plan in plan mode. It splits the work into vertical slices, each with
   its scope, out-of-scope, definition of done and how to verify it. ✋ The human approves it,
   and then it is saved to `docs/plan.md`.
2. **One slice at a time, test first.** Write the test, run it, and check that it fails *for
   the right reason*. Then write the code until it passes. For a bug, first write a test that
   reproduces it.
3. **Check your own work.** Check every acceptance criterion of the slice and paste the
   command output as proof. Remove dead code; don't do unrelated style cleanups.
4. **Independent review.** Run the `reviewer` subagent on the diff. Fix findings that affect
   behaviour; leave style to the linter.
5. ✋ **The human reviews the diff and the commit message**, then commits.

Decisions: when the spec is ambiguous or there is a real trade-off, stop and describe the
decision and its options. The human records it with `/adr` (status *proposed*; the skill can
only be started by the human). ✋ The human accepts it.

## Hard rules

- Never delete, skip or weaken a test, or change an expected value, to make it pass. If a
  test seems wrong, stop and say why.
- Zero tests run is a failure, not a pass.
- Integration tests build a fresh fixture with the repo's `make-fixture.sh` in a temporary folder.
- Never weaken CI or tool configs: no `|| true`, `continue-on-error`, `--no-verify`,
  `[skip ci]`, lint-disable comments, or lowered thresholds.
- Keep the pure core (parse commit, compute bump, compare versions, render changelog)
  separate from the thin git and CLI layers.
- Comments explain *why*, not *what*.
- No new dependency without saying why it is worth it.
- Commit messages follow Conventional Commits. Don't commit unless the human asks.

## Stop and ask when

- the plan doesn't match the code or the brief
- a new dependency or a design change comes up that the plan doesn't cover
- the same check fails after 3 attempts, or the check itself seems wrong

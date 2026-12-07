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
| `README.md` | deliverable: how to install, run and test the tool |
| `make-fixture.sh` | builds the test repo: `./make-fixture.sh <dir> [base\|hotfix\|prerelease]`. A verbatim copy of the script supplied with the brief, committed so tests and CI can run it; don't edit it |
| `docs/adr/` | design decisions; `README.md` is the index, copy `template.md` |
| `docs/plan.md` | the approved plan and its slices (S0–S5) |
| `hermes/` | the tool: `cli.py`, `app.py`, `core/`, `git.py` |
| `hermes/ui/web/` | source of the `hermes ui` page: Vite + React + shadcn/ui (ADR 0011). `npm run build` writes `hermes/ui/static/`, which is committed and shipped |
| `tests/` | `support/gitenv.py` (isolated git env, fixture builder, CLI runner), `acceptance/`, `git/`, `unit/` |
| `AI-USAGE.md` | deliverable about how AI was used; has a running log (update it per slice) |
| `docs/diary.md` | the human's detailed work diary, written in English *(not yet created; the human owns it, don't write to it unless asked)* |
| `scripts/export-transcripts.sh` | copies Claude Code transcripts into `ai-transcripts/` |
| `.claude/` | `agents/reviewer.md` subagent; skills `skills/adr/` and `skills/web-ui-design/` (UX/UI rules for `hermes ui`) and `skills/shadcn-ui/` (how the React + shadcn/ui page is built and styled, ADR 0011) |
| `/fixture/`, `ai-transcripts/` | gitignored; tests must not use `fixture/`, transcripts are reviewed by hand before sharing |

A file marked *not yet created* is planned. If you need one before it exists, say so; don't
create it as a side effect of other work.

## Stack and CI/CD

- **Stack:** Python 3 (developed on 3.14.5) and bash. The `hermes ui` page is TypeScript/React,
  built with Node and npm (ADR 0011); Node is needed only to change the page.
- **CI/CD:** GitHub Actions.
  - Every build gets an incrementing build number.
  - Tests run on macOS, Linux and Windows. On Windows, run `make-fixture.sh` through Git Bash
    (`shell: bash`); the brief only requires Linux and macOS.
  - Every build is published. Open point for the plan: GitHub Packages has no Python (PyPI)
    registry, so choose between a container image on `ghcr.io` and assets attached to a
    GitHub Release.
  - The tool's own release tags follow semver (`vX.Y.Z`).

## Commands

Run these from the repository root. "Tests pass" means this command printed `OK` and ran more
than zero tests.

| What | Command |
|---|---|
| Run all tests | `python3 -m unittest discover -s tests -t . -v` (stdlib only, ADR 0001) |
| Run one suite | `python3 -m unittest discover -s tests/acceptance -t . -v` (or `tests/git`, `tests/unit`) |
| Lint | none in the time box (stretch: ruff) |
| Run the tool | `pip install .` then `hermes <command> <component>` inside the target repo (`python3 -m hermes` with this repo on `PYTHONPATH` also works, but a `hermes/` folder in the target repo would shadow it) |
| Build the UI page | `cd hermes/ui/web && npm ci && npm run build` (type check + build into `hermes/ui/static/`; commit the result). `npm run dev` with `hermes ui --port 8765` running gives live reload |
| Build a fixture by hand | `./make-fixture.sh fixture [base\|hotfix\|prerelease]` |
| Export AI transcripts | `scripts/export-transcripts.sh` (writes to the gitignored `ai-transcripts/`) |
| Release hermes itself | bump `__version__` in `hermes/__init__.py` and the README link, commit, push an annotated `vX.Y.Z` tag; CI checks it with `scripts/check-release-tag.sh` and publishes a GitHub Release |


## Architecture

Dependencies point down only. The package names are a proposal, to be settled in the plan.

| Layer | Responsibility | May use |
|---|---|---|
| `cli` | parse arguments, choose the exit code, print results to stdout and warnings to stderr | `pipeline`, `app`, `ui` |
| `ui` | `hermes ui`: HTTP server, the page (built from `hermes/ui/web/` into `hermes/ui/static/`), server-sent events, token and `Origin` checks | `pipeline` |
| `pipeline` | the release pipeline (ADR 0009): stages, step contract, ordering, preview and run, undo, run records | `app`, the `GitPort` interface |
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
3. The current version is the **highest semver** among the component's **annotated** tags
   **reachable from HEAD** (ADR 0002). With no tag it is `0.0.0`. Several components' tags can
   sit on the same commit.
4. Breaking = `!` after the type or scope, or a `BREAKING CHANGE:` / `BREAKING-CHANGE:` footer
   (the Conventional Commits spec treats the two footer spellings as the same).
   Breaking means major, `feat` means minor, `fix` means patch, and the largest bump wins.
   Same rules below 1.0.0.
5. Commit messages that aren't Conventional Commits are skipped, with a warning on **stderr**;
   stdout must stay usable in scripts.
6. Compare versions with real semver precedence (`rc.10` is greater than `rc.2`).
7. Behaviour the brief leaves open is decided in ADRs 0001–0008 (`docs/adr/`): test runner,
   current version, dirty tree, changelog layout, `release` with nothing to release, bumping
   after a prerelease, `release` check order, changelog range after a prerelease. Follow them;
   don't re-decide. A question with no ADR: stop and propose one; don't decide it silently in
   code.
8. Exit codes: `0` success (including `none`, "already released", "nothing to release"); `1`
   refused or git failed (dirty tree, shallow clone, tag exists elsewhere); `2` usage error
   (unknown component, not a git repo, bad arguments).

The expected results for the fixture scenarios live in the acceptance tests, which are the single source of truth for them.

## Git pitfalls

The tool is only as right as its reading of git history. Each item has a test in `tests/git/`
or `tests/acceptance/`; add one when you add a pitfall.

1. **Annotated tags only.** `git tag --merged` also lists lightweight tags. Use
   `git for-each-ref --merged=HEAD --format='%(objecttype) %(refname:strip=2) %(*objectname)' 'refs/tags/<c>/v*'`
   and keep rows whose object type is `tag`. `%(*objectname)` is the commit the tag peels to.
2. **Reachable from HEAD only.** Always filter with `--merged=HEAD`. A tag on another branch is
   not the current version (hotfix scenario: `core/v2.0.0` sits on main, HEAD is on
   `release/core-1.x`, so the answer is `1.4.1`).
3. **Parse tag names; don't trust the glob.** `core/v*` also matches `core/vnext` or `core/v1.2`.
   Parse the part after `<c>/v` with a strict semver regex and skip anything that doesn't match.
   Never sort with git's `version:refname`: its prerelease order is not semver precedence.
4. **Pathspecs and tag patterns match whole path components, not string prefixes.**
   `-- components/core` does *not* match `components/core-utils` (checked; a mutation test
   proved it), and neither does `for-each-ref refs/tags/core`. The trailing slash in
   `-- components/core/` stays, to say "directory", but it isn't what keeps `core-utils` out;
   the `core-utils` test in `tests/git/` guards the behaviour. Run every git command from the repo top
   (`git rev-parse --show-toplevel`, then `git -C <top>`), so the tool works from a subdirectory.
5. **Commit range and history simplification.** Use `HEAD ^<tag-commit>...` with the commit of
   *every* reachable release tag, not `<highest-tag>..HEAD`: a hotfix released on a maintenance
   branch and merged back is older than the highest tag and would be released again. Pass the
   revisions on stdin (`git log --stdin`) because of the Windows command-line limit. The
   changelog excludes only the *final* releases, so prerelease tags don't cut it (ADR 0008).
   Add `--full-history --no-merges`: default simplification can hide side-branch commits whose
   change was overwritten in a merge, and merge messages ("Merge pull request…")
   are not Conventional Commits and would only add warnings.
6. **Machine-readable output only.** Use explicit formats such as `--format=%h%x1f%B%x1e`,
   `status --porcelain=v1 -z` and plumbing commands. Never parse output meant for humans, which
   changes with locale, config and git version. Read the full message (`%B`), not the subject
   (`%s`), or the `BREAKING CHANGE:` footer is lost. Strip `\r` (CRLF messages). Decode as
   UTF-8 with `errors="replace"`.
7. **Components come from HEAD's tree, not the disk.** Use
   `git ls-tree -d --name-only HEAD components/`. Git doesn't track empty directories, and a
   folder deleted at HEAD can still be on disk.
8. **Dirty tree means tracked changes, staged or unstaged** (ADR 0003). Use
   `git status --porcelain=v1 -z --untracked-files=no`.
9. **Idempotent release.** Before tagging, list tags on HEAD with
   `git for-each-ref --points-at=HEAD --format='%(objecttype) %(refname:strip=2)' 'refs/tags/<c>/v*'`
   and look for an annotated, strictly parsed tag of that component (`git tag --points-at`
   also lists lightweight tags). If the version tag already exists on *another* commit, that's an error
   (exit 1) with a clear message, not a skip, and not git's raw error.
10. **Shallow or tagless CI clones** look like "never released" and silently give wrong
    versions. Fail on `git rev-parse --is-shallow-repository` = `true`. CI must check out
    with `fetch-depth: 0` (which also fetches tags).
11. **Detached HEAD is normal** in CI. Never require or print a branch name.
12. **Isolate git config in tests.** The developer's global config (`tag.gpgSign`, `core.abbrev`,
    hooks, `init.defaultBranch`, identity) changes results. `tests/support/gitenv.py` points
    `GIT_CONFIG_GLOBAL`/`GIT_CONFIG_SYSTEM` at an empty file (not `/dev/null`, which Windows
    lacks) and fixes identity and dates. The tool itself respects the user's config, but
    `release --apply` needs a committer identity; if git can't find one, say so clearly.
13. **Short hashes are stable only in the fixture.** `make-fixture.sh` fixes identity and dates,
    so hashes like `60d871e` are safe to assert in acceptance tests. Commits a test adds itself
    are not; look those up with `git rev-parse --short`.
14. **Windows.** Run the fixture as `bash make-fixture.sh` (no shebang support). Git prints
    paths with `/` on every platform. `.sh` files keep LF endings (`.gitattributes`).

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

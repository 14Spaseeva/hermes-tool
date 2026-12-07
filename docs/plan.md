# Plan: hermes release tool — TDD from acceptance tests

## Context

`hermes-tool` has the brief (`ASSIGNMENT.md`), the agent setup (`AGENTS.md`, `CLAUDE.md`, the reviewer
subagent and the `/adr` skill) and a copy of `make-fixture.sh`. It has no code yet. The goal is a
CLI that runs `next-version`, `changelog` and `release` on a git monorepo, inside a 90-minute
time box. Everything the tool does depends on git history, so most of the risk sits in the git
layer: reachability, annotated versus lightweight tags, path filters, merges, shallow clones and
config leaking in from the machine. The plan writes acceptance tests first, against fresh fixtures
built by `make-fixture.sh` in temp folders. A separate suite of git edge-case tests builds small
repos by hand. The pure core gets unit tests as it is pulled out.

Decisions taken with the human (they become ADRs, status *proposed*):

| ADR | Decision |
|---|---|
| 0001 | Tests use stdlib `unittest`, with no dependencies. Command: `python3 -m unittest discover -s tests -t . -v` |
| 0002 | The current version is the **highest semver** among the component's **annotated** tags reachable from HEAD |
| 0003 | Dirty tree means uncommitted changes to tracked files, staged or unstaged. Untracked files are ignored. (confirmed by the human) |
| 0004 | Changelog layout: `## <component> X.Y.Z`, then `### Breaking changes` / `### Features` / `### Fixes`. Entries look like `- <description> (<short hash>)`, newest first. A breaking `feat` or `fix` is listed **only** under *Breaking changes*. With no release, stdout is empty, a note goes to stderr, and the exit code is 0 |
| 0005 | `release` with next version `none` prints "nothing to release for <c>" and exits 0 |
| 0006 | After a prerelease, a bump that stays within the prerelease's target version finalises it (`2.0.0-rc.10` + `fix` → `2.0.0`). A larger bump goes beyond it (`1.2.0-rc.1` + breaking → `2.0.0`; but `1.0.0-rc.1` + breaking → `1.0.0`) |

Exit codes: 0 means success, including "none", "already released" and "nothing to release". 1
means the release was refused (dirty tree) or a git operation failed. 2 means a usage error:
unknown component, not a git repo, or bad arguments.

## Layout

```
hermes/                  # package; run with `python3 -m hermes` (no install needed)
  __main__.py, cli.py    # argparse, exit codes, stdout/stderr
  app.py                 # use cases; depends on a GitPort protocol
  core/semver.py         # SemVer parse, precedence, bump including finalising a prerelease
  core/commits.py        # Conventional Commit parser → Commit | warning
  core/changelog.py      # render Markdown
  git.py                 # GitPort + SubprocessGit (runs the git CLI)
tests/
  support/gitenv.py      # isolated git env, fixture builder, CLI runner, ad-hoc repo builder
  acceptance/            # CLI as a subprocess against make-fixture.sh scenarios
  git/                   # git edge cases on hand-built repos
  unit/                  # core, no git
scripts/export-transcripts.sh
.github/workflows/ci.yml
pyproject.toml           # metadata + `hermes` console script; nothing else is required
```

## Test harness (`tests/support/gitenv.py`), written first

- `isolated_env()` points `GIT_CONFIG_GLOBAL` and `GIT_CONFIG_SYSTEM` at an empty temp **file**,
  not `/dev/null`, which doesn't exist on Windows. It also sets `GIT_CONFIG_NOSYSTEM=1`, a fixed
  author and committer, and fixed `GIT_*_DATE`, and disables hooks and signing. Without this,
  the developer's `tag.gpgSign`, `core.abbrev`, hooks or `init.defaultBranch` change the results.
- `build_fixture(scenario)` runs `bash <repo>/make-fixture.sh <tmp>/repo <scenario>`, calling
  `bash` explicitly for Windows, and uses `tempfile.TemporaryDirectory`.
- `run_cli(repo, *args)` runs `[sys.executable, "-m", "hermes", *args]` with `cwd=repo` and
  `PYTHONPATH=<repo root>`. It returns `(code, stdout, stderr)` and never merges the two streams.
- `RepoBuilder` provides `commit(msg, *paths)`, `tag(name, annotated=True)`, `branch`, `merge`
  and `clone(shallow=True)`, for hand-built edge cases.
- Read-only acceptance classes build each scenario once in `setUpClass`. Each test that mutates
  (`--apply`, dirty tree) builds its own fixture.

The fixture is deterministic, so short hashes are stable. Acceptance tests assert them literally,
for example `60d871e`.

## Slices (each one: tests first, watch them fail for the right reason, implement, reviewer subagent, ✋ commit)

### S0. Setup (no product code)
- **AGENTS.md:** add a **"Git pitfalls"** section (content below). Fill in the Commands table:
  test = the unittest command; lint = *none in the time box (stretch: ruff)*.
- **Transcripts:** `scripts/export-transcripts.sh` copies `~/.claude/projects/<slug>/*.jsonl` into
  `ai-transcripts/`. The slug is the absolute path with every non-alphanumeric character replaced by `-`. The script
  copies both the repo's project and its parent `hermes/` project, because this session runs
  there. `/ai-transcripts/` is **already** in `.gitignore`; check it with `git check-ignore`.
  The folder is created by the script and never committed. The script prints a reminder that
  transcripts must be reviewed by hand before sharing.
- Draft ADRs 0001–0006 as `proposed` files, update the `docs/adr/README.md` index and remove the
  open questions they settle. ✋ The human accepts them.
- `tests/support/gitenv.py` plus one smoke test: the fixture builds and has 10 tags. The suite
  must never run zero tests.
- **Done when** `python3 -m unittest discover -s tests -t . -v` shows ≥ 1 test passing.

### S1. Walking skeleton: `next-version`, plus CI
Acceptance (`tests/acceptance/test_next_version.py`), written first:

| Scenario | Command | stdout | Other assertions |
|---|---|---|---|
| base | `next-version core` | `2.0.0` | stderr warns about `ac1e42b Update stuff`; exit 0 |
| base | `next-version cli` | `3.0.0` | the scope says core but the path says cli; the `!` is counted |
| base | `next-version web` | `none` | docs and chore only |
| base | `next-version agent` | `0.1.0` | no tag, so it starts at 0.0.0 |
| base | `next-version nope` | (empty) | exit 2; stderr lists the known components |
| — | in a non-repo temp dir | (empty) | exit 2 |

Implementation: core `semver` and `commits` (unit tests first: `!`, both footer spellings, type
case-insensitive, `feat:` with an empty description is invalid, `Update stuff` is invalid), bump,
`SubprocessGit`, `app.next_version` and `cli`.

CI (`.github/workflows/ci.yml`): a matrix of ubuntu, macos and windows. It uses
`actions/checkout` with **`fetch-depth: 0`** (pitfall 10), `setup-python` 3.14, `shell: bash`
and the unittest command. Done when it passes locally and the workflow is valid YAML.

### S2. Git history edge cases for version resolution (the largest test slice)
Acceptance: **hotfix**: `next-version core` = `1.4.1` (`core/v2.0.0` isn't reachable);
`cli` = `none`; `agent` → exit 2 (not in the tree at HEAD). **prerelease**: `core` = `2.0.0`
(rc.10 beats rc.9 and rc.2, and the bump finalises it); `cli` = `3.0.0`; `agent` = `0.1.0`.

Git tests (`tests/git/`), each on a `RepoBuilder` repo or a base fixture plus extra commits:
1. A lightweight tag `core/v9.0.0` at HEAD is ignored.
2. Non-semver tags (`core/vnext`, `core/v1.2`, `core/v01.0.0`) are ignored and produce no crash.
3. Two components' tags on one commit are each resolved correctly.
4. A component prefix clash: changes in `components/core-utils/` don't count for `core`, and
   `core-utils/v1.0.0` isn't treated as a core tag.
5. A `feat` merged from a side branch (`--no-ff`) counts once. The merge commit itself produces
   no "non-conventional" warning.
6. A side branch whose change was overwritten by the merge result is still counted
   (`--full-history`).
7. An empty commit (`--allow-empty`) and a commit outside `components/` belong to no component.
8. A component dir deleted at HEAD is no longer a component, even if the folder still exists on
   disk.
9. Run from a subdirectory (`components/core/src`): same results.
10. Detached HEAD (like a CI checkout): same results.
11. A shallow clone (`clone --depth 1`) exits 1 with a "shallow clone, fetch full history" error
    instead of a wrong version.
12. A repo with no commits yet exits 2 with a clear message.
13. A commit message with CRLF endings and a `BREAKING-CHANGE:` footer is still breaking.
14. `core/v1.0.0-rc.1` and `core/v1.0.0` on the same commit: the current version is 1.0.0.
15. A non-ASCII commit description round-trips through UTF-8.

### S3. `changelog`
Acceptance (base): `changelog core` →
```
## core 2.0.0

### Breaking changes
- drop legacy config loader (60d871e)

### Fixes
- normalize path separators (60cf586)
- retry on HTTP 503 (64d8d3b)
```
`changelog cli` → Breaking: `rename --out to --output (33b29f0)`; Features: `add --dry-run flag
(36a73fa)`; Fixes: `normalize path separators (60cf586)`. `changelog web` → empty stdout,
stderr note, exit 0. The non-conventional warning goes to stderr only; stdout must be exact.
Unit tests for `render` cover empty sections being left out and the order.

### S4. `release`
Acceptance, each on its own fixture:
- `release core` (dry run) prints `would create tag core/v2.0.0 at 53e9dc3`. Afterwards
  `git tag -l 'core/*'` is unchanged.
- `release core --apply`: `git cat-file -t core/v2.0.0` = `tag` (annotated). `core/v2.0.0^{commit}`
  = HEAD. The tag message contains the changelog.
- Running `--apply` again prints "already released core/v2.0.0 at HEAD", exits 0 and adds no
  tag. `next-version core` → `none`.
- After core is released, `release cli --apply` still works (tags share a commit).
- A modified tracked file → exit 1, "uncommitted changes", no tag. Staged-only → the same. An
  untracked file only → the release goes ahead (ADR 0003).
- `release web` → "nothing to release for web", exit 0.
- hotfix `release core --apply` → `core/v1.4.1` on `release/core-1.x`. prerelease → `core/v2.0.0`.
- A tag `core/v2.0.0` already exists on another commit → exit 1 with a clear message; git's
  error is not passed through raw.

### S5. Deliverables, in whatever time is left
README (install, run, test), `AI-USAGE.md` with the running log, export transcripts.
**Stretch:** CI build number (`github.run_number`); publish as a GitHub Release asset
(wheel/zip) on `v*` tags. This settles the GitHub Packages open point in AGENTS.md (it has no
PyPI registry).

### S6–S10. Release UI and pipeline (after the time box)

Tracked in [issue #2](https://github.com/14Spaseeva/hermes-tool/issues/2).
The slices, scope and definitions of done are in the delivery plan of
[proposal 0001](proposals/0001-release-ui.md) (ADR 0009). Started 2026-12-07 with S6, test
first. S6 is done: `hermes status [--json]` (`tests/acceptance/test_status.py`) and `--json`
on `next-version`, `changelog` and `release` (`tests/acceptance/test_json.py`). S7 is split:
S7a, the pipeline engine in `hermes/pipeline/` (`tests/unit/test_pipeline.py`,
`test_records.py`), and S7b, the default steps, run records in `.git/hermes/runs/` and
`hermes run <c> [--apply] [--json] [--rerun]` (`tests/acceptance/test_run.py`,
`tests/git/test_pipeline_git.py`), are done. S8, command steps from `.hermes/pipeline.toml` (ADR 0010: TOML, Python 3.11+), is
done (`tests/unit/test_config.py`, `tests/acceptance/test_pipeline_config.py`). S9, `hermes ui` (`tests/acceptance/test_ui.py`), and the S9b start script for staging on
Render (`scripts/staging.sh`, `tests/acceptance/test_staging.py`, smoke-tested in CI's image
job) are done; the Render service itself is set up by hand. S10, the optional built-ins `changelog-file`, `push-tag` and `github-release` and steps from
installed packages, is done (`tests/acceptance/test_builtin_steps.py`); the example config,
which is also the user's `fixture-pipeline` config, previews. "Release all" (`hermes run --all`,
the dashboard's button; `tests/acceptance/test_release_all.py`, `test_ui.py`) is done. Next:
live output inside a step, the run log's "who and from where", a lock shared by the CLI and the
UI, and the open ADR questions (staging access, real-repository staging).

## "Git pitfalls" section for AGENTS.md (S0)

1. **Annotated only.** `git tag --merged` lists lightweight tags too. Use
   `git for-each-ref --merged=HEAD --format='%(objecttype) %(refname:strip=2) %(*objectname)' refs/tags/<c>/v*`
   and keep `objecttype == tag`. `%(*objectname)` is the commit the tag points to.
2. **Reachable only.** Always filter by `--merged=HEAD`. Tags on other branches don't count
   (hotfix scenario).
3. **Parse, don't glob.** `<c>/v*` also matches `core/vnext`. Parse each name with a strict
   semver regex and skip anything that doesn't match. Never use git's `version:refname` sort,
   because its prerelease order isn't semver.
4. **Pathspec with a trailing slash.** Use `-- components/core/`, never `components/core`,
   which would also match `core-utils`. Run git from the repo top (`git -C $(git rev-parse --show-toplevel)`).
5. **Range.** Use `<tag>..HEAD`; with no tag, use `HEAD`. Add `--full-history --no-merges`. The
   default history simplification can hide side-branch commits, and merge messages aren't
   Conventional Commits.
6. **Machine formats only.** Use `--format=%h%x1f%B%x1e`, `status --porcelain=v1 -z` and
   plumbing commands. Never parse human-readable output, which changes with locale and config.
   Read the full body (`%B`), not `%s`, or footers are lost. Strip `\r`. Decode as UTF-8 with
   `errors="replace"`.
7. **Components from HEAD's tree.** Use `git ls-tree -d --name-only HEAD components/`, not the
   folder on disk. Empty dirs don't exist in git.
8. **Dirty tree** means tracked changes, staged or unstaged (ADR 0003). Use
   `git status --porcelain=v1 -z --untracked-files=no`.
9. **Idempotency.** Check `git for-each-ref --points-at=HEAD` (annotated, matching the component, strictly parsed) before
   creating a tag. A version tag that exists on *another* commit is an error, not a skip.
10. **Shallow or tagless CI clones** silently look like "no releases". Check
    `git rev-parse --is-shallow-repository` and fail. CI needs `fetch-depth: 0`.
11. **Detached HEAD** is normal in CI. Never require a branch name.
12. **Isolate config in tests** (global, system, hooks, signing, abbrev, identity, dates); see
    `tests/support/gitenv.py`. The tool itself respects the user's config, but `release --apply`
    needs a committer identity. If it's missing, report it clearly.
13. **Windows.** Run `bash make-fixture.sh` explicitly. Git always prints `/` paths. `.sh` files
    keep LF endings (`.gitattributes`).

## Critical files

New: `hermes/**`, `tests/**`, `.github/workflows/ci.yml`, `pyproject.toml`,
`scripts/export-transcripts.sh`, `docs/adr/0001…0006-*.md`, `docs/plan.md` (this plan, saved
after approval). Changed: `AGENTS.md` (git pitfalls, commands), `docs/adr/README.md` (index),
`README.md` (S5). Reused as is: `make-fixture.sh`, `.gitignore` (already ignores
`/ai-transcripts/`), `.gitattributes`.

## Verification

- After every slice: `python3 -m unittest discover -s tests -t . -v`. Paste the output. The test count
  must be > 0 and only grow.
- By hand at the end: `./make-fixture.sh /tmp/x base && cd /tmp/x && python3 -m hermes next-version core`
  for each component and scenario. Run `release core --apply` twice. Check `git cat-file -t`.
- Run the `reviewer` subagent on each slice's diff. ✋ The human reviews and commits.
- Time box: S0 to S3 are the core. S4 is required. S5 is partly stretch. Whatever is missing goes
  into README/AI-USAGE as "what I'd do next".

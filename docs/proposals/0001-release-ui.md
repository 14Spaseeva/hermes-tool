# Proposal 0001. A release UI with one-click releases and a pipeline you can extend

Status: accepted (ADR 0009)
Date: 2026-12-07

## Summary

Add `hermes ui`, a local web app that shows every component, what it would release, and a
**Release** button. One click runs a **release pipeline**: an ordered list of *stages*, each
holding *steps*. hermes ships the steps it already has (checks, plan, tag). A repository can
add its own steps at **any stage**, such as running tests, writing `CHANGELOG.md`, pushing the
tag, publishing a GitHub Release or posting to Slack, without changing hermes.

The pipeline is a new layer under the UI, not part of it. `hermes run` drives the same pipeline
from the command line and from CI, so the button and the script always behave the same way.

## Why

Today a release takes five commands (README, "Releasing a component, step by step"), and
everything after the tag (push, publish, notify) is done by hand or in ad-hoc scripts. Each
team that adopts hermes will want different extra steps. If the steps are hard-coded, every new
need becomes a change to hermes.

## Goals and non-goals

**Goals**
- Releasing a component that needs it takes **one click** after a preview. Releasing every
  component that needs it also takes one click.
- Any step can be added **before, between or after** the built-in steps, per repository, with
  no change to hermes.
- The preview (dry run) and the real run go through the **same pipeline**, so "would do" means
  "will do" (the same rule as `release` today, ADR 0007).
- The runtime still needs nothing beyond Python and git (ADR 0001's spirit, `dependencies = []`).

**Non-goals (for this proposal)**
- A hosted or multi-user server. The UI runs locally, on the developer's machine or a CI runner.
  A shared instance may come later; the design keeps that possible (see "Extensions").
- Approvals, roles and audit for teams. They can come later as steps (see "Extensions").
- Replacing CI. A pipeline step can *trigger* CI; it doesn't become one.

## The user's view

### 1. Dashboard

```
hermes · repo: ~/src/monorepo · HEAD 53e9dc3 (main) · tree: clean               [Release all (2)]
┌───────────┬──────────┬──────────┬────────┬─────────┬──────────────────────────────────────┐
│ component │ current  │ next     │ bump   │ commits │                                      │
├───────────┼──────────┼──────────┼────────┼─────────┼──────────────────────────────────────┤
│ core      │ 1.4.0    │ 2.0.0    │ major  │ 4 (1 ⚠) │ [Preview] [Release core 2.0.0]       │
│ cli       │ 2.3.1    │ 3.0.0    │ major  │ 3       │ [Preview] [Release cli 3.0.0]        │
│ web       │ 0.9.0    │ —        │ none   │ 2       │ nothing to release                   │
│ agent     │ —        │ 0.1.0    │ minor  │ 1       │ [Preview] [Release agent 0.1.0]      │
└───────────┴──────────┴──────────┴────────┴─────────┴──────────────────────────────────────┘
⚠ 1 non-conventional commit skipped (ac1e42b "Update stuff")
```

The table is `hermes status --json` (already on the roadmap) rendered as HTML. A blocker that
applies to the whole repo (dirty tree, shallow clone, no committer identity) is shown in the
header, and it disables every Release button, with the reason.

### 2. Preview (the dry run)

**Preview** runs the whole pipeline in dry-run mode and shows what each step *would* do:

```
Release core 2.0.0                                                                   [×]
─────────────────────────────────────────────────────────────────────────────────────────
Changelog                          │ Pipeline (dry run)
## core 2.0.0                      │ preflight   ✓ tree clean · ✓ full history · ✓ identity
### Breaking changes               │ plan        ✓ 1.4.0 → 2.0.0
- drop legacy config loader        │ prepare     ✓ write components/core/CHANGELOG.md   (repo)
### Fixes                          │             ✓ commit "chore(release): core 2.0.0"  (repo)
- normalize path separators        │ verify      ✓ run: make -C components/core test    (repo)
- retry on HTTP 503                │ tag         ✓ create tag core/v2.0.0
                                   │ publish     ✓ push tag to origin          ⛔ point of no return
                                   │             ✓ GitHub Release core/v2.0.0           (repo)
                                   │ notify      ✓ post to #releases                    (repo)
─────────────────────────────────────────────────────────────────────────────────────────
                                                          [Cancel]  [Release core 2.0.0]
```

Steps marked *(repo)* come from the repository's config, and the preview shows the exact
command each one runs, so nobody approves a command they haven't seen.

The **Release** button on the dashboard opens the preview; the release starts only from the
preview's own button, which names the tag, with the point of no return shown in text above it
(decided 2026-12-07, see "Decisions made"). If any step can't be done, that button is
disabled. With **Dry run** on (the default), the button runs the whole pipeline in preview
mode right away, live, changing nothing.

### 3. Live run

```
Release core 2.0.0 · run 2026-12-07T14:02:11Z                                  running…
  ✓ preflight   0.2s
  ✓ plan        0.1s
  ✓ prepare     0.4s   wrote components/core/CHANGELOG.md, committed 7f1c2aa
  ● verify      12.8s  make -C components/core test
  │ ...  Ran 48 tests  OK
  ○ tag
  ○ publish
  ○ notify
```

Each step's output streams in as it happens. When a step fails, the run stops and shows what
was already done and what was undone (see "Failure"). Every run is kept as a JSON log, and a
**History** tab lists them.

## Design

### Layers

The existing rule, that dependencies point down only, stays. Two layers are added on top:

| Layer | Responsibility | May use |
|---|---|---|
| `ui` *(new)* | HTTP server, static page, server-sent events for live output | `pipeline` |
| `cli` | adds `hermes run`, `hermes status`, `hermes ui` | `pipeline`, `app` |
| `pipeline` *(new)* | load the pipeline config, order the steps, run them, keep the run log | `app`, `GitPort` |
| `app` | the use cases, unchanged: `plan`, `changelog_plan`, `release` | `core`, `GitPort` |
| `core`, `git` | unchanged | |

`app.release` is not rewritten. The built-in `tag` step calls it, so all the rules in ADRs
0002–0008 still apply on the button's path.

### Stages

A pipeline is a fixed list of **stages**. Their order is part of hermes's contract, so a step
added to a stage always knows what has already happened:

| # | Stage | What's true when it starts | Default steps |
|---|---|---|---|
| 1 | `preflight` | nothing yet | `check-shallow`, `check-tree`, `check-identity` |
| 2 | `plan` | the repo can be released from | `plan` (sets `version`, `tag`, `changelog`) |
| 3 | `prepare` | the version is known | — (for example: write `CHANGELOG.md`, bump a version file, commit) |
| 4 | `verify` | the commit to release exists | — (for example: tests, build) |
| 5 | `tag` | the commit has been verified | `tag` (`app.release(apply=…)`) |
| 6 | `publish` | the local tag exists | — (for example: `push-tag`, GitHub Release, package upload) |
| 7 | `notify` | the release is public | — (Slack, email, an issue comment) |
| — | `on-failure` | some step failed | — (for example: alert) |
| — | `finally` | always, last | — (clean-up) |

**A step can go anywhere.** Inside a stage, steps run in the order listed. A step can also say
`before: <step>` or `after: <step>` to sit next to a built-in step, for example a licence check
`before: tag`. Steps can be added to every stage, including `preflight` and `plan`. A
`plan` step could, for example, refuse a major release on a maintenance branch.

The **default steps** in the table are always there without being listed. A `[[step]]` with a
default step's name and no `run` or `uses` configures it, for example
`name = "check-identity"`, `enabled = false`. Only `check-identity` can be switched off: the
rules depend on `check-tree`, `plan` and `tag` (ADR 0003 and the idempotence rules), and the git
layer refuses a shallow clone whatever the config says (pitfall 10).

### The step contract

```python
class Step(Protocol):
    name: str
    stage: Stage
    irreversible: bool          # True from the first step others can see (push, publish)
    always: bool                # run on every retry, even after it passed

    def applies(self, ctx: RunContext) -> bool: ...      # e.g. only for component "web"
    def preview(self, ctx: RunContext) -> StepPreview: ... # dry run: what it would do; raises if it can't
    def run(self, ctx: RunContext) -> StepResult: ...       # do it; must be safe to run again
    def undo(self, ctx: RunContext) -> None: ...            # optional; best effort


@dataclass
class RunContext:
    component: str
    head: str                    # may change in `prepare` if a step commits
    plan: ReleasePlan | None     # set by the `plan` stage
    version: SemVer | None
    tag: str | None
    changelog: str | None
    dry_run: bool
    outputs: dict[str, dict]     # each step's outputs by step name, for later steps
    failed_step: str | None      # set for `on-failure` steps
    log: StepLog                 # streamed to the UI and kept in the run log
```

Three rules every step follows, the same ones `release` follows today:
1. **`preview` runs no side effects** and fails if `run` would fail for a reason it can see.
2. **`run` is safe to run again.** A second run after a crash skips the work already done
   (like "already released", ADR 0005/0007).
3. **Warnings are data.** A step returns them, and the UI or CLI decides how to show them.

### Three ways to add a step

1. **A shell command, in the repository config.** This covers most needs and requires no Python:

   ```toml
   # .hermes/pipeline.toml (in the target repo)
   schema = 1

   [[step]]
   name   = "test"
   stage  = "verify"
   run    = "make -C components/{component} test"

   [[step]]
   name   = "changelog-file"
   stage  = "prepare"
   uses   = "hermes/changelog-file"         # built-in, optional
   with   = { path = "components/{component}/CHANGELOG.md", commit = true }

   [[step]]
   name   = "push"
   stage  = "publish"
   uses   = "hermes/push-tag"
   with   = { remote = "origin" }

   [[step]]
   name   = "deploy-web"
   stage  = "publish"
   when   = { component = ["web"] }
   run    = "./deploy.sh {version}"
   preview = "./deploy.sh --dry-run {version}"   # optional; default: show the command only
   irreversible = true

   [[step]]
   name   = "slack"
   stage  = "notify"
   run    = "scripts/notify-slack.sh"
   ```

   A command step gets the context as environment variables (`HERMES_COMPONENT`,
   `HERMES_VERSION`, `HERMES_TAG`, `HERMES_HEAD`, `HERMES_DRY_RUN`, and `HERMES_CHANGELOG_FILE`
   pointing at a temporary file), and can pass values on to later steps by writing
   `key=value` lines to `$HERMES_OUTPUT` (the same idea as `$GITHUB_OUTPUT`).

2. **A Python step in a package**, found through the entry-point group `hermes.steps`
   (`importlib.metadata`, in the stdlib). `uses = "acme/sbom"` then names it. This is for
   steps that are shared between repositories.

3. **An optional built-in step** shipped with hermes, used with `uses = "hermes/…"`. The list
   starts small: `changelog-file`, `push-tag`, `github-release` (uses `gh` if it's installed).
   `push-tag` and `github-release` mark themselves `irreversible`. New built-ins are added only
   once several repositories need the same thing. (These are opt-in; the default steps in the
   stage table are always there.)

The built-ins' settings (`with`), as built in S10:

| Step | Settings | What it does |
|---|---|---|
| `hermes/changelog-file` | `path` (default `components/{component}/CHANGELOG.md`, inside the repository), `commit` (default `true`), `message` (default `chore(release): {tag}`) | puts the release's section at the top of the file and commits only that file; running it again adds nothing; on a failure before the point of no return it undoes its own commit (`git reset --keep`) |
| `hermes/push-tag` | `remote` (default `origin`), `branch` (default `false`: also push the current branch, refused on a detached HEAD) | one atomic push of the tag (and the branch); irreversible; the preview checks the remote exists and pushes nothing |
| `hermes/github-release` | `title` (default `{tag}`), `notes` (`changelog`, or the text itself), `draft`, `repo` | `gh release create <tag> --verify-tag`, unless the release exists; irreversible; the preview checks `gh` is installed and calls nothing |

A **package step** is an entry point in the group `hermes.steps` whose name is the `uses`
value (`acme/sbom = acme_sbom:make`). hermes calls it with the step's `StepSpec` (name, stage,
`before`/`after`, `irreversible`, `always`, `settings` from `with`) and expects a `BaseStep`
with the same name back; `when` is applied by hermes. A switched-off package step
(`enabled = false`) needs no package. Unknown settings, built-ins or packages are config
errors (exit 2).

With no `.hermes/pipeline.toml`, the pipeline is exactly today's `release --apply`:
preflight → plan → tag. Nothing changes for current users.

### Config keys

The full list, as recorded in [ADR 0009](../adr/0009-release-ui-and-pipeline.md). A complete
example that uses every key is in [docs/examples/pipeline.toml](../examples/pipeline.toml).
The keys don't depend on the file format, which is still open (TOML needs Python 3.11).

**Top level**

| Key | Meaning |
|---|---|
| `schema` | the config's format version, starting at `1`, so hermes can refuse or migrate a config it doesn't understand |
| `[defaults]` | `shell` and `timeout`, applied to every command step |
| `[[step]]` | one table per step, in order |

**Each step**

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | unique; used by `before`/`after`, `--rerun` and `{steps.<step>.<key>}` |
| `stage` | yes, except when configuring a default step | one of the stages above |
| `run` | `run` or `uses` | a shell command |
| `uses` | `run` or `uses` | an optional built-in `hermes/<name>` or a package step `<owner>/<name>`; neither, to configure a default step |
| `with` | no | settings for a `uses` step; for example `hermes/push-tag` takes `remote` and `branch` (also push the branch, so a `prepare` commit reaches the remote) |
| `before` / `after` | no | another step's name, in the same stage |
| `when` | no | when the step applies; for now only `component = [...]` |
| `preview` | no | the dry-run command; without it the preview only shows `run` |
| `irreversible` | no | can't be undone; the first one is the point of no return (`push-tag` and `github-release` set it themselves) |
| `always` | no | run on every retry, even after it passed |
| `enabled` | no | default `true`; of the default steps only `check-identity` can be switched off, and `enabled` is the only key a default step takes |
| `timeout` | no | overrides the default |

**Placeholders** (no spaces inside, and not after `$`, so shell `{ …; }` and `${var}` pass
through) in `run`, `preview` and `with`: `{component}`, `{version}`, `{tag}`, `{head}`,
`{steps.<step>.<key>}` (an output of an earlier step) and, in `on-failure` steps only,
`{failed_step}`. Commands also get the environment variables and `$HERMES_OUTPUT` described
above.

### Failure

- A failing step stops the run. Steps in `on-failure`, and then `finally`, still run.
- Completed steps are **undone in reverse order**, stopping at the most recent passed step
  marked `irreversible`. Example: if the tests in `verify` fail, the `prepare` commit is reset. If the
  GitHub Release in `publish` fails after the tag was pushed, nothing is undone. The run says
  that clearly and offers **Retry**, which carries on from the failed step (see "Passed steps
  don't run again").
- The preview marks the first irreversible step as the *point of no return*, so it's visible
  before anyone clicks.

### Passed steps don't run again

A step that passed for a release doesn't run again for that release. A retry, a second click
or a second `hermes run` skips it and shows `✓ passed earlier (run <id>)`. Only the failed step
and the ones after it run.

**What "the same release" means.** Each run is an *attempt*, identified by:

| Key | Why |
|---|---|
| component | |
| tag (`core/v2.0.0`) | a different version is a different release |
| base commit: HEAD's full hash when the run started | a new commit means new code, so everything runs again |

A `prepare` step can commit and move HEAD. So each passed step records the commit it started
on and the commit it left. A new run continues an earlier attempt when the tag matches **and**
HEAD is either that attempt's base commit or the commit its last passed step left. Without
this, a retry after a `prepare` commit would see a new HEAD, commit the changelog a second
time, and release the wrong commit.

**A step also runs again when:**
- its definition changed: the record keeps a hash of the step's config (command, `with`,
  `when`), so editing a step makes it run again
- it was undone: an undone step is no longer counted as passed
- the user asks for it: `hermes run <c> --rerun <step>` (or a **Run again** link next to the
  step in the UI); `--rerun all` starts a fresh attempt

**Exceptions: steps that always run.**
- The default `preflight` checks. They read the current state of the working tree, which can
  change without a new commit (a dirty tree, a lost identity). They have no side effects and
  take milliseconds, so running them again costs nothing and keeps ADR 0003 true.
- Every `on-failure` and `finally` step. They belong to the run (alert, clean up), not to the
  release.
- A repository's step with `always = true`. Other `preflight` steps follow the normal rule.

**Where it's recorded.** In the run log, `.git/hermes/runs/<id>.json`: per step, its status,
the commits before and after, the config hash and its outputs (so later steps still get
`outputs` from a skipped step). The record is local. On another machine or a fresh CI clone,
steps run again, and the rule that every step is safe to run again keeps that correct (decided,
see "Decisions made"). The record is an optimisation and a guard against duplicates, not the
only protection.

### "Release all"

"Release all" starts **one run per component** (decided, see "Decisions made"). It runs them
one at a time, in name order (later, in dependency order if a repo declares one). Each run has
its own preview, its own point of no return, its own log and its own Retry. The dashboard
shows one row of progress per component.

- On the command line it's `hermes run --all` (a dry run) and `hermes run --all --apply`.
- A failure stops only that component by default. `--stop-on-failure` stops the rest.
- Clicking **Release all** again after a failure is safe. Components already released are
  "already released" (ADR 0007), and in a component that failed halfway, the steps that
  passed don't run again (see above). Only what's left runs.
- The preview of "Release all" lists each component's pipeline, so every point of no return
  is visible before the click.

### The server

- `hermes ui [--port 0] [--open]` starts `http.server` from the stdlib, bound to **127.0.0.1
  only**, prints `http://127.0.0.1:<port>/?token=<random>`, and opens the browser.
- One static page (HTML, CSS and plain JavaScript, no build step, shipped inside the wheel).
  Live output uses server-sent events.
- Small JSON API, which `hermes run --json` reuses:
  `GET /api/status`, `POST /api/preview`, `POST /api/runs`, `GET /api/runs/<id>/events`,
  `GET /api/runs`, `POST /api/runs/<id>/retry`.
- **One run at a time per repository** (a lock file in `.git/hermes/`), because two runs would
  race on the tree and the tags.
- Run logs go to `.git/hermes/runs/<id>.json`: local, never committed, out of the tree. Each
  log records who started the run (git's committer identity) and from where (`ui` or `cli`).

### Security

- The server binds to localhost only, needs the token for every request, and checks `Origin`
  on POSTs, so another website can't trigger a release from the developer's browser.
- Command steps come from the repository, so they're trusted the way a `Makefile` is. The preview
  shows every command, with the values filled in, before it runs.
- hermes never stores credentials. `push-tag` uses git's own credentials, and `github-release`
  uses `gh`'s.

## Alternatives considered

| Option | Why not |
|---|---|
| Hard-code push / GitHub Release / notify into `release` | Every new need becomes a hermes change; this is the problem the proposal solves |
| Plain git hooks or a wrapper shell script | No preview, no undo, no UI, and nothing stops a hook from running in the wrong order |
| A web framework (Flask, FastAPI) and a JS build (React) | New runtime dependencies and a frontend build for one page; the stdlib covers it |
| A desktop app (Electron, Tauri) | Heavy to ship and sign on three operating systems, for a page that a browser shows fine |
| A terminal UI (Textual) | A third-party dependency, and harder to share as a link or run on a CI machine |
| Run the pipeline in GitHub Actions only | Ties hermes to one CI and gives no local preview; a step can still trigger a workflow |

## Decisions that need an ADR

The proposal depends on these. [ADR 0009](../adr/0009-release-ui-and-pipeline.md) records
items 2, 3, 4, 6, 7 and 8; [ADR 0010](../adr/0010-pipeline-config-toml-python-311.md) records
item 1; item 5 is an open question in the ADR index.

1. **Config format and the Python floor.** TOML needs `tomllib`, which is in the stdlib from
   Python 3.11. Python 3.10 reached end of life in October 2026, so the recommendation is to
   raise `requires-python` to `>=3.11` (and the CI job that tests 3.10). The alternative is
   JSON config, which is harder to write by hand and can't hold comments.
2. **Stage list and order** as a public contract (the table above).
3. **Undo up to the last irreversible step**, and retry from the failed step.
4. **Which default steps can't be switched off** (`check-shallow`, `check-tree`, `plan`,
   `tag`).
5. **A `prepare` step that commits moves HEAD.** The tag then goes on the new commit, and the
   plan is checked again, so the release commit itself doesn't change the version.
6. **Where run state lives** (`.git/hermes/`), and the single-run lock.
7. **Passed steps don't run again** for the same component, tag and base commit. Covers the
   attempt key, the config hash, `--rerun`, and the exception for built-in `preflight` checks.
8. **"Release all" is one run per component.**

## Decisions made

- 2026-12-07: **"Release all" is one run per component**, not one run with a single point of
  no return. Each component can be retried on its own, which is simpler.
- 2026-12-07: **Steps that passed don't run again** on the same tag and commit. Details are in
  "Passed steps don't run again".
- 2026-12-07: **The default `preflight` checks run on every run and every retry**, as an
  exception to the rule above: clean tree, full history, committer identity. They read state
  that can change without a new commit, have no side effects and cost milliseconds; skipping
  them could tag a dirty tree (ADR 0003). Accepted for now; can be revisited if a check
  becomes slow.
- 2026-12-07: **Passed-step records stay local** (`.git/hermes/`) and are not shared between
  machines, for example through `git notes`. A CI retry runs again the steps that passed on a
  laptop, which is correct because every step is safe to run again. Sharing can be added later
  without changing the step contract.
- 2026-12-07: **The UI is local-only for now.** A shared instance (on a CI runner or a team
  server) may be built later, so the design keeps that possible, but authentication is out of
  scope for this proposal. See "Extensions".
- 2026-12-07: **A staging instance simulates the whole pipeline**, as the one exception to
  local-only. It runs the dev image on a throwaway `make-fixture.sh` repository whose `origin`
  is a bare repository in the same container, so every step, `publish` included, really runs
  but nothing leaves the container. It holds no credentials. Where it's hosted is still open.
- 2026-12-07: **Dev images of hermes** are published to GitHub Packages from now on: every green
  push to `main` or `rr/**` gives `ghcr.io/14spaseeva/hermes-tool:0.2.0-dev.<build number>` (the
  next minor after the last release) and `:dev`.

- 2026-12-07: **A real release takes two clicks**: Release opens the preview, and the run starts
  from the preview's button. Was one click (preview, then start at once), which never showed the
  point of no return before an irreversible run. A dry run (on by default) stays one click.
- 2026-12-07: **Staging runs on Render** (render.com) as a Web Service from the dev image,
  started with `staging` (`scripts/staging.sh`). The same image runs the CLI and `hermes ui`
  locally. The UI gets `--read-only` (previews only) for a server others can reach.

- 2026-12-07: **Staging can also run on a real repository**: `HERMES_REPO` with a deploy key in
  `HERMES_SSH_KEY` (the user's test repository is `14Spaseeva/fixture-pipeline`). This relaxes
  "nothing leaves the container" from ADR 0009 for that mode only; it needs recording in an ADR
  (`/adr`), together with who may open the staging instance.

## Delivery plan

Vertical slices, each shippable alone, in the same style as `docs/plan.md`. Each one is test
first, with integration tests on a fresh `make-fixture.sh` repo.

| Slice | Scope | Done when |
|---|---|---|
| S6 | `hermes status [--json]` and `--json` on the existing commands | the dashboard's data is available from the CLI; acceptance tests on all three fixtures |
| S6b | dev images: `Dockerfile`, `scripts/dev-version.sh`, CI job pushing `<next minor>-dev.<n>` and `dev` to ghcr.io | the script is tested; CI smoke-tests the image on a fixture before pushing |
| S7 | `pipeline` package: stages, step contract, default pipeline = today's `release`; `hermes run <c> [--apply]`; run log with passed-step records | `hermes run` on the fixtures gives exactly the same tags and outputs as `release`; unit tests for ordering, `before`/`after`, undo, and the attempt key (same tag and commit skips; a new commit, a changed config or `--rerun` runs again) |
| S8 | `.hermes/pipeline.toml`: command steps, env vars, `$HERMES_OUTPUT`, `when` | a fixture with a `publish` step that fails once: the retry doesn't run the steps that passed (a counter file shows each ran once) and finishes the release; a `prepare` step that commits is not repeated on retry |
| S9 | `hermes ui`: dashboard, preview, one-click release, live log, history; `--host` for containers | a test drives the JSON API end to end on a fixture; the page is checked by hand in a browser on macOS, Linux and Windows |
| S9b | staging: an image entrypoint that builds a fixture with a bare `origin` and starts `hermes ui --host 0.0.0.0`; deploy to the chosen host | a full one-click release on staging, `publish` included, pushes only into the container's bare repo |
| S10 | built-ins `changelog-file`, `push-tag`, `github-release`; entry-point plugins | push tested against a local bare repo; `github-release` tested with a fake `gh` on `PATH` |

S6 and S7 are useful even if the UI is never built: scripts and CI get JSON output and the
pipeline.

## Extensions this design leaves room for

Each of these is just a new step or stage, not a redesign:
- **Approval:** a `preflight` step that waits for a second person's OK (for example, a GitHub
  review on a release PR).
- **Prereleases:** `release --pre rc` (on the roadmap) adds a field to the plan; the pipeline
  doesn't change.
- **Release order between components:** "Release all" reads a dependency graph.
- **The container image:** dev images are published now (S6b). `hermes ui` can run in one with
  the repo mounted, and the staging instance (S9b) is one.
- **A shared instance** (on a CI runner or a team server), maybe later. Not built now, but
  nothing in this design blocks it:
  - the UI talks to the pipeline only through the JSON API, so a shared server is a new way
    to host the same API, not a new UI
  - the token check sits in one place in the server, so it can be replaced by real
    authentication (for example GitHub OAuth) without touching the steps
  - each run log already records who started the run and from where, so an audit trail needs
    no new format
  - the single-run lock and the run state are per repository, which still holds when several
    people share one server

  It would need its own proposal and ADRs: authentication and roles, who can release which
  component, where credentials for `push-tag` and `github-release` live, and binding to
  something other than localhost.

## Open questions

- Who can open the staging instance beyond holding its token (GitHub sign-in is proposed for a
  shared instance). Where it runs is decided: Render.

# 0009. Releases run through a pipeline of fixed stages that any repository can extend, started from a local UI or the CLI

Status: accepted; proposal 1 accepted; the UI page rule is partly superseded by [0011](0011-ui-react-shadcn.md)
Date: 2026-12-07

## Context
A release takes five commands today, and everything after the tag (push, GitHub Release,
notifications) is done by hand. Teams want a one-click release, and each team needs different
extra steps: tests, a `CHANGELOG.md` commit, a deploy, a Slack message. If those steps are
built into hermes, every new need becomes a hermes change. The runtime must still need only
Python and git (`dependencies = []`). The full design is in
[proposal 0001](../proposals/0001-release-ui.md), and an example config covering every stage
is in [docs/examples/pipeline.toml](../examples/pipeline.toml).

## Decision
- **A `pipeline` layer** between `cli`/`ui` and `app`. A release is a fixed, ordered list of
  stages: `preflight`, `plan`, `prepare`, `verify`, `tag`, `publish`, `notify`, then
  `on-failure` (only after a failure) and `finally` (always). The order is a public contract.
- **Steps can be added at any stage**, in the order listed, or next to another step with
  `before:`/`after:`. A step is a shell command in the repository's `.hermes/pipeline.toml`, a
  Python step found through the `hermes.steps` entry point, or an optional built-in
  (`uses = "hermes/<name>"`, such as `push-tag`). With no config, the pipeline is exactly
  today's `release --apply`.
- **Default steps** are always in the pipeline without being listed: `check-shallow`,
  `check-tree`, `check-identity` (`preflight`), `plan` (`plan`) and `tag` (`tag`). A `[[step]]`
  with a default step's name and no `run`/`uses` configures it (`enabled`, `timeout`); its
  `stage` can be left out. `check-shallow`, `check-tree`, `plan` and `tag` can't be switched
  off: the rules depend on them, and the git layer refuses a shallow clone anyway (pitfall 10).
- **The config keys** (the file format itself is still open, see Consequences):
  - top level: `schema` (the config's format version, starting at `1`, so hermes can refuse or
    migrate a config it doesn't understand), `[defaults]` (`shell`, `timeout`, applied to every
    command step) and a list of `[[step]]` tables
  - each step: `name`, `stage` (except when configuring a default step), and one of `run` (a shell command) or `uses` (a built-in
    `hermes/<name>` or a package step `<owner>/<name>`) with its settings in `with`; optional
    `before`/`after` (another step's name, in the same stage), `when` (for now only
    `component = [...]`), `preview` (the dry-run command; without it the preview only shows
    `run`), `irreversible` (optional built-ins that can't be undone, such as `push-tag` and
    `github-release`, set it themselves), `always` (run on every retry), `enabled` (default
    `true`) and `timeout` (overrides the default)
  - placeholders in `run`, `preview` and `with`: `{component}`, `{version}`, `{tag}`, `{head}`,
    `{steps.<step>.<key>}` (an output of an earlier step) and, in `on-failure` steps only,
    `{failed_step}`
  - commands get the same values as `HERMES_COMPONENT`, `HERMES_VERSION`, `HERMES_TAG`,
    `HERMES_HEAD`, `HERMES_DRY_RUN` and `HERMES_CHANGELOG_FILE`, and pass outputs on by writing
    `key=value` lines to `$HERMES_OUTPUT`
  - built-in steps take their own `with` settings; for example `hermes/push-tag` takes
    `remote` and `branch` (also push the branch, so a `prepare` commit reaches the remote)
- **The default `tag` step calls `app.release`**, so ADRs 0002–0008 hold on every path.
- **Every step has a preview** (dry run, no side effects, fails if the real run would) **and is
  safe to run again.** One click runs the preview first and starts the release only if every
  step can be done.
- **Steps that passed don't run again** for the same component, tag and base commit (HEAD's
  full hash when the run started). A run continues an earlier one when HEAD is that base commit
  or the commit the last passed step left, so a `prepare` commit isn't made twice. A step runs
  again if its config changed, it was undone, or the user asks (`--rerun <step>`;
  `--rerun all` starts a fresh attempt). A retry carries on from the failed step.
- **Exceptions that run every time:** the default `preflight` checks (clean tree, full
  history, committer identity), because they read state that changes without a new commit,
  have no side effects, and skipping them could tag a dirty tree (ADR 0003); every
  `on-failure` and `finally` step, because they belong to the run, not to the release; and a
  repository's step with `always = true`.
- **On failure**, passed steps are undone in reverse order, stopping at the most recent
  passed step marked `irreversible` (for example a pushed tag). The preview marks the *first*
  irreversible step as the point of no return.
- **The CLI:** `hermes run <c>` is a dry run that prints the preview; `--apply` runs it, like
  `release`. `hermes run --all [--apply]` is "Release all".
- **"Release all" is one run per component**, each with its own preview, point of no return
  and retry. A failure stops only that component unless `--stop-on-failure` is given.
- **Run records stay local** in `.git/hermes/`: run logs, passed-step records, and a lock so
  only one run per repository happens at a time. They aren't shared between machines; a run
  elsewhere repeats the steps, which is safe because every step can run again.
- **`hermes ui` is local-only:** a stdlib `http.server` on 127.0.0.1 with a random token and an
  `Origin` check, one static page with no build step, and live output over server-sent events.
  It uses the same JSON API as `hermes run --json`. A shared instance may come later and
  needs its own ADR (authentication, roles, credentials).
- **One exception: a staging instance that simulates the whole pipeline.** It runs the
  published dev image (`ghcr.io/14spaseeva/hermes-tool:<next minor>-dev.<build>`) on a
  throwaway repository built by `make-fixture.sh`, whose `origin` is a bare repository inside
  the same container. Every step, including `push-tag` and other `publish` steps, really runs,
  but nothing leaves the container and it holds no credentials. It can be reset by restarting.
  Inside a container `hermes ui` has to listen on `0.0.0.0` (`--host`), so the token stays
  required. The host it runs on is still open (ADR index).
- **Dev images:** every green push to `main` or `rr/**` publishes a container image tagged
  `<next minor>-dev.<build number>` (from `scripts/dev-version.sh`) and `dev`. The build number
  is a separate numeric identifier, so semver orders `dev.10` after `dev.9`.

## Considered
- **Hard-code push, GitHub Release and notifications into `release`:** every new need becomes
  a hermes change.
- **git hooks or a wrapper script:** no preview, no undo, no UI, and no control over order.
- **One run for "Release all" with a single point of no return:** one failing component blocks
  or complicates the retry of all the others.
- **Re-run every step on retry:** simpler, but repeats slow steps (tests) and steps with side
  effects (a `prepare` commit) that relied on running once.
- **Share passed-step records between machines (`git notes`):** a CI retry could skip steps that
  passed on a laptop, but it adds a sync format and pushes notes nobody asked for.
- **Flask/FastAPI with a React frontend, Electron/Tauri, or a Textual TUI:** new runtime
  dependencies or a heavy build and signing, for one page.
- **Run the pipeline only in GitHub Actions:** ties hermes to one CI and gives no local
  preview.

## Consequences
- Repositories add their own release steps without changes to hermes, and the button, the CLI
  and CI behave the same way.
- Steps must follow the contract (preview without side effects, safe to run again); a step that
  doesn't can still break a retry, and hermes can't check that for repository-provided commands.
- Command steps from `.hermes/pipeline.toml` are trusted like a `Makefile`; the preview shows
  each command, with values filled in, before it runs.
- New state under `.git/hermes/` has to be kept consistent: the lock, the run logs and the
  config hash of each step.
- Still to decide when the code reaches them (listed in the ADR index): the config format and
  Python floor (TOML needs 3.11), and how the plan is checked again after a `prepare` commit
  moves HEAD.
- Tests: unit tests for stage order, `before`/`after`, undo and the attempt key; integration
  tests on a `make-fixture.sh` repo where a failing `publish` step is retried and each passed
  step ran once.

## Proposal 1 (2026-12-07): rules found while building S8
Status: accepted

### Problem
Building the command steps (S8) showed four gaps:
- A default step with a `timeout` would be a promise hermes can't keep: default steps run
  inside hermes, not as commands.
- After a `prepare` step commits, the version can change (open question in the ADR index).
  Tagging the new version would release something nobody previewed.
- Every passed step was marked "undone" after a failure, even a command step with nothing to
  undo. A `prepare` commit was then made again on the retry.
- `{...}` placeholders clashed with shell syntax (`{ echo; exit 1; }`, `${var}`).

### Change
In the Decision's config keys:
- "A `[[step]]` with a default step's name and no `run`/`uses` configures it (`enabled`,
  `timeout`)" becomes "... configures it (`enabled` only; default steps take no `timeout`)".
- Placeholders are `{name}` or `{steps.<step>.<key>}`: no spaces, and not after `$`. Shell
  groups and variables pass through.

Added to the Decision:
- **The `tag` step checks the plan again.** If HEAD now gives a different version than `plan`
  did (a `prepare` step committed a change to the component), it refuses and tags nothing.
- **A step with nothing to undo stays passed after a failure** (command steps, the checks).
  Only steps that can undo something (the `tag` step) are undone.

### Consequences
- A retry after a failed `publish` doesn't repeat a `prepare` commit
  (`tests/acceptance/test_pipeline_config.py`, `RetryAfterAFailedPublish`).
- A release commit that changes the version is refused
  (`test_a_version_change_after_prepare_is_refused`); the open question in the ADR index is
  answered by this proposal.
- A `prepare` commit can't be undone by hermes yet, so a failing `verify` leaves it in place.
  An optional built-in step (S10) can undo its own commit.

## History
- 2026-12-07: proposed.
- 2026-12-07: config keys added, from the example in `docs/examples/pipeline.toml`.
- 2026-12-07: aligned with proposal 0001: default vs optional built-in steps, `check-shallow`
  can't be switched off, the point of no return is the first irreversible step,
  `on-failure`/`finally` always run, the `hermes run` CLI.
- 2026-12-07: staging instance and dev images added.
- 2026-12-07: accepted.
- 2026-12-07: proposal 1 added (S8: default-step timeout, version check at tag, steps with nothing to undo, placeholder syntax).
- 2026-12-07: proposal 1 accepted.
- 2026-12-07: verification and completion tracked in [issue #2](https://github.com/14Spaseeva/hermes-tool/issues/2).
- 2026-12-07: [ADR 0011](0011-ui-react-shadcn.md) proposed: the page becomes a Vite + React + shadcn/ui build instead of "one static page with no build step".
- 2026-12-07: the UI page rule superseded by ADR 0011 (accepted).

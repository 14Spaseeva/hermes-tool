# 0009. Releases run through a pipeline of fixed stages that any repository can extend, started from a local UI or the CLI

Status: proposed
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
  Python step found through the `hermes.steps` entry point, or a built-in. With no config, the
  pipeline is exactly today's `release --apply`.
- **The built-in `tag` step calls `app.release`**, so ADRs 0002–0008 hold on every path. The
  built-ins `check-tree`, `plan` and `tag` can't be switched off.
- **Every step has a preview** (dry run, no side effects, fails if the real run would) **and is
  safe to run again.** One click runs the preview first and starts the release only if every
  step can be done.
- **Steps that passed don't run again** for the same component, tag and base commit (HEAD's
  full hash when the run started). A run continues an earlier one when HEAD is that base commit
  or the commit the last passed step left, so a `prepare` commit isn't made twice. A step runs
  again if its config changed, it was undone, or the user asks (`--rerun <step>`).
- **The built-in `preflight` checks run every time**, as an exception: clean tree, full
  history, committer identity. They read state that changes without a new commit and have no
  side effects; skipping them could tag a dirty tree (ADR 0003).
- **On failure**, passed steps are undone in reverse order back to the last step marked
  `irreversible` (for example a pushed tag). The preview shows that step as the point of no
  return.
- **"Release all" is one run per component**, each with its own preview, point of no return
  and retry.
- **Run records stay local** in `.git/hermes/`: run logs, passed-step records, and a lock so
  only one run per repository happens at a time. They aren't shared between machines; a run
  elsewhere repeats the steps, which is safe because every step can run again.
- **`hermes ui` is local-only:** a stdlib `http.server` on 127.0.0.1 with a random token and an
  `Origin` check, one static page with no build step, and live output over server-sent events.
  It uses the same JSON API as `hermes run --json`. A shared instance may come later and
  needs its own ADR (authentication, roles, credentials).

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

## History
- 2026-12-07: proposed.

# Architecture decision records

| # | Decision | Status |
|---|----------|--------|
| [0001](0001-stdlib-unittest.md) | Tests use stdlib `unittest`, no third-party dependencies | accepted |
| [0002](0002-current-version-highest-reachable.md) | Current version = highest semver among annotated tags reachable from HEAD | accepted |
| [0003](0003-dirty-tree-tracked-only.md) | `release` refuses on uncommitted tracked changes; untracked files don't count | accepted |
| [0004](0004-changelog-layout.md) | Changelog layout: heading, section order, newest first, breaking listed once | accepted |
| [0005](0005-release-nothing-to-release.md) | `release` with nothing to release reports it and exits 0 | accepted |
| [0006](0006-bump-after-prerelease.md) | A bump after a prerelease finalises it when it fits inside the prerelease's target | accepted |
| [0007](0007-release-check-order.md) | `release` reports already released / nothing to release before checking the tree | accepted |
| [0008](0008-changelog-after-prerelease.md) | The changelog of a release lists every change since the last final release | accepted |
| [0009](0009-release-ui-and-pipeline.md) | Releases run through a pipeline of fixed stages that any repository can extend, started from a local UI or the CLI | accepted; proposal 1 accepted; UI page rule partly superseded by 0011 |
| [0010](0010-pipeline-config-toml-python-311.md) | The pipeline config is TOML, read with `tomllib`, so hermes needs Python 3.11+ | accepted |
| [0011](0011-ui-react-shadcn.md) | The `hermes ui` page is a Vite + React + TypeScript app using shadcn/ui's default theme, built into `hermes/ui/static/` | accepted |

Open questions (decide when the code reaches them, not before):
- Who can open the staging instance of `hermes ui` beyond holding its token (ADR 0009). Where
  it runs is decided: Render (2026-12-07, proposal 0001). GitHub sign-in for a shared instance
  is proposed, not decided.
- After a `prepare` step commits and moves HEAD, how the plan is checked again so the release
  commit doesn't change the version: answered by ADR 0009 proposal 1 (the `tag` step refuses)

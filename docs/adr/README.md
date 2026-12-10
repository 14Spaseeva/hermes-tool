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
| [0010](0010-component-dependencies-lib-toml.md) | Components declare exact dependency releases in `lib.toml`; `release` asks before releasing an unreleased one | accepted |

Open questions (decide when the code reaches them, not before):
- none right now

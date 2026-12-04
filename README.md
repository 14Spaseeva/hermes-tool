# hermes

`hermes` releases the components of a git monorepo. Each directory under `components/` has
its own version. From the git history since a component's last release tag, `hermes` works
out the next [semantic version](https://semver.org) and a Markdown changelog, and creates the
release tag `<component>/vX.Y.Z`. Commit messages follow
[Conventional Commits](https://www.conventionalcommits.org).

At runtime it needs only Python 3.10+ and git. `pip install .` downloads `setuptools` to build
the package, so the first install needs network access.

## Install

```bash
git clone <this repository> hermes-tool
python3 -m pip install ./hermes-tool      # or: pipx install ./hermes-tool
hermes --help
```

Run it without installing (Python only):

```bash
PYTHONPATH=/path/to/hermes-tool python3 -m hermes --help
```

Prefer the installed `hermes` command. `python -m hermes` imports from the current directory
first, so inside a repository that has its own `hermes/` folder it would run the wrong code.

## Use

Run it anywhere inside the repository you want to release:

```console
$ hermes next-version core
warning: ignoring non-conventional commit ac1e42b: Update stuff
2.0.0

$ hermes changelog core
## core 2.0.0

### Breaking changes
- drop legacy config loader (60d871e)

### Fixes
- normalize path separators (60cf586)
- retry on HTTP 503 (64d8d3b)

$ hermes release core              # dry run
would create tag core/v2.0.0 at 53e9dc3 (dry run; use --apply)

$ hermes release core --apply
created tag core/v2.0.0 at 53e9dc3

$ hermes release core --apply      # safe to repeat
already released core/v2.0.0 at HEAD (53e9dc3)

$ git push origin core/v2.0.0      # hermes never pushes
```

Results go to **stdout**. Warnings and errors go to **stderr**, so
`v=$(hermes next-version core)` is safe in scripts.

| Command | Prints | Notes |
|---|---|---|
| `next-version <c>` | `X.Y.Z` or `none` | |
| `changelog <c>` | Markdown, with *Breaking changes* / *Features* / *Fixes* | Nothing to release: empty stdout, a note on stderr |
| `release <c> [--apply]` | what it did or would do | Dry run unless `--apply`. Refuses on uncommitted tracked changes |

| Exit code | Meaning |
|---|---|
| 0 | success, including `none`, "nothing to release" and "already released" |
| 1 | refused or failed: dirty tree, shallow clone, version tag already exists elsewhere, no committer identity, git error |
| 2 | usage error: unknown component, not a git repository, no commits, bad arguments |

### Rules

- **Components** are the directories under `components/` in HEAD's tree.
- **A commit belongs to a component** when it changes a file in that component's directory.
  The commit's scope doesn't matter, and one commit can belong to several components.
- **The current version** is the highest semver among the component's *annotated* tags that
  are reachable from HEAD, or `0.0.0` if there are none. Lightweight tags, tags on other
  branches and tags that aren't strict semver are ignored.
- **The next version:**
  - a breaking change (`type!:` or a `BREAKING CHANGE:` / `BREAKING-CHANGE:` footer) raises
    the major version
  - `feat` raises the minor version, and `fix` the patch version
  - other types don't need a release on their own
  - the biggest bump wins
  - after a prerelease, a fix finalises it (`2.0.0-rc.10` → `2.0.0`, [ADR 0006](docs/adr/0006-bump-after-prerelease.md))
- **Non-conventional commits** are skipped, with a warning.
- **The changelog** lists each commit's description and short hash, newest first. A breaking
  commit appears only under *Breaking changes*.
- **`release`** creates an annotated tag on HEAD whose message is the changelog. It refuses to
  create one while tracked files have uncommitted changes
  ([ADR 0007](docs/adr/0007-release-check-order.md) explains why "already released" and "nothing
  to release" are still reported). Untracked files don't count
  ([ADR 0003](docs/adr/0003-dirty-tree-tracked-only.md)). If HEAD already has a release tag
  for the component, it says so and does nothing.
- **CI checkouts** need full history and tags (`fetch-depth: 0` on GitHub Actions). On a
  shallow clone `hermes` refuses instead of guessing.

The decisions the brief left open are recorded in [docs/adr/](docs/adr/).

## Develop and test

```bash
python3 -m unittest discover -s tests -t . -v
```

The tests use only the standard library ([ADR 0001](docs/adr/0001-stdlib-unittest.md)) and
need bash and git. They never use your local `fixture/`. Each test builds a fresh repository
with [make-fixture.sh](make-fixture.sh) in a temporary folder, with your git config shut out.

| Folder | What |
|---|---|
| `tests/acceptance/` | the CLI as a subprocess on the `base`, `hotfix` and `prerelease` fixtures; the expected outputs live here |
| `tests/git/` | git edge cases, one or more per pitfall in [AGENTS.md](AGENTS.md): lightweight, nested and unreachable tags, merges, subdirectories, detached HEAD, shallow clones, empty repos |
| `tests/unit/` | the pure core: semver, Conventional Commits, bumps, changelog rendering |

Build a fixture to try things by hand: `./make-fixture.sh fixture [base|hotfix|prerelease]`.

### Layout

```
hermes/cli.py        arguments, output, exit codes
hermes/app.py        use cases: plan, release
hermes/core/         pure logic, no I/O: semver, commits, versioning, changelog
hermes/git.py        the only module that runs git
```

### CI

[.github/workflows/ci.yml](.github/workflows/ci.yml) runs the tests on Linux, macOS and
Windows (Python 3.14), plus Linux with Python 3.10. A green build uploads the wheel as an artifact
named after the build number (`hermes-build-<n>`). Pushing a `vX.Y.Z` tag that matches `pyproject.toml` publishes a GitHub
Release.

## Status and next steps

Done: the three commands and the rules above, with tests, including the hotfix and prerelease
scenarios. CI passes on GitHub Actions on Linux, macOS and Windows (Python 3.14) and on Linux
with Python 3.10, and the package job builds and smoke-tests the wheel.

Not done yet:
- **The Release publishing step hasn't run.** It only runs on a `vX.Y.Z` tag, and none has
  been pushed yet.
- **No linter** in CI.
- **No `--push`.** `release` creates the tag locally.
- **No way to create prereleases** (for example `release --pre rc`). `hermes` reads them but
  never writes them.
- **No machine-readable output** (`--json`) for pipelines.
- **No command that loops over every component** (for example `hermes status`).

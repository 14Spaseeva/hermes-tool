# hermes

`hermes` releases the components of a git monorepo, each with its own version. It reads the
git history since a component's last release tag and does three things:

- works out the next [semantic version](https://semver.org) from
  [Conventional Commit](https://www.conventionalcommits.org) messages
- writes a Markdown changelog for that version
- creates the annotated release tag `<component>/vX.Y.Z`

It replaces working out versions and changelogs by hand. At runtime it needs only Python 3.11+
and git, with no other dependencies.

## Install

Each `hermes` release is published as a wheel on
[GitHub Releases](https://github.com/14Spaseeva/hermes-tool/releases). That's this project's
package registry: GitHub Packages has no Python registry.

**A specific release** (the current one is `v0.1.1`):

```bash
python3 -m pip install https://github.com/14Spaseeva/hermes-tool/releases/download/v0.1.1/hermes_release-0.1.1-py3-none-any.whl
hermes --version          # hermes 0.1.1
```

**The latest release.** Its wheel's filename carries the version, so look it up through
`releases/latest`:

```bash
# with the GitHub CLI
gh release download --repo 14Spaseeva/hermes-tool --pattern '*.whl' --dir hermes-dist
python3 -m pip install hermes-dist/hermes_release-*.whl

# or with curl only
url=$(curl -fsSL https://api.github.com/repos/14Spaseeva/hermes-tool/releases/latest \
  | python3 -c 'import json,sys; print(next(a["browser_download_url"] for a in json.load(sys.stdin)["assets"] if a["name"].endswith(".whl")))')
python3 -m pip install "$url"
```

`pipx install <url or file>` works the same way and keeps `hermes` in its own environment.
Installing a release wheel needs no build step and no other downloads.

**From source** (for development):

```bash
git clone https://github.com/14Spaseeva/hermes-tool.git
python3 -m pip install ./hermes-tool                       # installs the `hermes` command
PYTHONPATH=$PWD/hermes-tool python3 -m hermes --help       # or run it without installing
```

Installing from source downloads `setuptools` to build the package. Prefer the installed
`hermes` command: `python -m hermes` imports from the current directory first, so inside a
repository with its own `hermes/` folder it would run the wrong code.

## Quick start

With `hermes` installed, try it on the example repository the project uses for its tests,
built by `make-fixture.sh`. The fixture is deterministic, so you'll see exactly the hashes
shown here.

```bash
curl -fsSLO https://raw.githubusercontent.com/14Spaseeva/hermes-tool/v0.1.1/make-fixture.sh
bash make-fixture.sh demo        # a monorepo with components core, cli, web, agent
cd demo
```

**Ask what each component's next version is:**

```console
$ hermes next-version core
warning: ignoring non-conventional commit ac1e42b: Update stuff
2.0.0
$ hermes next-version cli
3.0.0
$ hermes next-version web
none
$ hermes next-version agent
0.1.0
```

- `core` gets a major bump: one commit has a `BREAKING CHANGE:` footer.
- The warning on stderr names a commit that isn't a Conventional Commit, so it was skipped.
- `web` has only `docs` and `chore` commits since its last release, so it needs no release.
- `agent` has never been released, so it starts from `0.0.0`.

**Read the changelog:**

```console
$ hermes changelog cli
## cli 3.0.0

### Breaking changes
- rename --out to --output (33b29f0)

### Features
- add --dry-run flag (36a73fa)

### Fixes
- normalize path separators (60cf586)
```

The scope doesn't decide which component a commit belongs to; the files it changes do.
`add --dry-run flag` is written as `feat(core): …`, but it only changes files in `cli`, so it's
listed here.

**Release:**

```console
$ hermes release core
warning: ignoring non-conventional commit ac1e42b: Update stuff
would create tag core/v2.0.0 at 53e9dc3 (dry run; use --apply)

$ hermes release core --apply
warning: ignoring non-conventional commit ac1e42b: Update stuff
created tag core/v2.0.0 at 53e9dc3

$ hermes release core --apply
already released core/v2.0.0 at HEAD (53e9dc3)

$ git tag -n20 core/v2.0.0
core/v2.0.0     Release core/v2.0.0

    ## core 2.0.0

    ### Breaking changes
    - drop legacy config loader (60d871e)

    ### Fixes
    - normalize path separators (60cf586)
    - retry on HTTP 503 (64d8d3b)

$ git push origin core/v2.0.0       # hermes never pushes; that's up to you
```

`release` is a dry run unless you pass `--apply`, and running it again is safe. The tag message
is the changelog.

## Releasing a component, step by step

From anywhere inside the repository, on the commit you want to release:

1. `hermes next-version <component>` shows what the version will be, or `none`.
2. `hermes changelog <component>` lets you check the notes.
3. `hermes release <component>` is a dry run that shows the tag it would create.
4. `hermes release <component> --apply` creates the tag.
5. `git push origin <component>/vX.Y.Z` publishes it.

`release` won't create a tag while tracked files have uncommitted changes. It lists them:

```console
$ hermes release cli
error: uncommitted changes in tracked files; commit or stash them first:
  README.md
```

Untracked files, such as `.DS_Store`, don't count.

### Maintenance branches

`hermes` only looks at tags reachable from the commit you're on. Check out a maintenance
branch and you get versions for that line. In the `hotfix` fixture, `core/v2.0.0` exists on
`main`, but HEAD is on `release/core-1.x`:

```console
$ git branch --show-current
release/core-1.x
$ hermes next-version core
1.4.1
$ hermes changelog core
## core 1.4.1

### Fixes
- patch CVE in YAML parser (5687c1a)
$ hermes release core --apply
created tag core/v1.4.1 at 5687c1a
```

### Prereleases

`hermes` reads prerelease tags and compares them by semver rules, so `rc.10` beats `rc.9`. The
next fix finalises the prerelease (`prerelease` fixture):

```console
$ git tag -l 'core/v2.0.0-rc.*' --sort=-version:refname | head -2
core/v2.0.0-rc.10
core/v2.0.0-rc.9
$ hermes next-version core
2.0.0
$ hermes changelog core
## core 2.0.0

### Fixes
- final polish before 2.0.0 (8b036c1)
```

`hermes` never creates prerelease tags itself.

### Dependencies between components

A component can require an exact release of another component in `components/<c>/lib.toml`
([ADR 0010](docs/adr/0010-component-dependencies-lib-toml.md)). The file is read from HEAD's commit, not from disk, so commit it:

```toml
# components/cli/lib.toml
[dependencies]
core = "2.0.0"
```

The version must be exact and complete: ranges (`^2.0.0`) and short forms (`2.0`) are rejected.

`release cli` then checks that an annotated `core/v2.0.0` tag is reachable from HEAD. If it isn't:

- the dry run still succeeds, and warns on stderr: `warning: dependency core/v2.0.0 is not
  released; --apply will ask to release it first`
- `release cli --apply` asks on a terminal: `core/v2.0.0 is not released. Release it first? [y/N]`.
  Answer `y` and it tags `core/v2.0.0`, then `cli/v3.0.0`. Answer anything else, or run it without
  a terminal, and it stops with `not ready for release` (exit 1) and tags nothing
- `--yes` approves ahead of time, for CI: `hermes release cli --apply --yes`

Dependencies of dependencies are followed too. `--apply` checks everything before it asks
anything, asks once per dependency, and tags nothing until every answer is `y`. It refuses
(exit 1) even with `--yes` when releasing a dependency now would not give the required
version (core's next version isn't 2.0.0), or when a `core/v2.0.0` tag already exists but
doesn't count as released (it's lightweight, or not reachable from HEAD). Both the dry run and `--apply` fail (exit 1)
when the manifests form a cycle, or when a `lib.toml` is malformed or names an unknown
component. The `cli` tag message records
`Requires: core/v2.0.0`. `next-version` and `changelog` ignore dependencies.

## Commands

| Command | stdout | Notes |
|---|---|---|
| `hermes next-version <c>` | `X.Y.Z` or `none` | |
| `hermes changelog <c>` | Markdown: *Breaking changes* / *Features* / *Fixes*, empty sections left out | With nothing to release, stdout is empty and `no release needed for <c>` goes to stderr |
| `hermes release <c>` | `would create tag …` | Dry run: changes nothing |
| `hermes release <c> --apply` | `created tag …` | Creates the annotated tag on HEAD |
| `hermes release <c> --apply --yes` | `created tag …` per tag | Also releases unreleased dependencies first, without asking |

`release` can also print `already released <tag> at HEAD (…)` or `nothing to release for <c>`.
Both mean there's nothing to do, and both exit 0.

### Scripts and CI

Results go to **stdout**. Warnings and errors go to **stderr**, so this is safe:

```bash
version=$(hermes next-version core)
```

| Exit code | Meaning |
|---|---|
| 0 | success, including `none`, "nothing to release" and "already released" |
| 1 | refused or failed: uncommitted changes, shallow clone, the version tag already exists on another commit, no git committer identity, an unreleased dependency not approved, a dependency that can't be released at the required version, a dependency cycle, a bad `lib.toml`, a git error |
| 2 | usage error: unknown component, not a git repository, a repository with no commits, bad arguments |

To release every component that needs it, run a loop like this. It's safe to rerun, because
components with nothing to release, or already tagged on this commit, exit 0
([ADR 0007](docs/adr/0007-release-check-order.md)):

```bash
for c in $(git ls-tree -d --name-only HEAD components/ | sed 's|components/||'); do
  hermes release "$c" --apply
done
```

In CI, check out the **full history and tags**. On GitHub Actions that's
`actions/checkout` with `fetch-depth: 0`. A shallow clone would look like "never released",
so `hermes` refuses to run on one rather than print a wrong version.

Other errors, as they appear:

```console
$ hermes next-version nope
error: unknown component 'nope' (known: agent, cli, core, web)
$ hermes next-version agent        # on the hotfix branch, agent doesn't exist yet
error: unknown component 'agent' (known: cli, core, web)
```

## How versions are worked out

- **Components** are the directories under `components/` in the commit you're on (HEAD's tree,
  not the disk).
- **A commit belongs to a component** when it changes a file inside that component's
  directory. The commit's scope doesn't matter, and one commit can belong to several
  components.
- **The current version** is the highest semver among the component's *annotated* tags that
  are reachable from HEAD, or `0.0.0` if there are none. Lightweight tags, tags on other
  branches and names that aren't strict semver are ignored.
- **The next version:**
  - a breaking change (`type!:`, or a `BREAKING CHANGE:` / `BREAKING-CHANGE:` footer) raises
    the major version
  - `feat` raises the minor version, and `fix` the patch version
  - other types (`docs`, `chore`, `refactor`, …) don't need a release on their own
  - the biggest bump wins, and the same rules apply below 1.0.0
  - a prerelease is finalised by the next change that fits inside it
    ([ADR 0006](docs/adr/0006-bump-after-prerelease.md))
- **Non-conventional commits** are skipped, with a warning on stderr.
- **The changelog** lists each commit's description and short hash, newest first. A breaking
  commit appears only under *Breaking changes* ([ADR 0004](docs/adr/0004-changelog-layout.md)).

Every decision the brief left open is recorded in [docs/adr/](docs/adr/).

## Develop and test

```bash
python3 -m unittest discover -s tests -t . -v
```

```
Ran 115 tests in 14.6s

OK
```

The tests use only the standard library ([ADR 0001](docs/adr/0001-stdlib-unittest.md)) and need
bash and git. They never touch a local `fixture/`. Each test builds a fresh repository with
[make-fixture.sh](make-fixture.sh) in a temporary folder, with your own git config shut out.

| Folder | Tests | What |
|---|---|---|
| `tests/acceptance/` | 59 | the CLI as a subprocess on the `base`, `hotfix` and `prerelease` fixtures (the expected outputs live here), plus the tool's own version, release-tag check and README download link |
| `tests/git/` | 25 | git edge cases, at least one per pitfall in [AGENTS.md](AGENTS.md): lightweight, nested and unreachable tags, merges, subdirectories, detached HEAD, shallow clones, empty repos |
| `tests/unit/` | 31 | the pure core: semver, Conventional Commits, bumps, changelog rendering |

To try things by hand, build a fixture: `./make-fixture.sh fixture [base|hotfix|prerelease]`.

```
hermes/cli.py        arguments, output, exit codes
hermes/app.py        use cases: plan, release
hermes/core/         pure logic, no I/O: semver, commits, versioning, changelog
hermes/git.py        the only module that runs git
```

### CI

[.github/workflows/ci.yml](.github/workflows/ci.yml) runs the tests on Linux, macOS and Windows
(Python 3.14), and on Linux with Python 3.11. All jobs pass. A green build also builds the wheel,
smoke-tests the installed `hermes` command, and uploads the wheel as an artifact named after the
build number (`hermes-build-<n>`).

### Releasing hermes itself

1. Bump `__version__` in [hermes/__init__.py](hermes/__init__.py). That's the only place;
   `pyproject.toml` reads it from there.
2. Update the pinned download link under [Install](#install). A test fails until you do.
3. Commit, then push an annotated tag: `git tag -a vX.Y.Z -m "hermes vX.Y.Z" && git push origin vX.Y.Z`.

CI runs the tests and builds the wheel. Then
[scripts/check-release-tag.sh](scripts/check-release-tag.sh) checks that the tag is exactly
`v<__version__>`, and CI publishes the GitHub Release with the wheel attached.

## Status and next steps

Done: the three commands and every rule above, tested on all three fixture scenarios and
green in CI on Linux, macOS and Windows. Released as `v0.1.1` on GitHub Releases.

Not done yet:
- **No linter** in CI.
- **No `--push`:** `release` only creates the tag locally.
- **No way to create prereleases** (for example `release --pre rc`). `hermes` reads them but
  never writes them.
- **No machine-readable output** (`--json`) for pipelines.
- **No command listing all components and their next versions** (for example
  `hermes status`). The loop above covers releasing them all.
## Open work

[#2 - Track ADR 0009: Release UI and pipeline](https://github.com/14Spaseeva/hermes-tool/issues/2)  
[#3 - Add rollback strategy for completed releases](https://github.com/14Spaseeva/hermes-tool/issues/3)  
[#4 - Add a Python linter to CI](https://github.com/14Spaseeva/hermes-tool/issues/4)  
[#5 - Create prereleases from the CLI](https://github.com/14Spaseeva/hermes-tool/issues/5)  
[#6 - Add a direct push option for releases](https://github.com/14Spaseeva/hermes-tool/issues/6)  
[#7 - Reconcile README and AI usage with current project status](https://github.com/14Spaseeva/hermes-tool/issues/7)  
[#10 - Track ADR 0010: Component dependencies in lib.toml](https://github.com/14Spaseeva/hermes-tool/issues/10)

## License

[Apache License 2.0](LICENSE).

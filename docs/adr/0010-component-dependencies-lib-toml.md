# 0010. Components declare exact dependency releases in `lib.toml`; `release` asks before releasing an unreleased one

Status: accepted
Date: 2026-12-10

## Context
A requirement was added in the live session (AGENTS.md, "Component Dependencies"): `cli`
depends on `core`. A component must state which version of a dependency it needs, for example
`cli/v3.0.0` needs `core/v2.0.0`. `release` must check that the dependency is released. If it
isn't, the user has to approve releasing it, and if they don't, the release stops with a
warning. ASSIGNMENT.md says nothing about dependencies. The requirement adds to it and doesn't
contradict it, so tags stay `<component>/vX.Y.Z` (spec rule 2).

The base fixture shows the case already: `cli`'s next version is 3.0.0, `core`'s is 2.0.0,
and `core/v2.0.0` doesn't exist yet. The requirement leaves open where the version goes, what
"released" means, how approval is given and what it does, and how a dry run behaves.

## Decision
a. **Manifest.** `components/<c>/lib.toml` has a `[dependencies]` table of
   `name = "X.Y.Z"`. Each value is one exact, strict semver version, not a range. It is read
   from **HEAD's tree** (`git ls-tree` + `git cat-file`), never from disk (pitfall 7). If there
   is no file, the component has no dependencies.
b. **Parser.** Stdlib `tomllib`, so `requires-python` becomes `>=3.11`, and CI's oldest-Python
   job moves from 3.10 to 3.11. No third-party dependency.
c. **Released** means an **annotated `<dep>/v<version>` tag reachable from HEAD**: the same tag
   source as the current version (ADR 0002, pitfalls 1–3). A prerelease of that version
   doesn't count.
d. **Approval.** `release <c> --apply` asks on stderr, when stdin is a terminal:
   `<dep>/vX.Y.Z is not released. Release it first? [y/N]`. `y`/`yes` releases the dependency
   first, with all of its normal checks, and then `<c>`. Any other answer, or no terminal without
   `--yes`, stops with `error: <c> is not ready for release: dependency <dep>/vX.Y.Z is not
   released` and a hint about `--yes`, exit 1, and no tags. `--yes` approves ahead of time, for CI.
e. **Approving only helps if it can work.** If the dependency's next version isn't the
   required version (or is `none`), `--apply` refuses with exit 1, even with `--yes`:
   `<c> needs <dep>/vX.Y.Z but <dep>'s next version is A.B.C`. The same goes when a tag with
   the required name already exists but doesn't count as released (lightweight, or not
   reachable from HEAD): `--apply` refuses with "tag … already exists on …" before asking.
f. **Dry run** never prompts, and an unreleased or mismatched dependency doesn't make it fail. It
   prints the usual `would create tag …` on stdout, plus a `warning:` on stderr for each
   unreleased dependency, including those of unreleased dependencies: either `--apply will ask
   to release it first` or `--apply will refuse` (rule e). Exit 0. A broken setup (rule h) is
   an error in the dry run too.
g. **Check order** extends ADR 0007: … tag exists elsewhere → committer identity →
   **dependencies** (manifest, cycles, mismatch, approval) → dry run / create. Every unreleased
   dependency in the whole graph is collected first. Then every refusal comes, then every
   question, each dependency asked about once, and only then the first tag: dependencies
   first, each after the ones it needs. Answering "n" to any question leaves no tags.
h. Dependencies are resolved **recursively**. A **cycle** (including a component that depends on
   itself), an **unknown dependency component** or a **malformed `lib.toml`** is an error,
   exit 1, with the manifest path or the cycle in the message. The cycle check reads the
   manifest of every component reachable through `[dependencies]`, released or not, so a
   broken `lib.toml` anywhere in that graph blocks the release.
i. Only `release` changes. `next-version` and `changelog` ignore dependencies. The tag message
   of a component with dependencies gets a `Requires: <dep>/vX.Y.Z` line per dependency.

## Considered
- **Encode the dependency in the tag name** (`cli/v3.0.0+core/v2.0.0`): this breaks the
  `<component>/vX.Y.Z` rule and the strict tag parsing (pitfall 3), and the requirement can't
  be seen before the release.
- **Keep Python 3.10 and hand-parse `lib.toml`**: more code and a fragile parser, to save one
  minor Python version.
- **"Released" = tag reachable and nothing unreleased in the dependency**, or **"current
  version ≥ required"**: the first refuses for unrelated new commits in `core`, and the second
  isn't what "requires core/v2.0.0" says. An exact tag is the simplest rule to check and explain.
- **Approval only lets `<c>` be released anyway**, without tagging the dependency: then
  `cli/v3.0.0` records a requirement that doesn't exist.
- **A flag only, with no prompt** (`--allow-unreleased-deps`): scriptable, but the requirement
  asks for manual approval by the user. `--yes` keeps the scriptable path.
- **Dry run without a warning**: rejected by the human. A dry run should show that `--apply`
  will ask, or will refuse.

## Consequences
- Python 3.10 users can't install new versions. CI checks 3.11 as the oldest version.
- Several unreleased dependencies are tagged one after another, after every question has been
  answered. If tagging a later one still fails (for example git fails, or the user presses
  Ctrl-C while tags are being created), the earlier dependency tags stay, and the component
  itself is not tagged. Rerunning is safe. Ctrl-C at the prompt itself counts as "n".
- Only exact versions: bumping a dependency means editing `lib.toml` and committing it.
- Tests: `tests/unit/test_dependencies.py`, `tests/git/test_history.py` (`FilesAtHead`),
  `tests/acceptance/test_dependencies.py` (including the interactive prompt, in-process with
  a fake terminal).

## History
- 2026-12-10: proposed.
- 2026-12-10: accepted.

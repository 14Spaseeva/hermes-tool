#!/usr/bin/env bash
# make-fixture.sh — build the deterministic git repository used by the
# release-engineer assessment.
#
# Usage:
#   ./make-fixture.sh <target-dir> [base|hotfix|prerelease]
#
# Scenarios:
#   base        Monorepo with four components, release tags and unreleased
#               work. This is the repository the candidate gets for Part 1.
#   hotfix      base + core/v2.0.0 tagged on main + a release/core-1.x branch
#               with a hotfix commit. HEAD is left on release/core-1.x.
#   prerelease  base + core/v2.0.0-rc.1 .. rc.10 on main + one untagged fix.
#
# The script needs only bash and git. It ignores your git config (identity,
# hooks, signing), so every run produces the same commits and tags.

set -euo pipefail

target="${1:-}"
scenario="${2:-base}"

if [[ -z "$target" ]]; then
  echo "usage: $0 <target-dir> [base|hotfix|prerelease]" >&2
  exit 2
fi
case "$scenario" in
  base|hotfix|prerelease) ;;
  *) echo "unknown scenario: $scenario (use base, hotfix or prerelease)" >&2; exit 2 ;;
esac
if [[ -e "$target" && -n "$(ls -A "$target" 2>/dev/null)" ]]; then
  echo "refusing to write into non-empty directory: $target" >&2
  exit 1
fi

mkdir -p "$target"
cd "$target"

# Fixed identity and clock, isolated from the caller's git config.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export GIT_AUTHOR_NAME="Fixture Bot" GIT_AUTHOR_EMAIL="fixture@example.com"
export GIT_COMMITTER_NAME="Fixture Bot" GIT_COMMITTER_EMAIL="fixture@example.com"
clock=1767225600 # 2026-01-01T00:00:00Z

g() { git -c core.hooksPath=/dev/null -c commit.gpgsign=false -c tag.gpgsign=false "$@"; }

tick() {
  clock=$((clock + 86400))
  export GIT_AUTHOR_DATE="@$clock +0000" GIT_COMMITTER_DATE="@$clock +0000"
}

# touch_file <path> <line>: append a line so every commit changes that path.
touch_file() {
  mkdir -p "$(dirname "$1")"
  echo "$2" >> "$1"
}

# commit <message> <path>...: change each path, then commit.
commit() {
  local msg="$1"; shift
  tick
  local p
  for p in "$@"; do touch_file "$p" "$msg"; done
  g add -A
  g commit -q -m "$msg"
}

tag() {
  g tag -a "$1" -m "Release $1"
}

g init -q -b main

# --- Released history -------------------------------------------------------
commit "chore: initial monorepo layout" \
  README.md components/core/src/main.txt components/cli/src/main.txt components/web/src/main.txt
tag core/v1.0.0; tag cli/v2.0.0; tag web/v1.0.0

commit "feat(core): add retry policy"            components/core/src/retry.txt
tag core/v1.1.0
commit "fix(cli): handle empty config file"      components/cli/src/config.txt
tag cli/v2.0.1
commit "feat(core): expose metrics endpoint"     components/core/src/metrics.txt
tag core/v1.2.0
commit "fix(core): close file handles on error"  components/core/src/io.txt
tag core/v1.2.1
commit "feat(web): add status page"              components/web/src/status.txt
tag web/v1.1.0
commit "feat(core): configurable timeouts"       components/core/src/timeouts.txt
tag core/v1.3.0
commit "feat(core): pluggable storage backends"  components/core/src/storage.txt
tag core/v1.4.0
base_release_point="$(g rev-parse HEAD)"

# --- Unreleased work on main ------------------------------------------------
commit "fix(core): retry on HTTP 503"            components/core/src/retry.txt
commit "Update stuff"                            components/core/src/misc.txt
# Scope says core, but the change only touches cli: path decides, not scope.
commit "feat(core): add --dry-run flag"          components/cli/src/flags.txt
commit "feat(cli)!: rename --out to --output"    components/cli/src/flags.txt
commit "docs(web): update README"                components/web/README.md
commit "chore(web): bump lint config"            components/web/.lintrc
commit "fix: normalize path separators"          components/core/src/paths.txt components/cli/src/paths.txt
# Breaking change signalled only in the footer, not with "!".
tick
touch_file components/core/src/config.txt "drop legacy loader"
g add -A
g commit -q -m "refactor(core): drop legacy config loader" \
  -m "The INI loader has been deprecated since 1.2." \
  -m "BREAKING CHANGE: legacy INI configuration files are no longer read."
commit "feat(agent): initial agent skeleton"     components/agent/src/main.txt

# --- Scenario extras --------------------------------------------------------
case "$scenario" in
  hotfix)
    tag core/v2.0.0
    tick
    g switch -q -c release/core-1.x "$base_release_point"
    commit "fix(core): patch CVE in YAML parser" components/core/src/yaml.txt
    ;;
  prerelease)
    tag core/v2.0.0-rc.1
    for i in 2 3 4 5 6 7 8 9 10; do
      commit "fix(core): stabilisation round $i" components/core/src/stabilise.txt
      tag "core/v2.0.0-rc.$i"
    done
    commit "fix(core): final polish before 2.0.0" components/core/src/stabilise.txt
    ;;
esac

echo "Fixture '$scenario' created in $(pwd) (HEAD on $(g branch --show-current))."

#!/usr/bin/env bash
# Staging (ADR 0009, S9b): `hermes ui` in a container, on one of two repositories.
#
# - By default, a throwaway fixture: the whole pipeline runs for real, `publish` included, but
#   nothing leaves the container: `origin` is a bare repository next to it. The disk is thrown
#   away on every deploy, so each start gets a fresh fixture.
# - With HERMES_REPO, a clone of that repository (over SSH with HERMES_SSH_KEY). Its own
#   `.hermes/pipeline.toml` decides what a release does; a step that pushes pushes for real.
#
#   PORT                    port to listen on (Render sets it; default 8080)
#   HERMES_UI_TOKEN         the token (at least 20 characters); unset, a random one is printed
#   HERMES_READ_ONLY        1 = previews only
#   HERMES_SCENARIO         fixture scenario: base (default), hotfix or prerelease
#   HERMES_REPO             a repository to clone instead, e.g. git@github.com:org/repo.git
#   HERMES_REPO_BRANCH      the branch to check out (default: the remote's default branch)
#   HERMES_SSH_KEY          the private key for HERMES_REPO (a deploy key; `\n` is read as a newline)
#   HERMES_SSH_KNOWN_HOSTS  known_hosts lines for its host; for github.com they're fetched from
#                           https://api.github.com/meta when unset
#   HERMES_GIT_NAME, HERMES_GIT_EMAIL  who commits and tags (default: hermes staging)
#   GH_TOKEN                for a `hermes/github-release` step: gh (in the image) logs in with it
set -euo pipefail

here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
work="${HERMES_STAGING_DIR:-/tmp/hermes-staging}"
rm -rf "$work"
mkdir -p "$work"

ssh_setup() {
  local dir="$HOME/.ssh" key known host
  mkdir -p "$dir"
  chmod 700 "$dir"
  key="$dir/hermes_key"
  known="$dir/hermes_known_hosts"
  # %b: some hosts keep a multi-line secret as one line with literal \n.
  (umask 077 && printf '%b\n' "$HERMES_SSH_KEY" | sed '/^$/d' > "$key")
  unset HERMES_SSH_KEY  # steps can still push (GIT_SSH_COMMAND), but can't print the key
  : > "$known"
  # The host of git@host:path or ssh://[user@]host[:port]/path; none for a local path.
  host="$(printf '%s' "$HERMES_REPO" | sed -nE 's#^ssh://([^@/]*@)?([^:/]+).*#\2#p; s#^[^/:@]+@([^:/]+):.*#\1#p')"
  if [ -n "${HERMES_SSH_KNOWN_HOSTS:-}" ]; then
    printf '%b\n' "$HERMES_SSH_KNOWN_HOSTS" > "$known"
  elif [ "$host" = "github.com" ]; then
    # From GitHub's API over verified HTTPS, not ssh-keyscan, which trusts whoever answers.
    python3 -c 'import json, urllib.request
keys = json.load(urllib.request.urlopen("https://api.github.com/meta", timeout=30))["ssh_keys"]
print("\n".join("github.com " + k for k in keys))' > "$known"
  elif [ -n "$host" ]; then
    echo "staging: set HERMES_SSH_KNOWN_HOSTS for $host (hermes won't trust an unknown host key)" >&2
    exit 1
  fi
  export GIT_SSH_COMMAND="ssh -i $key -o IdentitiesOnly=yes -o UserKnownHostsFile=$known -o StrictHostKeyChecking=yes"
}

if [ -n "${HERMES_REPO:-}" ]; then
  if [ -n "${HERMES_SSH_KEY:-}" ]; then
    ssh_setup
  fi
  branch=()
  [ -n "${HERMES_REPO_BRANCH:-}" ] && branch=(--branch "$HERMES_REPO_BRANCH")
  # Full history and tags: a shallow clone would give wrong versions (and hermes refuses it).
  if ! git clone -q "${branch[@]+"${branch[@]}"}" "$HERMES_REPO" "$work/repo"; then
    echo "staging: can't clone $HERMES_REPO" >&2
    exit 1
  fi
  git -C "$work/repo" config user.name "${HERMES_GIT_NAME:-hermes staging}"
  git -C "$work/repo" config user.email "${HERMES_GIT_EMAIL:-staging@hermes.invalid}"
else
  # Next to this script in the image; one folder up in a checkout.
  fixture="$here/make-fixture.sh"
  [ -f "$fixture" ] || fixture="$here/../make-fixture.sh"
  bash "$fixture" "$work/repo" "${HERMES_SCENARIO:-base}" >/dev/null
  git -C "$work/repo" config user.name "hermes staging"
  git -C "$work/repo" config user.email "staging@hermes.invalid"
  # The whole pipeline: a publish step that pushes the tag to `origin` (the bare repository
  # below), and a notify step. The commit touches no component, so no version changes.
  mkdir -p "$work/repo/.hermes"
  cat > "$work/repo/.hermes/pipeline.toml" <<'TOML'
schema = 1

[[step]]
name = "push-tag"
stage = "publish"
irreversible = true
run = "git push origin {tag}"
preview = "echo 'would push {tag} to origin'"

[[step]]
name = "announce"
stage = "notify"
run = "echo 'released {tag}'"
TOML
  git -C "$work/repo" add .hermes/pipeline.toml
  git -C "$work/repo" commit -q -m "chore: staging release pipeline"
  git init -q --bare "$work/origin.git"
  git -C "$work/repo" remote add origin "$work/origin.git"
  git -C "$work/repo" push -q origin --all
  git -C "$work/repo" push -q origin --tags
fi

args=(ui --host 0.0.0.0 --port "${PORT:-8080}")
if [ "${HERMES_READ_ONLY:-}" = "1" ]; then
  args+=(--read-only)
fi
cd "$work/repo"
exec hermes "${args[@]}"

#!/usr/bin/env bash
# Staging (ADR 0009, S9b): `hermes ui` on a throwaway fixture repository, so the whole pipeline
# runs for real, `publish` included, but nothing leaves the container: `origin` is a bare
# repository next to it. The container's disk is thrown away on every deploy, so each start
# gets a fresh fixture.
#
#   PORT              port to listen on (Render sets it; default 8080)
#   HERMES_UI_TOKEN   the token (at least 20 characters); unset, a random one is printed
#   HERMES_READ_ONLY  1 = previews only
#   HERMES_SCENARIO   fixture scenario: base (default), hotfix or prerelease
set -euo pipefail

here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
work="${HERMES_STAGING_DIR:-/tmp/hermes-staging}"
rm -rf "$work"
mkdir -p "$work"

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

args=(ui --host 0.0.0.0 --port "${PORT:-8080}")
if [ "${HERMES_READ_ONLY:-}" = "1" ]; then
  args+=(--read-only)
fi
cd "$work/repo"
exec hermes "${args[@]}"

#!/usr/bin/env bash
# Print the version of a dev build: the next minor after the last release, plus the build number.
#
# Usage: scripts/dev-version.sh <build-number>      e.g. scripts/dev-version.sh 42 -> 0.2.0-dev.42
#
# CI tags each container image with it. The last release is read from hermes/__init__.py, the
# single source of truth, so after v0.2.0 ships dev builds become 0.3.0-dev.N with no other
# change. The build number is its own numeric prerelease identifier (`dev.N`, not `dev-N`):
# semver compares it as a number, so dev.10 comes after dev.9.

set -euo pipefail

build="${1-}"
repo="$(cd "$(dirname "$0")/.." && pwd)"
version="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$repo/hermes/__init__.py")"

if [[ ! "$build" =~ ^(0|[1-9][0-9]*)$ ]]; then
  echo "build number must be a non-negative integer without leading zeros, got '$build'" >&2
  exit 1
fi
if [[ ! "$version" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+)$ ]]; then
  echo "could not read an X.Y.Z __version__ from hermes/__init__.py" >&2
  exit 1
fi
echo "${BASH_REMATCH[1]}.$((BASH_REMATCH[2] + 1)).0-dev.$build"

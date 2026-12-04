#!/usr/bin/env bash
# Check that a release tag matches the tool's version before CI publishes a GitHub Release.
#
# Usage: scripts/check-release-tag.sh <tag>      e.g. scripts/check-release-tag.sh v0.1.0
#
# The version is read from hermes/__init__.py, the single source of truth (pyproject.toml takes
# it from there). It is read with sed rather than Python, so the script runs the same on every
# CI runner. Exit 0 when the tag is exactly v<version>, 1 otherwise.

set -euo pipefail

tag="${1-}"
repo="$(cd "$(dirname "$0")/.." && pwd)"
version="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$repo/hermes/__init__.py")"

if [[ -z "$version" ]]; then
  echo "could not read __version__ from hermes/__init__.py" >&2
  exit 1
fi
if [[ "$tag" != "v$version" ]]; then
  echo "tag '$tag' does not match the package version $version (expected v$version)" >&2
  exit 1
fi
echo "tag $tag matches the package version $version"

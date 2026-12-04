#!/usr/bin/env bash
# Copy Claude Code session transcripts for this repo into ai-transcripts/ (gitignored).
#
# Claude Code stores transcripts per working directory in ~/.claude/projects/<slug>/,
# where <slug> is the absolute path with every non-alphanumeric character replaced by "-".
# Sessions were started both in this repo and in its parent folder (which also holds
# make-fixture.sh), so both are exported.
#
# Usage: scripts/export-transcripts.sh [extra-dir ...]
#
# Transcripts contain everything said and every file read in a session. Review them by
# hand before sharing; that is why the output folder is gitignored.

set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
out="$repo/ai-transcripts"
projects="${CLAUDE_PROJECTS_DIR:-$HOME/.claude/projects}"

slug() { printf '%s' "$1" | sed 's/[^A-Za-z0-9]/-/g'; }

mkdir -p "$out"
copied=0
for dir in "$repo" "$(dirname "$repo")" "$@"; do
  src="$projects/$(slug "$dir")"
  [[ -d "$src" ]] || continue
  dest="$out/$(slug "$dir")"
  mkdir -p "$dest"
  for f in "$src"/*.jsonl; do
    [[ -e "$f" ]] || continue
    cp "$f" "$dest/"
    copied=$((copied + 1))
  done
done

if [[ "$copied" -eq 0 ]]; then
  echo "no transcripts found under $projects for $repo" >&2
  exit 1
fi
echo "copied $copied transcript(s) to $out"
echo "review them by hand before sharing: they contain everything from each session" >&2

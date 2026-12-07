#!/usr/bin/env bash
# The image runs `hermes <args>`; `staging` instead starts the staging UI (scripts/staging.sh).
set -euo pipefail
if [ "${1:-}" = "staging" ]; then
  exec staging
fi
exec hermes "$@"

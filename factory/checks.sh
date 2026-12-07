#!/usr/bin/env bash
# The repo's checks. Exit 0 only when the branch is fit to review.
#
# The gate runs this script from the main checkout with the job's worktree as
# the working directory. Keep it fast, deterministic and non-interactive: no
# watch modes, no prompts, nothing that rewrites files.
#
# INSTALL.md replaces the line below with this project's real commands, e.g.:
#
#   npm ci --prefer-offline
#   npm run lint
#   npm run typecheck
#   npm test -- --run
#   npm run build
#
# Two helpers for projects that need them (INSTALL.md says when):
#
#   # A fresh worktree has no gitignored env file: link the main checkout's.
#   MAIN="$(cd "$(dirname "$0")/.." && pwd)"
#   if [ ! -e .env ] && [ -f "$MAIN/.env" ] && [ "$PWD" != "$MAIN" ]; then
#     ln -s "$MAIN/.env" .env
#   fi
#
#   # Tests share one local database: jobs take turns. The lock names its
#   # owner, so one left behind by a killed run (the gate stops checks that
#   # run past checks_timeout_seconds) is taken over instead of waited on.
#   LOCK="$MAIN/factory/.test-db.lock"
#   until mkdir "$LOCK" 2>/dev/null; do
#     owner="$(cat "$LOCK/pid" 2>/dev/null || true)"
#     if [ -n "$owner" ] && ! kill -0 "$owner" 2>/dev/null; then
#       rm -rf "$LOCK"
#     else
#       sleep 2
#     fi
#   done
#   echo $$ > "$LOCK/pid"
#   trap 'rm -rf "$LOCK"' EXIT
set -euo pipefail

echo "factory/checks.sh has no checks yet. Add this repo's test, lint, typecheck and build commands." >&2
exit 1

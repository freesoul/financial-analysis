#!/usr/bin/env bash
# Serialized test/check runner: every launch takes the shared advisory lock so
# parallel agents/worktrees never share backend fixtures at the same time.
#
#   scripts/run-tests.sh                      # run the whole suite in parallel
#   scripts/run-tests.sh -j 8                 # parallel with N workers
#   scripts/run-tests.sh <command...>         # wrap any other check under the lock
#                                             # e.g. scripts/run-tests.sh uv run ruff check
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
LOCK_FILE="$(git rev-parse --path-format=absolute --git-common-dir)/test.lock"

if [ "$#" -eq 0 ] || [[ "$1" == -* ]]; then
  # No command (or only runner flags) -> run the parallel test runner inside the lock.
  exec flock "$LOCK_FILE" "${ROOT}/.venv/bin/python" "${ROOT}/scripts/run_parallel_tests.py" "$@"
fi

exec flock "$LOCK_FILE" "$@"

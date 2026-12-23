#!/usr/bin/env bash
# Serialized test/check runner: every launch takes the shared advisory lock so
# parallel agents/worktrees never share backend fixtures at the same time.
# Usage: scripts/run-tests.sh <command...>    e.g. scripts/run-tests.sh uv run python -m unittest discover -s tests -q
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
touch .testlock
exec flock .testlock "$@"

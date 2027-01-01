#!/usr/bin/env bash
# LIVE, opt-in qualification of Codex member skills (tests/live/codex_qualify.py has each step). Up to seven member sessions.
#   QARGI_LIVE=1 tests/live/codex_qualify.sh --arm A|B|C|all [--disk DIR] [--shm DIR] [--executable PATH [--script PATH]] [--plan]
#   QARGI_LIVE=1 tests/live/codex_qualify.sh --step-zero [--disk DIR] [--shm DIR] [--executable PATH [--script PATH]]
#   QARGI_LIVE=1 tests/live/codex_qualify.sh --recover [WORK_ROOT] [--disk DIR]
set -u
if [ "${QARGI_LIVE:-}" != 1 ]; then
  echo "refusing to run: the qualification starts real member sessions of Codex (tokens on the members' sign-in). Set QARGI_LIVE=1 to run it." >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd) || exit 2
command -v python3 >/dev/null 2>&1 || { echo "codex_qualify: python3 is not on PATH" >&2; exit 2; }
exec python3 -I "$here/codex_qualify.py" "$@"

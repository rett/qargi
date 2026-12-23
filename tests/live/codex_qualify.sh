#!/usr/bin/env bash
# LIVE qualification of Codex member skills, opt-in, NOT part of tests/run.sh (tests/test_live_harness.sh proves it with a stub client).
#
#   QARGI_LIVE=1 tests/live/codex_qualify.sh --arm A|B|C|all [--disk DIR] [--shm DIR] [--executable PATH [--script PATH]] [--plan]
#   QARGI_LIVE=1 tests/live/codex_qualify.sh --step-zero [--disk DIR] [--shm DIR] [--executable PATH [--script PATH]]
#   QARGI_LIVE=1 tests/live/codex_qualify.sh --recover [WORK_ROOT] [--disk DIR]
#
# What it does (tests/live/codex_qualify.py holds the code and says each step in full):
#   - refuses before anything starts (exit 2) when the run configuration or the argv of the codex definition (lib/providers/codex.json) holds
#     omit_skill_descriptions or compress_skill_paths, or when the client is not the pin, dispatch.qualify.client_version (asked with
#     version_argv); the client is the native program the ladder of lib/runtime_exec.py finds for `codex` on PATH (through a plain launcher:
#     its target), or the one --executable names with the script --script names; each attempt's project pins it, so its runs start exactly
#     it, and the record keeps its sha256 as executable_sha256; it never runs `codex update`;
#   - step zero, offline (no model, no sign-in): `codex features list`, `codex debug prompt-input` and `codex sandbox` on a scratch home
#     with probe skills; it stops (exit 3) when the prompt input no longer lists the catalog;
#   - prints the plan (the pin, the model, the timeout, the number of member runs, the cleanup) and runs the arms: A managed delivery, C a
#     checkout link, B the control without delivery, each a `qargi local run` of the review role (balanced tier, effort low, --timeout 300) with
#     a probe skill of fresh secrets, at most three attempts for A and C and one for B;
#   - keeps a bundle that `python3 lib/run_evidence.py check BUNDLE` judges again, scans it with `qargi secret-scan --tree` (a scan that
#     fails leaves only a stub verdict), and writes the digest record.
#
# COST: up to seven member sessions of the balanced tier at effort low on the members' sign-in (~/.codex-members, which qargi copies into each
# run; this script never opens it). qargi sees tokens, not money. Everything else runs offline.
# Scratch: QARGI_CONF (the library with the probes) and the secrets under DIR of --shm (default /dev/shm, which the Codex sandbox hides
# from a member), QARGI_STATE, the runs and the result on disk under DIR of --disk (default ${XDG_CACHE_HOME:-~/.cache}/qargi-qualify).
# The real ~/.qargi is never read or written. An interrupted run is cleaned with --recover: it reads the journal of each work root.
set -u
if [ "${QARGI_LIVE:-}" != 1 ]; then
  echo "refusing to run: the qualification starts real member sessions of Codex (tokens on the members' sign-in). Set QARGI_LIVE=1 to run it." >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd) || exit 2
command -v python3 >/dev/null 2>&1 || { echo "codex_qualify: python3 is not on PATH" >&2; exit 2; }
exec python3 -I "$here/codex_qualify.py" "$@"

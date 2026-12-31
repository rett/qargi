#!/usr/bin/env bash
# bash golden/build-pass-record.sh > golden/pass-record.json, the golden file of fixture D10. It never reads a record that an implementation wrote.
# What varies from run to run has fixed values here (times, seconds, tool, host, log, prev, ledger_prev, tree_prev, run_id); D10 replaces the same fields.
set -eu
CR_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export CR_DIR
# shellcheck source=../lib.sh
. "$CR_DIR/lib.sh"
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export HOME=$T GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
mkrepo "$T/r" sha1
printf 'a true\n' > "$T/checks"
DIG=$(digest "$T/checks")
read -r _ _ PRINCIPAL < "$CR_KEYS/k-good.pub"
python3 -I - "$B0" "$S1" "$TREE_S1" "$DIG" "$(sha256_file "$T/checks")" "$SHA_DEFAULT" "$PRINCIPAL" <<'PY'
import json
import sys

base, commit, tree, digest, checks_sha, sandbox_sha, principal = sys.argv[1:8]
zero64 = "0" * 64
stamp = "2026-01-01T00:00:00Z"
record = {
    "schema": "check-record/1",
    "seq": 1,
    "prev": zero64,
    "ledger_seq": 1,
    "ledger_prev": zero64,
    "tree_prev": zero64,
    "run_id": "0" * 32,
    "result": "pass",
    "key": {"tree": tree, "base": base, "checks_digest": digest, "env": "none"},
    "subject": {"commit": commit, "parents": [base], "object_format": "sha1"},
    "checks": {"file_sha256": checks_sha, "pins": [], "ignored_paths": []},
    "steps": [{"name": "a", "command": "true", "result": "pass", "exit": 0, "seconds": 0, "reason": None}],
    "failed_step": None,
    "reason": None,
    "ignored": [],
    "runner": {
        "host": "fixture-host",
        "sandbox": {"id": "default", "sha256": sandbox_sha},
        "shell": "bash -e -o pipefail -c",
        "signer": principal,
        "tool": "fixture/0",
    },
    "started": stamp,
    "ended": stamp,
    "log": {"sha256": zero64, "bytes": 0},
}
sys.stdout.write(json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True))
PY

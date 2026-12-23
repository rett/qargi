#!/usr/bin/env bash
# Builder of golden/pass-record.json, the golden file of fixture D10 (fixtures-plan section 3).
#
#   bash golden/build-pass-record.sh > golden/pass-record.json
#
# It is independent of every implementation of check-record/1: it takes the object ids from the harness's own deterministic
# repository (lib.sh, mkrepo), the checks digest from digest.py, and the field set, types and values from spec section 8 (revision 2)
# and the profile of section 6.4. It never reads a record that an implementation wrote.
#
# The record is the final pass record (seq 1) of the run D10 makes: the checks file `a true`, the subject S1 of mkrepo (sha1), the
# base B0, the env none, the profile `default`, the key k-good, in a fresh ledger. The fields that vary from run to run, or depend on
# the bytes of another record, are replaced by fixed values, and fixture D10 replaces the same fields in the record it reads:
#
#   field                       fixed value                       what D10 asserts before it replaces the field
#   /started, /ended            2026-01-01T00:00:00Z              both are YYYY-MM-DDTHH:MM:SSZ
#   /steps/N/seconds            0                                 a non-negative integer
#   /runner/tool                fixture/0                         NAME/VERSION
#   /runner/host                fixture-host                      a non-empty printable string
#   /log                        {"bytes":0,"sha256":<64 zeros>}   an object holding a hex64 and an integer
#   /prev, /ledger_prev,        <64 zeros>                        each is the sha256 of the exact bytes of the pending record
#   /tree_prev
#   /run_id                     <32 zeros>                        32 lowercase hex, equal to the pending record's
#
# Everything else is compared as it is: the key, the subject, the checks, the step, the runner (its signer, shell and sandbox), the
# sequence numbers and the result.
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

#!/usr/bin/env bash
# bash golden/build-pass-record.sh > golden/pass-record.json, the statement that fixture D10 compares with. It never reads a record that an implementation wrote.
# What varies from run to run has fixed values here (times, seconds, tool, host, log, prev, ledgerPrev, treePrev, runId); D10 replaces the same fields.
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
predicate = {
    "seq": 1,
    "prev": zero64,
    "ledgerSeq": 1,
    "ledgerPrev": zero64,
    "treePrev": zero64,
    "runId": "0" * 32,
    "result": "pass",
    "key": {"tree": tree, "base": base, "checksDigest": digest, "env": "none"},
    "parents": [base],
    "checks": {"fileSha256": checks_sha, "pins": [], "ignoredPaths": []},
    "steps": [{"name": "a", "command": "true", "result": "pass", "exit": 0, "seconds": 0, "reason": None}],
    "failedStep": None,
    "reason": None,
    "ignored": [],
    "runner": {
        "host": "fixture-host",
        "sandbox": {"id": "default", "sha256": sandbox_sha},
        "shell": "bash -e -o pipefail -c",
        "signer": principal,
        "tool": "fixture/0",
    },
    "startedAt": stamp,
    "endedAt": stamp,
    "log": {"sha256": zero64, "bytes": 0},
}
statement = {
    "_type": "https://in-toto.io/Statement/v1",
    "subject": [{"digest": {"gitCommit": commit}}],
    "predicateType": "https://qargi.rettware.com/check-record/v2",
    "predicate": predicate,
}
sys.stdout.write(json.dumps(statement, sort_keys=True, separators=(",", ":"), ensure_ascii=True))
PY

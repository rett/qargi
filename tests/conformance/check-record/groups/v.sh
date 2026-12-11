# shellcheck shell=bash source=../lib.sh
# Group V of the check-record/1 conformance suite: verification and verdicts (spec 11.1, 11.2), fixtures-plan section 16. Each
# fixture starts from the ledger after K01 (a pass of `a true` at S1) or R01 (a fail of `a false`, then `b echo ran-b`), changes it,
# and runs `check S1` with the same checks file. The record hooks do not run for this group (it damages records on purpose).
#
# A record is changed with v_rec, which rewrites its canonical JSON (spec 7), and re-signed with v_sign, which signs as spec 10.2
# does (ssh-keygen -Y sign, namespace check-record/1, no agent). Records re-signed here are otherwise consistent, so that the one
# change named by the row is what makes the verdict. Helper functions are named v_* and only used here.

# ---- helpers ------------------------------------------------------------------------------------------------------------------------

# v_open: make the ledger writable for the fixture's changes (an implementation may write its records read-only).
v_open() { chmod -R u+w "$L" 2>/dev/null; return 0; }
# v_k01: the ledger after K01; K is the key directory, D the digest.
v_k01() {
  mkfixrepo
  mkchecks 'a true\n'; D=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  expect_file "$K/0000.pending.json"; expect_file "$K/0001.pass.json"
  v_open
}
# v_r01: the ledger after R01.
v_r01() {
  mkfixrepo
  mkchecks 'a false\nb echo ran-b\n'; D=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  expect_file "$K/0001.fail.json"
  v_open
}
# v_check [SUBJECT [ARGS...]]: check SUBJECT (default S1) with the fixture's checks file.
v_check() {
  local s=${1:-$S1}; [ "$#" = 0 ] || shift
  gate check --commit "$s" --checks "$CHECKS" "$@"
}
# v_rec IN OUT CODE: OUT is the canonical JSON (spec 7) of the record IN after the python CODE has changed it. In CODE the record is
# r, sha(NAME) is the sha256 of the bytes of the file NAME in IN's directory, and seps may be set to other separators (V07).
v_rec() {
  python3 -I -c '
import hashlib, json, os, sys
src, dst, code = sys.argv[1:4]
def sha(name):
    return hashlib.sha256(open(os.path.join(os.path.dirname(src), name), "rb").read()).hexdigest()
ns = {"r": json.load(open(src, "rb")), "sha": sha, "seps": (",", ":")}
exec(code, ns)
data = json.dumps(ns["r"], sort_keys=True, separators=ns["seps"], ensure_ascii=True).encode("ascii")
if os.path.exists(dst):
    os.unlink(dst)
with open(dst, "wb") as f:
    f.write(data)
' "$1" "$2" "$3" 2>"$FX/v-rec.err" || fail "cannot rewrite $1: $(cr_tail "$FX/v-rec.err")"
}
# v_sign FILE [KEY [NAMESPACE]]: replace FILE.sig with a signature of FILE by KEY (default k-good) in NAMESPACE (default
# check-record/1), without an agent (spec 10.2).
v_sign() {
  local f=$1 key=${2:-$KEY} ns=${3:-check-record/1}
  rm -f "$f.sig"
  env -u SSH_AUTH_SOCK ssh-keygen -Y sign -n "$ns" -f "$key" "$f" >/dev/null 2>"$FX/v-sign.err" || fail "cannot sign $f: $(cr_tail "$FX/v-sign.err")"
}
# v_drop_blob / v_restore_blob: N04's setup, the loose blob of s1.txt removed from the real repository (the checkout of S1 fails),
# and N05's, the blob put back.
v_drop_blob() {
  local oid
  oid=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "no blob s1.txt in S1"
  V_BLOB=$REPO/.git/objects/${oid:0:2}/${oid:2}
  [ -f "$V_BLOB" ] || fail "the blob $oid of S1 is not a loose object"
  cp -p "$V_BLOB" "$FX/v-blob" && rm -f "$V_BLOB" || fail "cannot remove the blob $oid"
}
v_restore_blob() { cp -p "$FX/v-blob" "$V_BLOB" || fail "cannot restore the blob of s1.txt"; }
# v_move DIR: move the records, signatures and logs of K to the key directory DIR.
v_move() {
  local f
  mkdir -p "$1" || fail "cannot make $1"
  for f in "$K"/*.json "$K"/*.sig "$K"/*.log; do
    [ ! -e "$f" ] || mv "$f" "$1/" || fail "cannot move $f"
  done
}
# v_stat: every entry of the ledger with its type, mode, size and mtime (V19).
v_stat() { if [ -e "$L" ]; then find "$L" -printf '%P %y %m %s %T@\n' | LC_ALL=C sort; else echo '<absent>'; fi; }

# ---- fixtures -------------------------------------------------------------------------------------------------------------------------

# V01 pass: K01's ledger unchanged.
fx_V01() { v_k01; v_check; expect_status 0 pass; }

# V02 fail: R01's ledger unchanged.
fx_V02() { v_r01; v_check; expect_status 1 fail; }

# V03 none: an empty ledger.
fx_V03() {
  fx_unsandboxed
  mkfixrepo
  mkdir -p "$L" || fail "cannot make the ledger"
  mkchecks 'a true\n'
  v_check
  expect_status 1 none
}

# V04 tampered pass: one step's seconds changed in 0001.pass.json, not re-signed.
fx_V04() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["steps"][0]["seconds"] = (r["steps"][0]["seconds"] or 0) + 1'
  v_check; expect_status 1 invalid
}

# V05 missing signature: 0001.pass.json.sig deleted.
fx_V05() { v_k01; rm -f "$K/0001.pass.json.sig"; v_check; expect_status 1 invalid; }

# V06 wrong signer: 0001.pass.json re-signed with k-other, which B0's allowed_signers does not list.
fx_V06() { v_k01; v_sign "$K/0001.pass.json" "$KEY2"; v_check; expect_status 1 invalid; }

# V07 non-canonical: 0001.pass.json re-serialised with spaces after "," and ":", and re-signed with k-good.
fx_V07() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'seps = (", ", ": ")'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V08 extra field: "note":"x" added to 0001.pass.json, re-signed.
fx_V08() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["note"] = "x"'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V09 missing pending: 0000.pending.json and its .sig deleted.
fx_V09() { v_k01; rm -f "$K/0000.pending.json" "$K/0000.pending.json.sig"; v_check; expect_status 1 invalid; }

# V10 broken chain: /prev of 0001.pass.json changed, re-signed.
fx_V10() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["prev"] = "0" * 64'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V11 wrong key directory: K01's records moved to the key directory of S2 (K03: a commit with tree(S1) on another parent that holds
# the same trust set), and S2 checked.
fx_V11() {
  local b0b s2 k2
  v_k01
  b0b=$(mkct "$REPO" "$TREE_B0" 'base, again') || fail "cannot make the second base"
  s2=$(mkct "$REPO" "$TREE_S1" 'subject 2' "$b0b") || fail "cannot make S2"
  k2=$(keydir "$TREE_S1" "$b0b" "$D" none)
  v_move "$k2"
  v_check "$s2"; expect_status 1 invalid
}

# v_add_fail: V12's change, a valid fail record at seq 1 beside the pass, chained to the pending record and signed with k-good.
v_add_fail() {
  v_rec "$K/0001.pass.json" "$K/0001.fail.json" '
r["result"] = "fail"; r["failed_step"] = "a"; r["reason"] = "exit"; r["ignored"] = []
r["steps"][0].update({"result": "fail", "exit": 1, "reason": "exit"})
r["ledger_seq"] = r["ledger_seq"] + 1; r["ledger_prev"] = sha("0001.pass.json"); r["tree_prev"] = sha("0001.pass.json")'
  v_sign "$K/0001.fail.json"
}

# V12 pass beside a fail: the fail decides, whatever else the key directory holds (spec 11.2, first row).
fx_V12() { v_k01; v_add_fail; v_check; expect_status 1 fail; }

# V12b fail outranks invalid: V12, plus K/notes.txt.
fx_V12b() { v_k01; v_add_fail; printf 'n\n' > "$K/notes.txt"; v_check; expect_status 1 fail; }

# V13 marshal signature: the .sig of 0001.pass.json replaced with a qargi-marshal namespace signature of the same bytes by k-good.
fx_V13() { v_k01; v_sign "$K/0001.pass.json" "$KEY" qargi-marshal; v_check; expect_status 1 invalid; }

# V14 unknown file: K/notes.txt added.
fx_V14() { v_k01; printf 'n\n' > "$K/notes.txt"; v_check; expect_status 1 invalid; }

# V15 ignored names: K/.tmp.x added and K/0000.log deleted (a dotfile is ignored; a missing log does not invalidate a record).
fx_V15() { v_k01; printf 'x' > "$K/.tmp.x"; rm -f "$K/0000.log"; v_check; expect_status 0 pass; }

# V15b changed log: a byte appended to K/0000.log.
fx_V15b() { v_k01; expect_file "$K/0000.log"; printf 'x' >> "$K/0000.log"; v_check; expect_status 1 invalid; }

# V16 subject mismatch: a re-signed pass whose /subject/commit is a commit (on B0) with another tree.
fx_V16() {
  local s1x
  v_k01
  s1x=$(mkc "$REPO" "$B0" 'another subject' 's1.txt=another subject\n') || fail "cannot make the other subject"
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" "r['subject']['commit'] = '$s1x'"
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V17 inconsistent pass: a re-signed pass with one step "fail".
fx_V17() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["steps"][0]["result"] = "fail"'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V18 oversize: a re-signed pass padded beyond 1 MiB (its opaque runner.host made 1 MiB long, so it stays canonical).
fx_V18() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["runner"]["host"] = "h" * 1048577'
  [ "$(wc -c < "$K/0001.pass.json")" -gt 1048576 ] || fail "the padded record is not larger than 1 MiB"
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V19 check writes nothing: the file list and mtimes of L/ are unchanged by check, on an empty ledger (V03) and after K01 (V01).
fx_V19() {
  local before
  mkfixrepo
  mkdir -p "$L" || fail "cannot make the ledger"
  mkchecks 'a true\n'
  before=$(v_stat)
  v_check; expect_status 1 none
  expect_eq "$(v_stat)" "$before" "the ledger after check on an empty ledger"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  before=$(v_stat)
  v_check; expect_status 0 pass
  expect_eq "$(v_stat)" "$before" "the ledger after check on K01's ledger"
}

# V20 different checks digest: V01's ledger, checked with a changed checks file.
fx_V20() { v_k01; mkchecks 'a true\n# changed\n' "$W/checks2"; v_check; expect_status 1 none; }

# V21 fork without a fail: beside 0001.pass.json, a re-signed 0001.aborted.json also chained to 0000.pending.json.
fx_V21() {
  v_k01
  v_rec "$K/0000.pending.json" "$K/0001.aborted.json" '
r["result"] = "aborted"; r["seq"] = 1; r["prev"] = sha("0000.pending.json"); r["reason"] = "infrastructure"; r["ended"] = r["started"]
r["tree_prev"] = sha("0000.pending.json"); r["ledger_seq"] = 2; r["ledger_prev"] = sha("0001.pass.json")'
  v_sign "$K/0001.aborted.json"
  v_check; expect_status 1 invalid
}

# V22 aborted ends the chain: N04's ledger (0000.pending and 0001.aborted after a checkout that failed): none.
fx_V22() {
  mkfixrepo
  v_drop_blob
  mkchecks 'a true\n'; D=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 error
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  expect_file "$K/0000.pending.json"; expect_file "$K/0001.aborted.json"
  v_check; expect_status 1 none
}

# V23 aborted, then a pass: the ledger after N05 (N04, then the blob restored and S1 run again).
fx_V23() {
  mkfixrepo
  v_drop_blob
  mkchecks 'a true\n'; D=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 error
  v_restore_blob
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  expect_file "$K/0002.pending.json"; expect_file "$K/0003.pass.json"
  v_check; expect_status 0 pass
}

# V24 aborted without pending: a re-signed 0000.aborted.json alone in the key directory.
fx_V24() {
  v_k01
  v_rec "$K/0000.pending.json" "$FX/v-aborted.json" '
r["result"] = "aborted"; r["reason"] = "infrastructure"; r["ended"] = r["started"]; r["tree_prev"] = sha("0000.pending.json")'
  rm -f "$K"/*.json "$K"/*.sig "$K"/*.log
  mv "$FX/v-aborted.json" "$K/0000.aborted.json" || fail "cannot place the aborted record"
  v_sign "$K/0000.aborted.json"
  v_check; expect_status 1 invalid
}

# V25 record after a pass: a re-signed 0002.pending.json chained to 0001.pass.json.
fx_V25() {
  v_k01
  v_rec "$K/0000.pending.json" "$K/0002.pending.json" '
r["seq"] = 2; r["prev"] = sha("0001.pass.json"); r["ledger_seq"] = 2; r["ledger_prev"] = sha("0001.pass.json")
r["tree_prev"] = sha("0001.pass.json")'
  v_sign "$K/0002.pending.json"
  v_check; expect_status 1 invalid
}

# V26 sandbox differs from pending: a re-signed pass whose /runner/sandbox is default (listed in B0), its pending record's fix.
fx_V26() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" "r['runner']['sandbox'] = {'id': 'default', 'sha256': '$SHA_DEFAULT'}"
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V27 sandbox not on the allowlist: the pending and pass records re-signed with /runner/sandbox/id other (not listed in B0); the
# pass is chained again to the new pending record.
fx_V27() {
  v_k01
  v_rec "$K/0000.pending.json" "$K/0000.pending.json" "r['runner']['sandbox'] = {'id': 'other', 'sha256': '$SHA_FIX'}"
  v_sign "$K/0000.pending.json"
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" "
r['runner']['sandbox'] = {'id': 'other', 'sha256': '$SHA_FIX'}
r['prev'] = r['tree_prev'] = r['ledger_prev'] = sha('0000.pending.json')"
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V28 ledger fields inconsistent: a re-signed pass with /ledger_seq 0 and a non-null /ledger_prev.
fx_V28() {
  v_k01
  [ "$(jget "$K/0001.pass.json" /ledger_prev)" != null ] || fail "K01's pass has a null /ledger_prev"
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["ledger_seq"] = 0'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

# V29 env not listed: the records moved to a key directory whose env is 0123456789ab, checked with --env 0123456789ab: exit 2, no
# status line (spec 10.3: an env id that is not listed).
fx_V29() {
  local k3
  v_k01
  k3=$(keydir "$TREE_S1" "$B0" "$D" 0123456789ab)
  v_move "$k3"
  v_check "$S1" --env 0123456789ab
  expect_status 2 -
}

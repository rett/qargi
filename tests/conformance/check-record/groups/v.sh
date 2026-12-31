# shellcheck shell=bash source=../lib.sh
# Group V of the check-record/1 suite: verification and verdicts (spec 11.1, 11.2); the record hooks do not run, since records are damaged on purpose.


v_open() { chmod -R u+w "$L" 2>/dev/null; return 0; }

v_k01() {
  mkfixrepo
  mkchecks 'a true\n'; D=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  expect_file "$K/0000.pending.json"; expect_file "$K/0001.pass.json"
  v_open
}

v_r01() {
  mkfixrepo
  mkchecks 'a false\nb echo ran-b\n'; D=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  expect_file "$K/0001.fail.json"
  v_open
}

v_check() {
  local s=${1:-$S1}; [ "$#" = 0 ] || shift
  gate check --commit "$s" --checks "$CHECKS" "$@"
}
# v_rec IN OUT CODE: OUT is IN as canonical JSON after CODE changed it (r the record, sha(NAME) of a file beside IN, seps the separators).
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

v_sign() {
  local f=$1 key=${2:-$KEY} ns=${3:-check-record/1}
  rm -f "$f.sig"
  env -u SSH_AUTH_SOCK ssh-keygen -Y sign -n "$ns" -f "$key" "$f" >/dev/null 2>"$FX/v-sign.err" || fail "cannot sign $f: $(cr_tail "$FX/v-sign.err")"
}

v_drop_blob() {
  local oid
  oid=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "no blob s1.txt in S1"
  V_BLOB=$REPO/.git/objects/${oid:0:2}/${oid:2}
  [ -f "$V_BLOB" ] || fail "the blob $oid of S1 is not a loose object"
  cp -p "$V_BLOB" "$FX/v-blob" && rm -f "$V_BLOB" || fail "cannot remove the blob $oid"
}
v_restore_blob() { cp -p "$FX/v-blob" "$V_BLOB" || fail "cannot restore the blob of s1.txt"; }

v_move() {
  local f
  mkdir -p "$1" || fail "cannot make $1"
  for f in "$K"/*.json "$K"/*.sig "$K"/*.log; do
    [ ! -e "$f" ] || mv "$f" "$1/" || fail "cannot move $f"
  done
}

v_stat() { if [ -e "$L" ]; then find "$L" -printf '%P %y %m %s %T@\n' | LC_ALL=C sort; else echo '<absent>'; fi; }


fx_V01() { v_k01; v_check; expect_status 0 pass; }

fx_V02() { v_r01; v_check; expect_status 1 fail; }

fx_V03() {
  fx_unsandboxed
  mkfixrepo
  mkdir -p "$L" || fail "cannot make the ledger"
  mkchecks 'a true\n'
  v_check
  expect_status 1 none
}

fx_V04() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["steps"][0]["seconds"] = (r["steps"][0]["seconds"] or 0) + 1'
  v_check; expect_status 1 invalid
}

fx_V05() { v_k01; rm -f "$K/0001.pass.json.sig"; v_check; expect_status 1 invalid; }

fx_V06() { v_k01; v_sign "$K/0001.pass.json" "$KEY2"; v_check; expect_status 1 invalid; }

fx_V07() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'seps = (", ", ": ")'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

fx_V08() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["note"] = "x"'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

fx_V09() { v_k01; rm -f "$K/0000.pending.json" "$K/0000.pending.json.sig"; v_check; expect_status 1 invalid; }

fx_V10() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["prev"] = "0" * 64'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

fx_V11() {
  local b0b s2 k2
  v_k01
  b0b=$(mkct "$REPO" "$TREE_B0" 'base, again') || fail "cannot make the second base"
  s2=$(mkct "$REPO" "$TREE_S1" 'subject 2' "$b0b") || fail "cannot make S2"
  k2=$(keydir "$TREE_S1" "$b0b" "$D" none)
  v_move "$k2"
  v_check "$s2"; expect_status 1 invalid
}

v_add_fail() {
  v_rec "$K/0001.pass.json" "$K/0001.fail.json" '
r["result"] = "fail"; r["failed_step"] = "a"; r["reason"] = "exit"; r["ignored"] = []
r["steps"][0].update({"result": "fail", "exit": 1, "reason": "exit"})
r["ledger_seq"] = r["ledger_seq"] + 1; r["ledger_prev"] = sha("0001.pass.json"); r["tree_prev"] = sha("0001.pass.json")'
  v_sign "$K/0001.fail.json"
}

fx_V12() { v_k01; v_add_fail; v_check; expect_status 1 fail; }

fx_V12b() { v_k01; v_add_fail; printf 'n\n' > "$K/notes.txt"; v_check; expect_status 1 fail; }

fx_V13() { v_k01; v_sign "$K/0001.pass.json" "$KEY" qargi-marshal; v_check; expect_status 1 invalid; }

fx_V14() { v_k01; printf 'n\n' > "$K/notes.txt"; v_check; expect_status 1 invalid; }

fx_V15() { v_k01; printf 'x' > "$K/.tmp.x"; rm -f "$K/0000.log"; v_check; expect_status 0 pass; }

fx_V15b() { v_k01; expect_file "$K/0000.log"; printf 'x' >> "$K/0000.log"; v_check; expect_status 1 invalid; }

fx_V16() {
  local s1x
  v_k01
  s1x=$(mkc "$REPO" "$B0" 'another subject' 's1.txt=another subject\n') || fail "cannot make the other subject"
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" "r['subject']['commit'] = '$s1x'"
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

fx_V17() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["steps"][0]["result"] = "fail"'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

fx_V18() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["runner"]["host"] = "h" * 1048577'
  [ "$(wc -c < "$K/0001.pass.json")" -gt 1048576 ] || fail "the padded record is not larger than 1 MiB"
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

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

fx_V20() { v_k01; mkchecks 'a true\n# changed\n' "$W/checks2"; v_check; expect_status 1 none; }

fx_V21() {
  v_k01
  v_rec "$K/0000.pending.json" "$K/0001.aborted.json" '
r["result"] = "aborted"; r["seq"] = 1; r["prev"] = sha("0000.pending.json"); r["reason"] = "infrastructure"; r["ended"] = r["started"]
r["tree_prev"] = sha("0000.pending.json"); r["ledger_seq"] = 2; r["ledger_prev"] = sha("0001.pass.json")'
  v_sign "$K/0001.aborted.json"
  v_check; expect_status 1 invalid
}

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

fx_V24() {
  v_k01
  v_rec "$K/0000.pending.json" "$FX/v-aborted.json" '
r["result"] = "aborted"; r["reason"] = "infrastructure"; r["ended"] = r["started"]; r["tree_prev"] = sha("0000.pending.json")'
  rm -f "$K"/*.json "$K"/*.sig "$K"/*.log
  mv "$FX/v-aborted.json" "$K/0000.aborted.json" || fail "cannot place the aborted record"
  v_sign "$K/0000.aborted.json"
  v_check; expect_status 1 invalid
}

fx_V25() {
  v_k01
  v_rec "$K/0000.pending.json" "$K/0002.pending.json" '
r["seq"] = 2; r["prev"] = sha("0001.pass.json"); r["ledger_seq"] = 2; r["ledger_prev"] = sha("0001.pass.json")
r["tree_prev"] = sha("0001.pass.json")'
  v_sign "$K/0002.pending.json"
  v_check; expect_status 1 invalid
}

fx_V26() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" "r['runner']['sandbox'] = {'id': 'default', 'sha256': '$SHA_DEFAULT'}"
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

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

fx_V28() {
  v_k01
  [ "$(jget "$K/0001.pass.json" /ledger_prev)" != null ] || fail "K01's pass has a null /ledger_prev"
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["ledger_seq"] = 0'
  v_sign "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

fx_V29() {
  local k3
  v_k01
  k3=$(keydir "$TREE_S1" "$B0" "$D" 0123456789ab)
  v_move "$k3"
  v_check "$S1" --env 0123456789ab
  expect_status 2 -
}

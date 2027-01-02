# shellcheck shell=bash source=../lib.sh
# Group V of the check-record/2 suite: verification and verdicts (spec 11.1, 11.2); the record hooks do not run, since records are damaged on purpose.
# A record that is changed is signed again where a fixture does not say otherwise, so that its signature is not what refuses it.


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
# v_rec IN OUT CODE [KEYFILE|-]: OUT is the record IN after CODE changed it (s the statement, r its predicate, sha(NAME) the hash of a record beside IN),
# signed again; with - it keeps the signature of IN.
v_rec() {
  python3 -IB - "$CR_DIR" "$1" "$2" "$3" "${4:-$KEY}" 2>"$FX/v-rec.err" <<'PY' || fail "cannot rewrite $1: $(cr_tail "$FX/v-rec.err")"
import os, sys
sys.path.insert(0, sys.argv[1])
import record
src, dst, code, key = sys.argv[2:6]
s = record.load(src)[0]
exec(code, {"s": s, "r": s["predicate"], "sha": lambda name: record.record_hash(os.path.join(os.path.dirname(src), name))})
body = record.canonical(s)
record.replace(dst, record.envelope(body, record.signature_of(record.read(src))) if key == "-" else record.signed(body, key))
PY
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
  for f in "$K"/*.json "$K"/*.log; do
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
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["steps"][0]["seconds"] = (r["steps"][0]["seconds"] or 0) + 1' -
  v_check; expect_status 1 invalid
}

fx_V05() { v_k01; rdamage no-signature "$K/0001.pass.json"; v_check; expect_status 1 invalid; }

fx_V06() { v_k01; v_rec "$K/0001.pass.json" "$K/0001.pass.json" pass "$KEY2"; v_check; expect_status 1 invalid; }

fx_V07() {
  v_k01
  rdamage statement-space "$K/0001.pass.json"
  v_check; expect_status 1 invalid
}

fx_V08() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["note"] = "x"'
  v_check; expect_status 1 invalid
}

fx_V09() { v_k01; rm -f "$K/0000.pending.json"; v_check; expect_status 1 invalid; }

fx_V10() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["prev"] = "0" * 64'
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
r["result"] = "fail"; r["failedStep"] = "a"; r["reason"] = "exit"; r["ignored"] = []
r["steps"][0].update({"result": "fail", "exit": 1, "reason": "exit"})
r["ledgerSeq"] = r["ledgerSeq"] + 1; r["ledgerPrev"] = sha("0001.pass.json"); r["treePrev"] = sha("0001.pass.json")'
}

fx_V12() { v_k01; v_add_fail; v_check; expect_status 1 fail; }

fx_V12b() { v_k01; v_add_fail; printf 'n\n' > "$K/notes.txt"; v_check; expect_status 1 fail; }

fx_V13() { v_k01; rdamage namespace-other "$K/0001.pass.json"; v_check; expect_status 1 invalid; }

fx_V14() { v_k01; printf 'n\n' > "$K/notes.txt"; v_check; expect_status 1 invalid; }

fx_V15() { v_k01; printf 'x' > "$K/.tmp.x"; rm -f "$K/0000.log"; v_check; expect_status 0 pass; }

fx_V15b() { v_k01; expect_file "$K/0000.log"; printf 'x' >> "$K/0000.log"; v_check; expect_status 1 invalid; }

fx_V16() {
  local s1x
  v_k01
  s1x=$(mkc "$REPO" "$B0" 'another subject' 's1.txt=another subject\n') || fail "cannot make the other subject"
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" "s['subject'][0]['digest']['gitCommit'] = '$s1x'"
  v_check; expect_status 1 invalid
}

fx_V17() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["steps"][0]["result"] = "fail"'
  v_check; expect_status 1 invalid
}

fx_V18() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["runner"]["host"] = "h" * 1048577'
  [ "$(python3 -IB "$CR_DIR/record.py" statement "$K/0001.pass.json" | wc -c)" -gt 1048576 ] || fail "the padded statement is not larger than 1 MiB"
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
r["result"] = "aborted"; r["seq"] = 1; r["prev"] = sha("0000.pending.json"); r["reason"] = "infrastructure"; r["endedAt"] = r["startedAt"]
r["treePrev"] = sha("0000.pending.json"); r["ledgerSeq"] = 2; r["ledgerPrev"] = sha("0001.pass.json")'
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
r["result"] = "aborted"; r["reason"] = "infrastructure"; r["endedAt"] = r["startedAt"]; r["treePrev"] = sha("0000.pending.json")'
  rm -f "$K"/*.json "$K"/*.log
  mv "$FX/v-aborted.json" "$K/0000.aborted.json" || fail "cannot place the aborted record"
  v_check; expect_status 1 invalid
}

fx_V25() {
  v_k01
  v_rec "$K/0000.pending.json" "$K/0002.pending.json" '
r["seq"] = 2; r["prev"] = sha("0001.pass.json"); r["ledgerSeq"] = 2; r["ledgerPrev"] = sha("0001.pass.json")
r["treePrev"] = sha("0001.pass.json")'
  v_check; expect_status 1 invalid
}

fx_V26() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" "r['runner']['sandbox'] = {'id': 'default', 'sha256': '$SHA_DEFAULT'}"
  v_check; expect_status 1 invalid
}

fx_V27() {
  v_k01
  v_rec "$K/0000.pending.json" "$K/0000.pending.json" "r['runner']['sandbox'] = {'id': 'other', 'sha256': '$SHA_FIX'}"
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" "
r['runner']['sandbox'] = {'id': 'other', 'sha256': '$SHA_FIX'}
r['prev'] = r['treePrev'] = r['ledgerPrev'] = sha('0000.pending.json')"
  v_check; expect_status 1 invalid
}

fx_V28() {
  v_k01
  [ "$(rget "$K/0001.pass.json" /ledgerPrev)" != null ] || fail "K01's pass has a null /ledgerPrev"
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["ledgerSeq"] = 0'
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

# KIND...: 0001.pass.json as each of these files that are no record (record.py), one after the other
v_damaged() {
  local kind
  v_k01
  cp "$K/0001.pass.json" "$FX/v-pass" || fail "cannot keep the pass record"
  for kind in "$@"; do
    cp "$FX/v-pass" "$FX/v-new" && rdamage "$kind" "$FX/v-new" && mv -f "$FX/v-new" "$K/0001.pass.json" || fail "cannot place the file: $kind"
    v_check
    [ "$RC $WORD" = '1 invalid' ] || fail "$kind: exit $RC, status word '${WORD:--}', wanted invalid (stderr: $(cr_tail "$ERR"))"
  done
  cp "$FX/v-pass" "$FX/v-new" && mv -f "$FX/v-new" "$K/0001.pass.json" || fail "cannot restore the pass record"
  v_check; expect_status 0 pass
}

# the one form of the file (statement document, 2)
fx_V30() { v_damaged envelope-field envelope-order envelope-space envelope-newline two-signatures keyid payload-type base64-padding base64-bits; }

# the one form of the signature, and what it is made over (statement document, 4)
fx_V31() { v_damaged armor armor-tail reserved signature-s namespace no-pae; }

# the statement (statement document, 3): each of these has a good signature
fx_V32() { v_damaged statement-type predicate-type subject-name subject-digest two-subjects statement-field predicate-field; }

# the integers end at 2^53 - 1 (statement document, 2.1)
fx_V33() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["steps"][0]["seconds"] = 2 ** 53 - 1'
  v_check; expect_status 0 pass
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["steps"][0]["seconds"] = 2 ** 53'
  v_check; expect_status 1 invalid
}

# a record of version 1 in the ledger stops run and check, also beside a pass (spec 9.5); only its name counts
fx_V34() {
  local old word
  mkfixrepo
  mkchecks 'a true\n'
  old=$L/check-record-1/$TREE_S1/$B0/$SHA_NONE
  mkdir -p "$L/check-record-1/$TREE_S1/$B0/$SHA_NONE/abc123def456" "$L/check-record-1/$TREE_S1/root/$SHA_NONE/none" &&
    printf x > "$L/check-record-1/$TREE_S1/$B0/$SHA_NONE/abc123def456/0001.fail.json" && printf x > "$L/check-record-1/$TREE_S1/root/$SHA_NONE/none/0001.fail.json" ||
    fail "cannot make the old records"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  for word in pending pass aborted; do
    mkdir -p "$old/none" && printf x > "$old/none/0000.$word.json" || fail "cannot make the old record"
    snap_ledger
    v_check; expect_status 1 refused
    grep -q "check-record-1/$TREE_S1/$B0/$SHA_NONE/none" "$ERR" || fail "the message does not name the place of the old record: $(cr_tail "$ERR")"
    gate run --commit "$S1" --checks "$CHECKS"
    expect_status 1 refused
    expect_ledger_unchanged
    rm -f "$old/none/0000.$word.json"
  done
  v_check; expect_status 0 pass
}

# a look for old records that cannot be completed is an error, and nothing is recorded (spec 9.5)
fx_V35() {
  local old
  is_root && skip_na "the caller is root, who can list every directory"
  mkfixrepo
  mkchecks 'a true\n'
  old=$L/check-record-1/$TREE_S1/$B0/$SHA_NONE
  mkdir -p "$old/none" && chmod 000 "$old" || fail "cannot make the old directory"
  gate run --commit "$S1" --checks "$CHECKS"
  chmod 755 "$old"
  expect_status 1 error
  [ -z "$(ledger_files)" ] || fail "records were written: $(ledger_files | tr '\n' ' ')"
}

# one run is one runId (spec 8); the pass has a good signature and names its pending record
fx_V36() {
  v_k01
  v_rec "$K/0001.pass.json" "$K/0001.pass.json" 'r["runId"] = "9" * 32'
  v_check; expect_status 1 invalid
}

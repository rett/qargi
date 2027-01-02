# shellcheck shell=bash source=../lib.sh
# Group S of the check-record/2 conformance suite: records and signatures (spec 7, 8, 9.1, 10.1 to 10.3).

# K01: a pass; sets CHECKS and K
s_k01() {
  mkfixrepo
  mkchecks 'a true\n'
  K=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_file "$K/0000.pending.json"
  expect_file "$K/0001.pass.json"
}
# R01 on the same repository: a fail; sets KR
s_r01() {
  local c=$W/checks-r01
  mkchecks 'a false\nb echo ran-b\n' "$c"
  KR=$(keydir "$TREE_S1" "$B0" "$(digest "$c")" none) || fail "cannot compute the key directory"
  gate run --commit "$S1" --checks "$c"
  expect_status 1 fail
  expect_file "$KR/0001.fail.json"
}
# 0 when the listener counted a connection
s_counted() { [ "$(listener_count "$1")" -ge 1 ]; }
# the record files of a key directory, one per line
s_records() { find "$1" -maxdepth 1 -type f -name '[0-9][0-9][0-9][0-9].*.json' | LC_ALL=C sort; }
# a run of S1 that must exit 2 with no status line and no ledger change
s_key_exit2() {
  mkchecks 'a true\n'
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS" "$@"
  expect_status 2 -
  expect_ledger_unchanged
}
# S3 (base S1) adds k-other to its own allowed_signers; the ledger gets a pending record and a pass for S3, signed by k-other. Sets CHECKS and K
s_s3() {
  mkfixrepo
  S3=$(mkc "$REPO" "$S1" 'adds k-other to the signers' ".check-record/allowed_signers=$(cr_signers_line k-good)\n$(cr_signers_line k-other)\n") || fail "cannot make S3"
  mkchecks 'a true\n'
  K=$(keydir "$(treeof "$S3")" "$S1" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  python3 -IB "$CR_DIR/record.py" pair "$L" "$KEY2" "$REPO" "$S3" "$CHECKS" none fix "$SHA_FIX" || fail "the harness could not write the k-other records"
  expect_file "$K/0001.pass.json"
  # the records are valid under a trust set of both keys: the refusal of S11 is the trust set's, not a bad record
  D=$FX/trust
  mkdir -p "$D"
  printf '%s\n%s\n' "$(cr_signers_line k-good)" "$(cr_signers_line k-other)" > "$D/allowed_signers"
  cr_git -C "$REPO" show "$B0:.check-record/sandbox_profiles" > "$D/sandbox_profiles" || fail "cannot read B0's sandbox_profiles"
  cr_git -C "$REPO" show "$B0:.check-record/envs" > "$D/envs" || fail "cannot read B0's envs"
  cr_verify key --ledger "$L" --tree "$(treeof "$S3")" --base "$S1" --digest "$(digest "$CHECKS")" --env none --repo "$REPO" --trust "$D"
  [ "$CR_VRC" = 0 ] && [ "$(cr_vword)" = pass ] || fail "the harness's k-other records are not a valid pass under a trust set that lists k-other: $(cr_vtail)"
}


# S01: one envelope with the canonical JSON of its statement (statement document, 2), no trailing LF
fx_S01() {
  local f
  s_k01
  for f in $(s_records "$K"); do
    python3 -IB "$CR_DIR/record.py" statement "$f" > "$FX/s-body" || fail "$(basename "$f") carries no statement"
    is_canonical "$FX/s-body" || fail "the statement of $(basename "$f") is not the canonical JSON of its parse"
    printf '{"payload":"%s","payloadType":"application/vnd.in-toto+json","signatures":[{"keyid":"","sig":"%s"}]}' "$(base64 -w0 < "$FX/s-body")" \
      "$(python3 -IB "$CR_DIR/record.py" signature "$f" | base64 -w0)" | cmp -s - "$f" || fail "$(basename "$f") is not the envelope of its statement and signature"
    [ "$(tail -c 1 "$f" | od -An -c | tr -d ' ')" != '\n' ] || fail "$(basename "$f") ends in a LF"
  done
  cr_verify key --ledger "$L" --tree "$TREE_S1" --base "$B0" --digest "$(digest "$CHECKS")" --env none --repo "$REPO"
  [ "$CR_VRC" = 0 ] || fail "the reference verifier does not accept the records (exit $CR_VRC): $(cr_vtail)"
}

# S02: exactly the fields of the statement document, 3, and their types, with the consistency rules
fx_S02() {
  local f kd d
  s_k01
  s_r01
  for kd in "$K" "$KR"; do
    for f in $(s_records "$kd"); do
      python3 -IB "$CR_DIR/record.py" statement "$f" > "$FX/s-body" && python3 -I - "$FX/s-body" <<'PY' || fail "$(basename "$f") does not hold exactly the fields of the statement document"
import json, re, sys
s = json.load(open(sys.argv[1], 'rb'))
r = s['predicate'] if isinstance(s.get('predicate'), dict) else {}
hex64 = lambda v: isinstance(v, str) and re.fullmatch(r'[0-9a-f]{64}', v) is not None
oid = lambda v: isinstance(v, str) and re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', v) is not None
stamp = lambda v: isinstance(v, str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', v) is not None
integer = lambda v: type(v) is int
bad = []
def want(cond, why):
    if not cond:
        bad.append(why)
want(set(s) == {'_type', 'subject', 'predicateType', 'predicate'}, 'statement fields %s' % sorted(s))
want(s.get('_type') == 'https://in-toto.io/Statement/v1', '_type')
want(s.get('predicateType') == 'https://qargi.rettware.com/check-record/v2', 'predicateType')
subject = s.get('subject')
want(isinstance(subject, list) and len(subject) == 1 and isinstance(subject[0], dict) and set(subject[0]) == {'digest'}
     and isinstance(subject[0]['digest'], dict) and set(subject[0]['digest']) == {'gitCommit'} and oid(subject[0]['digest']['gitCommit']), 'subject')
want(set(r) == {'seq', 'prev', 'ledgerSeq', 'ledgerPrev', 'treePrev', 'runId', 'result', 'key', 'parents', 'checks',
                'steps', 'failedStep', 'reason', 'ignored', 'runner', 'startedAt', 'endedAt', 'log'}, 'predicate fields %s' % sorted(r))
if not bad:
    want(integer(r['seq']) and 0 <= r['seq'] <= 9999, 'seq')
    want(integer(r['ledgerSeq']) and r['ledgerSeq'] >= 0, 'ledgerSeq')
    for f in ('prev', 'ledgerPrev', 'treePrev'):
        want(r[f] is None or hex64(r[f]), f)
    want(isinstance(r['runId'], str) and re.fullmatch(r'[0-9a-f]{32}', r['runId']) is not None, 'runId')
    want(r['result'] in ('pending', 'pass', 'fail', 'aborted'), 'result')
    k = r['key']
    want(isinstance(k, dict) and set(k) == {'tree', 'base', 'checksDigest', 'env'} and oid(k['tree'])
         and (k['base'] is None or oid(k['base'])) and hex64(k['checksDigest']) and isinstance(k['env'], str), 'key')
    want(isinstance(r['parents'], list) and all(oid(p) for p in r['parents']), 'parents')
    c = r['checks']
    want(isinstance(c, dict) and set(c) == {'fileSha256', 'pins', 'ignoredPaths'} and hex64(c['fileSha256'])
         and isinstance(c['pins'], list) and all(isinstance(p, dict) and set(p) == {'name', 'sha256'} for p in c['pins'])
         and isinstance(c['ignoredPaths'], list) and all(isinstance(p, str) for p in c['ignoredPaths']), 'checks')
    want(isinstance(r['steps'], list) and len(r['steps']) > 0 and all(
        isinstance(x, dict) and set(x) == {'name', 'command', 'result', 'exit', 'seconds', 'reason'} and isinstance(x['name'], str)
        and isinstance(x['command'], str) and x['result'] in ('pass', 'fail', 'not-run') and (x['exit'] is None or integer(x['exit']))
        and (x['seconds'] is None or integer(x['seconds'])) and (x['reason'] is None or isinstance(x['reason'], str))
        for x in r['steps']), 'steps')
    want(r['failedStep'] is None or isinstance(r['failedStep'], str), 'failedStep')
    want(r['reason'] is None or isinstance(r['reason'], str), 'reason')
    want(isinstance(r['ignored'], list) and all(isinstance(e, dict) and set(e) == {'path', 'type', 'sha256'} for e in r['ignored']), 'ignored')
    u = r['runner']
    want(isinstance(u, dict) and set(u) == {'host', 'sandbox', 'shell', 'signer', 'tool'} and isinstance(u['sandbox'], dict)
         and set(u['sandbox']) == {'id', 'sha256'} and hex64(u['sandbox']['sha256']) and all(isinstance(u[x], str) for x in
         ('host', 'shell', 'signer', 'tool')), 'runner')
    want(stamp(r['startedAt']), 'startedAt')
    want(r['endedAt'] is None or stamp(r['endedAt']), 'endedAt')
    want(r['log'] is None or (isinstance(r['log'], dict) and set(r['log']) == {'sha256', 'bytes'} and hex64(r['log']['sha256'])
         and integer(r['log']['bytes'])), 'log')
if bad:
    sys.exit('bad fields: ' + ', '.join(bad))
PY
    done
  done
  for kd in "$K" "$KR"; do
    d=${kd#"$L"/check-record-2/}
    IFS=/ read -r _ _ dg _ <<<"$d"
    cr_verify key --ledger "$L" --tree "$TREE_S1" --base "$B0" --digest "$dg" --env none --repo "$REPO"
    [ "$CR_VRC" = 0 ] || fail "the reference verifier does not accept the records of $d (exit $CR_VRC): $(cr_vtail)"
    for f in $(s_records "$kd"); do
      printf '%s\n' "$CR_VOUT" | grep -qx "ok $(basename "$f")" || fail "the reference verifier does not accept $(basename "$f"): $(cr_vtail)"
    done
  done
  expect_eq "$(rget "$K/0001.pass.json" /result)" pass "/result of 0001.pass.json"
  expect_eq "$(rget "$KR/0001.fail.json" /result)" fail "/result of R01's 0001.fail.json"
  expect_eq "$(rget "$KR/0001.fail.json" /failedStep)" a "/failedStep of R01's 0001.fail.json"
}

# S03: the chain of seq and prev
fx_S03() {
  s_k01
  expect_eq "$(rget "$K/0000.pending.json" /seq)" 0 "/seq of 0000.pending.json"
  expect_eq "$(rget "$K/0000.pending.json" /prev)" null "/prev of 0000.pending.json"
  expect_eq "$(rget "$K/0001.pass.json" /seq)" 1 "/seq of 0001.pass.json"
  expect_eq "$(rget "$K/0001.pass.json" /prev)" "$(rhash "$K/0000.pending.json")" "/prev of 0001.pass.json"
}

# NAMESPACE PRINCIPAL SIGNERS FILE: the signature in $FX/s-sig over FILE
s_verify() { env -u SSH_AUTH_SOCK ssh-keygen -Y verify -n "$1" -I "$2" -f "$FX/$3" -s "$FX/s-sig" < "$FX/$4" >/dev/null 2>&1; }

# S04: signature namespace (spec 10.2); the second check's signers line restricts no namespace, so it fails on the signature's own
fx_S04() {
  local f p typ blob
  need_cmds ssh-keygen
  s_k01
  cr_git -C "$REPO" show "$B0:.check-record/allowed_signers" > "$FX/signers" || fail "cannot read B0's allowed_signers"
  read -r typ blob _ < "$KEY.pub" || fail "cannot read k-good.pub"
  printf 'qargi-00000000000000a1 %s %s\n' "$typ" "$blob" > "$FX/signers-open"
  for f in $(s_records "$K"); do
    p=$(rget "$f" /runner/signer)
    python3 -IB "$CR_DIR/record.py" statement "$f" > "$FX/s-body" && python3 -IB "$CR_DIR/record.py" signature "$f" > "$FX/s-sig" || fail "$(basename "$f") is no envelope"
    { printf 'DSSEv1 28 application/vnd.in-toto+json %d ' "$(wc -c < "$FX/s-body")"; cat "$FX/s-body"; } > "$FX/s-pae"
    s_verify check-record/2 "$p" signers s-pae || fail "the signature of $(basename "$f") does not verify in namespace check-record/2"
    s_verify check-record/2 "$p" signers-open s-pae || fail "the signature of $(basename "$f") does not verify in namespace check-record/2 against an unrestricted signers line"
    ! s_verify qargi-marshal "$p" signers-open s-pae || fail "the signature of $(basename "$f") verifies in namespace qargi-marshal"
    ! s_verify check-record/2 "$p" signers s-body || fail "the signature of $(basename "$f") verifies over the bare statement"
  done
}

# S05: signer principal is the key's comment (spec 10.1)
fx_S05() {
  local f c
  s_k01
  c=$(awk '{print $3}' "$KEY.pub")
  expect_eq "$c" qargi-00000000000000a1 "the comment of k-good.pub"
  for f in $(s_records "$K"); do
    expect_eq "$(rget "$f" /runner/signer)" "$c" "/runner/signer of $(basename "$f")"
  done
}

# S06: key missing
fx_S06() {
  mkfixrepo
  s_key_exit2 --key "$FX/keys/nofile"
}

# S07: key mode too open (spec 10.1)
fx_S07() {
  mkfixrepo
  chmod 644 "$KEY"
  s_key_exit2
}

# S08: key not in signers (spec 10.3)
fx_S08() {
  mkfixrepo
  s_key_exit2 --key "$KEY2"
}

# S09: --key is a symlink (spec 10.1); the .pub beside the link is a regular copy, so only the link is at issue
fx_S09() {
  mkfixrepo
  ln -s "$KEY" "$FX/keys/link" || fail "cannot make the symlink"
  cp "$KEY.pub" "$FX/keys/link.pub" || fail "cannot copy k-good.pub"
  s_key_exit2 --key "$FX/keys/link"
}

# S10: the agent is not used (spec 10.2); the harness connects once itself afterwards, so an earlier connection cannot be missed
fx_S10() {
  mkfixrepo
  mkchecks 'a true\n'
  listener_start agent unix "$FIX_SOCK"
  export SSH_AUTH_SOCK=$FIX_SOCK
  gate run --commit "$S1" --checks "$CHECKS"
  unset SSH_AUTH_SOCK
  expect_status 0 pass
  python3 -I -c 'import socket, sys; s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.close()' "$FIX_SOCK" \
    || fail "the harness cannot connect to its own fake agent socket"
  wait_until 10 s_counted agent || fail "the fake agent socket did not count the harness's own connection"
  expect_eq "$(listener_count agent)" 1 "connections to the fake agent socket (the harness's own included)"
  listener_stop agent
}

# S11: the trust set comes from the base, not the subject
fx_S11() {
  s_s3
  nohook key
  gate check --commit "$S3" --checks "$CHECKS"
  expect_status 1 invalid
}

# S12: trust override
fx_S12() {
  s_s3
  # shellcheck disable=SC2034  # FX_TRUST is read by the hooks of lib.sh
  FX_TRUST=$D
  gate check --commit "$S3" --checks "$CHECKS" --trust "$D"
  expect_status 0 pass
}

# S13: log hash
fx_S13() {
  s_k01
  expect_file "$K/0000.log"
  expect_eq "$(rget "$K/0001.pass.json" /log/sha256)" "$(sha256_file "$K/0000.log")" "/log/sha256"
  expect_eq "$(rget "$K/0001.pass.json" /log/bytes)" "$(stat -c %s "$K/0000.log")" "/log/bytes"
}

# S14: key path from CHECK_RECORD_KEY
fx_S14() {
  local K
  mkfixrepo
  mkchecks 'a true\n'
  K=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none)
  need_ns
  export CHECK_RECORD_KEY=$KEY
  gate_raw run --repo "$REPO" --ledger "$L" --profiles "$P" --private-root "$PR" --sandbox fix --commit "$S1" --checks "$CHECKS"
  unset CHECK_RECORD_KEY
  expect_status 0 pass
  expect_eq "$(rget "$K/0001.pass.json" /runner/signer)" qargi-00000000000000a1 "/runner/signer"
}

fx_S15() { # spec 6.3: the log keeps all output though a step empties it
  local line
  mkfixrepo
  mkchecks 'a echo from-a\nb echo from-b; : > /proc/self/fd/1; truncate -s 0 /proc/self/fd/1 2>/dev/null || true; echo again-b > /dev/stdout\n'
  K=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  for line in from-a from-b again-b; do
    grep -qx "$line" "$K/0000.log" || fail "the log does not hold '$line': $(cr_tail "$K/0000.log")"
  done
  expect_eq "$(rget "$K/0001.pass.json" /log/sha256)" "$(sha256_file "$K/0000.log")" "/log/sha256"
}

# a trust set where the order of two lines could decide, or with a line of version 1, is no trust set (spec 9.5 and 10.3)
fx_S16() {
  local base s typ blob i
  local -a bad
  mkfixrepo
  mkchecks 'a true\n'
  read -r typ blob _ < "$KEY.pub" || fail "cannot read k-good.pub"
  bad=("$(cr_signers_line k-good)\nzeta namespaces=\"check-record/2\" $typ $blob\n"
    "qargi-00000000000000a1 namespaces=\"check-record/1\" $typ $blob\n"
    "qargi-00000000000000a1 namespaces=\"check-record/1,check-record/2\" $typ $blob\n"
    "qargi-00000000000000a1 $typ $blob\n")
  for i in "${bad[@]}"; do
    base=$(mkc "$REPO" "$B0" 'another trust set' ".check-record/allowed_signers=$i") && s=$(mkc "$REPO" "$base" 'on it' 'x.txt=x\n') || fail "cannot make the commits"
    snap_ledger
    gate run --commit "$s" --checks "$CHECKS"
    [ "$RC" = 2 ] && [ -z "$WORD" ] || fail "exit $RC, status '${STATUS:--}', wanted 2 and no status line with the signers: $i"
    expect_ledger_unchanged
  done
}

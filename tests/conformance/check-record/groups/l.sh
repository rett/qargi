# shellcheck shell=bash source=../lib.sh
# Group L of the check-record/2 suite: the per-key lock, pending, aborted and interrupted records (spec 6.7 to 6.9).
# A step's process is found by a duration unique to the fixture, so no fixed sleep decides an order; a round whose step had ended is retried longer.

l_running() { local s; s=$(cat "/proc/$1/stat" 2>/dev/null) || return 1; s=${s##*) }; [ "${s%% *}" != Z ]; }
l_ended() { ! l_running "$1"; }

l_gone() { ! alive "$1"; }
# l_wait PID SECONDS CMD...: 1 on timeout, or when PID ended and CMD still fails.
l_wait() {
  local pid=$1 n=$(( $2 * 20 )); shift 2
  while [ "$n" -gt 0 ]; do
    "$@" && return 0
    l_running "$pid" || { "$@"; return; }
    sleep 0.05; n=$((n - 1))
  done
  return 1
}

l_key() { K=$(keydir "$TREE_S1" "$B0" "$(digest "$1")" "${2:-none}") || fail "cannot compute the key directory"; }

l_records_are() {
  local want have
  want=$(printf '%s\n' "$@" | LC_ALL=C sort)
  have=$( [ -d "$K" ] && find "$K" -maxdepth 1 -type f ! -name lock ! -name '*.log' ! -name '.*' -printf '%f\n' | LC_ALL=C sort)
  [ "$have" = "$want" ] || fail "the key directory holds [$(printf '%s' "$have" | tr '\n' ' ')], wanted [$(printf '%s' "$want" | tr '\n' ' ')]"
}

l_jtrue() { rget "$1" '' | python3 -I -c 'import json, sys; r = json.load(sys.stdin); sys.exit(0 if eval(sys.argv[1]) else 1)' "$2"; }

l_start() {
  mkchecks "a sleep $1\n"
  l_key "$CHECKS"
  gate_bg A run --commit "$S1" --checks "$CHECKS"
  if ! l_wait "$BG_PID" 30 alive "sleep $1"; then
    gate_wait A
    fail "step a of run A never ran (exit $RC; status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  fi
  expect_file "$K/0000.pending.json" "the pending record of run A while its step runs"
}

l_dead() {
  local dur; dur=$(cr_dur 30)
  mkfixrepo
  l_start "$dur"
  kill -9 "$BG_PID" 2>/dev/null
  gate_wait A
  wait_until 5 l_gone "sleep $dur" || fail "5 s after the gate was killed a process of step a is alive (spec 6.4: the sandbox dies with the gate)"
}
fx_L01() {
  local round dur
  mkfixrepo
  for round in 5 15; do
    dur=$(cr_dur "$round")
    l_start "$dur"
    snap_ledger
    gate run --commit "$S1" --checks "$CHECKS"
    if alive "sleep $dur"; then
      expect_status 1 busy
      expect_ledger_unchanged
      gate_wait A
      expect_status 0 pass
      l_records_are 0000.pending.json 0001.pass.json
      return 0
    fi
    note "round of $round s: step a ended before run B did; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before run B did, so the lock was never seen held"
}

fx_L02() {
  local round dur mt
  mkfixrepo
  for round in 5 15; do
    dur=$(cr_dur "$round")
    l_start "$dur"
    snap_ledger
    mt=$(stat -c %y "$K/lock" 2>/dev/null)
    gate check --commit "$S1" --checks "$CHECKS"
    if alive "sleep $dur"; then
      expect_status 1 busy
      expect_ledger_unchanged
      expect_eq "$(stat -c %y "$K/lock" 2>/dev/null)" "$mt" "the mtime of K/lock after check"
      gate_wait A
      expect_status 0 pass
      return 0
    fi
    note "round of $round s: step a ended before the check did; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before the check did, so the lock was never seen held"
}

fx_L03() {
  local round dur snap rel
  mkfixrepo
  for round in 2 10; do
    dur=$(cr_dur "$round")
    l_start "$dur"
    snap=$FX/snap.$round
    rel=${K#"$L"/}
    mkdir -p "$snap/$rel"
    cp "$K/0000.pending.json" "$snap/$rel/" 2>/dev/null
    if alive "sleep $dur" && [ -z "$(find "$K" -maxdepth 1 -name '0001.*' -print -quit)" ]; then
      cr_verify key --ledger "$snap" --tree "$TREE_S1" --base "$B0" --digest "$(digest "$CHECKS")" --env none --repo "$REPO"
      [ "$CR_VRC" = 0 ] && printf '%s\n' "$CR_VOUT" | grep -qx 'ok 0000.pending.json' \
        || fail "the pending record seen while step a ran does not verify (exit $CR_VRC): $(cr_vtail)"
      gate_wait A
      expect_status 0 pass
      expect_file "$K/0001.pass.json"
      return 0
    fi
    note "round of $round s: step a ended before the pending record was copied; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before the pending record could be checked"
}

fx_L04() {
  l_dead
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json
}

fx_L05() {
  local f p
  l_dead
  p=$K/0000.pending.json
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0001.fail.json
  f=$K/0001.fail.json
  expect_eq "$(rget "$f" /reason)" interrupted "/reason"
  expect_eq "$(rget "$f" /failedStep)" null "/failedStep"
  expect_eq "$(rget "$f" /log)" null "/log"
  expect_eq "$(rget "$f" /prev)" "$(rhash "$p")" "/prev"
  expect_eq "$(rget "$f" /runner/sandbox)" "$(rget "$p" /runner/sandbox)" "/runner/sandbox"
  expect_eq "$(rget "$f" /runId)" "$(rget "$p" /runId)" "/runId (spec 8: an interrupted fail carries the dead run's)"
  l_jtrue "$f" 'all(s["result"] == "not-run" for s in r["steps"])' || fail "a step of the interrupted fail is not not-run: $(rget "$f" /steps)"
}

fx_L06() {
  l_dead
  gate run --commit "$S1" --checks "$CHECKS"
  [ "$WORD" != busy ] || fail "the next run is busy after the lock holder died: a lock that survives its holder (spec 6.7)"
  expect_status 1 fail
}

fx_L07() {
  local dur f p
  dur=$(cr_dur 30)
  mkfixrepo
  l_start "$dur"
  kill -TERM "$BG_PID" 2>/dev/null
  wait_until 20 l_ended "$BG_PID" || fail "the gate did not end within 20 s of SIGTERM"
  gate_wait A
  wait_until 5 l_gone "sleep $dur" || fail "5 s after the gate ended a process of step a is alive (spec 6.4: the sandbox dies with the gate)"
  l_records_are 0000.pending.json
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  p=$K/0000.pending.json
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0001.fail.json
  f=$K/0001.fail.json
  expect_eq "$(rget "$f" /reason)" interrupted "/reason"
  expect_eq "$(rget "$f" /failedStep)" null "/failedStep"
  expect_eq "$(rget "$f" /log)" null "/log"
  expect_eq "$(rget "$f" /prev)" "$(rhash "$p")" "/prev"
}

fx_L08() {
  mkfixrepo
  mkchecks 'a false\nb echo ran-b\n'
  l_key "$CHECKS"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0001.fail.json
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  expect_ledger_unchanged
  l_records_are 0000.pending.json 0001.fail.json
}

fx_L09() {
  local lg
  mkfixrepo
  mkchecks 'a true\n'
  l_key "$CHECKS"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  lg=$(sha256_file "$K/0000.log" 2>/dev/null)
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_ledger_unchanged
  expect_eq "$(sha256_file "$K/0000.log" 2>/dev/null)" "$lg" "the sha256 of K/0000.log"
  l_records_are 0000.pending.json 0001.pass.json
}

fx_L10() {
  local n
  mkfixrepo
  mkchecks 'a true\n'
  mkdir -p "$L/check-record-2"
  chmod 555 "$L/check-record-2"
  gate run --commit "$S1" --checks "$CHECKS"
  chmod 755 "$L/check-record-2"
  expect_status 1 error
  n=$(find "$L" -type f -name '*.json' | wc -l)
  expect_eq "$n" 0 "record files under L/"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

fx_L11() {
  local f r
  mkfixrepo
  mkchecks 'a chmod 000 "$(git rev-parse --git-common-dir)/hooks"\n'
  l_key "$CHECKS"
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  chmod -R u+rwX "$PR" 2>/dev/null
  expect_status 1 fail
  [ -z "$(find "$K" -maxdepth 1 -name '*.aborted.json' -print -quit 2>/dev/null)" ] || fail "an aborted record was written (spec 6.9: after the first step started, never aborted)"
  l_records_are 0000.pending.json 0001.fail.json
  f=$K/0001.fail.json
  r=$(rget "$f" /reason)
  case $r in repo-changed|error) ;; *) fail "/reason is '$r', wanted repo-changed or error" ;; esac
  expect_eq "$(rget "$f" /failedStep)" a "/failedStep"
  # an env of its own gives a new key: the key does not depend on the profile
  l_key "$CHECKS" abc123def456
  gate run --commit "$S1" --checks "$CHECKS" --env abc123def456
  chmod -R u+rwX "$PR" 2>/dev/null
  expect_status 1 fail
  f=$K/0001.fail.json
  expect_file "$f"
  expect_eq "$(rget "$f" /reason)" exit "/reason under the sandbox profile"
  expect_eq "$(rget "$f" /failedStep)" a "/failedStep under the sandbox profile"
}

fx_L12() {
  local round dur rc
  mkfixrepo
  for round in 3 10; do
    dur=$(cr_dur "$round")
    l_start "$dur"
    python3 -IB "$CR_DIR/record.py" interrupt "$L" "$KEY" "$K"; rc=$?
    case $rc in 0|3) ;; *) fail "the harness could not plant the fail record (record.py exit $rc)" ;; esac
    if [ "$rc" = 0 ] && alive "sleep $dur"; then
      gate_wait A
      expect_status 1 fail
      l_records_are 0000.pending.json 0001.fail.json
      [ -z "$(find "$K" -name '*.pass.json' -print -quit)" ] || fail "run A wrote a pass record"
      return 0
    fi
    note "round of $round s: step a ended before the fail record was planted; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before the fail record was planted"
}

fx_L13() {
  # only the signer of a dead pending record writes its interrupted fail (spec 6.8)
  local dur; dur=$(cr_dur 30)
  mkfixrepo
  mkbk || fail "mkbk failed"
  mkchecks "a sleep $dur\n"
  K=$(keydir "$(treeof "$SK")" "$BK" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate_bg A run --commit "$SK" --checks "$CHECKS"
  l_wait "$BG_PID" 30 alive "sleep $dur" || { gate_wait A; fail "step a of run A never ran (exit $RC; stderr: $(cr_tail "$ERR"))"; }
  kill -9 "$BG_PID" 2>/dev/null
  gate_wait A
  wait_until 5 l_gone "sleep $dur" || fail "5 s after the gate was killed a process of step a is alive"
  gate run --commit "$SK" --checks "$CHECKS" --key "$KEY2"
  expect_status 1 fail
  l_records_are 0000.pending.json
  gate run --commit "$SK" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0001.fail.json
  expect_eq "$(rget "$K/0001.fail.json" /reason)" interrupted "/reason"
  expect_eq "$(rget "$K/0001.fail.json" /runner/signer)" "$(rget "$K/0000.pending.json" /runner/signer)" "/runner/signer of the interrupted fail"
}

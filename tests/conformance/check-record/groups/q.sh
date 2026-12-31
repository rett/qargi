# shellcheck shell=bash source=../lib.sh
# Group Q of the check-record/1 conformance suite: gc-subjects (spec 6.2, 13.1).
#
# a step to be found sleeps a duration unique to the fixture (cr_dur); Q02 retries with a longer step when the step ended before gc-subjects did

q_running() { local s; s=$(cat "/proc/$1/stat" 2>/dev/null) || return 1; s=${s##*) }; [ "${s%% *}" != Z ]; }
q_gone() { ! alive "$1"; }
# 1 on timeout, or when PID ended and CMD still fails
q_wait() {
  local pid=$1 n=$(( $2 * 20 )); shift 2
  while [ "$n" -gt 0 ]; do
    "$@" && return 0
    q_running "$pid" || { "$@"; return; }
    sleep 0.05; n=$((n - 1))
  done
  return 1
}
# q_refs [PREFIX]: "REFNAME OID" per line, sorted
q_refs() { cr_git -C "$REPO" for-each-ref --format='%(refname) %(objectname)' "${1:-refs/check-record/subject/}" | LC_ALL=C sort; }
q_has_ref() { [ -n "$(q_refs refs/check-record/subject/)" ]; }
# q_gc REMOVED KEPT
q_gc() {
  gate gc-subjects
  expect_status 0 gc-subjects
  expect_eq "$GC_REMOVED" "$1" "removed= of gc-subjects"
  expect_eq "$GC_KEPT" "$2" "kept= of gc-subjects"
}
# starts run A on S1, returns once the step runs; sets CHECKS and K
q_start() {
  mkchecks "a sleep $1\n"
  K=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate_bg A run --commit "$S1" --checks "$CHECKS"
  if ! q_wait "$BG_PID" 30 alive "sleep $1"; then
    gate_wait A
    fail "step a of run A never ran (exit $RC; status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  fi
}
# L04: run A killed with SIGKILL (the gate only) mid-step; sets CHECKS, K, RID and REF
q_dead() {
  local dur; dur=$(cr_dur 30)
  mkfixrepo
  q_start "$dur"
  expect_file "$K/0000.pending.json" "the pending record of run A while its step runs"
  kill -9 "$BG_PID" 2>/dev/null
  gate_wait A
  wait_until 5 q_gone "sleep $dur" || fail "5 s after the gate was killed a process of step a is alive (spec 6.4)"
  RID=$(jget "$K/0000.pending.json" /run_id) || fail "the pending record has no run_id"
  REF=refs/check-record/subject/$RID
  expect_eq "$(q_refs refs/check-record/subject/)" "$REF $S1" "the subject refs left by the killed run (spec 6.2: kept until the run's last record)"
}
# L05: the next run writes the interrupted fail of the dead run
q_interrupted() {
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  expect_file "$K/0001.fail.json"
  expect_eq "$(jget "$K/0001.fail.json" /run_id)" "$RID" "/run_id of the interrupted fail"
}


# Q01: the dead run has an ending record, so its ref is removed
fx_Q01() {
  q_dead
  q_interrupted
  q_gc 1 0
  expect_eq "$(q_refs refs/check-record/subject/)" "" "the subject refs after gc-subjects"
}

# Q02: a live run's ref is kept
fx_Q02() {
  local round dur
  mkfixrepo
  for round in 5 15; do
    dur=$(cr_dur "$round")
    q_start "$dur"
    q_wait "$BG_PID" 10 q_has_ref || fail "run A's subject ref did not appear while its step ran"
    gate gc-subjects
    if alive "sleep $dur"; then
      expect_status 0 gc-subjects
      expect_eq "$GC_REMOVED" 0 "removed= of gc-subjects"
      expect_eq "$GC_KEPT" 1 "kept= of gc-subjects"
      [ "$(q_refs refs/check-record/subject/ | wc -l)" = 1 ] || fail "run A's subject ref was not kept: [$(q_refs refs/check-record/subject/ | tr '\n' ' ')]"
      gate_wait A
      expect_status 0 pass
      expect_eq "$(q_refs refs/check-record/subject/)" "" "the subject refs after run A ended"
      return 0
    fi
    note "round of $round s: step a ended before gc-subjects did; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before gc-subjects did"
}

# Q03: an unresolved dead run's ref is kept
fx_Q03() {
  q_dead
  q_gc 0 1
  expect_eq "$(q_refs refs/check-record/subject/)" "$REF $S1" "the subject refs after gc-subjects"
}

# Q04: an aborted run's ref left by a crash is removed
fx_Q04() {
  local blob k rid
  mkfixrepo
  mkchecks 'a true\n'
  k=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  blob=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "cannot read the blob of s1.txt"
  rm -f "$REPO/.git/objects/${blob:0:2}/${blob:2}"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 error
  expect_file "$k/0001.aborted.json"
  rid=$(jget "$k/0000.pending.json" /run_id) || fail "the pending record has no run_id"
  cr_git -C "$REPO" update-ref "refs/check-record/subject/$rid" "$S1" || fail "cannot re-create the subject ref"
  q_gc 1 0
  expect_eq "$(q_refs refs/check-record/subject/)" "" "the subject refs after gc-subjects"
}

# Q05: compare-and-swap; a moved ref is kept though the tree is the same
fx_Q05() {
  local s1b
  q_dead
  q_interrupted
  s1b=$(mkct "$REPO" "$TREE_S1" 'the same tree, another commit' "$B0") || fail "cannot make S1b"
  cr_git -C "$REPO" update-ref "$REF" "$s1b" "$S1" || fail "cannot move the subject ref"
  q_gc 0 1
  expect_eq "$(q_refs refs/check-record/subject/)" "$REF $s1b" "the subject refs after gc-subjects"
}

# Q06: kept for want of its own run id, not for want of a ledger
fx_Q06() {
  local rid=0123456789abcdef0123456789abcdef
  mkfixrepo
  mkchecks 'a true\n'
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  cr_git -C "$REPO" update-ref "refs/check-record/subject/$rid" "$S1" || fail "cannot make the subject ref"
  q_gc 0 1
  expect_eq "$(q_refs refs/check-record/subject/)" "refs/check-record/subject/$rid $S1" "the subject refs after gc-subjects"
}

# Q07: a malformed name is kept and reported
fx_Q07() {
  mkfixrepo
  cr_git -C "$REPO" update-ref refs/check-record/subject/xyz "$S1" || fail "cannot make the subject ref"
  q_gc 0 1
  expect_eq "$(q_refs refs/check-record/subject/)" "refs/check-record/subject/xyz $S1" "the subject refs after gc-subjects"
  grep -q xyz "$OUT" "$ERR" || fail "gc-subjects does not report the malformed ref (spec 13.1 step 1: keep it and report it)"
}

# Q08: touches no other ref and no file under L/
fx_Q08() {
  local refs_before ledger_before
  q_dead
  q_interrupted
  cr_git -C "$REPO" update-ref refs/heads/side "$B0" &&
  cr_git -C "$REPO" update-ref refs/tags/t0 "$B0" &&
  cr_git -C "$REPO" update-ref "refs/check-record/1/$TREE_S1" "$S1" &&
  cr_git -C "$REPO" update-ref refs/check-record/preview/y "$S1" &&
  cr_git -C "$REPO" update-ref "refs/check-record/subject/fedcba9876543210fedcba9876543210" "$S1" || fail "cannot make the other refs"
  refs_before=$(q_refs refs/ | grep -v "^$REF ")
  ledger_before=$(cd "$L" && find . -type f -printf '%P %s %T@ ' -exec sha256sum {} \; | LC_ALL=C sort)
  q_gc 1 1
  expect_eq "$(q_refs refs/)" "$refs_before" "the refs of the real repository other than the dead run's subject ref"
  expect_eq "$(cd "$L" && find . -type f -printf '%P %s %T@ ' -exec sha256sum {} \; | LC_ALL=C sort)" "$ledger_before" "the files under L/"
}

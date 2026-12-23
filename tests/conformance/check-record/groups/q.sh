# shellcheck shell=bash source=../lib.sh
# Group Q of the check-record/1 conformance suite: gc-subjects (spec 6.2, 13.1; fixtures-plan section 18a). The q_* functions are
# helpers of these fixtures; nothing runs when the file is sourced.
#
# A step whose process the fixture must find sleeps for a duration whose text is unique to the fixture (q_dur), and `alive` scans
# /proc for it. Q02 needs gc-subjects to end while run A's step still sleeps; it checks that afterwards, and when the step had
# already ended the round proves nothing and it tries once more with a longer step (a new key).

# q_dur SECONDS: a sleep duration of about SECONDS whose text is unique to this fixture.
q_dur() { printf '%s.%07d%05d' "$1" "$$" "$RANDOM"; }
# q_running PID: the process exists and is not a zombie.
q_running() { local s; s=$(cat "/proc/$1/stat" 2>/dev/null) || return 1; s=${s##*) }; [ "${s%% *}" != Z ]; }
q_gone() { ! alive "$1"; }
# q_wait PID SECONDS CMD...: poll CMD until it succeeds while the process PID runs; 1 on timeout, or when PID ended and CMD still fails.
q_wait() {
  local pid=$1 n=$(( $2 * 20 )); shift 2
  while [ "$n" -gt 0 ]; do
    "$@" && return 0
    q_running "$pid" || { "$@"; return; }
    sleep 0.05; n=$((n - 1))
  done
  return 1
}
# q_refs [PREFIX]: the refs of the real repository under PREFIX (default the subject refs), "REFNAME OID" per line, sorted.
q_refs() { cr_git -C "$REPO" for-each-ref --format='%(refname) %(objectname)' "${1:-refs/check-record/subject/}" | LC_ALL=C sort; }
q_has_ref() { [ -n "$(q_refs refs/check-record/subject/)" ]; }
# q_gc REMOVED KEPT: run gc-subjects; it exits 0 with the status line "check-record/1 gc-subjects removed=REMOVED kept=KEPT".
q_gc() {
  gate gc-subjects
  expect_status 0 gc-subjects
  expect_eq "$GC_REMOVED" "$1" "removed= of gc-subjects"
  expect_eq "$GC_KEPT" "$2" "kept= of gc-subjects"
}
# q_start DUR: start run A on S1 with the step "a sleep DUR"; return once the step runs. Sets CHECKS and K.
q_start() {
  mkchecks "a sleep $1\n"
  K=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate_bg A run --commit "$S1" --checks "$CHECKS"
  if ! q_wait "$BG_PID" 30 alive "sleep $1"; then
    gate_wait A
    fail "step a of run A never ran (exit $RC; status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  fi
}
# q_dead: L04's setup: run A, killed with SIGKILL (the gate only) while its step runs; its pending record and its subject ref are
# left. Sets CHECKS, K, RID (the run id of the pending record) and REF (its subject ref, which must point at S1).
q_dead() {
  local dur; dur=$(q_dur 30)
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
# q_interrupted: L05: the next run writes the interrupted fail of the dead run, which carries its run_id.
q_interrupted() {
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  expect_file "$K/0001.fail.json"
  expect_eq "$(jget "$K/0001.fail.json" /run_id)" "$RID" "/run_id of the interrupted fail"
}

# ---- the fixtures -------------------------------------------------------------------------------------------------------------

# Q01 interrupted run's ref removed: after L04 and L05 the dead run has an ending record (the interrupted fail with its run_id and
# subject), so gc-subjects removes its ref.
fx_Q01() {
  q_dead
  q_interrupted
  q_gc 1 0
  expect_eq "$(q_refs refs/check-record/subject/)" "" "the subject refs after gc-subjects"
}

# Q02 live run's ref kept: while run A's step runs, its ref has only a pending record, so gc-subjects keeps it; A then passes and
# removes its own ref.
fx_Q02() {
  local round dur
  mkfixrepo
  for round in 5 15; do
    dur=$(q_dur "$round")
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

# Q03 unresolved dead run kept: after L04 only (a pending record, no ending record), gc-subjects keeps the ref.
fx_Q03() {
  q_dead
  q_gc 0 1
  expect_eq "$(q_refs refs/check-record/subject/)" "$REF $S1" "the subject refs after gc-subjects"
}

# Q04 aborted run's ref removed: after N04 (an aborted record), the harness re-creates the run's ref at S1, as a crash between the
# aborted record and the ref's removal would leave it; gc-subjects removes it.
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

# Q05 compare-and-swap: as Q01, but before gc-subjects the ref is moved to S1b, another commit of the same tree; the ending record
# names S1, not S1b, so no record matches the ref's commit and the ref is kept where it is.
fx_Q05() {
  local s1b
  q_dead
  q_interrupted
  s1b=$(mkct "$REPO" "$TREE_S1" 'the same tree, another commit' "$B0") || fail "cannot make S1b"
  cr_git -C "$REPO" update-ref "$REF" "$s1b" "$S1" || fail "cannot move the subject ref"
  q_gc 0 1
  expect_eq "$(q_refs refs/check-record/subject/)" "$REF $s1b" "the subject refs after gc-subjects"
}

# Q06 ref without any record: a subject ref with a run id that no record names is kept. The ledger holds K01's records for the same
# tree and subject (another run id), so the ref is kept for want of its own run id, not for want of a ledger.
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

# Q07 malformed name: refs/check-record/subject/xyz is not a run id; gc-subjects keeps it and reports it (its name is on stdout or
# stderr).
fx_Q07() {
  mkfixrepo
  cr_git -C "$REPO" update-ref refs/check-record/subject/xyz "$S1" || fail "cannot make the subject ref"
  q_gc 0 1
  expect_eq "$(q_refs refs/check-record/subject/)" "refs/check-record/subject/xyz $S1" "the subject refs after gc-subjects"
  grep -q xyz "$OUT" "$ERR" || fail "gc-subjects does not report the malformed ref (spec 13.1 step 1: keep it and report it)"
}

# Q08 touches nothing else: as Q01, with other refs beside the dead run's (a branch, a tag, gate refs of other kinds and a subject ref
# of a run with no record); gc-subjects removes only the dead run's ref, and every other ref and every file under L/ (name, size,
# mtime, content) is unchanged.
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

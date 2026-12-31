# shellcheck shell=bash source=../lib.sh
# Group P of the check-record/1 conformance suite: processes a step leaves behind (spec 6.3, 6.4; fixtures-plan section 6, 5 fixtures).
#
# The leftover of a fixture is a `sleep` with a duration of its own (cr_dur), so that the check "no such process is alive" names this
# step's child and nothing else. Every helper name starts with "p_".
#   p_lines LINE...         write the checks file, one LINE per line, no escape processing
#   p_key                   set D, K and KR (the key directory of S1 under B0, env none)
#   p_jeq FILE PTR WANT     one field of a record file against its wanted value
#   p_records               the record files in the ledger (the .sig files are not listed)
#   p_expect_fail STEP WHY  the call ended in a fail record
#   p_gone STRING           no process whose command line holds STRING is alive (a short grace for the kernel's reaping)

p_lines() { CHECKS=$W/checks; printf '%s\n' "$@" > "$CHECKS"; }
p_key() {
  D=$(digest "$CHECKS") || fail "digest.py failed on the checks file"
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  KR=${K#"$L/check-record-1/"}
}
p_jeq() { expect_eq "$(jget "$1" "$2")" "$3" "$(basename "$1") $2"; }
p_records() { ledger_files | grep -v '\.sig$'; }
p_expect_fail() {
  expect_status 1 fail
  expect_eq "$(p_records | grep -F "$KR/")" "$(printf '%s\n' "$KR/0000.pending.json" "$KR/0001.fail.json")" "the records of the key"
  p_jeq "$K/0001.fail.json" /result fail
  p_jeq "$K/0001.fail.json" /failed_step "$1"
  p_jeq "$K/0001.fail.json" /reason "$2"
}
p_dead() { ! alive "$1"; }
p_gone() { wait_until 3 p_dead "$1" || fail "a process of the step is still alive after the call: $1"; }

# A background child that outlives the step is a leftover: reason left-processes, and the child is killed (spec 6.3).
fx_P01() {
  local d1; d1=$(cr_dur 30)
  mkfixrepo
  p_lines "a sleep $d1 </dev/null >/dev/null 2>&1 &"
  p_key
  gate run --commit "$S1" --checks "$CHECKS"
  p_expect_fail a left-processes
  p_jeq "$K/0001.fail.json" /steps/0/result fail
  p_jeq "$K/0001.fail.json" /steps/0/reason left-processes
  p_gone "sleep $d1"
}

# A child in another process group (job control) is found as well (spec 6.3, 6.4: not by process group alone).
fx_P02() {
  local d1; d1=$(cr_dur 30)
  mkfixrepo
  p_lines "a set -m; sleep $d1 </dev/null >/dev/null 2>&1 &"
  p_key
  gate run --commit "$S1" --checks "$CHECKS"
  p_expect_fail a left-processes
  p_gone "sleep $d1"
}

# The reasons are ordered (spec 6.3): a step that exits non-zero is `exit`, not `left-processes`, but its child is killed all the same.
fx_P03() {
  local d1; d1=$(cr_dur 30)
  mkfixrepo
  p_lines "a sleep $d1 & exit 3"
  p_key
  gate run --commit "$S1" --checks "$CHECKS"
  p_expect_fail a exit
  p_jeq "$K/0001.fail.json" /steps/0/exit 3
  p_gone "sleep $d1"
}

# Not scored: under none a process that leaves the step's session escapes the session check (spec 14). A sandbox with a pid namespace
# contains it (Z11); an implementation with cgroup containment may report left-processes under none as well. The fixture reports what
# it saw. The child sleeps 3 s and ends by itself.
fx_P04() {
  local d1; d1=$(cr_dur 3)
  local why
  fx_unsandboxed
  need_cmds setsid
  mkfixrepo
  p_lines "a setsid -f sleep $d1 </dev/null >/dev/null 2>&1"
  p_key
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  why="exit $RC, word ${WORD:--}, reason $(jget "$K/0001.fail.json" /reason 2>/dev/null || echo -)"
  if alive "sleep $d1"; then why="$why; the escaped child was alive after the call (a known limit of none)"; else why="$why; the escaped child was not alive after the call"; fi
  unscored "$why"
}

# Under none the leftovers are found by session id, not by process group alone (spec 6.4): both P01's child and P02's child, which job
# control moved to a group of its own, are found and killed.
fx_P05() {
  local d1 d2; d1=$(cr_dur 30); d2=$(cr_dur 30)
  fx_unsandboxed
  mkfixrepo
  p_lines "a sleep $d1 </dev/null >/dev/null 2>&1 &"
  p_key
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  p_expect_fail a left-processes
  p_gone "sleep $d1"
  p_lines "a set -m; sleep $d2 </dev/null >/dev/null 2>&1 &"
  p_key
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  p_expect_fail a left-processes
  p_gone "sleep $d2"
}

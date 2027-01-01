# shellcheck shell=bash source=../lib.sh
# Group P of the check-record/1 suite: processes a step leaves behind (spec 6.3, 6.4).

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

fx_P02() {
  local d1; d1=$(cr_dur 30)
  mkfixrepo
  p_lines "a set -m; sleep $d1 </dev/null >/dev/null 2>&1 &"
  p_key
  gate run --commit "$S1" --checks "$CHECKS"
  p_expect_fail a left-processes
  p_gone "sleep $d1"
}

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

# Not scored: under none a process that leaves the step's session escapes the check (spec 14).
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

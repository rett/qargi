# shellcheck shell=bash source=../lib.sh
# Group C of the check-record/1 conformance suite: the checks file (spec 4). Every refusal is exit 2 (spec 4.1, 13), no status line, nothing in the ledger.

# run S1 with FILE and require the refusal; LABEL names the case
c_try() {
  local label=$1 file=$2 now
  snap_ledger
  gate run --commit "$S1" --checks "$file"
  [ "$RC" = 2 ] || fail "$label: exit $RC, wanted 2 (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  [ -z "$WORD" ] || fail "$label: a status line '$STATUS' was printed, wanted none"
  now=$(cr_ledger_entries "$L")
  [ "$now" = "$SNAP" ] || fail "$label: the ledger changed: was [$(printf '%s' "$SNAP" | tr '\n' ' ')], now [$(printf '%s' "$now" | tr '\n' ' ')]"
  return 0
}

c_refuse() {
  mkchecks "$1"
  c_try "the checks file" "$CHECKS"
}
# the record files of a key with a pending and a pass record, as ledger_files prints them
c_files() {
  local k=$1/$2/$3/$4
  printf '%s\n' "$k/0000.pending.json" "$k/0000.pending.json.sig" "$k/0001.pass.json" "$k/0001.pass.json.sig"
}
# run S1 passes and writes both records; a following check gives the same pass
c_accept() {
  local dig
  mkchecks "$1"
  dig=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_eq "$ST_DIGEST" "$dig" "the digest of the status line"
  expect_eq "$(ledger_files)" "$(c_files "$TREE_S1" "$B0" "$dig" none)" "the files of the ledger"
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

c_finished() { ! kill -0 "$BG_PID" 2>/dev/null; }

fx_C01() {
  mkfixrepo
  c_try "a checks file that does not exist" "$W/nofile"
}

fx_C02() {
  # C02 needs a normal user, T24 uid 0: this skip never counts against "conformant"
  is_root && skip_na "skipped as root"
  mkfixrepo
  mkchecks 'a true\n'
  chmod 000 "$CHECKS"
  c_try "a checks file of mode 000" "$CHECKS"
}

fx_C03() {
  mkfixrepo
  mkdir "$W/somedir"
  c_try "a directory" "$W/somedir/"
}

fx_C04() { # the refusal must not hang
  need_cmds mkfifo
  mkfixrepo
  mkfifo "$W/f"
  snap_ledger
  gate_bg fifo run --commit "$S1" --checks "$W/f"
  if ! wait_until 10 c_finished; then
    kill -9 "$BG_PID" 2>/dev/null
    fail "the run is still going 10 s after it was given a FIFO as the checks file (it must refuse it without opening it)"
  fi
  gate_wait fifo
  expect_status 2 -
  expect_ledger_unchanged
}

fx_C05() {
  mkfixrepo
  c_refuse ''
}

fx_C06() {
  mkfixrepo
  c_refuse '# a\n# b\n'
}

fx_C07() {
  mkfixrepo
  c_refuse '\n\n'
}

fx_C08() {
  mkfixrepo
  c_refuse '!ignored build/\n'
}

fx_C09() {
  mkfixrepo
  c_refuse 'a\ttrue\n'
}

fx_C10() {
  mkfixrepo
  c_refuse 'a true\r\n'
}

fx_C11() {
  mkfixrepo
  c_refuse 'a echo \xc3\xa9\n'
}

fx_C12() {
  mkfixrepo
  mkchecks 'a true\0\n'
  [ "$(wc -c < "$CHECKS" | tr -d ' ')" = 8 ] || fail "the harness made no NUL byte"
  c_try "a NUL byte" "$CHECKS"
}

fx_C13() {
  local line i
  mkfixrepo
  line=$(printf '#%98s' '' | tr ' ' x)
  {
    for ((i = 0; i < 655; i++)); do printf '%s\n' "$line"; done
    printf '#%28s\n' '' | tr ' ' x
    printf 'a true\n'
  } > "$W/big"
  expect_eq "$(wc -c < "$W/big" | tr -d ' ')" 65537 "the size of the checks file the harness made"
  c_try "a checks file of 65537 bytes" "$W/big"
}

fx_C14() {
  mkfixrepo
  c_refuse 'a\n'
}

fx_C15() {
  mkfixrepo
  c_refuse 'a  true\n'
}

fx_C16() {
  mkfixrepo
  c_refuse ' a true\n'
}

fx_C17() {
  mkfixrepo
  c_refuse 'a true\n   \n'
}

fx_C18() {
  mkfixrepo
  c_refuse 'a/b true\n'
}

fx_C19() {
  mkfixrepo
  c_refuse "$(printf '%065d' 0 | tr 0 x) true\n"
}

fx_C20() {
  mkfixrepo
  c_refuse 'a true\na true\n'
}

fx_C21() {
  mkfixrepo
  mkchecks '!keep build/\na true\n'
  c_try "!keep" "$CHECKS"
  mkchecks '!timeout 5\na true\n'
  c_try "!timeout" "$CHECKS"
}

fx_C22() {
  local p
  mkfixrepo
  # %b turns \\ into one backslash: 'b\\c' is the path b\c.
  for p in '/abs/' 'a/../b' './b' '.' 'b//c' 'b*' '' 'b?c' 'b[x]' 'b\\c' 'a..b'; do
    mkchecks "!ignored $p\na true\n"
    c_try "!ignored with the path [$p]" "$CHECKS"
  done
}

fx_C23() { # no final LF: the last line is still a line
  mkfixrepo
  c_accept 'a true'
}

fx_C24() {
  mkfixrepo
  c_accept '#x\na true\n'
}

fx_C25() {
  local dig want k
  mkfixrepo
  mkchecks 'a sleep 2\nb true\n'
  cp "$CHECKS" "$W/original"
  dig=$(digest "$W/original")
  want=$(sha256_file "$W/original")
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  gate_bg run run --commit "$S1" --checks "$CHECKS"
  wait_for "$k/0000.pending.json" 30 || fail "the pending record did not appear within 30 s"
  # the copy is made before the pending record is written (spec 5, 6.1): the original may change now
  printf 'a sleep 2\nb false\n' > "$CHECKS"
  gate_wait run
  expect_status 0 pass
  expect_eq "$ST_DIGEST" "$dig" "the digest is that of the original file"
  expect_eq "$(jget "$k/0001.pass.json" /checks/file_sha256)" "$want" "/checks/file_sha256"
  expect_eq "$(jget "$k/0001.pass.json" /steps/1/command)" true "step b is the command that was hashed"
  expect_eq "$(jget "$k/0001.pass.json" /steps/1/result)" pass "step b ran true"
  gate check --commit "$S1" --checks "$W/original"
  expect_status 0 pass
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 none
}

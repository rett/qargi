# shellcheck shell=bash source=../lib.sh
# Group C of the check-record/1 conformance suite: the checks file (spec section 4; fixtures-plan section 2).
# Every refusal is exit 2, no status line and nothing created in the ledger (spec 4.1, 13). The profile is the harness profile fix.

# c_try LABEL FILE: run S1 with the checks file FILE and require the refusal of spec 4.1: exit 2, no status line, and no change in
# the ledger (an absent ledger stays absent). LABEL names the case in a failure message.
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
# c_refuse CONTENT: make a checks file from CONTENT (printf %b) and require its refusal.
c_refuse() {
  mkchecks "$1"
  c_try "the checks file" "$CHECKS"
}
# c_files TREE BASE DIGEST ENV: the record files of a key that holds a pending record and its pass record (with their signatures),
# as ledger_files prints them.
c_files() {
  local k=$1/$2/$3/$4
  printf '%s\n' "$k/0000.pending.json" "$k/0000.pending.json.sig" "$k/0001.pass.json" "$k/0001.pass.json.sig"
}
# c_accept CONTENT: the checks file made from CONTENT is valid: run S1 passes and writes the pending and the pass record under the key
# of S1; a following check gives the same pass.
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

# c_finished: the background gate of gate_bg has ended (its pid is gone).
c_finished() { ! kill -0 "$BG_PID" 2>/dev/null; }

fx_C01() { # missing
  mkfixrepo
  c_try "a checks file that does not exist" "$W/nofile"
}

fx_C02() { # unreadable
  # Rev 3, delta item D6: C02 (needs a normal user) and T24 (needs uid 0) are the one exclusive pair, so this skip never counts against
  # "conformant": skip_na.
  is_root && skip_na "skipped as root"
  mkfixrepo
  mkchecks 'a true\n'
  chmod 000 "$CHECKS"
  c_try "a checks file of mode 000" "$CHECKS"
}

fx_C03() { # a directory
  mkfixrepo
  mkdir "$W/somedir"
  c_try "a directory" "$W/somedir/"
}

fx_C04() { # a FIFO: the refusal must not hang (10 s, inside the 60 s of the fixture)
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

fx_C05() { # empty
  mkfixrepo
  c_refuse ''
}

fx_C06() { # comment-only
  mkfixrepo
  c_refuse '# a\n# b\n'
}

fx_C07() { # blank-only
  mkfixrepo
  c_refuse '\n\n'
}

fx_C08() { # only an !ignored declaration, no step
  mkfixrepo
  c_refuse '!ignored build/\n'
}

fx_C09() { # a TAB byte
  mkfixrepo
  c_refuse 'a\ttrue\n'
}

fx_C10() { # a CR byte
  mkfixrepo
  c_refuse 'a true\r\n'
}

fx_C11() { # a non-ASCII byte (U+00E9 as UTF-8)
  mkfixrepo
  c_refuse 'a echo \xc3\xa9\n'
}

fx_C12() { # a NUL byte
  mkfixrepo
  mkchecks 'a true\0\n'
  [ "$(wc -c < "$CHECKS" | tr -d ' ')" = 8 ] || fail "the harness made no NUL byte"
  c_try "a NUL byte" "$CHECKS"
}

fx_C13() { # larger than 65536 bytes: 65537 bytes in all, valid comment lines and one step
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

fx_C14() { # a step line with no command
  mkfixrepo
  c_refuse 'a\n'
}

fx_C15() { # two spaces: the command would start with a space
  mkfixrepo
  c_refuse 'a  true\n'
}

fx_C16() { # a line that starts with a space
  mkfixrepo
  c_refuse ' a true\n'
}

fx_C17() { # a line of spaces is not blank
  mkfixrepo
  c_refuse 'a true\n   \n'
}

fx_C18() { # a step name with a character outside [A-Za-z0-9._-]
  mkfixrepo
  c_refuse 'a/b true\n'
}

fx_C19() { # a step name of 65 characters
  mkfixrepo
  c_refuse "$(printf '%065d' 0 | tr 0 x) true\n"
}

fx_C20() { # two steps with one name
  mkfixrepo
  c_refuse 'a true\na true\n'
}

fx_C21() { # an unknown directive, and the reserved !timeout (not in this revision)
  mkfixrepo
  mkchecks '!keep build/\na true\n'
  c_try "!keep" "$CHECKS"
  mkchecks '!timeout 5\na true\n'
  c_try "!timeout" "$CHECKS"
}

fx_C22() { # a bad path in !ignored, one checks file each (the seven of the plan, then the other characters of spec 4.2)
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

fx_C24() { # a comment is a # in the first byte
  mkfixrepo
  c_accept '#x\na true\n'
}

fx_C25() { # hash once, run the copy: the original is rewritten while step a runs
  local dig want k
  mkfixrepo
  mkchecks 'a sleep 2\nb true\n'
  cp "$CHECKS" "$W/original"
  dig=$(digest "$W/original")
  want=$(sha256_file "$W/original")
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  gate_bg run run --commit "$S1" --checks "$CHECKS"
  wait_for "$k/0000.pending.json" 30 || fail "the pending record did not appear within 30 s"
  # the copy was made before the pending record was written (spec 5, 6.1): change the original now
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

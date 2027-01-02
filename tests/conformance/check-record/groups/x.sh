# Group X: exit codes and output (spec 13). Exit 2 prints no status line and writes nothing in the ledger.
# shellcheck shell=bash source=../lib.sh

x_usage() {
  [ "$RC" = 2 ] || fail "$1: exit $RC, wanted 2 (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  [ -z "$WORD" ] || fail "$1: a status line '$STATUS' was printed, wanted none"
  return 0
}

x_nochange() {
  local now
  now=$(cr_ledger_entries "$L")
  [ "$now" = "$SNAP" ] || fail "$1: the ledger changed: was [$(printf '%s' "$SNAP" | tr '\n' ' ')], now [$(printf '%s' "$now" | tr '\n' ' ')]"
  return 0
}

fx_X01() {
  fx_unsandboxed
  gate_raw
  expect_status 2 -
}

fx_X02() {
  fx_unsandboxed
  gate_raw frob
  expect_status 2 -
}

fx_X03() {
  mkfixrepo
  mkchecks 'a true\n'
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS" --force
  x_usage "run --force"
  x_nochange "run --force"
}

fx_X04() {
  mkfixrepo
  mkchecks 'a true\n'
  snap_ledger
  gate run --commit "$S1" --checks
  x_usage "run --checks with no value"
  x_nochange "run --checks with no value"
  gate_raw run --repo "$REPO" --commit "$S1" --checks "$CHECKS" --ledger "$L" --key
  x_usage "run --key with no value"
  x_nochange "run --key with no value"
}

fx_X05() {  # implementation-defined, so recorded and not scored
  fx_unsandboxed
  mkfixrepo
  mkchecks 'a true\n'
  # check writes nothing, so a default ledger of the implementation is not touched
  gate_raw check --repo "$REPO" --commit "$S1" --checks "$CHECKS" --private-root "$PR"
  unscored "exit $RC without a ledger (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
}

fx_X06() {
  local o
  mkfixrepo
  mkchecks 'a true\n'
  for o in --force --skip --retry --keep-going --override --ignore-checks --no-sandbox; do
    snap_ledger
    gate run --commit "$S1" --checks "$CHECKS" "$o"
    x_usage "run $o"
    x_nochange "run $o"
    gate check --commit "$S1" --checks "$CHECKS" "$o"
    x_usage "check $o"
    x_nochange "check $o"
    gate gc-subjects "$o"
    x_usage "gc-subjects $o"
    x_nochange "gc-subjects $o"
  done
  return 0
}

fx_X07() {
  local re='^check-record/2 (pass|fail|none) tree=[0-9a-f]{40,64} base=([0-9a-f]{40,64}|root) digest=[0-9a-f]{64} env=[^[:space:]]+$'
  mkfixrepo
  mkchecks 'a true\n' "$W/checks-pass"
  mkchecks 'a false\n' "$W/checks-fail"
  mkchecks 'a echo none\n' "$W/checks-none"
  gate run --commit "$S1" --checks "$W/checks-pass"
  expect_status 0 pass
  [[ $STATUS =~ $re ]] || fail "the status line of a pass does not match the format: '$STATUS'"
  expect_eq "$STATUS" "check-record/2 pass tree=$TREE_S1 base=$B0 digest=$(digest "$W/checks-pass") env=none" "the status line of a pass"
  gate run --commit "$S1" --checks "$W/checks-fail"
  expect_status 1 fail
  [[ $STATUS =~ $re ]] || fail "the status line of a fail does not match the format: '$STATUS'"
  expect_eq "$STATUS" "check-record/2 fail tree=$TREE_S1 base=$B0 digest=$(digest "$W/checks-fail") env=none" "the status line of a fail"
  gate check --commit "$S1" --checks "$W/checks-none"
  expect_status 1 none
  [[ $STATUS =~ $re ]] || fail "the status line of a none does not match the format: '$STATUS'"
  expect_eq "$STATUS" "check-record/2 none tree=$TREE_S1 base=$B0 digest=$(digest "$W/checks-none") env=none" "the status line of a none"
}

fx_X08() {  # check is read-only: a ledger directory that does not exist stays absent
  mkfixrepo
  mkchecks 'a true\n'
  gate check --commit "$S1" --checks "$CHECKS" --ledger "$FX/absent/ledger"
  expect_status 1 none
  expect_no_file "$FX/absent" "the directory of the ledger after check"
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 none
  expect_no_file "$L" "the default ledger of the fixture after check"
}

fx_X09() {
  local blob obj dig k
  mkfixrepo
  mkchecks 'a true\n'
  dig=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  # without the blob that only S1 holds the checkout of the private clone fails, an infrastructure error
  blob=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "cannot name the blob of s1.txt"
  obj=$REPO/.git/objects/${blob:0:2}/${blob:2}
  [ -f "$obj" ] || fail "the blob of s1.txt is not a loose object ($obj)"
  rm -f "$obj"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 error
  expect_eq "$STATUS" "check-record/2 error tree=$TREE_S1 base=$B0 digest=$dig env=none" "the status line of an aborted run"
  expect_file "$k/0000.pending.json" "the pending record"
  expect_file "$k/0001.aborted.json" "the aborted record"
  expect_eq "$(rget "$k/0001.aborted.json" /result)" aborted "/result"
}

fx_X10() {
  mkfixrepo
  mkchecks 'a true\n'
  snap_ledger
  gate check --commit "$S1" --checks "$CHECKS" --sandbox default
  x_usage "check --sandbox default"
  x_nochange "check --sandbox default"
}

fx_X11() {
  fx_unsandboxed
  mkfixrepo
  gate_raw gc-subjects
  x_usage "gc-subjects with no options"
  gate_raw gc-subjects --ledger "$L"
  x_usage "gc-subjects without --repo"
  gate gc-subjects --force
  x_usage "gc-subjects --force"
}

fx_X12() {  # a tree with a gitlink, below the top directory (spec 6.1)
  local idx=$W/gitlink.idx tree s refs left MGR
  mkfixrepo
  mkchecks 'a true\n'
  GIT_INDEX_FILE=$idx cr_git -C "$REPO" read-tree "$S1" &&
    GIT_INDEX_FILE=$idx cr_git -C "$REPO" update-index --add --cacheinfo "160000,$B0,deep/er/sub" &&
    tree=$(GIT_INDEX_FILE=$idx cr_git -C "$REPO" write-tree) &&
    s=$(cr_git -C "$REPO" commit-tree "$tree" -p "$S1" -m 'a submodule') || fail "cannot build the subject with a gitlink"
  cr_git -C "$REPO" update-ref refs/heads/dev "$S1" && cr_git -C "$REPO" update-ref refs/heads/feat "$s" || fail "cannot set the branches"
  refs=$(cr_git -C "$REPO" for-each-ref)
  snap_ledger
  gate run --commit "$s" --checks "$CHECKS"
  x_usage "run on a tree with a gitlink"
  x_nochange "run on a tree with a gitlink"
  MGR=(bash "$CR_DIR/mergers/conforming.sh" --repo "$REPO" --into refs/heads/dev --from refs/heads/feat --marker "$W/marker" --log "$W/merger.log" --expect-commit '{expect-commit}' --expect-base '{expect-base}')
  gate merge --into dev --from feat --checks "$CHECKS" -- "${MGR[@]}"
  x_usage "merge of a tree with a gitlink"
  x_nochange "merge of a tree with a gitlink"
  expect_no_file "$W/marker" "the merger ran (its marker)"
  expect_eq "$(cr_git -C "$REPO" for-each-ref)" "$refs" "the refs of the repository"
  left=$(find "$PR" -mindepth 1 2>/dev/null) || :
  expect_eq "$left" "" "what is left below the private root"
}

fx_X13() {  # a tree with a .check-record entry and no valid trust set (spec 10.3)
  local bad s refs MGR
  mkfixrepo
  mkchecks 'a true\n'
  cr_git -C "$REPO" update-ref refs/heads/dev "$S1" || fail "cannot set dev"
  for bad in '.check-record/allowed_signers=not a signer\n' '.check-record/envs=-' '.check-record/envs=# none\n' '.check-record/allowed_signers=' \
    ".check-record/sandbox_profiles=none $SHA_NONE\n"; do
    s=$(mkc "$REPO" "$S1" 'a broken trust set' "$bad") || fail "cannot build the subject"
    cr_git -C "$REPO" update-ref refs/heads/feat "$s" || fail "cannot set feat"
    refs=$(cr_git -C "$REPO" for-each-ref)
    snap_ledger
    gate run --commit "$s" --checks "$CHECKS"
    x_usage "run on a tree with a broken trust set ($bad)"
    x_nochange "run on a tree with a broken trust set ($bad)"
    MGR=(bash "$CR_DIR/mergers/conforming.sh" --repo "$REPO" --into refs/heads/dev --from refs/heads/feat --marker "$W/marker" --log "$W/merger.log" --expect-commit '{expect-commit}' --expect-base '{expect-base}')
    gate merge --into dev --from feat --checks "$CHECKS" -- "${MGR[@]}"
    x_usage "merge of a tree with a broken trust set ($bad)"
    x_nochange "merge of a tree with a broken trust set ($bad)"
    expect_no_file "$W/marker" "the merger ran (its marker)"
    expect_eq "$(cr_git -C "$REPO" for-each-ref)" "$refs" "the refs of the repository"
  done
  s=$(mkc "$REPO" "$S1" 'another valid trust set' '.check-record/envs=none\n') || fail "cannot build the subject"
  gate run --commit "$s" --checks "$CHECKS"
  expect_status 0 pass
}

fx_X14() {  # a value of --remote has at most 4096 characters (spec 6.1, step 3)
  local pad long
  mkfixrepo
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  printf -v pad '%*s' $((4097 - ${#REM})) ''
  long=${pad// //}$REM
  expect_eq "${#long}" 4097 "the length of the value"
  cr_git -C "$REPO" update-ref refs/heads/dev "$B0" && cr_git -C "$REPO" update-ref refs/heads/feat "$S1" || fail "cannot set the branches"
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS" --remote "$long"
  x_usage "run with a --remote of 4097 characters"
  x_nochange "run with a --remote of 4097 characters"
  gate merge --into dev --from feat --checks "$CHECKS" --remote "$long" -- false '{expect-commit}' '{expect-base}'
  x_usage "merge with a --remote of 4097 characters"
  x_nochange "merge with a --remote of 4097 characters"
  # git adds the names of its files to the path, and the system takes no path above 4095 bytes
  gate run --commit "$S1" --checks "$CHECKS" --remote "${long:97}"
  expect_status 0 pass
}

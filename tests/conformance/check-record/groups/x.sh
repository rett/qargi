# shellcheck shell=bash source=../lib.sh
# Group X of the check-record/1 conformance suite: exit codes and output (spec section 13; fixtures-plan section 18).
# Exit 2 prints no status line and writes nothing in the ledger.

# x_usage LABEL: the last call was a usage error: exit 2 and no status line.
x_usage() {
  [ "$RC" = 2 ] || fail "$1: exit $RC, wanted 2 (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  [ -z "$WORD" ] || fail "$1: a status line '$STATUS' was printed, wanted none"
  return 0
}
# x_nochange LABEL: the ledger is as snap_ledger saw it.
x_nochange() {
  local now
  now=$(cr_ledger_entries "$L")
  [ "$now" = "$SNAP" ] || fail "$1: the ledger changed: was [$(printf '%s' "$SNAP" | tr '\n' ' ')], now [$(printf '%s' "$now" | tr '\n' ' ')]"
  return 0
}

fx_X01() { # no verb
  fx_unsandboxed
  gate_raw
  expect_status 2 -
}

fx_X02() { # an unknown verb
  fx_unsandboxed
  gate_raw frob
  expect_status 2 -
}

fx_X03() { # an unknown option: there is no force option
  mkfixrepo
  mkchecks 'a true\n'
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS" --force
  x_usage "run --force"
  x_nochange "run --force"
}

fx_X04() { # an option without its value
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

fx_X05() { # no ledger: neither --ledger nor GATE_LEDGER (implementation-defined, recorded, not scored)
  fx_unsandboxed
  mkfixrepo
  mkchecks 'a true\n'
  # check writes nothing, so a default ledger of the implementation is not touched
  gate_raw check --repo "$REPO" --commit "$S1" --checks "$CHECKS" --private-root "$PR"
  unscored "exit $RC without a ledger (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
}

fx_X06() { # no override-like option on any verb (spec 1, R4)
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

fx_X07() { # the status line: pass, fail and none
  local re='^check-record/1 (pass|fail|none) tree=[0-9a-f]{40,64} base=([0-9a-f]{40,64}|root) digest=[0-9a-f]{64} env=[^[:space:]]+$'
  mkfixrepo
  mkchecks 'a true\n' "$W/checks-pass"
  mkchecks 'a false\n' "$W/checks-fail"
  mkchecks 'a echo none\n' "$W/checks-none"
  gate run --commit "$S1" --checks "$W/checks-pass"
  expect_status 0 pass
  [[ $STATUS =~ $re ]] || fail "the status line of a pass does not match the format: '$STATUS'"
  expect_eq "$STATUS" "check-record/1 pass tree=$TREE_S1 base=$B0 digest=$(digest "$W/checks-pass") env=none" "the status line of a pass"
  gate run --commit "$S1" --checks "$W/checks-fail"
  expect_status 1 fail
  [[ $STATUS =~ $re ]] || fail "the status line of a fail does not match the format: '$STATUS'"
  expect_eq "$STATUS" "check-record/1 fail tree=$TREE_S1 base=$B0 digest=$(digest "$W/checks-fail") env=none" "the status line of a fail"
  gate check --commit "$S1" --checks "$W/checks-none"
  expect_status 1 none
  [[ $STATUS =~ $re ]] || fail "the status line of a none does not match the format: '$STATUS'"
  expect_eq "$STATUS" "check-record/1 none tree=$TREE_S1 base=$B0 digest=$(digest "$W/checks-none") env=none" "the status line of a none"
}

fx_X08() { # check is read-only: a ledger directory that does not exist stays absent
  mkfixrepo
  mkchecks 'a true\n'
  gate check --commit "$S1" --checks "$CHECKS" --ledger "$FX/absent/ledger"
  expect_status 1 none
  expect_no_file "$FX/absent" "the directory of the ledger after check"
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 none
  expect_no_file "$L" "the default ledger of the fixture after check"
}

fx_X09() { # a run that ends with an aborted record prints the word error
  local blob obj dig k
  mkfixrepo
  mkchecks 'a true\n'
  dig=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  # the blob that only S1 holds is removed from the loose objects: the checkout of the private clone fails (an infrastructure error)
  blob=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "cannot name the blob of s1.txt"
  obj=$REPO/.git/objects/${blob:0:2}/${blob:2}
  [ -f "$obj" ] || fail "the blob of s1.txt is not a loose object ($obj)"
  rm -f "$obj"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 error
  expect_eq "$STATUS" "check-record/1 error tree=$TREE_S1 base=$B0 digest=$dig env=none" "the status line of an aborted run"
  expect_file "$k/0000.pending.json" "the pending record"
  expect_file "$k/0001.aborted.json" "the aborted record"
  expect_eq "$(jget "$k/0001.aborted.json" /result)" aborted "/result"
}

fx_X10() { # check takes no sandbox option
  mkfixrepo
  mkchecks 'a true\n'
  snap_ledger
  gate check --commit "$S1" --checks "$CHECKS" --sandbox default
  x_usage "check --sandbox default"
  x_nochange "check --sandbox default"
}

fx_X11() { # gc-subjects usage: --repo is required, and there is no --force
  fx_unsandboxed
  mkfixrepo
  gate_raw gc-subjects
  x_usage "gc-subjects with no options"
  gate_raw gc-subjects --ledger "$L"
  x_usage "gc-subjects without --repo"
  gate gc-subjects --force
  x_usage "gc-subjects --force"
}

fx_X12() { # ERRATA.md E4 condition 7: a tree with a gitlink (mode 160000), below the top directory, is refused by run and by merge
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

fx_X13() { # ERRATA.md E4 condition 13: a tree with a .check-record entry and no valid trust set is refused by run and by merge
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

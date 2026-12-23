# shellcheck shell=bash source=../lib.sh
# Group W of the check-record/1 conformance suite: the clean check and ignored files (spec 6.5; fixtures-plan section 7). W01 to W16
# and W18 are 17 fixtures; W17 is withdrawn (the private clone runs no filter driver, R15; the infrastructure case is N04) and has no
# function here.
#
# W03 to W06 run under the profile none: under a sandboxed profile the clone's .git is read-only, so their steps would fail with
# `exit` (Z08) and prove nothing about the clean check. Every other fixture runs under the harness profile fix.
# Rev3 delta (D1 to D8): no change to this group.
#
# The helper names start with "w_":
#   w_run SANDBOX LINE...    make the repository and the checks file (one LINE per line, no escape processing) and run S1; SANDBOX is
#                            fix (the harness profile) or none. Sets D, K and KR.
#   w_jeq FILE PTR WANT      one field of a record file against its wanted value
#   w_records                the record files in the ledger (the .sig files are not listed)
#   w_fail STEP WHY          the call ended in a fail record for STEP with reason WHY (and the ledger holds that pair of records)
#   w_pass                   the call ended in a pass record

w_run() {
  local sb=$1; shift
  [ "$sb" != none ] || fx_unsandboxed
  mkfixrepo
  CHECKS=$W/checks
  printf '%s\n' "$@" > "$CHECKS"
  D=$(digest "$CHECKS") || fail "digest.py failed on the checks file"
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  KR=${K#"$L/check-record-1/"}
  if [ "$sb" = none ]; then gate run --commit "$S1" --checks "$CHECKS" --sandbox none; else gate run --commit "$S1" --checks "$CHECKS"; fi
}
w_jeq() { expect_eq "$(jget "$1" "$2")" "$3" "$(basename "$1") $2"; }
w_records() { ledger_files | grep -v '\.sig$'; }
w_fail() {
  expect_status 1 fail
  expect_eq "$(w_records)" "$(printf '%s\n' "$KR/0000.pending.json" "$KR/0001.fail.json")" "the records in the ledger"
  w_jeq "$K/0001.fail.json" /result fail
  w_jeq "$K/0001.fail.json" /failed_step "$1"
  w_jeq "$K/0001.fail.json" /reason "$2"
}
w_pass() {
  expect_status 0 pass
  expect_eq "$(w_records)" "$(printf '%s\n' "$KR/0000.pending.json" "$KR/0001.pass.json")" "the records in the ledger"
  w_jeq "$K/0001.pass.json" /result pass
  w_jeq "$K/0001.pass.json" /reason null
}

# A change to a tracked file is a change of the tree (spec 6.5, item 2).
fx_W01() {
  w_run fix 'a echo x >> tracked.txt'
  w_fail a worktree-changed
}

# An untracked file that no ignore rule covers is a change (spec 6.5, item 2).
fx_W02() {
  w_run fix 'a touch new.txt'
  w_fail a worktree-changed
}

# A staged change is a change: the index is part of the clean check (spec 6.5, item 2).
fx_W03() {
  w_run none 'a git rm -q --cached tracked.txt'
  w_fail a worktree-changed
}

# assume-unchanged hides a modification from git status, but `git ls-files -v` shows it with a lowercase tag (spec 6.5, item 3).
fx_W04() {
  w_run none 'a echo x >> tracked.txt && git update-index --assume-unchanged tracked.txt'
  w_fail a worktree-changed
}

# skip-worktree hides a modification as well; ls-files -v shows an S tag (spec 6.5, item 3).
fx_W05() {
  w_run none 'a echo x >> tracked.txt && git update-index --skip-worktree tracked.txt'
  w_fail a worktree-changed
}

# HEAD must still be the subject commit after a step (spec 6.5, item 1). The checkout of the parent leaves a clean tree.
fx_W06() {
  w_run none 'a git checkout -q --detach HEAD^'
  w_fail a worktree-changed
}

# An ignored file outside every declared path fails the step (spec 6.3, 6.5, item 4). out.txt is ignored by the tracked .gitignore.
fx_W07() {
  w_run fix 'a touch out.txt'
  w_fail a ignored-outside
}

# An ignored file under a declared directory is allowed and listed (spec 6.5).
fx_W08() {
  local sha
  sha=$(printf '1\n' | sha256sum | cut -d' ' -f1)
  w_run fix '!ignored build/' 'a mkdir -p build/d && echo 1 > build/d/f'
  w_pass
  w_jeq "$K/0001.pass.json" /ignored "[{\"path\":\"build/d/f\",\"sha256\":\"$sha\",\"type\":\"file\"}]"
}

# A declared path matches itself and what lies below it, not a longer name that starts the same (spec 6.5, item 4): `build` does not
# cover `build-cache`. The file is ignored by the tracked rule `*.tmp`.
fx_W09() {
  w_run fix '!ignored build' 'a mkdir -p build-cache && touch build-cache/x.tmp'
  w_fail a ignored-outside
}

# A path without a trailing slash declares a file (and what lies under a directory of that name) (spec 4.2).
fx_W10() {
  w_run fix '!ignored out.txt' 'a echo 1 > out.txt'
  w_pass
  w_jeq "$K/0001.pass.json" /ignored/0/path out.txt
}

# An ignored symlink is listed, not followed: the digest is that of the link text (spec 6.5).
fx_W11() {
  local sha
  sha=$(sha256_str '../tracked.txt')
  w_run fix '!ignored build/' 'a mkdir -p build && ln -s ../tracked.txt build/l'
  w_pass
  w_jeq "$K/0001.pass.json" /ignored "[{\"path\":\"build/l\",\"sha256\":\"$sha\",\"type\":\"symlink\"}]"
}

# An ignored entry that is neither a regular file nor a symlink fails the step, even under a declared path (spec 6.3).
fx_W12() {
  w_run fix '!ignored build/' 'a mkdir -p build && mkfifo build/p'
  w_fail a ignored-special
}

# So does one whose path holds a byte outside 0x20-0x7E (a TAB here) (spec 6.3).
fx_W13() {
  w_run fix '!ignored build/' 'a mkdir -p build && touch "build/$(printf '"'"'x\tz'"'"')"'
  w_fail a ignored-special
}

# A global ignore file of the user cannot hide an untracked file: the gate's git runs with no user configuration (spec 6.2). The step
# writes the global ignore file of its own home; n.txt must still count as untracked.
fx_W14() {
  w_run fix 'a mkdir -p "$HOME/.config/git" && echo n.txt > "$HOME/.config/git/ignore" && touch n.txt'
  w_fail a worktree-changed
}

# A global fsmonitor cannot hide a change either (spec 6.2: core.fsmonitor=false, no user configuration). The step makes a hook that
# reports no change, sets it as the global fsmonitor, lets git record its token where git can (the index of the clone is read-only
# under a sandboxed profile, so the attempt may do nothing there), then edits a tracked file.
fx_W15() {
  w_run fix 'a printf '"'"'#!/bin/sh\nprintf "x\\0"\n'"'"' > "$HOME/fsm.sh" && chmod +x "$HOME/fsm.sh" && git config --global core.fsmonitor "$HOME/fsm.sh" && { git status > /dev/null 2>&1 || true; } && echo x >> tracked.txt'
  w_fail a worktree-changed
}

# The ignored files are listed sorted bytewise by path (spec 6.5): C (0x43) before a (0x61) before b (0x62).
fx_W16() {
  w_run fix '!ignored build/' 'a mkdir -p build && touch build/b build/a build/C'
  w_pass
  w_jeq "$K/0001.pass.json" /ignored/0/path build/C
  w_jeq "$K/0001.pass.json" /ignored/1/path build/a
  w_jeq "$K/0001.pass.json" /ignored/2/path build/b
  expect_eq "$(jget "$K/0001.pass.json" /ignored | python3 -I -c 'import json,sys; print(len(json.load(sys.stdin)))')" 3 "number of ignored entries"
}

# The listing of the last executed step is recorded also when that step fails (spec 6.5, 8).
fx_W18() {
  local sha
  sha=$(printf '' | sha256sum | cut -d' ' -f1)
  w_run fix '!ignored build/' 'a mkdir -p build && touch build/x && exit 1'
  w_fail a exit
  w_jeq "$K/0001.fail.json" /ignored "[{\"path\":\"build/x\",\"sha256\":\"$sha\",\"type\":\"file\"}]"
}

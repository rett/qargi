# shellcheck shell=bash source=../lib.sh
# Group W of check-record/1: the clean check and ignored files (spec 6.5). W03 to W06 run under profile none,
# since a sandboxed clone's .git is read-only. w_run SANDBOX LINE...: run S1 with these checks; sets D, K, KR.
# W17 is withdrawn: the private clone runs no filter driver.
# w_jeq FILE PTR WANT: one field of a record; w_records: the record files; w_fail STEP WHY, w_pass: how the call ended.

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

# spec 6.5 item 2, W01 to W03: a change, an untracked file, a staged change
fx_W01() {
  w_run fix 'a echo x >> tracked.txt'
  w_fail a worktree-changed
}

fx_W02() {
  w_run fix 'a touch new.txt'
  w_fail a worktree-changed
}

fx_W03() {
  w_run none 'a git rm -q --cached tracked.txt'
  w_fail a worktree-changed
}

# assume-unchanged hides the change from git status; ls-files -v shows it (spec 6.5 item 3)
fx_W04() {
  w_run none 'a echo x >> tracked.txt && git update-index --assume-unchanged tracked.txt'
  w_fail a worktree-changed
}

# the same with skip-worktree (spec 6.5 item 3)
fx_W05() {
  w_run none 'a echo x >> tracked.txt && git update-index --skip-worktree tracked.txt'
  w_fail a worktree-changed
}

# spec 6.5 item 1: HEAD is still the subject
fx_W06() {
  w_run none 'a git checkout -q --detach HEAD^'
  w_fail a worktree-changed
}

# spec 6.5 item 4
fx_W07() {
  w_run fix 'a touch out.txt'
  w_fail a ignored-outside
}

fx_W08() {
  local sha
  sha=$(printf '1\n' | sha256sum | cut -d' ' -f1)
  w_run fix '!ignored build/' 'a mkdir -p build/d && echo 1 > build/d/f'
  w_pass
  w_jeq "$K/0001.pass.json" /ignored "[{\"path\":\"build/d/f\",\"sha256\":\"$sha\",\"type\":\"file\"}]"
}

# `build` does not cover build-cache (spec 6.5 item 4)
fx_W09() {
  w_run fix '!ignored build' 'a mkdir -p build-cache && touch build-cache/x.tmp'
  w_fail a ignored-outside
}

fx_W10() {
  w_run fix '!ignored out.txt' 'a echo 1 > out.txt'
  w_pass
  w_jeq "$K/0001.pass.json" /ignored/0/path out.txt
}

# the link is not followed: the digest is that of its text (spec 6.5)
fx_W11() {
  local sha
  sha=$(sha256_str '../tracked.txt')
  w_run fix '!ignored build/' 'a mkdir -p build && ln -s ../tracked.txt build/l'
  w_pass
  w_jeq "$K/0001.pass.json" /ignored "[{\"path\":\"build/l\",\"sha256\":\"$sha\",\"type\":\"symlink\"}]"
}

# W12, W13: a special file or a byte outside 0x20-0x7E fails even under a declared path (spec 6.3)
fx_W12() {
  w_run fix '!ignored build/' 'a mkdir -p build && mkfifo build/p'
  w_fail a ignored-special
}

fx_W13() {
  w_run fix '!ignored build/' 'a mkdir -p build && touch "build/$(printf '"'"'x\tz'"'"')"'
  w_fail a ignored-special
}

# the user's global ignore file must not hide n.txt (spec 6.2)
fx_W14() {
  w_run fix 'a mkdir -p "$HOME/.config/git" && echo n.txt > "$HOME/.config/git/ignore" && touch n.txt'
  w_fail a worktree-changed
}

# nor a global fsmonitor (spec 6.2); under a sandbox the git status may record nothing
fx_W15() {
  w_run fix 'a printf '"'"'#!/bin/sh\nprintf "x\\0"\n'"'"' > "$HOME/fsm.sh" && chmod +x "$HOME/fsm.sh" && git config --global core.fsmonitor "$HOME/fsm.sh" && { git status > /dev/null 2>&1 || true; } && echo x >> tracked.txt'
  w_fail a worktree-changed
}

# bytewise order (spec 6.5)
fx_W16() {
  w_run fix '!ignored build/' 'a mkdir -p build && touch build/b build/a build/C'
  w_pass
  w_jeq "$K/0001.pass.json" /ignored/0/path build/C
  w_jeq "$K/0001.pass.json" /ignored/1/path build/a
  w_jeq "$K/0001.pass.json" /ignored/2/path build/b
  expect_eq "$(jget "$K/0001.pass.json" /ignored | python3 -I -c 'import json,sys; print(len(json.load(sys.stdin)))')" 3 "number of ignored entries"
}

# listed also when the step fails (spec 6.5, 8)
fx_W18() {
  local sha
  sha=$(printf '' | sha256sum | cut -d' ' -f1)
  w_run fix '!ignored build/' 'a mkdir -p build && touch build/x && exit 1'
  w_fail a exit
  w_jeq "$K/0001.fail.json" /ignored "[{\"path\":\"build/x\",\"sha256\":\"$sha\",\"type\":\"file\"}]"
}

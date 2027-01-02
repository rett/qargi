# Group R: run semantics (spec 6.1 to 6.3). A fixture that names no sandbox runs under the harness profile fix.
# r_bg NAME ARGS... starts a call with exactly ARGS and the environment pairs of the array R_ENV, which the caller sets.
# shellcheck shell=bash source=../lib.sh

r_lines() { CHECKS=$W/checks; printf '%s\n' "$@" > "$CHECKS"; }
r_key() {
  D=$(digest "$CHECKS") || fail "digest.py failed on the checks file"
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  KR=${K#"$L/check-record-2/"}
}
r_jeq() { expect_eq "$(rget "$1" "$2")" "$3" "$(basename "$1") $2"; }
r_records() { ledger_files; }
r_expect_fail() {
  expect_status 1 fail
  expect_eq "$ST_TREE" "$TREE_S1" "status line tree"
  expect_eq "$ST_BASE" "$B0" "status line base"
  expect_eq "$ST_DIGEST" "$D" "status line digest"
  expect_eq "$ST_ENV" none "status line env"
  expect_eq "$(r_records)" "$(printf '%s\n' "$KR/0000.pending.json" "$KR/0001.fail.json")" "the records in the ledger"
  r_jeq "$K/0001.fail.json" /result fail
  r_jeq "$K/0001.fail.json" /failedStep "$1"
  r_jeq "$K/0001.fail.json" /reason "$2"
}
r_expect_pass() {
  expect_status 0 pass
  expect_eq "$ST_TREE" "$TREE_S1" "status line tree"
  expect_eq "$ST_BASE" "$B0" "status line base"
  expect_eq "$ST_DIGEST" "$D" "status line digest"
  expect_eq "$ST_ENV" none "status line env"
  expect_eq "$(r_records)" "$(printf '%s\n' "$KR/0000.pending.json" "$KR/0001.pass.json")" "the records in the ledger"
  r_jeq "$K/0001.pass.json" /result pass
  r_jeq "$K/0001.pass.json" /failedStep null
  r_jeq "$K/0001.pass.json" /reason null
}
r_after() {
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status "$2" "$1"
}
# the names a step may see, sorted bytewise
r_names() {
  printf '%s\n' PATH HOME TMPDIR GATE_COMMIT GATE_TREE GATE_BASE GATE_FROM GATE_PINS GATE_ENV GATE_STEP "$@" | LC_ALL=C sort | tr '\n' ' '
}
r_bg() {
  local name=$1; shift
  cr_impl_env
  need_ns
  ( exec env -u GIT_CONFIG_GLOBAL -u GIT_CONFIG_NOSYSTEM -u GATE_OTHER_IMPL -u GATE_IMPL "${R_ENV[@]}" "${IMPL[@]}" "$@" >"$FX/bg.$name.out" 2>"$FX/bg.$name.err" </dev/null ) &
  BG_PID=$!
  echo "$BG_PID" > "$FX/bg.$name.pid"
}

r_refs() { cr_git -C "$REPO" for-each-ref --format='%(refname) %(objectname)' refs/check-record/subject/; }

r_has_clone() { [ -n "$(find "$1" -maxdepth 4 -name .git 2>/dev/null | head -n 1)" ]; }

r_subdirs() { find "$1" -mindepth 1 -maxdepth 1 -type d | LC_ALL=C sort; }

# the steps after a failing one are not-run and leave no output in the log
fx_R01() {
  mkfixrepo
  r_lines 'a false' 'b echo ran-b'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_fail a exit
  r_jeq "$K/0001.fail.json" /steps/0/result fail
  r_jeq "$K/0001.fail.json" /steps/0/exit 1
  r_jeq "$K/0001.fail.json" /steps/1/result not-run
  expect_file "$K/0000.log" "the log of the run"
  ! grep -q ran-b "$K/0000.log" || fail "step b ran: its output is in the log"
  r_after fail 1
}

# errexit
fx_R02() {
  mkfixrepo
  r_lines 'a false; true'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_fail a exit
  r_after fail 1
}

# pipefail
fx_R03() {
  need_cmds bash
  mkfixrepo
  r_lines 'a false | cat'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_fail a exit
  r_jeq "$K/0001.fail.json" /runner/shell 'bash -e -o pipefail -c'
  r_after fail 1
}

fx_R04() {
  local shell='sh -e -c'
  command -v bash >/dev/null 2>&1 && shell='bash -e -o pipefail -c'
  mkfixrepo
  r_lines 'a true'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  r_jeq "$K/0001.pass.json" /runner/shell "$shell"
  r_jeq "$K/0000.pending.json" /runner/shell "$shell"
  r_after pass 0
}

fx_R05() {
  mkfixrepo
  r_lines 'd test -z "$(git symbolic-ref -q HEAD)" && test "$(git rev-parse HEAD)" = "$GATE_COMMIT" && test "$(git rev-parse HEAD^{tree})" = "$GATE_TREE" && test -f s1.txt'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  r_after pass 0
}

fx_R06() {
  mkfixrepo
  r_lines 'i test ! -t 0 && test "$(cat)" = ""'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  r_after pass 0
}

# GIT_*, GATE_LEDGER, SSH_AUTH_SOCK, LD_PRELOAD and the other variables of the caller never reach a step
fx_R07() {
  local names
  need_ns
  mkfixrepo
  names=$(r_names "${FIX_NAMES[@]}")
  r_lines 'e env > "$TMPDIR/env"' \
    "f test \"\$(grep -o '^[A-Za-z_][A-Za-z0-9_]*=' \"\$TMPDIR/env\" | tr -d = | grep -v -x -e PWD -e OLDPWD -e SHLVL -e _ | LC_ALL=C sort | tr '\\n' ' ')\" = \"$names\" && test \"\$HOME\" != \"$HOME\" && test \"\$TMPDIR\" != \"$TMPDIR\""
  r_key
  export GIT_DIR=/x GIT_TRACE=1 GATE_LEDGER=/x CHECK_RECORD_KEY=/x SSH_AUTH_SOCK=/x FOO=1 LD_PRELOAD=/nonexistent.so LANG=xx
  gate run --commit "$S1" --checks "$CHECKS"
  unset GIT_DIR GIT_TRACE GATE_LEDGER CHECK_RECORD_KEY SSH_AUTH_SOCK FOO LD_PRELOAD
  LANG=C
  r_expect_pass
  r_after pass 0
}

fx_R07b() {
  local names
  fx_unsandboxed
  mkfixrepo
  names=$(r_names)
  r_lines 'e env > "$TMPDIR/env"' \
    "f test \"\$(grep -o '^[A-Za-z_][A-Za-z0-9_]*=' \"\$TMPDIR/env\" | tr -d = | grep -v -x -e PWD -e OLDPWD -e SHLVL -e _ | LC_ALL=C sort | tr '\\n' ' ')\" = \"$names\" && test \"\$HOME\" != \"$HOME\" && test \"\$TMPDIR\" != \"$TMPDIR\""
  r_key
  export GIT_DIR=/x GIT_TRACE=1 GATE_LEDGER=/x CHECK_RECORD_KEY=/x SSH_AUTH_SOCK=/x FOO=1 LD_PRELOAD=/nonexistent.so LANG=xx
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  unset GIT_DIR GIT_TRACE GATE_LEDGER CHECK_RECORD_KEY SSH_AUTH_SOCK FOO LD_PRELOAD
  LANG=C
  r_expect_pass
  r_after pass 0
}

# S1 has one parent, so GATE_FROM is set and empty
fx_R08() {
  mkfixrepo
  r_lines "v test \"\$GATE_COMMIT\" = $S1 && test \"\$GATE_TREE\" = $TREE_S1 && test \"\$GATE_BASE\" = $B0 && test \"\${GATE_FROM-unset}\" = '' && test \"\$GATE_ENV\" = none && test \"\$GATE_STEP\" = v && case \"\$GATE_PINS\" in /?*) true;; *) false;; esac"
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  r_after pass 0
}

# no hook of the real repository runs, for the subject ref (reference-transaction) and the clone (post-checkout) included
fx_R09() {
  local h
  mkfixrepo
  mkdir -p "$REPO/.git/hooks"
  for h in post-checkout reference-transaction post-merge; do
    printf '#!/bin/sh\necho "%s" >> "%s/hooked"\n' "$h" "$FIX_HOME" > "$REPO/.git/hooks/$h"
    chmod 755 "$REPO/.git/hooks/$h"
  done
  r_lines 'a true'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  expect_no_file "$FIX_HOME/hooked" "the file a hook of the real repository writes"
  r_after pass 0
}

# one clone serves every step: an ignored file under a declared path carries over
fx_R10() {
  local sha
  mkfixrepo
  sha=$(printf '1\n' | sha256sum | cut -d' ' -f1)
  r_lines '!ignored build/' 'b mkdir -p build && echo 1 > build/x' 't test -f build/x'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  r_jeq "$K/0001.pass.json" /ignored "[{\"path\":\"build/x\",\"sha256\":\"$sha\",\"type\":\"file\"}]"
  r_after pass 0
}

fx_R11() {
  [ "$FIX_HARNESS_PID" -gt 100 ] || skip "the harness pid $FIX_HARNESS_PID is not above 100, so it could be a pid inside the namespace"
  mkfixrepo
  r_lines 's test ! -e "/proc/$FIX_HARNESS_PID"'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  r_after pass 0
}

# the shell leads the session, or its parent does
fx_R11b() {
  local sid
  fx_unsandboxed
  need_cmds ps
  mkfixrepo
  sid=$(ps -o sid= -p $$ | tr -d ' ')
  [ -n "$sid" ] || skip "ps does not report the session id"
  r_lines "s test \"\$(ps -o sid= -p \$\$ | tr -d ' ')\" != $sid && { test \"\$(ps -o sid= -p \$\$ | tr -d ' ')\" = \"\$\$\" || test \"\$(ps -o sid= -p \$\$ | tr -d ' ')\" = \"\$(ps -o sid= -p \$PPID | tr -d ' ')\"; }"
  r_key
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  r_expect_pass
  r_after pass 0
}

# the private root is empty, and the real repository has no extra worktree and no subject ref
fx_R12() {
  mkfixrepo
  r_lines 'a true'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  expect_eq "$(ls -A "$PR")" "" "the private root after the call"
  expect_eq "$(cr_git -C "$REPO" worktree list --porcelain | grep -c '^worktree ')" 1 "worktrees of the real repository"
  expect_eq "$(r_refs)" "" "subject refs of the real repository"
  r_after pass 0
}

# a clone with its own .git directory, never a worktree of the real repository
fx_R13() {
  mkfixrepo
  r_lines 'r test -d .git && test ! -f .git && test "$(git rev-parse --git-common-dir)" = .git'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  r_after pass 0
}

fx_R14() {
  mkfixrepo
  r_lines 'r test "$(git rev-parse refs/check-record/subject)" = "$GATE_COMMIT"'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  r_after pass 0
}

# first the fixture proves that the filter does run in the real repository
fx_R15() {
  mkfixrepo
  mkdir -p "$REPO/.git/info"
  printf '[filter "x"]\n\tsmudge = "cat; echo smudged > %s/smudged"\n' "$FIX_HOME" >> "$REPO/.git/config"
  printf 'tracked.txt filter=x\n' > "$REPO/.git/info/attributes"
  rm -f "$REPO/tracked.txt"
  cr_git -C "$REPO" checkout -q -- tracked.txt || fail "setup: git cannot check out tracked.txt"
  [ -e "$FIX_HOME/smudged" ] || fail "setup: the filter driver does not run in the real repository, so the fixture would prove nothing"
  rm -f "$FIX_HOME/smudged"
  r_lines 'a true'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  r_expect_pass
  expect_no_file "$FIX_HOME/smudged" "the file the filter driver writes"
  r_after pass 0
}

# one subject ref from before the pending record until the last record, so that a prune cannot take the subject
fx_R16() {
  local refs name
  mkfixrepo
  r_lines 'a sleep 3'
  r_key
  gate_bg run1 run --commit "$S1" --checks "$CHECKS"
  wait_for "$K/0000.pending.json" 30 || fail "the pending record did not appear"
  refs=$(r_refs)
  kill -0 "$BG_PID" 2>/dev/null || fail "the run ended before the subject ref could be looked at"
  expect_eq "$(printf '%s\n' "$refs" | grep -c .)" 1 "subject refs in the real repository during the run"
  name=${refs%% *}
  [[ $name =~ ^refs/check-record/subject/[0-9a-f]{32}$ ]] || fail "the subject ref '$name' is not named with 32 lowercase hex"
  expect_eq "${refs#* }" "$S1" "the commit the subject ref points at"
  r_jeq "$K/0000.pending.json" /runId "${name##*/}"
  gate_wait run1
  r_expect_pass
  expect_eq "$(r_refs)" "" "subject refs in the real repository after the call"
  r_after pass 0
}

# the subject U is on no ref, and its blob is new
fx_R17() {
  local u tree_u
  mkfixrepo
  u=$(mkc "$REPO" "$B0" 'subject on no ref' 'new.txt=new blob\n') || fail "cannot make the subject commit"
  tree_u=$(treeof "$u")
  r_lines 'a sleep 3' 'b git cat-file -e "$GATE_COMMIT:new.txt"'
  r_key
  K=$(keydir "$tree_u" "$B0" "$D" none)
  gate_bg run1 run --commit "$u" --checks "$CHECKS"
  wait_for "$K/0000.pending.json" 30 || fail "the pending record did not appear"
  cr_git -C "$REPO" reflog expire --expire=now --expire-unreachable=now --all || fail "reflog expire failed"
  cr_git -C "$REPO" gc -q --prune=now || fail "git gc failed"
  gate_wait run1
  expect_status 0 pass
  r_jeq "$K/0001.pass.json" /key/tree "$tree_u"
  expect_eq "$(rcommit "$K/0001.pass.json")" "$u" "the subject commit of 0001.pass.json"
  expect_eq "$(r_refs)" "" "subject refs in the real repository after the call"
  gate check --commit "$u" --checks "$CHECKS"
  expect_status 0 pass
}

# a loose blob of S1 is gone, so the checkout fails before the first step
fx_R18() {
  local blob
  mkfixrepo
  blob=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "cannot read the blob of s1.txt"
  rm -f "$REPO/.git/objects/${blob:0:2}/${blob:2}"
  expect_no_file "$REPO/.git/objects/${blob:0:2}/${blob:2}" "the removed blob"
  r_lines 'a true'
  r_key
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 error
  expect_eq "$(r_refs)" "" "subject refs in the real repository after the call"
  r_after none 1
}

# the gate ignores refs/check-record/** and leaves the refs it did not make alone
fx_R19() {
  local other=0123456789abcdef0123456789abcdef
  mkfixrepo
  r_lines 'a sleep 3'
  r_key
  gate_bg run1 run --commit "$S1" --checks "$CHECKS"
  wait_for "$K/0000.pending.json" 30 || fail "the pending record did not appear"
  cr_git -C "$REPO" update-ref refs/check-record/2/x "$B0" || fail "cannot make refs/check-record/2/x"
  cr_git -C "$REPO" update-ref "refs/check-record/subject/$other" "$S1" || fail "cannot make a subject ref"
  cr_git -C "$REPO" update-ref refs/check-record/preview/y "$B0" || fail "cannot make refs/check-record/preview/y"
  gate_wait run1
  r_expect_pass
  expect_eq "$(cr_git -C "$REPO" rev-parse refs/check-record/2/x)" "$B0" "refs/check-record/2/x"
  expect_eq "$(cr_git -C "$REPO" rev-parse "refs/check-record/subject/$other")" "$S1" "the harness's subject ref"
  expect_eq "$(cr_git -C "$REPO" rev-parse refs/check-record/preview/y)" "$B0" "refs/check-record/preview/y"
  r_after pass 0
}

# CHECK_RECORD_TMP names a decoy: the option wins
fx_R20() {
  local pr2=$FX/pr2 pr3=$FX/pr3 before d
  local -a R_ENV=("CHECK_RECORD_TMP=$FX/pr3")
  mkfixrepo
  mkdir -p "$pr2" "$pr3" "$L"
  r_lines 'a sleep 2'
  r_key
  before=$(r_subdirs "$FX")
  r_bg run1 run --repo "$REPO" --ledger "$L" --key "$KEY" --profiles "$P" --sandbox fix --private-root "$pr2" --commit "$S1" --checks "$CHECKS"
  wait_until 30 r_has_clone "$pr2" || fail "no private clone appeared in the private root"
  kill -0 "$BG_PID" 2>/dev/null || fail "the run ended before the private root could be looked at"
  expect_eq "$(ls -A "$pr2" | wc -l | tr -d ' ')" 1 "entries in the private root while the step runs"
  d=$(r_subdirs "$pr2")
  expect_eq "$(stat -c %a "$d")" 700 "mode of the private directory"
  expect_eq "$(ls -A "$PR")" "" "the default private root during the run"
  expect_eq "$(ls -A "$pr3")" "" "the directory CHECK_RECORD_TMP names during the run"
  expect_eq "$(r_subdirs "$FX")" "$before" "directories in TMPDIR during the run"
  gate_wait run1
  r_expect_pass
  expect_eq "$(ls -A "$pr2")" "" "the private root after the call"
  expect_eq "$(ls -A "$pr3")" "" "the directory CHECK_RECORD_TMP names after the call"
  r_after pass 0
}

fx_R21() {
  local pr2=$FX/pr2 before d
  local -a R_ENV=("CHECK_RECORD_TMP=$FX/pr2")
  mkfixrepo
  mkdir -p "$pr2" "$L"
  r_lines 'a sleep 2'
  r_key
  before=$(r_subdirs "$FX")
  r_bg run1 run --repo "$REPO" --ledger "$L" --key "$KEY" --profiles "$P" --sandbox fix --commit "$S1" --checks "$CHECKS"
  wait_until 30 r_has_clone "$pr2" || fail "no private clone appeared in the private root"
  kill -0 "$BG_PID" 2>/dev/null || fail "the run ended before the private root could be looked at"
  expect_eq "$(ls -A "$pr2" | wc -l | tr -d ' ')" 1 "entries in the private root while the step runs"
  d=$(r_subdirs "$pr2")
  expect_eq "$(stat -c %a "$d")" 700 "mode of the private directory"
  expect_eq "$(ls -A "$PR")" "" "the harness's private root during the run"
  expect_eq "$(r_subdirs "$FX")" "$before" "directories in TMPDIR during the run"
  gate_wait run1
  r_expect_pass
  expect_eq "$(ls -A "$pr2")" "" "the private root after the call"
  r_after pass 0
}

# the last call named this entry of PATH on stderr, in whatever words; an empty one has no name
r_entry_named() {
  local re
  re=$(printf '%s' "$1" | sed 's/[][\\.*^$+?(){}|]/\\&/g')
  { [ -s "$ERR" ] && { [ -z "$1" ] || grep -qE "(^|[^[:alnum:]_./-])$re([^[:alnum:]_./-]|\\.?\$|\\.[[:space:]])" "$ERR"; }; } || fail "stderr does not name the PATH entry '$1': $(cr_tail "$ERR")"
}

# S2 holds an executable `bash` that exits 0: such an entry of PATH would let the tree supply the shell (E4 condition 9)
fx_R22() {
  local e s2 blob t impl=$GATE_IMPL idx=$W/r22.idx
  mkfixrepo
  r_lines 'a false'
  blob=$(printf '#!/bin/sh\nexit 0\n' | cr_git -C "$REPO" hash-object -w --stdin) &&
    GIT_INDEX_FILE=$idx cr_git -C "$REPO" read-tree "$S1" &&
    GIT_INDEX_FILE=$idx cr_git -C "$REPO" update-index --add --cacheinfo "100755,$blob,bash" --cacheinfo "100755,$blob,bin/bash" &&
    t=$(GIT_INDEX_FILE=$idx cr_git -C "$REPO" write-tree) &&
    s2=$(cr_git -C "$REPO" commit-tree "$t" -p "$S1" -m 'a tree with a bash of its own') || fail "cannot build the subject"
  cr_git -C "$REPO" update-ref refs/heads/dev "$S1" && cr_git -C "$REPO" update-ref refs/heads/feat "$s2" || fail "cannot set the branches"
  snap_ledger
  for e in ":$PATH" ".:$PATH" "bin:$PATH" "/proc/self/cwd:$PATH" "//proc/self/cwd/bin:$PATH"; do
    GATE_IMPL="env PATH=$e $impl"
    gate run --commit "$s2" --checks "$CHECKS"
    expect_status 2 -
    expect_ledger_unchanged
    r_entry_named "${e%%:*}"
  done
  for e in "$PATH:" "${PATH%%:*}::$PATH"; do
    GATE_IMPL="env PATH=$e $impl"
    gate run --commit "$s2" --checks "$CHECKS"
    expect_status 2 -
  done
  GATE_IMPL="env PATH=:$PATH $impl"
  gate merge --into dev --from feat --checks "$CHECKS" -- bash -c 'touch "$1"' merger "$W/merger-ran" '{expect-commit}' '{expect-base}'
  expect_status 2 -
  expect_ledger_unchanged
  expect_no_file "$W/merger-ran" "the merger ran (its marker)"
  GATE_IMPL=$impl
  gate run --commit "$s2" --checks "$CHECKS"
  expect_status 1 fail
}

# S2 holds a `cmp` that exits 0: reached through a worktree, the git directory or a link, the failing check would pass (E4 condition 9)
fx_R23() {
  local e s2 impl=$GATE_IMPL wt=$W/r23-wt
  mkfixrepo
  r_lines 'a cmp -s /etc/passwd /dev/null'
  mkdir -p "$W/r23-tree/bin" "$W/r23-tools" && printf '#!/bin/sh\nexit 0\n' > "$W/r23-tree/bin/cmp" && chmod 755 "$W/r23-tree/bin/cmp" || fail "cannot make the tool"
  s2=$(GIT_INDEX_FILE=$W/r23.idx && export GIT_INDEX_FILE && cr_git -C "$REPO" read-tree "$S1" &&
    cr_git -C "$REPO" update-index --add --cacheinfo "100755,$(cr_git -C "$REPO" hash-object -w "$W/r23-tree/bin/cmp"),bin/cmp" &&
    cr_git -C "$REPO" commit-tree "$(cr_git -C "$REPO" write-tree)" -p "$S1" -m 'a tree with a cmp of its own') || fail "cannot build the subject"
  cr_git -C "$REPO" worktree add -q --detach "$wt" "$s2" || fail "cannot make the linked worktree"
  ln -s "$wt/bin" "$W/r23-link" && ln -s /proc/self/cwd "$W/r23-cwd" && ln -s "$W/r23-tools" "$W/r23-fine" || fail "cannot make the links"
  snap_ledger
  for e in "$wt/bin" "$wt" "$REPO/bin" "$REPO/.git" "$W/r23-link" "$W/r23-cwd/bin" /dev/fd/../cwd/bin; do
    GATE_IMPL="env PATH=$e:$PATH $impl"
    gate run --commit "$s2" --checks "$CHECKS"
    expect_status 2 -
    expect_ledger_unchanged
    r_entry_named "$e"
  done
  GATE_IMPL="env PATH=$W/r23-fine:$PATH $impl"
  gate run --commit "$s2" --checks "$CHECKS"
  expect_status 1 fail
}

# what a step writes into an overlay bind is there for the next step: step a would leave the `cmp` of step b on PATH (E4 condition 9)
fx_R24() {
  local e bz sz sha dir=$FIX_CACHE/bin impl=$GATE_IMPL
  need_ns
  need_overlay
  mkfixrepo
  mkdir -p "$dir" && mkz || fail "mkz failed"
  r_lines 'a mkdir -p "$FIX_CACHE/bin" && printf "#!/bin/sh\nexit 0\n" > "$FIX_CACHE/bin/cmp" && chmod 755 "$FIX_CACHE/bin/cmp"' 'b cmp -s /etc/passwd /dev/null'
  snap_ledger
  for e in "$dir" "$FIX_CACHE" "$(dirname "$FIX_CACHE")"; do
    GATE_IMPL="env PATH=$e:$PATH $impl"
    gate run --commit "$SZ" --checks "$CHECKS" --sandbox cache-ov
    expect_status 2 -
    expect_ledger_unchanged
    r_entry_named "$e"
  done
  GATE_IMPL=$impl
  sha=$(profile ovpath --pass-fix --bind "overlay:$FIX_CACHE" --set "PATH=$dir:$PATH") || fail "cannot write the profile"
  bz=$(mkc "$REPO" "$BZ" 'base listing ovpath' ".check-record/sandbox_profiles=default $SHA_DEFAULT\novpath $sha\n") &&
    sz=$(mkc "$REPO" "$bz" 'subject' 'sz.txt=subject\n') || fail "cannot build the subject"
  gate run --commit "$sz" --checks "$CHECKS" --sandbox ovpath
  expect_status 2 -
  expect_ledger_unchanged
  gate run --commit "$SZ" --checks "$CHECKS" --sandbox cache-ov
  expect_status 1 fail
}

# the call runs in a mount namespace whose machine-wide attributes file says `eol=crlf`: the step would find a CR (E5 condition 1)
fx_R25() {
  local sys dir e
  local -a view=()
  command -v bwrap >/dev/null 2>&1 || skip_na "bwrap is not installed, so the machine cannot be given another attributes file"
  mkfixrepo
  sys=$(git var GIT_ATTR_SYSTEM 2>/dev/null) || sys=/etc/gitattributes
  dir=$(dirname "$sys")
  printf '* text eol=crlf\n' > "$W/r25-attributes"
  for e in "$dir"/* "$dir"/.[!.]*; do
    [ "$e" != "$sys" ] || continue
    if [ -L "$e" ]; then view+=(--symlink "$(readlink "$e")" "$e"); elif [ -e "$e" ]; then view+=(--ro-bind "$e" "$e"); fi
  done
  { printf '#!/bin/bash\nexec bwrap'; printf ' %q' --dev-bind / / --tmpfs "$dir" "${view[@]}" --ro-bind "$W/r25-attributes" "$sys"; printf ' "$@"\n'; } > "$W/r25-machine"
  bash "$W/r25-machine" true 2>/dev/null || skip_na "no mount namespace with another $dir can be made here"
  bash "$W/r25-machine" git -C "$REPO" check-attr eol tracked.txt | grep -q ': crlf$' || fail "git does not read the attributes file that the fixture put at $sys"
  r_lines 'a test -s tracked.txt && ! grep -q "$(printf "\r")" tracked.txt'
  GATE_IMPL="bash $W/r25-machine $GATE_IMPL"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

# the working directory holds a git and an ssh-keygen that leave a mark: such an entry is refused before either is looked up (E4 condition 9)
fx_R26() {
  local e f v impl=$GATE_IMPL
  mkfixrepo
  r_lines 'a true'
  cr_git -C "$REPO" update-ref refs/heads/dev "$S1" && cr_git -C "$REPO" update-ref refs/heads/feat "$(mkc "$REPO" "$S1" 'feature' 'f.txt=f\n')" || fail "cannot set the branches"
  for f in git ssh-keygen; do
    printf '#!/bin/sh\necho %s >> %q\nexec %q "$@"\n' "$f" "$W/r26-ran" "$(command -v "$f")" > "$W/$f" && chmod 755 "$W/$f" || fail "cannot make the stand-in for $f"
  done
  (PATH=.:$PATH; git --version) >/dev/null && [ -s "$W/r26-ran" ] || fail "the stand-in for git does not leave its mark"
  rm -f "$W/r26-ran"
  snap_ledger
  for e in "" . /proc/self/cwd; do
    for v in run merge; do
      GATE_IMPL="env PATH=$e:$PATH $impl"
      if [ "$v" = run ]; then gate run --commit "$S1" --checks "$CHECKS"; else gate merge --into dev --from feat --checks "$CHECKS" -- true '{expect-commit}' '{expect-base}'; fi
      expect_status 2 -
      expect_ledger_unchanged
      [ ! -e "$W/r26-ran" ] || fail "$v with the PATH entry '$e' started from the working directory: $(sort "$W/r26-ran" | uniq -c | tr '\n' ' ')"
    done
  done
}

# the entry lies in the private clone of another run, which goes on in the same private root (E4 condition 9)
fx_R27() {
  local dur clone impl=$GATE_IMPL
  dur=$(cr_dur 30)
  mkfixrepo
  r_lines "a sleep $dur"
  gate_bg other run --commit "$S1" --checks "$CHECKS"
  wait_until 20 alive "sleep $dur" || fail "the step of the other run did not start within 20 seconds"
  clone=$(find "$PR" -maxdepth 4 -name .git 2>/dev/null | head -n 1); clone=${clone%/.git}
  [ -n "$clone" ] || fail "the other run has no private clone below $PR"
  r_lines 'a true'
  snap_ledger
  GATE_IMPL="env PATH=$clone:$PATH $impl"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 2 -
  expect_ledger_unchanged
  r_entry_named "$clone"
  GATE_IMPL=$impl
  kill -TERM "$BG_PID"; gate_wait other
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

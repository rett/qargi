# Group G: the snapshot of the clone (spec 6.6). G01 to G12 run under the profile none, where the clone's .git is writable, so only the snapshot
# catches the step. A step makes the directory it needs first: git's templates may lack it, and the step would fail for that.
# shellcheck shell=bash source=../lib.sh

g_run() {
  fx_unsandboxed
  mkfixrepo
  CHECKS=$W/checks
  printf '%s\n' "$@" > "$CHECKS"
  D=$(digest "$CHECKS") || fail "digest.py failed on the checks file"
  K=$(keydir "$TREE_S1" "$B0" "$D" none)
  KR=${K#"$L/check-record-1/"}
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
}
g_jeq() { expect_eq "$(jget "$1" "$2")" "$3" "$(basename "$1") $2"; }
g_repo_changed() {
  expect_status 1 fail
  expect_eq "$(ledger_files | grep -v '\.sig$')" "$(printf '%s\n' "$KR/0000.pending.json" "$KR/0001.fail.json")" "the records in the ledger"
  g_jeq "$K/0001.fail.json" /result fail
  g_jeq "$K/0001.fail.json" /failed_step a
  g_jeq "$K/0001.fail.json" /reason repo-changed
}

fx_G01() {
  g_run 'a git config --local x.y 1'
  g_repo_changed
}

fx_G02() {
  g_run 'a mkdir -p "$(git rev-parse --git-common-dir)/hooks" && touch "$(git rev-parse --git-common-dir)/hooks/pre-push"'
  g_repo_changed
}

fx_G03() {
  g_run 'a mkdir -p "$(git rev-parse --git-common-dir)/info" && echo z >> "$(git rev-parse --git-common-dir)/info/exclude"'
  g_repo_changed
}

fx_G04() {
  g_run 'a git branch evil'
  g_repo_changed
}

fx_G05() {
  g_run 'a git update-ref refs/heads/main HEAD^'
  g_repo_changed
}

fx_G06() {
  g_run 'a git tag t1'
  g_repo_changed
}

# a link is a line of the snapshot with the digest of its target text
fx_G07() {
  g_run 'a mkdir -p "$(git rev-parse --git-common-dir)/hooks" && ln -s /bin/true "$(git rev-parse --git-common-dir)/hooks/x"'
  g_repo_changed
}

# every ref is covered, whatever its namespace
fx_G08() {
  g_run 'a git -c user.name=Step -c user.email=step@example.invalid notes add -m n HEAD'
  g_repo_changed
}

fx_G09() {
  g_run 'a git update-ref refs/remotes/origin/x HEAD'
  g_repo_changed
}

fx_G10() {
  g_run 'a git update-ref refs/qargi/x HEAD'
  g_repo_changed
}

fx_G11() {
  g_run 'a git update-ref -d refs/check-record/subject'
  g_repo_changed
}

fx_G12() {
  g_run 'a mkdir -p "$(git rev-parse --git-common-dir)/objects/info" && echo /x >> "$(git rev-parse --git-common-dir)/objects/info/alternates"'
  g_repo_changed
}

# the real repository is not snapshotted: changes there during the run are no repo-changed
fx_G13() {
  local d
  mkfixrepo
  CHECKS=$W/checks
  printf '%s\n' 'a sleep 3' > "$CHECKS"
  d=$(digest "$CHECKS") || fail "digest.py failed on the checks file"
  K=$(keydir "$TREE_S1" "$B0" "$d" none)
  gate_bg run1 run --commit "$S1" --checks "$CHECKS"
  wait_for "$K/0000.pending.json" 30 || fail "the pending record did not appear"
  cr_git -C "$REPO" update-ref refs/heads/moved "$S1" || fail "cannot make a branch in the real repository"
  cr_git -C "$REPO" update-ref refs/tags/moved "$S1" || fail "cannot make a tag in the real repository"
  cr_git -C "$REPO" update-ref refs/heads/main "$B0" || fail "cannot move main in the real repository"
  gate_wait run1
  expect_status 0 pass
  expect_eq "$(ledger_files | grep -v '\.sig$')" "$(printf '%s\n' "${K#"$L/check-record-1/"}/0000.pending.json" "${K#"$L/check-record-1/"}/0001.pass.json")" "the records in the ledger"
  g_jeq "$K/0001.pass.json" /result pass
  g_jeq "$K/0001.pass.json" /reason null
  g_jeq "$K/0001.pass.json" /failed_step null
}

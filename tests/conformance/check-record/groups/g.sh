# shellcheck shell=bash source=../lib.sh
# Group G of the check-record/1 conformance suite: the snapshot (spec 6.6; fixtures-plan section 8, 13 fixtures).
#
# The snapshot covers the clone's config, info/, hooks/ and objects/info/ (every file and symlink, by content) and every ref of the
# clone. G01 to G12 run under the profile none, where the clone's .git is writable, so the snapshot is what catches the step; under a
# sandboxed profile the same steps fail with `exit` (Z08). G13 runs under the harness profile fix: a change to the real repository
# during the run is not a change of the snapshot, which covers the clone only. Rev3 delta (D1 to D8): no change to this group.
#
# Where a step needs a directory the clone may not have (hooks/, info/) the step makes it first, so that the step does not fail with
# `exit` on a missing directory whatever git's templates held. Where it needs a committer (G08) the step gives one with -c. The plan's
# steps leave both out.
#
# The helper names start with "g_":
#   g_run LINE...        make the repository and the checks file (one LINE per line), run S1 under none; sets D, K and KR
#   g_jeq FILE PTR WANT  one field of a record file against its wanted value
#   g_repo_changed       the call ended in a fail record for step a with reason repo-changed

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

# config
fx_G01() {
  g_run 'a git config --local x.y 1'
  g_repo_changed
}

# hooks
fx_G02() {
  g_run 'a mkdir -p "$(git rev-parse --git-common-dir)/hooks" && touch "$(git rev-parse --git-common-dir)/hooks/pre-push"'
  g_repo_changed
}

# info/exclude
fx_G03() {
  g_run 'a mkdir -p "$(git rev-parse --git-common-dir)/info" && echo z >> "$(git rev-parse --git-common-dir)/info/exclude"'
  g_repo_changed
}

# a new branch
fx_G04() {
  g_run 'a git branch evil'
  g_repo_changed
}

# a moved branch
fx_G05() {
  g_run 'a git update-ref refs/heads/main HEAD^'
  g_repo_changed
}

# a new tag
fx_G06() {
  g_run 'a git tag t1'
  g_repo_changed
}

# a symlink in hooks/ (a link is a line of the snapshot with the digest of its target text)
fx_G07() {
  g_run 'a mkdir -p "$(git rev-parse --git-common-dir)/hooks" && ln -s /bin/true "$(git rev-parse --git-common-dir)/hooks/x"'
  g_repo_changed
}

# the notes ref: every ref is covered, whatever its namespace (rev 1 let this pass)
fx_G08() {
  g_run 'a git -c user.name=Step -c user.email=step@example.invalid notes add -m n HEAD'
  g_repo_changed
}

# a remote-tracking ref
fx_G09() {
  g_run 'a git update-ref refs/remotes/origin/x HEAD'
  g_repo_changed
}

# another namespace of refs
fx_G10() {
  g_run 'a git update-ref refs/qargi/x HEAD'
  g_repo_changed
}

# the clone's subject ref, deleted: it is covered like every ref
fx_G11() {
  g_run 'a git update-ref -d refs/check-record/subject'
  g_repo_changed
}

# the alternates file in objects/info/
fx_G12() {
  g_run 'a mkdir -p "$(git rev-parse --git-common-dir)/objects/info" && echo /x >> "$(git rev-parse --git-common-dir)/objects/info/alternates"'
  g_repo_changed
}

# The real repository is not snapshotted: a branch and a tag made there during the run, and a move of main, are no repo-changed.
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

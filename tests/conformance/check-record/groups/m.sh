# Group M: merge (spec 11.3 and 12). dev is at D, feat at F, T is the tree of their merge, and M the merge
# commit that the implementation builds, tests and hands to the merger (mergers/).
# Another commit with the key of M has M's parents too (mkct T D F): another first parent would be another base, and its records invalid.
# shellcheck shell=bash source=../lib.sh

m_rev() { cr_git -C "$REPO" rev-parse --verify --quiet "$1^{commit}" 2>/dev/null || :; }

m_parents() { cr_git -C "$REPO" rev-list --parents -n 1 "$1" | cut -d' ' -f2-; }

m_previews() { cr_git -C "$REPO" for-each-ref --format='%(refname) %(objectname)' refs/check-record/preview/; }

m_refs() {
  D=$1; F=$2
  cr_git -C "$REPO" update-ref refs/heads/dev "$D" || fail "cannot set refs/heads/dev"
  cr_git -C "$REPO" update-ref refs/heads/feat "$F" || fail "cannot set refs/heads/feat"
}

m_tree() { T=$(cr_git -C "$REPO" merge-tree --write-tree "$D" "$F") || fail "the harness merge of dev and feat conflicts"; }
# it skips when git has no `merge-tree --write-tree` (2.38)
m_setup() {
  mkfixrepo
  cr_git -C "$REPO" merge-tree --write-tree "$S1" "$S1" >/dev/null 2>&1 || skip "git does not know merge-tree --write-tree (git 2.38 or newer)"
  M_INTO=dev; M_FROM=feat
  m_refs "$S1" "$(mkc "$REPO" "$S1" 'feature' 'f.txt=feature\n')"
  m_tree
}
# VARIANT [OPTION...]; M_NO_PLACEHOLDER=commit or =base leaves that placeholder out
m_merger() {
  local v=$1 c='{expect-commit}' b='{expect-base}' none=0000000000000000000000000000000000000000; shift
  case ${M_NO_PLACEHOLDER:-} in commit) c=$none ;; base) b=$none ;; esac
  MGR=(bash "$CR_DIR/mergers/$v.sh" --repo "$REPO" --into refs/heads/dev --from refs/heads/feat --marker "$W/marker" --log "$W/merger.log" "$@" --expect-commit "$c" --expect-base "$b")
}

m_merge() { gate merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" "$@" -- "${MGR[@]}"; }

m_key() { keydir "$T" "$D" "$1" "${2:-none}"; }

m_expect_record() { compgen -G "$1/*.$2.json" >/dev/null || fail "no $2 record in the key directory ${1#"$L"/}"; }

m_ledger_has() { [ -n "$(ledger_files)" ]; }

m_subjects() {
  local f
  while IFS= read -r f; do rcommit "$f" || fail "$f names no subject commit"; echo; done < <(find "$L" -name '[0-9]*.json' -type f) | sed '/^$/d' | sort -u
}
# X, another commit with the key of M
m_other() {
  X=$(mkct "$REPO" "$T" 'another commit with the key of the merge' "$D" "$F") && cr_git -C "$REPO" update-ref refs/heads/other "$X" || fail "cannot make the commit"
}
# MESSAGE-FILE SECONDS: M, built by the harness from the bytes that spec 12.1 fixes
m_make() {
  local who="Merge Caller <merge-caller@example.invalid> $2 +0000"
  M=$({ printf 'tree %s\nparent %s\nparent %s\nauthor %s\ncommitter %s\n\n' "$T" "$D" "$F" "$who" "$who"; cat "$1"; } |
    cr_git -C "$REPO" hash-object -t commit -w --stdin) || fail "cannot build the merge commit"
}

m_seconds() { cr_git -C "$REPO" log --no-walk --format=%ct "$D" "$F" | sort -n | tail -n 1; }
# COMMIT "DATE": a copy whose committer line ends with DATE
m_dated() {
  cr_git -C "$REPO" cat-file commit "$1" | sed "1,/^\$/s/^\(committer .*>\) .*/\1$2/" | cr_git -C "$REPO" hash-object -t commit -w --stdin --literally
}
# the blob of f.txt is away while the run makes its clone, so it ends with an aborted record
m_abort() {
  local oid p c=$1; shift
  oid=$(cr_git -C "$REPO" rev-parse "$F:f.txt") && p=$REPO/.git/objects/${oid:0:2}/${oid:2} && mv "$p" "$W/blob" || fail "cannot take the blob of f.txt away"
  gate run --commit "$c" --checks "$CHECKS" "$@"
  mv "$W/blob" "$p" || fail "cannot put the blob of f.txt back"
  expect_status 1 error
  find "$L" "$L2" -name '*.aborted.json' 2>/dev/null | grep -q . || fail "the run left no aborted record"
}

m_setup_k() {
  m_setup
  mkbk || fail "mkbk failed"
  m_refs "$SK" "$(mkc "$REPO" "$SK" 'feature' 'f.txt=feature\n')"
  m_tree
}
# in a repository that holds only that commit and the record refs, as CI would
m_ci() {
  local ci=$FX/ci.git
  rm -rf "$ci"
  cr_git init -q --bare "$ci" && cr_git -C "$REPO" push -q "$ci" "$1:refs/heads/dev" &&
    cr_ci_fetch "$ci" || fail "cannot make the CI repository"
  cr_ci "$ci" "$1" --target "$D" --digest "$(digest "$CHECKS")" --env none > "$FX/ci.out"
  sed -n 's/^ci \(accepted\|rejected\) .*/\1/p' "$FX/ci.out"
}
# as m_ci with the checks file in place of its digest: docs/flow/gate.md tells a person to ask this before a landing by hand
m_ci_file() {
  m_ci "$1" >/dev/null
  cr_ci "$FX/ci.git" "$1" --target "$D" --checks "$CHECKS" --env none > "$FX/ci.out"
  sed -n 's/^ci \(accepted\|rejected\) .*/\1/p' "$FX/ci.out"
}
# COMMIT WORD: what that guide asks without a remote. A record of a commit that is not part of it is said on stderr.
m_check() {
  gate check --commit "$1" --checks "$CHECKS"
  expect_word "$2"
  [ "$2" != pass ] || ! grep -q 'names the commit [0-9a-f]*, not ' "$ERR" || fail "a record names another commit: $(cr_tail "$ERR")"
}

m_land() { cr_git -C "$REPO" update-ref refs/heads/dev "$1" "$D" || fail "the commit cannot be landed"; m_refs "$D" "$F"; }

m_tip() { cr_git -C "$REM" rev-parse -q --verify "refs/check-record/2/$T^{commit}" 2>/dev/null || :; }
# another seat merges with --remote and CI accepts its M; then dev is back at D. Sets TIP.
m_first() {
  m_merger conforming
  gate merge --into dev --from feat --checks "$1" --ledger "$L2" --key "$KEY2" --remote "$REM" -- "${MGR[@]}"
  expect_status 0 merged
  M=$(m_rev refs/heads/dev); TIP=$(m_tip)
  expect_eq "$(CHECKS=$1; m_ci "$M")" accepted "CI on the merge of the other seat"
  m_refs "$D" "$F"
  rm -f "$W/marker" "$W/merger.log"
}
# `merged` at M with nothing pushed, the records that stayed named, and CI still accepts M
m_expect_held() {
  expect_status 0 merged
  m_expect_dev "$M"
  expect_eq "$(m_tip)" "$TIP" "the record ref"
  grep -q "$PA/0001.pass.json" "$ERR" || fail "the message does not name the record that was held back: $(cr_tail "$ERR")"
  expect_eq "$(CHECKS=$1; m_ci "$M")" accepted "CI after the merge"
}
# the merger refuses, so the pass stays in this ledger
m_offline() {
  PA=qargi-00000000000000a1
  m_merger refusing
  gate merge --into dev --from feat --checks "$1" -- "${MGR[@]}"
  expect_status 1 refused
  m_expect_record "$(m_key "$(digest "$1")")" pass
}
# the first fetch from the remote `slow` waits for W/go after it made W/asked
m_slow() {
  cat > "$W/upload-pack" <<'SH'
#!/bin/bash
i=0
[ -e "$W/asked" ] || { : > "$W/asked"; while [ ! -e "$W/go" ] && [ "$i" -lt 400 ]; do sleep 0.1; i=$((i + 1)); done; }
exec git-upload-pack "$@"
SH
  sed -i "s|\$W|$W|g" "$W/upload-pack" && chmod 755 "$W/upload-pack" || fail "cannot make the slow remote"
  cr_git -C "$REPO" config remote.slow.url "$REM" && cr_git -C "$REPO" config remote.slow.uploadpack "$W/upload-pack" || fail "cannot configure the remote"
}

m_expect_refused() {
  expect_status 1 refused
  ! grep -q 'update-ref' "$ERR" || fail "the message has a command to land a commit: $(cr_tail "$ERR")"
  m_expect_merger_not_run
  m_expect_dev "$D"
  m_expect_no_previews
}

m_expect_dev() { expect_eq "$(m_rev refs/heads/dev)" "$1" "${2:-refs/heads/dev}"; }

m_expect_no_previews() { expect_eq "$(m_previews)" "" "preview refs left in the real repository"; }

m_expect_merger_not_run() { expect_no_file "$W/marker" "the merger ran (its marker)"; }
# the first half of M13, M16 and M17. Sets CHECKS_A and DGA.
m_first_fail() {
  mkchecks 'a false\n' "$W/checks-a"; CHECKS_A=$CHECKS; DGA=$(digest "$CHECKS_A")
  m_merger conforming
  m_merge
  expect_status 1 fail
  m_expect_record "$(m_key "$DGA")" fail
  m_expect_dev "$D" "refs/heads/dev after the first, failed merge"
  m_expect_merger_not_run
}
# REF NEW: moves REF when the final pass record appears, by writing the loose ref file: the move must land before the re-check, microseconds later. REF must be loose.
m_late_move() {
  cat > "$W/mover.py" <<'PY'
import os, sys, time
keydir, ref, new = sys.argv[1:4]
tmp = ref + ".harness-tmp"
with open(tmp, "w") as f:
    f.write(new + "\n")
end = time.time() + 25
while time.time() < end:
    try:
        names = os.listdir(keydir)
    except OSError:
        names = []
    if any(n.endswith(".pass.json") and not n.startswith(".") for n in names):
        os.replace(tmp, ref)
        sys.exit(0)
    time.sleep(0.0005)
sys.exit(1)
PY
  python3 -I "$W/mover.py" "$(m_key "$DG")" "$REPO/.git/$1" "$2" &
  MOVER_PID=$!
}
m_late_move_wait() { wait "$MOVER_PID" || fail "the harness never saw the final pass record of the key, so it never moved the ref"; }

fx_M01() {
  m_setup
  mkchecks 'a true\n'; DG=$(digest "$CHECKS")
  m_merger conforming
  m_merge
  expect_status 0 merged
  N=$(m_rev refs/heads/dev)
  [ -n "$N" ] && [ "$N" != "$D" ] || fail "refs/heads/dev did not move (it is '$N')"
  expect_eq "$(treeof "$N")" "$T" "tree of the new dev"
  expect_eq "$(m_parents "$N")" "$D $F" "parents of the new dev"
  expect_eq "$ST_TREE" "$T" "tree= of the status line"
  expect_eq "$ST_BASE" "$D" "base= of the status line (the key's base is the old dev)"
  expect_eq "$ST_DIGEST" "$DG" "digest= of the status line"
  expect_eq "$ST_ENV" none "env= of the status line"
  m_expect_record "$(m_key "$DG")" pass
  expect_eq "$(m_subjects)" "$N" "the commits that the records name (the new dev must be the tested commit)"
  expect_eq "$(cr_git -C "$REPO" log -1 --format=%B "$N")" "Merge branch 'feat' into dev" "message of the new dev"
  gate check --commit "$N" --checks "$CHECKS"
  expect_status 0 pass
  m_expect_no_previews
  return 0
}

fx_M02() {
  m_setup
  mkchecks 'a false\n'; DG=$(digest "$CHECKS")
  m_merger conforming
  m_merge
  expect_status 1 fail
  m_expect_record "$(m_key "$DG")" fail
  m_expect_dev "$D"
  m_expect_merger_not_run
  return 0
}

fx_M03() {
  m_setup
  m_refs "$(mkc "$REPO" "$S1" 'dev edits s1' 's1.txt=dev\n')" "$(mkc "$REPO" "$S1" 'feat edits s1' 's1.txt=feat\n')"
  mkchecks 'a true\n'
  m_merger conforming
  snap_ledger
  m_merge
  expect_status 1 refused
  expect_ledger_unchanged
  m_expect_dev "$D"
  m_expect_merger_not_run
  return 0
}

fx_M04() {
  m_setup
  m_refs "$(mkc "$REPO" "$F" 'dev after feat' 'g.txt=g\n')" "$F"
  mkchecks 'a true\n'
  m_merger conforming
  snap_ledger
  m_merge
  expect_status 1 refused
  expect_ledger_unchanged
  m_expect_dev "$D"
  m_expect_merger_not_run
  return 0
}

# the old {expect-tree} does not stand in for it
fx_M05() {
  m_no_placeholder commit
  MGR+=('{expect-tree}')
  m_merge
  expect_status 2 -
  expect_ledger_unchanged
}

fx_M05b() { m_no_placeholder base; }

# the old {expect-tree} beside both: refused, so that a merger that still builds a merge is not taken for a new one
fx_M05c() {
  m_no_placeholder none '{expect-tree}'
  m_merger conforming
  m_merge
  expect_status 0 merged
}

m_no_placeholder() {
  m_setup
  mkchecks 'a true\n'
  M_NO_PLACEHOLDER=$1 m_merger conforming
  [ $# = 1 ] || MGR+=("$2")
  snap_ledger
  m_merge
  expect_status 2 -
  expect_ledger_unchanged
  m_expect_dev "$D"
  m_expect_merger_not_run
  return 0
}

# the private clone does not see the move, so the pass is written, and the re-check refuses
fx_M06() {
  m_setup
  mkchecks 'a sleep 3\n'; DG=$(digest "$CHECKS")
  X=$(mkc "$REPO" "$D" 'harness moves dev' 'x.txt=moved\n')
  m_merger conforming
  gate_bg m merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" -- "${MGR[@]}"
  wait_until 20 m_ledger_has || fail "the gate wrote no record within 20 seconds"
  cr_git -C "$REPO" update-ref refs/heads/dev "$X" "$D" || fail "the harness could not move refs/heads/dev"
  gate_wait m
  expect_status 1 refused
  m_expect_record "$(m_key "$DG")" pass
  m_expect_merger_not_run
  m_expect_dev "$X" "refs/heads/dev (the harness's commit)"
  return 0
}

# A move that lands after the re-check fails the fixture: it cannot be told from a gate that does not look again.
fx_M07() {
  m_setup
  mkchecks 'a true\n'; DG=$(digest "$CHECKS")
  X=$(mkc "$REPO" "$D" 'harness moves dev' 'x.txt=moved\n')
  m_merger conforming
  m_late_move refs/heads/dev "$X"
  m_merge
  m_late_move_wait
  expect_status 1 refused
  m_expect_merger_not_run
  m_expect_dev "$X" "refs/heads/dev (the harness's commit)"
  return 0
}

fx_M07b() {
  m_setup
  mkchecks 'a true\n'; DG=$(digest "$CHECKS")
  X=$(mkc "$REPO" "$F" 'harness moves feat' 'x.txt=moved\n')
  m_merger conforming
  m_late_move refs/heads/feat "$X"
  m_merge
  m_late_move_wait
  expect_status 1 refused
  m_expect_merger_not_run
  m_expect_dev "$D"
  expect_eq "$(m_rev refs/heads/feat)" "$X" "refs/heads/feat (the harness's commit)"
  return 0
}

# the marker proves that the landing step was reached
fx_M08() {
  m_setup
  mkchecks 'a true\n'; DG=$(digest "$CHECKS")
  m_merger refusing
  m_merge
  expect_status 1 refused
  m_expect_dev "$D"
  expect_file "$W/marker" "the merger's marker (the gate never reached the landing step)"
  m_expect_record "$(m_key "$DG")" pass
  return 0
}

# with the tree and parents of the tested commit, then with another tree: `mismatch` both times, and the gate moves nothing back
fx_M09() {
  m_setup
  mkchecks 'a true\n'
  m_own_merge
  expect_eq "$(treeof "$N")" "$T" "tree of the landed commit"
  expect_eq "$(m_parents "$N")" "$D $F" "parents of the landed commit"
  cr_git -C "$REPO" update-ref refs/heads/dev "$D" || fail "cannot set refs/heads/dev back"
  rm -f "$W/merger.log"
  m_own_merge --other-tree
  [ "$(treeof "$N")" != "$T" ] || fail "the merger landed the tested tree"
  return 0
}

m_own_merge() {
  m_merger own-merge "$@"
  m_merge
  expect_status 1 mismatch
  N=$(sed -n 's/^outcome=landed //p' "$W/merger.log")
  [ -n "$N" ] && [ "$N" != "$D" ] || fail "the merger did not move dev (it never ran?)"
  m_expect_dev "$N" "refs/heads/dev (where the merger put it)"
  expect_eq "$(m_rev refs/heads/feat)" "$F" "refs/heads/feat"
  m_expect_no_previews
  return 0
}

fx_M10() {
  m_setup
  mkchecks 'a true\n'
  m_merger squash
  m_merge
  expect_status 1 mismatch
  N=$(m_rev refs/heads/dev)
  [ "$N" != "$D" ] || fail "the squash merger did not move dev (it never ran?)"
  expect_eq "$(treeof "$N")" "$T" "tree of the landed commit"
  expect_eq "$(m_parents "$N")" "$D" "parents of the landed commit"
  return 0
}

# tags named dev and feat point elsewhere
fx_M11() {
  m_setup
  E=$(mkc "$REPO" "$B0" 'elsewhere' 'e.txt=elsewhere\n')
  cr_git -C "$REPO" update-ref refs/tags/dev "$E" || fail "cannot make the tag dev"
  cr_git -C "$REPO" update-ref refs/tags/feat "$E" || fail "cannot make the tag feat"
  mkchecks 'a true\n'; DG=$(digest "$CHECKS")
  m_merger conforming
  m_merge
  expect_status 0 merged
  N=$(m_rev refs/heads/dev)
  expect_eq "$(m_parents "$N")" "$D $F" "parents of the new dev (the tags must not have been used)"
  expect_eq "$ST_BASE" "$D" "base= of the status line"
  expect_eq "$(m_rev refs/tags/dev)" "$E" "the tag dev"
  expect_eq "$(m_rev refs/tags/feat)" "$E" "the tag feat"
  m_expect_record "$(m_key "$DG")" pass
  return 0
}

fx_M12() {
  m_setup
  cr_git -C "$REPO" update-ref refs/tags/dev "$F" || fail "cannot make the tag dev"
  mkchecks 'a true\n'
  m_merger conforming
  snap_ledger
  M_INTO=refs/tags/dev
  m_merge
  expect_status 2 -
  expect_ledger_unchanged
  M_INTO='a..b'
  m_merge
  expect_status 2 -
  expect_ledger_unchanged
  m_expect_dev "$D"
  m_expect_merger_not_run
  return 0
}

fx_M13() {
  m_setup
  m_first_fail
  local before; before=$(ledger_files)
  m_merge
  expect_status 1 fail
  expect_eq "$(ledger_files)" "$before" "the records of the ledger"
  m_expect_dev "$D"
  m_expect_merger_not_run
  return 0
}

# a pass of another commit with the key of M refuses the merge: CI looks for the commit that the records name
fx_M14a() {
  m_setup
  mkchecks 'a true\n'; DG=$(digest "$CHECKS")
  m_other
  gate run --commit "$X" --checks "$CHECKS"
  expect_status 0 pass
  m_expect_record "$(m_key "$DG")" pass
  local before; before=$(ledger_files)
  m_merger conforming
  m_merge
  expect_status 1 refused
  expect_eq "$(ledger_files)" "$before" "the records of the ledger"
  m_expect_dev "$D"
  m_expect_merger_not_run
  m_expect_no_previews
  return 0
}

# the second call builds the same commit and lands it on the pass that is there
fx_M14b() {
  m_setup
  mkchecks 'a true\n'
  m_merger refusing
  m_merge
  expect_status 1 refused
  local before; before=$(ledger_files)
  sleep 1.1
  m_merger conforming
  m_merge
  expect_status 0 merged
  expect_eq "$(ledger_files)" "$before" "the records of the ledger (the earlier pass must be reused)"
  m_expect_dev "$(m_subjects)" "refs/heads/dev (the commit that the records name)"
  return 0
}

fx_M15() {
  m_setup
  mkchecks 'a true\n'
  m_merger conforming
  export GIT_CR_FIXTURE=1 CHECK_RECORD_CR_FIXTURE=1
  m_merge
  unset GIT_CR_FIXTURE CHECK_RECORD_CR_FIXTURE
  expect_status 0 merged
  grep -qx "env=" "$W/merger.log" || fail "the merger received variables of the caller (its log: $(tr '\n' ' ' < "$W/merger.log"))"
  grep -qx "expect-base=$D" "$W/merger.log" || fail "the merger did not receive the base $D for {expect-base} (its log: $(tr '\n' ' ' < "$W/merger.log"))"
  grep -qx "expect-commit=$(m_subjects)" "$W/merger.log" || fail "the merger did not receive the commit $(m_subjects) for {expect-commit} (its log: $(tr '\n' ' ' < "$W/merger.log"))"
  return 0
}

# the any-digest refusal (spec 11.3): checks B are checks A with a comment
fx_M16() {
  m_setup
  m_first_fail
  mkchecks 'a true\n# b\n' "$W/checks-b"; DGB=$(digest "$CHECKS")
  [ "$DGA" != "$DGB" ] || fail "the harness checks A and B have the same digest"
  local before; before=$(ledger_files)
  m_merge
  expect_status 1 fail
  expect_no_file "$(m_key "$DGB")" "the key directory of B's digest"
  expect_eq "$(ledger_files)" "$before" "the records of the ledger"
  m_expect_merger_not_run
  m_expect_dev "$D"
  cat "$OUT" "$ERR" | grep -q "$DGA" || fail "the message does not name the digest $DGA of the fail (stdout: $(cr_tail "$OUT"); stderr: $(cr_tail "$ERR"))"
  return 0
}

# the any-digest refusal is per env
fx_M17() {
  m_setup
  m_first_fail
  mkchecks 'a true\n# b\n' "$W/checks-b"; DGB=$(digest "$CHECKS")
  m_merge --env abc123def456
  expect_status 0 merged
  expect_eq "$ST_ENV" abc123def456 "env= of the status line"
  m_expect_record "$(m_key "$DGB" abc123def456)" pass
  expect_eq "$(m_parents "$(m_rev refs/heads/dev)")" "$D $F" "parents of the new dev"
  return 0
}

fx_M18() {
  m_setup
  mkchecks 'a sleep 5\n' "$W/checks-a"; DGA=$(digest "$CHECKS")
  CHECKS_A=$CHECKS
  mkchecks 'a true\n# b\n' "$W/checks-b"; DGB=$(digest "$CHECKS")
  m_other
  gate_bg a run --commit "$X" --checks "$CHECKS_A"
  wait_until 20 m_ledger_has || fail "the background run wrote no record within 20 seconds"
  m_merger conforming
  m_merge
  expect_status 1 busy
  expect_no_file "$(m_key "$DGB")" "the key directory of B's digest"
  m_expect_merger_not_run
  m_expect_dev "$D"
  gate_wait a
  return 0
}

# an unexpected name in the key directory of digest A
fx_M19() {
  m_setup
  nohook all
  mkchecks 'a true\n' "$W/checks-a"; DGA=$(digest "$CHECKS")
  mkchecks 'a true\n# b\n' "$W/checks-b"; DGB=$(digest "$CHECKS")
  mkdir -p "$(m_key "$DGA")" && printf 'not a record\n' > "$(m_key "$DGA")/notes.txt" || fail "cannot plant the key directory"
  local before; before=$(ledger_files)
  m_merger conforming
  m_merge
  expect_status 1 invalid
  expect_no_file "$(m_key "$DGB")" "the key directory of B's digest"
  expect_eq "$(ledger_files)" "$before" "the files of the ledger"
  m_expect_merger_not_run
  m_expect_dev "$D"
  return 0
}

fx_M20() {
  m_setup
  mkchecks 'a true\n'
  m_merger conforming --require-preview
  m_merge
  expect_status 0 merged
  grep -qx 'preview=ok' "$W/merger.log" || fail "the merger found no ref refs/check-record/preview/<32 hex> for the commit that it received (its log: $(tr '\n' ' ' < "$W/merger.log"))"
  m_expect_no_previews
  m_expect_dev "$(sed -n 's/^expect-commit=//p' "$W/merger.log")" "refs/heads/dev (the commit that was held)"
  return 0
}

# exit 2 before anything is made
fx_M21() {
  m_setup
  profile other --pass-fix >/dev/null || fail "cannot write the profile other"
  mkchecks 'a true\n'
  m_merger conforming
  snap_ledger
  m_merge --sandbox other
  expect_status 2 -
  expect_ledger_unchanged
  m_expect_no_previews
  m_expect_dev "$D"
  m_expect_merger_not_run
  return 0
}

# refs that somebody writes under refs/check-record/ during the merge change nothing and stay
fx_M22() {
  m_setup
  mkchecks 'a sleep 3\n'
  local sref=refs/check-record/subject/0123456789abcdef0123456789abcdef
  m_merger conforming
  gate_bg m merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" -- "${MGR[@]}"
  wait_until 20 m_ledger_has || fail "the gate wrote no record within 20 seconds"
  cr_git -C "$REPO" update-ref refs/check-record/2/x "$D" || fail "cannot make refs/check-record/2/x"
  cr_git -C "$REPO" update-ref "$sref" "$D" || fail "cannot make $sref"
  gate_wait m
  expect_status 0 merged
  expect_eq "$(m_parents "$(m_rev refs/heads/dev)")" "$D $F" "parents of the new dev"
  expect_eq "$(m_rev refs/check-record/2/x)" "$D" "the harness's ref refs/check-record/2/x"
  expect_eq "$(m_rev "$sref")" "$D" "the harness's ref $sref"
  return 0
}

# the fail appears during the gate: the any-digest refusal is applied again before the landing
fx_M23() {
  local dur; dur=$(cr_dur 8)
  m_setup
  mkchecks 'a false\n' "$W/checks-a"; CHECKS_A=$CHECKS
  mkchecks "a sleep $dur\n" "$W/checks-b"; DGB=$(digest "$CHECKS")
  m_other
  m_merger conforming
  gate_bg m merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" -- "${MGR[@]}"
  wait_until 20 alive "sleep $dur" || fail "the step of the merge did not start within 20 seconds"
  gate run --commit "$X" --checks "$CHECKS_A"
  expect_status 1 fail
  alive "sleep $dur" || fail "the step of the merge ended before the fail under checks A was written: this host is too slow for the fixture"
  gate_wait m
  expect_status 1 refused
  m_expect_record "$(m_key "$DGB")" pass
  m_expect_merger_not_run
  m_expect_dev "$D"
  m_expect_no_previews
  return 0
}

# with another message the call builds another commit than the records name
fx_M24() {
  m_setup
  mkchecks 'a true\n'
  printf 'Bring in  the feature \n\n# not a comment\n\n\nSee: h\303\251re\n\n' > "$W/msg"
  m_merger refusing
  m_merge --message-file "$W/msg"
  expect_status 1 refused
  m_expect_dev "$D"
  rm -f "$W/marker"
  local before; before=$(ledger_files)
  m_merger conforming
  m_merge
  expect_status 1 refused
  m_expect_merger_not_run
  m_merge --message-file "$W/msg"
  expect_status 0 merged
  expect_eq "$(ledger_files)" "$before" "the records of the ledger"
  cr_git -C "$REPO" cat-file commit refs/heads/dev | sed '1,/^$/d' > "$W/landed"
  cmp -s "$W/msg" "$W/landed" || fail "the message of the landed commit is not the file: $(od -c "$W/landed" | head -n 5)"
  return 0
}

# the landed commit is accepted, and a merge that the merger builds itself is not
fx_M25() {
  local v
  m_setup
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  for v in conforming own-merge; do
    cr_git -C "$REPO" update-ref refs/heads/dev "$D" || fail "cannot set refs/heads/dev"
    m_merger "$v"
    m_merge --remote "$REM"
    if [ "$v" = conforming ]; then expect_status 0 merged; else expect_status 1 mismatch; fi
    N=$(m_rev refs/heads/dev)
    [ "$N" != "$D" ] || fail "the merger $v did not move dev"
    if [ "$v" = conforming ]; then expect_eq "$(m_ci "$N")" accepted "CI on the tested commit"; else expect_eq "$(m_ci "$N")" rejected "CI on a merge that no record names"; fi
  done
  return 0
}

# an aborted record names its commit too
fx_M26() {
  local how before
  m_setup
  m_other
  m_merger conforming
  for how in same other; do
    rm -rf "$L"
    mkchecks 'a true\n' "$W/checks-a"
    m_abort "$X"
    [ "$how" = same ] || mkchecks 'a true\n# b\n' "$W/checks-b"
    before=$(ledger_files)
    m_merge
    m_expect_refused
    expect_eq "$(ledger_files)" "$before" "the records of the ledger ($how digest)"
  done
  return 0
}

# the pass of another commit appears during the gate
fx_M27() {
  local dur; dur=$(cr_dur 8)
  m_setup
  mkchecks 'a true\n' "$W/checks-a"; CHECKS_A=$CHECKS
  mkchecks "a sleep $dur\n" "$W/checks-b"; DGB=$(digest "$CHECKS")
  m_other
  m_merger conforming
  gate_bg m merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" -- "${MGR[@]}"
  wait_until 20 alive "sleep $dur" || fail "the step of the merge did not start within 20 seconds"
  gate run --commit "$X" --checks "$CHECKS_A"
  expect_status 0 pass
  alive "sleep $dur" || fail "the step of the merge ended before the pass under checks A was written: this host is too slow for the fixture"
  gate_wait m
  m_expect_refused
  m_expect_record "$(m_key "$DGB")" pass
  return 0
}

# whatever the configuration says about signing, encoding and trailers
fx_M28() {
  local how k
  for how in default file; do
    m_setup
    for k in commit.gpgSign=true user.signingKey=nobody i18n.commitEncoding=ISO-8859-1 merge.log=5 commit.cleanup=strip "commit.template=$W/template"; do
      cr_git -C "$REPO" config "${k%%=*}" "${k#*=}" || fail "cannot configure $k"
    done
    printf '#!/bin/sh\nexit 1\n' > "$REPO/.git/hooks/commit-msg" && chmod 755 "$REPO/.git/hooks/commit-msg" || fail "cannot make the hook"
    printf 'from the template\n' > "$W/template"
    mkchecks 'a true\n'
    m_merger conforming
    if [ "$how" = default ]; then
      printf "Merge branch 'feat' into dev\n" > "$W/msg"
      M_INTO=refs/heads/dev; M_FROM=refs/heads/feat
      m_merge
    else
      printf 'h\303\251re\n\n# kept\n' > "$W/msg"
      m_merge --message-file "$W/msg"
    fi
    expect_status 0 merged
    m_make "$W/msg" "$(m_seconds)"
    m_expect_dev "$M" "refs/heads/dev ($how message; the landed bytes: $(cr_git -C "$REPO" cat-file commit refs/heads/dev | tr '\n' '|'))"
    rm -rf "$REPO" "$L" "$W/marker" "$W/merger.log"
  done
  return 0
}

# a missing or negative date counts as 0; one in the future or too large for git is `refused`
fx_M29() {
  local c d0 f0 dd fd want far=99999999999999999999 farther
  farther=$(head -c 5000 /dev/zero | tr '\0' 9)
  m_setup
  mkchecks 'a true\n'
  printf "Merge branch 'feat' into dev\n" > "$W/msg"
  d0=$D f0=$F
  for c in " 1700000000 +0200| 1600000000 -0700|1700000000" "| -5 +0000|0" " -9 +0000| 77 +0000|77"     " 5 +0000| $(($(date +%s) + 90000)) +0000|refused" " 5 +0000| $far +0000|refused" " $far +0000| 5 +0000|refused" " $farther +0000| 5 +0000|refused"; do
    IFS='|' read -r dd fd want <<< "$c"
    dd=$(m_dated "$d0" "$dd") && fd=$(m_dated "$f0" "$fd") || fail "cannot make the commits"
    fd=$(cr_git -C "$REPO" cat-file commit "$fd" | sed "s/^parent .*/parent $dd/" | cr_git -C "$REPO" hash-object -t commit -w --stdin --literally) || fail "cannot make the source"
    m_refs "$dd" "$fd"
    rm -rf "$L" "$W/marker" "$W/merger.log"
    m_merger conforming
    m_merge
    if [ "$want" = refused ]; then
      m_expect_refused
      expect_eq "$(ledger_files)" "" "the records of the ledger (${c:0:60})"
    else
      expect_status 0 merged
      m_make "$W/msg" "$want"
      m_expect_dev "$M" "refs/heads/dev for $c (the landed bytes: $(cr_git -C "$REPO" cat-file commit refs/heads/dev | tr '\n' '|'))"
    fi
  done
  return 0
}

# the second of two calls is `busy` and leaves the commit of the first held; a killed one leaves its ref
fx_M30() {
  local dur
  dur=$(cr_dur 6)
  m_setup
  mkchecks "a sleep $dur\n"
  m_merger conforming
  gate_bg m merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" -- "${MGR[@]}"
  wait_until 20 alive "sleep $dur" || fail "the step of the merge did not start within 20 seconds"
  m_merge
  expect_status 1 busy
  alive "sleep $dur" || fail "the step of the first merge ended before the second one: this host is too slow for the fixture"
  expect_eq "$(m_previews | wc -l | tr -d ' ')" 1 "the number of held commits (the one of the first call)"
  gate_wait m
  expect_status 0 merged
  m_expect_no_previews
  m_refs "$D" "$F"
  rm -f "$W/merger.log"
  m_merger conforming --wait "$W/go"
  gate_bg k merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" -- "${MGR[@]}"
  wait_until 20 test -s "$W/merger.log" || fail "the merger did not start within 20 seconds"
  kill -9 "$BG_PID"
  gate_wait k
  : > "$W/go"
  m_merger conforming
  m_merge
  expect_status 0 merged
  m_expect_dev "$(m_subjects)" "refs/heads/dev (the commit that the records name)"
  return 0
}

# the target is M, so the merger's exit status does not matter
fx_M31() {
  m_setup
  mkchecks 'a true\n'
  m_merger conforming --exit 3
  m_merge
  expect_status 0 merged
  m_expect_dev "$(m_subjects)" "refs/heads/dev (the commit that the records name)"
  return 0
}

# the record appears between step 3 and the pending record: found under the lock of the key
fx_M32() {
  m_setup
  m_other
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-a"; CHECKS_A=$CHECKS
  mkchecks 'a true\n# b\n' "$W/checks-b"; DGB=$(digest "$CHECKS")
  m_slow
  m_merger conforming
  gate_bg m merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" --remote slow -- "${MGR[@]}"
  wait_until 20 test -e "$W/asked" || fail "the merge did not ask the remote within 20 seconds"
  gate run --commit "$X" --checks "$CHECKS_A"
  expect_status 0 pass
  : > "$W/go"
  gate_wait m
  m_expect_refused
  [ -z "$(find "$(m_key "$DGB")" -name '*.json' 2>/dev/null)" ] || fail "the merge wrote a record under B's digest"
  return 0
}

# an aborted run of one principal and the pass of another verify in the ledger, and CI refuses them
fx_M33() {
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  printf "Merge branch 'feat' into dev\n" > "$W/msg"
  m_make "$W/msg" "$(m_seconds)"
  cr_git -C "$REPO" update-ref refs/heads/tested "$M" || fail "cannot hold the commit"
  m_abort "$M"
  m_merger conforming
  m_merge --key "$KEY2" --remote "$REM"
  m_expect_refused
  gate check --commit "$M" --checks "$CHECKS"
  expect_status 0 pass
  expect_eq "$(m_ci "$M")" rejected "CI on the commit"
  return 0
}

# the missing records are pushed also when the call writes none
fx_M34() {
  m_setup
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  m_merger refusing
  m_merge
  expect_status 1 refused
  rm -f "$W/marker"
  m_merger conforming
  printf '#!/bin/sh\nexit 1\n' > "$REM/hooks/pre-receive" && chmod 755 "$REM/hooks/pre-receive" || fail "cannot make the hook"
  m_merge --remote "$REM"
  m_expect_refused
  rm -f "$REM/hooks/pre-receive"
  m_merge --remote "$REM"
  expect_status 0 merged
  expect_eq "$(m_ci "$(m_rev refs/heads/dev)")" accepted "CI on the new dev"
  return 0
}

# a pass under none, a trust set that is not the target's, and another principal's record of another commit
fx_M35() {
  local tr=$W/trust tip
  m_setup
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  m_merger conforming
  m_merge --sandbox none --remote "$REM"
  m_expect_refused
  mkdir "$tr" && for f in allowed_signers sandbox_profiles envs; do cr_git -C "$REPO" show "$D:.check-record/$f" > "$tr/$f" || fail "cannot copy the trust set"; done
  cr_signers_line k-other >> "$tr/allowed_signers"; echo >> "$tr/allowed_signers"
  mkchecks 'a true\n# trust\n'
  snap_ledger
  m_merge --trust "$tr" --key "$KEY2" --remote "$REM"
  expect_status 2 -
  expect_ledger_unchanged
  m_expect_dev "$D"
  m_expect_merger_not_run
  m_expect_no_previews
  rm -rf "$REPO" "$REM" "$L"
  m_setup_k
  mkremote || fail "mkremote failed"
  m_other
  gate run --commit "$X" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  tip=$(m_tip)
  m_merge --remote "$REM"
  m_expect_refused
  expect_eq "$(ledger_files)" "" "the records of this ledger"
  expect_eq "$(m_tip)" "$tip" "the record ref"
  expect_eq "$(m_ci "$X")" accepted "CI on the commit that was there first"
  return 0
}

# the record of another commit reaches the ref during the gate. Both runs know an earlier record, so no late root is the reason.
fx_M36() {
  local y dur; dur=$(cr_dur 8)
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-a"; CHECKS_A=$CHECKS
  mkchecks "a sleep $dur\n" "$W/checks-b"
  m_other
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$B0") || fail "cannot make the commit"
  gate run --commit "$y" --checks "$CHECKS_A" --ledger "$FX/ledger-y" --remote "$REM"
  expect_status 0 pass
  m_merger conforming
  gate_bg m merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" --remote "$REM" -- "${MGR[@]}"
  wait_until 20 alive "sleep $dur" || fail "the step of the merge did not start within 20 seconds"
  gate run --commit "$X" --checks "$CHECKS_A" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  alive "sleep $dur" || fail "the step of the merge ended before the other pass was pushed: this host is too slow for the fixture"
  gate_wait m
  m_expect_refused
  m_expect_record "$(m_key "$(digest "$CHECKS")")" pass
  return 0
}

# the name of a record, and a file that is not readable
fx_M37() {
  local text t c
  m_setup
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  m_merger conforming
  for text in '{}' '{"payload":"e30=","payloadType":"application/vnd.in-toto+json","signatures":[{"keyid":"","sig":""}]}' deep; do
    if [ "$text" = deep ]; then head -c 200000 /dev/zero | tr '\0' '['; else printf '%s' "$text"; fi > "$W/planted"
    rm -f "$FX/plant-index"
    GIT_INDEX_FILE=$FX/plant-index cr_git -C "$REM" update-index --add --cacheinfo \
      "100644,$(cr_git -C "$REM" hash-object -w "$W/planted"),$D/$(digest "$CHECKS")/none/qargi-00000000000000a2/0000.pending.json" &&
      t=$(GIT_INDEX_FILE=$FX/plant-index cr_git -C "$REM" write-tree) && c=$(cr_git -C "$REM" commit-tree "$t" -m planted) &&
      cr_git -C "$REM" update-ref "refs/check-record/2/$T" "$c" || fail "cannot plant the file"
    m_merge --remote "$REM"
    m_expect_refused
    expect_eq "$(ledger_files)" "" "the records of the ledger (${text:0:30})"
    expect_eq "$(m_tip)" "$c" "the record ref (${text:0:30})"
    grep -qF "none/qargi-00000000000000a2/0000.pending.json" "$ERR" || fail "the message does not name the file (${text:0:30}): $(cr_tail "$ERR")"
  done
  return 0
}

# another signer's pass names this checks file and says that another command ran: the digest alone does not show it
fx_M38() {
  local dg pb
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'; dg=$(digest "$CHECKS")
  printf "Merge branch 'feat' into dev\n" > "$W/msg"
  m_make "$W/msg" "$(m_seconds)"
  cr_git -C "$REPO" update-ref refs/heads/tested "$M" || fail "cannot hold the commit"
  gate run --commit "$M" --checks "$CHECKS" --ledger "$L2" --key "$KEY2"
  expect_status 0 pass
  pb=$(rget "$(keydir "$T" "$D" "$dg" none "$L2")/0001.pass.json" /runner/signer) || fail "the record names no signer"
  plant_forged "$T" "$(keydir "$T" "$D" "$dg" none "$L2")" "$D/$dg/none/$pb" "$KEY2" 'r["steps"][0]["command"] = "echo a"'
  expect_eq "$(m_ci "$M")" accepted "CI, given the digest alone"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_refused
  expect_eq "$(m_ci "$M")" accepted "CI, given the digest alone, after the merge"
  return 0
}

# pushed, the older pass would be a late root and CI would refuse M for good (spec 9.7, rule 2)
fx_M39() {
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  m_offline "$CHECKS"
  m_first "$CHECKS"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_held "$CHECKS"
}

# the pass names a fail that was deleted from the ref: it is pushed, so that CI sees the gap (spec 9.7, rule 2)
fx_M40() {
  local y t
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a false\n' "$W/checks-f"
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$BK") || fail "cannot make the commit"
  gate run --commit "$y" --checks "$CHECKS" --ledger "$FX/ledger-y" --remote "$REM"
  expect_status 1 fail
  mkchecks 'a true\n'
  m_merger refusing
  m_merge --remote "$REM"
  expect_status 1 refused
  m_expect_record "$(m_key "$(digest "$CHECKS")")" pass
  t=$(rhash "$(m_key "$(digest "$CHECKS")")/0001.pass.json")
  cr_git -C "$REM" update-ref -d "refs/check-record/2/$T" || fail "cannot delete the record ref"
  rm -f "$W/marker"
  m_first "$CHECKS"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_refused
  [ "$(m_tip)" != "$TIP" ] || fail "nothing was pushed"
  cr_git -C "$REM" cat-file blob "$(m_tip):$D/$(digest "$CHECKS")/none/qargi-00000000000000a1/0001.pass.json" > "$W/pushed" && [ "$(rhash "$W/pushed")" = "$t" ] || fail "the pass that names the fail was not pushed"
  expect_eq "$(m_ci "$M")" rejected "CI, which sees the gap"
}

# a fail is always published, also one on another base (spec 9.7, rule 2)
fx_M41() {
  local port=$FIX_PORT y f
  m_setup_k
  mkremote || fail "mkremote failed"
  # shellcheck disable=SC2016
  mkchecks 'a test "$FIX_PORT" != 0\n'; f=$D/$(digest "$CHECKS")/none/qargi-00000000000000a1/0001.fail.json
  m_first "$CHECKS"
  m_merger conforming
  FIX_PORT=0
  m_merge --remote "$REM"
  FIX_PORT=$port
  expect_status 1 fail
  m_expect_merger_not_run
  cr_git -C "$REM" cat-file -e "$(m_tip):$f" || fail "the fail was not pushed"
  expect_eq "$(m_ci "$M")" rejected "CI after the fail"
  rm -rf "$L" "$L2"
  cr_git -C "$REM" update-ref -d "refs/check-record/2/$T" || fail "cannot delete the record ref"
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$BK") || fail "cannot make the commit"
  FIX_PORT=0
  gate run --commit "$y" --checks "$CHECKS"
  FIX_PORT=$port
  expect_status 1 fail
  m_offline "$CHECKS"
  m_first "$CHECKS"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_refused
  cr_git -C "$REM" cat-file -e "$(m_tip):$BK/${f#*/}" || fail "the fail on the other base was not pushed"
}

# as M39 under another digest: a push takes every record of the tree, so this call's own pass stays too (spec 9.7, rule 2)
fx_M42() {
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n# old\n' "$W/checks-old"
  m_offline "$CHECKS"
  mkchecks 'a true\n'
  m_first "$CHECKS"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_held "$CHECKS"
  m_expect_record "$(m_key "$(digest "$CHECKS")")" pass
}

# the push at the end of the gate phase follows the same rule (spec 9.7, rule 2)
fx_M43() {
  local oid p
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n# old\n' "$W/checks-old"
  m_offline "$CHECKS"
  mkchecks 'a true\n'
  m_first "$CHECKS"
  m_slow
  m_merger conforming
  gate_bg m merge --into dev --from feat --checks "$CHECKS" --remote slow -- "${MGR[@]}"
  wait_until 20 test -e "$W/asked" || fail "the merge did not ask the remote within 20 seconds"
  oid=$(cr_git -C "$REPO" rev-parse "$F:f.txt") && p=$REPO/.git/objects/${oid:0:2}/${oid:2} && mv "$p" "$W/blob" || fail "cannot take the blob of f.txt away"
  : > "$W/go"
  gate_wait m
  mv "$W/blob" "$p" || fail "cannot put the blob of f.txt back"
  expect_status 1 error
  m_expect_record "$(m_key "$(digest "$CHECKS")")" aborted
  expect_eq "$(m_tip)" "$TIP" "the record ref"
  expect_eq "$(m_ci "$M")" accepted "CI after the merge"
}

# the target has no valid trust set, so CI accepts nothing on it (spec 6.1)
fx_M44() {
  local tr=$W/trust f
  m_setup
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  mkdir "$tr" && for f in allowed_signers sandbox_profiles envs; do cr_git -C "$REPO" show "$D:.check-record/$f" > "$tr/$f" || fail "cannot copy the trust set"; done
  f=$(mkc "$REPO" "$D" 'no trust set' .check-record/allowed_signers=- .check-record/sandbox_profiles=- .check-record/envs=-) || fail "cannot make the commit"
  m_refs "$f" "$(mkc "$REPO" "$f" 'feature' 'f.txt=feature\n')"
  m_merger conforming
  m_merge --trust "$tr" --remote "$REM"
  expect_status 2 -
  expect_eq "$(ledger_files)" "" "the records of the ledger"
  m_expect_dev "$D"
  m_expect_merger_not_run
  m_expect_no_previews
}

# the pending record of a killed run on another base: CI counts it as a fail, so all is pushed (spec 9.7, rule 2)
fx_M45() {
  local y dur p; dur=$(cr_dur 30)
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks "a sleep $dur\n" "$W/checks-k"; p=$BK/$(digest "$CHECKS")/none/qargi-00000000000000a1/0000.pending.json
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$BK") || fail "cannot make the commit"
  gate_bg k run --commit "$y" --checks "$CHECKS"
  wait_until 20 alive "sleep $dur" || fail "the step did not start within 20 seconds"
  kill -9 "$BG_PID"
  gate_wait k
  mkchecks 'a true\n'
  m_offline "$CHECKS"
  m_first "$CHECKS"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_refused
  cr_git -C "$REM" cat-file -e "$(m_tip):$p" || fail "the pending record of the killed run was not pushed"
}

# During this merge's step somebody else lands the same branches. BEFORE, if set, runs first. Sets B, their merge commit, and TIP.
m_beside() {
  local own=$REPO
  m_merger conforming
  gate_bg m merge --into dev --from feat --checks "$W/checks-slow" --remote "$REM" -- "${MGR[@]}"
  wait_until 20 alive "sleep $DUR" || fail "the step of the merge did not start within 20 seconds"
  [ -z "${BEFORE:-}" ] || $BEFORE || fail "$BEFORE failed"
  rm -rf "$FX/b" "$L2"
  cr_git clone -q "$own" "$FX/b" && cr_git -C "$FX/b" update-ref refs/heads/dev "$D" && cr_git -C "$FX/b" update-ref refs/heads/feat "$F" &&
    cr_git -C "$FX/b" config user.name 'Somebody Else' && cr_git -C "$FX/b" config user.email else@example.invalid || fail "cannot make the second clone"
  REPO=$FX/b
  m_merger conforming --marker "$W/marker-b" --log "$W/merger-b.log"
  m_merge --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 merged
  B=$(m_rev refs/heads/dev); TIP=$(m_tip)
  expect_eq "$(m_ci "$B")" accepted "CI on the merge of the other seat"
  REPO=$own
  alive "sleep $DUR" || fail "the step of the merge ended before the other one landed: this host is too slow for the fixture"
  gate_wait m
  m_expect_refused
}

# the second one's records stay, but a fail or a pass that names a deleted record goes out (spec 9.7, rule 1)
fx_M46() {
  local y ref own p part
  DUR=$(cr_dur 10)
  m_setup_k
  mkremote || fail "mkremote failed"
  ref=refs/check-record/2/$T
  mkchecks "a sleep $DUR\n" "$W/checks-slow"
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$BK") || fail "cannot make the commit"
  mkchecks 'a false\n' "$W/checks-f"
  mkchecks 'a true\n'
  m_beside
  expect_eq "$(m_tip)" "$TIP" "the record ref"
  own=$REPO; REPO=$FX/b
  expect_eq "$(m_ci "$B")" accepted "CI on the first commit after the second merge"
  REPO=$own
  p=$D/$(digest "$W/checks-slow")/none/qargi-00000000000000a1/0001.pass.json
  for part in fail gap; do
    rm -rf "$L"
    cr_git -C "$REM" update-ref -d "$ref" || fail "cannot delete the record ref"
    BEFORE=
    if [ "$part" = fail ]; then gate run --commit "$y" --checks "$W/checks-f"; expect_status 1 fail
    else gate run --commit "$y" --checks "$CHECKS" --ledger "$FX/ledger-y" --remote "$REM"; expect_status 0 pass; BEFORE=m_drop_ref; fi
    m_beside
    cr_git -C "$REM" cat-file -e "$(m_tip):$p" || fail "the records of the second merge were not pushed ($part)"
  done
}
m_drop_ref() { cr_git -C "$REM" update-ref -d "refs/check-record/2/$T"; }

# CI does not accept M yet, so there is nothing to protect (spec 9.7, rule 2)
fx_M47() {
  local y
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  m_offline "$CHECKS"
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$BK") || fail "cannot make the commit"
  gate run --commit "$y" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  rm -f "$W/marker"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_refused
  cr_git -C "$REM" cat-file -e "$(m_tip):$D/$(digest "$CHECKS")/none/$PA/0001.pass.json" || fail "the older pass was not pushed"
}

# `merge` lands only what it tested, also when the branch commit has a pass; the ways by hand end with a commit that CI accepts (spec 12.2)
fx_M48() {
  local n
  m_setup_k
  mkremote || fail "mkremote failed"
  n=$(mkct "$REPO" "$T" 'a merge by hand' "$D" "$F") || fail "cannot make the merge commit"
  mkchecks 'a true\n' "$W/checks-a"; mkchecks 'a true\n# b\n' "$W/checks-b"; CHECKS=$W/checks-a
  m_merger conforming
  gate run --commit "$F" --checks "$CHECKS"
  expect_status 0 pass
  m_merge --remote "$REM"
  m_expect_refused
  expect_eq "$(m_tip)" "" "the record ref"
  gate run --commit "$n" --checks "$W/checks-b" --remote "$REM"
  expect_status 0 pass
  expect_eq "$(m_ci_file "$n")" accepted "CI on the merge by hand, after the pass of the branch was pushed"
  rm -rf "$L"
  cr_git -C "$REM" update-ref -d "refs/check-record/2/$T" || fail "cannot delete the record ref"
  gate run --commit "$F" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  expect_eq "$(m_ci_file "$F")" accepted "CI on the branch commit"
  for n in "$L $KEY" "$L2 $KEY2"; do
    m_merge --ledger "${n% *}" --key "${n#* }" --remote "$REM"
    m_expect_refused
    [ "${n% *}" = "$L" ] || expect_eq "$(ledger_files "$L2")" "" "the records of the other ledger"
  done
  for n in "$L $KEY" "$L2 $KEY2"; do
    M=$(mkct "$REPO" "$T" "a merge by hand" "$D" "$F")
    gate run --commit "$M" --checks "$CHECKS" --ledger "${n% *}" --key "${n#* }" --remote "$REM"
    expect_status 0 pass
    expect_eq "$(m_ci_file "$M")" accepted "CI on the merge by hand (${n##*/})"
    m_land "$M"
  done
}

# F's pass reaches the ref during the step. Both know an earlier record, so no late root is the reason (spec 9.7, rule 1).
fx_M49() {
  local dur y; dur=$(cr_dur 6)
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-a"
  mkchecks "a sleep $dur\n" "$W/checks-slow"
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$BK") || fail "cannot make the commit"
  gate run --commit "$y" --checks "$W/checks-a" --ledger "$FX/ledger-y" --remote "$REM"
  expect_status 0 pass
  m_merger conforming
  gate_bg m merge --into dev --from feat --checks "$CHECKS" --remote "$REM" -- "${MGR[@]}"
  wait_until 20 alive "sleep $dur" || fail "the step of the merge did not start within 20 seconds"
  CHECKS=$W/checks-a
  gate run --commit "$F" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  alive "sleep $dur" || fail "the step of the merge ended first: this host is too slow for the fixture"
  TIP=$(m_tip)
  gate_wait m
  m_expect_refused
  expect_eq "$(m_tip)" "$TIP" "the record ref"
  expect_eq "$(m_ci "$F")" accepted "CI on the branch commit"
}

# the merge's pending record is on the ref already: its end is pushed, as in O43 (spec 9.7, rule 1)
fx_M50() {
  local dur y k p; dur=$(cr_dur 8)
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks "a sleep $dur\n" "$W/checks-slow"; p=$D/$(digest "$CHECKS")/none/qargi-00000000000000a1
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$BK") || fail "cannot make the commit"
  m_merger conforming
  gate_bg m merge --into dev --from feat --checks "$CHECKS" --remote "$REM" -- "${MGR[@]}"
  wait_until 20 alive "sleep $dur" || fail "the step of the merge did not start within 20 seconds"
  mkchecks 'a true\n'
  gate run --commit "$y" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  cr_git -C "$REM" cat-file -e "$(m_tip):$p/0000.pending.json" || skip "a push of this implementation leaves out the pending record of another run"
  M=$(m_previews); M=${M##* }
  k=$(mkct "$REPO" "$T" 'a merge of the merge' "$D" "$M") || fail "cannot make the commit"
  gate run --commit "$k" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  alive "sleep $dur" || fail "the step of the merge ended first: this host is too slow for the fixture"
  gate_wait m
  m_expect_refused
  cr_git -C "$REM" cat-file -e "$(m_tip):$p/0001.pass.json" || fail "the end of the merge's run was not pushed: $(cr_tail "$ERR")"
  expect_eq "$(m_ci "$k")" accepted "CI on the other commit"
}

# the ref names F at the second fetch and no longer from fetch N on: `merged` only when CI accepts M (spec 9.7, rule 1)
fx_M51() {
  local n y old new
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-a"; mkchecks 'a true\n# b\n'
  y=$(mkct "$REPO" "$T" 'the same tree on another base' "$BK") || fail "cannot make the commit"
  gate run --commit "$y" --checks "$W/checks-a" --ledger "$FX/ledger-y" --remote "$REM"
  expect_status 0 pass
  old=$(m_tip)
  gate run --commit "$F" --checks "$W/checks-a" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  new=$(m_tip)
  cat > "$W/upload-pack" <<SH
#!/bin/bash
echo >> "$W/fetches"
case \$(wc -l < "$W/fetches") in
  2) git --git-dir="$REM" update-ref "refs/check-record/2/$T" $new ;;
  "\$(cat "$W/n")") git --git-dir="$REM" update-ref "refs/check-record/2/$T" $old ;;
esac
exec git-upload-pack "\$@"
SH
  chmod 755 "$W/upload-pack" && cr_git -C "$REPO" config remote.moving.url "$REM" && cr_git -C "$REPO" config remote.moving.uploadpack "$W/upload-pack" ||
    fail "cannot make the remote"
  for n in 3 4 5; do
    rm -rf "$L" "$W/fetches" "$W/marker" "$W/merger.log"
    echo "$n" > "$W/n"
    m_refs "$D" "$F"
    cr_git -C "$REM" update-ref "refs/check-record/2/$T" "$old" || fail "cannot set the record ref"
    m_merger conforming
    m_merge --remote moving
    [ "$WORD" = refused ] || expect_status 0 merged
    [ "$WORD" = refused ] || expect_eq "$(m_ci "$(m_rev refs/heads/dev)")" accepted "CI on the merge commit (fetch $n)"
  done
}

# the ways by hand of docs/flow/gate.md for every place where the records can be (spec 12.2)
fx_M52() {
  local part c
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-a"; mkchecks 'a true\n# b\n' "$W/checks-b"; mkchecks 'a true\n# c\n' "$W/checks-c"
  CHECKS=$W/checks-a
  for part in ref ledger branch-ref branch-ledger; do
    rm -rf "$L" "$W/marker" "$W/merger.log"
    cr_git -C "$REM" update-ref -d "refs/check-record/2/$T"
    c=$F
    case $part in
      ref) m_merger refusing; m_merge --remote "$REM"; expect_status 1 refused ;;
      ledger) m_offline "$CHECKS" ;;
      branch-ref) gate run --commit "$F" --checks "$CHECKS" --remote "$REM"; expect_status 0 pass ;;
      *) gate run --commit "$F" --checks "$CHECKS"; expect_status 0 pass ;;
    esac
    case $part in ref|ledger) c=$(m_subjects); gate run --commit "$F" --checks "$W/checks-b"; expect_status 0 pass ;; esac
    rm -f "$W/marker" "$W/merger.log"
    m_merger conforming
    m_merge
    m_expect_refused
    m_check "$c" pass
    m_merge --remote "$REM"
    m_expect_refused
    case $part in
      ref) expect_eq "$(m_ci_file "$F")" rejected "CI on the branch commit while the ref names M" ;;
      *ledger)
        expect_eq "$(m_ci_file "$c")" rejected "CI before the pass is on the remote ($part)"
        gate run --commit "$c" --checks "$W/checks-c" --remote "$REM"
        expect_status 0 pass ;;
    esac
    expect_eq "$(m_ci_file "$c")" accepted "CI on the commit that can be landed ($part)"
    m_land "$c"
  done
}

# the pass is one of weaker checks: the check before a landing by hand says no until a run with the merge's own passes
fx_M53() {
  local part
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-weak"
  for part in false true; do
    rm -rf "$L"
    cr_git -C "$REM" update-ref -d "refs/check-record/2/$T"
    mkchecks "a true\nb $part\n"
    gate run --commit "$F" --checks "$W/checks-weak" --remote "$REM"
    expect_status 0 pass
    m_merger conforming
    m_merge
    m_expect_refused
    m_merge --remote "$REM"
    m_expect_refused
    m_check "$F" none
    expect_eq "$(m_ci_file "$F")" rejected "CI on a pass of other checks"
    gate run --commit "$F" --checks "$CHECKS" --remote "$REM"
    if [ "$part" = true ]; then
      expect_status 0 pass
      m_check "$F" pass
      expect_eq "$(m_ci_file "$F")" accepted "CI after the run with the checks of the merge"
    else
      expect_status 1 fail
      m_check "$F" fail
      expect_eq "$(m_ci_file "$F")" rejected "CI after the fail"
    fi
  done
}

# spec 12.2: the ledger has the pass of the branch commit, the ref names somebody else's merge commit. The refusal must come before any record is pushed.
# An empty commit on the source keeps the tree and the base; one that changes the content, or any on the target, gives a new key.
fx_M54() {
  local e tip
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-a"; mkchecks 'a true\n# b\n' "$W/checks-b"; CHECKS=$W/checks-a
  m_other
  gate run --commit "$X" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  tip=$(m_tip)
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_refused
  expect_eq "$(ledger_files)" "" "the records of this ledger"
  gate run --commit "$F" --checks "$CHECKS"
  expect_status 0 pass
  snap_ledger
  m_merge --remote "$REM"
  m_expect_refused
  expect_ledger_unchanged
  expect_eq "$(m_tip)" "$tip" "the record ref"
  expect_eq "$(m_ci_file "$F")" rejected "CI on the branch commit"
  gate run --commit "$F" --checks "$W/checks-b" --remote "$REM"
  expect_status 1 refused
  e=$(mkct "$REPO" "$T" 'an empty commit' "$F") && cr_git -C "$REPO" update-ref refs/heads/feat "$e" || fail "cannot make the commit"
  m_merge --remote "$REM"
  m_expect_refused
  m_refs "$D" "$(mkc "$REPO" "$F" 'more' 'g.txt=more\n')"
  m_merge --remote "$REM"
  expect_status 0 merged
  m_refs "$(mkct "$REPO" "$(treeof "$D")" 'an empty commit on the target' "$D")" "$F"
  m_merge --remote "$REM"
  expect_status 0 merged
}

# as M38 for F: the check before a landing by hand has to compare the steps, not the digest (spec 12.2)
fx_M55() {
  local dg k pa f
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'; dg=$(digest "$CHECKS"); k=$(keydir "$T" "$D" "$dg" none)
  gate run --commit "$F" --checks "$CHECKS"
  expect_status 0 pass
  m_check "$F" pass
  pa=$(rget "$k/0001.pass.json" /runner/signer) || fail "the record names no signer"
  plant_forged "$T" "$k" "$D/$dg/none/$pa" "$KEY" 'r["steps"][0]["command"] = "echo a"'
  m_merger conforming
  m_merge --ledger "$L2" --key "$KEY2" --remote "$REM"
  m_expect_refused
  expect_eq "$(m_ci "$F")" accepted "CI, given the digest alone"
  expect_eq "$(m_ci_file "$F")" rejected "CI, given the checks file"
  for f in "$FX"/forged/*; do cat "$f" > "$k/${f##*/}" || fail "cannot put the forged records into the ledger"; done
  nohook all
  m_merge
  m_expect_refused
  m_check "$F" invalid
}

# a record of version 1 for the key of M, in the ledger or in the history of its ref: nothing is run, recorded, pushed or landed (spec 9.5)
fx_M56() {
  local old=$L/check-record-1
  m_setup
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  m_merger conforming
  mkdir -p "$old/$T/$D/$SHA_NONE/none" && printf x > "$old/$T/$D/$SHA_NONE/none/0001.fail.json" || fail "cannot make the old record"
  m_merge
  m_expect_refused
  expect_eq "$(ledger_files)" "" "the records of the ledger"
  mv "$old" "$W/old-ledger" || fail "cannot take the old ledger away"
  printf x > "$W/old"
  plant_ref "refs/check-record/1/$T" "check-record/1 $T" - "$D/$SHA_NONE/none/qargi-00000000000000a1/0001.fail.json=$W/old"
  plant_ref "refs/check-record/1/$T" "check-record/1 $T" "$PLANTED" "$S1/$SHA_NONE/none/qargi-00000000000000a1/0001.fail.json=$W/old"
  m_merge --remote "$REM"
  m_expect_refused
  expect_eq "$(ledger_files)" "" "the records of the ledger after the merge with a remote"
  expect_eq "$(m_tip)" "" "the record ref"
  m_merge
  expect_status 0 merged
}

# one that appears while the steps run stops the merge before the merger (spec 12, step 5)
fx_M57() {
  local dur part
  m_setup
  mkremote || fail "mkremote failed"
  m_merger conforming
  printf x > "$W/old"
  for part in ledger remote; do
    dur=$(cr_dur 4)
    mkchecks "a sleep $dur\n"
    gate_bg m merge --into dev --from feat --checks "$CHECKS" --remote "$REM" -- "${MGR[@]}"
    wait_until 20 alive "sleep $dur" || fail "the step of the merge did not start within 20 seconds"
    if [ "$part" = ledger ]; then
      mkdir -p "$L/check-record-1/$T/$D/$SHA_NONE/none" && cp "$W/old" "$L/check-record-1/$T/$D/$SHA_NONE/none/0000.pending.json" || fail "cannot make the old record"
    else
      plant_ref "refs/check-record/1/$T" "check-record/1 $T" - "$D/$SHA_NONE/none/qargi-00000000000000a1/0000.pending.json=$W/old"
    fi
    alive "sleep $dur" || fail "the step ended before the old record was made: this host is too slow for the fixture"
    gate_wait m
    m_expect_refused
    m_expect_record "$(m_key "$(digest "$CHECKS")")" pass
    rm -rf "$L/check-record-1"
  done
  return 0
}

# one ref named refs/check-record/2 makes the server refuse the record refs of every tree: the pass stands in the ledger, a run says that its push
# failed, and a merge does not land (spec 9.3; 12, step 5; 14)
fx_M58() {
  m_setup
  mkremote || fail "mkremote failed"
  cr_git -C "$REM" update-ref refs/check-record/2 "$B0" || fail "cannot plant the ref"
  m_merger conforming
  mkchecks 'a true\n'
  gate run --commit "$F" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  [ -s "$ERR" ] || fail "stderr does not report the failed push"
  gate merge --into dev --from feat --checks "$CHECKS" --remote "$REM" -- "${MGR[@]}"
  m_expect_refused
  m_expect_record "$(m_key "$(digest "$CHECKS")")" pass
  [ -z "$(m_tip)" ] || fail "rem.git holds a record ref below the planted one"
  expect_eq "$(cr_git -C "$REM" rev-parse refs/check-record/2)" "$B0" "the planted ref"
}

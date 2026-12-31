# shellcheck shell=bash source=../lib.sh
# Group M of the check-record/1 conformance suite: merge (spec 11.3 and 12; fixtures-plan section 17). M01 to M55, M05b, M05c and M07b; M14 is
# M14a and M14b. ERRATA.md E6 says which of them differ from the plan or go beyond it.
#
# Setup of every fixture (m_setup): the repository of mkfixrepo, branch refs/heads/dev at D = S1 (it holds the trust set of B0), branch
# refs/heads/feat at F (a child of D that adds f.txt), and T, the tree of `merge --no-ff` of D and F. M is the merge commit that the
# implementation builds, tests and hands to the merger.
# The merger scripts are in mergers/ (conforming, refusing, own-merge, squash; common.sh holds what they share). A fixture
# hands one to the implementation as the merger argv, with the placeholders {expect-commit} and {expect-base} in it:
#     merge --into dev --from feat --checks FILE -- bash mergers/VARIANT.sh --repo R --into refs/heads/dev --from refs/heads/feat \
#           --marker W/marker --log W/merger.log --expect-commit {expect-commit} --expect-base {expect-base}
# The merger touches W/marker as soon as it starts, so "the merger never ran" is "W/marker does not exist", and it writes what it
# received and did to W/merger.log.
#
# Where a fixture needs another commit with the key of M (tree T, first parent D) the harness builds one itself (mkct T D F). It has the
# parents of M too: a commit with another first parent would have another base, and its records would be invalid.

# ---- helpers (not fixtures: their names do not match fx_<ID>) ------------------------------------------------------------------------

# m_rev REF: the commit a ref names in the real repository (empty when it does not exist).
m_rev() { cr_git -C "$REPO" rev-parse --verify --quiet "$1^{commit}" 2>/dev/null || :; }
# m_parents COMMIT: its parents, space separated.
m_parents() { cr_git -C "$REPO" rev-list --parents -n 1 "$1" | cut -d' ' -f2-; }
# m_previews: the preview refs of the real repository, one per line.
m_previews() { cr_git -C "$REPO" for-each-ref --format='%(refname) %(objectname)' refs/check-record/preview/; }
# m_refs DEV FEAT: point refs/heads/dev and refs/heads/feat at these commits; D and F name them.
m_refs() {
  D=$1; F=$2
  cr_git -C "$REPO" update-ref refs/heads/dev "$D" || fail "cannot set refs/heads/dev"
  cr_git -C "$REPO" update-ref refs/heads/feat "$F" || fail "cannot set refs/heads/feat"
}
# m_tree: T, the tree of `merge --no-ff` of D and F (it fails the fixture when the merge conflicts).
m_tree() { T=$(cr_git -C "$REPO" merge-tree --write-tree "$D" "$F") || fail "the harness merge of dev and feat conflicts"; }
# m_setup: the repository, D, F and T as described at the top. It skips when git cannot do `merge-tree --write-tree` (git 2.38).
m_setup() {
  mkfixrepo
  cr_git -C "$REPO" merge-tree --write-tree "$S1" "$S1" >/dev/null 2>&1 || skip "git does not know merge-tree --write-tree (git 2.38 or newer)"
  M_INTO=dev; M_FROM=feat
  m_refs "$S1" "$(mkc "$REPO" "$S1" 'feature' 'f.txt=feature\n')"
  m_tree
}
# m_merger VARIANT [OPTION...]: MGR, the merger argv (the script of mergers/, its common options, OPTION... and the two placeholders).
# M_NO_PLACEHOLDER=commit or =base leaves that placeholder out (M05, M05b).
m_merger() {
  local v=$1 c='{expect-commit}' b='{expect-base}' none=0000000000000000000000000000000000000000; shift
  case ${M_NO_PLACEHOLDER:-} in commit) c=$none ;; base) b=$none ;; esac
  MGR=(bash "$CR_DIR/mergers/$v.sh" --repo "$REPO" --into refs/heads/dev --from refs/heads/feat --marker "$W/marker" --log "$W/merger.log" "$@" --expect-commit "$c" --expect-base "$b")
}
# m_merge ARGS...: gate merge --into $M_INTO --from $M_FROM --checks $CHECKS ARGS... -- MGR...
m_merge() { gate merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" "$@" -- "${MGR[@]}"; }
# m_key DIGEST [ENV]: the key directory of (T, D, DIGEST, ENV).
m_key() { keydir "$T" "$D" "$1" "${2:-none}"; }
# m_expect_record KEYDIR RESULT: the key directory holds a record NNNN.RESULT.json.
m_expect_record() { compgen -G "$1/*.$2.json" >/dev/null || fail "no $2 record in the key directory ${1#"$L"/}"; }
# m_ledger_has: the ledger holds a record file (the pending record of a run that has started).
m_ledger_has() { [ -n "$(ledger_files)" ]; }
# m_subjects: the subject commits that the records of the ledger name, sorted, each once.
m_subjects() {
  local f
  while IFS= read -r f; do jget "$f" /subject/commit || fail "$f names no subject commit"; echo; done < <(find "$L" -name '[0-9]*.json' -type f) | sed '/^$/d' | sort -u
}
# m_other: X, another commit with the key of M, on a branch of its own.
m_other() {
  X=$(mkct "$REPO" "$T" 'another commit with the key of the merge' "$D" "$F") && cr_git -C "$REPO" update-ref refs/heads/other "$X" || fail "cannot make the commit"
}
# m_make MESSAGE-FILE SECONDS: M, the merge commit that the implementation has to make, built by the harness from the bytes of ERRATA.md E6.
m_make() {
  local who="Merge Caller <merge-caller@example.invalid> $2 +0000"
  M=$({ printf 'tree %s\nparent %s\nparent %s\nauthor %s\ncommitter %s\n\n' "$T" "$D" "$F" "$who" "$who"; cat "$1"; } |
    cr_git -C "$REPO" hash-object -t commit -w --stdin) || fail "cannot build the merge commit"
}
# m_seconds: the later committer date of D and F.
m_seconds() { cr_git -C "$REPO" log --no-walk --format=%ct "$D" "$F" | sort -n | tail -n 1; }
# m_dated COMMIT "DATE": a copy of COMMIT whose committer line ends with DATE instead of its date.
m_dated() {
  cr_git -C "$REPO" cat-file commit "$1" | sed "1,/^\$/s/^\(committer .*>\) .*/\1$2/" | cr_git -C "$REPO" hash-object -t commit -w --stdin --literally
}
# m_abort COMMIT ARGS...: a run of COMMIT that ends with an aborted record: the blob of f.txt is away while it makes its clone.
m_abort() {
  local oid p c=$1; shift
  oid=$(cr_git -C "$REPO" rev-parse "$F:f.txt") && p=$REPO/.git/objects/${oid:0:2}/${oid:2} && mv "$p" "$W/blob" || fail "cannot take the blob of f.txt away"
  gate run --commit "$c" --checks "$CHECKS" "$@"
  mv "$W/blob" "$p" || fail "cannot put the blob of f.txt back"
  expect_status 1 error
  find "$L" "$L2" -name '*.aborted.json' 2>/dev/null | grep -q . || fail "the run left no aborted record"
}
# m_setup_k: m_setup on a trust set that lists both principals.
m_setup_k() {
  m_setup
  mkbk || fail "mkbk failed"
  m_refs "$SK" "$(mkc "$REPO" "$SK" 'feature' 'f.txt=feature\n')"
  m_tree
}
# m_ci COMMIT: the verifier's decision on COMMIT in ci mode with --require-objects, in a repository that holds only that commit and the record
# refs of rem.git: accepted or rejected.
m_ci() {
  local ci=$FX/ci.git
  rm -rf "$ci"
  cr_git init -q --bare "$ci" && cr_git -C "$REPO" push -q "$ci" "$1:refs/heads/dev" &&
    cr_git -C "$ci" fetch -q "$REM" '+refs/check-record/1/*:refs/check-record/1/*' || fail "cannot make the CI repository"
  python3 -I "$CR_VERIFY" ci --repo "$ci" --commit "$1" --target "$D" --digest "$(digest "$CHECKS")" --env none --require-objects > "$FX/ci.out" 2>&1 < /dev/null
  sed -n 's/^ci \(accepted\|rejected\) .*/\1/p' "$FX/ci.out"
}
# m_ci_file COMMIT: as m_ci with the checks file in place of its digest, as docs/flow/gate.md tells a person to ask before a landing by hand.
m_ci_file() {
  m_ci "$1" >/dev/null
  python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$1" --target "$D" --checks "$CHECKS" --require-objects > "$FX/ci.out" 2>&1 < /dev/null
  sed -n 's/^ci \(accepted\|rejected\) .*/\1/p' "$FX/ci.out"
}
# m_check COMMIT WORD: the other question of that guide, without a remote. A record of a commit that is not part of it is said on stderr.
m_check() {
  gate check --commit "$1" --checks "$CHECKS"
  expect_word "$2"
  [ "$2" != pass ] || ! grep -q 'names the commit [0-9a-f]*, not ' "$ERR" || fail "a record names another commit: $(cr_tail "$ERR")"
}
# m_land COMMIT: what the guide says after that.
m_land() { cr_git -C "$REPO" update-ref refs/heads/dev "$1" "$D" || fail "the commit cannot be landed"; m_refs "$D" "$F"; }
# m_tip: the commit of rem.git's record ref of T, or nothing.
m_tip() { cr_git -C "$REM" rev-parse -q --verify "refs/check-record/1/$T^{commit}" 2>/dev/null || :; }
# m_first CHECKS: another seat (KEY2 and its ledger) merges with --remote, and CI accepts its commit M. Then dev is back at D. Sets TIP.
m_first() {
  m_merger conforming
  gate merge --into dev --from feat --checks "$1" --ledger "$L2" --key "$KEY2" --remote "$REM" -- "${MGR[@]}"
  expect_status 0 merged
  M=$(m_rev refs/heads/dev); TIP=$(m_tip)
  expect_eq "$(CHECKS=$1; m_ci "$M")" accepted "CI on the merge of the other seat"
  m_refs "$D" "$F"
  rm -f "$W/marker" "$W/merger.log"
}
# m_expect_held CHECKS: the merge ended `merged` at M, pushed nothing, named the records that it held back, and CI still accepts M.
m_expect_held() {
  expect_status 0 merged
  m_expect_dev "$M"
  expect_eq "$(m_tip)" "$TIP" "the record ref"
  grep -q "$PA/0001.pass.json" "$ERR" || fail "the message does not name the record that was held back: $(cr_tail "$ERR")"
  expect_eq "$(CHECKS=$1; m_ci "$M")" accepted "CI after the merge"
}
# m_offline CHECKS: this seat gates the merge without a remote, and its merger refuses: the pass stays in its ledger.
m_offline() {
  PA=qargi-00000000000000a1
  m_merger refusing
  gate merge --into dev --from feat --checks "$1" -- "${MGR[@]}"
  expect_status 1 refused
  m_expect_record "$(m_key "$(digest "$1")")" pass
}
# m_slow: the remote `slow` of the repository is rem.git, and its first fetch waits for W/go after it made W/asked.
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
# m_expect_refused: the merge was refused before the merger ran, dev is where it was, and the message has no command that lands a commit.
m_expect_refused() {
  expect_status 1 refused
  ! grep -q 'update-ref' "$ERR" || fail "the message has a command to land a commit: $(cr_tail "$ERR")"
  m_expect_merger_not_run
  m_expect_dev "$D"
  m_expect_no_previews
}
# m_expect_dev COMMIT WHY: refs/heads/dev is COMMIT.
m_expect_dev() { expect_eq "$(m_rev refs/heads/dev)" "$1" "${2:-refs/heads/dev}"; }
# m_expect_no_previews: no refs/check-record/preview/* is left.
m_expect_no_previews() { expect_eq "$(m_previews)" "" "preview refs left in the real repository"; }
# m_expect_merger_not_run: the merger left no marker.
m_expect_merger_not_run() { expect_no_file "$W/marker" "the merger ran (its marker)"; }
# m_first_fail: the gate of checks A (`a false`) fails once: the first half of M13, M16 and M17. Sets CHECKS_A and DGA.
m_first_fail() {
  mkchecks 'a false\n' "$W/checks-a"; CHECKS_A=$CHECKS; DGA=$(digest "$CHECKS_A")
  m_merger conforming
  m_merge
  expect_status 1 fail
  m_expect_record "$(m_key "$DGA")" fail
  m_expect_dev "$D" "refs/heads/dev after the first, failed merge"
  m_expect_merger_not_run
}
# m_late_move REF NEW: in the background, move REF (a full refname) to NEW the moment the final pass record of (T, D, digest $DG, none)
# appears, by writing the loose ref file (a microsecond window: the move must land before the gate's re-check of the refnames, which
# follows the final record by the clean-up of the run). Needs the ref to be loose, which it is (update-ref made it). MOVER_PID is the
# helper; m_late_move_wait waits for it.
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

# ---- the fixtures ---------------------------------------------------------------------------------------------------------------------

# M01 happy path: the gate passes, and the conforming merger lands the commit that every record of the ledger names.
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

# M02 gate fails: a fail record for (T, D), dev unchanged, the merger never ran.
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

# M03 conflict: feat and dev change the same line. Refused, nothing in the ledger, dev unchanged.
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

# M04 already merged: feat is an ancestor of dev ("already up to date"). Refused, nothing in the ledger.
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

# M05 no placeholder: a merger argv without {expect-commit} is a usage error (exit 2, no status line, nothing in the ledger). The old
# {expect-tree} does not stand in for it.
fx_M05() {
  m_no_placeholder commit
  MGR+=('{expect-tree}')
  m_merge
  expect_status 2 -
  expect_ledger_unchanged
}

# M05b no placeholder: as M05, without {expect-base}.
fx_M05b() { m_no_placeholder base; }

# M05c the old {expect-tree} beside both placeholders: exit 2 too, so that a merger that still builds a merge is not taken for a new one.
fx_M05c() {
  m_no_placeholder none '{expect-tree}'
  m_merger conforming
  m_merge
  expect_status 0 merged
}

# m_no_placeholder commit|base|none [ARGUMENT]: the body of M05, M05b and M05c: a call without that placeholder, or with ARGUMENT.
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

# M06 target moved during a step: the gate runs in a private clone and does not see the move, so the pass record for (T, D) is written;
# the re-check (step 5) refuses, the merger never runs, and dev is the harness's commit.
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

# M07 target moved after the gate: the harness moves dev as soon as the final pass record appears. If the move lands earlier, the result
# is still `refused` (M06), so the fixture is scored; a move that lands after the gate's re-check cannot be told from a gate that
# does not re-check, and fails the fixture (the merger runs, or the result is not `refused`).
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

# M07b source moved after the gate: as M07, moving feat.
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

# M08 the merger refuses: it exits 1 without moving. Refused, dev = D. (The merger did run: its marker proves the landing step was reached.)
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

# M09 the merger lands a merge of its own: with the tree and the parents of the tested commit, then with another tree. `mismatch` both
# times, and the gate itself moves nothing: dev stays where the merger put it, feat is unchanged and no preview ref is left.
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

# m_own_merge [OPTION]: one half of M09; N is the commit that the merger landed.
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

# M10 wrong parents: the merger lands tree T with the parent D only (a squash). `mismatch`.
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

# M11 full refnames: tags named dev and feat point elsewhere; the branches are resolved as refs/heads/NAME, so the base is the branch's
# commit and the tags are never used.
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

# M12 refused refname: --into refs/tags/dev, and --into a..b. Exit 2, no status line, no ledger change.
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

# M13 earlier fail is final: after M02, the same branches and checks give `fail` again, with no new record and no run.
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

# M14a an earlier pass of another commit: `run` on a commit with the key of M first, then merge. Refused, since CI looks for the commit that
# the records name: the merger never ran, dev is unchanged and there is no new record.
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

# M14b an earlier pass of the same commit is reused: the first merge is refused by its merger, the second builds the same commit again.
# Merged, no new record, and dev is the commit that the records name.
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

# M15 what the merger receives: D for {expect-base}, for {expect-commit} the commit that the records name, and no variable GIT_* or
# CHECK_RECORD_* of the caller.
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

# M16 fail under another digest: after M02 (checks A), merge with checks B (A plus a comment) is refused: `fail`, no key directory for
# B's digest, no run, the merger never ran, and the message names A's digest (spec 11.3).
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

# M17 other env is not refused: after M02 (env none), merge with checks B under --env abc123def456 is not refused (the any-digest
# refusal is per env).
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

# M18 busy under another digest: a run of another commit with the key of M under checks A (`a sleep 5`) is in progress; a merge with
# checks B is `busy` and writes nothing under B's digest.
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

# M19 invalid under another digest: the key (T, D, digest A, none) holds an unexpected name, so its verdict is invalid; a merge with
# checks B is `invalid` and writes nothing under B's digest.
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

# M20 preview ref held: while the merger runs, `git for-each-ref refs/check-record/preview/` in the real repository lists the
# tested commit M under refs/check-record/preview/<32 hex>; after the verb no preview ref is left, and dev is M.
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

# M21 unlisted profile: --sandbox other names a valid profile file that the trust set at D does not list (T01). Exit 2 before anything
# is made: no status line, no ledger change, no preview ref left.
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

# M22 gate refs written during a merge: while the gate runs, the harness creates refs/check-record/1/x and
# refs/check-record/subject/<32 hex> in the real repository. The re-check and the confirm ignore them (spec 6.2); the merge is merged
# and the harness's refs are untouched.
fx_M22() {
  m_setup
  mkchecks 'a sleep 3\n'
  local sref=refs/check-record/subject/0123456789abcdef0123456789abcdef
  m_merger conforming
  gate_bg m merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" -- "${MGR[@]}"
  wait_until 20 m_ledger_has || fail "the gate wrote no record within 20 seconds"
  cr_git -C "$REPO" update-ref refs/check-record/1/x "$D" || fail "cannot make refs/check-record/1/x"
  cr_git -C "$REPO" update-ref "$sref" "$D" || fail "cannot make $sref"
  gate_wait m
  expect_status 0 merged
  expect_eq "$(m_parents "$(m_rev refs/heads/dev)")" "$D $F" "parents of the new dev"
  expect_eq "$(m_rev refs/check-record/1/x)" "$D" "the harness's ref refs/check-record/1/x"
  expect_eq "$(m_rev "$sref")" "$D" "the harness's ref $sref"
  return 0
}

# M23 a fail under another digest that appears during the gate: while the gate of checks B runs, another commit with the key of M fails under
# checks A. The gate of B passes, and the merge is `refused` all the same: the any-digest refusal (spec 11.3) is applied again before the landing.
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

# M24 --message-file: the message of the commit that lands is the file, byte for byte. After a landing that the merger refused, a call with
# another message is `refused`: it builds another commit than the one that the records name.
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

# M25 from the merge to CI: after `merged`, the verifier accepts the new dev in ci mode with --require-objects, in a repository that holds
# only that branch and the record ref. A merge of the same tree and parents that the merger builds itself is rejected there.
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

# M26 a record without a verdict names its commit too: a run of another commit with the key of M ended with an aborted record, under the
# same digest and then under another one. The merge is `refused` before a step runs, and writes nothing.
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

# M27 a pass of another commit that appears during the gate: while the gate of checks B runs, another commit with the key of M passes under
# checks A. The gate of B passes, and the merge is `refused`: the landed commit would not be the one that every record names.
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

# M28 the bytes of M: the commit that lands is the one that the harness builds from ERRATA.md E6, with the default message (whose names have no
# refs/heads/, however they were given) and with a message file, whatever the configuration says about signing, encoding and trailers.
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

# M29 the date of M is the later committer date of D and F. One that is missing or negative counts as 0. A source dated more than a day
# ahead of the clock, or a date that git cannot write, is `refused` with nothing recorded.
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

# M30 two calls make the same M. While the first one runs, a second one is `busy`, and the commit of the first stays held. A call that was
# killed (kill -9) while its merger ran leaves its ref, and the next identical call lands.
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

# M31 the merger moves the target and then fails: the target is M, so the result is `merged`.
fx_M31() {
  m_setup
  mkchecks 'a true\n'
  m_merger conforming --exit 3
  m_merge
  expect_status 0 merged
  m_expect_dev "$(m_subjects)" "refs/heads/dev (the commit that the records name)"
  return 0
}

# M32 a record of another commit that is written between step 3 and the pending record: the remote is slow, and while the merge fetches the
# record ref another commit passes under another digest. `refused` under the lock of the key, with no record.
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

# M33 --remote asks what CI will say. An aborted run of one principal and then the pass of another make a ledger that verifies, and a record
# ref that CI refuses: `refused`, and the merger never ran.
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

# M34 --remote pushes the records that the record ref lacks, also when the call writes none: a first merge without it, whose merger refuses, and
# a second one with it. `merged`, and CI accepts. When the push fails, the merge is `refused`.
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

# M35 what --remote refuses besides: a pass under the profile none; a trust set given by --trust that is not the target's; and a record of
# another principal that names another commit, also when this repository holds that commit. That one stops the merge before a check runs, and
# CI still accepts the commit that was there first.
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

# M36 a record of another commit that reaches the record ref while the gate runs: the look before the landing finds it, and the merge is `refused`.
# A pass of the same tree on another base is in the ref first. Both runs know it, so neither is a late root, and only the look for other commits is left.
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

# M37 a file of the record ref that has the name of a record under (T, D, env) and names no subject commit: `refused` before a check runs, with
# no record, and the message names the file.
fx_M37() {
  local text t c
  m_setup
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'
  m_merger conforming
  for text in '{}' '{"subject":{"commit":["x"]}}' deep; do
    if [ "$text" = deep ]; then head -c 200000 /dev/zero | tr '\0' '['; else printf '%s' "$text"; fi > "$W/planted"
    rm -f "$FX/plant-index"
    GIT_INDEX_FILE=$FX/plant-index cr_git -C "$REM" update-index --add --cacheinfo \
      "100644,$(cr_git -C "$REM" hash-object -w "$W/planted"),$D/$(digest "$CHECKS")/none/qargi-00000000000000a2/0000.pending.json" &&
      t=$(GIT_INDEX_FILE=$FX/plant-index cr_git -C "$REM" write-tree) && c=$(cr_git -C "$REM" commit-tree "$t" -m planted) &&
      cr_git -C "$REM" update-ref "refs/check-record/1/$T" "$c" || fail "cannot plant the file"
    m_merge --remote "$REM"
    m_expect_refused
    expect_eq "$(ledger_files)" "" "the records of the ledger (${text:0:30})"
    expect_eq "$(m_tip)" "$c" "the record ref (${text:0:30})"
    grep -qF "none/qargi-00000000000000a2/0000.pending.json" "$ERR" || fail "the message does not name the file (${text:0:30}): $(cr_tail "$ERR")"
  done
  return 0
}

# M38 the look before the landing compares the steps: another listed signer's pass of the same commit names this checks file and says that another
# command ran. By the digest alone CI cannot tell; with the checks file it refuses, and so does the merge.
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
  pb=$(jget "$(keydir "$T" "$D" "$dg" none "$L2")/0001.pass.json" /runner/signer) || fail "the record names no signer"
  plant_forged "$T" "$(keydir "$T" "$D" "$dg" none "$L2")" "$D/$dg/none/$pb" "$KEY2" 'r["steps"][0]["command"] = "echo a"'
  expect_eq "$(m_ci "$M")" accepted "CI, given the digest alone"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_refused
  expect_eq "$(m_ci "$M")" accepted "CI, given the digest alone, after the merge"
  return 0
}

# M39 (condition 7) CI accepts M already, and the ledger has an older pass of M that was made without a remote. Pushed, it would be a late root
# and CI would refuse M: it is held back, and M lands.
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

# M40 (condition 7) CI accepts M, and the ledger's pass names a fail that was deleted from the record ref: it is pushed, so that CI sees the
# gap, and the merge is `refused`.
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
  t=$(sha256_file "$(m_key "$(digest "$CHECKS")")/0001.pass.json")
  cr_git -C "$REM" update-ref -d "refs/check-record/1/$T" || fail "cannot delete the record ref"
  rm -f "$W/marker"
  m_first "$CHECKS"
  m_merger conforming
  m_merge --remote "$REM"
  m_expect_refused
  [ "$(m_tip)" != "$TIP" ] || fail "nothing was pushed"
  cr_git -C "$REM" cat-file blob "$(m_tip):$D/$(digest "$CHECKS")/none/qargi-00000000000000a1/0001.pass.json" | sha256sum | grep -q "^$t" || fail "the pass that names the fail was not pushed"
  expect_eq "$(m_ci "$M")" rejected "CI, which sees the gap"
}

# M41 (condition 7) CI accepts M, and the checks fail here: the fail is pushed, and CI refuses M. The same for a fail of the tree on another base
# in the ledger, beside a pass that alone would be held back: a fail is always published.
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
  cr_git -C "$REM" update-ref -d "refs/check-record/1/$T" || fail "cannot delete the record ref"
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

# M42 (condition 7) as M39, with the older pass under another checks digest. This call makes a pass of its own, which is held back too: a push takes
# every record of the tree.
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

# M43 (condition 7) the push at the end of the gate phase follows the same rule: the run ends with an aborted record, since a blob is away while it
# makes its clone, and the older pass of M42 is not pushed with it.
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

# M44 (E4 condition 14) --remote and --trust on a target with no valid trust set: CI accepts nothing on it, so the call is exit 2 before a check
# runs, with nothing made. `run` goes on there (O35).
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

# M45 (condition 9) as M39, and the ledger also has the pending record of a killed run of the tree on another base. CI counts it as a fail, so
# all is pushed and the merge is `refused`.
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

# m_beside: while the merge of this seat runs its step (DUR), somebody else with a clone, a name, a key and a ledger of their own lands the same
# branches with --remote. BEFORE, if set, runs first. Sets B, their merge commit, and TIP.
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

# M46 (condition 10) two people merge at the same moment. The second one's records are held back: `refused`, and CI still accepts the commit that
# was first. A fail in the second ledger, or a pass that names a deleted record, is pushed all the same.
fx_M46() {
  local y ref own p part
  DUR=$(cr_dur 10)
  m_setup_k
  mkremote || fail "mkremote failed"
  ref=refs/check-record/1/$T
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
m_drop_ref() { cr_git -C "$REM" update-ref -d "refs/check-record/1/$T"; }

# M47 (condition 9) CI does not accept M yet, so there is nothing to protect: an older pass that is a late root is pushed, and the merge is `refused`.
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

# M48 (condition 6) feat is one commit on dev and has its own pass: the merge commit would have its tree and base, and `merge` lands only what it
# tested, so `refused`. Landing the branch commit, or a merge commit made and gated by hand, ends with a commit that CI accepts, in the ledger of that
# pass and in another one. When the pass was made without --remote, a run with other checks brings it there.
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
  cr_git -C "$REM" update-ref -d "refs/check-record/1/$T" || fail "cannot delete the record ref"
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

# M49 (condition 10) the pass of the branch commit of M48 reaches the ref while the merge runs its step: `refused`, the records are held back, and
# CI still accepts the branch commit.
# Both know an earlier record of the tree, so that no late root is the reason.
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

# M50 (condition 10) as O43: the pending record of the merge is on the ref when somebody else pushes a pass of a commit that contains M. The end of
# the merge's run is pushed, the merge is `refused`, and CI accepts the other commit.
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

# M51 (condition 10) the ref names the branch commit when the merge fetches it for the second time, and no longer from the fetch N on. Whatever the
# merge pushes or holds back in between, it is `merged` only when CI accepts M.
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
  2) git --git-dir="$REM" update-ref "refs/check-record/1/$T" $new ;;
  "\$(cat "$W/n")") git --git-dir="$REM" update-ref "refs/check-record/1/$T" $old ;;
esac
exec git-upload-pack "\$@"
SH
  chmod 755 "$W/upload-pack" && cr_git -C "$REPO" config remote.moving.url "$REM" && cr_git -C "$REPO" config remote.moving.uploadpack "$W/upload-pack" ||
    fail "cannot make the remote"
  for n in 3 4 5; do
    rm -rf "$L" "$W/fetches" "$W/marker" "$W/merger.log"
    echo "$n" > "$W/n"
    m_refs "$D" "$F"
    cr_git -C "$REM" update-ref "refs/check-record/1/$T" "$old" || fail "cannot set the record ref"
    m_merger conforming
    m_merge --remote moving
    [ "$WORD" = refused ] || expect_status 0 merged
    [ "$WORD" = refused ] || expect_eq "$(m_ci "$(m_rev refs/heads/dev)")" accepted "CI on the merge commit (fetch $n)"
  done
}

# M52 (condition 6) as M48, with every state of the records, and the way by hand of docs/flow/gate.md in each. M's records are on the ref after a merge
# whose merger refused, so CI refuses the branch commit and accepts M; or only the ledger has a pass, which a run with other checks brings to the ref.
fx_M52() {
  local part c
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-a"; mkchecks 'a true\n# b\n' "$W/checks-b"; mkchecks 'a true\n# c\n' "$W/checks-c"
  CHECKS=$W/checks-a
  for part in ref ledger branch-ref branch-ledger; do
    rm -rf "$L" "$W/marker" "$W/merger.log"
    cr_git -C "$REM" update-ref -d "refs/check-record/1/$T"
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

# M53 (condition 6) the branch commit has a pass of weaker checks than those of the merge. The check before a landing by hand says no, with and without
# a remote, until a run with the merge's own checks passes.
fx_M53() {
  local part
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n' "$W/checks-weak"
  for part in false true; do
    rm -rf "$L"
    cr_git -C "$REM" update-ref -d "refs/check-record/1/$T"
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

# M54 (condition 6) the ledger has the pass of the branch commit, and the ref names somebody else's merge commit: CI refuses the branch commit and a run on
# it is `refused`. The merge writes and pushes no record: the later question to CI would refuse it too, but after the push.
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

# M55 (condition 6) as M38 for the branch commit: a listed signer's pass names the checks file of the merge and says that another command ran. By the
# digest alone CI accepts it. The check before a landing by hand compares the steps, and says no with and without a remote.
fx_M55() {
  local dg k pa f
  m_setup_k
  mkremote || fail "mkremote failed"
  mkchecks 'a true\n'; dg=$(digest "$CHECKS"); k=$(keydir "$T" "$D" "$dg" none)
  gate run --commit "$F" --checks "$CHECKS"
  expect_status 0 pass
  m_check "$F" pass
  pa=$(jget "$k/0001.pass.json" /runner/signer) || fail "the record names no signer"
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

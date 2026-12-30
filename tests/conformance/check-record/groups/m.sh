# shellcheck shell=bash source=../lib.sh
# Group M of the check-record/1 conformance suite: merge (spec 11.3 and 12; fixtures-plan section 17). 23 fixtures: M01 to M22 and M07b.
#
# Setup of every fixture (m_setup): the repository of mkfixrepo, branch refs/heads/dev at D = S1 (it holds the trust set of B0), branch
# refs/heads/feat at F (a child of D that adds f.txt), and T, the tree of `merge --no-ff` of D and F (the tree of the preview commit).
# The merger scripts are in mergers/ (conforming, lying-conforming, lying-moving, squash; common.sh holds what they share). A fixture
# hands one to the implementation as the merger argv, with the placeholders {expect-tree} (and {expect-base}) in it:
#     merge --into dev --from feat --checks FILE -- bash mergers/VARIANT.sh --repo R --into refs/heads/dev --from refs/heads/feat \
#           --marker W/marker --log W/merger.log --expect-tree {expect-tree}
# The merger touches W/marker as soon as it starts, so "the merger never ran" is "W/marker does not exist", and it writes what it
# received and did to W/merger.log.
#
# Where a fixture needs a commit with the preview's key (tree T, first parent D) the harness builds one itself (mkct T D F): the commit
# identity of the preview is the implementation's own, so the fixtures never rely on the preview's oid, only on its tree and parents
# (the key is (tree, base, digest, env); spec 3). This is the reading used for M14 and M18 ("a preview-equal commit", "builds M").
#
# rev3-delta.md (it wins over rev 2 where they differ): item D7 makes it normative that a record agrees with its own definitions, among
# them key.base = the subject's first parent. M14 and M18 build their own commit with the preview's key, so that commit has D as its
# first parent (and F as its second), as the preview commit has; a commit with another first parent would have another base, and
# its records would be invalid under D7. No other item of the delta changes a rule of group M (the sandbox items D1 to D3 and D8 are
# in groups T and Z; D4 and D5 are CI rules).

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
# m_merger VARIANT [OPTION...]: MGR, the merger argv (the script of mergers/, its common options, then OPTION... and {expect-tree}).
# With M_NO_PLACEHOLDER set the argv does not hold {expect-tree} (M05).
m_merger() {
  local v=$1 ph='{expect-tree}'; shift
  [ -z "${M_NO_PLACEHOLDER:-}" ] || ph=0000000000000000000000000000000000000000
  MGR=(bash "$CR_DIR/mergers/$v.sh" --repo "$REPO" --into refs/heads/dev --from refs/heads/feat --marker "$W/marker" --log "$W/merger.log" "$@" --expect-tree "$ph")
}
# m_merge ARGS...: gate merge --into $M_INTO --from $M_FROM --checks $CHECKS ARGS... -- MGR...
m_merge() { gate merge --into "$M_INTO" --from "$M_FROM" --checks "$CHECKS" "$@" -- "${MGR[@]}"; }
# m_key DIGEST [ENV]: the key directory of (T, D, DIGEST, ENV).
m_key() { keydir "$T" "$D" "$1" "${2:-none}"; }
# m_expect_record KEYDIR RESULT: the key directory holds a record NNNN.RESULT.json.
m_expect_record() { compgen -G "$1/*.$2.json" >/dev/null || fail "no $2 record in the key directory ${1#"$L"/}"; }
# m_ledger_has: the ledger holds a record file (the pending record of a run that has started).
m_ledger_has() { [ -n "$(ledger_files)" ]; }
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

# M01 happy path: the gate passes, the conforming merger lands the merge, and the landed commit has the preview's key.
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

# M05 no placeholder: a merger argv without {expect-tree} is a usage error (exit 2, no status line, nothing in the ledger).
fx_M05() {
  m_setup
  mkchecks 'a true\n'
  M_NO_PLACEHOLDER=1 m_merger conforming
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

# M08 lying merger, conforming refusal: the merger adds a file, notices that its tree differs from {expect-tree} and exits 1 without
# moving. Refused, dev = D. (The merger did run: its marker proves the landing step was reached.)
fx_M08() {
  m_setup
  mkchecks 'a true\n'; DG=$(digest "$CHECKS")
  m_merger lying-conforming
  m_merge
  expect_status 1 refused
  m_expect_dev "$D"
  expect_file "$W/marker" "the merger's marker (the gate never reached the landing step)"
  m_expect_record "$(m_key "$DG")" pass
  return 0
}

# M09 lying merger, non-conforming: the merger adds a file and moves dev anyway. `mismatch`, and the gate itself moves nothing: dev stays
# where the merger put it, feat is unchanged and no preview ref is left.
fx_M09() {
  m_setup
  mkchecks 'a true\n'
  m_merger lying-moving
  m_merge
  expect_status 1 mismatch
  N=$(sed -n 's/^outcome=landed //p' "$W/merger.log")
  [ -n "$N" ] && [ "$N" != "$D" ] || fail "the lying merger did not move dev (it never ran?)"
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

# M14 earlier pass reused: `run` on a commit with the preview's key first (tree T, parents D and F; the first parent is D, as
# rev3-delta D7 requires), then merge. Merged, and no new record in the key directory.
fx_M14() {
  m_setup
  mkchecks 'a true\n'; DG=$(digest "$CHECKS")
  X=$(mkct "$REPO" "$T" 'a commit with the preview key' "$D" "$F") || fail "cannot make the commit"
  gate run --commit "$X" --checks "$CHECKS"
  expect_status 0 pass
  m_expect_record "$(m_key "$DG")" pass
  local before; before=$(ledger_files)
  m_merger conforming
  m_merge
  expect_status 0 merged
  expect_eq "$(ledger_files)" "$before" "the records of the ledger (the earlier pass must be reused)"
  expect_eq "$(m_parents "$(m_rev refs/heads/dev)")" "$D $F" "parents of the new dev"
  return 0
}

# M15 expect-base: a merger argv with {expect-base} gets D.
fx_M15() {
  m_setup
  mkchecks 'a true\n'
  m_merger conforming --expect-base '{expect-base}'
  m_merge
  expect_status 0 merged
  grep -qx "expect-base=$D" "$W/merger.log" || fail "the merger did not receive the base $D for {expect-base} (its log: $(tr '\n' ' ' < "$W/merger.log"))"
  grep -qx "expect-tree=$T" "$W/merger.log" || fail "the merger did not receive the tree $T for {expect-tree} (its log: $(tr '\n' ' ' < "$W/merger.log"))"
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

# M18 busy under another digest: a run of a commit with the preview's key under checks A (`a sleep 5`) is in progress; a merge with
# checks B is `busy` and writes nothing under B's digest. (The harness builds its own commit with the preview's tree and base: the key
# is (tree, base, digest, env), so it does not matter that its oid is not the preview's; its first parent is D, rev3-delta D7.)
fx_M18() {
  m_setup
  mkchecks 'a sleep 5\n' "$W/checks-a"; DGA=$(digest "$CHECKS")
  CHECKS_A=$CHECKS
  mkchecks 'a true\n# b\n' "$W/checks-b"; DGB=$(digest "$CHECKS")
  X=$(mkct "$REPO" "$T" 'a commit with the preview key' "$D" "$F") || fail "cannot make the commit"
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

# M20 preview ref held: while the merger runs, `git for-each-ref refs/check-record/preview/` in the real repository lists the preview
# commit M (parents D and F, tree T) under refs/check-record/preview/<M>; after the verb no preview ref is left.
fx_M20() {
  m_setup
  mkchecks 'a true\n'
  m_merger conforming --require-preview
  m_merge
  expect_status 0 merged
  grep -qx 'preview=ok' "$W/merger.log" || fail "the merger found no preview ref refs/check-record/preview/<M> for the commit with parents ($D, $F) and tree $T (its log: $(tr '\n' ' ' < "$W/merger.log"))"
  m_expect_no_previews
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

# M23 a fail under another digest that appears during the gate: while the gate of checks B runs, a commit with the preview's key fails under
# checks A. The gate of B passes, and the merge is `refused` all the same: the any-digest refusal (spec 11.3) is applied again before the landing.
fx_M23() {
  local dur; dur=$(cr_dur 8)
  m_setup
  mkchecks 'a false\n' "$W/checks-a"; CHECKS_A=$CHECKS
  mkchecks "a sleep $dur\n" "$W/checks-b"; DGB=$(digest "$CHECKS")
  X=$(mkct "$REPO" "$T" 'a commit with the preview key' "$D" "$F") || fail "cannot make the commit"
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

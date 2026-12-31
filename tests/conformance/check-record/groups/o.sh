# shellcheck shell=bash source=../lib.sh
# Group O of the check-record/1 conformance suite: record refs (spec 9.3), the tree chain (spec 9.4) and CI acceptance (spec 11.4),
# fixtures-plan section 14. rem.git ($REM, made by mkremote) is the bare scratch remote holding refs/heads/main and the tag t0.
#
# The CI rows are decided by the reference verifier in ci mode, in a scratch CI repository that holds the pushed commit, its
# target and the record refs fetched from rem.git with their whole history (item 8 needs it). Every CI call passes
# --require-objects: a CI that does not check the subject commits as present does not conform.
#
# Readings of the plan, each against the spec:
# - O03 and O09 run on SK, the child of BK whose trust set lists k-other: the other principal's records can be written (spec 10.3,
#   run exits 2 for a key not listed) and accepted (spec 11.1 item 6) only where k-other is listed. O09 asks for k-other in the
#   trust set; S1's base B0 does not list it.
# - O03 and O04: spec 9.3 lets an implementation push pending records too ("MAY push at any other time"), so a run can add more
#   than one fast-forward commit, and a pending push can land beside a planted file. The fixtures check what the spec fixes: every
#   new commit has one parent and descends from the previous tip, and the planted bytes are never replaced.
# - O16: spec 6.1 creates the key directory and takes its lock (step 4) before the fetch (step 5; spec 6.7 holds the lock "from the
#   fetch"), so a key directory holding only its lock can exist after a failed fetch. The plan's "no key directory" cannot hold for
#   a conforming implementation; the fixture checks that no record, log or HEAD is written.
# - O12, O13 and O22 (b): the plan's word (fail) is the any-digest result (spec 11.3). The verifier's ci line names the key's own
#   mirror verdict, so the fixtures check the rejection, the key's own verdict (pass) and the fail of the other digest.
# - O17 and O18: the deletion is pushed as a fast-forward commit that drops the files, as anyone with push access can (spec 14).
# - O20: which principal's push lands first is not controlled; the second one's root is the late root.
# Helper functions are named o_* and only used here.

# ---- helpers ------------------------------------------------------------------------------------------------------------------------

# o_setup: the repository, rem.git and the two principals' names.
o_setup() {
  mkfixrepo
  mkremote || fail "mkremote failed"
  PA=qargi-00000000000000a1; PB=qargi-00000000000000b2
}
# o_setup_k: o_setup plus BK and SK (the second principal, fixtures-plan section 1) and TREE_SK.
o_setup_k() {
  o_setup
  mkbk || fail "mkbk failed"
  TREE_SK=$(treeof "$SK")
}
# o_field FILE POINTER: a field of a record file (as jget), failing when the file or the field is missing, so that two missing
# records never compare equal. o_sha FILE: the sha256 of a record file, failing when it is missing.
o_field() { [ -f "$1" ] || fail "$1: missing"; jget "$1" "$2" || fail "$1: no field $2"; }
o_sha() { [ -f "$1" ] || fail "$1: missing"; sha256_file "$1"; }
# o_tip TREE: the commit of rem.git's refs/check-record/1/TREE, or nothing when the ref does not exist.
o_tip() { cr_git -C "$REM" rev-parse -q --verify "refs/check-record/1/$1^{commit}" 2>/dev/null || :; }
# o_files TREE: the paths of the mirror of TREE (spec 9.3), sorted.
o_files() {
  local t; t=$(o_tip "$1")
  [ -n "$t" ] || return 0
  cr_git -C "$REM" ls-tree -r --name-only "$t" | LC_ALL=C sort
}
# o_gate_said: the end of the stderr of every gate call of the fixture, whole lines: a failed push shows only there.
o_gate_said() {
  local f
  for f in "$FX"/err.* "$FX"/bg.*.err; do
    [ -s "$f" ] && printf '%s: %s ' "${f##*/}" "$(tail -n 4 "$f" | tr '\n' '|')"
  done
  return 0
}
# o_expect_mirror TREE PREFIX KEYDIR NAME...: the mirror's files under PREFIX/ are exactly NAME and NAME.sig for each NAME, and each
# is byte-equal to the file of the same name in KEYDIR (the ledger's key directory).
o_expect_mirror() {
  local tree=$1 prefix=$2 kd=$3 tip n f p got want; shift 3
  tip=$(o_tip "$tree")
  [ -n "$tip" ] || fail "rem.git has no refs/check-record/1/$tree; the gate said: $(o_gate_said)"
  want=$(for n in "$@"; do printf '%s/%s\n%s/%s.sig\n' "$prefix" "$n" "$prefix" "$n"; done | LC_ALL=C sort)
  got=$(o_files "$tree" | while IFS= read -r p; do case $p in "$prefix"/*) printf '%s\n' "$p" ;; esac; done)
  [ "$got" = "$want" ] || fail "the mirror under $prefix holds [$(printf '%s' "$got" | tr '\n' ' ')], wanted [$(printf '%s' "$want" | tr '\n' ' ')]; the gate said: $(o_gate_said)"
  for n in "$@"; do
    for f in "$n" "$n.sig"; do
      cr_git -C "$REM" cat-file blob "$tip:$prefix/$f" > "$FX/o-blob" || fail "cannot read $prefix/$f from rem.git"
      cmp -s "$FX/o-blob" "$kd/$f" || fail "the mirror's $prefix/$f is not byte-equal to the ledger's $kd/$f"
    done
  done
}
# o_dump TREE DIR: write the files of the mirror of TREE under DIR.
o_dump() {
  local tip meta path
  tip=$(o_tip "$1")
  [ -n "$tip" ] || fail "rem.git has no refs/check-record/1/$1"
  rm -rf "$2" && mkdir -p "$2" || fail "cannot make $2"
  while IFS=$'\t' read -r meta path; do
    mkdir -p "$2/$(dirname "$path")" && cr_git -C "$REM" cat-file blob "${meta##* }" > "$2/$path" || fail "cannot read $path from rem.git"
  done < <(cr_git -C "$REM" ls-tree -r "$tip")
}
# o_has_record TREE SHA: the mirror of TREE holds a record whose bytes have this sha256.
o_has_record() {
  o_dump "$1" "$FX/o-mirror"
  find "$FX/o-mirror" -type f -name '*.json' -exec sha256sum {} + | cut -d' ' -f1 | grep -qx "$2"
}
# o_tree_prev_closed TREE: every non-null tree_prev of every record in the mirror of TREE names a record of the mirror (item 7).
o_tree_prev_closed() {
  local why
  o_dump "$1" "$FX/o-mirror"
  why=$(python3 -I -c '
import hashlib, json, os, sys
recs = {}
for root, _, files in os.walk(sys.argv[1]):
    for f in files:
        if f.endswith(".json"):
            data = open(os.path.join(root, f), "rb").read()
            recs[hashlib.sha256(data).hexdigest()] = data
bad = []
for sha, data in sorted(recs.items()):
    tp = json.loads(data).get("tree_prev")
    if tp is not None and tp not in recs:
        bad.append("%s names %s" % (sha, tp))
print("; ".join(bad))
sys.exit(1 if bad else 0)
' "$FX/o-mirror" 2>&1) || fail "a tree_prev of the mirror names a record that is not in it: $why"
}
# o_ref_edit TREE drop PATH... | TREE move FROM TO | TREE put PATH CONTENT | TREE link|gitlink PATH: rewrite rem.git's refs/check-record/1/TREE to a new commit,
# a child of its tip, whose tree is the tip's without PATH... (drop), with every path starting with FROM renamed to start with TO (move)
# or with the file PATH holding CONTENT (put), or with PATH as a symbolic link or a submodule entry. The ref is moved with a compare-and-swap, retried when a push lands in between.
o_ref_edit() {
  local tree=$1 mode=$2 ref tip new t n meta path p keep; shift 2
  ref=refs/check-record/1/$tree
  for n in 1 2 3 4 5; do
    tip=$(o_tip "$tree")
    [ -n "$tip" ] || fail "rem.git has no $ref to rewrite"
    : > "$FX/o-entries"
    while IFS=$'\t' read -r meta path; do
      case $mode in
        drop)
          keep=1
          for p in "$@"; do [ "$path" = "$p" ] && keep=0; done
          [ "$keep" = 1 ] || continue ;;
        move) case $path in "$1"*) path=$2${path#"$1"} ;; esac ;;
        link) [ "$path" != "$1" ] || meta="120000 ${meta#* }" ;;
        gitlink) [ "$path" != "$1" ] || meta="160000 commit $SK" ;;
        put) [ "$path" != "$1" ] || meta="100644 blob $(printf %s "$2" | cr_git -C "$REM" hash-object -w --stdin)" ;;
      esac
      printf '%s\t%s\n' "$meta" "$path" >> "$FX/o-entries"
    done < <(cr_git -C "$REM" ls-tree -r "$tip")
    rm -f "$FX/o-index"
    GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" read-tree --empty &&
      GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" update-index --index-info < "$FX/o-entries" &&
      t=$(GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" write-tree) &&
      new=$(cr_git -C "$REM" commit-tree "$t" -p "$tip" -m "fixture: rewrite of $ref") || fail "cannot build the rewrite of $ref"
    cr_git -C "$REM" update-ref "$ref" "$new" "$tip" 2>/dev/null && return 0
  done
  fail "cannot move $ref in rem.git: it kept moving"
}
# o_ref_plant TREE PATH CONTENT: create rem.git's refs/check-record/1/TREE as one commit (no parent) holding PATH (CONTENT through printf %b).
o_ref_plant() {
  local blob t c
  blob=$(printf '%b' "$3" | cr_git -C "$REM" hash-object -w --stdin) &&
    rm -f "$FX/o-index" &&
    GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" read-tree --empty &&
    GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" update-index --add --cacheinfo "100644,$blob,$2" &&
    t=$(GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" write-tree) &&
    c=$(cr_git -C "$REM" commit-tree "$t" -m "check-record/1 $1") &&
    cr_git -C "$REM" update-ref "refs/check-record/1/$1" "$c" || fail "cannot plant refs/check-record/1/$1 in rem.git"
  printf '%s\n' "$c"
}
# o_hold / o_release: while held, every push to rem.git waits in its pre-receive hook (40 s at most); fetches are not held. The
# fixtures use it so that two runs both fetch before either push lands, whether or not the implementation pushes pending records.
o_hold() {
  : > "$FX/o-hold" || fail "cannot make the hold file"
  printf '#!/bin/sh\nn=0\nwhile [ -e %s ] && [ "$n" -lt 400 ]; do sleep 0.1; n=$((n + 1)); done\nexit 0\n' "'$FX/o-hold'" > "$REM/hooks/pre-receive" &&
    chmod 755 "$REM/hooks/pre-receive" || fail "cannot install the hold hook"
}
o_release() { rm -f "$FX/o-hold"; }
# o_ci COMMIT TARGET DIGEST [ENV [COMMIT...]]: CI's decision (spec 11.4) on COMMIT pushed to a target whose head is TARGET, by the
# reference verifier in ci mode with --require-objects. The CI repository is made afresh: it holds COMMIT, TARGET and the
# further COMMITs (the subjects of the mirror's records), pushed from the real repository, and every record ref of rem.git fetched
# with its history. Sets CI_RC, CI_OUT (a file), CI_LINE (the `ci accepted|rejected ...` line), CI_WORD (accepted or rejected) and
# CI_VERDICT (the key's mirror verdict). A verifier that cannot decide (exit 2) fails the fixture.
o_ci() {
  local c=$1 t=$2 d=$3 e=${4:-none} ci=$FX/ci.git fmt x i=0
  shift 3; [ "$#" = 0 ] || shift
  rm -rf "$ci"
  fmt=$(cr_git -C "$REPO" rev-parse --show-object-format) || fail "cannot read the object format"
  cr_git init -q --bare --object-format="$fmt" "$ci" || fail "cannot make the CI repository"
  for x in "$c" "$t" "$@"; do
    i=$((i + 1))
    cr_git -C "$REPO" -c core.hooksPath=/dev/null push -q "$ci" "$x:refs/ci/$i" || fail "cannot give $x to the CI repository"
  done
  cr_git -C "$ci" fetch -q "$REM" '+refs/check-record/1/*:refs/check-record/1/*' || fail "CI cannot fetch the record refs of rem.git"
  o_decide "$c" "$t" "$d" "$e"
}
# o_decide COMMIT TARGET DIGEST ENV: the decision itself, in the CI repository that the last o_ci made. Sets what o_ci sets.
o_decide() {
  local re
  CI_OUT=$FX/ci.out.$RANDOM$RANDOM
  python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$1" --target "$2" --digest "$3" --env "$4" --require-objects >"$CI_OUT" 2>&1 </dev/null
  CI_RC=$?
  [ "$CI_RC" != 2 ] || fail "the CI verifier could not decide (exit 2, a usage error): $(cr_tail "$CI_OUT")"
  CI_LINE=$(grep '^ci \(accepted\|rejected\) ' "$CI_OUT" | tail -n 1)
  re='^ci (accepted|rejected) verdict=([a-z]+) '
  [[ $CI_LINE =~ $re ]] || fail "the CI verifier printed no decision (exit $CI_RC): $(cr_tail "$CI_OUT")"
  CI_WORD=${BASH_REMATCH[1]}; CI_VERDICT=${BASH_REMATCH[2]}
}
# o_expect_ci accepted|rejected [VERDICT]: the decision of the last o_ci, and the key's mirror verdict when given.
o_expect_ci() {
  [ "$CI_WORD" = "$1" ] || fail "CI: $CI_WORD, wanted $1 ($CI_LINE; $(grep '^reject: ' "$CI_OUT" | head -n 3 | tr '\n' '|'))"
  case $1 in accepted) [ "$CI_RC" = 0 ] || fail "CI accepted with exit $CI_RC" ;; *) [ "$CI_RC" = 1 ] || fail "CI rejected with exit $CI_RC" ;; esac
  [ -z "${2:-}" ] || [ "$CI_VERDICT" = "$2" ] || fail "CI: the mirror verdict of the key is $CI_VERDICT, wanted $2 ($CI_LINE)"
}
# o_drop_blob: N04's setup, remove the loose blob of s1.txt from the real repository so the checkout of S1 fails.
o_drop_blob() {
  local oid p
  oid=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "no blob s1.txt in S1"
  p=$REPO/.git/objects/${oid:0:2}/${oid:2}
  [ -f "$p" ] || fail "the blob $oid of S1 is not a loose object"
  rm -f "$p" || fail "cannot remove the blob $oid"
}
# o_no_subject_ref: the real repository holds no refs/check-record/subject/* ref.
o_no_subject_ref() {
  local r; r=$(cr_git -C "$REPO" for-each-ref --format='%(refname)' refs/check-record/subject/)
  [ -z "$r" ] || fail "a subject ref is left in the real repository: $r"
}
# o_other_refs REPO: every ref of a repository outside refs/check-record/, with its oid.
o_other_refs() { cr_git -C "$1" for-each-ref --format='%(refname) %(objectname)' | grep -v '^refs/check-record/' || :; }

# ---- fixtures -------------------------------------------------------------------------------------------------------------------------

# O01 push after a pass: the mirror holds exactly B0/<digest>/none/<principal>/ with the pending and pass records and their
# signatures, byte-equal to the ledger; no log, lock or HEAD.
fx_O01() {
  local d k
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  o_expect_mirror "$TREE_S1" "$B0/$d/none/$PA" "$k" 0000.pending.json 0001.pass.json
  expect_eq "$(o_files "$TREE_S1" | wc -l | tr -d ' ')" 4 "the number of files in the mirror"
}

# O02 record refs only: rem.git's main and t0 are unchanged and its one new ref is the record ref; the real repository's refs
# outside refs/check-record/ (its branches and tags) are unchanged (spec 9.3, 6.2).
fx_O02() {
  local rem_before repo_before want
  o_setup
  rem_before=$(cr_git -C "$REM" for-each-ref --format='%(refname) %(objectname)')
  repo_before=$(o_other_refs "$REPO")
  mkchecks 'a true\n'
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  [ -n "$(o_tip "$TREE_S1")" ] || fail "rem.git has no refs/check-record/1/$TREE_S1"
  want=$(printf '%s\nrefs/check-record/1/%s %s\n' "$rem_before" "$TREE_S1" "$(o_tip "$TREE_S1")" | LC_ALL=C sort)
  expect_eq "$(cr_git -C "$REM" for-each-ref --format='%(refname) %(objectname)' | LC_ALL=C sort)" "$want" "the refs of rem.git"
  expect_eq "$(o_other_refs "$REPO")" "$repo_before" "the real repository's refs outside refs/check-record/"
}

# O03 fast-forward on another signer's records: B's records for the key are in rem.git; A's push adds commits with one parent each
# on top of the previous tip; both principals' files are present; A's pending record names B's latest record in tree_prev.
fx_O03() {
  local d ka kb tip1 tip2 line
  o_setup_k
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  ka=$(keydir "$TREE_SK" "$BK" "$d" none); kb=$(keydir "$TREE_SK" "$BK" "$d" none "$L2")
  gate run --commit "$SK" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  tip1=$(o_tip "$TREE_SK")
  [ -n "$tip1" ] || fail "B's run pushed no record ref"
  gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  tip2=$(o_tip "$TREE_SK")
  [ "$tip2" != "$tip1" ] || fail "A's run did not push"
  cr_git -C "$REM" merge-base --is-ancestor "$tip1" "$tip2" || fail "the new tip does not descend from the previous tip (a forced push)"
  while IFS= read -r line; do
    [ "$(printf '%s\n' "$line" | wc -w | tr -d ' ')" = 2 ] || fail "a pushed commit does not have exactly one parent: $line"
  done < <(cr_git -C "$REM" rev-list --parents "$tip1..$tip2")
  o_expect_mirror "$TREE_SK" "$BK/$d/none/$PB" "$kb" 0000.pending.json 0001.pass.json
  o_expect_mirror "$TREE_SK" "$BK/$d/none/$PA" "$ka" 0000.pending.json 0001.pass.json
  expect_eq "$(o_field "$ka/0000.pending.json" /tree_prev)" "$(o_sha "$kb/0001.pass.json")" "A's /tree_prev (B's latest record)"
}

# O04 never a force: rem.git's ref holds other bytes at the path of 0001.pass.json. The run passes, stderr reports the conflict,
# the planted bytes stay (the planted commit is still the tip or an ancestor of it) and the local records stand.
fx_O04() {
  local d k path planted tip
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  path=$B0/$d/none/$PA/0001.pass.json
  planted=$(o_ref_plant "$TREE_S1" "$path" 'planted by the fixture\n')
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  [ -s "$ERR" ] || fail "stderr does not report the conflict at $path"
  tip=$(o_tip "$TREE_S1")
  [ -n "$tip" ] || fail "the record ref of rem.git was deleted"
  cr_git -C "$REM" merge-base --is-ancestor "$planted" "$tip" || fail "the planted commit is no longer in the ref's history (a forced push)"
  expect_eq "$(cr_git -C "$REM" cat-file blob "$tip:$path")" 'planted by the fixture' "the bytes at $path in rem.git"
  expect_file "$k/0000.pending.json"; expect_file "$k/0001.pass.json"
}

# O05 a push failure is not a run error: rem.git rejects every push; the run's status line and exit are those of a run without
# --remote, stderr reports the failed push, and the records stand.
fx_O05() {
  local d k
  o_setup
  printf '#!/bin/sh\necho "the fixture rejects every push" >&2\nexit 1\n' > "$REM/hooks/pre-receive" && chmod 755 "$REM/hooks/pre-receive" || fail "cannot install the hook"
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  expect_eq "$STATUS" "check-record/1 pass tree=$TREE_S1 base=$B0 digest=$d env=none" "the status line"
  [ -s "$ERR" ] || fail "stderr does not report the failed push"
  expect_file "$k/0000.pending.json"; expect_file "$k/0001.pass.json"
  [ -z "$(o_tip "$TREE_S1")" ] || fail "rem.git holds a record ref although it rejects every push"
}

# O06 fail records are pushed: the mirror holds 0000.pending.json and 0001.fail.json.
fx_O06() {
  local d k
  o_setup
  mkchecks 'a false\n'; d=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 1 fail
  o_expect_mirror "$TREE_S1" "$B0/$d/none/$PA" "$k" 0000.pending.json 0001.fail.json
}

# O07 aborted records are pushed: N04's setup (a blob of S1 removed, the checkout fails); the mirror holds 0000.pending.json and
# 0001.aborted.json.
fx_O07() {
  local d k
  o_setup
  o_drop_blob
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 1 error
  o_expect_mirror "$TREE_S1" "$B0/$d/none/$PA" "$k" 0000.pending.json 0001.aborted.json
}

# O08 CI accepts a sandboxed pass: after O01, C = S1 pushed to a target at B0; the trust set is read from B0.
fx_O08() {
  local d
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  o_ci "$S1" "$B0" "$d"
  o_expect_ci accepted pass
}

# O09 another signer's fail outranks: B (k-other, listed in BK) fails the key and pushes, then A passes the same key and pushes;
# CI rejects with the mirror verdict fail. The one checks file fails for B only: its step tests FIX_PORT, which the call of B
# sets to 0 (the profile fix passes the FIX_* names).
fx_O09() {
  local d port
  o_setup_k
  mkchecks 'a test "$FIX_PORT" != 0\n'; d=$(digest "$CHECKS")
  port=$FIX_PORT; FIX_PORT=0
  gate run --commit "$SK" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  FIX_PORT=$port
  expect_status 1 fail
  gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  o_ci "$SK" "$BK" "$d"
  o_expect_ci rejected fail
}

# O10 CI never accepts none: B0 lists none (T20); a pass written under the profile none is pushed. The mirror verdict is pass, but
# the deciding records name none (spec 11.4 item 5).
fx_O10() {
  local d
  fx_unsandboxed
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none --remote "$REM"
  expect_status 0 pass
  o_ci "$S1" "$B0" "$d"
  o_expect_ci rejected pass
}

# O11 the principal directory must match: after O01 the mirror's records are moved under qargi-00000000000000b2/; the records'
# runner.signer then differs from the directory's name (spec 11.4: such a record is invalid).
fx_O11() {
  local d
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  o_ref_edit "$TREE_S1" move "$B0/$d/none/$PA/" "$B0/$d/none/$PB/"
  o_ci "$S1" "$B0" "$d"
  o_expect_ci rejected invalid
}

# O12 the any-digest refusal in CI: the mirror holds a fail under digest A and a pass under digest B for the same tree, base and
# env. CI for digest B rejects although the key's own mirror verdict is pass; the decision is digest A's fail (spec 11.4 item 6).
fx_O12() {
  local ca cb da db
  o_setup
  mkchecks 'a false\n' "$W/ca"; ca=$CHECKS; da=$(digest "$ca")
  mkchecks 'a true\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb")
  gate run --commit "$S1" --checks "$ca" --remote "$REM"
  expect_status 1 fail
  gate run --commit "$S1" --checks "$cb" --remote "$REM"
  expect_status 0 pass
  o_ci "$S1" "$B0" "$db"
  o_expect_ci rejected pass
  o_ci "$S1" "$B0" "$da"
  o_expect_ci rejected fail
}

# O13 an unfinished pending record under another digest: a run of digest A is killed (kill -9, the gate only) after its pending
# record, so the ledger holds that pending record alone; a pass of digest B then pushes the tree's records (spec 9.3: the union
# holds this ledger's records of the tree). CI for digest B rejects: the dead pending record counts as a fail.
fx_O13() {
  local ca cb da db kda
  o_setup
  mkchecks 'a sleep 30\n' "$W/ca"; ca=$CHECKS; da=$(digest "$ca")
  mkchecks 'a true\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb")
  kda=$(keydir "$TREE_S1" "$B0" "$da" none)
  gate_bg a run --commit "$S1" --checks "$ca" --remote "$REM"
  # HEAD last (spec 9.2): a ledger with a record and no HEAD, left by a kill before that, is invalid for every later run
  wait_until 30 grep -qs "/$da/none/0000.pending.json\$" "$L/check-record-1/HEAD" || fail "HEAD of the ledger does not name the pending record of digest A"
  kill -9 "$BG_PID" 2>/dev/null
  gate_wait a
  expect_eq "$(ledger_files | grep "/$da/" | tr '\n' ' ')" "$TREE_S1/$B0/$da/none/0000.pending.json $TREE_S1/$B0/$da/none/0000.pending.json.sig " "digest A's records after the kill"
  gate run --commit "$S1" --checks "$cb" --remote "$REM"
  expect_status 0 pass
  o_expect_mirror "$TREE_S1" "$B0/$da/none/$PA" "$kda" 0000.pending.json
  o_ci "$S1" "$B0" "$db"
  o_expect_ci rejected pass
  o_ci "$S1" "$B0" "$da"
  o_expect_ci rejected fail
}

# O14 another env does not refuse in CI: a fail under digest A for env none and a pass under digest B for env abc123def456; CI for
# digest B and env abc123def456 accepts (the refusal is per env).
fx_O14() {
  local ca cb db
  o_setup
  mkchecks 'a false\n' "$W/ca"; ca=$CHECKS
  mkchecks 'a true\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb")
  gate run --commit "$S1" --checks "$ca" --remote "$REM"
  expect_status 1 fail
  gate run --commit "$S1" --checks "$cb" --env abc123def456 --remote "$REM"
  expect_status 0 pass
  o_ci "$S1" "$B0" "$db" abc123def456
  o_expect_ci accepted pass
}

# O15 fetch before the run: B's pass for (tree(SK), BK, digest B) is in rem.git; A's ledger holds nothing of the tree. A's run of
# digest A names B's pass in tree_prev, and CI accepts digest A.
fx_O15() {
  local ca cb da db ka kb
  o_setup_k
  mkchecks 'a true\n' "$W/ca"; ca=$CHECKS; da=$(digest "$ca")
  mkchecks 'a true\n# b\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb")
  ka=$(keydir "$TREE_SK" "$BK" "$da" none); kb=$(keydir "$TREE_SK" "$BK" "$db" none "$L2")
  gate run --commit "$SK" --checks "$cb" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  [ -z "$(ledger_files)" ] || fail "A's ledger holds records before A's run"
  gate run --commit "$SK" --checks "$ca" --remote "$REM"
  expect_status 0 pass
  expect_eq "$(o_field "$ka/0000.pending.json" /tree_prev)" "$(o_sha "$kb/0001.pass.json")" "A's /tree_prev (B's pass, fetched)"
  o_ci "$SK" "$BK" "$da"
  o_expect_ci accepted pass
}

# O16 fetch failure: --remote names no repository. The run reports error with exit 1 and writes nothing: no record, no log, no
# HEAD (the key directory may hold its lock; see the readings at the top), and no subject ref is left.
fx_O16() {
  local extra
  o_setup
  mkchecks 'a true\n'
  gate run --commit "$S1" --checks "$CHECKS" --remote "$FX/nonexistent.git"
  expect_status 1 error
  [ -z "$(ledger_files)" ] || fail "records were written: $(ledger_files | tr '\n' ' ')"
  if [ -e "$L" ]; then
    extra=$(find "$L" -type f ! -name lock ! -name append.lock | tr '\n' ' ')
    [ -z "$extra" ] || fail "files were written to the ledger: $extra"
  fi
  o_no_subject_ref
}

# O17 a deleted fail, then a pass: A fails SK under digest A and pushes. B runs digest B (`a sleep 3`), fetching at its start, so
# its pending record names A's fail. During B's step the fixture rewrites rem.git's ref without A's 0001.fail.json and its .sig.
# B passes and pushes; CI rejects digest B, because B's pending record names a record absent from the mirror (spec 11.4 item 7).
fx_O17() {
  local ca cb da db ka kb tp p
  o_setup_k
  mkchecks 'a false\n' "$W/ca"; ca=$CHECKS; da=$(digest "$ca"); ka=$(keydir "$TREE_SK" "$BK" "$da" none)
  mkchecks 'a sleep 3\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb"); kb=$(keydir "$TREE_SK" "$BK" "$db" none "$L2")
  p=$BK/$da/none/$PA
  gate run --commit "$SK" --checks "$ca" --remote "$REM"
  expect_status 1 fail
  gate_bg b run --commit "$SK" --checks "$cb" --ledger "$L2" --key "$KEY2" --remote "$REM"
  wait_for "$kb/0000.pending.json" 30 || fail "B's pending record did not appear"
  tp=$(o_field "$kb/0000.pending.json" /tree_prev)
  expect_eq "$tp" "$(o_sha "$ka/0001.fail.json")" "B's /tree_prev (A's fail, fetched at B's start)"
  o_ref_edit "$TREE_SK" drop "$p/0001.fail.json" "$p/0001.fail.json.sig"
  gate_wait b
  expect_status 0 pass
  o_has_record "$TREE_SK" "$(o_sha "$kb/0001.pass.json")" || fail "B's pass was not pushed"
  ! o_has_record "$TREE_SK" "$tp" || fail "A's fail is still in the mirror"
  o_ci "$SK" "$BK" "$db"
  o_expect_ci rejected
}

# O18 a deleted only fail: A's fail on SK is pushed; the fixture rewrites the ref without (a) 0001.fail.json, then (b) also without
# 0000.pending.json (each with its .sig). CI for digest A rejects: (a) the dead pending record is a fail, (b) no pass exists.
fx_O18() {
  local da p
  o_setup_k
  mkchecks 'a false\n'; da=$(digest "$CHECKS")
  p=$BK/$da/none/$PA
  gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
  expect_status 1 fail
  o_ref_edit "$TREE_SK" drop "$p/0001.fail.json" "$p/0001.fail.json.sig"
  o_ci "$SK" "$BK" "$da"
  o_expect_ci rejected fail
  o_ref_edit "$TREE_SK" drop "$p/0000.pending.json" "$p/0000.pending.json.sig"
  o_ci "$SK" "$BK" "$da"
  o_expect_ci rejected none
}

# O19 a second principal without fetch: A's pass for digest A on SK is pushed. B runs SK with digest B and no --remote (a pass whose
# pending record has tree_prev null), then runs SK2 (the same tree on BK2, a copy of BK: a new key) with --remote, which pushes
# every record of the tree in B's ledger. B's first records form a late root (spec 11.4 item 8): CI rejects digest B, invalid.
fx_O19() {
  local ca cb db kb bk2 sk2
  o_setup_k
  mkchecks 'a true\n' "$W/ca"; ca=$CHECKS
  mkchecks 'a true\n# b\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb"); kb=$(keydir "$TREE_SK" "$BK" "$db" none "$L2")
  bk2=$(mkct "$REPO" "$(treeof "$BK")" 'base with a second principal, again' "$B0") || fail "cannot make BK2"
  sk2=$(mkct "$REPO" "$TREE_SK" 'subject with a second principal, again' "$bk2") || fail "cannot make SK2"
  gate run --commit "$SK" --checks "$ca" --remote "$REM"
  expect_status 0 pass
  gate run --commit "$SK" --checks "$cb" --ledger "$L2" --key "$KEY2"
  expect_status 0 pass
  expect_eq "$(o_field "$kb/0000.pending.json" /tree_prev)" null "B's first /tree_prev (no fetch)"
  gate run --commit "$sk2" --checks "$cb" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  o_expect_mirror "$TREE_SK" "$BK/$db/none/$PB" "$kb" 0000.pending.json 0001.pass.json
  o_ci "$SK" "$BK" "$db" none "$sk2"
  o_expect_ci rejected invalid
}

# O20 an honest race is refused for good: A and B run SK with the same checks and env (`a sleep 3`), started together; both fetch an
# empty ref (rem.git holds every push until both pending records exist), so both pending records have tree_prev null. Whichever
# push lands second holds a late root: CI rejects, invalid. That principal's second run gives pass locally without a new record,
# and CI still rejects. Intended fail-closed behaviour (spec 14), not a bug.
fx_O20() {
  local d ka kb first late before
  o_setup_k
  mkchecks 'a sleep 3\n'; d=$(digest "$CHECKS")
  ka=$(keydir "$TREE_SK" "$BK" "$d" none); kb=$(keydir "$TREE_SK" "$BK" "$d" none "$L2")
  o_hold
  gate_bg a run --commit "$SK" --checks "$CHECKS" --remote "$REM"
  gate_bg b run --commit "$SK" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  wait_for "$ka/0000.pending.json" 30 || fail "A's pending record did not appear"
  wait_for "$kb/0000.pending.json" 30 || fail "B's pending record did not appear"
  o_release
  gate_wait a; expect_status 0 pass
  gate_wait b; expect_status 0 pass
  expect_eq "$(o_field "$ka/0000.pending.json" /tree_prev)" null "A's /tree_prev"
  expect_eq "$(o_field "$kb/0000.pending.json" /tree_prev)" null "B's /tree_prev"
  o_expect_mirror "$TREE_SK" "$BK/$d/none/$PA" "$ka" 0000.pending.json 0001.pass.json
  o_expect_mirror "$TREE_SK" "$BK/$d/none/$PB" "$kb" 0000.pending.json 0001.pass.json
  first=$(cr_git -C "$REM" rev-list --first-parent --reverse "$(o_tip "$TREE_SK")" | head -n 1)
  first=$(cr_git -C "$REM" ls-tree -r --name-only "$first" | cut -d/ -f4 | LC_ALL=C sort -u)
  case $first in "$PA") late=$PB ;; "$PB") late=$PA ;; *) fail "the first commit of the record ref adds the records of [$first], not of one principal" ;; esac
  o_ci "$SK" "$BK" "$d"
  o_expect_ci rejected invalid
  if [ "$late" = "$PA" ]; then
    before=$(ledger_files "$L")
    gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
    expect_status 0 pass
    expect_eq "$(ledger_files "$L")" "$before" "A's ledger after its second run"
  else
    before=$(ledger_files "$L2")
    gate run --commit "$SK" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
    expect_status 0 pass
    expect_eq "$(ledger_files "$L2")" "$before" "B's ledger after its second run"
  fi
  o_ci "$SK" "$BK" "$d"
  o_expect_ci rejected invalid
}

# o_fork SUBJECT CHECKS_A CHECKS_FOR_A2 CHECKS_FOR_B [FAILPORT]: the setup of O21 and O22 on SUBJECT (a child of BK): A's pass of
# CHECKS_A is pushed; then A and B both fetch it and run together (rem.git holds pushes until both pending records exist), A with
# CHECKS_FOR_A2 and B with CHECKS_FOR_B (B with FIX_PORT=0 when FAILPORT is given). Sets O_PASS_A (the sha256 of A's first pass),
# O_KA2, O_KB (the key directories of the two runs), O_RC_A2 and O_WORD_A2, O_RC_B and O_WORD_B.
o_fork() {
  local s=$1 ca=$2 ca2=$3 cb=$4 tree port ka
  tree=$(treeof "$s")
  ka=$(keydir "$tree" "$BK" "$(digest "$ca")" none)
  O_KA2=$(keydir "$tree" "$BK" "$(digest "$ca2")" none); O_KB=$(keydir "$tree" "$BK" "$(digest "$cb")" none "$L2")
  gate run --commit "$s" --checks "$ca" --remote "$REM"
  expect_status 0 pass
  O_PASS_A=$(o_sha "$ka/0001.pass.json")
  o_hold
  gate_bg a2 run --commit "$s" --checks "$ca2" --remote "$REM"
  port=$FIX_PORT; [ -z "${5:-}" ] || FIX_PORT=0
  gate_bg b run --commit "$s" --checks "$cb" --ledger "$L2" --key "$KEY2" --remote "$REM"
  FIX_PORT=$port
  wait_for "$O_KA2/0000.pending.json" 30 || fail "A's second pending record did not appear"
  wait_for "$O_KB/0000.pending.json" 30 || fail "B's pending record did not appear"
  o_release
  gate_wait a2; O_RC_A2=$RC; O_WORD_A2=$WORD
  gate_wait b; O_RC_B=$RC; O_WORD_B=$WORD
  expect_eq "$(o_field "$O_KA2/0000.pending.json" /tree_prev)" "$O_PASS_A" "A's second /tree_prev (A's first pass)"
  expect_eq "$(o_field "$O_KB/0000.pending.json" /tree_prev)" "$O_PASS_A" "B's /tree_prev (A's first pass, fetched)"
}

# O21 a fork of two passes: A's pass for digest A on SK is pushed; A and B both fetch it and run digest B together, and both push.
# Their pending records name the same tree_prev (a fork), every tree_prev is present, and CI accepts digest B.
fx_O21() {
  local ca cb db
  o_setup_k
  mkchecks 'a true\n' "$W/ca"; ca=$CHECKS
  mkchecks 'a sleep 3\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb")
  o_fork "$SK" "$ca" "$cb" "$cb"
  expect_eq "$O_RC_A2 $O_WORD_A2" "0 pass" "A's second run"
  expect_eq "$O_RC_B $O_WORD_B" "0 pass" "B's run"
  o_expect_mirror "$TREE_SK" "$BK/$db/none/$PA" "$O_KA2" 0000.pending.json 0001.pass.json
  o_expect_mirror "$TREE_SK" "$BK/$db/none/$PB" "$O_KB" 0000.pending.json 0001.pass.json
  o_tree_prev_closed "$TREE_SK"
  o_ci "$SK" "$BK" "$db"
  o_expect_ci accepted pass
}

# O22 a fork with a fail branch: as O21, but B's run fails, (a) on SK with the same key as A's new run (its step fails for B only:
# B's call sets FIX_PORT to 0), and (b) on SKC (a child of BK with another tree) with digest C instead of B. CI for digest B
# rejects both: (a) the key's mirror verdict is fail; (b) the any-digest refusal, digest C's verdict being fail.
fx_O22() {
  local ca cb cc db dc skc
  o_setup_k
  mkchecks 'a true\n' "$W/ca"; ca=$CHECKS
  mkchecks 'a sleep 3\nb test "$FIX_PORT" != 0\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb")
  o_fork "$SK" "$ca" "$cb" "$cb" failport
  expect_eq "$O_RC_A2 $O_WORD_A2" "0 pass" "(a) A's second run"
  expect_eq "$O_RC_B $O_WORD_B" "1 fail" "(a) B's run"
  o_ci "$SK" "$BK" "$db"
  o_expect_ci rejected fail
  skc=$(mkc "$REPO" "$BK" 'subject c' 'sk.txt=subject c\n') || fail "cannot make SKC"
  mkchecks 'a sleep 3\n' "$W/cb2"; cb=$CHECKS; db=$(digest "$cb")
  mkchecks 'a sleep 3\nb false\n' "$W/cc"; cc=$CHECKS; dc=$(digest "$cc")
  o_fork "$skc" "$ca" "$cb" "$cc"
  expect_eq "$O_RC_A2 $O_WORD_A2" "0 pass" "(b) A's second run"
  expect_eq "$O_RC_B $O_WORD_B" "1 fail" "(b) B's run"
  o_ci "$skc" "$BK" "$db"
  o_expect_ci rejected pass
  o_ci "$skc" "$BK" "$dc"
  o_expect_ci rejected fail
}

# O23 no remote, a local tree chain: a fresh ledger; SK is run with digest A, then with digest B, both without --remote; the second
# run's pending record names the first run's pass in tree_prev.
fx_O23() {
  local ca cb ka kb
  o_setup_k
  mkchecks 'a true\n' "$W/ca"; ca=$CHECKS; ka=$(keydir "$TREE_SK" "$BK" "$(digest "$ca")" none)
  mkchecks 'a true\n# b\n' "$W/cb"; cb=$CHECKS; kb=$(keydir "$TREE_SK" "$BK" "$(digest "$cb")" none)
  gate run --commit "$SK" --checks "$ca"
  expect_status 0 pass
  gate run --commit "$SK" --checks "$cb"
  expect_status 0 pass
  expect_eq "$(o_field "$kb/0000.pending.json" /tree_prev)" "$(o_sha "$ka/0001.pass.json")" "the second run's /tree_prev"
}

# ---- ERRATA.md E4 condition 2: a record in the mirror lies where it says it belongs ----------------------------------------------------

# o_hidden: the setup of O24 and O25: A fails SK under digest A and pushes; B, which fetches that fail, passes SK under digest B and
# pushes. CI rejects digest B by the any-digest refusal. Sets DB (digest B) and O_FAIL (the mirror path of A's principal directory).
o_hidden() {
  local ca cb da
  o_setup_k
  mkchecks 'a false\n' "$W/ca"; ca=$CHECKS; da=$(digest "$ca")
  mkchecks 'a true\n' "$W/cb"; cb=$CHECKS; DB=$(digest "$cb")
  O_FAIL=$BK/$da/none/$PA
  gate run --commit "$SK" --checks "$ca" --remote "$REM"
  expect_status 1 fail
  gate run --commit "$SK" --checks "$cb" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  o_ci "$SK" "$BK" "$DB"
  o_expect_ci rejected pass
}
# o_astray PATH WHY: the last o_ci rejected for the file PATH of the mirror, and says WHY (a grep pattern).
o_astray() {
  o_expect_ci rejected pass
  grep -qF "reject: the mirror file '$1' does not belong at its place: " "$CI_OUT" && grep -q "^reject: the mirror file .*$2" "$CI_OUT" ||
    fail "CI does not say that $1 does not belong at its place ($2): $(cr_tail "$CI_OUT")"
}

# O24 a fail moved to another env: A's records are moved from env none to env zzz of the same base and digest. Every record is still in
# the ref, so item 7 is met, and item 6 looks under env none alone. CI rejects digest B: the records say env none.
fx_O24() {
  o_hidden
  o_ref_edit "$TREE_SK" move "$O_FAIL/" "${O_FAIL%/none/*}/zzz/$PA/"
  o_ci "$SK" "$BK" "$DB"
  o_astray "${O_FAIL%/none/*}/zzz/$PA/0001.fail.json" 'it says the env none, not zzz'
}

# O25 a fail moved to another base: as O24, with A's records moved from the base BK to root.
fx_O25() {
  o_hidden
  o_ref_edit "$TREE_SK" move "$O_FAIL/" "root/${O_FAIL#*/}/"
  o_ci "$SK" "$BK" "$DB"
  o_astray "root/${O_FAIL#*/}/0001.fail.json" "it says the base $BK, not root"
}

# o_unnamed: B's pass is pushed first and A's fail after it, so that no tree_prev names the fail. Sets DA, DB and O_FAIL.
o_unnamed() {
  local ca cb
  o_setup_k
  mkchecks 'a false\n' "$W/ca"; ca=$CHECKS; DA=$(digest "$ca")
  mkchecks 'a true\n' "$W/cb"; cb=$CHECKS; DB=$(digest "$cb")
  O_FAIL=$BK/$DA/none/$PA
  gate run --commit "$SK" --checks "$cb" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  gate run --commit "$SK" --checks "$ca" --remote "$REM"
  expect_status 1 fail
}

# O26 a fail made unreadable or renamed, with no record that names it (o_unnamed). (a) A's records are moved to env zzz, and the
# fail is cut short; (b) in place, they get names that a key directory ignores (NAME.log); (c) the fail is a symbolic link, then a
# submodule entry. CI rejects digest B: a file of the mirror is a record of its place, or that record's signature.
fx_O26() {
  local da db dir n
  o_unnamed
  da=$DA; db=$DB
  dir=$BK/$da/zzz/$PA
  o_ref_edit "$TREE_SK" move "$BK/$da/none/$PA/" "$dir/"
  o_ref_edit "$TREE_SK" drop "$dir/0000.pending.json" "$dir/0000.pending.json.sig"
  o_ref_edit "$TREE_SK" put "$dir/0001.fail.json" '{"key":'
  o_ci "$SK" "$BK" "$db"
  o_astray "$dir/0001.fail.json" 'it is not canonical JSON'
  dir=$BK/$da/none/$PA
  o_ref_edit "$TREE_SK" move "$BK/$da/zzz/$PA/" "$dir/"
  for n in 0001.fail.json.sig 0001.fail.json; do o_ref_edit "$TREE_SK" move "$dir/$n" "$dir/$n.log"; done
  o_ci "$SK" "$BK" "$db"
  o_astray "$dir/0001.fail.json.log" 'its name is not that of a record or of a signature'
  for n in 0001.fail.json.sig 0001.fail.json; do o_ref_edit "$TREE_SK" move "$dir/$n.log" "$dir/$n"; done
  for n in link gitlink; do
    o_ref_edit "$TREE_SK" "$n" "$dir/0001.fail.json"
    o_ci "$SK" "$BK" "$db"
    o_expect_ci rejected pass
    grep -q "^reject: the mirror holds paths .*no ordinary file: .*$dir/0001.fail.json" "$CI_OUT" || fail "CI does not name the $n: $(cr_tail "$CI_OUT")"
  done
}

# ---- ERRATA.md E4 condition 3: the objects as stored ------------------------------------------------------------------------------------

# O27 a replacement ref: S1 has a pass and CI accepts it. X, another child of B0 with other content, has none. With a replacement ref
# in the CI repository that shows S1 in the place of X, CI still judges X itself, and rejects it: its tree has no record ref.
fx_O27() {
  local d x
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  x=$(mkc "$REPO" "$B0" 'not gated' 's1.txt=not gated\n') || fail "cannot make X"
  o_ci "$S1" "$B0" "$d" none "$x"
  o_expect_ci accepted pass
  cr_git -C "$FX/ci.git" replace "$x" "$S1" || fail "cannot make the replacement ref"
  o_decide "$x" "$B0" "$d" none
  o_expect_ci rejected none
}

# O28 a graft file in the CI repository, even one that changes nothing: the ci mode and the key mode cannot decide (exit 2). An empty
# graft file changes nothing.
fx_O28() {
  local d k gf
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS"); k=$(keydir "$TREE_S1" "$B0" "$d" none)
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  o_ci "$S1" "$B0" "$d"
  o_expect_ci accepted pass
  gf=$FX/ci.git/info/grafts
  mkdir -p "${gf%/*}" && : > "$gf" || fail "cannot make the graft file"
  o_decide "$S1" "$B0" "$d" none
  o_expect_ci accepted pass
  printf '%s %s\n' "$S1" "$B0" > "$gf"
  python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$S1" --target "$B0" --digest "$d" --require-objects >"$FX/o-graft.out" 2>&1 </dev/null
  expect_eq "$?" 2 "the exit of the ci mode with a graft file"
  python3 -I "$CR_VERIFY" key "$k" --repo "$FX/ci.git" >"$FX/o-graft.out" 2>&1 </dev/null
  expect_eq "$?" 2 "the exit of the key mode with a graft file"
}

# O29 (E4 condition 4) CI is told what it trusts: C1, a child of B0, adds k-other to the trust set, and C2 on it has a pass by k-other.
# The ci mode without --target or without --require-objects is a usage error (exit 2) that prints no decision and names the option;
# with the real head B0 as the target it rejects.
fx_O29() {
  local d opts
  o_setup_k
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$SK" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  o_ci "$SK" "$B0" "$d" none "$BK"
  o_expect_ci rejected
  for opts in "--require-objects" "--target $B0" ""; do
    # shellcheck disable=SC2086  # the words of opts are options and an oid
    python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$SK" --digest "$d" $opts >"$FX/o-usage.out" 2>&1 </dev/null
    expect_eq "$?" 2 "the exit of the ci mode with only '$opts'"
    ! grep -q '^ci ' "$FX/o-usage.out" || fail "the ci mode with only '$opts' printed a decision: $(cr_tail "$FX/o-usage.out")"
    case $opts in --target*) opts=--require-objects ;; *) opts=--target ;; esac
    grep -q -e "$opts is missing" "$FX/o-usage.out" || fail "the ci mode does not name the missing $opts: $(cr_tail "$FX/o-usage.out")"
  done
}

# O30 a fail removed with its pending record, its signature left behind: CI rejects, for the signature has no record beside it.
fx_O30() {
  o_unnamed
  o_ref_edit "$TREE_SK" drop "$O_FAIL/0000.pending.json" "$O_FAIL/0000.pending.json.sig" "$O_FAIL/0001.fail.json"
  o_ci "$SK" "$BK" "$DB"
  o_astray "$O_FAIL/0001.fail.json.sig" 'the record it signs is not beside it'
}

# O31 the history of the record ref must be whole (item 8): fetched with --depth 1 it is a usage error with no decision. A shallow
# fetch of the subject and of the target changes nothing.
fx_O31() {
  local d ref
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  ref=refs/check-record/1/$TREE_S1
  o_ref_edit "$TREE_S1" drop no-such-path
  o_ci "$S1" "$B0" "$d"
  o_expect_ci accepted pass
  mv "$FX/ci.git" "$FX/whole.git"
  cr_git init -q --bare --object-format="$(cr_git -C "$REPO" rev-parse --show-object-format)" "$FX/ci.git" &&
    cr_git -C "$FX/ci.git" fetch -q --depth 1 "file://$FX/whole.git" '+refs/ci/*:refs/ci/*' &&
    cr_git -C "$FX/ci.git" fetch -q "file://$REM" "+$ref:$ref" || fail "cannot make the shallow CI repository"
  [ "$(cr_git -C "$FX/ci.git" rev-parse --is-shallow-repository)" = true ] || fail "the setup is not shallow"
  o_decide "$S1" "$B0" "$d" none
  o_expect_ci accepted pass
  cr_git -C "$FX/ci.git" update-ref -d "$ref"
  cr_git -C "$FX/ci.git" fetch -q --depth 1 "file://$REM" "+$ref:$ref" || fail "cannot fetch the record ref with --depth 1"
  [ "$(cr_git -C "$FX/ci.git" rev-list --count "$ref")" = 1 ] || fail "the record ref is not cut"
  python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$S1" --target "$B0" --digest "$d" --require-objects >"$FX/o-shallow.out" 2>&1 </dev/null
  expect_eq "$?" 2 "the exit of the ci mode with a cut history of the record ref"
  ! grep -q '^ci ' "$FX/o-shallow.out" || fail "a decision was printed: $(cr_tail "$FX/o-shallow.out")"
  grep -q 'incomplete (a shallow fetch)' "$FX/o-shallow.out" || fail "the message does not say why: $(cr_tail "$FX/o-shallow.out")"
}

# ---- ERRATA.md E4 conditions 10, 12 and 13 -----------------------------------------------------------------------------------------------

# o_forge TREE CODE: S1's pass for $CHECKS (a run without --remote), rewritten by CODE and planted as the record ref of TREE (plant_forged).
o_forge() {
  local dig; dig=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  plant_forged "$1" "$(keydir "$TREE_S1" "$B0" "$dig" none)" "$B0/$dig/none/$PA" "$KEY" "$2"
}

# O32 a signer's pass that names the checks file and says that other steps ran: with --checks FILE, CI rejects a step command, a step name
# or ignored paths that are not the file's. The digest covers only the bytes of the file, so with --digest alone CI cannot tell.
fx_O32() {
  local code d
  o_setup
  mkchecks 'a true\nb true\n'; d=$(digest "$CHECKS")
  for code in 'pass' 'r["steps"][1]["command"] = "echo b"' 'r["steps"][0]["name"] = "z"' 'r["checks"]["ignored_paths"] = ["build/"]'; do
    rm -rf "$L"
    o_forge "$TREE_S1" "$code"
    o_ci "$S1" "$B0" "$d"
    o_expect_ci accepted pass
    python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$S1" --target "$B0" --checks "$CHECKS" --require-objects >"$FX/o-checks.out" 2>&1 </dev/null
    RC=$?
    if [ "$code" = pass ]; then expect_eq "$RC" 0 "the exit of the ci mode with the checks file of true records"
    else
      expect_eq "$RC" 1 "the exit of the ci mode with --checks after $code"
      grep -q 'steps or ignored_paths differ from the checks file' "$FX/o-checks.out" || fail "CI does not say what differs: $(cr_tail "$FX/o-checks.out")"
    fi
  done
}

# O33 a merge commit in the history of the record ref. A's fail under digest A is the first root; B's pass under digest B is a root of its
# own. With B's records alone on top of A's history, item 8 rejects: B's root is late. A merge with B's history as its first parent and A's
# as its second is a fast-forward too, and in its first-parent history B's root is the first one. CI rejects the merge commit.
fx_O33() {
  local ca cb d ref old new m c
  o_setup_k
  mkchecks 'a false\n' "$W/ca"; ca=$CHECKS
  mkchecks 'a true\n' "$W/cb"; cb=$CHECKS; d=$(digest "$cb")
  ref=refs/check-record/1/$TREE_SK
  gate run --commit "$SK" --checks "$ca" --remote "$REM"
  expect_status 1 fail
  old=$(o_tip "$TREE_SK")
  cr_git -C "$REM" update-ref -d "$ref" || fail "cannot remove the record ref"
  gate run --commit "$SK" --checks "$cb" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  new=$(o_tip "$TREE_SK")
  c=$(cr_git -C "$REM" commit-tree "$new^{tree}" -p "$old" -m 'fixture: one parent') &&
    m=$(cr_git -C "$REM" commit-tree "$new^{tree}" -p "$new" -p "$old" -m 'fixture: a merge') || fail "cannot make the commits"
  cr_git -C "$REM" update-ref "$ref" "$c" || fail "cannot move the record ref"
  o_ci "$SK" "$BK" "$d"
  o_expect_ci rejected invalid
  cr_git -C "$REM" merge-base --is-ancestor "$old" "$m" || fail "the setup is no fast-forward"
  cr_git -C "$REM" update-ref "$ref" "$m" || fail "cannot move the record ref"
  o_ci "$SK" "$BK" "$d"
  o_expect_ci rejected pass
  grep -q "^reject: the history of the record ref holds a commit with more than one parent: $m" "$CI_OUT" || fail "CI does not name the merge commit: $(cr_tail "$CI_OUT")"
}

# O34 a commit that breaks its own trust set, with a pass: nothing could be gated on it afterwards, and a trust set that is not valid is no
# reason for the bootstrap rule. CI rejects it.
fx_O34() {
  local c d bad
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  for bad in '.check-record/allowed_signers=not a signer\n' '.check-record/envs=-' '.check-record/envs=# none\n' '.check-record/allowed_signers=' \
    ".check-record/sandbox_profiles=none $SHA_NONE\n"; do
    rm -rf "$L"
    c=$(mkc "$REPO" "$B0" 'a broken trust set' "$bad") || fail "cannot build the commit"
    o_forge "$(treeof "$c")" "r['key']['tree'] = '$(treeof "$c")'; r['subject'].update(commit='$c')"
    o_ci "$c" "$B0" "$d"
    o_expect_ci rejected pass
    grep -q "^reject: the commit's own tree has a .check-record entry and no valid trust set" "$CI_OUT" || fail "CI does not say why: $(cr_tail "$CI_OUT")"
  done
}

# O35 (E4 condition 14) --remote with --trust: a valid set of the base has to list the signer, the env and the profile too, else exit 2 with
# nothing made. The same for a base that is missing (a shallow clone; `merge` always has its base). A base with no valid set does not stop it.
fx_O35() {
  local tr=$FX/trust f sha s
  local -a b set_=()
  o_setup
  mkchecks 'a true\n'
  mkdir "$tr" && for f in allowed_signers sandbox_profiles envs; do cr_git -C "$REPO" show "$B0:.check-record/$f" > "$tr/$f" || fail "cannot copy the trust set"; done
  sha=$(profile other) || fail "cannot make a profile"
  { cr_signers_line k-other; echo; } >> "$tr/allowed_signers"; echo "other $sha" >> "$tr/sandbox_profiles"; echo more >> "$tr/envs"
  # shellcheck disable=SC2034
  FX_TRUST=$tr
  snap_ledger
  for f in "--key $KEY2" "--env more" "--sandbox other"; do
    # shellcheck disable=SC2086
    gate run --commit "$S1" --checks "$CHECKS" --trust "$tr" --remote "$REM" $f
    expect_status 2 -
    expect_ledger_unchanged
    expect_eq "$(o_tip "$TREE_S1")" "" "the record ref after run $f"
  done
  cr_git clone -q --depth 1 "file://$REPO" "$FX/shallow" && ! cr_git -C "$FX/shallow" cat-file -e "$B0" 2>/dev/null || fail "cannot make a shallow clone"
  gate run --repo "$FX/shallow" --commit "$S1" --checks "$CHECKS" --trust "$tr" --key "$KEY2" --remote "$REM"
  expect_status 2 -
  expect_ledger_unchanged
  expect_eq "$(o_tip "$TREE_S1")" "" "the record ref after a run in a shallow clone"
  gate run --commit "$S1" --checks "$CHECKS" --trust "$tr" --remote "$REM"
  expect_status 0 pass
  [ -n "$(o_tip "$TREE_S1")" ] || fail "a listed signer with --trust pushed nothing"
  for f in allowed_signers sandbox_profiles envs; do set_+=(".check-record/$f=$(sed ':a;N;$!ba;s/\n/\\n/g' "$tr/$f")\n"); done
  for f in "a damaged set" "no set"; do
    b=(.check-record/envs=-); [ "$f" = "a damaged set" ] || b+=(.check-record/allowed_signers=- .check-record/sandbox_profiles=-)
    s=$(mkc "$REPO" "$B0" "$f" "${b[@]}") && s=$(mkc "$REPO" "$s" "on $f" "x.txt=$f\n" "${set_[@]}") || fail "cannot make the commits"
    gate run --commit "$s" --checks "$CHECKS" --trust "$tr" --key "$KEY2" --remote "$REM"
    expect_status 0 pass
  done
  return 0
}

# O36 (E4 condition 15) --remote with a record of another commit under the same tree, base and env in the record ref, whatever its digest:
# `refused`, nothing recorded or pushed, and CI still accepts that commit. A pass that the ledger has stays the answer.
fx_O36() {
  local ca x d tip
  o_setup_k
  mkchecks 'a true\n' "$W/ca"; ca=$CHECKS; d=$(digest "$ca")
  x=$(mkct "$REPO" "$TREE_SK" 'another commit with this tree and base' "$BK") && cr_git -C "$REPO" update-ref refs/heads/other "$x" || fail "cannot make the commit"
  gate run --commit "$x" --checks "$ca" --ledger "$FX/ledger-x" --key "$KEY2"
  expect_status 0 pass
  gate run --commit "$SK" --checks "$ca" --remote "$REM"
  expect_status 0 pass
  tip=$(o_tip "$TREE_SK")
  mkchecks 'a true\n# b\n' "$W/cb"
  for ca in "$ca" "$CHECKS"; do
    gate run --commit "$x" --checks "$ca" --ledger "$L2" --key "$KEY2" --remote "$REM"
    expect_status 1 refused
    expect_eq "$(ledger_files "$L2")" "" "the records of the second ledger"
    expect_eq "$(o_tip "$TREE_SK")" "$tip" "the record ref"
  done
  o_ci "$SK" "$BK" "$d"
  o_expect_ci accepted pass
  gate run --commit "$x" --checks "$W/ca" --ledger "$FX/ledger-x" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  expect_eq "$(o_tip "$TREE_SK")" "$tip" "the record ref after the call that has its pass"
}

# O37 (E4 condition 15) the record of another commit is in the ledger only, made without a remote: a run with one would push it, so `refused`
# with nothing recorded or pushed. Without --remote the run goes on.
fx_O37() {
  local x
  o_setup
  x=$(mkct "$REPO" "$TREE_S1" 'another commit with this tree and base' "$B0") || fail "cannot make the commit"
  mkchecks 'a true\n' "$W/ca"
  gate run --commit "$x" --checks "$CHECKS"
  expect_status 0 pass
  mkchecks 'a true\n# b\n' "$W/cb"
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 1 refused
  expect_eq "$(ledger_files | grep -c 'json$')" 2 "the number of records in the ledger"
  expect_eq "$(o_tip "$TREE_S1")" "" "the record ref"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

# O38 (E4 condition 16) two runs at the same moment on two commits with the same tree and base: the one that ends later does not push its pass, its
# word stays, and CI still accepts the other commit. A fail is pushed.
fx_O38() {
  local x tip end dur d
  o_setup_k
  x=$(mkct "$REPO" "$TREE_SK" 'another commit with this tree and base' "$BK") && cr_git -C "$REPO" update-ref refs/heads/other "$x" || fail "cannot make the commit"
  mkchecks 'a true\n' "$W/ca"; d=$(digest "$CHECKS")
  for end in true false; do
    dur=$(cr_dur 6)
    rm -rf "$L" "$L2"
    cr_git -C "$REM" update-ref -d "refs/check-record/1/$TREE_SK"
    mkchecks "a sleep $dur\nb $end\n" "$W/cb"
    gate_bg a run --commit "$SK" --checks "$CHECKS" --remote "$REM"
    wait_until 20 alive "sleep $dur" || fail "the step did not start within 20 seconds"
    gate run --commit "$x" --checks "$W/ca" --ledger "$L2" --key "$KEY2" --remote "$REM"
    expect_status 0 pass
    alive "sleep $dur" || fail "the first run ended before the second one: this host is too slow for the fixture"
    tip=$(o_tip "$TREE_SK")
    gate_wait a
    if [ "$end" = true ]; then
      expect_status 0 pass
      expect_eq "$(o_tip "$TREE_SK")" "$tip" "the record ref"
      grep -q 'held back' "$ERR" || fail "the message does not say that the records are held back: $(cr_tail "$ERR")"
      o_ci "$x" "$BK" "$d"
      o_expect_ci accepted pass
    else
      expect_status 1 fail
      [ "$(o_tip "$TREE_SK")" != "$tip" ] || fail "the fail was not pushed"
    fi
  done
}

# o_branch: N, the merge commit of BK and SK, whose tree is SK's. o_ci_two N-WORD SK-WORD: CI's decision on N, and on SK alone.
o_branch() { N=$(mkct "$REPO" "$TREE_SK" 'a merge commit' "$BK" "$SK") && cr_git -C "$REPO" update-ref refs/heads/n "$N" || fail "cannot make the merge commit"; }
o_ci_two() {
  o_ci "$N" "$BK" "$d"; o_expect_ci "$1"
  o_ci "$SK" "$BK" "$d"; o_expect_ci "$2"
}

# O39 (E4 condition 15) the tested commit of an up-to-date branch is part of its merge commit N. A run on N finds the pass in the same ledger and
# writes nothing. From another ledger it writes a record, CI accepts N, and SK alone only with N beside it.
fx_O39() {
  local d tip before N
  o_setup_k
  o_branch
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  tip=$(o_tip "$TREE_SK"); before=$(ledger_files)
  gate run --commit "$N" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  expect_eq "$(ledger_files)" "$before" "the records of the ledger"
  expect_eq "$(o_tip "$TREE_SK")" "$tip" "the record ref"
  o_ci_two accepted accepted
  gate run --commit "$N" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  [ "$(o_tip "$TREE_SK")" != "$tip" ] || fail "the records of the other ledger were not pushed"
  o_ci_two accepted rejected
  o_ci "$SK" "$BK" "$d" none "$N"
  o_expect_ci accepted pass
}

# O40 (E4 condition 16) SK's pass reaches the ref while the run on N goes on. When neither knew an earlier record of the tree, N's records would be
# a late root: they are held back, and CI accepts both commits on SK's pass. With an earlier record they are pushed, and CI accepts N.
fx_O40() {
  local d tip dur N y part; dur=$(cr_dur 6)
  o_setup_k
  o_branch
  y=$(mkct "$REPO" "$TREE_SK" 'the same tree on another base' "$S1") || fail "cannot make the commit"
  mkchecks 'a true\n' "$W/cy"
  mkchecks "a if [ -n \"\$GATE_FROM\" ]; then sleep $dur; fi\n"; d=$(digest "$CHECKS")
  for part in none earlier; do
    rm -rf "$L" "$L2"
    if [ "$part" = earlier ]; then
      cr_git -C "$REM" update-ref -d "refs/check-record/1/$TREE_SK"
      gate run --commit "$y" --checks "$W/cy" --ledger "$FX/ledger-y" --remote "$REM"
      expect_status 0 pass
    fi
    gate_bg n run --commit "$N" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
    wait_until 20 alive "sleep $dur" || fail "the step did not start within 20 seconds"
    gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
    expect_status 0 pass
    alive "sleep $dur" || fail "the run on N ended before the one on SK: this host is too slow for the fixture"
    tip=$(o_tip "$TREE_SK")
    gate_wait n
    expect_status 0 pass
    if [ "$part" = none ]; then
      expect_eq "$(o_tip "$TREE_SK")" "$tip" "the record ref"
      o_ci_two accepted accepted
    else
      [ "$(o_tip "$TREE_SK")" != "$tip" ] || fail "the records of N were not pushed"
      o_ci_two accepted rejected
    fi
  done
}

# O41 (E4 condition 15) what stays `refused` beside SK's records: an amended SK, the merge commit of the amended one, and N in a repository that does
# not have SK. That one passes once SK is fetched.
fx_O41() {
  local d N a m c tip
  o_setup_k
  o_branch
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  tip=$(o_tip "$TREE_SK")
  a=$(mkct "$REPO" "$TREE_SK" 'the amended commit' "$BK") && m=$(mkct "$REPO" "$TREE_SK" 'its merge commit' "$BK" "$a") || fail "cannot make the commits"
  for c in "$a" "$m"; do
    gate run --commit "$c" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
    expect_status 1 refused
  done
  cr_git -C "$REPO" update-ref refs/heads/base "$BK" && cr_git init -q "$FX/cut" && cr_git -C "$FX/cut" fetch -q --depth 1 "file://$REPO" refs/heads/n:refs/heads/n refs/heads/base:refs/heads/base ||
    fail "cannot make the shallow clone"
  ! cr_git -C "$FX/cut" cat-file -e "$SK" 2>/dev/null || fail "the shallow clone has SK"
  gate run --repo "$FX/cut" --commit "$N" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 1 refused
  expect_eq "$(ledger_files "$L2")" "" "the records of the second ledger"
  expect_eq "$(o_tip "$TREE_SK")" "$tip" "the record ref"
  o_ci "$N" "$BK" "$d"
  cr_git -C "$FX/ci.git" rev-parse -q --verify "$SK^{commit}" >/dev/null || fail "the CI repository lacks SK"
  o_expect_ci accepted pass
  cr_git -C "$FX/cut" fetch -q --unshallow "file://$REPO" refs/heads/n || fail "cannot fetch SK"
  gate run --repo "$FX/cut" --commit "$N" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
}

# O42 (E4 condition 8) CI needs the commits that the records name: with N fetched at depth 1 it lacks SK and rejects, at depth 2 it accepts.
fx_O42() {
  local d N want
  o_setup_k
  o_branch
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  cr_git -C "$REPO" update-ref refs/heads/base "$BK"
  for want in rejected accepted; do
    rm -rf "$FX/ci.git"
    cr_git init -q --bare "$FX/ci.git" &&
      cr_git -C "$FX/ci.git" fetch -q --depth "$([ $want = accepted ] && echo 2 || echo 1)" "file://$REPO" refs/heads/n:refs/heads/n refs/heads/base:refs/heads/base &&
      cr_git -C "$FX/ci.git" fetch -q "$REM" "+refs/check-record/1/*:refs/check-record/1/*" || fail "cannot make the CI repository"
    o_decide "$N" "$BK" "$d" none
    o_expect_ci "$want"
  done
}

# O43 (E4 condition 16) the pending record of the run on SK is on the ref already, pushed by another run of its ledger, when somebody else pushes a pass
# of the merge commit N. CI counts SK's run as a fail until its end is there, so the end is pushed, and CI accepts N.
fx_O43() {
  local d dur N y p
  dur=$(cr_dur 8)
  o_setup_k
  o_branch
  y=$(mkct "$REPO" "$TREE_SK" 'the same tree on another base' "$S1") || fail "cannot make the commit"
  mkchecks "a sleep $dur\n" "$W/cs"; p=$BK/$(digest "$CHECKS")/none/$PA
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate_bg a run --commit "$SK" --checks "$W/cs" --remote "$REM"
  wait_until 20 alive "sleep $dur" || fail "the step did not start within 20 seconds"
  gate run --commit "$y" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  cr_git -C "$REM" cat-file -e "$(o_tip "$TREE_SK"):$p/0000.pending.json" || skip "a push of this implementation leaves out the pending record of another run"
  gate run --commit "$N" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  o_ci "$N" "$BK" "$d"
  o_expect_ci rejected
  alive "sleep $dur" || fail "the first run ended before the others: this host is too slow for the fixture"
  gate_wait a
  expect_status 0 pass
  cr_git -C "$REM" cat-file -e "$(o_tip "$TREE_SK"):$p/0001.pass.json" || fail "the end of the run was not pushed: $(cr_tail "$ERR")"
  o_ci "$N" "$BK" "$d"
  o_expect_ci accepted pass
}

# O44 (E4 condition 16) as O38 on a base that has no trust set: CI accepts nothing there, so there is nothing to protect and the pass is pushed.
fx_O44() {
  local tr=$FX/trust f b s x dur T
  dur=$(cr_dur 6)
  o_setup_k
  mkdir "$tr" && for f in allowed_signers sandbox_profiles envs; do cr_git -C "$REPO" show "$BK:.check-record/$f" > "$tr/$f" || fail "cannot copy the trust set"; done
  # shellcheck disable=SC2034
  FX_TRUST=$tr
  b=$(mkc "$REPO" "$BK" 'no trust set' .check-record/{allowed_signers,sandbox_profiles,envs}=-) && s=$(mkc "$REPO" "$b" 'a commit on it' 'x.txt=x\n') &&
    T=$(treeof "$s") && x=$(mkct "$REPO" "$T" 'another commit with this tree and base' "$b") || fail "cannot make the commits"
  mkchecks 'a true\n' "$W/ca"
  mkchecks "a sleep $dur\n" "$W/cs"
  gate_bg a run --commit "$s" --checks "$W/cs" --trust "$tr" --remote "$REM"
  wait_until 20 alive "sleep $dur" || fail "the step did not start within 20 seconds"
  gate run --commit "$x" --checks "$W/ca" --trust "$tr" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  alive "sleep $dur" || fail "the first run ended before the second one: this host is too slow for the fixture"
  gate_wait a
  expect_status 0 pass
  cr_git -C "$REM" cat-file -e "$(o_tip "$T"):$b/$(digest "$W/cs")/none/$PA/0001.pass.json" || fail "the pass was not pushed: $(cr_tail "$ERR")"
}

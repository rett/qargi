# Group O: record refs (spec 9.3), the tree chain (9.4) and CI acceptance (11.4), decided by the reference verifier in a scratch CI repository.
# An implementation may push pending records at any other time (9.3), so the fixtures count no commits: they ask that every new commit has one parent and
# descends from the previous tip, and that planted bytes are never replaced. A failed fetch can leave a key directory that holds only its lock (6.1).
# shellcheck shell=bash source=../lib.sh

o_setup() {
  mkfixrepo
  mkremote || fail "mkremote failed"
  PA=qargi-00000000000000a1; PB=qargi-00000000000000b2
}

o_setup_k() {
  o_setup
  mkbk || fail "mkbk failed"
  TREE_SK=$(treeof "$SK")
}
# They fail when the file or the field is missing, so that two missing records never compare equal.
o_field() { [ -f "$1" ] || fail "$1: missing"; rget "$1" "$2" || fail "$1: no field $2"; }
o_sha() { [ -f "$1" ] || fail "$1: missing"; rhash "$1"; }

o_tip() { cr_git -C "$REM" rev-parse -q --verify "refs/check-record/2/$1^{commit}" 2>/dev/null || :; }

o_files() {
  local t; t=$(o_tip "$1")
  [ -n "$t" ] || return 0
  cr_git -C "$REM" ls-tree -r --name-only "$t" | LC_ALL=C sort
}
# the end of the stderr of every gate call: a failed push shows only there
o_gate_said() {
  local f
  for f in "$FX"/err.* "$FX"/bg.*.err; do
    [ -s "$f" ] && printf '%s: %s ' "${f##*/}" "$(tail -n 4 "$f" | tr '\n' '|')"
  done
  return 0
}
# TREE PREFIX KEYDIR NAME...: exactly these files, byte-equal to KEYDIR
o_expect_mirror() {
  local tree=$1 prefix=$2 kd=$3 tip n p got want; shift 3
  tip=$(o_tip "$tree")
  [ -n "$tip" ] || fail "rem.git has no refs/check-record/2/$tree; the gate said: $(o_gate_said)"
  want=$(for n in "$@"; do printf '%s/%s\n' "$prefix" "$n"; done | LC_ALL=C sort)
  got=$(o_files "$tree" | while IFS= read -r p; do case $p in "$prefix"/*) printf '%s\n' "$p" ;; esac; done)
  [ "$got" = "$want" ] || fail "the mirror under $prefix holds [$(printf '%s' "$got" | tr '\n' ' ')], wanted [$(printf '%s' "$want" | tr '\n' ' ')]; the gate said: $(o_gate_said)"
  for n in "$@"; do
    cr_git -C "$REM" cat-file blob "$tip:$prefix/$n" > "$FX/o-blob" || fail "cannot read $prefix/$n from rem.git"
    cmp -s "$FX/o-blob" "$kd/$n" || fail "the mirror's $prefix/$n is not byte-equal to the ledger's $kd/$n"
  done
}

o_dump() {
  local tip meta path
  tip=$(o_tip "$1")
  [ -n "$tip" ] || fail "rem.git has no refs/check-record/2/$1"
  rm -rf "$2" && mkdir -p "$2" || fail "cannot make $2"
  while IFS=$'\t' read -r meta path; do
    mkdir -p "$2/$(dirname "$path")" && cr_git -C "$REM" cat-file blob "${meta##* }" > "$2/$path" || fail "cannot read $path from rem.git"
  done < <(cr_git -C "$REM" ls-tree -r "$tip")
}

o_has_record() {
  o_dump "$1" "$FX/o-mirror"
  find "$FX/o-mirror" -type f -name '*.json' -exec python3 -IB "$CR_DIR/record.py" hash {} \; | grep -qx "$2"
}

o_tree_prev_closed() {
  local why
  o_dump "$1" "$FX/o-mirror"
  why=$(python3 -IB -c '
import os, sys
sys.path.insert(0, sys.argv[2])
import record
recs = {}
for root, _, files in os.walk(sys.argv[1]):
    for f in files:
        if f.endswith(".json"):
            s, h = record.load(os.path.join(root, f))
            recs[h] = s["predicate"]["treePrev"]
bad = []
for sha, tp in sorted(recs.items()):
    if tp is not None and tp not in recs:
        bad.append("%s names %s" % (sha, tp))
print("; ".join(bad))
sys.exit(1 if bad else 0)
' "$FX/o-mirror" "$CR_DIR" 2>&1) || fail "a treePrev of the mirror names a record that is not in it: $why"
}
# The tip gets a child commit with the change; the ref is moved with a compare-and-swap, tried again when a push lands in between.
o_ref_edit() {
  local tree=$1 mode=$2 ref tip new t n meta path p keep; shift 2
  ref=refs/check-record/2/$tree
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
        put) [ "$path" != "$1" ] || meta="100644 blob $(cr_git -C "$REM" hash-object -w "$2")" ;;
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
# one commit without a parent; CONTENT goes through printf %b
o_ref_plant() {
  local blob t c
  blob=$(printf '%b' "$3" | cr_git -C "$REM" hash-object -w --stdin) &&
    rm -f "$FX/o-index" &&
    GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" read-tree --empty &&
    GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" update-index --add --cacheinfo "100644,$blob,$2" &&
    t=$(GIT_INDEX_FILE=$FX/o-index cr_git -C "$REM" write-tree) &&
    c=$(cr_git -C "$REM" commit-tree "$t" -m "check-record/2 $1") &&
    cr_git -C "$REM" update-ref "refs/check-record/2/$1" "$c" || fail "cannot plant refs/check-record/2/$1 in rem.git"
  printf '%s\n' "$c"
}
# while held, a push waits in the pre-receive hook (40 s at most) and a fetch does not: two runs can both fetch before either push lands
o_hold() {
  : > "$FX/o-hold" || fail "cannot make the hold file"
  printf '#!/bin/sh\nn=0\nwhile [ -e %s ] && [ "$n" -lt 400 ]; do sleep 0.1; n=$((n + 1)); done\nexit 0\n' "'$FX/o-hold'" > "$REM/hooks/pre-receive" &&
    chmod 755 "$REM/hooks/pre-receive" || fail "cannot install the hold hook"
}
o_release() { rm -f "$FX/o-hold"; }
# COMMIT TARGET DIGEST [ENV [COMMIT...]]: the CI repository holds these commits and the record refs with their whole history, nothing else.
# Sets CI_RC, CI_OUT (a file), CI_LINE, CI_WORD (accepted or rejected) and CI_VERDICT; exit 2 of the verifier fails the fixture.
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
  cr_ci_fetch "$ci" || fail "CI cannot fetch the record refs of rem.git"
  o_decide "$c" "$t" "$d" "$e"
}
# in the CI repository that the last o_ci made
o_decide() {
  local re
  CI_OUT=$FX/ci.out.$RANDOM$RANDOM
  cr_ci "$FX/ci.git" "$1" --target "$2" --digest "$3" --env "$4" >"$CI_OUT"
  CI_RC=$?
  [ "$CI_RC" != 2 ] || fail "the CI verifier could not decide (exit 2, a usage error): $(cr_tail "$CI_OUT")"
  CI_LINE=$(grep '^ci \(accepted\|rejected\) ' "$CI_OUT" | tail -n 1)
  re='^ci (accepted|rejected) verdict=([a-z]+) '
  [[ $CI_LINE =~ $re ]] || fail "the CI verifier printed no decision (exit $CI_RC): $(cr_tail "$CI_OUT")"
  CI_WORD=${BASH_REMATCH[1]}; CI_VERDICT=${BASH_REMATCH[2]}
}

o_expect_ci() {
  [ "$CI_WORD" = "$1" ] || fail "CI: $CI_WORD, wanted $1 ($CI_LINE; $(grep '^reject: ' "$CI_OUT" | head -n 3 | tr '\n' '|'))"
  case $1 in accepted) [ "$CI_RC" = 0 ] || fail "CI accepted with exit $CI_RC" ;; *) [ "$CI_RC" = 1 ] || fail "CI rejected with exit $CI_RC" ;; esac
  [ -z "${2:-}" ] || [ "$CI_VERDICT" = "$2" ] || fail "CI: the mirror verdict of the key is $CI_VERDICT, wanted $2 ($CI_LINE)"
}
# the checkout of S1 fails then
o_drop_blob() {
  local oid p
  oid=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "no blob s1.txt in S1"
  p=$REPO/.git/objects/${oid:0:2}/${oid:2}
  [ -f "$p" ] || fail "the blob $oid of S1 is not a loose object"
  rm -f "$p" || fail "cannot remove the blob $oid"
}

o_no_subject_ref() {
  local r; r=$(cr_git -C "$REPO" for-each-ref --format='%(refname)' refs/check-record/subject/)
  [ -z "$r" ] || fail "a subject ref is left in the real repository: $r"
}

o_other_refs() { cr_git -C "$1" for-each-ref --format='%(refname) %(objectname)' | grep -v '^refs/check-record/' || :; }

fx_O01() {
  local d k
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  o_expect_mirror "$TREE_S1" "$B0/$d/none/$PA" "$k" 0000.pending.json 0001.pass.json
  expect_eq "$(o_files "$TREE_S1" | wc -l | tr -d ' ')" 2 "the number of files in the mirror"
}

fx_O02() {
  local rem_before repo_before want
  o_setup
  rem_before=$(cr_git -C "$REM" for-each-ref --format='%(refname) %(objectname)')
  repo_before=$(o_other_refs "$REPO")
  mkchecks 'a true\n'
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  [ -n "$(o_tip "$TREE_S1")" ] || fail "rem.git has no refs/check-record/2/$TREE_S1"
  want=$(printf '%s\nrefs/check-record/2/%s %s\n' "$rem_before" "$TREE_S1" "$(o_tip "$TREE_S1")" | LC_ALL=C sort)
  expect_eq "$(cr_git -C "$REM" for-each-ref --format='%(refname) %(objectname)' | LC_ALL=C sort)" "$want" "the refs of rem.git"
  expect_eq "$(o_other_refs "$REPO")" "$repo_before" "the real repository's refs outside refs/check-record/"
}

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
  expect_eq "$(o_field "$ka/0000.pending.json" /treePrev)" "$(o_sha "$kb/0001.pass.json")" "A's /treePrev (B's latest record)"
}

# never a force: the ref holds other bytes at the path of 0001.pass.json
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

fx_O05() {
  local d k
  o_setup
  printf '#!/bin/sh\necho "the fixture rejects every push" >&2\nexit 1\n' > "$REM/hooks/pre-receive" && chmod 755 "$REM/hooks/pre-receive" || fail "cannot install the hook"
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  expect_eq "$STATUS" "check-record/2 pass tree=$TREE_S1 base=$B0 digest=$d env=none" "the status line"
  [ -s "$ERR" ] || fail "stderr does not report the failed push"
  expect_file "$k/0000.pending.json"; expect_file "$k/0001.pass.json"
  [ -z "$(o_tip "$TREE_S1")" ] || fail "rem.git holds a record ref although it rejects every push"
}

fx_O06() {
  local d k
  o_setup
  mkchecks 'a false\n'; d=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 1 fail
  o_expect_mirror "$TREE_S1" "$B0/$d/none/$PA" "$k" 0000.pending.json 0001.fail.json
}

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

fx_O08() {
  local d
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  o_ci "$S1" "$B0" "$d"
  o_expect_ci accepted pass
}

# another signer's fail outranks a pass; the step fails for B only, whose call sets FIX_PORT to 0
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

# the verdict is pass, but CI takes no pass under the profile none (item 5)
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

# the records' signer differs from the principal directory they lie in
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

# the key's own verdict is pass, and the fail under another digest decides (item 6)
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

# the killed run leaves only its pending record; B's push brings it to the ref, where it counts as a fail
fx_O13() {
  local ca cb da db kda
  o_setup
  mkchecks 'a sleep 30\n' "$W/ca"; ca=$CHECKS; da=$(digest "$ca")
  mkchecks 'a true\n' "$W/cb"; cb=$CHECKS; db=$(digest "$cb")
  kda=$(keydir "$TREE_S1" "$B0" "$da" none)
  gate_bg a run --commit "$S1" --checks "$ca" --remote "$REM"
  # HEAD last (spec 9.2): a ledger with a record and no HEAD, left by a kill before that, is invalid for every later run
  wait_until 30 grep -qs "/$da/none/0000.pending.json\$" "$L/check-record-2/HEAD" || fail "HEAD of the ledger does not name the pending record of digest A"
  kill -9 "$BG_PID" 2>/dev/null
  gate_wait a
  expect_eq "$(ledger_files | grep "/$da/" | tr '\n' ' ')" "$TREE_S1/$B0/$da/none/0000.pending.json " "digest A's records after the kill"
  gate run --commit "$S1" --checks "$cb" --remote "$REM"
  expect_status 0 pass
  o_expect_mirror "$TREE_S1" "$B0/$da/none/$PA" "$kda" 0000.pending.json
  o_ci "$S1" "$B0" "$db"
  o_expect_ci rejected pass
  o_ci "$S1" "$B0" "$da"
  o_expect_ci rejected fail
}

# the any-digest refusal is per env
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

# A's ledger holds nothing of the tree, so its record can name B's pass only after a fetch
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
  expect_eq "$(o_field "$ka/0000.pending.json" /treePrev)" "$(o_sha "$kb/0001.pass.json")" "A's /treePrev (B's pass, fetched)"
  o_ci "$SK" "$BK" "$da"
  o_expect_ci accepted pass
}

# a failed fetch: nothing is written but the lock of the key directory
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

# A's fail is deleted from the ref while B runs: B's pending record names it, so CI sees the gap (item 7)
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
  tp=$(o_field "$kb/0000.pending.json" /treePrev)
  expect_eq "$tp" "$(o_sha "$ka/0001.fail.json")" "B's /treePrev (A's fail, fetched at B's start)"
  o_ref_edit "$TREE_SK" drop "$p/0001.fail.json"
  gate_wait b
  expect_status 0 pass
  o_has_record "$TREE_SK" "$(o_sha "$kb/0001.pass.json")" || fail "B's pass was not pushed"
  ! o_has_record "$TREE_SK" "$tp" || fail "A's fail is still in the mirror"
  o_ci "$SK" "$BK" "$db"
  o_expect_ci rejected
}

# (a) without the fail the pending record is a dead run; (b) without both no pass exists
fx_O18() {
  local da p
  o_setup_k
  mkchecks 'a false\n'; da=$(digest "$CHECKS")
  p=$BK/$da/none/$PA
  gate run --commit "$SK" --checks "$CHECKS" --remote "$REM"
  expect_status 1 fail
  o_ref_edit "$TREE_SK" drop "$p/0001.fail.json"
  o_ci "$SK" "$BK" "$da"
  o_expect_ci rejected fail
  o_ref_edit "$TREE_SK" drop "$p/0000.pending.json"
  o_ci "$SK" "$BK" "$da"
  o_expect_ci rejected none
}

# a run without a fetch starts a second root: a late one, refused for good (item 8)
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
  expect_eq "$(o_field "$kb/0000.pending.json" /treePrev)" null "B's first /treePrev (no fetch)"
  gate run --commit "$sk2" --checks "$cb" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  o_expect_mirror "$TREE_SK" "$BK/$db/none/$PB" "$kb" 0000.pending.json 0001.pass.json
  o_ci "$SK" "$BK" "$db" none "$sk2"
  o_expect_ci rejected invalid
}

# An honest race on an empty ref: the second push holds a late root and stays refused. Intended, not a bug.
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
  expect_eq "$(o_field "$ka/0000.pending.json" /treePrev)" null "A's /treePrev"
  expect_eq "$(o_field "$kb/0000.pending.json" /treePrev)" null "B's /treePrev"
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

# SUBJECT CHECKS_A CHECKS_FOR_A2 CHECKS_FOR_B [FAILPORT]: A's pass is pushed, then A and B both fetch it and run together.
# Sets O_PASS_A (its sha256), O_KA2, O_KB (key directories), O_RC_A2, O_WORD_A2, O_RC_B and O_WORD_B.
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
  expect_eq "$(o_field "$O_KA2/0000.pending.json" /treePrev)" "$O_PASS_A" "A's second /treePrev (A's first pass)"
  expect_eq "$(o_field "$O_KB/0000.pending.json" /treePrev)" "$O_PASS_A" "B's /treePrev (A's first pass, fetched)"
}

# two passes that name the same treePrev are a fork that CI accepts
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

# a fork with a fail: (a) under the same key, (b) under another digest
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

fx_O23() {
  local ca cb ka kb
  o_setup_k
  mkchecks 'a true\n' "$W/ca"; ca=$CHECKS; ka=$(keydir "$TREE_SK" "$BK" "$(digest "$ca")" none)
  mkchecks 'a true\n# b\n' "$W/cb"; cb=$CHECKS; kb=$(keydir "$TREE_SK" "$BK" "$(digest "$cb")" none)
  gate run --commit "$SK" --checks "$ca"
  expect_status 0 pass
  gate run --commit "$SK" --checks "$cb"
  expect_status 0 pass
  expect_eq "$(o_field "$kb/0000.pending.json" /treePrev)" "$(o_sha "$ka/0001.pass.json")" "the second run's /treePrev"
}

# A's fail and then B's pass, which names it. Sets DB and O_FAIL (the mirror path of A's principal directory).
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
# PATH WHY: CI rejected for that file, and says WHY (a grep pattern)
o_astray() {
  o_expect_ci rejected pass
  grep -F "reject: item 9: the file '$1' of the record ref does not belong there: " "$CI_OUT" | grep -q -e "$2" ||
    fail "CI does not say that $1 does not belong at its place ($2): $(cr_tail "$CI_OUT")"
}

# the fail is moved to another env: still in the ref, so item 7 is met, and item 6 does not look there
fx_O24() {
  o_hidden
  o_ref_edit "$TREE_SK" move "$O_FAIL/" "${O_FAIL%/none/*}/zzz/$PA/"
  o_ci "$SK" "$BK" "$DB"
  o_astray "${O_FAIL%/none/*}/zzz/$PA/0001.fail.json" 'it says the env none, not zzz'
}

fx_O25() {
  o_hidden
  o_ref_edit "$TREE_SK" move "$O_FAIL/" "root/${O_FAIL#*/}/"
  o_ci "$SK" "$BK" "$DB"
  o_astray "root/${O_FAIL#*/}/0001.fail.json" "it says the base $BK, not root"
}

# B's pass comes first, so that no treePrev names A's fail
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

# a fail that no record names is (a) moved and cut short, (b) renamed to what a key directory ignores, (c) a symbolic link or a submodule entry
fx_O26() {
  local da db dir n
  o_unnamed
  da=$DA; db=$DB
  dir=$BK/$da/zzz/$PA
  o_ref_edit "$TREE_SK" move "$BK/$da/none/$PA/" "$dir/"
  o_ref_edit "$TREE_SK" drop "$dir/0000.pending.json"
  printf '{"payload":' > "$W/short"
  o_ref_edit "$TREE_SK" put "$dir/0001.fail.json" "$W/short"
  o_ci "$SK" "$BK" "$db"
  o_astray "$dir/0001.fail.json" 'the file is not one envelope'
  dir=$BK/$da/none/$PA
  o_ref_edit "$TREE_SK" move "$BK/$da/zzz/$PA/" "$dir/"
  o_ref_edit "$TREE_SK" move "$dir/0001.fail.json" "$dir/0001.fail.json.log"
  o_ci "$SK" "$BK" "$db"
  o_astray "$dir/0001.fail.json.log" 'it is not at a path '
  o_ref_edit "$TREE_SK" move "$dir/0001.fail.json.log" "$dir/0001.fail.json"
  for n in link gitlink; do
    o_ref_edit "$TREE_SK" "$n" "$dir/0001.fail.json"
    o_ci "$SK" "$BK" "$db"
    o_astray "$dir/0001.fail.json" 'it is not an ordinary file'
  done
}

# a replacement ref shows S1, which has a pass, in the place of X: CI judges X as stored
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

# even a graft that changes nothing is exit 2; an empty file is no graft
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
  cr_ci "$FX/ci.git" "$S1" --target "$B0" --digest "$d" --env none >"$FX/o-graft.out"
  expect_eq "$?" 2 "the exit of the ci mode with a graft file"
  python3 -I "$CR_VERIFY" key "$k" --repo "$FX/ci.git" >"$FX/o-graft.out" 2>&1 </dev/null
  expect_eq "$?" 2 "the exit of the key mode with a graft file"
}

# C1 adds a signer and C2 on it has that signer's pass: without --target or --require-objects CI could not tell. So no such option
# has a default (spec 11.4).
fx_O29() {
  local d opt i id
  local -a all with
  o_setup_k
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$SK" --checks "$CHECKS" --ledger "$L2" --key "$KEY2" --remote "$REM"
  expect_status 0 pass
  o_ci "$SK" "$B0" "$d" none "$BK"
  o_expect_ci rejected
  id=$(o_tip "$TREE_SK")
  all=(--target "$BK" --env none --record-ref "$id" --old-record-ref none --digest "$d" --require-objects)
  python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$SK" "${all[@]}" >"$FX/o-usage.out" 2>&1 </dev/null || fail "the call with every option is not accepted: $(cr_tail "$FX/o-usage.out")"
  for opt in --target --env --record-ref --old-record-ref --digest --require-objects; do
    with=()
    for ((i = 0; i < ${#all[@]}; i += 2)); do [ "${all[i]}" = "$opt" ] || with+=("${all[@]:i:2}"); done
    python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$SK" "${with[@]}" >"$FX/o-usage.out" 2>&1 </dev/null
    expect_eq "$?" 2 "the exit of the ci mode without $opt"
    ! grep -q '^ci \(accepted\|rejected\)' "$FX/o-usage.out" || fail "the ci mode without $opt printed a decision: $(cr_tail "$FX/o-usage.out")"
    grep -q -e "$opt.* is missing" "$FX/o-usage.out" || fail "the ci mode does not name the missing $opt: $(cr_tail "$FX/o-usage.out")"
  done
}

# the name that a signature had in version 1: no file but a record belongs into the ref
fx_O30() {
  o_unnamed
  o_ref_edit "$TREE_SK" drop "$O_FAIL/0000.pending.json"
  o_ref_edit "$TREE_SK" move "$O_FAIL/0001.fail.json" "$O_FAIL/0001.fail.json.sig"
  o_ci "$SK" "$BK" "$DB"
  o_astray "$O_FAIL/0001.fail.json.sig" 'it is not at a path '
}

# a cut history of the record ref is a usage error; a shallow subject or target is not
fx_O31() {
  local d ref
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  ref=refs/check-record/2/$TREE_S1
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
  # a new repository: in the first one the objects of the whole history are still there, and nothing is cut
  rm -rf "$FX/ci.git"
  cr_git init -q --bare --object-format="$(cr_git -C "$REPO" rev-parse --show-object-format)" "$FX/ci.git" &&
    cr_git -C "$FX/ci.git" fetch -q --depth 1 "file://$FX/whole.git" '+refs/ci/*:refs/ci/*' &&
    cr_git -C "$FX/ci.git" fetch -q --depth 1 "file://$REM" "+$ref:$ref" || fail "cannot fetch the record ref with --depth 1"
  [ "$(cr_git -C "$FX/ci.git" rev-list --count "$ref")" = 1 ] || fail "the record ref is not cut"
  cr_ci "$FX/ci.git" "$S1" --target "$B0" --digest "$d" --env none >"$FX/o-shallow.out"
  expect_eq "$?" 2 "the exit of the ci mode with a cut history of the record ref"
  ! grep -q '^ci \(accepted\|rejected\)' "$FX/o-shallow.out" || fail "a decision was printed: $(cr_tail "$FX/o-shallow.out")"
  grep -q 'the history of .* is cut at ' "$FX/o-shallow.out" || fail "the message does not say why: $(cr_tail "$FX/o-shallow.out")"
}

# TREE CODE: plant_forged of S1's pass for $CHECKS
o_forge() {
  local dig; dig=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  plant_forged "$1" "$(keydir "$TREE_S1" "$B0" "$dig" none)" "$B0/$dig/none/$PA" "$KEY" "$2"
}

# the record names the checks file and says that other steps ran: with --digest alone CI cannot tell
fx_O32() {
  local code d
  o_setup
  mkchecks 'a true\nb true\n'; d=$(digest "$CHECKS")
  for code in 'pass' 'r["steps"][1]["command"] = "echo b"' 'r["steps"][0]["name"] = "z"' 'r["checks"]["ignoredPaths"] = ["build/"]'; do
    rm -rf "$L"
    o_forge "$TREE_S1" "$code"
    o_ci "$S1" "$B0" "$d"
    o_expect_ci accepted pass
    cr_ci "$FX/ci.git" "$S1" --target "$B0" --checks "$CHECKS" --env none >"$FX/o-checks.out"
    RC=$?
    if [ "$code" = pass ]; then expect_eq "$RC" 0 "the exit of the ci mode with the checks file of true records"
    else
      expect_eq "$RC" 1 "the exit of the ci mode with --checks after $code"
      grep -q 'its steps, commands or ignored paths are not those of the checks file given' "$FX/o-checks.out" || fail "CI does not say what differs: $(cr_tail "$FX/o-checks.out")"
    fi
  done
}

# A merge with B's history as its first parent is a fast-forward for the remote, and would make B's late root the first one.
fx_O33() {
  local ca cb d ref old new m c
  o_setup_k
  mkchecks 'a false\n' "$W/ca"; ca=$CHECKS
  mkchecks 'a true\n' "$W/cb"; cb=$CHECKS; d=$(digest "$cb")
  ref=refs/check-record/2/$TREE_SK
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
  grep -q "^reject: item 10: the history of .* holds a commit with more than one parent: $m" "$CI_OUT" || fail "CI does not name the merge commit: $(cr_tail "$CI_OUT")"
}

# nothing could be gated on a commit that breaks its own trust set
fx_O34() {
  local c d bad
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  for bad in '.check-record/allowed_signers=not a signer\n' '.check-record/envs=-' '.check-record/envs=# none\n' '.check-record/allowed_signers=' \
    ".check-record/sandbox_profiles=none $SHA_NONE\n"; do
    rm -rf "$L"
    c=$(mkc "$REPO" "$B0" 'a broken trust set' "$bad") || fail "cannot build the commit"
    o_forge "$(treeof "$c")" "r['key']['tree'] = '$(treeof "$c")'; s['subject'][0]['digest']['gitCommit'] = '$c'"
    o_ci "$c" "$B0" "$d"
    o_expect_ci rejected pass
    grep -q "^reject: item 11: the commit has a .check-record entry and no valid trust set" "$CI_OUT" || fail "CI does not say why: $(cr_tail "$CI_OUT")"
  done
}

# a valid set of the base has to list the signer, the env and the profile too; a base with no valid set stops nothing (spec 6.1)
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

# the ref has a record of another commit, whatever its digest; a pass that the ledger has stays the answer (spec 9.6)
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

# the other commit's record is in the ledger only, and a push would take it along (spec 9.6)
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

# two runs at once on two commits with one tree and base: the later one keeps its pass, and pushes a fail (spec 9.7)
fx_O38() {
  local x tip end dur d
  o_setup_k
  x=$(mkct "$REPO" "$TREE_SK" 'another commit with this tree and base' "$BK") && cr_git -C "$REPO" update-ref refs/heads/other "$x" || fail "cannot make the commit"
  mkchecks 'a true\n' "$W/ca"; d=$(digest "$CHECKS")
  for end in true false; do
    dur=$(cr_dur 6)
    rm -rf "$L" "$L2"
    cr_git -C "$REM" update-ref -d "refs/check-record/2/$TREE_SK"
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

# N is the merge commit of BK and SK, whose tree is SK's. o_ci_two N-WORD SK-WORD.
o_branch() { N=$(mkct "$REPO" "$TREE_SK" 'a merge commit' "$BK" "$SK") && cr_git -C "$REPO" update-ref refs/heads/n "$N" || fail "cannot make the merge commit"; }
o_ci_two() {
  o_ci "$N" "$BK" "$d"; o_expect_ci "$1"
  o_ci "$SK" "$BK" "$d"; o_expect_ci "$2"
}

# the tested commit of an up-to-date branch is part of its merge commit: allowed (spec 9.6)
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

# without an earlier record of the tree N's records are a late root and stay back; with one they are pushed (spec 9.7)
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
      cr_git -C "$REM" update-ref -d "refs/check-record/2/$TREE_SK"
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

# still `refused`: an amended SK, its merge commit, and N in a repository that lacks SK (spec 9.6)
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

# CI needs the commits that the records name: at depth 1 it lacks SK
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
      cr_ci_fetch "$FX/ci.git" || fail "cannot make the CI repository"
    o_decide "$N" "$BK" "$d" none
    o_expect_ci "$want"
  done
}

# The pending record of SK's run was pushed by another run of its ledger: CI counts it as a fail until its end comes (spec 9.7).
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

# as O38 on a base without a trust set: CI accepts nothing there, so nothing has to be protected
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

# PATH [PATH]: a commit of version 1 on the remote with a file at each PATH, as the record ref of version 1 of TREE_S1
o_old_ref() {
  local p; local -a files=()
  printf x > "$W/old"
  for p in "$@"; do files+=("$p=$W/old"); done
  plant_ref "refs/check-record/1/$TREE_S1" "check-record/1 $TREE_S1" - "${files[@]}"
}
fx_O45() {
  local d p old tip part before
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  p=$SHA_NONE/none/$PA/0001.fail.json
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  tip=$(o_tip "$TREE_S1")
  o_old_ref "$S1/$p" "root/$p" "$B0/$SHA_NONE/abc123def456/$PA/0001.fail.json"
  o_ci "$S1" "$B0" "$d"
  o_expect_ci accepted pass
  before=$PLANTED
  for part in tip removed second-parent; do
    case $part in
      tip) o_old_ref "$B0/$p"; old=$PLANTED ;;
      removed) old=$(mkct "$REM" "$(treeof "$before" "$REM")" 'takes the record away' "$old") ;;
      second-parent) old=$(mkct "$REM" "$(treeof "$before" "$REM")" 'a merge' "$before" "$old") ;;
    esac
    cr_git -C "$REM" update-ref "refs/check-record/1/$TREE_S1" "$old" || fail "cannot set the ref of version 1"
    o_ci "$S1" "$B0" "$d"
    o_expect_ci rejected pass
    grep -q '^reject: item 12: .* has a record of version 1 for this tree, target and env' "$CI_OUT" || fail "$part: CI does not name the old record: $(cr_tail "$CI_OUT")"
    gate run --commit "$S1" --checks "$CHECKS" --ledger "$L2" --key "$KEY" --remote "$REM"
    [ "$RC $WORD" = '1 refused' ] || fail "$part: exit $RC, status word '${WORD:--}', wanted refused (stderr: $(cr_tail "$ERR"))"
    expect_eq "$(ledger_files "$L2")" "" "$part: the records of the second ledger"
    expect_eq "$(o_tip "$TREE_S1")" "$tip" "$part: the record ref"
    expect_eq "$(cr_ref_id 1 "$TREE_S1")" "$old" "$part: the ref of version 1"
  done
}

# a ref of version 1 that is no commit: run cannot complete its look, and CI rejects (spec 9.5 and 11.4, item 12)
fx_O46() {
  local d
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  cr_git -C "$REM" update-ref "refs/check-record/1/$TREE_S1" "$(printf x | cr_git -C "$REM" hash-object -w --stdin)" || fail "cannot make the ref"
  o_ci "$S1" "$B0" "$d"
  o_expect_ci rejected pass
  grep -q '^reject: item 12: ' "$CI_OUT" || fail "CI does not reject by item 12: $(cr_tail "$CI_OUT")"
  gate run --commit "$S1" --checks "$CHECKS" --ledger "$L2" --remote "$REM"
  expect_status 1 error
  expect_eq "$(ledger_files "$L2")" "" "the records of the second ledger"
}

# the ids that CI is given for the two refs (spec 11.4)
fx_O47() {
  local d id old
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  o_old_ref "$S1/$SHA_NONE/none/$PA/0001.pass.json"
  old=$(mkct "$REM" "$(treeof "$PLANTED" "$REM")" 'on top' "$PLANTED") && cr_git -C "$REM" update-ref "refs/check-record/1/$TREE_S1" "$old" || fail "cannot set the ref of version 1"
  o_ci "$S1" "$B0" "$d"
  o_expect_ci accepted pass
  id=$(o_tip "$TREE_S1")
  o_no_decision() {
    python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$S1" --target "$B0" --digest "$d" --env none --require-objects --record-ref "$2" --old-record-ref "$3" >"$FX/o-ids.out" 2>&1 </dev/null
    expect_eq "$?" 2 "the exit of the ci mode: $1"
    ! grep -q '^ci \(accepted\|rejected\)' "$FX/o-ids.out" || fail "$1: a decision was printed: $(cr_tail "$FX/o-ids.out")"
    grep -qF -e "$4" "$FX/o-ids.out" || fail "$1: the message does not say why: $(cr_tail "$FX/o-ids.out")"
  }
  o_no_decision 'the record ref is at another id' "$B0" "$old" "--record-ref says $B0, and refs/check-record/2/$TREE_S1 in the repository is at $id"
  o_no_decision 'none for a record ref that is there' none "$old" "--record-ref says none, and refs/check-record/2/$TREE_S1 is in the repository"
  o_no_decision 'the ref of version 1 is at another id' "$id" "$PLANTED" "--old-record-ref says $PLANTED, and refs/check-record/1/$TREE_S1 in the repository is at $old"
  o_no_decision 'none for a ref of version 1 that is there' "$id" none "--old-record-ref says none, and refs/check-record/1/$TREE_S1 is in the repository"
  cr_git -C "$FX/ci.git" update-ref -d "refs/check-record/1/$TREE_S1"
  o_no_decision 'the ref of version 1 was not fetched' "$id" "$old" "--old-record-ref says $old, and refs/check-record/1/$TREE_S1 in the repository is not there"
  rm -rf "$FX/cut.git"
  cr_git init -q --bare "$FX/cut.git" && cr_git -C "$FX/cut.git" fetch -q "file://$FX/ci.git" '+refs/*:refs/*' &&
    cr_git -C "$FX/cut.git" fetch -q --depth 1 "file://$REM" "+refs/check-record/1/$TREE_S1:refs/check-record/1/$TREE_S1" || fail "cannot make the cut repository"
  mv "$FX/ci.git" "$FX/whole.git" && mv "$FX/cut.git" "$FX/ci.git" || fail "cannot change the repositories"
  o_no_decision 'the history of version 1 is cut' "$id" "$old" "the history of $old is cut at $PLANTED"
}

# nobody can name an unreadable file, so after one in the first commit every later root is a late one (spec 9.4 and 11.4, item 8)
fx_O48() {
  local d k p
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --ledger "$FX/ledger-x"
  expect_status 0 pass
  k=$(keydir "$TREE_S1" "$B0" "$d" none "$FX/ledger-x")
  cp "$k/0000.pending.json" "$W/keyid" && rdamage keyid "$W/keyid"
  p=root/$d/none/$PB/0000.pending.json
  plant_ref "refs/check-record/2/$TREE_S1" "check-record/2 $TREE_S1" - "$p=$W/keyid"
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  expect_eq "$(o_field "$(keydir "$TREE_S1" "$B0" "$d" none)/0000.pending.json" /treePrev)" null "the /treePrev of the first record that can be read"
  cr_git -C "$REM" cat-file -e "$(o_tip "$TREE_S1"):$B0/$d/none/$PA/0001.pass.json" || fail "the pass was not pushed"
  o_ci "$S1" "$B0" "$d"
  o_expect_ci rejected invalid
  grep -qF "reject: item 9: the file '$p' of the record ref does not belong there: the file is not one envelope" "$CI_OUT" || fail "CI does not name the file: $(cr_tail "$CI_OUT")"
  o_ref_edit "$TREE_S1" drop "$p"
  o_ci "$S1" "$B0" "$d"
  o_expect_ci rejected invalid
  ! grep -q '^reject: item 9: ' "$CI_OUT" || fail "the file is still in the mirror: $(cr_tail "$CI_OUT")"
  grep -q 'item 8' "$CI_OUT" || fail "CI does not say that the root is a late one: $(cr_tail "$CI_OUT")"
}

fx_O49() {
  local d kind p k
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS"); p=$B0/$d/none/$PA/0001.pass.json
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  o_ci "$S1" "$B0" "$d"
  o_expect_ci accepted pass
  while IFS= read -r kind; do
    cp "$k/0001.pass.json" "$W/damaged" && rdamage "$kind" "$W/damaged"
    o_ref_edit "$TREE_S1" put "$p" "$W/damaged"
    cr_ci_fetch "$FX/ci.git" || fail "CI cannot fetch the record refs"
    o_decide "$S1" "$B0" "$d" none
    o_expect_ci rejected invalid
    # the signature of no-pae has the right form, so the file is readable and lies where it belongs
    [ "$kind" = no-pae ] || grep -qF "reject: item 9: the file '$p' " "$CI_OUT" || fail "$kind: CI does not reject by item 9: $(cr_tail "$CI_OUT")"
  done < <(python3 -IB "$CR_DIR/record.py" damages)
}

# GIT-DIR MODE NAME OID: the tree with this one entry, whatever its mode is
o_odd_tree() { printf '%s %s %s\t%s\n' "$2" "$(cr_git -C "$1" cat-file -t "$4")" "$4" "$3" | cr_git -C "$1" mktree; }

# git reads on below a directory 40755, so no such entry of a ref is passed over (spec 9.5 and 11.4, items 8 and 12)
fx_O50() {
  local d n t mode tip root
  local -a names
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  tip=$(o_tip "$TREE_S1")
  names=("$B0" "$SHA_NONE" none "$PA")
  for mode in 40755 40700; do
    t=$(o_odd_tree "$REM" 100644 0001.fail.json "$(printf x | cr_git -C "$REM" hash-object -w --stdin)") &&
      for n in 3 2 1 0; do t=$(o_odd_tree "$REM" "$mode" "${names[n]}" "$t") || break; done &&
      cr_git -C "$REM" update-ref "refs/check-record/1/$TREE_S1" "$(mkct "$REM" "$t" 'another mode')" || fail "cannot make the ref of version 1"
    cr_git -C "$REM" cat-file tree "$t" | grep -qa "^$mode " || fail "the setup has not the mode $mode"
    o_ci "$S1" "$B0" "$d"
    o_expect_ci rejected pass
    grep -q "^reject: item 12: .* with the mode $mode" "$CI_OUT" || fail "$mode: CI does not reject by item 12: $(cr_tail "$CI_OUT")"
    gate run --commit "$S1" --checks "$CHECKS" --ledger "$L2" --remote "$REM"
    case "$RC $WORD" in '1 refused'|'1 error') ;; *) fail "$mode: exit $RC, status word '${WORD:--}', wanted refused or error (stderr: $(cr_tail "$ERR"))" ;; esac
    expect_eq "$(ledger_files "$L2")" "" "$mode: the records of the second ledger"
  done
  cr_git -C "$REM" update-ref -d "refs/check-record/1/$TREE_S1"
  root=$(mkct "$REM" "$(o_odd_tree "$REM" 40755 "$B0" "$(cr_git -C "$REM" rev-parse "$tip:$B0")")" 'another mode') &&
    cr_git -C "$REM" update-ref "refs/check-record/2/$TREE_S1" "$(mkct "$REM" "$(treeof "$tip" "$REM")" 'on top' "$root")" || fail "cannot set the record ref"
  o_ci "$S1" "$B0" "$d"
  o_expect_ci rejected invalid
  grep -q '^reject: item 8: .* with the mode 40755' "$CI_OUT" || fail "CI does not reject by item 8: $(cr_tail "$CI_OUT")"
}

# the target has to be the first parent, not any parent, and is given by its id: a tag wins over the branch of its name (spec 11.4)
fx_O51() {
  local d x c opt
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  x=$(mkc "$REPO" "$B0" 'not on the branch' 'x.txt=never gated\n') && c=$(mkct "$REPO" "$(treeof "$x")" 'a merge' "$x" "$S1") &&
    cr_git -C "$REPO" update-ref refs/heads/c "$c" || fail "cannot make the commits"
  gate run --commit "$c" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  o_ci "$c" "$x" "$d" none "$S1"
  o_expect_ci accepted pass
  o_decide "$c" "$S1" "$d" none
  o_expect_ci rejected pass
  grep -q '^reject: item 2: ' "$CI_OUT" || fail "CI does not reject by item 2: $(cr_tail "$CI_OUT")"
  cr_git -C "$FX/ci.git" update-ref refs/heads/main "$S1" && cr_git -C "$FX/ci.git" update-ref refs/tags/main "$x" || fail "cannot make the names"
  cr_ci "$FX/ci.git" "$c" --target main --digest "$d" --env none >"$FX/o-name.out"
  expect_eq "$?" 2 "the exit of the ci mode with a name for --target"
  grep -q -e '--target takes the full object id' "$FX/o-name.out" || fail "the message does not say why: $(cr_tail "$FX/o-name.out")"
  cr_git -C "$FX/ci.git" update-ref refs/heads/c "$c" || fail "cannot make the name"
  cr_ci "$FX/ci.git" refs/heads/c --target "$x" --digest "$d" --env none >"$FX/o-name.out"
  expect_eq "$?" 2 "the exit of the ci mode with a name for --commit"
  grep -q -e '--commit takes the full object id' "$FX/o-name.out" || fail "the message does not say why: $(cr_tail "$FX/o-name.out")"
}

# a record file with the all-zero id beside the only root of the first commit: what it held cannot be known (spec 11.4, item 8). A server does not
# take it, so it is made in the CI repository.
fx_O52() {
  local d p k t ref f new
  o_setup
  mkchecks 'a true\n'; d=$(digest "$CHECKS"); p=$B0/$d/none/$PA; ref=refs/check-record/2/$TREE_S1
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 0 pass
  o_ci "$S1" "$B0" "$d"
  o_expect_ci accepted pass
  k=$(cr_git -C "$FX/ci.git" rev-parse "$ref:$p") || fail "no directory $p in the record ref"
  for f in with without; do
    t=$({ cr_git -C "$FX/ci.git" ls-tree "$k"; [ "$f" = without ] || printf '100644 blob %040d\t0007.fail.json\n' 0; } | cr_git -C "$FX/ci.git" mktree --missing) &&
      t=$(o_odd_tree "$FX/ci.git" 40000 "$PA" "$t") && t=$(o_odd_tree "$FX/ci.git" 40000 none "$t") &&
      t=$(o_odd_tree "$FX/ci.git" 40000 "$d" "$t") && t=$(o_odd_tree "$FX/ci.git" 40000 "$B0" "$t") &&
      new=$(mkct "$FX/ci.git" "$t" "$f") && new=$(mkct "$FX/ci.git" "$(treeof "$ref" "$FX/ci.git")" 'on top' "$new") &&
      cr_git -C "$FX/ci.git" update-ref "$ref" "$new" || fail "cannot make the record ref"
    python3 -I "$CR_VERIFY" ci --repo "$FX/ci.git" --commit "$S1" --target "$B0" --digest "$d" --env none --require-objects --record-ref "$new" --old-record-ref none \
      >"$FX/o-zero.out" 2>&1 </dev/null
    case "$? $f" in
      '0 without') ;;
      '1 with') grep -q '^reject: item 8: the record ref has no first root' "$FX/o-zero.out" || fail "CI does not reject by item 8: $(cr_tail "$FX/o-zero.out")" ;;
      *) fail "the decision $f the file is wrong: $(cr_tail "$FX/o-zero.out")" ;;
    esac
  done
}

# a fail whose push did not happen is pushed by the next run of its key, which writes no record (spec 6.1, step 15; 9.3)
fx_O53() {
  local d k
  o_setup
  printf '#!/bin/sh\nexit 1\n' > "$REM/hooks/pre-receive" && chmod 755 "$REM/hooks/pre-receive" || fail "cannot install the hook"
  mkchecks 'a false\n'; d=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$d" none)
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 1 fail
  [ -z "$(o_tip "$TREE_S1")" ] || fail "rem.git holds a record ref although it rejects every push"
  rm "$REM/hooks/pre-receive"
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS" --remote "$REM"
  expect_status 1 fail
  expect_ledger_unchanged
  o_expect_mirror "$TREE_S1" "$B0/$d/none/$PA" "$k" 0000.pending.json 0001.fail.json
}

# nothing is pushed, and stderr says so, while a record of the tree is out of sight or cannot be read (spec 9.3). The key that is run has its fail,
# so no record is written and no other rule stops the run.
fx_O54() {
  local d d2 k k2 p2 s2 at what tdir
  local fails=$W/checks-fail passes=$W/checks-pass
  o_setup
  mkchecks 'a false\n' "$fails"; mkchecks 'a true\n' "$passes"
  d=$(digest "$fails"); d2=$(digest "$passes")
  p2=$(mkc "$REPO" "$B0" 'another base' 'other.txt=other\n') && s2=$(mkct "$REPO" "$TREE_S1" 'on another base' "$p2") || fail "cannot make the commits"
  k=$(keydir "$TREE_S1" "$B0" "$d" none); k2=$(keydir "$TREE_S1" "$p2" "$d2" none); tdir=$L/check-record-2/$TREE_S1
  gate run --commit "$S1" --checks "$fails"
  expect_status 1 fail
  gate run --commit "$s2" --checks "$passes"
  expect_status 0 pass
  for what in base digest env list form mode pipe directory; do
    case $what in
      base) at=$tdir/$p2 ;;
      digest) at=$tdir/$p2/$d2 ;;
      env|list) at=$k2 ;;
      *) at=$k2/0001.pass.json ;;
    esac
    case $what in
      list|mode) chmod 000 "$at" ;;
      form) cp -p "$at" "$FX/aside" && rdamage envelope-space "$at" ;;
      pipe) mv "$at" "$FX/aside" && mkfifo "$at" ;;
      directory) mv "$at" "$FX/aside" && mkdir "$at" ;;
      *) mv "$at" "$FX/aside" && ln -s "$FX/aside" "$at" ;;
    esac || fail "cannot make the case $what"
    gate run --commit "$S1" --checks "$fails" --remote "$REM"
    [ "$RC $WORD" = '1 fail' ] || fail "$what: exit $RC, status word '${WORD:--}', wanted 1 fail (stderr: $(cr_tail "$ERR"))"
    [ -z "$(o_tip "$TREE_S1")" ] || fail "$what: records were pushed without what lies at ${at#"$tdir"/}"
    [ -s "$ERR" ] || fail "$what: stderr does not say that nothing was pushed"
    case $what in
      list) chmod 755 "$at" ;;
      mode) chmod 644 "$at" ;;
      directory) rmdir "$at" && mv "$FX/aside" "$at" ;;
      *) rm "$at" && mv "$FX/aside" "$at" ;;
    esac || fail "cannot undo the case $what"
  done
  gate run --commit "$S1" --checks "$fails" --remote "$REM"
  expect_status 1 fail
  o_expect_mirror "$TREE_S1" "$B0/$d/none/$PA" "$k" 0000.pending.json 0001.fail.json
  o_expect_mirror "$TREE_S1" "$p2/$d2/none/$PA" "$k2" 0000.pending.json 0001.pass.json
}

# a record of the key that the run read is gone at the push (spec 9.3). The step takes it away, so the run has no sandbox. A push before the step is allowed.
fx_O55() {
  local oid p k
  fx_unsandboxed
  nohook
  o_setup
  oid=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "no blob s1.txt in S1"
  p=$REPO/.git/objects/${oid:0:2}/${oid:2}
  cp -p "$p" "$FX/o-saved" || fail "cannot keep the blob"
  o_drop_blob
  mkchecks "a rm '$L'/check-record-2/*/*/*/none/0001.aborted.json\n"
  k=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none)
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  expect_status 1 error
  expect_file "$k/0001.aborted.json"
  cp -p "$FX/o-saved" "$p" || fail "cannot restore the blob"
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none --remote "$REM"
  [ "$RC" -le 1 ] || fail "exit $RC (stderr: $(cr_tail "$ERR"))"
  expect_file "$k/0002.pending.json"
  expect_no_file "$k/0001.aborted.json"
  ! o_files "$TREE_S1" | grep -q '/0003\.' || fail "the end of the run was pushed although the record 0001 is gone"
  [ -s "$ERR" ] || fail "stderr does not say that nothing was pushed"
}

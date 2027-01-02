# shellcheck shell=bash source=../lib.sh
# Group N of check-record/2: the ledger chain and the append lock (spec 9.2, 9.4, 11.5). Sourcing runs nothing.

# n_running PID: the process exists and is not a zombie.
n_running() { local s; s=$(cat "/proc/$1/stat" 2>/dev/null) || return 1; s=${s##*) }; [ "${s%% *}" != Z ]; }
# n_rel FILE: the record's path relative to L/check-record-2/, as HEAD names it.
n_rel() { printf '%s' "${1#"$L"/check-record-2/}"; }
# n_k01: K01 on a fresh ledger; sets CHECKS and K1.
n_k01() {
  mkfixrepo
  mkchecks 'a true\n'
  K1=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_file "$K1/0001.pass.json"
}
# n_s2: a commit with tree(S1) on another parent; sets P2, S2 and K2.
n_s2() {
  P2=$(mkc "$REPO" "$B0" 'another base' 'other.txt=other\n') || fail "cannot make P2"
  S2=$(mkct "$REPO" "$TREE_S1" 'subject on another base' "$P2") || fail "cannot make S2"
  K2=$(keydir "$TREE_S1" "$P2" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
}

n_n02() {
  n_k01
  n_s2
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 0 pass
  expect_file "$K2/0001.pass.json"
}
# n_n04: run with blob s1.txt removed (kept in $FX/blob.saved); sets CHECKS, K1 and BLOB_PATH.
n_n04() {
  local blob
  mkfixrepo
  mkchecks 'a true\n'
  K1=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  blob=$(cr_git -C "$REPO" rev-parse "$S1:s1.txt") || fail "cannot read the blob of s1.txt"
  BLOB_PATH=$REPO/.git/objects/${blob:0:2}/${blob:2}
  expect_file "$BLOB_PATH" "the loose object of s1.txt"
  cp -p "$BLOB_PATH" "$FX/blob.saved" && rm -f "$BLOB_PATH" || fail "cannot remove the loose object of s1.txt"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 error
}
# n_records_are DIR NAME...: the record files of DIR are exactly NAMES.
n_records_are() {
  local d=$1 want have; shift
  want=$(printf '%s\n' "$@" | LC_ALL=C sort)
  have=$( [ -d "$d" ] && find "$d" -maxdepth 1 -type f ! -name lock ! -name '*.log' ! -name '.*' -printf '%f\n' | LC_ALL=C sort)
  [ "$have" = "$want" ] || fail "$(n_rel "$d") holds [$(printf '%s' "$have" | tr '\n' ' ')], wanted [$(printf '%s' "$want" | tr '\n' ' ')]"
}
# n_chain LEDGER COUNT [tree]: COUNT records chained by ledgerPrev (and treePrev), HEAD at the last.
n_chain() {
  local out
  out=$(python3 -IB - "$CR_DIR" "$@" 2>&1 <<'PY'
import os, sys
sys.path.insert(0, sys.argv.pop(1))
import record
led, count = sys.argv[1], int(sys.argv[2])
tree = len(sys.argv) > 3 and sys.argv[3] == 'tree'
root = os.path.join(led, 'check-record-2')
recs = []
for d, _, fs in os.walk(root):
    for f in fs:
        if record.NAME_RE.match(f):
            p = os.path.join(d, f)
            s, h = record.load(p)
            recs.append((s['predicate']['ledgerSeq'], s['predicate'], h, os.path.relpath(p, root)))
recs.sort(key=lambda x: x[0])
bad = []
seqs = [x[0] for x in recs]
if seqs != list(range(count)):
    bad.append('ledgerSeq values %s, wanted 0 to %d' % (seqs, count - 1))
else:
    for i, (_, r, _, p) in enumerate(recs):
        want = None if i == 0 else recs[i - 1][2]
        if r['ledgerPrev'] != want:
            bad.append('%s: ledgerPrev %s, wanted %s' % (p, r['ledgerPrev'], want))
        if tree and r['treePrev'] != want:
            bad.append('%s: treePrev %s, wanted %s' % (p, r['treePrev'], want))
    prevs = [x[1]['ledgerPrev'] for x in recs]
    if len(set(prevs)) != len(prevs):
        bad.append('two records share a ledgerPrev')
    try:
        head = open(os.path.join(root, 'HEAD')).read()
    except OSError as e:
        head = 'unreadable: %s' % e
    want = '%d %s %s\n' % (count - 1, recs[-1][2], recs[-1][3])
    if head != want:
        bad.append('HEAD is %r, wanted %r' % (head, want))
print('; '.join(bad))
sys.exit(1 if bad else 0)
PY
  ) || fail "the ledger chain of $(basename "$1") does not hold: $out"
}
# n_hooks LEDGER: the post-fixture hooks on a ledger the library does not know.
n_hooks() {
  [ -z "${CR_NO_HOOKS:-}" ] && [ -f "$CR_VERIFY" ] || return 0
  cr_hook_keys "$1"
  cr_hook_audit "$1"
}

fx_N01() {
  local p f
  n_k01
  p=$K1/0000.pending.json; f=$K1/0001.pass.json
  expect_eq "$(rget "$p" /ledgerSeq)" 0 "/ledgerSeq of 0000.pending.json"
  expect_eq "$(rget "$p" /ledgerPrev)" null "/ledgerPrev of 0000.pending.json"
  expect_eq "$(rget "$p" /treePrev)" null "/treePrev of 0000.pending.json"
  expect_eq "$(rget "$f" /ledgerSeq)" 1 "/ledgerSeq of 0001.pass.json"
  expect_eq "$(rget "$f" /ledgerPrev)" "$(rhash "$p")" "/ledgerPrev of 0001.pass.json"
  expect_eq "$(rget "$f" /treePrev)" "$(rhash "$p")" "/treePrev of 0001.pass.json"
  expect_eq "$(rget "$f" /runId)" "$(rget "$p" /runId)" "/runId of 0001.pass.json"
  n_chain "$L" 2 tree
}

fx_N02() {
  local s1pass p
  n_n02
  s1pass=$(rhash "$K1/0001.pass.json")
  p=$K2/0000.pending.json
  expect_eq "$(rget "$p" /ledgerSeq)" 2 "/ledgerSeq of S2's 0000.pending.json"
  expect_eq "$(rget "$p" /ledgerPrev)" "$s1pass" "/ledgerPrev of S2's 0000.pending.json"
  expect_eq "$(rget "$p" /treePrev)" "$s1pass" "/treePrev of S2's 0000.pending.json"
  n_chain "$L" 4 tree
}

fx_N03() {
  local i
  mkfixrepo
  mkchecks 'a sleep 2\n'
  n_s2
  for i in 1 2 3 4 5; do
    L=$FX/n03.$i
    gate_bg s1 run --commit "$S1" --checks "$CHECKS"
    gate_bg s2 run --commit "$S2" --checks "$CHECKS"
    gate_wait s1
    expect_status 0 pass
    gate_wait s2
    expect_status 0 pass
    n_chain "$L" 4 tree
    [ "$i" = 5 ] || n_hooks "$L"
  done
}

# an infrastructure error after the pending record: an aborted record (spec 6.9)
fx_N04() {
  local a
  n_n04
  n_records_are "$K1" 0000.pending.json 0001.aborted.json
  a=$K1/0001.aborted.json
  expect_eq "$(rget "$a" /result)" aborted "/result"
  expect_eq "$(rget "$a" /reason)" infrastructure "/reason"
  expect_eq "$(rget "$a" /prev)" "$(rhash "$K1/0000.pending.json")" "/prev"
  expect_eq "$(rget "$a" /failedStep)" null "/failedStep"
  rget "$a" /steps | python3 -I -c 'import json, sys; sys.exit(0 if all(s["result"] == "not-run" for s in json.load(sys.stdin)) else 1)' \
    || fail "a step of the aborted record is not not-run: $(rget "$a" /steps)"
  n_chain "$L" 2
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 none
}

fx_N05() {
  local p
  n_n04
  cp -p "$FX/blob.saved" "$BLOB_PATH" || fail "cannot restore the object"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  n_records_are "$K1" 0000.pending.json 0001.aborted.json \
    0002.pending.json 0003.pass.json
  p=$K1/0002.pending.json
  expect_eq "$(rget "$p" /prev)" "$(rhash "$K1/0001.aborted.json")" "/prev of 0002.pending.json"
  expect_eq "$(rget "$p" /ledgerSeq)" 2 "/ledgerSeq of 0002.pending.json"
  n_chain "$L" 4
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

fx_N06() {
  n_n02
  rm -f "$K1/0001.pass.json"
  cr_verify audit "$L"
  [ "$CR_VRC" = 1 ] && printf '%s\n' "$CR_VOUT" | grep -q '^audit broken' \
    || fail "the audit does not report a broken ledger (exit $CR_VRC): $(cr_vtail)"
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
}

# HEAD as a crash leaves it between the rename of the pass and the update of HEAD (the one repair of spec 9.2)
fx_N07() {
  local p
  n_k01
  p=$K1/0000.pending.json
  printf '0 %s %s\n' "$(rhash "$p")" "$(n_rel "$p")" > "$L/check-record-2/HEAD"
  n_s2
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 0 pass
  expect_eq "$(rget "$K2/0000.pending.json" /ledgerSeq)" 2 "/ledgerSeq of S2's 0000.pending.json"
  expect_eq "$(cat "$L/check-record-2/HEAD")" "3 $(rhash "$K2/0001.pass.json") $(n_rel "$K2/0001.pass.json")" "HEAD"
  n_chain "$L" 4
}

fx_N08() {
  n_k01
  printf '1 %s %s\n' "$(sha256_str tampered)" "$(n_rel "$K1/0001.pass.json")" > "$L/check-record-2/HEAD"
  n_s2
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 1 invalid
  [ -z "$(find "$L/check-record-2/$TREE_S1/$P2" -type f -name '*.json' -print -quit 2>/dev/null)" ] \
    || fail "a record was written for S2: $(find "$L/check-record-2/$TREE_S1/$P2" -type f -name '*.json' | tr '\n' ' ')"
}

# the harness marks the release before it unlocks: a pending record seen without the mark was written under the lock
fx_N09() {
  mkfixrepo
  mkchecks 'a true\n'
  K1=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  mkdir -p "$L/check-record-2"
  python3 -I -c '
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)
fcntl.flock(fd, fcntl.LOCK_EX)
open(sys.argv[2], "w").close()
time.sleep(3)
open(sys.argv[3], "w").close()
fcntl.flock(fd, fcntl.LOCK_UN)
' "$L/check-record-2/append.lock" "$FX/held" "$FX/released" &
  wait_for "$FX/held" 10 || fail "the harness could not take the append lock"
  gate_bg A run --commit "$S1" --checks "$CHECKS"
  while n_running "$BG_PID"; do
    if [ -e "$K1/0000.pending.json" ] && [ ! -e "$FX/released" ]; then
      fail "the pending record was written while the harness held the append lock"
    fi
    sleep 0.05
  done
  gate_wait A
  expect_status 0 pass
  expect_file "$FX/released" "the release of the append lock (the run ended before it)"
  expect_file "$K1/0001.pass.json"
}

# LABEL WORD [OPTION...]: a run of S2, a key without a verdict
n_appends_nothing() {
  local label=$1 word=$2; shift 2
  gate run --commit "$S2" --checks "$CHECKS" "$@"
  [ "$RC $WORD" = "1 $word" ] || fail "$label: exit $RC, status word '${WORD:--}', wanted 1 $word (stderr: $(cr_tail "$ERR"))"
  [ "$(cat "$L/check-record-2/HEAD")" = "$N_HEAD" ] || fail "$label: HEAD moved"
  [ -z "$(find "$K2/" -name '*.json' -print -quit 2>/dev/null)" ] || fail "$label: a record was written"
}
n_link() { ln -s "$1" "$2" || fail "cannot make the link ${2##*/}"; }

# beside a record of another tree that cannot be read (spec 9.2)
fx_N10() {
  local bad how
  n_k01
  n_s2
  N_HEAD=$(cat "$L/check-record-2/HEAD")
  bad=$L/check-record-2/$TREE_B0/root/$(digest "$CHECKS")/none/0000.pending.json
  mkdir -p "$(dirname "$bad")" || fail "cannot make the other key directory"
  for how in 'another form' empty 'no permission' 'a link' 'a pipe' 'a directory'; do
    case $how in
      'another form') cp "$K1/0000.pending.json" "$bad" && rdamage envelope-space "$bad" ;;
      empty) : > "$bad" ;;
      'no permission') cp "$K1/0000.pending.json" "$bad" && chmod 000 "$bad" ;;
      'a link') ln -s "$FX/nothing" "$bad" ;;
      'a pipe') mkfifo "$bad" ;;
      *) mkdir "$bad" ;;
    esac || fail "cannot make $how"
    n_appends_nothing "$how" invalid
    gate run --commit "$S1" --checks "$CHECKS"
    expect_status 0 pass
    [ -e "$bad" ] || [ -L "$bad" ] || fail "$how: the record that cannot be read was removed"
    rm -f "$bad" 2>/dev/null || rmdir "$bad" || fail "cannot undo $how"
  done
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 0 pass
  n_chain "$L" 4 tree
}

# beside a directory of another tree that cannot be listed, or a link to nothing (spec 9.2)
fx_N11() {
  local top other d at
  n_k01
  n_s2
  N_HEAD=$(cat "$L/check-record-2/HEAD")
  top=$L/check-record-2; d=$(digest "$CHECKS"); other=$top/$TREE_B0
  mkdir -p "$other/root/$d/none" || fail "cannot make the other key directory"
  for at in "$other" "$other/root" "$other/root/$d" "$other/root/$d/none"; do
    chmod 000 "$at"
    n_appends_nothing "no permission on $(n_rel "$at")" error
    chmod 755 "$at"
  done
  rmdir "$other/root/$d/none"
  for at in "$other/root/$d/none" "$other/root/$d/.env" "$other/root/notes" "$other/notes" "$top/notes"; do
    n_link "$FX/nothing" "$at"
    n_appends_nothing "a link to nothing at $(n_rel "$at")" error
    rm "$at"
  done
  mkdir "$other/root/$d/none"
  for at in "$top" "$other" "$other/root" "$other/root/$d/none"; do n_link "$FX/nothing" "$at/.x"; done
  n_link "$FX/nothing" "$other/root/$d/none/x"
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 0 pass
  n_chain "$L" 4 tree
}

# a directory of the same tree is a link, or cannot be listed (spec 9.4)
fx_N12() {
  local at tdir s
  n_k01
  n_s2
  mkremote || fail "mkremote failed"
  s=$(mkc "$REPO" "$B0" 'another tree' 'another.txt=another\n') || fail "cannot make the commit"
  gate run --commit "$s" --checks "$CHECKS"   # HEAD names a record that no link hides
  expect_status 0 pass
  N_HEAD=$(cat "$L/check-record-2/HEAD")
  tdir=$L/check-record-2/$TREE_S1
  for at in "$tdir" "$tdir/$B0" "$(dirname "$K1")" "$K1"; do
    mv "$at" "$FX/aside" || fail "cannot move $(n_rel "$at")"
    n_link "$FX/aside" "$at"
    n_appends_nothing "a link at $(n_rel "$at")" error
    n_appends_nothing "a link at $(n_rel "$at"), with a remote" error --remote "$REM"
    gate run --commit "$S1" --checks "$CHECKS"
    expect_status 0 pass
    rm "$at" && mv "$FX/aside" "$at" || fail "cannot bring the directory back"
  done
  chmod 000 "$tdir/$B0"
  n_appends_nothing "no permission on $(n_rel "$tdir/$B0")" error
  chmod 755 "$tdir/$B0"
  [ -z "$(cr_git -C "$REM" for-each-ref refs/check-record/)" ] || fail "records were pushed"
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 0 pass
  n_chain "$L" 6
}

# the same look before the interrupted fail of a dead run (spec 6.1, step 7; 9.4)
fx_N13() {
  local other
  mkfixrepo
  mkchecks 'a true\n'
  n_s2
  K1=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 0 pass
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  rm "$K1/0001.pass.json" && printf '2 %s %s\n' "$(rhash "$K1/0000.pending.json")" "$(n_rel "$K1/0000.pending.json")" > "$L/check-record-2/HEAD" ||
    fail "cannot make the dead run"
  other=$L/check-record-2/$TREE_S1/$P2
  mv "$other" "$FX/aside" || fail "cannot move the directory"
  n_link "$FX/aside" "$other"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 error
  n_records_are "$K1" 0000.pending.json
  rm "$other" && mv "$FX/aside" "$other" || fail "cannot bring the directory back"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  n_records_are "$K1" 0000.pending.json 0001.fail.json
  expect_eq "$(rget "$K1/0001.fail.json" /reason)" interrupted "/reason"
  n_chain "$L" 4 tree
}

# a link at check-record-2 or above it (spec 9.4)
fx_N14() {
  local at
  mkfixrepo
  mkchecks 'a true\n'
  mkdir "$FX/one" "$FX/two" "$L2" "$FX/l3" || fail "cannot make the directories"
  n_link "$FX/one" "$L"; n_link "$FX/two" "$L2/check-record-2"
  n_link "$FX/nothing" "$FX/l3/check-record-2"; n_link "$FX/nothing" "$FX/l4"
  for at in "$L" "$L2"; do
    gate run --commit "$S1" --checks "$CHECKS" --ledger "$at"
    expect_status 0 pass
    [ -n "$(find -L "$at" -name 0001.pass.json)" ] || fail "no pass record in $at"
  done
  for at in "$FX/l3" "$FX/l4"; do
    gate run --commit "$S1" --checks "$CHECKS" --ledger "$at"
    expect_status 1 error
    expect_no_file "$FX/nothing" "what the link names"
  done
}

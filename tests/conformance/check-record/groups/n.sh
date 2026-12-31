# shellcheck shell=bash source=../lib.sh
# Group N of check-record/1: the ledger chain and the append lock (spec 9.2, 9.4, 11.5). Sourcing runs nothing.

# n_running PID: the process exists and is not a zombie.
n_running() { local s; s=$(cat "/proc/$1/stat" 2>/dev/null) || return 1; s=${s##*) }; [ "${s%% *}" != Z ]; }
# n_rel FILE: the record's path relative to L/check-record-1/, as HEAD names it.
n_rel() { printf '%s' "${1#"$L"/check-record-1/}"; }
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
# n_records_are DIR NAME...: the record and signature files of DIR are exactly NAMES.
n_records_are() {
  local d=$1 want have; shift
  want=$(printf '%s\n' "$@" | LC_ALL=C sort)
  have=$( [ -d "$d" ] && find "$d" -maxdepth 1 -type f ! -name lock ! -name '*.log' ! -name '.*' -printf '%f\n' | LC_ALL=C sort)
  [ "$have" = "$want" ] || fail "$(n_rel "$d") holds [$(printf '%s' "$have" | tr '\n' ' ')], wanted [$(printf '%s' "$want" | tr '\n' ' ')]"
}
# n_chain LEDGER COUNT [tree]: COUNT records chained by ledger_prev (and tree_prev), HEAD at the last.
n_chain() {
  local out
  out=$(python3 -I - "$@" 2>&1 <<'PY'
import hashlib, json, os, re, sys
led, count = sys.argv[1], int(sys.argv[2])
tree = len(sys.argv) > 3 and sys.argv[3] == 'tree'
root = os.path.join(led, 'check-record-1')
recs = []
for d, _, fs in os.walk(root):
    for f in fs:
        if re.fullmatch(r'[0-9]{4}\.(pending|pass|fail|aborted)\.json', f):
            p = os.path.join(d, f)
            b = open(p, 'rb').read()
            r = json.loads(b)
            recs.append((r['ledger_seq'], r, hashlib.sha256(b).hexdigest(), os.path.relpath(p, root)))
recs.sort(key=lambda x: x[0])
bad = []
seqs = [x[0] for x in recs]
if seqs != list(range(count)):
    bad.append('ledger_seq values %s, wanted 0 to %d' % (seqs, count - 1))
else:
    for i, (_, r, _, p) in enumerate(recs):
        want = None if i == 0 else recs[i - 1][2]
        if r['ledger_prev'] != want:
            bad.append('%s: ledger_prev %s, wanted %s' % (p, r['ledger_prev'], want))
        if tree and r['tree_prev'] != want:
            bad.append('%s: tree_prev %s, wanted %s' % (p, r['tree_prev'], want))
    prevs = [x[1]['ledger_prev'] for x in recs]
    if len(set(prevs)) != len(prevs):
        bad.append('two records share a ledger_prev')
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
  expect_eq "$(jget "$p" /ledger_seq)" 0 "/ledger_seq of 0000.pending.json"
  expect_eq "$(jget "$p" /ledger_prev)" null "/ledger_prev of 0000.pending.json"
  expect_eq "$(jget "$p" /tree_prev)" null "/tree_prev of 0000.pending.json"
  expect_eq "$(jget "$f" /ledger_seq)" 1 "/ledger_seq of 0001.pass.json"
  expect_eq "$(jget "$f" /ledger_prev)" "$(sha256_file "$p")" "/ledger_prev of 0001.pass.json"
  expect_eq "$(jget "$f" /tree_prev)" "$(sha256_file "$p")" "/tree_prev of 0001.pass.json"
  expect_eq "$(jget "$f" /run_id)" "$(jget "$p" /run_id)" "/run_id of 0001.pass.json"
  n_chain "$L" 2 tree
}

fx_N02() {
  local s1pass p
  n_n02
  s1pass=$(sha256_file "$K1/0001.pass.json")
  p=$K2/0000.pending.json
  expect_eq "$(jget "$p" /ledger_seq)" 2 "/ledger_seq of S2's 0000.pending.json"
  expect_eq "$(jget "$p" /ledger_prev)" "$s1pass" "/ledger_prev of S2's 0000.pending.json"
  expect_eq "$(jget "$p" /tree_prev)" "$s1pass" "/tree_prev of S2's 0000.pending.json"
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
  n_records_are "$K1" 0000.pending.json 0000.pending.json.sig 0001.aborted.json 0001.aborted.json.sig
  a=$K1/0001.aborted.json
  expect_eq "$(jget "$a" /result)" aborted "/result"
  expect_eq "$(jget "$a" /reason)" infrastructure "/reason"
  expect_eq "$(jget "$a" /prev)" "$(sha256_file "$K1/0000.pending.json")" "/prev"
  expect_eq "$(jget "$a" /failed_step)" null "/failed_step"
  python3 -I -c 'import json, sys; sys.exit(0 if all(s["result"] == "not-run" for s in json.load(open(sys.argv[1], "rb"))["steps"]) else 1)' "$a" \
    || fail "a step of the aborted record is not not-run: $(jget "$a" /steps)"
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
  n_records_are "$K1" 0000.pending.json 0000.pending.json.sig 0001.aborted.json 0001.aborted.json.sig \
    0002.pending.json 0002.pending.json.sig 0003.pass.json 0003.pass.json.sig
  p=$K1/0002.pending.json
  expect_eq "$(jget "$p" /prev)" "$(sha256_file "$K1/0001.aborted.json")" "/prev of 0002.pending.json"
  expect_eq "$(jget "$p" /ledger_seq)" 2 "/ledger_seq of 0002.pending.json"
  n_chain "$L" 4
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

fx_N06() {
  n_n02
  rm -f "$K1/0001.pass.json" "$K1/0001.pass.json.sig"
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
  printf '0 %s %s\n' "$(sha256_file "$p")" "$(n_rel "$p")" > "$L/check-record-1/HEAD"
  n_s2
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 0 pass
  expect_eq "$(jget "$K2/0000.pending.json" /ledger_seq)" 2 "/ledger_seq of S2's 0000.pending.json"
  expect_eq "$(cat "$L/check-record-1/HEAD")" "3 $(sha256_file "$K2/0001.pass.json") $(n_rel "$K2/0001.pass.json")" "HEAD"
  n_chain "$L" 4
}

fx_N08() {
  n_k01
  printf '1 %s %s\n' "$(sha256_str tampered)" "$(n_rel "$K1/0001.pass.json")" > "$L/check-record-1/HEAD"
  n_s2
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 1 invalid
  [ -z "$(find "$L/check-record-1/$TREE_S1/$P2" -type f \( -name '*.json' -o -name '*.sig' \) -print -quit 2>/dev/null)" ] \
    || fail "a record was written for S2: $(find "$L/check-record-1/$TREE_S1/$P2" -type f -name '*.json' | tr '\n' ' ')"
}

# the harness marks the release before it unlocks: a pending record seen without the mark was written under the lock
fx_N09() {
  mkfixrepo
  mkchecks 'a true\n'
  K1=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  mkdir -p "$L/check-record-1"
  python3 -I -c '
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)
fcntl.flock(fd, fcntl.LOCK_EX)
open(sys.argv[2], "w").close()
time.sleep(3)
open(sys.argv[3], "w").close()
fcntl.flock(fd, fcntl.LOCK_UN)
' "$L/check-record-1/append.lock" "$FX/held" "$FX/released" &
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

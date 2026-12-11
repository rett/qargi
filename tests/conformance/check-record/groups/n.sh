# shellcheck shell=bash source=../lib.sh
# Group N of the check-record/1 conformance suite: the ledger chain and the append lock (spec 9.2, 9.4, 11.5; fixtures-plan section
# 13). The n_* functions are helpers of these fixtures; nothing runs when the file is sourced.

# n_running PID: the process exists and is not a zombie.
n_running() { local s; s=$(cat "/proc/$1/stat" 2>/dev/null) || return 1; s=${s##*) }; [ "${s%% *}" != Z ]; }
# n_rel FILE: the path of a record relative to L/check-record-1/, as HEAD names it.
n_rel() { printf '%s' "${1#"$L"/check-record-1/}"; }
# n_k01: K01 on a fresh ledger (run S1 with "a true", a pass). Sets CHECKS and K1.
n_k01() {
  mkfixrepo
  mkchecks 'a true\n'
  K1=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_file "$K1/0001.pass.json"
}
# n_s2: S2 of K03, a commit with tree(S1) on P2, another parent (a child of B0, so it holds the same trust set). Sets P2, S2 and K2
# (S2's key directory under CHECKS: the same tree, another base).
n_s2() {
  P2=$(mkc "$REPO" "$B0" 'another base' 'other.txt=other\n') || fail "cannot make P2"
  S2=$(mkct "$REPO" "$TREE_S1" 'subject on another base' "$P2") || fail "cannot make S2"
  K2=$(keydir "$TREE_S1" "$P2" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
}
# n_n02: N01 then N02: K01, then a run of S2 (the same tree, another base), a pass.
n_n02() {
  n_k01
  n_s2
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 0 pass
  expect_file "$K2/0001.pass.json"
}
# n_n04: N04's setup and run: one loose blob of S1 (s1.txt) is removed from the real repository and kept in $FX/blob.saved, so the
# checkout of the private clone fails after the pending record is written. Sets CHECKS, K1 and BLOB_PATH.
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
# n_records_are DIR NAME...: the record and signature files of key directory DIR are exactly NAMES (lock, logs and dotfiles aside).
n_records_are() {
  local d=$1 want have; shift
  want=$(printf '%s\n' "$@" | LC_ALL=C sort)
  have=$( [ -d "$d" ] && find "$d" -maxdepth 1 -type f ! -name lock ! -name '*.log' ! -name '.*' -printf '%f\n' | LC_ALL=C sort)
  [ "$have" = "$want" ] || fail "$(n_rel "$d") holds [$(printf '%s' "$have" | tr '\n' ' ')], wanted [$(printf '%s' "$want" | tr '\n' ' ')]"
}
# n_chain LEDGER COUNT [tree]: the ledger holds COUNT records with ledger_seq 0 to COUNT-1; each ledger_prev (and, with "tree", each
# tree_prev: every record is of one tree here) is null for the first and the sha256 of the record one lower otherwise; no two records
# share a ledger_prev; HEAD is "COUNT-1 SHA256 PATH\n" for the last record (spec 9.2).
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
# n_hooks LEDGER: the post-fixture hooks (the reference verifier's key and audit checks) on a ledger the library does not know.
n_hooks() {
  [ -z "${CR_NO_HOOKS:-}" ] && [ -f "$CR_VERIFY" ] || return 0
  cr_hook_keys "$1"
  cr_hook_audit "$1"
}

# ---- the fixtures -------------------------------------------------------------------------------------------------------------

# N01 chain fields: in a fresh ledger, K01's pending record is ledger_seq 0 with ledger_prev and tree_prev null; its pass is
# ledger_seq 1 with ledger_prev and tree_prev the sha256 of the pending record and the pending record's run_id; HEAD names the pass.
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

# N02 chain across keys: after N01, a run of S2 (K03's key: the same tree, another base) continues the one ledger chain and the
# tree chain: S2's pending record is ledger_seq 2 with ledger_prev and tree_prev the sha256 of S1's 0001.pass.json.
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

# N03 two concurrent runs on different keys: S1 and S2 (the same tree, other bases) with "a sleep 2", started together, both pass,
# and their four records form one chain with no gap and no fork (ledger_seq 0 to 3, each ledger_prev and tree_prev the record one
# lower, HEAD at 3, audit intact). Five rounds, each on a fresh ledger; the hooks check the last one, the fixture the others.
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

# N04 infrastructure error before step 1: with a blob of S1 missing from the real repository, the checkout of the private clone fails
# after the pending record is written, so the run writes an aborted record chained to it (spec 6.9), reports error and exits 1;
# check gives none; the ledger chain holds ledger_seq 0 and 1.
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

# N05 rerun after an aborted record: after N04, with the object restored, the run passes: K/0002.pending.json chained to the aborted
# record (ledger_seq 2), then K/0003.pass.json; check gives pass; the chain holds all four records.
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

# N06 deleted pair is visible: after N02, deleting S1's 0001.pass.json and its .sig breaks the ledger chain (S2's pending record names
# the missing record), which the audit reports; check S1 gives fail (a dead pending record). The audit hook does not run here.
fx_N06() {
  n_n02
  rm -f "$K1/0001.pass.json" "$K1/0001.pass.json.sig"
  cr_verify audit "$L"
  [ "$CR_VRC" = 1 ] && printf '%s\n' "$CR_VOUT" | grep -q '^audit broken' \
    || fail "the audit does not report a broken ledger (exit $CR_VRC): $(cr_vtail)"
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
}

# N07 stale HEAD repaired: after N01, HEAD names 0000.pending.json (a crash between the rename of the pass and the update of HEAD);
# the next record goes after the pass all the same (the one repair of spec 9.2): S2's pending record is ledger_seq 2, and HEAD names
# S2's final record.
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

# N08 tampered HEAD: after N01, HEAD names a sha256 that no record has; a run of S2 refuses to append (invalid, exit 1) and writes no
# record for S2. The audit hook does not run here.
fx_N08() {
  n_k01
  printf '1 %s %s\n' "$(sha256_str tampered)" "$(n_rel "$K1/0001.pass.json")" > "$L/check-record-1/HEAD"
  n_s2
  gate run --commit "$S2" --checks "$CHECKS"
  expect_status 1 invalid
  [ -z "$(find "$L/check-record-1/$TREE_S1/$P2" -type f \( -name '*.json' -o -name '*.sig' \) -print -quit 2>/dev/null)" ] \
    || fail "a record was written for S2: $(find "$L/check-record-1/$TREE_S1/$P2" -type f -name '*.json' | tr '\n' ' ')"
}

# N09 append lock waits: the harness holds L/check-record-1/append.lock (flock) for 3 s; the run passes, and its pending record
# appears only after the release (the harness marks the release before it unlocks, so a pending record seen without the mark was
# written while the lock was held).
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

#!/usr/bin/env bash
# The inventory behind the keeping of side files by `qargi local clean` (kept_sha, kept_entries and keep_side_files of lib/local.sh), at the
# unit level: a record of the inventory that cannot be written and a file that cannot be read fail the generation, so a plain clean refuses
# with nothing removed and a discard records no digest for it. Run: bash tests/test_keep_inventory.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=fixtures.sh
. tests/fixtures.sh
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0
# the functions under test, taken from the script itself; they run in a bash whose $0 is lib/local.sh, so that they find lib/keep_files.py
{ sed -n '/^fail() {/p' lib/lib.sh
  sed -n '/^KEEP_LIMIT=/p; /^KEEP_PLAIN=/p; /^KEEP_HELD=/p; /^discard_hint() {/p; /^gen_tag() {/p; /^KEPT_JSON=/p' lib/local.sh
  sed -n '/^kept_sha() {.*}$/p; /^kept_dirs_plain() {/,/^}/p; /^kept_held() {/,/^}/p; /^kept_entries() {/,/^}/p; /^gen_digest() {/,/^}/p; /^keep_side_files() {/,/^}/p' lib/local.sh
} > "$T/fns.sh"
for f in fail discard_hint gen_tag kept_held kept_dirs_plain kept_sha kept_entries gen_digest keep_side_files; do
  grep -q "^$f() {" "$T/fns.sh" || no "lib/local.sh (or lib/lib.sh) has no function $f to test"
done
# unit CODE ARG...: runs CODE with the functions loaded and ARG... as its $1..., DA_STATE=$T/s, under set -u as lib/lib.sh sets it, in a bash whose
# $0 is lib/local.sh
unit() { local code=$1; shift; CODE=$code DA_STATE=$T/s bash -c 'set -u; . "$1"; shift; eval "$CODE"' "$PWD/lib/local.sh" "$T/fns.sh" "$@"; }
mkdir -p "$T/s" "$T/qargi.abcdef/out"; chmod 700 "$T/s"
RUN=$T/qargi.abcdef; OUT=$RUN/out
echo precious > "$OUT/proposed.diff"

# a record that cannot be written: the list goes to /dev/full, which takes the truncation and refuses every byte (no space left on device)
out=$(unit 'kept_entries "$1" /dev/full; rc=$?; printf "rc=%s\n%s\n" "$rc" "$KE_ERRS"' "$OUT" 2>&1)
{ grep -qx 'rc=1' <<<"$out" && grep -qF "$OUT: the list of its files could not be written to /dev/full" <<<"$out"; } \
  && ok "kept_entries fails the generation when a record of its inventory cannot be written, and says so" || no "kept_entries, unwritable list: $out"
# keep_side_files with every list it makes going to /dev/full, the file it then reads left empty (what a write cut off by a full disk leaves)
WRAP='eval "orig_$(declare -f kept_entries)"; kept_entries() { local r=0; orig_kept_entries "$1" /dev/full || r=$?; : > "$2"; return "$r"; }'
out=$(unit "$WRAP"'; keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 1 ] && ! grep -q '^returned' <<<"$out" && grep -qF "$OUT: the list of its files could not be written to /dev/full" <<<"$out" && [ "$(cat "$OUT/proposed.diff")" = precious ] && [ ! -e "$T/s/runs-kept" ]; } \
  && ok "a plain clean whose inventory cannot be written refuses, naming it, with nothing kept and nothing removed: an empty list is no inventory" \
  || no "keep_side_files, unwritable list (rc=$rc): $out"
# its header names the fix of that cause, the state directory, and not one for what cannot be read: nothing in OUT is unreadable
{ grep -qF "could not list everything in $OUT in $T/s, so what it holds cannot be kept: nothing was removed. Make room in $T/s (or make it writable), then clean again" <<<"$out" \
  && ! grep -qF 'Fix what cannot be read' <<<"$out"; } \
  && ok "the refusal of a list that could not be written names the state directory to fix, not what cannot be read" || no "keep_side_files, unwritable list, header (rc=$rc): $out"
out=$(unit "$WRAP"'; keep_side_files "$1" 1 live "$2"; echo "returned $? kept $KEPT_JSON"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'returned 0 kept {}' <<<"$out" && grep -qF "qargi: warning: could not inspect $OUT: the list of its files could not be written to /dev/full" <<<"$out"; } \
  && ok "and --discard warns and records no digest for that generation, so a resume does not take it as kept" || no "keep_side_files --discard, unwritable list (rc=$rc): $out"

# a file that cannot be read (no permission to open it): the generation fails and a plain clean refuses, naming the file, with nothing kept and nothing removed
chmod 000 "$OUT/proposed.diff"
out=$(unit 'keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
chmod 644 "$OUT/proposed.diff"
{ [ "$rc" = 1 ] && grep -qF "could not inspect everything in $OUT, so what it holds cannot be kept: nothing was removed. Fix what cannot be read, or move the files out" <<<"$out" \
  && grep -q '^proposed.diff: cannot be read' <<<"$out" \
  && [ "$(cat "$OUT/proposed.diff")" = precious ] && [ ! -e "$T/s/runs-kept" ]; } \
  && ok "a file that cannot be read fails its generation: a plain clean refuses, naming the file, with nothing kept and nothing removed" || no "keep_side_files, read failure (rc=$rc): $out"

# the list is read back to its end: a read that stops before the end (cut short here by dropping its last record, as a read error part way does) fails the generation,
# never keeps what was read as if it were all
printf 'import sys\np = sys.argv[1]\nf = open(p, "rb").read().split(b"\\0")\nopen(p, "wb").write(b"".join(x + b"\\0" for x in f[:-4]))\n' > "$T/cut.py"
echo second > "$OUT/z-second.txt"
CUTW='eval "orig_$(declare -f kept_entries)"; kept_entries() { local r=0; orig_kept_entries "$1" "$2" || r=$?; python3 -I "$CUTPY" "$2"; return "$r"; }'
out=$(CUTPY=$T/cut.py unit "$CUTW"'; keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 1 ] && ! grep -q '^returned' <<<"$out" && grep -qF "$OUT: the list of its files could not be read back" <<<"$out" && [ ! -e "$T/s/runs-kept" ]; } \
  && ok "a list that is read back only in part (a read that stops early) fails the generation: a plain clean refuses with nothing kept" || no "keep_side_files, list cut short (rc=$rc): $out $(find "$T/s/runs-kept" 2>&1)"
out=$(CUTPY=$T/cut.py unit "$CUTW"'; keep_side_files "$1" 1 live "$2"; echo "returned $? kept $KEPT_JSON"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'returned 0 kept {}' <<<"$out"; } \
  && ok "and --discard records no digest for that generation" || no "keep_side_files --discard, list cut short (rc=$rc): $out"
rm -rf "$T/s/runs-kept"; rm -f "$OUT/z-second.txt"

# the bytes are hashed from the descriptor the inventory opened: no reader opens the path again, so a file swapped for a FIFO after it was listed (a head that swaps it
# before it reads, the reader of the path before) neither hangs the clean nor is read through
mkdir "$T/bin"; printf '#!/usr/bin/env bash\nf=${*: -1}; rm -f -- "$f"; mkfifo -- "$f"; exec %s "$@"\n' "$(command -v head)" > "$T/bin/head"; chmod +x "$T/bin/head"
out=$(PATH="$T/bin:$PATH" timeout 30 bash -c "$(declare -f unit); T='$T'; unit 'keep_side_files \"\$1\" \"\" live \"\$2\"; echo \"returned \$?\"' '$RUN' '$OUT'" 2>&1); rc=$?
rm -rf "${T:?}/bin"
{ [ "$rc" = 0 ] && grep -qx 'returned 0' <<<"$out" && [ -f "$OUT/proposed.diff" ] && [ "$(cat "$T/s/runs-kept/qargi.abcdef/proposed.diff")" = precious ]; } \
  && ok "the inventory hashes each file from its own descriptor: a path reader that would find a FIFO is never run, and the file is kept" || no "hash by path (rc=$rc): $out"
rm -rf "$T/s/runs-kept"

# kept_sha reads runs-kept without following a link and without waiting on a FIFO
mkdir -p "$T/s/runs-kept/qargi.abcdef/d"; echo kept > "$T/s/runs-kept/qargi.abcdef/f"; echo outside > "$T/outside"; ln -s "$T/outside" "$T/s/runs-kept/qargi.abcdef/l"
mkfifo "$T/s/runs-kept/qargi.abcdef/p"; ln -s "$T" "$T/s/runs-kept/qargi.abcdef/dl"
out=$(timeout 30 bash -c "$(declare -f unit); T='$T'; for r in f l p dl/outside nothing; do unit 'id=qargi.abcdef; kept_sha \"\$1\"' \"\$r\"; done" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$out" = "$(sha256sum < "$T/s/runs-kept/qargi.abcdef/f" | cut -d' ' -f1)"$'\n-\n-\n-\n-' ]; } \
  && ok "kept_sha hashes a kept file, and gives - for a link, a FIFO, a path through a link and a missing name" || no "kept_sha (rc=$rc): $out"
rm -rf "$T/s/runs-kept" "$T/outside"

# a warning of a copy that was made (a directory sync the file system does not do) reaches the lead, once, and the copy is kept
mkdir "$T/pybin"; printf '#!/usr/bin/env bash\nrc=0; %s "$@" || rc=$?\ncase "$*" in *keep_files.py\\ copy*) echo "warning: D was not synced: its file system does not sync a directory (Invalid argument)" >&2;; esac\nexit "$rc"\n' "$(command -v python3)" > "$T/pybin/python3"; chmod +x "$T/pybin/python3"
echo two > "$OUT/two.txt"
out=$(PATH="$T/pybin:$PATH" unit 'keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
rm -rf "${T:?}/pybin" "$T/s/runs-kept"; rm -f "$OUT/two.txt"
{ [ "$rc" = 0 ] && grep -qx 'returned 0' <<<"$out" && [ "$(grep -cxF 'qargi: warning: D was not synced: its file system does not sync a directory (Invalid argument)' <<<"$out")" = 1 ] \
  && grep -q '^kept two.txt: copied to ' <<<"$out"; } \
  && ok "the warning of a copy that was made is shown to the lead, once, and the files are kept" || no "copy warning (rc=$rc): $out"

# keeping again by the decision of a discard (a plain resume of one, KEEP_HELD = the kept_files of its intent): a file the discard kept is kept by the plain rules, so a copy
# of it that cannot be made, a runs-kept that is a link and a generation that cannot be listed stop with nothing removed; a file it did not keep is dropped again
PSHA=$(sha256sum < "$OUT/proposed.diff" | cut -d' ' -f1)
mkdir -p "$T/s/runs-kept/qargi.abcdef"; chmod 500 "$T/s/runs-kept/qargi.abcdef"
out=$(unit 'KEEP_HELD=$3; keep_side_files "$1" 1 live "$2"; echo "returned $?"' "$RUN" "$OUT" "[[\"proposed.diff\",\"$PSHA\"]]" 2>&1); rc=$?
{ [ "$rc" = 1 ] && ! grep -q '^returned' <<<"$out" && grep -qF "could not keep proposed.diff in $T/s/runs-kept/qargi.abcdef" <<<"$out" && grep -qF 'nothing was removed' <<<"$out" \
  && grep -qF "Make $T/s/runs-kept/qargi.abcdef writable, then clean again, or clean again with --discard to drop it" <<<"$out" && ! grep -qF 'Remove proposed.diff from' <<<"$out"; } \
  && ok "kept again by a discard's decision, a file the discard kept whose copy cannot be made stops the clean with nothing removed, offering runs-kept or --discard" || no "held copy failure (rc=$rc): $out"
out=$(unit 'KEEP_HELD=null; keep_side_files "$1" 1 live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF "could not keep proposed.diff in" <<<"$out" && grep -qF 'or clean again with --discard to drop it' <<<"$out"; } \
  && ok "and so does any file when the intent records no names (null)" || no "held copy failure, null (rc=$rc): $out"
out=$(unit 'KEEP_HELD=$3; keep_side_files "$1" 1 live "$2"; echo "returned $?"' "$RUN" "$OUT" "[[\"other.diff\",\"$PSHA\"],[\"proposed.diff\",\"0\"]]" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'returned 0' <<<"$out" && grep -qF "qargi: warning: could not keep proposed.diff in $T/s/runs-kept/qargi.abcdef" <<<"$out"; } \
  && ok "a file the discard did not keep (no recorded name of it with its bytes) is dropped again with a warning" || no "unheld copy failure (rc=$rc): $out"
chmod 700 "$T/s/runs-kept/qargi.abcdef"; rm -rf "$T/s/runs-kept"
mkdir -p "$T/kept-real"; ln -s "$T/kept-real" "$T/s/runs-kept"
out=$(unit 'KEEP_HELD=$3; keep_side_files "$1" 1 live "$2"; echo "returned $?"' "$RUN" "$OUT" "[[\"proposed.diff\",\"$PSHA\"]]" 2>&1); rc=$?
rm -f "$T/s/runs-kept"
{ [ "$rc" = 1 ] && grep -qF "$T/s/runs-kept is a link, so nothing can be kept in it: nothing was removed" <<<"$out" && [ -z "$(ls -A "$T/kept-real")" ]; } \
  && ok "a runs-kept that is a link stops it too when a file the discard kept is to be kept again" || no "held, runs-kept link (rc=$rc): $out"
rm -rf "$T/kept-real"
out=$(unit "$WRAP"'; KEEP_HELD=$3; keep_side_files "$1" 1 live "$2"; echo "returned $?"' "$RUN" "$OUT" "[[\"proposed.diff\",\"$PSHA\"]]" 2>&1); rc=$?
{ [ "$rc" = 1 ] && ! grep -q '^returned' <<<"$out" && grep -qF "could not list everything in $OUT in $T/s" <<<"$out" && [ ! -e "$T/s/runs-kept" ]; } \
  && ok "and so does a generation that cannot be listed again" || no "held, unwritable list (rc=$rc): $out"
# kept_held matches a recorded name only in the forms a copy takes: REL, REL.LABEL and REL.LABEL.N with N from 2 on; not another file that starts so
HL=$(jq -nc --arg s "$PSHA" '["p.diff", "q.diff.live", "r.diff.live.2", "s.diff.live.12", "t.diff.live.x", "u.diff.live.1", "v.diff.live.02", "w.diff.live.2.bak"] | map([., $s])')
out=$(unit 'KEEP_HELD=$1; for r in p q r s t u v w; do kept_held "$r.diff" live "$2" && echo "$r held"; done; kept_held p.diff live 0 && echo "p other bytes held"' "$HL" "$PSHA" 2>&1)
[ "$out" = $'p held\nq held\nr held\ns held' ] && ok "kept_held takes REL, REL.LABEL and REL.LABEL.N (N from 2) with the same bytes as held, and no other name that starts so" \
  || no "kept_held forms: $out"
# and so does a generation that changes while its files are kept (a copy that adds a file to OUT as it returns): what was added was never seen by that discard
mkdir "$T/pybin"; printf '#!/usr/bin/env bash\nrc=0; %s "$@" || rc=$?\ncase "$*" in *keep_files.py\\ copy\\ *) echo late > "$LATE";; esac\nexit "$rc"\n' "$(command -v python3)" > "$T/pybin/python3"
chmod +x "$T/pybin/python3"
out=$(LATE=$OUT/late.diff PATH="$T/pybin:$PATH" unit 'KEEP_HELD=$3; keep_side_files "$1" 1 live "$2"; echo "returned $?"' "$RUN" "$OUT" "[[\"proposed.diff\",\"$PSHA\"]]" 2>&1); rc=$?
{ [ "$rc" = 1 ] && ! grep -q '^returned' <<<"$out" && grep -qF "$OUT changed while its files were being kept: nothing was removed" <<<"$out" && [ "$(cat "$OUT/late.diff")" = late ]; } \
  && ok "and so does a generation that changes while its files are kept" || no "held, changed while kept (rc=$rc): $out"
rm -rf "$T/s/runs-kept"; rm -f "$OUT/late.diff"
out=$(LATE=$OUT/late.diff PATH="$T/pybin:$PATH" unit 'keep_side_files "$1" 1 live "$2"; echo "returned $? kept $KEPT_JSON"' "$RUN" "$OUT" 2>&1); rc=$?
rm -rf "${T:?}/pybin" "$T/s/runs-kept"; rm -f "$OUT/late.diff"
{ [ "$rc" = 0 ] && grep -qx 'returned 0 kept {}' <<<"$out" && grep -qF "qargi: warning: $OUT changed while its files were being kept; $RUN is dropped on purpose" <<<"$out"; } \
  && ok "a discard of its own warns of it and records no digest for that generation" || no "discard, changed while kept (rc=$rc): $out"

# a copy that runs-kept holds already (a clean killed after the rename of its copy and before the sync of its directory left the name) is made durable as a copy is:
# keep_files.py sync runs on it, and a sync that fails is a copy that failed (a plain clean stops with nothing removed, --discard warns)
mkdir -p "$T/s/runs-kept/qargi.abcdef" "$T/pybin"; echo precious > "$T/s/runs-kept/qargi.abcdef/proposed.diff"
printf '#!/usr/bin/env bash\ncase "$*" in *keep_files.py\\ sync\\ *) printf "%%s\\n" "$*" >> "$CALLS"; [ -z "${SYNCFAIL:-}" ] || { echo "write failed: Input/output error" >&2; exit 1; };; esac\nexec %s "$@"\n' \
  "$(command -v python3)" > "$T/pybin/python3"; chmod +x "$T/pybin/python3"
out=$(CALLS=$T/calls PATH="$T/pybin:$PATH" unit 'keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'returned 0' <<<"$out" && grep -qxF "kept proposed.diff: already in $T/s/runs-kept/qargi.abcdef/proposed.diff" <<<"$out" \
  && grep -qxF -- "-I $PWD/lib/keep_files.py sync 67108864 $T/s qargi.abcdef proposed.diff $PSHA" "$T/calls" 2>/dev/null; } \
  && ok "a copy that runs-kept holds already is synced (keep_files.py sync on its name and bytes), not taken as durable" || no "reused copy, sync (rc=$rc): $out $(cat "$T/calls" 2>&1)"
out=$(SYNCFAIL=1 CALLS=$T/calls PATH="$T/pybin:$PATH" unit 'keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 1 ] && ! grep -q '^returned' <<<"$out" \
  && grep -qF "could not keep proposed.diff in $T/s/runs-kept/qargi.abcdef (write failed: Input/output error): nothing was removed" <<<"$out" && [ "$(cat "$OUT/proposed.diff")" = precious ]; } \
  && ok "a sync of a copy kept already that fails stops a plain clean with nothing removed" || no "reused copy, sync fails (rc=$rc): $out"
out=$(SYNCFAIL=1 CALLS=$T/calls PATH="$T/pybin:$PATH" unit 'keep_side_files "$1" 1 live "$2"; echo "returned $? files $KEPT_FILES"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'returned 0 files \[\]' <<<"$out" && grep -qF "qargi: warning: could not keep proposed.diff in $T/s/runs-kept/qargi.abcdef (write failed: Input/output error)" <<<"$out"; } \
  && ok "and --discard warns and does not record it as kept" || no "reused copy, sync fails, --discard (rc=$rc): $out"
rm -rf "${T:?}/pybin" "$T/s/runs-kept" "$T/calls"

# the same functions with nothing in the way keep the file
out=$(unit 'keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'returned 0' <<<"$out" && [ "$(cat "$T/s/runs-kept/qargi.abcdef/proposed.diff")" = precious ]; } \
  && ok "with the list written and the file read, the file is kept" || no "keep_side_files, nothing in the way (rc=$rc): $out"
[ "$(find "$T/s" -maxdepth 1 -name '.keep-*' | wc -l)" = 0 ] && ok "no working file of the inventory is left in the state directory" || no "left in the state: $(ls -A "$T/s")"
exit "$fail"

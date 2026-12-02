#!/usr/bin/env bash
# The inventory behind the keeping of side files by `qargi local clean` (file_sha, kept_entries and keep_side_files of lib/local.sh), at the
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
  sed -n '/^KEEP_LIMIT=/p; /^KEEP_PLAIN=/p; /^discard_hint() {/p; /^gen_tag() {/p; /^KEPT_JSON=/p' lib/local.sh
  sed -n '/^kept_dirs_plain() {/,/^}/p; /^file_sha() {/,/^}/p; /^kept_entries() {/,/^}/p; /^gen_digest() {/,/^}/p; /^keep_side_files() {/,/^}/p' lib/local.sh
} > "$T/fns.sh"
for f in fail discard_hint gen_tag kept_dirs_plain file_sha kept_entries gen_digest keep_side_files; do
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
{ [ "$rc" = 1 ] && ! grep -q '^returned' <<<"$out" && grep -qF "could not inspect everything in $OUT, so what it holds cannot be kept: nothing was removed." <<<"$out" \
  && grep -qF "$OUT: the list of its files could not be written to /dev/full" <<<"$out" && [ "$(cat "$OUT/proposed.diff")" = precious ] && [ ! -e "$T/s/runs-kept" ]; } \
  && ok "a plain clean whose inventory cannot be written refuses, naming it, with nothing kept and nothing removed: an empty list is no inventory" \
  || no "keep_side_files, unwritable list (rc=$rc): $out"
out=$(unit "$WRAP"'; keep_side_files "$1" 1 live "$2"; echo "returned $? kept $KEPT_JSON"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'returned 0 kept {}' <<<"$out" && grep -qF "qargi: warning: could not inspect $OUT: the list of its files could not be written to /dev/full" <<<"$out"; } \
  && ok "and --discard warns and records no digest for that generation, so a resume does not take it as kept" || no "keep_side_files --discard, unwritable list (rc=$rc): $out"

# a file that cannot be read: head fails (a read error after the checks of the file passed); the digest of what sha256sum got is no digest of the file
mkdir "$T/bin"; printf '#!/usr/bin/env bash\ncase "$*" in "-c "*) exit 1;; esac\nexec %s "$@"\n' "$(command -v head)" > "$T/bin/head"; chmod +x "$T/bin/head"
out=$(PATH="$T/bin:$PATH" unit 'file_sha "$1" proposed.diff; echo "rc=$?"' "$OUT" 2>&1)
grep -qx 'rc=1' <<<"$out" && ok "file_sha fails when the file cannot be read to its end, not with the digest of what was read" || no "file_sha, read failure: $out"
out=$(PATH="$T/bin:$PATH" unit 'keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF "could not inspect everything in $OUT" <<<"$out" && grep -qxF 'proposed.diff: cannot be read' <<<"$out" \
  && [ "$(cat "$OUT/proposed.diff")" = precious ] && [ ! -e "$T/s/runs-kept" ]; } \
  && ok "and a plain clean then refuses, naming the file, with nothing kept and nothing removed" || no "keep_side_files, read failure (rc=$rc): $out"

# the same functions with nothing in the way keep the file
out=$(unit 'keep_side_files "$1" "" live "$2"; echo "returned $?"' "$RUN" "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'returned 0' <<<"$out" && [ "$(cat "$T/s/runs-kept/qargi.abcdef/proposed.diff")" = precious ]; } \
  && ok "with the list written and the file read, the file is kept" || no "keep_side_files, nothing in the way (rc=$rc): $out"
[ "$(find "$T/s" -maxdepth 1 -name '.keep-*' | wc -l)" = 0 ] && ok "no working file of the inventory is left in the state directory" || no "left in the state: $(ls -A "$T/s")"
exit "$fail"

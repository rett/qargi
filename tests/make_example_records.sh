#!/usr/bin/env bash
# bash tests/make_example_records.sh [OUT]: new records and signers line for examples/check-record, or a whole example in OUT.
# The signing key is never kept: whoever had it could sign further records of the example.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
EX=$ROOT/examples/check-record
out=${1:-}
[ -z "$out" ] || [ ! -e "$out" ] || { echo "$out exists; give a path that does not" >&2; exit 1; }
dest=${out:-$EX}
T=$(mktemp -d); stage=
# the stage lies beside the destination, so that the swap below is two renames
cleanup() {
  [ -z "$stage" ] || [ ! -d "$stage/old" ] || [ -e "$dest" ] || mv "$stage/old" "$dest"
  rm -rf "$T" ${stage:+"$stage"}
}
trap cleanup EXIT
mkdir -p "$(dirname "$dest")"
stage=$(mktemp -d "$(dirname "$dest")/.check-record.XXXXXX")
new=$stage/new
cp -a "$EX" "$new"
rm -rf "$new/records"
mkdir "$T/home" "$T/tmp"
ssh-keygen -q -t ed25519 -N '' -C example-signer -f "$T/key"
read -r type blob _ < "$T/key.pub"
printf 'example-signer namespaces="check-record/1" %s %s\n' "$type" "$blob" > "$new/allowed_signers"
sh "$new/make-repo.sh" "$T/repo" > /dev/null
# a published record should name no real installation
gate() {
  env -i PATH="$PATH" HOME="$T/home" TMPDIR="$T/tmp" LANG=C.UTF-8 QARGI_INSTANCE=example-host \
    "$ROOT/bin/qargi" gate run --repo "$T/repo" --commit "$1" --checks "$new/checks.txt" --ledger "$T/ledger" --key "$T/key"
}
rc=0; gate broken || rc=$?
[ "$rc" = 1 ] || { echo "the gate on broken gave exit $rc, not a fail" >&2; exit 1; }
gate good
# no step log: it holds the paths of the machine that ran it
( cd "$T/ledger" && find check-record-1 -type f \( -name '*.json' -o -name '*.sig' -o -name HEAD \) -print ) > "$T/files"
while IFS= read -r f; do
  mkdir -p "$new/records/$(dirname "$f")"; cp "$T/ledger/$f" "$new/records/$f"
done < "$T/files"
[ ! -e "$dest" ] || mv "$dest" "$stage/old"
mv "$new" "$dest"

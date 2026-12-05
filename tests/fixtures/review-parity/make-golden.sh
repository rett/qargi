#!/usr/bin/env bash
# The goldens of tests/test_packs_check.py ReviewParity: what review() of lib/packs.sh printed for each fixture pack, at a base where the shell
# still held its own review (before lib/packs_check.py held the one canonical review). Run once from the repository under test, with a checkout
# of that base beside it:
#
#   tests/fixtures/review-parity/make-golden.sh BASE_CHECKOUT
#
# It builds the fixture library the test builds (parity_library), sources the shell functions review() needs from BASE_CHECKOUT/lib/packs.sh,
# reviews every pack and writes golden/KIND-NAME.txt: the output with the pack's path written @PACK@, then a line `exit N`.
set -u
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../.." && pwd)
B=$(cd "${1:?usage: make-golden.sh BASE_CHECKOUT}" && pwd)
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
export LANG=C.UTF-8; unset LC_ALL
python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import test_packs_check as T; T.parity_library(sys.argv[2])' "$root/tests" "$W" || exit 1
COMPATPY=$B/lib/packs_compat.py; REVIEWPY=$B/lib/conformance/review.py; CHECKPY=$B/lib/packs_check.py
# shellcheck disable=SC2034  # read by the sourced review()
export COMPATPY REVIEWPY CHECKPY
eval "$(sed -n -e '/^record_of() /p' -e '/^compat_of() /,/^}/p' -e '/^showable() /p' -e '/^review() /,/^}/p' "$B/lib/packs.sh")"
declare -F review compat_of record_of showable >/dev/null || { echo "make-golden: $B/lib/packs.sh has no shell review" >&2; exit 1; }
rm -f "$here"/golden/*.txt
for p in "$W"/skills/* "$W"/tools/*.json; do
  case $p in *.pack.json) continue;; esac
  if [ -d "$p" ]; then k=skill; n=${p##*/}; else k=tool; n=${p##*/}; n=${n%.json}; fi
  { review "$k" "$p"; echo "exit $?"; } > "$W/out"
  python3 -I -c 'import sys; t = open(sys.argv[1], encoding="utf-8", errors="surrogateescape").read(); sys.stdout.write(t.replace(sys.argv[2], "@PACK@"))' \
    "$W/out" "$p" > "$here/golden/$k-$n.txt"
done
ls "$here/golden"

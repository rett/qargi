#!/usr/bin/env bash
# Writes golden/KIND-NAME.txt (review() output, then `exit N`) for tests/test_packs_check.py ReviewParity, from the shell review of an older checkout:
#   tests/fixtures/review-parity/make-golden.sh BASE_CHECKOUT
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
cd "$W" || exit 1
for p in skills/* tools/*.json; do
  case $p in *.pack.json) continue;; esac
  if [ -d "$p" ]; then k=skill; n=${p#skills/}; else k=tool; n=${p#tools/}; n=${n%.json}; fi
  { review "$k" "$p"; echo "exit $?"; } > "$here/golden/$k-$n.txt"
done
ls "$here/golden"

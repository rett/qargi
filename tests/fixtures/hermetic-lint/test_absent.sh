#!/usr/bin/env bash
# Sample for tests/test_hermetic.sh, not run: seven findings of tests/hermetic_lint.py.
. tests/hermetic.sh
! grep -q "k1" <<<"$out"
grep -qi warn "$T/e" && no "warned"
[ "$(grep -c 'free' "$T/o")" = 0 ]
[ -z "$(cat "$T/o" | grep -i usage)" ]
! grep -qiE 'warn|invalid' "$T/e"
if ! grep -q pf2 "$T/s"; then :; fi
[ "$rc" = 0 ] && ! grep -q 'gate' <<<"$out"

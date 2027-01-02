#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: each form of a case left out that hermetic_lint.py finds (the lines marked LEFT), and the passing
# assertions that only hold the word in their name, which it does not. Not run.
. tests/hermetic.sh
[ "$(id -u)" = 0 ] && ok "the mode case is skipped: running as root"   # LEFT
[ "$(id -u)" = 0 ] || ok "the mode case is skipped: not root"   # LEFT
[ "$(id -u)" = 0 ] && ok 'the ACL case is skipped'   # LEFT
ok 'the ACL case is skipped'   # LEFT
echo "ok   the ACL case (skipped as root)"   # LEFT
echo 'ok - the case is skipped'   # LEFT
printf "ok   the ACL case is skipped\n"   # LEFT
[ "$(id -u)" = 0 ] \
  && ok "the mode case is skipped"   # LEFT
[ "$rc" = 0 ] && ok "the report lists a skip" || no "skip report"
grep -q skip <<<"$out" \
  && ok "the skip report names it" \
  || no "skip report"
grep -q hidden <<<"$out" && no "listed" || ok "a second one is skipped too"
grep -q skip <<<"$out" && ok "the skip line" || exit 1
if true; then
        grep -q skip <<<"$out" && ok "P2 the skip" || exit 1
fi
echo "ok   (running as root: the case is skipped)"
echo "ok   a case that ran"
echo "ok 12 - no such user # SKIP"
echo "ok T24: not scored (skip: no user namespace)"
echo "ok   [12] a run gets the prompt (skipped: no namespaces)"
echo "a line that says ok and skip"

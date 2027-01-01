#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: what tests/hermetic_lint.py must find. Not run.
# Two lines, each a case left out that reads like the name of a passing one.
. tests/hermetic.sh
if [ "$(id -u)" != 0 ]; then no "asleep"; else ok "a directory that cannot be written: skipped (running as root)"; fi
if ! command -v setfacl; then
  ok "the ACL case is Skipped"
fi
if [ "$(id -u)" = 0 ]; then ok "(running as root: the case is skipped)"; fi
[ "$rc" = 0 ] && ok "the hidden file is skipped" || no "listed"
grep -q hidden-file <<<"$out" && no "listed" || ok "a second one is skipped too"

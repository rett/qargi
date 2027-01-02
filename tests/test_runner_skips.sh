#!/usr/bin/env bash
# The skip report of tests/run.sh (SUITE_SKIPS), shown on a scratch copy. Run: tests/test_runner_skips.sh
# Run: tests/test_runner_skips.sh
# hermetic: allow-file skip (the fake logs written below are what the report is tried on, among them a passing case whose name holds the word)
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; ROOT=$PWD; TAB=$'\t'
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh

# N is the suite the steps of S start themselves
N=$T/n; S=$T/s; mkdir -p "$N/tests" "$S/tests"; cp tests/run.sh "$N/tests/"; cp tests/run.sh "$S/tests/"
printf '#!/bin/sh\necho "skip: the inner case"\n' > "$N/tests/test_inner.sh"
echo 'fast | par | 60 | 5 | sh tests/test_inner.sh' > "$N/tests/suite.txt"
cat > "$S/tests/test_a.sh" <<'EOF'
#!/bin/sh
echo "ok   a case that ran"
echo "skip: no such tool"
echo "ok   (running as root: the case is Skipped)" >&2
EOF
printf '#!/bin/sh\necho "ok   all of it ran"\n' > "$S/tests/test_b.sh"
cat > "$S/tests/test_c.py" <<EOF
import sys, unittest
sys.path.insert(0, "$ROOT/tests")
import hermetic
class C(unittest.TestCase):
    def test_ran(self): pass
    @unittest.skip("not   on\nthis host")
    def test_one(self): pass
    def test_two(self): self.skipTest("two")
unittest.main()
EOF

cat > "$S/tests/test_nest.sh" <<EOF
#!/usr/bin/env bash
. "$ROOT/tests/hermetic.sh"
echo "variable: [\${SUITE_SKIPS-unset}]"
bash "$N/tests/run.sh" -j 1 > "\$TMPDIR/log" 2>&1; echo "inner run: \$?"
EOF
cat > "$S/tests/test_nest.py" <<EOF
import os, subprocess, sys, unittest
sys.path.insert(0, "$ROOT/tests")
import hermetic
class Nest(unittest.TestCase):
    def test_run(self):
        self.assertNotIn("SUITE_SKIPS", os.environ)
        r = subprocess.run(["bash", "$N/tests/run.sh", "-j", "1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("the inner case", r.stdout)
unittest.main()
EOF
printf '#!/bin/sh\necho "skip: before it failed"\nexit 1\n' > "$S/tests/test_z.sh"
cat > "$S/tests/suite.txt" <<'EOF'
fast | par | 60 | 9 | sh tests/test_a.sh
fast | par | 60 | 9 | sh tests/test_b.sh
fast | par | 60 | 9 | python3 tests/test_c.py
fast | par | 60 | 9 | bash tests/test_nest.sh
fast | par | 60 | 9 | python3 tests/test_nest.py
fast | serial | 60 | 9 | sh tests/test_z.sh
EOF
R() { (cd "$S" && bash tests/run.sh "$@" 2>&1); }

rep=$T/report; : > "$rep"
out=$(SUITE_SKIPS=$rep R -j 3 --only 'test_[abc]\.'); rc=$?
cat > "$T/want" <<EOF
python3 tests/test_c.py${TAB}__main__.C.test_one${TAB}not on this host
python3 tests/test_c.py${TAB}__main__.C.test_two${TAB}two
sh tests/test_a.sh${TAB}ok   (running as root: the case is Skipped)
sh tests/test_a.sh${TAB}skip: no such tool
EOF
[ "$rc" = 0 ] && [ "$(sed '$d' "$rep" | LC_ALL=C sort)" = "$(cat "$T/want")" ] && ok "one line per case that did not run, with the step's command: unittest's id and reason, and a shell step's lines with the word" || no "report (rc=$rc): $(cat "$rep") / $out"
[ "$(tail -n 1 "$rep")" = end ] && [ "$(grep -cx end "$rep")" = 1 ] && ok "the last line is end" || no "end: $(cat "$rep")"
grep -q '^OK (skipped=2)$' <<<"$out" && ! grep -qF 'skipped=2' "$rep" && ok "the count unittest prints is in the block of the step and is no line of the report" || no "count: $(cat "$rep") / $out"
: > "$rep"; out=$(SUITE_SKIPS=$rep R -j 1 --only 'test_b\.'); [ "$(cat "$rep")" = end ] && ok "a run that skips nothing reports end alone" || no "nothing: $(cat "$rep") / $out"
: > "$rep"; out=$(SUITE_SKIPS=$rep R -j 1 --only 'test_[bz]\.'); rc=$?
[ "$rc" = 1 ] && [ "$(cat "$rep")" = "sh tests/test_z.sh${TAB}skip: before it failed"$'\n'end ] && ok "a failed run, and a serial step, are reported the same way" || no "failed run (rc=$rc): $(cat "$rep") / $out"

# the counts of the conformance runners name no case and differ by host, so they are no lines
cat > "$S/tests/test_b.sh" <<'EOF'
#!/bin/sh
echo "ok 12 - no such user # SKIP"
echo "ok T24: not scored (skip: no user namespace)"
echo "ok   (the user has one group: the case is skipped)"
echo "test_x_skips_y (__main__.C.test_x_skips_y) ... ok"
echo "test_x_skips_y (__main__.C.test_x_skips_y) ... skipped 'no such tool'"
echo "  ok   an indented line: skipped"
echo "okay, skipped"
echo "ok   [12] a run gets the prompt (read-only run skipped: the host cannot start a run in the member box (no namespaces); runs: write)"
echo "skip T24: caller is not root"
echo "# 25 ok, 1 skipped, 0 not ok"
echo "# sandbox skips (2): Z01 T07"
echo "skip [-] the adapter cases 1 to 10: codex has no adapter"
echo "conformance: codex: 1 ok, 4 FAIL, 1 skip"
echo "ok   conformance: a line that says 1 skip and more"
EOF
: > "$rep"; out=$(SUITE_SKIPS=$rep R -j 1 --only 'test_b\.')
cat > "$T/want.b" <<EOF
sh tests/test_b.sh${TAB}ok 12 - no such user # SKIP
sh tests/test_b.sh${TAB}ok T24: not scored (skip: no user namespace)
sh tests/test_b.sh${TAB}ok   (the user has one group: the case is skipped)
sh tests/test_b.sh${TAB}test_x_skips_y (__main__.C.test_x_skips_y) ... skipped 'no such tool'
sh tests/test_b.sh${TAB}  ok   an indented line: skipped
sh tests/test_b.sh${TAB}okay, skipped
sh tests/test_b.sh${TAB}ok   [12] a run gets the prompt (read-only run skipped: the host cannot start a run in the member box (no namespaces); runs: write)
sh tests/test_b.sh${TAB}skip T24: caller is not root
sh tests/test_b.sh${TAB}skip [-] the adapter cases 1 to 10: codex has no adapter
end
EOF
cmp -s "$rep" "$T/want.b" && grep -q '^conformance: codex: 1 ok, 4 FAIL, 1 skip$' <<<"$out" && ok "the counts of the conformance runners and the names of passing cases are in the log and are no lines of the report; the cases left out are" || no "conformance counts: $(cat "$rep") / $out"

# the run's directory differs per run: two runs give the same line
cat > "$S/tests/test_b.sh" <<'EOF'
#!/bin/sh
echo "skip: the scratch $TMPDIR/x.$$ (under TMPDIR) and HOME $HOME lie there: 'none'"
EOF
two=$(for _ in 1 2; do : > "$rep"; SUITE_SKIPS=$rep R -j 1 --only 'test_b\.' >/dev/null; cat "$rep"; done)
one="sh tests/test_b.sh${TAB}skip: the scratch TMP (under TMPDIR) and HOME TMP lie there: 'none'"$'\n'end
[ "$two" = "$one"$'\n'"$one" ] && ok "a path below the run's temporary directory is written as TMP, so two runs report the same line" || no "paths: $two"

: > "$rep"; out=$(SUITE_SKIPS=$rep R -j 1 --only 'test_(a|nest)\.'); rc=$?
[ "$rc" = 0 ] && grep -q '^inner run: 0$' <<<"$out" && [ "$(sort "$rep")" = "$({ grep '^sh tests/test_a' "$T/want"; echo end; } | sort)" ] \
  && ok "a shell test and a python test that start tests/run.sh leave the report of the run alone" || no "nested (rc=$rc): $(cat "$rep") / $out"
grep -qF 'variable: [unset]' <<<"$out" && ok "hermetic.sh takes the variable out of the environment of a shell test" || no "variable: $out"

out=$(R -j 1 --only 'test_[abc]\.'); rc=$?; [ "$rc" = 0 ] && ! grep -q 'skip report' <<<"$out" && ok "without the variable nothing is reported and nothing is said" || no "no variable (rc=$rc): $out"
: > "$rep"; SUITE_SKIPS=$rep R --plan >/dev/null; [ ! -s "$rep" ] && ok "--plan runs nothing and writes no end" || no "plan: $(cat "$rep")"
printf '#!/bin/sh\necho started > "%s"\nsleep 60\n' "$T/started" > "$S/tests/test_b.sh"
: > "$rep"; (cd "$S" && SUITE_SKIPS=$rep exec bash tests/run.sh -j 2 --only 'test_b\.' >/dev/null 2>&1) & p=$!
wait_until '[ -s "$T/started" ]' 30; kill "$p"; wait "$p"; rc=$?
[ "$rc" = 130 ] && ! grep -qx end "$rep" && ok "a run that is cut off writes no end" || no "cut off (rc=$rc): $(cat "$rep")"
out=$(SUITE_SKIPS=$T/none/report R -j 1 --only 'test_a\.'); rc=$?
[ "$rc" = 0 ] && grep -qF "the skip report $T/none/report could not be written" <<<"$out" && grep -q '(passed)$' <<<"$out" && ok "a report that cannot be written is said and does not change the result" || no "unwritable (rc=$rc): $out"

# PATH holds only what these start: no groff, zsh, fish, shellcheck or ssh-keygen
mkdir "$T/bin"; for t in python3 sh bash git locale; do ln -s "$(command -v "$t")" "$T/bin/$t"; done
hook() { # FILE ARGS...: the report in $rep, the log in $T/log
  : > "$rep"; env PATH="$T/bin" SUITE_SKIPS="$rep" python3 "tests/$1" "${@:2}" >"$T/log" 2>&1; rc=$?
  n=$(sed -n 's/^OK (skipped=\([0-9]*\))$/\1/p' "$T/log")
  [ "$rc" = 0 ] && [ "${n:-0}" -gt 0 ] && [ "$(wc -l < "$rep")" = "$n" ] && ok "$1: the report has as many lines as unittest says it skipped ($n)" || no "$1 (rc=$rc, count ${n:-none}): $(cat "$rep" "$T/log")"
}
hook test_help.py Shells.test_zsh Shells.test_fish Render.test_man_page_is_current Render.test_man_page_lints
grep -qxF "__main__.Render.test_man_page_lints${TAB}groff is not installed" "$rep" && ok "without groff the check of the manual page is reported as skipped" || no "groff: $(cat "$rep")"
hook test_ci.py Lint
hook test_check_record_verifier.py Golden

exit $fail

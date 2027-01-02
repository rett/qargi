#!/usr/bin/env bash
# tests/run.sh and tests/suite.txt, mostly on a scratch copy with small steps of its own. Run: tests/test_runner.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh

# --plan runs nothing, so it checks the real manifest's inventory alone
out=$(bash tests/run.sh --plan 2>&1); rc=$?
[ "$rc" = 0 ] && ok "the real inventory is complete: every tests/test_* is in tests/suite.txt and every listed file exists" || no "real inventory: rc=$rc $out"
out=$(bash tests/run.sh --only '^no step has this command$' 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'no step selected' <<<"$out" && grep -q '^total: [0-9]*s (FAILED)$' <<<"$out" && ok "a selection of no step on the real manifest exits 1, names it, and the last line is the total (FAILED)" || no "real, nothing selected: rc=$rc $out"

S=$T/s; mkdir -p "$S/tests"; cp tests/run.sh "$S/tests/run.sh"
for n in a1 a2 a3 a4 a5 a6; do printf '#!/bin/sh\necho "ok   step %s"\n' "$n" > "$S/tests/test_$n.sh"; done
printf '#!/bin/sh\necho "FAIL boom"\necho "kept on stderr" >&2\nexit 1\n' > "$S/tests/test_bad.sh"
base() {
  cat <<'EOF'
# scratch manifest
serial | serial | 60 | 2 | sh tests/test_a6.sh
fast | par | 60 | 9 | sh tests/test_a1.sh | lib/a.sh
fast | par | 60 | 8 | sh tests/test_a2.sh
full | par | 60 | 7 | sh tests/test_a3.sh
fast | par | 60 | 3 | sh tests/test_a4.sh
full | par | 60 | 2 | sh tests/test_a5.sh
fast | par | 60 | 5 | sh tests/test_bad.sh
EOF
}
base | sed 's/^serial | serial/full | serial/' > "$S/tests/suite.txt"
R() { (cd "$S" && bash tests/run.sh "$@" 2>&1); }
steps() { grep -E '^== ' <<<"$1" | grep -v '^== summary' | sed 's/^== //'; }

out=$(R -j 1 --keep-going); rc=$?
[ "$rc" = 1 ] && grep -q '^FAILED: sh tests/test_bad.sh$' <<<"$out" && grep -q '^total: [0-9]*s (FAILED)$' <<<"$out" && ok "a failing step: FAILED line, total line FAILED, exit 1" || no "failing: rc=$rc $out"
grep -q '^kept on stderr$' <<<"$out" && grep -q '^exit status 1, [1-9][0-9]* bytes of output$' <<<"$out" && ok "a failing step's block carries what it wrote to standard error, and its exit status" || no "stderr: $out"
grep -q '^FAIL boom$' <<<"$out" && grep -q '^   ([0-9]*s)$' <<<"$out" && ok "its FAIL line and its seconds are in its block" || no "block: $out"
[ "$(steps "$out" | tr '\n' ' ')" = "sh tests/test_a1.sh sh tests/test_a2.sh sh tests/test_a3.sh sh tests/test_a4.sh sh tests/test_a5.sh sh tests/test_bad.sh sh tests/test_a6.sh " ] \
  && ok "-j 1 runs the steps in the manifest's order (the serial step last)" || no "order: $(steps "$out" | tr '\n' ' ')"
grep -qE '^== summary: 7 of 7 steps; -j 1 \(nproc [0-9?]+, load .*\), tier all, only none, shard none, shuffle seed none, repeat 1$' <<<"$out" && ok "the summary records the mode, the load and nproc" || no "summary: $out"
grep -q '^slowest:$' <<<"$out" && grep -q '^failed steps (1):$' <<<"$out" && ok "the summary lists the failed steps and the slowest" || no "summary lists: $out"

j1=$(steps "$(R -j 1 --keep-going)" | sort | tr '\n' ' '); fl1=$(R -j 1 --keep-going | grep '^FAILED' | sort | tr '\n' ' ')
j4=$(steps "$(R -j 4 --keep-going)" | sort | tr '\n' ' '); fl4=$(R -j 4 --keep-going | grep '^FAILED' | sort | tr '\n' ' ')
[ "$j1" = "$j4" ] && [ "$fl1" = "$fl4" ] && ok "-j 4 runs the same steps and fails the same ones as -j 1" || no "j1/j4: $j1 // $j4 // $fl1 // $fl4"
o4=$(R -j 4 --keep-going); [ "$(steps "$o4" | tail -1)" = "sh tests/test_a6.sh" ] && ok "the serial step runs after the pool" || no "serial last: $(steps "$o4")"

out=$(R -j 2 --tier fast)
[ "$(steps "$out" | sort | tr '\n' ' ')" = "sh tests/test_a1.sh sh tests/test_a2.sh sh tests/test_a4.sh sh tests/test_bad.sh " ] && grep -q 'of 7 steps' <<<"$out" && ok "--tier fast runs the fast steps only" || no "tier: $(steps "$out")"
out=$(R -j 2 --only 'a[35]|test_a6'); [ "$(steps "$out" | head -2 | sort | tr '\n' ' ')" = "sh tests/test_a3.sh sh tests/test_a5.sh " ] && [ "$(steps "$out" | tail -1)" = "sh tests/test_a6.sh" ] && ok "--only runs the matching steps, the serial one last" || no "only: $(steps "$out")"
out=$(R --only 'a[1-2]' -j 1); [ "$(steps "$out" | tr '\n' ' ')" = "sh tests/test_a1.sh sh tests/test_a2.sh " ] && ok "--only with -j 1 keeps the manifest's order" || no "only j1: $(steps "$out")"

out=$(R -j 2 --only 'matches no command at all'); rc=$?
[ "$rc" = 1 ] && grep -q 'no step selected' <<<"$out" && grep -q '^FAILED: no step selected$' <<<"$out" && grep -q '^total: [0-9]*s (FAILED)$' <<<"$out" && ok "an --only that matches no step exits 1 and says no step selected" || no "unmatched only: rc=$rc $out"
out=$(R -j 1 --only 'test_a1\.sh' --shard 2/2); rc=$?
[ "$rc" = 1 ] && grep -q 'no step selected' <<<"$out" && grep -q ' 2/2=0s(0 steps)$' <<<"$(grep '^shard plan' <<<"$out")" && ok "a shard that holds 0 steps exits 1 and says no step selected" || no "empty shard: rc=$rc $out"
out=$(R --only 'matches no command at all' --plan); rc=$?
[ "$rc" = 0 ] && ! grep -q 'no step selected' <<<"$out" && ok "--plan with an empty selection prints and exits 0" || no "plan, nothing selected: rc=$rc $out"
out=$(R -j 1 --only 'test_a1\.sh'); rc=$?
[ "$rc" = 0 ] && ! grep -q 'no step selected' <<<"$out" && ok "a selection of one step passes" || no "one step: rc=$rc $out"

s1=$(steps "$(R -j 1 --keep-going --shard 1/2)" | sort); s2=$(steps "$(R -j 1 --keep-going --shard 2/2)" | sort); all=$(steps "$(R -j 1 --keep-going)" | sort)
[ "$(printf '%s\n%s\n' "$s1" "$s2" | sort)" = "$all" ] && [ -z "$(comm -12 <(echo "$s1") <(echo "$s2"))" ] && ok "--shard 1/2 and 2/2 together run every step, none twice" || no "shards: [$s1] [$s2] [$all]"
out=$(R -j 1 --shard 1/2)
grep -q '^shard plan (planned seconds): 1/2=[0-9]*s([0-9]* steps) 2/2=[0-9]*s([0-9]* steps)$' <<<"$out" && ok "the plan of every shard is printed" || no "plan: $out"
p=$(sed -n 's/^shard plan.* 1\/2=\([0-9]*\)s.* 2\/2=\([0-9]*\)s.*/\1 \2/p' <<<"$out"); set -- $p
d=$(( $1 > $2 ? $1 - $2 : $2 - $1 )); [ "$d" -le 9 ] && ok "and the two parts are balanced (planned $1 s and $2 s)" || no "balance: $p"
printf '4 sh tests/test_a2.sh\n1 sh tests/test_a1.sh\n' > "$T/durs"
# a5 has the smallest budget and the longest recorded duration
for n in a1 a2 a3 a4 a5; do printf '#!/bin/sh\necho %s >> "%s/order"\nsleep 0.3\n' "$n" "$S" > "$S/tests/test_$n.sh"; done
rm -f "$S/order"; R -j 2 --only 'a[1-5]' >/dev/null; [ "$(head -2 "$S/order" | sort | tr '\n' ' ')" = "a1 a2 " ] && ok "without recorded durations the largest budgets start first" || no "order by budget: $(cat "$S/order")"
printf '900 sh tests/test_a5.sh\n800 sh tests/test_a4.sh\n' > "$S/tests/durations.txt"
rm -f "$S/order"; R -j 2 --only 'a[1-5]' >/dev/null; [ "$(head -2 "$S/order" | sort | tr '\n' ' ')" = "a4 a5 " ] && [ "$(sort "$S/order" | tr '\n' ' ')" = "a1 a2 a3 a4 a5 " ] \
  && ok "the steps with the longest recorded duration start first, and every step runs once" || no "order by duration: $(cat "$S/order")"
R --plan --only 'a[1-5]' | grep -qx '2 sh tests/test_a5.sh' && ok "the plan does not read them" || no "plan: $(R --plan --only 'a[1-5]')"
rm -f "$S/tests/durations.txt"
for n in a1 a2 a3 a4 a5; do printf '#!/bin/sh\necho "ok   step %s"\n' "$n" > "$S/tests/test_$n.sh"; done
out=$(R -j 1 --shard 1/2 --durations "$T/durs"); grep -q ' 1/2=[0-9]*s' <<<"$out" && ok "--durations is read (a step with no duration counts as its budget)" || no "durations: $out"
out=$(R -j 1 --keep-going --save-durations "$T/saved" >/dev/null; cat "$T/saved"); [ "$(wc -l <<<"$out")" = 7 ] && grep -q '^[0-9]* sh tests/test_a1.sh$' <<<"$out" && ok "--save-durations writes seconds and command" || no "save: $out"

cat > "$T/cov.txt" <<'XEOF'
fast | par | 60 | 1 | sh tests/test_a1.sh | lib/a.sh
full | par | 60 | 1 | sh tests/test_a2.sh | lib/b*.sh docs/*
full | par | 60 | 1 | sh tests/test_a3.sh | lib/c.sh
full | par | 60 | 1 | sh tests/test_a4.sh
full | par | 60 | 1 | sh tests/test_a5.sh
full | par | 60 | 1 | sh tests/test_a6.sh | lib/zzz
full | par | 60 | 1 | sh tests/test_bad.sh
XEOF
printf 'lib/bx.sh\nREADME.md\ntests/test_a5.sh\n' > "$T/changed"
plan() { (cd "$S" && bash tests/run.sh --manifest "$T/cov.txt" --plan "$@" 2>&1 | sed 's/^[0-9]* //' | sort | tr '\n' ' '); }
[ "$(plan --tier fast)" = "sh tests/test_a1.sh " ] && ok "--tier fast alone selects the fast steps" || no "fast plan: $(plan --tier fast)"
[ "$(plan --tier fast --changed-files "$T/changed")" = "sh tests/test_a1.sh sh tests/test_a2.sh sh tests/test_a5.sh " ] && ok "--changed-files adds a step by its covers glob (lib/b*.sh) and one whose command names the changed file, and not one without covers" || no "changed plan: $(plan --tier fast --changed-files "$T/changed")"
printf 'docs/x/y.md\n' > "$T/changed2"
[ "$(plan --tier fast --changed-files "$T/changed2")" = "sh tests/test_a1.sh sh tests/test_a2.sh " ] && ok "a glob's * crosses a directory (docs/*)" || no "glob: $(plan --tier fast --changed-files "$T/changed2")"
: > "$T/changed3"
[ "$(plan --tier fast --changed-files "$T/changed3")" = "sh tests/test_a1.sh " ] && ok "no changed file adds nothing" || no "empty: $(plan --tier fast --changed-files "$T/changed3")"
out=$(R -j 1 --tier fast --changed-files "$T/changed" --manifest "$T/cov.txt" --only 'test_a[25]'); grep -q '^== summary: 2 of 7 steps, 3 changed files;' <<<"$out" && grep -q '^== sh tests/test_a5.sh$' <<<"$out" && ok "a selected step runs, and the summary counts the changed files" || no "changed run: $out"
G=$T/g; mkdir -p "$G/tests"; cp tests/run.sh "$G/tests/"; cp "$S"/tests/test_a*.sh "$S/tests/test_bad.sh" "$G/tests/"; cp "$T/cov.txt" "$G/tests/suite.txt"
git -C "$G" init -q -b main && git -C "$G" add -A && git -C "$G" -c user.name=t -c user.email=t@example.invalid commit -q -m base && git -C "$G" tag base
mkdir -p "$G/lib"; echo x > "$G/lib/c.sh"; git -C "$G" add -A && git -C "$G" -c user.name=t -c user.email=t@example.invalid commit -q -m change
out=$(cd "$G" && bash tests/run.sh --tier fast --changed-from base --plan 2>&1 | sed 's/^[0-9]* //' | sort | tr '\n' ' ')
[ "$out" = "sh tests/test_a1.sh sh tests/test_a3.sh " ] && ok "--changed-from REF reads the files changed since REF from git" || no "changed-from: $out"
out=$(cd "$G" && bash tests/run.sh --tier fast --changed-from nosuchref --plan 2>&1); rc=$?
[ "$rc" = 2 ] && ok "--changed-from with an unknown revision is a usage error" || no "changed-from bad: rc=$rc $out"
out=$(cd "$G" && bash tests/run.sh --tier fast --changed-from nosuchref 2>&1); rc=$?
[ "$rc" = 2 ] && grep -q 'no such revision: nosuchref' <<<"$out" && ! grep -q '^== summary' <<<"$out" && ok "--changed-from with a revision that does not exist exits 2 without running a step" || no "changed-from missing, run: rc=$rc $out"
# a revision that exists but whose REF...HEAD diff fails (no common ancestor)
git -C "$G" checkout -q --orphan unrelated && git -C "$G" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m other
out=$(cd "$G" && bash tests/run.sh --tier fast --changed-from main 2>&1); rc=$?
[ "$rc" = 2 ] && grep -q '^tests/run.sh: --changed-from: git diff main...HEAD failed: ' <<<"$out" && ! grep -q '^== summary' <<<"$out" && ok "--changed-from whose git diff fails exits 2 and says so (the selection is not silently empty)" || no "changed-from diff fails: rc=$rc $out"
out=$(cd "$G" && bash tests/run.sh --tier fast --changed-from main --plan 2>&1); rc=$?
[ "$rc" = 2 ] && ok "and so does --plan" || no "changed-from diff fails, plan: rc=$rc $out"
git -C "$G" checkout -q main
out=$(R -j 1 --shard 1/2 --only 'test_a[12]\.sh'); grep -qE '^shard 1/2: planned [0-9]+s, the steps took [0-9]+s together$' <<<"$out" && ok "a shard's summary says what was planned and what the steps took" || no "shard line: $out"

# PH: a1 and bad in phase 1, a2 covers lib/b.sh, a3 covers nothing, a6 is serial; PS has the failing step, PG does not
PS=$T/ps; PG=$T/pg; mkdir -p "$PS/tests" "$PG/tests"; cp tests/run.sh "$PS/tests/"; cp tests/run.sh "$PG/tests/"
cp "$S"/tests/test_a[1236].sh "$S/tests/test_bad.sh" "$PS/tests/"; cp "$S"/tests/test_a[1236].sh "$PG/tests/"
PH=$T/ph.txt; GR=$T/green.txt; BADP2=$T/badp2.txt
RS() { (cd "$PS" && bash tests/run.sh "$@" 2>&1); }
RG() { (cd "$PG" && bash tests/run.sh "$@" 2>&1); }
cat > "$PH" <<'XEOF'
full | serial | 60 | 2 | sh tests/test_a6.sh
full | par | 60 | 40 | sh tests/test_a3.sh
full | par | 60 | 40 | sh tests/test_a2.sh | lib/b.sh
fast | par | 60 | 5 | sh tests/test_bad.sh
fast | par | 60 | 30 | sh tests/test_a1.sh
XEOF
grep -v test_bad "$PH" > "$GR"; sed 's/| 5 | sh tests\/test_bad.sh/| 40 | sh tests\/test_bad.sh | lib\/b.sh/' "$PH" > "$BADP2"
printf 'lib/b.sh\n' > "$T/bchanged"
out=$(RS -j 1 --manifest "$PH" --changed-files "$T/bchanged"); rc=$?
[ "$rc" = 1 ] && [ "$(steps "$out" | sort | tr '\n' ' ')" = "sh tests/test_a1.sh sh tests/test_bad.sh " ] && grep -q '^FAILED: sh tests/test_bad.sh$' <<<"$out" && grep -q '^total: [0-9]*s (FAILED)$' <<<"$out" \
  && ok "a failed step of phase 1 ends the run after phase 1 with exit 1: no step of a later phase starts" || no "phase 1 stop rc=$rc: $out"
grep -qx -- '-- phase 1 failed, so the run stops: not run phase 2 (1 step), phase 3 (2 steps); --keep-going runs every phase' <<<"$out" && grep -qx 'not run, after phase 1 failed: phase 2 (1 step), phase 3 (2 steps)' <<<"$out" \
  && ok "it names the phases it did not start and their steps, at the stop and in the summary" || no "phase 1 stop lines: $out"
grep -qx 'phases: 1 2 parallel steps budgeted at 30 s or less; 2 1 other step that covers the 1 file of --changed-files; 3 2 other steps, the serial ones last' <<<"$out" && grep -qx -- '-- phase 1 of 3: 2 parallel steps budgeted at 30 s or less' <<<"$out" \
  && ok "the run says what each phase holds (a budget of 30 s is phase 1), and when a phase starts" || no "phases line: $out"
out=$(SUITE_SKIPS=$T/ph.skips RS -j 1 --manifest "$PH" --changed-files "$T/bchanged"); rc=$?
[ "$rc" = 1 ] && [ "$(cat "$T/ph.skips")" = "$(printf 'sh tests/test_a2.sh\tnot run: phase 2 was not started (phase 1 failed)\nsh tests/test_a3.sh\tnot run: phase 3 was not started (phase 1 failed)\nsh tests/test_a6.sh\tnot run: phase 3 was not started (phase 1 failed)\nend')" ] \
  && ok "the skip report has a line for each step of a phase not started, then end" || no "phase skips rc=$rc: $(cat "$T/ph.skips") // $out"
cp "$T/ph.skips" "$T/ph1.skips"; rm -f "$T/ph.skips"
out=$(SUITE_SKIPS=$T/ph.skips RS -j 1 --manifest "$PH" --changed-files "$T/bchanged" --repeat 2); rc=$?
[ "$rc" = 1 ] && [ "$(grep -c '^== sh tests/test_bad.sh' <<<"$out")" = 2 ] && cmp -s "$T/ph.skips" "$T/ph1.skips" \
  && ok "with --repeat 2 the skip report of a stopped run has one line for each step not started, as without it" || no "repeat skips rc=$rc: $(cat "$T/ph.skips") // $out"
out=$(RS -j 1 --manifest "$PH" --changed-files "$T/bchanged" --keep-going); rc=$?
[ "$rc" = 1 ] && [ "$(steps "$out" | tr '\n' ' ')" = "sh tests/test_bad.sh sh tests/test_a1.sh sh tests/test_a2.sh sh tests/test_a3.sh sh tests/test_a6.sh " ] && ! grep -q 'not run' <<<"$out" \
  && ok "--keep-going runs every phase after the failed one, in phase order (-j 1: the manifest's order within a phase), and exits 1" || no "keep going rc=$rc: $(steps "$out" | tr '\n' ' ') $out"
out=$(RS -j 1 --manifest "$BADP2" --changed-files "$T/bchanged"); rc=$?
[ "$rc" = 1 ] && [ "$(steps "$out" | head -1)" = "sh tests/test_a1.sh" ] && [ "$(steps "$out" | sort | tr '\n' ' ')" = "sh tests/test_a1.sh sh tests/test_a2.sh sh tests/test_bad.sh " ] && grep -qx -- '-- phase 2 failed, so the run stops: not run phase 3 (2 steps); --keep-going runs every phase' <<<"$out" \
  && ok "a failed step of phase 2 ends the run when phase 2 has ended (its other steps run): phase 3 does not start" || no "phase 2 stop rc=$rc: $out"
# PO: bad (phase 1) ends once a2 (phase 2) has started, and a2 once the run has printed the block of bad
PO=$T/po; mkdir -p "$PO/tests"; cp tests/run.sh "$PO/tests/"; cp "$S"/tests/test_a[346].sh "$PO/tests/"
until_there() { printf 'for _ in $(seq 600); do %s && break; sleep 0.05; done\n' "$1"; }
for end in 1 0; do
  rm -f "$PO/a2.started"
  { echo '#!/bin/sh'; until_there "[ -e '$PO/a2.started' ]"; echo "[ -e '$PO/a2.started' ] && exit $end; exit 9"; } > "$PO/tests/test_bad.sh"
  { echo '#!/bin/sh'; echo ": > '$PO/a2.started'"; until_there "grep -q '^== sh tests/test_bad.sh' '$PO/out'"; } > "$PO/tests/test_a2.sh"
  cat > "$PO/tests/suite.txt" <<'XEOF'
full | serial | 60 | 2 | sh tests/test_a6.sh
full | par | 60 | 40 | sh tests/test_a3.sh
full | par | 60 | 40 | sh tests/test_a2.sh | lib/b.sh
full | par | 60 | 39 | sh tests/test_a4.sh | lib/b.sh
fast | par | 60 | 5 | sh tests/test_bad.sh
XEOF
  (cd "$PO" && SUITE_SKIPS=$PO/skips.$end bash tests/run.sh -j 2 --changed-files "$T/bchanged" > "$PO/out" 2>&1); rc=$?; out=$(cat "$PO/out")
  if [ "$end" = 0 ]; then
    [ "$rc" = 0 ] && [ "$(steps "$out" | head -1)" = "sh tests/test_bad.sh" ] && [ "$(steps "$out" | wc -l)" = 5 ] && [ "$(steps "$out" | tail -1)" = "sh tests/test_a6.sh" ] && [ "$(cat "$PO/skips.0")" = end ] \
      && ok "a step of phase 2 takes the free slot while the last step of phase 1 still runs; every step runs, the serial one last" || no "overlap rc=$rc: $out"
  else
    [ "$rc" = 1 ] && [ "$(steps "$out" | sort | tr '\n' ' ')" = "sh tests/test_a2.sh sh tests/test_bad.sh " ] && grep -qx -- '-- phase 1 failed, so the run stops: not run phase 2 (1 of 2 steps), phase 3 (2 steps); --keep-going runs every phase' <<<"$out" \
      && grep -qx 'not run, after phase 1 failed: phase 2 (1 of 2 steps), phase 3 (2 steps)' <<<"$out" && ok "when it fails, the step of phase 2 that had started ends, no other starts, and the run says how many of phase 2 did not run" || no "overlap, failed rc=$rc: $out"
    [ "$(cat "$PO/skips.1")" = "$(printf 'sh tests/test_a4.sh\tnot run: phase 2 was stopped before it (phase 1 failed)\nsh tests/test_a3.sh\tnot run: phase 3 was not started (phase 1 failed)\nsh tests/test_a6.sh\tnot run: phase 3 was not started (phase 1 failed)\nend')" ] \
      && ok "and the skip report names each step that did not run" || no "overlap skips: $(cat "$PO/skips.1")"
  fi
done
out=$(RG -j 1 --manifest "$GR"); rc=$?
[ "$rc" = 0 ] && [ "$(steps "$out" | tr '\n' ' ')" = "sh tests/test_a1.sh sh tests/test_a3.sh sh tests/test_a2.sh sh tests/test_a6.sh " ] && grep -q '; 2 none: no develop or origin/develop to compare the tree with, so the steps that cover the change run in phase 3; 3 3 other steps, the serial ones last$' <<<"$out" \
  && ! grep -q '^-- phase 2' <<<"$out" && ok "with no develop to compare with (no git repository) phase 2 is empty, says so, and its steps run in phase 3" || no "no ref rc=$rc: $out"
grep -v test_a6 "$GR" > "$T/inv.txt"; out=$(RG -j 1 --manifest "$T/inv.txt"); rc=$?
[ "$rc" = 1 ] && grep -q '^FAILED: inventory$' <<<"$out" && [ "$(steps "$out" | grep -v '^inventory' | tr '\n' ' ')" = "sh tests/test_a1.sh " ] && grep -qx -- '-- phase 1 failed (the failed inventory counts in it, the first phase that has steps), so the run stops: not run phase 3 (2 steps); --keep-going runs every phase' <<<"$out" \
  && ok "a failed inventory counts as a failure of phase 1: phase 1 runs, the run stops after it" || no "inventory stop rc=$rc: $out"

grep -v 'test_a[16]' "$GR" > "$T/inv2.txt"; out=$(RG -j 1 --manifest "$T/inv2.txt" --changed-files "$T/bchanged"); rc=$?
[ "$rc" = 1 ] && grep -q '^FAILED: inventory$' <<<"$out" && [ "$(steps "$out" | grep -v '^inventory' | tr '\n' ' ')" = "sh tests/test_a2.sh " ] && ! grep -q '^-- phase 1' <<<"$out" \
  && grep -qx -- '-- phase 2 failed (the failed inventory counts in it, the first phase that has steps), so the run stops: not run phase 3 (1 step); --keep-going runs every phase' <<<"$out" \
  && ok "with phase 1 empty a failed inventory counts in phase 2: phase 2 runs, the stop line says why, phase 3 does not start" || no "inventory stop, phase 1 empty rc=$rc: $out"

for sel in "" "--tier fast" "--shard 1/3" "--shard 2/3" "--shard 3/3" "--tier fast --changed-files $T/bchanged"; do
  # shellcheck disable=SC2086
  want=$(RG --manifest "$GR" --plan $sel | grep -v '^shard plan' | sed 's/^[0-9]* //' | sort); got=$(steps "$(RG -j 2 --manifest "$GR" $sel)" | sort)
  [ -n "$want" ] && [ "$want" = "$got" ] && ok "a green run (${sel:-the whole run}) runs exactly the steps --plan selects" || no "green set ${sel:-all}: [$want] [$got]"
done

G2=$T/g2; mkdir -p "$G2/tests" "$G2/lib"; cp tests/run.sh "$G2/tests/"; cp "$PG"/tests/test_a*.sh "$G2/tests/"; cp "$GR" "$G2/tests/suite.txt"
git -C "$G2" init -q -b main && git -C "$G2" add -A && git -C "$G2" -c user.name=t -c user.email=t@example.invalid commit -q -m base && git -C "$G2" branch develop
echo x > "$G2/lib/b.sh"
g2() { (cd "$G2" && bash tests/run.sh -j 1 2>&1); }
out=$(g2); [ "$(steps "$out" | tr '\n' ' ')" = "sh tests/test_a1.sh sh tests/test_a2.sh sh tests/test_a3.sh sh tests/test_a6.sh " ] && grep -q '; 2 1 other step that covers the 1 file changed since develop (merge base [0-9a-f]\{12\}); ' <<<"$out" \
  && ok "phase 2 runs a step that covers a file new since develop, before phase 3" || no "g2 develop: $out"
git -C "$G2" add -A && git -C "$G2" -c user.name=t -c user.email=t@example.invalid commit -q -m b && git -C "$G2" update-ref refs/remotes/origin/develop develop && git -C "$G2" branch -D -q develop
out=$(g2); [ "$(steps "$out" | sed -n 2p)" = "sh tests/test_a2.sh" ] && grep -q '1 other step that covers the 1 file changed since origin/develop (merge base' <<<"$out" && ok "without develop it compares with origin/develop, a committed change too" || no "g2 origin: $out"
git -C "$G2" update-ref refs/remotes/origin/develop HEAD
out=$(g2); [ "$(steps "$out" | sed -n 2p)" = "sh tests/test_a3.sh" ] && grep -q '; 2 0 other steps that cover the 0 files changed since origin/develop' <<<"$out" && ok "a tree equal to develop has an empty phase 2" || no "g2 none: $out"

a=$(steps "$(R -j 1 --keep-going --shuffle 5)" | tr '\n' ' '); b=$(steps "$(R -j 1 --keep-going --shuffle 5)" | tr '\n' ' '); c=$(steps "$(R -j 1 --keep-going --shuffle 6)" | tr '\n' ' ')
[ "$a" = "$b" ] && [ "$a" != "$c" ] && ok "--shuffle SEED: the same seed, the same order; another seed, another" || no "shuffle: $a // $b // $c"
[ "$(awk '{print $NF}' <<<"$a")" = "tests/test_a6.sh" ] && ok "the serial step is still last when shuffled" || no "shuffle serial: $a"
grep -q 'shuffle seed 5,' <<<"$(R -j 1 --shuffle 5)" && ok "the seed is in the summary" || no "seed in summary"
out=$(R -j 1 --only 'a1|a6' --repeat 3)
[ "$(grep -c '^== sh tests/test_a1.sh' <<<"$out")" = 3 ] && grep -q '^== sh tests/test_a1.sh (run 3 of 3)$' <<<"$out" && [ "$(steps "$out" | tail -3 | grep -c 'test_a6\.sh')" = 3 ] && ok "--repeat 3 runs each step three times, the serial ones last" || no "repeat: $out"

printf '#!/bin/sh\nsleep 3211\n' > "$S/tests/test_hang.sh"
printf '#!/bin/sh\nsleep 3217 </dev/null >/dev/null 2>&1 &\necho $! > "%s/leak.pid"\nexit 0\n' "$S" > "$S/tests/test_leak.sh"
printf '#!/bin/sh\nsleep 3\necho slow done\n' > "$S/tests/test_slow.sh"
printf '#!/bin/sh\nread -r x; echo "stdin: [$x]"\nls /proc/self/fd | tr "\\n" " "; echo\n' > "$S/tests/test_env.sh"
for n in a1 a2 a3 a4 a5 a6 bad hang leak slow env; do
  case $n in hang) t=2;; *) t=60;; esac
  echo "full | par | $t | 1 | sh tests/test_$n.sh"
done > "$S/tests/suite.txt"
t=$SECONDS; out=$(R -j 4 --only 'hang|env'); took=$((SECONDS - t))
grep -q '^TIMEOUT: sh tests/test_hang.sh was stopped after 2s$' <<<"$out" && grep -q '^FAILED: sh tests/test_hang.sh$' <<<"$out" && grep -q '^log: .*qargi-suite-logs' <<<"$out" && ok "a step over its timeout is stopped, named TIMEOUT and FAILED, with its log path" || no "timeout: $out"
[ "$took" -le 12 ] && ok "and it was stopped on time (${took}s of a 30 s sleep)" || no "timeout took ${took}s"
grep -q '^stdin: \[\]$' <<<"$out" && ok "a step has no standard input" || no "stdin: $out"
grep -qE '^[0-9 ]*$' <<<"$(grep -A1 '^stdin' <<<"$out" | tail -1)" && [ "$(grep -A1 '^stdin' <<<"$out" | tail -1 | wc -w)" -le 4 ] && ok "and no open file but 0, 1, 2 (and the one ls reads with)" || no "fds: $(grep -A1 '^stdin' <<<"$out")"
out=$(R -j 2 --only 'leak'); if grep -q '^LEFT RUNNING after sh tests/test_leak.sh' <<<"$out" && grep -q 'sleep 3217' <<<"$out" && grep -q '^FAILED: sh tests/test_leak.sh$' <<<"$out"; then ok "a process left running by a step that passed fails it, and is killed"; else no "leak: $out"; fi
lp=$(cat "$S/leak.pid" 2>/dev/null); gone=no
for _ in $(seq 50); do { [ -n "$lp" ] && kill -0 "$lp" 2>/dev/null; } || { gone=yes; break; }; sleep 0.1; done   # hermetic: allow sleep (poll)
[ -n "$lp" ] && [ "$gone" = yes ] && ok "the leaked process is gone" || no "the leaked sleep (pid ${lp:-unknown}) is still running"

out=$(R -j 2 --only slow); grep -q 'WARN over budget: [0-9]*s, budget 1s' <<<"$out" && grep -q 'over 1.5x their budget (warning)' <<<"$out" && ! grep -q '^FAILED' <<<"$out" && grep -q '(passed)$' <<<"$out" && ok "over 1.5x its budget: a warning, the run passes" || no "budget warn: $out"
out=$(R -j 2 --only slow --enforce-budgets); rc=$?; [ "$rc" = 1 ] && grep -q '^OVER BUDGET: ' <<<"$out" && grep -q '^FAILED: sh tests/test_slow.sh$' <<<"$out" && ok "--enforce-budgets fails it" || no "enforce: rc=$rc $out"

cat > "$S/tests/test_long.sh" <<'EOF'
#!/bin/sh
i=0; while [ $i -lt 90 ]; do i=$((i + 1)); echo "noise Error $i"; done
echo "not ok K1: the reason"; echo "# its log"; seq 101 140
echo "  FAIL case two"; seq 201 240
echo "ERROR: test_three"; seq 301 340
printf 'FAIL wide %05000d\n' 0; seq 401 440
[ ! -e "$(dirname "$0")/many" ] || { i=0; while [ $i -lt 100 ]; do i=$((i + 1)); echo "FAIL many $i"; done; seq 501 540; }
exit 1
EOF
printf 'full | par | 60 | 1 | sh tests/test_long.sh\n' >> "$S/tests/suite.txt"
out=$(R -j 1 --only long); bad=''
for l in 'not ok K1: the reason' '# its log' 105 '  FAIL case two' 206 'ERROR: test_three' 306 440 'noise Error 10' --; do grep -qxe "$l" <<<"$out" || bad+=" [$l]"; done
for l in 120 220 320 410 'noise Error 60'; do ! grep -qxe "$l" <<<"$out" || bad+=" not [$l]"; done
[ -z "$bad" ] && grep -q '^FAIL wide 0* \[cut\]$' <<<"$out" && [ "$(grep -c 'not ok K1' <<<"$out")" = 1 ] \
  && ok "a failed step's block has each line that names a failure and the lines after it, from anywhere in the log, once; a long line is cut" || no "excerpt:$bad $out"
: > "$S/tests/many"; out=$(R -j 1 --only long); rm "$S/tests/many"
grep -qx 'not ok K1: the reason' <<<"$out" && [ "$(wc -l <<<"$out")" -le 260 ] && grep -qx '(44 more lines name a failure: see the log)' <<<"$out" \
  && ok "with many failures the block is within its limit and says how many it left out" || no "excerpt, many: $(wc -l <<<"$out") lines, $(grep 'more lines' <<<"$out")"

SIB=$TMPDIR/sibling; LEFT=$TMPDIR/leftover; mkdir "$SIB"
printf '#!/bin/sh\nrm -rf "%s"\nmkdir "%s"\necho "ok   dirs"\n' "$SIB" "$LEFT" > "$S/tests/test_dirs.sh"
printf '#!/bin/sh\n[ "$TMPDIR" != "%s" ] && [ -w "$TMPDIR" ] && echo "own tmpdir: ${TMPDIR##*/}"\n' "$TMPDIR" > "$S/tests/test_tmp.sh"
printf 'full | par | 60 | 1 | sh tests/test_dirs.sh\nfull | par | 60 | 1 | sh tests/test_tmp.sh\n' >> "$S/tests/suite.txt"
out=$(R -j 2 --only dirs); rc=$?
grep -q "^   WARN directories outside its own changed: removed $SIB, left $LEFT\$" <<<"$out" && grep -q "^directories outside a step's own changed (warning; the top level of $TMPDIR):\$" <<<"$out" \
  && grep -q "^  sh tests/test_dirs.sh: removed $SIB, left $LEFT\$" <<<"$out" && ok "a step that removes a directory it did not make at the top level of the suite's TMPDIR, or leaves one, is named with them in its block and in the summary" || no "dirs: $out"
[ "$rc" = 0 ] && ! grep -q '^FAILED' <<<"$out" && grep -q '(passed)$' <<<"$out" && [ ! -e "$SIB" ] && [ -d "$LEFT" ] && ok "it is a warning: the run passes (and the runner itself puts nothing back and removes nothing)" || no "dirs rc=$rc: $out"
out=$(R -j 2 --only 'tmp|a1'); rc=$?
[ "$rc" = 0 ] && grep -q '^own tmpdir: tmp-[0-9]*$' <<<"$out" && ! grep -q 'directories outside' <<<"$out" && ok "a step has a TMPDIR of its own under the runner's directory, and a step that changes nothing is not named" || no "own tmpdir rc=$rc: $out"
rmdir "$LEFT"; rm -f "$S/tests/test_dirs.sh" "$S/tests/test_tmp.sh"

printf 'full | par | 60 | 1 | sh tests/test_a1.sh\n' > "$S/tests/suite.txt"
out=$(R -j 2); rc=$?
[ "$rc" = 1 ] && grep -q '^tests/test_a2.sh is not listed in tests/suite.txt$' <<<"$out" && grep -q '^FAILED: inventory$' <<<"$out" && ok "a test file the manifest does not list fails the inventory" || no "unlisted: rc=$rc $out"
printf 'full | par | 60 | 1 | sh tests/test_a1.sh\nfull | par | 60 | 1 | sh tests/test_gone.sh\n' > "$S/tests/suite.txt"
for n in a2 a3 a4 a5 a6 bad hang leak slow env; do echo "full | par | 60 | 1 | sh tests/test_$n.sh" >> "$S/tests/suite.txt"; done
out=$(R -j 2 --only a1); rc=$?
[ "$rc" = 1 ] && grep -q 'lists tests/test_gone.sh, which does not exist' <<<"$out" && ok "a listed file that does not exist fails the inventory" || no "missing: rc=$rc $out"

cp -r tests "$T/real-tests"; mkdir -p "$T/real"; mv "$T/real-tests" "$T/real/tests"
mv "$T/real/tests/test_role.sh" "$T/real/tests/test_roles.sh"
out=$(cd "$T/real" && bash tests/run.sh --only '^no step has this command$' 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'tests/test_roles.sh is not listed' <<<"$out" && grep -q 'lists tests/test_role.sh, which does not exist' <<<"$out" && grep -q '^FAILED: inventory$' <<<"$out" && ok "renaming a listed test in a copy of tests/ fails the inventory (both sides)" || no "rename: rc=$rc $out"
printf 'fast | par | 60 | 1 | sh tests/test_a1.sh\nfull | par | 60 | 1 | sh tests/test_a1.sh\n' > "$S/tests/suite.txt"
out=$(R -j 2 --only '^$'); grep -q "lists 'sh tests/test_a1.sh' twice" <<<"$out" && ok "a step listed twice fails the inventory" || no "twice: $out"
printf 'fast | maybe | 60 | 1 | sh tests/test_a1.sh\nfast | par | x | 1 | sh tests/test_a1.sh\nsoon | par | 60 | 1 | sh tests/test_a1.sh\n' > "$S/tests/suite.txt"
out=$(R -j 2 --only '^$'); [ "$(grep -c 'suite.txt:[0-9]*: ' <<<"$out")" = 3 ] && ok "a line with a bad tier, mode or number is named by line" || no "bad lines: $out"

for a in "-j 0" "-j x" "--tier slow" "--shard 3/2" "--shard x" "--repeat 0" "--shuffle x" "--bogus" "--only" "--manifest /nonexistent"; do
  # shellcheck disable=SC2086
  (cd "$S" && bash tests/run.sh $a >/dev/null 2>&1); rc=$?
  [ "$rc" = 2 ] && ok "usage error exits 2: $a" || no "usage $a: rc=$rc"
done
exit $fail

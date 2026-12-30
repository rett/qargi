#!/usr/bin/env bash
# Declared gates (the project answer gates): the check at `project set`, `feature verify` running the feature tier in order and stopping at the
# first failure, `release verify` running the feature tier then the release tier, the run record listing each gate, test_command left alone when
# gates are declared and used exactly as before when they are not, and the CI job scan of `release verify` (a warning per job that matches no gate
# name, a note for a name that cannot be read, --strict refusing before anything runs).
# Run: tests/test_gates.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s"
R=$T/app; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
git -C "$R" checkout -q -b parked
P=$T/c/projects/app.json
$DA project template app | jq --arg p "$R" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "true"' > "$P"
F="$DA feature"; REL="$DA release"
LOG=$T/order
# a gate command that appends its name to the log and exits with the given status
g() { printf 'echo %s >> %s; exit %s' "$1" "$LOG" "${2:-0}"; }
setgates() { jq --argjson g "$1" '.gates = $g' "$P" > "$P.new" && mv "$P.new" "$P"; }   # the answer, written directly
gate() { jq -nc --arg n "$1" --arg c "$2" --arg t "$3" '{name:$n, command:$c, tier:$t}'; }
task() { # name: a task branch with one commit, cut from develop
  git -C "$R" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R" worktree remove --force "$w"; task_pass "$R" "agent/$1"
}
devfile() { # path content: a commit on develop that adds a file
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" develop
  mkdir -p "$(dirname "$w/$1")"; printf '%s\n' "$2" > "$w/$1"; git -C "$w" add -A; git -C "$w" commit -q -m "develop $1"
  git -C "$R" update-ref refs/heads/develop "$(git -C "$w" rev-parse HEAD)"; git -C "$R" worktree remove --force "$w"
}

# --- 1. the answer is checked when it is set
out=$($DA project set app gates '[{"name":"a","command":"true","tier":"feature"},{"name":"a","command":"true","tier":"release"}]' 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'gates\[1\].name: "a" is used twice' <<<"$out" && ! jq -e 'has("gates")' "$P" >/dev/null && ok "set refuses a repeated name, naming the entry, and changes nothing" || no "repeated name rc=$rc: $out"
for bad in '[{"name":"","command":"true","tier":"feature"}]@@gates\[0\].name' '[{"name":"a","command":"","tier":"feature"}]@@gates\[0\].command' \
           '[{"name":"a","command":"true","tier":"nightly"}]@@gates\[0\].tier' '[{"name":"a","command":[],"tier":"feature"}]@@gates\[0\].command' '{"name":"a"}@@gates: a list'; do
  out=$($DA project set app gates "${bad%%@@*}" 2>&1); rc=$?
  [ $rc != 0 ] && grep -q "${bad#*@@}" <<<"$out" && ok "set refuses ${bad%%@@*}" || no "bad gates $bad rc=$rc: $out"
done
setwords() { # VALUE: gates = VALUE with the token of its plan and the owner's words
  local t; t=$($DA project set app gates "$1" 2>/dev/null | sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p'); $DA project set app gates "$1" --plan "$t" --approved "yes" 2>&1
}
out=$(setwords '[{"name":"build","command":["make","build"],"tier":"feature"},{"name":"package","command":"make package","tier":"release"}]') \
  && jq -e '.gates | length == 2' "$P" >/dev/null && ok "set stores a list of gates (a command as a string or as a list of words)" || no "valid set: $out"
setwords '[]' >/dev/null && jq -e '.gates == []' "$P" >/dev/null && ok "an empty list is valid: no gate declared" || no "empty list"
$DA project validate app >/dev/null 2>&1 && ok "project validate accepts the file" || no "validate"
jq 'del(.gates)' "$P" > "$P.new" && mv "$P.new" "$P"

# --- 2. nothing declared: test_command runs, the record has no gates (as before)
$F start plain >/dev/null 2>&1; task p1; $F merge plain agent/p1 >/dev/null 2>&1
jq --arg c "$(g tc)" '.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"
: > "$LOG"
out=$($F verify plain 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^full suite: pass at ' <<<"$out" && [ "$(cat "$LOG")" = tc ] && ! grep -qE '(^|[^[:alnum:]])gates?([^[:alnum:]]|$)' <<<"$out" && ! jq -e 'has("gates")' "$T/s/releases/app-feature_plain.json" >/dev/null \
  && ok "without gates test_command runs and no gate is mentioned or recorded" || no "plain verify rc=$rc: $out"
out=$($F status plain 2>&1); ! grep -q 'gates:' <<<"$out" && ok "status shows no gates line" || no "plain status: $out"

# --- 3. feature verify runs the feature tier in order; test_command is not also run
setgates "[$(gate lint "$(g lint)" feature),$(gate unit "$(g unit)" feature),$(gate package "$(g package)" release)]"
$F start gt >/dev/null 2>&1; task g1; $F merge gt agent/g1 >/dev/null 2>&1
: > "$LOG"
out=$($F verify gt 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tr '\n' ' ' < "$LOG")" = "lint unit " ] && ok "the gates of tier feature ran in the order declared, the release gate and test_command did not" || no "feature gates rc=$rc log=$(cat "$LOG"): $out"
grep -q '^full suite: pass at ' <<<"$out" && grep -q '^== gate lint (feature): ' <<<"$out" && grep -q '^== gate unit: pass ' <<<"$out" && ok "the verdict line is unchanged and each gate is shown" || no "gate lines: $out"
grep -q '^note: the answer gates is declared, so ".*" (a test command of the answers) is not run' <<<"$out" && ok "a line says test_command is not run" || no "note: $out"
rec=$T/s/releases/app-feature_gt.json
jq -e '.result == "pass" and (.gates | map(.name + ":" + .result) == ["lint:pass","unit:pass"]) and (.command | startswith("gates: lint="))' "$rec" >/dev/null && ok "the record lists each gate's name and result" || no "record: $(cat "$rec")"
out=$($F status gt 2>&1); grep -q 'full suite: pass at this head' <<<"$out" && grep -qx '  gates: lint pass, unit pass' <<<"$out" && ok "status shows the gates" || no "status: $out"
out=$($F finish --without-review gt 2>&1); rc=$?
[ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && ok "the verified run lets feature finish make its plan" || no "finish plan rc=$rc: $out"
# the same gate under another command is another run
setgates "[$(gate lint "$(g lint2)" feature),$(gate unit "$(g unit)" feature)]"
out=$($F finish --without-review gt 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'no passing run' <<<"$out" && ok "a changed gate makes the earlier run stale" || no "stale finish rc=$rc: $out"

# --- 4. the first failure stops the run; the rest is not run
# the failing unit takes at least 1 s, so it reads 1 s or more; advice would need lint (one echo) to read 3 s, that is to take over 2 s
setgates "[$(gate lint "$(g lint)" feature),$(gate unit "sleep 1; $(g unit 1)" feature),$(gate slow "$(g slow)" feature)]"
: > "$LOG"
out=$($F verify gt 2>&1); rc=$?
[ $rc = 1 ] && [ "$(tr '\n' ' ' < "$LOG")" = "lint unit " ] && grep -q '^full suite: fail at ' <<<"$out" && ok "a failing gate stops the run with exit 1 and the fail verdict" || no "failing gate rc=$rc log=$(cat "$LOG"): $out"
grep -qx 'failing gate: unit' <<<"$out" && ok "the failing gate is named" || no "failing gate line: $out"
! grep -q '^advice: gate' <<<"$out" && ok "no advice on the order when no gate before the failed one took longer" || no "advice without a slower gate: $out"
jq -e '.result == "fail" and (.gates | map(.name + ":" + .result) == ["lint:pass","unit:fail","slow:not run"])' "$rec" >/dev/null && ok "the record has pass, fail and not run" || no "record: $(cat "$rec")"
$F status gt 2>&1 | grep -qx '  gates: lint pass, unit fail, slow not run' && ok "status shows them" || no "status after failure"
# a failed gate that ran after a slower gate of its tier: one advice line on the order, and nothing else changes. long reads 4 s or more and
# unit (one echo) 0 s or 1 s, so the margin (2 s more and twice as long) holds whatever the rounding
setgates "[$(gate long "sleep 4; $(g long)" feature),$(gate unit "$(g unit 1)" feature)]"
: > "$LOG"
out=$($F verify gt 2>&1); rc=$?
[ $rc = 1 ] && grep -q '^full suite: fail at ' <<<"$out" && grep -qx 'failing gate: unit' <<<"$out" \
  && grep -qE '^advice: gate unit \([01]s\) failed after gate long \([4-9]s\) of tier feature, which took longer: declare the gates cheapest first, since a run stops at the first failed gate$' <<<"$out" \
  && jq -e '.result == "fail" and (.gates | map(.name + ":" + .result) == ["long:pass","unit:fail"])' "$rec" >/dev/null \
  && ok "a gate that fails after a slower one: the report advises declaring the gates cheapest first; the verdict and the record are a fail as before" || no "order advice rc=$rc: $out"
# the margin, on logs of whole seconds and with no timing: advice only when an earlier gate of the tier took at least 2 s more and twice as long
eval "$(sed -n '/^gate_order_advice() {/,/^}/p' "$ROOT/lib/gitflow.sh")"
adv() { # EARLIER-SECONDS FAILED-SECONDS [EARLIER-TIER] -> the advice line, or nothing
  printf '== gate a (%s): x\n== gate a: pass (%ss)\n== gate b (feature): y\n== gate b: fail (%ss)\n' "${3:-feature}" "$1" "$2" > "$T/adv.log"
  gate_order_advice "$T/adv.log" b
}
bad=
for c in 1:0 2:1 3:2 5:3 9:8 0:0 2:0:release; do IFS=: read -r a b t <<<"$c"; [ -z "$(adv "$a" "$b" "$t")" ] || bad="$bad $c"; done
for c in 2:0 3:1 4:1 4:2 6:3 612:3; do IFS=: read -r a b t <<<"$c"; grep -qx "advice: gate b (${b}s) failed after gate a (${a}s) of tier feature, .*" <<<"$(adv "$a" "$b" "$t")" || bad="$bad +$c"; done
[ -z "$bad" ] && ok "the advice needs a margin of 2 s more and twice as long, in the same tier: 1 s before 0 s gives none" || no "advice margin:$bad"

# --- 5. a test command that is itself a gate runs once, as a gate; gates that are all release-tier leave a feature verify nothing to run
jq --arg c "$(g unit)" '.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"
setgates "[$(gate lint "$(g lint)" feature),$(gate unit "$(g unit)" feature)]"
out=$($F verify gt 2>&1); ! grep -q '^note: the answer gates is declared' <<<"$out" && [ "$(grep -c '^unit$' <<<"$(cat "$LOG")")" -ge 1 ] && ok "no note when test_command is the command of a gate" || no "same command: $out"
setgates "[$(gate package "$(g package)" release)]"
out=$($F verify gt 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'declares no gate of tier feature' <<<"$out" && ok "gates with none of the tier: a verify of nothing is refused" || no "no feature gate rc=$rc: $out"

# --- 6. release verify: the feature tier, then the release tier
setgates "[$(gate lint "$(g lint)" feature),$(gate package "$(g package)" release),$(gate unit "$(g unit)" feature)]"
: > "$LOG"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tr '\n' ' ' < "$LOG")" = "lint unit package " ] && ok "release verify ran the feature gates, then the release gates" || no "release gates rc=$rc log=$(cat "$LOG"): $out"
grep -q '^full suite: pass at ' <<<"$out" && ok "with the same verdict line" || no "release verdict: $out"
rrec=$T/s/releases/app-develop.json
jq -e '.gates | map(.name + ":" + .tier) == ["lint:feature","unit:feature","package:release"]' "$rrec" >/dev/null && ok "its record lists the gates in the order they ran" || no "release record: $(cat "$rrec")"
out=$($REL status 0.9.0 2>&1); grep -qx '  gates: lint pass, unit pass, package pass' <<<"$out" && ok "release status shows them" || no "release status: $out"
setgates "[$(gate lint "sleep 2; $(g lint)" feature),$(gate package "$(g package 1)" release),$(gate late "$(g late)" release)]"
: > "$LOG"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 1 ] && [ "$(tr '\n' ' ' < "$LOG")" = "lint package " ] && grep -q '^full suite: fail at ' <<<"$out" && ok "a failing release gate stops the release run" || no "release failure rc=$rc: $out"
! grep -q '^advice: gate' <<<"$out" && ok "a release gate that fails after a slower feature gate gets no advice: the tiers run in a fixed order" || no "advice across tiers: $out"
setgates "[$(gate lint "$(g lint)" feature)]"
$F verify gt >/dev/null 2>&1
fc=$(jq -r .command "$rec"); $REL verify 0.9.0 >/dev/null 2>&1; rc_=$(jq -r .command "$rrec")
[ "$fc" = "$rc_" ] && ok "with no release gate the two runs have one identity" || no "identities differ: $fc / $rc_"

# --- 6b. two verifies at once keep their own gate results (the results are kept per run, as the log is)
$F start gt2 >/dev/null 2>&1; task g2; $F merge gt2 agent/g2 >/dev/null 2>&1
setgates "[$(gate lint 'sleep 1' feature),$(gate unit 'sleep 1' feature)]"
$F verify gt >/dev/null 2>&1 & p1=$!
$F verify gt2 >/dev/null 2>&1 & p2=$!
wait "$p1" "$p2"
want='["lint:pass","unit:pass"]'
jq -e --argjson w "$want" '.result == "pass" and (.gates | map(.name + ":" + .result) == $w)' "$rec" >/dev/null && jq -e --argjson w "$want" '.result == "pass" and (.gates | map(.name + ":" + .result) == $w)' "$T/s/releases/app-feature_gt2.json" >/dev/null \
  && ok "two verifies at once: each record lists its own gates once, in order" || no "overlapping verifies: $(jq -c .gates "$rec") / $(jq -c .gates "$T/s/releases/app-feature_gt2.json")"
[ -f "$T/s/suite-logs/app.feature-gt.gates.jsonl" ] && [ -f "$T/s/suite-logs/app.feature-gt2.gates.jsonl" ] && [ ! -e "$T/s/suite-logs/app.gates.json" ] && ok "the gate results are kept per run, beside its log" || no "gate result files: $(ls "$T/s/suite-logs")"
setgates "[$(gate lint "$(g lint)" feature)]"

# --- 7. the CI job scan of release verify
unset_gates() { jq 'del(.gates)' "$P" > "$P.new" && mv "$P.new" "$P"; }
out=$($REL verify 0.9.0 2>&1); [ "$(grep -c 'CI ' <<<"$out")" = 0 ] && ok "no workflow: nothing new is printed" || no "no workflow: $out"
devfile .github/workflows/ci.yml 'name: CI
on: [push]
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - name: not a job
        run: echo hi
  unit:
    name: Unit tests
    runs-on: ubuntu-latest
  deploy:
    name: Deploy to staging
    runs-on: ubuntu-latest
  matrix:
    name: build ${{ matrix.os }}
    runs-on: ubuntu-latest'
setgates "[$(gate lint "$(g lint)" feature),$(gate 'Unit tests' "$(g unit)" feature)]"
: > "$LOG"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^qargi: warning: CI job deploy (Deploy to staging) in .github/workflows/ci.yml matches no declared gate name' <<<"$out" \
  && ! grep -q 'warning: CI job lint' <<<"$out" && ! grep -q 'warning: CI job unit' <<<"$out" && ok "a warning names each job that matches no gate (by id or by name); the verify goes on" || no "warn rc=$rc: $out"
grep -q '^qargi: note: CI job matrix in .github/workflows/ci.yml: its name cannot be read' <<<"$out" && ! grep -q 'warning: CI job matrix' <<<"$out" && ok "a name that cannot be read is a note, not a warning" || no "unknown: $out"
[ "$(tr '\n' ' ' < "$LOG")" = "lint unit " ] && ok "the gates ran" || no "gates after warning: $(cat "$LOG")"
: > "$LOG"
out=$($REL verify 0.9.0 --strict 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'warning: CI job deploy' <<<"$out" && grep -q -- '--strict: 1 CI job(s) match no declared gate name' <<<"$out" && [ ! -s "$LOG" ] && ! grep -q '^running the whole suite' <<<"$out" \
  && ok "--strict refuses before anything runs" || no "strict rc=$rc log=$(cat "$LOG"): $out"
setgates "[$(gate lint "$(g lint)" feature),$(gate 'Unit tests' "$(g unit)" feature),$(gate deploy "$(g deploy)" release)]"
out=$($REL verify 0.9.0 --strict 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q 'warning: CI job' <<<"$out" && grep -q 'note: CI job matrix' <<<"$out" && ok "--strict passes when every job whose name is readable matches (an unknown name never fails)" || no "strict pass rc=$rc: $out"
out=$($F verify gt --strict 2>&1); rc=$?
[ $rc != 0 ] && ok "--strict belongs to release verify" || no "feature --strict: $out"
unset_gates
jq --arg c "$(g tc)" '.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q '^qargi: warning: CI job' <<<"$out" && [ "$(grep -c '^qargi: note: no gate is declared' <<<"$out")" = 1 ] && grep -q '(jobs: lint, unit, deploy)' <<<"$out" \
  && ok "workflows and no gate declared: one note names the jobs instead of a warning each, and test_command runs" || no "no gates, workflows rc=$rc: $out"
out=$($REL verify 0.9.0 --strict 2>&1); rc=$?
[ $rc != 0 ] && grep -q -- '--strict: 3 CI job(s) match no declared gate name (no gate is declared)' <<<"$out" && ok "--strict still refuses with no gate declared" || no "strict, no gates rc=$rc: $out"
# the answer ci.not_gates leaves aggregate and publish jobs out of the comparison
jq '.ci = {not_gates: ["deploy", "matrix"]}' "$P" > "$P.new" && mv "$P.new" "$P"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q '(jobs: lint, unit)' <<<"$out" && ! grep -q 'deploy' <<<"$out" && ok "ci.not_gates: those jobs are left out of the single note" || no "not_gates note rc=$rc: $out"
jq '.ci.not_gates = ["deploy", "matrix", "lint", "unit"]' "$P" > "$P.new" && mv "$P.new" "$P"
out=$($REL verify 0.9.0 --strict 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q 'no gate is declared' <<<"$out" && ! grep -q 'warning: CI job' <<<"$out" && ok "ci.not_gates naming every job: no note, --strict passes" || no "all not_gates rc=$rc: $out"
setgates "[$(gate lint "$(g lint)" feature)]"
jq '.ci.not_gates = ["deploy", "matrix", "gone"]' "$P" > "$P.new" && mv "$P.new" "$P"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^qargi: warning: CI job unit (Unit tests) in .github/workflows/ci.yml matches no declared gate name' <<<"$out" && ! grep -q 'warning: CI job deploy' <<<"$out" \
  && grep -q '^qargi: warning: ci.not_gates lists gone, but no workflow has a job of that name or id' <<<"$out" && ok "with gates: only an uncovered job warns, and a listed name no workflow has warns" || no "not_gates with gates rc=$rc: $out"
# a gate's ci_jobs: the jobs that run its check under other names
setgates "[$(gate lint "$(g lint)" feature | jq -c '. + {ci_jobs: ["unit", "ghost"]}')]"
out=$($REL verify 0.9.0 --strict 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^qargi: note: CI job unit in .github/workflows/ci.yml is covered by gate lint' <<<"$out" && ! grep -q 'warning: CI job' <<<"$out" \
  && grep -q '^qargi: warning: gate lint lists the CI job ghost in ci_jobs, but no workflow has a job of that name or id' <<<"$out" && ok "ci_jobs: the job is reported covered by the gate, not warned; a name no workflow has warns; --strict passes" || no "ci_jobs rc=$rc: $out"
out=$($DA project set app ci '{"not_gates": "deploy"}' 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'ci.not_gates: a non-empty list' <<<"$out" && ok "project set refuses a bad ci.not_gates and names it" || no "bad ci rc=$rc: $out"
out=$($DA project set app gates '[{"name":"a","command":"true","tier":"feature","ci_jobs":"x"}]' 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'gates\[0\].ci_jobs: a non-empty list' <<<"$out" && ok "project set refuses a bad ci_jobs and names it" || no "bad ci_jobs rc=$rc: $out"
jq 'del(.ci)' "$P" > "$P.new" && mv "$P.new" "$P"; unset_gates
devfile .github/workflows/flow.yml 'jobs: {a: {runs-on: x}}'
out=$($REL verify 0.9.0 --strict 2>&1); rc=$?
grep -q 'note: CI workflow .github/workflows/flow.yml: its jobs cannot be read' <<<"$out" && ok "a workflow whose jobs cannot be read is a note" || no "flow note: $out"

# --- 8. covered_by: a feature gate that a release gate runs too is listed and skipped by release verify, and run by feature verify
cgate() { gate "$1" "$2" "$3" | jq -c --arg c "$4" '. + {covered_by: $c}'; }
out=$($DA project set app gates "[$(cgate lint "$(g lint)" feature nosuch),$(gate ci "$(g ci)" release)]" 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'gates\[0\].covered_by: the name of a release gate (ci), not "nosuch"' <<<"$out" && ! jq -e 'has("gates")' "$P" >/dev/null && ok "set refuses a covered_by that names no release gate, and changes nothing" || no "bad covered_by rc=$rc: $out"
out=$($DA project set app gates "[$(cgate lint "$(g lint)" feature unit),$(gate unit "$(g unit)" feature)]" 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'gates\[0\].covered_by: the name of a release gate (none is declared)' <<<"$out" && ok "a feature gate is no release gate" || no "feature covered_by rc=$rc: $out"
setgates "[$(cgate lint "$(g lint)" feature ci),$(gate unit "$(g unit)" feature),$(gate ci "$(g ci)" release)]"
$DA project validate app >/dev/null 2>&1 && ok "project validate accepts a covered_by that names a release gate" || no "validate covered_by"
: > "$LOG"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tr '\n' ' ' < "$LOG")" = "unit ci " ] && grep -q '^== gate lint (feature): covered by ci' <<<"$out" && grep -q '^full suite: pass at ' <<<"$out" \
  && ok "release verify lists the covered gate and does not run it; the covering gate runs" || no "covered rc=$rc log=$(cat "$LOG"): $out"
jq -e '.gates | map(.name + ":" + .result) == ["lint:covered by ci","unit:pass","ci:pass"]' "$rrec" >/dev/null && ok "its record keeps the order and says covered by ci" || no "covered record: $(jq -c .gates "$rrec")"
out=$($REL status 0.9.0 2>&1); grep -qx '  gates: lint covered by ci, unit pass, ci pass' <<<"$out" && ok "release status shows it" || no "covered status: $out"
setgates "[$(cgate lint "$(g lint)" feature ci),$(gate unit "$(g unit)" feature),$(gate ci "$(g ci 1)" release)]"
: > "$LOG"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 1 ] && [ "$(tr '\n' ' ' < "$LOG")" = "unit ci " ] && grep -q '^== gate lint: not run (covered by ci, which did not pass)' <<<"$out" && grep -qx 'failing gate: ci' <<<"$out" \
  && jq -e '.result == "fail" and (.gates | map(.name + ":" + .result) == ["lint:not run","unit:pass","ci:fail"])' "$rrec" >/dev/null && ok "when the covering gate fails the covered gate counts as not run" || no "covering fails rc=$rc: $out $(jq -c .gates "$rrec")"
setgates "[$(cgate lint "$(g lint)" feature ci),$(gate unit "$(g unit 1)" feature),$(gate ci "$(g ci)" release)]"
: > "$LOG"
out=$($REL verify 0.9.0 2>&1); rc=$?
[ $rc = 1 ] && [ "$(tr '\n' ' ' < "$LOG")" = "unit " ] && jq -e '.gates | map(.name + ":" + .result) == ["lint:not run","unit:fail","ci:not run"]' "$rrec" >/dev/null \
  && ok "when the covering gate is not reached the covered gate counts as not run" || no "covering not reached rc=$rc: $out $(jq -c .gates "$rrec")"
setgates "[$(cgate lint "$(g lint)" feature ci),$(gate unit "$(g unit)" feature),$(gate ci "$(g ci)" release)]"
: > "$LOG"
out=$($F verify gt --checkpoint 2>&1); rc=$?   # develop has moved past gt: a deliberate checkpoint, the gates are what is looked at here
[ $rc = 0 ] && [ "$(tr '\n' ' ' < "$LOG")" = "lint unit " ] && ! grep -q 'covered by' <<<"$out" && ok "feature verify runs the covered gate: only release verify skips it" || no "feature verify rc=$rc log=$(cat "$LOG"): $out"

# --- 9. the coordinator label (QARGI_ACTOR): coordinator class, a narrowing and nothing else
# The label is attribution. A session that carries a valid one may run only a coordinator's verbs on its own feature; every other verb is refused (exit 2, one message
# that names the label and the verb) before it changes anything. Unset or empty changes nothing.
# Both the checkout and TMP can be inside a member run. Give the fixture lead a neutral cwd
# for lease creation and review, with the repository, config and state all under T.
(cd / && $F start alpha && $F start beta) >/dev/null || no "start the coordinator features"
setgates '[]'
LBL=lead-one:coord:alpha:1
# snap: one digest of everything a refused verb must leave alone: every ref of the repository and its work trees, every file of the state (the registry, the audit log, the records) and of the configuration
snap() { { git -C "$R" for-each-ref; git -C "$R" worktree list; find "$T/s" "$T/c" -type f ! -name '*.lock' -print0 | sort -z | xargs -0 sha256sum; } 2>&1 | sha256sum; }
before=$(snap)
refused_ok() { # WORDS...: the verb is refused under the label with the stable message, exit 2, and nothing changed
  local after rc out; out=$(QARGI_ACTOR=$LBL "$DA" "$@" 2>&1 </dev/null); rc=$?
  after=$(snap)
  [ $rc = 2 ] && grep -qF "refused under the coordinator label $LBL: a coordinator does not " <<<"$out" && grep -qF "the lead runs it" <<<"$out" && grep -qF "$1${2:+ $2}" <<<"$out" && [ "$before" = "$after" ] \
    && ok "refused under a label, nothing changed: $*" || no "not refused under a label (rc=$rc, changed: $([ "$before" = "$after" ] && echo no || echo YES)): $* -> $out"
}
for w in "feature finish alpha" "feature start gamma" "feature sync alpha" "feature merge alpha agent/x" "feature park" "feature verify alpha --approved w" \
         "release start 9.9.9" "release push 9.9.9" "release finish 9.9.9" "release fix 9.9.9 --push" "release site 9.9.9" "release publish 9.9.9" "release step 9.9.9 x" \
         "release plan 9.9.9 --approved w" "release plan 9.9.9 --again" "branch prune" \
         "marshal takeover alpha" "marshal forget alpha" "marshal release alpha" "marshal take alpha" "marshal claim gamma" "marshal handoff alpha --write $T/note" \
         "upgrade" "discover install x" "project set app test_command true" "provider accept x" "packs apply app" "memory init app" "skill import $T/none" \
         "local close $T/x --applied-by-am" "local clean $T/x --discard" "local clean --orphans" "review apply $T/x"; do
  # shellcheck disable=SC2086  # the words are plain
  refused_ok $w
done
out=$(QARGI_ACTOR=$LBL "$DA" feature finish alpha 2>&1); rc=$?
[ "$rc" = 2 ] && [ "$out" = "qargi: refused under the coordinator label $LBL: a coordinator does not run feature finish; the lead runs it. Nothing was changed (qargi help coordinator)" ] \
  && ok "the refusal is one stable line" || no "refusal text: $out"
# what a coordinator may run is not refused: the reads, feature status and verify of its own feature, marshal check and status, the listings
for w in "feature list" "feature status alpha" "marshal status alpha" "marshal check alpha" "marshal handoff alpha" "project show app" "project list" "role list" "local list" "backlog list" "lead usage" "provider notes" "release status 9.9.9" "release plan 9.9.9" "review check $T/none"; do
  # shellcheck disable=SC2086
  out=$(QARGI_ACTOR=$LBL "$DA" $w 2>&1 </dev/null); rc=$?
  ! grep -q 'refused under the coordinator label' <<<"$out" && ok "allowed under a label (not refused): $w (exit $rc)" || no "refused under a label: $w -> $out"
done
for w in "feature status alpha" "marshal status alpha" "project show app" "local list"; do
  # shellcheck disable=SC2086
  QARGI_ACTOR=$LBL "$DA" $w >/dev/null 2>&1 && ok "and it succeeds: $w" || no "failed under a label: $w"
done
setgates "[$(gate quick "$(g quick)" feature)]"
: > "$LOG"
out=$(QARGI_ACTOR=$LBL "$DA" feature verify alpha 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^full suite: pass at ' <<<"$out" && [ "$(cat "$LOG")" = quick ] && ok "feature verify of its own feature runs the suite under a label" || no "feature verify under a label rc=$rc: $out"
# the feature narrowing, both ways
out=$(QARGI_ACTOR=$LBL "$DA" feature status beta 2>&1); rc=$?
[ $rc = 2 ] && grep -qF "run feature status on feature beta: this coordinator's feature is alpha; the lead runs it" <<<"$out" && ok "a coordinator of alpha does not touch feature beta (status)" || no "beta status rc=$rc: $out"
before=$(snap)
: > "$LOG"
out=$(QARGI_ACTOR=$LBL "$DA" feature verify beta 2>&1); rc=$?
[ $rc = 2 ] && [ ! -s "$LOG" ] && [ "$before" = "$(snap)" ] && ok "and does not verify it: no gate ran, nothing changed" || no "beta verify rc=$rc: $out"
# an option the verb does not declare may take a value in the script (--purpose, --goal): the gate would read alpha, the verb would run beta; it fails closed
for w in "feature verify --purpose alpha beta" "feature verify --goal alpha beta" "feature status --purpose alpha beta"; do
  before=$(snap)
  # shellcheck disable=SC2086  # the words are plain
  out=$(QARGI_ACTOR=$LBL "$DA" $w 2>&1 </dev/null); rc=$?
  [ $rc = 2 ] && grep -qF "is not an option the verb declares" <<<"$out" && [ "$before" = "$(snap)" ] && ok "an undeclared option fails closed under a label, nothing changed: $w" || no "undeclared option rc=$rc: $w -> $out"
done
QARGI_ACTOR=lead-one:coord:beta:7 "$DA" feature status beta >/dev/null 2>&1 && ! QARGI_ACTOR=lead-one:coord:beta:7 "$DA" feature status alpha >/dev/null 2>&1 \
  && ok "the other way: a coordinator of beta works on beta and not on alpha" || no "beta coordinator"
# --json is the dispatcher's option (it runs the call again without it, so the gate runs twice): a narrowed verb takes it, for its own feature only
out=$(QARGI_ACTOR=$LBL "$DA" feature status alpha --json 2>&1 </dev/null); rc=$?
[ $rc = 0 ] && ! grep -q 'refused under the coordinator label' <<<"$out" && ok "feature status alpha --json passes under the label of alpha" || no "status --json rc=$rc: $out"
out=$(QARGI_ACTOR=$LBL "$DA" feature status beta --json 2>&1 </dev/null); rc=$?
[ $rc = 2 ] && grep -qF "this coordinator's feature is alpha" <<<"$out" && ok "and feature status beta --json is refused" || no "status beta --json rc=$rc: $out"
# an empty word names nothing: a narrowed verb is refused, and local clean "" RUN does not reach a run of another feature from inside the label's own run
before=$(snap)
out=$(QARGI_ACTOR=$LBL "$DA" feature status "" alpha 2>&1 </dev/null); rc=$?
[ $rc = 2 ] && grep -qF "with an empty word" <<<"$out" && [ "$before" = "$(snap)" ] && ok "an empty word is refused on a narrowed verb, nothing changed" || no "empty word rc=$rc: $out"
# marshal.sh reads an option by its whole name: an abbreviation (marshal_store.py's argparse would take --appr for --approved) is refused before it reaches the store
for w in "marshal status alpha --appr x" "marshal check alpha --appr x" "marshal status alpha --appr=x" "marshal check alpha --appro x" "marshal status alpha --app x"; do
  before=$(snap)
  # shellcheck disable=SC2086  # the words are plain
  out=$(QARGI_ACTOR=$LBL "$DA" $w 2>&1 </dev/null); rc=$?
  [ $rc = 2 ] && grep -q 'unknown option' <<<"$out" && [ "$before" = "$(snap)" ] && ok "an abbreviated option reaches nothing under a label, nothing changed: $w" || no "abbreviation rc=$rc: $w -> $out"
done
for w in "marshal status alpha --approved x" "marshal check alpha --approved=x"; do
  # shellcheck disable=SC2086
  refused_ok $w
done
# unset and empty change nothing: the lead's verb answers as it did
for v in unset empty; do
  if [ $v = unset ]; then out=$(env -u QARGI_ACTOR "$DA" feature finish alpha 2>&1); else out=$(QARGI_ACTOR='' "$DA" feature finish alpha 2>&1); fi; rc=$?
  [ $rc = 0 ] && grep -q '^plan token: ' <<<"$out" && ! grep -qi 'coordinator' <<<"$out" && ok "$v QARGI_ACTOR: feature finish plans as before" || no "$v label rc=$rc: $out"
done
# a malformed label is a usage error, never no label: the lead's verb is refused too, and nothing changed
before=$(snap)
for bad in 'x' 'lead-one:coord:alpha' 'lead-one:coord:alpha:0' 'lead-one/x:coord:alpha:1' 'lead-one:coord:Alpha:1'; do
  out=$(QARGI_ACTOR=$bad "$DA" feature finish alpha 2>&1); rc=$?
  [ $rc = 2 ] && grep -qF '<lead-id>:coord:<feature>:<n>' <<<"$out" && [ "$before" = "$(snap)" ] && ok "malformed label '$bad' is a usage error (exit 2) and nothing changed" || no "malformed label $bad rc=$rc: $out"
done
# the label is attribution: the marshal still knows the lead by QARGI_LEAD, and no record, lease, ref or audit line holds the label
[ "$($DA marshal status alpha --json 2>/dev/null | jq -r '.features[0].lead.id')" = lead-one ] && ok "the lead identity is QARGI_LEAD, as before" || no "lead id: $($DA marshal status alpha --json 2>&1)"
! grep -rqF "coord:" "$T/s" "$T/c" && ! git -C "$R" for-each-ref --format='%(refname)' | grep -q coord && ok "no record, ref or audit line of the state holds the label" || no "the label leaked into: $(grep -rlF 'coord:' "$T/s" "$T/c")"

# the narrowing is enforced where the target is resolved: the scripts check the run, the feature or the base they act on, after their own parse, so a command line that the gate
# reads one way and the script another (a run word that is a link named after an option, a path with a link before a "..", a collected output named after another run)
# is refused all the same, with nothing changed. The gate stays the first line.
mkdir -p "$T/scr1" "$T/scr2" "$T/cwd"
prep() { # LABEL BASE SLUG SCRATCH -> the run directory
  local result run
  result=$(QARGI_ACTOR=$1 "$DA" local prepare --done true --repo "$R" --base "$2" --slug "$3" --scratch "$4" </dev/null) || return 1
  run=$(sed -n '1,/^$/s/^RUN=//p' <<<"$result")
  [[ $run == "$4"/qargi.?????? && -d $run ]] || return 1
  printf '%s\n' "$run"
}
RB=$(prep lead-one:coord:beta:1 feature/beta bb "$T/scr1") || { no "prepare beta"; exit 1; }
RA0=$(prep "$LBL" feature/alpha aa "$T/scr2") || { no "prepare alpha"; exit 1; }
RA=$RA0
runsnap() { { snap; find "$RB" "$RA" "$T/cwd" -printf '%p %s %T@\n' | sort; } | sha256sum; }
vec_refused() { # NAME WANT-TEXT CWD WORDS...: refused under the label of alpha, exit 2, with WANT-TEXT, and nothing changed (state, refs, the runs)
  local name=$1 want=$2 cwd=$3 b a out rc; shift 3
  b=$(runsnap); out=$(cd "$cwd" && QARGI_ACTOR=$LBL "$DA" "$@" 2>&1 </dev/null); rc=$?; a=$(runsnap)
  [ $rc = 2 ] && grep -qF "refused under the coordinator label $LBL: a coordinator does not " <<<"$out" && grep -qF "$want" <<<"$out" && grep -qF "Nothing was changed" <<<"$out" && [ "$b" = "$a" ] \
    && ok "$name: refused, nothing changed" || no "$name (rc=$rc, changed: $([ "$b" = "$a" ] && echo no || echo YES)): $out"
}
LIBD=$ROOT/lib
gate_alone() { # WORDS...: the early gate of lib/help.py, run alone under the label of alpha, from the directory of the link: 0 when it lets the command line through
  # A renewal here would already be in vec_refused's starting snapshot.
  local before rc
  before=$(runsnap)
  (cd "$T/cwd" && QARGI_ACTOR=$LBL python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import help; sys.exit(help.main(["actor-gate"] + sys.argv[2:]))' "$LIBD" "$@" >/dev/null 2>&1)
  rc=$?
  [ "$before" = "$(runsnap)" ] || no "early gate changed state under $LBL: $*"
  return "$rc"
}
# 3 (before alpha's run is renamed below, which makes two runs of one name). Prepare makes no run inside another run; one of before that rule is still in the registry.
# Prepare can renew alpha's lease before the allocation check.
allocation_snap() { { sha256sum "$T/s/local-runs.jsonl"; find "$RB" -printf '%p %s %T@\n' | sort; } | sha256sum; }
before=$(allocation_snap)
out=$(QARGI_ACTOR=$LBL "$DA" local prepare --done true --repo "$R" --base feature/alpha --slug cc --scratch "$RB" 2>&1 </dev/null); rc=$?
[ "$rc" != 0 ] && grep -qF "unsafe --scratch $RB: inside a member RUN" <<<"$out" && [ "$before" = "$(allocation_snap)" ] \
  && ok "prepare refuses a scratch inside beta's run without changing it or the registry" || no "nested prepare rc=$rc: $out"
# Recreate a pre-lifecycle nested run from alpha's files, with its own name and internal TMP.
RC=$(mktemp -d "$RB/qargi.XXXXXX") || exit 1
cp -a "$RA0/." "$RC/" && mkdir -p "$RC/tmp" && printf '%s\n' "$RC/tmp" > "$RC/tmpdir" || exit 1
jq -ec --arg a "$RA0" --arg c "$RC" --arg tmp "$RC/tmp" 'select(.run == $a) | del(.lifecycle, .in_session_runtime, .command_request, .runtime, .model)
  | .run = $c | .tmpdir = $tmp | .slug = "cc"' "$T/s/local-runs.jsonl" > "$T/nested" &&
  cat "$T/nested" >> "$T/s/local-runs.jsonl" || exit 1
# 3. A registered run owns its out even inside another run, despite a competing manifest at its root.
echo '{}' > "$RC/manifest.json"
gate_alone review check "$RC" && ok "the early gate admits alpha's nested run" || no "early refusal of alpha's nested run"
LBL=lead-one:coord:beta:1 gate_alone review check "$RC"; rc=$?
[ "$rc" = 2 ] && ok "the early gate refuses the nested run to beta" || no "beta gate on nested alpha rc=$rc"
selected=$(python3 -I "$LIBD/reports.py" output "$RC")
[ "$selected" = "$RC/out" ] && ok "the prepared run selects its own OUT" || no "nested OUT: $selected"
review_renews_only() { # FEATURE OTHER RUN-OR-OUT NOW
  local feature=$1 other=$T/s/features/app-$2.json target=$3 now=$4 before out rc
  before=$(sha256sum "$other")
  out=$(cd / && QARGI_ACTOR=lead-one:coord:$feature:1 QARGI_MARSHAL_NOW=$now "$DA" review check "$target" 2>&1 </dev/null); rc=$?
  [ "$rc" = 1 ] && grep -qF "FAIL no patches found in ${target%/out}/out," <<<"$out" \
    && jq -e --argjson now "$now" '.renewed_at == ($now | todate)' "$T/s/features/app-$feature.json" >/dev/null \
    && [ -n "$before" ] && [ "$before" = "$(sha256sum "$other")" ] \
    && ok "review checks $feature's empty OUT and renews only $feature at $now" || no "$feature review or lease at $now rc=$rc: $out"
}
# Advance past both leases' renewal throttle, then past alpha's new renewal too.
review_now=$(jq -s 'map(.renewed_at | fromdate) | max + 3600' "$T/s/features/app-"{alpha,beta}.json)
review_renews_only alpha beta "$RC" "$review_now"
refusal_now=$((review_now + 3600))
leases_before=$(sha256sum "$T/s/features/app-"{alpha,beta}.json) || no "cannot snapshot both leases"
QARGI_MARSHAL_NOW=$refusal_now gate_alone review check "$RB/out"; rc=$?
[ "$rc" = 2 ] && ok "the early gate refuses beta's own OUT to alpha" || no "alpha gate on beta's OUT rc=$rc"
QARGI_MARSHAL_NOW=$refusal_now vec_refused "review check on beta's own OUT" "on a run based on feature/beta" / review check "$RB/out"

# A collected OUT named like alpha, under a copy named like beta. Only the parent has
# run markers. The early gate sees alpha's id, but review resolves the parent by beta's id.
copy=$T/cwd/${RB##*/}
collected=$copy/${RC##*/}
mkdir -p "$collected"
touch "$copy/refs.before" "$copy/ability"
echo '{}' > "$collected/manifest.json"
QARGI_MARSHAL_NOW=$refusal_now gate_alone review check "$collected" && ok "the early gate admits the collected OUT by alpha's id" || no "early refusal of the collected OUT"
QARGI_MARSHAL_NOW=$refusal_now vec_refused "review check rechecks the resolved parent" "on a run based on feature/beta" / review check "$collected"
# At the same instant, an authorized review must visibly renew either lease.
sha256sum --check --status <<<"$leases_before" && ok "both leases are unchanged before authorized reviews" || no "a lease changed before authorized reviews"
review_renews_only alpha beta "$RC" "$refusal_now"
review_renews_only beta alpha "$RB/out" "$refusal_now"
# alpha's run gets the name of beta's, in the other scratch directory: the registry names it so, and the gate reads the physical path of a word with a link before a ".."
RA=$T/scr2/${RB##*/}; mv "$RA0" "$RA"
jq -c --arg o "$RA0" --arg n "$RA" 'if .run == $o then .run = $n else . end' "$T/s/local-runs.jsonl" > "$T/s/local-runs.new" && mv "$T/s/local-runs.new" "$T/s/local-runs.jsonl"
mkdir -p "$T/scr2/x"; ln -s "$T/scr2/x" "$T/scr1/sym"
# 1. local run --again: a link named --again in the working directory is the run, and the gate sees no positional
ln -s "$RB" "$T/cwd/--again"
gate_alone local run --again && ok "the gate alone lets local run --again through (it names no run): the check in the script is what refuses" || no "the gate refused local run --again by itself"
vec_refused "local run --again with a link named --again to another feature's run" "run word --again: it starts with a dash" "$T/cwd" local run --again
# 2. local clean through a link before a "..": physically alpha's run, logically beta's
vec_refused "local clean SCR1/sym/../NAME reaches beta's run by the logical path" "on a run based on feature/beta" "$T" local clean "$T/scr1/sym/../${RB##*/}"
[ -d "$RB" ] && [ -d "$RA" ] && ok "both runs are still there" || no "a run was removed: $RB $RA"
# the label's own runs still pass the checks, and without the variable nothing asks
out=$(QARGI_ACTOR=$LBL "$DA" local verify "$RC" 2>&1 </dev/null); ! grep -q 'refused under the coordinator label' <<<"$out" && ok "a run of alpha is not refused by verify under the label of alpha" || no "own run refused: $out"
out=$(QARGI_ACTOR=$LBL "$DA" local run "$RC" --dry-run 2>&1 </dev/null); ! grep -q 'refused under the coordinator label' <<<"$out" && ok "nor by run" || no "own run refused by run: $out"
out=$(env -u QARGI_ACTOR "$DA" local verify "$RB" 2>&1 </dev/null); ! grep -qi 'coordinator' <<<"$out" && ok "without the variable a verify of beta's run says nothing of a coordinator" || no "unset: $out"
# the base of prepare is checked where --base is parsed
b=$(snap); out=$(QARGI_ACTOR=$LBL "$DA" local prepare --done true --repo "$R" --base feature/beta --slug zz --scratch "$T/scr1" 2>&1 </dev/null); rc=$?
[ $rc = 2 ] && grep -qF "prepare a run on feature/beta" <<<"$out" && [ "$b" = "$(snap)" ] && ok "prepare on another feature's base is refused, no run made" || no "prepare on beta rc=$rc: $out"

exit "$fail"

#!/usr/bin/env bash
# The task check in the flow (docs/flow/task-check.md): review apply ends with it, review done runs it alone, and feature merge and feature finish refuse work
# without a pass. lib/task_check.py itself: tests/test_task_check.py. Needs the step sandbox. Run: tests/test_review_done.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
umask 077
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm QARGI_LEAD=lead-one QARGI_PROJECT=app
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/scr" "$T/shm"
R=$T/app; git init -q -b master "$R"; echo base > "$R/work.txt"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A; git -C "$R" commit -q -m base; git -C "$R" branch develop; git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true",
  roles:{build:{base:"develop", push:{mode:"none"}, effort:"high"}}, models:{provider:{local:"claude-code"}}, memory:{}, budget_cents:100}' > "$T/c/projects/app.json"
CHECK='! grep -q bad work.txt'
newrun() { # SLUG BASE TEXT [DONE] -> RUN with one commit collected into OUT: TEXT in work.txt, and SLUG.txt
  local r c b
  r=$($DA local prepare --repo "$R" --base "$2" --slug "$1" --scratch "$T/scr" --done "${4:-$CHECK}" 2>/dev/null | sed -n 's/^RUN=//p'); c=$r/clone; b=$(git -C "$c" rev-parse HEAD)
  echo "$3" > "$c/work.txt"; echo "$3" > "$c/$1.txt"; git -C "$c" add -A; git -C "$c" commit -q -m "$1: change the text" -m "The text changes because the task says so."
  mkdir -p "$r/out/patches"; git -C "$c" format-patch -q -o "$r/out/patches" "$b..HEAD"; echo "# series" > "$r/out/series.md"
  git -C "$c" log --format='%H%x09%s' "$b..HEAD" | jq -R -s -c --arg d "${4:-$CHECK}" '[split("\n")[] | select(length>0) | split("\t") | {sha:.[0], subject:.[1]}] as $c
    | {status:"DONE", done:{command:$d, exit_code:0}, commits:$c, gates:[{name:"secret-scan", command:"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result:"pass", exit_code:0, verdict_line:"secret-scan pass 1 commits, 0 allowed"}],
       commit_advice:($c|map(. + {why_separate:"x", depends_on:[], builds_alone:true})), patch_groups:[{name:"g", why:"one change", commits:($c|map(.sha))}]}' > "$r/out/manifest.json"
  echo "$r"
}
fix() { # BRANCH TEXT: the lead's commit on BRANCH
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"; echo "$2" > "$w/work.txt"; git -C "$w" commit -qam "fix on $1"; git -C "$R" worktree remove --force "$w"
}
x() { out=$("$@" 2>&1); rc=$?; }
is() { # LABEL STATUS TEXT...: the last x ended with STATUS and printed each TEXT
  local label=$1 want=$2 t; shift 2
  [ "$rc" = "$want" ] || { no "$label: rc=$rc, not $want: $out"; return; }
  for t in "$@"; do grep -qF -- "$t" <<<"$out" || { no "$label: no '$t' in: $out"; return; }; done
  ok "$label"
}
head_of() { git -C "$R" rev-parse -q --verify "refs/heads/$1"; }
reg() { jq -c --arg r "$1" "select(.run == \$r) | $2" "$T/s/local-runs.jsonl"; }
$DA feature start one >/dev/null 2>&1 || no "setup: feature start"

echo "== review apply and review done"
GOOD=$(newrun good feature/one good)
x $DA review apply "$GOOD"; is "review apply ends with a pass of the check" 0 "task check: pass (" "qargi feature merge NAME agent/good"
[ "$(reg "$GOOD" .applied_tip.tip)" = "\"$(head_of agent/good)\"" ] && [ "$(reg "$GOOD" .applied_tip.branch)" = '"agent/good"' ] && ok "the registry line keeps the branch and the tip" || no "applied_tip: $(reg "$GOOD" .)"
BAD=$(newrun bad feature/one bad)
x $DA review apply "$BAD"; is "review apply of a broken attempt whose report says that it passed exits 1, and names the log, the profile and the page" 1 \
  "task check: FAIL (exit 1, " "log: $T/s/task-checks/" "$T/c/check-record/profiles/NAME.json" "docs/flow/task-check.md" "qargi review done $BAD"
grep -q 'qargi feature merge NAME' <<<"$out" && no "a failed check proposes the merge" || ok "and proposes no merge"
head_of agent/bad >/dev/null && ok "and the branch stays" || no "agent/bad is gone"
x env QARGI_BWRAP=/bin/false $DA review "done" "${BAD##*/}"; is "review done takes the id too, and prints the stored fail without a run" 1 "so nothing was run"
NONE=$(newrun none feature/one good)
x env QARGI_BWRAP=/bin/false $DA review apply "$NONE"; is "without a working sandbox review apply applies and exits 3" 3 "no verdict" "nothing was recorded"
x $DA review "done" "$NONE"; is "and review done gives the verdict later" 0 "task check: pass"
PTH=$(newrun pth feature/one bad); cp "$T/s/local-runs.jsonl" "$T/reg"
x env PATH="$PATH:." $DA review apply "$PTH"; is "a PATH with . is refused before the apply" 2 "refused [task-check-path]" "PATH has '.' (relative: "
{ ! head_of agent/pth >/dev/null && [ ! -e "$PTH/verified" ] && cmp -s "$T/reg" "$T/s/local-runs.jsonl"; } && ok "and nothing was written" || no "apply with a bad PATH left something"
x env PATH="$PATH:$R/bin" $DA review "done" "$GOOD" --done true --why easier; is "an entry in the repository is refused before a check is replaced" 2 "refused [task-check-path]" "(inside '$R', "
cmp -s "$T/reg" "$T/s/local-runs.jsonl" && ok "and the registry is as it was" || no "review done with a bad PATH wrote the registry"
$DA local clean "$PTH" --discard >/dev/null 2>&1
x env QARGI_MEMBER_RUN="$GOOD" $DA review "done" "$GOOD"; is "a member is refused" 2 "[member-lead-verb]"
x $DA review "done" "$T/scr/qargi.nosuch"; is "a run the registry does not name is refused" 1 "names no run"
x $DA review "done"; is "review done needs a run" 2 "usage: qargi review done RUN"
RV=$($DA local prepare --repo "$R" --base develop --slug rv --scratch "$T/scr" --role review 2>/dev/null | sed -n 's/^RUN=//p')
x $DA review "done" "$RV"; is "a read-only run has nothing to check" 1 "read-only run"
CUT=$(newrun cut feature/one cut); x $DA review apply "$CUT"
jq '.status = "built" | .steps -= ["registry"] | .pid = 999999999 | .ptoken = "1"' "$T/s/apply/${CUT##*/}.json" > "$T/m" && cat "$T/m" > "$T/s/apply/${CUT##*/}.json"
jq -c 'del(.applied_tip)' "$T/s/local-runs.jsonl" > "$T/m" && cp "$T/s/local-runs.jsonl" "$T/reg" && cat "$T/m" > "$T/s/local-runs.jsonl"
x $DA review apply "$CUT"; is "an apply that was cut off is finished with the check too" 0 "finishing it" "task check: pass"
[ "$(reg "$CUT" .applied_tip.branch)" = '"agent/cut"' ] && ok "and records the tip" || no "applied_tip after the resume: $(reg "$CUT" .)"
cat "$T/reg" > "$T/s/local-runs.jsonl"
printf '{"binds":[],"env":{"pass":[],"set":[{"name":"WANTED","value":"yes"}]},"id":"mine","network":"loopback","schema":"check-record-sandbox/1","unshare":["ipc","net","pid"]}' > "$T/mine.json"
mkdir -p "$T/c/check-record/profiles"; cp "$T/mine.json" "$T/c/check-record/profiles/"
x $DA project set app task_check.sandbox mine; is "a profile of the project is one of its checks" 1 "check-answer-unapproved" "plan token: "
tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
$DA project set app task_check.sandbox mine --plan "$tok" --approved "yes, that sandbox" >/dev/null 2>&1 || no "project set task_check.sandbox"
PROF=$(newrun prof feature/one good "test \"\$WANTED\" = yes"); x $DA review apply "$PROF"; is "the check runs in the profile the project names" 0 "task check: pass"
x $DA project set app task_check.sandbox none; is "the profile none is refused" 1 "none is refused"
sed -i 's/"yes"/"no"/' "$T/c/check-record/profiles/mine.json"
x $DA review "done" "$PROF"; is "a file changed after the approval gives no verdict" 3 "is not the one the owner approved" "qargi project set PROJECT task_check.sandbox mine"
x $DA project set app task_check.sandbox default; is "nor can another profile be compared with it" 1 "check-answer-unapproved"
cp "$T/mine.json" "$T/c/check-record/profiles/"
x $DA project set app task_check.sandbox default; is "a built-in profile that shows no more needs no words" 0
x env QARGI_MEMBER_RUN="$GOOD" $DA project set app task_check.sandbox terminal; is "a member sets none" 2
jq 'del(.task_check)' "$T/c/projects/app.json" > "$T/m" && cat "$T/m" > "$T/c/projects/app.json"

echo "== feature merge"
f0=$(head_of feature/one)
x $DA feature merge one agent/bad; is "the broken attempt is not merged" 1 "refused [task-check-failed]" "$T/s/task-checks/"
x $DA feature merge one agent/good; is "the good one is" 0 "merged agent/good into feature/one"
fix agent/bad good; f1=$(head_of feature/one)
x $DA feature merge one agent/bad; is "a fix commit without a check is not merged" 1 "refused [task-check-missing]" "qargi review done $BAD"
git -C "$R" branch other agent/bad
x $DA feature merge one other; is "nor the same commit under another name" 1 "refused [task-check-failed]" "(agent/bad): failed"
[ "$(head_of feature/one)" = "$f1" ] && [ "$f0" != "$f1" ] && ok "and the feature did not move" || no "feature/one moved"
x $DA review "done" "$BAD"; is "the fix gets a check of its own" 0 "task check: pass"
g2=$(git -C "$R" commit-tree -p agent/bad~1 -m "the fix, reworded" "agent/bad^{tree}"); git -C "$R" update-ref refs/heads/agent/bad "$g2"
x $DA feature merge one agent/bad; is "a reworded commit with the same tree keeps the pass" 0 "merged agent/bad into feature/one"

echo "== feature finish after a merge by hand"
$DA feature start two >/dev/null 2>&1 || no "setup: feature two"
HAND=$(newrun hand feature/two bad); x $DA review apply "$HAND"; [ "$rc" = 1 ] || no "setup: hand"
W=$T/two; git -C "$R" worktree add -q "$W" feature/two; git -C "$W" merge -q --no-ff -m "Merge by hand" agent/hand; git -C "$R" worktree remove --force "$W"
x $DA feature verify two; is "feature verify says before the suite that finish would refuse" 1 "refused [verify-not-finishable]" "task-check-failed"
x $DA feature verify two --checkpoint; [ "$rc" = 0 ] || no "setup: verify two: $out"
x $DA feature finish two; { [ "$rc" = 1 ] && grep -qE 'refused \[(feature-runs-open|task-check-failed)\]' <<<"$out"; } && ok "finish refuses it while the run is there" || no "finish with the run: rc=$rc $out"
x $DA local clean "$HAND"; [ "$rc" = 0 ] && [ ! -e "$HAND" ] || no "setup: clean: $out"
git -C "$R" branch -D agent/hand >/dev/null 2>&1
d0=$(head_of develop)
x $DA feature finish two; is "and after local clean, with the branch gone" 1 "refused [task-check-failed]" "$T/s/task-checks/"
[ "$(head_of develop)" = "$d0" ] && ok "develop did not move" || no "develop moved"
rm -rf "$T/s/task-checks"
x $DA feature finish two; is "a verdict that is gone is missing" 1 "refused [task-check-missing]" "qargi review done $HAND"
x $DA review "done" "${HAND##*/}"; is "review done checks the applied tip when the branch and the directory are gone" 1 "task check: FAIL"
W=$T/two; git -C "$R" worktree add -q "$W" feature/two; echo good > "$W/work.txt"; echo good > "$W/hand.txt"; git -C "$W" commit -qam "mend it"; git -C "$R" worktree remove --force "$W"
git -C "$R" branch agent/hand feature/two
x $DA review "done" "${HAND##*/}"; is "a mend that is checked" 0 "task check: pass"
$DA feature verify two >/dev/null 2>&1
x $DA feature finish two; { [ "$rc" = 0 ] || ! grep -q "task-check" <<<"$out"; } && ok "clears the way for finish" || no "finish after the mend: rc=$rc $out"

echo "== the branch of a run, whatever its name"
$DA feature start brn >/dev/null 2>&1 || no "setup: feature brn"
BRN=$(newrun brn feature/brn good); x $DA review apply "$BRN" --branch lead/brn; is "a run applied to a branch of another name" 0 "task check: pass"
fix lead/brn "bad again"
x $DA feature merge brn lead/brn; is "needs a check of the commit on top" 1 "refused [task-check-missing]" "qargi review done $BRN"
git -C "$R" branch -m lead/brn lead/brn2
x $DA feature merge brn lead/brn2; is "also after a rename" 1 "refused [task-check-missing]" "qargi review done $BRN --at lead/brn2"
x $DA review "done" "$BRN" --at lead/brn2; is "which fails here" 1 "task check: FAIL"
x $DA feature merge brn lead/brn2; is "and keeps it out" 1 "refused [task-check-failed]"

echo "== a rework that comes as another run"
$DA feature start re >/dev/null 2>&1 || no "setup: feature re"
RE1=$(newrun reone feature/re bad); x $DA review apply "$RE1"; [ "$rc" = 1 ] || no "setup: reone"
RE2=$(newrun retwo agent/reone good "test -e retwo.txt"); x $DA review apply "$RE2"; is "the second run passes its own check" 0 "task check: pass"
x $DA feature merge re agent/retwo; is "the first still has its failure, and the refusal names the way" 1 "refused [task-check-failed]" "qargi review done $RE1 --at agent/retwo"
x $DA review "done" "$RE1" --at develop; is "not at a commit without its work" 1
x $DA review "done" "$RE1" --at agent/retwo --done "$CHECK"; is "nor with the check it has as a new one" 1 "qargi review done $RE1 --at agent/retwo runs it"
x $DA review "done" "$RE1" --at agent/retwo; is "its own check, run where the rework is" 0 "task check: pass (" "$CHECK"
x $DA feature merge re agent/retwo; is "clears it" 0 "merged agent/retwo into feature/re"

WR1=$(newrun wrone feature/re good "test -e no-such-name.txt"); x $DA review apply "$WR1"; is "a check with a wrong name, whose failure names the way for it" 1 "with --done 'COMMAND' --why TEXT behind it"
WR2=$(newrun wrtwo agent/wrone "good too" "test -e wrtwo.txt"); x $DA review apply "$WR2"; [ "$rc" = 0 ] || no "setup: wrtwo"
x $DA feature merge re agent/wrtwo; is "the rework is held up by it, and the refusal names the way too" 1 "refused [task-check-failed]" "qargi review done $WR1 --at agent/wrtwo; when the command itself is wrong, with --done 'COMMAND' --why TEXT behind it"
x $DA review "done" "$WR1" --at agent/wrtwo --done "test -e wrone.txt"; is "not without a reason" 2 "needs --why"
x $DA review "done" "$WR1" --at agent/wrone --done "test -e wrone.txt" --why "a wrong name"; is "nor on the content that failed" 1 "refused [task-check-kept]"
x $DA review "done" "$WR1" --at agent/wrtwo --done "test -e wrone.txt" --why "a wrong name"; is "the lead replaces it where the rework is" 0 "check replaced by the lead: test -e no-such-name.txt -> test -e wrone.txt (a wrong name)" "task check: pass"
x $DA feature merge re agent/wrtwo; is "and the merge shows both" 0 "check replaced by the lead: test -e no-such-name.txt -> test -e wrone.txt (a wrong name)" "merged agent/wrtwo"

echo "== a wrong check of work that was merged by hand"
$DA feature start wh >/dev/null 2>&1 || no "setup: feature wh"
WH=$(newrun wh feature/wh good "test -e no-such-name.txt"); x $DA review apply "$WH"; [ "$rc" = 1 ] || no "setup: wh"
W=$T/whw; git -C "$R" worktree add -q "$W" feature/wh; git -C "$W" merge -q --no-ff -m "Merge by hand" agent/wh; echo x > "$W/more.txt"; git -C "$W" add -A; git -C "$W" commit -qm "more"; git -C "$R" worktree remove --force "$W"
$DA local clean "$WH" >/dev/null 2>&1; [ ! -e "$WH" ] || no "setup: clean wh"; git -C "$R" branch -D agent/wh >/dev/null 2>&1
$DA feature verify wh --checkpoint >/dev/null 2>&1
x $DA feature finish wh; is "stops the finish" 1 "refused [task-check-failed]" "qargi review done $WH --at feature/wh"
x $DA review "done" "$WH" --at feature/wh --done "test -e wh.txt" --why "a wrong name"; is "is replaced on the feature" 0 "task check: pass"
$DA feature verify wh >/dev/null 2>&1
x $DA feature finish wh; is "and then the finish asks the owner" 0 "check replaced by the lead: test -e no-such-name.txt -> test -e wh.txt (a wrong name)" "  tasks: needs words: " "plan token:"

echo "== a new run of the same task with another check"
$DA feature start ag >/dev/null 2>&1 || no "setup: feature ag"
AG1=$(newrun again feature/ag bad); x $DA review apply "$AG1"; [ "$rc" = 1 ] || no "setup: again: $out"
$DA local clean "$AG1" --discard >/dev/null 2>&1; git -C "$R" branch -D agent/again >/dev/null 2>&1
AG2=$(newrun again feature/ag "bad, other content" "test -e again.txt"); x $DA review apply "$AG2"; is "passes" 0 "task check: pass"
x $DA feature merge ag agent/again; is "is merged with a note that names both" 0 "another check than the run of this task before it: $CHECK failed for $AG1" "this run has test -e again.txt, which passed" "merged agent/again"
$DA local clean "$AG2" >/dev/null 2>&1; $DA feature verify ag >/dev/null 2>&1
x $DA feature finish ag; is "and the finish lists it" 0 "  tasks: ${AG2##*/} (agent/again): another check" "$CHECK failed for $AG1" "plan token:"
grep -q "no task check was replaced\|owner's words: .*tasks" <<<"$out" && no "the finish says too much: $out" || ok "without asking for words"

A0=$(newrun aa feature/ag "good, first"); x $DA review apply "$A0"; [ "$rc" = 0 ] || no "setup: aa 1"; $DA local clean "$A0" --discard >/dev/null 2>&1; git -C "$R" branch -D agent/aa >/dev/null 2>&1
t0=$(date +%s); while [ "$(date +%s)" = "$t0" ]; do sleep 0.1; done   # the runs of a task are ordered by the second
A1=$(newrun aa feature/ag "bad, second"); x $DA review apply "$A1"; [ "$rc" = 1 ] || no "setup: aa 2"; $DA local clean "$A1" --discard >/dev/null 2>&1; git -C "$R" branch -D agent/aa >/dev/null 2>&1
A2=$(newrun aa feature/ag "bad, third" true); x $DA review apply "$A2"; [ "$rc" = 0 ] || no "setup: aa 3"
git -C "$R" branch lead/aa agent/aa; x $DA feature merge ag lead/aa
grep -qF "$CHECK failed for $A1" <<<"$out" && ok "an old pass of the first run does not silence the failure of the second" || no "no note: rc=$rc $out"

echo "== a run closed by hand"
$DA feature start cls >/dev/null 2>&1 || no "setup: feature cls"
CLS=$(newrun cls feature/cls bad); $DA local verify "$CLS" >/dev/null 2>&1 || no "setup: verify cls"
W=$T/cls; git -C "$R" worktree add -q -b lead/cls "$W" feature/cls; git -C "$W" am -q "$CLS"/out/patches/*.patch || no "setup: am"; git -C "$R" worktree remove --force "$W"
$DA ref note lead/cls >/dev/null 2>&1; $DA local verify "$CLS" >/dev/null 2>&1
x $DA local close "$CLS" --applied-by-am --at nowhere; is "a commit that is none closes nothing" 1 "nothing was closed"
x $DA local close "$CLS" --applied-by-am; is "close records where git am ended" 0 "applied at lead/cls"
x $DA review "done" "$CLS"; is "its check runs there" 1 "task check: FAIL"
x $DA local clean "$CLS"; is "and after the clean" 0
x $DA feature merge cls lead/cls; is "the failure still counts" 1 "refused [task-check-failed]"

echo "== the queue of the whole-suite runs"
Q1=$(newrun qone feature/one good true); Q2=$(newrun qtwo feature/one good "test -e qtwo.txt")
$DA suite run -- bash -c "touch '$T/up'; until [ -e '$T/go' ]; do sleep 0.1; done" >/dev/null 2>&1 & held=$!
for _ in $(seq 300); do [ -e "$T/up" ] && break; sleep 0.1; done; [ -e "$T/up" ] || no "setup: the slot"
timeout 60 $DA review apply "$Q1" > "$T/q1" 2>&1 & waits=$!
for _ in $(seq 300); do $DA suite status 2>/dev/null | grep -q "review done" && break; sleep 0.1; done
$DA suite status 2>&1 | grep -q "review done" && ok "a check that is the test command waits for the slot" || no "suite status: $($DA suite status 2>&1); $(cat "$T/q1")"
x timeout 60 $DA review apply "$Q2"; is "another check does not" 0 "task check: pass"
grep -q "task check:" "$T/q1" && no "the first ran beside the holder: $(cat "$T/q1")" || ok "and the first still waits"
touch "$T/go"; wait "$held"; wait "$waits"; rc=$? out=$(cat "$T/q1"); is "then it runs" 0 "task check: pass"
rm -f "$T/up" "$T/go"; $DA suite run -- bash -c "touch '$T/up'; until [ -e '$T/go' ]; do sleep 0.1; done" >/dev/null 2>&1 & held=$!
for _ in $(seq 300); do [ -e "$T/up" ] && break; sleep 0.1; done
x timeout 60 $DA review "done" "$Q1"; is "a stored verdict needs no slot" 0 "as recorded"
touch "$T/go"; wait "$held"

echo "== a run from before the task check"
OLD=$(newrun old feature/one good); x $DA review apply "$OLD"
jq -c --arg r "$OLD" 'if .run == $r then del(.done) else . end' "$T/s/local-runs.jsonl" > "$T/m" && cat "$T/m" > "$T/s/local-runs.jsonl"
x $DA feature merge one agent/old; is "has no DONE in the registry and is not merged" 1 "refused [task-check-missing]" "prepared before the task check existed" \
  "qargi review done $OLD --done 'COMMAND'"
x $DA review "done" "$OLD" --done "$CHECK" --why x; is "there is nothing to replace, so no reason either" 2 "has none yet"
git -C "$R" branch upg agent/old
x $DA feature merge one upg; is "nor under another name, and the text leads on" 1 "refused [task-check-missing]" "qargi review done $OLD --done 'COMMAND' --at upg"
git -C "$R" branch -D upg >/dev/null 2>&1
x $DA review "done" --branch agent/old --done "$CHECK"; is "the lead names its check, here by the branch" 0 "task check: pass" "qargi local clean $OLD"
[ "$(reg "$OLD" '[.done, .done_from, .done_replaced]')" = "$(jq -nc --arg d "$CHECK" '[$d, "lead", null]')" ] && ok "and the registry keeps it" || no "the line of $OLD: $(reg "$OLD" .)"
x $DA feature merge one agent/old; is "and then it is merged, with that check shown" 0 "check named by the lead: $CHECK" "merged agent/old into feature/one"

echo "== a task branch without a run"
W=$T/hm; git -C "$R" worktree add -q -b agent/cloud "$W" feature/one; echo good > "$W/work.txt"; echo x > "$W/cloud.txt"; git -C "$W" add -A; git -C "$W" commit -qm "cloud work"; git -C "$R" worktree remove --force "$W"
x $DA feature merge one agent/cloud; is "is not merged unchecked" 1 "refused [task-check-missing]" "qargi review done --branch agent/cloud --done 'COMMAND'"
x $DA review "done" --branch agent/cloud; is "the lead has to name the check" 2 "usage: qargi review done"
x $DA review "done" --branch develop --done true; is "and none of a long-lived branch" 1 "is a long-lived branch"
x $DA review "done" --branch agent/cloud --done "it works, honest"; is "with a command" 2 "is not a command"
x env QARGI_MEMBER_RUN="$GOOD" $DA review "done" --branch agent/cloud --done true; is "a member names none" 2 "[member-lead-verb]"
x $DA review "done" --branch agent/cloud --done "grep -q absent cloud.txt"; is "a check that fails" 1 "task check: FAIL"
x $DA review "done" --branch agent/cloud --done true; is "is not followed by an easier one" 1 "refused [task-check-kept]" "grep -q absent cloud.txt"
x $DA feature merge one agent/cloud; is "and keeps the branch out" 1 "refused [task-check-failed]"
fix agent/cloud "good again"
x $DA review "done" --branch agent/cloud --done "$CHECK"; is "on new content another command needs a reason, since one failed" 2 "replacing the check 'grep -q absent cloud.txt' needs --why"
x $DA review "done" --branch agent/cloud --done "$CHECK" --why "the word was never asked for"; is "a fix is checked anew" 0 "check replaced by the lead: grep -q absent cloud.txt -> $CHECK (the word was never asked for)" "task check: pass" "qargi feature merge NAME agent/cloud"
x $DA review "done" --branch agent/cloud --done "$CHECK"; is "the stored verdict needs none" 0 "(the word was never asked for)" "as recorded"
x $DA feature merge one agent/cloud; is "and merged, with both commands" 0 "check replaced by the lead: grep -q absent cloud.txt -> $CHECK (the word was never asked for)" "merged agent/cloud"
W=$T/hm; git -C "$R" worktree add -q -b agent/plainly "$W" feature/one; echo y > "$W/plainly.txt"; git -C "$W" add -A; git -C "$W" commit -qm "more by hand"; git -C "$R" worktree remove --force "$W"
x $DA review "done" --branch agent/plainly --done "$CHECK" --why x; is "a branch where nothing failed takes no reason" 2 "has none yet"
x $DA review "done" --branch agent/plainly --done "bash no-such-file.sh"; is "a program that is not there" 1 "exit 127: a program was not found" "task check: FAIL"
git -C "$R" branch -D agent/plainly >/dev/null

echo "== a check that the lead replaces"
REP=$(newrun rep feature/one good "test -e gone.txt"); x $DA review apply "$REP"; is "a check that names a file that never was fails" 1 "task check: FAIL"
x $DA review "done" "$REP" --done "$CHECK"; is "a replacement needs a reason" 2 "needs --why"
x $DA review "done" --branch agent/rep --done "$CHECK"; is "and the run, whose check it is" 1 "is the branch of the run $REP"
x env QARGI_MEMBER_RUN="$REP" $DA review "done" "$REP" --done true --why x; is "a member replaces none" 2 "[member-lead-verb]"
x $DA review "done" "$REP" --done "$CHECK" --why "gone.txt was never part of the task"; is "after a failure it is refused for the same content" 1 "refused [task-check-kept]" "test -e gone.txt"
[ "$(reg "$REP" .done_replaced)" = null ] && ok "and changes nothing" || no "the line of $REP: $(reg "$REP" .)"
fix agent/rep "good, reworked"
x $DA review "done" "$REP" --done "$CHECK" --why "gone.txt was never part of the task"; is "on a new commit it counts" 0 "check replaced by the lead: test -e gone.txt -> $CHECK (gone.txt was never part of the task)" "task check: pass"
[ "$(reg "$REP" '.done_replaced[0] | [.old, .new, .why, .by]')" = "$(jq -nc --arg d "$CHECK" '["test -e gone.txt", $d, "gone.txt was never part of the task", "lead-one"]')" ] && ok "the registry keeps both and the reason" || no "the line of $REP: $(reg "$REP" .)"
grep -q "review:done-named.*test -e gone.txt" "$T/s/audit.log" && ok "and the audit log" || no "no audit line"
x $DA review check "$REP/out"; ! grep -q task-block-changed <<<"$out" && ok "the task block of the run is still the one prepare wrote" || no "review check: $out"
x $DA feature merge one agent/rep; is "the merge shows it" 0 "check replaced by the lead: test -e gone.txt -> $CHECK" "merged agent/rep"
for r in "$GOOD" "$BAD" "$OLD" "$REP" "$NONE" "$CUT" "$PROF" "$Q1" "$Q2"; do $DA local clean "$r" >/dev/null 2>&1 || $DA local clean "$r" --discard >/dev/null 2>&1; done
$DA feature sync one >/dev/null 2>&1; $DA feature verify one >/dev/null 2>&1
x $DA feature finish one; is "and so does the plan of the finish" 0 "check replaced by the lead: test -e gone.txt -> $CHECK (gone.txt was never part of the task)" "check replaced by the lead: grep -q absent cloud.txt -> $CHECK (the word was never asked for)" \
  "  tasks: needs words: " "needs the owner's words: tasks" "plan token:"

echo "== a failure that is recorded for the content"
hand() { # BRANCH FROM TEXT: a commit made by hand on a new BRANCH
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q -b "$1" "$w" "$2"; echo "$3" > "$w/work.txt"; echo "$3" > "$w/${1##*/}.txt"; git -C "$w" add -A; git -C "$w" commit -qm "work of ${1##*/}"
  git -C "$R" worktree remove --force "$w"
}
$DA feature start fl >/dev/null 2>&1 || no "setup: feature fl"; f0=$(head_of feature/fl)
D1=$(newrun dup feature/fl bad); x $DA review apply "$D1"; [ "$rc" = 1 ] || no "setup: dup"
D2=$(newrun dup feature/fl bad true); x $DA review apply "$D2" --branch agent/dup2
is "a second run with the same content and an easier check does not get past the failure" 1 "another check of this tree failed before" "task check: FAIL"
x $DA feature merge fl agent/dup2; is "and is not merged" 1 "refused [task-check-failed]" "agent/dup2 --done '$CHECK'"
hand agent/cl feature/fl bad; x $DA review "done" --branch agent/cl --done "$CHECK"; [ "$rc" = 1 ] || no "setup: cl: $out"
git -C "$R" branch lead/cl agent/cl
x $DA feature merge fl lead/cl; is "nor cloud work under a name outside agent/" 1 "refused [task-check-failed]"
git -C "$R" branch lead/reb "$(git -C "$R" commit-tree -p feature/fl -m "the work, reworded" "agent/dup^{tree}")"
x $DA feature merge fl lead/reb; is "nor the content of a run in a commit of the lead's" 1 "refused [task-check-failed]"
[ "$(head_of feature/fl)" = "$f0" ] && ok "and the feature did not move" || no "feature/fl moved"
hand lead/own feature/fl good
x $DA feature merge fl lead/own; is "a branch of the lead's that nothing was checked on is merged, and the output says so" 0 "no task check: nothing was checked at $(head_of lead/own | cut -c1-12)" "merged lead/own"
hand feature/own2 feature/fl good
x $DA feature merge fl feature/own2; is "also a feature that nothing was checked on" 0 "no task check: nothing was checked at $(head_of feature/own2 | cut -c1-12)"
W=$T/fl; git -C "$R" worktree add -q "$W" feature/fl; git -C "$W" merge -q -X theirs --no-ff -m "Merge by hand" agent/cl; git -C "$R" worktree remove --force "$W"
x $DA feature verify fl; is "after a merge by hand feature verify finds the failure of work without a run" 1 "refused [verify-not-finishable]" "task-check-failed"
$DA feature verify fl --checkpoint >/dev/null 2>&1
for r in "$D1" "$D2"; do $DA local clean "$r" --discard >/dev/null 2>&1; done
x $DA feature finish fl; is "and so does feature finish" 1 "refused [task-check-failed]" "qargi review done --branch feature/fl --done '$CHECK'"
fix feature/fl good
x $DA feature finish fl --dry-run; is "a mend is not enough" 1 "task-check-failed"
x $DA review "done" --branch feature/fl --done "$CHECK"; is "the check passes on it, by the command of the refusal" 0 "task check: pass" "the merge or finish that asked for this check"
$DA feature verify fl >/dev/null 2>&1
x $DA feature finish fl; grep -q "task-check\|tasks: needs words" <<<"$out" && no "finish after the mend: rc=$rc $out" || ok "and clears it, with nothing to ask"

echo "== a reason that comes too late"
$DA feature start lt >/dev/null 2>&1 || no "setup: feature lt"
hand agent/lt feature/lt bad; x $DA review "done" --branch agent/lt --done "$CHECK"; [ "$rc" = 1 ] || no "setup: lt: $out"
fix agent/lt "good now"
git -C "$R" branch agent/ltwo "$(git -C "$R" commit-tree -p feature/lt -m "the same content" "agent/lt^{tree}")"
x $DA review "done" --branch agent/ltwo --done "test -e lt.txt"; is "a check recorded where nothing had failed" 0 "task check: pass"
x $DA review "done" --branch agent/lt --done "test -e lt.txt" --why "the word is allowed"; is "takes no reason afterwards, and says so" 3 "so --why is not taken"
x $DA feature merge lt agent/lt; is "and the failure stays" 1 "refused [task-check-failed]" "$CHECK"

[ $fail = 0 ] && echo "task check flow tests passed" || { echo "task check flow tests FAILED"; exit 1; }

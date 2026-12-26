#!/usr/bin/env bash
# `qargi feature review` when something goes wrong on the way: a reviewer that dies, leaves no report or never starts, a head that moves meanwhile and a feature
# behind develop leave no mark, say what to do, and the same command goes on.
# Offline, scratch homes only (tests/feature_review_setup.sh). Run: tests/test_feature_review_fail.sh
set -u
cd "$(dirname "$0")/.." || exit 1
fail=0 rc=0
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=feature_review_setup.sh
. tests/feature_review_setup.sh

# --- a failure in the middle leaves no mark and can be run again
feature mid 'echo mid > mid.txt'; m=$(marks)
echo 'exit 7' > "$T/reviewer"; review mid
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-not-taken ] && saw 'has no sign-off \(reviewer\)' && [ "$(marks)" = "$m" ] && [ "$(open_runs)" = 1 ]; } && ok "a reviewer that dies: no mark, the run kept to look at" || no "dies: rc=$rc $(open_runs) $(out)"
MR=$(jq -r .run "$T/s/history/signoff/app-mid.json")
says accept; "$DA" local report "$MR" --force < "$T/report" >/dev/null 2>&1; review mid
{ [ "$rc" = 1 ] && [ "$(marks)" = "$m" ]; } && ok "a report put into the run of a reviewer that died is no sign-off" || no "own report: rc=$rc $(marks) $(out)"
review mid --again; { saw 'its report on [0-9a-f]{12} (says accept and is in the history without the mark|could not be written)' && [ "$rc" = 0 ] && [ "$(marks)" = $((m + 1)) ] && [ "$(open_runs)" = 0 ]; } && ok "--again says what became of that report, drops the run and asks a new reviewer" || no "after a death: rc=$rc $(out)"
feature mid2 'echo mid2 > mid2.txt'; m=$(marks)
: > "$T/reviewer"; review mid2; { [ "$rc" = 1 ] && [ "$(marks)" = "$m" ]; } && ok "a reviewer without a report: no mark" || no "no report: rc=$rc $(out)"
says accept; waits
old=$(tip mid2); git -C "$R" branch -q agent/mid2-task feature/mid2; commit_on "$R" agent/mid2-task 'echo task > task.txt'
later mid2   # a run without a report is dropped by the next call
"$DA" feature merge mid2 agent/mid2-task --project app > "$T/o" 2>&1 || no "(setup) merge of a task: $(cat "$T/o")"
echo go > "$T/gate"; wait "$BG"; rc=$?
{ [ "$rc" = 1 ] && [ "$(tip mid2)" != "$old" ] && grep -qF 'has no sign-off (head-moved)' "$T/bg.out" && [ "$(marks)" = "$m" ]; } && ok "a head that moves while the review runs: no mark" || no "moved: rc=$rc $(marks) $(cat "$T/bg.out")"
jq -c --arg h "$old" 'select(.signoff) | del(.signoff) | .id = "00000000000000fe" | .slug = "finds-one" | .verdict = "revise" | .base = "feature/mid2" | .base_sha = $h' "$HF" | head -1 >> "$HF"
says accept; review mid2
grep -qF "An earlier review of this branch, at ${old:0:12}, says revise (finds-one" "$T/prompt" && ok "the reviewer of a new head is told of a revise of an older one" || no "earlier: $(grep -n earlier "$T/prompt")"
{ [ "$rc" = 0 ] && saw "the open review was of ${old:0:12}" && [ "$(marks)" = $((m + 1)) ] && [ "$(jq -rs 'map(select(.signoff)) | last | .signoff.head' "$HF")" = "$(tip mid2)" ] && [ "$(open_runs)" = 0 ]; } \
  && ok "the same command then closes the old run and signs off the new head" || no "after a move: rc=$rc $(open_runs) $(out)"
feature behind 'echo b > b.txt'; commit_on "$R" develop 'echo d > d.txt'; n=$(wc -l < "$T/starts"); review behind
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-behind-develop ] && [ "$(wc -l < "$T/starts")" = "$n" ]; } && ok "a feature behind develop is not reviewed" || no "behind: rc=$rc $(out)"
jq '.models.provider.local = "claude-code"' "$T/c/projects/app.json" > "$T/p" && jq --slurpfile a "$T/c/projects/app.json" '.models.provider = $a[0].models.provider | del(.models.runtime_exec)' "$T/p" > "$T/c/projects/app.new"
cp "$T/c/projects/app.json" "$T/app.keep"; mv "$T/c/projects/app.new" "$T/c/projects/app.json"
"$DA" feature sync behind --project app >/dev/null 2>&1; m=$(marks); review behind
{ [ "$rc" = 1 ] && code | grep -qx signoff-not-taken && [ "$(marks)" = "$m" ]; } && ok "a runtime that does not start: no mark" || no "no start: rc=$rc $(out)"
MR=$(jq -r .run "$T/s/history/signoff/app-behind.json"); "$DA" local report "$MR" < "$T/report" >/dev/null 2>&1; review behind
{ [ "$rc" = 1 ] && [ "$(marks)" = "$m" ] && [ -s "$MR/out/report.md" ]; } && ok "a report the lead put into a run that never started is no sign-off" || no "report of nobody: rc=$rc $(marks) $(out)"
exit "$fail"

#!/usr/bin/env bash
# `qargi feature review` when something goes wrong on the way: a reviewer that dies or leaves no report and a head that moves meanwhile leave no mark, say
# what to do, and the same command goes on.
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
{ [ "$rc" = 1 ] && [ "$(marks)" = "$m" ] && saw 'feature review mid --again keeps it'; } && ok "a report put into the run of a reviewer that died is no sign-off, and the lines name --again" || no "own report: rc=$rc $(marks) $(out)"
review mid --again; { saw 'its report on [0-9a-f]{12} (says accept and is in the history without the mark|could not be written)' && [ "$rc" = 0 ] && [ "$(marks)" = $((m + 1)) ] && [ "$(open_runs)" = 0 ]; } && ok "--again says what became of that report, drops the run and asks a new reviewer" || no "after a death: rc=$rc $(out)"
# one that wrote something and failed before a verdict: it judged nothing, and the next reviewer is shown what it wrote
feature cut 'echo cut > cut.txt'; m=$(marks)
{ echo 'echo "BLOCKER: the file is cut off" > "$final"'; echo 'exit 7'; } > "$T/reviewer"; review cut; says accept; review cut --again
{ [ "$rc" = 0 ] && saw 'its reviewer failed: it judged nothing' && [ "$(marks)" = $((m + 1)) ] && grep -qF '> BLOCKER: the file is cut off' "$T/prompt" && grep -q '^sign-off: accept' <<<"$(note_of cut)" \
    && grep -q '^sign-off: the reviewer of this head failed before it gave a verdict' <<<"$(note_of cut)"; } && ok "--again after a reviewer that failed without a verdict: the later accept counts, and status names both" || no "cut off: rc=$rc $(note_of cut) $(out)"
feature gone 'echo gone > gone.txt'
{ echo 'echo "BLOCKER: the file is gone" > "$final"'; echo 'exit 7'; } > "$T/reviewer"; review gone; "$DA" local clean "$(jq -r .run "$T/s/history/signoff/app-gone.json")" --discard >/dev/null 2>&1
{ [ "$(open_runs)" = 0 ] && jq -e '.failed == true and .verdict == "unknown"' "$T"/s/history/signoff/app-gone.*.kept.json >/dev/null && grep -q '^sign-off: none at this head (the reviewer of this head failed' <<<"$(note_of gone)"; } \
  && ok "clean --discard keeps how its reviewer ended too" || no "discard of a failed one: $(note_of gone)"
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
exit "$fail"

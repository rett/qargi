#!/usr/bin/env bash
# `qargi feature review` and a review that is there already: a revise stands for its head, whatever drops its run (--again, a reviewer that died, a signal), and
# an accept beside it changes nothing; and two leads who ask at once.
# Offline, scratch homes only (tests/feature_review_setup.sh). Run: tests/test_feature_review_again.sh
set -u
cd "$(dirname "$0")/.." || exit 1
fail=0 rc=0
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=feature_review_setup.sh
. tests/feature_review_setup.sh

# --- 1. a revise stands for its head, and nothing drops one unseen
feature kind 'echo k > k.txt'; m=$(marks)
says revise; review kind; { [ "$rc" = 1 ] && [ -z "$(code)" ] && saw '^verdict: revise' && [ "$(marks)" = "$m" ] && [ "$(open_runs)" = 0 ]; } && ok "a revise closes the run and is no sign-off" || no "revise: rc=$rc $(out)"
refused() { # TEXT CODE NAME [OPTION]: the review is refused and nobody is asked
  local n; n=$(wc -l < "$T/starts"); review "${@:3}"; { [ "$rc" = 1 ] && [ "$(code)" = "$2" ] && [ "$(wc -l < "$T/starts")" = "$n" ]; } && ok "$1" || no "$1: rc=$rc $(out)"
}
says accept
refused "the same head is not reviewed again" signoff-revised kind
refused "nor with --again" signoff-revised kind --again
jq -c --arg t "$(git -C "$R" rev-parse "feature/kind^{tree}")" --arg b "$(git -C "$R" rev-parse develop)" \
  '.id = "00000000000000fd" | .verdict = "accept" | .signoff = {head: .base_sha, tree: $t, base: $b, ci_files: []}' "$HF" | tail -1 >> "$HF"
refused "an accept beside it is no sign-off" signoff-disputed kind
refused "and --again does not ask a third reviewer" signoff-disputed kind --again
grep -q '^sign-off: disputed' <<<"$(note_of kind)" && ok "feature status says disputed" || no "disputed: $(note_of kind)"
feature died 'echo d2 > died.txt'; m=$(marks); says revise; echo 'exit 7' >> "$T/reviewer"; review died; [ "$rc" = 1 ] || no "(setup) died: rc=$rc"
grep -q 'a review of this head says revise' <<<"$(note_of died)" && ok "the revise of a reviewer that then died is in view at once" || no "died, note: $(note_of died)"
says accept; DR=$(jq -r .run "$T/s/history/signoff/app-died.json"); run "$DA" local run "$DR" --again
{ [ "$rc" = 1 ] && [ "$(code)" = clean-review-open ] && [ "$(open_runs)" = 1 ]; } && ok "qargi local run --again does not put another report in its place" || no "local run --again: rc=$rc $(out)"
refused "--again asks nobody" signoff-revised died --again
{ [ "$(open_runs)" = 0 ] && [ "$(marks)" = "$m" ] && grep -q 'a review of this head says revise' <<<"$(note_of died)" && grep -q '^verdict: revise' "$T"/s/history/signoff/app-died.*.report.md; } \
  && ok "and keeps it, text and verdict, before the run is dropped" || no "died, --again: $(note_of died)"
refused "a second --again is refused as the first" signoff-revised died --again
feature hurry 'echo h > h.txt'; says accept; waits; n=$(wc -l < "$T/starts")
setsid "$DA" feature review hurry --project app --scratch "$T/scr" > "$T/bg.out" 2>&1 & BG=$!
wait_until '[ "$(wc -l < "$T/starts")" -gt '"$n"' ]' 60
kill -TERM "$BG"; wait "$BG"; rc=$?   # the reviewer still waits: the verb ends without it
{ [ "$rc" = 143 ] && grep -qF 'interrupted: no sign-off was written' "$T/bg.out" && grep -q '^sign-off: a review of this head is open' <<<"$(note_of hurry)"; } && ok "a signal stops the reviewer and the verb at once" || no "signal: rc=$rc $(cat "$T/bg.out")"
"$DA" local clean "$(jq -r .run "$T/s/history/signoff/app-hurry.json")" --discard >/dev/null 2>&1
feature gone 'echo gone > gone.txt'
{ echo 'echo "BLOCKER: the file is gone" > "$final"'; echo 'exit 7'; } > "$T/reviewer"; review gone; "$DA" local clean "$(jq -r .run "$T/s/history/signoff/app-gone.json")" --discard >/dev/null 2>&1
{ [ "$(open_runs)" = 0 ] && jq -e '.failed == true and .verdict == "unknown"' "$T"/s/history/signoff/app-gone.*.kept.json >/dev/null && grep -q '^sign-off: none at this head (the reviewer of this head failed' <<<"$(note_of gone)"; } \
  && ok "clean --discard keeps how its reviewer ended too" || no "discard of a failed one: $(note_of gone)"

# --- 2. two leads
feature pair 'echo p > p.txt'; says accept; waits
later pair
review pair; { [ "$rc" = 1 ] && saw 'another review of feature/pair is running'; } && ok "a second review of the same feature waits for no one: it is refused" || no "two at once: rc=$rc $(out)"
QARGI_LEAD=lead-two review pair; [ "$rc" = 1 ] && ok "and so is another lead's" || no "another lead: rc=$rc $(out)"
echo go > "$T/gate"; wait "$BG"; rc=$?; [ "$rc" = 0 ] && ok "(control) the first one ends with its sign-off" || no "the first: rc=$rc $(cat "$T/bg.out")"

# --- 3. a revise that comes in while the reviewer works
feature meet 'echo m > meet.txt'; says accept; waits; later meet
jq -c --arg h "$(tip meet)" 'select(.entry_kind == "review") | del(.signoff) | .id = "00000000000000fc" | .slug = "found-it" | .verdict = "revise" | .base = "feature/meet" | .base_sha = $h' "$HF" | head -1 >> "$HF"
echo go > "$T/gate"; wait "$BG"; rc=$?
{ [ "$rc" = 1 ] && grep -q '^verdict: accept' "$T/bg.out" && grep -q '"code":"signoff-disputed"' "$T/bg.out" && grep -q '^sign-off: disputed' <<<"$(note_of meet)"; } \
  && ok "an accept taken in beside a revise ends with exit 1" || no "accept beside a revise: rc=$rc $(cat "$T/bg.out")"
exit "$fail"

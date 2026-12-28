#!/usr/bin/env bash
# The finish in two halves (lib/finish_request.sh) when something changed or is not known: the gate runs again before a request, nothing is dropped or landed while origin may hold the
# merge, a qargi that does not know the record stops at it, and two finishes at the same time do not harm each other. Offline, scratch homes only. Run: tests/test_finish_request_doubt.sh
# shellcheck disable=SC2154  # rc and fail are set by the files sourced below
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_request_setup.sh
. tests/finish_request_setup.sh

ready fa 'echo a > a.txt'; ready fb 'echo b > b.txt'; fa=$(tip feature/fa) d0=$(tip develop)
plan fb; tokb=$TOK; plan fa; tok=$TOK
keep() { mkdir "$T/$1"; cp -a "$HOME" "$R" "$O" "$M" "$T/$1/"; }
back() { rm -rf "$HOME" "$R" "$O" "$M"; cp -a "$T/$1/." "$T/"; }
sent() { cat "$K"/*.state.json | jq -s 'map(.sent | length) | add'; }
# killed FILE a|b TEXT ARGS...: a copy of the tool is killed after or before the first line of FILE with TEXT
mkdir "$T/cut" && cp -a "$ROOT/bin" "$ROOT/lib" "$ROOT/VERSION" "$T/cut/"
killed() {
  local f=$1 at=$2 text=$3 l; shift 3
  l=$(grep -nF -- "$text" "$ROOT/lib/$f" | head -n 1); l=${l%%:*}
  awk -v l="${l:-0}" -v at="$at" 'NR == l && at == "b" { print "kill -9 $$" } { print } NR == l && at == "a" { print "kill -9 $$" }' "$ROOT/lib/$f" > "$T/cut/lib/$f"
  run "$T/cut/bin/qargi" feature finish fa "$@"; cp "$ROOT/lib/$f" "$T/cut/lib/$f"
  [ "$rc" = 137 ] || no "(setup) it was not killed at: $text: rc=$rc $(out)"
}
# asks CODE WHAT [ARGS]: the finish of fa is refused with CODE, sends nothing, keeps the merge and names the way out
asks() {
  local want=$1 what=$2 was; shift 2; was=$(sent); finish fa "$@"
  [ "$rc" = 1 ] && [ "$(code)" = "$want" ] && [ "$(sent) $(tip "$NX") $(tip develop)" = "$was $ME $d0" ] && saw 'give-up gives it up' && ok "$what: $want, and nothing is sent" || no "$what: rc=$rc code=$(code) sent=$(sent), was $was $(out)"
}
goes() { local was; was=$(sent); finish fa "${@:2}"; [ "$rc" = 0 ] && [ "$(sent)" = $((was + 1)) ] && [ "$(req new)" = "$ME" ] && ok "$1" || no "$1: rc=$rc sent=$(sent), was $was $(out)"; }
keep ready

# --- the gate of the first half before a request that goes out late or anew
killed finish_request.sh b '  for m in $(jq -r' --plan "$tok"; ME=$(tip "$NX"); [ "$(rec_of fa .phase)" = placed ] || no "(setup) placed: $(rec_of fa .phase)"
review fa revise; rules person finish '"ask"'; asks finish-needs-review "cut off before the request, the review revised and the rule at ask"
refuses push-request-no-finish "" "  and push-request develop does not send it either" develop fa
back ready; half fa; mine=$ME; keep half
outside tip-moved; rules person finish '"ask"'; keep moved; review fa revise; asks finish-needs-review "the same before a new request after tip-moved"
refuses push-request-no-finish "" "  and by hand" develop fa
back moved; asks finish-needs-words "the rule at ask alone"; TOK=$(token)
asks finish-needs-words "  a token without words" --plan "$TOK"; asks plan-stale "  another token" --plan "$tok" --approved "yes"
goes "  with the words of the owner the new request goes" --plan "$TOK" --approved "yes, send it"
[ "$(rec_of fa '.ctx.facts | "\(.words) \(.unmet) \(.without_review)"')" = "true rule false" ] && grep '"feature:finish-begin"' "$S/audit.log" | tail -n 1 | grep -q '"approved":"yes, send it"' && ok "  and they are in the record and in the audit log" || no "facts: $(rec_of fa .ctx.facts)"
outside tip-moved; goes "  they still stand for that condition"
outside tip-moved; answers '.branches.develop_deploys = true'; asks finish-needs-words "  and for no other"
back moved; review fa revise; finish fa --without-review; TOK=$(token); [ "$rc" = 1 ] && [ -n "$TOK" ] && saw 'without a review' || no "(setup) without a review: rc=$rc $(out)"
goes "a revised review: only words for a finish without one send it" --without-review --plan "$TOK" --approved "without a review"
back half; outside malformed; goes "with nothing changed a new request needs no words"

# --- origin may hold the merge
there() { git -C "$O" fetch -q "$R" "$ME"; git -C "$O" update-ref refs/heads/develop "$ME"; }
stands() { [ "$(tip develop) $(tip "$NX") $(rec_of fa .phase)" = "$d0 $ME sent" ]; }
back half; there; answer run-failed develop "$ME"; keep failed
finish fa; [ "$rc" = 4 ] && stands && saw 'origin-has or --origin-lacks' && ok "run-failed without pushed: a person looks" || no "run-failed: rc=$rc $(out)"
finish fa --give-up; [ "$rc" = 4 ] && stands && ok "  it is not given up" || no "run-failed, give up: rc=$rc $(out)"
answer pushed develop "$ME" "{\"origin\":\"$ME\"}"; finish fa; [ "$rc" = 0 ] && landed fa "$ME" && ok "  a late pushed lands it" || no "late pushed: rc=$rc $(out)"
back failed; git -C "$R" fetch -q origin; finish fa; [ "$rc" = 0 ] && landed fa "$ME" && ok "  and so does origin's develop once it is here" || no "fetched: rc=$rc $(out)"
looked() { pr looked develop --commit "$ME"; pr looked develop --commit "$ME" --plan "$(token)" --approved "I looked"; [ "$rc" = 0 ] || no "(setup) looked: rc=$rc $(out)"; }
back half; answer shape develop "$ME"; x=$(printf 'f%031x' "$NUM"); jq -c --arg n "$x" '.nonce = $n | .word = "pushed"' "$M/$NUM-result-"*.txt > "$T/two" && mv "$T/two" "$M/$NUM-result-$x.txt"
looked; finish fa; [ "$rc" = 4 ] && stands && [ "$(tip feature/fa)" = "$fa" ] && ok "pushed and shape with one number, looked at: it does not land" || no "contradiction: rc=$rc $(out)"
back half; there; outside unclear; looked; pr develop fa --commit "$ME"; outside tip-moved
finish fa --give-up; [ "$rc" = 1 ] && stands && saw 'origin-has or --origin-lacks' && ok "unclear, looked at, then tip-moved: --give-up does not drop it" || no "unclear, give up: rc=$rc $(out)"
finish fa; [ "$rc" = 0 ] && outside && finish fa && [ "$rc" = 0 ] && landed fa "$ME" && ok "  a new request finds it at origin, and it lands" || no "unclear, anew: rc=$rc $(out)"

# --- a qargi that does not know the record
if git -C "$ROOT" cat-file -e 20a4b3814116b0742f76482b5a158edd90047035 2>/dev/null; then
  mkdir "$T/old"; git -C "$ROOT" archive 20a4b3814116b0742f76482b5a158edd90047035 bin lib VERSION | tar -x -C "$T/old"
  back half; f=$I/app-feature-fa.json; before=$(sha256sum < "$f")
  for at in old new; do
    [ "$at" = old ] || there
    run "$T/old/bin/qargi" feature finish fa; TOK=$(token); [ -z "$TOK" ] || run "$T/old/bin/qargi" feature finish fa --plan "$TOK" --approved "yes"
    [ "$rc" = 1 ] && [ "$(sha256sum < "$f")" = "$before" ] && stands && saw 'Nothing was changed' && ok "a qargi without this finish stops at the record, with origin's develop at the $at commit" || no "qargi without it, $at: rc=$rc $(rec_of fa .phase) $(out)"
  done
  answer pushed develop "$ME" "{\"origin\":\"$ME\"}"; finish fa; [ "$rc" = 0 ] && landed fa "$ME" && ok "  and this one lands it after that" || no "after the other one: rc=$rc $(out)"
else echo "skip: the commit 20a4b381 is not in this clone, so no qargi without this finish is run"; fi

# --- two finishes at the same time: the other begins between the checks and the record
back ready; awk -v q="$ROOT/bin/qargi feature finish fb --plan $tokb" '/^      fr_write "\$h" "\$d0"/ { print q " >/dev/null 2>&1" } { print }' "$ROOT/lib/feature.sh" > "$T/cut/lib/feature.sh"
run "$T/cut/bin/qargi" feature finish fa --plan "$tok"; cp "$ROOT/lib/feature.sh" "$T/cut/lib/feature.sh"; ME=$(tip "$NX")
[ "$rc" = 1 ] && [ "$(code)" = develop-next-busy ] && saw 'feature/fb' && ! saw 'remove' && [ "$(rec_of fa .phase) $(rec_of fb '.phase + " " + .merge')" = "none sent $ME" ] && ok "two at once: one goes, the other is told which one waits" || no "two at once: rc=$rc code=$(code) fa=$(rec_of fa .phase) fb=$(rec_of fb .phase) $(out)"
outside; finish fb; [ "$rc" = 0 ] && landed fb "$ME" && ok "  and the one that went lands" || no "two at once, landed: rc=$rc $(out)"

# --- cut off where a person or a giving up was noted
ME=$mine; back half; there; outside unclear; plan fa --origin-has; killed finish_request.sh a '  fr_ask end --arg merge' --origin-has --plan "$TOK" --approved "I looked, it is there"
finish fa; [ "$rc" = 0 ] && landed fa "$ME" && grep '"feature:finish-looked"' "$S/audit.log" | grep -q 'I looked, it is there' && ok "killed after the words of a person were taken: the audit log has them" || no "looked, killed: rc=$rc $(tail -2 "$S/audit.log") $(out)"
back half; outside tip-moved; was=$(sent); killed finish_request.sh b '  merge_forget "$k"' --give-up; finish fa
[ "$rc" = 0 ] && [ "$(sent) $(tip "$NX") $(rec_of fa .phase) $(tip develop)" = "$was none none $d0" ] && ok "a giving up that was killed goes on, and the merge is not requested again" || no "given up, killed: rc=$rc sent=$(sent), was $was $(rec_of fa .phase) $(out)"

# --- a note in the journal, and a workspace without the branch
back half; run "$DA" ref note push/develop-next; [ "$rc" = 0 ] || no "(setup) ref note: $(out)"; outside tip-moved; goes "qargi ref note of the waiting merge does not end its proof"
git -C "$R" update-ref -d refs/heads/feature/fa; run "$DA" marshal check fa; ! saw 'abandoned' && saw 'waits for origin' && ok "without the branch the feature is not called abandoned while its finish waits" || no "ghost: rc=$rc $(out)"
outside shape; finish fa; [ "$rc" = 1 ] && saw 'there is no feature/fa here' && [ "$(rec_of fa .phase)" = none ] && ok "  and the drop does not say that it is as it was" || no "drop without the branch: rc=$rc $(out)"

[ "$fail" = 0 ] && echo "test_finish_request_doubt: all passed"
exit "$fail"

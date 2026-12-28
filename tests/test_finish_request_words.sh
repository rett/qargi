#!/usr/bin/env bash
# What the owner's words cover in the finish in two halves (lib/finish_request.sh, fr_gate): the failed conditions that a plan showed, never the next state, a condition that nobody could
# check, or a request after a drop that failed. Offline, scratch homes only. Run: tests/test_finish_request_words.sh
# shellcheck disable=SC2034,SC2154  # shares its variables with the files sourced below
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_request_setup.sh
. tests/finish_request_setup.sh

ready fa 'echo a > a.txt'; d0=$(tip develop); keep ready; half fa; keep half; outside tip-moved; rules person finish '"ask"'; keep moved
unread() { NUM=$((NUM + 1)); printf '{\n' > "$M/$NUM-result-$(printf 'e%031x' "$NUM").txt"; }
back half; outside tip-moved; : > "$R/.git/$NEXT.lock"; finish fa --give-up; rm "$R/.git/$NEXT.lock"; [ "$rc" = 1 ] && [ "$(rec_of fa .dropping)" = given-up ] || no "(setup) a drop that failed: rc=$rc $(out)"
unread; keep dropping; WAY='cannot be given up'
rules person finish '"ask"'; asks finish-needs-words "a give-up that failed, then an answer that cannot be read, the rule at ask"
back dropping; review fa revise; asks finish-needs-review "  the review revised"; finish fa --give-up; [ "$rc" = 1 ] && [ "$(tip "$NX")" = "$ME" ] && ok "  and it is not given up, as the line said" || no "give up, unread: rc=$rc $(out)"
back dropping; goes "  with nothing changed the request goes"; WAY='give-up gives it up'
mkdir "$T/blind"; printf '#!/bin/sh\ncase " $* " in *finish_auto.py*) exit 1;; esac\nexec %q "$@"\n' "$(command -v python3)" > "$T/blind/python3"; chmod +x "$T/blind/python3"
back half; outside tip-moved; review fa revise; keep revised; path=$PATH PATH=$T/blind:$PATH
asks finish-needs-review "a revised review and conditions that cannot be checked"; TOK=$(token); asks finish-needs-review "  general words are none for the review" --plan "${TOK:-none}" --approved "yes"
finish fa --without-review; TOK=$(token); goes "  words for a finish without one send it" --without-review --plan "$TOK" --approved "without a review"
outside tip-moved; asks finish-needs-review "  once: nobody knows what changed since"; PATH=$path
back revised; mv "$HF" "$HF.away"; ln -s "$HF.away" "$HF"; finish fa --without-review; saw 'review: missing: this condition cannot be checked' || no "(setup) the history is read: $(out)"
goes "one condition that cannot be checked: words for it send it" --without-review --plan "$(token)" --approved "without a review"; outside tip-moved; asks finish-needs-review "  once"
left() { jq --arg l "$1" '.skips = ["a", "b", "c", "d", "e", $l]' "$S/releases/app-feature_fa.json" > "$T/f" && cp "$T/f" "$S/releases/app-feature_fa.json"; }
back half; outside tip-moved; left f; asks finish-needs-words "lines that the suite did not run"; goes "  words for them send it" --plan "$(token)" --approved "yes"
outside tip-moved; goes "  they still stand for the same lines"; outside tip-moved; left g; asks finish-needs-words "  and not for others, though the text is the same"
back half; outside tip-moved; was=$d0
for x in one two; do
  d0=$(git -C "$R" commit-tree "$was^{tree}" -p "$was" -m "$x"); git -C "$R" update-ref refs/heads/develop "$d0"; asks finish-needs-words "develop here moved, commit $x"; saw "is at $d0" || no "the commit is not named: $(out)"
  [ "$x" = two ] || { goes "  words for it send it" --plan "$(token)" --approved "yes"; outside tip-moved; }
done; d0=$was
back moved; jq '.result = "fail"' "$S/releases/app-feature_fa.json" > "$T/f" && cp "$T/f" "$S/releases/app-feature_fa.json"; asks finish-suite-unproven "a later run of the head failed: no words are asked for"; [ -z "$(token)" ] || no "a token for words that cannot help: $(out)"
back ready; rules person finish '"ask"'; plan fa --keep; answers '.branches.develop_deploys = true'; finish fa --keep --plan "$TOK" --approved "yes"; [ "$rc" = 0 ] && ME=$(tip "$NX") || no "(setup) first half with words: rc=$rc $(out)"
[ "$(rec_of fa '.ctx.facts.asked | split("\n") | map(split(":")[0]) | join(",")')" = "  rule" ] && ok "a condition that began to fail after the plan is not kept as allowed" || no "asked: $(rec_of fa .ctx.facts)"
outside tip-moved; asks finish-needs-words "  a new request asks for it"; answers '.branches.develop_deploys = false'; goes "  and the one that was shown stays allowed"

[ "$fail" = 0 ] && echo "test_finish_request_words: all passed"
exit "$fail"

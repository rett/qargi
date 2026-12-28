#!/usr/bin/env bash
# The owner's words for `qargi feature finish` do not replace a missing sign-off (lib/feature.sh auto_gate, noreview_plan, auto_resume_gate): it is refused as
# finish-needs-review, unless --without-review is given in the plan and the apply, under the plan token, with words. Also for a join and for the completion of a
# cut-off finish; one whose record is of an older qargi is completed with words as it began.
# Offline: a bare repository is the origin. Scratch homes only. Run: tests/test_finish_no_review.sh
# shellcheck disable=SC2154  # rc and fail are set by finish_auto_setup.sh and fixtures.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_auto_setup.sh
. tests/finish_auto_setup.sh
log=$S/audit.log W="yes, finish it"
stays() { [ "$rc" = 1 ] && [ "$(code)" = "$2" ] && [ "$(state "$1")" = "$s0" ]; }   # NAME CODE: refused, and nothing moved since s0
gone() { [ "$rc" = 0 ] && [ "$(tip "feature/$1")" = none ] && [ "$(otip develop)" = "$(tip develop)" ]; }
ends() { jq -r --arg n "app $1 " 'select((.verb | startswith("feature:finish")) and (.detail | startswith($n))) | "\(.verb)|\(.approved)|\(.detail | sub("^.* review "; ""))"' "$log"; }

feature na 'echo a > a.txt'; verify na; plan na; plain=$TOK; s0=$(state na)
saw "^the owner's words do not stand for the missing review; only when the owner says exactly that, a finish without a review: qargi feature finish na --without-review shows its plan$" && ! saw 'without-review --plan' \
  && ok "the plan says that a yes does not stand for the review, and names the option" || no "plan: $(out)"
finish na --plan "$plain" --approved "$W"
stays na finish-needs-review && saw 'qargi feature review NAME' && saw 'qargi feature finish NAME --without-review' && saw "the owner's words were given for the finish, not for one without a review" \
  && ok "with the owner's words alone it is refused, and the refusal says how to get the review and names the option" || no "words alone: rc=$rc $(out)"
finish na --dry-run --plan "$plain" --approved "$W"; stays na finish-needs-review && ok "  a dry run says the same" || no "dry run: rc=$rc $(out)"
finish na --without-review --plan "$plain" --approved "$W"; stays na plan-stale && ok "the token of a plan without the option does not cover it" || no "token without the option: rc=$rc $(out)"
plan na --without-review; opt=$TOK
[ "$opt" != "$plain" ] && saw "^asks the owner for a finish without a review: nobody has signed off $(tip feature/na | cut -c1-7) of feature/na \(none at this head: " && saw '^what a yes covers: a finish without a review: ' \
  && saw "^plan token: $opt   \(apply with: qargi feature finish na --without-review --plan $opt --approved \"\.\.\.\"\)$" && ok "with the option the plan asks for a finish without a review" || no "plan with the option: $(out)"
finish na --plan "$opt" --approved "$W"; stays na plan-stale && ok "and its token serves no finish without the option" || no "option left out: rc=$rc $(out)"
finish na --without-review --plan "$opt"; stays na finish-needs-words && grep -q 'conditions=review"' "$T/e" && ok "the option without the owner's words is refused" || no "option without words: rc=$rc $(out)"

# a review that arrives after the plan
cp "$HF" "$T/hf"; review na revise; finish na --without-review --plan "$opt" --approved "$W"
stays na plan-stale && ok "a revise after the plan voids the words" || no "revise after the plan: rc=$rc $(out)"
plan na --without-review; saw '^asks the owner for a finish without a review: .* \(.*revise' && ok "  and the question of a new plan names it" || no "plan after a revise: $(out)"
cp "$HF" "$T/revised"; cp "$T/hf" "$HF"; mkdir -p "$R/.git/hooks"; printf '#!/bin/sh\ncp "%s" "%s"\n' "$T/revised" "$HF" > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"
finish na --without-review --plan "$opt" --approved "$W"; rm "$R/.git/hooks/commit-msg"
stays na finish-needs-review && saw 'what the reviews say of this head changed since the plan' && ok "also one that arrives while the merge is made" || no "revise at the merge: rc=$rc $(out)"
cp "$T/hf" "$HF"; finish na --without-review --plan "$opt" --approved "$W"
gone na && saw "^note: feature/na goes without a review, on the owner's words for that \(review: missing: none at this head" && ok "with the option and the words it goes" || no "finish: rc=$rc $(out)"
said="$W|none, with the owner's words for a finish without a review, unmet review"
[ "$(ends na)" = "feature:finish-begin|$said"$'\n'"feature:finish|$said" ] && [ "$("$DA" report approvals --project app --json | jq -c '.finishes[0] | [.with_words, .asked.no_sign_off, .asked.without_review]')" = "[1,1,1]" ] \
  && ok "both audit lines name it, and the report counts it" || no "audit: $(ends na)"

feature nb 'echo b > b.txt'; verify nb; review nb; plan nb --without-review
saw '^note: --without-review does nothing here: the head has a sign-off$' && saw '^needs no words of the owner' && ! saw 'without-review --plan' && finish nb --plan "$TOK"
gone nb && [ "$(ends nb | tail -n 1 | grep -c "by qargi's rule$")" = 1 ] && ok "a head with a sign-off needs no option, and none is written down" || no "signed: rc=$rc $(out)"
run "$DA" feature status nb --without-review; [ "$rc" = 2 ] && ok "no other verb takes it" || no "another verb: rc=$rc $(out)"

# a join with work of its own
for n in ja jb; do feature $n "echo $n > $n.txt"; review $n; done
"$DA" feature start nj >/dev/null 2>&1; for n in ja jb; do "$DA" feature merge nj feature/$n >/dev/null 2>&1; done; commit_on feature/nj 'echo own > own.txt'; verify nj
plan nj; s0=$(state nj); finish nj --plan "$TOK" --approved "$W"; stays nj finish-needs-review && ok "a join that needs a review of its own is refused with words" || no "join: rc=$rc $(out)"
plan nj --without-review; finish nj --without-review --plan "$TOK" --approved "$W"; gone nj && [ "$(tip feature/ja)$(tip feature/jb)" = nonenone ] && ok "  and goes with the option" || no "join with the option: rc=$rc $(out)"

# the completion of a finish that was cut off after its push
cut_off() { plan "$1" --without-review; PUSH_MODE=lie finish "$1" --without-review --plan "$TOK" --approved "$W"; [ "$rc" = 1 ] && [ -e "$S/finish-intent/app-feature-$1.json" ] || no "(setup) $1 was not cut off: rc=$rc $(out)"; plan "$1"; s0=$(state "$1"); }
feature nc 'echo c > c.txt'; verify nc; cut_off nc
saw "^asks the owner for a finish without a review" && saw "^plan token: $TOK   \(apply with: qargi feature finish nc --without-review --plan $TOK --approved" && ok "the plan of the completion asks for the same" || no "plan of the completion: $(out)"
finish nc --plan "$TOK" --approved "$W"; stays nc finish-needs-review && ok "words without the option complete no finish that was begun with it" || no "completion without the option: rc=$rc $(out)"
finish nc --without-review --plan "$TOK" --approved "$W"; gone nc && [ "$(ends nc | tail -n 1)" = "feature:finish|$said" ] && ok "  with it they do" || no "completion: rc=$rc $(out) $(ends nc)"
feature nd 'echo d > d.txt'; verify nd; cut_off nd; f=$S/finish-intent/app-feature-nd.json; jq 'del(.ctx.facts.without_review)' "$f" > "$T/i" && cat "$T/i" > "$f"
plan nd; ! saw 'without-review' && finish nd --plan "$TOK" --approved "$W"; gone nd && ok "a finish that an older qargi began is completed with words as before" || no "older record: rc=$rc $(out)"
exit $fail

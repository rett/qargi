#!/usr/bin/env bash
# The completion of a finish that was cut off (lib/feature.sh auto_resume_gate), and joins, without the owner's words: a finish that began without words is completed
# without them, by its line in the audit log and the merge develop holds, whatever the conditions say by then; one that began with words, or that no line shows,
# is refused as finish-needs-words unless nothing moved here yet and every condition holds. A join is finished when its own sign-off or those of its members count.
# Offline: a bare repository is the origin. Scratch homes only. Run: tests/test_finish_auto_begun.sh
# shellcheck disable=SC2154  # rc and fail are set by finish_auto_setup.sh and fixtures.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_auto_setup.sh
. tests/finish_auto_setup.sh
log=$S/audit.log
cut_off() { # NAME [OPTION...]: a finish of NAME that is cut off after its push; the plan of its completion is in $T/o, its token in TOK
  local n=$1; shift; plan "$n"; d0=$(tip develop); PUSH_MODE=lie finish "$n" --plan "$TOK" "$@"
  [ "$rc" = 1 ] && [ "$(otip develop)" != "$d0" ] && [ "$(tip develop)" = "$d0" ] || no "(setup) the finish of $n was not cut off after its push: rc=$rc $(out)"
  plan "$n"
}

feature ra 'echo a > a.txt'; verify ra; review ra; cut_off ra
saw '^needs no words of the owner: this finish was begun without them, and develop holds its merge$' && saw "^plan token: $TOK   \(apply with: qargi feature finish ra --plan $TOK\)$" && ok "the plan of the completion says that it needs no words" || no "plan: $(out)"
rules person finish '"ask"'; answers '.branches.develop_deploys = true'
m=$(otip develop); finish ra --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip develop)" = "$m" ] && [ "$(tip feature/ra)" = none ] && [ "$(begun)" = 1 ] && grep -q "\"approved\":\"\".*" "$log" \
  && [ "$(jq -r 'select(.verb == "feature:finish") | .detail' "$log")" = "$(jq -r 'select(.verb == "feature:finish-begin") | .detail' "$log")" ] \
  && ok "a finish that began without words is completed without them, also when a rule asks by then, and says what it went by" || no "completed: rc=$rc $(out) $(grep finish "$log")"
norules; answers '.branches.develop_deploys = false'

# no line of the audit log shows it
feature rb 'echo b > b.txt'; verify rb; review rb; cut_off rb; cp "$log" "$T/log"
grep -v 'finish-begin' "$T/log" > "$log"; rules person finish '"ask"'; plan rb
saw "^needs the owner's words: rule$" && ok "without that line the conditions count" || no "plan without the line: $(out)"
s0=$(state rb); finish rb --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && grep -q 'conditions=rule"' "$T/e" && [ "$(state rb)" = "$s0" ] && ok "a completion that no line shows is refused while a condition fails" || no "no line: rc=$rc $(out)"
for wrong in 's/ merge [0-9a-f]*/ merge 1111111111111111111111111111111111111111/' 's/ head [0-9a-f]*/ head 1111111111111111111111111111111111111111/' 's/"approved":""/"approved":"yes"/' 's/app rb merge/app rx merge/'; do
  sed "/app rb merge/{$wrong}" "$T/log" > "$log"; finish rb --plan "$TOK"
  [ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && ok "  a line of another finish does not count ($wrong)" || no "wrong line $wrong: rc=$rc $(out)"
done
run env QARGI_MEMBER_RUN=1 "$DA" feature finish rb --plan "$TOK"; [ "$rc" = 2 ] && [ "$(code)" = member-lead-verb ] && ok "a member run completes no finish without words" || no "member: rc=$rc $(out)"
grep -v 'finish-begin' "$T/log" > "$log"; norules; finish rb --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip feature/rb)" = none ] && ok "with nothing moved here and every condition met it is completed without the line" || no "conditions met: rc=$rc $(out)"

# begun with words
feature rc 'echo c > c.txt'; verify rc; rules person finish '"ask"'; cut_off rc --approved "yes, finish rc"
s0=$(state rc); finish rc --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-review ] && [ "$(state rc)" = "$s0" ] && ok "a finish that began with words is not completed without them while a condition fails" || no "with words: rc=$rc $(out)"
# develop moved here already: the conditions cannot be read of it any more
git -C "$R" update-ref refs/heads/develop "$(otip develop)"; norules; review rc
jq '.done = ["journal", "refs"]' "$S/finish-intent/app-feature-rc.json" > "$T/i" && cat "$T/i" > "$S/finish-intent/app-feature-rc.json"
plan rc; saw "^needs the owner's words: the audit log does not say" && s0=$(state rc) && finish rc --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && grep -q 'conditions=begun"' "$T/e" && [ "$(state rc)" = "$s0" ] && ok "once develop moved here, only the line or the words complete it" || no "moved: rc=$rc $(out)"
finish rc --plan "$TOK" --approved "yes, finish rc"; [ "$rc" = 0 ] && [ "$(tip feature/rc)" = none ] && ok "with words it is completed as before" || no "with words: rc=$rc $(out)"

# --- joins
join() { # JOIN A B: two signed features and the join of them
  feature "$2" "echo $2 > $2.txt"; feature "$3" "echo $3 > $3.txt"; review "$2"; review "$3"
  "$DA" feature start "$1" >/dev/null 2>&1; "$DA" feature merge "$1" "feature/$2" >/dev/null 2>&1; "$DA" feature merge "$1" "feature/$3" >/dev/null 2>&1; verify "$1"
}
join j1 ja jb; plan j1
saw '^  review: a clean join, covered by its members' && ok "the plan of a clean join shows that its members cover it" || no "plan of the join: $(out)"
finish j1 --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip feature/j1)$(tip feature/ja)$(tip feature/jb)" = nonenonenone ] && [ "$(otip develop)" = "$(tip develop)" ] && [ "$(tail -n 1 "$log" | jq -r '.detail | capture("review (?<r>.*), by").r | split(" ") | length')" = 2 ] \
  && ok "a clean join of two signed features is finished without words, and the audit line has both reviews" || no "join: rc=$rc $(out)"
join j2 jc jd; commit_on feature/j2 'echo own > own.txt'; verify j2; plan j2; refused j2 finish-needs-review "" "a join with work of its own and no review of it"
review j2; plan j2; finish j2 --plan "$TOK"; [ "$rc" = 0 ] && [ "$(tip feature/j2)" = none ] && ok "with its own sign-off it is finished" || no "join with work: rc=$rc $(out)"
join j3 je jf; rules person ask_paths '["je.txt"]'; plan j3; refused j3 finish-needs-words paths "a guarded path that a member of the join changed"; norules
review je revise; refused j3 finish-needs-review "" "a revise of a member's head"
exit $fail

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
cut_off() { # NAME [--without-review] [OPTION...]: a finish of NAME that is cut off after its push; the plan of its completion is in $T/o, its token in TOK
  local n=$1 o=''; shift; [ "${1:-}" != --without-review ] || o=$1
  # shellcheck disable=SC2086  # an option or none
  plan "$n" $o; d0=$(tip develop); PUSH_MODE=lie finish "$n" --plan "$TOK" "$@"
  [ "$rc" = 1 ] && [ "$(otip develop)" != "$d0" ] && [ "$(tip develop)" = "$d0" ] || no "(setup) the finish of $n was not cut off after its push: rc=$rc $(out)"
  plan "$n"
}

# lib/approvals_report.py reads the lines that the finish writes: counted JSON FINISHES-LINE OF LEAD STATUS
counted() {
  local got; got=$("$DA" report approvals --project app --json | jq -r '.finishes[0] | "\(.without_words) \(.with_words) \(.not_completed) \(.timed) \(.no_suite_run)"')
  run "$DA" lead status app; [ "$got" = "$1" ] && saw "^  no words .*[:;] $2(;|\$)" && saw '^  rules .*; finishing a feature: (auto|ask);'
}
facts() { # NAME: what the report takes from the last line without words is the merge, the suite run and the head of that finish
  local id; id=$(jq -r --arg n "$1" 'select(.entry_kind == "suite" and .result == "pass" and .name == $n) | .id' "$HF" | tail -n 1)
  [ -n "$id" ] && [ "$(python3 -I -c 'import sys, json; sys.path.insert(0, sys.argv[1]); import approvals_report as R
d = [json.loads(x) for x in open(sys.argv[2])][-1]; print(d["verb"], R.project_of(d), *(R.fact(d, w) for w in ("merge", "head", "suite-run")))' "$ROOT/lib" "$log")" = "feature:finish app $(tip develop) $2 $id" ]
}

feature ra 'echo a > a.txt'; verify ra; review ra; ha=$(tip feature/ra); cut_off ra
saw '^needs no words of the owner: this finish was begun without them, and develop holds its merge$' && saw "^plan token: $TOK   \(apply with: qargi feature finish ra --plan $TOK\)$" && ok "the plan of the completion says that it needs no words" || no "plan: $(out)"
counted "0 0 1 0 0" '1 finish begun and not completed \(ra\)' && ok "the report counts the line of a finish that has begun" || no "report of a begun finish: $(out)"
rules person finish '"ask"'; answers '.branches.develop_deploys = true'
m=$(otip develop); finish ra --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip develop)" = "$m" ] && [ "$(tip feature/ra)" = none ] && [ "$(begun)" = 1 ] && grep -q "\"approved\":\"\".*" "$log" \
  && [ "$(jq -r 'select(.verb == "feature:finish") | .detail' "$log")" = "$(jq -r 'select(.verb == "feature:finish-begin") | .detail' "$log")" ] \
  && ok "a finish that began without words is completed without them, also when a rule asks by then, and says what it went by" || no "completed: rc=$rc $(out) $(grep finish "$log")"
norules; answers '.branches.develop_deploys = false'
counted "1 0 0 1 0" '1 finish \(ra\)' && facts ra "$ha" && ok "and of the finish, with its merge and its suite run" || no "report of a finish: $(out) $(tail -n 1 "$log")"

# no line of the audit log shows it
feature rb 'echo b > b.txt'; verify rb; review rb; cut_off rb; cp "$log" "$T/log"
grep -v 'finish-begin' "$T/log" > "$log"; rules person finish '"ask"'; plan rb
saw "^needs the owner's words: rule \(origin holds the merge already: words complete the finish as it began" && ok "without that line the conditions count" || no "plan without the line: $(out)"
s0=$(state rb); finish rb --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && grep -q 'conditions=rule"' "$T/e" && [ "$(state rb)" = "$s0" ] && ok "a completion that no line shows is refused while a condition fails" || no "no line: rc=$rc $(out)"
for wrong in 's/ merge [0-9a-f]*/ merge 1111111111111111111111111111111111111111/' 's/ head [0-9a-f]*/ head 1111111111111111111111111111111111111111/' 's/"approved":""/"approved":"yes"/' 's/app rb merge/app rx merge/'; do
  sed "/app rb merge/{$wrong}" "$T/log" > "$log"; finish rb --plan "$TOK"
  [ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && ok "  a line of another finish does not count ($wrong)" || no "wrong line $wrong: rc=$rc $(out)"
done
s0=$(state rb); run env QARGI_MEMBER_RUN=1 "$DA" feature finish rb --plan "$TOK" --approved "yes"; [ "$rc" = 2 ] && [ "$(code)" = member-lead-verb ] && [ "$(state rb)" = "$s0" ] && ok "a member run completes no finish, with words either" || no "member: rc=$rc $(out)"
grep -v 'finish-begin' "$T/log" > "$log"; norules; finish rb --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip feature/rb)" = none ] && ok "with nothing moved here and every condition met it is completed without the line" || no "conditions met: rc=$rc $(out)"

# a line that a crash cut off, before the one that counts, and a log that has grown large
feature rg 'echo g > g.txt'; verify rg; review rg; cut_off rg; cp "$log" "$T/log"; rules person finish '"ask"'
{ printf '{"ts":"2026-01-01T00:00:00Z","verb":"feature:finish-begin","deta\n\377\000\n'; yes '{"ts":"2026-01-01T00:00:00Z","verb":"feature:finish-begin","detail":"app other merge","asked":"","approved":""}' | head -n 200000; cat "$T/log"
  yes '{"ts":"2026-01-01T00:00:00Z","verb":"backlog:add","detail":"app x","asked":"","approved":""}' | head -n 200000; } > "$log"
finish rg --dry-run --plan "$TOK"; [ "$rc" = 0 ] && saw 'the apply of finish would go on' && ok "a torn line before it and a log of 40 MB hide no line" || no "torn or large log: rc=$rc $(out)"
# what is not one whole line that names the finish in full does not count
for wrong in 's/app rg merge/app rg\n merge/' 's/ tree [0-9a-f]*/ tree 1/' 's/ develop-before [0-9a-f]*/ develop-before 1/' "s/, by qargi's rule/, by qargi's rules/" 's/"nested":false}/"nested":false/'; do
  sed "/app rg merge/{$wrong}" "$T/log" > "$log"; finish rg --plan "$TOK"
  [ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && ok "  a line that is not whole or names it otherwise does not count ($wrong)" || no "line $wrong: rc=$rc $(out)"
done
cp "$T/log" "$T/elsewhere.log"; rm "$log"; ln -s "$T/elsewhere.log" "$log"; s0=$(state rg); finish rg --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && [ "$(state rg)" = "$s0" ] && ok "a log that is a link does not count" || no "linked log: rc=$rc $(out)"
rm "$log"; cp "$T/log" "$log"; finish rg --plan "$TOK"; [ "$rc" = 0 ] && [ "$(tip feature/rg)" = none ] && ok "the whole line completes it" || no "completed rg: rc=$rc $(out)"; norules

# a finish that pushes nothing: until develop here holds the merge, it is a finish like any other
feature rh 'echo h > h.txt'; answers '.branches.push_develop = false'; verify rh; review rh; plan rh
s1=$(tip develop); PUSH_MODE=stop finish rh --plan "$TOK"; [ "$rc" = 1 ] && [ "$(tip develop)" = "$s1" ] && [ -e "$S/finish-intent/app-feature-rh.json" ] || no "(setup) the finish of rh was not cut off: rc=$rc $(out)"
rules person finish '"ask"'; plan rh; cp "$T/e" "$T/said"; s0=$(state rh); finish rh --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && grep -q 'conditions=rule"' "$T/e" && [ "$(state rh)" = "$s0" ] && grep -q 'an earlier finish of rh stopped before anything' "$T/said" && ok "while develop does not hold the merge, the line does not complete a finish that pushes nothing" || no "no push, develop before: rc=$rc $(out)"
git -C "$R" update-ref refs/heads/develop "$(jq -r '.refs[0].new' "$S/finish-intent/app-feature-rh.json")"; plan rh; finish rh --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip feature/rh)" = none ] && ok "once develop holds it, it does" || no "no push, develop after: rc=$rc $(out)"
norules; answers 'del(.branches.push_develop)'; git -C "$R" push -q origin develop

# begun with words
feature rc 'echo c > c.txt'; verify rc; rules person finish '"ask"'; cut_off rc --without-review --approved "yes, finish rc"
s0=$(state rc); finish rc --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-review ] && [ "$(state rc)" = "$s0" ] && ok "a finish that began with words is not completed without them while a condition fails" || no "with words: rc=$rc $(out)"
# develop moved here already: the conditions cannot be read of it any more
git -C "$R" update-ref refs/heads/develop "$(otip develop)"; norules; review rc
jq '.done = ["journal", "refs"]' "$S/finish-intent/app-feature-rc.json" > "$T/i" && cat "$T/i" > "$S/finish-intent/app-feature-rc.json"
plan rc; saw "^needs the owner's words: the audit log does not say" && s0=$(state rc) && finish rc --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && grep -q 'conditions=begun"' "$T/e" && [ "$(state rc)" = "$s0" ] && ok "once develop moved here, only the line or the words complete it" || no "moved: rc=$rc $(out)"
finish rc --plan "$TOK" --approved "yes, finish rc"; [ "$rc" = 0 ] && [ "$(tip feature/rc)" = none ] && ok "with words it is completed as before" || no "with words: rc=$rc $(out)"
lines() { jq -r --arg n "app $1 " 'select((.verb | startswith("feature:finish")) and (.detail | startswith($n))) | "\(.verb)|\(.approved)|\(.detail | sub("^.* review "; ""))"' "$log"; }
[ "$(lines rc)" = "feature:finish-begin|yes, finish rc|none, with the owner's words for a finish without a review, unmet review,rule"$'\n'"feature:finish|yes, finish rc|none, with the owner's words for a finish without a review, unmet review,rule" ] \
  && ok "and both its lines have the words and what was unmet as it began" || no "lines of rc: $(lines rc)"
feature ri 'echo i > i.txt'; verify ri; rules person finish '"ask"'; w0=$("$DA" report approvals --project app --json | jq '.finishes[0].with_words')
cut_off ri --without-review --approved "yes, finish ri"; norules; review ri; plan ri; finish ri --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip feature/ri)" = none ] && [ "$(lines ri)" = "feature:finish-begin|yes, finish ri|none, with the owner's words for a finish without a review, unmet review,rule"$'\n'"feature:finish||none, begun with the owner's words for a finish without a review, unmet review,rule" ] \
  && ok "one that began with words and is completed with the plan token alone says so, with what was unmet then" || no "begun with words: rc=$rc $(out) $(lines ri)"
[ "$("$DA" report approvals --project app --json | jq -r '.finishes[0].with_words')" = $((w0 + 1)) ] && run "$DA" lead status app && ! saw '^  no words .*[(, ]ri[,)]' && ok "and the report counts it once, as one with words" || no "report of ri: $w0 $(out)"

# --- joins
join() { # JOIN A B: two signed features and the join of them
  feature "$2" "echo $2 > $2.txt"; feature "$3" "echo $3 > $3.txt"; review "$2"; review "$3"
  "$DA" feature start "$1" >/dev/null 2>&1; "$DA" feature merge "$1" "feature/$2" >/dev/null 2>&1; "$DA" feature merge "$1" "feature/$3" >/dev/null 2>&1; verify "$1"
}
join j1 ja jb; plan j1
saw '^  review: a clean join, covered by its members' && ok "the plan of a clean join shows that its members cover it" || no "plan of the join: $(out)"
hj=$(tip feature/j1); finish j1 --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip feature/j1)$(tip feature/ja)$(tip feature/jb)" = nonenonenone ] && [ "$(otip develop)" = "$(tip develop)" ] && [ "$(tail -n 1 "$log" | jq -r '.detail | capture("review (?<r>.*), by").r | split(" ") | length')" = 2 ] \
  && ok "a clean join of two signed features is finished without words, and the audit line has both reviews" || no "join: rc=$rc $(out)"
facts j1 "$hj" && ok "and the report reads that line too" || no "report of the join: $(tail -n 1 "$log")"
join j2 jc jd; commit_on feature/j2 'echo own > own.txt'; verify j2; plan j2; refused j2 finish-needs-review "" "a join with work of its own and no review of it"
review j2; plan j2; finish j2 --plan "$TOK"; [ "$rc" = 0 ] && [ "$(tip feature/j2)" = none ] && ok "with its own sign-off it is finished" || no "join with work: rc=$rc $(out)"
join j3 je jf; rules person ask_paths '["je.txt"]'; plan j3; refused j3 finish-needs-words paths "a guarded path that a member of the join changed"; norules
review je revise; refused j3 finish-needs-review "" "a revise of a member's head"
exit $fail

#!/usr/bin/env bash
# `qargi feature finish NAME --plan TOKEN` without the owner's words (lib/feature.sh auto_gate, lib/finish_auto.py): it merges, pushes develop and removes the branch
# when every condition holds at the apply, and each condition that fails alone refuses it, with finish-needs-review for a missing sign-off and finish-needs-words for
# the rest, while develop, origin and the feature stay where they are; with the owner's words each of these finishes goes on as before. What arrives between the
# plan and the apply counts, and what arrives while the merge is made does too. Offline: a bare repository is the origin. Scratch homes only.
# Run: tests/test_finish_auto.sh
# shellcheck disable=SC2154  # rc and fail are set by finish_auto_setup.sh and fixtures.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_auto_setup.sh
. tests/finish_auto_setup.sh

feature fa 'echo a > a.txt'; verify fa
# --- the plan names each condition with its state, and what is missing is got, not asked for
plan fa
[ "$rc" = 0 ] && saw '^  review: missing: none at this head' && saw '^needs no words of the owner but a review first, which is not asked for but got: qargi feature review fa$' \
  && saw "^plan token: $TOK   \(apply with: qargi feature finish fa --plan $TOK\)$" && ok "the plan says that only a review is missing, and how it is got" || no "plan with no review: rc=$rc $(out)"
refused fa finish-needs-review "" "no sign-off"
grep -q 'more: review: missing: none at this head' "$T/why" && ! grep -q 'needs words' "$T/why" && grep -q 'next: get the review, which is no question to the owner' "$T/why" && ok "the refusal names the review and asks the owner nothing" || no "text: $(cat "$T/why")"
review fa revise; refused fa finish-needs-review "" "a review that says revise"
review fa; refused fa finish-needs-review "" "an accept beside a revise of the same head"
printf '%s\n' "$(sed '/"revise"/d' "$HF")" > "$HF"
plan fa
rows='  review: accept at this head (s0000000000000002, 2026-01-01T00:00:02Z)
  suite: a pass at this head, and no run of it that did not pass
  skips: the suite does not report lines that it did not run
  tasks: no task check was replaced by the lead
  paths: none of the 1 changed path(s) is one the owner is asked about
  rule: finish is auto and autonomy is act for app
  seat: the project has no seat
  checks: no other stored project of this repository has other checks
  deploy: a push to develop deploys and publishes nothing (branches.develop_deploys)
  origin: origin'\''s develop is the one the feature is merged into, and a push goes to the project'\''s repository
  data: the rules, the history and the repository are the ones of this user
  tool: the installed qargi judges'
[ "$(sed -n "/^without the owner's words, when all of these hold/,/^needs no words/p" "$T/o" | sed '1d;$d')" = "$rows" ] && saw '^needs no words of the owner: every condition holds now$' \
  && ok "the plan prints each condition with its state, and that no words are needed" || no "plan: rc=$rc $(out)"
cp "$HF" "$T/hist"; cp "$P" "$T/answers"

# --- each condition alone, with the token of the plan above: what changed since is seen
h=$(tip feature/fa)
failed_run() { head -n 1 "$T/suite" | jq -c --arg r "$1" --arg i "$2" '.result = $r | .id = $i' >> "$HF"; }
grep '"entry_kind":"suite"' "$HF" > "$T/suite"
failed_run fail 00000000000000f1; finish fa --plan "$TOK" --dry-run
[ "$rc" = 0 ] && saw '^  suite: a pass at this head, and one run of it that did not pass$' && saw 'the apply of finish would go on' && ok "one failed run of the head beside its pass is no question" || no "one failed run: rc=$rc $(out)"
failed_run fail 00000000000000f2; refused fa finish-needs-words suite "two failed runs of the head"
cp "$T/hist" "$HF"; failed_run fail 00000000000000f1; failed_run interrupted 00000000000000f3; refused fa finish-needs-words suite "a failed and a cut-off run of the head"
cp "$T/hist" "$HF"; printf '{"attempt":1,"entry_kind":"suite","res' >> "$HF"; refused fa finish-needs-words suite "a line of the history that cannot be read"
jq -c 'if .entry_kind == "suite" then .host = "other-host" else . end' "$T/hist" > "$HF"; refused fa finish-needs-words suite "a pass of another host alone"
grep -v '"entry_kind":"suite"' "$T/hist" > "$HF"; refused fa finish-needs-words suite "a history without the pass"
cp "$T/hist" "$HF"
rules person ask_paths '["a.*"]'; refused fa finish-needs-words paths "a path of the owner's ask_paths"
grep -q "paths: needs words: it changes a.txt (the owner's rule ask_paths 'a\.\*')" "$T/why" && ok "  the refusal names the path and the rule" || no "path text: $(cat "$T/why")"
norules
for w in person app; do for k in finish autonomy; do rules "$w" "$k" '"ask"'; refused fa finish-needs-words rule "the rule $k=ask of $w"; norules; done; done
rules person finish '"sometimes"'; refused fa finish-needs-words rule "a value of finish that is not understood"; norules
printf '{' > "$C/preferences/person.json"; refused fa finish-needs-words rule "a rules file that cannot be read"
grep -q 'the way out: correct or remove the file' "$T/why" && ok "  the refusal says how the rules are repaired" || no "repair text: $(cat "$T/why")"; norules
answers '.marshal.seat = {mode: "managed"}'; refused fa finish-needs-words seat "a project with a seat"; cp "$T/answers" "$P"
answers 'del(.branches)'; refused fa finish-needs-words deploy "the set-up answer is not given"
grep -q 'qargi project set app branches.develop_deploys false' "$T/why" && ok "  the refusal names the one answer and the command that stores it" || no "deploy text: $(cat "$T/why")"
answers '.branches.develop_deploys = true'; refused fa finish-needs-words deploy "a push to develop deploys"; cp "$T/answers" "$P"
# the words of the owner that show nothing are none
rules person finish '"ask"'; s0=$(state fa); finish fa --plan "$TOK" --approved "$(printf ' \t\n ')"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && [ "$(state fa)" = "$s0" ] && ok "an approval of blanks alone is no approval" || no "blank words: rc=$rc $(out)"
finish fa --plan "$TOK" --approved $'\xc2\xa0\xe2\x80\x8b'; [ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && [ "$(state fa)" = "$s0" ] && ok "nor is one of a no-break and a zero-width space" || no "invisible words: rc=$rc $(out)"
# a refusal comes before the merge is made, and a dry run with the token meets it too
printf '#!/bin/sh\n: > "%s"\n' "$T/merged" > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"
finish fa --plan "$TOK"; [ "$rc" = 1 ] && [ ! -e "$T/merged" ] && ok "a condition that fails stops the finish before the merge is made" || no "merge made: rc=$rc $(out)"
finish fa --plan "$TOK" --dry-run; [ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && ok "a dry run with the token says so too" || no "dry run: rc=$rc $(out)"
rm -f "$R/.git/hooks/commit-msg"; norules
# another stored project of the repository, and one of another repository
git init -q "$T/far"; jq --arg p "$T/far" '.project = "zz" | .repo.path = $p | .test_command = "false" | .branches.develop_deploys = true' "$T/answers" > "$C/projects/zz.json"; rules zz finish '"ask"'
finish fa --plan "$TOK" --dry-run; [ "$rc" = 0 ] && saw '^  rule: finish is auto and autonomy is act for app$' && saw 'the apply of finish would go on' && ok "a stored project of another repository has no say" || no "unrelated project: $(out)"
norules
other() { jq --arg p "$1" ".project = \"zz\" | .repo.path = \$p | $2" "$T/answers" > "$C/projects/zz.json"; }
other "$R" .; finish fa --plan "$TOK" --dry-run; [ "$rc" = 0 ] && saw 'rule: finish is auto and autonomy is act for app, zz' && ok "a second project with the same checks changes nothing" || no "second project: $(out)"
for c in '.test_command = "false"' '.gates = [{"name": "a", "command": "true"}]' '.release.test_command = "x"'; do other "$R" "$c"; refused fa finish-needs-words checks "a second project of the repository with $c"; done
git -C "$R" worktree add -q "$T/wt" -b elsewhere develop; other "$T/wt" '.test_command = "false"'; refused fa finish-needs-words checks "the second project is stored for another work tree"
other "$R" '.branches.develop_deploys = true'; refused fa finish-needs-words deploy "the second project says that a push deploys"
other "$R" .; rules zz finish '"ask"'; refused fa finish-needs-words rule "the rule finish=ask of the second project"; norules
printf '{' > "$C/projects/zz.json"; refused fa finish-needs-words checks "the answers of a stored project cannot be read"
rm "$C/projects/zz.json"; git -C "$R" worktree remove --force "$T/wt"
# data kept elsewhere, and another checkout than the installed one
cp -r "$HOME/.qargi" "$T/copy"; refused fa finish-needs-words data "the configuration is another one" QARGI_CONF="$T/copy/config"
printf '{"tool_root": "/nonexistent/tool"}' > "$C/install.json"; refused fa finish-needs-words tool "the installed tool is another checkout" QARGI_CONF="$C" QARGI_STATE="$S"; rm "$C/install.json"
refused fa finish-needs-words data "GIT_DIR is set" GIT_DIR="$R/.git"
# two at once: the review goes first, and the refusal names the other one too
rules person finish '"ask"'; review fa revise; s0=$(state fa); finish fa --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-review ] && grep -q 'rule: needs words: ' "$T/e" && [ "$(state fa)" = "$s0" ] && ok "a missing review goes before the words, and both are named" || no "two: $(out)"
cp "$T/hist" "$HF"; norules
# a member run
s0=$(state fa); for o in "" "--plan $TOK" "--plan $TOK --approved yes" "--without-review --plan $TOK --approved yes" "--dry-run"; do
  # shellcheck disable=SC2086  # the options are words
  run env QARGI_MEMBER_RUN=1 "$DA" feature finish fa $o
  [ "$rc" = 2 ] && [ "$(code)" = member-lead-verb ] && [ "$(state fa)" = "$s0" ] && ok "a member run is refused (${o:-the plan})" || no "member $o: rc=$rc $(out)"
done
# a revise that arrives while the merge is made
printf '#!/bin/sh\ncat "%s" >> "%s"\n' "$T/late" "$HF" > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"
review fa revise; tail -n 1 "$HF" > "$T/late"; cp "$T/hist" "$HF"; s0=$(state fa); finish fa --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-review ] && [ "$(state fa)" = "$s0" ] && [ "$(wc -l < "$HF")" -gt "$(wc -l < "$T/hist")" ] && ok "a revise that arrives while the merge is made stops the finish before anything moves" || no "late revise: rc=$rc $(out)"
rm "$R/.git/hooks/commit-msg"; cp "$T/hist" "$HF"
# another token, no token
finish fa --plan 000000000000; [ "$rc" = 1 ] && [ "$(code)" = plan-stale ] && [ "$(state fa)" = "$s0" ] && ok "a wrong token is refused" || no "token: rc=$rc $(out)"

# --- all hold: it runs without words, and the audit lines say what it went by
d0=$(tip develop); finish fa --plan "$TOK"
m=$(tip develop); facts="app fa merge $m head $h tree $(git -C "$R" rev-parse "$m^{tree}") develop-before $d0 suite-run $(jq -r .id "$T/suite") review 0000000000000002, by qargi's rule"
[ "$rc" = 0 ] && [ "$m" != "$d0" ] && [ "$(otip develop)" = "$m" ] && [ "$(tip feature/fa)" = none ] && [ "$(git -C "$R" rev-parse "$m^2")" = "$h" ] && ok "with every condition the finish merges, pushes develop and removes the branch without words" || no "finish: rc=$rc $(out)"
[ "$(jq -r 'select(.verb | startswith("feature:finish")) | .verb + "|" + .approved + "|" + .detail' "$S/audit.log")" = "feature:finish-begin||$facts"$'\n'"feature:finish||$facts" ] \
  && ok "the audit log has the finish before and after it, with no words and what it went by" || no "audit: $(grep finish "$S/audit.log")"

# --- a head or a develop that moves after the plan
feature fb 'echo b > b.txt'; verify fb; review fb; plan fb
commit_on feature/fb 'echo more > b.txt'; s0=$(state fb); finish fb --plan "$TOK"
[ "$rc" = 1 ] && saw 'the whole suite has no passing run at the head of feature/fb' && [ "$(state fb)" = "$s0" ] && ok "a head that moved after the plan is refused, as with words" || no "moved head: rc=$rc $(out)"
verify fb; finish fb --plan "$TOK"; [ "$rc" = 1 ] && [ "$(code)" = plan-stale ] && [ "$(state fb)" = "$s0" ] && ok "the token of the old head does not cover the new one" || no "old token: rc=$rc $(out)"
plan fb; saw '^  review: missing: ' && refused fb finish-needs-review "" "the sign-off was of the head before"
review fb; plan fb; commit_on develop 'echo d > d.txt'; s0=$(state fb); finish fb --plan "$TOK"
[ "$rc" = 1 ] && saw 'develop has moved on' && [ "$(state fb)" = "$s0" ] && ok "a develop that moved after the plan is refused, as with words" || no "moved develop: rc=$rc $(out)"
"$DA" feature sync fb >/dev/null 2>&1; verify fb; review fb
# with words for a finish without a review nothing of this is asked: no sign-off, the rule ask, no set-up answer
printf '%s\n' "$(sed '/"entry_kind":"review"/d' "$HF")" > "$HF"; rules person finish '"ask"'; answers 'del(.branches)'; plan fb
saw "^needs the owner's words: rule,deploy,origin; and first a review" && saw "^the owner's words do not stand for the missing review; .*: qargi feature finish fb --without-review shows its plan$" && saw "^plan token: $TOK   \(apply with: .* --plan $TOK --approved \"\.\.\.\"\)$" && ok "the plan says that words are needed, and for what" || no "plan with words: $(out)"
plan fb --without-review; saw "^what a yes covers: a finish without a review: the merge of feature/fb at $(tip feature/fb | cut -c1-7), on which the whole suite passed, into develop, the push of develop to origin, the deletion of the branch$" && ok "  and in plain words what a yes covers" || no "what a yes covers: $(out)"
h=$(tip feature/fb) d0=$(tip develop) id=$(jq -r --arg h "$(tip feature/fb)" 'select(.entry_kind == "suite" and .head == $h and .result == "pass") | .id' "$HF" | tail -n 1); finish fb --without-review --plan "$TOK" --approved "yes"; m=$(tip develop)
facts="app fb merge $m head $h tree $(git -C "$R" rev-parse "$m^{tree}") develop-before $d0 suite-run $id review none, with the owner's words for a finish without a review, unmet review,rule,deploy,origin"
[ "$rc" = 0 ] && [ "$(otip develop)" = "$(tip develop)" ] && [ "$(tip feature/fb)" = none ] && [ "$(tail -n 1 "$S/audit.log" | jq -r '.approved + "|" + .detail')" = "yes|$facts" ] && [ "$(begun)" = 2 ] \
  && ok "with the owner's words no condition stops the finish, and the audit line says what it went by and what was not met" || no "with words: rc=$rc $(out)"
saw "^note: feature/fb goes without a review, on the owner's words for that \(review: missing: none at this head" && ok "  and a note says that it went without a review" || no "note: $(out)"
norules; cp "$T/answers" "$P"
feature fc 'echo c > c.txt'; verify fc; review fc; rules person finish '"ask"'; plan fc; PUSH_MODE=lie finish fc --plan "$TOK" --approved "yes"; norules; plan fc; finish fc --plan "$TOK" --approved "go on"
[ "$rc" = 0 ] && ! saw '^note: .*no sign-off' && [[ $(tail -n 1 "$S/audit.log" | jq -r .detail) == "app fc merge $(tip develop) "*" review "[0-9a-f]*", with the owner's words, unmet rule" ]] \
  && ok "a finish with words that was cut off says what was not met when it began" || no "completed with words: rc=$rc $(out) $(tail -n 1 "$S/audit.log")"
norules

# --- a task check that the lead replaced (docs/flow/task-check.md): the finish asks, and shows both commands and the reason
feature ra 'echo a > ra.txt'; task_pass "$R" feature/ra; verify ra; review ra; h=$(tip feature/ra)
ranrun() { # DONE_REPLACED: the registry has a run whose work is in feature/ra, checked with `true`
  jq -nc --arg r "$T/runs/qargi.ra" --arg p "$R" --arg h "$h" --arg b "$(tip develop)" --argjson old "$1" \
    '{run: $r, repo: $p, project: "app", base: "develop", slug: "ra", role: "build", class: "write", done: "true", verified: "2026-01-01T00:00:00Z", cleaned: "2026-01-01T00:00:00Z",
      applied_tip: {branch: "agent/ra", tip: $h, base: $b}} + (if $old then {done_replaced: $old, done_from: "lead"} else {} end)' > "$S/local-runs.jsonl"
}
ranrun null; plan ra; [ "$rc" = 0 ] && saw '^  tasks: no task check was replaced by the lead$' && saw '^needs no words of the owner' && ! saw 'check replaced' && ok "a run with the check it was given needs no words" || no "not replaced: rc=$rc $(out)"
ranrun '[{"old": "make unit", "new": "true", "why": "the suite is gone"}]'; plan ra
saw '^  .*/qargi\.ra \(agent/ra\): check replaced by the lead: make unit -> true \(the suite is gone\)$' && saw "^needs the owner's words: tasks$" && saw "^plan token: .*--approved" \
  && ok "a replaced check is in the plan, which asks for words" || no "replaced: rc=$rc $(out)"
refused ra finish-needs-words tasks "a check that the lead replaced"
grep -q 'tasks: needs words: qargi.ra (agent/ra): check replaced by the lead: make unit -> true (the suite is gone)' "$T/why" && ok "  the refusal has both commands and the reason" || no "tasks text: $(cat "$T/why")"
ranrun '[{"old": "true", "new": "false", "why": "x"}, {"old": "false", "new": "true", "why": "back"}]'; plan ra; saw '^needs no words of the owner' && ok "the check it was given, put back, asks for none" || no "put back: rc=$rc $(out)"
ranrun '[{"old": "make unit", "new": "true", "why": "the suite is gone"}]'; plan ra; finish ra --plan "$TOK" --approved "yes"
[ "$rc" = 0 ] && [ "$(tip feature/ra)" = none ] && [[ $(tail -n 1 "$S/audit.log" | jq -r .detail) == *", with the owner's words, unmet tasks" ]] && ok "with words it goes on, and the audit line says what for" || no "words for a replaced check: rc=$rc $(out)"
rm "$S/local-runs.jsonl"

# --- the lines that the suite left out, held to the list of develop (docs/reference/skip-report.md)
left() { printf '%s\n' "$@" > "$T/skips"; }      # what the next run of the suite says of itself
list() { cat "$S/releases/"app.skips-*.json 2>/dev/null | jq -r '.skips | join(",")'; }
answers ".test_command = \"cat $T/skips >> \\\"\$SUITE_SKIPS\\\"\""; left 'acl: no tool' 'group: one only' 'zsh: none' 'fish: none' end
feature sa 'echo a > sa.txt'; verify sa; review sa; plan sa
saw "^needs the owner's words: skips$" && saw '^  skips: needs words: 4 line\(s\) were not run, and no list of develop says that they are not run here: acl: no tool; group: one only; zsh: none; fish: none$' \
  && saw ', and that the lines this run did not run become the list of develop$' && refused sa finish-needs-words skips "lines not run, and no list of develop yet" || no "first list: $(out)"
plan sa; old=$TOK; left 'acl: no tool' 'group: one only' 'zsh: none' 'fish: none' 'new: x' end; verify sa; finish sa --plan "$old" --approved "yes"
[ "$rc" = 1 ] && [ "$(code)" = plan-stale ] && saw 'skips' && [ -z "$(list)" ] && ok "  a yes covers the lines that the plan named, and no others" || no "other lines: rc=$rc $(out)"
left 'acl: no tool' 'group: one only' 'zsh: none' 'fish: none' end; verify sa; plan sa; finish sa --plan "$TOK" --approved "yes"
[ "$rc" = 0 ] && [ "$(list)" = 'acl: no tool,group: one only,zsh: none,fish: none' ] && saw '^note: the 4 line\(s\) that this run did not run are the list of develop from now on' && ok "  with the owner's words they are the list" || no "list by words: rc=$rc $(list) $(out)"
feature sb 'echo b > sb.txt'; left 'acl: no tool' 'group: one only' 'signer: uid 0 is not mapped' end; verify sb; review sb; plan sb
refused sb finish-needs-words skips "a pass that left out a line that develop ran"
grep -qE "skips: needs words: 1 line\(s\) were not run that ran at develop $(tip develop | cut -c1-7): signer: uid 0 is not mapped$" "$T/why" && ok "  the refusal names that line and no other" || no "skips text: $(cat "$T/why")"
run "$DA" release verify 0.2.0; [ "$rc" = 0 ] && [ "$(list)" = 'acl: no tool,group: one only,zsh: none,fish: none' ] && saw '^note: the list of the lines that develop does not run stays what it was, .*signer: uid 0' && ok "  a run on develop does not make it part of the list either" || no "release verify: rc=$rc $(list) $(out)"
left 'acl: no tool'; verify sb; plan sb; ! saw 'become the list of develop' && ok "a run without a report makes no list, and the plan promises none" || no "promised list: $(out)"
refused sb finish-needs-words skips "a pass without a complete report, where develop has a list"
left 'acl: no tool' end; verify sb; plan sb; refused sb finish-needs-words skips "a report that lost more than half of the list"
left 'acl: no tool' 'group: one only' end; verify sb; plan sb; finish sb --plan "$TOK"
[ "$rc" = 0 ] && [ "$(tip feature/sb)" = none ] && [ "$(list)" = 'acl: no tool,group: one only' ] && ok "a pass with lines of the list alone needs no words, and the list loses what it ran" || no "fewer lines: rc=$rc $(list) $(out)"
feature sc 'echo c > sc.txt'; verify sc; review sc; f=$(ls "$S/releases/"app.skips-*.json); cp "$f" "$T/list"; echo '{' > "$f"; plan sc
refused sc finish-needs-words skips "a list that cannot be read"; cp "$T/list" "$f"
plan sc; left 'acl: no tool' 'group: one only' 'signer: uid 0 is not mapped' end; verify sc; s0=$(state sc); finish sc --plan "$TOK"
[ "$rc" = 1 ] && [ "$(state sc)" = "$s0" ] && ok "a later run that left out more is seen by the apply" || no "later run: rc=$rc $(out)"

# the list grows by the lines that a plan with words named, and by no others
short='acl: no tool,group: one only'; both="$short,signer: gone"
cut() { PUSH_MODE=lie finish "$@"; [ "$rc" = 1 ] && [ -e "$S/finish-intent/app-feature-$1.json" ] || no "(setup) $1 was not cut off: rc=$rc $(out)"; }
left 'acl: no tool' 'group: one only' end; feature sd 'echo d > sd.txt'; verify sd; review sd; plan sd; cut sd --plan "$TOK"
left 'acl: no tool' 'group: one only' 'signer: gone' end; verify sd; plan sd; finish sd --plan "$TOK" --approved "yes"
[ "$rc" = 0 ] && [ "$(tip feature/sd)" = none ] && [ "$(list)" = "$short" ] && saw '^note: the list of the lines .* stays what it was, .*signer: gone' && ok "words for a completion do not put a line on the list that no plan named" || no "list by a completion: rc=$rc $(list) $(out)"
feature se 'echo e > se.txt'; verify se; review se; plan se
printf '#!/bin/sh\njq ".skips += [\\"late: 1\\"]" "%s" > "%s" && cat "%s" > "%s"\n' "$S/releases/app-feature_se.json" "$T/r" "$T/r" "$S/releases/app-feature_se.json" > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"
finish se --plan "$TOK" --approved "yes"; rm "$R/.git/hooks/commit-msg"
[ "$rc" = 0 ] && jq -e '.skips | index("late: 1")' "$S/releases/app-develop.json" >/dev/null && [ "$(list)" = "$short" ] && ok "nor do words when the record changed after the token was checked" || no "race: rc=$rc $(list) $(out)"
feature sf 'echo f > sf.txt'; verify sf; review sf; plan sf; cut sf --plan "$TOK" --approved "yes"; plan sf; finish sf --plan "$TOK" --approved "yes"
[ "$rc" = 0 ] && [ "$(list)" = "$both" ] && ok "the lines that the words of a cut-off finish covered are the list once it is completed" || no "completed list: rc=$rc $(list) $(out)"
# another test command has no list yet
answers '.test_command = "true"'; feature sg 'echo g > sg.txt'; verify sg; review sg; plan sg; refused sg finish-needs-words skips "no report under a new test command, where the suite left one before"

exit $fail

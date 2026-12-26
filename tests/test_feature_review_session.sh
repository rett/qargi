#!/usr/bin/env bash
# `qargi feature review` with a runtime of the lead's own session, where the same command is typed again when the member is done; what qargi local clean does with
# such an open review, whether its directory is there or gone; a report whose verdict cannot be read; and a history that cannot be read whole, with qargi history
# repair.
# Offline, scratch homes only (tests/feature_review_setup.sh). Run: tests/test_feature_review_session.sh
set -u
cd "$(dirname "$0")/.." || exit 1
fail=0 rc=0
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=feature_review_setup.sh
. tests/feature_review_setup.sh

# another qargi on PATH, as on a host that has a version installed: nothing here may call it
mkdir "$T/decoy"; printf '#!/bin/sh\necho "$*" >> "%s"\nexit 9\n' "$T/decoy.called" > "$T/decoy/qargi"; chmod 755 "$T/decoy/qargi"; export PATH=$T/decoy:$PATH

# --- 1. a runtime of the lead's own session: two commands
"$DA" feature start two --project sess >/dev/null 2>&1; commit_on "$T/sess" feature/two 'echo s > s.txt'; HF=$T/s/history/sess.jsonl; says accept
srev() { run "$DA" feature review "${SF:-two}" --project sess --scratch "$T/scr" "$@"; }
srev; SR=$(jq -r .run "$T/s/history/signoff/sess-two.json")
{ [ "$rc" = 4 ] && saw "hand it this task block.*: $SR/task.md" && saw '2. when it is done: qargi feature review two$' && [ -f "$SR/task.md" ] && [ "$(marks)" = 0 ] && ! saw 'hint:'; } \
  && ok "the first names the task block and the command that takes the report in (exit 4)" || no "in session: rc=$rc $(out)"
srev; { [ "$rc" = 4 ] && [ "$(jq -r .run "$T/s/history/signoff/sess-two.json")" = "$SR" ]; } && ok "asked too early it names them again and starts nothing" || no "too early: rc=$rc $(out)"
"$DA" local report "$SR" < "$T/report" >/dev/null 2>&1; DONE=$(sed -n 's/^DONE: //p' "$SR/task.md" | tail -1)
[ "$DONE" = "$DA review check ../out --lead" ] && (cd "$SR/clone" && bash -c "$DONE") >/dev/null 2>&1 && ok "the member's DONE runs the qargi that asked, not the one on PATH" || no "DONE: $DONE"
run "$DA" review check "$SR/out" --lead
{ [ "$rc" = 0 ] && [ "$(marks)" = 0 ] && grep -q '^sign-off: none' <<<"$(note_of two sess)"; } && ok "a review check by hand of that very run is no sign-off" || no "check by hand: rc=$rc $(out)"
srev; { [ "$rc" = 0 ] && [ "$(marks)" = 1 ] && [ "$(open_runs)" = 0 ]; } && ok "the second takes it in: a sign-off and a closed run" || no "second: rc=$rc $(out)"
# a revise that waits to be taken in is not lost to --again
commit_on "$T/sess" feature/two 'echo s2 > s.txt'; says revise; srev; SR=$(jq -r .run "$T/s/history/signoff/sess-two.json")
"$DA" local report "$SR" < "$T/report" >/dev/null 2>&1; m=$(marks)
srev --again
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-revised ] && [ "$(open_runs)" = 0 ] && [ "$(marks)" = "$m" ] && [ "$(jq -rs 'last | .verdict' "$HF")" = revise ] && grep -q 'says revise' <<<"$(note_of two sess)"; } \
  && ok "--again takes a waiting revise into the history and refuses; nobody else is asked" || no "waiting revise: rc=$rc $(open_runs) $(out)"

# --- 2. qargi local clean and an open review
sess_open() { # NAME: a feature of sess whose open review (SR) says what the case writes
  SF=$1; "$DA" feature start "$1" --project sess >/dev/null 2>&1; commit_on "$T/sess" "feature/$1" "echo $1 > $1.txt"; srev; SR=$(jq -r .run "$T/s/history/signoff/sess-$1.json")
  "$DA" local report "$SR" < "$T/report" >/dev/null 2>&1; "$DA" local verify "$SR" >/dev/null 2>&1
}
kept_open() { # TEXT PATTERN COMMAND...: the command leaves the open review alone and points to feature review
  run "${@:3}"; { [ "$rc" = 1 ] && saw "$2" && [ "$(open_runs)" = 1 ] && grep -q 'says revise' <<<"$(note_of "$SF" sess)"; } && ok "$1" || no "$1: rc=$rc $(out)"
}
says revise; sess_open left
kept_open "a plain clean refuses the run of an open review" 'is an open review of feature/left that is not taken in yet' "$DA" local clean "$SR"
kept_open "and so does clean --stale" 'is an open review of feature/left' "$DA" local clean --stale 0 --yes --scratch "$T/scr"
[ -f "$SR/applied" ] || { echo x > "$SR/applied"; kept_open "and clean --applied" 'is an open review of feature/left' "$DA" local clean --applied --scratch "$T/scr"; rm "$SR/applied"; }
mv "$SR" "$T/aside"; kept_open "and a clean of a run whose directory is gone" 'is an open review of feature/left' "$DA" local clean "$SR"
kept_open "and clean --stale of one" 'directory gone, saved report in' "$DA" local clean --stale 0 --yes --scratch "$T/scr"
run "$DA" local clean "$SR" --discard
{ [ "$rc" = 0 ] && saw 'its verdict \(revise\) and its report are kept' && [ "$(open_runs)" = 0 ] && grep -q '^verdict: revise' "$T/s/history/signoff/sess-left.${SR##*/}.report.md"; } \
  && ok "clean --discard keeps the report first, here from the saved copy" || no "discard: rc=$rc $(out)"
srev; { [ "$rc" = 1 ] && [ "$(code)" = signoff-revised ] && saw 'is closed already' && saw 'its verdict \(revise\) and its text are kept' && [ ! -e "$T/s/history/signoff/sess-left.json" ]; } \
  && ok "and the next review is refused: the revise is known" || no "after a discard: rc=$rc $(out)"

# with its directory there: the report is kept, then the run is archived, and only then it goes. Each step that fails keeps the run and its record
says revise; sess_open both; SO=$T/s/history/signoff REP=$SO/sess-both.${SR##*/}.report.md; echo wip > "$SR/clone/wip.txt"
arcs() { find "$T/s/runs-archive" -name "${SR##*/}-*.tar.gz" 2>/dev/null; }
there() { [ -f "$SR/out/report.md" ] && [ -f "$SR/clone/wip.txt" ] && [ "$(open_runs)" = 1 ] && [ -f "$SO/sess-both.json" ]; }
if [ "$(id -u)" != 0 ]; then
  chmod 500 "$SO"; run "$DA" local clean "$SR" --discard; chmod 700 "$SO"
  { [ "$rc" = 1 ] && saw 'its report not kept: nothing was removed' && there && [ ! -e "$REP" ] && [ -z "$(arcs)" ]; } && ok "a report that cannot be kept keeps the run, and nothing is archived" || no "report not kept: rc=$rc $(arcs) $(out)"
  chmod 000 "$SR/clone/wip.txt"; run "$DA" local clean "$SR" --discard
  { [ "$rc" = 1 ] && [ "$(code)" = clean-archive-failed ] && [ -f "$REP" ] && [ -z "$(arcs)" ] && there; } && ok "a run that cannot be archived stays, its report kept" || no "no archive: rc=$rc $(arcs) $(out)"
  srev --again; { [ "$rc" = 1 ] && saw 'could not be closed, so no new one was started' && saw '^plan token: ' && there; } && ok "and feature review --again stops there too, with the plan of the discard" || no "--again, no archive: rc=$rc $(out)"
  chmod 600 "$SR/clone/wip.txt"
fi
QARGI_MEMBER_RUN=$SR run "$DA" local clean "$SR" --discard; { [ "$rc" = 2 ] && [ "$(code)" = member-lead-verb ] && there; } && ok "a member cannot discard it" || no "member: rc=$rc $(out)"
run "$DA" local clean "$SR" --discard; l=$(arcs); mkdir "$T/back"; tar -xzf "${l:-none}" -C "$T/back" 2>/dev/null
{ [ "$rc" = 0 ] && [ ! -e "$SR" ] && [ "$(open_runs)" = 0 ] && grep -q '^verdict: revise' "$REP" && [ "$(cat "$T/back/${SR##*/}/clone/wip.txt")" = wip ] && cmp -s "$REP" "$T/back/${SR##*/}/out/report.md" \
  && [ "$(sed -n 's/^.* is an open review of .* are kept: .*/kept/p; s/^archived .*/archived/p' "$T/o" | paste -sd' ')" = 'kept archived' ]; } \
  && ok "clean --discard keeps the report of an open review, then archives the run, then removes it" || no "report and archive: rc=$rc [$l] $(out)"
# the drops of feature review itself go the same way
says accept; sess_open drop; commit_on "$T/sess" feature/drop 'echo d2 > drop.txt'; srev
{ [ "$rc" = 4 ] && [ -n "$(arcs)" ] && saw "^archived $SR: $(arcs) " && saw '^restore it: tar ' && [ ! -e "$SR" ] && [ "$(jq -r .run "$SO/sess-drop.json")" != "$SR" ]; } \
  && ok "feature review closes the run of an older head in the lead's session, and names its archive" || no "drop: rc=$rc $(arcs) $(out)"
"$DA" local clean "$(jq -r .run "$SO/sess-drop.json")" --discard >/dev/null 2>&1; rm -f "$SO/sess-drop.json"
# what a save left of a run that the registry does not name goes with clean --orphans, but not while an open review names the run
OR=$T/s/runs/.retired.qargi.orphan.AbCdEf; mkdir -p "$OR/out"; echo 'verdict: revise' > "$OR/out/report.md"; find "$OR" -depth -exec touch -d '2001-01-01' {} +
jq -n --arg r "$T/scr/qargi.orphan" '{run: $r, head: "x"}' > "$SO/sess-orphan.json"
orphans() { run "$DA" local clean --orphans; run "$DA" local clean --orphans --plan "$(tokof)"; }
orphans; { [ "$rc" = 1 ] && saw "^kept $OR: its run qargi.orphan is an open review" && [ -f "$OR/out/report.md" ]; } && ok "clean --orphans keeps what is left of an open review" || no "orphan of an open review: rc=$rc $(out)"
rm "$SO/sess-orphan.json"; orphans; { [ "$rc" = 0 ] && [ ! -e "$OR" ] && saw "^archived $OR: "; } && ok "(control) and archives and removes it when no review is open" || no "orphan: rc=$rc $(out)"

# --- 3. a verdict that cannot be read
printf '# Findings\n\nBLOCKER: data is lost\n\nthis cannot be merged\n' > "$T/report"; sess_open odd; m=$(marks)
srev; { [ "$rc" = 1 ] && [ "$(code)" = signoff-not-taken ] && saw 'the last line must be' && [ "$(marks)" = "$m" ] && [ "$(open_runs)" = 1 ]; } && ok "a report without a verdict: no mark" || no "no verdict: rc=$rc $(out)"
srev --again; { [ "$rc" = 1 ] && [ "$(code)" = signoff-disputed ] && saw 'no verdict that can be read' && [ "$(open_runs)" = 0 ] && grep -q 'the verdict of a review of this head cannot be read' <<<"$(note_of odd sess)"; } \
  && ok "--again keeps it, and it counts like a revise" || no "unknown: rc=$rc $(out)"

SF=form; "$DA" feature start form --project sess >/dev/null 2>&1; commit_on "$T/sess" feature/form 'echo f > form.txt'; srev; SR=$(jq -r .run "$T/s/history/signoff/sess-form.json"); m=$(marks)
says accept; sed 's/^verdict: accept$/**&**/' "$T/report" | "$DA" local report "$SR" >/dev/null 2>&1; srev
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-not-taken ] && saw 'the last line must be' && [ "$(marks)" = "$m" ]; } || no "(setup) a report of a wrong form: rc=$rc $(out)"
"$DA" local report "$SR" --force < "$T/report" >/dev/null 2>&1; srev
{ [ "$rc" = 0 ] && [ "$(marks)" = $((m + 1)) ] && [ "$(open_runs)" = 0 ]; } && ok "a report whose last line alone was wrong is taken in once it is corrected" || no "corrected: rc=$rc $(out)"

# --- 4. a history that cannot be read whole
printf '{"attempt":1,"command":"x","entry_kind":"suite","cut-off-line' >> "$HF"; run "$DA" history --project sess
grep -q 'cannot be read' <<<"$(note_of two sess)" && no "a torn line of a suite run counts as a review: $(note_of two sess)" || ok "a torn line that says it is a suite run is none of a review"
printf '\n{"cut-off-line' >> "$HF"; SF=two srev --again
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-history-damaged ] && saw 'cannot be read: line [0-9]+ of' && saw 'qargi history repair'; } && ok "with any other no review is started, and the line is named" || no "damaged: rc=$rc $(out)"
QARGI_MEMBER_RUN=$T/scr/qargi.aaaaaa run "$DA" history repair --project sess; { [ "$rc" = 1 ] && saw 'not available in a member run'; } && ok "a member cannot repair it" || no "member repair: rc=$rc $(out)"
QARGI_ACTOR=lead-one:coord:odd:1 run "$DA" history repair --project sess; { [ "$rc" = 2 ] && saw 'a coordinator does not run history repair' && grep -q cut-off-line "$HF"; } && ok "nor a coordinator" || no "actor repair: rc=$rc $(out)"
run "$DA" history repair --project sess
{ [ "$rc" = 0 ] && ! grep -q cut-off-line "$HF" && [ "$(grep -c cut-off-line "$(sed -n 's/^kept: //p' "$T/o")")" = 2 ] && grep -q '"history:repair"' "$T/s/audit.log"; } && ok "history repair moves both to a kept file and logs it" || no "repair: rc=$rc $(out)"
run "$DA" history repair --project sess; { [ "$rc" = 0 ] && saw 'nothing was changed'; } && ok "and then there is nothing left to repair" || no "second repair: rc=$rc $(out)"
[ ! -e "$T/decoy.called" ] && ok "the other qargi on PATH was never called" || no "called: $(cat "$T/decoy.called")"
exit "$fail"

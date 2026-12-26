#!/usr/bin/env bash
# The sign-off of a feature: `qargi feature review NAME` (lib/feature_review.sh, lib/signoff.py). One command writes the brief, prepares a report-only run at the
# head on the advisor profile, runs it, checks the report, leaves a history entry with the mark `signoff` and closes the run. A plain report-only run, a check by
# hand, a member and a report that leaves a changed CI definition out leave no mark, and a clean join of signed features needs none of its own while any other join
# does. What goes wrong on the way is test_feature_review_fail.sh, a second review test_feature_review_again.sh, a runtime of the lead's own session
# and what drops an open run test_feature_review_session.sh, what the history says of a
# head test_signoff.py.
# Offline, scratch homes only (tests/feature_review_setup.sh). Run: tests/test_feature_review.sh
set -u
cd "$(dirname "$0")/.." || exit 1
fail=0 rc=0
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=feature_review_setup.sh
. tests/feature_review_setup.sh

[ -z "$(type -P qargi)" ] || no "(setup) a qargi is on PATH: $(type -P qargi)"   # tests/hermetic.sh hides the host's; the tool of this test is called by its path

# --- 1. one command: a sign-off at the head and a closed run
feature one "$CHANGE"
says accept "$CIPART"
review one; H1=$(tip one)
{ [ "$rc" = 0 ] && saw "^verdict: accept at ${H1:0:12}$" && saw '^sign-off: accept at this head \(signoff-one, .*; 2 changed CI definition\(s\) named and accepted$'; } \
  && ok "one command: exit 0, the verdict and the sign-off line" || no "one command: rc=$rc $(out)"
jq -se --arg h "$H1" --arg b "$(git -C "$R" rev-parse develop)" --arg t "$(git -C "$R" rev-parse "$H1^{tree}")" 'map(select(.entry_kind == "review")) | length == 1 and (.[0] | .verdict == "accept" and .base == "feature/one" and .base_sha == $h
    and .profile == "advisor" and .class == "read-only" and .signoff == {head: $h, tree: $t, base: $b, ci_files: [".github/workflows/new.yml", ".github/workflows/old.yml"]})' "$HF" >/dev/null \
  && ok "one entry, whose mark binds the head, the tree, the commit of develop it began at and the CI definitions, a moved one under both names" || no "entry: $(cat "$HF")"
{ [ "$(open_runs)" = 0 ] && [ ! -e "$T/s/history/signoff/app-one.json" ] && [ -z "$(ls "$T/scr")" ] && [ ! -d "$T/s/history/signoff/app-one.run" ]; } \
  && ok "the run is closed and no record or lock is left" || no "left: $(open_runs) $(ls -R "$T/s/history/signoff" "$T/scr" | head -20)"
rep=$(sed -n 's/^report: //p' "$T/o"); { grep -q '^SECRET_SCAN=' "$rep" && [ "$(sha256sum < "$rep" | cut -c1-64)" = "$(jq -r .report_sha256 "$HF")" ]; } && ok "the report is kept, the one the entry names" || no "report: $rep"
{ grep -qF "The head is $H1" "$T/prompt" && grep -qF 'Changed CI definitions: 2' "$T/prompt" && grep -qF -- '- .github/workflows/old.yml' "$T/prompt" && grep -qF 'Changed test files: 2' "$T/prompt" \
    && grep -qF -- '- tests/test_x.sh' "$T/prompt" && grep -qF 'the whole suite has not run at this head' "$T/prompt" && grep -qF '3 insertions' "$T/prompt" || grep -qE '[0-9]+ insertions' "$T/prompt"; } \
  && ok "the brief names the head, the diff stat, the state of the suite and the changed files that define or run checks" || no "brief: $(grep -n 'Review the finished' -A40 "$T/prompt")"
grep -qxF "DONE: $DA review check ../out --lead" "$T/prompt" && ok "without a qargi on PATH the reviewer's DONE is the one that asks, by its path" || no "DONE: $(grep '^DONE:' "$T/prompt")"
! grep -qF -- '--quick' "$T/prompt" && ok "the brief holds no line of the diff, so a copied line comes from the diff" || no "the brief holds a line of the diff"
grep -q '^sign-off: accept at this head' <<<"$(note_of one)" && ok "feature status says so" || no "status: $(note_of one)"
run "$DA" feature verify one --project app; saw '^sign-off: accept at this head' && ok "feature verify says so" || no "verify: rc=$rc $(out)"
run "$DA" feature finish one --project app; { saw '^sign-off: accept at this head' && saw '^plan token:'; } && ok "the finish plan says so, and still asks as before" || no "finish plan: rc=$rc $(out)"
"$DA" history --project app --kind review 2>&1 | grep -q 'accept (sign-off)' && ok "qargi history tells it from another accept" || no "history list"
n=$(wc -l < "$T/starts"); review one; { [ "$rc" = 0 ] && [ "$(entries)" = 1 ] && [ "$(wc -l < "$T/starts")" = "$n" ]; } && ok "asked again at a signed head: nothing is started" || no "again: rc=$rc $(out)"

# --- 2. what is no sign-off
feature two 'echo two > two.txt'
prep=$("$DA" local prepare --repo "$R" --base feature/two --slug plain --scratch "$T/scr" --role review --profile advisor 2>&1); PR=$(sed -n 's/^RUN=//p' <<<"$prep")
says accept; "$DA" local report "$PR" < "$T/report" >/dev/null 2>&1; run "$DA" review check "$PR/out" --lead
{ [ "$rc" = 0 ] && [ "$(marks)" = 1 ] && [ "$(entries)" = 2 ] && grep -q '^sign-off: none at this head: qargi feature review two$' <<<"$(note_of two)"; } \
  && ok "a plain report-only run on the same profile and head, checked by hand, is no sign-off" || no "plain run: rc=$rc $(marks) $(entries) $(note_of two) $(out)"
"$DA" local clean "$PR" >/dev/null 2>&1
run python3 -I "$TOOL/lib/history_write.py" review --project app --run r --slug s --facts /dev/null --signoff x
[ "$rc" = 2 ] && saw 'unrecognized arguments' && ok "the writer of review check has no option for the mark" || no "history_write: rc=$rc $(out)"
QARGI_MEMBER_RUN=$T/scr/qargi.aaaaaa review two; { [ "$rc" = 2 ] && saw 'not available in a member run' && [ "$(marks)" = 1 ]; } && ok "a member run cannot ask for one" || no "member: rc=$rc $(out)"
jq -n --arg r "$PR" --arg h "$(tip two)" '{run: $r, head: $h, tree: $h}' > "$T/rec"
QARGI_MEMBER_RUN=$T/scr/qargi.aaaaaa run python3 -I "$TOOL/lib/signoff.py" take --project app --repo "$R" --branch feature/two --record "$T/rec" --facts /dev/null --base-sha x --report "$T/x"
{ [ "$rc" = 1 ] && saw 'a member run cannot take in' && [ "$(marks)" = 1 ]; } && ok "nor call the writer" || no "member writer: rc=$rc $(out)"
commit_on "$R" feature/one 'echo later > later.txt'
grep -q '^sign-off: none at this head' <<<"$(note_of one)" && ok "a commit after the sign-off: the new head has none" || no "moved on: $(note_of one)"

# --- 3. the CI definitions in the report
feature ci "$CHANGE"
m=$(marks)
nosign() { # TEXT PATTERN: the last review left an ordinary entry, no mark and a closed run
  { [ "$rc" = 1 ] && [ "$(code)" = signoff-not-taken ] && saw "$2" && [ "$(marks)" = "$m" ] && [ "$(open_runs)" = 0 ]; } && ok "$1" || no "$1: rc=$rc marks=$(marks) open=$(open_runs) $(out)"
}
says accept; review ci; nosign "an accept that names no CI definition is no sign-off" 'new.yml is not named'
# the other ways, asked of the check itself (a review each would only take longer): what judge() says of the report of the last reviewer
judged() { # TEXT PATTERN SECTION
  says accept "$3"
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import signoff as s; r, h = sys.argv[2:4]; print("\n".join(s.judge(r, s.base_of(r, h), h, open(sys.argv[4]).read())[1]))' \
    "$TOOL/lib" "$R" "$(tip ci)" "$T/report" > "$T/o" 2> "$T/e"
  if [ "$2" = none ]; then [ -z "$(out)" ]; else [ "$(out | wc -l)" -ge 1 ] && saw "$2"; fi && ok "$1" || no "$1: $(out)"
}
judged "(control) a whole section has no problem" none "$CIPART"
judged "nor one that leaves the old name of a moved file out" '^.github/workflows/old.yml is not named' "${CIPART%%## accept \`.github/workflows/old*}"
judged "nor one that repeats the names and copies no line of the diff" 'new.yml has no changed line of that file copied' "$(sed 's/^> .*//' <<<"$CIPART")"
judged "nor one whose line is not in the diff" 'old.yml has no changed line of that file copied' "$(sed 's/^> .*/> name: something else/' <<<"$CIPART")"
judged "nor one with the same words for each file" 'has the same words as' "$(sed -e 's/^Every push.*/The change is right and it is fine./' -e 's/^The old workflow.*/The change is right and it is fine./' <<<"$CIPART")"
judged "nor one with no words" 'new.yml has no words on what its change does' "$(sed -e 's/^Every push.*/fine/' <<<"$CIPART")"
judged "nor an accept above a file it does not accept" 'old.yml is not accepted' "$(sed 's/^## accept \(.*old.yml.\)/## revise \1/' <<<"$CIPART")"
judged "nor one that names a file twice" 'new.yml is there twice' "$CIPART$(sed -n '3,5p' <<<"$CIPART")"

# --- 4. joins: a clean one of signed features needs none, any other does
feature ja 'echo a > ja.txt'; feature jb 'echo b > jb.txt'
sign() { # NAME: the entry a review of the feature leaves (written here, since section 1 shows how it comes about)
  jq -sc --arg n "feature/$1" --arg s "signoff-$1" --arg h "$(tip "$1")" --arg b "$(git -C "$R" merge-base develop "feature/$1")" --arg t "$(git -C "$R" rev-parse "feature/$1^{tree}")" 'map(select(.signoff)) | last | .id = $h[0:16] | .slug = $s | .base = $n | .base_sha = $h | .signoff = {head: $h, tree: $t, base: $b, ci_files: []}' "$HF" > "$T/signed" && cat "$T/signed" >> "$HF"
}
sign ja; sign jb
"$DA" feature start jn --project app >/dev/null 2>&1; "$DA" feature merge jn feature/ja --project app >/dev/null 2>&1; "$DA" feature merge jn feature/jb --project app >/dev/null 2>&1
grep -q '^sign-off: a clean join, covered by its members: feature/ja (signoff-ja, .*; feature/jb (signoff-jb' <<<"$(note_of jn)" && ok "a clean join of two signed features is covered by them" || no "clean join: $(note_of jn)"
n=$(wc -l < "$T/starts"); review jn; { [ "$rc" = 0 ] && [ "$(wc -l < "$T/starts")" = "$n" ]; } && ok "and feature review starts nothing for it" || no "review of a clean join: rc=$rc $(out)"
cp "$HF" "$T/hf.keep"; jq -c --arg h "$(tip jb)" 'if .signoff.head == $h then del(.signoff) else . end' "$T/hf.keep" > "$HF"
grep -q '^sign-off: none at this head (feature/jb has none at ' <<<"$(note_of jn)" && ok "not without the sign-off of one member" || no "unsigned member: $(note_of jn)"; cp "$T/hf.keep" "$HF"
commit_on "$R" feature/jn 'echo more > more.txt'
grep -qE '^sign-off: none at this head \([0-9a-f]{12} is work of its own\)' <<<"$(note_of jn)" && ok "nor with a commit of its own" || no "own work: $(note_of jn)"
feature ca 'echo ca > shared.txt'; feature cb 'echo cb > shared.txt'
"$DA" feature start cj --project app >/dev/null 2>&1; "$DA" feature merge cj feature/ca --project app >/dev/null 2>&1; run "$DA" feature merge cj feature/cb --project app
W=$(find "$T/s/conflicts" -mindepth 1 -maxdepth 1 -type d | head -1); echo both > "$W/shared.txt"; git -C "$W" add -A; git -C "$W" commit -q --no-edit; "$DA" feature merge cj feature/cb --resolved --project app >/dev/null 2>&1
grep -qE '^sign-off: none at this head \(the merge [0-9a-f]{12} was resolved by hand\)' <<<"$(note_of cj)" && ok "nor with a conflict resolved by hand" || no "resolved: $(note_of cj)"
echo 'exit 7' > "$T/reviewer"; review cj   # the brief is what counts here
{ [ "$rc" = 1 ] && grep -qF -- "- feature/ca, merged at $(tip ca)" "$T/prompt" && grep -qF -- "- feature/cb, merged at $(tip cb)" "$T/prompt"; } && ok "the brief of its review says what it joins" || no "join brief: rc=$rc $(grep -n merged "$T/prompt")"
sign cj; review cj; { [ "$rc" = 0 ] && saw '^sign-off: accept at this head'; } && ok "such a join is signed off at its own head" || no "join review: rc=$rc $(out)"

# --- 5. what does not start: a feature behind develop, and a runtime that cannot be started
feature behind 'echo b > b.txt'; commit_on "$R" develop 'echo d > d.txt'; n=$(wc -l < "$T/starts"); review behind
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-behind-develop ] && [ "$(wc -l < "$T/starts")" = "$n" ]; } && ok "a feature behind develop is not reviewed" || no "behind: rc=$rc $(out)"
jq '.models.provider.local = "claude-code"' "$T/c/projects/app.json" > "$T/p" && jq --slurpfile a "$T/c/projects/app.json" '.models.provider = $a[0].models.provider | del(.models.runtime_exec)' "$T/p" > "$T/c/projects/app.new"
cp "$T/c/projects/app.json" "$T/app.keep"; mv "$T/c/projects/app.new" "$T/c/projects/app.json"
"$DA" feature sync behind --project app >/dev/null 2>&1; m=$(marks); review behind
{ [ "$rc" = 1 ] && code | grep -qx signoff-not-taken && [ "$(marks)" = "$m" ]; } && ok "a runtime that does not start: no mark" || no "no start: rc=$rc $(out)"
MR=$(jq -r .run "$T/s/history/signoff/app-behind.json"); "$DA" local report "$MR" < "$T/report" >/dev/null 2>&1; review behind
{ [ "$rc" = 1 ] && [ "$(marks)" = "$m" ] && [ -s "$MR/out/report.md" ]; } && ok "a report the lead put into a run that never started is no sign-off" || no "report of nobody: rc=$rc $(marks) $(out)"
exit "$fail"

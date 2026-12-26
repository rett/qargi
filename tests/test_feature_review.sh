#!/usr/bin/env bash
# The sign-off of a feature: `qargi feature review NAME` (lib/feature_review.sh, lib/signoff.py). One command writes the brief, prepares a report-only run at the
# head on the advisor profile, runs it, checks the report, leaves a history entry with the mark `signoff` and closes the run; for a runtime that works in the
# lead's own session the same command is typed again when the member is done. Each way to a mark that was not earned leaves none: a plain report-only run, a
# check by hand, a member, a report that leaves a changed CI definition out or only repeats the brief, a reviewer that died, a head that moved, an entry of
# another head or tree. A revise stays in view, and a clean join of signed features needs no sign-off of its own while any other join does.
# Offline, a copy of the tool with a stand-in runtime (tests/fakeprov.sh), scratch homes only. Run: tests/test_feature_review.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
SRC=$PWD
T=$(mktemp -d); fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm TMPDIR=$T/tmp
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net QARGI_LEAD=lead-one
unset QARGI_PROJECT QARGI_LEAD_RUNTIME QARGI_MEMBER_RUN XDG_CACHE_HOME
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/tmp" "$T/shm" "$T/scr"
trap 'kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
TOOL=$T/tool; mkdir -p "$TOOL"; copy_tool "$SRC" "$TOOL"
DA=$TOOL/bin/qargi
fake_process_bwrap "$T/bwrap" || exit 1
export QARGI_BWRAP=$T/bwrap

# --- the stand-in runtime: its command keeps the prompt and runs $T/reviewer, the reviewer of the case, with the clone and the file of the final message
fake_command_runtime "$SRC" "$TOOL" fakerv '.dispatch.argv[0] = "fakerv" | .dispatch.hidden_paths.prefixes = ["'"$T"'/hidden"]'
mkdir -p "$HOME/.fakerv-members"; python3 tests/dummy_signin.py > "$HOME/.fakerv-members/auth.json"
cat > "$TOOL/stubs/fakerv" <<S
#!/usr/bin/env bash
clone='' final=''
while [ \$# -gt 0 ]; do case \$1 in -C) clone=\$2; shift 2;; -o) final=\$2; shift 2;; *) shift;; esac; done
[ -n "\$final" ] || { echo "fakerv 0.0.1"; exit 0; }   # the question for its version
cat > "$T/prompt"
echo run >> "$T/starts"
. "$T/reviewer"
S
export PATH=$TOOL/stubs:$PATH
cd "$T" || exit 1   # outside any run directory: a verb run from below a member's run is a member run

commit_on() { # REPO BRANCH SCRIPT: one commit on BRANCH, made by SCRIPT in a temporary worktree
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$1" worktree add -q "$w" "$2"; ( cd "$w" && eval "$3" && git add -A && git commit -q -m "work" ); git -C "$1" worktree remove --force "$w"
}
project() { # NAME RUNTIME
  local r=$T/$1
  git init -q -b master "$r"; mkdir -p "$r/.github/workflows" "$r/tests"
  printf 'name: old\non: push\njobs:\n  a:\n    steps:\n      - run: bash tests/run.sh --all\n' > "$r/.github/workflows/old.yml"
  echo 'echo run' > "$r/tests/run.sh"; echo one > "$r/shared.txt"
  git -C "$r" add -A; git -C "$r" commit -q -m one; git -C "$r" branch develop; git -C "$r" checkout -q -b parked
  jq -n --arg n "$1" --arg p "$r" --arg rt "$2" '{schema: 1, project: $n, methodology: "gitflow", repo: {url: ("https://github.com/example/" + $n), path: $p, long_lived: ["master", "develop"]},
    models: {provider: {local: $rt}}, test_command: "bash tests/run.sh"}' > "$T/c/projects/$1.json"
}
project app fakerv; pin_stubs "$TOOL" "$T/c/projects/app.json" fakerv
project sess claude-code; "$DA" agent add reviewer --roles review --project sess >/dev/null 2>&1
R=$T/app HF=$T/s/history/app.jsonl
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
code() { sed -n 's/^qargi-refusal\/1 .*"code":"\([a-z-]*\)".*/\1/p' "$T/e"; }
review() { run "$DA" feature review "$@" --project app --scratch "$T/scr"; }
tip() { git -C "$R" rev-parse "refs/heads/feature/$1"; }
marks() { [ -f "$HF" ] && jq -c 'select(.signoff)' "$HF" | wc -l || echo 0; }
entries() { [ -f "$HF" ] && jq -c 'select(.entry_kind == "review")' "$HF" | wc -l || echo 0; }
open_runs() { jq -rs 'group_by(.run) | map(.[-1] | select(.cleaned == null)) | length' "$T/s/local-runs.jsonl"; }
note_of() { "$DA" feature status "$1" --project "${2:-app}" 2>&1 | grep '^sign-off:'; }
feature() { "$DA" feature start "$1" --project app >/dev/null 2>&1 || no "(setup) feature start $1"; commit_on "$R" "feature/$1" "$2"; }

# the reviewers
CIPART='# Check definitions

## accept `.github/workflows/new.yml`
> +      - run: bash tests/run.sh --quick
Every push now runs only the quick part of the tests, which the branch wants.

## accept `.github/workflows/old.yml`
> name: old
The old workflow goes away because the new file takes its place.
'
says() { # VERDICT [CI PART]: a reviewer that ends with this report
  { printf '# Findings\n\nnone\n\n%s\n# Checked\n\nread the diff\n\nverdict: %s\n' "${2:-}" "$1"; } > "$T/report"
  # the card of a run asks for the line of the secret scan in the report
  cat > "$T/reviewer" <<S
while IFS= read -r l; do printf '%s\n' "\$l"; [ "\$l" != 'read the diff' ] || grep '^SECRET_SCAN=' '$T/prompt'; done < '$T/report' > "\$final"
S
}

# --- 1. one command: a sign-off at the head and a closed run
CHANGE='sed -e "s/name: old/name: new/" -e "s/--all/--quick/" .github/workflows/old.yml > .github/workflows/new.yml; git rm -q .github/workflows/old.yml; echo "echo x" > tests/test_x.sh; echo "echo faster" > tests/run.sh'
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
# an entry of another head, of another tree, and a marked entry that says revise
H2=$(tip two) t2=$(git -C "$R" rev-parse "feature/two^{tree}") b2=$(git -C "$R" rev-parse develop)
craft() { cp "$HF" "$T/hf.keep"; jq -c --arg h "$H2" --arg b "$b2" --arg t "$t2" "select(.signoff) | .id = \"00000000000000ff\" | .base = \"feature/two\" | .base_sha = \$h | .signoff = {head: \$h, tree: \$t, base: \$b, ci_files: []} | $1" "$T/hf.keep" >> "$HF"; }
craft .; grep -q '^sign-off: accept' <<<"$(note_of two)" && ok "(control) an entry of this head and tree counts" || no "control: $(note_of two)"; cp "$T/hf.keep" "$HF"
for c in ".signoff.head = \"$H1\"" ".base_sha = \"$H1\"" ".signoff.tree = \"$H1\"" '.verdict = "revise"' 'del(.signoff)' 'del(.signoff.base)'; do
  craft "$c"; grep -q '^sign-off: none' <<<"$(note_of two)" && ok "an entry with $c is none" || no "crafted $c: $(note_of two)"; cp "$T/hf.keep" "$HF"
done
commit_on "$R" feature/one 'echo later > later.txt'
grep -q '^sign-off: none at this head' <<<"$(note_of one)" && ok "a commit after the sign-off: the new head has none" || no "moved on: $(note_of one)"
cp "$HF" "$T/hf.keep"; jq -c 'if .signoff then .signoff.ci_files = [] else . end' "$T/hf.keep" > "$HF"; git -C "$R" branch -q feature/back "$H1"
grep -q '^sign-off: none at this head (the one there does not name .github/workflows/new.yml, .github/workflows/old.yml)' <<<"$(note_of back)" \
  && ok "an entry that does not name the CI definitions of the range is none" || no "ci of the entry: $(note_of back)"
cp "$T/hf.keep" "$HF"; git -C "$R" branch -q -D feature/back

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

# --- 4. a failure in the middle leaves no mark and can be run again
feature mid 'echo mid > mid.txt'; m=$(marks)
echo 'exit 7' > "$T/reviewer"; review mid
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-not-taken ] && saw 'has no sign-off \(reviewer\)' && [ "$(marks)" = "$m" ] && [ "$(open_runs)" = 1 ]; } && ok "a reviewer that dies: no mark, the run kept to look at" || no "dies: rc=$rc $(open_runs) $(out)"
MR=$(jq -r .run "$T/s/history/signoff/app-mid.json")
says accept; "$DA" local report "$MR" --force < "$T/report" >/dev/null 2>&1; review mid
{ [ "$rc" = 1 ] && [ "$(marks)" = "$m" ]; } && ok "a report put into the run of a reviewer that died is no sign-off" || no "own report: rc=$rc $(marks) $(out)"
review mid --again; { saw 'its report on [0-9a-f]{12} (says accept and is in the history without the mark|could not be written)' && [ "$rc" = 0 ] && [ "$(marks)" = $((m + 1)) ] && [ "$(open_runs)" = 0 ]; } && ok "--again says what became of that report, drops the run and asks a new reviewer" || no "after a death: rc=$rc $(out)"
feature mid2 'echo mid2 > mid2.txt'; m=$(marks)
: > "$T/reviewer"; review mid2; { [ "$rc" = 1 ] && [ "$(marks)" = "$m" ]; } && ok "a reviewer without a report: no mark" || no "no report: rc=$rc $(out)"
says maybe; review mid2   # a run without a report is dropped by the next call
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-not-taken ] && saw 'the last line must be' && [ "$(marks)" = "$m" ]; } && ok "a report without a verdict: no mark" || no "no verdict: rc=$rc $(out)"
# the lead takes a task in while the reviewer works: that move is in the lead's ref journal, so local verify has nothing against it
mkfifo "$T/gate"; says accept; mv "$T/reviewer" "$T/reviewer.accept"; printf 'read -r _ < "%s"\n. "%s"\n' "$T/gate" "$T/reviewer.accept" > "$T/reviewer.wait"; cp "$T/reviewer.wait" "$T/reviewer"
later() { # NAME [OPTION]: the review of NAME in the background (BG, $T/bg.out), up to where its reviewer waits for a line in $T/gate
  local n; n=$(wc -l < "$T/starts"); "$DA" feature review "$@" --project app --scratch "$T/scr" > "$T/bg.out" 2>&1 & BG=$!
  wait_until '[ "$(wc -l < "$T/starts")" -gt '"$n"' ]' 60
}
old=$(tip mid2); git -C "$R" branch -q agent/mid2-task feature/mid2; commit_on "$R" agent/mid2-task 'echo task > task.txt'
later mid2 --again; "$DA" feature merge mid2 agent/mid2-task --project app > "$T/o" 2>&1 || no "(setup) merge of a task: $(cat "$T/o")"
echo go > "$T/gate"; wait "$BG"; rc=$?
{ [ "$rc" = 1 ] && [ "$(tip mid2)" != "$old" ] && grep -qF 'has no sign-off (head-moved)' "$T/bg.out" && [ "$(marks)" = "$m" ]; } && ok "a head that moves while the review runs: no mark" || no "moved: rc=$rc $(marks) $(cat "$T/bg.out")"
says accept; review mid2
{ [ "$rc" = 0 ] && saw "the open review was of ${old:0:12}" && [ "$(marks)" = $((m + 1)) ] && [ "$(jq -rs 'map(select(.signoff)) | last | .signoff.head' "$HF")" = "$(tip mid2)" ] && [ "$(open_runs)" = 0 ]; } \
  && ok "the same command then closes the old run and signs off the new head" || no "after a move: rc=$rc $(open_runs) $(out)"
feature behind 'echo b > b.txt'; commit_on "$R" develop 'echo d > d.txt'; n=$(wc -l < "$T/starts"); review behind
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-behind-develop ] && [ "$(wc -l < "$T/starts")" = "$n" ]; } && ok "a feature behind develop is not reviewed" || no "behind: rc=$rc $(out)"
jq '.models.provider.local = "claude-code"' "$T/c/projects/app.json" > "$T/p" && jq --slurpfile a "$T/c/projects/app.json" '.models.provider = $a[0].models.provider | del(.models.runtime_exec)' "$T/p" > "$T/c/projects/app.new"
cp "$T/c/projects/app.json" "$T/app.keep"; mv "$T/c/projects/app.new" "$T/c/projects/app.json"
"$DA" feature sync behind --project app >/dev/null 2>&1; m=$(marks); review behind
{ [ "$rc" = 1 ] && code | grep -qx signoff-not-taken && [ "$(marks)" = "$m" ]; } && ok "a runtime that does not start: no mark" || no "no start: rc=$rc $(out)"
MR=$(jq -r .run "$T/s/history/signoff/app-behind.json"); "$DA" local report "$MR" < "$T/report" >/dev/null 2>&1; review behind
{ [ "$rc" = 1 ] && [ "$(marks)" = "$m" ] && [ -s "$MR/out/report.md" ]; } && ok "a report the lead put into a run that never started is no sign-off" || no "report of nobody: rc=$rc $(marks) $(out)"
cp "$T/app.keep" "$T/c/projects/app.json"; review behind --again; { [ "$rc" = 0 ] && [ "$(marks)" = $((m + 1)) ]; } && ok "and --again gets a real one" || no "start again: rc=$rc $(out)"

# --- 5. a revise stands for its head, and nothing drops one unseen
feature kind 'echo k > k.txt'; m=$(marks)
says revise; review kind; { [ "$rc" = 1 ] && [ -z "$(code)" ] && saw '^verdict: revise' && [ "$(marks)" = "$m" ] && [ "$(open_runs)" = 0 ]; } && ok "a revise closes the run and is no sign-off" || no "revise: rc=$rc $(out)"
says accept; n=$(wc -l < "$T/starts"); review kind; { [ "$rc" = 1 ] && [ "$(code)" = signoff-revised ] && [ "$(wc -l < "$T/starts")" = "$n" ]; } && ok "the same head is not reviewed again" || no "revised: rc=$rc $(out)"
review kind --again
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-disputed ] && [ "$(marks)" = $((m + 1)) ] && saw 'sign-off: a review of this head says revise' && grep -q '^sign-off: disputed' <<<"$(note_of kind)"; } \
  && ok "a second opinion that accepts leaves the head disputed: exit 1" || no "kinder: rc=$rc $(out)"
n=$(wc -l < "$T/starts"); review kind; { [ "$rc" = 1 ] && [ "$(code)" = signoff-disputed ] && [ "$(wc -l < "$T/starts")" = "$n" ]; } && ok "and so does each later call, which starts nothing" || no "disputed: rc=$rc $(out)"
commit_on "$R" feature/kind 'echo settled > k.txt'; review kind
{ [ "$rc" = 0 ] && grep -qF 'An earlier review of this branch' "$T/prompt" && [ "$(note_of kind | wc -l)" = 1 ]; } && ok "a new commit with a review of its own ends it, and the brief names the revise" || no "settled: rc=$rc $(out)"
feature died 'echo d2 > died.txt'; m=$(marks); says revise; echo 'exit 7' >> "$T/reviewer"; review died; [ "$rc" = 1 ] || no "(setup) died: rc=$rc"
grep -q 'a review of this head says revise' <<<"$(note_of died)" && ok "the revise of a reviewer that then died is in view at once" || no "died, note: $(note_of died)"
says accept; n=$(wc -l < "$T/starts"); review died --again
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-revised ] && [ "$(wc -l < "$T/starts")" = "$n" ] && [ "$(open_runs)" = 0 ] && [ "$(marks)" = "$m" ] && grep -q 'a review of this head says revise' <<<"$(note_of died)" \
    && grep -q '^verdict: revise' "$T"/s/history/signoff/app-died.*.report.md; } && ok "--again keeps it, text and verdict, before the run is dropped, and asks nobody" || no "died, --again: rc=$rc $(out)"
feature hurry 'echo h > h.txt'; says accept; mv "$T/reviewer" "$T/reviewer.accept"; cp "$T/reviewer.wait" "$T/reviewer"; n=$(wc -l < "$T/starts")
setsid "$DA" feature review hurry --project app --scratch "$T/scr" > "$T/bg.out" 2>&1 & BG=$!
wait_until '[ "$(wc -l < "$T/starts")" -gt '"$n"' ]' 60
kill -TERM "$BG"; wait "$BG"; rc=$?   # the reviewer still waits: the verb ends without it
{ [ "$rc" = 143 ] && grep -qF 'interrupted: no sign-off was written' "$T/bg.out" && grep -q '^sign-off: a review of this head is open' <<<"$(note_of hurry)"; } && ok "a signal stops the reviewer and the verb at once" || no "signal: rc=$rc $(cat "$T/bg.out")"
"$DA" local clean "$(jq -r .run "$T/s/history/signoff/app-hurry.json")" --discard >/dev/null 2>&1

# --- 6. two leads
feature pair 'echo p > p.txt'; says accept; mv "$T/reviewer" "$T/reviewer.accept"; cp "$T/reviewer.wait" "$T/reviewer"
later pair
review pair; { [ "$rc" = 1 ] && saw 'another review of feature/pair is running'; } && ok "a second review of the same feature waits for no one: it is refused" || no "two at once: rc=$rc $(out)"
QARGI_LEAD=lead-two review pair; [ "$rc" = 1 ] && ok "and so is another lead's" || no "another lead: rc=$rc $(out)"
echo go > "$T/gate"; wait "$BG"; rc=$?; [ "$rc" = 0 ] && ok "(control) the first one ends with its sign-off" || no "the first: rc=$rc $(cat "$T/bg.out")"

# --- 7. joins: a clean one of signed features needs none, any other does
feature ja 'echo a > ja.txt'; feature jb 'echo b > jb.txt'
says accept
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
review cj; { [ "$rc" = 0 ] && saw '^sign-off: accept at this head' && grep -qF -- '- feature/ca, merged at' "$T/prompt"; } && ok "such a join is signed off at its own head, and the brief says what it joins" || no "join review: rc=$rc $(out)"

# --- 8. a runtime of the lead's own session: two commands
"$DA" feature start two --project sess >/dev/null 2>&1; commit_on "$T/sess" feature/two 'echo s > s.txt'; HF=$T/s/history/sess.jsonl
srev() { run "$DA" feature review two --project sess --scratch "$T/scr"; }
srev; SR=$(jq -r .run "$T/s/history/signoff/sess-two.json")
{ [ "$rc" = 4 ] && saw "hand it this task block.*: $SR/task.md" && saw '2. when it is done: qargi feature review two$' && [ -f "$SR/task.md" ] && [ "$(marks)" = 0 ]; } \
  && ok "the first names the task block and the command that takes the report in (exit 4)" || no "in session: rc=$rc $(out)"
srev; { [ "$rc" = 4 ] && [ "$(jq -r .run "$T/s/history/signoff/sess-two.json")" = "$SR" ]; } && ok "asked too early it names them again and starts nothing" || no "too early: rc=$rc $(out)"
"$DA" local report "$SR" < "$T/report" >/dev/null 2>&1; run "$DA" review check "$SR/out" --lead
{ [ "$rc" = 0 ] && [ "$(marks)" = 0 ] && grep -q '^sign-off: none' <<<"$(note_of two sess)"; } && ok "a review check by hand of that very run is no sign-off" || no "check by hand: rc=$rc $(out)"
srev; { [ "$rc" = 0 ] && [ "$(marks)" = 1 ] && [ "$(open_runs)" = 0 ]; } && ok "the second takes it in: a sign-off and a closed run" || no "second: rc=$rc $(out)"
# a revise that waits to be taken in is not lost to --again
commit_on "$T/sess" feature/two 'echo s2 > s.txt'; says revise; srev; SR=$(jq -r .run "$T/s/history/signoff/sess-two.json")
"$DA" local report "$SR" < "$T/report" >/dev/null 2>&1; m=$(marks)
run "$DA" feature review two --project sess --scratch "$T/scr" --again
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-revised ] && [ "$(open_runs)" = 0 ] && [ "$(marks)" = "$m" ] && [ "$(jq -rs 'last | .verdict' "$HF")" = revise ] && grep -q 'says revise' <<<"$(note_of two sess)"; } \
  && ok "--again takes a waiting revise into the history and refuses; nobody else is asked" || no "waiting revise: rc=$rc $(open_runs) $(out)"
printf '{"torn' >> "$HF"; run "$DA" feature review two --project sess --scratch "$T/scr" --again
{ [ "$rc" = 1 ] && [ "$(code)" = signoff-history-damaged ] && saw 'cannot be read: line [0-9]+ of'; } && ok "with a line of the history that cannot be read no review is started, and the line is named" || no "damaged: rc=$rc $(out)"
exit "$fail"

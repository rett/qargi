#!/usr/bin/env bash
# `qargi local report RUN [--findings] [--from FILE] [--force]`: the member's own way to put its report into OUT when its file tool is refused.
# Standard input (or a file under OUT) becomes OUT/report.md (--findings: OUT/findings.md) and a minimal manifest.json when OUT has none; paths stay inside
# OUT; it is no lead-only verb (the guard lets a read-only member run it), and it refuses a build run, a run the lead's registry does not name and the
# run of another member. Run: tests/test_local_report.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
# the checks run from the scratch directory, not the checkout: a checkout inside a run directory (the clone of a member) makes every check here a member's,
# whose review check leaves no history entry (marshal_refs.in_member_run reads the current directory)
cd "$T" || exit 1
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/shm" "$T/scr"
# Prepare probes the sandbox even though these runs only exercise reporting and the guard.
fake_process_bwrap "$T/bwrap" || exit 1
export QARGI_BWRAP=$T/bwrap
A=$T/app; git init -q -b master "$A"; git -C "$A" config user.name lead; git -C "$A" config user.email lead@example.net
echo a > "$A/a.txt"; git -C "$A" add -A; git -C "$A" commit -q -m base; git -C "$A" branch develop; git -C "$A" checkout -q -b parked
jq -n --arg p "$A" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, models:{provider:{local:"claude-code", cloud:"claude-platform"}}, test_command:"true"}' > "$T/c/projects/app.json"
prep() {
  local output run
  done_arg "${2:-review}"
  output=$("$DA" local prepare ${DONE_ARG[@]+"${DONE_ARG[@]}"} --repo "$A" --base develop --slug "$1" --scratch "$T/scr" --role "${2:-review}") \
    || { no "(setup) prepare $1 failed: $output" >&2; return 1; }
  run=$(sed -n 's/^RUN=//p' <<<"$output")
  [[ -n $run && -d $run/clone && -d $run/out ]] || { no "(setup) prepare $1 returned no usable run: $output" >&2; return 1; }
  printf '%s\n' "$run"
}
MSG=$T/message.md; printf '# Findings\n\nnone: if n > 0 the line is fine\n\ngit push is only text here\n\n# Checked\n\nread the diff\n\nverdict: accept\n' > "$MSG"

R1=$(prep rep1) || exit 1
out=$($DA local report "$R1" < "$MSG" 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s "$MSG" "$R1/out/report.md" && grep -q "wrote $R1/out/report.md" <<<"$out" && grep -q "wrote $R1/out/manifest.json" <<<"$out"; } \
  && ok "local report writes standard input as OUT/report.md and says what it wrote" || no "report: rc=$rc $out"
grep -qx "next: qargi review check $R1/out --lead" <<<"$out" && ok "and its hint is the check with --lead: a verdict of revise is a good report" || no "report hint: $out"
{ [ "$(jq -r '.status' "$R1/out/manifest.json")" = DONE ] && [ "$(jq -c '.commits' "$R1/out/manifest.json")" = '[]' ] && [ "$(jq -r '.base.sha' "$R1/out/manifest.json")" = "$(git -C "$A" rev-parse develop)" ] \
  && jq -e '.artifacts == [{"path":"report.md","kind":"report"}]' "$R1/out/manifest.json" >/dev/null; } && ok "and a minimal manifest.json that names the report" || no "manifest: $(cat "$R1/out/manifest.json" 2>&1)"
out=$($DA review check "$R1/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "report-only run" <<<"$out"; } && ok "review check accepts what local report wrote" || no "check: rc=$rc $out"
# the lead's check of a registered report-only run leaves one entry in the history of the project (lib/history.py): the verdict word, the hash of the report and what the
# registry records of the run, never the text of the report
HF=$T/s/history/app.jsonl
jq -e --arg id "${R1##*/}" --arg h "$(sha256sum "$R1/out/report.md" | cut -d' ' -f1)" --arg b "$(git -C "$A" rev-parse develop)" \
  'select(.entry_kind == "review") | .kind == "qargi-history-entry" and .schema == 1 and .project == "app" and .run == $id and .slug == "rep1" and .verdict == "accept" and .report_sha256 == $h
   and .base == "develop" and .base_sha == $b and .role == "review" and .class == "read-only" and .profile == "review" and .runtime == "claude-code" and .model == "unknown" and .vendor == "claude" and .tests_run == null and (.id | test("^[0-9a-f]{16}$"))' "$HF" >/dev/null \
  && [ "$(wc -l < "$HF")" = 1 ] && ! grep -q 'if n > 0' "$HF" && [ "$(stat -c %a "$HF")" = 600 ] \
  && ok "review check leaves a review entry: the verdict, the sha256 of the report, the run, role, class and base from the registry, and no report text" || no "review entry: $(cat "$HF" 2>&1)"
printf '# Findings\n\nnone\n\nverdict: revise\n' | $DA local report "$R1" --force >/dev/null 2>&1
$DA review check "$R1/out" >/dev/null 2>&1; rc=$?; $DA review check "$R1/out" --lead >/dev/null 2>&1; rc2=$?
{ [ $rc = 1 ] && [ $rc2 = 0 ] && [ "$(jq -rs 'map(.verdict) | join(",")' "$HF")" = accept,revise,revise ]; } && ok "a revise verdict is recorded each time it is checked (exit 1 without --lead, 0 with it)" || no "revise entries: rc=$rc rc2=$rc2 $(jq -c .verdict "$HF")"
printf '# Findings\n\nsecond\n' | $DA local report "$R1" --force >/dev/null 2>&1; $DA review check "$R1/out" >/dev/null 2>&1
[ "$(wc -l < "$HF")" = 3 ] && ok "a report with no verdict line fails the check and leaves no entry" || no "an entry for a failed check: $(wc -l < "$HF")"
# a member that works in the lead's own session has no QARGI_MEMBER_RUN: its check from the run's clone (or from its TMP) is a member's, so no entry is left;
# the same check from outside, the lead's, leaves one
unset QARGI_MEMBER_RUN
printf '# Findings\n\nnone\n\nverdict: accept\n' | $DA local report "$R1" --force >/dev/null 2>&1
out=$(cd "$R1/clone" && $DA review check ../out --lead 2>&1); rc=$?
out2=$(cd "$(cat "$R1/tmpdir")" && $DA review check "$R1/out" 2>&1); rc2=$?
{ [ $rc = 0 ] && [ $rc2 = 0 ] && grep -q "report-only run" <<<"$out" && [ "$(wc -l < "$HF")" = 3 ]; } && ok "review check from inside a run's clone or TMP without the member mark is a member's: no history entry" || no "member without mark: rc=$rc rc2=$rc2 lines=$(wc -l < "$HF") $out $out2"
out=$(cd "$T" && $DA review check "$R1/out" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(wc -l < "$HF")" = 4 ]; } && ok "the same check from outside, the lead's, leaves its entry" || no "lead from outside: rc=$rc lines=$(wc -l < "$HF") $out"
printf '# Findings\n\nnone: if n > 0 the line is fine\n\ngit push is only text here\n\n# Checked\n\nread the diff\n\nverdict: accept\n' | $DA local report "$R1" --force >/dev/null 2>&1
out=$($DA local report "$R1" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "exists already" <<<"$out"; } && ok "it does not overwrite a report" || no "overwrite: rc=$rc $out"
printf '# Findings\n\nsecond\n' | $DA local report "$R1" --force >/dev/null 2>&1
{ grep -q second "$R1/out/report.md" && [ -z "$(find "$R1/out" -name '.*' -type f)" ]; } && ok "--force replaces it and leaves no temporary file" || no "force"
jq '.task = "mine"' "$R1/out/manifest.json" > "$T/m.json" && cp "$T/m.json" "$R1/out/manifest.json"; printf '# Findings\n\nthird\n' | $DA local report "$R1" --force >/dev/null 2>&1
[ "$(jq -r .task "$R1/out/manifest.json")" = mine ] && ok "a manifest the member wrote is kept" || no "manifest kept"

# --- a file under OUT as the input, and nothing outside OUT
R2=$(prep rep2) || exit 1
printf '# Findings\n\nfrom a draft\n' > "$R2/out/draft.txt"
out=$($DA local report "$R2" --from draft.txt 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s "$R2/out/draft.txt" "$R2/out/report.md"; } && ok "--from takes a file under OUT (a relative name is relative to OUT)" || no "from: rc=$rc $out"
R3=$(prep rep3) || exit 1
printf 'outside\n' > "$T/outside.md"; ln -s "$T/outside.md" "$R3/out/link.md"; printf 'x\n' > "$R3/real.md"
for f in "$T/outside.md" "../real.md" "$R3/real.md" link.md ../../../../etc/hostname missing.md .; do
  out=$($DA local report "$R3" --from "$f" 2>&1); rc=$?
  { [ $rc != 0 ] && [ ! -e "$R3/out/report.md" ]; } && ok "--from $f is refused and nothing is written" || no "from $f: rc=$rc $out"
done
$DA local report "$R3" --from report.md >/dev/null 2>&1; [ $? != 0 ] && [ ! -e "$R3/out/report.md" ] && ok "--from cannot name the file it writes" || no "from itself"
head -c 1100000 /dev/zero | tr '\0' a > "$R3/out/big.txt"
out=$($DA local report "$R3" --from big.txt 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "too large" <<<"$out" && [ ! -e "$R3/out/report.md" ]; } && ok "a file over the size limit is refused" || no "big: rc=$rc $out"
out=$(head -c 1100000 /dev/zero | tr '\0' a | $DA local report "$R3" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "too large" <<<"$out" && [ ! -e "$R3/out/report.md" ] && [ -z "$(find "$R3/out" -name '.report.*')" ]; } && ok "so is a standard input over it, and no temporary file stays" || no "big stdin: rc=$rc $out"

# --- findings.md
R4=$(prep rep4) || exit 1
out=$($DA local report "$R4" --findings < "$MSG" 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s "$MSG" "$R4/out/findings.md" && [ ! -e "$R4/out/report.md" ] && jq -e '.artifacts[0].path == "findings.md"' "$R4/out/manifest.json" >/dev/null; } \
  && ok "--findings writes OUT/findings.md, not report.md, and the manifest names it" || no "findings: rc=$rc $out"

# --- what it refuses
out=$($DA local report "$R4" < /dev/null 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "empty" <<<"$out"; } && ok "an empty message is refused" || no "empty: rc=$rc $out"
RB=$(prep repbuild build) || exit 1
out=$($DA local report "$RB" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "not a read-only run" <<<"$out" && [ ! -e "$RB/out/report.md" ]; } && ok "a build run is refused: its product is patches" || no "build: rc=$rc $out"
R5=$(prep rep5) || exit 1
mkdir "$T/elsewhere"; rmdir "$R5/out"; ln -s "$T/elsewhere" "$R5/out"
out=$($DA local report "$R5" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "link" <<<"$out" && [ -z "$(ls -A "$T/elsewhere")" ]; } && ok "an OUT that is a link is refused and nothing is written through it" || no "out link: rc=$rc $out"
ln -s "$R1" "$T/runlink"; out=$($DA local report "$T/runlink" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "not a run directory" <<<"$out"; } && ok "a link to a run directory is refused" || no "run link: rc=$rc $out"
cp -r "$R2" "$T/qargi.copy12"; rm -f "$T/qargi.copy12/out/report.md"; out=$($DA local report "$T/qargi.copy12" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "registry" <<<"$out" && [ ! -e "$T/qargi.copy12/out/report.md" ]; } && ok "a directory the lead's registry does not name is refused" || no "unregistered: rc=$rc $out"
$DA local report < "$MSG" >/dev/null 2>&1; [ $? = 2 ] && ok "no RUN is a usage error" || no "usage"
$DA local report "$R1" --nope < "$MSG" >/dev/null 2>&1; [ $? = 2 ] && ok "an unknown option is a usage error" || no "unknown option"

# --- the member: its own run only
R6=$(prep rep6) || exit 1
R7=$(prep rep7) || exit 1
out=$(QARGI_MEMBER_RUN=$R6 $DA local report "$R6" < "$MSG" 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s "$MSG" "$R6/out/report.md"; } && ok "with the member mark set it writes the report of the member's own run" || no "member own: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=$R6 $DA local report "$R7" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "own run" <<<"$out" && [ ! -e "$R7/out/report.md" ]; } && ok "and refuses the run of another member" || no "member other: rc=$rc $out"

# --- the guard: a read-only member may run it, the lead's report verb stays the lead's
guard() {
  jq -n --arg c "$1" --arg d "$R7/clone" '{tool_name:"Bash", tool_input:{command:$c}, cwd:$d, agent_id:"a1"}' |
    "$DA" __guard --project app --roles review --class read-only
}
# Send the envelope as hook input only. The guard judges its body in R7's clone.
boxed() {
  guard "$DA __box $R7 <<'QARGI_BOX'
$1
QARGI_BOX"
}
for c in "qargi local report $R7 < $R7/out/draft.md" "qargi local report $R7 --from draft.md" "qargi local report $R7 --findings --force" "$DA local report $R7 --from draft.md"; do
  out=$(guard "$c" 2>&1); rc=$?
  [[ $rc = 2 && $out = "[member-box-envelope] "* ]] && ok "the guard requires the envelope for: $c" || no "bare: $c rc=$rc $out"
  out=$(boxed "$c" 2>&1); rc=$?
  [[ $rc = 0 && -z $out ]] && ok "the guard lets a read-only member run inside the box: $c" || no "boxed: $c rc=$rc $out"
done
out=$(boxed "qargi review save $R7 < $R7/out/draft.md" 2>&1); rc=$?
[[ $rc = 2 && $out = "[member-lead-verb] "* && $out = *"qargi review save is the lead's"* ]] \
  && ok "the guard still refuses the lead's review save inside the box" || no "boxed review save: rc=$rc $out"
exit $fail

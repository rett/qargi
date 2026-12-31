#!/usr/bin/env bash
# Area counts prompt cohesion review. Structural defects fail in `qargi review check`.
# Run: tests/test_review.sh [PART]
set -u
# PART picks what runs: the suite runs the four parts as four steps beside each other (tests/suite.txt; tests/test_ci.py checks that it
# names each once). apply: the structural checks of review check, then review apply (a death in the middle, clean of what it left, --from-saved);
# author: the author of the applied commits, review save and a CR at the end of a line; scrub: the declared take-in scrub and the trailer
# policy, at check and at apply; project: the project of a run verb, the runs of a repository URL and review widen. Every part runs the setup and
# the fixture lines outside the `if part` blocks and prepares its own runs; without PART, all of them in the order of the file.
PARTS="apply author scrub project"
PART=${1:-all}
[[ $PART =~ ^[a-z0-9-]+$ && " all $PARTS " == *" $PART "* ]] || { echo "usage: tests/test_review.sh [all|${PARTS// /|}]" >&2; exit 2; }
part() { [[ " $PARTS " == *" $1 "* ]] || { echo "unknown part $1 (PARTS: $PARTS)" >&2; exit 2; }; [ "$PART" = all ] || [ "$PART" = "$1" ]; }   # a name not in PARTS stops the test
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# Lead-state fixtures use private modes and their own configured Git identities.
umask 077
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_DATE
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
git init -q -b main "$T/r"; cd "$T/r" || exit 1
git config user.name t; git config user.email t@example.net
mkdir -p internal docs man; echo a > internal/a.go; echo a > docs/a.md; echo a > man/a.1; git add -A; git commit -q -m base; BASE=$(git rev-parse HEAD)
mk() { GIT_AUTHOR_DATE="$3" GIT_COMMITTER_DATE="$3" git commit -q -m "$1" -m "$2"; }
echo b >> internal/a.go; git add -A; mk "names: accept periods" "The pattern now allows single periods between runs, because users such as alice.smith exist." "2026-10-27T10:00:00"
echo b >> docs/a.md; echo b >> man/a.1; git add -A; mk "docs: describe the period rule" "The manual and docs page say what a name may hold." "2026-10-27T10:20:00"
echo c >> internal/a.go; git add -A; mk "rollback: refuse dotted names" "Older releases cannot read them, so the rollback refuses and lists the users." "2026-10-27T10:50:00"
run() { rm -rf "${T:?}/$1"; mkdir -p "$T/$1/patches"; git format-patch -q -o "$T/$1/patches" "$BASE..HEAD"; }
manifest() { # dir with n commits
  git log --reverse --format='%H%x09%s' "$BASE..HEAD" | jq -R -s -c --argjson g "${2:-true}" '
    [split("\n")[] | select(length>0) | split("\t") | {sha:.[0], subject:.[1]}] as $c
    | {status:"DONE", done:{command:"true", exit_code:0}, commits:$c, gates:[{name:"secret-scan", command:"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result:"pass", exit_code:0, verdict_line:"secret-scan pass 1 commits, 0 allowed"}], commit_advice:($c|map(. + {why_separate:"x", depends_on:[], builds_alone:true})),
       patch_groups:(if $g then [{name:"dots", why:"one change", commits:($c|map(.sha))}] else [] end)}' > "$1/manifest.json"; }
run good; manifest "$T/good"; echo "# series" > "$T/good/series.md"   # the parts scrub and project read it too

if part apply; then
out=$($DA review check "$T/good" 2>&1); rc=$?
[ $rc = 0 ] && ok "a series of change-specific patches with messages passes" || { no "good series: $out"; }
echo "$out" | grep -q "within" && no "a spread-out series was flagged as a batch" || ok "commits made over time are not flagged as a batch"

# The very same mail cannot turn a registered review into a write run.
mkdir -p "$T/product-state" "$T/product"
cp -r "$T/good" "$T/product/out"
echo write > "$T/product/class"
jq -nc --arg run "$T/product" '{run:$run,class:"read-only"}' > "$T/product-state/local-runs.jsonl"
out=$(QARGI_STATE=$T/product-state $DA review check "$T/product/out" --lead 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q '^FAIL .*read-only run.*patches' <<<"$out"; } \
  && ok "a valid series cannot replace a registered review" || no "read-only series: rc=$rc $out"
echo read-only > "$T/product/class"
echo review > "$T/product/ability"
jq -nc --arg run "$T/product" '{run:$run,class:"write"}' > "$T/product-state/local-runs.jsonl"
out=$(QARGI_STATE=$T/product-state $DA review check "$T/product/out" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^0 fail,' <<<"$out"; } \
  && ok "a registered writer takes precedence over both mutable mirrors" || no "writer series: rc=$rc $out"

# SCOPE is a hard limit: the manifest's scope[], or the SCOPE of the run's task block (RUN/task.md) when it records one
cp -r "$T/good" "$T/scok"; jq '.scope = ["internal/", "docs", "man/*.1"]' "$T/scok/manifest.json" > "$T/scok/m.json" && mv "$T/scok/m.json" "$T/scok/manifest.json"
out=$($DA review check "$T/scok" 2>&1); [ $? = 0 ] && ok "a series inside the manifest's scope[] (a directory, a directory without a slash, a glob) passes" || no "scope ok: $out"
cp -r "$T/good" "$T/scbad"; jq '.scope = ["internal/"]' "$T/scbad/manifest.json" > "$T/scbad/m.json" && mv "$T/scbad/m.json" "$T/scbad/manifest.json"
out=$($DA review check "$T/scbad" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "FAIL 2 path(s) outside SCOPE (internal/): docs/a.md, man/a.1" && ok "a series that touches paths outside the manifest's scope[] is refused, the paths named" || no "scope bad: $out"
cp -r "$T/good" "$T/sctp"; jq '.scope = ["internal/", "docs/", "man/"] | .touched_paths = [{path: "README.md", reason: "x"}]' "$T/sctp/manifest.json" > "$T/sctp/m.json" && mv "$T/sctp/m.json" "$T/sctp/manifest.json"
out=$($DA review check "$T/sctp" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "outside SCOPE.*README.md" && ok "a touched_paths entry outside the scope is refused too" || no "scope touched_paths: $out"
mkdir -p "$T/sctask"; cp -r "$T/good" "$T/sctask/out"; printf 'TASK: x\nSCOPE: internal/, docs/\nDONE: true\n' > "$T/sctask/task.md"
out=$($DA review check "$T/sctask/out" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "outside SCOPE (internal/, docs/): man/a.1" && ok "the SCOPE of the run's task block is the limit, the manifest has none" || no "scope task block: $out"
jq '.scope = ["internal/", "docs/", "man/"]' "$T/sctask/out/manifest.json" > "$T/sctask/m.json" && mv "$T/sctask/m.json" "$T/sctask/out/manifest.json"
$DA review check "$T/sctask/out" 2>&1 | grep -q "outside SCOPE" && ok "a member's wider scope[] does not widen the task block's SCOPE" || no "scope task block wins"
printf 'TASK: x\nSCOPE: none\n\nDONE: true\n' > "$T/sctask/task.md"
out=$($DA review check "$T/sctask/out" 2>&1); [ $? = 0 ] && ok "a task block with SCOPE: none leaves the manifest's scope[] as the limit" || no "scope none: $out"
$DA review check "$T/good" 2>&1 | grep -q "outside SCOPE" && no "a series with no scope was checked against one" || ok "without a recorded scope nothing is checked against one"

# DONE: the line that ends the run's task block is the check the lead set; a DONE line in the task text is not it
mkdir -p "$T/done"; cp -r "$T/good" "$T/done/out"
printf 'BASE: main\nSCOPE: none\n\nTASK:\nx\nDONE: true\n\nDONE: bash tests/check.sh\n' > "$T/done/task.md"
setdone() { jq --arg c "$2" --arg s "${3:-}" '.done.command = $c | if $s == "BLOCKED" then .status = $s | .commits = [] else . end' \
  "$1/manifest.json" > "$1/m.json" && mv "$1/m.json" "$1/manifest.json"; }
setdone "$T/done/out" 'bash tests/check.sh'
out=$($DA review check "$T/done/out" 2>&1); rc=$?
[ "$rc" = 0 ] && ! grep -qE 'done.command|the DONE of the task block|does not end with its' <<<"$out" && ok "a manifest that quotes the DONE that ends the task block passes" || no "DONE match: rc=$rc $out"
setdone "$T/done/out" 'true'
out=$($DA review check "$T/done/out" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '^FAIL the manifest.s done.command (`true`) is not the DONE of the task block (`bash tests/check.sh`)' <<<"$out" \
  && ok "a manifest whose done.command is another command than the block's DONE fails, both named (a DONE line in the task text is not the lead's)" || no "DONE mismatch: rc=$rc $out"
# a block that does not end with its DONE line (the layout before the contract split, or one written by hand) is refused: the DONE comparison is never skipped
printf 'ROLE: build (class write)\n\nABILITY:\nx\n\nTASK:\nx\n\nDONE: bash tests/check.sh\n\nBASE: main\nBASE_SHA: %s\nSCOPE: none\n\nCARD:\nx\n' "$BASE" > "$T/done/task.md"
for c in 'bash tests/check.sh' true; do
  setdone "$T/done/out" "$c"
  out=$($DA review check "$T/done/out" 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q '^FAIL .*task block .* does not end with its .DONE: . line.*older or hand-written layout.*re-prepare the run' <<<"$out" \
    && ok "a task block of the older layout is refused with the cause, done.command '$c'" || no "older layout, '$c': rc=$rc $out"
done
rm -rf "$T/done/out/patches"; setdone "$T/done/out" 'bash tests/check.sh' BLOCKED
out=$($DA review check "$T/done/out" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '^FAIL .*does not end with its .DONE: . line' <<<"$out" && ok "a BLOCKED run with no commits is refused for a task block of the older layout too" || no "older layout, blocked: rc=$rc $out"

# A wide single patch prompts substantive cohesion inspection.
git reset -q --soft "$BASE"; mk "all the work" "everything" "2026-10-27T11:00:00"
run wide; manifest "$T/wide"; echo "# s" > "$T/wide/series.md"
area_warning() { grep -q '^WARN .*areas.*This advisory area-count warning requires substantive cohesion review\.' <<<"$1" && grep -q 'Source acceptance requires independent review of concrete changes and dependencies, including supporting tests, docs and changelog\.' <<<"$1"; }
out=$($DA review check "$T/wide" 2>&1); rc=$?
[ "$rc" = 0 ] && area_warning "$out" && grep -qx '0 fail, 1 warn' <<<"$out" && ok "a wide single patch warns to inspect cohesion without granting source acceptance" || no "wide patch: rc=$rc $out"

# Keep the old generic bad-out fixture independently invalid for its later run-directory assertion.
cp -r "$T/wide" "$T/mono"; jq '.scope = ["internal/"]' "$T/mono/manifest.json" > "$T/mono/m.json" && mv "$T/mono/m.json" "$T/mono/manifest.json"
out=$($DA review check "$T/mono" 2>&1); rc=$?
[ "$rc" = 1 ] && area_warning "$out" && grep -q '^FAIL .*outside SCOPE' <<<"$out" && ok "an area warning does not excuse an out-of-scope patch" || no "wide scope defect: rc=$rc $out"

# The dominant-patch heuristic in a multi-commit series is advisory too.
git reset -q --hard "$BASE"
for path in internal/a.go docs/a.md man/a.1; do printf 'period rule\nperiod example\n' >> "$path"; done
git add -A; mk "names: accept and describe periods" "Implement the period rule and its documentation." "2026-10-27T11:00:00"
echo d >> internal/a.go; git add -A; mk "rollback: explain compatibility" "Record the independent compatibility decision." "2026-10-27T11:20:00"
run dominant; manifest "$T/dominant"; echo "# s" > "$T/dominant/series.md"
out=$($DA review check "$T/dominant" 2>&1); rc=$?
[ "$rc" = 0 ] && area_warning "$out" && grep -q '^WARN .*holds .*% of the changed lines' <<<"$out" && grep -qx '0 fail, 1 warn' <<<"$out" && ok "a dominant wide patch in a series requires the same cohesion inspection" || no "dominant patch: rc=$rc $out"

# A logical change may include supporting code/tests/changelog or README/docs/changelog in one commit.
for kind in code docs; do
  git reset -q --hard "$BASE"
  if [ "$kind" = code ]; then
    mkdir -p tests; echo 'period regression' > tests/names.txt; echo 'period rule' >> internal/a.go
  else
    echo 'period rule' > README.md; echo 'period example' >> docs/a.md
  fi
  echo 'Describe the period rule.' > CHANGELOG.md; git add -A
  mk "names: document the period rule ($kind)" "Implement the period rule with its supporting checks and changelog." "2026-10-27T11:40:00"
  run "coherent-$kind"; manifest "$T/coherent-$kind"; echo "# one logical change" > "$T/coherent-$kind/series.md"
  out=$($DA review check "$T/coherent-$kind" 2>&1); rc=$?
  [ "$rc" = 0 ] && area_warning "$out" && grep -qx '0 fail, 1 warn' <<<"$out" && ok "a coherent $kind change with its supporting files passes structural checks with an advisory warning" || no "coherent $kind: rc=$rc $out"
done

# Hard structural defects still fail when the area warning is present.
for defect in cardinality body numbering manifest; do
  cp -r "$T/coherent-code" "$T/wide-$defect"
  case "$defect" in
    cardinality) jq '.commits = []' "$T/wide-$defect/manifest.json" > "$T/wide-$defect/m.json" && mv "$T/wide-$defect/m.json" "$T/wide-$defect/manifest.json"; why='one patch per commit';;
    body) sed -i '/^Implement the period rule with its supporting checks and changelog\.$/d' "$T/wide-$defect/patches/"*.patch; why='no body';;
    numbering) mv "$T/wide-$defect/patches/"*.patch "$T/wide-$defect/patches/0002-wrong.patch"; why='not numbered';;
    manifest) printf '{invalid\n' > "$T/wide-$defect/manifest.json"; why='manifest.json missing or unreadable';;
  esac
  out=$($DA review check "$T/wide-$defect" 2>&1); rc=$?
  [ "$rc" = 1 ] && area_warning "$out" && grep -q "^FAIL .*$why" <<<"$out" && ok "an area warning retains the $defect hard failure" || no "wide $defect: rc=$rc $out"
done
mkdir -p "$T/wide-done"; cp -r "$T/coherent-code" "$T/wide-done/out"
printf 'BASE: main\n\nTASK: x\n\nDONE: bash tests/check.sh\n' > "$T/wide-done/task.md"
jq '.done.command = "true"' "$T/wide-done/out/manifest.json" > "$T/wide-done/m.json" && mv "$T/wide-done/m.json" "$T/wide-done/out/manifest.json"
out=$($DA review check "$T/wide-done/out" 2>&1); rc=$?
[ "$rc" = 1 ] && area_warning "$out" && grep -q "^FAIL .*not the DONE of the task block" <<<"$out" && ok "an area warning does not excuse a different DONE command" || no "wide DONE: rc=$rc $out"
out=$($DA review check "$T/wide" --force 2>&1); rc=$?
[ "$rc" = 2 ] && grep -q 'unknown option --force' <<<"$out" && ok "a wide patch has no force override" || no "wide force: rc=$rc $out"

# a commit without a message body
git reset -q --hard "$BASE"; echo d >> internal/a.go; git add -A; git commit -q -m "bare subject only"
run nobody; manifest "$T/nobody"; echo "# s" > "$T/nobody/series.md"
out=$($DA review check "$T/nobody" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "no body" && ok "a commit without a message body is refused" || no "nobody: $out"

# manifest disagrees with the patches
cp -r "$T/good" "$T/mismatch"; jq '.commits |= .[:2]' "$T/mismatch/manifest.json" > "$T/mismatch/m.json" && mv "$T/mismatch/m.json" "$T/mismatch/manifest.json"
out=$($DA review check "$T/mismatch" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "one patch per commit" && ok "a manifest that does not match the patches is refused" || no "mismatch: $out"

# commits made together at the end are noted
git reset -q --hard "$BASE"
for k in 1 2 3; do echo "$k" >> "internal/f$k.go"; git add -A; mk "step $k" "Why step $k happened." "2026-10-27T12:00:0$k"; done
run batch; manifest "$T/batch"; echo "# s" > "$T/batch/series.md"
out=$($DA review check "$T/batch" 2>&1); rc=$?; [ $rc = 0 ] && echo "$out" | grep -q "WARN all 3 commits.*one batch" && echo "$out" | grep -q "0 fail, 1 warn" && ok "commits made within seconds of each other are a warning, not a note, and do not fail the series" || no "batch warning: rc=$rc $out"
# the warning cannot be cleared without rewriting history, which the contract forbids: the contract asks for no failure and an explained warning, not for 0 warn
CT=${DA%/bin/qargi}/contract/write.md; ! grep -q '0 warn' "$CT" && grep -q 'reports no failure' "$CT" && grep -q 'explain a warn in the report' "$CT" && ok "the contract asks for no failure and an explained warning, not for 0 warn" || no "the contract still asks for 0 warn"

# missing commit advice / groups are warnings
cp -r "$T/good" "$T/nogroups"; jq 'del(.patch_groups) | del(.commit_advice)' "$T/nogroups/manifest.json" > "$T/nogroups/m.json" && mv "$T/nogroups/m.json" "$T/nogroups/manifest.json"
out=$($DA review check "$T/nogroups" 2>&1); [ $? = 0 ] && echo "$out" | grep -q "patch_groups" && ok "missing patch groups and commit advice are warned about" || no "nogroups: $out"
# the patches are OUT/patches/*.patch, the one place apply reads: loose patches in OUT are not a series; an unknown option is an error, not ignored
mkdir -p "$T/flat"; cp "$T/good/patches/"*.patch "$T/flat/"; cp "$T/good/manifest.json" "$T/flat/"
out=$($DA review check "$T/flat" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "no patches found" && ok "patches loose in OUT (not in OUT/patches) are not accepted" || no "flat patches: $out"
# an OUT with no report yet (a read-only member's DONE runs before its final message): still a failure, and the failure says it is not a failed review and what to run
mkdir -p "$T/noreport/out"
out=$($DA review check "$T/noreport/out" 2>&1); rc=$?
{ [ $rc = 1 ] && echo "$out" | grep -q "^FAIL no patches found" && echo "$out" | grep -q "not a failed review" && echo "$out" | grep -qF "qargi local report $T/noreport --from NAME" && echo "$out" | grep -q "final message"; } && ok "no report yet: review check still fails, says it is not a failed review and names the one command" || no "no report: rc=$rc $out"
out=$($DA review check "$T/good" --alow-empty 2>&1); rc=$?; [ $rc = 2 ] && echo "$out" | grep -q "unknown option --alow-empty" && ok "a misspelled option is an error" || no "unknown option: rc=$rc $out"
out=$($DA review check "$T/good" "$T/flat" 2>&1); rc=$?; [ $rc = 2 ] && ok "two directories are an error" || no "two args: rc=$rc $out"
# RUN_DIR instead of OUT: a directory with an out directory is read through its out
mkdir -p "$T/rundir"; cp -r "$T/good" "$T/rundir/out"
out=$($DA review check "$T/rundir" 2>&1); rc=$?; [ $rc = 0 ] && echo "$out" | grep -q "NOTE checked $T/rundir/out" && echo "$out" | grep -q "0 fail" && ok "a run directory is checked as its out directory, with a note" || no "run dir: rc=$rc $out"
cp -r "$T/mono/patches" "$T/rundir/out/patches.bad"; rm -rf "$T/rundir/out/patches"; mv "$T/rundir/out/patches.bad" "$T/rundir/out/patches"; cp "$T/mono/manifest.json" "$T/rundir/out/manifest.json"
out=$($DA review check "$T/rundir" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'outside SCOPE' <<<"$out" && ok "a run directory's out directory with a scope failure is refused" || no "run dir with a bad out: rc=$rc $out"
mkdir -p "$T/outwins/out"; cp -r "$T/good/." "$T/outwins/"
out=$($DA review check "$T/outwins" 2>&1); rc=$?; [ $rc = 0 ] && ! echo "$out" | grep -q "NOTE checked" && ok "a directory that holds patches itself is checked as it is, even with a subdirectory named out" || no "out wins: rc=$rc $out"
# a review run returns a report instead of patches
mkdir -p "$T/rep"; out=$($DA review check "$T/rep" 2>&1); [ $? = 1 ] && ok "a run with neither patches nor a report is refused" || no "empty run: $out"
GOOD_REP='# Findings\n\nnone\n\n# Checked\n\nbuild, exit 0\n\nverdict: accept\n'
printf '{"status":"DONE","commits":[],"artifacts":[{"path":"report.md","kind":"report"}]}\n' > "$T/rep/manifest.json"
printf "$GOOD_REP" > "$T/rep/report.md"
# hermetic: allow absent (WARN is a word review check prints only for a warning; its output of a passing report names no random path in a way that holds it)
out=$($DA review check "$T/rep" 2>&1); [ $? = 0 ] && echo "$out" | grep -q "OK report-only" && ! echo "$out" | grep -q "WARN" && ok "a report with Findings, Checked, a last verdict line and a manifest passes as a review run" || no "report run: $out"
printf '# Review\n\nlooks fine\n' > "$T/rep/report.md"
$DA review check "$T/rep" >/dev/null 2>&1; [ $? = 1 ] && ok "a report without a Findings section is refused" || no "report without findings"
printf '# Findings\n\nnone\n\n# Checked\n\nbuild\n' > "$T/rep/report.md"
out=$($DA review check "$T/rep" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "last line must be .verdict: accept. or .verdict: revise." && ok "a report that does not end with the verdict line is refused" || no "no verdict: $out"
printf '# Findings\n\nnone\n\nverdict: accept\n\n# Checked\n\nbuild\n' > "$T/rep/report.md"
$DA review check "$T/rep" 2>&1 | grep -q "FAIL.*last line" && ok "a verdict line that is not the last line is refused" || no "verdict not last"
printf '# Findings\n\nnone\n\n# Checked\n\nbuild\n\nverdict: ready\n' > "$T/rep/report.md"
$DA review check "$T/rep" 2>&1 | grep -q "FAIL.*last line" && ok "a verdict other than accept or revise is refused" || no "verdict ready"
printf '# Findings\n\nnone\n\nverdict: accept\n' > "$T/rep/report.md"
out=$($DA review check "$T/rep" 2>&1); [ $? = 0 ] && echo "$out" | grep -q "WARN.*Checked" && ok "a report without a Checked section passes with a warning" || no "no Checked: $out"
# a revise verdict is exit 1 (a reviewer asking for changes is not a pass) unless the lead reads it on purpose with --lead
printf '# Findings\n\nnone\n\nverdict: revise\n' > "$T/rep/report.md"
out=$($DA review check "$T/rep" 2>&1); rc=$?
{ [ $rc = 1 ] && echo "$out" | grep -q "verdict: revise" && echo "$out" | grep -q "exit 1"; } && ok "a report with verdict: revise is exit 1 and the message names the verdict" || no "revise: rc=$rc $out"
out=$($DA review check "$T/rep" --lead 2>&1); rc=$?
{ [ $rc = 0 ] && echo "$out" | grep -q "^OK report-only" && echo "$out" | grep -qx "verdict: revise"; } && ok "review check --lead keeps exit 0 for a revise verdict and prints the verdict line" || no "revise --lead: rc=$rc $out"
printf '# Findings\n\nnone\n\nverdict: accept\n' > "$T/rep/report.md"
out=$($DA review check "$T/rep" --lead 2>&1); rc=$?
{ [ $rc = 0 ] && ! echo "$out" | grep -qx "verdict: revise"; } && ok "--lead with an accept verdict changes nothing" || no "accept --lead: rc=$rc $out"
printf "$GOOD_REP" > "$T/rep/report.md"; mv "$T/rep/manifest.json" "$T/rep/m.json"
out=$($DA review check "$T/rep" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "manifest.json missing" && ok "a report-only run without manifest.json is refused" || no "no manifest: $out"
mv "$T/rep/m.json" "$T/rep/manifest.json"
# in a team run every file in OUT starts with the member's prefix: review--report.md is the report, review--manifest.json its manifest
rm -f "$T/rep/report.md"; printf "$GOOD_REP" > "$T/rep/review--report.md"
out=$($DA review check "$T/rep" 2>&1); [ $? = 1 ] && echo "$out" | grep -q "review--manifest.json missing" && ok "a prefixed report needs the member's prefixed manifest" || no "prefixed report, plain manifest: $out"
mv "$T/rep/manifest.json" "$T/rep/review--manifest.json"
out=$($DA review check "$T/rep" 2>&1); [ $? = 0 ] && echo "$out" | grep -q "report-only.*review--report.md" && ok "a report with an OUT_PREFIX (review--report.md) passes as a review run" || no "prefixed report: $out"
printf '# Review\n\nlooks fine\n' > "$T/rep/review--report.md"
$DA review check "$T/rep" >/dev/null 2>&1; [ $? = 1 ] && ok "a prefixed report without a Findings section is refused" || no "prefixed report without findings"
rm -f "$T/rep/review--report.md" "$T/rep/review--manifest.json"
# a report-only run reads the DONE of its task block like a run with patches: a block of the older layout is refused, a current one with the
# lead's generated manifest (an empty done.command, which claims no check) passes
mkdir -p "$T/repdone/out"; printf "$GOOD_REP" > "$T/repdone/out/report.md"
printf '{"status":"DONE","done":{"command":"","exit_code":null,"output_tail":""},"commits":[],"artifacts":[{"path":"report.md","kind":"report"}]}\n' > "$T/repdone/out/manifest.json"
printf 'ROLE: review (class read-only)\n\nABILITY:\nx\n\nTASK:\nx\n\nDONE: qargi review check ../out --lead\n\nBASE: main\nBASE_SHA: %s\nSCOPE: none\n\nCARD:\nx\n' "$BASE" > "$T/repdone/task.md"
out=$($DA review check "$T/repdone/out" --lead 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '^FAIL .*task block .* does not end with its .DONE: . line.*older or hand-written layout.*re-prepare the run' <<<"$out" && ! grep -q '^OK report-only' <<<"$out" \
  && ok "a report-only run on a task block of the older layout is refused with the cause" || no "report-only, older layout: rc=$rc $out"
printf 'ROLE: review (class read-only)\n\nABILITY:\nx\n\nBASE: main\nBASE_SHA: %s\nSCOPE: none\n\nCARD:\nx\n\nTASK:\nx\n\nDONE: qargi review check ../out --lead\n' "$BASE" > "$T/repdone/task.md"
out=$($DA review check "$T/repdone/out" --lead 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q '^OK report-only' <<<"$out" && ! grep -qE '^(FAIL|WARN)' <<<"$out" \
  && ok "a report-only run on a current task block passes with the lead's manifest and its empty done.command" || no "report-only, current layout: rc=$rc $out"
fi

# --- the lead's state, the project app and the runs of it that every part below prepares (each part prepares its own runs)
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/shm" "$T/scr"
A=$T/app; git init -q -b master "$A"; git -C "$A" config user.name lead; git -C "$A" config user.email lead@example.net
mkdir -p "$A/internal" "$A/docs" "$A/man"; echo a > "$A/internal/a.go"; echo a > "$A/docs/a.md"; echo a > "$A/man/a.1"
git -C "$A" add -A; git -C "$A" commit -q -m base; git -C "$A" branch develop; git -C "$A" checkout -q -b parked
jq -n --arg p "$A" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
NR_ARGS=()   # more arguments for the prepare of newrun
NR_SRC=(--repo "$A")   # the repository of the prepare of newrun (a run of a URL: --repo-url URL)
newrun() { # slug -> RUN (prepared, with a two-commit series collected into OUT)
  local out r c b
  done_arg ${NR_ARGS[@]+"${NR_ARGS[@]}"}
  out=$($DA local prepare ${DONE_ARG[@]+"${DONE_ARG[@]}"} "${NR_SRC[@]}" --base develop --slug "$1" --scratch "$T/scr" ${NR_ARGS[@]+"${NR_ARGS[@]}"}) || return 1
  r=$(echo "$out" | sed -n 's/^RUN=//p'); c=$r/clone; b=$(git -C "$c" rev-parse HEAD)
  ( cd "$c" || exit 1; export GIT_AUTHOR_NAME=agent GIT_AUTHOR_EMAIL=agent@example.invalid GIT_COMMITTER_NAME=agent GIT_COMMITTER_EMAIL=agent@example.invalid
    echo b >> internal/a.go; git add -A; mk "names: accept periods" "The pattern now allows single periods between runs." "2026-10-27T10:00:00"
    echo b >> docs/a.md; echo b >> man/a.1; git add -A; mk "docs: describe the period rule" "The manual and docs say what a name may hold." "2026-10-27T10:20:00"
    BASE=$b; mkdir -p "$r/out/patches"; git format-patch -q -o "$r/out/patches" "$b..HEAD"; manifest "$r/out"; echo "# series" > "$r/out/series.md" )
  echo "$r"
}
# Convert a freshly prepared synthetic run before its first verify.
unlife() {
  local id=${1##*/}
  [[ $id == qargi.?????? ]] && mv "$T/s/attempts/$id" "$T/unused-$id" &&
    jq -c --arg r "$(readlink -f "$1")" 'if .run == $r then del(.lifecycle) else . end' "$T/s/local-runs.jsonl" > "$T/reg.new" &&
    chmod 600 "$T/reg.new" && mv "$T/reg.new" "$T/s/local-runs.jsonl"
}
heads() { git -C "$A" for-each-ref --format='%(refname) %(objectname)'; }
AF=$T/c/projects/app.json; AF0=$T/af0.json; cp "$AF" "$AF0"   # the stored answers of app, and the original to go back to
setans() { jq "$1" "$AF0" > "$AF.new" && mv "$AF.new" "$AF"; }   # the stored answers: the original with one change
rorun() { $DA local prepare --repo "$A" --base develop --slug "$1" --scratch "$T/scr" --role review | sed -n 's/^RUN=//p'; }   # a read-only run (review)
MSG=$T/message.md; printf '# Findings\n\nnone: if n > 0 the line is fine\n\ngit push is only text here\n\nverdict: accept\n' > "$MSG"   # the final message of a read-only run
dev=$(git -C "$A" rev-parse develop); h0=$(heads)
# A read that fails part way: the stub of TOOL (git, find, jq, readlink), first on PATH, runs the real one and, when its arguments hold FAIL_<TOOL>, passes on only the first
# record of what it printed (sorted, NUL-separated, for find) and exits 3, as a read cut off by an I/O error would. A verb must refuse, never take the part for the whole.
mkdir -p "$T/failshim"
for tool in git find jq readlink; do
  { printf '#!/usr/bin/env bash\nreal=%q\ntool=%q\nwant=${FAIL_%s:-}\n' "$(command -v "$tool")" "$tool" "${tool^^}"
    cat <<'S'
if [ -n "$want" ] && [[ " $* " == *"$want"* ]]; then
  # with FAIL_COUNT (a file) each matching call is counted there, and only the FAIL_NTH-th one (default the first) fails
  if [ -n "${FAIL_COUNT:-}" ]; then echo call >> "$FAIL_COUNT"; [ "$(wc -l < "$FAIL_COUNT")" = "${FAIL_NTH:-1}" ] || exec "$real" "$@"; fi
  if [ "$tool" = find ]; then "$real" "$@" 2>/dev/null | sort -z | head -z -n 1; else "$real" "$@" 2>/dev/null | head -n 1; fi
  exit 3
fi
exec "$real" "$@"
S
  } > "$T/failshim/$tool"
  chmod +x "$T/failshim/$tool"
done

if part apply; then
R1=$(newrun names)
out=$($DA review apply "$R1" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$A" rev-parse agent/names~2)" = "$dev" ] && [ "$(git -C "$A" rev-list --count "$dev..agent/names")" = 2 ] && ok "apply creates agent/<slug> at the run's base with every patch" || no "apply: rc=$rc $out"
echo "$out" | grep -q "names: accept periods" && echo "$out" | grep -q "feature merge NAME agent/names" && echo "$out" | grep -q "local clean" && ok "apply prints the commits and the next commands" || no "apply output: $out"
[ "$(git -C "$A" log -1 --format=%cn agent/names)" = lead ] && ok "the commits carry the repository's committer" || no "committer"
[ "$(heads | grep -v '^refs/heads/agent/names ')" = "$h0" ] && [ "$(git -C "$A" branch --show-current)" = parked ] && [ -z "$(git -C "$A" status --porcelain)" ] && [ "$(git -C "$A" worktree list | wc -l)" = 1 ] \
  && ok "no other ref, the checkout or a worktree was changed" || no "side effects"
read -r ab at _ < "$R1/applied"; [ "$ab" = agent/names ] && [ "$at" = "$(git -C "$A" rev-parse agent/names)" ] && $DA local verify "$R1" >/dev/null 2>&1 && ok "the application is recorded in the run and local verify still accepts it" || no "applied record"
$DA review apply "$R1" >/dev/null 2>&1 && no "a run was applied twice" || ok "a run that was applied is refused"

# the record that a run was applied is in the lead's state, not only in the run directory (a member's to write): a deleted `applied` file does not make the run appliable again
[ "$(jq -r '.status' "$T/s/apply/${R1##*/}.json" 2>/dev/null)" = "done" ] && ok "the apply record is in the state directory and says done" || no "apply record: $(cat "$T/s/apply/${R1##*/}.json" 2>&1)"
cp "$R1/applied" "$T/applied.keep"; rm -f "$R1/applied"
out=$($DA review apply "$R1" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "applied already" <<<"$out" && ok "a run whose applied file a member removed is still refused as applied" || no "removed applied file: rc=$rc $out"
cp "$T/applied.keep" "$R1/applied"
# one inventory of the patches: a *.patch in OUT/patches whose name starts with a dot (which a glob passes over and apply takes) or that is no regular file (which
# the check read through and apply passes over) fails the check, so check and apply read one series
cp -r "$T/good" "$T/hidden"; cp "$T/hidden/patches/"0001-*.patch "$T/hidden/patches/.0001-copy.patch"
out=$($DA review check "$T/hidden" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^FAIL \.0001-copy\.patch: a hidden patch file (its name starts with a dot) in OUT/patches' <<<"$out"; } \
  && ok "the check refuses a hidden *.patch in OUT/patches, which apply would take" || no "hidden patch: rc=$rc $out"
mkdir -p "$T/hidonly/patches"; cp "$T/good/manifest.json" "$T/hidonly/"; cp "$T/good/patches/"0001-*.patch "$T/hidonly/patches/.0001-only.patch"
out=$($DA review check "$T/hidonly" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^FAIL \.0001-only\.patch: a hidden patch file' <<<"$out"; } && ok "and says so when the hidden one is the only patch" || no "hidden only: rc=$rc $out"
cp -r "$T/good" "$T/linkpatch"; p3=$(ls "$T/linkpatch/patches/"0003-*.patch); mv "$p3" "$T/linkpatch/0003.keep"; ln -s "$T/linkpatch/0003.keep" "$p3"
out=$($DA review check "$T/linkpatch" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^FAIL ${p3##*/} in OUT/patches is not a regular file" <<<"$out"; } && ok "the check refuses a *.patch that is a link, which apply passes over" || no "linked patch: rc=$rc $out"
# OUT/patches itself is read without following a link (find, which the scrub and apply use, lists no patch below a starting point that is a link), and a
# patches that is no directory is a finding, never a run with no patches
mkdir -p "$T/linkdir"; cp "$T/good/manifest.json" "$T/good/series.md" "$T/linkdir/"; ln -s "$T/good/patches" "$T/linkdir/patches"
out=$($DA review check "$T/linkdir" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^FAIL .*/patches is a link' <<<"$out"; } && ok "the check refuses an OUT/patches that is a link" || no "linked patches directory: rc=$rc $out"
mkdir -p "$T/filedir"; cp "$T/good/manifest.json" "$T/good/series.md" "$T/filedir/"; echo x > "$T/filedir/patches"
out=$($DA review check "$T/filedir" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^FAIL .*/patches is not a directory' <<<"$out"; } && ok "and one that is not a directory" || no "patches file: rc=$rc $out"
R19=$(newrun hiddenpatch)
git clone -q "$A" "$T/hp" && git -C "$T/hp" checkout -q --detach "$dev" && echo x > "$T/hp/extra.txt" && git -C "$T/hp" add extra.txt \
  && git -C "$T/hp" -c user.name=agent -c user.email=agent@example.invalid commit -q -m "extra: a file the check never read" -m "Added outside the series." \
  && git -C "$T/hp" format-patch -q -1 --stdout > "$R19/out/patches/.0000-extra.patch" || no "(setup) the hidden patch of $R19"
out=$($DA review apply "$R19" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "review check refuses .*: nothing was applied" <<<"$out" && grep -q 'hidden patch file' <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/hiddenpatch >/dev/null; } \
  && ok "review apply of a run with a hidden patch is refused, and the patch the check never read is not applied" || no "apply hidden: rc=$rc $out"
git -C "$A" branch -D agent/hiddenpatch >/dev/null 2>&1
$DA local clean "$R19" --discard >/dev/null 2>&1 || rm -rf "$R19"

# a death in the middle of an apply is recoverable: a git shim kills the verb right after the Nth matching git call
mkdir -p "$T/shim"; REALGIT=$(command -v git)
printf '#!/usr/bin/env bash\n%q "$@"; rc=$?\n' "$REALGIT" > "$T/shim/git"
cat >> "$T/shim/git" <<'S'
# PAUSE_AFTER: wait inside the verb, once the real git ran, until $PAUSE_GO exists ($PAUSE_FLAG tells the test the verb is there)
if [ -n "${PAUSE_AFTER:-}" ] && [ ! -e "${PAUSE_FLAG:-/nonexistent}" ]; then
  case " $* " in *"$PAUSE_AFTER"*) : > "$PAUSE_FLAG"; while [ ! -e "$PAUSE_GO" ]; do sleep 0.1; done;; esac
fi
if [ -n "${DIE_AFTER:-}" ] && [ ! -e "${DIE_FLAG:-/nonexistent}" ]; then
  case " $* " in *"$DIE_AFTER"*) : > "$DIE_FLAG"; kill -9 "$PPID";; esac
fi
exit $rc
S
chmod +x "$T/shim/git"
# Test teardown only: these shims killed the shell after the real Git returned.
# Production has no such affirmative evidence and must preserve started applies.
clear_started_fixture() {
  local r=$1 branch=$2 wt
  for wt in "$T/s/apply-wt.${r##*/}."*; do
    [ -d "$wt" ] && [ ! -L "$wt" ] || continue
    git -C "$A" worktree remove --force "$wt"
  done
  rm -rf "$T/s/apply/${r##*/}.json" "$T/s/apply/${r##*/}.json.run"
  $DA local clean "$r" --discard >/dev/null 2>&1 || no "fixture teardown: $r"
  git -C "$A" branch -D "$branch" >/dev/null
}
out=$(env -i PATH=/usr/bin:/bin HOME="$HOME" "$T/shim/git" --version 2>&1); rc=$?
[ $rc = 0 ] && [[ $out == git\ version\ * ]] && ok "the git shim runs under a scrubbed environment" || no "scrubbed git shim: rc=$rc $out"
# (1) after the branch was made, before the patches: the branch is only the base; recovery preserves unknown child liveness
R7=$(newrun halfway)
PATH=$T/shim:$PATH DIE_AFTER="worktree add -q -b agent/halfway" DIE_FLAG=$T/die-1 $DA review apply "$R7" >/dev/null 2>&1; rc=$?
[ $rc != 0 ] && [ -e "$T/die-1" ] && git -C "$A" rev-parse -q --verify agent/halfway >/dev/null && [ ! -e "$R7/applied" ] && [ "$(jq -r .status "$T/s/apply/${R7##*/}.json")" = started ] \
  && ok "(setup) a death after the branch was made leaves the branch, no applied file and a record that says started" || no "setup 1: rc=$rc $(cat "$T/s/apply/${R7##*/}.json" 2>&1)"
git -C "$A" worktree prune
out=$($DA review apply "$R7" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "Git-child liveness is unknown" <<<"$out" && [ "$(git -C "$A" rev-parse agent/halfway)" = "$dev" ] && [ ! -f "$R7/applied" ] && [ "$(jq -r .status "$T/s/apply/${R7##*/}.json")" = started ] \
  && ok "the re-run preserves the unfinished branch and record without child termination evidence" || no "re-run 1: rc=$rc $out"
clear_started_fixture "$R7" agent/halfway
# (2) after the branch was built and the journal and audit lines were written, before the run's own files: the re-run finishes without applying again
R8=$(newrun built)
PATH=$T/shim:$PATH DIE_AFTER="log --reverse" DIE_FLAG=$T/die-2 $DA review apply "$R8" >/dev/null 2>&1; rc=$?
tip=$(git -C "$A" rev-parse agent/built)
[ $rc != 0 ] && [ -e "$T/die-2" ] && [ ! -e "$R8/applied" ] && [ "$(jq -r .status "$T/s/apply/${R8##*/}.json")" = built ] && [ "$(jq -r .tip "$T/s/apply/${R8##*/}.json")" = "$tip" ] \
  && ok "(setup) a death after the branch was built leaves a record that says built, with the tip" || no "setup 2: rc=$rc $(cat "$T/s/apply/${R8##*/}.json" 2>&1)"
out=$($DA review apply "$R8" 2>&1); rc=$?
read -r ab at _ < "$R8/applied" 2>/dev/null
[ $rc = 0 ] && grep -q "finishing it" <<<"$out" && [ "$(git -C "$A" rev-parse agent/built)" = "$tip" ] && [ "$ab" = agent/built ] && [ "$at" = "$tip" ] && [ "$(jq -r .status "$T/s/apply/${R8##*/}.json")" = "done" ] \
  && $DA local verify "$R8" >/dev/null 2>&1 && ok "the re-run finishes from the record: the branch is as it was, the run records it, local verify accepts it" || no "re-run 2: rc=$rc $out"
[ "$(jq -rs '[.[] | select(.verb == "review:apply" and (.detail | startswith("'"$R8"' ")))] | length' "$T/s/audit.log")" = 1 ] && [ "$(jq -rs '[.[] | select(.verb == "review:apply" and .ref == "refs/heads/agent/built")] | length' "$T/s/ref-journal.jsonl")" = 1 ] \
  && ok "and the audit line and the journal line are written once" || no "audit/journal counts"
# (3) the branch moved after it was built: the re-run refuses and says so
R9=$(newrun moved)
PATH=$T/shim:$PATH DIE_AFTER="log --reverse" DIE_FLAG=$T/die-3 $DA review apply "$R9" >/dev/null 2>&1
git -C "$A" update-ref refs/heads/agent/moved "$dev"
out=$($DA review apply "$R9" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "built agent/moved at" <<<"$out" && grep -q "is at" <<<"$out" && [ ! -e "$R9/applied" ] && ok "a branch that is not where the record says it was built is refused, precisely" || no "moved: rc=$rc $out"
# (3a) the record of the apply cannot be written (jq fails on that write): what the apply made is taken back, or a re-run finishes it; never exit 0
mkdir -p "$T/recshim"; printf '#!/usr/bin/env bash\n[[ " $* " == *"$FAIL_REC"* ]] && { echo "jq: error: No space left on device" >&2; exit 2; }\nexec %q "$@"\n' "$(command -v jq)" > "$T/recshim/jq"; chmod +x "$T/recshim/jq"
RB=$(newrun recbuilt); mb=$T/s/apply/${RB##*/}.json
out=$(PATH="$T/recshim:$PATH" FAIL_REC='.status = "built"' $DA review apply "$RB" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -qF "$mb" <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/recbuilt >/dev/null && [ ! -e "$mb" ] && [ ! -e "$RB/applied" ]; } \
  && ok "an apply that cannot record what it built ends non-zero, names the record and leaves no branch" || no "record built: rc=$rc $out"
out=$($DA review apply "$RB" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(jq -r .status "$mb")" = "done" ] && ok "and it applies once the record can be written" || no "record built, again: rc=$rc $out"
RD=$(newrun recdone); md=$T/s/apply/${RD##*/}.json
for f in '.steps = ' '.status = "done"'; do
  out=$(PATH="$T/recshim:$PATH" FAIL_REC=$f $DA review apply "$RD" 2>&1); rc=$?
  { [ $rc != 0 ] && grep -qF "$md" <<<"$out" && grep -q "run qargi review apply again to finish it" <<<"$out" && [ "$(jq -r .status "$md")" = built ]; } \
    && ok "an apply that cannot record $f ends non-zero and says that a re-run finishes it" || no "record $f: rc=$rc $out"
done
out=$($DA review apply "$RD" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(jq -r .status "$md")" = "done" ] && ok "and the re-run finishes it" || no "record done, again: rc=$rc $out"
# (3b) the new snapshot of an apply that fails while it is made (a sort shim fails on the line of the new branch, as a write that fails would) is never
# renamed over the one the run is compared against: the snapshot stays as it was, no temporary file is left, the record says built, and a re-run finishes it
mkdir -p "$T/sortshim"; REALSORT=$(command -v sort)
printf '#!/usr/bin/env bash\nREALSORT=%q\n' "$REALSORT" > "$T/sortshim/sort"
cat >> "$T/sortshim/sort" <<'S'
if [ -n "${SORT_FAIL:-}" ] && [ $# = 0 ]; then
  in=$(cat; echo x); in=${in%x}
  case $in in "local refs/heads/$SORT_FAIL "*|*$'\n'"local refs/heads/$SORT_FAIL "*) exit 2;; esac
  printf '%s' "$in" | "$REALSORT"; exit
fi
exec "$REALSORT" "$@"
S
chmod +x "$T/sortshim/sort"
R14=$(newrun snapfail); id14=${R14##*/}; cp "$R14/refs.before" "$T/snap14.before"
out=$(PATH=$T/sortshim:$PATH SORT_FAIL=agent/snapfail $DA review apply "$R14" 2>&1); rc=$?
snap14=$(sed -n 's/.*could not update the snapshot \(.*\)\/refs\.before: .*/\1/p' <<<"$out" | head -n 1)
{ [ $rc != 0 ] && [ -n "$snap14" ] && cmp -s "$T/snap14.before" "$snap14/refs.before" && [ -z "$(find "$snap14" "$T/s" "$T/s/apply" -maxdepth 1 -name 'refs.before.tmp.*')" ] \
  && [ -z "$(find "$T/s" -maxdepth 1 -name 'apply-rec.*')" ] \
  && [ "$(jq -r .status "$T/s/apply/$id14.json")" = built ]; } \
  && ok "an apply whose new snapshot fails while it is made leaves the snapshot as it was, no temporary file, and a record that says built" \
  || no "snapshot fails: rc=$rc $out; snapshot: $(cmp "$T/snap14.before" "${snap14:-/nonexistent}/refs.before" 2>&1); left: $(find "$T/s" -maxdepth 1 -name 'apply-rec.*')"
# Resume the built apply with a read error before grep can find the first local ref.
mkdir "$T/grepshim"
cat > "$T/grepshim/grep" <<'S'
#!/usr/bin/env bash
if [[ $# = 3 && $1 = -q && $2 = '^local ' && $3 = "$FAIL_SNAPSHOT" ]]; then exit 2; fi
exec "$REAL_GREP" "$@"
S
chmod +x "$T/grepshim/grep"
sha256sum "$R14/refs.before" "$T/s/apply/$id14.json" "$T/s/ref-journal.jsonl" "$T/s/audit.log" > "$T/built14.sums"
tip14=$(git -C "$A" rev-parse agent/snapfail)
realgrep=$(command -v grep)
out=$(PATH=$T/grepshim:$PATH REAL_GREP=$realgrep FAIL_SNAPSHOT=$R14/refs.before $DA review apply "$R14" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -qF "could not read $R14/refs.before" <<<"$out" && sha256sum --check --status "$T/built14.sums" \
  && [ "$(git -C "$A" rev-parse agent/snapfail)" = "$tip14" ]; } \
  && ok "a snapshot read error preserves the built record, branch, snapshot, journal and audit log for retry" || no "snapshot read error: rc=$rc $out"
out=$($DA review apply "$R14" 2>&1); rc=$?
# the re-run finishes from the record, before it selects the saved copy: the snapshot it writes is the one of the run directory
{ [ $rc = 0 ] && grep -q "finishing it" <<<"$out" && grep -q "^local refs/heads/agent/snapfail $(git -C "$A" rev-parse agent/snapfail)$" "$R14/refs.before" \
  && [ "$(grep -vc '^local refs/heads/agent/snapfail ' "$R14/refs.before")" = "$(wc -l < "$T/snap14.before")" ] \
  && [ "$(grep -v '^local refs/heads/agent/snapfail ' "$R14/refs.before" | sort)" = "$(sort "$T/snap14.before")" ] \
  && [ "$(jq -r .status "$T/s/apply/$id14.json")" = "done" ] && $DA local verify "$R14" >/dev/null 2>&1; } \
  && ok "and the re-run finishes it: the snapshot gains the branch and keeps every other line, and local verify accepts the run" || no "snapshot re-run: rc=$rc $out; $(cat "$R14/refs.before" 2>&1)"
# (3c) the local lines exceed the file size limit. The snapshot stays as it was, the record stays built, and a retry finishes it.
pad=$(printf 'x%.0s' {1..40}); bulk=$(for i in $(seq 1000); do printf 'create refs/bulk/%s-%04d %s\n' "$pad" "$i" "$dev"; done)
git -C "$A" update-ref --stdin <<<"$bulk" || no "(setup) the bulk refs"
# Register both snapshot runs for the hook that checks their staging paths.
setans '.models.provider.local = "claude-code"' || exit 1
fake_process_bwrap "$T/bwrap" || exit 1
R15=$(QARGI_BWRAP=$T/bwrap newrun snapspool) || exit 1
id15=${R15##*/}
PATH=$T/sortshim:$PATH SORT_FAIL=agent/snapspool $DA review apply "$R15" >/dev/null 2>&1   # stopped at the snapshot: the record says built
cp "$R15/refs.before" "$T/snap15.before"
{ [ "$(grep '^local ' "$T/snap15.before" | wc -c)" -gt 70000 ] && [ "$(jq -r .status "$T/s/apply/$id15.json")" = built ]; } || no "(setup) $R15: no large snapshot, or no record at built"
out=$( (trap '' XFSZ; ulimit -f 16; $DA review apply "$R15") 2>&1); rc=$?
{ [ $rc != 0 ] && grep -qF "could not update the snapshot $R15/refs.before:" <<<"$out" && cmp -s "$T/snap15.before" "$R15/refs.before" \
  && [ -z "$(find "$R15" "$T/s" "$T/s/apply" -maxdepth 1 -name 'refs.before.tmp.*')" ] \
  && [ -z "$(find "$T/s" -maxdepth 1 -name 'apply-rec.*')" ] && [ "$(jq -r .status "$T/s/apply/$id15.json")" = built ]; } \
  && ok "an apply that hits the snapshot size limit keeps the snapshot and the built record and removes the temporary file" \
  || no "snapshot size limit: rc=$rc $out; snapshot: $(cmp "$T/snap15.before" "$R15/refs.before" 2>&1); $(grep -c '^local ' "$R15/refs.before") local lines; record: $(jq -r .status "$T/s/apply/$id15.json")"
# A read of a spool can fail after its first line. Neither group of checked
# snapshot lines may be shortened on the retry.
cat > "$T/snap-read.sh" <<'S'
read() {
  if [ "${FUNCNAME[1]:-}" = snap_branch ]; then
    [ -z "${snap_read_once:-}" ] || return 1
    snap_read_once=1
  fi
  builtin read "$@"
}
sort() {
  if [ "${FUNCNAME[1]:-}" = snap_branch ]; then
    readlink /proc/self/fd/8 > "$SNAP_STAGE.path"
    stat -Lc '%d:%i' /proc/self/fd/8 > "$SNAP_STAGE.inode"
  fi
  command sort "$@"
}
S
tip15=$(git -C "$A" rev-parse agent/snapspool)
{ { grep '^local ' "$T/snap15.before"; printf 'local refs/heads/agent/snapspool %s\n' "$tip15"; } | sort
  grep -v '^local ' "$T/snap15.before"
} > "$T/snap15.want"
out=$(SNAP_STAGE="$T/stage15" BASH_ENV="$T/snap-read.sh" $DA review apply "$R15" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "^local refs/heads/agent/snapspool $(git -C "$A" rev-parse agent/snapspool)$" "$R15/refs.before" \
  && cmp -s "$T/snap15.want" "$R15/refs.before" && [ "$(jq -r .status "$T/s/apply/$id15.json")" = "done" ]; } \
  && ok "the retry publishes the complete snapshot byte for byte" || no "incomplete snapshot on retry: rc=$rc $out"
stage15=$(cat "$T/stage15.path")
[[ ${stage15%/*} = "$T/s/apply/$id15.json.run" && ${stage15##*/} = refs.before.tmp.* ]] && [ -z "$(find "$R15" "$T/s" -name 'refs.before.tmp.*' -o -name '.refs.before.pub.*')" ] \
  && [ ! -e "$stage15" ] && [ "$(stat -c %a "$R15/refs.before")" = 600 ] \
  && ok "the retry stages the snapshot in the lock directory of the apply and publishes it in the run, leaving no temporary file" || no "snapshot staged at $stage15 for $R15/refs.before"
out=$(jq -n --arg cwd "$R15/clone" --arg f "$stage15" '{cwd:$cwd, agent_id:"a1", tool_name:"Write", tool_input:{file_path:$f}}' | $DA __guard 2>&1); rc=$?
[ $rc = 2 ] && [[ -n $stage15 && $out = "[member-box-path] "*" $stage15 (resolved: "* ]] \
  && ok "the member guard refuses a write to the snapshot staging name" || no "snapshot staging write: rc=$rc $out"
git -C "$A" for-each-ref --format='delete %(refname)' refs/bulk | git -C "$A" update-ref --stdin || no "(teardown) the bulk refs"
# (3d) an apply killed with SIGKILL while it stages the new snapshot (its whole process group, so no trap runs) leaves the staged file in its own lock directory in
# the lead's state, never in the run or loose in apply/; the next apply of the run (which takes the dead lock over) or local clean of it removes the file
cat > "$T/snap-kill.sh" <<'S'
sort() {
  if [ "${FUNCNAME[1]:-}" = snap_branch ] && [ -n "${SNAP_KILL:-}" ]; then
    readlink /proc/self/fd/8 > "$SNAP_KILL"
    kill -KILL 0
  fi
  command sort "$@"
}
S
snapkill() { # RUN SLUG: the apply of RUN killed at the snapshot; prints where it staged the new snapshot
  rm -f "$T/kill-$2"
  SNAP_KILL=$T/kill-$2 BASH_ENV=$T/snap-kill.sh setsid -w "$DA" review apply "$1" >/dev/null 2>&1
  cat "$T/kill-$2" 2>/dev/null
}
R16=$(QARGI_BWRAP=$T/bwrap newrun snapkill) || exit 1
id16=${R16##*/}
cp "$AF0" "$AF" || exit 1
stage16=$(snapkill "$R16" snapkill)
{ [ "${stage16%/*}" = "$T/s/apply/$id16.json.run" ] && [ -f "$stage16" ] && [ "$(stat -c %a "$stage16")" = 600 ] && [ "$(jq -r .status "$T/s/apply/$id16.json")" = built ] \
  && [ -z "$(find "$R16" "$T/s/apply" -maxdepth 1 -name 'refs.before.tmp.*')" ]; } \
  && ok "an apply killed while it stages the snapshot leaves the staged file in its lock directory in the lead's state, mode 600, and a record that says built" \
  || no "killed at the snapshot: staged at '$stage16'; record: $(jq -r .status "$T/s/apply/$id16.json" 2>&1); $(find "$T/s" "$R16" -name 'refs.before.tmp.*')"
out=$(jq -n --arg cwd "$R16/clone" --arg f "${stage16:-$T/s/apply/$id16.json.run/refs.before.tmp.x}" '{cwd:$cwd, agent_id:"a1", tool_name:"Write", tool_input:{file_path:$f}}' | $DA __guard 2>&1); rc=$?
[ $rc = 2 ] && [[ -n $stage16 && $out = "[member-box-path] "*" $stage16 (resolved: "* ]] \
  && ok "the member guard refuses a write to the staged file a killed apply left" || no "killed staging write: rc=$rc $out"
out=$($DA review apply "$R16" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "finishing it" <<<"$out" && [ "$(jq -r .status "$T/s/apply/$id16.json")" = "done" ] && [ -n "$stage16" ] && [ ! -e "$stage16" ] \
  && [ -z "$(find "$T/s" "$R16" -name 'refs.before.tmp.*')" ] && grep -q "^local refs/heads/agent/snapkill " "$R16/refs.before"; } \
  && ok "the next apply of the run takes the dead lock over, removes the staged file with it and finishes" || no "apply after the kill: rc=$rc $out; left: $(find "$T/s" "$R16" -name 'refs.before.tmp.*')"
R17=$(newrun snapkill2); id17=${R17##*/}
stage17=$(snapkill "$R17" snapkill2)
[ -f "$stage17" ] || no "(setup) the killed apply of $R17 staged no file: '$stage17'"
out=$($DA local clean "$R17" --discard 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -e "$R17" ] && [ ! -e "$T/s/apply/$id17.json" ] && [ -n "$stage17" ] && [ ! -e "$stage17" ] && [ -z "$(find "$T/s" -name 'refs.before.tmp.*')" ]; } \
  && ok "local clean of a run whose apply was killed while it staged the snapshot removes the staged file" || no "clean after the kill: rc=$rc $out; left: $(find "$T/s" -name 'refs.before.tmp.*')"
# (3d2) the publication of the new snapshot in the run directory, killed with SIGKILL as it copies the staged file across (the run directory and the lead's
# state on two filesystems: mv copies into the destination name itself). A run without a lifecycle record, whose apply writes the snapshot of the run
# directory (that of a run with one is its saved copy, in the lead's state). The hook writes half of the bytes it copies, marks that it fired, then kills
# the apply: mv from the lock directory into refs.before (what mv across filesystems does), cat into the temporary file of the run directory. refs.before
# stays the old one whole, and the retry publishes the complete new one; it left a partial refs.before, which the retry took for the snapshot and
# published without the lines cut off. Only the publication of refs.before: the verify the apply runs first publishes RUN/verified the same way
cat > "$T/pub-kill.sh" <<'S'
mv() {
  if [ "${FUNCNAME[1]:-}" = file_rewrite ] && [ -n "${PUB_KILL:-}" ] && [ "${4##*/}" = refs.before ] && [ "${3%/*}" != "${4%/*}" ]; then
    head -c "$(( $(stat -c %s "$3") / 2 ))" "$3" > "$4"; : > "$PUB_KILL"; kill -KILL 0
  fi
  command mv "$@"
}
cat() {
  if [ "${FUNCNAME[1]:-}" = file_rewrite ] && [ -n "${PUB_KILL:-}" ] && [[ ${2##*/} == refs.before.tmp.* ]]; then
    head -c "$(( $(stat -c %s "$2") / 2 ))" "$2"; : > "$PUB_KILL"; kill -KILL 0
  fi
  command cat "$@"
}
S
R20=$(newrun pubkill); id20=${R20##*/}; cp "$R20/refs.before" "$T/snap20.before"
unlife "$R20"
rm -f "$T/pub-fired"; PUB_KILL=$T/pub-fired BASH_ENV=$T/pub-kill.sh setsid -w "$DA" review apply "$R20" >/dev/null 2>&1
{ [ -e "$T/pub-fired" ] && [ "$(jq -r .status "$T/s/apply/$id20.json")" = built ] && cmp -s "$T/snap20.before" "$R20/refs.before"; } \
  && ok "an apply killed while it publishes the new snapshot in the run leaves the snapshot the old one, whole, and a record that says built" \
  || no "publication killed (fired: $([ -e "$T/pub-fired" ] && echo yes || echo no)): record $(jq -r .status "$T/s/apply/$id20.json" 2>&1); snapshot: $(cmp "$T/snap20.before" "$R20/refs.before" 2>&1)"
tip20=$(git -C "$A" rev-parse agent/pubkill)
{ { grep '^local ' "$T/snap20.before"; printf 'local refs/heads/agent/pubkill %s\n' "$tip20"; } | sort; grep -v '^local ' "$T/snap20.before"; } > "$T/snap20.want"
out=$($DA review apply "$R20" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "finishing it" <<<"$out" && cmp -s "$T/snap20.want" "$R20/refs.before" && [ "$(jq -r .status "$T/s/apply/$id20.json")" = "done" ] \
  && $DA local verify "$R20" >/dev/null 2>&1; } \
  && ok "and the retry publishes the complete new snapshot, which local verify accepts" || no "retry after the killed publication: rc=$rc $out; $(diff "$T/snap20.want" "$R20/refs.before" 2>&1)"
# (3d3) the markers of the run directory that apply and verify write from the lead's state, RUN/applied and RUN/verified (the snapshot the next verify compares
# against), are published the same way. The hook kills the verb with SIGKILL as it publishes the marker NAME, after half of the bytes: mv of a file of another
# directory into RUN/NAME (what mv across filesystems does: a copy into the name itself), or the copy of file_rewrite into its temporary file in RUN. The marker
# is then absent, never a part of itself; the next apply finishes and writes it whole, as the next verify does. Both were moved in with mv and left a partial one
cat > "$T/mark-kill.sh" <<'S'
mv() {
  if [ -n "${MARK_KILL:-}" ] && [ "${1:-}" = -T ] && [ "${4##*/}" = "$MARK_KILL" ] && [ "${3%/*}" != "${4%/*}" ]; then
    head -c "$(( $(stat -c %s "$3") / 2 ))" "$3" > "$4"; : > "$MARK_FIRED"; kill -KILL 0
  fi
  command mv "$@"
}
cat() {
  # MARK_DEST, when set: only the publication into that directory (f is the name file_rewrite writes)
  if [ -n "${MARK_KILL:-}" ] && [ "${FUNCNAME[1]:-}" = file_rewrite ] && [[ ${2##*/} == "$MARK_KILL".tmp.* ]] && { [ -z "${MARK_DEST:-}" ] || [[ $f == "$MARK_DEST"/* ]]; }; then
    head -c "$(( $(stat -c %s "$2") / 2 ))" "$2"; : > "$MARK_FIRED"; kill -KILL 0
  fi
  command cat "$@"
}
S
markkill() { # NAME VERB RUN: the verb (review apply, local verify) of RUN killed as it publishes RUN/NAME; 0 when the hook fired
  rm -f "$T/mark-fired"; MARK_KILL=$1 MARK_FIRED=$T/mark-fired BASH_ENV=$T/mark-kill.sh setsid -w "$DA" "$2" "$3" "$4" >/dev/null 2>&1; [ -e "$T/mark-fired" ]
}
R21=$(newrun markkill); id21=${R21##*/}; unlife "$R21"
markkill verified local verify "$R21"; fired=$?
{ [ $fired = 0 ] && [ ! -e "$R21/verified" ]; } && ok "a verify killed as it publishes RUN/verified leaves no part of it" \
  || no "verified publication killed (fired: $fired): $(wc -c < "$R21/verified" 2>&1) bytes, snapshot $(wc -c < "$T/s/runs/$id21/verified" 2>&1) bytes"
out=$($DA local verify "$R21" 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s "$R21/verified" "$T/s/runs/$id21/verified" && [ "$(stat -c %a "$R21/verified")" = 600 ]; } \
  && ok "and the next verify writes it whole, the snapshot of the saved copy byte for byte" || no "verify after the killed publication: rc=$rc $out"
R22=$(newrun markkill2); id22=${R22##*/}; unlife "$R22"
markkill applied review apply "$R22"; fired=$?
{ [ $fired = 0 ] && [ ! -e "$R22/applied" ] && [ "$(jq -r .status "$T/s/apply/$id22.json")" = built ]; } \
  && ok "an apply killed as it publishes RUN/applied leaves no part of it, and a record that says built" \
  || no "applied publication killed (fired: $fired): '$(cat "$R22/applied" 2>&1)'; record $(jq -r .status "$T/s/apply/$id22.json" 2>&1)"
out=$($DA review apply "$R22" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "finishing it" <<<"$out" && read -r ab at _ < "$R22/applied" && [ "$ab" = agent/markkill2 ] && [ "$at" = "$(git -C "$A" rev-parse agent/markkill2)" ] \
  && cmp -s "$R22/applied" "$T/s/runs/$id22/applied" && [ "$(jq -r .status "$T/s/apply/$id22.json")" = "done" ]; } \
  && ok "and the retry writes it whole, in the run and in its saved copy" || no "apply after the killed publication: rc=$rc $out; '$(cat "$R22/applied" 2>&1)'"
# an apply resumed from another source than the one that was cut off writes every marker it owes before its record says done, from the record. (a) A run without a
# lifecycle record, killed as it writes the saved copy's applied (the run's is written already), its directory then lost: review apply --from-saved finishes it and
# the saved copy names the branch. (b) A run with a lifecycle record, killed as it writes the run's applied (the saved copy's is written already): the live retry
# finishes it and the run names the branch. Both said done with that marker missing, and a clean then took the saved work for never applied
R23=$(newrun markres1); id23=${R23##*/}; unlife "$R23"
MARK_DEST=$T/s/runs/$id23 markkill applied review apply "$R23"; fired=$?
{ [ $fired = 0 ] && [ -f "$R23/applied" ] && [ ! -e "$T/s/runs/$id23/applied" ] && [ "$(jq -r .status "$T/s/apply/$id23.json")" = built ]; } \
  || no "(setup) the apply of $R23 killed as it writes the saved copy's applied (fired: $fired): $(ls "$T/s/runs/$id23" 2>&1 | tr '\n' ' ')"
rm -rf "$R23"; out=$($DA review apply --from-saved "$id23" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "finishing it" <<<"$out" && read -r ab at _ < "$T/s/runs/$id23/applied" && [ "$ab" = agent/markres1 ] && [ "$at" = "$(git -C "$A" rev-parse agent/markres1)" ] \
  && [ "$(jq -r .status "$T/s/apply/$id23.json")" = "done" ]; } \
  && ok "review apply --from-saved that finishes an apply cut off before the saved copy's applied writes it" || no "from-saved resume: rc=$rc $out; saved applied '$(cat "$T/s/runs/$id23/applied" 2>&1)'"
R24=$(newrun markres2); id24=${R24##*/}
MARK_DEST=$R24 markkill applied review apply "$R24"; fired=$?
{ [ $fired = 0 ] && [ -f "$T/s/runs/$id24/applied" ] && [ ! -e "$R24/applied" ] && [ "$(jq -r .status "$T/s/apply/$id24.json")" = built ]; } \
  || no "(setup) the apply of $R24 killed as it writes the run's applied (fired: $fired): $(ls "$R24" 2>&1 | tr '\n' ' ')"
out=$($DA review apply "$R24" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "finishing it" <<<"$out" && read -r ab at _ < "$R24/applied" && [ "$ab" = agent/markres2 ] && [ "$at" = "$(git -C "$A" rev-parse agent/markres2)" ] \
  && [ "$(jq -r .status "$T/s/apply/$id24.json")" = "done" ]; } \
  && ok "a live retry of a run with a lifecycle record that finishes an apply cut off before the run's applied writes it" || no "lifecycle live resume: rc=$rc $out; run applied '$(cat "$R24/applied" 2>&1)'"
# unverified RUN -> 0 when the run carries no sign of a passing verify: no RUN/verified, no saved copy, no verified mark in its registry row
unverified() { [ ! -e "$1/verified" ] && [ ! -e "$T/s/runs/${1##*/}" ] && [ "$(jq -r --arg r "$(readlink -f "$1")" 'select(.run == $r) | has("verified")' "$T/s/local-runs.jsonl")" = false ]; }
# (3e) the patches are listed whole: a find that fails part way (the stub passes on the first patch only and exits 3), over the run's patches or over the copy
# the apply made of them, refuses the apply with no branch, record or copy made; it applied the first patch alone
for fw in '/out/patches -maxdepth 1@could not list the patches of' "apply-in.@could not list the copied patches in"; do
  R18=$(newrun readfind); id18=${R18##*/}
  out=$(PATH="$T/failshim:$PATH" FAIL_FIND="${fw%%@*}" $DA review apply "$R18" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -qF "${fw#*@}" <<<"$out" && grep -q 'nothing was applied' <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/readfind >/dev/null \
    && [ ! -e "$T/s/apply/$id18.json" ] && [ ! -e "$R18/applied" ] && [ -z "$(find "$T/s" -maxdepth 1 -name "apply-*.$id18.*")" ]; } \
    && ok "a find over ${fw%%@*} that fails part way refuses the apply and changes nothing" || no "apply find ${fw%%@*}: rc=$rc $out"
  # every listing is made before local verify: a refusal leaves the run unverified (no RUN/verified, no saved copy, no mark in the registry)
  unverified "$R18" && ok "and after a find over ${fw%%@*} that fails the run stays unverified: no RUN/verified, no saved copy, no verified mark in the registry" \
    || no "verified state after a refused listing over ${fw%%@*}: $(ls "$R18" 2>&1 | tr '\n' ' '); saved: $(ls -d "$T/s/runs/$id18" 2>&1); row: $(jq -c --arg r "$(readlink -f "$R18")" 'select(.run == $r) | .verified' "$T/s/local-runs.jsonl")"
  git -C "$A" branch -D agent/readfind >/dev/null 2>&1
  $DA local clean "$R18" --discard >/dev/null 2>&1 || rm -rf "$R18"
done
# the run's patches are listed once, before local verify, and the apply goes on from the copy made of them: a run with no lifecycle record (whose apply read
# its live patches again after verify) and a find that fails on the second listing of them only; it refused after verify had marked the run verified
R18=$(newrun readfind2); id18=${R18##*/}
unlife "$R18"
rm -f "$T/find-count"
out=$(PATH="$T/failshim:$PATH" FAIL_FIND="$R18/out/patches -maxdepth 1" FAIL_COUNT=$T/find-count FAIL_NTH=2 $DA review apply "$R18" 2>&1); rc=$?
nlist=$(wc -l < "$T/find-count" 2>/dev/null || echo 0)
{ [ "$nlist" = 1 ] && { [ $rc = 0 ] || unverified "$R18"; }; } \
  && ok "apply lists the run's patches once, before verify, and goes on from its copy" || no "second listing: rc=$rc listings=$nlist $out"
git -C "$A" branch -D agent/readfind2 >/dev/null 2>&1
$DA local clean "$R18" --discard >/dev/null 2>&1 || rm -rf "$R18"
# a run with a lifecycle record: the saved copy verify published is listed after verify (it exists only then), and a listing of it that fails refuses the apply
# with nothing applied and leaves the run verified as local verify left it (the lifecycle accepted the copy; the registry and RUN/verified say verified), and
# says so; the next apply goes on from the same accepted copy
R18=$(newrun lcsavedlist); id18=${R18##*/}
out=$(PATH="$T/failshim:$PATH" FAIL_FIND="runs/$id18/out/patches -maxdepth 1" $DA review apply "$R18" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -qF "could not list the patches of the accepted saved output $T/s/runs/$id18/out/patches: nothing was applied; the run stays verified, as local verify left it" <<<"$out" \
  && ! git -C "$A" rev-parse -q --verify agent/lcsavedlist >/dev/null && [ ! -e "$T/s/apply/$id18.json" ] && [ ! -e "$R18/applied" ] && [ -z "$(find "$T/s" -maxdepth 1 -name "apply-*.$id18.*")" ] \
  && [ -f "$R18/verified" ] && [ -d "$T/s/runs/$id18" ] && [ "$(jq -r --arg r "$(readlink -f "$R18")" 'select(.run == $r) | has("verified")' "$T/s/local-runs.jsonl")" = true ]; } \
  && ok "a listing of the saved copy of a lifecycle run that fails after verify refuses with nothing applied, the run verified as local verify left it, and says so" \
  || no "saved copy listing of a lifecycle run: rc=$rc $out"
out=$($DA review apply "$R18" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/lcsavedlist")" = 2 ]; } && ok "and the next apply applies the accepted copy" || no "apply after the saved copy listing: rc=$rc $out"
git -C "$A" branch -D agent/lcsavedlist >/dev/null 2>&1
$DA local clean "$R18" --discard >/dev/null 2>&1 || rm -rf "$R18"
# (3e2) a run with no lifecycle record whose collector is still writing OUT: the series changes after apply copied it and before local verify saves the run's
# output (the hook runs as local verify starts). Apply refuses, with nothing applied, a copy that is not the series verify saved: it applied the earlier copy
# (one patch where verify saved two; a patch whose bytes verify saw otherwise). The run stays verified, with the saved copy of what verify saw.
cat > "$T/late-collect.sh" <<'S'
if [ "${0##*/}" = local.sh ] && [ "${1:-}" = verify ] && [ -n "${LATE_RUN:-}" ]; then
  case $LATE_HOW in
    add) cp -- "$LATE_FROM"/0002-*.patch "$LATE_RUN/out/patches/" && cp -- "$LATE_FROM/manifest.json" "$LATE_RUN/out/manifest.json";;
    replace) sed -i 's/what a name may hold/what a name holds/' "$LATE_RUN"/out/patches/0002-*.patch;;
  esac
fi
S
for how in add replace; do
  R19=$(newrun "late$how"); id19=${R19##*/}
  unlife "$R19"
  if [ "$how" = add ]; then   # the copy sees the first patch only, with a manifest of the one commit; the rest comes when verify starts
    rm -rf "$T/late19"; mkdir -p "$T/late19"; mv "$R19"/out/patches/0002-*.patch "$T/late19/"; cp "$R19/out/manifest.json" "$T/late19/"
    jq '.commits |= .[:1] | .commit_advice |= .[:1] | .patch_groups[0].commits |= .[:1]' "$T/late19/manifest.json" > "$R19/out/manifest.json"
  fi
  out=$(LATE_RUN=$R19 LATE_FROM=$T/late19 LATE_HOW=$how BASH_ENV=$T/late-collect.sh $DA review apply "$R19" 2>&1); rc=$?
  case $how in
    add) want="the saved copy $T/s/runs/$id19 holds 2 patch(es), the copy made before verify 1: nothing was applied";;
    replace) want="0002-docs-describe-the-period-rule.patch of the saved copy $T/s/runs/$id19 is not the copy made before verify: nothing was applied";;
  esac
  { [ $rc = 1 ] && grep -qF "$want" <<<"$out" && ! git -C "$A" rev-parse -q --verify "agent/late$how" >/dev/null \
    && [ ! -e "$T/s/apply/$id19.json" ] && [ ! -e "$R19/applied" ] && [ -z "$(find "$T/s" -maxdepth 1 -name "apply-*.$id19.*")" ] \
    && [ "$(find "$T/s/runs/$id19/out/patches" -name '*.patch' | wc -l)" = 2 ] && ! unverified "$R19"; } \
    && ok "a series that changes between apply's copy and local verify ($how) is refused with nothing applied, a run with no lifecycle record too; the run stays verified" \
    || no "late collector ($how): rc=$rc $out; branch: $(git -C "$A" rev-parse -q --verify "agent/late$how"); saved: $(ls "$T/s/runs/$id19/out/patches" 2>&1 | tr '\n' ' ')"
  if [ "$how" = add ]; then   # the collector has finished: the next apply copies, verifies and applies the whole series
    out=$($DA review apply "$R19" 2>&1); rc=$?
    [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/late$how")" = 2 ] && ok "the next apply, the collector done, applies the series verify saved" || no "apply after the late collector: rc=$rc $out"
  fi
  git -C "$A" branch -D "agent/late$how" >/dev/null 2>&1
  $DA local clean "$R19" --discard >/dev/null 2>&1 || rm -rf "$R19"
done
# and a series that changes after review check passed it and before apply copies it (the hook drops the body of the second commit as apply makes the directory
# of its copy): verify saves it as the copy holds it, and the saved copy is checked again; it applied the series review check never passed
cat > "$T/late-check.sh" <<'S'
mktemp() {
  if [ -n "${LATE_RUN:-}" ] && [[ " $* " == *"/apply-in."* ]]; then sed -i '/^The manual and docs say what a name may hold\.$/d' "$LATE_RUN"/out/patches/0002-*.patch; fi
  command mktemp "$@"
}
S
R19=$(newrun latecheck); id19=${R19##*/}
unlife "$R19"
out=$(LATE_RUN=$R19 BASH_ENV=$T/late-check.sh $DA review apply "$R19" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "review check refuses the saved copy $T/s/runs/$id19/out: nothing was applied" <<<"$out" && grep -q 'FAIL .*no body' <<<"$out" \
  && ! git -C "$A" rev-parse -q --verify agent/latecheck >/dev/null && [ ! -e "$T/s/apply/$id19.json" ] && [ ! -e "$R19/applied" ] && ! unverified "$R19"; } \
  && ok "a series that changes between review check and apply's copy is checked again as verify saved it and refused, a run with no lifecycle record too" \
  || no "late after the check: rc=$rc $out; branch: $(git -C "$A" rev-parse -q --verify agent/latecheck)"
git -C "$A" branch -D agent/latecheck >/dev/null 2>&1
$DA local clean "$R19" --discard >/dev/null 2>&1 || rm -rf "$R19"
# (3e3) only a series whose verified manifest says status DONE is applied. review check passes a BLOCKED run (its manifest reports its red DONE and gate
# honestly) with a note, and review apply refuses it before local verify, with nothing applied and the run left unverified; a status that is no known one
# ("done") is refused too, each with the code apply-not-done (its status named blocked or other, the stage before-verify). Once the manifest says DONE the
# same series applies.
# notdone OUTPUT STATUS STAGE: OUTPUT is the refusal apply-not-done of review apply, exit 1, with STATUS (blocked, other, none) and STAGE in the detail of its contract line
notdone() { grep -m1 '^qargi-refusal/1 ' <<<"$1" | grep -qE "^qargi-refusal/1 \{\"code\":\"apply-not-done\",\"exit\":1,\"verb\":\"review apply\",.*\"detail\":\"out=sha256:[0-9a-f]{12} status=$2 stage=$3\""; }
for st in BLOCKED "done"; do
  case $st in BLOCKED) sw=blocked;; *) sw=other;; esac
  RBL=$(newrun "notdone-${st,,}"); idbl=${RBL##*/}
  jq --arg s "$st" '.status = $s | .blocked_reason = "the DONE check failed" | .done.exit_code = 1 | .gates = [{name: "lint", result: "fail", exit_code: 1}] + [(.gates // [])[] | select(.name == "secret-scan")]' \
    "$RBL/out/manifest.json" > "$T/m.json" && mv "$T/m.json" "$RBL/out/manifest.json"
  [ "$st" = BLOCKED ] || { jq '.done.exit_code = 0 | .gates = [(.gates // [])[] | select(.name == "secret-scan")]' "$RBL/out/manifest.json" > "$T/m.json" && mv "$T/m.json" "$RBL/out/manifest.json"; }
  out=$($DA review check "$RBL/out" 2>&1); rc=$?
  { [ $rc = 0 ] && grep -q "^[A-Z]* the manifest says status $st, not DONE: review check records the run, but review apply refuses to apply its 2 patch(es)" <<<"$out"; } \
    && ok "review check passes a $st series and says that review apply refuses it" || no "check of a $st series: rc=$rc $out"
  out=$($DA review apply "$RBL" 2>&1); rc=$?
  { [ $rc = 1 ] && notdone "$out" "$sw" before-verify && grep -qF "refused [apply-not-done] review apply: the manifest of $RBL/out says status $sw, not DONE: only a series whose verified manifest says DONE is applied; nothing was applied (before-verify)" <<<"$out" \
    && ! git -C "$A" rev-parse -q --verify "agent/notdone-${st,,}" >/dev/null && [ ! -e "$T/s/apply/$idbl.json" ] && [ ! -e "$RBL/applied" ] \
    && [ -z "$(find "$T/s" -maxdepth 1 -name "apply-*.$idbl.*")" ] && unverified "$RBL"; } \
    && ok "review apply refuses a $st series before local verify (apply-not-done, status $sw, before-verify): no branch, no apply record, the run unverified" || no "apply of a $st series: rc=$rc $out"
  if [ "$st" = BLOCKED ]; then
    jq '.status = "DONE" | del(.blocked_reason) | .done.exit_code = 0 | .gates = [(.gates // [])[] | select(.name == "secret-scan")]' "$RBL/out/manifest.json" > "$T/m.json" && mv "$T/m.json" "$RBL/out/manifest.json"
    out=$($DA review apply "$RBL" 2>&1); rc=$?
    { [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/notdone-blocked")" = 2 ]; } && ok "and the same series applies once its manifest says DONE" || no "apply after DONE: rc=$rc $out"
  fi
  git -C "$A" branch -D "agent/notdone-${st,,}" >/dev/null 2>&1
  $DA local clean "$RBL" --discard >/dev/null 2>&1 || rm -rf "$RBL"
done
# the lead-owned copy local verify saved decides: a manifest that says DONE when apply first reads it and BLOCKED when verify saves it (the hook runs as local
# verify starts) is refused after verify, with nothing applied and the run verified as local verify left it, for a run with a lifecycle record and without
cat > "$T/late-status.sh" <<'S'
if [ "${0##*/}" = local.sh ] && [ "${1:-}" = verify ] && [ -n "${LATE_STATUS_RUN:-}" ]; then
  jq '.status = "BLOCKED"' "$LATE_STATUS_RUN/out/manifest.json" > "$LATE_STATUS_RUN/out/m.json" && mv "$LATE_STATUS_RUN/out/m.json" "$LATE_STATUS_RUN/out/manifest.json"
fi
S
for lc in with without; do
  RBL=$(newrun "lateblocked-$lc"); idbl=${RBL##*/}
  [ "$lc" = with ] || { unlife "$RBL"; }
  out=$(LATE_STATUS_RUN=$RBL BASH_ENV=$T/late-status.sh $DA review apply "$RBL" 2>&1); rc=$?
  { [ $rc = 1 ] && notdone "$out" blocked after-verify && grep -qF "the manifest of $T/s/runs/$idbl/out says status blocked, not DONE" <<<"$out" \
    && grep -q 'nothing was applied (after-verify)$' <<<"$out" && [ "$(jq -r .status "$T/s/runs/$idbl/out/manifest.json")" = BLOCKED ] \
    && ! git -C "$A" rev-parse -q --verify "agent/lateblocked-$lc" >/dev/null && [ ! -e "$T/s/apply/$idbl.json" ] && [ ! -e "$RBL/applied" ] \
    && [ -z "$(find "$T/s" -maxdepth 1 -name "apply-*.$idbl.*")" ] && ! unverified "$RBL"; } \
    && ok "a manifest that says BLOCKED in the copy local verify saved is refused after verify (apply-not-done, after-verify), a run $lc a lifecycle record: nothing applied, the run stays verified" \
    || no "late BLOCKED ($lc a lifecycle record): rc=$rc $out"
  git -C "$A" branch -D "agent/lateblocked-$lc" >/dev/null 2>&1
  $DA local clean "$RBL" --discard >/dev/null 2>&1 || rm -rf "$RBL"
done
# review apply --from-saved reads the saved copy: a BLOCKED run that local verify saved, its directory then gone, is refused with nothing applied
RBL=$(newrun savedblocked); idbl=${RBL##*/}
jq '.status = "BLOCKED" | .done.exit_code = 1' "$RBL/out/manifest.json" > "$T/m.json" && mv "$T/m.json" "$RBL/out/manifest.json"
$DA local verify "$RBL" >/dev/null 2>&1 && [ "$(jq -r .status "$T/s/runs/$idbl/out/manifest.json" 2>/dev/null)" = BLOCKED ] || no "(setup) verify saved no BLOCKED copy of $RBL"
rm -rf "$RBL"
out=$($DA review apply --from-saved "$idbl" 2>&1); rc=$?
{ [ $rc = 1 ] && notdone "$out" blocked before-verify && grep -qF "the manifest of $T/s/runs/$idbl/out says status blocked, not DONE" <<<"$out" \
  && ! git -C "$A" rev-parse -q --verify agent/savedblocked >/dev/null && [ ! -e "$T/s/apply/$idbl.json" ] && [ ! -e "$T/s/runs/$idbl/applied" ]; } \
  && ok "review apply --from-saved refuses a saved copy whose manifest says BLOCKED (apply-not-done, before-verify), with nothing applied" || no "from-saved BLOCKED: rc=$rc $out"
git -C "$A" branch -D agent/savedblocked >/dev/null 2>&1
$DA local clean "$RBL" --discard >/dev/null 2>&1 || true
# (3f) the lead's registry is read whole: a read of it that fails ends the verb that asked (reg_load), never reads as a registry with no run in it (a run not
# found, not closed, with no scrub declared)
LIBSH=${DA%/bin/qargi}/lib/lib.sh
out=$(DA_NOSETUP=1 bash -c '. "$1"; reg_load; echo "read ${#LRUNS[@]} run(s)"' _ "$LIBSH" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q '^read [1-9][0-9]* run(s)$' <<<"$out"; } && ok "(setup) reg_load reads the runs of the registry" || no "reg_load: rc=$rc $out"
out=$(PATH="$T/failshim:$PATH" FAIL_JQ='fromjson? | select(type == "object" and (.run | type) == "string"' DA_NOSETUP=1 bash -c '. "$1"; reg_load; echo "read ${#LRUNS[@]} run(s)"' _ "$LIBSH" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -qF "could not read the lead's registry of runs $T/s/local-runs.jsonl: nothing was changed" <<<"$out" && ! grep -q '^read [0-9]' <<<"$out"; } \
  && ok "a read of the registry that fails part way ends the verb, never reads as fewer runs" || no "reg_load read failure: rc=$rc $out"
# and its rows are split in memory: a here-string as long as a registry of more than a pipe's capacity goes through a temporary file, which the file size limit
# (as a full file system) fails, and no row at all was read
mkdir -p "$T/bigstate"
jq -nc --arg t "$T/scr/qargi.big" --arg pad "$(printf 'x%.0s' {1..400})" 'range(200) | {run: ($t + tostring), pad: $pad}' > "$T/bigstate/local-runs.jsonl"
out=$(QARGI_STATE=$T/bigstate DA_NOSETUP=1 bash -c 'trap "" XFSZ; ulimit -f 1; . "$1"; reg_load; echo "read ${#LRUNS[@]} run(s)"' _ "$LIBSH" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(stat -c %s "$T/bigstate/local-runs.jsonl")" -gt 65536 ] && grep -qx 'read 200 run(s)' <<<"$out"; } \
  && ok "a registry larger than a pipe is read whole under the file size limit" || no "reg_load of a large registry under the size limit: rc=$rc $out"
# (3f2) a read of a run's line that fails (a jq that exits 3 with no output, as one that cannot start would) is a failure, never a line with no field in it:
# reg_json returns 1 (it printed nothing and returned 0, read as no lifecycle marker), reg_get in a substitution fails (it read as no closed, no cleaned, no
# repository), and reg_val, reg_has and reg_is end the verb in its own shell
mkdir -p "$T/jqfail"; printf '#!/usr/bin/env bash\n[[ " $* " == *"$FAIL_JQ0"* ]] && exit 3\nexec %q "$@"\n' "$(command -v jq)" > "$T/jqfail/jq"; chmod +x "$T/jqfail/jq"
RJ=$(readlink -f "$R1")
regread() { # FAIL_JQ0 SCRIPT -> what the script printed, then rc=STATUS (lib.sh sourced, the registry read, the run in $1 of the script)
  PATH="$T/jqfail:$PATH" FAIL_JQ0=$1 DA_NOSETUP=1 bash -c '. "$1"; reg_load; eval "$3"' _ "$LIBSH" "$RJ" "$2" 2>&1; echo "rc=$?"
}
out=$(regread 'has("lifecycle")' 'v=$(reg_json "$2" "has(\"lifecycle\")"); echo "reg_json rc=$? [$v]"')
{ grep -qx 'reg_json rc=1 \[\]' <<<"$out" && grep -q "could not read the line of $RJ in the lead's registry of runs" <<<"$out"; } \
  && ok "reg_json returns 1 on a read of the line that fails, with the reason" || no "reg_json read failure: $out"
out=$(regread 'keys_unsorted' 'v=$(reg_get "$2" slug); echo "reg_get rc=$? [$v]"; reg_val w "$2" closed; echo "reg_val went on [$w]"')
{ grep -qx 'reg_get rc=1 \[\]' <<<"$out" && ! grep -q 'reg_val went on' <<<"$out" && grep -qx 'rc=1' <<<"$out" && grep -q "could not read the line of $RJ in the lead's registry of runs: nothing was changed" <<<"$out"; } \
  && ok "the fields of a line that cannot be read are a failure: reg_get in a substitution fails and reg_val ends the verb" || no "field read failure: $out"
out=$(regread 'keys_unsorted' 'reg_has "$2"; echo "reg_has went on"')
{ ! grep -q 'reg_has went on' <<<"$out" && grep -qx 'rc=1' <<<"$out"; } && ok "and reg_has, which reads the fields in the verb's own shell, ends it" || no "reg_has read failure: $out"
out=$(regread 'has("lifecycle")' 'reg_is "$2" "has(\"lifecycle\")"; echo "reg_is went on rc=$?"')
{ ! grep -q 'reg_is went on' <<<"$out" && grep -qx 'rc=1' <<<"$out"; } && ok "and so does reg_is, never reading a failed read as false" || no "reg_is read failure: $out"
# (3g) review check and review apply take the patches in one order, that of the bytes of their names (sorted by bytes in review_check.py, LC_ALL=C in apply): a
# pair of names, numbered 0001 and 0002 in digits of another script (a decimal digit to the check), that a locale of this host sorts the other way round. The
# check passed the series in its order, and apply in that locale applied the second patch first
sortpair=$(python3 -I - <<'PY'
import subprocess
def order(names, loc):
    p = subprocess.run(["sort", "-z"], input=b"".join(n.encode() + b"\0" for n in names), capture_output=True, env={"LC_ALL": loc, "PATH": "/usr/bin:/bin"})
    return [x.decode() for x in p.stdout.split(b"\0") if x] if p.returncode == 0 else None
locs = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.split()
locs = [l for l in locs if "utf" in l.lower() and not l.lower().startswith(("c.", "posix"))]
zeros = [0x30, 0x660, 0x6f0, 0x966, 0xff10, 0x10d30, 0x11066, 0x110f0, 0x1d7ce]
num = lambda z, n: "".join(chr(z + int(d)) for d in "%04d" % n)
for loc in locs:
    for za in zeros:
        for zb in zeros:
            a, b = num(za, 1) + "-names.patch", num(zb, 2) + "-docs.patch"
            if order([b, a], "C") == [a, b] and order([a, b], loc) == [b, a]:
                print("%s\n%s\n%s" % (loc, a, b)); raise SystemExit
PY
)
if [ -z "$sortpair" ]; then ok "(no locale of this host sorts a pair of numbered patch names other than by their bytes: the order of apply is not checked here)"
else
  { read -r sloc; read -r sa; read -r sb; } <<<"$sortpair"
  R18=$(newrun sortloc)
  mv "$R18"/out/patches/0001-*.patch "$R18/out/patches/$sa" && mv "$R18"/out/patches/0002-*.patch "$R18/out/patches/$sb" || no "(setup) rename the patches of $R18"
  out=$($DA review check "$R18/out" 2>&1); rc=$?
  [ $rc = 0 ] || no "(setup) the check of the renamed series ($sa, $sb): rc=$rc $out"
  out=$(LC_ALL=$sloc $DA review apply "$R18" 2>&1); rc=$?
  { [ $rc = 0 ] && [ "$(git -C "$A" log --reverse --format=%s "$dev..agent/sortloc")" = "names: accept periods"$'\n'"docs: describe the period rule" ]; } \
    && ok "review apply in the locale $sloc takes the patches in the order of review check (the bytes of their names)" \
    || no "apply order in $sloc: rc=$rc $(git -C "$A" log --reverse --format=%s "$dev..agent/sortloc" 2>&1 | tr '\n' '|') $out"
  git -C "$A" branch -D agent/sortloc >/dev/null 2>&1
  $DA local clean "$R18" --discard >/dev/null 2>&1 || rm -rf "$R18"
fi
# (3h) the snapshots of the refs are in the order of their bytes, whatever the lead's locale: prepare (refs.before), verify (verified) and the apply that adds its branch
# (the saved copy's refs.before) write them under LC_ALL=C. A locale of this host that sorts agent/loc-b and agent/loca the other way round (it passes over the dash);
# both branches are made by review apply. They were sorted in the lead's locale
refloc=$(python3 -I - <<'PY'
import subprocess
lines = [b"local refs/heads/agent/loc-b 0000000000000000000000000000000000000000\n", b"local refs/heads/agent/loca 0000000000000000000000000000000000000000\n"]
locs = [l for l in subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.split() if "utf" in l.lower() and not l.lower().startswith(("c.", "posix"))]
for loc in locs:
    p = subprocess.run(["sort"], input=b"".join(lines), capture_output=True, env={"LC_ALL": loc, "PATH": "/usr/bin:/bin"})
    if p.returncode == 0 and p.stdout == b"".join(reversed(lines)):
        print(loc)
        break
PY
)
if [ -z "$refloc" ]; then ok "(no locale of this host sorts agent/loc-b after agent/loca: the order of the snapshots is not checked here)"
else
  csorted() { grep '^local ' "$1" | LC_ALL=C sort -c 2>/dev/null; }   # FILE: its local lines are in the order of their bytes
  R19=$(newrun loc-b); $DA review apply "$R19" >/dev/null 2>&1 || no "(setup) the apply of $R19"
  R19=$(LC_ALL=$refloc newrun loca); id19=${R19##*/}
  out=$(LC_ALL=$refloc $DA review apply "$R19" 2>&1); rc=$?
  { [ $rc = 0 ] && grep -q '^local refs/heads/agent/loc-b ' "$R19/refs.before" && csorted "$R19/refs.before" && csorted "$R19/verified" \
    && grep -q '^local refs/heads/agent/loca ' "$T/s/runs/$id19/refs.before" && csorted "$T/s/runs/$id19/refs.before"; } \
    && ok "in the locale $refloc the snapshots of prepare, verify and apply are in the order of their bytes" \
    || no "snapshot order in $refloc: rc=$rc $out; $(grep -h 'agent/loc' "$R19/refs.before" "$R19/verified" "$T/s/runs/$id19/refs.before" 2>&1 | tr '\n' '|')"
fi
# and the lines of the remote that apply copies into the new snapshot are sorted by their bytes too: a snapshot an earlier release wrote holds them in another order
# (here loca before loc-b, as en_US.UTF-8 sorts them). The saved copy of a run without a lifecycle record, its directory gone (review apply --from-saved rewrites the
# saved copy's refs.before, and its verify compares against the saved verified). They were copied as they were
R19r=$(newrun locremote); id19r=${R19r##*/}; unlife "$R19r"
$DA local verify "$R19r" >/dev/null 2>&1 && [ -f "$T/s/runs/$id19r/refs.before" ] || no "(setup) the verify of $R19r saved no copy"
printf 'remote %s refs/heads/loca\nremote %s refs/heads/loc-b\n' "$dev" "$dev" >> "$T/s/runs/$id19r/refs.before"; rm -rf "$R19r"
out=$($DA review apply --from-saved "$id19r" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q '^local refs/heads/agent/locremote ' "$T/s/runs/$id19r/refs.before" && [ "$(grep -c '^remote ' "$T/s/runs/$id19r/refs.before")" = 2 ] \
  && grep '^remote ' "$T/s/runs/$id19r/refs.before" | LC_ALL=C sort -c 2>/dev/null; } \
  && ok "the lines of the remote in the snapshot apply writes are in the order of their bytes too" || no "remote lines order: rc=$rc $out; $(grep '^remote ' "$T/s/runs/$id19r/refs.before" 2>&1 | tr '\n' '|')"
# (4) two applies of one run: the second is refused while the first is under way and touches nothing (it used to remove the first one's worktree and branch);
# the first finishes. The first is held inside, right after its branch and worktree were made, by the shim.
R12=$(newrun conc); id12=${R12##*/}; rec12=$T/s/apply/$id12.json
PATH=$T/shim:$PATH PAUSE_AFTER="worktree add -q -b agent/conc" PAUSE_FLAG=$T/p-flag PAUSE_GO=$T/p-go $DA review apply "$R12" > "$T/conc1.out" 2>&1 &
cpid=$!
# A slow start can delay the shim. Stop waiting early if the first apply exits.
if ! wait_until '[ -e "$T/p-flag" ] || ! kill -0 "$cpid" 2>/dev/null' 60; then
  no "setup conc: timed out waiting for the first apply to pause"
elif [ ! -e "$T/p-flag" ] || ! kill -0 "$cpid" 2>/dev/null; then
  no "setup conc: the first apply exited before the second could start: $(cat "$T/conc1.out")"
else
  wt12=$(git -C "$A" worktree list --porcelain | sed -n 's/^worktree \(.*apply-wt.*\)/\1/p')
  rp=$(jq -r .pid "$rec12" 2>/dev/null)
  if [ "$rp" = "$cpid" ] && kill -0 "$rp" 2>/dev/null && [ -d "$wt12" ] &&
      jq -e '.status == "started" and (.ptoken | length > 0)' "$rec12" >/dev/null; then
    ok "(setup) the first apply is held inside: its record says started and carries its pid and start token, its worktree exists"
    out=$($DA review apply "$R12" 2>&1); rc=$?
    [ $rc = 3 ] && grep -q "lifecycle lock busy" <<<"$out" && [ -d "$wt12" ] && git -C "$A" rev-parse -q --verify agent/conc >/dev/null && [ "$(jq -r .status "$rec12")" = started ] && [ "$(jq -r .pid "$rec12")" = "$rp" ] \
      && ok "a second apply of the run is refused while the first is alive, and removes neither its worktree, its branch nor its record" || no "second apply: rc=$rc $out"
  else
    no "setup conc: expected live holder $cpid and its worktree, got [$wt12] $(cat "$rec12" 2>&1)"
  fi
fi
# Release even on setup failure, including a shim that reaches the pause after the timeout.
: > "$T/p-go"; wait "$cpid"; rc1=$?
[ $rc1 = 0 ] && [ "$(jq -r .status "$rec12")" = "done" ] && [ "$(git -C "$A" rev-list --count "$dev..agent/conc")" = 2 ] && [ -f "$R12/applied" ] && [ ! -d "$rec12.run" ] \
  && ok "the first apply then finishes: two commits on the branch, the record done, its lock removed" || no "first apply: rc=$rc1 $(cat "$T/conc1.out")"
# (5) a live owner is refused even without its PID lock; a reused PID still cannot prove Git-child termination
R13=$(newrun livepid); id13=${R13##*/}; rec13=$T/s/apply/$id13.json
PATH=$T/shim:$PATH DIE_AFTER="worktree add -q -b agent/livepid" DIE_FLAG=$T/die-5 $DA review apply "$R13" >/dev/null 2>&1
git -C "$A" worktree prune
dp=$(jq -r .pid "$rec13"); kill -0 "$dp" 2>/dev/null && no "setup livepid: the killed apply's pid $dp is alive"
sleep 60 & sp=$!
read -ra st < <(sed 's/^.*) //' "/proc/$sp/stat")   # the start time of the sleep: field 22 of stat, the 20th after the name
jq --argjson p "$sp" --arg t "${st[19]}" '.pid = $p | .ptoken = $t' "$rec13" > "$T/rec13.json" && cp "$T/rec13.json" "$rec13"; rm -rf "$rec13.run"
out=$($DA review apply "$R13" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "another apply of .* is under way (process $sp" <<<"$out" && git -C "$A" rev-parse -q --verify agent/livepid >/dev/null && [ "$(jq -r .status "$rec13")" = started ] \
  && ok "a started record whose process is alive is refused even with no lock directory, and nothing is removed" || no "live record: rc=$rc $out"
jq '.ptoken = "1"' "$rec13" > "$T/rec13.json" && cp "$T/rec13.json" "$rec13"   # the pid now names another process than the one that made the record
out=$($DA review apply "$R13" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "Git-child liveness is unknown" <<<"$out" && [ "$(jq -r .status "$rec13")" = started ] && ok "a reused parent pid still provides no Git-child termination evidence" || no "reused pid: rc=$rc $out"
kill "$sp" 2>/dev/null; wait "$sp" 2>/dev/null
clear_started_fixture "$R13" agent/livepid
# `local clean RUN` removes the apply record of the run and what a killed apply of it left in the state (its apply-in.RUN-ID.* and apply-wt.RUN-ID.* directories and the
# worktree), and nothing of another run; `local clean --orphans` lists and removes the ones no run of the registry accounts for
id9=${R9##*/}
astate() { find "$T/s" -maxdepth 1 \( -name "apply-in.$1.*" -o -name "apply-wt.$1.*" \) | wc -l; }
[ -f "$T/s/apply/$id9.json" ] && [ "$(astate "$id9")" = 1 ] && ok "(setup) the killed apply of a run left its record and a temporary directory named with the run's id in the state" || no "setup clean: $(ls -A "$T/s")"
R10=$(newrun wtleft); id10=${R10##*/}
PATH=$T/shim:$PATH DIE_AFTER="worktree add -q -b agent/wtleft" DIE_FLAG=$T/die-4 $DA review apply "$R10" >/dev/null 2>&1
[ -e "$T/die-4" ] && [ -f "$T/s/apply/$id10.json" ] && [ -d "$T/s/apply/$id10.json.run" ] && [ "$(astate "$id10")" = 2 ] && [ "$(git -C "$A" worktree list | wc -l)" = 2 ] \
  && ok "(setup) an apply killed after its worktree was made leaves the record, the patch copy, the worktree directory and the registered worktree" || no "setup wt: $(ls -A "$T/s"; git -C "$A" worktree list)"
mkdir "$T/outside"; echo keep > "$T/outside/f"; ln -s "$T/outside" "$T/s/apply-in.$id10.link"   # a link in the name of a temporary directory: removed by no one's rm -r
out=$($DA local clean "$R10" --discard 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "Git-child liveness is unknown" <<<"$out" && [ -e "$R10" ] && [ -e "$T/s/apply/$id10.json" ] && [ -e "$T/s/apply/$id10.json.run" ] \
  && [ "$(git -C "$A" worktree list | wc -l)" = 2 ] && [ -L "$T/s/apply-in.$id10.link" ] && [ "$(cat "$T/outside/f")" = keep ]; } \
  && ok "clean preserves an unfinished apply, its worktree and links when child liveness is unknown" || no "clean wt: rc=$rc $out $(ls -A "$T/s")"
clear_started_fixture "$R10" agent/wtleft
{ [ -f "$T/s/apply/$id9.json" ] && [ "$(astate "$id9")" = 1 ] && [ -d "$R9" ]; } && ok "and leaves the record and the directory of another run alone" || no "other run: $(ls -A "$T/s" "$T/s/apply")"
rm -f "$T/s/apply-in.$id10.link"
out=$($DA local clean "$R9" --discard 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -e "$T/s/apply/$id9.json" ] && [ "$(astate "$id9")" = 0 ] && [ ! -e "$R9" ]; } && ok "clean of a run whose apply was cut off after the branch was built removes its record and patch copy too" || no "clean built: rc=$rc $out"
# a run that was applied: its record (status done) goes with it
R11=$(newrun donerec); id11=${R11##*/}
$DA review apply "$R11" >/dev/null 2>&1; [ "$(jq -r .status "$T/s/apply/$id11.json" 2>/dev/null)" = "done" ] || no "setup done record"
out=$($DA local clean "$R11" --discard 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -e "$R11" ] && [ ! -e "$T/s/apply/$id11.json" ]; } && ok "clean of an applied run removes its apply record" || no "clean done: rc=$rc $out"
# --orphans: temporary directories of a killed apply that no run accounts for
mkapp() { mkdir -p "$T/s/$1" && echo x > "$T/s/$1/f" && touch -d "$2 days ago" "$T/s/$1/f" "$T/s/$1"; }   # NAME DAYS_OLD
mkapp apply-in.AAAAAA 6; mkapp apply-wt.qargi.zzzzzz.BBBBBB 6; mkapp apply-in.qargi.yyyyyy.CCCCCC 0
idl=${R8##*/}; mkapp "apply-in.$idl.DDDDDD" 6   # a run of the registry that is not cleaned: its directory is its run's
ln -s "$T/outside" "$T/s/apply-wt.EEEEEE"
# and what a save of local verify left beside the saved copies: the staging of a save cut off, or a previous copy left aside. Only those of a finished run (cleaned,
# or not in the registry) are orphans; a live run's, one whose name carries no run id, and a recent one stay
mkapp runs/.save.qargi.zzzzzz.FFFFFF 6; mkapp runs/.save.IIIIII 6; mkapp "runs/.retired.$idl.HHHHHH" 6; mkapp runs/.save.qargi.yyyyyy.JJJJJJ 0
GG=$T/s/runs/.retired.$id11.GGGGGG; mkdir -p "$GG/out/patches"; echo p > "$GG/out/patches/0001-x.patch"; chmod 555 "$GG/out/patches"; find "$GG" -exec touch -h -d '6 days ago' {} +
# and the temporary directory of a killed take-in scrub (scrub-wt.RUN-ID.*), and the temporary file of a publication cut off in a saved copy (runs/RUN-ID/.NAME.pub.*):
# only those of a finished run; a live run's and a scrub-wt.* with no run id stay. clean --orphans listed neither
mkapp scrub-wt.qargi.zzzzzz.KKKKKK 6; mkapp "scrub-wt.$idl.LLLLLL" 6; mkapp scrub-wt.MMMMMM 6
mkpub() { mkdir -p "$T/s/runs/$1" && echo x > "$T/s/runs/$1/$2" && touch -d "6 days ago" "$T/s/runs/$1/$2"; }   # RUN-ID NAME: a file in a saved copy, 6 days old
[ -d "$T/s/runs/$idl" ] || no "(setup) the run $idl has no saved copy"
mkpub qargi.zzzzzz .refs.before.pub.AbCdEfGhIj; mkpub "$idl" .applied.pub.QwErTyUiOp
orphc() { QARGI_RUN_TMP=$T/shm $DA local clean --orphans "$@" 2>&1; }
out=$(orphc); rc=$?; otok=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
{ [ $rc = 0 ] && [ -n "$otok" ] && grep -q "^orphan .*/apply-in.AAAAAA (6d old, named by no run)" <<<"$out" && grep -q "^orphan .*/apply-wt.qargi.zzzzzz.BBBBBB (6d old, its run qargi.zzzzzz is cleaned or not in the registry)" <<<"$out" \
  && grep -q "^kept .*/apply-in.qargi.yyyyyy.CCCCCC (0d old): it or something in it changed" <<<"$out" && grep -q "^kept .*/apply-in.$idl.DDDDDD (6d old): left by an apply of the run .*$idl, which clean" <<<"$out" \
  && grep -q "^kept .*/apply-wt.EEEEEE: not a directory review apply or its scrub makes" <<<"$out" && grep -q "scrub-wt.\* director(ies) under .*: 3 orphaned for more than 2 day" <<<"$out" \
  && [ -d "$T/s/apply-in.AAAAAA" ] && [ -d "$T/s/apply-wt.qargi.zzzzzz.BBBBBB" ]; } \
  && ok "clean --orphans lists the apply directories no run accounts for, with the plan token, and removes nothing" || no "apply orphans plan: rc=$rc $out"
{ grep -q "^orphan .*/scrub-wt.qargi.zzzzzz.KKKKKK (6d old, its run qargi.zzzzzz is cleaned or not in the registry)" <<<"$out" \
  && grep -q "^kept .*/scrub-wt.$idl.LLLLLL (6d old): left by a scrub of the run .*$idl, which is not cleaned" <<<"$out" && grep -q "^kept .*/scrub-wt.MMMMMM (6d old): its name carries no run id" <<<"$out" \
  && grep -q "^orphan .*/runs/qargi.zzzzzz/.refs.before.pub.AbCdEfGhIj (6d old, its run qargi.zzzzzz is cleaned or not in the registry)" <<<"$out" \
  && grep -q "^kept .*/runs/$idl/.applied.pub.QwErTyUiOp (6d old): left in the saved copy of the run .*$idl, which is not cleaned" <<<"$out" \
  && grep -q "file(s) in the saved copies under .*/runs: 1 orphaned for more than 2 day(s), [1-9][0-9]* kept" <<<"$out" && [ -d "$T/s/scrub-wt.qargi.zzzzzz.KKKKKK" ] && [ -f "$T/s/runs/qargi.zzzzzz/.refs.before.pub.AbCdEfGhIj" ]; } \
  && ok "clean --orphans lists the directory of a killed scrub and the file of a cut-off publication of a finished run, and keeps a live run's and one with no run id" || no "scrub and publication orphans plan: $out"
{ grep -q "^orphan .*/runs/.save.qargi.zzzzzz.FFFFFF (6d old, its run qargi.zzzzzz is cleaned or not in the registry)" <<<"$out" && grep -q "^orphan $GG (6d old, its run $id11 is cleaned" <<<"$out" \
  && grep -q "^kept .*/runs/.retired.$idl.HHHHHH (6d old): left by a save of the run .*$idl, which is not cleaned" <<<"$out" && grep -q "^kept .*/runs/.save.IIIIII (6d old): its name carries no run id" <<<"$out" \
  && grep -q "^kept .*/runs/.save.qargi.yyyyyy.JJJJJJ (0d old): it or something in it changed" <<<"$out" && grep -q "director(ies) under .*/runs: 2 orphaned for more than 2 day" <<<"$out" \
  && [ -d "$GG" ] && [ -d "$T/s/runs/.save.qargi.zzzzzz.FFFFFF" ]; } \
  && ok "clean --orphans lists what a save left in runs/ for a finished run, and keeps a live run's, one with no run id and a recent one" || no "save orphans plan: $out"
out=$(orphc --plan 000000000000 --approved go); rc=$?
{ [ $rc != 0 ] && [ -d "$T/s/apply-in.AAAAAA" ]; } && ok "a wrong token removes none of them" || no "apply orphans wrong token: rc=$rc $out"
out=$(orphc --plan "$otok" --approved "go on"); rc=$?
{ [ $rc = 0 ] && [ ! -e "$T/s/apply-in.AAAAAA" ] && [ ! -e "$T/s/apply-wt.qargi.zzzzzz.BBBBBB" ] && [ -d "$T/s/apply-in.qargi.yyyyyy.CCCCCC" ] && [ -d "$T/s/apply-in.$idl.DDDDDD" ] && [ -L "$T/s/apply-wt.EEEEEE" ] && [ -f "$T/outside/f" ]; } \
  && ok "with the token and the words they are removed; a recent one, a live run's and a link stay" || no "apply orphans apply: rc=$rc $out"
{ [ ! -e "$GG" ] && [ ! -e "$T/s/runs/.save.qargi.zzzzzz.FFFFFF" ] && [ -d "$T/s/runs/.retired.$idl.HHHHHH" ] && [ -d "$T/s/runs/.save.IIIIII" ] && [ -d "$T/s/runs/.save.qargi.yyyyyy.JJJJJJ" ]; } \
  && ok "and so are the leftovers of a save of a finished run, one holding a read-only directory too; the others stay" || no "save orphans apply: rc=$rc $out"
{ [ ! -e "$T/s/scrub-wt.qargi.zzzzzz.KKKKKK" ] && [ ! -e "$T/s/runs/qargi.zzzzzz/.refs.before.pub.AbCdEfGhIj" ] && [ -d "$T/s/scrub-wt.$idl.LLLLLL" ] && [ -d "$T/s/scrub-wt.MMMMMM" ] \
  && [ -f "$T/s/runs/$idl/.applied.pub.QwErTyUiOp" ] && grep -q "^removed 6 orphaned director(ies) and file(s), kept 0$" <<<"$out"; } \
  && ok "and so are the scrub directory and the publication file of a finished run; a live run's and one with no run id stay" || no "scrub and publication orphans apply: rc=$rc $out"
rm -rf "$T/s/runs/.retired.$idl.HHHHHH" "$T/s/runs/.save.IIIIII" "$T/s/runs/.save.qargi.yyyyyy.JJJJJJ" "$T/s/runs/qargi.zzzzzz" "$T/s/runs/$idl/.applied.pub.QwErTyUiOp"
rm -rf "$T"/s/apply-in.* "$T"/s/apply-wt.* "$T"/s/scrub-wt.*   # what the killed runs left in the state directory
# a link at the state's runs/ (to the runs/ of another state, whose registry names other runs): clean --orphans lists nothing through it and says so. It followed the
# link and took an old publication file and a save directory there for orphans of this state, since this state's registry does not name their runs
mkdir -p "$T/otherruns/qargi.zzzzzz" "$T/otherruns/.save.qargi.zzzzzz.OOOOOO"; echo x > "$T/otherruns/qargi.zzzzzz/.refs.before.pub.LnKdRuNsAa"
touch -d '6 days ago' "$T/otherruns/qargi.zzzzzz/.refs.before.pub.LnKdRuNsAa" "$T/otherruns/.save.qargi.zzzzzz.OOOOOO"
mkdir -p "$T/s/runs"; mv "$T/s/runs" "$T/s/runs.real" && ln -s "$T/otherruns" "$T/s/runs" || no "(setup) the link at runs/"
out=$(orphc); rc=$?
rm -f "$T/s/runs"; mv "$T/s/runs.real" "$T/s/runs"
{ [ $rc = 0 ] && ! grep -q "^orphan .*\(otherruns\|/runs/\)" <<<"$out" && grep -q "^kept .*/runs: a link, not a directory of this state, so nothing in it is listed$" <<<"$out" \
  && [ -f "$T/otherruns/qargi.zzzzzz/.refs.before.pub.LnKdRuNsAa" ]; } \
  && ok "clean --orphans lists nothing through a link at the state's runs/, and says so" || no "linked runs/: rc=$rc $out"
rm -rf "$T/otherruns"
# a publication file that changes between the plan and its removal (the hook touches it as the removal checks where it is) is kept: the age of the plan is read again
# just before the unlink. It was removed
mkpub qargi.zzzzzz .verified.pub.ToUcHeDaAa
out=$(orphc); otok=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
grep -q "^orphan .*/runs/qargi.zzzzzz/.verified.pub.ToUcHeDaAa " <<<"$out" || no "(setup) the publication file is no orphan: $out"
cat > "$T/pub-touch.sh" <<'S'
realpath() { if [ "${FUNCNAME[1]:-}" = pub_stray_rm ] && [ -n "${PUB_TOUCH:-}" ]; then touch -- "$PUB_TOUCH"; fi; command realpath "$@"; }
S
out=$(PUB_TOUCH=$T/s/runs/qargi.zzzzzz/.verified.pub.ToUcHeDaAa BASH_ENV=$T/pub-touch.sh orphc --plan "$otok" --approved "go"); rc=$?
{ [ $rc = 1 ] && grep -q "^kept .*/runs/qargi.zzzzzz/.verified.pub.ToUcHeDaAa: it changed since the plan$" <<<"$out" && [ -f "$T/s/runs/qargi.zzzzzz/.verified.pub.ToUcHeDaAa" ]; } \
  && ok "a publication file that changed since the plan is kept at its removal" || no "changed publication file: rc=$rc $out"
rm -rf "$T/s/runs/qargi.zzzzzz"

R2=$(newrun failing); rm -f "$R2/out/manifest.json"
out=$($DA review apply "$R2" 2>&1); rc=$?; [ $rc != 0 ] && echo "$out" | grep -q FAIL && ! git -C "$A" rev-parse -q --verify agent/failing >/dev/null && ok "a failing review check refuses and creates no branch" || no "failing check: $out"

R3=$(newrun pushed); git -C "$A" branch intruder develop
out=$($DA review apply "$R3" 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "REFS CHANGED" && echo "$out" | grep -q "intruder" && ! git -C "$A" rev-parse -q --verify agent/pushed >/dev/null && ok "refs changed during the run refuses, prints the diff and creates no branch" || no "refs changed: $out"
git -C "$A" branch -q -D intruder

git -C "$A" branch agent/taken develop; R4=$(newrun taken)
out=$($DA review apply "$R4" 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "exists already" && [ "$(git -C "$A" rev-parse agent/taken)" = "$dev" ] && ok "an existing branch is refused and left alone" || no "existing branch: $out"
$DA review apply "$R4" --branch agent/other >/dev/null 2>&1 && [ "$(git -C "$A" rev-list --count "$dev..agent/other")" = 2 ] && ok "--branch overrides the name" || no "--branch"

R5=$(newrun broken); sed -i 's/^ a$/ zzz/' "$R5"/out/patches/0002-*.patch
out=$($DA review apply "$R5" 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "0002-" && ! git -C "$A" rev-parse -q --verify agent/broken >/dev/null && [ "$(git -C "$A" worktree list | wc -l)" = 1 ] && [ -z "$(find "$T/s" -maxdepth 1 -name "apply-wt.*")" ] \
  && ok "a patch that does not apply names the patch and leaves no branch or worktree" || no "non-applying: rc=$rc $out"
# the run is found in the registry by its real path (the help's own example is `qargi review apply ./run`), and its repository is the registry's
git -C "$A" commit -q --allow-empty -m "moved on"   # the checked-out branch is no longer the run's base
R6=$(newrun rel)
out=$(cd "$T/scr" && $DA review apply "./$(basename "$R6")/" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/rel")" = 2 ] && ok "a relative run path with a trailing slash finds the run's slug and base in the registry" || no "relative apply: rc=$rc $out"
R7=$(newrun forgedrepo); other=$T/other; git init -q -b master "$other"; echo "$other" > "$R7/repo.path"
out=$($DA review apply "$R7" 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "registry" && ! git -C "$A" rev-parse -q --verify agent/forgedrepo >/dev/null && ok "a run whose repo.path differs from the registry's is refused and creates no branch" || no "forged repo.path: rc=$rc $out"
# what apply records in the run directory (applied, the new snapshot) is not written through a link a member planted there
R8=$(newrun linknew); ln -s "$T/victim8" "$R8/refs.before.new"
out=$($DA review apply "$R8" 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -e "$T/victim8" ] && [ -L "$R8/refs.before.new" ] && [ -f "$R8/applied" ] && [ ! -L "$R8/applied" ]; } \
  && ok "a refs.before.new link is irrelevant to private authority and its target is untouched" || no "link refs.before.new: rc=$rc $out"
$DA local verify "$R8" >/dev/null 2>&1 && ok "and verify still accepts the run" || no "verify after apply"
R9=$(newrun linkapplied); ln -s "$T/victim9" "$R9/applied"
out=$($DA review apply "$R9" 2>&1); rc=$?
{ [ $rc != 0 ] && [ ! -e "$T/victim9" ] && ! git -C "$A" rev-parse -q --verify agent/linkapplied >/dev/null && grep -q "applied" <<<"$out"; } \
  && ok "an applied that is a (dangling) link refuses the apply before any branch is made" || no "link applied: rc=$rc $out"
# a patch file name with a space in it (a member names its files) is one patch, not two words
R10=$(newrun spacey); mv "$R10"/out/patches/0001-*.patch "$R10/out/patches/0001-has a space.patch"; mv "$R10"/out/patches/0002-*.patch "$R10/out/patches/0002-it's  here.patch"
out=$($DA review apply "$R10" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/spacey")" = 2 ] && echo "$out" | grep -q "applied 2 patch(es)"; } && ok "patch files whose names hold spaces are applied, as two patches" || no "spacey names: rc=$rc $out"
# --- review prune is gone (qargi branch prune replaces it): the verb and the --yes option are unknown, and no branch is touched
git -C "$A" branch agent/merged-dev develop
h1=$(heads)
out=$($DA review prune 2>&1); rc=$?
[ $rc != 0 ] && [ "$(heads)" = "$h1" ] && ok "review prune is not a verb any more (usage, nothing changes)" || no "review prune: rc=$rc $out"
out=$($DA review prune --yes 2>&1); rc=$?
[ $rc != 0 ] && [ "$(heads)" = "$h1" ] && ok "and --yes deletes nothing" || no "review prune --yes: rc=$rc $out"
out=$($DA review apply --yes "$T/nosuchrun" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "unknown option --yes" <<<"$out" && ok "review apply has no --yes" || no "review apply --yes: rc=$rc $out"
# --- review apply --from-saved ID: the copy a passing verify saved, for a run whose directory is gone (a reboot that emptied a tmpfs)
RS=$(newrun saved1); IS=$(basename "$RS"); SS=$T/s/runs/$IS
$DA local verify "$RS" >/dev/null 2>&1 && [ -d "$SS/out/patches" ] || no "(setup) verify saved no copy of $RS"
out=$($DA review apply --from-saved "$IS" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "still exists" <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/saved1 >/dev/null && ok "--from-saved is refused while the run directory exists (apply that)" || no "from-saved, dir there: rc=$rc $out"
rm -rf "$RS"
for bad in "--from-saved" "--from-saved ../x" "--from-saved $IS $RS"; do
  # shellcheck disable=SC2086
  out=$($DA review apply $bad 2>&1); rc=$?; [ $rc = 2 ] && ok "review apply $bad is a usage error" || no "usage '$bad': rc=$rc $out"
done
out=$($DA review apply --from-saved qargi.nosuch 2>&1); rc=$?
[ $rc != 0 ] && grep -q "no saved copy" <<<"$out" && ok "an id with no saved copy is refused" || no "no copy: rc=$rc $out"
out=$($DA review apply --from-saved "$IS" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/saved1")" = 2 ] && grep -q "applied 2 patch(es)" <<<"$out" && read -r ab at _ < "$SS/applied" \
  && [ "$ab" = agent/saved1 ] && [ "$at" = "$(git -C "$A" rev-parse agent/saved1)" ] && grep -q "^local refs/heads/agent/saved1 " "$SS/refs.before"; } \
  && ok "--from-saved applies the saved series on agent/<slug> at the run's base and records it in the saved copy" || no "from-saved apply: rc=$rc $out"
# the saved copy keeps the run's task block, so the SCOPE it recorded is still the limit when the run directory is gone
printf 'Touch the names only.\n' > "$T/task-saved.txt"
NR_ARGS=(--task-file "$T/task-saved.txt" --done true --scope internal/); RT=$(newrun savedscope); NR_ARGS=(); IT=$(basename "$RT"); ST=$T/s/runs/$IT
out=$($DA review check "$RT/out" 2>&1); [ $? = 1 ] && grep -q "outside SCOPE (internal/)" <<<"$out" || no "(setup) the series does not break SCOPE: $out"
$DA local verify "$RT" >/dev/null 2>&1
[ -f "$ST/task.md" ] && grep -q '^SCOPE: internal/$' "$ST/task.md" && ok "the saved copy of a run holds its task block (task.md)" || no "saved copy has no task.md: $(ls "$ST" 2>&1)"
rm -rf "$RT"
out=$($DA review apply --from-saved "$IT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "outside SCOPE" <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/savedscope >/dev/null && ok "--from-saved applies nothing that breaks the SCOPE of the run's task block" || no "from-saved scope: rc=$rc $out"
out=$($DA review apply --from-saved "$IS" --branch agent/again 2>&1); rc=$?
[ $rc != 0 ] && grep -q "applied already" <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/again >/dev/null && ok "and refuses to apply it twice" || no "from-saved twice: rc=$rc $out"
# the saved copy of a run with a lifecycle record that is not the current verified one (its attempt marker names another save), the run directory gone: --from-saved
# and verify --saved name the run, the path they looked for and the next command, after the lifecycle's reason. They ended with that reason alone
nl=0
for v in "review apply --from-saved" "local verify --saved"; do
  nl=$((nl + 1)); RL=$(newrun "nocurrent$nl"); IL=${RL##*/}
  $DA local verify "$RL" >/dev/null 2>&1 && [ -f "$T/s/runs/$IL/attempt" ] || no "(setup) the verify of $RL saved no copy with an attempt marker"
  sed -i 's/ [0-9a-f]\{32\}$/ ffffffffffffffffffffffffffffffff/' "$T/s/runs/$IL/attempt"; rm -rf "$RL"
  # shellcheck disable=SC2086
  out=$($DA $v "$IL" 2>&1); rc=$?
  { [ $rc = 3 ] && grep -q "^qargi: .*/$IL has no current verified saved copy: looked for .*/runs/$IL, and the run directory is gone, so it cannot be verified again" <<<"$out" \
    && grep -q "Next: qargi local list shows what is left of it; qargi local clean .*/$IL --discard drops it$" <<<"$out" && ! git -C "$A" rev-parse -q --verify "agent/nocurrent$nl" >/dev/null; } \
    && ok "$v of a run whose saved copy is not the current verified one names the run, the path looked for and the next command" || no "$v, no current saved copy: rc=$rc $out"
done
# and so do they when the saved copy itself is gone (runs/ID removed): the lifecycle is asked before the refusal for a missing copy, which said only that local verify
# saves one
for v in "review apply --from-saved" "local verify --saved"; do
  nl=$((nl + 1)); RL=$(newrun "nocurrent$nl"); IL=${RL##*/}
  $DA local verify "$RL" >/dev/null 2>&1 && [ -d "$T/s/runs/$IL" ] || no "(setup) the verify of $RL saved no copy"
  rm -rf "$T/s/runs/$IL" "$RL"
  # shellcheck disable=SC2086
  out=$($DA $v "$IL" 2>&1); rc=$?
  { [ $rc = 3 ] && grep -q "^qargi: .*/$IL has no current verified saved copy: looked for .*/runs/$IL, and the run directory is gone, so it cannot be verified again" <<<"$out" \
    && grep -q "Next: qargi local list shows what is left of it; qargi local clean .*/$IL --discard drops it$" <<<"$out" && ! grep -q "local verify saves one when a run passes" <<<"$out"; } \
    && ok "$v of a run whose saved copy is gone names the run, the path looked for and the next command" || no "$v, saved copy gone: rc=$rc $out"
done
RS2=$(newrun saved2); IS2=$(basename "$RS2"); $DA local verify "$RS2" >/dev/null 2>&1; rm -rf "$RS2"
git -C "$A" tag hand-made-during-run develop
out=$($DA review apply --from-saved "$IS2" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "REFS CHANGED" <<<"$out" && grep -q "hand-made-during-run" <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/saved2 >/dev/null \
  && ok "--from-saved runs local verify on the saved snapshot: refs changed since refuses" || no "from-saved, refs changed: rc=$rc $out"
git -C "$A" tag -d hand-made-during-run >/dev/null
RS3=$(newrun saved3); IS3=$(basename "$RS3"); $DA local verify "$RS3" >/dev/null 2>&1; rm -rf "$RS3"; sed -i 's/^ a$/ zzz/' "$T/s/runs/$IS3"/out/patches/0002-*.patch
rm -f "$T/s/runs/$IS3/out/manifest.json"
out=$($DA review apply --from-saved "$IS3" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "review check refuses" <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/saved3 >/dev/null && ok "--from-saved runs review check on the saved OUT" || no "from-saved, check: rc=$rc $out"
# a repeat verify of a run without a lifecycle record, killed with SIGKILL (its whole process group, so no rollback runs) as it publishes the new saved copy.
# The exchange of the staged copy with runs/ID is one step: killed after it, runs/ID holds the new copy whole. Where the file system cannot exchange two
# directories the previous copy is renamed aside (runs/.retired.ID.*) and the new one into place: killed between the two, the next verify, or review apply
# --from-saved once the run directory is gone, puts the previous copy back. Both copies were left under temporary names and --from-saved found no saved copy.
cat > "$T/save-kill.sh" <<'S'
python3() {
  if [ "${FUNCNAME[1]:-}" = dir_exchange ] && [ -n "${SAVE_NOX:-}" ]; then return 3; fi
  if [ "${FUNCNAME[1]:-}" = dir_exchange ] && [ -n "${SAVE_KILL:-}" ]; then command python3 "$@"; : > "$SAVE_KILL"; kill -KILL 0; fi
  command python3 "$@"
}
mv() {
  if [ "${FUNCNAME[1]:-}" = save_run ] && [ -n "${SAVE_NOX:-}" ] && [ -n "${SAVE_KILL:-}" ] && [[ ${3:-} == */runs/.save.* && ${4:-} == */runs/qargi.?????? ]]; then
    : > "$SAVE_KILL"; kill -KILL 0
  fi
  command mv "$@"
}
S
savekill() { # RUN [NOX]: a repeat verify of RUN killed as it publishes its saved copy (NOX set: on a file system that cannot exchange two directories); 0 when the hook fired
  rm -f "$T/save-fired"; SAVE_NOX=${2:-} SAVE_KILL=$T/save-fired BASH_ENV=$T/save-kill.sh setsid -w "$DA" local verify "$1" >/dev/null 2>&1; [ -e "$T/save-fired" ]
}
aside() { find "$T/s/runs" -maxdepth 1 -name ".retired.$1.*" | wc -l; }
RK=$(newrun skillx); IK=${RK##*/}; SK=$T/s/runs/$IK; unlife "$RK"
$DA local verify "$RK" >/dev/null 2>&1 && [ -f "$SK/refs.before" ] || no "(setup) the first verify of $RK saved no copy"
savekill "$RK"; fired=$?
{ [ $fired = 0 ] && [ -d "$SK/out/patches" ] && [ -f "$SK/refs.before" ] && [ -f "$SK/verified" ] && [ "$(aside "$IK")" = 0 ]; } \
  && ok "a repeat verify killed right after the exchange of its saved copy leaves the new copy whole at runs/ID" || no "killed after the exchange (fired: $fired): $(ls -A "$T/s/runs" | tr '\n' ' ')"
rm -rf "$RK"; out=$($DA review apply --from-saved "$IK" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "applied 2 patch(es)" <<<"$out" && [ "$(git -C "$A" rev-list --count "$dev..agent/skillx")" = 2 ] && [ -f "$SK/applied" ]; } \
  && ok "and review apply --from-saved applies it" || no "from-saved after the exchange kill: rc=$rc $out"
RN=$(newrun skilln); IN=${RN##*/}; SN=$T/s/runs/$IN; unlife "$RN"
$DA local verify "$RN" >/dev/null 2>&1 && [ -f "$SN/refs.before" ] || no "(setup) the first verify of $RN saved no copy"
svtree() { (cd "$1" && find . -printf '%p %y %m %s %l\n' | LC_ALL=C sort && find . -type f -exec sha256sum {} + | LC_ALL=C sort); }
sv0=$(svtree "$SN")
savekill "$RN" 1; fired=$?
{ [ $fired = 0 ] && [ ! -e "$SN" ] && [ "$(aside "$IN")" = 1 ] && [ "$(svtree "$(find "$T/s/runs" -maxdepth 1 -name ".retired.$IN.*")")" = "$sv0" ]; } \
  && ok "(no exchange) a repeat verify killed between its two renames leaves the previous copy whole, aside" || no "killed between the renames (fired: $fired): $(ls -A "$T/s/runs" | tr '\n' ' ')"
out=$($DA local verify "$RN" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "put back the saved copy of $IN" <<<"$out" && [ -d "$SN/out/patches" ] && [ -f "$SN/refs.before" ] && [ "$(aside "$IN")" = 0 ]; } \
  && ok "the next verify puts the previous copy back, then saves again" || no "verify after the kill: rc=$rc $out; $(ls -A "$T/s/runs" | tr '\n' ' ')"
sv1=$(svtree "$SN/out"); vf1=$(sha256sum < "$SN/verified"); savekill "$RN" 1 || no "(setup) the second kill between the renames did not fire"
rm -rf "$RN"; out=$($DA review apply --from-saved "$IN" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "put back the saved copy of $IN" <<<"$out" && grep -q "applied 2 patch(es)" <<<"$out" && [ "$(git -C "$A" rev-list --count "$dev..agent/skilln")" = 2 ] \
  && [ "$(aside "$IN")" = 0 ] && [ "$(svtree "$SN/out")" = "$sv1" ] && [ "$(sha256sum < "$SN/verified")" = "$vf1" ]; } \
  && ok "review apply --from-saved of a run whose save was killed between its renames puts the whole previous copy back and applies it" || no "from-saved after the kill: rc=$rc $out; $(ls -A "$T/s/runs" | tr '\n' ' ')"
# what a save renames is synced, so a crash after it does not lose it: the exchange syncs runs/ and the two directories it swapped (dir_exchange), the two renames
# where the file system cannot exchange sync runs/ (save_run), and a copy put back syncs runs/ (saved_recover). The hook logs each sync with the function that
# asked for it; none of them synced
cat > "$T/sync-log.sh" <<'S'
sync() { printf '%s %s\n' "${FUNCNAME[2]:-}" "$*" >> "$SYNC_LOG"; command sync "$@"; }
S
cat "$T/save-kill.sh" "$T/sync-log.sh" > "$T/nox-sync.sh"
synced() { rm -f "$T/sync.log"; SYNC_LOG=$T/sync.log BASH_ENV=$T/$1 "$DA" "${@:2}" 2>&1; }   # HOOK VERB...: the verb with its syncs logged in $T/sync.log
RY=$(newrun synced); IY=${RY##*/}; unlife "$RY"   # a run an older qargi made: no lifecycle record, no attempt state
$DA local verify "$RY" >/dev/null 2>&1 && [ -f "$T/s/runs/$IY/refs.before" ] || no "(setup) the first verify of $RY saved no copy"
out=$(synced sync-log.sh local verify "$RY"); rc=$?
{ [ $rc = 0 ] && grep -qE "^dir_exchange -- [^ ]+/runs/\.save\.$IY\.[^ ]+ [^ ]+/runs [^ ]+/runs/$IY [^ ]+/runs$" "$T/sync.log"; } \
  && ok "a repeat verify syncs runs/ and the two directories its exchange swapped" || no "sync of the exchange: rc=$rc $out; log: $(cat "$T/sync.log" 2>&1)"
out=$(SAVE_NOX=1 synced nox-sync.sh local verify "$RY"); rc=$?
{ [ $rc = 0 ] && grep -qE "^save_run -- [^ ]+/runs/$IY [^ ]+/runs$" "$T/sync.log"; } \
  && ok "(no exchange) a repeat verify syncs runs/ after its two renames" || no "sync of the renames: rc=$rc $out; log: $(cat "$T/sync.log" 2>&1)"
savekill "$RY" 1 || no "(setup) the kill of $RY between the renames did not fire"
out=$(synced sync-log.sh local verify "$RY"); rc=$?
{ [ $rc = 0 ] && grep -q "put back the saved copy of $IY" <<<"$out" && grep -qE "^saved_recover -- [^ ]+/runs/$IY [^ ]+/runs$" "$T/sync.log"; } \
  && ok "a copy put back is synced" || no "sync of the copy put back: rc=$rc $out; log: $(cat "$T/sync.log" 2>&1)"
# local clean of a run whose save was killed between its renames puts the previous copy back first, as verify and review apply --from-saved do: the clean then
# sees the saved copy, refuses as for any saved work never applied and keeps it, and --discard removes it with the record. It said that nothing of the run was
# saved and left the copy aside, where clean --orphans removes it once the run is cleaned
savekill "$RY" 1 || no "(setup) the second kill of $RY between the renames did not fire"
[ "$(aside "$IY")" = 1 ] || no "(setup) no copy of $IY aside: $(ls -A "$T/s/runs" | tr '\n' ' ')"
rm -rf "$RY"; out=$($DA local clean "$RY" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "put back the saved copy of $IY" <<<"$out" && grep -q "never applied" <<<"$out" && grep -q "from-saved $IY" <<<"$out" \
  && [ -d "$T/s/runs/$IY/out/patches" ] && [ "$(aside "$IY")" = 0 ]; } \
  && ok "local clean of a run whose save was cut off puts the copy back first, and keeps it as saved work never applied" || no "clean after the kill: rc=$rc $out; $(ls -A "$T/s/runs" | tr '\n' ' ')"
out=$($DA local clean "$RY" --discard 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -e "$T/s/runs/$IY" ] && [ "$(aside "$IY")" = 0 ]; } \
  && ok "and --discard removes it with the record, leaving nothing aside" || no "discard after the kill: rc=$rc $out; $(ls -A "$T/s/runs" | tr '\n' ' ')"
# local clean of a run without a lifecycle record removes its saved copy whole when OUT held a read-only directory and read-only files (the copy keeps their modes),
# its directory there or gone: it gives write permission back to what is in the copy and to nothing outside it (OUT holds a link to a read-only directory of the
# lead's, which stays as it was). It stopped at the read-only directory, left part of the copy and recorded the run cleaned all the same
mkdir -p "$T/ro-out"; echo keep > "$T/ro-out/f"; chmod 444 "$T/ro-out/f"; chmod 555 "$T/ro-out"
rocopy() { # SLUG -> a run an older qargi made and verified, whose saved copy holds OUT/patches of mode 0555, patches of mode 0444 and a link to $T/ro-out; its own OUT writable again
  local r id
  r=$(newrun "$1") && id=${r##*/} && unlife "$r" || return 1
  ln -s "$T/ro-out" "$r/out/link-ro"; chmod 444 "$r"/out/patches/*.patch; chmod 555 "$r/out/patches"
  $DA local verify "$r" >/dev/null 2>&1 && [ "$(stat -c %a "$T/s/runs/$id/out/patches")" = 555 ] || return 1
  chmod -R u+w "$r/out"   # follows no link: $T/ro-out stays read-only
  echo "$r"
}
romodes() { [ "$(stat -c %a "$T/ro-out")" = 555 ] && [ "$(stat -c %a "$T/ro-out/f")" = 444 ] && [ "$(cat "$T/ro-out/f")" = keep ]; }
for gone in '' 1; do
  RO=$(rocopy "rocopy$gone"); IO=${RO##*/}
  [ -n "$RO" ] || no "(setup) the read-only saved copy of rocopy$gone"
  [ -z "$gone" ] || rm -rf "$RO"
  # a backup the lead took of a patch of the copy as a hard link: the same file, which must keep its mode 0444 (write permission is given to the directories only)
  rm -f "$T/ro-backup$gone"; ln "$(find "$T/s/runs/$IO/out/patches" -name '*.patch' | head -1)" "$T/ro-backup$gone" || no "(setup) the hard link to a patch of the copy of rocopy$gone"
  out=$($DA local clean "$RO" --discard 2>&1); rc=$?
  { [ -n "$RO" ] && [ $rc = 0 ] && [ ! -e "$RO" ] && [ ! -e "$T/s/runs/$IO" ] && romodes && [ "$(stat -c %a "$T/ro-backup$gone")" = 444 ]; } \
    && ok "local clean --discard of a run without a lifecycle record$([ -z "$gone" ] || echo ', its directory gone,') removes its read-only saved copy whole and touches nothing outside it, a hard link to one of its files included" \
    || no "read-only saved copy (gone '$gone'): rc=$rc $out; left: $(find "$T/s/runs/$IO" 2>&1 | head -5 | tr '\n' ' '); outside: $(stat -c %a "$T/ro-out" "$T/ro-out/f" "$T/ro-backup$gone" 2>&1 | tr '\n' ' ')"
done
chmod -R u+w "$T/ro-out"; rm -f "$T/ro-backup" "$T/ro-backup1"
# a saved copy with a mount point in it (a file system mounted on a directory of the copy, in a mount namespace of its own) is refused whole: nothing below the
# mount point has its mode changed, and the copy and the record stay. chmod -R went into the mounted file system first
RO=$(rocopy rocopymnt); IO=${RO##*/}; SO=$T/s/runs/$IO; mkdir -p "$SO/out/mnt"
mnt=$(unshare -rm bash -c 'mount -t tmpfs none "$1/out/mnt" || exit 9; mkdir "$1/out/mnt/d"; echo m > "$1/out/mnt/d/f"; chmod 444 "$1/out/mnt/d/f"; chmod 555 "$1/out/mnt/d"
  "$2" local clean "$3" --discard > "$4.first" 2>&1; echo "first=$?"; t=$(sed -n "s/^plan token: \([0-9a-f]*\) .*/\1/p" "$4.first")
  "$2" local clean "$3" --discard --plan "$t" --approved "drop it" > "$4" 2>&1; echo "rc=$?"; stat -c %a "$1/out/mnt/d" "$1/out/mnt/d/f"' _ "$SO" "$DA" "$RO" "$T/mntclean" 2>&1); urc=$?
if [ "$urc" != 0 ] || ! grep -q '^rc=' <<<"$mnt"; then ok "(no mount namespace for this user on this host: the clean of a copy with a mount point in it is not checked here)"
else
  { grep -qx 'first=1' <<<"$mnt" && grep -q "generations/saved/mnt is on another file system" "$T/mntclean.first" && grep -q "clean-archive-failed" "$T/mntclean.first"; } \
    && ok "a saved copy with a mount point in it cannot be archived, so the discard is refused with a plan" || no "archive of a saved copy with a mount point: $mnt $(cat "$T/mntclean.first")"
  { grep -qx 'rc=1' <<<"$mnt" && grep -q "could not remove its saved copy $SO completely" "$T/mntclean" && [ "$(sed -n 3,4p <<<"$mnt" | tr '\n' ' ')" = "555 444 " ] \
    && [ -d "$SO/out/mnt" ] && [ "$(jq -r --arg r "$(readlink -m "$RO")" 'select(.run == $r) | .cleaned // "no"' "$T/s/local-runs.jsonl")" = no ]; } \
    && ok "with the token and the words local clean still refuses to remove a saved copy with a mount point in it, and changes no mode below the mount point" || no "saved copy with a mount point: $mnt $(cat "$T/mntclean")"
fi
$DA local clean "$RO" --discard >/dev/null 2>&1 || no "(teardown) the clean of $RO once the mount is gone"
fi

if part author; then
# --- the author of the applied commits: the lead's (answer git.author, else the repository's identity), the member's with review.keep_author or with no identity
authors() { git -C "$A" log --format='%an <%ae>' "$dev..$1" | sort -u; }
# default: no git.author, so the repository's user.name and user.email; the committer, the dates and the message are the patch's; the member is in the journal
R20=$(newrun auth1); ad1=$(git -C "$R20/clone" log -1 --format=%aI HEAD~1)
out=$($DA review apply "$R20" 2>&1); rc=$?
auth1_tip=$(git -C "$A" rev-parse -q --verify agent/auth1)   # applied before git.author is set: the history that must not be rewritten below
{ [ $rc = 0 ] && [ "$(authors agent/auth1)" = "lead <lead@example.net>" ] && [ "$(git -C "$A" log --format=%cn "$dev..agent/auth1" | sort -u)" = lead ] \
  && [ "$(git -C "$A" log --reverse --format=%aI "$dev..agent/auth1" | head -1)" = "$ad1" ] && [ "$(git -C "$A" log -1 --format=%B agent/auth1 | grep -c .)" = 2 ]; } \
  && ok "apply resets the author to the repository's identity (no git.author), keeps the committer, the dates and the message" || no "default reset: rc=$rc $(authors agent/auth1) $out"
grep -q "^author reset to lead <lead@example.net> (the repository's user.name and user.email; no answer git.author); member author recorded in the ref journal: agent <agent@example.invalid>$" <<<"$out" \
  && ok "and says so in its output" || no "reset line: $out"
jq -e -s 'map(select(.verb == "review:apply" and .ref == "refs/heads/agent/auth1")) | length == 1 and (.[0].why | contains("agent <agent@example.invalid>"))' "$T/s/ref-journal.jsonl" >/dev/null \
  && grep -q '"verb":"review:apply".*agent <agent@example.invalid>' "$T/s/audit.log" && ok "the member's author is in the ref journal and the audit log, and not in the commit" || no "journal: $(tail -2 "$T/s/ref-journal.jsonl")"
[ -z "$(git -C "$A" log --format=%B "$dev..agent/auth1" | grep -i 'agent@example.invalid\|co-authored\|signed-off')" ] && ok "no trailer or member name in the commit messages" || no "trailers"
# a commit.cleanup=strip in the repository does not drop the message lines that start with #: the amend that resets the author keeps the message as it is
R26=$(newrun hashmsg)
( cd "$R26/clone" || exit 1; export GIT_AUTHOR_NAME=agent GIT_AUTHOR_EMAIL=agent@example.invalid GIT_COMMITTER_NAME=agent GIT_COMMITTER_EMAIL=agent@example.invalid
  echo d >> internal/a.go; git add -A; git commit -q -m "keep the heading" -m "# Heading line stays
plain line stays"
  BASE=$(git rev-parse origin/develop); rm -f "$R26"/out/patches/*; git format-patch -q -o "$R26/out/patches" "$BASE..HEAD"; manifest "$R26/out" )
git -C "$A" config commit.cleanup strip
out=$($DA review apply "$R26" 2>&1); rc=$?
git -C "$A" config --unset commit.cleanup
{ [ $rc = 0 ] && [ "$(authors agent/hashmsg)" = "lead <lead@example.net>" ] && git -C "$A" log -1 --format=%B agent/hashmsg | grep -qx '# Heading line stays'; } \
  && ok "the author reset keeps a message line that starts with # (commit.cleanup=strip in the repository)" || no "cleanup: rc=$rc $(git -C "$A" log -1 --format=%B agent/hashmsg 2>&1) $out"
# an identity read from the repository is checked as git.author is: no < > or control character
for bad in 'Evil <evil@example.com>' $'Ab\tcd'; do
  git -C "$A" config user.name "$bad"
  R27=$(newrun badid)
  out=$($DA review apply "$R27" 2>&1); rc=$?
  { [ $rc != 0 ] && grep -q "user.name and user.email .* are not a plain 'Name <email>'" <<<"$out" && grep -q "nothing was applied" <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/badid >/dev/null && [ "$(git -C "$A" worktree list | wc -l)" = 1 ]; } \
    && ok "a repository user.name that is not a plain name is refused before anything is applied" || no "bad identity: rc=$rc $out"
  $DA local clean "$R27" --discard >/dev/null 2>&1 || rm -rf "$R27"
done
git -C "$A" config user.name lead
# git.author set with project set: it wins over the repository's identity
jq '.git.author = "Example Author <author@example.com>"' "$AF0" > "$AF"   # (project set stores it the same way; tests/test_project.sh covers the verb)
R21=$(newrun auth2)
out=$($DA review apply "$R21" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(authors agent/auth2)" = "Example Author <author@example.com>" ] && [ "$(git -C "$A" log --format=%cn "$dev..agent/auth2" | sort -u)" = lead ] \
  && grep -q "^author reset to Example Author <author@example.com> (answer git.author); member author recorded in the ref journal: agent <agent@example.invalid>$" <<<"$out"; } \
  && ok "the answer git.author is the author of the applied commits, the committer stays the repository's" || no "git.author: rc=$rc $(authors agent/auth2) $out"
[ "$(git -C "$A" rev-parse agent/auth1)" = "$auth1_tip" ] && [ "$(authors agent/auth1)" = "lead <lead@example.net>" ] && ok "history applied before is not rewritten" || no "old history rewritten"
# the answers are the run's own (the lead's registry holds the copy taken at prepare): an answer changed after prepare, or a decoy project file for the same
# repository, changes neither the author nor keep_author of this run
R25=$(newrun decoy)
jq '.git.author = "Evil Author <evil@example.com>" | .review.keep_author = true' "$AF" > "$T/c/projects/aaa.json"
jq '.git.author = "Late Author <late@example.com>"' "$AF" > "$T/af.late" && mv "$T/af.late" "$AF"
out=$($DA review apply "$R25" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(authors agent/decoy)" = "Example Author <author@example.com>" ] && grep -q "^author reset to Example Author <author@example.com> (answer git.author)" <<<"$out"; } \
  && ok "a decoy projects/aaa.json and a later change of git.author do not change the author a prepared run gets" || no "decoy author: rc=$rc $(authors agent/decoy) $out"
rm -f "$T/c/projects/aaa.json"; jq '.git.author = "Example Author <author@example.com>"' "$AF0" > "$AF"
# --from-saved uses the same rule
RS4=$(newrun savedauth); IS4=$(basename "$RS4"); $DA local verify "$RS4" >/dev/null 2>&1; rm -rf "$RS4"
out=$($DA review apply --from-saved "$IS4" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(authors agent/savedauth)" = "Example Author <author@example.com>" ] && grep -q "^author reset to Example Author <author@example.com> (answer git.author)" <<<"$out"; } \
  && ok "--from-saved resets the author the same way" || no "from-saved author: rc=$rc $(authors agent/savedauth) $out"
# review.keep_author true: the member's author stays and the output says so
jq '.review.keep_author = true' "$AF" > "$AF.new" && mv "$AF.new" "$AF"
R22=$(newrun keep)
out=$($DA review apply "$R22" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(authors agent/keep)" = "agent <agent@example.invalid>" ] && grep -q "^author kept as the member's (answer review.keep_author): agent <agent@example.invalid>$" <<<"$out"; } \
  && ok "review.keep_author true keeps the member's author and says so" || no "keep_author: rc=$rc $(authors agent/keep) $out"
RS5=$(newrun savedkeep); IS5=$(basename "$RS5"); $DA local verify "$RS5" >/dev/null 2>&1; rm -rf "$RS5"
out=$($DA review apply --from-saved "$IS5" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(authors agent/savedkeep)" = "agent <agent@example.invalid>" ]; } && ok "--from-saved keeps the member's author with review.keep_author" || no "from-saved keep: rc=$rc $out"
cp "$AF0" "$AF"
# neither git.author nor a repository identity: the member's author stays, and the output says so
git -C "$A" config --unset user.name; git -C "$A" config --unset user.email
R23=$(newrun noid)
out=$($DA review apply "$R23" 2>&1); rc=$?
git -C "$A" config user.name lead; git -C "$A" config user.email lead@example.net
{ [ $rc = 0 ] && [ "$(authors agent/noid)" = "agent <agent@example.invalid>" ] && grep -q "^author kept as the member's (no answer git.author and no user.name and user.email in the repository): agent <agent@example.invalid>$" <<<"$out"; } \
  && ok "with no git.author and no repository identity the member's author stays and the output says so" || no "no identity: rc=$rc $(authors agent/noid) $out"
# a hand-edited answers file that breaks the answers is refused before anything is applied
for bad in '.git={author:"no email"}' '.git={author:3}' '.review={keep_author:"yes"}' '.review=5'; do
  jq "$bad" "$AF0" > "$AF"; R24=$(newrun badans)
  out=$($DA review apply "$R24" 2>&1); rc=$?
  { [ $rc != 0 ] && grep -q "nothing was applied" <<<"$out" && ! git -C "$A" rev-parse -q --verify agent/badans >/dev/null && [ "$(git -C "$A" worktree list | wc -l)" = 1 ]; } \
    && ok "answers $bad are refused before anything is applied" || no "bad answers $bad: rc=$rc $out"
  $DA local clean "$R24" --discard >/dev/null 2>&1 || rm -rf "$R24"
done
cp "$AF0" "$AF"
fi

if part scrub; then
# --- the declared take-in scrub: review.scrub (a command run in a temporary checkout of the applied series, with the range in QARGI_SCRUB_BASE and
# QARGI_SCRUB_TIP) and review.trailer_policy reject; both are the run's own copy (taken at prepare); no answer, no change
refs_all() { git -C "$A" for-each-ref --format='%(refname) %(objectname)'; git -C "$A" worktree list; find "$T/s" -maxdepth 1 -name 'scrub-wt.*' | wc -l; }
scrubs() { grep -c '^scrub:' <<<"$1" || true; }
R30=$(newrun noscrub); out=$($DA review check "$R30/out" 2>&1); rc=$?
{ [ $rc = 0 ] && ! grep -q '^scrub:' <<<"$out"; } && ok "no review.scrub and no trailer policy: nothing more is checked or printed" || no "no scrub: rc=$rc $out"
R31=$(newrun scrubnone)
# the answer is taken at prepare: this one is set before, a different one after is not believed
SC='test "$QARGI_SCRUB_BASE" = "'$dev'" && test "$(git rev-list --count "$QARGI_SCRUB_BASE..$QARGI_SCRUB_TIP")" = 2 && test "$(git rev-parse HEAD)" = "$QARGI_SCRUB_TIP" && test "$(wc -l < internal/a.go)" = 2 && test "$(git -C "'$A'" rev-parse -q --verify refs/heads/agent/scrubok || echo none)" = none'
jq --arg c "$SC" '.review.scrub = $c' "$AF0" > "$AF.new" && mv "$AF.new" "$AF"
R32=$(newrun scrubok); r0=$(refs_all)
setans '.review.scrub = "echo late scrub; exit 1"'
out=$($DA review check "$R32/out" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(scrubs "$out")" = 1 ] && grep -qx 'scrub: ok' <<<"$out"; } && ok "review.scrub runs in a checkout at the applied series with the range in its environment, and passes: scrub: ok" || no "scrub ok: rc=$rc $out"
out=$($DA review check "$R32" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out"; } && ok "the scrub runs when the run directory is given instead of OUT" || no "scrub run dir: rc=$rc $out"
# a series directory whose path holds pattern characters is a literal path, not a pattern: the take-in scrub still runs for it
# (compgen -G "$SOUT/patches/*.patch" took "[sq]*odd" for a pattern, found no patch and skipped the scrub without a word; the check read the patches the same way)
setans '.review.scrub = "echo odd scrub ran; exit 1"'
PAT="$T/scr/[sq]*odd"; mkdir -p "$PAT"; NR_ARGS=(--scratch "$PAT"); R32P=$(newrun scrubpat); NR_ARGS=()
case $R32P in "$PAT"/*) true;; *) no "(setup) the run is not under the pattern directory: $R32P";; esac
out=$($DA review check "$R32P/out" 2>&1); rc=$?
{ [ $rc = 1 ] && [ "$(scrubs "$out")" = 1 ] && grep -qx 'scrub: FAIL odd scrub ran' <<<"$out" && ! grep -q 'no patches' <<<"$out"; } \
  && ok "the scrub runs for a series under a path with pattern characters ([sq]*odd)" || no "scrub in a pattern path: rc=$rc $out"
$DA local clean "$R32P" --discard >/dev/null 2>&1 || rm -rf "$R32P"
[ "$(refs_all)" = "$r0" ] && [ -z "$(git -C "$A" tag)" ] && ok "no ref, worktree or temporary directory is left behind" || no "left behind: $(refs_all)"
# a run that was checked and never applied leaves the scrub record of review check; local clean removes the run and that record with it
sok="$T/s/scrub_ok/${R32##*/}"
[ -f "$sok" ] && ok "a passing scrub leaves its record for the run (scrub_ok/RUN-ID)" || no "no scrub record: $(ls -la "$T/s/scrub_ok" 2>&1)"
out=$($DA local clean "$R32" --discard 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -e "$R32" ] && [ ! -e "$sok" ]; } && ok "local clean removes the scrub record of a run that was checked and never applied" || no "clean scrub record: rc=$rc $out; record: $(ls "$sok" 2>&1)"
# the registry's copy, not the stored file, decides: a run prepared with no scrub is not scrubbed by a later answer
out=$($DA review check "$R31/out" 2>&1); rc=$?
{ [ $rc = 0 ] && ! grep -q '^scrub:' <<<"$out"; } && ok "an answer set after prepare does not change the scrub of a run already out" || no "late answer: rc=$rc $out"
# a failing scrub: one FAIL line with its first lines, the check fails
setans '.review.scrub = "echo found a stray debug line; echo second; echo third; echo fourth; exit 3"'
R33=$(newrun scrubfail); r0=$(refs_all)
out=$($DA review check "$R33/out" 2>&1); rc=$?
{ [ $rc = 1 ] && [ "$(scrubs "$out")" = 1 ] && grep -qx 'scrub: FAIL found a stray debug line | second | third' <<<"$out" && grep -q '^0 fail' <<<"$out"; } \
  && ok "a failing scrub prints one 'scrub: FAIL' line with its first lines and fails the check" || no "scrub fail: rc=$rc $out"
[ "$(refs_all)" = "$r0" ] && ok "a failing scrub leaves nothing behind either" || no "left behind after fail: $(refs_all)"
setans '.review.scrub = "exit 4"'; R34=$(newrun scrubsilent)
out=$($DA review check "$R34/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -qx 'scrub: FAIL exit 4, no output' <<<"$out"; } && ok "a failing scrub with no output still says why" || no "silent scrub: rc=$rc $out"
# a list of words is run without a shell; the range is in the environment
# (each word its own argument: the command must leave its mark, since words joined into one that holds a '=' were taken by env for an assignment, nothing
# ran and the scrub passed; and a list command that fails must fail the scrub)
MK3=$T/scrub-list-ran; rm -f "$MK3"
jq --arg m "$MK3" '.review.scrub = ["sh", "-c", "test -n \"$QARGI_SCRUB_BASE\" && test -n \"$QARGI_SCRUB_TIP\" && test \"$0\" = \"a b\" && touch \"$1\"", "a b", $m]' "$AF0" > "$AF.new" && mv "$AF.new" "$AF"
R35=$(newrun scrublist)
out=$($DA review check "$R35/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out" && [ -e "$MK3" ]; } && ok "review.scrub as a list of words runs too, each word its own argument" || no "scrub list: rc=$rc $out; ran: $([ -e "$MK3" ] && echo yes || echo no)"
setans '.review.scrub = ["sh", "-c", "test a = b"]'; R35F=$(newrun scrublistfail)
out=$($DA review check "$R35F/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -qx 'scrub: FAIL exit 1, no output' <<<"$out"; } && ok "and a list command that fails fails the scrub" || no "scrub list fail: rc=$rc $out"
$DA local clean "$R35F" --discard >/dev/null 2>&1 || rm -rf "$R35F"
# under load bash can lose the status of a process substitution that ends early, and a wait for it then fails ("not a child of this shell"). The fixture
# is a shell in which that status is always gone by the time it is waited for: a wait for one pid, with no job of the shell running, first reaps every
# child (a plain wait). The list of the patches is read with no reader to wait for, so the check, its scrub and the apply go through
printf '%s\n' 'wait() { if [ $# = 1 ] && [ -z "$(jobs -p)" ]; then builtin wait; fi; builtin wait "$@"; }' > "$T/reap.sh"
setans '.review.scrub = "exit 0"'; R35R=$(newrun scrubreap)
out=$(BASH_ENV=$T/reap.sh $DA review check "$R35R/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out" && [ -e "$T/s/scrub_ok/${R35R##*/}" ]; } \
  && ok "a shell that has lost the status of a reader that ended early still lists the patches: review check and its scrub pass" || no "scrub, reaped reader: rc=$rc $out"
out=$(BASH_ENV=$T/reap.sh $DA review apply "$R35R" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/scrubreap")" = 2 ]; } && ok "and so does review apply, which lists them again" || no "apply, reaped reader: rc=$rc $out"
git -C "$A" branch -D agent/scrubreap >/dev/null 2>&1; $DA local clean "$R35R" --discard >/dev/null 2>&1 || rm -rf "$R35R"
# the words of a list command are read the same way: under the fixture the scrub runs, each word as it was declared (a backslash, a line break, \n and %b
# written out, a line break at the end), where a wait for the reader of the words failed the scrub (could not read review.scrub)
MK4=$T/scrub-words; rm -f "$MK4"; W4=$'two\\nwords\nand a line, \\\\ %b \\c\n'
jq --arg m "$MK4" --arg w "$W4" '.review.scrub = ["sh", "-c", "printf %s \"$2\" > \"$1\"", "x", $m, $w]' "$AF0" > "$AF.new" && mv "$AF.new" "$AF"
R35W=$(newrun scrubwords)
out=$(BASH_ENV=$T/reap.sh $DA review check "$R35W/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out" && [ "$(cat "$MK4"; printf .)" = "$W4." ]; } \
  && ok "a shell that has lost the status of a reader that ended early still reads the words of a list command, each as it was declared" \
  || no "scrub words, reaped reader: rc=$rc $out; wrote: $(od -c "$MK4" 2>&1 | head -n 5)"
$DA local clean "$R35W" --discard >/dev/null 2>&1 || rm -rf "$R35W"
# and a read of the words that fails part way (a jq that prints the first word and fails) fails the scrub; nothing of the command runs
rm -f "$MK4"; R35W=$(newrun scrubwordsfail)
out=$(PATH="$T/failshim:$PATH" FAIL_JQ='explode | any' $DA review check "$R35W/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -qx 'scrub: FAIL could not read review.scrub' <<<"$out" && [ ! -e "$MK4" ] && [ ! -e "$T/s/scrub_ok/${R35W##*/}" ]; } \
  && ok "a read of the words of a list command that fails part way fails the scrub, and nothing of the command runs" || no "scrub words, read cut off: rc=$rc $out"
$DA local clean "$R35W" --discard >/dev/null 2>&1 || rm -rf "$R35W"
# a series that fails the check is not scrubbed, and the line says so
setans '.review.scrub = "exit 0"'; R36=$(newrun scrubskip); rm -f "$R36/out/manifest.json"
out=$($DA review check "$R36/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -qx 'scrub: not run (the series check failed)' <<<"$out"; } && ok "a series that fails the check is not scrubbed, and the output says so" || no "scrub skip: rc=$rc $out"
# a series that does not apply on the base fails the scrub
R37=$(newrun scrubnoapply); sed -i 's/^ a$/ zzz/' "$R37"/out/patches/0002-*.patch
out=$($DA review check "$R37/out" 2>&1); rc=$?
# the check's own secret scan applies the series first (review_check.py rescan_problems): it fails and names the patch, and the scrub, which runs only
# on a series that passed the check, says it did not run
{ [ $rc = 1 ] && grep -q '^FAIL the secret scan this check runs on the returned series cannot run: 0002-.* does not apply on ' <<<"$out" \
  && grep -qx 'scrub: not run (the series check failed)' <<<"$out"; } && ok "a series that does not apply fails the check, which names the patch, and is not scrubbed" || no "scrub noapply: rc=$rc $out"
# review.trailer_policy reject: a co-author or generated-with trailer in any commit fails; none (the default) lets it pass
setans '.review.trailer_policy = "reject"'
R38=$(newrun trailok)
out=$($DA review check "$R38/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out"; } && ok "trailer_policy reject passes a series with no such trailer" || no "trailer ok: rc=$rc $out"
for tr in 'Co-Authored-By: Someone <someone@example.net>' 'co-authored-by: Someone <someone@example.net>' 'Generated with Some Tool' 'Generated-with: some tool'; do
  R39=$(newrun trailbad); r0=$(refs_all)
  sed -i "s/^The manual and docs say what a name may hold\.\$/&\n\n$tr/" "$R39"/out/patches/0002-*.patch
  out=$($DA review check "$R39/out" 2>&1); rc=$?
  { [ $rc = 1 ] && [ "$(scrubs "$out")" = 1 ] && grep -q "^scrub: FAIL review.trailer_policy is reject: [0-9a-f]\{12\} line 5 of its message carries \"$tr\"\$" <<<"$out"; } \
    && ok "trailer_policy reject fails a commit with the trailer '$tr'" || no "trailer '$tr': rc=$rc $out"
  [ "$(refs_all)" = "$r0" ] || no "left behind after a trailer: $(refs_all)"
  $DA local clean "$R39" --discard >/dev/null 2>&1 || rm -rf "$R39"
done
setans '.review.trailer_policy = "none"'; R40=$(newrun trailnone)
sed -i 's/^The manual and docs say what a name may hold\.$/&\n\nCo-Authored-By: Someone <someone@example.net>/' "$R40"/out/patches/0002-*.patch
out=$($DA review check "$R40/out" 2>&1); rc=$?
{ [ $rc = 0 ] && ! grep -q '^scrub:' <<<"$out"; } && ok "trailer_policy none (the default) lets the trailer pass and prints nothing more" || no "trailer none: rc=$rc $out"
# review.reject_trailers: more trailer keys under the policy reject. The run's own copy in the registry holds them (local prepare copies the answers it
# knows; the test puts the list there itself), and the verdict names the commit, the line of its message and the entry that matched
setans '.review.trailer_policy = "reject"'
setreg() { # RUN JSON-LIST: the registry's copy of review.reject_trailers for the run
  jq -c --arg r "$(readlink -f "$1")" --argjson l "$2" 'if .run == $r then .answers.review.reject_trailers = $l else . end' "$T/s/local-runs.jsonl" > "$T/reg.new" \
    && chmod 600 "$T/reg.new" && mv "$T/reg.new" "$T/s/local-runs.jsonl"
}
addtrailer() { sed -i "s/^The manual and docs say what a name may hold\.\$/&\n\n$2/" "$1"/out/patches/0002-*.patch; }
R41=$(newrun rejextra); setreg "$R41" '["Signed-off-by","Change-Id","X-*"]'
for kt in 'Signed-off-by: A <a@example.net>|Signed-off-by' 'change-id: I0123|Change-Id' 'X-Review-Note: later|X-\*'; do
  tr=${kt%%|*}; key=${kt#*|}
  R42=$(newrun rejextra2); setreg "$R42" '["Signed-off-by","Change-Id","X-*"]'; addtrailer "$R42" "$tr"
  out=$($DA review check "$R42/out" 2>&1); rc=$?
  { [ $rc = 1 ] && [ "$(scrubs "$out")" = 1 ] && grep -q "^scrub: FAIL review.reject_trailers names $key: [0-9a-f]\{12\} line 5 of its message carries \"$tr\"\$" <<<"$out"; } \
    && ok "review.reject_trailers fails '$tr' and names the commit, the line and the entry" || no "reject_trailers '$tr': rc=$rc $out"
  $DA local clean "$R42" --discard >/dev/null 2>&1 || rm -rf "$R42"
done
R43=$(newrun rejextra3); setreg "$R43" '["Signed-off-by"]'; addtrailer "$R43" 'Reviewed-by: B <b@example.net>'
out=$($DA review check "$R43/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out"; } && ok "a trailer the list does not name passes" || no "other trailer rc=$rc $out"
R44=$(newrun rejextra4); setreg "$R44" '["Signed-off-by"]'; addtrailer "$R44" 'Co-Authored-By: C <c@example.net>'
out=$($DA review check "$R44/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^scrub: FAIL review.trailer_policy is reject: [0-9a-f]\{12\} line 5 of its message carries "Co-Authored-By' <<<"$out"; } && ok "the built-in two still fail, with the policy named" || no "built-in rc=$rc $out"
R45=$(newrun rejextra5); setreg "$R45" '["bad key"]'
out=$($DA review check "$R45/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^scrub: FAIL review.reject_trailers has an entry that is no trailer key: ' <<<"$out"; } && ok "an entry that is no trailer key fails closed" || no "bad entry rc=$rc $out"
setans '.review.trailer_policy = "none"'; R46=$(newrun rejextra6); setreg "$R46" '["Signed-off-by"]'; addtrailer "$R46" 'Signed-off-by: A <a@example.net>'
out=$($DA review check "$R46/out" 2>&1); rc=$?
{ [ $rc = 0 ] && ! grep -q '^scrub:' <<<"$out"; } && ok "the list counts only under the policy reject" || no "list without the policy rc=$rc $out"
# end to end: local prepare copies review.reject_trailers into the run's registry line (the other tests above write the list into the registry themselves), so a
# prepared run is held to it with nothing added by hand; an answer changed after prepare is not believed
setans '.review.trailer_policy = "reject" | .review.reject_trailers = ["Signed-off-by", "X-*"]'
R47=$(newrun rejprep); addtrailer "$R47" 'Signed-off-by: A <a@example.net>'
[ "$(jq -c --arg r "$(readlink -f "$R47")" 'select(.run == $r) | .answers.review.reject_trailers' "$T/s/local-runs.jsonl")" = '["Signed-off-by","X-*"]' ] \
  && ok "local prepare copies review.reject_trailers into the run's line of the registry" || no "registry copy: $(jq -c '.answers.review' "$T/s/local-runs.jsonl" | tail -1)"
setans '.review.trailer_policy = "reject" | .review.reject_trailers = ["Change-Id"]'
out=$($DA review check "$R47/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^scrub: FAIL review.reject_trailers names Signed-off-by: [0-9a-f]\{12\} line 5 of its message carries "Signed-off-by: A <a@example.net>"$' <<<"$out"; } \
  && ok "a prepared run is held to review.reject_trailers as it was at prepare (no registry edit), and a later change of the answer is not believed" || no "prepared reject_trailers: rc=$rc $out"
R48=$(newrun rejprep2); addtrailer "$R48" 'X-Note: later'
out=$($DA review check "$R48/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out" && [ "$(jq -c --arg r "$(readlink -f "$R48")" 'select(.run == $r) | .answers.review.reject_trailers' "$T/s/local-runs.jsonl")" = '["Change-Id"]' ]; } \
  && ok "a run prepared after the answer changed takes the new list" || no "second prepared run: rc=$rc $out"
# a read of the trailer policy that fails part way (the stub passes on the first record only and exits 3) fails the scrub: the list of the commits of the series,
# the message of a commit and the keys of review.reject_trailers. The second commit carries a trailer the list names; it was passed when only the part was read
setans '.review.trailer_policy = "reject" | .review.reject_trailers = ["Change-Id", "Signed-off-by"]'
for fk in 'GIT@rev-list --reverse@could not list the commits of the series' 'GIT@log -1 --format=%B@could not read the message of' 'JQ@.[]? | tostring@could not read review.reject_trailers'; do
  IFS=@ read -r ftool fwant fsay <<<"$fk"
  R49=$(newrun readtrail); addtrailer "$R49" 'Signed-off-by: A <a@example.net>'
  out=$(env PATH="$T/failshim:$PATH" "FAIL_$ftool=$fwant" $DA review check "$R49/out" 2>&1); rc=$?
  { [ $rc = 1 ] && [ "$(scrubs "$out")" = 1 ] && grep -q "^scrub: FAIL $fsay" <<<"$out" && [ ! -e "$T/s/scrub_ok/${R49##*/}" ]; } \
    && ok "a $fwant that fails part way fails the trailer policy, and leaves no pass recorded" || no "trailer read $fwant: rc=$rc $out"
  $DA local clean "$R49" --discard >/dev/null 2>&1 || rm -rf "$R49"
done
# and so does a list of the patches the scrub applies that fails part way: it scrubbed the first patch alone
R49=$(newrun readpatches); addtrailer "$R49" 'Signed-off-by: A <a@example.net>'
out=$(PATH="$T/failshim:$PATH" FAIL_FIND="/out/patches -maxdepth 1" $DA review check "$R49/out" 2>&1); rc=$?
{ [ $rc = 1 ] && [ "$(scrubs "$out")" = 1 ] && grep -q "^scrub: FAIL could not list the patches of .*/out/patches$" <<<"$out" && [ ! -e "$T/s/scrub_ok/${R49##*/}" ]; } \
  && ok "a find over the patches that fails part way fails the scrub" || no "scrub find: rc=$rc $out"
$DA local clean "$R49" --discard >/dev/null 2>&1 || rm -rf "$R49"
# the declared scrub is read whole: a read of review.scrub that fails is a scrub that fails, never no scrub (the run was passed unscrubbed) and never the part
# of the command that was read (its first line ran alone, and passed)
MK2=$T/scrub-ran2
for fk in '.scrub // empty@could not read review.scrub of the run' ' -r . @could not read review.scrub'; do
  rm -f "$MK2"; jq --arg c "echo first; touch $MK2"$'\n'"exit 7" '.review.scrub = $c' "$AF0" > "$AF.new" && mv "$AF.new" "$AF"
  R49=$(newrun readscrub)
  out=$(PATH="$T/failshim:$PATH" FAIL_JQ="${fk%%@*}" $DA review check "$R49/out" 2>&1); rc=$?
  { [ $rc = 1 ] && [ "$(scrubs "$out")" = 1 ] && grep -qx "scrub: FAIL ${fk#*@}" <<<"$out" && [ ! -e "$MK2" ] && [ ! -e "$T/s/scrub_ok/${R49##*/}" ]; } \
    && ok "a read of review.scrub ('${fk%%@*}') that fails fails the scrub, and nothing of the command runs" || no "scrub read '${fk%%@*}': rc=$rc $out"
  $DA local clean "$R49" --discard >/dev/null 2>&1 || rm -rf "$R49"
done
# the trailer policy reads a message and a key list longer than a pipe whole when no file can be written (the file size limit here, as a full file system): a
# here-string that long goes through a temporary file, and one that could not be written read as an empty message (grep's error hidden) or as no key, and the
# trailer passed. scrub_trailer_hit is run alone on a message file of more than 64 KiB, with 20 keys of 4000 characters before the one that matches
{ printf 'subject\n\nbody\n\n'; for i in $(seq 2000); do printf 'filler line %04d of a long message body\n' "$i"; done; printf '\nCo-Authored-By: Someone <someone@example.net>\n'; } > "$T/longmsg1"
{ printf 'subject\n\nbody\n\n'; for i in $(seq 2000); do printf 'filler line %04d of a long message body\n' "$i"; done; printf '\nSigned-off-by: A <a@example.net>\n'; } > "$T/longmsg2"
longkeys=$(jq -nc --arg k "$(printf 'K%.0s' {1..4000})" '[range(20) | $k + tostring] + ["Signed-off-by"]')
for lm in "longmsg1@review.trailer_policy is reject" "longmsg2@review.reject_trailers names Signed-off-by"; do
  out=$(SCRUB_EXTRA=$longkeys bash -c 'trap "" XFSZ; ulimit -f 1; eval "$(sed -n "/^scrub_trailer_hit() {/,/^}/p" "$0")"; scrub_trailer_hit "$1"; echo "rc=$?"' "${DA%/bin/qargi}/lib/lib.sh" "$T/${lm%%@*}" 2>&1)
  { [ "$(stat -c %s "$T/${lm%%@*}")" -gt 65536 ] && grep -q "^2006:.*"$'\t'"${lm#*@}\$" <<<"$out" && grep -qx 'rc=0' <<<"$out"; } \
    && ok "the trailer policy finds '${lm#*@}' after a message longer than a pipe, with 80 KiB of keys, under the file size limit" || no "long message ${lm%%@*}: $out"
done
# a list command is run as its words by a fixed executable: a first word with a '=' in it was taken by env for an assignment, nothing ran and the scrub passed
setans '.review.scrub = ["./scrub=release"]'; R49=$(newrun listeq)
out=$($DA review check "$R49/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^scrub: FAIL ' <<<"$out" && ! grep -q '^scrub: ok' <<<"$out"; } && ok "a list command whose first word holds '=' runs (and fails, as it is missing)" || no "list '=' word: rc=$rc $out"
$DA local clean "$R49" --discard >/dev/null 2>&1 || rm -rf "$R49"
# the record of a passing scrub names only a series it read whole: a find over the patches that fails while it is hashed leaves no record
setans '.review.scrub = "exit 0"'; R49=$(newrun hashfind)
out=$(PATH="$T/failshim:$PATH" FAIL_FIND=" . -maxdepth 1" $DA review check "$R49/out" 2>&1); rc=$?
[ ! -e "$T/s/scrub_ok/${R49##*/}" ] && ok "a scrub whose series cannot be hashed whole leaves no record of a pass" || no "hash find: rc=$rc $out; record: $(cat "$T/s/scrub_ok/${R49##*/}" 2>&1)"
$DA local clean "$R49" --discard >/dev/null 2>&1 || rm -rf "$R49"
setans '.review.trailer_policy = "none"'
# a report-only run (no patches) is not scrubbed
setans '.review.scrub = "exit 1"'; mkdir -p "$T/rep2"; printf '# Findings\n\nnone\n\n# Checked\n\nnothing\n\nverdict: accept\n' > "$T/rep2/report.md"; printf '{"status":"DONE","commits":[]}\n' > "$T/rep2/manifest.json"
out=$($DA review check "$T/rep2" 2>&1); rc=$?
{ [ $rc = 0 ] && ! grep -q '^scrub:' <<<"$out"; } && ok "a report-only run is not scrubbed" || no "report scrub: rc=$rc $out"
# and its check says nothing on standard error: the test for patches went into OUT/patches, which a report-only OUT does not have ("cd: .../patches: No such file or directory")
err=$($DA review check "$T/rep2" 2>&1 >/dev/null); rc=$?
{ [ $rc = 0 ] && [ -z "$err" ]; } && ok "the check of a report-only OUT (no patches/) prints nothing on standard error" || no "report-only stderr: rc=$rc [$err]"
# a member's own check (the member mark in its environment) neither runs the command nor makes the checkout, and does not fail for it
MK=$T/scrub-ran; setans '.review.scrub = "touch '"$MK"'; exit 1"'
R41=$(newrun membercheck)
out=$(QARGI_MEMBER_RUN=$R41 $DA review check "$R41/out" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(scrubs "$out")" = 1 ] && grep -qx "scrub: not run (a member's structural check; the lead's check runs it)" <<<"$out" && [ ! -e "$MK" ]; } \
  && ok "a member's check does not run the scrub, says so and does not fail" || no "member check: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=$R41-other QARGI_STATE=$T/member-state QARGI_CONF=$T/member-conf $DA review check "$R41/out" 2>&1); rc=$?
{ [ "$rc" = 3 ] && grep -q 'member marker does not match the inspected run' <<<"$out" && [ ! -e "$MK" ] \
  && [ ! -e "$T/member-state" ] && [ ! -e "$T/member-conf" ]; } \
  && ok "a mismatched member marker refuses without state, scrub or cache writes" || no "mismatched member: rc=$rc $out"
ln -s "$T/good" "$R41/linked-out"
out=$(QARGI_MEMBER_RUN=$R41 QARGI_STATE=$T/member-state QARGI_CONF=$T/member-conf $DA review check "$R41/linked-out" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q 'linked output directory' <<<"$out" && [ ! -e "$MK" ] \
  && [ ! -e "$T/member-state" ] && [ ! -e "$T/member-conf" ]; } \
  && ok "an OUT link to another run cannot borrow the member marker" || no "linked member OUT: rc=$rc $out"
setans '.review.scrub = "touch '"$MK"'; exit 1" | .review.trailer_policy = "reject"'
R42=$(newrun membertrail); r0=$(refs_all)
out=$(QARGI_MEMBER_RUN=$R42 $DA review check "$R42/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx "scrub: not run (a member's structural check; the lead's check runs it)" <<<"$out" && [ ! -e "$MK" ] && [ "$(refs_all)" = "$r0" ]; } \
  && ok "and neither does a member's check make the checkout for a trailer policy" || no "member check, policy: rc=$rc $out"
out=$($DA review check "$R42/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^scrub: FAIL' <<<"$out" && [ -e "$MK" ]; } && ok "the lead's check of the same run does run the scrub" || no "lead check: rc=$rc $out"
# whether the call is a member's: a read of the TMPs of the registry that fails (jq), or a TMP that cannot be resolved (readlink), is a test that cannot be made:
# the call is refused, with no scrub and no lead-only effect, never taken for the lead's (nor passed as a member's)
rm -f "$MK"; R42J=$(newrun memberjq)
out=$(PATH="$T/failshim:$PATH" FAIL_JQ=.tmpdir $DA review check "$R42J/out" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "cannot tell whether this call is a member's" <<<"$out" && ! grep -q '^scrub: ok' <<<"$out" && [ ! -e "$MK" ]; } \
  && ok "a check whose read of the registry's TMPs fails is refused: no scrub and no lead-only effect" || no "member_call read failure: rc=$rc $out"
out=$(PATH="$T/failshim:$PATH" FAIL_JQ=.tmpdir $DA review widen "$R42J" --scope extra --why "a read that fails" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "cannot tell whether this call is a member's" <<<"$out" && [ "$(jq -c --arg r "$(readlink -f "$R42J")" 'select(.run == $r) | .scope_widened // []' "$T/s/local-runs.jsonl")" = '[]' ]; } \
  && ok "and review widen refuses such a call, with nothing recorded" || no "widen on a failed read: rc=$rc $out"
tmpd=$(jq -r --arg r "$(readlink -f "$R42J")" 'select(.run == $r) | .tmpdir' "$T/s/local-runs.jsonl"); mkdir -p "$tmpd"
out=$(cd "$tmpd" && PATH="$T/failshim:$PATH" FAIL_READLINK="-m -- $tmpd" $DA review check "$R42J/out" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "cannot tell whether this call is a member's" <<<"$out" && [ ! -e "$MK" ]; } \
  && ok "a check made in a TMP of the registry that cannot be resolved is refused, never taken for the lead's" || no "member_call readlink failure: rc=$rc $out"
# and so is a check whose in-run test does not run: a python3 that exits 1 for it (as an import or runtime error does) was read as "not in a run" and the call
# went on as the lead's
mkdir -p "$T/pyfail"; printf '#!/usr/bin/env bash\nreal=%q\n' "$(command -v python3)" > "$T/pyfail/python3"
cat >> "$T/pyfail/python3" <<'S'
case " $* " in *marshal_refs.in_member_run*) echo "ImportError: cannot import name marshal_refs" >&2; exit 1;; esac
exec "$real" "$@"
S
chmod +x "$T/pyfail/python3"; rm -f "$MK"
out=$(PATH="$T/pyfail:$PATH" $DA review check "$R42J/out" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "cannot tell whether this call is a member's" <<<"$out" && [ ! -e "$MK" ]; } \
  && ok "a check whose in-run test fails to run (exit 1) is refused, never taken for the lead's" || no "member_call classifier failure: rc=$rc $out"
# the TMPs are split in memory: a here-string as long as a registry's TMPs of more than a pipe's capacity went through a temporary file, which the file size
# limit fails, and no TMP was compared (the call made in the last one was taken for the lead's)
mkdir -p "$T/bigtmp/s"; pad=$(printf 'y%.0s' {1..200})
jq -nc --arg t "$T/bigtmp/t" --arg pad "$pad" 'range(400) | {run: ("/nonexistent/qargi.mc" + tostring), tmpdir: ($t + tostring + "/" + $pad)}' > "$T/bigtmp/s/local-runs.jsonl"
mkdir -p "$T/bigtmp/t399/$pad"
out=$(cd "$T/bigtmp/t399/$pad" && QARGI_STATE=$T/bigtmp/s DA_NOSETUP=1 bash -c 'trap "" XFSZ; ulimit -f 1; . "${0%/*}/lib.sh"; eval "$(sed -n "/^member_call() {/,/^}/p" "$0")"; member_call; echo "member_call=$?"' "${DA%/bin/qargi}/lib/review.sh" 2>&1); rc=$?
{ [ "$(stat -c %s "$T/bigtmp/s/local-runs.jsonl")" -gt 65536 ] && grep -qx 'member_call=0' <<<"$out"; } \
  && ok "a call made in a TMP of a registry larger than a pipe is a member's under the file size limit" || no "member_call large registry: rc=$rc $out"
# --- review apply re-runs the declared scrub unless a passing `review check` recorded the same series; a failing scrub refuses before anything is made
CNT=$T/scrub-count; : > "$CNT"; runs() { wc -l < "$CNT" | tr -d ' '; }
setans '.review.scrub = "echo ran >> '"$CNT"'; echo stray debug line; exit 3"'
R50=$(newrun applyfail); h1=$(heads); w1=$(git -C "$A" worktree list)
out=$($DA review apply "$R50" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -qx 'scrub: FAIL stray debug line' <<<"$out" && grep -q 'nothing was applied' <<<"$out" && [ "$(runs)" = 1 ]; } \
  && ok "apply runs the declared scrub, and a failing scrub refuses it" || no "apply scrub fail: rc=$rc $out"
{ [ "$(heads)" = "$h1" ] && [ "$(git -C "$A" worktree list)" = "$w1" ] && [ ! -e "$R50/applied" ] && [ -z "$(find "$T/s" -maxdepth 1 \( -name 'apply-wt.*' -o -name 'scrub-wt.*' \))" ]; } \
  && ok "and nothing changed: no branch, worktree or record of an application" || no "apply scrub fail left: $(heads) | $(git -C "$A" worktree list)"
# a check that failed the scrub left no pass: the apply runs it again and refuses again
$DA review check "$R50/out" >/dev/null 2>&1; n=$(runs)
out=$($DA review apply "$R50" 2>&1); rc=$?
{ [ $rc != 0 ] && [ "$(runs)" = $((n + 1)) ] && ! grep -q 'scrub: skipped' <<<"$out"; } && ok "a scrub that failed at check is run again by apply, and refuses again" || no "failed check, apply: rc=$rc $out"
$DA local clean "$R50" --discard >/dev/null 2>&1 || rm -rf "$R50"
# a scrub that passes at apply with no check before it: it ran, and the branch is made
setans '.review.scrub = "echo ran >> '"$CNT"'; exit 0"'; : > "$CNT"
R51=$(newrun applypass)
out=$($DA review apply "$R51" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out" && [ "$(runs)" = 1 ] && git -C "$A" rev-parse -q --verify agent/applypass >/dev/null; } \
  && ok "a scrub that passes at apply (no check before) runs once and the series is applied" || no "apply scrub pass: rc=$rc $out"
# a passing check of mutable output does not authorize the private apply input
: > "$CNT"; R52=$(newrun applyskip)
$DA review check "$R52/out" >/dev/null 2>&1; rc=$?
out=$($DA review apply "$R52" 2>&1); rc2=$?
{ [ $rc = 0 ] && [ $rc2 = 0 ] && [ "$(runs)" = 2 ] && [ "$(grep -c '^scrub:' <<<"$out")" = 1 ] && grep -qx 'scrub: ok' <<<"$out" && git -C "$A" rev-parse -q --verify agent/applyskip >/dev/null; } \
  && ok "a passing mutable check still requires scrubbing the private lifecycle apply input" || no "apply scrub: rc=$rc/$rc2 runs=$(runs) $out"
# the series changed after the check (a patch message edited): apply runs the scrub again
: > "$CNT"; R53=$(newrun applychanged)
$DA review check "$R53/out" >/dev/null 2>&1
sed -i 's/^The manual and docs say what a name may hold\.$/&\n\nAn added line./' "$R53"/out/patches/0002-*.patch
out=$($DA review apply "$R53" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(runs)" = 2 ] && grep -qx 'scrub: ok' <<<"$out" && ! grep -q 'scrub: skipped' <<<"$out"; } \
  && ok "a series changed after the check is scrubbed again by apply" || no "apply changed: rc=$rc runs=$(runs) $out"
# a series changed after a passing check into one the scrub refuses: apply refuses and changes nothing
setans '.review.scrub = "echo ran >> '"$CNT"'; ! grep -q poison internal/a.go docs/a.md"'; : > "$CNT"
R54=$(newrun applypoison); $DA review check "$R54/out" >/dev/null 2>&1; h1=$(heads)
sed -i 's/^+b$/+poison/' "$R54"/out/patches/0001-*.patch
out=$($DA review apply "$R54" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q '^scrub: FAIL' <<<"$out" && [ "$(runs)" = 2 ] && [ "$(heads)" = "$h1" ] && [ ! -e "$R54/applied" ]; } \
  && ok "a series changed after a passing check into one the scrub refuses: apply refuses, nothing changed" || no "apply poison: rc=$rc runs=$(runs) $out"
# the record of a passing check is versioned: one an earlier qargi wrote (its digest had no version line, and its scrub was decoded in a way since fixed) never
# lets an apply skip the scrub. A run with no lifecycle record (the only kind whose apply takes a record), the record written as that qargi wrote it, and a
# scrub that now refuses (a file it looks for exists): apply runs the scrub and refuses
FLAG=$T/scrub-flag; rm -f "$FLAG"
setans '.review.scrub = "echo ran >> '"$CNT"'; test ! -e '"$FLAG"'"'; : > "$CNT"
R54L=$(newrun applyrecord); id54=${R54L##*/}
unlife "$R54L"
scmd=$(jq -c --arg r "$(readlink -f "$R54L")" 'select(.run == $r) | .answers.review.scrub' "$T/s/local-runs.jsonl")
mkdir -p "$T/s/scrub_ok"
{ ( cd "$R54L/out/patches" && find . -maxdepth 1 -name '*.patch' -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum ); printf '%s\n%s\n%s\n' "$scmd" none '[]'; } \
  | sha256sum | cut -d' ' -f1 > "$T/s/scrub_ok/$id54"
: > "$FLAG"; h1=$(heads)
out=$($DA review apply "$R54L" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q '^scrub: FAIL' <<<"$out" && ! grep -q 'scrub: skipped' <<<"$out" && [ "$(heads)" = "$h1" ] && [ ! -e "$R54L/applied" ]; } \
  && ok "a scrub record an earlier qargi wrote never lets apply skip the scrub: it runs and refuses" || no "apply with an earlier record: rc=$rc $out"
rm -f "$FLAG"; $DA local clean "$R54L" --discard >/dev/null 2>&1 || rm -rf "$R54L"
# and so does one written as 0.3.18 wrote it (version line qargi-scrub-record/2): that check hashed the live patches after its scrub, so its record may name a
# series the scrub never passed; the first apply after the upgrade runs the scrub again (the record was taken, and the scrub skipped)
: > "$CNT"; R54V=$(newrun applyrecord2); id54=${R54V##*/}
unlife "$R54V"
scmd=$(jq -c --arg r "$(readlink -f "$R54V")" 'select(.run == $r) | .answers.review.scrub' "$T/s/local-runs.jsonl")
{ printf 'qargi-scrub-record/2\n'; ( cd "$R54V/out/patches" && find . -maxdepth 1 -name '*.patch' -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum ); printf '%s\n%s\n%s\n' "$scmd" none '[]'; } \
  | sha256sum | cut -d' ' -f1 > "$T/s/scrub_ok/$id54"
: > "$FLAG"; h1=$(heads)
out=$($DA review apply "$R54V" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q '^scrub: FAIL' <<<"$out" && ! grep -q 'scrub: skipped' <<<"$out" && [ "$(runs)" = 1 ] && [ "$(heads)" = "$h1" ] && [ ! -e "$R54V/applied" ]; } \
  && ok "a scrub record 0.3.18 wrote (qargi-scrub-record/2) never lets apply skip the scrub: it runs and refuses" || no "apply with a 0.3.18 record: rc=$rc runs=$(runs) $out"
rm -f "$FLAG"; $DA local clean "$R54V" --discard >/dev/null 2>&1 || rm -rf "$R54V"
# review apply is the lead's: its verify records what the run is compared with, so a call with the member mark is refused before anything is read or made
: > "$CNT"; R55=$(newrun applymember); h1=$(heads); st1=$(cat "$T/s/attempts/${R55##*/}/state.json")
out=$(QARGI_MEMBER_RUN=$R55 $DA review apply "$R55" 2>&1); rc=$?
{ [ $rc = 1 ] && [ "$(runs)" = 0 ] && grep -q "refused \[apply-lead-only\] qargi review apply is the lead's" <<<"$out" && [ "$(heads)" = "$h1" ] && [ ! -e "$R55/applied" ] \
  && [ "$(cat "$T/s/attempts/${R55##*/}/state.json")" = "$st1" ]; } \
  && ok "review apply refuses a call with the member mark and changes nothing" || no "member apply: rc=$rc runs=$(runs) $out"
# the lead's apply made from a directory in the run (a cd kept from running a DONE) still runs the declared scrub: only the variable skips it
: > "$CNT"; R55B=$(newrun applyinrun)
out=$(cd "$R55B/clone" && $DA review apply "$R55B" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(runs)" = 1 ] && grep -qx 'scrub: ok' <<<"$out" && ! grep -q 'scrub: not run' <<<"$out" && git -C "$A" rev-parse -q --verify agent/applyinrun >/dev/null; } \
  && ok "the lead's apply from a directory in the run runs the scrub" || no "apply in run: rc=$rc runs=$(runs) $out"
# The patches are copied once: a member process that changes a patch while the scrub runs (here the scrub command does it, as it runs after the copy) changes what the
# run directory holds, not what was scrubbed and applied; no copy is left behind.
SWAP=$T/swap-target
printf '%s\n' 'echo ran >> "$1"' 'sed -i "s/^+b\$/+poison/" "$(cat "$2")"/out/patches/0001-*.patch' > "$T/swap.sh"
setans '.review.scrub = "sh '"$T"'/swap.sh '"$CNT"' '"$SWAP"'"'; : > "$CNT"
R58=$(newrun applyswap); printf '%s\n' "$R58" > "$SWAP"
out=$($DA review apply "$R58" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(runs)" = 1 ] && grep -q '^+poison$' "$R58"/out/patches/0001-*.patch \
  && [ "$(git -C "$A" show agent/applyswap~1:internal/a.go | wc -l)" = 2 ] && ! git -C "$A" show agent/applyswap~1:internal/a.go | grep -q poison \
  && [ -z "$(find "$T/s" -maxdepth 1 -name 'apply-in.*')" ]; } \
  && ok "apply scrubs and applies one copy of the patches: a patch changed in the run directory meanwhile is not what is applied, and no copy is left" \
  || no "apply copy: rc=$rc runs=$(runs) $out | $(git -C "$A" show agent/applyswap~1:internal/a.go 2>&1)"
# and so does review check: its record of a pass is the digest of the copy it scrubbed. A run without a lifecycle record (whose apply takes the record) and a
# scrub that refuses a poisoned series and, once it has passed the copy, poisons the run's live patch: the check passes, the apply finds the record names
# another series, scrubs its own copy and refuses. The check hashed the live patches after its scrub, recorded the poisoned series as passed, and the
# apply skipped the scrub and applied it
printf '%s\n' 'echo ran >> "$1"' '! grep -q poison internal/a.go docs/a.md || { echo poisoned; exit 1; }' 'sed -i "s/^+b\$/+poison/" "$(cat "$2")"/out/patches/0001-*.patch' > "$T/swapcheck.sh"
setans '.review.scrub = "sh '"$T"'/swapcheck.sh '"$CNT"' '"$SWAP"'"'; : > "$CNT"
R59=$(newrun checkswap); printf '%s\n' "$R59" > "$SWAP"
unlife "$R59"
out=$($DA review check "$R59/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out" && grep -q '^+poison$' "$R59"/out/patches/0001-*.patch && [ -z "$(find "$T/s" -maxdepth 1 -name 'scrub-wt.*')" ]; } \
  || no "(setup) the check of $R59 passes and the scrub poisons the live patch after it: rc=$rc $out"
h1=$(heads); out=$($DA review apply "$R59" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -qx 'scrub: FAIL poisoned' <<<"$out" && ! grep -q 'scrub: skipped' <<<"$out" && [ "$(heads)" = "$h1" ] && [ ! -e "$R59/applied" ]; } \
  && ok "review check records the digest of the copy it scrubbed: a patch changed in the run while its scrub ran is scrubbed again by apply, and refused" \
  || no "check record of the scrubbed copy: rc=$rc runs=$(runs) $out"
$DA local clean "$R59" --discard >/dev/null 2>&1 || rm -rf "$R59"
setans '.review.scrub = "echo ran >> '"$CNT"'; exit 0"'
# --from-saved: the same rule, from the saved copy (the check's record is the lead's, not the run directory's)
: > "$CNT"; RS6=$(newrun savedskip); IS6=$(basename "$RS6")
$DA review check "$RS6/out" >/dev/null 2>&1; $DA local verify "$RS6" >/dev/null 2>&1; rm -rf "$RS6"
out=$($DA review apply --from-saved "$IS6" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(runs)" = 2 ] && grep -qx 'scrub: ok' <<<"$out" && git -C "$A" rev-parse -q --verify agent/savedskip >/dev/null; } \
  && ok "--from-saved scrubs its private apply input even after a passing check" || no "from-saved scrub: rc=$rc runs=$(runs) $out"
RS7=$(newrun savedrun); IS7=$(basename "$RS7"); $DA local verify "$RS7" >/dev/null 2>&1; rm -rf "$RS7"; n=$(runs)
out=$($DA review apply --from-saved "$IS7" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(runs)" = $((n + 1)) ] && grep -qx 'scrub: ok' <<<"$out"; } && ok "--from-saved with no check before it runs the scrub from the saved copy" || no "from-saved run: rc=$rc $out"
# a trailer policy is part of the scrub: apply refuses a series with the trailer
setans '.review.trailer_policy = "reject"'; R56=$(newrun applytrailer); h1=$(heads)
sed -i 's/^The manual and docs say what a name may hold\.$/&\n\nCo-Authored-By: Someone <someone@example.net>/' "$R56"/out/patches/0002-*.patch
out=$($DA review apply "$R56" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q '^scrub: FAIL review.trailer_policy is reject' <<<"$out" && [ "$(heads)" = "$h1" ]; } && ok "apply refuses a series that the trailer policy rejects" || no "apply trailer: rc=$rc $out"
# no declared scrub: apply prints no scrub line
cp "$AF0" "$AF"; R57=$(newrun applynone)
out=$($DA review apply "$R57" 2>&1); rc=$?
{ [ $rc = 0 ] && ! grep -q '^scrub:' <<<"$out"; } && ok "with no declared scrub apply prints no scrub line" || no "apply none: rc=$rc $out"
cp "$AF0" "$AF"
fi

if part author; then
# --- review save: the final message of a read-only run, stored by the lead as OUT/report.md
setans '.models = {provider: {local: "claude-code", cloud: "claude-platform"}}'   # a read-only run is looked up through the project's provider
RV1=$(rorun savea)
out=$($DA review save "$RV1" < "$MSG" 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s "$MSG" "$RV1/out/report.md" && grep -q "wrote $RV1/out/report.md" <<<"$out" && grep -q "wrote $RV1/out/manifest.json" <<<"$out" && grep -qx "next: qargi review check $RV1/out --lead" <<<"$out"; } \
  && ok "review save stores the message as OUT/report.md, writes a manifest and says what it wrote" || no "save: rc=$rc $out"
{ [ "$(jq -r '.status' "$RV1/out/manifest.json")" = DONE ] && [ "$(jq -c '.commits' "$RV1/out/manifest.json")" = '[]' ] && [ "$(jq -r '.base.branch' "$RV1/out/manifest.json")" = develop ] \
  && [ "$(jq -r '.base.sha' "$RV1/out/manifest.json")" = "$(git -C "$A" rev-parse develop)" ] && jq -e '.done and .gates == [] and .touched_paths == [] and .artifacts[0].kind == "report"' "$RV1/out/manifest.json" >/dev/null; } \
  && ok "the minimal manifest has status, base, done, gates, commits [] and touched_paths" || no "save manifest: $(cat "$RV1/out/manifest.json")"
out=$($DA review check "$RV1/out" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "report-only run" <<<"$out" && ok "review check accepts what review save stored" || no "save then check: rc=$rc $out"
out=$($DA review save "$RV1" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "exists already" <<<"$out"; } && ok "review save does not overwrite a report" || no "save overwrite: rc=$rc $out"
printf '# Findings\n\nsecond\n' | $DA review save "$RV1" --force >/dev/null 2>&1; grep -q second "$RV1/out/report.md" && [ -z "$(find "$RV1/out" -name '.*' -type f)" ] \
  && ok "review save --force replaces it and leaves no temporary file" || no "save --force"
jq '.status = "BLOCKED"' "$RV1/out/manifest.json" > "$T/m.json" && cp "$T/m.json" "$RV1/out/manifest.json"; printf '# Findings\n\nthird\n' | $DA review save "$RV1" --force >/dev/null 2>&1
[ "$(jq -r '.status' "$RV1/out/manifest.json")" = BLOCKED ] && ok "a manifest that is there is kept" || no "save kept manifest"
RV2=$(rorun saveb); out=$($DA review save "$RV2" < /dev/null 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "empty" <<<"$out" && [ ! -e "$RV2/out/report.md" ] && [ -z "$(find "$RV2/out" -name '.*' -type f)" ]; } && ok "an empty message is refused and writes nothing" || no "save empty: rc=$rc $out"
RB=$(newrun savebuild); out=$($DA review save "$RB" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "not a read-only run" <<<"$out" && [ ! -e "$RB/out/report.md" ]; } && ok "review save refuses a build run" || no "save build: rc=$rc $out"
mv "$RV2/out" "$RV2/out.real"; mkdir "$T/elsewhere"; ln -s "$T/elsewhere" "$RV2/out"
out=$($DA review save "$RV2" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "link" <<<"$out" && [ -z "$(ls -A "$T/elsewhere")" ]; } && ok "review save refuses a run whose OUT is a link and writes nothing through it" || no "save symlinked out: rc=$rc $out"
rm "$RV2/out"; mv "$RV2/out.real" "$RV2/out"; ln -s "$RV2" "$T/runlink"
out=$($DA review save "$T/runlink" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "not a run directory" <<<"$out" && [ ! -e "$RV2/out/report.md" ]; } && ok "review save refuses a link to a run directory" || no "save symlinked run: rc=$rc $out"
cp -r "$RV2" "$T/qargi.copy12"; out=$($DA review save "$T/qargi.copy12" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "registry" <<<"$out"; } && ok "review save refuses a directory the lead's registry does not name" || no "save unregistered: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=$RV2 $DA review save "$RV2" < "$MSG" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "lead's" <<<"$out" && [ ! -e "$RV2/out/report.md" ]; } && ok "review save with the member mark set is refused" || no "save as member: rc=$rc $out"
$DA review save >/dev/null 2>&1; [ $? = 2 ] && ok "review save with no RUN is a usage error" || no "save usage"
# the lead's save made from a directory in the run (a cd kept from running a DONE) stores the report: only the variable refuses it, as for apply
RV3=$(rorun saveinrun)
out=$(cd "$RV3/clone" && $DA review save "$RV3" < "$MSG" 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s "$MSG" "$RV3/out/report.md" && grep -q "wrote $RV3/out/report.md" <<<"$out"; } \
  && ok "the lead's save from a directory in the run stores the report" || no "save in run: rc=$rc $out"
fi

if part project; then
# --- the project of a run verb is the run's: the lead's registry records it at prepare, so the verbs give the same answer from any directory
# (review apply used to look the project up from the current directory and from QARGI_PROJECT, and refused "no stored answers for ''" from a directory in no project)
UNREL=$T/unrelated; mkdir -p "$UNREL"                  # a directory that is in no project
OTH=$T/otherapp; git init -q -b master "$OTH"; git -C "$OTH" config user.name lead; git -C "$OTH" config user.email lead@example.net
echo o > "$OTH/o.txt"; git -C "$OTH" add -A; git -C "$OTH" commit -q -m other; git -C "$OTH" branch develop
jq -n --arg p "$OTH" '{schema:1, project:"other", methodology:"gitflow", repo:{url:"https://example.invalid/other.git", path:$p, long_lived:["master","develop"]}, test_command:"true", cloud:{profile:"other-profile", workspace_id:"wrk_other"}}' > "$T/c/projects/other.json"
setans '.models = {provider: {local: "claude-code", cloud: "claude-platform"}}'   # the answers as the original with a provider (a read-only run needs one)
elsewhere() { ( cd "$UNREL" && env -u QARGI_PROJECT "$DA" "$@" 2>&1 ); }   # the lead somewhere that is in no project, with no QARGI_PROJECT
inother() { ( cd "$OTH" && env -u QARGI_PROJECT "$DA" "$@" 2>&1 ); }       # the lead in a checkout of another stored project
regset() { # RUN JQ: change the lead's registry line of RUN (the file is the lead's; the test plays the lead)
  jq -c --arg r "$(readlink -f "$1")" "if type == \"object\" and .run == \$r then $2 else . end" "$T/s/local-runs.jsonl" > "$T/reg.new" && cat "$T/reg.new" > "$T/s/local-runs.jsonl"; }
nobranch() { ! git -C "$A" rev-parse -q --verify "$1" >/dev/null; }
RP1=$(newrun projfrom); [ "$(jq -r 'select(.run == "'"$RP1"'") | .project' "$T/s/local-runs.jsonl")" = app ] || no "(setup) the registry names no project for $RP1"
out=$(elsewhere review apply "$RP1"); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/projfrom")" = 2 ] && grep -q "applied 2 patch(es) on agent/projfrom" <<<"$out"; } \
  && ok "review apply from a directory in no project (no QARGI_PROJECT) takes the project from the run" || no "apply elsewhere: rc=$rc $out"
RP2=$(newrun projother)
out=$(inother review apply "$RP2"); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/projother")" = 2 ] && [ -z "$(git -C "$OTH" for-each-ref refs/heads/agent)" ]; } \
  && ok "review apply from a checkout of another project applies to the run's project, not to the one it stands in" || no "apply in another project: rc=$rc $out"
RP3=$(newrun projmismatch)
out=$(elsewhere review apply "$RP3" --project other); rc=$?
{ [ $rc = 1 ] && grep -q -- "--project other is not the project of $RP3" <<<"$out" && grep -q "prepared for app" <<<"$out" && grep -q "nothing was applied" <<<"$out" && nobranch agent/projmismatch; } \
  && ok "review apply --project that is not the run's project is refused, naming both, and applies nothing" || no "apply mismatch: rc=$rc $out"
out=$(inother review apply "$RP3" --project other); rc=$?
{ [ $rc = 1 ] && grep -q "is not the project of" <<<"$out" && nobranch agent/projmismatch; } \
  && ok "the mismatch is refused from the checkout of the project that was named too" || no "apply mismatch in other: rc=$rc $out"
out=$(elsewhere review apply "$RP3" --project app --branch agent/projagree); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/projagree")" = 2 ]; } && ok "review apply --project that agrees with the run is accepted" || no "apply agree: rc=$rc $out"
# the registry names no project (a repository in no stored project when it was prepared)
RP4=$(newrun projnone); regset "$RP4" '.project = ""'
out=$(elsewhere review apply "$RP4"); rc=$?
{ [ $rc = 1 ] && grep -q "registry names no project for $RP4" <<<"$out" && grep -q "give --project" <<<"$out" && grep -q "nothing was applied" <<<"$out" && nobranch agent/projnone && ! grep -q "stored answers for ''" <<<"$out"; } \
  && ok "a run that names no project is refused with a message that says so and asks for --project" || no "apply no project: rc=$rc $out"
out=$(elsewhere review apply "$RP4" --project app); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/projnone")" = 2 ]; } && ok "--project names the project of a run that records none (the repository is still checked against it)" || no "apply no project, --project: rc=$rc $out"
RP5=$(newrun projwrong); regset "$RP5" 'del(.project)'
out=$(elsewhere review apply "$RP5" --project other); rc=$?
{ [ $rc != 0 ] && grep -q "was made from $A, not from the repository of other" <<<"$out" && nobranch agent/projwrong; } \
  && ok "for a run that records no project --project is checked against the run's repository" || no "apply no project, wrong --project: rc=$rc $out"
# the registry names a project that has no stored answers
RP6=$(newrun projghost); regset "$RP6" '.project = "ghost"'
out=$(elsewhere review apply "$RP6"); rc=$?
{ [ $rc = 1 ] && grep -q "prepared for project ghost, which has no stored answers" <<<"$out" && grep -q "nothing was applied" <<<"$out" && nobranch agent/projghost && ! grep -q "stored answers for ''" <<<"$out"; } \
  && ok "a run whose project has no stored answers is refused, naming the project" || no "apply ghost: rc=$rc $out"
out=$(elsewhere review apply "$RP6" --project app); rc=$?
{ [ $rc = 1 ] && grep -q "is not the project of" <<<"$out" && grep -q "prepared for ghost" <<<"$out" && nobranch agent/projghost; } \
  && ok "and --project does not stand in for the run's project" || no "apply ghost, --project: rc=$rc $out"
regset "$RP6" '.project = "../x"'
out=$(elsewhere review apply "$RP6"); rc=$?
{ [ $rc = 1 ] && grep -q "is not a project name" <<<"$out" && nobranch agent/projghost; } && ok "a project name in the registry that is no project name is refused" || no "apply bad project name: rc=$rc $out"
# a run the registry does not know
RP7=$(newrun projunreg); cp -r "$RP7" "$T/qargi.unreg7"
out=$(elsewhere review apply "$T/qargi.unreg7"); rc=$?
{ [ $rc = 1 ] && grep -q "is not in the lead's registry" <<<"$out" && grep -q "no project is known" <<<"$out" && ! grep -q "stored answers for ''" <<<"$out"; } \
  && ok "a directory the registry does not name, from a directory in no project, is refused by the registry's message" || no "apply unregistered: rc=$rc $out"
out=$(cd "$UNREL" && env -u QARGI_PROJECT "$DA" review apply "$T/qargi.unreg7" --project app 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "registry" <<<"$out"; } && ok "with --project it is refused by the verbs that follow, as it was" || no "apply unregistered, --project: rc=$rc $out"
# --from-saved takes the project from the run in the same way
RP8=$(newrun projsaved); IP8=$(basename "$RP8"); $DA local verify "$RP8" >/dev/null 2>&1; rm -rf "$RP8"
out=$(inother review apply --from-saved "$IP8" --project other); rc=$?
{ [ $rc = 1 ] && grep -q "is not the project of" <<<"$out" && nobranch agent/projsaved; } && ok "review apply --from-saved refuses a --project that is not the run's" || no "from-saved mismatch: rc=$rc $out"
out=$(elsewhere review apply --from-saved "$IP8"); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/projsaved")" = 2 ]; } && ok "review apply --from-saved from a directory in no project takes the project from the run" || no "from-saved elsewhere: rc=$rc $out"
# the project of the directory the lead stands in may be bound to the cloud under another profile than the one in use: apply is local, takes its project from the run, and
# does not look at that binding (it used to stop at "uses ant profile ..." before it looked the run up)
incloud() { ( cd "$OTH" && env -u QARGI_PROJECT ANTHROPIC_PROFILE=app-profile "$DA" "$@" 2>&1 ); }   # in a cloud-bound checkout of another project, another profile in use
out=$(incloud review check "$T/good"); rc=$?
{ [ $rc = 1 ] && grep -q "project other uses ant profile other-profile" <<<"$out"; } && ok "(setup) a command of the cloud-bound checkout is refused when another ant profile is in use" || no "cloud setup: rc=$rc $out"
RC1=$(newrun cloudlive)
out=$(incloud review apply "$RC1"); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/cloudlive")" = 2 ] && ! grep -q "ant profile" <<<"$out"; } \
  && ok "review apply from an unrelated cloud-bound project applies the run to its own project" || no "apply in cloud-bound other: rc=$rc $out"
RC2=$(newrun cloudsaved); IC2=$(basename "$RC2"); $DA local verify "$RC2" >/dev/null 2>&1; rm -rf "$RC2"
out=$(incloud review apply --from-saved "$IC2"); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/cloudsaved")" = 2 ] && ! grep -q "ant profile" <<<"$out"; } \
  && ok "review apply --from-saved from an unrelated cloud-bound project applies the saved copy to its own project" || no "from-saved in cloud-bound other: rc=$rc $out"
# the other run verbs never looked a project up from here: they give the same answer from a directory in no project
RP9=$(newrun projverify)
out=$(elsewhere local verify "$RP9"); rc=$?
{ [ $rc = 0 ] && ! grep -q "stored answers" <<<"$out"; } && ok "local verify from a directory in no project accepts the run" || no "verify elsewhere: rc=$rc $out"
out=$(elsewhere review check "$RP9/out"); rc=$?
{ [ $rc = 0 ] && grep -q "0 fail" <<<"$out"; } && ok "review check from a directory in no project checks the series" || no "check elsewhere: rc=$rc $out"
out=$(inother review check "$RP9/out"); rc=$?
{ [ $rc = 0 ] && grep -q "0 fail" <<<"$out"; } && ok "review check from a checkout of another project checks the series" || no "check in other: rc=$rc $out"
RPR=$(rorun projsave)
out=$(elsewhere review save "$RPR" < "$MSG"); rc=$?
{ [ $rc = 0 ] && cmp -s "$MSG" "$RPR/out/report.md"; } && ok "review save from a directory in no project stores the report" || no "save elsewhere: rc=$rc $out"
out=$(elsewhere local clean "$RP9" --discard); rc=$?
{ [ $rc = 0 ] && [ ! -e "$RP9" ] && ! grep -q "stored answers" <<<"$out"; } && ok "local clean from a directory in no project removes the run" || no "clean elsewhere: rc=$rc $out"
out=$(inother local clean "$RPR" --discard); rc=$?
{ [ $rc = 0 ] && [ ! -e "$RPR" ]; } && ok "local clean from a checkout of another project removes the run" || no "clean in other: rc=$rc $out"
# --- a run of a repository URL records no local path: the URL is what is compared with the selected project's repository
# No network: git rewrites the URL of the run to a local repository (url.insteadOf in a git configuration of the test), so prepare, verify and apply read a file.
GCFG=$T/gitcfg; GCFG0=$GIT_CONFIG_GLOBAL
git config --file "$GCFG" "url.file://$A.insteadOf" https://example.invalid/app.git; export GIT_CONFIG_GLOBAL=$GCFG
URLA=https://example.invalid/app.git
ansurl() { setans '.models = {provider: {local: "claude-code", cloud: "claude-platform"}} | .repo.url = "'"$1"'"'; }   # the stored answers with a repository URL
ansurl "$URLA"
NR_SRC=(--repo-url "$URLA")
RU1=$(newrun urlrun); [ -f "$RU1/repo.url" ] && [ ! -e "$RU1/repo.path" ] && [ -z "$(jq -r 'select(.run == "'"$RU1"'") | .repo // empty' "$T/s/local-runs.jsonl")" ] || no "(setup) $RU1 is not a run of a URL"
[ "$(jq -r 'select(.run == "'"$RU1"'") | .project' "$T/s/local-runs.jsonl")" = app ] || no "(setup) the registry names no project for the run of the URL"
cp "$RU1/refs.before" "$T/url.before"
out=$(elsewhere review apply "$RU1"); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/urlrun")" = 2 ] \
  && cmp -s "$T/url.before" "$T/s/runs/${RU1##*/}/refs.before" && [ "$(jq -r .status "$T/s/apply/${RU1##*/}.json")" = "done" ]; } \
  && ok "a run of a URL is applied to its project and keeps its remote-only snapshot" || no "url run: rc=$rc $out"
# the URL is written with a slash the project's does not have, or without the .git: the same repository
RU2=$(newrun urlsame); ansurl "${URLA%.git}/"
out=$(elsewhere review apply "$RU2"); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/urlsame")" = 2 ]; } && ok "a trailing slash and a .git do not make a URL another repository" || no "url same: rc=$rc $out"
ansurl "$URLA"
# a run that records no project, given another project with --project: the URL is not that project's, nothing is applied
RU3=$(newrun urlother); regset "$RU3" '.project = ""'
out=$(elsewhere review apply "$RU3" --project other); rc=$?
{ [ $rc = 1 ] && grep -q "made from the repository URL $URLA, not from the repository of other (https://example.invalid/other.git" <<<"$out" && grep -q "nothing was applied" <<<"$out" && nobranch agent/urlother \
  && [ ! -e "$T/s/apply/$(basename "$RU3").json" ]; } \
  && ok "a run of a URL is refused for a project with another repository URL, naming both, and applies nothing" || no "url other: rc=$rc $out"
# a project with no repository URL at all
setans '.models = {provider: {local: "claude-code", cloud: "claude-platform"}} | del(.repo.url)'
out=$(elsewhere review apply "$RU3" --project app); rc=$?
{ [ $rc = 1 ] && grep -q "no repository URL is recorded for it" <<<"$out" && nobranch agent/urlother; } && ok "a project that records no repository URL is not the repository of a run of a URL" || no "url none: rc=$rc $out"
ansurl "$URLA"
out=$(elsewhere review apply "$RU3" --project app); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/urlother")" = 2 ]; } && ok "--project names the project of a run of a URL that records none, when the URL is its own" || no "url project given: rc=$rc $out"
# the registry's project is not the one with the run's URL: refused although it is the run's project
RU4=$(newrun urlwrong); regset "$RU4" '.project = "other"'
out=$(elsewhere review apply "$RU4"); rc=$?
{ [ $rc = 1 ] && grep -q "not from the repository of other" <<<"$out" && nobranch agent/urlwrong; } && ok "a registry project whose repository URL is another is refused too" || no "url registry project: rc=$rc $out"
# --from-saved: the same comparison from the saved copy
RU5=$(newrun urlsaved); IU5=$(basename "$RU5"); $DA local verify "$RU5" >/dev/null 2>&1; rm -rf "$RU5"; regset "$RU5" '.project = ""'
out=$(elsewhere review apply --from-saved "$IU5" --project other); rc=$?
{ [ $rc = 1 ] && grep -q "made from the repository URL $URLA, not from the repository of other" <<<"$out" && nobranch agent/urlsaved && [ ! -e "$T/s/apply/$IU5.json" ]; } \
  && ok "review apply --from-saved refuses a run of a URL for a project with another repository URL" || no "url saved other: rc=$rc $out"
out=$(elsewhere review apply --from-saved "$IU5" --project app); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/urlsaved")" = 2 ]; } && ok "and applies it for the project that has the URL" || no "url saved app: rc=$rc $out"
# before an earlier apply is resumed: a run applied once (its record says done) is refused for the wrong project by the repository, not by "applied already"
regset "$RU1" '.project = ""'
out=$(elsewhere review apply "$RU1" --project other); rc=$?
{ [ $rc = 1 ] && grep -q "not from the repository of other" <<<"$out" && ! grep -q "applied already" <<<"$out"; } \
  && ok "the repository is compared before an earlier apply of the run is resumed" || no "url resume: rc=$rc $out"
out=$(elsewhere review apply "$RU1" --project app); rc=$?
{ [ $rc = 1 ] && grep -q "applied already" <<<"$out"; } && ok "for the project of the URL the earlier apply is what answers" || no "url resume, right project: rc=$rc $out"
NR_SRC=(--repo "$A"); export GIT_CONFIG_GLOBAL=$GCFG0
fi

if part author; then
# --- a CR at the end of a line is a byte of the member's commit: review apply (also --from-saved) and the scrub's checkout keep it (git am --keep-cr), so every
# applied commit has the tree of the member's commit in OUT/run.bundle (git am without --keep-cr dropped it, and a DONE that checks such a line failed on the branch)
cp "$AF0" "$AF"
crrun() { # slug -> RUN whose series adds a file with a CRLF line, then changes such a line; OUT/run.bundle holds the member's commits
  local out r c b
  out=$($DA local prepare --done true --repo "$A" --base develop --slug "$1" --scratch "$T/scr") || return 1
  r=$(echo "$out" | sed -n 's/^RUN=//p'); c=$r/clone; b=$(git -C "$c" rev-parse HEAD)
  ( cd "$c" || exit 1; export GIT_AUTHOR_NAME=agent GIT_AUTHOR_EMAIL=agent@example.invalid GIT_COMMITTER_NAME=agent GIT_COMMITTER_EMAIL=agent@example.invalid
    printf 'one\r\ntwo\n' > internal/crlf.txt; git add -A; mk "crlf: add a file with a CRLF line" "The first line ends in CRLF on purpose." "2026-10-27T10:00:00"
    printf 'ONE\r\ntwo\r\n' > internal/crlf.txt; git add -A; mk "crlf: change the CRLF line" "Both lines end in CRLF now." "2026-10-27T10:20:00"
    BASE=$b; mkdir -p "$r/out/patches"; git format-patch -q -o "$r/out/patches" "$b..HEAD"; manifest "$r/out"; echo "# series" > "$r/out/series.md"
    git bundle create -q "$r/out/run.bundle" "$b..HEAD" )
  echo "$r"
}
crtrees() { # BUNDLE BRANCH -> 0 when each of the two commits of BRANCH in the lead's repository has the tree of the bundle's commit at the same place
  local x; x=$(mktemp -d "$T/crb.XXXXXX")
  git clone -q --no-checkout --shared "$A" "$x/r" && git -C "$x/r" fetch -q "$1" HEAD 2>/dev/null \
    && [ "$(git -C "$A" rev-parse "$2^{tree}" "$2~1^{tree}")" = "$(git -C "$x/r" rev-parse 'FETCH_HEAD^{tree}' 'FETCH_HEAD~1^{tree}')" ] \
    && [ "$(git -C "$A" show "$2:internal/crlf.txt" | od -An -c | tr -d ' \n')" = 'ONE\r\ntwo\r\n' ]
}
RC1=$(crrun crlfapply)
out=$($DA review apply "$RC1" 2>&1); rc=$?
{ [ $rc = 0 ] && crtrees "$RC1/out/run.bundle" agent/crlfapply; } && ok "review apply keeps a CR at the end of a line: every applied commit has the tree of the run bundle's commit" || no "crlf apply: rc=$rc $out"
RC2=$(crrun crlfsaved); IC2=$(basename "$RC2"); $DA local verify "$RC2" >/dev/null 2>&1; rm -rf "$RC2"
out=$($DA review apply --from-saved "$IC2" 2>&1); rc=$?
{ [ $rc = 0 ] && crtrees "$T/s/runs/$IC2/out/run.bundle" agent/crlfsaved; } && ok "review apply --from-saved keeps it too" || no "crlf from-saved: rc=$rc $out"
CRSC='printf "ONE\r\ntwo\r\n" | cmp -s - internal/crlf.txt'
jq --arg c "$CRSC" '.review.scrub = $c' "$AF0" > "$AF.new" && mv "$AF.new" "$AF"
RC3=$(crrun crlfscrub)
out=$($DA review check "$RC3/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'scrub: ok' <<<"$out"; } && ok "the scrub's throw-away checkout holds the member's bytes, the CR included" || no "crlf scrub: rc=$rc $out"
cp "$AF0" "$AF"
fi

if part project; then
cp "$AF0" "$AF"   # the original answers (in the part project the runs of a URL above changed them)
# --- qargi review widen: the lead accepts paths outside the SCOPE it set at local prepare. The record is appended to the run's line of the lead's registry (who, when,
# the old and the new scope, the reason); RUN/task.md and the member's manifest are never written; review check and review apply then accept the paths and say so.
WIDEN=${DA%/bin/qargi}/lib/review.sh   # the script bin/qargi runs for qargi review (the verb widen is its own branch of it)
widen() { "$WIDEN" widen "$@" 2>&1; }
regline() { jq -c --arg r "$(readlink -f "$1")" 'select(.run == $r)' "$T/s/local-runs.jsonl"; }
wstate() { regline "$1"; sha256sum "$1/task.md" "$1/out/manifest.json"; wc -l < "$T/s/audit.log"; }   # what a refusal must leave as it was
printf 'Touch the names only.\n' > "$T/task-widen.txt"
NR_ARGS=(--task-file "$T/task-widen.txt" --done true --scope internal/); RW1=$(newrun widen1); NR_ARGS=()
out=$($DA review check "$RW1/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "FAIL 2 path(s) outside SCOPE (internal/): docs/a.md, man/a.1" <<<"$out"; } && ok "(widen) a series outside the SCOPE of the task block fails the check" || no "widen, check before: rc=$rc $out"
touch "$T/s/audit.log"; w0=$(wstate "$RW1")
refused() { # WHAT PATTERN ARGS...: the widen is refused, the output matches PATTERN, and nothing changed
  local what=$1 pat=$2 o r; shift 2
  o=$(widen "$@"); r=$?
  { [ $r = 1 ] && grep -q -- "$pat" <<<"$o" && grep -q "refused \[widen-refused\]" <<<"$o" && [ "$(wstate "$RW1")" = "$w0" ]; } && ok "review widen refuses $what and changes nothing" || no "widen $what: rc=$r $o"
}
refused "an empty reason" "--why is empty" "$RW1" --scope docs --why "  "
refused "a reason with a line break" "control character" "$RW1" --scope docs --why "$(printf 'a\nb')"
refused "a pattern" "holds a pattern" "$RW1" --scope 'docs/*' --why "docs too"
refused "an absolute path" "a path inside the repository" "$RW1" --scope /etc --why "x"
refused "a path that climbs" "a path inside the repository" "$RW1" --scope ../x --why "x"
refused "the whole repository" "a path inside the repository" "$RW1" --scope . --why "x"
refused "the git directory" "git directory" "$RW1" --scope .git/hooks --why "x"
refused "a protected location" "a location the guard protects" "$RW1" --scope docs/.claude/skills/x --why "x"
refused "a directory that would hold a protected location" "a location the guard protects" "$RW1" --scope .claude --why "x"
refused "a path inside the scope already" "inside the SCOPE already" "$RW1" --scope internal/a.go --why "x"
o=$(QARGI_MEMBER_RUN=$RW1 "$WIDEN" widen "$RW1" --scope docs --why "x" 2>&1); r=$?
{ [ $r = 1 ] && grep -q "refused \[widen-lead-only\] qargi review widen is the lead's" <<<"$o" && [ "$(wstate "$RW1")" = "$w0" ]; } && ok "review widen refuses a call with the member mark and changes nothing" || no "widen member mark: rc=$r $o"
o=$(cd "$RW1/out" && "$WIDEN" widen "$RW1" --scope docs --why "x" 2>&1); r=$?
{ [ $r = 1 ] && grep -q "refused \[widen-lead-only\]" <<<"$o" && [ "$(wstate "$RW1")" = "$w0" ]; } && ok "review widen refuses a call made from a directory in the run and changes nothing" || no "widen in run: rc=$r $o"
o=$(widen "$RW1" --scope docs); r=$?; { [ $r = 2 ] && grep -q "usage: qargi review widen RUN_DIR" <<<"$o" && [ "$(wstate "$RW1")" = "$w0" ]; } && ok "review widen without --why is a usage error" || no "widen no why: rc=$r $o"
cp -r "$RW1" "$T/scr/qargi.wnreg1"
o=$(widen "$T/scr/qargi.wnreg1" --scope docs --why "x"); r=$?
{ [ $r != 0 ] && grep -q "registry names no run" <<<"$o" && [ "$(wstate "$RW1")" = "$w0" ]; } && ok "review widen refuses a directory the lead's registry does not name" || no "widen unregistered: rc=$r $o"
rm -rf "$T/scr/qargi.wnreg1"
RW0=$(newrun widen0)
o=$(widen "$RW0" --scope docs --why "x"); r=$?
{ [ $r != 0 ] && grep -q "records no SCOPE" <<<"$o" && [ "$(regline "$RW0" | jq -r 'has("scope_widened")')" = false ]; } && ok "review widen refuses a run whose task block records no SCOPE" || no "widen no scope: rc=$r $o"
# a write that fails during the rewrite of the registry (the file size limit here, as a full file system would) is never renamed over it: the registry, the
# run and the audit log stay as they were, and no temporary file is left
[ "$(stat -c %s "$T/s/local-runs.jsonl")" -gt 1024 ] || no "(setup) the registry is not larger than 1 KiB: $(stat -c %s "$T/s/local-runs.jsonl")"
cp "$T/s/local-runs.jsonl" "$T/wreg.before"; w0=$(wstate "$RW1")
o=$(trap '' XFSZ; ulimit -f 1; widen "$RW1" --scope docs --why "x"); r=$?
{ [ $r = 1 ] && grep -q "could not record the widened scope in $T/s/local-runs.jsonl: nothing was changed" <<<"$o" && cmp -s "$T/wreg.before" "$T/s/local-runs.jsonl" \
  && [ -z "$(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp*')" ] && [ "$(wstate "$RW1")" = "$w0" ]; } \
  && ok "review widen whose rewrite of the registry fails leaves the registry, the run and the audit log as they were and no temporary file" \
  || no "widen, failed write: rc=$r $o; registry: $(cmp "$T/wreg.before" "$T/s/local-runs.jsonl" 2>&1); left: $(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp*')"
# the signal of the limit not ignored: the writer it ends leaves no temporary file either
o=$(ulimit -c 0; ulimit -f 1; widen "$RW1" --scope docs --why "x"); r=$?
{ [ $r = 1 ] && grep -q "could not record the widened scope" <<<"$o" && cmp -s "$T/wreg.before" "$T/s/local-runs.jsonl" \
  && [ -z "$(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp*')" ] && [ "$(wstate "$RW1")" = "$w0" ]; } \
  && ok "and so does one whose writer the signal of the file size limit ends" \
  || no "widen, write ended by SIGXFSZ: rc=$r $o; registry: $(cmp "$T/wreg.before" "$T/s/local-runs.jsonl" 2>&1); left: $(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp*')"
rm -f "$T/wreg.before" "$T"/s/local-runs.jsonl.tmp*
# a read of the registry that fails midway (a cat shim gives the lines up to the run's and then fails, as a read error of the file system would end it) is never
# taken for its end: the rewrite of the prefix is not renamed over the registry, which keeps the lines of the runs after it, and no temporary file is left
mkdir -p "$T/catshim"; REALCAT=$(command -v cat)
printf '#!/usr/bin/env bash\nREALCAT=%q\n' "$REALCAT" > "$T/catshim/cat"
cat >> "$T/catshim/cat" <<'S'
if [ -n "${CAT_FAIL_FILE:-}" ] && [ "${!#}" = "$CAT_FAIL_FILE" ]; then awk -v p="$CAT_FAIL_AT" '{ print } index($0, p) { exit }' "$CAT_FAIL_FILE"; exit 1; fi
exec "$REALCAT" "$@"
S
chmod +x "$T/catshim/cat"
[ "$(grep -n -F "\"run\":\"$(readlink -f "$RW1")\"" "$T/s/local-runs.jsonl" | cut -d: -f1)" -lt "$(wc -l < "$T/s/local-runs.jsonl")" ] || no "(setup) the line of $RW1 is the registry's last"
cp "$T/s/local-runs.jsonl" "$T/wreg.before"; w0=$(wstate "$RW1")
o=$(PATH=$T/catshim:$PATH CAT_FAIL_FILE=$T/s/local-runs.jsonl CAT_FAIL_AT="$(readlink -f "$RW1")" widen "$RW1" --scope docs --why "x"); r=$?
{ [ $r = 1 ] && grep -q "could not record the widened scope in $T/s/local-runs.jsonl: nothing was changed" <<<"$o" && cmp -s "$T/wreg.before" "$T/s/local-runs.jsonl" \
  && [ -z "$(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp*')" ] && [ "$(wstate "$RW1")" = "$w0" ]; } \
  && ok "review widen whose read of the registry fails midway leaves the registry byte for byte, the run and the audit log as they were and no temporary file" \
  || no "widen, failed read: rc=$r $o; registry: $(cmp "$T/wreg.before" "$T/s/local-runs.jsonl" 2>&1); left: $(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp*')"
rm -f "$T/wreg.before" "$T"/s/local-runs.jsonl.tmp*
# a rewrite whose callback reaps the children of the shell (wait without a pid; under load bash itself loses the status of a reader that ends early) still
# succeeds: no reader of the registry is waited for once the lines are handed over, so the status of none can be lost ("not a child of this shell")
cp "$T/s/local-runs.jsonl" "$T/wreg.before"
o=$(bash -c '. "$1/lib/lib.sh"; DA_STATE=$2; reap() { wait; hit=1; }; reg_rewrite --hit reap' _ "${DA%/bin/qargi}" "$T/s" 2>&1); r=$?
{ [ $r = 0 ] && [ -z "$o" ] && cmp -s "$T/wreg.before" "$T/s/local-runs.jsonl" && [ -z "$(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp*')" ]; } \
  && ok "a registry rewrite whose callback reaps the shell's children succeeds and writes every line back, byte for byte" \
  || no "rewrite, callback reaps: rc=$r $o; registry: $(cmp "$T/wreg.before" "$T/s/local-runs.jsonl" 2>&1); left: $(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp*')"
rm -f "$T/wreg.before" "$T"/s/local-runs.jsonl.tmp*
# the widening: recorded with who, when, the old and the new scope and the reason; a path inside the scope already is named, not added
out=$(QARGI_LEAD=lead-a widen "$RW1" --scope docs --scope ./man/a.1 --scope internal/a.go --why "the docs and the manual page describe the period rule"); rc=$?
rec=$(regline "$RW1" | jq -c '.scope_widened')
{ [ $rc = 0 ] && grep -q "widened the SCOPE of $RW1 by lead-a: added docs, man/a.1" <<<"$out" && grep -q "inside the SCOPE already, not added: internal/a.go" <<<"$out" \
  && [ "$(jq -c '[.[] | {by, old, new, added, why}]' <<<"$rec")" = '[{"by":"lead-a","old":["internal/"],"new":["internal/","docs","man/a.1"],"added":["docs","man/a.1"],"why":"the docs and the manual page describe the period rule"}]' ] \
  && [ -n "$(jq -r '.[0].at' <<<"$rec")" ]; } && ok "review widen records who, when, the old and the new scope and the reason in the run's registry line" || no "widen: rc=$rc $out; record: $rec"
{ [ "$(sha256sum "$RW1/task.md" "$RW1/out/manifest.json")" = "$(sed -n '2,3p' <<<"$w0")" ] && grep -q '^SCOPE: internal/$' "$RW1/task.md"; } && ok "and writes neither the task block nor the member's manifest" || no "widen wrote the run: $(cat "$RW1/task.md")"
tail -n 1 "$T/s/audit.log" | jq -e '.verb == "review:widen" and (.detail | contains("+docs,man/a.1")) and (.detail | contains("period rule"))' >/dev/null && ok "and leaves an audit line" || no "widen audit: $(tail -n 1 "$T/s/audit.log")"
out=$($DA review check "$RW1/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "^scope widened by lead-a at .*: added docs, man/a.1; why: the docs and the manual page describe the period rule$" <<<"$out" && ! grep -q "outside SCOPE" <<<"$out"; } \
  && ok "review check then passes and says the scope was widened, by whom and why" || no "widen, check after: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=$RW1 "$DA" review check "$RW1/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "outside SCOPE" <<<"$out" && ! grep -q "scope widened" <<<"$out"; } && ok "a member's own check does not read the lead's record" || no "widen, member check: rc=$rc $out"
NR_ARGS=(--task-file "$T/task-widen.txt" --done true --scope internal/); RW2=$(newrun widen2); NR_ARGS=()
out=$(QARGI_SCOPE_WIDENED='[{"by":"x","added":["docs","man"],"why":"x"}]' "$DA" review check "$RW2/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "outside SCOPE" <<<"$out" && ! grep -q "scope widened" <<<"$out"; } && ok "a widening in the caller's environment is not believed" || no "widen, inherited variable: rc=$rc $out"
wwhy=$'the na\xc3\xafve rule, in a reason of more bytes than characters'   # the rewrite counts the bytes it writes
out=$(widen "$RW2" --scope docs --why "$wwhy"); rc=$?
{ [ $rc = 0 ] && [ "$(regline "$RW2" | jq -r '.scope_widened[0].why')" = "$wwhy" ] && [ -z "$(find "$T/s" -maxdepth 1 -name 'local-runs.jsonl.tmp.*')" ]; } \
  && ok "review widen records a reason with characters of more than one byte" || no "widen, multibyte reason: rc=$rc $out"
# the audit line cannot be written after the registry took the record (a directory where the audit log is): the widening stays recorded, and the verb says so on
# standard error with the record, then ends with 1
wa0=$(grep -c review:widen "$T/s/audit.log"); mv "$T/s/audit.log" "$T/audit.keep"; mkdir "$T/s/audit.log"
out=$(widen "$RW2" --scope README.md --why "the audit log is gone"); rc=$?
rmdir "$T/s/audit.log"; mv "$T/audit.keep" "$T/s/audit.log"
wr2=$(regline "$RW2" | jq -c '.scope_widened[1]')
{ [ $rc = 1 ] && [ "$(jq -r '.added[0]' <<<"$wr2")" = README.md ] && grep -qF "stays recorded (review check and review apply honour it), but its audit line could not be written to $T/s/audit.log; the record: $wr2" <<<"$out" \
  && grep -q "widened the SCOPE of $RW2" <<<"$out" && [ "$(grep -c review:widen "$T/s/audit.log")" = "$wa0" ]; } \
  && ok "review widen whose audit line cannot be written says the widening stays recorded, with the record, and ends with 1" || no "widen, audit fails: rc=$rc $out; $wr2"
out=$(widen "$RW1" --scope docs/a.md --why "again"); rc=$?
{ [ $rc != 0 ] && grep -q "inside the SCOPE already" <<<"$out" && [ "$(regline "$RW1" | jq '.scope_widened | length')" = 1 ]; } && ok "a widening run again finds the paths inside the scope and records nothing" || no "widen again: rc=$rc $out"
out=$($DA review apply "$RW1" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/widen1")" = 2 ] && grep -q "^scope widened by lead-a" <<<"$out"; } && ok "review apply takes the widened scope and says so" || no "widen apply: rc=$rc $out"
w1=$(regline "$RW1")
out=$(widen "$RW1" --scope README.md --why "more"); rc=$?
{ [ $rc != 0 ] && grep -q "was applied" <<<"$out" && [ "$(regline "$RW1")" = "$w1" ]; } && ok "review widen refuses a run that was applied and changes nothing" || no "widen applied: rc=$rc $out"
# --from-saved: the record is the registry's, so it holds for the saved copy when the run directory is gone
NR_ARGS=(--task-file "$T/task-widen.txt" --done true --scope internal/); RW3=$(newrun widen3); NR_ARGS=(); IW3=$(basename "$RW3")
$DA local verify "$RW3" >/dev/null 2>&1 || no "(setup) verify $RW3"
widen "$RW3" --scope docs/a.md --scope man --why "saved copy" >/dev/null || no "(setup) widen $RW3"
rm -rf "$RW3"
out=$($DA review apply --from-saved "$IW3" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(git -C "$A" rev-list --count "$dev..agent/widen3")" = 2 ] && grep -q "^scope widened by .*: added docs/a.md, man; why: saved copy$" <<<"$out"; } && ok "review apply --from-saved takes the widened scope too" || no "widen from-saved: rc=$rc $out"
# a closed run and a cleaned one are refused
NR_ARGS=(--task-file "$T/task-widen.txt" --done true --scope internal/); RW4=$(newrun widen4); RW5=$(newrun widen5); NR_ARGS=()
$DA local verify "$RW4" >/dev/null 2>&1 && $DA local close "$RW4" --applied-by-am >/dev/null 2>&1 || no "(setup) close $RW4"
w4=$(regline "$RW4"); out=$(widen "$RW4" --scope docs --why "x"); rc=$?
{ [ $rc != 0 ] && grep -q "is closed" <<<"$out" && [ "$(regline "$RW4")" = "$w4" ]; } && ok "review widen refuses a closed run and changes nothing" || no "widen closed: rc=$rc $out"
$DA local clean "$RW5" --discard >/dev/null 2>&1 || no "(setup) clean $RW5"
w5=$(regline "$RW5"); out=$(widen "$RW5" --scope docs --why "x"); rc=$?
{ [ $rc != 0 ] && grep -q "is not a run directory" <<<"$out" && [ "$(regline "$RW5")" = "$w5" ] && [ ! -e "$RW5" ]; } && ok "review widen refuses a cleaned run and changes nothing" || no "widen cleaned: rc=$rc $out"
# a widened directory never takes a new protected location: review check fails a path of the series inside SCOPE only through a widened path that lies in a
# project's installed skills or agent definitions (what the series adds, both sides of a rename); review_check.py is given the records as review.sh gives them
RCK=${DA%/bin/qargi}/lib/review_check.py
WREC='[{"by":"lead","at":"t","added":["tools"],"why":"w"}]'
WP=$T/wprot; git init -q -b main "$WP/r"
( cd "$WP/r" || exit 1; git config user.name t; git config user.email t@example.net
  mkdir -p internal tools/.claude/agents; echo a > internal/a.go; echo t > tools/t.md; echo g > tools/.claude/agents/g.md; git add -A; git commit -q -m base )
wb=$(git -C "$WP/r" rev-parse HEAD)
wseries() { # NAME -> WP/NAME/out holds the series wb..HEAD of WP/r (renames found), with its manifest; WP/NAME/task.md has the SCOPE internal/
  mkdir -p "$WP/$1/out/patches"; printf 'TASK: x\nSCOPE: internal/\n\nDONE: true\n' > "$WP/$1/task.md"
  ( cd "$WP/r" || exit 1; BASE=$wb; git format-patch -q -M -o "$WP/$1/out/patches" "$wb..HEAD"; manifest "$WP/$1/out"; echo "# s" > "$WP/$1/out/series.md" )
}
( cd "$WP/r" || exit 1; echo b >> internal/a.go; mkdir -p tools/.claude/skills/x; echo s > tools/.claude/skills/x/SKILL.md; git add -A
  mk "tools: add a skill" "A new skill below the widened directory." "2026-10-27T10:00:00" )
wseries add
out=$(QARGI_SCOPE_WIDENED=$WREC python3 -I "$RCK" "$WP/add/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^scope widened by lead" <<<"$out" && grep -q "^FAIL 1 path(s) inside SCOPE only through qargi review widen lie in a location the guard protects (installed skills or agent definitions): tools/.claude/skills/x/SKILL.md;" <<<"$out"; } \
  && ok "review check fails a skill the series adds below a widened directory" || no "widen, new skill: rc=$rc $out"
out=$(QARGI_SCOPE_WIDENED='[]' python3 -I "$RCK" "$WP/add/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "outside SCOPE (internal/): tools/.claude/skills/x/SKILL.md" <<<"$out" && ! grep -q "only through qargi review widen" <<<"$out"; } && ok "without the widening the path is outside SCOPE, as before" || no "widen, new skill, no record: rc=$rc $out"
git -C "$WP/r" reset -q --hard "$wb"
( cd "$WP/r" || exit 1; git mv tools/.claude/agents/g.md internal/g.md; mk "internal: take the agent file" "Moved out of the agents directory." "2026-10-27T10:00:00" )
wseries renfrom
out=$(QARGI_SCOPE_WIDENED=$WREC python3 -I "$RCK" "$WP/renfrom/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^FAIL 1 path(s) inside SCOPE only through qargi review widen lie in a location the guard protects (installed skills or agent definitions): tools/.claude/agents/g.md;" <<<"$out"; } \
  && ok "and the old side of a rename out of a protected directory" || no "widen, rename from: rc=$rc $out"
git -C "$WP/r" reset -q --hard "$wb"
( cd "$WP/r" || exit 1; git mv internal/a.go tools/.claude/agents/a.md; mk "tools: an agent file" "Moved into the agents directory." "2026-10-27T10:00:00" )
wseries rento
out=$(QARGI_SCOPE_WIDENED=$WREC python3 -I "$RCK" "$WP/rento/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^FAIL 1 path(s) inside SCOPE only through qargi review widen lie in a location the guard protects (installed skills or agent definitions): tools/.claude/agents/a.md;" <<<"$out"; } \
  && ok "and the new side of a rename into one" || no "widen, rename to: rc=$rc $out"
git -C "$WP/r" reset -q --hard "$wb"
( cd "$WP/r" || exit 1; echo u >> tools/t.md; git add -A; mk "tools: a plain file" "Below the widened directory, outside any protected location." "2026-10-27T10:00:00" )
wseries plain
out=$(QARGI_SCOPE_WIDENED=$WREC python3 -I "$RCK" "$WP/plain/out" 2>&1); rc=$?
[ $rc = 0 ] && ok "a plain path below the widened directory passes" || no "widen, plain path: rc=$rc $out"
# the paths of a patch are read as git reads them: a name with a space, a tab or a character that is not ASCII (git quotes the last two), and both sides of a
# quoted rename, are checked against SCOPE (internal/) like any other; and the protected-location check of a widened scope sees the same paths
qpath() { # NAME RC PATTERN WHAT [WIDENED]: the series wb..HEAD of WP/r, checked, has exit status RC and (for 1) prints PATTERN; the case is reset
  local o r f; wseries "$1"
  if [ -n "${QENC:-}" ]; then for f in "$WP/$1"/out/patches/*.patch; do menc "$f" "$QENC"; done; fi
  o=$(QARGI_SCOPE_WIDENED=${5:-[]} python3 -I "$RCK" "$WP/$1/out" 2>&1); r=$?
  { [ "$r" = "$2" ] && { [ "$2" = 0 ] || grep -qF -- "$3" <<<"$o"; }; } && ok "$4" || no "$4: rc=$r $o"
  git -C "$WP/r" reset -q --hard "$wb"
}
qadd() { ( cd "$WP/r" || exit 1; mkdir -p "$(dirname "$1")"; echo n > "$1"; git add -A; mk "add a file" "A file whose name git quotes or splits." "2026-10-27T10:00:00" ); }
qmv() { ( cd "$WP/r" || exit 1; mkdir -p "$(dirname "$2")"; git mv "$1" "$2"; mk "move a file" "A rename whose names git quotes." "2026-10-27T10:00:00" ); }
git -C "$WP/r" reset -q --hard "$wb"
qadd ".claude/skills/x y/SKILL.md"; qpath qsp1 1 "outside SCOPE (internal/): .claude/skills/x y/SKILL.md;" "a new path with a space outside SCOPE fails"
qadd "internal/x y.go"; qpath qsp2 0 "" "a new path with a space inside SCOPE passes"
qadd $'docs/t\tb.md'; qpath qtab1 1 'outside SCOPE (internal/): "docs/t\tb.md";' "a new path with a tab outside SCOPE fails, the name shown quoted"
qadd $'internal/t\tb.go'; qpath qtab2 0 "" "a new path with a tab inside SCOPE passes"
qadd "docs/naïve.md"; qpath qna1 1 "outside SCOPE (internal/): docs/naïve.md;" "a new path that is not ASCII outside SCOPE fails"
qadd "internal/naïve.go"; qpath qna2 0 "" "a new path that is not ASCII inside SCOPE passes"
qmv internal/a.go "docs/é b.go"; qpath qmv1 1 "outside SCOPE (internal/): docs/é b.go;" "a quoted rename out of SCOPE fails on its new name"
qmv tools/t.md "internal/é b.md"; qpath qmv2 1 "outside SCOPE (internal/): tools/t.md;" "a quoted rename into SCOPE fails on its old name"
qmv internal/a.go "internal/é b.go"; qpath qmv3 0 "" "a quoted rename inside SCOPE passes"
qadd "tools/.claude/skills/x y/SKILL.md"
qpath qsp3 1 "lie in a location the guard protects (installed skills or agent definitions): tools/.claude/skills/x y/SKILL.md;" "a widened scope fails a protected path with a space" "$WREC"
mkdir -p "$WP/qbad/out/patches"; cp -r "$WP/plain/out/manifest.json" "$WP/plain/out/series.md" "$WP/qbad/out/"; printf 'TASK: x\nSCOPE: internal/\n\nDONE: true\n' > "$WP/qbad/task.md"
printf 'From 0 Mon Sep 17 00:00:00 2001\nFrom: t <t@example.net>\nDate: Tue, 27 Oct 2026 10:00:00 +0000\nSubject: [PATCH] tools: a plain file\n\nA mode change whose two names differ and hold a space.\n---\ndiff --git a/tools/a b b/tools/c d\nold mode 100644\nnew mode 100755\n' \
  > "$WP/qbad/out/patches/0001-tools-a-plain-file.patch"
out=$(QARGI_SCOPE_WIDENED=$WREC python3 -I "$RCK" "$WP/qbad/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^FAIL 0001-tools-a-plain-file.patch: the paths it touches cannot be read" <<<"$out"; } && ok "a patch whose paths cannot be read fails, inside a widened scope too" || no "unreadable paths: rc=$rc $out"
# a patch is read as git am reads it: git mailinfo undoes a base64 or quoted-printable Content-Transfer-Encoding of the body, so the diff it hides is checked
menc() { # FILE b64|qp: the mail FILE (git format-patch output) rewritten with its body in that encoding; qp breaks every line after three characters (dif=, f --git)
  python3 -I - "$1" "$2" <<'PY'
import base64, sys
p, how = sys.argv[1], sys.argv[2]
head, body = open(p, "rb").read().split(b"\n\n", 1)
head = [l for l in head.split(b"\n") if not l.lower().startswith((b"mime-version:", b"content-type:", b"content-transfer-encoding:"))]
head += [b"MIME-Version: 1.0", b"Content-Type: text/plain; charset=UTF-8", b"Content-Transfer-Encoding: " + (b"base64" if how == "b64" else b"quoted-printable")]
if how == "b64":
    body = base64.encodebytes(body)
else:
    lines = []
    for l in body.split(b"\n"):
        t = [chr(c) if 33 <= c <= 126 and c != 61 else "=%02X" % c for c in l]
        lines.append("=\n".join("".join(t[k:k + 3]) for k in range(0, len(t), 3)).encode())
    body = b"\n".join(lines)
open(p, "wb").write(b"\n".join(head) + b"\n\n" + body)
PY
}
QENC=b64; qadd ".claude/skills/x/SKILL.md"; qpath qb641 1 "outside SCOPE (internal/): .claude/skills/x/SKILL.md;" "a base64 body outside SCOPE fails"
qadd "internal/b.go"; qpath qb642 0 "" "a base64 body inside SCOPE passes"
QENC=qp; qadd ".claude/skills/x/SKILL.md"; qpath qqp1 1 "outside SCOPE (internal/): .claude/skills/x/SKILL.md;" "a quoted-printable body with soft line breaks outside SCOPE fails"
qadd "internal/b.go"; qpath qqp2 0 "" "a quoted-printable body inside SCOPE passes"; QENC=
mkdir -p "$WP/qdot/out/patches"; cp -r "$WP/plain/out/manifest.json" "$WP/plain/out/series.md" "$WP/qdot/out/"; printf 'TASK: x\nSCOPE: internal/\n\nDONE: true\n' > "$WP/qdot/task.md"
printf 'From 0 Mon Sep 17 00:00:00 2001\nFrom: t <t@example.net>\nDate: Tue, 27 Oct 2026 10:00:00 +0000\nSubject: [PATCH] tools: a plain file\n\nA path that climbs out of internal/.\n---\ndiff --git a/internal/../x b/internal/../x\nnew file mode 100644\n--- /dev/null\n+++ b/internal/../x\n@@ -0,0 +1 @@\n+x\n' \
  > "$WP/qdot/out/patches/0001-tools-a-plain-file.patch"
out=$(QARGI_SCOPE_WIDENED='[]' python3 -I "$RCK" "$WP/qdot/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^FAIL 0001-tools-a-plain-file.patch: 1 path(s) with a .. component (internal/../x)" <<<"$out"; } && ok "a path with a .. component fails" || no "dotdot path: rc=$rc $out"
# a patch file is a mail in mbox format, as git format-patch writes it: git am reads a file in another format in its own way (an StGit series names other patch
# files, which git am reads relative to the series' directory and this check never sees), so such a file fails with its format named, subject and body or not
mkdir -p "$WP/qfmt/out/patches"; cp -r "$WP/plain/out/manifest.json" "$WP/plain/out/series.md" "$WP/qfmt/out/"; printf 'TASK: x\nSCOPE: internal/\n\nDONE: true\n' > "$WP/qfmt/task.md"
for kf in '# This series applies on GIT commit 0123456789abcdef0123456789abcdef01234567|an StGit series file' '# HG changeset patch|a Mercurial patch'; do
  printf '%s\nSubject: [PATCH] tools: a plain file\n\nA file that git am does not read as a mail.\n---\n../../elsewhere.patch\n' "${kf%%|*}" > "$WP/qfmt/out/patches/0001-tools-a-plain-file.patch"
  out=$(QARGI_SCOPE_WIDENED='[]' python3 -I "$RCK" "$WP/qfmt/out" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q "^FAIL 0001-tools-a-plain-file.patch: ${kf#*|}.*, not a mail in mbox format (git format-patch output)" <<<"$out"; } \
    && ok "a patch file that is ${kf#*|}, not a mail in mbox format, fails with its format named" || no "format ${kf#*|}: rc=$rc $out"
done
# and git am itself reads every patch file of review apply and of the scrub as a mail in mbox format (--patch-format=mbox), never by the format it detects: an
# StGit series given to apply_series directly (past the check above) is refused, where git am that detected the format applied the patch files the series lists
SA=$T/stgit; mkdir -p "$SA/s"; git init -q -b main "$SA/r"; git -C "$SA/r" config user.name t; git -C "$SA/r" config user.email t@example.net
echo a > "$SA/r/a"; git -C "$SA/r" add a; git -C "$SA/r" commit -q -m base
echo b > "$SA/r/b"; git -C "$SA/r" add b; git -C "$SA/r" commit -q -m "tools: add b"
git -C "$SA/r" format-patch -q -o "$SA/s" HEAD~1; git -C "$SA/r" reset -q --hard HEAD~1; sa0=$(git -C "$SA/r" rev-parse HEAD)
printf '# This series applies on GIT commit %s\n0001-tools-add-b.patch\n' "$sa0" > "$SA/s/series"
out=$(eval "$(sed -n '/^apply_series() {$/,/^}$/p' "$WIDEN")"; fail='' failmsg=''; sha=$sa0 AUTH_MODE='' AUTH='' apply_series "$SA/r" "$SA/s/series"; printf '%s|%s' "$fail" "$failmsg")
{ [ "$out" = "$SA/s/series|series does not apply on $sa0" ] && [ "$(git -C "$SA/r" rev-parse HEAD)" = "$sa0" ] && [ -z "$(git -C "$SA/r" status --porcelain)" ] && [ ! -e "$SA/r/b" ]; } \
  && ok "apply_series hands git am an StGit series, which git am refuses as a mail in mbox format, leaving the worktree as it was" || no "stgit series to git am: $out; HEAD $(git -C "$SA/r" log --oneline -1)"
n=$(grep -cE '[[:space:]]am -q ' "$WIDEN"); m=$(grep -E '[[:space:]]am -q ' "$WIDEN" | grep -c -- ' --patch-format=mbox ')
{ [ "$n" = 2 ] && [ "$m" = 2 ]; } && ok "both git am of lib/review.sh (review apply and the scrub) read a patch file as a mail in mbox format" || no "git am without --patch-format=mbox: $m of $n"
# end to end: a run whose series adds a skill below a directory widened with qargi review widen is refused by review check and by review apply
NR_ARGS=(--task-file "$T/task-widen.txt" --done true --scope internal/); RW7=$(newrun widen7); NR_ARGS=()
( cd "$RW7/clone" || exit 1; export GIT_AUTHOR_NAME=agent GIT_AUTHOR_EMAIL=agent@example.invalid GIT_COMMITTER_NAME=agent GIT_COMMITTER_EMAIL=agent@example.invalid
  mkdir -p plugins/.claude/skills/x; echo s > plugins/.claude/skills/x/SKILL.md; git add -A; mk "plugins: add a skill" "A skill below the directory the lead widens to." "2026-10-27T10:40:00"
  BASE=$(git rev-parse HEAD~3); rm -f "$RW7"/out/patches/*.patch; git format-patch -q -o "$RW7/out/patches" "$BASE..HEAD"; manifest "$RW7/out" )
out=$(widen "$RW7" --scope docs --scope man --scope plugins --why "the lead accepts the plugins directory"); rc=$?
[ $rc = 0 ] || no "(setup) widen $RW7: rc=$rc $out"
out=$($DA review check "$RW7/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "lie in a location the guard protects (installed skills or agent definitions): plugins/.claude/skills/x/SKILL.md" <<<"$out"; } \
  && ok "review check of a widened run fails a skill its series adds below the widened directory" || no "widen e2e check: rc=$rc $out"
out=$($DA review apply "$RW7" 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "lie in a location the guard protects" <<<"$out" && nobranch agent/widen7; } && ok "and review apply refuses it, making no branch" || no "widen e2e apply: rc=$rc $out"
# end to end through bin/qargi: qargi review widen reaches the verb (not the usage of qargi review), and the check it fails before passes after
NR_ARGS=(--task-file "$T/task-widen.txt" --done true --scope internal/); RW8=$(newrun widen8); NR_ARGS=()
out=$($DA review check "$RW8/out" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "outside SCOPE (internal/): docs/a.md, man/a.1" <<<"$out"; } || no "(qargi review widen) check before: rc=$rc $out"
out=$(QARGI_LEAD=lead-b "$DA" review widen "$RW8" --scope docs --scope man --why "the docs describe the rule" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "widened the SCOPE of $RW8 by lead-b: added docs, man" <<<"$out" && [ "$(regline "$RW8" | jq -c '.scope_widened[0].added')" = '["docs","man"]' ]; } \
  && ok "qargi review widen runs the verb through bin/qargi and records the widening" || no "qargi review widen: rc=$rc $out"
out=$($DA review check "$RW8/out" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "^scope widened by lead-b at .*: added docs, man; why: the docs describe the rule$" <<<"$out" && ! grep -q "outside SCOPE" <<<"$out"; } \
  && ok "and qargi review check of the run passes after it" || no "qargi review widen, check after: rc=$rc $out"
# a directory that holds a protected location at the run's base is refused (last: it moves develop, which the runs above were prepared from)
WC=$T/wclone; git clone -q "$A" "$WC"; git -C "$WC" checkout -q develop; mkdir -p "$WC/tools/.claude/skills/x"; echo s > "$WC/tools/.claude/skills/x/SKILL.md"
git -C "$WC" add -A; git -C "$WC" -c user.name=lead -c user.email=lead@example.net commit -q -m "tools"; git -C "$A" fetch -q "$WC" develop:develop
NR_ARGS=(--task-file "$T/task-widen.txt" --done true --scope internal/); RW6=$(newrun widen6); NR_ARGS=()
w6=$(regline "$RW6"); out=$(widen "$RW6" --scope tools --why "x"); rc=$?
{ [ $rc != 0 ] && grep -q "holds tools/.claude/skills/x/SKILL.md at the run's base" <<<"$out" && [ "$(regline "$RW6")" = "$w6" ]; } \
  && ok "review widen refuses a directory that holds a protected location at the run's base" || no "widen protected holder: rc=$rc $out"
# a run of a repository URL records no local path: its base tree is read in the repository of its project (the one whose repo.url is the run's URL), and
# a base tree that cannot be read there is a refusal that changes nothing. No network: git rewrites the URL to the lead's repository (url.insteadOf).
WURL=https://example.invalid/app.git; GCFGW=$T/gitcfg-widen; GCFGW0=$GIT_CONFIG_GLOBAL
git config --file "$GCFGW" "url.file://$A.insteadOf" "$WURL"; export GIT_CONFIG_GLOBAL=$GCFGW
wans() { setans '.models = {provider: {local: "claude-code", cloud: "claude-platform"}} | .repo.url = "'"$1"'"'"${2:+ | .repo.path = \"$2\"}"; }
wans "$WURL"
NR_SRC=(--repo-url "$WURL"); NR_ARGS=(--task-file "$T/task-widen.txt" --done true --scope internal/); RWU=$(newrun widenurl); RWU2=$(newrun widenurl2); NR_SRC=(--repo "$A"); NR_ARGS=()
{ [ -z "$(regline "$RWU" | jq -r '.repo // empty')" ] && [ "$(regline "$RWU" | jq -r '.url')" = "$WURL" ] && [ "$(regline "$RWU" | jq -r '.project')" = app ]; } \
  || no "(setup) $RWU is not a run of the URL of app: $(regline "$RWU")"
w0=$(wstate "$RWU"); out=$(widen "$RWU" --scope tools --why "x"); rc=$?
{ [ $rc = 1 ] && grep -q "holds tools/.claude/skills/x/SKILL.md at the run's base" <<<"$out" && [ "$(wstate "$RWU")" = "$w0" ]; } \
  && ok "review widen reads the base tree of a run of a URL in its project's repository and refuses a directory that holds a protected location there" \
  || no "widen url protected holder: rc=$rc $out"
out=$(widen "$RWU" --scope docs --why "the docs describe the rule"); rc=$?
{ [ $rc = 0 ] && [ "$(regline "$RWU" | jq -c '.scope_widened[0].added')" = '["docs"]' ]; } && ok "and widens it to a directory that holds none" || no "widen url plain: rc=$rc $out"
wans https://example.invalid/other.git
w0=$(wstate "$RWU2"); out=$(widen "$RWU2" --scope docs --why "x"); rc=$?
{ [ $rc = 1 ] && grep -q "not from the repository of app (https://example.invalid/other.git), so its base tree cannot be read: nothing was changed" <<<"$out" && [ "$(wstate "$RWU2")" = "$w0" ]; } \
  && ok "review widen refuses a run of a URL whose project has another repository URL, and changes nothing" || no "widen url other: rc=$rc $out"
git init -q -b master "$T/wempty"; wans "$WURL" "$T/wempty"
out=$(widen "$RWU2" --scope docs --why "x"); rc=$?
{ [ $rc = 1 ] && grep -q "cannot read the tree of the base commit" <<<"$out" && [ "$(wstate "$RWU2")" = "$w0" ]; } \
  && ok "review widen refuses a run of a URL whose base commit is not in its project's repository, and changes nothing" || no "widen url unreadable: rc=$rc $out"
regset "$RWU2" '.project = ""'; wans "$WURL"; w0=$(wstate "$RWU2")
out=$(widen "$RWU2" --scope docs --why "x"); rc=$?
{ [ $rc = 1 ] && grep -q "names no stored project for it, so its base tree cannot be read: nothing was changed" <<<"$out" && [ "$(wstate "$RWU2")" = "$w0" ]; } \
  && ok "review widen refuses a run of a URL that records no project, and changes nothing" || no "widen url no project: rc=$rc $out"
cp "$AF0" "$AF"; export GIT_CONFIG_GLOBAL=$GCFGW0
fi
exit $fail

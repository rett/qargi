#!/usr/bin/env bash
# local list and local clean over many runs: the work done once for all of them, what clean --applied keeps of a legacy run, and clean --applied
# --legacy.
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
umask 077
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_DATE
T=$(mktemp -d); trap 'kill_bg; rm -rf "$T" "$HERMETIC"' EXIT; fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm
S=$T/s; DA="$ROOT/bin/qargi"; REPO=$T/r; SCR=$T/scr
mkdir -p "$T/c/projects" "$T/shm" "$SCR" "$T/log"
LC="git -c user.name=t -c user.email=t@example.net"
git init -q -b main "$REPO" && $LC -C "$REPO" commit -q --allow-empty -m one
git init -q --bare "$T/remote.git" && git -C "$REPO" remote add origin "$T/remote.git" && git -C "$REPO" push -q origin main
jq -n --arg p "$REPO" '{schema:1,project:"bulkproj",repo:{url:"https://github.com/example/bulkproj",path:$p,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/bulkproj.json"

# --- the synthetic runs
newrun() {   # SLUG [SCRATCH [BASE]] -> the run directory: a lifecycle run with one commit, a manifest and a report, verified
  local o r g c
  o=$($DA local prepare --done true --repo "$REPO" --base "${3:-main}" --slug "$1" --scratch "${2:-$SCR}" 2>/dev/null) || return 1
  r=$(sed -n '1,/^$/s/^RUN=//p' <<<"$o"); g=$(sed -n '1,/^$/s/^GIT=//p' <<<"$o"); c=$(sed -n '1,/^$/s/^CLONE=//p' <<<"$o")
  echo "$1" > "$c/f-$1"; "$g" -C "$c" add "f-$1"; "$g" -C "$c" commit -q -m "work $1"
  echo '{}' > "$r/out/manifest.json"; echo r > "$r/out/report.md"
  $DA local verify "$r" >/dev/null 2>&1 || return 1
  echo "$r"
}
legacy() {   # RUN -> turns it into the run an older qargi made: no marker in its registry line, no attempt state, no attempt in the saved copy
  local id=${1##*/}
  jq -c --arg r "$1" 'if .run == $r then del(.lifecycle) else . end' "$S/local-runs.jsonl" > "$S/lr.new" && mv "$S/lr.new" "$S/local-runs.jsonl" && chmod 600 "$S/local-runs.jsonl"
  rm -rf "$S/attempts/$id" "$S/runs/$id/attempt"
  [ ! -f "$S/runs/$id/record.json" ] || { jq -c 'del(.lifecycle)' "$S/runs/$id/record.json" > "$S/runs/$id/record.new" && mv "$S/runs/$id/record.new" "$S/runs/$id/record.json"; }
}
stale() {   # RUN -> its baseline names a branch that is gone now, so the refs differ from what it recorded
  local f; for f in refs.before verified; do printf 'local refs/heads/oldgone 1111111111111111111111111111111111111111\n' >> "$1/$f"; done
}
chain=$(git -C "$REPO" rev-parse main)
applied() { # RUN [merged|unmerged] -> RUN/applied and the lead's apply record, the commit on feature/all (merged) or on no branch (unmerged)
  local sha
  sha=$($LC -C "$REPO" commit-tree -p "$chain" -m "applied ${1##*/}" "$(git -C "$REPO" rev-parse 'main^{tree}')")
  printf 'agent/x %s now\n' "$sha" > "$1/applied"
  mkdir -p "$S/apply"; chmod 700 "$S/apply"
  jq -nc --arg run "$1" --arg tip "$sha" '{schema:1,run:$run,branch:"agent/x",tip:$tip,status:"done"}' > "$S/apply/${1##*/}.json"
  if [ "${2:-merged}" = merged ]; then chain=$sha; git -C "$REPO" update-ref refs/heads/feature/all "$sha"; fi
}
LM1=$(newrun lm1); LM2=$(newrun lm2); LU1=$(newrun lu1); LO1=$(newrun lo1); LN1=$(newrun ln1); LX1=$(newrun lx1); LV1=$(newrun lv1); LK1=$(newrun lk1)
[ -n "$LM1" ] && [ -n "$LK1" ] && ok "(setup) eight runs prepared and verified" || { no "setup: runs not made"; exit 1; }
# LM1, LM2: legacy, applied and merged, refs changed since   LU1: legacy, applied, not merged, refs changed   LO1: legacy, open (never applied)
# LN1: legacy, applied and merged, refs unchanged           LX1: legacy, applied and merged, refs changed, a member alive   LV1: a lifecycle run, applied and merged
# LK1: legacy by its registry line, applied and merged, refs changed, but the lead's state still holds attempt state for it (a marker that was stripped)
for r in "$LM1" "$LM2" "$LU1" "$LO1" "$LN1" "$LX1" "$LK1"; do legacy "$r"; done
for r in "$LM1" "$LM2" "$LU1" "$LO1" "$LX1" "$LK1"; do stale "$r"; done
applied "$LM1"; applied "$LM2"; applied "$LU1" unmerged; applied "$LN1"; applied "$LX1"; applied "$LV1"; applied "$LK1"
mkdir -p "$S/attempts/$(basename "$LK1")"; chmod 700 "$S/attempts/$(basename "$LK1")"

# --- list: one process for the merged test of every applied run
python3_real=$(command -v python3)
mkdir -p "$T/shim"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s/log/python3"\nexec "%s" "$@"\n' "$T" "$python3_real" > "$T/shim/python3"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s/log/git"\nexec "%s" "$@"\n' "$T" "$(command -v git)" > "$T/shim/git"
chmod 755 "$T/shim/python3" "$T/shim/git"
: > "$T/log/python3"
out=$(PATH="$T/shim:$PATH" $DA local list --scratch "$SCR" 2>&1); rcl=$?
nm=$(grep -c 'merged[.]py' "$T/log/python3" || true)
{ [ $rcl = 0 ] && [ "$nm" = 1 ] && grep -q -- 'merged[.]py --batch' "$T/log/python3"; } \
  && ok "list asks lib/merged.py once for all the applied runs (one process, not one for each of them)" || no "list: rc=$rcl merged.py started $nm times: $(cat "$T/log/python3")"
{ [ "$(awk '$2=="lm1"{print $4,$5}' <<<"$out")" = "yes yes" ] && [ "$(awk '$2=="lu1"{print $4,$5}' <<<"$out")" = "yes no" ] && [ "$(awk '$2=="lo1"{print $4,$5}' <<<"$out")" = "no no" ] \
  && [ "$(awk '$2=="lv1"{print $4,$5}' <<<"$out")" = "yes yes" ] && [ "$(wc -l <<<"$out")" = 9 ]; } \
  && ok "and its rows say what they said: applied and merged of each run" || no "list rows: $out"
# merged.py --batch answers as the single call does, for the same runs: merged, not merged, no tip, an option-like word, an unknown repository
sha_m=$(cut -d' ' -f2 "$LM1/applied"); sha_u=$(cut -d' ' -f2 "$LU1/applied")
for pair in "$sha_m" "$sha_u" "--merged=HEAD" "abc1234" ""; do
  one=0; python3 -I "$ROOT/lib/merged.py" "$REPO" "$pair" --state "$S" >/dev/null 2>&1 || one=$?
  bat=$(printf '%s\0%s\0%s\0%s\0' "$REPO" "$pair" "" "" | python3 -I "$ROOT/lib/merged.py" --batch --state "$S" 2>/dev/null)
  [ "$one" = "$bat" ] && ok "merged.py --batch answers $one for '$pair', as the call for one run does" || no "batch '$pair': single $one, batch $bat"
done
bat=$(printf '%s\0%s\0%s\0%s\0' "$REPO" "$sha_m" "" '{"runs":{"owned_refs":["refs/heads/feature/*"]}}' | python3 -I "$ROOT/lib/merged.py" --batch --state "$S" 2>/dev/null)
one=0; python3 -I "$ROOT/lib/merged.py" "$REPO" "$sha_m" --state "$S" --answers '{"runs":{"owned_refs":["refs/heads/feature/*"]}}' >/dev/null 2>&1 || one=$?
[ "$one" = "$bat" ] && ok "and with the answers of the run (a ref the runtime owns settles nothing) the batch and the single call agree ($one)" || no "batch with answers: single $one, batch $bat"

# --- the registry: a field of a line is what jq says, whatever is in it
RT=$T/regt; mkdir -p "$RT/s"
printf '%s\n' '{"run":"/x/qargi.AAAAAA","slug":"a\tb","base":"main","answers":{"k":"v\\w"},"lifecycle":1}' 'not json' '{"run":"/x/qargi.BBBBBB","slug":"plain","tmpdir":"/t/d e","closed":"2026-01-01T00:00:00Z"}' \
  '{"run":"/x/qargi.AAAAAA","slug":"again","base":"dev"}' '{"run":5}' '{"run":"/x/qargi.CCCCCC","slug":7,"cleaned":"yes"}' '{"run":"/x/qargi.DDDDDD","slug":"d","lifecycle":1}' > "$RT/s/local-runs.jsonl"
chmod 600 "$RT/s/local-runs.jsonl"
cat > "$T/regtest.sh" <<'EOF'
. "$QARGI_TOOL/lib/lib.sh"
DA_STATE=$1
reg_load
printf 'rows %s\n' "${#LRUNS_ORDER[@]}"
for d in /x/qargi.AAAAAA /x/qargi.BBBBBB /x/qargi.CCCCCC /x/qargi.DDDDDD; do
  for k in slug base tmpdir closed cleaned lifecycle nosuch; do
    new=$(reg_get "$d" "$k"); old=$(jq -Rnr --arg r "$d" --arg k "$k" '[inputs | fromjson? | select(type == "object" and .run == $r)] | last // {} | if (.[$k] | type) == "string" then .[$k] else "" end' "$DA_STATE/local-runs.jsonl")
    [ "$new" = "$old" ] || echo "DIFF $d $k [$new] [$old]"
  done
done
reg_legacy /x/qargi.DDDDDD && echo "DDDDDD legacy" || echo "DDDDDD marked"
reg_legacy /x/qargi.AAAAAA && echo "AAAAAA legacy" || echo "AAAAAA marked"
reg_legacy /x/qargi.BBBBBB && echo "BBBBBB legacy" || echo "BBBBBB marked"
REG_BULK=1 reg_load
for d in /x/qargi.AAAAAA /x/qargi.BBBBBB; do for k in slug base tmpdir closed; do echo "$d $k $(reg_get "$d" "$k")"; done; done
a=''; reg_ans a /x/qargi.BBBBBB; printf 'answers of B [%s]\n' "$a"
EOF
out=$(QARGI_TOOL=$ROOT bash "$T/regtest.sh" "$RT/s" 2>&1)
{  grep -q '^rows 4$' <<<"$out" && ! grep -q '^DIFF' <<<"$out" && grep -q '^DDDDDD marked$' <<<"$out" && grep -q '^AAAAAA legacy$' <<<"$out" && grep -q '^BBBBBB legacy$' <<<"$out" && grep -q '^/x/qargi.AAAAAA slug again$' <<<"$out" \
  && grep -q '^/x/qargi.BBBBBB tmpdir /t/d e$' <<<"$out" && grep -q '^answers of B \[\]$' <<<"$out"; } \
  && ok "reg_get answers from one read of the registry as jq does for each field (a later line replaces an earlier, a bad line and a non-string are passed over, a value with a space is whole)" || no "registry: $out"

# more rows than one readlink is given: every path is resolved, in order, by a few calls
RB=$T/regb; mkdir -p "$RB"
jq -nc 'range(12001) | {run: "/x/gone/../qargi.\(.)", slug: "s\(.)"}' > "$RB/local-runs.jsonl"; chmod 600 "$RB/local-runs.jsonl"
printf '#!/bin/sh\necho call >> "%s/log/readlink"\nexec "%s" "$@"\n' "$T" "$(command -v readlink)" > "$T/shim/readlink"; chmod 755 "$T/shim/readlink"
cat > "$T/regbig.sh" <<'EOF'
. "$QARGI_TOOL/lib/lib.sh"
DA_STATE=$1
: > "$2"
reg_load
for d in "${LRUNS_ORDER[@]}"; do printf '%s %s\n' "$d" "${LRUNS[$d]}"; done
EOF
PATH="$T/shim:$PATH" QARGI_TOOL=$ROOT bash "$T/regbig.sh" "$RB" "$T/log/readlink" > "$T/regbig.out" 2>&1
jq -r '"/x/qargi.\(.slug[1:]) " + tojson' "$RB/local-runs.jsonl" > "$T/regbig.want"
ncall=$(wc -l < "$T/log/readlink"); rm -f "$T/shim/readlink"
{ cmp -s "$T/regbig.out" "$T/regbig.want" && [ "$ncall" = 3 ]; } && ok "a registry of 12001 rows is resolved in order by three readlinks" || no "large registry: $ncall readlinks, $(diff "$T/regbig.out" "$T/regbig.want" | head -5)"

# clean --stale over runs whose directory is gone: the fields of their rows come from the one read of the registry
RG=$T/regg; mkdir -p "$RG/s" "$RG/scr"
jq -nc --arg d "$RG/scr" 'range(40) | {run: "\($d)/qargi.\(100000 + .)", slug: "g\(.)", started: "2000-01-01T00:00:00Z"}' > "$RG/s/local-runs.jsonl"; chmod 600 "$RG/s/local-runs.jsonl"
printf '#!/bin/sh\necho call >> "%s/log/jq"\nexec "%s" "$@"\n' "$T" "$(command -v jq)" > "$T/shim/jq"; chmod 755 "$T/shim/jq"; : > "$T/log/jq"
out=$(PATH="$T/shim:$PATH" QARGI_STATE=$RG/s $DA local clean --stale 1 --scratch "$RG/scr" 2>&1); rc=$?
njq=$(wc -l < "$T/log/jq"); rm -f "$T/shim/jq"
{ [ $rc = 0 ] && [ "$(grep -c '^would drop the record of ' <<<"$out")" = 40 ] && [ "$njq" -lt 20 ]; } && ok "clean --stale plans 40 runs whose directory is gone with $njq jq" || no "clean --stale, gone runs (rc=$rc, $njq jq): $out"

# A later run reused agent/x. Its merged tip cannot vouch for LU1.
jq -nc --arg repo "$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)" --arg tip "$sha_m" \
  '{repo:$repo,ref:"refs/heads/agent/x",verb:"review:apply",new:$tip}' >> "$S/ref-journal.jsonl"
# --- clean --applied: the refs of the repository are asked once
: > "$T/log/git"
out=$(PATH="$T/shim:$PATH" $DA local clean --applied --scratch "$SCR" 2>&1); rca=$?
nls=$(grep -c 'ls-remote' "$T/log/git" || true)
{ [ "$nls" -le 2 ]; } && ok "clean --applied asks the repository's origin for its refs once for all the runs (ls-remote ran $nls times for eight runs)" || no "ls-remote ran $nls times"
[ ! -e "$LN1" ] && grep -q "^cleaned $LN1" <<<"$out" && ok "a legacy run whose refs are as it recorded and whose work is merged is cleaned, as before" || no "the clean legacy run: $out"
{ [ "$(jq -r --arg r "$LN1" 'select(.run == $r) | .cleaned // "" | length > 0' "$S/local-runs.jsonl")" = true ] \
  && grep -qE '^checks=[0-9]+\.[0-9]{3}s removal=[0-9]+\.[0-9]{3}s prune=[0-9]+\.[0-9]{3}s$' <<<"$(jq -r --arg r "$LN1" 'select(.run == $r) | .clean_timings // ""' "$S/local-runs.jsonl")"; } \
  && ok "a legacy run keeps its cleaned registry line, and the line records the seconds of the phases like a lifecycle run's" || no "legacy clean timings: $(jq -c --arg r "$LN1" 'select(.run == $r)' "$S/local-runs.jsonl")"
[ ! -e "$LV1" ] && grep -q "^cleaned $LV1" <<<"$out" && ok "so is a lifecycle run, as before" || no "the lifecycle run: $out"
one() { grep -c "^kept $1:" <<<"$out"; }
{ [ -d "$LM1" ] && [ "$(one "$LM1")" = 1 ] && grep -q "^kept $LM1: legacy run, refs changed or could not be compared since it was prepared; its work is merged: qargi local clean $LM1 --discard archives it and removes it\$" <<<"$out"; } \
  && ok "a legacy run kept for its refs gets one line: what is the matter, and the one command to run (clean RUN --discard, which archives it first)" || no "legacy reason: $out"
{ [ "$(one "$LU1")" = 1 ] && grep -q "^kept $LU1: legacy run, refs changed or could not be compared; merge of applied tip $sha_u is unconfirmed. Preserve it and inspect that commit\$" <<<"$out"; } \
  && ok "one that is not merged says that first" || no "unmerged legacy reason: $out"
{ [ "$(one "$LO1")" = 1 ] && grep -q "^kept $LO1: its work is not recorded applied\$" <<<"$out"; } && ok "a run never applied is kept as it was (open work)" || no "open run: $out"
{ grep -q "^kept $LK1: " <<<"$out" && ! grep -q "^kept $LK1: legacy run, refs changed" <<<"$out" && grep -q "private lifecycle evidence exists for an unmarked run" <<<"$out" && [ -d "$LK1" ]; } \
  && ok "a legacy run with private lifecycle evidence is left to clean, which names the evidence (it is not decided here)" || no "remnants run: $out"
grep -q "^kept $LX1: legacy run, refs changed" <<<"$out" && ok "a legacy run with a member alive is kept for its refs like the others (the bulk form is where liveness is asked)" || no "x run: $out"
{ ! grep "^kept $LM1" <<<"$out" | grep -q -e 'unmarked legacy run' -e 'writable snapshots' && [ "$(grep -c "$LM1" <<<"$out")" = 1 ] && [ "$(grep -c "$LU1" <<<"$out")" = 1 ]; } \
  && ok "no paragraph of warnings for a kept legacy run: one line each" || no "legacy warnings in the output: $out"
{ [ $rca = 1 ] && grep -q "^cleaned 2 run(s), kept 6\$" <<<"$out" && grep -q "^4 legacy run(s) kept for their refs: qargi local clean --applied --legacy --scratch $SCR plans archiving" <<<"$out"; } \
  && ok "the summary counts them and names the bulk form; the exit status is 1 as before" || no "summary (rc=$rca): $out"

# --- clean --applied --legacy: the usage errors, the plan, the approval
for bad in "--legacy" "--legacy --scratch $SCR" "--applied --legacy" "--applied --legacy --scratch $SCR $LM1" "--applied --legacy --discard --scratch $SCR" "--stale 5 --legacy --scratch $SCR" "--orphans --legacy" "--plan abc --scratch $SCR" "--approved go --applied --scratch $SCR --discard"; do
  # shellcheck disable=SC2086
  $DA local clean $bad >/dev/null 2>&1; rcb=$?
  { [ $rcb = 2 ] && [ -d "$LM1" ]; } && ok "clean $bad is a usage error and removes nothing" || no "clean $bad (rc=$rcb)"
done
QARGI_MEMBER_RUN=$LX1 spawn_bg sleep 600   # a member of LX1: a process that carries the run's mark in its environment
before=$(find "$SCR" "$S" -type f -printf '%p %T@ %s\n' | grep -v '/plans/' | sort | sha256sum)
out=$($DA local clean --applied --legacy --scratch "$SCR" 2>&1); rcp=$?; tok=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
{ [ $rcp = 0 ] && [ -n "$tok" ] && grep -q "^  $LM1  [0-9]* bytes\$" <<<"$out" && grep -q "^  $LM2  [0-9]* bytes\$" <<<"$out" && ! grep -q "^  $LU1 " <<<"$out" && ! grep -q "^  $LO1 " <<<"$out" \
  && ! grep -q "^  $LX1 " <<<"$out" && ! grep -q "$LV1" <<<"$out" && ! grep -q "$LK1" <<<"$out" && grep -q 'not in the plan: 1 applied and not merged' <<<"$out" && grep -q 'not in the plan: 1 with a runner or a member alive' <<<"$out" \
  && grep -q 'not in the plan: 1 with a lifecycle or private lifecycle evidence' <<<"$out" \
  && grep -q 'its worktree is clean and its commits can be inspected. The archive excludes the clone' <<<"$out" \
  && grep -q "archive its out/ .* to $S/runs-archive/NAME.tar.gz, read the archive back and check its size and its list of files, and only then remove the run" <<<"$out"; } \
  && ok "the plan names the applied and merged legacy runs with their sizes and says what is done to each; the unmerged, the open and the one with a member alive are not in it" || no "plan (rc=$rcp): $out"
{ [ "$before" = "$(find "$SCR" "$S" -type f -printf '%p %T@ %s\n' | grep -v '/plans/' | sort | sha256sum)" ] && [ ! -e "$S/runs-archive/$(basename "$LM1").tar.gz" ]; } \
  && ok "and the plan changes nothing (no archive, no run touched)" || no "the plan changed a file"
# a legacy_runs.py that fails is no "nobody is alive" (a copy of the tool whose helper fails)
mkdir -p "$T/tool"; tar --exclude=./.git -C "$ROOT" -cf - . | tar -C "$T/tool" -xf -
printf 'import sys\nsys.exit(1 if sys.argv[1:2] == ["live"] else 0)\n' > "$T/tool/lib/legacy_runs.py"
out=$("$T/tool/bin/qargi" local clean --applied --legacy --scratch "$SCR" 2>&1); rcb=$?
{ [ $rcb = 3 ] && grep -q 'could not tell which legacy runs have a runner or a member alive' <<<"$out" && ! grep -q 'plan token' <<<"$out" && [ -d "$LM1" ]; } \
  && ok "a liveness check that fails stops the plan (exit 3), with no plan and no token" || no "live fails (rc=$rcb): $out"
printf 'import sys\nsys.exit(1 if sys.argv[1:2] == ["size"] else 0)\n' > "$T/tool/lib/legacy_runs.py"
out=$("$T/tool/bin/qargi" local clean --applied --legacy --scratch "$SCR" 2>&1); rcb=$?
{ [ $rcb = 3 ] && grep -q 'could not measure the legacy runs' <<<"$out" && ! grep -q 'plan token' <<<"$out"; } && ok "so does a size that fails" || no "size fails (rc=$rcb): $out"
rm -rf "$T/tool"
$DA plan show "$tok" 2>&1 | grep -q 'local clean' && ok "the plan is kept as a record (qargi plan show TOKEN) for the verb local clean" || no "plan show: $($DA plan show "$tok" 2>&1 | head -3)"
$DA plan show "$tok" 2>&1 | grep -q 'bulkproj' && ok "its target names the project" || no "plan target: $($DA plan show "$tok" 2>&1 | head -5)"
out=$($DA local clean --applied --legacy --scratch "$SCR" --approved "go" 2>&1); rcs=$?
{ [ $rcs != 0 ] && [ -d "$LM1" ] && [ -d "$LM2" ]; } && ok "--approved without --plan removes nothing" || no "approved without plan (rc=$rcs): $out"
out=$($DA local clean --applied --legacy --scratch "$SCR" --plan 000000000000 --approved "go" 2>&1); rcs=$?
{ [ $rcs != 0 ] && [ -d "$LM1" ] && [ ! -e "$S/runs-archive" ]; } && ok "a wrong token removes nothing and archives nothing" || no "wrong token (rc=$rcs): $out"
out=$(QARGI_NESTED=1 $DA local clean --applied --legacy --scratch "$SCR" --approved "go" 2>&1); rcs=$?
{ [ $rcs != 0 ] && [ -d "$LM1" ]; } && ok "QARGI_NESTED does not stand in for the token" || no "nested (rc=$rcs): $out"
out=$(QARGI_MEMBER_RUN=$T/some-run $DA local clean --applied --legacy --scratch "$SCR" --plan "$tok" 2>&1); rcs=$?
{ [ $rcs = 2 ] && grep -q "member-lead-verb" <<<"$out" && [ -d "$LM1" ] && [ ! -e "$S/runs-archive" ]; } && ok "a member run is refused the apply: nothing is archived or removed" || no "member legacy clean (rc=$rcs): $out"
# a changed fixture changes the token
touch "$LM2/out/another-file"
out=$($DA local clean --applied --legacy --scratch "$SCR" 2>&1); tok2=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
{ [ -n "$tok2" ] && [ "$tok2" != "$tok" ]; } && ok "a run that changed since the plan (a file added to its out/) makes a new token" || no "the token did not move: $tok $tok2"
out=$($DA local clean --applied --legacy --scratch "$SCR" --plan "$tok" --approved "go" 2>&1); rcs=$?
{ [ $rcs != 0 ] && [ -d "$LM1" ] && [ -d "$LM2" ]; } && ok "so the old token is stale: nothing is removed" || no "stale token (rc=$rcs): $out"
# a file rewritten at the same length leaves the byte total as it was: the token moves all the same
echo s > "$LM2/out/report.md"; touch -d "2001-01-01 00:00:00" "$LM2/out/report.md"   # a fixed other mtime: no wait for the clock to move
out=$($DA local clean --applied --legacy --scratch "$SCR" 2>&1); tok4=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
{ [ -n "$tok4" ] && [ "$tok4" != "$tok2" ]; } && ok "a run whose file was rewritten at the same length (same total bytes) makes a new token" || no "the token did not move for a same-length rewrite: $tok2 $tok4"
out=$($DA local clean --applied --legacy --scratch "$SCR" --plan "$tok2" --approved "go" 2>&1); rcs=$?
{ [ $rcs != 0 ] && [ -d "$LM1" ] && [ -d "$LM2" ]; } && ok "and the token from before the rewrite is stale: nothing is removed" || no "stale token after a rewrite (rc=$rcs): $out"
tok=$tok4
# an archive that is there already and is not this run's is never replaced: that run is kept, the other goes
mkdir -p "$S/runs-archive"; chmod 700 "$S/runs-archive"; echo garbage > "$S/runs-archive/$(basename "$LM2").tar.gz"
# the refs-only child is stopped before a verdict: the retry must see the same files, reuse the archive and handle the real difference
printf '%s\n' 'if [ "${QARGI_VERIFY_REFS_ONLY:-}" = 1 ] && [ "${1:-}" = verify ]; then exit 143; fi' > "$T/interrupt.sh"
archive=$S/runs-archive/${LM1##*/}.tar.gz
out=$(BASH_ENV="$T/interrupt.sh" $DA local clean --applied --legacy --scratch "$SCR" --plan "$tok" --approved "the owner said archive and remove them" 2>"$T/archive.err"); rcs=$?
{ ! grep -q 'qargi-refusal/1 ' <<<"$out" && grep -q '^qargi-refusal/1 {"code":"archive-refs-incomplete","exit":1,' "$T/archive.err"; } \
  && ok "legacy cleanup keeps the refusal record on stderr" || no "archive refusal: $out $(cat "$T/archive.err")"
{ [ "$rcs" = 1 ] && grep -q 'ref observation did not complete (exit 143)' <<<"$out" && [ -d "$LM1/clone" ] && [ -f "$archive" ] \
  && [ -d "$S/runs/${LM1##*/}" ] && jq -e --arg r "$LM1" 'select(.run == $r and (.cleaned | not))' "$S/local-runs.jsonl" >/dev/null; } \
  && ok "interrupted observation preserves the archived run, registry and saved product" || no "interruption: $out"
# what is written between the archive and the clean that removes the run keeps the run
cat > "$T/late.sh" <<S
if [ "\${QARGI_ARCHIVE_RUN:-}" = "$LM1" ] && [ "\${1:-}" = clean ]; then echo late > "$LM1/out/late.txt"; fi
S
out=$(BASH_ENV="$T/late.sh" $DA local clean --applied --legacy --scratch "$SCR" --plan "$tok" 2>&1); rcs=$?
{ [ "$rcs" = 1 ] && grep -q '"code":"clean-archive-stale"' <<<"$out" && grep -q "^kept $LM1: archived to $archive, but not removed: " <<<"$out" && [ "$(cat "$LM1/out/late.txt")" = late ] \
  && [ -d "$S/runs/${LM1##*/}" ] && ! grep -q late.txt <<<"$(tar tzf "$archive")"; } && ok "a file written after the archive of the bulk clean keeps the run" || no "late write (rc=$rcs): $out"
rm -f "$LM1/out/late.txt" "$archive"
tok=$($DA local clean --applied --legacy --scratch "$SCR" 2>&1 | sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p')
out=$($DA local clean --applied --legacy --scratch "$SCR" --plan "$tok" --approved "the owner said archive and remove them" 2>&1); rcs=$?
{ [ $rcs = 1 ] && [ ! -e "$LM1" ] && [ -d "$LM2" ] && grep -q "^kept $LM2: not archived, so not removed: qargi: an archive .* is there already and .*it is kept" <<<"$out" && grep -q '^removed 1 legacy run(s), kept 1$' <<<"$out"; } \
  && ok "an archive of the same name that does not match is never replaced: that run is kept, with its reason, and the other one is archived and removed (exit 1)" || no "apply (rc=$rcs): $out"
A1=$S/runs-archive/$(basename "$LM1").tar.gz
{ [ -f "$A1" ] && [ "$(stat -c %a "$A1")" = 600 ] && [ "$(stat -c %a "$S/runs-archive")" = 700 ]; } && ok "the archive is there, private" || no "archive mode: $(ls -l "$A1")"
lst=$(tar tzf "$A1" 2>&1)
{ grep -q "^$(basename "$LM1")/out/manifest.json\$" <<<"$lst" && grep -q "^$(basename "$LM1")/out/report.md\$" <<<"$lst" && grep -q "^$(basename "$LM1")/verified\$" <<<"$lst" && grep -q "^$(basename "$LM1")/applied\$" <<<"$lst" \
  && grep -q "^$(basename "$LM1")/saved/out/manifest.json\$" <<<"$lst" && grep -q "^$(basename "$LM1")/record.json\$" <<<"$lst" && ! grep -q '/clone/' <<<"$lst"; } \
  && ok "it holds the run's out/, its records, the lead's saved copy and its registry line, and not its clone" || no "archive list: $lst"
[ "$(tar xzOf "$A1" "$(basename "$LM1")/out/report.md")" = r ] && ok "and what it holds reads back" || no "archive content"
{ [ ! -e "$LM1" ] && [ -d "$LU1" ] && [ -d "$LO1" ] && [ -d "$LX1" ] && [ -f "$LX1/out/manifest.json" ]; } && ok "the runs that were not in the plan are untouched" || no "a run outside the plan changed"
[ ! -e "$S/runs/$(basename "$LM1")" ] && jq -e --arg r "$LM1" 'select(.run == $r and (.cleaned | type) == "string")' "$S/local-runs.jsonl" >/dev/null && ok "the removed run is marked cleaned in the registry and its saved copy is gone (it is in the archive)" || no "registry/saved copy of the removed run"
jq -e 'select(.verb == "local:clean-legacy" and .approved == "the owner said archive and remove them")' "$S/audit.log" >/dev/null 2>&1 && ok "the removal is in the audit log with the words" || no "audit: $(tail -2 "$S/audit.log")"
jq -s -e --arg r "$LM1" '[.[] | select(.verb == "local:clean-legacy")] | (map(.detail | startswith($r + " archived to")) | index(true)) as $i | ($i != null) and ($i < (length - 1)) and .[$i].approved == "the owner said archive and remove them"' "$S/audit.log" >/dev/null 2>&1 \
  && ok "each run has its own audit line (its archive, with the words) before the summary line, written before its removal" || no "audit per run: $(grep clean-legacy "$S/audit.log" | cut -c1-200)"
# a run that an open review of a feature names is kept before anything of it is archived
mkdir -p "$S/history/signoff"; jq -n --arg r "$LM2" '{run: $r, head: "x"}' > "$S/history/signoff/app-kept.json"; mv "$S/runs-archive/$(basename "$LM2").tar.gz" "$T/garbage.keep"
out=$($DA local clean --applied --legacy --scratch "$SCR" 2>&1); tok3=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
out=$($DA local clean --applied --legacy --scratch "$SCR" --plan "$tok3" 2>&1); rcs=$?
{ [ $rcs = 1 ] && [ -d "$LM2" ] && [ ! -e "$S/runs-archive/$(basename "$LM2").tar.gz" ] && grep -q "^kept $LM2: it is an open review of a feature" <<<"$out"; } \
  && ok "a legacy run that an open review names is kept, and not archived" || no "open review (rc=$rcs): $out"
rm -r "$S/history/signoff"; mv "$T/garbage.keep" "$S/runs-archive/$(basename "$LM2").tar.gz"
# the archive is read back before the run goes
rm -f "$S/runs-archive/$(basename "$LM2").tar.gz"; mv "$S/runs-archive" "$S/ra.keep"; ln -s "$T/log" "$S/runs-archive"   # the archive directory is a link, not a directory
out=$($DA local clean --applied --legacy --scratch "$SCR" 2>&1); tok3=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
out=$($DA local clean --applied --legacy --scratch "$SCR" --plan "$tok3" 2>&1); rcs=$?
rm -f "$S/runs-archive"; mv "$S/ra.keep" "$S/runs-archive"
{ [ $rcs = 1 ] && [ -d "$LM2" ] && grep -q "^kept $LM2: not archived, so not removed" <<<"$out"; } && ok "when the archive cannot be written (its directory is a link) the run is kept: nothing is removed before its archive exists" || no "no archive (rc=$rcs): $out"
# legacy_runs.py archive checks the list it wrote against the files, and reuses an archive that matches
out=$(sed -n 1p "$S/local-runs.jsonl" | python3 -I "$ROOT/lib/legacy_runs.py" archive "$S" "$LM2" 2>&1); rca=$?
{ [ $rca = 0 ] && grep -q "^archive $S/runs-archive/$(basename "$LM2").tar.gz [0-9]* [0-9]*\$" <<<"$out"; } && ok "legacy_runs.py archive writes and checks an archive" || no "archive unit (rc=$rca): $out"
out2=$(sed -n 1p "$S/local-runs.jsonl" | python3 -I "$ROOT/lib/legacy_runs.py" archive "$S" "$LM2" 2>&1); [ "$out" = "$out2" ] && ok "and an archive there already that matches is reused as it is" || no "reuse: $out | $out2"
echo more > "$LM2/out/changed-after"
out=$(sed -n 1p "$S/local-runs.jsonl" | python3 -I "$ROOT/lib/legacy_runs.py" archive "$S" "$LM2" 2>&1); rca=$?
{ [ $rca = 1 ] && grep -q 'is there already and its list does not match the files' <<<"$out"; } && ok "one that no longer matches the run's files is kept and refused, never replaced" || no "mismatch (rc=$rca): $out"
out=$(python3 -I "$ROOT/lib/legacy_runs.py" live "$LX1" "$LM2" 2>&1)
{ grep -q "^$LX1	a process carries QARGI_MEMBER_RUN for it\$" <<<"$out" && ! grep -q "$LM2" <<<"$out"; } && ok "legacy_runs.py live names a run whose member carries QARGI_MEMBER_RUN, and no other" || no "live: $out"

# --- what a member can leave in out/, a damaged file, a rewrite of the same length, and the flush to disk
U=$T/u; UR=$U/r/qargi.UNIT01; mkdir -p "$U/s/runs" "$UR/out"; printf 'aaaa' > "$UR/out/a"; ln "$UR/out/a" "$UR/out/b"; ln -s a "$UR/out/l"; printf 'x\n' > "$UR/refs.before"
UA=$U/s/runs-archive/qargi.UNIT01.tar.gz
arch() { printf '{"run":"x"}\n' | python3 -I "$ROOT/lib/legacy_runs.py" archive "$U/s" "$UR" 2>&1; }
out=$(arch); rca=$?
{ [ $rca = 0 ] && ! grep -q Traceback <<<"$out" && [ "$(tar tzvf "$UA" | grep -c '^-')" -ge 3 ] && ! tar tzvf "$UA" | grep -q '^h' && tar tzf "$UA" | grep -q 'out/a$' && tar tzf "$UA" | grep -q 'out/b$'; } \
  && ok "a hard link in out/ is archived as a file of its own (each name has its content), and the archive checks" || no "hard link (rc=$rca): $out"
cp "$UA" "$U/good.tar.gz"
python3 -I -c '
import sys
p = sys.argv[1]
d = bytearray(open(p, "rb").read())
d[-8] ^= 1                      # the CRC32 of the gzip trailer
open(p, "wb").write(d)' "$UA"
out=$(arch); rca=$?
{ [ $rca = 1 ] && grep -q 'is there already and the archive cannot be read back' <<<"$out"; } && ok "an archive whose gzip checksum is wrong fails the read-back (it was passed before: the tar ends before the trailer)" || no "crc (rc=$rca): $out"
cp "$U/good.tar.gz" "$UA"; printf 'bbbb' > "$UR/out/a"
out=$(arch); rca=$?
{ [ $rca = 1 ] && grep -q 'is there already and its list does not match the files' <<<"$out"; } && ok "a file rewritten with the same length is not the archived one: its sha256 differs, the archive is kept and refused" || no "same length (rc=$rca): $out"
printf 'aaaa' > "$UR/out/a"; out=$(arch); rca=$?
[ $rca = 0 ] && ok "and with the content back the archive matches again" || no "content back (rc=$rca): $out"
python3 -I -c '
import socket, sys
s = socket.socket(socket.AF_UNIX)
s.bind(sys.argv[1])' "$UR/out/sock"
rm -f "$UA"; out=$(arch); rca=$?
{ [ $rca = 1 ] && grep -q 'sock is a socket: a socket cannot be archived' <<<"$out" && ! grep -q Traceback <<<"$out" && [ ! -e "$UA" ]; } && ok "a socket in out/ is refused with its name as the reason, no traceback and no archive" || no "socket (rc=$rca): $out"
rm -f "$UR/out/sock"
python3 -I - "$ROOT/lib" "$U/s" "$UR" <<'PYEOF' && ok "the archive file is flushed (fsync) before it is renamed into place, and the directory after" || no "fsync order"
import os, stat, sys
sys.path.insert(0, sys.argv[1])
import legacy_runs as LR
state, run = sys.argv[2], sys.argv[3]
dest = os.path.join(state, "runs-archive", "qargi.UNIT01.tar.gz")
if os.path.exists(dest):
    os.unlink(dest)
calls = []
real = os.fsync
def spy(fd):
    calls.append(("dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file", os.path.exists(dest)))
    return real(fd)
LR.os.fsync = spy
LR.archive(state, run, "{}")
assert calls == [("file", False), ("dir", True)], calls
PYEOF

# --- the cached snapshot of a remote answers one question: the same URL with another credential is another
sed -n '/^snap_cached() {/,/^}/p; /^snapshot_url() {/p' "$ROOT/lib/local.sh" > "$T/snap.sh"
cat > "$T/snaptest.sh" <<'EOF'
. "$1"
DA_STATE=$2; QARGI_SNAP_CACHE=$DA_STATE/verify.t; mkdir -p "$QARGI_SNAP_CACHE"
snapshot_url_raw() { echo "asked ${2:-none}" >> "$DA_STATE/asks"; echo "refs-for-${2:-none}"; }
a=$(snapshot_url https://example.net/r.git /c/one); b=$(snapshot_url https://example.net/r.git /c/two); c=$(snapshot_url https://example.net/r.git /c/one); n=$(snapshot_url https://example.net/r.git)
echo "$a|$b|$c|$n|$(wc -l < "$DA_STATE/asks")"
EOF
mkdir -p "$T/sn"; out=$(bash "$T/snaptest.sh" "$T/snap.sh" "$T/sn" 2>&1)
[ "$out" = "refs-for-/c/one|refs-for-/c/two|refs-for-/c/one|refs-for-none|3" ] && ok "a cached snapshot of a URL is keyed with the credential too (two credentials, two answers; the same one asked once)" || no "snapshot cache key: $out"

# --- the warning of merged.py reaches the lead (a line of the ref journal that is not JSON)
cp "$S/ref-journal.jsonl" "$T/journal.keep" 2>/dev/null || : > "$T/journal.keep"
printf 'this line is not json\n' >> "$S/ref-journal.jsonl"
out=$($DA local list --scratch "$SCR" 2>&1)
cp "$T/journal.keep" "$S/ref-journal.jsonl"; [ -s "$T/journal.keep" ] || rm -f "$S/ref-journal.jsonl"
{ [ "$(grep -c 'line of the ref journal' <<<"$out")" = 1 ]; } && ok "local list says once that the ref journal has a line that is not JSON (the warning of merged.py is not dropped)" || no "journal warning: $out"

# --- a legacy run closed by hand with changed refs: its line does not send it to a plan that excludes it
LC1=$(newrun lc1); $DA local close "$LC1" --applied-by-am >/dev/null 2>&1 || no "setup: local close of the run"
legacy "$LC1"; stale "$LC1"
out=$($DA local clean --applied --scratch "$SCR" 2>&1)
{ grep -q "^kept $LC1: legacy run closed by hand (local close --applied-by-am), refs changed.*clean --applied --legacy does not plan it.*qargi local clean $LC1 --discard archives it and removes it\$" <<<"$out" && [ -d "$LC1" ]; } \
  && ok "a run closed by hand and kept for its refs says so, and names the clean RUN --discard that works (the bulk form does not plan it)" || no "closed run line: $(grep "$LC1" <<<"$out")"

# --- one question to the origin for all the runs of one call, never kept for another
PH='[0-9]+\.[0-9]{3}s'
SCR2=$T/scr2; mkdir -p "$SCR2"
W1=$(newrun w1 "$SCR2"); W2=$(newrun w2 "$SCR2")
{ [ -n "$W1" ] && [ -n "$W2" ]; } || { no "setup: two runs for the snapshot count"; exit 1; }
applied "$W1"; applied "$W2"
: > "$T/log/python3"
: > "$T/log/git"
out=$(PATH="$T/shim:$PATH" $DA local clean --applied --scratch "$SCR2" --timings 2>&1); rcw=$?
nls=$(grep -c 'ls-remote' "$T/log/git" || true)
{ [ $rcw = 0 ] && [ ! -e "$W1" ] && [ ! -e "$W2" ] && [ "$nls" = 1 ]; } \
  && ok "clean --applied over two runs asks the origin once (ls-remote ran $nls time)" || no "clean --applied, two runs (rc=$rcw, ls-remote $nls times): $out"
{ [ "$(grep -c '^timings:' <<<"$out")" = 1 ] && grep -qE "^timings: runs=2 registry=$PH merged=$PH checks=$PH removal=$PH prune=$PH\$" <<<"$out" \
  && [ "$(grep -c '^-I .*/merged[.]py ' "$T/log/python3")" = 2 ] && ! grep -q ' merged=0[.]000s' <<<"$out" \
  && grep -qE "^checks=$PH removal=$PH prune=$PH\$" <<<"$(jq -r --arg r "$W1" 'select(.run == $r) | .clean_timings // ""' "$S/local-runs.jsonl")" \
  && grep -qE "^checks=$PH removal=$PH prune=$PH\$" <<<"$(jq -r --arg r "$W2" 'select(.run == $r) | .clean_timings // ""' "$S/local-runs.jsonl")"; } \
  && ok "--timings: one timings: line for the whole call (the phases of both runs added up, runs=2), and each run's registry line keeps its own" || no "timings of clean --applied: $out"
git -C "$REPO" branch -f feature/alpha main >/dev/null 2>&1
LAB=lead-x:coord:alpha:1
M1=$(QARGI_ACTOR=$LAB newrun m1 "$SCR2" feature/alpha); M2=$(QARGI_ACTOR=$LAB newrun m2 "$SCR2" feature/alpha)
{ [ -n "$M1" ] && [ -n "$M2" ]; } || { no "setup: two labeled runs for verify --mine"; exit 1; }
: > "$T/log/git"
out=$(PATH="$T/shim:$PATH" QARGI_ACTOR=$LAB $DA local verify --mine --timings 2>&1); rcw=$?
n1=$(grep -c 'ls-remote' "$T/log/git" || true)
{ [ $rcw = 0 ] && grep -q "^pass  m1  $M1\$" <<<"$out" && grep -q "^pass  m2  $M2\$" <<<"$out" && [ "$n1" = 1 ]; } \
  && ok "verify --mine over two runs asks the origin once (ls-remote ran $n1 time)" || no "verify --mine, two runs (rc=$rcw, ls-remote $n1 times): $out"
{ [ "$(grep -c '^timings:' <<<"$out")" = 1 ] && grep -qE "^timings: runs=2 registry=$PH checks=$PH snapshot=$PH compare=$PH save=$PH\$" <<<"$out" \
  && grep -qE "^checks=$PH registry=$PH snapshot=$PH compare=$PH save=$PH\$" <<<"$(jq -r --arg r "$M1" 'select(.run == $r) | .verify_timings // ""' "$S/local-runs.jsonl")"; } \
  && ok "and its --timings line adds up the phases of both runs (runs=2)" || no "timings of verify --mine: $out"
out=$(PATH="$T/shim:$PATH" QARGI_ACTOR=$LAB $DA local verify --mine 2>&1); rcw=$?
n2=$(grep -c 'ls-remote' "$T/log/git" || true)
{ [ $rcw = 0 ] && [ "$n2" = 2 ] && ! grep -q 'timings' <<<"$out"; } \
  && ok "a second call asks again (the snapshot is never kept for another call: $n2 in all) and prints no timings line unless asked" || no "second verify --mine (rc=$rcw, ls-remote $n2 times in all): $out"
$DA local clean "$M1" --discard >/dev/null 2>&1; $DA local clean "$M2" --discard >/dev/null 2>&1
[ -z "$(find "$S" -maxdepth 1 -name 'verify.*' | head -1)" ] && ok "the working directory of a bulk call is removed when it ends (no verify.* directory is left in the state)" || no "left over: $(ls "$S")"

# --- a saved copy that a cut-off save left aside is put back, under the run's lock, before the bulk cleans decide on it
aside_copy() { mv "$S/runs/${1##*/}" "$S/runs/.retired.${1##*/}.AbCdEf"; }   # RUN: its saved copy aside, as a save of verify cut off between its two renames leaves it
# its directory is gone and its only saved copy aside: the copy is put back and the run kept, as for any saved work never applied
SCR4=$T/scr4; mkdir -p "$SCR4"
SA=$(newrun sa1 "$SCR4"); ida=${SA##*/}; legacy "$SA"; aside_copy "$SA"
rm -rf "$SA" "$(jq -r --arg r "$SA" 'select(.run == $r) | .tmpdir' "$S/local-runs.jsonl")"
jq -c --arg r "$SA" 'if .run == $r then .started = "2000-01-01T00:00:00Z" else . end' "$S/local-runs.jsonl" > "$S/lr.new" && mv "$S/lr.new" "$S/local-runs.jsonl" && chmod 600 "$S/local-runs.jsonl"
out=$($DA local clean --stale 1 --scratch "$SCR4" --yes 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^kept $SA: directory gone, and its saved copy $S/runs/$ida holds work that was never applied" <<<"$out" && [ -f "$S/runs/$ida/out/report.md" ] \
  && [ -z "$(find "$S/runs" -maxdepth 1 -name ".retired.$ida.*")" ] && [ -z "$(jq -r --arg r "$SA" 'select(.run == $r) | .cleaned // empty' "$S/local-runs.jsonl")" ]; } \
  && ok "clean --stale --yes puts back a saved copy left aside before it decides, and keeps the run whose saved work was never applied" || no "stale with a copy aside (rc=$rc): $out; runs: $(ls -A "$S/runs" | tr '\n' ' ')"
$DA local clean "$SA" --discard >/dev/null 2>&1 || no "(teardown) the discard of $SA"
# its archive would not hold the copy that is aside, and the clean after the archive would put it back and remove it
SCR5=$T/scr5; mkdir -p "$SCR5"
LA=$(newrun la1 "$SCR5"); idla=${LA##*/}; legacy "$LA"; applied "$LA"; aside_copy "$LA"
out=$($DA local clean --applied --legacy --scratch "$SCR5" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "^  not in the plan: 1 whose saved copy a cut-off save left aside" <<<"$out" && grep -q "^plan: nothing to archive or remove under" <<<"$out" \
  && ! grep -q "^  $LA " <<<"$out" && [ -d "$S/runs/.retired.$idla.AbCdEf" ]; } \
  && ok "clean --applied --legacy leaves a run whose saved copy is aside out of the plan, and says why" || no "legacy plan with a copy aside (rc=$rc): $out"
$DA local clean "$LA" --discard >/dev/null 2>&1 || no "(teardown) the discard of $LA"
kill_bg
exit $fail

#!/usr/bin/env bash
# The proof line of `feature finish` (lib/gitflow.sh proof_line, lib/feature.sh) and what it stands on: the verify record's `tree` and `run`
# (record_suite), the merge message with the line in it, the plan and its token, and the reader of CI (.github/proof.py) on the merge that
# `feature finish` pushed. Hermetic: a scratch HOME, a bare origin, a tiny suite with the copied tests/run.sh, a repository configured with merge.log=true.
# Run: tests/test_finish_proof.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
unset GIT_NO_REPLACE_OBJECTS   # an outer verify of qargi sets it for its suite; the controls below need git's replace objects active (qargi sets it itself for what it runs)
T=$(mktemp -d); fail=0; ROOT=$PWD; DA=$PWD/bin/qargi
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s"
R=$T/app; P=$T/c/projects/app.json
git init -q -b master "$R"; git init -q --bare "$T/origin.git"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
# the repository carries the suite runner of this repository and a manifest of one step of its own
mkdir -p "$R/tests"; cp "$ROOT/tests/run.sh" "$R/tests/run.sh"
# and the reader of CI with the list of commands it accepts, as develop of this repository holds them
mkdir -p "$R/.github"; cp "$ROOT/.github/proof.py" "$ROOT/.github/proof-commands.txt" "$R/.github/"
printf '#!/bin/sh\necho "ok   fine"\n' > "$R/tests/test_good.sh"
printf 'fast | par | 30 | 5 | sh tests/test_good.sh\n' > "$R/tests/suite.txt"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$T/origin.git" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
$DA project template app | jq --arg p "$R" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "bash tests/run.sh -j 3"' > "$P"
git -C "$R" config merge.log true   # a shortlog would be appended to a message given with -m: the line must not depend on it
F="$DA feature"; REL="$DA release"
task() { # name: a task branch with one commit, cut from develop
  git -C "$R" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R" worktree remove --force "$w"; task_pass "$R" "agent/$1"
}
setcmd() { jq --arg c "$1" '.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"; }   # the project's test command
rec() { echo "$T/s/releases/app-$1.json"; }   # the record of a branch's last run (feature/x is feature_x)
feat() { # name: a feature with one task merged and verified (the test command in force)
  $F start "$1" >/dev/null 2>&1; task "t$1"; $F merge "$1" "agent/t$1" >/dev/null 2>&1; $F verify "$1" >/dev/null 2>&1
}

# --- 1. what the verify record holds: the tree the suite ran on and what ran
feat r1
fh=$(git -C "$R" rev-parse feature/r1); ft=$(git -C "$R" rev-parse 'feature/r1^{tree}')
jq -e --arg h "$fh" --arg t "$ft" '.sha == $h and .tree == $t and .run == "command" and .result == "pass" and .command == "bash tests/run.sh -j 3" and (has("gates") | not)' "$(rec feature_r1)" >/dev/null \
  && ok "feature verify records the tree of the head it ran on and run command" || no "feature record: $(cat "$(rec feature_r1)")"
setcmd 'true'
out=$($REL verify 0.9.0 2>&1); rc=$?
dh=$(git -C "$R" rev-parse develop); dt=$(git -C "$R" rev-parse 'develop^{tree}')
[ $rc = 0 ] && jq -e --arg h "$dh" --arg t "$dt" '.sha == $h and .tree == $t and .run == "command"' "$(rec develop)" >/dev/null \
  && ok "release verify records the same two members" || no "release record rc=$rc: $(cat "$(rec develop)") $out"
jq --argjson g '[{"name":"lint","command":"true","tier":"feature"},{"name":"unit","command":"true","tier":"feature"},{"name":"package","command":"true","tier":"release"}]' '.gates = $g' "$P" > "$P.new" && mv "$P.new" "$P"
feat r2
jq -e --arg t "$(git -C "$R" rev-parse 'feature/r2^{tree}')" '.tree == $t and .run == "gates" and (.gates | map(.name + ":" + .result) == ["lint:pass","unit:pass"])' "$(rec feature_r2)" >/dev/null \
  && ok "a run of declared gates is run gates, with the gate list as before" || no "gates record: $(cat "$(rec feature_r2)")"
jq 'del(.gates)' "$P" > "$P.new" && mv "$P.new" "$P"; setcmd 'bash tests/run.sh -j 3'

# --- helpers of the finish sections
CLAIM='[claim] The line above is what qargi feature finish read from its verify record and it proves nothing by itself.'
finish() { # NAME: the plan, then the apply. $T/plan and $T/apply hold the output of each; P1 is develop before, MERGE develop after, PLINE the line of the plan, TOK the token
  P1=$(git -C "$R" rev-parse develop)
  $F finish --without-review "$1" > "$T/plan" 2>&1; TOK=$(tok < "$T/plan"); PLINE=$(sed -n 's/^proof line: //p' "$T/plan")
  $F finish --without-review "$1" --plan "$TOK" --approved go > "$T/apply" 2>&1; frc=$?
  MERGE=$(git -C "$R" rev-parse develop)
}
body() { git -C "$R" cat-file commit "$1" | sed '1,/^$/d'; }   # the stored message of a commit, from the first empty line, byte for byte
planned() { printf "Merge branch 'feature/%s' into develop\n\n%s\n\n%s\n" "$1" "$2" "$CLAIM"; }
READER_RAW=''
reader() { # BEFORE AFTER [ORIGIN]: .github/proof.py in a fresh clone of origin's develop, as CI runs it, with an event of a push of that merge; prints the three outputs on one line
  local c; c=$(mktemp -d "$T/ci.XXXXXX"); git clone -q -b develop "${3:-$T/origin.git}" "$c/r" >/dev/null 2>&1
  jq -nc --arg b "$1" --arg a "$2" '{before:$b, after:$a, created:false, forced:false, ref:"refs/heads/develop"}' > "$c/event.json"
  ( cd "$c/r" && GITHUB_EVENT_NAME=push GITHUB_REF=refs/heads/develop GITHUB_SHA=$2 GITHUB_EVENT_PATH=$c/event.json GITHUB_OUTPUT=$c/out PROOF_NOW=$(date -u +%Y%m%dT%H%M%SZ) \
      python3 -I "$ROOT/.github/proof.py" >/dev/null 2>&1 )
  READER_RAW=$(cat "$c/out")   # the file as the step wrote it: the tree, the reason, and the flag last
  { tail -n 1 "$c/out"; head -n 2 "$c/out"; } | tr '\n' ' '; rm -rf "$c"
}
digest() { printf '%s' "$1" | sha256sum | cut -d' ' -f1; }
setcmd 'bash tests/run.sh -j 3'

# --- 2. the project's command: the line, the stored message, the reader
feat fa
recf=$(rec feature_fa)
fh=$(git -C "$R" rev-parse feature/fa); ft=$(git -C "$R" rev-parse 'feature/fa^{tree}')
rat=$(jq -r '.at | gsub("[-:]"; "")' "$recf"); rsec=$(jq -r '.seconds' "$recf"); ver=$(cat "$ROOT/VERSION")
want="[qargi-proof] v1 tree $ft head $fh result pass at $rat seconds $rsec qargi $ver run command suite 85a517b0c1dc0e317f145d6dc1860f4db80e94f6e0c877348fbb4c59c23f0b65 env none"
finish fa
[ "$frc" = 0 ] && [ "$PLINE" = "$want" ] && ok "the plan prints the line, and its fields are the record's (tree, head, time without - and :, seconds), the version of this qargi, the digest of the command and env none" || no "plan line: rc=$frc [$PLINE] want [$want]: $(cat "$T/plan" "$T/apply")"
body "$MERGE" > "$T/body"; planned fa "$want" > "$T/expected"
cmp -s "$T/body" "$T/expected" && [ "$(git -C "$R" config merge.log)" = true ] && ok "the stored message is the planned five lines byte for byte, with merge.log=true" || no "stored body: $(cat "$T/body")"
[ "$(git -C "$R" rev-parse "$MERGE^1")" = "$P1" ] && [ "$(git -C "$R" rev-parse "$MERGE^2")" = "$fh" ] && [ "$(git -C "$R" rev-parse "$MERGE^{tree}")" = "$ft" ] && ok "the merge is of the old develop and the feature head, and has the tree the suite ran on" || no "merge shape"
[ "$(git -C "$T/origin.git" rev-parse develop)" = "$MERGE" ] && [ "$(reader "$P1" "$MERGE")" = "proof=true proof_tree=$ft proof_reason=ok " ] && ok "the reader of CI accepts the merge that finish pushed: proof=true with the tree" || no "reader: $(reader "$P1" "$MERGE")"
reader "$P1" "$MERGE" >/dev/null
[ "$(tail -n 1 <<<"$READER_RAW")" = "proof=true" ] && [ "$(sed -n 1p <<<"$READER_RAW")" = "proof_tree=$ft" ] && [ "$(sed -n 2p <<<"$READER_RAW")" = "proof_reason=ok" ] && [ "$(wc -l <<<"$READER_RAW")" = 3 ] \
  && ok "the reader writes the tree, the reason and the flag last, three lines" || no "reader output order: $READER_RAW"
{ [ -z "$(git interpret-trailers --parse < "$T/body")" ] && [ -z "$(git -c trailer.separators=':=#' interpret-trailers --parse < "$T/body")" ] && [ -z "$(git -c trailer.separators=' ' interpret-trailers --parse < "$T/body")" ] \
  && [ -z "$(git -c core.commentChar=T -c trailer.separators=- interpret-trailers --parse < "$T/body")" ] && [ -z "$(git -c trailer.separators='[' interpret-trailers --parse < "$T/body")" ] \
  && [ -z "$(git -c core.commentChar='[' interpret-trailers --parse < "$T/body")" ]; } \
  && ok "the body is no trailer under the default, under each separator set tried and under [ as the comment character" || no "trailers in the body: $(git interpret-trailers --parse < "$T/body")"
[ "$(jq -r '.lines[] | select(.label == "proof") | .value' "$T/s/plans/$TOK.json")" = "$(digest "$want" | cut -c1-40)" ] && ok "the plan record keeps the proof label: the first 40 hex of the sha256 of the line" || no "proof label: $(jq -c .lines "$T/s/plans/$TOK.json")"
[ -z "$(find "$T/s" -maxdepth 1 -name 'proof-msg.*')" ] && ok "the file of the message is removed" || no "message file left: $(ls "$T/s")"

# --- 3. a command that is not a whole-suite command: the line is written and the reader says suite-unknown
n=0
for c in 'bash tests/run.sh --tier fast' 'bash tests/run.sh --only good' 'bash tests/run.sh --plan'; do
  n=$((n + 1)); setcmd "$c"; feat "u$n"
  finish "u$n"
  [ "$frc" = 0 ] && [[ $PLINE == *" run command suite $(digest "$c") env none" ]] && [ "$(reader "$P1" "$MERGE")" = "proof=false proof_tree=none proof_reason=suite-unknown " ] \
    && ok "$c: the line names the digest of the command, and the reader says suite-unknown" || no "$c: rc=$frc [$PLINE] $(reader "$P1" "$MERGE") $(cat "$T/apply")"
done
setcmd 'bash tests/run.sh -j 3'

# --- 4. declared gates: run gates, the identity of the gates as the suite, and the reader never accepts it
jq --argjson g '[{"name":"lint","command":"true","tier":"feature"},{"name":"unit","command":"true","tier":"feature"}]' '.gates = $g' "$P" > "$P.new" && mv "$P.new" "$P"
feat gg
finish gg
gid='[{"name":"lint","result":"pass","tier":"feature"},{"name":"unit","result":"pass","tier":"feature"}]'
[ "$frc" = 0 ] && [[ $PLINE == *" run gates suite $(digest "$gid") env none" ]] && [ "$(body "$MERGE")" = "$(planned gg "$PLINE")" ] && [ "$(reader "$P1" "$MERGE")" = "proof=false proof_tree=none proof_reason=run-gates " ] \
  && ok "with gates only the line says run gates with the digest of the gate identity, and the reader gives run-gates" || no "gates line: rc=$frc [$PLINE] $(reader "$P1" "$MERGE") $(cat "$T/apply")"
jq 'del(.gates)' "$P" > "$P.new" && mv "$P.new" "$P"

# --- 5. the plan, the dry run and the token
feat tk
$F finish --without-review tk > "$T/p1" 2>&1; $F finish --without-review tk > "$T/p2" 2>&1
[ -n "$(tok < "$T/p1")" ] && [ "$(tok < "$T/p1")" = "$(tok < "$T/p2")" ] && grep -q '^proof line: \[qargi-proof\] v1 tree ' "$T/p1" && ok "a plan twice in a row with nothing changed has the same token and prints the line" || no "two plans: $(cat "$T/p1" "$T/p2")"
$F finish --without-review tk --dry-run > "$T/dry" 2>&1
grep -q '^proof line: \[qargi-proof\] v1 tree ' "$T/dry" && grep -q '^invalidated by: project, branch, head, develop, keep, delete-merged, origin-branch, push, proof, push-dest, without-review$' "$T/dry" && [ "$(tok < "$T/dry")" = "$(tok < "$T/p1")" ] \
  && ok "the dry run prints the line, ends its invalidated-by list in push, proof, and has the plan's token" || no "dry run: $(cat "$T/dry")"
t1=$(tok < "$T/p1"); tick=$(date +%s); wait_until "[ \"\$(date +%s)\" != $tick ]" 5
$F verify tk >/dev/null 2>&1
$F finish --without-review tk --plan "$t1" --approved go > "$T/o" 2> "$T/e"; rc=$?
[ "$rc" = 1 ] && grep -q "refused \[plan-stale\] .*moved: proof" "$T/e" && [ "$(git -C "$R" rev-parse develop)" = "$(git -C "$T/origin.git" rev-parse develop)" ] && ok "a verify again (so the time of the line changes) makes the plan stale: plan-stale, moved proof, nothing merged" || no "stale after verify: rc=$rc $(cat "$T/o" "$T/e")"
finish tk
[ "$frc" = 0 ] && [ "$(body "$MERGE")" = "$(planned tk "$PLINE")" ] && ok "and the new plan applies" || no "new plan: rc=$frc $(cat "$T/apply")"

# --- 6. no line: why, in the plan and the dry run, and the merge is as it was
feat lg
jq 'del(.tree)' "$(rec feature_lg)" > "$T/rec.new" && mv "$T/rec.new" "$(rec feature_lg)"   # a record written by a qargi before the proof line
why='proof line: none (the verify record has no tree (verify again with this qargi))'
$F finish --without-review lg > "$T/plan" 2>&1; $F finish --without-review lg --dry-run > "$T/dry" 2>&1
grep -qxF "$why" "$T/plan" && grep -qxF "$why" "$T/dry" && ok "a legacy record: the plan and the dry run say exactly why there is no line" || no "legacy why: $(cat "$T/plan" "$T/dry")"
[ "$(jq -r '.lines[] | select(.label == "proof") | .value' "$T/s/plans/$(tok < "$T/plan").json")" = "$(digest '' | cut -c1-40)" ] && ok "the token then binds the empty claim" || no "empty claim label"
# a pass counts only for the tree it ran on: the apply refuses a record that holds no tree (finish-suite-unproven) and says to verify again, nothing merged or pushed
finish lg
[ "$frc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"finish-suite-unproven","exit":1,"verb":"feature finish"' "$T/apply" && grep -q 'holds no tree .*verify again (qargi feature verify lg)' "$T/apply" \
  && [ "$MERGE" = "$P1" ] && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$P1" ] \
  && ok "and its apply is refused (finish-suite-unproven), saying to verify again: develop here and on origin as they were" || no "legacy apply: rc=$frc $(cat "$T/apply")"
# a record qargi does not stand behind for the line (malformed time), and that is still a pass at the head with its tree: the plan names no line and the finish lands
$F verify lg >/dev/null 2>&1
jq '.at = "unknown"' "$(rec feature_lg)" > "$T/rec.new" && mv "$T/rec.new" "$(rec feature_lg)"
finish lg
[ "$PLINE" = 'none (the verify record is malformed)' ] && [ "$frc" = 0 ] && [ "$(git -C "$R" log -1 --format=%s "$MERGE")" = "Merge branch 'feature/lg' into develop" ] && ! body "$MERGE" | grep -q 'qargi-proof' && [ "$(git -C "$R" rev-parse "$MERGE^2")" = "$(git -C "$T/origin.git" rev-parse "$MERGE^2")" ] \
  && ok "the finish merges with the subject and no line" || no "legacy finish: rc=$frc $(cat "$T/apply")"
[ "$(reader "$P1" "$MERGE")" != "proof=true proof_tree=$(git -C "$R" rev-parse "$MERGE^{tree}") proof_reason=ok " ] && ok "and the reader does not accept it" || no "reader accepted a merge with no line"
feat tm
jq --arg t "$(git -C "$R" rev-parse 'develop^{tree}')" '.tree = $t' "$(rec feature_tm)" > "$T/rec.new" && mv "$T/rec.new" "$(rec feature_tm)"
$F finish --without-review tm 2>&1 | grep -qxF 'proof line: none (the recorded tree is not the tree of the head)' && ok "a record whose tree is edited: the tree-mismatch reason" || no "edited tree: $($F finish --without-review tm 2>&1)"
jq '.run = "other"' "$(rec feature_tm)" > "$T/rec.new" && mv "$T/rec.new" "$(rec feature_tm)"
jq --arg t "$(git -C "$R" rev-parse 'feature/tm^{tree}')" '.tree = $t' "$(rec feature_tm)" > "$T/rec.new" && mv "$T/rec.new" "$(rec feature_tm)"
$F finish --without-review tm 2>&1 | grep -qxF "proof line: none (the verify record does not match the project's test command or gates)" && ok "a record with another run: it does not match the project's command or gates" || no "other run: $($F finish --without-review tm 2>&1)"
setcmd 'bash tests/run.sh -j 3'

# --- 7. a hook that changes the message: the note, and the finish completes
feat hk
printf '#!/bin/sh\necho "added by a hook" >> "$1"\n' > "$R/.git/hooks/prepare-commit-msg"; chmod +x "$R/.git/hooks/prepare-commit-msg"
finish hk
rm -f "$R/.git/hooks/prepare-commit-msg"
[ "$frc" = 0 ] && grep -q '^note: the merge message differs from the planned one (a hook or a setting changed it); CI decides as for any push$' "$T/apply" && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$MERGE" ] \
  && ok "a prepare-commit-msg hook that appends a line: the note, the finish completes and pushes" || no "hook: rc=$frc $(cat "$T/apply")"
[ "$(reader "$P1" "$MERGE")" = "proof=false proof_tree=none proof_reason=shape " ] && ok "and the reader declines that merge (shape)" || no "reader after hook: $(reader "$P1" "$MERGE")"

# --- 8. git's replace objects: a replacement below the root tree changes the bytes checked out, never the root tree id
setcmd 'grep -qx canonical sub/rp.txt && test "$(git show HEAD:sub/rp.txt)" = canonical'   # the checkout and git must agree
$F start rp >/dev/null 2>&1
git -C "$R" branch agent/trp develop; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" agent/trp
mkdir "$w/sub"; echo canonical > "$w/sub/rp.txt"; git -C "$w" add -A; git -C "$w" commit -q -m trp; git -C "$R" worktree remove --force "$w"; task_pass "$R" agent/trp
$F merge rp agent/trp >/dev/null 2>&1   # the feature holds the canonical files before any replacement is made
sub=$(git -C "$R" rev-parse agent/trp:sub); other=$(printf '100644 blob %s\trp.txt\n' "$(echo other | git -C "$R" hash-object -w --stdin)" | git -C "$R" mktree)
git -C "$R" replace "$sub" "$other"
[ "$(git -C "$R" show feature/rp:sub/rp.txt)" = other ] && ok "(setup) with the replacement a plain git sees the other file below the root tree" || no "(setup) replacement not in force: $(git -C "$R" show feature/rp:sub/rp.txt)"
out=$($F verify rp 2>&1); vrc=$?
rtree=$(GIT_NO_REPLACE_OBJECTS=1 git -C "$R" rev-parse 'feature/rp^{tree}'); rhead=$(git -C "$R" rev-parse feature/rp)
[ "$vrc" = 0 ] && jq -e --arg t "$rtree" --arg h "$rhead" '.result == "pass" and .sha == $h and .tree == $t' "$(rec feature_rp)" >/dev/null \
  && ok "verify checks out the real files (the suite sees canonical, not the replacement) and records the real tree" || no "replace verify rc=$vrc: $out $(cat "$(rec feature_rp)")"
$F finish --without-review rp 2>&1 | grep -q "^proof line: \[qargi-proof\] v1 tree $rtree head $rhead " && ok "and the line names that tree and head" || no "replace plan: $($F finish --without-review rp 2>&1)"
# the same through a declared gate (the other launch path of the suite command)
jq --argjson g '[{"name":"agree","command":"grep -qx canonical sub/rp.txt && test \"$(git show HEAD:sub/rp.txt)\" = canonical","tier":"feature"}]' '.gates = $g' "$P" > "$P.new" && mv "$P.new" "$P"
out=$($F verify rp 2>&1); vrc=$?
[ "$vrc" = 0 ] && jq -e '.run == "gates" and .result == "pass"' "$(rec feature_rp)" >/dev/null && ok "a gate that reads the file from the checkout and through git sees the canonical one both ways" || no "replace gate rc=$vrc: $out"
jq 'del(.gates)' "$P" > "$P.new" && mv "$P.new" "$P"
git -C "$R" replace -d "$sub" >/dev/null 2>&1
setcmd 'bash tests/run.sh -j 3'

# --- 9. a checkout hook that changes the checkout before the suite starts (unstaged, staged) or leaves an index git cannot read: the tree the suite would run on is
# not established, so the verify refuses (verify-tree-unknown) before the suite runs, writes no record (an earlier one stays as it was) and finish has no pass to stand on
setcmd "touch $T/suite-ran && bash tests/run.sh -j 3"   # the suite leaves a mark when it runs
feat_hook() { # NAME HOOK-BODY [pre]: with pre the feature is verified once (cleanly) before the hook is set
  $F start "$1" >/dev/null 2>&1; task "t$1"; $F merge "$1" "agent/t$1" >/dev/null 2>&1
  rm -f "$T/rec0"; [ -z "${3:-}" ] || { $F verify "$1" >/dev/null 2>&1; cp "$(rec "feature_$1")" "$T/rec0"; }
  rm -f "$T/suite-ran"
  printf '#!/bin/sh\n%s\n' "$2" > "$R/.git/hooks/post-checkout"; chmod +x "$R/.git/hooks/post-checkout"
  vout=$($F verify "$1" 2>&1); vrc=$?
  rm -f "$R/.git/hooks/post-checkout"
}
notree() { # NAME WHAT CAUSE: the refusal, the suite not run, no record written (or the earlier one as it was), and finish refuses for want of a passing run
  [ "$vrc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"verify-tree-unknown","exit":1,"verb":"feature verify"' <<<"$vout" && grep -q "\"detail\":\"[^\"]*cause=$3" <<<"$vout" \
    && grep -q 'the suite was not run and no record was written' <<<"$vout" && [ ! -e "$T/suite-ran" ] \
    && if [ -f "$T/rec0" ]; then cmp -s "$T/rec0" "$(rec "feature_$1")"; else [ ! -e "$(rec "feature_$1")" ]; fi \
    && ok "$2: the verify refuses (verify-tree-unknown, $3) before the suite runs, and writes no record$([ ! -f "$T/rec0" ] || echo ' (the earlier one stays as it was)')" \
    || no "$2: rc=$vrc: $vout $(cat "$(rec "feature_$1")" 2>&1) $(ls "$T/suite-ran" 2>&1)"
}
jq -e 'has("tree")' "$(rec feature_fa)" >/dev/null && ok "(a clean checkout keeps its tree: the record of the first feature has one)" || no "clean case has no tree"
feat_hook dh 'echo changed-by-hook >> VERSION'
notree dh "a hook that leaves an unstaged change" checkout-changed
out=$($F finish --without-review dh 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'the whole suite has no passing run at the head of feature/dh' <<<"$out" && [ -z "$(tok <<<"$out")" ] && ok "and finish has no passing run to stand on: no plan" || no "finish after the refused verify: rc=$rc $out"
feat_hook sh 'echo changed-by-hook >> VERSION; git add VERSION' pre
notree sh "a hook that stages a change, after a clean pass" checkout-changed
feat_hook ix 'echo garbage > "$(git rev-parse --git-path index)"'
notree ix "a hook that leaves an index git cannot read (git status fails)" status-failed
# release verify runs the same check (run_suite_logged): its refusal names release verify, the verb that was run, and it writes no record either
rm -f "$T/suite-ran"; cp "$(rec develop)" "$T/drec0"
printf '#!/bin/sh\necho changed-by-hook >> VERSION\n' > "$R/.git/hooks/post-checkout"; chmod +x "$R/.git/hooks/post-checkout"
vout=$($REL verify 0.2.0 2>&1); vrc=$?
rm -f "$R/.git/hooks/post-checkout"
[ "$vrc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"verify-tree-unknown","exit":1,"verb":"release verify"' <<<"$vout" && grep -q '"detail":"[^"]*cause=checkout-changed' <<<"$vout" \
  && grep -q 'refused \[verify-tree-unknown\] release verify: ' <<<"$vout" && ! grep -q 'feature verify' <<<"$vout" && [ ! -e "$T/suite-ran" ] && cmp -s "$T/drec0" "$(rec develop)" \
  && ok "release verify on a checkout a hook changed: refused as release verify (verify-tree-unknown, checkout-changed), the suite not run, develop's record as it was" || no "release verify hook: rc=$vrc $vout"
setcmd 'bash tests/run.sh -j 3'

# --- 10. a hook that edits a field of the claim and keeps the five-line shape: the merge is made with the subject alone
feat qargi-proof
printf '#!/bin/sh\nsed -i "s/ qargi [^ ]* / qargi 9.9.9 /" "$1"\n' > "$R/.git/hooks/prepare-commit-msg"; chmod +x "$R/.git/hooks/prepare-commit-msg"
finish qargi-proof
rm -f "$R/.git/hooks/prepare-commit-msg"
[ "$frc" = 0 ] && grep -q '^note: the claim in the merge message is not the one the plan approved' "$T/apply" && [ "$(body "$MERGE")" = "Merge branch 'feature/qargi-proof' into develop" ] \
  && [ "$(git -C "$R" rev-parse "$MERGE^2")" = "$(git -C "$T/origin.git" rev-parse "$MERGE^2")" ] && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$MERGE" ] && [ "$(git -C "$R" rev-parse "$MERGE^1")" = "$P1" ] \
  && ok "a hook that edits a field and keeps the shape: the merge is made again with the subject alone, checked, pushed" || no "field hook: rc=$frc $(cat "$T/apply") [$(body "$MERGE")]"
[ "$(git -C "$R" rev-parse "$MERGE^{tree}")" = "$(git -C "$R" rev-parse "$MERGE^2^{tree}")" ] && [ "$(reader "$P1" "$MERGE")" = "proof=false proof_tree=none proof_reason=shape " ] && ok "with the tree of the feature, and the reader declines it" || no "field hook merge: $(reader "$P1" "$MERGE")"
[ -z "$(find "$T/s" -maxdepth 1 -name 'proof-msg.*')" ] && ok "no message file is left" || no "message file left"

# --- 11. no claim planned (a pass at the head with its tree, whose time is malformed, so qargi stands behind no line) and a hook that introduces a valid claim: it
# is removed before anything is published. (A record with no tree plans no line either, and its apply is refused: section 6.)
feat lh
lhline=$($F finish --without-review lh 2>&1 | sed -n 's/^proof line: //p')   # the claim lh would have planned, before its record's time is made malformed
jq '.at = "unknown"' "$(rec feature_lh)" > "$T/rec.new" && mv "$T/rec.new" "$(rec feature_lh)"
printf '#!/bin/sh\nprintf "%%s\\n\\n%%s\\n\\n%%s\\n" "Merge branch '"'"'feature/lh'"'"' into develop" "%s" "%s" > "$1"\n' "$lhline" "$CLAIM" > "$R/.git/hooks/prepare-commit-msg"; chmod +x "$R/.git/hooks/prepare-commit-msg"
finish lh
rm -f "$R/.git/hooks/prepare-commit-msg"
[ "$frc" = 0 ] && [[ $PLINE == none* ]] && grep -q '^note: the claim in the merge message is not the one the plan approved' "$T/apply" && [ "$(body "$MERGE")" = "Merge branch 'feature/lh' into develop" ] \
  && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$MERGE" ] && [ "$(git -C "$R" rev-parse "$MERGE^1")" = "$P1" ] \
  && ok "an empty claim and a hook that adds a valid one: the merge is made again with the subject alone before the push" || no "legacy hook: rc=$frc [$PLINE] $(cat "$T/apply") [$(body "$MERGE")]"
# the control: the message the hook wrote, on a merge with the same tree and parents, is one the reader accepts; the subject alone that finish published is declined
[[ $lhline == "[qargi-proof] v1 tree "* ]] && ctl=$(planned lh "$lhline" | git -C "$R" commit-tree "$MERGE^{tree}" -p "$MERGE^1" -p "$MERGE^2" -F -) && git -C "$R" update-ref refs/ctl "$ctl" \
  && git clone -q --bare "$T/origin.git" "$T/o2.git" && git -C "$T/o2.git" fetch -q "$R" "+refs/ctl:refs/heads/develop" \
  && [ "$(reader "$P1" "$ctl" "$T/o2.git")" = "proof=true proof_tree=$(git -C "$R" rev-parse "$MERGE^{tree}") proof_reason=ok " ] && [ "$(reader "$P1" "$MERGE")" = "proof=false proof_tree=none proof_reason=shape " ] \
  && ok "the claim the hook wrote is one the reader accepts (the control), and the subject alone that finish published is declined" || no "control: [$lhline] $(reader "$P1" "$ctl" "$T/o2.git") $(reader "$P1" "$MERGE")"
# ordinary messages stay as git made them: a subject, and a subject with a merge.log shortlog
feat ls
jq '.at = "unknown"' "$(rec feature_ls)" > "$T/rec.new" && mv "$T/rec.new" "$(rec feature_ls)"   # no line planned
finish ls
[ "$frc" = 0 ] && ! grep -q 'the claim in the merge message' "$T/apply" && [ "$(git -C "$R" log -1 --format=%s "$MERGE")" = "Merge branch 'feature/ls' into develop" ] && body "$MERGE" | grep -q '^\* ' \
  && ok "with no claim and no hook the message (with its merge.log shortlog) is left as git made it" || no "legacy plain: rc=$frc [$(body "$MERGE")]"

# --- 12. a finish that merges nothing (the feature is develop's own head) leaves the tip alone, also when the tip carries a proof line and the record has none
feat pt
finish pt
tip=$MERGE; [ "$(git -C "$R" cat-file commit "$tip" | grep -c '^\[qargi-proof\] ')" = 1 ] && ok "(setup) develop's tip is a finish with a proof line" || no "(setup) no proof line on the tip"
$F start nop >/dev/null 2>&1
[ "$(git -C "$R" rev-parse feature/nop)" = "$tip" ] && ok "(setup) the feature is at develop's head" || no "(setup) feature/nop is not at the tip"
$F verify nop >/dev/null 2>&1
jq '.at = "unknown"' "$(rec feature_nop)" > "$T/rec.new" && mv "$T/rec.new" "$(rec feature_nop)"   # a record that plans no line (its time malformed)
finish nop
[ "$frc" = 0 ] && ! grep -q 'the claim in the merge message' "$T/apply" && [ "$MERGE" = "$tip" ] && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$tip" ] && [ "$(git -C "$R" rev-parse develop)" = "$tip" ] \
  && ok "a no-op finish keeps the existing tip with its proof line and completes" || no "no-op finish: rc=$frc $(cat "$T/apply") develop=$(git -C "$R" rev-parse develop)"

# the same with a record that has a tree: no merge and no line are made, so the plan says so and binds the empty claim
$F start nop2 >/dev/null 2>&1
[ "$(git -C "$R" rev-parse feature/nop2)" = "$tip" ] && ok "(setup) the second feature is at develop's head" || no "(setup) feature/nop2 is not at the tip"
$F verify nop2 >/dev/null 2>&1
jq -e --arg t "$(git -C "$R" rev-parse "$tip^{tree}")" '.result == "pass" and .tree == $t' "$(rec feature_nop2)" >/dev/null && ok "(setup) the record has the tree of the head" || no "(setup) record: $(cat "$(rec feature_nop2)")"
finish nop2
[ "$PLINE" = 'none (nothing to merge)' ] && ! grep -q '^proof line: \[qargi-proof\]' "$T/plan" && [ "$frc" = 0 ] && [ "$MERGE" = "$tip" ] && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$tip" ] \
  && ok "a no-op finish whose record has a tree plans no proof line, and keeps the tip" || no "no-op plan: [$PLINE] rc=$frc $(cat "$T/plan") $(cat "$T/apply")"
# the token binds the empty claim: the no-op plan's proof label holds the digest of the empty text, and the plan of a feature that does merge, with the same record shape,
# holds another claim and so has another token (control)
nop_tok=$(tok < "$T/plan")
[ "$(jq -r '.lines[] | select(.label == "proof") | .value' "$T/s/plans/$nop_tok.json")" = "$(digest '' | cut -c1-40)" ] && ok "the no-op plan's proof label is the digest of the empty claim" || no "no-op empty claim label: $(jq -c .lines "$T/s/plans/$nop_tok.json")"
feat nop3
$F finish --without-review nop3 > "$T/plan3" 2>&1
nop3_tok=$(tok < "$T/plan3")
[ -n "$nop_tok" ] && [ -n "$nop3_tok" ] && [ "$nop_tok" != "$nop3_tok" ] && [ "$(jq -r '.lines[] | select(.label == "proof") | .value' "$T/s/plans/$nop3_tok.json")" != "$(digest '' | cut -c1-40)" ] \
  && ok "(control) the plan of a finish that merges has another claim and so another token than the no-op plan" || no "(control) tokens: no-op [$nop_tok] merge [$nop3_tok]"
[ "$(sed -n 's/^proof line: //p' "$T/plan3" | cut -c1-14)" = '[qargi-proof] ' ] && ok "(control) a finish that merges plans a proof line" || no "(control) plan: $(cat "$T/plan3")"

# --- 13. a variable of the caller's environment named like one qargi uses inside is not overwritten before the suite starts
setcmd 'test "${cleanliness:-}" = approved'
export cleanliness=approved
feat cn
unset cleanliness
jq -e '.result == "pass"' "$(rec feature_cn)" >/dev/null && ok "an exported variable called cleanliness reaches the suite as it was" || no "cleanliness clobbered: $(cat "$(rec feature_cn)")"
setcmd 'bash tests/run.sh -j 3'

# --- 14. a hook that refuses the message with the line: the merge is made again with the subject alone; a hook that refuses every message still fails the finish
feat rh; rhh=$(git -C "$R" rev-parse feature/rh)
printf '#!/bin/sh\nawk "length > 100 {exit 1}" "$1" || { echo "commit-msg: a line over 100 characters" >&2; exit 1; }\n' > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"
finish rh
rm -f "$R/.git/hooks/commit-msg"
[ "$frc" = 0 ] && grep -q '^note: the merge with the proof line failed (.*commit-msg: a line over 100 characters.*); the merge is made with the subject alone, no proof line; CI decides as for any push$' "$T/apply" \
  && [ "$(git -C "$R" log -1 --format=%s "$MERGE")" = "Merge branch 'feature/rh' into develop" ] && ! body "$MERGE" | grep -q 'qargi-proof' && [ "$(git -C "$R" rev-parse "$MERGE^1")" = "$P1" ] && [ "$(git -C "$R" rev-parse "$MERGE^2")" = "$rhh" ] \
  && [ "$(git -C "$R" rev-parse "$MERGE^{tree}")" = "$(git -C "$R" rev-parse "$rhh^{tree}")" ] && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$MERGE" ] \
  && ok "a commit-msg hook that refuses lines over 100 characters: the finish completes with the subject alone, says so in one note and pushes" || no "refusing hook: rc=$frc $(cat "$T/apply") [$(body "$MERGE")]"
[ "$(grep '^note: ' "$T/apply" | grep -cv "^note: feature/rh goes without a review")" = 1 ] && [ "$(reader "$P1" "$MERGE")" = "proof=false proof_tree=none proof_reason=shape " ] && [ -z "$(find "$T/s" -maxdepth 1 -name 'proof-msg.*')" ] \
  && ok "with one note line beside the one on the missing review, the reader declining the merge (shape) and no message file left" || no "refusing hook after: $(cat "$T/apply") $(reader "$P1" "$MERGE")"
feat rj
printf '#!/bin/sh\necho "commit-msg: refused" >&2\nexit 1\n' > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"
finish rj
rm -f "$R/.git/hooks/commit-msg"
[ "$frc" = 1 ] && grep -q 'merging refs/heads/feature/rj failed without a conflict: .*commit-msg: refused' "$T/apply" && [ "$(git -C "$R" rev-parse develop)" = "$P1" ] && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$P1" ] \
  && [ -z "$(find "$T/s" -maxdepth 1 -name 'proof-msg.*')" ] && ! git -C "$R" worktree list --porcelain | grep -q release-wt \
  && ok "a hook that refuses every message: the finish fails as before, develop (here and on origin) does not move, no message file or worktree is left" || no "refusing every message: rc=$frc $(cat "$T/apply")"
finish rj
[ "$frc" = 0 ] && [ "$(body "$MERGE")" = "$(planned rj "$PLINE")" ] && ok "and with the hook gone the same feature finishes with its line" || no "after the failure: rc=$frc $(cat "$T/apply")"

# --- 15. a replace ref of the feature head: git merges the replacement, whose tree is not the one the suite passed on, so finish refuses it (finish-tree-unverified, against=head) before anything moves
feat rr; rrh=$(git -C "$R" rev-parse feature/rr)
rrt=$({ git -C "$R" ls-tree "$rrh^{tree}"; printf '100644 blob %s\tzz-replaced.txt\n' "$(echo replaced | git -C "$R" hash-object -w --stdin)"; } | git -C "$R" mktree)
rra=$(git -C "$R" commit-tree "$rrt" -p "$rrh^1" -p "$rrh^2" -m replacement)
git -C "$R" replace "$rrh" "$rra"
finish rr
git -C "$R" replace -d "$rrh" >/dev/null 2>&1
[ "$frc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"finish-tree-unverified","exit":1,"verb":"feature finish"' "$T/apply" && grep -q '"detail":"[^"]*against=head' "$T/apply" \
  && [[ $PLINE == "[qargi-proof] v1 tree "* ]] \
  && ok "a replace ref of the head: the merge is of another tree than the suite ran on, so finish refuses it (finish-tree-unverified, head)" || no "replaced head: rc=$frc [$PLINE] $(cat "$T/apply")"
[ "$MERGE" = "$P1" ] && [ "$(git -C "$T/origin.git" rev-parse develop)" = "$P1" ] && [ ! -e "$T/s/finish-intent/app-feature-rr.json" ] && [ -z "$(find "$T/s" -maxdepth 1 -name 'proof-msg.*')" ] \
  && ok "and develop does not move, here or on origin, no intent record is written and no message file is left" || no "replaced head after: develop $MERGE origin $(git -C "$T/origin.git" rev-parse develop) want $P1; intent: $(ls "$T/s/finish-intent" 2>&1)"

[ "$fail" = 0 ] && echo "all finish-proof tests passed"
exit "$fail"

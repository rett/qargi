#!/usr/bin/env bash
# The proof line of `feature finish` (lib/gitflow.sh proof_line, lib/feature.sh) and what it stands on: the verify record's `tree` and `run`
# (record_suite), the merge message with the line in it, the plan and its token, and the reader of CI (.github/proof.py) on the merge that
# `feature finish` pushed. Hermetic: a scratch HOME, a bare origin, a tiny suite with the copied tests/run.sh, a repository configured with merge.log=true.
# Run: tests/test_finish_proof.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s"
R=$T/app; P=$T/c/projects/app.json
git init -q -b master "$R"; git init -q --bare "$T/origin.git"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
# the repository carries the suite runner of this repository and a manifest of one step of its own
mkdir -p "$R/tests"; cp tests/run.sh "$R/tests/run.sh"
printf '#!/bin/sh\necho "ok   fine"\n' > "$R/tests/test_good.sh"
printf 'fast | par | 30 | 5 | sh tests/test_good.sh\n' > "$R/tests/suite.txt"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$T/origin.git" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
$DA project template app | jq --arg p "$R" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "bash tests/run.sh -j 3"' > "$P"
F="$DA feature"; REL="$DA release"
task() { # name: a task branch with one commit, cut from develop
  git -C "$R" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R" worktree remove --force "$w"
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

[ "$fail" = 0 ] && echo "all finish-proof tests passed"
exit "$fail"

#!/usr/bin/env bash
# Which changed refs verify and clean of a finished run accept, beyond the lead's own moves (tests/test_local.sh, tests/test_journal.sh) and the answers a run froze at
# prepare (tests/test_runs_close.sh).
# 1. The refs compared are those of the run's own repository, whatever repository, refs or history the caller's Git variables name.
# Run: bash tests/test_clean_refs.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
umask 077
SRC=$PWD; T=$(mktemp -d); fail=0
trap 'kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
DA=$SRC/bin/qargi
export QARGI_LEAD=lead HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm TMPDIR=$T/tmp QARGI_PROJECT=app
export GIT_AUTHOR_NAME=lead GIT_AUTHOR_EMAIL=lead@example.net GIT_COMMITTER_NAME=lead GIT_COMMITTER_EMAIL=lead@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/shm" "$T/scr" "$T/scr2" "$T/tmp" "$T/s"
A=$T/app; F=$T/c/projects/app.json
make_repo "$A" || no "(setup) the repository"
hand() { git -C "$A" commit-tree -p "$1" -m "$2" "$1^{tree}"; }
jq -n --arg p "$A" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/example/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$F"
mkrun() { # SLUG [SCRATCH] -> a run of the lead's own session, verified, with nothing left to merge
  local r; r=$($DA local prepare --repo "$A" --base develop --slug "$1" --scratch "${2:-$T/scr}" 2>/dev/null | sed -n 's/^RUN=//p')
  echo '{}' > "$r/out/manifest.json"; echo r > "$r/out/report.md"
  $DA local verify "$r" >/dev/null 2>&1 || no "(setup) the run $1 does not verify" >&2
  echo "$r"
}
there() { if [ -d "$1" ]; then echo kept; else echo gone; fi; }

# --- 1. the caller's Git variables
R=$(mkrun env); cp -r "$A/.git" "$T/old.git"
git -C "$A" update-ref refs/tool/check-env develop
out=$($DA local clean "$R" 2>&1); rc=$?
[ $rc != 0 ] && [ "$(there "$R")" = kept ] && ok "(setup) clean refuses the run for the changed ref" || no "setup, changed ref: rc=$rc $out"
for v in GIT_DIR GIT_COMMON_DIR; do
  out=$(env "$v=$T/old.git" "$DA" local verify "$R" 2>&1); rc=$?
  [ $rc = 2 ] && grep -q "ref created: refs/tool/check-env" <<<"$out" && ok "verify with $v at an older copy of the repository still finds it" || no "verify under $v: rc=$rc $out"
done
for v in "GIT_DIR=$T/old.git" "GIT_COMMON_DIR=$T/old.git" "GIT_REFERENCE_BACKEND=files://$T/old.git" "GIT_NAMESPACE=other" "GIT_WORK_TREE=$T"; do
  [ -d "$R" ] || { R=$(mkrun "env${RANDOM}"); git -C "$A" update-ref "refs/tool/check-env$RANDOM" develop; }
  out=$(env "$v" "$DA" local clean "$R" 2>&1); rc=$?
  [ $rc != 0 ] && [ "$(there "$R")" = kept ] && ok "clean with ${v%%=*} set keeps the run too" || no "clean under $v: rc=$rc run $(there "$R"): $out"
done
[ -d "$R" ] || R=$(mkrun env2)
out=$(env "GIT_DIR=$T/old.git" "$DA" local clean --stale 0 --yes --scratch "$T/scr" 2>&1); rc=$?
[ $rc = 1 ] && [ "$(there "$R")" = kept ] && ok "clean --stale --yes with GIT_DIR set keeps it" || no "stale under GIT_DIR: rc=$rc run $(there "$R"): $out"
R2=$(mkrun envok "$T/scr2")
out=$(env "GIT_DIR=$T/old.git" "$DA" local clean "$R2" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(there "$R2")" = gone ] && ok "and a run with unchanged refs is cleaned, whatever GIT_DIR says" || no "unchanged refs under GIT_DIR: rc=$rc $out"

[ $fail = 0 ] && echo "clean refs test passed" || echo "clean refs test failed"
exit $fail

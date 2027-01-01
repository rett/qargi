#!/usr/bin/env bash
# The processes that verify, clean and list start must not grow with the rows of the registry of runs. Seconds depend on the host, so processes are counted:
# in a pid namespace of its own each one takes the next number. Run: tests/test_run_cost.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
umask 077
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
ns=(bwrap --unshare-user --unshare-pid --dev-bind / / --proc /proc --)
"${ns[@]}" true 2>/dev/null || { echo "skip: a pid namespace of its own cannot be made here (bwrap)"; exit 0; }
cd "$T" || exit 1   # not below the checkout: in a member's run directory the lead's verbs refuse
export QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
DA=$ROOT/bin/qargi REG=$T/s/local-runs.jsonl
mkdir -p "$T/c/projects" "$T/shm" "$T/scr"
git init -q -b main "$T/r"; git -C "$T/r" commit -q --allow-empty -m one
jq -n --arg p "$T/r" '{schema: 1, project: "costproj", repo: {url: "https://github.com/example/costproj", path: $p, long_lived: ["main"]}, runs: {owned_refs: ["refs/heads/tool-*"]},
  roles: {build: {base: "main", push: {mode: "none"}}}, models: {provider: {local: "claude-code"}}}' > "$T/c/projects/costproj.json"

run() { # SLUG [legacy]: sets RUN, a run with a report and a manifest
  local saved
  RUN=$("$DA" local prepare --done true --repo "$T/r" --base main --slug "$1" --scratch "$T/scr" 2>"$T/e" | sed -n '1,/^$/s/^RUN=//p')
  [ -d "$RUN" ] || { no "(setup) no run $1: $(cat "$T/e")"; exit 1; }
  echo '{}' > "$RUN/out/manifest.json"; echo r > "$RUN/out/report.md"
  [ -n "${2:-}" ] || return 0
  "$DA" local verify "$RUN" >/dev/null 2>&1
  jq -c --arg r "$RUN" 'if .run == $r then del(.lifecycle) else . end' "$REG" > "$T/reg" && cat "$T/reg" > "$REG"
  saved=$T/s/runs/${RUN##*/}
  jq -c 'del(.lifecycle)' "$saved/record.json" > "$T/record" && cat "$T/record" > "$saved/record.json"
  rm -rf "$T/s/attempts/${RUN##*/}" "$saved/attempt"
}
count() { # NAME COMMAND...: N[NAME] processes
  local name=$1 n; shift
  # shellcheck disable=SC2016  # expanded by the shell in the namespace
  n=$("${ns[@]}" bash -c 'a=$(bash -c "echo \$\$"); "$@" > "$0" 2>&1; r=$?; b=$(bash -c "echo \$\$"); echo "$r $((b - a))"' "$T/o" "$@")
  [ "${n% *}" = 0 ] || no "$name ends with ${n% *}: $(cat "$T/o")"
  N[$name]=${n#* }
}
declare -A N=()
measure() { # few|many
  run "a$1"; git -C "$T/r" branch "tool-$1" main
  count "verify $1" "$DA" local verify "$RUN"
  count "list $1" "$DA" local list
  git -C "$T/r" branch "tool-$1-2" main
  count "clean $1" "$DA" local clean "$RUN"
  run "l$1" legacy
  count "clean of a legacy run $1" "$DA" local clean "$RUN"
}
measure few
ROWS=3000
jq -nc --arg t "$T" --argjson n "$ROWS" 'range($n) | ("c" + (100000 + . | tostring)[1:]) as $id | {lifecycle: 1, run: "\($t)/scr/qargi.\($id)", slug: "s\(.)", ability: "build", base: "feature/f\(. % 90)", started: "2026-01-01T00:00:00Z",
  tmpdir: "\($t)/shm/qargi-run.\($id)", class: "write", project: "costproj", answers: {runs: {owned_refs: ["refs/heads/tool-*"]}, repo: {long_lived: ["main"]}}, repo: "\($t)/r"}
  + (if . % 1000 == 7 then {} else {cleaned: "2026-01-02T00:00:00Z"} end)' >> "$REG"
measure many
[ "$(wc -l < "$REG")" = $((ROWS + 4)) ] || no "the registry holds $(wc -l < "$REG") rows"
for v in verify list clean "clean of a legacy run"; do
  few=${N["$v few"]:-0} many=${N["$v many"]:-0}
  # an open run whose directory is gone costs list a few, and there are three of them
  if [ "$few" -gt 20 ] && [ "$many" -gt 20 ] && [ $((many - few)) -lt 60 ]; then ok "$v starts no more processes for $ROWS rows more ($few, then $many)"; else no "$v: $few processes, and $many with $ROWS rows more"; fi
done
exit $fail

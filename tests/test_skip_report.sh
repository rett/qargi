#!/usr/bin/env bash
# The skip report of a whole-suite run (docs/reference/skip-report.md): every suite command, the test command or each declared gate, gets an empty file of its
# own in SUITE_SKIPS, and the record of the run holds the cases it did not run (`skips`) only when every report ends with a line `end`; a suite that knows nothing
# of it passes and is recorded as before. The record of develop also gives the skip reference, one file for each identity.
# feature status and the plan of feature finish print the count of the skips and the earlier runs of the head from the history.
# A run whose record cannot be written: after a fail the record of an earlier run goes, so that no older pass of the commit counts; after a pass it stays.
# Run: tests/test_skip_report.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; ROOT=$PWD DA=$PWD/bin/qargi; SE=$PWD/lib/suite_env.py HW=$PWD/lib/history_write.py
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s"
R=$T/app; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
git -C "$R" checkout -q -b parked
P=$T/c/projects/app.json
$DA project template app | jq --arg p "$R" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "true"' > "$P"
cd "$T" || exit 1   # outside any run directory, as a lead's session is
F="$DA feature"
FREC=$T/s/releases/app-feature_f.json
setcmd() { jq --arg c "$1" '.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"; }
setgates() { jq --argjson g "$1" '.gates = $g' "$P" > "$P.new" && mv "$P.new" "$P"; }
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
# commit BRANCH NAME: a commit on the branch that adds the file NAME
commit() {
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" "$1"
  echo "$2" > "$w/$2.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "add $2"
  git -C "$R" update-ref "refs/heads/$1" "$(git -C "$w" rev-parse HEAD)"; git -C "$R" worktree remove --force "$w"
}
$F start f >/dev/null 2>&1; commit feature/f one
export SUITE_SKIPS=$T/outer; echo outer > "$T/outer"   # what a suite that runs qargi itself has in its environment: never the file of the run under test

# --- 1. a suite that knows nothing of the report, and what it is given
setcmd "printf '%s\n' \"\$SUITE_SKIPS\" > $T/name; wc -c < \"\$SUITE_SKIPS\" > $T/size"
run $F verify f
name=$(cat "$T/name" 2>/dev/null)
{ [ "$rc" = 0 ] && [ "$(tr -d ' ' < "$T/size")" = 0 ] && [[ $name = /* ]] && [ "$name" != "$T/outer" ]; } && ok "the suite is given the absolute name of an empty file, not the caller's" || no "given rc=$rc name=$name: $(out)"
jq -e '.result == "pass" and (has("skips") | not)' "$FREC" >/dev/null && ok "a suite that writes no report passes and its record has no skips" || no "unaware: $(cat "$FREC")"

# --- 2. a complete report
setcmd "printf 'acl: no setfacl\nacl: no setfacl\n\ngroup: one group only\nend\n' >> \"\$SUITE_SKIPS\""
run $F verify f
{ [ "$rc" = 0 ] && jq -e '.skips == ["acl: no setfacl", "acl: no setfacl", "group: one group only"]' "$FREC" >/dev/null; } && ok "a report that ends with end is the skips of the record, repeats kept and an empty line left out" || no "complete rc=$rc: $(cat "$FREC")"
setcmd 'echo end >> "$SUITE_SKIPS"'; run $F verify f
{ [ "$rc" = 0 ] && jq -e '.skips == []' "$FREC" >/dev/null; } && ok "a report of end alone says that every case ran" || no "end alone rc=$rc: $(cat "$FREC")"
setcmd 'printf "one\nend\n" >> "$SUITE_SKIPS"; exit 3'; run $F verify f
{ [ "$rc" = 1 ] && jq -e '.result == "fail" and .skips == ["one"]' "$FREC" >/dev/null; } && ok "a complete report changes no verdict: a fail stays a fail" || no "fail rc=$rc: $(cat "$FREC")"
setcmd 'seq -f "case %06g is not run here" 1 9000 >> "$SUITE_SKIPS"; echo end >> "$SUITE_SKIPS"'; run $F verify f
{ [ "$rc" = 0 ] && jq -e '(.skips | length) == 9000 and .skips[8999] == "case 009000 is not run here"' "$FREC" >/dev/null; } && ok "a long report (more than an argument may hold) is recorded whole" || no "long rc=$rc: $(tail -3 "$T/e")"

# --- 3. what is no report: the run passes, and the record has no skips
while IFS='|' read -r what cmd; do
  setcmd "$cmd"; run $F verify f
  { [ "$rc" = 0 ] && jq -e '.result == "pass" and (has("skips") | not)' "$FREC" >/dev/null; } && ok "no report: $what" || no "$what rc=$rc: $(cut -c1-300 "$FREC")"
done <<'CASES'
no line end|printf 'one\ntwo\n' >> "$SUITE_SKIPS"
a last line that is cut off|printf 'one\nend' >> "$SUITE_SKIPS"
a line after end|printf 'end\none\n' >> "$SUITE_SKIPS"
two suites in one file|printf 'one\nend\ntwo\nend\n' >> "$SUITE_SKIPS"
the file was removed|rm -f "$SUITE_SKIPS"
a link in its place|printf 'one\nend\n' > "$SUITE_SKIPS.real"; ln -sf "$SUITE_SKIPS.real" "$SUITE_SKIPS"
an unaware suite after a run that left a report|true
CASES
[ "$(cat "$T/outer")" = outer ] && ok "the file the caller names was never written" || no "outer: $(cat "$T/outer")"
[ -z "$(find "$T/s/releases" -name '.record*')" ] && ok "no temporary file of the record is left" || no "left: $(ls -A "$T/s/releases")"

# --- 4. declared gates: a file and a prefix for each
gate() { jq -nc --arg n "$1" --arg c "$2" --arg t "${3:-feature}" '{name:$n, command:$c, tier:$t}'; }
say() { printf "printf '%s' >> \"\$SUITE_SKIPS\"; echo \"\$SUITE_SKIPS\" >> $T/names" "$1"; }
: > "$T/names"
setgates "[$(gate lint "$(say 'no tool\nend\n')"),$(gate "unit tests" "$(say 'no tool\nno group\nend\n')")]"
run $F verify f
{ [ "$rc" = 0 ] && jq -e '.run == "gates" and .skips == ["lint: no tool", "unit tests: no tool", "unit tests: no group"]' "$FREC" >/dev/null; } && ok "with gates each line of the record names its gate" || no "gates rc=$rc: $(cat "$FREC")"
[ "$(sort -u "$T/names" | wc -l)" = 2 ] && ok "each gate has a file of its own" || no "names: $(cat "$T/names")"
setgates "[$(gate lint "$(say 'no tool\nend\n')"),$(gate unit "$(say 'no group\n')")]"; run $F verify f
{ [ "$rc" = 0 ] && jq -e '.result == "pass" and (has("skips") | not)' "$FREC" >/dev/null; } && ok "one gate without end: the record has no skips" || no "one gate rc=$rc: $(cat "$FREC")"
setgates "[$(gate lint "$(say 'no tool\nend\n'); exit 1"),$(gate unit "$(say 'no group\nend\n')")]"; run $F verify f
{ [ "$rc" = 1 ] && jq -e '.result == "fail" and .skips == ["lint: no tool"]' "$FREC" >/dev/null; } && ok "a gate that was not reached has no report to leave" || no "stopped rc=$rc: $(cat "$FREC")"
jq 'del(.gates)' "$P" > "$P.new" && mv "$P.new" "$P"

# --- 5. under verify.environment the launcher builds the environment from an allowlist, and the name is in it (no cpu part: no scope is needed)
D='{"cpu_quota":null}'
jq --argjson d "$D" '.verify = {environment: $d}' "$P" > "$P.new" && mv "$P.new" "$P"
python3 -I "$SE" approved set app "$D" --by test --state "$T/s" >/dev/null
setcmd "printf 'no terminal\nend\n' >> \"\$SUITE_SKIPS\"; echo \"\$SUITE_SKIPS\" > $T/name"; run $F verify f
{ [ "$rc" = 0 ] && jq -e --arg n "$(cat "$T/name")" '.skips == ["no terminal"] and .environment.readback.env_forced.SUITE_SKIPS == $n and (.environment.readback.env_names | index("SUITE_SKIPS")) != null' "$FREC" >/dev/null; } \
  && ok "under verify.environment the file reaches the command and the readback lists the name" || no "environment rc=$rc: $(cat "$FREC") $(out)"
[ "$(cat "$T/outer")" = outer ] && ok "there too the caller's file is not used" || no "outer under the launcher: $(cat "$T/outer")"
jq 'del(.verify)' "$P" > "$P.new" && mv "$P.new" "$P"; python3 -I "$SE" approved set app null --by test --state "$T/s" >/dev/null

# --- 6. the skip reference: written from the record of develop, one file for each identity
refs() { find "$T/s/releases" -name 'app.skips-*.json' | sort; }
finish() { local p; p=$($F finish --without-review "$1" 2>&1); $F finish --without-review "$1" --plan "$(tok <<<"$p")" --approved "merge it"; }   # NAME: the plan and its apply
DREC=$T/s/releases/app-develop.json
[ -z "$(refs)" ] && ok "a run of a feature writes no reference" || no "early reference: $(refs)"
setcmd 'printf "no acl\nno group\nend\n" >> "$SUITE_SKIPS"'; $F verify f >/dev/null 2>&1; run finish f
one=$(refs); dev=$(git -C "$R" rev-parse develop)
{ [ "$rc" = 0 ] && jq -e --arg s "$dev" '.sha == $s and .skips == ["no acl", "no group"]' "$DREC" >/dev/null; } && ok "a finish carries the skips to the record of develop" || no "carry rc=$rc: $(cat "$DREC" 2>&1) $(out)"
{ [ "$(wc -l <<<"$one")" = 1 ] && jq -e --arg s "$dev" --slurpfile d "$DREC" '.sha == $s and .command == $d[0].command and .at == $d[0].at and .environment_id == null and .skips == ["no acl", "no group"]' "$one" >/dev/null; } \
  && ok "and writes the reference of its identity" || no "reference: $one $(cat "$one" 2>&1)"
before=$(cat "$one")
setrel() { jq --arg c "$1" '.release.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"; }
setrel 'printf "no signer\nend\n" >> "$SUITE_SKIPS"'; run $DA release verify 0.2.0
two=$(refs | grep -vxF "$one")
{ [ "$rc" = 0 ] && [ -z "$two" ] && saw '^note: the list of the lines that develop does not run stays what it was, .*: no signer$' && [ "$(cat "$one")" = "$before" ]; } && ok "a run of develop that left lines out makes no list by itself, and says so" || no "second identity rc=$rc: $(refs) $(out)"
setrel 'echo end >> "$SUITE_SKIPS"'; run $DA release verify 0.2.0; two=$(refs | grep -vxF "$one")
{ [ "$rc" = 0 ] && [ -f "$two" ] && jq -e '.skips == []' "$two" >/dev/null && [ "$(cat "$one")" = "$before" ]; } && ok "one that ran every line writes the file of its identity and leaves the first" || no "whole run rc=$rc: $(refs) $(out)"
all=$(refs | xargs cat)
setrel 'echo end >> "$SUITE_SKIPS"; exit 3'; run $DA release verify 0.2.0; r1=$rc
setrel 'echo "no signer" >> "$SUITE_SKIPS"'; run $DA release verify 0.2.0
{ [ "$r1" = 1 ] && [ "$rc" = 0 ] && [ "$(refs | xargs cat)" = "$all" ] && [ "$(refs | wc -l)" = 2 ]; } && ok "a fail and a pass without a complete report write no reference" || no "no reference r1=$r1 rc=$rc: $(refs)"

# the writer of both files: the old one stays when there is nothing to write
( export RDIR=$T/s/releases; eval "$(sed -n '/^rdir_put() {/,/^}/p' "$ROOT/lib/gitflow.sh")"; ! rdir_put "$one" <<<'' && ! rdir_put "$one" </dev/null ) && [ "$(cat "$one")" = "$before" ] && [ -z "$(find "$T/s/releases" -name '.record*')" ] \
  && ok "an empty input leaves the old file and no temporary one" || no "empty input: $(cat "$one"; ls -A "$T/s/releases")"

# --- 7. status and the finish plan: the count of the skips, and the runs of the head from the history
jq 'del(.release.test_command)' "$P" > "$P.new" && mv "$P.new" "$P"
setcmd "printf 'no acl\nno group\nend\n' >> \"\$SUITE_SKIPS\"; test -e $T/good"
$F start g >/dev/null 2>&1; commit feature/g two
run $F verify g; r1=$rc; run $F status g
{ [ "$r1" = 1 ] && saw '^full suite: fail at this head$' && saw "^  lines not run: 2 \(the suite's own report\)$" && ! saw 'runs of this head'; } && ok "status prints the count, and no history line for the one run the record shows" || no "one run r1=$r1: $(out)"
touch "$T/good"; run $F verify g; r1=$rc; at='ran [0-9TZ:-]+; took [0-9]+s'
run $F status g
{ [ "$r1" = 0 ] && saw '^full suite: pass at this head$' && saw "^  runs of this head, oldest first: fail \($at\), pass \($at\)$"; } && ok "status prints a fail and the pass after it, at one commit" || no "fail then pass r1=$r1: $(out)"
run $F finish --without-review g
{ [ "$rc" = 0 ] && saw "^  runs of this head, oldest first: fail \($at\), pass \($at\)$" && saw "^  lines not run: 2 \(the suite's own report\)$" && [ -n "$(tokof)" ]; } && ok "the finish plan prints both, and refuses nothing" || no "plan rc=$rc: $(out)"
# runs of another host, of another command, and more than ten: written as the verbs write them
h=$(git -C "$R" rev-parse feature/g); tree=$(git -C "$R" rev-parse 'feature/g^{tree}')
entry() { python3 -I "$HW" suite --project app --verb "feature verify" --name g --branch feature/g --head "$h" --tree "$tree" --started 2026-12-01T10:00:00Z --seconds 9 "$@"; }
entry --command="$(jq -r .test_command "$P")" --result pass --host second.example; entry --command=other --result interrupted
run $F status g
saw ", pass \(on second.example; ran 2026-12-01T10:00:00Z; took 9s\), interrupted \(another command or environment; ran 2026-12-01T10:00:00Z; took 9s\)$" && ok "a run of another host names it, and a run of another command says so" || no "host: $(out)"
for _ in 1 2 3 4 5 6 7 8 9; do entry --command=other --result pass; done
run $F status g
saw '^  runs of this head, the newest 10 of 13: interrupted \(' && ok "a long list is cut to the newest ten and says so" || no "cut: $(out)"
run finish g; { [ "$rc" = 0 ] && [ "$(jq -r .sha "$DREC")" = "$(git -C "$R" rev-parse develop)" ]; } && ok "the finish goes on: the newest whole pass of the commit counts" || no "finish g rc=$rc: $(out)"

# --- 8. a record that cannot be written: after a fail no older pass of the commit counts, after a pass the older record stays
KREC=$T/s/releases/app-feature_k.json; mkdir -p "$T/shim"
printf '#!/bin/sh\ncase "$*" in */releases/.record.*) echo "mktemp: no space" >&2; exit 1;; esac\nexec %s "$@"\n' "$(type -P mktemp)" > "$T/shim/mktemp"; chmod +x "$T/shim/mktemp"
setcmd "test ! -e $T/red"; $F start k >/dev/null 2>&1; commit feature/k three; dev=$(git -C "$R" rev-parse develop)
passed() { rm -f "$T/red"; $F verify k >/dev/null 2>&1; jq -e '.result == "pass"' "$KREC" >/dev/null || no "setup: no recorded pass of k"; }
refused() { # the finish plan, and the apply of the token TK made while the pass counted, are refused, status shows no run, and develop stays
  local why='the whole suite has no passing run at the head of feature/k' r1 r2
  run $F finish --without-review k; r1=$rc; saw "$why" || return 1
  run $F finish --without-review k --plan "$TK" --approved "merge it"; r2=$rc; saw "$why" || return 1
  run $F status k; [ "$r1" = 1 ] && [ "$r2" = 1 ] && saw '^full suite: not run on this branch$' && [ "$(git -C "$R" rev-parse develop)" = "$dev" ]
}
passed; run $F finish --without-review k; TK=$(tokof); [ -n "$TK" ] || no "setup: no finish token after the pass: $(out)"
touch "$T/red"; PATH=$T/shim:$PATH run $F verify k; said=$(out)
{ [ "$rc" = 1 ] && grep -q "could not be written ($KREC): the suite failed at .* no longer counts" <<<"$said" && [ ! -e "$KREC" ] && refused; } \
  && ok "a fail that cannot be recorded removes the older pass, and finish refuses" || no "unrecorded fail: $(cat "$KREC" 2>&1) $said / $(out)"
passed; before=$(cat "$KREC"); PATH=$T/shim:$PATH run $F verify k
{ [ "$rc" = 1 ] && out | grep -qF "could not be written ($KREC): this pass does not count" && [ "$(cat "$KREC")" = "$before" ]; } \
  && ok "a pass that cannot be recorded leaves the older record" || no "unrecorded pass rc=$rc: $(out)"
if [ "$(id -u)" != 0 ]; then
  touch "$T/red"; chmod 555 "$T/s/releases"; run $F verify k; chmod 755 "$T/s/releases"; said=$(out)
  { [ "$rc" = 1 ] && grep -q "no longer counts" <<<"$said" && [ -e "$KREC" ] && [ ! -s "$KREC" ] && refused; } \
    && ok "in a directory that refuses the removal the older pass is emptied, and finish refuses" || no "read-only directory: $(cat "$KREC" 2>&1) $said / $(out)"
  passed; touch "$T/red"; chmod 444 "$KREC"; chmod 555 "$T/s/releases"; run $F verify k; chmod 755 "$T/s/releases"
  { [ "$rc" = 1 ] && saw 'could not be removed \(.*/app-feature_k\.json\): the suite failed at .* remove it before any finish'; } \
    && ok "an older record that cannot be dropped either is named" || no "undroppable record rc=$rc: $(out)"
fi

exit "$fail"

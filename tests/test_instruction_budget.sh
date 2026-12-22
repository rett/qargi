#!/usr/bin/env bash
# The instruction-file budget of a runtime (dispatch.instruction_budget of its definition): a runtime reads a project's instruction file only up to a byte budget,
# and the tail of a longer file never reaches the member. The prepare of a run warns when the clone's file is longer (stderr, and the NOTES section of the task
# block), and never raises the budget; the project answer models.instruction_budget.RUNTIME (bytes, 1 to 262144) writes the definition's key into each run's
# configuration file, and a project without it gets the file it always had.
# Hermetic and offline: a copy of the tool holds fake command runtimes derived from the shipped codex definition (tests/fakeprov.sh), whose stub commits a file;
# no live runtime is started and nothing is spent. Run: tests/test_instruction_budget.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
umask 077
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_DATE
SRC=$PWD
T=$(mktemp -d); fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T TMPDIR=$T/tmp
unset QARGI_PROJECT QARGI_LEAD_RUNTIME
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/tmp" "$T/scr"
trap 'rm -rf "$T" "$HERMETIC"' EXIT

TOOL=$T/tool; mkdir -p "$TOOL"
copy_tool "$SRC" "$TOOL"
DA=$TOOL/bin/qargi
LC="git -c user.name=t -c user.email=t@example.net"
HID=$T/hidden-by-the-sandbox
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
NOHIDE='.dispatch.hidden_paths.prefixes = ["'"$HID"'"]'
export PATH=$TOOL/stubs:$PATH          # the stubs by name on PATH: scripts, which a run passes over; each project pins them (pin_stubs in mkproj)
mkfake() { # NAME FILTER: a fake command runtime (the shipped codex definition under another name), its command a stub by name
  fake_command_runtime "$SRC" "$TOOL" "$1" ".dispatch.argv[0] = \"$1\" | $NOHIDE | ${2:-.}"
  mkdir -p "$HOME/.$1-members"; python3 tests/dummy_signin.py > "$HOME/.$1-members/auth.json"
}
mkfake fakeinst
mkfake fakenone 'del(.dispatch.instruction_budget)'
KEY=project_doc_max_bytes
jq -e '.dispatch.instruction_budget == {files: ["AGENTS.override.md", "AGENTS.md"], max_bytes: 32768, config_key: "project_doc_max_bytes"} + {note: .dispatch.instruction_budget.note}' "$SRC/lib/providers/codex.json" >/dev/null \
  && ok "the shipped codex definition declares its instruction budget: AGENTS.override.md and AGENTS.md, 32768 bytes, project_doc_max_bytes" || no "codex.json: instruction_budget"
python3 -I "$TOOL/lib/provider.py" check fakeinst >/dev/null 2>&1 && ok "a definition with the budget passes provider check" || no "provider check fakeinst"
python3 -I "$TOOL/lib/provider.py" check fakenone >/dev/null 2>&1 && ok "and one without it still does" || no "provider check fakenone"

mkrepo() { # NAME BYTES [FILE]: a repository whose FILE (default AGENTS.md) is BYTES bytes of lines of text; none when BYTES is 0
  local r=$T/repo-$1 f=${3:-AGENTS.md}
  git init -q -b main "$r"
  if [ "$2" -gt 0 ]; then
    python3 -I -c 'import sys; n = int(sys.argv[1]); line = "# a line of the instructions of the project\n"; sys.stdout.write((line * (n // len(line) + 1))[:n])' "$2" > "$r/$f"
  fi
  $LC -C "$r" add -A && $LC -C "$r" commit -q --allow-empty -m one
}
mkproj() { # NAME RUNTIME-JSON REPO-NAME: stored answers
  jq -n --arg n "$1" --arg p "$T/repo-$3" --argjson prov "$2" \
    '{schema:1,project:$n,repo:{url:("https://github.com/example/" + $n),path:$p,long_lived:["main"]},
      roles:{build:{base:"main",push:{mode:"none"},effort:"medium"},review:{base:"main",push:{mode:"none"},effort:"medium"}},
      models:{provider:$prov}, memory:{},budget_cents:500}' > "$T/c/projects/$1.json"
  pin_stubs "$TOOL" "$T/c/projects/$1.json"   # a stub is a script, which a run passes over on PATH: the owner's pin starts it with a native bash
}
printf 'Write a file.\n' > "$T/task.txt"
prep() { # NAME ARGS...: prepare in the repository of project NAME with a task block: PREP (standard error too), PREP_RC, RUN
  local r=$1; shift
  PREP=$("$DA" local prepare --repo "$T/repo-$r" --base main --scratch "$T/scr" --task-file "$T/task.txt" --done true "$@" 2>&1); PREP_RC=$?
  PREP=$(grep -v '^qargi: warning: --scratch .* is on a tmpfs' <<<"$PREP")     # the suite may run under a tmpfs
  RUN=$(sed -n 's/^RUN=//p' <<<"$PREP")
}
warns() { grep -c '^qargi: warning: .* is [0-9]* bytes and the instruction budget' <<<"$PREP"; }
toml_json() { python3 -I -c 'import json, sys, tomllib; print(json.dumps(tomllib.load(open(sys.argv[1], "rb")), sort_keys=True, separators=(",", ":")))' "$1"; }
BASE=$(jq -cS .dispatch.run_config.baseline "$SRC/lib/providers/codex.json")
own='{"local":"fakeinst"}'

# --- the warning: an oversize file is named with its size and the budget, on stderr and in the task block's NOTES; a small one says nothing
mkrepo small 1000; mkproj small "$own" small
prep small --slug s1
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 0 ] && ! grep -q '^NOTES:' "$RUN/task.md"; } && ok "a file under the budget: no warning, and no NOTES section in the task block" || no "small: rc=$PREP_RC $PREP"
mkrepo exact 32768; mkproj exact "$own" exact
prep exact --slug e1
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 0 ]; } && ok "a file of exactly the budget is read whole: no warning" || no "exact: rc=$PREP_RC $PREP"
mkrepo none 0; mkproj none "$own" none
prep none --slug n1
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 0 ]; } && ok "a repository with no instruction file: no warning" || no "none: rc=$PREP_RC $PREP"

mkrepo big 40000; mkproj big "$own" big
prep big --slug b1
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 1 ] && grep -q '^qargi: warning: AGENTS.md is 40000 bytes and the instruction budget of a member of fakeinst is 32768 bytes (the default of fakeinst): the last 7232 bytes of it never reach the member' <<<"$PREP"; } \
  && ok "an oversize file: one warning line names the file, its size, the budget and what is lost; prepare still succeeds" || no "big: rc=$PREP_RC $PREP"
grep -q 'raising the budget is the project.s decision: qargi project set PROJECT models.instruction_budget.fakeinst BYTES, at most 262144' <<<"$PREP" \
  && ok "the warning says that raising the budget is the project's decision and how, with the bound" || no "big: the way"
{ grep -qx 'NOTES:' "$RUN/task.md" && grep -q '^- AGENTS.md is 40000 bytes and the instruction budget of a member of fakeinst is 32768 bytes' "$RUN/task.md"; } \
  && ok "the task block carries the same line in a NOTES section" || no "big: task.md: $(cat "$RUN/task.md")"
{ [ "$(grep -n '^CARD:' "$RUN/task.md" | cut -d: -f1)" -lt "$(grep -n '^NOTES:' "$RUN/task.md" | cut -d: -f1)" ] \
    && [ "$(grep -n '^NOTES:' "$RUN/task.md" | cut -d: -f1)" -lt "$(grep -n '^TASK:' "$RUN/task.md" | cut -d: -f1)" ] \
    && grep -q '^SCOPE: none$' "$RUN/task.md" && grep -c '^SCOPE:' "$RUN/task.md" | grep -qx 1 && tail -n 1 "$RUN/task.md" | grep -q '^DONE: '; } \
  && ok "NOTES comes after the card and the paths and before TASK; SCOPE is one line, and DONE ends the block" || no "big: order"
BIGRUN=$RUN
out=$("$DA" local run "$BIGRUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(toml_json "$BIGRUN/home/.codex/config.toml")" = "$(jq -cS . <<<"$BASE")" ]; } \
  && ok "nothing raises the budget: the run's file is the baseline alone, with no $KEY" || no "big run: rc=$rc $out"

mkrepo over 100 AGENTS.override.md; echo "# the usual file" > "$T/repo-over/AGENTS.md"; python3 -I -c 'print("x" * 40000)' >> "$T/repo-over/AGENTS.md"; $LC -C "$T/repo-over" add -A; $LC -C "$T/repo-over" commit -q -m two
mkproj over "$own" over
prep over --slug o1
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 0 ]; } && ok "an override file in the root is read in place of AGENTS.md, so it is the one measured (here under the budget)" || no "override small: rc=$PREP_RC $PREP"
python3 -I -c 'print("y" * 50000)' >> "$T/repo-over/AGENTS.override.md"; $LC -C "$T/repo-over" commit -q -am three
prep over --slug o2
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 1 ] && grep -q '^qargi: warning: AGENTS.override.md is 50101 bytes' <<<"$PREP"; } && ok "and when the override file is the long one, it is the one named" || no "override big: rc=$PREP_RC $PREP"

mkrepo nobudget 40000; mkproj nobudget '{"local":"fakenone"}' nobudget
prep nobudget --slug nb1
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 0 ]; } && ok "a runtime that declares no budget: nothing is measured" || no "no budget: rc=$PREP_RC $PREP"

# --- the answer: models.instruction_budget.RUNTIME writes the key; the warning then measures against it
mkproj big "$own" big
"$DA" project set big models.instruction_budget.fakeinst 65536 >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -c '.models.instruction_budget' "$T/c/projects/big.json")" = '{"fakeinst":65536}' ]; } && ok "project set stores models.instruction_budget.RUNTIME as a number" || no "project set: rc=$rc $(cat "$T/o")"
"$DA" project validate big >"$T/o" 2>&1 && ok "the stored answers stay valid for project validate" || no "validate: $(cat "$T/o")"
prep big --slug b2
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 0 ] && ! grep -q '^NOTES:' "$RUN/task.md"; } && ok "with the answer above the file's size: no warning and no note" || no "answer, prepare: rc=$PREP_RC $PREP"
RUN2=$RUN
out=$("$DA" local run "$RUN2" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx "RUN_CONFIG_INSTRUCTION_BUDGET=$KEY=65536" <<<"$out" && grep -qx "RUN_CONFIG_BASELINE=$BASE" <<<"$out"; } \
  && ok "dry run: RUN_CONFIG_INSTRUCTION_BUDGET= shows the key and the bytes, RUN_CONFIG_BASELINE= stays the definition's" || no "dry run: rc=$rc $out"
[ ! -e "$RUN2/home/.codex/config.toml" ] && ok "a dry run writes nothing" || no "dry run wrote"
out=$("$DA" local run "$RUN2" 2>&1); rc=$?
CFG=$RUN2/home/.codex/config.toml
WANT=$(jq -cS --argjson n 65536 ".$KEY = \$n" <<<"$BASE")
{ [ "$rc" = 0 ] && [ "$(toml_json "$CFG")" = "$WANT" ] && grep -qx "$KEY = 65536" "$CFG" && [ "$(stat -c %a "$CFG")" = 600 ]; } \
  && ok "run config: the baseline plus $KEY = 65536 at the root, nothing else changed (mode 600)" || no "run config: rc=$rc $(toml_json "$CFG" 2>&1) $out"
jq -e --argjson b "$BASE" --arg k "$KEY" '.run_config.instruction_budget == {key: $k, bytes: 65536} and .run_config.baseline == $b and (.run_config.baseline | has($k) | not)' "$RUN2/dispatch.json" >/dev/null \
  && ok "dispatch.json: run_config.instruction_budget records the key and the bytes, run_config.baseline stays the definition's" || no "dispatch.json: $(jq -c .run_config "$RUN2/dispatch.json")"
# the budget written is the one the drift check held equal with the prepared request: the owner changes the answer after that check and before the configuration
# file is planned (a write between the two reads, made here by wrapping the check), and the plan still has the prepared 65536, never the new answer
out=$(python3 -I - "$TOOL/lib" "$RUN2" "$T/c/projects/big.json" "$SRC/tests" <<'PY' 2>&1
import json, sys
sys.path.insert(0, sys.argv[1])
import local_run as R
import prepared_request as PR
sys.path.insert(0, sys.argv[4])
from attempt_fixture import as_run
as_run(PR)                                           # the request is checked as local run checks it in its own process (this one is python3 -I -)
run, answers = sys.argv[2], sys.argv[3]
checked = PR.current
def current(*args, **kw):
    got = checked(*args, **kw)                       # the drift check passed against the answers as prepared
    with open(answers) as f:
        d = json.load(f)
    d["models"]["instruction_budget"]["fakeinst"] = 1
    with open(answers, "w") as f:
        json.dump(d, f)                              # then the answer changes, before the configuration file is planned
    return got
PR.current = current
plan = R.build(run, "big", "fakeinst", "write", None, None, None, None, [], dry=True)
print(json.dumps(plan["run_config"]["instruction_budget"]))
PY
); rc=$?
{ [ "$rc" = 0 ] && [ "$(tail -n 1 <<<"$out")" = '{"key": "project_doc_max_bytes", "bytes": 65536}' ] && [ "$(jq -c '.models.instruction_budget' "$T/c/projects/big.json")" = '{"fakeinst":1}' ]; } \
  && ok "the plan takes the budget from the prepared request the drift check validated, not from the answer changed after it" || no "budget after the check: rc=$rc $out"
"$DA" project set big models.instruction_budget.fakeinst 65536 >/dev/null 2>&1 || no "restore the answer"

"$DA" project set big models.instruction_budget.fakeinst 20000 >/dev/null 2>&1
prep big --slug b3
{ [ "$PREP_RC" = 0 ] && [ "$(warns)" = 1 ] && grep -q '^qargi: warning: AGENTS.md is 40000 bytes and the instruction budget of a member of fakeinst is 20000 bytes (set by models.instruction_budget.fakeinst): the last 20000 bytes' <<<"$PREP"; } \
  && ok "an answer under the file's size: the warning measures against the answer and names it" || no "low answer: rc=$PREP_RC $PREP"

# a project with no answer: the file, the dry run and the record are what they were
prep small --slug s2
out=$("$DA" local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && ! grep -q 'INSTRUCTION_BUDGET' <<<"$out"; } && ok "without the answer: the dry run prints no RUN_CONFIG_INSTRUCTION_BUDGET=" || no "dry run, no answer: rc=$rc $out"
out=$("$DA" local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(toml_json "$RUN/home/.codex/config.toml")" = "$(jq -cS . <<<"$BASE")" ] && ! grep -q "$KEY" "$RUN/home/.codex/config.toml" && ! jq -e '.run_config | has("instruction_budget")' "$RUN/dispatch.json" >/dev/null; } \
  && ok "without the answer: the baseline unchanged, byte for byte (no $KEY), and dispatch.json has no instruction_budget" || no "run, no answer: rc=$rc $out"

# --- the answer's bounds
for v in 262145 0 -5 1.5 '"65536"' true null '[1]' 1000000; do
  "$DA" project set big models.instruction_budget.fakeinst "$v" >"$T/o" 2>&1; rc=$?
  { [ "$rc" != 0 ] && grep -q 'models.instruction_budget.fakeinst: a whole number of bytes from 1 to 262144' "$T/o" && [ "$(jq -c '.models.instruction_budget' "$T/c/projects/big.json")" = '{"fakeinst":20000}' ]; } \
    && ok "refused: $v (nothing stored)" || no "set $v: rc=$rc $(cat "$T/o")"
done
"$DA" project set big models.instruction_budget.fakeinst 262144 >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -c '.models.instruction_budget' "$T/c/projects/big.json")" = '{"fakeinst":262144}' ]; } && ok "the upper bound itself, 262144, is accepted" || no "set 262144: rc=$rc $(cat "$T/o")"
"$DA" project set big models.instruction_budget.fakeinst 1 >/dev/null 2>&1 && ok "and so is 1" || no "set 1"
"$DA" project set big models.instruction_budget.nosuch 40000 >"$T/o" 2>&1; rc=$?
{ [ "$rc" != 0 ] && grep -q 'models.instruction_budget.nosuch: nosuch is not enabled for this project' "$T/o" && ! jq -e '.models.instruction_budget | has("nosuch")' "$T/c/projects/big.json" >/dev/null; } \
  && ok "a runtime the project has not enabled is refused" || no "set nosuch: rc=$rc $(cat "$T/o")"
"$DA" project set big models.instruction_budget '"lots"' >"$T/o" 2>&1; rc=$?
{ [ "$rc" != 0 ] && grep -q 'models.instruction_budget: an object like {RUNTIME: bytes}' "$T/o"; } && ok "a value that is not an object is refused" || no "set whole: rc=$rc $(cat "$T/o")"
unsetq() { (cd "$T" && "$DA" project unset "$@" >/dev/null 2>&1); }     # not from inside a run directory: unset is the lead's verb, and a member run is refused
unsetq big models.instruction_budget.fakeinst; rc=$?
{ [ "$rc" = 0 ] && ! jq -e '.models.instruction_budget.fakeinst' "$T/c/projects/big.json" >/dev/null 2>&1; } && ok "project unset removes it" || no "unset: rc=$rc"

# --- the answer binds the prepared request: a change after prepare is refused with re-prepare guidance, and the file is not written
"$DA" project set big models.instruction_budget.fakeinst 65536 >/dev/null 2>&1
prep big --slug b4
RUN4=$RUN
"$DA" project set big models.instruction_budget.fakeinst 70000 >/dev/null 2>&1
out=$("$DA" local run "$RUN4" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 're-prepare' <<<"$out" && [ ! -e "$RUN4/home/.codex/config.toml" ] && [ ! -e "$RUN4/dispatch.json" ]; } \
  && ok "drift: the answer changed after prepare, so the run is refused (re-prepare) and writes nothing" || no "drift: rc=$rc $out"
unsetq big models.instruction_budget.fakeinst
out=$("$DA" local run "$RUN4" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 're-prepare' <<<"$out"; } && ok "drift: the answer removed after prepare is refused as well" || no "drift removed: rc=$rc $out"
# a run prepared with none is refused when the answer appears
prep big --slug b5
RUN5=$RUN
"$DA" project set big models.instruction_budget.fakeinst 65536 >/dev/null 2>&1
out=$("$DA" local run "$RUN5" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 're-prepare' <<<"$out"; } && ok "drift: an answer set after prepare is refused" || no "drift set: rc=$rc $out"

# --- an answer for a runtime whose definition declares no budget writes nothing and says so
mkproj nobudget '{"local":"fakenone"}' nobudget
"$DA" project set nobudget models.instruction_budget.fakenone 65536 >/dev/null 2>&1 || no "set for fakenone"
prep nobudget --slug nb2
out=$("$DA" local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q 'note: models.instruction_budget.fakenone is set, but the definition of fakenone declares no instruction budget' <<<"$out"; } \
  && ok "a runtime with no declared budget: the answer is noted and nothing is written" || no "no budget, answer: rc=$rc $out"
[ "$(toml_json "$RUN/home/.codex/config.toml" 2>/dev/null)" = "$(jq -cS . <<<"$BASE")" ] && ok "(and its run file is the baseline alone)" || no "no budget: file"

[ "$fail" = 0 ] && echo "ALL PASS" || { echo "FAILED"; exit 1; }

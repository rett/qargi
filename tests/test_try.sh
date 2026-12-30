#!/usr/bin/env bash
# `qargi try`: the first task ends as it says, and it is checked with the program that shares no code with qargi; the data directory of the person is
# byte-identical afterwards, whatever variables are set and whatever lies in the way; a machine without what it needs gets a reason and no directory; --clean
# removes what was made and nothing else. Run: tests/test_try.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
SRC=$PWD
T=$(mktemp -d); T=$(cd "$T" && pwd -P); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
ok() { echo "ok $1"; }
no() { echo "FAIL $1"; fail=1; }
unset QARGI_CONF QARGI_STATE
export HOME=$T/u
VR=tests/conformance/check-record/verify-record.py
# the tool as install.sh --copy leaves it, so what the installer does not copy is missing here too
TOOL=$T/inst/.local/share/qargi; mkdir "$T/inst"
out=$(env -u QARGI_HOME -u XDG_DATA_HOME -u XDG_CONFIG_HOME HOME="$T/inst" bash "$SRC/install.sh" --user --copy 2>&1) || { no "install.sh --user --copy: $out"; exit 1; }
DA=$TOOL/bin/qargi C=$T/u/.cache/qargi-try

# the data of a person: the default place, and one place for each variable that moves it
for d in u/.qargi home conf state; do
  mkdir -p "$T/$d/config/projects" "$T/$d/projects" "$T/$d/state"
  printf '{"project":"mine"}\n' | tee "$T/$d/config/projects/mine.json" "$T/$d/projects/mine.json" >/dev/null
  echo line > "$T/$d/state/audit.log"; ln -s audit.log "$T/$d/state/link"
  mkdir -m 777 "$T/$d/state/run-owners"   # a record of agents and runs that a hook refuses to use
done
data() { (cd "$T" && find u/.qargi home conf state -printf '%p %y %m %s %T@ %l\n' | sort; find u/.qargi home conf state -type f -exec sha256sum {} + | sort); }
before=$(data)
same() { [ "$(data)" = "$before" ] && ok "$1: the data of the person is byte for byte as it was" || no "$1: data changed: $(diff <(echo "$before") <(data))"; }
cd "$T" || exit 1

probe=$(python3 -I -c 'import json, sys; sys.path.insert(0, sys.argv[1] + "/lib"); import member_sandbox as s
print(s.probe("process", json.load(open(sys.argv[1] + "/lib/first-task/stand-in.json"))["dispatch"]["sandbox"])[0])' "$TOOL" 2>&1)
if [ "$probe" != True ]; then
  [ "${QARGI_TEST_REQUIRE_SANDBOX:-0}" != 1 ] || no "the member sandbox is required here and does not work: $probe"
  out=$("$DA" try 2>&1); rc=$?
  [ $rc = 1 ] && [ ! -e "$C" ] && ok "without the sandbox it stops, with nothing made" || no "no sandbox: rc=$rc $out"
  echo "skip: the member sandbox does not work on this host, so no first task"
  exit $fail
fi

# --- what stops it, before anything is made
nothing() { # NAME PATTERN: after a run that gave $out and $rc
  [ "$rc" = 1 ] && grep -qE "$2" <<<"$out" && [ ! -e "$C" ] && ok "$1: exit 1 with the reason, and no directory" || no "$1: rc=$rc $out $(ls -A "$C" 2>&1)"
}
nogl=$T/nogl; mkdir "$nogl"
while IFS= read -r -d : d; do for f in "$d"/*; do b=${f##*/}; [ "$b" = gitleaks ] || [ -e "$nogl/$b" ] || [ ! -x "$f" ] || ln -s "$f" "$nogl/$b"; done; done <<<"$PATH:"
out=$(PATH=$nogl "$DA" try 2>&1); rc=$?; nothing "without gitleaks" '^fail  gitleaks: gitleaks is not on PATH'
out=$(QARGI_BWRAP=$T/none "$DA" try 2>&1); rc=$?; nothing "without bwrap" '^warn  bwrap: .*is not installed'
out=$(XDG_CACHE_HOME=$HOME/.qargi "$DA" try 2>&1); rc=$?; nothing "a cache directory in the data directory" '^fail  place: .*inside a data directory'
out=$(env "QARGI_MEMBER_""RUN=1" "$DA" try 2>&1); rc=$?
[ $rc = 2 ] && grep -qF "[member-lead-verb]" <<<"$out" && [ ! -e "$C" ] && ok "a member run is refused" || no "member run: rc=$rc $out"
for a in --home "--clean --commands" "--qargi-home=$T/home"; do
  # shellcheck disable=SC2086
  out=$("$DA" try $a 2>&1); rc=$?; [ $rc = 2 ] && grep -q "^usage: qargi try" <<<"$out" && [ ! -e "$C" ] && ok "try $a: a usage error" || no "try $a: rc=$rc $out"
done
mkdir -p "$T/x1"; ln -s "$HOME/.qargi" "$T/x1/qargi-try"
for a in "" --clean; do
  out=$(XDG_CACHE_HOME=$T/x1 "$DA" try $a 2>&1); rc=$?
  [ $rc = 1 ] && grep -q "is not a directory of its own" <<<"$out" && ok "a link where its directory goes is not followed (try${a:+ $a})" || no "link, try $a: rc=$rc $out"
done
same "every refusal"

# --- the first task, with every variable set that names other data and a link at the first name; ssh-keygen, the first command, notes what it was handed
real=$(command -v ssh-keygen); mkdir "$T/spy"; printf '#!/bin/sh\n[ -e %q ] || env > %q\nexec %q "$@"\n' "$T/handed" "$T/handed" "$real" > "$T/spy/ssh-keygen"; chmod 755 "$T/spy/ssh-keygen"
mkdir -p "$C"; chmod 700 "$C"; ln -s "$HOME/.qargi" "$C/1"
out=$(env PATH="$T/spy:$PATH" QARGI_HOME="$T/home" QARGI_CONF="$T/conf" QARGI_STATE="$T/state" QARGI_PROJECT=mine QARGI_LEAD=someone QARGI_INSTANCE=mine QARGI_ROLE=build \
  QARGI_ROLES=none QARGI_VERB=x QARGI_NESTED=1 QARGI_DRY=1 QARGI_DRY_RUN=1 QARGI_RUN_TMP="$T/home" QARGI_RUNS_ROOT="$T/home" QARGI_LEAD_RUNTIME=codex QARGI_CATALOG="$T/home" QARGI_AGENT_FILE="$T/home/x" \
  QARGI_CLOUD_PROJECT=mine QARGI_CLOUD_WORKSPACE=w QARGI_GATE_TEST_NO_OVERLAY=1 CHECK_RECORD_KEY="$T/home/k" CHECK_RECORD_TRUST="$T/home" CHECK_RECORD_PROFILES="$T/home" GATE_LEDGER="$T/home/ledger" \
  XDG_CONFIG_HOME="$T/home" XDG_STATE_HOME="$T/home" XDG_DATA_HOME="$T/home" TMPDIR="$T/home" GIT_DIR="$T/home/g" GIT_WORK_TREE="$T/home" GIT_INDEX_FILE="$T/home/i" GITLEAKS_CONFIG="$T/home/c" "$DA" try 2>&1); rc=$?
sed -E 's#qargi-try/2#qargi-try/1#; s#records/[^ ]*/0001\.pass#records/KEY/0001.pass#' <<<"$out" > "$T/got"
[ $rc = 0 ] && diff "$SRC/tests/golden/try.txt" "$T/got" > "$T/diff" && ok "qargi try: exit 0 and the expected text" || no "qargi try: rc=$rc $(cat "$T/diff" "$T/got")"
[ "$(cut -d= -f1 "$T/handed" | grep -vxE 'PWD|OLDPWD|SHLVL|_|XDG_RUNTIME_''DIR' | sort | tr '\n' ' ')" = "GIT_CONFIG_GLOBAL GIT_CONFIG_NOSYSTEM HOME LANG PATH QARGI_HOME QARGI_RUN_TMP TERM TMPDIR " ] \
  && ! grep -E '^(HOME|QARGI_HOME|QARGI_RUN_TMP|TMPDIR)=' "$T/handed" | grep -vq "=$C/2/" && ok "a command gets only the listed variables, and those that name a place name the new directory" || no "handed on: $(cat "$T/handed")"
W=$C/2; g() { git -C "$W/repo" "$@"; }
tree() { git -C "$W/repo" rev-parse "$1^{tree}"; }
recs() { find "$W/records" -name "*.$1.json"; }
{ [ "$(recs fail | wc -l)" = 1 ] && [ "$(recs pass | wc -l)" = 1 ] && [ "$(jq -r .key.tree "$(recs fail)")" = "$(tree agent/sub-1)" ] && [ "$(jq -r .key.tree "$(recs pass)")" = "$(tree agent/sub-2)" ]; } \
  && ok "one fail record for the tree of attempt 1 and one pass record for the tree of attempt 2" || no "records: $(recs '*')"
{ [ "$(tree main)" = "$(tree agent/sub-2)" ] && [ "$(tree main)" != "$(tree agent/sub-1)" ] && ! g merge-base --is-ancestor agent/sub-1 main && [ -z "$(g status --porcelain)" ]; } \
  && ok "main holds attempt 2 and not attempt 1, and the checkout is clean" || no "main: $(g log --oneline --graph --all)"
v() { (cd "$W" && python3 -I "$TOOL/$VR" "$@" 2>&1); }
v key "$(dirname "$(recs fail)")" --repo repo --checks checks.txt | grep -qx "verdict fail" && v key "$(dirname "$(recs pass)")" --repo repo --checks checks.txt | grep -qx "verdict pass" \
  && v audit records | grep -q "^audit intact" && ok "the independent program says verdict fail, verdict pass and audit intact" || no "verify-record: $(v audit records)"
{ [ "$(jq -s '[.[] | select(.run)] | map(.run) | unique | length' "$W/home/state/local-runs.jsonl")" = 2 ] && [ ! -e "$W/home/state/run-owners" ]; } \
  && ok "its two runs are started by qargi itself, so no agent of a session is tied to them" || no "runs: $(cat "$W/home/state/local-runs.jsonl") $(ls -A "$W/home/state")"
grep -q '"verb":"project:attach".*"approved":"qargi try: throwaway project"' "$W/home/state/audit.log" && ok "its audit log has the words that qargi gave itself" || no "audit log: $(cat "$W/home/state/audit.log")"
out=$("$DA" try --commands 2>&1)
{ [ "$(grep -cE '^[0-9]+  qargi ' <<<"$out")" = 16 ] && [ "$(grep -cE '^[0-9]+  ' <<<"$out")" = "$(find "$W/log" -name '[0-9]*.txt' | wc -l)" ]; } && ok "--commands lists the 16 commands of qargi among all it ran, one log each" || no "--commands: $out"
out=$("$DA" try --verify-lines); rc=$?
{ [ $rc = 0 ] && [ "$(grep -vc "^#" <<<"$out")" = 3 ] && grep -q "^# .*no --trust DIR" <<<"$out" && got=$(bash -e <<<"$out" 2>&1) && grep -q '^Good "check-record/1" signature for try-signer' <<<"$got" && [ "$(tail -n 1 <<<"$got")" = "verdict pass" ]; } \
  && ok "--verify-lines prints three commands, which verify the record, and says whose lists they trust" || no "--verify-lines: rc=$rc $out ${got:-}"
same "a first task with every variable set and a link at its first name"

# --- an outcome other than the expected one is no first task
T2=$T/tool2; cp -r "$TOOL" "$T2"; sed -i 's/CALC.replace("a + b", "a - b") + SUB/CALC + SUB + "\\n"/' "$T2/lib/first-task/stand-in/member.py"
out=$(XDG_CACHE_HOME=$T/x3 "$T2/bin/qargi" try 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^qargi try: not as expected" <<<"$out" && grep -q "^  qargi gate merge" <<<"$out" && grep -q "^logs: " <<<"$out" && ! grep -q "what you saw" <<<"$out"; } \
  && ok "a first attempt that passes the check ends with the command, its output, the logs and exit 1" || no "other outcome: rc=$rc $out"

# --- killed while a command of it still works, and a place that others may rename
T3=$T/tool3; cp -r "$TOOL" "$T3"; sed -i 's/^if __name__ == "__main__":/&\n    __import__("time").sleep(6)/' "$T3/lib/first-task/stand-in/member.py"
XDG_CACHE_HOME=$T/x4 "$T3/bin/qargi" try >/dev/null 2>&1 & pid=$!
for _ in $(seq 600); do compgen -G "$T/x4/qargi-try/1/runs/*/dispatch.json" >/dev/null && break; sleep 0.1; done
kill -9 "$pid"; wait "$pid" 2>/dev/null
out=$(XDG_CACHE_HOME=$T/x4 "$DA" try --clean 2>&1); rc=$?
{ [ $rc = 1 ] && [ -d "$T/x4/qargi-try/1/home" ] && grep -q "still runs: left alone" <<<"$out"; } && ok "after a kill --clean leaves the directory while a command works in it" || no "clean, killed: rc=$rc $out"
for _ in $(seq 60); do out=$(XDG_CACHE_HOME=$T/x4 "$DA" try --clean 2>&1); rc=$?; [ $rc = 0 ] && break; sleep 1; done
[ $rc = 0 ] && [ ! -e "$T/x4/qargi-try" ] && ok "and removes it once that has ended" || no "clean, ended: rc=$rc $out"
mkdir -p "$T/wide"; chmod 777 "$T/wide"; out=$(XDG_CACHE_HOME=$T/wide/c "$DA" try 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "every user may rename" <<<"$out" && [ -z "$(ls -A "$T/wide")" ]; } && ok "a place below a directory every user may write in is refused" || no "wide: rc=$rc $out"
chmod 1777 "$T/wide"; out=$(XDG_CACHE_HOME=$T/wide/c "$DA" try --clean 2>&1); rc=$?; [ $rc = 0 ] && ok "and a sticky one is not" || no "sticky: rc=$rc $out"

# --- --clean
echo mine > "$C/notes"
mv "$C/2" "$T/aside"; ln -s "$HOME/.qargi" "$C/2"
out=$("$DA" try --clean 2>&1); rc=$?
[ $rc = 1 ] && [ -L "$C/2" ] && grep -q "2 is not the directory that qargi try made there: left alone" <<<"$out" && ok "--clean leaves a link in the place of a directory it made, and says so" || no "clean, link: rc=$rc $out"
rm "$C/2"; cp -r "$T/aside" "$C/2"
out=$("$DA" try --clean 2>&1); rc=$?; [ $rc = 1 ] && [ -d "$C/2/home" ] && ok "and a copy of it" || no "clean, copy: rc=$rc $out"
rm -rf "$C/2"; mv "$T/aside" "$C/2"; ln -s "$HOME/.qargi" "$C/2/to-data"
(exec 9<>"$C/2/in-use"; flock 9; "$DA" try --clean >"$T/o" 2>&1); rc=$?
[ $rc = 1 ] && [ -d "$C/2/home" ] && grep -q "still runs: left alone" "$T/o" && ok "and one in use" || no "clean, in use: rc=$rc $(cat "$T/o")"
out=$("$DA" try --clean 2>&1); rc=$?
[ $rc = 0 ] && [ ! -e "$C/2" ] && [ -L "$C/1" ] && [ "$(cat "$C/notes")" = mine ] && grep -q "left alone: .*/notes" <<<"$out" && grep -qx "removed ~/.cache/qargi-try/2" <<<"$out" && ok "else it removes what was made, and leaves what was not" || no "clean: rc=$rc $out $(ls -A "$C")"
rm "$C/1" "$C/notes"
out=$("$DA" try --clean 2>&1); rc=$?; [ $rc = 0 ] && [ ! -e "$C" ] && ok "with nothing else there, its own directory goes too" || no "clean, all: rc=$rc $out $(ls -A "$C")"
out=$("$DA" try --verify-lines 2>&1); rc=$?; [ $rc = 1 ] && grep -q "run qargi try" <<<"$out" && [ ! -e "$C" ] && ok "with nothing made, --verify-lines says so and makes nothing" || no "verify-lines, none: rc=$rc $out"
same "after --clean"

"$DA" help | awk '/^Usage:/ { getline; getline; t = $0; getline; print t ": " $1 }' | grep -qx "Start here: try" && ok "the overview of the help starts with it" || no "help: $("$DA" help | head -20)"

[ $fail = 0 ] && echo "test_try: all passed"
exit $fail

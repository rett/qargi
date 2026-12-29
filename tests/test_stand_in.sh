#!/usr/bin/env bash
# The stand-in runtime of `qargi try` (lib/first-task/): it is a runtime only in a data directory which that verb made, its member does the prepared
# tasks and nothing else, and its runs go through the real verbs under the strong sandbox, with a pinned script.
# Run: tests/test_stand_in.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
SRC=$PWD
T=$(mktemp -d); T=$(cd "$T" && pwd -P); fail=0
trap 'kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
ok() { echo "ok $1"; }
no() { echo "FAIL $1"; fail=1; }
unset QARGI_CONF QARGI_STATE
export QARGI_HOME=$T/home QARGI_RUN_TMP=$T/tmp TMPDIR=$T/tmp
mkdir -p "$T/home/config" "$T/tmp" "$T/runs"
TOOL=$T/tool; copy_tool "$SRC" "$TOOL"
DA=$TOOL/bin/qargi MEMBER=$TOOL/lib/first-task/stand-in/member.py
cd "$T" || exit 1

mkrepo() { # DIR: the prepared project, one commit on main
  git init -q -b main "$1"
  python3 -I - "$MEMBER" "$1" <<'PY'
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("member", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
for name, text in m.TASKS["calc-sub"]["files"].items():
    with open(os.path.join(sys.argv[2], name), "w") as f:
        f.write(text)
PY
  git -C "$1" add . && git -C "$1" -c user.name=t -c user.email=t@example.invalid commit -qm base
}
mkrepo "$T/repo"

# --- where it is a runtime
absent() { ! "$DA" provider list | grep -q stand-in && ! "$DA" provider check stand-in >/dev/null 2>&1 \
  && ! "$DA" project attach "$T/repo" --name p --methodology plain --provider-local stand-in --url https://example.invalid/p >"$T/o" 2>&1 && grep -q "stand-in" "$T/o"; }
absent && ok "a data directory of a person does not know the stand-in: no list, no check, no project" || no "offered in an ordinary data directory: $(cat "$T/o")"
printf '{"home": "%s"}\n' "$T/elsewhere" > "$T/home/first-task.json"
absent && ok "nor one with a copy of the record of another directory" || no "a copied record turns it on"
printf '{"home": "%s"}\n' "$T/home" > "$T/home/first-task.json"
out=$("$DA" provider check stand-in 2>&1); [ $? = 0 ] && grep -qx "stand-in: 0 failures, 0 warnings" <<<"$out" && ok "provider check is clean where qargi try made the directory" || no "check: $out"

# --- the member, alone
work() { # NAME TASK-LINES: a clone with RUN/git beside it, and the member's answer in OUT, MOUT and MRC
  rm -rf "$T/m"; mkdir -p "$T/m/out"; git clone -q "$T/repo" "$T/m/clone" 2>/dev/null
  printf '#!/bin/sh\nexec git -c user.name=m -c user.email=m@example.invalid "$@"\n' > "$T/m/git"; chmod +x "$T/m/git"
  [ -z "${3:-}" ] || (cd "$T/m/clone" && echo "$3" >> calc.py && ../git commit -qam other)
  MHEAD=$(git -C "$T/m/clone" rev-parse HEAD)
  MOUT=$(printf 'BASE: main\nSCOPE: calc.py\nPROJECT: p\n\nTASK:\n%s\n\nDONE: python3 -B test_calc.py\n' "$2" | python3 -I "$MEMBER" --clone "$T/m/clone" --out "$T/m/out" 2>&1); MRC=$?
}
refused() { [ "$MRC" = 3 ] && grep -q "^BLOCKED: the stand-in knows only the prepared tasks" <<<"$MOUT" && [ -z "$(ls -A "$T/m/out")" ] \
  && [ "$(git -C "$T/m/clone" rev-parse HEAD)" = "$MHEAD" ] && [ -z "$(git -C "$T/m/clone" status --porcelain)" ]; }
work none "Add a function mul(a, b) to calc.py."; refused && ok "a task without the line of a prepared one is BLOCKED, exit 3, nothing written" || no "no line: $MRC $MOUT"
work unknown "stand-in: calc-mul 1"; refused && ok "so is an unknown task" || no "unknown: $MRC $MOUT"
work attempt "stand-in: calc-sub 3"; refused && ok "and an unknown attempt" || no "attempt: $MRC $MOUT"
work two "$(printf 'stand-in: calc-sub 1\nstand-in: calc-sub 2')"; refused && ok "and two lines" || no "two: $MRC $MOUT"
work other "stand-in: calc-sub 2" "# another project"; refused && ok "and a repository that is not the prepared project, with the right line" || no "other repository: $MRC $MOUT"
[ "$(sed -n "s/^import //p" "$MEMBER" | tr "\n" " ")" = "argparse json os re subprocess sys " ] && ok "the script imports no module for the network" || no "the imports of member.py are not the expected ones"

# --- through the real verbs
probe=$(python3 -I -c 'import json, sys; sys.path.insert(0, sys.argv[1] + "/lib"); import member_sandbox as s
print(s.probe("process", json.load(open(sys.argv[1] + "/lib/first-task/stand-in.json"))["dispatch"]["sandbox"])[0])' "$TOOL" 2>&1)
if [ "$probe" != True ]; then
  [ "${QARGI_TEST_REQUIRE_SANDBOX:-0}" != 1 ] || no "the member sandbox is required here and does not work: $probe"
  echo "skip: the member sandbox does not work on this host, so no run of the stand-in"
  [ $fail = 0 ] && echo "test_stand_in: all passed"; exit $fail
fi
token() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$1"; }
approve() { local o; o=$("$@" 2>&1); "$@" --plan "$(token "$o")" --approved "for the test" 2>&1; }
PY=$(python3 -I -c 'import os, sys; print(os.path.realpath(sys.executable))')
out=$(approve "$DA" project attach "$T/repo" --name p --methodology plain --provider-local stand-in --url https://example.invalid/p) || no "attach: $out"
pin() { approve "$DA" provider accept stand-in --surface local --project p --executable "$PY" --script "$1" --flag -I; }
out=$(pin "$MEMBER") || no "pin: $out"
prep() { # SLUG TASK-LINE -> RUN
  printf 'Add a function sub(a, b) to calc.py.\n%s\n' "$2" > "$T/task"
  RUN=$("$DA" local prepare --repo "$T/repo" --base main --slug "$1" --scratch "$T/runs" --role build --task-file "$T/task" --done "python3 -B test_calc.py" --scope calc.py 2>"$T/o" | sed -n 's/^RUN=//p')
  [ -n "$RUN" ] || no "prepare $1: $(cat "$T/o")"
}
for n in 1 2; do
  prep "sub-$n" "stand-in: calc-sub $n"
  out=$("$DA" local run "$RUN" 2>&1); rc=$?
  [ $rc = 0 ] && grep -qx SANDBOX=strong <<<"$out" && grep -qx OUTCOME=ok <<<"$out" && ok "attempt $n runs under the strong sandbox and ends ok" || no "run $n: rc=$rc $out"
  out=$("$DA" local verify "$RUN" 2>&1); [ $? = 0 ] && grep -q "^refs unchanged" <<<"$out" && ok "attempt $n: refs unchanged" || no "verify $n: $out"
  out=$("$DA" review check "$RUN/out" 2>&1); [ $? = 0 ] && grep -q "^0 fail" <<<"$out" && ok "attempt $n passes the check of its form" || no "review check $n: $out"
  jq -e '.status == "DONE" and .done.exit_code == 0' "$RUN/out/manifest.json" >/dev/null && ok "attempt $n reports success" || no "manifest $n"
  (cd "$RUN/clone" && python3 -B test_calc.py >/dev/null 2>&1); echo "$?" >> "$T/checks"
done
[ "$(tr '\n' ' ' < "$T/checks")" = "1 0 " ] && ok "the check fails on attempt 1 and passes on attempt 2" || no "checks: $(cat "$T/checks")"
prep net "Fetch https://example.invalid/ and add what it says."
out=$("$DA" local run "$RUN" 2>&1); rc=$?
grep -qx OUTCOME=refused <<<"$out" && grep -qx EXIT=3 <<<"$out" && [ $rc != 0 ] && grep -q "^BLOCKED:" "$RUN/out/transcript" && ok "a task that is not prepared is refused through the run too" || no "blocked run: rc=$rc $out"

# --- the network of its sandbox: another script in its place, pinned with an approval, reaches no listener of the host
cat > "$T/listen.py" <<'PY'
import socket, sys
s = socket.create_server(("127.0.0.1", 0))
with open(sys.argv[1] + ".new", "w") as f:
    f.write(str(s.getsockname()[1]))
import os
os.rename(sys.argv[1] + ".new", sys.argv[1])
while True:
    s.accept()[0].close()
PY
spawn_bg python3 -I "$T/listen.py" "$T/port"
end=$((SECONDS + 30)); until [ -s "$T/port" ] || [ $SECONDS -ge $end ]; do sleep 0.05; done
cat > "$T/connect.py" <<PY
import socket, sys
sys.stdin.read()
try:
    socket.create_connection(("127.0.0.1", $(cat "$T/port")), 5)
    print("CONNECTED")
except OSError as e:
    print("NO NETWORK")
PY
python3 -I "$T/connect.py" </dev/null | grep -qx CONNECTED || no "(setup) the listener does not answer outside the sandbox"
out=$(pin "$T/connect.py") || no "pin the other script: $out"
prep net2 "stand-in: calc-sub 2"; "$DA" local run "$RUN" >"$T/o" 2>&1
grep -qx "NO NETWORK" "$RUN/out/transcript" && ok "a member of the stand-in has no network" || no "network: $(cat "$RUN/out/transcript" "$T/o")"

# --- the pin
out=$(pin "$MEMBER") || no "pin again: $out"
prep drift "stand-in: calc-sub 2"; printf '\n' >> "$MEMBER"
out=$("$DA" local run "$RUN" 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "[runtime-program-drift]" <<<"$out" && ok "a script changed by one byte is refused" || no "drift: rc=$rc $out"

[ $fail = 0 ] && echo "test_stand_in: all passed"
exit $fail

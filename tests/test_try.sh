#!/usr/bin/env bash
# `qargi try`: the first task ends as it says, checked with the program that shares no code with qargi; the data directory of the person stays
# byte-identical.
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

# the default place, and one place for each variable that moves it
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
for p in "$PATH:" "bin:$PATH" "/proc/self/cwd:$PATH"; do
  out=$(PATH=$p "$DA" try 2>&1); rc=$?; nothing "a PATH that the gate refuses (${p//"$PATH"/...})" '^fail  path: the PATH entry .*the tree under test could supply the shell or a tool'
  grep -qF 'fix: start qargi try with a PATH without it' <<<"$out" || no "no remedy for the PATH: $out"
done
out=$(QARGI_BWRAP=$T/none "$DA" try 2>&1); rc=$?; nothing "without bwrap" '^  missing  QARGI_BWRAP names'
printf '#!/bin/sh\n[ "$1" != --version ] || { echo bubblewrap 0.9.0; exit 0; }\necho "bwrap: setting up uid map: Permission denied" >&2\nexit 1\n' > "$T/nobox"; chmod 755 "$T/nobox"
cp -a "$TOOL" "$T/ubuntu"; mkdir -p "$T/sys/kernel"; echo 1 > "$T/sys/kernel/apparmor_restrict_unprivileged_userns"; sed -i "s#proc_sys=\"/proc/sys\"#proc_sys=\"$T/sys\"#" "$T/ubuntu/lib/sandbox_help.py"
out=$(QARGI_BWRAP=$T/nobox "$T/ubuntu/bin/qargi" try 2>&1); rc=$?; nothing "without namespaces" '^           \(kernel.apparmor_restrict_unprivileged_userns is 1\)|apparmor_restrict_unprivileged_userns is 1'
{ grep -q "^This machine does not let qargi set up its sandbox" <<<"$out" && ! grep -q "sysctl -w" <<<"$out" && grep -q "AppArmor profile" <<<"$out" && grep -q "^  more     https://.*#when-the-sandbox-cannot-be-set-up$" <<<"$out" \
  && ! grep -qiE "expected|qargi gate|sandbox profile" <<<"$out"; } && ok "it says in plain words what is missing, the cause, what to do and where to read on" || no "explanation: $out"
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

# --- the first task, with every variable set that names other data; ssh-keygen, the first command, notes what it was handed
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
checked() { jq -r .result "$W/home/state/task-checks/$(tree "$1")"/*.json; }
{ [ "$(checked agent/sub-1)" = fail ] && [ "$(checked agent/sub-2)" = pass ] && [ -z "$(recs fail)" ] && [ "$(recs pass | wc -l)" = 1 ] && [ "$(jq -r '.payload | @base64d | fromjson | .predicate.key.tree' "$(recs pass)")" = "$(tree agent/sub-2)" ]; } \
  && ok "the task check failed attempt 1 and passed attempt 2, and one signed pass record is for the tree of attempt 2" || no "records: $(recs '*')"
{ [ "$(tree main)" = "$(tree agent/sub-2)" ] && [ "$(tree main)" != "$(tree agent/sub-1)" ] && ! g merge-base --is-ancestor agent/sub-1 main && [ -z "$(g status --porcelain)" ]; } \
  && ok "main holds attempt 2 and not attempt 1, and the checkout is clean" || no "main: $(g log --oneline --graph --all)"
v() { (cd "$W" && python3 -I "$TOOL/$VR" "$@" 2>&1); }
v key "$(dirname "$(recs pass)")" --repo repo --checks checks.txt | grep -qx "verdict pass" \
  && v audit records | grep -q "^audit intact" && ok "the independent program says verdict pass and audit intact" || no "verify-record: $(v audit records)"
{ [ "$(jq -s '[.[] | select(.run)] | map(.run) | unique | length' "$W/home/state/local-runs.jsonl")" = 2 ] && [ ! -e "$W/home/state/run-owners" ]; } \
  && ok "its two runs are started by qargi itself, so no agent of a session is tied to them" || no "runs: $(cat "$W/home/state/local-runs.jsonl") $(ls -A "$W/home/state")"
grep -q '"verb":"project:attach".*"approved":"qargi try: throwaway project"' "$W/home/state/audit.log" && ok "its audit log has the words that qargi gave itself" || no "audit log: $(cat "$W/home/state/audit.log")"
out=$("$DA" try --commands 2>&1)
{ [ "$(grep -cE '^[0-9]+  qargi ' <<<"$out")" = 16 ] && [ "$(grep -cE '^[0-9]+  ' <<<"$out")" = "$(find "$W/log" -name '[0-9]*.txt' | wc -l)" ]; } && ok "--commands lists the 16 commands of qargi among all it ran, one log each" || no "--commands: $out"
out=$("$DA" try --verify-lines); rc=$?
{ [ $rc = 0 ] && [ "$(grep -vc "^#" <<<"$out")" = 5 ] && grep -q "^# .*no --trust DIR" <<<"$out" && got=$(bash -e <<<"$out" 2>&1) && grep -q '^Good "check-record/2" signature for try-signer' <<<"$got" && [ "$(tail -n 1 <<<"$got")" = "verdict pass" ]; } \
  && ok "--verify-lines prints five commands, which verify the record, and says whose lists they trust" || no "--verify-lines: rc=$rc $out ${got:-}"
same "a first task with every variable set and a link at its first name"

# --- an outcome other than the expected one is no first task
T2=$T/tool2; cp -a "$TOOL" "$T2"; sed -i 's/CALC.replace("a + b", "a - b") + SUB/CALC + SUB + "\\n"/' "$T2/lib/first-task/stand-in/member.py"
out=$(XDG_CACHE_HOME=$T/x3 "$T2/bin/qargi" try 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^qargi try: not as expected" <<<"$out" && grep -q "^  qargi review apply" <<<"$out" && grep -q "^logs: " <<<"$out" && ! grep -q "what you saw" <<<"$out"; } \
  && ok "a first attempt that passes the check ends with the command, its output, the logs and exit 1" || no "other outcome: rc=$rc $out"

# --- an answer of another form: the answers that the first task got, each broken in one way
python3 -I - "$TOOL" "$W" >"$T/o" 2>&1 <<'PY'
import contextlib, glob, io, os, sys
tool, made = sys.argv[1:]
sys.path.insert(0, tool + "/lib")
import first_task as F

class Again(F.Try):
    def __init__(self, change=None, passes=True):
        self.passes = passes                              # the logs of attempt 1 come first, and a name that both have is there twice
        self.place, self.dir, self.change = F.Place({"HOME": "/nonexistent"}), made, change or {}
        self.env, self.busy = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null"), open(os.devnull)

    def write(self, name, text):
        pass

    def run(self, name, line, want=0, **values):
        log = sorted(glob.glob("%s/log/[0-9][0-9]-%s.txt" % (made, name)))[-self.passes]
        with open(log, encoding="utf-8") as f:
            out = f.read().split("\n", 1)[1].rsplit("exit %d\n" % want, 1)[0]
        self.last = (line, self.change.get(name, lambda x: x)(out), want, log)

def attempt(change=None, n="2"):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            Again(change, n == "2").attempt(n, n == "2")
        return "as expected"
    except F.Stop as e:
        return str(e)
    except Exception as e:
        return "TRACEBACK %r" % e

def case(what, got, why):
    good = got.startswith("not as expected (" + why) and "\nlogs: %s/log" % made in got
    print("ok %s: the stop with the logs" % what if good else "FAIL %s: %s" % (what, got))

def file_case(what, path, text, why):
    with open(path, "rb") as f:
        old = f.read()
    os.chmod(path, 0o600)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    case(what, attempt(), why)
    with open(path, "wb") as f:
        f.write(old)

got = attempt()
print("ok the answers as they were: as expected" if got == "as expected" else "FAIL as they were: " + got)
got = attempt(n="1")
print("ok those of attempt 1 too" if got == "as expected" else "FAIL attempt 1 as it was: " + got)
case("a review apply without its check", attempt({"review-apply": lambda x: x.replace("task check: ", "")}, "1"), "no fail of the task check")
case("a merge refused for something else", attempt({"review-merge": lambda x: x.replace("task-check-failed", "x")}, "1"), "the merge was not refused for the failed check")
gate = "the last line is no result of the gate"
case("a line after the result of the gate", attempt({"gate-merge": lambda x: x + "note: later\n"}), gate)
case("no output of the gate", attempt({"gate-merge": lambda x: ""}), gate)
first = Again()
first.run("prepare", "")
manifest = first.find(r"^RUN=(.+)$", "no run") + "/out/manifest.json"
for text, why in (("", "JSONDecodeError"), ("[]", "TypeError"), ('{"status": "DONE"}', "KeyError")):
    file_case("the report %r" % text, manifest, text, "the report cannot be read: " + why)
record, = glob.glob(made + "/records/**/*.pass.json", recursive=True)
for text in "{", "[]":
    file_case("the signed record %r" % text, record, text, "the signed record cannot be read: ValueError: not an envelope in the one form of a record")
PY
rc=$?; cat "$T/o"; { [ $rc = 0 ] && [ "$(grep -c '^ok ' "$T/o")" = 11 ] && ! grep -q "^FAIL" "$T/o"; } && ok "answers of another form" || no "answers of another form: rc=$rc"

# --- killed while a command of it still works, and a place that others may rename
T3=$T/tool3; cp -a "$TOOL" "$T3"; sed -i 's/^if __name__ == "__main__":/&\n    __import__("time").sleep(6)/' "$T3/lib/first-task/stand-in/member.py"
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

# --- a second call while --clean removes the last of it: this copy stops at each step until the test says go
T6=$T/tool6; cp -a "$TOOL" "$T6"; X=$T/x6/qargi-try
python3 -I - "$T6/lib/first_task.py" "$T/step" <<'PY' || no "the copy that stops at each step was not made"
import re, sys
path, step = sys.argv[1:]
text = open(path, encoding="utf-8").read()
for n, line in ((1, r"os\.unlink\(LOCK, dir_fd=top\)"), (2, r"os\.rmdir\(place\.top\)")):
    stop = '\\1open("%s%d.at", "w").close()\n\\1while not os.path.exists("%s%d.go"):\n\\1    __import__("time").sleep(0.05)\n\\g<0>' % (step, n, step, n)
    text, found = re.subn(r"(?m)^( +)%s$" % line, stop, text)
    assert found == 1, line
open(path, "w", encoding="utf-8").write(text)
PY
until_() { for _ in $(seq 600); do "$@" && return 0; sleep 0.1; done; no "waited in vain: $*"; return 1; }
slow_clean() { rm -f "$T"/step?.*; mkdir -p "$X"; chmod 700 "$X"; XDG_CACHE_HOME=$T/x6 "$T6/bin/qargi" try --clean >"$T/slow" 2>&1 & pid=$!; until_ [ -e "$T/step1.at" ]; }
waits() { grep -q -- "-> FLOCK .*:$1 " /proc/locks; }
# the second one is a first task whose member hands back a broken report, which ends it early and with the stop for that
T5=$T/tool5; cp -a "$TOOL" "$T5"; mv "$T5/bin/qargi" "$T5/bin/real"
cat > "$T5/bin/qargi" <<EOF
#!/usr/bin/env bash
"$T5/bin/real" "\$@"; rc=\$?
[ "\$1 \$2" != "local run" ] || echo '{"status": "DONE"}' > "\$3/out/manifest.json"
exit \$rc
EOF
chmod 755 "$T5/bin/qargi"
slow_clean; n=$(stat -c %i "$X/lock")
XDG_CACHE_HOME=$T/x6 "$T5/bin/real" try >"$T/o" 2>&1 & second=$!
until_ waits "$n"; touch "$T/step1.go" "$T/step2.go"; wait "$pid"; rc=$?; wait "$second"; rc2=$?
{ [ $rc = 0 ] && [ -d "$X/1/home" ] && grep -q "^attempt 1" "$T/o"; } && ok "a first task that waited for --clean makes the directory again" || no "try behind --clean: rc=$rc $(cat "$T/slow") rc=$rc2 $(cat "$T/o")"
{ [ $rc2 = 1 ] && grep -q "^qargi try: not as expected (the report cannot be read: KeyError" "$T/o" && grep -q "^  qargi local run" "$T/o" && grep -q "^logs: .*/log$" "$T/o" && ! grep -q Traceback "$T/o"; } \
  && ok "and its broken report ends it with the command, the logs and exit 1" || no "broken report: rc=$rc2 $(cat "$T/o")"
XDG_CACHE_HOME=$T/x6 "$DA" try --clean >/dev/null 2>&1; rc=$?; [ $rc = 0 ] && [ ! -e "$X" ] && ok "and the next --clean knows it and removes it" || no "clean of the second: rc=$rc $(ls -A "$X")"
slow_clean; touch "$T/step1.go"; until_ [ -e "$T/step2.at" ]
out=$(XDG_CACHE_HOME=$T/x6 "$DA" try --clean 2>&1); rc2=$?; touch "$T/step2.go"; wait "$pid"; rc=$?
{ [ $rc = 0 ] && [ $rc2 = 0 ] && [ ! -e "$X" ]; } && ok "two calls of --clean at one time both end well" || no "two cleans: rc=$rc $(cat "$T/slow") rc=$rc2 $out"
slow_clean; touch "$T/step1.go"; until_ [ -e "$T/step2.at" ]; echo mine > "$X/notes"; touch "$T/step2.go"; wait "$pid"; rc=$?
{ [ $rc = 0 ] && [ "$(cat "$X/notes")" = mine ]; } && ok "what appears in the directory at the last moment stays, and --clean ends well" || no "clean, late file: rc=$rc $(cat "$T/slow")"
rm -r "$X"

# --- a whole --clean between the mkdir and the open of a first task
python3 -I - "$T5/lib/first_task.py" "$T/step3" <<'PY' || no "the copy that stops before the open was not made"
import re, sys
path, step = sys.argv[1:]
text = open(path, encoding="utf-8").read()
stop = '\\1if make:\n\\1    open("%s.at", "w").close()\n\\1    while not os.path.exists("%s.go"):\n\\1        __import__("time").sleep(0.05)\n\\g<0>' % (step, step)
text, found = re.subn(r"(?m)^( +)fd = os\.open\(self\.top, .*$", stop, text)
assert found == 1
open(path, "w", encoding="utf-8").write(text)
PY
mkdir "$T/here"; rm -f "$T"/step?.*
(cd "$T/here" && XDG_CACHE_HOME=$T/x6 exec "$T5/bin/real" try) >"$T/o" 2>&1 & second=$!
until_ [ -e "$T/step3.at" ]
XDG_CACHE_HOME=$T/x6 "$DA" try --clean >"$T/slow" 2>&1; rc=$?; gone=1; [ -e "$X" ] || gone=0; touch "$T/step3.go"; wait "$second"
{ [ $rc = 0 ] && [ $gone = 0 ] && [ -d "$X/1/home" ] && grep -q "^attempt 1" "$T/o"; } && ok "a first task whose new directory a --clean removes before it is opened makes it again" \
  || no "try, removed before the open: rc=$rc gone=$gone $(cat "$T/slow" "$T/o")"
[ -z "$(ls -A "$T/here")" ] && ok "and makes nothing in the current directory" || no "in the current directory: $(ls -A "$T/here")"
XDG_CACHE_HOME=$T/x6 "$DA" try --clean >/dev/null 2>&1

# --- NFS renames a removed file that is open and keeps its link count: a lock under another name is none
mkdir -p "$X"; chmod 700 "$X"; exec 9<>"$X/lock"; flock 9; n=$(stat -c %i "$X/lock")
XDG_CACHE_HOME=$T/x6 "$DA" try --clean >"$T/o" 2>&1 9>&- & second=$!
until_ waits "$n"; mv "$X/lock" "$X/.nfs1"; exec 8<>"$X/lock"; flock 8; n=$(stat -c %i "$X/lock"); exec 9>&-
until_ waits "$n" && ok "a call that waited for a lock with another name now waits for the one that has the name"
exec 8>&-; wait "$second"; rc=$?; [ $rc = 0 ] && ok "and ends well" || no "clean, renamed lock: rc=$rc $(cat "$T/o")"

"$DA" help | awk '/^$/ { getline; t = $0; getline; print t ": " $2; exit }' | grep -qx "Try it: try" && ok "the first help screen starts with it" || no "help: $("$DA" help | head -20)"

[ $fail = 0 ] && echo "test_try: all passed"
exit $fail

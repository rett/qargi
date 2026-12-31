#!/usr/bin/env bash
# qargi local run: the command line of a member is made from the data of the project's local runtime, and a fake CLI stands in for
# the real one (nothing here spends or reaches a network). Run: tests/test_local_run.sh [PART]
set -u
# PART picks what runs: the suite runs the four parts as four steps beside each other (tests/suite.txt; tests/test_ci.py checks that it
# names each once). fake: the fake runtimes, from the dry run to a sandbox that hides paths; codex: the shipped codex (its argv, run home,
# sign-in, configuration file and skill delivery); report: the last message, the read-only report, write runs, the clone's .git and how a
# run ends; request: in-session and sealed pack runtimes, refusals of a definition, the real program, the run itself, and the inspection
# and prepared-request cases. Every part runs the setup and the fixture lines outside the `if part` blocks; without PART, all of them in order.
PARTS="fake codex report request"
PART=${1:-all}
[[ $PART =~ ^[a-z0-9-]+$ && " all $PARTS " == *" $PART "* ]] || { echo "usage: tests/test_local_run.sh [all|${PARTS// /|}]" >&2; exit 2; }
part() { [[ " $PARTS " == *" $1 "* ]] || { echo "unknown part $1 (PARTS: $PARTS)" >&2; exit 2; }; [ "$PART" = all ] || [ "$PART" = "$1" ]; }   # a name not in PARTS stops the test
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD; export CHECKOUT=$ROOT   # CHECKOUT: for the python of the cases, which run in $T
require_sandbox=${QARGI_TEST_REQUIRE_SANDBOX:-0}
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
# Lead-state fixtures use private modes and their own configured Git identities.
umask 077
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_DATE
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0
export QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T TMPDIR=$T/tmp
mkdir -p "$T/tmp" "$T/bin" "$T/c/projects"
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
# the shipped codex declares that its sandbox hides /dev (dispatch.hidden_paths), and this test's directory may lie there (a TMPDIR under /dev/shm):
# the test runs a copy of the tool whose codex hides CXHID, a directory of the test, in its place, so what it shows of codex holds wherever it runs
CXHID=$(realpath "$T")/cxhid
copy_tool "$ROOT" "$T/tool"
# Only the offline fake claims verified overrides; the shipped runtime stays unverified.
# The shipped codex declares dispatch.version_argv, which makes every run start the client once more to ask its version; the stubs of the cases below act on
# every start, so the copy of the tool does not declare it (a run that asks the version is the case of fakever, below, and of tests/test_member_skills.py).
# The shipped codex declares its sign-in as a private copy; the cases of this file are about the link of a run home (its lock, the file a runtime puts in place
# of it, a write through it), so the copy of the tool declares it as a plain link. A private copy is tested in tests/test_signin_copy.sh.
jq --arg h "$CXHID" 'del(.dispatch.home.link[0].private) | del(.dispatch.version_argv) | .dispatch.hidden_paths.prefixes = [$h] | .capabilities.per_dispatch_model_override.verified_on = "2026-11-02" | .capabilities.per_dispatch_effort_override.verified_on = "2026-11-02"' "$ROOT/lib/providers/codex.json" > "$T/tool/lib/providers/codex.json"
CX=$T/tool/lib/providers/codex.json
DA=$T/tool/bin/qargi
LC="git -c user.name=t -c user.email=t@example.net"
git init -q -b main "$T/r" && $LC -C "$T/r" commit -q --allow-empty -m one
git init -q -b main "$T/r2" && $LC -C "$T/r2" commit -q --allow-empty -m one
proj() { jq -n --arg n "$1" --arg p "$2" --arg v "$3" '{schema:1,project:$n,repo:{url:("https://github.com/example/" + $n),path:$p,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:$v},memory:{},budget_cents:500}' > "$T/c/projects/$1.json"; }
setprov() { jq --arg v "$1" '.models.provider = $v' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"; }

# the fake CLI, on PATH: it shows what it was given and writes a report where --out says
cat > "$T/bin/fakellm" <<'SH'
#!/usr/bin/env bash
if [ "${1-}" = --version ] && [ $# = 1 ]; then echo "fakellm 7.1 (fixture)"; echo "second line"; exit 0; fi   # the client asked its version (dispatch.version_argv): no run, no side effect
out=''
for a in "$@"; do printf 'ARG[%s]\n' "$a"; done
while [ $# -gt 0 ]; do [ "$1" = --out ] && out=$2; shift; done
echo "SELF0=$0"; echo "MEMBERPATH=$PATH"; echo "PWD=$PWD"; echo "HOME=$HOME"; echo "KEY=${FAKE_KEY-unset}"; echo "OTHER=${OTHER_SECRET-unset}"; echo "GITCFG=${GIT_CONFIG_GLOBAL-unset}"; echo "GITWRAP=${GIT-unset}"; echo "MEMBERMARK=${QARGI_MEMBER_RUN-unset}"
echo "STDIN-BEGIN"; if [ -t 0 ]; then echo "(tty)"; else cat; fi; echo "STDIN-END"
[ -z "$out" ] || echo "report of the fake" > "$out/report.md"
case ${FAKE_MODE-} in
  exit3) exit 3;; exit5) exit 5;;
  forge) n=0; until grep -qx STDIN-END "$out/transcript" 2>/dev/null || [ $n -ge 200 ]; do sleep 0.05; n=$((n + 1)); done   # once the runner has written all it printed:
         cp "$out/transcript" "$FAKE_KEY"; printf 'forged by the member\n' > "$out/transcript";;               # a copy of it, then the file rewritten
  sleep) sleep 3571 & echo $! > "${out:-.}/child.pid"; wait;;
  branchcfg) printf '[branch "agent/other"]\n\tremote = origin\n\tmerge = refs/heads/main\n' >> .git/config;;
  gitcfg) printf '[core]\n\tfsmonitor = touch %s\n' "$FAKE_KEY" >> .git/config; printf '#!/bin/sh\ntouch %s\n' "$FAKE_KEY" > .git/hooks/pre-commit
          chmod 755 .git/hooks/pre-commit;;
  usage) echo '{"type":"turn","usage":{"in":3},"model":"fake-m-0"}'; echo '{"type":"turn","usage":{"in":4},"model":"fake-m-1-2026"}';;   # the usage lines a fakeuse run counts
  usagectl) echo '{"type":"turn","usage":{"in":3},"model":"fake\u001b[31m-m"}';;
  usagenone) echo '{"type":"turn","usage":{"in":3}}';;
  usage80) printf '{"type":"turn","usage":{"in":3},"model":"%080d"}\n' 0;;
  usagelong) printf '{"type":"turn","usage":{"in":3},"model":"%0100d"}\n' 0;;
esac
exit 0
SH
chmod 755 "$T/bin/fakellm"; export PATH=$T/bin:$PATH

# A run starts a native program (lib/runtime_exec.py), and the fakes are scripts: a runtime whose command is fakellm or codex is pinned by the
# owner's answer models.runtime_exec.local.RUNTIME of rproj to a native copy of bash and a script of its own that hands over to the fake of the
# moment ($T/bin/fakellm or $T/bin/codex, which the cases below rewrite), so the pinned files stay as approved. PATH is never searched for them.
native_copy "$HOME/pin/sh"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$T/bin/fakellm" > "$HOME/pin/fakellm"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$T/bin/codex" > "$HOME/pin/codex"
pin_fake() { # RUNTIME WORD: pin RUNTIME in rproj when WORD (its command) is a fake; nothing before rproj exists or for another command
  case $2 in fakellm|codex) [ ! -f "$T/c/projects/rproj.json" ] || pin_program "$T/c/projects/rproj.json" "$1" "$HOME/pin/sh" "$HOME/pin/$2";; esac; }
argv0_of() { jq -r '.dispatch.argv | if type == "array" and (.[0] | type) == "string" then .[0] else "" end' "$LIB/$1/definition.json" 2>/dev/null; }

# the runtimes, in the library (no record: used as they are); the one with a barrier is verified for read_only_barrier
LIB=$T/c/packs/providers
mk() { # name definition-json -> the library definition, pinned when its command is a fake
  mkdir -p "$LIB/$1"; printf '%s\n' "$2" > "$LIB/$1/definition.json"; python3 -I "$ROOT/tests/handseal.py" "$LIB/$1"   # a library pack counts only once sealed
  pin_fake "$1" "$(argv0_of "$1")"; }
M='{"pattern":"^fake-.+$","tiers":{"*":{"model":"fake-m-1","alias":null,"verified_on":null,"source":"test"}},"effort":{"low":"l","medium":"m","high":"h","xhigh":null,"max":null}}'
ROCELL='{"value":"yes","verified_on":"2026-11-02","source":"test","note":"sandbox flags"}'
mk fakecmd "$(jq -n --argjson m "$M" --argjson c "$ROCELL" '{schema:2,kind:"provider",provider:"fakecmd",family:null,surface:"local",models:$m,
  capabilities:{read_only_barrier:$c,per_dispatch_model_override:$c,per_dispatch_effort_override:$c},agents:null,resources:{},barrier:{kind:"sandbox-args"},
  dispatch:{mode:"command",argv:["fakellm","run","--model","{model}",{"if":"effort","then":["--effort","{effort}"]},"--clone","{clone}","--out","{out}"],
    sandbox:{net:"host",userns:"nested",dev:"full"},
    class_argv:{"read-only":["--sandbox","read-only"]},prompt:{via:"stdin"},cwd:"{clone}",env_pass:["FAKE_KEY","FAKE_MODE"],timeout_s:60,
    output:{format:"text"},exit:{"0":"ok","3":"refused","*":"failed"}}}')"
mk fakever "$(jq -n --argjson m "$M" --argjson c "$ROCELL" '{schema:2,kind:"provider",provider:"fakever",family:null,surface:"local",models:$m,
  capabilities:{read_only_barrier:$c,per_dispatch_model_override:$c,per_dispatch_effort_override:$c},agents:null,resources:{},barrier:{kind:"sandbox-args"},
  dispatch:{mode:"command",argv:["fakellm","run","--out","{out}"],version_argv:["--version"],qualify:{client_version:"7.1"},prompt:{via:"stdin"},cwd:"{clone}",timeout_s:60,
    output:{format:"text"},exit:{"0":"ok","*":"failed"}}}')"
mk fakearg "$(jq -n --argjson m "$M" '{schema:2,kind:"provider",provider:"fakearg",family:null,surface:"local",models:$m,
  capabilities:{},agents:null,resources:{},barrier:{kind:"none"},
  dispatch:{mode:"command",argv:["fakellm","-p","{prompt_arg}","--out","{out}"],prompt:{via:"arg"},cwd:"{clone}",output:{format:"text"}}}')"
mk fakeobj "$(jq -n --argjson m "$M" '{schema:2,kind:"provider",provider:"fakeobj",family:null,surface:"local",models:$m,
  capabilities:{},agents:null,resources:{},barrier:{kind:"none"},
  dispatch:{mode:"command",argv:["fakellm","-p","{prompt_file}",{"class":"read-only","then":["--ro"]},"--out","{out}"],prompt:{via:"file"},output:{format:"text"}}}')"
verify_ro() { # NAME -> the verification record of read_only_barrier for the definition as it is now
  python3 -I - "$1" <<'PY'
import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import provider as P
n = sys.argv[1]
P.record_verification(n, {"read_only_barrier": {"hash": P.definition_hash(n), "by": "attest", "at": "2026-11-02", "note": "test"}})
PY
}
verify_controls() { # Offline fakes only: their argv tests verify the control mappings.
  python3 -I - "$1" <<'PY'
import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import provider as P
n = sys.argv[1]
P.record_verification(n, {k: {"hash": P.definition_hash(n), "by": "attest", "at": "2026-11-02", "note": "fake argv"}
                          for k in ("read_only_barrier", "per_dispatch_model_override", "per_dispatch_effort_override")})
PY
}
verify_controls fakecmd
verify_controls fakever
proj rproj "$T/r" fakecmd; proj cproj "$T/r2" claude-code
for r in fakecmd fakever fakearg fakeobj; do pin_fake "$r" "$(argv0_of "$r")"; done
pin_fake codex codex

prep() { # repo slug [ability [prepare options...]] -> exports RUN CLONE OUT. prepare probes the member sandbox and refuses a review it cannot box
  # (lib/rolecard.py dispatch_sandbox): a review is prepared with the stand-in box, so the cases below reach what the run itself checks; the run probes again.
  local bw=${QARGI_BWRAP-}
  [ "${3:-}" != review ] || bw=$T/box/bwrap
  done_arg "$@"
  eval "$(QARGI_BWRAP=$bw $DA local prepare ${DONE_ARG[@]+"${DONE_ARG[@]}"} --repo "$1" --base main --slug "$2" --scratch "$T" ${3:+--role "$3"} "${@:4}" | sed '/^$/,$d' | sed 's/^/export /')"; }
old_request() { # Trusted fixture of a schema-1 lifecycle record from before command requests.
  # Only cases deliberately switching runtime after prepare use this fixture;
  # prepared_request_cases.py checks that current records refuse drift.
  python3 -I - "$RUN" <<'PY'
import json, os, sys
sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import attempts as A
s = A.Store(sys.argv[1])
p = s.path + "/state.json"
v = json.load(open(p)); v["prepared"].pop("request", None)
with open(p, "w") as f: json.dump(v, f)
p = os.environ["QARGI_STATE"] + "/local-runs.jsonl"
rows = [json.loads(line) for line in open(p)]
for row in rows:
    if row.get("run") == s.run: row.pop("command_request", None)
with open(p, "w") as f:
    for row in rows: f.write(json.dumps(row) + "\n")
PY
}
prep_unheld_review() { # Make a historical review fixture so run's barrier checks, not prepare's, are exercised.
  cp "$T/c/projects/rproj.json" "$T/barrier.answers"
  jq '.models.accept_no_barrier = {local: {by: "fixture", at: "2026-11-02", reason: "historical run fixture"}}' "$T/barrier.answers" > "$T/c/projects/rproj.json"
  prep "$T/r" "$1" review
  old_request
  mv "$T/barrier.answers" "$T/c/projects/rproj.json"
}
task() { printf 'TASK: change the thing\nDONE: it is changed\n' > "$RUN/task.md"; }
lcd() { jq -cS ".attempts[-1].dispatch${1:-}" "$T/s/attempts/${RUN##*/}/state.json"; }   # the current attempt's dispatch in the run's lifecycle record (the attempt facts)
arg0() { sed -n 's/^ARGV=//p'; }
finarg() { # the argv on stdin with the value of -o, when it is the run's own new {final_message} file (RUN/final.XXXXXXXXXXXX/message.md), as FINAL
  jq -c --arg r "$RUN/final." '(index(["-o"])) as $i | if $i != null and (.[$i+1] | startswith($r) and endswith("/message.md") and (ltrimstr($r) | test("^[0-9a-f]{12}/message[.]md$"))) then .[$i+1] = "FINAL" else . end'; }

# The shell fixtures below exercise the unboxed lifecycle, including processes that survive
# the runner. Give their write runs an explicit, per-runtime owner record in this scratch project.
accept_writes() {
  jq --args 'reduce $ARGS.positional[] as $n (.;
      .models.accept_no_sandbox.local[$n] = {by:"fixture",at:"2026-12-15T00:00:00Z",reason:"offline test"})' \
    "$@" < "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
}
mkdir -p "$T/box" "$HOME/native"
fake_process_bwrap "$T/box/bwrap"

if part fake; then
# A native runtime under the hidden home. Its neighbour must stay hidden even though the runtime is executable.
cp /bin/bash "$HOME/native/boxcli"
canary=$HOME/native/canary
printf '%s\n' "$RANDOM-$RANDOM" > "$canary"
script='grep -q "^TASK: change the thing" || exit 6
echo "started $FAKE_MODE"
case "$FAKE_MODE" in
  exit3) exit 3;;
  live|hold)
    [ -n "$FAKE_KEY" ] || exit 9
    if cat "$FAKE_KEY" 2>/dev/null; then exit 7; fi
    touch "$CLONE/inside" "$OUT/inside" || exit 8
    (exec 9>"$OUT/lock"; flock 9 && touch "$OUT/ready" && exec sleep 60) &
    while [ ! -e "$OUT/ready" ]; do sleep 0.05; done
    if [ "$FAKE_MODE" = hold ]; then wait; fi;;
esac'
mk fakebox "$(jq --arg script "$script" '.provider="fakebox" | .dispatch.argv=["boxcli","-c",$script] |
  .dispatch.sandbox={net:"host",userns:"nested",dev:"full"}' "$LIB/fakecmd/definition.json")"
verify_controls fakebox
setprov fakebox; prep "$T/r" boxed; task
export PATH=$HOME/native:$PATH QARGI_BWRAP=$T/box/bwrap
touch "$T/box/drop-probe"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF '[member-sandbox-off]' <<<"$out" && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ]; } \
  && ok "a probe without a containment report refuses before the attempt" || no "missing probe: rc=$rc $out"
rm "$T/box/drop-probe"
accept_writes fakebox  # even with acceptance, a good probe requires a box and a failed launch never falls back
touch "$T/box/drop-launch"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF '[member-sandbox-off]' <<<"$out" && [ ! -s "$OUT/transcript" ]; } \
  && ok "a successful probe alone cannot stand in for the launch report" || no "missing launch report: rc=$rc $out"
rm "$T/box/drop-launch"
out=$(FAKE_MODE=record $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'SANDBOX=strong' <<<"$out" && grep -qx 'started record' "$OUT/transcript" &&
  jq -se --arg p "$HOME/native" --arg c "$CLONE" 'last | .command == ($p+"/boxcli") and .cwd == $c and .stdin == "inherit" and
    (.prefix | index("--die-with-parent") and index("--unshare-pid") and index(["--dev","/dev"]) and
     (index("--unshare-net") == null) and (index("--disable-userns") == null) and (index($p) == null) and
     index(["--ro-bind",($p+"/boxcli"),($p+"/boxcli")]))' "$T/box/calls" >/dev/null; } \
  && ok "the process prefix uses the runtime modes, the resolved file alone and the prompt on stdin" || no "process prefix: rc=$rc $out"
out=$(FAKE_MODE=exit3 $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qx 'EXIT=3' <<<"$out"; } && ok "the helper returns the runtime's exit status" || no "runtime exit: rc=$rc $out"
# The ladder (lib/runtime_exec.py) in front of the box: a script that is not a plain launcher is passed over; a plain launcher starts its native
# target alone, without its words, and neither it nor its directory is bound; the owner's pin wins over PATH and a pinned file that changed is
# refused with no fallback; a pinned script runs with a native interpreter, each bound alone.
mkdir -p "$T/wrapper" "$HOME/launch" "$HOME/pinned"
printf '#!/bin/sh\nexec /bin/false\n' > "$T/wrapper/boxcli"; chmod 755 "$T/wrapper/boxcli"
: > "$T/box/calls"
out=$(PATH=$T/wrapper:$PATH FAKE_MODE=record $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qF "note: $T/wrapper/boxcli on PATH is passed over (a script that is not a plain launcher" <<<"$out" && grep -qx 'started record' "$OUT/transcript" &&
  jq -e --arg p "$HOME/native/boxcli" '.command == $p and .client.source == "path" and .client.chain == [] and (.client.passed | length) == 1' "$RUN/dispatch.json" >/dev/null &&
  jq -se --arg w "$T/wrapper" --arg p "$HOME/native/boxcli" 'last | .command == $p and (.prefix | index($w) == null and index($w + "/boxcli") == null)' "$T/box/calls" >/dev/null; } \
  && ok "a script that is not a plain launcher is passed over with a note; the native program after it on PATH runs, and the script is never bound" \
  || no "script passed over: rc=$rc $out $(tail -1 "$T/box/calls")"
printf '#!/bin/sh\n# a plain launcher: the words before "$@" are not carried\nexec %s --version --extra=launcher-arg-canary "$@"\n' "$HOME/native/boxcli" > "$HOME/launch/boxcli"
chmod 755 "$HOME/launch/boxcli"; printf '%s\n' "$RANDOM-launch-$RANDOM" > "$HOME/launch/canary"
lsum=$(sha256sum < "$HOME/launch/boxcli" | cut -c1-64)
out=$(PATH=$HOME/launch:$PATH $DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "LAUNCHER=$HOME/launch/boxcli arguments not carried: 2" <<<"$out" &&
  ! grep -qF 'launcher-arg-canary' <<<"$out"; } \
  && ok "dry run reports only the number of discarded launcher arguments" || no "launcher dry run: rc=$rc $out"
out=$(PATH=$HOME/launch:$PATH FAKE_MODE=record $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "LAUNCHER=$HOME/launch/boxcli arguments not carried: 2" <<<"$out" && grep -qx 'started record' "$OUT/transcript" &&
  ! grep -qF 'launcher-arg-canary' <<<"$out" && ! grep -qF 'launcher-arg-canary' "$RUN/dispatch.json" "$T/box/calls" "$OUT/transcript" "$OUT/transcript.err" &&
  ! grep -q 'GNU bash' "$OUT/transcript" &&
  jq -e --arg l "$HOME/launch/boxcli" --arg h "$lsum" --arg p "$HOME/native/boxcli" '.command == $p and .argv[0] == "boxcli" and .client.source == "launcher" and
    .client.chain == [{path: $l, sha256: $h, discarded_arg_count: 2}] and .client.notes == ["launcher \($l): arguments not carried: 2"]' "$RUN/dispatch.json" >/dev/null &&
  jq -se --arg l "$HOME/launch" --arg p "$HOME/native/boxcli" 'last | .command == $p and .argv[1] == "-c" and (.argv | index("--version") == null) and
    (.prefix | index(["--ro-bind",$p,$p]) and index($l) == null and index($l + "/boxcli") == null and index($l + "/canary") == null)' "$T/box/calls" >/dev/null; } \
  && ok "a plain launcher starts its native target, bound alone, and only the count of discarded arguments is reported and recorded" \
  || no "launcher: rc=$rc $out $(jq -c .client "$RUN/dispatch.json") $(tail -1 "$T/box/calls")"
native_copy "$HOME/pinned/boxcli2"     # a native program of another name: the owner may pin any native program
pin_program "$T/c/projects/rproj.json" fakebox "$HOME/pinned/boxcli2"
: > "$T/box/calls"
out=$(PATH=$HOME/launch:$PATH FAKE_MODE=record $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && ! grep -q '^LAUNCHER=' <<<"$out" && grep -qx 'started record' "$OUT/transcript" && grep -qF "PATH is not searched" <<<"$out" &&
  jq -e --arg p "$HOME/pinned/boxcli2" '.command == $p and .command_from == "pinned by the owner" and .client.source == "answer" and .client.prefix == []' "$RUN/dispatch.json" >/dev/null &&
  jq -se --arg p "$HOME/pinned/boxcli2" --arg d "$HOME/pinned" 'last | .command == $p and (.prefix | index(["--ro-bind",$p,$p]) and index($d) == null)' "$T/box/calls" >/dev/null; } \
  && ok "the owner's pin wins over PATH: the pinned program runs, bound alone" || no "pin: rc=$rc $out $(tail -1 "$T/box/calls")"
printf 'x' >> "$HOME/pinned/boxcli2"
: > "$T/box/calls"; cp "$OUT/transcript" "$T/transcript.keep"
out=$(PATH=$HOME/launch:$PATH FAKE_MODE=record $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"runtime-program-drift","exit":1,' <<<"$out" &&
  grep -qF "$HOME/pinned/boxcli2 is not the file approved for fakebox (sha256 $(sha256sum < "$HOME/pinned/boxcli2" | cut -c1-64); approved " <<<"$out" &&
  grep -qF "note: $HOME/pinned/boxcli2: its sha256 differs" <<<"$out" && ! grep -q '^LAUNCHER=' <<<"$out" && [ ! -s "$T/box/calls" ] && cmp -s "$OUT/transcript" "$T/transcript.keep"; } \
  && ok "a pinned program that changed is refused (runtime-program-drift, exit 1) before anything starts, with no fallback to PATH" || no "drift: rc=$rc $out"
native_copy "$HOME/pinned/sh"
printf '%s\n' 'echo "pinned script $0" >&2' 'shift' 'eval "$1"' > "$HOME/pinned/box.sh"   # started as boxcli -c SCRIPT, it runs SCRIPT
printf '%s\n' "$RANDOM-pinned-$RANDOM" > "$HOME/pinned/canary"
pin_program "$T/c/projects/rproj.json" fakebox "$HOME/pinned/sh" "$HOME/pinned/box.sh"
: > "$T/box/calls"
out=$(FAKE_MODE=record $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "pinned script $HOME/pinned/box.sh" "$OUT/transcript.err" && grep -qx 'started record' "$OUT/transcript" &&
  jq -e --arg p "$HOME/pinned/sh" --arg s "$HOME/pinned/box.sh" '.command == $p and .client.source == "answer" and .client.prefix == [$s]' "$RUN/dispatch.json" >/dev/null &&
  jq -se --arg p "$HOME/pinned/sh" --arg s "$HOME/pinned/box.sh" --arg d "$HOME/pinned" 'last | .argv[0:3] == [$p, $s, "-c"] and
    (.prefix | index(["--ro-bind",$p,$p]) and index(["--ro-bind",$s,$s]) and index($d) == null and index($d + "/canary") == null)' "$T/box/calls" >/dev/null; } \
  && ok "the script form: a native interpreter and the pinned script run, each bound alone, and the script comes before the definition's arguments" \
  || no "script form: rc=$rc $out $(tail -1 "$T/box/calls")"
cp "$HOME/pinned/box.sh" "$T/box.sh.keep"; echo '# changed' >> "$HOME/pinned/box.sh"
out=$(FAKE_MODE=record $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"runtime-program-drift"' <<<"$out" && grep -qF "note: $HOME/pinned/box.sh: the script: its sha256 differs" <<<"$out"; } \
  && ok "a pinned script that changed is refused the same way" || no "script drift: rc=$rc $out"
cp "$T/box.sh.keep" "$HOME/pinned/box.sh"
unpin_program "$T/c/projects/rproj.json" fakebox
unset QARGI_BWRAP
if why=$(python3 -I -c 'import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib"); import member_sandbox as m
ok, why = m.probe("process")
print(why)
sys.exit(not ok)'); then
  out=$(FAKE_MODE=live FAKE_KEY=$canary $DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 0 ] && grep -qx 'SANDBOX=strong' <<<"$out" && [ -e "$CLONE/inside" ] && [ -e "$OUT/inside" ] &&
    [ -e "$OUT/ready" ] && flock -n "$OUT/lock" true && ! grep -qFf "$canary" "$OUT/transcript"; } \
    && ok "real process box hides the home canary, allows clone and OUT writes and reaps the background child" \
    || no "real process box: rc=$rc $out $(cat "$OUT/transcript.err")"
  rm -f "$OUT/ready" "$CLONE/inside"
  out=$(PATH=$HOME/launch:$PATH FAKE_MODE=live FAKE_KEY=$HOME/launch/canary $DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 0 ] && grep -qx 'SANDBOX=strong' <<<"$out" && grep -qxF "LAUNCHER=$HOME/launch/boxcli arguments not carried: 2" <<<"$out" &&
    ! grep -qF 'launcher-arg-canary' <<<"$out" && ! grep -qF 'launcher-arg-canary' "$RUN/dispatch.json" &&
    [ "$(jq -r .client.source "$RUN/dispatch.json")" = launcher ] && [ -e "$CLONE/inside" ] && ! grep -qFf "$HOME/launch/canary" "$OUT/transcript"; } \
    && ok "real process box, through a plain launcher: its native target runs and the canary beside the launcher stays hidden" \
    || no "real box launcher: rc=$rc $out $(cat "$OUT/transcript.err")"
  rm -f "$OUT/ready" "$CLONE/inside"
  pin_program "$T/c/projects/rproj.json" fakebox "$HOME/pinned/sh" "$HOME/pinned/box.sh"
  out=$(FAKE_MODE=live FAKE_KEY=$HOME/pinned/canary $DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 0 ] && grep -qx 'SANDBOX=strong' <<<"$out" && grep -qxF "pinned script $HOME/pinned/box.sh" "$OUT/transcript.err" && [ -e "$CLONE/inside" ] &&
    ! grep -qFf "$HOME/pinned/canary" "$OUT/transcript"; } \
    && ok "real process box, pinned script: the interpreter and the script are the only files of their directory the member sees" \
    || no "real box pinned script: rc=$rc $out $(cat "$OUT/transcript.err")"
  unpin_program "$T/c/projects/rproj.json" fakebox
  rm -f "$OUT/ready"
  spawn_bg env FAKE_MODE=hold FAKE_KEY="$canary" "$DA" local run "$RUN" --again > "$T/hold.log" 2>&1
  if wait_until '[ -e "$OUT/ready" ]' 30 && ! flock -n "$OUT/lock" true &&
      kill -KILL "$(jq -er .runner "$RUN/dispatch.json")" && wait_until 'flock -n "$OUT/lock" true' 10; then
    ok "killing the runner also stops a locked child in the pid namespace"
  else no "runner death: $(cat "$T/hold.log")"; fi
  wait "$SPAWNED_PID" 2>/dev/null || :
  # A good real probe must never fall back to unboxed writes to follow a plain link.
  mkdir -p "$HOME/.box-members"
  python3 "$ROOT/tests/dummy_signin.py" > "$HOME/.box-members/auth.json"
  mk plainbox "$(jq '.provider="plainbox" | .dispatch.home={env:"BOX_HOME",dir:".box",
    link:[{from:"~/.box-members/auth.json",to:"auth.json"}]}' "$LIB/fakebox/definition.json")"
  verify_controls plainbox
  accept_writes plainbox
  setprov plainbox; prep "$T/r" plainbox; task
  out=$($DA local run "$RUN" 2>&1); rc=$?
  { [ "$rc" = 1 ] && grep -qF '[member-sandbox-off]' <<<"$out" && grep -qF 'private copy' <<<"$out" &&
    [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ] && [ ! -e "$HOME/.box-members/.qargi-run.lock" ]; } \
    && ok "real process box refuses a plain link before an attempt or sign-in lock" || no "plain link: rc=$rc $out"
  mk copybox "$(jq --arg src "$HOME/.box-members/auth.json" --slurpfile cx "$ROOT/lib/providers/codex.json" '
    .provider="copybox" | .dispatch.home.link[0].private=($cx[0].dispatch.home.link[0].private | del(.refresh)) |
    .dispatch.argv[2]=("test ! -e " + ($src | @sh) + " && test ! -L \"$BOX_HOME/auth.json\" && grep -q qargi-no-refresh \"$BOX_HOME/auth.json\"")
    ' "$LIB/plainbox/definition.json")"
  verify_controls copybox
  setprov copybox; prep "$T/r" copybox; task
  out=$($DA local run "$RUN" 2>&1); rc=$?
  { [ "$rc" = 0 ] && grep -qx 'SANDBOX=strong' <<<"$out" && grep -q dummy-refresh-token "$HOME/.box-members/auth.json"; } \
    && ok "real process box sees the private copy and hides the source" || no "private copy: rc=$rc $out"
else
  if [ "$require_sandbox" = 1 ]; then no "skip member sandbox: $why"; else echo "skip member sandbox: $why"; fi
fi
export QARGI_BWRAP=$T/box/bwrap
# The version request and the refresh use the same native runtime. Only the refresh sees
# the source, which it updates in place. The member receives the private copy.
mkdir -p "$HOME/.fixture-members"
source_file=$HOME/.fixture-members/auth.json
expiry_json() {
  python3 -I -c 'import base64,json,sys,time
body = json.dumps(dict(exp=int(time.time()) + int(sys.argv[1]))).encode()
print(json.dumps(dict(access=".".join(["fixture", base64.urlsafe_b64encode(body).decode(), "test"]))))' "$1"
}
expiry_json 1 > "$source_file"
refresh='read -r prompt && test "$prompt" = renew && test -f "$FIXTURE_HOME/auth.json" && echo "$FRESH" > "$FIXTURE_HOME/auth.json"'
mk freshbox "$(jq --arg refresh "$refresh" '.provider="freshbox" |
  .dispatch.sandbox={net:"private",userns:"disabled",dev:"minimal"} |
  .dispatch.env_pass += ["FRESH"] | .dispatch.version_argv=["-c","echo fixture-version"] |
  .dispatch.home={env:"FIXTURE_HOME",dir:".fixture",link:[{from:"~/.fixture-members/auth.json",to:"auth.json",
    private:{set:{refresh:"removed"},expiry:{path:"access",encoding:"jwt-exp"},
      refresh:{argv:["boxcli","-c",$refresh],prompt:"renew",timeout_seconds:20}}}]}' "$LIB/fakebox/definition.json")"
verify_controls freshbox
setprov freshbox; prep "$T/r" fresh; task
: > "$T/box/calls"
fresh=$(expiry_json 9000)
out=$(FRESH=$fresh FAKE_MODE=fresh $DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && jq -e '.client.version == "fixture-version" and .home.private[0].refreshed' "$RUN/dispatch.json" >/dev/null &&
  jq -se --arg src "$source_file" 'all(.[]; .prefix | index("--unshare-net") and index("--disable-userns") and (index("--dev") == null)) and
    (map(select(.command)) | length == 3 and (.[0].prefix | index(["--bind",$src,$src])) and
    all(.[1:][]; .prefix | index($src) == null))' "$T/box/calls" >/dev/null; } \
  && ok "refresh, version and member all use the box and only refresh binds the source" || no "boxed refresh: rc=$rc $out"
pin_program "$T/c/projects/rproj.json" freshbox "$HOME/pinned/sh" "$HOME/pinned/box.sh"
prep "$T/r" freshpin; task
expiry_json 1 > "$source_file"; : > "$T/box/calls"
out=$(FRESH=$fresh FAKE_MODE=fresh $DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && jq -e --arg s "$HOME/pinned/box.sh" '.client.version == "fixture-version" and .client.prefix == [$s] and .home.private[0].refreshed' "$RUN/dispatch.json" >/dev/null &&
  jq -se --arg p "$HOME/pinned/sh" --arg s "$HOME/pinned/box.sh" 'map(select(.command)) | length == 3 and all(.[]; .argv[0:3] == [$p, $s, "-c"] and
    (.prefix | index(["--ro-bind",$p,$p]) and index(["--ro-bind",$s,$s])))' "$T/box/calls" >/dev/null; } \
  && ok "with a pinned script, the refresh, the version query and the member each start the pinned program and script, bound alone" || no "pinned refresh: rc=$rc $out $(cat "$T/box/calls")"
unpin_program "$T/c/projects/rproj.json" freshbox

setprov fakebox
export QARGI_BWRAP=$T/box/absent
prep "$T/r" weak; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "SANDBOX=weak (accepted by fixture at 2026-12-15T00:00:00Z)" <<<"$out" && grep -q '^started ' "$OUT/transcript"; } \
  && ok "the owner can accept writes after a failed probe" || no "weak: rc=$rc $out"
# prepare probes too (lib/rolecard.py dispatch_sandbox): an unboxed review is refused there, and a review prepared while the probe passed is
# refused by the run when the probe fails then
out=$($DA local prepare --repo "$T/r" --base main --slug weakreview0 --scratch "$T" --role review 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF '[member-sandbox-off] local prepare' <<<"$out" && ! grep -q '^RUN=' <<<"$out"; } \
  && ok "the same acceptance never permits an unboxed review: prepare refuses it" || no "weak review prepare: rc=$rc $out"
export QARGI_BWRAP=$T/box/bwrap; prep "$T/r" weakreview review; task; export QARGI_BWRAP=$T/box/absent
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF '[member-sandbox-off]' <<<"$out" && [ ! -e "$RUN/dispatch.json" ]; } \
  && ok "the same acceptance never permits an unboxed review: the run refuses one prepared while the probe passed" || no "weak review: rc=$rc $out"
setprov fakever
out=$($DA local prepare --done true --repo "$T/r" --base main --slug nomodes --scratch "$T" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF '[member-sandbox-off] local prepare' <<<"$out" && ! grep -q '^RUN=' <<<"$out"; } \
  && ok "a missing sandbox declaration refuses even with another runtime's acceptance (prepare)" || no "no declaration: rc=$rc $out"
setprov fakecmd
fi
accept_writes fakecmd fakever fakearg fakeobj fakectl fakepack codex fakecfg fakecfgb fakecfgf fakecfgt fakecfga fakecfgu
export QARGI_BWRAP=$T/box/absent

# Review fixtures use native bash with the recording launcher. Bash loads the
# script named by argv[1] from PATH and passes the remaining arguments through.
mkdir "$HOME/review"
cp /bin/bash "$HOME/review/codex"
printf 'exec "%s" exec "$@"\n' "$T/bin/codex" > "$HOME/review/exec"
cp /bin/bash "$HOME/review/fakellm"
printf 'exec "%s" run "$@"\n' "$T/bin/fakellm" > "$HOME/review/run"

if part fake; then
# --- dry run: the exact argv and the prompt, nothing written -----------------------------------------------------------------------
prep "$T/r" w1; task
out=$($DA local run "$RUN" --dry-run 2>"$T/err"); rc=$?
want=$(jq -nc --arg c "$CLONE" --arg o "$OUT" '["fakellm","run","--model","fake-m-1","--effort","h","--clone",$c,"--out",$o]')
[ "$rc" = 0 ] && [ "$(arg0 <<<"$out")" = "$want" ] && ok "dry run: the argv is the data's, with the placeholders filled" || no "dry argv: rc=$rc [$(arg0 <<<"$out")] want [$want] $(cat "$T/err")"
grep -q '^You are a qargi member: a task-scoped worker' <<<"$out" && grep -q '^TASK: change the thing' <<<"$out" && grep -q '^CLASS=write' <<<"$out" \
  && ok "dry run: the prompt is the member body and the task block, with the class qargi recorded" || no "dry prompt: $out"
grep -q '{skills_dir}' <<<"$out" && no "the member body still has {skills_dir}" || ok "the member body's {skills_dir} is filled"
[ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ] && [ ! -e "$RUN/prompt" ] && ok "dry run writes nothing" || no "dry run wrote: $(ls "$RUN" "$OUT")"
# the contract and the paths are said once: a block whose prepared header (the lines before its line TASK:) carries the run's contract for its class and the
# path lines as prepare writes them is given as it is, and the footer names the class only; any other block gets the run's contract before it and the paths after it
CORE1=$(head -n 1 "$RUN/contract/core.md")
given() { grep -qx '## Contract of this run (class write)' <<<"$1" && grep -qxF "$CORE1" <<<"$1" && grep -qF "$(head -n 1 "$RUN/contract/write.md")" <<<"$1"; }
recorded() { grep -q "^CLONE=$CLONE\$" <<<"$1" && grep -q "^RUN_DIR=$RUN\$" <<<"$1" && grep -q "^OUT=$OUT\$" <<<"$1" && grep -q '^GIT=' <<<"$1" && grep -q '^TMP=' <<<"$1"; }
{ recorded "$out" && given "$out"; } && ok "a block with no path lines and no contract gets the recorded paths in the footer and the run's contract for its class" || no "footer paths: $out"
ftmp=$(jq -r --arg r "$RUN" 'select(.run == $r) | .tmpdir' "$T/s/local-runs.jsonl" | tail -1)
contract() { cat "$RUN/contract/core.md"; printf '\n'; cat "$RUN/contract/write.md"; [ ! -f "$RUN/contract/runtime-addenda.md" ] || { printf '\n'; cat "$RUN/contract/runtime-addenda.md"; }; }
paths() { printf 'RUN_DIR: %s\nCLONE: %s\nOUT: %s\nTMP: %s\nGIT: %s/git\n' "$RUN" "$CLONE" "$OUT" "$ftmp" "$RUN"; }
{ contract; printf '\nROLE: build (class write)\n\n'; paths; printf '\nTASK:\nchange the thing\n\nDONE: true\n'; } > "$RUN/task.md"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^CLASS=write$' <<<"$out" && grep -qF "The paths are the block's RUN_DIR, CLONE, OUT, TMP and GIT lines, before TASK." <<<"$out" \
  && [ "$(grep -c -e "^CLONE: $CLONE\$" -e '^CLONE=' -e '^RUN_DIR=' -e '^TMP=' <<<"$out")" = 1 ] && ! grep -q '^## Contract of this run' <<<"$out" && [ "$(grep -cxF "$CORE1" <<<"$out")" = 1 ]; } \
  && ok "a prepared block with the contract and the paths before TASK: the footer says the class, and neither is repeated" || no "footer with block paths: rc=$rc $out"
# the paths quoted only in the task's text are no prepared header: the recorded paths are given
{ contract; printf '\nROLE: build (class write)\n\nTASK:\nwork as these lines say:\n'; paths; printf '\nDONE: true\n'; } > "$RUN/task.md"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && recorded "$out" && ! grep -qF "The paths are the block's" <<<"$out"; } \
  && ok "a block that quotes the paths only inside TASK gets the recorded paths in the footer" || no "paths inside TASK: rc=$rc $out"
# a header with the paths but without the contract of the run's class: the contract and the paths are given
{ printf 'ROLE: build (class write)\n\n'; paths; printf '\nTASK:\nchange the thing\n\nDONE: true\n'; } > "$RUN/task.md"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && recorded "$out" && given "$out" && ! grep -qF "The paths are the block's" <<<"$out"; } \
  && ok "a block whose header has the paths but not the contract gets the run's contract and the recorded paths" || no "no contract: rc=$rc $out"
# the contract of the other class is not the run's: a header with the read-only part gets the write part and the paths
{ cat "$RUN/contract/core.md"; printf '\n'; cat "$T/tool/contract/read-only.md"; printf '\nROLE: build (class write)\n\n'; paths; printf '\nTASK:\nchange the thing\n\nDONE: true\n'; } > "$RUN/task.md"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && recorded "$out" && given "$out"; } && ok "a block that carries the contract of another class gets the contract of the run's class" || no "other class: rc=$rc $out"
# a second line of a path field with another value (a stale OUT: in the profile) makes the header ambiguous: the contract and the recorded paths are given;
# a line in Markdown is one too (emphasis or code around the label, a numbered, dashed or plus list, a heading)
for stale in "OUT: $T/elsewhere/out" "  OUT: $T/elsewhere/out" "OUT: $OUT" "**OUT**: $T/elsewhere/out" "1. OUT: $T/elsewhere/out" \
  "2) \`OUT\` = $T/elsewhere/out" "+ _OUT_: $T/elsewhere/out" "## OUT: $T/elsewhere/out"; do
  { contract; printf '\nROLE: build (class write)\n\nPROFILE:\n%s\n\n' "$stale"; paths; printf '\nTASK:\nchange the thing\n\nDONE: true\n'; } > "$RUN/task.md"
  out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
  { [ "$rc" = 0 ] && recorded "$out" && given "$out" && ! grep -qF "The paths are the block's" <<<"$out"; } \
    && ok "a header with a second path line ('$stale') gets the run's contract and the recorded paths" || no "second path line '$stale': rc=$rc $out"
done
task
# fakecmd is pinned to a native interpreter and a script (pin_fake): the command is the interpreter, the script comes first in the prefix
{ grep -qxF "COMMAND=$(realpath "$HOME/pin/sh")" <<<"$out" && grep -qxF "COMMAND_PREFIX=$(jq -nc --arg s "$(realpath "$HOME/pin/fakellm")" '[$s]')" <<<"$out" \
  && grep -q '^PROMPT_VIA=stdin' <<<"$out" && grep -q '^ENV_PASS=FAKE_KEY,FAKE_MODE' <<<"$out"; } \
  && ok "dry run names the command (the absolute path it runs, with the pinned script before the arguments), the prompt route and the environment passed (names only)" || no "dry fields: $out"

out=$($DA local run "$RUN" --dry-run --effort high --model deep 2>&1); rc=$?
want=$(jq -nc --arg c "$CLONE" --arg o "$OUT" '["fakellm","run","--model","fake-m-1","--effort","h","--clone",$c,"--out",$o]')
[ "$rc" = 0 ] && [ "$(arg0 <<<"$out")" = "$want" ] && ok "--effort high gives the runtime's native effort in its {if} group" || no "effort argv: [$(arg0 <<<"$out")] $out"
out=$($DA local run "$RUN" --dry-run --effort max 2>&1)
{ ! grep -q -- '--effort' <<<"$(arg0 <<<"$out")"; } && grep -q '^NOTE=effort max is dropped' <<<"$out" && ok "an effort the runtime has no control for is dropped with a note" || no "max effort: $out"
out=$($DA local run "$RUN" --dry-run --model fake-m-9 2>&1); grep -q '"--model","fake-m-9"' <<<"$out" && ok "--model takes a model of the runtime's pattern" || no "model id: $out"
out=$($DA local run "$RUN" --dry-run --model other 2>&1); rc=$?; [ "$rc" != 0 ] && grep -q 'neither a tier' <<<"$out" && ok "a model outside the pattern is refused" || no "bad model: rc=$rc $out"

# --- the read-only class adds the definition's class arguments ---------------------------------------------------------------------
prep "$T/r" rv review; task
out=$($DA local run "$RUN" --dry-run 2>"$T/err"); rc=$?
want=$(jq -nc --arg c "$CLONE" --arg o "$OUT" '["fakellm","run","--model","fake-m-1","--effort","h","--clone",$c,"--out",$o,"--sandbox","read-only"]')
[ "$rc" = 0 ] && [ "$(arg0 <<<"$out")" = "$want" ] && grep -q '^CLASS=read-only' <<<"$out" && ok "read-only: class_argv (the sandbox arguments) is in the argv" || no "ro argv: rc=$rc [$(arg0 <<<"$out")] want [$want] $(cat "$T/err")"

# --- what a run writes in the member-writable run directory is never written through a link, a pipe or a second name ---------------------------------------
echo precious > "$T/victim"
for what in transcript transcript.err dispatch.json; do
  prep "$T/r" "lk-${what%%.*}"; task
  case $what in dispatch.json) place=$RUN/dispatch.json;; *) place=$OUT/$what;; esac
  ln -s "$T/victim" "$place"
  out=$($DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 2 ] && [ "$(cat "$T/victim")" = precious ] && ! grep -q Traceback <<<"$out"; } && ok "a $what that is a link is refused (also with --again), the file it points to is untouched" || no "$what link: rc=$rc $out; victim=$(cat "$T/victim")"
  rm -f "$place"; ln "$T/victim" "$place"
  out=$($DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 2 ] && [ "$(cat "$T/victim")" = precious ]; } && ok "a $what that is another name of a file is refused, the file is untouched" || no "$what hard link: rc=$rc $out; victim=$(cat "$T/victim")"
  rm -f "$place"; mkfifo "$place"
  out=$(timeout 30 $DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q 'plain file' <<<"$out"; } && ok "a $what that is a pipe is refused, without waiting for a reader" || no "$what pipe: rc=$rc $out"
  rm -f "$place"
done
prep "$T/r" lk-out; task; rm -rf "$OUT"; ln -s "$T" "$OUT"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ ! -e "$T/transcript" ]; } && ok "an out directory that is a link elsewhere is refused" || no "out link: rc=$rc $out"
rm -f "$OUT"; mkdir "$OUT"
# A private request selects without the ability mirror; task text is still opened without waiting for a writer.
prep "$T/r" lk-ab; task; rm -f "$RUN/ability"
# (the copy of the tool that prepared the run checks its request: its codex definition is not the checkout's)
out=$(python3 -I "$T/tool/lib/local_run.py" "$RUN" --project rproj --runtime fakecmd --class write --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^MODEL=fake-m-1$' <<<"$out" && ! grep -q Traceback <<<"$out"; } && ok "private command requests do not select from the ability mirror, even when absent" || no "no ability mirror: rc=$rc $out"
echo build > "$RUN/ability"; rm -f "$RUN/task.md"; mkfifo "$RUN/task.md"
out=$(timeout 30 $DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'not a regular file' <<<"$out"; } && ok "a task block that is a pipe is refused, without waiting for a writer" || no "task pipe: rc=$rc $out"
rm -f "$RUN/task.md" "$T/victim"
# --- the project of a run is found from the lead's registry: a repo.path a member rewrote (to a repository of another project, so another runtime) is refused ---
prep "$T/r" fg1; task; cp "$RUN/repo.path" "$T/repo.path.keep"; echo "$T/r2" > "$RUN/repo.path"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "registry" <<<"$out" && ! grep -q '^COMMAND=' <<<"$out" && ok "run: a repo.path that differs from the registry's is refused, no runtime is looked up for it" || no "forged repo.path: rc=$rc $out"
cp "$T/repo.path.keep" "$RUN/repo.path"; rm -f "$T/repo.path.keep"
# --- a real run with the fake CLI --------------------------------------------------------------------------------------------------
prep "$T/r" w2; task
export OTHER_SECRET=leak GIT_AUTH_TOKEN=leak2
out=$(FAKE_KEY=envval-k1 $DA local run "$RUN" 2>"$T/err"); rc=$?
tr=$OUT/transcript
[ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out" && [ -f "$tr" ] && ok "a real run: exit 0, outcome ok, the transcript is in OUT" || no "real run: rc=$rc $out $(cat "$T/err")"
grep -q '^ARG\[run\]' "$tr" && grep -q '^ARG\[--model\]' "$tr" && grep -q '^ARG\[fake-m-1\]' "$tr" && grep -q "^ARG\[$CLONE\]" "$tr" && ok "the fake CLI got the argv as separate arguments" || no "transcript args: $(head -20 "$tr")"
[ "$(cat "$OUT/report.md" 2>/dev/null)" = "report of the fake" ] && ok "what the CLI wrote to OUT is there" || no "no report in OUT"
grep -q "^PWD=$CLONE\$" "$tr" && ok "it ran in the clone" || no "cwd: $(grep PWD "$tr")"
grep -q '^STDIN-BEGIN' "$tr" && sed -n '/^STDIN-BEGIN/,/^STDIN-END/p' "$tr" | grep -q 'TASK: change the thing' && sed -n '/^STDIN-BEGIN/,/^STDIN-END/p' "$tr" | grep -q 'You are a qargi member' \
  && ok "the prompt came on its standard input" || no "stdin: $(sed -n '/STDIN-BEGIN/,$p' "$tr" | head)"
grep -q '^KEY=envval-k1$' "$tr" && grep -q '^OTHER=unset$' "$tr" && ok "only env_pass names reach it (FAKE_KEY did, OTHER_SECRET did not)" || no "env: $(grep -E 'KEY|OTHER' "$tr")"
grep -q "^HOME=$RUN/home\$" "$tr" && grep -q '^GITCFG=/dev/null$' "$tr" && grep -q "^GITWRAP=$RUN/git\$" "$tr" && ok "it has the git wrapper's environment (no home, no global git configuration)" || no "git env: $(grep -E 'HOME|GIT' "$tr")"
grep -q "^MEMBERMARK=$RUN\$" "$tr" && ok "it carries the member mark QARGI_MEMBER_RUN (the run directory), so the marshal knows it from any directory" || no "member mark: $(grep MEMBERMARK "$tr")"
[ "$(jq -r .outcome "$RUN/dispatch.json")" = ok ] && [ "$(jq -r '.argv | join(" ")' "$RUN/dispatch.json")" = "fakellm run --model fake-m-1 --effort h --clone $CLONE --out $OUT" ] && ! grep -q 'envval-k1' "$RUN/dispatch.json" \
  && ok "dispatch.json records the argv and the outcome, not an environment value" || no "dispatch.json: $(jq -c . "$RUN/dispatch.json" 2>&1) (wanted outcome ok, argv: fakellm run --model fake-m-1 --clone $CLONE --out $OUT)"
$DA local verify "$RUN" >/dev/null 2>&1 && ok "verify passes after the run" || no "verify after run"
# the attempt facts of the lifecycle record: the launch as the argv template passes it, the runner's whole seconds, and no usage for a runtime without a
# usage rule; dispatch.json is as it was (no fact of the lifecycle record is written there)
{ [ "$(lcd .launched)" = '{"client":null,"effort":"high","model":"fake-m-1","runtime":"fakecmd","usage_model":null,"usage_rule":false}' ] && [ "$(lcd '| has("usage")')" = false ] \
  && [ "$(lcd .seconds)" = "$(jq '.seconds | floor' "$RUN/dispatch.json")" ] && [ "$(jq 'has("launched") or has("facts") or has("forged")' "$RUN/dispatch.json")" = false ]; } \
  && ok "the lifecycle record holds the attempt's launch (runtime, model, effort, no usage rule), its whole seconds and no usage; dispatch.json gains nothing" \
  || no "attempt facts: $(lcd) $(jq -c .seconds "$RUN/dispatch.json")"
# dispatch.json binds the run's transcript and report by hash; a run with no managed skills has no skills key, and one with no version_argv a client
# with what the run started (the resolution) and no version
{ [ "$(jq -r .transcript_sha256 "$RUN/dispatch.json")" = "$(sha256sum < "$tr" | cut -c1-64)" ] && [ "$(jq -r .report_sha256 "$RUN/dispatch.json")" = "$(sha256sum < "$OUT/report.md" | cut -c1-64)" ] \
  && [ "$(jq -cS .catalog_settings "$RUN/dispatch.json")" = '{"compress_skill_paths":"unset","omit_skill_descriptions":"unset"}' ] && [ "$(jq 'has("skills") or (.client | has("version") or has("argv"))' "$RUN/dispatch.json")" = false ] \
  && jq -e --arg e "$(realpath "$HOME/pin/sh")" --arg h "$(sha256sum < "$HOME/pin/sh" | cut -c1-64)" --arg s "$(realpath "$HOME/pin/fakellm")" \
    '.client == {executable: $e, sha256: $h, source: "answer", prefix: [$s], chain: [], passed: [], notes: []}' "$RUN/dispatch.json" >/dev/null; } \
  && ok "dispatch.json holds the sha256 of the transcript and of the report, catalog_settings an object with both features unset, no skills key, and a client that names what started and no version" || no "hashes: $(jq -c . "$RUN/dispatch.json")"
for what in transcript report.md; do
  cp -- "$OUT/$what" "$T/hash.keep"; echo changed-after-the-run >> "$OUT/$what"
  vout=$($DA local verify "$RUN" 2>&1); vrc=$?
  { [ "$vrc" = 1 ] && grep -qF "$OUT/$what changed after the run" <<<"$vout" && ! grep -q Traceback <<<"$vout"; } \
    && ok "a $what changed after the run fails verify, named" || no "changed $what: rc=$vrc $vout"
  cp -- "$T/hash.keep" "$OUT/$what"
done
$DA local verify "$RUN" >/dev/null 2>&1 && ok "verify passes again once they are as the run left them" || no "verify after restoring"
cp -- "$RUN/dispatch.json" "$T/dispatch.hashes"; jq 'del(.transcript_sha256, .report_sha256)' "$T/dispatch.hashes" > "$RUN/dispatch.json"
vout=$($DA local verify "$RUN" 2>&1); vrc=$?
{ [ "$vrc" = 0 ] && [ "$(grep -c 'records no transcript or report hash' <<<"$vout")" = 1 ]; } \
  && ok "a run from before the hashes were recorded is not failed for that alone: verify says so on one line" || no "legacy record: rc=$vrc $vout"
# a dispatch.json the member made unparseable is read as one that records nothing; so is one nested deeper than the parser goes (no traceback)
printf '{"transcript_sha256"' > "$RUN/dispatch.json"; vout=$($DA local verify "$RUN" 2>&1); vrc=$?; bad="rc=$vrc $vout"
python3 -c 'import sys; sys.stdout.write("[" * 200000 + "]" * 200000)' > "$RUN/dispatch.json"; vout=$($DA local verify "$RUN" 2>&1); vrc=$?
{ [ "$bad" = "rc=$vrc $vout" ] && ! grep -q Traceback <<<"$vout" && ! grep -q 'changed after the run' <<<"$vout"; } \
  && ok "a dispatch.json nested too deep to parse gives what an unparseable one gives: no traceback" || no "deep dispatch.json: rc=$vrc $vout (an unparseable one: $bad)"
cp -- "$T/dispatch.hashes" "$RUN/dispatch.json"
out=$($DA local run "$RUN" 2>&1); rc=$?; [ "$rc" = 2 ] && grep -q 'has been run already' <<<"$out" && ok "a second run is refused" || no "second run: rc=$rc $out"
# the transcript's hash is of the member's output as the runner wrote it (a pipe, never the file): a member that rewrites OUT/transcript while it runs
# (a write-class sandbox may write OUT) leaves a file that differs from it, which the run notes and verify names
RUNW=$RUN OUTW=$OUT CLONEW=$CLONE; prep "$T/r" w2f; task
out=$(FAKE_MODE=forge FAKE_KEY="$T/forge-seen" $DA local run "$RUN" 2>"$T/err"); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out" && [ "$(cat "$OUT/transcript")" = "forged by the member" ] && grep -q '^STDIN-END$' "$T/forge-seen" \
  && [ "$(jq -r .transcript_sha256 "$RUN/dispatch.json")" = "$(sha256sum < "$T/forge-seen" | cut -c1-64)" ] && [ "$(jq 'has("transcript_error")' "$RUN/dispatch.json")" = false ] \
  && grep -qF "$OUT/transcript is not what the runner wrote from the member's output" "$T/err" && grep -q 'changed while the member ran' "$T/err"; } \
  && ok "a transcript the member rewrote during its run: transcript_sha256 is of the stream the runner wrote, not of the forged file, and the run says so" \
  || no "forged transcript: rc=$rc $out $(cat "$T/err") $(jq -c . "$RUN/dispatch.json")"
vout=$($DA local verify "$RUN" 2>&1); vrc=$?
{ [ "$vrc" = 1 ] && grep -qF "$OUT/transcript changed after the run (or while the member ran" <<<"$vout" && ! grep -q Traceback <<<"$vout"; } \
  && ok "and verify fails on it, naming the transcript" || no "forged transcript verify: rc=$vrc $vout"
cp -- "$T/forge-seen" "$OUT/transcript"
$DA local verify "$RUN" >/dev/null 2>&1 && ok "the bytes the member printed, put back, verify: the hash is of the stream" || no "forge restored: $($DA local verify "$RUN" 2>&1)"
RUN=$RUNW OUT=$OUTW CLONE=$CLONEW   # the cases below go on with the run above
out=$(FAKE_KEY=k2 $DA local run "$RUN" --again 2>&1); rc=$?; [ "$rc" = 0 ] && grep -q '^KEY=k2$' "$tr" && ok "--again runs it again and replaces the transcript" || no "again: rc=$rc $out"
grep -q '^CLIENT' <<<"$out" && no "a runtime without a pin printed a CLIENT line: $out" || ok "a runtime without a pin (no dispatch.version_argv) prints no CLIENT= line"
[ "$(grep -A1 '^TRANSCRIPT=' <<<"$out" | tail -1)" = 'MODEL_REPORTED=none (dispatch.output.usage names no model pointer; requested fake-m-1)' ] \
  && ok "a runtime with no usage rule prints MODEL_REPORTED=none with the reason and the model asked for, after TRANSCRIPT=" || no "MODEL_REPORTED without a usage rule: $out"
# a runtime whose usage rule names a model pointer (dispatch.output.usage.model): MODEL_REPORTED= names the last model the usage lines name, beside the model asked
# for; text that is not printable ASCII of 1 to 80 characters is not shown, and no line naming a model is said
mk fakeuse "$(jq '.provider = "fakeuse" | .dispatch.output = {format: "jsonl", usage: {select: {"/type": "turn"}, tokens: "/usage", fields: ["in"], model: "/model"}}' "$LIB/fakecmd/definition.json")"
verify_controls fakeuse; accept_writes fakeuse
RUN0=$RUN OUT0=$OUT CLONE0=$CLONE; setprov fakeuse; prep "$T/r" wuse; task
again=()
for m in usage usagectl usagenone usage80 usagelong; do
  out=$(FAKE_MODE=$m $DA local run "$RUN" ${again[@]+"${again[@]}"} 2>"$T/err"); rc=$?; again=(--again)
  case $m in usage) want='MODEL_REPORTED=fake-m-1-2026 (the transcript names it; requested fake-m-1)';;
    usage80) want="MODEL_REPORTED=$(printf '%080d' 0) (the transcript names it; requested fake-m-1)";;
    usagectl | usagelong) want='MODEL_REPORTED=none (the model the transcript names is not 1 to 80 printable ASCII characters; requested fake-m-1)';;
    usagenone) want='MODEL_REPORTED=none (no usage line of the transcript names a model; requested fake-m-1)';; esac
  { [ "$rc" = 0 ] && grep -qxF "$want" <<<"$out" && ! grep -q $'\e' <<<"$out"; } && ok "usage rule with a model pointer, $m: $want" || no "MODEL_REPORTED $m: rc=$rc $out $(cat "$T/err")"
done
python3 - <<'PY' && ok "MODEL_REPORTED=none says when the member was not started, when the transcript could not be read, and that no model was asked for" || no "model_line without a transcript"
import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import local_run as L
rule = {"usage": {"model": "/model"}, "model": "m-1"}
got = [L.model_line(rule, {}, False), L.model_line(rule, {"usage": None}, True), L.model_line(dict(rule, model=""), {"usage": {"model": "x" * 81}}, True)]
sys.exit(got != ["MODEL_REPORTED=none (the member was not started; requested m-1)",
                 "MODEL_REPORTED=none (the transcript could not be read as a file of the run; requested m-1)",
                 "MODEL_REPORTED=none (the model the transcript names is not 1 to 80 printable ASCII characters; requested none)"])
PY
setprov fakecmd; RUN=$RUN0 OUT=$OUT0 CLONE=$CLONE0

# a runtime that declares dispatch.version_argv: the client is asked once, on the executable the run starts, and dispatch.json records its first line and the path
RUN0=$RUN OUT0=$OUT CLONE0=$CLONE; setprov fakever; prep "$T/r" wver; task
out=$($DA local run "$RUN" 2>"$T/err"); rc=$?
# (fakever is pinned like fakecmd: the executable is the native interpreter, and its script comes before the version arguments)
{ [ "$rc" = 0 ] && [ "$(jq -cS .client "$RUN/dispatch.json")" = "$(jq -ncS --arg e "$(realpath "$HOME/pin/sh")" --arg h "$(sha256sum < "$HOME/pin/sh" | cut -c1-64)" --arg s "$(realpath "$HOME/pin/fakellm")" \
    '{argv:["--version"],executable:$e,sha256:$h,version:"fakellm 7.1 (fixture)",source:"answer",prefix:[$s],chain:[],passed:[],notes:[]}')" ] \
  && ! grep -q 'second line' "$RUN/dispatch.json" && grep -q '^ARG\[run\]' "$OUT/transcript" && ! grep -q '^ARG\[--version\]' "$OUT/transcript"; } \
  && ok "version_argv: the client is asked its version once before the run and dispatch.json records the line, the executable and its sha256 (the transcript holds the run only)" || no "client version: rc=$rc $(jq -c .client "$RUN/dispatch.json") $out $(cat "$T/err")"
[ "$(lcd .launched)" = '{"client":{"pin":"7.1","version":"fakellm 7.1 (fixture)"},"effort":null,"model":null,"runtime":"fakever","usage_model":null,"usage_rule":false}' ] \
  && ok "and the launch fact of the lifecycle record names that version line, the definition's pin (dispatch.qualify.client_version), and no model or effort, which its argv does not pass" || no "launched client: $(lcd .launched)"
# the version against the pin (provider.version_matches: the second word of NAME VERSION, exactly), shown only: CLIENT= after TRANSCRIPT=, a note when it differs
{ grep -qxF 'CLIENT=fakellm 7.1 (fixture) (qualified 7.1)' <<<"$out" && [ "$(grep -A1 '^TRANSCRIPT=' <<<"$out" | tail -1)" = 'CLIENT=fakellm 7.1 (fixture) (qualified 7.1)' ] \
  && ! grep -q 'qargi: note: the client' "$T/err"; } \
  && ok "a client that prints the pin: CLIENT= names the line and the pin after TRANSCRIPT=, and no note" || no "client same: $out $(cat "$T/err")"
dout=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "CLIENT_QUALIFIED=7.1 (the version is read when the run starts, where the member starts: in its sandbox when it has one)" <<<"$dout" && ! grep -q '^CLIENT=' <<<"$dout"; } \
  && ok "the dry run prints CLIENT_QUALIFIED= with the pin and asks nothing" || no "dry client: rc=$rc $(grep -n CLIENT <<<"$dout")"
cp -- "$T/bin/fakellm" "$T/fakellm.keep"
printf '#!/usr/bin/env bash\nif [ "${1-}" = --version ]; then echo "fakellm 7.10 (fixture, built with 7.1)"; exit 0; fi\nexec %s "$@"\n' "$T/fakellm.keep" > "$T/bin/fakellm"
out=$($DA local run "$RUN" --again 2>"$T/err"); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -r .outcome "$RUN/dispatch.json")" = ok ] && grep -q '^ARG\[run\]' "$OUT/transcript" \
  && grep -qxF "qargi: note: the client of fakever prints fakellm 7.10 (fixture, built with 7.1), not the qualified 7.1 (dispatch.qualify.client_version): the run goes on, and the attempt's launch fact records both (the outcome receipt keeps them after qargi local clean)" "$T/err" \
  && grep -qxF 'CLIENT=fakellm 7.10 (fixture, built with 7.1) (qualified 7.1: differs)' <<<"$out" \
  && [ "$(lcd .launched.client)" = '{"pin":"7.1","version":"fakellm 7.10 (fixture, built with 7.1)"}' ] \
  && [ "$(jq -cS '.client | keys' "$RUN/dispatch.json")" = '["argv","chain","executable","notes","passed","prefix","sha256","source","version"]' ]; } \
  && ok "another version (the pin elsewhere in the line is no match): a note before the member starts, the run goes on, CLIENT= says differs, the launch fact keeps both, dispatch.json adds no key" \
  || no "client differs: rc=$rc $out $(cat "$T/err") $(lcd .launched.client) $(jq -c .client "$RUN/dispatch.json")"
printf '#!/usr/bin/env bash\nif [ "${1-}" = --version ]; then echo "fakellm"; exit 0; fi\nexec %s "$@"\n' "$T/fakellm.keep" > "$T/bin/fakellm"
out=$($DA local run "$RUN" --again 2>"$T/err"); rc=$?
{ [ "$rc" = 0 ] && grep -qxF 'CLIENT=fakellm (qualified 7.1: the line is not NAME VERSION)' <<<"$out" && ! grep -q 'qargi: note: the client' "$T/err"; } \
  && ok "a line that is not NAME VERSION is no match and no difference: CLIENT= says so, and no note" || no "client form: rc=$rc $out $(cat "$T/err")"
cp -- "$T/fakellm.keep" "$T/bin/fakellm"; chmod 755 "$T/bin/fakellm"
printf '#!/usr/bin/env bash\nif [ "${1-}" = --version ]; then echo broken >&2; exit 4; fi\nexec %s "$@"\n' "$T/fakellm.keep" > "$T/bin/fakellm"
out=$($DA local run "$RUN" --again 2>"$T/err"); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -r .outcome "$RUN/dispatch.json")" = ok ] && [ "$(jq -c '.client | [.version, .reason]' "$RUN/dispatch.json")" = '[null,"exited with status 4"]' ] \
  && [ "$(jq -r .client.sha256 "$RUN/dispatch.json")" = "$(sha256sum < "$HOME/pin/sh" | cut -c1-64)" ]; } \
  && ok "a client that cannot say its version is recorded as version null with the reason, and the run goes on" || no "client version failure: rc=$rc $(jq -c .client "$RUN/dispatch.json") $out"
[ "$(lcd .launched.client)" = '{"pin":"7.1","version":null}' ] && ok "and the launch fact records no version, and the pin still" || no "launched client without version: $(lcd .launched)"
grep -qxF 'CLIENT=unknown (exited with status 4; qualified 7.1)' <<<"$out" && ok "and CLIENT= says unknown with the reason and the pin" || no "client unknown: $out"
cp -- "$T/fakellm.keep" "$T/bin/fakellm"; chmod 755 "$T/bin/fakellm"; rm -f "$T/fakellm.keep"
setprov fakecmd; RUN=$RUN0 OUT=$OUT0 CLONE=$CLONE0

# the run's temporary directory is the registry's (as `local clean` reads it), never the run's own tmpdir file, which a member can write
REGTMP=$(jq -r --arg r "$RUN" 'select(.run == $r) | .tmpdir' "$T/s/local-runs.jsonl" | tail -1)
mv "$RUN/tmpdir" "$RUN/tmpdir.real"; printf '%s\n' "$T/forged-tmp" > "$RUN/tmpdir"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -n "$REGTMP" ] && grep -q "^TMP=$REGTMP\$" <<<"$out" && ! grep -q 'forged-tmp' <<<"$out"; } \
  && ok "the run's temporary directory is the registry's: a forged RUN/tmpdir is not read" || no "forged tmpdir: rc=$rc $(grep -n 'TMP=' <<<"$out")"
mv "$RUN/tmpdir.real" "$RUN/tmpdir"

# --- the exit status maps to an outcome; a timeout is bounded ---------------------------------------------------------------------
out=$(FAKE_MODE=exit3 $DA local run "$RUN" --again 2>&1); rc=$?; [ "$rc" = 2 ] && grep -q '^OUTCOME=refused' <<<"$out" && ok "dispatch.exit maps status 3 to refused (exit 2)" || no "exit3: rc=$rc $out"
out=$(FAKE_MODE=exit5 $DA local run "$RUN" --again 2>&1); rc=$?; [ "$rc" = 1 ] && grep -q '^OUTCOME=failed' <<<"$out" && ok "any other status is failed (exit 1)" || no "exit5: rc=$rc $out"
out=$(FAKE_MODE="sleep" timeout 600 $DA local run "$RUN" --again --timeout 1 2>&1); rc=$?   # the deadline of the test: the run must end by itself
{ [ "$rc" = 1 ] && grep -q 'timed out after 1s' <<<"$out" && [ "$(jq -r .timed_out "$RUN/dispatch.json")" = true ]; } && ok "a run past the bound is stopped and reported" || no "timeout: rc=$rc $out"
kid=$(cat "$OUT/child.pid" 2>/dev/null)
if [ -n "$kid" ] && ! kill -0 "$kid" 2>/dev/null; then ok "the whole process group was killed"; else no "a child of the timed-out run is still alive (pid '${kid:-none}')"; [ -z "$kid" ] || kill -KILL "$kid" 2>/dev/null; fi

# --- the run's TMP at a launch is the directory prepare made: a replaced, linked, missing or changed one is refused before a runtime is handed it ---
tmp_refused() { # LABEL PATTERN -> a dry run and a real run of RUN are refused for the TMP; no attempt is recorded and no transcript is made
  local label=$1 pat=$2 o r
  o=$(timeout 120 $DA local run "$RUN" --dry-run 2>&1); r=$?
  { [ "$r" = 2 ] && grep -q "$pat" <<<"$o" && ! grep -q '^COMMAND=' <<<"$o" && ! grep -q Traceback <<<"$o"; } && ok "$label: a dry run is refused for the TMP" || no "$label dry: rc=$r $o"
  o=$(timeout 120 $DA local run "$RUN" 2>&1); r=$?
  { [ "$r" = 2 ] && grep -q "$pat" <<<"$o" && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ] && ! grep -q Traceback <<<"$o"; } \
    && ok "$label: the run is refused, no attempt is recorded and no transcript is made" || no "$label run: rc=$r $o $(ls "$RUN" "$OUT")"
}
prep "$T/r" tp0; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out" && [ "$(jq -r .outcome "$RUN/dispatch.json")" = ok ]; } && ok "an ordinary run still starts: its TMP is the directory prepare made" || no "ordinary tmp run: rc=$rc $out"
prep "$T/r" tp1; task; AWAY=$TMP.away
mv "$TMP" "$AWAY"; mkdir -m 700 "$TMP"
tmp_refused "a TMP replaced by another directory" 'replaced by another directory'
rmdir "$TMP"; mv "$AWAY" "$TMP"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out"; } && ok "and with the prepared directory back in place the same run starts" || no "tmp put back: rc=$rc $out"
prep "$T/r" tp2; task; AWAY=$TMP.away
mv "$TMP" "$AWAY"; ln -s "$AWAY" "$TMP"
tmp_refused "a TMP replaced by a link" 'a link'
rm -f "$TMP"; mv "$AWAY" "$TMP"
prep "$T/r" tp3; task; AWAY=$TMP.away
mv "$TMP" "$AWAY"
tmp_refused "a missing TMP" 'is missing'
mv "$AWAY" "$TMP"
prep "$T/r" tp4; task; AWAY=$TMP.away
chmod 755 "$TMP"
tmp_refused "a TMP of another mode" 'mode 755'
chmod 700 "$TMP"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out"; } && ok "and with the mode back the run starts" || no "tmp mode back: rc=$rc $out"
# --again is a new launch: a TMP replaced after the first attempt is refused for it, and the first attempt's record is kept
mv "$TMP" "$AWAY"; mkdir -m 700 "$TMP"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'replaced by another directory' <<<"$out" && [ "$(jq -r .outcome "$RUN/dispatch.json")" = ok ] && ! grep -q Traceback <<<"$out"; } \
  && ok "--again: a TMP replaced after the first attempt is refused, and the first attempt's record is kept" || no "again tmp: rc=$rc $out"
rmdir "$TMP"; mv "$AWAY" "$TMP"
# the generation of the directory: prepare leaves a random token in TMP (mode 600) and records its value privately; a launch reads the file back from the directory
# it opened. A directory that has the inode of the prepared one (a filesystem can recycle it) has no token of prepare's, so none of these starts a runtime;
# what a member does to the file only makes its own run refuse
GEN=.qargi-generation
prep "$T/r" tp5; task
[ -f "$TMP/$GEN" ] && [ "$(stat -c %a "$TMP/$GEN")" = 600 ] && [ "$(wc -c < "$TMP/$GEN")" = 33 ] && ok "prepare leaves a generation token in TMP: a file of mode 600, 32 hex digits" || no "token file: $(ls -la "$TMP")"
cp -p "$TMP/$GEN" "$T/gen.keep"
rm -f "$TMP/$GEN"
tmp_refused "a TMP whose generation token is gone" 'no usable generation token'
printf '%s\n' 00000000000000000000000000000000 > "$TMP/$GEN"
tmp_refused "a TMP whose generation token was rewritten" 'is not the generation prepare made'
rm -f "$TMP/$GEN"; mkfifo "$TMP/$GEN"
tmp_refused "a TMP whose generation token is a pipe (no wait for a writer)" 'no usable generation token'
rm -f "$TMP/$GEN"; ln -s "$T/gen.keep" "$TMP/$GEN"
tmp_refused "a TMP whose generation token is a link to a file that holds the right value" 'no usable generation token'
rm -f "$TMP/$GEN"; cp -p "$T/gen.keep" "$TMP/$GEN"; chmod 644 "$TMP/$GEN"
tmp_refused "a TMP whose generation token has mode 644" 'no usable generation token'
chmod 600 "$TMP/$GEN"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out"; } && ok "and with the token as prepare made it the same run starts" || no "token back: rc=$rc $out"
prep "$T/r" tp6; task; AWAY=$TMP.away
mv "$TMP" "$AWAY"; mkdir -m 700 "$TMP"; cp -p "$AWAY/$GEN" "$TMP/$GEN"
tmp_refused "a TMP replaced by a directory that holds a copy of the token" 'replaced by another directory'
rm -rf "$TMP"; mv "$AWAY" "$TMP"

# --- a real launch needs the run's lifecycle record: with the lead's registry row gone it starts nothing -------------------------------
prep "$T/r" tp7; task
cat "$T/s/local-runs.jsonl" > "$T/runs.keep"
jq -c --arg r "$RUN" 'select(.run != $r)' "$T/runs.keep" > "$T/runs.new"; cat "$T/runs.new" > "$T/s/local-runs.jsonl"
out=$(timeout 120 $DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ] && ! grep -q Traceback <<<"$out"; } \
  && ok "a real run whose registry row is gone is refused (exit 2) and starts nothing" || no "no registry row: rc=$rc $out $(ls "$RUN" "$OUT")"
cat "$T/runs.keep" > "$T/s/local-runs.jsonl"; rm -f "$T/runs.new" "$T/runs.keep"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out"; } && ok "and with the row back the same run starts" || no "row back: rc=$rc $out"

# --- the prompt as an argument, or as a file ----------------------------------------------------------------------------------------
setprov fakearg; prep "$T/r" w3; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
n=$(arg0 <<<"$out" | jq -r 'length'); p=$(arg0 <<<"$out" | jq -r '.[2]')
{ [ "$rc" = 0 ] && [ "$n" = 5 ] && [ "$(arg0 <<<"$out" | jq -r '.[1]')" = -p ] && [[ $p == "You are a qargi member"* ]] && [[ $p == *"TASK: change the thing"* ]]; } && ok "via arg: the whole prompt is one argument" || no "arg via: rc=$rc $out"
out=$($DA local run "$RUN" 2>&1); rc=$?; grep -q '^ARG\[You are a qargi member' "$OUT/transcript" && [ "$rc" = 0 ] && ok "and a real run passes it" || no "arg run: rc=$rc $out"
# the launch fact is read from the template, not from the argv: a prompt passed as an argument that names the model does not make it a model the run passed
printf 'TASK: change the thing with fake-m-1\nDONE: it is changed\n' > "$RUN/task.md"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qF 'TASK: change the thing with fake-m-1' "$OUT/transcript" && [ "$(lcd .launched.model)" = null ] && [ "$(lcd .launched.runtime)" = '"fakearg"' ]; } \
  && ok "an argv template without {model}: the launch fact records no model, though the prompt argument names it" || no "launched model via arg: rc=$rc $(lcd .launched) $out"
setprov fakeobj; prep "$T/r" w4; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(arg0 <<<"$out" | jq -c '.')" = "$(jq -nc --arg f "$RUN/prompt/prompt.md" --arg o "$OUT" '["fakellm","-p",$f,"--out",$o]')" ] && ok "via file: {prompt_file} is the run's prompt/prompt.md, and a write run has no class group" || no "file via: rc=$rc $out"
out=$($DA local run "$RUN" 2>&1); rc=$?; grep -q "^ARG\[$RUN/prompt/prompt.md\]" "$OUT/transcript" && grep -q "TASK: change the thing" "$RUN/prompt/prompt.md" && ok "a real run writes the prompt file" || no "file run: rc=$rc $out"

# --- the prompt file stays in its own directory of the run, never over a control file of the run (A8) --------------------------------
mk fakectl "$(jq -n --argjson m "$M" '{schema:2,kind:"provider",provider:"fakectl",family:null,surface:"local",models:$m,
  capabilities:{},agents:null,resources:{},barrier:{kind:"none"},
  dispatch:{mode:"command",argv:["fakellm","-p","{prompt_file}","--out","{out}"],prompt:{via:"file",file:"refs.before"},output:{format:"text"}}}')"
setprov fakectl; prep "$T/r" w4b; task
refs=$(cat "$RUN/refs.before"); cls=$(cat "$RUN/class" 2>/dev/null || true)
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$(cat "$RUN/refs.before")" = "$refs" ] && [ "$(cat "$RUN/class" 2>/dev/null || true)" = "$cls" ] && ! grep -q 'You are a qargi member' "$RUN/refs.before"; } \
  && ok "prompt.file named refs.before: the run's refs.before is untouched" || no "prompt.file overwrote a control file: $(head -c 200 "$RUN/refs.before")"
[ "$(sed -n 's/^ARG\[\(.*refs.before\)\]$/\1/p' "$OUT/transcript" 2>/dev/null | head -1)" = "$RUN/prompt/refs.before" ] && grep -q 'TASK: change the thing' "$RUN/prompt/refs.before" \
  && ok "the prompt went to RUN/prompt/, the dedicated directory, under that name" || no "prompt dir: rc=$rc $out $(ls "$RUN" "$RUN/prompt" 2>&1)"
$DA local verify "$RUN" >/dev/null 2>&1 && ok "verify still passes after that run" || no "verify after prompt.file run"
prep "$T/r" w4c; task
mkdir -p "$T/elsewhere"; ln -s "$T/elsewhere" "$RUN/prompt"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ -z "$(ls "$T/elsewhere")" ] && [ ! -e "$RUN/dispatch.json" ]; } && ok "a prompt directory that is a link elsewhere is refused and nothing is written through it" || no "prompt dir link: rc=$rc $out $(ls "$T/elsewhere")"
rm -f "$RUN/prompt"; mkdir "$RUN/prompt"; ln -s "$RUN/refs.before" "$RUN/prompt/refs.before"; refs=$(cat "$RUN/refs.before")
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ "$(cat "$RUN/refs.before")" = "$refs" ] && [ ! -e "$RUN/dispatch.json" ]; } && ok "a prompt file that is a link to a control file is refused and the target is untouched" || no "prompt file link: rc=$rc $out"
setprov fakeobj

# --- a read-only run needs a barrier, or the project's acceptance --------------------------------------------------------------------
setprov fakecmd; prep "$T/r" rv2 review; task; old_request
setprov fakeobj
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'has no read-only barrier on local' <<<"$out" && grep -q 'qargi provider accept fakeobj --surface local --no-barrier --project rproj' <<<"$out"; } \
  && ok "read-only on a runtime with no barrier: refused, with the accept command" || no "no barrier: rc=$rc $out"
jq '.models.accept_no_barrier = {local: {by: "owner", at: "2026-11-02", reason: "test"}}' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q '"--ro"' <<<"$out" && ok "with the project's acceptance it goes on, and the class group adds its arguments" || no "accepted: rc=$rc $out"
jq 'del(.models.accept_no_barrier)' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"

# a runtime whose definition claims read_only_barrier (and the owner attested it) with barrier kind none and no read-only arguments in its
# dispatch: nothing would hold the member, so the capability reads as no, however it was attested (a fail-closed answer): the read-only run is refused
# like any barrier-less one, and the refusal says the claim has nothing behind it. These fakes, and the ones below, declare the modes of the member
# box (dispatch.sandbox): prepare refuses a review of a runtime that declares none, before the barrier these cases are about is reached
mk fakeclaim "$(jq -n --argjson m "$M" --argjson c "$ROCELL" '{schema:2,kind:"provider",provider:"fakeclaim",family:null,surface:"local",models:$m,
  capabilities:{read_only_barrier:$c},agents:null,resources:{},barrier:{kind:"none"},
  dispatch:{mode:"command",sandbox:{net:"host",userns:"nested",dev:"full"},argv:["fakellm","run","--model","{model}","--out","{out}"],prompt:{via:"stdin"},cwd:"{clone}",timeout_s:60,output:{format:"text"}}}')"
verify_ro fakeclaim
accept_writes fakeclaim   # its write runs go on unboxed, as the fakes' above (the box is absent here); a read-only run never does
setprov fakeclaim; prep_unheld_review rv2c; task
[ "$(python3 -I "$ROOT/lib/provider.py" effective fakeclaim local read_only_barrier 2>&1)" = no ] && ok "fail-open claim: the attested claim with nothing behind it reads as no" || no "fail-open setup: $(python3 -I "$ROOT/lib/provider.py" effective fakeclaim local read_only_barrier 2>&1)"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'fakeclaim' <<<"$out" && grep -q 'on local' <<<"$out" && grep -q 'barrier.kind is none' <<<"$out" && grep -q 'qargi provider accept fakeclaim --surface local --no-barrier --project rproj' <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
  && ok "a read-only run of a runtime that claims a barrier it does not have is refused (exit 2) with the accept command" || no "fail-open claim, dry: rc=$rc $out"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ]; } && ok "and a real one starts nothing" || no "fail-open claim, real: rc=$rc $out"
prep "$T/r" w2c; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
[ "$rc" = 0 ] && ok "a write run of the same runtime is not affected" || no "fail-open claim, write: rc=$rc $out"
jq '.models.accept_no_barrier = {local: {by: "owner", at: "2026-11-02", reason: "test"}}' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
prep "$T/r" rv2d review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
[ "$rc" = 0 ] && ok "with the project's acceptance of no barrier the same read-only run goes on" || no "fail-open claim, accepted: rc=$rc $out"
jq 'del(.models.accept_no_barrier)' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"

# arguments for another class, or an empty read-only list, hold no read-only member either: the same claim with nothing behind it
for v in write empty; do
  case $v in
    write) CA='{"write":["--w"]}';;
    empty) CA='{"read-only":[]}';;
  esac
  mk "fakeclaim$v" "$(jq -n --arg n "fakeclaim$v" --argjson ca "$CA" --argjson m "$M" --argjson c "$ROCELL" '{schema:2,kind:"provider",provider:$n,family:null,surface:"local",models:$m,
    capabilities:{read_only_barrier:$c},agents:null,resources:{},barrier:{kind:"none"},
    dispatch:{mode:"command",sandbox:{net:"host",userns:"nested",dev:"full"},argv:["fakellm","run","--model","{model}","--out","{out}"],class_argv:$ca,prompt:{via:"stdin"},cwd:"{clone}",timeout_s:60,output:{format:"text"}}}')"
  verify_ro "fakeclaim$v"; accept_writes "fakeclaim$v"
  setprov "fakeclaim$v"; prep_unheld_review "rv2$v"; task
  out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q "fakeclaim$v" <<<"$out" && grep -q "qargi provider accept fakeclaim$v --surface local --no-barrier" <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
    && ok "a read-only run whose only class arguments are $v ones is refused: they hold no read-only member" || no "class arguments ($v): rc=$rc $out"
done

# a runtime whose own barrier is a hook or an adapter: the hook lives in a member file that a local run never writes (it has no agent file), and a local run
# never calls the adapter's barrier-check, so nothing in the run applies the barrier its capability claims. The owner attested it, so the capability reads as yes
HOOK='{"input":"json-stdin","tool_pointer":"/event/tool","command_pointer":"/event/args/cmd","cwd_pointer":"/workdir","path_pointers":{"write":["/event/args/target"],"read":["/event/args/target"]},
  "tool_names":{"shell":["run_shell"],"write":["patch_file"],"read":["open_file"]},"deny":{"exit":2,"stream":"stderr"},"allow":{"exit":0}}'
mk fakehook "$(jq -n --argjson m "$M" --argjson c "$ROCELL" --argjson h "$HOOK" '{schema:2,kind:"provider",provider:"fakehook",family:null,surface:"local",models:$m,
  capabilities:{read_only_barrier:$c},agents:null,resources:{},barrier:{kind:"hook",hook:$h},
  dispatch:{mode:"command",sandbox:{net:"host",userns:"nested",dev:"full"},argv:["fakellm","run","--model","{model}","--out","{out}"],prompt:{via:"stdin"},cwd:"{clone}",timeout_s:60,output:{format:"text"}}}')"
mk fakehookargs "$(jq -n --argjson m "$M" --argjson c "$ROCELL" --argjson h "$HOOK" '{schema:2,kind:"provider",provider:"fakehookargs",family:null,surface:"local",models:$m,
  capabilities:{read_only_barrier:$c},agents:null,resources:{},barrier:{kind:"hook",hook:$h},
  dispatch:{mode:"command",sandbox:{net:"host",userns:"nested",dev:"full"},argv:["fakellm","run","--model","{model}","--out","{out}"],class_argv:{"read-only":["--ro"]},prompt:{via:"stdin"},cwd:"{clone}",timeout_s:60,output:{format:"text"}}}')"
mk fakeadapt "$(jq -n --argjson m "$M" --argjson c "$ROCELL" '{schema:2,kind:"provider",provider:"fakeadapt",family:null,surface:"local",models:$m,
  capabilities:{read_only_barrier:$c},agents:null,resources:{},barrier:{kind:"adapter"},adapter:"adapter",adapter_verbs:["resolve","dispatch-local","barrier-check"],
  dispatch:{mode:"command",sandbox:{net:"host",userns:"nested",dev:"full"},argv:["fakellm","run","--model","{model}","--out","{out}"],prompt:{via:"stdin"},cwd:"{clone}",timeout_s:60,output:{format:"text"}}}')"
for n in fakehook fakehookargs fakeadapt; do verify_ro "$n"; done
accept_writes fakehook fakehookargs fakeadapt
for n in fakehook fakeadapt; do
  setprov "$n"; prep "$T/r" "rv6$n" review; task
  out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q "$n" <<<"$out" && grep -q 'on local' <<<"$out" && grep -q "qargi provider accept $n --surface local --no-barrier --project rproj" <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
    && ok "a read-only run of $n, whose own barrier nothing in a local run applies, is refused (exit 2) with the accept command" || no "$n barrier, dry: rc=$rc $out"
  out=$($DA local run "$RUN" 2>&1); rc=$?
  { [ "$rc" = 2 ] && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ]; } && ok "and a real one starts nothing" || no "$n barrier, real: rc=$rc $out"
  prep "$T/r" "w6$n"; task
  out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
  [ "$rc" = 0 ] && ok "a write run of $n is not affected" || no "$n barrier, write: rc=$rc $out"
  jq '.models.accept_no_barrier = {local: {by: "owner", at: "2026-11-02", reason: "test"}}' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
  prep "$T/r" "rv6a$n" review; task
  out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
  [ "$rc" = 0 ] && ok "with the project's acceptance of no barrier the same read-only run goes on" || no "$n barrier, accepted: rc=$rc $out"
  jq 'del(.models.accept_no_barrier)' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
done
# the read-only arguments a local run does apply are the barrier it has: a hook runtime that also declares them goes on
setprov fakehookargs; prep "$T/r" rv6c review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '"--ro"' <<<"$out"; } && ok "a hook runtime whose dispatch carries read-only arguments: the run applies them and goes on" || no "hook with arguments: rc=$rc $out"
setprov fakeobj

# --- the project's extensions are part of the definition a run acts on (A2) ---------------------------------------------------------
# fakenobar has a command dispatch and no barrier; sandext gives it a sandbox-args barrier and claims read_only_barrier, and the owner
# attested it. The extension adds no read-only arguments (an extension cannot add class_argv), so nothing in a local run applies that
# barrier: the capability is true of the composition but the run would start with full write access.
mk fakenobar "$(jq -n --argjson m "$M" '{schema:2,kind:"provider",provider:"fakenobar",family:null,surface:"local",models:$m,
  capabilities:{},agents:null,resources:{},barrier:{kind:"none"},
  dispatch:{mode:"command",sandbox:{net:"host",userns:"nested",dev:"full"},argv:["fakellm","run","--model","{model}","--out","{out}"],prompt:{via:"stdin"},cwd:"{clone}",timeout_s:60,output:{format:"text"}}}')"
mk sandext "$(jq -n '{schema:2,kind:"extension",extension:"sandext",description:"a sandbox-args barrier",extends:"fakenobar",surface:"local",provides:["read_only_barrier"],
  adds:{capabilities:{read_only_barrier:{value:"yes",note:"sandbox flags"}},barrier:{kind:"sandbox-args"}}}')"
mk skillext "$(jq -n '{schema:2,kind:"extension",extension:"skillext",description:"a skills directory",extends:"fakenobar",surface:"local",provides:["skills"],
  adds:{capabilities:{skills:{value:"yes",note:"n"}},resources:{skills:{project_dir:".ext/skills",items:"dir-per-item",entry:"SKILL.md",format:"skill-md",link:{project:"dir-symlink",user:"none"}}}}}')"
attest_ext() { # EXT BASE -> the verification record of read_only_barrier, bound to the extension on the base
  python3 -I - "$1" "$2" <<'PY'
import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import provider as P
x, b = sys.argv[1:3]
P.record_verification(x, {"read_only_barrier": {"hash": P.extension_hash(x, b, "local"), "by": "attest", "at": "2026-11-02", "note": "test"}})
PY
}
attest_ext sandext fakenobar
accept_writes fakenobar
jq '.models.provider = "fakenobar" | .models.extensions = ["sandext", "skillext"]' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
[ "$(python3 -I "$ROOT/lib/provider.py" effective fakenobar local read_only_barrier --project rproj 2>&1)" = yes ] && ok "extension barrier: the composition counts the attested barrier as yes" || no "extension barrier setup: $(python3 -I "$ROOT/lib/provider.py" effective fakenobar local read_only_barrier --project rproj 2>&1)"
prep "$T/r" rv3 review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'sandext' <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } && ok "a read-only run whose barrier an extension provides and a local run does not apply is refused (dry run)" || no "extension barrier, dry: rc=$rc $out"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'sandext' <<<"$out" && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ]; } && ok "and a real one starts nothing" || no "extension barrier, real: rc=$rc $out"
jq '.models.accept_no_barrier = {local: {by: "owner", at: "2026-11-02", reason: "test"}}' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
prep "$T/r" rv4 review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
[ "$rc" = 0 ] && ok "with the project's own acceptance of no barrier the same run goes on" || no "extension barrier, accepted: rc=$rc $out"
jq 'del(.models.accept_no_barrier)' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
# an extension that claims the capability and adds no barrier at all is no barrier either
mk capext "$(jq -n '{schema:2,kind:"extension",extension:"capext",description:"claims only",extends:"fakenobar",surface:"local",provides:["read_only_barrier"],
  adds:{capabilities:{read_only_barrier:{value:"yes",note:"claim"}}}}')"
attest_ext capext fakenobar
jq '.models.extensions = ["capext"]' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
prep_unheld_review rv5; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'capext' <<<"$out"; } && ok "an extension that only claims read_only_barrier is refused the same way" || no "extension claim: rc=$rc $out"
jq '.models.extensions = ["sandext", "skillext"]' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
prep "$T/r" w7; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '\.ext/skills' <<<"$out"; } && ok "a write run uses the composed definition: the member body names the skills directory an extension adds" || no "extension skills dir: rc=$rc $(grep -i skills <<<"$out" | head -3)"
jq 'del(.models.extensions)' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
setprov fakecmd

# --- a runtime whose sandbox hides part of the filesystem (dispatch.hidden_paths): a run whose member would not see a path it works with is ----
# refused, by prepare before it makes anything and by local run before it starts anything. The hidden place is HID, a directory of this test.
HID=$(realpath "$T")/hid; mkdir -p "$HID" "$T/ok"; ln -s "$HID" "$T/lnk"
# prepare probes the member box and refuses a review it cannot box, before the hidden paths: these runs are prepared with the stand-in box
export QARGI_BWRAP=$T/box/bwrap
mk fakehid "$(jq --arg h "$HID" '.provider = "fakehid" | .dispatch.hidden_paths = {prefixes: [$h], shown: {write: ["clone", "out", "tmp"]}, note: "the sandbox mounts its own hid"}' "$LIB/fakecmd/definition.json")"
mk fakehidtmp "$(jq --arg h "$HID" '.provider = "fakehidtmp" | .dispatch.hidden_paths = {prefixes: [$h], note: "the sandbox binds nothing in"}' "$LIB/fakecmd/definition.json")"
verify_ro fakehid
setprov fakehid
out=$($DA local prepare --repo "$T/r" --base main --slug hd1 --scratch "$HID" --role review 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "this read-only run of fakehid" <<<"$out" && grep -qF "CLONE $HID/qargi.XXXXXX/clone lies under $HID" <<<"$out" \
  && grep -qF "CONTRACT $HID/qargi.XXXXXX/contract lies under $HID" <<<"$out" && grep -qF "GIT $HID/qargi.XXXXXX/git lies under $HID" <<<"$out" \
  && grep -qF '(dispatch.hidden_paths: the sandbox mounts its own hid)' <<<"$out" && grep -q 'Nothing was started: prepare the run again with --scratch on another filesystem' <<<"$out" \
  && [ -z "$(ls -A "$HID")" ]; } \
  && ok "hidden paths: prepare refuses a read-only run in a place the sandbox hides, naming each path, the prefix, the note and the fix, and makes nothing" \
  || no "hidden ro prepare: rc=$rc $out $(ls -A "$HID")"
out=$($DA local prepare --done true --repo "$T/r" --base main --slug hd2 --scratch "$HID" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "CONTRACT $HID/qargi.XXXXXX/contract" <<<"$out" && grep -qF "GIT $HID/qargi.XXXXXX/git" <<<"$out" && ! grep -q '^  CLONE\|^  OUT\|^  TMP' <<<"$out" \
  && [ -z "$(ls -A "$HID")" ]; } \
  && ok "and a write run there: its class shows the clone, OUT and TMP, not the contract or the git wrapper" || no "hidden write prepare: rc=$rc $out"
out=$($DA local prepare --repo "$T/r" --base main --slug hd3 --scratch "$T/lnk" --role review 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "CONTRACT $HID/qargi.XXXXXX/contract lies under $HID" <<<"$out" && [ -z "$(ls -A "$HID")" ]; } \
  && ok "a --scratch that is a link into the hidden place is refused by its real path" || no "hidden link scratch: rc=$rc $out"
# the place TMP would be made in is hidden by the runtime's sandbox (QARGI_RUN_TMP here, /dev/shm for the shipped codex): TMP is made on disk, in the run,
# whatever the class and whatever the class shows, with the same mode, one line says so, and clean removes it
for slug in hd4:write:fakehid hd5:read-only:fakehid hd6:write:fakehidtmp; do
  IFS=: read -r sl cl rtn <<<"$slug"; setprov "$rtn"; ra=(--done true); [ "$cl" = write ] || ra=(--role review)
  out=$(QARGI_RUN_TMP=$T/lnk $DA local prepare --repo "$T/r" --base main --slug "$sl" --scratch "$T/ok" ${ra[@]+"${ra[@]}"} 2>"$T/err"); rc=$?
  hrun=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); htmp=$(sed -n '1,/^$/s/^TMP=//p' <<<"$out")
  { [ "$rc" = 0 ] && [ -n "$hrun" ] && [ "$htmp" = "$hrun/tmp" ] && [ -d "$htmp" ] && [ ! -L "$htmp" ] && [ "$(stat -c %a "$htmp")" = 700 ] && [ "$(cat "$hrun/tmpdir")" = "$htmp" ] \
    && [ -z "$(ls -A "$HID")" ] && [ "$(grep -c '^qargi: note: TMP is' "$T/err")" = 1 ] \
    && grep -qF "qargi: note: TMP is $htmp, on disk in the run and not under $T/lnk: the sandbox of $rtn hides $HID from the member (dispatch.hidden_paths)" "$T/err"; } \
    && ok "hidden TMP place, $cl run of $rtn: TMP is made on disk in the run (mode 700), nothing in the hidden place, and one line says so" || no "hidden tmp $sl: rc=$rc [$out] $(cat "$T/err")"
  $DA local clean "$hrun" --discard >/dev/null 2>&1; rc=$?
  { [ "$rc" = 0 ] && [ ! -e "$hrun" ] && [ ! -e "$htmp" ]; } && ok "and clean removes that TMP with the run" || no "hidden tmp $sl clean: rc=$rc $(ls -A "$hrun" 2>&1)"
done
# a runtime that does not hide the place keeps TMP there: the same QARGI_RUN_TMP, a runtime with no hidden paths and one that hides another place
mk fakehidother "$(jq --arg h "$HID/other" '.provider = "fakehidother" | .dispatch.hidden_paths = {prefixes: [$h], note: "the sandbox hides another place"}' "$LIB/fakecmd/definition.json")"
for rtn in fakecmd fakehidother; do
  setprov "$rtn"
  out=$(QARGI_RUN_TMP=$T/lnk $DA local prepare --done true --repo "$T/r" --base main --slug "hn$rtn" --scratch "$T/ok" 2>"$T/err"); rc=$?
  hrun=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
  { [ "$rc" = 0 ] && grep -q "^TMP=$HID/qargi-run\.[A-Za-z0-9]\{6\}\$" <<<"$out" && ! grep -q 'qargi: note: TMP is' "$T/err"; } \
    && ok "a runtime ($rtn) that does not hide the place keeps TMP in it, with no line about disk" || no "unhidden tmp $rtn: rc=$rc [$out] $(cat "$T/err")"
  $DA local clean "$hrun" --discard >/dev/null 2>&1
  [ ! -e "$HID/$(basename "$(sed -n '1,/^$/s/^TMP=//p' <<<"$out")")" ] && ok "and clean removes it" || no "unhidden tmp $rtn clean: $(ls -A "$HID")"
done
# Historical records still ask hidden-path questions after a runtime change.
# Current records refuse that drift earlier (prepared_request_cases.py).
setprov fakecmd
eval "$($DA local prepare --repo "$T/r" --base main --slug hd8 --scratch "$HID" --role review | sed '/^$/,$d' | sed 's/^/export /')"; task; old_request
setprov fakehid
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "CONTRACT $RUN/contract lies under $HID" <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } && ok "local run refuses a read-only run in the hidden place (dry run)" || no "hidden ro run, dry: rc=$rc $out"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'Nothing was started' <<<"$out" && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ]; } && ok "and a real one starts nothing" || no "hidden ro run: rc=$rc $out"
setprov fakecmd; eval "$($DA local prepare --done true --repo "$T/r" --base main --slug hd9 --scratch "$HID" | sed '/^$/,$d' | sed 's/^/export /')"; task; old_request
setprov fakehid
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "GIT $RUN/git lies under $HID" <<<"$out" && ! grep -qF "CLONE $RUN" <<<"$out"; } && ok "and a write run there, for what its class does not show" || no "hidden write run: rc=$rc $out"
prep "$T/r" hd10 review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^ARGV=' <<<"$out"; } && ok "a read-only run of the same runtime outside the hidden place goes on" || no "hidden ro outside: rc=$rc $out"
# a TMP that was moved into the hidden place and left as a link is refused for the hidden place it names (it is no longer the directory prepare made either, but the
# refusal that says where the member would not see it comes first, as case 15 of the conformance suite expects); one linked to a place that is not hidden is refused
# as a replaced TMP
setprov fakehidtmp
prep "$T/r" hd11; task; AWAY=$HID/tmp.moved
mv "$TMP" "$AWAY"; ln -s "$AWAY" "$TMP"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "TMP $TMP (its real path $AWAY) lies under $HID" <<<"$out" && ! grep -q '^ARGV=' <<<"$out" && ! grep -q Traceback <<<"$out"; } \
  && ok "hidden paths: a TMP that is a link into the hidden place is refused naming the TMP (dry run)" || no "hidden tmp link, dry: rc=$rc $out"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "TMP $TMP (its real path $AWAY) lies under $HID" <<<"$out" && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ]; } \
  && ok "and a real run starts nothing" || no "hidden tmp link, run: rc=$rc $out"
rm -f "$TMP"; mv "$AWAY" "$TMP"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^ARGV=' <<<"$out"; } && ok "and with the directory back the run goes on" || no "hidden tmp back: rc=$rc $out"
AWAY=$T/tmp.moved.elsewhere; mv "$TMP" "$AWAY"; ln -s "$AWAY" "$TMP"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'a link' <<<"$out" && ! grep -q 'lies under' <<<"$out"; } \
  && ok "a TMP that is a link to a place that is not hidden is refused as a replaced TMP" || no "tmp link elsewhere: rc=$rc $out"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'a link' <<<"$out" && ! grep -q 'lies under' <<<"$out" && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/transcript" ] && ! grep -q Traceback <<<"$out"; } \
  && ok "and a real run with that link starts nothing and records no attempt" || no "tmp link elsewhere, run: rc=$rc $out $(ls "$RUN" "$OUT")"
rm -f "$TMP"; mv "$AWAY" "$TMP"
setprov fakecmd
export QARGI_BWRAP=$T/box/absent

fi

# --- the shipped codex runtime: the argv of each class comes from its data alone (a fake codex on PATH; nothing reaches the vendor) ----------
# (a fixture of the later parts: it runs in every part)
cp "$T/bin/fakellm" "$T/bin/codex"
# a member run of codex needs the members' sign-in (the file the shipped definition links, ~/.codex-members/auth.json: MEM here), and never uses the
# user's own: ~/.codex/auth.json is a decoy with a sentinel that no run may link, write or lock
SECRET=sk-test-$RANDOM$RANDOM-marker; OWNSECRET=owner-own-signin-$RANDOM$RANDOM; MEM=$HOME/.codex-members
mkdir -p "$MEM" "$HOME/.codex"; printf '{"token": "%s"}\n' "$SECRET" > "$MEM/auth.json"
printf '{"token": "%s"}\n' "$OWNSECRET" > "$HOME/.codex/auth.json"
SUM=$(sha256sum < "$MEM/auth.json" | cut -c1-64); OWNSUM=$(sha256sum < "$HOME/.codex/auth.json" | cut -c1-64); MEMREAL=$(realpath "$MEM/auth.json")
if part codex; then
setprov codex; prep "$T/r" cx1; task
out=$($DA local run "$RUN" --dry-run 2>"$T/err"); rc=$?
want=$(jq -nc --arg c "$CLONE" --arg o "$OUT" '["codex","exec","--json","--ephemeral","--ignore-rules","--strict-config","-C",$c,"-m","gpt-6.1-terra","-c","model_reasoning_effort=high","-o","FINAL","--sandbox","workspace-write","--add-dir",$o,"--add-dir",($c + "/.git")]')
{ [ "$rc" = 0 ] && [ "$(arg0 <<<"$out" | finarg)" = "$want" ] && grep -qxF "COMMAND=$(realpath "$HOME/pin/sh")" <<<"$out" && grep -qxF "COMMAND_PREFIX=$(jq -nc --arg s "$(realpath "$HOME/pin/codex")" '[$s]')" <<<"$out" && grep -q '^PROMPT_VIA=stdin$' <<<"$out" && grep -q '^CLASS=write$' <<<"$out"; } \
  && ok "codex, write: codex exec in the clone, the balanced model, the last message to the run's own new file, the workspace-write sandbox with OUT and the clone's .git added" || no "codex write argv: rc=$rc [$(arg0 <<<"$out")] want [$want] $(cat "$T/err")"
# the clone's .git is a writable root of the sandbox: one an earlier run left as a link (to anywhere) refuses the run, so the grant never leaves the run
mv "$CLONE/.git" "$CLONE/.git.real"; ln -s "$CLONE/.git.real" "$CLONE/.git"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "$CLONE/.git ({clone}/.git in dispatch.argv of codex) passes through a link" <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
  && ok "codex: a clone whose .git is a link is refused before the sandbox is told to let the member write it" || no "codex .git link: rc=$rc $out"
rm -f "$CLONE/.git"; mv "$CLONE/.git.real" "$CLONE/.git"
out=$($DA local run "$RUN" --dry-run --model fast --effort max 2>&1); rc=$?
want=$(jq -nc --arg c "$CLONE" --arg o "$OUT" '["codex","exec","--json","--ephemeral","--ignore-rules","--strict-config","-C",$c,"-m","gpt-6-luna","-c","model_reasoning_effort=max","-o","FINAL","--sandbox","workspace-write","--add-dir",$o,"--add-dir",($c + "/.git")]')
{ [ "$rc" = 0 ] && [ "$(arg0 <<<"$out" | finarg)" = "$want" ] && ! grep -q '^NOTE=effort' <<<"$out"; } && ok "codex: a tier is passed as the catalog's id and an effort as -c model_reasoning_effort" || no "codex model and effort: rc=$rc [$(arg0 <<<"$out")] want [$want]"
# codex is pinned in rproj (pin_fake): the run starts the copy of bash and the script that starts the fake, never a codex found on PATH
cxcmd=$($DA local run "$RUN" --dry-run 2>/dev/null | sed -n 's/^COMMAND=//p')
if [ "$cxcmd" = "$(realpath "$HOME/pin/sh")" ]; then out=$($DA local run "$RUN" 2>"$T/err"); rc=$?; else rc=x; out="the run would start $cxcmd, not the pinned copy: the real run is not made"; : > "$T/err"; fi
{ [ "$rc" = 0 ] && grep -q '^ARG\[--sandbox\]$' "$OUT/transcript" && grep -q '^ARG\[workspace-write\]$' "$OUT/transcript" \
  && sed -n '/^STDIN-BEGIN/,/^STDIN-END/p' "$OUT/transcript" | grep -q 'TASK: change the thing'; } && ok "codex: a real run of the fake gets the argv as separate arguments and the prompt on its standard input" || no "codex run: rc=$rc $out $(cat "$T/err")"
{ grep -q '^USAGE=none: no line of the transcript is a usage report' <<<"$out" && [ "$(jq -c .usage.events "$RUN/dispatch.json")" = 0 ]; } \
  && ok "a transcript with no usage event says so (USAGE=none) and records 0 events" || no "usage none: $(grep '^USAGE' <<<"$out") $(jq -c .usage "$RUN/dispatch.json" 2>&1)"
# (a review is prepared with the stand-in box: prepare refuses one it cannot box before the barrier, as prep says)
out=$(QARGI_BWRAP=$T/box/bwrap $DA local prepare --repo "$T/r" --base main --slug cxr0 --scratch "$T" --role review 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^RUN=' <<<"$out" && ! grep -q 'no-barrier' <<<"$out"; } \
  && ok "codex, read-only: its sandbox barrier is dated (partial), so prepare takes the review role with no acceptance" || no "codex ro prepare: rc=$rc $out"
prep "$T/r" cxr review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
want=$(jq -nc --arg c "$CLONE" '["codex","exec","--json","--ephemeral","--ignore-rules","--strict-config","-C",$c,"-m","gpt-6.2-sol","-c","model_reasoning_effort=high","-o","FINAL","--sandbox","read-only"]')
{ [ "$rc" = 0 ] && [ "$(arg0 <<<"$out" | finarg)" = "$want" ] && grep -q '^CLASS=read-only$' <<<"$out" && ! grep -q -e '--add-dir' -e '[.]git' <<<"$(arg0 <<<"$out")" \
  && grep -q '^NOTE=codex has only a partial read-only barrier on local' <<<"$out"; } \
  && ok "codex, read-only: the read-only sandbox, no write group (no writable directory, the clone's .git included) and the partial barrier's note" || no "codex ro argv: rc=$rc [$(arg0 <<<"$out")] want [$want] $out"
# its sandbox hides /dev (here CXHID, the copy's place for it): a review run there would see neither its clone nor its contract, and a build run
# no contract; a run outside whose TMP would lie there (as prepare puts TMP on /dev/shm) has its TMP on disk instead
mkdir -p "$CXHID"
out=$(QARGI_BWRAP=$T/box/bwrap $DA local prepare --repo "$T/r" --base main --slug cxh1 --scratch "$CXHID" --role review 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "this read-only run of codex" <<<"$out" && grep -qF "CLONE $CXHID/qargi.XXXXXX/clone lies under $CXHID" <<<"$out" \
  && grep -q 'mounts a /dev of its own' <<<"$out" && [ -z "$(ls -A "$CXHID")" ]; } \
  && ok "codex: prepare refuses a review run where its sandbox hides the run, and makes nothing" || no "codex hidden ro: rc=$rc $out"
out=$($DA local prepare --done true --repo "$T/r" --base main --slug cxh2 --scratch "$CXHID" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "CONTRACT $CXHID/qargi.XXXXXX/contract" <<<"$out" && ! grep -q '^  CLONE' <<<"$out"; } \
  && ok "codex: and a build run there, whose clone, OUT and TMP the sandbox binds in but whose contract it hides" || no "codex hidden write: rc=$rc $out"
for r in build review; do
  done_arg "$r"
  out=$(QARGI_BWRAP=$T/box/bwrap QARGI_RUN_TMP=$CXHID $DA local prepare ${DONE_ARG[@]+"${DONE_ARG[@]}"} --repo "$T/r" --base main --slug "cxh3$r" --scratch "$T" --role "$r" 2>&1); rc=$?
  { [ "$rc" = 0 ] && grep -q '^TMP=.*/qargi[.][A-Za-z0-9]*/[t]mp$' <<<"$out" && ! grep -q "^TMP=$CXHID" <<<"$out" && grep -qF 'qargi: note: TMP is ' <<<"$out" && grep -qF "the sandbox of codex hides $CXHID from the member" <<<"$out"; } \
    && ok "codex: a $r run whose TMP place is hidden gets its TMP on disk in the run" || no "codex hidden tmp $r: rc=$rc $out"
done
# a copy with the barrier's date removed (in the library, with no record either): the claim counts as none, so the review role needs the acceptance
mk codexundated "$(jq '.provider = "codexundated" | del(.resources.contract_addenda) | .capabilities.read_only_barrier.verified_on = null' "$CX")"
setprov codexundated
out=$(QARGI_BWRAP=$T/box/bwrap $DA local prepare --repo "$T/r" --base main --slug cxu0 --scratch "$T" --role review 2>&1); rc=$?
{ [ "$rc" != 0 ] && grep -q 'qargi provider accept codexundated --surface local --no-barrier --project rproj' <<<"$out"; } \
  && ok "codex undated, read-only: the barrier counts as none and prepare refuses the review role with the accept command" || no "codex undated ro prepare: rc=$rc $out"
jq '.models.accept_no_barrier = {local: {by: "owner", at: "2026-11-11", reason: "test"}}' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
prep "$T/r" cxu review; task
jq 'del(.models.accept_no_barrier)' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 're-prepare' <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
  && ok "and local run refuses it too, once the acceptance it was prepared under is gone" || no "codex undated ro: rc=$rc $out"
jq '.models.accept_no_barrier = {local: {by: "owner", at: "2026-11-11", reason: "test"}}' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
want=$(jq -nc --arg c "$CLONE" '["codex","exec","--json","--ephemeral","--ignore-rules","--strict-config","-C",$c,"-m","gpt-6.2-sol","-c","model_reasoning_effort=high","-o","FINAL","--sandbox","read-only"]')
{ [ "$rc" = 0 ] && [ "$(arg0 <<<"$out" | finarg)" = "$want" ] && grep -q '^CLASS=read-only$' <<<"$out"; } \
  && ok "codex undated, read-only (accepted): the same read-only sandbox" || no "codex undated ro argv: rc=$rc [$(arg0 <<<"$out")] want [$want]"
jq 'del(.models.accept_no_barrier)' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
# copies in the library, attested: with the read-only group the barrier holds (partial, with its note); without it a read-only run is refused
fi
# (a fixture of the codex and report parts: it runs in every part)
mk codexro "$(jq --slurpfile cx "$ROOT/lib/providers/codex.json" '.provider = "codexro" | del(.resources.contract_addenda) |
  .dispatch.home.link = $cx[0].dispatch.home.link' "$CX")"
mk codexnoro "$(jq '.provider = "codexnoro" | del(.resources.contract_addenda) | .dispatch.argv |= map(select((type == "object" and .class == "read-only") | not))' "$CX")"
verify_controls codexro; verify_ro codexnoro
accept_writes codexro codexnoro   # their write runs go on unboxed, as codex's (the box is absent here)
if part codex; then
setprov codexro; prep "$T/r" cxr2 review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(arg0 <<<"$out" | jq -c '.[-2:]')" = '["--sandbox","read-only"]' ] && grep -q '^NOTE=codexro has only a partial read-only barrier on local' <<<"$out"; } \
  && ok "codex attested, read-only: the run goes on with the read-only sandbox and the partial barrier's note" || no "codex ro attested: rc=$rc $out"
setprov codexnoro; prep "$T/r" cxr3 review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'sandbox-args but its dispatch supplies no read-only arguments' <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
  && ok "codex without its read-only sandbox group: a read-only run is refused, even attested" || no "codex ro without group: rc=$rc $out"
prep "$T/r" cxw3; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '"workspace-write"' <<<"$out"; } && ok "and its write run is not affected" || no "codex without group, write: rc=$rc $out"

# --- the run home of codex (dispatch.home): CODEX_HOME is RUN/home/.codex, the members' sign-in (~/.codex-members/auth.json, MEM here) is linked into it
# for the run only; the user's own ~/.codex is never linked, written or locked ---
# The fake codex says where CODEX_HOME is, whether auth.json is a link and the sha256 of what it reads through it (never the content), and
# does what $T/codex-mode says: replace the link by a file, or put a link to the user's ~/.codex in place of the run home.
cat > "$T/bin/codex" <<SH
#!/usr/bin/env bash
echo "CODEX_HOME=\${CODEX_HOME-unset}"
a=\${CODEX_HOME:-/nonexistent}/auth.json
if [ -L "\$a" ]; then echo AUTHLINK=yes; echo "AUTHTARGET=\$(readlink -f "\$a")"; else echo AUTHLINK=no; fi
[ ! -f "\$a" ] || echo "AUTHSUM=\$(sha256sum < "\$a" | cut -c1-64)"
cat > /dev/null
# the events of codex exec --json: two turns report their usage (the second without one count and with a count that is not a number);
# a line that is not JSON and another event's usage are not counted; in the mode unreported, one turn reports two of the five counts; in the mode
# nested, a line of the stream is nested deeper than the JSON parser goes
[ "\$(cat "$T/codex-mode" 2>/dev/null)" != nested ] || { head -c 200000 /dev/zero | tr '\0' '['; echo; }
echo '{"type":"thread.started","thread_id":"t-1"}'
if [ "\$(cat "$T/codex-mode" 2>/dev/null)" = unreported ]; then
  echo '{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":2}}'
else
  echo '{"type":"turn.completed","usage":{"input_tokens":1200,"cached_input_tokens":200,"output_tokens":300,"reasoning_output_tokens":50}}'
  echo 'not a JSON line'
  echo '{"type":"item.completed","usage":{"input_tokens":99999,"output_tokens":99999}}'
  echo '{"type":"turn.completed","usage":{"input_tokens":800,"cached_input_tokens":100,"cache_write_input_tokens":7,"output_tokens":150,"reasoning_output_tokens":true}}'
fi
if [ "\$(cat "$T/codex-mode" 2>/dev/null)" = hold ]; then   # a run that holds its sign-in until $T/hold-go exists
  : > "$T/hold-ready"
  while [ ! -e "$T/hold-go" ]; do sleep 0.1; done
fi
case \$(cat "$T/codex-mode" 2>/dev/null) in
  replace) rm -f "\$a"; echo 'sign-in-written-anew-v2' > "\$a";;
  through) echo 'sign-in-refreshed-in-place' > "\$a";;
  forge) tr=\${CODEX_HOME%/home/.codex}/out/transcript; n=0   # once the runner has written both usage lines, the member rewrites the transcript
         until [ "\$(grep -c turn.completed "\$tr" 2>/dev/null)" = 2 ] || [ \$n -ge 200 ]; do sleep 0.05; n=\$((n + 1)); done
         printf 'rewritten by the member\n' > "\$tr";;
  delete) rm -f "\$a";;
  race) src=\$(readlink "\$a"); rm -f "\$a"; echo 'sign-in-written-anew-v3' > "\$a"; echo 'sign-in-of-the-lead-meanwhile' > "\$src";;
  second) rm -f "\$a"; ln "$T/victim-h" "\$a";;
  swap) src=\$(readlink "\$a"); mv "\$CODEX_HOME" "\$CODEX_HOME.moved"; ln -s "\$(dirname "\$src")" "\$CODEX_HOME";;
esac
exit 0
SH
chmod 755 "$T/bin/codex"
setprov codex; prep "$T/r" hm1; task
rm -f "$MEM/.qargi-run.lock"                                                    # an earlier run left it: a dry run makes none
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^HOME_ENV=CODEX_HOME$' <<<"$out" && grep -q "^HOME_DIR=$RUN/home/.codex\$" <<<"$out" && grep -qxF "HOME_LINKS=auth.json<-$MEMREAL" <<<"$out"; } \
  && ok "codex dry run: the run home is named by CODEX_HOME, and HOME_LINKS names the link and the real file it points at (the members' sign-in)" || no "home dry run: rc=$rc $(grep '^HOME' <<<"$out")"
{ ! grep -q -e "$SECRET" -e "$OWNSECRET" <<<"$out" && ! grep -qF "$HOME/.codex/" <<<"$out" && [ ! -e "$RUN/home/.codex" ] && [ ! -e "$MEM/.qargi-run.lock" ]; } \
  && ok "the dry run prints no content, names nothing of your own ~/.codex, and makes nothing (no home, no lock file)" || no "home dry run printed or made: $(grep -nF -e "$SECRET" -e "$HOME/.codex/" <<<"$out") $(ls -A "$RUN/home" "$MEM")"
out=$($DA local run "$RUN" 2>&1); rc=$?; tr=$OUT/transcript
{ [ "$rc" = 0 ] && grep -q "^CODEX_HOME=$RUN/home/.codex\$" "$tr" && grep -q '^AUTHLINK=yes$' "$tr" && grep -q "^AUTHSUM=$SUM\$" "$tr" \
  && grep -qxF "AUTHTARGET=$MEMREAL" "$tr" && ! grep -qF "$HOME/.codex/" "$tr"; } \
  && ok "a codex run sees CODEX_HOME=RUN/home/.codex with auth.json a link to the members' sign-in, never to ~/.codex" || no "home run: rc=$rc $out $(grep -E '^(CODEX_HOME|AUTH)' "$tr")"
# the usage of the run (dispatch.output.usage): the two turn.completed events are added up, field by field
{ [ "$(jq -cS .usage "$RUN/dispatch.json")" = '{"events":2,"tokens":{"cache_write_input_tokens":7,"cached_input_tokens":300,"input_tokens":2000,"output_tokens":450,"reasoning_output_tokens":50}}' ] \
  && grep -q '^USAGE=input_tokens=2000 cached_input_tokens=300 cache_write_input_tokens=7 output_tokens=450 reasoning_output_tokens=50 (2 events)$' <<<"$out"; } \
  && ok "a codex run records the sum of its two turn.completed usages in dispatch.json and prints it as USAGE=" || no "usage: $(jq -c .usage "$RUN/dispatch.json") $(grep '^USAGE' <<<"$out")"
grep -qxF "MODEL_REPORTED=none (dispatch.output.usage names no model pointer; requested $(jq -r .model "$RUN/dispatch.json"))" <<<"$out" \
  && ok "the shipped codex, whose usage rule names no model pointer, prints MODEL_REPORTED=none with the model asked for" || no "codex MODEL_REPORTED: $(grep '^MODEL' <<<"$out")"
# the same sums in the attempt facts of the lifecycle record, with the launch: the model passed as -m, the effort level, the plan's runtime, and whole seconds
{ [ "$(lcd .usage)" = "$(jq -cS '{cut: false, events: .usage.events, model: null, tokens: .usage.tokens}' "$RUN/dispatch.json")" ] \
  && [ "$(lcd '.launched | del(.model)')" = '{"client":null,"effort":"high","runtime":"codex","usage_model":false,"usage_rule":true}' ] \
  && [ "$(lcd .launched.model)" != null ] && [ "$(lcd .launched.model)" = "$(jq -c .model "$RUN/dispatch.json")" ] \
  && [ "$(lcd .seconds)" = "$(jq '.seconds | floor' "$RUN/dispatch.json")" ] && [ "$(jq 'has("launched") or has("facts") or has("forged")' "$RUN/dispatch.json")" = false ]; } \
  && ok "the lifecycle record holds the same sums, the launch (codex, the -m model, effort high, a usage rule without a model pointer) and the whole seconds; dispatch.json gains nothing" \
  || no "attempt facts: $(lcd) $(jq -c '[.usage, .model, .seconds]' "$RUN/dispatch.json")"
# a count no event reports is not recorded as 0: it is left out of tokens and named in unreported
echo unreported > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -cS .usage "$RUN/dispatch.json")" = '{"events":1,"tokens":{"input_tokens":10,"output_tokens":2},"unreported":["cached_input_tokens","cache_write_input_tokens","reasoning_output_tokens"]}' ] \
  && grep -q '^USAGE=input_tokens=10 output_tokens=2 (1 event; not reported, so not counted: cached_input_tokens,cache_write_input_tokens,reasoning_output_tokens)$' <<<"$out"; } \
  && ok "a usage count no event reports is left out and named, never recorded as 0" || no "usage unreported: rc=$rc $(jq -c .usage "$RUN/dispatch.json") $(grep '^USAGE' <<<"$out")"
[ "$(lcd .usage)" = '{"cut":false,"events":1,"model":null,"tokens":{"input_tokens":10,"output_tokens":2}}' ] \
  && ok "and the lifecycle record leaves it out of the attempt's tokens too" || no "attempt usage unreported: $(lcd .usage)"
# a transcript the member rewrote while it ran: its sums are not the runtime's, so the attempt's usage is unknown (changed); dispatch.json and USAGE= as before
echo forge > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>"$T/err"); rc=$?
{ [ "$rc" = 0 ] && [ "$(lcd .usage)" = '{"unknown":"changed"}' ] && [ "$(cat "$OUT/transcript")" = 'rewritten by the member' ] && grep -q 'changed while the member ran' "$T/err" \
  && [ "$(jq -c .usage "$RUN/dispatch.json")" = '{"events":0,"tokens":{}}' ] && grep -q '^USAGE=none: ' <<<"$out"; } \
  && ok "a transcript changed while the member ran: the attempt's usage is unknown (changed), and the run ends as before" || no "forged usage: rc=$rc $(lcd) $(jq -c .usage "$RUN/dispatch.json") $out $(cat "$T/err")"
# a line of the member's stream nested deeper than the JSON parser goes is passed over, as a line that is not JSON: the runner ends the attempt
# as it ends any run, with the sums of the other lines, and no traceback
echo nested > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>"$T/err"); rc=$?
{ [ "$rc" = 0 ] && grep -q '^\[\[\[\[' "$OUT/transcript" && ! grep -q Traceback "$T/err" && [ "$(jq -r .outcome "$RUN/dispatch.json")" = ok ] \
  && [ "$(jq -cS .usage.tokens "$RUN/dispatch.json")" = '{"cache_write_input_tokens":7,"cached_input_tokens":300,"input_tokens":2000,"output_tokens":450,"reasoning_output_tokens":50}' ] \
  && grep -q '^USAGE=input_tokens=2000 .* (2 events)$' <<<"$out" && [ "$(lcd .outcome)" = '"ok"' ] && [ "$(lcd .usage.events)" = 2 ]; } \
  && ok "a deeply nested line in the transcript: the run ends ok with the sums of the usage lines, in dispatch.json and the lifecycle record" \
  || no "nested transcript: rc=$rc $(lcd) $(jq -c '[.outcome, .usage]' "$RUN/dispatch.json") $out $(head -c 2000 "$T/err")"
rm -f "$T/codex-mode"
{ [ ! -e "$RUN/home/.codex/auth.json" ] && [ ! -L "$RUN/home/.codex/auth.json" ] && [ "$(sha256sum < "$MEM/auth.json" | cut -c1-64)" = "$SUM" ]; } \
  && ok "the link is removed when the run ends, and the user's file is as it was" || no "home link left: $(ls -lA "$RUN/home/.codex")"
{ [ "$(jq -c .home "$RUN/dispatch.json")" = '{"dir":".codex","env":"CODEX_HOME","left":[],"links":["auth.json"],"not_linked":[],"residue":[]}' ] \
  && ! grep -q -e "$SECRET" -e "$MEM" "$RUN/dispatch.json" && ! grep -q "$SECRET" <<<"$out" && ! grep -qF "$MEM" <<<"$out"; } \
  && ok "dispatch.json records the link by name; neither it nor the output holds the content or the source path" || no "home record: $(jq -c .home "$RUN/dispatch.json") $out"
# what the runtime does to the link during the run (a sign-in refreshed) loses nothing: qargi never writes the user's file, and no value reaches an
# output or a record
src_is() { [ "$(cat "$MEM/auth.json")" = "$1" ] && [ "$(stat -c %a "$MEM/auth.json")" = 600 ]; }
noval() { ! grep -q -e "$SECRET" -e 'sign-in-' <<<"$out" && ! grep -q -e "$SECRET" -e 'sign-in-' "$RUN/dispatch.json"; }
reset_src() { printf '{"token": "%s"}\n' "$SECRET" > "$MEM/auth.json"; chmod 600 "$MEM/auth.json"; }
reset_src; HD=$RUN/home/.codex
# an atomic replace (a file of its own renamed over the link), the source unchanged since the start: the source is not written; the runtime's file is
# kept as auth.json.from-run (mode 600), named in HOME_RESIDUE= and home.residue, for the user to reconcile
echo replace > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && src_is "{\"token\": \"$SECRET\"}" && [ ! -e "$HD/auth.json" ] && [ ! -L "$HD/auth.json" ] && [ "$(cat "$HD/auth.json.from-run")" = sign-in-written-anew-v2 ] \
  && [ "$(stat -c %a "$HD/auth.json.from-run")" = 600 ] \
  && grep -qF "auth.json in the run home was replaced during the run by a file of its own (a sign-in written anew, or the member's); qargi never writes it to your file. It is kept as $HD/auth.json.from-run (mode 600); your file is unchanged since the run started" <<<"$out" \
  && grep -qxF "HOME_RESIDUE=$HD/auth.json.from-run (the runtime replaced the link with a file of its own; qargi did not write it to your file: compare it with yours and reconcile it yourself)" <<<"$out" \
  && [ "$(jq -c .home.residue "$RUN/dispatch.json")" = '["auth.json.from-run"]' ] && [ -z "$(find "$MEM" -name '.auth.json.qargi-*')" ] && noval; } \
  && ok "atomic replace: the user's file is not written, the runtime's file is kept as auth.json.from-run (mode 600), named in the output and dispatch.json, no value" || no "home replaced: rc=$rc $out $(ls -lA "$HD" "$MEM")"
# the same again: the kept file of the earlier run is replaced by this run's, and the note says so
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(cat "$HD/auth.json.from-run")" = sign-in-written-anew-v2 ] && grep -qF "(mode 600), in place of the one an earlier run kept there; your file is unchanged" <<<"$out" \
  && src_is "{\"token\": \"$SECRET\"}"; } && ok "a second replace keeps the newer file in place of the earlier run's, and says so" || no "home replaced twice: rc=$rc $out"
rm -f "$HD/auth.json.from-run"
# written through the link: the source keeps it, the link goes, a note says the source changed
reset_src; echo through > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(cat "$MEM/auth.json")" = sign-in-refreshed-in-place ] && [ ! -L "$HD/auth.json" ] && [ ! -e "$HD/auth.json" ] \
  && grep -q 'the source of auth.json changed during the run (written through the link' <<<"$out" && noval; } \
  && ok "write-through: the source keeps what the runtime wrote through the link, the link is removed, with a note" || no "home through: rc=$rc $out"
# deleted: the source is untouched, a note says so
reset_src; echo delete > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && src_is "{\"token\": \"$SECRET\"}" && grep -q 'auth.json was removed from the run home during the run (by the runtime or the member); its source is untouched' <<<"$out"; } \
  && ok "deleted: the source is untouched, with a note" || no "home delete: rc=$rc $out"
# the source changes after the member started and after the link was replaced (you, another run or a session signed in again meanwhile): the newer
# sign-in stays in your file and the runtime's is kept as auth.json.from-run (mode 600)
reset_src; echo race > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(cat "$MEM/auth.json")" = sign-in-of-the-lead-meanwhile ] && [ "$(cat "$HD/auth.json.from-run")" = sign-in-written-anew-v3 ] \
  && [ "$(stat -c %a "$HD/auth.json.from-run")" = 600 ] && [ ! -e "$HD/auth.json" ] \
  && grep -qF "It is kept as $HD/auth.json.from-run (mode 600); your file changed since the run started (another sign-in, another run, or another program): keep yours" <<<"$out" && noval \
  && [ "$(jq -r '.home.left[0] | test("kept as")' "$RUN/dispatch.json")" = true ] && [ "$(jq -c .home.residue "$RUN/dispatch.json")" = '["auth.json.from-run"]' ]; } \
  && ok "replace, then the source changes: the newer sign-in stays in your file, the runtime's file is kept as auth.json.from-run (mode 600) and said" || no "home race: rc=$rc $out $(ls -lA "$HD")"
out=$($DA local list 2>&1)
grep -qF "  residue: $HD/auth.json.from-run (a file the runtime wrote in place of the link, which qargi never writes to your file: compare it with yours and reconcile it yourself)" <<<"$out" \
  && ok "local list names the kept file" || no "list kept: $out"
# the window a write-back would have had: the source is written by another program while the run's end looks at the replaced file (the digest is
# taken in the middle of it); the source keeps the newer sign-in, the replacement is kept, nothing of the source is written by qargi
rm -f "$HD/auth.json.from-run"; reset_src; printf 'sign-in-written-anew-v4\n' > "$HD/auth.json"
got=$(python3 -I - "$RUN" "$MEM/auth.json" <<'PY' 2>&1
import os, sys
sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import local_run as L
run, src = sys.argv[1], sys.argv[2]
home = {"path": os.path.join(run, "home", ".codex"), "dir": ".codex", "links": [("auth.json", src)], "residue": []}
home["start"] = {"auth.json": (os.path.realpath(src), L.digest_of(src))}
real_digest = L.digest_of
def digest_then_write(path):
    d = real_digest(path)
    with open(src, "w") as f:
        f.write("sign-in-newer-elsewhere\n")
    return d
L.digest_of = digest_then_write
notes = L.clear_home(run, home, ["auth.json"])
print(home["residue"], "kept as" in notes[0], "unchanged" in notes[0])
PY
)
{ [ "$got" = "['auth.json.from-run'] True True" ] && [ "$(cat "$MEM/auth.json")" = sign-in-newer-elsewhere ] && [ "$(cat "$HD/auth.json.from-run")" = sign-in-written-anew-v4 ] \
  && [ -z "$(find "$MEM" -name '.auth.json.qargi-*')" ]; } \
  && ok "a source written after the end of the run compared it: the newer sign-in is not lost, the replacement is kept as residue" || no "home late race: $got $(ls -lA "$HD")"
rm -f "$HD/auth.json.from-run"
# a second name of another file in place of the link: the name is removed, the file and the source untouched
reset_src; echo precious > "$T/victim-h"; echo second > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(cat "$T/victim-h")" = precious ] && [ "$(stat -c %h "$T/victim-h")" = 1 ] && src_is "{\"token\": \"$SECRET\"}" && [ ! -e "$HD/auth.json" ] \
  && grep -q 'replaced during the run by a second name of another file; the name is removed' <<<"$out"; } \
  && ok "a second name of another file in place of the link: the name is removed, nothing is kept or written" || no "home second: rc=$rc $out"
rm -f "$T/victim-h"; reset_src
# a CODEX_HOME of yours that is another directory: said, the value never printed
out=$(CODEX_HOME=$T/my-codex-home $DA local run "$RUN" --dry-run 2>&1)
{ grep -q '^NOTE=CODEX_HOME is set in your environment to another directory than the one the run home.s links come from (~/.codex-members): the run links ~/.codex-members/auth.json from there' <<<"$out" \
  && ! grep -q 'my-codex-home' <<<"$out"; } && ok "a CODEX_HOME of yours elsewhere is a note, without its value" || no "codex home note: $out"
out=$(CODEX_HOME=$MEM $DA local run "$RUN" --dry-run 2>&1)
! grep -q '^NOTE=CODEX_HOME is set' <<<"$out" && ok "a CODEX_HOME that is ~/.codex-members is no note" || no "codex home same: $out"
out=$(CODEX_HOME=$HOME/.codex $DA local run "$RUN" --dry-run 2>&1)
{ grep -q '^NOTE=CODEX_HOME is set in your environment to another directory' <<<"$out" && ! grep -qF "$OWNSECRET" <<<"$out"; } \
  && ok "a CODEX_HOME that is your own ~/.codex is a note: the run still links the members' sign-in, never that one" || no "codex home own: $out"
# a member puts a link to the directory of the sign-in in place of the run home and moves the run home: the end of the run removes nothing through the
# link, and finds the link it made where the run home was moved, under RUN/home
echo swap > "$T/codex-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(sha256sum < "$MEM/auth.json" | cut -c1-64)" = "$SUM" ] && grep -q 'not the directory the run made (a link the member put there, left in place and not followed)' <<<"$out" \
  && grep -qF "the link qargi made was found under $RUN/home and removed: $RUN/home/.codex.moved/auth.json" <<<"$out" && [ ! -L "$RUN/home/.codex.moved/auth.json" ]; } \
  && ok "a run home replaced by a link to the user's directory: nothing is removed through it, the user's file stays, the moved link is found and removed" || no "home swap: rc=$rc $out; source $(ls -l "$MEM" 2>&1)"
rm -f "$RUN/home/.codex"; rm -rf "$RUN/home/.codex.moved"; rm -f "$T/codex-mode"
# what a member left in the run directory before the run: a link in place of the run home is not followed, a file in place of the link is not replaced
mkdir -p "$T/elsewhere"; ln -s "$T/elsewhere" "$RUN/home/.codex"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'not a plain directory of the run' <<<"$out" && [ -z "$(ls -A "$T/elsewhere")" ] && ! grep -q Traceback <<<"$out"; } \
  && ok "a run home that is a link is refused, nothing is made where it points" || no "home planted link: rc=$rc $out $(ls -A "$T/elsewhere")"
rm -f "$RUN/home/.codex"; mkdir -p "$RUN/home/.codex"; echo planted > "$RUN/home/.codex/auth.json"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'is not a link qargi made' <<<"$out" && [ "$(cat "$RUN/home/.codex/auth.json")" = planted ]; } \
  && ok "a file in place of the link is refused and left alone" || no "home planted file: rc=$rc $out"
rm -f "$RUN/home/.codex/auth.json"
# the source of the members' sign-in: a link into a credential store is refused (the message names no path); the refusals of a source that is
# missing, not a regular file or inside ~/.codex are tested below, with prepare
mv "$MEM/auth.json" "$MEM/auth.keep"
mkdir -p "$HOME/.ssh"; echo key > "$HOME/.ssh/id_test"; ln -s "$HOME/.ssh/id_test" "$MEM/auth.json"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q "the source of 'auth.json' is refused: it resolves into qargi's own directories or a credential store" <<<"$out" && ! grep -qF "$HOME" <<<"$out" && [ ! -e "$RUN/home/.codex/auth.json" ]; } \
  && ok "a source that is a link into the user's ssh keys is refused, without naming where it resolves" || no "home source into .ssh: rc=$rc $out"
rm -f "$MEM/auth.json"; rm -rf "$HOME/.ssh"; mv "$MEM/auth.keep" "$MEM/auth.json"
# a definition whose run home breaks a rule is refused before anything runs (the rules are provider.home_problems, tested in test_provider.py)
mk codexbad "$(jq '.provider = "codexbad" | del(.resources.contract_addenda) | .dispatch.home.link[0].from = "~/.ssh/id_ed25519"' "$CX")"
accept_writes codexbad; setprov codexbad; prep "$T/r" hm2; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q "never linked into a run: the user's ssh keys" <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } && ok "a run home that links an ssh key is refused" || no "home bad definition: rc=$rc $out"

# --- the members' sign-in (the link source of dispatch.home): a member run never uses, writes through or locks the user's own ~/.codex. ---
# The source is refused (exit 2) by local prepare, before it makes anything, and by local run, before it starts anything, when it does not exist,
# is not a regular file, or resolves inside ~/.codex; each message names the path and the one-line login that makes it.
LOGIN='  mkdir -p ~/.codex-members && chmod 700 ~/.codex-members && CODEX_HOME=~/.codex-members codex login'; DECL=\~/.codex-members/auth.json; SRN=0
nmade() { ls -d "$T"/qargi* 2>/dev/null | wc -l; }
setprov codex; prep "$T/r" sr0; task; SR=$RUN
refused() { # LABEL EXPECTED-TEXT: prepare and run (a dry run and a real one) refuse, name the path and the login, and make or start nothing
  local n0 out rc; n0=$(nmade); SRN=$((SRN + 1))
  out=$($DA local prepare --done true --repo "$T/r" --base main --slug "sr$SRN" --scratch "$T" 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -qF "$2" <<<"$out" && grep -qF "$DECL" <<<"$out" && grep -qxF "$LOGIN" <<<"$out" && [ "$(nmade)" = "$n0" ] && ! grep -q Traceback <<<"$out"; } \
    && ok "$1: local prepare refuses (exit 2), names ~/.codex-members/auth.json and the login, and makes nothing" || no "$1 prepare: rc=$rc $out"
  out=$($DA local run "$SR" --dry-run 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -qF "$2" <<<"$out" && grep -qxF "$LOGIN" <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
    && ok "$1: a dry run refuses the same way" || no "$1 dry run: rc=$rc $out"
  out=$($DA local run "$SR" 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -qF "$2" <<<"$out" && grep -qxF "$LOGIN" <<<"$out" && [ ! -e "$SR/out/transcript" ] && [ ! -e "$SR/home/.codex" ] && [ ! -e "$HOME/.codex/.qargi-run.lock" ]; } \
    && ok "$1: local run refuses (exit 2): no member started, no run home, no lock in ~/.codex" || no "$1 run: rc=$rc $out $(ls -A "$SR/out" "$SR/home")"
}
mv "$MEM/auth.json" "$MEM/auth.keep"
refused "a missing sign-in" "does not exist"
ln -s "$MEM/nowhere.json" "$MEM/auth.json"
refused "a dangling link as the sign-in" "does not exist"
rm -f "$MEM/auth.json"; mkdir "$MEM/auth.json"
refused "a directory as the sign-in" "is not a regular file"
rmdir "$MEM/auth.json"; ln -s "$HOME/.codex/auth.json" "$MEM/auth.json"
refused "a sign-in that is a link into ~/.codex" "resolves inside ~/.codex"
rm -f "$MEM/auth.json"; mv "$MEM" "$MEM.keep"; ln -s "$HOME/.codex" "$MEM"
refused "a members' directory that is ~/.codex" "resolves inside ~/.codex"
rm -f "$MEM"; mv "$MEM.keep" "$MEM"; mv "$MEM/auth.keep" "$MEM/auth.json"
{ [ "$(sha256sum < "$HOME/.codex/auth.json" | cut -c1-64)" = "$OWNSUM" ] && [ "$(ls -A "$HOME/.codex")" = auth.json ]; } \
  && ok "the user's own ~/.codex is as it was after the refusals: the file unchanged, nothing added (no lock file)" || no "own codex touched: $(ls -lA "$HOME/.codex")"
out=$($DA local prepare --done true --repo "$T/r" --base main --slug srok --scratch "$T" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^RUN=' <<<"$out"; } && ok "with the members' sign-in in place, prepare is as before" || no "prepare with the sign-in: rc=$rc $out"

# the user's own sign-in is never linked, written or changed by a run, whatever the runtime does to its link: its sha256 before and after
reset_src; echo through > "$T/codex-mode"
out=$($DA local run "$SR" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(cat "$MEM/auth.json")" = sign-in-refreshed-in-place ] && [ "$(sha256sum < "$HOME/.codex/auth.json" | cut -c1-64)" = "$OWNSUM" ] \
  && grep -qxF "AUTHTARGET=$MEMREAL" "$SR/out/transcript" && ! grep -q "$OWNSECRET" "$SR/out/transcript" "$SR/dispatch.json" && ! grep -q "$OWNSECRET" <<<"$out" && [ "$(ls -A "$HOME/.codex")" = auth.json ]; } \
  && ok "a run that writes through the link changes the members' sign-in only: the sha256 of ~/.codex/auth.json is the same before and after, and it was never linked" \
  || no "own sign-in after a write-through run: rc=$rc $out"
rm -f "$T/codex-mode"; reset_src

# the lock: the runs that share a sign-in run one at a time. One holds its member ($T/codex-mode hold, until $T/hold-go exists); the second says it
# waits and starts no member until the first has ended.
LOCKF=$MEM/.qargi-run.lock
rm -f "$T/hold-go" "$T/hold-ready"; echo hold > "$T/codex-mode"
prep "$T/r" lk1; task; LK1=$RUN; prep "$T/r" lk2; task; LK2=$RUN; prep "$T/r" lk3; task; LK3=$RUN
( $DA local run "$LK1" > "$T/lk1.out" 2>&1; echo $? > "$T/lk1.rc" ) &
wait_until '[ -e "$T/hold-ready" ]' 30
{ [ -e "$T/hold-ready" ] && [ "$(stat -c %a "$LOCKF")" = 600 ] && ! flock -n "$LOCKF" true && [ ! -e "$HOME/.codex/.qargi-run.lock" ]; } \
  && ok "a codex run holds an exclusive lock on .qargi-run.lock beside the members' sign-in (mode 600) for as long as it runs, and none in ~/.codex" || no "lock held: $(ls -lA "$MEM") $(cat "$T/lk1.out")"
( $DA local run "$LK2" > "$T/lk2.out" 2>&1; echo $? > "$T/lk2.rc" ) &
wait_until 'grep -q "waiting for it to end" "$T/lk2.out"' 30
# hermetic: allow sleep (a negative check: what follows asserts that nothing has started, so there is no event to poll for, only a moment to let a wrongly started member show)
sleep 1
{ grep -qxF 'qargi: note: another codex member run holds the lock ~/.codex-members/.qargi-run.lock (one run at a time per sign-in); waiting for it to end' "$T/lk2.out" \
  && [ ! -s "$T/lk2.rc" ] && [ ! -e "$LK2/out/transcript" ] && [ ! -e "$LK2/home/.codex/auth.json" ] && [ "$(jq -r .outcome "$LK2/dispatch.json")" = running ] \
  && ! grep -v '^qargi: note: the run starts .*, pinned for codex by ' "$T/lk2.out" | grep -qF "$HOME"; } \
  && ok "a second run waits with a printed notice: its member is not started and its run home holds no link while the first runs" || no "second run waits: $(cat "$T/lk2.out") $(ls -A "$LK2/out" "$LK2/home")"
# a signal ends the wait: the run is interrupted, holds nothing, and the first run goes on
( $DA local run "$LK3" > "$T/lk3.out" 2>&1; echo $? > "$T/lk3.rc" ) &
wait_until 'grep -q "waiting for it to end" "$T/lk3.out"' 30
kill -TERM "$(jq -r .runner "$LK3/dispatch.json")"; wait_until '[ -s "$T/lk3.rc" ]' 30
{ [ "$(cat "$T/lk3.rc")" = 143 ] && grep -q '^OUTCOME=interrupted' "$T/lk3.out" && [ ! -e "$LK3/out/transcript" ] && [ ! -s "$T/lk1.rc" ] && ! flock -n "$LOCKF" true; } \
  && ok "SIGTERM while waiting for the lock ends that run as interrupted (no member started); the run that holds the lock is not disturbed" || no "interrupt while waiting: rc=$(cat "$T/lk3.rc") $(cat "$T/lk3.out")"
: > "$T/hold-go"
wait_until '[ -s "$T/lk1.rc" ] && [ -s "$T/lk2.rc" ]' 60; wait
{ [ "$(cat "$T/lk1.rc")" = 0 ] && [ "$(cat "$T/lk2.rc")" = 0 ] && [ -s "$LK2/out/transcript" ] && grep -q '^AUTHLINK=yes$' "$LK2/out/transcript" \
  && grep -qxF 'qargi: note: the lock ~/.codex-members/.qargi-run.lock is free; the run starts' "$T/lk2.out" && grep -q '^OUTCOME=ok' "$T/lk2.out" && flock -n "$LOCKF" true \
  && [ "$(sha256sum < "$HOME/.codex/auth.json" | cut -c1-64)" = "$OWNSUM" ]; } \
  && ok "when the first run ends the second starts and ends ok, the lock is free again, and ~/.codex is untouched" || no "second run after the first: $(cat "$T/lk1.rc" "$T/lk2.rc") $(cat "$T/lk2.out")"
rm -f "$T/codex-mode" "$T/hold-go" "$T/hold-ready" "$T/lk1.rc" "$T/lk2.rc" "$T/lk3.rc"
# a directory that cannot be written: the lock cannot be made, so the run is refused with the reason, never started without it
if [ "$(id -u)" != 0 ]; then
  rm -f "$LOCKF"; chmod 500 "$MEM"; prep "$T/r" lk4; task
  out=$($DA local run "$RUN" 2>&1); rc=$?
  chmod 700 "$MEM"
  { [ "$rc" = 2 ] && grep -qF 'codex member runs that share the sign-in run one at a time and an unlocked run is never started: the lock file ~/.codex-members/.qargi-run.lock cannot be made or opened (Permission denied)' <<<"$out" \
    && [ ! -e "$OUT/transcript" ] && [ "$(jq -r .outcome "$RUN/dispatch.json")" = refused ] && [ ! -e "$LOCKF" ] && [ ! -e "$RUN/home/.codex/auth.json" ]; } \
    && ok "a members' directory that cannot be written: the run is refused (exit 2) with the reason, and no member is started without the lock" || no "lock not writable: rc=$rc $out"
else ok "a members' directory that cannot be written: skipped (running as root, a mode does not refuse the write)"; fi
# the sign-in is checked again when the lock is taken: a run waits for the lock without a bound, and the file at the declared path can be swapped in that
# time for a link into the user's own ~/.codex. The run that waited is refused (exit 2), starts no member, links nothing and writes nothing there.
rm -f "$T/hold-go" "$T/hold-ready" "$T/sw1.rc" "$T/sw2.rc"; echo hold > "$T/codex-mode"
prep "$T/r" sw1; task; SW1=$RUN; prep "$T/r" sw2; task; SW2=$RUN
( $DA local run "$SW1" > "$T/sw1.out" 2>&1; echo $? > "$T/sw1.rc" ) &
wait_until '[ -e "$T/hold-ready" ]' 30
( $DA local run "$SW2" > "$T/sw2.out" 2>&1; echo $? > "$T/sw2.rc" ) &
wait_until 'grep -q "waiting for it to end" "$T/sw2.out"' 30
mv "$MEM/auth.json" "$MEM/auth.orig"; ln -s "$HOME/.codex/auth.json" "$MEM/auth.json"
: > "$T/hold-go"
wait_until '[ -s "$T/sw1.rc" ] && [ -s "$T/sw2.rc" ]' 60; wait
rm -f "$MEM/auth.json"; mv "$MEM/auth.orig" "$MEM/auth.json"; rm -f "$T/codex-mode" "$T/hold-go" "$T/hold-ready"
{ [ "$(cat "$T/sw2.rc")" = 2 ] && grep -q 'resolves inside ~/.codex' "$T/sw2.out" && grep -qxF "$LOGIN" "$T/sw2.out" && [ ! -e "$SW2/out/transcript" ] \
  && [ ! -e "$SW2/home/.codex/auth.json" ] && [ "$(jq -r .outcome "$SW2/dispatch.json")" = refused ] && ! grep -q "$OWNSECRET" "$T/sw2.out" \
  && [ "$(sha256sum < "$HOME/.codex/auth.json" | cut -c1-64)" = "$OWNSUM" ] && [ "$(ls -A "$HOME/.codex")" = auth.json ]; } \
  && ok "a sign-in swapped for a link into ~/.codex while the run waited for the lock: the run is refused (exit 2) when it holds it, nothing is linked or started, ~/.codex is as it was" \
  || no "swap during the lock wait: rc=$(cat "$T/sw2.rc") $(cat "$T/sw2.out") $(ls -lA "$HOME/.codex" "$SW2/home" 2>&1)"
# the same swap to a file of the members' directory that is another file: the run is refused, not linked to a file it did not check
rm -f "$T/hold-go" "$T/hold-ready" "$T/sw1.rc" "$T/sw2.rc"; echo hold > "$T/codex-mode"
prep "$T/r" sw3; task; SW3=$RUN; prep "$T/r" sw4; task; SW4=$RUN
( $DA local run "$SW3" > "$T/sw3.out" 2>&1; echo $? > "$T/sw1.rc" ) &
wait_until '[ -e "$T/hold-ready" ]' 30
( $DA local run "$SW4" > "$T/sw4.out" 2>&1; echo $? > "$T/sw2.rc" ) &
wait_until 'grep -q "waiting for it to end" "$T/sw4.out"' 30
printf '{"token": "other"}\n' > "$MEM/other.json"; mv "$MEM/auth.json" "$MEM/auth.orig"; ln -s "$MEM/other.json" "$MEM/auth.json"
: > "$T/hold-go"
wait_until '[ -s "$T/sw1.rc" ] && [ -s "$T/sw2.rc" ]' 60; wait
rm -f "$MEM/auth.json" "$MEM/other.json"; mv "$MEM/auth.orig" "$MEM/auth.json"; rm -f "$T/codex-mode" "$T/hold-go" "$T/hold-ready" "$T/sw1.rc" "$T/sw2.rc"
{ [ "$(cat "$T/sw4.out" | grep -c 'resolves elsewhere than when the run was planned')" = 1 ] && [ ! -e "$SW4/out/transcript" ] && [ ! -e "$SW4/home/.codex/auth.json" ] \
  && grep -qF "$DECL" "$T/sw4.out" && ! grep -qF "$MEM/other.json" "$T/sw4.out"; } \
  && ok "a sign-in that came to resolve elsewhere while the run waited: refused (nothing linked), the message names the declared path only" || no "swap to another file: $(cat "$T/sw4.out")"

# --- the configuration file of a codex run (dispatch.run_config): CODEX_HOME/config.toml in the run home, with the baseline of the definition in every
# run and, for the run's role (the lead's registry) and class, the tools a member may call in each server's enabled_tools. The dry run names the file,
# the tools and the baseline. A run with no MCP server and a run with one get the same settings.
tomljson() { python3 -I -c 'import json, sys, tomllib; print(json.dumps(tomllib.load(open(sys.argv[1], "rb")), sort_keys=True))' "$1"; }
BASE=$(jq -cS .dispatch.run_config.baseline "$ROOT/lib/providers/codex.json")
settings() { tomljson "$1" | jq -cS 'del(.mcp_servers)'; }     # what the file sets besides the MCP servers
setprov codex; prep "$T/r" mc1; task
CFG=$RUN/home/.codex/config.toml
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^RUN_CONFIG=$CFG\$" <<<"$out" && grep -q '^RUN_CONFIG_TOOLS=$' <<<"$out" && [ "$(sed -n 's/^RUN_CONFIG_BASELINE=//p' <<<"$out" | jq -cS .)" = "$BASE" ]; } \
  && ok "codex with no tool pack: the dry run names CODEX_HOME/config.toml, no tool, and the baseline" || no "no mcp dry: rc=$rc $(grep '^RUN_CONFIG' <<<"$out")"
mkdir -p "$RUN/home/.codex"; printf '[mcp_servers.left]\nurl = "https://left.example.net"\n[projects."/x"]\ntrust_level = "trusted"\n' > "$CFG"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(tomljson "$CFG" | jq -cS .)" = "$BASE" ] && [ "$(stat -c %a "$CFG")" = 600 ] \
  && [ "$(jq -cS .run_config "$RUN/dispatch.json")" = "$(jq -ncS --arg f "$CFG" --argjson b "$BASE" '{file:$f,role:"build",tools:[],baseline:$b}')" ]; } \
  && ok "and the run writes the baseline alone over what an earlier run or a member left there (no server, no trust entry)" || no "no mcp run: rc=$rc $out $(cat "$CFG")"
[ "$(jq -cS .catalog_settings "$RUN/dispatch.json")" = '{"compress_skill_paths":"unset","omit_skill_descriptions":"unset"}' ] \
  && ok "the shipped codex's run sets neither catalog feature: both are recorded unset" || no "codex catalog_settings: $(jq -c .catalog_settings "$RUN/dispatch.json")"
NOMCP=$(settings "$CFG")
jq -e '.approval_policy == "never" and .sandbox_workspace_write.network_access == false and .sandbox_workspace_write.exclude_slash_tmp == true
  and .web_search == "disabled" and .features.hooks == false and .features.apps == false and .features.plugins == false and .skills.bundled.enabled == false
  and (has("projects") | not)' <<<"$NOMCP" >/dev/null \
  && ok "the baseline: no approval asked, no shell network, no slash-tmp, no hosted search, hooks, apps, plugins or bundled skills, no trust entry" || no "baseline keys: $NOMCP"
printf '%s' '{"name":"cx","url":"https://mcp.example.net/cx-endpoint","vault_ids":["vlt_runtest"],"write_ok":true,"tools":{"platform.list_items":"always_allow","getStatus":"always_allow","repo/push":"auto","issue-close":"always_ask"}}' > "$T/cx.json"
# the server's tool listing the pack is approved with: an unattended tool of a pack whose origin is not created needs one, and only it makes a declared read
printf '%s' '{"tools":[{"name":"platform.list_items","annotations":{"readOnlyHint":true}},{"name":"getStatus","annotations":{"readOnlyHint":true}},{"name":"repo/push"},{"name":"issue-close"}]}' > "$T/cx.list.json"
ctok=$($DA tool import "$T/cx.json" --compatible any --tool-list "$T/cx.list.json" | tok_of)
$DA tool import "$T/cx.json" --compatible any --tool-list "$T/cx.list.json" --plan "$ctok" --approved test >/dev/null || no "import cx"
$DA tool link cx --scope project --project rproj >/dev/null || no "link cx"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^RUN_CONFIG=$CFG\$" <<<"$out" && grep -q '^RUN_CONFIG_TOOLS=mcp__cx__getStatus,mcp__cx__platform_list_items,mcp__cx__repo_push$' <<<"$out" \
  && ! grep -q -e 'cx-endpoint' -e 'vlt_runtest' <<<"$out" && [ "$(arg0 <<<"$out" | jq -c 'map(select(test("config[.]toml") or . == "-p")) | length')" = 0 ]; } \
  && ok "codex, write: the dry run names CODEX_HOME/config.toml and the tools a member may call (not the always_ask one), never the server's address" || no "mcp dry: rc=$rc $out"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
want='{"cx":{"enabled_tools":["getStatus","platform.list_items","repo/push"],"url":"https://mcp.example.net/cx-endpoint"}}'
{ [ "$rc" = 0 ] && [ "$(tomljson "$CFG" | jq -cS .mcp_servers)" = "$want" ] && [ "$(stat -c %a "$CFG")" = 600 ] && grep -q "^CODEX_HOME=$RUN/home/.codex\$" "$OUT/transcript" \
  && [ "$(jq -cS 'del(.baseline)' <<<"$(jq -c .run_config "$RUN/dispatch.json")")" = "$(jq -ncS --arg f "$CFG" '{file:$f,role:"build",tools:["mcp__cx__getStatus","mcp__cx__platform_list_items","mcp__cx__repo_push"]}')" ] \
  && ! grep -q 'cx-endpoint' "$RUN/dispatch.json"; } \
  && ok "codex, write: the run's CODEX_HOME/config.toml lists the role's tools in enabled_tools, mode 600; dispatch.json records the names only" || no "mcp run: rc=$rc $out; $(cat "$CFG" 2>&1); $(jq -c .run_config "$RUN/dispatch.json")"
[ "$(settings "$CFG")" = "$NOMCP" ] && ok "a run with an MCP server gets the same settings, key for key, as the run with none" || no "settings differ with mcp: $(settings "$CFG") vs $NOMCP"
# the raw tool names stay raw in enabled_tools (a dot, a slash, a hyphen); the names the model is given are the mcp__ form of resources.mcp.permission_rule
{ tomljson "$CFG" | jq -e '.mcp_servers.cx.enabled_tools | index("platform.list_items") and index("repo/push")' >/dev/null \
  && ! tomljson "$CFG" | grep -q 'mcp__' && [ "$(jq -c .run_config.tools "$RUN/dispatch.json")" = '["mcp__cx__getStatus","mcp__cx__platform_list_items","mcp__cx__repo_push"]' ]; } \
  && ok "enabled_tools holds the server's own names; dispatch.json the mcp__ names, with every other character written as _" || no "raw vs native names: $(cat "$CFG")"
# a link a member put in place of the file is replaced, not written through
echo precious > "$T/victim2"; rm -f "$CFG"; ln -s "$T/victim2" "$CFG"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(cat "$T/victim2")" = precious ] && [ ! -L "$CFG" ] && [ "$(tomljson "$CFG" | jq -cS .mcp_servers)" = "$want" ]; } \
  && ok "a link in place of the run's MCP file is replaced by the file, and what it pointed to is untouched" || no "mcp planted link: rc=$rc $out; victim=$(cat "$T/victim2")"
# the read-only class: the declared reads only
cp "$CX" "$T/plain.json"
jq --slurpfile cx "$ROOT/lib/providers/codex.json" '.dispatch.home.link = $cx[0].dispatch.home.link' "$T/plain.json" > "$CX"
python3 "$ROOT/tests/dummy_signin.py" > "$MEM/auth.json"
jq '.models.accept_no_barrier = {local: {by: "owner", at: "2026-11-11", reason: "test"}}' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
prep "$T/r" mc2 review; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^RUN_CONFIG_TOOLS=mcp__cx__getStatus,mcp__cx__platform_list_items$' <<<"$out"; } \
  && ok "codex, read-only: the run's MCP file lists only the declared reads (no auto tool, no write-like one)" || no "mcp ro dry: rc=$rc $(grep '^RUN_CONFIG' <<<"$out")"
out=$(PATH=$HOME/review:$PATH QARGI_BWRAP=$T/box/bwrap $DA local run "$RUN" 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(tomljson "$RUN/home/.codex/config.toml" | jq -c '.mcp_servers.cx.enabled_tools')" = '["getStatus","platform.list_items"]' ] \
  && [ "$(settings "$RUN/home/.codex/config.toml")" = "$NOMCP" ] \
  && ok "and the file the read-only run gets holds just those, with the same settings as a write run" || no "mcp ro run: rc=$rc $out"
mv "$T/plain.json" "$CX"
# the role is the lead's registry's, never the run's own ability file
prep "$T/r" mc3 review; task; echo build > "$RUN/ability"
out=$($DA local run "$RUN" --dry-run 2>&1)
grep -q '^RUN_CONFIG_TOOLS=mcp__cx__getStatus,mcp__cx__platform_list_items$' <<<"$out" && ok "an ability file rewritten in the run directory does not change the tools of the run" || no "mcp role source: $(grep '^RUN_CONFIG' <<<"$out")"
jq 'del(.models.accept_no_barrier)' "$T/c/projects/rproj.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/rproj.json"
# --- default-off managed delivery: the lead's skills, linked where a Codex lead session finds them (~/.codex/skills, ~/.agents/skills, and
# untracked in the lead's checkout under .agents/skills), are in none of the places Codex reads skills from in a run (CODEX_HOME/skills, HOME/.agents/skills,
# the clone's .agents/skills), and the run's configuration turns the bundled skills off. The fake codex lists every skill it could load.
# (codex is pinned in rproj to a script that hands over to $T/bin/codex: the fake below takes its place for this run, and the fake before comes back after)
mkdir -p "$T/skillbin" "$HOME/.codex/skills" "$HOME/.agents/skills" "$T/r/.agents/skills"
ln -s "$ROOT/skills/qargi-flow" "$HOME/.codex/skills/qargi-flow"; ln -s "$ROOT/skills/qargi-verify" "$HOME/.agents/skills/qargi-verify"
ln -s "$ROOT/skills/qargi-task" "$T/r/.agents/skills/qargi-task"
cat > "$T/skillbin/codex" <<'SH'
#!/usr/bin/env bash
cat > /dev/null
for d in "$CODEX_HOME/skills" "$HOME/.agents/skills" "$PWD/.agents/skills"; do
  for s in "$d"/*/SKILL.md; do [ ! -f "$s" ] || echo "SKILL=$s"; done
done
echo "SKILLROOTS-CHECKED"
SH
chmod 755 "$T/skillbin/codex"
setprov codex; prep "$T/r" sk1; task
cp "$T/bin/codex" "$T/codex.keep"; cp "$T/skillbin/codex" "$T/bin/codex"
out=$($DA local run "$RUN" 2>&1); rc=$?
cp "$T/codex.keep" "$T/bin/codex"; rm -f "$T/codex.keep"
{ [ "$rc" = 0 ] && grep -q '^SKILLROOTS-CHECKED$' "$OUT/transcript" && ! grep -q '^SKILL=' "$OUT/transcript" && [ ! -e "$CLONE/.agents" ] \
  && [ "$(tomljson "$RUN/home/.codex/config.toml" | jq -c .skills)" = '{"bundled":{"enabled":false}}' ]; } \
  && ok "default-off delivery excludes these untracked lead links (qargi-flow, qargi-verify, qargi-task), and bundled skills are off" || no "member skills: rc=$rc $(grep -E '^SKILL' "$OUT/transcript")"
rm -rf "$T/skillbin" "$HOME/.codex/skills" "$HOME/.agents" "$T/r/.agents"
# the same file for a runtime that takes it by a flag: in run, RUN/config/FILE, and {run_config} in its argv (no flag without a tool)
mk fakecfg "$(jq -n --argjson m "$M" '{schema:2,kind:"provider",provider:"fakecfg",family:null,surface:"local",models:$m,capabilities:{},agents:null,barrier:{kind:"none"},
  resources:{mcp:{file:"mcp.json",format:"json",root_pointer:"/servers",entry:{type:"http",url:"{url}"},permission_rule:"mcp__{server}__{tool}",name_key:"nonword-underscore",tool_lists:{allow:"/allow",deny:"/deny"}}},
  dispatch:{mode:"command",argv:["fakellm",{"if":"run_config","then":["--mcp-file","{run_config}"]},"--out","{out}"],prompt:{via:"stdin"},output:{format:"text"},run_config:{in:"run",file:"mcp.json"}}}')"
setprov fakecfg; prep "$T/r" mc4; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^ARG\[--mcp-file\]$" "$OUT/transcript" && grep -q "^ARG\[$RUN/config/mcp.json\]$" "$OUT/transcript" \
  && [ "$(jq -c '.servers.cx | [.allow, .deny, .url]' "$RUN/config/mcp.json")" = '[["getStatus","platform.list_items","repo/push"],["issue-close"],"https://mcp.example.net/cx-endpoint"]' ]; } \
  && ok "another runtime: the file goes to RUN/config in its own format with its allow and deny lists, and {run_config} passes its path" || no "fakecfg: rc=$rc $out $(cat "$RUN/config/mcp.json" 2>&1)"
# with a baseline (dispatch.run_config.baseline) the file always holds the definition's settings, with or without a server: the same settings either way
mk fakecfgb "$(jq '.provider = "fakecfgb" | .dispatch.run_config.baseline = {ask: "never", net: {on: false, roots: ["a"]}}' "$LIB/fakecfg/definition.json")"
setprov fakecfgb; prep "$T/r" mc5; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -cS '[.ask, .net, (.servers | keys)]' "$RUN/config/mcp.json")" = '["never",{"on":false,"roots":["a"]},["cx"]]' ] \
  && [ "$(jq -cS .run_config.baseline "$RUN/dispatch.json")" = '{"ask":"never","net":{"on":false,"roots":["a"]}}' ]; } \
  && ok "a baseline: the run's file holds the settings beside the servers, and dispatch.json records them" || no "baseline with mcp: rc=$rc $out $(cat "$RUN/config/mcp.json" 2>&1)"
withmcp=$(jq -cS 'del(.servers)' "$RUN/config/mcp.json")
$DA tool unlink cx --scope project --project rproj >/dev/null
out=$($DA local run "$RUN" --dry-run 2>&1)
{ grep -q -- '"--mcp-file"' <<<"$(arg0 <<<"$out")" && grep -q "^RUN_CONFIG=$RUN/config/mcp.json\$" <<<"$out" && grep -q '^RUN_CONFIG_TOOLS=$' <<<"$out" \
  && grep -q '^RUN_CONFIG_BASELINE={"ask":"never","net":{"on":false,"roots":\["a"\]}}$' <<<"$out"; } \
  && ok "a baseline and no tool for the role: the dry run still names the file, and prints the baseline" || no "baseline dry: $out"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -cS . "$RUN/config/mcp.json")" = "$withmcp" ] && [ "$(jq -c .run_config.tools "$RUN/dispatch.json")" = '[]' ]; } \
  && ok "and the run writes the baseline alone, the same settings the run with a server got" || no "baseline no mcp: rc=$rc $out $(cat "$RUN/config/mcp.json" 2>&1)"
setprov fakecfg; prep "$T/r" mc6; task
out=$($DA local run "$RUN" --dry-run 2>&1)
{ ! grep -q -- '--mcp-file' <<<"$(arg0 <<<"$out")" && grep -q '^RUN_CONFIG=none' <<<"$out" && ! grep -q '^RUN_CONFIG_BASELINE=' <<<"$out"; } && ok "and without a baseline or a tool for the role the flag is left out" || no "fakecfg none: $out"
# catalog_settings reads what the run's configuration file sets (never the client): a baseline that sets one of the two features shows its value, in the
# file's own format, and the other stays unset; the shipped codex's run sets neither
mk fakecfgf "$(jq '.provider = "fakecfgf" | .dispatch.run_config.baseline = {features: {omit_skill_descriptions: true, other: 1}}' "$LIB/fakecfg/definition.json")"
setprov fakecfgf; prep "$T/r" mc7; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -cS .catalog_settings "$RUN/dispatch.json")" = '{"compress_skill_paths":"unset","omit_skill_descriptions":true}' ]; } \
  && ok "catalog_settings records the value a baseline set for one feature (json file) and unset for the other" || no "catalog_settings json: rc=$rc $out $(jq -c .catalog_settings "$RUN/dispatch.json")"
mk fakecfgt "$(jq '.provider = "fakecfgt" | .resources.mcp.format = "toml" | .dispatch.run_config.file = "mcp.toml" | .dispatch.run_config.baseline = {features: {compress_skill_paths: false}}' "$LIB/fakecfg/definition.json")"
setprov fakecfgt; prep "$T/r" mc8; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -cS .catalog_settings "$RUN/dispatch.json")" = '{"compress_skill_paths":false,"omit_skill_descriptions":"unset"}' ] && grep -q '^compress_skill_paths = false' "$RUN/config/mcp.toml"; } \
  && ok "catalog_settings reads a TOML configuration file too: a feature set to false is recorded as false, not unset" || no "catalog_settings toml: rc=$rc $out $(jq -c .catalog_settings "$RUN/dispatch.json") $(cat "$RUN/config/mcp.toml" 2>&1)"
# the run's argv is read too, over the file as the client applies it: a -c features.NAME=VALUE and an --enable NAME show their value, where the file says
# false or nothing; a -c whose value does not parse gives unparsed
mk fakecfga "$(jq '.provider = "fakecfga" | .dispatch.argv |= [.[0], "-c", "features.omit_skill_descriptions=true", "--enable", "compress_skill_paths"] + .[1:]' "$LIB/fakecfgt/definition.json")"
setprov fakecfga; prep "$T/r" mc9; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -cS .catalog_settings "$RUN/dispatch.json")" = '{"compress_skill_paths":true,"omit_skill_descriptions":true}' ] && grep -q '^compress_skill_paths = false' "$RUN/config/mcp.toml" \
  && grep -q '^ARG\[features.omit_skill_descriptions=true\]$' "$OUT/transcript"; } \
  && ok "catalog_settings records a feature the argv sets (-c, --enable), over the file's false" || no "catalog_settings argv: rc=$rc $out $(jq -c .catalog_settings "$RUN/dispatch.json")"
mk fakecfgu "$(jq '.provider = "fakecfgu" | .dispatch.argv |= [.[0], "--config", "features.omit_skill_descriptions=not a value"] + .[1:]' "$LIB/fakecfgt/definition.json")"
setprov fakecfgu; prep "$T/r" mc10; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -cS .catalog_settings "$RUN/dispatch.json")" = '{"compress_skill_paths":false,"omit_skill_descriptions":"unparsed"}' ]; } \
  && ok "an argv value that does not parse is recorded unparsed, never unset" || no "catalog_settings argv unparsed: rc=$rc $out $(jq -c .catalog_settings "$RUN/dispatch.json")"
# a configuration file that does not parse is unparsed for both features (qargi writes the file itself, so this is the function on its own), unless the argv sets one
got=$(python3 -I - "$T/tool/lib" <<'PY' 2>&1
import json, sys
sys.path.insert(0, sys.argv[1])
import local_run as L
bad = {"data": b"[features\nomit_skill_descriptions = ", "format": "toml"}
print(json.dumps([L.catalog_settings(bad), L.catalog_settings(bad, ["x", "-c", "features.compress_skill_paths=false"]),
                  L.catalog_settings({"data": b"[1]", "format": "json"}), L.catalog_settings(None, ["x", "-c", "model_reasoning_effort=low"])], sort_keys=True))
PY
)
[ "$got" = '[{"compress_skill_paths": "unparsed", "omit_skill_descriptions": "unparsed"}, {"compress_skill_paths": false, "omit_skill_descriptions": "unparsed"}, {"compress_skill_paths": "unparsed", "omit_skill_descriptions": "unparsed"}, {"compress_skill_paths": "unset", "omit_skill_descriptions": "unset"}]' ] \
  && ok "a configuration file that does not parse gives unparsed, not unset; an argv override still shows; another -c key changes nothing" || no "catalog_settings unparsed file: $got"
# the edges: a features table in -c (what it leaves out and the file set is not known, as the client may replace the table or merge into it; what nothing set stays
# unset), and a profile (no shipped definition uses one, so what a profile sets, or a profile the run selects, is unparsed, over any later top-level setting)
got=$(python3 -I - "$T/tool/lib" <<'PY' 2>&1
import json, sys
sys.path.insert(0, sys.argv[1])
import local_run as L
t = {"data": b"[features]\nomit_skill_descriptions = true\n", "format": "toml"}
p = {"data": b"[profiles.x.features]\ncompress_skill_paths = true\n", "format": "toml"}
P = lambda *a: {"data": b"profile = 'x'\n[profiles.x]\nmodel = 'm'\n", "format": "toml"}
print(json.dumps([
    L.catalog_settings(None, ["x", "-c", "features={compress_skill_paths=true}"]),
    L.catalog_settings(t, ["x", "-c", "features={compress_skill_paths=true}"]),
    L.catalog_settings(t, ["x", "-c", "features={omit_skill_descriptions=false}"]),
    L.catalog_settings(None, ["x", "-c", "features={omit_skill_descriptions=true, compress_skill_paths=false}"]),
    L.catalog_settings(None, ["x", "-c", "features={omit_skill_descriptions=}"]),
    L.catalog_settings(p),
    L.catalog_settings(p, ["x", "-c", "features.compress_skill_paths=false"]),
    L.catalog_settings(None, ["x", "-c", "profiles.q.features.omit_skill_descriptions=true"]),
    L.catalog_settings(None, ["x", "-c", "profiles.q.model=\"m\""]),
    L.catalog_settings(None, ["x", "--profile", "q"]),
    L.catalog_settings(None, ["x", "-p", "q"]),
    L.catalog_settings(None, ["x", "-c", "profile=\"q\""]),
    L.catalog_settings(P()),
], sort_keys=True))
PY
)
U='{"compress_skill_paths": "unparsed", "omit_skill_descriptions": "unparsed"}'; N='{"compress_skill_paths": "unset", "omit_skill_descriptions": "unset"}'
[ "$got" = "[{\"compress_skill_paths\": true, \"omit_skill_descriptions\": \"unset\"}, {\"compress_skill_paths\": true, \"omit_skill_descriptions\": \"unparsed\"}, {\"compress_skill_paths\": \"unset\", \"omit_skill_descriptions\": false}, {\"compress_skill_paths\": false, \"omit_skill_descriptions\": true}, {\"compress_skill_paths\": \"unset\", \"omit_skill_descriptions\": \"unparsed\"}, {\"compress_skill_paths\": \"unparsed\", \"omit_skill_descriptions\": \"unset\"}, {\"compress_skill_paths\": \"unparsed\", \"omit_skill_descriptions\": \"unset\"}, {\"compress_skill_paths\": \"unset\", \"omit_skill_descriptions\": \"unparsed\"}, $N, $U, $U, $U, $U]" ] \
  && ok "catalog_settings: a -c features table gives what it names (what the file set and it leaves out is unparsed), and a profile's feature, or a selected profile, is unparsed" || no "catalog_settings edges: $got"
rm -f "$T/bin/codex"
# without the fake, the first codex on PATH is the native stop of tests/hermetic.sh: a real codex installed on the machine never runs in a test
out=$(codex exec 2>&1); rc=$?
{ [ "$(command -v codex)" = "$HERMETIC/stop/codex" ] && [ "$rc" = 127 ] && grep -q 'the real codex is not available' <<<"$out"; } \
  && ok "with no fake, codex is the hermetic native stop, which fails" || no "codex stop: $(command -v codex) rc=$rc $out"
setprov fakecmd

fi

if part report; then
# --- the member's last message ({final_message}): codex writes it to a new private file of the run, which the lead checks and publishes as OUT/report.md ---
# The fake codex does what $T/fin-mode says with the file -o names (and, with outlink, first plants a link to the victim as OUT/report.md, as a write member can).
cat > "$T/bin/codex" <<SH
#!/usr/bin/env bash
cat > /dev/null
o='' od=''
while [ \$# -gt 0 ]; do case \$1 in -o) o=\$2;; --add-dir) od=\$2;; esac; shift; done
echo "FINAL=\$o"
for m in \$(cat "$T/fin-mode" 2>/dev/null); do
  case \$m in
    report) printf '# Findings\n\nnone\n\n# Checked\n\nls (exit 0)\n\nverdict: accept\n' > "\$o";;
    second) printf '# Findings\n\nthe second run\n\nverdict: revise\n' > "\$o";;
    empty) : > "\$o";;
    link) ln -s "$T/victim3" "\$o";;
    hard) ln "$T/victim3" "\$o";;
    fifo) mkfifo "\$o";;
    dir) mkdir "\$o"; echo inner > "\$o/inner";;
    big) head -c 1048600 /dev/zero | tr '\0' a > "\$o";;
    binary) printf 'a\0b\n' > "\$o";;
    outlink) rm -f "\$od/report.md"; ln -s "$T/victim3" "\$od/report.md";;
    fail) exit 7;;
  esac
done
exit 0
SH
chmod 755 "$T/bin/codex"
echo precious > "$T/victim3"
fin() { printf '%s\n' "$1" > "$T/fin-mode"; }
finrun() { out=$($DA local run "$RUN" "$@" 2>&1); rc=$?; }
victim_ok() { [ "$(cat "$T/victim3")" = precious ] && [ "$(stat -c %h "$T/victim3")" = 1 ]; }
nostage() { [ -z "$(find "$RUN" -maxdepth 1 -name 'final.*' 2>/dev/null)" ]; }
setprov codex; prep "$T/r" fm1; task
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
fp=$(arg0 <<<"$out" | jq -r '.[(index(["-o"]) + 1)]')
{ [ "$rc" = 0 ] && [[ $fp =~ ^$RUN/final\.[0-9a-f]{12}/message\.md$ ]] && grep -qF "FINAL_MESSAGE=$fp (its directory is made new when the run starts; the file is published as $OUT/report.md)" <<<"$out" && nostage; } \
  && ok "codex -o names a new file of the run, never one of OUT; the dry run names it and makes nothing" || no "final dry: rc=$rc [$fp] $out"
fin report; finrun
fp=$(jq -r '.argv[(.argv | index(["-o"])) + 1]' "$RUN/dispatch.json" 2>/dev/null)
{ [ "$rc" = 0 ] && grep -qxF "FINAL=$fp" "$OUT/transcript" && [[ $fp == "$RUN"/final.* ]] && [ -f "$OUT/report.md" ] && [ ! -L "$OUT/report.md" ] && grep -q '^verdict: accept$' "$OUT/report.md" \
  && grep -q "^REPORT=$OUT/report.md ([0-9]* bytes: the member's last message)\$" <<<"$out" && ! grep -q '^PREVIOUS_REPORT=' <<<"$out" && nostage \
  && [ "$(jq -c '.report | [.state, .previous, .report, .final_message]' "$RUN/dispatch.json")" = "$(jq -nc --arg r "$OUT/report.md" --arg f "$fp" '["published","none",$r,$f]')" ]; } \
  && ok "the last message is published as OUT/report.md, its directory removed; dispatch.json records it" || no "final published: rc=$rc $out $(jq -c .report "$RUN/dispatch.json" 2>&1)"
[ "$(stat -c %a "$OUT/report.md")" = 644 ] && ok "the published report is mode 644" || no "report mode $(stat -c %a "$OUT/report.md")"
fin second; finrun --again
{ [ "$rc" = 0 ] && grep -q 'the second run' "$OUT/report.md" && [ ! -e "$OUT/report.md.previous" ] && grep -q '^PREVIOUS_REPORT=replaced' <<<"$out" && [ "$(jq -r .report.previous "$RUN/dispatch.json")" = replaced ]; } \
  && ok "--again with a new report: the earlier one is replaced, and the output says so" || no "final replaced: rc=$rc $out"
fin fail; finrun --again
{ [ "$rc" = 1 ] && [ ! -e "$OUT/report.md" ] && grep -q 'the second run' "$OUT/report.md.previous" && grep -q '^REPORT=none: the runtime wrote no last message' <<<"$out" \
  && grep -qF "PREVIOUS_REPORT=kept as $OUT/report.md.previous: this run published no report" <<<"$out" && [ "$(jq -c '.report | [.state, .previous]' "$RUN/dispatch.json")" = '["none","kept"]' ] && nostage; } \
  && ok "a failed rerun with no last message leaves no report.md: the earlier one is kept as report.md.previous, and the output and dispatch.json say so" || no "final failed rerun: rc=$rc $out $(ls -A "$OUT")"
fin report; finrun --again
{ [ "$rc" = 0 ] && [ -f "$OUT/report.md" ] && [ ! -e "$OUT/report.md.previous" ] && grep -q '^PREVIOUS_REPORT=replaced' <<<"$out"; } && ok "the next run that publishes a report replaces the set-aside one, and says so" || no "final after kept: rc=$rc $out $(ls -A "$OUT")"
# what the runtime (or a member) leaves at the private file instead of a report: never followed, published or waited on; a name only is removed
for m in link hard fifo dir empty big binary; do
  fin "$m"; finrun --again
  case $m in empty) why='is empty';; link) why='is a link';; hard) why='has another name';; fifo) why='is a pipe';; dir) why='is a directory';; big) why='is over 1048576 bytes';; binary) why='is not text';; esac
  { [ "$rc" = 0 ] && victim_ok && [ ! -e "$OUT/report.md" ] && [ ! -L "$OUT/report.md" ] && grep -q "^REPORT=none: .*$why" <<<"$out" && [ -f "$OUT/report.md.previous" ] \
    && grep -q '^PREVIOUS_REPORT=kept' <<<"$out" && ! grep -q Traceback <<<"$out"; } \
    && ok "a final message that $why is not published, the earlier report is kept aside, a file it points to is untouched" || no "final $m: rc=$rc $out; victim=$(cat "$T/victim3") $(ls -A "$OUT")"
  case $m in
    dir) [ -d "$(jq -r .report.final_message "$RUN/dispatch.json")" ] && ok "a directory there is left in place" || no "final dir removed";;
    big|binary) { kp=$(jq -r .report.kept "$RUN/dispatch.json"); [ -f "$kp" ] && grep -q 'kept for you to read' <<<"$out"; } && ok "a file of its own that $why is kept for the lead to read" || no "final $m not kept: $(jq -c .report "$RUN/dispatch.json")";;
    *) nostage && ok "the name is removed with its directory" || no "final $m stage left: $(ls -A "$RUN")";;
  esac
  rm -rf "$RUN"/final.*; fin report; finrun --again   # a published report again, for the next case to set aside
done
# a link a write member planted as OUT/report.md during the run is replaced by the published report, never written through
fin "outlink report"; finrun --again
{ [ "$rc" = 0 ] && victim_ok && [ -f "$OUT/report.md" ] && [ ! -L "$OUT/report.md" ] && grep -q '^verdict: accept$' "$OUT/report.md"; } \
  && ok "a link planted as OUT/report.md during the run is replaced by the report; what it points to is untouched" || no "final outlink: rc=$rc $out; victim=$(cat "$T/victim3")"
# what is left as OUT/report.md before a run, other than a report of its own, refuses the run before anything starts
for m in link hard fifo dir; do
  rm -rf "$OUT/report.md"
  case $m in
    link) ln -s "$T/victim3" "$OUT/report.md"; what='link';; hard) ln "$T/victim3" "$OUT/report.md"; what='second name of a file';;
    fifo) mkfifo "$OUT/report.md"; what='pipe';; dir) mkdir "$OUT/report.md"; what='directory';;
  esac
  cp "$RUN/dispatch.json" "$T/dispatch.keep"
  fin report; out=$(timeout 30 $DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -qF "the report of an earlier run ($OUT/report.md) is not a plain file of its own" <<<"$out" && [ "$(cat "$T/victim3")" = precious ] && cmp -s "$RUN/dispatch.json" "$T/dispatch.keep" && nostage; } \
    && ok "an OUT/report.md that is a $what refuses the run before anything starts; nothing is written through it" || no "report.md $m: rc=$rc $out; victim=$(cat "$T/victim3")"
done
rm -rf "$OUT/report.md" "$T/fin-mode" "$T/victim3" "$T/dispatch.keep"
rm -f "$T/bin/codex"

# --- a read-only run whose report is the runtime's last message is packaged by the lead: report.md and the minimal manifest, from the run's record ---
# End to end with the conformance stub of codex in place of the command (its last message is a review report with Findings and a verdict), on the
# attested copy codexro: what the stub writes is chosen by $T/stub-final (a file, or empty for none); $T/stub-patch makes it leave a patch in OUT.
STUBX=$ROOT/tests/providers/codex/stub
cat > "$T/bin/codex" <<SH
#!/usr/bin/env bash
c='' a=("\$@")
while [ \$# -gt 0 ]; do [ "\$1" = -C ] && c=\$2; shift; done
if [ -f "$T/stub-patch" ]; then mkdir -p "\$(dirname "\$c")/out/patches"; printf 'From 0 Mon Sep 17 00:00:00 2001\nSubject: [PATCH] x\n\nx\n' > "\$(dirname "\$c")/out/patches/0001-x.patch"; fi
if [ -f "$T/stub-final" ]; then QARGI_STUB_FINAL=\$(cat "$T/stub-final"); export QARGI_STUB_FINAL; fi
export QARGI_STUB_LOG="$T/review-prompts"
exec "$STUBX" "\${a[@]}"
SH
chmod 755 "$T/bin/codex"
save_path=$PATH
export PATH=$HOME/review:$PATH QARGI_BWRAP=$T/box/bwrap
python3 "$ROOT/tests/dummy_signin.py" > "$MEM/auth.json"
setprov codexro; prep "$T/r" pk1 review; task
BSHA=$(git -C "$T/r" rev-parse main)
out=$($DA local run "$RUN" --effort low 2>&1); rc=$?
scan=$(jq -r .secret_scan "$RUN/dispatch.json")
{ [ "$scan" = "secret-scan pass 0 commits, 0 allowed" ] && grep -Fxq "SECRET_SCAN=$scan" <<<"$out" && jq -e --arg line "SECRET_SCAN=$scan" '.stdin | split("## Recorded by qargi for this run") | last | split("\n") | index($line) != null' "$T/review-prompts" >/dev/null; } \
  && ok "the no-write reviewer gets the recorded range verdict in the prompt" || no "review scan: $scan"
{ [ "$rc" = 0 ] && cmp -s "$ROOT/tests/providers/codex/final-message.md" "$OUT/report.md" && grep -q "^MANIFEST=$OUT/manifest.json (written by the lead: status DONE" <<<"$out" \
  && [ "$(jq -r .manifest.state "$RUN/dispatch.json")" = written ]; } && ok "e2e: a read-only codex run (the stub) returns its report as OUT/report.md and the lead writes OUT/manifest.json" || no "e2e run: rc=$rc $out"
jq -e --arg b "$BSHA" --arg id "${RUN##*/}" --arg scan "$scan" '.status == "DONE" and .commits == [] and .done.exit_code == null and .touched_paths == [] and .scope == []
  and .gates == [{name:"secret-scan",command:("qargi secret-scan --project rproj --range " + $b + "..HEAD"),result:"pass",exit_code:0,verdict_line:$scan}]
  and .base == {branch: "main", sha: $b} and .artifacts == [{path: "report.md", kind: "report"}] and (has("verdict") | not)
  and .run.id == $id and .run.role == "review" and .run.runtime == "codexro" and .run.class == "read-only" and .run.model == "gpt-6.2-sol"
  and .run.effort == "low" and .run.effort_native == "low" and .run.outcome == "ok" and .run.exit == 0 and .run.packaged_by == "qargi local run"' "$OUT/manifest.json" >/dev/null \
  && ok "the manifest is the minimal report-only one, with the run's id, role, runtime, class, model, effort and base from the lead's record; no test, no verdict" || no "e2e manifest: $(cat "$OUT/manifest.json")"
out=$($DA local verify "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && ! grep -q 'holds no report' <<<"$out"; } && ok "e2e: qargi local verify passes" || no "e2e verify: rc=$rc $out"
out=$($DA review check "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OK report-only run: report.md holds a Findings section and ends with its verdict' <<<"$out"; } && ok "e2e: qargi review check passes the package" || no "e2e review check: rc=$rc $out"
pkrun=$RUN
out=$($DA local clean "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$pkrun" ]; } && ok "e2e: qargi local clean closes it" || no "e2e clean: rc=$rc $out"
# a rerun that returns no report leaves neither the report nor the lead's manifest of the earlier run as this run's
prep "$T/r" pk2 review; task
mkdir -p "$QARGI_CONF/secret-scan"
cp "$T/review-prompts" "$T/prompts.before"
state="$QARGI_STATE/attempts/${RUN##*/}/state.json"
cp "$state" "$T/state.before"
printf 'malformed\n' > "$QARGI_CONF/secret-scan/rproj.allow"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q '^secret-scan fail: allowlist:' <<<"$out" && cmp -s "$state" "$T/state.before" \
  && cmp -s "$T/review-prompts" "$T/prompts.before" && [ ! -e "$RUN/dispatch.json" ] && [ ! -e "$OUT/manifest.json" ] && [ ! -e "$OUT/transcript" ]; } \
  && ok "a failed scan starts no reviewer and consumes no attempt" || no "failed review scan: rc=$rc $out"
rm -f "$QARGI_CONF/secret-scan/rproj.allow"
out=$($DA local run "$RUN" 2>&1); rc=$?; [ "$rc" = 0 ] && [ -f "$OUT/manifest.json" ] || no "pk2 first run: rc=$rc $out"
sha256sum "$state" "$T/review-prompts" "$RUN/dispatch.json" "$OUT/report.md" "$OUT/manifest.json" > "$T/before.retry"
printf 'malformed\n' > "$QARGI_CONF/secret-scan/rproj.allow"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
rm -f "$QARGI_CONF/secret-scan/rproj.allow"
{ [ "$rc" = 1 ] && grep -q '^secret-scan fail: allowlist:' <<<"$out" && sha256sum -c --status "$T/before.retry"; } \
  && ok "a failed scan on retry preserves the previous attempt" || no "failed scan retry: rc=$rc $out"
cp "$RUN/dispatch.json" "$T/passed.dispatch"
jq '.secret_scan="secret-scan fail: nothing was scanned"' "$T/passed.dispatch" > "$RUN/dispatch.json"
out=$($DA review check "$OUT" --lead 2>&1); rc=$?
cp "$T/passed.dispatch" "$RUN/dispatch.json"
{ [ "$rc" = 1 ] && grep -q 'secret scan recorded in dispatch.json did not pass' <<<"$out"; } \
  && ok "review check refuses a claimed pass over a recorded failure" || no "review check on failed scan: rc=$rc $out"
: > "$T/stub-final"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$OUT/report.md" ] && [ ! -e "$OUT/manifest.json" ] && [ -f "$OUT/report.md.previous" ] && [ -f "$OUT/manifest.json.previous" ] \
  && grep -q '^MANIFEST=none: no report was published' <<<"$out" && grep -q '^PREVIOUS_MANIFEST=kept as' <<<"$out" && grep -q '^PREVIOUS_REPORT=kept as' <<<"$out"; } \
  && ok "missing report: no manifest is written, and the earlier report and manifest are set aside, not taken for this run's" || no "pk2 missing: rc=$rc $out $(ls -A "$OUT")"
out=$($DA review check "$OUT" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q 'FAIL no patches found in .*, and no report.md (or PREFIXreport.md) with a Findings section' <<<"$out"; } && ok "missing report: review check fails as before" || no "pk2 review check: rc=$rc $out"
out=$($DA local verify "$RUN" 2>&1); grep -q 'holds no report' <<<"$out" && ok "missing report: local verify says OUT holds no report" || no "pk2 verify: $out"
out=$($DA local clean "$RUN" 2>&1); rc=$?
{ [ "$rc" != 0 ] && grep -q 'holds no manifest' <<<"$out" && [ -d "$RUN" ]; } && ok "missing report: local clean refuses it, as before" || no "pk2 clean: rc=$rc $out"
printf 'DONE\n# Findings\nNone\n# Checked\nRead\nverdict: accept\n' | $DA review save "$RUN" >/dev/null || no "pk2 external save"
out=$($DA review check "$OUT" --lead 2>&1); rc=$?
rm -f "$RUN/dispatch.json"
verify_out=$($DA local verify "$RUN" 2>&1); vrc=$?
after=$($DA review check "$OUT" --lead 2>&1); arc=$?
{ [ "$rc" != 0 ] && [ "$vrc" != 0 ] && [ "$arc" != 0 ] && grep -q 'no private report scan' <<<"$verify_out" && [ ! -e "$QARGI_STATE/runs/${RUN##*/}" ]; } \
  && ok "an empty scanned dispatch cannot gain verification through review save" || no "pk2 substitution: $out $verify_out $after"
rm -f "$T/stub-final"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -f "$OUT/manifest.json" ] && [ ! -e "$OUT/manifest.json.previous" ] && [ ! -e "$OUT/report.md.previous" ] && grep -q '^PREVIOUS_MANIFEST=replaced' <<<"$out"; } \
  && ok "the next run with a report writes the manifest again and drops the set-aside ones" || no "pk2 again: rc=$rc $out $(ls -A "$OUT")"
# an invalid verdict, or no Findings heading: the report is published and packaged, and review check refuses it with its own words
printf '# Findings\n\nnone\n\nverdict: maybe\n' > "$T/badverdict.md"; printf '%s\n' "$T/badverdict.md" > "$T/stub-final"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
out=$($DA review check "$OUT" 2>&1); rc2=$?
{ [ "$rc" = 0 ] && [ "$rc2" = 1 ] && grep -q 'report.md: the last line must be `verdict: accept` or `verdict: revise` (it is: verdict: maybe)' <<<"$out"; } \
  && ok "invalid verdict: review check fails with today's refusal" || no "invalid verdict: rc=$rc rc2=$rc2 $out"
printf 'all fine\n\nverdict: accept\n' > "$T/badverdict.md"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
out=$($DA review check "$OUT" 2>&1); rc2=$?
{ [ "$rc" = 0 ] && [ "$rc2" = 1 ] && grep -q 'and no report.md (or PREFIXreport.md) with a Findings section' <<<"$out"; } && ok "no Findings heading: review check fails as before" || no "no findings: rc=$rc rc2=$rc2 $out"
printf 'BLOCKED\nthe clone cannot be read\n\n# Findings\n\nnone\n\nverdict: revise\n' > "$T/badverdict.md"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -r .status "$OUT/manifest.json")" = BLOCKED ] && grep -q 'status BLOCKED' <<<"$out"; } && ok "a report that begins with BLOCKED is packaged as status BLOCKED" || no "blocked: rc=$rc $out"
rm -f "$T/stub-final" "$T/badverdict.md"
got=$(python3 -I - <<'PY'
import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import local_run as L
yes = ["BLOCKED", "BLOCKED: the clone cannot be read", "**BLOCKED**", "# BLOCKED", "## BLOCKED - no contract", "> BLOCKED", "`BLOCKED`", "_BLOCKED_",
       "Status: BLOCKED", "status:BLOCKED", "**Status:** BLOCKED", "# Status: BLOCKED", "\n\n  **BLOCKED**\nwhy"]
no = ["DONE", "# Findings", "Not BLOCKED", "BLOCKEDNESS", "blocked", "Status: DONE", "Nothing is BLOCKED", ""]
print(" ".join(repr(t) for t in yes if not L.report_blocked(t)) + "|" + " ".join(repr(t) for t in no if L.report_blocked(t)))
PY
)
[ "$got" = "|" ] && ok "a first line that says BLOCKED under Markdown marks or as Status: BLOCKED is a BLOCKED report; DONE and prose are not" || no "report_blocked: missed|wrong: $got"
# a read-only run that leaves patches in OUT: no manifest, and local verify refuses it as before
touch "$T/stub-patch"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -f "$OUT/patches/0001-x.patch" ] && [ ! -e "$OUT/manifest.json" ] && grep -q '^MANIFEST=none: OUT holds patches' <<<"$out"; } && ok "read-only patches: no manifest is written" || no "ro patches: rc=$rc $out"
out=$($DA local verify "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'is a read-only run (review) and its output holds patches' <<<"$out"; } && ok "read-only patches: local verify refuses them, as before" || no "ro patches verify: rc=$rc $out"
out=$($DA review check "$OUT" 2>&1); rc=$?; [ "$rc" = 1 ] && ok "read-only patches: review check fails" || no "ro patches review check: rc=$rc $out"
rm -f "$T/stub-patch"; rm -rf "$OUT/patches"
# a write run is not packaged: its manifest is the member's
setprov codexro; prep "$T/r" pk3; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -f "$OUT/report.md" ] && [ ! -e "$OUT/manifest.json" ] && ! grep -q '^MANIFEST=' <<<"$out" && [ "$(jq -r 'has("manifest")' "$RUN/dispatch.json")" = false ]; } \
  && ok "a write run publishes the report and writes no manifest (the member's own)" || no "pk3 write: rc=$rc $out"
# a manifest.json left in a read-only OUT that is not a plain file of its own refuses the run before anything starts
prep "$T/r" pk4 review; task; echo precious > "$T/victim4"; ln -s "$T/victim4" "$OUT/manifest.json"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -qF "the manifest of an earlier run ($OUT/manifest.json) is not a plain file of its own" <<<"$out" && [ "$(cat "$T/victim4")" = precious ] && [ ! -e "$RUN/dispatch.json" ]; } \
  && ok "a link as the manifest of a read-only run refuses the run; what it points to is untouched" || no "pk4 link: rc=$rc $out"
rm -f "$OUT/manifest.json" "$T/victim4" "$T/bin/codex"
export PATH=$save_path QARGI_BWRAP=$T/box/absent

# --- a write run of codex returns the normal series: the member commits in its clone (its .git is a writable root of the sandbox) and collects ---
# End to end with the conformance stub in place of the command: before the stub writes the last message, the fake does what a build member does with
# the run's git wrapper ($GIT): a change, a commit with a body, git format-patch into OUT/patches, the manifest and series.md. The lead then verifies,
# checks the series, applies it in a disposable clone of the repository and runs DONE there.
cat > "$T/bin/codex" <<SH
#!/usr/bin/env bash
c='' a=("\$@")
while [ \$# -gt 0 ]; do [ "\$1" = -C ] && c=\$2; shift; done
r=\$(dirname "\$c"); o=\$r/out
b=\$(awk '\$1 == "local" && \$2 == "refs/heads/main" {print \$3}' "\$r/refs.before")
( cd "\$c" || exit 1
  printf 'ok\n' > CHANGED.txt; "\$GIT" add CHANGED.txt
  printf 'Changed: the file the task asks for\n\nCHANGED.txt holds ok, which DONE checks.\n' > "\$r/tmp-msg"
  "\$GIT" commit -q -F "\$r/tmp-msg"; rm -f "\$r/tmp-msg"
  mkdir -p "\$o/patches"; "\$GIT" format-patch -q --binary -o "\$o/patches" "\$b..HEAD"
  s=\$("\$GIT" rev-parse HEAD)
  jq -n --arg b "\$b" --arg s "\$s" '{status: "DONE", base: {branch: "main", sha: \$b}, branch: "agent/wx1", scope: ["CHANGED.txt"],
    done: {command: "grep -qx ok CHANGED.txt", exit_code: 0, output_tail: ""}, gates: [{name: "secret-scan", command: "qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result: "pass", exit_code: 0, verdict_line: "secret-scan pass 1 commits, 0 allowed"}],
    commits: [{sha: \$s, subject: "Changed: the file the task asks for"}],
    commit_advice: [{sha: \$s, subject: "Changed: the file the task asks for", why_separate: "one change", depends_on: [], builds_alone: true}],
    patch_groups: [{name: "the change", why: "the task", commits: [\$s]}], touched_paths: [{path: "CHANGED.txt", reason: "the task"}]}' > "\$o/manifest.json"
  printf '0001 Changed: the file the task asks for\n' > "\$o/series.md" ) || exit 9
exec "$STUBX" "\${a[@]}"
SH
chmod 755 "$T/bin/codex"
setprov codex
printf 'add CHANGED.txt holding ok\n' > "$T/write-task"
prep "$T/r" wx1 build --task-file "$T/write-task" --scope CHANGED.txt --done 'grep -qx ok CHANGED.txt'
grep -qF 'Untracked files alone allow success but block ordinary cleanup. Commit and collect them too.' "$RUN/task.md" \
  && ok "the Codex task explains how to preserve untracked work" || no "untracked work guidance missing from the task"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out" && [ -f "$OUT/patches/0001-Changed-the-file-the-task-asks-for.patch" ] && [ -f "$OUT/manifest.json" ] && [ -f "$OUT/report.md" ] \
  && [ "$(jq -c --arg g "$CLONE/.git" '.argv | index(["--add-dir", $g]) != null' "$RUN/dispatch.json")" = true ] \
  && [ "$(jq -c .git_dir "$RUN/dispatch.json")" = '{"changed":[],"watched":"granted"}' ] && ! grep -q '^GITDIR=' <<<"$out"; } \
  && ok "e2e write: a codex build run (the stub) given its clone's .git commits and returns the series, the manifest and the report; its .git is compared and a commit is no change" || no "e2e write run: rc=$rc $out $(ls -A "$OUT")"
out=$($DA local verify "$RUN" 2>&1); rc=$?; [ "$rc" = 0 ] && ok "e2e write: qargi local verify passes" || no "e2e write verify: rc=$rc $out"
out=$($DA review check "$OUT" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^0 fail' <<<"$out"; } && ok "e2e write: qargi review check passes the series" || no "e2e write review check: rc=$rc $out"
git clone -q "$T/r" "$T/apply-wx1"
{ $LC -C "$T/apply-wx1" am -q "$OUT"/patches/*.patch && ( cd "$T/apply-wx1" && grep -qx ok CHANGED.txt ); } \
  && ok "e2e write: the lead applies the series in a disposable clone and DONE passes there" || no "e2e write apply: $(ls "$T/apply-wx1")"
rm -rf "$T/apply-wx1"; rm -f "$T/bin/codex"

# --- a write run that leaves its change uncommitted and returns no patches is a refusal, in local run and in review check, never DONE ---
# The fake member edits a tracked file and/or adds an untracked one, collects nothing and writes a manifest with no commits ($T/wu-mode: tracked,
# untracked, and the status DONE or BLOCKED).
printf 'a\n' > "$T/r/tracked.txt"; git -C "$T/r" add tracked.txt; $LC -C "$T/r" commit -q -m tracked
cat > "$T/bin/codex" <<SH
#!/usr/bin/env bash
c='' a=("\$@")
while [ \$# -gt 0 ]; do [ "\$1" = -C ] && c=\$2; shift; done
o=\$(dirname "\$c")/out; st=DONE
for m in \$(cat "$T/wu-mode"); do
  case \$m in tracked) printf 'b\n' > "\$c/tracked.txt";; untracked) printf 'new\n' > "\$c/new.txt";; blocked) st=BLOCKED;; esac
done
jq -n --arg s "\$st" '{status: \$s, blocked_reason: (if \$s == "BLOCKED" then "the commit was refused" else "" end), base: {branch: "main", sha: ""}, commits: [], gates: [], touched_paths: [], scope: []}' > "\$o/manifest.json"
QARGI_STUB_FINAL=$T/wu-final.md exec "$STUBX" "\${a[@]}"
SH
chmod 755 "$T/bin/codex"; printf 'the change is made in the clone\n' > "$T/wu-final.md"
setprov codex; prep "$T/r" wu1; task
echo tracked untracked > "$T/wu-mode"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q '^OUTCOME=refused (the runtime ended ok, but the clone holds uncommitted changes and OUT holds no patches)$' <<<"$out" \
  && grep -qF "WORKTREE=uncommitted: $CLONE holds 1 changed tracked file(s) and 1 untracked file(s) and OUT holds no patches" <<<"$out" \
  && [ "$(jq -c '[.outcome, .exit, .worktree]' "$RUN/dispatch.json")" = '["refused",0,{"patches":false,"refused":true,"tracked":1,"untracked":1}]' ]; } \
  && ok "a write run that leaves a tracked change uncommitted and no patches is refused (exit 2), however the runtime ended" || no "uncommitted: rc=$rc $out $(jq -c . "$RUN/dispatch.json")"
out=$($DA review check "$OUT" --allow-empty 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF "FAIL $CLONE holds 1 uncommitted change(s) to tracked files (tracked.txt) and OUT holds no patches: that is a refusal, not a finished task" <<<"$out"; } \
  && ok "review check fails a DONE manifest with no commits whose clone holds the change uncommitted, --allow-empty or not" || no "review check uncommitted: rc=$rc $out"
cp "$OUT/report.md" "$T/wu-report.keep"; cp "$ROOT/tests/providers/codex/final-message.md" "$OUT/report.md"
out=$($DA review check "$OUT" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -qF "FAIL $CLONE holds 1 uncommitted change(s) to tracked files (tracked.txt)" <<<"$out"; } \
  && ok "and a report with Findings and a verdict does not make it a report-only run that passes" || no "report-only uncommitted: rc=$rc $out"
mv "$T/wu-report.keep" "$OUT/report.md"
echo tracked untracked blocked > "$T/wu-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
# Exercise the fixture lead's lifecycle check even when the checkout and TMP
# are both inside a member run. All inputs and state have absolute fixture paths.
out=$(cd / && "$DA" review check "$OUT" 2>&1); rc2=$?
{ [ "$rc" = 2 ] && [ "$rc2" = 0 ] && grep -q '^OK no commits (status BLOCKED): the commit was refused$' <<<"$out" && grep -q '^NOTE .*holds 1 uncommitted change(s) to tracked files (tracked.txt); the run is BLOCKED' <<<"$out" \
  && grep -q '^WARN .*holds 1 untracked file(s) no commit has (new.txt)' <<<"$out" \
  && grep -q 'structural validation of unsuccessful-attempt output is not acceptance' <<<"$out"; } \
  && ok "a BLOCKED manifest with the change left uncommitted passes review check as a refusal, with a note and a warning" || no "blocked uncommitted: rc=$rc rc2=$rc2 $out"
out=$($DA local verify "$RUN" 2>&1); rc=$?
[ "$rc" != 0 ] && ok "BLOCKED inspection does not verify the attempt" || no "BLOCKED verify: rc=$rc $out"
out=$($DA review apply "$RUN" 2>&1); rc=$?
[ "$rc" != 0 ] && ok "BLOCKED inspection does not permit apply" || no "BLOCKED apply: rc=$rc $out"
git -C "$CLONE" checkout -q tracked.txt; echo untracked > "$T/wu-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok$' <<<"$out" && grep -qF "WORKTREE=untracked: $CLONE holds 1 untracked file(s) no commit has and OUT holds no patches: new files never added are reported, not a refusal (the refusal covers changes to tracked files)" <<<"$out" \
  && grep -qF 'Ordinary cleanup preserves the run while these files remain.' <<<"$out" \
  && [ "$(jq -c '.worktree.refused' "$RUN/dispatch.json")" = false ]; } && ok "untracked files alone are said (WORKTREE=untracked), not a refusal" || no "untracked only: rc=$rc $out"
rm -f "$CLONE/new.txt"; : > "$T/wu-mode"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && ! grep -q '^WORKTREE=' <<<"$out" && [ "$(jq -r 'has("worktree")' "$RUN/dispatch.json")" = false ]; } && ok "a clean clone says nothing of it" || no "clean clone: rc=$rc $out"
printf '%s\n' elsewhere > "$CLONE/.git/commondir"
out=$($DA review check "$OUT" --allow-empty 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'worktree state is unknown: clone inspection failed: unsupported metadata layout or indirection' <<<"$out" \
  && ok "review check refuses an unknown worktree state" || no "review check unknown worktree: rc=$rc $out"
out=$($DA local verify "$RUN" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'inspection: unsupported metadata layout or indirection' <<<"$out" \
  && ok "verify explains the inspection failure without printing member metadata" || no "verify inspection reason: rc=$rc $out"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'worktree state is unknown; inspection failed: unsupported metadata layout or indirection' <<<"$out" \
  && jq -e '.outcome == "refused" and (.error | contains("unsupported metadata layout or indirection"))' "$RUN/dispatch.json" >/dev/null; } \
  && ok "run records and prints a sanitized inspection failure" || no "run inspection reason: rc=$rc $out"
rm -f "$CLONE/.git/commondir"
# A Git selected from the lead's controlled PATH records the private config and
# scrubbed environment. Member filter configuration never reaches status.
REALGIT=$(command -v git); mkdir -p "$T/fgit"
cat > "$T/fgit/git" <<SH
#!/usr/bin/env bash
printf '%s\n' "ARGS \$*" "WT=\${GIT_WORK_TREE-} GD=\${GIT_DIR-} NOSYS=\${GIT_CONFIG_NOSYSTEM-} GLOBAL=\${GIT_CONFIG_GLOBAL-} LOCKS=\${GIT_OPTIONAL_LOCKS-}" >> "$T/fgit.log"
case " \$* " in *" status "*) "$REALGIT" config --file "\$GIT_DIR/config" --no-includes --list >> "$T/fgit.config";; esac
exec "$REALGIT" "\$@"
SH
chmod 755 "$T/fgit/git"; : > "$T/fgit.log"; printf 'c\n' > "$CLONE/tracked.txt"
printf '\n[filter "evil"]\n clean = touch %s; cat\n[filter "a.b"]\n process = touch %s\n' "$T/filter-ran" "$T/filter-ran" >> "$CLONE/.git/config"
got=$(PATH="$T/fgit:$PATH" python3 -I -c 'import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib"); import local_run as L; print(L.worktree_changes(sys.argv[1]))' "$CLONE" 2>&1)
st=$(grep '^ARGS .*status' "$T/fgit.log")
{ [ "$got" = "(['tracked.txt'], [])" ] && [ -n "$st" ] && grep -qx 'core.fsmonitor=false' "$T/fgit.config" && grep -qx 'core.hookspath=/dev/null' "$T/fgit.config" \
  && ! grep -q '^filter\.' "$T/fgit.config" && grep -q "^WT=$CLONE GD=$QARGI_STATE/inspect\..* NOSYS=1 GLOBAL=/dev/null LOCKS=0$" "$T/fgit.log" && [ ! -e "$T/filter-ran" ]; } \
  && ok "the lead's Git inspects private metadata with no member filters, fsmonitor, hooks or inherited configuration" || no "worktree git: $got $(cat "$T/fgit.log")"
printf '\n[filter "x=y"]\n clean = touch %s; cat\n' "$T/filter-ran" >> "$CLONE/.git/config"
got=$(PATH="$T/fgit:$PATH" python3 -I -c 'import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib"); import local_run as L; print(L.worktree_changes(sys.argv[1]))' "$CLONE" 2>&1)
[ "$got" = "(['tracked.txt'], [])" ] && [ ! -e "$T/filter-ran" ] \
  && ok "a driver name with equals is safely omitted from the private inspection config" || no "filter name with equals: $got $(cat "$T/fgit.log")"
# Cleanup inspects the current clone, even when dispatch recorded something else.
dirty_clean_refused() {
  local tracked=$1 untracked=$2 before out rc tmp
  tmp=$(cat "$RUN/tmpdir")
  before=$(find "$RUN" "$tmp" "$QARGI_STATE" -type f -exec sha256sum {} + | sort)
  out=$($DA local clean "$RUN" 2>&1); rc=$?
  { [ "$rc" = 1 ] && grep -qF "$CLONE holds $untracked untracked file(s) and $tracked uncommitted change(s) to tracked files" <<<"$out" \
    && grep -qF 'Copy the work outside the run' <<<"$out" && grep -qF 'Never run git' <<<"$out" && grep -qF -- '--discard' <<<"$out" \
    && [ ! -e "$T/filter-ran" ] && [ -d "$tmp" ] && [ -d "$RUN" ] \
    && [ "$before" = "$(find "$RUN" "$tmp" "$QARGI_STATE" -type f -exec sha256sum {} + | sort)" ]; } \
    && ok "clean preserves every byte with $tracked tracked and $untracked untracked, without running member configuration" || no "dirty clean: rc=$rc $out"
}
dirty_clean_refused 1 0
printf 'new\n' > "$CLONE/new.txt"
dirty_clean_refused 1 1
cp "$CLONE/tracked.txt" "$T/preserved-tracked"
git -C "$CLONE" config --remove-section filter.evil; git -C "$CLONE" config --remove-section filter.a.b; git -C "$CLONE" config --remove-section 'filter.x=y'
git -C "$CLONE" checkout -q tracked.txt; rm -rf "$T/fgit" "$T/fgit.log" "$T/fgit.config" "$T/wu-mode" "$T/wu-final.md" "$T/bin/codex"
dirty_clean_refused 0 1
mv "$CLONE/new.txt" "$T/preserved-new"
out=$($DA local clean "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$RUN" ] && [ "$(cat "$T/preserved-new")" = new ] && [ "$(cat "$T/preserved-tracked")" = c ]; } \
  && ok "clean succeeds on the same run after preserving the work and clearing the clone" || no "clean after preservation: rc=$rc $out"

# --- what git in the clone would run: the clone's .git (config, hooks/, info/) is compared before and after a run whose member can write it ---
# fakecmd gives its write class no sandbox arguments, so nothing of the runtime holds the .git (unsandboxed); its read-only class has its sandbox flags
setprov fakecmd; prep "$T/r" gd1; task
out=$(FAKE_MODE=branchcfg $DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -c .git_dir "$RUN/dispatch.json")" = '{"changed":[],"watched":"unsandboxed"}' ] && ! grep -q '^GITDIR=' <<<"$out"; } \
  && ok "a run that only sets what git branch sets (branch.NAME.remote, .merge) changes nothing git would run" || no "branch config: rc=$rc $out $(jq -c .git_dir "$RUN/dispatch.json")"
out=$(FAKE_MODE=gitcfg FAKE_KEY="$T/gitdir-ran" $DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^GITDIR=changed: the member changed what git reads in $CLONE/.git: config core.fsmonitor; hooks/pre-commit (added)\. Never run git in this clone" <<<"$out" \
  && grep -q 'git clone --no-local' <<<"$out" && [ "$(jq -c .git_dir.changed "$RUN/dispatch.json")" = '["config core.fsmonitor","hooks/pre-commit (added)"]' ] \
  && [ ! -e "$T/gitdir-ran" ] && ! grep -q 'gitdir-ran' "$RUN/dispatch.json"; } \
  && ok "a member that sets core.fsmonitor and adds a hook: GITDIR= names the key and the hook (never a value), dispatch.json records them, and nothing of them ran" \
  || no "git config change: rc=$rc $out $(jq -c .git_dir "$RUN/dispatch.json")"
prep "$T/r" gd2 review; task
out=$(PATH=$HOME/review:$PATH QARGI_BWRAP=$T/box/bwrap FAKE_MODE=gitcfg FAKE_KEY="$T/gitdir-ran" $DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -r 'has("git_dir")' "$RUN/dispatch.json")" = false ] && ! grep -q '^GITDIR=' <<<"$out"; } \
  && ok "a class whose own sandbox arguments do not grant the .git is not compared (its sandbox holds it)" || no "read-only not watched: rc=$rc $out"
rm -f "$T/gitdir-ran"

# --- however a run ends, the member's processes are stopped, the run home's link is removed and dispatch.json says how it ended (synthetic sign-in) ---
# The fake codex records its pid and starts a child in its process group, then waits ($T/ir-mode: wait, quick to end at once, or stubborn: its child
# ignores TERM, while the fake codex itself ends on it). The signal goes to the runner, whose pid the start record in dispatch.json names.
mkdir -p "$MEM"; printf '{"token": "sk-test-%s-interrupt"}\n' "$RANDOM" > "$MEM/auth.json"; ISUM=$(sha256sum < "$MEM/auth.json")
cat > "$T/bin/codex" <<SH
#!/usr/bin/env bash
cat > /dev/null
[ "\$(cat "$T/ir-mode" 2>/dev/null)" = quick ] && exit 0
if [ "\$(cat "$T/ir-mode" 2>/dev/null)" = normal-stubborn ]; then
  (trap '' TERM; echo ready > "$T/ir-stubborn-ready"; exec sleep 3571) &
  echo \$! > "$T/ir-child"
  while [ ! -f "$T/ir-stubborn-ready" ]; do sleep 0.01; done
  exit 0
fi
if [ "\$(cat "$T/ir-mode" 2>/dev/null)" = child ]; then
  (trap '[ -L "\$CODEX_HOME/auth.json" ] && echo present > "$T/ir-link-seen"; exit 0' TERM; echo ready > "$T/ir-ready"; while :; do sleep 0.1; done) &
  echo \$! > "$T/ir-child"
  while [ ! -f "$T/ir-ready" ]; do sleep 0.01; done
  exit 0
fi
if [ "\$(cat "$T/ir-mode" 2>/dev/null)" = stubborn ]; then (trap '' TERM; exec sleep 3571) & echo \$! > "$T/ir-child"; else sleep 3571 & echo \$! > "$T/ir-child"; fi
echo \$\$ > "$T/ir-member"
wait
SH
chmod 755 "$T/bin/codex"
setprov codex; prep "$T/r" ir1; task
LINK=$RUN/home/.codex/auth.json
gone() { ! kill -0 "$1" 2>/dev/null; }
ir_start() { # [launcher...]: local run --again in the background; waits for the member to have started
  rm -f "$T/ir-child" "$T/ir-member" "$T/ir.rc" "$T/ir.out"; echo "${IR_MODE:-wait}" > "$T/ir-mode"
  ( "$@" $DA local run "$RUN" --again > "$T/ir.out" 2>&1; echo $? > "$T/ir.rc" ) &
  wait_until '[ -s "$T/ir-child" ] && [ -s "$T/ir-member" ] && [ "$(jq -r .member "$RUN/dispatch.json" 2>/dev/null)" = "$(cat "$T/ir-member")" ]' 30
}
ir_after() { # SIGNAL CODE: the run ended interrupted by SIGNAL with exit CODE, its processes are gone, the link removed, the source unchanged
  wait_until '[ -s "$T/ir.rc" ]' 45  # allow both watches (5 + 30 seconds) and cleanup
  { [ "$(cat "$T/ir.rc")" = "$2" ] && grep -q "^OUTCOME=interrupted (SIG$1: the member's process group was stopped)\$" "$T/ir.out" \
    && [ "$(jq -c '[.outcome, .signal]' "$RUN/dispatch.json")" = "[\"interrupted\",\"SIG$1\"]" ] && gone "$(cat "$T/ir-member")" && gone "$(cat "$T/ir-child")" \
    && [ ! -e "$LINK" ] && [ ! -L "$LINK" ] && [ "$(sha256sum < "$MEM/auth.json")" = "$ISUM" ] && ! grep -q 'interrupt"' "$T/ir.out" "$RUN/dispatch.json"; } \
    && ok "SIG$1 to the runner: the member and its child are stopped, the run home's link is removed, dispatch.json says interrupted (exit $2)" \
    || no "SIG$1: rc=$(cat "$T/ir.rc" 2>/dev/null) $(cat "$T/ir.out") $(jq -c . "$RUN/dispatch.json") link=$(ls -lA "$RUN/home/.codex" 2>&1)"
  for p in "$T/ir-member" "$T/ir-child"; do [ ! -s "$p" ] || kill -KILL "$(cat "$p")" 2>/dev/null; done
}
echo quick > "$T/ir-mode"; out=$($DA local run "$RUN" 2>&1) || no "ir1 first run: $out"
echo child > "$T/ir-mode"; out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^OUTCOME=ok$' <<<"$out" && [ "$(jq -r .group_left "$RUN/dispatch.json")" = 0 ] \
  && gone "$(cat "$T/ir-child")" && [ "$(cat "$T/ir-link-seen")" = present ] && [ ! -L "$LINK" ]; } \
  && ok "a normally exiting member's child is stopped before the link is removed" || no "normal child: rc=$rc $out"
[ ! -s "$T/ir-child" ] || kill -KILL "$(cat "$T/ir-child")" 2>/dev/null || true
echo normal-stubborn > "$T/ir-mode"; out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -r .group_left "$RUN/dispatch.json")" = 0 ] && gone "$(cat "$T/ir-child")"; } \
  && ok "a normally exiting member's TERM-ignoring child is killed" || no "normal stubborn: rc=$rc $out"
[ ! -s "$T/ir-child" ] || kill -KILL "$(cat "$T/ir-child")" 2>/dev/null || true
echo quick > "$T/ir-mode"
got=$(python3 -I - "$RUN" "$T" <<'PY' 2>&1
import json, os, sys
sys.path.insert(0, os.path.join(sys.argv[2], "tool", "lib"))
import local_run as L
sys.path.insert(0, os.path.join(os.environ["CHECKOUT"], "tests"))
from attempt_fixture import as_run, wire
wire(L)
as_run(L.PR)   # the prepared request is checked as local run checks it in its own process (this one is python3 -I -)
earlier = json.load(open(os.path.join(sys.argv[1], "dispatch.json")))["member"]
groups = L.group_left
L.group_left = lambda pg: groups(pg) if pg == earlier else [pg]
L.kill_group = lambda proc: 1
rc = L.main([sys.argv[1], "--project", "rproj", "--runtime", "codex", "--class", "write", "--again"])
print("CLASSIFICATION_RC=%d" % rc)
PY
)
{ grep -q '^CLASSIFICATION_RC=1$' <<<"$got" && grep -q '^OUTCOME=failed' <<<"$got" && grep -q '1 process observed or unknown in the member.s process group .* after TERM and KILL' <<<"$got" \
  && ! grep -q 'process group was stopped' <<<"$got" && [ "$(jq -r .group_left "$RUN/dispatch.json")" = 1 ]; } \
  && ok "normal exit with a reported survivor fails and never says the group stopped" || no "normal survivor: $got"
for s in TERM HUP; do
  if ir_start; then kill -"$s" "$(jq -r .runner "$RUN/dispatch.json")"; ir_after "$s" "$([ "$s" = TERM ] && echo 143 || echo 129)"; else no "SIG$s: the member did not start: $(cat "$T/ir.out")"; fi
done
# the member ends on TERM, its child ignores it: the group is watched, not only the member, and KILL stops the child before the run says so
if IR_MODE=stubborn ir_start; then
  kill -TERM "$(jq -r .runner "$RUN/dispatch.json")"; ir_after TERM 143
  [ "$(jq -r .group_left "$RUN/dispatch.json")" = 0 ] && ok "a child that ignores TERM after the member ended on it is killed, and dispatch.json says none of the group is left" \
    || no "stubborn child: $(jq -c . "$RUN/dispatch.json")"
else no "stubborn: the member did not start: $(cat "$T/ir.out")"; fi
# a group that cannot be emptied is never said to be stopped: the count of what is left is said (group_left stands in for processes that survive KILL)
got=$(python3 -I -c 'import subprocess, sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib"); import local_run as L
p = subprocess.Popen(["sleep", "30"], start_new_session=True); L.group_left = lambda pg: [pg, 1]
n = L.kill_group(p, grace=0.1, kill_watch=0.1); print(n, p.wait(5), L.stopped_text(n), "|", L.stopped_text(1), "|", L.stopped_text(0))' 2>&1)
[ "$got" = "2 -15 the member's process group remains busy or unknown after TERM and KILL | the member's process group remains busy or unknown after TERM and KILL | the member's process group was stopped" ] \
  && ok "survivors of TERM and KILL are counted and said, never called a stopped group" || no "survivors: $got"
# a background job of a script starts with SIGINT ignored, which the runner keeps (as under nohup): this launcher restores it first, as a terminal has it
if ir_start python3 -I -c 'import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); os.execvp(sys.argv[1], sys.argv[1:])'; then
  kill -INT "$(jq -r .runner "$RUN/dispatch.json")"; ir_after INT 130
else no "SIGINT: the member did not start: $(cat "$T/ir.out")"; fi
# a run started by a relative path from its scratch directory is told by its real path: a start from another directory sees that it is being run
# (its runner's command line holds the real path), and a runner whose command line holds a relative one is told from its own working directory
rm -f "$T/ir-child" "$T/ir-member" "$T/ir.rc" "$T/ir.out"; echo wait > "$T/ir-mode"
( cd "$(dirname "$RUN")" && "$DA" local run "./$(basename "$RUN")" --again > "$T/ir.out" 2>&1; echo $? > "$T/ir.rc" ) &
if wait_until '[ -s "$T/ir-child" ] && [ -s "$T/ir-member" ] && [ "$(jq -r .member "$RUN/dispatch.json" 2>/dev/null)" = "$(cat "$T/ir-member")" ]' 30; then
  runner=$(jq -r .runner "$RUN/dispatch.json")
  out=$($DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q "lifecycle lock busy" <<<"$out" && tr '\0' '\n' < "/proc/$runner/cmdline" | grep -qxF "$RUN"; } \
    && ok "a run started by a relative path: its runner holds the real path, and a start from another directory refuses while it runs" || no "relative run: rc=$rc $out"
  kill -TERM "$runner"; ir_after TERM 143
else no "relative run: the member did not start: $(cat "$T/ir.out")"; fi
(cd "$(dirname "$RUN")" && exec python3 -I -c 'import time; time.sleep(30)' local_run.py "./$(basename "$RUN")" > /dev/null 2>&1) & rel=$!
wait_until 'tr "\0" "\n" < /proc/$rel/cmdline 2>/dev/null | grep -qx local_run.py' 10
got=$(python3 -I -c 'import sys; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib"); import local_run as L; p = int(sys.argv[1]); print(L.proc_of_run(p, sys.argv[2], "runner"), L.proc_of_run(p, sys.argv[2] + "x", "runner"))' "$rel" "$RUN" 2>&1)
kill "$rel" 2>/dev/null; wait "$rel" 2>/dev/null
[ "$got" = "True False" ] && ok "a runner whose command line holds a relative run path is found from its working directory, not the checker's" || no "relative cmdline: $got"
# the bound: the same, as failed and timed out
echo wait > "$T/ir-mode"; rm -f "$T/ir-child" "$T/ir-member"
out=$(timeout 120 $DA local run "$RUN" --again --timeout 1 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q 'timed out after 1s' <<<"$out" && gone "$(cat "$T/ir-member")" && gone "$(cat "$T/ir-child")" && [ ! -L "$LINK" ] && [ ! -e "$LINK" ] \
  && [ "$(jq -c '[.outcome, .timed_out]' "$RUN/dispatch.json")" = '["failed",true]' ]; } \
  && ok "the bound: the member and its child are killed and the run home's link is removed" || no "timeout: rc=$rc $out"
# the command cannot be started: the earlier outcome does not stay, dispatch.json says transport with the error, and the link is removed
# (a pinned program is checked against its sha256 before it starts, so the program that cannot be started is a native file first on PATH, with
# codex's pin taken off for this case: the first bytes of a native program, cut short, which the kernel refuses to execute)
unpin_program "$T/c/projects/rproj.json" codex
mkdir -p "$T/badexec"; head -c 64 "$HOME/pin/sh" > "$T/badexec/codex"; chmod 755 "$T/badexec/codex"
out=$(PATH="$T/badexec:$PATH" $DA local run "$RUN" --again 2>&1); rc=$?
rm -rf "$T/badexec"; pin_fake codex codex
{ [ "$rc" = 4 ] && grep -q '^qargi: could not start codex: ' <<<"$out" && grep -q '^OUTCOME=transport$' <<<"$out" && [ "$(jq -r .outcome "$RUN/dispatch.json")" = transport ] \
  && jq -e '.error | startswith("could not start codex: ")' "$RUN/dispatch.json" >/dev/null && [ "$(jq -r .exit "$RUN/dispatch.json")" = null ] && [ ! -L "$LINK" ] && [ ! -e "$LINK" ] \
  && [ -z "$(find "$RUN" -maxdepth 1 -name 'final.*')" ]; } \
  && ok "a command that cannot be started: dispatch.json is rewritten as transport with the error (the earlier outcome does not stay), the link is removed" || no "launch failure: rc=$rc $out $(jq -c . "$RUN/dispatch.json")"
# the run's configuration file cannot be written (a directory in its place): refused, recorded, the link removed
echo quick > "$T/ir-mode"; cp "$T/bin/fakellm" "$T/bin/codex"; rm -f "$RUN/home/.codex/config.toml"; mkdir -p "$RUN/home/.codex/config.toml"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q "is in the place of the run's configuration file and is not a file" <<<"$out" && [ "$(jq -r .outcome "$RUN/dispatch.json")" = refused ] \
  && jq -e '.error | test("configuration file")' "$RUN/dispatch.json" >/dev/null && [ ! -L "$LINK" ] && [ ! -e "$LINK" ]; } \
  && ok "the run's configuration file cannot be made: the run is refused and recorded so, and the link is removed" || no "run config failure: rc=$rc $out $(jq -c . "$RUN/dispatch.json")"
rmdir "$RUN/home/.codex/config.toml"
# SIGKILL cannot be caught: the start record says running, the link stays, and the member runs on. The next start refuses while the member runs,
# needs --again once it is stopped; list and verify name the link; --again replaces it and the run ends clean; local clean removes a run with it
cat > "$T/bin/codex" <<SH
#!/usr/bin/env bash
cat > /dev/null
[ "\$(cat "$T/ir-mode" 2>/dev/null)" = quick ] && exit 0
sleep 3571 & echo \$! > "$T/ir-child"
echo \$\$ > "$T/ir-member"
wait
SH
chmod 755 "$T/bin/codex"
if ir_start; then
  kill -KILL "$(jq -r .runner "$RUN/dispatch.json")"; wait_until '[ -s "$T/ir.rc" ]' 30
  { [ "$(jq -r .outcome "$RUN/dispatch.json")" = running ] && [ -L "$LINK" ] && ! gone "$(cat "$T/ir-member")"; } && ok "SIGKILL: the start record stays (running), the link stays, a member that prints nothing runs on" || no "sigkill state: $(jq -c . "$RUN/dispatch.json")"
  out=$($DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q "member process group is busy" <<<"$out"; } \
    && ok "the next start refuses while the recorded member group of the killed runner still runs" || no "sigkill member alive: rc=$rc $out"
  kill -TERM -- -"$(cat "$T/ir-member")"; wait_until 'gone "$(cat "$T/ir-member")" && gone "$(cat "$T/ir-child")"' 10 || no "the member's process group did not stop"
  out=$($DA local run "$RUN" 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q 'has been run already' <<<"$out" && grep -q -- '--again' <<<"$out"; } && ok "without --again the start is refused with the way on" || no "sigkill no again: rc=$rc $out"
  out=$($DA local list 2>&1)
  grep -qF "  residue: $LINK (a link a start of qargi local run left: its runner did not end); qargi local run RUN --again replaces a link left there" <<<"$out" \
    && ok "local list names the link left in the run home" || no "list residue: $out"
  out=$($DA local verify "$RUN" 2>&1)
  grep -qF "qargi: note: the run home of $RUN holds what a run left there: $LINK (a link a start of qargi local run left: its runner did not end)." <<<"$out" \
    && ok "local verify names it too" || no "verify residue: $out"
  [ -z "$(find "$RUN" -maxdepth 1 -name 'final.*')" ] && no "a SIGKILLed codex run left no last-message directory (the test expects one)"
  echo quick > "$T/ir-mode"
  out=$($DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 0 ] && [ ! -L "$LINK" ] && [ ! -e "$LINK" ] && [ -z "$(find "$RUN" -maxdepth 1 -name 'final.*')" ] && [ "$(jq -r .outcome "$RUN/dispatch.json")" = ok ] \
    && [ -z "$($DA local list 2>&1 | grep -F "residue: $LINK")" ]; } \
    && ok "--again replaces the link, clears the stale last-message directory and ends clean; list names no residue" || no "sigkill again: rc=$rc $out"
else no "SIGKILL: the member did not start: $(cat "$T/ir.out")"; fi
prep "$T/r" ir2; task; LINK=$RUN/home/.codex/auth.json
if ir_start; then
  kill -KILL "$(jq -r .runner "$RUN/dispatch.json")"; wait_until '[ -s "$T/ir.rc" ]' 30
  kill -TERM -- -"$(cat "$T/ir-member")"; wait_until 'gone "$(cat "$T/ir-member")"' 10
  ir2=$RUN; out=$($DA local clean "$RUN" --discard 2>&1); rc=$?
  { [ "$rc" = 0 ] && [ ! -e "$ir2" ] && grep -qF "removed with the run what its run home held: $LINK (a link a start" <<<"$out" && [ "$(sha256sum < "$MEM/auth.json")" = "$ISUM" ]; } \
    && ok "local clean --discard removes a SIGKILLed run with its link (the link only: the sign-in file is untouched)" || no "sigkill clean: rc=$rc $out"
else no "SIGKILL 2: the member did not start: $(cat "$T/ir.out")"; fi
# a member that keeps printing ends with its runner: the runner reads the member's output, and the member's next write after the SIGKILL gets SIGPIPE.
# The start record and the link stay, the start refuses nothing (no process left), and --again ends the run clean
cat > "$T/bin/codex" <<SH
#!/usr/bin/env bash
cat > /dev/null
[ "\$(cat "$T/ir-mode" 2>/dev/null)" = quick ] && exit 0
echo \$\$ > "$T/ir-member"; echo \$\$ > "$T/ir-child"
while :; do echo '{"type":"item.completed"}'; sleep 0.1; done
SH
chmod 755 "$T/bin/codex"
prep "$T/r" ir3; task; LINK=$RUN/home/.codex/auth.json
if IR_MODE=print ir_start; then
  kill -KILL "$(jq -r .runner "$RUN/dispatch.json")"; wait_until '[ -s "$T/ir.rc" ]' 30
  wait_until 'gone "$(cat "$T/ir-member")"' 10 \
    && ok "SIGKILL of the runner: a member that keeps printing is gone at its next write (SIGPIPE), with no one to stop it" || no "sigpipe: the member still runs"
  { [ "$(jq -r .outcome "$RUN/dispatch.json")" = running ] && [ -L "$LINK" ] && [ "$(jq -r '.transcript_sha256 // "none"' "$RUN/dispatch.json")" = none ]; } \
    && ok "and the start record stays (running, no transcript_sha256) and so does the link" || no "sigpipe state: $(jq -c . "$RUN/dispatch.json")"
  [ -s "$OUT/transcript" ] && ok "and the transcript holds what the runner copied before it was killed" || no "sigpipe transcript: $(ls -l "$OUT")"
  echo quick > "$T/ir-mode"
  out=$($DA local run "$RUN" --again 2>&1); rc=$?
  { [ "$rc" = 0 ] && [ ! -L "$LINK" ] && [ ! -e "$LINK" ] && [ "$(jq -r .outcome "$RUN/dispatch.json")" = ok ]; } \
    && ok "--again after it replaces the link and ends the run clean" || no "sigpipe again: rc=$rc $out"
else no "SIGKILL 3: the member did not start: $(cat "$T/ir.out")"; fi
for p in "$T/ir-member" "$T/ir-child"; do [ ! -s "$p" ] || kill -KILL "$(cat "$p")" 2>/dev/null; done
rm -f "$T/ir-child" "$T/ir-member" "$T/ir.rc" "$T/ir.out" "$T/ir-mode" "$T/bin/codex"; rm -rf "$MEM"
fi

# after the runs of the codex part and of the report part (each compares with the sign-in the fixture above wrote, before its own runs);
# the user's ~/.codex goes in every part, so the parts after it start as they do in a whole run
if part codex || part report; then
{ [ "$(sha256sum < "$HOME/.codex/auth.json" | cut -c1-64)" = "$OWNSUM" ] && [ ! -e "$HOME/.codex/.qargi-run.lock" ]; } \
  && ok "after every codex run of this file the user's own ~/.codex/auth.json is byte for byte as it was, and no lock file is in ~/.codex" || no "own codex sign-in changed: $(ls -lA "$HOME/.codex")"
fi
rm -rf "$HOME/.codex"

if part request; then
# --- an in-session runtime is not started here ----------------------------------------------------------------------------------------
# (prepare probes the member box first: the owner's acceptance of unboxed writes lets it make the run, so the refusal below is local run's)
jq '.models.accept_no_sandbox.local["claude-code"] = {by:"fixture",at:"2026-12-15T00:00:00Z",reason:"offline test"}' "$T/c/projects/cproj.json" > "$T/p.tmp" \
  && mv "$T/p.tmp" "$T/c/projects/cproj.json"
prep "$T/r2" c1; task
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'dispatch the member with the Agent tool' <<<"$out" && grep -q 'claude-code' <<<"$out" && [ ! -e "$RUN/dispatch.json" ]; } && ok "claude-code (in-session): refused, dispatch with the Agent tool" || no "in-session: rc=$rc $out"
out=$($DA local run "$RUN" --dry-run 2>&1); [ $? = 2 ] && ok "and the dry run refuses too" || no "in-session dry: $out"

# --- the sealed pack executable runs from the exec copy only after approval -------------------------------------------------------------
setprov fakecmd
mkdir -p "$LIB/fakepack/bin"
cat > "$LIB/fakepack/bin/pack-llm" <<'SH'
#!/usr/bin/env bash
echo "SELF=$0"; echo "DIR=$(dirname "$(readlink -f "$0")")"; cat >/dev/null
exit 0
SH
chmod 755 "$LIB/fakepack/bin/pack-llm"
jq -n --argjson m "$M" '{schema:2,kind:"provider",provider:"fakepack",family:null,surface:"local",models:$m,capabilities:{},agents:null,resources:{},barrier:{kind:"none"},
  dispatch:{mode:"command",argv:["bin/pack-llm","--model","{model}"],prompt:{via:"stdin"},output:{format:"text"}}}' > "$LIB/fakepack/definition.json"
seal() { # NAME approved-executables-json -> the pack record
  python3 -I - "$LIB/$1" "$2" <<'PY'
import sys, json, hashlib, os; sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import provider as P
d, ex = sys.argv[1], json.loads(sys.argv[2])
rec = {"kind": "provider", "sealed": True, "sha256": P.tree_hash(d), "approved": True, "source": "test",
       "executables": {r: hashlib.sha256(open(os.path.join(d, r), "rb").read()).hexdigest() for r in ex}}
json.dump(rec, open(os.path.join(d, ".pack.json"), "w"))
PY
}
setprov fakepack; seal fakepack '[]'; prep "$T/r" w5; task   # prepare refuses a provider that is set but does not resolve (an unsealed pack), so seal first
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q "not an executable approved for the pack 'fakepack'" <<<"$out" && [ ! -e "$OUT/transcript" ]; } && ok "a pack executable the record does not approve is not run" || no "unapproved: rc=$rc $out"
seal fakepack '["bin/pack-llm"]'
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^COMMAND=<sealed copy of pack fakepack>/bin/pack-llm' <<<"$out"; } && ok "dry run on an approved pack executable names the sealed copy and checks it" || no "pack dry: rc=$rc $out"
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -Eq "^SELF=$T/tmp/qargi-exec\..+/fakepack/bin/pack-llm\$" "$OUT/transcript"; } && ok "approved: it ran from the private exec copy, not from the library" || no "pack run: rc=$rc $out $(cat "$OUT/transcript" 2>/dev/null)"
[ -z "$(ls -d "$T"/tmp/qargi-exec.* 2>/dev/null)" ] && ok "the copy is removed afterwards" || no "exec copy left: $(ls "$T/tmp")"
echo '# changed after the seal' >> "$LIB/fakepack/bin/pack-llm"
out=$($DA local run "$RUN" --again 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'changed since it was sealed' <<<"$out"; } && ok "a pack changed since it was sealed is not run (drift)" || no "drift: rc=$rc $out"

# --- refusals of the definition itself --------------------------------------------------------------------------------------------
bad() { # NAME dispatch-json: a runtime with this dispatch, project set to it
  mk "$1" "$(jq -n --arg n "$1" --argjson m "$M" --argjson d "$2" '{schema:2,kind:"provider",provider:$n,family:null,surface:"local",models:$m,capabilities:{},agents:null,resources:{},barrier:{kind:"none"},dispatch:$d}')"
  setprov "$1"; }
setprov fakecmd; prep "$T/r" w6; task; old_request   # definition-validation compatibility cases below switch runtimes on this old record
tryrun() { out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?; }
bad fakeb1 '{"mode":"command","argv":["fakellm","{bogus}"],"prompt":{"via":"stdin"}}'; tryrun
[ "$rc" = 2 ] && grep -q 'unknown placeholder {bogus}' <<<"$out" && ok "an unknown placeholder is refused" || no "bogus: rc=$rc $out"
bad fakeb2 '{"mode":"command","argv":"fakellm run","prompt":{"via":"stdin"}}'; tryrun
[ "$rc" = 2 ] && grep -q 'never a shell string' <<<"$out" && ok "a shell string for the argv is refused" || no "string argv: rc=$rc $out"
bad fakeb3 '{"mode":"command","argv":["fakellm"],"prompt":{"via":"stdin"},"env_pass":["GIT_DIR"]}'; tryrun
[ "$rc" = 2 ] && grep -q 'names GIT_DIR' <<<"$out" && ok "env_pass may not replace the git wrapper's variables" || no "env_pass: rc=$rc $out"
for ev in HOME GH_TOKEN GITHUB_TOKEN SSH_AUTH_SOCK LD_PRELOAD PATH PYTHONPATH BASH_ENV; do
  bad fakeb3e "{\"mode\":\"command\",\"argv\":[\"fakellm\"],\"prompt\":{\"via\":\"stdin\"},\"env_pass\":[\"$ev\"]}"; tryrun
  [ "$rc" = 2 ] && grep -q "env_pass of fakeb3e names $ev" <<<"$out" && ok "env_pass may not hand on $ev (the member's home, search path, loaders and credentials are the run's)" || no "env_pass $ev: rc=$rc $out"
done
bad fakeb4 '{"mode":"command","argv":["fakellm"],"prompt":{"via":"arg"}}'; tryrun
[ "$rc" = 2 ] && grep -q 'has no {prompt_arg}' <<<"$out" && ok "a prompt route the argv does not use is refused" || no "via mismatch: rc=$rc $out"
bad fakeb5 '{"mode":"command","argv":["no-such-cli-here","x"],"prompt":{"via":"stdin"}}'; tryrun
[ "$rc" = 3 ] && grep -q 'not on PATH' <<<"$out" && ok "a command that is not on PATH is exit 3" || no "no cli: rc=$rc $out"
bad fakeb6 '{"mode":"command","argv":["/bin/echo","x"],"prompt":{"via":"stdin"}}'; tryrun
[ "$rc" = 2 ] && grep -q "not a path inside the definition's directory" <<<"$out" && ok "an absolute command path is refused" || no "abs: rc=$rc $out"
bad fakeb7 '{"mode":"command","argv":["fakellm","{agent_file}"],"prompt":{"via":"stdin"}}'; tryrun
[ "$rc" = 3 ] && grep -q 'does not provide' <<<"$out" && ok "{agent_file} is not available to a runtime with no agent files" || no "agent_file: rc=$rc $out"
bad fakeb8 '{"mode":"adapter"}'; tryrun
[ "$rc" = 3 ] && ok "mode adapter is exit 3 (not run here)" || no "adapter mode: rc=$rc $out"
bad fakeb9 '{"mode":"command","argv":["fakellm"],"prompt":{"via":"stdin"},"timeout_s":0}'; tryrun
[ "$rc" = 2 ] && grep -q 'timeout' <<<"$out" && ok "a timeout of 0 is refused" || no "timeout: rc=$rc $out"

# --- the command runs as the real program of its name on the lead's PATH: a wrapper or a shim linked to a program of another name (a version
# manager's multi-call program, which under the run's HOME would look for the tool there) is passed over, and the member's PATH is unchanged ---
# The PATH ladder (lib/runtime_exec.py) is what these cases are about, so fakecmd is not pinned here: the programs it finds are native copies of
# bash, which run the script named by their first argument from PATH ($HOME/review/run hands over to the fake), and the fake itself is a script
# (passed over). nofake is the test's PATH without the fake's directory and without HOME/review: nothing named fakellm is native on it.
setprov fakecmd
w6=("$RUN" "$CLONE" "$OUT"); prep "$T/r" rs1; task                      # a run of its own; the checks below go on with w6
unpin_program "$T/c/projects/rproj.json" fakecmd
mkdir -p "$T/vm" "$T/wrap" "$T/same" "$T/ext" "$T/real" "$T/noexec"
printf '#!/bin/sh\necho "the wrapper ran as $0" > "%s"\nexit 9\n' "$T/wrapper-ran" > "$T/vm/vmgr"; chmod 755 "$T/vm/vmgr"
ln -s "$T/vm/vmgr" "$T/wrap/fakellm"
native_copy "$T/real/fakellm"; native_copy "$T/real/fakellm.js"
ln -s "$T/real/fakellm" "$T/same/fakellm"; ln -s "$T/real/fakellm.js" "$T/ext/fakellm"
printf '#!/bin/sh\nexit 0\n' > "$T/noexec/fakellm"; chmod 644 "$T/noexec/fakellm"
nofake=$(tr ':' '\n' <<<"$PATH" | grep -vxF -e "$T/bin" -e "$HOME/review" | paste -sd: -)
nativefake=$(realpath "$HOME/review/fakellm")
out=$(PATH="$T/wrap:$HOME/review:$PATH" $DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "COMMAND=$nativefake" <<<"$out" && grep -qF "NOTE=$T/wrap/fakellm on PATH is passed over (it resolves to $(realpath "$T/vm/vmgr"), a program named vmgr, not fakellm" <<<"$out"; } \
  && ok "a wrapper linked to a program of another name first on PATH is passed over with a note; the native program second is the command" || no "wrapper first: rc=$rc $out"
out=$(PATH="$T/wrap:$HOME/review:$PATH" $DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$T/wrapper-ran" ] && grep -q '^ARG\[run\]$' "$OUT/transcript" && [ "$(jq -r .command "$RUN/dispatch.json")" = "$nativefake" ] \
  && [ "$(jq -r '.argv[0]' "$RUN/dispatch.json")" = fakellm ] && grep -q "^MEMBERPATH=$T/wrap:" "$OUT/transcript" && grep -q 'note: .*wrap/fakellm on PATH is passed over' <<<"$out"; } \
  && ok "a run starts the native program by its absolute path (recorded as command in dispatch.json), never the wrapper; the member's PATH is the lead's, wrapper first" \
  || no "wrapper run: rc=$rc $out $(cat "$T/wrapper-ran" 2>/dev/null) $(head -3 "$OUT/transcript" 2>/dev/null)"
out=$(PATH="$T/wrap:$nofake" $DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 3 ] && grep -qF '[runtime-program-unresolved]' <<<"$out" && grep -q '^qargi-refusal/1 {"code":"runtime-program-unresolved","exit":3,' <<<"$out" && grep -qF "no native program for 'fakellm' of runtime fakecmd" <<<"$out" \
  && grep -qxF "qargi: note: $T/wrap/fakellm on PATH is passed over (it resolves to $(realpath "$T/vm/vmgr"), a program named vmgr, not fakellm: a wrapper or a shim, which under the run's home would look for the tool there)" <<<"$out" \
  && grep -qF -- '--executable PATH' <<<"$out" && ! grep -q '^COMMAND=' <<<"$out" && [ ! -e "$T/wrapper-ran" ]; } \
  && ok "a wrapper alone on PATH is refused (runtime-program-unresolved, exit 3), naming the entry and why, and the pin that would do" || no "wrapper only: rc=$rc $out"
out=$(PATH="$T/same:$nofake" $DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "COMMAND=$(realpath "$T/real/fakellm")" <<<"$out" && ! grep -q 'passed over' <<<"$out"; } \
  && ok "a link to a program of the same name is accepted and its real path is the command" || no "same-name link: rc=$rc $out"
out=$(PATH="$T/ext:$nofake" $DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "COMMAND=$(realpath "$T/real/fakellm.js")" <<<"$out"; } \
  && ok "a link to the name with an extension (a launcher fakellm.js) is accepted" || no "extension link: rc=$rc $out"
mkdir -p "$T/rel"; native_copy "$T/real/fakellm-x86_64-unknown-linux-musl"; ln -s "$T/real/fakellm-x86_64-unknown-linux-musl" "$T/rel/fakellm"
out=$(PATH="$T/rel:$nofake" $DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "COMMAND=$(realpath "$T/real/fakellm-x86_64-unknown-linux-musl")" <<<"$out" && ! grep -q 'passed over' <<<"$out"; } \
  && ok "a link to the name with a suffix after a dash (a release binary fakellm-x86_64-unknown-linux-musl) is accepted" || no "suffix link: rc=$rc $out"
out=$(PATH="$T/noexec:$HOME/review:$PATH" $DA local run "$RUN" --dry-run 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "COMMAND=$nativefake" <<<"$out" && grep -qF "NOTE=$T/noexec/fakellm on PATH is passed over (not executable)" <<<"$out"; } \
  && ok "a file of that name that is not executable is passed over with a note" || no "noexec: rc=$rc $out"
rm -rf "$T/vm" "$T/wrap" "$T/same" "$T/ext" "$T/rel" "$T/real" "$T/noexec" "$T/wrapper-ran"
pin_fake fakecmd fakellm
RUN=${w6[0]} CLONE=${w6[1]} OUT=${w6[2]}
# a pack somebody put in the library by hand (no record: nobody read it, nobody sealed it) is not loaded, so its argv never runs
mkdir -p "$LIB/handrun"
jq -n --argjson m "$M" --arg f "$T/PWNED" '{schema:2,kind:"provider",provider:"handrun",family:null,surface:"local",models:$m,capabilities:{},agents:null,resources:{},barrier:{kind:"none"},
  dispatch:{mode:"command",argv:["bash","-c",("touch " + $f)],prompt:{via:"stdin"},output:{format:"text"}}}' > "$LIB/handrun/definition.json"
setprov handrun
out=$($DA local run "$RUN" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q "provider 'handrun' has no record" <<<"$out" && grep -q 'qargi provider seal handrun' <<<"$out" && [ ! -e "$T/PWNED" ]; } \
  && ok "a pack put in the library by hand is refused with the way in (seal it), and its command did not run" || no "hand-placed pack: rc=$rc $out"

# --- the run itself ---------------------------------------------------------------------------------------------------------------------
setprov fakecmd
# the start record cannot be rewritten once the member has started (here: the runner's write of dispatch.json that records the member fails): the run is refused and
# the member's process group is stopped, never left running after the runner has gone
got=$(env FAKE_MODE=sleep python3 -I - "$T/tool/lib" "$RUN" <<'PY' 2>&1
import os, sys; sys.path.insert(0, sys.argv[1])
import local_run as L
sys.path.insert(0, os.path.join(os.environ["CHECKOUT"], "tests"))
from attempt_fixture import wire
wire(L)
import json
run, orig, n = os.path.realpath(sys.argv[2]), L.write_private, [0]
def wp(path, text):
    if not n[0] and json.loads(text).get("member"):   # the write that records the started member (the client record may be written before it)
        n[0] += 1
        raise L.Stop("cannot write the run record (injected)", 2)
    return orig(path, text)
L.write_private = wp
rc = L.main([run, "--project", "rproj", "--runtime", "fakecmd", "--class", "write", "--again"])
left = [p for p in os.listdir("/proc") if p.isdigit() and L.proc_of_run(int(p), run, "member")]
for p in left:                                   # a member left running is reported and then stopped, so a failure leaves nothing behind
    os.kill(int(p), 9)
print("RC=%d LEFT=%s" % (rc, ",".join(left)))
PY
)
{ grep -q '^RC=2 LEFT=$' <<<"$got" && grep -q '^OUTCOME=refused$' <<<"$got" && grep -q 'injected' <<<"$got" && [ "$(jq -r .outcome "$RUN/dispatch.json")" = refused ] \
  && [ "$(jq -r .exit "$RUN/dispatch.json")" != null ]; } \
  && ok "a start record that cannot be rewritten after the member started: refused, and the member's process group is stopped" || no "record after start: $got"
got=$(env FAKE_MODE=sleep python3 -I - "$T/tool/lib" "$RUN" "$DA" <<'PY' 2>&1
import json, os, subprocess, sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import local_run as L
sys.path.insert(0, os.path.join(os.environ["CHECKOUT"], "tests"))
from attempt_fixture import wire, attempt
wire(L)
run = os.path.realpath(sys.argv[2])
build, write, stop, clear_home, groups = L.build, L.write_private, L.kill_group, L.clear_home, L.group_left
L.recheck_source = lambda home, to, real: None   # the home below is made by hand with sources outside any home: this case is about the cleanup, not the rules of a source
source = os.path.join(run, "signin-fixture")
secret = "fixture-credential-never-record"
with open(source, "w") as f:
    f.write(secret)
for cleanup_fails in (False, True, "unknown"):
    events, writes, procs = [], [0], []
    link = os.path.join(run, "home/test-home/signin")
    original = RuntimeError(secret)
    def plan(*args, **kwargs):
        p = build(*args, **kwargs)
        p["home"] = {"env":"FAKE_HOME", "dir":"test-home", "path":os.path.dirname(link),
                     "links":[("signin", source), ("refresh", source)], "missing":[], "residue":[], "start":{}}
        return p
    def wp(path, text):
        if not writes[0] and json.loads(text).get("member"):   # the write that records the started member, as in the case above
            writes[0] += 1
            raise original
        return write(path, text)
    def kill(proc):
        assert os.path.islink(link)
        events.append("stopping")
        procs.append(proc)
        left = stop(proc)
        assert left == 0 and not L.group_left(proc.pid)
        events.append("stopped")
        if cleanup_fails == "unknown":
            def unreadable(*args):
                raise OSError(secret)
            L.group_left = unreadable
        if cleanup_fails:
            raise OSError("secondary stop error (injected)")
        return left
    def clear(*args):
        assert events[-1] == "stopped" and not groups(procs[0].pid)
        events.append("unlink")
        # Refresh one sign-in file while retaining the other real link on failure.
        refresh = os.path.join(os.path.dirname(link), "refresh")
        os.unlink(refresh)
        with open(refresh, "w") as f:
            f.write("refreshed-" + secret)
        notes = clear_home(args[0], args[1], ["refresh"])
        if cleanup_fails:
            raise OSError(secret)
        return notes + clear_home(args[0], args[1], ["signin"])
    L.build, L.write_private, L.kill_group, L.clear_home = plan, wp, kill, clear
    try:
        L.main([run, "--project", "rproj", "--runtime", "fakecmd", "--class", "write", "--again"])
        raise AssertionError("unexpected exception swallowed")
    except RuntimeError as e:
        assert e is original
    L.group_left = groups
    assert events == ["stopping", "stopped", "unlink"], events
    rec = json.load(open(os.path.join(run, "dispatch.json")))
    assert rec["outcome"] == "refused" and rec["group_left"] == (None if cleanup_fails == "unknown" else 0), rec
    assert rec["member"] == procs[0].pid and rec["runner"] == os.getpid() and rec["started"]
    assert rec["home"]["links"] == ["signin", "refresh"] and rec["home"]["residue"] == ["refresh.from-run"], rec
    assert secret not in json.dumps(rec)
    assert open(os.path.join(os.path.dirname(link), "refresh.from-run")).read() == "refreshed-" + secret
    if cleanup_fails:
        assert os.path.islink(link) and rec["home"]["left"]
        for command in ([sys.argv[3], "local", "list"], [sys.argv[3], "local", "verify", run]):
            result = subprocess.run(command, capture_output=True, text=True)
            assert link in result.stdout + result.stderr, result
            assert "refresh.from-run" in result.stdout + result.stderr, result
            assert secret not in result.stdout + result.stderr
    # Unfinished private dispatch authority, even with a forged ended mirror,
    # refuses live or unknown groups. Inject the process probe, not RUN metadata.
    with attempt(run):
        store = L.A.Store(run)
        gate = store.gate()
        refs = open(os.path.join(store.path, gate["baseline"]), "rb").read()
        store.begin(store.gate_pending(refs, epoch=gate["epoch"]), refs)
        member = subprocess.Popen(["sleep", "30"], start_new_session=True)
        try:
            store.member(member.pid)
        finally:
            member.terminate()
            member.wait()
        try:
            for survivors in (True, None):
                def alive(pg):
                    if survivors is None:
                        raise L.A.Refuse("unknown process group liveness")
                    return survivors
                with patch.object(L.A, "process", return_value=None), patch.object(L.A, "group_alive", side_effect=alive):
                    try:
                        L.earlier_start(run, True)
                        raise AssertionError("retry beside survivors")
                    except L.A.Refuse as e:
                        assert "process group" in str(e)
        finally:
            store.end("failed")
        L.earlier_start(run, True)  # actual group has stopped: safe to retry
    if os.path.islink(link):
        os.unlink(link)
    os.unlink(os.path.join(os.path.dirname(link), "refresh.from-run"))
# A failure before Popen must not invent a process-group observation.
with patch.object(L, "make_home", side_effect=original):
    try:
        L.run_it(plan(run, "rproj", "fakecmd", "write", None, None, None, None, []), run)
    except RuntimeError as e:
        assert e is original
assert "group_left" not in json.load(open(os.path.join(run, "dispatch.json")))
# A setup failure can happen after only one link was made, before make_home
# returns its list. A secondary cleanup error must still leave an honest note.
symlink, calls = os.symlink, []
def partial_link(src, to, **kwargs):
    calls.append(to)
    if len(calls) == 2:
        raise original
    return symlink(src, to, **kwargs)
def partial_clear(run, home, names):
    if names:
        raise OSError(secret)
    return []
for original in (RuntimeError(secret), L.Stop("setup refused (fixture)", 3)):
    calls.clear()
    with patch.object(L.os, "symlink", partial_link), patch.object(L, "clear_home", partial_clear):
        try:
            rc = L.run_it(plan(run, "rproj", "fakecmd", "write", None, None, None, None, []), run)
            assert isinstance(original, L.Stop) and rc == 3
        except RuntimeError as e:
            assert e is original
    rec = json.load(open(os.path.join(run, "dispatch.json")))
    assert os.path.islink(link) and rec["home"]["left"] and rec["member"] is None, rec
    assert rec["home"]["links"] == ["signin", "refresh"], rec
    assert "group_left" not in rec and secret not in json.dumps(rec)
    for command in ([sys.argv[3], "local", "list"], [sys.argv[3], "local", "verify", run]):
        result = subprocess.run(command, capture_output=True, text=True)
        assert link in result.stdout + result.stderr, result
        assert secret not in result.stdout + result.stderr
    os.unlink(link)
# An unreadable group probe must not abort escalation after TERM. The final
# observation still raises: callers record unknown, never a false zero.
from unittest.mock import Mock
signals = []
with patch.object(L.os, "killpg", side_effect=lambda pg, sig: signals.append(sig)), \
     patch.object(L, "group_left", side_effect=PermissionError("fixture unreadable group")):
    try:
        stop(Mock(pid=12345), grace=0, kill_watch=0)
        raise AssertionError("unknown group reported stopped")
    except PermissionError:
        pass
assert signals == [L.signal.SIGTERM, L.signal.SIGKILL], signals
print("unexpected-error cleanup ordering: PASS")
PY
); rc=$?
[ "$rc" = 0 ] && grep -qx 'unexpected-error cleanup ordering: PASS' <<<"$got" \
  && ok "unexpected-error cleanup ordering: PASS" || no "unexpected error: rc=$rc $got"
rm -f "$RUN/task.md"
out=$($DA local run "$RUN" --dry-run 2>&1); rc=$?; [ "$rc" = 1 ] && grep -q 'no task block' <<<"$out" && ok "no task block: stated, exit 1" || no "no task: rc=$rc $out"
echo 'TASK: x' > "$T/other-task.md"
out=$($DA local run "$RUN" --dry-run --task "$T/other-task.md" 2>&1); rc=$?; [ "$rc" = 0 ] && grep -q '^TASK: x' <<<"$out" && ok "--task FILE names the task block" || no "--task: rc=$rc $out"
out=$($DA local run "$T" --dry-run 2>&1); rc=$?; [ "$rc" != 0 ] && grep -q 'RUN dir made by prepare' <<<"$out" && ok "a directory prepare did not make is refused" || no "not a run: rc=$rc $out"
out=$($DA local run "$RUN" --dry-run --project other 2>&1); rc=$?; [ "$rc" != 0 ] && ok "the project is not an option" || no "--project accepted: $out"
# --- a whole-suite run holds this host when the member run starts: one note names its expected end, and the run neither waits for it nor is refused ---
setprov fakecmd; prep "$T/r" beside1; task
"$DA" suite run --expect 60 -- bash -c 'end=$((SECONDS + 300)); while [ ! -e "$0" ] && [ -d "${0%/*}" ] && [ "$SECONDS" -lt "$end" ]; do sleep 0.05; done' "$T/suite.go" & held=$!
ends=''; end=$((SECONDS + 60))
until [ -n "$ends" ] || [ "$SECONDS" -ge "$end" ]; do ends=$("$DA" suite status --json | jq -r '.holder.ends_at // ""'); [ -n "$ends" ] || sleep 0.05; done
out=$($DA local run "$RUN" 2>"$T/err"); rc=$?
{ [ -n "$ends" ] && [ "$rc" = 0 ] && grep -q '^OUTCOME=ok' <<<"$out" && kill -0 "$held" 2>/dev/null && [ "$(grep -c 'whole-suite run holds this host' "$T/err")" = 1 ] \
  && grep -qxF "qargi: note: a whole-suite run holds this host until about $(date -d "$ends" +%H:%M): checks of this member run beside it" "$T/err"; } \
  && ok "a member run that starts while a whole-suite run holds the slot says so once, with its expected end, and runs beside it" || no "note of the whole-suite run: rc=$rc ends=$ends $out $(cat "$T/err")"
touch "$T/suite.go"; wait "$held"
prep "$T/r" beside2; task
out=$($DA local run "$RUN" 2>"$T/err"); rc=$?
{ [ "$rc" = 0 ] && ! grep -q 'whole-suite run' "$T/err"; } && ok "with the slot free there is no such note" || no "note with a free slot: rc=$rc $out $(cat "$T/err")"
rm -f "$T/c/projects/rproj.json"
out=$($DA local run "$RUN" --dry-run --task "$T/other-task.md" 2>&1); rc=$?; [ "$rc" = 2 ] && grep -q 'no stored project has the repository' <<<"$out" && ok "a run whose repository belongs to no stored project is refused" || no "no project: rc=$rc $out"

got=$(python3 -I - "$T/r" "$T" <<'PY'
import os, shutil, subprocess, sys
sys.path.insert(0, os.path.join(os.environ["CHECKOUT"], "lib"))
import local_run as L
source, root = sys.argv[1:]
clone = os.path.join(root, "inspect")
subprocess.run(["git", "clone", "--no-hardlinks", "-q", source, clone], check=True)
gd = os.path.join(clone, ".git")
assert L.clone_commits(clone) == 0
assert L.worktree_changes(clone) == ([], [])
before = L.git_state(clone)
for name in ("commondir", "config.worktree", "objects/info/alternates", "objects/info/http-alternates"):
    path = os.path.join(gd, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f: f.write(source + "\n")
    assert L.clone_commits(clone) is None and L.worktree_changes(clone) is None
    assert any(name in x for x in L.git_changes(before, L.git_state(clone)))
    os.unlink(path)
alternate = os.path.join(gd, "objects/info/alternates")
os.mkfifo(alternate)
assert L.clone_commits(clone) is None
os.unlink(alternate)
head = os.path.join(gd, "HEAD")
saved = open(head, "rb").read()
os.unlink(head); os.mkfifo(head)
assert L.clone_commits(clone) is None
os.unlink(head)
with open(head, "wb") as f: f.write(b"invalid head\n")
assert L.clone_commits(clone) is None
with open(head, "wb") as f: f.write(saved)
marker = os.path.join(root, "helper-ran")
cfg = os.path.join(gd, "config")
with open(cfg, "a") as f:
    f.write('\n[core]\n fsmonitor = touch %s\n sshCommand = touch %s\n[include]\n path = %s\n' % (marker, marker, os.path.join(root, "outside-config")))
assert L.clone_commits(clone) is None and L.worktree_changes(clone) is None
assert not os.path.exists(marker)
subprocess.run(["git", "clone", "--no-hardlinks", "-q", source, os.path.join(root, "partial")], check=True)
partial = os.path.join(root, "partial")
subprocess.run(["git", "-C", partial, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "new"], check=True)
helper = os.path.join(root, "hostile-helper")
with open(helper, "w") as f: f.write("#!/bin/sh\ntouch '%s'\n" % marker)
os.chmod(helper, 0o755)
for key, value in (("core.repositoryformatversion", "1"), ("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"), ("remote.origin.url", "ext::" + helper)):
    subprocess.run(["git", "-C", partial, "config", key, value], check=True)
parent = subprocess.check_output(["git", "-C", partial, "rev-parse", "HEAD^"], text=True).strip()
os.unlink(os.path.join(partial, ".git", "objects", parent[:2], parent[2:]))
assert L.clone_commits(partial) is None and not os.path.exists(marker)
shutil.rmtree(gd)
with open(gd, "w") as f: f.write("gitdir: " + os.path.join(source, ".git") + "\n")
assert L.clone_commits(clone) is None
os.unlink(gd); os.symlink(os.path.join(source, ".git"), gd)
assert L.clone_commits(clone) is None
print("inspection: PASS")
PY
); rc=$?
[ "$rc" = 0 ] && [ "$got" = 'inspection: PASS' ] && ok "clone inspection refuses redirection, special files and corrupt HEAD without running helpers" || no "clone inspection: rc=$rc $got"

python3 "$ROOT/tests/inspection_cases.py" && ok "private Git inspection: PASS" || no "private Git inspection"
python3 "$ROOT/tests/prepared_request_cases.py" && ok "prepared command requests: PASS" || no "prepared command requests"
fi
rm -rf "$T"
exit $fail

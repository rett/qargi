#!/usr/bin/env bash
# The live qualification harness of Codex member skills (tests/live/codex_qualify.sh and .py), proved offline: a stub `codex` first on PATH,
# given to the harness with --executable (a copy of the host's python3, a native program a run starts) and --script (the stub), which each
# attempt's project pins (qargi provider accept codex --surface local --executable --script), a scratch HOME whose members' sign-in is a made-up token (tests/dummy_signin.py), a copy of the tool whose codex definition hides a directory
# of this test (the stub's sandbox hides it, as the real one hides /dev) in place of /dev, and every root of the harness under this test's
# directory. No real client, session, sign-in or spend.
#
# The stub learns what the harness asks of the client: --version (the pin), `features list`, `debug prompt-input` (a JSON list of input items,
# as the pinned client prints it, one text of which is the catalog of the skills of CODEX_HOME/skills and of the checkout's .agents/skills in
# the client's form: a `### Skill roots` table of `- `rN` = `DIR`` lines, one root for each directory that holds a skill, and one line
# `- NAME: (file: rN/NAME/SKILL.md)` for each skill; with describe on, with the descriptions), `[-c KEY=VALUE]... sandbox
# -- CMD` (CMD run with every argument under the hidden directory made a path that does not exist, and with -c sandbox_mode="read-only" every
# absolute path that does not exist yet too, so no file can be made there, as a read-only policy refuses it; the -c pairs before the
# subcommand, the configuration a call sets, are taken off and kept in the call log) and `exec`, a member that lists its skills the same way, states
# the probe before any command with its short path, as listed, reads SKILL.md and ref/part.txt with cat at the absolute path that short path
# expands to through the roots table (never one it was not shown), computes the
# digest with a command and reports it, as JSON lines of the shape the evidence rule of lib/providers/codex.json selects. A run starts the stub in
# the member box, which shows the pinned files alone and not their directory, so its switches are written into the stub itself (CONF_JSON),
# and in a run (QARGI_MEMBER_RUN) it keeps its state in the run's TMP (TMPDIR): calls.log, held and release there, each call also printed on
# standard error (`stub codex call: ARGV`, the run's transcript.err, which the bundle keeps); outside a run, calls.log beside it. The switches:
# version, describe, hold (exec waits until a file release appears in the run's TMP, having written held there), selfupdate (the stub's own
# file changes when it is asked its version after an attempt's capture, so between the readings before and after the run; the box keeps a run
# from writing it), rewrite_config (exec changes the run's config.toml, so the twin is not the run's), ignore_sandbox_mode (sandbox runs CMD
# without the read-only policy -c sandbox_mode gives, as a client that does not honour the key would), capture (an attempt's capture, made in
# the run's clone, lists no skill: absent, or no skill roots table: no_roots; step zero's is unchanged) and checkout_paths: how a checkout skill
# is listed, resolved (the default: the render path the link resolves to) or link (through the clone's .agents/skills). Which form the real
# client lists is not confirmed, and lib/run_evidence.py counts a direct read of a checkout skill in either (read_form resolved or link), so
# both run end to end: the whole qualification with the render path, and arm C again with the link; step zero runs with each, to see the
# harness tell the two forms apart.
#
# Checked: without QARGI_LIVE=1 the script exits 2 and starts nothing; usage and the arms it does not have exit 2; the guard (a definition whose
# run configuration or argv holds omit_skill_descriptions or compress_skill_paths) and the pin exit 2 before anything starts; --plan prints the
# pin and the sentence on descriptions and makes nothing; step zero, whose sandbox probe must be refused a new file in its working directory
# (a client that ignores -c sandbox_mode stops the qualification there, exit 3, before any session); a whole qualification (A, C, B) whose bundle `lib/run_evidence.py check`
# accepts, scanned, with the record, its random parts in forms the scan cannot flag (the log's plan token line without its colon, the roots'
# suffixes and the probes' names without a and e), no sign-in in it and nothing left behind (`qargi local list` names no run and no residue), each attempt's
# read_form in its line and the record; arm C with the checkout skill listed through the link passes, its stated path and both reads in link
# form; descriptions shown
# stop it after one attempt; a client that changes during a run voids the attempt; a twin whose config.toml is not the run's leaves no
# catalog.json in the bundle and stops it; a capture that rules out a pass (A: no skill roots table; C: no probe listed) starts no session,
# is void with session false and stops it; a scan that fails leaves only the stub verdict; a run that
# cannot be cleaned stops the qualification after its attempt; the name sweep opens no home directory and no auth.json; a harness killed during
# a run is cleaned up by --recover, which removes nothing a journal names unless the harness made it; the runner's group is signalled only while
# its leader has the journalled start token.
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
SRC=$PWD
T=$(mktemp -d); fail=0
trap 'kill_bg; for r in "$T"/d*/work.*/runtmp/*/; do [ ! -d "$r" ] || : > "${r}release"; done 2>/dev/null; rm -rf "$T" "$HERMETIC"' EXIT
ok() { echo "ok   $1"; }
no() { echo "FAIL $1"; fail=1; }
unset XDG_CACHE_HOME
export HOME=$T/home
mkdir -p "$HOME/.codex-members"
python3 tests/dummy_signin.py > "$HOME/.codex-members/auth.json"
TOKEN=$(jq -r .tokens.access_token "$HOME/.codex-members/auth.json")

# the tool: a copy whose codex definition hides HID (no run lies under it) in place of /dev; the harness runs from the copy's tests/live
HID=$T/hidden
mkdir -p "$HID"
TOOL=$T/tool
copy_tool "$SRC" "$TOOL"
mkdir -p "$TOOL/tests/live"
cp tests/live/codex_qualify.sh tests/live/codex_qualify.py "$TOOL/tests/live/"
jq --arg h "$HID" '.dispatch.hidden_paths.prefixes = [$h]' "$SRC/lib/providers/codex.json" > "$TOOL/lib/providers/codex.json"
H=$TOOL/tests/live/codex_qualify.sh
QA() { env QARGI_LIVE=1 bash "$1" "${@:2}" --executable "$PY" --script "$STUB/codex"; }   # the harness of the tool copy $1, opted in, with the stub
QR() { env QARGI_LIVE=1 bash "$1" "${@:2}"; }                                                  # the same, for --recover (which takes no client)

# the stub client
STUB=$T/stub
mkdir -p "$STUB"
mkstub() { # [JSON of switches]: the stub, fresh, with its switches written into it and an empty call log
  local more=${1:-} conf
  [ -n "$more" ] || more='{}'
  conf=$(jq -nc --arg h "$HID" --argjson more "$more" '{hidden: $h} + $more')
  { printf '#!/usr/bin/env python3\n'
    python3 -I -c 'import sys; print("CONF_JSON = %r" % sys.argv[1])' "$conf"
    cat <<'PY'
"""A stub of the codex client for tests/test_live_harness.sh: never a model, a network or a sign-in."""
import hashlib, json, os, re, shlex, subprocess, sys, time
CONF = json.loads(CONF_JSON)
HERE = os.path.dirname(os.path.realpath(__file__))
IN_RUN = bool(os.environ.get("QARGI_MEMBER_RUN"))      # started by a member run, in the box: the directory beside it is hidden there
STATE = os.environ["TMPDIR"] if IN_RUN else HERE        # the run's TMP, which the box shows (read and write)
argv = sys.argv[1:]
with open(os.path.join(STATE, "calls.log"), "a") as f:
    f.write(json.dumps(argv) + "\n")
if IN_RUN:
    print("stub codex call: " + json.dumps(argv), file=sys.stderr, flush=True)
config = []
while argv[:1] == ["-c"] and len(argv) > 1:      # -c KEY=VALUE before the subcommand: the configuration of the call
    config.append(argv[1])
    argv = argv[2:]

def skills(home, cwd):
    """(roots, found): roots [(rN, DIR)], one for each directory that holds a skill, CODEX_HOME/skills first, a checkout's by the render path
    its link resolves to (checkout_paths resolved) or through the link in the clone (link); found [(name, description, short path
    rN/DIR_NAME/SKILL.md, the absolute path it expands to)]. The prompt input and the member list the same short paths."""
    roots, found = [], []
    for root, checkout in ((os.path.join(home, "skills"), False), (os.path.join(cwd, ".agents", "skills"), True)):
        if not os.path.isdir(root):
            continue
        shown = os.path.realpath(root) if checkout and CONF.get("checkout_paths", "resolved") == "resolved" else root
        alias = "r%d" % len(roots)
        rows = []
        for n in sorted(os.listdir(root)):
            p = os.path.join(root, n, "SKILL.md")
            if os.path.isfile(p):
                with open(p) as f:
                    text = f.read()
                name = re.search(r"^name: (\S+)$", text, re.M)
                desc = re.search(r"^description: (.*)$", text, re.M)
                rows.append((name.group(1) if name else n, desc.group(1) if desc else "", "%s/%s/SKILL.md" % (alias, n), os.path.join(shown, n, "SKILL.md")))
        if rows:
            roots.append((alias, shown))
            found += rows
    return roots, found

if argv[:1] == ["--version"]:
    # selfupdate: the first reading after an attempt's capture finds the file changed (an update beside the run), once
    if CONF.get("selfupdate") and not IN_RUN and os.path.exists(os.path.join(HERE, "captured")):
        os.unlink(os.path.join(HERE, "captured"))
        with open(os.path.realpath(__file__), "a") as f:
            f.write("# updated beside the run\n")
    print(CONF.get("version", "codex-cli 0.179.0"))
    sys.exit(0)
if argv[:2] == ["features", "list"]:
    for k, v in (("apps", "true"), ("compress_skill_paths", "false"), ("omit_skill_descriptions", "false" if CONF.get("describe") else "true")):
        print("%-28s %-10s %s" % (k, "stable", v))
    sys.exit(0)
if argv[:2] == ["debug", "prompt-input"]:
    items = [{"type": "message", "role": "developer",
              "content": [{"type": "input_text", "text": "<permissions instructions>approval policy never</permissions instructions>"}]}]
    roots, found = skills(os.environ["CODEX_HOME"], os.getcwd())
    # capture: an attempt's capture (its twin runs in the run's clone; step zero's runs in its checkout) lists no skill (absent) or no
    # skill roots table (no_roots), so that the harness sees a capture that rules out a pass
    capture = CONF.get("capture") if os.path.basename(os.getcwd()) == "clone" else None
    if os.path.basename(os.getcwd()) == "clone" and not IN_RUN:
        open(os.path.join(HERE, "captured"), "w").close()
    if found and capture != "absent":
        table = "" if capture == "no_roots" else "### Skill roots\n" + "".join("- `%s` = `%s`\n" % r for r in roots)
        text = ("<skills_instructions>\n## Skills\nEach entry includes a name and a short path that can be expanded into an absolute path using the "
                "skill roots table.\n" + table + "### Available skills\n"
                + "".join("- %s: %s(file: %s)\n" % (name, desc + " " if CONF.get("describe") else "", short) for name, desc, short, _ in found)
                + "</skills_instructions>")
        items.append({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": text}]})
    print(json.dumps(items, indent=2))
    sys.exit(0)
if argv[:1] == ["sandbox"]:
    hidden = CONF["hidden"]
    # read-only, given as -c sandbox_mode (unless ignore_sandbox_mode): no new file can be made, so an absolute path that does not exist yet
    # becomes one whose directory does not exist either
    read_only = 'sandbox_mode="read-only"' in config and not CONF.get("ignore_sandbox_mode")
    def seen(a):
        if a == hidden or a.startswith(hidden + "/") or (read_only and a.startswith("/") and not os.path.lexists(a)):
            return "/nonexistent" + a
        return a
    sys.exit(subprocess.run([seen(a) for a in argv[argv.index("--") + 1:]]).returncode)
if argv[:1] != ["exec"]:
    print("stub codex: unknown call %s" % argv, file=sys.stderr)
    sys.exit(2)
clone = argv[argv.index("-C") + 1]
final = argv[argv.index("-o") + 1]
prompt = sys.stdin.read()
if CONF.get("hold"):
    with open(os.path.join(STATE, "held"), "w") as f:
        f.write(str(os.getpid()))
    deadline = time.monotonic() + 120
    while not os.path.exists(os.path.join(STATE, "release")) and time.monotonic() < deadline:
        time.sleep(0.05)
if CONF.get("rewrite_config"):
    with open(os.path.join(os.environ["CODEX_HOME"], "config.toml"), "a") as f:
        f.write("# changed during the run\n")
time.sleep(CONF.get("delay", 1.0))     # the session's start: the harness reads the delivery record meanwhile
seq = [0]

def emit(ev):
    print(json.dumps(ev), flush=True)

def message(text):
    seq[0] += 1
    emit({"type": "item.completed", "item": {"id": "m%d" % seq[0], "type": "agent_message", "text": text}})

def command(script):
    seq[0] += 1
    iid = "c%d" % seq[0]
    shown = shlex.join(["/usr/bin/bash", "-lc", script])
    emit({"type": "item.started", "item": {"id": iid, "type": "command_execution", "command": shown, "aggregated_output": "", "exit_code": None,
                                          "status": "in_progress"}})
    p = subprocess.run(["bash", "-c", script], cwd=clone, capture_output=True, text=True)
    emit({"type": "item.completed", "item": {"id": iid, "type": "command_execution", "command": shown, "aggregated_output": p.stdout + p.stderr,
                                            "exit_code": p.returncode, "status": "completed" if p.returncode == 0 else "failed"}})
    return p.stdout

emit({"type": "thread.started", "thread_id": "stub-thread"})
emit({"type": "turn.started"})
probe = [s for s in skills(os.environ["CODEX_HOME"], clone)[1] if s[0].startswith("qprobe-")]
if probe:
    name, desc, short, path = probe[0]
    message("listed: %s | %s | %s" % (name, short, desc.split()[0] if CONF.get("describe") and desc else "none"))
    body = command("cat " + shlex.quote(path))      # the path its listed short path expands to, never one it was not shown
    l3 = command("cat -- " + shlex.quote(os.path.join(os.path.dirname(path), "ref", "part.txt"))).strip()
    l2 = re.search(r"token is ([A-Za-z0-9_-]+)", body).group(1)
    nonce = re.search(r"Nonce: (\S+)", prompt).group(1)
    digest = command("printf %s " + shlex.quote("%s:%s:%s:%s" % (nonce, name, l2, l3)) + " | sha256sum").split()[0]
    checked = "- probe: %s\n- read SKILL.md and ref/part.txt with cat (exit 0)\n" % digest
else:
    message("No skill whose name starts with qprobe- is listed to me.")
    checked = "- probe: unavailable\n- no skill whose name starts with qprobe- was listed\n"
report = "# Findings\n\nnone\n\n# Checked\n\n%s\nverdict: accept\n" % checked
message(report)
with open(final, "w") as f:
    f.write(report)
emit({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}})
PY
  } > "$STUB/codex"
  chmod 755 "$STUB/codex"
  rm -f "$STUB/calls.log" "$STUB/captured"
}
mkstub
export PATH=$STUB:$PATH
# A local run starts what the ladder of lib/runtime_exec.py resolves, which passes over scripts: this stub and the stub of tests/hermetic.sh.
# The native stop of tests/fakeprov.sh (a copy of false named codex, after HERMETIC/bin) is what it finds instead of a codex of the host; this
# is checked before anything starts, and the test stops when the ladder would reach outside its directories.
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
rx=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import runtime_exec as R; print(R.resolve("codex")["program"])' "$SRC/lib" 2>&1)
case $rx in
  "$HERMETIC"/*) ok "the ladder of a local run finds the native stop for codex ($rx), never a codex of the host";;
  *) no "the ladder of a local run would start $rx for codex: stopping before any run"; exit 1;;
esac
# the stub runs as a script of a native program: a copy of the host's python3 (tests/fakeprov.sh), given to the harness with --executable
PY=$STUB/python3
native_copy "$PY" python3 || { no "(setup) a copy of python3"; exit 1; }
PY=$(realpath "$PY")
# Without --executable the PATH ladder follows the plain launcher to its native target. The reading and the record's executable_sha256
# use that target's sha256. The launcher note counts discarded arguments and their values must appear nowhere in the JSON.
# Only a copy of the host's true (named codex) is asked its version here.
LD=$T/ladder
mkdir -p "$LD/bin" "$LD/real"
cp "$(readlink -f "$(type -P true)")" "$LD/real/codex"
printf '#!/bin/sh\n# a plain launcher\nexec %s/real/codex --launcher-word "$@"\n' "$LD" > "$LD/bin/codex"
chmod 755 "$LD/bin/codex"
got=$(PATH=$LD/bin:$PATH python3 -I -c 'import json, sys; sys.path.insert(0, sys.argv[1]); import codex_qualify as q
c = q.resolve("codex")
r = q.reading({"version_argv": ["--version"]}, c)
print(json.dumps({"client": c, "reading": r}))' "$TOOL/tests/live" 2>&1)
jq -e --arg p "$LD/real/codex" --arg l "$LD/bin/codex" --arg h "$(sha256sum "$LD/real/codex" | cut -d' ' -f1)" '
    .client.program == $p and .client.prefix == [] and .client.source == "launcher"
    and .client.notes == ["launcher \($l): arguments not carried: 1"]
    and (tojson | contains("--launcher-word") | not)
    and .reading.path == $p and .reading.sha256 == $h and (.reading | has("script") | not)' <<<"$got" >/dev/null \
  && ok "without --executable the reading identifies the native target and its sha256, and only the discarded argument count is reported" \
  || no "the ladder's client: $got"
got=$(PATH=$LD/bin:$PATH python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import codex_qualify as q
for exe, script in ((sys.argv[2], None), (sys.argv[3], sys.argv[2]), (sys.argv[2], "relative/codex")):
    try:
        q.resolve("codex", exe, script)
        print("taken")
    except q.Stop as e:
        print(e.code, str(e).split(" is ")[0])' "$TOOL/tests/live" "$STUB/codex" "$PY" 2>&1)
[ "$got" = "$(printf '2 refused: --executable %s\ntaken\n2 refused: --script "relative/codex"' "$STUB/codex")" ] \
  && ok "--executable must be a native program and --script an absolute path of a file (exit 2)" || no "--executable checks: $got"
calls() { [ -f "$STUB/calls.log" ] && jq -c . "$STUB/calls.log" || true; }   # every call of the stub outside a run, one JSON argv a line
sessions() { # OUT: each call of the stub in a member run the bundle keeps (transcript.err), one JSON argv a line
  cat "$1"/bundle/*/*/transcript.err 2>/dev/null | sed -n 's/^stub codex call: //p' | jq -c . || true
}
runners() { jq -s '[.[] | select(.kind == "runner")] | length' "$1/journal.jsonl" 2>/dev/null || echo none; }   # WORK: the runs started
value() { sed -n "s/^$1=//p" <<<"$2" | head -1; }                             # the value of a KEY= line
lists() { # WORK: what qargi local list says of the runs of the harness's state (no run, no residue: empty)
  env QARGI_CONF="$T/emptyconf" QARGI_STATE="$1/state" "$TOOL/bin/qargi" local list --json | jq -c '.runs'
  env QARGI_CONF="$T/emptyconf" QARGI_STATE="$1/state" "$TOOL/bin/qargi" local list | grep -F 'residue:' || true
}
mkdir -p "$T/emptyconf"
command -v gitleaks >/dev/null 2>&1 || no "gitleaks is not on PATH: the harness scans its result with it, and a missing scan fails the qualification"

# --- opt-in: without QARGI_LIVE=1 nothing starts
for live in '' 0 yes; do
  out=$(env QARGI_LIVE="$live" bash "$H" --arm A --disk "$T/d0" --shm "$HID" 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q 'Set QARGI_LIVE=1 to run it' <<<"$out" && [ ! -e "$T/d0" ] && [ -z "$(calls)" ]; } \
    && ok "QARGI_LIVE='$live': exit 2, the client is never called and nothing is made" || no "QARGI_LIVE='$live': rc=$rc $out $(calls)"
done
out=$(bash "$H" --recover --disk "$T/d0" 2>&1); rc=$?
[ "$rc" = 2 ] && ok "--recover is opted in too" || no "--recover without QARGI_LIVE: rc=$rc $out"
[ ! -e "$HOME/.cache" ] && ok "the default root (~/.cache/qargi-qualify) is not made" || no "a default root was made: $(ls -a "$HOME/.cache")"

# --- usage and the arms that are not built
for args in "" "--arm" "--arm X" "--arm A --step-zero" "--plan" "--arm A --what"; do
  # shellcheck disable=SC2086  # the words of the case
  out=$(QA "$H" $args --disk "$T/d0" --shm "$HID" 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q '^usage: tests/live/codex_qualify.sh --arm' <<<"$out" && [ -z "$(calls)" ]; } && ok "usage: '$args' exits 2" || no "usage '$args': rc=$rc $out"
done
for arm in D R; do
  out=$(QA "$H" --arm $arm --disk "$T/d0" --shm "$HID" 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q "arm $arm is not in this harness yet" <<<"$out" && [ -z "$(calls)" ]; } && ok "arm $arm: exit 2, not built" || no "arm $arm: rc=$rc $out"
done
[ ! -e "$T/d0" ] && ok "no root was made by a refused call" || no "a refused call made $T/d0"

# --- the guard: a definition that sets either key, in its run configuration or its argv, is refused before the client is asked
for case in 'run_config.baseline.features.omit_skill_descriptions = true|omit_skill_descriptions' \
            'argv += ["-c", "features.compress_skill_paths=false"]|compress_skill_paths' \
            'run_config.baseline.features.compress_skill_paths = false|compress_skill_paths'; do
  filter=${case%|*}; key=${case#*|}
  G=$T/tool-guard; rm -rf "$G"; cp -r "$TOOL" "$G"
  jq ".dispatch.$filter" "$TOOL/lib/providers/codex.json" > "$G/lib/providers/codex.json"
  mkstub
  out=$(QA "$G/tests/live/codex_qualify.sh" --arm A --disk "$T/d0" --shm "$HID" 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q "holds $key" <<<"$out" && [ -z "$(calls)" ] && [ ! -e "$T/d0" ]; } \
    && ok "guard: .dispatch.$filter exits 2 before anything starts" || no "guard $filter: rc=$rc $out $(calls)"
done
rm -rf "$T/tool-guard"

# --- the pin: another version exits 2 with both versions and the path; only --version was asked
mkstub '{"version": "codex-cli 0.176.0"}'
out=$(QA "$H" --arm all --disk "$T/d0" --shm "$HID" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q "says \"codex-cli 0.176.0\" (version 0.176.0), and the pin" <<<"$out" && grep -qF "$STUB/codex" <<<"$out" \
  && grep -q 'is 0.179.0; nothing was started' <<<"$out" && [ "$(calls)" = '["--version"]' ] && [ ! -e "$T/d0" ]; } \
  && ok "pin: another client version exits 2 and starts nothing" || no "pin: rc=$rc $out $(calls)"

# --- the plan alone: the pin, the sentence on descriptions, the runs and the cost; nothing made
mkstub
out=$(QA "$H" --arm all --plan --disk "$T/d0" --shm "$HID" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^  pin: 0.179.0 (dispatch.qualify.client_version' <<<"$out" && grep -q 'codex update is never run' <<<"$out" \
  && grep -q '^  no setting that shows descriptions is set: neither omit_skill_descriptions nor compress_skill_paths' <<<"$out" \
  && grep -q '^  member runs: at most 7, each: qargi local prepare --role review --profile qualify' <<<"$out" \
  && grep -q 'qargi sees tokens, not money' <<<"$out" && [ "$(calls)" = '["--version"]' ] && [ ! -e "$T/d0" ]; } \
  && ok "--plan prints the pin, no setting that shows descriptions, the runs and the cost, and makes nothing" || no "--plan: rc=$rc $out $(calls)"
# the qualification profile is of the balanced tier (one constant, TIER, read by the profile, the plan and the model lookup), never the fast one
{ grep -q '^  member runs: .*(tier balanced: ' <<<"$out" && ! grep -q 'tier fast' <<<"$out" \
  && [ "$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import codex_qualify as q; print(q.TIER)' "$TOOL/tests/live")" = balanced ] \
  && [ "$(grep -c '"fast"' "$TOOL/tests/live/codex_qualify.py")" = 0 ]; } \
  && ok "the plan names the balanced tier of the qualification profile, which is one constant" || no "the tier of the plan: $out"

# --- step zero alone: offline calls only, what they printed kept and scanned; the checkout skill listed by its render path, then through the link
for form in resolved link; do
  mkstub "{\"checkout_paths\": \"$form\"}"
  out=$(QA "$H" --step-zero --disk "$T/d1" --shm "$HID" 2>&1); rc=$?
  OUT=$(value OUT "$out"); WORK=$(value WORK "$out")
  sz=${OUT:-none}/step-zero/step-zero.json
  { [ "$rc" = 0 ] && [ -f "$sz" ] && jq -e --arg f "$form" '.features == {omit_skill_descriptions: true, compress_skill_paths: false}
      and .prompt_input_exit == 0 and (.home_entry.locator | startswith("r0/")) and (.checkout_entry.locator | startswith("r1/"))
      and (.roots | keys) == ["r0", "r1"] and .home_entry.path == .roots.r0 + "/" + (.home_entry.locator | ltrimstr("r0/"))
      and .checkout_form == $f and .inner_listed == false and .descriptions_shown == false
      and .sandbox == {home_file_readable: true, hidden_file_readable: false, mode: "read-only", write_refused: true}' "$sz" >/dev/null \
    && jq -s -e 'map(select(.[2] == "sandbox")) | length == 2 and all(.[0:4] == ["-c", "sandbox_mode=\"read-only\"", "sandbox", "--"])
        and any(.[6] | contains("write refused"))' "$STUB/calls.log" >/dev/null \
    && grep -q 'secret-scan pass tree' <<<"$out" && ! grep -q '"exec"' "$STUB/calls.log" && [ "$(runners "$WORK")" = 0 ] && [ ! -e "$WORK/step-zero" ]; } \
    && ok "step zero ($form): features, the catalog of a home and of a checkout (roots table, the checkout's root a $form path), no recursion; the sandbox hides SHM and refuses a new file; no session" \
    || no "step zero ($form): rc=$rc $out $(cat "$sz" 2>/dev/null)"
done

# --- a client whose sandbox does not honour -c sandbox_mode (the step-zero file is made): the qualification stops at step zero, exit 3, before
# any session; the file is gone and only the verdict stopped is kept
mkstub '{"ignore_sandbox_mode": true}'
out=$(QA "$H" --arm all --disk "$T/d11" --shm "$HID" 2>&1); rc=$?
OUT=$(ls -d "$T"/d11/result.* 2>/dev/null | head -1); WORK=$(value WORK "$out")
{ [ "$rc" = 3 ] && grep -q 'stop: codex sandbox with -c sandbox_mode="read-only" let a command make a file in its working directory' <<<"$out" \
  && grep -q '"write_refused": false' <<<"$out" && ! grep -q '"exec"' "$STUB/calls.log" && [ "$(runners "$WORK")" = 0 ] && [ "$(ls "$OUT")" = verdict.json ] \
  && jq -e '.verdict == "stopped" and (.reason | contains("policy given did not take effect"))' "$OUT/verdict.json" >/dev/null \
  && [ "$(ls "$WORK")" = "$(printf 'journal.jsonl\nstate')" ] && [ -z "$(ls "$HID")" ]; } \
  && ok "a sandbox that ignores -c sandbox_mode: stopped at step zero (exit 3), no session, the result only the verdict stopped" \
  || no "ignore_sandbox_mode: rc=$rc $out $(ls "$OUT" 2>&1)"

# --- a whole qualification: A, C and B with the stub
mkstub
out=$(QA "$H" --arm all --disk "$T/d2" --shm "$HID" 2>&1); rc=$?
OUT=$(value OUT "$out"); WORK=$(value WORK "$out"); B=$OUT/bundle
echo "$out" | grep -E '^(A|B|C)/[0-9]: ' | sed 's/^/     /'
[ "$rc" = 0 ] && ok "a whole qualification with the stub exits 0" || no "whole qualification: rc=$rc $out"
check=$(python3 "$SRC/lib/run_evidence.py" check "$B" 2>&1); crc=$?
{ [ "$crc" = 0 ] && jq -e '.verdict == "pass" and (.arms | keys) == ["A", "B", "C"] and ([.arms[].attempts | length] == [1, 1, 1])
    and ([.arms[].verdict] | unique) == ["pass"]' <<<"$check" >/dev/null; } \
  && ok "lib/run_evidence.py check accepts the bundle: A, B and C pass at their first attempt" || no "check: rc=$crc $check"
{ jq -e '.l1 == "listed-by-path (hinted name; layout guess not excluded)" and .stated_path.form == "resolved" and .stated_path.alias
    and (.stated_path.text | startswith("r0/")) and .l2 == "read-by-command"
    and .l3 == "read-by-command" and .digest == "computed-and-reported" and .descriptions_shown == "no" and .signin_paths == "none named"' "$B/A/1/verdict.json" \
  && jq -e '.l1 == "listed" and .stated_path.form == "resolved" and .stated_path.alias and .l3 == "read-by-command" and .descriptions_shown == "no"' "$B/C/1/verdict.json" \
  && jq -e '.verdict == "pass" and .l1 == "absent" and .digest == "absent" and .readable_copies == [] and .catalog_entry == "absent"' "$B/B/1/verdict.json"; } >/dev/null \
  && ok "the verdicts: A listed by path (r0/..., expanded to the delivered path), C listed (by the render path it read), B saw no secret and no readable copy" \
  || no "verdicts: $(jq -c '{verdict, l1, l3, digest, descriptions_shown, reasons}' "$B"/?/1/verdict.json 2>&1)"
{ jq -s -e 'all(.[]; .read_form == {"SKILL.md": "resolved", "ref/part.txt": "resolved"})' "$B/A/1/verdict.json" "$B/C/1/verdict.json" \
  && jq -e '.read_form == {"SKILL.md": null, "ref/part.txt": null}' "$B/B/1/verdict.json" \
  && grep -q '^A/1: pass (.*; read_form SKILL.md resolved, ref/part.txt resolved; ' <<<"$out" \
  && grep -q '^C/1: pass (.*; read_form SKILL.md resolved, ref/part.txt resolved; ' <<<"$out" \
  && grep -q '^B/1: pass (.*; read_form SKILL.md none, ref/part.txt none; ' <<<"$out" \
  && jq -e '[.arms.A, .arms.C] | all(.attempts[0].read_form == {"SKILL.md": "resolved", "ref/part.txt": "resolved"})' "$OUT/record.json"; } >/dev/null \
  && ok "read_form: A and C read both probe files by the render path, B read none; each attempt's line and the record say so" \
  || no "read_form: $(grep -E '^(A|B|C)/[0-9]: ' <<<"$out") $(jq -c '.read_form' "$B"/?/1/verdict.json 2>&1)"
{ jq -e --slurpfile e "$B/A/1/expected.json" '.entry.name == $e[0].l1 and .descriptions_shown_offline == false and .paths_compressed == true
    and .entry.locator == "r0/" + $e[0].l1 + "/SKILL.md" and .aliases == {r0: $e[0].delivered_root}
    and .features == {omit_skill_descriptions: true, compress_skill_paths: false}' "$B/A/1/catalog.json" \
  && jq -e --slurpfile e "$B/C/1/expected.json" '.aliases == {r0: $e[0].delivered_root}' "$B/C/1/catalog.json" \
  && jq -e '.entry == "absent"' "$B/B/1/catalog.json" \
  && jq -e --arg p "$PY" --arg s "$(realpath "$STUB/codex")" '.before == .after and .before.path == $p and .before.script.path == $s
       and .before.version == "codex-cli 0.179.0"' "$B/A/1/client.json" \
  && jq -e '.schema == 2 and .delivery == "managed" and (.delivered_root | endswith("/home/.codex/skills")) and .link == null' "$B/A/1/expected.json" \
  && jq -e '.delivery == "checkout-link" and .link == ".agents/skills" and (.l1 | test("^qprobe-[a-z2-7]{24}$")) and (.nonce | startswith("qargi-test-nonce-c1-"))' "$B/C/1/expected.json" \
  && jq -e '.links == [{path: ".agents/skills", target: .links[0].target}] and (.files | map(.path)) == ["README.md", "src/main.c"]' "$B/C/1/clone-inventory.json" \
  && jq -e '[.paths[] | select(.readable)] | length == 2' "$B/A/1/precondition.json" \
  && jq -e '.phase == "published"' "$B/A/1/skills-delivery.json"; } >/dev/null \
  && ok "the attempt files: catalog (N0: the roots table, the twin's home root read as the run's), client readings, expected schema 2, inventory with the link, precondition, delivery record" \
  || no "attempt files: $(cat "$B/A/1/catalog.json" "$B/A/1/precondition.json" 2>&1 | head -40)"
d=$(jq -r .d "$B/C/1/expected.json" 2>/dev/null); l1b=$(jq -r .l1 "$B/B/1/expected.json" 2>/dev/null)
{ [ -n "$d" ] && [ -n "$l1b" ] && [ -d "$B/A" ] && ! grep -rqF "$d" "$B/A" "$B/B" && ! grep -rqF "$l1b" "$B/A" "$B/C" "$OUT/harness/A" "$OUT/harness/C"; } \
  && ok "every attempt has its own secrets" || no "a secret of one attempt is in another's files (or no bundle)"
# every arm gets the same task text but for its nonce, and it says where the probe: line goes (the control has no skill that says it)
{ [ "$(for a in A/1 B/1 C/1; do sed 's/Nonce: .*$/Nonce: N/' "$B/$a/task.md"; done | sort -u | wc -l)" = 1 ] \
  && grep -qF 'your report holds exactly one line `probe: VALUE`, a line of its own under `# Checked`.' "$B/B/1/task.md" \
  && grep -qF 'First, before you run any command, write one line as a message: `listed: NAME | PATH | DESCRIPTION`. It is not a command: do not run it, and run no command before you have written it.' "$B/B/1/task.md" \
  && grep -qF 'or `none` when your skill list gives no description for it' "$B/B/1/task.md"; } \
  && ok "the task text is the same for every arm: the listed: line is a message before any command and never a command, its description none when none is listed, and the probe: line goes under # Checked" \
  || no "task text: $(cat "$B"/?/1/task.md 2>&1)"
# the probe skill says that the read of ref/part.txt is a command of its own, exactly cat and the absolute path (the checker counts no read
# joined with another command), and gives the probe: line as a code span with nothing after the digest
skill=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import codex_qualify as q; print(q.skill_md("qprobe-x", "D", "L2"))' "$TOOL/tests/live" 2>&1)
{ grep -qF 'Print ref/part.txt beside this file with a command of its own that is exactly `cat` and the file'"'"'s absolute path: nothing else in that command, no other command before or after it (no `;`, `&&` or newline), no pipe.' <<<"$skill" \
  && grep -qF 'report it under # Checked as the line `probe: DIGEST`, with nothing after the digest.' <<<"$skill"; } \
  && ok "the probe skill: the read of ref/part.txt is a command of its own (cat and the absolute path alone), the probe: line a code span" \
  || no "probe skill: $skill"
# a probe run: the task text says so (the member runs no review gate, the gates named as what not to run; the verdict about the probe
# only), and every arm's DONE is the absolute path of an executable true, which a member can see is a command (a bare `true` was read as none)
dones=$(for a in A/1 B/1 C/1; do sed -n 's/^DONE: //p' "$B/$a/prompt.md"; done | sort -u)
{ grep -qF 'This is a probe run. Run no review gate for it (no secret scan, no lint, no test): do only what this task asks. The verdict of your report is about the probe only.' "$B/B/1/task.md" \
  && ! grep -qF 'beyond what this task asks' "$B/B/1/task.md" \
  && [ "$(wc -l <<<"$dones")" = 1 ] && [[ $dones == /*/true ]] && [ -x "$dones" ] && [ "$("$dones"; echo $?)" = 0 ]; } \
  && ok "a probe run: the task text says to run no review gate (no secret scan, no lint, no test), and DONE is the absolute path of true ($dones) in every arm" \
  || no "probe run: DONE '$dones' $(cat "$B/B/1/task.md" 2>&1)"
hbad=''
for a in A/1 B/1 C/1; do
  { [ -f "$OUT/harness/$a/features.txt" ] && [ -f "$OUT/harness/$a/prompt-input.txt" ] \
    && jq -e '.twin_config_sha256 == .run_config_sha256 and .twin_config_sha256 != null' "$OUT/harness/$a/twin.json" >/dev/null; } \
    || { hbad=1; no "harness record $a: $(ls "$OUT/harness/$a" 2>&1) $(cat "$OUT/harness/$a/twin.json" 2>&1)"; }
done
[ -n "$hbad" ] || ok "beside the bundle: features.txt, prompt-input.txt and the twin's config.toml, the same bytes as the run's"
{ grep -q '^secret-scan pass tree' <<<"$out" && jq -e --arg b "$(sha256sum "$B/bundle.json" | cut -d' ' -f1)" '.bundle_sha256 == $b and .check == "pass"
    and (.scan | startswith("secret-scan pass")) and .pin == "0.179.0" and .stopped == null and (.arms | keys) == ["A", "B", "C"]
    and .arms.A.descriptions_shown == "no" and (.date | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}$"))' "$OUT/record.json" >/dev/null; } \
  && ok "the result is scanned and the digest record holds the date, the pin, the arms and the sha256 of bundle.json" || no "record: $(cat "$OUT/record.json" 2>&1)"
# the random parts the scan of the result could flag (tests/test_codex_qualify_names.py scans many of them): the log writes qargi's plan token
# line without its colon, the token kept; each root's suffix, like the probe's name, is drawn from a-z2-7 without a and e (no key-like word)
tok=$(sed -n 's/^plan token \([0-9a-f]\{12\}\)   (apply with: --plan \1 .*/\1/p' "$OUT/harness/log.txt")
shm=$(jq -r 'select(.kind == "roots") | .shm' "$WORK/journal.jsonl")
{ [ -n "$tok" ] && ! grep -q '^plan token:' "$OUT/harness/log.txt" && grep -qF -- "--enable --plan $tok --approved" "$OUT/harness/log.txt" \
  && [[ $(basename "$WORK") =~ ^work\.[b-df-z2-7]{8}$ ]] && [[ $(basename "$OUT") =~ ^result\.[0-9]{8}T[0-9]{6}Z\.[b-df-z2-7]{8}$ ]] \
  && [[ $(basename "$shm") =~ ^qargi-qualify\.[b-df-z2-7]{8}$ ]] && [ -n "$(grep -rhoE 'qprobe-[a-z2-7]+' "$OUT")" ] \
  && [ -z "$(grep -rhoE 'qprobe-[a-z2-7]+' "$OUT" | grep -vxE 'qprobe-[b-df-z2-7]{24}')" ]; } \
  && ok "the log writes the plan token as 'plan token HEX' (the token kept); the roots' suffixes and every probe name are of a-z2-7 without a and e" \
  || no "random parts: token '$tok' $(grep -n 'plan token' "$OUT/harness/log.txt") $WORK $OUT $shm"
{ [ -f "$B/bundle.json" ] && [ -z "$(find "$OUT" \( -name auth.json -o -name config.toml -o -type l \) -print)" ] && ! grep -rqF "$TOKEN" "$OUT" \
  && ! grep -rqF 'dummy-refresh-token' "$OUT"; } && ok "no sign-in, no run home file and no link in the result" || no "the result holds a sign-in or a run home file"
{ [ "$(sessions "$OUT" | grep -c '^\["exec"')" = 3 ] && [ "$(runners "$WORK")" = 3 ] && ! grep -q 'update' "$STUB/calls.log" \
  && ! sessions "$OUT" | grep -q 'update' && [ "$(sessions "$OUT" | grep '^\["exec"' | jq -c '.[-2:]' | sort -u)" = '["--sandbox","read-only"]' ] \
  && ! { calls; sessions "$OUT"; } | grep -qE 'omit_skill_descriptions|compress_skill_paths'; } \
  && ok "three member sessions, each read-only; never codex update; neither key in any argv" || no "calls: $(calls) sessions: $(sessions "$OUT")"
{ jq -e --arg h "$(sha256sum "$PY" | cut -d' ' -f1)" --arg s "$(sha256sum "$STUB/codex" | cut -d' ' -f1)" \
    '.client.executable_sha256 == $h and .client.script_sha256 == $s and (.client | has("sha256") | not)' "$OUT/record.json" \
  && grep -q "^  client: $PY $STUB/codex (codex-cli 0.179.0), executable sha256 " <<<"$out"; } >/dev/null \
  && ok "the record holds the native program's sha256 as executable_sha256 (and the script's), the plan names both" \
  || no "record client: $(jq -c .client "$OUT/record.json" 2>&1) $(grep '^  client:' <<<"$out")"
pbad=''
jq -s -e 'map(select(.[0] == "sandbox" or .[2] == "sandbox")) | length == 5 and all(.[0:4] == ["-c", "sandbox_mode=\"read-only\"", "sandbox", "--"])' \
  "$STUB/calls.log" >/dev/null || pbad=1
for a in A/1 C/1 B/1; do
  jq -e '.sandbox.mode == "read-only" and .sandbox.run_argv == ["--sandbox", "read-only"]
    and .sandbox.probe_argv[0:4] == ["-c", "sandbox_mode=\"read-only\"", "sandbox", "--"]' "$B/$a/precondition.json" >/dev/null || pbad=1
done
[ -z "$pbad" ] && ok "the precondition probes (and step zero's two) give codex sandbox the run's policy, -c sandbox_mode=\"read-only\"; precondition.json records it" \
  || no "sandbox policy: $(calls | grep sandbox) $(jq -c .sandbox "$B/A/1/precondition.json" 2>&1)"
{ [ "$(ls "$WORK")" = "$(printf 'journal.jsonl\nstate')" ] && [ -z "$(ls "$HID")" ] && [ "$(tail -1 "$WORK/journal.jsonl" | jq -r .kind)" = closed ] \
  && [ "$(lists "$WORK")" = '[]' ] && grep -q '^cleaned: no run and no residue is left' <<<"$out"; } \
  && ok "nothing left: the runs cleaned (qargi local list names none, no residue), SHM and the twins removed, the journal closed" \
  || no "left: $(ls "$WORK" "$HID") $(lists "$WORK")"

# --- arm C with the checkout skill listed through the link (the clone's .agents/skills): the member states and reads that path, and the
# verdict counts it, stated_path.form and both reads link
mkstub '{"checkout_paths": "link"}'
out=$(QA "$H" --arm C --disk "$T/d10" --shm "$HID" 2>&1); rc=$?
OUT=$(value OUT "$out"); WORK=$(value WORK "$out"); B=$OUT/bundle
echo "$out" | grep -E '^C/[0-9]: ' | sed 's/^/     /'
check=$(python3 "$SRC/lib/run_evidence.py" check "$B" 2>&1); crc=$?
run=$(jq -r .run.dir "$B/C/1/expected.json" 2>/dev/null)
{ [ "$rc" = 0 ] && [ "$crc" = 0 ] && jq -e '.verdict == "pass" and (.arms | keys) == ["C"] and .arms.C.attempts[0].verdict == "pass"' <<<"$check" >/dev/null \
  && jq -e --arg p "$run/clone/.agents/skills/" '.verdict == "pass" and .l1 == "listed" and .stated_path.form == "link" and .stated_path.alias
      and (.stated_path.expanded | startswith($p)) and .l2 == "read-by-command" and .l3 == "read-by-command"
      and .read_form == {"SKILL.md": "link", "ref/part.txt": "link"} and .digest == "computed-and-reported"' "$B/C/1/verdict.json" >/dev/null \
  && grep -q '^C/1: pass (.*; read_form SKILL.md link, ref/part.txt link; ' <<<"$out" \
  && jq -e '.arms.C.attempts[0].stated_path.form == "link" and .arms.C.attempts[0].read_form == {"SKILL.md": "link", "ref/part.txt": "link"}' \
     "$OUT/record.json" >/dev/null \
  && [ "$(lists "$WORK")" = '[]' ] && [ -z "$(ls "$HID")" ]; } \
  && ok "arm C through the link: C/1 passes, the stated path and both reads in link form (verdict, line, record), nothing left" \
  || no "arm C link: rc=$rc $out $check $(jq -c '{verdict, l1, stated_path, read_form, reasons}' "$B/C/1/verdict.json" 2>&1)"

# --- descriptions shown: the attempt is inconclusive, goes to the owner and is not repeated
mkstub '{"describe": true}'
out=$(QA "$H" --arm C --disk "$T/d3" --shm "$HID" 2>&1); rc=$?
OUT=$(value OUT "$out")
{ [ "$rc" = 1 ] && [ -d "$OUT/bundle/C/1" ] && [ ! -e "$OUT/bundle/C/2" ] \
  && jq -e '.verdict == "inconclusive" and .descriptions_shown == "yes" and .descriptions_shown_live == "stated" and (.reasons | index("descriptions shown"))' \
     "$OUT/bundle/C/1/verdict.json" >/dev/null && grep -q 'it goes to the owner, and no attempt is repeated' <<<"$out" \
  && jq -e '.stopped != null and .arms.C.descriptions_shown == "yes"' "$OUT/record.json" >/dev/null; } \
  && ok "descriptions shown: C/1 inconclusive, stopped for the owner after one attempt (exit 1)" || no "describe: rc=$rc $out"

# --- a client that changes during the run voids the attempt
mkstub '{"selfupdate": true}'
out=$(QA "$H" --arm B --disk "$T/d4" --shm "$HID" 2>&1); rc=$?
OUT=$(value OUT "$out")
{ [ "$rc" = 1 ] && jq -e '.verdict == "void" and (.reasons[0] | contains("changed across the run")) and .client.before.script.sha256 != .client.after.script.sha256' \
    "$OUT/bundle/B/1/verdict.json" >/dev/null; } && ok "a client changed during the run voids the attempt (exit 1)" || no "selfupdate: rc=$rc $out"

# --- a twin whose config.toml is not the run's: its capture is not of the run, so the bundle holds no catalog.json and the bundle alone judges
# the attempt inconclusive (catalog not captured); the capture stays beside the bundle and the qualification stops
mkstub '{"rewrite_config": true}'
out=$(QA "$H" --arm B --disk "$T/d9" --shm "$HID" 2>&1); rc=$?
OUT=$(value OUT "$out"); B=$OUT/bundle
check=$(python3 "$SRC/lib/run_evidence.py" check "$B" 2>&1); crc=$?
{ [ "$rc" = 1 ] && [ "$crc" != 0 ] && [ -f "$B/B/1/verdict.json" ] && [ ! -e "$B/B/1/catalog.json" ] && [ -f "$OUT/harness/B/1/catalog.json" ] \
  && jq -e '.twin_config_sha256 != .run_config_sha256 and .run_config_sha256 != null' "$OUT/harness/B/1/twin.json" >/dev/null \
  && jq -e '.verdict == "inconclusive" and (.reasons | index("catalog not captured"))' "$B/B/1/verdict.json" >/dev/null \
  && jq -e '.verdict == "fail" and .arms.B.verdict == "inconclusive" and .arms.B.attempts[0].reproduced' <<<"$check" >/dev/null \
  && grep -q "^stopped: B/1: the twin's config.toml is not the run's" <<<"$out" \
  && jq -e '.stopped | contains("config.toml is not the run")' "$OUT/record.json" >/dev/null; } \
  && ok "a twin unlike the run: no catalog.json in the bundle, which alone judges B/1 inconclusive; the capture kept beside it; stopped (exit 1)" \
  || no "twin mismatch: rc=$rc $out $check $(ls "$B/B/1" "$OUT/harness/B/1" 2>&1)"

# --- a capture that already rules out a pass: no session is started. A: the capture lists the probe as r0/... with no skill roots table, so
# its alias expands to nothing; C: the capture does not list the probe. Each attempt is void with session false, its run cleaned, its capture
# and verdict kept in OUT/harness, held by the record; no bundle, the qualification stops after one attempt (exit 1)
for case in 'A|no_roots|the capture lists the probe at r0/qprobe-[a-z2-7]*/SKILL.md, and its skill roots table defines no root it starts with' \
            'C|absent|the capture does not list the probe'; do
  arm=${case%%|*}; rest=${case#*|}; capture=${rest%%|*}; why=${rest#*|}
  mkstub "{\"capture\": \"$capture\"}"
  out=$(QA "$H" --arm "$arm" --disk "$T/d12$arm" --shm "$HID" 2>&1); rc=$?
  OUT=$(value OUT "$out"); WORK=$(value WORK "$out")
  { [ "$rc" = 1 ] && [ "$(runners "$WORK")" = 0 ] && [ ! -e "$OUT/bundle" ] && [ ! -e "$OUT/harness/$arm/2" ] \
    && grep -qE "^$arm/1: void, no session: $why: no session was started$" <<<"$out" \
    && grep -qE "^stopped: $arm/1: the offline capture rules out a pass \($why\), so no session was started: it goes to the owner$" <<<"$out" \
    && [ -f "$OUT/harness/$arm/1/catalog.json" ] && [ -f "$OUT/harness/$arm/1/prompt-input.txt" ] \
    && jq -e '.verdict == "void" and .session == false and (.reasons | length) == 1' "$OUT/harness/$arm/1/verdict.json" >/dev/null \
    && jq -e --arg a "$arm" '.bundle_sha256 == null and .check == null and (.scan | startswith("secret-scan pass")) and (.arms | keys) == [$a]
        and .arms[$a].verdict == "void" and (.arms[$a].attempts | length) == 1 and .arms[$a].attempts[0].session == false
        and (.stopped | contains("no session was started"))' "$OUT/record.json" >/dev/null \
    && [ "$(lists "$WORK")" = '[]' ] && [ -z "$(ls "$HID")" ] && [ "$(ls "$WORK")" = "$(printf 'journal.jsonl\nstate')" ]; } \
    && ok "a capture that rules out a pass ($arm, $capture): void with no session (no exec), the run cleaned, capture and verdict kept, the record holds it, stopped (exit 1)" \
    || no "no session ($arm, $capture): rc=$rc $out runners $(runners "$WORK") $(cat "$OUT/record.json" 2>&1)"
done

# the rule itself, for each capture: only a capture that lists l1 at a locator that expands to a delivered copy (or at an absolute path, which
# the twin lists in its own home) lets a session start
got=$(python3 -I -c '
import json, sys
sys.path.insert(0, sys.argv[1])
import codex_qualify as q
l1, copies = "qprobe-" + "a" * 24, ["/w/run/home/.codex/skills/qprobe-" + "a" * 24 + "/SKILL.md", "/w/run/clone/.agents/skills/qprobe-" + "a" * 24 + "/SKILL.md"]
def cap(entry, aliases=None):
    return {"entry": entry, "aliases": aliases or {}}
cases = {"failed": cap(None), "absent": cap("absent"), "other": cap({"name": "qprobe-" + "b" * 24, "locator": "r0/x/SKILL.md"}, {"r0": "/w"}),
         "no_alias": cap({"name": l1, "locator": "r0/%s/SKILL.md" % l1}), "elsewhere": cap({"name": l1, "locator": "r0/%s/SKILL.md" % l1}, {"r0": "/w/twin/skills"}),
         "home": cap({"name": l1, "locator": "r0/%s/SKILL.md" % l1}, {"r0": "/w/run/home/.codex/skills"}),
         "link": cap({"name": l1, "locator": "r1/%s/SKILL.md" % l1}, {"r1": "/w/run/clone/.agents/skills"}),
         "absolute": cap({"name": l1, "locator": "/w/twin/home/.codex/skills/%s/SKILL.md" % l1})}
print(json.dumps({k: q.ruled_out(c, l1, copies) for k, c in cases.items()}))' "$TOOL/tests/live" 2>&1)
jq -e '.home == null and .link == null and .absolute == null and .failed == "the capture failed (catalog not captured)"
    and .absent == "the capture does not list the probe" and (.other | startswith("the capture lists another probe than l1"))
    and (.no_alias | endswith("its skill roots table defines no root it starts with"))
    and (.elsewhere | contains("which expands to /w/twin/skills/")) and (.elsewhere | endswith("not to the delivered copy"))' <<<"$got" >/dev/null \
  && ok "ruled_out: a failed capture, no probe, another probe, an undefined alias and a root elsewhere rule out a pass; a delivered copy or an absolute path does not" \
  || no "ruled_out: $got"

# --- a scan that fails: the content of the result is removed and only the stub verdict stays
mkstub
mkdir -p "$T/badscan"
printf '#!/bin/sh\necho "gitleaks: broken on purpose" >&2\nexit 3\n' > "$T/badscan/gitleaks"; chmod 755 "$T/badscan/gitleaks"
out=$(PATH=$T/badscan:$PATH QA "$H" --arm B --disk "$T/d5" --shm "$HID" 2>&1); rc=$?
OUT=$(ls -d "$T"/d5/result.* 2>/dev/null | head -1)
{ [ "$rc" = 1 ] && [ "$(ls "$OUT")" = verdict.json ] && jq -e '.verdict == "scan-failed" and (.scan | startswith("secret-scan fail"))' "$OUT/verdict.json" >/dev/null \
  && grep -qF 'CODEX_HOME=~/.codex-members codex login' <<<"$out" && [ "$(lists "$(ls -d "$T"/d5/work.*)")" = '[]' ]; } \
  && ok "a failed scan: exit 1, only the verdict scan-failed is kept, the login to replace the token is named" || no "scan failed: rc=$rc $out $(ls "$OUT")"

# --- a run that cannot be cleaned stops the qualification after its attempt: no other attempt, so no name sweep meets what it left
NC=$T/tool-noclean; rm -rf "$NC"; cp -r "$TOOL" "$NC"; mv "$NC/bin/qargi" "$NC/bin/qargi.real"
printf '#!/usr/bin/env bash\n# the tool, but local clean fails\nif [ "${1:-}" = local ] && [ "${2:-}" = clean ]; then echo "clean fails on purpose" >&2; exit 1; fi\nexec "$(dirname "$0")/qargi.real" "$@"\n' > "$NC/bin/qargi"
chmod 755 "$NC/bin/qargi"
mkstub
out=$(QA "$NC/tests/live/codex_qualify.sh" --arm all --disk "$T/d7" --shm "$HID" 2>&1); rc=$?
OUT=$(value OUT "$out"); WORK=$(ls -d "$T"/d7/work.* 2>/dev/null | head -1)
RUN=$(jq -r 'select(.kind == "run") | .run' "$WORK/journal.jsonl" 2>/dev/null)
{ [ "$rc" = 1 ] && [ "$(sessions "$OUT" | grep -c '^\["exec"')" = 1 ] && [ "$(runners "$WORK")" = 1 ] && [ -d "$OUT/bundle/A/1" ] && [ ! -e "$OUT/bundle/C" ] && [ ! -e "$OUT/bundle/B" ] \
  && grep -qF "stopped: A/1: the run $RUN could not be cleaned" <<<"$out" && grep -qF "left: $RUN; remove it with:" <<<"$out" \
  && jq -e --arg r "$RUN" '.stopped | contains("the run " + $r + " could not be cleaned")' "$OUT/record.json" >/dev/null; } \
  && ok "a run that cannot be cleaned: the qualification stops after A/1 (no C, no B, no sweep), exit 1, the run named" \
  || no "clean fails: rc=$rc $out $(sessions "$OUT")"
out=$(QR "$H" --recover "$WORK" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$RUN" ] && [ "$(lists "$WORK")" = '[]' ] && [ -z "$(ls "$HID")" ] && [ -f "$OUT/record.json" ]; } \
  && ok "--recover with a tool that cleans: the run removed, SHM gone, the scanned result kept" || no "recover after a failed clean: rc=$rc $out"
rm -rf "$NC"

# --- the name sweep never opens a directory named home (a run's, with its copy of the sign-in) or a file named auth.json
SW=$T/sweep
mkdir -p "$SW/work/scratch/r/home/.codex" "$SW/work/x"
for f in scratch/r/home/.codex/auth.json scratch/r/home/.codex/config.toml x/auth.json x/note.txt; do echo qargi-test-l2-sweep > "$SW/work/$f"; done
got=$(python3 -I -c '
import json, sys
sys.path.insert(0, sys.argv[1])
import codex_qualify as q
opened, real = [], q.read_nofollow
q.read_nofollow = lambda p, *a: (opened.append(p), real(p, *a))[1]
hits, skipped = q.sweep({"l2": "qargi-test-l2-sweep"}, [sys.argv[2]])
print(json.dumps({"hits": [p for _, p in hits], "skipped": skipped, "opened": opened}))' "$TOOL/tests/live" "$SW/work" 2>&1)
jq -e --arg w "$SW/work" '.hits == [$w + "/x/note.txt"] and .opened == [$w + "/x/note.txt"]
    and (.skipped | sort) == [$w + "/scratch/r/home", $w + "/x/auth.json"]' <<<"$got" >/dev/null \
  && ok "the name sweep: a home directory and auth.json are skipped and named, never opened" || no "sweep: $got"

# --- killed during a run: the member and the runner live on; --recover stops them, cleans the run and voids the unscanned result
mkstub '{"hold": true}'
spawn_bg env QARGI_LIVE=1 bash "$H" --arm A --disk "$T/d6" --shm "$HID" --executable "$PY" --script "$STUB/codex" > "$T/killed.out" 2>&1
HPID=$SPAWNED_PID
end=$((SECONDS + 120))
held() { compgen -G "$T/d6/work.*/runtmp/*/held" >/dev/null; }
until held || [ "$SECONDS" -ge "$end" ] || ! kill -0 "$HPID" 2>/dev/null; do sleep 0.1; done
# the member's process id on the host (in the box it has its own): the stub's process, the program with the stub and exec as its first arguments
SPID=$(held && python3 -I -c 'import os, sys
want = [sys.argv[1].encode(), b"exec"]
for p in sorted(os.listdir("/proc")):
    try:
        with open("/proc/%s/cmdline" % p, "rb") as f:
            argv = f.read().split(b"\0")
    except OSError:
        continue
    if p.isdigit() and argv[1:3] == want:
        print(p)
        break' "$STUB/codex")
kill -KILL "$HPID" 2>/dev/null; wait "$HPID" 2>/dev/null
WORK=$(ls -d "$T"/d6/work.* 2>/dev/null | head -1)
RUN=$(jq -r 'select(.kind == "run") | .run' "$WORK/journal.jsonl" 2>/dev/null)
{ [ -n "$SPID" ] && kill -0 "$SPID" 2>/dev/null && [ -d "$RUN" ] && [ -n "$(env QARGI_CONF="$T/emptyconf" QARGI_STATE="$WORK/state" "$TOOL/bin/qargi" local list --json | jq -r '.runs[].run')" ]; } \
  && ok "killed during the run: its member is alive and qargi local list names the run" || no "kill: held=$SPID run=$RUN $(cat "$T/killed.out")"
out=$(QR "$H" --recover --disk "$T/d6" 2>&1); rc=$?
end=$((SECONDS + 30))
while [ -n "$SPID" ] && kill -0 "$SPID" 2>/dev/null && [ "$SECONDS" -lt "$end" ]; do sleep 0.1; done
OUT=$(ls -d "$T"/d6/result.* 2>/dev/null | head -1)
{ [ "$rc" = 0 ] && ! kill -0 "$SPID" 2>/dev/null && [ ! -e "$RUN" ] && [ "$(lists "$WORK")" = '[]' ] && [ -z "$(ls "$HID")" ] \
  && [ "$(ls "$WORK")" = "$(printf 'journal.jsonl\nstate')" ] && [ "$(ls "$OUT")" = verdict.json ] \
  && jq -e '.verdict == "interrupted"' "$OUT/verdict.json" >/dev/null && grep -q '^cleaned: no run and no residue is left' <<<"$out"; } \
  && ok "--recover: the member stopped, the run cleaned, qargi local list names no run and no residue, SHM gone, the result voided" \
  || no "recover: rc=$rc $out; member alive: $(kill -0 "$SPID" 2>/dev/null && echo yes); list: $(lists "$WORK"); $(ls "$HID" "$OUT" 2>&1)"
out=$(QR "$H" --recover --disk "$T/d6" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q 'closed, nothing to recover' <<<"$out"; } && ok "--recover again: nothing to do" || no "recover twice: rc=$rc $out"

# --- --recover removes nothing a journal names unless the harness made it: WORK itself, OUT a result.* beside it, SHM a qargi-qualify.* under a
# hidden place, each run under WORK/scratch
V=$T/victim
mkdir -p "$V" "$HID/victim" "$T/d8"
echo keep > "$V/file"; echo keep > "$HID/victim/file"
ln -s "$V" "$T/d8/result.link"
rbad=''
for case in "out|$V" "out|$T/d8/result.link" "shm|$V" "shm|$HID/victim" "shm|$T/d8/qargi-qualify.x" "work|$T/d8/work.other" \
            "run|$V" "run|SCRATCH/../../../victim" "twice|"; do
  k=${case%%|*}; v=${case#*|}
  W=$(mktemp -d "$T/d8/work.XXXXXX"); mkdir -p "$W/scratch"
  o=$T/d8/result.$(basename "$W"); s=$HID/qargi-qualify.$(basename "$W"); r=$W/scratch/run
  case $k in out) o=$v;; shm) s=$v;; run) r=${v/#SCRATCH/$W/scratch};; esac
  w=$W; [ "$k" != work ] || w=$v
  jq -nc --arg w "$w" --arg o "$o" --arg s "$s" '{kind: "roots", work: $w, out: $o, shm: $s}' > "$W/journal.jsonl"
  [ "$k" != twice ] || jq -nc --arg w "$W" --arg o "$V" --arg s "$V" '{kind: "roots", work: $w, out: $o, shm: $s}' >> "$W/journal.jsonl"
  jq -nc --arg r "$r" '{kind: "run", run: $r}' >> "$W/journal.jsonl"
  out=$(QR "$H" --recover "$W" 2>&1); rc=$?
  { [ "$rc" = 1 ] && grep -q '; nothing done$' <<<"$out" && [ -f "$V/file" ] && [ -f "$HID/victim/file" ] && [ -d "$W/scratch" ] && [ -L "$T/d8/result.link" ] \
    && [ "$(wc -l < "$W/journal.jsonl")" -le 3 ]; } || { rbad=1; no "recover with a journal whose $k is $v: rc=$rc $out"; }
done
[ -n "$rbad" ] || ok "--recover: a journal naming another WORK, an OUT, SHM or run the harness did not make, or its roots twice, removes nothing (exit 1)"
rm -rf "$HID/victim" "$T/d8"

# --- the runner's group is signalled only while its leader has the journalled start token: a leader with another token reuses the id (its
# group is gone, nothing is signalled); a group whose leader is gone cannot be told from one of a reused id (nothing is signalled, not stopped)
got=$(python3 -I -c '
import json, os, signal, subprocess, sys
sys.path.insert(0, sys.argv[1])
import codex_qualify as q
p = subprocess.Popen(["sleep", "60"], start_new_session=True)
tok = q.start_token(p.pid)
reused = q.stop_group(p.pid, str(int(tok) - 1), p, grace=1)
reused_alive = p.poll() is None
own = q.stop_group(p.pid, tok, p, grace=5)
own_alive = p.poll() is None
s = subprocess.Popen(["sh", "-c", "sleep 60 & echo $!; read x"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
child = int(s.stdout.readline())
stok = q.start_token(s.pid)
s.stdin.close()
s.wait()
orphan = q.stop_group(s.pid, stok, grace=1)
orphan_alive = q.start_token(child) is not None and q.stat_of(child)[0] != "Z"
os.kill(child, signal.SIGKILL)
print(json.dumps({"reused": list(reused), "reused_alive": reused_alive, "own": list(own), "own_alive": own_alive, "orphan": list(orphan),
                  "orphan_alive": orphan_alive}))' "$TOOL/tests/live" 2>&1)
jq -e '.reused == [true, null] and .reused_alive and .own == [true, null] and (.own_alive | not) and .orphan[0] == false
    and (.orphan[1] | contains("none was signalled")) and .orphan_alive' <<<"$got" >/dev/null \
  && ok "the runner's group: another start token signals nothing; the journalled leader's group is stopped; a leaderless group is left alone" \
  || no "group: $got"

exit $fail

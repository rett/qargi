#!/usr/bin/env bash
# The enabled set of runtimes of a project and its gate (the first task of the runtime-per-profile design): a project runs its members on its
# own runtime and on the extra runtimes of models.extra_runtimes.local, each approved with `qargi provider enable PROJECT --runtime NAME` (a plan,
# a token and the owner's words); a read-only role needs the barrier of its own runtime, and the acceptance of the project's runtime does not count
# for an extra one; a profile may name one of them. Hermetic and offline: a copy of the tool holds the fake runtimes (tests/fakeprov.sh), so the
# shipped definitions are never changed, and the sign-in of a fake runtime is a file of the test's own home. Run: tests/test_runtime_enable.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
SRC=$PWD
T=$(mktemp -d); fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T
unset QARGI_PROJECT QARGI_LEAD_RUNTIME
mkdir -p "$HOME" "$T/c/projects" "$T/s"
trap 'rm -rf "$T" "$HERMETIC"' EXIT

TOOL=$T/tool; mkdir -p "$TOOL"
copy_tool "$SRC" "$TOOL"
no_managed_settings "$TOOL"
DA=$TOOL/bin/qargi
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
# fakecx: the codex definition under another name (partial barrier, reads not confined); fakeyes: a barrier that holds; fakeno: none; fakeconf: its
# reads are confined (the claim of the definition); each has its sign-in under the test's home, outside any directory of a user's own sessions
BARRIER() { printf '.capabilities.read_only_barrier |= (.value = "%s" | .verified_on = "2026-11-11")' "$1"; }
fake_command_runtime "$SRC" "$TOOL" fakecx
fake_command_runtime "$SRC" "$TOOL" fakeyes "$(BARRIER yes)"
fake_command_runtime "$SRC" "$TOOL" fakeno "$(BARRIER no)"
fake_command_runtime "$SRC" "$TOOL" fakeconf '.dispatch.reads = {"confined": true, "exposes": [], "note": "nothing"}'
for r in fakecx fakeyes fakeno fakeconf; do mkdir -p "$HOME/.$r-members"; echo '{}' > "$HOME/.$r-members/auth.json"; done
for r in fakecx fakeyes fakeno fakeconf; do python3 -I "$TOOL/lib/provider.py" check "$r" >/dev/null 2>&1 || bad=$r; done
[ -z "${bad:-}" ] && ok "the fake command runtimes are valid" || no "fake command runtime $bad"

mkproj() { # NAME PROVIDER-JSON [EXTRAS-JSON]: stored answers with a repository of their own; EXTRAS is the list of models.extra_runtimes.local
  local repo=$T/repo-$1
  mkdir -p "$repo"
  jq -n --arg n "$1" --arg p "$repo" --argjson prov "$2" --argjson ex "${3:-null}" '{schema:1,project:$n,repo:{url:("https://github.com/example/" + $n),path:$p,long_lived:["main"]},
    roles:{build:{base:"main",push:{mode:"none"},effort:"medium"},review:{base:"main",push:{mode:"none"},effort:"medium"}},
    models:({provider:$prov} + (if $ex == null then {} else {extra_runtimes:{local:$ex}} end)),memory:{},budget_cents:500}' > "$T/c/projects/$1.json"
}
CC='{"local":"claude-code","cloud":"claude-platform"}'
ACC='{"by":"me","at":"2026-11-11T12:00:00Z","reason":"the owner said so"}'

# --- no extras: project validate of a project without them is what it was before the design (the fixture was recorded from the head before it)
for f in project project-command; do
  out=$({ "$DA" project validate "$SRC/tests/fixtures/runtime-no-extras/$f.json" 2>&1; echo "exit $?"; })
  [ "$out" = "$(cat "$SRC/tests/fixtures/runtime-no-extras/validate-$f.golden")" ] && ok "no extras: project validate of $f.json is as recorded" || no "no extras: validate of $f.json changed: $out"
done

# --- the enabled set: one function answers it
mkproj plain "$CC"
mkproj two "$CC" '["fakecx"]'
mkproj dup "$CC" '["fakecx","fakecx","claude-code"]'
mkproj nolocal '{"cloud":"claude-platform"}' '["fakecx"]'
out=$("$DA" provider runtimes plain 2>&1)
[ "$out" = "primary claude-code" ] && ok "runtimes: a project without extras has its own runtime and no extra" || no "runtimes of plain: $out"
out=$("$DA" provider runtimes two 2>&1)
[ "$out" = "primary claude-code
extra fakecx" ] && ok "runtimes: the primary, then each extra" || no "runtimes of two: $out"
out=$("$DA" provider runtimes dup 2>&1)
[ "$out" = "primary claude-code
extra fakecx" ] && ok "runtimes: an extra is listed once and the primary is never one" || no "runtimes of dup: $out"
"$DA" provider runtimes nolocal >/dev/null 2>&1; rc=$?
[ "$rc" = 2 ] && ok "runtimes: a project with no local runtime is refused (exit 2)" || no "runtimes of nolocal: rc=$rc"
"$DA" provider runtimes nosuch >/dev/null 2>&1; rc=$?
[ "$rc" = 2 ] && ok "runtimes: no such project is refused (exit 2)" || no "runtimes of nosuch: rc=$rc"

# --- the read-only barrier belongs to the runtime
rb() { python3 -I "$TOOL/lib/provider.py" require-barrier "$@"; }
mkproj bar "$CC" '["fakecx","fakeyes","fakeno"]'
jq --argjson a "$ACC" '.models.accept_no_barrier = {local: $a}' "$T/c/projects/bar.json" > "$T/bar.json" && mv "$T/bar.json" "$T/c/projects/bar.json"
out=$(rb fakeyes local --project bar 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -z "$out" ]; } && ok "an extra runtime whose barrier holds passes silently" || no "fakeyes: rc=$rc $out"
out=$(rb fakecx local --project bar 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q 'partial read-only barrier' <<<"$out"; } && ok "an extra runtime with a partial barrier passes and prints its note" || no "fakecx: rc=$rc $out"
out=$(rb fakeno local --project bar 2>&1); rc=$?
{ [ "$rc" = 4 ] && grep -q 'has no read-only barrier' <<<"$out" && ! grep -q 'qargi provider accept' <<<"$out"; } \
  && ok "an extra runtime with no barrier is refused (exit 4) even though the project accepted none for its own runtime, and no accept command is offered" || no "fakeno: rc=$rc $out"
mkproj bar2 '{"local":"fakeno","cloud":"claude-platform"}' '["fakecx"]'
jq --argjson a "$ACC" '.models.accept_no_barrier = {local: $a}' "$T/c/projects/bar2.json" > "$T/bar.json" && mv "$T/bar.json" "$T/c/projects/bar2.json"
out=$(rb fakeno local --project bar2 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -z "$out" ]; } && ok "the project's own runtime with no barrier still passes on the acceptance recorded for it" || no "own runtime with acceptance: rc=$rc $out"
mkproj bar3 '{"local":"fakeno","cloud":"claude-platform"}' '["fakecx"]'
out=$(rb fakeno local --project bar3 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'qargi provider accept fakeno --surface local --no-barrier --project bar3' <<<"$out"; } && ok "the project's own runtime with no barrier is refused with the accept command (exit 2), as before" || no "own runtime: rc=$rc $out"
out=$(rb fakeno local --project plain 2>&1); rc=$?
[ "$rc" = 2 ] && ok "a runtime that is not an extra of the project is judged as before (exit 2)" || no "not an extra: rc=$rc $out"
# the recorded acceptance is for the project's own runtime only: a runtime that is neither its own nor an enabled extra gets none
mkproj bar4 "$CC" '["fakecx"]'
jq --argjson a "$ACC" '.models.accept_no_barrier = {local: $a}' "$T/c/projects/bar4.json" > "$T/bar.json" && mv "$T/bar.json" "$T/c/projects/bar4.json"
out=$(rb fakeno local --project bar4 2>&1); rc=$?
{ [ "$rc" = 4 ] && grep -q 'not the project.s own runtime' <<<"$out" && ! grep -q 'qargi provider accept' <<<"$out"; } \
  && ok "acceptance-not-lent: a runtime that is neither the project's own nor an extra gets no acceptance (exit 4) from the one recorded for the own runtime" || no "fakeno on bar4: rc=$rc $out"
out=$(rb claude-code local --project bar4 2>&1); rc=$?
[ "$rc" = 0 ] && ok "and the project's own runtime is not affected" || no "own runtime on bar4: rc=$rc $out"

# barrier_guard SURFACE PROJECT [RUNTIME]: the shell gate the verbs call
guard() { ( . "$TOOL/lib/lib.sh"; barrier_guard "$@" ) 2>&1; }
out=$(guard local bar fakeno); rc=$?
{ [ "$rc" = 1 ] && grep -q 'qargi-refusal/1' <<<"$out" && grep -q '"code":"runtime-barrier-missing"' <<<"$out" && grep -q 'refused \[runtime-barrier-missing\] the runtime fakeno has no read-only barrier' <<<"$out"; } \
  && ok "barrier-guard-extra-missing: barrier_guard with an extra runtime that has no barrier raises runtime-barrier-missing (exit 1)" || no "guard fakeno: rc=$rc $out"
out=$(guard local bar fakecx); rc=$?
{ [ "$rc" = 0 ] && grep -q 'partial read-only barrier' <<<"$out"; } && ok "barrier_guard with an extra runtime that has a partial barrier passes with its note" || no "guard fakecx: rc=$rc $out"
out=$(guard local bar); rc=$?
{ [ "$rc" = 0 ] && grep -q 'partial read-only barrier' <<<"$out"; } && ok "barrier_guard with no runtime asks the project's own runtime, as before" || no "guard own: rc=$rc $out"
out=$(guard local bar4 fakeno); rc=$?
{ [ "$rc" = 1 ] && grep -q '"code":"runtime-barrier-missing"' <<<"$out"; } && ok "barrier_guard of a runtime that is not the project's own does not take its acceptance either (runtime-barrier-missing)" || no "guard bar4 fakeno: rc=$rc $out"
out=$(guard local bar3); rc=$?
{ [ "$rc" = 2 ] && grep -q 'qargi provider accept fakeno' <<<"$out"; } && ok "barrier_guard of a project whose own runtime has none is refused with the accept command (exit 2), as before" || no "guard bar3: rc=$rc $out"

# --- what the sandbox does not hold: the reads claim of a definition (dispatch.reads)
CX=$SRC/lib/providers/codex.json
[ "$(jq -r '.dispatch.reads.confined' "$CX")" = false ] && jq -e '.dispatch.reads.exposes == ["~/.codex"] and (.dispatch.reads.note | test("sessions"))' "$CX" >/dev/null \
  && ok "the shipped codex definition says that reads are not confined, and names ~/.codex" || no "codex.json: dispatch.reads"
jq -e '.capabilities.read_only_barrier.note | test("sessions") and test("history") and test("~/.codex") and test("not its reads")' "$CX" >/dev/null \
  && ok "the barrier note of the shipped codex definition names the reads: ~/.codex, its sessions and history" || no "codex.json: the barrier note"
out=$(rb codex local --project two 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q 'sessions' <<<"$out"; } && ok "the note is printed wherever the barrier is: require-barrier prints the whole of it" || no "codex note: rc=$rc $out"
out=$("$DA" provider reads-warning fakecx 2>&1)
[ "$out" = "members on fakecx can read the real ~/.codex (sessions, history, sign-in) and whatever else this account can read: reads are not confined" ] \
  && ok "reads-warning: the words of the plan, with the exposed paths and what they hold" || no "reads-warning fakecx: $out"
out=$("$DA" provider reads-warning fakeconf 2>&1); [ -z "$out" ] && ok "reads-warning: a runtime whose definition says reads are confined has none" || no "reads-warning fakeconf: $out"
out=$("$DA" provider reads-warning claude-code 2>&1); [ -z "$out" ] && ok "reads-warning: a runtime that works in the session has none" || no "reads-warning claude-code: $out"
fake_command_runtime "$SRC" "$TOOL" fakenoreads 'del(.dispatch.reads)'
out=$("$DA" provider reads-warning fakenoreads 2>&1)
[ "$out" = "members on fakenoreads can read whatever this account can read: reads are not confined" ] \
  && ok "reads-warning: a command runtime with no dispatch.reads counts as not confined, with no path named" || no "reads-warning fakenoreads: $out"
fake_command_runtime "$SRC" "$TOOL" fakebadreads '.dispatch.reads = {"confined": "no", "paths": []}'
mkdir -p "$HOME/.fakenoreads-members" "$HOME/.fakebadreads-members"
python3 -I "$TOOL/lib/provider.py" check fakebadreads >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 1 ] && grep -q 'dispatch.reads.confined' "$T/o" && grep -q 'dispatch.reads.paths: unknown key' "$T/o"; } \
  && ok "a malformed dispatch.reads fails provider check" || no "bad reads: rc=$rc $(cat "$T/o")"
out=$("$DA" provider reads-warning fakebadreads 2>&1)
[ "$out" = "members on fakebadreads can read whatever this account can read: reads are not confined" ] && ok "a malformed claim is no claim: reads are not confined, nothing named" || no "reads-warning fakebadreads: $out"
out=$("$DA" provider reads-warning nosuch 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -z "$out" ]; } && ok "reads-warning of an unknown runtime says nothing" || no "reads-warning nosuch: rc=$rc $out"

# --- provider enable|disable PROJECT --runtime NAME: the plan, the token, the approval
ok() { echo "ok $1"; }            # the named cases below print `ok NAME`
EN() { (cd "$T" && "$DA" provider enable "$@"); }      # not from inside a run directory: a member run stores no acknowledgement
tokof_() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$1"; }
answers_of() { jq -c '.models.extra_runtimes // "none"' "$T/c/projects/$1.json"; }
nlines() { local n; n=$(grep -c "provider:$1" "$T/s/audit.log" 2>/dev/null); echo "${n:-0}"; }
mkproj en1 "$CC"
out=$(EN en1 --runtime fakecx 2>&1); rc=$?
etok=$(tokof_ "$out")
{ [ "$rc" = 0 ] && [ -n "$etok" ] && [ "$(answers_of en1)" = '"none"' ] && [ "$(nlines enable)" = 0 ]; } && ok "enable-plan: without --plan and --approved it prints the plan and a token and changes nothing" || no "plan: rc=$rc $out"
grep -q '^runtime: fakecx (shipped), mode command, serves the local surface' <<<"$out" && grep -q "^executable: $TOOL/stubs/fakecx -> $TOOL/stubs/fakecx" <<<"$out" \
  && ok "the plan names the runtime, its origin, its mode and the executable it would resolve" || no "plan head: $out"
grep -q "^link: ~/.fakecx-members/auth.json -> auth.json (real path $(realpath "$HOME")/.fakecx-members/auth.json): present, not inside ~/.codex" <<<"$out" \
  && grep -q '^runs that share a link source run one at a time' <<<"$out" && ok "link-source-present: the plan prints the link source, its real path, present, and that it is not inside ~/.codex" || no "plan link: $out"
grep -q '^read-only barrier: partial (verified 2026-11-11): .*sessions' <<<"$out" \
  && grep -q '^read-only roles (review) on fakecx run under the partial barrier: no `provider accept` is asked and none counts' <<<"$out" \
  && ok "the plan prints the whole barrier note, and that a read-only role runs under the partial barrier with no acceptance" || no "plan barrier: $out"
grep -q '^a read-only member on fakecx reads and reports and runs nothing that writes' <<<"$out" && ok "the plan says a read-only member reads and runs nothing" || no "plan reading review: $out"
grep -q '^model and effort of a run on fakecx are requested, not confirmed: the override claims are unverified' <<<"$out" && ok "the plan says the model and effort are requested, not confirmed" || no "plan model: $out"
grep -q '^reads: members on fakecx can read the real ~/.codex (sessions, history, sign-in) and whatever else this account can read: reads are not confined$' <<<"$out" \
  && grep -q '^the owner.s approval words must contain: "reads are not confined"$' <<<"$out" && ok "reads-warning: the plan warns, with the exposed paths, and names the phrase the approval must carry" || no "plan reads: $out"
grep -q '^hidden paths: /dev' <<<"$out" && grep -q '^not available to a member on fakecx: a qargi guard hook' <<<"$out" && ok "the plan names the hidden paths and what the runtime lacks" || no "plan hidden: $out"
grep -q '^tool packs of role build: none$' <<<"$out" && grep -q '^tool packs of role review: none$' <<<"$out" && grep -q '^the MCP servers of tool packs run outside the sandbox' <<<"$out" \
  && ok "the plan says tool packs: none for a role without one" || no "plan tool packs none: $out"
# a tool pack linked to one role is listed for that role only, with its scope
mkdir -p "$T/c/packs"
printf '{"links":[{"scope":"project-role","project":"en1","role":"build","pack":"tool:kb"},{"scope":"user","pack":"tool:notes"},{"scope":"user","pack":"skill:style"}]}\n' > "$T/c/packs/links.json"
out2=$(EN en1 --runtime fakecx 2>&1)
grep -q '^tool packs of role build: kb (project-role), notes (user)$' <<<"$out2" && grep -q '^tool packs of role review: notes (user)$' <<<"$out2" \
  && ok "tool-packs-listed: each role's tool packs with their scope, and none of a skill pack" || no "plan tool packs: $out2"
[ "$(tokof_ "$out2")" != "$etok" ] && ok "the token covers the packs listed: a pack linked later is another plan" || no "the token did not move with the packs"
rm -f "$T/c/packs/links.json"
out=$(EN en1 --runtime fakecx 2>&1); etok=$(tokof_ "$out")

# approvals: the phrase is the owner's words
EN en1 --runtime fakecx --plan wrong --approved "go ahead, reads are not confined" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 1 ] && grep -q 'qargi-refusal/1' "$T/e" && grep -q '"code":"plan-stale"' "$T/e" && [ "$(answers_of en1)" = '"none"' ]; } && ok "a wrong token is plan-stale and stores nothing" || no "wrong token: rc=$rc $(cat "$T/e")"
EN en1 --runtime fakecx --approved "go" >"$T/o" 2>"$T/e"; rc=$?
[ "$rc" = 2 ] && ok "--approved without --plan is a usage error (exit 2)" || no "approved without plan: rc=$rc"
EN en1 --runtime fakecx --plan "$etok" --approved "go ahead" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 1 ] && grep -q '"code":"runtime-reads-unacknowledged"' "$T/e" && grep -q 'refused \[runtime-reads-unacknowledged\] the approval of the runtime fakecx does not carry the phrase' "$T/e" \
  && [ "$(answers_of en1)" = '"none"' ] && [ "$(nlines enable)" = 0 ]; } && ok "reads-unacknowledged: an approval without the phrase is runtime-reads-unacknowledged (exit 1), stores nothing and writes no audit line" || no "no phrase: rc=$rc $(cat "$T/e")"
EN en1 --runtime fakecx --plan "$etok" --approved "all threads are not confined, they said" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 1 ] && grep -q '"code":"runtime-reads-unacknowledged"' "$T/e" && [ "$(answers_of en1)" = '"none"' ] && [ "$(nlines enable)" = 0 ]; } \
  && ok "reads-phrase-as-words: 'threads are not confined' does not carry the phrase (runtime-reads-unacknowledged, nothing stored)" || no "threads: rc=$rc $(cat "$T/e")"
# a hyphen is part of a word: the phrase inside a longer hyphenated word is not carried, as it is not inside a longer word
for words in "xreads are not confined" "x-reads are not confined" "reads are not confined-x" "reads are not confined_x" "pre-reads are not confined, they said"; do
  EN en1 --runtime fakecx --plan "$etok" --approved "$words" >"$T/o" 2>"$T/e"; rc=$?
  { [ "$rc" = 1 ] && grep -q '"code":"runtime-reads-unacknowledged"' "$T/e" && [ "$(answers_of en1)" = '"none"' ] && [ "$(nlines enable)" = 0 ]; } \
    && ok "reads-phrase-as-words: '$words' does not carry the phrase" || no "hyphen ($words): rc=$rc $(cat "$T/e")"
done
EN en1 --runtime fakecx --plan "$etok" --approved "go ahead, reads  ARE
not Confined" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 0 ] && [ "$(answers_of en1)" = '{"local":["fakecx"]}' ]; } && ok "reads-acknowledged: the same token is still good, and words that carry the phrase (other letter case, runs of blanks) store it" || no "phrase: rc=$rc $(cat "$T/e" "$T/o")"
{ [ "$(nlines enable)" = 1 ] && tail -1 "$T/s/audit.log" | jq -e '.verb == "provider:enable" and (.approved | test("ARE")) and (.detail | test("^en1 runtime fakecx "))' >/dev/null; } \
  && ok "one audit line keeps the words of the approval" || no "audit: $(tail -2 "$T/s/audit.log")"
{ jq -e '.models.reads_ack.local.fakecx | keys == ["at","by"] and (.by | length > 0) and (.at | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z$"))' "$T/c/projects/en1.json" >/dev/null \
  && tail -1 "$T/s/audit.log" | jq -e '.detail | test("reads-acknowledged$")' >/dev/null && grep -q '^recorded the acknowledgement of read exposure for fakecx' "$T/o"; } \
  && ok "reads-ack-by-enable: the enable of an extra runtime that does not confine reads also records the owner's acknowledgement ({by, at}), and the audit line says so" || no "enable ack: $(jq -c .models "$T/c/projects/en1.json") $(tail -1 "$T/s/audit.log") $(cat "$T/o")"
[ "$("$DA" provider reads-ack en1 fakecx; echo "rc=$?")" = "acknowledged
rc=0" ] && ok "reads-ack: the helper says acknowledged (exit 0) for a runtime with a record" || no "reads-ack en1"
[ "$("$DA" provider runtimes en1)" = "primary claude-code
extra fakecx" ] && "$DA" project validate en1 >/dev/null 2>&1 && ok "the enabled set has the runtime and the answers stay valid for project validate" || no "after enable: $("$DA" project validate en1 2>&1)"
out=$(EN en1 --runtime fakecx 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q 'nothing to do: fakecx is enabled for en1 already' <<<"$out" && [ "$(nlines enable)" = 1 ]; } && ok "enabling again says so and records nothing more" || no "again: $out"

# a runtime whose definition says reads are confined: no warning, no phrase
mkproj en2 "$CC"
out=$(EN en2 --runtime fakeconf 2>&1); etok=$(tokof_ "$out")
{ grep -q '^reads: confined, as the definition of fakeconf claims' <<<"$out" && ! grep -q 'reads are not confined' <<<"$out"; } && ok "a runtime that confines reads prints no warning and names no phrase" || no "confined plan: $out"
EN en2 --runtime fakeconf --plan "$etok" --approved "go" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 0 ] && [ "$(answers_of en2)" = '{"local":["fakeconf"]}' ]; } && ok "and its approval asks for no phrase" || no "confined apply: rc=$rc $(cat "$T/e")"
{ [ "$(jq -c '.models | has("reads_ack")' "$T/c/projects/en2.json")" = false ] && ! tail -1 "$T/s/audit.log" | jq -e '.detail | test("reads-acknowledged")' >/dev/null \
  && [ "$("$DA" provider reads-ack en2 fakeconf)" = not-needed ]; } && ok "reads-ack-not-needed: a runtime that confines reads records no acknowledgement and needs none" || no "confined ack: $(jq -c .models "$T/c/projects/en2.json")"

# disable: a plan, a token, no phrase; two runtimes enabled, one stopped
out=$(EN en2 --runtime fakecx 2>&1); etok=$(tokof_ "$out")
EN en2 --runtime fakecx --plan "$etok" --approved "yes, reads are not confined" >/dev/null 2>&1
[ "$(answers_of en2)" = '{"local":["fakeconf","fakecx"]}' ] && ok "a second runtime is added to the list" || no "second: $(answers_of en2)"
out=$("$DA" provider disable en2 --runtime fakeconf 2>&1); etok=$(tokof_ "$out")
{ grep -q '^disable runtime fakeconf for project en2' <<<"$out" && grep -q 'becomes \["fakecx"\]' <<<"$out" && [ "$(answers_of en2)" = '{"local":["fakeconf","fakecx"]}' ]; } && ok "the disable plan shows what the list becomes and changes nothing" || no "disable plan: $out"
"$DA" provider disable en2 --runtime fakeconf --plan "$etok" --approved "stop it" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 0 ] && [ "$(answers_of en2)" = '{"local":["fakecx"]}' ] && [ "$(nlines disable)" = 1 ]; } && ok "disable applies with no phrase, and leaves one audit line" || no "disable: rc=$rc $(cat "$T/e")"
out=$("$DA" provider disable en2 --runtime fakeconf 2>&1)
grep -q 'nothing to do: fakeconf is not enabled for en2' <<<"$out" && ok "disabling what is not enabled says so" || no "disable twice: $out"
out=$("$DA" provider disable en2 --runtime fakecx 2>&1); etok=$(tokof_ "$out")
"$DA" provider disable en2 --runtime fakecx --plan "$etok" --approved "last one" >/dev/null 2>&1
[ "$(answers_of en2)" = '{"local":[]}' ] && [ "$("$DA" provider runtimes en2)" = "primary claude-code" ] && ok "an empty list is no extra runtime" || no "empty list: $(answers_of en2)"

# the refusals of the plan
check_unusable() { # NAME WHY: the code, its field, exit 1, no token, nothing stored
  local out rc
  out=$(EN en3 --runtime "$1" 2>&1); rc=$?
  { [ "$rc" = 1 ] && grep -q '"code":"runtime-unusable"' <<<"$out" && grep -q "name=$1 why=$2" <<<"$out" && ! grep -q '^plan token' <<<"$out" && [ "$(answers_of en3)" = '"none"' ]; } \
    && ok "runtime-unusable $2: $1" || no "unusable $1: rc=$rc $out"
}
mkproj en3 "$CC"
fake_runtime "$SRC" "$TOOL" fakeinsession local
check_unusable claude-code is-primary
check_unusable fakeinsession not-command
check_unusable claude-platform not-local
mkdir -p "$T/c/packs/providers"
out=$(python3 -I "$TOOL/lib/provider.py" new draftcx --kind provider --from command 2>&1)
python3 -I "$TOOL/lib/provider.py" new draftcx --kind provider --from command --plan "$(tokof_ "$out")" --approved "a draft for the test" >/dev/null 2>&1 || no "the draft pack was not made"
check_unusable draftcx not-sealed
out=$(EN en3 --runtime nosuchcx 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q "no runtime 'nosuchcx'" <<<"$out"; } && ok "an unknown runtime is refused naming the list" || no "unknown: rc=$rc $out"
out=$(EN en3 --runtime 'a b' 2>&1); rc=$?
[ "$rc" = 2 ] && ok "a bad runtime name is a usage error (exit 2)" || no "bad name: rc=$rc $out"
out=$(EN nosuch --runtime fakecx 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "no stored answers for project 'nosuch'" <<<"$out" && ok "no such project is refused" || no "no project: rc=$rc $out"
mkproj en4 '{"cloud":"claude-platform"}'
out=$(EN en4 --runtime fakecx 2>&1); rc=$?
[ "$rc" = 2 ] && ok "a project with no local runtime is refused (exit 2)" || no "no local runtime: rc=$rc $out"

# link sources: missing, inside ~/.codex, none; the plan prints the verdict and no token
mkproj en5 "$CC"
mv "$HOME/.fakecx-members/auth.json" "$HOME/.fakecx-members/auth.gone"
out=$(EN en5 --runtime fakecx 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q ': missing, not inside ~/.codex' <<<"$out" && grep -q 'does not exist' <<<"$out" && ! grep -q '^plan token' <<<"$out"; } \
  && ok "link-source-missing: the plan says missing, the refusal is the one prepare gives, and no token is printed" || no "missing: rc=$rc $out"
mv "$HOME/.fakecx-members/auth.gone" "$HOME/.fakecx-members/auth.json"
mkdir -p "$HOME/.codex"; echo '{}' > "$HOME/.codex/auth.json"
mkdir -p "$HOME/.fakedirsrc-members/auth.json"
fake_command_runtime "$SRC" "$TOOL" fakedirsrc '.dispatch.home.link = [{from: "~/.fakedirsrc-members/auth.json", to: "auth.json"}]'
out=$(EN en5 --runtime fakedirsrc 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q ': not a regular file, not inside ~/.codex' <<<"$out" && ! grep -q ': missing' <<<"$out" && grep -q 'is not a regular file' <<<"$out" && ! grep -q '^plan token' <<<"$out"; } \
  && ok "link-source-directory: a directory as the sign-in is called not a regular file in the plan, not missing, and no token is printed" || no "directory source: rc=$rc $out"
mkdir -p "$HOME/.fakeln-members"; ln -s "$HOME/.codex/auth.json" "$HOME/.fakeln-members/auth.json"
fake_command_runtime "$SRC" "$TOOL" fakeln
out=$(EN en5 --runtime fakeln 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'refused: the sign-in ~/.fakeln-members/auth.json for fakeln member runs resolves inside ~/.codex' <<<"$out" && ! grep -q '^plan token' <<<"$out" && [ "$(answers_of en5)" = '"none"' ]; } \
  && ok "link-source-refused-in-plan: a link source that resolves into ~/.codex (through a link) is refused by the plan, with no token" || no "inside .codex: rc=$rc $out"
mkdir -p "$HOME/.fakedir-members"; ln -s "$HOME/.codex" "$HOME/.fakedir-members/real"
fake_command_runtime "$SRC" "$TOOL" fakedir '.dispatch.home.link = [{from: "~/.fakedir-members/real/auth.json", to: "auth.json"}]'
out=$(EN en5 --runtime fakedir 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'resolves inside ~/.codex' <<<"$out" && ! grep -q '^plan token' <<<"$out"; } && ok "link-source-symlink-into: a source below a link to ~/.codex is refused too" || no "symlink dir: rc=$rc $out"
fake_command_runtime "$SRC" "$TOOL" fakenolink '.dispatch.home.link = []'
out=$(EN en5 --runtime fakenolink 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^links: none$' <<<"$out" && ! grep -q 'run one at a time' <<<"$out" && grep -q '^plan token' <<<"$out"; } && ok "a runtime with no link prints links: none" || no "links none: rc=$rc $out"

# the answer is gated: no project verb stores it
mkproj en6 "$CC"
cp "$T/c/projects/en6.json" "$T/before.json"
"$DA" project set en6 models.extra_runtimes.local '["fakecx"]' >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 2 ] && grep -q 'qargi provider enable PROJECT --runtime NAME' "$T/o" && cmp -s "$T/before.json" "$T/c/projects/en6.json"; } && ok "project set refuses models.extra_runtimes and names the verb" || no "project set: rc=$rc $(cat "$T/o")"
"$DA" project set en6 models '{"provider":{"local":"claude-code"},"extra_runtimes":{"local":["fakecx"]}}' >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 2 ] && cmp -s "$T/before.json" "$T/c/projects/en6.json"; } && ok "nor as a key of a whole models object" || no "project set models: rc=$rc $(cat "$T/o")"
jq '.models.extra_runtimes = {local: ["fakecx"]}' "$T/before.json" > "$T/new.json"
"$DA" project init en6 --answers "$T/new.json" --force >"$T/o" 2>&1; rc=$?
{ [ "$rc" != 0 ] && cmp -s "$T/before.json" "$T/c/projects/en6.json"; } && ok "project init --answers does not add it either" || no "project init: rc=$rc $(cat "$T/o")"
"$DA" project unset en6 models.extra_runtimes >"$T/o" 2>&1; rc=$?
[ "$rc" -le 2 ] && ok "unset of an answer that is not there changes nothing" || no "unset: rc=$rc"
python3 -I "$TOOL/lib/gated_answers.py" store en6 models.extra_runtimes '["fakecx"]' --conf "$T/c" >/dev/null 2>&1 && no "gated_answers stored a path it was not given" || ok "gated_answers stores models.extra_runtimes.local and no other path of it"

# project validate: the shape of the answer is checked, what can change outside the answers is a finding
vproj() { # NAME EXTRAS-JSON
  mkproj "$1" "$CC" "$2"
}
vproj v1 '["fakecx","fakecx"]'
vproj v2 '["claude-code"]'
vproj v3 '"fakecx"'
vproj v4 '["bad name"]'
for p in v1 v2 v3 v4; do "$DA" project validate "$p" >"$T/o" 2>&1; rc=$?; [ "$rc" = 1 ] && ok "validate refuses models.extra_runtimes.local of $p: $(head -1 "$T/o" | cut -c1-100)" || no "validate $p: rc=$rc $(cat "$T/o")"; done
jq '.models.extra_runtimes.cloud = ["x"]' "$T/c/projects/en1.json" > "$T/v5.json"
"$DA" project validate "$T/v5.json" 2>&1 | grep -q 'models.extra_runtimes.cloud: not a surface with extra runtimes' && ok "only the local surface has extra runtimes" || no "validate cloud extras"
vproj f1 '["nosuchcx","fakeinsession","claude-platform","draftcx","fakecx"]'
out=$("$DA" project validate f1 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^finding: models.extra_runtimes.local 'nosuchcx' cannot be used: no runtime 'nosuchcx'" <<<"$out" \
  && grep -q "^finding: models.extra_runtimes.local 'fakeinsession' cannot be used: not-command" <<<"$out" && grep -q "^finding: models.extra_runtimes.local 'claude-platform' cannot be used: not-local" <<<"$out" \
  && grep -q "^finding: models.extra_runtimes.local 'draftcx' cannot be used: not-sealed" <<<"$out" && ! grep -q "'fakecx'" <<<"$out"; } && ok "an extra that is unknown, in-session, not local or unsealed is a finding, and a usable one is none" || no "findings: rc=$rc $out"

# --- a read-only local run of an extra runtime: the acceptance recorded for the project's own runtime does not count for it
# (the verb passes the project's own runtime until it takes a profile's runtime, so these calls name the runtime as that change will)
HOOK='{"input":"json-stdin","tool_pointer":"/event/tool","command_pointer":"/event/args/cmd","cwd_pointer":"/workdir","path_pointers":{"write":["/event/args/target"],"read":["/event/args/target"]},
  "tool_names":{"shell":["run_shell"],"write":["patch_file"],"read":["open_file"]},"deny":{"exit":2,"stream":"stderr"},"allow":{"exit":0}}'
export PATH=$TOOL/stubs:$PATH          # the stubs are found by name, as a runtime's command is
# the shipped codex hides /dev from its member's commands, and this test's directory may lie there (a TMPDIR under /dev/shm): the fakes hide a directory of the test's
NOHIDE='.dispatch.hidden_paths.prefixes = ["'"$T"'/hidden-nowhere"]'
fake_command_runtime "$SRC" "$TOOL" lryes "$(BARRIER yes) | .dispatch.argv[0] = \"lryes\" | $NOHIDE"
fake_command_runtime "$SRC" "$TOOL" lrno "$(BARRIER no) | .dispatch.argv[0] = \"lrno\" | $NOHIDE"
fake_command_runtime "$SRC" "$TOOL" lrhk '.dispatch.argv |= map(select(type != "object" or .class != "read-only")) | .dispatch.argv[0] = "lrhk" | .barrier = {kind: "hook", hook: '"$HOOK"'} | '"$NOHIDE"
for r in lryes lrno lrhk; do mkdir -p "$HOME/.$r-members"; echo '{}' > "$HOME/.$r-members/auth.json"; done
git init -q -b main "$T/lrrepo" && git -C "$T/lrrepo" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
mkproj lr '{"local":"lryes","cloud":"claude-platform"}' '["lrno","lrhk"]'
jq --arg p "$T/lrrepo" '.repo.path = $p' "$T/c/projects/lr.json" > "$T/lr.json" && mv "$T/lr.json" "$T/c/projects/lr.json"
# a run starts a native program only (lib/runtime_exec.py) and the stubs are scripts: the project pins a copy of bash with each stub as its script
native_copy "$(realpath "$HOME")/native/sh"
for r in lryes lrno lrhk; do pin_program "$T/c/projects/lr.json" "$r" "$(realpath "$HOME")/native/sh" "$(realpath "$TOOL/stubs/$r")"; done
eval "$("$DA" local prepare --repo "$T/lrrepo" --base main --slug lr1 --scratch "$T" --role review | sed '/^$/,$d' | sed 's/^/export /')"
printf 'TASK: look\nDONE: a report\n' > "$RUN/task.md"
# a run prepared before command requests names no runtime, so it may be run with any: the fixture of tests/test_local_run.sh
python3 -I - "$RUN" "$SRC/lib" <<'PY'
import json, os, sys
sys.path.insert(0, sys.argv[2])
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
lrun() { python3 -I "$TOOL/lib/local_run.py" "$RUN" --project lr --runtime "$1" --class read-only --dry-run 2>&1; }
out=$(lrun lryes); rc=$?
{ [ "$rc" = 0 ] && grep -q '^ARGV=' <<<"$out"; } && ok "local-run-extra: the project's own runtime with a barrier goes on" || no "own runtime, dry: rc=$rc $out"
out=$(lrun lrno); rc=$?
{ [ "$rc" = 2 ] && grep -q 'lrno has no read-only barrier on local' <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
  && ok "local-run-extra: an extra runtime with no barrier is refused (exit 2) and nothing starts" || no "extra without barrier: rc=$rc $out"
jq --argjson a "$ACC" '.models.accept_no_barrier = {local: $a}' "$T/c/projects/lr.json" > "$T/lr.json" && mv "$T/lr.json" "$T/c/projects/lr.json"
out=$(lrun lrno); rc=$?
{ [ "$rc" = 2 ] && ! grep -q '^ARGV=' <<<"$out"; } && ok "local-run-extra: the acceptance of the project's own runtime does not let it start" || no "extra, accepted: rc=$rc $out"
out=$(lrun lrhk); rc=$?
{ [ "$rc" = 2 ] && grep -q 'is a hook, which a local run does not apply' <<<"$out" && grep -q 'does not count for lrhk' <<<"$out" && ! grep -q 'provider accept' <<<"$out" && ! grep -q '^ARGV=' <<<"$out"; } \
  && ok "local-run-extra: nor does it exempt an extra runtime whose barrier nothing in a local run applies; no accept command is offered" || no "extra hook, accepted: rc=$rc $out"
jq 'del(.models.accept_no_barrier)' "$T/c/projects/lr.json" > "$T/lr.json" && mv "$T/lr.json" "$T/c/projects/lr.json"
out=$(lrun lrhk); rc=$?
{ [ "$rc" = 2 ] && grep -q 'is a hook' <<<"$out"; } && ok "local-run-extra: and without an acceptance it is refused the same way" || no "extra hook: rc=$rc $out"

# --- profiles.NAME.runtime: a profile selects among the runtimes the project enabled, and its model is checked against that runtime
profproj() { # NAME EXTRAS-JSON PROFILES-JSON
  mkproj "$1" "$CC" "$2"
  jq --argjson p "$3" '.profiles = $p' "$T/c/projects/$1.json" > "$T/pp.json" && mv "$T/pp.json" "$T/c/projects/$1.json"
}
vcase() { # NAME WANTED-EXIT [GREP]: project validate
  local out rc
  out=$("$DA" project validate "$1" 2>&1); rc=$?
  { [ "$rc" = "$2" ] && { [ -z "${3:-}" ] || grep -q -- "$3" <<<"$out"; }; } && ok "validate $1: exit $2${3:+, $3}" || no "validate $1: rc=$rc (wanted $2) $out"
}
CXB='{"codex-build":{"base":"worker","tier":"balanced","effort":"high","runtime":"fakecx","abilities":["build"]},"codex-review":{"base":"reviewer","tier":"deep","effort":"high","runtime":"fakecx"}}'
profproj pr1 '["fakecx"]' "$CXB"
vcase pr1 0
profproj pr2 null "$CXB"
vcase pr2 1 'profiles.codex-build.runtime: fakecx is not enabled for this project (qargi provider enable PROJECT --runtime fakecx)'
profproj pr3 '["fakecx"]' '{"codex-build":{"base":"worker","tier":"balanced","model":"gpt-6-luna","runtime":"fakecx","abilities":["build"]}}'
vcase pr3 0
profproj pr4 '["fakecx"]' '{"codex-build":{"base":"worker","tier":"balanced","model":"claude-opus-5-5","runtime":"fakecx","abilities":["build"]}}'
vcase pr4 1 'profiles.codex-build.model: .*a model id like gpt-'
profproj pr5 '["fakecx"]' '{"claude-build":{"base":"worker","tier":"balanced","model":"gpt-6-luna","abilities":["build"]}}'
vcase pr5 1 'profiles.claude-build.model'
profproj pr6 null '{"own":{"base":"worker","tier":"balanced","model":"claude-opus-5-5","runtime":"claude-code","abilities":["build"]}}'
vcase pr6 0
profproj pr7 '["fakecx"]' '{"codex-build":{"base":"worker","tier":"ultra","runtime":"fakecx"}}'
vcase pr7 1 'profiles.codex-build.tier: one of fast, balanced, deep, frontier'
profproj pr8 '["fakecx"]' '{"codex-build":{"base":"worker","runtime":3}}'
vcase pr8 1 'profiles.codex-build.runtime: a runtime name'
profproj pr9 '["fakecx"]' '{"codex-build":{"base":"worker","runtime":"fakeyes"}}'
vcase pr9 1 'fakeyes is not enabled'
fake_command_runtime "$SRC" "$TOOL" fakenoeffort '.models.catalog = "noeffort"'
mkdir -p "$HOME/.fakenoeffort-members"; echo '{}' > "$HOME/.fakenoeffort-members/auth.json"
jq '.effort.max = null' "$SRC/lib/providers/catalogs/openai.json" | jq '.family = "noeffort"' > "$TOOL/lib/providers/catalogs/noeffort.json"
profproj pr10 '["fakenoeffort"]' '{"codex-build":{"base":"worker","effort":"max","runtime":"fakenoeffort"}}'
vcase pr10 1 'effort: max is not an effort level of the runtime fakenoeffort'
profproj pr11 '["fakenoeffort"]' '{"codex-build":{"base":"worker","effort":"high","runtime":"fakenoeffort"}}'
vcase pr11 0
# a project without extras and without a profile runtime: validate is what it was (a second look at the fixture, with its profiles)
vcase en6 0
# project set of a profile's runtime: it selects among the enabled runtimes, so it is checked and stored by the plain verb
profproj pr12 null '{"codex-build":{"base":"worker","tier":"balanced","effort":"high","abilities":["build"]}}'
"$DA" project set pr12 profiles.codex-build.runtime fakecx >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 1 ] && grep -q 'that would make the project invalid' "$T/o" && [ "$(jq -r '.profiles["codex-build"].runtime // "none"' "$T/c/projects/pr12.json")" = none ]; } \
  && ok "project set of a profile's runtime that is not enabled is refused by validate and changes nothing" || no "set not enabled: rc=$rc $(cat "$T/o")"
out=$(EN pr12 --runtime fakeconf 2>&1); etok=$(tokof_ "$out")
EN pr12 --runtime fakeconf --plan "$etok" --approved "go" >/dev/null 2>&1
"$DA" project set pr12 profiles.codex-build.runtime fakeconf >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 0 ] && [ "$(jq -r '.profiles["codex-build"].runtime' "$T/c/projects/pr12.json")" = fakeconf ]; } && ok "and stored once the runtime is enabled" || no "set enabled: rc=$rc $(cat "$T/o")"
# a runtime a profile names cannot be disabled
out=$("$DA" provider disable pr12 --runtime fakeconf 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'profile codex-build of project pr12 names the runtime fakeconf: unset profiles.NAME.runtime first' <<<"$out" && ! grep -q '^plan token' <<<"$out" && [ "$(answers_of pr12)" = '{"local":["fakeconf"]}' ]; } \
  && ok "disable is refused while a profile names the runtime, with no token" || no "disable with a profile: rc=$rc $out"
cmd=$(sed -n 's/.*(\(qargi project unset pr12 profiles[^)]*\)).*/\1/p' <<<"$out")
[ "$cmd" = "qargi project unset pr12 profiles.codex-build.runtime" ] && ok "the refusal names the unset it asks for, the profile's name with its hyphen" || no "disable refusal command: [$cmd] $out"
out=$(cd "$T" && "$DA" project unset pr12 profiles.codex-build.runtime 2>&1); rc=$?      # not from inside a run directory: unset is the lead's verb
{ [ "$rc" = 0 ] && [ "$(jq -r '.profiles["codex-build"].runtime // "none"' "$T/c/projects/pr12.json")" = none ] && [ "$(jq -r '.profiles["codex-build"].base' "$T/c/projects/pr12.json")" = worker ]; } \
  && ok "project unset takes that path (a hyphen in a name of the path) and removes the runtime of the profile only" || no "unset of a hyphenated path: rc=$rc $out"
out=$("$DA" provider disable pr12 --runtime fakeconf 2>&1); etok=$(tokof_ "$out")
"$DA" provider disable pr12 --runtime fakeconf --plan "$etok" --approved "ok" >/dev/null 2>&1
[ "$(answers_of pr12)" = '{"local":[]}' ] && ok "and disabled once it does not" || no "disable after unset: $(answers_of pr12)"

# --- where a runtime becomes the project's own: the reads warning is printed, no phrase is asked, and validate stays silent
W='warning: members on fakecx can read the real ~/.codex (sessions, history, sign-in) and whatever else this account can read: reads are not confined'
mkdir -p "$T/newparent"
out=$("$DA" project new nwa --dir "$T/newparent/nwa" --provider-local fakecx --provider-cloud claude-platform 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "  $W" <<<"$out" && grep -q '^plan token' <<<"$out"; } && ok "reads-warning-at-new: the plan of project new prints the warning for a local runtime that does not confine reads, and asks for no phrase" || no "new: rc=$rc $out"
out=$("$DA" project new nwb --dir "$T/newparent/nwb" --provider-local claude-code --provider-cloud claude-platform 2>&1)
! grep -q 'warning:' <<<"$out" && ok "nothing for a runtime that works in the session" || no "new in-session: $out"
out=$("$DA" project new nwc --dir "$T/newparent/nwc" --provider-local fakeconf --provider-cloud claude-platform 2>&1)
! grep -q 'warning:' <<<"$out" && ok "nothing for a runtime whose definition says reads are confined" || no "new confined: $out"
git init -q -b main "$T/attrepo" && git -C "$T/attrepo" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
out=$("$DA" project attach "$T/attrepo" --name att --url https://github.com/example/att --provider-local fakecx --provider-cloud claude-platform 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "$W" <<<"$out" && grep -q '^plan token' <<<"$out"; } && ok "the plan of project attach prints it too" || no "attach: rc=$rc $(grep -n 'warning\|token' <<<"$out")"
out=$("$DA" project attach "$T/attrepo" --name att --url https://github.com/example/att --provider-local claude-code --provider-cloud claude-platform 2>&1)
! grep -q 'warning:' <<<"$out" && ok "and prints nothing for an in-session runtime" || no "attach in-session: $out"
mkproj st1 "$CC"
out=$("$DA" project set st1 models.provider.local fakecx 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qxF "$W" <<<"$out" && [ "$(jq -r .models.provider.local "$T/c/projects/st1.json")" = fakecx ]; } && ok "reads-warning-at-set: project set models.provider.local stores it and prints the warning" || no "set local: rc=$rc $out"
out=$("$DA" project set st1 models.provider.local claude-code 2>&1)
! grep -q 'warning:' <<<"$out" && ok "set to an in-session runtime prints none" || no "set in-session: $out"
out=$("$DA" project set st1 models.provider '{"local":"fakecx","cloud":"claude-platform"}' 2>&1)
grep -qxF "$W" <<<"$out" && ok "set of the whole answer prints it for the local runtime" || no "set whole: $out"
out=$("$DA" project set st1 models.provider.cloud claude-platform 2>&1)
! grep -q 'warning:' <<<"$out" && ok "set of the cloud runtime prints none" || no "set cloud: $out"
out=$("$DA" project validate st1 2>&1)
! grep -q 'warning:' <<<"$out" && ok "project validate of a project already on such a runtime stays silent" || no "validate: $out"
out=$("$DA" project show st1 2>&1); ! grep -q 'warning:' <<<"$out" && ok "so do the other verbs" || no "show: $out"

PA() { (cd "$T" && "$DA" provider accept "$@"); }      # likewise
# The exception is local, separate from the read-only barrier and read acknowledgement, and scoped to one runtime.
mkproj box "$CC" '["fakecx"]'
boxfile=$T/c/projects/box.json
cp "$boxfile" "$T/box-before.json"
boxargs=(fakecx --surface local --no-sandbox --project box --asked "temporary host restriction")
out=$(PA "${boxargs[@]}" 2>&1); rc=$?
boxtok=$(tokof_ "$out")
{ [ "$rc" = 0 ] && [ -n "$boxtok" ] && grep -q 'members are not sandboxed.*write class only' <<<"$out" \
  && grep -q 'models.accept_no_sandbox.local.fakecx' <<<"$out" && cmp -s "$boxfile" "$T/box-before.json"; } \
  && ok "no-sandbox plans a write-only exception for an enabled extra runtime" || no "sandbox plan: $out"
grep -q "^without the sandbox a member's own program runs as your user and can write the approved copies" <<<"$out" && ok "and its plan says what the exception leaves to the member" || no "sandbox plan, the risk: $out"
for flag in --reads --no-barrier; do
  PA "${boxargs[@]}" "$flag" >"$T/o" 2>&1; rc=$?
  [ "$rc" = 2 ] && ok "no-sandbox excludes $flag" || no "sandbox with $flag: rc=$rc"
done
PA fakecx --surface cloud --no-sandbox --project box --asked "test" >"$T/o" 2>&1; rc=$?
[ "$rc" = 2 ] && ok "no-sandbox is local only" || no "sandbox cloud: rc=$rc"
PA fakeyes --surface local --no-sandbox --project box --asked "test" >"$T/o" 2>&1; rc=$?
[ "$rc" = 2 ] && ok "no-sandbox requires an enabled runtime" || no "sandbox disabled runtime: rc=$rc"
out=$(PA claude-code --surface local --no-sandbox --project box --asked "test" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -n "$(tokof_ "$out")" ]; } && ok "in-session members also have a plan" || no "sandbox in-session: $out"
PA "${boxargs[@]}" --approved "members are not sandboxed" >"$T/o" 2>&1; rc=$?
[ "$rc" = 2 ] && ok "no-sandbox requires the token" || no "sandbox no token: rc=$rc"
PA "${boxargs[@]}" --plan wrong --approved "members are not sandboxed" >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 1 ] && grep -q 'plan-stale' "$T/o"; } && ok "wrong sandbox token refused" || no "sandbox stale: $(cat "$T/o")"
for words in "go ahead" "non-members are not sandboxed" "members are not sandboxed-ever"; do
  PA "${boxargs[@]}" --plan "$boxtok" --approved "$words" >"$T/o" 2>&1; rc=$?
  { [ "$rc" = 1 ] && grep -q 'members are not sandboxed' "$T/o" && [ "$(nlines accept-no-sandbox)" = 0 ] && cmp -s "$boxfile" "$T/box-before.json"; } \
    && ok "no-sandbox requires the whole phrase" || no "sandbox missing phrase: $(cat "$T/o")"
done
PA "${boxargs[@]}" --plan "$boxtok" --approved "I understand Members are  NOT sandboxed" >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 0 ] && [ "$(nlines accept-no-sandbox)" = 1 ] && jq -e '
  .models | (has("reads_ack") or has("accept_no_barrier") | not) and
  (.accept_no_sandbox.local | keys == ["fakecx"]) and
  (.accept_no_sandbox.local.fakecx | keys == ["at","by","reason"] and .reason == "temporary host restriction" and (.by | length > 0) and (.at | endswith("Z")))
' "$boxfile" >/dev/null; } && ok "approval stores exactly by, at and reason and audits once" || no "sandbox apply: $(cat "$T/o")"
out=$(PA "${boxargs[@]}" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^nothing to do:' <<<"$out" && [ "$(nlines accept-no-sandbox)" = 1 ]; } \
  && ok "the sandbox acceptance is idempotent" || no "sandbox again: $out"

# --- the owner's acknowledgement of read exposure: models.reads_ack.local.RUNTIME, once per project and runtime
# one statement in both flows (the enable plan of an extra runtime, the plan of the own-runtime acknowledgement and the line project set prints), the phrase in the owner's
# words, a record {by, at} stored only by the gated flows, and a prepare that says READS=not acknowledged for a runtime with none (the run goes on)
ack_of() { jq -c '.models.reads_ack // "none"' "$T/c/projects/$1.json"; }
mkproj rd1 '{"local":"fakecx","cloud":"claude-platform"}'
mkproj rd2 "$CC"
out=$(PA fakecx --surface local --reads --project rd1 --asked "the owner accepts the reads" 2>&1); rc=$?
atok=$(tokof_ "$out")
own_line=$(grep -m1 '^reads: ' <<<"$out")
en_line=$(EN rd2 --runtime fakecx 2>&1 | grep -m1 '^reads: ')
{ [ "$rc" = 0 ] && [ -n "$atok" ] && [ "$(ack_of rd1)" = '"none"' ] && [ -n "$own_line" ] && [ "$own_line" = "$en_line" ] \
  && [ "$own_line" = "reads: $("$DA" provider reads-warning fakecx)" ]; } \
  && ok "reads-same-statement: the plan of the own-runtime acknowledgement prints the line of the extra-runtime plan (reads_warning), and stores nothing" || no "own plan: rc=$rc [$own_line] [$en_line] $out"
{ grep -q '^record in the answers of project rd1: models.reads_ack.local.fakecx = {by: ' <<<"$out" && grep -q '^the owner.s approval words must contain: "reads are not confined"$' <<<"$out"; } \
  && ok "and says what would be recorded and the phrase the words must carry" || no "own plan body: $out"
mkproj rd3 "$CC"
out=$("$DA" project set rd3 models.provider.local fakecx 2>&1)
{ grep -qxF "warning: ${own_line#reads: }" <<<"$out" && grep -qxF 'acknowledge it for the project with: qargi provider accept fakecx --surface local --reads --project rd3 --asked "<your words>"' <<<"$out"; } \
  && ok "reads-same-statement: selecting the runtime as models.provider.local prints the same statement, and the command that acknowledges it" || no "set statement: $out"
PA fakecx --surface local --reads --project rd1 --asked "the owner accepts the reads" --plan "$atok" --approved "go ahead" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 1 ] && grep -q '"code":"runtime-reads-unacknowledged"' "$T/e" && [ "$(ack_of rd1)" = '"none"' ] && [ "$(nlines accept-reads)" = 0 ]; } \
  && ok "reads-ack-phrase: words without the phrase are runtime-reads-unacknowledged (exit 1), store nothing and write no audit line" || no "own no phrase: rc=$rc $(cat "$T/e")"
PA fakecx --surface local --reads --project rd1 --asked "the owner accepts the reads" --plan "$atok" --approved "all threads are not confined, they said" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 1 ] && grep -q '"code":"runtime-reads-unacknowledged"' "$T/e" && [ "$(ack_of rd1)" = '"none"' ]; } \
  && ok "reads-ack-phrase: it is carried as words ('threads are not confined' is not it)" || no "own threads: rc=$rc $(cat "$T/e")"
PA fakecx --surface local --reads --project rd1 --asked "the owner accepts the reads" --plan wrong --approved "reads are not confined" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 1 ] && grep -q '"code":"plan-stale"' "$T/e" && [ "$(ack_of rd1)" = '"none"' ]; } && ok "a wrong token is plan-stale and stores nothing" || no "own wrong token: rc=$rc $(cat "$T/e")"
PA fakecx --surface local --reads --project rd1 --asked "the owner accepts the reads" --approved "reads are not confined" >"$T/o" 2>"$T/e"; rc=$?
[ "$rc" = 2 ] && ok "--approved without --plan is a usage error (exit 2)" || no "own approved without plan: rc=$rc"
PA fakecx --surface local --reads --project rd1 >"$T/o" 2>"$T/e"; rc=$?
[ "$rc" = 2 ] && ok "--asked is required (exit 2)" || no "own without asked: rc=$rc"
PA fakecx --surface cloud --reads --project rd1 --asked "x" >"$T/o" 2>"$T/e"; rc=$?
[ "$rc" = 2 ] && ok "--reads is for the local surface (exit 2)" || no "own cloud: rc=$rc"
PA fakecx --surface local --reads --no-barrier --project rd1 --asked "x" >"$T/o" 2>"$T/e"; rc=$?
[ "$rc" = 2 ] && ok "--reads and --no-barrier are given one at a time (exit 2)" || no "own both: rc=$rc"
out=$(PA fakeyes --surface local --reads --project rd1 --asked "x" 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q 'fakeyes is not a runtime of project rd1' <<<"$out" && ! grep -q '^plan token' <<<"$out"; } && ok "a runtime that is neither the project's own nor an extra is refused, with no token" || no "own not enabled: rc=$rc $out"
mkproj rd4 '{"local":"fakeconf","cloud":"claude-platform"}' '["fakecx"]'
out=$(PA fakeconf --surface local --reads --project rd4 --asked "x" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^nothing to acknowledge: fakeconf confines reads' <<<"$out" && ! grep -q '^plan token' <<<"$out"; } && ok "a runtime that confines reads has nothing to acknowledge" || no "own confined: rc=$rc $out"
PA fakecx --surface local --reads --project rd1 --asked "the owner accepts the reads" --plan "$atok" --approved "I know that Reads  are NOT
confined" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 0 ] && jq -e '.models.reads_ack.local.fakecx | keys == ["at","by"] and (.at | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z$"))' "$T/c/projects/rd1.json" >/dev/null && [ "$(nlines accept-reads)" = 1 ]; } \
  && ok "reads-ack-own: the same token is still good; words that carry the phrase store models.reads_ack.local.fakecx {by, at} and leave one audit line" || no "own apply: rc=$rc $(cat "$T/e" "$T/o")"
tail -1 "$T/s/audit.log" | jq -e '.verb == "provider:accept-reads" and (.approved | test("NOT")) and .detail == "fakecx local rd1"' >/dev/null && ok "the audit line keeps the owner's words" || no "own audit: $(tail -1 "$T/s/audit.log")"
"$DA" project validate rd1 >/dev/null 2>&1 && ok "the answers stay valid" || no "validate rd1: $("$DA" project validate rd1 2>&1)"
out=$(PA fakecx --surface local --reads --project rd1 --asked "again" 2>&1)
{ grep -q '^nothing to do: project rd1 acknowledged the read exposure of fakecx already' <<<"$out" && [ "$(nlines accept-reads)" = 1 ]; } && ok "acknowledging again says so and records nothing more" || no "own again: $out"
# an extra runtime enabled before the acknowledgement existed is acknowledged the same way, and the enable's own "nothing to do" says how
mkproj rd5 "$CC" '["fakecx"]'
out=$(EN rd5 --runtime fakecx 2>&1)
{ grep -q 'nothing to do: fakecx is enabled for rd5 already; its read exposure is not acknowledged yet: qargi provider accept fakecx --surface local --reads --project rd5' <<<"$out"; } \
  && ok "an extra enabled with no acknowledgement is told how to give it" || no "enable again, unacknowledged: $out"
out=$(PA fakecx --surface local --reads --project rd5 --asked "late" 2>&1); ptok=$(tokof_ "$out")
PA fakecx --surface local --reads --project rd5 --asked "late" --plan "$ptok" --approved "reads are not confined" >/dev/null 2>&1
[ "$("$DA" provider reads-ack rd5 fakecx)" = acknowledged ] && ok "and it takes for an extra runtime too" || no "extra late ack: $(ack_of rd5)"
# the key is gated: project set and unset refuse it, as a key of a whole models object too, and a whole answers file may not add or change it
cp "$T/c/projects/rd1.json" "$T/before.json"
for kv in 'models.reads_ack.local.fakecx|{"by":"a","at":"2026-12-12T12:00:00Z"}' 'models.reads_ack|{"local":{}}' 'models|{"reads_ack":{"local":{}}}'; do
  IFS='|' read -r k v <<<"$kv"
  "$DA" project set rd1 "$k" "$v" >"$T/o" 2>&1; rc=$?
  { [ "$rc" = 2 ] && grep -q 'qargi provider accept NAME --surface' "$T/o" && grep -q -- '--reads' "$T/o" && cmp -s "$T/before.json" "$T/c/projects/rd1.json"; } \
    && ok "reads-ack-gated: project set refuses $k and names the verb" || no "project set $k: rc=$rc $(cat "$T/o")"
done
"$DA" project unset rd1 models.reads_ack.local.fakecx >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 2 ] && cmp -s "$T/before.json" "$T/c/projects/rd1.json"; } && ok "project unset refuses it too" || no "project unset: rc=$rc $(cat "$T/o")"
jq '.models.reads_ack.local.fakecx.at = "2026-12-13T12:00:00Z"' "$T/before.json" > "$T/new.json"
"$DA" project init rd1 --answers "$T/new.json" --force >"$T/o" 2>&1; rc=$?
{ [ "$rc" != 0 ] && cmp -s "$T/before.json" "$T/c/projects/rd1.json"; } && ok "project init --answers does not change it either" || no "project init reads_ack: rc=$rc $(cat "$T/o")"
jq 'del(.models.reads_ack)' "$T/before.json" > "$T/new.json"
"$DA" project init rd1 --answers "$T/new.json" --force >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 0 ] && [ "$(ack_of rd1)" = '"none"' ]; } && ok "but a file may drop it (that only narrows trust)" || no "project init drop: rc=$rc $(cat "$T/o")"
cp "$T/before.json" "$T/c/projects/rd1.json"
python3 -I "$TOOL/lib/gated_answers.py" store rd1 models.reads_ack.local '{}' --conf "$T/c" >/dev/null 2>&1 && no "gated_answers stored a path it was not given" || ok "gated_answers stores models.reads_ack.local.RUNTIME and no other path of it"
# the helper later code asks: reads-ack PROJECT RUNTIME
out=$("$DA" provider reads-ack rd2 fakecx; echo "rc=$?")
[ "$out" = "missing
rc=1" ] && ok "reads-ack: missing (exit 1) for a runtime that does not confine reads and has no record" || no "reads-ack missing: $out"
out=$("$DA" provider reads-ack rd2 claude-code; echo "rc=$?"); [ "$out" = "not-needed
rc=0" ] && ok "reads-ack: not-needed (exit 0) for a runtime of the session" || no "reads-ack claude-code: $out"
out=$("$DA" provider reads-ack rd2 nosuchcx; echo "rc=$?"); [ "$out" = "unknown
rc=1" ] && ok "reads-ack: unknown (exit 1) for a runtime that cannot be resolved" || no "reads-ack nosuch: $out"
# local prepare: a project on such a runtime with no record prepares, and says so
# (the fakes hide a directory of the test's own, as above, since this test's directory may lie under /dev)
fake_command_runtime "$SRC" "$TOOL" rdcx "$NOHIDE"
fake_command_runtime "$SRC" "$TOOL" rdconf ".dispatch.reads = {\"confined\": true, \"exposes\": [], \"note\": \"nothing\"} | $NOHIDE"
for r in rdcx rdconf; do mkdir -p "$HOME/.$r-members"; echo '{}' > "$HOME/.$r-members/auth.json"; done
git init -q -b main "$T/repo-rdp" && git -C "$T/repo-rdp" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
mkproj rdp '{"local":"rdcx","cloud":"claude-platform"}'
# The member box (lib/member_box.py) confines a member's reads where it holds: prepare prints READS= only when the run would start without it
# (SANDBOX= other than strong; lib/local.sh). Which one this host gives is not the test's to choose, so each case names it: a recording launcher
# that contains (QARGI_BWRAP, the test seam of the box), or one that is not there with the owner's acceptance of writes without the box.
mkdir -p "$T/box"; fake_process_bwrap "$T/box/bwrap"
accept_unboxed() { # PROJECT RUNTIME: the owner's acceptance of write runs of RUNTIME that the box cannot hold
  jq --arg r "$2" '.models.accept_no_sandbox.local[$r] = {by: "fixture", at: "2026-12-15T00:00:00Z", reason: "offline test"}' "$T/c/projects/$1.json" > "$T/c/projects/$1.json.new" \
    && mv "$T/c/projects/$1.json.new" "$T/c/projects/$1.json"
}
accept_unboxed rdp rdcx
out=$(QARGI_BWRAP=$T/box/absent "$DA" local prepare --done true --repo "$T/repo-rdp" --base main --slug rdp1 --scratch "$T" --role build 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^SANDBOX=weak' <<<"$out" && grep -qx 'READS=not acknowledged for rdcx' <<<"$out" && grep -q '^RUN=' <<<"$out" && [ "$(sed -n '/^$/q;p' <<<"$out" | grep -c '^READS=')" = 0 ]; } \
  && ok "reads-ack-prepare: a project on an unconfined own runtime with no record, prepared without the box, prints READS=not acknowledged for rdcx, after the variables" || no "prepare unacknowledged: rc=$rc $out"
out=$(QARGI_BWRAP=$T/box/bwrap "$DA" local prepare --done true --repo "$T/repo-rdp" --base main --slug rdp1b --scratch "$T" --role build 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -qx 'SANDBOX=strong' <<<"$out" && grep -q '^RUN=' <<<"$out" && ! grep -q '^READS=' <<<"$out"; } \
  && ok "the same run prepared with the box (SANDBOX=strong) prints no READS line: the box confines the member's reads" || no "prepare boxed: rc=$rc $out"
out=$(PA rdcx --surface local --reads --project rdp --asked "the owner accepts" 2>&1); ptok=$(tokof_ "$out")
PA rdcx --surface local --reads --project rdp --asked "the owner accepts" --plan "$ptok" --approved "reads are not confined" >/dev/null 2>&1
out=$(QARGI_BWRAP=$T/box/absent "$DA" local prepare --done true --repo "$T/repo-rdp" --base main --slug rdp2 --scratch "$T" --role build 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^SANDBOX=weak' <<<"$out" && grep -q '^RUN=' <<<"$out" && ! grep -q '^READS=' <<<"$out"; } && ok "with the acknowledgement the prepare prints nothing new" || no "prepare acknowledged: rc=$rc $out"
git init -q -b main "$T/repo-rdq" && git -C "$T/repo-rdq" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
mkproj rdq '{"local":"rdconf","cloud":"claude-platform"}'
accept_unboxed rdq rdconf
out=$(QARGI_BWRAP=$T/box/absent "$DA" local prepare --done true --repo "$T/repo-rdq" --base main --slug rdq1 --scratch "$T" --role build 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q '^SANDBOX=weak' <<<"$out" && grep -q '^RUN=' <<<"$out" && ! grep -q '^READS=' <<<"$out"; } && ok "a runtime that confines reads prepares with no READS line" || no "prepare confined: rc=$rc $out"

exit $fail

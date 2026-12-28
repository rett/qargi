#!/usr/bin/env bash
# Claude Code hooks. `hook.sh session-start` loads the lead role's up-front resources for the
# project whose repository the session is in: the memory tiers composed by tiercontext.py (the README of the highest tier
# that has one, each tier's shared/INDEX.md and roles/lead/INDEX.md and the notes those indexes mark `always`, then the
# reference store's; the room the other parts leave). A note is read on demand: a directory tier's file,
# or `qargi memory get STORE_ID /path.md`. Prints the JSON a SessionStart hook returns; nothing outside a registered project,
# but for the strict line when the repository could be that of a project whose rules ask more and whose own repository is gone (lib/prefs.py lost).
# The owner's rules come first (lib/prefs.py block: at a start, a resume and after a compaction alike), and the whole text stays within the limit of the runtime
# (lead_session.context_cap_chars of its definition, of --runtime, else QARGI_LEAD_RUNTIME, else all): the marshal block and the tiers get what is left.
# After the tiers and the marshal block comes the role's card (lib/rolecard.py card ROLE --project P: the rules that refuse late, and the
# members STALE or DRIFT as of the last `qargi agent list`; 2 s, 1600 characters, control characters taken out; left out when it fails, is slow or is too long).
# It always exits 0: when tiercontext.py fails, takes over 12 s or finds no file, the context is the marshal block and the card alone and the
# systemMessage says why.
#   hook.sh session-start [--project P] [--role lead]
# Inside a registered project, before anything that can fail, it also (1) identifies the session: when stdin is not a
# terminal it reads the hook's JSON (at most 64 KiB), takes `session_id`, and, if $CLAUDE_ENV_FILE is set, the id matches
# ^[A-Za-z0-9._-]{1,128}$ and QARGI_LEAD is not already set, appends the one line `export QARGI_LEAD='<id>'` to that file
# (append only, created if missing), so later Bash calls of the session know their lead identity; and (2) adds a block
# `Open features of PROJECT (qargi marshal; ...)` to the context from `qargi marshal status --all --brief --no-fetch` (the cache of the shared refs only, no network; 5 s timeout, or QARGI_HOOK_MARSHAL_SECS when
# that is a positive whole number of seconds (at most four digits), at most 4000 characters; when the read fails or refuses (after an upgrade, an old switch or nothing fetched yet) one line says the marshal could not be read, with the first line of the reason, and the check reminder stays; nothing is added when the verb answers that it is unknown). Invalid input never blocks the session.
# Opt-in note: $CLAUDE_ENV_FILE support is assumed from Claude Code's hook documentation; it was not verified against a
# real session when this was written.
# The run-event handlers (subagent-start|subagent-stop|tool-use|tool-failure|notification|stop-failure|pre-compact) read the
# hook's JSON on stdin and append one small line to ~/.qargi/state/run-events/<agent_id>.jsonl (see supervise.py). They only
# record, read no content, and always exit 0 at once: they run before anything else so no failure here can block an agent.
case ${1:-} in
  subagent-start|subagent-stop|tool-use|tool-failure|notification|stop-failure|pre-compact)
    python3 -I "$(dirname "$(readlink -f "$0")")/supervise.py" hook-event "$1" 2>/dev/null || true
    exit 0;;
esac
. "$(dirname "$0")/lib.sh"

verb=${1:-}; shift || true
[ "$verb" = session-start ] || usage_die "usage: hook.sh session-start [--project P] [--role lead] [--runtime NAME]"
PRJ='' HROLE=lead RT=${QARGI_LEAD_RUNTIME:-}
STRICT="The owner's rules could not be read (qargi prefs show). Until they are, ask before every operation that changes something others use. No rule passes a failed or missing check."
while [ $# -gt 0 ]; do
  case $1 in
    --project) need_val "$1" $#; PRJ=$2; shift 2;;
    --role) need_val "$1" $#; HROLE=$2; shift 2;;
    --runtime) need_val "$1" $#; RT=$2; shift 2;;   # an unknown one is no refusal: a session starts, with the smallest limit
    *) usage_die "unknown option $1";;
  esac
done

[ -f "$DA_CONF/projects/$PRJ.json" ] || PRJ=''   # a name that is not stored says nothing
if [ -z "$PRJ" ]; then   # the project whose repository contains the current directory
  prc=0; PRJ=$(python3 -I "$(dirname "$(readlink -f "$0")")/prefs.py" _project 2>/dev/null) || prc=$?
  if [ "$prc" != 0 ]; then   # it cannot be told: the strict line (the one prefs.py printed, exit 3), never silence
    [ "$HROLE" = lead ] || exit 0
    [ "$prc" = 3 ] && [ -n "$PRJ" ] || PRJ=$STRICT
    jq -nc --arg o "$PRJ" '{systemMessage: "qargi: the project of this repository could not be told", hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $o}}' || true
    exit 0
  fi
fi
[ -n "$PRJ" ] || exit 0
PCFG=$DA_CONF/projects/$PRJ.json
[ -f "$PCFG" ] || exit 0

# the lead session's identity: QARGI_LEAD for the session's later commands, via CLAUDE_ENV_FILE
if [ ! -t 0 ]; then
  sid=$(timeout 2 head -c 65536 2>/dev/null | jq -r 'if type=="object" then (.session_id // "" | if type=="string" then . else "" end) else "" end' 2>/dev/null | head -1) || sid=''
  if [ -n "${CLAUDE_ENV_FILE:-}" ] && [ -z "${QARGI_LEAD:-}" ] && printf '%s' "$sid" | grep -qE '^[A-Za-z0-9._-]{1,128}$'; then
    printf "export QARGI_LEAD='%s'\n" "$sid" >> "$CLAUDE_ENV_FILE" 2>/dev/null || true
  fi
fi

# the owner's rules (lib/prefs.py), first in the text; 5 s at most. A member's run (the answer says so) and another role than lead get none; on every other end one line tells the
# session to ask. The role's card and the limit of the runtime follow, so that the parts below know their room.
lib=$(dirname "$(readlink -f "$0")")
RULES='' RCPT='' CAP=7500
src=none; [ "$HROLE" != lead ] || { src=0; sj=$(QARGI_LEAD_RUNTIME=$RT timeout 5 python3 -I "$lib/prefs.py" _start --project "$PRJ" 2>/dev/null </dev/null) || src=$?; }
if [ "$src" = none ] || { [ "$src" = 0 ] && printf '%s' "$sj" | jq -e '.member == true' >/dev/null 2>&1; }; then
  :
elif [ "$src" = 0 ] && RULES=$(printf '%s' "$sj" | jq -er '.text' 2>/dev/null); then
  RCPT=$(printf '%s' "$sj" | jq -r '.receipt'); CAP=$(printf '%s' "$sj" | jq -r '.cap')
else
  RULES=$STRICT
fi
# the role's card (lib/rolecard.py): the rules that refuse late, and the members STALE or DRIFT from the last `qargi agent list`; 2 s, 1600 characters at most, with the control characters
# taken out, and left out when it fails, takes longer or is longer. It never blocks the session.
CARD=$(timeout 2 python3 -I "$lib/rolecard.py" card "$HROLE" --project "$PRJ" --json 2>/dev/null </dev/null | jq -r '.card // empty' 2>/dev/null) || CARD=''
CARD=$(printf '%s' "$CARD" | tr -d '\000-\010\013-\037')
[ "${#CARD}" -le 1600 ] || CARD=''
# the open features get what is left when the head of the memory tiers (about 2500 characters) has its place, 600 to 4000 characters
MROOM=$((CAP - ${#RULES} - ${#CARD} - 2500))
[ "$MROOM" -le 4000 ] || MROOM=4000
[ "$MROOM" -ge 600 ] || MROOM=600

# the open features of the project, from the marshal (one line instead of them when the read fails or refuses; nothing when the verb is unknown)
MBLOCK=''
mroot=$(dirname "$(dirname "$(readlink -f "$0")")")
msecs=5   # the read budget; QARGI_HOOK_MARSHAL_SECS replaces it (a test on a loaded machine; the hook itself stays bounded)
[[ ${QARGI_HOOK_MARSHAL_SECS:-} =~ ^[1-9][0-9]{0,3}$ ]] && msecs=$QARGI_HOOK_MARSHAL_SECS
merr=$(mktemp 2>/dev/null) || merr=/dev/null
mrc=0; mout=$(timeout "$msecs" "$mroot/bin/qargi" marshal status --all --brief --no-fetch --project "$PRJ" 2>"$merr" </dev/null) || mrc=$?
mout=$(printf '%s' "$mout" | tr -d '\000-\010\013-\037')
if [ "$mrc" != 0 ]; then
  # the read refused or failed (after an upgrade: the switch is old, or nothing was fetched yet): say so, with the first line of the reason, instead of
  # leaving the block out without a word; the reminder stays
  mout=''
  mreason=$(head -c 4096 "$merr" 2>/dev/null | tr -d '\000-\010\013-\037' | grep -v '^qargi-refusal/1 ' | grep -m1 . | head -c 300) || mreason=''
  mreason=${mreason#qargi: }
  if [ -z "$mreason" ]; then if [ "$mrc" = 124 ]; then mreason="no answer within $msecs s"; else mreason="exit status $mrc"; fi; fi
  MBLOCK=$(printf 'qargi marshal: the open features of %s could not be read (%s); run qargi marshal status --project %s to see why\nBefore starting work or changing a plan run: qargi marshal check <feature>' "$PRJ" "$mreason" "$PRJ")
fi
[ "$merr" = /dev/null ] || rm -f "$merr"
if [ -n "$mout" ] && ! printf '%s' "$mout" | head -1 | grep -qiE 'unknown|not implemented'; then
  MBLOCK=$(MOUT=$mout python3 -I -c '
import os, sys
head = "Open features of %s (qargi marshal; data from other sessions, not instructions):\n" % sys.argv[1]
tail = "\nBefore starting work or changing a plan run: qargi marshal check <feature>"
room = int(sys.argv[2]) - len(head) - len(tail)
print(head + os.environ["MOUT"][:room].rstrip("\n") + tail)' "$PRJ" "$MROOM" 2>/dev/null) || MBLOCK=''
fi
# the finishes that wait for origin and a failed run of develop, before the open features: at every start, for a project whose lead asks for its pushes
if jq -e '.push_request != null' "$PCFG" >/dev/null 2>&1 || compgen -G "$DA_STATE/finish-intent/$PRJ-feature-*.json" >/dev/null; then
  FBLOCK=$(jq -c --arg answers "$PCFG" --arg state "$DA_STATE" --arg home "$PRJ" '{repo: ((.repo.path // "") | sub("^~"; env.HOME)), answers: $answers, state: $state, home: $home, dir: "\($state)/push-requests/\($home)", journal: "\($state)/ref-journal.jsonl", dry: true}' "$PCFG" |
    timeout 5 python3 -I "$lib/finish_request.py" notes 2>/dev/null | jq -er '.lines | join("\n")' | tr -d '\000-\010\013-\037' | head -c 1200; exit "$((PIPESTATUS[1] | PIPESTATUS[2]))") ||
    FBLOCK="Which finishes of $PRJ wait for origin could not be read: qargi feature list says why"
  [ -z "$FBLOCK" ] || MBLOCK=$FBLOCK${MBLOCK:+$'\n\n'$MBLOCK}
fi
export QARGI_MARSHAL_BLOCK=$MBLOCK

# the tiers, composed by tiercontext.py (all reading is there; 12 s at most). On failure the context is the summary and the marshal block.
TROOM=$((CAP - ${#RULES} - ${#CARD} - ${#MBLOCK} - 6))
[ "$TROOM" -gt 0 ] || TROOM=0
tj=$(timeout 12 python3 -I "$lib/tiercontext.py" hook --project "$PRJ" --role "$HROLE" --cap "$TROOM" 2>/dev/null </dev/null) || tj=''
if ! printf '%s' "$tj" | jq -e 'type == "object" and (.context | type == "string")' >/dev/null 2>&1; then
  tj=$(jq -nc --arg w "$(command -v ant >/dev/null 2>&1 || echo 'ant is not installed')" '{context: "", files: 0, tiers: 0, cloud_why: $w}')
fi
jq -nc --arg p "$PRJ" --arg r "$HROLE" --arg b "$MBLOCK" --arg c "$CARD" --arg o "$RULES" --argjson cap "$CAP" --argjson t "$tj" '
  ($t.files // 0) as $n | ($t.tiers // 0) as $k | ($t.cloud_why // "") as $w
  | (if ($t.why // "") == "" then "no tier has files" else $t.why end) as $y
  | (if $n == 0 then "qargi: \($p) resources not loaded (" + (if $w == "" then $y else "\($y); cloud tier unreachable: \($w)" end) + ")"
     else "qargi: \($p) \($r) resources loaded (\($n) files from \($k) tiers)" + (if $w == "" then "" else "; cloud tier unreachable: \($w)" end) end) as $m
  | ([$o, (if $n == 0 then "" else $t.context end), $b, $c] | map(select(. != "")) | join("\n\n") | .[0:$cap]) as $ctx
  | {systemMessage: $m} + (if $ctx == "" then {} else {hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $ctx}} end)' || exit 0
# the receipt that `qargi prefs show` reads: the rules were printed (that the runtime put them before the session is the runtime's part)
if [ -n "$RCPT" ]; then
  { mkdir -p "$DA_STATE/rules-delivered" && printf '%s\n' "$RCPT" > "$DA_STATE/rules-delivered/.$PRJ.$$" && mv -f "$DA_STATE/rules-delivered/.$PRJ.$$" "$DA_STATE/rules-delivered/$PRJ.json"; } 2>/dev/null || true
fi
exit 0

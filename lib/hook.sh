#!/usr/bin/env bash
# Claude Code hooks: hook.sh session-start [--project P] [--role lead] [--runtime NAME] prints the SessionStart JSON; hook.sh subagent-start|... records one run event (supervise.py).
# It exits 0 (2 only for a wrong call): a failure here must never block a session or an agent, so each part has a time limit and a part that fails is left out or named in one line.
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
    --runtime) need_val "$1" $#; RT=$2; shift 2;;   # an unknown one is no refusal: the session starts, with the smallest limit
    *) usage_die "unknown option $1";;
  esac
done

[ -f "$DA_CONF/projects/$PRJ.json" ] || PRJ=''
if [ -z "$PRJ" ]; then
  prc=0; PRJ=$(python3 -I "$(dirname "$(readlink -f "$0")")/prefs.py" _project 2>/dev/null) || prc=$?
  if [ "$prc" != 0 ]; then   # it cannot be told: the strict line, never silence
    [ "$HROLE" = lead ] || exit 0
    [ "$prc" = 3 ] && [ -n "$PRJ" ] || PRJ=$STRICT
    jq -nc --arg o "$PRJ" '{systemMessage: "qargi: the project of this repository could not be told", hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $o}}' || true
    exit 0
  fi
fi
[ -n "$PRJ" ] || exit 0
PCFG=$DA_CONF/projects/$PRJ.json
[ -f "$PCFG" ] || exit 0

# QARGI_LEAD for the session's later commands, via CLAUDE_ENV_FILE
if [ ! -t 0 ]; then
  sid=$(timeout 2 head -c 65536 2>/dev/null | jq -r 'if type=="object" then (.session_id // "" | if type=="string" then . else "" end) else "" end' 2>/dev/null | head -1) || sid=''
  if [ -n "${CLAUDE_ENV_FILE:-}" ] && [ -z "${QARGI_LEAD:-}" ] && printf '%s' "$sid" | grep -qE '^[A-Za-z0-9._-]{1,128}$'; then
    printf "export QARGI_LEAD='%s'\n" "$sid" >> "$CLAUDE_ENV_FILE" 2>/dev/null || true
  fi
fi

# the rules come first in the text; the card and the runtime's limit follow, so that the parts below know their room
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

CARD=$(timeout 2 python3 -I "$lib/rolecard.py" card "$HROLE" --project "$PRJ" --json 2>/dev/null </dev/null | jq -r '.card // empty' 2>/dev/null) || CARD=''
CARD=$(printf '%s' "$CARD" | tr -d '\000-\010\013-\037')
[ "${#CARD}" -le 1600 ] || CARD=''
# the head of the memory tiers needs about 2500 characters
MROOM=$((CAP - ${#RULES} - ${#CARD} - 2500))
[ "$MROOM" -le 4000 ] || MROOM=4000
[ "$MROOM" -ge 600 ] || MROOM=600

MBLOCK=''
mroot=$(dirname "$(dirname "$(readlink -f "$0")")")
msecs=5
[[ ${QARGI_HOOK_MARSHAL_SECS:-} =~ ^[1-9][0-9]{0,3}$ ]] && msecs=$QARGI_HOOK_MARSHAL_SECS
merr=$(mktemp 2>/dev/null) || merr=/dev/null
mrc=0; mout=$(timeout "$msecs" "$mroot/bin/qargi" marshal status --all --brief --no-fetch --project "$PRJ" 2>"$merr" </dev/null) || mrc=$?
mout=$(printf '%s' "$mout" | tr -d '\000-\010\013-\037')
if [ "$mrc" != 0 ]; then
  # say why the read failed instead of leaving the block out without a word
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

if jq -e '.push_request != null' "$PCFG" >/dev/null 2>&1 || compgen -G "$DA_STATE/finish-intent/$PRJ-feature-*.json" >/dev/null; then
  FBLOCK=$(jq -c --arg answers "$PCFG" --arg state "$DA_STATE" --arg home "$PRJ" '{repo: ((.repo.path // "") | sub("^~"; env.HOME)), answers: $answers, state: $state, home: $home, dir: "\($state)/push-requests/\($home)", journal: "\($state)/ref-journal.jsonl", dry: true}' "$PCFG" |
    timeout 5 python3 -I "$lib/finish_request.py" notes 2>/dev/null | jq -er '.lines | join("\n")' | tr -d '\000-\010\013-\037' | head -c 1200; exit "$((PIPESTATUS[1] | PIPESTATUS[2]))") ||
    FBLOCK="Which finishes of $PRJ wait for origin could not be read: qargi feature list says why"
  [ -z "$FBLOCK" ] || MBLOCK=$FBLOCK${MBLOCK:+$'\n\n'$MBLOCK}
fi
export QARGI_MARSHAL_BLOCK=$MBLOCK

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
# the receipt that `qargi prefs show` reads: the rules were printed, not that the runtime delivered them
if [ -n "$RCPT" ]; then
  { mkdir -p "$DA_STATE/rules-delivered" && printf '%s\n' "$RCPT" > "$DA_STATE/rules-delivered/.$PRJ.$$" && mv -f "$DA_STATE/rules-delivered/.$PRJ.$$" "$DA_STATE/rules-delivered/$PRJ.json"; } 2>/dev/null || true
fi
exit 0

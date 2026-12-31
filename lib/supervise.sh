#!/usr/bin/env bash
# The supervisor of stalled agent runs (supervisor/DESIGN.md): tick, status, delivered KEY, nudge SID, hooks; the logic is lib/supervise.py.
# Hooks only record and the tick only prepares: nothing here sends a message by itself. `nudge` alone needs the cloud tool and --asked.
. "$(dirname "$0")/lib.sh"

verb=${1:-}; shift || true
py() { python3 -I "$(dirname "$(readlink -f "$0")")/supervise.py" "$@"; }
case $verb in
  tick|status|delivered|hooks) py "$verb" "$@"; exit $?;;
  nudge)
    SID='' NOW='' ASKED=''
    while [ $# -gt 0 ]; do
      case $1 in
        --asked) need_val "$1" $#; ASKED=$2; shift 2;;
        --now) need_val "$1" $#; NOW=$2; shift 2;;
        -*) usage_die "unknown option $1";;
        *) [ -z "$SID" ] || usage_die "nudge takes one session id"; SID=$1; shift;;
      esac
    done
    [ -n "$SID" ] || usage_die "usage: supervise.sh nudge SID --asked \"<the user's request to nudge it>\""
    nowarg=(); [ -z "$NOW" ] || nowarg=(--now "$NOW")
    export ASKED
    need_asked
    chk=$(py nudge-check "$SID" "${nowarg[@]}") || exit $?
    if [ "$(jq -r .ok <<<"$chk")" != true ]; then
      AUDIT_ORIGIN=supervisor audit_log "supervise:nudge-refused" "$SID $(jq -r .reason <<<"$chk")"
      die "nudge refused: $(jq -r .reason <<<"$chk")"
    fi
    ant_ok
    ant beta:sessions:events send --session-id "$SID" \
      --event "$(jq -n --arg t "$(jq -r .text <<<"$chk")" '{type: "user.message", content: [{type: "text", text: $t}]}')" >/dev/null \
      || die "could not send the nudge"
    n=$(py nudge-record "$SID" "${nowarg[@]}")
    AUDIT_ORIGIN=supervisor audit_log "supervise:nudge-sent" "$SID nudge $n of $(jq -r .max <<<"$chk")"
    echo "nudge $n of $(jq -r .max <<<"$chk") sent to $SID (a nudge is not an approval; the next one is allowed after the cooldown)";;
  *) usage_die "usage: supervise.sh tick|status|nudge|delivered|hooks ...";;
esac

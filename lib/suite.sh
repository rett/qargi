#!/usr/bin/env bash
# qargi suite: the queue of the whole-suite runs of one user (lib/suite_queue.py, lib/suite_queue.sh; docs/reference/suite-queue.md).
#
#   suite.sh run [--expect MINUTES] -- COMMAND [ARGS...]
#                                         take a slot of the queue (waiting its turn, first in, first out, as feature verify and release verify do), run COMMAND with its
#                                         standard input, output and error as they are, let the slot go and exit with the status of COMMAND. For a suite that is run by
#                                         hand, or by a supervisor to verify a run. In a stored project (the one in effect) it leaves one line of kind hand in the history
#                                         of the project (lib/history_write.py hand: the command, the result, the exit status), evidence and no verdict: no record of a
#                                         branch is written, and no verb reads the line. Outside a project nothing is written. The slot is held while COMMAND runs and not a moment longer (the verify verbs keep it a moment more, to read the log of their suite).
#                                         --expect says how long COMMAND is expected to take (1 to 1440 minutes), for the times that status and a waiting run show; it
#                                         bounds nothing. Without it the length is unknown.
#   suite.sh serve                        what ssh runs on the host that is to run a whole suite for another one: one request on standard input, one JSON object on standard
#                                         output (lib/suite_serve.sh; docs/reference/suite-serve.md)
#   suite.sh status [--json]              the holder and the waiters (position, project, verb, name, age, expected end or start); with --json one document of the draft kind qargi-suite-queue
#
# Moving a run forward in the queue is not offered: the order is the order of arrival.
. "$(dirname "$0")/lib.sh"
. "$(dirname "$0")/suite_queue.sh"

# hand_begin NAME COMMAND... / hand_end RESULT [STATUS]: the line of kind hand that a plain run leaves in the history of its project (lib/history.py): what the queue
# showed, the command (each word quoted as the shell reads it), the result (pass for an exit status of 0, fail for any other, interrupted when the run is stopped before
# COMMAND ended: the exit trap), the exit status, the times and the wait. Written once; a line that cannot be written is a warning, and the status of the run is COMMAND's.
HISTW=$(dirname "$0")/history_write.py
HAND_PROJ=x HAND_NAME='' HAND_CMD='' HAND_START='' HAND_T0=0 HAND_LOAD=''
hand_begin() {
  [ -n "$HAND_PROJ" ] || return 0
  HAND_NAME=$1; shift
  HAND_CMD=$(printf '%q ' "$@"); HAND_CMD=${HAND_CMD% }
  { read -r HAND_LOAD _ < /proc/loadavg; } 2>/dev/null || HAND_LOAD=''
  HAND_START=$(now) HAND_T0=$SECONDS
}
hand_end() {
  [ -n "$HAND_START" ] || return 0
  local start=$HAND_START
  HAND_START=''
  python3 -I "$HISTW" hand --project "$PROJ" --name="$HAND_NAME" --command="$HAND_CMD" --result="$1" --status="${2:-}" --started="$start" \
    --seconds="$((SECONDS - HAND_T0))" --queue-wait-s="${SQ_WAIT:-0}" --load-start="$HAND_LOAD" </dev/null || true
}

verb=${1:-}; shift || true
case $verb in
  run)
    expect=''
    if [ "${1:-}" = --expect ]; then
      case ${2:-} in ''|0*|*[!0-9]*|?????*) expect=0;; *) expect=$2;; esac
      { [ "$expect" -ge 1 ] && [ "$expect" -le 1440 ]; } || usage_die "usage: qargi suite run [--expect MINUTES] -- COMMAND [ARGS...] (--expect takes a whole number from 1 to 1440)"
      shift 2
    fi
    [ "${1:-}" = -- ] || usage_die "usage: qargi suite run [--expect MINUTES] -- COMMAND [ARGS...] (the command follows --, so that its own options are its own)"
    shift
    [ $# -gt 0 ] || usage_die "usage: qargi suite run [--expect MINUTES] -- COMMAND [ARGS...] (no command after --)"
    # shellcheck disable=SC2034  # PROJ is read by squeue_acquire (lib/suite_queue.sh): the project the run is recorded under, none outside a project
    PROJ=$(python3 -I "$SQ_PY" project 2>/dev/null) || PROJ=''
    [ -n "$PROJ" ] && [ -f "$DA_CONF/projects/$PROJ.json" ] || HAND_PROJ=''   # the history is of a stored project: none outside one
    trap 'hand_end interrupted; squeue_release' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    name=$(basename -- "$1")   # what the queue shows: the command and, when it is a word and no option, its first argument (never the rest of the line)
    if [ $# -ge 2 ]; then case $2 in -*|*=*) ;; *) name="$name $(basename -- "$2")";; esac; fi
    squeue_acquire "suite run" "$name" "" "" ${expect:+--expect-minutes="$expect"}
    rc=0
    hand_begin "$name" "$@"
    squeue_closed squeue_sub command -- "$@" || rc=$?
    if [ "$rc" = 0 ]; then hand_end pass 0; else hand_end fail "$rc"; fi
    squeue_release
    exit "$rc";;
  status)
    json=''
    for a in "$@"; do
      case $a in
        --json) json=--json;;
        *) usage_die "usage: qargi suite status [--json]";;
      esac
    done
    exec python3 -I "$SQ_PY" status --state "$DA_STATE" ${json:+"$json"};;
  serve) exec "$(dirname "$0")/suite_serve.sh" serve "$@";;
  *) usage_die "usage: qargi suite run [--expect MINUTES] -- COMMAND [ARGS...] | qargi suite status [--json] | qargi suite serve";;
esac

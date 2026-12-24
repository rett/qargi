#!/usr/bin/env bash
# qargi suite: the queue of the whole-suite runs of one user (lib/suite_queue.py, lib/suite_queue.sh; docs/reference/suite-queue.md).
#
#   suite.sh run [--expect MINUTES] -- COMMAND [ARGS...]
#                                         take a slot of the queue (waiting its turn, first in, first out, as feature verify and release verify do), run COMMAND with its
#                                         standard input, output and error as they are, let the slot go and exit with the status of COMMAND. For a suite that is run by
#                                         hand, or by a supervisor to verify a run. It records nothing in the history of the whole-suite runs: that is for feature
#                                         verify and release verify, which say what was verified. The slot is held while COMMAND runs and not a moment longer (the verify verbs keep it a moment more, to read the log of their suite).
#                                         --expect says how long COMMAND is expected to take (1 to 1440 minutes), for the times that status and a waiting run show; it
#                                         bounds nothing. Without it the length is unknown.
#   suite.sh serve                        what ssh runs on the host that is to run a whole suite for another one: one request on standard input, one JSON object on standard
#                                         output (lib/suite_serve.sh; docs/reference/suite-serve.md)
#   suite.sh quiet [--load L --wait SECONDS [--free-mib N] | --off]
#                                         the quiet start of this host (STATE/suite-queue/quiet.json): with no option print it; with --load and --wait set it (a
#                                         feature verify, release verify or suite serve that has the slot waits up to SECONDS while the 1-minute load per CPU is
#                                         above L, then is refused as suite-host-busy; with --free-mib also at once below N MiB free on the scratch filesystem);
#                                         --off removes it. Unset by default. It decides when a run may start, never what a pass is
#   suite.sh status [--json]              the holder and the waiters (position, project, verb, name, age, expected end or start); with --json one document of the draft kind qargi-suite-queue
#
# Moving a run forward in the queue is not offered: the order is the order of arrival.
. "$(dirname "$0")/lib.sh"
. "$(dirname "$0")/suite_queue.sh"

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
    trap 'squeue_release' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    name=$(basename -- "$1")   # what the queue shows: the command and, when it is a word and no option, its first argument (never the rest of the line)
    if [ $# -ge 2 ]; then case $2 in -*|*=*) ;; *) name="$name $(basename -- "$2")";; esac; fi
    squeue_acquire "suite run" "$name" "" "" ${expect:+--expect-minutes="$expect"}
    rc=0
    squeue_closed squeue_sub command -- "$@" || rc=$?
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
  quiet)
    qu="usage: qargi suite quiet [--load L --wait SECONDS [--free-mib N] | --off]"
    load='' wait='' free='' off=''
    while [ $# -gt 0 ]; do
      case $1 in
        --load|--wait|--free-mib) need_val "$1" "$#"; v=$2
          case $1 in --load) load=$v;; --wait) wait=$v;; *) free=$v;; esac; shift 2;;
        --off) off=1; shift;;
        *) usage_die "$qu";;
      esac
    done
    if [ -n "$off" ]; then
      [ -z "$load$wait$free" ] || usage_die "$qu (--off takes no other option)"
      exec python3 -I "$SQ_PY" quiet-off --state "$DA_STATE"
    fi
    if [ -z "$load$wait$free" ]; then exec python3 -I "$SQ_PY" quiet-show --state "$DA_STATE"; fi
    { [ -n "$load" ] && [ -n "$wait" ]; } || usage_die "$qu (--load and --wait go together)"
    exec python3 -I "$SQ_PY" quiet-set --state "$DA_STATE" --load "$load" --wait "$wait" ${free:+--free-mib "$free"};;
  serve) exec "$(dirname "$0")/suite_serve.sh" serve "$@";;
  *) usage_die "usage: qargi suite run [--expect MINUTES] -- COMMAND [ARGS...] | qargi suite status [--json] | qargi suite quiet [--load L --wait SECONDS [--free-mib N] | --off] | qargi suite serve";;
esac

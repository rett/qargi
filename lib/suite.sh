#!/usr/bin/env bash
# qargi suite: the queue of the whole-suite runs of one user (lib/suite_queue.py, lib/suite_queue.sh; docs/reference/suite-queue.md).
#
#   suite.sh run [--expect MINUTES] [--at REV] -- COMMAND [ARGS...]
#                                         take a slot of the queue (waiting its turn, first in, first out, as feature verify and release verify do), run COMMAND with its
#                                         standard input, output and error as they are, let the slot go and exit with the status of COMMAND. For a suite that is run by
#                                         hand, or by a supervisor to verify a run. In a stored project (the one in effect) it leaves one line of kind hand in the history
#                                         of the project (lib/history_write.py hand: the command, the result, the exit status), evidence and no verdict: no record of a
#                                         branch is written, and no verb reads the line. Outside a project nothing is written. The slot is held while COMMAND runs and not a moment longer (the verify verbs keep it a moment more, to read the log of their suite).
#                                         --expect says how long COMMAND is expected to take (1 to 1440 minutes), for the times that status and a waiting run show; it
#                                         bounds nothing. Without it the length is unknown.
#                                         --at REV runs COMMAND on the tree of the commit REV names in the repository of the project in effect instead, by the path of
#                                         feature verify (gitflow.sh): a detached temporary worktree without git's replace objects, the verify.environment launcher when it
#                                         is on, the skip report, a log, the slot held until the log is read. Nothing is added to what the run gets. It leaves one line of
#                                         kind check (the commit, the tree, the command, the result, the exit status, the log) and no record of a branch: no verb accepts it
#                                         as a verdict. A part of verify.environment that cannot be applied is refused (a check takes no waiver).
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

# check_run REV COMMAND...: the run of --at, after gitflow.sh is sourced. It shares the functions of feature verify (worktree, suite_env_load, run_suite_logged,
# suite_failure_report and the queue) and none of suite serve, which builds a clone of its own. history_end is the one function it replaces: the line it appends is
# of kind check, and the exit trap of gitflow.sh (on_exit) calls it as for a verify, with the result interrupted when the run is stopped before it ended.
check_run() {
  local rev=$1 h tree rc=0 res PROJECT=$PROJ   # PROJECT: the project of the contract line of a refusal
  shift
  [ -n "$PROJ" ] && [ -f "$DA_CONF/projects/$PROJ.json" ] \
    || { REFUSE_MORE="suite run --at runs on the repository of a stored project: run it in that repository or set QARGI_PROJECT; nothing was run"; refuse suite-check-refused cause=no-project; }
  project_load
  GATES='' TESTCMD=$(printf '%q ' "$@"); TESTCMD=${TESTCMD% }   # the one command of the run, as run_suite starts it (bash -c); never the declared gates
  suite_env_load refuse
  # a check takes no waiver: the variables a waiver of feature verify sets (suite_env_prepare, which a check does not call) are cleared here, so that what the caller's
  # environment holds under these names never waives a part of verify.environment or sends the command to another route of the launcher
  ENV_WAIVE='' ENV_CPU_CODE='' SE_AGAIN='' SE_BR='' SE_HEAD='' SE_KEY='' SE_GEN=0 SE_CLAIM_ARGS=()
  h=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse -q --verify "$rev^{commit}" 2>/dev/null) || h=''
  [ -n "$h" ] || { REFUSE_MORE="suite run --at: '$(refusal_text "$rev")' names no commit in the repository of $PROJ ($REPO); nothing was run"; refuse suite-check-refused cause=rev-unknown; }
  tree=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$h^{tree}")
  check_env_attempt
  worktree "$h"
  other_runs_warning
  squeue_acquire "suite run" "$NAME at $rev" "$h" "" ${EXPECT:+--expect-minutes="$EXPECT"}
  echo "running a check of $rev at ${h:0:12} (tree ${tree:0:12}) in a temporary worktree: $TESTCMD"
  [ -z "$EXPECT" ] || echo "expected length: $EXPECT min (--expect)"
  [ -z "$SUITE_ENV" ] || echo "verify.environment: on (id $SUITE_ENV_ID): the command starts through the launcher"
  history_prepare "suite run" "$rev" "$rev" "$h"
  run_suite_logged "check-${h:0:12}" || rc=$?
  check_settle
  res=fail; [ "$rc" != 0 ] || res=pass
  CHECK_RC=$rc
  history_end "$res"
  echo "check: $res at ${h:0:12} ($rev), exit status $rc: evidence, no verdict (no record of a branch was written; feature verify and release verify make the runs that count)"
  [ "$res" = pass ] || suite_failure_report
  squeue_release
  exit "$rc"
}
# check_env_attempt -> with verify.environment on, the attempt the launcher makes before a run (suite_env.py probe), as feature verify makes it; a part it refuses
# ends the check here, with nothing run: the waiver of a part is the owner's, for one run of a verify, and a check takes none
check_env_attempt() {
  local out rc=0 codes
  [ -n "$SUITE_ENV" ] || return 0
  out=$(python3 -I "$SE" probe --decl "$SUITE_ENV" </dev/null) || rc=$?
  case $rc in 0) return 0;; 1) ;; *) fail "the launcher could not make its attempt for this check (exit $rc): ${out:-no output}; nothing was run or recorded";; esac
  codes=$(jq -r '(.refused // []) | join(" ")' <<<"$out" 2>/dev/null) || codes=''
  jq -r '(.details // [])[] | "qargi: \(.code): \(.part // "-"): \(.found)"' <<<"$out" >&2 2>/dev/null || true
  codes=${codes:-verify-env-invalid}
  REFUSE_MORE="${codes%% *}: verify.environment cannot be applied to this check (${codes// /, }); nothing was run or recorded. A check runs as the official run does and takes no waiver: feature verify is refused here the same way, unless the owner waives the part for that one run"
  refuse suite-check-refused cause=environment
}
# check_settle -> after the run, as suite_env_settle after a verify: a run the launcher refused, or that left no report, has no result and leaves no line
check_settle() {
  local codes
  [ -n "${SUITE_ENV:-}" ] && [ -n "${ENV_DIR:-}" ] || return 0
  if [ -s "$ENV_DIR/refused" ]; then
    HIST_PENDING=''
    codes=$(tr ' ' '\n' < "$ENV_DIR/refused" | awk 'NF && !s[$0]++' | tr '\n' ' '); codes=${codes% }
    REFUSE_MORE="${codes%% *}: the launcher refused this check (${codes// /, }); the command did not run to a result and no line was written. Each refusal is in the log above"
    refuse suite-check-refused cause=launcher
  fi
  if [ -s "$ENV_DIR/noreport" ]; then
    HIST_PENDING=''
    fail "the launcher left no report for this check: the command did not run to a result and no line was written. The last lines of the log:"$'\n'"$(tail -5 "${SUITE_LOG:-/dev/null}" 2>/dev/null | sed 's/^/  /')"
  fi
}
# history_end RESULT -> (replaces the one of gitflow.sh for --at) the line of kind check of this run, with the exit status of COMMAND (none when interrupted), its failing
# names and its log; once, and a line that cannot be written is a warning
CHECK_RC=''
check_history_end() {
  local st=$CHECK_RC
  [ -n "${HIST_PENDING:-}" ] || return 0
  HIST_PENDING=''
  [ "$1" != interrupted ] || st=''
  { [ -z "${SUITE_LOG:-}" ] || [ ! -f "$SUITE_LOG" ] || suite_failing_names "$SUITE_LOG"; } | python3 -I "$HISTW" check --project "$PROJ" --name="$HIST_NAME" \
    --head="$HIST_HEAD" --tree="$HIST_TREE" --command="$TESTCMD" --env-id="${SUITE_ENV_ID:-}" --result="$1" --status="$st" --started="$HIST_START" \
    --seconds="$((SECONDS - HIST_T0))" --queue-wait-s="${SQ_WAIT:-0}" --load-start="$HIST_LOAD0" --log="${SUITE_LOG:-}" --names=- || true
}

verb=${1:-}; shift || true
case $verb in
  run)
    EXPECT='' AT='' AT_SET='' use="usage: qargi suite run [--expect MINUTES] [--at REV] -- COMMAND [ARGS...]"
    while [ $# -gt 0 ] && [ "$1" != -- ]; do
      case $1 in
        --expect)
          [ -z "$EXPECT" ] || usage_die "$use (--expect is given once)"
          case ${2:-} in ''|0*|*[!0-9]*|?????*) EXPECT=0;; *) EXPECT=$2;; esac
          { [ "$EXPECT" -ge 1 ] && [ "$EXPECT" -le 1440 ]; } || usage_die "$use (--expect takes a whole number from 1 to 1440)"
          shift 2;;
        --at)
          [ -z "$AT_SET" ] || usage_die "$use (--at is given once)"
          [ $# -ge 2 ] && [ -n "$2" ] && [ "$2" != -- ] || usage_die "$use (--at takes a revision: a branch, a tag or a commit)"
          case $2 in -*) usage_die "$use (--at takes a revision, not an option: $2)";; esac
          AT=$2 AT_SET=1; shift 2;;
        *) usage_die "$use (the command follows --, so that its own options are its own)";;
      esac
    done
    [ "${1:-}" = -- ] || usage_die "$use (the command follows --, so that its own options are its own)"
    shift
    [ $# -gt 0 ] || usage_die "$use (no command after --)"
    # shellcheck disable=SC2034  # PROJ is read by squeue_acquire (lib/suite_queue.sh): the project the run is recorded under, none outside a project
    PROJ=$(python3 -I "$SQ_PY" project 2>/dev/null) || PROJ=''
    [ -n "$PROJ" ] && [ -f "$DA_CONF/projects/$PROJ.json" ] || HAND_PROJ=''   # the history is of a stored project: none outside one
    NAME=$(basename -- "$1")   # what the queue shows: the command and, when it is a word and no option, its first argument (never the rest of the line)
    if [ $# -ge 2 ]; then case $2 in -*|*=*) ;; *) NAME="$NAME $(basename -- "$2")";; esac; fi
    if [ -n "$AT_SET" ]; then
      # shellcheck disable=SC2034  # QARGI_VERB is read by refuse (lib/lib.sh): the verb of the contract line
      QARGI_VERB='suite run'
      # shellcheck source=lib/gitflow.sh
      . "$(dirname "$0")/gitflow.sh"   # here, not in a function: what it declares stays global. It sets the exit trap (on_exit: the slot, the line, the worktree)
      history_end() { check_history_end "$@"; }
      trap 'exit 130' INT
      trap 'exit 143' TERM
      check_run "$AT" "$@"
    fi
    trap 'hand_end interrupted; squeue_release' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    squeue_acquire "suite run" "$NAME" "" "" ${EXPECT:+--expect-minutes="$EXPECT"}
    rc=0
    hand_begin "$NAME" "$@"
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
  *) usage_die "usage: qargi suite run [--expect MINUTES] [--at REV] -- COMMAND [ARGS...] | qargi suite status [--json] | qargi suite quiet [--load L --wait SECONDS [--free-mib N] | --off] | qargi suite serve";;
esac

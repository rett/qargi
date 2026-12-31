#!/usr/bin/env bash
# shellcheck disable=SC2034  # SQ_WAIT is read by history_end (gitflow.sh) and SQFD by the callers
# The shell side of the queue of whole-suite runs (lib/suite_queue.py; docs/reference/suite-queue.md); the caller has sourced lib.sh.
# The slot is a flock on a descriptor that THIS shell opens: python locks the inherited descriptor, and the lock stays with the shell when python exits.
# Run what the suite starts through squeue_closed: a daemon that inherits the descriptor would keep the slot.
# squeue_acquire VERB NAME HEAD [BOUND [OPTION...]] sets SQ_WAIT and SQ_EXPECT, and refuses at the bound (suite-queue-busy) or inside the suite that holds the slot.
SQ_PY=$(dirname "${BASH_SOURCE[0]}")/suite_queue.py
SQFD=''          # the descriptor of the lock file
SQ_WAIT=0
SQ_EXPECT=unknown
SQ_PID=''
SQ_DIR=''
squeue_acquire() {
  local verb=$1 name=$2 head=${3:-} bound=${4:-} res rc=0 status='' waited=0 holder='' k v
  shift $(($# < 4 ? $# : 4))
  SQ_WAIT=0 SQ_EXPECT=unknown
  SQ_DIR=$(python3 -I "$SQ_PY" prepare --state "$DA_STATE") || fail "could not make the suite queue directory under $DA_STATE; nothing was run"
  exec {SQFD}< "$SQ_DIR/lock" || fail "could not open the lock file of the suite queue ($SQ_DIR/lock); nothing was run"
  res=$SQ_DIR/result.$$
  rm -f "$res"
  # a background job, waited for: a trapped signal then runs at once, not when python ends
  python3 -I "$SQ_PY" acquire --state "$DA_STATE" --fd "$SQFD" --owner "$$" --project "${PROJ:-}" --verb "$verb" --name "$name" --head "$head" \
    ${bound:+--bound "$bound"} "$@" --result "$res" </dev/null &
  SQ_PID=$!
  wait "$SQ_PID" || rc=$?
  SQ_PID=''
  if [ -f "$res" ]; then
    while IFS='=' read -r k v; do
      case $k in status) status=$v;; waited) waited=$v;; holder) holder=$v;; expected) SQ_EXPECT=$v;; esac
    done < "$res"
    rm -f "$res"
  fi
  case $rc:$status in
    0:ok) case $waited in ''|*[!0-9]*) waited=0;; esac; SQ_WAIT=$waited
          case $verb in "feature verify"|"release verify"|"suite serve") squeue_quiet "$verb";; esac
          return 0;;
    4:busy) squeue_release; case $waited in ''|*[!0-9]*) waited=0;; esac
            # shellcheck disable=SC2034  # QARGI_VERB is read by refuse (lib/lib.sh): the verb of the contract line (release.sh sets none of its own)
            QARGI_VERB=$verb
            refuse suite-queue-busy verb="$verb" holder="${holder:-unknown}" waited="$waited";;
    5:reentry) squeue_release
            fail "this whole-suite run was started from inside the suite of ${holder:-another run}, which holds the slot of the suite queue: it would wait for itself for ever. Nothing was run (a suite that runs in the queue does not start another; run the command beside it, not in it)";;
    *) squeue_release; fail "could not take the slot of the suite queue (status $rc); nothing was run";;
  esac
}
# squeue_quiet VERB, with the slot held: waits for a quiet host, else gives the slot back and refuses as suite-host-busy; a signal ends the verb with 128+N
squeue_quiet() {
  local verb=$1 res=$SQ_DIR/quiet.$$ rc=0 status='' waited=0 found='' k v
  [ -e "$SQ_DIR/quiet.json" ] || [ -L "$SQ_DIR/quiet.json" ] || return 0   # no setting (suite_queue.py QUIET)
  rm -f "$res"
  python3 -I "$SQ_PY" quiet --state "$DA_STATE" --owner "$$" --result "$res" </dev/null &
  SQ_PID=$!
  wait "$SQ_PID" || rc=$?
  SQ_PID=''
  if [ -f "$res" ]; then
    while IFS='=' read -r k v; do
      case $k in status) status=$v;; waited) waited=$v;; found) found=$v;; esac
    done < "$res"
    rm -f "$res"
  fi
  case $rc:$status in
    0:ok) return 0;;
    4:load|4:free) squeue_release; case $waited in ''|*[!0-9]*) waited=0;; esac
            QARGI_VERB=$verb
            # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
            REFUSE_MORE="$found; nothing was run, recorded or counted as an attempt, and no waiver was spent"
            [ "$status" = load ] || status=free-space
            refuse suite-host-busy verb="$verb" cause="$status" waited="$waited";;
    130:*|143:*) squeue_release; exit "$rc";;
    *) squeue_release; fail "the quiet start of this host could not be checked (status $rc); nothing was run";;
  esac
}
squeue_expect_line() {
  case $SQ_EXPECT in
    unknown) echo "expected length: unknown (no pass of ${PROJ:-the project} in the history that can be read)";;
    '~'*) echo "expected length: $SQ_EXPECT (approximate: the last passes of $PROJ under any command)";;
    *) echo "expected length: $SQ_EXPECT (the median of the last three passes of this command)";;
  esac
}
squeue_release() {
  [ -z "$SQ_PID" ] || { kill "$SQ_PID" 2>/dev/null; wait "$SQ_PID" 2>/dev/null; SQ_PID=''; }
  [ -n "$SQFD" ] || return 0
  python3 -I "$SQ_PY" release --state "$DA_STATE" --owner "$$" 2>/dev/null || true
  exec {SQFD}<&-
  SQFD=''
}
squeue_closed() {
  if [ -n "$SQFD" ]; then "$@" {SQFD}<&-; else "$@"; fi
}
squeue_sub() { ( "$@"; exit $? ); }   # the exit keeps the subshell from replacing itself with the last command

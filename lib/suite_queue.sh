#!/usr/bin/env bash
# shellcheck disable=SC2034  # SQ_WAIT is read by history_end (gitflow.sh) and SQFD by the callers
# The shell side of the queue of the whole-suite runs (lib/suite_queue.py; docs/reference/suite-queue.md), sourced by lib/gitflow.sh (feature verify, release verify)
# and lib/suite.sh (qargi suite run). The caller has sourced lib.sh (DA_STATE, QARGI_TOOL).
#
# The slot is a flock on $DA_STATE/suite-queue/lock. The descriptor is opened by THIS shell and kept only while the suite runs and the verb reads what it left (history_end, record_suite, the failure report; the next run of the same name rewrites those files as soon as it has the slot): python takes the lock on it (an
# inherited descriptor: the lock belongs to the open file description, so it stays with this shell when python exits). The lock is the kernel's, so it cannot be left
# held: it is freed when the last process that has the descriptor ends, whatever way it ends. Those are this shell and the subshell that waits for the suite (a fork
# keeps the descriptor). What the suite starts never has it (squeue_closed closes it, and a program that is exec'd would not keep a copy), so a daemon a test leaves
# behind cannot keep the slot. A verb that is killed while its suite runs therefore leaves the slot taken until that suite ends, and not a moment longer.
#
#   squeue_acquire VERB NAME HEAD [BOUND [OPTION...]]   wait in line (BOUND seconds at most, none: for ever), take the slot and set SQ_WAIT to the whole seconds waited; at the
#                                           bound the verb is refused as suite-queue-busy (exit 1, nothing taken, nothing left behind); a run that was started from inside the
#                                           suite that holds the slot (the holder is a parent of this shell) is refused at once, as it would wait for itself for ever
#                                           OPTION is what acquire takes for the expected length of the run: --command=TEXT --env-id=ID (the history of PROJ says) or
#                                           --expect-minutes=M; SQ_EXPECT is then that length in words. It is advice and decides nothing
#                                           A feature verify, release verify or suite serve then makes the quiet start of this host (squeue_quiet): unset, nothing
#   squeue_expect_line                      print the expected length of the run (SQ_EXPECT): what the verify verbs say when they have the slot
#   squeue_release                          let the slot go (the record of the holder, then the descriptor); safe to call again and from an exit trap
#   squeue_closed COMMAND...                run COMMAND (in this shell) with the descriptor of the slot closed, so that what it starts has no copy
#   squeue_sub COMMAND...                   run COMMAND in a subshell that waits for it and returns its status: with squeue_closed, the one process besides this shell
#                                           that keeps the slot while COMMAND runs (squeue_closed squeue_sub COMMAND...)
SQ_PY=$(dirname "${BASH_SOURCE[0]}")/suite_queue.py
SQFD=''          # the descriptor of the lock file while this shell holds the slot (or waits for it)
SQ_WAIT=0        # whole seconds this run waited for the slot, not counted in the seconds of its suite
SQ_EXPECT=unknown   # the expected length of this run in words: `12 min`, `~12 min` (a guess from other runs) or `unknown`
SQ_PID=''        # the python process that waits on behalf of this shell
SQ_DIR=''        # the queue directory of this run
squeue_acquire() {
  local verb=$1 name=$2 head=${3:-} bound=${4:-} res rc=0 status='' waited=0 holder='' k v
  shift $(($# < 4 ? $# : 4))
  SQ_WAIT=0 SQ_EXPECT=unknown
  SQ_DIR=$(python3 -I "$SQ_PY" prepare --state "$DA_STATE") || fail "could not make the suite queue directory under $DA_STATE; nothing was run"
  exec {SQFD}< "$SQ_DIR/lock" || fail "could not open the lock file of the suite queue ($SQ_DIR/lock); nothing was run"
  res=$SQ_DIR/result.$$
  rm -f "$res"
  # a background job, waited for: a signal that has a trap (the verb's INT and TERM traps, hold_begin) runs at once, not when python ends, and squeue_release then stops it
  python3 -I "$SQ_PY" acquire --state "$DA_STATE" --fd "$SQFD" --owner "$$" --project "${PROJ:-}" --verb "$verb" --name "$name" --head "$head" \
    ${bound:+--bound "$bound"} "$@" --result "$res" </dev/null &
  SQ_PID=$!   # python's own pid (command: not the function of lib.sh, whose pid is a shell's)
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
# squeue_quiet VERB -> with the slot held: the quiet start of this host (qargi suite quiet; suite_queue.py quiet). With no setting it returns at once and
# prints nothing. With one, it waits while the load per CPU is above the bound (one line on standard error) and, when the wait runs out or the scratch
# filesystem has less room than the setting names, gives the slot back and refuses as suite-host-busy (exit 1): nothing run, recorded or spent. A check that a
# signal ended (exit 130 for SIGINT, 143 for SIGTERM: an interrupt of the wait) ends the verb with that status, as the INT and TERM traps of the verbs do
# (trap 'exit 130' INT): the slot is given back and nothing is run, recorded or spent.
squeue_quiet() {
  local verb=$1 res=$SQ_DIR/quiet.$$ rc=0 status='' waited=0 found='' k v
  rm -f "$res"
  command python3 -I "$SQ_PY" quiet --state "$DA_STATE" --owner "$$" --result "$res" </dev/null &
  SQ_PID=$!   # python's own pid (command: not the function of lib.sh, whose pid is a shell's)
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
squeue_closed() { # COMMAND...
  if [ -n "$SQFD" ]; then "$@" {SQFD}<&-; else "$@"; fi
}
squeue_sub() { ( "$@"; exit $? ); }   # the exit keeps the subshell from replacing itself with the last command

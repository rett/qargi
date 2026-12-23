#!/usr/bin/env bash
# shellcheck disable=SC2034  # the variables that the functions of gitflow.sh read
# qargi suite serve (docs/reference/suite-serve.md): the whole-suite run that another host asks of this one. What ssh runs there: one request on standard input, one
# JSON object on standard output. lib/suite_remote.py reads and checks the request, builds the clone and signs; this file loads the project, keeps the lock and makes the
# run with the same functions as feature verify.
#
#   suite_serve.sh serve                        answer one request: `ask` (what this host is and holds, what there is of the run of a commit; it writes nothing) or
#                                               `run` (start the run of a commit and return). Exit 0 with an answer, 1 with a refusal (suite-serve-refused, also as
#                                               the JSON object on standard output), 2 in a member run
#   suite_serve.sh detached PROJECT COMMIT PID  the run itself, started by `run` in a session of its own; it takes the lock over from PID. Nothing else calls it
#
# $DA_STATE/suite-remote/PROJECT/COMMIT/ is the directory of a commit:
#   lock/         the pid lock of the run (pid_lock, gitflow.sh); its holder is the run that is alive
#   request.json  the request, while the run goes on and after a run that ended without a result
#   clone/ bundle what the run is made in and of, gone when it ends
#   checkout      the path of the checkout the run has now, written before the checkout is made: each run of the doctor and the suite has one of its own, one after the other, and
#                 while the run waits in the queue it has none and there is no such file. The next run removes the one that a killed run left. A checkout that could not be
#                 removed (a program of the project left what this user may not remove) stays named here, one path to a line, after the run too
#   output errors what the run printed, kept after a run that ended without a result (the output of the suite itself is in suite-logs/PROJECT.remote-COMMIT.log)
#   reason.json   why a run ended without a result; a run that was killed leaves none
#   document signature   the result, a pass or a fail, and the signature over its bytes (namespace qargi-suite-run/1). A new run removes them when it starts
. "$(dirname "$0")/lib.sh"
SR=$QARGI_TOOL/lib/suite_remote.py
SKEY=$DA_CONF/credentials/marshal_ed25519
APPROVED='' PROJ='' WT='' SDIR='' SREQ=''
sremote() { python3 -I "$SR" "$@"; }

mrc=0
python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 3)' "$QARGI_TOOL/lib" || mrc=$?
case $mrc in
  3) ;;
  0) echo "qargi: suite serve is not available in a member run: it runs the whole suite in the lead's queue and signs with the lead's key; report what you need in your task output instead" >&2; exit 2;;
  *) echo "qargi: suite serve could not tell whether this is a member run (the check failed with status $mrc); refused: a run for another host is the lead's" >&2; exit 2;;
esac
. "$(dirname "$0")/gitflow.sh"

# serve_refuse CAUSE TEXT -> the refusal as the answer and on standard error; the exit trap lets the lock go. TEXT may hold words of the request: only printable characters of it reach a terminal
serve_refuse() {
  local text; text=$(sed '/^qargi-refusal\//d' <<<"$2" | tr '\n\t' '  ' | LC_ALL=C tr -cd ' -~')
  jq -nc --arg c "$1" --arg t "$text" '{"qargi-suite": 1, answer: "refused", code: $c, text: $t}'
  PROJECT=$PROJ REFUSE_MORE=$text QARGI_VERB='suite serve'
  refuse suite-serve-refused cause="$1"
}
serve_answer() { jq -nc --arg a "$1" '{"qargi-suite": 1, answer: $a}'; }
# serve_checked JSON -> an answer of suite_remote.py that says ok; anything else refuses, with its cause
serve_checked() {
  local c
  [ "$(jq -r '.ok' <<<"$1" 2>/dev/null)" != true ] || return 0
  c=$(jq -r '.cause // ""' <<<"$1" 2>/dev/null)
  if [ -n "$c" ]; then serve_refuse "$c" "$(jq -r '.text // ""' <<<"$1")"; else serve_refuse failed "a step failed on this host (see the message on standard error there)"; fi
}
sreq() { jq -r "$1" <<<"$SREQ"; }
# serve_project -> the project as feature verify loads it: REPO, TESTCMD (or the identity of the gates), SUITE_ENV and SUITE_ENV_ID
serve_project() {
  project_load "suite serve"
  gates_load feature
  suite_env_load refuse
  if [ -n "$GATES" ]; then gates_need feature; else [ -n "$TESTCMD" ] || fail "no test_command in the answers for $PROJ: qargi project set $PROJ test_command '...'"; fi
}
serve_live() { [ "$(sremote live --dir "$SDIR" | jq -r '.live')" = true ]; }

serve_ask() {
  local text project
  # in a subshell, as a dry run: what stops a verify is part of the answer here, and nothing is written (the directory for the records included)
  if [ ! -f "$DA_CONF/projects/$PROJ.json" ]; then project='{"stored": false}'
  elif text=$( (QARGI_DRY=1; serve_project; jq -nc --arg c "$TESTCMD" --arg e "$SUITE_ENV_ID" --arg r "$REPO" \
      '{stored: true, command: $c, environment_id: (if $e == "" then null else $e end), repo: $r}') 2>&1 ); then project=$(tail -n 1 <<<"$text")   # a warning may stand before it
  else project=$(jq -nc --arg t "$(sed '/^qargi-refusal\//d' <<<"$text")" '{stored: true, problem: $t}'); fi
  jq -nc --slurpfile q <(printf '%s' "$SREQ") --slurpfile p <(printf '%s' "$project") '{request: $q[0], project: $p[0]}' | sremote ask --state "$DA_STATE" --tool-key "$SKEY"
}

# serve_lock -> the lock of the directory is this process's (INTENT_LOCK, which the exit trap removes); status 1 when a run holds it. pid_lock runs in a subshell, because it
# ends the verb where this one has an answer to give
serve_lock() {
  local text _
  for _ in 1 2 3; do   # again when the run that held it ended in between
    if text=$( (pid_lock "$SDIR/lock" "whole-suite run of $COMMIT for another host") 2>&1 ); then INTENT_LOCK=$SDIR/lock; return 0; fi
    ! serve_live || return 1
  done
  serve_refuse start "$text"
}
serve_run() {
  local text out q b
  local COMMIT; COMMIT=$(sreq .commit)
  text=$( (serve_project) 2>&1 ) || serve_refuse project "$text"
  serve_project
  [ "$TESTCMD" = "$(sreq .command)" ] || serve_refuse identity-differs "the test command of $PROJ here is: $TESTCMD"
  [ "$SUITE_ENV_ID" = "$(sreq '.environment_id // ""')" ] || serve_refuse identity-differs "the id of verify.environment of $PROJ here is ${SUITE_ENV_ID:-none (the setting is off)}, the request names $(sreq '.environment_id // "none"')"
  q=$(sremote code) || serve_refuse failed "the digest of the code of this qargi could not be made"
  jq -e --argjson q "$q" '.qargi == $q' <<<"$SREQ" >/dev/null || serve_refuse qargi-differs "qargi here is $(jq -r '"\(.version) (code \(.code[:12]))"' <<<"$q"), the asking host has $(sreq '"\(.qargi.version) (code \(.qargi.code[:12]))"')"
  SDIR=$DA_STATE/suite-remote/$PROJ/$COMMIT
  ( umask 077; mkdir -p "$SDIR" ) || serve_refuse start "the directory $SDIR cannot be made"
  if ! serve_lock; then serve_answer running; return 0; fi
  if [ -f "$SDIR/document" ] && [ "$(sreq .again)" != true ]; then serve_answer "done"; return 0; fi
  serve_clear || serve_refuse start "what an earlier run left in $SDIR cannot be removed"
  b=$(sreq '.bundle | select(. != null) | "\(.bytes) \(.sha256)"')
  if [ -n "$b" ]; then out=$(sremote bundle --out "$SDIR/bundle" --bytes "${b% *}" --sha256 "${b#* }") || out=''; serve_checked "$out"; fi
  ( umask 077; printf '%s\n' "$SREQ" > "$SDIR/request.new" ) || serve_refuse start "the request cannot be kept in $SDIR"
  out=$(sremote key --key "$SKEY") || out=''; serve_checked "$out"
  out=$(sremote clone --repo "$REPO" --dir "$SDIR") || out=''; serve_checked "$out"
  mv -f "$SDIR/request.new" "$SDIR/request.json" || serve_refuse start "the request cannot be kept in $SDIR"
  serve_start || serve_refuse start "the run could not be started: $(tail -3 "$SDIR/errors" 2>/dev/null)"
  serve_answer started
}
# serve_clear -> the directory without what a run leaves: the stored document, so that no older result stands once a new run was asked for, and the remains of a run that was killed
serve_clear() {
  serve_drop || true   # what cannot be removed costs room and no result: it stays named, and the run is made
  rm -rf -- "${SDIR:?}/document" "$SDIR/signature" "$SDIR/request.json" "$SDIR/request.new" "$SDIR/reason.json" "$SDIR/output" "$SDIR/errors" "$SDIR/clone" "$SDIR/bundle"
}
# serve_drop -> every checkout that SDIR/checkout names is removed, and its line with it; status 1 when one could not be: its line stays, for the reader and for the next run
serve_drop() {
  local w left=''
  [ -f "$SDIR/checkout" ] || return 0
  while read -r w; do
    case ${w#"$DA_STATE"/release-wt.} in "$w"|''|*[!A-Za-z0-9]*) continue;; esac   # no name that serve_checkout wrote
    rm_checkout "$w" || left+=$w$'\n'
  done < "$SDIR/checkout"
  if [ -z "$left" ]; then rm -f -- "$SDIR/checkout"; return; fi
  { printf '%s' "$left" > "$SDIR/checkout.new" && mv -f "$SDIR/checkout.new" "$SDIR/checkout"; } || true
  return 1
}
# serve_start -> the run in a session of its own: it outlives the ssh connection, has none of its descriptors and none of the variables that ssh set. The lock goes over to it
# before this process ends, so there is no moment without a holder. setsid -f and no `&`: a background job of a shell starts with SIGINT ignored, and so would the suite
serve_start() {
  local v i
  local -a drop=()
  for v in $(compgen -e SSH_); do drop+=(-u "$v"); done
  ( umask 077; : > "$SDIR/output"; : > "$SDIR/errors" ) || return 1
  env ${drop[@]+"${drop[@]}"} setsid -f bash "$QARGI_TOOL/lib/suite_serve.sh" detached "$PROJ" "$COMMIT" "$$" </dev/null >>"$SDIR/output" 2>>"$SDIR/errors" || return 1
  for ((i = 0; i < 300; i++)); do
    [ "$(serve_holder)" = "$$" ] || { INTENT_LOCK=''; return 0; }
    sleep 0.1
  done
  ! serve_keep || return 1   # not taken over in half a minute, and from here on it cannot be
}
serve_holder() { local p=''; { read -r p _ < "$SDIR/lock/pid"; } 2>/dev/null; printf '%s' "$p"; }
# serve_take PID -> the run takes over the lock that PID holds; serve_keep -> this process holds the lock and gives it to no run any more. Both under the flock of pid_lock, so one
# of the two has it; status 1 for the other
serve_take() {
  ( lock_open9 "$SDIR/.pidlock"; flock 9 || exit 4; lock_ok 9 "$SDIR/.pidlock"
    [ "$(serve_holder)" = "$1" ] && [ ! -e "$SDIR/lock/kept" ] || exit 1
    echo "$$ $(proc_token $$)" > "$SDIR/lock/pid.new" && mv -f "$SDIR/lock/pid.new" "$SDIR/lock/pid" )
}
serve_keep() {
  ( lock_open9 "$SDIR/.pidlock"; flock 9 || exit 4; lock_ok 9 "$SDIR/.pidlock"
    [ "$(serve_holder)" = "$$" ] || exit 1
    : > "$SDIR/lock/kept" ) && return 0
  INTENT_LOCK=''; return 1
}
# serve_leave -> the exit trap of a request: a request that was refused after the lock was taken leaves the directory empty, as if nothing had been asked
serve_leave() {
  if [ -n "$INTENT_LOCK" ] && serve_keep && [ ! -f "$SDIR/document" ]; then serve_clear; fi
  on_exit
}

# ---- the detached run
# serve_end CODE TEXT: the run ends here without a result, for this reason
serve_end() { sremote reason --dir "$SDIR" --code "$1" --text "$2" >/dev/null; echo "qargi: $1: $2" >&2; exit 1; }
serve_exit() {
  local rc=$? lock=$INTENT_LOCK
  trap '' INT TERM
  if [ ! -f "$SDIR/document" ] && [ ! -f "$SDIR/reason.json" ]; then
    case $rc in
      130|143) sremote reason --dir "$SDIR" --code run-interrupted --text "the run was stopped by a signal" >/dev/null;;
      *) sremote reason --dir "$SDIR" >/dev/null;;
    esac
  fi
  INTENT_LOCK=''
  on_exit
  serve_drop || true
  rm -rf -- "${SDIR:?}/clone" "$SDIR/bundle"
  [ ! -f "$SDIR/document" ] || rm -f -- "$SDIR/request.json" "$SDIR/output" "$SDIR/errors"
  INTENT_LOCK=$lock; intent_unlock   # last: whoever sees no holder sees the end of the run
}
# serve_checkout -> WT: a new checkout of the commit. Its path is in SDIR/checkout before anything is made there, so that the run after a killed one finds it whenever the kill
# came. The one before it is gone when this is called, and its line with it (serve_doctor), unless it could not be removed: then its line is still there
serve_checkout() {
  local w
  { w=$(mktemp -u "$DA_STATE/release-wt.XXXXXX") && printf '%s\n' "$w" >> "$SDIR/checkout"; } || fail "the path of the checkout could not be kept in $SDIR"
  worktree "$COMMIT" "$w"
}
# serve_doctor WHEN -> the project's doctor command in a checkout of its own, removed again: what a doctor leaves behind (a build directory, bytecode) is no part of the commit, and a
# suite that found it there could pass where a verify on the asking host fails. SDOC is what it gave. A difference from the asking host ends the run
serve_doctor() {
  local d
  serve_checkout
  # shellcheck disable=SC2154  # af is set by project_load
  SDOC=$(run_clean "$WT" env GIT_NO_REPLACE_OBJECTS=1 python3 -I "$SR" doctor --repo "$WT" --answers "$af") || fail "the doctor command could not be run"
  cleanup
  serve_drop || true   # its line goes too: a run that waits in the queue names no checkout
  d=$(jq -nc --slurpfile r "$SDIR/request.json" --slurpfile f <(printf '%s' "$SDOC") '{asked: $r[0].doctor, found: $f[0]}' | sremote differs) || fail "the doctor lines could not be compared"
  [ "$(jq -r .equal <<<"$d")" != true ] || return 0
  sremote reason --dir "$SDIR" --code doctor-differs --text "$(jq -r .text <<<"$d")" >/dev/null
  echo "qargi: doctor-differs: $1: $(jq -r .text <<<"$d")" >&2
  exit 1
}
serve_detached() {
  local name t0 res out record codes rt
  serve_take "$1" || exit 1    # the caller gave up, or this is no start of its own: the lock is not ours, so nothing is touched
  INTENT_LOCK=$SDIR/lock
  trap serve_exit EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
  # what a login gives a local verify and a session without a terminal may lack: a test that needs the directory would be left out here and not there
  rt=/run/user/$(id -u)
  if [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -d "$rt" ] && [ -w "$rt" ]; then export XDG_RUNTIME_DIR=$rt; fi
  if [ -n "${TMPDIR:-}" ] && [ ! -d "$TMPDIR" ]; then unset TMPDIR; fi
  SREQ=$(cat "$SDIR/request.json")
  name=$(sreq .name)
  serve_project
  REPO=$SDIR/clone   # from here every function of gitflow.sh reads and writes the clone of the run, never the project's own
  serve_doctor "before the queue"
  squeue_acquire "suite serve" "$name" "$COMMIT" "$(sreq '.queue_wait // ""')" --command="$TESTCMD" --env-id="${SUITE_ENV_ID:-}"
  serve_doctor "with the slot"     # an update of a tool while the run waited its turn
  serve_checkout                   # the suite starts in a checkout that nothing has touched, as in a verify
  history_prepare "feature verify" "$name" "feature/$name" "$COMMIT"
  t0=$SECONDS
  if run_suite_logged "remote-${COMMIT:0:12}" >/dev/null; then res=pass; else res=fail; fi   # its output is in the log
  if [ -n "${SUITE_ENV:-}" ] && [ -s "$ENV_DIR/refused" ]; then   # the launcher: suite_env_settle would print a waiver, and nobody waives anything for a run on another host
    HIST_PENDING=''
    codes=$(tr ' ' '\n' < "$ENV_DIR/refused" | awk 'NF && !s[$0]++' | paste -sd' ')
    serve_end "${codes%% *}" "the launcher of verify.environment refused the run on this host (${codes// /, }); the suite did not run"
  fi
  suite_env_settle
  history_end "$res"
  record=$(suite_record "$COMMIT" "$res" "$((SECONDS - t0))") || exit 1
  out=$(jq -nc --slurpfile r <(printf '%s' "$record") --slurpfile d <(printf '%s' "$SDOC") '{record: $r[0], doctor: $d[0]}' \
    | sremote document --dir "$SDIR" --key "$SKEY" --log "${SUITE_LOG:-}") || fail "the document of the run could not be written"
  [ "$(jq -r .ok <<<"$out")" = true ] || serve_end "$(jq -r .cause <<<"$out")" "$(jq -r .text <<<"$out")"
  squeue_release
}

case ${1:-} in
  serve)
    [ $# = 1 ] || usage_die "usage: qargi suite serve   (it takes no argument: the request is read from standard input)"
    out=$(sremote request) || out=''
    serve_checked "$out"
    SREQ=$(jq -c .request <<<"$out")
    PROJ=$(sreq .project)
    trap serve_leave EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
    case $(sreq .op) in ask) serve_ask;; run) serve_run;; esac;;
  detached)
    [ $# = 4 ] || usage_die "suite_serve.sh detached is the inside of qargi suite serve"
    PROJ=$2 COMMIT=$3 SDIR=$DA_STATE/suite-remote/$2/$3
    serve_detached "$4";;
  *) usage_die "usage: qargi suite serve";;
esac

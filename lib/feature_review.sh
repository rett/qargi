# shellcheck shell=bash
# `feature review NAME` and the sign-off lines of status, verify and finish; sourced by feature.sh after gitflow.sh. lib/signoff.py is the only writer of the mark.
# The record of an open review is STATE/history/signoff/PROJECT-NAME.json {run, head, tree, base}. Whatever drops a run goes through signoff_drop, which keeps
# what the reviewer wrote first (signoff_run_guard of lib/local.sh holds the same rule for `local clean`).
SIGNOFF=$(dirname "${BASH_SOURCE[0]}")/signoff.py
SO_LOCAL=$(dirname "${BASH_SOURCE[0]}")/local.sh
SO_REC='' SO_RUN='' SO_HEAD=''
SO_FILES=()

# signoff_args HEAD -> SOA, the arguments of signoff.py state and note
signoff_args() {
  local i
  join_scan "$1"
  SOA=(--project "$PROJ" --repo "$REPO" --branch "$BR" --head "$1")
  for i in "${!JN[@]}"; do SOA+=(--member "feature/${JN[i]}:${JH[i]}"); done
  [ -z "$(join_other_what)" ] || SOA+=(--stray "it holds the work of a feature that is no member")
}
# shown only: never fails a verb
signoff_note() { ( signoff_args "$1"; python3 -I "$SIGNOFF" note "${SOA[@]}" </dev/null ) || echo "sign-off: not known (lib/signoff.py did not run)"; }

signoff_not_member() {
  local mrc=0
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 3)' "$(dirname "$SIGNOFF")" || mrc=$?
  case $mrc in
    3) ;;
    0) echo "qargi: feature review is not available in a member run: the sign-off of a feature is the lead's to ask for; report what you need in your task output" >&2; exit 2;;
    *) echo "qargi: feature review could not tell whether this is a member run (the check failed with status $mrc); refused: the sign-off of a feature is the lead's to ask for" >&2; exit 2;;
  esac
}
signoff_clean() { [ "${#SO_FILES[@]}" = 0 ] || rm -f -- "${SO_FILES[@]}"; }   # called by feat_exit
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
signoff_stop() { REFUSE_MORE=$2; refuse signoff-not-taken verb="feature review" branch="$BR" head="$SO_HEAD" why="$1"; }
# nothing of the run may be removed when this fails: it ends the verb then
signoff_keep() {
  local res out='' rh
  if signoff_has_report; then out=$("$(dirname "$SIGNOFF")/review.sh" check "$SO_RUN/out" --lead 2>&1 </dev/null) || true; fi
  res=$(python3 -I "$SIGNOFF" keep --project "$PROJ" --branch "$BR" --record "$SO_REC" 2>&1 </dev/null) \
    || fail "what the reviewer of $SO_RUN wrote could not be kept, so the run stays:"$'\n'"$res${out:+$'\n'$out}"
  if ! jq -e .held <<<"$res" >/dev/null; then
    [ -d "$SO_RUN" ] || echo "nothing its reviewer wrote is left, so what it said is not known"
    return 0
  fi
  rh=$(jq -r .head "$SO_REC")
  if jq -e .recorded <<<"$res" >/dev/null; then echo "its report on ${rh:0:12} says $(jq -r .verdict <<<"$res") and is in the history without the mark; kept: $(jq -r '.report // "no copy"' <<<"$res")"
  else
    if jq -e .failed <<<"$res" >/dev/null; then echo "it has no verdict, and its reviewer failed: it judged nothing, and the next reviewer is shown what it wrote"
    elif [ "$(jq -r .verdict <<<"$res")" = unknown ]; then echo "it has no verdict that can be read: that counts as a review that may say revise"; fi
    echo "its report on ${rh:0:12} could not be written to the history as a review; its verdict ($(jq -r .verdict <<<"$res")) and its text are kept: $(jq -r .report <<<"$res")"
    [ -z "$out" ] || sed 's/^/  /' <<<"$out"
  fi
}

signoff_drop() {
  local out
  signoff_keep
  out=$("$SO_LOCAL" clean "$SO_RUN" --discard 2>&1 </dev/null) || fail "the open review $SO_RUN could not be closed, so no new one was started:"$'\n'"$out"
  sed -n '/^archived /p; /^restore it: /p' <<<"$out"
  rm -f -- "$SO_REC"
}
# a run that cannot be closed keeps its record, and the next call closes it
signoff_close() {
  local out
  if out=$("$SO_LOCAL" clean "$SO_RUN" 2>&1 </dev/null); then rm -f -- "$SO_REC"; echo "closed the run $SO_RUN"; return 0; fi
  printf 'qargi: the entry is written, but its run is still open:\n%s\nqargi: clear that, then: qargi feature review %s\n' "$out" "$NAME_ARG" >&2
  return 1
}
signoff_has_report() { python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import reports; sys.exit(not reports.present(sys.argv[2]))' "$(dirname "$SIGNOFF")" "$SO_RUN/out"; }
signoff_command_run() { reg_load; reg_is "$SO_RUN" '.command_request == 1'; }

signoff_wait_lines() {
  echo "the reviewer is a member of your own session: qargi cannot start it"
  echo "  1. hand it this task block, as qargi provider notes spawn --run $SO_RUN says: $SO_RUN/task.md"
  echo "  2. when it is done: qargi feature review $NAME_ARG"
  exit 4   # neither a sign-off nor a failure: it waits for the member
}

signoff_state() {
  signoff_args "$SO_HEAD"
  ST=$(python3 -I "$SIGNOFF" state "${SOA[@]}" </dev/null) || fail "whether $BR has a sign-off could not be read; no review was started"
}
# refuses a head whose accept does not count: another review of it says revise, or cannot be read
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
signoff_unsettled() {
  case $(jq -r .state <<<"$ST") in
    disputed) REFUSE_MORE=$(signoff_note "$SO_HEAD"); refuse signoff-disputed verb="feature review" branch="$BR" head="$SO_HEAD";;
    damaged) REFUSE_MORE=$(signoff_note "$SO_HEAD"); refuse signoff-history-damaged verb="feature review" branch="$BR" head="$SO_HEAD";;
  esac
}
# ends the verb: 0 for a sign-off only
signoff_take() {
  local facts out res verdict dest rc=0 base_sha
  facts=$(mktemp "$DA_STATE/.signoff-facts.XXXXXX") || fail "could not make a temporary file"
  SO_FILES+=("$facts")
  out=$(QARGI_REVIEW_FACTS=$facts QARGI_SCOPE_WIDENED='[]' python3 -I "$(dirname "$SIGNOFF")/review_check.py" "$SO_RUN/out" --lead 2>&1 </dev/null) || signoff_stop report "$out"$'\n'"the run: $SO_RUN"
  [ -s "$facts" ] || signoff_stop report "qargi review check left no verdict of the report"$'\n'"the run: $SO_RUN"
  # after the check of the form: verify accepts OUT for good, and a report whose form is wrong can still be corrected
  out=$("$SO_LOCAL" verify "$SO_RUN" 2>&1 </dev/null) || signoff_stop run "$out"$'\n'"the run: $SO_RUN"
  base_sha=$(lc_base_sha "$SO_RUN" 2>/dev/null) || base_sha=''
  dest=$(dirname "$SO_REC")/$PROJ-$NAME_ARG.${SO_RUN##*/}.report.md
  res=$(python3 -I "$SIGNOFF" take --project "$PROJ" --repo "$REPO" --branch "$BR" --record "$SO_REC" --facts "$facts" --base-sha "$base_sha" --report "$dest" 2>&1 </dev/null) \
    || signoff_stop entry "$res"$'\n'"the run: $SO_RUN"
  verdict=$(jq -r .verdict <<<"$res"); dest=$(jq -r .report <<<"$res")
  echo "verdict: $verdict at ${SO_HEAD:0:12}"
  echo "report: $dest"
  signoff_close || rc=1
  if [ "$(jq -r .signoff <<<"$res")" = true ]; then
    signoff_state
    signoff_unsettled
    signoff_note "$SO_HEAD"
    if jq -e '.unclear != []' <<<"$res" >/dev/null; then
      echo "the report gives no clear answer on what qargi asks; --again asks another reviewer, else the finish asks the owner:"
      jq -r '.unclear[] | "  " + .' <<<"$res"
    fi
    exit "$rc"
  fi
  if [ "$verdict" = accept ]; then signoff_stop ci-definitions "$(jq -r '.problems[]' <<<"$res")"$'\n'"the report: $dest"; fi
  echo "no sign-off: read the report, fix what blocks, and review the new head: qargi feature review $NAME_ARG"
  exit 1
}

# returns only when a new review may be started
signoff_resume() {
  local rh how but=''
  SO_RUN=$(jq -r '.run // ""' "$SO_REC" 2>/dev/null) && rh=$(jq -r '.head // ""' "$SO_REC") && [ -n "$SO_RUN" ] || fail "$SO_REC cannot be read: remove it, close its run (qargi local list) and run this again"
  reg_load
  if ! reg_has "$SO_RUN" || [ -n "$(reg_get "$SO_RUN" cleaned)" ]; then
    if ! jq -e '.taken == true' "$SO_REC" >/dev/null; then echo "the open review $SO_RUN is closed already"; signoff_keep; fi
    rm -f -- "$SO_REC"; return 0
  fi
  if jq -e '.taken == true' "$SO_REC" >/dev/null; then signoff_close || exit 1; return 0; fi
  if [ ! -d "$SO_RUN" ]; then echo "the directory of the open review $SO_RUN is gone"; signoff_drop; return 0; fi
  if [ "$rh" != "$SO_HEAD" ]; then
    echo "the open review was of ${rh:0:12}, and $BR is at ${SO_HEAD:0:12} now: it is closed, and the new head gets its own"
    signoff_drop; return 0
  fi
  if [ -n "$AGAIN" ]; then echo "the open review $SO_RUN is dropped (--again)"; signoff_drop; return 0; fi
  if signoff_command_run; then
    how=$(python3 -I "$SIGNOFF" ended --run "$SO_RUN" </dev/null) || fail "how the reviewer of $SO_RUN ended could not be read"
    if jq -e '.text and (.ok | not)' <<<"$how" >/dev/null; then
      jq -e .failed <<<"$how" >/dev/null || but=', or no verdict that can be read'
      signoff_stop reviewer "the reviewer did not end well, so what it wrote is not taken in"$'\n'"qargi feature review $NAME_ARG --again keeps it and asks another reviewer, unless it says revise$but"$'\n'"the run: $SO_RUN"
    fi
  fi
  if signoff_has_report; then signoff_take; fi
  if signoff_command_run; then echo "the reviewer of $SO_RUN ended without a report; a new one is started"; signoff_drop; return 0; fi
  echo "the review of $BR at ${SO_HEAD:0:12} is still open and has no report that can be read"
  signoff_wait_lines
}

signoff_signal() {
  trap '' TERM INT HUP
  kill -TERM "$1" 2>/dev/null; wait "$1"
  echo "qargi: interrupted: no sign-off was written; the run is kept until the next call: $SO_RUN" >&2
  exit "$2"
}

signoff_start() {
  local task said check v out rc=0 i base pid
  local -a bargs=()
  task=$(mktemp "$DA_STATE/.signoff-task.XXXXXX") || fail "could not make a temporary file"
  SO_FILES+=("$task")
  v=$(verified "$BR")
  if [ "${v%% *}" = "$SO_HEAD" ]; then said="the whole suite at this head: ${v##* }"$'\n'"$(gates_line "$BR")"
  else said="the whole suite has not run at this head: it runs after your verdict"; fi
  for i in "${!JN[@]}"; do bargs+=(--member "feature/${JN[i]}:${JH[i]}"); done
  base=$(python3 -I "$SIGNOFF" base --repo "$REPO" --head "$SO_HEAD" </dev/null) || fail "where $BR parted from develop could not be read; nothing was made"
  python3 -I "$SIGNOFF" brief --project "$PROJ" --repo "$REPO" --head "$SO_HEAD" --base "$base" --branch "$BR" --commands="$TESTCMD $GATES" --verdicts="$said" ${bargs[@]+"${bargs[@]}"} > "$task" </dev/null \
    || fail "the brief of the review could not be written; nothing was made"
  [ -n "$SCRATCH" ] || { SCRATCH=${XDG_CACHE_HOME:-$HOME/.cache}/qargi-runs; mkdir -p "$SCRATCH"; }
  v=signoff-${NAME_ARG:0:32}
  # by its path: the PATH may hold no qargi, or another version
  printf -v check '%q review check ../out --lead' "$QARGI_TOOL/bin/qargi"
  out=$("$SO_LOCAL" prepare --repo "$REPO" --base "$BR" --slug "${v%-}" --scratch "$SCRATCH" --role review --profile advisor --task-file "$task" --done "$check" </dev/null) \
    || signoff_stop prepare "the lines above are from qargi local prepare; nothing is left open"
  SO_RUN=$(sed -n 's/^RUN=//p' <<<"$out" | head -1)
  [ -d "$SO_RUN" ] || fail "qargi local prepare named no run"
  python3 -I "$SIGNOFF" record "$SO_REC" --head "$SO_HEAD" --base "$base" --tree "$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$SO_HEAD^{tree}")" --run "$SO_RUN" \
    || fail "the record of the review could not be written: close its run with qargi local clean $SO_RUN --discard"
  if [ "$(sed -n 's/^BASE_SHA=//p' <<<"$out" | head -1)" != "$SO_HEAD" ]; then signoff_drop; signoff_stop head-moved "$BR moved while the run was prepared"; fi
  echo "review of $BR at ${SO_HEAD:0:12}: run $SO_RUN"
  signoff_command_run || signoff_wait_lines
  hold_begin "$NAME_ARG"
  # in the background, so that a signal to the verb reaches the reviewer at once
  "$SO_LOCAL" run "$SO_RUN" </dev/null & pid=$!
  trap 'signoff_signal "$pid" 143' TERM; trap 'signoff_signal "$pid" 130' INT; trap 'signoff_signal "$pid" 129' HUP
  wait "$pid" || rc=$?
  trap - TERM INT HUP
  hold_end
  [ "$rc" = 0 ] || signoff_stop reviewer "qargi local run ended with status $rc; the lines above say why"$'\n'"the run, kept to look at until the next call: $SO_RUN"
  signoff_has_report || signoff_stop report "the reviewer left no report"$'\n'"the run, kept to look at until the next call: $SO_RUN"
  [ "$(sha_of "$BR")" = "$SO_HEAD" ] || signoff_stop head-moved "$BR moved to $(sha_of "$BR" | cut -c1-12) while its review ran"$'\n'"the next call closes $SO_RUN and reviews the new head"
  signoff_take
}

feature_review() {
  local ST=''
  local -a SOA=()
  signoff_not_member
  [ -z "$SCRATCH" ] || [ -d "$SCRATCH" ] || usage_die "--scratch: no such directory $SCRATCH"
  marshal_gate "$NAME_ARG"
  SO_HEAD=$(sha_of "$BR"); [ -n "$SO_HEAD" ] || fail "no branch $BR (qargi feature start $NAME_ARG)"
  branch_exists develop || fail "no develop branch"
  SO_REC=$DA_STATE/history/signoff/$PROJ-$NAME_ARG.json
  pid_lock "${SO_REC%.json}.run" "review of $BR"
  [ ! -e "$SO_REC" ] || signoff_resume
  signoff_state
  # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
  if [ "$(jq -r .skipped <<<"$ST")" != 0 ]; then REFUSE_MORE=$(signoff_note "$SO_HEAD"); refuse signoff-history-damaged verb="feature review" branch="$BR" head="$SO_HEAD"; fi
  # with --again too: another review of a head that has a revise could only end in a revise or a dispute
  signoff_unsettled
  if jq -e '.revise != []' <<<"$ST" >/dev/null; then refuse signoff-revised verb="feature review" branch="$BR" head="$SO_HEAD"; fi
  if [ -z "$AGAIN" ]; then
    case $(jq -r .state <<<"$ST") in accept|covered) signoff_note "$SO_HEAD"; return 0;; esac
  fi
  # a head that finish would refuse needs a sync, which makes another head: the review would be wasted
  GIT_NO_REPLACE_OBJECTS=1 GIT_GRAFT_FILE=/dev/null g -c advice.graftFileDeprecated=false merge-base --is-ancestor "$(sha_of develop)" "$SO_HEAD" || refuse signoff-behind-develop verb="feature review" branch="$BR"
  signoff_start
}

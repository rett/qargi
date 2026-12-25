# shellcheck shell=bash
# The sign-off of a feature, sourced by feature.sh after gitflow.sh: `feature review NAME` (feature_review) and the lines on it that status, verify and the plan
# of finish print (signoff_note). lib/signoff.py makes the brief, checks the report and holds the only writer of the mark.
#
# The record of an open review is STATE/history/signoff/PROJECT-NAME.json {run, head, tree}, made by this verb alone, in the part of the state that no member may
# write. What the verb does next depends on it and on the run, so one command starts a review, takes it in, and goes on after a failure:
#   no record              a review is started, unless the head has a sign-off, needs none (a clean join) or has a review that says revise (then --again)
#   a run with a report    it is taken in
#   a run without one      a runtime that `local run` starts: the run is dropped and a new one started; any other: the task block is named again
#   a record of another head  the run is closed, its report kept as an ordinary review entry of its own commit, and a new review started
SIGNOFF=$(dirname "${BASH_SOURCE[0]}")/signoff.py
SO_LOCAL=$(dirname "${BASH_SOURCE[0]}")/local.sh
SO_REC='' SO_RUN='' SO_HEAD=''
SO_FILES=()

# signoff_args HEAD -> SOA: the arguments of signoff.py state and note for $BR at HEAD, a join's members and why it holds more than them included
signoff_args() {
  local i
  join_scan "$1"
  SOA=(--project "$PROJ" --repo "$REPO" --branch "$BR" --head "$1")
  for i in "${!JN[@]}"; do SOA+=(--member "feature/${JN[i]}:${JH[i]}"); done
  [ -z "$(join_other_what)" ] || SOA+=(--stray "it holds the work of a feature that is no member")
}
# signoff_note HEAD -> the lines on the sign-off of the head. Shown only: nothing is accepted or refused because of them, and they never fail a verb.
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
# signoff_stop WHY MORE -> the review left no sign-off: why (a word of the catalogue) and what to look at
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
signoff_stop() { REFUSE_MORE=$2; refuse signoff-not-taken verb="feature review" branch="$BR" head="$SO_HEAD" why="$1"; }
# signoff_drop -> closes the open run on purpose, whatever it holds, and forgets it
signoff_drop() {
  local out
  out=$("$SO_LOCAL" clean "$SO_RUN" --discard 2>&1 </dev/null) || fail "the open review $SO_RUN could not be closed, so no new one was started:"$'\n'"$out"
  rm -f -- "$SO_REC"
}
# signoff_close -> closes the run whose entry is written. A run that cannot be closed keeps its record, and the next call closes it.
signoff_close() {
  local out
  if out=$("$SO_LOCAL" clean "$SO_RUN" 2>&1 </dev/null); then rm -f -- "$SO_REC"; echo "closed the run $SO_RUN"; return 0; fi
  printf 'qargi: the entry is written, but its run is still open:\n%s\nqargi: clear that, then: qargi feature review %s\n' "$out" "$NAME_ARG" >&2
  return 1
}
signoff_has_report() { python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import reports; sys.exit(not reports.present(sys.argv[2]))' "$(dirname "$SIGNOFF")" "$SO_RUN/out"; }
signoff_command_run() { reg_load; reg_is "$SO_RUN" '.command_request == 1'; }
# signoff_wait_lines -> says how the open run goes on when qargi cannot start its runtime, and ends the verb with 4
signoff_wait_lines() {
  echo "the reviewer is a member of your own session: qargi cannot start it"
  echo "  1. hand it this task block, as qargi provider notes spawn --run $SO_RUN says: $SO_RUN/task.md"
  echo "  2. when it is done: qargi feature review $NAME_ARG"
  exit 4   # neither a sign-off nor a failure: it waits for the member
}

# signoff_take -> reads the report of the open run at the head it was made for, writes the entry, closes the run and ends the verb: 0 for a sign-off only
signoff_take() {
  local facts out res verdict dest rc=0 base_sha
  out=$("$SO_LOCAL" verify "$SO_RUN" 2>&1 </dev/null) || signoff_stop run "$out"$'\n'"the run: $SO_RUN"
  facts=$(mktemp "$DA_STATE/.signoff-facts.XXXXXX") || fail "could not make a temporary file"
  SO_FILES+=("$facts")
  out=$(QARGI_REVIEW_FACTS=$facts QARGI_SCOPE_WIDENED='[]' python3 -I "$(dirname "$SIGNOFF")/review_check.py" "$SO_RUN/out" --lead 2>&1 </dev/null) || signoff_stop report "$out"$'\n'"the run: $SO_RUN"
  [ -s "$facts" ] || signoff_stop report "qargi review check left no verdict of the report"$'\n'"the run: $SO_RUN"
  base_sha=$(lc_base_sha "$SO_RUN" 2>/dev/null) || base_sha=''
  dest=$(dirname "$SO_REC")/$PROJ-$NAME_ARG.${SO_RUN##*/}.report.md
  res=$(python3 -I "$SIGNOFF" take --project "$PROJ" --repo "$REPO" --branch "$BR" --record "$SO_REC" --facts "$facts" --base-sha "$base_sha" --report "$dest" 2>&1 </dev/null) \
    || signoff_stop entry "$res"$'\n'"the run: $SO_RUN"
  verdict=$(jq -r .verdict <<<"$res")
  echo "verdict: $verdict at ${SO_HEAD:0:12}"
  echo "report: $dest"
  signoff_close || rc=1
  if [ "$(jq -r .signoff <<<"$res")" = true ]; then
    signoff_note "$SO_HEAD"
    exit "$rc"
  fi
  if [ "$verdict" = accept ]; then signoff_stop ci-definitions "$(jq -r '.problems[]' <<<"$res")"$'\n'"the report: $dest"; fi
  echo "no sign-off: read the report, fix what blocks, and review the new head: qargi feature review $NAME_ARG"
  exit 1
}

# signoff_resume -> what an earlier call left open (SO_REC). Returns when a new review may be started; ends the verb when the open one is taken in or still waited for
signoff_resume() {
  local rh
  SO_RUN=$(jq -r '.run // ""' "$SO_REC" 2>/dev/null) && rh=$(jq -r '.head // ""' "$SO_REC") && [ -n "$SO_RUN" ] || fail "$SO_REC cannot be read: remove it, close its run (qargi local list) and run this again"
  reg_load
  if ! reg_has "$SO_RUN" || [ -n "$(reg_get "$SO_RUN" cleaned)" ]; then rm -f -- "$SO_REC"; return 0; fi
  if jq -e '.taken == true' "$SO_REC" >/dev/null; then signoff_close || exit 1; return 0; fi
  if [ ! -d "$SO_RUN" ]; then echo "the open review $SO_RUN is gone; a new one is started"; signoff_drop; return 0; fi
  if [ "$rh" != "$SO_HEAD" ]; then
    echo "the open review was of ${rh:0:12}, and $BR is at ${SO_HEAD:0:12} now: it is closed, and the new head gets its own"
    # what it says of its own commit stays in the history, as any report-only run's: an entry without the mark
    if signoff_has_report; then "$(dirname "$SIGNOFF")/review.sh" check "$SO_RUN/out" --lead </dev/null || true; fi
    signoff_drop; return 0
  fi
  if [ -n "$AGAIN" ]; then echo "the open review $SO_RUN is dropped (--again)"; signoff_drop; return 0; fi
  if signoff_has_report; then signoff_take; fi
  if signoff_command_run; then echo "the reviewer of $SO_RUN ended without a report; a new one is started"; signoff_drop; return 0; fi
  echo "the review of $BR at ${SO_HEAD:0:12} is still open and has no report"
  signoff_wait_lines
}

# signoff_start -> writes the brief, prepares the run at the head, runs it when the runtime can be started here, and takes it in
signoff_start() {
  local task said v out rc=0 i
  local -a bargs=()
  task=$(mktemp "$DA_STATE/.signoff-task.XXXXXX") || fail "could not make a temporary file"
  SO_FILES+=("$task")
  v=$(verified "$BR")
  if [ "${v%% *}" = "$SO_HEAD" ]; then said="the whole suite at this head: ${v##* }"$'\n'"$(gates_line "$BR")"
  else said="the whole suite has not run at this head: it runs after your verdict"; fi
  for i in "${!JN[@]}"; do bargs+=(--member "feature/${JN[i]}:${JH[i]}"); done
  python3 -I "$SIGNOFF" brief --repo "$REPO" --head "$SO_HEAD" --branch "$BR" --commands="$TESTCMD $GATES" --verdicts="$said" ${bargs[@]+"${bargs[@]}"} > "$task" </dev/null \
    || fail "the brief of the review could not be written; nothing was made"
  [ -n "$SCRATCH" ] || { SCRATCH=${XDG_CACHE_HOME:-$HOME/.cache}/qargi-runs; mkdir -p "$SCRATCH"; }
  v=signoff-${NAME_ARG:0:32}
  out=$("$SO_LOCAL" prepare --repo "$REPO" --base "$BR" --slug "${v%-}" --scratch "$SCRATCH" --role review --profile advisor --task-file "$task" --done 'qargi review check ../out --lead' </dev/null) \
    || signoff_stop prepare "the lines above are from qargi local prepare; nothing is left open"
  SO_RUN=$(sed -n 's/^RUN=//p' <<<"$out" | head -1)
  [ -d "$SO_RUN" ] || fail "qargi local prepare named no run"
  python3 -I "$SIGNOFF" record "$SO_REC" --head "$SO_HEAD" --tree "$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$SO_HEAD^{tree}")" --run "$SO_RUN" \
    || fail "the record of the review could not be written: close its run with qargi local clean $SO_RUN --discard"
  if [ "$(sed -n 's/^BASE_SHA=//p' <<<"$out" | head -1)" != "$SO_HEAD" ]; then signoff_drop; signoff_stop head-moved "$BR moved while the run was prepared"; fi
  echo "review of $BR at ${SO_HEAD:0:12}: run $SO_RUN"
  signoff_command_run || signoff_wait_lines
  hold_begin "$NAME_ARG"   # the lease is kept while the reviewer works
  "$SO_LOCAL" run "$SO_RUN" </dev/null || rc=$?
  hold_end
  [ "$rc" = 0 ] || signoff_stop reviewer "qargi local run ended with status $rc; the lines above say why"$'\n'"the run, kept to look at until the next call: $SO_RUN"
  signoff_has_report || signoff_stop report "the reviewer left no report"$'\n'"the run, kept to look at until the next call: $SO_RUN"
  [ "$(sha_of "$BR")" = "$SO_HEAD" ] || signoff_stop head-moved "$BR moved to $(sha_of "$BR" | cut -c1-12) while its review ran"$'\n'"the next call closes $SO_RUN and reviews the new head"
  signoff_take
}

feature_review() {
  local st
  local -a SOA=()
  signoff_not_member
  [ -z "$SCRATCH" ] || [ -d "$SCRATCH" ] || usage_die "--scratch: no such directory $SCRATCH"
  marshal_gate "$NAME_ARG"
  SO_HEAD=$(sha_of "$BR"); [ -n "$SO_HEAD" ] || fail "no branch $BR (qargi feature start $NAME_ARG)"
  branch_exists develop || fail "no develop branch"
  SO_REC=$DA_STATE/history/signoff/$PROJ-$NAME_ARG.json
  pid_lock "${SO_REC%.json}.run" "review of $BR"
  [ ! -e "$SO_REC" ] || signoff_resume
  signoff_args "$SO_HEAD"
  st=$(python3 -I "$SIGNOFF" state "${SOA[@]}" </dev/null) || fail "whether $BR has a sign-off could not be read, so no review was started"
  if [ -z "$AGAIN" ]; then
    case $(jq -r '.state' <<<"$st") in accept|covered) signoff_note "$SO_HEAD"; return 0;; esac
    if jq -e '.revise != []' <<<"$st" >/dev/null; then refuse signoff-revised verb="feature review" branch="$BR" head="$SO_HEAD"; fi
  fi
  # a head that finish would refuse needs a sync, and a sync makes another head: the review would be spent on one that cannot be merged
  GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$(sha_of develop)" "$SO_HEAD" || refuse signoff-behind-develop verb="feature review" branch="$BR"
  signoff_start
}

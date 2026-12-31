# shellcheck shell=bash
# shellcheck disable=SC2034,SC2154  # shares its variables with lib/feature.sh, which sources it after lib/gitflow.sh
# The finish of a lead that cannot write to origin (docs/flow/push-requests.md, The finish in two halves). FR: the project has the answer push_request.
DECOY='' FR='' FR_NEXT='' FR_KEY='' FR_DIR='' FR_LAND='' FR_KNOWN='' FR_STALE='' FR_WHY='' FR_MENDS='[]' FR_GIVEUP=now FRO=''

fr_load() {
  local lacks
  FR_KEY=feature-$NAME_ARG FR_DIR=$DA_STATE/push-requests/$PROJ
  [ "$(jq -r '.push_request != null' "$af")" = true ] || return 0
  FR=1
  lacks=$(jq -r '["mailbox", "project", "role"] - (.push_request | keys) | join(", ")' "$af" 2>/dev/null) || lacks='an object'
  [ -z "$lacks" ] || { REFUSE_MORE="push_request lacks: $lacks"; refuse push-request-unset; }
  FR_NEXT=$(jq -r '.push_request.next // empty' "$af"); FR_NEXT=${FR_NEXT:-$(jq -r .defaults.next "$QARGI_TOOL/lib/push-request.json")}
}

# fr_open -> is the record of this feature one of a finish in two halves
fr_open() {
  local s
  s=$(jq -r '.schema // 1 | tostring' "$(intent_file "$FR_KEY")" 2>/dev/null) || s=${FR:+damaged}
  case $s in 1|'') return 1;; 3) return 0;; esac
  REFUSE_MORE="$(intent_file "$FR_KEY"): its schema is $s"
  refuse finish-request-record
}

# fr_ask VERB [jq arguments that name more input] -> FRO, the answer of lib/finish_request.py
fr_ask() {
  local verb=$1 rc=0
  local -a f=()
  shift
  FRO=$(
    if [ -z "$DRY_RUN" ]; then
      { mkdir -p "$FR_DIR" && chmod 700 "$FR_DIR"; } || fail "could not make $FR_DIR"
      lock_open 8 "$FR_DIR/.lock"; flock 8 || fail "could not take the lock $FR_DIR/.lock; nothing was changed"; lock_ok 8 "$FR_DIR/.lock"
    fi
    jq -nc --arg repo "$REPO" --arg answers "$af" --arg dir "$FR_DIR" --arg journal "$DA_STATE/ref-journal.jsonl" --arg state "$DA_STATE" --arg home "$PROJ" \
      --arg name "$NAME_ARG" --argjson dry "$(fr_bool "$DRY_RUN")" "$@" '$ARGS.named' | python3 -I "$QARGI_TOOL/lib/finish_request.py" "$verb") || rc=$?
  [ "$rc" != 0 ] || return 0
  [ "$rc" = 10 ] || exit 1
  REFUSE_MORE=$(jq -r .more <<<"$FRO")
  mapfile -t f < <(jq -r '.fields | to_entries[] | "\(.key)=\(.value)"' <<<"$FRO")
  case $(jq -r .refuse <<<"$FRO") in
    finish-request-record)
      refuse finish-request-record;;
    finish-request-setting)
      refuse finish-request-setting "${f[@]}";;
    finish-request-base)
      refuse finish-request-base "${f[@]}";;
    develop-next-busy)
      refuse develop-next-busy "${f[@]}";;
    develop-next-unknown)
      refuse develop-next-unknown "${f[@]}";;
    develop-run-failed)
      refuse develop-run-failed "${f[@]}";;
    push-request-shape)
      refuse push-request-shape verb="feature finish" "${f[@]}";;
    push-request-open)
      refuse push-request-open "${f[@]}";;
    push-request-unclear)
      refuse push-request-unclear "${f[@]}";;
    push-request-unset)
      refuse push-request-unset;;
    push-request-mailbox)
      refuse push-request-mailbox;;
    push-request-record)
      refuse push-request-record;;
    *) fail "lib/finish_request.py refused with a code that has no text here: $REFUSE_MORE";;
  esac
}
fr_bool() { if [ -n "$1" ]; then echo true; else echo false; fi; }
fr_get() { jq -r "$1" <<<"$FRO"; }

# fr_plan HEAD DEVELOP
fr_plan() {
  fr_ask plan --arg head "$1" --arg develop "$2" --argjson fixes "$(fr_bool "$FIXES")"
  FR_KNOWN=$(fr_get .known) FR_STALE=$(fr_get .next) FR_WHY=$(fr_get .why) FR_MENDS=$(jq -c .mends <<<"$FRO")
}
fr_plan_lines() {
  echo "push: none from here; the merge goes on $FR_NEXT and a request asks the program outside to push it (push_request; branches.push_develop is not read). develop here moves when an answer says that origin holds the merge"
  [ -z "$FR_STALE" ] || echo "  $FR_NEXT stands at ${FR_STALE:0:12} ($FR_WHY): it is removed first"
  [ "$FR_MENDS" = '[]' ] || echo "  is said to mend develop (--fixes-develop), whose run failed at $(jq -r 'map(.[0:12]) | join(", ")' <<<"$FR_MENDS")"
}

# fr_move OLD NEW VERB: the branch of the waiting merge; empty for none
fr_move() {
  if [ -n "$2" ]; then need_free "$FR_NEXT"; g update-ref "refs/heads/$FR_NEXT" "$2" "$1"; else g update-ref -d "refs/heads/$FR_NEXT" "$1"; fi \
    || fail "$FR_NEXT is not at ${1:-nothing} any more; run qargi feature finish $NAME_ARG again"
  fr_line "$1" "$2" "$3"
}
# fr_line OLD NEW VERB -> the line of such a move, unless the journal has it: a run may end between the two
fr_line() {
  local last
  fr_ask line; last=$(fr_get .new)
  case $last in *[!0]*) ;; *) last='';; esac
  [ "$last" = "$2" ] || journal_ref "$REPO" "refs/heads/$FR_NEXT" "$1" "$2" "$3"
}

# fr_shown TOKEN: keep which conditions fail in every plan that was shown with this token. The token does not cover them, and words cover no other: fr_covered TOKEN gives those that still fail
fr_shown() {
  local kept=$FR_DIR/shown-$NAME_ARG rows
  rows=$(auto_rows failing)
  [ "$(head -n 1 "$kept" 2>/dev/null)" != "$1" ] || rows=$(fr_covered "$1")
  printf '%s\n%s\n' "$1" "$rows" > "$kept.tmp" && mv -f "$kept.tmp" "$kept" || fail "could not write $kept; nothing was changed"
}
fr_covered() {
  local kept=$FR_DIR/shown-$NAME_ARG
  [ "$(head -n 1 "$kept" 2>/dev/null)" = "$1" ] || return 0
  auto_rows failing | grep -xF -f <(tail -n +2 "$kept")
  return 0
}

# fr_write HEAD DEVELOP CTX. pushed and refs are for a qargi that does not know this record: it asks origin, finds neither value of develop, and stops instead of removing the record
fr_write() {
  local raw was="$FR_STALE $FR_MENDS"
  mkdir -p "$FR_DIR" && chmod 700 "$FR_DIR" || fail "could not make $FR_DIR"
  lock_open 6 "$FR_DIR/.begin"; flock 6 || fail "could not take the lock $FR_DIR/.begin; nothing was changed"; lock_ok 6 "$FR_DIR/.begin"
  fr_plan "$1" "$2"
  [ "$FR_STALE $FR_MENDS" = "$was" ] || refuse plan-stale moved=request
  [ -z "$FR_STALE" ] || fr_move "$FR_STALE" '' feature:finish-next-gone
  raw=$(GIT_NO_REPLACE_OBJECTS=1 g cat-file commit "$MERGED" | base64 -w 0) && [ -n "$raw" ] || fail "the merge ${MERGED:0:12} could not be read: nothing was changed"
  intent_write "$FR_KEY" "$(jq -nc --arg name "$NAME_ARG" --arg project "$PROJ" --arg d0 "$2" --arg m "$MERGED" --arg h "$1" --arg raw "$raw" --argjson suite "$FINISH_RECORD" --argjson mends "$FR_MENDS" --argjson ctx "$3" \
    '{schema:3, verb:"feature:finish", mode:"request", phase:"made", project:$project, name:$name, pushed:true, old:$d0, merge:$m, head:$h, raw:$raw, nonce:"", decoy:"", suite:$suite, mends:$mends,
      refs:[{ref:"refs/heads/develop", local_old:$d0, origin_old:"a finish that waits for a program outside", new:"", receipt:{state:"unknown"}}], ctx:$ctx, done:[]}')"
  rm -f "$FR_DIR/shown-$NAME_ARG"
  exec 6>&-
}

fr_place() {
  local at want=${DECOY:-$MERGED} by=feature:finish-next
  [ -z "$DECOY" ] || by=feature:finish-next-closing
  at=$(sha_of "$FR_NEXT")
  if [ -z "$at" ] || { [ "$at" = "$MERGED" ] && [ "$at" != "$want" ]; }; then fr_move "$at" "$want" "$by"
  elif [ "$at" = "$want" ]; then fr_line '' "$want" "$by"
  else REFUSE_MORE="$FR_NEXT stands at $at; the finish of $NAME_ARG put $want there"; refuse develop-next-unknown commit="${at:0:12}"; fi
  [ "$(intent_get "$FR_KEY" .phase)" != made ] || intent_update "$FR_KEY" '.phase = "placed"'
}

fr_kept() {
  echo "qargi: the merge ${MERGED:0:12} is kept and was not requested. When the cause above is gone, qargi feature finish $NAME_ARG goes on; $(if [ "$FR_GIVEUP" = no ]; then
    echo "it cannot be given up, as origin may hold it: a person who looks there ends it with --origin-has or --origin-lacks"; else echo "--give-up gives it up"; fi)" >&2
}
fr_send() {
  local out rc=0 m
  local -a args=(develop "$NAME_ARG" --project "$PROJ" --commit "$MERGED")
  for m in $(jq -r '.[]?.head | select(. != "")' <<<"${JMEMB:-[]}"); do args+=(--member "$m"); done
  [ -z "$ASSUME_UNREACHABLE" ] || args+=(--assume-unreachable-ok)
  out=$(QARGI_FINISH_SENDS=$MERGED "$QARGI_TOOL/lib/push_request.sh" "${args[@]}") || rc=$?
  if [ "$rc" != 0 ]; then
    fr_kept
    exit "$rc"
  fi
  printf '%s\n' "$out" | sed '/^next: /d'
  intent_update "$FR_KEY" '.phase = "sent" | .nonce = $n' --arg n "$(sed -n 's/^request \([0-9a-f]*\) .*/\1/p' <<<"$out")"
}
# fr_notes -> what a session should know: the finishes that wait and a failed run of develop
fr_notes() {
  jq -e '.push_request != null' "$af" >/dev/null || compgen -G "$DA_STATE/finish-intent/$PROJ-feature-*.json" >/dev/null || return 0
  ( fr_load; DRY_RUN=1; fr_ask notes && fr_get '.lines[]' ) || echo "qargi: note: which finishes wait for origin could not be read (above)" >&2
}
fr_waits() {
  echo "the finish of $NAME_ARG waits for origin: develop here is at ${d0:0:12} until an answer says that origin holds the merge ${MERGED:0:12}"
  echo "next: qargi feature finish $NAME_ARG reads the answer and goes on"
}

# fr_gate -> the gate of the first half once more, before a request that was never sent or has to be made anew. The owner's words stand for the failed conditions they were given for, letter for letter.
# A line that does not say all of what fails covers no later request: a condition that could not be checked, and other lines that the suite did not run
fr_gate() {
  local rows open tok asked fixes=false
  [ "$FR_MENDS" = '[]' ] || fixes=true
  open_run_gate "$NAME_ARG"; join_finish_gate "$h"; task_check_gate "feature finish" "$d0" "$h" "$BR"
  [ -z "$DRY_RUN" ] || g rev-parse -q --verify "$MERGED^{commit}" >/dev/null 2>&1 \
    || fail "the merge ${MERGED:0:12} is not in this workspace, so a dry run cannot check it: qargi feature finish $NAME_ARG makes the same commit again from the record, checks it and goes on"
  finish_tree_gate "$MERGED" "$h"
  fr_ask plan --arg head "$h" --arg develop "$d0" --argjson fixes "$fixes" --arg merge "$MERGED"; FR_KNOWN=$(fr_get .known)
  auto_conditions "$h" "$d0"
  rows=$(auto_rows failing) slabel=''
  asked=$(intent_get "$FR_KEY" '.ctx.facts.asked // ""' | grep -vE '^  (unchecked:|[a-z]+: (missing|needs words): this condition cannot be checked )')
  case ,$AC_WORDS, in *,skips,*)
    slabel=$(skips_digest <<<"$FINISH_RECORD"); [ "$slabel" = "$(intent_get "$FR_KEY" '.ctx.facts.skips // ""')" ] || asked=$(grep -v '^  skips: ' <<<"$asked");; esac
  open=$(grep -vxF -f <(printf '%s\n' "$asked") <<<"$rows") || [ $? = 1 ] || fail "the conditions could not be compared with those of the owner's words; nothing was sent"
  [ -n "$rows" ] || [ "$AC_UNMET" = none ] || fail "the conditions that fail could not be listed; nothing was sent"
  if [ -z "$open" ]; then [ -z "$PLAN_ARG$APPROVED" ] || echo "note: this finish was allowed when it began; --plan and --approved are not read" >&2; return 0; fi
  REFUSE_MORE="since this finish began:"$'\n'"$rows"
  if [ -z "$AC_SIGNED" ] && [ -z "$NOREVIEW" ]; then refuse finish-needs-review branch="$BR" head="${h:0:12}"; fi
  [ -z "$AC_SIGNED" ] || NOREVIEW=''
  tok=$(printf '%s\n' "$PROJ" "$MERGED" "$rows" "$slabel" | plan_token --basis "project:name merge:sha $(sed 's/.*/condition:name/' <<<"$rows" | paste -sd' ') skips:sha" --verb "feature finish" --target "$PROJ:$NAME_ARG")
  if [ -z "$PLAN_ARG" ] || [ -n "$DRY_RUN" ]; then
    echo "what a yes covers: the request to push the merge ${MERGED:0:12} of $BR into develop${NOREVIEW:+, without a review,} although:"$'\n'"$rows"
    echo "plan token: $tok   (apply with: qargi feature finish $NAME_ARG${NOREVIEW:+ --without-review} --plan $tok --approved \"...\")"
    refuse finish-needs-words branch="$BR" conditions="$AC_UNMET"
  fi
  need_plan "$tok"
  [ -n "$APPROVED" ] || refuse finish-needs-words branch="$BR" conditions="$AC_UNMET"
  audit_log "feature:finish-begin" "$PROJ $NAME_ARG $(auto_facts "$MERGED" "$d0"), $(auto_said "$NOREVIEW")"
  intent_update "$FR_KEY" '.ctx.facts += {words: true, unmet: $u, asked: $a, without_review: $n, skips: $s, run: $r, review: $e}' --arg u "$AC_UNMET" --arg a "$rows" \
    --argjson n "$(fr_bool "$NOREVIEW")" --arg s "$slabel" --arg r "$AC_RUN" --arg e "$AC_ENTRY"
}

fr_resume() {
  local f phase is x said drop
  f=$(intent_file "$FR_KEY") drop=$(intent_get "$FR_KEY" '.dropping // ""')
  d0=$(jq -r .old "$f") MERGED=$(jq -r .merge "$f") h=$(jq -r .head "$f") phase=$(jq -r .phase "$f") DECOY=$(jq -r .decoy "$f") FR_MENDS=$(jq -c .mends "$f")
  KEEP=$(jq -r .ctx.keep "$f") k=$(jq -r .ctx.k "$f") JMEMB=$(jq -c '.ctx.members // empty' "$f") WTS=$(jq -c '.ctx.worktrees // {}' "$f")
  rd0='' pushd='' rdel='' PDEST='' PFP='' pushwhy='the program outside pushes it'
  echo "finish of $NAME_ARG in $PROJ: the merge ${MERGED:0:12} of ${h:0:12} into develop ($phase${DECOY:+, given up})"
  if [ "$phase" = landed ]; then
    [ -z "$DRY_RUN" ] || { echo "develop here holds it; steps already done: $(jq -r '.done | join(", ")' "$f")"; exit 0; }
    fr_land
  fi
  for x in $(jq -r '.[]?.name' <<<"${JMEMB:-[]}"); do [ -n "$DRY_RUN" ] || marshal_gate "$x"; done
  if [ -z "$DRY_RUN" ] && ! g cat-file -e "$MERGED^{commit}" 2>/dev/null; then
    fr_ask make --arg raw "$(jq -r .raw "$f")"
    [ "$(fr_get .commit)" = "$MERGED" ] || { REFUSE_MORE="the kept bytes of the merge make $(fr_get .commit), not $MERGED"; refuse finish-request-record; }
  fi
  if g merge-base --is-ancestor "$MERGED" refs/remotes/origin/develop 2>/dev/null; then
    echo "refs/remotes/origin/develop holds the merge"
    [ -n "$DRY_RUN" ] || fr_land
    exit 0
  fi
  fr_ask verdict --arg merge "$MERGED" --argjson closing "$(fr_bool "$DECOY")" --argjson sent "$([ "$phase" = sent ] && echo true || echo false)"
  said=$FRO is=$(fr_get .is) FR_GIVEUP=$(fr_get .giveup)
  fr_get '.lines[]'
  [ "$FR_GIVEUP" = now ] || drop=''
  case $is in none|anew) [ -n "$GIVEUP$ENDED$drop$DECOY" ] || ( fr_gate ) || { x=$?; fr_kept; exit "$x"; };;
    *) [ -z "$PLAN_ARG$APPROVED" ] || [ -n "$ENDED" ] || echo "note: this finish was allowed when it began; --plan and --approved are not read" >&2;; esac
  if [ -n "$DRY_RUN" ]; then echo "here: $(case $is in land) echo "develop goes forward to the merge, and the finish is completed";; drop) echo "the merge is dropped";; *) echo "nothing moves in develop";; esac)"; exit 0; fi
  [ -z "$ENDED" ] || fr_end "$is" "$said"
  case $is in
    land) fr_land;;
    drop) fr_drop "${drop:-$(jq -r .word <<<"$said")}";;
    look) [ -z "$GIVEUP" ] || echo "note: it cannot be given up, as origin may hold the merge" >&2; exit 4;;
  esac
  [ -z "$drop" ] || fr_drop "$drop"
  [ -z "$GIVEUP" ] || fr_give_up
  # a workspace that was made anew may lack the branch
  if [ "$is" != stuck ]; then fr_place; fi
  case $is in none|anew) hold_begin "$NAME_ARG"; fr_send; hold_end; fr_waits; exit 0;; esac
  [ "$(intent_get "$FR_KEY" .phase)" = sent ] || intent_update "$FR_KEY" '.phase = "sent" | .nonce = $n' --arg n "$(jq -r .nonce <<<"$said")"
  exit "$(jq -r .exit <<<"$said")"
}

# fr_end IS SAID: --origin-has, --origin-lacks
fr_end() {
  local tok
  case $1 in
    land) echo "note: --origin-$ENDED is not needed: the answers say that origin holds the merge" >&2; return 0;;
    none) fail "the merge was never requested, so there is nothing to look at: qargi feature finish $NAME_ARG goes on, --give-up drops it; nothing was changed";;
  esac
  tok=$( { printf '%s\n%s\n%s\n' "$PROJ" "$MERGED" "$ENDED"; jq -c '[.is, .word, .nonce, .lines]' <<<"$2"; } | plan_token --basis "project:name merge:sha origin:label answer:name" --verb "feature finish" --target "$PROJ:$NAME_ARG")
  echo "a person looked at origin's develop: it $([ "$ENDED" = has ] && echo "holds ${MERGED:0:12}; the finish is completed here" || echo "does not hold ${MERGED:0:12} and will not; the merge is dropped")"
  if [ -z "$PLAN_ARG$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi feature finish $NAME_ARG --origin-$ENDED --plan $tok --approved \"...\")"; exit 0; fi
  need_plan "$tok"
  [ -n "$APPROVED" ] || fail "--origin-$ENDED needs --approved with the words of the person who looked at origin; nothing was changed"
  audit_log "feature:finish-looked" "$PROJ $NAME_ARG merge $MERGED origin-$ENDED"
  fr_ask end --arg merge "$MERGED" --arg ended "$ENDED"
  if [ "$ENDED" = has ]; then fr_land; else fr_drop origin-lacks; fi
}

# fr_give_up: a request that is open outside is closed only by a final answer, which it gets when the branch stands elsewhere and it goes out once more
fr_give_up() {
  case $FR_GIVEUP in
    now) fr_drop given-up;;
    no) fail "this finish cannot be given up now, as origin may hold the merge: see the line next above, or end it with --origin-has or --origin-lacks once a person has looked there; nothing was changed";;
  esac
  if [ -z "$DECOY" ]; then
    fr_place
    fr_ask again --arg raw "$(intent_get "$FR_KEY" .raw)"
    DECOY=$(fr_get .commit)
    intent_update "$FR_KEY" '.decoy = $d' --arg d "$DECOY"
  fi
  fr_place
  fr_send
  echo "given up: qargi feature finish $NAME_ARG drops the merge once the answer to the old request says that it is closed (tip-moved), and lands it if origin took it before"
  exit 3
}

fr_leave() {
  local at; at=$(sha_of "$FR_NEXT")
  case $at in
    '') fr_line "${DECOY:-$MERGED}" '' feature:finish-next-gone;;
    "$MERGED"|"${DECOY:-$MERGED}") fr_move "$at" '' feature:finish-next-gone;;
    *) echo "note: $FR_NEXT is at ${at:0:12}, where this finish did not put it: it is left alone" >&2;;
  esac
}

fr_drop() { # WORD
  intent_update "$FR_KEY" '.dropping = $w' --arg w "$1"
  fr_ask close --arg merge "$MERGED" --arg word "$1" --argjson commits "$(jq -nc --arg m "$MERGED" --arg d "$DECOY" '[$m, $d] | map(select(. != ""))')"
  fr_leave
  merge_forget "$k"
  APPROVED=''; audit_log "feature:finish-dropped" "$PROJ $NAME_ARG merge $MERGED head $h ($1)"
  intent_clear "$FR_KEY"
  echo "dropped the merge ${MERGED:0:12} of feature/$NAME_ARG ($1): develop here was not moved, and $(if branch_exists "$BR"; then echo "the branch, its review and its whole-suite pass are as they were"; else echo "there is no $BR here; its head was ${h:0:12}"; fi)"
  case $1 in given-up|origin-lacks) exit 0;; esac
  exit 1
}

fr_land() {
  local cur
  if ! intent_marked "$FR_KEY" refs; then
    cur=$(sha_of develop)
    if [ "$cur" != "$d0" ] && [ "$cur" != "$MERGED" ]; then
      if [ -n "$cur" ] && GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$MERGED" "$cur"; then
        echo "note: develop here is at ${cur:0:12} and holds the merge already" >&2
        intent_mark "$FR_KEY" refs; intent_update "$FR_KEY" '.phase = "landed"'
      else
        REFUSE_MORE="develop here is at ${cur:-nothing}, the merge ${MERGED:0:12} was made on ${d0:0:12}; the commits that origin lacks:"$'\n'"$(g log --format='    %h %s' "$MERGED..${cur:-$MERGED}" | head -n 20)"
        refuse develop-next-moved branch="$BR"
      fi
    fi
    need_free develop
  fi
  [ -n "$KEEP" ] || [ -n "$(wt_of "$BR")" ] || need_free "$BR"
  # the pass that the merge went out with, not the record as it is now: a later run of the branch, or other tests, change nothing about a merge that origin holds
  FINISH_RECORD=$(intent_get "$FR_KEY" '.suite | tojson')
  [ "$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$MERGED^{tree}")" = "$(jq -r .tree <<<"$FINISH_RECORD")" ] || { REFUSE_MORE="the merge $MERGED does not have the tree of the whole-suite pass in the record"; refuse finish-request-record; }
  RESUMING=1 APPROVED='' FR_LAND=1
  hold_begin "$NAME_ARG"
  feature_finish_tail
  [ "$FR_MENDS" = '[]' ] || echo "tell the owner: feature/$NAME_ARG is said to mend develop, whose run failed at $(jq -r 'map(.[0:12]) | join(", ")' <<<"$FR_MENDS"). The run of ${MERGED:0:12} shows whether it does"
  exit 0
}

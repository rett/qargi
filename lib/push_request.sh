#!/usr/bin/env bash
# shellcheck disable=SC2034,SC2154  # QARGI_VERB, REFUSE_MORE and ASSUME_UNREACHABLE are read by lib.sh and gitflow.sh, which set REPO, PROJ and af
# The push requests of a lead that cannot write to origin (docs/flow/push-requests.md; the form is lib/push-request.json, the work lib/push_request.py).
# answer exits 0 done, 1 refused, 3 not settled, 4 a person has to look.
. "$(dirname "$0")/lib.sh"

verb=${1:-}; shift || true
USAGE="usage: qargi push-request feature|develop NAME [--commit SHA] [--old SHA|none] [--review FILE] | answer [BRANCH] | looked BRANCH --plan T --approved WORDS [--project P]"
PROJ='' NAME_ARG='' COMMIT='' OLD='' REVIEW='' PLAN_ARG='' APPROVED='' ASSUME_UNREACHABLE='' MEMBERS=()
while [ $# -gt 0 ]; do
  case $1 in
    --project) need_val "$1" $#; PROJ=$2; shift 2;;
    --commit) need_val "$1" $#; COMMIT=$2; shift 2;;
    --old) need_val "$1" $#; OLD=$2; shift 2;;
    --member) need_val "$1" $#; MEMBERS+=("$2"); shift 2;;
    --review) need_val "$1" $#; REVIEW=$2; shift 2;;
    --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
    --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    --assume-unreachable-ok) ASSUME_UNREACHABLE=1; shift;;
    -*) usage_die "unknown option $1";;
    *) [ -z "$NAME_ARG" ] || usage_die "$USAGE"; NAME_ARG=$1; shift;;
  esac
done
export PLAN_ARG
case $verb in feature|develop|answer|looked) ;; *) usage_die "$USAGE";; esac
[[ -z $COMMIT || $COMMIT =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] || usage_die "--commit takes the id of a commit in full"
case $verb in
  feature|develop)
    [[ $NAME_ARG =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || usage_die "$verb takes the name of a feature (without feature/)"
    [[ -z $OLD || $OLD =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] || { [ "$OLD" = none ] && [ "$verb" = feature ]; } || usage_die "--old takes the commit that origin has, in full$([ "$verb" = develop ] || echo ', or none')"
    [ "$verb" = develop ] || [ "${#MEMBERS[@]}" = 0 ] || usage_die "--member belongs to push-request develop"
    [ -z "$PLAN_ARG$APPROVED" ] || usage_die "--plan and --approved belong to push-request looked";;
  *)
    [ -z "$OLD$REVIEW$ASSUME_UNREACHABLE" ] && [ "${#MEMBERS[@]}" = 0 ] || usage_die "--old, --member, --review and --assume-unreachable-ok belong to push-request feature and develop"
    [ "$verb" = looked ] || [ -z "$PLAN_ARG$APPROVED" ] || usage_die "--plan and --approved belong to push-request looked"
    [ "$verb" = answer ] || [ -n "$NAME_ARG" ] || usage_die "looked takes the branch: feature/NAME or develop";;
esac
QARGI_VERB="push-request $verb"
. "$(dirname "$0")/gitflow.sh"
lead_apply "push-request $verb"
project_load "push-request $verb"
[ -z "$REVIEW" ] || REVIEW=$(readlink -m -- "$REVIEW")
lacks=$(jq -r '["mailbox", "project", "role"] - (.push_request // {} | keys) | join(", ")' "$af" 2>/dev/null) || lacks='an object'
[ -z "$lacks" ] || { REFUSE_MORE="push_request lacks: $lacks"; refuse push-request-unset; }
DIR=$DA_STATE/push-requests/$PROJ
mkdir -p "$DIR" && chmod 700 "$DIR" || fail "could not make $DIR"

# ask VERB [PLAN] -> OUT; a refusal ends this verb
ask() {
  local rc=0 code
  local -a f=()
  OUT=$(jq -nc --arg repo "$REPO" --arg answers "$af" --arg dir "$DIR" --arg journal "$DA_STATE/ref-journal.jsonl" --arg name "$NAME_ARG" --arg commit "$COMMIT" \
      --arg old "$OLD" --arg review "$REVIEW" --argjson plan "${2:-null}" \
      '{repo:$repo, answers:$answers, dir:$dir, journal:$journal, name:$name, branch_asked:$name, commit:$commit, old:$old, review:$review, plan:$plan, members:$ARGS.positional}' \
      --args ${MEMBERS[@]+"${MEMBERS[@]}"} | python3 -I "$QARGI_TOOL/lib/push_request.py" "$1") || rc=$?
  [ "$rc" != 0 ] || return 0
  [ "$rc" = 10 ] || exit 1
  code=$(jq -r .refuse <<<"$OUT"); REFUSE_MORE=$(jq -r .more <<<"$OUT")
  mapfile -t f < <(jq -r '.fields | to_entries[] | "\(.key)=\(.value)"' <<<"$OUT")
  case $code in
    push-request-shape)
      refuse push-request-shape verb="push-request $verb" "${f[@]}";;
    push-request-open)
      refuse push-request-open "${f[@]}";;
    push-request-unclear)
      refuse push-request-unclear "${f[@]}";;
    push-request-branch)
      refuse push-request-branch "${f[@]}";;
    push-request-unset)
      refuse push-request-unset;;
    push-request-mailbox)
      refuse push-request-mailbox;;
    push-request-record)
      refuse push-request-record;;
    push-request-no-finish)
      refuse push-request-no-finish;;
    push-request-final)
      refuse push-request-final "${f[@]}";;
    draft-not-mergeable)
      refuse draft-not-mergeable verb="push-request $verb" "${f[@]}";;
    push-request-none)
      refuse push-request-none;;
    *) fail "lib/push_request.py refused with $code, which has no text here";;
  esac
}

# suite_gate HEAD -> refuses unless feature finish would take the whole-suite record of the feature at HEAD
suite_gate() {
  local head=$1 f record='' why=''
  gates_load feature; suite_env_load refuse
  f=$(rec "feature/$NAME_ARG")
  record=$(jq -cse --arg h "$head" --arg c "$TESTCMD" --arg e "${SUITE_ENV_ID:-}" --arg t "$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$head^{tree}")" '
    select(length == 1) | .[0] | select(type == "object" and .result == "pass" and .sha == $h and .command == $c and $c != "" and (.environment.id // "") == $e and .tree == $t)' "$f" 2>/dev/null) || record=''
  if [ -z "$record" ]; then why="$f holds no pass at $head of the current tests and environment"
  elif ! remote_record_ok "$record"; then why="the run was on another host ($RR_HOST): $RR_WHY"; fi
  [ -n "$why" ] || return 0
  REFUSE_MORE=$why
  refuse push-request-suite branch="feature/$NAME_ARG" head="${head:0:12}"
}

# review_check: from here on REVIEW is a copy, so that the text that was scanned is the text that is sent
review_check() {
  local out rc=0
  REVIEW_DIR=$(mktemp -d "${TMPDIR:-/tmp}/qargi-review.XXXXXX") || fail "no temporary directory could be made; nothing was sent"
  trap 'on_exit; rm -rf -- "$REVIEW_DIR"' EXIT
  head -c "$(($(jq -r .review_max "$QARGI_TOOL/lib/push-request.json") + 1))" -- "$REVIEW" > "$REVIEW_DIR/review.md" \
    || { REFUSE_MORE="$REVIEW cannot be read"; refuse push-request-shape verb="push-request $verb" cause=review; }
  out=$(cd "$REPO" && python3 -I "$QARGI_TOOL/lib/secret_scan.py" --project "$PROJ" --tree "$REVIEW_DIR" 2>&1 </dev/null) || rc=$?
  out=$(printf '%s\n' "$out" | grep -E '^secret-scan[ :]' | tail -n 1)
  if [ "$rc" != 0 ] || [[ $out != "secret-scan pass "* ]]; then
    REFUSE_MORE="the text of --review: ${out:-the secret scan exited $rc and printed no verdict line}"
    refuse push-request-shape verb="push-request $verb" cause=review
  fi
  REVIEW=$REVIEW_DIR/review.md
}

# journal_moves: enter every move of the request branch that the ref journal lacks, also one that an earlier call made and died after
journal_moves() {
  local ref before commit by
  ask journal
  while IFS=$'\t' read -r ref before commit by; do
    [ -n "$ref" ] || continue
    journal_ref "$REPO" "$ref" "${before#-}" "$commit" "$by"
  done < <(jq -r '.moves[] | [.ref, (if .before == "" then "-" else .before end), .commit, .verb] | join("\t")' <<<"$OUT")
  ask journaled
}

lock_open 8 "$DIR/.lock"; flock 8 || fail "could not take the lock $DIR/.lock; nothing was sent"; lock_ok 8 "$DIR/.lock"
journal_moves
case $verb in
  feature|develop)
    # a finished feature has no lease to ask for
    ! branch_exists "feature/$NAME_ARG" || marshal_gate "$NAME_ARG"
    ask "$verb"; plan=$OUT
    f=$(intent_file "feature-$NAME_ARG")
    if [ "$verb" = develop ] && [ -e "$f" ] && [ "$(jq -r .sent <<<"$plan")" = 0 ] && [ "${QARGI_FINISH_SENDS:-}" != "$(jq -r .new <<<"$plan")" ]; then
      REFUSE_MORE="a finish of feature/$NAME_ARG waits with this merge, and the review and the owner's rules are asked again before a new request for it"
      refuse push-request-no-finish
    fi
    if [ "$(jq -r .again <<<"$plan")" = true ]; then
      [ -z "$OLD$REVIEW" ] && [ "${#MEMBERS[@]}" = 0 ] || echo "note: the kept request is sent as it was made; --old, --member and --review are not read" >&2
      [ "$(jq -r .at <<<"$plan")" = "$(jq -r .new <<<"$plan")" ] || echo "note: the branch that the program collects does not stand at this commit now: this only fetches the answer to a request that it has read" >&2
    else
      head=$(jq -r .head <<<"$plan") new=$(jq -r .new <<<"$plan")
      draft_gate "$head" "$(jq -r .dev <<<"$plan")" "push-request $verb" "feature/$NAME_ARG"
      trailer_load
      # every commit that origin lacks, also one that a long-lived branch here holds already
      mapfile -t TRAILER_NOT < <(jq -r '.base, .dev' <<<"$plan")
      trailer_gate "push-request $verb" "$(jq -r .branch <<<"$plan")" "$new" "Reword them on feature/$NAME_ARG, verify the new head and request it; one that a long-lived branch here holds is for the owner to settle"
      suite_gate "$head"
      [ -z "$REVIEW" ] || review_check
      secret_scan_check push-secret-scan "push-request $verb" "no request was written" "$(jq -r '"\(.branch)=\(.base)..\(.new)"' <<<"$plan")"
    fi
    ask write "$plan"
    rb=$(jq -r '.push_request.branch // empty' "$af"); rb=${rb:-$(jq -r .defaults.branch "$QARGI_TOOL/lib/push-request.json")}
    IFS=$'\t' read -r commit nonce branch old new sent < <(jq -r '[.commit, .nonce, .branch, .old, .new, .sent] | map(tostring) | join("\t")' <<<"$OUT")
    journal_moves
    audit_log "push-request:$verb" "$PROJ $branch $old..$new nonce $nonce sent $sent"
    if [ "$sent" = 1 ]; then echo "requested: $branch from $old to $new"; else echo "requested again, the same bytes: $branch at $new (sent $sent times)"; fi
    echo "request $nonce on $rb at $commit"
    echo "next: qargi push-request answer $branch (nothing was pushed here; the answer comes as a file)";;
  answer)
    ask answer
    jq -r .text <<<"$OUT"
    exit "$(jq -r .exit <<<"$OUT")";;
  looked)
    ask look; looked=$OUT
    tok=$(jq -r --arg p "$PROJ" '$p, .request, .branch, .new, (.files | join(" "))' <<<"$looked" \
          | plan_token --basis "project:name request:name branch:ref commit:sha answers:name" --verb "push-request looked" --target "$PROJ:$NAME_ARG")
    jq -r '"what a person looked at: whether origin holds \(.new) at \(.branch), and why these answers came", .said[]' <<<"$looked"
    if [ -z "$PLAN_ARG$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi push-request looked $NAME_ARG${COMMIT:+ --commit $COMMIT} --plan $tok --approved \"...\")"; exit 0; fi
    need_plan "$tok"
    [ -n "$APPROVED" ] || fail "push-request looked needs --approved with the words of the person who looked at origin; nothing was changed"
    ask looked "$looked"
    audit_log "push-request:looked" "$PROJ $(jq -r '"\(.branch) \(.new) request \(.request)"' <<<"$OUT")"
    echo "noted: a person looked. The same request may be sent again now";;
esac

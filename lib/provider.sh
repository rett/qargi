#!/usr/bin/env bash
# qargi provider accept: record that you accept a provider surface that has no read-only barrier, and qargi provider enable|disable PROJECT
# --runtime NAME: allow or stop an extra runtime for a project (lib/provider.py runs this for the two verbs; the other provider verbs are Python).
#
#   provider.sh enable|disable PROJECT --runtime NAME [--asked "<your words>"]                      plan: what the runtime is, what it reads, what it needs, a token
#   provider.sh enable|disable PROJECT --runtime NAME [--asked W] --plan TOKEN --approved "<the owner's go-ahead>"
#
# Applied, an enable writes models.extra_runtimes.local of the project's stored answers (lib/gated_answers.py) and one line to the audit log. The plan
# comes from lib/provider.py (runtime-info). A runtime that does not confine reads (dispatch.reads of its definition) is approved only by words that
# contain "reads are not confined", as words (letter case and runs of blanks ignored; runtime-reads-unacknowledged otherwise, and the token stays good); disable asks for no phrase.
# Such an enable also stores the owner's acknowledgement of the exposure, models.reads_ack.local.NAME = {by, at}; the project's own runtime is acknowledged with:
#
#   provider.sh accept NAME --surface local --reads --asked "<your words>" [--project P]          plan: the statement, what would be recorded, and a token
#   provider.sh accept NAME --surface local --reads --asked "<your words>" [--project P] --plan TOKEN --approved "<words that carry the phrase>"
#   provider.sh accept NAME --surface local --no-sandbox --asked "<reason>" [--project P] [--plan TOKEN --approved "<words that carry the phrase>"]
#   provider.sh accept NAME --surface local --executable PATH [--script PATH [--flag -X]...] [--project P] [--plan TOKEN --approved "<the owner's words>"]
#   provider.sh accept NAME --surface local --clear [--project P] [--plan TOKEN --approved "<the owner's words>"]
#                                                   pin (or unpin) the program a member of NAME is started with: models.runtime_exec.local.NAME (exec_accept)
#
#   provider.sh accept NAME --surface S --no-barrier --asked "<your words>" [--project P]       plan: what would be recorded, and a token
#   provider.sh accept NAME --surface S --no-barrier --asked "<your words>" [--project P] --plan TOKEN --approved "<your go-ahead>"
#
# Applied, it writes models.accept_no_barrier.S = {by, at, reason} to the project's stored answers (lib/gated_answers.py, which
# validates them; qargi project set refuses the key) and one line to the audit log. The reason is the --asked words. The enforcement points (qargi agent add for a
# member that only reviews, provision for a read-only role, session start, local prepare) refuse a read-only role on a surface
# whose barrier is not supported until this is recorded. Members and agents cannot use it (the guard refuses the verb).
. "$(dirname "$0")/lib.sh"

here=$(dirname "$(readlink -f "$0")")
usage='usage: qargi provider accept NAME --surface local|cloud --no-barrier|--reads|--no-sandbox --asked "<your words>" [--project P] [--plan TOKEN --approved "<your go-ahead>"]
       qargi provider accept NAME --surface local --executable PATH [--script PATH [--flag -X]...] | --clear [--asked "<your words>"] [--project P] [--plan TOKEN --approved "<your go-ahead>"]'
verb=${1:-}; shift || true
# option_verb: the gate of a run option of a runtime the project has enabled (provider enable|disable PROJECT --runtime NAME --option OPT), called by runtime_verb with
# its variables. The plan names what the option adds to the run's configuration file, that it runs outside the sandbox and may spend, and the words the owner's approval
# must contain (the phrase of the option's definition, as words); an approval without them is runtime-option-unacknowledged and the token stays good. A disable asks for no
# phrase and is refused while a profile selects the option. Stored at models.run_options.local.NAME through lib/gated_answers.py, with one audit line.
option_verb() {
  local digests
  printf '%s' "$OPT" | grep -Eq '^[a-z][a-z0-9_]{0,40}$' || usage_die "--option needs an option name of the runtime's definition (lower-case letters, digits and _): $rusage"
  info=$(pymod provider option-info "$PROJ" "$NAME" "$OPT" "$v" </dev/null) || exit $?
  if [ "$(jq -r .not_enabled <<<"$info")" = true ]; then refuse runtime-not-enabled name="$NAME"; fi
  nothing=$(jq -r '.nothing // empty' <<<"$info")
  [ -z "$nothing" ] || { echo "$nothing"; exit 0; }
  refusal=$(jq -r '.refusal // empty' <<<"$info")
  if [ "$(jq '.lines | length' <<<"$info")" = 0 ]; then echo "qargi: $refusal; nothing was changed" >&2; exit 2; fi
  plan=$(jq -r '.lines[]' <<<"$info")
  printf '%s\n' "$plan"
  if [ -n "$refusal" ]; then echo "qargi: $refusal; nothing was changed" >&2; exit 2; fi
  new=$(jq -c .new <<<"$info")
  digests=$(jq -c .digests <<<"$info")
  token=$(printf '%s\n' "$plan" | plan_token)
  if [ -z "$APPROVED" ]; then
    echo "plan token: $token   (apply with: --plan $token --approved \"<the owner's words>\")"
    exit 0
  fi
  need_plan "$token"
  if [ "$(jq -r .needs_phrase <<<"$info")" = true ]; then
    phrase_in "$(jq -r .phrase <<<"$info")" "$APPROVED" || refuse runtime-option-unacknowledged name="$NAME" option="$OPT"
  fi
  audit_log "provider:$v-option" "$PROJ runtime $NAME option $OPT $token"
  # the list is stored first (a profile that selects the option is valid only once it is listed), then the digest of the declaration the owner approved: an option
  # listed with no digest is refused when a run is prepared, so a failure of the second store is safe, and the message says what is left
  python3 -I "$here/gated_answers.py" store "$PROJ" "models.run_options.local.$NAME" "$new" --conf "$DA_CONF" >/dev/null || fail "could not record it in the answers of $PROJ; nothing changed"
  python3 -I "$here/gated_answers.py" store "$PROJ" "models.run_options.declared.$NAME" "$digests" --conf "$DA_CONF" >/dev/null \
    || fail "recorded the list of $NAME but not the digest of its declaration (models.run_options.declared.$NAME): disable the option and enable it again; an option with no digest is refused when a run is prepared"
  echo "${v}d run option $OPT of runtime $NAME for project $PROJ (approved: $APPROVED)"
}
runtime_verb() { # enable|disable PROJECT --runtime NAME [--asked W] [--plan T --approved W]: the gate of an extra runtime
  local v=$1 PROJ='' NAME='' OPT='' ASKED='' APPROVED='' PLAN_ARG='' rusage info nothing verdict plan refusal new token
  rusage="usage: qargi provider $v PROJECT --runtime NAME [--option OPTION] [--asked \"<your words>\"] [--plan TOKEN --approved \"<the owner's go-ahead>\"]"
  shift
  while [ $# -gt 0 ]; do
    case $1 in
      --runtime) need_val "$1" $#; NAME=$2; shift 2;;
      --option) need_val "$1" $#; OPT=$2; shift 2;;
      --asked) need_val "$1" $#; ASKED=$2; shift 2;;
      --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
      --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
      -*) usage_die "unknown option $1";;
      *) [ -z "$PROJ" ] || usage_die "unexpected argument $1"; PROJ=$1; shift;;
    esac
  done
  [ -n "$PROJ" ] && [ -n "$NAME" ] || usage_die "$rusage"
  [ -z "$APPROVED" ] || [ -n "$PLAN_ARG" ] || usage_die "--approved needs --plan TOKEN, the token the plan printed"
  printf '%s' "$NAME" | grep -Eq '^[a-z][a-z0-9-]*$' || usage_die "--runtime needs a runtime name (lower-case letters, digits and -): $rusage"
  valid_project "$PROJ" && [ -f "$DA_CONF/projects/$PROJ.json" ] || fail "no stored answers for project '$PROJ' (qargi project list)"
  # shellcheck disable=SC2034  # refuse (lib.sh) names the verb and the project of its contract line from these
  PROJECT=$PROJ QARGI_VERB="provider $v"
  [ -z "$OPT" ] || { option_verb; return; }
  info=$(pymod provider runtime-info "$PROJ" "$NAME" "$v" </dev/null) || exit $?
  nothing=$(jq -r '.nothing // empty' <<<"$info")
  [ -z "$nothing" ] || { echo "$nothing"; exit 0; }
  verdict=$(jq -r .verdict <<<"$info")
  if [ "$verdict" != ok ]; then refuse runtime-unusable name="$NAME" why="$verdict"; fi
  plan=$(jq -r '.lines[]' <<<"$info")
  printf '%s\n' "$plan"
  refusal=$(jq -r '.refusal // empty' <<<"$info")
  if [ -n "$refusal" ]; then echo "qargi: $refusal; nothing was changed" >&2; exit 2; fi
  new=$(jq -c .new <<<"$info")
  token=$(printf '%s\n' "$plan" | plan_token)
  if [ -z "$APPROVED" ]; then
    echo "plan token: $token   (apply with: --plan $token --approved \"<the owner's words>\")"
    exit 0
  fi
  need_plan "$token"
  if [ "$(jq -r .needs_phrase <<<"$info")" = true ]; then
    phrase_in "$(jq -r .phrase <<<"$info")" "$APPROVED" || refuse runtime-reads-unacknowledged name="$NAME"       # as words: "threads are not confined" does not carry "reads are not confined"
  fi
  audit_log "provider:$v" "$PROJ runtime $NAME $token$([ "$v" = enable ] && [ "$(jq -r .needs_phrase <<<"$info")" = true ] && echo ' reads-acknowledged')"
  python3 -I "$here/gated_answers.py" store "$PROJ" models.extra_runtimes.local "$new" --conf "$DA_CONF" >/dev/null || fail "could not record it in the answers of $PROJ; nothing changed"
  echo "${v}d runtime $NAME for project $PROJ (approved: $APPROVED)"
  # the words that carried the phrase are the owner's acknowledgement of the exposure: kept as models.reads_ack.local.NAME, once per project and runtime
  if [ "$v" = enable ] && [ "$(jq -r .needs_phrase <<<"$info")" = true ]; then
    rec=$(jq -nc --arg b "$(id -un)" --arg t "$(now)" '{by: $b, at: $t}')
    python3 -I "$here/gated_answers.py" store "$PROJ" "models.reads_ack.local.$NAME" "$rec" --conf "$DA_CONF" >/dev/null \
      || fail "enabled $NAME but could not record the acknowledgement of its read exposure (models.reads_ack.local.$NAME): give it with: qargi provider accept $NAME --surface local --reads --project $PROJ --asked \"<your words>\""
    echo "recorded the acknowledgement of read exposure for $NAME (models.reads_ack.local.$NAME)"
  fi
}
# reads_accept: provider accept NAME --surface local --reads: the owner's acknowledgement that members on a command runtime whose sandbox does not confine reads can
# read what the account can read (models.reads_ack.local.RUNTIME = {by, at}), for the project's own runtime or one of its extras. The statement is the line of the
# extra-runtime plan (reads_warning), and the approval words must carry the phrase it names (runtime-reads-unacknowledged otherwise, and the token stays good).
# The enable of an extra runtime that does not confine reads records the same acknowledgement. Called with the variables of the accept verb.
reads_accept() {
  local info rt why statement phrase rec token
  info=$(pymod provider reads-info "$PROJ" "$NAME" </dev/null) || exit $?
  why=$(jq -r '.refusal // empty' <<<"$info")
  if [ -n "$why" ]; then echo "qargi: $why; nothing was changed" >&2; exit 2; fi
  why=$(jq -r '.nothing // empty' <<<"$info")
  if [ -n "$why" ]; then echo "$why"; exit 0; fi
  rt=$(jq -r .runtime <<<"$info"); statement=$(jq -r .statement <<<"$info"); phrase=$(jq -r .phrase <<<"$info")
  token=$(printf '%s\n%s\n%s\n%s\n%s\n' "$rt" "$SURFACE" "$PROJ" "${ASKED//$'\n'/ }" "$statement" \
    | plan_token --basis "runtime:name surface:label project:name reason:name statement:name" --verb "provider accept" --target "$PROJ:$rt reads")
  if [ -z "$APPROVED" ] || [ -z "$PLAN_ARG" ]; then
    echo "accept: members on $rt do not have their reads confined by its sandbox (project $PROJ, $SURFACE surface)"
    echo "reads: $statement"
    echo "record in the answers of project $PROJ: models.reads_ack.local.$rt = {by: $(id -un), at: <now>}"
    echo "the owner's approval words must contain: \"$phrase\""
    echo "effect: the acknowledgement is recorded once for this project and runtime, and the audit log gets a line; the sandbox holds a member's shell writes and shell network, not its reads"
    echo "plan token: $token   (apply with: --plan $token --approved \"...\")"
    return 0
  fi
  need_plan "$token"
  phrase_in "$phrase" "$APPROVED" || refuse runtime-reads-unacknowledged name="$rt"
  rec=$(jq -nc --arg b "$(id -un)" --arg t "$(now)" '{by: $b, at: $t}')
  audit_log provider:accept-reads "$rt $SURFACE $PROJ"
  python3 -I "$here/gated_answers.py" store "$PROJ" "models.reads_ack.local.$rt" "$rec" --conf "$DA_CONF" >/dev/null || fail "could not record it in the answers of $PROJ; nothing changed"
  echo "project $PROJ acknowledges that reads are not confined for members on $rt (approved: $APPROVED)"
}
sandbox_accept() {
  local info rt phrase classes path token rec
  [[ $ASKED =~ [^[:space:]] ]] || usage_die "--asked requires a reason"
  info=$(pymod provider sandbox-info "$PROJ" "$NAME" </dev/null) || exit $?
  rt=$(jq -er .runtime <<<"$info")
  phrase=$(jq -er .phrase <<<"$info")
  classes=$(jq -er '.classes | join(",")' <<<"$info")
  path="models.accept_no_sandbox.local.$rt"
  if jq -e '.record' >/dev/null <<<"$info"; then
    echo "nothing to do: project $PROJ already accepted $rt without a member sandbox for the $classes class only"
    return 0
  fi
  token=$(printf '%s\n' "$path" "$PROJ" "$classes" "$phrase" "$ASKED" \
    | plan_token --basis "answer:name project:name classes:label phrase:name reason:name" --verb "provider accept" --target "$PROJ:$rt no-sandbox")
  if [ -z "$PLAN_ARG" ]; then
    echo "accept: $phrase on $rt for the $classes class only (project $PROJ, local surface)"
    echo "record in the answers of project $PROJ: $path = {by: $(id -un), at: <now>, reason: \"$ASKED\"}"
    echo "read-only members still require the sandbox"
    # no part of the token: it says what the exception means, not what is recorded
    echo "without the sandbox a member's own program runs as your user and can write the approved copies, the registry and the records of the runs in qargi's state: local verify and local clean then rest on its good behaviour"
    echo "the owner's approval words must contain: \"$phrase\""
    echo "plan token: $token   (apply with: --plan $token --approved \"...\")"
    return 0
  fi
  need_plan "$token"
  phrase_in "$phrase" "$APPROVED" || fail "the owner's approval words must contain \"$phrase\""
  rec=$(jq -nc --arg b "$(id -un)" --arg t "$(now)" --arg r "$ASKED" '{by: $b, at: $t, reason: $r}')
  audit_log provider:accept-no-sandbox "$rt $SURFACE $PROJ $classes"
  python3 -I "$here/gated_answers.py" store "$PROJ" "$path" "$rec" --conf "$DA_CONF" >/dev/null || fail "could not record $path for $PROJ"
  echo "project $PROJ accepts $rt without a member sandbox for the $classes class only"
}
# exec_accept: provider accept NAME --surface local --executable PATH [--script PATH [--flag -X]...] | --clear: the owner pins the program a member of the
# runtime NAME (the project's own or an enabled extra one) is started with, models.runtime_exec.local.NAME = {program, sha256, script?: {path, sha256, flags?},
# by, at}. The plan (lib/provider.py exec_info) shows the path, the sha256, the owner uid and the mode of each file and the record; the token is made of
# those lines, so a file that changes between the plan and the apply makes the token stale. Called with the variables of the accept verb.
exec_accept() {
  local info rt path nothing new token rec f args=()
  if [ "$ACCEPT" = --clear ]; then args=(--clear); else args=(--executable "$EXE"); fi
  [ -z "$SCRIPT" ] || args+=(--script "$SCRIPT")
  for f in ${FLAGS[@]+"${FLAGS[@]}"}; do args+=(--flag "$f"); done
  info=$(pymod provider exec-info "$PROJ" "$NAME" "${args[@]}" </dev/null) || exit $?
  rt=$(jq -er .runtime <<<"$info"); path=$(jq -er .path <<<"$info")
  nothing=$(jq -r '.nothing // empty' <<<"$info")
  [ -z "$nothing" ] || { echo "$nothing"; return 0; }
  jq -r '.lines[]' <<<"$info"
  token=$(jq -r '.lines[]' <<<"$info" | plan_token --basis "$(jq -r .labels <<<"$info")" --verb "provider accept" --target "$PROJ:$rt executable")
  if [ -z "$APPROVED" ] || [ -z "$PLAN_ARG" ]; then
    echo "plan token: $token   (apply with: --plan $token --approved \"<the owner's words>\")"
    return 0
  fi
  need_plan "$token"
  if [ "$ACCEPT" = --clear ]; then
    audit_log provider:accept-exec-clear "$rt $SURFACE $PROJ $token"
    python3 -I "$here/gated_answers.py" remove "$PROJ" "$path" --conf "$DA_CONF" >/dev/null || fail "could not remove $path from the answers of $PROJ"
    echo "project $PROJ has no program pinned for $rt any more: a member is started with the program found on PATH (approved: $APPROVED)"
    return 0
  fi
  new=$(jq -c .new <<<"$info")
  rec=$(jq -c --arg b "$(id -un)" --arg t "$(now)" '. + {by: $b, at: $t}' <<<"$new")
  audit_log provider:accept-exec "$rt $SURFACE $PROJ $(jq -r .sha256 <<<"$new") $token"
  python3 -I "$here/gated_answers.py" store "$PROJ" "$path" "$rec" --conf "$DA_CONF" >/dev/null || fail "could not record $path in the answers of $PROJ"
  echo "project $PROJ pins $(jq -r .program <<<"$new") for members of $rt (approved: $APPROVED)"
}
case $verb in enable|disable) runtime_verb "$verb" "$@"; exit 0;; esac
[ "$verb" = accept ] || usage_die "$usage"
NAME='' SURFACE='' ACCEPT='' PROJ='' ASKED='' APPROVED='' PLAN_ARG='' EXE='' SCRIPT='' FLAGS=()
while [ $# -gt 0 ]; do
  case $1 in
    --surface) need_val "$1" $#; SURFACE=$2; shift 2;;
    --no-barrier|--reads|--no-sandbox|--clear)
      [ -z "$ACCEPT" ] || usage_die "give one acceptance at a time. $usage"
      ACCEPT=$1; shift;;
    --executable)
      need_val "$1" $#
      [ -z "$ACCEPT" ] || usage_die "give one acceptance at a time. $usage"
      ACCEPT=$1; EXE=$2; shift 2;;
    --script) need_val "$1" $#; [ -z "$SCRIPT" ] || usage_die "give one --script"; SCRIPT=$2; shift 2;;
    --flag) need_val "$1" $#; FLAGS+=("$2"); shift 2;;
    --project) need_val "$1" $#; PROJ=$2; shift 2;;
    --asked) need_val "$1" $#; ASKED=$2; shift 2;;
    --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
    -*) usage_die "unknown option $1";;
    *) [ -z "$NAME" ] || usage_die "unexpected argument $1"; NAME=$1; shift;;
  esac
done
[ -n "$NAME" ] && [ -n "$SURFACE" ] || usage_die "$usage"
[ -n "$ACCEPT" ] || usage_die "say what you accept: --no-barrier, --reads, --no-sandbox, --executable PATH or --clear. $usage"
[ -z "$APPROVED" ] || [ -n "$PLAN_ARG" ] || usage_die "--approved needs --plan TOKEN, the token the plan printed"
case $ACCEPT in
  --executable|--clear) ;;
  *) [ -z "$SCRIPT" ] && [ ${#FLAGS[@]} = 0 ] || usage_die "--script and --flag go with --executable PATH. $usage"
     [ -n "$ASKED" ] || usage_die "--asked \"<your words>\" is required: they are recorded as the reason. $usage";;
esac
[ "$ACCEPT" != --clear ] || { [ -z "$SCRIPT" ] && [ ${#FLAGS[@]} = 0 ]; } || usage_die "--clear takes no --script or --flag. $usage"
[ -n "$SCRIPT" ] || [ ${#FLAGS[@]} = 0 ] || usage_die "--flag is an option of the interpreter for the script: it needs --script PATH. $usage"

[ -n "$PROJ" ] || PROJ=$(pymod help infer)
if [ "$ACCEPT" != --no-barrier ]; then
  [ "$SURFACE" = local ] || usage_die "$ACCEPT requires --surface local. $usage"
  [ -n "$PROJ" ] || usage_die "no project: give --project P (the project whose answers record the acceptance)"
  valid_project "$PROJ" && [ -f "$DA_CONF/projects/$PROJ.json" ] || fail "no stored answers for project '$PROJ' (qargi project list)"
  # shellcheck disable=SC2034  # refuse (lib.sh) names the verb and the project of its contract line from these
  PROJECT=$PROJ QARGI_VERB="provider accept"
  case $ACCEPT in
    --reads) reads_accept;;
    --executable|--clear) exec_accept;;
    *) sandbox_accept;;
  esac
  exit 0
fi
# the barrier of the project's runtime as composed with the extensions the project enabled: one an extension provides and has verified counts
state=$(pymod provider effective "$NAME" "$SURFACE" read_only_barrier ${PROJ:+--project "$PROJ"}) || exit 1
[ -n "$PROJ" ] || usage_die "no project: give --project P (the project whose answers record the acceptance)"
valid_project "$PROJ" && [ -f "$DA_CONF/projects/$PROJ.json" ] || die "no stored answers for project '$PROJ' (qargi project list)"

if [ "$state" != no ]; then
  echo "nothing to accept: $NAME has a read-only barrier on $SURFACE ($state)"
  exit 0
fi
if rec=$(jq -ce --arg s "$SURFACE" '.models.accept_no_barrier[$s] // empty' "$DA_CONF/projects/$PROJ.json" 2>/dev/null) && [ -n "$rec" ]; then
  echo "nothing to do: project $PROJ accepted this already ($(jq -r '"by \(.by) at \(.at): \(.reason)"' <<<"$rec"))"
  exit 0
fi

token=$(printf '%s\n%s\n%s\n%s\n' "$NAME" "$SURFACE" "$PROJ" "$ASKED" | plan_token --basis "runtime:name surface:label project:name reason:name" --verb "provider accept" --target "$PROJ:$NAME $SURFACE")
if [ -z "$APPROVED" ] || [ -z "$PLAN_ARG" ]; then
  echo "accept: $NAME has no read-only barrier on $SURFACE"
  echo "record in the answers of project $PROJ: models.accept_no_barrier.$SURFACE = {by: $(id -un), at: <now>, reason: \"$ASKED\"}"
  echo "effect: the review role and every other read-only role may then run on $NAME $SURFACE with nothing that stops it from writing; the audit log gets a line"
  echo "plan token: $token   (apply with: --plan $token --approved \"...\")"
  exit 0
fi

need_plan "$token"
rec=$(jq -nc --arg b "$(id -un)" --arg t "$(now)" --arg r "$ASKED" '{by: $b, at: $t, reason: $r}')
audit_log provider:accept "$NAME $SURFACE $PROJ"
python3 -I "$here/gated_answers.py" store "$PROJ" "models.accept_no_barrier.$SURFACE" "$rec" --conf "$DA_CONF" >/dev/null || die "could not record it in the answers of $PROJ; nothing changed"
echo "project $PROJ accepts $NAME on $SURFACE without a read-only barrier (approved: $APPROVED)"

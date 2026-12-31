#!/usr/bin/env bash
# qargi registry verbs: init, list, show, remove.
# Usage: registry.sh init --location cloud --deployment ID [--name N] [--no-session] --asked "..."
#        registry.sh init --location cloud --deployment ID [--budget CENTS] --model M --effort E --asked "..." [--approved "..."]
#                         (changes the existing agent's model/effort; shows the change first)
#        registry.sh init --location cloud --provision --name N [--model M] [--effort E] [--apt "pkg ..."]
#                         [--networking unrestricted|limited] --asked "..." [--approved "..."]
#                         (creates new resources through provision.sh; without --approved it only prints the plan)
#        registry.sh init --location local --agent FILE [--name N] [--model M] [--effort E]
#        registry.sh list [--reconcile]
#        registry.sh show NAME [--reconcile]
#        registry.sh remove NAME
#        registry.sh budget NAME CENTS --asked "..."   (change the spend ceiling of the instance's deployment)
#        registry.sh refresh-prompt NAME [--if-stale] --asked "..." [--plan TOKEN --approved "..."]   (rebuild the agent's prompt from the current contract;
#                         --if-stale does nothing when the prompt rendered now has the hash recorded at the last refresh)
#        registry.sh normalize NAME --asked "..." [--approved "..."]   (rename an instance's resources to <project>-<role>, -environment, -memory, -reference, <project>-deployment-<role>)
. "$(dirname "$0")/lib.sh"

verb=${1:-}; shift || true
PLAN_ARG='' SESSION_ARG='' ARG2='' IFSTALE=''
LOC='' DEP='' AGENT_FILE='' NAME='' NOSESS='' ASKED='' RECON='' ARG='' MODEL='' EFFORT='' PROVISION='' APT='' NETWORKING='' APPROVED='' BUDGET=''
while [ $# -gt 0 ]; do
  case $1 in
    --location) need_val "$1" $#; LOC=$2; shift 2;;
    --deployment) need_val "$1" $#; DEP=$2; shift 2;;
    --agent) need_val "$1" $#; AGENT_FILE=$2; shift 2;;
    --name) need_val "$1" $#; NAME=$2; shift 2;;
    --no-session) NOSESS=1; shift;;
    --asked) need_val "$1" $#; ASKED=$2; shift 2;;
    --reconcile) RECON=1; shift;;
    --model) need_val "$1" $#; MODEL=$2; shift 2;;
    --effort) need_val "$1" $#; EFFORT=$2; shift 2;;
    --provision) PROVISION=1; shift;;
    --apt) need_val "$1" $#; APT=$2; shift 2;;
    --networking) need_val "$1" $#; NETWORKING=$2; shift 2;;
    --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
    --budget) need_val "$1" $#; BUDGET=$2; shift 2;;
    --session) need_val "$1" $#; SESSION_ARG=$2; shift 2;;
    --if-stale) IFSTALE=1; shift;;
    -*) usage_die "unknown option $1";;
    *) if [ -z "$ARG" ]; then ARG=$1; else ARG2=$1; fi; shift;;
  esac
done

export PLAN_ARG
case $EFFORT in ''|low|medium|high|xhigh|max) ;; *) usage_die "--effort low|medium|high|xhigh|max";; esac
[ -z "$MODEL" ] || printf '%s' "$MODEL" | grep -Eq '^[a-z0-9][a-z0-9.-]*$' || usage_die "--model: a model alias or id (letters, digits, . -)"

case $BUDGET in ''|*[!0-9]*) [ -z "$BUDGET" ] || usage_die "--budget CENTS must be a whole number";; esac

slug() { printf '%s' "$1" | tr '[:upper:] _' '[:lower:]--' | tr -cd 'a-z0-9-' | sed 's/--*/-/g; s/^-//; s/-$//'; }

init_cloud() {
  need_asked; ant_ok
  [ -n "$DEP" ] || usage_die "init --location cloud needs --deployment ID"
  local d name rec run sid pj
  d=$(ant beta:deployments retrieve --deployment-id "$DEP" 2>/dev/null) || die "cannot read deployment $DEP"
  [ "$(jq -r '.archived_at' <<<"$d")" = null ] || die "deployment is archived"
  name=${NAME:-$(slug "$(jq -r '.name' <<<"$d")")}; need_repo_url "${name%%-*}" "instances init"
  local ag aid aver cur_m cur_e new_m new_e
  if [ -n "$BUDGET" ]; then
    ant beta:deployments update --deployment-id "$DEP" \
      --budget "{type: limit, max_list_cost: {amount: \"$BUDGET\", currency: USD}}" >/dev/null 2>&1 || die "could not set the deployment budget"
    d=$(ant beta:deployments retrieve --deployment-id "$DEP" 2>/dev/null) || die "cannot re-read deployment"
    echo "deployment budget set to $BUDGET"
  fi
  [ "$(jq -r '.budget // empty' <<<"$d")" != "" ] || die "the deployment has no spend budget; pass --budget CENTS (sessions would otherwise run unbounded)"
  aid=$(jq -r .agent.id <<<"$d")
  ag=$(ant beta:agents retrieve --agent-id "$aid" 2>/dev/null) || die "cannot read agent $aid"
  aver=$(jq -r .version <<<"$ag"); cur_m=$(jq -r .model.id <<<"$ag"); cur_e=$(jq -r '.model.effort.type // "default"' <<<"$ag")
  new_m=${MODEL:-$cur_m}; new_e=${EFFORT:-$cur_e}
  if [ "$new_m" != "$cur_m" ] || { [ -n "$EFFORT" ] && [ "$new_e" != "$cur_e" ]; }; then
    echo "PLAN: agent $aid v$aver: model $cur_m -> $new_m, effort $cur_e -> $new_e (creates a new agent version and re-points the deployment)"
    pj=${NAME:-$(slug "$(jq -r .name <<<"$d")")}; pj=${pj%%-*}; valid_project "$pj" || pj=cloud   # the project of the instance this makes (its name is checked below, after the plan)
    ptok=$(printf '%s' "$aid|$aver|$new_m|$new_e" | plan_token --basis "agent:name" --verb "instances init" --target "$pj:$aid")
    [ -n "$APPROVED" ] || { echo "plan token: $ptok   (re-run with --plan $ptok --approved \"<the user's go-ahead>\" to apply; nothing changed)"; return 0; }
    need_plan "$ptok"; audit_log agent-update "$aid $cur_m->$new_m $cur_e->$new_e"
    ant beta:agents update --agent-id "$aid" --version "$aver" --model "{id: $new_m$([ "$new_e" = default ] || printf ', effort: %s' "$new_e")}" >/dev/null 2>&1 || die "agent update failed"
    ant beta:deployments update --deployment-id "$DEP" --agent "$aid" >/dev/null 2>&1 || die "deployment re-point failed (agent was updated)"
    d=$(ant beta:deployments retrieve --deployment-id "$DEP" 2>/dev/null) || die "cannot re-read deployment"
    ag=$(ant beta:agents retrieve --agent-id "$aid" 2>/dev/null)
    echo "agent updated to v$(jq -r .version <<<"$ag"); deployment now pins v$(jq -r .agent.version <<<"$d")"
  fi
  [ -n "$name" ] || usage_die "empty instance name; pass --name"
  split_instance "$name"
  rec=$(jq -n --argjson d "$d" --argjson ag "$ag" --arg t "$(now)" '{
      location: "cloud", created: $t, deployment_id: $d.id,
      agent: {id: $d.agent.id, version_pinned: $d.agent.version,
              model: $ag.model.id, effort: ($ag.model.effort.type // "default")},
      environment_id: $d.environment_id,
      resources: ($d.resources // []), vault_ids: ($d.vault_ids // []),
      budget: ($d.budget.max_list_cost.amount // null)}')
  json_update "$REG" '.[$n] = $v' --arg n "$name" --argjson v "$rec" || fail "cloud instance $name was not registered: $REG could not be written"
  echo "registered cloud instance: $name"
  [ -n "$NOSESS" ] && return 0
  run=$(ant beta:deployments run --deployment-id "$DEP" 2>/dev/null) || die "deployments run failed; instance is registered, use: session.sh start $name"
  sid=$(jq -r '.session_id // .session.id // empty' <<<"$run")
  [ -n "$sid" ] || { echo "$run" >&2; die "could not find the session id in the run response"; }
  "$(dirname "$0")/session.sh" track "$name" "$sid" --asked "$ASKED"
}

init_provision() {
  need_asked
  [ -n "$NAME" ] || usage_die "--provision needs --name"
  local args=("$NAME")
  [ -z "$MODEL" ] || args+=(--model "$MODEL")
  [ -z "$EFFORT" ] || args+=(--effort "$EFFORT")
  [ -z "$APT" ] || args+=(--apt "$APT")
  [ -z "$NETWORKING" ] || args+=(--networking "$NETWORKING")
  [ -z "$BUDGET" ] || args+=(--budget "$BUDGET")
  if [ -z "$APPROVED" ]; then
    "$(dirname "$0")/provision.sh" plan "${args[@]}"
    echo "plan only; show it to the user, then re-run with --plan <token from the plan> --approved \"<the user's go-ahead>\""
    return 0
  fi
  "$(dirname "$0")/provision.sh" apply "${args[@]}" --asked "$ASKED" --approved "$APPROVED" --plan "$PLAN_ARG" || return 1
  [ -n "$NOSESS" ] || "$(dirname "$0")/session.sh" start "$NAME" --asked "$ASKED"
}

init_local() {
  [ -f "$AGENT_FILE" ] || die "agent file not found: $AGENT_FILE"
  local f name sha model rec
  f=$(readlink -f "$AGENT_FILE")
  name=${NAME:-$(slug "$(basename "$f" .md)")}-local
  [ -n "${NAME:-}" ] && name=$NAME
  sha=$(sha256sum "$f" | cut -d' ' -f1)
  model=$(sed -n 's/^model:[[:space:]]*//p' "$f" | head -1)
  [ -z "$MODEL" ] || model=$MODEL
  rec=$(jq -n --arg f "$f" --arg s "$sha" --arg m "$model" --arg e "$EFFORT" --arg t "$(now)" \
    '{location: "local", created: $t, local: {agent_file: $f, sha256: $s, model: $m, effort: (if $e=="" then null else $e end)}}')
  json_update "$REG" '.[$n] = $v' --arg n "$name" --argjson v "$rec" || fail "local instance $name was not registered: $REG could not be written"
  echo "registered local instance: $name"
}

# What the recorded prompt hash says about one instance, offline (see prompt_state in lib.sh).
prompt_report() {
  local n=$1 st at
  st=$(prompt_state "$n")
  at=$(jq -r --arg n "$n" '.[$n].prompt.at // "?"' "$REG")
  case $st in
    current) echo "PROMPT: current (matches the prompt rendered at $at)";;
    stale*) echo "STALE: the prompt rendered now differs from the one pushed at $at (${st#stale }); qargi instances refresh-prompt $n --asked \"...\" shows what changes";;
    unknown) echo "PROMPT: not compared (no hash recorded; the next refresh-prompt records one)";;
    unrendered) echo "PROMPT: not compared (the prompt cannot be rendered now; a hash was recorded at $at)";;
    none) [ "$(jq -r --arg n "$n" '.[$n].location' "$REG")" != cloud ] || echo "PROMPT: not compared (no prompt can be rendered for this name: it is not PROJECT-ROLE, or the role is gone)";;
  esac
}

# Staleness checks for one cloud instance; prints findings.
stale_checks() {
  local n=$1 i a latest dep
  i=$(inst_get "$n") || exit 1
  [ "$(jq -r .location <<<"$i")" = cloud ] || {
    local f sha
    f=$(jq -r .local.agent_file <<<"$i"); sha=$(jq -r .local.sha256 <<<"$i")
    [ -f "$f" ] || echo "STALE: agent file missing"
    [ -f "$f" ] && [ "$(sha256sum "$f" | cut -d' ' -f1)" != "$sha" ] && echo "STALE: agent file changed since init"
    return 0; }
  ant_ok
  dep=$(ant beta:deployments retrieve --deployment-id "$(jq -r .deployment_id <<<"$i")" 2>/dev/null) || { echo "UNUSABLE: deployment not readable"; return 0; }
  [ "$(jq -r .archived_at <<<"$dep")" != null ] && echo "UNUSABLE: deployment archived"
  [ "$(jq -r .status <<<"$dep")" != active ] && echo "UNUSABLE: deployment $(jq -r '.status + " " + (.paused_reason // "")' <<<"$dep")"
  a=$(ant beta:agents retrieve --agent-id "$(jq -r .agent.id <<<"$i")" 2>/dev/null) || { echo "UNUSABLE: agent not readable"; return 0; }
  latest=$(jq -r .version <<<"$a")
  [ "$(jq -r .archived_at <<<"$a")" != null ] && echo "UNUSABLE: agent archived"
  [ "$latest" -gt "$(jq -r .agent.version_pinned <<<"$i")" ] && echo "STALE: agent v$latest is newer than pinned v$(jq -r .agent.version_pinned <<<"$i"); re-point the deployment, then re-init"
  [ "$(jq -r .agent.version <<<"$dep")" != "$(jq -r .agent.version_pinned <<<"$i")" ] && echo "STALE: deployment now pins agent v$(jq -r .agent.version <<<"$dep")"
  return 0
}

reconcile() {
  local n=$1 i dep
  i=$(inst_get "$n") || exit 1
  [ "$(jq -r .location <<<"$i")" = cloud ] || return 0
  dep=$(jq -r .deployment_id <<<"$i")
  ant beta:sessions list --deployment-id "$dep" --status idle --status running --status rescheduling --max-items -1 2>/dev/null \
    | jq -r '.id // empty' | while read -r sid; do
      jq -e --arg s "$sid" 'has($s)' "$TRK" >/dev/null || echo "ORPHAN: session $sid is live but not tracked (left untouched)"
    done
}

normalize() {
  [ "${2:-}" = plan ] || need_asked
  ant_ok
  local n=$1 i aid eid mid did ag env mem dep aver changes=0 rid ref rname
  i=$(inst_get "$n") || exit 1
  [ "$(jq -r .location <<<"$i")" = cloud ] || die "normalize applies to cloud instances"
  split_instance "$n"
  aid=$(jq -r .agent.id <<<"$i"); eid=$(jq -r .environment_id <<<"$i"); did=$(jq -r .deployment_id <<<"$i")
  mid=$(jq -r '[.resources[] | select(.type=="memory_store" and .access=="read_write")][0].memory_store_id // empty' <<<"$i")
  ag=$(ant beta:agents retrieve --agent-id "$aid" 2>/dev/null) || die "cannot read agent"
  env=$(ant beta:environments retrieve --environment-id "$eid" 2>/dev/null) || die "cannot read environment"
  dep=$(ant beta:deployments retrieve --deployment-id "$did" 2>/dev/null) || die "cannot read deployment"
  aver=$(jq -r .version <<<"$ag")
  local plan_text=''
  show() { # kind old new
    if [ "$2" = "$3" ]; then echo "  $1: $2 (ok)"; else echo "  $1: $2 -> $3"; changes=1; plan_text+="$1:$2>$3;"; fi
  }
  echo "PLAN: resource names for $n"
  show agent "$(jq -r .name <<<"$ag")" "$(res_name agent)"
  show environment "$(jq -r .name <<<"$env")" "$(res_name environment)"
  if [ -n "$mid" ]; then
    mem=$(ant beta:memory-stores retrieve --memory-store-id "$mid" 2>/dev/null) || die "cannot read memory store"
    show memory "$(jq -r .name <<<"$mem")" "$PROJECT-memory"
    [ "$(jq -r .name <<<"$mem")" = "$PROJECT-memory" ] || echo "  note: the memory mount path becomes /mnt/memory/$PROJECT-memory in NEW sessions"
  fi
  rid=$(jq -r '[.resources[]? | select(.type=="memory_store" and .access=="read_only") | .memory_store_id] | .[]' <<<"$i" | while read -r x; do
      nm=$(ant beta:memory-stores retrieve --memory-store-id "$x" </dev/null 2>/dev/null | jq -r .name)
      case $nm in *-reference) echo "$x"; break;; esac
    done)
  if [ -n "$rid" ]; then
    ref=$(ant beta:memory-stores retrieve --memory-store-id "$rid" 2>/dev/null); rname=$(jq -r .name <<<"$ref")
    show reference "$rname" "$PROJECT-reference"
  fi
  show deployment "$(jq -r .name <<<"$dep")" "$(res_name deployment)"
  [ "${2:-}" != plan ] || return 0
  [ "$changes" = 1 ] || { echo "nothing to rename"; return 0; }
  local ntok; ntok=$(printf '%s|%s' "$n" "$plan_text" | plan_token --basis "renames:name" --verb "instances normalize" --target "$PROJECT:$n")
  [ -n "$APPROVED" ] || { echo "plan token: $ntok   (re-run with --plan $ntok --approved \"<the user's go-ahead>\" to rename; nothing changed)"; return 0; }
  need_plan "$ntok"; audit_log normalize "$n"
  if [ "$(jq -r .name <<<"$ag")" != "$(res_name agent)" ]; then
    ant beta:agents update --agent-id "$aid" --version "$aver" --name "$(res_name agent)" >/dev/null 2>&1 || die "agent rename failed"
    ant beta:deployments update --deployment-id "$did" --agent "$aid" >/dev/null 2>&1 || die "deployment re-point failed (agent was renamed)"
  fi
  [ "$(jq -r .name <<<"$env")" = "$(res_name environment)" ] || ant beta:environments update --environment-id "$eid" --name "$(res_name environment)" >/dev/null 2>&1 || die "environment rename failed"
  [ -z "$mid" ] || [ "$(jq -r .name <<<"$mem")" = "$PROJECT-memory" ] || ant beta:memory-stores update --memory-store-id "$mid" --name "$PROJECT-memory" >/dev/null 2>&1 || die "memory store rename failed"
  [ -z "$rid" ] || [ "$rname" = "$PROJECT-reference" ] || ant beta:memory-stores update --memory-store-id "$rid" --name "$PROJECT-reference" >/dev/null 2>&1 || die "reference store rename failed"
  [ "$(jq -r .name <<<"$dep")" = "$(res_name deployment)" ] || ant beta:deployments update --deployment-id "$did" --name "$(res_name deployment)" >/dev/null 2>&1 || die "deployment rename failed"
  dep=$(ant beta:deployments retrieve --deployment-id "$did" 2>/dev/null)
  json_update "$REG" '.[$n].agent.version_pinned = $v' --arg n "$n" --argjson v "$(jq .agent.version <<<"$dep")" \
    || fail "renamed, but the pinned agent version of $n could not be recorded in $REG"
  echo "renamed; the deployment now pins agent v$(jq -r .agent.version <<<"$dep")"
}

budget_set() {
  need_asked; ant_ok
  local n=$1 cents=${2:-} i did
  audit_log budget "$n $cents"
  case $cents in ''|*[!0-9]*) usage_die "budget needs NAME CENTS (a whole number)";; esac
  i=$(inst_get "$n") || exit 1
  [ "$(jq -r .location <<<"$i")" = cloud ] || die "budget applies to cloud instances"
  did=$(jq -r .deployment_id <<<"$i")
  ant beta:deployments update --deployment-id "$did" \
    --budget "{type: limit, max_list_cost: {amount: \"$cents\", currency: USD}}" >/dev/null 2>&1 || die "could not set the deployment budget"
  json_update "$REG" '.[$n].budget = $b' --arg n "$n" --arg b "$cents" || fail "the deployment budget of $n is now $cents, but $REG could not record it"
  echo "$n: deployment budget is now $cents; sessions created from now on inherit it (a running session keeps its own: qargi budget NAME CENTS --session SID)"
  if [ -n "${SESSION_ARG:-}" ]; then
    ant beta:sessions update --session-id "$SESSION_ARG" --budget "{type: limit, max_list_cost: {amount: \"$cents\", currency: USD}}" >/dev/null 2>&1 \
      && echo "session $SESSION_ARG raised/lowered to $cents" || echo "qargi: could not change session $SESSION_ARG (it must already have a budget)" >&2
  fi
}

refresh_prompt() {
  local n=$1 i aid ag cur new aver ptok nv members='' newm='' mdiff='' id cv
  local -a mflag=()
  if [ -n "$IFSTALE" ]; then   # offline: compare the hash recorded at the last refresh with the prompt rendered now
    inst_get "$n" >/dev/null || exit 1
    case $(prompt_state "$n") in
      current) echo "the prompt of $n is unchanged since it was last rendered (hash matches); nothing done"
        [ "${n#*-}" != lead ] || echo "  (a lead's pinned member versions are checked against the cloud only by refresh-prompt without --if-stale)"
        return 0;;
      unknown) echo "no prompt hash is recorded for $n; checking the cloud";;
      unrendered) echo "the prompt of $n cannot be rendered now, so it was not compared with the recorded hash";;
      none) die "refresh-prompt applies to cloud instances";;
      *) echo "the prompt of $n changed since it was last rendered; planning the refresh";;
    esac
  fi
  need_asked
  i=$(inst_get "$n") || exit 1
  [ "$(jq -r .location <<<"$i")" = cloud ] || die "refresh-prompt applies to cloud instances"
  split_instance "$n"; aid=$(jq -r .agent.id <<<"$i")
  # the prompt is rendered before any cloud call: one that cannot be rendered (an addendum that cannot be read) is never pushed in part
  new=$(agent_prompt "$ROLE" "$PROJECT") || die "could not render the system prompt of $ROLE (a contract addendum of the project's cloud runtime cannot be read?); nothing was sent"
  ant_ok
  ag=$(ant beta:agents retrieve --agent-id "$aid" </dev/null 2>/dev/null) || die "cannot read the agent"
  aver=$(jq -r .version <<<"$ag"); cur=$(jq -r '.system // ""' <<<"$ag")
  if [ "$ROLE" = lead ]; then   # a lead pins its members by version: point it at their current versions
    members=$(jq -c '[.multiagent.agents[]? | {id, version}]' <<<"$ag")
    for id in $(jq -r '.[].id' <<<"$members"); do
      cv=$(ant beta:agents retrieve --agent-id "$id" </dev/null 2>/dev/null | jq -r '.version // empty')
      [ -n "$cv" ] || die "cannot read the member agent $id"
      newm+=$(jq -nc --arg id "$id" --argjson v "$cv" '{id:$id,version:$v}')$'\n'
    done
    newm=$(jq -sc '.' <<<"$newm")
    [ "$members" = "$newm" ] || mdiff=1
  fi
  [ "$cur" != "$new" ] || prompt_record "$n" || fail "the prompt of $n is current, but its hash could not be recorded in $REG"
  [ "$cur" != "$new" ] || [ -n "$mdiff" ] || { echo "the prompt of $aid v$aver is current"; return 0; }
  echo "PLAN: update $aid v$aver ($PROJECT/$ROLE) to the current contract and members; changes:"
  if [ "$cur" != "$new" ]; then
    echo "  system prompt:"
    diff <(printf '%s\n' "$cur") <(printf '%s\n' "$new") | grep -E '^[<>]' | sed 's/^</  -/;s/^>/  +/' | cut -c1-150 | head -60
  fi
  if [ -n "$mdiff" ]; then
    echo "  members:"
    jq -r --argjson old "$members" '.[] | . as $m | ($old[] | select(.id == $m.id) | .version) as $o | select($o != $m.version) | "  \(.id): v\($o) -> v\(.version)"' <<<"$newm"
    mflag=(--multiagent "$(jq -nc --arg t "$(jq -r '.multiagent.type // "coordinator"' <<<"$ag")" --argjson m "$newm" '{type:$t,agents:($m|map({type:"agent",id:.id,version:.version}))}')")
  fi
  ptok=$(printf '%s|%s|%s' "$aver" "$new" "$newm" | plan_token --basis "prompt:name" --verb "instances refresh-prompt" --target "$PROJECT:$n")
  [ -n "$APPROVED" ] || { echo "plan token: $ptok   (re-run with --plan $ptok --approved \"<the user's go-ahead>\" to apply; nothing changed)"; return 0; }
  need_plan "$ptok"; audit_log refresh-prompt "$n $aid v$aver"
  ant beta:agents update --agent-id "$aid" --version "$aver" --system "$new" ${mflag[@]+"${mflag[@]}"} </dev/null >/dev/null 2>&1 || die "agent update failed"
  ant beta:deployments update --deployment-id "$(jq -r .deployment_id <<<"$i")" --agent "$aid" </dev/null >/dev/null 2>&1 || die "agent updated but re-pointing the deployment failed"
  nv=$(ant beta:deployments retrieve --deployment-id "$(jq -r .deployment_id <<<"$i")" </dev/null 2>/dev/null | jq .agent.version)
  json_update "$REG" '.[$n].agent.version_pinned = $v' --arg n "$n" --argjson v "$nv" || fail "the prompt of $n was refreshed, but the pinned agent version could not be recorded in $REG"
  prompt_record "$n" || fail "the prompt of $n was refreshed, but its hash could not be recorded in $REG"
  echo "prompt refreshed$([ -z "$mdiff" ] || echo ", members re-pointed"); the deployment now pins agent v$nv"
}

case $verb in
  refresh-prompt) [ -n "$ARG" ] || usage_die "refresh-prompt needs NAME"; refresh_prompt "$ARG";;
  budget) [ -n "$ARG" ] || usage_die "budget needs NAME CENTS"; budget_set "$ARG" "${ARG2:-}";;
  normalize) [ -n "$ARG" ] || usage_die "normalize needs NAME"; normalize "$ARG";;
  init)
    case $LOC in
      cloud) if [ -n "$PROVISION" ]; then init_provision; else init_cloud; fi;;
      local) init_local;;
      *) usage_die "init needs --location local|cloud";;
    esac;;
  list)
    # every cloud instance whose prompt is not known to be current or stale is marked: no hash on record, a prompt that cannot be rendered, a role that is gone
    ps=$(while IFS= read -r n <&3; do printf '%s\t%s\n' "$n" "$(prompt_state "$n")"; done 3< <(jq -r 'keys[]' "$REG") | jq -Rn '[inputs | split("\t") | {(.[0]): .[1]}] | add // {}')
    jq -r --argjson ps "$ps" 'to_entries[] | "\(.key)\t\(.value.location)\t" +
        (if .value.location=="cloud" then "agent v\(.value.agent.version_pinned) \(.value.agent.model // "?")/\(.value.agent.effort // "?")\tenv \(.value.environment_id)" + (($ps[.key] // "") | if startswith("stale") then "  prompt STALE" elif . == "current" then "" else "  prompt not compared" end)
         else "model \(.value.local.model)/\(.value.local.effort // "default")\t\(.value.local.agent_file)" end)' "$REG" | column -t -s "$(printf '\t')"
    echo "-- active sessions --"
    jq -r 'to_entries[] | select(.value.closed_at==null) | "\(.key)\t\(.value.instance)\t\(.value.status)\tlabel=\(.value.label // "-")\tcost=\(.value.list_cost // "-")\tcollected=\(.value.outputs_collected)\treview=\(.value.review_state)"' "$TRK" | column -t -s "$(printf '\t')"
    [ -n "$RECON" ] && for n in $(jq -r 'keys[]' "$REG"); do reconcile "$n"; done
    exit 0;;
  show)
    [ -n "$ARG" ] || usage_die "show needs NAME"
    inst_get "$ARG" | jq .
    jq --arg n "$ARG" 'to_entries | map(select(.value.instance==$n)) | map({session: .key} + .value)' "$TRK"
    stale_checks "$ARG"
    prompt_report "$ARG"
    if [ "$(jq -r .location <<<"$(inst_get "$ARG")")" = cloud ]; then
      normalize "$ARG" plan 2>&1 | grep -E -- '->|note:|not a standard' | sed 's/^/NAMING: /' || true
    fi
    [ -n "$RECON" ] && reconcile "$ARG"
    exit 0;;
  remove)
    [ -n "$ARG" ] || usage_die "remove needs NAME"
    inst_get "$ARG" >/dev/null
    live=$(jq -r --arg n "$ARG" '[to_entries[] | select(.value.instance==$n and .value.closed_at==null)] | length' "$TRK")
    [ "$live" = 0 ] || die "$live open session(s) for $ARG; close them first (the registry entry is all this removes)"
    json_update "$REG" 'del(.[$n])' --arg n "$ARG" || fail "registry entry $ARG was not removed: $REG could not be written"
    echo "removed registry entry $ARG (deployment, agent and environment untouched)";;
  *) usage_die "usage: registry.sh init|list|show|remove ...";;
esac

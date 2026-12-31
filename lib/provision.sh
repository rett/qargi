#!/usr/bin/env bash
# Provision the cloud resources for a qargi instance with `ant apply`:
# environment, agent, memory store and deployment, then register the instance.
#
#   provision.sh plan  NAME [--model M] [--effort E] [--apt "pkg pkg"] [--networking unrestricted|limited] [--force]
#   provision.sh apply NAME [--force] --asked "<request naming the cloud instance>" --approved "<the user's go-ahead for this plan>"
#
# NAME is <project>-<role> (--project P --role R, role defaults to build; roles come
# from a fixed list). The agent and the deployment are named <project>-<role>
# and <project>-deployment-<role>; the environment, shared by every role of the
# project, is <project>-environment and holds the packages of all enabled roles.
# The memory stores belong to the project: <project>-memory (recipes) and <project>-reference. Existing ones are
# attached, not duplicated; --memory-store ID and --reference-store ID name them.
# Options also include --budget CENTS (default 500, set on the deployment).
# --force (plan and apply) passes `ant apply --force`, which overwrites the server's copy of a resource that changed
# outside this config since the last apply; the plan token covers it, so plan and apply must both give it.
# `plan` renders the files and prints the `ant apply --dry-run` plan; it
# changes nothing. `apply` creates the resources only with --approved (the
# user's go-ahead after seeing the plan), brings new memory stores to the canon
# layout, seeds each enabled role's skeleton and registers the instance. Files and claude-lock.json stay in the
# state directory, outside any repository. Existing resources created in the
# Console or with `ant beta:... create` cannot be adopted: this creates new ones.
. "$(dirname "$0")/lib.sh"

here=$(dirname "$(readlink -f "$0")")
TPL=$here/../provision/templates
[ -d "$TPL" ] || TPL=$here/provision/templates
[ -d "$TPL" ] || die "templates not found next to the skill"

verb=${1:-}; shift || true
NAME='' PROJECT='' ROLE=build
if [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; then NAME=$1; shift; fi
PLAN_ARG='' MODEL='' EFFORT='' APT='' APT_SET='' NETWORKING=unrestricted APPROVED='' BUDGET='' MEMORY_STORE='' REFERENCE_STORE='' SKILLS='' FORCE=''
while [ $# -gt 0 ]; do
  case $1 in
    --model) need_val "$1" $#; MODEL=$2; shift 2;;
    --effort) need_val "$1" $#; EFFORT=$2; shift 2;;
    --apt) need_val "$1" $#; APT=$2; APT_SET=1; shift 2;;
    --networking) need_val "$1" $#; NETWORKING=$2; shift 2;;
    --asked) need_val "$1" $#; ASKED=$2; shift 2;;
    --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
    --force) FORCE=1; shift;;
    --budget) need_val "$1" $#; BUDGET=$2; shift 2;;
    --project) need_val "$1" $#; PROJECT=$2; shift 2;;
    --role) need_val "$1" $#; ROLE=$2; shift 2;;
    --memory-store) need_val "$1" $#; MEMORY_STORE=$2; shift 2;;
    --reference-store) need_val "$1" $#; REFERENCE_STORE=$2; shift 2;;
    *) usage_die "unknown option $1";;
  esac
done

export PLAN_ARG
[ -n "$NAME" ] || { [ -n "$PROJECT" ] && NAME=$PROJECT-$ROLE; }
[ -n "$NAME" ] || usage_die "give NAME (<project>-<role>) or --project P [--role R]"
split_instance "$NAME"
# The project's stored answers (qargi project init) give the defaults; flags win.
PCFG=$DA_CONF/projects/$PROJECT.json
need_repo_url "$PROJECT" "provision $verb"
MEMBERS=''   # the role agents a lead may spawn, as a YAML list (only for ROLE=lead)
if [ -f "$PCFG" ] && [ "$ROLE" = lead ]; then
  jq -e '(.teams // {}) | length > 0' "$PCFG" >/dev/null || die "project $PROJECT defines no teams (qargi project show $PROJECT); a lead needs at least one"
  cfg() { jq -r "$1" "$PCFG"; }
  MODEL=${MODEL:-$(cfg '.lead.model')}; EFFORT=${EFFORT:-$(cfg '.lead.effort')}
  APT=''; SKILLS=''
  BUDGET=${BUDGET:-$(cfg '[.teams[].budget_cents // .budget_cents] | max')}
  MEMORY_STORE=${MEMORY_STORE:-$(cfg '.memory.memory_store // ""')}; REFERENCE_STORE=${REFERENCE_STORE:-$(cfg '.memory.reference_store // ""')}
  for m in $(jq -r '[.teams[].members[]] | unique[]' "$PCFG"); do
    mi=$(jq -c --arg n "$PROJECT-$m" '.[$n] // empty' "$REG" 2>/dev/null)
    [ -n "$mi" ] && [ "$(jq -r .location <<<"$mi")" = cloud ] || die "the team needs a registered cloud instance $PROJECT-$m: provision it first (qargi provision plan $PROJECT-$m)"
    MEMBERS+="    - {type: agent, id: $(jq -r .agent.id <<<"$mi"), version: $(jq -r '.agent.version_pinned // .agent.version' <<<"$mi")}"$'\n'
  done
elif [ -f "$PCFG" ] && is_base "$ROLE"; then
  # a base (worker, reviewer) needs no roles.<base> entry: it takes the project's budget and stores, and the skills of its class;
  # an entry, when the project has one, sets the model, effort and packages like any role's
  cfg() { jq -r --arg r "$ROLE" "$1" "$PCFG"; }
  MODEL=${MODEL:-$(cfg '.roles[$r].model // ""')}; EFFORT=${EFFORT:-$(cfg '.roles[$r].effort // ""')}
  [ -n "$APT_SET" ] || APT=$(cfg '(.roles[$r].apt // []) | join(" ")')
  BUDGET=${BUDGET:-$(cfg '.budget_cents')}
  SKILLS=$(jq -r --arg r "$ROLE" --argjson abil "$(class_abilities "$ROLE" "$PCFG")" '[(.roles[$r].skills // [])[], ($abil[] as $a | (.roles[$a].skills // [])[])] | unique | join(" ")' "$PCFG")
  MEMORY_STORE=${MEMORY_STORE:-$(cfg '.memory.memory_store // ""')}; REFERENCE_STORE=${REFERENCE_STORE:-$(cfg '.memory.reference_store // ""')}
elif [ -f "$PCFG" ]; then
  jq -e --arg r "$ROLE" '.roles[$r]' "$PCFG" >/dev/null || die "role '$ROLE' is not enabled for project $PROJECT (qargi project show $PROJECT)"
  cfg() { jq -r --arg r "$ROLE" "$1" "$PCFG"; }
  MODEL=${MODEL:-$(cfg '.roles[$r].model // ""')}; EFFORT=${EFFORT:-$(cfg '.roles[$r].effort')}
  [ -n "$APT_SET" ] || APT=$(cfg '.roles[$r].apt | join(" ")')
  BUDGET=${BUDGET:-$(cfg '.budget_cents')}; SKILLS=$(cfg '.roles[$r].skills | join(" ")')
  MEMORY_STORE=${MEMORY_STORE:-$(cfg '.memory.memory_store // ""')}; REFERENCE_STORE=${REFERENCE_STORE:-$(cfg '.memory.reference_store // ""')}
fi
# The environment is shared by the roles, so it holds the packages of every enabled role.
ENV_APT=$APT
[ ! -f "$PCFG" ] || [ -n "$APT_SET" ] || ENV_APT=$(jq -r '[.roles[].apt[]?] | unique | join(" ")' "$PCFG")
ENV_PIP='' ENV_GO=''
TOOLS_OFF=$(tools_off "$ROLE" "$PCFG")
if [ -f "$PCFG" ]; then
  ENV_PIP=$(jq -r '[.roles[].pip[]?] | unique | join(" ")' "$PCFG"); ENV_GO=$(jq -r '[.roles[].tools[]? | select(.kind == "go") | .name + "@" + .version] | unique | join(" ")' "$PCFG")
fi
if [ -z "$MODEL" ]; then   # the balanced model of the project's provider on the cloud surface (models.provider; no default, a project with none for it is refused with exit 2)
  _prov=$(project_provider "$PROJECT" cloud) || exit $?
  MODEL=$(pymod provider model "$_prov" cloud balanced) || die "models.provider '$_prov' has no descriptor (qargi provider list), or none for the cloud surface"
fi
if is_base "$ROLE"; then EFFORT=${EFFORT:-medium}; fi   # a base runs the balanced tier at medium effort until a session overrides it
EFFORT=${EFFORT:-high}; BUDGET=${BUDGET:-500}
case $BUDGET in ''|*[!0-9]*) usage_die "--budget CENTS must be a whole number";; esac
case $NETWORKING in unrestricted|limited) ;; *) usage_die "--networking unrestricted|limited";; esac
# a read-only role needs a read-only barrier on the cloud surface, or the project's recorded acceptance that there is none
[ "$(instance_class "$ROLE")" != read-only ] || barrier_guard cloud "$PROJECT"
ant_ok

# Project-level stores: attach the ones that exist, create the others.
find_store() {
  local l; l=$(ant beta:memory-stores list --max-items -1 2>/dev/null) || return 1
  jq -r --arg n "$1" 'select(.name==$n and (.archived_at // null)==null) | .id' <<<"$l" | head -1
}
if [ -n "$MEMORY_STORE" ]; then MEMID=$MEMORY_STORE; else MEMID=$(find_store "$PROJECT-memory") || die "cannot list memory stores; nothing was changed"; fi
if [ -n "$REFERENCE_STORE" ]; then REFID=$REFERENCE_STORE; else REFID=$(find_store "$PROJECT-reference") || die "cannot list memory stores; nothing was changed"; fi
# The environment is shared by the roles of a project: reuse it when it exists.
ENVID=$(ant beta:environments list --max-items -1 2>/dev/null | jq -r --arg n "$(res_name environment)" 'select(.name==$n and (.archived_at // null)==null) | .id' | head -1)
ENV_REF=./environment.yaml; [ -z "$ENVID" ] || ENV_REF=$ENVID
store_note() { # kind name id
  if [ -n "$3" ]; then echo "$1 store: attach existing store $3 (convention name $2)"; else echo "$1 store: create $2"; fi
}

W=$DA_STATE/provision/$NAME
D=$W/agents/$NAME
LOCK=$W/claude-lock.json

# The packs of a base: the union of what the packs render gives each ability of its class (a pack linked to several of them
# is attached once; a pack one ability opted out of stays out of that ability's share only).
render_class_packs() { # outdir
  local out=$1 a one n
  mkdir -p "$out/skills"; : > "$out/custom_skills.txt"; echo '[]' > "$out/mcp.json"
  for a in $(jq -r '.[]' <<<"$(class_abilities "$ROLE" "$PCFG")"); do
    one=$W/packs-out-$a; rm -rf "$one"
    "$here/packs.sh" packs render "$PROJECT" "$a" "$one" || die "an attached skill or tool failed its review (ability $a)"
    for n in $(cat "$one/custom_skills.txt"); do
      grep -qx -- "$n" "$out/custom_skills.txt" || { cp -r "$one/skills/$n" "$out/skills/$n"; echo "$n" >> "$out/custom_skills.txt"; }
    done
    jq -c -s '(.[0] + .[1]) | unique_by(.name)' "$out/mcp.json" "$one/mcp.json" > "$out/mcp.tmp" && mv "$out/mcp.tmp" "$out/mcp.json"
    rm -rf "$one"
  done
}

render() {
  local apt_list pip_list go_list sys
  # YAML flow list from the space-separated package names
  apt_list="[$(printf '%s' "$ENV_APT" | xargs -n1 2>/dev/null | paste -sd, - | sed 's/,/, /g')]"
  pip_list="[$(printf '%s' "$ENV_PIP" | xargs -n1 2>/dev/null | paste -sd, - | sed 's/,/, /g')]"
  go_list="[$(printf '%s' "$ENV_GO" | xargs -n1 2>/dev/null | paste -sd, - | sed 's/,/, /g')]"
  mkdir -p "$D"
  rm -rf "$W/packs-out"
  if is_base "$ROLE"; then render_class_packs "$W/packs-out"; else "$here/packs.sh" packs render "$PROJECT" "$ROLE" "$W/packs-out" || die "an attached skill or tool failed its review"; fi
  sys=$(agent_prompt "$ROLE" "$PROJECT") || die "could not build the system prompt of $ROLE"
  python3 -I - "$TPL" "$D" "$NAME" "$MODEL" "$EFFORT" "$apt_list" "$NETWORKING" "$BUDGET" "$sys" "$PROJECT" "${MEMID:+x}" "${REFID:+x}" "$SKILLS" "$W/packs-out" "$(res_name agent)" "$(res_name environment)" "$(res_name deployment)" "$MEMBERS" "$ROLE" "$ENV_REF" "$pip_list" "$go_list" "$TOOLS_OFF" <<'EOF'
import sys, pathlib
tpl, out, name, model, effort, apt, net, budget, system, project, have_mem, have_ref, skills, packs_out, agent_name, env_name, dep_name, members, role, env_ref, pip, go, tools_off = sys.argv[1:24]
import json, os, shutil
t = pathlib.Path(tpl); o = pathlib.Path(out)
res = []
if not have_mem: res.append("  - ./memory_store-recipes.yaml")
if not have_ref: res.append("  - ./memory_store-reference.yaml")
resources = ("resources:\n" + "\n".join(res)) if res else "resources: []"
sk = "".join("\n  - {type: anthropic, skill_id: %s, version: latest}" % x for x in skills.split())
custom = open(packs_out + "/custom_skills.txt").read().split() if os.path.exists(packs_out + "/custom_skills.txt") else []
mcp = json.load(open(packs_out + "/mcp.json")) if os.path.exists(packs_out + "/mcp.json") else []
sk += "".join("\n  - ./skills/%s" % n for n in custom)
skills_yaml = ("skills:" + sk) if sk else "skills: []"
mcp_servers = ("mcp_servers:" + "".join("\n  - {type: url, name: %s, url: %s}" % (json.dumps(t["name"]), json.dumps(t["url"])) for t in mcp)) if mcp else ""
mcp_tools = "".join("\n  - type: mcp_toolset\n    mcp_server_name: %s\n    default_config: {enabled: false}\n    configs:%s" % (json.dumps(t["name"]), "".join("\n      - {name: %s, enabled: true, permission_policy: {type: %s}}" % (json.dumps(k), v) for k, v in t["tools"].items())) for t in mcp)
vaults = sorted({v for t in mcp for v in t.get("vault_ids", [])})
vault_yaml = "vault_ids: [%s]" % ", ".join(vaults)
shutil.rmtree(out + "/skills", ignore_errors=True)
if os.path.isdir(packs_out + "/skills") and custom: shutil.copytree(packs_out + "/skills", out + "/skills")
sub = {"{{MCP_SERVERS}}": mcp_servers, "{{MCP_TOOLS}}": mcp_tools, "{{VAULT_IDS}}": vault_yaml, "{{SKILLS}}": skills_yaml, "{{PROJECT}}": project, "{{MULTIAGENT}}": ("multiagent:\n  type: coordinator\n  agents:\n" + members.rstrip("\n")) if members else "", "{{DESCRIPTION}}": ("Team lead for the qargi cloud backend of %s. Delegates one task to its role agents as threads, collects their reports, and never edits the repository." % project) if role == "lead" else "Task-scoped %s agent for the qargi cloud backend (one task, own clone, returns patches, never pushes)." % role, "{{ENVIRONMENT_REF}}": env_ref, "{{AGENT_NAME}}": agent_name, "{{ENV_NAME}}": env_name, "{{DEPLOYMENT_NAME}}": dep_name, "{{RESOURCES}}": resources, "{{NAME}}": name, "{{MODEL}}": model, "{{EFFORT}}": effort,
       "{{APT}}": apt, "{{PIP}}": pip, "{{GO}}": go, "{{NETWORKING}}": net, "{{BUDGET}}": budget,
       "{{NETWORKING_YAML}}": "{type: limited, allow_package_managers: true, allow_mcp_servers: true}" if net == "limited" else "{type: unrestricted}",
       "{{TOOL_CONFIGS}}": "".join("\n      - {name: %s, enabled: false}" % x for x in tools_off.split()) if tools_off.split() else " []"}
def r(src, dst, extra=None):
    s = (t / src).read_text()
    for k, v in {**sub, **(extra or {})}.items():
        s = s.replace(k, v)
    (o / dst).write_text(s)
r("agent.md.tmpl", "agent.md", {"{{SYSTEM}}": system})
if env_ref == "./environment.yaml": r("environment.yaml.tmpl", "environment.yaml")
else: (o / "environment.yaml").unlink(missing_ok=True)
if not have_mem: r("memory_store-recipes.yaml.tmpl", "memory_store-recipes.yaml")
if not have_ref: r("memory_store-reference.yaml.tmpl", "memory_store-reference.yaml")
r("deployment-standby.yaml.tmpl", "deployment-standby.yaml")
EOF
}

FILES=(agents/"$NAME"/deployment-standby.yaml)

# What apply would create: the rendered files, the stores it attaches, the budget.
plan_hash() {
  { find "$D" -type f -print0 | sort -z | xargs -0 cat; printf '%s|%s|%s|%s|%s|%s\n' "$MEMID" "$REFID" "$BUDGET" "$NAME" "$ENV_REF" "$ENV_APT"
    # a forced plan has its own token: only when set, so the tokens of plain plans are unchanged
    [ -z "$FORCE" ] || printf 'force\n'; } | plan_token
}

# The project's bootstrap command (qargi env show), printed as text for the owner to paste into the environment's setup script. It is
# only printed: the setup script lives with the cloud runtime, runs there before a session, and nothing here runs the command.
setup_note() {
  local cmd
  [ -f "$PCFG" ] && [ "$ROLE" != lead ] || return 0
  cmd=$(python3 -I "$here/env.py" show --project "$PROJECT" --json 2>/dev/null </dev/null | jq -r '.commands.bootstrap_command.command // empty' 2>/dev/null) || return 0
  [ -n "$cmd" ] || return 0
  echo "suggested setup script for the cloud environment (qargi does not run it; paste it into the environment's setup script yourself, after reading qargi env plan --project $PROJECT):"
  echo "    $cmd"
}

# What exists in the cloud by then stays there, so the verb goes on and ends non-zero with the list of what this host could not store.
LOST=''
store_id() { "$here/project.sh" set "$PROJECT" "memory.$1" "$2" >/dev/null || LOST+="; memory.$1 $2 in $PCFG"; }
all_stored() { [ -z "$LOST" ] || fail "$1, but this could not be recorded: ${LOST#; }"; }

# New stores get the canon layout and each enabled role's skeleton. The stores' ids are
# recorded in the project's stored answers so `qargi canon` finds them.
canonise() {
  if [ ! -f "$PCFG" ]; then
    echo "qargi: warning: no stored answers for $PROJECT, so the new stores are empty; run /qargi-project, then: qargi canon apply $PROJECT --approved \"...\"" >&2
    return 0
  fi
  [ -z "${store:-}" ] || store_id memory_store "$store"
  [ -z "${refstore:-}" ] || store_id reference_store "$refstore"
  QARGI_NESTED=1 "$here/canon.sh" apply "$PROJECT" --approved "provisioning $NAME" >/dev/null || echo "qargi: warning: could not bring the new stores to the canon" >&2
  local r
  for r in shared $(jq -r '.roles | keys[]' "$PCFG"); do
    QARGI_NESTED=1 "$here/canon.sh" seed-role "$PROJECT" --role "$r" --approved "provisioning $NAME" >/dev/null || echo "qargi: warning: could not seed role $r" >&2
  done
}

case $verb in
  plan)
    render
    echo "files rendered in $D"
    store_note memory "$PROJECT-memory" "$MEMID"
    store_note reference "$PROJECT-reference" "$REFID"
    tok=$(plan_hash)      # of the rendered files, before the dry run, as it always was
    setup_note
    if [ -n "$FORCE" ]; then
      echo "--force: the server's copy of any resource changed outside this config will be overwritten with this config"
      (cd "$W" && ant apply --dry-run -v --force --lock-file "$LOCK" "${FILES[@]}"); rc=$?
    else
      (cd "$W" && ant apply --dry-run -v --lock-file "$LOCK" "${FILES[@]}"); rc=$?
    fi
    # the token line in full is the last line, so qargi ... --json reads it; the exit status stays the dry run's
    echo "plan token: $tok   (apply with: --plan $tok --approved \"...\")"
    exit "$rc";;
  apply)
    need_asked
    [ -n "$APPROVED" ] || die "apply needs --approved \"<the user's go-ahead for the plan shown by: plan $NAME>\""
    render
    need_plan "$(plan_hash)"; audit_log provision-apply "$NAME${FORCE:+ force}"
    if [ -n "$FORCE" ]; then
      (cd "$W" && ant apply --yes --force --lock-file "$LOCK" "${FILES[@]}") || die "ant apply failed"
    else
      (cd "$W" && ant apply --yes --lock-file "$LOCK" "${FILES[@]}") || die "ant apply failed"
    fi
    key() { jq -r --arg k "$1" '.resources | to_entries[] | select(.key|test($k)) | .value.id' "$LOCK" | head -1; }
    if [ -n "$ENVID" ]; then   # the shared environment holds the packages of every enabled role
      cur=$(ant beta:environments retrieve --environment-id "$ENVID" </dev/null 2>/dev/null | jq -c '.config') || die "cannot read the shared environment $ENVID"
      lst() { printf '%s' "$1" | xargs -r -n1 2>/dev/null | jq -R . | jq -sc 'unique'; }
      new=$(jq -c --argjson a "$(lst "$ENV_APT")" --argjson p "$(lst "$ENV_PIP")" --argjson g "$(lst "$ENV_GO")" \
        '.packages.apt = ((.packages.apt // []) + $a | unique) | .packages.pip = ((.packages.pip // []) + $p | unique) | .packages.go = ((.packages.go // []) + $g | unique)' <<<"$cur")
      if [ "$new" != "$(jq -c . <<<"$cur")" ]; then
        ant beta:environments update --environment-id "$ENVID" --config "$new" </dev/null >/dev/null 2>&1 \
          || die "could not add the packages to the shared environment $ENVID"
      fi
    fi
    dep=$(key 'deployment-standby')
    [ -n "$dep" ] || die "deployment id not found in $LOCK"
    store=$MEMID; refstore=$REFID
    newstores=
    if [ -z "$store" ]; then store=$(key 'memory_store-recipes'); newstores=1; fi
    if [ -z "$refstore" ]; then refstore=$(key 'memory_store-reference'); newstores=1; fi
    if [ -n "$refstore" ] && [ -n "$store" ]; then
      # ant apply attaches a referenced store read-write; the reference store must be read-only.
      arr=$(jq -nc --arg r "$store" --arg f "$refstore" '[
        {type:"memory_store", memory_store_id:$r, access:"read_write", instructions:"Recipes: verified how-to facts. Read README.md first, load what the task needs. Write only under roles/<role>/."},
        {type:"memory_store", memory_store_id:$f, access:"read_only", instructions:"Development reference (rules, workflow, conventions, architecture). Read README.md first, then load only what the task needs. Read-only."}]')
      ant beta:deployments update --deployment-id "$dep" --resource "$arr" >/dev/null 2>&1 \
        || die "could not set the stores' access on the deployment; fix it before running a session"
    fi
    if [ -f "$PCFG" ]; then   # record the ids of attached stores too
      [ "$(jq -r '.memory.memory_store // ""' "$PCFG")" = "$store" ] || store_id memory_store "$store"
      [ "$(jq -r '.memory.reference_store // ""' "$PCFG")" = "$refstore" ] || store_id reference_store "$refstore"
    fi
    if [ -n "$newstores" ]; then canonise; fi
    "$here/registry.sh" init --location cloud --deployment "$dep" --name "$NAME" --no-session --asked "$ASKED" \
      || fail "the deployment $dep exists, but it is not registered as $NAME: run qargi instances init --location cloud --deployment $dep --name $NAME --no-session --asked \"...\"${LOST:+ (also not recorded: ${LOST#; })}"
    prompt_record "$NAME" || LOST+="; the hash of its prompt in $REG"   # the agent was created with the prompt rendered above
    all_stored "the deployment $dep exists and is registered as $NAME"
    echo "provisioned $NAME: deployment $dep (approved: $APPROVED)";;
  add-reference)
    need_asked; audit_log provision-add-reference "$NAME"
    [ -n "$APPROVED" ] || die "add-reference needs --approved \"<the user's go-ahead>\" (it creates a memory store and changes the deployment)"
    inst=$(jq -e --arg n "$NAME" '.[$n]' "$REG") || die "no instance named $NAME"
    dep=$(jq -r .deployment_id <<<"$inst")
    cur=$(ant beta:deployments retrieve --deployment-id "$dep" 2>/dev/null) || die "cannot read the deployment"
    desc=$(sed -n 's/^description: //p' "$TPL/memory_store-reference.yaml.tmpl")
    refstore=$(ant beta:memory-stores create --name "$PROJECT-reference" --description "$desc" 2>/dev/null | jq -r .id)
    [ -n "$refstore" ] && [ "$refstore" != null ] || die "could not create the reference store"
    arr=$(jq -c --arg f "$refstore" '.resources + [{type:"memory_store", memory_store_id:$f, access:"read_only", instructions:"Development reference (rules, workflow, conventions, architecture). Read README.md first, then load only what the task needs. Read-only."}]' <<<"$cur")
    ant beta:deployments update --deployment-id "$dep" --resource "$arr" >/dev/null 2>&1 || die "could not attach $refstore to the deployment (store created: $refstore)"
    new=$(ant beta:deployments retrieve --deployment-id "$dep" 2>/dev/null | jq -c '.resources')
    json_update "$REG" '.[$n].resources = $r' --arg n "$NAME" --argjson r "$new" || LOST+="; the resources of $NAME in $REG"
    store=''; canonise
    all_stored "the reference store $refstore exists and is attached to $dep"
    echo "reference store $refstore ($PROJECT-reference) created, brought to the canon and attached read-only to $dep (approved: $APPROVED)";;
  *) usage_die "usage: provision.sh plan|apply NAME [options]";;
esac

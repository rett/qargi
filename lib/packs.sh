#!/usr/bin/env bash
# Skills and tools ("packs"), one library with scope links: packs.sh skill|tool|packs VERB (usage: qargi help skill|tool|packs).
# Imported content is untrusted instructions: approved before it is stored; every change of the library holds CONF/packs/.lock.
case ${1:-}:${2:-} in packs:member-skills|packs:manifest|tool:lint|skill:lint) export DA_NOSETUP=1;; esac
# refused before lib.sh makes anything
case ${2:-} in -*) echo "qargi: ${1:-} ${2}: an option goes after the verb (qargi ${1:-} VERB ... ${2})" >&2; exit 2;; esac
. "$(dirname "$0")/lib.sh"

PACKS=$DA_CONF/packs; LINKS=$PACKS/links.json
KIND=${1:-}; VERB=${2:-}; shift 2 || true
if [ "$KIND:$VERB" = packs:manifest ]; then
  for _a in "$@"; do case $_a in --all|--json) ;; -*) usage_die "packs manifest [PROJECT ROLE | --all] [--json]: no option $_a";; esac; done
fi
COMPAT_ARG='' INSTALL='' USER_SCOPE='' RENDER_ONLY='' TARGET='' SCOPE='' PROJECT='' ROLE='' NAME='' REF='' SUBPATH='' APPROVED='' WORDLESS='' PLAN_ARG='' TOOL_LIST='' ARGS=()
ALL='' COMMIT='' REPLACE_LOCAL='' RESEARCH='' CAPABILITY='' SET_ORIGIN='' ONLINE='' JSON_OUT='' ARCHIVE='' PLAN_OUT='' FROM_RUN='' DRAFT='' REGISTRY_ENTRY=''
MEMBER_CHOICE=status RUNTIME_ARG=''
while [ $# -gt 0 ]; do
  case $1 in
    --scope) need_val "$1" $#; SCOPE=$2; shift 2;;
    --project) need_val "$1" $#; PROJECT=$2; shift 2;;
    --role) need_val "$1" $#; ROLE=$2; shift 2;;
    --name) need_val "$1" $#; NAME=$2; shift 2;;
    --ref) need_val "$1" $#; REF=$2; shift 2;;
    --path) need_val "$1" $#; SUBPATH=$2; shift 2;;
    --approved) need_val "$1" $#; APPROVED=$2 WORDLESS=; [ -n "$2" ] || WORDLESS=1; shift 2;;
    --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
    --asked) need_val "$1" $#; ASKED=$2; shift 2;;
    --compatible) need_val "$1" $#; COMPAT_ARG=$2; shift 2;;
    --target) need_val "$1" $#; TARGET=$2; shift 2;;
    --tool-list) need_val "$1" $#; TOOL_LIST=$2; shift 2;;
    --commit) need_val "$1" $#; COMMIT=$2; shift 2;;
    --research) need_val "$1" $#; RESEARCH=$2; shift 2;;
    --capability) need_val "$1" $#; CAPABILITY=$2; shift 2;;
    --set-origin) need_val "$1" $#; SET_ORIGIN=$2; shift 2;;
    --plan-out) need_val "$1" $#; PLAN_OUT=$2; shift 2;;
    --from-run) need_val "$1" $#; FROM_RUN=$2; shift 2;;
    --registry-entry) need_val "$1" $#; REGISTRY_ENTRY=$2; shift 2;;
    --runtime) [ "$KIND:$VERB" = skill:effective ] || usage_die "--runtime goes with qargi skill effective PROJECT ROLE"; need_val "$1" $#; RUNTIME_ARG=$2; shift 2;;
    --draft) DRAFT=1; shift;;
    --replace-local) REPLACE_LOCAL=1; shift;;
    --online) ONLINE=1; shift;;
    --all) [ "$KIND:$VERB" = packs:manifest ] || usage_die "unknown option $1"; ALL=1; shift;;
    --json) case $KIND:$VERB in packs:outdated|packs:check|packs:manifest|skill:lint) JSON_OUT=1; shift;; *) usage_die "unknown option $1";; esac;;
    --archive-unmanaged) ARCHIVE=1; shift;;
    --install) INSTALL=1; shift;;
    --enable|--disable) [ "$MEMBER_CHOICE" = status ] || usage_die "choose --enable or --disable, once"; MEMBER_CHOICE=${1#--}; shift;;
    --user) USER_SCOPE=1; shift;;
    '--render-only') RENDER_ONLY=1; shift;;   # internal (lib/local.sh)
    --*) usage_die "unknown option $1";;
    *) ARGS+=("$1"); shift;;
  esac
done

# blank --approved words are a usage error, never a plan; bin/qargi hands them on as the empty text
need_words() { [ -z "$WORDLESS" ] && { [ -z "$APPROVED" ] || [ -n "${APPROVED//[[:space:]]/}" ]; } || usage_die "--approved needs the owner's words; blanks are none (nothing was changed)"; }
need_words
export PLAN_ARG ASKED
[ -z "$DRAFT" ] || { [ "${KIND:-}:${VERB:-}" = tool:lint ] || { [ "${KIND:-}:${VERB:-}" = tool:import ] && [ -z "$FROM_RUN" ]; }; } \
  || usage_die "--draft goes with qargi tool lint FILE and qargi tool import FILE (a run draft always gets the draft rules)"
if [ "$KIND:$VERB" = tool:lint ]; then
  # read only and open to a member, so it runs before anything of the library, state or project is made
  [ "${#ARGS[@]}" = 1 ] || usage_die "usage: qargi tool lint FILE [--draft]"
  exec python3 -I "$(dirname "$(readlink -f "$0")")/tool_lint.py" "${ARGS[0]}" ${DRAFT:+--draft}
fi
if [ "$KIND:$VERB" = skill:lint ]; then
  [ "${#ARGS[@]}" = 1 ] || usage_die "usage: qargi skill lint DIR [--name NAME] [--json]"
  exec python3 -I "$(dirname "$(readlink -f "$0")")/skill_lint.py" "${ARGS[0]}" ${NAME:+--name "$NAME"} ${JSON_OUT:+--json}
fi
if [ "$KIND:$VERB" = packs:member-skills ]; then
  [ "${#ARGS[@]}" = 1 ] || usage_die "qargi packs member-skills PROJECT [--enable|--disable] [--plan TOKEN --approved WORDS]"
  [ "$MEMBER_CHOICE" != status ] || [ -z "$PLAN_ARG$APPROVED" ] || usage_die "member-skills status takes no plan or approval"
  # Native refusal applies even on a runtime with no qargi guard hook.
  mrc=0
  if [ -z "${QARGI_MEMBER_RUN:-}" ]; then
    python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 3)' "$(dirname "$0")" || mrc=$?
  fi
  case $mrc in
    3) ;;
    0) [ "$MEMBER_CHOICE" = status ] || die "packs member-skills mutation is not available in a member run";;
    *) echo "qargi: packs member-skills could not tell whether this is a member run (the check failed with status $mrc); refused before planning" >&2; exit 2;;
  esac
  plan=$(pymod member_skills plan "${ARGS[0]}" "$MEMBER_CHOICE") || exit $?
  jq -r '"member skills for \(.project): \(.old) -> \(.new)", (.roles[]? | "  role \(.role): \(.destination)", (.packs[] | "    \(.name) \(.approved) (included: \(.included))"))' <<<"$plan"
  jq -r '.config.inventory[]? | select(.status != "qualified" or .metadata != "valid") | "  role \(.role): \(.status), metadata \(.metadata) (\(.problems | join("; ")))"' <<<"$plan"
  [ "$MEMBER_CHOICE" != status ] || exit 0
  tok=$(printf '%s\n' "$plan" | plan_token)
  if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: --plan $tok --approved \"<the user's go-ahead>\")"; exit 0; fi
  need_plan "$tok"
  # Recomputed before the store: a stale approval cannot be reused.
  fresh=$(pymod member_skills plan "${ARGS[0]}" "$MEMBER_CHOICE") || exit $?
  [ "$fresh" = "$plan" ] || die "member skills plan changed; nothing stored"
  pymod gated_answers store "${ARGS[0]}" packs.member_skills "$(jq -c .new <<<"$plan")" || exit $?
  audit_log "packs:member-skills" "${ARGS[0]} $MEMBER_CHOICE: $APPROVED"
  exit 0
fi
[ "$MEMBER_CHOICE" = status ] || usage_die "--enable|--disable goes with packs member-skills"
COMPATPY=$(dirname "$(readlink -f "$0")")/packs_compat.py
CHECKPY=$(dirname "$(readlink -f "$0")")/packs_check.py
TXNPY=$(dirname "$(readlink -f "$0")")/packs_txn.py
# shellcheck disable=SC2034  # read by refuse (lib.sh) as the verb of the refusal
verb="$KIND $VERB"

# Native refusal in a member's run (its runtime may have no guard hook), before anything is read, planned or fetched.
# A test that cannot be made refuses too.
member_refuse() {
  local mrc=0
  if [ -z "${QARGI_MEMBER_RUN:-}" ]; then
    python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 3)' "$(dirname "$(readlink -f "$0")")" 2>/dev/null || mrc=$?
  fi
  [ "$mrc" != 3 ] || return 0
  echo "qargi: $KIND $VERB is not available in a member run; nothing was planned or changed" >&2
  refuse member-lead-verb
}
case $KIND:$VERB in
  skill:new|tool:new|skill:import|tool:import|skill:seal|tool:seal|skill:update|tool:update|skill:link|tool:link|skill:unlink|tool:unlink) member_refuse;;
  skill:remove|tool:remove|skill:enable|tool:enable|skill:disable|tool:disable|skill:accept|skill:unaccept) member_refuse;;
  packs:seed|packs:apply|packs:link|packs:unlink|packs:render|packs:load) member_refuse;;
  packs:check) [ -z "$ARCHIVE" ] || member_refuse;;
  packs:outdated) [ -z "$ONLINE" ] || member_refuse;;
esac

[ -z "$COMMIT$RESEARCH$CAPABILITY" ] || case $KIND:$VERB in skill:import|tool:import|skill:update|tool:update) ;; *) usage_die "--commit, --research and --capability go with qargi skill|tool import and update";; esac
[ -z "$SET_ORIGIN$REPLACE_LOCAL" ] || case $KIND:$VERB in skill:update|tool:update) ;; *) usage_die "--set-origin and --replace-local go with qargi skill|tool update";; esac
[ -z "$PLAN_OUT" ] || case $KIND:$VERB in skill:import|tool:import|skill:seal|tool:seal|skill:update|tool:update) ;; *) usage_die "--plan-out goes with qargi skill|tool import, seal and update";; esac
[ -z "$FROM_RUN" ] || case $KIND:$VERB in skill:import|tool:import) ;; *) usage_die "--from-run goes with qargi skill|tool import";; esac
[ -z "$REGISTRY_ENTRY" ] || [ "$KIND:$VERB" = tool:import ] || usage_die "--registry-entry goes with qargi tool import FILE"
[ -z "$JSON_OUT" ] || case $KIND:$VERB in
  packs:outdated|packs:manifest|skill:lint) ;;
  packs:check) [ -z "$TARGET$ARCHIVE" ] || usage_die "--json goes with qargi packs check PROJECT, without --target or --archive-unmanaged (the listing of the checkout is the document)";;
  *) usage_die "--json goes with qargi packs outdated, qargi packs manifest, qargi packs check PROJECT and qargi skill lint DIR";;
esac
[ -z "$ONLINE" ] || [ "$KIND:$VERB" = packs:outdated ] || [ "$KIND:$VERB" = tool:update ] || { [ "$KIND:$VERB" = tool:import ] && [ -n "$REGISTRY_ENTRY" ]; } \
  || usage_die "--online goes with qargi packs outdated, qargi tool update NAME (a registry origin) and qargi tool import FILE --registry-entry ID"
[ -z "$ARCHIVE" ] || [ "$KIND:$VERB" = packs:check ] || usage_die "--archive-unmanaged goes with qargi packs check PROJECT"

txn() {
  local v=$1; shift
  python3 -I "$TXNPY" "$v" "$@" --packs "$PACKS" --state "$DA_STATE" --conf "$DA_CONF" ${PLAN_ARG:+--plan "$PLAN_ARG"} ${APPROVED:+--approved "$APPROVED"} \
    ${ASKED:+--asked "$ASKED"} ${PLAN_OUT:+--plan-out "$PLAN_OUT"}
}
# Held on descriptor 7 until the script ends; lib/packs_txn.py takes the same lock.
lib_lock() {
  lock_open 7 "$PACKS/.lock"
  flock 7 || fail "cannot lock $PACKS/.lock"
  lock_ok 7 "$PACKS/.lock"
  python3 -I "$TXNPY" recover --held --packs "$PACKS" --state "$DA_STATE" --conf "$DA_CONF" || exit $?
}
phash() { python3 -I "$CHECKPY" hash "$1"; }

prov_of() { # only the parsed unlink verb may select cleanup
  local selector=render-runtime
  [ "${2:-}" != unlink ] || selector='skills-cleanup-runtime'
  PROV=$(pymod provider "$selector" "$1" "$TARGET") || exit $?; RTOP=$DA_STATE/render; RPRJ=$RTOP/$1; RLIVE=$RPRJ/$PROV
}
prov_need() {
  local prj=$1 would=$2 f; prov_of "$prj"; shift 2
  pymod provider require-skills "$PROV" --would "$would" --project "$prj" --render-context || exit $?
  for f; do pymod provider layout "$PROV" "$f" --would "$would" --project "$prj" --render-context >/dev/null || exit $?; done
}
case $KIND in skill|tool|packs) ;; *) usage_die "usage: packs.sh skill|tool|packs <verb> ...";; esac
[ -z "$TOOL_LIST" ] || case $KIND:$VERB in tool:import|tool:seal|tool:update) ;; *) usage_die "--tool-list FILE (the server's own tool listing) goes with qargi tool import, seal and update";; esac
# Changing a skill needs a present person: no environment variable stands in for the token.
need_token() {
  [ -n "${1:-}" ] || die "internal error: no plan token to check; nothing was changed"
  need_words
  need_plan "$1"
}

[ "$KIND:$VERB" = packs:manifest ] || { mkdir -p "$PACKS/skills" "$PACKS/tools"; [ -f "$LINKS" ] || echo '{"links":[]}' > "$LINKS"; }

item_path() { if [ "$1" = skill ]; then echo "$PACKS/skills/$2"; else echo "$PACKS/tools/$2.json"; fi; }
record_of() { if [ -d "$1" ]; then echo "$1/.pack.json"; else echo "${1%.json}.pack.json"; fi; }
compat_parse() {
  local j why
  case $1 in
    '['*) j=$(jq -cS 'if type == "array" then unique else . end' <<<"$1" 2>/dev/null) || j=$1;;
    *) j=$(jq -nc --arg s "$1" '$s | split(",") | map(gsub("^ +| +$"; "")) | unique');;
  esac
  why=$(python3 -I "$COMPATPY" valid "$j") || { echo "compatible_providers: $why" >&2; return 1; }
  printf '%s\n' "$j"
}
compat_need() {
  [ -n "${COMPAT_ARG:-}" ] || usage_die "$VERB needs --compatible LIST: the providers that can use this pack, runtime or family names separated by commas, or any (it is kept with the pack and approved with its content)"
  compat_parse "$COMPAT_ARG" || exit 1
}

review() { # compat-json: the declaration while the pack has no record (seed)
  local a=("$1" "$2")
  [ $# -lt 3 ] || a+=(--compat "$3")
  python3 -I "$CHECKPY" review "${a[@]}"
}

effective() {
  local off='[]'
  [ -f "$DA_CONF/projects/$1.json" ] && off=$(jq -c --arg r "$2" '.roles[$r].packs_off // []' "$DA_CONF/projects/$1.json")
  jq -r --arg p "$1" --arg r "$2" --argjson off "$off" '
    [.links[] | select((.scope=="user") or (.scope=="user-role" and .role==$r) or (.scope=="project" and .project==$p) or (.scope=="project-role" and .project==$p and .role==$r)) | .pack]
    | unique | map(select(. as $x | ($off | index($x)) | not)) | .[]' "$LINKS"
}

none_linked() {
  local r
  for r in $(jq -r '.roles | keys[]' "$DA_CONF/projects/$1.json" 2>/dev/null | grep -vx lead); do
    [ -z "$(effective "$1" "$r")" ] || return 1
  done
  return 0
}

# CP_OK: kind:name lines; CP_SKIP: kind<TAB>name<TAB>why. Only a pack that declares a list the provider is not on is skipped:
# a missing, undeclared or changed pack stays in CP_OK, so that it fails loudly where it is used.
compat_filter() {
  local kind a b c
  CP_OK=(); CP_SKIP=()
  while IFS=$'\t' read -r kind a b c; do
    case $kind in
      ok) CP_OK+=("$a");;
      skip) CP_SKIP+=("$a"$'\t'"$b"$'\t'"$c");;
    esac
  done < <(effective "$1" "$2" | python3 -I "$CHECKPY" filter "$1" "$3" "$PACKS" "$DA_CONF")
}
skip_say() {
  local x k n why
  for x in ${CP_SKIP[@]+"${CP_SKIP[@]}"}; do IFS=$'\t' read -r k n why <<<"$x"; echo "$1skipped $k $n: $why"; done
}

link_args() {
  case $SCOPE in
    user) jq -nc --arg k "$1" '{pack:$k, scope:"user"}';;
    user-role) valid_role "$ROLE" || usage_die "user-role scope needs --role (one of: $DA_ROLES)"; jq -nc --arg k "$1" --arg r "$ROLE" '{pack:$k, scope:"user-role", role:$r}';;
    project) [ -f "$DA_CONF/projects/$PROJECT.json" ] || usage_die "project scope needs --project with stored answers"; jq -nc --arg k "$1" --arg p "$PROJECT" '{pack:$k, scope:"project", project:$p}';;
    project-role) [ -f "$DA_CONF/projects/$PROJECT.json" ] && valid_role "$ROLE" || usage_die "project-role scope needs --project (with stored answers) and --role"
                  jq -nc --arg k "$1" --arg p "$PROJECT" --arg r "$ROLE" '{pack:$k, scope:"project-role", project:$p, role:$r}';;
    *) usage_die "--scope user|user-role|project|project-role";;
  esac
}

set_off() {
  "$(dirname "$0")/project.sh" set "$1" "roles.$2.packs_off" "$3" >/dev/null
}

rn_inputs() {
  local prj=$1 out=$2 roles r e rows
  [ -f "$DA_CONF/projects/$prj.json" ] || die "no stored answers for project '$prj'"
  if [ "${3:-}" = unlink ]; then
    # Removal needs identity and ownership facts, never the current library's loading or review facts.
    jq -n --arg p "$prj" --arg v "$PROV" --arg t "$TARGET" --arg s "$DA_STATE" --arg h "$HOME" \
      --arg c "$(jq -r '.repo.path // ""' "$DA_CONF/projects/$prj.json")" \
      '{project:$p, provider:$v, requested_target:$t, state:$s, home:$h, checkout:$c, packs:[], skipped:[]}' > "$out"
    return
  fi
  roles=$(jq -r '.roles | keys[]' "$DA_CONF/projects/$prj.json" | grep -vx lead)
  rows=''
  for r in $roles; do
    while IFS= read -r e; do [ -z "$e" ] || rows+="$r $e"$'\n'; done < <(effective "$prj" "$r")
  done
  # Lead-only instructions load through the skills render only; the members' MCP union stays as it is.
  while IFS= read -r e; do
    case $e in skill:*) [[ $rows == *" $e"$'\n'* ]] || rows+="lead $e"$'\n';; esac
  done < <(effective "$prj" lead)
  : > "$out.rows"
  printf '%s' "$rows" | python3 -I "$CHECKPY" rows "$PACKS" "$out.rows"
  jq -s --arg p "$prj" --arg v "$PROV" --arg t "$TARGET" --arg s "$DA_STATE" --arg h "$HOME" --arg c "$(jq -r '.repo.path // ""' "$DA_CONF/projects/$prj.json")" --argjson none "$(jq -c '.packs.none == true' "$DA_CONF/projects/$prj.json")" '
    {project:$p, provider:$v, requested_target:$t, state:$s, home:$h, checkout:$c, packs_none:$none,
     packs: (group_by(.kind+":"+.name) | map({kind:.[0].kind, name:.[0].name, path:.[0].path, sha256:.[0].sha256, approved:.[0].approved,
                                              review_ok:.[0].review_ok, exists:.[0].exists, compatible_providers:.[0].compatible_providers, roles:(map(.role)|unique)})),
     skipped: []}' "$out.rows" > "$out"
  rm -f "$out.rows"
  python3 -I "$COMPATPY" render-inputs "$out" || exit $?
}
# strict_hash counts links, modes and empty directories; content_hash, the approval hash, does not see them.
au_inputs() {
  local cc=$1 out=$2
  python3 -I "$(dirname "$(readlink -f "$0")")/packs_audit.py" scan "$cc" "$out.scan" || return 1
  python3 -I "$CHECKPY" audit "$PACKS" "$cc" "$out.scan" "$out" || { rm -f "$out.scan"; return 1; }
  rm -f "$out.scan"
}
au_report() {
  if au_inputs "$1" "$2/au.json"; then python3 -I "$(dirname "$(readlink -f "$0")")/packs_audit.py" report "$2/au.json"
  else echo "skills a session would load: cannot be listed"; return 0; fi
}
rn_launch() {
  local c rc=0
  c=$(pymod provider launch "$PROV" "$1" --project "${ARGS[0]}" 2>"$RN_W/launch.err") || rc=$?
  case $rc in
    0) echo "launch: $c";;
    3) echo "launch: none: the definition of $PROV gives no command that starts a session on the render (session.launch)";;
    *) cat "$RN_W/launch.err" >&2; exit "$rc";;
  esac
}
rn_cleanup() {
  local st
  if [ -n "${RN_W:-}" ]; then
    st=$(jq -r '.stage // empty' "$RN_W/token.stage" 2>/dev/null)
    [ -z "$st" ] || [ "$(dirname "$st")" != "${RPRJ:-}" ] || rm -rf "$st"
    rm -rf "$RN_W"
  fi
  [ -z "${RN_LK:-}" ] || rm -f "$RN_LK"
}
rn_lock() { # the lock file is removed at exit, so the inode is checked again
  RN_LK=$RTOP/.$1.lock
  while :; do
    [ ! -L "$RN_LK" ] || rm -f "$RN_LK"
    lock_open 9 "$RN_LK"
    flock 9 || die "cannot lock $RN_LK"
    lock_held 9 "$RN_LK" && break
  done
}

rt_say() {
  local rt='' pv
  if [ -n "${1:-}" ] && pv=$(pymod provider of "$1" --conf "$DA_CONF" --surface local 2>/dev/null </dev/null); then rt=$(pymod provider layout "$pv" render_target 2>/dev/null </dev/null) || rt=''; fi
  echo "--target is ${rt:-the render target of the provider of the project} (or managed-agents / none for a cloud instance); check needs --target ${rt:-that target}"
}
rt_main() {
  local prj=${ARGS[0]:-}
  [ -n "$TARGET" ] || die "$(rt_say "$prj")"
  [ -n "$prj" ] || usage_die "$1 --target $TARGET needs PROJECT"
  prov_of "$prj"
  pymod provider layout "$PROV" render_target --would "render the project's packs for a local session" --project "$prj" --render-context >/dev/null || exit $?
  rn_main "$1"
}
rn_main() {
  local prj=${ARGS[0]:-} PY tok live
  [ -n "$prj" ] || usage_die "$1 --target $TARGET needs PROJECT"
  PY=$(dirname "$(readlink -f "$0")")/packs_render.py
  RN_W=$(mktemp -d); RN_LK=''; trap rn_cleanup EXIT
  rn_inputs "$prj" "$RN_W/in.json"
  live=$RLIVE
  [ "$1" = check ] || prov_need "$prj" "render the project's packs for a local session" project_skills_dir
  if [ "$1" = check ]; then
    local rc=0
    prov_need "$prj" "list the skills a session would load" project_skills_dir
    [ "$(jq -r '.packs.none == true' "$DA_CONF/projects/$prj.json")" = true ] || ! none_linked "$prj" || echo "no pack is linked to any role of $prj (qargi skill link NAME --scope project --project $prj)"
    python3 -I "$PY" check "$RN_W/in.json" || rc=1
    [ -n "$RENDER_ONLY" ] || au_report "$RN_W/in.json" "$RN_W" || rc=1
    exit $rc
  fi
  python3 -I "$PY" prep "$RN_W/in.json" || exit 1
  rn_lock "$prj"
  python3 -I "$PY" plan "$RN_W/in.json" "$RN_W/token" || exit 1
  tok=$(cat "$RN_W/token")
  if [ -z "$APPROVED" ]; then
    echo "plan token: $tok   (apply with: --plan $tok --approved \"<the user's go-ahead>\")"; exit 0
  fi
  need_token "$tok"
  audit_log "packs-apply-$TARGET" "$prj $tok"
  python3 -I "$PY" swap "$RN_W/in.json" "$RN_W/token.stage" "$tok" || exit 1
  echo "applied: $live"; rn_launch "$live"
  exit 0
}

cl_inputs() {
  local prj=$1 out=$2 co sk d n kids='[]'
  rn_inputs "$prj" "$out.cc" "$3"
  if [ "$3" = unlink ]; then
    jq '. + {kids:[]}' "$out.cc" > "$out"; rm -f "$out.cc"
    return
  fi
  co=$(jq -r .checkout "$out.cc"); sk=$co/$(pymod provider layout "$PROV" project_skills_dir --project "$prj" --render-context)
  if [ -n "$co" ] && [ -d "$(dirname "$sk")" ] && [ ! -L "$(dirname "$sk")" ] && [ -d "$sk" ] && [ ! -L "$sk" ]; then
    while IFS= read -r -d '' d; do
      [ -f "$d/SKILL.md" ] || continue
      n=$(basename "$d")
      kids=$(jq -c --arg n "$n" --argjson l "$([ -d "$PACKS/skills/$n" ] && echo true || echo false)" '. + [{name:$n, in_library:$l}]' <<<"$kids")
    done < <(find "$sk" -mindepth 1 -maxdepth 1 -type d -print0)
  fi
  jq --argjson k "$kids" '. + {kids:$k}' "$out.cc" > "$out"; rm -f "$out.cc"
}
cl_main() {
  local prj=${ARGS[0]:-} PY tok
  [ -n "$prj" ] || usage_die "packs $1 needs PROJECT"
  valid_project "$prj" || die "not a project name: $prj"
  PY=$(dirname "$(readlink -f "$0")")/packs_link.py
  if [ "$1" = unlink ]; then prov_of "$prj" "$1"
  else prov_need "$prj" "link the checkout's skills directory to the render" project_skills_dir; fi
  RN_W=$(mktemp -d); RN_LK=''; trap rn_cleanup EXIT
  # the render's own lock; without a render directory there is nothing to race with
  if [ -d "$RTOP" ] && [ ! -L "$RTOP" ]; then rn_lock "$prj"; fi
  cl_inputs "$prj" "$RN_W/in.json" "$1"
  jq -r '.skipped[]? | "skipped \(.kind) \(.name): \(.why)"' "$RN_W/in.json"
  python3 -I "$PY" plan "$1" "$RN_W/in.json" "$RN_W/token" || exit 1
  [ "$1" = unlink ] || [ -n "$APPROVED" ] || au_report "$RN_W/in.json" "$RN_W" || true
  [ -s "$RN_W/token" ] || exit 0   # already linked: no plan, no token
  tok=$(cat "$RN_W/token")
  if [ -z "$APPROVED" ]; then
    echo "plan token: $tok   (apply with: --plan $tok --approved \"<the user's go-ahead>\")"; exit 0
  fi
  need_token "$tok"
  audit_log "packs-$1" "$prj $tok"
  python3 -I "$PY" apply "$1" "$RN_W/in.json" "$tok" || exit 1
  exit 0
}

# One lock for accepted.json, which every project shares. The --approved text is stored, not verified.
ac_main() {
  local prj=${ARGS[0]:-} name=${ARGS[1]:-} scope=project who tok hash real shown AUPY ACC rec binding
  [ "$KIND" = skill ] || die "$1 is for skills: qargi skill $1 PROJECT NAME"
  [ -n "$prj" ] && [ -n "$name" ] || usage_die "skill $1 needs PROJECT NAME"
  valid_project "$prj" || die "not a project name: $prj"
  # [[ =~ ]] anchors at the end of the string; grep -E '$' would accept a trailing newline
  { [[ $name =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] && [[ $name != *$'\n'* ]]; } || die "not a skill name: $name"
  [ -z "$USER_SCOPE" ] || scope=user
  who=$scope; [ "$scope" = user ] || who=project:$prj
  if [ "$1" = accept ]; then prov_need "$prj" "audit the skills a session would load" project_skills_dir
  else PROV=$(project_provider "$prj" local 2>/dev/null) || PROV=''; fi
  AUPY=$(dirname "$(readlink -f "$0")")/packs_audit.py; ACC=$PACKS/accepted.json
  RN_W=$(mktemp -d); RN_LK=''; trap rn_cleanup EXIT
  lock_open 8 "$ACC.lock"
  flock 8 || die "cannot lock $ACC.lock"
  lock_ok 8 "$ACC.lock"
  if [ "$1" = accept ]; then
    rn_inputs "$prj" "$RN_W/cc.json"
    au_inputs "$RN_W/cc.json" "$RN_W/au.json" || exit 1
    python3 -I "$AUPY" target "$RN_W/au.json" "$name" "$scope" "$RN_W/target.json" || exit 1
    hash=$(jq -r .hash "$RN_W/target.json"); real=$(jq -r .real "$RN_W/target.json"); shown=$(jq -r .path "$RN_W/target.json")
    echo "== review of skill $name at $(printf '%s' "$shown" | tr -d '\000-\037\177')"
    review skill "$real" || echo "note: the review has FAIL findings; accepting takes the skill as it is, qargi does not store or change it"
    binding=$(jq -cS .render_binding "$RN_W/target.json")
    tok=$(printf 'skill-accept|%s|%s|%s|%s|%s|%s' "$prj" "$PROV" "$who" "$name" "$hash" "$binding" | plan_token --basis "accept:name" --verb "skill accept" --target "$prj:$name")
  else
    rec=$(python3 -I "$AUPY" acceptance "$ACC" "$scope" "$prj" "$name" ${TARGET:+--target "$TARGET"}) || exit 1
    hash=$(jq -r .sha256 <<<"$rec")
    PROV=$(jq -r '.provider // ""' <<<"$rec")
    echo "unaccept plan for $prj: remove the acceptance of skill $name ($who, runtime ${PROV:-unowned}, content $hash)"
    echo "  accepted at $(jq -r '.at // "?"' <<<"$rec") from $(jq -r '.path // "?"' <<<"$rec"), approved: $(jq -r '.approved // ""' <<<"$rec")"
    echo "  the skill itself is not touched; qargi lists it as unmanaged again."
    binding=$(jq -r .record_binding <<<"$rec")
    tok=$(printf 'skill-unaccept|%s|%s|%s|%s|%s|%s' "$prj" "$PROV" "$who" "$name" "$hash" "$binding" | plan_token --basis "unaccept:name" --verb "skill unaccept" --target "$prj:$name")
  fi
  if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: --plan $tok --approved \"<the user's go-ahead>\")"; exit 0; fi
  need_token "$tok"
  audit_log "skill-$1" "$prj $name $hash $who $tok"
  if [ "$1" = accept ]; then
    python3 -I "$AUPY" store accept "$ACC" "$scope" "$prj" "$name" "$hash" "$shown" "$APPROVED" "$(now)" ${TARGET:+--target "$TARGET"} || exit 1
    echo "accepted skill $name (content $hash) for $([ "$scope" = user ] && echo every project || echo "project $prj"); qargi skill unaccept $prj $name${USER_SCOPE:+ --user}${TARGET:+ --target $TARGET} undoes it"
  else
    python3 -I "$AUPY" store unaccept "$ACC" "$scope" "$prj" "$name" ${TARGET:+--target "$TARGET"} || exit 1
    echo "unaccepted skill $name ($who)"
  fi
  exit 0
}

case $VERB in accept|unaccept) ac_main "$VERB";; esac

inv_main() {
  local prj=${ARGS[0]:-} AUPY tok
  [ -n "$prj" ] || usage_die "packs check PROJECT [--archive-unmanaged], or packs check --target T PROJECT"
  valid_project "$prj" || die "not a project name: $prj"
  [ -f "$DA_CONF/projects/$prj.json" ] || die "no stored answers for project '$prj'"
  [ -n "$ARCHIVE" ] || [ -z "$PLAN_ARG$APPROVED" ] || usage_die "packs check PROJECT reads only: --plan and --approved go with --archive-unmanaged"
  AUPY=$(dirname "$(readlink -f "$0")")/packs_audit.py
  RTOP=$DA_STATE/render
  RN_W=$(mktemp -d); RN_LK=''; trap rn_cleanup EXIT
  # listing makes no directory in the state
  if [ -n "$ARCHIVE" ] || [ -d "$RTOP" ]; then mkdir -p "$RTOP" || fail "cannot make $RTOP"; rn_lock "$prj"; fi
  jq -n --arg p "$prj" --arg c "$(jq -r '.repo.path // ""' "$DA_CONF/projects/$prj.json")" --arg s "$DA_STATE" --arg h "$HOME" --arg f "$DA_CONF" \
    '{project:$p, checkout:$c, state:$s, home:$h, conf:$f}' > "$RN_W/inv.json"
  if [ -z "$ARCHIVE" ]; then python3 -I "$AUPY" inventory "$RN_W/inv.json" ${JSON_OUT:+--json}; exit $?; fi
  python3 -I "$AUPY" archive-plan "$RN_W/inv.json" "$RN_W/token" || exit $?
  tok=$(cat "$RN_W/token")
  [ -n "$tok" ] || exit 0
  if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: --plan $tok --approved \"<the owner's words after reading the list>\")"; exit 0; fi
  need_token "$tok"
  audit_log packs-archive-unmanaged "$prj $tok"
  python3 -I "$AUPY" archive-apply "$RN_W/inv.json" "$tok" "$APPROVED"; exit $?
}

if [ "$KIND" = packs ]; then
  case $VERB:$TARGET in
    link:*|unlink:*) cl_main "$VERB";;
    apply:|apply:managed-agents) ;;
    apply:none) die "$(rt_say "${ARGS[0]:-}")";;
    check:) inv_main;;
    apply:*|check:*) [ -z "$ARCHIVE" ] || usage_die "--archive-unmanaged goes with packs check PROJECT, without --target"; rt_main "$VERB";;
  esac
  case $VERB in
    manifest)
      # packs_manifest.py filters by itself, reading records through descriptors: compat_filter would open each by its path.
      case ${#ARGS[@]} in
        0) ;;
        2) [ -z "$ALL" ] || usage_die "packs manifest takes PROJECT ROLE or --all, not both";;
        *) usage_die "packs manifest [PROJECT ROLE | --all] [--json]";;
      esac
      [ -z "$TARGET$PLAN_ARG$APPROVED$SCOPE$PROJECT$ROLE$NAME$COMPAT_ARG$INSTALL$USER_SCOPE" ] || usage_die "packs manifest takes only PROJECT ROLE or --all, and --json"
      MANIFESTPY=$(dirname "$(readlink -f "$0")")/packs_manifest.py
      [ "${#ARGS[@]}" != 0 ] || exec python3 -I "$MANIFESTPY" "$PACKS" ${JSON_OUT:+--json}
      valid_project "${ARGS[0]}" || usage_die "not a project name: ${ARGS[0]}"
      [ -f "$DA_CONF/projects/${ARGS[0]}.json" ] || fail "no stored answers for project '${ARGS[0]}'"
      valid_role "${ARGS[1]}" || usage_die "not a role: ${ARGS[1]}"
      exec python3 -I "$MANIFESTPY" "$PACKS" ${JSON_OUT:+--json} --scope "${ARGS[0]}" "${ARGS[1]}" --conf "$DA_CONF";;
    outdated)
      [ "${#ARGS[@]}" -le 1 ] || usage_die "packs outdated [PROJECT] [--online] [--json]"
      [ -z "${ARGS[0]:-}" ] || valid_project "${ARGS[0]}" || die "not a project name: ${ARGS[0]}"
      txn outdated ${ARGS[0]:+--project "${ARGS[0]}"} ${ONLINE:+--online} ${JSON_OUT:+--json}; exit $?;;
    render)
      PRJ=${ARGS[0]:-}; ROL=${ARGS[1]:-}; OUT=${ARGS[2]:-}; [ -n "$OUT" ] || usage_die "render needs PROJECT ROLE OUTDIR"
      rm -rf "$OUT"; mkdir -p "$OUT/skills"; : > "$OUT/custom_skills.txt"; echo '[]' > "$OUT/mcp.json"; : > "$OUT/packs.tsv"
      compat_filter "$PRJ" "$ROL" cloud; skip_say "note: " >&2
      # rendered from the verified generation, a copy read once: a later change of the library reaches nothing
      for e in ${CP_OK[@]+"${CP_OK[@]}"}; do
        k=${e%%:*}; n=${e#*:}
        SNAP=$(python3 -I "$TXNPY" snapshot "$k" "$n" --packs "$PACKS" --state "$DA_STATE" --verb "packs render") || exit $?
        if [ "$k" = skill ]; then h=$(jq -r '.sha256 // ""' "$SNAP/$n/.pack.json"); else h=$(jq -r '.sha256 // ""' "$SNAP/$n.pack.json"); fi
        printf '%s\t%s\t%s\n' "$k" "$n" "$h" >> "$OUT/packs.tsv"
        if [ "$k" = skill ]; then
          cp -r "$SNAP/$n" "$OUT/skills/$n" && rm -f "$OUT/skills/$n/.pack.json" || fail "could not copy skill $n into the render $OUT; the render is incomplete, do not upload it"
          echo "$n" >> "$OUT/custom_skills.txt" || fail "could not write $OUT/custom_skills.txt; the render is incomplete, do not upload it"
        else
          { jq -c --slurpfile t "$SNAP/$n.json" '. + $t' "$OUT/mcp.json" > "$OUT/mcp.json.tmp" && mv "$OUT/mcp.json.tmp" "$OUT/mcp.json"; } \
            || fail "could not add tool $n to the render $OUT; the render is incomplete, do not upload it"
        fi
      done
      # The lead's GitHub tool is a fixed allowlist: merges are asked of the person and nothing is destructive.
      if [ "$ROL" = lead ] && [ "$(jq -r '.lead.push.cloud // "none"' "$DA_CONF/projects/$PRJ.json" 2>/dev/null)" = branches ]; then
        vid=$(jq -r '.lead.push.vault_id // ""' "$DA_CONF/projects/$PRJ.json")
        [ -n "$vid" ] || die "the lead has a cloud push grant but no vault: run qargi credential setup lead-push $PRJ"
        gt=$(dirname "$(readlink -f "$0")")/../provision/templates/github-lead.json; [ -f "$gt" ] || gt=$(dirname "$(readlink -f "$0")")/provision/templates/github-lead.json
        jq -c --arg v "$vid" --slurpfile g "$gt" '. + [($g[0] + {vault_ids: [$v]})]' "$OUT/mcp.json" > "$OUT/mcp.json.tmp" && mv "$OUT/mcp.json.tmp" "$OUT/mcp.json"
        if [ "$(jq -r '.lead.push.merge // "ask"' "$DA_CONF/projects/$PRJ.json")" = never ]; then
          jq -c 'map(if .name == "github" then del(.tools.merge_pull_request) else . end)' "$OUT/mcp.json" > "$OUT/mcp.json.tmp" && mv "$OUT/mcp.json.tmp" "$OUT/mcp.json"
        fi
      fi;;
    seed)
      ROOT=$(dirname "$(dirname "$(readlink -f "$0")")"); SHIP=$ROOT/packs
      [ -f "$SHIP/baseline.json" ] || die "no baseline packs shipped at $SHIP"
      jq -e '.schema == 1 and (.packs | type == "array")' "$SHIP/baseline.json" >/dev/null 2>&1 || die "$SHIP/baseline.json is not a baseline manifest"
      # a name given twice would install the first before the second failed
      dup=$(jq -r '[.packs[].name] | group_by(.) | map(select(length > 1) | .[0]) | first // empty' "$SHIP/baseline.json")
      [ -z "$dup" ] || fail "$SHIP/baseline.json names the pack $dup more than once: a name is unique across skills, tools, media and generators; nothing was planned"
      SRC="qargi-baseline $(cat "$ROOT/VERSION" 2>/dev/null || echo unknown)"
      # planned under the library lock, so what is stored is what was planned
      [ -z "$APPROVED$INSTALL" ] || lib_lock
      ST=() PL=() NOTE='' CMP=()   # ST: "kind|name|status|hs|old" in manifest order; PL: add/update plan lines; CMP: the declaration of each, in the same order
      cmp_of() { local x; for x in "${CMP[@]}"; do [ "${x%% *}" != "$1" ] || { jq -r 'join(",")' <<<"${x#* }"; return; }; done; }
      sub_of() { case $1 in medium) echo media;; generator) echo generators;; *) echo skills;; esac; }
      rows=$(jq -r '.packs[] | [.kind, .name, (.compatible_providers | if type == "array" then unique else . end | tojson)] | @tsv' "$SHIP/baseline.json") || true
      facts=$(python3 -I "$CHECKPY" shipped "$SHIP" "$PACKS" <<<"$rows" 2>/dev/null) || facts=''   # without it each pack is asked about on its own
      while IFS=$'\t' read -r k n c; do
        IFS=' ' read -r sound hs had <&3 || sound=no
        case $k in skill) top=SKILL.md;; medium) top=medium.json;; generator) top=generator.json;; *) die "the baseline manifest names a $k pack ($n); only skills, media and generators are shipped";; esac
        valid_slug "$n" || die "the baseline manifest names '$n', not a pack name"
        [ "$sound" = ok ] || { c=$(jq -cS 'if type == "array" then unique else . end' <<<"$c" 2>/dev/null) && python3 -I "$COMPATPY" valid "$c" >/dev/null; } || die "the baseline manifest gives the pack $n no valid compatible_providers (a list of runtime or family names, or [\"any\"])"
        D=$SHIP/$(sub_of "$k")/$n; [ -f "$D/$top" ] || die "the shipped pack $n is missing at $D"
        [ "$sound" = ok ] || review "$k" "$D" "$c" >/dev/null 2>&1 || die "the shipped pack $n fails its review (qargi skill show cannot reach it; run it through review by hand)"
        [ "$sound" = ok ] || { had=-; hs=$(python3 -I "$TXNPY" hash "$D" --compat "$c") || exit 1; }
        P=$PACKS/$(sub_of "$k")/$n; old=''; CMP+=("$n $c")
        other=''; for x in skills media generators; do [ "$x" = "$(sub_of "$k")" ] || [ ! -e "$PACKS/$x/$n" ] || other=1; done
        if [ -e "$PACKS/tools/$n.json" ] || [ -n "$other" ]; then
          st=belongs
        elif [ ! -e "$P" ]; then st=add
        else
          rec=$P/.pack.json; src=$(jq -r '.source // ""' "$rec" 2>/dev/null); old=$had; [ "$old" != - ] || old=$(phash "$P")
          case $src in
            qargi-baseline*)
              if [ "$(jq -r '.shipped // ""' "$rec")" != "$old" ] || [ "$(jq -r '.sha256 // ""' "$rec")" != "$old" ]; then st=edited
              elif [ "$old" = "$hs" ]; then st=current
              else st=update; fi;;
            *) st=belongs;;
          esac
        fi
        ST+=("$k|$n|$st|$hs|$old")
      done 3<<<"$facts" < <([ -z "$rows" ] || printf '%s\n' "$rows")
      for e in "${ST[@]}"; do
        IFS='|' read -r k n st hs old <<<"$e"
        case $st in
          add) PL+=("$(printf '%-8s %s %s (content %s)  compatible_providers %s' add "$k" "$n" "$hs" "$(cmp_of "$n")")");;
          update)
            lk=$(jq -r --arg k "$k:$n" '[.links[] | select(.pack==$k) | .scope + (if .project then ":"+.project else "" end) + (if .role then "/"+.role else "" end)] | join(", ")' "$LINKS")
            PL+=("$(printf '%-8s %s %s (content %s -> %s; links: %s)  compatible_providers %s' update "$k" "$n" "$old" "$hs" "${lk:-none}" "$(cmp_of "$n")")");;
        esac
        case $st in
          current) [ -n "$INSTALL" ] || printf '%-8s %s %s\n' current "$k" "$n";;
          edited) [ -n "$INSTALL" ] || printf '%-8s %s %s: edited in your library (content %s; shipped %s)\n' kept "$k" "$n" "$old" "$hs"; NOTE=1;;
          belongs) [ -n "$INSTALL" ] || printf '%-8s %s %s: the name belongs to a pack you created or imported\n' kept "$k" "$n"; NOTE=1;;
        esac
      done
      seed_one() { # under the library lock the verb holds since it planned
        local k=$1 n=$2 hs=$3 x
        python3 -I "$TXNPY" seed-one "$n" "$SHIP/$(sub_of "$k")/$n" --kind "$k" --held --compat "$(for x in "${CMP[@]}"; do [ "${x%% *}" != "$n" ] || echo "${x#* }"; done)" \
          --source "$SRC" --version "$(cat "$ROOT/VERSION" 2>/dev/null || echo unknown)" --hash "$hs" --detail "$4" --packs "$PACKS" --state "$DA_STATE" --conf "$DA_CONF" || exit $?
      }
      if [ -n "$INSTALL" ]; then
        names=''
        for e in "${ST[@]}"; do
          IFS='|' read -r k n st hs old <<<"$e"
          [ "$st" = add ] || continue
          printf '%-8s %s %s (content %s)\n' add "$k" "$n" "$hs"; seed_one "$k" "$n" "$hs" install; names="$names $n"
          echo "seeded $k $n (content $hs)"
        done
        for e in "${ST[@]}"; do
          case $e in *"|update|"*) NOTE=1;; esac
        done
        if [ -n "$NOTE" ]; then echo "note: newer shipped versions: run qargi packs seed"; fi
        [ -n "$names" ] || [ -n "$NOTE" ] || echo "nothing to seed"
        exit 0
      fi
      if [ ${#PL[@]} -eq 0 ]; then echo "nothing to seed"; exit 0; fi
      printf '%s\n' "${PL[@]}"
      tok=$(printf '%s\n' "${PL[@]}" | sort | plan_token)
      if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: --plan $tok --approved \"<the user's go-ahead>\")"; exit 0; fi
      need_token "$tok"
      reached=''
      for e in "${ST[@]}"; do
        IFS='|' read -r k n st hs old <<<"$e"
        case $st in add|update) ;; *) continue;; esac
        if [ "$st" = update ]; then
          reached="$reached $(jq -r --arg k "$k:$n" --arg all "$(ls "$DA_CONF/projects" 2>/dev/null | sed -n 's/\.json$//p' | paste -sd' ')" \
            '.links[] | select(.pack==$k) | if .scope=="project" or .scope=="project-role" then .project else ($all | split(" ")[]) end' "$LINKS" | paste -sd' ')"
        fi
        seed_one "$k" "$n" "$hs" "$tok"; echo "seeded $k $n (content $hs)"
      done
      for prj in $(printf '%s\n' $reached | sort -u); do
        rt=$(pymod provider layout "$(pymod provider of "$prj" --conf "$DA_CONF" --surface local 2>/dev/null)" render_target 2>/dev/null) && echo "next: qargi packs apply --target $rt $prj"
        [ ! -f "$REG" ] || jq -r --arg p "$prj" 'to_entries[] | select(.value.location=="cloud" and (.key | startswith($p + "-"))) | .key' "$REG" \
          | while read -r inst; do echo "next: qargi packs apply $inst"; done
      done
      exit 0;;
    load)
      PRJ=${PROJECT:-$(infer_project)}; ROL=$ROLE; LN=${ARGS[0]:-}
      [ -n "$PRJ" ] || usage_die "load: name the project with --project P (none was inferred from here)"
      valid_role "$ROL" || usage_die "load: --role is one of: $DA_ROLES"
      vet() { # sets S, the pack in its verified generation: it outlives this command, and a library edit does not reach it
        local g
        g=$(python3 -I "$TXNPY" snapshot "$1" "$2" --packs "$PACKS" --state "$DA_STATE" --verb "packs load") || exit $?
        S=$g/$2; [ "$1" = skill ] || S=$g/$2.json
      }
      if [ -z "$LN" ]; then
        echo "enabled for $PRJ/$ROL (qargi packs load NAME --role $ROL --project $PRJ prints one):"
        compat_filter "$PRJ" "$ROL" local,cloud; skip_say "  "
        for e in ${CP_OK[@]+"${CP_OK[@]}"}; do
          k=${e%%:*}; n=${e#*:}; vet "$k" "$n"
          if [ "$k" = skill ]; then d=$(sed -n 's/^description: *//p' "$S/SKILL.md" | head -1); echo "  skill $n: ${d:-no description}"
          else echo "  tool  $n (MCP server; not loaded into a session by this verb)"; fi
        done
        exit 0
      fi
      printf '%s\n' "$LN" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._-]*$' || die "load: not a pack name: $LN"
      compat_filter "$PRJ" "$ROL" local,cloud
      e=$(printf '%s\n' ${CP_OK[@]+"${CP_OK[@]}"} | grep -x -E "(skill|tool):$(printf '%s' "$LN" | sed 's/[.]/\\./g')" | head -1)
      if [ -z "$e" ]; then
        sk=$(skip_say '' | grep -E "^skipped (skill|tool) $(printf '%s' "$LN" | sed 's/[.]/\\./g'): " | head -1)
        [ -z "$sk" ] || die "load: $LN is linked but skipped for $PRJ/$ROL: ${sk#skipped * "$LN": }; it is not loaded"
        die "load: $LN is not enabled for $PRJ/$ROL (link it, or see: qargi packs load --role $ROL --project $PRJ)"
      fi
      k=${e%%:*}; vet "$k" "$LN"
      if [ "$k" = skill ]; then
        echo "== skill $LN (approved library content; files beside it: $S)"; cat "$S/SKILL.md"
        others=$(cd "$S" && find . -type f ! -path ./.pack.json ! -name SKILL.md | sed 's#^\./#  #' | sort)
        [ -z "$others" ] || { echo; echo "== other files of $LN, relative to $S"; echo "$others"; }
      else echo "== tool $LN (MCP server definition)"; cat "$S"; fi
      exit 0;;
    apply)
      INST=${ARGS[0]:-}; need_asked; ant_ok
      i=$(inst_get "$INST") || exit 1; [ "$(jq -r .location <<<"$i")" = cloud ] || die "apply is for cloud instances"
      split_instance "$INST"; aid=$(jq -r .agent.id <<<"$i"); did=$(jq -r .deployment_id <<<"$i")
      # a private directory: another apply cannot replace what this one approved
      W=$(mktemp -d) || fail "cannot make a private directory for the apply"; trap 'rm -rf "$W"' EXIT
      "$0" packs render "$PROJECT" "$ROLE" "$W/out" || exit 1
      ag=$(ant beta:agents retrieve --agent-id "$aid" </dev/null 2>/dev/null) || die "cannot read the agent"
      aver=$(jq -r .version <<<"$ag")
      anth=$(jq -c --arg r "$ROLE" '[(.roles[$r].skills // [])[] | {type:"anthropic", skill_id:.}]' "$DA_CONF/projects/$PROJECT.json" 2>/dev/null || echo '[]')
      echo "agent $aid v$aver  ($PROJECT/$ROLE)"
      echo "  anthropic skills: $(jq -r 'map(.skill_id)|join(", ")|if .=="" then "none" else . end' <<<"$anth")"
      echo "  custom skills:    $(paste -sd, "$W/out/custom_skills.txt" | sed 's/,/, /g;s/^$/none/')"
      echo "  mcp servers:      $(jq -r 'map(.name)|join(", ")|if .=="" then "none" else . end' "$W/out/mcp.json")"
      off=$(tools_off "$ROLE" "$DA_CONF/projects/$PROJECT.json"); echo "  built-in tools off: ${off// /, }"
      vids=$(jq -r '[.[].vault_ids // [] | .[]] | unique | join(" ")' "$W/out/mcp.json")
      [ -z "$vids" ] || echo "  note: these tools use vault(s) $vids; attach them to the deployment, they are not attached by this command"
      tok=$({ (cd "$W/out" && find . -type f -printf '%P\t%m\n' | LC_ALL=C sort | while IFS=$'\t' read -r f m; do printf '%s\t%s\t%s\n' "$f" "$m" "$(sha256sum < "$f" | cut -c1-64)"; done)
              printf '%s|%s|%s|%s' "$aid" "$aver" "$anth" "$off"; } | plan_token)
      if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: --plan $tok --approved \"<the user's go-ahead>\")"; exit 0; fi
      need_token "$tok"; audit_log packs-apply "$INST agent $aid v$aver"
      cust='[]'
      if [ -s "$W/out/custom_skills.txt" ]; then
        { mkdir -p "$W/apply/skills" && cp -r "$W/out/skills/." "$W/apply/skills/"; } \
          || fail "could not stage the custom skills of the render for the upload; nothing was uploaded and the agent was not changed"
        mapfile -t names < "$W/out/custom_skills.txt"
        (cd "$W/apply" && ant apply --yes --lock-file "$W/lock.json" "${names[@]/#/skills/}" </dev/null) || die "uploading the custom skills failed; the agent was not changed"
        for n in "${names[@]}"; do
          id=$(jq -r --arg n "$n" '.resources | to_entries[] | select(.key|test("skills/" + $n + "/?(SKILL.md)?$")) | .value.id' "$W/lock.json" | head -1)
          [ -n "$id" ] || die "no skill id for $n in the lock file; the agent was not changed"
          cust=$(jq -c --arg id "$id" '. + [{type:"custom", skill_id:$id, version:"latest"}]' <<<"$cust")
        done
      fi
      skills=$(jq -c -n --argjson a "$anth" --argjson c "$cust" '$a + $c')
      servers=$(jq -c 'map({type:"url", name:.name, url:.url})' "$W/out/mcp.json")
      tools=$(jq -c --slurpfile m "$W/out/mcp.json" --arg off "$off" '
        map(select(.type != "mcp_toolset") | if .type == "agent_toolset_20260401" then .configs = ($off | split(" ") | map(select(length > 0) | {name: ., enabled: false})) else . end) + ($m[0] | map({type:"mcp_toolset", mcp_server_name:.name, default_config:{enabled:false},
          configs:(.tools | to_entries | map({name:.key, enabled:true, permission_policy:{type:.value}}))}))' <<<"$(jq -c .tools <<<"$ag")")
      ant beta:agents update --agent-id "$aid" --version "$aver" --skill "$skills" --mcp-server "$servers" --tool "$tools" </dev/null >/dev/null 2>&1 \
        || die "agent update failed (custom skills were uploaded)"
      ant beta:deployments update --deployment-id "$did" --agent "$aid" </dev/null >/dev/null 2>&1 || die "agent updated but re-pointing the deployment failed"
      nv=$(ant beta:deployments retrieve --deployment-id "$did" </dev/null 2>/dev/null | jq .agent.version)
      pinned=1; json_update "$REG" '.[$n].agent.version_pinned = $v' --arg n "$INST" --argjson v "$nv" || pinned=''   # the apply record below is owed either way
      # The apply record, read by qargi capability close: written under the instance's lock, by rename. An unread version or a failed write
      # removes the earlier one, so that the delivery reads unknown and never yes.
      AP=$DA_STATE/packs/applied; mkdir -p "$AP" && chmod 700 "$AP"
      ( umask 077; lock_open9 "$AP/.$INST.lock"; flock 9 || exit 1
        tmp=$(mktemp --suffix=.tmp "$AP/.$INST.XXXXXX") || { rm -f -- "$AP/$INST.json"; exit 1; }
        { jq -e 'type == "number" or (type == "string" and length > 0)' <<<"${nv:-null}" >/dev/null \
          && jq -R -s --arg i "$INST" --arg p "$PROJECT" --arg r "$ROLE" --arg d "$did" --arg a "$aid" --arg t "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --argjson v "$nv" \
            '{schema: 1, instance: $i, project: $p, role: $r, deployment: $d, agent: $a, version: $v, at: $t,
              packs: (split("\n") | map(select(length > 0) | split("\t") | {kind: .[0], name: .[1], sha256: .[2]}))}' "$W/out/packs.tsv" > "$tmp" \
          && mv -f -- "$tmp" "$AP/$INST.json"; } || { rm -f -- "$tmp" "$AP/$INST.json"; exit 1; } ) \
        || { rm -f -- "$AP/$INST.json"; echo "note: the apply record $AP/$INST.json could not be written (the one there before is removed); capability close reads the cloud delivery as unknown" >&2; }
      [ -n "$pinned" ] || fail "the packs were applied to the agent of $INST, but the pinned agent version could not be recorded in $REG"
      echo "applied; the deployment now pins agent v$nv";;
    *) usage_die "usage: packs.sh packs render|load|apply|link|unlink|check|seed|outdated|manifest ...";;
  esac
  exit 0
fi

case "$VERB" in
  new)
    NAME=${NAME:-${ARGS[0]:-}}; valid_slug "$NAME" || usage_die "new needs a NAME (lower-case letters, digits, -)"
    COMPAT=$(compat_need) || exit 1
    txn new "$KIND" "$NAME" --compat "$COMPAT"; exit $?;;
  import)
    if [ -n "$FROM_RUN" ]; then
      # descriptor 7 is closed for it: it takes the run's lifecycle lock on that one
      [ "${#ARGS[@]}" = 0 ] || usage_die "import --from-run RUN takes no SOURCE: the draft is read from the run (--path .qargi-drafts/...)"
      [ -n "$SUBPATH" ] || usage_die "import --from-run RUN needs --path: .qargi-drafts/skills/NAME or .qargi-drafts/tools/NAME.tool.json"
      [ -z "$NAME$REF$COMMIT$TOOL_LIST$REGISTRY_ENTRY" ] || usage_die "import --from-run takes no --name, --ref, --commit, --tool-list or --registry-entry: the path names the pack, and a tool's listing is the draft's own NAME.tools-list.json"
      COMPAT=$(compat_need) || exit 1
      python3 -I "$(dirname "$(readlink -f "$0")")/packs_run_draft.py" import "$KIND" --from-run "$FROM_RUN" --path "$SUBPATH" --compat "$COMPAT" \
        ${CAPABILITY:+--capability "$CAPABILITY"} ${RESEARCH:+--research "$RESEARCH"} --packs "$PACKS" --state "$DA_STATE" --conf "$DA_CONF" ${PLAN_ARG:+--plan "$PLAN_ARG"} \
        ${APPROVED:+--approved "$APPROVED"} ${ASKED:+--asked "$ASKED"} ${PLAN_OUT:+--plan-out "$PLAN_OUT"} 7>&-
      exit $?
    fi
    SRC=${ARGS[0]:-}; [ -n "$SRC" ] || usage_die "import needs a SOURCE (a directory or file, or an https git URL)"
    COMPAT=$(compat_need) || exit 1
    txn import "$KIND" "$SRC" --compat "$COMPAT" ${NAME:+--name "$NAME"} ${REF:+--ref "$REF"} ${COMMIT:+--commit "$COMMIT"} ${SUBPATH:+--path "$SUBPATH"} \
      ${TOOL_LIST:+--tool-list-file "$TOOL_LIST"} ${RESEARCH:+--research "$RESEARCH"} ${CAPABILITY:+--capability "$CAPABILITY"} \
      ${REGISTRY_ENTRY:+--registry-entry "$REGISTRY_ENTRY"} ${ONLINE:+--online} ${DRAFT:+--draft}
    exit $?;;
  list)
    PRJ=${ARGS[0]:-}; ROL=${ARGS[1]:-}; lopts=()
    [ -z "$PRJ" ] || [ -z "$ROL" ] || lopts=(--attached "$(effective "$PRJ" "$ROL")" --label "$PRJ/$ROL")
    python3 -I "$CHECKPY" list "$KIND" "$PACKS" ${lopts[@]+"${lopts[@]}"};;
  show)
    NAME=${ARGS[0]:-}; P=$(item_path "$KIND" "$NAME"); [ -e "$P" ] || die "no such $KIND in the library"
    echo "path: $P"; jq . "$(record_of "$P")" 2>/dev/null
    jq -r '(.origin // null) as $o | if $o == null or ($o | type) != "object" then "origin: unknown (a source hint only: " + ((.source // "none") | tostring) + "; confirm it with update --set-origin)"
      else "origin: " + (($o.type // "unknown") | tostring) + (if $o.url then " " + ($o.url | tostring) else "" end) + (if $o.ref then " ref " + ($o.ref | tostring) else "" end)
      + (if $o.commit then " commit " + ($o.commit | tostring) else "" end) + (if ($o.path // "") != "" then " path " + ($o.path | tostring) else "" end)
      + (if $o.type == "registry" then " entry " + (($o.id // "?") | tostring) + " remote " + (($o.remote_url // "none") | tostring) else "" end) end' "$(record_of "$P")" 2>/dev/null \
      | python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import packs_check as C; sys.stdout.write("".join(C.esc(l.rstrip("\n")) + "\n" for l in sys.stdin))' "$(dirname "$(readlink -f "$0")")"
    jq -r --arg k "$KIND:$NAME" --slurpfile r "$(record_of "$P")" '(.packs[$k] // null) as $c | ($r[0].origin // {}) as $o
      | (if $o.type == "registry" then ["id", "version", "entry_digest"] else ["url", "ref", "commit"] end) as $keys
      | if $c == null or ($c | type) != "object" then empty
        elif all($keys[]; . as $x | $c[$x] == $o[$x]) then "last origin check: \($c.state) \($c.detail // "") (checked \($c.checked_at // "at a time not recorded"))"
        else "last origin check: none of this origin (the last one was made of another origin)" end' "$DA_STATE/packs/origin-check.json" 2>/dev/null \
      | python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import packs_check as C; sys.stdout.write("".join(C.esc(l.rstrip("\n")) + "\n" for l in sys.stdin))' "$(dirname "$(readlink -f "$0")")" || true
    jq -r --arg k "$KIND:$NAME" '.links[] | select(.pack==$k) | "link: " + tostring' "$LINKS"; review "$KIND" "$P" || true;;
  seal)
    NAME=${ARGS[0]:-}; valid_slug "$NAME" || usage_die "seal needs a NAME"
    COMPAT=''; [ -z "$COMPAT_ARG" ] || { COMPAT=$(compat_parse "$COMPAT_ARG") || exit 1; }
    txn seal "$KIND" "$NAME" ${COMPAT:+--compat "$COMPAT"} ${TOOL_LIST:+--tool-list-file "$TOOL_LIST"}; exit $?;;
  update)
    NAME=${ARGS[0]:-}; valid_slug "$NAME" || usage_die "update needs a NAME: qargi $KIND update NAME [--ref REF | --commit SHA] [--replace-local] or update NAME --set-origin URL (--ref REF | --commit SHA)"
    [ -z "$SUBPATH" ] || [ -n "$SET_ORIGIN" ] || usage_die "--path goes with --set-origin (an update keeps the path of its origin)"
    txn update "$KIND" "$NAME" ${REF:+--ref "$REF"} ${COMMIT:+--commit "$COMMIT"} ${REPLACE_LOCAL:+--replace-local} ${RESEARCH:+--research "$RESEARCH"} \
      ${CAPABILITY:+--capability "$CAPABILITY"} ${SET_ORIGIN:+--set-origin "$SET_ORIGIN"} ${SUBPATH:+--path "$SUBPATH"} ${TOOL_LIST:+--tool-list-file "$TOOL_LIST"} \
      ${ONLINE:+--online}
    exit $?;;
  link|unlink)
    NAME=${ARGS[0]:-}; P=$(item_path "$KIND" "$NAME"); [ -e "$P" ] || die "no such $KIND in the library"
    L=$(link_args "$KIND:$NAME") || exit $?   # a usage error in the scope ends the verb with its status, not only the substitution
    lib_lock
    if [ "$VERB" = link ]; then
      review "$KIND" "$P" >/dev/null || die "the pack fails its review: qargi $KIND show $NAME"
      want=$(jq -r '.sha256 // ""' "$(record_of "$P")" 2>/dev/null)
      [ -n "$want" ] || refuse library-unapproved verb="$KIND link" name="$NAME"
      [ "$want" = "$(phash "$P")" ] || die "$NAME changed since it was approved; review and approve it: qargi $KIND seal $NAME"
      json_update "$LINKS" '.links = ((.links + [$l]) | unique)' --argjson l "$L"
    else json_update "$LINKS" '.links = (.links | map(select(. != $l)))' --argjson l "$L"; fi || fail "$KIND $VERB: nothing was changed: $LINKS could not be written"
    audit_log "$KIND-$VERB" "$L"; echo "$VERB: $L";;
  enable|disable)
    PRJ=${ARGS[0]:-}; ROL=${ARGS[1]:-}; N=${ARGS[2]:-}
    [ -f "$DA_CONF/projects/$PRJ.json" ] || die "no stored answers for project '$PRJ'"
    jq -e --arg r "$ROL" '.roles[$r]' "$DA_CONF/projects/$PRJ.json" >/dev/null || die "role '$ROL' is not enabled for $PRJ"
    cur=$(jq -c --arg r "$ROL" '.roles[$r].packs_off // []' "$DA_CONF/projects/$PRJ.json")
    if [ "$VERB" = disable ]; then new=$(jq -c --arg e "$KIND:$N" '. + [$e] | unique' <<<"$cur")
    else new=$(jq -c --arg e "$KIND:$N" 'map(select(. != $e))' <<<"$cur"); fi
    set_off "$PRJ" "$ROL" "$new" || { rc=$?; echo "qargi: $KIND $VERB: the answers of $PRJ were not changed: $DA_CONF/projects/$PRJ.json" >&2; exit "$rc"; }
    audit_log "$KIND-$VERB" "$PRJ $ROL $N"; echo "$PRJ/$ROL packs_off: $new";;
  effective)
    if [ -n "$RUNTIME_ARG" ]; then
      [ "${#ARGS[@]}" = 2 ] || usage_die "usage: qargi skill effective PROJECT ROLE [--runtime NAME]"
      [[ $RUNTIME_ARG =~ ^[a-z][a-z0-9-]{0,39}$ ]] || usage_die "--runtime: a runtime name (lower-case letters, digits and '-')"
      pymod member_skills effective "${ARGS[0]}" "${ARGS[1]}" "$RUNTIME_ARG"; exit $?
    fi
    compat_filter "${ARGS[0]:-}" "${ARGS[1]:-}" local,cloud
    printf '%s\n' ${CP_OK[@]+"${CP_OK[@]}"} | grep "^$KIND:" | sed "s/^$KIND://"
    skip_say '' | grep "^skipped $KIND " || true
    if [ "$KIND" = skill ] && [ -f "$DA_CONF/projects/${ARGS[0]:-}.json" ]; then
      xr=$(pymod provider runtimes "${ARGS[0]}" 2>/dev/null </dev/null | sed -n 's/^extra //p' | paste -sd' ' -) || xr=''
      [ -z "$xr" ] || echo "note: for the project's own runtime; a run on an extra runtime ($xr) selects by that runtime: qargi skill effective ${ARGS[0]} ${ARGS[1]:-ROLE} --runtime NAME" >&2
    fi;;
  check)
    PRJ=${ARGS[0]:-}; ROL=${ARGS[1]:-}; rc=0; any=''
    compat_filter "$PRJ" "$ROL" local,cloud
    skip_say '' | grep "^skipped $KIND " | sed 's/^skipped /skip /' || true
    names=()
    for e in ${CP_OK[@]+"${CP_OK[@]}"}; do [ "${e%%:*}" = "$KIND" ] && names+=("${e#*:}"); done
    if [ "${#names[@]}" -gt 0 ]; then any=1; python3 -I "$CHECKPY" check "$KIND" "$PACKS" "${names[@]}" || rc=1; fi
    if [ -n "$any" ]; then :
    elif none_linked "$PRJ"; then echo "no pack is linked to any role of $PRJ"
    else echo "no $KIND packs reach $PRJ/$ROL"; fi
    [ "$KIND" != skill ] || python3 -I "$CHECKPY" stale "$(dirname "$(dirname "$(readlink -f "$0")")")/packs" "$PACKS" || true
    exit $rc;;
  remove)
    NAME=${NAME:-${ARGS[0]:-}}; valid_slug "$NAME" || usage_die "remove needs a NAME"; P=$(item_path "$KIND" "$NAME"); [ -e "$P" ] || die "no such $KIND in the library"
    lib_lock
    [ "$(jq -r --arg k "$KIND:$NAME" '[.links[] | select(.pack==$k)] | length' "$LINKS")" = 0 ] || die "$NAME is linked; unlink it from every scope first (qargi $KIND show $NAME)"
    # nothing else keeps a copy of a library entry: it is archived first, and stays when that fails
    rec=$(record_of "$P"); kept=''
    for f in "$P" "$rec"; do
      [ -e "$f" ] && [ "$f" != "$P/.pack.json" ] || continue
      out=$(python3 -I "$(dirname "$(readlink -f "$0")")/run_archive.py" path "$DA_STATE" "$KIND-$(basename "$f")" "$(readlink -f "$(dirname "$f")")/$(basename "$f")" 2>&1) \
        || fail "$KIND $NAME was not removed: ${out%%$'\n'*}"
      [[ $out != nothing* ]] || continue                          # empty directories only
      out=${out%%$'\n'*}; out=${out#archive }; out=${out% *}; out=${out% *}; echo "archived $f: $out (to restore: tar -xzf $(printf %q "$out") -C AN-EMPTY-DIRECTORY, then move $KIND-$(basename "$f") from there to $f)"; kept="$kept $out"
    done
    # the audit line comes first: wherever this stops, an entry that is gone has its line
    old=$(dirname "$P")/.$NAME.removed.$$
    [ -w "$(dirname "$P")" ] || fail "$KIND $NAME was not removed: $(dirname "$P") cannot be written"
    ( audit_log "$KIND-remove" "$NAME${kept:+ archived to$kept}" ) || fail "$KIND $NAME was not removed: its audit line could not be written"
    unmoved() {
      ( audit_log "$KIND-remove" "$NAME was not removed: $1 could not be moved" ) || echo "qargi: the audit log says that $KIND $NAME was removed, and it was not" >&2
      fail "$KIND $NAME was not removed: $1 could not be moved"
    }
    mv -T -- "$P" "$old" || unmoved "$P"
    if [ -e "$rec" ] && ! mv -T -- "$rec" "$old.record"; then
      mv -T -- "$old" "$P" || fail "$KIND $NAME is half removed: $rec could not be moved, and $P is kept as $old"
      unmoved "$rec"
    fi
    rm -rf -- "$old" "$old.record" || echo "qargi: note: $old is left over: delete it" >&2
    echo "removed $KIND $NAME";;
  *) usage_die "usage: packs.sh skill|tool new|import|list|show|seal|update|link|unlink|enable|disable|effective|check|remove ...; skill accept|unaccept PROJECT NAME; skill lint DIR [--name NAME]; tool lint FILE [--draft]";;
esac

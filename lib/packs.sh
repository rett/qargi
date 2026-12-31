#!/usr/bin/env bash
# Skills and tools ("packs"): one library, names globally unique, attached by scope links.
#
#   library   ~/.qargi/config/packs/skills/<name>/   (a directory with SKILL.md)
#             ~/.qargi/config/packs/tools/<name>.json (an MCP server with an allowlist)
#   links     ~/.qargi/config/packs/links.json
#
# A link attaches a pack at a scope: user (every project and role), user-role (one role of every
# project), project (every role of one project), project-role (one role of one project). A role
# gets every pack linked at a scope that reaches it, unless the project answers disable it for
# that role (roles.<role>.packs_off). There is no precedence to learn: names cannot collide.
#
#   packs.sh skill|tool new     NAME --compatible LIST
#   packs.sh skill|tool import  SOURCE --compatible LIST [--name N] [--ref REF | --commit SHA] [--path SUB] [--research DIGEST|none] [--capability CAP]
#                               [--plan TOKEN --approved "..."]   SOURCE: an https git URL or a local directory (a file for a tool), acquired confined (lib/packs_origin.py);
#                               a member's draft (a SOURCE or --path with a .qargi-drafts component, a SOURCE inside a run directory of the lead's registry) is refused
#                               (draft-live-source): it comes in with --from-run. tool import FILE --draft applies the rules of a tool draft (discover install's)
#   packs.sh tool import        FILE --registry-entry ID --online --compatible LIST [--research DIGEST|none] [--plan TOKEN --approved "..."]
#                               a registry's MCP server as the draft discover install wrote: the entry read again, its server compared with the draft's
#                               endpoint (scheme, host, port), the registry origin recorded (lib/packs_txn.py registry_gate)
#   packs.sh skill|tool import  --from-run RUN --path .qargi-drafts/... --compatible LIST [--capability CAP] [--plan TOKEN --approved "..."]
#                               a member's draft, read from the tip the lead's apply of RUN recorded (lib/packs_run_draft.py); no SOURCE
#   packs.sh tool lint          FILE [--draft]     the review of one tool pack file; --draft adds the rules of a tool draft (lib/tool_lint.py; read only, open to a member)
#   packs.sh skill lint         DIR [--name NAME] [--json]  the strict reader's check and the review of one skill directory (lib/skill_lint.py; read only, open to a member)
#   packs.sh skill|tool list    [PROJECT [ROLE]]
#   packs.sh skill|tool show    NAME
#   packs.sh skill|tool seal    NAME [--compatible LIST] [--plan TOKEN --approved "..."]    approve the current content (after you edited it)
#   packs.sh skill|tool update  NAME [--ref REF | --commit SHA] [--replace-local] [--research DIGEST|none] [--capability CAP] [--plan TOKEN --approved "..."]
#   packs.sh tool update        NAME --online [--replace-local] [--research DIGEST|none] [--capability CAP] [--plan TOKEN --approved "..."]
#                               a tool whose origin is a registry entry: its draft read again through the gate of --registry-entry (the entry read again)
#   packs.sh skill|tool update  NAME --set-origin URL (--ref REF | --commit SHA) [--path SUB] [--plan TOKEN --approved "..."]
#                               (import, seal and update take --plan-out FILE: the token as JSON in a file of a private directory)
#   packs.sh tool import|seal   ... --tool-list FILE    judge the pack's tools by the server's own tool listing too (below)
#   packs.sh skill|tool link    NAME --scope S [--project P] [--role R]      unlink: the same
#   packs.sh skill|tool enable|disable PROJECT ROLE NAME                     (role-level opt-out)
#   packs.sh skill accept PROJECT NAME [--user] [--plan TOKEN --approved "..."]   accept a skill a session loads that qargi does not manage
#   packs.sh skill unaccept PROJECT NAME [--user] [--plan TOKEN --approved "..."] take the acceptance back
#   packs.sh skill|tool effective PROJECT ROLE       what the role gets
#   packs.sh skill effective PROJECT ROLE --runtime R  what a run of the role on runtime R selects (lib/member_skills.py effective)
#   packs.sh skill|tool check   PROJECT ROLE         review, drift and missing packs of that role
#   packs.sh skill|tool remove  NAME                 refused while linked
#   packs.sh packs render PROJECT ROLE OUTDIR        (provisioning)
#   packs.sh packs load [NAME] --role R [--project P]   what the role has enabled, or one pack's text, from its verified generation in STATE/packs/verified
#                                                       (which it writes; a member's run is refused)
#   packs.sh packs apply INSTANCE --asked "..." [--plan TOKEN --approved "..."]   (existing cloud agent; once applied, the apply record
#                               STATE/packs/applied/INSTANCE.json names each pack it gave with its approved hash)
#   packs.sh packs apply --target T PROJECT [--plan TOKEN --approved "..."]   render for a local session of the project's runtime
#   packs.sh packs check --target T PROJECT                                  drift of that render, then the skills a session would load (read only)
#   packs.sh packs check PROJECT [--json | --archive-unmanaged [--plan TOKEN --approved "..."]]   the places the runtimes read in the checkout (lib/packs_audit.py
#                                                                       inventory, read only; --json prints its document); --archive-unmanaged plans the move of the untracked unmanaged ones
#   packs.sh packs outdated [PROJECT] [--online] [--json]               whether the packs are behind their origin (online only with --online, audited)
#   packs.sh packs manifest [PROJECT ROLE | --all] [--json]            the files, hashes, origin and approval of each pack (lib/packs_manifest.py), read only: open to a member
#                      (T is the render target of the project's local runtime, session.render_target in lib/providers/NAME.json: claude-code for Claude Code)
#   packs.sh packs link|unlink PROJECT [--plan TOKEN --approved "..."]   make the checkout's project skills directory a symlink to that render, or undo it
#                                                                       (link plans also list the skills a session would load)
#   packs.sh packs seed [--install] [--plan TOKEN --approved "..."]    add or update the baseline packs shipped in packs/
#
# Every pack declares which providers can use it, compatible_providers: runtime names, family names, or the single word "any"
# (--compatible LIST: comma separated, or a JSON array). It is kept in the pack's record and covered by the content hash, so it is
# approved with the content and a change of it is drift. A pack that does not declare it fails its review. A pack that declares a list
# the project's provider is not on is skipped for that project, with a note that says so (lib/packs_compat.py), never attached silently.
#
# Imported content is untrusted instructions: it is shown (files, scripts, URLs, secret findings),
# hashed and approved before it is stored, and any later change fails `check` and provisioning
# until it is reviewed again. The review is the canonical one (lib/packs_check.py review), the content hash the one of lib/packs_check.py
# (hash: the executable files count once a record has exec), and import, seal, update and new are the library transaction of
# lib/packs_txn.py: a plan record and its 12-hex token, the exclusive lock CONF/packs/.lock, a recoverable publication, a record that keeps
# its origin and research. Every verb here that changes the library takes the same lock.
#
# A tool pack names the tools of an MCP server it allows and a policy for each. The review refuses a tool whose name says it writes
# as always_allow or auto unless the pack says write_ok (lib/packs_check.py has the rule). `tool import|seal --tool-list FILE` also
# takes the server's own tool listing (the JSON result of MCP tools/list, as a file; no server is ever contacted): a tool the listing
# does not mark readOnlyHint true is then refused as always_allow or auto without write_ok, one it marks destructiveHint true is
# reported, and the record keeps the listing's sha256 and what it says of the pack's tools (tool_list). tool_list is covered by the
# content hash like compatible_providers, so it is approved with the pack; a seal without --tool-list keeps the record's.
case ${1:-}:${2:-} in packs:member-skills|packs:manifest|tool:lint|skill:lint) export DA_NOSETUP=1;; esac   # read-only verbs open to a member: nothing of the state is made
# an option where the verb goes (`packs --json manifest`; bin/qargi moves its --json after the verb) is no verb: refused before lib.sh makes anything
case ${2:-} in -*) echo "qargi: ${1:-} ${2}: an option goes after the verb (qargi ${1:-} VERB ... ${2})" >&2; exit 2;; esac
. "$(dirname "$0")/lib.sh"

PACKS=$DA_CONF/packs; LINKS=$PACKS/links.json
KIND=${1:-}; VERB=${2:-}; shift 2 || true
if [ "$KIND:$VERB" = packs:manifest ]; then   # its options are --all and --json, nothing else (no option of another verb is taken and ignored)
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
    --json) case $KIND:$VERB in packs:outdated|packs:check|packs:manifest|skill:lint) JSON_OUT=1; shift;; *) usage_die "unknown option $1";; esac;;   # the verbs that describe --json (lib/commands.py); bin/qargi wraps it for any other
    --archive-unmanaged) ARCHIVE=1; shift;;
    --install) INSTALL=1; shift;;
    --enable|--disable) [ "$MEMBER_CHOICE" = status ] || usage_die "choose --enable or --disable, once"; MEMBER_CHOICE=${1#--}; shift;;
    --user) USER_SCOPE=1; shift;;
    '--render-only') RENDER_ONLY=1; shift;;   # internal (lib/local.sh): check the render alone, without the section of the skills a session would load
    --*) usage_die "unknown option $1";;
    *) ARGS+=("$1"); shift;;
  esac
done
# need_words: --approved without a word is a mistake here and no plan; every verb checks it before anything (and need_token again). bin/qargi hands blank words on as the empty text
need_words() { [ -z "$WORDLESS" ] && { [ -z "$APPROVED" ] || [ -n "${APPROVED//[[:space:]]/}" ]; } || usage_die "--approved needs the owner's words; blanks are none (nothing was changed)"; }
need_words
export PLAN_ARG ASKED
[ -z "$DRAFT" ] || { [ "${KIND:-}:${VERB:-}" = tool:lint ] || { [ "${KIND:-}:${VERB:-}" = tool:import ] && [ -z "$FROM_RUN" ]; }; } \
  || usage_die "--draft goes with qargi tool lint FILE and qargi tool import FILE (a run draft always gets the draft rules)"
if [ "$KIND:$VERB" = tool:lint ]; then
  # read only, and open to a member (the DONE of a tool draft's task): the review of the one file and, with --draft, the rules of a draft. It reads no
  # library, state or project, so it runs before anything of them is made
  [ "${#ARGS[@]}" = 1 ] || usage_die "usage: qargi tool lint FILE [--draft]"
  exec python3 -I "$(dirname "$(readlink -f "$0")")/tool_lint.py" "${ARGS[0]}" ${DRAFT:+--draft}
fi
if [ "$KIND:$VERB" = skill:lint ]; then
  # read only, and open to a member (the DONE of a skill draft's task), like tool lint: it reads no library, state or project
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
  # Recompute immediately before store; stale content, scope or configuration cannot reuse approval.
  fresh=$(pymod member_skills plan "${ARGS[0]}" "$MEMBER_CHOICE") || exit $?
  [ "$fresh" = "$plan" ] || die "member skills plan changed; nothing stored"
  pymod gated_answers store "${ARGS[0]}" packs.member_skills "$(jq -c .new <<<"$plan")" || exit $?
  audit_log "packs:member-skills" "${ARGS[0]} $MEMBER_CHOICE: $APPROVED"
  exit 0
fi
[ "$MEMBER_CHOICE" = status ] || usage_die "--enable|--disable goes with packs member-skills"
COMPATPY=$(dirname "$(readlink -f "$0")")/packs_compat.py
CHECKPY=$(dirname "$(readlink -f "$0")")/packs_check.py   # the per-pack work of check and list in one process: hash, review, compatibility
TXNPY=$(dirname "$(readlink -f "$0")")/packs_txn.py       # the library transaction: import, seal, update, new, the shipped packs, outdated, the verified copy
# shellcheck disable=SC2034  # read by refuse (lib.sh) as the verb of the refusal
verb="$KIND $VERB"

# Native refusal, on every runtime (a member's runtime may have no guard hook): a verb that changes the library, the links, a render or a checkout, or
# that goes online, ends here in a member's run (QARGI_MEMBER_RUN, else a working directory in a run directory), before anything is read, planned or
# fetched. A test that cannot be made refuses too.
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
# the options of the transaction's verbs go with those verbs only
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
# txn VERB ARGS...: lib/packs_txn.py with the library, the state, and the plan, the words, the request and --plan-out of this call
txn() {
  local v=$1; shift
  python3 -I "$TXNPY" "$v" "$@" --packs "$PACKS" --state "$DA_STATE" --conf "$DA_CONF" ${PLAN_ARG:+--plan "$PLAN_ARG"} ${APPROVED:+--approved "$APPROVED"} \
    ${ASKED:+--asked "$ASKED"} ${PLAN_OUT:+--plan-out "$PLAN_OUT"}
}
# lib_lock: the library lock of the verbs of this script that change it (lib/packs_txn.py takes the same one for its own verbs), then an unfinished
# transaction of an earlier verb is completed or rolled back. Held on descriptor 7 until the script ends.
lib_lock() {
  lock_open 7 "$PACKS/.lock"
  flock 7 || fail "cannot lock $PACKS/.lock"
  lock_ok 7 "$PACKS/.lock"
  python3 -I "$TXNPY" recover --held --packs "$PACKS" --state "$DA_STATE" --conf "$DA_CONF" || exit $?
}
phash() { python3 -I "$CHECKPY" hash "$1"; }   # the content hash of a library pack, as its record binds it (lib/packs_check.py)

# The provider of a project serves a verb only when its descriptor says so (lib/provider.py layout, require-skills): a null layout
# field or an unverified skills capability ends the verb here with exit 3 and "provider NAME has no FACILITY: WOULD".
prov_of() { # project [operation]: sets PROV and render paths; only the parsed unlink verb permits cleanup selection
  local selector=render-runtime
  [ "${2:-}" != unlink ] || selector='skills-cleanup-runtime'
  PROV=$(pymod provider "$selector" "$1" "$TARGET") || exit $?; RTOP=$DA_STATE/render; RPRJ=$RTOP/$1; RLIVE=$RPRJ/$PROV
}
prov_need() { # project would field...: prov_of, then the refusals above
  local prj=$1 would=$2 f; prov_of "$prj"; shift 2
  pymod provider require-skills "$PROV" --would "$would" --project "$prj" --render-context || exit $?
  for f; do pymod provider layout "$PROV" "$f" --would "$would" --project "$prj" --render-context >/dev/null || exit $?; done
}
case $KIND in skill|tool|packs) ;; *) usage_die "usage: packs.sh skill|tool|packs <verb> ...";; esac
[ -z "$TOOL_LIST" ] || case $KIND:$VERB in tool:import|tool:seal|tool:update) ;; *) usage_die "--tool-list FILE (the server's own tool listing) goes with qargi tool import, seal and update";; esac
# Changing a skill needs a present person (library/SPEC.md, "Who may modify a skill"): need_plan always checks the token, so
# no environment variable stands in for it here.
need_token() { # expected-token; never empty, and never skipped
  [ -n "${1:-}" ] || die "internal error: no plan token to check; nothing was changed"
  need_words
  need_plan "$1"
}
# packs manifest only reads (DA_NOSETUP above): it makes no library, and a library that is missing has no packs
[ "$KIND:$VERB" = packs:manifest ] || { mkdir -p "$PACKS/skills" "$PACKS/tools"; [ -f "$LINKS" ] || echo '{"links":[]}' > "$LINKS"; }

item_path() { if [ "$1" = skill ]; then echo "$PACKS/skills/$2"; else echo "$PACKS/tools/$2.json"; fi; }
record_of() { if [ -d "$1" ]; then echo "$1/.pack.json"; else echo "${1%.json}.pack.json"; fi; }
compat_parse() { # LIST (names separated by commas, or a JSON array) -> compact, sorted JSON on stdout; status 1 and the problem on stderr
  local j why
  case $1 in
    '['*) j=$(jq -cS 'if type == "array" then unique else . end' <<<"$1" 2>/dev/null) || j=$1;;
    *) j=$(jq -nc --arg s "$1" '$s | split(",") | map(gsub("^ +| +$"; "")) | unique');;
  esac
  why=$(python3 -I "$COMPATPY" valid "$j") || { echo "compatible_providers: $why" >&2; return 1; }
  printf '%s\n' "$j"
}
compat_need() { # the --compatible of a verb that makes a pack: parsed, or the verb ends
  [ -n "${COMPAT_ARG:-}" ] || usage_die "$VERB needs --compatible LIST: the providers that can use this pack, runtime or family names separated by commas, or any (it is kept with the pack and approved with its content)"
  compat_parse "$COMPAT_ARG" || exit 1
}
# The content hash of a pack is the one of lib/packs_check.py (phash above, and `hash PATH --compat JSON` of lib/packs_txn.py for a pack that has no
# record yet): its files, the entries that are not a regular file of one name, its compatible_providers, the tool_list of a tool pack, and the list of
# its executable files once its record has exec (every new approval records it). The record is written by lib/packs_txn.py.
# What a reviewer needs to see before trusting a pack; prints findings, returns 1 on a FAIL. The canonical review of lib/packs_check.py, and no
# check of its own: one review for every path that takes a pack in or delivers it.
review() { # kind path [compat-json]: the declaration given while the pack has no record (seed), else the record's
  local a=("$1" "$2")
  [ $# -lt 3 ] || a+=(--compat "$3")
  python3 -I "$CHECKPY" review "${a[@]}"
}

# The packs a role gets: every pack linked at a scope that reaches it, minus its disable list.
effective() { # project role -> "kind:name" lines
  local off='[]'
  [ -f "$DA_CONF/projects/$1.json" ] && off=$(jq -c --arg r "$2" '.roles[$r].packs_off // []' "$DA_CONF/projects/$1.json")
  jq -r --arg p "$1" --arg r "$2" --argjson off "$off" '
    [.links[] | select((.scope=="user") or (.scope=="user-role" and .role==$r) or (.scope=="project" and .project==$p) or (.scope=="project-role" and .project==$p and .role==$r)) | .pack]
    | unique | map(select(. as $x | ($off | index($x)) | not)) | .[]' "$LINKS"
}

# True when no pack reaches any role of the project (effective() is empty for every role): the case where a check would only say that nothing was rendered.
none_linked() { # project
  local r
  for r in $(jq -r '.roles | keys[]' "$DA_CONF/projects/$1.json" 2>/dev/null | grep -vx lead); do
    [ -z "$(effective "$1" "$r")" ] || return 1
  done
  return 0
}

# The packs of effective() that the project's provider can use. SURFACES is local, cloud or local,cloud (a pack is used when its
# declaration matches the runtime of at least one of them). CP_OK gets the kind:name lines to attach, CP_SKIP one "kind<TAB>name<TAB>why"
# per pack the project's provider cannot use. Only a pack that DECLARES a list the provider is not on is skipped: a pack in the links
# that is missing from the library, or does not declare compatible_providers, or changed since it was approved (the declaration is
# part of the approved content), stays in CP_OK so that it fails loudly where it is used (its review, its drift check), and "any"
# needs no provider at all.
compat_filter() { # project role surfaces
  local kind a b c
  CP_OK=(); CP_SKIP=()
  # one process for all the packs (packs_check.py filter, the rules above): "ok<TAB>kind:name" or "skip<TAB>kind<TAB>name<TAB>why" per pack
  while IFS=$'\t' read -r kind a b c; do
    case $kind in
      ok) CP_OK+=("$a");;
      skip) CP_SKIP+=("$a"$'\t'"$b"$'\t'"$c");;
    esac
  done < <(effective "$1" "$2" | python3 -I "$CHECKPY" filter "$1" "$3" "$PACKS" "$DA_CONF")
}
skip_say() { # prefix: one line per CP_SKIP entry
  local x k n why
  for x in ${CP_SKIP[@]+"${CP_SKIP[@]}"}; do IFS=$'\t' read -r k n why <<<"$x"; echo "$1skipped $k $n: $why"; done
}

link_args() { # validates --scope/--project/--role, prints the link as JSON
  case $SCOPE in
    user) jq -nc --arg k "$1" '{pack:$k, scope:"user"}';;
    user-role) valid_role "$ROLE" || usage_die "user-role scope needs --role (one of: $DA_ROLES)"; jq -nc --arg k "$1" --arg r "$ROLE" '{pack:$k, scope:"user-role", role:$r}';;
    project) [ -f "$DA_CONF/projects/$PROJECT.json" ] || usage_die "project scope needs --project with stored answers"; jq -nc --arg k "$1" --arg p "$PROJECT" '{pack:$k, scope:"project", project:$p}';;
    project-role) [ -f "$DA_CONF/projects/$PROJECT.json" ] && valid_role "$ROLE" || usage_die "project-role scope needs --project (with stored answers) and --role"
                  jq -nc --arg k "$1" --arg p "$PROJECT" --arg r "$ROLE" '{pack:$k, scope:"project-role", project:$p, role:$r}';;
    *) usage_die "--scope user|user-role|project|project-role";;
  esac
}

set_off() { # project role json-array
  "$(dirname "$0")/project.sh" set "$1" "roles.$2.packs_off" "$3" >/dev/null
}

# The render target: the facts only this script knows (links, review, hashes) go to packs_render.py as one JSON file.
rn_inputs() { # project outfile [operation]
  local prj=$1 out=$2 roles r e rows
  [ -f "$DA_CONF/projects/$prj.json" ] || die "no stored answers for project '$prj'"
  if [ "${3:-}" = unlink ]; then
    # Removal needs identity and ownership facts, never the current library's loading/review facts.
    jq -n --arg p "$prj" --arg v "$PROV" --arg t "$TARGET" --arg s "$DA_STATE" --arg h "$HOME" \
      --arg c "$(jq -r '.repo.path // ""' "$DA_CONF/projects/$prj.json")" \
      '{project:$p, provider:$v, requested_target:$t, state:$s, home:$h, checkout:$c, packs:[], skipped:[]}' > "$out"
    return
  fi
  roles=$(jq -r '.roles | keys[]' "$DA_CONF/projects/$prj.json" | grep -vx lead)
  # Gather the role union first; compatibility is evaluated against the selected local render runtime below.
  rows=''
  for r in $roles; do
    while IFS= read -r e; do [ -z "$e" ] || rows+="$r $e"$'\n'; done < <(effective "$prj" "$r")
  done
  # Lead-only instructions load through the skills render; the member-role MCP union stays unchanged.
  while IFS= read -r e; do
    case $e in skill:*) [[ $rows == *" $e"$'\n'* ]] || rows+="lead $e"$'\n';; esac
  done < <(effective "$prj" lead)
  : > "$out.rows"
  # the facts of each pack (path, content hash, approved hash, whether its review passes; an unreadable file fails it), one process for all of them
  printf '%s' "$rows" | python3 -I "$CHECKPY" rows "$PACKS" "$out.rows"
  jq -s --arg p "$prj" --arg v "$PROV" --arg t "$TARGET" --arg s "$DA_STATE" --arg h "$HOME" --arg c "$(jq -r '.repo.path // ""' "$DA_CONF/projects/$prj.json")" --argjson none "$(jq -c '.packs.none == true' "$DA_CONF/projects/$prj.json")" '
    {project:$p, provider:$v, requested_target:$t, state:$s, home:$h, checkout:$c, packs_none:$none,
     packs: (group_by(.kind+":"+.name) | map({kind:.[0].kind, name:.[0].name, path:.[0].path, sha256:.[0].sha256, approved:.[0].approved,
                                              review_ok:.[0].review_ok, exists:.[0].exists, compatible_providers:.[0].compatible_providers, roles:(map(.role)|unique)})),
     skipped: []}' "$out.rows" > "$out"
  rm -f "$out.rows"
  python3 -I "$COMPATPY" render-inputs "$out" || exit $?
}
# The audit of the skills a session opened in the checkout would load (lib/packs_audit.py): the script finds the directories (scan) and
# hashes them with strict_hash (links, modes and empty directories count; content_hash is the library's approval hash and does not see
# them), the shell adds the library's approval of the same name and the acceptances file, and the script judges.
au_inputs() { # ccinputs outfile: the render inputs plus every visible skill (scan hashes it with strict_hash) and the library's approval of its name
  local cc=$1 out=$2
  python3 -I "$(dirname "$(readlink -f "$0")")/packs_audit.py" scan "$cc" "$out.scan" || return 1
  # the library's hash and approval of each name, one process for all the skills (packs_check.py audit)
  python3 -I "$CHECKPY" audit "$PACKS" "$cc" "$out.scan" "$out" || { rm -f "$out.scan"; return 1; }
  rm -f "$out.scan"
}
au_report() { # ccinputs workdir: print the section; the status is 1 when a skill is drifted
  if au_inputs "$1" "$2/au.json"; then python3 -I "$(dirname "$(readlink -f "$0")")/packs_audit.py" report "$2/au.json"
  else echo "skills a session would load: cannot be listed"; return 0; fi
}
rn_launch() { # dir: the exact command that loads the render (the provider's session_launch); a runtime whose definition has none (exit 3) is said so
  local c rc=0
  c=$(pymod provider launch "$PROV" "$1" --project "${ARGS[0]}" 2>"$RN_W/launch.err") || rc=$?
  case $rc in
    0) echo "launch: $c";;
    3) echo "launch: none: the definition of $PROV gives no command that starts a session on the render (session.launch)";;
    *) cat "$RN_W/launch.err" >&2; exit "$rc";;
  esac
}
rn_cleanup() { # the temporary files, this run's staging directory and the lock file, whatever the exit
  local st
  if [ -n "${RN_W:-}" ]; then
    st=$(jq -r '.stage // empty' "$RN_W/token.stage" 2>/dev/null)
    [ -z "$st" ] || [ "$(dirname "$st")" != "${RPRJ:-}" ] || rm -rf "$st"
    rm -rf "$RN_W"
  fi
  [ -z "${RN_LK:-}" ] || rm -f "$RN_LK"
}
rn_lock() { # project: exclusive lock for plan+swap on render/.PROJECT.lock; the file is removed at exit, so re-check the inode
  RN_LK=$RTOP/.$1.lock
  while :; do
    [ ! -L "$RN_LK" ] || rm -f "$RN_LK"
    lock_open 9 "$RN_LK"
    flock 9 || die "cannot lock $RN_LK"
    lock_held 9 "$RN_LK" && break
  done
}
# --target names an eligible local runtime's render target (session.render_target of its definition). The renderer is the
# same for every runtime (packs_render.py, which reads the skills directory, the MCP form and the settings form from the definition).
rt_say() { # project-or-empty: "--target is RT (...)", RT the render target of the project's provider (or a description of it when that is not known)
  local rt='' pv
  if [ -n "${1:-}" ] && pv=$(pymod provider of "$1" --conf "$DA_CONF" --surface local 2>/dev/null </dev/null); then rt=$(pymod provider layout "$pv" render_target 2>/dev/null </dev/null) || rt=''; fi
  echo "--target is ${rt:-the render target of the provider of the project} (or managed-agents / none for a cloud instance); check needs --target ${rt:-that target}"
}
rt_main() { # verb: apply|check with --target
  local prj=${ARGS[0]:-}
  [ -n "$TARGET" ] || die "$(rt_say "$prj")"
  [ -n "$prj" ] || usage_die "$1 --target $TARGET needs PROJECT"
  prov_of "$prj"
  pymod provider layout "$PROV" render_target --would "render the project's packs for a local session" --project "$prj" --render-context >/dev/null || exit $?
  rn_main "$1"
}
rn_main() { # verb: apply|check
  local prj=${ARGS[0]:-} PY tok live
  [ -n "$prj" ] || usage_die "$1 --target $TARGET needs PROJECT"
  PY=$(dirname "$(readlink -f "$0")")/packs_render.py
  RN_W=$(mktemp -d); RN_LK=''; trap rn_cleanup EXIT
  rn_inputs "$prj" "$RN_W/in.json"
  live=$RLIVE
  [ "$1" = check ] || prov_need "$prj" "render the project's packs for a local session" project_skills_dir
  if [ "$1" = check ]; then
    # read only: the section of the skills a session would load follows; only a drifted one adds to the exit status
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

# packs link|unlink: CHECKOUT/<project skills dir of the provider> as a symbolic link to the render of the provider's render
# target. The shell gathers the facts only it knows (the content hashes of a real skills directory's skills and of the library
# packs of the same names), packs_link.py
# classifies, plans and acts. Same gating as rn_main: no --approved prints the token; apply re-plans and needs the token to match.
cl_inputs() { # project outfile operation: the render inputs plus the skills of a real project skills directory in the checkout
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
cl_main() { # verb: link|unlink
  local prj=${ARGS[0]:-} PY tok
  [ -n "$prj" ] || usage_die "packs $1 needs PROJECT"
  valid_project "$prj" || die "not a project name: $prj"
  PY=$(dirname "$(readlink -f "$0")")/packs_link.py
  if [ "$1" = unlink ]; then prov_of "$prj" "$1"
  else prov_need "$prj" "link the checkout's skills directory to the render" project_skills_dir; fi
  RN_W=$(mktemp -d); RN_LK=''; trap rn_cleanup EXIT
  # the same per-project lock as the render's apply; without a render directory there is nothing to race with
  if [ -d "$RTOP" ] && [ ! -L "$RTOP" ]; then rn_lock "$prj"; fi
  cl_inputs "$prj" "$RN_W/in.json" "$1"
  jq -r '.skipped[]? | "skipped \(.kind) \(.name): \(.why)"' "$RN_W/in.json"
  python3 -I "$PY" plan "$1" "$RN_W/in.json" "$RN_W/token" || exit 1
  # the plan is shown with what a session would load now (a drifted skill is not a reason to stop here: it only informs)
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

# skill accept|unaccept: the owner's record, in accepted.json, of a skill a session loads that qargi does not manage (see the
# audit above). Gated like packs link: the plan prints the review of the skill and a token over scope, name and content hash,
# and apply re-plans and needs the token to match. The --approved text is stored with the record, not verified. One lock
# for the file, since the acceptances of every project share it; the script writes it atomically, mode 600.
ac_main() { # verb: accept|unaccept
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

# packs check PROJECT (no --target): the places the runtimes of the project read in its checkout and what each file found there is (lib/packs_audit.py
# inventory), read only and whatever the render qualification of the runtime; --archive-unmanaged plans the move of the untracked, unmanaged ones into
# STATE/backups/checkout/PROJECT/ (archive-plan), and with its token and the owner's words moves them (archive-apply, which plans again and refuses a
# plan that moved). Under the project's render lock, as the render's apply.
inv_main() {
  local prj=${ARGS[0]:-} AUPY tok
  [ -n "$prj" ] || usage_die "packs check PROJECT [--archive-unmanaged], or packs check --target T PROJECT"
  valid_project "$prj" || die "not a project name: $prj"
  [ -f "$DA_CONF/projects/$prj.json" ] || die "no stored answers for project '$prj'"
  [ -n "$ARCHIVE" ] || [ -z "$PLAN_ARG$APPROVED" ] || usage_die "packs check PROJECT reads only: --plan and --approved go with --archive-unmanaged"
  AUPY=$(dirname "$(readlink -f "$0")")/packs_audit.py
  RTOP=$DA_STATE/render
  RN_W=$(mktemp -d); RN_LK=''; trap rn_cleanup EXIT
  # the listing makes no directory in the state: it takes the render lock only where there is a render directory to lock, and the archive makes it
  if [ -n "$ARCHIVE" ] || [ -d "$RTOP" ]; then mkdir -p "$RTOP" || fail "cannot make $RTOP"; rn_lock "$prj"; fi
  jq -n --arg p "$prj" --arg c "$(jq -r '.repo.path // ""' "$DA_CONF/projects/$prj.json")" --arg s "$DA_STATE" --arg h "$HOME" --arg f "$DA_CONF" \
    '{project:$p, checkout:$c, state:$s, home:$h, conf:$f}' > "$RN_W/inv.json"
  if [ -z "$ARCHIVE" ]; then python3 -I "$AUPY" inventory "$RN_W/inv.json" ${JSON_OUT:+--json}; exit $?; fi
  python3 -I "$AUPY" archive-plan "$RN_W/inv.json" "$RN_W/token" || exit $?
  tok=$(cat "$RN_W/token")
  [ -n "$tok" ] || exit 0   # nothing to archive: no plan, no token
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
      # the manifest of the library (no argument, or --all) or of the packs a role gets (PROJECT ROLE: what skill|tool effective print, less what the
      # compatibility filter skips): lib/packs_manifest.py, which writes nothing and reads no file through a link. It reads links.json and the role's
      # disable list and applies the filter itself, from the records it reads through descriptors (compat_filter here would open each record by its
      # path). Open to a member.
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
      # whether the packs are behind their origin: offline the last online check and what the library itself shows (drift, a local fork, an
      # origin that is unknown); --online asks each confirmed origin (lib/packs_txn.py, audited)
      [ "${#ARGS[@]}" -le 1 ] || usage_die "packs outdated [PROJECT] [--online] [--json]"
      [ -z "${ARGS[0]:-}" ] || valid_project "${ARGS[0]}" || die "not a project name: ${ARGS[0]}"
      txn outdated ${ARGS[0]:+--project "${ARGS[0]}"} ${ONLINE:+--online} ${JSON_OUT:+--json}; exit $?;;
    render)
      PRJ=${ARGS[0]:-}; ROL=${ARGS[1]:-}; OUT=${ARGS[2]:-}; [ -n "$OUT" ] || usage_die "render needs PROJECT ROLE OUTDIR"
      rm -rf "$OUT"; mkdir -p "$OUT/skills"; : > "$OUT/custom_skills.txt"; echo '[]' > "$OUT/mcp.json"; : > "$OUT/packs.tsv"
      compat_filter "$PRJ" "$ROL" cloud; skip_say "note: " >&2   # the cloud render is for the project's cloud provider
      # each pack is rendered from its verified generation (packs_txn.py snapshot: a copy read once, whose approval is present and matches and
      # whose review passes, published only then): a change of the library after the check reaches nothing
      for e in ${CP_OK[@]+"${CP_OK[@]}"}; do
        k=${e%%:*}; n=${e#*:}
        SNAP=$(python3 -I "$TXNPY" snapshot "$k" "$n" --packs "$PACKS" --state "$DA_STATE" --verb "packs render") || exit $?
        # each pack with the approved hash of the generation rendered, for the apply record of packs apply (qargi capability close reads it)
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
      # The lead's GitHub tool, when the project grants a cloud push: a fixed allowlist, read tools and
      # branch/commit/pull-request writes unattended, merges asked of the person, nothing destructive.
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
      # The baseline packs shipped in packs/ (manifest packs/baseline.json, one directory per skill under packs/skills/, per medium under packs/media/ and
      # per generator under packs/generators/, which the library keeps in skills/, media/ and generators/).
      # A pack is stored with source "qargi-baseline VERSION" and the hash it shipped with ("shipped"), so a later run can tell
      # a copy nobody edited (replaced when a newer version ships) from one the user edited (never overwritten).
      # Links are never touched. --install only adds what is missing, needs no token and never updates.
      ROOT=$(dirname "$(dirname "$(readlink -f "$0")")"); SHIP=$ROOT/packs
      [ -f "$SHIP/baseline.json" ] || die "no baseline packs shipped at $SHIP"
      jq -e '.schema == 1 and (.packs | type == "array")' "$SHIP/baseline.json" >/dev/null 2>&1 || die "$SHIP/baseline.json is not a baseline manifest"
      # a name is unique across skills, tools, media and generators: two entries of one name would each plan an add against the same empty library, and
      # the apply would install the first before the second failed, so a manifest that names a pack twice is refused before any plan
      dup=$(jq -r '[.packs[].name] | group_by(.) | map(select(length > 1) | .[0]) | first // empty' "$SHIP/baseline.json")
      [ -z "$dup" ] || fail "$SHIP/baseline.json names the pack $dup more than once: a name is unique across skills, tools, media and generators; nothing was planned"
      SRC="qargi-baseline $(cat "$ROOT/VERSION" 2>/dev/null || echo unknown)"
      # an apply (and --install) plans under the library lock, so what it stores is what it planned
      [ -z "$APPROVED$INSTALL" ] || lib_lock
      ST=() PL=() NOTE='' CMP=()   # ST: "kind|name|status|hs|old" in manifest order; PL: add/update plan lines; CMP: the declaration of each, in the same order
      cmp_of() { local x; for x in "${CMP[@]}"; do [ "${x%% *}" != "$1" ] || { jq -r 'join(",")' <<<"${x#* }"; return; }; done; }
      sub_of() { case $1 in medium) echo media;; generator) echo generators;; *) echo skills;; esac; }   # the directory of a shipped kind, in packs/ and in the library
      rows=$(jq -r '.packs[] | [.kind, .name, (.compatible_providers | if type == "array" then unique else . end | tojson)] | @tsv' "$SHIP/baseline.json") || true
      facts=$(python3 -I "$CHECKPY" shipped "$SHIP" "$PACKS" <<<"$rows" 2>/dev/null) || facts=''   # one line a pack; without it each pack is asked about on its own
      while IFS=$'\t' read -r k n c; do
        IFS=' ' read -r sound hs had <&3 || sound=no
        case $k in skill) top=SKILL.md;; medium) top=medium.json;; generator) top=generator.json;; *) die "the baseline manifest names a $k pack ($n); only skills, media and generators are shipped";; esac
        valid_slug "$n" || die "the baseline manifest names '$n', not a pack name"
        [ "$sound" = ok ] || { c=$(jq -cS 'if type == "array" then unique else . end' <<<"$c" 2>/dev/null) && python3 -I "$COMPATPY" valid "$c" >/dev/null; } || die "the baseline manifest gives the pack $n no valid compatible_providers (a list of runtime or family names, or [\"any\"])"
        D=$SHIP/$(sub_of "$k")/$n; [ -f "$D/$top" ] || die "the shipped pack $n is missing at $D"
        [ "$sound" = ok ] || review "$k" "$D" "$c" >/dev/null 2>&1 || die "the shipped pack $n fails its review (qargi skill show cannot reach it; run it through review by hand)"
        [ "$sound" = ok ] || { had=-; hs=$(python3 -I "$TXNPY" hash "$D" --compat "$c") || exit 1; }
        P=$PACKS/$(sub_of "$k")/$n; old=''; CMP+=("$n $c")
        other=''; for x in skills media generators; do [ "$x" = "$(sub_of "$k")" ] || [ ! -e "$PACKS/$x/$n" ] || other=1; done   # a pack of another kind with the name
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
        # lines shown whatever the mode: what stays as it is
        case $st in
          current) [ -n "$INSTALL" ] || printf '%-8s %s %s\n' current "$k" "$n";;
          edited) [ -n "$INSTALL" ] || printf '%-8s %s %s: edited in your library (content %s; shipped %s)\n' kept "$k" "$n" "$old" "$hs"; NOTE=1;;
          belongs) [ -n "$INSTALL" ] || printf '%-8s %s %s: the name belongs to a pack you created or imported\n' kept "$k" "$n"; NOTE=1;;
        esac
      done
      seed_one() { # kind name hs why: the shipped pack published as a new generation of the library (lib/packs_txn.py seed-one, which writes the audit
        # line packs-seed WHY NAME), under the library lock the verb holds since it planned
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
      # Evaluated from the links when called: the index of what the role has enabled, or one pack's text and the path of its files in the
      # pack's verified generation (STATE/packs/verified). Refuses what render refuses (a pack that fails its review or changed since
      # approved), and a member's run.
      PRJ=${PROJECT:-$(pymod help infer)}; ROL=$ROLE; LN=${ARGS[0]:-}
      [ -n "$PRJ" ] || usage_die "load: name the project with --project P (none was inferred from here)"
      valid_role "$ROL" || usage_die "load: --role is one of: $DA_ROLES"
      vet() { # kind name -> ends the verb unless the pack is sound; sets S, the pack in its verified generation (packs_txn.py snapshot), which the
        # text is read from and the consumer is pointed at: it outlives this command, and an edit of the library does not reach it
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
      # rendered, hashed and uploaded from a directory of this invocation alone: another apply cannot replace what this one approved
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
      # the token binds each rendered file by its path, its mode and its digest, then the agent and its settings
      tok=$({ (cd "$W/out" && find . -type f -printf '%P\t%m\n' | LC_ALL=C sort | while IFS=$'\t' read -r f m; do printf '%s\t%s\t%s\n' "$f" "$m" "$(sha256sum < "$f" | cut -c1-64)"; done)
              printf '%s|%s|%s|%s' "$aid" "$aver" "$anth" "$off"; } | plan_token)
      if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: --plan $tok --approved \"<the user's go-ahead>\")"; exit 0; fi
      need_token "$tok"; audit_log packs-apply "$INST agent $aid v$aver"
      cust='[]'
      if [ -s "$W/out/custom_skills.txt" ]; then
        # staged from this invocation's render, checked as the render checks its own copy: a copy that fails ends the apply before any upload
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
      # the apply record: what this apply gave the instance, each pack with the approved hash it was rendered from (STATE/packs/applied/INSTANCE.json,
      # mode 600), and the deployment, the agent and the version the deployment was read back to pin; qargi capability close reads it for the
      # delivery of the cloud surface, and only while the instance registered under that name is that deployment, agent and version. It is written
      # under the instance's lock (lock_open9: applies of one instance one at a time) into a temporary file of its own (mktemp, an exclusive
      # create) renamed over the record; a version that was not read back, or a write that fails, removes the record that was there before, so the delivery
      # reads unknown and never yes from an earlier apply.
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
      # a member's draft: lib/packs_run_draft.py resolves the run through the lead's state (verified, applied: done), reads the draft from the tip the
      # apply recorded, confined, and hands it to the same transaction (one review, the plan token, the owner's words). Descriptor 7 is closed for it:
      # it takes the run's lifecycle lock on that one
      [ "${#ARGS[@]}" = 0 ] || usage_die "import --from-run RUN takes no SOURCE: the draft is read from the run (--path .qargi-drafts/...)"
      [ -n "$SUBPATH" ] || usage_die "import --from-run RUN needs --path: .qargi-drafts/skills/NAME or .qargi-drafts/tools/NAME.tool.json"
      [ -z "$NAME$REF$COMMIT$TOOL_LIST$REGISTRY_ENTRY" ] || usage_die "import --from-run takes no --name, --ref, --commit, --tool-list or --registry-entry: the path names the pack, and a tool's listing is the draft's own NAME.tools-list.json"
      COMPAT=$(compat_need) || exit 1
      # --research DIGEST|none goes with it: a report the capability records is of another candidate than the draft (research-entry-mismatch)
      python3 -I "$(dirname "$(readlink -f "$0")")/packs_run_draft.py" import "$KIND" --from-run "$FROM_RUN" --path "$SUBPATH" --compat "$COMPAT" \
        ${CAPABILITY:+--capability "$CAPABILITY"} ${RESEARCH:+--research "$RESEARCH"} --packs "$PACKS" --state "$DA_STATE" --conf "$DA_CONF" ${PLAN_ARG:+--plan "$PLAN_ARG"} \
        ${APPROVED:+--approved "$APPROVED"} ${ASKED:+--asked "$ASKED"} ${PLAN_OUT:+--plan-out "$PLAN_OUT"} 7>&-
      exit $?
    fi
    # the source is acquired confined (lib/packs_origin.py: an https git URL, or a local directory, a file for a tool), reviewed, planned and stored as
    # one transaction of lib/packs_txn.py, with its origin recorded
    SRC=${ARGS[0]:-}; [ -n "$SRC" ] || usage_die "import needs a SOURCE (a directory or file, or an https git URL)"
    COMPAT=$(compat_need) || exit 1   # before anything is fetched: the declaration is part of what is approved
    txn import "$KIND" "$SRC" --compat "$COMPAT" ${NAME:+--name "$NAME"} ${REF:+--ref "$REF"} ${COMMIT:+--commit "$COMMIT"} ${SUBPATH:+--path "$SUBPATH"} \
      ${TOOL_LIST:+--tool-list-file "$TOOL_LIST"} ${RESEARCH:+--research "$RESEARCH"} ${CAPABILITY:+--capability "$CAPABILITY"} \
      ${REGISTRY_ENTRY:+--registry-entry "$REGISTRY_ENTRY"} ${ONLINE:+--online} ${DRAFT:+--draft}
    exit $?;;
  list)
    PRJ=${ARGS[0]:-}; ROL=${ARGS[1]:-}; lopts=()
    # one process lists them all (packs_check.py list); the packs the role gets are asked of effective once, not once per pack
    [ -z "$PRJ" ] || [ -z "$ROL" ] || lopts=(--attached "$(effective "$PRJ" "$ROL")" --label "$PRJ/$ROL")
    python3 -I "$CHECKPY" list "$KIND" "$PACKS" ${lopts[@]+"${lopts[@]}"};;
  show)
    NAME=${ARGS[0]:-}; P=$(item_path "$KIND" "$NAME"); [ -e "$P" ] || die "no such $KIND in the library"
    echo "path: $P"; jq . "$(record_of "$P")" 2>/dev/null
    # the origin, and the last origin check (packs outdated --online): a record made before origins were recorded is origin unknown, its source a hint
    jq -r '(.origin // null) as $o | if $o == null or ($o | type) != "object" then "origin: unknown (a source hint only: " + ((.source // "none") | tostring) + "; confirm it with update --set-origin)"
      else "origin: " + (($o.type // "unknown") | tostring) + (if $o.url then " " + ($o.url | tostring) else "" end) + (if $o.ref then " ref " + ($o.ref | tostring) else "" end)
      + (if $o.commit then " commit " + ($o.commit | tostring) else "" end) + (if ($o.path // "") != "" then " path " + ($o.path | tostring) else "" end)
      + (if $o.type == "registry" then " entry " + (($o.id // "?") | tostring) + " remote " + (($o.remote_url // "none") | tostring) else "" end) end' "$(record_of "$P")" 2>/dev/null \
      | python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import packs_check as C; sys.stdout.write("".join(C.esc(l.rstrip("\n")) + "\n" for l in sys.stdin))' "$(dirname "$(readlink -f "$0")")"
    # the last origin check only while it was made of the origin the pack has now (its URL, ref and commit; of a registry origin its entry, version and
    # entry digest), as packs outdated reports it
    jq -r --arg k "$KIND:$NAME" --slurpfile r "$(record_of "$P")" '(.packs[$k] // null) as $c | ($r[0].origin // {}) as $o
      | (if $o.type == "registry" then ["id", "version", "entry_digest"] else ["url", "ref", "commit"] end) as $keys
      | if $c == null or ($c | type) != "object" then empty
        elif all($keys[]; . as $x | $c[$x] == $o[$x]) then "last origin check: \($c.state) \($c.detail // "") (checked \($c.checked_at // "at a time not recorded"))"
        else "last origin check: none of this origin (the last one was made of another origin)" end' "$DA_STATE/packs/origin-check.json" 2>/dev/null \
      | python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import packs_check as C; sys.stdout.write("".join(C.esc(l.rstrip("\n")) + "\n" for l in sys.stdin))' "$(dirname "$(readlink -f "$0")")" || true
    jq -r --arg k "$KIND:$NAME" '.links[] | select(.pack==$k) | "link: " + tostring' "$LINKS"; review "$KIND" "$P" || true;;
  seal)
    # the declaration and the server's tool listing are approved with the content: --compatible and --tool-list FILE replace them, else the record's stand;
    # origin and research are kept, exec is the list of the executable files approved
    NAME=${ARGS[0]:-}; valid_slug "$NAME" || usage_die "seal needs a NAME"
    COMPAT=''; [ -z "$COMPAT_ARG" ] || { COMPAT=$(compat_parse "$COMPAT_ARG") || exit 1; }
    txn seal "$KIND" "$NAME" ${COMPAT:+--compat "$COMPAT"} ${TOOL_LIST:+--tool-list-file "$TOOL_LIST"}; exit $?;;
  update)
    # a new commit of the pack's confirmed origin, shown as a diff review and planned against the old and the new approval; or, with --set-origin, the
    # origin itself (the content is not changed): lib/packs_txn.py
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
    # with --runtime R: what a run of the role on R selects, by the steps of the member skill selection (lib/member_skills.py), the packs
    # matched against R and never against the project's own runtime; a note on standard error says what R is to the project
    if [ -n "$RUNTIME_ARG" ]; then
      [ "${#ARGS[@]}" = 2 ] || usage_die "usage: qargi skill effective PROJECT ROLE [--runtime NAME]"
      [[ $RUNTIME_ARG =~ ^[a-z][a-z0-9-]{0,39}$ ]] || usage_die "--runtime: a runtime name (lower-case letters, digits and '-')"
      pymod member_skills effective "${ARGS[0]}" "${ARGS[1]}" "$RUNTIME_ARG"; exit $?
    fi
    # what the role gets: the packs its project's provider can use (on the local or the cloud surface), then, as "skipped KIND NAME: why", the ones it cannot
    compat_filter "${ARGS[0]:-}" "${ARGS[1]:-}" local,cloud
    printf '%s\n' ${CP_OK[@]+"${CP_OK[@]}"} | grep "^$KIND:" | sed "s/^$KIND://"
    skip_say '' | grep "^skipped $KIND " || true
    # a project with extra runtimes: this answer is the own runtime's, and a run on an extra runtime selects its own (said on standard error)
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
    # drift and review of every pack, one process (packs_check.py check)
    if [ "${#names[@]}" -gt 0 ]; then any=1; python3 -I "$CHECKPY" check "$KIND" "$PACKS" "${names[@]}" || rc=1; fi
    if [ -n "$any" ]; then :
    elif none_linked "$PRJ"; then echo "no pack is linked to any role of $PRJ"
    else echo "no $KIND packs reach $PRJ/$ROL"; fi
    # the skills qargi ships (packs/) whose copy in the library differs from the shipped one: reported only, the library is changed with a plan (stale, packs_check.py)
    [ "$KIND" != skill ] || python3 -I "$CHECKPY" stale "$(dirname "$(dirname "$(readlink -f "$0")")")/packs" "$PACKS" || true
    exit $rc;;
  remove)
    NAME=${NAME:-${ARGS[0]:-}}; valid_slug "$NAME" || usage_die "remove needs a NAME"; P=$(item_path "$KIND" "$NAME"); [ -e "$P" ] || die "no such $KIND in the library"
    lib_lock
    [ "$(jq -r --arg k "$KIND:$NAME" '[.links[] | select(.pack==$k)] | length' "$LINKS")" = 0 ] || die "$NAME is linked; unlink it from every scope first (qargi $KIND show $NAME)"
    # nothing else keeps a copy of a library entry: it is archived first (lib/run_archive.py: read back and compared), and stays when that cannot be done
    rec=$(record_of "$P"); kept=''
    for f in "$P" "$rec"; do
      [ -e "$f" ] && [ "$f" != "$P/.pack.json" ] || continue      # the record of a skill lies in its directory
      out=$(python3 -I "$(dirname "$(readlink -f "$0")")/run_archive.py" path "$DA_STATE" "$KIND-$(basename "$f")" "$(readlink -f "$(dirname "$f")")/$(basename "$f")" 2>&1) \
        || fail "$KIND $NAME was not removed: ${out%%$'\n'*}"
      [[ $out != nothing* ]] || continue                          # empty directories only
      out=${out%%$'\n'*}; out=${out#archive }; out=${out% *}; out=${out% *}; echo "archived $f: $out (to restore: tar -xzf $(printf %q "$out") -C AN-EMPTY-DIRECTORY, then move $KIND-$(basename "$f") from there to $f)"; kept="$kept $out"
    done
    # the audit line comes first: wherever this stops, an entry that is gone has its line. Both names then go by a rename, so an entry is there whole or gone
    old=$(dirname "$P")/.$NAME.removed.$$
    [ -w "$(dirname "$P")" ] || fail "$KIND $NAME was not removed: $(dirname "$P") cannot be written"
    ( audit_log "$KIND-remove" "$NAME${kept:+ archived to$kept}" ) || fail "$KIND $NAME was not removed: its audit line could not be written"
    unmoved() { # FILE: the line above is not true, so a second one says so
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

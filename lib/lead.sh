#!/usr/bin/env bash
# The lead session: its context, and the cloud lead's push grant as one guided flow. Only the lead ever pushes; members never do.
#
#   lead.sh grant  PROJECT [--from-file F]   create or rotate the grant: token, vault, GitHub tool, prompt
#   lead.sh status PROJECT                   what is in place and what is missing (read-only; the cloud is asked only for a cloud grant)
#   lead.sh revoke PROJECT                   take the grant away again
#   lead.sh usage [--project P] [--session ID | --transcript FILE] [--json]
#                                            how much of this session's context is in use (read-only, lib/lead_usage.py)
#   lead.sh compact-check [--project P] [--advise] [--json]
#                                            exit 0 when a compact is safe now, 1 when not, with the reasons and what to re-read after it
#   lead.sh state export --out DIR [--project P] [--json]
#   lead.sh state import DIR [--repo DIR] [--plan TOKEN --approved WORDS] [--json]
#   lead.sh move-check [--project P] [--json]
#                                            the lead's state as a bundle a new seat imports, and whether a move would lose anything (lib/lead_state.py)
#
# grant and revoke are interactive: each step prints its plan and asks you at the terminal. The first step of
# grant records the cloud lead's push grant, a widening of the push answers: after your yes it asks you to type
# your words, and those words, never a sentence qargi writes, are the approval it records (an empty line skips
# the step and changes nothing). For the other steps, and for revoke, which only narrows the push answers, your
# answer at the terminal is the approval that is recorded. They never run without a terminal, and a member run
# is refused before anything is asked; the lead's session uses the separate verbs (credential setup, packs
# apply, instances refresh-prompt) with your words in --approved.
. "$(dirname "$0")/lib.sh"

here=$(dirname "$(readlink -f "$0")")
TTY_IN=${QARGI_TTY_IN:-/dev/tty}; TTY_OUT=${QARGI_TTY_OUT:-/dev/tty}    # the tests answer the prompts through these

verb=${1:-}
case $verb in
  usage|compact-check)
    # the lead's context: read only; the project is --project or the one the checkout belongs to. An unreadable transcript is "unknown", not an error.
    shift
    ctx_args=() ctx_proj=''
    while [ $# -gt 0 ]; do
      case $1 in
        --project) [ $# -ge 2 ] || usage_die "--project needs a value"; ctx_proj=$2; shift 2;;
        --session|--transcript)
          [ "$verb" = usage ] || usage_die "compact-check takes no $1"
          [ $# -ge 2 ] || usage_die "$1 needs a value"; ctx_args+=("$1" "$2"); shift 2;;
        --json) ctx_args+=("$1"); shift;;
        --advise) [ "$verb" = compact-check ] || usage_die "usage takes no --advise"; ctx_args+=("$1"); shift;;
        *) usage_die "usage: qargi lead usage [--project P] [--session ID | --transcript FILE] [--json]; qargi lead compact-check [--project P] [--advise] [--json]";;
      esac
    done
    [ -n "$ctx_proj" ] || ctx_proj=$(pymod help infer)
    pymod lead_usage "$verb" --state "$DA_STATE" --conf "$DA_CONF" --project "$ctx_proj" ${ctx_args[@]+"${ctx_args[@]}"}; exit $?;;
  state|move-check)
    # the lead's state as a bundle a new seat imports (lib/lead_state.py): export and move-check only read (export writes the bundle into
    # --out DIR); import prints its plan and a plan token, and with --plan TOKEN --approved WORDS writes what the plan says, after verifying all of it
    shift
    st_verb=move-check st_proj='' st_dir='' st_args=()
    st_usage="usage: qargi lead state export --out DIR [--project P] [--json]; qargi lead state import DIR [--repo DIR] [--plan TOKEN --approved WORDS] [--json]; qargi lead move-check [--project P] [--json]"
    if [ "$verb" = state ]; then
      st_verb=${1:-}; shift || true
      case $st_verb in export|import) ;; *) usage_die "$st_usage";; esac
    fi
    while [ $# -gt 0 ]; do
      case $1 in
        --project) [ "$st_verb" != import ] || usage_die "import takes the project from the bundle: $st_usage"
                   need_val "$1" $#; st_proj=$2; shift 2;;
        --out) [ "$st_verb" = export ] || usage_die "$st_usage"; need_val "$1" $#; st_args+=(--out "$2"); shift 2;;
        --repo) [ "$st_verb" = import ] || usage_die "$st_usage"; need_val "$1" $#; st_args+=(--repo "$2"); shift 2;;
        --plan|--approved) [ "$st_verb" = import ] || usage_die "$st_usage"; need_val "$1" $#; st_args+=("$1" "$2"); shift 2;;
        --json) st_args+=(--json); shift;;
        -*) usage_die "unknown option $1: $st_usage";;
        *) { [ "$st_verb" = import ] && [ -z "$st_dir" ]; } || usage_die "$st_usage"; st_dir=$1; shift;;
      esac
    done
    if [ "$st_verb" = import ]; then
      [ -n "$st_dir" ] || usage_die "$st_usage"
      pymod lead_state import "$st_dir" --state "$DA_STATE" --conf "$DA_CONF" ${st_args[@]+"${st_args[@]}"}; exit $?
    fi
    [ -n "$st_proj" ] || st_proj=$(pymod help infer)
    [ -n "$st_proj" ] || usage_die "which project? Give --project NAME or run this inside its repository"
    valid_project "$st_proj" || usage_die "not a project name: $st_proj"
    pymod lead_state "$st_verb" --state "$DA_STATE" --conf "$DA_CONF" --project "$st_proj" ${st_args[@]+"${st_args[@]}"}; exit $?;;
esac
PROJECT=${2:-}; shift 2 || true
valid_project "$PROJECT" || usage_die "usage: lead.sh grant|status|revoke PROJECT"
PCFG=$DA_CONF/projects/$PROJECT.json
[ -f "$PCFG" ] || die "no stored answers for $PROJECT: run /qargi-project first"
LEAD=$PROJECT-lead
FROM=''
while [ $# -gt 0 ]; do
  case $1 in
    --from-file) need_val "$1" $#; FROM=$2; shift 2;;
    *) usage_die "unknown option $1";;
  esac
done

interactive() { [ -r "$TTY_IN" ] && [ -w "$TTY_OUT" ]; }
need_tty() { interactive || die "$verb is interactive: run it in a terminal (from Claude Code: ! qargi lead $verb $PROJECT)"; }
ask() { local a=; printf '%s ' "$1" > "$TTY_OUT"; read -r a < "$TTY_IN" || true; printf '%s' "$a"; }
confirm() { case $(ask "$1 [y/N]") in y|Y|yes|YES) return 0;; *) return 1;; esac; }
# confirm_words PROMPT: ask PROMPT [y/N] and, on a yes, the owner's words, both from one opening of the terminal; prints the words. Fails on any other
# answer and on an empty line of words
confirm_words() {
  local a='' w=''
  {
    printf '%s [y/N] ' "$1" > "$TTY_OUT"; read -r a || true
    case $a in y|Y|yes|YES) ;; *) return 1;; esac
    printf '%s ' "Your words for this grant (they are recorded as the approval):" > "$TTY_OUT"; read -r w || true
  } < "$TTY_IN"
  [ -n "$w" ] || return 1
  printf '%s' "$w"
}
# member_refuse: grant and revoke change the cloud lead's push grant, which a member never does: refused before anything is asked or read (member-lead-verb,
# exit 2); a check that cannot tell is refused too (fail closed)
member_refuse() {
  local mrc=0
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 3)' "$here" || mrc=$?
  case $mrc in
    3) return 0;;
    0) echo "qargi: lead $verb is not available in a member run: it changes the cloud lead's push grant; nothing was changed" >&2
       QARGI_VERB="lead $verb" refuse member-lead-verb;;
    *) echo "qargi: lead $verb could not tell whether this is a member run (the check failed with status $mrc); refused: it changes the cloud lead's push grant; nothing was changed" >&2; exit 2;;
  esac
}
ASKED="interactive: qargi lead $verb $PROJECT"
APPROVAL="interactive: confirmed at the terminal by $(id -un) at $(now)"
ok() { printf '  %-9s %s\n' "$1" "$2"; }

# step [--words] TITLE QARGI-ARGUMENTS...: print the call's plan, ask, then apply exactly that plan. The plan is the call's --json
# output (lib/jsonplan.py): its text and its token are read from the fields, not out of text. Error output follows the plan.
# With --words the approval is the owner's words typed after the yes (confirm_words), else the confirmation at the terminal.
step() {
  local words='' title doc err tok approval=$APPROVAL qargi=$here/../bin/qargi
  [ "$1" != --words ] || { words=1; shift; }
  title=$1; shift
  echo; echo "== $title"
  err=$(mktemp)
  doc=$("$qargi" "$@" --json 2>"$err") || { jq -r '.plan // .output // empty' <<<"$doc" 2>/dev/null; cat "$err"; rm -f "$err"; die "could not plan: $title"; }
  jq -r '.plan // .output // empty' <<<"$doc"; cat "$err"; rm -f "$err"
  tok=$(jq -r '.token // empty' <<<"$doc")
  [ -n "$tok" ] || return 0
  if [ -n "$words" ]; then approval=$(confirm_words "Apply this?") || { echo "skipped: $title"; return 1; }
  else confirm "Apply this?" || { echo "skipped: $title"; return 1; }; fi
  QARGI_NESTED='' "$qargi" "$@" --plan "$tok" --approved "$approval" 2>&1 | tail -4
}

lead_state() { # sets: INST AGENT AVER HAS_TOOL HAS_PUSH HAS_MEMBERS VAULT DEPVAULTS
  INST=$(jq -c --arg n "$LEAD" '.[$n] // empty' "$REG" 2>/dev/null)
  AGENT='' AVER='' HAS_TOOL='' HAS_PUSH='' DEPVAULTS=''
  [ -n "$INST" ] || return 0
  AGENT=$(jq -r .agent.id <<<"$INST")
  local ag; ag=$(ant beta:agents retrieve --agent-id "$AGENT" </dev/null 2>/dev/null) || return 0
  AVER=$(jq -r .version <<<"$ag")
  HAS_TOOL=$(jq -r '[.mcp_servers[]? | select(.name == "github")] | length > 0' <<<"$ag")
  HAS_PUSH=$(jq -r '(.system // "") | contains("# Push") and contains("branches named")' <<<"$ag")
  MEMBERS=$(jq -c '[.multiagent.agents[]? | {id, version}]' <<<"$ag")
  DEPVAULTS=$(ant beta:deployments retrieve --deployment-id "$(jq -r .deployment_id <<<"$INST")" </dev/null 2>/dev/null | jq -r '(.vault_ids // []) | join(" ")')
}

# flow_line: what the flow pushes by itself, in the words a plan of the push answers uses (lib/gated_answers.py push_flow)
flow_line() { python3 -I "$here/gated_answers.py" push-flow "$PCFG"; }
# words_line: for push answers wider than the defaults (a row of push-changed against nothing stored is widened: lead.push.local true,
# lead.push.cloud branches, branches.push_features other than never), what the newest project:push-grant line of this project in the audit
# log says of them: its words when its policy (the first 12 hex of the sha256 of the push-policy line it stored) is the one stored now, that
# the grant changed since when it is another, or that none is recorded. Each form says the log is a record to read and not an approval: the
# lead writes it, and an imported archive can bring lines. Nothing here approves or refuses anything. The path is named with the project set or
# unset line written just before it by the same command, when that line is there; a character a line never shows is printed as ?
words_line() {
  local rows pol sha f=$DA_STATE/audit.log text src=/dev/null
  local caveat="The log is a record to read, not an approval: whoever writes it, or imports an archive, can add a line"
  rows=$(python3 -I "$here/gated_answers.py" push-changed "$PCFG") && pol=$(python3 -I "$here/gated_answers.py" push-policy "$PCFG") \
    || { ok "words" "the push answers of $PROJECT could not be read, so no line of the audit log is compared with them. $caveat"; return 0; }
  awk -F'\t' '$4 == "widened" { w = 1 } END { exit !w }' <<<"$rows" || return 0
  sha=$(printf '%s' "$pol" | sha256sum | cut -c1-12)
  [ ! -e "$f" ] || src=$f
  # asked here, since jq behind the grep does not see a file that cannot be read
  if [ ! -r "$src" ] || { [ "$src" != /dev/null ] && [ ! -f "$src" ]; }; then ok "words" "the audit log $f could not be read, so no line of it is compared with this grant. $caveat"; return 0; fi
  text=$(jq -nrR --arg p "$PROJECT" --arg sha "$sha" --arg caveat "$caveat" '
    def shown: tostring | gsub("[\\x{0}-\\x{1f}\\x{7f}-\\x{9f}\\x{200b}-\\x{200f}\\x{2028}-\\x{202e}\\x{2066}-\\x{2069}\\x{feff}]"; "?");
    def two: split(" ")[0:2];
    reduce (inputs | (fromjson? // null) | select(type == "object" and (.detail | type) == "string" and (.detail | startswith($p + " ")))) as $l
      ({prev: null, last: null};
       if $l.verb == "project:push-grant" then
         .last = ($l + {via: (if .prev != null and (.prev.detail | two) == ($l.detail | two) then (.prev.verb | ltrimstr("project:")) else null end)})
       elif $l.verb == "project:set" or $l.verb == "project:unset" then .prev = $l
       else . end)
    | .last
    | if . == null then
        "no project:push-grant line of the audit log matches this grant: it was stored before the push answers took a plan and the owner\u0027s words, or written outside qargi project set. " + $caveat
      elif ((.detail | capture("\\(policy (?<s>[0-9a-f]{12}):") | .s) // "") == $sha then
        "the newest project:push-grant line of the audit log for this grant (" + (.ts // "" | shown) + ", "
          + (if .via then "project " + .via + " " else "" end) + (.detail | two | .[1] // "" | shown)
          + ") records: " + (.approved // "" | shown | tojson) + ". " + $caveat
      else
        "the stored grant is not the one of the newest project:push-grant line of the audit log (" + (.ts // "" | shown)
          + "): it was changed since, outside qargi project set or by a narrowing. " + $caveat
      end' 2>/dev/null < <(LC_ALL=C grep -aE 'project:(push-grant|set|unset)"' "$src")) || { ok "words" "the audit log $f could not be read, so no line of it is compared with this grant. $caveat"; return 0; }
  ok "words" "$text"
}

status() {
  local lp tf vid mode
  lp=$(jq -c '.lead.push // {}' "$PCFG")
  echo "Lead of $PROJECT: who may push"
  echo "  members     instructed to return patches without pushing; protection depends on their runtime"
  ok "this session" "$(jq -r 'if .local then "may push agent branches and open pull requests; merges and releases need your explicit word (the pattern is an instruction: only branch protection on origin enforces it)" else "no grant: asks before every push it makes by hand (what feature finish pushes is in the line flow)" end' <<<"$lp")"
  ok "flow" "$(flow_line)"
  words_line
  python3 -B -I "$here/approvals_report.py" status "$PROJECT" || ok "no words" "what was done without words could not be read (qargi report approvals)"
  if [ "$(jq -r '.cloud // "none"' <<<"$lp")" != branches ]; then
    ok "cloud lead" "no grant: it never pushes   (create one: qargi lead grant $PROJECT)"; return 0
  fi
  # the cloud lines ask the cloud: only now is a login needed, so a project with no cloud grant reads the lines above without one
  ant_ok
  ok "cloud lead" "may push $(jq -r '.branch_pattern // "agent/*"' <<<"$lp") and open pull requests (an instruction: its token can write to every branch that origin does not protect); merge: $(jq -r '.merge // "ask"' <<<"$lp"); releases: not through this tool"
  tf=$(jq -r '.credential_file // ""' <<<"$lp"); vid=$(jq -r '.vault_id // ""' <<<"$lp")
  if [ -f "$tf" ]; then mode=$(stat -c %a "$tf"); [ "$mode" = 600 ] && ok "token file" "$tf (mode 600)" || ok "token file" "$tf has mode $mode: chmod 600 it"; else ok "token file" "MISSING ($tf)"; fi
  if [ -n "$vid" ]; then
    local n; n=$(ant beta:vaults:credentials list --vault-id "$vid" </dev/null 2>/dev/null | jq -r 'select((.archived_at // null) == null) | .id' | grep -c . || true)
    [ "$n" -ge 1 ] && ok "vault" "$vid with $n active credential" || ok "vault" "$vid has NO active credential: qargi lead grant $PROJECT"
  else ok "vault" "MISSING: qargi lead grant $PROJECT"; fi
  lead_state
  if [ -z "$INST" ]; then ok "lead agent" "not provisioned: qargi provision plan $LEAD"; return 0; fi
  ok "lead agent" "$AGENT v$AVER"
  [ "$HAS_TOOL" = true ] && ok "GitHub tool" "attached" || ok "GitHub tool" "MISSING: qargi packs apply $LEAD"
  [ "$HAS_PUSH" = true ] && ok "Push rules" "in its prompt" || ok "Push rules" "MISSING from its prompt: qargi instances refresh-prompt $LEAD"
  case " $DEPVAULTS " in *" $vid "*) ok "deployment" "the vault is attached";; *) ok "deployment" "the vault is NOT attached: qargi lead grant $PROJECT";; esac
  # members are pinned by version; a newer member version means the lead should be updated
  local line id v cur stale=0
  for line in $(jq -r '.[] | "\(.id):\(.version)"' <<<"$MEMBERS"); do
    id=${line%%:*}; v=${line##*:}
    cur=$(ant beta:agents retrieve --agent-id "$id" </dev/null 2>/dev/null | jq -r .version)
    [ "$cur" = "$v" ] || { stale=1; ok "member" "$id pinned at v$v, current v$cur: re-point the lead: qargi instances refresh-prompt $LEAD"; }
  done
  [ "$stale" = 0 ] && ok "members" "all pinned at their current versions"
  return 0
}

grant() {
  member_refuse; need_tty; need_repo_url "$PROJECT" "lead grant"; ant_ok
  jq -e '(.teams // {}) | length > 0' "$PCFG" >/dev/null || die "$PROJECT defines no teams, so there is no lead to grant"
  lead_state
  [ -n "$INST" ] || die "the lead is not provisioned yet: qargi provision plan $LEAD, then apply it"
  local slug; slug=$(jq -r .repo.url "$PCFG"); slug=${slug#https://github.com/}; slug=${slug%.git}
  echo "Grant the cloud lead of $PROJECT the right to push to $slug."
  echo "Only the lead pushes, never a member. It may create agent/* branches and open pull requests;"
  echo "merging is asked of you each time. It cannot publish releases."
  tmp=$(mktemp -d); chmod 700 "$tmp"; trap 'rm -rf "$tmp"' EXIT
  tf=$tmp/token
  if [ -n "$FROM" ]; then tr -d ' \t\r\n' < "$FROM" > "$tf"
  else
    cat <<EOF

You need a fine-grained token for this one repository. Create it at
  https://github.com/settings/personal-access-tokens/new
  Resource owner: $(printf '%s' "$slug" | cut -d/ -f1)    Repository access: Only select repositories -> $slug
  Repository permissions: Contents = Read and write, Pull requests = Read and write (Metadata read is added)
  Nothing else: no Administration, no Workflows, no other repositories.
EOF
    confirm "Have you created it?" || { echo "Come back with it: qargi lead grant $PROJECT"; return 1; }
    printf 'Paste the token (input is hidden): ' > "$TTY_OUT"; local t; read -rs t < "$TTY_IN"; echo > "$TTY_OUT"
    ( umask 077; printf '%s' "$t" | tr -d ' \t\r\n' > "$tf" ); t=''
  fi
  [ -s "$tf" ] || die "no token given"
  step --words "1/3 Check the token, store it, create the vault and record the grant" \
    credential setup lead-push "$PROJECT" --from-file "$tf" --asked "$ASKED" || return 1
  lead_state
  if [ "$HAS_TOOL" = true ]; then echo; echo "== 2/3 GitHub tool: already attached to the lead"; else
    step "2/3 Give the lead the GitHub tool" packs apply "$LEAD" --asked "$ASKED" || return 1
  fi
  lead_state
  if [ "$HAS_PUSH" = true ]; then echo; echo "== 3/3 Push rules: already in the lead's prompt"; else
    step "3/3 Give the lead its Push rules" instances refresh-prompt "$LEAD" --asked "$ASKED" || return 1
  fi
  audit_log lead-grant "$PROJECT"
  echo; status
  echo; echo "Done. Releases remain lead-owned under the release gates. To undo this: qargi lead revoke $PROJECT"
}

revoke() {
  member_refuse; need_tty; ant_ok
  local lp vid tf; lp=$(jq -c '.lead.push // {}' "$PCFG")
  [ "$(jq -r '.cloud // "none"' <<<"$lp")" = branches ] || { echo "The cloud lead of $PROJECT has no push grant."; return 0; }
  vid=$(jq -r '.vault_id // ""' <<<"$lp"); tf=$(jq -r '.credential_file // ""' <<<"$lp")
  echo "Take the push grant away from the cloud lead of $PROJECT:"
  echo "  - record cloud: none in the project answers, remove the GitHub tool and the Push rules from the lead"
  echo "  - detach and archive the vault credential ($vid) and delete the token file ($tf)"
  confirm "Revoke?" || { echo "Nothing changed."; return 1; }
  # cloud none narrows the push answers, so the set is plain; were the stored grant changed meanwhile so that this value widened one of them, the gate
  # of project set refuses it and nothing is taken away
  "$here/project.sh" set "$PROJECT" lead.push "$(jq -c '.cloud = "none" | del(.credential_file, .vault_id)' <<<"$lp")" >/dev/null || die "could not update the project answers"
  step "1/2 Remove the GitHub tool from the lead" packs apply "$LEAD" --asked "$ASKED" || true
  step "2/2 Rebuild the lead's prompt without the Push rules" instances refresh-prompt "$LEAD" --asked "$ASKED" || true
  local li did c
  li=$(jq -c --arg n "$LEAD" '.[$n] // empty' "$REG")
  if [ -n "$li" ] && [ -n "$vid" ]; then
    did=$(jq -r .deployment_id <<<"$li")
    ant beta:deployments update --deployment-id "$did" --vault-id '[]' </dev/null >/dev/null 2>&1 && echo "vault detached from the deployment" || echo "could not detach the vault from the deployment: do it by hand"
    for c in $(ant beta:vaults:credentials list --vault-id "$vid" </dev/null 2>/dev/null | jq -r 'select((.archived_at // null) == null) | .id'); do
      ant beta:vaults:credentials archive --vault-id "$vid" --credential-id "$c" </dev/null >/dev/null 2>&1 && echo "credential $c archived"
    done
  fi
  [ -z "$tf" ] || { rm -f "$tf" && echo "token file deleted"; }
  audit_log lead-revoke "$PROJECT"
  echo
  echo "Last step, which only you can do: revoke the token on GitHub (Settings -> Developer settings -> Fine-grained tokens)."
}

case $verb in
  grant) grant;;
  status) status;;
  revoke) revoke;;
  *) usage_die "usage: lead.sh grant|status|revoke PROJECT";;
esac

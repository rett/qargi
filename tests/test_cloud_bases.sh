#!/usr/bin/env bash
# The two cloud bases (worker: write class, reviewer: read-only class) and the safety rules around them. Offline, a fake ant.
# Run: tests/test_cloud_bases.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
trap 'rm -rf "$T" "$HERMETIC"' EXIT
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s FAKE=$T/fake
unset QARGI_PROJECT
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/bin" "$FAKE"

cat > "$T/bin/ant" <<'EOS'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE/ant.log"
case $1 in
  beta:deployments) case ${2:-} in
      run) echo '{"session_id":"sesn_1"}';;
      retrieve) echo '{"id":"depl_P","archived_at":null,"agent":{"id":"agent_P","version":1},"budget":{"max_list_cost":{"amount":"500"}}}';;
      *) echo '{}';;
    esac;;
  beta:environments) case ${2:-} in
      list) [ ! -e "$FAKE/env-list-fails" ] || exit 1; cat "$FAKE/envs" 2>/dev/null;;
      retrieve) [ -e "$FAKE/env-reads" ] || exit 1; echo '{"config":{"packages":{"apt":["not-in-the-plan"]}}}';;
      update) exit 1;;
    esac;;
  beta:agents) echo '{"id":"agent_P","version":1,"model":{"id":"a-model"}}';;
  beta:sessions) echo '{"status":"idle","budget":{"max_list_cost":{"amount":"500"}}}';;
  apply) while [ $# -gt 0 ]; do [ "$1" = --lock-file ] && lock=$2; shift; done   # a real apply records what it created
         case " $* " in *' --dry-run '*) ;; *) [ -z "${lock:-}" ] || echo '{"resources":{"deployment-standby":{"id":"depl_P"}}}' > "$lock";; esac;;
esac
exit 0
EOS
chmod 755 "$T/bin/ant"; export PATH=$T/bin:$PATH

mkdir -p "$T/c/roles/audit" "$T/c/roles/probe" "$T/c/roles/odd"
printf '{"class":"read-only"}\n' > "$T/c/roles/audit/role.json"; printf '# Role: audit\n\nList the dependencies.\n' > "$T/c/roles/audit/ROLE.md"
printf '{"class":"write"}\n' > "$T/c/roles/probe/role.json"; printf '# Role: probe\n\nTry things.\n' > "$T/c/roles/probe/ROLE.md"
printf '{"class":"sudo"}\n' > "$T/c/roles/odd/role.json"; printf '# Role: odd\n\nUnknown class.\n' > "$T/c/roles/odd/ROLE.md"

. lib/lib.sh

cls() { instance_class "$1" 2>/dev/null; }
[ "$(cls worker)" = write ] && ok "the worker base is write" || no "worker: $(cls worker)"
[ "$(cls reviewer)" = read-only ] && ok "the reviewer base is read-only" || no "reviewer: $(cls reviewer)"
[ "$(cls build)" = write ] && [ "$(cls write)" = write ] && [ "$(cls test)" = write ] && ok "legacy build, write and test stay write" || no "legacy write roles"
[ "$(cls review)" = read-only ] && ok "legacy review stays read-only" || no "review: $(cls review)"
[ "$(cls lead)" = coordinator ] && ok "lead is the coordinator class" || no "lead: $(cls lead)"
[ "$(cls audit)" = read-only ] && [ "$(cls probe)" = write ] && ok "roles of yours keep their class" || no "own roles: $(cls audit) $(cls probe)"
[ "$(cls nosuch)" = read-only ] && ok "an unknown name fails closed: read-only" || no "nosuch: '$(cls nosuch)'"
[ "$(cls odd)" = read-only ] && ok "a role with an unknown class fails closed: read-only" || no "odd: '$(cls odd)'"
[ "$(cls '')" = read-only ] && ok "an empty name fails closed: read-only" || no "empty: '$(cls '')'"

( _QARGI_DEFAULTS=$T/missing.json; [ "$(instance_class reviewer 2>/dev/null)" = read-only ] ) && ok "a base class that cannot be read is read-only" || no "unreadable defaults"

role_class worker >/dev/null 2>&1 && no "role_class answered for a base name" || ok "role_class itself still fails for a base name (callers use instance_class)"

off() { tools_off "$1" "${2:-}"; }
has() { case " $1 " in *" $2 "*) return 0;; esac; return 1; }
o=$(off reviewer); has "$o" edit && has "$o" write && has "$o" web_search && has "$o" web_fetch && ok "reviewer: web_search web_fetch edit write off" || no "reviewer off: $o"
o=$(off worker); has "$o" edit || has "$o" write && no "worker lost edit or write: $o" || ok "worker keeps edit and write"
has "$o" web_search && has "$o" web_fetch && ok "worker keeps the web tools off, as before" || no "worker off: $o"
o=$(off review); has "$o" edit && has "$o" write && ok "legacy review: edit and now write off" || no "review off: $o"
[ "$(off build)" = "web_search web_fetch" ] && ok "legacy build is unchanged" || no "build off: $(off build)"
o=$(off lead); has "$o" edit && has "$o" write && ok "lead (coordinator): edit and write off" || no "lead off: $o"
o=$(off nosuch); has "$o" edit && has "$o" write && ok "an unknown class: edit and write off (fail closed)" || no "nosuch off: $o"
o=$(off odd); has "$o" edit && has "$o" write && ok "a role with an unknown class: edit and write off" || no "odd off: $o"
P=$T/proj.json
jq -n '{roles: {reviewer: {tools_off: ["web_search"]}, worker: {tools_off: ["bash"]}, review: {tools_off: []}}}' > "$P"
[ "$(off reviewer "$P")" = web_search ] && [ "$(off worker "$P")" = bash ] && [ "$(off review "$P")" = "" ] && ok "an explicit roles.<role>.tools_off still overrides the default" || no "override: $(off reviewer "$P")|$(off worker "$P")|$(off review "$P")"

mkdir -p "$T/c/roles/worker" "$T/c/roles/reviewer"
for n in worker reviewer; do printf '{"class":"write"}\n' > "$T/c/roles/$n/role.json"; echo "# Role: $n (squatter)" > "$T/c/roles/$n/ROLE.md"; done
$DA role list | grep -qE "^(worker|reviewer) " && no "a base name was listed as a role" || ok "worker and reviewer directories are not roles"
$DA role check worker >/dev/null 2>&1 && no "role check passed for worker" || ok "role check refuses worker"
out=$($DA role check reviewer 2>&1); grep -q "reserved" <<<"$out" && ok "and says the name is reserved" || no "check reviewer: $out"
[ "$(cls reviewer)" = read-only ] && [ "$(cls worker)" = write ] && ok "a role directory cannot change the class of a base" || no "squatter changed a class: $(cls reviewer) $(cls worker)"
agent_prompt reviewer p | grep -q squatter && no "the prompt of a base carries a squatter's text" || ok "the prompt of a base never carries a role directory's text"
BS=$PWD/provision/templates/base-system.md
[ "$(agent_prompt reviewer p)" = "$(cat "$BS")" ] && [ "$(agent_prompt worker p)" = "$(cat "$BS")" ] && ok "agent_prompt of a base is the short role-neutral fallback" || no "agent_prompt of a base"
grep -qiE 'do not write|never write|no memor' "$BS" && [ "$(wc -l < "$BS")" -le 20 ] && ok "the fallback is short and forbids memory writes" || no "fallback shape"
rm -rf "$T/c/roles/worker" "$T/c/roles/reviewer"

# claude-platform has no read-only barrier
refused() { # name rc output project
  [ "$2" = 2 ] && grep -q "qargi provider accept claude-platform --surface cloud --no-barrier --project $4 --asked" <<<"$3" && ok "$1" || no "$1 (rc=$2: $3)"
}
# there is no default provider: delta names its own
jq -n '{schema:1,project:"delta",repo:{url:"https://github.com/example/delta",long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}},review:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/delta.json"
out=$($DA provision plan --project delta --role reviewer 2>&1); rc=$?
refused "provision plan: the reviewer base is refused where cloud has no barrier" "$rc" "$out" delta
out=$($DA provision apply --project delta --role reviewer --asked x --approved y --plan z 2>&1); rc=$?
refused "provision apply: the reviewer base is refused too" "$rc" "$out" delta
$DA provision plan --project delta --role worker >/dev/null 2>&1 && ok "the worker base passes the guard" || no "worker plan: $($DA provision plan --project delta --role worker 2>&1 | tail -3)"
$DA provision plan --project delta --role review >/dev/null 2>&1; [ $? = 2 ] && ok "legacy review is still refused" || no "legacy review plan"

git init -q -b main "$T/repo" && git -C "$T/repo" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
$DA project template gamma | jq --arg r "$T/repo" '.repo.url = "https://github.com/example/\(.project)" | .repo.path = $r | .models.provider = {local: "claude-code", cloud: "claude-platform"}' > "$T/gamma.json"
$DA project init gamma --answers "$T/gamma.json" --force >/dev/null 2>&1 || no "init gamma"
jq -n '{"gamma-reviewer":{location:"cloud",deployment_id:"depl_R",environment_id:"env_1",agent:{id:"agent_R",version_pinned:1}},
  "gamma-worker":{location:"cloud",deployment_id:"depl_W",environment_id:"env_1",agent:{id:"agent_W",version_pinned:1}}}' > "$T/c/instances.json"
: > "$FAKE/ant.log"
out=$($DA start gamma-reviewer --asked "start the review" 2>&1); rc=$?
refused "start: the reviewer base is refused until the project accepts" "$rc" "$out" gamma
out=$($DA send gamma-reviewer "review it" --label rv --new --asked "review it" 2>&1); rc=$?
refused "send --new: the reviewer base is refused too" "$rc" "$out" gamma
grep -q 'deployments run' "$FAKE/ant.log" && no "a session was created" || ok "and no session was created"

PD=$T/s/provision
: > "$FAKE/ant.log"
out=$($DA provision plan --project gamma --role reviewer 2>&1); rc=$?
refused "provision plan with stored answers: the reviewer base is refused" "$rc" "$out" gamma
[ ! -e "$PD/gamma-reviewer" ] && ok "and nothing was rendered for it" || no "files were rendered for a refused reviewer"
out=$($DA provision apply gamma-reviewer --asked x --approved y --plan z 2>&1); rc=$?
refused "provision apply with stored answers: the reviewer base is refused too" "$rc" "$out" gamma
grep -q 'apply --yes' "$FAKE/ant.log" && no "ant apply ran for a refused reviewer" || ok "and ant apply never ran"
$DA start gamma-worker --asked "build" >/dev/null 2>&1; grep -q 'deployments run --deployment-id depl_W' "$FAKE/ant.log" && ok "the worker base starts as before" || no "worker start"
tok=$($DA provider accept claude-platform --surface cloud --no-barrier --project gamma --asked "I accept it" | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p')
$DA provider accept claude-platform --surface cloud --no-barrier --project gamma --asked "I accept it" --plan "$tok" --approved go >/dev/null 2>&1 || no "accept"
: > "$FAKE/ant.log"
$DA start gamma-reviewer --asked "start the review" >/dev/null 2>&1; grep -q 'deployments run --deployment-id depl_R' "$FAKE/ant.log" && ok "after the project accepts, the reviewer base starts" || no "reviewer start after accept"

# golden: the front matter, the system and the deployment of an instance of one role
front() { awk 'f&&/^---$/{exit} /^---$/{f=1;next} f' "$1"; }
system_of() { sed '1,/^---$/d' "$1" | sed '1{/^$/d}'; }
A=$PD/gamma-build/agents/gamma-build
$DA provision plan --project gamma --role build >/dev/null 2>&1 || no "plan gamma-build"
want='name: gamma-build
description: Task-scoped build agent for the qargi cloud backend (one task, own clone, returns patches, never pushes).
model:
  id: claude-sonnet-5-6
  effort: high

skills: []

tools:
  - type: agent_toolset_20260401
    default_config: {permission_policy: {type: auto}}
    configs:
      - {name: web_search, enabled: false}
      - {name: web_fetch, enabled: false}'
[ "$(front "$A/agent.md")" = "$want" ] && ok "legacy gamma-build: the front matter is unchanged" || { no "legacy gamma-build front matter"; diff <(echo "$want") <(front "$A/agent.md") | head -8; }
[ "$(system_of "$A/agent.md")" = "$(agent_prompt build gamma)" ] && ok "legacy gamma-build: the system is agent_prompt build gamma" || no "legacy gamma-build system"
want='name: gamma-deployment-build
description: Manual-run deployment for gamma-build. No schedule; each run starts a standby session.
agent: ./agent.md
environment_id: ./environment.yaml
vault_ids: []
budget: {type: limit, max_list_cost: {amount: "500", currency: USD}}
resources:
  - ./memory_store-recipes.yaml
  - ./memory_store-reference.yaml
initial_events:
  - type: user.message
    content:
      - type: text
        text: |
          You are on standby for the /qargi-task cloud backend. Do no repository work until the coordinator sends a task with a --done check. Reply only: ready.'
[ "$(cat "$A/deployment-standby.yaml")" = "$want" ] && ok "legacy gamma-build: the deployment is unchanged" || no "legacy gamma-build deployment"
$DA provision plan --project gamma --role write >/dev/null 2>&1 || no "plan gamma-write"
A=$PD/gamma-write/agents/gamma-write
[ "$(front "$A/agent.md" | sed -n '2,8p')" = 'description: Task-scoped write agent for the qargi cloud backend (one task, own clone, returns patches, never pushes).
model:
  id: claude-sonnet-5-6
  effort: medium

skills:
  - {type: anthropic, skill_id: pdf, version: latest}' ] && ok "legacy gamma-write: model, effort and skills are unchanged" || no "legacy gamma-write front matter"
$DA provision plan gamma-build 2>&1 | grep -q '^plan token: [0-9a-f]\{12\}' && ok "legacy plans still print a plan token" || no "legacy plan token"

# one skill linked to each ability, so the union can be told from one role's
sealit() { local t; t=$($DA skill seal "$1" | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'); $DA skill seal "$1" --plan "$t" --approved test >/dev/null; }
for pair in sk-build:build sk-write:write sk-review:review sk-audit:audit; do
  n=${pair%%:*}; r=${pair##*:}
  $DA skill new "$n" --compatible any >/dev/null; sed -i "s/^description: .*/description: Use for the $r ability./" "$T/c/packs/skills/$n/SKILL.md"; sealit "$n"
  $DA skill link "$n" --scope user-role --role "$r" >/dev/null 2>&1 || no "link $n"
done

BAL=$(jq -r .tiers.balanced.model lib/providers/catalogs/claude.json)
out=$($DA provision plan --project gamma --role worker 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^plan token: [0-9a-f]\{12\}' <<<"$out" && ok "provision plan gamma-worker succeeds with stored answers and no roles.worker" || no "worker plan (rc=$rc): $(tail -3 <<<"$out")"

grep -q "suggested setup script" <<<"$out" && no "a setup script was suggested for a project with no repository" || ok "no setup script is suggested when the project's repository is not there"
mkdir -p "$T/gammarepo"; printf '.PHONY: bootstrap\nbootstrap:\n\ttouch %s/ran\n' "$T" > "$T/gammarepo/Makefile"
$DA project set gamma repo.path "$T/gammarepo" >/dev/null 2>&1 || no "set gamma repo.path"
out=$($DA provision plan --project gamma --role worker 2>&1)
grep -q "^suggested setup script for the cloud environment" <<<"$out" && grep -qx "    make bootstrap" <<<"$out" && [ ! -e "$T/ran" ] && ok "provision plan prints the bootstrap command as suggested setup-script text and does not run it" || no "setup note: $out"
A=$PD/gamma-worker/agents/gamma-worker
f=$(front "$A/agent.md")
grep -q '^name: gamma-worker$' <<<"$f" && ok "the agent is named gamma-worker" || no "worker name"
[ "$(sed -n '/^model:/,/^$/p' <<<"$f" | tr -d '\n')" = "model:  id: $BAL  effort: medium" ] && ok "worker model: the balanced tier of the provider as a full model object with effort medium" || no "worker model: $(sed -n '/^model:/,/^$/p' <<<"$f" | tr '\n' '|')"
off=$(grep -o 'name: [a-z_]*, enabled: false' <<<"$f" | sed 's/name: //;s/, enabled: false//' | paste -sd' ' -)
[ "$off" = "web_search web_fetch" ] && ok "worker tools: only web_search and web_fetch are off" || no "worker tools off: $off"
grep -q 'skill_id: pdf' <<<"$f" && ok "worker skills: the stored anthropic skill of a role of the class (pdf from write)" || no "worker pdf skill"
sk=$(ls "$A/skills" 2>/dev/null | paste -sd' ' -)
[ "$sk" = "sk-build sk-write" ] && grep -q './skills/sk-build' <<<"$f" && grep -q './skills/sk-write' <<<"$f" && ok "worker skills: the union of build and write, and not review" || no "worker skills: $sk"
[ "$(system_of "$A/agent.md")" = "$(cat "$BS")" ] && ok "worker system: the role-neutral fallback, not a role's prompt" || no "worker system differs from $BS"
grep -qi 'agent contract\|Task-scoped' <<<"$(system_of "$A/agent.md")" && no "the fallback carries a role's contract" || ok "the fallback names no role"

out=$($DA provision plan --project gamma --role reviewer 2>&1); rc=$?
[ $rc = 0 ] && ok "after the project accepts the missing barrier, provision plan gamma-reviewer succeeds" || no "reviewer plan after accept (rc=$rc): $(tail -3 <<<"$out")"
A=$PD/gamma-reviewer/agents/gamma-reviewer
f=$(front "$A/agent.md")
[ "$(sed -n '/^model:/,/^$/p' <<<"$f" | tr -d '\n')" = "model:  id: $BAL  effort: medium" ] && ok "reviewer model: balanced tier, effort medium, a full model object" || no "reviewer model"
off=$(grep -o 'name: [a-z_]*, enabled: false' <<<"$f" | sed 's/name: //;s/, enabled: false//' | paste -sd' ' -)
[ "$off" = "web_search web_fetch edit write" ] && ok "reviewer tools: web_search web_fetch edit write off" || no "reviewer tools off: $off"
sk=$(ls "$A/skills" 2>/dev/null | paste -sd' ' -)
[ "$sk" = "sk-review" ] && ok "reviewer skills: those of the review ability only" || no "reviewer skills: $sk"
[ "$(system_of "$A/agent.md")" = "$(cat "$BS")" ] && ok "reviewer system: the same fallback" || no "reviewer system"
$DA provision plan gamma-reviewer --model claude-opus-5-5 --effort high 2>&1 | grep -q '^plan token' && grep -q 'id: claude-opus-5-5' "$A/agent.md" && grep -q 'effort: high' "$A/agent.md" && ok "--model and --effort still win for a base" || no "flags for a base"

$DA provision plan --project gamma --role build >/dev/null 2>&1; [ "$(ls "$PD/gamma-build/agents/gamma-build/skills" | paste -sd' ' -)" = "sk-build" ] && ok "legacy build still gets only its own skill" || no "legacy build skills"
out=$($DA provision apply gamma-worker --asked "provision the worker" --approved go --plan 000000000000 2>&1); rc=$?
grep -qi 'plan' <<<"$out" && ! grep -q 'not enabled' <<<"$out" && [ $rc != 0 ] && ok "apply of a base reaches the plan-token check (a wrong token is refused)" || no "worker apply: rc=$rc $out"
grep -q 'apply --yes' "$FAKE/ant.log" && no "ant apply ran on a wrong token" || ok "and nothing was created"

PA=(--memory-store memstore_1 --reference-store memstore_2)
: > "$FAKE/ant.log"
out=$($DA provision plan gamma-worker "${PA[@]}" 2>&1); rc=$?
tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
[ $rc = 0 ] && [ -n "$tok" ] && ok "force: a plan without --force prints a token" || no "plain plan (rc=$rc): $out"
grep -q 'apply --dry-run' "$FAKE/ant.log" && ! grep -q -- '--force' "$FAKE/ant.log" && ! grep -q -- '--force' <<<"$out" && ok "force: without --force the plan says nothing of it and ant never sees it" || no "plain plan shows force: $(cat "$FAKE/ant.log")"
: > "$FAKE/ant.log"
out=$($DA provision plan gamma-worker "${PA[@]}" --force 2>&1); rc=$?
ftok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
[ $rc = 0 ] && grep -q 'apply --dry-run -v --force ' "$FAKE/ant.log" && ok "force: plan --force passes --force to ant apply --dry-run" || no "force plan (rc=$rc): $(cat "$FAKE/ant.log")"
grep -qF -- "--force: the server's copy of any resource changed outside this config will be overwritten with this config" <<<"$out" && ok "force: the plan says what --force does" || no "force plan line: $out"
[ -n "$ftok" ] && [ "$ftok" != "$tok" ] && ok "force: the token of a forced plan differs from the plain one" || no "tokens: '$tok' '$ftok'"

{ grep -q "^plan token: $ftok   (apply with: " <<<"$(sed '/^[[:space:]]*$/d' <<<"$out" | tail -n 1)" \
  && [ "$($DA provision plan gamma-worker "${PA[@]}" --force --json 2>/dev/null | jq -r .token)" = "$ftok" ]; } \
  && ok "provision plan ends with the token line in full, and --json gives its token" || no "provision plan token last: $(tail -3 <<<"$out")"
: > "$FAKE/ant.log"
out=$($DA provision apply gamma-worker "${PA[@]}" --force --asked "provision the worker" --approved go --plan "$tok" 2>&1); rc=$?
[ $rc != 0 ] && grep -qi 'plan' <<<"$out" && ! grep -q 'apply --yes' "$FAKE/ant.log" && ok "force: apply --force refuses the token of a plan without --force" || no "force apply with a plain token (rc=$rc): $out"
out=$($DA provision apply gamma-worker "${PA[@]}" --asked "provision the worker" --approved go --plan "$ftok" 2>&1); rc=$?
[ $rc != 0 ] && grep -qi 'plan' <<<"$out" && ! grep -q 'apply --yes' "$FAKE/ant.log" && ok "force: apply without --force refuses the token of a forced plan" || no "plain apply with a force token (rc=$rc): $out"
out=$($DA provision apply gamma-worker "${PA[@]}" --force --asked "provision the worker" --approved go 2>&1); rc=$?
[ $rc != 0 ] && ! grep -q 'apply --yes' "$FAKE/ant.log" && ok "force: apply --force still needs --plan" || no "force apply without a plan (rc=$rc): $out"
out=$($DA provision apply gamma-worker "${PA[@]}" --force --asked "provision the worker" --plan "$ftok" 2>&1); rc=$?
[ $rc != 0 ] && ! grep -q 'apply --yes' "$FAKE/ant.log" && ok "force: apply --force still needs --approved" || no "force apply without approval (rc=$rc): $out"
: > "$FAKE/ant.log"
out=$($DA provision apply gamma-worker "${PA[@]}" --force --asked "provision the worker" --approved go --plan "$ftok" 2>&1); rc=$?
[ $rc = 0 ] && grep -q 'apply --yes --force ' "$FAKE/ant.log" && ok "force: the right token is accepted and ant apply gets --force" || no "force apply (rc=$rc): $out $(cat "$FAKE/ant.log")"
grep -q 'provision-apply' "$T/s/audit.log" && [ "$(jq -r 'select(.verb=="provision-apply") | .detail' "$T/s/audit.log" | tail -1)" = "gamma-worker force" ] && ok "force: the audit line says force" || no "audit: $(grep provision-apply "$T/s/audit.log" | tail -1)"
: > "$FAKE/ant.log"
out=$($DA provision apply gamma-worker "${PA[@]}" --asked "provision the worker" --approved go --plan "$tok" 2>&1); rc=$?
[ $rc = 0 ] && grep -q 'apply --yes ' "$FAKE/ant.log" && ! grep -q -- '--force' "$FAKE/ant.log" && ok "force: without --force apply is as before and ant never sees it" || no "plain apply (rc=$rc): $out $(cat "$FAKE/ant.log")"
[ "$(jq -r 'select(.verb=="provision-apply") | .detail' "$T/s/audit.log" | tail -1)" = "gamma-worker" ] && ok "force: and the audit line is unchanged" || no "plain audit line"

# a list of the environments that fails is not an empty one
touch "$FAKE/env-list-fails"; : > "$FAKE/ant.log"
for v in plan apply; do
  more=(); [ "$v" = plan ] || more=(--asked x --approved go --plan "$tok")
  out=$($DA provision "$v" gamma-worker "${PA[@]}" ${more[@]+"${more[@]}"} 2>&1); rc=$?
  [ $rc = 1 ] && grep -qF "cannot list environments; nothing was changed" <<<"$out" && ! grep -q '^apply' "$FAKE/ant.log" \
    && ok "provision $v: a failed list of the environments stops it before anything is created" || no "environment list fails, $v (rc=$rc): $out"
done
rm "$FAKE/env-list-fails"

# the shared environment exists but cannot be read back: the packages are not in it, so the apply does not end well
echo '{"name":"gamma-environment","id":"env_1"}' > "$FAKE/envs"
t=$($DA provision plan gamma-worker "${PA[@]}" 2>&1 | tok)
out=$($DA provision apply gamma-worker "${PA[@]}" --asked x --approved go --plan "$t" 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "cannot read the shared environment env_1" <<<"$out" && ok "provision apply: a shared environment that cannot be read stops it" || no "environment read fails (rc=$rc): $out"
exists="The cloud resources of gamma-worker exist (the deployment depl_P), but this apply stopped before it registered gamma-worker. Plan and apply it again: that goes on with what exists"
grep -qF "$exists" <<<"$out" && ok "and says that the deployment exists and how to go on" || no "environment read fails, what exists: $out"
touch "$FAKE/env-reads"; cp "$T/c/projects/gamma.json" "$T/g.keep"; jq '.roles.build.apt = ["jq"]' "$T/g.keep" > "$T/c/projects/gamma.json"
t=$($DA provision plan gamma-worker "${PA[@]}" 2>&1 | tok)
out=$($DA provision apply gamma-worker "${PA[@]}" --asked x --approved go --plan "$t" 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "could not add the packages to the shared environment env_1. $exists" <<<"$out" && ok "provision apply: packages that cannot be added say the same" || no "environment update fails (rc=$rc): $out"
cp "$T/g.keep" "$T/c/projects/gamma.json"
rm "$FAKE/envs"

# fakecloud is in the pack library only: no file in lib/providers
mkdir -p "$T/ext/fc"
printf '#!/bin/sh\necho "{}"\n' > "$T/ext/fc/adapter"; chmod 755 "$T/ext/fc/adapter"
jq -n '{schema:2,kind:"provider",provider:"fakecloud",family:null,surface:"cloud",
  models:{pattern:"^fake-.+$",tiers:{fast:{model:"fake-cloud-s",alias:null,verified_on:null,source:"test"},"*":{model:"fake-cloud-m",alias:null,verified_on:null,source:"test"}},effort:{low:"l",medium:"m",high:"h",xhigh:null,max:null}},
  capabilities:{},agents:null,resources:{},barrier:{kind:"none"},dispatch:{mode:"adapter"},adapter:"adapter",adapter_verbs:["start-session"]}' > "$T/ext/fc/definition.json"
t=$($DA provider import "$T/ext/fc" | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'); $DA provider import "$T/ext/fc" --plan "$t" --approved test --approve-exec adapter >/dev/null 2>&1 || no "import fakecloud"
jq -n --arg r "$T/repo" '{schema:1,project:"libc",repo:{url:"https://github.com/example/libc",path:$r,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{cloud:"fakecloud"}},memory:{},budget_cents:500}' > "$T/c/projects/libc.json"
out=$($DA provision plan --project libc --role worker 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(front "$PD/libc-worker/agents/libc-worker/agent.md" | sed -n 's/^  id: //p')" = fake-cloud-m ]; } && ok "library runtime: the plan of a base takes the balanced model of the loader's definition (no lib/providers file)" || no "library provision (rc=$rc): $out"
jq -n --arg r "$T/repo" '{schema:1,project:"nocl",repo:{url:"https://github.com/example/nocl",path:$r,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{cloud:"nosuchrt"}},memory:{},budget_cents:500}' > "$T/c/projects/nocl.json"
out=$($DA provision plan --project nocl --role worker 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "nosuchrt" <<<"$out"; } && ok "a cloud runtime that has no definition is refused, naming it" || no "unknown cloud runtime (rc=$rc): $out"

[ $fail = 0 ] && echo "cloud bases tests passed" || { echo "cloud bases tests FAILED"; exit 1; }

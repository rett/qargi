#!/usr/bin/env bash
# The cloud lead's write token: `credential setup lead-push` checks the token against GitHub, stores it,
# creates the vault credential, records the grant, and the lead's GitHub tool is rendered from it. The grant widens the push answers: the plan
# shows all seven, its token covers them, the grant goes through the gate of project set with the caller's words, and a member run is refused first.
# Offline (fake curl and ant). Run: tests/test_leadcred.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export QARGI_CONF=$T/c QARGI_STATE=$T/s FAKE=$T/fake
mkdir -p "$T/c/projects" "$T/s" "$T/bin" "$FAKE"
TOK=github_pat_11AAAAAA0abcdefghijklmnopqrstuvwxyz0123456789SECRETVALUE
# fake curl: GitHub answers by path with the body, a newline and the status (FAKE_ADMIN=true makes branch
# protection readable; FAKE_REPOS varies how many repositories it can see; FAKE_WRITE_OTHERS lets it write to them)
cat > "$T/bin/curl" <<'EOS'
#!/usr/bin/env bash
for a in "$@"; do url=$a; done
printf '%s\n' "$url" >> "$FAKE/curl.log"
case $url in
  *"/branches/"*"/protection") if [ "${FAKE_ADMIN:-false}" = true ]; then printf '{"url":"x"}\n200'; else printf '{"message":"Resource not accessible by personal access token"}\n403'; fi;;
  *"/repos/example/x") printf '{"full_name":"example/x","default_branch":"main","permissions":{"push":true,"admin":true}}\n200';;
  *"/user/repos"*) n=${FAKE_REPOS:-1}; printf '%s\n200' "$(jq -nc --argjson n "$n" '[range($n) | {name:"r\(.)"}]')";;
  *) printf '{"message":"Not Found"}\n404';;
esac
EOS
# fake git: the push dry-run succeeds unless FAKE_PUSH=false; everything else is real git
cat > "$T/bin/git" <<'EOS'
#!/usr/bin/env bash
if printf '%s\n' "$@" | grep -qx push; then
  case "$*" in
    *github.com/example/x.git*) [ "${FAKE_PUSH:-true}" = false ] && exit 1; exit 0;;
    *) [ "${FAKE_WRITE_OTHERS:-false}" = true ] && exit 0; exit 1;;
  esac
fi
exec /usr/bin/git "$@"
EOS
cat > "$T/bin/ant" <<'EOS'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE/ant.log"
case $1 in
  auth) exit 0;;
  beta:vaults) case $2 in list) [ ! -e "$FAKE/vaults-fail" ] || exit 1;; create) echo '{"id":"vlt_NEW"}';; esac;;
  beta:vaults:credentials) case $2 in create) cat > "$FAKE/cred-body"
      # FAKE_RACE: the stored answers change while the token is being stored (merges are no longer asked of the owner)
      if [ -n "${FAKE_RACE:-}" ]; then p=$QARGI_CONF/projects/alpha.json; jq '.lead.push.merge = "never"' "$p" > "$p.race" && mv "$p.race" "$p"; fi;;
    list) [ ! -e "$FAKE/credentials-fail" ] || exit 1;;
    *) :;; esac;;
  beta:deployments) case $2 in retrieve) [ ! -e "$FAKE/deployment-fail" ] || exit 1; echo '{"vault_ids":[]}';; update) echo "$*" >> "$FAKE/dep-update";; *) echo '{}';; esac;;
  *) echo "{}";;
esac
EOS
# fake jq: with JQ_ARGV_LOG set it appends every argument of the call to that file (one per line, a call ends in a line of dashes), then runs the real jq
REALJQ=$(command -v jq); export REALJQ
cat > "$T/bin/jq" <<'EOS'
#!/usr/bin/env bash
if [ -n "${JQ_ARGV_LOG:-}" ]; then { printf '%s\n' "$@"; echo ----; } >> "$JQ_ARGV_LOG"; fi
exec "$REALJQ" "$@"
EOS
chmod 755 "$T/bin/curl" "$T/bin/git" "$T/bin/ant" "$T/bin/jq"; export PATH=$T/bin:$PATH
jq -n '{schema:1,project:"alpha",repo:{url:"https://github.com/example/x",path:"",long_lived:["main"]},
  roles:{build:{base:"main",push:{mode:"none"},model:"claude-sonnet-5-5",effort:"high",apt:[],skills:[]},
         write:{base:"gh-pages",push:{mode:"none"},model:"claude-opus-5-5",effort:"medium",apt:[],skills:[]}},
  lead:{model:"claude-opus-5-5",effort:"high"},
  teams:{t:{members:["build","write"]}},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/alpha.json"
printf '%s' "$TOK" > "$T/tokfile"
S="$DA credential setup lead-push alpha"
WORDS="yes, the cloud lead may push agent branches"
vaults() { cat "$FAKE/ant.log" 2>/dev/null | grep -c vaults || true; }   # the calls to the vault so far (0 before ant has been called at all)
grants() { jq -c 'select(.verb == "project:push-grant")' "$T/s/audit.log" 2>/dev/null | grep -c . || true; }

# a member run is refused first: before the token is read (the file named does not exist) and before GitHub or the cloud is asked
out=$(QARGI_MEMBER_RUN=1 $S --from-file "$T/no-such-file" --asked "user: yes" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "member-lead-verb" <<<"$out" && grep -q "credential setup is not available in a member run: it records the cloud lead's push grant; nothing was read or made" <<<"$out" \
  && [ ! -s "$FAKE/curl.log" ] && [ ! -s "$FAKE/ant.log" ] && ok "a member run is refused (member-lead-verb, exit 2) before the token is read or any host is asked" || no "member run: rc=$rc $out"

printf 'ghp_classic' | $S >/dev/null 2>&1 && no "a classic token was accepted" || ok "a classic token is refused"
FAKE_ADMIN=true $S --from-file "$T/tokfile" >/dev/null 2>&1 && no "a token with Administration was accepted" || ok "a token that has Administration is refused"
out=$($S --from-file "$T/tokfile" 2>&1); echo "$out" | grep -q "cannot administer it" && ok "your own admin role on the repository does not count against the token" || no "owner role: $out"
FAKE_PUSH=false $S --from-file "$T/tokfile" >/dev/null 2>&1 && no "a read-only token was accepted" || ok "a token that cannot push is refused"
FAKE_REPOS=10 $S --from-file "$T/tokfile" >/dev/null 2>&1 && ok "a token that can only READ other repositories (every fine-grained token reads public ones) is accepted" || no "read reach refused: $(FAKE_REPOS=10 $S --from-file "$T/tokfile" 2>&1)"
FAKE_REPOS=3 FAKE_WRITE_OTHERS=true $S --from-file "$T/tokfile" >/dev/null 2>&1 && no "a token that can write to other repositories was accepted" || ok "a token that can WRITE to other repositories is refused"
FAKE_REPOS=3 FAKE_WRITE_OTHERS=true $S --from-file "$T/tokfile" --allow-more-repos >/dev/null 2>&1 && ok "…unless that is accepted knowingly" || no "allow-more-repos refused"

out=$($S --from-file "$T/tokfile" 2>&1); tok=$(echo "$out" | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p')
[ -n "$tok" ] && [ ! -e "$T/c/credentials/alpha-lead-push" ] && ! grep -qw vault "$FAKE/ant.log" 2>/dev/null && ok "without --approved it checks and prints a plan, and changes nothing" || no "plan: $out"
rows='push answers of alpha (what is pushed to origin without the owner being asked each time):
  lead.push.local: false (unchanged)
  lead.push.cloud: "none" -> "branches" (widened)
      the cloud lead: may push the branches of lead.push.branch_pattern and open pull requests without asking; its token can write to every branch that origin does not protect
  lead.push.branch_pattern: "agent/*" (unchanged)
  lead.push.merge: "ask" (unchanged)
  lead.push.release: "ask" (unchanged)
  branches.push_features: "never" (unchanged)
  branches.push_develop: true (unchanged)
  branches.develop_deploys: null (unchanged)'
# the plan line, the eight rows right after it (under the one that changes what it grants), and the token line last
[ "$(sed -n '/^plan: store the token/,$p' <<<"$out" | sed -n '2,11p')" = "$rows" ] && [ "$(sed -n '/^plan: store the token/,$p' <<<"$out" | grep -c .)" = 12 ] \
  && [ "$(tail -1 <<<"$out")" = "plan token: $tok   (apply with: --plan $tok --approved \"<the owner's words>\" --asked \"...\"; nothing was changed)" ] \
  && ok "the plan shows the eight push answers after its own line, the grant's one widened, and the token line asks for the owner's words" || no "eight rows: $out"
# a push answer changed between the plan and the apply: plan-stale, and nothing is made (no token file, no call to the vault)
cp "$T/c/projects/alpha.json" "$T/alpha.saved"; v0=$(vaults)
jq '.lead.push = {merge: "never"}' "$T/alpha.saved" > "$T/c/projects/alpha.json"
out=$($S --from-file "$T/tokfile" --asked "user: yes" --approved "$WORDS" --plan "$tok" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "plan-stale" <<<"$out" && grep -q "push-answers" <<<"$out" && [ ! -e "$T/c/credentials/alpha-lead-push" ] && [ "$(vaults)" = "$v0" ] \
  && jq -e '.lead.push == {merge: "never"}' "$T/c/projects/alpha.json" >/dev/null && ok "a push answer changed after the plan makes the apply plan-stale, with no token file and no vault call" || no "stale: rc=$rc $out"
cp "$T/alpha.saved" "$T/c/projects/alpha.json"
# the answers change while the token is being stored: the grant is not recorded, and the message names what was made and kept
out=$(FAKE_RACE=1 $S --from-file "$T/tokfile" --asked "user: yes" --approved "$WORDS" --plan "$tok" 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "qargi: the grant was not recorded: the push answers of alpha changed while the token was being stored, and the plan no longer covers them. Made and kept: the token file $T/c/credentials/alpha-lead-push and the vault vlt_NEW with the new credential. No push answer changed. Run qargi credential setup lead-push alpha again for a plan of the answers as they are now (it replaces the credential)" <<<"$out" \
  && [ -s "$T/c/credentials/alpha-lead-push" ] && jq -e '.lead.push == {merge: "never"}' "$T/c/projects/alpha.json" >/dev/null && [ "$(grants)" = 0 ] \
  && ok "answers changed while the token is stored: no grant recorded, exit 1, and the message names the token file and the vault it kept" || no "race: rc=$rc $out"
cp "$T/alpha.saved" "$T/c/projects/alpha.json"; rm -f "$T/c/credentials/alpha-lead-push" "$FAKE/cred-body"
$S --from-file "$T/tokfile" --asked "user: yes" --approved "user: yes" --plan 000000000000 >/dev/null 2>&1 && no "a wrong plan token was accepted" || ok "a wrong plan token is refused"
$S --from-file "$T/tokfile" --approved "user: yes" --plan "$tok" >/dev/null 2>&1 && no "applied without --asked" || ok "applying needs --asked"
# a cloud list or read that fails is not an empty one: no second vault, no credential beside one that was not seen, no vault list that drops the others
for c in "vaults|cannot list the vaults|beta:vaults create" "credentials|cannot list the credentials of the vault vlt_NEW|beta:vaults:credentials create"; do
  IFS='|' read -r what msg call <<<"$c"
  touch "$FAKE/$what-fail"; : > "$FAKE/ant.log"
  out=$($S --from-file "$T/tokfile" --asked "user: yes" --approved "$WORDS" --plan "$tok" 2>&1); rc=$?
  [ $rc = 1 ] && grep -qF "$msg" <<<"$out" && ! grep -q "^$call" "$FAKE/ant.log" && [ "$(grants)" = 0 ] && ok "a failed list of the $what stops the grant before one is created" || no "$what list fails: rc=$rc $out"
  rm "$FAKE/$what-fail"
done
rm -f "$FAKE/cred-body"
out=$(JQ_ARGV_LOG="$FAKE/jq-argv" $S --from-file "$T/tokfile" --asked "user: yes" --approved "$WORDS" --plan "$tok" 2>&1); [ $? = 0 ] && ok "apply succeeds" || no "apply: $out"
# the grant went through the gate of the push answers: its audit line holds the caller's words and what widened
[ "$(grants)" = 1 ] && jq -e --arg w "$WORDS" 'select(.verb == "project:push-grant") | .approved == $w and (.detail | startswith("alpha lead.push (policy ")) and (.detail | contains("lead.push.cloud \"none\" -> \"branches\""))' "$T/s/audit.log" >/dev/null \
  && jq -e --arg w "$WORDS" 'select(.verb == "credential-setup") | .approved == $w' "$T/s/audit.log" >/dev/null && jq -e --arg w "$WORDS" 'select(.verb == "project:set" and (.detail | startswith("alpha lead.push "))) | .approved == $w' "$T/s/audit.log" >/dev/null \
  && ok "the grant is recorded through the gate: the audit lines project:push-grant, project:set and credential-setup hold the caller's words" || no "audit: $(cat "$T/s/audit.log")"
# no jq call of the apply has the token among its arguments (an argument is readable by every user in the process list)
[ "$(grep -c '^----$' "$FAKE/jq-argv" 2>/dev/null || echo 0)" -ge 5 ] && ! grep -qF "$TOK" "$FAKE/jq-argv" && ok "the token is in no jq argument (it went on stdin)" || no "jq argv: $(grep -c '^----$' "$FAKE/jq-argv" 2>&1) calls logged; the token in argv: $(grep -cF "$TOK" "$FAKE/jq-argv" 2>&1)"
f=$T/c/credentials/alpha-lead-push
[ "$(cat "$f")" = "$TOK" ] && [ "$(stat -c %a "$f")" = 600 ] && [ "$(stat -c %a "$(dirname "$f")")" = 700 ] && ok "the token is stored mode 600 in a directory only you can enter" || no "token file"
jq -e '.auth.type == "static_bearer" and .auth.token == "'"$TOK"'" and .auth.mcp_server_url == "https://api.githubcopilot.com/mcp/"' "$FAKE/cred-body" >/dev/null && ok "the vault credential is a bearer credential for the GitHub tool" || no "credential body"
grep -q "$TOK" "$FAKE/ant.log" && no "the token appeared in an ant argument" || ok "the token is in no ant argument (it went on stdin)"
grep -rq "$TOK" "$T/s" 2>/dev/null && no "the token is in the state directory" || ok "the token is in no log or tracker"
jq -e '.lead.push.cloud == "branches" and .lead.push.vault_id == "vlt_NEW" and .lead.push.merge == "ask" and .lead.push.release == "ask" and .lead.push.branch_pattern == "agent/*"' "$T/c/projects/alpha.json" >/dev/null && ok "the grant is recorded in the project answers with merges and releases asked" || no "answers"
$DA project validate alpha >/dev/null 2>&1 && ok "the project still validates" || no "validate: $($DA project validate alpha 2>&1)"
# a rotation: the grant is already as wide, so the eight rows are unchanged and the set widens nothing
out=$($S --from-file "$T/tokfile" 2>&1); tok=$(echo "$out" | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p')
[ "$(grep -c '^  [a-z_.]*: .* (unchanged)$' <<<"$out")" = 8 ] && ! grep -q '(widened)\|(narrowed)' <<<"$out" && ok "the plan of a rotation shows eight unchanged push answers" || no "rotation plan: $out"
out=$($S --from-file "$T/tokfile" --asked "user: yes" --approved "rotate the token" --plan "$tok" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(grants)" = 1 ] && jq -e '.lead.push.cloud == "branches" and .lead.push.vault_id == "vlt_NEW"' "$T/c/projects/alpha.json" >/dev/null && ok "a rotation is recorded with no widening (no second project:push-grant line)" || no "rotation: rc=$rc $out"
echo '{"alpha-lead":{"location":"cloud","deployment_id":"depl_L"}}' > "$T/c/instances.json"; touch "$FAKE/deployment-fail"; rm -f "$FAKE/dep-update"
out=$($S --from-file "$T/tokfile" --asked "user: yes" --approved "rotate the token" --plan "$tok" 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "cannot read the lead's deployment depl_L" <<<"$out" && [ ! -e "$FAKE/dep-update" ] && ok "a deployment that cannot be read is not updated: the vaults it has are unknown" || no "deployment read fails: rc=$rc $out"
rm -f "$FAKE/deployment-fail" "$T/c/instances.json"

# the lead's GitHub tool
$DA packs render alpha lead "$T/o" >/dev/null 2>&1
jq -e '.[] | select(.name=="github") | .vault_ids == ["vlt_NEW"] and .tools.merge_pull_request == "always_ask" and .tools.create_pull_request == "always_allow" and (.tools | has("delete_file") | not) and (.tools | has("create_release") | not)' "$T/o/mcp.json" >/dev/null \
  && ok "the lead gets a fixed GitHub allowlist: merges asked, nothing destructive, no release tool" || no "mcp: $(cat "$T/o/mcp.json" 2>&1 | head -c 400)"
$DA packs render alpha build "$T/o2" >/dev/null 2>&1; jq -e 'length == 0' "$T/o2/mcp.json" >/dev/null && ok "a worker gets no GitHub tool" || no "worker mcp"
jq '.lead.push.merge="never"' "$T/c/projects/alpha.json" > "$T/x" && mv "$T/x" "$T/c/projects/alpha.json"
$DA packs render alpha lead "$T/o3" >/dev/null 2>&1; jq -e '.[] | select(.name=="github") | .tools | has("merge_pull_request") | not' "$T/o3/mcp.json" >/dev/null && ok "with merge: never the merge tool is not offered at all" || no "merge never"
jq '.lead.push.merge="ask"' "$T/c/projects/alpha.json" > "$T/x" && mv "$T/x" "$T/c/projects/alpha.json"
jq -n '{"alpha-build":{location:"cloud",agent:{id:"agent_D",version:1}},"alpha-write":{location:"cloud",agent:{id:"agent_O",version:1}}}' > "$T/c/instances.json"
$DA provision plan --project alpha --role lead >/dev/null 2>&1
A=$T/s/provision/alpha-lead/agents/alpha-lead
grep -q "mcp_toolset" "$A/agent.md" && grep -q "merge_pull_request" "$A/agent.md" && grep -q "always_ask" "$A/agent.md" && grep -q "vault_ids: \[vlt_NEW\]" "$A/deployment-standby.yaml" && ok "a newly provisioned lead carries the tool, the merge policy and the vault" || no "lead render: $(grep -c . "$A/agent.md")"
exit $fail

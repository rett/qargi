#!/usr/bin/env bash
# The guided lead flow: qargi lead grant | status | revoke; and the lead's context: usage, compact-check and the stage lines.
# Offline (fake curl, git, ant with state; fixture transcripts).
# Run: tests/test_lead.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export QARGI_CONF=$T/c QARGI_STATE=$T/s FAKE=$T/fake
mkdir -p "$T/c/projects" "$T/s" "$T/bin" "$FAKE"
TOK=github_pat_11AAAAAA0abcdefghijklmnopqrstuvwxyz0123456789SECRETVALUE
cat > "$T/bin/curl" <<'EOS'
#!/usr/bin/env bash
for a in "$@"; do url=$a; done
case $url in
  *"/branches/"*"/protection") printf '{"message":"Resource not accessible by personal access token"}\n403';;
  *"/repos/example/x") printf '{"full_name":"example/x","default_branch":"main"}\n200';;
  *"/user/repos"*) printf '[{"full_name":"example/other"}]\n200';;
  *) printf '{"message":"Not Found"}\n404';;
esac
EOS
cat > "$T/bin/git" <<'EOS'
#!/usr/bin/env bash
if printf '%s\n' "$@" | grep -qx push; then case "$*" in *github.com/example/x.git*) exit 0;; *) exit 1;; esac; fi
exec /usr/bin/git "$@"
EOS
cat > "$T/bin/ant" <<'EOS'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE/ant.log"
has() { local k=$1; shift; for a in "$@"; do [ "$a" = "$k" ] && return 0; done; return 1; }
arg() { local k=$1; shift; while [ $# -gt 0 ]; do [ "$1" = "$k" ] && { echo "$2"; return; }; shift; done; }
case $1 in
  auth) [ ! -f "$FAKE/noauth" ];;
  beta:agents)
    case $2 in
      retrieve) if [ "$(arg --agent-id "$@")" = agent_D ]; then [ ! -e "$FAKE/member-fails" ] || exit 1; jq -nc --argjson v "$(cat "$FAKE/dver" 2>/dev/null || echo 1)" '{id:"agent_D",version:$v}'; exit 0; fi
        [ ! -e "$FAKE/agent-fails" ] || exit 1
        jq -nc --argjson t "$([ -f "$FAKE/agent_tool" ] && echo true || echo false)" --argjson p "$([ -f "$FAKE/agent_push" ] && echo true || echo false)" \
        '{id:"agent_L",version:1,system:("Lead contract"+(if $p then "\n# Push\nYou may create branches named agent/*" else "" end)),mcp_servers:(if $t then [{name:"github",url:"u"}] else [] end),tools:[{type:"agent_toolset_20260401"}],multiagent:{type:"coordinator",agents:[{id:"agent_D",version:1}]}}';;
      update) if has --mcp-server "$@"; then touch "$FAKE/agent_tool"; else touch "$FAKE/agent_push"; fi; has --multiagent "$@" && arg --multiagent "$@" > "$FAKE/multiagent"; echo '{}';;
    esac;;
  beta:deployments)
    case $2 in
      retrieve) [ ! -e "$FAKE/dep-fails" ] || exit 1; jq -nc --slurpfile v <(cat "$FAKE/dep_vaults" 2>/dev/null || echo '[]') '{id:"depl_L",vault_ids:$v[0],agent:{id:"agent_L",version:1}}';;
      update) if has --vault-id "$@"; then arg --vault-id "$@" > "$FAKE/dep_vaults"; fi; echo "$*" >> "$FAKE/dep-update"; echo '{}';;
    esac;;
  beta:vaults) case $2 in list) [ ! -f "$FAKE/vault" ] || echo '{"id":"vlt_NEW","display_name":"alpha-vault-lead"}';; create) touch "$FAKE/vault"; echo '{"id":"vlt_NEW"}';; esac;;
  beta:vaults:credentials) case $2 in list) [ ! -e "$FAKE/cred-list-fails" ] || exit 1; [ ! -f "$FAKE/cred" ] || echo '{"id":"vcrd_1"}';; create) cat > /dev/null; touch "$FAKE/cred";; archive) [ ! -e "$FAKE/cred-archive-fails" ] || exit 1; rm -f "$FAKE/cred";; esac;;
  *) echo "{}";;
esac
EOS
chmod 755 "$T/bin/"*; export PATH=$T/bin:$PATH
jq -n '{schema:1,project:"alpha",repo:{url:"https://github.com/example/x",path:"",long_lived:["main"]},
  roles:{build:{base:"main",push:{mode:"none"},model:"claude-sonnet-5-5",effort:"high",apt:[],skills:[]},
         write:{base:"gh-pages",push:{mode:"none"},model:"claude-opus-5-5",effort:"medium",apt:[],skills:[]}},
  lead:{model:"claude-opus-5-5",effort:"high",push:{local:true}},
  teams:{t:{members:["build","write"]}},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/alpha.json"
jq -n '{"alpha-lead":{location:"cloud",deployment_id:"depl_L",environment_id:"env_1",agent:{id:"agent_L",version:1,version_pinned:1}}}' > "$T/c/instances.json"
# the terminal: each prompt reads the first line, y; the first step of grant reads the line after the y in the same opening, the owner's words
WORDS="yes, the cloud lead may push agent branches"
printf '%s' "$TOK" > "$T/tokfile"; printf 'y\n%s\n' "$WORDS" > "$T/yes"; : > "$T/out"
export QARGI_TTY_IN=$T/yes QARGI_TTY_OUT=$T/out

# status before anything
out=$($DA lead status alpha 2>&1)
echo "$out" | grep -qF "may push agent branches and open pull requests; merges and releases need your explicit word (the pattern is an instruction: only branch protection on origin enforces it)" && echo "$out" | grep -q "cloud lead.*no grant" && ok "status before a grant shows this session's grant and no cloud grant" || no "status: $out"
# with no cloud grant the status asks no cloud: it reads without a login. The flow line says what the flow pushes by itself; the words line, for a
# grant wider than the defaults, says what the audit log holds of it, and that the log is a record to read and not an approval
CAVEAT="The log is a record to read, not an approval: whoever writes it, or imports an archive, can add a line"
touch "$FAKE/noauth"; : > "$FAKE/ant.log"
out=$($DA lead status alpha 2>&1); rc=$?
[ $rc = 0 ] && grep -q "cloud lead.*no grant" <<<"$out" && ! grep -q "not logged in" <<<"$out" && [ ! -s "$FAKE/ant.log" ] \
  && ok "status of a project with no cloud grant needs no cloud login and asks no cloud" || no "status without a login: rc=$rc $out"
grep -qxF "  flow      feature branches: not pushed by start, merge and sync (branches.push_features never); develop: pushed by feature finish, under its plan and your rules for a finish (qargi help approvals)" <<<"$out" \
  && ok "status has the flow line: feature branches and develop, as the flow reads them" || no "flow line: $out"
grep -qxF "  words     no project:push-grant line of the audit log matches this grant: it was stored before the push answers took a plan and the owner's words, or written outside qargi project set. $CAVEAT" <<<"$out" \
  && ok "a grant stored with no project:push-grant line is named as such, with the caveat" || no "words none: $out"
rm -f "$FAKE/noauth"
jq -n '{schema:1,project:"delta",repo:{url:"https://github.com/example/x",path:"",long_lived:["main"]},lead:{model:"claude-opus-5-5",push:{}},branches:{push_features:"never",push_develop:false}}' > "$T/c/projects/delta.json"
out=$($DA lead status delta 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q "^  words " <<<"$out" && grep -qF "develop: not pushed by feature finish (branches.push_develop false)" <<<"$out" \
  && ok "push answers no wider than the defaults have no words line" || no "default grant: rc=$rc $out"
jq '.branches.push_features = "when-shared"' "$T/c/projects/delta.json" > "$T/c/projects/delta2.json"; mv "$T/c/projects/delta2.json" "$T/c/projects/delta.json"
out=$($DA lead status delta 2>&1)
grep -qF "  flow      feature branches: pushed by start, merge and sync when origin already has the branch (branches.push_features when-shared)" <<<"$out" && grep -q "^  words     no project:push-grant line" <<<"$out" \
  && ok "branches.push_features when-shared is in the flow line and is a grant wider than the defaults" || no "when-shared: $out"

# the flow needs a terminal
QARGI_TTY_IN=/nonexistent $DA lead grant alpha --from-file "$T/tokfile" >/dev/null 2>&1 && no "grant ran without a terminal" || ok "grant refuses to run without a terminal"

# a member run is refused first: before the terminal test and before the cloud is asked, and nothing changes
cp "$T/c/projects/alpha.json" "$T/alpha.before"
for v in grant revoke; do
  : > "$FAKE/ant.log"
  out=$(QARGI_MEMBER_RUN=1 QARGI_TTY_IN=/nonexistent $DA lead $v alpha --from-file "$T/tokfile" 2>&1); rc=$?
  [ $rc = 2 ] && grep -q "member-lead-verb" <<<"$out" && grep -qF "qargi: lead $v is not available in a member run: it changes the cloud lead's push grant; nothing was changed" <<<"$out" \
    && [ ! -s "$FAKE/ant.log" ] && cmp -s "$T/alpha.before" "$T/c/projects/alpha.json" && ok "lead $v in a member run is refused (member-lead-verb, exit 2) before the terminal or the cloud is asked" || no "member $v: rc=$rc $out"
done

# a step reads its plan token from the call's --json output: the plan is shown without the token line, the answer no applies nothing,
# and a plan that fails stops the flow with the call's own message
touch "$FAKE/agent-fails"
out=$($DA lead grant alpha --from-file "$T/tokfile" 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "could not read the lead's agent agent_L; nothing was changed" <<<"$out" && ! grep -q "== 1/3" <<<"$out" && cmp -s "$T/alpha.before" "$T/c/projects/alpha.json" \
  && ok "grant stops before its first step when the lead's agent cannot be read" || no "grant, agent read fails: rc=$rc $out"
mv "$FAKE/agent-fails" "$T/agent-fails"
echo n > "$T/no0"
out=$(QARGI_TTY_IN=$T/no0 $DA lead grant alpha --from-file "$T/tokfile" 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "== 1/3" && echo "$out" | grep -q "skipped: 1/3" && ! echo "$out" | grep -q "plan token:" && ok "a step shows its plan without the token line, and no applies nothing" || no "step no: rc=$rc $out"
jq -e '.lead.push.cloud != "branches"' "$T/c/projects/alpha.json" >/dev/null && [ ! -f "$FAKE/agent_tool" ] && ok "answering no to the first step records no grant" || no "step no changed something"
# a yes with no words: the first step is skipped and nothing changes (no token file, no vault, no grant)
printf 'y\n\n' > "$T/nowords"; : > "$T/out"
out=$(QARGI_TTY_IN=$T/nowords $DA lead grant alpha --from-file "$T/tokfile" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "skipped: 1/3" <<<"$out" && grep -qF "Your words for this grant (they are recorded as the approval):" "$T/out" && cmp -s "$T/alpha.before" "$T/c/projects/alpha.json" \
  && [ ! -e "$T/c/credentials/alpha-lead-push" ] && ! grep -q "beta:vaults" "$FAKE/ant.log" && ok "a yes with an empty line of words skips the first step and changes nothing" || no "no words: rc=$rc $out"
echo ghp_classic > "$T/classic"
out=$($DA lead grant alpha --from-file "$T/classic" 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "not a fine-grained token" && echo "$out" | grep -q "could not plan: 1/3" && ok "a plan that fails stops the flow with the call's own message" || no "step plan failure: rc=$rc $out"

# grant: three steps, each approved at the terminal
out=$($DA lead grant alpha --from-file "$T/tokfile" 2>&1); rc=$?
[ $rc = 0 ] && ok "grant completes" || no "grant rc=$rc: $out"
echo "$out" | grep -q "== 1/3" && echo "$out" | grep -q "== 2/3" && echo "$out" | grep -q "== 3/3" && ok "it walks through the three steps, showing each plan" || no "steps: $out"
jq -e '.lead.push.cloud == "branches" and .lead.push.vault_id == "vlt_NEW" and .lead.push.local == true' "$T/c/projects/alpha.json" >/dev/null && ok "the cloud grant is recorded next to the local one" || no "answers"
[ "$(stat -c %a "$T/c/credentials/alpha-lead-push")" = 600 ] && ok "the token is stored mode 600" || no "token file"
grep -q "$TOK" "$FAKE/ant.log" && no "the token appeared in an ant argument" || ok "the token is in no ant argument"
[ -f "$FAKE/agent_tool" ] && [ -f "$FAKE/agent_push" ] && ok "the lead got the GitHub tool and its Push rules" || no "agent state"
grep -q '"approved":"interactive: confirmed at the terminal' "$T/s/audit.log" && ok "the audit log records approval at the terminal" || no "audit: $(tail -3 "$T/s/audit.log")"
# the grant's approval is the owner's typed words, never the sentence qargi writes: the lines of the grant hold them, the later steps the confirmation
jq -e --arg w "$WORDS" 'select(.verb == "project:push-grant") | .approved == $w and (.detail | contains("lead.push.cloud \"none\" -> \"branches\""))' "$T/s/audit.log" >/dev/null \
  && [ "$(jq -c --arg w "$WORDS" 'select((.verb == "credential-setup" or .verb == "project:push-grant" or (.verb == "project:set" and (.detail | startswith("alpha lead.push ")))) and .approved != $w)' "$T/s/audit.log" | grep -c .)" = 0 ] \
  && [ "$(jq -c 'select(.verb == "credential-setup" or .verb == "project:push-grant")' "$T/s/audit.log" | grep -c .)" = 2 ] \
  && ok "the grant passes the words typed at the terminal: its audit lines hold them, not the 'interactive:' text" || no "words audit: $(cat "$T/s/audit.log")"
echo "$out" | grep -q "GitHub tool.*attached" && echo "$out" | grep -q "Push rules.*in its prompt" && echo "$out" | grep -q "deployment.*vault is attached" && ok "the closing status shows everything in place" || no "closing status: $(echo "$out" | tail -12)"
grep -qF "may push agent/* and open pull requests (an instruction: its token can write to every branch that origin does not protect); merge: ask; releases: not through this tool" <<<"$out" \
  && ok "the closing status says the branch pattern is an instruction and what the token can write to" || no "cloud lead line: $out"
grep -qF "  words     the newest project:push-grant line of the audit log for this grant (" <<<"$out" \
  && grep -qF ", project set lead.push) records: \"$WORDS\". $CAVEAT" <<<"$out" \
  && ok "after the grant the words line prints the words its project:push-grant line recorded, with the caveat" || no "words after grant: $(grep words <<<"$out")"

# a second grant finds everything in place and changes nothing more
n1=$(grep -c "beta:agents update" "$FAKE/ant.log"); out=$($DA lead grant alpha --from-file "$T/tokfile" 2>&1); n2=$(grep -c "beta:agents update" "$FAKE/ant.log")
[ "$n1" = "$n2" ] && echo "$out" | grep -q "already attached" && echo "$out" | grep -q "already in the lead's prompt" && ok "running it again skips the steps already done" || no "idempotent: n1=$n1 n2=$n2"

# status flags a missing token file
mv "$T/c/credentials/alpha-lead-push" "$T/gone"; $DA lead status alpha 2>&1 | grep -q "token file.*MISSING" && ok "status reports a missing token file" || no "status missing file"; mv "$T/gone" "$T/c/credentials/alpha-lead-push"

# a cloud read that fails is not an answer
while IFS='|' read -r f want never; do
  touch "$FAKE/$f"; out=$($DA lead status alpha 2>&1); rc=$?; mv "$FAKE/$f" "$T/$f"
  [ $rc = 1 ] && grep -qF "$want" <<<"$out" && ! grep -qF "$never" <<<"$out" && ok "status with $f: not known, and exit 1" || no "status with $f: rc=$rc $out"
done <<'EOS'
cred-list-fails|NOT KNOWN: the credentials of vlt_NEW could not be read|NO active credential
dep-fails|NOT KNOWN: the lead's deployment depl_L could not be read|NOT attached
agent-fails|NOT KNOWN: the lead's agent agent_L could not be read|GitHub tool
member-fails|agent_D: its current version could not be read|all pinned
EOS
$DA lead status alpha >/dev/null 2>&1 && ok "status with every read answered exits 0" || no "status exit"

# a newer member version: status says so, refresh-prompt plans it and points the lead at it
echo 2 > "$FAKE/dver"
$DA lead status alpha 2>&1 | grep -q "pinned at v1, current v2: re-point the lead" && ok "status reports a member that has a newer version" || no "status member: $($DA lead status alpha 2>&1 | tail -3)"
out=$($DA instances refresh-prompt alpha-lead --asked "t" 2>&1)
echo "$out" | grep -q "agent_D: v1 -> v2" && echo "$out" | grep -q "plan token" && ok "refresh-prompt plans the member change and changes nothing" || no "plan: $out"
[ ! -f "$FAKE/multiagent" ] && ok "the plan alone does not touch the agent" || no "plan wrote multiagent"
tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
$DA instances refresh-prompt alpha-lead --asked "t" --plan "$tok" --approved "go ahead" >/dev/null 2>&1
jq -e '.type == "coordinator" and .agents == [{"type":"agent","id":"agent_D","version":2}]' "$FAKE/multiagent" >/dev/null 2>&1 && ok "the approved plan points the lead at the member's current version" || no "multiagent: $(cat "$FAKE/multiagent" 2>&1)"

# revoke
echo n > "$T/no"; QARGI_TTY_IN=$T/no $DA lead revoke alpha >/dev/null 2>&1; jq -e '.lead.push.cloud == "branches"' "$T/c/projects/alpha.json" >/dev/null && ok "answering no to revoke changes nothing" || no "revoke no"
# the credentials cannot be listed: it is said, not passed over (then everything is put back for the revoke below)
touch "$FAKE/cred"; cp -r "$T/c" "$T/c.keep"; cp -r "$FAKE" "$T/fake.keep"; cp "$T/s/audit.log" "$T/audit.keep"; touch "$FAKE/cred-list-fails"
out=$($DA lead revoke alpha 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "could not list the credentials of the vault vlt_NEW: archive them by hand" <<<"$out" && [ -f "$FAKE/cred" ] && ok "revoke says so when it could not list the credentials to archive" || no "revoke, failed list: $out"
rm -rf "$T/c" "$FAKE"; mv "$T/c.keep" "$T/c"; mv "$T/fake.keep" "$FAKE"; mv "$T/audit.keep" "$T/s/audit.log"
# nor is a credential that could not be archived
cp -r "$T/c" "$T/c.keep"; cp -r "$FAKE" "$T/fake.keep"; cp "$T/s/audit.log" "$T/audit.keep"; touch "$FAKE/cred-archive-fails"
out=$($DA lead revoke alpha 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "could not archive the credential vcrd_1 of the vault vlt_NEW: archive it by hand" <<<"$out" && ok "revoke names a credential it could not archive, and exits 1" || no "revoke, failed archive: rc=$rc $out"
mv "$T/c" "$T/c.used"; mv "$FAKE" "$T/fake.used"; mv "$T/c.keep" "$T/c"; mv "$T/fake.keep" "$FAKE"; mv "$T/audit.keep" "$T/s/audit.log"
g0=$(jq -c 'select(.verb == "project:push-grant")' "$T/s/audit.log" | grep -c .)
out=$($DA lead revoke alpha 2>&1)
jq -e '.lead.push.cloud == "none" and (.lead.push | has("vault_id") | not) and .lead.push.local == true' "$T/c/projects/alpha.json" >/dev/null && ok "revoke sets the cloud grant to none and keeps the local one" || no "revoke answers: $out"
[ "$(jq -c 'select(.verb == "project:push-grant")' "$T/s/audit.log" | grep -c .)" = "$g0" ] && [ "$(tail -1 <<<"$(jq -c 'select(.verb == "project:set")' "$T/s/audit.log")" | jq -r .approved)" = "" ] \
  && ok "revoke narrows the push answers: a plain project set, no plan token and no words" || no "revoke plain: $(tail -4 "$T/s/audit.log")"
[ ! -e "$T/c/credentials/alpha-lead-push" ] && [ ! -f "$FAKE/cred" ] && ok "revoke deletes the token file and archives the credential" || no "revoke cleanup"
grep -q -- "--vault-id \[\]" "$FAKE/dep-update" && ok "revoke detaches the vault from the deployment" || no "detach: $(tail -2 "$FAKE/dep-update")"
echo "$out" | grep -q "revoke the token on GitHub" && ok "revoke reminds you to revoke the token on GitHub itself" || no "reminder"
out=$($DA lead status alpha 2>&1)
grep -qxF "  words     the stored grant is not the one of the newest project:push-grant line of the audit log ($(jq -r 'select(.verb == "project:push-grant") | .ts' "$T/s/audit.log" | tail -1)): it was changed since, outside qargi project set or by a narrowing. $CAVEAT" <<<"$out" \
  && ok "after revoke narrowed the grant, the words line says the stored grant is not the one recorded" || no "words after revoke: $out"

# the words line reads a scratch audit log: only the newest project:push-grant line of this project counts (not one of a project whose name it
# starts with, not a line that is no JSON), its policy against the stored one; a line added by hand with the right policy is printed with the same
# caveat and approves nothing (the status changes nothing and exits 0); a character a line never shows is printed as ?
S2=$T/s2; mkdir -p "$S2"
jq -n '{schema:1,project:"gamma",repo:{url:"https://github.com/example/x",path:"",long_lived:["main"]},branches:{push_features:"always",push_develop:false}}' > "$T/c/projects/gamma.json"
pol=$(python3 -I "$ROOT/lib/gated_answers.py" push-policy "$T/c/projects/gamma.json"); psha=$(printf '%s' "$pol" | sha256sum | cut -c1-12)
{ echo 'not a line of JSON'
  jq -nc '{ts:"2026-12-24T10:00:00Z", verb:"project:unset", detail:"gamma branches.push_features (was: \"never\")", approved:"go"}'
  jq -nc --arg s "$psha" '{ts:"2026-12-24T10:00:00Z", verb:"project:push-grant", detail:("gamma branches.push_features (policy " + $s + ": x)"), approved:"yes\u202e, \"push\" them"}'
  jq -nc '{ts:"2026-12-24T11:00:00Z", verb:"project:push-grant", detail:"gammaray branches (policy 000000000000: x)", approved:"other"}'
} > "$S2/audit.log"
cp "$T/c/projects/gamma.json" "$T/gamma.before"
out=$(QARGI_STATE=$S2 $DA lead status gamma 2>&1); rc=$?
[ $rc = 0 ] && grep -qxF "  words     the newest project:push-grant line of the audit log for this grant (2026-12-24T10:00:00Z, project unset branches.push_features) records: \"yes?, \\\"push\\\" them\". $CAVEAT" <<<"$out" \
  && grep -qF "feature branches: pushed by start, merge and sync (branches.push_features always)" <<<"$out" && cmp -s "$T/gamma.before" "$T/c/projects/gamma.json" \
  && ok "the words line takes the newest line of this project only, names the verb before it, quotes the words and prints a hidden character as ?" || no "scratch words: rc=$rc $out"
jq -nc '{ts:"2026-12-24T12:00:00Z", verb:"project:push-grant", detail:"gamma branches (policy 0123456789ab: x)", approved:"later"}' >> "$S2/audit.log"
out=$(QARGI_STATE=$S2 $DA lead status gamma 2>&1)
grep -qxF "  words     the stored grant is not the one of the newest project:push-grant line of the audit log (2026-12-24T12:00:00Z): it was changed since, outside qargi project set or by a narrowing. $CAVEAT" <<<"$out" \
  && ok "a newer line with another policy hides an older matching one: the grant is not the one recorded last" || no "scratch differs: $out"
chmod 000 "$S2/audit.log"
out=$(QARGI_STATE=$S2 $DA lead status gamma 2>&1); rc=$?
if [ -r "$S2/audit.log" ]; then ok "(an unreadable audit log is not tried: this user reads a file of mode 000)"
else [ $rc = 0 ] && grep -qxF "  words     the audit log $S2/audit.log could not be read, so no line of it is compared with this grant. $CAVEAT" <<<"$out" && ! grep -q "Permission denied" <<<"$out" \
  && ok "an audit log that cannot be read is named as such, never as a matching or missing line" || no "unreadable log: rc=$rc $out"; fi
chmod 600 "$S2/audit.log"

# --- the lead's context: qargi lead usage | compact-check, the stage lines, the markers the verbs keep (fixture transcripts under the fresh HOME)
RB=$T/beta; S=$QARGI_STATE; export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
git init -q -b master "$RB"; echo 0.1.0 > "$RB/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$RB/CHANGELOG.md"
git -C "$RB" add -A && git -C "$RB" commit -q -m one && git -C "$RB" branch develop && git -C "$RB" checkout -q -b parked
DURING=$T/during.out
jq -n --arg p "$RB" --arg tc "test -f \"$S/busy/beta.verify.lc.pid\" && (cd \"$RB\" && \"$DA\" lead compact-check --project beta > \"$DURING\" 2>&1; true)" \
  '{schema:1, project:"beta", methodology:"gitflow", repo:{url:"https://github.com/acme/beta", path:$p, long_lived:["master","develop"]},
    models:{provider:{local:"claude-code",cloud:"claude-platform"}}, test_command:$tc}' > "$T/c/projects/beta.json"
TD=$HOME/.claude/projects/$(printf '%s' "$(readlink -f "$RB")" | sed 's/[^A-Za-z0-9]/-/g'); mkdir -p "$TD"
printf '%s\n' '{"type":"assistant","isSidechain":false,"message":{"model":"m","usage":{"input_tokens":1,"cache_read_input_tokens":99999,"cache_creation_input_tokens":0}}}' > "$TD/sess1.jsonl"
B() { ( cd "$RB" && "$DA" "$@" ); }
# the fixture's model is not in the runtime's table, so its window is only assumed: tokens, "window unknown", no percentage and no advice to compact
[ "$(B lead usage --project beta 2>&1 | head -1)" = "context: 100,000 tokens in use; window unknown; set lead.context_window" ] && ok "lead usage reads the fixture transcript of the checkout and, on an assumed window, shows no percentage" || no "usage: $(B lead usage --project beta 2>&1)"
B lead compact-check --project beta >/dev/null 2>&1 && ok "compact-check: nothing open is safe (exit 0)" || no "compact-check clean"
B feature start lc --project beta >/dev/null 2>&1
task() { git -C "$RB" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$RB" worktree add -q "$w" "agent/$1"; echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$RB" worktree remove --force "$w"; }
run_of() { local d=$T/run-$1; mkdir -p "$d"; printf 'agent/%s %s\n' "$1" "$(git -C "$RB" rev-parse "agent/$1")" > "$d/applied"; : > "$d/verified"
  jq -nc --arg r "$d" --arg s "$1" --arg p "$RB" '{run:$r, slug:$s, ability:"build", class:"write", base:"feature/lc", started:"1", repo:$p}' >> "$S/local-runs.jsonl"; }
task t1; task t2; run_of t1; run_of t2
out=$(B lead compact-check --project beta 2>&1); rc=$?
[ $rc = 1 ] && grep -q "applied and not merged" <<<"$out" && ok "compact-check: runs applied and not merged are not safe" || no "applied runs: rc=$rc $out"
out=$(B feature merge lc agent/t1 --project beta 2>&1)
grep -q "^lead:" <<<"$out" && no "a stage line after a merge while another run of the feature is open: $out" || ok "feature merge of a run that is not the last prints no stage line"
out=$(B feature merge lc agent/t2 --project beta 2>&1)
grep -qxF "lead: 100k tokens of context, window unknown; set lead.context_window" <<<"$out" && ok "feature merge of the last open run prints the stage line, with no percentage and no advice while the window is assumed" || no "merge line: $out"
# from here the window is a known one: the answer lead.context_window
jq '.lead.context_window = 200000' "$T/c/projects/beta.json" > "$T/c/p.tmp" && mv "$T/c/p.tmp" "$T/c/projects/beta.json"
B lead usage --project beta | grep -qF "context: 100,000 of 200,000 tokens in use (50%)" && ok "lead usage on the answered window shows the percentage" || no "usage (answered): $(B lead usage --project beta 2>&1)"
jq '.lead.compact_advice_pct = 60' "$T/c/projects/beta.json" > "$T/c/p.tmp" && mv "$T/c/p.tmp" "$T/c/projects/beta.json"
task t3; run_of t3; B feature merge lc agent/t3 --project beta 2>&1 | grep -q "^lead:" && no "the stage line ignored lead.compact_advice_pct" || ok "lead.compact_advice_pct above the usage silences the stage line"
jq 'del(.lead.compact_advice_pct)' "$T/c/projects/beta.json" > "$T/c/p.tmp" && mv "$T/c/p.tmp" "$T/c/projects/beta.json"
B feature verify lc --project beta >/dev/null 2>&1
grep -q "do not compact now" "$DURING" && grep -q "the whole suite is running (verify.lc" "$DURING" && ok "compact-check while feature verify runs: not safe, the busy marker names it" || no "during verify: $(cat "$DURING" 2>&1)"
[ -z "$(ls "$S/busy" 2>/dev/null)" ] && ok "the busy marker is removed when the verify ends" || no "busy left: $(ls "$S/busy")"
tk=$(B feature finish lc --without-review --project beta | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p')
out=$(B feature finish lc --without-review --project beta --plan "$tk" --approved go 2>&1)
grep -qxF "lead: 50%, 100k tokens of context; compact is safe now: compact the session" <<<"$out" && ok "feature finish prints the stage line" || no "finish line: $out"
note=$T/note.md
out=$(B marshal handoff --project beta --write "$note" 2>&1)
[ "$(tail -1 <<<"$out")" = "lead: 50%, 100k tokens of context; compact is safe now: compact the session" ] && [ -s "$note" ] && ok "marshal handoff --write ends with the stage line" || no "handoff line: $out"
jq -e --arg f "$note" '.file == $f and (.epoch | type == "number")' "$S/handoff/beta.json" >/dev/null && ok "handoff --write records when and where the note was written" || no "handoff record: $(cat "$S/handoff/beta.json" 2>&1)"
B marshal handoff --project beta 2>"$T/err" | grep -q "^lead:" && no "the stage line is in the note on stdout" || { grep -q "^lead:" "$T/err" && ok "marshal handoff without --write keeps the stage line out of the note (stderr)" || no "no stderr line"; }
B marshal handoff --project beta --json 2>&1 | jq -e . >/dev/null && ok "marshal handoff --json stays pure JSON" || no "handoff json"
jq -nc '{epoch: 1, verb: "feature:merge", project: "beta"}' >> "$S/ref-journal.jsonl"
jq '.epoch = 0' "$S/handoff/beta.json" > "$T/h.tmp" && mv "$T/h.tmp" "$S/handoff/beta.json"
out=$(B lead compact-check --project beta 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the handoff note (written 1970-01-01 00:00:00Z) is older than the last merge" <<<"$out" && ok "compact-check: a handoff note older than the last merge is not safe" || no "stale note: rc=$rc $out"
B lead compact-check --project beta --advise 2>&1 | grep -q "compact advised (50%, 100k tokens of the context), but not safe yet" && ok "compact-check --advise at 50% says advised, not safe yet" || no "advise"
# a release in progress, and its finish
jq 'del(.test_command)' "$T/c/projects/beta.json" > "$T/c/p.tmp" && jq '.test_command = "true"' "$T/c/p.tmp" > "$T/c/projects/beta.json"
git -C "$RB" checkout -q parked 2>/dev/null; rm -f "$S/ref-journal.jsonl"; rm -rf "$S/handoff"
B release verify 0.2.0 --project beta >/dev/null 2>&1; tk=$(B release start 0.2.0 --project beta --date 2026-01-02 | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'); B release start 0.2.0 --project beta --date 2026-01-02 --plan "$tk" --approved go >/dev/null 2>&1
out=$(B lead compact-check --project beta 2>&1); rc=$?
[ $rc = 1 ] && grep -q "a release is in progress (release/0.2.0)" <<<"$out" && ok "compact-check: an open release branch is not safe" || no "release open: rc=$rc $out"
B release verify 0.2.0 --project beta >/dev/null 2>&1
tk=$(B release finish 0.2.0 --project beta | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p')
out=$(B release finish 0.2.0 --project beta --plan "$tk" --approved go 2>&1)
grep -qxF "lead: 50%, 100k tokens of context; compact is safe now: compact the session" <<<"$out" && ok "release finish prints the stage line" || no "release line: $out"
exit $fail

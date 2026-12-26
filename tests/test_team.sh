#!/usr/bin/env bash
# Teams: the definition in the project answers, the lead's provisioning render, the brief, the split
# of a team's collected outputs, the team check and the session-start hook. Offline (fake ant).
# Run: tests/test_team.sh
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
mkdir -p "$T/c/projects" "$T/s" "$T/bin" "$FAKE/mem" "$FAKE/ref" "$FAKE/blobs" "$T/repo"
# A fake ant: memory stores are directories (file name = path with / as ~), output files come from $FAKE/files.jsonl.
cat > "$T/bin/ant" <<'EOF'
#!/usr/bin/env bash
arg() { local k=$1; shift; while [ $# -gt 0 ]; do [ "$1" = "$k" ] && { echo "$2"; return; }; shift; done; }
case $1 in
  auth) exit 0;;
  beta:memory-stores:memories)
    s=$(arg --memory-store-id "$@"); d=$FAKE/mem; [ "$s" = memstore_REF ] && d=$FAKE/ref
    case $2 in
      list) for f in "$d"/*; do [ -f "$f" ] || continue; n=$(basename "$f"); jq -nc --arg p "$(printf '%s' "$n" | tr '~' '/')" --arg i "$n" '{type:"memory",path:$p,id:$i}'; done;;
      retrieve) jq -Rs '{content: .}' "$d/$(arg --memory-id "$@")";;
    esac;;
  beta:files)
    case $2 in
      list) cat "$FAKE/files.jsonl";;
      download) cp "$FAKE/blobs/$(arg --file-id "$@")" "$(arg --output "$@")";;
    esac;;
  *) echo "{}";;
esac
EOF
chmod 755 "$T/bin/ant"; export PATH=$T/bin:$PATH

proj() { jq -n --arg p "$1" --arg path "$T/repo" '{schema:1,project:$p,repo:{url:"https://github.com/example/x",path:$path,long_lived:["main"]},
  roles:{build:{base:"@dispatcher",push:{mode:"none"},model:"claude-sonnet-5-5",effort:"high",apt:["groff"],skills:[]},
         write:{base:"gh-pages",push:{mode:"none"},model:"claude-opus-5-5",effort:"medium",apt:[],skills:["pdf"]},
         review:{base:"@dispatcher",push:{mode:"none"},model:"claude-opus-5-5",effort:"high",apt:["shellcheck"],skills:[]}},
  lead:{model:"claude-opus-5-5",effort:"high"},
  models:{provider:{local:"claude-code",cloud:"claude-platform"}},
  teams:{"code-docs":{members:["build","write","review"],max_rounds:2,budget_cents:3000,standards:["shared/rules/rules.md"],scopes:{write:["site/"]},done:{write:"make check-site"}}},
  memory:{memory_store:"memstore_MEM",reference_store:"memstore_REF"},budget_cents:500}' > "$T/c/projects/$1.json"; }
proj alpha

# --- the definition is validated
$DA project validate alpha >/dev/null 2>&1 && ok "a project with a valid team passes" || no "valid team refused"
bad() { # description jq-filter
  jq "$2" "$T/c/projects/alpha.json" > "$T/c/projects/badt.json"; sed -i 's/"project": "alpha"/"project": "badt"/' "$T/c/projects/badt.json"
  $DA project validate badt >/dev/null 2>&1 && no "$1 was accepted" || ok "$1 is refused"; rm -f "$T/c/projects/badt.json"; }
bad "a team of one member" '.teams["code-docs"].members=["build"]'
bad "a team with a role the project does not enable" '.teams["code-docs"].members=["build","test"]'
bad "teams without a lead model" 'del(.lead)'
bad "a role named lead" '.roles.lead=.roles.build'
bad "standards that escape the store" '.teams["code-docs"].standards=["../x"]'
bad "more than five revise rounds" '.teams["code-docs"].max_rounds=9'

# --- the brief
out=$($DA team brief alpha code-docs --task "Rename the verb" --done "make test" --base feature/x 2>&1)
echo "$out" | grep -q "^TEAM: code-docs" && echo "$out" | grep -q "OUT_PREFIX: write--" && echo "$out" | grep -q "BASE: gh-pages" && echo "$out" | grep -q "SCOPE: site/" && echo "$out" | grep -q "DONE: make check-site" \
  && ok "the brief gives each member its base, scope, prefix and check" || no "brief: $out"
echo "$out" | grep -q "^  OUT: /mnt/session/outputs" && ! echo "$out" | grep -q RUN_DIR && ok "each member entry gives OUT, the place the contract tells a member to write" || no "brief OUT: $out"
echo "$out" | grep -q "^  CLONE: /workspace/build\$" && echo "$out" | grep -q "^  OUT: /mnt/session/outputs\$" && ok "OUT and CLONE come from the notes of the project's cloud runtime" || no "brief dirs: $out"
# the cloud runtime says where its sessions write: another runtime, other directories (a copy of the tool with a second cloud runtime)
# shellcheck source=fakeprov.sh
. "$ROOT/tests/fakeprov.sh"
copy_tool "$ROOT" "$T/tool"; fake_runtime "$ROOT" "$T/tool" otherplat cloud '.notes = {"output-dir": "/srv/out", "clone-dir": "/srv/clones"}'
jq '.project = "alpha2" | .models.provider.cloud = "otherplat"' "$T/c/projects/alpha.json" > "$T/c/projects/alpha2.json"
out2=$("$T/tool/bin/qargi" team brief alpha2 code-docs --task t --done d --base feature/x 2>&1)
echo "$out2" | grep -q "^  OUT: /srv/out\$" && echo "$out2" | grep -q "^  CLONE: /srv/clones/build\$" && ! echo "$out2" | grep -q "mnt/session" && ok "the brief takes both directories from the project's cloud runtime, not from the core" || no "brief other runtime: $out2"
jq '.project = "alpha3" | del(.models)' "$T/c/projects/alpha.json" > "$T/c/projects/alpha3.json"
out3=$($DA team brief alpha3 code-docs --task t --done d --base feature/x 2>&1); rc3=$?
[ $rc3 != 0 ] && ! echo "$out3" | grep -q "^TEAM" && ok "a project with no cloud runtime gets no brief (no runtime is assumed)" || no "brief without a runtime: rc=$rc3 $out3"
rm -f "$T/c/projects/alpha3.json"
# the review member's DONE holds what `review check` requires of a report-only run (a hosted member has no qargi, so it is plain tools): the Findings heading, the last
# line `verdict: accept|revise` and the prefixed manifest. It is run on files in a directory the cloud runtime names, and agrees with `review check` on each case.
RO=$T/rout; mkdir -p "$RO"
fake_runtime "$ROOT" "$T/tool" doneplat cloud ".notes = {\"output-dir\": \"$RO\", \"clone-dir\": \"/srv/clones\"}"
jq '.project = "alpha4" | .models.provider.cloud = "doneplat"' "$T/c/projects/alpha.json" > "$T/c/projects/alpha4.json"
rdone=$("$T/tool/bin/qargi" team brief alpha4 code-docs --task t --done d --base feature/x 2>&1 | awk '/^- role: review/{f=1} f && /^  DONE: /{sub(/^  DONE: /, ""); print; exit}')
rm -f "$T/c/projects/alpha4.json"
GOODR='# Findings\n\nnone\n\n# Checked\n\nnothing\n\nverdict: accept\n'
donecase() { # NAME REPORT MANIFEST (a manifest of "-" is none) WANT (0 or 1): the DONE and review check both say WANT
  local d=0 c=0
  rm -f "$RO"/review--report.md "$RO"/review--manifest.json
  printf "$2" > "$RO/review--report.md"; [ "$3" = "-" ] || printf '%s\n' "$3" > "$RO/review--manifest.json"
  bash -c "$rdone" >/dev/null 2>&1 || d=1
  $DA review check "$RO" --lead >/dev/null 2>&1 || c=1   # --lead: the DONE is the structure, and a revise verdict is a good report
  [ "$d" = "$4" ] && [ "$c" = "$4" ] && ok "the review DONE: $1" || no "the review DONE ($1): DONE=$d review check=$c, wanted $4"
}
[ -n "$rdone" ] && ok "(setup) the brief of a cloud runtime that names its output directory gives the review member a DONE" || no "no review DONE: $rdone"
donecase "a report with a Findings heading, the verdict line and a manifest passes" "$GOODR" '{"status":"DONE","commits":[]}' 0
donecase "a report with no manifest fails" "$GOODR" - 1
donecase "a manifest that is not JSON fails" "$GOODR" 'not json' 1
donecase "a report whose last line is not the verdict fails" '# Findings\n\nnone\n\nverdict: accept\n\nthanks\n' '{"status":"DONE"}' 1
donecase "a verdict other than accept or revise fails" '# Findings\n\nnone\n\nverdict: ready\n' '{"status":"DONE"}' 1
donecase "a report with no Findings heading fails" '# Review\n\nlooks fine\n\nverdict: accept\n' '{"status":"DONE"}' 1
donecase "revise, a trailing blank line and trailing blanks on the verdict pass" '# Findings\n\n- low x\n\n# Checked\n\nread\n\nverdict: revise  \n\n' '{"status":"DONE"}' 0
echo "$out" | grep -A6 "role: review" | grep -q "BASE: feature/x" && ok "the review member reviews the build base" || no "review base"
$DA team brief alpha code-docs --task t --done d >/dev/null 2>&1 && no "a brief without a base was made while the build base is @dispatcher" || ok "a brief needs --base while the build base is @dispatcher"
$DA team brief alpha nosuch --task t --done d --base b >/dev/null 2>&1 && no "unknown team accepted" || ok "an unknown team is refused"

# --- the lead's provisioning: members are the registered role agents, the prompt carries the team definition
$DA provision plan --project alpha --role lead >/dev/null 2>&1 && no "a lead was planned without registered members" || ok "a lead needs its members provisioned first"
jq -n '{"alpha-build":{location:"cloud",agent:{id:"agent_DEV",version:3,version_pinned:3}},"alpha-write":{location:"cloud",agent:{id:"agent_DOCS",version:2,version_pinned:2}},"alpha-review":{location:"cloud",agent:{id:"agent_REV",version:1}}}' > "$T/c/instances.json"
$DA provision plan --project alpha --role lead >/dev/null 2>&1
A=$T/s/provision/alpha-lead/agents/alpha-lead/agent.md
grep -q "type: coordinator" "$A" && grep -q "id: agent_DOCS, version: 2" "$A" && grep -q "id: agent_REV, version: 1" "$A" && ok "the lead's members are the role agents, pinned to their versions" || no "multiagent block: $(sed -n 1,16p "$A")"
grep -q "^name: alpha-lead" "$A" && ok "the lead agent is named by the convention" || no "lead name"
# front matter is YAML: a colon followed by a space in a plain scalar breaks it
for f in "$A" "$T/s/provision/alpha-lead/agents/alpha-lead/deployment-standby.yaml"; do
  sed -n '/^---$/,/^---$/p;' "$f" | sed '1d;$d' | grep -E '^(name|description): .*: ' >/dev/null && no "a colon in a plain scalar in $(basename "$f")"
done; ok "the rendered front matter has no colon in a plain scalar"
grep -q "Team code-docs" "$A" && grep -q "Scopes: write: site/" "$A" && grep -q "Standards for the reviewer: shared/rules/rules.md" "$A" && ok "the lead's prompt carries the team definition" || no "teams block"
grep -q "never push" "$A" && ok "the lead's prompt says it never pushes" || no "lead push rule"
grep -q "You are a qargi agent" "$A" && no "the lead got the worker contract" || ok "the lead does not get the worker contract"
$DA provision plan --project alpha --role build >/dev/null 2>&1; grep -q "multiagent" "$T/s/provision/alpha-build/agents/alpha-build/agent.md" && no "a worker got a multiagent block" || ok "a worker has no multiagent block"

# --- a team's outputs are split per member
mkdir -p "$T/out"
: > "$FAKE/files.jsonl"
add() { printf '%s' "$2" > "$FAKE/blobs/$1"; jq -nc --arg i "$1" --arg n "$3" '{id:$i,filename:$n}' >> "$FAKE/files.jsonl"; }
add f1 '{"status":"DONE"}' "/mnt/session/outputs/build--manifest.json"
add f2 'patch one' "/mnt/session/outputs/build--0001-names-accept-periods.patch"
add f3 '{"status":"DONE"}' "/mnt/session/outputs/write--manifest.json"
add f4 'patch write' "/mnt/session/outputs/write--0001-docs-describe.patch"
add f5 '# Findings\n\nnone\n\n# Checked\n\nnothing\n\nverdict: accept\n' "/mnt/session/outputs/review--report.md"
add f6 '{"status":"DONE"}' "/mnt/session/outputs/review--manifest.json"
add f7 '{"team":"code-docs","members":[],"verdict":"accept","rounds":1}' "/mnt/session/outputs/lead--team.json"
add f8 'summary' "/mnt/session/outputs/lead--summary.md"
$DA collect sesn_x "$T/out" >/dev/null 2>&1
[ -f "$T/out/build/manifest.json" ] && [ -f "$T/out/build/patches/0001-names-accept-periods.patch" ] && [ -f "$T/out/write/patches/0001-docs-describe.patch" ] && [ -f "$T/out/review/report.md" ] && [ -f "$T/out/lead/team.json" ] \
  && ok "collect splits a team's files into one directory per member, patches under patches/" || no "split: $(cd "$T/out" && find . -type f | sort | tr '\n' ' ')"
# a lead-only run (no member manifests) is collected too
mkdir -p "$T/leadonly"; : > "$FAKE/files.jsonl"; add h1 '{"team":"check","members":[],"verdict":"accept"}' "/mnt/session/outputs/lead--team.json"; add h2 'ok' "/mnt/session/outputs/lead--summary.md"
$DA collect sesn_z "$T/leadonly" >/dev/null 2>&1 && [ -f "$T/leadonly/lead/team.json" ] && ok "a lead-only run is collected" || no "lead-only collect"
# a solo run is untouched
mkdir -p "$T/solo"; : > "$FAKE/files.jsonl"; add g1 '{"status":"DONE"}' "/mnt/session/outputs/manifest.json"; add g2 'p' "/mnt/session/outputs/0001-x.patch"
$DA collect sesn_y "$T/solo" >/dev/null 2>&1; [ -f "$T/solo/manifest.json" ] && [ -f "$T/solo/0001-x.patch" ] && ok "a single agent's outputs stay flat" || no "solo collect"
# the output directory a listed name is stripped of is the one of the session's project's cloud runtime (notes of its definition), found by the
# instance of the session in the tracker; with no record only the base name is kept
echo '{"sesn_k":{"instance":"alpha2-build"}}' > "$T/s/sessions.json"
mkdir -p "$T/known" "$T/unknown"; : > "$FAKE/files.jsonl"; add k1 '{"status":"DONE"}' "/srv/out/manifest.json"; add k2 'n' "/srv/out/notes/n.txt"
QARGI_CONF=$T/c QARGI_STATE=$T/s "$T/tool/bin/qargi" collect sesn_k "$T/known" >/dev/null 2>&1
[ -f "$T/known/manifest.json" ] && [ -f "$T/known/notes/n.txt" ] && ok "collect strips the output directory of the session's cloud runtime, as its definition names it" || no "known collect: $(cd "$T/known" && find . -type f | tr '\n' ' ')"
"$T/tool/bin/qargi" collect sesn_u "$T/unknown" >/dev/null 2>&1; rm -f "$T/c/projects/alpha2.json"
[ -f "$T/unknown/manifest.json" ] && [ -f "$T/unknown/n.txt" ] && ok "a session the tracker does not know is collected by base names" || no "unknown collect: $(cd "$T/unknown" && find . -type f | tr '\n' ' ')"

# --- the team check
rm -rf "$T/chk"; mkdir -p "$T/chk/review" "$T/chk/lead"
printf '# Findings\n\nnone\n\n# Checked\n\nnothing\n\nverdict: accept\n' > "$T/chk/review/report.md"; printf '{"status":"DONE","commits":[]}\n' > "$T/chk/review/manifest.json"
$DA team check "$T/chk" >/dev/null 2>&1 && no "a team without team.json passed" || ok "a team run without the lead's team.json fails"
echo '{"team":"code-docs","members":[],"verdict":"revise","rounds":2}' > "$T/chk/lead/team.json"
out=$($DA team check "$T/chk" 2>&1); echo "$out" | grep -q "did not reach accept" && ok "a team that did not reach accept is flagged" || no "check: $out"

# a review member's revise verdict is read by the lead's team check on purpose (--lead), not taken for a failure of the report
printf '# Findings\n\n- low x\n\n# Checked\n\nnothing\n\nverdict: revise\n' > "$T/chk/review/report.md"
out=$($DA team check "$T/chk" 2>&1); echo "$out" | grep -q "OK report-only run: report.md" && echo "$out" | grep -qx "verdict: revise" && ok "team check reads a revise verdict of the review member without failing it" || no "team check revise: $out"
printf '# Findings\n\nnone\n\n# Checked\n\nnothing\n\nverdict: accept\n' > "$T/chk/review/report.md"

# the lead's own spelling (final_verdict) and a BLOCKED status are understood
echo '{"team":"code-docs","members":[],"final_verdict":"accept","status":"BLOCKED","status_reason":"the build series is too large to carry"}' > "$T/chk/lead/team.json"
out=$($DA team check "$T/chk" 2>&1)
echo "$out" | grep -q "verdict accept, status BLOCKED" && echo "$out" | grep -q "the lead reports BLOCKED: the build series is too large" && ! echo "$out" | grep -q "did not reach accept" && ok "final_verdict is read, and a BLOCKED status is reported with its reason" || no "final_verdict: $out"

# a member with no commits (blocked, or nothing to change) is not a failure in a team
rm -rf "$T/chk2"; mkdir -p "$T/chk2/build" "$T/chk2/lead"; echo '{"status":"DONE","done":{"command":"true","exit_code":0},"commits":[],"gates":[{"name":"secret-scan","command":"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD","result":"pass","exit_code":0,"verdict_line":"secret-scan pass 0 commits, 0 allowed"}]}' > "$T/chk2/build/manifest.json"
echo '{"team":"t","members":[],"verdict":"accept","rounds":0}' > "$T/chk2/lead/team.json"
$DA team check "$T/chk2" >/dev/null 2>&1 && ok "a team member that returned no commits passes the team check" || no "empty member refused"
$DA review check "$T/chk2/build" >/dev/null 2>&1 && no "a single run with DONE and no commits passed" || ok "a single run that claims DONE with no commits still fails"

# the team check takes no widening of SCOPE from its caller's environment: QARGI_SCOPE_WIDENED is the lead's registry record that review.sh sets, never an inherited value
rm -rf "$T/chk3" "$T/tw"; mkdir -p "$T/chk3/build/patches" "$T/chk3/lead"; printf 'TASK: x\nSCOPE: internal/\n\nDONE: true\n' > "$T/chk3/task.md"
git init -q "$T/tw"; git -C "$T/tw" config user.name t; git -C "$T/tw" config user.email t@example.net; git -C "$T/tw" commit -q --allow-empty -m base
mkdir -p "$T/tw/docs"; echo a > "$T/tw/docs/x.md"; git -C "$T/tw" add -A; git -C "$T/tw" commit -q -m "docs: add x" -m "A page outside the SCOPE of the task block."
git -C "$T/tw" format-patch -q -o "$T/chk3/build/patches" HEAD~1..HEAD
jq -n --arg s "$(git -C "$T/tw" rev-parse HEAD)" '{status:"DONE", done:{command:"true", exit_code:0}, commits:[{sha:$s, subject:"docs: add x"}], gates:[{name:"secret-scan", command:"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result:"pass", exit_code:0, verdict_line:"secret-scan pass 1 commits, 0 allowed"}]}' > "$T/chk3/build/manifest.json"
echo '{"team":"t","members":[],"verdict":"accept","rounds":0}' > "$T/chk3/lead/team.json"
out=$(QARGI_SCOPE_WIDENED='[{"by":"x","at":"t","added":["docs"],"why":"x"}]' $DA team check "$T/chk3" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "outside SCOPE (internal/): docs/x.md" <<<"$out" && ! grep -q "scope widened" <<<"$out"; } \
  && ok "team check does not believe a widening of SCOPE inherited from its caller's environment" || no "team check, inherited widening: rc=$rc $out"

# --- the session-start hook
printf '# alpha memory\nREADME\n' > "$FAKE/mem/~README.md"; printf '# Shared\n' > "$FAKE/mem/~shared~INDEX.md"
printf '# alpha reference\n' > "$FAKE/ref/~README.md"; printf '| Path | Purpose | Load |\n|---|---|---|\n| workflow/team.md | handoffs | always |\n' > "$FAKE/ref/~roles~lead~INDEX.md"
printf '# Team workflow\nHandoffs go through you.\n' > "$FAKE/ref/~roles~lead~workflow~team.md"
out=$(cd "$T/repo" && $DA hook session-start 2>&1)
echo "$out" | jq -e '.hookSpecificOutput.additionalContext | contains("alpha memory") and contains("Handoffs go through you")' >/dev/null 2>&1 \
  && ok "inside a project's repository the hook loads the lead's README, indexes and always-notes" || no "hook: $out"
[ -z "$(cd "$T" && $DA hook session-start 2>&1)" ] && ok "outside a project the hook prints nothing" || no "hook outside"
echo "$out" | jq -e '.hookSpecificOutput.additionalContext | length < 6000' >/dev/null && ok "the hook output is small" || no "hook size"

# --- the push grant
printf 'tok' > "$T/tok"; chmod 600 "$T/tok"
good() { jq "$1" "$T/c/projects/alpha.json" > "$T/c/projects/pushp.json"; sed -i 's/"project": "alpha"/"project": "pushp"/' "$T/c/projects/pushp.json"; }
good '.lead.push={local:true,cloud:"none",branch_pattern:"agent/*",merge:"ask",release:"ask"}'; $DA project validate pushp >/dev/null 2>&1 && ok "a local-only push grant is accepted" || no "local grant refused"
good ".lead.push={cloud:\"branches\",credential_file:\"$T/tok\"}"; $DA project validate pushp >/dev/null 2>&1 && ok "a cloud grant with a token file outside any repository is accepted" || no "cloud grant refused: $($DA project validate pushp 2>&1)"
for case in '.lead.push={cloud:"branches"}|a cloud grant without a token file' '.lead.push={local:true,merge:"auto"}|an automatic merge' '.lead.push={local:true,release:"auto"}|an automatic release' '.lead.push={local:true,branch_pattern:"develop"}|a branch pattern outside agent/' '.lead.push={cloud:"everything"}|an unknown cloud mode'; do
  good "${case%%|*}"; $DA project validate pushp >/dev/null 2>&1 && no "${case##*|} was accepted" || ok "${case##*|} is refused"; done
chmod 644 "$T/tok"; good ".lead.push={cloud:\"branches\",credential_file:\"$T/tok\"}"; $DA project validate pushp >/dev/null 2>&1 && no "a world-readable token file was accepted" || ok "a world-readable token file is refused"; chmod 600 "$T/tok"
rm -f "$T/c/projects/pushp.json"
# the lead's prompt and the autoload carry the grant (or its absence)
grep -q "You never push" "$A" && ok "without a grant the lead's prompt says it never pushes" || no "no-grant prompt"
jq ".lead.push={cloud:\"branches\",credential_file:\"$T/tok\",branch_pattern:\"agent/*\",vault_id:\"vlt_X\"}" "$T/c/projects/alpha.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/alpha.json"
$DA provision plan --project alpha --role lead >/dev/null 2>&1
grep -q "branches named agent/\*" "$A" && grep -q "asked of the person by the platform" "$A" && ok "with a cloud grant the prompt names the branches and says merges and releases are asked of the person" || no "grant prompt"
jq '.lead.push.local=true' "$T/c/projects/alpha.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/alpha.json"
out=$(cd "$T/repo" && $DA hook session-start 2>&1)
echo "$out" | jq -e '.hookSpecificOutput.additionalContext | contains("Push grant") and contains("merge it")' >/dev/null && ok "the autoload tells this session its push grant" || no "hook grant"
jq 'del(.lead.push)' "$T/c/projects/alpha.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/alpha.json"
out=$(cd "$T/repo" && $DA hook session-start 2>&1)
echo "$out" | jq -e '.hookSpecificOutput.additionalContext | contains("No push grant")' >/dev/null && ok "without a grant the autoload says to ask before every push" || no "hook no grant"
exit $fail

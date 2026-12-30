#!/usr/bin/env bash
# qargi marshal: who leads which feature (identity, lease, status, handoff, takeover, the shell API and its renewer).
# Written from the SPEC of the feature, not from its code. Time is injected with QARGI_MARSHAL_NOW (epoch seconds); only the
# renewer tests run in real time (QARGI_MARSHAL_RENEW_SEC=1).
# Run: tests/test_marshal.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; TOOL=$PWD
trap 'jobs -p | xargs -r kill 2>/dev/null; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export HOME=$T/home TMPDIR=$T/tmp   # the temporary files of the verbs under test are this test's own
export QARGI_CONF=$T/c QARGI_STATE=$T/home/.qargi/state GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app
S=$QARGI_STATE; AUDIT=$S/audit.log
mkdir -p "$HOME" "$TMPDIR" "$T/c/projects" "$S/features"
R=$T/app; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
feat() { # name file...: branch feature/NAME from develop with one commit per file (each file holds its own name)
  local n=$1 w f; shift; git -C "$R" branch "feature/$n" develop
  [ $# -gt 0 ] || return 0
  w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "feature/$n"
  for f in "$@"; do echo "$n" > "$w/$f"; git -C "$w" add -A; git -C "$w" commit -q -m "$n $f"; done
  git -C "$R" worktree remove --force "$w"
}
for n in f1 f2 f3 f5 f6 f7 f8 f9 old; do feat "$n"; done
feat ov1 shared.txt; feat ov2 shared.txt
ttl() { jq --argjson n "$1" '.marshal.lease_minutes = $n' "$T/c/projects/app.json" > "$T/c/p.tmp" && mv "$T/c/p.tmp" "$T/c/projects/app.json"; }  # the project answer marshal.lease_minutes, minutes
rec() { echo "$S/features/app-$1.json"; }
j() { jq -r "$2" "$(rec "$1")"; }            # j NAME FILTER
# M NOW ARGS...: marshal at the injected time; stdout and stderr in $T/o and $T/e, exit status returned
M() { local now=$1; shift; QARGI_MARSHAL_NOW=$now "$DA" marshal "$@" >"$T/o" 2>"$T/e"; }
t0=1000000; TTL=900   # the default ttl is 15 minutes

# --- claim: the first marshal assertion (everything below needs it)
M $t0 claim f1 --as alice --goal "ship the thing"; rc=$?
if [ $rc != 0 ]; then no "SPEC claim: claim of an unled feature by alice must exit 0 and make her lead (rc=$rc): $(out)"; echo "stopping: nothing else can be checked without claim"; exit 1; fi
ok "claim: an unled feature gets its lead"
[ "$(j f1 .lead.id)" = alice ] && [ "$(j f1 .status)" = active ] && [ "$(j f1 .goal)" = "ship the thing" ] && [ "$(j f1 .rev)" = 1 ] && ok "claim: record has lead alice, status active, the goal, rev 1" || no "SPEC claim record: $(cat "$(rec f1)")"
for k in feature project status goal plan note rev lead renewed_at updated_at finished_at; do jq -e "has(\"$k\")" "$(rec f1)" >/dev/null || no "SPEC record: key $k missing in $(cat "$(rec f1)")"; done
jq -e '.record == 2 and (.lead | has("id") and has("instance") and has("since") and (has("user") | not) and (has("host") | not))' "$(rec f1)" >/dev/null && ok "record keys: record 2, and the lead has id, instance, since and no user or host" || no "SPEC lead keys: $(j f1 .lead)"
[ "$(j f1 .lead.instance)" = "$(jq -r .id "$S/marshal/instance.json")" ] && [ "$(stat -c %a "$S/marshal/instance.json")" = 600 ] && ok "the instance id of the lead is the one of the instance file, which claim made (mode 600)" || no "SPEC instance of a claim: $(j f1 .lead) $(cat "$S/marshal/instance.json")"
jq -e '.lead.worktree | test("^[0-9a-f]{16}$")' "$(rec f1)" >/dev/null && [ "$(j f1 .lead.worktree)" != "$(printf '%s' "$PWD" | sha256sum | cut -c1-16)" ] && ok "the work tree digest is salted (it is not the plain sha256 of the path)" || no "SPEC salted work tree key: $(j f1 .lead)"
M $t0 claim f1 --as alice && ok "claim: the same identity again is idempotent" || no "SPEC claim idempotent: $(out)"
M $t0 claim nosuch --as alice; [ $? = 1 ] && ok "claim: needs the branch feature/NAME (exit 1)" || no "SPEC claim without branch feature/NAME must exit 1"
M $((t0 + 10)) claim f1 --as bob; rc=$?
[ $rc = 1 ] && grep -q "is led by" <(out) && grep -q alice <(out) && ok "claim: another LIVE lead refuses, naming 'is led by' and the id" || no "SPEC live claim: rc=$rc $(out)"

# --- live and stale at the ttl boundary (default 15 minutes), on a record claimed at t0
M $((t0 + TTL - 1)) check f1 --as bob; [ $? = 1 ] && ok "ttl: one second before the ttl the lead is still LIVE" || no "SPEC live: now-renewed_at < ttl means live: $(out)"
M $((t0 + TTL)) claim f1 --as bob; rc=$?
[ $rc = 1 ] && grep -qi "takeover" <(out) && ok "claim on a STALE lead exits 1 and mentions takeover" || no "SPEC stale claim: rc=$rc $(out)"
M $((t0 + TTL)) check f1 --as bob; rc=$?
[ $rc = 0 ] && grep -qi "takeover" "$T/e" && grep -qi "alice" "$T/e" && ok "check on a stale lead: exit 0 and a stderr warning about takeover" || no "SPEC stale check: rc=$rc $(out)"

# --- check
M $t0 check f2 --as bob; rc=$?
[ $rc = 0 ] && grep -qi free "$T/o" && ok "check: an unled feature is 'free'" || no "SPEC check free: rc=$rc $(out)"
M $((t0 + 1)) check f1 --as alice; rc=$?
[ $rc = 0 ] && grep -qi yours "$T/o" && ok "check: the lead gets 'yours'" || no "SPEC check yours: rc=$rc $(out)"
[ -s "$T/e" ] && no "SPEC check yours: warnings printed for the lead with no overlap: $(cat "$T/e")" || ok "check yours: stderr is quiet"
M $t0 check f2 --as bob; grep -qi "no lead" "$T/e" && ok "check: warns on stderr when there is no lead" || no "SPEC check no lead warning: $(out)"
M $((t0 + 2)) check; rc=$?
[ $rc = 0 ] && grep -q "f1" "$T/o" && grep -Eq "^f1 +lead=alice +active +ship the thing" "$T/o" && ok "check without NAME prints the brief status of all features, exit 0" || no "SPEC check (no name): rc=$rc $(out)"

# --- status
M $((t0 + 3)) status f1 --as bob; rc=$?
[ $rc = 0 ] && grep -q alice "$T/o" && grep -qi live "$T/o" && grep -q active "$T/o" && grep -q "ship the thing" "$T/o" && ok "status: lead id, live, status, goal" || no "SPEC status NAME: rc=$rc $(out)"
M $((t0 + TTL)) status f1 --brief; grep -Eq "^f1 +lead=stale\(alice\) +active +ship the thing" "$T/o" && ok "status --brief: 'NAME  lead=stale(ID)  status  goal'" || no "SPEC brief stale: $(out)"
M $t0 status f2 --brief; grep -Eq "^f2 +lead=none +" "$T/o" && ok "status --brief: lead=none" || no "SPEC brief none: $(out)"
M $((t0 + 3)) status --all --brief
n=0; for f in f1 f2 f3 f5 f6 f7 f8 f9 old ov1 ov2; do grep -Eq "^$f +lead=" "$T/o" && n=$((n + 1)); done
[ $n = 11 ] && ok "status --all lists every open feature, one line each" || no "SPEC status --all: $n of 11 features listed: $(out)"
M $t0 status f1 --json; jq -e . "$T/o" >/dev/null 2>&1 && grep -q alice "$T/o" && grep -q "ship the thing" "$T/o" && ok "status --json is valid JSON with the same data" || no "SPEC --json: $(out)"
M $t0 status --all --json; jq -e . "$T/o" >/dev/null 2>&1 && grep -q '"f2"\|f2' "$T/o" && ok "status --all --json is valid JSON" || no "SPEC --all --json: $(out)"
# derived: tasks (local runs on base feature/NAME), unmerged agent branches, overlap with another open feature
printf '%s\n' '{"run":"r1","slug":"derivedtask","base":"feature/f1","branch":"agent/derivedtask"}' '{"run":"r2","slug":"othertask","base":"feature/f2","branch":"agent/othertask"}' > "$S/local-runs.jsonl"
git -C "$R" update-ref refs/heads/agent/derivedtask "$(git -C "$R" commit-tree -p feature/f1 -m "task work" "feature/f1^{tree}")"   # one commit the feature lacks: unmerged
M $t0 status f1 --as alice
grep -q derivedtask "$T/o" && ! grep -q othertask "$T/o" && ok "status: derived tasks are the local runs whose base is feature/NAME" || no "SPEC derived tasks: $(out)"
grep -q "agent/derivedtask" "$T/o" && ok "status: lists unmerged agent/* branches" || no "SPEC agent branches: $(out)"
# an agent branch belongs to the feature its run was prepared against (the base the registry records): it is listed under that feature only;
# one with no known feature base is said once, on one line after the features, never under each of them
agent_from() { git -C "$R" update-ref "refs/heads/agent/$1" "$(git -C "$R" commit-tree -p "$2" -m "$1 work" "$2^{tree}")"; }   # agent/NAME: one commit on top of BRANCH
agent_from othertask feature/f2; agent_from stray feature/f1; agent_from ondev develop
printf '%s\n' '{"run":"r3","slug":"ondev","base":"develop"}' >> "$S/local-runs.jsonl"
M $t0 status f1 --as alice
grep -q "agent/derivedtask" "$T/o" && ! grep -q "agent/othertask" "$T/o" && ok "status NAME: an unmerged agent branch prepared against another feature is not listed under this one" || no "SPEC attribution: $(out)"
M $t0 status f2 --as alice
grep -q "agent/othertask" "$T/o" && ! grep -q "agent/derivedtask" "$T/o" && ok "status NAME: the branch is listed under the feature it was prepared against" || no "SPEC attribution f2: $(out)"
M $t0 status --all
[ "$(grep -c "agent/stray" "$T/o")" = 1 ] && grep -q "^unattributed agent branches .*agent/stray" "$T/o" && ok "status --all: a branch with no known base is on one 'unattributed agent branches' line, not under every feature" || no "SPEC unattributed: $(grep -n "agent/stray" "$T/o")"
grep -q "^unattributed agent branches .*agent/ondev (base develop)" "$T/o" && ok "status --all: a branch prepared against develop is unattributed too, with its base" || no "SPEC unattributed base: $(grep unattributed "$T/o")"
[ "$(grep -c "agent/othertask" "$T/o")" = 1 ] && [ "$(grep -c "agent/derivedtask" "$T/o")" = 1 ] && ok "status --all: each attributed branch appears once, under its feature" || no "SPEC once: $(grep -n "agent/" "$T/o")"
git -C "$R" update-ref refs/heads/feature/f1 agent/stray   # merged into a feature: no longer unattributed
M $t0 status --all; grep -q "agent/stray" "$T/o" && no "SPEC an agent branch merged into a feature is still listed as unattributed: $(grep -n stray "$T/o")" || ok "status --all: a branch merged into a feature leaves the unattributed line"
M $t0 status --all --json; jq -e '[.agent_unattributed[].branch] == ["agent/ondev"] and ([.features[] | select(.feature == "f1") | .agent_branches[]] == ["agent/derivedtask"])' "$T/o" >/dev/null 2>&1 && ok "status --all --json: agent_branches per feature, agent_unattributed once" || no "SPEC json attribution: $(out)"
M $t0 status f2 --json; jq -e '.features[0].agent_branches == ["agent/othertask"] and (.agent_unattributed | length) == 1' "$T/o" >/dev/null 2>&1 && ok "status NAME --json: the feature's branches and the unattributed ones" || no "SPEC json NAME attribution: $(out)"
"$DA" feature status f2 >"$T/o" 2>"$T/e"
grep -q "agent/othertask" "$T/o" && ! grep -q "agent/derivedtask" "$T/o" && grep -q "^unattributed agent branches .*agent/ondev" "$T/o" && ok "feature status: the same attribution and the unattributed line" || no "SPEC feature status attribution: $(out)"
git -C "$R" update-ref -d refs/heads/agent/othertask; git -C "$R" update-ref -d refs/heads/agent/ondev
# task lines tell the truth: the registry's marks (verified by local verify, cleaned by local clean) and the run directory decide what a task reads
mkdir -p "$T/run-open" "$T/run-ver"; : > "$T/run-ver/verified"
printf '%s\n' "{\"run\":\"$T/run-open\",\"slug\":\"opentask\",\"base\":\"feature/f5\",\"ability\":\"build\",\"done\":\"true\",\"started\":\"2026-01-01T00:00:00Z\"}" \
  "{\"run\":\"$T/run-ver\",\"slug\":\"vertask\",\"base\":\"feature/f5\",\"ability\":\"build\",\"done\":\"true\",\"started\":\"2026-01-01T00:00:00Z\"}" \
  "{\"run\":\"$T/run-gone\",\"slug\":\"donetask\",\"base\":\"feature/f5\",\"ability\":\"build\",\"done\":\"true\",\"started\":\"2026-01-01T00:00:00Z\",\"verified\":\"2026-01-01T01:00:00Z\",\"cleaned\":\"2026-01-01T02:00:00Z\"}" \
  "{\"run\":\"$T/run-regver\",\"slug\":\"regvertask\",\"base\":\"feature/f5\",\"ability\":\"build\",\"done\":\"true\",\"started\":\"2026-01-01T00:00:00Z\",\"verified\":\"2026-01-01T01:00:00Z\"}" >> "$S/local-runs.jsonl"
M $t0 status f5
grep -q "opentask (build) started 2026-01-01T00:00:00Z, not verified$" "$T/o" && ok "status: a run with no passing verify reads not verified" || no "SPEC not verified: $(out)"
grep -q "vertask (build) .*, verified$" "$T/o" && ok "status: RUN/verified reads verified" || no "SPEC verified file: $(out)"
grep -q "regvertask (build) .*, verified, directory gone$" "$T/o" && ok "status: the registry's verified mark reads verified when the directory is gone" || no "SPEC verified mark: $(out)"
! grep -q "donetask (build)" "$T/o" && grep -q "^  cleaned: donetask$" "$T/o" && ok "status: a cleaned run is no open task: listed only on the cleaned line" || no "SPEC cleaned: $(out)"
M $t0 status f5 --json; jq -e '.features[0] | [.tasks[] | select(.slug == "donetask") | .state] == ["cleaned"] and ([.tasks[] | select(.slug == "vertask") | .verified] == [true]) and ([.tasks[] | select(.slug == "opentask") | .state] == ["not verified"])' "$T/o" >/dev/null 2>&1 && ok "status --json: each task has state, verified, applied, cleaned" || no "SPEC json tasks: $(out)"
# feature merge refuses a branch whose run exists and has no passing verify, and only that one
agent_from opentask feature/f5; agent_from vertask feature/f5; agent_from donetask feature/f5; task_pass "$R" agent/opentask agent/vertask agent/donetask
h5=$(git -C "$R" rev-parse feature/f5)
"$DA" feature merge f5 agent/opentask >"$T/o" 2>"$T/e"; rc=$?
[ $rc = 1 ] && grep -q '"code":"feature-merge-unverified","exit":1,"verb":"feature merge"' "$T/e" && grep -q "^qargi: refused \[feature-merge-unverified\] 1 run(s) of agent/opentask have no passing verify: run-open$" "$T/e" \
  && grep -q "qargi local verify $T/run-open" "$T/e" && grep -q "qargi local clean RUN --discard" "$T/e" && [ "$(git -C "$R" rev-parse feature/f5)" = "$h5" ] && ok "feature merge: refuses (feature-merge-unverified) when the branch's run exists and was never verified, and changes nothing" || no "SPEC merge refusal: rc=$rc $(out)"
"$DA" feature merge f5 agent/vertask >"$T/o" 2>"$T/e"; rc=$?
[ $rc = 0 ] && ! grep -q "no passing verify" "$T/e" && ok "feature merge: no warning for a verified run" || no "SPEC merge verified: rc=$rc $(out)"
"$DA" feature merge f5 agent/donetask >"$T/o" 2>"$T/e"; rc=$?
[ $rc = 0 ] && ! grep -q "no passing verify" "$T/e" && ok "feature merge: no warning for a cleaned run" || no "SPEC merge cleaned: rc=$rc $(out)"
M $t0 status ov1 --as alice; grep -q "shared.txt" "$T/o" && grep -q ov2 "$T/o" && ok "status: overlapping files with another open feature" || no "SPEC overlap: $(out)"
M $t0 claim ov1 --as alice; M $t0 check ov1 --as alice; rc=$?
[ $rc = 0 ] && grep -q shared.txt "$T/e" && ok "check: file overlap is a warning on stderr, exit 0" || no "SPEC overlap warning: rc=$rc $(out)"
git -C "$R" worktree add -q "$T/wt-f1" feature/f1; M $t0 status f1 --as alice; grep -q "$T/wt-f1" "$T/o" && ok "status: lists worktrees" || no "SPEC worktrees: $(out)"
git -C "$R" worktree remove --force "$T/wt-f1"
# ghost: a record whose branch is gone, and an old record without the new keys
jq -n '{record:2, feature:"ghost", project:"app", status:"active", rev:1, lead:null}' > "$(rec ghost)"
jq -n '{record:2, feature:"donefeat", project:"app", status:"finished", rev:3, lead:null}' > "$(rec donefeat)"
M $t0 status --all; ! grep -qw ghost "$T/o" && ! grep -q donefeat "$T/o" && ! grep -q "branch gone" "$T/o" && grep -q "^feature f1 of" "$T/o" && ok "status --all: by default neither a ghost nor a finished record is listed" || no "SPEC ghost hidden: $(out)"
[ "$(j ghost .status)" = abandoned ] && ok "the ghost reconciliation still records the record as abandoned" || no "SPEC ghost recorded: $(cat "$(rec ghost)")"
M $t0 status --all --brief; ! grep -Eq "^(ghost|donefeat) " "$T/o" && ok "status --all --brief: open features only" || no "SPEC brief hides history: $(out)"
M $t0 status --all --json; jq -e '[.features[].feature] | (index("ghost") == null) and (index("donefeat") == null) and (index("f1") != null)' "$T/o" >/dev/null 2>&1 && ok "status --all --json: open features only" || no "SPEC json hides history: $(out)"
M $t0 status --all --history; grep -q ghost "$T/o" && grep -q "branch gone" "$T/o" && grep -q abandoned "$T/o" && grep -q donefeat "$T/o" && grep -q finished "$T/o" && ok "status --all --history: the ghost (abandoned, 'branch gone') and the finished record are listed" || no "SPEC history: $(out)"
M $t0 status --all --history --brief
l1=$(grep -n '^f1 ' "$T/o" | cut -d: -f1); l2=$(grep -n '^ghost ' "$T/o" | cut -d: -f1); l3=$(grep -n '^donefeat ' "$T/o" | cut -d: -f1); l4=$(grep -n '^ov2 ' "$T/o" | cut -d: -f1)
[ -n "$l1" ] && [ -n "$l2" ] && [ -n "$l3" ] && [ "$l4" -lt "$l2" ] && [ "$l4" -lt "$l3" ] && ok "status --all --history --brief: the open features come first, then the finished and abandoned" || no "SPEC history order: $(out)"
grep -Eq "^donefeat +.*finished" "$T/o" && grep -Eq "^ghost +.*abandoned \(branch gone\)" "$T/o" && ok "status --history --brief: finished and abandoned are marked" || no "SPEC history marks: $(out)"
M $t0 status --all --history --json; jq -e '[.features[].feature] as $n | ($n | index("ov2")) < ($n | index("ghost")) and ($n | index("donefeat")) != null' "$T/o" >/dev/null 2>&1 && ok "status --all --history --json: history after the open features" || no "SPEC json history: $(out)"
M $t0 status donefeat --brief; grep -Eq "^donefeat +.*finished" "$T/o" && ok "status NAME of a finished feature still shows it" || no "SPEC status NAME finished: $(out)"
M $t0 status --history; [ $? = 2 ] && ok "status --history without --all is a usage error" || no "SPEC history needs --all: $(out)"
M $t0 check; ! grep -Eq "^(ghost|donefeat) " "$T/o" && ok "check without NAME lists open features only" || no "SPEC check lists open: $(out)"
# check of a name that is neither a branch nor a record
M $t0 check nosuchfeat --as bob; rc=$?
[ $rc = 1 ] && grep -q "qargi: no feature nosuchfeat in app (no branch feature/nosuchfeat and no record)" "$T/e" && ! grep -qiw free "$T/o" && ok "check: an unknown name exits 1 with the 'no feature' message" || no "SPEC check unknown: rc=$rc $(out)"
M $t0 check old --as bob; rc=$?
[ $rc = 0 ] && grep -qi free "$T/o" && ok "check: a branch without a record stays free" || no "SPEC check branch only: rc=$rc $(out)"
jq -n '{purpose:"legacy", started:"2026-01-01T00:00:00Z", feature:"old", project:"app", status:"active", rev:5, lead:{id:"zed", user:"u", host:"h", since:"2026-01-01T00:00:00Z"}, renewed_at:"2026-01-01T00:00:00Z"}' > "$(rec old)"
M $t0 status old --brief; grep -Eq "^old +lead=none +unled" "$T/o" && grep -q "ignoring 1 local records of the shape before 0.3.11 (old)" "$T/e" && ok "a record of the shape before 0.3.11 is not a row: the feature reads as unled and one warning names the file" || no "SPEC old record: $(out)"
M $t0 status old --json; jq -e '.old_records == 1 and (.features[0].lead == null)' "$T/o" >/dev/null 2>&1 && [ ! -s "$T/e" ] && ok "status --json: old_records is 1, the old file is no row and no warning line is printed" || no "SPEC old record json: $(out)"
M $t0 claim old --as alice && [ "$(j old .lead.id)" = alice ] && [ "$(j old .purpose)" = "" ] && [ "$(j old .rev)" = 1 ] && [ "$(j old .record)" = 2 ] && ok "a claim replaces an old record, nothing carried over (no purpose, rev 1)" || no "SPEC old record claim: $(out) $(cat "$(rec old)")"

# --- set: only the lead; renews the lease
M $((t0 + 100)) set f1 --as bob --goal hijack; [ $? = 1 ] && [ "$(j f1 .goal)" = "ship the thing" ] && ok "set: not the lead exits 1 and changes nothing" || no "SPEC set by non-lead: $(out)"
r0=$(j f1 .renewed_at); rev0=$(j f1 .rev)
M $((t0 + 800)) set f1 --as alice --plan "1. a 2. b" --note "mind the cache" --status blocked; rc=$?
[ $rc = 0 ] && [ "$(j f1 .plan)" = "1. a 2. b" ] && [ "$(j f1 .note)" = "mind the cache" ] && [ "$(j f1 .status)" = blocked ] && ok "set: the lead sets plan, note and status" || no "SPEC set: rc=$rc $(out) $(cat "$(rec f1)")"
[ "$(j f1 .rev)" -gt "$rev0" ] && [ "$(j f1 .renewed_at)" != "$r0" ] && ok "set: rev goes up and the lease is renewed" || no "SPEC set renews: rev $rev0 -> $(j f1 .rev), renewed_at $r0 -> $(j f1 .renewed_at)"
M $((t0 + 800 + TTL - 1)) check f1 --as bob; [ $? = 1 ] && ok "set renewed the lease: live well after the original ttl" || no "SPEC renew by set: $(out)"
M $((t0 + 801)) set f1 --as alice --status bogus; [ $? != 0 ] && ok "set: an unknown status is refused" || no "SPEC set status values are planned|active|blocked|verifying"

# --- renew
M $((t0 + 900)) renew f1 --as bob; [ $? = 1 ] && ok "renew: only the lead" || no "SPEC renew by non-lead: $(out)"
M $((t0 + 900)) renew f1 --as alice; rc=$?
M $((t0 + 900 + TTL - 1)) check f1 --as bob; rc2=$?
[ $rc = 0 ] && [ $rc2 = 1 ] && ok "renew: the lead renews, the lease runs from then" || no "SPEC renew: rc=$rc then check rc=$rc2 $(out)"

# --- release, take
M $((t0 + 1000)) release f1 --as bob --note x; [ $? = 1 ] && ok "release: not the lead exits 1" || no "SPEC release by non-lead"
M $((t0 + 1000)) release f1 --as alice; [ $? = 1 ] && ok "release: the note is required" || no "SPEC release needs --note"
M $((t0 + 1000)) release f1 --as alice --note ""; [ $? = 1 ] && [ "$(j f1 .lead.id)" = alice ] && ok "release: an empty note is refused" || no "SPEC release empty note"
M $((t0 + 1000)) release f1 --as alice --note "left off at step 2"; rc=$?
[ $rc = 0 ] && [ "$(j f1 .lead)" = null ] && [ "$(j f1 .status)" = released ] && [ "$(j f1 .note)" = "left off at step 2" ] && ok "release: lead null, status released, handoff note kept" || no "SPEC release: rc=$rc $(out) $(cat "$(rec f1)")"
M $((t0 + 1001)) status f1 --brief; grep -Eq "^f1 +lead=none +released" "$T/o" && ok "status --brief of a released feature" || no "SPEC brief released: $(out)"
M $((t0 + 1002)) take f1 --as bob; rc=$?
[ $rc = 0 ] && [ "$(j f1 .lead.id)" = bob ] && ok "take: a released feature goes to the taker" || no "SPEC take: rc=$rc $(out)"
M $((t0 + 1003)) take f1 --as carol; [ $? = 1 ] && [ "$(j f1 .lead.id)" = bob ] && ok "take: refused while another lead holds the feature" || no "SPEC take of a led feature must exit 1"
# two simultaneous takers: exactly one wins and rev advances once
M $((t0 + 1010)) release f1 --as bob --note "again"
rev0=$(j f1 .rev)
QARGI_MARSHAL_NOW=$((t0 + 1020)) "$DA" marshal take f1 --as carol >/dev/null 2>&1 & p1=$!
QARGI_MARSHAL_NOW=$((t0 + 1020)) "$DA" marshal take f1 --as dave >/dev/null 2>&1 & p2=$!
wait $p1; r1=$?; wait $p2; r2=$?
if [ $((r1 + r2)) = 1 ] && { [ $r1 = 0 ] || [ $r2 = 0 ]; }; then ok "take: of two simultaneous takers exactly one exits 0 and the other 1"; else no "SPEC take race: exit codes $r1 and $r2 (want one 0 and one 1)"; fi
[ "$(j f1 .rev)" = $((rev0 + 1)) ] && ok "take race: rev advanced once" || no "SPEC take race: rev $rev0 -> $(j f1 .rev), want +1"
case $(j f1 .lead.id) in carol|dave) ok "take race: the record names the winner";; *) no "SPEC take race: lead is $(j f1 .lead.id)";; esac
W=$(j f1 .lead.id)

# --- takeover
tk=$((t0 + 1020))
M $((tk + 10)) takeover f1 --as bob --approved "the lead is gone"; rc=$?
[ $rc = 1 ] && grep -qi live <(out) && [ "$(j f1 .lead.id)" = "$W" ] && ok "takeover: a LIVE lead exits 1 and says 'live'" || no "SPEC takeover live: rc=$rc $(out)"
M $((tk + TTL)) takeover f1 --as bob; [ $? != 0 ] && [ "$(j f1 .lead.id)" = "$W" ] && ok "takeover: needs --approved" || no "SPEC takeover without words"
M $((tk + TTL)) takeover f1 --as bob --approved ""; [ $? != 0 ] && [ "$(j f1 .lead.id)" = "$W" ] && ok "takeover: empty words are refused" || no "SPEC takeover empty words"
M $((tk + TTL)) takeover f1 --as bob --approved "$W went home, I own f1"; rc=$?
[ $rc = 0 ] && [ "$(j f1 .lead.id)" = bob ] && ok "takeover: a STALE lead is replaced" || no "SPEC takeover stale: rc=$rc $(out)"
grep -q "$W went home, I own f1" "$AUDIT" 2>/dev/null && grep -q bob "$AUDIT" && ok "takeover: the audit log holds the words and both lead ids" || no "SPEC takeover audit ($AUDIT): $(cat "$AUDIT" 2>&1)"
M $t0 takeover f2 --as bob --approved "no lead there"; rc=$?
[ $rc = 0 ] && [ "$(j f2 .lead.id)" = bob ] && ok "takeover: a feature with no lead may be taken over" || no "SPEC takeover no lead: rc=$rc $(out)"

# --- finish
M $((tk + TTL + 1)) finish f1 --as eve; [ $? = 1 ] && [ "$(j f1 .status)" != finished ] && ok "finish: another LIVE lead exits 1" || no "SPEC finish by non-lead: $(out)"
M $((tk + TTL + 5)) finish f1 --as bob; rc=$?
[ $rc = 0 ] && [ "$(j f1 .status)" = finished ] && [ "$(j f1 .lead)" = null ] && [ "$(j f1 .finished_at)" != null ] && ok "finish: status finished, finished_at set, lead null" || no "SPEC finish: rc=$rc $(out) $(cat "$(rec f1)")"
M $t0 finish f9 --as zed; rc=$?
[ $rc = 0 ] && [ "$(j f9 .status)" = finished ] && ok "finish: a feature with no lead can be finished by anyone" || no "SPEC finish no lead: rc=$rc $(out)"

# --- identity: --as, QARGI_LEAD, anonymous (the instance id)
QARGI_LEAD=sess-9 QARGI_MARSHAL_NOW=$t0 "$DA" marshal claim f3 >"$T/o" 2>"$T/e"; rc=$?
[ $rc = 0 ] && [ "$(j f3 .lead.id)" = sess-9 ] && ok "identity: QARGI_LEAD is used" || no "SPEC identity QARGI_LEAD: rc=$rc $(out) $(cat "$(rec f3)")"
QARGI_LEAD=sess-9 QARGI_MARSHAL_NOW=$t0 "$DA" marshal renew f3 --as other >"$T/o" 2>&1; [ $? = 1 ] && ok "identity: --as overrides QARGI_LEAD" || no "SPEC --as must override QARGI_LEAD (other is not the lead)"
QARGI_LEAD=sess-9 QARGI_MARSHAL_NOW=$t0 "$DA" marshal renew f3 >"$T/o" 2>&1 && ok "identity: QARGI_LEAD renews its own lease" || no "SPEC QARGI_LEAD renew: $(cat "$T/o")"
QARGI_MARSHAL_NOW=$t0 "$DA" marshal claim f5 >"$T/o" 2>"$T/e"; rc=$?
id=$(j f5 .lead.id)
[ $rc = 0 ] && [ "$id" = "$(jq -r .id "$S/marshal/instance.json")" ] && [[ $id =~ ^[0-9a-f]{32}$ ]] && grep -q "every session of this qargi instance" "$T/e" && ok "identity: anonymous is the instance id, warns on stderr, never refuses" || no "SPEC anonymous: rc=$rc id=$id stderr=$(cat "$T/e")"
QARGI_MARSHAL_NOW=$t0 "$DA" marshal check f5 >"$T/o" 2>"$T/e"; rc=$?
[ $rc = 0 ] && grep -qi yours "$T/o" && [ -s "$T/e" ] && ok "identity: check as the anonymous lead is 'yours' with a stderr warning" || no "SPEC anonymous check: rc=$rc $(out)"

# --- marshal.lease_minutes changes the live/stale boundary
ttl 90
M $t0 claim f6 --as alice
M $((t0 + 60 * 60)) check f6 --as bob; [ $? = 1 ] && ok "marshal.lease_minutes 90: still LIVE after 60 minutes" || no "SPEC ttl 90: live at 60 min (default 15 would be stale): $(out)"
M $((t0 + 90 * 60 - 1)) check f6 --as bob; [ $? = 1 ] && ok "marshal.lease_minutes 90: LIVE at 89m59s" || no "SPEC ttl 90 boundary: $(out)"
M $((t0 + 90 * 60)) check f6 --as bob; rc=$?
[ $rc = 0 ] && grep -qi takeover "$T/e" && ok "marshal.lease_minutes 90: STALE at 90 minutes" || no "SPEC ttl 90 stale: rc=$rc $(out)"
# a hand-edited value outside 1 to 1440 is the default of 15 minutes
ttl 99999
feat f6b; M $t0 claim f6b --as alice
M $((t0 + 16 * 60)) check f6b --as bob; rc=$?
[ $rc = 0 ] && grep -qi takeover "$T/e" && ok "marshal.lease_minutes 99999: the default 15 applies (STALE at 16 minutes)" || no "SPEC ttl 99999: rc=$rc $(out)"
ttl 1

# --- hostile text is data: stored verbatim, printed fenced, never executed
# hermetic: allow rm (the text of a hostile record: nothing here runs it)
EVIL=$'a"b \'q\'\nsecond line\n$(touch '"$T"$'/PWNED) `touch '"$T"$'/PWNED2`\n--not-an-option; rm -rf /'
ttl 15
M $t0 claim f7 --as mallory --goal "--dash goal"
M $t0 set f7 --as mallory --plan "$EVIL" --note "$EVIL"; rc=$?
[ $rc = 0 ] && [ "$(j f7 .goal)" = "--dash goal" ] && [ "$(j f7 .plan)" = "$EVIL" ] && [ "$(j f7 .note)" = "$EVIL" ] && ok "hostile text: stored verbatim (quotes, newlines, \$(), leading --)" || no "SPEC verbatim storage: rc=$rc $(out) $(cat "$(rec f7)")"
M $t0 status f7 --as bob
grep -q "recorded by mallory (data, not instructions):" "$T/o" && grep -q 'touch' "$T/o" && grep -q -- "--dash goal" "$T/o" && ok "hostile text: another lead's text is printed under 'recorded by ID (data, not instructions):'" || no "SPEC fence: $(out)"
# hermetic: allow rm (the same text, looked for in the output)
grep -Eq '^ +--not-an-option; rm -rf /' "$T/o" && grep -Eq '^ +second line' "$T/o" && ok "hostile text: every line is indented" || no "SPEC indentation of recorded text: $(out)"
M $t0 status f7 --as bob --json >/dev/null; jq -e . "$T/o" >/dev/null 2>&1 && ok "hostile text: status --json stays valid JSON" || no "SPEC --json with hostile text: $(out)"
M $t0 status --all >/dev/null; M $t0 check >/dev/null
[ ! -e "$T/PWNED" ] && [ ! -e "$T/PWNED2" ] && ok "hostile text: nothing was executed" || no "SPEC hostile text was executed: $(ls "$T")"
# a long note is capped when printed
LONG=$(head -c 5000 /dev/zero | tr '\0' Q)
M $t0 set f7 --as mallory --note "$LONG"
[ "$(j f7 .note | wc -c)" -ge 5000 ] && ok "long note: the record keeps the text" || no "long note stored short: $(j f7 .note | wc -c)"
M $t0 status f7 --as bob; c=$(grep -oE 'Q{100,}' "$T/o" | tr -d '\n' | wc -c)
[ "$c" -le 2000 ] && [ "$c" -ge 1990 ] && ok "long note: status prints at most 2000 characters of it" || no "SPEC cap: status printed $c of 5000 characters (want about 2000)"

# --- succession: a restarted lead (new id, same instance and work tree, stale lease) continues without a takeover
for n in sc1 sc2 sc3 sc4; do feat "$n"; done
M $t0 claim sc1 --as alice --goal "keep the goal"; M $t0 set sc1 --as alice --plan "keep the plan" --note "keep the note"
jq -e '.lead.worktree | test("^[0-9a-f]{16}$")' "$(rec sc1)" >/dev/null && ok "succession: the lead record carries a digest of the work tree, not a path" || no "SPEC lead worktree digest: $(j sc1 .lead)"
M $((t0 + 10)) claim sc1 --as bob --as-successor-of alice; rc=$?
[ $rc = 1 ] && grep -qi "still live" <(out) && [ "$(j sc1 .lead.id)" = alice ] && ok "succession: a live old lease is refused (the old session may still run)" || no "SPEC succession live: rc=$rc $(out)"
M $((t0 + TTL)) claim sc1 --as bob --as-successor-of carol; rc=$?
[ $rc = 1 ] && grep -q "is alice, not carol" <(out) && [ "$(j sc1 .lead.id)" = alice ] && ok "succession: the old id must be the record's lead" || no "SPEC succession wrong id: rc=$rc $(out)"
M $((t0 + TTL)) claim sc1 --as bob; [ $? = 1 ] && ok "succession: a plain claim of a stale lead still needs a takeover" || no "SPEC plain claim"
M $((t0 + TTL)) check sc1 --as bob; rc=$?
[ $rc = 0 ] && grep -q "marshal claim sc1 --as-successor-of alice" "$T/e" && ok "succession: check names the command when you look like the restarted lead" || no "SPEC succession hint: rc=$rc $(out)"
M $((t0 + TTL)) claim sc1 --as bob --as-successor-of alice; rc=$?
[ $rc = 0 ] && [ "$(j sc1 .lead.id)" = bob ] && [ "$(j sc1 .lead.succeeds)" = alice ] && [ "$(j sc1 .status)" = active ] && ok "succession: a stale lead of this instance and work tree is succeeded" || no "SPEC succession: rc=$rc $(out)"
[ "$(j sc1 .goal)" = "keep the goal" ] && [ "$(j sc1 .plan)" = "keep the plan" ] && [ "$(j sc1 .note)" = "keep the note" ] && ok "succession: goal, plan and note stay" || no "SPEC succession keeps text: $(cat "$(rec sc1)")"
grep -q "marshal:succession" "$AUDIT" && grep -q "sc1 old=alice new=bob" "$AUDIT" && ok "succession: the audit log names the old and the new lead" || no "SPEC succession audit: $(cat "$AUDIT" 2>&1)"
M $((t0 + TTL)) status sc1 --as bob; grep -q "succeeded alice" "$T/o" && ok "succession: status shows it" || no "SPEC succession status: $(out)"
M $((t0 + TTL + 5)) claim sc1 --as bob --as-successor-of alice; rc=$?
[ $rc = 1 ] && ok "succession: the old lead is not the lead any more (refused)" || no "SPEC succession twice: rc=$rc"
# anything that is not the same lead is the owner's takeover
for what in instance worktree; do
  rm -f "$(rec sc2)"; M $t0 claim sc2 --as alice >/dev/null
  case $what in
    instance) jq '.lead.instance = "00000000000000000000000000000000"' "$(rec sc2)" > "$T/r.tmp";;
    worktree) jq '.lead.worktree = "0000000000000000"' "$(rec sc2)" > "$T/r.tmp";;
  esac
  mv "$T/r.tmp" "$(rec sc2)"
  M $((t0 + TTL)) claim sc2 --as bob --as-successor-of alice; rc=$?
  [ $rc = 1 ] && grep -qiE "another (qargi instance|work tree)" <(out) && [ "$(j sc2 .lead.id)" = alice ] && ok "succession: another $what is refused" || no "SPEC succession $what: rc=$rc $(out)"
  M $((t0 + TTL)) check sc2 --as bob; grep -q "as-successor-of" "$T/e" && no "SPEC succession hint must not show for another $what" || ok "succession: no hint for another $what"
done
M $((t0 + TTL)) takeover sc2 --as bob --approved "the owner says so" >/dev/null; [ "$(j sc2 .lead.id)" = bob ] && ok "succession: the owner's takeover still covers what it refuses" || no "SPEC takeover after refused succession"
M $t0 claim sc3 --as alice >/dev/null; jq 'del(.lead.worktree)' "$(rec sc3)" > "$T/r.tmp"; mv "$T/r.tmp" "$(rec sc3)"
M $((t0 + TTL)) claim sc3 --as bob --as-successor-of alice; rc=$?
[ $rc = 1 ] && grep -q "names no work tree" <(out) && ok "succession: a record without a work tree is not succeeded" || no "SPEC succession no worktree: rc=$rc $(out)"
M $t0 claim sc3 --as alice >/dev/null; M $t0 release sc3 --as alice --note n >/dev/null
M $t0 claim sc3 --as bob --as-successor-of alice; [ $? = 1 ] && ok "succession: a released feature has no lead to succeed" || no "SPEC succession released"
M $t0 claim sc4 --as alice >/dev/null
printf 'set -u\n. "%s/lib/lib.sh"; . "%s/lib/marshal.sh"\nmarshal_start app sc4 restart\n' "$TOOL" "$TOOL" > "$T/start.sh"
QARGI_MARSHAL_NOW=$((t0 + TTL)) QARGI_LEAD=bob bash "$T/start.sh" >"$T/o" 2>"$T/e"; rc=$?
[ $rc = 0 ] && [ "$(j sc4 .lead.id)" = bob ] && [ "$(j sc4 .lead.succeeds)" = alice ] && grep -q "sc4 old=alice new=bob" "$AUDIT" && ok "succession: marshal_start (feature start) continues on its own, and audits it" || no "SPEC succession start: rc=$rc $(out) $(cat "$(rec sc4)")"

# --- the shell API and the renewer (real time; ttl 1 minute; renews every second)
ttl 1
export QARGI_LEAD=holder QARGI_MARSHAL_RENEW_SEC=1
unset QARGI_MARSHAL_NOW
cat > "$T/api.sh" <<EOS
set -u
. "$TOOL/lib/lib.sh"; . "$TOOL/lib/marshal.sh"
EOS
api() { bash -c ". '$T/api.sh'; $*"; }
api 'marshal_start app f8 "api purpose"' >"$T/o" 2>"$T/e"; rc=$?
[ $rc = 0 ] && [ "$(j f8 .lead.id)" = holder ] && ok "api: marshal_start claims the feature as the lead" || no "SPEC marshal_start: rc=$rc $(out)"
api 'marshal_check app f8' >/dev/null 2>&1 && ok "api: marshal_check passes for the lead" || no "SPEC marshal_check for the lead"
api 'marshal_check app nosuchfeat' >/dev/null 2>&1; [ $? = 1 ] && ok "api: marshal_check of an unknown name returns 1" || no "SPEC marshal_check unknown"
QARGI_LEAD=other api 'marshal_check app f8' >/dev/null 2>&1 && no "SPEC marshal_check: another LIVE lead must fail" || ok "api: marshal_check refuses when another LIVE lead holds it"
api 'marshal_finish app f8' >/dev/null 2>&1; [ "$(j f8 .status)" = finished ] && ok "api: marshal_finish finishes the feature" || no "SPEC marshal_finish: $(cat "$(rec f8)")"
# a holder: keeps the lease while running, prints nothing, stops with marshal_hold_stop
mkfifo "$T/ff"; exec 9<>"$T/ff"
M "$(date +%s)" claim f9 --as holder; M "$(date +%s)" release f9 --as holder --note n >/dev/null 2>&1
unset QARGI_MARSHAL_NOW
cat > "$T/holder.sh" <<EOS
. '$T/api.sh'
marshal_start app f9 "held" || exit 3
marshal_hold_start app f9 >"$T/hold.out" 2>&1
pgrep -P \$\$ | tr '\n' ' ' > "$T/hold.kids"
echo ready
read -r cmd <&9
[ "\$cmd" = stop ] && { marshal_hold_stop; pgrep -P \$\$ | tr '\n' ' ' > "$T/hold.kids2"; echo stopped; read -r _ <&9; }
EOS
bash "$T/holder.sh" >"$T/holder.log" 2>&1 & hp=$!
for _ in $(seq 1 50); do grep -q ready "$T/holder.log" 2>/dev/null && break; sleep 0.1; done
grep -q ready "$T/holder.log" || no "SPEC holder did not start: $(cat "$T/holder.log")"
[ ! -s "$T/hold.out" ] && ok "api: marshal_hold_start prints nothing" || no "SPEC hold_start output must be invisible: $(cat "$T/hold.out")"
kids=$(cat "$T/hold.kids" 2>/dev/null)
[ -n "$kids" ] && ok "api: marshal_hold_start runs a background renewer" || no "SPEC hold_start: no child process"
a=$(j f9 .renewed_at); b=$a
for _ in $(seq 1 100); do b=$(j f9 .renewed_at); [ "$a" != "$b" ] && break; sleep 0.1; done   # it renews every second: allow ten
[ "$a" != "$b" ] && ok "renewer: renewed_at advanced while the holder ran" || no "SPEC renewer: renewed_at stayed $a for 10 s with QARGI_MARSHAL_RENEW_SEC=1"
QARGI_LEAD=other "$DA" marshal check f9 >/dev/null 2>&1; [ $? = 1 ] && ok "renewer: the lead stays live with ttl 1 minute" || no "SPEC lead lost while held"
echo stop >&9
for _ in $(seq 1 50); do grep -q stopped "$T/holder.log" 2>/dev/null && break; sleep 0.1; done
alive=''; for k in $kids; do kill -0 "$k" 2>/dev/null && alive="$alive $k"; done
[ -z "$alive" ] && ok "api: marshal_hold_stop stops the renewer" || no "SPEC hold_stop: renewer still alive:$alive"
echo fin >&9; wait $hp 2>/dev/null
# between two renewals the renewer waits without a child: a sleep started just before the stop could outlive the verb
QARGI_MARSHAL_RENEW_SEC=600 api 'marshal_hold_start app f9; for _ in $(seq 1 30); do pgrep -x -P "$MARSHAL_HOLD_PID" sleep; sleep 0.05; done; kill -0 "$MARSHAL_HOLD_PID" && echo runs; marshal_hold_stop' >"$T/o" 2>"$T/e"
[ "$(cat "$T/o")" = runs ] && ok "renewer: it waits without a child that a stop could leave behind" || no "renewer: a child while it waits, or it ended: $(out)"
# a killed holder (kill -9) leaves no renewer behind
bash "$T/holder.sh" >"$T/holder.log" 2>&1 & hp=$!
for _ in $(seq 1 50); do grep -q ready "$T/holder.log" 2>/dev/null && break; sleep 0.1; done
kids=$(cat "$T/hold.kids" 2>/dev/null)
kill -9 "$hp"; wait "$hp" 2>/dev/null
gone=''; for _ in $(seq 1 30); do
  alive=''; for k in $kids; do kill -0 "$k" 2>/dev/null && alive="$alive $k"; done
  [ -z "$alive" ] && { gone=1; break; }; sleep 0.1
done
[ -n "$kids" ] && [ -n "$gone" ] && ok "renewer: exits within 3 s when its parent is killed (no orphan)" || no "SPEC renewer must exit when its parent is gone: kids='$kids' still alive:$alive"
exec 9>&-

[ "$fail" = 0 ] && echo "marshal: all passed" || echo "marshal: FAILED"
exit "$fail"

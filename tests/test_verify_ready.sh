#!/usr/bin/env bash
# The ready lines of the feature checkpoint (lib/feature.sh finishable_gate, review_note, develop_inside_lines): before `feature verify` makes anything, queues or sends
# anything it makes the checks of `feature finish` that need no run, and refuses as verify-not-finishable a head that finish would refuse today, unless --checkpoint;
# a refusal leaves no record, history line, queue file, lock or spent waiver. The newest review entry based on the feature is a note in verify, status and the plan
# of finish, and status says for each feature that holds a pass whether develop is still inside it. Scratch homes only.
# Run: tests/test_verify_ready.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; ROOT=$PWD
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s"
R=$T/app; O=$T/origin.git; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
P=$T/c/projects/app.json
$DA project template app | jq --arg p "$R" '.repo.url = "https://github.com/acme/app" | .repo.path = $p' > "$P"
setcmd() { jq --arg c "$1" '.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"; }
setcmd "touch $T/ran"
cd "$T" || exit 1   # outside any run directory: a verb run from below a member's run is a member run
F="$DA feature"
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
contract() { grep -m1 '^qargi-refusal/1 ' "$T/e"; }
task() { # name: a task branch with one commit, cut from develop
  git -C "$R" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R" worktree remove --force "$w"; task_pass "$R" "agent/$1"
}
devcommit() { # name: a commit on develop
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" develop
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "develop $1"
  git -C "$R" update-ref refs/heads/develop "$(git -C "$w" rev-parse HEAD)"; git -C "$R" worktree remove --force "$w"
}
feat() { $F start "$1" >/dev/null 2>&1; task "$2"; $F merge "$1" "agent/$2" >/dev/null 2>&1; }
# the state a refusal must leave as it was: every file under the state directory with its size and content, but the marshal's lease (marshal/), which every
# verb of the lead renews, the feature status included
snap() { (cd "$T/s" && find . -path ./marshal -prune -o -type f -print0 | sort -z | xargs -0 -r sha256sum; find . -path ./marshal -prune -o -print | sort); }
HF=$T/s/history/app.jsonl
rec() { printf '%s' "$T/s/releases/app-feature_$1.json"; }
# nhist: the entries of the whole-suite runs in the history (a run by hand, qargi suite run, leaves a line of kind hand, which is none)
nhist() { if [ -f "$HF" ]; then jq -s '[.[] | select(.entry_kind == "suite")] | length' "$HF"; else echo 0; fi; }

# --- 1. a feature that develop has moved past: refused before anything is made; --checkpoint runs it
feat ra a1
$F verify ra >/dev/null 2>&1; rm -f "$T/ran"   # one pass first: the queue directory, the history and the record exist, so the snapshot sees their change
devcommit d1
s0=$(snap); h0=$(nhist)
run $F verify ra
{ [ "$rc" = 1 ] && contract | grep -q '"code":"verify-not-finishable","exit":1,"verb":"feature verify"' && contract | grep -q '"detail":"branch=sha256:[0-9a-f]\{12\} checks=develop-not-contained"' \
    && saw '^qargi: refused \[verify-not-finishable\] feature verify: feature finish would refuse feature/ra today \(develop-not-contained\)$' \
    && saw '^  more: feature finish would refuse feature/ra at [0-9a-f]{12} today:$' \
    && saw '^  develop-not-contained: develop has 1 commit\(s\) that feature/ra lacks; clear it: qargi feature sync ra$' \
    && saw '^nothing was run, queued or recorded, and no waiver was spent; --checkpoint runs it anyway as a deliberate checkpoint$'; } \
  && ok "a head develop has moved past is refused as verify-not-finishable, naming the finish check and the command that clears it" || no "behind develop: rc=$rc $(out)"
{ [ ! -e "$T/ran" ] && [ "$s0" = "$(snap)" ] && [ "$(nhist)" = "$h0" ] && [ "$(ls -A "$T/s/suite-queue")" = lock ] && [ ! -e "$T/s/busy/app.verify.ra.pid" ]; } \
  && ok "the refusal ran nothing and left the state as it was: no record, no history line, no queue file, no busy mark, no worktree" || no "after the refusal: $(diff <(echo "$s0") <(snap))"
run $F verify ra --checkpoint
{ [ "$rc" = 0 ] && [ -e "$T/ran" ] && saw '^qargi: note \[verify-not-finishable\] feature verify: feature finish would refuse feature/ra today \(develop-not-contained\)$' \
    && saw '^  more: --checkpoint: the run goes on as a deliberate checkpoint' && ! grep -q '^qargi-refusal/1' "$T/e" && grep -q '^full suite: pass at ' "$T/o" \
    && [ "$(jq -r .result "$(rec ra)")" = pass ] && [ "$(nhist)" = $((h0 + 1)) ]; } \
  && ok "--checkpoint prints the same check as a note, runs the suite and records an ordinary pass" || no "checkpoint: rc=$rc $(out)"
run $F finish --without-review ra
{ [ "$rc" = 1 ] && saw 'develop has moved on since feature/ra was cut'; } && ok "and finish still refuses that head, as it did before" || no "finish after a checkpoint: rc=$rc $(out)"
$F sync ra >/dev/null 2>&1; rm -f "$T/ran"
run $F verify ra
{ [ "$rc" = 0 ] && [ -e "$T/ran" ] && ! saw 'verify-not-finishable'; } && ok "after the sync the head is finishable: verify runs with no note" || no "after sync: rc=$rc $(out)"
run $F status ra --checkpoint
[ "$rc" = 2 ] && saw '[-]-checkpoint belongs to feature verify' && ok "--checkpoint belongs to feature verify (exit 2)" || no "checkpoint usage: rc=$rc $(out)"

# --- 2. the other checks of finish: a graft file, a replace ref, a draft, origin's develop ahead, an open run; several at once are all named
feat rb b1; rm -f "$T/ran"
git -C "$R" config advice.graftFileDeprecated false
gf=$(git -C "$R" rev-parse --git-path info/grafts); case $gf in /*) ;; *) gf=$R/$gf;; esac
printf '%s %s\n' "$(git -C "$R" rev-parse agent/b1)" "$(git -C "$R" rev-parse agent/b1^)" > "$gf"   # a graft that changes nothing, which finish refuses all the same
run $F verify rb
{ [ "$rc" = 1 ] && contract | grep -q 'checks=finish-graft-file"' && saw "^  finish-graft-file: the repository has the graft file $gf; clear it: .*git replace --convert-graft-file$" && [ ! -e "$T/ran" ]; } \
  && ok "a graft file is named (finish-graft-file)" || no "graft: rc=$rc $(out)"
rm -f "$gf"
hb=$(git -C "$R" rev-parse feature/rb); git -C "$R" replace "$hb" develop
run $F verify rb
{ [ "$rc" = 1 ] && contract | grep -q 'checks=finish-head-replaced"' && saw "^  finish-head-replaced: the head ${hb:0:12} has a replace ref; clear it: .*git replace -d $hb$" && [ ! -e "$T/ran" ]; } \
  && ok "a replace ref of the head is named (finish-head-replaced)" || no "replace: rc=$rc $(out)"
git -C "$R" replace -d "$hb" >/dev/null
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/rb; mkdir -p "$w/.qargi-drafts"; echo x > "$w/.qargi-drafts/note.md"
git -C "$w" add -A; git -C "$w" commit -q -m "a draft"; git -C "$R" worktree remove --force "$w"
c=$(git -C "$R" rev-parse develop); git -C "$R" update-ref refs/heads/develop "$(git -C "$R" commit-tree "$c^{tree}" -p "$c" -m elsewhere)"; git -C "$R" push -q origin develop
git -C "$R" update-ref refs/heads/develop "$c"   # origin's develop now holds a commit that develop here lacks
run $F verify rb
{ [ "$rc" = 1 ] && contract | grep -q 'checks=draft-not-mergeable,finish-develop-behind-origin"' && saw '^qargi: refused \[verify-not-finishable\] .*\(draft-not-mergeable, finish-develop-behind-origin\)$' \
    && saw '^  draft-not-mergeable: feature/rb adds or changes 1 path\(s\) under .qargi-drafts/ since it parted from develop \(.qargi-drafts/note.md\); clear it: ' \
    && saw '^  finish-develop-behind-origin: develop here does not hold origin/develop \([0-9a-f]{12}\); clear it: git fetch origin, .* then qargi feature sync rb$' && [ ! -e "$T/ran" ]; } \
  && ok "every check that fails is named, in finish's order: a draft and an origin develop that develop does not hold" || no "draft and origin: rc=$rc $(out)"
git -C "$R" push -q -f origin "$c:refs/heads/develop"
git -C "$R" remote set-url origin "$T/no-such-origin.git"
run $F verify rb --checkpoint
{ [ "$rc" = 0 ] && saw '^qargi: note: origin could not be asked where develop is \(.*\): feature finish asks it again$' && saw '\(draft-not-mergeable\)$'; } \
  && ok "an origin that cannot be asked is a note, never a check that fails" || no "origin unreachable: rc=$rc $(out)"
git -C "$R" remote set-url origin "$O"
# an open run of the feature (a run prepared against it)
jq '.models = {provider: {local: "claude-code", cloud: "claude-platform"}}' "$P" > "$P.new" && mv "$P.new" "$P"
export QARGI_RUN_TMP=$T/shm; mkdir -p "$QARGI_RUN_TMP" "$T/scr"
feat rc c1
prepared=$("$DA" local prepare --done true --repo "$R" --base feature/rc --slug rc-task --scratch "$(readlink -f "$T/scr")" 2>/dev/null); orun=$(awk '/^$/ {exit} /^RUN=/ {print substr($0, 5); exit}' <<<"$prepared")
rm -f "$T/ran"; s0=$(snap)
run $F verify rc
{ [ -n "$orun" ] && [ "$rc" = 1 ] && contract | grep -q 'checks=feature-runs-open"' && saw '^  feature-runs-open: 1 run\(s\) of the feature are open; clear it: take in or drop each run as its line says:$' \
    && saw "^    $orun \(.* rc-task\): .*; .*qargi local clean" && [ ! -e "$T/ran" ] && [ "$s0" = "$(snap)" ]; } \
  && ok "an open run of the feature is named with the command that closes it (feature-runs-open), and nothing is changed" || no "open run: rc=$rc run=$orun $(out)"
"$DA" local clean "$orun" --discard >/dev/null 2>&1
run $F verify rc
[ "$rc" = 0 ] && [ -e "$T/ran" ] && ok "once the run is cleaned the verify runs" || no "after clean: rc=$rc $(out)"

# duplicate changelog numbers: the duplicate lines as the checker lists them, without its advice (which is the one for a checkout after a run); several checks in finish's order
jq '.release.changelog.numbered = true' "$P" > "$P.new" && mv "$P.new" "$P"
feat rg h1; rm -f "$T/ran"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/rg; printf '# Changelog\n\n## [Unreleased]\n1. one\n1. two\n' > "$w/CHANGELOG.md"
git -C "$w" commit -qam "two items of one number"; git -C "$R" worktree remove --force "$w"
run $F verify rg
{ [ "$rc" = 1 ] && contract | grep -q 'checks=changelog-numbers"' && saw '^  changelog-numbers: the changelog has duplicate item numbers \(1: lines 4, 5\); clear it: qargi changelog renumber in the feature, and commit$' \
    && ! saw 'Fix:' && ! saw 'run the whole suite again' && [ ! -e "$T/ran" ]; } \
  && ok "duplicate changelog numbers are named by their lines, without the checker's advice to run the whole suite (changelog-numbers)" || no "changelog: rc=$rc $(out)"
devcommit d5; printf '%s %s\n' "$(git -C "$R" rev-parse agent/h1)" "$(git -C "$R" rev-parse agent/h1^)" > "$gf"
run $F verify rg
{ [ "$rc" = 1 ] && contract | grep -q 'checks=finish-graft-file,changelog-numbers,develop-not-contained"' \
    && [ "$(sed -n 's/^  \([a-z]*-[a-z-]*\): .*/\1/p' "$T/e" | paste -sd,)" = finish-graft-file,changelog-numbers,develop-not-contained ]; } \
  && ok "the checks are made and named in finish's order: the graft file, the changelog, then develop" || no "order: rc=$rc $(out)"
rm -f "$gf"; jq '.release.changelog.numbered = false' "$P" > "$P.new" && mv "$P.new" "$P"

# an intent record of a finish: one that stopped before anything reached origin is stale, and every check is made; one cut off after its push narrows them
feat rh i1; devcommit d6; IR=$T/s/finish-intent/app-feature-rh.json; mkdir -p "$T/s/finish-intent"; chmod 700 "$T/s/finish-intent"
od=$(git -C "$R" ls-remote origin refs/heads/develop | cut -f1); hh=$(git -C "$R" rev-parse feature/rh)
intent() { jq -nc --arg lo "$(git -C "$R" rev-parse develop)" --arg oo "$1" --arg new "$2" \
  '{schema:1, verb:"feature:finish", project:"app", name:"rh", pushed:true, refs:[{ref:"refs/heads/develop", local_old:$lo, origin_old:$oo, new:$new, receipt:{state:"unknown"}}], ctx:{}, done:[]}' > "$IR"; }
intent "$od" "$hh"; cp "$IR" "$T/ir.before"; rm -f "$T/ran"
run $F verify rh
{ [ "$rc" = 1 ] && contract | grep -q 'checks=develop-not-contained"' && saw '^qargi: note: an earlier finish of rh stopped before anything reached origin or moved here: feature finish removes its record and makes all of its checks' \
    && ! saw 'was cut off' && cmp -s "$IR" "$T/ir.before" && [ ! -e "$T/ran" ]; } \
  && ok "a record of a finish whose push never reached origin is stale: every check is made, and the record is left as it was" || no "stale record: rc=$rc $(out)"
jq '.pushed = false' "$T/ir.before" > "$IR"; rm -f "$T/ran"
run $F verify rh
{ [ "$rc" = 1 ] && contract | grep -q 'checks=develop-not-contained"' && saw 'an earlier finish of rh stopped before anything' && [ ! -e "$T/ran" ]; } \
  && ok "  and so is one of a finish that pushes nothing, while develop here does not hold the merge" || no "unmoved record: rc=$rc $(out)"
intent "0000000000000000000000000000000000000001" "$od"; rm -f "$T/ran"
run $F verify rh
{ [ "$rc" = 0 ] && [ -e "$T/ran" ] && saw '^qargi: note: a finish of rh was cut off, and feature finish completes it: of these checks it makes only the graft file and the replace ref' && ! saw 'verify-not-finishable'; } \
  && ok "a record whose push reached origin narrows the checks to the ones its completion makes" || no "cut-off record: rc=$rc $(out)"
intent "0000000000000000000000000000000000000001" "0000000000000000000000000000000000000002"; rm -f "$T/ran"
run $F verify rh
{ [ "$rc" = 1 ] && contract | grep -q 'checks=develop-not-contained"' && saw '^qargi: note: a finish of rh left a record that could not be judged \(.*\): feature finish stops at it; all of these checks are made$' && [ ! -e "$T/ran" ]; } \
  && ok "a record the question to origin cannot judge makes every check" || no "unjudged record: rc=$rc $(out)"
echo 'not json' > "$IR"; rm -f "$T/ran"
run $F verify rh
{ [ "$rc" = 1 ] && contract | grep -q 'checks=develop-not-contained"' && ! saw 'was cut off' && [ ! -e "$T/ran" ]; } \
  && ok "a damaged record narrows no check, as finish makes them all" || no "damaged record: rc=$rc $(out)"
rm -f "$IR"

# the checks come before the slot of the queue: a head finish would refuse is refused as such while another run holds the slot, and does not wait for it
"$DA" suite run -- sh -c "touch $T/slot; until [ -e $T/go ]; do sleep 0.05; done" >/dev/null 2>&1 & hp=$!
wait_until '[ -e "$T/slot" ]' 30 || no "the slot was not taken"
rm -f "$T/ran"
run $F verify rh --queue-wait 0
{ [ "$rc" = 1 ] && contract | grep -q '"code":"verify-not-finishable"' && ! grep -q 'suite-queue-busy' "$T/e" && ! saw 'suite queue: ' && [ ! -e "$T/ran" ] \
    && [ "$("$DA" suite status --json | jq -r '.waiting | length')" = 0 ]; } \
  && ok "with the slot held by another run and --queue-wait 0 the head is refused as verify-not-finishable, not suite-queue-busy, and nothing waits in the queue" || no "before the slot: rc=$rc $(out)"
touch "$T/go"; wait "$hp"; rm -f "$T/go" "$T/slot"
$F sync rh >/dev/null 2>&1

# --- 3. a waiver given to a refused verify is not spent: the same token is good for the run that follows
mkdir -p "$T/fakebin"; cp "$ROOT/tests/fixtures/fake-systemd-run" "$T/fakebin/systemd-run"; chmod +x "$T/fakebin/systemd-run"
export FAKE_SYSTEMD_MODE_FILE=$T/mode; echo nouser > "$T/mode"; PATH_PLAIN=$PATH; export PATH=$T/fakebin:$PATH
decl='{"cpu_quota":"max"}'
jq --argjson d "$decl" '.verify = {environment: $d}' "$P" > "$P.new" && mv "$P.new" "$P"; python3 -I "$ROOT/lib/suite_env.py" approved set app "$decl" --by test --state "$T/s" >/dev/null
feat rd e1
run $F verify rd; wtok=$(tokof "$(out)")
{ [ "$rc" = 1 ] && saw 'verify-env-cpu-no-user-manager' && [ -n "$wtok" ]; } || no "(setup) no waiver token: rc=$rc $(out)"
d0=$(git -C "$R" rev-parse develop); devcommit d2   # the head stays, the token stays good for it; develop moved past it
s0=$(snap)
run $F verify rd --waive-environment cpu --plan "$wtok" --approved "go ahead"
{ [ "$rc" = 1 ] && contract | grep -q '"code":"verify-not-finishable"' && [ "$s0" = "$(snap)" ] && ! grep -q 'go ahead' "$T/s/audit.log" 2>/dev/null; } \
  && ok "a refusal spends no waiver: no claim, no count, no audit line" || no "waiver after refusal: rc=$rc $(out) $(ls -R "$T/s/verify-env-waivers" 2>&1)"
git -C "$R" update-ref refs/heads/develop "$d0"; rm -f "$T/ran"
run $F verify rd --waive-environment cpu --plan "$wtok" --approved "go ahead"
{ [ "$rc" = 0 ] && [ -e "$T/ran" ] && ! saw 'verify-env-waive-used'; } && ok "and the same token is then good for the run" || no "waiver run: rc=$rc $(out)"
export PATH=$PATH_PLAIN
jq 'del(.verify)' "$P" > "$P.new" && mv "$P.new" "$P"; python3 -I "$ROOT/lib/suite_env.py" approved set app null --by test --state "$T/s" >/dev/null

# --- 4. with --on DEST the checks come before anything is sent: a stand-in ssh keeps what it was called with
mkdir -p "$T/sshbin"; printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\ncat >/dev/null\nexit 255\n' "$T/ssh-args" > "$T/sshbin/ssh"; chmod +x "$T/sshbin/ssh"
feat re f1; devcommit d3
s0=$(snap)
run env PATH="$T/sshbin:$PATH" $DA feature verify re --on build-b
{ [ "$rc" = 1 ] && contract | grep -q '"code":"verify-not-finishable"' && [ ! -e "$T/ssh-args" ] && [ "$s0" = "$(snap)" ]; } \
  && ok "with --on the refusal comes before anything is sent: ssh is never called, nothing is changed" || no "--on: rc=$rc $(out) $(cat "$T/ssh-args" 2>&1)"
run env PATH="$T/sshbin:$PATH" $DA feature verify re --on build-b --checkpoint
{ saw '^qargi: note \[verify-not-finishable\]' && ! contract | grep -q 'verify-not-finishable'; } && ok "with --on --checkpoint the note is printed and the run on the other host goes on to its own checks" || no "--on checkpoint: rc=$rc $(out)"
$F sync re >/dev/null 2>&1

# --- 5. notes: the newest review entry based on the feature, in verify, status and the plan of finish; develop inside each verified feature, in status
feat rf g1
run $F verify rf
saw '^review: no review entry based on feature/rf in the history$' && ok "verify says when no review entry is based on the feature" || no "no review: $(out)"
facts=$T/facts.json; printf '{"verdict":"accept","report_sha256":"%s"}\n' "$(printf x | sha256sum | cut -d' ' -f1)" > "$facts"
hrf=$(git -C "$R" rev-parse feature/rf)
python3 -I "$ROOT/lib/history_write.py" review --project app --run qargi.aaaaaa --slug other-feature --facts "$facts" --base feature/ra --base-sha "$(git -C "$R" rev-parse feature/ra)" >/dev/null
python3 -I "$ROOT/lib/history_write.py" review --project app --run qargi.bbbbbb --slug sign-off-rf --facts "$facts" --base feature/rf --base-sha "$hrf" >/dev/null
run $F status rf
saw "^review: accept at ${hrf:0:12} by sign-off-rf, this head \\(a note: no sign-off, refuses nothing\\)$" && ok "status names the newest review entry based on this feature, at this head" || no "status review: $(out)"
task g2; $F merge rf agent/g2 >/dev/null 2>&1; task g3; $F merge rf agent/g3 >/dev/null 2>&1
run $F verify rf
{ [ "$rc" = 0 ] && saw "^review: accept at ${hrf:0:12} by sign-off-rf, 4 commit\(s\) behind \(a note: no sign-off, refuses nothing\)$"; } && ok "verify says how many commits the head is past the reviewed commit" || no "verify review: $(out)"
run $F finish rf; t=$(tokof "$(cat "$T/o")")
{ [ "$rc" = 0 ] && saw "^review: accept at ${hrf:0:12} by sign-off-rf, 4 commit\(s\) behind \(a note: no sign-off, refuses nothing\)$" && [ -n "$t" ]; } && ok "the plan of finish carries the same note" || no "finish plan review: $(out)"
printf '{"verdict":"revise","report_sha256":"%s"}\n' "$(printf y | sha256sum | cut -d' ' -f1)" > "$facts"
python3 -I "$ROOT/lib/history_write.py" review --project app --run qargi.cccccc --slug late-look --facts "$facts" --base feature/rf --base-sha "$(git -C "$R" rev-parse feature/rf)" >/dev/null
run $F status rf
saw '^review: revise at [0-9a-f]{12} by late-look, this head \(a note: no sign-off, refuses nothing\)$' && ok "the newest entry wins, whatever its verdict" || no "newest: $(out)"
run $F finish rf; t2=$(tokof "$(cat "$T/o")")
saw '^review: revise at [0-9a-f]{12} by late-look, this head \(a note: no sign-off, refuses nothing\)$' && [ -n "$t" ] && [ "$t" = "$t2" ] && ok "the note changes no token: a new review entry leaves the plan's token as it was" || no "token: $t $t2"
# the entries are chosen by their base before any limit: a thousand newer review entries of another feature hide nothing
jq -c 'select(.entry_kind == "review" and .base == "feature/ra")' "$HF" | head -1 > "$T/rv.json"
awk -v n=1000 '{ for (i = 0; i < n; i++) { l = $0; sub(/"id":"[0-9a-f]*"/, sprintf("\"id\":\"%016x\"", 4096 + i), l); print l } }' "$T/rv.json" > "$T/rv.many"
cat "$T/rv.many" >> "$HF"
run $F status rf
{ [ "$(jq -s '[.[] | select(.entry_kind == "review")] | length' "$HF")" -gt 1001 ] && saw '^review: revise at [0-9a-f]{12} by late-look, this head \(a note: no sign-off, refuses nothing\)$'; } \
  && ok "the newest entry based on the feature is found behind a thousand newer entries of another feature" || no "behind the limit: $(out)"
# a history that cannot be read is said to be so, never taken for one without a review entry
mv "$HF" "$T/hf.kept"; ln -s "$T/hf.kept" "$HF"
run $F status rf
{ saw '^review: the history could not be read \(cannot read .*\), so whether a review entry is based on feature/rf is not known$' && ! saw 'no review entry'; } \
  && ok "a history that cannot be read is named as such in the note" || no "unreadable history: $(out)"
run $F verify rf --checkpoint
saw '^review: the history could not be read ' && ok "verify says the same" || no "unreadable history, verify: rc=$rc $(out)"
rm -f "$HF"; mv "$T/hf.kept" "$HF"
# develop inside each feature that holds a pass at its head
run $F status rf
{ saw '^develop \([0-9a-f]{12}\) against the features that hold a pass at their head:$' && saw '^  feature/rf: develop is inside its verified head$' && ! saw '^  feature/re:'; } \
  && ok "status says develop is inside each feature that holds a pass at its head, and leaves out a feature without one" || no "inside: $(out)"
devcommit d4
run $F status rf
saw '^  feature/rf: develop has moved on by 1 commit\(s\) since its verified head: qargi feature sync rf and a new run are due$' && saw '^  feature/ra: develop has moved on by ' \
  && ok "once develop moves, each verified feature is told that a sync and a new run are due" || no "moved on: $(out)"

[ "$fail" = 0 ] && echo "all verify-ready tests passed"
exit "$fail"

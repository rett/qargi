#!/usr/bin/env bash
# The git-flow verbs (qargi feature, qargi release) on a throwaway repository with a bare origin and a fake gh.
# Run: tests/test_flow.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/bin"
# a fake gh: logs the call; 'pr checks' passes unless $T/ci says fail
cp "${DA%/bin/qargi}/tests/fixtures/release/gh" "$T/bin/gh"
chmod +x "$T/bin/gh"; export PATH=$T/bin:$PATH
R=$T/app; git init -q -b master "$R"; git init -q --bare "$T/origin.git"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$T/origin.git" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked   # the main checkout is on neither long-lived branch
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
F="$DA feature"; REL="$DA release"
task() { # name: a task branch with one commit, cut from develop (as an applied, verified series would be)
  git -C "$R" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R" worktree remove --force "$w"; task_pass "$R" "agent/$1"
}
# rstart ARGS: release start through its plan (a token) and the approval; a refusal of the plan is printed and fails
rstart() { local p t; p=$($REL start "$@" 2>&1); t=$(tok <<<"$p"); [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }; $REL start "$@" --plan "$t" --approved go; }
dev0=$(git -C "$R" rev-parse develop)

# --- features: broad, merged into develop once
$F start search >/dev/null 2>&1 && [ "$(git -C "$R" rev-parse feature/search)" = "$dev0" ] && ok "feature start cuts feature/NAME from develop" || no "start"
$F start search >/dev/null 2>&1 && no "a second start was accepted" || ok "an existing feature is not restarted"
$F start master >/dev/null 2>&1 && no "a long-lived name was accepted" || ok "a long-lived name is refused as a feature"
task t1; task t2
$F merge search agent/t1 >/dev/null 2>&1 && $F merge search agent/t2 >/dev/null 2>&1 && ok "verified task branches merge into the feature" || no "merge: $($F merge search agent/t2 2>&1)"
[ "$(git -C "$R" rev-list --merges --count "develop..feature/search")" = 2 ] && ok "each merge is a --no-ff merge commit" || no "merge commits"
[ "$(git -C "$R" rev-parse develop)" = "$dev0" ] && [ "$(git -C "$R" branch --show-current)" = parked ] && [ -z "$(git -C "$R" status --porcelain)" ] && ok "develop and the main checkout are untouched while the feature grows" || no "touched develop"
$F merge search agent/t1 >/dev/null 2>&1 && no "a branch already merged was merged again" || ok "a task already in the feature is refused"
$F finish --without-review search >/dev/null 2>&1 && no "finish without a full-suite run" || ok "finish needs a passing whole-suite run at the head"
$F verify search >/dev/null 2>&1 && $F status search | grep -q "full suite: pass at this head" && ok "verify records the run for this head" || no "verify"
task t3; $F merge search agent/t3 >/dev/null 2>&1
$F status search | grep -q "at an older head" && ok "a merge after verify makes the result stale" || no "stale: $($F status search)"
$F finish --without-review search >/dev/null 2>&1 && no "finish accepted a stale run" || ok "and finish refuses it"
$F verify search >/dev/null 2>&1
out=$($F finish --without-review search 2>&1); t=$(tok <<<"$out")
# Finish must not proceed when the open-run list cannot be trusted, including on apply.
refs_before=$(git -C "$R" show-ref); remote_before=$(git -C "$T/origin.git" show-ref)
audit_before=$(cat "$T/s/audit.log" 2>/dev/null)
real_python=$(command -v python3)
cat > "$T/bin/python3" <<'PY'
#!/usr/bin/env bash
for arg in "$@"; do
  if [ "$arg" = lead_usage ]; then
    case ${READER_MODE:-error} in
      error) exit 2;; empty) exit 1;; traceback) echo 'Traceback: reader fixture error'; exit 1;; noisy-success) echo 'reader fixture error' >&2; exit 0;;
    esac
  fi
done
exec "$REAL_PYTHON" "$@"
PY
chmod +x "$T/bin/python3"; export REAL_PYTHON=$real_python
out=$($F finish --without-review search --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'lead_usage.py exited 2.*finish refused' <<<"$out" && ok "finish refuses a reader error" || no "reader error rc=$rc: $out"
for mode in empty traceback noisy-success; do
  out=$(READER_MODE=$mode $F finish --without-review search --plan "$t" --approved go 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q 'could not list the open runs.*finish refused' <<<"$out" && ! grep -q 'has 0 open run(s)' <<<"$out" \
    && ok "finish distinguishes $mode reader output from rows of open runs" || no "reader $mode rc=$rc: $out"
done
rm "$T/bin/python3"
# Missing repository identity cannot attribute live work; a confirmed absent
# run cannot be open work, regardless of when its record was written.
jq -nc --arg d "$T/absent-legacy-run" '{run:$d,slug:"legacy",ability:"build",base:"feature/search",started:"2026-01-01T00:00:00Z"}' > "$T/s/local-runs.jsonl"
out=$($F finish --without-review search 2>&1); rc=$?
[ "$rc" = 0 ] && ! grep -q 'could not list the open runs' <<<"$out" && ok "finish plans with an absent pre-identity legacy record" || no "legacy plan: rc=$rc $out"
mkdir "$T/absent-legacy-run"
out=$($F finish --without-review search --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'cannot read the open-run registry' <<<"$out" && ok "finish refuses legacy identity when the run exists" || no "existing legacy: rc=$rc $out"
rmdir "$T/absent-legacy-run"; rm "$T/s/local-runs.jsonl"
mkdir -p "$T/open-run"
jq -nc --arg d "$T/open-run" --arg r "$R" '{run:$d,repo:$r,base:"feature/search",slug:"unknown",ability:"build",class:"invalid"}' > "$T/s/local-runs.jsonl"
out=$($F finish --without-review search --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'registry has no valid class' <<<"$out" && ok "finish refuses an open run with an unknown class" || no "unknown class rc=$rc: $out"
printf '%s\n' '{broken' > "$T/s/local-runs.jsonl"
out=$($F finish --without-review search --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'cannot read the open-run registry' <<<"$out" && ok "finish refuses a malformed registry" || no "malformed registry rc=$rc: $out"
rm "$T/s/local-runs.jsonl"; mkdir "$T/s/local-runs.jsonl"
out=$($F finish --without-review search --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'cannot read the open-run registry' <<<"$out" && ok "finish refuses an unreadable registry" || no "unreadable registry rc=$rc: $out"
rmdir "$T/s/local-runs.jsonl"
ln -s "$T/missing-registry" "$T/s/local-runs.jsonl"
out=$($F finish --without-review search --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'cannot read the open-run registry' <<<"$out" && ok "finish refuses a dangling registry" || no "dangling registry rc=$rc: $out"
rm "$T/s/local-runs.jsonl"
# Corrupt the answers at the reader boundary, after the shell loaded the project.
# The strict reader must refuse instead of losing repo/url identity and returning empty.
cp "$T/c/projects/app.json" "$T/answers.keep"
cat > "$T/bin/python3" <<'PY'
#!/usr/bin/env bash
for arg in "$@"; do
  if [ "$arg" = lead_usage ]; then
    case ${ANSWERS_MODE:-missing} in
      missing) rm "$QARGI_CONF/projects/app.json";;
      malformed) printf '%s\n' '{broken' > "$QARGI_CONF/projects/app.json";;
    esac
  fi
done
exec "$REAL_PYTHON" "$@"
PY
chmod +x "$T/bin/python3"
for mode in missing malformed; do
  out=$(ANSWERS_MODE=$mode $F finish --without-review search --plan "$t" --approved go 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q 'open-run project answers are missing or malformed.*finish refused' <<<"$out" \
    && ok "finish refuses $mode project answers at enumeration" || no "answers $mode rc=$rc: $out"
  cp "$T/answers.keep" "$T/c/projects/app.json"
done
rm "$T/bin/python3"
[ "$(git -C "$R" show-ref)" = "$refs_before" ] && [ "$(git -C "$T/origin.git" show-ref)" = "$remote_before" ] && [ "$(cat "$T/s/audit.log" 2>/dev/null)" = "$audit_before" ] && ok "gate errors leave local and remote refs and audit unchanged" || no "gate errors changed refs or audit"
out=$($F finish --without-review search 2>&1); t=$(tok <<<"$out")
grep -q "brings 6 commit(s) into develop" <<<"$out" && grep -q "task t1" <<<"$out" && grep -q "files changed: 3 files changed" <<<"$out" && grep -q "    t3.txt" <<<"$out" && ok "the finish plan lists the commits and files being merged" || no "plan content: $out"
[ -n "$t" ] && [ "$(git -C "$R" rev-parse develop)" = "$dev0" ] && ok "the finish plan changes nothing" || no "plan: $out"
$F finish --without-review search --plan 000000000000 --approved go >/dev/null 2>&1 && no "a wrong token was accepted" || ok "a wrong plan token is refused"
# a caller that is itself approved (QARGI_NESTED) has not approved this plan: no token and a wrong token are refused all the same, and develop does not move
out=$(QARGI_NESTED=1 $F finish --without-review search --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && [ "$(git -C "$R" rev-parse develop)" = "$dev0" ] && ok "feature finish with no token under QARGI_NESTED is refused, develop did not move" || no "nested finish, no token: rc=$rc $out"
out=$(QARGI_NESTED=1 $F finish --without-review search --plan 000000000000 --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && [ "$(git -C "$R" rev-parse develop)" = "$dev0" ] && ok "and a wrong token is refused under QARGI_NESTED too" || no "nested finish, wrong token: rc=$rc $out"
git -C "$R" checkout -q develop
$F finish --without-review search --plan "$t" --approved go >/dev/null 2>&1 && no "develop was moved under a working tree" || ok "a branch checked out in the main checkout is not moved"
git -C "$R" checkout -q parked
out=$($F finish --without-review search --plan "$t" --approved "go ahead" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$R" rev-list --parents -n1 develop | wc -w)" = 3 ] && ok "finish merges the feature into develop with --no-ff" || no "finish rc=$rc: $out"
git -C "$R" rev-parse -q --verify refs/heads/feature/search >/dev/null && no "the feature branch remains" || ok "and deletes the feature branch"
[ "$(git -C "$R" rev-parse develop)" = "$(git -C "$T/origin.git" rev-parse develop)" ] && ok "develop is pushed" || no "push"

# --- several features at once: list, overlap, and a conflict is resolved, not lost
$F start c1 --purpose "first theme" >/dev/null 2>&1; $F start c2 --purpose "second theme" >/dev/null 2>&1
for n in c1 c2; do w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "feature/$n"; echo "$n" > "$w/clash.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "$n"; git -C "$R" worktree remove --force "$w"; done
out=$($F list 2>&1)
grep -q "feature/c1: 1 ahead, 0 behind develop; first theme" <<<"$out" && grep -q "overlap feature/c1 / feature/c2: clash.txt" <<<"$out" && ok "list shows each open feature's purpose and the files two of them both change" || no "list: $out"
# a local file that a 0.3.10 binary rewrote (a lead with a user and a host, or with no valid instance) is an old record for the marshal: its purpose is not shown either
cp "$T/s/features/app-c2.json" "$T/c2.keep"
for lead in '{"id":"bob","user":"u","host":"h","since":"2026-01-01T00:00:00Z","worktree":"/w"}' '{"id":"bob","instance":"i-1","user":"u","since":"2026-01-01T00:00:00Z"}' '{"id":"bob","instance":"not valid!","since":"2026-01-01T00:00:00Z"}'; do
  jq --argjson l "$lead" '.lead = $l | .purpose = "second theme"' "$T/c2.keep" > "$T/s/features/app-c2.json"
  out=$($F list 2>&1)
  grep -q "feature/c2: .*no purpose recorded" <<<"$out" && ! grep -q "second theme" <<<"$out" && ok "list: a file of record 2 whose lead is of the shape before 0.3.11 shows no purpose" || no "list of an old lead $lead: $out"
done
jq '.lead = {id:"bob", instance:"i-1", since:"2026-01-01T00:00:00Z"} | .purpose = "second theme"' "$T/c2.keep" > "$T/s/features/app-c2.json"
out=$($F list 2>&1); grep -q "feature/c2: .*second theme" <<<"$out" && ok "list: a lead of this release (an instance, no user, no host) keeps the purpose shown" || no "list of a lead of this release: $out"
# the marshal reads the file with Python's rules: an instance id with a trailing newline, or "record": 2.0, is not a record of this release, and the list agrees
jq '.lead = {id:"bob", instance:"i-1\n", since:"2026-01-01T00:00:00Z"} | .purpose = "second theme"' "$T/c2.keep" > "$T/s/features/app-c2.json"
out=$($F list 2>&1); { grep -q "feature/c2: .*no purpose recorded" <<<"$out" && ! grep -q "second theme" <<<"$out"; } && ok "list: an instance id with a trailing newline is not a lead of this release (no purpose shown)" || no "list of an instance with a newline: $out"
jq '.lead = {id:"bob", instance:"i-1", since:"2026-01-01T00:00:00Z"} | .purpose = "second theme"' "$T/c2.keep" | sed 's/"record": 2,/"record": 2.0,/' > "$T/s/features/app-c2.json"
grep -q '"record": 2.0,' "$T/s/features/app-c2.json" || no "setup: the record key was not rewritten as 2.0: $(cat "$T/s/features/app-c2.json")"
out=$($F list 2>&1); { grep -q "feature/c2: .*no purpose recorded" <<<"$out" && ! grep -q "second theme" <<<"$out"; } && ok "list: \"record\": 2.0 is not a record of this release (no purpose shown)" || no "list of record 2.0: $out"
# the list asks the marshal's own reader (lib/feature_purpose.py, marshal_store local_r2), not jq: jq 1.6 (Debian 12's) prints 2.0 as 2, so a test of the number through jq holds only on jq 1.7 or newer.
# A jq that is logged: no call of it may read a record file, and the result is the same
mkdir -p "$T/jqlog"; printf '#!/bin/sh\necho "$*" >> "%s/calls"\nexec %s "$@"\n' "$T/jqlog" "$(type -P jq)" > "$T/jqlog/jq"; chmod 755 "$T/jqlog/jq"
: > "$T/jqlog/calls"
out=$(PATH="$T/jqlog:$PATH" $F list 2>&1); { grep -q "feature/c2: .*no purpose recorded" <<<"$out" && ! grep -q "second theme" <<<"$out" && ! grep -q "app-c[12].json" "$T/jqlog/calls"; } && ok "list: record 2.0 shows no purpose without a jq reading the record files (the answer does not depend on the jq version)" || no "list of record 2.0 with a logged jq: $out / $(cat "$T/jqlog/calls")"
# the other shapes of a file that is no record of this release, and the two that are
cp "$T/c2.keep" "$T/s/features/app-c2.json"
for edit in 's/"record": 2,/"record": "2",/' 's/"record": 2,/"record": true,/' 's/"record": 2,/"record": 3,/' 's/"record": 2,/"record": 2.5,/' 's/"record": 2,//' 's/^{/not json {/'; do
  jq '.lead = {id:"bob", instance:"i-1", since:"2026-01-01T00:00:00Z"} | .purpose = "second theme"' "$T/c2.keep" | sed "$edit" > "$T/s/features/app-c2.json"
  out=$($F list 2>&1); { grep -q "feature/c2: .*no purpose recorded" <<<"$out" && ! grep -q "second theme" <<<"$out"; } && ok "list: a file edited with $edit is no record of this release (no purpose shown)" || no "list of a file edited with $edit: $out"
done
jq '.lead = null | .purpose = "second theme"' "$T/c2.keep" > "$T/s/features/app-c2.json"
out=$($F list 2>&1); grep -q "feature/c2: .*second theme" <<<"$out" && ok "list: a record of this release with no lead shows its purpose" || no "list of a record with no lead: $out"
jq '.lead = null | .purpose = ""' "$T/c2.keep" > "$T/s/features/app-c2.json"
out=$($F list 2>&1); grep -q "feature/c2: .*; no purpose recorded" <<<"$out" && ok "list: a record of this release with an empty purpose says no purpose recorded" || no "list of a record with an empty purpose: $out"
# a purpose that is not a string is printed as jq -r prints it (pretty, two-space indent, the keys in file order), as before the list asked the marshal's reader
for pv in '{"b":{"c":[1,2],"e":{}},"a":"café"}' '["x",{"y":null},[]]' '7'; do
  jq --argjson p "$pv" '.lead = null | .purpose = $p' "$T/c2.keep" > "$T/s/features/app-c2.json"
  want=$(jq -r .purpose "$T/s/features/app-c2.json"); out=$($F list 2>&1)
  [[ $out == *"behind develop; $want"* ]] && ok "list: a purpose of JSON type $(jq -r '.purpose | type' "$T/s/features/app-c2.json") is printed as jq -r prints it" || no "list of a purpose $pv: want '$want', got: $out"
done
cp "$T/c2.keep" "$T/s/features/app-c2.json"
$F verify c1 >/dev/null 2>&1; t=$($F finish --without-review c1 | tok); $F finish --without-review c1 --plan "$t" --approved go >/dev/null 2>&1
$F status c2 | grep -q "1 commit(s) ahead of develop, [1-9][0-9]* behind" && ok "after c1 landed, c2 is behind develop" || no "behind: $($F status c2)"
$F sync c2 >/dev/null 2>&1; rc=$?
[ $rc = 3 ] && ok "syncing develop into the feature reports the conflict (exit 3)" || no "sync rc=$rc"
cd2=$(ls -d "$T"/s/conflicts/app-feature-c2-sync 2>/dev/null)
[ -n "$cd2" ] && git -C "$cd2" diff --name-only --diff-filter=U | grep -qx clash.txt && ok "a worktree with the merge in progress is kept to resolve it in" || no "no resolution worktree"
f2=$(git -C "$R" rev-parse feature/c2)
$F sync c2 --resolved >/dev/null 2>&1 && no "an unresolved merge was accepted" || ok "--resolved refuses a merge that is not finished"
[ "$(git -C "$R" rev-parse feature/c2)" = "$f2" ] && ok "and the feature did not move" || no "moved"
echo "c1 and c2" > "$cd2/clash.txt"; git -C "$cd2" add clash.txt; git -C "$cd2" commit -q --no-edit
$F sync c2 --resolved >/dev/null 2>&1 && git -C "$R" merge-base --is-ancestor develop feature/c2 && [ "$(git -C "$R" show feature/c2:clash.txt)" = "c1 and c2" ] && ok "after resolving and committing, --resolved applies exactly that merge" || no "resolved: $($F sync c2 --resolved 2>&1)"
[ ! -d "$cd2" ] && ok "and the resolution worktree is gone" || no "worktree remains"
$F verify c2 >/dev/null 2>&1; t=$($F finish --without-review c2 | tok); $F finish --without-review c2 --plan "$t" --approved go >/dev/null 2>&1 && [ "$(git -C "$R" show develop:clash.txt)" = "c1 and c2" ] && ok "the resolved feature then lands in develop" || no "finish c2"
git -C "$R" worktree prune; [ -z "$(git -C "$R" worktree list | sed -n '2,$p')" ] && ok "no worktree is left behind" || no "left: $(git -C "$R" worktree list)"
# rerere in the repository: a conflict git would resolve from its cache is still a conflict the lead resolves, in the kept worktree (qargi merges with rerere off)
git -C "$R" config rerere.enabled true; git -C "$R" config rerere.autoupdate true   # autoupdate: git stages a file it resolved from the cache, so no path is left unmerged
$F start r1 >/dev/null 2>&1; $F start r2 >/dev/null 2>&1
for n in r1 r2; do w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "feature/$n"; echo "$n" > "$w/rr.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "$n"; git -C "$R" worktree remove --force "$w"; done
$F verify r1 >/dev/null 2>&1; t=$($F finish --without-review r1 | tok); $F finish --without-review r1 --plan "$t" --approved go >/dev/null 2>&1
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" feature/r2
# the merge is named as qargi names it (refs/heads/develop): git reuses a recorded resolution only for the same conflict markers
git -C "$w" merge -q refs/heads/develop >/dev/null 2>&1; echo "r1 and r2" > "$w/rr.txt"; git -C "$w" add rr.txt; git -C "$w" commit -q --no-edit; git -C "$R" worktree remove --force "$w"
[ -n "$(ls -A "$R/.git/rr-cache" 2>/dev/null)" ] && ok "setup: git recorded a resolution of the conflict in its rerere cache" || no "setup: no resolution in the rerere cache"
r2=$(git -C "$R" rev-parse feature/r2)
out=$($F sync r2 2>&1); rc=$?
[ $rc = 3 ] && ok "rerere on and a recorded resolution: the sync still reports the conflict (exit 3)" || no "rerere sync rc=$rc: $out"
grep -q "failed without a conflict" <<<"$out" && no "rerere: the merge was reported as failed without a conflict: $out" || ok "and it is not reported as failed without a conflict"
cdr=$(ls -d "$T"/s/conflicts/app-feature-r2-sync 2>/dev/null)
[ -n "$cdr" ] && git -C "$cdr" diff --name-only --diff-filter=U | grep -qx rr.txt && ok "and the worktree with the conflict in progress is kept (git did not resolve it from its cache)" || no "rerere: no conflict worktree: $out"
[ "$(git -C "$R" rev-parse feature/r2)" = "$r2" ] && ok "and the feature did not move" || no "rerere: the feature moved"
[ -z "$cdr" ] || git -C "$R" worktree remove --force "$cdr" >/dev/null 2>&1
git -C "$R" branch -D feature/r2 >/dev/null 2>&1; git -C "$R" config --unset rerere.enabled; git -C "$R" config --unset rerere.autoupdate; rm -rf "$R/.git/rr-cache"
git -C "$R" worktree prune
# develop moving on is caught before the finish, not as a surprise conflict: the run must have seen what develop holds
$F start d1 >/dev/null 2>&1; $F start d2 >/dev/null 2>&1
for n in d1 d2; do w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "feature/$n"; echo "$n" > "$w/other-$n.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "$n"; git -C "$R" worktree remove --force "$w"; done
$F verify d1 >/dev/null 2>&1; $F verify d2 >/dev/null 2>&1; t=$($F finish --without-review d1 | tok); $F finish --without-review d1 --plan "$t" --approved go >/dev/null 2>&1
dd0=$(git -C "$R" rev-parse develop); t=$($F finish --without-review d2 | tok)
out=$($F finish --without-review d2 --plan "$t" --approved go 2>&1) && no "a feature behind develop was finished" || ok "a feature that does not contain develop is refused (sync first)"
grep -q "feature sync d2" <<<"$out" && [ "$(git -C "$R" rev-parse develop)" = "$dd0" ] && ok "with the way forward named and develop unchanged" || no "message: $out"
grep -q "both changed" <<<"$out" && no "the d2 refusal named files although none overlap" || ok "a feature behind develop with no file both changed gets the plain refusal, not the list"
$F sync d2 >/dev/null 2>&1; $F verify d2 >/dev/null 2>&1; t=$($F finish --without-review d2 | tok); $F finish --without-review d2 --plan "$t" --approved go >/dev/null 2>&1 && ok "after sync and a fresh run it lands" || no "d2 after sync"
[ "$(jq -r .sha "$T/s/releases/app-develop.json")" = "$(git -C "$R" rev-parse develop)" ] && ok "the feature's run carries over to develop's new head" || no "no carry-over"
t=$($F finish --without-review d2 2>&1 | tok); $F start e1 >/dev/null 2>&1; $F verify e1 >/dev/null 2>&1
a1=$($F finish --without-review e1 | tok); $F finish --without-review e1 --keep --plan "$a1" --approved go >/dev/null 2>&1 && no "--keep applied with a plan made without it" || ok "the plan covers --keep"
$F finish --without-review e1 --keep >/dev/null 2>&1; git -C "$R" branch -D feature/e1 >/dev/null 2>&1
# behind develop with a file both sides changed: finish refuses before it makes a plan, names the files and sync, and changes nothing
$F start g1 >/dev/null 2>&1; $F start g2 >/dev/null 2>&1
for n in g1 g2; do w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "feature/$n"; echo "$n" > "$w/shared-g.txt"; echo "$n" > "$w/own-$n.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "$n"; git -C "$R" worktree remove --force "$w"; done
$F verify g1 >/dev/null 2>&1; $F verify g2 >/dev/null 2>&1; t=$($F finish --without-review g1 | tok); $F finish --without-review g1 --plan "$t" --approved go >/dev/null 2>&1
dg=$(git -C "$R" rev-parse develop); gg=$(git -C "$R" rev-parse feature/g2)
out=$($F finish --without-review g2 2>&1); rc=$?
[ $rc = 1 ] && grep -q "^  shared-g.txt$" <<<"$out" && ! grep -q "own-g" <<<"$out" && grep -q "qargi feature sync g2 first" <<<"$out" && ok "finish of a feature behind develop that shares a changed file refuses (exit 1), lists that file and says to sync first" || no "overlap refusal rc=$rc: $out"
t=$(tok <<<"$out"); [ -z "$t" ] && [ "$(git -C "$R" rev-parse develop)" = "$dg" ] && [ "$(git -C "$R" rev-parse feature/g2)" = "$gg" ] && ok "and no plan is made and nothing moved" || no "overlap refusal changed something"
git -C "$R" branch -D feature/g2 >/dev/null 2>&1

# --- a release
release_stop() { no "$1"; exit 1; }
# Save the command output for assertions and show it if a prerequisite fails.
release_ok() {
  out=$("$@" 2>&1) || release_stop "$*: rc=$? $out"
}
release_plan() {
  release_ok $REL "$@"
  t=$(tok <<<"$out")
  [ -n "$t" ] || release_stop "$* gave no plan token: $out"
}
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" develop; echo late > "$w/late.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "a commit straight on develop"; git -C "$R" update-ref refs/heads/develop "$(git -C "$w" rev-parse HEAD)"; git -C "$R" worktree remove --force "$w"
rstart 0.2.0 >/dev/null 2>&1 && no "a release started from an unverified develop" || ok "a release does not start before develop's head passed the whole suite"
release_ok $REL verify 0.2.0
ok "verify runs on develop's head before the release exists"
echo 'false' > "$T/cmd"; jq '.test_command = "true # changed"' "$T/c/projects/app.json" > "$T/c/projects/app.new" && mv "$T/c/projects/app.new" "$T/c/projects/app.json"
rstart 0.2.0 >/dev/null 2>&1 && no "a run made with another test command was accepted" || ok "a run made with a different test command no longer counts"
jq '.test_command = "true"' "$T/c/projects/app.json" > "$T/c/projects/app.new" && mv "$T/c/projects/app.new" "$T/c/projects/app.json"
# the plan gate: no token, no branch; the plan names the branch, its base, the commit and the files; a token and the words apply it and leave an audit line
release_plan start 0.2.0 --date 2026-01-02
[ -n "$t" ] && grep -q "create release/0.2.0 from develop (at $(git -C "$R" rev-parse --short develop))" <<<"$out" && grep -q 'one commit "Bumped version number to 0.2.0"' <<<"$out" \
  && grep -q "^files the commit changes: CHANGELOG.md, VERSION$" <<<"$out" && grep -q -- "--date 2026-01-02 --plan $t --approved" <<<"$out" \
  && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "release start without a token prints the plan and a token and creates nothing" || no "start plan: $out"
! grep -q '"release:start"' "$T/s/audit.log" 2>/dev/null && ok "the plan writes no audit line" || no "audit line before the apply"
out=$($REL start 0.2.0 --date 2026-01-02 --plan "$t" 2>&1); rc=$?
[ -n "$(tok <<<"$out")" ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "a token without the approval is the plan again and creates nothing" || no "token alone: rc=$rc $out"
out=$($REL start 0.2.0 --date 2026-01-02 --plan 000000000000 --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "a wrong token is refused and creates nothing" || no "wrong token: rc=$rc $out"
out=$($REL start 0.2.0 --date 2026-01-03 --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "the token is of the plan: another date is another plan" || no "date changed: rc=$rc $out"
release_ok $REL start 0.2.0 --date 2026-01-02 --plan "$t" --approved "go on with 0.2.0"
[ "$(jq -rs '[.[] | select(.verb == "release:start")] | map(.detail + "|" + .approved) | join(",")' "$T/s/audit.log")" = "app release/0.2.0|go on with 0.2.0" ] && ok "the apply writes the audit line (verb, project and branch, the words)" || no "audit: $(cat "$T/s/audit.log")"
[ "$(git -C "$R" show release/0.2.0:VERSION)" = 0.2.0 ] && git -C "$R" show release/0.2.0:CHANGELOG.md | grep -q '^## \[0.2.0\] - 2026-01-02' && ok "start cuts release/VERSION; the first commit bumps VERSION and dates the changelog" || release_stop "start: $out $($REL status 0.2.0 2>&1)"
[ "$(git -C "$R" log -1 --format=%s release/0.2.0)" = "Bumped version number to 0.2.0" ] && [ "$(git -C "$R" rev-parse release/0.2.0~1)" = "$(git -C "$R" rev-parse develop)" ] && ok "it is one commit on develop's head" || no "bump commit"
release_plan push 0.2.0
! git -C "$T/origin.git" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "the push plan pushes nothing" || no "pushed on plan"
grep -qx "push: yes, to origin/release/0.2.0 (no other branch is pushed; a plain push, never forced)" <<<"$out" && grep -qx "merge into: master, by the pull request this push opens or updates (finish merges it later)" <<<"$out" \
  && ok "the push plan says what is pushed (origin/release/0.2.0) and that master is the merge destination" || no "push plan facts: $out"
release_ok $REL push 0.2.0 --plan "$t" --approved go
git -C "$T/origin.git" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && grep -q "pr create --base master --head release/0.2.0" "$T/gh.log" && ok "push publishes the branch and opens the pull request into master" || release_stop "push: $out $(cat "$T/gh.log")"
# An approval from before the change must also stop for the same reason.
release_plan finish 0.2.0
prior=$t
finish_blocked() {
  local code=$1 detail=$2
  shift 2
  out=$($REL finish 0.2.0 "$@" 2>&1); rc=$?
  [ "$rc" = 1 ] && [ -z "$(tok <<<"$out")" ] &&
    grep -Fq "\"code\":\"$code\"" <<<"$out" && grep -Fq "\"detail\":\"$detail\"" <<<"$out" ||
    release_stop "expected $code ($detail) for finish $*: rc=$rc $out"
}
rb=$(git -C "$R" rev-parse release/0.2.0) || release_stop "missing release/0.2.0"
w=$(mktemp -d "$T/w.XXXXXX") && git -C "$R" worktree add -q --detach "$w" release/0.2.0 &&
  echo untested > "$w/untested.txt" && git -C "$w" add -A && git -C "$w" commit -q -m "never seen by CI" &&
  git -C "$R" update-ref refs/heads/release/0.2.0 "$(git -C "$w" rev-parse HEAD)" &&
  git -C "$R" worktree remove --force "$w" || release_stop "could not create the untested release head"
m0=$(git -C "$R" rev-parse master)
finish_blocked release-pr-identity phase=plan
grep -Fq "the pull request identity of release/0.2.0 is not valid: wrong pull request head commit" <<<"$out" &&
  ok "a head that differs from what was pushed is refused" || release_stop "untested head: rc=$rc $out"
finish_blocked release-pr-identity phase=plan --plan "$prior" --approved go
git -C "$R" update-ref refs/heads/release/0.2.0 "$rb" || release_stop "could not restore the pushed release head"
echo fail > "$T/ci" || release_stop "could not set failing CI"
finish_blocked release-pr-checks "phase=plan checks=failing"
grep -Fq "checks of the pull request of release/0.2.0 are failing" <<<"$out" &&
  grep -qx "  check ci: fail" <<<"$out" && ok "failing CI checks stop the finish" || release_stop "failing CI: rc=$rc $out"
finish_blocked release-pr-checks "phase=plan checks=failing" --plan "$prior" --approved go
[ "$(git -C "$R" rev-parse master)" = "$m0" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "and nothing was merged or tagged" || release_stop "partial finish: $out"
rm "$T/ci" || release_stop "could not clear failing CI"
release_plan finish 0.2.0
ok "the passing finish plan supplies a fresh token"
grep -qx "merge into: master (tag 0.2.0 on the merge commit), then the tag into develop" <<<"$out" && grep -qx "push: yes, to origin/master, origin/develop and the tag 0.2.0 (all or none)" <<<"$out" \
  && ok "the finish plan names the merge destinations and the pushes (master, develop and the tag)" || no "finish plan facts: $out"
wrong=$($REL finish 0.2.0 --plan 000000000000 --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'plan-stale' <<<"$wrong" && ok "a wrong plan token is refused" || release_stop "wrong token: rc=$rc $wrong"
rs=$(git -C "$R" rev-parse release/0.2.0)
release_ok $REL finish 0.2.0 --plan "$t" --approved go
[ "$(git -C "$R" cat-file -t 0.2.0)" = tag ] && [ "$(git -C "$R" rev-parse "0.2.0^{commit}")" = "$(git -C "$R" rev-parse master)" ] && ok "finish tags master with an annotated tag" || release_stop "finish tag: $out"
git -C "$R" merge-base --is-ancestor "$rs" develop && git -C "$R" merge-base --is-ancestor "$rs" master && ok "the release is merged into both master and develop" || no "no back-merge"
[ "$(git -C "$R" show master:VERSION)" = 0.2.0 ] && ok "master carries the released version" || no "master VERSION"
! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ! git -C "$T/origin.git" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "the release branch is deleted locally and on origin" || no "branch kept"
[ "$(git -C "$T/origin.git" rev-parse master)" = "$(git -C "$R" rev-parse master)" ] && git -C "$T/origin.git" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "master, develop and the tag are pushed" || no "push all"
rstart 0.2.0 >/dev/null 2>&1 && no "a tag that exists was reused" || ok "a released version cannot be started again"

# --- a hotfix goes into the open release branch when there is one; the version conflict the model warns about is resolved
release_ok $REL verify 0.3.0
release_ok rstart 0.3.0 --allow-empty-notes
out=$($REL start 0.2.1 --hotfix --allow-empty-notes 2>&1)
grep -q "create hotfix/0.2.1 from master" <<<"$out" && grep -q -- "qargi release start 0.2.1 --hotfix --allow-empty-notes --plan $(tok <<<"$out") --approved" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/hotfix/0.2.1 >/dev/null && ok "a hotfix start prints its plan from master and its apply line too" || no "hotfix plan: $out"
release_ok rstart 0.2.1 --hotfix --allow-empty-notes
[ "$(git -C "$R" rev-parse hotfix/0.2.1~1)" = "$(git -C "$R" rev-parse master)" ] && ok "a hotfix is cut from master" || release_stop "hotfix start: $out"
w=$(mktemp -d "$T/w.XXXXXX") && git -C "$R" worktree add -q "$w" hotfix/0.2.1 || release_stop "hotfix worktree"
echo fix > "$w/fix.txt" &&
  awk '/^## \[0[.]2[.]1\]/ { print; print ""; print "- the fix"; next } { print }' "$w/CHANGELOG.md" > "$w/CL.new" &&
  mv "$w/CL.new" "$w/CHANGELOG.md" && git -C "$w" add -A && git -C "$w" commit -q -m "the fix" &&
  git -C "$R" worktree remove --force "$w" || release_stop "could not prepare the hotfix"
release_plan push 0.2.1 --hotfix
release_ok $REL push 0.2.1 --hotfix --plan "$t" --approved go
d2=$(git -C "$R" rev-parse develop); r2=$(git -C "$R" rev-parse release/0.3.0); m2=$(git -C "$R" rev-parse master)
release_plan finish 0.2.1 --hotfix
out=$($REL finish 0.2.1 --hotfix --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 3 ] && [ "$(git -C "$R" rev-parse master)" = "$m2" ] && [ "$(git -C "$R" rev-parse release/0.3.0)" = "$r2" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.1 >/dev/null && ok "the version conflict stops the finish with nothing moved and nothing tagged" || release_stop "hotfix conflict rc=$rc: $out"
cd3=$T/s/conflicts/app-hotfix-0.2.1-into-release_0.3.0
[ -d "$cd3" ] || release_stop "missing $cd3: $out"
git -C "$cd3" diff --name-only --diff-filter=U | grep -qx VERSION && ok "the conflicted files are named (VERSION)" || release_stop "files: $(git -C "$cd3" status --short 2>&1)"
echo 0.3.0 > "$cd3/VERSION"; keep_hotfix_section "$cd3" 0.2.1; git -C "$cd3" add -A; git -C "$cd3" commit -q --no-edit
hout=$($REL finish 0.2.1 --hotfix --resolved --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R" cat-file -e release/0.3.0:fix.txt 2>/dev/null && [ "$(git -C "$R" show release/0.3.0:VERSION)" = 0.3.0 ] && [ "$(git -C "$R" rev-parse develop)" = "$d2" ] && ok "resolved, the hotfix lands in the open release branch and not in develop" || release_stop "hotfix resolved rc=$rc: $hout"
git -C "$R" show master:fix.txt >/dev/null 2>&1 && git -C "$R" rev-parse -q --verify refs/tags/0.2.1 >/dev/null && ok "and in master, tagged" || no "hotfix master"

# --- two conflicting merges in one finish are each resolved once; a forgotten --resolved does not destroy a resolution
release_ok $REL verify 0.4.0
release_ok rstart 0.4.0 --allow-empty-notes
release_plan push 0.4.0
release_ok $REL push 0.4.0 --plan "$t" --approved go
side() {
  local w
  w=$(mktemp -d "$T/w.XXXXXX") && git -C "$R" worktree add -q --detach "$w" "$1" &&
    echo "$2" > "$w/VERSION" && git -C "$w" add -A && git -C "$w" commit -q -m "$2" &&
    git -C "$R" update-ref "refs/heads/$1" "$(git -C "$w" rev-parse HEAD)" &&
    git -C "$R" worktree remove --force "$w" || release_stop "could not prepare $1 conflict"
}
side master master-side; side develop develop-side
release_plan finish 0.4.0
out=$($REL finish 0.4.0 --plan "$t" --approved go 2>&1); rc=$?
cm=$T/s/conflicts/app-release-0.4.0-into-master
[ $rc = 3 ] && [ -d "$cm" ] && ok "the first conflict (master) exits 3 with a worktree to resolve it in" || release_stop "master conflict rc=$rc: $out"
# CHANGELOG.md conflicts here too (master has the section of the hotfix above, which release/0.4.0 lacks): the release branch's is the one released, so it is taken; one
# committed with the conflict markers in the section of 0.4.0 is refused by finish, as that section would not be the release branch's
echo 0.4.0 > "$cm/VERSION"; git -C "$cm" checkout -q --theirs CHANGELOG.md 2>/dev/null; git -C "$cm" add -A; git -C "$cm" commit -q --no-edit; msha=$(git -C "$cm" rev-parse HEAD)
out=$($REL finish 0.4.0 --resolved --plan "$t" --approved go 2>&1); rc=$?
cd4=$T/s/conflicts/app-release-0.4.0-into-develop
[ $rc = 3 ] && [ -d "$cd4" ] && [ -f "$cm.done" ] && ok "after resolving master, the develop merge conflicts next and the first resolution is kept" || release_stop "second conflict rc=$rc: $out"
$REL finish 0.4.0 --plan "$t" --approved go >/dev/null 2>&1 && no "a rerun without --resolved went through" || ok "a rerun without --resolved is refused"
[ -d "$cd4" ] && ok "and does not destroy the waiting resolution" || release_stop "resolution destroyed"
echo 0.4.0 > "$cd4/VERSION"; git -C "$cd4" add -A; git -C "$cd4" commit -q --no-edit
fout=$($REL finish 0.4.0 --resolved --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$R" rev-parse master)" = "$msha" ] && ok "both resolved merges are used, each resolved once" || no "final rc=$rc: $fout"
[ ! -f "$cm.done" ] && [ "$(git -C "$T/origin.git" rev-parse master)" = "$msha" ] && git -C "$T/origin.git" rev-parse -q --verify refs/tags/0.4.0 >/dev/null && ok "pushed together with the tag, and the bookkeeping is cleared" || no "push/bookkeeping"
# a refused push changes nothing (a fresh repository, so no earlier history interferes)
R2=$T/app2; git init -q -b master "$R2"; git init -q --bare "$T/origin2.git"
echo 0.1.0 > "$R2/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$R2/CHANGELOG.md"
git -C "$R2" add -A && git -C "$R2" commit -q -m one && git -C "$R2" branch develop && git -C "$R2" remote add origin "$T/origin2.git" && git -C "$R2" push -q origin master develop
git -C "$R2" checkout -q -b parked
jq -n --arg p "$R2" '{schema:1, project:"app2", methodology:"gitflow", repo:{url:"https://github.com/acme/app2", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app2.json"
export QARGI_PROJECT=app2
$REL verify 0.5.0 >/dev/null 2>&1; rstart 0.5.0 >/dev/null 2>&1; t=$($REL push 0.5.0 | tok); $REL push 0.5.0 --plan "$t" --approved go >/dev/null 2>&1
printf '#!/bin/sh\necho rejected >&2\nexit 1\n' > "$T/origin2.git/hooks/pre-receive"; chmod +x "$T/origin2.git/hooks/pre-receive"
m5=$(git -C "$R2" rev-parse master); t=$($REL finish 0.5.0 | tok)
fout=$($REL finish 0.5.0 --plan "$t" --approved go 2>&1) && no "finished with a rejected push" || ok "a rejected push fails the finish"
grep -q "origin may hold the release anyway" <<<"$fout" && ! grep -q "nothing was changed locally or on origin" <<<"$fout" && ok "and says that origin may hold the release (a push that fails may still have reached it), not that nothing changed" || no "message: $fout"
[ "$(git -C "$R2" rev-parse master)" = "$m5" ] && git -C "$R2" rev-parse -q --verify refs/tags/0.5.0 >/dev/null && git -C "$R2" rev-parse -q --verify refs/heads/release/0.5.0 >/dev/null && ok "no branch moved locally and the release branch stays; the local tag is kept, with the record of the finish, for the re-run to settle" || no "partial state"
[ "$(git -C "$T/origin2.git" rev-parse master)" = "$m5" ] && ok "and nothing reached origin (the push is all or none)" || no "origin changed"
rm "$T/origin2.git/hooks/pre-receive"
fout=$($REL finish 0.5.0 --plan "$t" --approved go 2>&1) && ok "so it can simply be run again" || no "rerun after push failure: $fout"
[ "$(git -C "$T/origin2.git" rev-parse master)" = "$(git -C "$R2" rev-parse master)" ] && git -C "$T/origin2.git" rev-parse -q --verify refs/tags/0.5.0 >/dev/null && ok "and then master and the tag are on origin" || no "after rerun"
# --- refusals exit non-zero; what is pushed is read from the live remote, not from stale tracking refs
R3=$T/app3; O3=$T/origin3.git; U3=file://$T/origin3.git; git init -q -b master "$R3"; git init -q --bare "$O3"
echo 0.1.0 > "$R3/VERSION"; git -C "$R3" add -A && git -C "$R3" commit -q -m one && git -C "$R3" branch develop && git -C "$R3" remote add origin "$O3" && git -C "$R3" push -q origin master develop
git -C "$R3" checkout -q -b parked
jq -n --arg p "$R3" '{schema:1, project:"app3", methodology:"gitflow", repo:{url:"https://github.com/acme/app3", path:$p, long_lived:["master","develop"]}}' > "$T/c/projects/app3.json"
export QARGI_PROJECT=app3
$F start v1 >/dev/null 2>&1
out=$($F verify v1 2>&1); rc=$?
[ $rc != 0 ] && grep -q "no test_command" <<<"$out" && ok "feature verify with no test_command refuses with a non-zero exit" || no "feature verify refusal rc=$rc: $out"
out=$($REL verify 0.1.1 2>&1); rc=$?
[ $rc != 0 ] && grep -q "no test_command" <<<"$out" && ok "release verify with no test_command refuses with a non-zero exit" || no "release verify refusal rc=$rc: $out"
$F verify nosuch >/dev/null 2>&1; rc1=$?; $REL verify 0.1.1 --hotfix >/dev/null 2>&1; rc2=$?
[ $rc1 != 0 ] && [ $rc2 != 0 ] && ok "the other verify refusals (no branch, no test_command) exit non-zero too" || no "refusals rc=$rc1,$rc2"
jq '.test_command = "false"' "$T/c/projects/app3.json" > "$T/c/projects/app3.new" && mv "$T/c/projects/app3.new" "$T/c/projects/app3.json"
$F verify v1 >/dev/null 2>&1; rc1=$?; $REL verify 0.1.1 >/dev/null 2>&1; rc2=$?
[ $rc1 = 1 ] && [ $rc2 = 1 ] && ok "a suite that fails keeps its exit code (1)" || no "failing suite rc=$rc1,$rc2"
jq '.test_command = "true"' "$T/c/projects/app3.json" > "$T/c/projects/app3.new" && mv "$T/c/projects/app3.new" "$T/c/projects/app3.json"
# develop is sent to origin by a file:// URL (not the remote's own), so refs/remotes/origin/develop stays where it was: only the live remote knows
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R3" worktree add -q --detach "$w" develop; echo more > "$w/more.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "pushed develop"
git -C "$R3" update-ref refs/heads/develop "$(git -C "$w" rev-parse HEAD)"; git -C "$R3" worktree remove --force "$w"
git -C "$R3" push -q "$U3" develop; d3=$(git -C "$R3" rev-parse --short develop)
[ "$(git -C "$R3" rev-parse origin/develop)" != "$(git -C "$R3" rev-parse develop)" ] && ok "(setup) the tracking ref of origin/develop is stale" || no "setup: tracking ref is fresh"
out=$($F status v1 2>&1)
grep -q "origin develop: remote $d3, local $d3 (same)" <<<"$out" && ok "feature status reads the live remote: develop is pushed" || no "feature status: $out"
grep -q "origin feature/v1: not on origin" <<<"$out" && ok "and says a feature branch is not on origin" || no "feature status v1: $out"
git -C "$R3" push -q "$U3" develop:refs/heads/feature/v1
git -C "$R3" update-ref refs/heads/feature/v1 "$(git -C "$R3" rev-parse develop~1)"
out=$($F status v1 2>&1)
grep -q "origin feature/v1: remote $d3, local .* (local is 0 ahead, 1 behind)" <<<"$out" && ok "a branch that differs shows both tips and the distance" || no "feature status differs: $out"
$REL verify 0.1.1 >/dev/null 2>&1
out=$(rstart 0.1.1 --allow-empty-notes 2>&1; $REL push 0.1.1 2>&1)
grep -q "origin release/0.1.1: not on origin" <<<"$out" && ok "the release push plan says where the branch is on origin" || no "release push plan: $out"
git -C "$R3" push -q "$U3" release/0.1.1; r3=$(git -C "$R3" rev-parse --short release/0.1.1)
out=$($REL status 0.1.1 2>&1)
grep -q "origin release/0.1.1: remote $r3, local $r3 (same)" <<<"$out" && grep -q "origin develop: remote $d3, local $d3 (same)" <<<"$out" && ok "release status reads the live remote for the branch and for develop" || no "release status: $out"
out=$($REL finish 0.1.1 2>&1)
grep -q "origin master: remote" <<<"$out" && grep -q "origin develop: remote $d3" <<<"$out" && ok "the release finish plan shows the live remote tips" || no "release finish plan: $out"
git -C "$R3" remote set-url origin "$T/nonexistent.git"
out=$($F status v1 2>&1); rc=$?
[ $rc = 0 ] && grep -q "origin develop: remote not checked (" <<<"$out" && ok "an unreachable origin is reported as 'remote not checked (reason)' and status still succeeds" || no "unreachable feature status rc=$rc: $out"
out=$($REL status 0.1.1 2>&1); rc=$?
[ $rc = 0 ] && grep -q "remote not checked (" <<<"$out" && ok "so does release status" || no "unreachable release status rc=$rc: $out"
out=$($F start unreach 2>&1); rc=$?
[ $rc = 0 ] && grep -q "remote not checked (" <<<"$out" && git -C "$R3" rev-parse -q --verify refs/heads/feature/unreach >/dev/null && ok "an unreachable origin does not stop feature start (it says so)" || no "unreachable start rc=$rc: $out"
git -C "$R3" remote set-url origin "$O3"

# --- feature start refuses a name that origin already has (asked live), unless the local branch exists
git -C "$R3" push -q "$U3" develop:refs/heads/feature/theirs
! git -C "$R3" rev-parse -q --verify refs/remotes/origin/feature/theirs >/dev/null && ok "(setup) feature/theirs is on origin and not in the tracking refs" || no "setup: theirs is tracked"
out=$($F start theirs 2>&1); rc=$?
[ $rc != 0 ] && grep -q "origin already has feature/theirs" <<<"$out" && ! git -C "$R3" rev-parse -q --verify refs/heads/feature/theirs >/dev/null && ok "feature start refuses a branch that exists only on origin and creates nothing" || no "start theirs rc=$rc: $out"
out=$($F start v1 2>&1); rc=$?
[ $rc != 0 ] && grep -q "feature/v1 exists already" <<<"$out" && ok "an existing local branch keeps its message even when origin has it too" || no "start v1 rc=$rc: $out"
git -C "$R3" fetch -q origin; git -C "$R3" push -q "$U3" --delete feature/theirs
out=$($F start theirs 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R3" rev-parse -q --verify refs/heads/feature/theirs >/dev/null && ok "a stale tracking ref of a branch that is gone from origin does not block the start" || no "start after delete rc=$rc: $out"
# --- a marshal that refuses the start with a code the owner must act on (here the switch of 0.3.10) stops it before the branch is made
mkdir -p "$T/s/marshal"; printf '{"backend": "refs", "remote": "origin", "enabled_at": "2026-01-01T00:00:00Z", "words": "w", "integrity": "advisory"}\n' > "$T/s/marshal/app3.enabled"
out=$($F start oldsw 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the marshal switch of app3 was written before 0.3.11" <<<"$out" && grep -q "feature start oldsw is refused: the marshal refused it" <<<"$out" && ! grep -q "was not written" <<<"$out" && ! git -C "$R3" rev-parse -q --verify refs/heads/feature/oldsw >/dev/null && ok "feature start with a switch of 0.3.10: the marshal's own refusal, exit 1, and no branch is made" || no "start with an old switch rc=$rc: $out"
rm -f "$T/s/marshal/app3.enabled"
out=$($F start oldsw 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R3" rev-parse -q --verify refs/heads/feature/oldsw >/dev/null && ok "and the same start goes through once the switch is gone" || no "start without the old switch rc=$rc: $out"
# --- the parking branch: the main checkout rests on it, qargi moves develop under it and fast-forwards it
R5=$T/app5; O5=$T/origin5.git; git init -q -b master "$R5"; git init -q --bare "$O5"
echo 0.1.0 > "$R5/VERSION"; git -C "$R5" add -A && git -C "$R5" commit -q -m one && git -C "$R5" branch develop && git -C "$R5" remote add origin "$O5" && git -C "$R5" push -q origin master develop
git -C "$R5" checkout -q develop
jq -n --arg p "$R5" '{schema:1, project:"app5", methodology:"gitflow", repo:{url:"https://github.com/acme/app5", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app5.json"
export QARGI_PROJECT=app5
feat() { # name: a verified feature with one commit
  $F start "$1" >/dev/null 2>&1; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R5" worktree add -q "$w" "feature/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "feature $1"; git -C "$R5" worktree remove --force "$w"; $F verify "$1" >/dev/null 2>&1
}
feat p1; t=$($F finish --without-review p1 | tok)
out=$($F finish --without-review p1 --plan "$t" --approved go 2>&1) && no "develop was moved under the main checkout" || { grep -q "git -C $R5 switch -c scratch develop" <<<"$out" && ok "a branch held by the main checkout is refused with the parking branch to switch to" || no "message: $out"; }
mkdir -p "$R5/.agents" "$R5/.codex"; echo settings > "$R5/.agents/config"; chmod 600 "$R5/.agents/config"; ln -s ../.agents/config "$R5/.codex/link"
out=$($F park 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$R5" branch --show-current)" = scratch ] && [ "$(git -C "$R5" rev-parse scratch)" = "$(git -C "$R5" rev-parse develop)" ] && [ -z "$(git -C "$R5" status --porcelain --untracked-files=no)" ] && ok "park creates the parking branch at develop with clean tracked files" || no "park rc=$rc: $out"
echo wip >> "$R5/VERSION"
out=$($F park 2>&1) && no "park accepted a dirty tree" || { grep -q "uncommitted changes" <<<"$out" && ok "park refuses a dirty main checkout" || no "dirty message: $out"; }
git -C "$R5" add VERSION
out=$($F park 2>&1) && no "park accepted staged changes" || { grep -q "uncommitted changes" <<<"$out" && ok "park refuses staged changes" || no "staged message: $out"; }
git -C "$R5" restore --staged --worktree VERSION
git -C "$R5" switch -q develop; git -C "$R5" switch -q -c other; git -C "$R5" switch -q scratch
git -C "$R5" commit -q --allow-empty -m "kept on scratch"
out=$($F park 2>&1) && no "park discarded commits of the parking branch" || { grep -q "kept on scratch" <<<"$out" && grep -q "agent task" <<<"$out" && ok "park refuses a parking branch with commits develop lacks, lists them and says what to do" || no "ahead message: $out"; }
[ "$(git -C "$R5" log -1 --format=%s scratch)" = "kept on scratch" ] && ok "and the branch is untouched" || no "scratch changed"
git -C "$R5" switch -q other
out=$($F finish --without-review p1 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && grep -q "parking branch scratch: not advanced (the main checkout is on other)" <<<"$out" && ok "after a finish, a main checkout elsewhere gets one line saying the parking branch was left" || no "finish rc=$rc: $out"
git -C "$R5" switch -q scratch
feat p2; t=$($F finish --without-review p2 | tok)
out=$($F finish --without-review p2 --plan "$t" --approved go 2>&1)
grep -q "parking branch scratch: not advanced (scratch has 1 commit(s) that develop lacks)" <<<"$out" && ok "a parking branch with commits of its own is not advanced (and the line says so)" || no "ahead finish: $out"
git -C "$R5" reset -q --hard develop
feat p3; t=$($F finish --without-review p3 | tok); d_old=$(git -C "$R5" rev-parse develop)
echo dirty >> "$R5/VERSION"
out=$($F finish --without-review p3 --plan "$t" --approved go 2>&1)
grep -q "parking branch scratch: not advanced (the main checkout has uncommitted changes)" <<<"$out" && [ "$(git -C "$R5" rev-parse scratch)" = "$d_old" ] && ok "a dirty main checkout is not touched" || no "dirty finish: $out"
git -C "$R5" restore VERSION; git -C "$R5" merge -q --ff-only develop
feat p4; t=$($F finish --without-review p4 | tok)
out=$($F finish --without-review p4 --plan "$t" --approved go 2>&1)
grep -q "parking branch scratch: fast-forwarded to develop" <<<"$out" && [ "$(git -C "$R5" rev-parse scratch)" = "$(git -C "$R5" rev-parse develop)" ] && [ "$(cat "$R5/.agents/config")" = settings ] && [ "$(stat -c %a "$R5/.agents/config")" = 600 ] && [ "$(readlink "$R5/.codex/link")" = ../.agents/config ] && ok "parking preserves untracked runtime files, modes and symlinks through park and follow" || no "ff finish: $out"
# Both ignored and untracked collisions must block checkout -B and merge --ff-only.
for kind in ignored untracked; do
  path="collision-$kind"; [ "$kind" != ignored ] || printf '%s\n' "$path" >> "$R5/.git/info/exclude"
  feat "park-$kind"; t=$($F finish --without-review "park-$kind" | tok)
  w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R5" worktree add -q "$w" "feature/park-$kind"
  echo tracked > "$w/$path"; git -C "$w" add -f "$path"; git -C "$w" commit -q -m "add $path"; git -C "$R5" worktree remove --force "$w"
  $F verify "park-$kind" >/dev/null 2>&1; t=$($F finish --without-review "park-$kind" | tok)
  echo user > "$R5/$path"; chmod 600 "$R5/$path"; d_old=$(git -C "$R5" rev-parse scratch)
  out=$($F finish --without-review "park-$kind" --plan "$t" --approved go 2>&1); rc=$?
  [ $rc = 0 ] && grep -q 'parking branch scratch: not advanced (the fast-forward failed)' <<<"$out" && [ "$(git -C "$R5" rev-parse scratch)" = "$d_old" ] && [ "$(git -C "$R5" rev-parse develop)" != "$d_old" ] && [ "$(cat "$R5/$path")" = user ] && [ "$(stat -c %a "$R5/$path")" = 600 ] && ok "follow preserves $kind collision and finished integration" || no "follow $kind rc=$rc: $out"
  out=$($F park 2>&1); rc=$?
  [ $rc != 0 ] && grep -q "could not check out scratch" <<<"$out" && [ "$(git -C "$R5" rev-parse scratch)" = "$d_old" ] && [ "$(git -C "$R5" branch --show-current)" = scratch ] && [ -z "$(git -C "$R5" status --porcelain --untracked-files=no)" ] && [ "$(cat "$R5/$path")" = user ] && [ "$(stat -c %a "$R5/$path")" = 600 ] && ok "park refuses $kind collision and preserves branch" || no "park $kind rc=$rc: $out"
  rm "$R5/$path"; git -C "$R5" merge -q --ff-only develop
done
# A parent-directory symlink to an ignored directory must not be replaced by a tracked directory.
feat park-link; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R5" worktree add -q "$w" feature/park-link
mkdir "$w/linkdir"; echo tracked > "$w/linkdir/file"; git -C "$w" add linkdir/file; git -C "$w" commit -q -m 'add link directory'; git -C "$R5" worktree remove --force "$w"
$F verify park-link >/dev/null 2>&1; t=$($F finish --without-review park-link | tok)
mkdir "$R5/ignored-dir"; echo user > "$R5/ignored-dir/file"; printf 'ignored-dir/\n' >> "$R5/.git/info/exclude"; ln -s ignored-dir "$R5/linkdir"
d_old=$(git -C "$R5" rev-parse scratch); out=$($F finish --without-review park-link --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && grep -q 'parking branch scratch: not advanced (the fast-forward failed)' <<<"$out" && [ "$(git -C "$R5" rev-parse scratch)" = "$d_old" ] && [ "$(git -C "$R5" branch --show-current)" = scratch ] && [ "$(readlink "$R5/linkdir")" = ignored-dir ] && [ "$(cat "$R5/ignored-dir/file")" = user ] && [ -z "$(git -C "$R5" status --porcelain --untracked-files=no)" ] && ok "follow preserves a parent symlink and ignored directory" || no "follow symlink rc=$rc: $out"
out=$($F park 2>&1); rc=$?
[ $rc != 0 ] && grep -q 'could not check out scratch' <<<"$out" && [ "$(git -C "$R5" rev-parse scratch)" = "$d_old" ] && [ "$(git -C "$R5" branch --show-current)" = scratch ] && [ "$(readlink "$R5/linkdir")" = ignored-dir ] && [ "$(cat "$R5/ignored-dir/file")" = user ] && ok "park refuses the parent symlink collision" || no "park symlink rc=$rc: $out"
rm "$R5/linkdir"; git -C "$R5" merge -q --ff-only develop
[ -z "$(git -C "$O5" for-each-ref refs/heads/scratch)" ] && ok "the parking branch is never pushed" || no "scratch pushed"
$F park >/dev/null 2>&1 && jq '.repo.parking_branch = "rest"' "$T/c/projects/app5.json" > "$T/c/projects/app5.new" && mv "$T/c/projects/app5.new" "$T/c/projects/app5.json" && $F park >/dev/null 2>&1 && [ "$(git -C "$R5" branch --show-current)" = rest ] && ok "repo.parking_branch names another branch" || no "custom parking branch"
# a develop that carries a draft (.qargi-drafts/, here a commit made on it by hand) is never followed by the parking branch, which is not an agent branch: a finish
# leaves it where it was with a line that names the path, and park refuses (draft-not-mergeable) before the ref moves, for a new parking branch too
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R5" worktree add -q --detach "$w" develop
mkdir -p "$w/.qargi-drafts/skills/x"; echo draft > "$w/.qargi-drafts/skills/x/SKILL.md"; git -C "$w" add -A; git -C "$w" commit -q -m "a draft on develop by hand"
git -C "$R5" update-ref refs/heads/develop "$(git -C "$w" rev-parse HEAD)"; git -C "$R5" worktree remove --force "$w"
feat p5; t=$($F finish --without-review p5 | tok); d_old=$(git -C "$R5" rev-parse rest)
out=$($F finish --without-review p5 --plan "$t" --approved go 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "parking branch rest: not advanced (develop adds 1 path(s) under .qargi-drafts/ that rest lacks (.qargi-drafts/skills/x/SKILL.md)" <<<"$out" \
  && [ "$(git -C "$R5" rev-parse rest)" = "$d_old" ] && [ ! -e "$R5/.qargi-drafts" ]; } \
  && ok "a finish does not fast-forward the parking branch to a develop that carries a draft, and says why" || no "follow with a draft rc=$rc: $out"
out=$($F park 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^qargi-refusal/1 {"code":"draft-not-mergeable","exit":1,"verb":"feature park"' <<<"$out" && grep -q "develop adds .qargi-drafts/skills/x/SKILL.md under .qargi-drafts/" <<<"$out" \
  && grep -q "rest was not moved and nothing was checked out" <<<"$out" && [ "$(git -C "$R5" rev-parse rest)" = "$d_old" ] && [ "$(git -C "$R5" branch --show-current)" = rest ] && [ ! -e "$R5/.qargi-drafts" ]; } \
  && ok "park refuses a develop that carries a draft: the parking branch and the main checkout stay as they were" || no "park with a draft rc=$rc: $out"
jq '.repo.parking_branch = "fresh"' "$T/c/projects/app5.json" > "$T/c/projects/app5.new" && mv "$T/c/projects/app5.new" "$T/c/projects/app5.json"
out=$($F park 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '"code":"draft-not-mergeable"' <<<"$out" && ! git -C "$R5" rev-parse -q --verify refs/heads/fresh >/dev/null && [ "$(git -C "$R5" branch --show-current)" = rest ]; } \
  && ok "and a parking branch that does not exist yet is not created at such a develop" || no "park new branch with a draft rc=$rc: $out"
# --- branch lifecycle answers: branches.delete_merged and branches.push_features
R6=$T/app6; O6=$T/origin6.git; git init -q -b master "$R6"; git init -q --bare "$O6"
echo 0.1.0 > "$R6/VERSION"; git -C "$R6" add -A && git -C "$R6" commit -q -m one && git -C "$R6" branch develop && git -C "$R6" remote add origin "$O6" && git -C "$R6" push -q origin master develop
git -C "$R6" checkout -q -b parked
jq -n --arg p "$R6" '{schema:1, project:"app6", methodology:"gitflow", repo:{url:"https://github.com/acme/app6", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app6.json"
export QARGI_PROJECT=app6
setans() { jq "$1" "$T/c/projects/app6.json" > "$T/c/projects/app6.new" && mv "$T/c/projects/app6.new" "$T/c/projects/app6.json"; }
oref() { git -C "$O6" rev-parse -q --verify "refs/heads/$1" 2>/dev/null; }
feat6() { # name: a verified feature with one commit
  $F start "$1" >/dev/null 2>&1; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R6" worktree add -q "$w" "feature/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "feature $1"; git -C "$R6" worktree remove --force "$w"; $F verify "$1" >/dev/null 2>&1
}
$F start never >/dev/null 2>&1
[ -z "$(oref feature/never)" ] && ok "branches.push_features defaults to never: feature start pushes nothing" || no "pushed by default"
setans '.branches={push_features:"when-shared"}'; $F start shared1 >/dev/null 2>&1
[ -z "$(oref feature/shared1)" ] && ok "when-shared: a branch origin does not have is not pushed" || no "when-shared pushed a new branch"
git -C "$R6" push -q origin feature/shared1; task6() { git -C "$R6" branch "agent/$1" "feature/shared1"; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R6" worktree add -q "$w" "agent/$1"; echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R6" worktree remove --force "$w"; task_pass "$R6" "agent/$1"; }
task6 s1; $F merge shared1 agent/s1 >/dev/null 2>&1
[ "$(oref feature/shared1)" = "$(git -C "$R6" rev-parse feature/shared1)" ] && ok "when-shared: a branch origin has is pushed after a merge into it" || no "when-shared did not push"
setans '.branches={push_features:"always"}'; $F start pushed1 >/dev/null 2>&1
[ "$(oref feature/pushed1)" = "$(git -C "$R6" rev-parse feature/pushed1)" ] && ok "always: feature start pushes the new branch" || no "always did not push"
setans '.branches={}'
# default: finish deletes the local branch only; origin keeps its copy
feat6 q1; git -C "$R6" push -q origin feature/q1; t=$($F finish --without-review q1 | tok)
$F finish --without-review q1 | grep -q "delete origin/" && no "the default plan deletes on origin" || ok "by default the finish plan does not delete the branch on origin"
$F finish --without-review q1 --plan "$t" --approved go >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && ! git -C "$R6" rev-parse -q --verify refs/heads/feature/q1 >/dev/null && [ -n "$(oref feature/q1)" ] && ok "branches.delete_merged local: the local branch goes and origin keeps its copy" || no "default finish rc=$rc"
setans '.branches={delete_merged:"local+remote"}'
feat6 q2; git -C "$R6" push -q origin feature/q2; out=$($F finish --without-review q2); t=$(tok <<<"$out")
grep -q "delete origin/feature/q2" <<<"$out" && ok "local+remote: the finish plan shows the deletion on origin" || no "plan: $out"
$F finish --without-review q2 --plan "$t" --approved go >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ -z "$(oref feature/q2)" ] && ! git -C "$R6" rev-parse -q --verify refs/heads/feature/q2 >/dev/null && ok "and the finish deletes the branch on origin too" || no "remote delete rc=$rc"
feat6 q3; git -C "$R6" push -q origin feature/q3; out=$($F finish --without-review q3); t=$(tok <<<"$out")
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R6" worktree add -q --detach "$w" feature/q3; echo extra > "$w/extra.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "pushed by somebody else"
git -C "$w" push -q origin HEAD:refs/heads/feature/q3; git -C "$R6" worktree remove --force "$w"
$F finish --without-review q3 --plan "$t" --approved go >/dev/null 2>&1 && no "a plan made before origin's branch moved was applied" || ok "the plan token covers origin's tip: a branch that moved there is a new plan"
out=$($F finish --without-review q3); t=$(tok <<<"$out")
grep -q "has commits the feature lacks" <<<"$out" && ! grep -q "delete origin/feature/q3" <<<"$out" && ok "a branch on origin with commits the feature lacks is not offered for deletion" || no "plan q3: $out"
$F finish --without-review q3 --plan "$t" --approved go >/dev/null 2>&1; [ -n "$(oref feature/q3)" ] && ok "and stays on origin" || no "q3 deleted"
feat6 q4; t=$($F finish --without-review q4 | tok); $F finish --without-review q4 --plan "$t" --approved go >/dev/null 2>&1 && ok "a feature that origin never had finishes with local+remote" || no "q4"
# --- the worktree root: feature start --worktree, finish removes it, a worktree outside the root is flagged
R7=$T/app7; git init -q -b master "$R7"; echo 0.1.0 > "$R7/VERSION"; git -C "$R7" add -A && git -C "$R7" commit -q -m one && git -C "$R7" branch develop
git -C "$R7" checkout -q -b parked
jq -n --arg p "$R7" '{schema:1, project:"app7", methodology:"gitflow", repo:{url:"https://github.com/acme/app7", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app7.json"
export QARGI_PROJECT=app7
out=$($F start w0 --worktree 2>&1)
grep -q "^worktree: $T/s/worktrees/app7/feature/w0\$" <<<"$out" && [ "$(git -C "$T/s/worktrees/app7/feature/w0" branch --show-current)" = feature/w0 ] && ok "feature start --worktree makes the worktree under <state>/worktrees/PROJECT/<branch> by default and prints it" || no "default root: $out"
git -C "$R7" worktree remove "$T/s/worktrees/app7/feature/w0"; git -C "$R7" branch -q -D feature/w0
WR=$T/wtroot; jq --arg r "$WR" '.worktrees={root:$r}' "$T/c/projects/app7.json" > "$T/c/projects/app7.new" && mv "$T/c/projects/app7.new" "$T/c/projects/app7.json"
$F start w1 --worktree --purpose "in a worktree" 2>&1 | grep -q "^worktree: $WR/feature/w1\$" && ok "worktrees.root moves the root" || no "custom root"
mkdir -p "$WR/feature/w4"; out=$($F start w4 --worktree 2>&1) && no "a start over an existing path was accepted" || { grep -q "exists already" <<<"$out" && ! git -C "$R7" rev-parse -q --verify refs/heads/feature/w4 >/dev/null && ok "a path in the way is refused before the branch is made" || no "w4: $out"; }
rmdir "$WR/feature/w4"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R7" worktree add -q "$w" -b agent/wa develop; echo a > "$w/a.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task wa"; git -C "$R7" worktree remove --force "$w"; task_pass "$R7" agent/wa
$F merge w1 agent/wa >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$WR/feature/w1/a.txt" ] && [ "$(git -C "$WR/feature/w1" rev-parse HEAD)" = "$(git -C "$R7" rev-parse feature/w1)" ] && [ "$(git -C "$WR/feature/w1" branch --show-current)" = feature/w1 ] && ok "a merge into a feature whose worktree is under the root brings the worktree along" || no "merge with worktree rc=$rc"
echo wip > "$WR/feature/w1/wip.txt"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R7" worktree add -q "$w" -b agent/wb develop; echo b > "$w/b.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task wb"; git -C "$R7" worktree remove --force "$w"; task_pass "$R7" agent/wb
out=$($F merge w1 agent/wb 2>&1) && no "a merge went under a dirty worktree" || { grep -q "uncommitted changes" <<<"$out" && ok "a dirty worktree of the feature stops a merge into it" || no "dirty merge: $out"; }
$F verify w1 >/dev/null 2>&1
out=$($F finish --without-review w1 2>&1) && no "finish planned over a dirty worktree" || { grep -q "uncommitted changes" <<<"$out" && ok "and the finish, before any plan" || no "dirty finish: $out"; }
rm "$WR/feature/w1/wip.txt"
t=$($F finish --without-review w1 | tok); out=$($F finish --without-review w1 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ ! -e "$WR/feature/w1" ] && ! git -C "$R7" rev-parse -q --verify refs/heads/feature/w1 >/dev/null && git -C "$R7" worktree prune && [ -z "$(git -C "$R7" worktree list | sed -n '2,$p')" ] && ok "feature finish removes the qargi-made worktree of the branch and deletes the branch" || no "finish worktree rc=$rc: $out"
git -C "$R7" cat-file -e develop:a.txt && ok "(and the merge landed)" || no "merge missing"
# a worktree outside the root is flagged by list and status
$F start w5 >/dev/null 2>&1; git -C "$R7" worktree add -q "$T/elsewhere" feature/w5
mkdir -p "$R7/.claude/worktrees"; git -C "$R7" worktree add -q --detach "$R7/.claude/worktrees/runtime" develop
out=$($F list 2>&1)
grep -q "worktree outside the root: $T/elsewhere (feature/w5): mkdir -p $WR/feature && git worktree move $T/elsewhere $WR/feature/w5" <<<"$out" && ok "feature list flags a worktree outside the root with the git worktree move that fixes it" || no "list: $out"
! grep -q "\.claude/worktrees" <<<"$out" && ! grep -q "outside the root: $R7 " <<<"$out" && ok "but not the runtime's own worktrees nor the main checkout" || no "false flag: $out"
$F status w5 2>&1 | grep -q "worktree outside the root: $T/elsewhere" && ok "feature status flags it too" || no "status flag"
mkdir -p "$WR/feature" && git -C "$R7" worktree move "$T/elsewhere" "$WR/feature/w5" && out=$($F list 2>&1) && ! grep -q "outside the root" <<<"$out" && ok "after the move nothing is flagged" || no "after move: $out"
# --- branch prune: a plan and a token for the merged agent/* and feature/* branches and their worktrees
R8=$T/app8; O8=$T/origin8.git; B="$DA branch"; git init -q -b master "$R8"; git init -q --bare "$O8"
echo 0.1.0 > "$R8/VERSION"; git -C "$R8" add -A && git -C "$R8" commit -q -m one && git -C "$R8" branch develop && git -C "$R8" remote add origin "$O8" && git -C "$R8" push -q origin master develop
git -C "$R8" branch scratch develop; git -C "$R8" checkout -q --orphan docs; git -C "$R8" rm -q -rf .; echo d > "$R8/d.md"; git -C "$R8" add -A; git -C "$R8" commit -q -m docs; git -C "$R8" checkout -q -b parked develop
jq -n --arg p "$R8" '{schema:1, project:"app8", methodology:"gitflow", repo:{url:"https://github.com/acme/app8", path:$p, long_lived:["master","develop","docs"], detached:["docs"]}, test_command:"true"}' > "$T/c/projects/app8.json"
export QARGI_PROJECT=app8
task8() { # name [base]: agent/NAME with one commit
  git -C "$R8" branch "agent/$1" "${2:-develop}"; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R8" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R8" worktree remove --force "$w"; task_pass "$R8" "agent/$1"
}
$F start f1 --worktree >/dev/null 2>&1; task8 ta; task8 tb; $F merge f1 agent/ta >/dev/null 2>&1; $F merge f1 agent/tb >/dev/null 2>&1; $F verify f1 >/dev/null 2>&1
t=$($F finish --without-review f1 --keep | tok); $F finish --without-review f1 --keep --plan "$t" --approved go >/dev/null 2>&1
task8 open; git -C "$R8" branch agent/fresh develop; $F start f2 >/dev/null 2>&1; $F start f3 >/dev/null 2>&1; task8 tc feature/f3; $F merge f3 agent/tc >/dev/null 2>&1
mkdir -p "$R8/.claude/worktrees"; git -C "$R8" worktree add -q "$R8/.claude/worktrees/rt" agent/tb; git -C "$R8" checkout -q parked 2>/dev/null
task8 site docs; task8 sitex docs; t=$($F merge docs agent/site 2>&1 | tok); $F merge docs agent/site --plan "$t" --approved go >/dev/null 2>&1   # task branches of the detached branch docs, one merged into it
git -C "$R8" push -q origin feature/f1 agent/ta agent/open
WT8=$T/s/worktrees/app8/feature/f1
[ -d "$WT8" ] && ok "(setup) feature f1 is finished and kept, with its worktree; ta, tb are in it; tc is in the open f3" || no "setup: $(git -C "$R8" worktree list)"
# what git does not keep of a worktree: an ignored file and directory, and a tracked file it was told not to look at
printf '*.log\nbuild/\n' >> "$R8/.git/info/exclude"; echo "a night of measuring" > "$WT8/run.log"; mkdir "$WT8/build"; echo o > "$WT8/build/x.o"
git -C "$WT8" update-index --assume-unchanged VERSION; echo "my own" > "$WT8/VERSION"
heads8=$(git -C "$R8" for-each-ref --format='%(refname)' refs/heads | sort | md5sum)
out=$($B prune 2>&1); t=$(tok <<<"$out")
grep -q "delete local feature/f1 (.*merged into develop); remove its worktree $WT8 (3 ignored or untracked file(s) in it, 30 bytes, are archived first)" <<<"$out" && grep -q "delete local agent/ta (.*merged into develop)" <<<"$out" && grep -q "delete local agent/tc (.*merged into feature/f3)" <<<"$out" && ok "the plan lists merged feature and agent branches and the worktree qargi made" || no "plan: $out"
grep -q "delete local agent/site (.*merged into docs)" <<<"$out" && ok "an agent branch merged into a detached branch is in the plan" || no "detached merge: $out"
! grep -q "agent/sitex" <<<"$out" && ok "and one cut from it but not merged is not" || no "unmerged detached task: $out"
! grep -E "delete .*(agent/open|agent/fresh|feature/f2|feature/f3|scratch|docs|master|develop)( |\$)" <<<"$out" >/dev/null && ok "and not an unmerged branch, a branch at a tip, an open feature, the parking, detached or long-lived branches" || no "over-pruned: $out"
grep -q "kept agent/tb: checked out in .*/.claude/worktrees/rt, which qargi did not make" <<<"$out" && ok "a branch held by a worktree qargi did not make is kept, with the reason" || no "kept: $out"
[ "$(git -C "$R8" for-each-ref --format='%(refname)' refs/heads | sort | md5sum)" = "$heads8" ] && [ -d "$WT8" ] && ok "the plan changes nothing" || no "plan changed something"
$B prune --plan 000000000000 --approved go >/dev/null 2>&1 && no "a wrong token was accepted" || ok "a wrong plan token is refused"
$B prune --remote --plan "$t" --approved go >/dev/null 2>&1 && no "a token of the local plan applied the remote one" || ok "the token covers --remote"
out=$($B prune --plan 000000000000 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan changed" <<<"$out" && git -C "$R8" rev-parse -q --verify refs/heads/agent/ta >/dev/null && ok "a wrong token with no words is refused, not planned again" || no "wrong token, no words: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=$T/some-run $B prune --plan "$t" 2>&1); rc=$?
ta8=$(git -C "$R8" rev-parse agent/ta) tc8=$(git -C "$R8" rev-parse agent/tc) site8=$(git -C "$R8" rev-parse agent/site)
[ $rc = 2 ] && grep -q "member-lead-verb" <<<"$out" && [ "$(git -C "$R8" for-each-ref --format='%(refname)' refs/heads | sort | md5sum)" = "$heads8" ] && ok "a member run is refused the apply" || no "member prune: rc=$rc $out"
# a worktree whose files are not archived, or change, stays with its branch; the other branches go on
echo more >> "$WT8/run.log"; $B prune --plan "$t" >/dev/null 2>&1 && no "a token of other files in the worktree was accepted" || ok "a file that changed since the plan makes the token stale"
# what cannot be archived is said by the plan: the branch and its worktree are kept there already, with the reason
wt_kept() { # TEXT PATTERN
  out=$($B prune 2>&1)
  { grep -qE "^  kept feature/f1 and its worktree $WT8: its ignored or untracked files cannot be archived: $2" <<<"$out" && ! grep -q 'delete local feature/f1' <<<"$out"; } && ok "$1" || no "$1: $out"
}
git clone -q --shared "$R8" "$WT8/build/nested" 2>/dev/null
wt_kept "the plan keeps a worktree with a repository whose objects lie elsewhere" ".*alternates' keeps a part of a repository outside of it"
rm -rf "$WT8/build/nested"
truncate -s 600M "$WT8/build/big"; wt_kept "and one over the size limit" 'they hold more than 512 MiB'; rm "$WT8/build/big"
if [ "$(id -u)" != 0 ]; then
  mkdir "$WT8/shut"; echo kept > "$WT8/shut/a.log"; chmod 000 "$WT8/shut"; echo 'shut/' >> "$R8/.git/info/exclude"
  wt_kept "and one with an ignored directory that cannot be read" 'git cannot list its files: .*shut'
  chmod 700 "$WT8/shut"; rm -r "$WT8/shut"
fi
[ ! -e "$T/s/runs-archive" ] || mv "$T/s/runs-archive" "$T/s/runs-archive.y"; echo x > "$T/s/runs-archive"
t=$($B prune 2>&1 | tok); out=$($B prune --plan "$t" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "kept feature/f1 and its worktree $WT8: not archived: " <<<"$out" && [ "$(tail -1 "$WT8/run.log")" = more ] && [ -f "$WT8/build/x.o" ] && git -C "$R8" rev-parse -q --verify refs/heads/feature/f1 >/dev/null; } \
  && ok "with no archive the branch and its worktree are kept, and the output says why" || no "no archive: rc=$rc $out"
rm "$T/s/runs-archive"; [ ! -e "$T/s/runs-archive.y" ] || mv "$T/s/runs-archive.y" "$T/s/runs-archive"
mkdir "$T/fake8"; printf '#!/usr/bin/env bash\n%s "$@"; rc=$?\ncase "$*" in *"/run_archive.py files "*) echo late > "%s/late.log";; esac\nexit $rc\n' "$(command -v python3)" "$WT8" > "$T/fake8/python3"; chmod +x "$T/fake8/python3"
t=$($B prune 2>&1 | tok); out=$(PATH="$T/fake8:$PATH" $B prune --plan "$t" 2>&1); rc=$?
{ [ -f "$WT8/late.log" ] && [ -f "$WT8/run.log" ] && grep -q "kept feature/f1 and its worktree $WT8: its ignored or untracked files changed since the plan" <<<"$out" && git -C "$R8" rev-parse -q --verify refs/heads/feature/f1 >/dev/null; } \
  && ok "a file written while the archive is made keeps the worktree and the branch" || no "late file: rc=$rc $out"
for b in ta tc site; do git -C "$R8" rev-parse -q --verify "refs/heads/agent/$b" >/dev/null && no "agent/$b was not pruned beside the kept one"; done
git -C "$R8" branch agent/ta "$ta8"; git -C "$R8" branch agent/tc "$tc8"; git -C "$R8" branch agent/site "$site8"; t=$($B prune 2>&1 | tok)
out=$($B prune --plan "$t" 2>&1); rc=$?
[ $rc = 0 ] && ! git -C "$R8" rev-parse -q --verify refs/heads/feature/f1 >/dev/null && ! git -C "$R8" rev-parse -q --verify refs/heads/agent/ta >/dev/null && ! git -C "$R8" rev-parse -q --verify refs/heads/agent/tc >/dev/null && [ ! -e "$WT8" ] && ok "with the token alone it deletes the branches and removes the worktree" || no "apply rc=$rc: $out"
A8=$(find "$T/s/runs-archive" -name 'worktree-feature-f1-*.tar.gz' -printf '%T@ %p\n' | sort -n | tail -1 | cut -d' ' -f2-)
{ [ -n "$A8" ] && [ "$(tar -xzOf "$A8" worktree-feature-f1/run.log | head -1)" = "a night of measuring" ] && [ "$(tar -xzOf "$A8" worktree-feature-f1/VERSION)" = "my own" ] \
  && grep -qx worktree-feature-f1/build/x.o <<<"$(tar -tzf "$A8")" && grep -qx worktree-feature-f1/late.log <<<"$(tar -tzf "$A8")" && grep -qF "$A8" <<<"$out" \
  && jq -se --arg a "$A8" '[.[] | select(.verb == "branch:prune-worktree")] | last | .detail | contains($a)' "$T/s/audit.log" >/dev/null; } \
  && ok "the ignored files of the worktree, and the change git was told not to see, are in an archive that the output and the audit log name" || no "worktree archive $A8: $out"
jq -se --arg b " agent/ta=$ta8" '[.[] | select(.verb == "branch:prune")] | last | (.detail | contains($b)) and .approved == ""' "$T/s/audit.log" >/dev/null && ok "the audit line has no words, and names each branch with its tip" || no "audit: $(tail -1 "$T/s/audit.log")"
! git -C "$R8" rev-parse -q --verify refs/heads/agent/site >/dev/null && ok "and the apply deleted the branch merged into docs" || no "agent/site is still there"
for b in agent/sitex agent/open agent/fresh agent/tb feature/f2 feature/f3 scratch docs master develop; do git -C "$R8" rev-parse -q --verify "refs/heads/$b" >/dev/null || no "$b was deleted"; done; ok "every other branch is still there"
[ -n "$(git -C "$O8" for-each-ref refs/heads/agent/ta)" ] && ok "without --remote origin is not touched" || no "origin changed"
git -C "$R8" worktree remove --force "$R8/.claude/worktrees/rt"
out=$($B prune --remote 2>&1); t=$(tok <<<"$out")
grep -q "delete origin/feature/f1" <<<"$out" && grep -q "delete origin/agent/ta" <<<"$out" && ! grep -q "origin/agent/open" <<<"$out" && grep -q "delete local agent/tb" <<<"$out" && ok "--remote plans the merged branches on origin, not the unmerged one, and the local branch whose runtime worktree is gone" || no "remote plan: $out"
out=$($B prune --remote --plan "$t" 2>&1); rc=$?
[ $rc = 0 ] && [ -z "$(git -C "$O8" for-each-ref refs/heads/agent/ta refs/heads/feature/f1)" ] && [ -n "$(git -C "$O8" for-each-ref refs/heads/agent/open)" ] && [ -n "$(git -C "$O8" for-each-ref refs/heads/develop)" ] && ok "and deletes them there, leaving the unmerged branch and develop" || no "remote apply rc=$rc: $out"
jq -se --arg b " origin/agent/ta=$ta8" '[.[] | select(.verb == "branch:prune")] | last | (.detail | contains($b)) and .approved == ""' "$T/s/audit.log" >/dev/null && ok "the audit line names the branches of origin with their tips, and has no words" || no "remote audit: $(tail -1 "$T/s/audit.log")"

# --- CHANGELOG.md merge=union: the rule of this checkout's .gitattributes, copied into a project, where qargi merges (the temporary worktree of feature merge,
# feature sync and release finish). Two branches that add an entry at the same place merge with both entries; an entry both sides edit is kept twice.
R9=$T/app9; O9=$T/origin9.git; git init -q -b master "$R9"; git init -q --bare "$O9"
grep -qx 'CHANGELOG.md merge=union' "$ROOT/.gitattributes" 2>/dev/null && ok "(setup) this checkout's .gitattributes merges CHANGELOG.md with the union driver" || no "setup: no line 'CHANGELOG.md merge=union' in .gitattributes"
cp "$ROOT/.gitattributes" "$R9/" 2>/dev/null; echo 0.1.0 > "$R9/VERSION"
# the entry under Fixed is written as a numbered item, so one merge shows both layouts of release.changelog.numbered
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- an entry before the release\n\n### Fixed\n- 1. a fix\n\n## [0.1.0] - 2026-01-01\n\n- the first release\n' > "$R9/CHANGELOG.md"
git -C "$R9" add -A && git -C "$R9" commit -q -m one && git -C "$R9" branch develop && git -C "$R9" remote add origin "$O9" && git -C "$R9" push -q origin master develop
git -C "$R9" checkout -q -b parked
AF9=$T/c/projects/app9.json
jq -n --arg p "$R9" '{schema:1, project:"app9", methodology:"gitflow", repo:{url:"https://github.com/acme/app9", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$AF9"
export QARGI_PROJECT=app9
cltask() { # name base awk-program: agent/NAME, cut from BASE, with one commit that rewrites CHANGELOG.md through the awk program
  git -C "$R9" branch "agent/$1" "$2"; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R9" worktree add -q "$w" "agent/$1"
  awk "$3" "$w/CHANGELOG.md" > "$w/CL.new" && mv "$w/CL.new" "$w/CHANGELOG.md"; git -C "$w" commit -q -am "task $1"; git -C "$R9" worktree remove --force "$w"; task_pass "$R9" "agent/$1"
}
add_after() { printf '{ print } $0 == "%s" { print "%s" }' "$1" "$2"; }   # the awk program that adds the line $2 after the line $1
cl9() { git -C "$R9" show "$1:CHANGELOG.md"; }
once() { [ "$(cl9 "$1" | grep -cxF -- "$2")" = 1 ]; }
nomarks() { ! cl9 "$1" | grep -qE '^(<<<<<<<|=======|>>>>>>>)'; }
$F start u1 >/dev/null 2>&1; $F start u2 >/dev/null 2>&1
cltask ua develop "$(add_after '- an entry before the release' '- entry from ua')"
cltask ub develop "$(add_after '- an entry before the release' '- entry from ub')"
out=$($F merge u1 agent/ua 2>&1); rc1=$?; out=$($F merge u1 agent/ub 2>&1); rc=$?
[ $rc1 = 0 ] && [ $rc = 0 ] && ok "feature merge: two task branches that each add an entry at the end of the same category both merge (no exit 3)" || no "union feature merge rc=$rc1/$rc: $out"
once feature/u1 '- entry from ua' && once feature/u1 '- entry from ub' && nomarks feature/u1 && ! compgen -G "$T/s/conflicts/app9-*" >/dev/null \
  && ok "and the feature's changelog holds each entry once, with no conflict marker and no conflict worktree" || no "union feature merge: $(cl9 feature/u1)"
[ "$(cl9 feature/u1 | sed -n '/^### Added$/,/^$/p' | tr '\n' '|')" = "### Added|- an entry before the release|- entry from ua|- entry from ub||" ] && ok "and both stay in their category, in the order of the merges" || no "union order: $(cl9 feature/u1)"
cltask uc develop "$(add_after '- an entry before the release' '- entry from uc')"; $F merge u2 agent/uc >/dev/null 2>&1
$F verify u1 >/dev/null 2>&1; t=$($F finish --without-review u1 | tok); $F finish --without-review u1 --plan "$t" --approved go >/dev/null 2>&1
out=$($F sync u2 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R9" merge-base --is-ancestor develop feature/u2 && ok "feature sync: develop's entries at the same place merge into the feature without a conflict" || no "union sync rc=$rc: $out"
once feature/u2 '- entry from ua' && once feature/u2 '- entry from ub' && once feature/u2 '- entry from uc' && nomarks feature/u2 && ok "and the feature's changelog holds the three entries once each, with no conflict marker" || no "union sync: $(cl9 feature/u2)"
# both sides edit the same entry: the union keeps both versions, a doubled entry that git cannot see
$F start u3 >/dev/null 2>&1
cltask ea develop '{ sub(/^- 1\. a fix$/, "- 1. a fix, reworded by ea") } { print }'
cltask eb develop '{ sub(/^- 1\. a fix$/, "- 1. a fix, reworded by eb") } { print }'
out=$($F merge u3 agent/ea 2>&1); rc1=$?; out=$($F merge u3 agent/eb 2>&1); rc=$?
[ $rc1 = 0 ] && [ $rc = 0 ] && once feature/u3 '- 1. a fix, reworded by ea' && once feature/u3 '- 1. a fix, reworded by eb' && ! cl9 feature/u3 | grep -qx -- '- 1. a fix' && nomarks feature/u3 \
  && ok "two edits of the same entry merge without a conflict and the changelog holds both versions" || no "union edits rc=$rc1/$rc: $(cl9 feature/u3)"
$F verify u3 >/dev/null 2>&1; out=$($F finish --without-review u3 2>&1); rc=$?
[ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && ok "without release.changelog.numbered nothing refuses the doubled entry: finish makes its plan (CONTRIBUTING.md: a change never rewrites another change's entry)" || no "doubled entry, plain rc=$rc: $out"
jq '.release = {changelog: {numbered: true}}' "$AF9" > "$AF9.new" && mv "$AF9.new" "$AF9"
out=$($F finish --without-review u3 2>&1); rc=$?
[ $rc = 1 ] && grep -q "feature/u3 has duplicate changelog item numbers" <<<"$out" && [ -z "$(tok <<<"$out")" ] && ok "with release.changelog.numbered the doubled item is a duplicate number, and finish refuses it" || no "doubled entry, numbered rc=$rc: $out"
jq 'del(.release)' "$AF9" > "$AF9.new" && mv "$AF9.new" "$AF9"; git -C "$R9" branch -D feature/u3 >/dev/null 2>&1
# a release: start inserts the dated heading under the unreleased one; develop meanwhile adds a category at the top of the unreleased section, the same
# place, so the merge of the release back into develop met a conflict in CHANGELOG.md. With the union it merges, and the new entry stays unreleased
$F verify u2 >/dev/null 2>&1; t=$($F finish --without-review u2 | tok); $F finish --without-review u2 --plan "$t" --approved go >/dev/null 2>&1
$REL verify 0.2.0 >/dev/null 2>&1; rstart 0.2.0 --date 2026-01-02 >/dev/null 2>&1
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R9" worktree add -q --detach "$w" develop
awk '{ print } $0 == "## [Unreleased]" { getline; print; print "### Removed"; print "- entry from develop during the release"; print "" }' "$w/CHANGELOG.md" > "$w/CL.new" && mv "$w/CL.new" "$w/CHANGELOG.md"
git -C "$w" commit -q -am "an entry on develop during the release"; git -C "$R9" update-ref refs/heads/develop "$(git -C "$w" rev-parse HEAD)"; git -C "$R9" worktree remove --force "$w"
t=$($REL push 0.2.0 | tok); $REL push 0.2.0 --plan "$t" --approved go >/dev/null 2>&1
WR=$T/s/worktrees/app9/release/0.2.0; git -C "$R9" worktree add -q "$WR" release/0.2.0; git -C "$R9" worktree lock "$WR"; r9=$(git -C "$R9" rev-parse release/0.2.0)
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$(git -C "$R9" rev-parse -q --verify refs/heads/release/0.2.0)" = "$r9" ] && [ "$(git -C "$WR" symbolic-ref --short HEAD)" = release/0.2.0 ] && grep -q "kept release/0.2.0 and its worktree $WR: it is locked" <<<"$out" && ! grep -q 'deleted release/0.2.0' <<<"$out" \
  && ok "release finish keeps the branch with a worktree that git does not remove, and says so" || no "locked release worktree: $out"
[ $rc = 0 ] && git -C "$R9" merge-base --is-ancestor "0.2.0" develop && ok "release finish: the release merges back into develop although both changed the top of the unreleased section" || no "union release finish rc=$rc: $out"
nomarks develop && once develop '## [0.2.0] - 2026-01-02' && once develop '- entry from develop during the release' && once develop '- entry from ua' && ok "and develop's changelog holds the dated heading and each entry once, with no conflict marker" || no "union release develop: $(cl9 develop)"
cl9 develop > "$T/cl9"; sect=$(bash "$ROOT/lib/changelog_section.sh" 0.2.0 "$T/cl9")
[ "$(sed -n '/^## \[Unreleased\]$/,/^## \[0\.2\.0\]/p' "$T/cl9" | grep -cx -- '- entry from develop during the release')" = 1 ] && ! grep -q 'during the release' <<<"$sect" && grep -qx -- '- entry from uc' <<<"$sect" \
  && ok "and the entry made on develop during the release stays under the unreleased heading, out of the section of 0.2.0" || no "union release placement: $(cat "$T/cl9")"
! cl9 master | grep -q 'during the release' && once master '## [0.2.0] - 2026-01-02' && ok "and master holds the release's changelog as it was cut" || no "union release master: $(cl9 master)"

# --- a draft is never merged: a branch that adds a path under .qargi-drafts/ is refused by feature merge (into a feature or a detached branch) and by
# feature finish, nothing moved; the draft enters the library through qargi skill|tool import --from-run, and a branch that drops it again merges
R10=$T/app10; git init -q -b master "$R10"; echo 0.1.0 > "$R10/VERSION"
git -C "$R10" add -A && git -C "$R10" commit -q -m one && git -C "$R10" branch develop && git -C "$R10" branch pages && git -C "$R10" checkout -q -b parked
jq -n --arg p "$R10" '{schema:1, project:"app10", methodology:"gitflow", repo:{url:"https://github.com/acme/app10", path:$p, long_lived:["master","develop","pages"], detached:["pages"]}, test_command:"true"}' > "$T/c/projects/app10.json"
export QARGI_PROJECT=app10
dtask() { # name base: agent/NAME from BASE with one commit that adds code and a skill draft
  git -C "$R10" branch "agent/$1" "$2"; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R10" worktree add -q "$w" "agent/$1"
  mkdir -p "$w/.qargi-drafts/skills/$1"; printf -- '---\nname: %s\n---\n' "$1" > "$w/.qargi-drafts/skills/$1/SKILL.md"; echo "$1" > "$w/$1.txt"
  git -C "$w" add -A; git -C "$w" commit -q -m "task $1 with a draft"; git -C "$R10" worktree remove --force "$w"; task_pass "$R10" "agent/$1"
}
$F start dr >/dev/null 2>&1; dtask d1 develop; h10=$(git -C "$R10" rev-parse feature/dr)
out=$($F merge dr agent/d1 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature merge: agent/d1 adds .qargi-drafts/skills/d1/SKILL.md under .qargi-drafts/; nothing was merged' <<<"$out" \
  && [ "$(git -C "$R10" rev-parse feature/dr)" = "$h10" ] && [ "$(git -C "$R10" rev-list --merges --count develop..feature/dr)" = 0 ]; } \
  && ok "feature merge refuses a branch that adds a path under .qargi-drafts/, and the feature does not move" || no "draft merge rc=$rc: $out"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R10" worktree add -q "$w" agent/d1; git -C "$w" rm -q -r .qargi-drafts; git -C "$w" commit -q -m "drop the draft"; git -C "$R10" worktree remove --force "$w"; task_pass "$R10" agent/d1
out=$($F merge dr agent/d1 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R10" cat-file -e feature/dr:d1.txt && ! git -C "$R10" cat-file -e feature/dr:.qargi-drafts 2>/dev/null && ok "a branch that drops its draft again merges, with its code" || no "dropped draft merge rc=$rc: $out"
dtask d2 pages; p10=$(git -C "$R10" rev-parse pages)
out=$($F merge pages agent/d2 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature merge: agent/d2 adds' <<<"$out" && [ "$(git -C "$R10" rev-parse pages)" = "$p10" ] && [ -z "$(tok <<<"$out")" ] \
  && ok "and so does a merge into a detached branch, before its plan" || no "detached draft merge rc=$rc: $out"
# a draft that reached the feature another way (a commit made on the feature branch itself) is not carried into develop
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R10" worktree add -q "$w" feature/dr; mkdir -p "$w/.qargi-drafts/tools"; echo '{}' > "$w/.qargi-drafts/tools/t.tool.json"
git -C "$w" add -A; git -C "$w" commit -q -m "a draft on the feature"; git -C "$R10" worktree remove --force "$w"
$F verify dr >/dev/null 2>&1; d10=$(git -C "$R10" rev-parse develop)
out=$($F finish --without-review dr 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature finish: feature/dr adds .qargi-drafts/tools/t.tool.json under .qargi-drafts/' <<<"$out" && [ -z "$(tok <<<"$out")" ] \
  && [ "$(git -C "$R10" rev-parse develop)" = "$d10" ] && ok "feature finish refuses a feature that carries a draft, before its plan, develop unmoved" || no "draft finish rc=$rc: $out"
out=$($F finish --without-review dr --dry-run 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-not-mergeable\]' <<<"$out" && grep -q '"detail":"dry=1 ' <<<"$out" && ok "and its dry run names the same refusal" || no "draft finish dry run rc=$rc: $out"
# the merge as built is held to the rule too: neither side adds a draft, but the resolution of a conflict stages one. Refused after the resolution, before any ref
# moves, and the kept resolution is named; for feature finish (whose merge cannot conflict: develop is in the feature) a kept resolution of its merge stands for it
fe() { local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R10" worktree add -q "$w" "$1"; printf '%s\n' "$3" > "$w/$2"; git -C "$w" add -A; git -C "$w" commit -q -m "$2 on $1"; git -C "$R10" worktree remove --force "$w"; task_pass "$R10" "$1"; }
# rdraft DIR: resolve the conflict in DIR, a file each way, and stage a draft with the resolution
rdraft() { local f; for f in $(git -C "$1" diff --name-only --diff-filter=U); do printf 'resolved\n' > "$1/$f"; done
  mkdir -p "$1/.qargi-drafts/skills/res"; printf -- '---\nname: res\n---\n' > "$1/.qargi-drafts/skills/res/SKILL.md"; git -C "$1" add -A; git -C "$1" commit -q --no-edit; }
$F start cf >/dev/null 2>&1; git -C "$R10" branch agent/c1 feature/cf; fe feature/cf c.txt "on the feature"; fe agent/c1 c.txt "on the task"; hcf=$(git -C "$R10" rev-parse feature/cf)
out=$($F merge cf agent/c1 2>&1); rc=$?; cw=$T/s/conflicts/app10-feature-cf-merge-agent_c1
if [ $rc = 3 ] && [ -d "$cw" ]; then
  rdraft "$cw"; out=$($F merge cf agent/c1 --resolved 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature merge: agent/c1 adds .qargi-drafts/skills/res/SKILL.md under .qargi-drafts/' <<<"$out" \
    && grep -qF "The merge you resolved by hand is kept ($cw.done)" <<<"$out" && [ "$(git -C "$R10" rev-parse feature/cf)" = "$hcf" ]; } \
    && ok "feature merge: a conflict resolution that stages a draft is refused with --resolved, the feature unmoved, the kept resolution named" || no "resolved draft merge rc=$rc: $out"
  out=$($F merge cf agent/c1 --resolved 2>&1); rc=$?
  [ $rc = 1 ] && grep -q '\[draft-not-mergeable\]' <<<"$out" && [ "$(git -C "$R10" rev-parse feature/cf)" = "$hcf" ] && ok "and run again it refuses the same way" || no "resolved draft merge again rc=$rc: $out"
else no "(setup) feature merge of agent/c1 did not conflict: rc=$rc $out"; fi
git -C "$R10" branch agent/c2 pages; fe agent/c2 p.txt "on the task"; fe pages p.txt "on pages"; p10=$(git -C "$R10" rev-parse pages)
t=$($F merge pages agent/c2 | tok); out=$($F merge pages agent/c2 --plan "$t" --approved go 2>&1); rc=$?; cw=$T/s/conflicts/app10-detached-pages-merge-agent_c2
if [ $rc = 3 ] && [ -d "$cw" ]; then
  rdraft "$cw"; out=$($F merge pages agent/c2 --resolved --plan "$t" --approved go 2>&1); rc=$?
  [ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature merge: agent/c2 adds .qargi-drafts/skills/res/SKILL.md' <<<"$out" && [ "$(git -C "$R10" rev-parse pages)" = "$p10" ] \
    && ok "a merge into a detached branch: a resolution that stages a draft is refused, the branch unmoved" || no "resolved detached draft merge rc=$rc: $out"
else no "(setup) the detached merge of agent/c2 did not conflict: rc=$rc $out"; fi
$F start ff >/dev/null 2>&1; fe feature/ff f.txt "on the feature"; $F verify ff >/dev/null 2>&1
hff=$(git -C "$R10" rev-parse feature/ff); d10=$(git -C "$R10" rev-parse develop)
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R10" worktree add -q --detach "$w" "$hff"; mkdir -p "$w/.qargi-drafts/tools"; echo '{}' > "$w/.qargi-drafts/tools/r.tool.json"
git -C "$w" add -A; git -C "$w" commit -q -m "a tree with a draft"; mt=$(git -C "$w" rev-parse 'HEAD^{tree}'); git -C "$R10" worktree remove --force "$w"
mm=$(git -C "$R10" commit-tree "$mt" -p "$d10" -p "$hff" -m "Merge branch 'feature/ff' into develop"); mkdir -p "$T/s/conflicts"
printf '%s %s %s\n' "$d10" "$hff" "$mm" > "$T/s/conflicts/app10-feature-ff-into-develop.done"
t=$($F finish --without-review ff | tok); out=$($F finish --without-review ff --resolved --plan "$t" --approved go 2>&1); rc=$?
{ [ -n "$t" ] && [ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature finish: feature/ff adds .qargi-drafts/tools/r.tool.json under .qargi-drafts/' <<<"$out" \
  && [ "$(git -C "$R10" rev-parse develop)" = "$d10" ] && [ "$(git -C "$R10" rev-parse feature/ff)" = "$hff" ] && [ ! -e "$T/s/finish-intent/app10-feature-ff.json" ]; } \
  && ok "feature finish: a kept resolution of its merge that adds a draft is refused before the intent record, develop and the feature unmoved" || no "resolved draft finish rc=$rc: $out"
# feature sync is a merge into a feature, held to the same rule: a draft that reached develop (a commit made on develop itself) is not carried into a feature
$F start sy >/dev/null 2>&1; hsy=$(git -C "$R10" rev-parse feature/sy)
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R10" worktree add -q "$w" develop; mkdir -p "$w/.qargi-drafts/skills/sy"; printf -- '---\nname: sy\n---\n' > "$w/.qargi-drafts/skills/sy/SKILL.md"
echo sy > "$w/sy.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "a draft on develop"; git -C "$R10" worktree remove --force "$w"
out=$($F sync sy 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature sync: develop adds .qargi-drafts/skills/sy/SKILL.md under .qargi-drafts/; nothing was merged' <<<"$out" \
  && [ "$(git -C "$R10" rev-parse feature/sy)" = "$hsy" ] && [ ! -e "$T/s/conflicts/app10-feature-sy-sync" ]; } \
  && ok "feature sync refuses a merge of develop that carries a draft into the feature, the feature unmoved" || no "draft sync rc=$rc: $out"
rm -rf "$T"
exit $fail

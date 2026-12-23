#!/usr/bin/env bash
# `qargi release` and the pull request's CI: fix makes a worktree on the release branch and --push re-pushes it, push says "updated PR #N" when
# the pull request is open, status shows the checks and the checklist after the release, finish lists the checks and refuses while they have not
# passed; --ignore-checks covers only checks that cannot be read, or that all passed on a head without a workflow, with a recorded local pass. GitHub is a stub ($QARGI_GH), never reached.
# Run: tests/test_release_ci.sh [pr|finish|all]
set -eu
shopt -u nocasematch  # Selector validation must be case-sensitive like part().
PARTS="pr finish"
PART=${1-all}
[[ $# -le 1 && $PART =~ ^[a-z0-9-]+$ && " all $PARTS " == *" $PART "* ]] || { echo "usage: tests/test_release_ci.sh [all|${PARTS// /|}]" >&2; exit 2; }
part() { [[ " $PARTS " == *" $1 "* ]] || { echo "unknown part $1 (PARTS: $PARTS)" >&2; exit 2; }; [ "$PART" = all ] || [ "$PART" = "$1" ]; }
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
# Both parts check the release and its fix worktree. Report each success once.
setup_ok() { if part pr; then ok "$1"; fi; }
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s TMPDIR=$T/tmp GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/tmp"
REL="$DA release"; tok() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
# Check the contract independently of the human diagnostic. In particular,
# neither provider output nor the owner's override words belong in detail.
pr_refusal() {
  sed -n 's/^qargi-refusal\/1 //p' <<<"$out" |
    jq -se --arg code "$1" --arg verb "release $2" --arg detail "$3" \
      'length == 1 and (.[0] | .code == $code and .exit == 1 and .verb == $verb and .detail == $detail)' >/dev/null
}
# rstart ARGS: release start through its plan (a token) and the approval; a refusal of the plan is printed and fails
rstart() {
  local p t
  p=$($REL start "$@" 2>&1) && t=$(tok <<<"$p") && [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }
  $REL start "$@" --plan "$t" --approved go
}
# The stub reads the pushed commit from the bare origin. A test may change
# one field, replace a PR or retarget it while the CLI reads the checks.
export PR_FIXTURE=$T PR_API=$PWD/tests/fixtures/release/gh
PR_DOC=$PWD/docs/flow/git-flow.md
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, lead helpers would add refusals of their own
cat > "$T/gh" <<'G'
#!/usr/bin/env bash
T=$PR_FIXTURE
if [[ $1 == api && $4 == */git/ref/heads/* && ${PR_TEST_MALFORMED:-} == 1 ]]; then
  echo "$*" >> "$T/gh.log"
  printf '{'
  exit "${PR_TEST_REF_RC:-0}"
fi
if [ "$1" = api ]; then PR_TEST_FILE=$T/pr.branch PR_TEST_NUM=$(cat "$T/pr.num" 2>/dev/null) exec bash "$PR_API" "$@"; fi
echo "$*" >> "$T/gh.log"
case "$*" in
  *"pr create"*)
    [ "$2" = github.com/acme/relci ] && [ "$6" = master ] || exit 1
    if [ -f "$T/refuse" ]; then echo 'already exists: https://github.com/acme/relci/pull/8' >&2; exit 1; fi
    echo "$8" > "$T/pr.branch"; echo 1 > "$T/pr.num"
    if [ -f "$T/wrong-url" ]; then echo https://github.com/acme/relci/pull/2; exit; fi
    echo https://github.com/acme/relci/pull/1;;
  *"pr list"*)
    [ "$2" = github.com/acme/relci ] && [ "$5" = --head ] && [ "$7" = --state ] && [ "$8" = open ] || exit 1
    [ "$#" = 12 ] && [ "$9 ${10} ${11}" = '--limit 101 --json' ] &&
      [ "${12}" = number,url,state,baseRefName,headRefName,headRefOid,isCrossRepository,headRepository,headRepositoryOwner ] || exit 1
    forks=$(cat "$T/forks" 2>/dev/null) || forks='[]'
    if [ -f "$T/nopr" ] || [ "$(cat "$T/pr.branch" 2>/dev/null)" != "$6" ]; then echo "$forks"; exit; fi
    sha=$(git -C "${PR_TEST_HOST:-$T/origin.git}" rev-parse --verify "refs/heads/$6") || exit 1
    jq -nc --argjson forks "$forks" --argjson n "$(cat "$T/pr.num")" --arg br "$6" --arg sha "$sha" --arg mode "$(cat "$T/mode" 2>/dev/null)" '
      {number:$n,url:("https://github.com/acme/relci/pull/" + ($n|tostring)),state:"OPEN",baseRefName:"master",
       headRefName:$br,headRefOid:$sha,isCrossRepository:false,headRepository:{name:"relci"},headRepositoryOwner:{login:"acme"}}
      | if $mode=="base" then .baseRefName="develop"
        elif $mode=="cross" then .isCrossRepository=true
        elif $mode=="owner" then .headRepositoryOwner.login="other"
        elif $mode=="source" then .headRepository.name="other"
        elif $mode=="partial" then .baseRefName="develop"
        elif $mode=="repo" then .url="https://github.com/acme/other/pull/8"
        elif $mode=="branch" then .headRefName="release/other"
        elif $mode=="sha" then .headRefOid=("a"*40)
        elif $mode=="closed" then .state="CLOSED"
        elif $mode=="missing" then del(.headRepository)
        else . end
      | if $mode=="two" then [., (.number=9 | .url="https://github.com/acme/relci/pull/9")] else [.] end
      | . + $forks' || exit 1
    [ "$(cat "$T/mode" 2>/dev/null)" != partial ];;
  *"pr checks"*)
    [ "$2" = github.com/acme/relci ] && [ "$5" = "$(cat "$T/pr.num")" ] && [ "$6 $7" = '--json name,bucket,link' ] || exit 1
    if [ -f "$T/retarget" ]; then echo base > "$T/mode"; fi
    cat "$T/checks.out"; rc=$(cat "$T/checks.rc")
    # The files then.out and then.rc, when they exist, are the answer from the next read on.
    if [ -f "$T/then.out" ]; then mv "$T/then.out" "$T/checks.out"; mv "$T/then.rc" "$T/checks.rc"; fi
    exit "$rc";;
  *"release view"*"--json assets"*) cat "$T/assets.out" 2>/dev/null;;
  *"release view"*) if [ "$(cat "$T/release.state" 2>/dev/null)" = found ]; then echo "title"; else echo "release not found" >&2; exit 1; fi;;
esac
G
chmod +x "$T/gh"; export QARGI_GH=$T/gh
outside='[{"name":"ci/outside","bucket":"pass","link":"https://ci.example.net/1"}]'   # a check of another CI service: no Actions run stands behind it
green='[{"name":"build","bucket":"pass","link":"https://github.com/acme/relci/actions/runs/81/job/91"}]'
setchecks() { printf '%s\n' "$2" > "$T/checks.out"; echo "$1" > "$T/checks.rc"; }
thenchecks() { printf '%s\n' "$2" > "$T/then.out"; echo "$1" > "$T/then.rc"; }   # what gh answers after the next read
# forks N: N pull requests into master from forks whose branch has the release branch's name and head. The last fork is deleted.
forks() {
  jq -nc --argjson n "$1" --arg sha "$(git -C "$R" rev-parse release/0.2.0)" '
    [range($n) | {number:(100+.),url:"https://github.com/acme/relci/pull/\(100+.)",state:"OPEN",baseRefName:"master",
      headRefName:"release/0.2.0",headRefOid:$sha,isCrossRepository:true,headRepository:{name:"relci"},headRepositoryOwner:{login:"fork\(.)"}}]
    | if $n > 1 then .[-1] += {headRepository:null,headRepositoryOwner:null} else . end' > "$T/forks"
}
R=$T/relci; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A
git -C "$R" commit -q -m one
git -C "$R" branch develop
git clone -q --bare "$R" "$T/origin.git"
git -C "$R" remote add origin "$T/origin.git"
git -C "$R" fetch -q origin
git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"relci", methodology:"gitflow", repo:{url:"https://github.com/acme/relci.git", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/relci.json"
export QARGI_PROJECT=relci
setans() { jq "$1" "$T/c/projects/relci.json" > "$T/ans.tmp" && mv "$T/ans.tmp" "$T/c/projects/relci.json"; }

# From here the assertions inspect nonzero exits and accumulate failures.
set +e
$REL verify 0.2.0 >/dev/null 2>&1 && rstart 0.2.0 --date 2026-01-02 >/dev/null 2>&1 && setup_ok "a release starts" || { no "start 0.2.0"; exit 1; }

# --- fix: a worktree under the state directory, a clear next step, the same worktree on a second run
out=$($REL fix 0.2.0 2>&1); rc=$?
WTP=$T/s/worktrees/relci/release/0.2.0
[ $rc = 0 ] && grep -qx "worktree: $WTP" <<<"$out" && [ "$(git -C "$WTP" rev-parse --abbrev-ref HEAD)" = release/0.2.0 ] && grep -q "release fix 0.2.0 --push" <<<"$out" \
  && setup_ok "release fix makes a worktree on release/0.2.0, prints its path and the next step" || { no "fix: rc=$rc $out"; exit 1; }

if part pr; then
out=$($REL fix 0.2.0 2>&1); rc=$?
[ $rc = 0 ] && grep -qx "worktree: $WTP" <<<"$out" && grep -q "checked out in $WTP already" <<<"$out" && ok "a second fix names the same worktree" || no "fix again: rc=$rc $out"
out=$($REL fix 9.9.9 2>&1); rc=$?
[ $rc = 1 ] && grep -q "no branch release/9.9.9" <<<"$out" && ok "fix of a branch that does not exist is refused" || no "fix nothing: rc=$rc $out"
out=$($REL start 0.2.0 --push 2>&1); rc=$?
[ $rc = 2 ] && grep -q -- "--push belongs to release fix" <<<"$out" && ok "--push belongs to fix alone" || no "start --push: rc=$rc $out"

# --- push opens the pull request the first time, and updates it when it is open
# The repository hosting the PR can be different from the push destination.
git clone -q --bare "$R" "$T/host.git"
ref=refs/heads/release/0.2.0
for mode in missing stale failed malformed failed-malformed; do
  api_rc=0 malformed=0
  case $mode in
    missing) git -C "$T/host.git" update-ref -d "$ref";;
    stale) git -C "$T/host.git" update-ref "$ref" master;;
    failed) git -C "$T/host.git" update-ref "$ref" "$(git -C "$R" rev-parse "$ref")"; api_rc=1;;
    malformed) malformed=1;;
    failed-malformed) malformed=1; api_rc=2;;
  esac
  : > "$T/gh.log"
  t=$(PR_TEST_HOST=$T/host.git $REL push 0.2.0 2>&1 | tok)
  out=$(PR_TEST_HOST=$T/host.git PR_TEST_REF_RC=$api_rc PR_TEST_MALFORMED=$malformed $REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
  case $mode in
    stale|malformed) pr_refusal release-pr-identity push phase=after-push;;
    *) ! grep -q '^qargi-refusal/1 ' <<<"$out";;
  esac &&
    [ "$rc" = 1 ] && grep -q 'pushed release/0.2.0, but could not confirm' <<<"$out" && grep -q 'no pull request was created' <<<"$out" &&
    [ "$(git -C "$T/origin.git" rev-parse "$ref")" = "$(git -C "$R" rev-parse "$ref")" ] &&
    grep -Fxq 'api --hostname github.com repos/acme/relci/git/ref/heads/release/0.2.0' "$T/gh.log" &&
    ! grep -q 'pr create' "$T/gh.log" && [ ! -e "$T/pr.branch" ] &&
    ok "no PR creation on a $mode hosted ref lookup" || no "host $mode: rc=$rc $out $(cat "$T/gh.log")"
done
: > "$T/gh.log"; rm -f "$T/pr.num"
# Anyone can open a pull request from a fork whose branch has this name. It neither blocks the push nor stands in for the release's own.
forks 2
t=$($REL push 0.2.0 | tok); out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && grep -q "pushed release/0.2.0 and opened: https://github.com/acme/relci/pull/1" <<<"$out" && ok "the first push opens the pull request beside those of forks" || no "first push: rc=$rc $out"
rm "$T/forks"
echo 7 > "$T/pr.num"
fi

echo fix > "$WTP/fixed.txt" && git -C "$WTP" add fixed.txt && git -C "$WTP" commit -q -m "A fix" || exit 1
if part pr; then
echo dirty >> "$WTP/fixed.txt"
out=$($REL fix 0.2.0 --push 2>&1); rc=$?
t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "pull request #7 of release/0.2.0 is open already" <<<"$out" && grep -q "warning: .*uncommitted changes" <<<"$out" && ok "fix --push is a push: the plan names the open pull request and warns of uncommitted changes" || no "fix --push plan: rc=$rc $out"
: > "$T/gh.log"
out=$($REL fix 0.2.0 --push --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && grep -q "updated PR #7" <<<"$out" && ! grep -q "pr create failed" <<<"$out" && ! grep -q "pr create" "$T/gh.log" \
  && [ "$(git -C "$T/origin.git" rev-parse release/0.2.0)" = "$(git -C "$R" rev-parse release/0.2.0)" ] && ok "re-pushing says updated PR #7, opens nothing and moves origin's branch" || no "update: rc=$rc $out $(cat "$T/gh.log")"
git -C "$WTP" checkout -q -- fixed.txt || exit 1
fi

# The run evidence of the pr part belongs to a workflow of the released commit. The finish part starts without one.
if part pr; then mkdir -p "$WTP/.github/workflows" && echo "on: pull_request" > "$WTP/.github/workflows/build.yaml" && git -C "$WTP" add .github || exit 1; fi
git -C "$WTP" commit -q --allow-empty -m "Another fix" || exit 1
if part pr; then
# Neither the first match nor an "already exists" diagnostic establishes identity.
echo 8 > "$T/pr.num"
old=$(git -C "$T/origin.git" rev-parse release/0.2.0)
t=$($REL fix 0.2.0 --push | tok)
echo base > "$T/mode"
out=$($REL fix 0.2.0 --push --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-identity push phase=before-push && grep -q "wrong pull request base" <<<"$out" && [ "$(git -C "$T/origin.git" rev-parse release/0.2.0)" = "$old" ] \
  && ok "a retarget after the fix plan stops the push" || no "retarget fix: rc=$rc $out"
rm "$T/mode"; echo 9 > "$T/pr.num"
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && [ "$(git -C "$T/origin.git" rev-parse release/0.2.0)" = "$old" ] \
  && ok "a replacement pull request invalidates the push token" || no "replacement: rc=$rc $out"
echo 8 > "$T/pr.num"; touch "$T/nopr" "$T/refuse"
other=$($REL push 0.2.0 | tok)
out=$($REL push 0.2.0 --plan "$other" --approved go 2>&1); rc=$?
[ $rc = 1 ] && ! grep -q '^qargi-refusal/1 ' <<<"$out" && grep -q "pushed release/0.2.0; gh pr create failed" <<<"$out" && ! grep -q "updated PR" <<<"$out" \
  && ok "a URL in a create error cannot establish the pull request identity" || no "create refusal: rc=$rc $out"
rm "$T/nopr" "$T/refuse"
setchecks 0 "$green"
: > "$T/gh.log"
for mode in base cross owner source repo branch sha closed missing partial two two-beside-forks truncated; do
  echo "$mode" > "$T/mode"
  case $mode in
    two-beside-forks) echo two > "$T/mode"; forks 3;;
    truncated) rm "$T/mode"; forks 100;;   # with the release's own, one row more than may be read
    *) rm -f "$T/forks";;
  esac
  out=$($REL finish 0.2.0 --ignore-checks "manual review" 2>&1); rc=$?
  if [ "$mode" = partial ]; then
    grep -q 'partial pull request response' <<<"$out" && ! grep -q '^qargi-refusal/1 ' <<<"$out"
  else
    pr_refusal release-pr-identity finish phase=plan
  fi &&
    [ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "pull request identity refused" <<<"$out" \
    && ok "finish refuses green checks with mismatched or ambiguous identity ($mode)" || no "identity $mode: rc=$rc $out"
done
grep -q "list may be incomplete" <<<"$out" && ok "a truncated list is refused as such" || no "truncated: $out"
rm "$T/forks"; echo two > "$T/mode"
out=$($REL status 0.2.0 2>&1)
grep -q "ambiguous pull requests" <<<"$out" && ! grep -q "all passed" <<<"$out" && ! grep -q "pr checks" "$T/gh.log" \
  && ok "status warns and no checks are read for an unproven PR" || no "ambiguous: $out"
rm "$T/mode"
touch "$T/retarget"; out=$($REL status 0.2.0 2>&1); rm "$T/retarget" "$T/mode"
grep -q "changed while reading checks" <<<"$out" && ! grep -q "all passed" <<<"$out" \
  && ok "a retarget during the check read discards the green result" || no "retarget: $out"
t=$($REL finish 0.2.0 --ignore-checks "manual review" | tok)
for mode in base sha replace; do
  echo "$mode" > "$T/mode"; [ "$mode" != replace ] || echo 9 > "$T/pr.num"
  out=$($REL finish 0.2.0 --ignore-checks "manual review" --plan "$t" --approved go 2>&1); rc=$?
  [ -n "$t" ] && [ $rc = 1 ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
    && ok "finish approval and override do not transfer to a changed PR ($mode)" || no "apply $mode: rc=$rc $out"
done
echo 8 > "$T/pr.num"; rm "$T/mode"
out=$($REL status 0.2.0 2>&1)
grep -q 'all passed' <<<"$out" && ok "the matching release run and its job pass" || no "run: $out"
# Forks' pull requests and runs beside the release's own change nothing. Alone they are no evidence.
forks 99
for mode in fork-newer fork-title fork-deleted two-pages; do
  out=$(PR_TEST_RUN=$mode $REL status 0.2.0 2>&1)
  grep -q 'all passed' <<<"$out" && grep -q '^pull request scope: .* #8$' <<<"$out" \
    && ok "a fork's pull request and run cannot block the release ($mode)" || no "$mode: $out"
done
out=$(PR_TEST_RUN=fork-newer $REL finish 0.2.0 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(tok <<<"$out")" ] && ok "finish plans beside a fork's pull request and newer run" || no "finish beside forks: rc=$rc $out"
touch "$T/nopr"; forks 1
out=$($REL finish 0.2.0 2>&1); rc=$?
grep -q "warning: no pull request for release/0.2.0" <<<"$out" && ! grep -q 'all passed' <<<"$out" && [ -z "$(tok <<<"$out")" ] &&
  [ "$rc" = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=nopr" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "a fork's pull request at the release head is no release pull request" || no "fork alone: rc=$rc $out"
rm "$T/nopr" "$T/forks"
for mode in fork-only fork-mixed own-second short-page repeated-page many target base head number fork push pending missing newer untrusted unrelated attempt failed partial \
            absent ambiguous event-number event-head static no-url wrong-url retarget; do
  out=$(PR_TEST_RUN=$mode $REL status 0.2.0 2>&1)
  grep -q 'CI run or required jobs not verified' <<<"$out" && ! grep -q 'all passed' <<<"$out" \
    && ok "status withholds green for $mode run evidence" || no "$mode: $out"
done
# The decoder's reason reaches the person, with what a workflow must have.
RUN_LINE=$(sed -n 's/^   \(run-name: .*\)/\1/p' "$PR_DOC")
[ -n "$RUN_LINE" ] || no "the documentation has no run-name line"
while IFS='|' read -r mode why; do
  out=$(PR_TEST_RUN=$mode $REL status 0.2.0 2>&1)
  grep -F 'warning: CI run or required jobs not verified' <<<"$out" | grep -F "$why" | grep -Fq docs/flow/git-flow.md \
    && ok "status says why $mode run evidence is rejected" || no "$mode reason: $out"
done <<'WHY'
none|no workflow run of this commit has the name "qargi release PR
target|no workflow run of this commit has the name "qargi release PR
static|the workflow does not have the documented run-name line exactly once
untrusted|the workflow does not have exactly one "# qargi-release-checks:" line
missing|the run does not name exactly one pull request
unrelated|the required job "build" is not in the run exactly once
pending|no successful run for this release
WHY
# A complete jobs response followed by a command failure and a successful
# read of rejected evidence both block the plan. Only the latter is a refusal.
release_refs() {
  git -C "$R" for-each-ref refs/heads refs/tags &&
    git -C "$T/origin.git" for-each-ref refs/heads refs/tags
}
before=$(release_refs) || no "read release refs"
for mode in none target head number unrelated missing no-url static untrusted partial; do
  out=$(PR_TEST_RUN=$mode $REL finish 0.2.0 2>&1); rc=$?
  if [ "$mode" = partial ]; then
    ! grep -q '^qargi-refusal/1 ' <<<"$out" && grep -q 'CI evidence lookup or decoder failed' <<<"$out" && ! grep -q 'run-name:' <<<"$out" && grep -q 'are unreadable' <<<"$out"
  else
    pr_refusal release-pr-checks finish "phase=plan checks=rejected" && grep -q 'are rejected' <<<"$out" &&
      more=$(grep '^  more: ' <<<"$out") && grep -Fq "$RUN_LINE" <<<"$more" && grep -Fq '# qargi-release-checks: ["JOB", ...]' <<<"$more" &&
      grep -Fq docs/flow/git-flow.md <<<"$more" && grep -Fq 'release fix 0.2.0' <<<"$more" && ! grep -Fq -- '--ignore-checks' <<<"$out"
  fi &&
    [ "$rc" = 1 ] && [ -z "$(tok <<<"$out")" ] && [ "$(release_refs)" = "$before" ] \
    && ok "no finish on $mode evidence" || no "$mode finish: rc=$rc $out"
done
# With a recorded local pass, words cover run evidence that could not be read, never evidence that was read and rejected.
$REL verify 0.2.0 >/dev/null 2>&1 || no "verify the release head"
out=$(PR_TEST_RUN=target $REL finish 0.2.0 --ignore-checks "manual review" 2>&1); rc=$?
[ "$rc" = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=rejected" && [ -z "$(tok <<<"$out")" ] && grep -q 'does not cover this' <<<"$out" \
  && ok "rejected run evidence refuses with words too" || no "override rejected run: rc=$rc $out"
out=$(PR_TEST_RUN=partial $REL finish 0.2.0 --ignore-checks "manual review" 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(tok <<<"$out")" ] && grep -q 'cannot be read (unreadable: .*lookup or decoder failed).*ignored on your word: manual review' <<<"$out" \
  && ok "a failed read of the run can be passed over for this scope" || no "override run: rc=$rc $out"
for status in 124 255; do
  for bucket in fail pending; do
    setchecks "$status" "[{\"name\":\"build\",\"bucket\":\"$bucket\"}]"
    out=$($REL finish 0.2.0 2>&1); rc=$?
    [ "$rc" = 1 ] && [ -z "$(tok <<<"$out")" ] && ! grep -q '^qargi-refusal/1 ' <<<"$out" &&
      grep -Fq "gh pr checks failed (exit $status)" <<<"$out" && [ "$(release_refs)" = "$before" ] &&
      ok "failed checks command ($status) cannot establish $bucket" || no "checks $status $bucket: rc=$rc $out"
  done
done
git -C "$WTP" rm -q -r .github && git -C "$WTP" commit -q -m "No workflow" && git -C "$R" push -q origin release/0.2.0 || no "take the workflow away for the finish part"
else
  # Standalone finish needs only one push of the fixed head to the bare
  # origin. Give the stub PR the same number the audit assertion expects.
  out=$($REL push 0.2.0 2>&1) && t=$(tok <<<"$out") && [ -n "$t" ] &&
    out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1) || { no "push for finish: $out"; exit 1; }
  echo 8 > "$T/pr.num" || exit 1
fi

if part finish; then
for bad in cancel skipping malformed exit pending link absent; do
  case $bad in
    cancel|skipping) setchecks 0 "[{\"name\":\"build\",\"bucket\":\"$bad\"}]";;
    malformed) setchecks 0 '[{';;
    exit) setchecks 1 "$green";;
    pending) setchecks 8 "$green";;
    link) setchecks 0 "${green/81/80}";;
    absent) setchecks 0 '[{"name":"build","bucket":"pass"}]';;
  esac
  out=$($REL status 0.2.0 2>&1)
  grep -Eq 'warning:|1 failing|pending' <<<"$out" && ! grep -q 'all passed' <<<"$out" \
    && ok "cannot pass on $bad check data" || no "checks $bad: $out"
done
setchecks 0 '[]'
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=noci" && [ -z "$(tok <<<"$out")" ] && ok "empty successful CLI output cannot pass" || no "empty checks: rc=$rc $out"
# --- status: the checks of the pull request
setchecks 1 '[{"name":"build","bucket":"fail"},{"name":"lint","bucket":"pass"},{"name":"docs","bucket":"pending"}]'
out=$($REL status 0.2.0 2>&1)
grep -q "pull request checks of release/0.2.0: 1 failing, 1 pending, 1 passed" <<<"$out" && grep -qx "  check build: fail" <<<"$out" && grep -qx "  check lint: pass" <<<"$out" && grep -qx "  check docs: pending" <<<"$out" \
  && ok "status lists each check with pass, fail or pending" || no "status checks: $out"
rm -f "$T/checks.out"; touch "$T/nopr"
out=$($REL status 0.2.0 2>&1)
grep -q "warning: no pull request for release/0.2.0" <<<"$out" && ok "status says when there is no pull request" || no "status nopr: $out"
rm -f "$T/nopr"
out=$(QARGI_GH=$T/nogh $REL status 0.2.0 2>&1)
grep -q "warning: gh is not installed, so the pull request checks" <<<"$out" && ok "status without gh warns" || no "status nogh: $out"

# A hosted repository on another forge cannot use the same slug on GitHub.
setans '.repo.url="https://example.net/acme/relci.git"'
: > "$T/gh.log"
rm -f "$T/s/releases/relci-release_0.2.0.json"   # no recorded run of the release head
out=$($REL finish 0.2.0 --ignore-checks "reviewed manually" 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=unsupported" && [ -z "$(tok <<<"$out")" ] && grep -q "run qargi release verify 0.2.0" <<<"$out" \
  && ok "another forge: words alone do not release, the refusal names the local run" || no "other forge, no local pass: rc=$rc $out"
$REL verify 0.2.0 >/dev/null 2>&1 || no "verify the release head for the other forge"
out=$($REL finish 0.2.0 --ignore-checks "reviewed manually" 2>&1); rc=$?; t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "no pull request adapter" <<<"$out" && ! grep -Eq 'pr (list|checks|create)' "$T/gh.log" \
  && ! grep -q '^api ' "$T/gh.log" && ok "another forge gets no GitHub checks and can plan a scoped override" || no "other forge: rc=$rc $out"
new=$(git -C "$R" commit-tree -p release/0.2.0 -m forge 'release/0.2.0^{tree}') && was=$(git -C "$R" rev-parse release/0.2.0) && git -C "$WTP" merge -q --ff-only "$new" || no "a commit for the push to another forge"
: > "$T/gh.log"
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out"); out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$T/origin.git" rev-parse release/0.2.0)" = "$new" ] && [ ! -s "$T/gh.log" ] && grep -q "open the pull request into master yourself" <<<"$out" \
  && grep -Fq 'qargi release finish 0.2.0 --ignore-checks "WORDS"' <<<"$out" && ok "a push to another forge moves the branch, asks nothing of GitHub and names the next steps" || no "push to another forge: rc=$rc $out"
git -C "$WTP" reset -q --hard "$was" && git -C "$T/origin.git" update-ref refs/heads/release/0.2.0 "$was" && git -C "$R" fetch -q origin || no "undo the push to another forge"
setans '.repo.url="https://example.net/acme/other.git"'
out=$($REL finish 0.2.0 --ignore-checks "reviewed manually" --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "a manual review cannot move to another repository" || no "override moved: rc=$rc $out"
setans '.repo.url="https://github.com/acme/relci.git"'

# An override for a failed lookup still requires the remote branch. A plain
# fetch leaves the tracking ref behind after a deletion on the server.
t=$(QARGI_GH=false $REL finish 0.2.0 --ignore-checks "manual review" | tok)
git -C "$T/origin.git" update-ref -d refs/heads/release/0.2.0
out=$(QARGI_GH=false $REL finish 0.2.0 --ignore-checks "manual review" --plan "$t" --approved go 2>&1); rc=$?
[ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-identity finish phase=final && grep -q "cannot confirm release/0.2.0" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "a stale tracking ref cannot stand in for the live release head" || no "deleted head: rc=$rc $out"
git -C "$R" push -q origin release/0.2.0

# --- finish: the plan lists the checks and refuses while one fails or is pending
setchecks 1 '[{"name":"build","bucket":"fail"},{"name":"lint","bucket":"pass"}]'
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=failing" && grep -q "checks of the pull request of release/0.2.0 are failing" <<<"$out" && grep -qx "  check build: fail" <<<"$out" && [ -z "$(tok <<<"$out")" ] && ok "a failing check refuses the plan, which names the check and gives no token" || no "finish failing: rc=$rc $out"
setchecks 8 '[{"name":"build","bucket":"pending"}]'
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=pending" && grep -q "are pending" <<<"$out" && ! grep -q -- "--ignore-checks" <<<"$out" && ok "a pending check refuses the plan and offers no way past" || no "finish pending: rc=$rc $out"
out=$($REL finish 0.2.0 --ignore-checks "" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "needs the reason" <<<"$out" && ok "--ignore-checks needs words" || no "ignore empty: rc=$rc $out"
out=$($REL start 0.2.0 --ignore-checks x 2>&1); rc=$?
[ $rc = 2 ] && grep -q "belongs to release finish" <<<"$out" && ok "--ignore-checks belongs to finish alone" || no "start ignore: rc=$rc $out"
# --ignore-checks at the plan. The recorded local pass holds here, so only the state of the checks decides. What was read and has not passed refuses.
while IFS='|' read -r state rc body; do
  setchecks "$rc" "$body"
  out=$($REL finish 0.2.0 --ignore-checks "the docs job is known to be slow" 2>&1); rc=$?
  if [ "$state" = "rejected by exit" ]; then ! grep -q '^qargi-refusal/1 ' <<<"$out" && grep -q 'are rejected' <<<"$out"; else pr_refusal release-pr-checks finish "phase=plan checks=$state"; fi &&
    [ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "does not cover this: it is only for checks that cannot be read" <<<"$out" && ! grep -q "docs job" <<<"$out" \
    && ok "words do not pass over checks that were read ($state: $body)" || no "words on $state: rc=$rc $out"
done <<'READ'
failing|1|[{"name":"build","bucket":"fail"},{"name":"lint","bucket":"pass"}]
failing|0|[{"name":"build","bucket":"cancel"}]
pending|8|[{"name":"build","bucket":"pending"}]
rejected|0|[{"name":"build","bucket":"skipping"}]
rejected|0|[{"name":"build","bucket":"unheard-of"}]
rejected|0|[{"name":"build","bucket":"fail"},{"name":
rejected by exit|124|[{"name":"build","bucket":"fail"}]
rejected by exit|1|a notice [{"name":"build","bucket":"pending"}]
rejected by exit|8|a notice
READ
touch "$T/nopr"
out=$($REL finish 0.2.0 --ignore-checks "the docs job is known to be slow" 2>&1); rc=$?
rm "$T/nopr"
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=nopr" && [ -z "$(tok <<<"$out")" ] && grep -q "release push 0.2.0), which opens the pull request" <<<"$out" \
  && ok "words do not stand in for a missing pull request, and the refusal names the push" || no "words on nopr: rc=$rc $out"
# What cannot be read: refused without words, planned with them.
setchecks 0 '[]'
for how in nogh lookup exit text none; do
  gh=$T/gh want=unreadable
  case $how in
    nogh) gh=$T/nogh want=nogh;; lookup) gh=false;; exit) setchecks 124 "$green";; text) setchecks 0 'no answer';;
    none) want=noci; setchecks 1 "no checks reported on the 'release/0.2.0' branch";;
  esac
  out=$(QARGI_GH=$gh $REL finish 0.2.0 2>&1); rc=$?
  out2=$(QARGI_GH=$gh $REL finish 0.2.0 --ignore-checks "the docs job is known to be slow" 2>&1); rc2=$?
  [ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "release verify 0.2.0" <<<"$out" && grep -q -- "--ignore-checks" <<<"$out" && [ $rc2 = 0 ] && [ -n "$(tok <<<"$out2")" ] \
    && grep -q "cannot be read ($want.*ignored on your word: the docs job is known to be slow" <<<"$out2" && grep -q -- '--ignore-checks "the docs job is known to be slow"' <<<"$out2" \
    && ok "checks that cannot be read ($how) refuse the plan and can be passed over in words" || no "unreadable $how: rc=$rc $out / rc=$rc2 $out2"
done
t=$(tok <<<"$out2")
# the token covers the words: another reason is another plan
out=$($REL finish 0.2.0 --ignore-checks "another reason" --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "a plan made for other words does not apply" || no "token for other words: rc=$rc $out"
# Only another CI service reports checks, and the released head has no workflow: words and the local pass release it when every check passed.
export PR_TEST_RUN=none
setchecks 0 "$outside"
out=$($REL status 0.2.0 2>&1)
grep -q "warning: every reported check of release/0.2.0 passed (1), but its head has no workflow under .github/workflows/" <<<"$out" && ! grep -q "all passed" <<<"$out" && ok "status says that nothing can prove the checks of another service" || no "outside status: $out"
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=outside" && [ -z "$(tok <<<"$out")" ] && grep -q "release verify 0.2.0), and your own words at a new plan" <<<"$out" \
  && ! grep -q "run-name:\|qargi-release-checks\|Make them readable" <<<"$out" && ok "passed outside checks refuse without words, and no workflow lines are asked for" || no "outside without words: rc=$rc $out"
for api in none partial; do   # partial: the Actions lookup fails, which changes nothing where no workflow is
  out=$(PR_TEST_RUN=$api $REL finish 0.2.0 --ignore-checks "the other service is green" 2>&1); rc=$?; t=$(tok <<<"$out")
  [ $rc = 0 ] && [ -n "$t" ] && grep -q "passed without a workflow that proves them (outside: every reported check passed.*ignored on your word: the other service is green (the whole suite passed at $(git -C "$R" rev-parse release/0.2.0 | cut -c1-12)" <<<"$out" \
    && [ "$($DA plan show "$t" --json | jq -r '.lines[-1] | .label + "=" + .value')" = "checks=outside: every reported check passed, and no workflow under .github/workflows/ at the released head can prove them" ] \
    && ok "words and the local pass plan a release with passed outside checks, and the token binds the state (Actions: $api)" || no "outside with words, $api: rc=$rc $out"
done
mv "$T/s/releases/relci-release_0.2.0.json" "$T/pass.kept" || no "the record of the local pass"
out=$($REL finish 0.2.0 --ignore-checks "the other service is green" 2>&1); rc=$?
mv "$T/pass.kept" "$T/s/releases/relci-release_0.2.0.json"
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=outside" && [ -z "$(tok <<<"$out")" ] && grep -q "run qargi release verify 0.2.0" <<<"$out" && ok "words alone do not pass over outside checks" || no "outside, no local pass: rc=$rc $out"
bad() { jq -c --arg b "$1" '. + [{name:"ci/second",bucket:$b,link:"https://ci.example.net/2"}]' <<<"$outside"; }   # a second outside check beside the passed one
while IFS='|' read -r bucket code state; do
  setchecks "$code" "$(bad "$bucket")"
  out=$($REL finish 0.2.0 --ignore-checks "the other service is down" 2>&1); rc=$?
  [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=$state" && [ -z "$(tok <<<"$out")" ] && grep -q "does not cover this" <<<"$out" && ! grep -q "run-name:\|qargi-release-checks\|service is down" <<<"$out" \
    && ok "one outside check beside a passed one refuses with words ($bucket)" || no "outside $bucket: rc=$rc $out"
  # The same at the second read, in the apply of a plan that showed passed checks, once for each state.
  case $bucket in cancel|unheard-of) continue;; esac
  setchecks 0 "$outside"; t=$($REL finish 0.2.0 --ignore-checks "the other service is green" | tok); thenchecks "$code" "$(bad "$bucket")"
  out=$($REL finish 0.2.0 --ignore-checks "the other service is green" --plan "$t" --approved go 2>&1); rc=$?
  why=''; [ "$bucket" != skipping ] || why='Reason: the check "ci/second" did not pass'
  [ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=apply checks=$state" && grep -q "nothing was merged or pushed.*$why" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
    && ok "and at the apply ($bucket)" || no "outside apply $bucket: rc=$rc $out"
done <<'OUTSIDE'
fail|1|failing
cancel|1|failing
pending|8|pending
skipping|0|rejected
unheard-of|0|rejected
OUTSIDE
# Two apps report a check with one name. gh lists only the one that started last, which passed, and the combined state of the commit counts both.
setchecks 0 "$outside"
while IFS='|' read -r result code state; do
  echo "$code SUCCESS $result" > "$T/pr.combined"
  out=$($REL finish 0.2.0 --ignore-checks "green outside" 2>&1); rc=$?
  [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=$state" && [ -z "$(tok <<<"$out")" ] && grep -q "does not cover this.*Reason: .*combined state of the commit" <<<"$out" && ! grep -q "every reported check" <<<"$out" \
    && ok "a check that gh leaves out for another of its name refuses with words ($result, exit $code)" || no "hidden $result $code: rc=$rc $out"
  rm "$T/pr.combined"; t=$($REL finish 0.2.0 --ignore-checks "green outside" | tok); echo "$code SUCCESS $result" > "$T/pr.combined.next"
  out=$($REL finish 0.2.0 --ignore-checks "green outside" --plan "$t" --approved go 2>&1); rc=$?
  [ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=apply checks=$state" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "and at the apply ($result, exit $code)" || no "hidden apply $result $code: rc=$rc $out"
done <<'HIDDEN'
FAILURE|0|failing
IN_PROGRESS|0|pending
SKIPPED|0|rejected
FAILURE|1|rejected
HIDDEN
echo "0 SUCCESS" > "$T/pr.combined"; echo "1 SUCCESS" > "$T/pr.combined.next"
out=$($REL finish 0.2.0 --ignore-checks "green outside" --plan "$t" --approved go 2>&1); rc=$?
[ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=apply checks=unreadable" && grep -q "do not cover this one (unreadable: the lookup of the combined state" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "a combined state that cannot be read is not the state the words were given for" || no "combined state unreadable: rc=$rc $out"
rm "$T/pr.combined"
unset PR_TEST_RUN
setchecks 1 "no checks reported on the 'release/0.2.0' branch"
# No checks reported: a workflow of the released commit means there is something to read, one in the work tree alone does not.
mkdir -p "$WTP/.github/workflows" && echo "on: pull_request" > "$WTP/.github/workflows/ci.yml"
out=$($REL finish 0.2.0 --ignore-checks "there is no CI" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "cannot be read (noci" <<<"$out" && ok "a workflow that is not committed is none of the released head" || no "uncommitted workflow: rc=$rc $out"
was=$(git -C "$R" rev-parse release/0.2.0)
git -C "$WTP" add .github && git -C "$WTP" commit -q -m "A workflow" && git -C "$R" push -q origin release/0.2.0 && with=$(git -C "$R" rev-parse release/0.2.0) || no "commit a workflow"
out=$($REL finish 0.2.0 --ignore-checks "there is no CI" 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=nochecks" && [ -z "$(tok <<<"$out")" ] && ok "no checks reported refuses with words when the released head has a workflow" || no "nochecks: rc=$rc $out"
setchecks 0 "$outside"; $REL verify 0.2.0 >/dev/null 2>&1 || no "verify the head with a workflow"
out=$(PR_TEST_RUN=none $REL finish 0.2.0 --ignore-checks "the other service is green" 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=rejected" && [ -z "$(tok <<<"$out")" ] && grep -Fq '# qargi-release-checks: ["JOB", ...]' <<<"$out" && ok "passed outside checks do not stand in for a workflow that the released head has" || no "outside beside a workflow: rc=$rc $out"
# A workflow file that master has and the released head does not: the plan names it, and so does the reason its token binds.
git -C "$WTP" reset -q --hard "$was" && git -C "$R" push -q --force origin release/0.2.0 && m0=$(git -C "$R" rev-parse master) || no "undo the workflow for a moment"
setchecks 1 "no checks reported on the 'release/0.2.0' branch"; $REL verify 0.2.0 >/dev/null 2>&1 || no "verify the head without the workflow"
g2=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$g2" master && mkdir -p "$g2/.github/workflows" && echo "on: push" > "$g2/.github/workflows/old.yml" && git -C "$g2" add -A \
  && git -C "$g2" commit -q -m "A workflow on master" && wf=$(git -C "$g2" rev-parse HEAD) && git -C "$R" worktree remove --force "$g2" && git -C "$R" update-ref refs/heads/master "$wf" || no "a workflow on master"
out=$($REL finish 0.2.0 --ignore-checks "there is no CI" 2>&1); rc=$?; gone="warning: master has the workflow .github/workflows/old.yml, and the released head ${was:0:12} does not"
[ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && grep -qxF "$gone" <<<"$out" && grep -q "cannot be read (noci: .*lacks workflow files that master has: .github/workflows/old.yml); ignored on your word" <<<"$out" \
  && [ "$($DA plan show "$(tok <<<"$out")" --json | jq -r '.lines[-1].value')" = "noci: no workflow under .github/workflows/ at the released head; the released head lacks workflow files that master has: .github/workflows/old.yml" ] \
  && ok "a release without a workflow of master is planned, and the plan and its token name the file" || no "workflow gone: rc=$rc $out"
setchecks 0 "$outside"
out=$(PR_TEST_RUN=none $REL finish 0.2.0 --ignore-checks "the tests moved" 2>&1); rc=$?
[ $rc = 0 ] && grep -qxF "$gone" <<<"$out" && [ "$($DA plan show "$(tok <<<"$out")" --json | jq -r '.lines[-1].value')" = "outside: every reported check passed, and no workflow under .github/workflows/ at the released head can prove them; the released head lacks workflow files that master has: .github/workflows/old.yml" ] \
  && ok "the same with passed checks of another service" || no "workflow gone, outside: rc=$rc $out"
out=$(PR_TEST_RUN=none $REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=outside" && grep -qxF "$gone" <<<"$out" && [ -z "$(tok <<<"$out")" ] && ok "and not without words" || no "workflow gone, outside, no words: rc=$rc $out"
git -C "$R" update-ref refs/heads/master "$m0" && git -C "$WTP" merge -q --ff-only "$with" && git -C "$R" push -q origin release/0.2.0 || no "put the workflow back"
# The local pass is of exactly the released commit: the one of the head before does not count.
out=$(QARGI_GH=$T/nogh $REL finish 0.2.0 --ignore-checks "gh is away" 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=nogh" && [ -z "$(tok <<<"$out")" ] && grep -q "run qargi release verify 0.2.0" <<<"$out" && ! grep -q "gh is away" <<<"$out" \
  && ok "a pass at another head is no local pass, and the refusal names the run" || no "stale pass: rc=$rc $out"
git -C "$WTP" reset -q --hard "$was" && git -C "$R" push -q --force origin release/0.2.0 && git -C "$R" fetch -q origin || no "undo the workflow"
setans '.test_command="false"'; $REL verify 0.2.0 >/dev/null 2>&1
out=$(QARGI_GH=$T/nogh $REL finish 0.2.0 --ignore-checks "gh is away" 2>&1); rc=$?
[ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "run qargi release verify 0.2.0" <<<"$out" && ok "a failed local run is no pass" || no "failed local run: rc=$rc $out"
setans '.test_command="true"'; $REL verify 0.2.0 >/dev/null 2>&1 || no "verify the release head again"
# The words count for the state of their plan. The token binds it.
refused_state() { # LABEL: nothing was tagged, and the plan is stale because the checks are in another state
  [ $rc = 1 ] && grep -q '"code":"plan-stale".*"detail":"moved=[a-z,-]*checks[" ]' <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "$1" || no "$1: rc=$rc $out"
}
setchecks 0 "$green"
t=$($REL finish 0.2.0 --ignore-checks "just in case" | tok)
out=$(QARGI_GH=$T/nogh $REL finish 0.2.0 --ignore-checks "just in case" --plan "$t" --approved go 2>&1); rc=$?
[ -n "$t" ] && refused_state "words planned while the checks passed do not cover checks that cannot be read at the apply"
t=$(QARGI_GH=$T/nogh $REL finish 0.2.0 --ignore-checks "gh is away" | tok)
setchecks 124 "$green"
out=$($REL finish 0.2.0 --ignore-checks "gh is away" --plan "$t" --approved go 2>&1); rc=$?
[ -n "$t" ] && refused_state "words for one reason do not cover another"
# The second read, in the apply: failing, and unreadable, after a plan and a first read that passed.
for late in 'failing|1|[{"name":"build","bucket":"fail"}]' "unreadable|124|$green"; do
  IFS='|' read -r state code body <<<"$late"
  setchecks 0 "$green"
  t=$($REL finish 0.2.0 --ignore-checks "just in case" | tok)
  thenchecks "$code" "$body"
  out=$($REL finish 0.2.0 --ignore-checks "just in case" --plan "$t" --approved go 2>&1); rc=$?
  [ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=apply checks=$state" && grep -q "nothing was merged or pushed" <<<"$out" && ! grep -q "ignored on your word\|just in case" <<<"$out" \
    && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "words given while the checks passed do not cover $state checks at the apply" || no "apply $state: rc=$rc $out"
done
# the apply reads the checks again: a check that fails after the plan refuses it
setchecks 0 "$green"
t=$($REL finish 0.2.0 | tok)
setchecks 1 '[{"name":"build","bucket":"fail"}]'
out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=failing" && grep -q "checks of the pull request of release/0.2.0 are failing" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "a check that fails between plan and apply refuses the apply and tags nothing" || no "apply failing: rc=$rc $out"
# no gh, no words: the plan refuses, as its apply would
out=$(QARGI_GH=$T/nogh $REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "warning: gh is not installed" <<<"$out" && grep -q "gh is needed to read the pull request's checks" <<<"$out" && ok "without gh the plan refuses" || no "finish nogh plan: rc=$rc $out"
# A failure that starts during the project's last check must block the tag
# and push, also with words, which were given while the checks passed.
setans ".release.finish_check=[\"cp\",\"$T/late\",\"$T/checks.out\"]"
old=$(git -C "$T/origin.git" rev-parse master)
setchecks 0 "$green"
t=$($REL finish 0.2.0 | tok)
for late in pending fail; do
  setchecks 0 "$green"
  printf '[{"name":"build","bucket":"%s"}]\n' "$late" > "$T/late"
  out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
  [ "$rc" = 1 ] && pr_refusal release-pr-checks finish "phase=final checks=${late/fail/failing}" && grep -q "checks are $late.*at final confirmation" <<<"$out" \
    && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
    && ! git -C "$T/origin.git" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
    && [ "$(git -C "$T/origin.git" rev-parse master)" = "$old" ] \
    && ok "final confirmation stops on $late" || no "late $late: rc=$rc $out"
done
final_words() { # STATE LABEL: nothing was tagged or pushed at the final confirmation, whatever the words
  [ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=final checks=$1" && ! grep -q "ignored on your word\|reviewed by hand" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
    && [ "$(git -C "$T/origin.git" rev-parse master)" = "$old" ] && ok "$2" || no "$2: rc=$rc $out"
}
echo '[{"name":"build","bucket":"fail"}]' > "$T/late"; setchecks 0 "$green"
t=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" | tok)
out=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" --plan "$t" --approved go 2>&1); rc=$?
final_words failing "words given while the checks passed do not cover a failure at the final confirmation"
echo 'no answer' > "$T/late"; setchecks 0 "$green"
out=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" --plan "$t" --approved go 2>&1); rc=$?
final_words unreadable "nor checks that cannot be read by then"
# Outside checks that passed at the plan and the apply, and no longer at the final confirmation.
export PR_TEST_RUN=none
for late in 'fail failing' 'pending pending' 'skipping rejected'; do
  setchecks 0 "$outside"; bad "${late% *}" > "$T/late"
  t=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" | tok)
  out=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" --plan "$t" --approved go 2>&1); rc=$?
  [ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=final checks=${late#* }" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ "$(git -C "$T/origin.git" rev-parse master)" = "$old" ] \
    && ok "words for passed outside checks do not cover ${late% *} at the final confirmation" || no "outside, late $late: rc=$rc $out"
done
setans ".release.finish_check=[\"cp\",\"$T/late\",\"$T/pr.combined\"]"
for late in 'FAILURE failing' 'IN_PROGRESS pending'; do
  setchecks 0 "$outside"; echo "0 SUCCESS ${late% *}" > "$T/late"
  t=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" | tok)
  out=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/pr.combined"
  [ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=final checks=${late#* }" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ "$(git -C "$T/origin.git" rev-parse master)" = "$old" ] \
    && ok "nor another check of the same name that is ${late% *} by then" || no "outside, late and hidden $late: rc=$rc $out"
done
unset PR_TEST_RUN
setans 'del(.release.finish_check)'
# The merge into master is what is released. When its tree is not the tested one, the local pass is of something else.
setchecks 124 "$green"
m0=$(git -C "$R" rev-parse master)
g2=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$g2" master && echo by-hand > "$g2/only-master.txt" && git -C "$g2" add -A && git -C "$g2" commit -q -m "A commit on master alone" \
  && git -C "$R" update-ref refs/heads/master "$(git -C "$g2" rev-parse HEAD)" && git -C "$R" push -q origin master || no "a commit on master alone"
git -C "$R" worktree remove --force "$g2"
old=$(git -C "$T/origin.git" rev-parse master)
t=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" | tok)
out=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" --plan "$t" --approved go 2>&1); rc=$?
[ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=final checks=unreadable" && grep -q "the merge into master has another tree" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && [ "$(git -C "$T/origin.git" rev-parse master)" = "$old" ] && ok "a merge with another tree than the tested head is not covered by the local pass" || no "other tree: rc=$rc $out"
setchecks 0 "$outside"
t=$(PR_TEST_RUN=none $REL finish 0.2.0 --ignore-checks "reviewed by hand" | tok)
out=$(PR_TEST_RUN=none $REL finish 0.2.0 --ignore-checks "reviewed by hand" --plan "$t" --approved go 2>&1); rc=$?
[ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=final checks=outside" && grep -q "the merge into master has another tree" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && [ "$(git -C "$T/origin.git" rev-parse master)" = "$old" ] && ok "nor with passed outside checks" || no "other tree, outside: rc=$rc $out"
setchecks 124 "$green"
git -C "$R" update-ref refs/heads/master "$m0" && git -C "$R" push -q --force origin master && git -C "$R" fetch -q origin || no "undo the commit on master"
t=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" | tok)
out=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && grep -q "checks ignored on your word: reviewed by hand" <<<"$out" && grep -q "checks ignored: reviewed by hand (scope: github.com/acme/relci master release/0.2.0 $(git -C "$R" rev-parse 0.2.0^2) #8) (reason: unreadable: gh pr checks failed (exit 124); whole suite passed at $(git -C "$R" rev-parse 0.2.0^2))" "$T/s/audit.log" \
  && ok "finish with --ignore-checks merges, tags and records the words in its output and the audit log" || no "finish ignored: rc=$rc $out"
[ ! -e "$WTP" ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "finish removed the fix worktree and the branch" || no "worktree left: $(git -C "$R" worktree list)"

# --- status after the release: the checklist
setans '.release.assets=["dist/app.tar.gz"] | .release.sign={key:"/nowhere"} | .release.after_steps=["update the website for {version}","announce it"]'
echo missing > "$T/release.state"; : > "$T/assets.out"
out=$($REL status 0.2.0 2>&1)
grep -q "after the release 0.2.0" <<<"$out" && grep -q "tag 0.2.0: pushed to origin" <<<"$out" && grep -q "GitHub release: MISSING (qargi release publish 0.2.0)" <<<"$out" && grep -q "after-steps (release.after_steps" <<<"$out" \
  && grep -qF -- "[pending] update the website for 0.2.0 (lead)" <<<"$out" && grep -qF -- "[pending] announce it (lead)" <<<"$out" && ok "status after the release: tag pushed, release missing, the after-steps" || no "checklist missing: $out"
echo found > "$T/release.state"; echo "app.tar.gz" > "$T/assets.out"
out=$($REL status 0.2.0 2>&1)
grep -q "GitHub release: published" <<<"$out" && grep -q "asset app.tar.gz: present" <<<"$out" && grep -q "list relci-0.2.0.SHA256SUMS: NOT attached to the release" <<<"$out" && grep -q "signature relci-0.2.0.SHA256SUMS.sig: UNSIGNED" <<<"$out" && ok "a published release: the asset is present, the list and its signature are not" || no "checklist found: $out"
printf 'app.tar.gz\nrelci-0.2.0.SHA256SUMS\nrelci-0.2.0.SHA256SUMS.sig\n' > "$T/assets.out"
out=$($REL status 0.2.0 2>&1)
grep -q "list relci-0.2.0.SHA256SUMS: attached" <<<"$out" && grep -q "signature relci-0.2.0.SHA256SUMS.sig: attached" <<<"$out" && ok "an attached list and signature are said so" || no "checklist signed: $out"
: > "$T/assets.out"
out=$($REL status 0.2.0 2>&1)
grep -q "asset app.tar.gz: MISSING from the release" <<<"$out" && ok "an asset that is not on the release is missing" || no "checklist asset missing: $out"
# a glob and a {version} entry are matched by their base name against the release's assets
setans '.release.assets=["dist/*.tar.gz","dist/app-{version}.zip","out/none-*.txt"]'
printf 'app.tar.gz\napp-0.2.0.zip\n' > "$T/assets.out"
out=$($REL status 0.2.0 2>&1)
grep -q "asset \*.tar.gz: present (app.tar.gz)" <<<"$out" && grep -q "asset app-0.2.0.zip: present" <<<"$out" && grep -q "asset none-\*.txt: MISSING from the release" <<<"$out" && ! grep -q "asset app-{version}" <<<"$out" \
  && ok "a glob and a {version} entry of release.assets are matched against the assets of the release" || no "glob assets: $out"
: > "$T/assets.out"
out=$($REL status 0.2.0 2>&1)
grep -q "asset \*.tar.gz: MISSING from the release" <<<"$out" && grep -q "asset app-0.2.0.zip: MISSING from the release" <<<"$out" && ok "and are missing when no asset matches" || no "glob assets missing: $out"
setans '.release.assets=["dist/app.tar.gz"]'
git -C "$R" push -q origin :refs/tags/0.2.0 2>/dev/null || git -C "$T/origin.git" tag -d 0.2.0 >/dev/null
out=$($REL status 0.2.0 2>&1)
grep -q "tag 0.2.0: NOT on origin" <<<"$out" && ok "a tag that origin does not have is said so" || no "checklist tag: $out"
setans 'del(.release.after_steps)'
out=$($REL status 0.2.0 2>&1)
! grep -q "after-steps" <<<"$out" && ok "no after_steps, no such lines" || no "after steps without the answer: $out"
git -C "$R" checkout -q parked 2>/dev/null
# --ignore-checks over checks that passed: nothing was ignored, so the audit log and the output do not say so
setans 'del(.release)'; git -C "$R" push -q origin develop 2>/dev/null
$REL verify 0.2.1 >/dev/null 2>&1; rstart 0.2.1 --allow-empty-notes >/dev/null 2>&1 || no "release 0.2.1 could not start"
t=$($REL push 0.2.1 | tok); $REL push 0.2.1 --plan "$t" --approved go >/dev/null 2>&1
setchecks 0 "$green"
out=$($REL finish 0.2.1 --ignore-checks "just in case" 2>&1); t=$(tok <<<"$out")
grep -q "the checks passed, so --ignore-checks changes nothing" <<<"$out" && ! grep -q "your words are recorded" <<<"$out" && ok "the plan says --ignore-checks changes nothing when the checks passed" || no "ignore on pass plan: $out"
out=$($REL finish 0.2.1 --ignore-checks "just in case" --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.2.1 >/dev/null && ! grep -q "checks ignored" <<<"$out" && ! grep -q "just in case" "$T/s/audit.log" && grep -q 'release:finish.*relci 0.2.1' "$T/s/audit.log" \
  && ok "the words are not recorded when the checks passed" || no "ignore on pass apply: rc=$rc $out $(tail -3 "$T/s/audit.log")"
# A whole release whose checks only another service reports: planned, applied and confirmed on words and the local pass, which the audit line keeps.
$REL verify 0.3.0 >/dev/null 2>&1; rstart 0.3.0 --allow-empty-notes >/dev/null 2>&1 || no "release 0.3.0 could not start"
t=$($REL push 0.3.0 | tok); $REL push 0.3.0 --plan "$t" --approved go >/dev/null 2>&1; $REL verify 0.3.0 >/dev/null 2>&1 || no "verify 0.3.0"
setchecks 0 "$outside"; h=$(git -C "$R" rev-parse release/0.3.0)
t=$(PR_TEST_RUN=none $REL finish 0.3.0 --ignore-checks "green on the other service" | tok)
out=$(PR_TEST_RUN=none $REL finish 0.3.0 --ignore-checks "green on the other service" --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$T/origin.git" rev-parse -q --verify "refs/tags/0.3.0^{commit}")" = "$(git -C "$R" rev-parse master)" ] && grep -q "passed without a workflow that proves them at final confirmation (outside:" <<<"$out" \
  && grep -Fq "checks ignored: green on the other service (scope: github.com/acme/relci master release/0.3.0 $h #1) (reason: outside: every reported check passed, and no workflow under .github/workflows/ at the released head can prove them; whole suite passed at $h)" "$T/s/audit.log" \
  && ok "a release with passed outside checks goes out, and the audit line has the words, the reason and the local pass" || no "outside finish: rc=$rc $out $(tail -2 "$T/s/audit.log")"
setchecks 0 "$green"
# Exercise the persisted scope and the first guard on signed resume without
# a key. A changed PR must never authorize a push under the recorded override.
setans '.release.tag_sign=true | .owner={principal:"owner@test.invalid", application:"ssh:relci-owner"}'
$REL verify 0.2.2 >/dev/null 2>&1; rstart 0.2.2 --allow-empty-notes >/dev/null 2>&1 || no "release 0.2.2 could not start"
# A command failure provides no PR evidence. Only a plan made explicitly
# in this state permits a branch push, with failure reported afterwards.
out=$(QARGI_GH=false $REL push 0.2.2 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && grep -q "this plan only pushes the branch" <<<"$out" && ok "an unavailable lookup gives a branch-only plan" || no "unavailable lookup: $out"
out=$($REL push 0.2.2 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && ! git -C "$T/origin.git" rev-parse -q --verify refs/heads/release/0.2.2 >/dev/null \
  && ok "a branch-only token cannot open a PR when service returns" || no "lookup changed: rc=$rc $out"
out=$(QARGI_GH=false $REL push 0.2.2 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && ! grep -q '^qargi-refusal/1 ' <<<"$out" && grep -q "no pull request was verified" <<<"$out" && ! grep -q "updated PR" <<<"$out" \
  && [ "$(git -C "$T/origin.git" rev-parse release/0.2.2)" = "$(git -C "$R" rev-parse release/0.2.2)" ] \
  && ok "a failed lookup allows only the planned branch push and cannot claim PR success" || no "branch push: rc=$rc $out"

touch "$T/wrong-url"
t=$($REL push 0.2.2 | tok); out=$($REL push 0.2.2 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-identity push phase=after-push && grep -q "pushed release/0.2.2, but could not confirm the identity" <<<"$out" && ! grep -q "and opened:" <<<"$out" \
  && ok "creation requires the returned URL and observed PR number to agree" || no "wrong create URL: rc=$rc $out"
rm "$T/wrong-url"
t=$($REL push 0.2.2 | tok); $REL push 0.2.2 --plan "$t" --approved go >/dev/null 2>&1 || no "push 0.2.2"
t=$($REL finish 0.2.2 --ignore-checks "reviewed manually" | tok)
out=$($REL finish 0.2.2 --ignore-checks "reviewed manually" --plan "$t" --approved go 2>&1); rc=$?
rec=$T/s/finish-intent/relci-release-0.2.2.json
scope="github.com/acme/relci master release/0.2.2 $(git -C "$R" rev-parse release/0.2.2) #1"
[ $rc = 4 ] && [ "$(jq -r '.ctx.pr_scope' "$rec")" = "$scope" ] \
  && ok "the preparation records the exact PR scope" || no "preparation: rc=$rc $out"
cp "$rec" "$T/prepared"
echo 9 > "$T/pr.num"
out=$($REL finish 0.2.2 2>&1); rc=$?; drop=$(tok <<<"$out")
[ "$rc" = 0 ] && [ -n "$drop" ] && grep -Fq "changed since preparation from $scope to ${scope%#1}#9" <<<"$out" &&
  grep -q "gives that preparation up" <<<"$out" && ! grep -q "awaits the owner's signature" <<<"$out" &&
  cmp -s "$rec" "$T/prepared" && ok "a replacement before signing gets a separate plan" || no "prepared replacement: $out"
echo 10 > "$T/pr.num"
out=$($REL finish 0.2.2 --plan "$drop" --approved drop 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'plan-stale' <<<"$out" && cmp -s "$rec" "$T/prepared" &&
  ok "the abandonment plan binds the replacement number" || no "another replacement: $out"
echo two > "$T/mode"
out=$($REL finish 0.2.2 2>&1); rc=$?
rm "$T/mode"
out2=$(QARGI_GH=false $REL finish 0.2.2 2>&1); rc2=$?
[ "$rc" = 1 ] && [ "$rc2" = 1 ] && [ -z "$(tok <<<"$out$out2")" ] && cmp -s "$rec" "$T/prepared" &&
  ok "ambiguity and outage preserve the unsigned preparation" || no "prepared lookup: $out / $out2"
echo 1 > "$T/pr.num"
out=$($REL finish 0.2.2 2>&1); rc=$?
[ "$rc" = 4 ] && cmp -s "$rec" "$T/prepared" && ok "the original PR still awaits signing" || no "same PR: $out"
# Stand in for the pause after signing. There is no signature or tag to publish.
jq '.state="signed" | .refs[2].new=.refs[2].commit' "$rec" > "$T/paused" && mv "$T/paused" "$rec"
# The checks are read again before the signature. The recorded words cover the state recorded with them, here passed checks, and nothing else.
[ "$(jq -r '.ctx.checks_for' "$rec")" = pass ] && $REL verify 0.2.2 >/dev/null 2>&1 && ok "the preparation records the state of the checks" || no "recorded state: $(jq -c .ctx "$rec")"
cp "$rec" "$T/prepared"
resume_refuses() { # STATE LABEL
  [ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=resume checks=$1" && [ -z "$(tok <<<"$out")" ] && ! grep -q "ignored on\|reviewed manually" <<<"$out" && cmp -s "$rec" "$T/prepared" && ok "$2" || no "$2: rc=$rc $out"
}
setchecks 1 '[{"name":"build","bucket":"fail"}]'
out=$($REL finish 0.2.2 2>&1); rc=$?; resume_refuses failing "the signed resume refuses failing checks with recorded words"
setchecks 8 '[{"name":"build","bucket":"pending"}]'
out=$($REL finish 0.2.2 2>&1); rc=$?; resume_refuses pending "the signed resume refuses pending checks with recorded words"
setchecks 124 "$green"
out=$($REL finish 0.2.2 2>&1); rc=$?; resume_refuses unreadable "words recorded while the checks passed do not cover checks that cannot be read at the resume"
jq '.ctx.checks_for="unreadable: gh pr checks failed (exit 1)"' "$T/prepared" > "$rec"; cp "$rec" "$T/prepared"
out=$($REL finish 0.2.2 2>&1); rc=$?; resume_refuses unreadable "nor do words recorded for another reason"
jq '.ctx.checks_for="unreadable: gh pr checks failed (exit 124)"' "$T/prepared" > "$rec"
out=$($REL finish 0.2.2 2>&1)
grep -q "cannot be read (unreadable: gh pr checks failed (exit 124)); ignored on the words recorded at the preparation: reviewed manually" <<<"$out" && ! grep -q '"code":"release-pr-checks"' <<<"$out" \
  && ok "words recorded for this state hold at the resume, with the local pass" || no "resume, same state: $out"
setchecks 0 "$green"
echo two > "$T/mode"
out=$($REL finish 0.2.2 2>&1); rc=$?
[ $rc = 1 ] && grep -q "pull request identity changed since preparation" <<<"$out" && [ -z "$(tok <<<"$out")" ] \
  && ! git -C "$T/origin.git" rev-parse -q --verify refs/tags/0.2.2 >/dev/null \
  && ok "ambiguous PRs cannot abandon a preparation or use its override" || no "resume: rc=$rc $out"
rm "$T/mode"
out=$(QARGI_GH=false $REL finish 0.2.2 2>&1); rc=$?
[ "$rc" = 1 ] && [ -z "$(tok <<<"$out")" ] && [ -f "$rec" ] && ok "an outage keeps the preparation" || no "outage: $out"
echo 9 > "$T/pr.num"
out=$($REL finish 0.2.2 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "pull request identity changed since preparation" <<<"$out" && grep -q 'plan-stale' <<<"$out" \
  && [ -f "$rec" ] && ! git -C "$T/origin.git" rev-parse -q --verify refs/tags/0.2.2 >/dev/null \
  && ok "signed resume refuses a replacement PR even with recorded override words" || no "resume: rc=$rc $out"
fi
cd / && rm -rf "$T"
exit $fail

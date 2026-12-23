#!/usr/bin/env bash
# `qargi release` and the pull request's CI: fix makes a worktree on the release branch and --push re-pushes it, push says "updated PR #N" when
# the pull request is open, status shows the checks and the checklist after the release, finish lists the checks and refuses on failing or
# pending ones unless --ignore-checks gives the person's words. GitHub is a stub ($QARGI_GH), never reached.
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
    cat "$T/checks.out"; exit "$(cat "$T/checks.rc")";;
  *"release view"*"--json assets"*) cat "$T/assets.out" 2>/dev/null;;
  *"release view"*) if [ "$(cat "$T/release.state" 2>/dev/null)" = found ]; then echo "title"; else echo "release not found" >&2; exit 1; fi;;
esac
G
chmod +x "$T/gh"; export QARGI_GH=$T/gh
green='[{"name":"build","bucket":"pass","link":"https://github.com/acme/relci/actions/runs/81/job/91"}]'
setchecks() { printf '%s\n' "$2" > "$T/checks.out"; echo "$1" > "$T/checks.rc"; }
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
out=$($REL finish 0.2.0 2>&1); t=$(tok <<<"$out")
grep -q "warning: no pull request for release/0.2.0" <<<"$out" && ! grep -q 'all passed' <<<"$out" && [ -n "$t" ] &&
  out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && pr_refusal release-pr-checks finish "phase=apply checks=nopr" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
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
    ! grep -q '^qargi-refusal/1 ' <<<"$out" && grep -q 'CI evidence lookup or decoder failed' <<<"$out" && ! grep -q 'run-name:' <<<"$out"
  else
    pr_refusal release-pr-checks finish "phase=plan checks=unverified" &&
      more=$(grep '^  more: ' <<<"$out") && grep -Fq "$RUN_LINE" <<<"$more" && grep -Fq '# qargi-release-checks: ["JOB", ...]' <<<"$more" &&
      grep -Fq docs/flow/git-flow.md <<<"$more" && grep -Fq 'release fix 0.2.0' <<<"$more" && grep -Fq -- '--ignore-checks' <<<"$more"
  fi &&
    [ "$rc" = 1 ] && grep -q 'are unverified' <<<"$out" && [ -z "$(tok <<<"$out")" ] && [ "$(release_refs)" = "$before" ] \
    && ok "no finish on $mode evidence" || no "$mode finish: rc=$rc $out"
done
out=$(PR_TEST_RUN=target $REL finish 0.2.0 --ignore-checks "manual review" 2>&1)
[ -n "$(tok <<<"$out")" ] && grep -q 'unverified.*ignored on your word' <<<"$out" \
  && ok "an unverified run can be overridden for this scope" || no "override run: $out"
for status in 124 255; do
  for bucket in fail pending; do
    setchecks "$status" "[{\"name\":\"build\",\"bucket\":\"$bucket\"}]"
    out=$($REL finish 0.2.0 2>&1); rc=$?
    [ "$rc" = 1 ] && [ -z "$(tok <<<"$out")" ] && ! grep -q '^qargi-refusal/1 ' <<<"$out" &&
      grep -Fq "gh pr checks failed (exit $status)" <<<"$out" && [ "$(release_refs)" = "$before" ] &&
      ok "failed checks command ($status) cannot establish $bucket" || no "checks $status $bucket: rc=$rc $out"
  done
done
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
out=$($REL finish 0.2.0 2>&1); t=$(tok <<<"$out")
out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=apply checks=nochecks" && grep -q "nochecks" <<<"$out" && ok "empty successful CLI output cannot pass" || no "empty checks: rc=$rc $out"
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

# An override for no PR still requires the remote branch. A plain fetch
# leaves the tracking ref behind after a deletion on the server.
touch "$T/nopr"
t=$($REL finish 0.2.0 --ignore-checks "manual review" | tok)
git -C "$T/origin.git" update-ref -d refs/heads/release/0.2.0
out=$($REL finish 0.2.0 --ignore-checks "manual review" --plan "$t" --approved go 2>&1); rc=$?
[ -n "$t" ] && [ $rc = 1 ] && pr_refusal release-pr-identity finish phase=final && grep -q "cannot confirm release/0.2.0" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "a stale tracking ref cannot stand in for the live release head" || no "deleted head: rc=$rc $out"
git -C "$R" push -q origin release/0.2.0
rm "$T/nopr"

# --- finish: the plan lists the checks and refuses while one fails or is pending
setchecks 1 '[{"name":"build","bucket":"fail"},{"name":"lint","bucket":"pass"}]'
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=failing" && grep -q "checks of the pull request of release/0.2.0 are failing" <<<"$out" && grep -qx "  check build: fail" <<<"$out" && [ -z "$(tok <<<"$out")" ] && ok "a failing check refuses the plan, which names the check and gives no token" || no "finish failing: rc=$rc $out"
setchecks 8 '[{"name":"build","bucket":"pending"}]'
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=pending" && grep -q "are pending" <<<"$out" && grep -q -- "--ignore-checks" <<<"$out" && ok "a pending check refuses the plan and names the way past" || no "finish pending: rc=$rc $out"
out=$($REL finish 0.2.0 --ignore-checks "" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "needs the reason" <<<"$out" && ok "--ignore-checks needs words" || no "ignore empty: rc=$rc $out"
out=$($REL start 0.2.0 --ignore-checks x 2>&1); rc=$?
[ $rc = 2 ] && grep -q "belongs to release finish" <<<"$out" && ok "--ignore-checks belongs to finish alone" || no "start ignore: rc=$rc $out"
out=$($REL finish 0.2.0 --ignore-checks "the docs job is known to be slow" 2>&1); rc=$?
t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "ignored on your word: the docs job is known to be slow" <<<"$out" && grep -q -- '--ignore-checks "the docs job is known to be slow"' <<<"$out" && ok "with --ignore-checks the plan goes on, and the apply line carries the words" || no "finish ignore plan: rc=$rc $out"
# the token covers the words: another reason is another plan
out=$($REL finish 0.2.0 --ignore-checks "another reason" --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "a plan made for other words does not apply" || no "token for other words: rc=$rc $out"
# the apply reads the checks again: a check that fails after the plan refuses it
setchecks 0 "$green"
t=$($REL finish 0.2.0 | tok)
setchecks 1 '[{"name":"build","bucket":"fail"}]'
out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && pr_refusal release-pr-checks finish "phase=plan checks=failing" && grep -q "checks of the pull request of release/0.2.0 are failing" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "a check that fails between plan and apply refuses the apply and tags nothing" || no "apply failing: rc=$rc $out"
# no gh: the plan warns, the apply refuses unless the words are given
out=$(QARGI_GH=$T/nogh $REL finish 0.2.0 2>&1); rc=$?
t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "warning: gh is not installed" <<<"$out" && ok "without gh the plan warns and goes on" || no "finish nogh plan: rc=$rc $out"
out=$(QARGI_GH=$T/nogh $REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "gh is needed to read the pull request's checks" <<<"$out" && ok "and the apply refuses" || no "finish nogh apply: rc=$rc $out"
# no pull request: a warning in the plan
touch "$T/nopr"
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "warning: no pull request for release/0.2.0" <<<"$out" && ok "no pull request is a warning in the plan" || no "finish nopr: rc=$rc $out"
rm -f "$T/nopr"
# A failure that starts during the project's last check must block the tag
# and push. With words supplied but initially unused it must be audited.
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
setchecks 0 "$green"
t=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" | tok)
out=$($REL finish 0.2.0 --ignore-checks "reviewed by hand" --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && grep -q "checks ignored on your word: reviewed by hand" <<<"$out" && grep -q "checks ignored: reviewed by hand (scope: github.com/acme/relci master release/0.2.0 $(git -C "$R" rev-parse 0.2.0^2) #8)" "$T/s/audit.log" \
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

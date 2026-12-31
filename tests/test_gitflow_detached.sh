#!/usr/bin/env bash
# Detached long-lived branches (answers repo.detached) on a throwaway repository with a bare origin: no merge between such a
# branch and the git-flow branches, in either direction; tasks cut from it merge into it with a plan and a token.
# Run: tests/test_gitflow_detached.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_RUN_TMP=$T
mkdir -p "$HOME" "$T/c/projects"
R=$T/app; git init -q -b master "$R"; git init -q --bare "$T/origin.git"
echo base > "$R/f.txt"; git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$T/origin.git"
# the documentation branch shares no history with the others
git -C "$R" checkout -q --orphan docs-site && git -C "$R" rm -q -rf . && echo "docs home" > "$R/index.md" && git -C "$R" add -A && git -C "$R" commit -q -m "docs"
git -C "$R" push -q origin master develop docs-site
git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop","docs-site"], detached:["docs-site"]}, roles:{build:{base:"@dispatcher",push:{mode:"none"}, effort:"medium"}}, models:{provider:{local:"claude-code",cloud:"claude-platform"}}, budget_cents:500, memory:{}, test_command:"true"}' > "$T/c/projects/app.json"
F="$DA feature"
task() { # name base file: agent/NAME cut from BASE with one commit adding FILE
  git -C "$R" branch "agent/$1" "$2"; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$3"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R" worktree remove --force "$w"; task_pass "$R" "agent/$1"
}
$DA project validate app >/dev/null 2>&1 && ok "the answers with repo.detached validate" || no "validate: $($DA project validate app 2>&1)"

# --- the name has no feature flow
for v in "start docs-site" "sync docs-site" "verify docs-site" "finish docs-site" "status docs-site"; do
  out=$($F $v 2>&1) && no "feature $v accepted a detached branch" || { grep -q "detached long-lived branch" <<<"$out" && ok "feature $v refuses the detached branch" || no "feature $v message: $out"; }
done
git -C "$R" rev-parse -q --verify refs/heads/feature/docs-site >/dev/null && no "a feature of the detached name exists" || ok "and no feature branch was made"

# --- a task cut from the detached branch merges into it, with a plan and token, locally only
task d1 docs-site page.md
d0=$(git -C "$R" rev-parse docs-site); dev0=$(git -C "$R" rev-parse develop); o0=$(git -C "$T/origin.git" rev-parse docs-site)
out=$($F merge docs-site agent/d1 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && grep -q "brings 1 commit(s) into docs-site" <<<"$out" && [ "$(git -C "$R" rev-parse docs-site)" = "$d0" ] && ok "the merge into a detached branch prints a plan and changes nothing" || no "plan: $out"
$F merge docs-site agent/d1 --plan 000000000000 --approved go >/dev/null 2>&1 && no "a wrong token was accepted" || ok "a wrong plan token is refused"
out=$(QARGI_NESTED=1 $F merge docs-site agent/d1 --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && [ "$(git -C "$R" rev-parse docs-site)" = "$d0" ] && ok "merge into a detached branch with no token under QARGI_NESTED is refused, the branch did not move" || no "nested merge, no token: rc=$rc $out"
out=$(QARGI_NESTED=1 $F merge docs-site agent/d1 --plan 000000000000 --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && [ "$(git -C "$R" rev-parse docs-site)" = "$d0" ] && ok "and a wrong token is refused under QARGI_NESTED too" || no "nested merge, wrong token: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=$T/some-run $F merge docs-site agent/d1 --plan "$t" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "member-lead-verb" <<<"$out" && [ "$(git -C "$R" rev-parse docs-site)" = "$d0" ] && ok "a member run is refused the merge" || no "member merge: rc=$rc $out"
out=$($F merge docs-site agent/d1 --plan "$t" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$R" rev-list --parents -n1 docs-site | wc -w)" = 3 ] && git -C "$R" show docs-site:page.md >/dev/null && ok "with the token alone it merges the task with --no-ff" || no "apply rc=$rc: $out"
jq -se --arg d "$QARGI_PROJECT docs-site agent/d1 $d0..$(git -C "$R" rev-parse docs-site)" '[.[] | select(.verb == "feature:merge")] | last | .detail == $d and .approved == ""' "$T/s/audit.log" >/dev/null && ok "the audit line has no words, and names the old and the new tip" || no "audit: $(tail -1 "$T/s/audit.log")"
[ "$(git -C "$R" rev-parse develop)" = "$dev0" ] && [ "$(git -C "$T/origin.git" rev-parse docs-site)" = "$o0" ] && [ "$(git -C "$R" branch --show-current)" = parked ] && ok "develop, origin and the main checkout are untouched" || no "touched"
$F merge docs-site agent/d1 >/dev/null 2>&1 && no "a merged task was offered again" || ok "a task already in the branch is refused"

# --- the other direction, and everything that would join them
task fromdev develop x.txt
out=$($F merge docs-site agent/fromdev 2>&1) && no "a task cut from develop went into the detached branch" || { grep -q "would bring in history of develop" <<<"$out" && ok "a task cut from develop is refused as a merge into the detached branch" || no "message: $out"; }
# the draft gate of a branch that shares no history with the target counts every path of the branch: a draft in it is refused, the rest is left to the check above
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q -b agent/drdev "$w" develop; mkdir -p "$w/.qargi-drafts/skills"; echo x > "$w/.qargi-drafts/skills/x.md"
git -C "$w" add -A; git -C "$w" commit -q -m "task drdev"; git -C "$R" worktree remove --force "$w"; task_pass "$R" agent/drdev; dsd=$(git -C "$R" rev-parse docs-site)
out=$($F merge docs-site agent/drdev 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature merge: agent/drdev adds .qargi-drafts/skills/x.md under .qargi-drafts/' <<<"$out" && ! grep -q 'no merge base' <<<"$out" \
  && [ "$(git -C "$R" rev-parse docs-site)" = "$dsd" ] && ok "a branch with no history in common with the detached branch that carries a draft is refused draft-not-mergeable" || no "unrelated draft: rc=$rc $out"
out=$($F merge docs-site develop 2>&1) && no "develop went into the detached branch" || ok "develop cannot be merged into it (only agent/* branches)"
# a submodule that the .gitmodules of the checkout sets to `ignore = all`: git diff leaves it out, the plan and the draft gate do not
link() { # name path: agent/NAME cut from docs-site with one commit that adds a submodule entry at PATH
  local GIT_INDEX_FILE=$T/link.idx t c; export GIT_INDEX_FILE; rm -f "$GIT_INDEX_FILE"
  git -C "$R" read-tree docs-site && git -C "$R" update-index --add --cacheinfo "160000,$(git -C "$R" rev-parse docs-site),$2" && t=$(git -C "$R" write-tree) \
    && c=$(git -C "$R" commit-tree "$t" -p docs-site -m "task $1") && git -C "$R" branch "agent/$1" "$c" && task_pass "$R" "agent/$1"
}
printf '[submodule "%s"]\n\tpath = %s\n\turl = ./x\n\tignore = all\n' vendor/sub vendor/sub .qargi-drafts/sub .qargi-drafts/sub > "$R/.gitmodules"
link sub1 vendor/sub; link sub2 .qargi-drafts/sub
[ -z "$(git -C "$R" diff --name-only docs-site...agent/sub1)" ] && ok "(setup) git diff does not name the submodule" || no "setup: the submodule is not hidden"
out=$($F merge docs-site agent/sub1 2>&1); rc=$?
[ $rc = 0 ] && grep -q "files changed: 1 file changed" <<<"$out" && grep -qx "    vendor/sub" <<<"$out" && ok "the plan of a merge names a submodule that .gitmodules hides" || no "hidden submodule in the plan: rc=$rc $out"
out=$($F merge docs-site agent/sub2 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] feature merge: agent/sub2 adds .qargi-drafts/sub under .qargi-drafts/' <<<"$out" && [ "$(git -C "$R" rev-parse docs-site)" = "$dsd" ] \
  && ok "and the draft gate refuses one under .qargi-drafts/" || no "hidden draft: rc=$rc $out"
rm -f "$R/.gitmodules"; git -C "$R" branch -q -D agent/sub1 agent/sub2
$F start theme >/dev/null 2>&1; task dd docs-site more.md
out=$($F merge theme docs-site 2>&1) && no "the detached branch went into a feature" || { grep -q "detached branch" <<<"$out" && ok "the detached branch cannot be merged into a feature" || no "message: $out"; }
out=$($F merge theme agent/dd 2>&1) && no "a task cut from the detached branch went into a feature" || { grep -q "would bring in history of docs-site" <<<"$out" && ok "nor a task cut from it, by history" || no "message: $out"; }
[ "$(git -C "$R" rev-parse feature/theme)" = "$dev0" ] && ok "and the feature did not move" || no "feature moved"
task ok1 develop y.txt
$F merge theme agent/ok1 >/dev/null 2>&1 && ok "an ordinary task still merges into the feature" || no "ordinary merge: $($F merge theme agent/ok1 2>&1)"

# --- a feature that already holds detached history cannot finish
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/theme
git -C "$w" merge -q --allow-unrelated-histories --no-edit docs-site >/dev/null 2>&1 || git -C "$w" merge --abort >/dev/null 2>&1
git -C "$R" worktree remove --force "$w"
git -C "$R" merge-base --is-ancestor docs-site feature/theme && ok "(setup) the feature holds the detached history by a manual merge" || no "setup merge"
$F verify theme --checkpoint >/dev/null 2>&1
out=$($F finish --without-review theme 2>&1) && no "finish planned a merge of detached history into develop" || { grep -q "would bring in history of docs-site" <<<"$out" && ok "feature finish refuses it before any plan" || no "finish message: $out"; }
[ "$(git -C "$R" rev-parse develop)" = "$dev0" ] && ok "develop did not move" || no "develop moved"

# --- a release branch that holds detached history cannot finish (the check runs before any plan)
git -C "$R" branch release/0.9.0 develop
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" release/0.9.0
git -C "$w" merge -q --allow-unrelated-histories --no-edit docs-site >/dev/null 2>&1 || git -C "$w" merge --abort >/dev/null 2>&1
git -C "$R" worktree remove --force "$w"
git -C "$R" merge-base --is-ancestor docs-site release/0.9.0 && ok "(setup) the release branch holds the detached history by a manual merge" || no "setup release merge"
m0=$(git -C "$R" rev-parse master); tags0=$(git -C "$R" tag | wc -l)
out=$($DA release finish 0.9.0 2>&1) && no "release finish planned a merge of detached history into master" || { grep -q "would bring in history of docs-site" <<<"$out" && ok "release finish refuses detached history before any plan" || no "release finish message: $out"; }
! grep -q "plan token" <<<"$out" && [ "$(git -C "$R" rev-parse master)" = "$m0" ] && [ "$(git -C "$R" rev-parse develop)" = "$dev0" ] && [ "$(git -C "$R" tag | wc -l)" = "$tags0" ] && ok "no token was offered; master, develop and the tags did not move" || no "release finish changed something: $out"

# --- tasks may be based on the detached branch
out=$($DA local prepare --done true --repo "$R" --base docs-site --slug page --scratch "$T" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^BASE_SHA=$(git -C "$R" rev-parse docs-site)" <<<"$out" && ok "local prepare accepts the detached branch as the base" || no "prepare rc=$rc: $out"

# --- a run based on the detached branch: review apply puts agent/SLUG at the branch's head, and feature merge takes it into the branch
out=$($DA local prepare --done true --repo "$R" --base docs-site --slug guide --scratch "$T" 2>&1); r=$(sed -n 's/^RUN=//p' <<<"$out"); c=$r/clone
b=$(git -C "$c" rev-parse HEAD); ds=$(git -C "$R" rev-parse docs-site)
( cd "$c" || exit 1; export GIT_AUTHOR_NAME=agent GIT_AUTHOR_EMAIL=agent@example.invalid GIT_COMMITTER_NAME=agent GIT_COMMITTER_EMAIL=agent@example.invalid
  echo "how to build the site" > guide.md; git add -A; git commit -q -m "docs: add the guide page" -m "The guide says how the site is built, because the home page only links to it."
  mkdir -p "$r/out/patches"; git format-patch -q -o "$r/out/patches" "$b..HEAD"
  git log --reverse --format='%H%x09%s' "$b..HEAD" | jq -R -s -c '[split("\n")[] | select(length>0) | split("\t") | {sha:.[0], subject:.[1]}] as $c
    | {status:"DONE", commits:$c, gates:[{name:"secret-scan", command:"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result:"pass", exit_code:0, verdict_line:"secret-scan pass 1 commits, 0 allowed"}], commit_advice:($c|map(. + {why_separate:"x", depends_on:[], builds_alone:true})), patch_groups:[{name:"guide", why:"one change", commits:($c|map(.sha))}]}' > "$r/out/manifest.json"
  echo "# series" > "$r/out/series.md" )
out=$($DA review apply "$r" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$R" rev-parse agent/guide~1)" = "$ds" ] && ok "review apply of a run based on the detached branch makes agent/guide on that branch's head" || no "apply rc=$rc: $out"
grep -q "feature merge NAME agent/guide" <<<"$out" && ok "and prints the next commands" || no "apply output: $out"
dev1=$(git -C "$R" rev-parse develop); o1=$(git -C "$T/origin.git" rev-parse docs-site)
out=$($F merge docs-site agent/guide 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && grep -q "brings 1 commit(s) into docs-site" <<<"$out" && [ "$(git -C "$R" rev-parse docs-site)" = "$ds" ] && ok "feature merge DETACHED agent/guide prints a plan and changes nothing" || no "merge plan: $out"
out=$($F merge docs-site agent/guide --plan "$t" --approved "take the guide" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$R" rev-list --parents -n1 docs-site | wc -w)" = 3 ] && git -C "$R" show docs-site:guide.md >/dev/null && [ "$(git -C "$R" rev-parse develop)" = "$dev1" ] && [ "$(git -C "$T/origin.git" rev-parse docs-site)" = "$o1" ] \
  && ok "with the token it merges the applied task into the detached branch with --no-ff, locally only" || no "merge rc=$rc: $out"
$DA local verify "$r" >/dev/null 2>&1 && ok "and local verify still accepts the run" || no "verify: $($DA local verify "$r" 2>&1)"
out=$($DA local clean "$r" 2>&1); rc=$?
[ $rc = 0 ] && [ ! -e "$r" ] && ok "and local clean removes the run" || no "clean rc=$rc: $out"

# --- a detached branch that origin changes only through a pull request: the lead's branch is short-lived and the merge happens on origin, so the
# local detached branch lags behind origin/docs-site; prune takes the remote-tracking branch of the detached branch as a place a branch is merged into
C=$T/pr-clone; git clone -q "$T/origin.git" "$C" 2>/dev/null
git -C "$C" checkout -q -b agent/pr-page origin/docs-site; echo pr > "$C/pr.md"; git -C "$C" add -A; git -C "$C" commit -q -m "docs: a page through a pull request"
git -C "$C" push -q origin agent/pr-page
git -C "$C" checkout -q -b agent/pr-open origin/docs-site; echo open > "$C/open.md"; git -C "$C" add -A; git -C "$C" commit -q -m "docs: not yet merged"
git -C "$C" push -q origin agent/pr-open
git -C "$C" checkout -q -B docs-site origin/docs-site; git -C "$C" merge -q --no-ff -m "Merge pull request: a page" agent/pr-page; git -C "$C" push -q origin docs-site
git -C "$R" fetch -q origin; git -C "$R" branch --no-track agent/pr-page origin/agent/pr-page; git -C "$R" branch --no-track agent/pr-open origin/agent/pr-open
git -C "$R" merge-base --is-ancestor agent/pr-page origin/docs-site && ! git -C "$R" merge-base --is-ancestor agent/pr-page docs-site && ok "(setup) the pull request is merged on origin; the local detached branch lacks it" || no "setup pr"
out=$($DA branch prune 2>&1)
grep -q "delete local agent/pr-page ([0-9a-f]*, merged into origin/docs-site)" <<<"$out" && ! grep -q "agent/pr-open" <<<"$out" && ok "prune plans the branch merged into origin/docs-site by a pull request, and keeps the one that is not merged" || no "prune plan: $out"
t=$(tok <<<"$out"); out=$($DA branch prune --plan "$t" --approved "clear the merged ones" 2>&1)
git -C "$R" rev-parse -q --verify refs/heads/agent/pr-page >/dev/null && no "prune kept the merged branch: $out" || { git -C "$R" rev-parse -q --verify refs/heads/agent/pr-open >/dev/null && ok "and with the token deletes it, leaving the unmerged branch" || no "prune deleted the unmerged branch: $out"; }
rm -rf "$T"
exit $fail

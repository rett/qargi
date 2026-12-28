#!/usr/bin/env bash
# A master that shares no history with develop (one parentless snapshot commit): `release start` and `status` say so, `finish` refuses with the
# fix, `push` joins the history of master in its plan (a merge keeping the release tree, covered by the plan token), and the finish after it
# is an ordinary --no-ff merge. A repository whose histories are related gets no extra commit.
# Run: tests/test_release_unrelated.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s TMPDIR=$T/tmp GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/tmp"
REL="$DA release"; tok() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
# rstart ARGS: release start through its plan (a token) and the approval; a refusal of the plan is printed and fails
rstart() { local p t; p=$($REL start "$@" 2>&1); t=$(tok <<<"$p"); [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }; $REL start "$@" --plan "$t" --approved go; }
cp "${DA%/bin/qargi}/tests/fixtures/release/gh" "$T/gh"
chmod +x "$T/gh"; export QARGI_GH=$T/gh

# mk NAME unrelated|related: a project with develop, a master and an origin. unrelated: master is a parentless snapshot commit (its tree
# differs from develop's by a file the release does not have); related: master is where develop began.
mk() {
  local R=$T/$1
  git init -q -b develop "$R"
  echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a change\n' > "$R/CHANGELOG.md"
  git -C "$R" add -A && git -C "$R" commit -q -m one
  if [ "$2" = unrelated ]; then
    echo old > "$R/OLD.txt"; git -C "$R" add OLD.txt
    git -C "$R" branch master "$(git -C "$R" commit-tree "$(git -C "$R" write-tree)" -m snapshot)"
    git -C "$R" rm -q --cached OLD.txt; rm "$R/OLD.txt"
  else git -C "$R" branch master; fi
  echo more > "$R/more.txt"; git -C "$R" add more.txt && git -C "$R" commit -q -m two
  git -C "$R" clone -q --bare "$R" "$T/$1.git" && git -C "$R" remote add origin "$T/$1.git" && git -C "$R" fetch -q origin
  git -C "$R" checkout -q -b parked
  jq -n --arg p "$R" --arg n "$1" '{schema:1, project:$n, methodology:"gitflow", repo:{url:"https://github.com/acme/unrel.git", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/$1.json"
}
mk un unrelated; mk rel related
U=$T/un; N=$T/rel
git -C "$U" merge-base master develop >/dev/null 2>&1 && no "the fixture's master shares history with develop" || ok "the fixture: master and develop have no merge base"

# --- unrelated: start says so, with the fix; status warns
export QARGI_PROJECT=un
$REL verify 0.2.0 >/dev/null 2>&1 || no "verify"
out=$(rstart 0.2.0 --date 2026-01-02 2>&1); rc=$?
[ $rc = 0 ] && grep -q "note: master and release/0.2.0 share no history (no merge base" <<<"$out" && grep -q "qargi release push 0.2.0 joins the history of master first" <<<"$out" && ok "start says master has no merge base and what push does" || no "start: rc=$rc $out"
out=$($REL status 0.2.0 2>&1)
grep -q "^warning: master and release/0.2.0 share no history" <<<"$out" && ok "status warns" || no "status: $out"
n0=$(git -C "$U" rev-list --count develop..release/0.2.0); [ "$n0" = 1 ] && ok "start made the version commit only" || no "start made $n0 commits"

# --- finish before the join refuses with the fix and changes nothing
m0=$(git -C "$U" rev-parse master)
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "share no history" <<<"$out" && grep -q "Run qargi release push 0.2.0" <<<"$out" && ! grep -qE "(^|[^[:alnum:]])fatal([^[:alnum:]]|$)|plan token" <<<"$out" && ok "finish refuses before the join and names the fix" || no "finish before the join: rc=$rc $out"

# --- push: the plan lists the join; the token covers it
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out")
grep -q "have no merge base" <<<"$out" && grep -q "join the history of master: merge master into the release branch keeping the release tree (-s ours --allow-unrelated-histories)" <<<"$out" && ok "the push plan has the join line" || no "push plan: $out"
h0=$(git -C "$U" rev-parse release/0.2.0); tree0=$(git -C "$U" rev-parse 'release/0.2.0^{tree}')
git -C "$U" update-ref refs/heads/master "$(git -C "$U" commit-tree "$(git -C "$U" rev-parse 'master^{tree}')" -p master -m moved)" master
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && [ "$(git -C "$U" rev-parse release/0.2.0)" = "$h0" ] && ok "a token made before master moved is refused; the branch did not move" || no "stale token: rc=$rc $out"
git -C "$U" update-ref refs/heads/master "$m0"
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out")
: > "$T/gh.log"
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
h1=$(git -C "$U" rev-parse release/0.2.0)
[ $rc = 0 ] && [ "$h1" != "$h0" ] && grep -q "joined the history of master" <<<"$out" && ok "push applied the join" || no "push: rc=$rc $out"
[ "$(git -C "$U" rev-parse "$h1^{tree}")" = "$tree0" ] && ok "the tree of the branch is unchanged by the join" || no "the join changed the tree"
[ "$(git -C "$U" rev-parse "$h1^1")" = "$h0" ] && [ "$(git -C "$U" rev-parse "$h1^2")" = "$m0" ] && ok "the join commit merges the branch and master" || no "parents of the join: $(git -C "$U" log -1 --format=%P "$h1")"
[ "$(git -C "$U" rev-list --count --first-parent "$h0..$h1")" = 1 ] && [ "$(git -C "$U" log -1 --format=%s "$h1")" = "Join the history of master" ] && ok "one join commit, after the version bump" || no "commits added: $(git -C "$U" log --first-parent --format=%s "$h0..$h1")"
git -C "$U" merge-base master release/0.2.0 >/dev/null 2>&1 && ok "master and the branch have a merge base now" || no "still no merge base"
[ "$(git -C "$T/un.git" rev-parse refs/heads/release/0.2.0)" = "$h1" ] && grep -q "pr create --base master --head release/0.2.0" "$T/gh.log" && ok "the joined head is what was pushed and the pull request opened" || no "origin/gh: $(git -C "$T/un.git" rev-parse refs/heads/release/0.2.0) $(cat "$T/gh.log")"
out=$($REL status 0.2.0 2>&1); ! grep -q "share no history" <<<"$out" && ok "status no longer warns" || no "status after: $out"
out=$($REL push 0.2.0 2>&1); ! grep -q "join the history" <<<"$out" && ok "a second push plan has no join" || no "second push plan: $out"

# --- the finish is an ordinary --no-ff merge
out=$($REL finish 0.2.0 2>&1); t=$(tok <<<"$out")
! grep -qE "(^|[^[:alnum:]])fatal([^[:alnum:]]|$)|no merge base|share no history" <<<"$out" && grep -Eq "files changed: [0-9]+ file" <<<"$out" && ok "the finish plan names the files" || no "finish plan: $out"
out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
nm=$(git -C "$U" rev-parse master)
[ $rc = 0 ] && [ "$(git -C "$U" rev-parse "$nm^1")" = "$m0" ] && [ "$(git -C "$U" rev-parse "$nm^2")" = "$h1" ] && [ "$(git -C "$U" rev-parse "$nm^{tree}")" = "$tree0" ] && git -C "$U" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "master is a --no-ff merge of the joined branch, tagged, with the release tree" || no "finish: rc=$rc $out"
[ -z "$(git -C "$U" ls-tree --name-only master OLD.txt)" ] && ok "the snapshot's own file is not kept: the release tree wins" || no "OLD.txt is still on master"
git -C "$U" merge-base --is-ancestor "$h1" develop && ok "develop has the release" || no "develop lacks the release"

# --- a join that would change the tree is refused and undone (a hook that edits the merge)
$REL verify 0.3.0 >/dev/null 2>&1
git -C "$U" update-ref -d refs/heads/master
git -C "$U" branch master "$(git -C "$U" commit-tree "$(git -C "$U" rev-parse 'develop^{tree}')" -m snapshot2)"
rstart 0.3.0 --allow-empty-notes >/dev/null 2>&1 || no "start 0.3.0: $(rstart 0.3.0 2>&1)"
mkdir -p "$T/shim"; realgit=$(command -v git); shim=$T/shim/git
cat > "$shim" <<G
#!/usr/bin/env bash
"$realgit" "\$@" || exit \$?
case " \$* " in *" -s ours "*) d=\$2; echo changed > "\$d/evil.txt"; "$realgit" -C "\$d" add evil.txt; "$realgit" -C "\$d" commit -q --amend --no-edit;; esac
G
chmod +x "$shim"
h0=$(git -C "$U" rev-parse release/0.3.0)
t=$($REL push 0.3.0 | tok); out=$(PATH=$T/shim:$PATH $REL push 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "would change the tree" <<<"$out" && [ "$(git -C "$U" rev-parse release/0.3.0)" = "$h0" ] && ! git -C "$T/un.git" rev-parse -q --verify refs/heads/release/0.3.0 >/dev/null && ok "a join that changes the tree is refused: nothing moved, nothing pushed" || no "tree check: rc=$rc $out"
[ -z "$(find "$T/s" -maxdepth 1 -name 'release-wt.*')" ] && ok "no temporary worktree is left" || no "left: $(find "$T/s" -maxdepth 1 -name 'release-wt.*')"
# a join edited to carry a draft (.qargi-drafts/) is held to the draft rule of every merge into a branch that is not an agent branch: refused by name
cat > "$shim" <<G
#!/usr/bin/env bash
"$realgit" "\$@" || exit \$?
case " \$* " in *" -s ours "*) d=\$2; mkdir -p "\$d/.qargi-drafts/skills/j"; echo draft > "\$d/.qargi-drafts/skills/j/SKILL.md"; "$realgit" -C "\$d" add -A; "$realgit" -C "\$d" commit -q --amend --no-edit;; esac
G
t=$($REL push 0.3.0 | tok); out=$(PATH=$T/shim:$PATH $REL push 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'refused \[draft-not-mergeable\] release push: master adds .qargi-drafts/skills/j/SKILL.md under .qargi-drafts/; nothing was merged' <<<"$out" \
  && [ "$(git -C "$U" rev-parse release/0.3.0)" = "$h0" ] && ! git -C "$T/un.git" rev-parse -q --verify refs/heads/release/0.3.0 >/dev/null \
  && [ -z "$(find "$T/s" -maxdepth 1 -name 'release-wt.*')" ]; } \
  && ok "a join that carries a draft is refused draft-not-mergeable: nothing moved, nothing pushed, no worktree left" || no "draft join: rc=$rc $out"

# --- the join uses the master the plan showed, not the one there is when it is made
m3=$(git -C "$U" rev-parse master); h0=$(git -C "$U" rev-parse release/0.3.0)
moved=$(git -C "$U" commit-tree "$(git -C "$U" rev-parse 'master^{tree}')" -p master -m moved)
cp "$T/c/projects/un.json" "$T/un.json.keep"
jq --arg c "git -C $U update-ref refs/heads/master $moved" '.release = {preflight: ["sh", "-c", $c]}' "$T/un.json.keep" > "$T/c/projects/un.json"
out=$($REL push 0.3.0 2>&1); t=$(tok <<<"$out")
grep -q "master must still be at ${m3:0:7}" <<<"$out" && ok "the push plan names the master the join will use" || no "plan master: $out"
out=$($REL push 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "master is not at ${m3:0:7}, where the plan showed it" <<<"$out" && [ "$(git -C "$U" rev-parse release/0.3.0)" = "$h0" ] && ! git -C "$T/un.git" rev-parse -q --verify refs/heads/release/0.3.0 >/dev/null \
  && ok "a master that moved after the plan (during the preflight) is refused: the branch did not move, nothing was pushed" || no "master moved: rc=$rc $out"
git -C "$U" update-ref refs/heads/master "$m3"; cp "$T/un.json.keep" "$T/c/projects/un.json"
# --- the join runs none of the lead's hooks and is not signed, whatever the configuration says
mkdir -p "$U/.git/hooks"; printf '#!/bin/sh\ntouch "%s/hook-ran"\nexit 1\n' "$T" > "$U/.git/hooks/pre-merge-commit"; chmod +x "$U/.git/hooks/pre-merge-commit"
git -C "$U" config commit.gpgsign true; git -C "$U" config gpg.program /bin/false
t=$($REL push 0.3.0 | tok); out=$($REL push 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
j=$(git -C "$U" rev-parse release/0.3.0)
[ $rc = 0 ] && [ "$j" != "$h0" ] && [ ! -e "$T/hook-ran" ] && [ "$(git -C "$U" log -1 --format=%G? "$j")" = N ] && ok "the join ran no hook of the repository and was not signed (commit.gpgsign true, a failing gpg program)" || no "hooks/gpg: rc=$rc hook=$([ -e "$T/hook-ran" ] && echo ran) $out"
rm -f "$U/.git/hooks/pre-merge-commit"; git -C "$U" config --unset commit.gpgsign; git -C "$U" config --unset gpg.program
# --- the plan says a checked-out branch will refuse the join
git -C "$U" update-ref refs/heads/master "$(git -C "$U" commit-tree "$(git -C "$U" rev-parse 'develop^{tree}')" -m snapshot3)"
rstart 0.4.0 --allow-empty-notes >/dev/null 2>&1 || no "start 0.4.0: $(rstart 0.4.0 2>&1)"
git -C "$U" checkout -q release/0.4.0
out=$($REL push 0.4.0 2>&1)
grep -q "^warning: release/0.4.0 is checked out in $U, which is not a worktree qargi made" <<<"$out" && ok "the plan warns that a branch checked out in the main checkout will refuse the join" || no "plan blocker: $out"
git -C "$U" checkout -q parked
# a worktree under qargi's root whose .git is gone: nothing can be read of it, and the plan names it
W=$T/s/worktrees/un/release/0.4.0; mkdir -p "${W%/*}"; git -C "$U" worktree add -q "$W" release/0.4.0
rm -f "$W/.git"; out=$($REL push 0.4.0 2>&1)
grep -q "^warning: release/0.4.0 is checked out in $W: .*The join moves the branch, and that worktree stays as it is" <<<"$out" && ok "the plan names a worktree of the branch whose .git is gone" || no "torn worktree: $out"
rm -rf "$W"; git -C "$U" worktree prune

# --- a hotfix whose develop shares no history with master, with no release open: no release is named that does not exist
mk hf unrelated; export QARGI_PROJECT=hf
# the start plan already says what to do first, naming the commands (a release whose push joins, or one merge on develop), before any token
out=$($REL start 0.1.1 --hotfix --allow-empty-notes 2>&1)
grep -q "^warning: develop and master share no history (no merge base) and no release is open, so finish could not merge hotfix/0.1.1 into develop" <<<"$out" && grep -q "qargi release start VERSION, qargi release push VERSION, qargi release finish VERSION" <<<"$out" \
  && grep -q "git switch develop && git merge -s ours --allow-unrelated-histories master" <<<"$out" && grep -q "^plan token: " <<<"$out" && ok "hotfix start plan: develop is unrelated to master, no release open: the line names the release verbs and the git merge" || no "hotfix start plan: $out"
rstart 0.1.1 --hotfix --allow-empty-notes >/dev/null 2>&1 || no "start hotfix: $(rstart 0.1.1 --hotfix --allow-empty-notes 2>&1)"
out=$($REL status 0.1.1 --hotfix 2>&1)
grep -q "^warning: develop and master share no history" <<<"$out" && ok "hotfix status carries the same line" || no "hotfix status: $out"
out=$($REL finish 0.1.1 --hotfix 2>&1); rc=$?
[ $rc = 1 ] && grep -q "develop and master share no history" <<<"$out" && grep -q "no release is open" <<<"$out" && ! grep -q "finish that release first" <<<"$out" && ok "a hotfix with an unrelated develop and no open release does not tell the lead to finish a release" || no "hotfix unrelated develop: rc=$rc $out"

# --- a hotfix related to master but not to develop (develop and master are related): the fallback line, not the develop-and-master note
# master is a merge of two histories: develop's line (A) and a second root (B); the hotfix branch grows from B alone, so it has a merge base with master
# and none with develop, while develop and master have one. hotfix_develop_note is empty then, and finish says only that the branch and develop are unrelated.
R=$T/hb; git init -q -b develop "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m A
et=$(git -C "$R" hash-object -t tree -w /dev/null)
rb=$(git -C "$R" commit-tree "$et" -m B)
dt=$(git -C "$R" rev-parse 'develop^{tree}')
mm=$(git -C "$R" commit-tree "$dt" -p "$rb" -p develop -m "merge A and B")
git -C "$R" branch master "$mm"
echo 0.1.1 > "$R/VERSION"; printf '# Changelog\n\n## [0.1.1] - 2026-01-02\n\n### Fixed\n- a fix\n' > "$R/CHANGELOG.md"
git -C "$R" add -A
ht=$(git -C "$R" write-tree)
hc=$(git -C "$R" commit-tree "$ht" -p "$rb" -m "the hotfix")
git -C "$R" branch hotfix/0.1.1 "$hc"
git -C "$R" reset -q --hard develop; git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"hb", methodology:"gitflow", repo:{url:"https://github.com/acme/unrel.git", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/hb.json"
export QARGI_PROJECT=hb
git -C "$R" merge-base master hotfix/0.1.1 >/dev/null 2>&1 && git -C "$R" merge-base master develop >/dev/null 2>&1 && ! git -C "$R" merge-base develop hotfix/0.1.1 >/dev/null 2>&1 && ok "the fixture: the hotfix and develop have no merge base; each is related to master" || no "fixture merge bases"
out=$($REL finish 0.1.1 --hotfix 2>&1); rc=$?
[ $rc = 1 ] && grep -q "^qargi: develop and hotfix/0.1.1 share no history (no merge base) and no release is open, so finish could not merge hotfix/0.1.1 into develop (git refuses unrelated histories)\. Nothing was changed" <<<"$out" \
  && ! grep -q "develop and master share no history\|git switch develop\|finish that release first\|plan token" <<<"$out" && ok "a hotfix unrelated to develop only (develop and master related): finish says so, without the develop-and-master advice" || no "hotfix fallback: rc=$rc $out"
[ -z "$(git -C "$R" tag)" ] && ok "and nothing was tagged" || no "tagged"

# --- a repository with related histories is unchanged: no extra commit, no join in the plan, no note
export QARGI_PROJECT=rel
$REL verify 0.2.0 >/dev/null 2>&1
out=$(rstart 0.2.0 --date 2026-01-02 2>&1); ! grep -q "share no history" <<<"$out" && ok "start has no note in a normal repository" || no "normal start: $out"
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out")
! grep -q "join the history\|no merge base" <<<"$out" && ok "the push plan has no join in a normal repository" || no "normal push plan: $out"
h0=$(git -C "$N" rev-parse release/0.2.0)
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$N" rev-parse release/0.2.0)" = "$h0" ] && [ "$(git -C "$N" rev-list --count develop..release/0.2.0)" = 1 ] && ok "push added no commit" || no "normal push: rc=$rc $out"
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && git -C "$N" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ "$(git -C "$N" rev-parse master^2)" = "$h0" ] && ok "the normal finish is unchanged" || no "normal finish: rc=$rc $out"

# --- a release fix commit that carries a draft (.qargi-drafts/) never reaches origin: release push checks the head it would send, related histories or not,
# before the plan is offered (no token), and a token made before the draft was committed is refused by the same rule; nothing is pushed
for kind in related unrelated; do
  mk "d$kind" "$kind"; export QARGI_PROJECT="d$kind"; D=$T/d$kind
  $REL verify 0.2.0 >/dev/null 2>&1
  rstart 0.2.0 --date 2026-01-02 >/dev/null 2>&1 || no "start d$kind: $(rstart 0.2.0 --date 2026-01-02 2>&1)"
  t=$($REL push 0.2.0 | tok)
  w=$($REL fix 0.2.0 | sed -n 's/^worktree: //p'); mkdir -p "$w/.qargi-drafts/skills/x"; echo draft > "$w/.qargi-drafts/skills/x/SKILL.md"
  git -C "$w" add -A && git -C "$w" commit -q -m "a fix that carries a draft"; hd=$(git -C "$D" rev-parse release/0.2.0)
  out=$($REL push 0.2.0 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q '^qargi-refusal/1 {"code":"draft-not-mergeable","exit":1,"verb":"release push"' <<<"$out" && grep -q "release/0.2.0 adds .qargi-drafts/skills/x/SKILL.md under .qargi-drafts/" <<<"$out" \
    && grep -q "the head ${hd:0:12} of release/0.2.0 carries them; nothing was pushed" <<<"$out" && [ -z "$(tok <<<"$out")" ]; } \
    && ok "push ($kind histories): a release fix commit that carries a draft is refused before any plan, naming the path" || no "push with a draft ($kind): rc=$rc $out"
  out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q '"code":"draft-not-mergeable"' <<<"$out" && [ "$(git -C "$D" rev-parse release/0.2.0)" = "$hd" ] \
    && ! git -C "$T/d$kind.git" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null; } \
    && ok "and with a token and the owner's words: nothing moved, origin has no release branch" || no "push apply with a draft ($kind): rc=$rc $out"
  git -C "$w" rm -q -r .qargi-drafts && git -C "$w" commit -q -m "drop the draft"
  out=$($REL push 0.2.0 2>&1); rc=$?
  [ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && ok "with the draft dropped again the push plan is made ($kind)" || no "push after dropping the draft ($kind): rc=$rc $out"
done

rm -rf "$T"
exit $fail

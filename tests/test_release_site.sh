#!/usr/bin/env bash
# The documentation site of a release: the site answers, `release finish` naming the next step, the site line of `release status`,
# and `qargi release site VERSION`, which builds the tag's site with lib/site.py and commits it on the detached site branch through a
# temporary worktree, behind a plan token, and pushes it to origin once it is approved; `release finish` under the approved cut does that step
# itself after its own push, and a failure of it leaves the release as it is. The repository and its origin are temporary; nothing is contacted.
# Run: tests/test_release_site.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; ROOT=$PWD; DA=$ROOT/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects"
REL="$DA release"

# --- the answers: site.enabled, site.branch, site.config
base=$($DA project template demo | jq '.repo.url="https://github.com/example/demo"')
chk() { # name expected(0|1) jq-filter
  local f=$T/a.json; jq "$3" <<<"$base" > "$f"
  $DA project validate "$f" >/dev/null 2>&1; local rc=$?
  if [ "$rc" = "$2" ]; then ok "answers: $1"; else no "answers: $1 (exit $rc, wanted $2)"; fi
}
chk "site enabled, the branch defaults to a detached gh-pages" 0 '.repo.detached=["gh-pages"] | .site={enabled:true}'
chk "site with every answer"                0 '.repo.detached=["docs-site"] | .site={enabled:true, branch:"docs-site", config:"web/site.json"}'
chk "site enabled with no branch to use"    1 '.site={enabled:true}'
chk "site.branch that is not detached"      1 '.repo.detached=["gh-pages"] | .site={branch:"develop"}'
chk "site.enabled that is not a boolean"    1 '.repo.detached=["gh-pages"] | .site={enabled:"yes"}'
chk "site.config outside the branch"        1 '.repo.detached=["gh-pages"] | .site={config:"../site.json"}'
chk "site.config absolute"                  1 '.repo.detached=["gh-pages"] | .site={config:"/site.json"}'
chk "site.config not a json file"           1 '.repo.detached=["gh-pages"] | .site={config:"site/site.yml"}'
chk "site.config under the built folder"    1 '.repo.detached=["gh-pages"] | .site={config:"_site/site.json"}'
chk "site: an unknown key"                  1 '.repo.detached=["gh-pages"] | .site={enabled:true, out:"docs"}'
chk "site: not an object"                   1 '.site=true'

# --- set-release rewrites the site.json whole or not at all: under a file size limit (RLIMIT_FSIZE, ulimit -f 1: 1 KiB) that the new text passes, the file is as
# it was, no temporary file is left and the command exits 1 naming the file (a write in place emptied the file first and left it cut short); without the limit the
# new file has the release and keeps the mode of the file it replaces
SJ=$T/sj; mkdir -p "$SJ"; jq -n '{release: "0.1.0", title: "demo", pad: ("x" * 3000)}' > "$SJ/site.json"; chmod 640 "$SJ/site.json"; cp "$SJ/site.json" "$T/sj.orig"
out=$( (trap '' XFSZ; ulimit -f 1; exec python3 -I "$ROOT/lib/release_site.py" set-release "$SJ/site.json" 0.2.0) 2>&1); rc=$?
[ $rc = 1 ] && cmp -s "$SJ/site.json" "$T/sj.orig" && grep -q "could not write .*site.json" <<<"$out" && [ -z "$(find "$SJ" -name '.qargi-*')" ] \
  && ok "set-release under a file size limit: site.json is as it was, no temporary file is left, and the command says it could not write it" \
  || no "set-release under RLIMIT_FSIZE: rc=$rc $out; $(wc -c < "$SJ/site.json") bytes; $(ls -A "$SJ")"
python3 -I "$ROOT/lib/release_site.py" set-release "$SJ/site.json" 0.2.0 && [ "$(jq -r .release "$SJ/site.json")" = 0.2.0 ] && [ "$(stat -c %a "$SJ/site.json")" = 640 ] \
  && [ "$(jq -r .pad "$SJ/site.json")" = "$(jq -r .pad "$T/sj.orig")" ] && ok "set-release writes the release into site.json and keeps its mode" || no "set-release: $(stat -c %a "$SJ/site.json") $(jq -c .release "$SJ/site.json")"

# --- a repository: 0.5.0 on master with the tool's lib (the site generator reads its commands.py), develop ahead with a change; an orphan
# gh-pages with the hand pages; the main checkout rests on the parking branch
R=$T/sitepub; git init -q -b master "$R"
cp -r "$ROOT/lib" "$R/lib"; cp "$ROOT/LICENSE" "$ROOT/README.md" "$R/"; echo 0.5.0 > "$R/VERSION"
printf '# Changelog\n\n## [Unreleased]\n\n## [0.5.0] - 2026-03-01\n\n### Added\n- the first thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" tag -a 0.5.0 -m 0.5.0 && git -C "$R" branch develop
git -C "$R" checkout -q develop
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a second thing\n\n## [0.5.0] - 2026-03-01\n\n### Added\n- the first thing\n' > "$R/CHANGELOG.md"
git -C "$R" commit -q -am two
git -C "$R" checkout -q --orphan gh-pages && git -C "$R" rm -rq --cached . && git -C "$R" clean -fdxq
mkdir -p "$R/site"; cp -r "$ROOT/tests/fixtures/site/pages" "$ROOT/tests/fixtures/site/static" "$ROOT/tests/fixtures/site/site.json" "$R/site/"
echo "hand pages and site configuration" > "$R/README.md"
mkdir -p "$R/_site/old"; echo "a build an earlier qargi committed" > "$R/_site/index.html"; echo old > "$R/_site/old/page.html"   # what the site branch carried before the fix
git -C "$R" add -A && git -C "$R" commit -q -m "Site: the hand pages"
git -C "$R" checkout -q -f -b scratch develop
P0=$(git -C "$R" rev-parse gh-pages)
ans() { jq -n --arg p "$R" --argjson site "$1" '{schema:1, project:"sitepub", methodology:"gitflow", test_command:"true", site:$site,
  repo:{url:"https://github.com/acme/sitepub", path:$p, long_lived:["master","develop","gh-pages"], detached:["gh-pages"]}}' > "$T/c/projects/sitepub.json"; }
ans '{"enabled": true}'
export QARGI_PROJECT=sitepub
cd "$T" || exit 1   # the lead works outside any run directory

# --- release finish ends with the next step, from the methodology's after_release data
# rstart ARGS: release start through its plan (a token) and the approval; a refusal of the plan is printed and fails
rstart() { local p t; p=$($REL start "$@" 2>&1); t=$(tok <<<"$p"); [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }; $REL start "$@" --plan "$t" --approved go; }
$REL verify 0.6.0 >/dev/null 2>&1 && rstart 0.6.0 --date 2026-04-01 >/dev/null 2>&1 && $REL verify 0.6.0 >/dev/null 2>&1 || no "release 0.6.0 could not start: $($REL status 0.6.0 2>&1)"
t=$($REL finish 0.6.0 2>&1 | tok)
out=$($REL finish 0.6.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.6.0 >/dev/null && [ "$(tail -n 1 <<<"$out")" = "next: qargi release site 0.6.0" ] \
  && ok "release finish ends with: next: qargi release site 0.6.0" || no "finish: rc=$rc $out"
[ "$(git -C "$R" rev-parse gh-pages)" = "$P0" ] && ok "release finish leaves the site branch alone" || no "finish moved gh-pages"
python3 -I "$ROOT/lib/release_site.py" next "$T/c/projects/sitepub.json" gitflow 1.2.3 | grep -qx "next: qargi release site 1.2.3" && ok "the next line comes from the methodology data" || no "next from data"
jq '.site.enabled=false' "$T/c/projects/sitepub.json" > "$T/off.json"
[ -z "$(python3 -I "$ROOT/lib/release_site.py" next "$T/off.json" gitflow 1.2.3)" ] && ok "without site.enabled there is no next line" || no "next with the site off"

# --- release status: not built yet
out=$($REL status 0.6.0 2>&1)
grep -qx "site: not built for 0.6.0" <<<"$out" && ok "status: site: not built for 0.6.0" || no "status not built: $out"
ans '{"enabled": false}'
out=$($REL status 0.6.0 2>&1); ! grep -q "^site:" <<<"$out" && ok "status has no site line while site.enabled is not true" || no "status site off: $out"
out=$($REL site 0.6.0 2>&1) && no "release site ran with the site off" || { grep -q "is not enabled" <<<"$out" && ok "release site refuses while site.enabled is not true" || no "site off: $out"; }
ans '{"enabled": true}'

# --- release site: the plan
wts() { git -C "$R" worktree list | wc -l; }
out=$($REL site 0.6.0 2>&1); rc=$?; t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "^build the documentation site of sitepub 0.6.0: the tree of tag 0.6.0" <<<"$out" && grep -q "hand pages of gh-pages (${P0:0:7}) in site/pages" <<<"$out" \
  && grep -q "^  changes: .*files\? changed" <<<"$out" && ok "the plan names the tag, the site branch and the change" || no "plan: rc=$rc $out"
grep -q "^the repository has no origin remote: nothing is pushed" <<<"$out" && ! grep -q "then push gh-pages to origin" <<<"$out" && ok "the plan of a repository with no origin says that nothing is pushed" || no "plan without origin: $out"
[ "$(git -C "$R" rev-parse gh-pages)" = "$P0" ] && [ "$(wts)" = 1 ] && [ -z "$(find "$T/s" -maxdepth 1 -name 'release-*')" ] && ok "the plan changes nothing and leaves no worktree or extracted tag" || no "plan left: $(git -C "$R" worktree list) $(ls "$T/s")"
$REL site 0.6.0 --plan 000000000000 --approved go >/dev/null 2>&1 && no "a wrong token was accepted" || { [ "$(git -C "$R" rev-parse gh-pages)" = "$P0" ] && ok "a wrong plan token refuses" || no "wrong token moved gh-pages"; }
out=$($REL site 0.6.0 --hotfix 2>&1) && no "--hotfix accepted" || ok "--hotfix does not belong to release site"
out=$($REL site 0.9.0 2>&1) && no "a missing tag was built" || { grep -q "no tag 0.9.0" <<<"$out" && ok "refuses a version with no tag" || no "no tag: $out"; }

# --- release site: refused in a member run and a nested call
mkdir -p "$T/run/clone"; : > "$T/run/ability"; : > "$T/run/refs.before"
out=$(cd "$T/run/clone" && $REL site 0.6.0 2>&1); rc=$?
[ $rc = 2 ] && grep -q "not available in a member run" <<<"$out" && ok "refused (exit 2) in a member run" || no "member: rc=$rc $out"
out=$(QARGI_NESTED=1 $REL site 0.6.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 2 ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$P0" ] && ok "refused (exit 2) in a nested call" || no "nested: rc=$rc $out"

# --- release site: refused while the site branch is checked out
git -C "$R" worktree add -q "$T/pages-wt" gh-pages
out=$($REL site 0.6.0 2>&1) && no "built with gh-pages checked out" || { grep -q "gh-pages is checked out in" <<<"$out" && ok "refuses while the site branch is checked out" || no "checked out: $out"; }
git -C "$R" worktree remove "$T/pages-wt"

# --- release site: apply
$REL site 0.6.0 --plan "$t" --approved "yes, commit the site" > "$T/o" 2>&1; rc=$?
P1=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && [ "$P1" != "$P0" ] && [ "$(git -C "$R" rev-parse "$P1^")" = "$P0" ] && ok "applied: one commit on gh-pages" || no "apply: rc=$rc $(cat "$T/o")"
[ "$(git -C "$R" log -1 --format=%s gh-pages)" = "Site: built from release 0.6.0" ] && ok "the commit says which release it built" || no "subject: $(git -C "$R" log -1 --format=%s gh-pages)"
[ -z "$(git -C "$R" ls-tree -r --name-only gh-pages | grep '^_site/' || true)" ] && git -C "$R" cat-file -e "$P0:_site/index.html" \
  && ok "the built site is not committed: no _site/ on gh-pages, and the one the branch carried is removed" || no "_site/ on gh-pages: $(git -C "$R" ls-tree -r --name-only gh-pages | grep '^_site/')"
[ "$(git -C "$R" diff --name-only "$P1^" "$P1" | grep -v '^_site/')" = "site/site.json" ] && ok "the commit changes site/site.json (and removes _site/) and nothing else" || no "files of the commit: $(git -C "$R" diff --name-only "$P1^" "$P1")"
[ "$(git -C "$R" show gh-pages:site/site.json | jq -r .release)" = 0.6.0 ] && [ "$(git -C "$R" show gh-pages:site/site.json | jq -r .url)" = "https://docs.example.org/qargi/" ] \
  && ok "site.json records release 0.6.0 and keeps its other answers" || no "site.json: $(git -C "$R" show gh-pages:site/site.json)"
grep -q "^push it with: git -C .* push origin gh-pages" "$T/o" && no "a push command without an origin" || { grep -q "nothing was pushed" "$T/o" && grep -q "no origin remote" "$T/o" && ok "without an origin nothing is pushed, and it says so" || no "apply output: $(cat "$T/o")"; }
[ "$(jq -c 'select(.verb == "release:site" and has("remote"))' "$T/s/ref-journal.jsonl" | wc -l)" = 0 ] && ok "without an origin no push is journaled" || no "journal without origin: $(cat "$T/s/ref-journal.jsonl")"
[ "$(git -C "$R" branch --show-current)" = scratch ] && [ -z "$(git -C "$R" status --porcelain)" ] && [ ! -e "$R/_site" ] && [ "$(wts)" = 1 ] \
  && ok "the main checkout is untouched and no worktree is left" || no "main checkout: $(git -C "$R" status --porcelain) $(git -C "$R" worktree list)"
grep -q '"verb":"release:site"' "$T/s/audit.log" && grep -q '"approved":"yes, commit the site"' "$T/s/audit.log" && ok "the apply is audited" || no "audit"
grep -q '"verb":"release:site".*"ref":"refs/heads/gh-pages"' "$T/s/ref-journal.jsonl" && ok "the branch move is in the ref journal" || no "journal: $(cat "$T/s/ref-journal.jsonl" 2>/dev/null)"
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "already the build of 0.6.0: nothing to commit" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "a second run finds nothing to commit" || no "rerun: rc=$rc $out"

# --- release status: built, then pushed
out=$($REL status 0.6.0 2>&1)
grep -qx "site: built at ${P1:0:7}, not pushed (no origin remote)" <<<"$out" && ok "status: site: built at SHA, not pushed (no origin)" || no "status built: $out"
git init -q --bare "$T/origin.git"; git -C "$R" remote add origin "$T/origin.git"; git -C "$R" push -q origin master develop 0.6.0
out=$($REL status 0.6.0 2>&1)
grep -qx "site: built at ${P1:0:7}, not pushed (the push address $T/origin.git has no gh-pages)" <<<"$out" && ok "status: site: built at SHA, not pushed, naming the push address that lacks it" || no "status not pushed: $out"
git -C "$R" push -q origin gh-pages
out=$($REL status 0.6.0 2>&1)
grep -qx "site: pushed" <<<"$out" && ok "status: site: pushed" || no "status pushed: $out"
# a push that reached only one of the push addresses of origin: the fetch address has the build, a second push address does not, so the site step would still push it
# and status does not say pushed; it names the address that lacks it
git init -q --bare "$T/origin2.git"; git -C "$R" config --add remote.origin.pushurl "$T/origin.git"; git -C "$R" config --add remote.origin.pushurl "$T/origin2.git"
out=$($REL status 0.6.0 2>&1)
grep -qx "site: built at ${P1:0:7}, not pushed (the push address $T/origin2.git has no gh-pages)" <<<"$out" && ! grep -qx "site: pushed" <<<"$out" \
  && ok "status after a push that reached one of two push addresses: not pushed, naming the address that lacks it (the fetch address has it)" || no "status, partial push: $out"
git -C "$T/origin2.git" fetch -q "$R" "$P1:refs/heads/gh-pages"
out=$($REL status 0.6.0 2>&1)
grep -qx "site: pushed" <<<"$out" && ok "once every push address has it, status says pushed" || no "status, both push addresses: $out"
git -C "$R" config --unset-all remote.origin.pushurl
out=$($REL status 0.5.0 2>&1); grep -qx "site: not built for 0.5.0" <<<"$out" && ok "another version is not built" || no "status 0.5.0: $out"

# --- release site from an older tag, with an origin: the apply pushes the site branch to origin (a plain push); the push is journaled after it is made
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out")
grep -q "^then push gh-pages to origin (a plain push, no force; the push is journaled after it is made)" <<<"$out" && grep -q "^  origin gh-pages: remote ${P1:0:7}, local ${P1:0:7} (same)" <<<"$out" \
  && ok "the plan says that gh-pages will be pushed to origin, and where origin has it" || no "plan with origin: $out"
grep -q "if the push fails the commit stays local: run release site again to plan and approve the remaining push" <<<"$out" && ! grep -q "the same command pushes it" <<<"$out" \
  && ok "the plan says that a push that fails is retried with a new plan, not with the same command" || no "plan retry text: $out"
[ "$(git -C "$R" rev-parse origin/gh-pages)" = "$P1" ] && ok "the plan pushes nothing" || no "the plan moved origin/gh-pages"
$REL site 0.5.0 --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
P2=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && [ "$P2" != "$P1" ] && [ "$(git -C "$R" rev-parse origin/gh-pages)" = "$P2" ] && [ "$(git -C "$T/origin.git" rev-parse gh-pages)" = "$P2" ] && grep -q "^pushed gh-pages (${P2:0:7}) to origin\$" "$T/o" \
  && ok "with an origin the apply pushes the site branch to origin: origin has the new commit" || no "push: rc=$rc $(cat "$T/o")"
! grep -q "^push it with:\|^preview it before you push" "$T/o" && ok "it prints no push command and no preview hint any more" || no "old hints: $(cat "$T/o")"
# the push is journaled once it has been made (verb release:site, from what origin had to the new commit, with the origin's URL), so a run prepared before it verifies after it
jn=$(jq -c --arg o "$P1" --arg n "$P2" 'select(.verb == "release:site" and .ref == "refs/heads/gh-pages" and .remote == "origin" and .old == $o and .new == $n)' "$T/s/ref-journal.jsonl" 2>/dev/null | wc -l)
[ "$jn" = 1 ] && grep -q "^journaled the push of gh-pages to origin (${P1:0:7} to ${P2:0:7}, as the push reported it; origin's one push address is its fetch address, which the line names), so a run prepared before it still verifies" "$T/o" && ok "with an origin the push is journaled after it is made: origin's value to the new commit, verb release:site" || no "push journal ($jn): $(grep journal "$T/o"; tail -3 "$T/s/ref-journal.jsonl")"
[ "$(jq -c 'select(.verb == "release:site") | has("ahead")' "$T/s/ref-journal.jsonl" | sort -u | paste -sd' ')" = false ] && ok "no release:site line carries an \"ahead\" field: not the push, not the move of the branch" || no "ahead field: $(grep release:site "$T/s/ref-journal.jsonl")"
# origin does not answer and the push fails: nothing is journaled for it, the message does not say it was (it does not promise what it cannot know), the commit stays on the local branch,
# the verb says so and prints the manual push command, and exits non-zero
git -C "$R" remote set-url origin "$T/nowhere.git"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
$REL site 0.6.0 --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
P4=$(git -C "$R" rev-parse gh-pages)
{ [ $rc = 1 ] && [ "$P4" != "$P2" ] && ! grep -q "journaled the push" "$T/o" && [ "$(jq -c --arg n "$P4" 'select(.verb == "release:site" and has("remote") and .new == $n)' "$T/s/ref-journal.jsonl" | wc -l)" = 0 ]; } \
  && ok "a push that fails is not journaled, and the verb does not say it was" || no "failed push, journal: rc=$rc $(cat "$T/o"); $(grep '"remote"' "$T/s/ref-journal.jsonl" | tail -n 2)"
grep -q "^or push it by hand with: git -C $R push origin gh-pages (a push made by hand is not journaled, and a run prepared before it will not verify)\$" "$T/o" && ok "and it names the push by hand second, with the warning that it is not journaled" || no "manual push advice: $(cat "$T/o")"
grep -q "^qargi: the push of gh-pages to origin failed:" "$T/o" && grep -q "^the site commit ${P4:0:7} is on the local gh-pages: run qargi release site 0.6.0 again (it pushes that commit and journals the push; it plans the remaining push anew and takes its own approval, the token of the plan just applied is stale, the site branch has the commit now)\$" "$T/o" \
  && [ "$(git -C "$T/origin.git" rev-parse gh-pages)" = "$P2" ] \
  && ok "a push that fails says so, leaves the commit on the local branch, prints the manual push command, says that a new plan is needed to retry, and exits 1" || no "failed push: rc=$rc $(cat "$T/o")"
out=$($REL site 0.6.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "refused \[plan-stale\]" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$P4" ] \
  && ok "the token of the plan that was applied is stale once the commit exists: the same command does not push it" || no "the same token again after the failed push: rc=$rc $out"
out=$($REL status 0.6.0 2>&1); grep -q "^site: built at ${P4:0:7}, not pushed" <<<"$out" && ok "status: built at SHA, not pushed, after the failed push" || no "status after the failed push: $out"
# the same command again, with origin back: the branch is the build of 0.6.0 already, and origin lacks it, so the plan pushes it (nothing is committed), and the apply does
git -C "$R" remote set-url origin "$T/origin.git"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
grep -q "is already the build of 0.6.0, and origin does not have it: nothing is committed; gh-pages is pushed to origin" <<<"$out" && [ -n "$t" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$P4" ] \
  && ok "run again after a failed push: the plan says the build is there and the push is what is left" || no "retry plan: $out"
$REL site 0.6.0 --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$P4" ] && [ "$(git -C "$T/origin.git" rev-parse gh-pages)" = "$P4" ] && grep -q "^pushed gh-pages (${P4:0:7}) to origin\$" "$T/o" && ! grep -q "^built the site" "$T/o" \
  && ok "run again after a failed push: no new commit, the commit made earlier is pushed" || no "retry apply: rc=$rc $(cat "$T/o")"
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "already the build of 0.6.0: nothing to commit" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "and once origin has it, the next run finds nothing to do" || no "after the retry: rc=$rc $out"
# the site.json records 0.6.0 already, but the tip is a hand commit made after the build, and origin lacks it: the origin check is not skipped, the verb says so and exits 1 (nothing is recorded done)
git -C "$R" worktree add -q "$T/handwt" gh-pages && echo "a hand edit" >> "$T/handwt/README.md" && git -C "$T/handwt" commit -q -am "Site: a hand edit" && git -C "$R" worktree remove "$T/handwt"
P5=$(git -C "$R" rev-parse gh-pages)
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "records release 0.6.0 already, but the tip is not the build commit ('Site: built from release 0.6.0'), and origin does not have it: nothing was committed or pushed, and the site step is not done" <<<"$out" && ! grep -q "plan token" <<<"$out" \
  && [ "$(git -C "$R" rev-parse gh-pages)" = "$P5" ] && [ "$(git -C "$T/origin.git" rev-parse gh-pages)" = "$P4" ] && ok "a site branch that records the release but whose tip is a hand commit origin lacks is reported, not skipped" || no "hand commit on top: rc=$rc $out"
git -C "$R" push -q origin gh-pages
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "already the build of 0.6.0: nothing to commit" <<<"$out" && ok "once origin has the tip the run finds nothing to do" || no "after pushing the hand commit: rc=$rc $out"
git -C "$R" checkout -q gh-pages
printf -- '---\ntitle: Broken\ndescription: A page that names a command the release does not have, so that the build of the site refuses it.\n---\n\n## 1. Run\n\n```bash\nqargi nosuchverb\n```\n' > "$R/site/pages/broken.md"
git -C "$R" add -A && git -C "$R" commit -q -m "Site: a broken page" && git -C "$R" checkout -q scratch
P3=$(git -C "$R" rev-parse gh-pages)
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "did not build; nothing was changed" <<<"$out" && grep -q "nosuchverb" <<<"$out" && ! grep -q "plan token" <<<"$out" \
  && [ "$(git -C "$R" rev-parse gh-pages)" = "$P3" ] && [ "$(wts)" = 1 ] && ok "a build error refuses with the generator's report and changes nothing" || no "broken: rc=$rc $out"
[ "$P2" != "$P1" ] || no "0.5.0 was not built"

# --- the site answers point elsewhere: another branch and config
ans '{"enabled": true, "branch": "gh-pages", "config": "nowhere/site.json"}'
out=$($REL site 0.6.0 2>&1) && no "a missing site.config was used" || { grep -q "gh-pages has no nowhere/site.json" <<<"$out" && ok "refuses a site.config the branch lacks" || no "config: $out"; }

# --- release finish under the approved cut goes on to the site step: one approval, the release first and final, then the site is built, committed and pushed to origin
# (a bare repository under $T). A failure of the site step does not undo the release, makes finish exit non-zero and names the retry; the retry with the cut token works.
cp "${DA%/bin/qargi}/tests/fixtures/release/gh" "$T/gh"; chmod +x "$T/gh"; export QARGI_GH=$T/gh
mkdir -p "$T/shim"; RG=$(command -v git)
printf '#!/usr/bin/env bash\ncase " $* " in *" push --porcelain --no-progress --atomic "*) [ -z "${PUSH_LIE:-}" ] || { "%s" "$@"; exit 1; };; esac\nexec "%s" "$@"\n' "$RG" "$RG" > "$T/shim/git"; chmod +x "$T/shim/git"
world_save hand "$T/c" "$T/s"   # the state of the cases above, put back for those after the cuts
# Every case works in the project sitecut at the same paths, with a state of its own: the setup is built once for each kind of site branch and put back before the case
# (world_save, tests/fixtures.sh), so no case sees what another one left.
buildcut() { # [broken]: a repository with the site branch and a bare origin that has master, develop and the site branch; the project's answers; develop verified
  R=$T/sitecut; O=$T/sitecut-origin.git; rm -rf "$R" "$O" "$T/s"; mkdir -m 700 "$T/s"; git init -q -b master "$R"
  cp -r "$ROOT/lib" "$R/lib"; cp "$ROOT/LICENSE" "$ROOT/README.md" "$R/"; echo 0.5.0 > "$R/VERSION"
  printf '# Changelog\n\n## [Unreleased]\n\n## [0.5.0] - 2026-03-01\n\n### Added\n- the first thing\n' > "$R/CHANGELOG.md"
  git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" tag -a 0.5.0 -m 0.5.0 && git -C "$R" branch develop && git -C "$R" checkout -q develop
  printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a second thing\n\n## [0.5.0] - 2026-03-01\n\n### Added\n- the first thing\n' > "$R/CHANGELOG.md"
  git -C "$R" commit -q -am two
  git -C "$R" checkout -q --orphan gh-pages && git -C "$R" rm -rq --cached . && git -C "$R" clean -fdxq
  mkdir -p "$R/site"; cp -r "$ROOT/tests/fixtures/site/pages" "$ROOT/tests/fixtures/site/static" "$ROOT/tests/fixtures/site/site.json" "$R/site/"
  echo "hand pages and site configuration" > "$R/README.md"
  [ "${1:-}" != broken ] || printf -- '---\ntitle: Broken\ndescription: A page that names a command the release does not have, so that the build of the site refuses it.\n---\n\n## 1. Run\n\n```bash\nqargi nosuchverb\n```\n' > "$R/site/pages/broken.md"
  git -C "$R" add -A && git -C "$R" commit -q -m "Site: the hand pages" && git -C "$R" checkout -q -f -b scratch develop
  git init -q --bare "$O"; git -C "$R" remote add origin "$O"; git -C "$R" push -q origin master develop gh-pages
  jq -n --arg p "$R" --arg n sitecut '{schema:1, project:$n, methodology:"gitflow", test_command:"true", site:{enabled:true},
    repo:{url:("https://github.com/acme/" + $n), path:$p, long_lived:["master","develop","gh-pages"], detached:["gh-pages"]}}' > "$T/c/projects/sitecut.json"
  export QARGI_PROJECT=sitecut PR_TEST_FILE=$T/c/sitecut.pr; rm -f "$PR_TEST_FILE"
  $REL verify 0.6.0 >/dev/null 2>&1
}
cutrun() { # plan, approve once, start and push under the cut: CT is its token, CPLAN the plan
  CPLAN=$($REL plan 0.6.0 --date 2026-04-01 2>&1); CT=$(tok <<<"$CPLAN")
  $REL plan 0.6.0 --date 2026-04-01 --plan "$CT" --approved "ship the site too" >/dev/null 2>&1
  $REL start 0.6.0 --plan "$CT" >/dev/null 2>&1; $REL push 0.6.0 --plan "$CT" >/dev/null 2>&1
}
# mkcut CASE [broken]: the world of buildcut; cutworld CASE [broken]: the same after cutrun. G0: the site branch before the case
putback() { world_restore "$1"; R=$T/sitecut; O=$T/sitecut-origin.git; export QARGI_PROJECT=sitecut; G0=$(git -C "$R" rev-parse gh-pages); }
mkcut() {
  local w=cut-${2:-ok}
  if [ ! -e "$T/.world/$w" ]; then buildcut "${2:-}"; world_save "$w" "$R" "$O" "$T/c" "$T/s"; fi
  putback "$w"
}
cutworld() {
  local w=run-${2:-ok}
  if [ ! -e "$T/.world/$w" ]; then
    mkcut "$@"; cutrun; world_save "$w" "$R" "$O" "$T/c" "$T/s"; printf '%s' "$CT" > "$T/$w.token"; printf '%s' "$CPLAN" > "$T/$w.plan"
  fi
  putback "$w"; CT=$(cat "$T/$w.token") CPLAN=$(cat "$T/$w.plan")
}
cutstate() { jq -r '[.steps[] as $s | $s + ":" + (if .done[$s] then "done" else "pending" end)] | join(" ")' "$T/s/release/$QARGI_PROJECT-0.6.0.cut.json"; }
leftovers() { find "$T/s" -maxdepth 1 -name 'release-*' | wc -l; }
ohas() { [ -n "$(git -C "$O" rev-parse -q --verify "$1" 2>/dev/null)" ]; }   # origin has the ref
# one approval, everything lands
cutworld cutok
grep -q "^4. site: build the documentation site of the tag 0.6.0 and commit it on gh-pages, then push gh-pages to origin as it stands then, including any local commits on it that origin does not have (a plain push, no force)\. finish does this step itself, right after its own push" <<<"$CPLAN" \
  && grep -q "the step is run again with: qargi release site 0.6.0 --plan $CT\$" <<<"$CPLAN" && ok "the plan of the cut says that finish pushes the site branch too, after its own push, and names the retry" || no "cut plan: $CPLAN"
[ "$(cutstate)" = "start:done push:done finish:pending site:pending" ] || no "cut state before finish: $(cutstate)"
[ "$(jq -r '.site_push' "$T/s/release/$QARGI_PROJECT-0.6.0.cut.json")" = true ] && ok "the approval of a cut with an origin and a site step records site_push true" || no "site_push: $(cat "$T/s/release/$QARGI_PROJECT-0.6.0.cut.json")"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
GK=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && ohas refs/tags/0.6.0 && [ "$(git -C "$O" rev-parse master)" = "$(git -C "$R" rev-parse master)" ] && [ "$GK" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(git -C "$R" log -1 --format=%s gh-pages)" = "Site: built from release 0.6.0" ] \
  && ok "finish under the cut with a site step: the release is pushed and so is the site branch, one command, one approval" || no "cut finish with site: rc=$rc $out"
[ "$(grep -n "^pushed master, develop and tag 0.6.0" <<<"$out" | cut -d: -f1)" -lt "$(grep -n "^pushed gh-pages (${GK:0:7}) to origin" <<<"$out" | cut -d: -f1)" ] && ok "the release push comes first, the site after it" || no "order: $out"
! grep -q "^next: qargi release site" <<<"$out" && grep -q "^site runs under the cut $CT of 0.6.0 (approved once, in the words: ship the site too)" <<<"$out" && grep -q "is complete: every step is done" <<<"$out" \
  && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] && ok "no next-step line (the step is done), the site ran under the cut's words, the cut is complete" || no "cut finish output: $out"
[ "$(grep -c '"verb":"release:cut"' "$T/s/audit.log")" = 1 ] && grep '"verb":"release:site"' "$T/s/audit.log" | grep -q '"approved":"ship the site too"' && ok "one approval of the cut covers the site: its audit line carries the cut's words" || no "audit: $(cat "$T/s/audit.log")"
[ "$(jq -c --arg o "$G0" --arg n "$GK" 'select(.verb == "release:site" and .project == "sitecut" and .remote == "origin" and .old == $o and .new == $n and (has("ahead") | not))' "$T/s/ref-journal.jsonl" | wc -l)" = 1 ] && ok "the push of the site branch is journaled once, after the push, from origin's value to the pushed commit" || no "journal of the cut's site push: $(grep release:site "$T/s/ref-journal.jsonl")"
[ "$(leftovers)" = 0 ] && [ "$(git -C "$R" worktree list | wc -l)" = 1 ] && ok "no worktree and no extracted tag is left" || no "left: $(ls "$T/s") $(git -C "$R" worktree list)"
out=$($REL status 0.6.0 2>&1); grep -qx "site: pushed" <<<"$out" && ok "status: site: pushed" || no "status after the cut: $out"
# the site step of the cut is done: its token does not run it again. A later release changed the site (here site.json names 0.7.0, pushed); the old token must not put
# release 0.6.0 back on top of it and push that
git -C "$R" worktree add -q "$T/laterwt" gh-pages && jq '.release = "0.7.0"' "$T/laterwt/site/site.json" > "$T/later.json" && cp "$T/later.json" "$T/laterwt/site/site.json" \
  && git -C "$T/laterwt" commit -q -am "Site: built from release 0.7.0" && git -C "$R" worktree remove "$T/laterwt" && git -C "$R" push -q origin gh-pages
GL=$(git -C "$R" rev-parse gh-pages); before=$(cutstate)
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "the site step of the cut is done already (at [0-9T:Z-]*, via cut, the tag commit " <<<"$out" && grep -q "cut-not-covering" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$GL" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GL" ] \
  && [ "$(git -C "$R" show gh-pages:site/site.json | jq -r .release)" = 0.7.0 ] && [ "$(cutstate)" = "$before" ] \
  && ok "the token of a cut whose site step is done does not run it again: the later release stays on the site branch and on origin, and the refusal says what was recorded" || no "the done site step again: rc=$rc $out"

# the site build fails after the release push: the release stands, finish says what failed and the retry, and exits non-zero; the retry with the cut token pushes the site
cutworld cutbad broken
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && ohas refs/tags/0.6.0 && [ "$(git -C "$O" rev-parse master)" = "$(git -C "$R" rev-parse master)" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] \
  && [ ! -e "$T/s/finish-intent/$QARGI_PROJECT-release-0.6.0.json" ] && ok "a site build that fails: the release is pushed and kept, the site branch is as it was, the finish record is gone" || no "cut finish with a broken site: rc=$rc $out"
grep -q "did not build; nothing was changed" <<<"$out" && grep -q "nosuchverb" <<<"$out" && grep -q "^qargi: the release 0.6.0 is done and pushed and stands; only its site step failed (see above)\. Retry it with the same approval: qargi release site 0.6.0 --plan $CT\$" <<<"$out" \
  && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] && [ "$(leftovers)" = 0 ] && [ "$(git -C "$R" worktree list | wc -l)" = 1 ] \
  && ok "it prints what failed and the retry with the cut token; the cut keeps site pending; no worktree is left" || no "failure text: rc=$rc $out; $(cutstate)"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "did not build" <<<"$out" && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && ok "the retry while the page is still broken fails again and changes nothing" || no "retry on the broken page: rc=$rc $out"
git -C "$R" worktree add -q "$T/fixwt" gh-pages && git -C "$T/fixwt" rm -q site/pages/broken.md && git -C "$T/fixwt" commit -q -m "Site: drop the broken page" && git -C "$R" worktree remove "$T/fixwt"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
GK=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(git -C "$R" log -1 --format=%s gh-pages)" = "Site: built from release 0.6.0" ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] \
  && grep -q "is complete: every step is done" <<<"$out" && grep '"verb":"release:site"' "$T/s/audit.log" | grep -q '"approved":"ship the site too"' \
  && ok "the retry with the cut token builds, commits and pushes the site under the cut's words, and the cut is complete" || no "retry: rc=$rc $out; $(cutstate)"

# the site step of a cut is pending (its build failed) and a later release has put its site on the site branch since: the retry with the cut's token is refused before anything is
# built (the site of 0.6.0 would go on top of 0.7.0, and its push would be a fast-forward) and moves nothing; with nothing later on the branch the retry runs (above). The site of
# 0.6.0 then takes its own plan, which says that it replaces the site of the later release
cutworld cutlate broken
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] || no "(setup) the failed site build of cutlate: rc=$rc $out; $(cutstate)"
git -C "$R" worktree add -q "$T/latewt" gh-pages && git -C "$T/latewt" rm -q site/pages/broken.md && jq '.release = "0.7.0"' "$T/latewt/site/site.json" > "$T/late.json" && cp "$T/late.json" "$T/latewt/site/site.json" \
  && git -C "$T/latewt" commit -q -am "Site: built from release 0.7.0" && git -C "$R" worktree remove "$T/latewt" && git -C "$R" push -q origin gh-pages
GL=$(git -C "$R" rev-parse gh-pages)
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && grep -q "a later release, 0\.7\.0, is on the site branch (site/site\.json on gh-pages records it): the site of 0\.6\.0 would replace it, so the site of 0\.6\.0 takes its own plan and approval" <<<"$out" \
  && [ "$(git -C "$R" rev-parse gh-pages)" = "$GL" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GL" ] && [ "$(git -C "$R" show gh-pages:site/site.json | jq -r .release)" = 0.7.0 ] \
  && [ "$(git -C "$O" show gh-pages:site/site.json | jq -r .release)" = 0.7.0 ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] && [ "$(leftovers)" = 0 ] && [ "$(git -C "$R" worktree list | wc -l)" = 1 ] \
  && ok "a pending site step of a cut is not retried with its token once a later release is on the site branch: refused, both site refs and site.json stay at the later release" || no "pending site step after a later release: rc=$rc $out; $(cutstate)"
# the later release is on origin's site branch only (as the last push left it): the same refusal, naming origin/gh-pages
git -C "$R" update-ref refs/heads/gh-pages "$GL^" "$GL"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && grep -q "a later release, 0\.7\.0, is on the site branch (site/site\.json on origin/gh-pages records it)" <<<"$out" \
  && [ "$(git -C "$R" rev-parse gh-pages)" = "$(git -C "$R" rev-parse "$GL^")" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GL" ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && ok "a later release known on origin's site branch refuses the retry as well" || no "later release on origin only: rc=$rc $out; $(cutstate)"
git -C "$R" update-ref refs/heads/gh-pages "$GL"
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && grep -q "^a later release, 0\.7\.0, is on the site branch (site/site\.json on gh-pages records it): this replaces the site of 0\.7\.0 with the site of 0\.6\.0, and the push puts it on origin\$" <<<"$out" \
  && [ "$(git -C "$R" rev-parse gh-pages)" = "$GL" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GL" ] \
  && ok "the own plan of release site says that it replaces the site of the later release" || no "own plan over a later release: rc=$rc $out"

# a later release is on the site branch before finish under a cut with a site step: the plan of the cut says so before the approval; finish releases, does not run the site step
# under the cut (it would replace the later release, and the cut's token is refused for it), says that the site of the version takes its own plan, names no retry with the cut's
# token and exits 0; the next step of the cut and its report say the same
mkcut cutafter
git -C "$R" worktree add -q "$T/afterwt" gh-pages && jq '.release = "0.7.0"' "$T/afterwt/site/site.json" > "$T/after.json" && cp "$T/after.json" "$T/afterwt/site/site.json" \
  && git -C "$T/afterwt" commit -q -am "Site: built from release 0.7.0" && git -C "$R" worktree remove "$T/afterwt" && git -C "$R" push -q origin gh-pages
GL=$(git -C "$R" rev-parse gh-pages)
cutrun
grep -q "^   a later release, 0\.7\.0, is on the site branch already (site/site\.json on gh-pages records it): the site of 0\.6\.0 would replace it, so the cut does not cover the site step while it is there: finish does not run it and ends with 'next: qargi release site 0\.6\.0', which takes its own plan and approval" <<<"$CPLAN" \
  && ok "the plan of the cut says before the approval that a later release is on the site branch and that the site step takes its own plan" || no "cut plan over a later release: $CPLAN"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && ohas refs/tags/0.6.0 && [ "$(git -C "$R" rev-parse gh-pages)" = "$GL" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GL" ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && grep -q "^the site step of the cut $CT is not run: a later release, 0\.7\.0, is on the site branch (site/site\.json on gh-pages records it), and the site of 0\.6\.0 would replace it, which the cut does not cover: the site of 0\.6\.0 takes its own plan and approval (qargi release site 0\.6\.0), whose plan says so\$" <<<"$out" \
  && ! grep -q "Retry it with the same approval\|cut-not-covering\|^site runs under the cut" <<<"$out" && grep -q "^next: qargi release site 0\.6\.0 (with its own plan: a later release, 0\.7\.0, is on the site branch, and the site of 0\.6\.0 would replace it, so the token of the cut $CT does not cover it)\$" <<<"$out" \
  && ! grep -q "^next in the cut $CT: qargi release site" <<<"$out" \
  && ok "finish under the cut with a later release on the site branch: the release is pushed, the site step is not run, finish says it takes its own plan and names no retry with the cut's token" || no "finish over a later release: rc=$rc $out; $(cutstate)"
out=$($REL plan 0.6.0 2>&1)
grep -q "^next: qargi release site 0\.6\.0 (with its own plan: a later release, 0\.7\.0, is on the site branch" <<<"$out" && ! grep -q "^next in the cut $CT: qargi release site" <<<"$out" \
  && ok "the report of the cut names the site step with its own plan too" || no "cut report over a later release: $out"

# the plan line of release site on a later release says what will happen. Nothing later on the site branch: no such line. A later release only on origin's site branch (the
# remote-tracking ref after a fetch), which the local site branch does not have: the plan says that the push is not a fast-forward, so origin refuses it and keeps that site, and
# not that it replaces it; the token does not depend on the line, and is the same again once nothing later is known
mkcut laterorig
out=$($REL site 0.5.0 2>&1); t1=$(tok <<<"$out")
[ -n "$t1" ] && ! grep -q "a later release" <<<"$out" && ok "nothing later on the site branch: the plan has no line about a later release" || no "plan with nothing later: $out"
git clone -q "$O" "$T/laterorig-o2" && git -C "$T/laterorig-o2" checkout -q gh-pages && jq '.release = "0.7.0"' "$T/laterorig-o2/site/site.json" > "$T/lo.json" && cp "$T/lo.json" "$T/laterorig-o2/site/site.json" \
  && git -C "$T/laterorig-o2" commit -q -am "Site: built from release 0.7.0" && git -C "$T/laterorig-o2" push -q origin gh-pages && git -C "$R" fetch -q origin
out=$($REL site 0.5.0 2>&1); t2=$(tok <<<"$out")
grep -q "^a later release, 0\.7\.0, is on origin's site branch as the last fetch or push left it (site/site\.json on origin/gh-pages records it), and the local gh-pages does not have that commit: the push of gh-pages is not a fast-forward of it, so origin refuses it while its branch is there (a plain push, no force) and keeps the site of 0\.7\.0; the site of 0\.5\.0 stays on the local gh-pages\$" <<<"$out" \
  && ! grep -q "this replaces the site of 0\.7\.0" <<<"$out" && [ "$t2" = "$t1" ] && ok "a later release on origin's site branch only: the plan says origin refuses the push and keeps that site, and the token is the same" || no "plan with a later release on origin only: '$t1' '$t2' $out"
git -C "$R" update-ref refs/remotes/origin/gh-pages "$G0"
out=$($REL site 0.5.0 2>&1); t3=$(tok <<<"$out")
! grep -q "a later release" <<<"$out" && [ "$t3" = "$t1" ] && ok "with nothing later known again the line is gone and the token is unchanged" || no "plan after the later release is forgotten: '$t1' '$t3' $out"

# origin refuses the push of the site branch (after taking the release): the release stands, the commit stays on the local site branch, the retry pushes it without a second commit
cutworld cutrej
mkdir -p "$O/hooks"; printf '#!/bin/sh\nwhile read -r old new ref; do [ "$ref" != refs/heads/gh-pages ] || { echo "the site branch is refused here" >&2; exit 1; }; done\nexit 0\n' > "$O/hooks/pre-receive"; chmod +x "$O/hooks/pre-receive"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
GK=$(git -C "$R" rev-parse gh-pages)
[ $rc = 1 ] && ohas refs/tags/0.6.0 && [ "$(git -C "$O" rev-parse master)" = "$(git -C "$R" rev-parse master)" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && [ "$GK" != "$G0" ] \
  && ok "origin refuses the site push: the release is pushed, origin's site branch is as it was, the commit is on the local site branch" || no "refused site push: rc=$rc $out"
grep -q "^qargi: the push of gh-pages to origin failed:" <<<"$out" && grep -q "the site branch is refused here" <<<"$out" && grep -q "^the site commit ${GK:0:7} is on the local gh-pages: run qargi release site 0.6.0 --plan $CT again (it pushes that commit and journals the push)\$" <<<"$out" && grep -q "^or push it by hand with: git -C $R push origin gh-pages (a push made by hand is not journaled, and a run prepared before it will not verify)\$" <<<"$out" \
  && grep -q "^qargi: the release 0.6.0 is done and pushed and stands; only its site step failed (see above)\. Retry it with the same approval: qargi release site 0.6.0 --plan $CT\$" <<<"$out" && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && ok "it says the push failed, why, the manual command and the retry with the cut token; site stays pending in the cut" || no "refused site push text: $out; $(cutstate)"
! grep -q "^origin has commits on gh-pages that this one lacks" <<<"$out" && ok "a pre-receive refusal is not called a non-fast-forward: no advice to fetch and rebase" || no "refusal taken for a non-fast-forward: $out"
out=$($REL status 0.6.0 2>&1); grep -q "^site: built at ${GK:0:7}, not pushed" <<<"$out" && ok "status: built at SHA, not pushed" || no "status after the refused push: $out"
rm -f "$O/hooks/pre-receive"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$GK" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(git -C "$R" log --format=%s gh-pages | grep -c '^Site: built from release 0.6.0$')" = 1 ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] \
  && grep -q "^pushed gh-pages (${GK:0:7}) to origin" <<<"$out" && ok "the retry with the cut token pushes the commit made earlier (no second commit), and the cut is complete" || no "retry after the refusal: rc=$rc $out; $(cutstate)"

# a cut approved with the push of the site branch (site_push true) never records the site step done without a push: after the release push the site push is refused, then the origin
# remote is removed here; the retry with the cut token leaves the step pending and says why (it did not take the missing origin for a local-only success), and once origin is back
# and takes the push the cut is complete
cutworld cutgone
mkdir -p "$O/hooks"; printf '#!/bin/sh\nwhile read -r old new ref; do [ "$ref" != refs/heads/gh-pages ] || { echo "the site branch is refused here" >&2; exit 1; }; done\nexit 0\n' > "$O/hooks/pre-receive"; chmod +x "$O/hooks/pre-receive"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
GK=$(git -C "$R" rev-parse gh-pages)
[ $rc = 1 ] && [ "$GK" != "$G0" ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] || no "(setup) the refused site push of cutgone: rc=$rc $out; $(cutstate)"
git -C "$R" remote remove origin; rm -f "$O/hooks/pre-receive"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] && grep -qi "origin" <<<"$out" && ! grep -q "nothing was pushed" <<<"$out" && ! grep -q "is complete: every step is done" <<<"$out" && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] \
  && ok "a cut that approved the push of the site branch: with origin gone the retry leaves the site step pending, exits non-zero and says why" || no "missing origin on the retry: rc=$rc $out; $(cutstate)"
git -C "$R" remote add origin "$O"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] \
  && ok "with origin back the retry pushes the commit made earlier and the cut is complete" || no "retry with origin back: rc=$rc $out; $(cutstate)"
# origin that vanishes after the commit of the site step was made (the gate has passed by then) leaves the step pending all the same, and finish says the release stands. A git in front
# of the real one makes `git remote get-url origin` fail from the moment the site branch is moved
mkdir -p "$T/shim2"
printf '#!/usr/bin/env bash\ncase " $* " in *" update-ref refs/heads/gh-pages "*) : > "%s/gone.flag";; esac\nif [ -f "%s/gone.flag" ]; then case " $* " in *" remote get-url origin"*) exit 2;; esac; fi\nexec "%s" "$@"\n' "$T" "$T" "$RG" > "$T/shim2/git"; chmod +x "$T/shim2/git"
rm -f "$T/gone.flag"
cutworld cutrace
out=$(PATH=$T/shim2:$PATH $REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
rm -f "$T/gone.flag"; GK=$(git -C "$R" rev-parse gh-pages)
[ $rc = 1 ] && ohas refs/tags/0.6.0 && [ "$GK" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] && ! grep -q "is complete: every step is done" <<<"$out" \
  && grep -q "^qargi: the release 0.6.0 is done and pushed and stands; only its site step failed" <<<"$out" \
  && ok "origin that goes away after the site commit leaves the site step of the cut pending: the release stands, the commit stays local" || no "origin gone after the commit: rc=$rc $out; $(cutstate)"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] && ok "and the retry with origin there pushes it" || no "retry after the vanished origin: rc=$rc $out; $(cutstate)"

# origin has two push addresses and the second refuses the site branch (a pre-receive hook): the first takes the push, the step fails. The retry with the cut's token asks every
# push address, not the fetch address (which has the commit), so it pushes again, is refused again and leaves the step pending; once the second takes it the cut is complete
mkcut cuttwo
B=$T/cuttwo-b.git; git init -q --bare "$B"; git -C "$R" push -q "$B" master develop gh-pages
git -C "$R" config --add remote.origin.pushurl "$O"; git -C "$R" config --add remote.origin.pushurl "$B"
cutrun
mkdir -p "$B/hooks"; printf '#!/bin/sh\nwhile read -r old new ref; do [ "$ref" != refs/heads/gh-pages ] || { echo "the site branch is refused here" >&2; exit 1; }; done\nexit 0\n' > "$B/hooks/pre-receive"; chmod +x "$B/hooks/pre-receive"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
GK=$(git -C "$R" rev-parse gh-pages)
[ $rc = 1 ] && [ "$GK" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(git -C "$B" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$B" rev-parse master)" = "$(git -C "$R" rev-parse master)" ] \
  && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] || no "(setup) the site push refused by one of two push addresses: rc=$rc $out; $(cutstate)"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] && [ "$(git -C "$B" rev-parse gh-pages)" = "$G0" ] && ! grep -q "already the build of 0.6.0: nothing to commit" <<<"$out" \
  && grep -q "the site branch is refused here" <<<"$out" && ! grep -q "is complete: every step is done" <<<"$out" \
  && ok "two push addresses, one refuses: the retry asks each push address, pushes again and leaves the site step pending" || no "retry with one push address lacking the commit: rc=$rc $out; $(cutstate)"
rm -f "$B/hooks/pre-receive"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$B" rev-parse gh-pages)" = "$GK" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] \
  && ok "once every push address takes it, the retry records the site step done" || no "retry with both push addresses taking it: rc=$rc $out; $(cutstate)"
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "already the build of 0.6.0: nothing to commit" <<<"$out" && ok "and with both push addresses at the build there is nothing to do" || no "both push addresses at the build: rc=$rc $out"

# a push address that url.*.insteadOf would rewrite once more for a question is not asked: here a push goes to REAL (pushInsteadOf), and insteadOf would send the question
# to MIRROR, which has the build while REAL lacks it. The verb does not take MIRROR's answer for REAL's: the build is pushed to REAL
mkcut chain
P=$T/chain-real.git; M=$T/chain-mirror.git; git init -q --bare "$P"; git init -q --bare "$M"; git -C "$R" push -q "$P" gh-pages; git -C "$R" push -q "$M" gh-pages
git -C "$R" config "url.$P.pushInsteadOf" "$O"; git -C "$R" config "url.$M.insteadOf" "$P"
mkdir -p "$P/hooks"; printf '#!/bin/sh\nwhile read -r old new ref; do [ "$ref" != refs/heads/gh-pages ] || { echo "the site branch is refused here" >&2; exit 1; }; done\nexit 0\n' > "$P/hooks/pre-receive"; chmod +x "$P/hooks/pre-receive"
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out")
$REL site 0.5.0 --plan "$t" --approved go >/dev/null 2>&1
GK=$(git -C "$R" rev-parse gh-pages); rm -f "$P/hooks/pre-receive"; git -C "$R" push -q "$M" gh-pages
[ "$GK" != "$G0" ] && [ "$(git -C "$P" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$M" rev-parse gh-pages)" = "$GK" ] || no "(setup) the build on MIRROR only: $(git -C "$P" rev-parse gh-pages) $(git -C "$M" rev-parse gh-pages) $GK"
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && ! grep -q "already the build of 0.5.0: nothing to commit" <<<"$out" && grep -q "is already the build of 0.5.0, and origin does not have it: nothing is committed; gh-pages is pushed to origin" <<<"$out" \
  && ok "a push address that insteadOf rewrites again for a question is not asked: the plan pushes the build" || no "chained insteadOf, plan: $out"
out=$($REL site 0.5.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$P" rev-parse gh-pages)" = "$GK" ] && ok "and the apply pushes it to the address the push goes to" || no "chained insteadOf, apply: rc=$rc $out"
# the reason a push address was not asked names the address of the question without its credentials, as it names the push address: a push goes to
# https://example.invalid/leak.git (pushInsteadOf), and insteadOf would put a user and a password in the question. The tip of the site branch is a hand commit over the
# build, so the verb prints that reason and stops; nothing is asked, built or pushed (example.invalid is never contacted)
mkcut leak
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out"); $REL site 0.5.0 --plan "$t" --approved go >/dev/null 2>&1
git -C "$R" worktree add -q "$T/leakwt" gh-pages && echo "a hand edit" >> "$T/leakwt/README.md" && git -C "$T/leakwt" commit -q -am "Site: a hand edit" && git -C "$R" worktree remove "$T/leakwt"
GK=$(git -C "$R" rev-parse gh-pages); GO=$(git -C "$O" rev-parse gh-pages)
[ "$(git -C "$R" log -1 --format=%s "$GK^")" = "Site: built from release 0.5.0" ] && [ "$GO" = "$(git -C "$R" rev-parse "$GK^")" ] || no "(setup) the build of 0.5.0 on origin, a hand commit over it here: $(git -C "$R" log --oneline -2 gh-pages) origin at $GO"
git -C "$R" config "url.https://example.invalid/leak.git.pushInsteadOf" "$O"; git -C "$R" config "url.https://u:SECRET@example.invalid/.insteadOf" "https://example.invalid/"
out=$($REL site 0.5.0 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "and origin does not have it (origin was not asked: the push address https://example.invalid/leak.git was not asked: url.*.insteadOf rewrites it once more for a question (to https://example.invalid/leak.git), which the push does not)" <<<"$out" \
  && ! grep -q "SECRET" <<<"$out" && ! grep -rq "SECRET" "$T/s" && [ "$(git -C "$R" rev-parse gh-pages)" = "$GK" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GO" ] \
  && ok "the address a question would go to is named without its credentials: the password of an insteadOf rule is not in the output or the state" || no "credentials of a rewritten question: rc=$rc $out; $(grep -rl SECRET "$T/s")"

# a release site of its own plan does not complete the site step of a cut that approved the push of the site branch unless it made that push: approved with no origin (a
# local-only build) it exits 0 and says the cut's step stays pending; a push to other addresses than the cut approved does not complete it either
cutworld cutlocal broken
$REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
[ "$(cutstate)" = "start:done push:done finish:done site:pending" ] || no "(setup) the failed site build of cutlocal: $(cutstate)"
git -C "$R" worktree add -q "$T/localwt" gh-pages && git -C "$T/localwt" rm -q site/pages/broken.md && git -C "$T/localwt" commit -q -m "Site: drop the broken page" && git -C "$R" worktree remove "$T/localwt"
git -C "$R" remote remove origin
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$($REL site 0.6.0 --plan "$t" --approved "a local build" 2>&1); rc=$?
GK=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && [ "$(git -C "$R" log -1 --format=%s gh-pages)" = "Site: built from release 0.6.0" ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && grep -q "^the cut $CT of 0.6.0 approved the push of gh-pages to origin, and this build pushed nothing: the site step of the cut stays pending" <<<"$out" && ! grep -q "is complete: every step is done" <<<"$out" \
  && ok "a local-only release site of its own plan does not record the site step of a cut that approved the push: it stays pending, and the verb says so" || no "local-only build under a push cut: rc=$rc $out; $(cutstate)"
git -C "$R" remote add origin "$O"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] \
  && ok "with origin back the cut's token pushes that build and the cut is complete" || no "cut token after the local build: rc=$rc $out; $(cutstate)"
cutworld cutelse broken
$REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
git -C "$R" worktree add -q "$T/elsewt" gh-pages && git -C "$T/elsewt" rm -q site/pages/broken.md && git -C "$T/elsewt" commit -q -m "Site: drop the broken page" && git -C "$R" worktree remove "$T/elsewt"
git init -q --bare "$T/cutelse-other.git"; git -C "$R" remote set-url origin "$T/cutelse-other.git"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$($REL site 0.6.0 --plan "$t" --approved "push it elsewhere" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$T/cutelse-other.git" rev-parse gh-pages)" = "$(git -C "$R" rev-parse gh-pages)" ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && grep -q "^the cut $CT of 0.6.0 approved the push of gh-pages to origin at '$O', and this push went to '$T/cutelse-other.git': the site step of the cut stays pending" <<<"$out" \
  && ok "a release site of its own plan that pushed to other addresses than the cut approved does not record the cut's site step" || no "own-plan push elsewhere under a push cut: rc=$rc $out; $(cutstate)"
# nor does one that pushed another site branch to the same origin: the cut approved the push of gh-pages, and site.branch is docs-site since
cutworld cutbranch broken
$REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
[ "$(cutstate)" = "start:done push:done finish:done site:pending" ] || no "(setup) the failed site build of cutbranch: $(cutstate)"
git -C "$R" branch docs-site gh-pages
git -C "$R" worktree add -q "$T/branchwt" docs-site && git -C "$T/branchwt" rm -q site/pages/broken.md && git -C "$T/branchwt" commit -q -m "Site: drop the broken page" && git -C "$R" worktree remove "$T/branchwt"
jq '.site.branch = "docs-site" | .repo.long_lived += ["docs-site"] | .repo.detached += ["docs-site"]' "$T/c/projects/$QARGI_PROJECT.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/$QARGI_PROJECT.json"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$($REL site 0.6.0 --plan "$t" --approved "push the other branch" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse -q --verify docs-site)" = "$(git -C "$R" rev-parse docs-site)" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] \
  && [ "$(jq -c '.done.site' "$T/s/release/$QARGI_PROJECT-0.6.0.cut.json")" = null ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && grep -q "^the cut $CT of 0.6.0 approved the push of gh-pages to origin, and this push was of docs-site: the site step of the cut stays pending\$" <<<"$out" && ! grep -q "is complete: every step is done" <<<"$out" \
  && ok "a release site of its own plan that pushed another site branch than the cut approved does not record the cut's site step" || no "own-plan push of another branch under a push cut: rc=$rc $out; $(jq -c .done "$T/s/release/$QARGI_PROJECT-0.6.0.cut.json")"
# the push addresses are compared exactly too: a cut that approved the push of the site branch and whose record names no push addresses (it kept only site_origin, the
# address without .git) is not completed by a push of its own plan to origin, which goes where the record does not say
cutworld cutnodest broken
$REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
[ "$(cutstate)" = "start:done push:done finish:done site:pending" ] || no "(setup) the failed site build of cutnodest: $(cutstate)"
git -C "$R" worktree add -q "$T/nodestwt" gh-pages && git -C "$T/nodestwt" rm -q site/pages/broken.md && git -C "$T/nodestwt" commit -q -m "Site: drop the broken page" && git -C "$R" worktree remove "$T/nodestwt"
CRN=$T/s/release/$QARGI_PROJECT-0.6.0.cut.json; jq --arg o "${O%.git}" 'del(.site_dest) | .site_origin = $o' "$CRN" > "$T/x.json" && mv "$T/x.json" "$CRN"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$($REL site 0.6.0 --plan "$t" --approved "push the site" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$(git -C "$R" rev-parse gh-pages)" ] && [ "$(jq -c '.done.site' "$CRN")" = null ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && grep -q "^the cut $CT of 0.6.0 approved the push of gh-pages to origin, and its record does not name the push addresses that approval covered (site_dest), so this push to '$O' does not complete it: the site step of the cut stays pending\$" <<<"$out" \
  && ok "a release site of its own plan does not record the site step of a cut whose record names no push addresses, and says so" || no "own-plan push for a record without site_dest: rc=$rc $out; $(cutstate)"
# a cut approved with no origin (site_push false, no push addresses) is not completed by a push of its own plan to an origin added since: the record names no push addresses,
# and this push went to some (a build with no origin, which matches the record, completes it: tests/test_release_cut.sh)
mkcut cutnoorigin; git -C "$R" remote remove origin
CPLAN=$($REL plan 0.6.0 --date 2026-04-01 2>&1); CT=$(tok <<<"$CPLAN")
$REL plan 0.6.0 --date 2026-04-01 --plan "$CT" --approved "a local site" >/dev/null 2>&1
$REL start 0.6.0 --plan "$CT" >/dev/null 2>&1; $REL verify 0.6.0 >/dev/null 2>&1; $REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
CRL=$T/s/release/$QARGI_PROJECT-0.6.0.cut.json
[ "$(cutstate)" = "start:done finish:done site:pending" ] && [ "$(jq -c '[.site_push, .site_branch, .site_dest]' "$CRL")" = '[false,"gh-pages",null]' ] || no "(setup) the cut of cutnoorigin with no origin: $(cutstate) $(cat "$CRL")"
git -C "$R" remote add origin "$O"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$($REL site 0.6.0 --plan "$t" --approved "push the site" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$(git -C "$R" rev-parse gh-pages)" ] && [ "$(jq -c '.done.site' "$CRL")" = null ] && [ "$(cutstate)" = "start:done finish:done site:pending" ] \
  && grep -q "^the cut $CT of 0.6.0 was approved with no origin (its record names no push addresses), and this push went to '$O': the site step of the cut stays pending\$" <<<"$out" \
  && ok "a release site of its own plan that pushed to origin does not record the site step of a cut approved with no origin, and says so" || no "own-plan push for a cut with no origin: rc=$rc $out; $(cutstate)"
# a retry that records the site step of a pending local cut (no origin; the build of its own plan stopped before the record) records it for the head of the site
# branch it read, built and named in its token (site-head): another run that moves the branch while this one builds (a git in front of the real one moves it when
# the build's site.json is staged) leaves the step pending, and the verb refuses (plan-stale, site-head) with nothing recorded. Without such a move the branch is
# held at that head until the record is written: a jq in front of the real one tries to move it while cut_done writes the record, and fails
mkcut cutrechead; git -C "$R" remote remove origin
CPLAN=$($REL plan 0.6.0 --date 2026-04-01 2>&1); CT=$(tok <<<"$CPLAN")
$REL plan 0.6.0 --date 2026-04-01 --plan "$CT" --approved "a local site" >/dev/null 2>&1
$REL start 0.6.0 --plan "$CT" >/dev/null 2>&1; $REL verify 0.6.0 >/dev/null 2>&1; $REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
$REL site 0.6.0 --plan "$t" --approved "build the site" >/dev/null 2>&1
CRH=$T/s/release/$QARGI_PROJECT-0.6.0.cut.json
[ "$(cutstate)" = "start:done finish:done site:done" ] || no "(setup) the local site build of cutrechead: $(cutstate)"
jq 'del(.done.site)' "$CRH" > "$T/x.json" && mv "$T/x.json" "$CRH"
S1=$(git -C "$R" rev-parse gh-pages); NX=$(git -C "$R" commit-tree -p "$S1" -m "Site: another run" "$S1^{tree}")
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
grep -q "is already the build of 0.6.0 and the repository has no origin remote: the site is built to check it, and nothing is committed or pushed" <<<"$out" || no "(setup) the record-only plan of cutrechead: $out"
mkdir -p "$T/shim5" "$T/shim6"; RJ=$(command -v jq)
cat > "$T/shim5/git" <<EOF
#!/usr/bin/env bash
case " \$* " in *" add -A -- site/site.json "*) "$RG" -C "$R" update-ref refs/heads/gh-pages "$NX" "$S1";; esac
exec "$RG" "\$@"
EOF
cat > "$T/shim6/jq" <<EOF
#!/usr/bin/env bash
case "\$*" in *'.done[\$s] = '*) "$RG" -C "$R" update-ref refs/heads/gh-pages "$NX" "$S1" 2>/dev/null; echo "\$?" > "$T/hold.rc";; esac
exec "$RJ" "\$@"
EOF
chmod +x "$T/shim5/git" "$T/shim6/jq"
a0=$(grep -c '(recorded)' "$T/s/audit.log")
out=$(PATH=$T/shim5:$PATH $REL site 0.6.0 --plan "$t" --approved "record the build" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -q "moved: site-head" <<<"$out" \
  && grep -q "^qargi: gh-pages is at ${NX:0:7}, not at ${S1:0:7}, the head this run built and its plan named (another run moved it after it was read): the site step of the cut $CT of 0.6.0 stays pending, and nothing was recorded (qargi release site 0.6.0 plans it again for the branch as it is now)\$" <<<"$out" \
  && [ "$(jq -c '.done.site' "$CRH")" = null ] && [ "$(cutstate)" = "start:done finish:done site:pending" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$NX" ] \
  && [ "$(grep -c '(recorded)' "$T/s/audit.log")" = "$a0" ] && [ "$(git -C "$R" worktree list | wc -l)" = 1 ] && [ "$(leftovers)" = 0 ] \
  && ok "a retry that records the site step of a pending local cut does not record it when another run moved the site branch during its build: refused (plan-stale, site-head), nothing recorded" \
  || no "record-only retry, branch moved during the build: rc=$rc $out; $(cutstate); gh-pages $(git -C "$R" rev-parse gh-pages)"
git -C "$R" update-ref refs/heads/gh-pages "$S1" "$NX"; jq 'del(.done.site)' "$CRH" > "$T/x.json" && mv "$T/x.json" "$CRH"   # the step pending, whatever the case above did
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out"); rm -f "$T/hold.rc"
out=$(PATH=$T/shim6:$PATH $REL site 0.6.0 --plan "$t" --approved "record the build" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(cutstate)" = "start:done finish:done site:done" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$S1" ] && [ -s "$T/hold.rc" ] && [ "$(cat "$T/hold.rc")" != 0 ] \
  && [ ! -e "$R/.git/refs/heads/gh-pages.lock" ] && grep -q "already: it was built to check it, and nothing was committed or pushed$" <<<"$out" \
  && ok "the retry holds the site branch at the head it built while it records the step: another run cannot move it meanwhile, and the lock is gone after it" \
  || no "record-only retry holding the branch: rc=$rc $out; $(cutstate); gh-pages $(git -C "$R" rev-parse gh-pages); move rc $(cat "$T/hold.rc" 2>/dev/null)"
# git's trace on its standard error (GIT_TRACE=2) is not read as the answer of the hold: the retry holds the branch and records the step
jq 'del(.done.site)' "$CRH" > "$T/x.json" && mv "$T/x.json" "$CRH"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$(GIT_TRACE=2 $REL site 0.6.0 --plan "$t" --approved "record the build" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(cutstate)" = "start:done finish:done site:done" ] && grep -q "trace: built-in: git update-ref --stdin" <<<"$out" && [ ! -e "$R/.git/refs/heads/gh-pages.lock" ] \
  && ok "the hold of the site branch with git's trace on standard error: the step is recorded (the trace stays on standard error)" || no "record-only retry with GIT_TRACE: rc=$rc $out; $(cutstate)"
# the git update-ref that holds the site branch is killed (SIGKILL: a jq in front of the real one kills it while the record is written), so it leaves the branch's lock
# file: the run ends with its record written and says so; the next run says that the recorded holder has ended, and that the lock file is removed only once every git
# command that writes to the repository has stopped and only if it is still there (another writer may hold that path by then); it never removes it itself; once it is
# removed the verb runs again. Both say that the record of the killed hold stays until the next hold of the branch replaces it, and the next hold does
jq 'del(.done.site)' "$CRH" > "$T/x.json" && mv "$T/x.json" "$CRH"
LK=$R/.git/refs/heads/gh-pages.lock; mkdir -p "$T/shim10"
cat > "$T/shim10/jq" <<EOF
#!/usr/bin/env bash
case "\$*" in *'.done[\$s] = '*)
  for p in /proc/[0-9]*; do [ "\$(tr '\0' ' ' < "\$p/cmdline" 2>/dev/null)" != "git -C $R update-ref --stdin " ] || kill -9 "\${p#/proc/}"; done;;
esac
exec "$RJ" "\$@"
EOF
chmod +x "$T/shim10/jq"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$(PATH=$T/shim10:$PATH $REL site 0.6.0 --plan "$t" --approved "record the build" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(cutstate)" = "start:done finish:done site:done" ] && [ -e "$LK" ] && grep -qF "the hold of gh-pages ended abnormally and left its lock file '$LK'" <<<"$out" \
  && grep -qF "Stop every git command that writes to $R; then, if the lock file is still there, remove it (rm -- '$LK')" <<<"$out" \
  && HR=$(find "$T/s" -maxdepth 1 -name 'site-hold-sitecut-*.json') && [ -n "$HR" ] && grep -qF ". The record of this hold, $HR, stays until the next hold of gh-pages replaces it" <<<"$out" \
  && ok "a hold whose git is killed: the record is written, and the run says the lock file was left and that the hold's record stays until the next hold replaces it" || no "hold killed: rc=$rc $out; $(cutstate); lock $(ls "$LK" 2>&1)"
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 1 ] && [ -e "$LK" ] && grep -qF "gh-pages is locked by '$LK': the release site that held it (git update-ref, process " <<<"$out" && grep -qF ") has ended without removing it" <<<"$out" \
  && grep -qF "Stop every git command that writes to $R; then, if the lock file is still there, remove it (rm -- '$LK') and run this again" <<<"$out" \
  && ! grep -q "no live process" <<<"$out" && ! grep -q "plan token" <<<"$out" && grep -qF "run this again. The record of that hold, ${HR:-?}, stays until the next hold of gh-pages replaces it" <<<"$out" \
  && ok "the next run says the recorded holder of the lock has ended and removes it only after every git writer has stopped, and leaves it, and that the record stays until the next hold replaces it" || no "stale lock, next run: rc=$rc $out; lock $(ls "$LK" 2>&1)"
# the hold record is the branch's own: a run for another site branch, which has no lock, leaves the record of gh-pages alone, so gh-pages is still reported with its
# recorded holder afterwards
CPJ=$T/c/projects/$QARGI_PROJECT.json; cp "$CPJ" "$T/cutrechead.json.keep"; git -C "$R" branch docs-site "$S1"
jq '.site.branch = "docs-site" | .repo.long_lived += ["docs-site"] | .repo.detached += ["docs-site"]' "$T/cutrechead.json.keep" > "$CPJ"
out=$($REL site 0.6.0 2>&1); rc=$?
cp "$T/cutrechead.json.keep" "$CPJ"
grep -q "plan token\|nothing to commit" <<<"$out" || no "(setup) a plan for docs-site: rc=$rc $out"
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "gh-pages is locked by '$LK': the release site that held it (git update-ref, process " <<<"$out" && ! grep -q "no release site holds it" <<<"$out" \
  && ok "a run for another site branch leaves the hold record of the locked branch: it is still reported with its recorded holder" || no "hold record after a run for another branch: rc=$rc $out; $(find "$T/s" -maxdepth 1 -name 'site-hold-*')"
rm -f "$LK"
out=$($REL site 0.6.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "already the build of 0.6.0: nothing to commit" <<<"$out" && ok "once the lock is removed the verb runs again" || no "after removing the lock: rc=$rc $out"
# the record of the killed hold is still there (nothing but a hold replaces it); the next run that holds gh-pages (the record-only retry, with the step pending again)
# writes its own record in its place while it holds the branch (a jq in front of the real one copies the record while cut_done writes the step), and its release
# removes it
KP=$(jq -r '.pid // empty' "${HR:-/nonexistent}" 2>/dev/null)
jq 'del(.done.site)' "$CRH" > "$T/x.json" && mv "$T/x.json" "$CRH"; mkdir -p "$T/shim13"; rm -f "$T/hold.seen"
cat > "$T/shim13/jq" <<EOF
#!/usr/bin/env bash
case "\$*" in *'.done[\$s] = '*) cp "${HR:-/nonexistent}" "$T/hold.seen" 2>/dev/null;; esac
exec "$RJ" "\$@"
EOF
chmod +x "$T/shim13/jq"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$(PATH=$T/shim13:$PATH $REL site 0.6.0 --plan "$t" --approved "record the build" 2>&1); rc=$?
[ $rc = 0 ] && [[ $KP =~ ^[0-9]+$ ]] && [ -s "$T/hold.seen" ] && SP2=$(jq -r .pid "$T/hold.seen") && [[ $SP2 =~ ^[0-9]+$ ]] && [ "$SP2" != "$KP" ] \
  && [ "$(jq -r .lock "$T/hold.seen")" = "$LK" ] && [ ! -e "$HR" ] && [ ! -e "$HR.tmp" ] && [ ! -e "$LK" ] && [ "$(cutstate)" = "start:done finish:done site:done" ] \
  && ok "the record of a killed hold stays until the next hold of the branch replaces it with its own, and that hold's release removes it" \
  || no "record of a killed hold replaced: rc=$rc $out; killed $KP, seen $(cat "$T/hold.seen" 2>&1); $(find "$T/s" -maxdepth 1 -name 'site-hold-*'); $(cutstate)"
# a build of its own plan with no origin records the site step of a pending local cut for the commit it made, held there until the record is written, as the
# record-only retry holds the head it built: another run that moves the branch right after the commit (a git in front of the real one moves it once the
# commit's update-ref is done) leaves the step pending, and the verb refuses (plan-stale, site-head) with nothing recorded; without such a move a jq in front of
# the real one tries to move it while cut_done writes the record, and fails
mkcut cutbuildhold; git -C "$R" remote remove origin
CPLAN=$($REL plan 0.6.0 --date 2026-04-01 2>&1); CT=$(tok <<<"$CPLAN")
$REL plan 0.6.0 --date 2026-04-01 --plan "$CT" --approved "a local site" >/dev/null 2>&1
$REL start 0.6.0 --plan "$CT" >/dev/null 2>&1; $REL verify 0.6.0 >/dev/null 2>&1; $REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
CRB=$T/s/release/$QARGI_PROJECT-0.6.0.cut.json; S1=$(git -C "$R" rev-parse gh-pages)
[ "$(cutstate)" = "start:done finish:done site:pending" ] || no "(setup) the cut of cutbuildhold with no origin: $(cutstate)"
mkdir -p "$T/shim11" "$T/shim12"
cat > "$T/shim11/git" <<EOF
#!/usr/bin/env bash
"$RG" "\$@"; rc=\$?
case " \$* " in *" update-ref refs/heads/gh-pages "*)
  if [ "\$rc" = 0 ]; then c=\$("$RG" -C "$R" rev-parse gh-pages); n=\$("$RG" -C "$R" commit-tree -p "\$c" -m "Site: another run" "\$c^{tree}"); "$RG" -C "$R" update-ref refs/heads/gh-pages "\$n" "\$c"; echo "\$n" > "$T/moved.to"; fi;;
esac
exit "\$rc"
EOF
cat > "$T/shim12/jq" <<EOF
#!/usr/bin/env bash
case "\$*" in *'.done[\$s] = '*) c=\$("$RG" -C "$R" rev-parse gh-pages); n=\$("$RG" -C "$R" commit-tree -p "\$c" -m "Site: another run" "\$c^{tree}"); "$RG" -C "$R" update-ref refs/heads/gh-pages "\$n" "\$c" 2>/dev/null; echo "\$?" > "$T/hold.rc";; esac
exec "$RJ" "\$@"
EOF
chmod +x "$T/shim11/git" "$T/shim12/jq"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out"); rm -f "$T/moved.to"
out=$(PATH=$T/shim11:$PATH $REL site 0.6.0 --plan "$t" --approved "build the site" 2>&1); rc=$?
MV=$(cat "$T/moved.to" 2>/dev/null)
[ $rc = 1 ] && [ -n "$MV" ] && grep -q "plan-stale" <<<"$out" && grep -q "moved: site-head" <<<"$out" && grep -q "^qargi: gh-pages is at ${MV:0:7}, not at [0-9a-f]\{7\}, the commit this run made (another run moved it after it was read): the site step of the cut $CT of 0.6.0 stays pending, and nothing was recorded (qargi release site 0.6.0 plans it again for the branch as it is now)\$" <<<"$out" \
  && [ "$(jq -c '.done.site' "$CRB")" = null ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$MV" ] && [ ! -e "$R/.git/refs/heads/gh-pages.lock" ] \
  && ok "a build with no origin does not record the site step of the local cut when another run moved the site branch after its commit: refused (plan-stale, site-head), nothing recorded" \
  || no "build with no origin, branch moved after the commit: rc=$rc $out; $(cutstate); gh-pages $(git -C "$R" rev-parse gh-pages)"
git -C "$R" update-ref refs/heads/gh-pages "$S1"; rm -f "$T/hold.rc"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$(PATH=$T/shim12:$PATH $REL site 0.6.0 --plan "$t" --approved "build the site" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(cutstate)" = "start:done finish:done site:done" ] && [ "$(git -C "$R" log -1 --format=%s gh-pages)" = "Site: built from release 0.6.0" ] \
  && [ -s "$T/hold.rc" ] && [ "$(cat "$T/hold.rc")" != 0 ] && [ ! -e "$R/.git/refs/heads/gh-pages.lock" ] && [ -z "$(find "$T/s" -maxdepth 1 -name 'site-hold-sitecut-*')" ] \
  && ok "a build with no origin holds the site branch at its commit while it records the step: another run cannot move it meanwhile, and the lock and the hold record are gone after it" \
  || no "build with no origin holding the branch: rc=$rc $out; $(cutstate); gh-pages $(git -C "$R" log -1 --format='%h %s' gh-pages); move rc $(cat "$T/hold.rc" 2>/dev/null)"
# the retry under the cut that finds the build there already and on origin ("nothing to commit") records the site step for the head it read before the build, and holds it
# there as the record-only retry does: a move of the branch during the build leaves the step pending (plan-stale, site-head), and a move while the record is written fails
cutworld cutnchead
$REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
CRC=$T/s/release/$QARGI_PROJECT-0.6.0.cut.json; S1=$(git -C "$R" rev-parse gh-pages)
[ "$(cutstate)" = "start:done push:done finish:done site:done" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$S1" ] || no "(setup) the site of cutnchead built and pushed: $(cutstate)"
jq 'del(.done.site)' "$CRC" > "$T/x.json" && mv "$T/x.json" "$CRC"
NX=$(git -C "$R" commit-tree -p "$S1" -m "Site: another run" "$S1^{tree}")
mkdir -p "$T/shim8" "$T/shim9"
cat > "$T/shim8/git" <<EOF
#!/usr/bin/env bash
case " \$* " in *" add -A -- site/site.json "*) "$RG" -C "$R" update-ref refs/heads/gh-pages "$NX" "$S1";; esac
exec "$RG" "\$@"
EOF
cat > "$T/shim9/jq" <<EOF
#!/usr/bin/env bash
case "\$*" in *'.done[\$s] = '*) "$RG" -C "$R" update-ref refs/heads/gh-pages "$NX" "$S1" 2>/dev/null; echo "\$?" > "$T/hold.rc";; esac
exec "$RJ" "\$@"
EOF
chmod +x "$T/shim8/git" "$T/shim9/jq"
out=$(PATH=$T/shim8:$PATH $REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -q "moved: site-head" <<<"$out" && grep -q "^qargi: gh-pages is at ${NX:0:7}, not at ${S1:0:7}, the head this run built" <<<"$out" \
  && [ "$(jq -c '.done.site' "$CRC")" = null ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$NX" ] \
  && ok "the retry under the cut that finds nothing to commit does not record the step when another run moved the site branch during its build: refused (plan-stale, site-head)" \
  || no "nothing-to-commit retry, branch moved during the build: rc=$rc $out; $(cutstate); gh-pages $(git -C "$R" rev-parse gh-pages)"
git -C "$R" update-ref refs/heads/gh-pages "$S1" "$NX"; jq 'del(.done.site)' "$CRC" > "$T/x.json" && mv "$T/x.json" "$CRC"; rm -f "$T/hold.rc"
out=$(PATH=$T/shim9:$PATH $REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "already the build of 0.6.0: nothing to commit" <<<"$out" && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$S1" ] \
  && [ -s "$T/hold.rc" ] && [ "$(cat "$T/hold.rc")" != 0 ] && [ ! -e "$R/.git/refs/heads/gh-pages.lock" ] \
  && ok "and it holds the site branch at that head while it records the step: another run cannot move it meanwhile, and the lock is gone after it" \
  || no "nothing-to-commit retry holding the branch: rc=$rc $out; $(cutstate); gh-pages $(git -C "$R" rev-parse gh-pages); move rc $(cat "$T/hold.rc" 2>/dev/null)"

# the credit is held to the destination of the push that was made, not to origin read again after it: a push of its own plan to another bare repository, with origin
# set back to the address the cut approved right after the push (a git in front of the real one does it), does not complete the cut, which approved only that address
cutworld cutback broken
$REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
git -C "$R" worktree add -q "$T/backwt" gh-pages && git -C "$T/backwt" rm -q site/pages/broken.md && git -C "$T/backwt" commit -q -m "Site: drop the broken page" && git -C "$R" worktree remove "$T/backwt"
git init -q --bare "$T/cutback-other.git"; git -C "$R" remote set-url origin "$T/cutback-other.git"
mkdir -p "$T/shim3"
printf '#!/usr/bin/env bash\n"%s" "$@"; rc=$?\ncase " $* " in *" push --porcelain --no-progress --no-follow-tags origin "*) [ "$rc" != 0 ] || "%s" -C "%s" remote set-url origin "%s";; esac\nexit $rc\n' "$RG" "$RG" "$R" "$O" > "$T/shim3/git"; chmod +x "$T/shim3/git"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$(PATH=$T/shim3:$PATH $REL site 0.6.0 --plan "$t" --approved "push it elsewhere" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$T/cutback-other.git" rev-parse gh-pages)" = "$(git -C "$R" rev-parse gh-pages)" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$R" remote get-url origin)" = "$O" ] \
  && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && grep -q "^the cut $CT of 0.6.0 approved the push of gh-pages to origin at '$O', and this push went to '$T/cutback-other.git': the site step of the cut stays pending" <<<"$out" \
  && ok "a push to another address is not credited when origin is set back to the approved address after it: the credit takes the destination of the push" || no "origin set back after the push: rc=$rc $out; $(cutstate)"

# a build of its own plan that pushed nothing never completes a cut that approved the push of the site branch, also when origin is back by the time the step is
# recorded: here the record keeps only site_origin (no push addresses), origin is removed for the build, and a git in front of the real one adds it again right
# before site_record_done asks for it (its third question for origin's address after the site branch moved)
cutworld cutlocalpush broken
$REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1
git -C "$R" worktree add -q "$T/lpwt" gh-pages && git -C "$T/lpwt" rm -q site/pages/broken.md && git -C "$T/lpwt" commit -q -m "Site: drop the broken page" && git -C "$R" worktree remove "$T/lpwt"
CRP=$T/s/release/$QARGI_PROJECT-0.6.0.cut.json; jq --arg o "${O%.git}" 'del(.site_dest) | .site_origin = $o' "$CRP" > "$T/x.json" && mv "$T/x.json" "$CRP"
git -C "$R" remote remove origin
mkdir -p "$T/shim4"; rm -f "$T/lp.flag" "$T/lp.count"
printf '#!/usr/bin/env bash\ncase " $* " in *" update-ref refs/heads/gh-pages "*) : > "%s";; esac\nif [ -f "%s" ]; then case " $* " in *" remote get-url origin"*) n=$(( $(cat "%s" 2>/dev/null || echo 0) + 1 )); echo "$n" > "%s"; [ "$n" != 3 ] || "%s" -C "%s" remote add origin "%s";; esac; fi\nexec "%s" "$@"\n' \
  "$T/lp.flag" "$T/lp.flag" "$T/lp.count" "$T/lp.count" "$RG" "$R" "$O" "$RG" > "$T/shim4/git"; chmod +x "$T/shim4/git"
out=$($REL site 0.6.0 2>&1); t=$(tok <<<"$out")
out=$(PATH=$T/shim4:$PATH $REL site 0.6.0 --plan "$t" --approved "a local build" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$R" log -1 --format=%s gh-pages)" = "Site: built from release 0.6.0" ] && [ "$(git -C "$R" remote get-url origin 2>/dev/null)" = "$O" ] \
  && [ "$(jq -c '.done.site' "$CRP")" = null ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && grep -q "^the cut $CT of 0.6.0 approved the push of gh-pages to origin, and this build pushed nothing: the site step of the cut stays pending" <<<"$out" \
  && ok "a build that pushed nothing does not complete a cut that approved the push, though origin is back when the step would be recorded" || no "local build under a push cut, origin back: rc=$rc $out; $(cutstate); count $(cat "$T/lp.count" 2>/dev/null)"

# the ref journal cannot be written (its lock is a directory here): the push is made all the same, as journaling is best effort, but the verb never says that it journaled the push
mkcut jfail
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out")
JL=$T/s/ref-journal.jsonl.lock; rm -f "$JL"; mkdir "$JL"
$REL site 0.5.0 --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
rmdir "$JL"
GP=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && [ "$GP" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GP" ] && grep -q "^pushed gh-pages (${GP:0:7}) to origin\$" "$T/o" \
  && grep -q "warning: the ref journal could not be written for refs/heads/gh-pages (release:site)" "$T/o" && ! grep -q "^journaled the push" "$T/o" \
  && grep -q "^the push of gh-pages to origin could not be journaled (see above)" "$T/o" \
  && ok "a journal that cannot be written: the push is made, the warning is printed, and the verb says the push could not be journaled, not that it was" || no "journal append failure: rc=$rc $(cat "$T/o")"
[ "$(jq -c 'select(.verb == "release:site" and .project == "sitecut" and has("remote"))' "$T/s/ref-journal.jsonl" 2>/dev/null | grep -c . || true)" = 0 ] && ok "(and no line of that push is in the journal)" || no "a journal line of the push exists: $(grep '"project":"sitecut"' "$T/s/ref-journal.jsonl")"

# origin is not asked (its fetch address does not answer) but takes the push (its push address works): a journal line names the fetch address, which is not where the
# push went, so none is written, and the verb says why and promises nothing about a run prepared before it
mkcut unasked
git -C "$R" config remote.origin.pushurl "$O"; git -C "$R" remote set-url origin "$T/nowhere.git"
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out")
$REL site 0.5.0 --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
GP=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && [ "$GP" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GP" ] \
  && grep -q "^the push of gh-pages to origin is not journaled (origin's push address is not its fetch address, which a journal line names, so the line would not stand for the repository the push went to): a run prepared before the push will not verify and must be prepared again" "$T/o" \
  && ! grep -q "still verifies" "$T/o" \
  && ok "origin whose push address is not its fetch address takes the push: nothing is journaled, and the verb says why and promises no verification" || no "unasked: rc=$rc $(cat "$T/o")"
[ "$(jq -c 'select(.verb == "release:site" and .project == "sitecut" and has("remote"))' "$T/s/ref-journal.jsonl" | wc -l)" = 0 ] && ok "(and no line of that push is in the journal)" || no "a journal line of the unasked push: $(grep sitecut "$T/s/ref-journal.jsonl")"

# the push of the site branch is held to the secret scan of what it sends (push-secret-scan): a hand commit on the site branch that adds a private key (made now,
# never printed) is in the range from origin's tip of the branch, so the push is refused after the build commit and origin keeps its site branch
mkcut sitekey
git -C "$R" worktree add -q "$T/skwt" gh-pages && ssh-keygen -q -t ed25519 -N '' -C test -f "$T/skwt/site/id_site" </dev/null && rm -f "$T/skwt/site/id_site.pub" \
  && git -C "$T/skwt" add -A && git -C "$T/skwt" commit -q -m "Site: a key by mistake" && git -C "$R" worktree remove --force "$T/skwt"
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out")
out=$($REL site 0.5.0 --plan "$t" --approved go 2>&1); rc=$?
GP=$(git -C "$R" rev-parse gh-pages)
[ $rc = 1 ] && grep -q '^qargi-refusal/1 {"code":"push-secret-scan","exit":1,"verb":"release site"' <<<"$out" && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && [ "$GP" != "$G0" ] \
  && grep -q "the secret scan of the commits a push of gh-pages sends (${G0:0:12}\.\.${GP:0:12}) did not pass: secret-scan fail 2 commits, 0 allowed, 1 not allowed: private-key site/id_site " <<<"$out" \
  && grep -q "^  more: .*nothing was pushed: the site commit ${GP:0:7} is on the local gh-pages" <<<"$out" && ! grep -q 'PRIVATE KEY\|b3BlbnNzaC1rZXk' <<<"$out" \
  && ok "release site: a key on the site branch is refused before the push (push-secret-scan), origin keeps its site branch" || no "site key: rc=$rc $out"

# the push of the site branch moves that branch only: with push.followTags set, an annotated tag on a commit of the site branch that origin lacks is not pushed with it
mkcut follow
git -C "$R" config push.followTags true; git -C "$R" tag -a site-mark -m "a tag on the site branch" "$G0"
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out")
$REL site 0.5.0 --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
GP=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && [ "$GP" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GP" ] && ! ohas refs/tags/site-mark && [ -z "$(git -C "$O" tag -l)" ] \
  && ok "with push.followTags set the site push takes no tag along: origin has the site branch and no tag" || no "followTags: rc=$rc tags on origin: $(git -C "$O" tag -l | paste -sd' ') $(cat "$T/o")"

# origin took a commit on the site branch that the local one lacks: the push is rejected as non-fast-forward, the failure says to fetch and rebase; the release stands
cutworld cutdiv
git clone -q "$O" "$T/cutdiv-o2" && git -C "$T/cutdiv-o2" checkout -q gh-pages && echo "elsewhere" >> "$T/cutdiv-o2/README.md" && git -C "$T/cutdiv-o2" commit -q -am "Site: edited elsewhere" && git -C "$T/cutdiv-o2" push -q origin gh-pages
GD=$(git -C "$O" rev-parse gh-pages)
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && ohas refs/tags/0.6.0 && [ "$(git -C "$O" rev-parse gh-pages)" = "$GD" ] && grep -q "^qargi: the push of gh-pages to origin failed:" <<<"$out" \
  && grep -q "^origin has commits on gh-pages that this one lacks: git -C $R fetch origin gh-pages, rebase gh-pages onto origin/gh-pages, then run this again" <<<"$out" && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && ok "a site push rejected as non-fast-forward suggests fetching the site branch and rebasing it; the release stands" || no "diverged site branch: rc=$rc $out"
# the rejected push is not in the journal: no line goes from what origin had (the commit made elsewhere) to the commit that was refused, so a later forced update between the two is not explained by it
[ "$(jq -c --arg o "$GD" 'select(.verb == "release:site" and .project == "sitecut" and has("remote") and .old == $o)' "$T/s/ref-journal.jsonl" | wc -l)" = 0 ] && [ "$(jq -c 'select(.verb == "release:site" and .project == "sitecut" and has("remote"))' "$T/s/ref-journal.jsonl" | wc -l)" = 0 ] \
  && ok "the push that origin rejected leaves no line in the ref journal" || no "journal after the rejected push: $(grep sitecut "$T/s/ref-journal.jsonl" | grep '"remote"')"

# the approval binds the push of the site branch, its branch and its destination. The token of release site and the token of the cut carry whether the branch is pushed, the
# branch and origin's address (as the ref journal spells it), and the cut's record keeps them: a change of site.branch, of origin's address, or an origin added or removed
# after the plan needs a new plan
setans() { jq "$1" "$T/c/projects/$QARGI_PROJECT.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/$QARGI_PROJECT.json"; }
mkcut toksite
git -C "$R" remote remove origin
out=$($REL site 0.5.0 2>&1); tl=$(tok <<<"$out")
grep -q "^the repository has no origin remote: nothing is pushed" <<<"$out" || no "(setup) the local-only plan: $out"
git -C "$R" remote add origin "$O"
out=$($REL site 0.5.0 2>&1); tp=$(tok <<<"$out")
[ -n "$tl" ] && [ -n "$tp" ] && [ "$tl" != "$tp" ] && ok "the token of a release site plan made with no origin is not the token of the plan made with one" || no "site tokens: local-only '$tl', with origin '$tp'"
[ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] || no "(setup) gh-pages moved"
out=$($REL site 0.5.0 --plan "$tl" --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "refused \[plan-stale\].*site-push" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] \
  && ok "a release site plan made with no origin (nothing is pushed) is refused once origin exists: nothing was committed or pushed" || no "local-only plan with an origin: rc=$rc $out"
git -C "$R" remote remove origin
out=$($REL site 0.5.0 --plan "$tp" --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "refused \[plan-stale\].*site-push" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] \
  && ok "and a plan made with an origin is refused once origin is gone" || no "plan with an origin, origin removed: rc=$rc $out"
git init -q --bare "$T/toksite-other.git"; git -C "$R" remote add origin "$T/toksite-other.git"
out=$($REL site 0.5.0 --plan "$tp" --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "refused \[plan-stale\].*site-dest" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && ! git -C "$T/toksite-other.git" rev-parse -q --verify gh-pages >/dev/null \
  && ok "a plan made for one origin is refused when origin is another repository: nothing was pushed there" || no "plan with an origin, another origin: rc=$rc $out"
git -C "$R" remote set-url origin "$O"
out=$($REL site 0.5.0 --plan "$tp" --approved go 2>&1); rc=$?
GP=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && [ "$GP" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GP" ] && ok "with origin as planned the same plan applies and pushes" || no "plan applied with origin as planned: rc=$rc $out"
# the approval binds the push addresses exactly (only credentials are left out): an address that differs only by a trailing slash is another destination for the token, and two
# bare repositories named site and site.git (which the ref journal spells alike, without .git) are two destinations, so a plan made with origin at one is refused at the other
mkcut tokspell
git -C "$R" remote set-url origin "$O/"
out=$($REL site 0.5.0 2>&1); tq=$(tok <<<"$out")
git -C "$R" remote set-url origin "$O"
out=$($REL site 0.5.0 2>&1); tr=$(tok <<<"$out")
[ -n "$tq" ] && [ -n "$tr" ] && [ "$tq" != "$tr" ] && ok "two spellings of origin's push address (a trailing /) are two destinations: the token binds the address exactly" || no "two spellings of origin: '$tq' '$tr'"
mkcut tokgit
git init -q --bare "$T/tokgit-site.git"; git init -q --bare "$T/tokgit-site"
git -C "$R" remote set-url origin "$T/tokgit-site.git"
out=$($REL site 0.5.0 2>&1); tg=$(tok <<<"$out")
grep -q "^  the approval covers the push of gh-pages to origin at '$T/tokgit-site.git' (the push addresses, exactly)" <<<"$out" && ok "the plan names the push address with its .git" || no "plan of the .git origin: $out"
git -C "$R" remote set-url origin "$T/tokgit-site"
out=$($REL site 0.5.0 --plan "$tg" --approved go 2>&1); rc=$?
[ -n "$tg" ] && [ $rc != 0 ] && grep -q "refused \[plan-stale\].*site-dest" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && ! git -C "$T/tokgit-site" rev-parse -q --verify gh-pages >/dev/null \
  && ! git -C "$T/tokgit-site.git" rev-parse -q --verify gh-pages >/dev/null && ok "a plan made with origin at site.git is refused once origin is site: nothing was committed or pushed to either" || no "site.git swapped for site: rc=$rc $out"
# the credentials of a push address are not in the plan, its token's record or the text: the address is shown without them
mkcut tokcred
git -C "$R" config remote.origin.pushurl "https://someone:s3cret-token@example.invalid/acme/tokcred.git"
out=$($REL site 0.5.0 2>&1); tc1=$(tok <<<"$out")
[ -n "$tc1" ] && grep -q "^  the approval covers the push of gh-pages to origin at 'https://example.invalid/acme/tokcred.git' (the push addresses, exactly)" <<<"$out" && ! grep -q "s3cret\|someone" <<<"$out" \
  && ! grep -rq "s3cret" "$T/s/plans" && ok "the push address is bound and shown without its credentials (and with its .git)" || no "credentials of the push address: $out; $(grep -rl s3cret "$T/s/plans")"
git -C "$R" config --unset-all remote.origin.pushurl
# a push address that is not valid UTF-8 cannot be bound to the approval exactly (the JSON of the token and the record reads such bytes as U+FFFD, so two paths that
# differ in them would read alike): the plan of release site and the plan of the cut refuse it before a token, and nothing is built or pushed; with the site off the cut
# refuses it too, as its push and finish steps are bound to the push addresses
mkcut tokbyte
XO=$T/tokbyte-$'\xff'.git; git init -q --bare "$XO"; git -C "$R" push -q "$XO" gh-pages; git -C "$R" remote set-url origin "$XO"
out=$($REL site 0.5.0 2>&1); rc=$?
[ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "a push address of origin is not valid UTF-8" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$XO" rev-parse gh-pages)" = "$G0" ] \
  && [ "$(leftovers)" = 0 ] && [ "$(git -C "$R" worktree list | wc -l)" = 1 ] && ok "a push address that is not valid UTF-8: the plan of release site refuses it, nothing is built or pushed" || no "release site with a push address that is not UTF-8: rc=$rc $out"
out=$($REL plan 0.6.0 --date 2026-04-01 2>&1); rc=$?
[ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "a push address of origin is not valid UTF-8" <<<"$out" && [ ! -e "$T/s/release/$QARGI_PROJECT-0.6.0.cut.json" ] \
  && ok "and the plan of a cut with a site step refuses it before a token" || no "cut plan with a push address that is not UTF-8: rc=$rc $out"
jq '.site.enabled = false' "$T/c/projects/$QARGI_PROJECT.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/$QARGI_PROJECT.json"
out=$($REL plan 0.6.0 --date 2026-04-01 2>&1); rc=$?
[ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "a push address of origin is not valid UTF-8, so it cannot be bound to the approval of a push to origin" <<<"$out" && [ ! -e "$T/s/release/$QARGI_PROJECT-0.6.0.cut.json" ] \
  && ok "a project with no site step refuses it in the plan of its cut too: the push and finish steps are bound to the push addresses" || no "cut plan without a site step: rc=$rc $out"
# origin is read again right before the push, which names it: a push address changed after the gate (here when the site branch is moved) is not pushed to; the commit stays local
mkcut reread
git init -q --bare "$T/reread-other.git"
mkdir -p "$T/shim3"
printf '#!/usr/bin/env bash\ncase " $* " in *" update-ref refs/heads/gh-pages "*) "%s" -C "%s" remote set-url origin "%s";; esac\nexec "%s" "$@"\n' "$RG" "$R" "$T/reread-other.git" "$RG" > "$T/shim3/git"; chmod +x "$T/shim3/git"
out=$($REL site 0.5.0 2>&1); t=$(tok <<<"$out")
out=$(PATH=$T/shim3:$PATH $REL site 0.5.0 --plan "$t" --approved go 2>&1); rc=$?
GP=$(git -C "$R" rev-parse gh-pages)
[ $rc = 1 ] && [ "$GP" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && ! git -C "$T/reread-other.git" rev-parse -q --verify gh-pages >/dev/null \
  && grep -q "^qargi: the approval covered the push of gh-pages to origin at '$O', and a push to origin goes to '$T/reread-other.git' now: nothing was pushed, and the site step is not done" <<<"$out" \
  && grep -q "^the site commit ${GP:0:7} is on the local gh-pages: run qargi release site 0.5.0 again" <<<"$out" && ! grep -q "^pushed gh-pages" <<<"$out" \
  && ok "origin pointed elsewhere after the gate: nothing is pushed there, the commit stays on the local site branch, exit 1" || no "origin changed before the push: rc=$rc $out"

# the destination is where the push goes: a push address (remote.origin.pushurl, url.X.pushInsteadOf) or a second address of origin moves it while the fetch address stays, so the
# plan made before is refused, and the same plan applies once the configuration is as it was
mkcut tokpush
out=$($REL site 0.5.0 2>&1); tp=$(tok <<<"$out")
git init -q --bare "$T/tokpush-other.git"
for how in pushurl pushinsteadof pushurl2 url2; do
  case $how in
    pushurl) git -C "$R" config remote.origin.pushurl "$T/tokpush-other.git";;
    pushinsteadof) git -C "$R" config "url.$T/tokpush-other.git.pushInsteadOf" "$O";;
    pushurl2) git -C "$R" config --add remote.origin.pushurl "$O"; git -C "$R" config --add remote.origin.pushurl "$T/tokpush-other.git";;
    url2) git -C "$R" config --add remote.origin.url "$T/tokpush-other.git";;
  esac
  out=$($REL site 0.5.0 --plan "$tp" --approved go 2>&1); rc=$?
  [ $rc != 0 ] && grep -q "refused \[plan-stale\].*site-dest" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && ! git -C "$T/tokpush-other.git" rev-parse -q --verify gh-pages >/dev/null \
    && ok "a plan made before a push address was set ($how) is refused: nothing was committed or pushed" || no "plan after the push address ($how): rc=$rc $out"
  git -C "$R" config --unset-all remote.origin.pushurl; git -C "$R" config --unset-all "url.$T/tokpush-other.git.pushInsteadOf"
  git -C "$R" config --unset-all remote.origin.url; git -C "$R" config --add remote.origin.url "$O"
done
out=$($REL site 0.5.0 --plan "$tp" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$(git -C "$R" rev-parse gh-pages)" ] && ok "with the push addresses as planned the same plan applies and pushes" || no "plan with the push addresses back: rc=$rc $out"

# the token of the cut names the push, the branch and the destination when the cut has a site step, and the record keeps them; a project without a site step has the basis it had
cutworld cutchg
CB=$(jq -r '[.lines[].label] | unique | sort | join(" ")' <<<"$($DA plan show "$CT" --json)")
[ "$CB" = "allow-empty base branch date fix-paths head keep kind master project pull-request push-dest second site-branch site-dest site-push start-plan steps version" ] && ok "the plan of a cut with a site step has the lines site-push, site-branch and site-dest (and push-dest, as every cut that pushes)" || no "cut plan labels: $CB"
CR=$T/s/release/$QARGI_PROJECT-0.6.0.cut.json
[ "$(jq -c '[.site_push, .site_branch, .site_dest]' "$CR")" = "$(jq -nc --arg o "$O" '[true, "gh-pages", [$o]]')" ] && ! jq -e 'has("site_origin")' "$CR" >/dev/null \
  && ok "the record of the approval keeps site_push, site_branch and site_dest (the push addresses exactly, .git kept)" || no "cut record: $(jq -c '[.site_push, .site_branch, .site_dest, .site_origin]' "$CR")"
setans '.site.branch = "docs-site" | .repo.long_lived += ["docs-site"] | .repo.detached += ["docs-site"]'; git -C "$R" branch docs-site gh-pages
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && grep -q "docs-site" <<<"$out" && [ -z "$(git -C "$R" tag -l 0.6.0)" ] && ! ohas refs/tags/0.6.0 && [ "$(cutstate)" = "start:done push:done finish:pending site:pending" ] \
  && ok "site.branch changed after the plan: finish under the cut is refused before anything is merged, tagged or pushed" || no "finish after site.branch changed: rc=$rc $out; $(cutstate)"
setans '.site.branch = "gh-pages"'
git init -q --bare "$T/cutchg-other.git"; git -C "$R" remote set-url origin "$T/cutchg-other.git"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && [ -z "$(git -C "$R" tag -l 0.6.0)" ] && [ "$(cutstate)" = "start:done push:done finish:pending site:pending" ] \
  && ok "origin pointing elsewhere after the plan: finish under the cut is refused before anything moves" || no "finish after origin changed: rc=$rc $out; $(cutstate)"
git -C "$R" remote remove origin
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && [ -z "$(git -C "$R" tag -l 0.6.0)" ] \
  && ok "origin removed after the plan: finish under the cut is refused before anything moves" || no "finish after origin removed: rc=$rc $out"
git -C "$R" remote add origin "$O"
for how in pushurl pushinsteadof; do   # where the push goes, not the fetch address, is the destination the approval covered
  case $how in
    pushurl) git -C "$R" config remote.origin.pushurl "$T/cutchg-other.git";;
    pushinsteadof) git -C "$R" config "url.$T/cutchg-other.git.pushInsteadOf" "$O";;
  esac
  out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
  [ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && [ -z "$(git -C "$R" tag -l 0.6.0)" ] && ! ohas refs/tags/0.6.0 && [ "$(cutstate)" = "start:done push:done finish:pending site:pending" ] \
    && ok "a push address set after the plan ($how): finish under the cut is refused before it merges anything" || no "finish after the push address ($how): rc=$rc $out; $(cutstate)"
  git -C "$R" config --unset-all remote.origin.pushurl; git -C "$R" config --unset-all "url.$T/cutchg-other.git.pushInsteadOf"
done
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$(git -C "$R" rev-parse gh-pages)" ] \
  && ok "with the site branch and origin as planned the same finish goes on, and does the site step" || no "finish with the answers back: rc=$rc $out; $(cutstate)"
# the same for the site step run by its own entry after a failed push
cutworld cutchg2
mkdir -p "$O/hooks"; printf '#!/bin/sh\nwhile read -r old new ref; do [ "$ref" != refs/heads/gh-pages ] || { echo "the site branch is refused here" >&2; exit 1; }; done\nexit 0\n' > "$O/hooks/pre-receive"; chmod +x "$O/hooks/pre-receive"
$REL finish 0.6.0 --plan "$CT" >/dev/null 2>&1; rm -f "$O/hooks/pre-receive"
[ "$(cutstate)" = "start:done push:done finish:done site:pending" ] || no "(setup) the site step of cutchg2 is not pending: $(cutstate)"
GK=$(git -C "$R" rev-parse gh-pages)
setans '.site.branch = "docs-site" | .repo.long_lived += ["docs-site"] | .repo.detached += ["docs-site"]'; git -C "$R" branch docs-site "$G0"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && [ "$(git -C "$R" rev-parse docs-site)" = "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && ok "site.branch changed after the plan: the retry of the site step under the cut is refused, nothing is built on the other branch or pushed" || no "site retry after site.branch changed: rc=$rc $out; $(cutstate)"
setans '.site.branch = "gh-pages"'
git -C "$R" remote set-url origin "$T/cutchg-other.git"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && [ "$(cutstate)" = "start:done push:done finish:done site:pending" ] \
  && ok "origin pointing elsewhere after the plan: the retry of the site step is refused too" || no "site retry after origin changed: rc=$rc $out; $(cutstate)"
git -C "$R" remote set-url origin "$O"
out=$($REL site 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] \
  && ok "with the answers and origin back the retry pushes the site and the cut is complete" || no "site retry with the answers back: rc=$rc $out; $(cutstate)"
# the cut binds the push addresses exactly too: origin moved from the bare repository NAME-origin.git to NAME-origin (one spelling for the ref journal) after the approval refuses
# finish before anything moves; a record that keeps only site_origin (the address without .git) does not cover the site push, and finish under it says why
cutworld cutgit
git init -q --bare "$T/cutgit-origin"; git -C "$R" push -q "$T/cutgit-origin" master develop gh-pages release/0.6.0
git -C "$R" remote set-url origin "$T/cutgit-origin"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && grep -q "the cut approved the push of gh-pages to origin at '$O', and a push to origin goes to '$T/cutgit-origin' now" <<<"$out" && [ -z "$(git -C "$R" tag -l 0.6.0)" ] \
  && ! git -C "$T/cutgit-origin" rev-parse -q --verify refs/tags/0.6.0 >/dev/null && [ "$(git -C "$T/cutgit-origin" rev-parse gh-pages)" = "$G0" ] && [ "$(cutstate)" = "start:done push:done finish:pending site:pending" ] \
  && ok "origin moved from NAME.git to NAME after the cut's approval: finish under the cut is refused before anything is merged, tagged or pushed" || no "cut, .git swapped: rc=$rc $out; $(cutstate)"
git -C "$R" remote set-url origin "$O"
CR=$T/s/release/$QARGI_PROJECT-0.6.0.cut.json
jq --arg o "${O%.git}" 'del(.site_dest) | .site_origin = $o' "$CR" > "$T/x.json" && mv "$T/x.json" "$CR"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "cut-not-covering" <<<"$out" && grep -q "the record of the cut keeps origin's address only as the ref journal spells it (site_origin ${O%.git}: no .git, credentials or trailing /)" <<<"$out" \
  && [ -z "$(git -C "$R" tag -l 0.6.0)" ] && ! ohas refs/tags/0.6.0 && [ "$(cutstate)" = "start:done push:done finish:pending site:pending" ] \
  && ok "a cut record with site_origin and no site_dest does not cover the site push: finish under it is refused before anything moves, and says why" || no "record without site_dest: rc=$rc $out; $(cutstate)"

# a cut without a site step has no site line (push-dest is there: the cut pushes)
mkcut cutnosite; setans '.site.enabled = false'
CPLAN=$($REL plan 0.6.0 --date 2026-04-01 2>&1); CT=$(tok <<<"$CPLAN")
CB=$(jq -r '[.lines[].label] | unique | sort | join(" ")' <<<"$($DA plan show "$CT" --json)")
[ "$CB" = "allow-empty base branch date fix-paths head keep kind master project pull-request push-dest second start-plan steps version" ] && ok "the plan of a cut without a site step has no site line" || no "cut plan labels without a site: $CB"

# a finish cut off after its push resumes under the cut token and does the site step once
cutworld cutoff
out=$(PATH=$T/shim:$PATH PUSH_LIE=1 $REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc != 0 ] && [ -f "$T/s/finish-intent/$QARGI_PROJECT-release-0.6.0.json" ] && ohas refs/tags/0.6.0 && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(cutstate)" = "start:done push:done finish:pending site:pending" ] \
  && ok "a finish cut off after its push leaves its record; the site step has not run" || no "cut-off finish: rc=$rc $out"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
GK=$(git -C "$R" rev-parse gh-pages)
[ $rc = 0 ] && grep -q "was cut off" <<<"$out" && grep -q "then the site step of the cut $CT: build the site of 0.6.0 on gh-pages and push gh-pages to origin" <<<"$out" && [ ! -e "$T/s/finish-intent/$QARGI_PROJECT-release-0.6.0.json" ] \
  && [ "$GK" != "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$GK" ] && [ "$(cutstate)" = "start:done push:done finish:done site:done" ] \
  && ok "the resumed finish completes the release and then does the site step: built and pushed" || no "resumed finish: rc=$rc $out; $(cutstate)"
[ "$(git -C "$R" log --format=%s gh-pages | grep -c '^Site: built from release 0.6.0$')" = 1 ] && [ "$(grep '"verb":"release:site"' "$T/s/audit.log" | grep -c '"detail":"sitecut ')" = 1 ] && ok "the site step was done once" || no "site twice: $(grep release:site "$T/s/audit.log")"

# site.enabled false: the cut has no site step and finish does exactly what it did
mkcut cutoff2; jq '.site.enabled = false' "$T/c/projects/$QARGI_PROJECT.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/$QARGI_PROJECT.json"; cutrun
! grep -q "^4\. site" <<<"$CPLAN" && ok "with site.enabled false the plan of the cut has no site step" || no "plan with the site off: $CPLAN"
out=$($REL finish 0.6.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 0 ] && ohas refs/tags/0.6.0 && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && ! grep -qi "gh-pages\|release site" <<<"$out" && [ "$(cutstate)" = "start:done push:done finish:done" ] \
  && ok "with site.enabled false finish does what it did: the release is pushed, the site branch is not touched, no site line" || no "finish with the site off: rc=$rc $out; $(cutstate)"
world_restore hand; unset PR_TEST_FILE; export QARGI_PROJECT=sitepub

# --- a project of its own: no lib/ in its tree (so no generator and no lib/commands.py), site.json with "reference": false. The verb runs the
# installed generator on the tag's tree, so the site builds and is committed all the same.
N=$T/neutralpub; git init -q -b master "$N"
cp "$ROOT"/tests/fixtures/site/neutral/source/* "$N/"
[ ! -e "$N/lib" ] || no "the scratch project has a lib/"
git -C "$N" add -A && git -C "$N" commit -q -m one && git -C "$N" tag -a 0.3.0 -m 0.3.0 && git -C "$N" branch develop
git -C "$N" checkout -q --orphan gh-pages && git -C "$N" rm -rq --cached . && git -C "$N" clean -fdxq
mkdir -p "$N/site"; cp -r "$ROOT/tests/fixtures/site/neutral/pages" "$ROOT/tests/fixtures/site/neutral/site.json" "$N/site/"
echo "hand pages and site configuration" > "$N/README.md"
git -C "$N" add -A && git -C "$N" commit -q -m "Site: the hand pages"
git -C "$N" checkout -q -f -b scratch develop
Q0=$(git -C "$N" rev-parse gh-pages)
jq -n --arg p "$N" '{schema:1, project:"neutralpub", methodology:"gitflow", test_command:"true", site:{enabled:true},
  repo:{url:"https://github.com/acme/neutralpub", path:$p, long_lived:["master","develop","gh-pages"], detached:["gh-pages"]}}' > "$T/c/projects/neutralpub.json"
python3 -I "$ROOT/lib/release_site.py" problems "$T/c/projects/neutralpub.json" >/dev/null && ok "the site answers of a project with no generator in its tree are valid" || no "neutralpub site answers"
out=$(QARGI_PROJECT=neutralpub $REL site 0.3.0 2>&1); rc=$?; t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "^build the documentation site of neutralpub 0.3.0: the tree of tag 0.3.0" <<<"$out" && grep -q "^  | build: 0 error(s)" <<<"$out" \
  && ok "no lib/commands.py and reference false: the plan builds the site of the tag" || no "neutral plan: rc=$rc $out"
[ "$(git -C "$N" rev-parse gh-pages)" = "$Q0" ] && ok "the plan changes nothing" || no "neutral plan moved gh-pages"
out=$(QARGI_PROJECT=neutralpub $REL site 0.3.0 --plan "$t" --approved "yes, commit the site" 2>&1); rc=$?
Q1=$(git -C "$N" rev-parse gh-pages)
[ $rc = 0 ] && [ "$Q1" != "$Q0" ] && [ "$(git -C "$N" rev-parse "$Q1^")" = "$Q0" ] && [ "$(git -C "$N" log -1 --format=%s gh-pages)" = "Site: built from release 0.3.0" ] \
  && ok "applied: one commit on gh-pages, Site: built from release 0.3.0" || no "neutral apply: rc=$rc $out"
[ "$(git -C "$N" diff --name-only "$Q0" "$Q1")" = "site/site.json" ] && [ "$(git -C "$N" show gh-pages:site/site.json | jq -r '[.release, .name, .reference] | join(" ")')" = "0.3.0 demo false" ] \
  && ok "the commit records release 0.3.0 in site.json and keeps its name and reference" || no "neutral commit: $(git -C "$N" diff --name-only "$Q0" "$Q1")"
git -C "$N" ls-tree -r --name-only master | grep -q '^lib/' && no "the tree of the tag has a lib/" || ok "the tree of the tag has no lib/: the generator was the installed one"
out=$(QARGI_PROJECT=neutralpub $REL site 0.3.0 2>&1)
grep -q "already the build of 0.3.0: nothing to commit" <<<"$out" && ok "a second run finds nothing to commit" || no "neutral rerun: $out"
# the same project with "reference" true has no lib/commands.py to read: the build refuses and nothing changes
git -C "$N" show gh-pages:site/site.json | jq '.reference=true' > "$T/site-ref.json"
git -C "$N" checkout -q gh-pages && cp "$T/site-ref.json" "$N/site/site.json" && git -C "$N" commit -q -am "Site: reference on" && git -C "$N" checkout -q scratch
Q2=$(git -C "$N" rev-parse gh-pages)
out=$(QARGI_PROJECT=neutralpub $REL site 0.3.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "did not build; nothing was changed" <<<"$out" && grep -q "has no lib/commands.py" <<<"$out" && [ "$(git -C "$N" rev-parse gh-pages)" = "$Q2" ] \
  && ok "with reference true and no lib/commands.py the build refuses and changes nothing" || no "neutral reference true: rc=$rc $out"

cd "$ROOT" || exit 1
shellcheck -x -S warning tests/test_release_site.sh lib/release.sh >/dev/null 2>&1 && ok "shellcheck clean" || no "shellcheck"
rm -rf "$T"; exit $fail

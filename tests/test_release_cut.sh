#!/usr/bin/env bash
# The ceremony of a release cut: the lock of a finishing verb tells the truth about flock; the bookkeeping file of a merge a finish parked is
# removed when the release is started again; a hotfix is not refused by a preflight that needs content only the hotfix brings; `release plan`
# makes one plan and one approval for the whole cut, bound to the lead that approved it. Offline: a bare repository is the origin, gh is a fake.
# Run: tests/test_release_cut.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
trap 'rm -rf "$T" "$HERMETIC"' EXIT
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/bin"
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, approving the cut would be refused as a member's
REL="$DA release"
# rstart ARGS: release start through its plan (a token) and the approval; a refusal of the plan is printed and fails
rstart() { local p t; p=$($REL start "$@" 2>&1); t=$(tok <<<"$p"); [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }; $REL start "$@" --plan "$t" --approved go; }
mk() { # NAME [with-origin]: a repository with master and develop, a version file and a changelog; the project's answers; the suite recorded as passed
  R=$T/$1; export QARGI_PROJECT=$1
  jq -n --arg p "$R" --arg n "$1" '{schema:1, project:$n, methodology:"gitflow", repo:{url:"https://github.com/acme/x", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/$1.json"
  if [ ! -d "$T/.mk" ]; then mkfirst "$1"; else mkcopy "$1"; fi
  if [ -n "${2:-}" ]; then O=$T/$1-origin.git; cp -a "$T/.mk/origin.git" "$O"; git -C "$R" remote add origin "$O"; git -C "$R" fetch -q origin; fi
}
# The first one is made, and its suite recorded by release verify; the repository, its origin, the record of the run (which names the commit and the tree, not the project)
# and its line in the history (which names the project) are the template of the others: the same commits, so the same record.
mkfirst() {
  git init -q -b master "$R"; echo 0.1.0 > "$R/VERSION"
  printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a thing\n' > "$R/CHANGELOG.md"
  git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
  git -C "$R" checkout -q -b parked
  $REL verify 0.2.0 >/dev/null 2>&1
  mkdir "$T/.mk"; git init -q --bare "$T/.mk/origin.git"; git -C "$R" push -q "$T/.mk/origin.git" master develop
  cp -a "$R" "$T/.mk/repo" && cp -a "$T/s/releases/$1-develop.json" "$T/.mk/record" && cp -a "$T/s/history/$1.jsonl" "$T/.mk/history" || no "(setup) the template of the repositories"
}
mkcopy() {
  cp -a "$T/.mk/repo" "$R" && cp -a "$T/.mk/record" "$T/s/releases/$1-develop.json" \
    && jq -c --arg n "$1" '.project = $n' "$T/.mk/history" > "$T/s/history/$1.jsonl" || no "(setup) the copy of the repository for $1"
}

# --- pid_lock: a flock that fails is reported, not ignored
mk lock
printf '#!/bin/sh\nexit 1\n' > "$T/bin/flock"; chmod +x "$T/bin/flock"
out=$(PATH=$T/bin:$PATH $REL finish 0.2.0 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "could not take the lock .*flock on .* failed" <<<"$out" && ok "a flock that fails ends the verb: it says so, and nothing was changed" || no "failing flock: rc=$rc $out"
rm -rf "$T/farm"; mkdir "$T/farm"; for f in /usr/bin/*; do [ "${f##*/}" = flock ] || ln -s "$f" "$T/farm/${f##*/}"; done
out=$(PATH=$HERMETIC/bin:$T/farm $REL finish 0.2.0 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "flock command (util-linux) is not installed" <<<"$out" && ok "no flock command: the verb says it is not installed" || no "missing flock: rc=$rc $out"
out=$($REL finish 0.2.0 2>&1); grep -q "could not take the lock" <<<"$out" && no "an ordinary finish was refused by the lock: $out" || ok "with flock the lock is taken as before (the verb goes on to its own checks)"
# the intent record and the ref journal take the same kind of lock: the functions of lib/gitflow.sh, run as they are
LIBD=${DA%/bin/qargi}/lib
{ sed -n '/^intent_file()/,/^intent_unlock()/p' "$LIBD/gitflow.sh"; sed -n '/^journal_line()/,/^}/p' "$LIBD/gitflow.sh"
  sed -n '/^git_common()/,/^}/p' "$LIBD/lib.sh"
  sed -n '/^lock_check()/,/^}/p; /^lock_held()/p; /^lock_ok()/,/^}/p; /^lock_open()/,/^}/p; /^lock_open9()/p' "$LIBD/lib.sh"; } > "$T/lockfns.sh"   # the opening of a lock, which those functions call
export LOCK_REPO=$R
cat > "$T/lockrun.sh" <<'S'
set -u
die() { echo "die: $*"; exit 1; }
fail() { echo "fail: $*" >&2; exit 1; }   # on standard error as lib/lib.sh's (pid_lock keeps the standard output of its subshell)
now() { echo 2026-01-01T00:00:00Z; }
dry_stop() { :; }   # lib/lib.sh's: the helpers under test stop in a dry run, which is not this case
DA_STATE=$1; PROJ=app; . "$2"
case $3 in
  intent) intent_write k '{"a":1}';;
  pidlock) pid_lock "$1/finish-intent/app-k.json.run" "finish of k"; echo "locked=$INTENT_LOCK";;
  journal) journal_line "$LOCK_REPO" refs/heads/x "" abc123 test:verb "";;
  journal-rc) journal_line "$LOCK_REPO" refs/heads/x "" abc123 test:verb ""; echo "plain=$?"; journal_line "$LOCK_REPO" refs/heads/x "" abc123 test:verb "" "" strict; echo "strict=$?"; JOURNAL_STRICT=1 journal_line "$LOCK_REPO" refs/heads/x "" abc123 test:verb ""; echo "env=$?";;
esac
S
for how in intent journal; do
  rm -rf "$T/ls"; mkdir -p "$T/ls"
  out=$(PATH=$T/bin:$PATH bash "$T/lockrun.sh" "$T/ls" "$T/lockfns.sh" $how 2>&1); rc=$?
  if [ $how = intent ]; then
    [ "$rc" = 1 ] && grep -q "die: could not take the lock for the intent record .*flock on .* failed.*nothing was changed" <<<"$out" && [ ! -e "$T/ls/finish-intent/app-k.json" ] && ok "intent_write: a flock that fails ends the verb, says so, and writes no record" || no "intent_write failing flock: rc=$rc $out"
  else
    grep -q "warning: the ref journal could not be written for refs/heads/x (test:verb): flock on .* failed" <<<"$out" && ok "the ref journal: a flock that fails is a warning that names the flock" || no "journal failing flock: rc=$rc $out"
  fi
  out=$(PATH=$HERMETIC/bin:$T/farm bash "$T/lockrun.sh" "$T/ls" "$T/lockfns.sh" $how 2>&1); rc=$?
  if [ $how = intent ]; then
    [ "$rc" = 1 ] && grep -q "die: could not take the lock for the intent record .*flock command (util-linux) is not installed" <<<"$out" && [ ! -e "$T/ls/finish-intent/app-k.json" ] && ok "intent_write: no flock command, the verb says it is not installed" || no "intent_write missing flock: rc=$rc $out"
  else
    grep -q "warning: the ref journal could not be written for refs/heads/x (test:verb): the flock command (util-linux) is not installed" <<<"$out" && ok "the ref journal: no flock command, the warning says it is not installed" || no "journal missing flock: rc=$rc $out"
  fi
  out=$(bash "$T/lockrun.sh" "$T/ls" "$T/lockfns.sh" $how 2>&1); rc=$?
  if [ $how = intent ]; then [ "$rc" = 0 ] && [ "$(cat "$T/ls/finish-intent/app-k.json")" = '{"a":1}' ] && ok "intent_write with flock writes the record as before" || no "intent_write: rc=$rc $out"
  else [ "$rc" = 0 ] && [ -z "$out" ] && [ "$(jq -r .ref "$T/ls/ref-journal.jsonl")" = refs/heads/x ] && ok "the ref journal with flock writes its line as before" || no "journal: rc=$rc $out"; fi
done
# the status of journal_line: 0 for every caller whatever happens (best effort), and the append's own result for a caller that passes the word strict (release site); a JOURNAL_STRICT in the environment changes nothing
rm -rf "$T/ls"; mkdir -p "$T/ls"
out=$(PATH=$T/bin:$PATH bash "$T/lockrun.sh" "$T/ls" "$T/lockfns.sh" journal-rc 2>&1)
grep -qx "plain=0" <<<"$out" && grep -qx "strict=1" <<<"$out" && grep -qx "env=0" <<<"$out" && ok "journal_line with a flock that fails returns 0, and 1 for a caller that passes strict (a JOURNAL_STRICT in the environment makes no caller strict)" || no "journal_line status with a failing flock: $out"
rm -rf "$T/ls"; mkdir -p "$T/ls"
out=$(bash "$T/lockrun.sh" "$T/ls" "$T/lockfns.sh" journal-rc 2>&1)
grep -qx "plain=0" <<<"$out" && grep -qx "strict=0" <<<"$out" && [ "$(wc -l < "$T/ls/ref-journal.jsonl")" = 3 ] && ok "journal_line that writes returns 0 in both modes" || no "journal_line status with flock: $out"
# their locks are opened for appending and checked: a lock that is a hard link of another file is refused, and that file keeps its bytes
for how in intent journal pidlock; do
  rm -rf "$T/ls"; mkdir -p "$T/ls/finish-intent"; echo keep > "$T/ls/other"
  case $how in intent) lk=$T/ls/finish-intent/app-k.json.lock;; journal) lk=$T/ls/ref-journal.jsonl.lock;; pidlock) lk=$T/ls/finish-intent/.pidlock;; esac
  ln -f "$T/ls/other" "$lk"
  out=$(bash "$T/lockrun.sh" "$T/ls" "$T/lockfns.sh" $how 2>&1); rc=$?
  { grep -q "fail: the lock $lk is not a regular file of this user with one name" <<<"$out" && [ "$(cat "$T/ls/other")" = keep ] \
    && [ ! -e "$T/ls/finish-intent/app-k.json" ] && [ ! -e "$T/ls/ref-journal.jsonl" ] && [ ! -e "$T/ls/finish-intent/app-k.json.run" ] \
    && case $how in journal) [ $rc = 0 ] && grep -q "warning: the ref journal could not be written" <<<"$out";; *) [ $rc = 1 ];; esac; } \
    && ok "$how: a lock that is a hard link of another file is refused, that file is not truncated and nothing is written" || no "$how hard-linked lock: rc=$rc $out; other: $(cat "$T/ls/other")"
done
rm -rf "$T/ls"; mkdir -p "$T/ls/finish-intent"
out=$(bash "$T/lockrun.sh" "$T/ls" "$T/lockfns.sh" pidlock 2>&1); rc=$?
[ $rc = 0 ] && grep -qx "locked=$T/ls/finish-intent/app-k.json.run" <<<"$out" && ok "pid_lock with an ordinary lock takes the lock directory as before" || no "pid_lock: rc=$rc $out"

# --- the bookkeeping file of a merge a finish parked belongs to the release that was given up: starting the version again removes it
mk stale
CF=$T/s/conflicts; mkdir -p "$CF"
for f in release-0.2.0-into-develop.master release-0.2.0-into-develop.done release-0.2.0-into-master.done release-0.3.0-into-develop.master hotfix-0.2.0-into-develop.master; do echo "x y z" > "$CF/stale-$f"; done
out=$($REL start 0.2.0 2>&1); [ -e "$CF/stale-release-0.2.0-into-develop.master" ] && ok "a plan alone removes nothing" || no "the plan removed the bookkeeping file: $out"
rstart 0.2.0 --date 2026-03-04 >/dev/null 2>&1 || no "stale: start failed: $(rstart 0.2.0 2>&1)"
left=$(ls "$CF" | sort | paste -sd' ')
[ "$left" = "stale-hotfix-0.2.0-into-develop.master stale-release-0.3.0-into-develop.master" ] && ok "start removes the .master and .done files of the release it starts, and no other" || no "left in conflicts: $left"

# --- a hotfix is not refused by a release.preflight that needs content only the hotfix brings: start does not run it for a hotfix (the plan says
# so and when it runs), push runs it in a copy of the branch, before anything is pushed
cp "${DA%/bin/qargi}/tests/fixtures/release/gh" "$T/gh"; chmod +x "$T/gh"; export QARGI_GH=$T/gh
mk hot with-origin
jq '.release = {preflight: ["test", "-f", "FIXED"]}' "$T/c/projects/hot.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/hot.json"
out=$($REL start 0.1.1 --hotfix 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "preflight (release.preflight): not run now: master does not have the content this hotfix brings. It runs in a copy of hotfix/0.1.1 when you push" <<<"$out" && ok "hotfix start: the plan says the preflight is not run now, and where and when it runs" || no "hotfix plan: rc=$rc $out"
out=$(rstart 0.1.1 --hotfix 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/heads/hotfix/0.1.1 >/dev/null && ok "hotfix start: a preflight that needs the fix does not refuse the start" || no "hotfix start refused: rc=$rc $out"
out=$($REL start 0.1.2 2>&1); grep -q "release.preflight failed" <<<"$out" && ok "a release (not a hotfix) is still refused at start by a failing preflight" || no "release start with a failing preflight: $out"
t=$($REL push 0.1.1 --hotfix | tok); out=$($REL push 0.1.1 --hotfix --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "release.preflight failed" <<<"$out" && [ -z "$(git -C "$R" ls-remote origin refs/heads/hotfix/0.1.1)" ] && ok "push before the fix: the preflight refuses it and nothing is pushed" || no "push before the fix: rc=$rc $out"
w=$($REL fix 0.1.1 --hotfix | sed -n 's/^worktree: //p'); echo fixed > "$w/FIXED"; git -C "$w" add FIXED && git -C "$w" commit -q -m "the fix"
t=$($REL push 0.1.1 --hotfix | tok); out=$($REL push 0.1.1 --hotfix --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(git -C "$R" ls-remote origin refs/heads/hotfix/0.1.1)" ] && ok "push after the fix: the preflight passes in the copy of the branch and the branch is pushed" || no "push after the fix: rc=$rc $out"

# --- release.hotfix_preflight: what push runs for a hotfix instead of release.preflight (a release keeps release.preflight; start runs neither for a hotfix)
mk hot2 with-origin
jq '.release = {preflight: ["false"], hotfix_preflight: ["test", "-f", "FIXED"]}' "$T/c/projects/hot2.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/hot2.json"
out=$($REL start 0.1.1 --hotfix 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "preflight (release.hotfix_preflight): not run now: master does not have the content this hotfix brings. It runs in a copy of hotfix/0.1.1 when you push, before anything is pushed (a non-zero exit refuses the push): test -f FIXED" <<<"$out" \
  && ok "hotfix start: the plan names release.hotfix_preflight, not release.preflight, as the check that runs at push" || no "hotfix_preflight plan: rc=$rc $out"
out=$(rstart 0.1.1 --hotfix 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/heads/hotfix/0.1.1 >/dev/null && ok "hotfix start runs neither preflight (release.preflight would refuse it)" || no "hotfix_preflight start: rc=$rc $out"
out=$($REL push 0.1.1 --hotfix 2>&1); t=$(tok <<<"$out")
grep -q "^preflight (release.hotfix_preflight, run in a copy of hotfix/0.1.1 before the push): test -f FIXED" <<<"$out" && ok "the push plan of a hotfix lists release.hotfix_preflight" || no "hotfix push plan: $out"
out=$($REL push 0.1.1 --hotfix --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "release.hotfix_preflight failed (exit 1): test -f FIXED" <<<"$out" && [ -z "$(git -C "$R" ls-remote origin refs/heads/hotfix/0.1.1)" ] && ok "push of a hotfix before the fix: release.hotfix_preflight refuses it, nothing is pushed" || no "hotfix push before the fix: rc=$rc $out"
w=$($REL fix 0.1.1 --hotfix | sed -n 's/^worktree: //p'); echo fixed > "$w/FIXED"; git -C "$w" add FIXED && git -C "$w" commit -q -m "the fix"
t=$($REL push 0.1.1 --hotfix | tok); out=$($REL push 0.1.1 --hotfix --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(git -C "$R" ls-remote origin refs/heads/hotfix/0.1.1)" ] && ok "after the fix release.hotfix_preflight passes (release.preflight, which always fails here, is not run) and the branch is pushed" || no "hotfix push after the fix: rc=$rc $out"
out=$($REL start 0.1.2 2>&1); grep -q "release.preflight failed" <<<"$out" && ok "a release (not a hotfix) still runs release.preflight, not release.hotfix_preflight" || no "release start with hotfix_preflight set: $out"

# --- the cut: one plan and one approval for start, push, finish and site (publish has its own plan)
cutstate() { jq -r '[.steps[] as $s | $s + ":" + (if .done[$s] then "done" else "pending" end)] | join(" ")' "$T/s/release/$QARGI_PROJECT-0.2.0.cut.json"; }
mk cut with-origin
: > "$T/gh.log"
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out")
[ -n "$ct" ] && grep -q "^1. start: create release/0.2.0 from develop" <<<"$out" && grep -q "^2. push: push release/0.2.0 to origin" <<<"$out" && grep -q "^3. finish: merge release/0.2.0 into master" <<<"$out" \
  && grep -q "THIS IS THE PUSH AND TAG GATE" <<<"$out" && grep -q "^publish is not in this cut: .*has its own plan after finish" <<<"$out" && ! grep -q "^[0-9]*\. publish" <<<"$out" && ok "plan: one plan lists every step with what moves, and one token; publish is named as outside the cut" || no "cut plan: $out"
[ ! -e "$T/s/release/cut-0.2.0.cut.json" ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "plan: a plan alone records and changes nothing" || no "the plan changed something"
out=$($REL start 0.2.0 --date 2026-03-04 --plan "$ct" 2>&1); ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "a token of the cut with no approval recorded is no approval: start only prints its plan" || no "start applied without an approval: $out"
out=$($REL plan 0.2.0 --date 2026-03-04 --plan wrongtoken --approved "ship it" 2>&1); rc=$?
[ "$rc" != 0 ] && [ ! -e "$T/s/release/cut-0.2.0.cut.json" ] && ok "approving the cut with another token is refused" || no "wrong token approved: rc=$rc $out"
out=$($REL plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "ship it" 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(cutstate)" = "start:pending push:pending finish:pending" ] && [ "$(jq -r '.approval.words' "$T/s/release/cut-0.2.0.cut.json")" = "ship it" ] && grep -q "next in the cut $ct: qargi release start 0.2.0 --plan $ct" <<<"$out" \
  && grep -c '"verb":"release:cut"' "$T/s/audit.log" | grep -qx 1 && ok "approving records the words once, the steps and an audit line, and names the next step" || no "approval: rc=$rc $out; $(cat "$T/s/release/cut-0.2.0.cut.json" 2>&1)"
out=$($REL start 0.2.0 --date 2026-03-04 --plan "$ct" --approved again 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "whose approval is recorded" <<<"$out" && ok "a step under the cut takes no words of its own" || no "start with --approved under the cut: rc=$rc $out"
mkdir -p "$T/memberrun"; : > "$T/memberrun/ability"; : > "$T/memberrun/refs.before"   # what qargi local prepare leaves in a member's run directory
out=$(cd "$T/memberrun" && $REL start 0.2.0 --date 2026-03-04 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 2 ] && grep -q "running a step under the cut of a release .* is not available in a member run" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && [ "$(cutstate)" = "start:pending push:pending finish:pending" ] \
  && ok "a step under the cut is refused in a member run (the recorded words are the owner's): exit 2, nothing created, nothing recorded" || no "start under the cut in a member run: rc=$rc $out"
out=$(QARGI_NESTED=1 $REL start 0.2.0 --date 2026-03-04 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 2 ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "a step under the cut is refused in a nested call too" || no "start under the cut, nested: rc=$rc $out"
out=$($REL start 0.2.0 --date 2026-03-04 --plan wrongtoken 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "a cut of 0.2.0 is recorded and wrongtoken is not its token" <<<"$out" && ! grep -q "^plan token:" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null \
  && ok "a --plan that is not the recorded cut's token (and no --approved) dies and names that a cut is recorded, and prints no plan" || no "start with a wrong token: rc=$rc $out"
out=$($REL push 0.2.0 --plan wrongtoken 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "is recorded and wrongtoken is not its token" <<<"$out" && ok "the same for push" || no "push with a wrong token: rc=$rc $out"
out=$($REL start 0.2.0 --date 2026-04-05 --plan "$ct" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "does not cover start" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && grep -q '^qargi-refusal/1 {"code":"cut-not-covering","exit":1,"verb":"release start"' <<<"$out" && ok "start under the cut with another date: refused before anything is created, with the code cut-not-covering on the first line" || no "start with another date: rc=$rc $out"
out=$($REL start 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && [ "$(git -C "$R" show release/0.2.0:CHANGELOG.md | grep -c '^## \[0.2.0\] - 2026-03-04')" = 1 ] && [ "$(cutstate)" = "start:done push:pending finish:pending" ] \
  && grep -q "next in the cut $ct: qargi release push 0.2.0 --plan $ct" <<<"$out" && grep '"verb":"release:start"' "$T/s/audit.log" | grep -q '"approved":"ship it"' \
  && ok "start --plan alone runs the step: the date is the cut's, the audit line carries the recorded words, the cut shows the step done" || no "start under the cut: rc=$rc $out; $(cutstate)"
out=$($REL finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "the step push of the cut is not done yet" <<<"$out" && grep -q '^qargi-refusal/1 {"code":"cut-not-covering","exit":1,"verb":"release finish"' <<<"$out" && grep -q "refused \[cut-not-covering\]" <<<"$out" && ok "finish before push: refused with cut-not-covering, naming the step" || no "finish before push: rc=$rc $out"
out=$($REL push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(git -C "$R" ls-remote origin refs/heads/release/0.2.0)" ] && grep -q "pr create" "$T/gh.log" && [ "$(cutstate)" = "start:done push:done finish:pending" ] && ok "push --plan alone pushes the branch and opens the pull request" || no "push under the cut: rc=$rc $out"
out=$($REL finish 0.2.0 --plan "$ct" --keep 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "planned without --keep" <<<"$out" && ok "finish --keep under a cut planned without it is refused" || no "finish --keep: rc=$rc $out"
out=$($REL finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ -n "$(git -C "$R" ls-remote origin refs/tags/0.2.0)" ] && [ "$(cutstate)" = "start:done push:done finish:done" ] \
  && grep '"verb":"release:finish"' "$T/s/audit.log" | grep -q '"approved":"ship it"' && ok "finish --plan alone merges, tags and pushes; the recorded words are on its audit line" || no "finish under the cut: rc=$rc $out"
out=$($REL status 0.2.0 2>&1); grep -q "^  finish: done" <<<"$out" && ! grep -q "^  publish:" <<<"$out" && ok "status shows where the cut is, and publish is not one of its steps" || no "status: $out"
n=$(wc -l < "$T/gh.log")
out=$($REL publish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut $ct of 0.2.0 does not cover publish: run publish with its own plan" <<<"$out" && [ "$(wc -l < "$T/gh.log")" = "$n" ] && ok "publish with the token of the cut is refused, and nothing is published" || no "publish under the cut: rc=$rc $out"
out=$($REL publish 0.2.0 --plan "$ct" --approved "again" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "does not cover publish" <<<"$out" && [ "$(wc -l < "$T/gh.log")" = "$n" ] && ok "publish is refused the cut token with --approved too" || no "publish with the cut token and words: rc=$rc $out"
out=$($REL publish 0.2.0 --plan wrongtoken 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "is recorded and wrongtoken is not its token" <<<"$out" && ok "publish with another token and no words dies too" || no "publish with a wrong token: rc=$rc $out"
t=$($REL publish 0.2.0 | tok); out=$($REL publish 0.2.0 --plan "$t" --approved "publish it" 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "release create 0.2.0" "$T/gh.log" && [ "$(cutstate)" = "start:done push:done finish:done" ] && [ "$(jq -r '.done.publish // "none"' "$T/s/release/cut-0.2.0.cut.json")" = none ] \
  && grep '"verb":"release:publish"' "$T/s/audit.log" | grep -q '"approved":"publish it"' && ok "publish by its own plan and approval creates the GitHub release; the cut does not record it" || no "publish by its own plan: rc=$rc $out"
out=$($REL plan 0.2.0 2>&1); grep -q "is complete: every step is done (publish is not in the cut" <<<"$out" && ok "the cut is complete without publish, and says publish has its own plan" || no "complete: $out"
out=$($REL plan 0.2.0 2>&1); grep -q "is recorded already" <<<"$out" && grep -q "^  start: done" <<<"$out" && ok "plan on a recorded cut shows it and plans nothing new" || no "plan again: $out"

# the pushes of the cut take no tag along: with push.followTags set, an annotated tag on a commit of develop that origin lacks stays local through release push and finish;
# finish still pushes the tag of the release, which it names, and not a tag made on the release branch after its push
mk follow with-origin
git -C "$R" config push.followTags true; git -C "$R" tag -a local-mark -m "a tag only here" develop
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); ft=$(tok <<<"$out"); $REL plan 0.2.0 --date 2026-03-04 --plan "$ft" --approved "ship it" >/dev/null 2>&1
$REL start 0.2.0 --plan "$ft" >/dev/null 2>&1
out=$($REL push 0.2.0 --plan "$ft" 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(git -C "$O" rev-parse -q --verify refs/heads/release/0.2.0)" ] && [ -z "$(git -C "$O" tag -l local-mark)" ] \
  && ok "release push with push.followTags set pushes the branch and takes no tag along" || no "release push with followTags: rc=$rc tags on origin: $(git -C "$O" tag -l | paste -sd' ') $out"
git -C "$R" tag -a local-mark2 -m "a second tag only here" release/0.2.0   # made after the push: only the finish push could take it along
out=$($REL finish 0.2.0 --plan "$ft" 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(git -C "$O" rev-parse -q --verify refs/tags/0.2.0)" ] && [ -z "$(git -C "$O" tag -l 'local-mark*')" ] && [ "$(git -C "$O" rev-parse master)" = "$(git -C "$R" rev-parse master)" ] \
  && ok "finish with push.followTags set pushes master, develop and the release tag, and no other tag" || no "finish with followTags: rc=$rc tags on origin: $(git -C "$O" tag -l | paste -sd' ') $out"

# a fix committed after the cut left the branch: push and finish refuse the cut token; the fix goes by its own plan and the cut goes on from there
mk cut2 with-origin
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); $REL plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "go ahead" >/dev/null 2>&1
$REL start 0.2.0 --plan "$ct" >/dev/null 2>&1
w=$($REL fix 0.2.0 | sed -n 's/^worktree: //p'); echo fix > "$w/fix.txt"; git -C "$w" add fix.txt && git -C "$w" commit -q -m "a fix"
out=$($REL push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "does not cover push" <<<"$out" && grep -q "change a path the cut's plan did not name" <<<"$out" && grep -q '^qargi-refusal/1 {"code":"cut-fix-outside","exit":1,"verb":"release push"' <<<"$out" && [ -z "$(git -C "$R" ls-remote origin refs/heads/release/0.2.0)" ] && ok "a commit outside the cut's paths on the branch after start: push under the cut is refused with cut-fix-outside and nothing is pushed" || no "push after a fix: rc=$rc $out"
t=$($REL push 0.2.0 | tok); out=$($REL push 0.2.0 --plan "$t" --approved "pushing the fix" 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q '"push"' <(jq -c '.done | keys' "$T/s/release/cut2-0.2.0.cut.json") && [ "$(jq -r '.done.push.via' "$T/s/release/cut2-0.2.0.cut.json")" = own ] && ok "the push by its own plan is recorded in the cut as done by its own plan" || no "own push: rc=$rc $out"
git -C "$R" update-ref refs/heads/master "$(git -C "$R" commit-tree -p master -m moved 'master^{tree}')"
out=$($REL finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "does not cover finish" <<<"$out" && grep -q "master is at" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && grep -q '^qargi-refusal/1 {"code":"cut-branch-moved","exit":1,"verb":"release finish"' <<<"$out" && ok "master moved since the plan: finish under the cut is refused with cut-branch-moved, nothing is tagged" || no "finish after master moved: rc=$rc $out"

# right after a push GitHub can still report the pull request at its old head (the file pr.lag of the fixture). The push waits a short time for that one difference (sleep is a
# fake that notes its seconds). When the wait ends first, the push has failed, and the same command goes on from the head this cut pushed, and from no other head or number
mkdir -p "$T/naps"; printf '#!/bin/sh\necho "$1" >> "%s/naps.log"\n' "$T" > "$T/naps/sleep"; chmod +x "$T/naps/sleep"
lagpush() { : > "$T/naps.log"; out=$(PATH=$T/naps:$PATH $REL push 0.2.0 --plan "$ct" 2>&1); rc=$?; }
lagfix() { echo "- $1" >> "$w/CHANGELOG.md"; git -C "$w" commit -q -a -m "$1"; git -C "$R" rev-parse release/0.2.0; }
lagget() { jq -r "$1" "$T/s/release/lag-0.2.0.cut.json"; }
tip() { git -C "$O" rev-parse refs/heads/release/0.2.0; }
mk lag with-origin
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); $REL plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "go ahead" >/dev/null 2>&1
$REL start 0.2.0 --plan "$ct" >/dev/null 2>&1; $REL push 0.2.0 --plan "$ct" >/dev/null 2>&1; h0=$(tip)
w=$($REL fix 0.2.0 | sed -n 's/^worktree: //p')
h1=$(lagfix first); echo "$h0 2" > "$T/pr.lag"; lagpush
[ "$rc" = 0 ] && grep -q "updated PR #1" <<<"$out" && [ "$(paste -sd' ' "$T/naps.log")" = "1 2" ] && [ "$(lagget .done.push.head)" = "$h1" ] && [ "$(lagget '.sent // "none"')" = none ] \
  && ok "a push waits while GitHub still reports the old head, then confirms the new one" || no "short lag: rc=$rc $(cat "$T/naps.log") $out"
h2=$(lagfix second); echo "$h1 99" > "$T/pr.lag"; lagpush
[ "$rc" = 1 ] && grep -q '"code":"release-pr-identity".*"detail":"phase=after-push"' <<<"$out" && grep -q "still reports pull request #1 at ${h1:0:12}.*release push 0.2.0 --plan $ct" <<<"$out" && [ "$(tip)" = "$h2" ] \
  && awk '{ s += $1 } END { exit !(s > 0 && s <= 15) }' "$T/naps.log" && [ "$(lagget .done.push.head)" = "$h1" ] && ok "the wait is bounded: the push fails, says the branch was pushed and names the retry" || no "long lag: rc=$rc $(cat "$T/naps.log") $out"
lagpush
[ "$rc" = 1 ] && grep -q '"detail":"phase=before-push"' <<<"$out" && [ ! -s "$T/naps.log" ] && ok "a retry before GitHub has caught up is refused before the push, without a wait" || no "early retry: rc=$rc $out"
rm "$T/pr.lag"
out=$(PR_TEST_NUM=9 $REL push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '"code":"cut-not-covering"' <<<"$out" && [ "$(lagget .done.push.head)" = "$h1" ] && ok "a retry does not take another pull request at the pushed head" || no "retry, other number: rc=$rc $out"
lagpush
[ "$rc" = 0 ] && [ "$(lagget .done.push.head)" = "$h2" ] && [[ $(lagget .done.push.pr_scope) == *" $h2 #1" ]] && [ "$(lagget .done.push.via)" = cut ] && [ "$(lagget '.sent // "none"')" = none ] \
  && ok "a retry under the same cut goes on from the head this cut pushed" || no "retry: rc=$rc $out"
h3=$(lagfix third); echo "$h2 99" > "$T/pr.lag"; lagpush; rm "$T/pr.lag"
h4=$(lagfix fourth); git -C "$w" push -q origin release/0.2.0; lagpush
[ "$rc" = 1 ] && [ "$h3" != "$h4" ] && [ "$(lagget .sent.head)" = "$h3" ] && grep -q '"code":"cut-not-covering"' <<<"$out" && [ "$(lagget .done.push.head)" = "$h2" ] \
  && ok "a head on origin that this cut did not push is refused, though it pushed the one before" || no "foreign head: rc=$rc $out"

# a project on another forge: the cut's approval does not cover the push there, so the plan and every next step name a command that works, and the cut goes on from
# the push's own plan to a finish with the owner's words on the checks
mk forge with-origin
jq '.repo.url="https://forge.example.net/acme/x"' "$T/c/projects/forge.json" > "$T/ans" && mv "$T/ans" "$T/c/projects/forge.json"
fgdone() { jq -r '.done | keys | join(",")' "$T/s/release/forge-0.2.0.cut.json"; }
touch "$T/gh.log"; calls=$(wc -l < "$T/gh.log")
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out")
grep '^2\. push: ' <<<"$out" | grep -q "takes its own plan and approval (qargi release push 0.2.0).*open the pull request.*yourself" && ! grep '^2\. push: ' <<<"$out" | grep -q "goes on under this approval" \
  && grep -Fq 'qargi release finish 0.2.0 --ignore-checks "WORDS" --plan TOKEN' <<<"$out" && ok "another forge: the plan of the cut says that the push takes its own plan, and how finish goes on" || no "forge plan: $out"
$REL plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "go ahead" >/dev/null 2>&1
out=$($REL start 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^next: qargi release push 0.2.0 (with its own plan" <<<"$out" && ! grep -q "release push 0.2.0 --plan $ct" <<<"$out" && ok "another forge: start names the push without the cut's token" || no "forge start: rc=$rc $out"
out=$($REL push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"cut-not-covering","exit":1,"verb":"release push",.*"detail":"step=push"' <<<"$out" && [ -z "$(git -C "$R" ls-remote origin refs/heads/release/0.2.0)" ] && [ "$(fgdone)" = start ] \
  && ok "another forge: the cut's token does not push" || no "forge push under the cut: rc=$rc $out"
w=$($REL fix 0.2.0 | sed -n 's/^worktree: //p'); echo "- inside" >> "$w/CHANGELOG.md"; git -C "$w" commit -q -a -m "inside the cut"
out=$($REL push 0.2.0 2>&1); grep -q "change only the paths the cut's plan named, but" <<<"$out" && ! grep -q "goes on under the cut's approval" <<<"$out" \
  && ok "another forge: the plan of the push does not send a fix to the cut's token" || no "forge push plan with a fix: $out"
out=$($REL fix 0.2.0 --record 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^inside the cut: .*push takes its own plan (qargi release push 0.2.0)" <<<"$out" && ! grep -q -- "--plan $ct" <<<"$out" && ok "another forge: a recorded fix names the push's own plan too" || no "forge fix --record: rc=$rc $out"
t=$($REL push 0.2.0 | tok); out=$($REL push 0.2.0 --plan "$t" --approved "push it" 2>&1); rc=$?
next="qargi release finish 0.2.0 --ignore-checks \"WORDS\" --plan $ct"
[ "$rc" = 0 ] && [ "$(git -C "$O" rev-parse refs/heads/release/0.2.0)" = "$(git -C "$R" rev-parse release/0.2.0)" ] && grep -q "open the pull request into master yourself" <<<"$out" && grep -Fq "$next" <<<"$out" && [ "$(fgdone)" = fix,push,start ] \
  && ok "another forge: the push's own plan pushes the branch and names the finish that can work" || no "forge own push: rc=$rc $out"
out=$($REL status 0.2.0 2>&1); grep -Fq "$next" <<<"$out" && ! grep -q "cannot confirm the pull request" <<<"$out" && ok "another forge: status names the same finish" || no "forge status: $out"
git -C "$w" commit -q --allow-empty -m later; out=$($REL status 0.2.0 2>&1); git -C "$w" reset -q --hard HEAD~1
grep -q "^next: qargi release push 0.2.0 (with its own plan.*a branch-only push needs its own plan" <<<"$out" && ! grep -q -- "--plan $ct" <<<"$out" && ok "another forge: a later fix goes to the push's own plan again" || no "forge status, later fix: $out"
m0=$(git -C "$O" rev-parse master)
out=$($REL finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '"code":"release-pr-checks".*"detail":"phase=plan checks=unsupported"' <<<"$out" && grep -q "release verify 0.2.0" <<<"$out" && [ "$(git -C "$O" rev-parse master)" = "$m0" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "another forge: finish without words on the checks is refused" || no "forge finish without words: rc=$rc $out"
out=$($REL finish 0.2.0 --ignore-checks "reviewed on the forge" --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '"detail":"phase=plan checks=unsupported"' <<<"$out" && grep -q "run qargi release verify 0.2.0" <<<"$out" && [ "$(git -C "$O" rev-parse master)" = "$m0" ] \
  && ok "another forge: words without a local pass of the released head are refused" || no "forge finish without a local pass: rc=$rc $out"
$REL verify 0.2.0 >/dev/null 2>&1 || no "verify the release head of the other forge"
out=$($REL finish 0.2.0 --ignore-checks "reviewed on the forge" --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(git -C "$O" rev-parse -q --verify refs/tags/0.2.0)" ] && [ "$(fgdone)" = finish,fix,push,start ] && grep '"verb":"release:finish"' "$T/s/audit.log" | tail -1 | grep -q "reviewed on the forge" \
  && [ "$(wc -l < "$T/gh.log")" = "$calls" ] && ok "another forge: the command the cut named finishes the release, and GitHub was never asked" || no "forge finish: rc=$rc $out"

# a fix that is committed and not pushed: finish cannot go on, whatever plan it has, so status names the push that can: under the cut when it covers the fix, else its own
mk unpushed with-origin
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); $REL plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "go ahead" >/dev/null 2>&1
$REL start 0.2.0 --plan "$ct" >/dev/null 2>&1; $REL push 0.2.0 --plan "$ct" >/dev/null 2>&1; h0=$(tip)
w=$($REL fix 0.2.0 | sed -n 's/^worktree: //p'); h1=$(lagfix inside)
out=$($REL status 0.2.0 2>&1)
grep -q "^next in the cut $ct: qargi release push 0.2.0 --plan $ct (release/0.2.0 is at ${h1:0:7}, and the cut last pushed ${h0:0:7}" <<<"$out" && grep -q "^warning: .*push it (qargi release push 0.2.0) and wait for the checks" <<<"$out" \
  && ! grep -q "separate finish plan\|release finish 0.2.0 --plan" <<<"$out" && ok "status sends an unpushed fix that the cut covers to the push under the cut" || no "status, unpushed fix: $out"
out=$($REL finish 0.2.0 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '"code":"release-pr-identity".*"detail":"phase=plan"' <<<"$out" && grep "^  more: " <<<"$out" | grep -q "push it (qargi release push 0.2.0) and wait for the checks" && [ -z "$(tok <<<"$out")" ] \
  && ok "the finish plan is still refused, and says to push the fix" || no "finish, unpushed fix: rc=$rc $out"
out=$(PR_TEST_NUM=9 $REL status 0.2.0 2>&1)
grep -q "^next: qargi release push 0.2.0 (with its own plan" <<<"$out" && ! grep -q -- "--plan $ct" <<<"$out" && ok "with another pull request open, status does not offer the cut's token for the push" || no "status, unpushed fix, other PR: $out"
out=$(PR_TEST_BASE=develop $REL status 0.2.0 2>&1)
! grep -q -- "--plan $ct\|push it (" <<<"$out" && ok "a pull request with another base is not put down to an unpushed fix" || no "status, unpushed fix, other base: $out"
out=$($REL push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(tip)" = "$h1" ] && $REL status 0.2.0 2>&1 | grep -q "^next in the cut $ct: qargi release finish 0.2.0 --plan $ct" && ok "the command status named pushes the fix, and finish is next again" || no "push of the unpushed fix: rc=$rc $out"
echo x > "$w/fix.txt"; git -C "$w" add fix.txt; git -C "$w" commit -q -m outside
out=$($REL status 0.2.0 2>&1)
grep -q "^next: qargi release push 0.2.0 (with its own plan.*change a path the cut's plan did not name" <<<"$out" && ! grep -q -- "--plan $ct" <<<"$out" && ok "an unpushed fix outside the cut is sent to the push's own plan" || no "status, fix outside: $out"

# --- the approval of the cut is bound to the lead that recorded it (the marshal's identity: QARGI_LEAD, else user@host). Another lead is refused every
# step under it, before anything moves, and is told the remedy; a step by its own plan and approval is not bound. Defence in depth only: QARGI_LEAD is
# not authenticated.
asa() { QARGI_LEAD=lead-a $REL "$@"; }
asb() { QARGI_LEAD=lead-b $REL "$@"; }
# snap: the local refs, the work trees, the refs of origin, the cut records and the audit log, as one hash
snap() { { git -C "$R" for-each-ref; git -C "$R" worktree list --porcelain; git -C "$R" status --porcelain; [ -z "${O:-}" ] || git -C "$O" for-each-ref; cat "$T/s/release/"*.cut.json "$T/s/audit.log" 2>/dev/null; } | md5sum; }
other="was approved under another lead: nothing was changed. That lead runs"
remedy="or this lead asks the owner to approve the step with its own plan"
mk cutlead with-origin
out=$(asa plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1
[ "$(jq -r '.lead.id' "$T/s/release/cutlead-0.2.0.cut.json")" = lead-a ] && ok "approving the cut records the lead that approved it" || no "no lead in the cut record: $(cat "$T/s/release/cutlead-0.2.0.cut.json" 2>&1)"
before=$(snap); out=$(asb start 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut of 0.2.0 $other start under the cut, $remedy (qargi release start 0.2.0, then --plan and --approved)" <<<"$out" && ! grep -q "$ct" <<<"$out" && [ "$before" = "$(snap)" ] \
  && grep -q '^qargi-refusal/1 {"code":"cut-lead-changed","exit":1,"verb":"release start"' <<<"$out" && ok "another lead (QARGI_LEAD) is refused start under the cut with cut-lead-changed: the message names the remedy and not the token; no ref, record or audit line changed" || no "start by another lead: rc=$rc $out"
before=$(snap); out=$($REL start 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut of 0.2.0 $other start" <<<"$out" && [ "$before" = "$(snap)" ] && ok "no QARGI_LEAD (the anonymous identity) is another lead too: refused, nothing changed" || no "start, anonymous: rc=$rc $out"
before=$(snap); out=$(QARGI_LEAD='not an id' $REL start 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the lead identity cannot be determined (.*not valid.*), so start of 0.2.0 cannot run under the cut: nothing was changed" <<<"$out" && grep -q "$remedy" <<<"$out" && [ "$before" = "$(snap)" ] \
  && ok "an identity that cannot be determined is refused, nothing changed" || no "start with an invalid identity: rc=$rc $out"
out=$(asa start 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "the lead that approved the cut runs start under it" || no "start by the approving lead: rc=$rc $out"
before=$(snap); out=$(asb push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut of 0.2.0 $other push under the cut, $remedy (qargi release push 0.2.0, then --plan and --approved)" <<<"$out" && ! grep -q "$ct" <<<"$out" && [ "$before" = "$(snap)" ] \
  && [ -z "$(git -C "$R" ls-remote origin refs/heads/release/0.2.0)" ] && ok "another lead is refused push under the cut: nothing pushed, no ref, record or audit line changed" || no "push by another lead: rc=$rc $out"
out=$(asa push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(git -C "$R" ls-remote origin refs/heads/release/0.2.0)" ] && ok "the lead that approved the cut runs push under it" || no "push by the approving lead: rc=$rc $out"
before=$(snap); out=$(asb finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut of 0.2.0 $other finish under the cut, $remedy (qargi release finish 0.2.0, then --plan and --approved)" <<<"$out" && ! grep -q "$ct" <<<"$out" && [ "$before" = "$(snap)" ] \
  && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "another lead is refused finish under the cut: nothing merged, tagged or pushed, no record or audit line changed" || no "finish by another lead: rc=$rc $out"
out=$(asa finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ -n "$(git -C "$R" ls-remote origin refs/tags/0.2.0)" ] && grep '"verb":"release:finish"' "$T/s/audit.log" | tail -1 | grep -q '"approved":"ship it"' \
  && ok "the lead that approved the cut runs finish under it as before" || no "finish by the approving lead: rc=$rc $out"
# a step by its own plan and approval is not bound to the lead of the cut
mk cutown with-origin
out=$(asa plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1; asa start 0.2.0 --plan "$ct" >/dev/null 2>&1
t=$(asb push 0.2.0 | tok); out=$(asb push 0.2.0 --plan "$t" --approved "b pushes" 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(git -C "$R" ls-remote origin refs/heads/release/0.2.0)" ] && [ "$(jq -r '.done.push.via' "$T/s/release/cutown-0.2.0.cut.json")" = own ] && ok "another lead runs push by its own plan and approval" || no "own push by another lead: rc=$rc $out"
t=$(asb finish 0.2.0 | tok); out=$(asb finish 0.2.0 --plan "$t" --approved "b finishes" 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ "$(jq -r '.done.finish.via' "$T/s/release/cutown-0.2.0.cut.json")" = own ] && ok "another lead runs finish by its own plan and approval" || no "own finish by another lead: rc=$rc $out"
# a cut record that names no lead (written before the binding) is refused; before start the message says the cut can be approved again
mk cutold with-origin
out=$(asa plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1
jq 'del(.lead)' "$T/s/release/cutold-0.2.0.cut.json" > "$T/x.json" && mv "$T/x.json" "$T/s/release/cutold-0.2.0.cut.json"
before=$(snap); out=$(asa start 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut record of 0.2.0 names no lead (it was approved before a cut was bound to the lead that approved it): nothing was changed. The cut can be approved again, because the release has not begun (qargi release plan 0.2.0 --again, then --plan and --approved)" <<<"$out" \
  && [ "$before" = "$(snap)" ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "a cut record that names no lead is refused before start, nothing changed; the message says to approve the cut again" || no "start under a cut with no lead: rc=$rc $out"
# once the cut has started, --again is no remedy (it discards the record and then refuses: the branch exists): the message names the step's own plan
# and not "approve again", and the refused step leaves the record as it was
mk cutold2 with-origin
out=$(asa plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1; asa start 0.2.0 --plan "$ct" >/dev/null 2>&1
jq 'del(.lead) | del(.done.start)' "$T/s/release/cutold2-0.2.0.cut.json" > "$T/x.json" && mv "$T/x.json" "$T/s/release/cutold2-0.2.0.cut.json"
before=$(snap); out=$(asa push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut record of 0.2.0 names no lead (it was approved before a cut was bound to the lead that approved it): nothing was changed. Approving the cut again is not offered, because the release has begun (plan --again would discard the record, and refuses while release/0.2.0 or the tag 0.2.0 exists): this step and every later one is run with its own plan (qargi release push 0.2.0, then --plan and --approved)" <<<"$out" \
  && ! grep -q "can be approved again" <<<"$out" && ! grep -q "release plan 0.2.0 --again" <<<"$out" && [ "$before" = "$(snap)" ] && [ -f "$T/s/release/cutold2-0.2.0.cut.json" ] && [ -z "$(git -C "$R" ls-remote origin refs/heads/release/0.2.0)" ] \
  && ok "a record that names no lead after start is refused with the own-plan route and no 'approve again'; the record and the refs are as they were" || no "push under a cut with no lead after start: rc=$rc $out"
# the state is read from the record too (start done by the cut, the branch gone): the same wording
jq '.done.start.at = "2026-03-04T00:00:00Z"' "$T/s/release/cutold2-0.2.0.cut.json" > "$T/x.json" && mv "$T/x.json" "$T/s/release/cutold2-0.2.0.cut.json"; git -C "$R" branch -q -D release/0.2.0
out=$(asa push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "nothing was changed. Approving the cut again is not offered, because the release has begun (plan --again would discard the record, and refuses while release/0.2.0 or the tag 0.2.0 exists): this step and every later one is run with its own plan (qargi release push 0.2.0, then --plan and --approved)" <<<"$out" && ! grep -q "can be approved again" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "the record's own start step also counts as started (no branch, no tag): the message is true there too" || no "no lead, start done in the record: rc=$rc $out"
# the local tag alone also counts as started (no branch, no start in the record)
mk cutold3 with-origin
out=$(asa plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1
jq 'del(.lead)' "$T/s/release/cutold3-0.2.0.cut.json" > "$T/x.json" && mv "$T/x.json" "$T/s/release/cutold3-0.2.0.cut.json"; git -C "$R" tag 0.2.0
before=$(snap); out=$(asa push 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "nothing was changed. Approving the cut again is not offered, because the release has begun (plan --again would discard the record, and refuses while release/0.2.0 or the tag 0.2.0 exists): this step and every later one is run with its own plan (qargi release push 0.2.0, then --plan and --approved)" <<<"$out" && ! grep -q "can be approved again" <<<"$out" && [ "$before" = "$(snap)" ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null \
  && ok "a local tag alone counts as started: the own-plan route, no 'approve again', nothing changed" || no "no lead, only the tag: rc=$rc $out"
# a hotfix cut names --hotfix in the route of the step; the cut is approved again only before start
mk cutoldh with-origin
out=$(asa plan 0.1.1 --hotfix --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.1.1 --hotfix --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1
jq 'del(.lead)' "$T/s/release/cutoldh-0.1.1.cut.json" > "$T/x.json" && mv "$T/x.json" "$T/s/release/cutoldh-0.1.1.cut.json"
out=$(asa start 0.1.1 --hotfix --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "The cut can be approved again, because the release has not begun (qargi release plan 0.1.1 --hotfix --again, then --plan and --approved), or this step is run with its own plan (qargi release start 0.1.1 --hotfix, then --plan and --approved)" <<<"$out" \
  && ok "a hotfix cut with no lead before start: the message names --hotfix in both routes" || no "hotfix cut with no lead: rc=$rc $out"
# and after start: the hotfix branch is named and --hotfix is in the own-plan route
mk cutoldh2 with-origin
out=$(asa plan 0.1.1 --hotfix --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.1.1 --hotfix --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1; asa start 0.1.1 --hotfix --plan "$ct" >/dev/null 2>&1
jq 'del(.lead)' "$T/s/release/cutoldh2-0.1.1.cut.json" > "$T/x.json" && mv "$T/x.json" "$T/s/release/cutoldh2-0.1.1.cut.json"
before=$(snap); out=$(asa push 0.1.1 --hotfix --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "refuses while hotfix/0.1.1 or the tag 0.1.1 exists): this step and every later one is run with its own plan (qargi release push 0.1.1 --hotfix, then --plan and --approved)" <<<"$out" && ! grep -q "release/0.1.1" <<<"$out" && [ "$before" = "$(snap)" ] \
  && ok "a hotfix cut with no lead after start: the message names the hotfix branch and --hotfix in the own-plan route" || no "hotfix cut with no lead after start: rc=$rc $out"

# the hotfix cut is bound to its lead too: a second lead is refused a step of it, nothing changed; the approving lead runs it
mk cuthot with-origin
out=$(asa plan 0.1.1 --hotfix --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.1.1 --hotfix --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1
before=$(snap); out=$(asb start 0.1.1 --hotfix --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut of 0.1.1 $other start under the cut, $remedy (qargi release start 0.1.1 --hotfix, then --plan and --approved)" <<<"$out" && ! grep -q "$ct" <<<"$out" && [ "$before" = "$(snap)" ] \
  && ! git -C "$R" rev-parse -q --verify refs/heads/hotfix/0.1.1 >/dev/null && ok "the hotfix cut: a second lead is refused start, nothing created or recorded" || no "hotfix start by another lead: rc=$rc $out"
out=$(asa start 0.1.1 --hotfix --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/heads/hotfix/0.1.1 >/dev/null && ok "the hotfix cut: the lead that approved it runs start" || no "hotfix start by the approving lead: rc=$rc $out"

# an identity that cannot be determined at approval time: the approval is refused and no cut record is written
mk cutnoid with-origin
out=$(asa plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out")
before=$(snap); out=$(QARGI_LEAD='not an id' $REL plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "ship it" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the lead identity cannot be determined (.*not valid.*), so the cut of 0.2.0 cannot be bound to the lead that approves it: nothing was recorded" <<<"$out" && [ ! -e "$T/s/release/cutnoid-0.2.0.cut.json" ] && [ "$before" = "$(snap)" ] \
  && ok "an identity that cannot be determined at approval: the approval is refused, no cut record is written, no audit line" || no "approval with an invalid identity: rc=$rc $out"

# a finish that was cut off after its push resumes under the cut token: the approving lead completes it, a second lead is refused with nothing changed
mkdir -p "$T/shim"; RG=$(command -v git)
printf '#!/usr/bin/env bash\ncase " $* " in *" push --porcelain --no-progress --atomic "*) [ -z "${PUSH_LIE:-}" ] || { "%s" "$@"; exit 1; };; esac\nexec "%s" "$@"\n' "$RG" "$RG" > "$T/shim/git"; chmod +x "$T/shim/git"
mk cutres with-origin
out=$(asa plan 0.2.0 --date 2026-03-04 2>&1); ct=$(tok <<<"$out"); asa plan 0.2.0 --date 2026-03-04 --plan "$ct" --approved "ship it" >/dev/null 2>&1
asa start 0.2.0 --plan "$ct" >/dev/null 2>&1; asa push 0.2.0 --plan "$ct" >/dev/null 2>&1
out=$(PATH=$T/shim:$PATH PUSH_LIE=1 asa finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" != 0 ] && [ -f "$T/s/finish-intent/cutres-release-0.2.0.json" ] && [ -n "$(git -C "$R" ls-remote origin refs/tags/0.2.0)" ] && ok "finish under the cut is cut off after its push: the intent record stays and origin holds the tag" || no "cut-off finish: rc=$rc $out"
snapi() { { snap; cat "$T/s/finish-intent/"*.json 2>/dev/null; } | md5sum; }
before=$(snapi); out=$(asb finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the cut of 0.2.0 $other finish under the cut, $remedy (qargi release finish 0.2.0, then --plan and --approved)" <<<"$out" && ! grep -q "$ct" <<<"$out" && [ "$before" = "$(snapi)" ] && [ -f "$T/s/finish-intent/cutres-release-0.2.0.json" ] \
  && ok "the resumed finish is refused to a second lead: the intent record, the refs and the cut record are as they were" || no "resume by another lead: rc=$rc $out"
out=$(asa finish 0.2.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "was cut off" <<<"$out" && [ ! -e "$T/s/finish-intent/cutres-release-0.2.0.json" ] && [ "$(git -C "$R" rev-parse master)" = "$(git -C "$R" ls-remote origin refs/heads/master | cut -f1)" ] && [ "$(jq -r '.done.finish.via' "$T/s/release/cutres-0.2.0.cut.json")" = cut ] \
  && ok "the approving lead resumes the cut-off finish under the cut token: master is what origin has, the record is gone, the cut shows finish done" || no "resume by the approving lead: rc=$rc $out"

# --- release.finish_check: run by finish in a copy of the branch once the plan is approved, before anything is merged, tagged or pushed; the plans list it
printf '#!/usr/bin/env bash\necho "$PWD $1 ${QARGI_RELEASE_VERSION:-} $(cat VERSION)" >> "%s/fc.log"\nif [ -f "%s/fc.fail" ]; then echo "finish check boom"; exit 5; fi\n' "$T" "$T" > "$T/fc.sh"
mk fcheck with-origin
jq --arg s "$T/fc.sh" '.release = {finish_check: ["bash", $s, "{version}"]}' "$T/c/projects/fcheck.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/fcheck.json"
out=$($REL start 0.2.0 --date 2026-03-04 2>&1); rc=$?   # every release verb that relies on the release answers checks them first
[ "$rc" = 0 ] && grep -q "^plan token: " <<<"$out" && ok "release.finish_check is a release answer (the plan of start is made: no verb refuses the answer)" || no "release.finish_check is not a known release answer: rc=$rc $out"
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1)
grep -q "release.finish_check runs in a copy of the branch first, before anything is merged, tagged or pushed (a non-zero exit refuses): bash $T/fc.sh {version}" <<<"$out" && ok "the plan of the cut lists the finish check" || no "cut plan: $out"
rstart 0.2.0 --date 2026-03-04 >/dev/null 2>&1; t=$($REL push 0.2.0 | tok); $REL push 0.2.0 --plan "$t" --approved go >/dev/null 2>&1
out=$($REL finish 0.2.0 2>&1); t=$(tok <<<"$out")
grep -q "^finish check (release.finish_check, run in a copy of release/0.2.0 once this plan is approved, before anything is merged, tagged or pushed; a non-zero exit refuses): bash $T/fc.sh {version}" <<<"$out" && [ ! -e "$T/fc.log" ] && ok "the finish plan lists the check and runs nothing" || no "finish plan: $out"
refs() { { git -C "$R" for-each-ref refs/heads refs/tags; git -C "$O" for-each-ref; } | md5sum; }   # the local branches and tags, and every ref of origin
before=$(refs); touch "$T/fc.fail"
out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "release.finish_check failed (exit 5)" <<<"$out" && grep -q "finish check boom" <<<"$out" && grep -q "nothing was merged, tagged or pushed" <<<"$out" && [ "$before" = "$(refs)" ] \
  && [ -z "$(ls "$T/s/finish-intent" 2>/dev/null)" ] && ok "a failing finish check refuses with the tail of its output; no ref moved here or on origin, no tag, no record" || no "failing finish check: rc=$rc $out"
rm -f "$T/fc.fail"
out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
read -r cwd arg envv ver < <(tail -1 "$T/fc.log")
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ "$arg" = 0.2.0 ] && [ "$envv" = 0.2.0 ] && [ "$ver" = 0.2.0 ] && [ "$cwd" != "$R" ] && [ ! -e "$cwd" ] \
  && ok "a passing finish check lets the finish go on; it ran in a temporary copy of the branch (its VERSION is the release's), {version} replaced, QARGI_RELEASE_VERSION set" || no "passing finish check: rc=$rc cwd=$cwd arg=$arg $out"
mk fcline
jq '.release = {finish_check: "test -f VERSION && echo {version} > /dev/null"}' "$T/c/projects/fcline.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/fcline.json"
out=$($REL start 0.2.0 --date 2026-03-04 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^plan token: " <<<"$out" && ok "release.finish_check may be a command line" || no "a command line is refused: rc=$rc $out"

# --- site stays in the cut: start, finish and site under one token (finish does the site step itself; with no origin nothing is pushed); publish with that token is refused (a project with no origin: no push step)
ROOT=${DA%/bin/qargi}
R=$T/cutsite; git init -q -b master "$R"
cp -r "$ROOT/lib" "$R/lib"; cp "$ROOT/LICENSE" "$ROOT/README.md" "$R/"; echo 0.5.0 > "$R/VERSION"
printf '# Changelog\n\n## [Unreleased]\n\n## [0.5.0] - 2026-03-01\n\n### Added\n- the first thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" tag -a 0.5.0 -m 0.5.0 && git -C "$R" branch develop && git -C "$R" checkout -q develop
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a second thing\n\n## [0.5.0] - 2026-03-01\n\n### Added\n- the first thing\n' > "$R/CHANGELOG.md"
git -C "$R" commit -q -am two
git -C "$R" checkout -q --orphan gh-pages && git -C "$R" rm -rq --cached . && git -C "$R" clean -fdxq
mkdir -p "$R/site"; cp -r "$ROOT/tests/fixtures/site/pages" "$ROOT/tests/fixtures/site/static" "$ROOT/tests/fixtures/site/site.json" "$R/site/"
echo "hand pages and site configuration" > "$R/README.md"
git -C "$R" add -A && git -C "$R" commit -q -m "Site: the hand pages" && git -C "$R" checkout -q -f -b parked develop
jq -n --arg p "$R" '{schema:1, project:"cutsite", methodology:"gitflow", test_command:"true", site:{enabled:true},
  repo:{url:"https://github.com/acme/cutsite", path:$p, long_lived:["master","develop","gh-pages"], detached:["gh-pages"]}}' > "$T/c/projects/cutsite.json"
export QARGI_PROJECT=cutsite
sstate() { jq -r '[.steps[] as $s | $s + ":" + (if .done[$s] then "done" else "pending" end)] | join(" ")' "$T/s/release/cutsite-0.6.0.cut.json"; }
$REL verify 0.6.0 >/dev/null 2>&1
out=$($REL plan 0.6.0 --date 2026-04-01 2>&1); st=$(tok <<<"$out")
grep -q "^4. site: build the documentation site of the tag 0.6.0" <<<"$out" && grep -q "^publish is not in this cut" <<<"$out" && ! grep -q "^[0-9]*\. publish" <<<"$out" && ok "site plan: site is a step of the cut, publish is not" || no "site cut plan: $out"
grep -qx "   merge into: master, then the tag into develop; push: no, master and develop stay local (no origin)" <<<"$out" && ok "the cut plan of a project with no origin says where finish merges and that nothing is pushed" || no "cut plan facts: $out"
grep -q "^3. finish: .*, delete release/0.6.0. Nothing is pushed: the repository has no origin. THIS IS THE TAG GATE: " <<<"$out" && ! grep -q "push master\|PUSH AND TAG" <<<"$out" && ! grep "^3. finish: " <<<"$out" | grep -q "pull request\|that was pushed" && grep "^3. finish: " <<<"$out" | grep -q "Needs a passing local whole-suite run at the head of release/0.6.0 (qargi release verify 0.6.0) and the branch still at that head\." && ok "the cut plan of a project with no origin: step 3 says nothing is pushed, needs the local whole-suite run (no pull request) and is the tag gate, not the push and tag gate" || no "cut plan step 3 without origin: $out"
$REL plan 0.6.0 --date 2026-04-01 --plan "$st" --approved "ship the site too" >/dev/null 2>&1
[ "$(sstate)" = "start:pending finish:pending site:pending" ] && ok "the recorded cut has start, finish and site (no origin, no push)" || no "site cut steps: $(sstate)"
$REL start 0.6.0 --plan "$st" >/dev/null 2>&1; $REL verify 0.6.0 >/dev/null 2>&1
out=$($REL finish 0.6.0 --plan "$st" 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.6.0 >/dev/null && [ "$(sstate)" = "start:done finish:done site:pending" ] && grep -q "^next: qargi release site 0.6.0\$" <<<"$out" \
  && grep -q "^next: qargi release site 0.6.0 (with its own plan: the cut $st was approved without the push of the site branch, so its token does not cover it)" <<<"$out" \
  && [ "$(jq -r '.site_push' "$T/s/release/cutsite-0.6.0.cut.json")" = false ] \
  && ok "finish under a cut planned with no origin: the tag is made, the site step is not run (the record says site_push false), it ends with the next line and says the site takes its own plan" || no "site cut finish: rc=$rc $out; $(sstate)"
S0=$(git -C "$R" rev-parse gh-pages)
out=$($REL publish 0.6.0 --plan "$st" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "does not cover publish: run publish with its own plan" <<<"$out" && ok "publish with the token of a cut that has a site step is refused too" || no "site cut publish: rc=$rc $out"
O=''; before=$(snap); out=$(asb site 0.6.0 --plan "$st" 2>&1); rc=$?   # the cut was approved by the anonymous identity: lead-b is another lead
[ "$rc" = 1 ] && grep -q "the cut of 0.6.0 $other site under the cut, $remedy (qargi release site 0.6.0, then --plan and --approved)" <<<"$out" && ! grep -q "$st" <<<"$out" && [ "$before" = "$(snap)" ] \
  && [ "$(git -C "$R" rev-parse gh-pages)" = "$S0" ] && ok "another lead is refused site under the cut: the site branch did not move, no record or audit line changed" || no "site by another lead: rc=$rc $out"
out=$(cd "$T/memberrun" && $REL site 0.6.0 --plan "$st" 2>&1); rc=$?
[ "$rc" = 2 ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$S0" ] && ok "site under the cut is refused in a member run: the site branch did not move" || no "site under the cut in a member run: rc=$rc $out"
out=$($REL site 0.6.0 --plan "$st" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "does not cover site of 0.6.0\|cut-not-covering" <<<"$out" && grep -q "approved without the push of the site branch" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$S0" ] && [ "$(sstate)" = "start:done finish:done site:pending" ] \
  && ok "site --plan CUT is refused (cut-not-covering) for a cut with no site push: nothing was committed, the site is still pending" || no "site under the cut without site_push: rc=$rc $out; $(sstate)"
# a site of its own plan on another site branch than the cut recorded does not record the cut's site step: neither a build with no origin, nor (once an origin is added)
# the push of that build; the cut was approved without the push, and its record names gh-pages
CJ=$T/c/projects/cutsite.json; cp "$CJ" "$T/cutsite.json.keep"
git -C "$R" branch docs-site gh-pages
jq '.site.branch = "docs-site" | .repo.long_lived += ["docs-site"] | .repo.detached += ["docs-site"]' "$CJ" > "$T/x.json" && mv "$T/x.json" "$CJ"
out=$($REL site 0.6.0 2>&1); sit=$(tok <<<"$out")
out=$($REL site 0.6.0 --plan "$sit" --approved "build the other branch" 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(git -C "$R" log -1 --format=%s docs-site)" = "Site: built from release 0.6.0" ] && [ "$(sstate)" = "start:done finish:done site:pending" ] && [ "$(jq -c '.done.site' "$T/s/release/cutsite-0.6.0.cut.json")" = null ] \
  && grep -q "^the cut $st of 0.6.0 recorded gh-pages as its site branch, and this build was of docs-site: the site step of the cut stays pending\$" <<<"$out" && ! grep -q "is complete" <<<"$out" \
  && ok "a site of its own plan built on another site branch with no origin does not record the cut's site step, and says so" || no "own-plan build of another branch: rc=$rc $out; $(sstate)"
git init -q --bare "$T/cutsite-origin.git"; git -C "$R" remote add origin "$T/cutsite-origin.git"
out=$($REL site 0.6.0 2>&1); sit=$(tok <<<"$out")
out=$($REL site 0.6.0 --plan "$sit" --approved "push the other branch" 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(git -C "$T/cutsite-origin.git" rev-parse -q --verify docs-site)" = "$(git -C "$R" rev-parse docs-site)" ] && [ "$(sstate)" = "start:done finish:done site:pending" ] \
  && grep -q "^the cut $st of 0.6.0 recorded gh-pages as its site branch, and this push was of docs-site: the site step of the cut stays pending\$" <<<"$out" && ! grep -q "is complete" <<<"$out" \
  && ok "nor does the push of it to an origin added since: the cut was approved without the push, and the branch is not the one it recorded" || no "own-plan push of another branch, cut without push: rc=$rc $out; $(sstate)"
git -C "$R" remote remove origin; mv "$T/cutsite.json.keep" "$CJ"
out=$($REL site 0.6.0 2>&1); sit=$(tok <<<"$out")
$REL site 0.6.0 --plan "$sit" --approved "build the site by its own plan" > "$T/o" 2>&1; rc=$?
[ "$rc" = 0 ] && [ "$(git -C "$R" rev-parse gh-pages)" != "$S0" ] && [ "$(sstate)" = "start:done finish:done site:done" ] && grep '"verb":"release:site"' "$T/s/audit.log" | grep -q '"approved":"build the site by its own plan"' && grep -q "is complete" "$T/o" \
  && ok "the site step with its own plan builds the site (no origin: nothing pushed), and the cut is complete" || no "site by its own plan: rc=$rc $(cat "$T/o"); $(sstate)"
# a run of its own plan that built the site and stopped before it recorded the cut's site step (here that record is taken back): the retry finds the build on the
# branch with no origin and plans to record the step only. The plan changes nothing; its approval records the step, and the branch stays at the build
CSR=$T/s/release/cutsite-0.6.0.cut.json
jq 'del(.done.site)' "$CSR" > "$T/x.json" && mv "$T/x.json" "$CSR"
S1=$(git -C "$R" rev-parse gh-pages); cr0=$(cat "$CSR")
out=$($REL site 0.6.0 2>&1); sit=$(tok <<<"$out")
[ -n "$sit" ] && grep -q "is already the build of 0.6.0 and the repository has no origin remote: the site is built to check it, and nothing is committed or pushed; the approval records the site step of the cut $st of 0.6.0 done" <<<"$out" \
  && [ "$(cat "$CSR")" = "$cr0" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$S1" ] \
  && ok "a pending local cut whose site is built already: release site plans to record the step only, and the plan changes nothing" || no "record-only plan: $out; $(sstate)"
out=$($REL site 0.6.0 --plan "$sit" --approved "record the build" 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(sstate)" = "start:done finish:done site:done" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$S1" ] && grep -q "already: it was built to check it, and nothing was committed or pushed$" <<<"$out" && grep -q "is complete" <<<"$out" \
  && ok "its approval records the site step of the cut, with the site branch where it was" || no "record-only apply: rc=$rc $out; $(sstate)"

# a cut record with no site_push field (a cut approved before the field existed): finish does not run the site step, and site --plan CUT is refused
mk oldsite with-origin
R=$T/oldsite; ROOT=${DA%/bin/qargi}
git -C "$R" checkout -q --orphan gh-pages && git -C "$R" rm -rq --cached . && git -C "$R" clean -fdxq
mkdir -p "$R/site"; cp -r "$ROOT/tests/fixtures/site/pages" "$ROOT/tests/fixtures/site/static" "$ROOT/tests/fixtures/site/site.json" "$R/site/"
echo "hand pages and site configuration" > "$R/README.md"
git -C "$R" add -A && git -C "$R" commit -q -m "Site: the hand pages" && git -C "$R" checkout -q -f parked
git -C "$R" push -q origin gh-pages
jq '.site = {enabled: true} | .repo.long_lived += ["gh-pages"] | .repo.detached = ["gh-pages"]' "$T/c/projects/oldsite.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/oldsite.json"
G0=$(git -C "$R" rev-parse gh-pages)
$REL verify 0.2.0 >/dev/null 2>&1
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); ot=$(tok <<<"$out")
grep -q "^4. site: build the documentation site of the tag 0.2.0 and commit it on gh-pages, then push gh-pages to origin as it stands then, including any local commits on it that origin does not have" <<<"$out" \
  && ok "the plan of a cut with an origin and a site step says that the site branch is pushed as it stands then, with any local commits on it" || no "step 4 text: $out"
$REL plan 0.2.0 --date 2026-03-04 --plan "$ot" --approved "ship it" >/dev/null 2>&1
[ "$(jq -r '.site_push' "$T/s/release/oldsite-0.2.0.cut.json")" = true ] && ok "the approval of a cut with an origin and a site step records site_push true" || no "site_push: $(cat "$T/s/release/oldsite-0.2.0.cut.json")"
jq 'del(.site_push)' "$T/s/release/oldsite-0.2.0.cut.json" > "$T/x.json" && mv "$T/x.json" "$T/s/release/oldsite-0.2.0.cut.json"   # the record an older qargi wrote
$REL start 0.2.0 --plan "$ot" >/dev/null 2>&1; $REL push 0.2.0 --plan "$ot" >/dev/null 2>&1
out=$($REL finish 0.2.0 --plan "$ot" 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$O" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] \
  && grep -q "^next: qargi release site 0.2.0\$" <<<"$out" && ! grep -q "^site runs under the cut" <<<"$out" \
  && ok "a cut record without site_push: finish pushes the release, does not run the site step, does not touch the site branch (local or origin) and ends with the next line" || no "finish with an old record: rc=$rc $out"
out=$($REL site 0.2.0 --plan "$ot" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "approved without the push of the site branch" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] \
  && ok "site --plan CUT is refused for a record without site_push: nothing was committed or pushed" || no "site under an old record: rc=$rc $out"

# a cut planned with no origin, then an origin is added: the record says site_push false, so finish does not push the site
mk lateorigin
R=$T/lateorigin
git -C "$R" checkout -q --orphan gh-pages && git -C "$R" rm -rq --cached . && git -C "$R" clean -fdxq
mkdir -p "$R/site"; cp -r "$ROOT/tests/fixtures/site/pages" "$ROOT/tests/fixtures/site/static" "$ROOT/tests/fixtures/site/site.json" "$R/site/"
echo "hand pages and site configuration" > "$R/README.md"
git -C "$R" add -A && git -C "$R" commit -q -m "Site: the hand pages" && git -C "$R" checkout -q -f parked
jq '.site = {enabled: true} | .repo.long_lived += ["gh-pages"] | .repo.detached = ["gh-pages"]' "$T/c/projects/lateorigin.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/lateorigin.json"
$REL verify 0.2.0 >/dev/null 2>&1
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); lt=$(tok <<<"$out")
grep -q "^4. site: build the documentation site of the tag 0.2.0 and commit it on gh-pages (the repository has no origin, so this cut does not cover pushing it" <<<"$out" && ok "the plan of a cut with no origin says the cut does not cover pushing the site" || no "step 4 without origin: $out"
$REL plan 0.2.0 --date 2026-03-04 --plan "$lt" --approved "ship it" >/dev/null 2>&1
[ "$(jq -r '.site_push' "$T/s/release/lateorigin-0.2.0.cut.json")" = false ] && ok "the approval of a cut with no origin records site_push false" || no "site_push without origin: $(cat "$T/s/release/lateorigin-0.2.0.cut.json")"
out=$($REL start 0.2.0 --plan "$lt" 2>&1); rc=$?
[ "$rc" = 0 ] && grep -qxF "next in the cut $lt: qargi release finish 0.2.0 --plan $lt" <<<"$out" \
  && ok "start suggests finishing locally with the cut token" || no "local start: rc=$rc $out"
$REL verify 0.2.0 >/dev/null 2>&1
out=$($REL status 0.2.0 2>&1); rc=$?
[ "$rc" = 0 ] && grep -qxF "next in the cut $lt: qargi release finish 0.2.0 --plan $lt" <<<"$out" \
  && ok "status still suggests the cut token while the finish is local" || no "local status: rc=$rc $out"
LO=$T/lateorigin-origin.git; git init -q --bare "$LO"; git -C "$R" remote add origin "$LO"; git -C "$R" push -q origin master develop gh-pages
G0=$(git -C "$R" rev-parse gh-pages)
git -C "$R" push -q origin release/0.2.0
out=$($REL status 0.2.0 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q 'origin was added.*separate finish plan' <<<"$out" && ! grep -Eq 'next in the cut|release finish .*--plan' <<<"$out" \
  && ok "status withholds the cut token when origin appears" || no "late origin status: rc=$rc $out"
# the plan said nothing is pushed, so an origin added since is a push the approval did not cover: finish under the cut is refused before it merges, tags or pushes anything, and the
# release takes its own plan
out=$($REL finish 0.2.0 --plan "$lt" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "cut-not-covering" <<<"$out" && grep -q "no origin remote" <<<"$out" && ! git -C "$LO" rev-parse -q --verify refs/tags/0.2.0 >/dev/null 2>&1 && [ -z "$(git -C "$R" tag -l 0.2.0)" ] \
  && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$LO" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$LO" rev-parse master)" = "$(git -C "$R" rev-parse master)" ] \
  && ok "a cut planned with no origin and an origin added later: finish under the cut is refused, nothing is merged, tagged or pushed" || no "late origin: rc=$rc $out"
# the other way: a cut planned with an origin (a push step), the origin removed since
mk lostorigin with-origin
$REL verify 0.2.0 >/dev/null 2>&1
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); lo=$(tok <<<"$out")
$REL plan 0.2.0 --date 2026-03-04 --plan "$lo" --approved "ship it" >/dev/null 2>&1
$REL start 0.2.0 --plan "$lo" >/dev/null 2>&1; $REL push 0.2.0 --plan "$lo" >/dev/null 2>&1
git -C "$T/lostorigin" remote remove origin
out=$($REL status 0.2.0 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q 'origin was removed.*separate finish plan' <<<"$out" && ! grep -Eq 'next in the cut|release finish .*--plan' <<<"$out" \
  && ok "status withholds the cut token when the required origin disappears" || no "lost origin status: rc=$rc $out"
out=$($REL finish 0.2.0 --plan "$lo" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "cut-not-covering" <<<"$out" && [ -z "$(git -C "$T/lostorigin" tag -l 0.2.0)" ] && [ "$(git -C "$T/lostorigin" rev-parse master)" = "$(git -C "$T/lostorigin-origin.git" rev-parse master)" ] \
  && ok "a cut planned with an origin and the origin removed later: finish under the cut is refused before anything is merged or tagged" || no "lost origin: rc=$rc $out"

# a cut record that says site_push true but whose steps have no push (a hand-edited record: the approval covers the push of the site branch only for a cut that pushes): finish under the cut is refused (its steps have no push, and origin exists), and once the release is made by its own plan site --plan CUT is refused
mk nopushstep with-origin
R=$T/nopushstep
git -C "$R" checkout -q --orphan gh-pages && git -C "$R" rm -rq --cached . && git -C "$R" clean -fdxq
mkdir -p "$R/site"; cp -r "$ROOT/tests/fixtures/site/pages" "$ROOT/tests/fixtures/site/static" "$ROOT/tests/fixtures/site/site.json" "$R/site/"
echo "hand pages and site configuration" > "$R/README.md"
git -C "$R" add -A && git -C "$R" commit -q -m "Site: the hand pages" && git -C "$R" checkout -q -f parked
git -C "$R" push -q origin gh-pages
jq '.site = {enabled: true} | .repo.long_lived += ["gh-pages"] | .repo.detached = ["gh-pages"]' "$T/c/projects/nopushstep.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/nopushstep.json"
G0=$(git -C "$R" rev-parse gh-pages)
$REL verify 0.2.0 >/dev/null 2>&1
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); nt=$(tok <<<"$out")
$REL plan 0.2.0 --date 2026-03-04 --plan "$nt" --approved "ship it" >/dev/null 2>&1
jq '.steps = ["start", "finish", "site"]' "$T/s/release/nopushstep-0.2.0.cut.json" > "$T/x.json" && mv "$T/x.json" "$T/s/release/nopushstep-0.2.0.cut.json"
[ "$(jq -r '.site_push' "$T/s/release/nopushstep-0.2.0.cut.json")" = true ] || no "(setup) site_push is not true in the record"
$REL start 0.2.0 --plan "$nt" >/dev/null 2>&1; git -C "$R" push -q origin release/0.2.0
echo release/0.2.0 > "$T/nopushstep.pr"   # the pull request was opened by hand too
out=$($REL finish 0.2.0 --plan "$nt" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "cut-not-covering" <<<"$out" && [ -z "$(git -C "$R" tag -l 0.2.0)" ] && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] \
  && ok "a record whose steps have no push, with an origin: finish under the cut is refused before anything moves" || no "finish under a record with no push step: rc=$rc $out"
ft=$($REL finish 0.2.0 2>&1 | tok); $REL finish 0.2.0 --plan "$ft" --approved "its own plan" >/dev/null 2>&1   # the release goes by its own plan, and the cut records it
[ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] && git -C "$O" rev-parse -q --verify refs/tags/0.2.0 >/dev/null || no "(setup) the own-plan finish of nopushstep: $($REL finish 0.2.0 2>&1 | tail -3)"
out=$($REL site 0.2.0 --plan "$nt" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "has no push step" <<<"$out" && [ "$(git -C "$R" rev-parse gh-pages)" = "$G0" ] && [ "$(git -C "$O" rev-parse gh-pages)" = "$G0" ] \
  && ok "site --plan CUT is refused for such a record: nothing was committed or pushed" || no "site under a record with no push step: rc=$rc $out"

# --- a hotfix of a project whose unreleased heading carries the version: a release renames the heading, so master has none; the hotfix start adds
# the heading of the hotfix (empty), a release start is still refused, and the default layout is unchanged
mk nohead
jq '.release = {changelog: {unreleased: "## {version} (unreleased)", released: "## {version} ({date})"}}' "$T/c/projects/nohead.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/nohead.json"
git -C "$R" checkout -q master; printf '# Changelog\n\n## 1.0.0 (2026-01-01)\n\n- first\n' > "$R/CHANGELOG.md"
git -C "$R" commit -q -am "no unreleased heading" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked; $REL verify 1.0.1 >/dev/null 2>&1
out=$($REL start 1.0.1 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "has no '## {version} (unreleased)' section to release" <<<"$out" && ok "a release start on a master with no unreleased heading is refused" || no "release start without the heading: rc=$rc $out"
out=$($REL start 1.0.1 --allow-empty-notes 2>&1); [ "$?" = 1 ] && grep -q "has no '## {version} (unreleased)' section" <<<"$out" && ok "a release start is refused with --allow-empty-notes too" || no "release start --allow-empty-notes: $out"
out=$($REL start 1.0.1 --hotfix --date 2026-05-06 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "CHANGELOG.md: master has no unreleased heading, so the heading for 1.0.1 was added with no entries" <<<"$out" && ok "hotfix start: the plan says the heading was added because master had none" || no "hotfix plan without the heading: rc=$rc $out"
out=$(rstart 1.0.1 --hotfix --date 2026-05-06 2>&1); rc=$?
cl=$(git -C "$R" show hotfix/1.0.1:CHANGELOG.md 2>&1)
[ "$rc" = 0 ] && [ "$cl" = "$(printf '# Changelog\n\n## 1.0.1 (2026-05-06)\n\n## 1.0.0 (2026-01-01)\n\n- first')" ] && ok "hotfix start: the branch's changelog has the new heading, empty, above the newest one" || no "hotfix start without the heading: rc=$rc $out; $cl"
[ "$(git -C "$R" show master:CHANGELOG.md | grep -c '^## 1[.]0[.]1 (')" = 0 ] && ok "master's changelog is untouched" || no "master changed"
# no heading of that level at all: the heading goes to the end
mk nohead2
jq '.release = {changelog: {unreleased: "## {version} (unreleased)", released: "## {version} ({date})"}}' "$T/c/projects/nohead2.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/nohead2.json"
git -C "$R" checkout -q master; printf '# Changelog\n' > "$R/CHANGELOG.md"; git -C "$R" commit -q -am "bare" && git -C "$R" checkout -q parked
rstart 0.1.1 --hotfix --date 2026-05-06 >/dev/null 2>&1
[ "$(git -C "$R" show hotfix/0.1.1:CHANGELOG.md)" = "$(printf '# Changelog\n\n## 0.1.1 (2026-05-06)')" ] && ok "hotfix start: with no heading of the level the new heading goes to the end" || no "heading at the end: $(git -C "$R" show hotfix/0.1.1:CHANGELOG.md 2>&1)"
# the default layout: master has the section, the hotfix renames nothing new and the plan has no such line
mk deflt
out=$($REL start 0.1.1 --hotfix 2>&1); rc=$?
[ "$rc" = 0 ] && ! grep -q "has no unreleased heading" <<<"$out" && rstart 0.1.1 --hotfix --date 2026-05-06 >/dev/null 2>&1 \
  && [ "$(git -C "$R" show hotfix/0.1.1:CHANGELOG.md)" = "$(printf '# Changelog\n\n## [Unreleased]\n\n## [0.1.1] - 2026-05-06\n\n### Added\n- a thing')" ] && ok "default layout: the hotfix start is as before (the section is kept, the released heading is added)" || no "default layout hotfix: rc=$rc $out"

# --- the finish of a hotfix refuses (at its plan too, before anything moves) while the branch's changelog has no entries under the heading of the
# version; a branch with no CHANGELOG.md is not checked
mk hfin
jq '.release = {changelog: {unreleased: "## {version} (unreleased)", released: "## {version} ({date})"}}' "$T/c/projects/hfin.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/hfin.json"
git -C "$R" checkout -q master; printf '# Changelog\n\n## 1.0.0 (2026-01-01)\n\n- first\n' > "$R/CHANGELOG.md"
git -C "$R" commit -q -am "no unreleased heading" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
rstart 1.0.1 --hotfix --date 2026-05-06 >/dev/null 2>&1
m0=$(git -C "$R" rev-parse master)
out=$($REL finish 1.0.1 --hotfix 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the CHANGELOG.md of hotfix/1.0.1 has no entries under '## 1.0.1'" <<<"$out" && grep -q "record the entries under that heading on hotfix/1.0.1" <<<"$out" && ! grep -q "plan token" <<<"$out" \
  && ok "hotfix finish: an empty section of the version is refused at the plan, naming the file, the heading and the fix" || no "finish with the empty section: rc=$rc $out"
w=$($REL fix 1.0.1 --hotfix | sed -n 's/^worktree: //p')
printf '# Changelog\n\n## 1.0.1 (2026-05-06)\n\n- the fix\n\n## 1.0.0 (2026-01-01)\n\n- first\n' > "$w/CHANGELOG.md"; git -C "$w" commit -q -am "record the fix"
out=$($REL finish 1.0.1 --hotfix 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "changelog check (built in)" <<<"$out" && [ -n "$(tok <<<"$out")" ] && ok "hotfix finish: with an entry committed under the heading the plan is made, and says the check is built in" || no "finish with an entry: rc=$rc $out"
grep -qx "push: no, master and develop stay local (the repository has no origin)" <<<"$out" && ! grep -q ", push master" <<<"$out" && grep -q "^finish hotfix 1.0.1 of hfin: merge hotfix/1.0.1 into master with --no-ff" <<<"$out" && ok "the finish plan of a project with no origin does not say it pushes" || no "finish plan without origin says push: $out"
[ "$(git -C "$R" rev-parse master)" = "$m0" ] && ! git -C "$R" rev-parse -q --verify refs/tags/1.0.1 >/dev/null && ok "hotfix finish: the refusals changed nothing (master, no tag)" || no "the refused finish moved something"
$REL verify 1.0.1 --hotfix >/dev/null 2>&1; t=$(tok <<<"$out")
out=$($REL finish 1.0.1 --hotfix --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/1.0.1 >/dev/null && ok "hotfix finish: applied once the entry is there (tagged)" || no "finish apply: rc=$rc $out"
mk hnofile
git -C "$R" checkout -q master; git -C "$R" rm -q CHANGELOG.md; git -C "$R" commit -q -m "no changelog" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
rstart 0.1.1 --hotfix --date 2026-05-06 >/dev/null 2>&1
out=$($REL finish 0.1.1 --hotfix 2>&1); rc=$?
[ "$rc" = 0 ] && ! grep -q "changelog check" <<<"$out" && [ -n "$(tok <<<"$out")" ] && ok "hotfix finish: a branch with no CHANGELOG.md is not checked" || no "finish without a changelog: rc=$rc $out"

# --- the heading is added only for an unreleased template that carries {version}: any other layout whose master lacks it is refused for a hotfix too
mk nover
git -C "$R" checkout -q master; printf '# Changelog\n\n## [0.1.0] - 2026-01-01\n\n- first\n' > "$R/CHANGELOG.md"
git -C "$R" commit -q -am "no unreleased heading" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
out=$($REL start 0.1.1 --hotfix --allow-empty-notes 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "has no '## \[Unreleased\]' section to release. Fix: add one" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/hotfix/0.1.1 >/dev/null && ok "default layout: a master without '## [Unreleased]' is refused for a hotfix (add one), also with --allow-empty-notes" || no "default layout, no heading: rc=$rc $out"
jq '.release = {changelog: {unreleased: "## Next"}}' "$T/c/projects/nover.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/nover.json"
out=$($REL start 0.1.1 --hotfix 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "has no '## Next' section to release" <<<"$out" && ok "an unreleased template without {version}: a hotfix on a master without that heading is refused" || no "template without version: rc=$rc $out"

# --- where the added heading goes: above the first heading that follows the released template (any version and date), not above a `## Format` note, and
# not by a heading inside a fenced block; a file with no trailing newline keeps none; with no heading of the template it goes above the first of the level;
# --allow-empty-notes changes nothing on this path
mk place
jq '.release = {changelog: {unreleased: "## {version} (unreleased)", released: "## {version} ({date})"}}' "$T/c/projects/place.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/place.json"
git -C "$R" checkout -q master; printf '# Changelog\n\n## Format\n\nan entry is a bullet\n\n```\n## 9.9.9 (2020-01-01)\n```\n\n## 1.0.0 (2026-01-01)\n\n- first' > "$R/CHANGELOG.md"
git -C "$R" commit -q -am "a note above the sections, a fenced heading, no trailing newline" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
rstart 1.0.1 --hotfix --allow-empty-notes --date 2026-05-06 >/dev/null 2>&1
git -C "$R" show hotfix/1.0.1:CHANGELOG.md | cmp -s - <(printf '# Changelog\n\n## Format\n\nan entry is a bullet\n\n```\n## 9.9.9 (2020-01-01)\n```\n\n## 1.0.1 (2026-05-06)\n\n## 1.0.0 (2026-01-01)\n\n- first') \
  && ok "hotfix start: the heading goes above the first version section, not above '## Format' or a fenced heading; no trailing newline is added; --allow-empty-notes is the same" || no "placement: $(git -C "$R" show hotfix/1.0.1:CHANGELOG.md 2>&1)"
mk place2
jq '.release = {changelog: {unreleased: "## {version} (unreleased)", released: "## {version} ({date})"}}' "$T/c/projects/place2.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/place2.json"
git -C "$R" checkout -q master; printf '# Changelog\n\n## Notes\n\n- x\n' > "$R/CHANGELOG.md"; git -C "$R" commit -q -am "no version heading" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
rstart 1.0.1 --hotfix --date 2026-05-06 >/dev/null 2>&1
git -C "$R" show hotfix/1.0.1:CHANGELOG.md | cmp -s - <(printf '# Changelog\n\n## 1.0.1 (2026-05-06)\n\n## Notes\n\n- x\n') && ok "hotfix start: with no heading that follows the released template the heading goes above the first of its level" || no "fallback placement: $(git -C "$R" show hotfix/1.0.1:CHANGELOG.md 2>&1)"

# --- CRLF: a changelog with Windows line endings keeps them (the heading is added with the file's own newline, a renamed or inserted heading too), and
# a blank line of such a file under the new heading is not an entry for the finish check
mk crlf
jq '.release = {changelog: {unreleased: "## {version} (unreleased)", released: "## {version} ({date})"}}' "$T/c/projects/crlf.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/crlf.json"
git -C "$R" checkout -q master; printf '# Changelog\r\n\r\n## 1.0.0 (2026-01-01)\r\n\r\n- first\r\n' > "$R/CHANGELOG.md"
git -C "$R" commit -q -am "crlf" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
rstart 1.0.1 --hotfix --date 2026-05-06 >/dev/null 2>&1
git -C "$R" show hotfix/1.0.1:CHANGELOG.md | cmp -s - <(printf '# Changelog\r\n\r\n## 1.0.1 (2026-05-06)\r\n\r\n## 1.0.0 (2026-01-01)\r\n\r\n- first\r\n') && ok "CRLF changelog: the added heading uses CRLF and no line ending changes" || no "crlf added heading: $(git -C "$R" show hotfix/1.0.1:CHANGELOG.md 2>&1 | od -c | head -5)"
out=$($REL finish 1.0.1 --hotfix 2>&1); [ "$?" = 1 ] && grep -q "has no entries under '## 1.0.1'" <<<"$out" && ok "CRLF changelog: an empty section is refused by the finish check (a bare CR is not an entry)" || no "crlf finish: $out"
mk crlf2
git -C "$R" checkout -q master; printf '# Changelog\r\n\r\n## [Unreleased]\r\n\r\n### Added\r\n- a thing\r\n' > "$R/CHANGELOG.md"
git -C "$R" commit -q -am "crlf" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
rstart 0.1.1 --hotfix --date 2026-05-06 >/dev/null 2>&1
git -C "$R" show hotfix/0.1.1:CHANGELOG.md | cmp -s - <(printf '# Changelog\r\n\r\n## [Unreleased]\r\n\r\n## [0.1.1] - 2026-05-06\r\n\r\n### Added\r\n- a thing\r\n') && ok "CRLF changelog, default layout: the released heading is inserted with CRLF and nothing else changes" || no "crlf default layout: $(git -C "$R" show hotfix/0.1.1:CHANGELOG.md 2>&1 | od -c | head -8)"

# --- the allow-list of a dry run (QARGI_DRY=1): g and ghq pass what reads and end the verb with 70 on anything else; the writing helpers stop; without the
# variable everything passes through. The functions are the ones of lib/gitflow.sh, run as they are.
mk dry
ROOTD=${DA%/bin/qargi}
git -C "$R" remote add origin "$T/dry-origin.git" 2>/dev/null; git init -q --bare "$T/dry-origin.git"
printf '#!/usr/bin/env bash\necho "$*" >> "%s/ghq.log"\n' "$T" > "$T/ghstub"; chmod +x "$T/ghstub"
# dryrun CMD ARGS...: the command (g or ghq, or a helper) of lib/gitflow.sh in a shell of its own, with a dry run on when DRY is set; prints its status
dryrun() {
  DRYV=${DRY:-} bash -c '. "$1/lib/lib.sh"; . "$1/lib/gitflow.sh"; REPO=$2; GH=$3; PROJ=app; shift 3; [ -z "$DRYV" ] || export QARGI_DRY=1; "$@"' x "$ROOTD" "$R" "$T/ghstub" "$@" >/dev/null 2>"$T/dry.err" </dev/null
  echo $?
}
ensure=''
for form in "rev-parse HEAD" "rev-list --count HEAD" "merge-base HEAD HEAD" "log -1" "show HEAD" "diff --stat" "diff-tree HEAD" "cat-file -t HEAD" "ls-tree HEAD" "for-each-ref" \
            "ls-remote origin" "describe --always" "name-rev HEAD" "check-ref-format refs/heads/x" "status" "config --get user.name" "config --get-all user.name" "remote get-url origin" \
            "branch --show-current" "branch --list" "tag --list" "worktree list" "symbolic-ref HEAD" "symbolic-ref -q --short HEAD"; do
  rc=$(DRY=1 dryrun g $form)
  [ "$rc" != 70 ] && ! grep -q "reached in a dry run" "$T/dry.err" || { no "dry run: g $form was refused: rc=$rc $(cat "$T/dry.err")"; ensure=bad; }
done
[ -z "$ensure" ] && ok "a dry run passes the reading forms of g: rev-parse, rev-list, merge-base, log, show, diff, diff-tree, cat-file, ls-tree, for-each-ref, ls-remote, describe, name-rev, check-ref-format, status and the listed forms of config, remote, branch, tag, worktree, symbolic-ref"
before=$({ git -C "$R" for-each-ref; git -C "$R" worktree list; git -C "$R" config --list --local; cat "$R/.git/HEAD"; } | md5sum); ensure=''
for form in "push origin master" "fetch origin" "update-ref refs/heads/zz HEAD" "commit --allow-empty -m x" "merge HEAD" "worktree add $T/zz-wt" "config user.name x" "config --unset user.name" "branch -d develop" \
            "branch zz" "tag zz" "tag -d zz" "symbolic-ref HEAD refs/heads/zz" "symbolic-ref -d HEAD" "remote add other /nowhere" "reset --hard" "frobnicate" "checkout -b zz" "stash" "gc" "worktree prune"; do
  rc=$(DRY=1 dryrun g $form)
  [ "$rc" = 70 ] && grep -q "defect: git ${form%% *}.* was reached in a dry run" "$T/dry.err" || { no "dry run: g $form was not refused with 70: rc=$rc $(cat "$T/dry.err")"; ensure=bad; }
done
[ -z "$ensure" ] && ok "a dry run ends the verb with 70 on push, fetch, update-ref, commit, merge, worktree add, config NAME VALUE, branch -d, tag NAME, an unknown subcommand and the rest, naming the subcommand"
[ "$before" = "$({ git -C "$R" for-each-ref; git -C "$R" worktree list; git -C "$R" config --list --local; cat "$R/.git/HEAD"; } | md5sum)" ] && ok "and none of them changed the repository" || no "a refused form changed the repository"
ensure=''
for form in "push origin develop" "fetch origin" "tag zz-open" "update-ref refs/heads/zz-open HEAD" "branch zz-open2"; do
  rc=$(dryrun g $form)
  [ "$rc" != 70 ] || { no "without a dry run g $form was refused: $(cat "$T/dry.err")"; ensure=bad; }
done
git -C "$R" rev-parse -q --verify refs/tags/zz-open >/dev/null && git -C "$R" rev-parse -q --verify refs/heads/zz-open >/dev/null && [ -z "$ensure" ] && ok "without QARGI_DRY=1 g is plain git: the writing forms pass through" || no "g without a dry run: $ensure"
: > "$T/ghq.log"; ensure=''
for form in "auth status" "repo view" "pr view 1" "pr list" "pr checks 1" "release view v1" "release list" "-R acme/x pr list --head b" "--repo acme/x release view v1"; do
  rc=$(DRY=1 dryrun ghq $form)
  [ "$rc" = 0 ] || { no "dry run: ghq $form was refused: rc=$rc $(cat "$T/dry.err")"; ensure=bad; }
done
[ -z "$ensure" ] && [ "$(wc -l < "$T/ghq.log")" = 9 ] && ok "a dry run passes the reading forms of ghq: auth status, repo view, pr view, pr list, pr checks, release view, release list (after -R or --repo)" || no "ghq reading forms: $ensure $(cat "$T/ghq.log")"
: > "$T/ghq.log"; ensure=''
for form in "release create v1" "pr create --base master" "api repos/acme/x" "pr merge 1" "-R acme/x pr close 1" "-R" "issue list" "auth login"; do
  rc=$(DRY=1 dryrun ghq $form)
  [ "$rc" = 70 ] && grep -q "defect: gh .* was reached in a dry run" "$T/dry.err" || { no "dry run: ghq $form was not refused with 70: rc=$rc $(cat "$T/dry.err")"; ensure=bad; }
done
[ -z "$ensure" ] && [ ! -s "$T/ghq.log" ] && ok "a dry run ends the verb with 70 on gh release create, pr create, api and the rest, and gh is not run" || no "ghq refused forms: $ensure $(cat "$T/ghq.log")"
ensure=''; for form in "release create v1" "pr create --base master" "api repos/acme/x"; do rc=$(dryrun ghq $form); [ "$rc" = 0 ] || ensure=bad; done
[ -z "$ensure" ] && [ "$(wc -l < "$T/ghq.log")" = 3 ] && ok "without QARGI_DRY=1 ghq is plain gh" || no "ghq without a dry run: $ensure $(cat "$T/ghq.log")"
# a refused call inside a command substitution ends the verb too (the exit of a subshell would end only the subshell): at once by the USR1 trap of dry_on, and where the caller blocks
# or ignores that signal, by the mark of the run at the next g, ghq or token and in the exit trap. dryon runs its text after dry_on in a shell of its own, with USR1 as SIG says and an
# empty temporary directory, which must be empty again: LEFT names what stayed.
sigcall() { python3 -c 'import os, signal, sys
if sys.argv[1] == "blocked": signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGUSR1])
if sys.argv[1] == "ignored": signal.signal(signal.SIGUSR1, signal.SIG_IGN)
os.execvp(sys.argv[2], sys.argv[2:])' "$@"; }
dryon() {
  rm -rf "$T/dm"; mkdir "$T/dm"
  out=$(TMPDIR=$T/dm sigcall "${SIG:-free}" bash -c '. "$1/lib/lib.sh"; . "$1/lib/gitflow.sh"; REPO=$2; GH=$3; PROJ=app TOOLD=$1; dry_on; eval "$4"' x "$ROOTD" "$R" "$T/ghstub" "$1" 2>&1); rc=$?
  LEFT=$(ls -A "$T/dm")
}
for SIG in free blocked ignored; do
  ensure=''
  for c in "git push origin|g push origin master" "gh api x|ghq api x" "audit_log|dry_stop audit_log" "git push origin|g push origin master 2>/dev/null"; do
    for next in 'g rev-parse HEAD >/dev/null' 'ghq pr list' 'echo "plan token: $(echo p | plan_token)"; dry_go' 'exit 0'; do
      dryon "x=\$(${c#*|}; echo no); echo continued; $next; echo further"
      [ "$rc" = 70 ] && [ -z "$LEFT" ] && ! grep -q 'further\|plan token: [0-9a-f]' <<<"$out" && { [ "$SIG" != free ] || ! grep -q continued <<<"$out"; } \
        && [ "$(tail -n 1 <<<"$out")" = "qargi: defect: the dry run is void, it reached ${c%%|*}: do not use what it printed" ] || { no "USR1 $SIG, ${c#*|}, then $next: rc=$rc left=$LEFT $out"; ensure=bad; }
    done
  done
  [ -z "$ensure" ] && ok "USR1 $SIG: a refused git, gh or writing helper in a command substitution ends the dry run with 70 before the next read, gh call or token, names what was reached, and leaves no file"
done
SIG=blocked
dryon 'ls "$TMPDIR" | wc -l; dry_go; [ -z "$(env | grep DRY_MARK)" ] && echo kept; exit 0'; [ "$rc" = 0 ] && [ "$out" = $'1\nkept' ] && [ -z "$LEFT" ] && ok "the mark is one file of the temporary directory, no child gets its name, and it is gone at the end" || no "the mark: rc=$rc left=$LEFT $out"
dryon 'x=$(dry_stop ""); exit 0'; [ "$rc" = 70 ] && [ -z "$LEFT" ] && [ "$(tail -n 1 <<<"$out")" = "qargi: defect: the dry run is void, it reached a command that gave no name: do not use what it printed" ] && ok "a refused helper that gives no name voids the dry run" || no "no name: rc=$rc left=$LEFT $out"
dryon 'rm "$DRY_MARK"; g rev-parse HEAD; echo further'; [ "$rc" = 70 ] && ! grep -q further <<<"$out" && grep -q "the dry run is void" <<<"$out" && ok "a mark that is gone voids the dry run" || no "mark removed: rc=$rc $out"
dryon 'x=$(trap "" XFSZ; ulimit -f 0; g push origin master); g rev-parse HEAD; echo further'; [ "$rc" = 70 ] && [ -z "$LEFT" ] && ! grep -q further <<<"$out" && grep -q "it reached a command whose name could not be kept" <<<"$out" && ok "a mark that cannot be written voids the dry run" || no "mark not written: rc=$rc left=$LEFT $out"
out=$(TMPDIR=$T/none bash -c '. "$1/lib/lib.sh"; . "$1/lib/gitflow.sh"; dry_on; echo further' x "$ROOTD" 2>&1); rc=$?
[ "$rc" = 1 ] && ! grep -q further <<<"$out" && grep -q "a dry run does not start without one" <<<"$out" && ok "a dry run whose mark cannot be made ends at once" || no "no mark: rc=$rc $out"
# a dry run that a dry run starts: each has its own mark
inner='bash -c '\''. "$1/lib/lib.sh"; . "$1/lib/gitflow.sh"; REPO=$2; dry_on; eval "$3"'\'' x "$TOOLD" "$REPO"'
dryon "$inner 'x=\$(g push origin master); g rev-parse HEAD; echo inner-on'; echo \"inner \$?\"; g rev-parse HEAD >/dev/null; echo outer-on; exit 0"
[ "$rc" = 0 ] && [ -z "$LEFT" ] && grep -qx "inner 70" <<<"$out" && grep -qx outer-on <<<"$out" && ! grep -q inner-on <<<"$out" && ok "a void dry run inside a dry run ends with 70 for its caller, whose own goes on" || no "nested, inner void: rc=$rc left=$LEFT $out"
dryon "x=\$(g push origin master); $inner 'g rev-parse HEAD >/dev/null; echo inner-on; exit 0'; echo \"inner \$?\"; g rev-parse HEAD; echo outer-on"
[ "$rc" = 70 ] && [ -z "$LEFT" ] && grep -qx "inner 0" <<<"$out" && ! grep -q outer-on <<<"$out" && ok "a dry run that passes inside a void one does not clear it" || no "nested, outer void: rc=$rc left=$LEFT $out"
# a normal run: no mark is made, and one that the environment names is not read
rm -rf "$T/dm"; mkdir "$T/dm"
out=$(TMPDIR=$T/dm DRY_MARK=$T/none DRY_TRAP=1 bash -c '. "$1/lib/lib.sh"; . "$1/lib/gitflow.sh"; REPO=$2; echo "mark=$DRY_MARK$DRY_TRAP"; g rev-parse HEAD >/dev/null && dry_stop x && echo p | plan_token; ls -A "$TMPDIR"' x "$ROOTD" "$R" 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(head -n 1 <<<"$out")" = mark= ] && [ "$(wc -l <<<"$out")" = 2 ] && ok "a normal run neither makes nor reads a mark" || no "normal run: rc=$rc $out"
# the helpers that write stop in a dry run, before they take a lock or make a file
S2=$T/s2; mkdir -p "$S2"; ensure=''
dh() { DRY=1 DA_NOSETUP=1 QARGI_STATE=$S2 dryrun "$@"; }
for h in journal_line intent_write intent_update move_ref wcommit; do
  case $h in
    journal_line) rc=$(dh journal_line "$R" refs/heads/x "" abc test:verb "");;
    intent_write) rc=$(dh intent_write k '{}');;
    intent_update) rc=$(dh intent_update k '.a = 1');;
    move_ref) rc=$(dh move_ref refs/heads/zz HEAD "");;
    wcommit) rc=$(dh wcommit -m x);;
  esac
  [ "$rc" = 70 ] && grep -q "defect: $h was reached in a dry run" "$T/dry.err" || { no "dry run: $h was not stopped with 70: rc=$rc $(cat "$T/dry.err")"; ensure=bad; }
done
[ -z "$ensure" ] && [ -z "$(ls -A "$S2")" ] && ok "journal_line, intent_write, intent_update, move_ref and wcommit stop with 70 in a dry run, naming the helper, and make no file" || no "write helpers in a dry run: $ensure $(ls -A "$S2")"

# --- bump_worktree: the temporary worktree of the plan of release start is removed by the exit trap, whatever ends the verb, so .git/worktrees is what it was
wtl() { ls -A "$R/.git/worktrees" 2>/dev/null | paste -sd' '; git -C "$R" worktree list | md5sum; }
# none_in DIR PATTERN: nothing in DIR matches PATTERN. DIR is a literal directory (the pattern stays out of its path: "[sq]*odd" in a TMPDIR would make
# `! compgen -G "$DIR/PATTERN"` true whatever DIR holds); a DIR that cannot be entered is not "none"
none_in() { (cd -- "$1" 2>/dev/null && ! compgen -G "$2" >/dev/null); }
PATD=$T/'[sq]*odd'; mkdir -p "$PATD/release-wt.left" "$PATD/empty"
{ ! none_in "$PATD" 'release-wt.*' && none_in "$PATD/empty" 'release-wt.*' && ! none_in "$T/no-such-dir" 'release-wt.*'; } \
  && ok "none_in sees a leftover under a path with pattern characters, and a directory that is not there is not 'none'" || no "none_in is vacuous under a pattern path"
nerr=$(none_in "$T/no-such-dir" 'release-wt.*' 2>&1 >/dev/null)
[ -z "$nerr" ] && ok "none_in of a directory that is not there says nothing on standard error" || no "none_in prints for a missing directory: $nerr"
mk bump
jq '.release = {preflight: ["false"]}' "$T/c/projects/bump.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/bump.json"
before=$(wtl); out=$($REL start 0.2.0 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "release.preflight failed" <<<"$out" && [ "$before" = "$(wtl)" ] && none_in "$T/s" 'release-wt.*' && ok "a refusal in the worktree of the plan leaves no worktree: .git/worktrees and git worktree list are as they were" || no "refused start left a worktree: rc=$rc $out; $(wtl)"
jq 'del(.release)' "$T/c/projects/bump.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/bump.json"
before=$(wtl); out=$($REL start 0.2.0 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$before" = "$(wtl)" ] && none_in "$T/s" 'release-wt.*' && ok "a plan that passes leaves no worktree either" || no "plan left a worktree: rc=$rc $out; $(wtl)"

# --- --dry-run of release start, release push and release fix --push: the plan and the refusals the apply would meet, and nothing changed (refs of the repository and of origin, the
# worktrees, the state directory with its files, the audit log)
dsnap() { { git -C "$R" for-each-ref; [ -z "${O:-}" ] || git -C "$O" for-each-ref; ls -A "$R/.git/worktrees" 2>/dev/null; git -C "$R" worktree list; find "$T/s" | sort; find "$T/s" -type f -exec md5sum {} + 2>/dev/null | sort -k2; } | md5sum; }
lastline() { tail -n 1 "$T/do"; }
mk d1 with-origin
before=$(dsnap); $REL start 0.2.0 --date 2026-03-04 --dry-run >"$T/do" 2>"$T/de"; rc=$?
[ "$rc" = 0 ] && [ "$(lastline)" = "dry-run: 0 would refuse; nothing was changed" ] && grep -q "^invalidated by: project, kind, branch, base, head, version, date, files$" "$T/do" && [ "$before" = "$(dsnap)" ] && [ ! -s "$T/de" ] \
  && ok "start --dry-run: the plan, what invalidates it, 'dry-run: 0 would refuse; nothing was changed', exit 0; the repository, origin and the state directory are byte-identical" || no "start dry run: rc=$rc $(cat "$T/do" "$T/de")"
dt=$(tok < "$T/do"); plain=$($REL start 0.2.0 --date 2026-03-04 2>&1)
[ -n "$dt" ] && [ "$dt" = "$(tok <<<"$plain")" ] && ok "the token of the dry run is the plain plan's" || no "dry token $dt, plain: $plain"
[ -z "$(ls -A "$R/.git/worktrees" 2>/dev/null)" ] && ok "the worktree the plan builds its bump commit in is gone: .git/worktrees is empty" || no "worktrees left: $(ls -A "$R/.git/worktrees")"
before=$(dsnap); $REL start 0.2.0 --date 2026-03-04 --dry-run --plan "$dt" >"$T/do" 2>"$T/de"; rc=$?
[ "$rc" = 0 ] && grep -q "the plan $dt is the one shown: the apply of start would go on" "$T/do" && [ "$(lastline)" = "dry-run: 0 would refuse; nothing was changed" ] && [ "$before" = "$(dsnap)" ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null \
  && ok "with the token that was shown the dry run says the apply would go on, and creates nothing" || no "dry run with the token: rc=$rc $(cat "$T/do" "$T/de")"
before=$(dsnap); $REL start 0.2.0 --date 2026-03-05 --dry-run --plan "$dt" >"$T/do" 2>"$T/de"; rc=$?
[ "$rc" = 1 ] && head -1 "$T/de" | grep -q '^qargi-refusal/1 {"code":"plan-stale","exit":1,"verb":"start".*"detail":"dry=1 moved=date token=' && grep -q "refused \[plan-stale\] .*moved: date" "$T/de" && [ "$(lastline)" = "dry-run: 1 would refuse; nothing was changed" ] && [ "$before" = "$(dsnap)" ] \
  && ok "a token that is not the plan's: plan-stale names the label that moved (date), dry=1 comes first in the detail, the last line counts 1, exit 1" || no "dry run, stale: rc=$rc $(cat "$T/do" "$T/de")"

mk d2 with-origin
git -C "$R" update-ref refs/heads/develop "$(git -C "$R" commit-tree -p develop -m x 'develop^{tree}')"
before=$(dsnap); $REL start 0.2.0 --dry-run >"$T/do" 2>"$T/de"; rc=$?
[ "$rc" = 1 ] && grep -q "the whole suite has no passing run at the head of develop" "$T/de" && [ "$(lastline)" = "dry-run: 1 would refuse; nothing was changed" ] && [ "$before" = "$(dsnap)" ] && ok "start --dry-run of a develop that did not pass verify: the refusal, '1 would refuse', exit 1, nothing changed" || no "dry run, refused: rc=$rc $(cat "$T/do" "$T/de")"
mk d2b
out=$($REL start 0.2.0 --dry-run --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "--approved with --dry-run applies nothing" || no "dry run with --approved: rc=$rc $out"
for v in status verify finish; do out=$($REL $v 0.2.0 --dry-run 2>&1); [ "$?" = 2 ] && grep -q "belongs to release start, release push and release fix --push" <<<"$out" || no "--dry-run on $v: $out"; done
out=$($REL fix 0.2.0 --dry-run 2>&1); [ "$?" = 2 ] && ok "--dry-run belongs to start, push and fix --push only" || no "--dry-run on fix: $out"

# a TERM while the worktree of the plan exists: the exit trap removes it, and no last line is printed (the status is 143)
mk d4 with-origin
# the preflight makes a mark, then waits (a poll, at most three seconds) for the release flag, so the worktree of the plan exists while the verb is stopped
jq --arg m "$T/dmark" --arg g "$T/dgo" '.release = {preflight: ["sh", "-c", "touch " + $m + "; i=0; while [ ! -e " + $g + " ] && [ $i -lt 30 ]; do sleep 0.1; i=$((i + 1)); done"]}' "$T/c/projects/d4.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/d4.json"
rm -f "$T/dmark" "$T/dgo"; before=$(dsnap)
$REL start 0.2.0 --dry-run >"$T/do" 2>"$T/de" & dpid=$!
wait_until '[ -e "$T/dmark" ]' 10 && kill -TERM "$dpid"; : > "$T/dgo"; wait "$dpid"; rc=$?
[ "$rc" = 143 ] && [ "$before" = "$(dsnap)" ] && ! grep -q '^dry-run:' "$T/do" && ok "a run ended by TERM while its worktree exists leaves .git/worktrees, git worktree list and the state directory as they were" || no "TERM: rc=$rc $(cat "$T/do" "$T/de"); $(ls -A "$R/.git/worktrees")"

# push
mk d5 with-origin
rstart 0.2.0 --date 2026-03-04 >/dev/null 2>&1 || no "(setup) start d5"
: > "$T/gh.log"; before=$(dsnap); $REL push 0.2.0 --dry-run >"$T/do" 2>"$T/de"; rc=$?
[ "$rc" = 0 ] && [ "$(lastline)" = "dry-run: 0 would refuse; nothing was changed" ] && grep -q "^invalidated by: project, branch, head, push-dest, pull-request$" "$T/do" && [ "$before" = "$(dsnap)" ] && ! grep -q "pr create" "$T/gh.log" && [ -z "$(git -C "$O" for-each-ref refs/heads/release)" ] \
  && ok "push --dry-run: the plan, what invalidates it, '0 would refuse'; nothing is pushed, no pull request is created, nothing changed" || no "push dry run: rc=$rc $(cat "$T/do" "$T/de")"
pt=$(tok < "$T/do"); [ "$pt" = "$($REL push 0.2.0 | tok)" ] && ok "the token of the dry run is the plain plan's" || no "push dry token"
before=$(dsnap); $REL push 0.2.0 --dry-run --plan "$pt" >"$T/do" 2>"$T/de"; rc=$?
[ "$rc" = 0 ] && grep -q "the plan $pt is the one shown: the apply of push would go on" "$T/do" && grep -q "not asked in a dry run: gh pr create" "$T/do" && [ "$before" = "$(dsnap)" ] && ! grep -q "pr create" "$T/gh.log" && ok "with the plan's token the dry run says the push would go on, and does not push" || no "push dry run with the token: rc=$rc $(cat "$T/do" "$T/de")"
before=$(dsnap); $REL push 0.2.0 --dry-run --plan abcdef012345 >"$T/do" 2>"$T/de"; rc=$?
[ "$rc" = 1 ] && grep -q '"code":"plan-stale".*"detail":"dry=1 moved=unrecorded' "$T/de" && [ "$(lastline)" = "dry-run: 1 would refuse; nothing was changed" ] && [ "$before" = "$(dsnap)" ] && ok "push --dry-run with a token that was never planned: plan-stale, unrecorded" || no "push dry run, stale: rc=$rc $(cat "$T/do" "$T/de")"
# the same fixture as the cut test: a commit outside the cut's paths, reported by fix --push --dry-run
mk d6 with-origin
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); dct=$(tok <<<"$out"); $REL plan 0.2.0 --date 2026-03-04 --plan "$dct" --approved "go ahead" >/dev/null 2>&1; $REL start 0.2.0 --plan "$dct" >/dev/null 2>&1
w=$($REL fix 0.2.0 | sed -n 's/^worktree: //p'); echo fix > "$w/fix.txt"; git -C "$w" add fix.txt && git -C "$w" commit -q -m "a fix"; fx=$(git -C "$R" rev-parse --short=7 release/0.2.0)
before=$(dsnap); $REL fix 0.2.0 --push --dry-run --plan "$dct" >"$T/do" 2>"$T/de"; rc=$?
[ "$rc" = 1 ] && head -1 "$T/de" | grep -q "^qargi-refusal/1 {\"code\":\"cut-fix-outside\",\"exit\":1,\"verb\":\"release push\".*\"detail\":\"dry=1 commits=$fx\"" && [ "$(lastline)" = "dry-run: 1 would refuse; nothing was changed" ] && [ "$before" = "$(dsnap)" ] && [ -z "$(git -C "$O" for-each-ref refs/heads/release)" ] \
  && ok "release fix --push --dry-run over a commit outside the cut's paths reports cut-fix-outside with the commit, and pushes nothing" || no "fix --push dry run: rc=$rc $(cat "$T/do" "$T/de")"

# --- the identity of an anonymous cut is the instance id of this qargi state: the approval makes the instance file and records the id, which status --json says too;
# a state that moved (a copy made for another machine) refuses the approval with marshal-instance-moved and records nothing
mk anoncut with-origin
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); at=$(tok <<<"$out")
$REL plan 0.2.0 --date 2026-03-04 --plan "$at" --approved "ship it" >/dev/null 2>&1
rec=$T/s/release/anoncut-0.2.0.cut.json
inst=$($DA marshal status --json --no-write 2>/dev/null | jq -r '.instance // empty')
[ -n "$inst" ] && [ "$(jq -r '.lead.id' "$rec" 2>/dev/null)" = "$inst" ] && [[ $inst =~ ^[0-9a-f]{32}$ ]] && ok "an anonymous approval records the instance id of this state as the lead (the instance of marshal status --json)" || no "SPEC anonymous cut lead: record $(jq -c .lead "$rec" 2>&1), status instance '$inst'"
out=$($REL start 0.2.0 --plan "$at" 2>&1); rc=$?
[ "$rc" = 0 ] && ok "the anonymous lead runs a step under its own cut" || no "SPEC anonymous step: rc=$rc $out"
mk movedcut with-origin
out=$($REL plan 0.2.0 --date 2026-03-04 2>&1); mt=$(tok <<<"$out")
jq '.bind = "0123456789abcdef"' "$T/s/marshal/instance.json" > "$T/inst.tmp" && cp "$T/inst.tmp" "$T/s/marshal/instance.json"
out=$($REL plan 0.2.0 --date 2026-03-04 --plan "$mt" --approved "ship it" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"marshal-instance-moved","exit":1' <<<"$out" && grep -q "made on another machine" <<<"$out" && [ ! -e "$T/s/release/movedcut-0.2.0.cut.json" ]; } && ok "in a state that moved the approval refuses marshal-instance-moved and records no cut" || no "SPEC moved state at the approval: rc=$rc $out"
out=$(QARGI_LEAD=lead-m $REL plan 0.2.0 --date 2026-03-04 --plan "$mt" --approved "ship it" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '"code":"marshal-instance-moved"' <<<"$out" && ok "a named lead is refused the same way: the state decides, not the label" || no "SPEC moved state, named lead: rc=$rc $out"
rm -f "$T/s/marshal/instance.json"
out=$(QARGI_LEAD=lead-n $REL plan 0.2.0 --date 2026-03-04 --plan "$mt" --approved "ship it" 2>&1); rc=$?
[ "$rc" = 0 ] && ok "with the instance file removed the approval goes on" || no "SPEC approval after the owner removed the instance file: rc=$rc $out"

# --- the changelog of the merges of finish: release start puts the dated heading above the categories develop still has under the unreleased heading, and the
# union driver keeps the entries both sides add at one place, so an entry develop makes during the release lands under the dated heading on develop. The section of
# the version on develop and master is the tag's: develop's entries go back under the unreleased heading, anything else refuses with nothing changed
clsetup() { # NAME [noeol|spaces]: a repository with origin whose master and develop have .gitattributes (CHANGELOG.md merge=union) and a Fixed category; release 0.2.0
  # started. noeol ends at the last bullet; spaces adds an unterminated line of two spaces.
  mk "$1" with-origin
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" develop
  echo 'CHANGELOG.md merge=union' > "$w/.gitattributes"
  printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a thing\n\n### Fixed\n- a fix\n' > "$w/CHANGELOG.md"
  [ "${2:-}" != noeol ] || truncate -s -1 "$w/CHANGELOG.md"
  [ "${2:-}" != spaces ] || printf '  ' >> "$w/CHANGELOG.md"
  git -C "$w" add -A && git -C "$w" commit -q -m "a Fixed category"; git -C "$R" worktree remove --force "$w"
  git -C "$R" update-ref refs/heads/master develop; git -C "$R" push -q origin master develop
  $REL verify 0.2.0 >/dev/null 2>&1; rstart 0.2.0 --date 2026-03-04 >/dev/null 2>&1 || no "(setup) start $1"
}
cledit() { # BRANCH AWK: one commit on BRANCH that rewrites CHANGELOG.md through the awk program
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"
  awk "$2" "$w/CHANGELOG.md" > "$w/CL.new" && mv "$w/CL.new" "$w/CHANGELOG.md"; git -C "$w" commit -q -am "changelog on $1"; git -C "$R" worktree remove --force "$w"
}
after() { printf '{ print } $0 == "%s" { print "%s" }' "$1" "$2"; }   # the awk program that adds the line $2 after the line $1
rpush() { local t; t=$($REL push 0.2.0 | tok); $REL push 0.2.0 --plan "$t" --approved go >/dev/null 2>&1 || no "(setup) push of $QARGI_PROJECT"; }
sect() { git -C "$R" show "$1:CHANGELOG.md" > "$T/cl.sect"; bash "$LIBD/changelog_section.sh" 0.2.0 "$T/cl.sect"; }   # the section of 0.2.0 at REF
unrel() { git -C "$R" show "$1:CHANGELOG.md" | sed -n '/^## \[Unreleased\]$/,/^## \[0\.2\.0\]/p' | tr '\n' '|'; }   # the unreleased section at REF, one line
# the local branches and tags, origin, the bookkeeping files of the merges and the intent records (the fetch of the apply moves the remote-tracking refs before any check)
clsnap() { { git -C "$R" for-each-ref refs/heads refs/tags; git -C "$O" for-each-ref; ls -A "$T/s/conflicts" "$T/s/finish-intent" 2>/dev/null; } | md5sum; }
# the same place: develop appends at the end of Fixed, the release fix comes after the same bullet
clsetup clmove
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; cledit develop "$(after '- a fix' '- a develop fix')"; s0=$(git -C "$R" rev-parse develop); rpush
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(sect develop)" = "$(sect 0.2.0)" ] && [ "$(sect 0.2.0 | tr '\n' '|')" = "### Added|- a thing||### Fixed|- a fix|- a release fix|" ] && [ "$(sect master)" = "$(sect 0.2.0)" ] \
  && ok "finish: develop appends at the end of Fixed and the release fix after the same bullet: the section of 0.2.0 on develop and master is the tag's" || no "same-place entries: rc=$rc $out; develop: $(git -C "$R" show develop:CHANGELOG.md)"
[ "$(unrel develop)" = "## [Unreleased]||### Fixed|- a develop fix||## [0.2.0] - 2026-03-04|" ] && [ "$(git -C "$R" show develop:CHANGELOG.md | grep -cx -- '- a develop fix')" = 1 ] \
  && grep -q "^note: the merge into develop put entries of develop under the heading of 0.2.0" <<<"$out" && grep -q "^  ### Fixed: - a develop fix$" <<<"$out" \
  && ok "and the develop entry is under the unreleased heading, in its category, once; finish names it" || no "the develop entry: $(unrel develop) $out"
[ "$(git -C "$R" rev-list --parents -n 1 develop | cut -d' ' -f2-)" = "$s0 $(git -C "$R" rev-parse '0.2.0^{commit}')" ] && [ "$(git -C "$O" rev-parse develop)" = "$(git -C "$R" rev-parse develop)" ] \
  && [ "$(git -C "$R" log -1 --format=%s develop)" = "Merge tag '0.2.0' into develop" ] && ok "develop is the merge of the tag, as before, and origin has it" || no "the develop merge: $(git -C "$R" log -1 --format='%P %s' develop)"
# a release whose merge leaves the section as it is: nothing moves, and develop's changelog is the tag's
clsetup clsame
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; rpush
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && ! grep -q "^note: the merge into develop put entries" <<<"$out" && [ "$(git -C "$R" show develop:CHANGELOG.md)" = "$(git -C "$R" show 0.2.0:CHANGELOG.md)" ] \
  && ok "a release with no entry of develop in the section: finish moves nothing and develop's changelog is the tag's" || no "no such case: rc=$rc $out"
# a finish cut off after its push, resumed: the moved entries are pushed with it, and the resume changes nothing more
clsetup clres
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; cledit develop "$(after '- a fix' '- a develop fix')"; rpush
t=$($REL finish 0.2.0 | tok); out=$(PATH=$T/shim:$PATH PUSH_LIE=1 $REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
irec=$T/s/finish-intent/clres-release-0.2.0.json; ns=$(jq -r '.refs[1].new' "$irec" 2>/dev/null)
[ "$rc" != 0 ] && [ -f "$irec" ] && [ "$(git -C "$O" rev-parse develop)" = "$ns" ] && [ "$(git -C "$O" show develop:CHANGELOG.md | sed -n '/^## \[Unreleased\]$/,/^## \[0\.2\.0\]/p' | tr '\n' '|')" = "## [Unreleased]||### Fixed|- a develop fix||## [0.2.0] - 2026-03-04|" ] \
  && ok "a finish cut off after its push: origin's develop has the entry under the unreleased heading" || no "cut-off finish: rc=$rc $out"
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "was cut off" <<<"$out" && ! grep -q "^note: the merge into develop put entries" <<<"$out" && [ "$(git -C "$R" rev-parse develop)" = "$ns" ] && [ ! -e "$irec" ] && [ "$(sect develop)" = "$(sect 0.2.0)" ] \
  && ok "the resumed finish moves develop to the merge the push made and changes nothing more" || no "resumed finish: rc=$rc $out"
# develop removes an entry the release carries: that cannot be moved, so finish refuses before anything is tagged or pushed, and again the same way
clsetup clref
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; cledit develop '$0 != "- a thing" { print }'; rpush
t=$($REL finish 0.2.0 | tok); before=$(clsnap); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the merge of tag 0.2.0 into develop gives the section of 0.2.0 in CHANGELOG.md other lines than the tag has" <<<"$out" && grep -q "^  missing: - a thing$" <<<"$out" \
  && grep -q "then plan the finish again" <<<"$out" && [ "$before" = "$(clsnap)" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "develop removed an entry of the release: finish refuses, names the line and the remedy; no ref, tag, record or bookkeeping file changed" || no "refused merge: rc=$rc $out"
out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "^  missing: - a thing$" <<<"$out" && [ "$before" = "$(clsnap)" ] && ok "and run again it refuses the same way, with nothing changed" || no "refused again: rc=$rc $out"
# the master side: master has an entry the release lacks, which the merge puts into the section: finish refuses, nothing changed
clsetup clmaster
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; cledit master "$(after '- a thing' '- only on master')"; rpush
t=$($REL finish 0.2.0 | tok); before=$(clsnap); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the merge of release/0.2.0 into master gives the section of 0.2.0 in CHANGELOG.md other lines than release/0.2.0 has" <<<"$out" && grep -q "^  added:   - only on master$" <<<"$out" \
  && [ "$before" = "$(clsnap)" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "master's merge would change the section the tag carries: finish refuses, nothing changed" || no "master side: rc=$rc $out"
# blank lines are notes too: master removes the blank line between two categories, which the merge carries into the released section; the tag would not carry it
clsetup clblank
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; cledit master '!(prev == "- a thing" && $0 == "") { print } { prev = $0 }'; rpush
t=$($REL finish 0.2.0 | tok); before=$(clsnap); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q "the merge of release/0.2.0 into master gives the section of 0.2.0 in CHANGELOG.md other lines than release/0.2.0 has (the merge changes the blank lines" <<<"$out" \
  && [ "$before" = "$(clsnap)" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && ok "a blank line master's merge removes from the section refuses the finish, nothing changed" || no "master blank line: rc=$rc $out"
# develop adds an entry of two paragraphs where the release adds one: it goes back under the unreleased heading whole
clsetup clpara
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; cledit develop '{ print } $0 == "- a fix" { print "- a develop fix"; print ""; print "  its second paragraph" }'; rpush
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(sect develop)" = "$(sect 0.2.0)" ] && [ "$(unrel develop)" = "## [Unreleased]||### Fixed|- a develop fix||  its second paragraph||## [0.2.0] - 2026-03-04|" ] \
  && grep -q "^  ### Fixed: - a develop fix$" <<<"$out" && ok "an entry of develop of two paragraphs is moved whole, and the section on develop is the tag's" || no "two-paragraph develop entry: rc=$rc $out; develop: $(git -C "$R" show develop:CHANGELOG.md)"
# the section ends the file and its last line has no line ending; develop appends an entry after it, which gives that line its line ending: the line ending is the
# separator of the entry and goes back with it, and the section on develop and master is the tag's byte for byte
clsetup cleof noeol
cledit develop "$(after '- a fix' '- a develop fix')"; rpush
clbytes() { git -C "$R" show "$1:CHANGELOG.md" | sed -n '/^## \[0\.2\.0\]/,$p'; }   # the section of 0.2.0 at REF, to the end of the file, its bytes as they are
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(git -C "$R" show 0.2.0:CHANGELOG.md | tail -c 8 | od -An -c | tr -d ' ')" = '\n-afix' ] && cmp -s <(clbytes develop) <(clbytes 0.2.0) && cmp -s <(clbytes master) <(clbytes 0.2.0) \
  && [ "$(unrel develop)" = "## [Unreleased]||### Fixed|- a develop fix||## [0.2.0] - 2026-03-04|" ] && grep -q "^  ### Fixed: - a develop fix$" <<<"$out" \
  && ok "an entry develop appends after a last line with no line ending goes back with its separator, and the section on develop and master is the tag's" || no "entry at an unterminated end: rc=$rc $out; develop: $(git -C "$R" show develop:CHANGELOG.md | od -c | tail -n 4)"
clsetup clspaces spaces
cledit develop '{ print } END { print "- a develop fix" }'; rpush
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && cmp -s <(clbytes 0.2.0 | tail -c 3) <(printf '\n  ') && cmp -s <(clbytes develop) <(clbytes 0.2.0) && cmp -s <(clbytes master) <(clbytes 0.2.0) \
  && [ "$(unrel develop)" = "## [Unreleased]||### Fixed|- a develop fix||## [0.2.0] - 2026-03-04|" ] \
  && ok "finish moves the entry and keeps the two unterminated spaces on develop and master" || no "entry after trailing spaces: rc=$rc $out"
clsetup clheading noeol
cledit develop '{ print } END { print "### Added" }'; rpush
t=$($REL finish 0.2.0 | tok); before=$(clsnap)
for attempt in 1 2; do
  out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q '^  added:   ### Added$' <<<"$out" && [ "$(clsnap)" = "$before" ] \
    && ok "finish refuses the appended heading and preserves refs and bookkeeping (attempt $attempt)" || no "appended heading: rc=$rc $out"
done
# a merge resolved by hand that drops CHANGELOG.md (a delete/modify conflict where the deletion is kept) while the release branch has the notes refuses as any other
# difference, before anything is tagged or pushed, and names the resolution that is kept; run again it refuses the same way
cldrop() { local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"; git -C "$w" rm -q CHANGELOG.md; git -C "$w" commit -q -m "no changelog on $1"; git -C "$R" worktree remove --force "$w"; }
clrefs() { { git -C "$R" for-each-ref refs/heads refs/tags; git -C "$O" for-each-ref; ls -A "$T/s/finish-intent" 2>/dev/null; } | md5sum; }
clsetup cldel
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; cldrop develop; rpush
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
cw=$T/s/conflicts/cldel-release-0.2.0-into-develop
if [ "$rc" = 3 ] && [ -d "$cw" ]; then
  git -C "$cw" rm -q CHANGELOG.md >/dev/null 2>&1; git -C "$cw" commit -q --no-edit
  before=$(clrefs); out=$($REL finish 0.2.0 --resolved --plan "$t" --approved go 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q "the merge of tag 0.2.0 into develop gives the section of 0.2.0 in CHANGELOG.md other lines than the tag has (the merge has no CHANGELOG.md" <<<"$out" \
    && grep -qF "The merge you resolved by hand is kept ($cw.done)" <<<"$out" && [ -f "$cw.done" ] && [ "$before" = "$(clrefs)" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
    && ok "a resolved merge into develop that drops CHANGELOG.md is refused: nothing tagged or pushed, and the kept resolution is named" || no "develop merge without CHANGELOG.md: rc=$rc $out"
  out=$($REL finish 0.2.0 --resolved --plan "$t" --approved go 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q "(the merge has no CHANGELOG.md" <<<"$out" && [ "$before" = "$(clrefs)" ] && ok "and run again it refuses the same way" || no "develop merge without CHANGELOG.md, again: rc=$rc $out"
else no "(setup) the merge into develop of cldel did not conflict: rc=$rc $out"; fi
clsetup cldelm
cledit release/0.2.0 "$(after '- a fix' '- a release fix')"; cldrop master; rpush
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
cw=$T/s/conflicts/cldelm-release-0.2.0-into-master
if [ "$rc" = 3 ] && [ -d "$cw" ]; then
  git -C "$cw" rm -q CHANGELOG.md >/dev/null 2>&1; git -C "$cw" commit -q --no-edit
  before=$(clrefs); out=$($REL finish 0.2.0 --resolved --plan "$t" --approved go 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q "the merge of release/0.2.0 into master gives the section of 0.2.0 in CHANGELOG.md other lines than release/0.2.0 has (the merge has no CHANGELOG.md" <<<"$out" \
    && [ "$before" = "$(clrefs)" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && [ ! -e "$T/s/conflicts/cldelm-release-0.2.0-into-develop.master" ] \
    && ok "a resolved merge into master that drops CHANGELOG.md is refused: nothing tagged or pushed" || no "master merge without CHANGELOG.md: rc=$rc $out"
  grep -qF "The merge you resolved by hand is kept ($cw.done)" <<<"$out" && [ -f "$cw.done" ] && ok "and the refusal names the resolution of the master merge that is kept" || no "master refusal does not name $cw.done: $out"
else no "(setup) the merge into master of cldelm did not conflict: rc=$rc $out"; fi

# --- a release or a hotfix branch that carries a draft (.qargi-drafts/) is not finished: the draft enters the library from its run, and merged into master it would ship pack content nobody approved
mk drel
rstart 0.2.0 --date 2026-03-04 >/dev/null 2>&1
w=$($REL fix 0.2.0 | sed -n 's/^worktree: //p'); mkdir -p "$w/.qargi-drafts/skills/x"; echo draft > "$w/.qargi-drafts/skills/x/SKILL.md"; git -C "$w" add -A && git -C "$w" commit -q -m "a draft"
m0=$(git -C "$R" rev-parse master)
out=$($REL finish 0.2.0 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"draft-not-mergeable","exit":1,"verb":"release finish"' <<<"$out" && grep -q "release/0.2.0 adds .qargi-drafts/skills/x/SKILL.md under .qargi-drafts/; nothing was merged" <<<"$out" && [ -z "$(tok <<<"$out")" ] \
  && ok "release finish: a branch that adds a draft is refused before any plan, naming the path (draft-not-mergeable)" || no "release finish with a draft: rc=$rc $out"
out=$($REL finish 0.2.0 --plan 000000000000 --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '"code":"draft-not-mergeable"' <<<"$out" && [ "$(git -C "$R" rev-parse master)" = "$m0" ] && ! git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null \
  && ok "and with a token and the owner's words too: master is where it was and nothing is tagged" || no "release finish apply with a draft: rc=$rc $out"
git -C "$w" rm -q -r .qargi-drafts && git -C "$w" commit -q -m "drop the draft"
out=$($REL finish 0.2.0 2>&1); rc=$?
[ "$rc" = 0 ] && [ -n "$(tok <<<"$out")" ] && ok "release finish: with the draft dropped from the branch, the plan is made (a draft that was added and removed leaves no path)" || no "release finish after dropping the draft: rc=$rc $out"

mk dhot
git -C "$R" checkout -q master; git -C "$R" rm -q CHANGELOG.md; git -C "$R" commit -q -m "no changelog" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
rstart 0.1.1 --hotfix --date 2026-05-06 >/dev/null 2>&1
w=$($REL fix 0.1.1 --hotfix | sed -n 's/^worktree: //p'); mkdir -p "$w/.qargi-drafts/tools"; echo '{}' > "$w/.qargi-drafts/tools/t.tool.json"; git -C "$w" add -A && git -C "$w" commit -q -m "a draft"
out=$($REL finish 0.1.1 --hotfix 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"draft-not-mergeable","exit":1,"verb":"release finish"' <<<"$out" && grep -q "hotfix/0.1.1 adds .qargi-drafts/tools/t.tool.json under .qargi-drafts/" <<<"$out" && [ -z "$(tok <<<"$out")" ] \
  && ok "hotfix finish: the same refusal, and no plan" || no "hotfix finish with a draft: rc=$rc $out"

# --- each merge finish builds is held to the rule too: neither side adds a draft, but the resolution of a conflict (into master, or into develop) stages one.
# Refused with --resolved before anything is tagged, recorded or moved, and the kept resolution is named
fe() { local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"; printf '%s\n' "$3" > "$w/$2"; git -C "$w" add -A; git -C "$w" commit -q -m "$2 on $1"; git -C "$R" worktree remove --force "$w"; }
rdraft() { local f; for f in $(git -C "$1" diff --name-only --diff-filter=U); do printf 'resolved\n' > "$1/$f"; done
  mkdir -p "$1/.qargi-drafts/skills/res"; printf -- '---\nname: res\n---\n' > "$1/.qargi-drafts/skills/res/SKILL.md"; git -C "$1" add -A; git -C "$1" commit -q --no-edit; }
# rdcheck VERSION [--hotfix] WHERE LABEL: finish until the merge into WHERE conflicts, resolve it with a draft, finish with --resolved: refused, nothing moved
rdcheck() {
  local v=$1 h='' where label t cw before
  if [ "$2" = --hotfix ]; then h=--hotfix; shift; fi
  where=$2 label=$3
  $REL verify "$v" $h >/dev/null 2>&1
  t=$($REL finish "$v" $h | tok); out=$($REL finish "$v" $h --plan "$t" --approved go 2>&1); rc=$?
  cw=$T/s/conflicts/$QARGI_PROJECT-$label-into-$where
  if [ -n "$t" ] && [ "$rc" = 3 ] && [ -d "$cw" ]; then
    rdraft "$cw"; before=$(clrefs); out=$($REL finish "$v" $h --resolved --plan "$t" --approved go 2>&1); rc=$?
    { [ "$rc" = 1 ] && grep -q '^qargi-refusal/1 {"code":"draft-not-mergeable","exit":1,"verb":"release finish"' <<<"$out" && grep -q "adds .qargi-drafts/skills/res/SKILL.md under .qargi-drafts/" <<<"$out" \
      && grep -qF "The merge you resolved by hand is kept ($cw.done)" <<<"$out" && [ "$before" = "$(clrefs)" ] && ! git -C "$R" rev-parse -q --verify "refs/tags/$v" >/dev/null; } \
      && ok "finish $v $h: a resolution of the merge into $where that stages a draft is refused, nothing tagged or moved" || no "resolved draft into $where ($v $h): rc=$rc $out"
  else no "(setup) the merge of $v into $where did not conflict: t=$t rc=$rc $out"; fi
}
mk drm
rstart 0.2.0 --date 2026-03-04 >/dev/null 2>&1; fe release/0.2.0 x.txt "on the release"; fe master x.txt "on master"
rdcheck 0.2.0 master release-0.2.0
mk drd
rstart 0.2.0 --date 2026-03-04 >/dev/null 2>&1; fe release/0.2.0 y.txt "on the release"; fe develop y.txt "on develop"
rdcheck 0.2.0 develop release-0.2.0
mk drh
git -C "$R" checkout -q master; git -C "$R" rm -q CHANGELOG.md; git -C "$R" commit -q -m "no changelog" && git -C "$R" branch -f develop master && git -C "$R" checkout -q parked
rstart 0.1.1 --hotfix --date 2026-05-06 >/dev/null 2>&1; fe hotfix/0.1.1 z.txt "on the hotfix"; fe master z.txt "on master"
rdcheck 0.1.1 --hotfix master hotfix-0.1.1

exit $fail

#!/usr/bin/env bash
# release verify and release finish look at the task checks of the commits that only the release or hotfix branch has (docs/flow/task-check.md): a failure
# that stands refuses, a replaced check is named in the plan. Needs the step sandbox. Run: tests/test_task_check_release.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
umask 077
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_LEAD=lead-one QARGI_PROJECT=app
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/s"
REL="$DA release"; R=$T/app; git init -q -b master "$R"; echo 1.0.0 > "$R/VERSION"; echo base > "$R/work.txt"
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A; git -C "$R" commit -q -m base; git -C "$R" branch develop; git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
CHECK='! grep -q bad work.txt'
x() { out=$("$@" 2>&1); rc=$?; }
is() { # LABEL STATUS TEXT...: the last x ended with STATUS and printed each TEXT
  local label=$1 want=$2 t; shift 2
  [ "$rc" = "$want" ] || { no "$label: rc=$rc, not $want: $out"; return; }
  for t in "$@"; do grep -qF -- "$t" <<<"$out" || { no "$label: no '$t' in: $out"; return; }; done
  ok "$label"
}
refs() { git -C "$R" for-each-ref --format='%(refname) %(objectname)'; }
apply() { local p t; p=$($REL "$@" 2>&1); t=$(tok <<<"$p"); [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }; $REL "$@" --plan "$t" --approved go 2>&1; }
on() { # BRANCH COMMAND...: run in a worktree of BRANCH
  local w b=$1 r; shift; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$b"; (cd "$w" && "$@") >/dev/null 2>&1; r=$?; git -C "$R" worktree remove --force "$w"; return $r
}
work() { echo "$1" > work.txt; echo "$1" > "$2.txt"; git add -A; git commit -q -m "$2"; }
notes() { awk 'index($0, "## [1.0.1]") == 1 { print; print ""; print "- the fix"; next } { print }' CHANGELOG.md > CL && mv CL CHANGELOG.md; git commit -qam "notes of the hotfix"; }

echo "== a hotfix"
x apply start 1.0.1 --hotfix --allow-empty-notes; [ "$rc" = 0 ] || no "setup: start: $out"
on hotfix/1.0.1 notes || no "setup: notes"
git -C "$R" branch agent/hf hotfix/1.0.1; on agent/hf work bad hf || no "setup: agent/hf"
x $DA review "done" --branch agent/hf --done "$CHECK"; is "the check of the fix fails" 1 "task check: FAIL"
on hotfix/1.0.1 git merge -q --no-ff -m "Merge by hand" agent/hf || no "setup: merge by hand"; git -C "$R" branch -D agent/hf >/dev/null
was=$(refs)
x $REL verify 1.0.1 --hotfix; is "release verify refuses before the suite is run" 1 "refused [task-check-failed]" "qargi review done --branch hotfix/1.0.1 --done '$CHECK'"
x $REL finish 1.0.1 --hotfix; is "and so does the plan of the finish" 1 "refused [task-check-failed]" "$T/s/task-checks/"
grep -q "^plan token" <<<"$out" && no "a plan token was printed: $out" || ok "which prints no token"
on hotfix/1.0.1 work good mend || no "setup: mend"
x $DA review "done" --branch hotfix/1.0.1 --done "$CHECK"; is "the check passes on the mend" 0 "task check: pass" "qargi release verify 1.0.1 --hotfix, then qargi release finish 1.0.1 --hotfix"
grep -q "feature merge" <<<"$out" && no "a feature merge is named for a hotfix branch: $out" || ok "and no feature merge is named"
x $REL verify 1.0.1 --hotfix; is "which clears release verify" 0
x $REL finish 1.0.1 --hotfix; is "and the finish" 0 "plan token: "; t=$(tok <<<"$out")
grep -q "task check" <<<"$out" && no "nothing was replaced, and the plan says: $out" || ok "whose plan has nothing to say about it"
mv "$T/s/task-checks" "$T/kept"; git -C "$R" branch agent/late hotfix/1.0.1
x $DA review "done" --branch agent/late --done "grep -q absent work.txt"; [ "$rc" = 1 ] || no "setup: late: $out"
x $REL finish 1.0.1 --hotfix --plan "$t" --approved go; is "a failure recorded after the plan stops the apply" 1 "refused [task-check-failed]" "grep -q absent work.txt"
rm -rf "$T/s/task-checks"; mv "$T/kept" "$T/s/task-checks"; git -C "$R" branch -D agent/late >/dev/null
[ "$(git -C "$R" rev-parse master)" = "$(sed -n 's|^refs/heads/master ||p' <<<"$was")" ] && ok "and master did not move" || no "master moved"
x $REL finish 1.0.1 --hotfix --plan "$t" --approved go; is "without it the same plan is applied" 0
git -C "$R" rev-parse -q --verify refs/tags/1.0.1 >/dev/null && ok "and the hotfix is tagged" || no "no tag 1.0.1"

echo "== a release"
git -C "$R" branch agent/old develop; on agent/old work bad old || no "setup: agent/old"
x $DA review "done" --branch agent/old --done "$CHECK"; [ "$rc" = 1 ] || no "setup: old: $out"
on develop git merge -q --no-ff -m "Merge by hand" agent/old || no "setup: develop"
$REL verify 1.1.0 >/dev/null 2>&1; x apply start 1.1.0 --allow-empty-notes; [ "$rc" = 0 ] || no "setup: start 1.1.0: $out"
x $REL verify 1.1.0; is "what develop has already is not looked at again" 0
git -C "$R" branch agent/rf release/1.1.0; on agent/rf work worse rf || no "setup: agent/rf"
x $DA review "done" --branch agent/rf --done "grep -q absent work.txt"; [ "$rc" = 1 ] || no "setup: rf: $out"
on release/1.1.0 git merge -q --no-ff -m "Merge by hand" agent/rf || no "setup: merge rf"
x $REL finish 1.1.0; is "a failure in a commit of the release branch refuses" 1 "refused [task-check-failed]" "qargi review done --branch release/1.1.0 --done 'grep -q absent work.txt'"
on release/1.1.0 work better mend2 || no "setup: mend2"
x $DA review "done" --branch release/1.1.0 --done "test -e rf.txt" --why "the word was never asked for"; is "another check in its place, with a reason" 0 "task check: pass" "qargi release verify 1.1.0, then qargi release finish 1.1.0"
x $REL verify 1.1.0; is "clears release verify" 0
x $REL finish 1.1.0; is "and the plan names both" 0 "task checks of the lead:" "check replaced by the lead: grep -q absent work.txt -> test -e rf.txt (the word was never asked for)" "plan token: "
x $REL finish 1.1.0 --plan "$(tok <<<"$out")" --approved go; is "the plan is applied with the owner's words" 0
git -C "$R" rev-parse -q --verify refs/tags/1.1.0 >/dev/null && ok "and the release is tagged" || no "no tag 1.1.0"

echo "== a release under a cut"
$REL verify 1.2.0 >/dev/null 2>&1; x $REL plan 1.2.0 --allow-empty-notes; cut=$(tok <<<"$out"); [ -n "$cut" ] || no "setup: plan: $out"
x $REL plan 1.2.0 --allow-empty-notes --plan "$cut" --approved "cut it"; [ "$rc" = 0 ] || no "setup: cut: $out"
x $REL start 1.2.0 --allow-empty-notes --plan "$cut"; [ "$rc" = 0 ] || no "setup: start under the cut: $out"
x $DA review "done" --branch release/1.2.0 --done "grep -q absent work.txt"; [ "$rc" = 1 ] || no "setup: the failure: $out"
line() { printf -- '- one more line\n' >> CHANGELOG.md; git commit -qam "notes"; }
on release/1.2.0 line || no "setup: line"
x $REL fix 1.2.0 --record; is "a commit inside the cut" 0 "inside the cut"
x $DA review "done" --branch release/1.2.0 --done true --why easier; is "an easier check in the place of the one that failed" 0 "task check: pass"
$REL verify 1.2.0 >/dev/null 2>&1 || no "setup: verify 1.2.0"; was=$(refs)
jq '.release.tag_sign = true' "$T/c/projects/app.json" > "$T/m" && cp "$T/c/projects/app.json" "$T/plain.json" && cat "$T/m" > "$T/c/projects/app.json"
x $REL finish 1.2.0 --plan "$cut"; is "the cut does not cover it for a tag that the owner signs" 1 "refused [cut-not-covering]" "the lead replaced a task check"
cat "$T/plain.json" > "$T/c/projects/app.json"
x $REL finish 1.2.0 --plan "$cut"; is "nor without one" 1 "refused [cut-not-covering]" "the lead replaced a task check" "qargi release finish 1.2.0, then --plan and --approved"
[ "$(refs)" = "$was" ] && ok "and no ref moved" || no "refs: $was / $(refs)"
x $REL finish 1.2.0; is "the finish has a plan of its own" 0 "check replaced by the lead: grep -q absent work.txt -> true (easier)" "plan token: "; t=$(tok <<<"$out")
x $REL finish 1.2.0 --plan "$t"; [ "$rc" != 0 ] && [ "$(refs)" = "$was" ] && ok "which takes words" || no "without words: rc=$rc $out"
x $REL finish 1.2.0 --plan "$t" --approved "yes, with that check"; is "and is applied with them" 0
git -C "$R" rev-parse -q --verify refs/tags/1.2.0 >/dev/null && ok "and tagged" || no "no tag 1.2.0"
$REL verify 1.3.0 >/dev/null 2>&1; x $REL plan 1.3.0 --allow-empty-notes; cut=$(tok <<<"$out")
$REL plan 1.3.0 --allow-empty-notes --plan "$cut" --approved "cut it" >/dev/null 2>&1; $REL start 1.3.0 --allow-empty-notes --plan "$cut" >/dev/null 2>&1; $REL verify 1.3.0 >/dev/null 2>&1
x $REL finish 1.3.0 --plan "$cut"; is "a cut whose checks nobody replaced still covers its finish" 0
git -C "$R" rev-parse -q --verify refs/tags/1.3.0 >/dev/null && ok "and tags it" || no "no tag 1.3.0"
cut() { # VERSION: planned, approved and started under a cut
  $REL verify "$1" >/dev/null 2>&1; x $REL plan "$1" --allow-empty-notes; cut=$(tok <<<"$out")
  $REL plan "$1" --allow-empty-notes --plan "$cut" --approved "cut it" >/dev/null 2>&1; $REL start "$1" --allow-empty-notes --plan "$cut" >/dev/null 2>&1 || no "setup: cut $1"
}
cut 1.4.0
$DA review "done" --branch release/1.4.0 --done "grep -q 1.4.1 VERSION" >/dev/null 2>&1; on release/1.4.0 line || no "setup: line 1.4.0"
x $DA review "done" --branch release/1.4.0 --done true --why easier; [ "$rc" = 0 ] || no "setup: replace: $out"
right() { echo '1.4.0 not 1.4.1' > VERSION; git commit -qam right; }; back() { echo 1.4.0 > VERSION; line; }
on release/1.4.0 right || no "setup: right"
x $DA review "done" --branch release/1.4.0 --done "grep -q 1.4.1 VERSION" --why "it can pass"; [ "$rc" = 0 ] || no "setup: the first command: $out"
on release/1.4.0 back || no "setup: back"
$REL fix 1.4.0 --record >/dev/null 2>&1; $REL verify 1.4.0 >/dev/null 2>&1
x $REL finish 1.4.0 --plan "$cut"; is "the cut covers a check whose first command passed on a later commit" 0

echo "== the branch was merged into develop by hand"
cut 1.5.0; $DA review "done" --branch release/1.5.0 --done "grep -q absent work.txt" >/dev/null 2>&1   # it fails on the commit of start itself
on release/1.5.0 line || no "setup: line 1.5.0"; $REL fix 1.5.0 --record >/dev/null 2>&1
on develop git merge -q --no-ff -m "Merge by hand" release/1.5.0 || no "setup: merge into develop"; was=$(refs)
x $REL verify 1.5.0; is "release verify still looks at its commits" 1 "refused [task-check-failed]"
x $REL finish 1.5.0 --plan "$cut"; is "and so does the finish under the cut" 1 "refused [task-check-failed]" "grep -q absent work.txt"
[ "$(refs)" = "$was" ] && ok "and no ref moved" || no "refs: $was / $(refs)"
x $DA review "done" --branch release/1.5.0 --done true --why easier; [ "$rc" = 0 ] || no "setup: replace 1.5.0: $out"
$REL verify 1.5.0 >/dev/null 2>&1 || no "setup: verify 1.5.0"
cp "$T/s/ref-journal.jsonl" "$T/journal"
x $REL finish 1.5.0; is "with a recorded start the plan does not speak of it" 0 "plan token: "; t=$(tok <<<"$out")
grep -q "has no release start" <<<"$out" && no "a recorded start is said to be missing: $out" || ok "as it is there"
jq -c 'if .verb == "release:start" and .ref == "refs/heads/release/1.5.0" then .new = "'"$(printf '0%.0s' {1..39})"'1" else . end' "$T/journal" > "$T/s/ref-journal.jsonl"
x $REL finish 1.5.0; is "a recorded head that the repository does not have refuses" 1 "is not in the repository"
jq -c 'select(.verb != "release:start" or .ref != "refs/heads/release/1.5.0")' "$T/journal" > "$T/s/ref-journal.jsonl"
x $REL verify 1.5.0; is "without a recorded start release verify says from where it looked" 0 "warning: release/1.5.0: the ref journal has no release start of it"
x $REL finish 1.5.0; is "and so does the plan" 0 "only the task checks of its commits that develop does not have were looked at" "plan token: "
x $REL finish 1.5.0 --plan "$t" --approved go; [ "$rc" = 1 ] && [ "$(refs)" = "$was" ] && ok "which is another plan than the one with it" || no "the older token: rc=$rc $out"
x $REL finish 1.5.0 --plan "$cut"; is "and the cut does not cover it" 1 "refused [cut-not-covering]" "has no release start"

[ $fail = 0 ] && echo "task checks of a release: passed" || { echo "task checks of a release: FAILED"; exit 1; }

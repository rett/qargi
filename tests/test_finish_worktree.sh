#!/usr/bin/env bash
# feature finish and the files that git does not keep of the worktree it removes: counted in the plan, under its token, archived before the removal, and a worktree whose
# files cannot be archived, or changed since the plan, stays with its branch while the finish goes through. Offline: a bare repository. Scratch homes only.
# Run: tests/test_finish_worktree.sh
# shellcheck disable=SC2154  # rc and fail are set by finish_auto_setup.sh and fixtures.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_auto_setup.sh
. tests/finish_auto_setup.sh
printf '*.log\nbuild/\n' >> "$R/.git/info/exclude"
wt() { echo "$S/worktrees/app/feature/$1"; }
open() { # NAME [no-ready]: a feature with a commit in a worktree of its own, two ignored files in it, a pass and a sign-off
  "$DA" feature start "$1" --worktree >/dev/null 2>&1 || no "(setup) feature start $1 --worktree"
  local w; w=$(wt "$1"); echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "$1"
  mkdir "$w/build"; echo "night of $1" > "$w/run.log"; echo obj > "$w/build/x.o"
  [ -n "${2:-}" ] || { verify "$1"; review "$1"; }
}
landed() { [ "$rc" = 0 ] && [ "$(otip develop)" = "$(tip develop)" ] && git -C "$R" merge-base --is-ancestor "$1" develop; }
gone() { [ "$(tip "feature/$1")" = none ] && [ ! -e "$(wt "$1")" ]; }
stays() { [ "$(tip "feature/$1")" != none ] && [ "$(git -C "$(wt "$1")" symbolic-ref --short HEAD)" = "feature/$1" ]; }
arch() { find "$S/runs-archive" -name "worktree-feature-$1-*.tar.gz" 2>/dev/null; }
at_merge() { printf '#!/bin/sh\nunset $(git rev-parse --local-env-vars)\n%s\n' "$1" > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"; }

open wa; plan wa; h=$(tip feature/wa); W=$(wt wa); n=$(($(stat -c %s "$W/run.log") + $(stat -c %s "$W/build/x.o")))
saw "^worktree of feature/wa: $W is removed \(2 ignored or untracked file\(s\) in it, $n bytes, are archived first\)$" && ok "the plan names the worktree, and the count and the size of what git does not keep" || no "plan: $(out)"
echo more >> "$W/run.log"; s0=$(state wa); finish wa --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = plan-stale ] && saw 'worktree' && [ "$(state wa)" = "$s0" ] && ok "the token covers them: a changed file is a stale plan" || no "changed before the apply: rc=$rc $(out)"
plan wa; finish wa --plan "$TOK"; a=$(arch wa)
landed "$h" && gone wa && [ -n "$a" ] && [ "$(tar -xzOf "$a" worktree-feature-wa/run.log)" = "night of wa"$'\nmore' ] && [ "$(tar -xzOf "$a" worktree-feature-wa/build/x.o)" = obj ] && ok "the finish archives them, then removes the worktree and the branch" || no "finish: rc=$rc a=$a $(out)"
saw "archived the 2 ignored or untracked file\(s\) of $W: $a " && jq -se --arg a "$a" 'any(.[]; .verb == "feature:finish-worktree" and (.detail | contains($a)))' "$S/audit.log" >/dev/null && ok "  the output and the audit log name the archive" || no "archive not named: $(out)"

# --- a file written while the merge is made
open wb; plan wb; h=$(tip feature/wb); W=$(wt wb); at_merge "echo late > '$W/late.log'"; finish wb --plan "$TOK"; rm "$R/.git/hooks/commit-msg"
landed "$h" && stays wb && [ -f "$W/late.log" ] && saw "kept feature/wb and its worktree $W: its ignored or untracked files changed since the plan" && ! saw 'deleted feature/wb' && [ ! -e "$S/finish-intent/app-feature-wb.json" ] \
  && ok "a file that is written during the finish keeps the worktree and the branch, and the merge is done" || no "late file: rc=$rc $(out)"
run "$DA" branch prune --project app; t=$(token); run "$DA" branch prune --project app --plan "$t"
[ "$rc" = 0 ] && gone wb && for a in $(arch wb); do tar -tzf "$a"; done | grep -q 'late.log$' && ok "  the step it names archives them and removes both" || no "prune: rc=$rc $(out)"

# --- files that cannot be archived
open wc; W=$(wt wc); truncate -s 600M "$W/build/big"; plan wc; h=$(tip feature/wc)
saw "^worktree of feature/wc: $W stays, and so does the branch here: its ignored or untracked files cannot be archived: they hold more than 512 MiB" && ok "the plan says that a worktree stays, and why" || no "plan of wc: $(out)"
finish wc --plan "$TOK"; landed "$h" && stays wc && [ -f "$W/build/big" ] && [ -z "$(arch wc)" ] && saw "kept feature/wc and its worktree $W: its ignored or untracked files cannot be archived: they hold more" && saw "Next: look at $W, then qargi branch prune" && ok "the finish goes through, and says so with the next step" || no "finish of wc: rc=$rc $(out)"
rm "$W/build/big"; git -C "$R" worktree remove --force "$W"

# --- a finish that is cut off after its push
open wd; plan wd; h=$(tip feature/wd); PUSH_MODE=lie finish wd --plan "$TOK"; plan wd
saw "^worktree of feature/wd: $(wt wd) is removed \(2 ignored" && ok "the plan of the completion names them again" || no "plan of the completion: $(out)"
finish wd --plan "$TOK"; landed "$h" && gone wd && [ -n "$(arch wd)" ] && ok "the completion archives them" || no "completion: rc=$rc $(out)"
open we; W=$(wt we); plan we; h=$(tip feature/we); PUSH_MODE=lie finish we --plan "$TOK"; echo more >> "$W/run.log"; plan we; finish we --plan "$TOK"
landed "$h" && stays we && saw "kept feature/we and its worktree $W: its ignored or untracked files changed since the plan" && ok "files that changed after the plan of the finish are not covered by its completion" || no "changed before the completion: rc=$rc $(out)"
open wf; W=$(wt wf); plan wf; h=$(tip feature/wf); PUSH_MODE=lie finish wf --plan "$TOK"; f=$S/finish-intent/app-feature-wf.json; jq 'del(.ctx.worktrees)' "$f" > "$T/j" && cat "$T/j" > "$f"; plan wf; finish wf --plan "$TOK"
landed "$h" && stays wf && saw 'the plan of this finish did not cover the 2 ignored or untracked file' && ok "nor are those of a record that names none" || no "record without worktrees: rc=$rc $(out)"

# --- a worktree that git does not remove, or would remove with another one in it. The words of git for a submodule and a lock are those of `git worktree remove`
kept() { run "$DA" branch prune --project app; [ "$rc" = 0 ] && saw "^  kept feature/$1 and its worktree $(wt "$1"): $2" && ! saw "delete local feature/$1" && stays "$1"; }
open wk no; W=$(wt wk); git init -q "$W/sub"; git -C "$W/sub" commit -q --allow-empty -m sub; git -C "$W" add sub 2>/dev/null; git -C "$W" commit -q -m sub; verify wk; review wk
git -C "$R" worktree add -q -b inner "$W/build/inner" develop; echo own > "$W/build/inner/own.txt"; plan wk; h=$(tip feature/wk)
saw "^worktree of feature/wk: $W stays, and so does the branch here: another worktree of the repository lies in it: $W/build/inner" && ok "a worktree of the repository in the feature's worktree: the plan keeps both and names it" || no "plan with an inner worktree: $(out)"
finish wk --plan "$TOK" --approved "yes, the submodule too"; landed "$h" && stays wk && [ -f "$W/build/inner/own.txt" ] && [ -f "$W/run.log" ] && saw "kept feature/wk and its worktree $W: another worktree of the repository lies in it: $W/build/inner" && ok "  and the finish goes through" || no "finish with an inner worktree: rc=$rc $(out)"
kept wk 'another worktree of the repository lies in it' && [ -f "$W/build/inner/own.txt" ] && ok "  branch prune keeps both too" || no "prune with an inner worktree: rc=$rc $(out)"
git -C "$R" worktree move "$W/build/inner" "$T/inner"
kept wk 'a submodule is checked out in it, and git removes such a worktree only by force' && ! git -C "$R" worktree remove "$W" 2>/dev/null && ok "nor does it remove one with a submodule, which git refuses" || no "submodule: rc=$rc $(out)"
rm -rf "$W/sub"; mkdir "$W/sub"; git -C "$R" worktree lock "$W"
kept wk "it is locked \(git worktree unlock $W unlocks it\)" && ! git -C "$R" worktree remove "$W" 2>/dev/null && ok "nor a locked one" || no "locked: rc=$rc $(out)"
git -C "$R" worktree unlock "$W"
if [ "$(id -u)" != 0 ]; then
  chmod 555 "$W/build"; kept wk "nothing can be deleted in $W/build" && ok "nor one with a directory that nothing can be deleted in" || no "read-only directory: rc=$rc $(out)"
  chmod 755 "$W/build"
fi
run "$DA" branch prune --project app; t=$(token); PUSH_MODE=held run "$DA" branch prune --project app --plan "$t"
[ "$rc" = 0 ] && stays wk && saw "kept feature/wk and its worktree $W: git did not remove it: fatal: held by the test" && ok "a removal that fails later keeps the branch and the worktree on it" || no "held at the prune: rc=$rc $(out)"
run "$DA" branch prune --project app; t=$(token); run "$DA" branch prune --project app --plan "$t"; [ "$rc" = 0 ] && gone wk && [ -f "$T/inner/own.txt" ] && ok "  and once nothing is in the way both go" || no "prune at last: rc=$rc $(out)"
open wm; W=$(wt wm); plan wm; h=$(tip feature/wm); PUSH_MODE=held finish wm --plan "$TOK"
landed "$h" && stays wm && [ -f "$W/run.log" ] && saw "kept feature/wm and its worktree $W: git did not remove it: fatal: held by the test" && ! saw 'deleted feature/wm' && ok "the finish keeps both when the removal fails, and says so" || no "held at the finish: rc=$rc $(out)"
git -C "$R" worktree remove --force "$W"
open wn; W=$(wt wn); plan wn; h=$(tip feature/wn); PUSH_MODE="cut" finish wn --plan "$TOK"
[ "$rc" = 137 ] && stays wn && [ -f "$W/run.log" ] && ok "a finish killed at the removal leaves the worktree on its branch" || no "killed: rc=$rc $(out)"
plan wn; saw "^worktree of feature/wn: $W is removed \(2 ignored" && finish wn --plan "$TOK" && landed "$h" && gone wn && ok "  and its completion removes both" || no "completion after the kill: rc=$rc $(out)"
open wt; W=$(wt wt); plan wt; h=$(tip feature/wt); PUSH_MODE=torn finish wt --plan "$TOK"
[ "$rc" = 137 ] && stays wt && [ ! -e "$W/VERSION" ] && [ ! -e "$W/run.log" ] && ok "a finish killed once git has deleted files of the worktree leaves the rest on its branch" || no "killed half way: rc=$rc $(out)"
plan wt; saw "^worktree of feature/wt: $W stays, and so does the branch here: it has uncommitted changes, or a removal of it was cut off" && ok "  the plan of its completion says that both stay" || no "plan after a kill half way: $(out)"
finish wt --plan "$TOK"; landed "$h" && stays wt && [ ! -e "$S/finish-intent/app-feature-wt.json" ] && saw "kept feature/wt and its worktree $W: it has uncommitted changes" && saw "then qargi branch prune" && ok "  the completion ends the finish and keeps both" || no "completion after a kill half way: rc=$rc $(out)"
git -C "$W" restore VERSION; run "$DA" branch prune --project app; t=$(token); run "$DA" branch prune --project app --plan "$t"
[ "$rc" = 0 ] && gone wt && for a in $(arch wt); do tar -tzf "$a"; done | grep -q 'run.log$' && ok "  the step it names removes both, and the first archive has what git deleted" || no "prune after a kill half way: rc=$rc $(out)"
# a removal cut off so late that the .git file went too: git lists the worktree and can say nothing of what is left in it; a repository above it must not answer instead
torn='its \.git file is gone, as after a removal that was cut off' fix="git -C $R worktree repair"
open wq; W=$(wt wq); plan wq; h=$(tip feature/wq); PUSH_MODE=torn finish wq --plan "$TOK"; rm "$W/.git"; echo kept > "$W/left.log"; git init -q "$S/worktrees/app"
plan wq; saw "^worktree of feature/wq: $W stays, and so does the branch here: $torn.*\($fix writes it again" && ok "a worktree without its .git file: the plan of the completion says that both stay, and what brings it back" || no "plan without .git: $(out)"
finish wq --plan "$TOK"; landed "$h" && [ "$(tip feature/wq)" = "$h" ] && [ -f "$W/left.log" ] && saw "kept feature/wq and its worktree $W: $torn" && ok "  the completion ends the finish and does so" || no "completion without .git: rc=$rc $(out)"
run "$DA" branch prune --project app; [ "$rc" = 0 ] && saw "^  kept feature/wq and its worktree $W: $torn" && ! saw "delete local feature/wq" && ok "  branch prune keeps both and names it too" || no "prune without .git: rc=$rc $(out)"
$fix; git -C "$W" restore VERSION; run "$DA" branch prune --project app; t=$(token); run "$DA" branch prune --project app --plan "$t"
[ "$rc" = 0 ] && gone wq && for a in $(arch wq); do tar -tzf "$a"; done | grep -q 'left.log$' && ok "  after the command it names, prune archives what was left and removes both" || no "prune after the repair: rc=$rc $(out)"
open wr; W=$(wt wr); rm "$W/.git"; plan wr; h=$(tip feature/wr)
saw "^worktree of feature/wr: $W stays, and so does the branch here: $torn" && finish wr --plan "$TOK" && landed "$h" && [ "$(tip feature/wr)" = "$h" ] && [ -f "$W/run.log" ] && ok "  and the plan of a finish not begun yet says it as well" || no "finish without .git: rc=$rc $(out)"
rm -rf "$S/worktrees/app/.git"; $fix; git -C "$R" worktree remove --force "$W"
open wo; W=$(wt wo); plan wo; h=$(tip feature/wo); PUSH_MODE=lie finish wo --plan "$TOK"; git -C "$W" checkout -q --detach; plan wo
saw "^worktree of feature/wo: $W stays, and so does the branch here: it holds another branch now, or none$" && ok "a worktree that left its branch since: the plan of the completion does not say that it goes" || no "plan of a detached one: $(out)"
finish wo --plan "$TOK"; landed "$h" && [ "$(tip feature/wo)" = "$h" ] && [ -f "$W/run.log" ] && saw "kept feature/wo and its worktree $W: it is still there, but holds another branch now, or none" && ok "  and the completion keeps both and says so" || no "completion of a detached one: rc=$rc $(out)"
git -C "$R" worktree remove --force "$W"
# the audit log takes no line from the push on, after the one that says that the finish began
open wp; W=$(wt wp); plan wp; h=$(tip feature/wp); at_merge "mv '$S/audit.log' '$S/audit.away'; mkdir '$S/audit.log'"; mv "$R/.git/hooks/commit-msg" "$R/.git/hooks/pre-push"
finish wp --plan "$TOK" --approved "yes, finish wp"; rm "$R/.git/hooks/pre-push"
[ "$rc" != 0 ] && [ "$(otip develop)" = "$(tip develop)" ] && stays wp && [ -f "$W/run.log" ] && saw "kept feature/wp and its worktree $W: the audit log could not be written" && ok "an archive that the audit log cannot name removes nothing" || no "no audit log: rc=$rc $(out)"
rmdir "$S/audit.log"; mv "$S/audit.away" "$S/audit.log"; plan wp; saw "^worktree of feature/wp: $W stays, and so does the branch here: the finish kept both$" && finish wp --plan "$TOK" --approved "yes, finish wp" && landed "$h" && stays wp && ok "  the completion ends the finish, and says that they stay" || no "completion without the line: rc=$rc $(out)"

# --- a join: the worktree of each member
open wg no; open wh no; "$DA" feature start wj >/dev/null 2>&1
for m in wg wh; do "$DA" feature merge wj "feature/$m" >"$T/v" 2>&1 || no "(setup) merge of $m into the join: $(tail -3 "$T/v")"; done
verify wj; W=$(wt wh); finish wj --without-review; TOK=$(token); h=$(tip feature/wj)
saw "^worktree of feature/wg: $(wt wg) is removed \(2 ignored" && saw "^worktree of feature/wh: $W is removed \(2 ignored" && ok "the plan of a join names the worktree of each member" || no "plan of the join: $(out)"
at_merge "echo late > '$W/late.log'"; finish wj --without-review --plan "$TOK" --approved "yes, finish the join"; rm "$R/.git/hooks/commit-msg"
landed "$h" && gone wg && [ -n "$(arch wg)" ] && stays wh && saw 'member feature/wh is not deleted, and so its lease is kept' && ! saw 'landed member feature/wh' && ok "one member lands and its files are archived; the one whose files changed is kept" || no "join: rc=$rc $(out)"
exit $fail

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
saw "^worktree of feature/wc: $W stays, and so does the branch here: the ignored or untracked files in it cannot be archived: they hold more than 512 MiB" && ok "the plan says that a worktree stays, and why" || no "plan of wc: $(out)"
finish wc --plan "$TOK"; landed "$h" && stays wc && [ -f "$W/build/big" ] && [ -z "$(arch wc)" ] && saw "kept feature/wc and its worktree $W: its ignored or untracked files cannot be archived: they hold more" && saw 'Next: look at the files' && ok "the finish goes through, and says so with the next step" || no "finish of wc: rc=$rc $(out)"
rm "$W/build/big"; git -C "$R" worktree remove --force "$W"

# --- a finish that is cut off after its push
open wd; plan wd; h=$(tip feature/wd); PUSH_MODE=lie finish wd --plan "$TOK"; plan wd
saw "^worktree of feature/wd: $(wt wd) is removed \(2 ignored" && ok "the plan of the completion names them again" || no "plan of the completion: $(out)"
finish wd --plan "$TOK"; landed "$h" && gone wd && [ -n "$(arch wd)" ] && ok "the completion archives them" || no "completion: rc=$rc $(out)"
open we; W=$(wt we); plan we; h=$(tip feature/we); PUSH_MODE=lie finish we --plan "$TOK"; echo more >> "$W/run.log"; plan we; finish we --plan "$TOK"
landed "$h" && stays we && saw "kept feature/we and its worktree $W: its ignored or untracked files changed since the plan" && ok "files that changed after the plan of the finish are not covered by its completion" || no "changed before the completion: rc=$rc $(out)"
open wf; W=$(wt wf); plan wf; h=$(tip feature/wf); PUSH_MODE=lie finish wf --plan "$TOK"; f=$S/finish-intent/app-feature-wf.json; jq 'del(.ctx.worktrees)' "$f" > "$T/j" && cat "$T/j" > "$f"; plan wf; finish wf --plan "$TOK"
landed "$h" && stays wf && saw 'the plan of this finish did not cover the 2 ignored or untracked file' && ok "nor are those of a record that names none" || no "record without worktrees: rc=$rc $(out)"

# --- a join: the worktree of each member
open wg no; open wh no; "$DA" feature start wj >/dev/null 2>&1
for m in wg wh; do "$DA" feature merge wj "feature/$m" >"$T/v" 2>&1 || no "(setup) merge of $m into the join: $(tail -3 "$T/v")"; done
verify wj; W=$(wt wh); finish wj; TOK=$(token); h=$(tip feature/wj)
saw "^worktree of feature/wg: $(wt wg) is removed \(2 ignored" && saw "^worktree of feature/wh: $W is removed \(2 ignored" && ok "the plan of a join names the worktree of each member" || no "plan of the join: $(out)"
at_merge "echo late > '$W/late.log'"; finish wj --plan "$TOK" --approved "yes, finish the join"; rm "$R/.git/hooks/commit-msg"
landed "$h" && gone wg && [ -n "$(arch wg)" ] && stays wh && saw 'member feature/wh is not deleted, and so its lease is kept' && ! saw 'landed member feature/wh' && ok "one member lands and its files are archived; the one whose files changed is kept" || no "join: rc=$rc $(out)"
exit $fail

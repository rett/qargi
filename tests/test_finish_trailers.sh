#!/usr/bin/env bash
# The attribution lines a finish refuses under review.trailer_policy reject (lib/gitflow.sh: trailer_load, trailer_scan, trailer_gate, trailer_merge_gate,
# trailer_plan_line and the check of a merge taken with --resolved in merge_build; refusal finish-trailer-rejected). The matcher is the one qargi review check
# uses (scrub_trailer_hit, lib/lib.sh), and the per-commit read of review check (git log -1 --format=%B of each commit, the matcher on it) is the oracle here:
# the one read of the whole range and the read of each commit agree on the built-in lines, a key with *, a listed key, a body line, invalid UTF-8 bytes and
# 0x1e bytes, in the locales C.UTF-8 and C. The clean path runs three git processes however long the range is, the rule off none; a range or a message that cannot be read, or
# answers that cannot be read, fail closed; the commits of the long-lived branches and of a fork's upstream line are not read; a merge resolved by hand and
# taken with --resolved is refused with its worktree kept and taken after an amend. No encoding a configuration or a commit names, no graft file, shallow file or
# shallow clone hides a line; a line with TABs or of 200 kB is shown safely and at once.
# The feature side (lib/feature.sh): feature verify refuses before the suite runs and --checkpoint notes it; feature finish refuses the plan, the apply, a dry run,
# a merge a hook added a line to and a merge given with --resolved whose third parent brings one; the plan line and the token cover the rule, and with the rule off
# neither has a word of it; a fork, a join, a cleaned run whose commit is reworded, and a finish that was cut off.
# The release side (lib/release.sh): release verify refuses before the run, release push and release finish on the plan, a dry run and the apply; the plan line and the
# token cover the rule, a release cut does not and the step says so; a release branch reworded with ref record --rewrite goes out under its own plan; the merge into
# master and the one into develop or the open release branch are read before the .master file, a record, a tag or any ref, whether made now, resolved by hand or kept
# from an earlier run; a commit of develop or of master is not read as new; a hotfix that goes into the open release branch is refused for a line of that
# branch its push would be the first to publish, and not for one origin has; an owner-signed finish is checked before it is prepared.
# Hermetic: a scratch HOME, configuration and state, a repository with no origin (a bare one for the cut-off finish). Run: tests/test_finish_trailers.sh [PART [LETTERS]]
# PART picks what runs, one step of tests/suite.txt each: read (the check itself, lib/gitflow.sh, and --resolved), feature (feature verify and finish)
# and release (release verify, push and finish, a hotfix included); without it, all. LETTERS (a,b,c) picks sections of feature (12a-12i) so that they run in steps of their own, beside each other;
# a letter that no section has fails. The sections of release (13a-13g) take over variables and files from one another: it runs whole.
PARTS="read feature release"
set -u
PART=${1:-all} SECS=${2:-all}
RAN=0; sec() { case ",$SECS," in *,all,*|*,"$1",*) RAN=$((RAN + 1)); return 0;; esac; return 1; }   # SECS: a comma list of the letters of the sections (12a, 12b, ...) of feature, to run only those
[[ $PART =~ ^[a-z0-9-]+$ && " all $PARTS " == *" $PART "* ]] || { echo "usage: tests/test_finish_trailers.sh [all|${PARTS// /|} [LETTERS]]" >&2; exit 2; }
part() { [[ " $PARTS " == *" $1 "* ]] || { echo "unknown part $1 (PARTS: $PARTS)" >&2; exit 2; }; [ "$PART" = all ] || [ "$PART" = "$1" ]; }   # a name not in PARTS stops the test
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; ROOT=$PWD
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_LEAD=lead-one QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/tmp" "$T/m" "$T/gw"
cd "$T" || exit 1
REALGIT=$(command -v git)
# a git that writes one line for each call into $T/gitcalls, then runs git
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> %q\nexec %q "$@"\n' "$T/gitcalls" "$REALGIT" > "$T/gw/git"; chmod +x "$T/gw/git"

R=$T/app; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" checkout -q -b parked
AF=$T/c/projects/app.json
# answers JQ: the stored answers of app, the base with JQ applied
answers() { jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' | jq "$1" > "$AF"; }
RULE='.review = {trailer_policy: "reject", reject_trailers: ["Signed-off-by", "Assisted-*"]}'
answers "$RULE"
# fn SCRIPT ARGS: SCRIPT in a shell that sources lib/lib.sh and lib/gitflow.sh as feature.sh and release.sh do, for the project app ($1... are ARGS);
# TMPDIR is $T/tmp, which every call is to leave empty
fn() { local s=$1; shift; TMPDIR=$T/tmp bash -c ". \"\$1/lib/lib.sh\"; . \"\$1/lib/gitflow.sh\"; REPO=\$2; PROJ=app; af=\$3; shift 3; $s" fn "$ROOT" "$R" "$AF" "$@"; }
# scan TIP: trailer_load and trailer_scan, and what they set: rc, the pass that decided, the number of commits hit, their ids and the more text
scan() { fn 'trailer_load; rc=0; trailer_scan "$1" || rc=$?; printf "rc=%s pass=%s n=%s shas=%s\nhits=%s\n" "$rc" "$TRAILER_PASS" "$TRAILER_N" "$TRAILER_SHAS" "$TRAILER_HITS"' "$1"; }
# oracle COMMIT: the verdict of qargi review check's read of one commit (scrub_in, lib/review.sh): its message by git log -1 --format=%B, the matcher on it
oracle() { fn 'SCRUB_EXTRA=$(jq -c ".review.reject_trailers // []" "$af"); git -C "$REPO" log -1 --format=%B "$1" > "$TMPDIR/o.msg"; scrub_trailer_hit "$TMPDIR/o.msg" 2>/dev/null; rm -f "$TMPDIR/o.msg"' "$1"; }
# mkc BRANCH MSGFILE: a commit on BRANCH whose message is the bytes of MSGFILE as they are (commit-tree: no cleanup, no hook); prints its id
mkc() { local p t c; p=$(git -C "$R" rev-parse "$1") && t=$(git -C "$R" rev-parse "$p^{tree}") && c=$(git -C "$R" commit-tree "$t" -p "$p" < "$2" 2>/dev/null) \
  && git -C "$R" update-ref "refs/heads/$1" "$c" && echo "$c"; }
msg() { printf "$2" > "$T/m/$1"; }   # NAME FORMAT: a message file, its bytes from the printf FORMAT
refused() { grep -q "^qargi-refusal/1 {\"code\":\"$1\",\"exit\":1,\"verb\":\"$2\"" <<<"$3"; }   # CODE VERB OUTPUT: the contract line of the refusal
calls() { if [ -f "$T/gitcalls" ]; then wc -l < "$T/gitcalls"; else echo 0; fi; }
tmp_empty() { [ -z "$(ls -A "$T/tmp")" ]; }

# the messages of the commits
msg co 'task\n\nCo-Authored-By: Example Agent <agent@example.com>\n'
msg gen 'task\n\nGenerated with an example tool\n'
msg genby 'task\n\n  Generated-by: an example tool\n'
msg star 'task\n\nAssisted-Example-By: someone <someone@example.com>\n'
msg key 'task\n\nSigned-off-by: Example Author <author@example.com>\n'
msg body 'task\n\nThe parser is kept as it was.\n- generated by the example script, then checked by hand\n'
msg bad_co 'task \377\376\n\nCo-authored-by: Example Agent <agent@example.com>\n'
msg bad_start 'task\n\n\377Co-authored-by: Example Agent <agent@example.com>\n'
msg bad_only 'task \377 with a byte that is no text\n'
msg rs_co 'task\n\n\036Co-authored-by: Example Agent <agent@example.com>\n'
msg rs_only 'task\036 with a record separator\n\0360123456789abcdef0123456789abcdef01234567\n'
msg clean 'task\n\nA body line, and one more.\n'
msg space 'task\n\nCo-authored by: Example Agent <agent@example.com>\n'
msg unihyphen 'task\n\nCo\342\200\220authored\342\200\220by: Example Agent <agent@example.com>\n'

if part read; then
# 1. the one read of the range and the read of each commit agree, message by message, in C.UTF-8 and C
for loc in C.UTF-8 C; do
  for m in co gen genby star key body bad_co bad_start bad_only rs_co rs_only clean space unihyphen; do
    b=agree/$m; git -C "$R" branch -f "$b" develop; c=$(mkc "$b" "$T/m/$m")
    s=$(LC_ALL=$loc scan "$c"); o=$(LC_ALL=$loc oracle "$c")
    if [ -n "$o" ]; then
      n=${o%%:*}; [[ $n =~ ^[0-9]+$ ]] || n=''
      [[ $s == "rc=1 pass=each n=1 shas=${c:0:12}"* ]] && { [ -z "$n" ] || grep -q "^hits=${c:0:12} line $n: " <<<"$s"; } \
        && ok "$loc, message $m: review check's read refuses it (${o%%$'\t'*}) and so does the scan of the range, at the same line" || no "$loc $m: oracle '$o', scan: $s"
    else
      [[ $s == "rc=0 pass="* ]] && ok "$loc, message $m: neither review check's read nor the scan of the range refuses it (${s%%$'\n'*})" || no "$loc $m: the oracle passes it, the scan: $s"
    fi
  done
done
s=$(scan "$(git -C "$R" rev-parse agree/clean)")
[[ $s == "rc=0 pass=one n=0 shas="* ]] && ok "a clean range is decided by the one read of the range (pass one)" || no "clean pass: $s"
# a range with a byte that is no text in one commit and a co-author line in a later one: the later one is found
git -C "$R" branch -f agree/mixed develop; mkc agree/mixed "$T/m/bad_only" >/dev/null; c=$(mkc agree/mixed "$T/m/co"); mkc agree/mixed "$T/m/clean" >/dev/null
for loc in C.UTF-8 C; do
  s=$(LC_ALL=$loc scan "$(git -C "$R" rev-parse agree/mixed)")
  [[ $s == "rc=1 pass=each n=1 shas=${c:0:12}"* ]] && grep -q "^hits=${c:0:12} line 3: \"Co-Authored-By: Example Agent <agent@example.com>\" (review.trailer_policy is reject)$" <<<"$s" \
    && ok "$loc: a byte that is no text in one commit of the range does not hide a co-author line in another" || no "$loc mixed: $s"
done
tmp_empty && ok "and no call left a file in TMPDIR" || no "TMPDIR holds: $(ls -A "$T/tmp")"

# 2. the clean path runs one git log over the range and one read of its stored commits (rev-list into cat-file --batch), whatever its length; the rule off runs none
git -C "$R" branch -f feature/clean develop
for i in $(seq 1 30); do printf 'task %s\n\nA body line of task %s.\n' "$i" "$i" > "$T/m/c$i"; mkc feature/clean "$T/m/c$i" >/dev/null; done
h=$(git -C "$R" rev-parse feature/clean)
rm -f "$T/gitcalls"; out=$(PATH=$T/gw:$PATH fn 'trailer_gate "feature finish" feature/clean "$1" "CLEAR"; echo "rc=$?"' "$h" 2>&1)
[ "$out" = rc=0 ] && [ "$(calls)" = 3 ] && grep -q ' rev-list [0-9a-f]* --not --glob=refs/heads/\[m\]aster --glob=refs/heads/\[d\]evelop --$' "$T/gitcalls" && grep -q ' cat-file --batch$' "$T/gitcalls" && grep -q '^-C .* -c log.showSignature=false log --no-color --encoding=UTF-8 --format=%x1e%H %e%n%B [0-9a-f]* --not --glob=refs/heads/\[m\]aster --glob=refs/heads/\[d\]evelop --$' "$T/gitcalls" \
  && ok "trailer_gate on 30 clean commits passes with three git processes: one git log of the range and one read of its stored commits, the long-lived branches left out by their globs" || no "clean path: $out; calls: $(cat "$T/gitcalls" 2>/dev/null)"
git -C "$R" branch -f feature/co develop; mkc feature/co "$T/m/co" >/dev/null; hco=$(git -C "$R" rev-parse feature/co)
answers '.'
rm -f "$T/gitcalls"; out=$(PATH=$T/gw:$PATH fn 'trailer_gate "feature finish" feature/co "$1" CLEAR; echo "gate=$?"; trailer_merge_gate "feature finish" feature/co "$1" MORE; echo "merge=$?"; trailer_plan_line feature/co "$1"; echo "plan=$?"' "$hco" 2>&1)
[ "$out" = $'gate=0\nmerge=0\nplan=0' ] && [ "$(calls)" = 0 ] && ok "with the rule off (no review answers) a co-author line passes every gate, the plan line is empty and no git runs" || no "rule off: $out; calls: $(calls)"
answers '.review = {trailer_policy: "none", reject_trailers: ["Signed-off-by"]}'
rm -f "$T/gitcalls"; out=$(PATH=$T/gw:$PATH fn 'trailer_gate "feature finish" feature/co "$1" CLEAR; echo "gate=$?"' "$hco" 2>&1)
[ "$out" = gate=0 ] && [ "$(calls)" = 0 ] && ok "and so with review.trailer_policy none" || no "policy none: $out; calls: $(calls)"
answers "$RULE"

# 3. the refusal names the commits, the lines and why, then the text the verb gives; nothing else is done
git -C "$R" branch -f feature/two develop
mkc feature/two "$T/m/clean" >/dev/null; c1=$(mkc feature/two "$T/m/co"); mkc feature/two "$T/m/clean" >/dev/null; c2=$(mkc feature/two "$T/m/key")
h=$(git -C "$R" rev-parse feature/two)
out=$(fn 'trailer_gate "feature finish" feature/two "$1" "Reword them on feature/two."' "$h" 2>&1); rc=$?
[ $rc = 1 ] && refused finish-trailer-rejected "feature finish" "$out" \
  && grep -q "^qargi: refused \[finish-trailer-rejected\] feature finish: 2 commit(s) of feature/two carry an attribution line the project refuses (review.trailer_policy reject): ${c1:0:12}, ${c2:0:12}; nothing was run, merged, moved or pushed$" <<<"$out" \
  && grep -qF "  more: ${c1:0:12} line 3: \"Co-Authored-By: Example Agent <agent@example.com>\" (review.trailer_policy is reject); ${c2:0:12} line 3: \"Signed-off-by: Example Author <author@example.com>\" (review.reject_trailers names Signed-off-by). Reword them on feature/two." <<<"$out" \
  && grep -q "\"detail\":\"branch=sha256:[0-9a-f]* count=2 commits=${c1:0:12},${c2:0:12}\"" <<<"$out" \
  && ok "trailer_gate refuses two commits (finish-trailer-rejected, exit 1): each named with its line and why, oldest first, then the verb's text" || no "two hits: rc=$rc $out"
git -C "$R" branch -f feature/many develop
for i in $(seq 1 22); do mkc feature/many "$T/m/gen" >/dev/null; done
out=$(fn 'trailer_gate "release push" feature/many "$1" "CLEAR"' "$(git -C "$R" rev-parse feature/many)" 2>&1); rc=$?
ids=$(sed -n 's/.*"detail":"[^"]* count=\([0-9]*\) commits=\([^"]*\)".*/\1 \2/p' <<<"$out")
[ $rc = 1 ] && refused finish-trailer-rejected "release push" "$out" && [ "${ids%% *}" = 22 ] && grep -q ': 22 commit(s) of feature/many carry ' <<<"$out" \
  && grep -q '^  more: .*; and 2 more\. CLEAR$' <<<"$out" && [ "$(grep -o '[0-9a-f]\{12\} line 3: ' <<<"$out" | wc -l)" = 20 ] \
  && ok "22 commits: the count is the whole number, the more line names twenty and says how many more" || no "many: rc=$rc $out"
answers '.review = {trailer_policy: "reject", reject_trailers: "Signed-off-by"}'
out=$(fn 'trailer_gate "feature finish" feature/clean "$1" CLEAR' "$(git -C "$R" rev-parse feature/clean)" 2>&1); rc=$?
[ $rc = 1 ] && refused finish-trailer-rejected "feature finish" "$out" && grep -qF 'line 1: "?" (review.reject_trailers has an entry that is no trailer key)' <<<"$out" \
  && ok "review.reject_trailers that is no list is refused as review check refuses it, never read as no key" || no "keys no list: rc=$rc $out"
answers "$RULE"

# 4. what cannot be read fails closed
out=$(fn 'trailer_gate "feature finish" feature/x "$1" CLEAR' 0123456789abcdef0123456789abcdef01234567 2>&1); rc=$?
[ $rc = 1 ] && grep -q '^qargi: feature finish: the attribution lines of the commits of feature/x that no long-lived branch holds could not be checked (the commits of 0123456789ab that no long-lived branch holds could not be listed): nothing was run, merged, moved or pushed; clear it: repair the repository (git fsck; git fetch --unshallow for a shallow clone)$' <<<"$out" \
  && ok "a tip that is not in the repository fails the check (exit 1), never a pass" || no "missing tip: rc=$rc $out"
git -C "$R" branch -f feature/gone develop; g1=$(mkc feature/gone "$T/m/clean"); mkc feature/gone "$T/m/clean" >/dev/null
hg=$(git -C "$R" rev-parse feature/gone); rm -f "$R/.git/objects/${g1:0:2}/${g1:2}"; git -C "$R" update-ref -d refs/heads/feature/gone
out=$(fn 'trailer_gate "feature finish" feature/gone "$1" CLEAR' "$hg" 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'could not be checked (the commits of [0-9a-f]* that no long-lived branch holds could not be listed)' <<<"$out" \
  && ok "a commit of the range whose object is gone fails the check, never a pass" || no "gone object: rc=$rc $out"
out=$(fn 'trailer_gate "feature finish" feature/two "$1" CLEAR' "not-a-commit" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "could not be checked ('not-a-commit' is no commit id): nothing was run, merged, moved or pushed; clear it: run the verb again with the branch at a commit$" <<<"$out" && ok "a tip that is no commit id fails the check, with the advice for that cause" || no "no id: rc=$rc $out"
cp "$AF" "$T/af.keep"; printf '{"schema": 1, "review": ' > "$AF"
out=$(fn 'trailer_gate "feature finish" feature/two "$1" CLEAR; echo "went on"' "$h" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "^qargi: could not read review.trailer_policy, review.reject_trailers, repo.long_lived and upstream.into of app ($AF): nothing was changed$" <<<"$out" && ! grep -q 'went on' <<<"$out" \
  && ok "answers that cannot be read end the verb, never read as the rule off" || no "bad answers: rc=$rc $out"
cp "$T/af.keep" "$AF"
# a commit git commit never writes: git log shows a message up to its first NUL byte, and an encoding named behind a NUL in the headers not at all; raw BRANCH AUTHOR FORMAT makes one on BRANCH and prints its id
raw() { local p c; p=$(git -C "$R" rev-parse "$1") && c=$( { printf 'tree %s\nparent %s\nauthor ' "$(git -C "$R" rev-parse "$p^{tree}")" "$p"; printf "$2"; printf ' <t@example.net> 1700000000 +0000\ncommitter t <t@example.net> 1700000000 +0000\n\n'; printf "$3"; } \
  | git -C "$R" hash-object -t commit -w --stdin --literally) && git -C "$R" update-ref "refs/heads/$1" "$c" && echo "$c"; }
nulrow() { # NAME AUTHOR FORMAT: the commit between two clean ones is named and fails the check
  local c out rc; git -C "$R" branch -f "feature/$1" develop; mkc "feature/$1" "$T/m/clean" >/dev/null; c=$(raw "feature/$1" "$2" "$3"); mkc "feature/$1" "$T/m/clean" >/dev/null
  out=$(fn 'trailer_gate "feature finish" "$2" "$1" CLEAR; echo passed' "$(git -C "$R" rev-parse "feature/$1")" "feature/$1" 2>&1); rc=$?
  [ -n "$c" ] && [ $rc = 1 ] && ! grep -q passed <<<"$out" \
    && grep -q "^qargi: feature finish: the attribution lines of the commits of feature/$1 that no long-lived branch holds could not be checked (the commit ${c:0:12} holds a NUL byte, and git does not show what stands behind it): nothing was run, merged, moved or pushed; clear it: reword ${c:0:12} on this branch, as a commit with a refused line is reworded: git then writes it anew without that byte. CLEAR$" <<<"$out" \
    && ok "a NUL byte in a commit of the range ($1) fails the check, with the commit named" || no "$1: rc=$rc $out"
}
nulrow nul-line t 'task\000\n\nCo-Authored-By: Example Agent <agent@example.com>\n'
nulrow nul-header 't\000' 'task\n\nCo-Authored-By: Example Agent <agent@example.com>\n'
nulrow nul-clean t 'task\n\nA body line\000, and one more.\n'
tmp_empty && ok "and none of these left a file in TMPDIR" || no "TMPDIR holds: $(ls -A "$T/tmp")"

# 5. the range: the commits of the long-lived branches and of a fork's upstream line are not read
dw=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$dw" develop
echo a > "$dw/a.txt"; git -C "$dw" add -A; git -C "$dw" commit -q -F "$T/m/co"; git -C "$R" worktree remove --force "$dw"
git -C "$R" branch -f release/1.0 develop; mkc release/1.0 "$T/m/clean" >/dev/null
s=$(scan "$(git -C "$R" rev-parse release/1.0)")
[[ $s == "rc=0 pass=one n=0"* ]] && ok "a co-author line in a commit develop holds is not read for a branch cut from develop" || no "develop's commit: $s"
answers "$RULE | .repo.long_lived = [\"master\", \"develop\", \"support/1.x\", \"no branch\", \"-\"]"
s=$(scan "$(git -C "$R" rev-parse release/1.0)")
[[ $s == "rc=0 pass=one n=0"* ]] && ok "a long-lived branch the repository lacks, or a name no branch can have, does not break the read" || no "missing long-lived: $s"
answers "$RULE | .repo.long_lived = [\"master\"]"
s=$(scan "$(git -C "$R" rev-parse release/1.0)")
[[ $s == "rc=1 pass=each n=1"* ]] && ok "and develop's commit is read when develop is not long-lived in the answers" || no "develop not long-lived: $s"
answers "$RULE"
# a fork: the upstream line (upstream.into) carries a third party's co-author line, merged into a feature with a clean merge message
git -C "$R" branch -f upstream master; uw=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$uw" upstream
echo u > "$uw/u.txt"; git -C "$uw" add -A; git -C "$uw" commit -q -F "$T/m/co"; git -C "$R" worktree remove --force "$uw"
u1=$(git -C "$R" rev-parse upstream)
fw=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q -b feature/up "$fw" develop
git -C "$fw" merge -q --no-ff -m "Merge branch 'upstream' into feature/up" upstream; git -C "$R" worktree remove --force "$fw"
hu=$(git -C "$R" rev-parse feature/up)
answers "$RULE | .upstream = {remote: \"upstream\", branch: \"main\"}"
s=$(scan "$hu"); pl=$(fn 'trailer_plan_line feature/up "$1"' "$hu" 2>&1)
[[ $s == "rc=0 pass=one n=0"* ]] && [ "$pl" = "attribution lines (review.trailer_policy reject; also refused: Signed-off-by, Assisted-*): none in the 1 commit(s) of feature/up that no long-lived branch holds; the upstream line (upstream) is a third party's and is not read" ] \
  && ok "a fork: the upstream line's co-author line is not read, and the plan line says so and counts the merge alone" || no "fork: $s / $pl"
ow=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$ow" feature/up
echo o > "$ow/o.txt"; git -C "$ow" add -A; git -C "$ow" commit -q -F "$T/m/star"; git -C "$R" worktree remove --force "$ow"
s=$(scan "$(git -C "$R" rev-parse feature/up)")
[[ $s == "rc=1 pass=each n=1"* ]] && grep -q '(review.reject_trailers names Assisted-\*)$' <<<"$s" && ok "and a line in the fork's own commit is refused (a key with *)" || no "overlay: $s"
answers "$RULE"
s=$(scan "$hu")
[[ $s == "rc=1 pass=each n=1 shas=${u1:0:12}"* ]] && ok "without upstream answers the same upstream commit is read and refused" || no "no fork: $s"
answers "$RULE | .upstream = {remote: \"upstream\", branch: \"main\", into: \"third\"}"
s=$(scan "$hu")
[[ $s == "rc=1 pass=each n=1 shas=${u1:0:12}"* ]] && ok "and so with upstream.into naming another branch" || no "into third: $s"
answers "$RULE"
pl=$(fn 'trailer_plan_line release/1.0 "$1"' "$(git -C "$R" rev-parse release/1.0)" 2>&1)
[ "$pl" = "attribution lines (review.trailer_policy reject; also refused: Signed-off-by, Assisted-*): none in the 1 commit(s) of release/1.0 that no long-lived branch holds" ] \
  && ok "the plan line names the rule, its keys and the commits read" || no "plan line: $pl"
answers '.review = {trailer_policy: "reject"}'
pl=$(fn 'trailer_load; trailer_plan_line release/1.0 "$1"; printf "%s\n" "$TRAILER_LINE"' "$(git -C "$R" rev-parse release/1.0)" 2>&1)
[ "$pl" = $'attribution lines (review.trailer_policy reject): none in the 1 commit(s) of release/1.0 that no long-lived branch holds\n{"reject_trailers":[],"trailer_policy":"reject"}' ] \
  && ok "with no keys the plan line names the rule alone, and the line the token covers is the canonical rule" || no "plan line, no keys: $pl"
answers "$RULE"
pl=$(fn 'trailer_load; printf "%s\n" "$TRAILER_LINE"')
[ "$pl" = '{"reject_trailers":["Signed-off-by","Assisted-*"],"trailer_policy":"reject"}' ] && ok "the line the token covers holds the keys in their order" || no "rule line: $pl"

# 6. one merge commit: its message, not its headers, is read by one git cat-file
git -C "$R" branch -f feature/mg develop; mkc feature/mg "$T/m/clean" >/dev/null
mtree=$(git -C "$R" rev-parse "feature/mg^{tree}")
printf "Merge branch 'feature/mg' into develop\n\nCo-Authored-By: Example Agent <agent@example.com>\n" > "$T/m/merge_co"
printf "Merge branch 'feature/mg' into develop\n" > "$T/m/merge_clean"
mc=$(git -C "$R" commit-tree "$mtree" -p develop -p feature/mg < "$T/m/merge_co"); mclean=$(git -C "$R" commit-tree "$mtree" -p develop -p feature/mg < "$T/m/merge_clean")
rm -f "$T/gitcalls"; out=$(PATH=$T/gw:$PATH fn 'trailer_merge_gate "feature finish" feature/mg "$1" "Remove what adds it, then run the finish again."' "$mclean" 2>&1); rc=$?
[ $rc = 0 ] && [ -z "$out" ] && [ "$(calls)" = 1 ] && grep -q ' cat-file commit ' "$T/gitcalls" && ok "a clean merge passes trailer_merge_gate with one git cat-file" || no "clean merge: rc=$rc $out $(calls)"
out=$(fn 'trailer_merge_gate "feature finish" feature/mg "$1" "Remove what adds it, then run the finish again."' "$mc" 2>&1); rc=$?
[ $rc = 1 ] && refused finish-trailer-rejected "feature finish" "$out" && grep -q ": 1 commit(s) of feature/mg carry .*: ${mc:0:12}; nothing was run" <<<"$out" \
  && grep -qF "  more: ${mc:0:12} is the merge this finish made; line 3 of its message: \"Co-Authored-By: Example Agent <agent@example.com>\" (review.trailer_policy is reject). Remove what adds it, then run the finish again." <<<"$out" \
  && ok "a merge whose message has a co-author line is refused, named as the merge the finish made, its line counted in the message" || no "merge hit: rc=$rc $out"
# a commit object whose header (an extra header and its continuation line) holds the words: the header is not the message
hc=$( { printf 'tree %s\nparent %s\nauthor t <t@example.net> 1700000000 +0000\ncommitter t <t@example.net> 1700000000 +0000\nx-note Co-authored-by: a\n Co-authored-by: b\n\n' \
        "$(git -C "$R" rev-parse "develop^{tree}")" "$(git -C "$R" rev-parse develop)"; printf 'Merge without the words\n'; } | git -C "$R" hash-object -t commit -w --stdin 2>/dev/null)
out=$(fn 'trailer_merge_gate "feature finish" feature/mg "$1" MORE; echo "rc=$?"' "$hc" 2>&1)
[ -n "$hc" ] && [ "$out" = rc=0 ] && ok "the headers of the commit object are not read as its message" || no "headers: $hc $out"
out=$(fn 'trailer_merge_gate "release finish" release/1.0 "$1" MORE' 0123456789abcdef0123456789abcdef01234567 2>&1); rc=$?
[ $rc = 1 ] && grep -q '^qargi: release finish: the message of the merge 0123456789ab could not be read for its attribution lines: nothing was moved or pushed$' <<<"$out" \
  && ok "a merge that cannot be read fails the check" || no "merge unread: rc=$rc $out"

# 7. a dry run makes nothing in the state and prints the refusal as a dry one
before=$(cd "$T/s" && find . | sort)
out=$(QARGI_DRY=1 fn 'trailer_gate "release push" feature/two "$1" CLEAR' "$h" 2>&1); rc=$?
[ $rc = 1 ] && grep -q '"verb":"release push".*"detail":"dry=1 branch=sha256:' <<<"$out" && [ "$(cd "$T/s" && find . | sort)" = "$before" ] && tmp_empty \
  && ok "in a dry run the gate refuses as a dry refusal and leaves nothing in the state or TMPDIR" || no "dry: rc=$rc $out"

# 8. the messages are read as UTF-8 whatever the repository's configuration says, and a commit that names an encoding of its own is read decoded and as stored
for k in i18n.logOutputEncoding i18n.commitEncoding; do
  git -C "$R" config "$k" UTF-16; s=$(scan "$h"); git -C "$R" config --unset "$k"
  [[ $s == "rc=1 pass=each n=2 shas=${c1:0:12},${c2:0:12}"* ]] && ok "$k UTF-16 hides no line of the range" || no "$k: $s"
done
# enc BRANCH ENCODING MSGFILE: a commit whose header names ENCODING and whose message is the bytes of MSGFILE
enc() { local p c; git -C "$R" branch -f "$1" develop; p=$(git -C "$R" rev-parse develop); c=$(git -C "$R" -c "i18n.commitEncoding=$2" commit-tree "$p^{tree}" -p "$p" < "$3" 2>/dev/null) && git -C "$R" update-ref "refs/heads/$1" "$c" && echo "$c"; }
msg even 'task\n\nCo-Authored-By: Example <a@example.com>\n'; [ $(($(wc -c < "$T/m/even") % 2)) = 0 ] || printf '\n' >> "$T/m/even"   # an even number of bytes decodes from UTF-16
c=$(enc agree/utf16 UTF-16 "$T/m/even"); s=$(scan "$c")
[ -z "$(git -C "$R" log -1 --encoding=UTF-8 --format=%B "$c" | grep -ai co-auth)" ] && [[ $s == "rc=1 pass=each n=1 shas=${c:0:12}"* ]] && grep -q "^hits=${c:0:12} line 3: \"Co-Authored-By: Example <a@example.com>\" (review.trailer_policy is reject)$" <<<"$s" \
  && ok "a commit in plain ASCII that names UTF-16 is read as it is stored, and its line refused" || no "ASCII named UTF-16: $s"
iconv -f UTF-8 -t IBM037 "$T/m/co" > "$T/m/ebcdic"; c=$(enc agree/ebcdic IBM037 "$T/m/ebcdic"); s=$(scan "$c")
[ -s "$T/m/ebcdic" ] && [[ $s == "rc=1 pass=each n=1 shas=${c:0:12}"* ]] && ok "a message in an encoding that is no superset of ASCII is read decoded, and its line refused" || no "EBCDIC: $s"
c=$(enc agree/latin1 ISO-8859-1 "$T/m/clean"); rm -f "$T/gitcalls"; s=$(PATH=$T/gw:$PATH scan "$c")
[[ $s == "rc=0 pass=one n=0"* ]] && [ "$(calls)" = 3 ] && ok "a clean range with a commit that names an encoding passes with the same three git processes, not a read of each commit" || no "latin1: $s; $(calls) calls"

# 9. a graft file, a shallow file and a clone that is shallow hide no commit of the range
tip=$(git -C "$R" rev-parse feature/two)
for f in info/grafts shallow; do
  mkdir -p "$R/.git/info"; echo "$tip" > "$R/.git/$f"; cut=$(git -C "$R" rev-list --count "$tip" --not develop 2>/dev/null)
  s=$(scan "$tip"); n=$(fn 'TRAILER_LOADED=""; trailer_plan_line feature/two "$1"' "$tip" 2>&1); rm -f "$R/.git/$f"
  [ "$cut" = 1 ] && [[ $s == "rc=1 pass=each n=2 shas=${c1:0:12},${c2:0:12}"* ]] && grep -q ' none in the 4 commit(s) of feature/two ' <<<"$n" \
    && ok ".git/$f that cuts the tip off from its parents hides no commit from the check or the count" || no ".git/$f: git counts $cut; $s; $n"
done
sh=$T/shallow; git clone -q --depth 2 --branch feature/two "file://$R" "$sh" 2>/dev/null
out=$(R=$sh fn 'trailer_gate "feature finish" feature/two "$1" CLEAR' "$tip" 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'could not be checked (the commits of [0-9a-f]* that no long-lived branch holds could not be listed: the repository is a shallow clone that lacks some of them; git fetch --unshallow brings them): nothing was run' <<<"$out" \
  && ok "a shallow clone that lacks commits of the range fails the check and says so, never a pass" || no "shallow: rc=$rc $out"
git -C "$sh" branch develop "$tip~1"; out=$(R=$sh fn 'trailer_gate "feature finish" feature/two "$1" CLEAR' "$tip" 2>&1); rc=$?
[ $rc = 1 ] && refused finish-trailer-rejected "feature finish" "$out" && grep -q ': 1 commit(s) of feature/two carry ' <<<"$out" \
  && ok "and a shallow clone that holds the whole range is read as any other" || no "shallow, whole range: rc=$rc $out"

# 10. the matcher's answer is taken apart at its last TAB, in time that does not grow with the square of the line
msg tabs 'task\n\nCo-Authored-By:\tExample\t\033]0;title\007\033[31mAgent <agent@example.com>\n'
git -C "$R" branch -f agree/tabs develop; c=$(mkc agree/tabs "$T/m/tabs")
{ printf 'task\n\nCo-Authored-By: '; head -c 200000 /dev/zero | tr '\0' a; printf '\tend\n'; } > "$T/m/long"
git -C "$R" branch -f agree/long develop; cl=$(mkc agree/long "$T/m/long")
want=$'Co-Authored-By:\tExample\t]0;title[31mAgent <agent@example.com>'
for g in 'trailer_gate "feature finish" agree/t "$1" CLEAR' 'trailer_merge_gate "feature finish" agree/t "$1" CLEAR'; do
  name=${g%% *}
  out=$(fn "$g" "$c" 2>&1); rc=$?
  [ $rc = 1 ] && grep -qF "\"$want\" (review.trailer_policy is reject). CLEAR" <<<"$out" && ! LC_ALL=C grep -q $'[\001-\010\013-\037\177]' <<<"$out" \
    && ok "$name: a refused line that holds TABs is shown whole, without its control characters, and with the reason" || no "$name tabs: rc=$rc $(cat -v <<<"$out")"
  t0=$SECONDS; out=$(fn "$g" "$cl" 2>&1); rc=$?; dt=$((SECONDS - t0))
  [ $rc = 1 ] && [ "$dt" -lt 10 ] && refused finish-trailer-rejected "feature finish" "$out" && grep -q 'line 3.*: "Co-Authored-By: a*" (review.trailer_policy is reject)\. CLEAR$' <<<"$out" && [ "${#out}" -lt 4000 ] \
    && ok "$name: a refused line of 200 kB is refused within 10 s, cut to 300 characters, with the reason" || no "$name long: rc=$rc in $dt s, ${#out} characters"
done

# the characters beyond ASCII that a terminal acts on: C1 controls written as UTF-8 (U+009B, U+009D, U+0085) and the ones that set the direction of text (U+202E, U+2066, U+200F,
# U+061C); letters that share their bytes stay (U+039B, U+00E9, U+2019), and bytes that make another of them once one is dropped leave none (seen in the locale C)
msg c1 'task\n\nCo-Authored-By: a\302\2332Jb\302\235c\302\205d\342\200\256e\342\201\246f\342\200\217g\330\234h \316\233\303\251\342\200\231 <agent@example.com>\n'
nest='task\n\nCo-Authored-By: a\302\302\233\2332Jb\302\001\2332Jc <agent@example.com>\n'   # made as an object: git commit-tree takes bytes that are no UTF-8 for Latin-1
for m in c1 c1nest; do
  git -C "$R" branch -f agree/$m develop; if [ $m = c1 ]; then c=$(mkc agree/$m "$T/m/$m"); else c=$(raw agree/$m t "$nest"); fi; want=$'Co-Authored-By: a2Jbcdefgh \316\233\303\251\342\200\231 <agent@example.com>'; locs="C.UTF-8 C"
  [ $m = c1 ] || { want='Co-Authored-By: a2Jb2Jc <agent@example.com>'; locs=C; }
  for loc in $locs; do for g in 'trailer_gate "feature finish" agree/t "$1" CLEAR' 'trailer_merge_gate "feature finish" agree/t "$1" CLEAR'; do
    out=$(LC_ALL=$loc fn "$g" "$c" 2>&1); rc=$?
    [ $rc = 1 ] && LC_ALL=C grep -qF "\"$want\" (review.trailer_policy is reject). CLEAR" <<<"$out" \
      && ok "$loc, ${g%% *}, message $m: the refused line is shown without C1 controls and direction overrides, its letters kept" || no "$loc ${g%% *} $m: rc=$rc $(cat -v <<<"$out")"
  done; done
done

# 11. a merge resolved by hand and taken with --resolved: refused while its worktree is there, taken after an amend; with the rule off taken as before
conflict() { # NAME: feature NAME and develop change clash.txt each, and qargi feature sync NAME stops on the conflict (exit 3); prints the worktree kept
  local w
  $DA feature start "$1" >/dev/null 2>&1 || { echo "feature start $1 failed"; return 1; }
  w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "feature/$1"; echo "$1" > "$w/clash.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "$1 side"; git -C "$R" worktree remove --force "$w"
  w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" develop; echo "develop $1" > "$w/clash.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "develop side of $1"; git -C "$R" worktree remove --force "$w"
  $DA feature sync "$1" >/dev/null 2>&1; [ $? = 3 ] || { echo "sync $1 did not stop on the conflict"; return 1; }
  echo "$T/s/conflicts/app-feature-$1-sync"
}
answers "$RULE"
cd1=$(conflict rs) && [ -d "$cd1" ] || no "no conflict: $cd1"
echo "both" > "$cd1/clash.txt"; git -C "$cd1" add clash.txt
git -C "$cd1" commit -q -m "Merge branch 'develop' into feature/rs" -m "Co-Authored-By: Example Agent <agent@example.com>"
f0=$(git -C "$R" rev-parse feature/rs); m=$(git -C "$cd1" rev-parse HEAD)
out=$($DA feature sync rs --resolved 2>&1); rc=$?
[ $rc = 1 ] && refused finish-trailer-rejected "feature sync" "$out" && grep -q "feature sync: 1 commit(s) of feature/rs carry an attribution line the project refuses (review.trailer_policy reject): ${m:0:12};" <<<"$out" \
  && grep -qF "  more: ${m:0:12} is the merge you resolved in $cd1; line 3 of its message: \"Co-Authored-By: Example Agent <agent@example.com>\" (review.trailer_policy is reject). Reword it there (git -C $cd1 commit --amend), then run the same command again with --resolved" <<<"$out" \
  && [ -d "$cd1" ] && [ ! -e "$cd1.done" ] && [ "$(git -C "$R" rev-parse feature/rs)" = "$f0" ] \
  && ok "feature sync --resolved refuses the merge the lead committed with a co-author line: the worktree is kept, no .done file, the feature unmoved" || no "resolved refused: rc=$rc $out"
git -C "$cd1" commit -q --amend -m "Merge branch 'develop' into feature/rs"
out=$($DA feature sync rs --resolved 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R" merge-base --is-ancestor develop feature/rs && [ ! -d "$cd1" ] && [ "$(git -C "$R" show feature/rs:clash.txt)" = both ] \
  && ok "after git commit --amend in that worktree the same --resolved takes the merge" || no "after amend: rc=$rc $out"
answers '.'
cd2=$(conflict ro) && [ -d "$cd2" ] || no "no conflict: $cd2"
echo "both" > "$cd2/clash.txt"; git -C "$cd2" add clash.txt
git -C "$cd2" commit -q -m "Merge branch 'develop' into feature/ro" -m "Co-Authored-By: Example Agent <agent@example.com>"
out=$($DA feature sync ro --resolved 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R" merge-base --is-ancestor develop feature/ro && [ ! -d "$cd2" ] && ok "with the rule off the same merge is taken by --resolved, as before" || no "rule off resolved: rc=$rc $out"
tmp_empty && ok "and TMPDIR is empty at the end" || no "TMPDIR holds: $(ls -A "$T/tmp")"

fi
# --- what the parts of the verbs use, for the repository R
CO='Co-Authored-By: Example Agent <agent@example.com>'
fans() { answers "$1 | .test_command = \"echo ran >> $T/ran\""; rm -f "$T/ran"; }   # JQ: the answers, with a suite that leaves a line in $T/ran
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
sawf() { out | grep -qF -- "$1"; }
code() { grep -m1 '^qargi-refusal/1 ' "$T/e" | grep -q "\"code\":\"$1\",\"exit\":1,\"verb\":\"$2\""; }   # CODE VERB
tip() { git -C "$R" rev-parse -q --verify "$1^{commit}" 2>/dev/null; }
addc() { # BRANCH MSGFILE: a commit on BRANCH that adds a file of its own, with the message as git commit takes it; prints its id
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"; echo "$1" > "$w/${w##*/}.txt"; git -C "$w" add -A; git -C "$w" commit -q -F "$2"; git -C "$w" rev-parse HEAD
  git -C "$R" worktree remove --force "$w"
}

if part feature; then
# 12. the feature side: feature verify refuses before the run, feature finish on the plan, a dry run and the merge it made, and the plan token covers the rule
F="$DA feature"; REC=$T/s/releases
start() { $F start "$1" >/dev/null 2>&1 || no "feature start $1"; }
# develop holds a commit with a co-author line, and so does the branch upstream (a fork's upstream line): no feature below is held to either
answers "$RULE"; tip upstream >/dev/null || git -C "$R" branch upstream master; addc upstream "$T/m/co" >/dev/null; addc develop "$T/m/co" >/dev/null
plan() { run $F finish --without-review "$@"; TOK=$(tok < "$T/o"); }   # NAME [OPTION]: the plan of finish, its token in TOK

# 12a. verify refuses before the suite runs, --checkpoint notes it, and finish refuses the plan, the apply and a dry run
if sec a; then
fans "$RULE"; start two2; a1=$(addc feature/two2 "$T/m/co"); addc feature/two2 "$T/m/clean" >/dev/null; a2=$(addc feature/two2 "$T/m/key"); d0=$(tip develop); h=$(tip feature/two2)
run $F verify two2
[ $rc = 1 ] && code verify-not-finishable "feature verify" && grep -q 'checks=finish-trailer-rejected"' "$T/e" && [ ! -e "$T/ran" ] && [ ! -e "$REC/app-feature_two2.json" ] \
  && sawf "  finish-trailer-rejected: 2 commit(s) of feature/two2 that no long-lived branch holds carry an attribution line the project refuses (${a1:0:12} line 3: \"$CO\" (review.trailer_policy is reject); ${a2:0:12} line 3: \"Signed-off-by: Example Author <author@example.com>\" (review.reject_trailers names Signed-off-by)); clear it: clean the feature's runs first, then reword (git commit --amend for the tip; git rebase -i --rebase-merges develop with reword for an older commit, merge -c for a merge; a merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word), then verify the new head" \
  && ok "feature verify refuses a head with refused lines (verify-not-finishable, the check named with each commit and line) before the suite runs" || no "verify: rc=$rc $(out)"
run $F verify two2 --checkpoint
[ $rc = 0 ] && [ -e "$T/ran" ] && sawf '  finish-trailer-rejected: 2 commit(s) of feature/two2 ' && sawf 'the run goes on as a deliberate checkpoint' && ok "with --checkpoint the same is a note and the run goes on" || no "checkpoint: rc=$rc $(out)"
for o in "" "--dry-run" "--plan 0123456789ab --approved go"; do
  # shellcheck disable=SC2086  # the options are words
  run $F finish --without-review two2 $o
  [ $rc = 1 ] && code finish-trailer-rejected "feature finish" && ! saw '^plan token: ' && [ "$(tip develop)" = "$d0" ] && [ "$(tip feature/two2)" = "$h" ] \
    && sawf "feature finish: 2 commit(s) of feature/two2 carry an attribution line the project refuses (review.trailer_policy reject): ${a1:0:12}, ${a2:0:12}; nothing was run, merged, moved or pushed" \
    && sawf "Reword them on feature/two2, which no long-lived branch holds: clean the feature's runs first (qargi local clean RUN), then git commit --amend for the tip, or git rebase -i --rebase-merges develop with reword (merge -c for a merge commit). A merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word. Then qargi feature verify two2 (a pass counts only at the head it ran on) and finish" \
    && ok "feature finish ${o:-(plan)} refuses the head although its suite passed: both commits named, develop unmoved" || no "finish $o: rc=$rc $(out)"
done

# a check that cannot be made: verify says what clears the cause it met; the repair of the repository is named for a cause that is git's alone
shim() { # TOOL PATTERN: a TOOL first on PATH that fails when its arguments match PATTERN, and else is the real one
  mkdir -p "$T/shim"; printf '#!/usr/bin/env bash\ncase "$*" in %s) exit 5;; esac\nexec %q "$@"\n' "$2" "$(type -P "$1")" > "$T/shim/$1"; chmod +x "$T/shim/$1"; }
cannot() { # NAME WHY FIX: feature verify two2 with the shims refuses before the suite and says WHY and FIX
  PATH=$T/shim:$PATH run $F verify two2; rm -rf "$T/shim"
  [ $rc = 1 ] && code verify-not-finishable "feature verify" && [ ! -e "$T/ran" ] && { [ "$1" = git ] || ! sawf 'git fsck'; } \
    && out | grep -qE "^  finish-trailer-rejected: the attribution lines of the commits of feature/two2 that no long-lived branch holds could not be checked \($2\), and finish refuses until they can be; clear it: $3\$" \
    && ok "a check that cannot be made ($1): verify refuses and names what clears that cause" || no "cannot $1: rc=$rc $(out)"
}
rm -f "$T/ran"
shim mktemp '*/qargi-trailers.*'; cannot "no temporary directory" "no temporary directory could be made under .*" "make room under .*, or set TMPDIR to a directory that can be written"
shim jq '*".[]? | tostring"*'; cannot "the keys unread" "review.reject_trailers could not be read" "see that jq runs and that review.reject_trailers of app is a list of trailer keys \(qargi project validate app\)"
shim grep '*co-authored-by*'; cannot "the message unread" "the message of ${a1:0:12} could not be read" "see that files under .* can be written and read"
shim git '*" rev-list --reverse "*'; cannot git "the commits of ${h:0:12} that no long-lived branch holds could not be listed" "repair the repository \(git fsck; git fetch --unshallow for a shallow clone\)"
start nu; p=$(tip feature/nu)
c=$( { printf 'tree %s\nparent %s\nauthor t <t@example.net> 1700000000 +0000\ncommitter t <t@example.net> 1700000000 +0000\n\n' "$(git -C "$R" rev-parse "$p^{tree}")" "$p"; printf 'task\000\n\n%s\n' "$CO"; } | git -C "$R" hash-object -t commit -w --stdin --literally)
git -C "$R" update-ref refs/heads/feature/nu "$c"; run $F verify nu
[ $rc = 1 ] && [ ! -e "$T/ran" ] && ! sawf 'git fsck' && sawf "could not be checked (the commit ${c:0:12} holds a NUL byte, and git does not show what stands behind it), and finish refuses until they can be; clear it: reword ${c:0:12} on this branch, as a commit with a refused line is reworded: git then writes it anew without that byte" \
  && ok "a commit with a NUL byte: verify refuses before the suite and says to reword it" || no "verify nul: rc=$rc $(out)"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/nu; git -C "$w" commit -q --amend --allow-empty -m "task, reworded"; git -C "$R" worktree remove --force "$w"
run $F verify nu; [ $rc = 0 ] && ok "and after the reword it passes" || no "nul reworded: rc=$rc $(out)"

fi
# 12b. the way the refusal names clears it; the plan line; a rule switched off or changed after the plan makes the plan stale
if sec b; then
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/two2
GIT_SEQUENCE_EDITOR='sed -i s/^pick/reword/' GIT_EDITOR='sed -i -E "/^(Co-Authored|Signed-off)/d"' git -C "$w" rebase -q -i --rebase-merges develop >/dev/null 2>&1; git -C "$R" worktree remove --force "$w"
plan two2; [ $rc = 1 ] && saw 'the whole suite has no passing run at the head of feature/two2' && ok "after the reword the pass of the old head does not count" || no "old pass: rc=$rc $(out)"
rm -f "$T/ran"; run $F verify two2; [ $rc = 0 ] && [ -e "$T/ran" ] && ok "after git rebase -i --rebase-merges develop with reword the new head is verified" || no "verify reworded: rc=$rc $(out)"
PL='attribution lines (review.trailer_policy reject; also refused: Signed-off-by, Assisted-*): none in the 3 commit(s) of feature/two2 that no long-lived branch holds'
plan two2; t1=$TOK
[ $rc = 0 ] && [ -n "$t1" ] && [ "$(grep -A1 '^merge into: develop$' "$T/o" | tail -1)" = "$PL" ] && [ "$(jq -c '[.basis[]? | select(.label == "trailer-policy")] | length' "$T/s/plans/$t1.json")" = 1 ] \
  && ok "the plan of a clean head has the line of the rule after 'merge into: develop', and its record the label trailer-policy" || no "plan: rc=$rc $(out) $(cat "$T/s/plans/$t1.json")"
run $F finish --without-review two2 --dry-run; [ $rc = 0 ] && saw '^invalidated by: .*, push, proof, trailer-policy, without-review$' && ok "a dry run names trailer-policy among what invalidates the plan" || no "dry: rc=$rc $(out)"
for q in '.' '.review = {trailer_policy: "reject", reject_trailers: ["Signed-off-by"]}'; do
  answers "$q | .test_command = \"echo ran >> $T/ran\""; run $F finish --without-review two2 --plan "$t1" --approved go
  [ $rc = 1 ] && code plan-stale "feature finish" && grep -q 'moved=trailer-policy' "$T/e" && [ "$(tip develop)" = "$d0" ] && ok "review answers changed after the plan ($q): plan-stale, moved trailer-policy" || no "stale $q: rc=$rc $(out)"
done
fans "$RULE"; run $F finish --without-review two2 --plan "$t1" --approved go
[ $rc = 0 ] && [ "$(tip develop)" != "$d0" ] && ! tip feature/two2 >/dev/null && ok "with the rule as planned the finish goes through" || no "finish: rc=$rc $(out)"

# the text followed for a commit below a merge that was resolved by hand to the branch's own content: the merge and the commit it brought in stay in the history
start hm; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" develop
echo theirs > "$w/f"; git -C "$w" add f; git -C "$w" commit -q -m "their f"; side=$(git -C "$w" rev-parse HEAD); git -C "$w" switch -q feature/hm
echo ours > "$w/f"; git -C "$w" add f; git -C "$w" commit -q -F "$T/m/co"; git -C "$w" merge -q "$side" >/dev/null 2>&1; echo ours > "$w/f"; git -C "$w" add f; git -C "$w" commit -q -m "Merge their f"; h=$(tip feature/hm)
HAND="merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word"
for v in "verify a" "finish A"; do
  run $F "${v% *}" hm; [ $rc = 1 ] && sawf "${v#* } $HAND" && ok "feature ${v% *} says how a merge resolved by hand survives the reword" || no "hm ${v% *}: rc=$rc $(out)"
done
GIT_SEQUENCE_EDITOR='sed -i "s/^pick/reword/"' GIT_EDITOR='sed -i "/^Co-Authored/d"' git -C "$w" rebase -q -i --rebase-merges develop >/dev/null 2>&1; rrc=$?
echo ours > "$w/f"; git -C "$w" add f; git -C "$w" commit -q --no-edit; GIT_EDITOR=true git -C "$w" rebase --continue >/dev/null 2>&1; git -C "$R" worktree remove --force "$w"
run $F verify hm
[ $rrc != 0 ] && [ $rc = 0 ] && [ "$(tip feature/hm)" != "$h" ] && git -C "$R" diff --quiet "$h" feature/hm && [ "$(git -C "$R" rev-list --merges --count develop..feature/hm)" = 1 ] && [ "$(git -C "$R" log --format=%s develop..feature/hm | grep -cx 'their f')" = 1 ] \
  && ok "a commit below a merge resolved to the branch's own content is reworded as the text says: the merge and what it merged are still there, and the head is verified" || no "merge kept: $rrc $rc $(git -C "$R" log --graph --oneline develop..feature/hm) $(out)"

offn=0
fi
# 12c. the rule off: a refused line passes, no line of the plan speaks of it, and the token is the one of the nine lines it had before
if sec c; then
for q in '.' '.review = {trailer_policy: "none", reject_trailers: ["Signed-off-by"]}'; do
  fans "$q"; n=off$((++offn)); start $n; addc feature/$n "$T/m/co" >/dev/null; run $F verify $n; vrc=$rc; run $F finish $n; TOK=$(tok < "$T/o"); d0=$(tip develop)
  pf=$(sed -n 's/^proof line: //p' "$T/o" | tr -d '\n' | sha256sum | cut -c1-40)
  want=$(printf '%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n' app "feature/$n" "$(tip "feature/$n")" "$d0" '' local '' '' "$pf" | sha256sum | cut -c1-12)
  [ $vrc = 0 ] && [ $rc = 0 ] && [ "$TOK" = "$want" ] && ! saw 'attribution|trailer' && [ "$(sed -n 3p "$T/o")" = "finish feature $n of app: merge feature/$n into develop with --no-ff, delete the branch" ] && ok "rule off ($q): verify passes, the plan says nothing of it and its token is the one of the nine lines" || no "off $q: $vrc $rc $TOK want $want $(out)"
  run $F finish $n --dry-run; saw '^invalidated by: project, branch, head, develop, keep, delete-merged, origin-branch, push, proof$' && ok "and a dry run names the labels it named before" || no "off dry: $(out)"
  plan $n; run $F finish --without-review $n --plan "$TOK" --approved go; [ $rc = 0 ] && [ "$(tip develop)" != "$d0" ] && ok "and the finish goes through" || no "off finish: rc=$rc $(out)"
done

fi
# 12d. a fork: the upstream line's commit is not read, one of the overlay is; develop holds the refused lines of 12c and nothing of them is read
if sec d; then
FORK="$RULE | .upstream = {remote: \"upstream\", branch: \"main\"}"
fans "$FORK"; start fk; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/fk; git -C "$w" merge -q --no-ff -m "Merge branch 'upstream' into feature/fk" upstream; git -C "$R" worktree remove --force "$w"
run $F verify fk; vrc=$rc; plan fk
[ $vrc = 0 ] && [ $rc = 0 ] && saw 'none in the 1 commit\(s\) of feature/fk that no long-lived branch holds; the upstream line \(upstream\) is a third party.s and is not read$' && ok "a fork finishes with a co-author line in an upstream commit; the plan says that line is not read" || no "fork: $vrc $rc $(out)"
c=$(addc feature/fk "$T/m/star"); run $F verify fk; vrc=$rc; run $F finish --without-review fk
[ $vrc = 1 ] && [ $rc = 1 ] && code finish-trailer-rejected "feature finish" && saw "count=1 commits=${c:0:12}\"" && ok "and is refused for a line in the overlay" || no "overlay: $vrc $rc $(out)"

fi
# 12e. a join: a member's commit is read, and the texts say where it is cleared
if sec e; then
fans "$RULE"; for n in ja jb; do start $n; done; addc feature/ja "$T/m/clean" >/dev/null; c=$(addc feature/jb "$T/m/co"); start jn
for n in ja jb; do run $F merge jn feature/$n; [ $rc = 0 ] || no "join merge $n: $(out)"; done
J="feature/jn is a join: reword a member's commit in the member's own feature, then rebuild the join from its members"
run $F verify jn; [ $rc = 1 ] && saw "finish-trailer-rejected: 1 commit\(s\) of feature/jn .*${c:0:12} line 3" && sawf "$J" && ok "a join whose member carries a refused line is refused by verify, which says to reword it in the member" || no "join verify: rc=$rc $(out)"
run $F finish --without-review jn; [ $rc = 1 ] && code finish-trailer-rejected "feature finish" && sawf "$J" && ok "and by finish" || no "join finish: rc=$rc $(out)"

fi
# 12f. a hook on the merge the finish makes
if sec f; then
hook() { printf '#!/bin/sh\ngrep -q "^Merge branch .* into develop" "$1" || exit 0\n%s\n' "$1" > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"; }
start hk; addc feature/hk "$T/m/clean" >/dev/null; run $F verify hk; plan hk; t1=$TOK; d0=$(tip develop); h=$(tip feature/hk)
hook "echo >> \"\$1\"; echo '$CO' >> \"\$1\""
run $F finish --without-review hk --plan "$t1" --approved go
m=$(sed -n 's/^  more: \([0-9a-f]\{12\}\) is the merge this finish made; line [0-9]* of its message: .*/\1/p' "$T/e")
[ $rc = 1 ] && code finish-trailer-rejected "feature finish" && [ -n "$m" ] && [ "$(git -C "$R" rev-parse "$m^2")" = "$h" ] && [ "$(tip develop)" = "$d0" ] && [ "$(tip feature/hk)" = "$h" ] && ! ls "$T"/s/finish-intent/*hk* >/dev/null 2>&1 \
  && sawf "\"$CO\" (review.trailer_policy is reject). qargi did not write that line: a commit-msg or prepare-commit-msg hook, a commit template or the runtime's attribution text added it. Remove it there (git config core.hooksPath, .git/hooks, commit.template), then run qargi feature finish hk again" && ! saw 'The merge is kept' \
  && ok "a hook that appends a co-author line to the finish merge: refused, nothing moved, no intent record" || no "hook appends: rc=$rc $(out)"
hook "sed -i 's/result pass/result best/' \"\$1\"; echo '$CO' >> \"\$1\""
run $F finish --without-review hk --plan "$t1" --approved go
[ $rc = 0 ] && [ "$(git -C "$R" log -1 --format=%B develop)" = "Merge branch 'feature/hk' into develop" ] && ok "a hook that edits the claim and adds a line: the merge is made again with the subject alone, and passes" || no "hook edits: rc=$rc $(out)"
rm -f "$R/.git/hooks/commit-msg"

fi
# 12g. a merge made by hand and given with --resolved: what a third parent brings is read before anything moves; the number of parents refuses nothing
if sec g; then
start tp; addc feature/tp "$T/m/clean" >/dev/null; run $F verify tp; plan tp; t1=$TOK; d0=$(tip develop); h=$(tip feature/tp); KEPT=$T/s/conflicts/app-feature-tp-into-develop
printf "Merge branch 'feature/tp' into develop\n\n%s\n\n[claim] The line above is what qargi feature finish read from its verify record and it proves nothing by itself.\n" "$(sed -n 's/^proof line: //p' "$T/o")" > "$T/m/tp"
byhand() { # MSGFILE: a merge of develop, feature/tp and a third commit with that message waits as a resolved one; prints the third commit
  local x m; x=$(git -C "$R" commit-tree "$h^{tree}" -p "$h~1" < "$1"); m=$(git -C "$R" commit-tree "$h^{tree}" -p "$d0" -p "$h" -p "$x" < "$T/m/tp"); git -C "$R" worktree add -q --detach "$KEPT" "$m"; echo "$x"; }
x=$(byhand "$T/m/co")
for i in "taken now" "kept from before"; do
  run $F finish --without-review tp --resolved --plan "$t1" --approved go
  [ $rc = 1 ] && code finish-trailer-rejected "feature finish" && saw "count=1 commits=${x:0:12}\"" && [ "$(tip develop)" = "$d0" ] && [ "$(tip feature/tp)" = "$h" ] && [ -f "$KEPT.done" ] && ! ls "$T"/s/finish-intent/*tp* >/dev/null 2>&1 \
    && sawf ". They came in with the merge into develop as built ($(cut -d' ' -f3 "$KEPT.done" | cut -c1-12)): the commits of feature/tp at the head the plan covers have no such line. The merge has to be made anew, from develop and feature/tp alone. The merge is kept in $KEPT.done and would be used again: rm $KEPT.done, then run the finish again without --resolved" \
    && ok "a refused line behind the third parent of a resolved merge ($i): refused, nothing moved, the kept file named" || no "third parent $i: rc=$rc $(out)"
done
{ cat "$T/m/tp"; echo "$CO"; } > "$T/m/kept"; m=$(git -C "$R" commit-tree "$h^{tree}" -p "$d0" -p "$h" < "$T/m/kept"); sed -i "s/[0-9a-f]*$/$m/" "$KEPT.done"
run $F finish --without-review tp --resolved --plan "$t1" --approved go
[ $rc = 1 ] && code finish-trailer-rejected "feature finish" && sawf "${m:0:12} is the merge this finish made; line 6 of its message" && sawf "then run qargi feature finish tp again. The merge is kept in $KEPT.done and would be used again: rm $KEPT.done, then run the finish again without --resolved" && [ "$(tip develop)" = "$d0" ] \
  && ok "a kept merge whose own message has the line is refused, with the file to remove" || no "kept merge: rc=$rc $(out)"
# the secret scan of the finish refuses every merge of more than two parents (it cannot read what only the merge adds): that is the answer for the ones this check passes
rm -f "$KEPT.done"; byhand "$T/m/clean" >/dev/null; run $F finish --without-review tp --resolved --plan "$t1" --approved go
[ $rc = 1 ] && code finish-secret-scan "feature finish" && ! saw finish-trailer-rejected && ok "a third parent whose commits are clean passes this check (the secret scan answers, as before): no merge is refused here for its number of parents" || no "clean third parent: rc=$rc $(out)"
rm -f "$KEPT.done"; run $F finish --without-review tp --plan "$t1" --approved go; [ $rc = 0 ] && [ "$(tip develop)" != "$d0" ] && ok "and with the kept file removed the finish makes the merge anew and goes through" || no "anew: rc=$rc $(out)"
fans '.'; start tq; addc feature/tq "$T/m/clean" >/dev/null; run $F verify tq; plan tq; d0=$(tip develop); h=$(tip feature/tq); KEPT=$T/s/conflicts/app-feature-tq-into-develop
printf "Merge branch 'feature/tq' into develop\n\n%s\n" "$(sed -n 's/^proof line: //p' "$T/o")" > "$T/m/tp"; x=$(byhand "$T/m/co")
run $F finish --without-review tq --resolved --plan "$TOK" --approved go
[ $rc = 1 ] && code finish-secret-scan "feature finish" && ! saw finish-trailer-rejected && [ -n "$x" ] && ok "with the rule off a refused line behind a third parent is not this check's (the secret scan answers, as before)" || no "rule off, third parent: rc=$rc $(out)"

fi
# 12h. a run whose work was applied, merged and cleaned; a key added after it; an amend of its commit, a new verify and the finish
if sec h; then
mkdir -p "$T/shm" "$T/scr"; export QARGI_RUN_TMP=$T/shm
fans '.review = {trailer_policy: "reject"} | .models = {provider: {local: "claude-code", cloud: "claude-platform"}}'; start rn
RUN=$($DA local prepare --repo "$R" --base feature/rn --slug rn-task --scratch "$T/scr" 2>/dev/null | sed -n 's/^RUN=//p')
( cd "$RUN/clone" || exit 1; B=$(git rev-parse HEAD); echo r > run.txt; git add -A; git commit -q -m "add run.txt" -m "The file the task asks for." -m "Signed-off-by: Example Author <author@example.com>"
  mkdir -p "$RUN/out/patches"; git format-patch -q -o "$RUN/out/patches" "$B..HEAD"; echo "# series" > "$RUN/out/series.md"
  jq -n --arg s "$(git rev-parse HEAD)" '{status:"DONE", commits:[{sha:$s, subject:"add run.txt"}], gates:[{name:"secret-scan", command:"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result:"pass", exit_code:0, verdict_line:"secret-scan pass 1 commits, 0 allowed"}],
    commit_advice:[{sha:$s, subject:"add run.txt", why_separate:"x", depends_on:[], builds_alone:true}], patch_groups:[{name:"g", why:"one change", commits:[$s]}]}' > "$RUN/out/manifest.json" )
run $DA review apply "$RUN"; arc=$rc; run $F merge rn agent/rn-task; mrc=$rc; run $DA local clean "$RUN"
[ $arc = 0 ] && [ $mrc = 0 ] && [ $rc = 0 ] && [ ! -d "$RUN" ] && ok "(setup) a run's series is applied, merged and the run cleaned under the rule without the key" || no "run: $arc $mrc $rc $(out)"
fans "$RULE"; c=$(git -C "$R" log --no-merges -1 --format=%H feature/rn); run $F verify rn
[ $rc = 1 ] && saw "finish-trailer-rejected: 1 commit\(s\) of feature/rn .*${c:0:12} line 5: \"Signed-off-by: " && ok "a key added later is held against a member's commit that review check had passed" || no "later key: rc=$rc $(out)"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/rn
GIT_SEQUENCE_EDITOR='sed -i s/^pick/reword/' GIT_EDITOR='sed -i /^Signed-off/d' git -C "$w" rebase -q -i --rebase-merges develop >/dev/null 2>&1; git -C "$R" worktree remove --force "$w"
run $F verify rn; vrc=$rc; plan rn; run $F finish --without-review rn --plan "$TOK" --approved go
[ $vrc = 0 ] && [ $rc = 0 ] && git -C "$R" cat-file -e develop:run.txt && ok "and after the reword, a new verify and the finish pass, the run being clean already" || no "rn: $vrc $rc $(out)"

fi
# 12i. a finish cut off after its push is completed without the check, and verify makes none either while it waits
if sec i; then
git init -q --bare "$T/o.git"; git -C "$R" remote add origin "$T/o.git"; git -C "$R" push -q origin master develop
printf '#!/usr/bin/env bash\ncase " $* " in *" push --porcelain --no-progress --atomic "*) %q "$@"; exit 1;; esac\nexec %q "$@"\n' "$REALGIT" "$REALGIT" > "$T/m/git"; mkdir "$T/lie"; mv "$T/m/git" "$T/lie/git"; chmod +x "$T/lie/git"
fans '.'; start ct; addc feature/ct "$T/m/co" >/dev/null; run $F verify ct; plan ct; d0=$(tip develop)
PATH=$T/lie:$PATH run $F finish --without-review ct --plan "$TOK" --approved go; crc=$rc; fans "$RULE"
run $F verify ct; vrc=$rc; vok=''; saw 'a finish of ct was cut off' && ! saw finish-trailer-rejected && vok=1
plan ct; prc=$rc; run $F finish --without-review ct --plan "$TOK" --approved go
[ $crc != 0 ] && [ $vrc = 0 ] && [ -n "$vok" ] && [ $prc = 0 ] && [ $rc = 0 ] && [ "$(tip develop)" != "$d0" ] && ok "a finish whose commits origin holds already is completed under a rule switched on since" || no "cut off: $crc $vrc '$vok' $prc $rc $(out)"
tmp_empty && ok "and TMPDIR is empty at the end" || no "TMPDIR holds: $(ls -A "$T/tmp")"
fi
fi
if part release; then
# 13. the release side, in a repository of its own with an origin and a fake gh
R=$T/rel; O=$T/rel.git; mkdir -p "$T/bin"; cp "$ROOT/tests/fixtures/release/gh" "$T/bin/gh"; chmod +x "$T/bin/gh"; export PATH=$T/bin:$PATH
git init -q -b master "$R"; git init -q --bare "$O"
git -C "$O" config maintenance.auto false   # a push starts it in this repository, which does not see the setting of tests/hermetic.sh, and save copies the repository
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" checkout -q -b parked
L="$DA release"; C=$T/s/conflicts
ot() { git -C "$O" rev-parse -q --verify "refs/$1" 2>/dev/null; }
rplan() { run $L "$@"; TOK=$(tok < "$T/o"); }   # VERB VERSION [OPTION]: the plan, its token in TOK
apply() { rplan "$@"; [ -n "$TOK" ] || { no "(setup) no plan of $*: $(out)"; return 1; }; run $L "$@" --plan "$TOK" --approved go; }
must() { "$@"; [ $rc = 0 ] || no "(setup) $*: rc=$rc $(out)"; }
state() { printf '%s ' "$(tip master)" "$(tip develop)" "$(ot heads/master)" "$(ot heads/develop)"; git -C "$R" tag -l | paste -sd' '; find "$T/s/finish-intent" -name '*.json' 2>/dev/null; }
save() { rm -rf "$T/snap"; mkdir "$T/snap"; cp -a "$R" "$O" "$T/s" "$T/app.pr" "$T/snap/"; }   # the two repositories, the state and the pull request, for back
back() { rm -rf "$R" "$O" "$T/s"; cp -a "$T/snap/." "$T/"; }   # each case of a finish starts from the same state, whatever the one before it did
mkrel() { # BRANCH VERSION FROM: a release or hotfix branch as start leaves it, made with git alone
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q -b "$1" "$w" "$3"; echo "$2" > "$w/VERSION"; sed -i "s/^## \[Unreleased\]\$/&\n\n## [$2] - 2026-01-02\n\n- the notes of $2/" "$w/CHANGELOG.md"
  git -C "$w" commit -qam "Bumped version to $2"; git -C "$R" worktree remove --force "$w"
}
unmoved() { [ "$(state)" = "$S0" ]; }   # since S0=$(state): master, develop, here and at origin, the tags and the records of a finish
# develop holds, published, a commit with a refused line, and so does master
fans "$RULE"; addc master "$T/m/co" >/dev/null; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" develop; git -C "$w" merge -q --no-ff -m "Merge branch 'master' into develop" master; git -C "$R" worktree remove --force "$w"
dco=$(addc develop "$T/m/co"); git -C "$R" push -q origin master develop

# 13a. verify, push and its dry run refuse, naming the commits; a branch that is not there yet is develop, which is not read
run $L verify 0.2.0; [ $rc = 0 ] && [ -e "$T/ran" ] && ok "release verify before the branch exists runs the suite on develop, whose commits are not read" || no "verify on develop: rc=$rc $(out)"
rplan plan 0.2.0 --date 2026-01-02 --allow-empty-notes; CT=$TOK; run $L plan 0.2.0 --date 2026-01-02 --allow-empty-notes --plan "$CT" --approved "ship it"
rhook() { printf '#!/bin/sh\ngrep -q "^%s" "$1" || exit 0\necho >> "$1"; echo "%s" >> "$1"\n' "$1" "$CO" > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"; }   # a hook that adds a line to a message
rhook "Bumped version"; run $L start 0.2.0 --plan "$CT"; rm -f "$R/.git/hooks/commit-msg"; b1=$(tip release/0.2.0)   # the version commit gets a line from a hook
[ $rc = 0 ] && [ -n "$b1" ] || no "(setup) start under the cut: rc=$rc $(out)"
addc release/0.2.0 "$T/m/clean" >/dev/null; b2=$(addc release/0.2.0 "$T/m/key"); h=$(tip release/0.2.0); rm -f "$T/ran"; S0=$(state)
MORE="${b1:0:12} line 3: \"$CO\" (review.trailer_policy is reject); ${b2:0:12} line 3: \"Signed-off-by: Example Author <author@example.com>\" (review.reject_trailers names Signed-off-by). Reword them on release/0.2.0 in the worktree of qargi release fix 0.2.0, with its HEAD detached (git switch --detach; then git commit --amend for the tip, or git rebase -i --rebase-merges master with reword for an older one). A merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content, since ref record needs the same tree, and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word. Then qargi ref record --rewrite release/0.2.0 OLD NEW --why TEXT moves release/0.2.0 from OLD to NEW while origin has no such branch, and git switch release/0.2.0 takes it up again. A cut that stood at a commit written anew no longer covers the branch: release push then takes its own plan and the owner's words"
for o in "verify 0.2.0" "push 0.2.0" "push 0.2.0 --dry-run" "push 0.2.0 --plan $CT" "push 0.2.0 --plan 0123456789ab --approved go" "fix 0.2.0 --push"; do
  # shellcheck disable=SC2086  # the options are words
  run $L $o; v="release ${o%% *}"; [ "$v" != "release fix" ] || v="release push"
  [ $rc = 1 ] && code finish-trailer-rejected "$v" && ! saw '^plan token: |running the whole suite' && [ ! -e "$T/ran" ] && [ "$(tip release/0.2.0)" = "$h" ] && [ -z "$(ot heads/release/0.2.0)" ] && unmoved \
    && [ ! -e "$T/s/releases/app-release_0.2.0.json" ] && [ "$(sed -n 's/^  more: //p' "$T/e")" = "$MORE" ] \
    && sawf "$v: 2 commit(s) of release/0.2.0 carry an attribution line the project refuses (review.trailer_policy reject): ${b1:0:12}, ${b2:0:12}; nothing was run, merged, moved or pushed" \
    && ok "release $o refuses the head: both commits named, no run, nothing pushed" || no "release $o: rc=$rc $(out)"
done
m0=$(tip master); git -C "$R" update-ref refs/heads/master "$(git -C "$R" commit-tree -m snapshot 'master^{tree}')"; git -C "$R" remote remove origin; run $L verify 0.2.0
git -C "$R" update-ref refs/heads/master "$m0"; git -C "$R" remote add origin "$O"; git -C "$R" fetch -q origin
[ $rc = 1 ] && code finish-trailer-rejected "release verify" && sawf "git rebase -i --rebase-merges $(git -C "$R" merge-base develop release/0.2.0 | cut -c1-12) with reword" && ok "with a master that shares no history the reword starts where the branch left develop" || no "snapshot master: rc=$rc $(out)"
sawf "moves release/0.2.0 from OLD to NEW, and git switch release/0.2.0 takes it up again. Then run qargi release verify 0.2.0 again: without an origin release finish needs a passing run at the new head. A cut that stood at a commit written anew no longer covers the branch: release finish then takes its own plan and the owner's words" \
  && ! sawf 'release push then' && ok "without an origin the text names release verify and release finish, not release push" || no "no origin text: $(out)"

# 13b. the way the refusal names: reworded on a detached HEAD, recorded, pushed under its own plan; the cut no longer covers the branch; no commit of develop is written anew
w=$($L fix 0.2.0 2>/dev/null | sed -n 's/^worktree: //p'); git -C "$w" switch -q --detach
GIT_SEQUENCE_EDITOR='sed -i s/^pick/reword/' GIT_EDITOR='sed -i -E "/^(Co-Authored|Signed-off)/d"' git -C "$w" rebase -q -i --rebase-merges master >/dev/null 2>&1
# every commit since master is in that list and this editor rewords them all: the lead rewords only the commits named
git -C "$w" reset -q --hard "$h"; SHORT="${b1:0:7}|${b2:0:7}"
GIT_SEQUENCE_EDITOR="sed -i -E 's/^pick ($SHORT)/reword \\1/'" GIT_EDITOR='sed -i -E "/^(Co-Authored|Signed-off)/d"' git -C "$w" rebase -q -i --rebase-merges master >/dev/null 2>&1
h2=$(git -C "$w" rev-parse HEAD); run "$DA" ref record --rewrite release/0.2.0 "$h" "$h2" --why "attribution lines"; rrc=$rc; git -C "$w" switch -q release/0.2.0
[ $rrc = 0 ] && [ "$(tip release/0.2.0)" = "$h2" ] && [ "$h2" != "$h" ] && git -C "$R" merge-base --is-ancestor "$dco" "$h2" && [ "$(git -C "$R" merge-base develop "$h2")" = "$(tip develop)" ] \
  && ok "the commits named are reworded and the branch moved by ref record --rewrite; develop's commits below are the same ones" || no "reword: $rrc $(out)"
run $L push 0.2.0 --plan "$CT"; [ $rc = 1 ] && code cut-branch-moved "release push" && [ -z "$(ot heads/release/0.2.0)" ] && ok "the cut does not cover the rewritten branch (cut-branch-moved)" || no "cut push: rc=$rc $(out)"
sawf "  the token of the cut $CT does not cover this rule: the step reads the rule as the answers hold it now" && ok "and a step under the cut says that the cut's token does not cover the rule" || no "cut line: $(out)"
PL='attribution lines (review.trailer_policy reject; also refused: Signed-off-by, Assisted-*): none in the 3 commit(s) of release/0.2.0 that no long-lived branch holds'
rplan push 0.2.0; t1=$TOK
[ $rc = 0 ] && [ -n "$t1" ] && [ "$(grep -A1 '^push addresses: ' "$T/o" | tail -1)" = "$PL" ] && ! sawf 'does not cover this rule' && [ "$(jq -c '[.basis[]? | select(.lines != []) | .label]' "$T/s/plans/$t1.json")" = '["project","branch","head","push-dest","pull-request","trailer-policy"]' ] \
  && ok "the plan of push has the line of the rule, and its record the label trailer-policy" || no "push plan: rc=$rc $(out) $(cat "$T/s/plans/$t1.json")"
run $L push 0.2.0 --dry-run; [ $rc = 0 ] && saw '^invalidated by: project, branch, head, push-dest, pull-request, trailer-policy$' && ok "a dry run names trailer-policy among what invalidates it" || no "push dry: rc=$rc $(out)"
KEY1='.review = {trailer_policy: "reject", reject_trailers: ["Reviewed-by"]}'
for q in '.' "$KEY1"; do
  fans "$q"; run $L push 0.2.0 --plan "$t1" --approved go
  [ $rc = 1 ] && code plan-stale push && grep -q 'moved=trailer-policy' "$T/e" && [ -z "$(ot heads/release/0.2.0)" ] && ok "review answers changed after the plan of push ($q): plan-stale, moved trailer-policy" || no "stale push $q: rc=$rc $(out)"
done
# the head that is pushed is read again: develop goes back while the project's own preflight runs, so its commit below the release is on no long-lived branch any more
fans "$RULE | .release = {preflight: [\"git\", \"-C\", \"$R\", \"update-ref\", \"refs/heads/develop\", \"$dco~1\"]}"; run $L push 0.2.0 --plan "$t1" --approved go; [ "$(tip develop)" = "$(tip "$dco~1")" ] || no "(setup) the preflight did not run: $(out)"
[ $rc = 1 ] && code finish-trailer-rejected "release push" && saw "count=1 commits=${dco:0:12}\"" && [ -z "$(ot heads/release/0.2.0)" ] && ok "release push reads the head again right before the push: a line that came in after the plan was approved is refused" || no "second gate of push: rc=$rc $(out)"
git -C "$R" update-ref refs/heads/develop "$dco"
fans "$RULE"; run $L push 0.2.0 --plan "$t1" --approved go; git -C "$R" worktree remove "$w"; [ $rc = 0 ] && [ "$(ot heads/release/0.2.0)" = "$h2" ] && ok "with the rule as planned the reworded branch is pushed under its own plan" || no "push: rc=$rc $(out)"

# the text followed for a commit below a merge that was resolved by hand to the branch's own content: the merge and the commit it brought in stay in the history
git -C "$R" branch release/0.8.0 develop; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" develop
echo theirs > "$w/f"; git -C "$w" add f; git -C "$w" commit -q -m "their f"; side=$(git -C "$w" rev-parse HEAD); git -C "$w" switch -q release/0.8.0
echo ours > "$w/f"; git -C "$w" add f; git -C "$w" commit -q -F "$T/m/co"; git -C "$w" merge -q "$side" >/dev/null 2>&1; echo ours > "$w/f"; git -C "$w" add f; git -C "$w" commit -q -m "Merge their f"; h8=$(tip release/0.8.0)
run $L verify 0.8.0; [ $rc = 1 ] && sawf "and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word" || no "0.8.0: rc=$rc $(out)"
git -C "$w" switch -q --detach; GIT_SEQUENCE_EDITOR='sed -i "s/^pick/reword/"' GIT_EDITOR='sed -i "/^Co-Authored/d"' git -C "$w" rebase -q -i --rebase-merges develop >/dev/null 2>&1; rrc=$?
echo ours > "$w/f"; git -C "$w" add f; git -C "$w" commit -q --no-edit; GIT_EDITOR=true git -C "$w" rebase --continue >/dev/null 2>&1; n8=$(git -C "$w" rev-parse HEAD)
run "$DA" ref record --rewrite release/0.8.0 "$h8" "$n8" --why "attribution lines"; erc=$rc; run $L verify 0.8.0
[ $rrc != 0 ] && [ $erc = 0 ] && [ $rc = 0 ] && [ "$(tip release/0.8.0)" = "$n8" ] && [ "$(git -C "$R" rev-list --merges --count develop..release/0.8.0)" = 1 ] && [ "$(git -C "$R" log --format=%s develop..release/0.8.0 | grep -cx 'their f')" = 1 ] \
  && ok "a commit below a merge resolved to the branch's own content is reworded as the text says: the merge and what it merged are still there" || no "merge kept: $rrc $erc $rc $(git -C "$R" log --graph --oneline develop..release/0.8.0) $(out)"
git -C "$R" worktree remove --force "$w"; git -C "$R" branch -q -D release/0.8.0

# 13c. finish: the head (a key added after the push), the plan line and the token
S0=$(state); fans "$KEY1"; b3=$(addc release/0.2.0 "$T/m/key"); git -C "$R" push -q origin release/0.2.0; fans "$RULE"
for o in "" "--plan 0123456789ab --approved go"; do
  # shellcheck disable=SC2086
  run $L finish 0.2.0 $o
  [ $rc = 1 ] && code finish-trailer-rejected "release finish" && saw "count=1 commits=${b3:0:12}\"" && ! saw '^plan token: ' && unmoved && ! ls "$C"/*0.2.0* >/dev/null 2>&1 \
    && sawf "Reword them on release/0.2.0 in the worktree of qargi release fix 0.2.0, only commits origin does not have (it has release/0.2.0 at ${b3:0:12}): git commit --amend for the tip, or git rebase -i --rebase-merges ${b3:0:12} with reword for an older one. A merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word. That is where origin had it at the last fetch, and qargi never force-pushes: for a commit that is there already the owner replaces origin's branch by hand, or the version is abandoned" \
    && ok "release finish ${o:-(plan)} refuses a line of a key added after the push: nothing merged, tagged or moved, and what is left for a pushed branch" || no "finish $o: rc=$rc $(out)"
done
fans "$KEY1"; rplan finish 0.2.0; t1=$TOK
[ $rc = 0 ] && [ -n "$t1" ] && [ "$(grep -A1 '^merge into: master' "$T/o" | tail -1)" = 'attribution lines (review.trailer_policy reject; also refused: Reviewed-by): none in the 4 commit(s) of release/0.2.0 that no long-lived branch holds' ] \
  && [ "$(jq -c '[.basis[]? | .label] | .[-3:]' "$T/s/plans/$t1.json")" = '["pull-request","trailer-policy","checks"]' ] && ok "the plan of finish has the line and the label" || no "finish plan: rc=$rc $(out) $(cat "$T/s/plans/$t1.json")"
save; fans '.'; run $L finish 0.2.0 --plan "$t1" --approved go; [ $rc = 1 ] && code plan-stale finish && grep -q 'moved=trailer-policy' "$T/e" && unmoved && ok "the rule switched off after the plan of finish: plan-stale" || no "stale finish: rc=$rc $(out)"
back

# 13d. the merges finish makes: a hook's line, a merge made by hand with a third parent, and the files that keep a merge for the next run
fans "$KEY1"; K1=$C/app-release-0.2.0-into-master.done; MF=$C/app-release-0.2.0-into-develop.master; h=$(tip release/0.2.0); m0=$(tip master)
HK="qargi did not write that line: a commit-msg or prepare-commit-msg hook, a commit template or the runtime's attribution text added it. Remove it there (git config core.hooksPath, .git/hooks, commit.template), then run qargi release finish 0.2.0 again"
for q in "Merge branch 'release|master" "Merge tag|develop"; do
  rhook "${q%|*}"; run $L finish 0.2.0 --plan "$t1" --approved go
  [ $rc = 1 ] && code finish-trailer-rejected "release finish" && saw "^  more: [0-9a-f]{12} is the merge this finish made into ${q#*|}; line [0-9]+ of its message: " && sawf "$HK" && ! saw 'The merge is kept' && unmoved && [ ! -e "$MF" ] && [ ! -e "$K1" ] \
    && ok "a hook that adds a line to the merge into ${q#*|}: refused before anything is recorded, tagged or moved, no .master file left" || no "hook ${q#*|}: rc=$rc $(out) $(ls "$C")"
  back
done
x=$(git -C "$R" commit-tree "$h^{tree}" -p "$h~1" < "$T/m/co"); m=$(git -C "$R" commit-tree "$h^{tree}" -p "$m0" -p "$h" -p "$x" -m "Merge branch 'release/0.2.0'"); mkdir -p "$C"; git -C "$R" worktree add -q --detach "${K1%.done}" "$m"
for i in "taken now" "kept from before"; do
  run $L finish 0.2.0 --resolved --plan "$t1" --approved go
  [ $rc = 1 ] && code finish-trailer-rejected "release finish" && saw "count=1 commits=${x:0:12}\"" && unmoved && [ -f "$K1" ] && [ ! -e "$MF" ] \
    && sawf ". They came in with the merge into master as built (${m:0:12}): the commits of release/0.2.0 at the head the plan covers have no such line. The merge has to be made anew, from master and release/0.2.0 alone. The merge is kept in $K1 and would be used again: rm $K1, then run the finish again without --resolved" \
    && ok "a refused line behind the third parent of a resolved merge into master ($i): refused, the kept file named, no .master file" || no "third parent $i: rc=$rc $(out)"
done; back
m=$(printf "Merge branch 'release/0.2.0'\n\n%s\n" "$CO" | git -C "$R" commit-tree "$h^{tree}" -p "$m0" -p "$h"); mkdir -p "$C"; echo "$m0 $h $m" > "$K1"
run $L finish 0.2.0 --resolved --plan "$t1" --approved go
[ $rc = 1 ] && saw "^  more: ${m:0:12} is the merge this finish made into master; line 3 of its message" && sawf "$HK. The merge is kept in $K1 and would be used again: rm $K1, then" && [ ! -e "$MF" ] && unmoved && ok "a kept .done file whose merge has the line itself is refused" || no "kept done: rc=$rc $(out)"
back; mkdir -p "$C"; m=$(printf "Merge branch 'release/0.2.0'\n\n%s\n" "$CO" | git -C "$R" commit-tree "$h^{tree}" -p "$m0" -p "$h"); echo "$m0 $h $m" > "$MF"; P2=${MF%.master}; git -C "$R" worktree add -q --detach "$P2" develop
run $L finish 0.2.0 --plan "$t1" --approved go
[ $rc = 1 ] && code finish-trailer-rejected "release finish" && sawf "$HK. The merge is kept in $MF and would be used again: rm $MF; git -C $R worktree remove --force $P2, then run the finish again without --resolved" && [ "$(cat "$MF")" = "$m0 $h $m" ] && unmoved \
  && ok "a merge kept in the .master file is read when it is used again: refused, with the file and the second merge that waits on it to be removed" || no "kept master: rc=$rc $(out)"
back; mkdir -p "$C"
# the merge into develop by hand, with a third parent
nm=$(git -C "$R" commit-tree "$h^{tree}" -p "$m0" -p "$h" -m "Merge branch 'release/0.2.0'"); echo "$m0 $h $nm" > "$MF"; d0=$(tip develop)
x=$(git -C "$R" commit-tree "$h^{tree}" -p "$h~1" < "$T/m/co"); m=$(git -C "$R" commit-tree "$h^{tree}" -p "$d0" -p "$nm" -p "$x" -m "Merge tag '0.2.0' into develop"); git -C "$R" worktree add -q --detach "$P2" "$m"
run $L finish 0.2.0 --resolved --plan "$t1" --approved go
[ $rc = 1 ] && code finish-trailer-rejected "release finish" && saw "count=1 commits=${x:0:12}\"" && unmoved && [ -f "$MF" ] \
  && sawf "They came in with the merge into develop as built (${m:0:12})" && sawf "from develop and the merge into master alone. The merge is kept in $P2.done and would be used again: rm $P2.done, then run the finish again without --resolved" \
  && ok "a refused line behind the third parent of the merge into develop: refused before the secret scan, the clean .master file kept" || no "develop third parent: rc=$rc $(out)"
rm "$P2.done"; run $L finish 0.2.0 --plan "$t1" --approved go
[ $rc = 0 ] && [ "$(tip master)" = "$nm" ] && [ "$(ot "tags/0.2.0^{commit}")" = "$nm" ] && [ "$(ot heads/develop)" = "$(tip develop)" ] && [ ! -e "$MF" ] && ok "and with that file removed the finish goes through, over the clean merge that was kept" || no "finish: rc=$rc $(out)"

# 13e. a hotfix that goes into the open release branch: its own head is read in full; of that branch, whose push it makes, what neither a long-lived branch nor origin has
fans "$RULE"; mkrel release/0.3.0 0.3.0 develop; bp=$(tip release/0.3.0); b=$(addc release/0.3.0 "$T/m/co")
mkrel hotfix/0.2.1 0.2.1 master; addc hotfix/0.2.1 "$T/m/clean" >/dev/null
hh=$(tip hotfix/0.2.1); git -C "$R" update-ref refs/heads/hotfix/0.2.1 "$(git -C "$R" commit-tree "$hh^{tree}" -p "$hh" -p "$b" -m "Merge branch 'release/0.3.0' into hotfix/0.2.1")"
run $L push 0.2.1 --hotfix; [ $rc = 1 ] && saw "count=1 commits=${b:0:12}\"" && sawf 'qargi release fix 0.2.1 --hotfix, with' && ok "a hotfix that holds a refused commit of the open release branch is refused: the commit would reach master" || no "hotfix holds release: rc=$rc $(out)"
git -C "$R" update-ref refs/heads/hotfix/0.2.1 "$hh"; must apply push 0.2.1 --hotfix; saw 'attribution lines .*: none in the 2 commit\(s\) of hotfix/0.2.1 ' || no "hotfix push plan: $(out)"
S0=$(state); track() { git -C "$R" update-ref "$@"; }
TWO="Co-Authored-By: Example Agent <agent@example.com>\" (review.trailer_policy is reject). They are commits of the open release branch, not of hotfix/0.2.1: this finish merges the hotfix into release/0.3.0 and pushes it, and a commit that origin has is not reworded any more. Reword them on release/0.3.0 in the worktree of qargi release fix 0.3.0, "
two() { # WHAT TEXT: the plan of the finish is refused for b of release/0.3.0, before a line of it is printed; TEXT follows TWO, and then the way back to the hotfix
  [ $rc = 1 ] && code finish-trailer-rejected "release finish" && saw "\"branch\":\"release/0.3.0\"|release finish: 1 commit\(s\) of release/0.3.0 carry" && saw "count=1 commits=${b:0:12}\"" && ! saw '^plan token: |^merge into: ' && unmoved && [ "$(tip release/0.3.0)" = "$b" ] \
    && sed -n 's/^  more: //p' "$T/e" | grep -qF -- "${b:0:12} line 3: \"$TWO$2" && sawf ". Then run qargi release finish 0.2.1 --hotfix again" && ok "$1" || no "$1: rc=$rc $(out)"
}
track refs/remotes/origin/release/0.3.0 "$b"; run $L finish 0.2.1 --hotfix; track -d refs/remotes/origin/release/0.3.0
two "a hotfix finish that would publish a refused commit of the open release branch is refused before its plan, with the way to clear it there; a remote-tracking ref that says origin has it does not count" "with its HEAD detached (git switch --detach; then git commit --amend for the tip, or git rebase -i --rebase-merges $(git -C "$R" merge-base --is-ancestor master "$b" && echo master || git -C "$R" merge-base develop "$b" | cut -c1-12) with reword"
[ -z "$(ot heads/release/0.3.0)" ] || no "release/0.3.0 is on origin"
git -C "$R" config remote.origin.url "$T/gone.git"; run $L finish 0.2.1 --hotfix; git -C "$R" config remote.origin.url "$O"
[ $rc = 1 ] && sawf "release finish: this finish pushes release/0.3.0 too, the check of the attribution lines of its commits does not pass, and which of them origin has already could not be asked (" && ! saw '^plan token: ' && ok "an origin that cannot be asked is a check that could not be made" || no "origin gone: rc=$rc $(out)"
save; git -C "$R" remote remove origin; run $L finish 0.2.1 --hotfix; [ $rc = 0 ] && saw '^plan token: ' && saw '^push: no, ' && ok "a finish that pushes nothing publishes nothing: its plan is offered" || no "no origin: rc=$rc $(out)"; back
# origin has the branch, but not the commit: reworded above what origin has, as the text says, and the hotfix is free
git -C "$R" push -q origin "$bp:refs/heads/release/0.3.0"; run $L finish 0.2.1 --hotfix
two "a refused commit above what origin has of the release branch is refused too, with the way to reword it there" "only commits origin does not have (it has release/0.3.0 at ${bp:0:12}): git commit --amend for the tip, or git rebase -i --rebase-merges ${bp:0:12} with reword for an older one. A merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word. Then run"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" release/0.3.0; git -C "$w" commit -q --amend -m "a clean message"; git -C "$R" worktree remove --force "$w"
rplan finish 0.2.1 --hotfix; [ $rc = 0 ] && [ -n "$TOK" ] && git -C "$R" push -q origin release/0.3.0 2>/dev/null && ok "reworded that way the hotfix is planned, and the release branch goes out by a plain push" || no "reworded above origin: rc=$rc $(out)"
back
# origin pushes to a second address that lacks the branch, and the one it fetches from has the commit: no rewording is offered, the other address is brought level by hand
save; git -C "$R" push -q origin release/0.3.0; cp -a "$O" "$T/rel2.git"; git -C "$T/rel2.git" update-ref -d refs/heads/release/0.3.0; git -C "$R" remote set-url --add origin "$T/rel2.git"; run $L finish 0.2.1 --hotfix
[ $rc = 1 ] && code finish-trailer-rejected "release finish" && saw "count=1 commits=${b:0:12}\"" && ! sawf 'ref record --rewrite' && ! saw '^plan token: ' \
  && sawf "The addresses of origin do not agree on release/0.3.0: the one git fetches from has it at ${b:0:12}, with such a commit in it, and an address this finish pushes to lacks that commit. It cannot be reworded any more (qargi ref record refuses a branch that origin has). Bring the other address level by hand first (git push ADDRESS $b:refs/heads/release/0.3.0); qargi does not make that push. Then run qargi release finish 0.2.1 --hotfix again" \
  && ok "addresses of origin that do not agree: the way out is to bring the other one level by hand" || no "two addresses: rc=$rc $(out)"
git -C "$R" push -q "$T/rel2.git" "$b:refs/heads/release/0.3.0"; run $L finish 0.2.1 --hotfix; [ $rc = 0 ] && saw '^plan token: ' && ok "and then the hotfix is planned" || no "level: rc=$rc $(out)"
back; rm -rf "$T/rel2.git"
# origin has the commit: the hotfix goes through
git -C "$R" push -q origin release/0.3.0; track -d refs/remotes/origin/release/0.3.0; b4=$(git -C "$R" commit-tree "$b^{tree}" -p "$b" < "$T/m/co")
fans "$RULE | .release = {finish_check: \"git -C $R update-ref refs/heads/release/0.3.0 $b4\"}"; rplan finish 0.2.1 --hotfix; t1=$TOK
[ $rc = 0 ] && [ -n "$t1" ] && ok "a refused commit of the release branch that origin has already does not stop the hotfix" || no "origin has it: rc=$rc $(out)"
run $L finish 0.2.1 --hotfix --plan "$t1" --approved go; [ "$(tip release/0.3.0)" = "$b4" ] || no "(setup) the finish check did not run: $(out)"
[ $rc = 1 ] && code finish-trailer-rejected "release finish" && saw "count=1 commits=${b4:0:12}\"" && unmoved && ! ls "$C"/*0.2.1* >/dev/null 2>&1 && ok "the release branch is read again right before the merges: a commit it got while finish_check ran is refused" || no "moved meanwhile: rc=$rc $(out)"
git -C "$R" update-ref refs/heads/release/0.3.0 "$b"; fans "$RULE"; run $L finish 0.2.1 --hotfix --plan "$t1" --approved go; cp=$C/app-hotfix-0.2.1-into-release_0.3.0
[ $rc = 3 ] && [ -d "$cp" ] || no "(setup) the hotfix does not stop on the conflict with release/0.3.0: rc=$rc $(out)"
echo 0.3.0 > "$cp/VERSION"; keep_hotfix_section "$cp" 0.2.1; git -C "$cp" add -A; git -C "$cp" commit -q --no-edit
run $L finish 0.2.1 --hotfix --resolved --plan "$t1" --approved go
[ $rc = 0 ] && [ "$(tip 0.2.1)" = "$(tip master)" ] && git -C "$R" merge-base --is-ancestor 0.2.1 release/0.3.0 && [ "$(ot heads/release/0.3.0)" = "$(tip release/0.3.0)" ] && git -C "$R" merge-base --is-ancestor "$b" release/0.3.0 \
  && ok "and it is merged and pushed into that branch" || no "hotfix into release: rc=$rc $(out)"
run $L verify 0.3.0; [ $rc = 1 ] && saw "count=1 commits=${b:0:12}\"" && ok "and the release itself is refused for it" || no "release after hotfix: rc=$rc $(out)"
git -C "$R" push -q origin :release/0.3.0

# 13f. develop is never read, also when repo.long_lived does not name it
git -C "$R" update-ref refs/heads/release/0.3.0 "$b~1"; rm -rf "$T/s/release/"*; dd=$(addc develop "$T/m/co"); git -C "$R" branch -f release/0.4.0 develop
answers "$RULE | .repo.long_lived = [\"master\"] | .test_command = \"echo ran >> $T/ran\""; run $L verify 0.4.0
[ $rc = 0 ] && [ -n "$dd" ] && ok "a commit of develop is not read for a release when repo.long_lived names master alone" || no "long_lived master: rc=$rc $(out)"
git -C "$R" branch -q -D release/0.4.0 release/0.3.0

# a branch that shares no history with master is joined by the push: the label stands before the ones of the join, and the head with the join commit is read again
fans "$RULE"; git -C "$R" branch release/0.9.0 develop; addc release/0.9.0 "$T/m/clean" >/dev/null; m0=$(tip master); git -C "$R" update-ref refs/heads/master "$(git -C "$R" commit-tree -m snapshot 'master^{tree}')"
rplan push 0.9.0; t1=$TOK; run $L push 0.9.0 --plan "$t1" --approved go; git -C "$R" update-ref refs/heads/master "$m0"
[ $rc = 0 ] && [ "$(ot heads/release/0.9.0)" = "$(tip release/0.9.0)" ] && [ "$(jq -c '[.basis[]? | select(.lines != []) | .label] | .[-4:]' "$T/s/plans/$t1.json")" = '["pull-request","trailer-policy","join","master"]' ] \
  && ok "a push that joins the history of master goes through under the rule, its label before those of the join" || no "join: rc=$rc $(out)"
git -C "$R" push -q origin :release/0.9.0; git -C "$R" branch -q -D release/0.9.0

# 13g. the rule off: the plans say nothing of it and their tokens are the ones of the lines they had; a refused line goes through; release.tag_sign
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" develop; git -C "$w" merge -q -s ours -m "Merge branch 'master' into develop" master; git -C "$R" worktree remove --force "$w"   # the hotfix, which went into 0.3.0
git -C "$R" push -q origin master develop; fans '.review = {trailer_policy: "none", reject_trailers: ["Signed-off-by"]}'; mkrel release/0.4.0 0.4.0 develop; addc release/0.4.0 "$T/m/co" >/dev/null; run $L verify 0.4.0; vrc=$rc; rplan push 0.4.0
[ $vrc = 0 ] && [ $rc = 0 ] && ! saw 'attribution|trailer' && [ "$(jq -c '[.basis[]? | select(.lines != []) | .label]' "$T/s/plans/$TOK.json")" = '["project","branch","head","push-dest","pull-request"]' ] && ok "rule off: verify passes, the plan of push has no word of it" || no "off push: $vrc $rc $(out)"
must run $L push 0.4.0 --plan "$TOK" --approved go; rplan finish 0.4.0
[ $rc = 0 ] && ! saw 'attribution|trailer' && [ "$(jq -c '[.basis[]? | .label] | .[-3:]' "$T/s/plans/$TOK.json")" = '["tag-sign","pull-request","checks"]' ] && ok "nor the plan of finish" || no "off finish plan: $rc $(out)"
SIGN='.owner = {principal: "owner@test.invalid", application: "ssh:app-owner"} | .release = {tag_sign: true}'
KEY2='.review = {trailer_policy: "reject"}'; b=$(tip release/0.4.0); git -C "$R" update-ref refs/heads/release/0.4.0 "$b~1"; git -C "$R" push -q --force origin release/0.4.0; git -C "$R" fetch -q origin
fans "$KEY2 | $SIGN"; must rplan finish 0.4.0; t1=$TOK; S0=$(state); rhook "Merge tag"; run $L finish 0.4.0 --plan "$t1" --approved go
[ $rc = 1 ] && code finish-trailer-rejected "release finish" && unmoved && [ -z "$(git -C "$R" for-each-ref refs/qargi/pending)" ] && ok "an owner-signed finish is held to the rule before it is prepared: no record, no pending ref" || no "signed: rc=$rc $(out)"
rm -f "$R/.git/hooks/commit-msg"; run $L finish 0.4.0 --plan "$t1" --approved go
[ $rc = 4 ] && [ -n "$(git -C "$R" for-each-ref refs/qargi/pending)" ] && ok "and without the hook it is prepared for the signature" || no "prepared: rc=$rc $(out)"
tmp_empty && ok "and TMPDIR is empty at the end" || no "TMPDIR holds: $(ls -A "$T/tmp")"
fi

[ "$SECS" = all ] || [ "$RAN" -gt 0 ] || { echo "no section $SECS in part $PART" >&2; exit 2; }
exit $fail

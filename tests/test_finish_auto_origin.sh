#!/usr/bin/env bash
# What a finish without the owner's words sends to origin (the condition `origin` of lib/finish_auto.py, lib/feature.sh auto_conditions): the feature and its merge and
# nothing else. Commits of develop that origin lacks (made by hand, or left by a finish that did not push), an origin with no develop, one that cannot be asked, another
# push address and the deletion of a branch while develop stays here take the owner's words; what moves origin between the last reading and the push is refused by the
# push; no tag goes along. Also two leads at once, and a history that is a link or large. Offline: bare repositories. Scratch homes only.
# Run: tests/test_finish_auto_origin.sh
# shellcheck disable=SC2154  # rc and fail are set by finish_auto_setup.sh and fixtures.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_auto_setup.sh
. tests/finish_auto_setup.sh
ready() { feature "$1" "echo $1 > $1.txt"; verify "$1"; review "$1"; }     # NAME: a feature with a pass and a sign-off
why() { grep -qE -- "origin: needs words: .*$1" "$T/why"; }
hook() { printf '#!/bin/sh\nunset $(git rev-parse --local-env-vars)\n%s\n' "$1" > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"; }     # SCRIPT: run while the merge is made, without the GIT_DIR that git gives a hook
unhook() { rm -f "$R/.git/hooks/commit-msg"; }

# --- a commit on develop here that nobody reviewed and origin does not have
o0=$(otip develop); commit_on develop 'echo mine > mine.txt'; ready oa; plan oa
saw "^needs the owner's words: origin$" && ok "the plan says that words are needed for what would be pushed with the feature" || no "plan: $(out)"
refused oa finish-needs-words origin "an own commit on develop"
why "develop here has 1 commit\(s\) that origin's develop lacks, and the push would send them too: [0-9a-f]+ work" && ok "  the refusal names the commit" || no "text: $(cat "$T/why")"
# a feature without a commit of its own: its finish would push develop as it is
"$DA" feature start oz >/dev/null 2>&1; verify oz; review oz; plan oz; refused oz finish-needs-words origin "a feature without commits on such a develop"
git -C "$R" push -q origin develop; plan oa; finish oa --plan "$TOK"
[ "$rc" = 0 ] && [ "$(otip develop)" = "$(tip develop)" ] && [ "$(otip develop)" != "$o0" ] && ok "with develop on origin the feature goes without words" || no "pushed develop: rc=$rc $(out)"
"$DA" feature sync oz >/dev/null 2>&1; verify oz; review oz; plan oz; finish oz --plan "$TOK"; [ "$rc" = 0 ] && [ "$(otip develop)" = "$(tip develop)" ] && ok "and one without commits sends nothing" || no "empty feature: rc=$rc $(out)"

# --- an earlier finish that did not push
answers '.branches.push_develop = false'; ready ob; plan ob; saw '^  origin: nothing is sent to origin$' && finish ob --plan "$TOK"
[ "$rc" = 0 ] && [ "$(otip develop)" != "$(tip develop)" ] && ok "a finish that pushes nothing asks nothing of origin" || no "no push: rc=$rc $(out)"
answers 'del(.branches.push_develop)'; ready oc; plan oc; refused oc finish-needs-words origin "the merge of a finish that did not push"
why 'develop here has 2 commit' && ok "  the refusal names its commits" || no "text: $(cat "$T/why")"
git -C "$R" push -q origin develop

# --- origin has no develop, or cannot be asked
plan oc; [ -n "$TOK" ] && saw '^needs no words of the owner: every condition holds now$' || no "(setup) plan of oc: $(out)"
d0=$(tip develop); git -C "$O" update-ref -d refs/heads/develop; refused oc finish-needs-words origin "an origin without develop"
why 'origin has no develop, so the push would send the whole of develop' && ok "  the refusal says so" || no "text: $(cat "$T/why")"
git -C "$O" update-ref refs/heads/develop "$d0"
mv "$O" "$T/away"; s1="$(tip develop) $(tip feature/oc) $(begun)"; finish oc --plan "$TOK"
[ "$rc" = 1 ] && saw 'origin could not be asked where develop is' && [ "$(tip develop) $(tip feature/oc) $(begun)" = "$s1" ] && ok "an origin that cannot be asked stops every finish, with words too" || no "origin away: rc=$rc $(out)"
mv "$T/away" "$O"
hook "mv '$O' '$T/away'"; finish oc --plan "$TOK"; mv "$T/away" "$O"; unhook
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && saw 'origin could not be asked where develop is \(' && [ "$(tip develop) $(tip feature/oc) $(begun)" = "$s1" ] && ok "one that goes away while the merge is made: finish-needs-words, and nothing moved" || no "origin away later: rc=$rc $(out)"

# --- origin moves during the finish
git -C "$R" branch -f other develop; commit_on other 'echo e > e.txt'; x=$(tip other); git -C "$R" push -q origin other
hook "'$REALGIT' -C '$O' update-ref refs/heads/develop $x"; finish oc --plan "$TOK"; unhook
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-words ] && [ "$(otip develop)" = "$x" ] && [ "$(tip develop) $(tip feature/oc) $(begun)" = "$s1" ] && ok "a push of somebody else while the merge is made: finish-needs-words" || no "moved while merging: rc=$rc $(out)"
git -C "$O" update-ref refs/heads/develop "$d0"
for to in "$x" "$(tip feature/oc)" "$(git -C "$R" rev-parse develop^)"; do     # another commit, one that the merge holds, one before develop
  git -C "$R" push -q origin feature/oc:refs/heads/hold; PUSH_MODE=race RACE=$to finish oc --plan "$TOK"
  [ "$rc" = 1 ] && [ "$(otip develop)" = "$to" ] && [ "$(tip develop)" = "$d0" ] && [ "$(tip feature/oc)" != none ] && ok "a push of somebody else after the last reading is refused by the push and stays (${to:0:7})" || no "race to $to: rc=$rc $(out)"
  git -C "$O" update-ref refs/heads/develop "$d0"; rm -f "$S"/finish-intent/*.json
done

# --- another push address
git clone -q --bare "$O" "$T/other.git"; git -C "$R" remote set-url --push origin "$T/other.git"; plan oc; refused oc finish-needs-words origin "a push that goes to another repository"
why "a push to origin goes to $T/other.git, and the repository of the project is $O \(repo.url\)" && ok "  the refusal names both" || no "text: $(cat "$T/why")"
git -C "$R" remote set-url --push origin "$O"; git -C "$R" remote set-url --add --push origin "$T/other.git"; plan oc; refused oc finish-needs-words origin "a second push address"
git -C "$R" config --unset-all remote.origin.pushurl
# origin is read from a mirror that has develop, while a push goes to the repository itself, which lacks its last commits
git -C "$R" remote set-url origin "$T/other.git"; git -C "$R" remote set-url --push origin "$O"; git -C "$O" update-ref refs/heads/develop "$(git -C "$R" rev-parse develop^)"
plan oc; refused oc finish-needs-words origin "a push address that lacks commits of develop, behind a mirror that has them"
why "that origin's develop lacks, and the push would send them too" && ok "  the refusal says so" || no "text: $(cat "$T/why")"
git -C "$O" update-ref refs/heads/develop "$d0"; git -C "$R" remote set-url origin "$O"; git -C "$R" config --unset-all remote.origin.pushurl
answers '.repo.url = "https://github.com/example/app"'; plan oc; refused oc finish-needs-words origin "an origin that is not the stored repository"
answers "del(.repo.url)"; plan oc; refused oc finish-needs-words origin "a project without repo.url"; answers ".repo.url = \"$O\""

# --- a branch is deleted on origin
answers '.branches.delete_merged = "local+remote" | .branches.push_develop = false'; git -C "$R" push -q origin feature/oc; plan oc; refused oc finish-needs-words origin "a branch deleted on origin while develop stays here"
answers 'del(.branches.push_develop)'
# tags of develop and of the feature, with git set to push them along, and push options of the git configuration
git -C "$O" config receive.advertisePushOptions true; printf '#!/bin/sh\necho "$GIT_PUSH_OPTION_COUNT" >> "%s"\n' "$T/options" > "$O/hooks/post-receive"; chmod +x "$O/hooks/post-receive"
git -C "$R" config push.pushOption deploy=1; git -C "$R" push -q origin develop:refs/heads/probe; git -C "$R" push -q origin :refs/heads/probe; [ "$(sort -u "$T/options")" = 1 ] || no "(setup) push options: $(cat "$T/options")"; : > "$T/options"
git -C "$R" tag -a -m mine mine develop; git -C "$R" tag -a -m its its feature/oc; git -C "$R" config push.followTags true; plan oc; finish oc --plan "$TOK"
[ "$rc" = 0 ] && [ "$(otip develop)" = "$(tip develop)" ] && [ "$(otip feature/oc)" = none ] && [ -z "$(git -C "$O" for-each-ref refs/tags)" ] && ok "the finish pushes develop and deletes the branch on origin, and no tag goes along" || no "tags: rc=$rc $(git -C "$O" for-each-ref) $(out)"
[ "$(cat "$T/options")" = $'0\n0' ] && ok "  nor a push option of the configuration, with develop or with the deletion" || no "push options of the finish: $(cat "$T/options")"
rm "$O/hooks/post-receive"; git -C "$R" config --unset push.pushOption; git -C "$R" config --unset push.followTags; answers 'del(.branches.delete_merged)'

# --- two leads at once: the first waits while its merge is made
ready od; ready oe; plan oe; TE=$TOK; plan od; TD=$TOK
hook "mkdir '$T/first' 2>/dev/null || exit 0; : > '$T/waits'; n=0; while [ ! -e '$T/go' ] && [ \$n -lt 1200 ]; do sleep 0.1; n=\$((n + 1)); done"
"$DA" feature finish od --plan "$TD" >"$T/first.out" 2>&1 & first=$!
for _ in $(seq 600); do [ -e "$T/waits" ] && break; sleep 0.1; done
d0=$(tip develop); finish od --plan "$TD"; [ "$rc" != 0 ] && saw 'another finish of feature-od is running' && [ "$(tip develop)" = "$d0" ] && ok "a second finish of the same feature is refused while the first runs" || no "same feature: rc=$rc $(out)"
finish oe --plan "$TE"; [ "$rc" = 0 ] && [ "$(otip develop)" = "$(tip develop)" ] && ok "a finish of another feature goes first" || no "other feature: rc=$rc $(out)"
d1=$(tip develop); : > "$T/go"; wait "$first"; r=$?; cp "$T/first.out" "$T/e"; unhook
[ "$r" = 1 ] && [ "$(code)" = finish-needs-words ] && [ "$(tip develop)" = "$d1" ] && [ "$(otip develop)" = "$d1" ] && [ "$(tip feature/od)" != none ] && ok "and the one that waited stops: develop is not where its plan saw it" || no "waited: rc=$r $(cat "$T/first.out")"

# --- a history that is a link, and one that has grown large
"$DA" feature sync od >/dev/null 2>&1; verify od; review od; plan od
cp "$HF" "$T/hist"; rm "$HF"; ln -s "$T/hist" "$HF"; s0=$(state od); finish od --plan "$TOK"
[ "$rc" = 1 ] && [ "$(code)" = finish-needs-review ] && saw 'suite: needs words: this condition cannot be checked' && [ "$(state od)" = "$s0" ] && ok "a history that is a link is not read" || no "linked history: rc=$rc $(out)"
rm "$HF"; { jq -c 'select(.entry_kind == "suite") | .head = "1111111111111111111111111111111111111111"' "$T/hist" | head -n 1 > "$T/line"; yes "$(cat "$T/line")" | head -n 40000; cat "$T/hist"; } > "$HF"
finish od --plan "$TOK"; [ "$rc" = 0 ] && [ "$(tip feature/od)" = none ] && ok "a large one is read to its end" || no "large history: rc=$rc $(out)"
exit $fail

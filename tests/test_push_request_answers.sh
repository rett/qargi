#!/usr/bin/env bash
# `qargi push-request`, the verbs end to end, second half (tests/test_push_request.sh is the first): what a further call sends after each answer, what an unclear answer holds back,
# what an answer names and is not here, a call that dies in between, and a request branch that somebody worked on.
# Offline, scratch homes only. Run: tests/test_push_request_answers.sh
# shellcheck disable=SC2034,SC2154  # rc and fail are set by push_request_setup.sh, which reads NONCE
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=push_request_setup.sh
. tests/push_request_setup.sh

run "$DA" project set app push_request "{\"mailbox\":\"$M\",\"project\":\"example\",\"role\":\"lead\"}"; [ "$rc" = 0 ] || no "(setup) project set: $(out)"
answers '.branches.push_develop = false'

# --- after an answer: the same request, a new one, or none
feature fa 'echo a > a.txt'; verify fa; dev=$(tip develop)
feature ff 'echo f > f'; passed ff; pr feature ff; ff=$(tip feature/ff); [ "$rc" = 0 ] || no "(setup) request of ff: rc=$rc $(out)"
again() { # same|new WHAT: the next call for ff sends the kept request, or a new one that was checked anew
  local was; was=$(newest | jq -r .nonce); pr feature ff
  if [ "$rc" = 0 ] && [ "$(newest | jq -r .new)" = "$ff" ] && if [ "$1" = same ]; then [ "$(newest | jq -r .nonce)" = "$was" ]; else [ "$(newest | jq -r .nonce)" != "$was" ]; fi; then ok "$2: $1 request"; else no "$2: rc=$rc $(out)"; fi
}
said() { NONCE=$(newest | jq -r .nonce) answer "$1" feature/ff "$ff" "${2:-{\}}"; }
said no-run; again same "after no-run"
said scan '{"detail":"too slow"}'; again same "after a scan with another detail"
said tip-moved; again new "after tip-moved"
said scan '{"detail":"encoding"}'; again new "after a scan with a final detail"
said malformed; again new "after malformed"
rec=$S/releases/app-feature_ff.json; cp "$rec" "$T/rec"; said shape; jq '.result = "fail"' "$T/rec" > "$rec"; refuses push-request-suite "" "a new request is checked anew" feature ff; cp "$T/rec" "$rec"
again new "after shape"
[ "$(find "$K" -name '*.json' ! -name '*.state.json' -exec jq -r 'select(.branch == "feature/ff") | .nonce' {} + | sort -u | wc -l)" = 5 ] && ok "every request is kept" || no "kept: $(ls "$K")"
answer unclear feature/ff "$ff" ; refuses push-request-unclear "" "a late unclear answer to an earlier request of the commit holds it" feature ff
pr answer feature/ff; [ "$rc" = 4 ] && ok "  and answer shows that one" || no "answer after a late unclear: rc=$rc $(out)"
pr looked feature/ff; pr looked feature/ff --plan "$(token)" --approved "I looked"
said not-supported; refuses push-request-final "" "after not-supported" feature ff
commit_on feature/ff 'echo f2 > f'; ff=$(tip feature/ff); passed ff; pr feature ff; [ "$rc" = 0 ] || no "(setup) second request of ff: rc=$rc $(out)"
said run-failed; refuses push-request-final "" "after run-failed" feature ff
git -C "$R" branch feature/fh feature/ff; refuses push-request-final "" "a commit whose run failed, under another branch name" feature fh
git -C "$R" branch -D feature/fh -q; commit_on feature/ff 'echo f3 > f'

# --- an unclear answer about one request holds back every other, whenever it comes
saw_look() { pr looked "$1"; pr looked "$1" --plan "$(token)" --approved "I looked"; [ "$rc" = 0 ] || no "(setup) looked $1: rc=$rc $(out)"; }
feature fo 'echo i > i'; passed fo; pr feature fo; fo=$(tip feature/fo) NONCE=$(newest | jq -r .nonce); [ "$rc" = 0 ] || no "(setup) request of fo: rc=$rc $(out)"
answer unclear feature/fo "$fo"; feature fj 'echo j > j'; passed fj
refuses push-request-unclear "" "another feature after an unclear answer" feature fj
saw_look feature/fo; answer origin-moved feature/fo "$fo" "{\"origin\":\"$fo\"}"
mkdir "$T/late" "$T/hook"; TO=$T/late answer unclear feature/fo "$fo"
printf '#!/bin/sh\nmv %q/* %q/ 2>/dev/null\nexec %q "$@"\n' "$T/late" "$M" "$(command -v gitleaks)" > "$T/hook/gitleaks"; chmod +x "$T/hook/gitleaks"
was=$PATH; PATH=$T/hook:$PATH; refuses push-request-unclear "" "an unclear answer that comes during the scan" feature fj; PATH=$was
[ -z "$(ls "$T/late")" ] || no "(setup) the late answer did not come"
saw_look feature/fo; answer origin-moved feature/fo "$fo" "{\"origin\":\"$fo\"}"
im=$(merge_of "$fo" "$dev"); place "$im"; finished "$im"
refuses push-request-shape feature-not-passed "develop when no answer speaks of a run, though origin has the commit" develop fo
unset NONCE; pr feature fo; [ "$rc" = 0 ] && [ "$(newest | jq -r .new)" = "$fo" ] && saw '^requested: ' && ok "  and a new request of the feature can be made, which is answered with its run" || no "fo again: rc=$rc $(out)"
NONCE=$(newest | jq -r .nonce); answer pushed feature/fo "$fo"; answer run-passed feature/fo "$fo"; answer unclear feature/fo "$fo"
refuses push-request-unclear "" "develop after an unclear answer about its feature" develop fo
saw_look feature/fo; pr develop fo; [ "$rc" = 0 ] && [ "$(newest | jq -r .new)" = "$im" ] && ok "  after a look it goes out" || no "develop fo: rc=$rc $(out)"
old=$(newest | jq -r .nonce); NONCE=$old answer unclear develop "$im" "{\"origin\":\"$im\"}"; saw_look develop; git -C "$R" update-ref -d "$NEXT"
feature fm 'echo m > m'; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/fm; git -C "$w" merge -q --no-edit "$im"; git -C "$R" worktree remove --force "$w"
refuses push-request-shape develop-unpushed "a feature that holds a merge whose answer was unclear, though the branch of the merges is gone" feature fm
refuses push-request-shape develop-unpushed "  a feature that holds it is still refused" feature fm
git -C "$R" update-ref refs/remotes/origin/develop "$im"; refuses push-request-suite "" "  until origin's develop here contains the merge" feature fm; git -C "$R" update-ref refs/remotes/origin/develop "$dev"

# --- what an answer names and is not here
pr feature fj; fj=$(tip feature/fj) NONCE=$(newest | jq -r .nonce) away=$(printf '%040d' 7); [ "$rc" = 0 ] || no "(setup) request of fj: rc=$rc $(out)"
answer origin-moved feature/fj "$fj" "{\"origin\":\"$away\",\"develop\":\"$away\"}"
refuses push-request-shape origin-unknown "a branch that origin has at a commit which is not here" feature fj
feature fl 'echo l > l'; passed fl; pr feature fl; [ "$rc" = 0 ] && ok "  holds back no other feature" || no "fl: rc=$rc $(out)"
NONCE=$(newest | jq -r .nonce); answer tip-moved feature/fl "$(tip feature/fl)"
pr feature fj --old "$dev"; [ "$rc" = 0 ] && [ "$(newest | jq -r .old)" = "$dev" ] && ok "  and --old with what a person saw at origin is the way out" || no "fj --old: rc=$rc $(out)"
NONCE=$(newest | jq -r .nonce); answer tip-moved feature/fj "$fj"; NONCE=$old answer tip-moved develop "$im"; unset NONCE
refuses push-request-suite "" "a final refusal of the merge frees the feature that holds it" feature fm
NONCE=$old answer run-failed develop "$im"
refuses push-request-shape develop-unpushed "a feature that holds a merge whose run failed" feature fm
NONCE=$old answer unclear develop "$im"; saw_look develop
pr answer develop; [ "$rc" = 1 ] && saw 'this merge stays failed' && ! saw 'send the same request again' && ok "a merge whose run failed is not offered again, also after an unclear answer and a look" || no "failed, then unclear: rc=$rc $(out)"
refuses push-request-final "" "  and not taken" develop fo --commit "$im"

# --- a call that dies after it moved the request branch
printf '#!/usr/bin/env bash\ncase " $* " in *" update-ref "*"%s"*) %q "$@"; kill -9 "$PPID"; exit 1;; esac\nexec %q "$@"\n' "$RB" "$T/bin/git" "$T/bin/git" > "$T/hook/git"; chmod +x "$T/hook/git"
mkdir "$T/scr"; RUN=$("$DA" local prepare --repo "$R" --base develop --slug opened --scratch "$T/scr" 2>"$T/p" | sed -n 's/^RUN=//p')
check() { run env QARGI_VERIFY_REFS_ONLY=1 "$DA" local verify "$RUN"; }
check; [ -n "$RUN" ] && [ "$rc" = 0 ] || no "(setup) the open run: rc=$rc $(cat "$T/p") $(out)"
before=$(rtip); was=$PATH; PATH=$T/hook:$PATH; pr feature fl; PATH=$was; moved=$(rtip)
lines() { jq -c --arg r "$RB" --arg o "$before" --arg n "$moved" 'select(.ref == $r and .old == $o and .new == $n)' "$S/ref-journal.jsonl" | wc -l; }
[ "$rc" != 0 ] && [ "$moved" != "$before" ] && [ "$(lines)" = 0 ] || no "(setup) the call did not die in between: rc=$rc $(lines) $(out)"
answers '.kept = .push_request | del(.push_request)'; check
[ "$rc" = 2 ] && saw 'qargi push-request answer writes it' && ok "an open run of a member is refused then, and the refusal names the cure" || no "verify after a death: rc=$rc $(out)"
answers '.push_request = .kept | del(.kept)'
pr answer; [ "$(lines)" = 1 ] && ok "a move that a dead call made is entered in the ref journal by the next" || no "journal after a death: $(lines) $(out)"
check; [ "$rc" = 0 ] && ok "  and the open run verifies again" || no "verify after the cure: rc=$rc $(out)"
sent=$(newest); pr feature fl; [ "$rc" = 0 ] && [ "$(newest)" = "$sent" ] && saw 'sent 2 times' && [ "$(lines)" = 1 ] && ok "  once, and the kept request is sent again" || no "after a death: rc=$rc $(lines) $(out)"
NONCE=$(newest | jq -r .nonce) answer tip-moved feature/fl "$(tip feature/fl)"

# --- the request branch is no place to work
passed ff
git -C "$R" worktree add -q "$T/on" push/requests; refuses push-request-branch "" "a request branch that is checked out" feature ff
echo z > "$T/on/z"; git -C "$T/on" add z; git -C "$T/on" commit -q -m z; git -C "$R" worktree remove --force "$T/on"
refuses push-request-branch "" "a request branch that holds something else" feature ff
"$DA" project validate app > "$T/o" 2>&1 && ok "the answers are valid" || no "validate: $(cat "$T/o")"
exit $fail

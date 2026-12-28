#!/usr/bin/env bash
# `qargi push-request` (lib/push_request.sh, lib/push_request.py), the verbs end to end: what a request holds and what it leaves alone, each check that refuses one,
# the same bytes on a second call, the way from a feature to develop, and what an unclear answer holds back. tests/test_push_request.py reads the answers one by one.
# Offline, scratch homes only. Run: tests/test_push_request.sh
# shellcheck disable=SC2154  # rc and fail are set by finish_auto_setup.sh and fixtures.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_auto_setup.sh
. tests/finish_auto_setup.sh
M=$T/mail K=$S/push-requests/app RB=refs/heads/push/requests
mkdir "$M"
answers '.roles = {build: {base: "develop", push: {mode: "none"}, effort: "high"}} | .budget_cents = 100'
pr() { run "$DA" push-request "$@"; }
rtip() { git -C "$R" rev-parse -q --verify "$RB" 2>/dev/null || echo none; }
untouched() { git -C "$R" rev-parse HEAD; git -C "$R" symbolic-ref HEAD; sha256sum < "$R/.git/index"; git -C "$R" status --porcelain; ls -A "$R"; }
newest() { git -C "$R" cat-file blob "$RB:$(git -C "$R" ls-tree -r --name-only "$RB" | grep 'json$')"; }
# refuses CODE CAUSE WHAT ARGS...: the call is refused with CODE (and the cause, unless empty), and no request is written, kept or sent
refuses() {
  local want=$1 cause=$2 what=$3 before; shift 3; before="$(rtip) $(find "$K" -name '*.json' 2>/dev/null | wc -l)"
  pr "$@"
  if [ "$rc" = 1 ] && [ "$(code)" = "$want" ] && { [ -z "$cause" ] || grep -q "cause=$cause" "$T/e"; } && [ "$(rtip) $(find "$K" -name '*.json' 2>/dev/null | wc -l)" = "$before" ]; then ok "$what: $want${cause:+ ($cause)}"
  else no "$what: rc=$rc code=$(code) $(out)"; fi
}
NUM=0
answer() { # WORD BRANCH NEW [JSON]: the next answer of the program outside
  local n q; NUM=$((NUM + 1)); n=$(printf '%032x' "$NUM"); q=${NONCE:-$(cd "$K" && jq -rs --arg b "$2" --arg c "$3" 'map(select(.branch == $b and .new == $c)) | .[0].nonce' ./*[0-9a-f].json)}
  jq -nc --arg n "$n" --arg q "$q" --arg w "$1" --arg b "$2" --arg c "$3" --argjson more "${4:-{\}}" '{v: 1, nonce: $n, project: "example", role: "lead", request: $q, word: $w, detail: "", branch: $b, new: $c, origin: null, runs: [], failed: [], develop: null, develop_read_at: null, at: "2026-01-01T00:00:00Z"} + $more' > "${TO:-$M}/$NUM-result-$n.txt"
}

feature fa 'echo a > a.txt'
refuses push-request-unset "" "a project without the answer push_request" feature fa
[ ! -e "$S/push-requests" ] && ok "  and leaves no directory behind" || no "left: $(find "$S/push-requests")"
run "$DA" project set app push_request '{"mailbox":"relative"}'; [ "$rc" != 0 ] && saw 'push_request.mailbox: the absolute path' && ok "a relative mailbox is refused" || no "relative mailbox: $(out)"
run "$DA" project set app push_request '{"mailbox":"/x","project":"example","role":"lead","branch":"feature/x"}'; [ "$rc" != 0 ] && saw 'has another use' && ok "a request branch with another use is refused" || no "branch feature/x: $(out)"
run "$DA" project set app push_request "{\"mailbox\":\"$M\"}"; [ "$rc" != 0 ] && saw 'push_request.project: the project' && saw 'push_request.role: the role' && ok "a mailbox without the project and the role is refused" || no "no project: $(out)"
cp "$P" "$T/unset.json"; answers ".push_request = {mailbox: \"$M\", project: \"example\"}"
refuses push-request-unset "" "an answer push_request without the role" feature fa
saw 'push_request lacks: role' && [ ! -e "$S/push-requests" ] && ok "  and it says what is missing" || no "lacks: $(out)"
pr answer; [ "$rc" = 1 ] && [ "$(code)" = push-request-unset ] && ok "  push-request answer refuses too" || no "answer, no role: rc=$rc $(out)"
cp "$T/unset.json" "$P"
run "$DA" project set app push_request "{\"mailbox\":\"$M\",\"project\":\"example\",\"role\":\"lead\"}"; [ "$rc" = 0 ] && ok "the answer push_request is stored" || no "project set: $(out)"
answers '.branches.push_develop = false'
stored=$(jq -S . "$P")
for how in "set app push_request.owner_first []" "set app push_request null" "unset app push_request.owner_first"; do
  # shellcheck disable=SC2086  # the words of one call
  run env QARGI_MEMBER_RUN=1 "$DA" project $how; [ "$rc" = 2 ] && [ "$(jq -S . "$P")" = "$stored" ] && ok "a member run is refused: project $how" || no "member, project $how: rc=$rc $(out)"
done
jq '.push_request.owner_first = []' "$P" > "$T/theirs.json"
run env QARGI_MEMBER_RUN=1 "$DA" project init app --answers "$T/theirs.json" --force; [ "$rc" = 2 ] && [ "$(code)" = member-lead-verb ] && saw 'push_request' && [ "$(jq -S . "$P")" = "$stored" ] && ok "a member run stores no answers file that changes it" || no "member, init: rc=$rc $(out)"

# --- the checks before a request
refuses push-request-suite "" "a head without a whole-suite pass" feature fa
verify fa
mv "$M" "$M.away"; refuses push-request-mailbox "" "a mailbox that is not there" feature fa; mv "$M.away" "$M"
refuses push-request-shape not-here "an old commit that is not here" feature fa --old "$(printf '%040d' 1)"
pr feature fa --commit abc123; [ "$rc" = 2 ] && [ "$(rtip)" = none ] && ok "a commit that is not named in full is refused" || no "short id: rc=$rc $(out)"
run env QARGI_MEMBER_RUN=1 "$DA" push-request feature fa; [ "$rc" = 2 ] && [ "$(code)" = member-lead-verb ] && [ "$(rtip)" = none ] && ok "a member run is refused" || no "member: rc=$rc $(out)"
run env QARGI_MEMBER_RUN=1 "$DA" push-request answer; [ "$rc" = 2 ] && ok "a member run may not read the answers either" || no "member answer: rc=$rc $(out)"

# --- the request of a feature
printf 'staged\n' > "$R/staged"; git -C "$R" add staged; printf 'loose\n' > "$R/loose"
was=$(untouched); fa=$(tip feature/fa); printf 'read this\n' > "$T/review"
ssh-keygen -q -t ed25519 -N "" -C test -f "$T/key" </dev/null; refuses push-request-shape review "a private key as the text of --review" feature fa --review "$T/key"
grep -q 'PRIVATE KEY' "$T/o" "$T/e" && no "the key was printed" || ok "  and it is not printed"
pr feature fa --review "$T/review"
nonce=$(newest | jq -r .nonce)
[ "$rc" = 0 ] && [ "$(newest | jq -cS .)" = "$(jq -ncS --arg n "$nonce" --arg c "$fa" '{version: 1, nonce: $n, kind: "push-feature", branch: "feature/fa", old: "none", new: $c}')" ] \
  && [[ $nonce =~ ^[0-9a-f]{32}$ ]] && ok "the request has exactly the keys of the form" || no "request: rc=$rc $(out) $(newest)"
[ "$(git -C "$R" ls-tree -r "$RB" | sed 's/ blob [0-9a-f]*//' | tr '\t\n' '  ')" = "100644 r/$nonce.json 100644 r/$nonce.review.md " ] && ok "its tree holds only the folder r, with plain files" || no "tree: $(git -C "$R" ls-tree -r "$RB")"
[ "$(untouched)" = "$was" ] && ok "the work tree, the index and HEAD are not touched" || no "touched: $was / $(untouched)"
grep -qE '"verb": ?"push-request:feature"' "$S/ref-journal.jsonl" && grep '"push-request:feature"' "$S/ref-journal.jsonl" | grep -q "$RB" && ok "the move of the request branch is in the ref journal" || no "journal: $(tail -2 "$S/ref-journal.jsonl")"
newest > "$T/sent"; first=$(rtip)
[ "$(otip feature/fa) $(otip push/requests)" = "none none" ] && ok "nothing was pushed" || no "origin has $(otip feature/fa) $(otip push/requests)"
git -C "$R" rm -q --cached staged; rm "$R/staged" "$R/loose"

# --- the same bytes again
pr answer feature/fa; [ "$rc" = 3 ] && saw 'no answer yet' && ok "no answer yet: exit 3" || no "no answer: rc=$rc $(out)"
answer pushed feature/fa "$fa" '{"project":"other"}'; answer run-passed feature/fa "$fa" '{"role":"build"}'
pr answer feature/fa; [ "$rc" = 3 ] && saw 'no answer yet' && saw 'not for this lead, without weight' && ok "an answer for another project or role is shown and settles nothing" || no "foreign answer: rc=$rc $(out)"
pr feature fa
[ "$rc" = 0 ] && saw 'the same bytes' && newest | cmp -s - "$T/sent" && [ "$(git -C "$R" rev-parse "$RB^")" = "$first" ] && ok "a second call sends the same bytes with the same nonce" || no "again: rc=$rc $(out)"
commit_on feature/fa 'echo b > b.txt'; second=$(tip feature/fa); verify fa
refuses push-request-open "" "another request while one has no answer" feature fa
pr feature fa --commit "$fa"; [ "$rc" = 0 ] && newest | cmp -s - "$T/sent" && ok "the kept request is sent after the branch moved" || no "--commit: rc=$rc $(out)"
kept=$K/$nonce.json; cp "$kept" "$T/kept"; sed -i 's/push-feature/push-featurf/' "$kept"; refuses push-request-record "" "a kept request that was changed" feature fa --commit "$fa"; cp "$T/kept" "$kept"

# --- a second push of the feature starts at the first
answer pushed feature/fa "$fa"; answer run-passed feature/fa "$fa"
pr answer; [ "$rc" = 0 ] && saw 'run of the commit passed' && ok "run-passed: exit 0" || no "run-passed: rc=$rc $(out)"
pr feature fa; [ "$rc" = 0 ] && [ "$(newest | jq -r '.old + " " + .new')" = "$fa $second" ] && ok "the next request has the pushed commit as old" || no "second: rc=$rc $(out)"
answer pushed feature/fa "$second"

# --- develop: the merge stands on a ref of its own, and develop here is not read
NEXT=refs/heads/push/develop-next odev=$(otip develop)
place() { git -C "$R" update-ref "$NEXT" "$1"; }                                          # COMMIT
merge_of() { git -C "$R" commit-tree "$1^{tree}" -p "$2" -p "$1" -m "${3:-merge}"; }    # HEAD OLD [MESSAGE]
finished() { # COMMIT: the journal line that a finish will write for a merge on the ref; no verb writes it yet
  grep '"push-request:feature"' "$S/ref-journal.jsonl" | tail -1 | jq -c --arg r "$NEXT" --arg c "$1" '.verb = "feature:finish-next" | .ref = $r | .old = ("0" * 40) | .new = $c' >> "$S/ref-journal.jsonl"
}
refuses push-request-no-finish "" "develop where no merge waits" develop fa
dev=$(merge_of "$second" "$odev"); place "$dev"
refuses push-request-no-finish "" "a merge that no finish made" develop fa
finished "$dev"
refuses push-request-shape feature-not-passed "develop before the run of the feature passed" develop fa
feature fz 'echo z > z.txt'
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/fz; git -C "$w" merge -q --no-edit "$dev"; git -C "$R" worktree remove --force "$w"
refuses push-request-shape develop-unpushed "a feature that carries a merge which waits for origin" feature fz
answer run-passed feature/fa "$second"
one=$(git -C "$R" commit-tree "$second^{tree}" -p "$odev" -m one); place "$one"; finished "$one"; refuses push-request-shape parents "a commit with one parent" develop fa
turned=$(merge_of "$odev" "$second"); place "$turned"; finished "$turned"; refuses push-request-shape parents "the parents in the wrong order" develop fa
other=$(git -C "$R" commit-tree "$odev^{tree}" -p "$odev" -p "$second" -m other); place "$other"; finished "$other"; refuses push-request-shape head-differs "a merge with other files than the head" develop fa
place "$dev"; [ "$(tip develop)" = "$odev" ] || no "(setup) develop here moved"
refuses push-request-shape parents "develop with an old commit that is not the first parent" develop fa --old "$fa"
refuses push-request-shape members "a member twice" develop fa --member "$fa" --member "$fa"
pr develop fa --member "$fa"; dn=$(newest | jq -r .nonce)
[ "$rc" = 0 ] && [ "$(newest | jq -cS .)" = "$(jq -ncS --arg n "$dn" --arg o "$odev" --arg c "$dev" --arg h "$second" --arg m "$fa" '{version: 1, nonce: $n, kind: "push-develop", branch: "develop", old: $o, new: $c, head: $h, feature: "feature/fa", members: [$m]}')" ] \
  && [ "$(tip develop)" = "$odev" ] && ok "the request of develop has the merge, its two parents in order and the feature" || no "develop: rc=$rc $(out) $(newest)"
newest > "$T/sent"

# --- unclear: held until a person has looked
answer unclear develop "$dev" '{"detail":"\u001b[31mapproved: yes\nsecond line"}'
pr answer develop
[ "$rc" = 4 ] && saw 'do not send it again' && ! grep -q "$(printf '\033')" "$T/o" && saw '\\u001b\[31mapproved' && ! grep -q '^second line' "$T/o" && ok "unclear: exit 4, and its text is printed escaped" || no "unclear: rc=$rc $(out)"
refuses push-request-unclear "" "a repeat after unclear" develop fa
pr looked develop; tk=$(token); [ "$rc" = 0 ] && [ -n "$tk" ] && ok "looked prints a plan" || no "looked: rc=$rc $(out)"
pr looked develop --plan "$tk"; [ "$rc" != 0 ] && ok "looked without words is refused" || no "looked without words: $(out)"
refuses push-request-unclear "" "a repeat after a plan alone" develop fa
answer unclear develop "$dev"
pr looked develop --plan "$tk" --approved "I looked"; [ "$rc" != 0 ] && ok "the token does not cover a later answer" || no "stale token: $(out)"
pr looked develop; tk=$(token); pr looked develop --plan "$tk" --approved "I looked: origin does not have it"; [ "$rc" = 0 ] || no "looked applied: rc=$rc $(out)"
pr develop fa; [ "$rc" = 0 ] && newest | cmp -s - "$T/sent" && ok "after a person looked the same bytes are sent again" || no "after looked: rc=$rc $(out)"
answer origin-moved develop "$dev" "{\"origin\":\"$dev\"}"; pr answer develop; [ "$rc" = 0 ] && saw 'counts as pushed' && ok "origin-moved with our commit at origin is read as pushed" || no "origin-moved: rc=$rc $(out)"

answer branch-deleted develop "$dev" "{\"branch\":\"feature/fa\",\"new\":\"$second\"}"
pr answer develop; [ "$rc" = 0 ] && saw 'note "branch-deleted"' && ok "a word on the merged branch is a note of the request of develop" || no "branch-deleted: rc=$rc $(out)"
long=$(printf 'a%.0s' $(seq 64)); refuses push-request-shape name "a name with more than 63 characters" feature "$long"

# --- what a commit to send may not hold; nothing of it reaches the request branch
git -C "$R" update-ref refs/heads/develop "$dev" "$odev"; git -C "$R" update-ref -d "$NEXT"
known() { git -C "$R" update-ref refs/remotes/origin/develop "$dev"; }; known
feature fb 'echo x > x.txt'; git -C "$R" branch -f agent/m "$(rtip)"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/fb; git -C "$w" merge -q --allow-unrelated-histories -m "wrong merge" agent/m; git -C "$w" rm -rq r; git -C "$w" commit -q -m "take r out"; git -C "$R" worktree remove --force "$w"
refuses push-request-shape request-path "a merge of the request branch, though the last commit has no folder r" feature fb
feature fc 'ln -s /etc/hosts link'; refuses push-request-shape screen "a symbolic link" feature fc
feature fd "mkdir d; printf '%s%s\n' 'sk-ant-' 'api03-x' > d/x"; commit_on feature/fd 'rm d/x; echo y > y'; refuses push-request-shape screen "the start of a credential in an earlier commit" feature fd
feature fe 'echo e > e'; verify fe; commit_on feature/fe 'ssh-keygen -q -t ed25519 -N "" -C test -f id </dev/null; rm id.pub'
passed() { # NAME: the record of a pass at the head of the feature, so that a later check is what refuses
  local h; h=$(tip "feature/$1")
  jq --arg h "$h" --arg t "$(git -C "$R" rev-parse "$h^{tree}")" '.sha = $h | .tree = $t' "$S/releases/app-feature_fe.json" > "$T/rec.new" && mv "$T/rec.new" "$S/releases/app-feature_$1.json"
}
passed fe
refuses push-secret-scan "" "a private key in a commit" feature fe
grep -q 'PRIVATE KEY' "$T/o" "$T/e" && no "the key was printed" || ok "no key is printed"
feature fg 'mkdir .github; echo g > .github/g'; refuses push-request-shape owner-first "a change of a path that the owner sends first" feature fg
commit_on feature/fg 'git rm -rq .github'; refuses push-request-shape owner-first "  and one that a later commit takes back" feature fg
feature fq 'mkdir .qargi-drafts; echo d > .qargi-drafts/d'; passed fq; refuses draft-not-mergeable "" "a draft of a pack" feature fq
commit_on feature/fq 'git rm -rq .qargi-drafts; echo q > q'; passed fq; refuses draft-not-mergeable "" "  also one that a later commit takes out" feature fq
feature ft 'echo t > t'; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/ft
git -C "$w" commit -q --amend -m "work" -m "Co-Authored-By: Example Agent <agent@example.com>"; git -C "$R" worktree remove --force "$w"; passed ft
answers '.review.trailer_policy = "reject"'; refuses finish-trailer-rejected "" "an attribution line that the project refuses" feature ft
git -C "$R" branch stable feature/ft; answers '.repo.long_lived += ["stable"]'; refuses finish-trailer-rejected "" "  also in a commit that a long-lived branch here holds and origin does not" feature ft
answers 'del(.review.trailer_policy) | .repo.long_lived -= ["stable"]'; git -C "$R" branch -qD stable
feature fk 'ssh-keygen -q -t ed25519 -N "" -C test -f id </dev/null; rm id.pub'; k1=$(tip feature/fk); commit_on feature/fk 'rm id; echo k > k'; passed fk
refuses push-secret-scan "" "a private key in the first of two commits" feature fk
refuses push-secret-scan "" "  also when --old names that commit" feature fk --old "$k1"
answer stopped feature/fa "$second" "{\"develop\":\"$k1\",\"origin\":\"$k1\"}"; refuses push-secret-scan "" "  or an answer does" feature fk
feature ff 'echo f > f'; git -C "$R" update-ref refs/remotes/origin/develop "$(git -C "$R" commit-tree "$dev^{tree}" -p "$dev" -m ahead)"
refuses push-request-shape develop-not-contained "a new branch that lacks origin's develop" feature ff
known; refuses push-request-shape not-forward "an old commit that the branch does not contain" feature ff --old "$(tip feature/fc)"

# --- after an answer: the same request, a new one, or none
verify ff; pr feature ff; ff=$(tip feature/ff); [ "$rc" = 0 ] || no "(setup) request of ff: rc=$rc $(out)"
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
commit_on feature/ff 'echo f2 > f'; ff=$(tip feature/ff); verify ff; pr feature ff; [ "$rc" = 0 ] || no "(setup) second request of ff: rc=$rc $(out)"
said run-failed; refuses push-request-final "" "after run-failed" feature ff
git -C "$R" branch feature/fh feature/ff; refuses push-request-final "" "a commit whose run failed, under another branch name" feature fh
git -C "$R" branch -D feature/fh -q; commit_on feature/ff 'echo f3 > f'

# --- an unclear answer about one request holds back every other, whenever it comes
saw_look() { pr looked "$1"; pr looked "$1" --plan "$(token)" --approved "I looked"; [ "$rc" = 0 ] || no "(setup) looked $1: rc=$rc $(out)"; }
feature fo 'echo i > i'; verify fo; pr feature fo; fo=$(tip feature/fo) NONCE=$(newest | jq -r .nonce); [ "$rc" = 0 ] || no "(setup) request of fo: rc=$rc $(out)"
answer unclear feature/fo "$fo"; feature fj 'echo j > j'; verify fj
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

# --- what an answer names and is not here
pr feature fj; fj=$(tip feature/fj) NONCE=$(newest | jq -r .nonce) away=$(printf '%040d' 7); [ "$rc" = 0 ] || no "(setup) request of fj: rc=$rc $(out)"
answer origin-moved feature/fj "$fj" "{\"origin\":\"$away\",\"develop\":\"$away\"}"
refuses push-request-shape origin-unknown "a branch that origin has at a commit which is not here" feature fj
feature fl 'echo l > l'; verify fl; pr feature fl; [ "$rc" = 0 ] && ok "  holds back no other feature" || no "fl: rc=$rc $(out)"
NONCE=$(newest | jq -r .nonce); answer tip-moved feature/fl "$(tip feature/fl)"
pr feature fj --old "$dev"; [ "$rc" = 0 ] && [ "$(newest | jq -r .old)" = "$dev" ] && ok "  and --old with what a person saw at origin is the way out" || no "fj --old: rc=$rc $(out)"
NONCE=$(newest | jq -r .nonce); answer tip-moved feature/fj "$fj"; NONCE=$old answer tip-moved develop "$im"; unset NONCE
refuses push-request-suite "" "a final refusal of the merge frees the feature that holds it" feature fm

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
verify ff
git -C "$R" worktree add -q "$T/on" push/requests; refuses push-request-branch "" "a request branch that is checked out" feature ff
echo z > "$T/on/z"; git -C "$T/on" add z; git -C "$T/on" commit -q -m z; git -C "$R" worktree remove --force "$T/on"
refuses push-request-branch "" "a request branch that holds something else" feature ff
"$DA" project validate app > "$T/o" 2>&1 && ok "the answers are valid" || no "validate: $(cat "$T/o")"
exit $fail

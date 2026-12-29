#!/usr/bin/env bash
# `qargi feature finish` of a lead that cannot write to origin (lib/finish_request.sh, lib/finish_request.py): what the first half checks and leaves, and what the second does with each
# kind of answer, with a program outside that tests/finish_request_setup.sh plays. tests/test_finish_request.py reads the words one by one; tests/test_finish_request_death.sh cuts it off.
# Offline, scratch homes only. Run: tests/test_finish_request.sh
# shellcheck disable=SC2154  # rc and fail are set by the files sourced below
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_request_setup.sh
. tests/finish_request_setup.sh

still() { printf '%s %s %s %s %s' "$(tip develop)" "$(tip "$NX")" "$(tip "feature/$1")" "$(rtip)" "$(find "$I" -name '*.json' 2>/dev/null)"; }
# halts NAME CODE CAUSE WHAT [ARGS]: the finish is refused with CODE, and nothing moved and no record is left
halts() {
  local n=$1 want=$2 cause=$3 what=$4 was; shift 4; was=$(still "$n")
  finish "$n" "$@"
  if [ "$rc" = 1 ] && [ "$(code)" = "$want" ] && { [ -z "$cause" ] || grep -q "cause=$cause" "$T/e"; } && [ "$(still "$n")" = "$was" ]; then ok "$what: $want${cause:+ ($cause)}"
  else no "$what: rc=$rc code=$(code) $(out)"; fi
}
# waits NAME RC PATTERN WHAT: the second half ends with RC and moves nothing
waits() {
  local was; was="$(still "$1") $(rec_of "$1" .phase)"; finish "$1"
  [ "$rc" = "$2" ] && saw "$3" && [ "$(still "$1") $(rec_of "$1" .phase)" = "$was" ] && ok "$4: it stays open (exit $2)" || no "$4: rc=$rc $(out)"
}

# --- before the first half
feature fa 'echo a > a.txt'; suite fa; review fa; d0=$(tip develop) fa=$(tip feature/fa)
halts fa push-request-shape feature-not-passed "a feature that was never requested"
pr feature fa; halts fa push-request-open "" "a request without an answer"
outside; halts fa push-request-shape feature-not-passed "a feature whose run has no result"
outside run-passed
answers '.branches.push_develop = false'; halts fa finish-request-setting push-develop "push_develop false"; run "$DA" project validate app; [ "$rc" != 0 ] && saw 'branches.push_develop' && ok "  and project validate says so" || no "validate: rc=$rc $(out)"
answers '.branches.push_develop = true'; run "$DA" project validate app; [ "$rc" = 0 ] && ok "  push_develop true is taken" || no "validate: rc=$rc $(out)"
mkdir -p "$S/marshal"; echo '{"switch":2,"backend":"refs","remote":"origin"}' > "$S/marshal/app.enabled"; run "$DA" project validate app; [ "$rc" != 0 ] && saw 'the marshal of this project is the shared one' && ok "project validate refuses the shared marshal" || no "validate, marshal: rc=$rc $(out)"
rm "$S/marshal/app.enabled"
answers '.push_request.keep = .push_request.role | del(.push_request.role)'; halts fa push-request-unset "" "push_request without the role"; answers '.push_request.role = .push_request.keep | del(.push_request.keep)'
git -C "$R" update-ref refs/heads/push/develop-next "$fa"; halts fa develop-next-unknown "" "a commit on the branch of the merges that nothing explains"
git -C "$R" update-ref -d refs/heads/push/develop-next
ahead=$(git -C "$R" commit-tree "$d0^{tree}" -p "$d0" -m "by hand"); git -C "$R" update-ref refs/heads/develop "$ahead"
git -C "$R" update-ref refs/heads/feature/fa "$(merge_of "$fa" "$ahead")"; suite fa; halts fa finish-request-base differs "develop here is ahead of origin's"
git -C "$R" update-ref refs/heads/develop "$d0"; git -C "$R" update-ref refs/heads/feature/fa "$fa"; suite fa
was=$(still fa); run "$DA" feature finish fa --dry-run; [ "$rc" = 0 ] && [ "$(still fa)" = "$was" ] && saw '^push: none from here' && saw 'invalidated by: .*request' && ok "a dry run shows the plan and changes nothing" || no "dry: rc=$rc $(out)"

ready fb 'echo b > b.txt'
# --- the first half. A hook changes the message; no push and no question goes to origin
printf '#!/bin/sh\nprintf "\\nmade on push/develop-next\\n" >> "$1"\n' > "$R/.git/hooks/commit-msg"; chmod +x "$R/.git/hooks/commit-msg"
printf '#!/bin/sh\ncase " $* " in *" --get-url "*) ;; *" push "*|*" ls-remote "*|*" fetch "*) echo "$*" >> %q;; esac\nexec %q "$@"\n' "$T/outward" "$T/bin/git" > "$T/watch"; chmod +x "$T/watch"; mkdir "$T/seat"; mv "$T/watch" "$T/seat/git"
path=$PATH PATH=$T/seat:$PATH; half fa; PATH=$path; rm "$R/.git/hooks/commit-msg"
[ -z "$(cat "$T/outward" 2>/dev/null)" ] && ok "the first half neither pushes to origin nor asks it" || no "outward: $(cat "$T/outward")"
[ "$(git -C "$R" rev-parse "$ME^1" "$ME^2" | paste -sd' ')" = "$d0 $fa" ] && [ "$(git -C "$R" log -1 --format=%B "$ME")" = "Merge branch 'feature/fa' into develop" ] && ok "the merge has its two parents in order, and the message that qargi sets" || no "merge: $(git -C "$R" cat-file commit "$ME")"
[ "$(tip develop) $(tip feature/fa) $(otip develop)" = "$d0 $fa $d0" ] && ok "develop and the feature stay where they are" || no "moved: $(still fa)"
[ "$(req new) $(req old) $(req head) $(req feature) $(req kind)" = "$ME $d0 $fa feature/fa push-develop" ] && ok "the request names them" || no "request: $(newest)"
[ "$(rec_of fa '[.schema, .mode, .phase, .merge, .nonce] | map(tostring) | join(" ")')" = "3 request sent $ME $(req nonce)" ] && ok "the record says how far it is" || no "record: $(rec_of fa .)"
grep '"feature:finish-next"' "$S/ref-journal.jsonl" | grep -q "$ME" && ok "the ref journal has the line of the merge" || no "journal: $(tail -2 "$S/ref-journal.jsonl")"
waits fa 3 'no answer yet' "no answer"
finish fa --plan "$TOK"; [ "$rc" = 3 ] && saw 'are not read' && ok "  the same call as before reads the answer too" || no "same call: rc=$rc $(out)"
halts fb develop-next-busy "" "a second finish while one waits"; saw 'feature/fa' && ok "  and it names the one that waits" || no "busy: $(out)"
outside owner-first; waits fa 3 'push-request develop fa --commit' "a word that may change"
pr develop fa --commit "$ME"; [ "$rc" = 0 ] && saw 'the same bytes' && ok "  the same request is sent again with push-request" || no "again: rc=$rc $(out)"

# --- origin has it: the tests of the project changed meanwhile, which says nothing about a merge that is there
answers '.test_command = "echo other"'; outside
run "$DA" feature finish fa --dry-run; [ "$rc" = 0 ] && [ "$(tip develop)" = "$d0" ] && saw 'develop goes forward' && ok "a dry run says what the answer does" || no "dry, second half: rc=$rc $(out)"
finish fa; [ "$rc" = 0 ] && landed fa "$ME" && ! saw 'finish of feature/fa waits' && ok "pushed: develop here goes to the merge, and the branches, the record and the feature are gone" || no "land: rc=$rc $(still fa) $(out)"
answers '.test_command = "true"'
[ "$(grep -c '"verb":"feature:finish"' "$S/audit.log")" = 1 ] && grep '"verb":"feature:finish"' "$S/audit.log" | grep -q "merge $ME .*by qargi's rule" && ok "  with one audit line" || no "audit: $(tail -3 "$S/audit.log")"
finish fa; [ "$rc" = 1 ] && ok "  and there is nothing left to finish" || no "again: rc=$rc $(out)"

# --- refused for good: dropped, and the feature is as it was
sync() { "$DA" feature sync "$1" >"$T/sync" 2>&1 || no "(setup) sync $1: $(tail -3 "$T/sync")"; suite "$1"; review "$1"; asked "$1"; }
sync fb; d1=$(tip develop) fb=$(tip feature/fb); half fb; outside shape; finish fb
[ "$rc" = 1 ] && [ "$(tip develop) $(tip feature/fb) $(tip "$NX")" = "$d1 $fb none" ] && [ "$(rec_of fb .phase)" = none ] && saw 'dropped the merge' && ok "a final refusal drops the merge and leaves the rest" || no "drop: rc=$rc $(still fb) $(out)"
place "$ME"; refuses push-request-no-finish "" "a dropped merge that somebody puts back" develop fb
plan fb; saw 'its finish was closed' && ok "  is explained, and the next finish removes it" || no "closed: $(out)"
was=$ME; finish fb --plan "$TOK"; [ "$rc" = 0 ] && ME=$(tip "$NX") && [ "$ME" != "$was" ] || no "(setup) fb once more: rc=$rc $(out)"

# --- a request that is not read well: a new one for the same merge
nonce=$(req nonce); outside tip-moved; finish fb; [ "$rc" = 0 ] && [ "$(req new)" = "$ME" ] && [ "$(req nonce)" != "$nonce" ] && [ "$(tip "$NX")" = "$ME" ] && ok "tip-moved with the merge in its place: a new request" || no "tip-moved: rc=$rc $(out)"
outside tip-moved; place "$fb"; finish fb; [ "$rc" = 1 ] && [ "$(code)" = develop-next-unknown ] && [ "$(tip "$NX")" = "$fb" ] && ok "  with another commit there it stops" || no "elsewhere: rc=$rc $(out)"; place "$ME"

# --- given up
finish fb >/dev/null; outside owner-first; finish fb --give-up; de=$(tip "$NX")
[ "$rc" = 3 ] && [ "$de" != "$ME" ] && [ "$(req new)" = "$ME" ] && [ "$(rec_of fb .decoy)" = "$de" ] && ok "a finish given up puts another commit there and sends the old request" || no "give up: rc=$rc $(out)"
waits fb 3 'may change|allow first' "  until that request is closed"
refuses push-request-no-finish "" "  the commit put there is not requested itself" develop fb
outside tip-moved; finish fb; [ "$rc" = 1 ] && [ "$(tip develop) $(tip feature/fb) $(tip "$NX") $(rec_of fb .phase)" = "$d1 $fb none none" ] && ok "  tip-moved closes it, and the merge is dropped" || no "closed: rc=$rc $(still fb) $(out)"
half fb; outside no-run; finish fb --give-up; answer pushed develop "$ME" "{\"origin\":\"$ME\"}"; git -C "$O" fetch -q "$R" "$ME"; git -C "$O" update-ref refs/heads/develop "$ME"
finish fb; [ "$rc" = 0 ] && landed fb "$ME" && ok "  and when origin took it before, it lands" || no "given up, pushed: rc=$rc $(still fb) $(out)"

# --- nobody knows: a person looks
ready fc 'echo c > c.txt'; half fc; d2=$(tip develop); outside unclear; waits fc 4 'a person looks at origin' "unclear"
finish fc --give-up; [ "$rc" = 4 ] && [ "$(tip "$NX")" = "$ME" ] && ok "  it cannot be given up" || no "give up, unclear: rc=$rc $(out)"
finish fc --origin-has; TOK=$(token); [ "$rc" = 0 ] && [ -n "$TOK" ] && [ "$(tip develop)" = "$d2" ] && ok "  --origin-has shows a plan" || no "origin-has: rc=$rc $(out)"
finish fc --origin-lacks --plan "$TOK" --approved "I looked"; [ "$rc" != 0 ] && [ "$(tip develop)" = "$d2" ] && [ "$(rec_of fc .phase)" = sent ] && ok "  its token is not one for --origin-lacks" || no "other token: rc=$rc $(out)"
finish fc --origin-has --plan "$TOK"; [ "$rc" != 0 ] && [ "$(tip develop)" = "$d2" ] && ok "  and needs the words" || no "no words: rc=$rc $(out)"
git -C "$O" fetch -q "$R" "$ME"; git -C "$O" update-ref refs/heads/develop "$ME"
finish fc --origin-has --plan "$TOK" --approved "I looked, it is there"; [ "$rc" = 0 ] && landed fc "$ME" && ok "  with them it lands" || no "has: rc=$rc $(out)"
ready fd 'echo d > d.txt'; half fd; outside unclear; plan fd --origin-lacks; finish fd --origin-lacks --plan "$TOK" --approved "I looked, it is not there"
[ "$rc" = 0 ] && [ "$(tip develop) $(tip "$NX") $(rec_of fd .phase)" = "$(otip develop) none none" ] && ok "  --origin-lacks drops it" || no "lacks: rc=$rc $(out)"

# --- origin went on without us
half fd; fd=$ME; other=$(git -C "$O" commit-tree "$(otip develop)^{tree}" -p "$(otip develop)" -m "from elsewhere"); git -C "$O" update-ref refs/heads/develop "$other"; outside
waits fd 3 "bring in $other" "origin moved to a commit that is not here"
finish fd --give-up; [ "$rc" = 1 ] && [ "$(tip "$NX")" = "$fd" ] && ok "  it cannot be given up before that is known" || no "give up, far: rc=$rc $(out)"
git -C "$R" fetch -q origin; finish fd; [ "$rc" = 1 ] && [ "$(tip "$NX") $(rec_of fd .phase)" = "none none" ] && ok "  once it is here and lacks the merge, the merge is dropped" || no "moved: rc=$rc $(out)"
git -C "$R" update-ref refs/heads/develop "$other"; sync fd; half fd; outside

# --- develop here moved while the finish waited
hand=$(git -C "$R" commit-tree "$other^{tree}" -p "$other" -m "by hand"); git -C "$R" update-ref refs/heads/develop "$hand"
finish fd; [ "$rc" = 1 ] && [ "$(code)" = develop-next-moved ] && saw 'by hand' && [ "$(tip develop) $(rec_of fd .phase)" = "$hand sent" ] && ok "develop with a commit that origin lacks is not reset, and the commit is named" || no "moved here: rc=$rc $(out)"
git -C "$R" update-ref refs/heads/develop "$ME"; finish fd; [ "$rc" = 0 ] && landed fd "$ME" && ok "  develop that holds the merge already has landed" || no "holds: rc=$rc $(out)"

# --- the run of develop failed after the push
answer run-failed develop "$ME"; broken=$ME
ready fe 'echo e > e.txt'; halts fe develop-run-failed "" "another feature while the run of develop has failed"
plan fe --fixes-develop; saw 'is said to mend develop' && finish fe --fixes-develop --plan "$TOK"; ME=$(tip "$NX"); [ "$rc" = 0 ] || no "(setup) fe: rc=$rc $(out)"
outside; finish fe; [ "$rc" = 0 ] && landed fe "$ME" && saw "tell the owner: feature/fe is said to mend develop, whose run failed at ${broken:0:12}" && ok "  the one that mends it goes, and the owner gets a report" || no "fixes: rc=$rc $(out)"
ready ff 'echo f > f.txt'; halts ff develop-run-failed "" "  before its run has passed"
answer run-passed develop "$ME"; half ff; ok "  after that every feature goes again"

# --- a workspace that was made anew: the branch and the commit of the merge are gone
git -C "$R" update-ref -d refs/heads/push/develop-next; git -C "$R" reflog expire --expire=now --all; git -C "$R" gc -q --prune=now
git -C "$R" cat-file -e "$ME" 2>/dev/null && no "(setup) the merge is still there"
finish ff; [ "$rc" = 3 ] && [ "$(tip "$NX")" = "$ME" ] && ok "the same merge is made again from the record" || no "rebuilt: rc=$rc $(out)"
outside tip-moved; git -C "$R" update-ref -d refs/heads/push/develop-next; git -C "$R" reflog expire --expire=now --all; git -C "$R" gc -q --prune=now
finish ff --dry-run; [ "$rc" = 1 ] && saw 'makes the same commit again from the record' && ! saw 'could not be read' && ! git -C "$R" cat-file -e "$ME" 2>/dev/null && ok "  a dry run before a new request says that the real call does it" || no "rebuilt, dry run: rc=$rc $(out)"
finish ff; [ "$rc" = 0 ] && [ "$(tip "$NX")" = "$ME" ] && [ "$(req new)" = "$ME" ] && ok "  which it does, and sends" || no "rebuilt, a new request: rc=$rc $(out)"
f=$I/app-feature-ff.json; cp "$f" "$T/rec"; jq '.schema = 4' "$T/rec" > "$f"; finish ff; [ "$rc" = 1 ] && [ "$(code)" = finish-request-record ] && [ "$(jq .schema "$f")" = 4 ] && ok "a record of a later version is refused, not taken for none" || no "schema 4: rc=$rc $(out)"
cp "$T/rec" "$f"; outside; finish ff; [ "$rc" = 0 ] && landed ff "$ME" || no "ff: rc=$rc $(out)"

[ "$fail" = 0 ] && echo "test_finish_request: all passed"
exit "$fail"

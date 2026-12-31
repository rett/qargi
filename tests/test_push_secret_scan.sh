#!/usr/bin/env bash
# The verbs that push commits outside a finish run the secret scan of what the push sends right before it and refuse on anything but a pass
# (lib/gitflow.sh push_secret_scan, push-secret-scan): the push of a feature branch under branches.push_features (feature start, merge, sync), release
# push (and release fix --push, which is release push). The range starts at the tip origin has for the branch, asked live, else at origin's tip of
# the branch it was cut from, else it is the whole history of the head (the root commit included); with a push address that is not the fetch address
# (remote.origin.pushurl, or a second url, which a push also goes to) those tips are asked at each push address, and one that cannot be asked gives the whole history. A planted key refuses with the verdict line and
# never its bytes, and nothing is pushed; a clean push goes on. Every key is made at test time (ssh-keygen): this file holds no secret.
# Hermetic: a scratch HOME and configuration (an empty allowlist), bare origins, a gh stub. Needs gitleaks on PATH. Run: tests/test_push_secret_scan.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s"
printf '#!/usr/bin/env bash\nexit 1\n' > "$T/gh"; chmod +x "$T/gh"; export QARGI_GH=$T/gh   # no GitHub: pr list finds nothing, pr create fails
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, an approval would be refused as a member's
command -v gitleaks >/dev/null 2>&1 && ok "gitleaks is on PATH" || no "gitleaks is not on PATH: the pushing verbs refuse without it, and this test cannot show a pass"
keyfile() { ssh-keygen -q -t ed25519 -N '' -C test -f "$T/key.$$" </dev/null && mv "$T/key.$$" "$1" && rm -f "$T/key.$$.pub"; }   # FILE: a private key made now
plant() { # REPO BRANCH FILE: a commit on BRANCH that adds a private key made now (never printed) as FILE
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$1" worktree add -q "$w" "$2"
  keyfile "$w/$3"; git -C "$w" add -A; git -C "$w" commit -q -m "add $3"; git -C "$1" worktree remove --force "$w"; task_pass "$1" "$2"
}
task() { # REPO BRANCH FROM NAME: BRANCH with one clean commit, cut from FROM
  git -C "$1" branch "$2" "$3"; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$1" worktree add -q "$w" "$2"
  echo "$4" > "$w/$4.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $4"; git -C "$1" worktree remove --force "$w"; task_pass "$1" "$2"
}
refused() { grep -q "^qargi-refusal/1 {\"code\":\"$1\",\"exit\":1,\"verb\":\"$2\"" <<<"$3"; }   # CODE VERB OUTPUT: the contract line of the refusal
rev() { git -C "$1" rev-parse -q --verify "$2" 2>/dev/null || echo none; }
nokey() { ! grep -q 'PRIVATE KEY\|b3BlbnNzaC1rZXk' <<<"$1"; }   # OUTPUT: no part of a key (its armour, the start of its base64 body)
project() { # NAME REPO [BRANCHES-JSON]: the stored answers of a gitflow project
  jq -n --arg n "$1" --arg p "$2" --argjson b "${3:-null}" '{schema:1, project:$n, methodology:"gitflow", repo:{url:("https://github.com/acme/" + $n), path:$p, long_lived:["master","develop"]}, test_command:"true"} + (if $b then {branches:$b} else {} end)' > "$T/c/projects/$1.json"
}

# --- feature branches pushed under branches.push_features always: origin has master and develop
R=$T/app; O=$T/origin.git; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
project app "$R" '{"push_features":"always"}'
export QARGI_PROJECT=app
F="$DA feature"

# 1. feature start pushes the new branch: nothing on it that origin's develop lacks, so the scan has nothing to read and the push goes on
out=$($F start one 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$O" feature/one)" = "$(rev "$R" feature/one)" ] && grep -q '^pushed feature/one to origin' <<<"$out" \
  && ok "feature start pushes the branch (nothing beyond origin's develop to scan)" || no "feature start: rc=$rc $out"

# 2. feature merge of a clean task: the scan from origin's tip of the feature to the merge passes (said on standard error) and the push goes on
task "$R" agent/clean develop clean
out=$($F merge one agent/clean 2>&1); rc=$?
o=$(rev "$O" feature/one)
[ $rc = 0 ] && [ "$o" = "$(rev "$R" feature/one)" ] && grep -q '^qargi: secret scan of the commits for feature/one ([0-9a-f]\{12\}\.\.[0-9a-f]\{12\}): secret-scan pass 2 commits, 0 allowed' <<<"$out" \
  && ok "feature merge: the scan of what the push sends passes and the branch is pushed" || no "clean merge: rc=$rc $out"

# 3. feature merge of a task with a key: refused (push-secret-scan) after the merge here, nothing pushed, never the key
task "$R" agent/leak develop leak; plant "$R" agent/leak id_leak
out=$($F merge one agent/leak 2>&1); rc=$?
h=$(rev "$R" feature/one)
[ $rc = 1 ] && refused push-secret-scan "feature merge" "$out" && [ "$(rev "$O" feature/one)" = "$o" ] && [ "$h" != "$o" ] \
  && grep -q '"detail":"branch=sha256:[0-9a-f]* base=[0-9a-f]* tip=[0-9a-f]* outcome=findings not_allowed=1 verdict=sha256:' <<<"$out" \
  && grep -q "^qargi: refused \[push-secret-scan\] feature merge: the secret scan of the commits a push of feature/one sends (${o:0:12}\.\.${h:0:12}) did not pass: secret-scan fail [0-9]* commits, 0 allowed, 1 not allowed: private-key id_leak " <<<"$out" \
  && grep -q "^  more: .*nothing was pushed: feature/one here is at ${h:0:12}, as feature merge left it, and origin keeps what it had. The scan again, in .*: qargi secret-scan --project app --range ${o}\.\.${h}" <<<"$out" \
  && nokey "$out" && ok "feature merge: a key in the merged task is refused before the push (push-secret-scan), origin keeps its tip, no key printed" || no "leaky merge: rc=$rc $out"

# 4. a branch origin does not have yet is scanned from origin's develop: a key on develop here that origin lacks is in the range
plant "$R" develop id_dev
d=$(rev "$O" develop)
out=$($F start two 2>&1); rc=$?
[ $rc = 1 ] && refused push-secret-scan "feature start" "$out" && [ "$(rev "$O" feature/two)" = none ] && [ "$(rev "$R" feature/two)" != none ] \
  && grep -q "sends (${d:0:12}\.\.[0-9a-f]\{12\}) did not pass: .*private-key id_dev " <<<"$out" \
  && ok "feature start: a new branch is scanned from origin's develop, and a key on develop here that origin lacks refuses its push" || no "start from develop: rc=$rc $out"

# --- a push address that is not the fetch address (remote.origin.pushurl): the range starts at what the repository pushed to has, asked there
R4=$T/pu; O4=$T/pu-fetch.git; P4=$T/pu-push.git; git init -q -b master "$R4"; git init -q --bare "$O4"; git init -q --bare "$P4"
echo 0.1.0 > "$R4/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R4/CHANGELOG.md"
git -C "$R4" add -A && git -C "$R4" commit -q -m one && git -C "$R4" branch develop && git -C "$R4" remote add origin "$O4" && git -C "$R4" push -q origin master develop
git -C "$R4" push -q "$P4" master develop
git -C "$R4" checkout -q -b parked
project pu "$R4" '{"push_features":"always"}'
out=$(QARGI_PROJECT=pu $F start one 2>&1) || no "feature start in pu: $out"
plant "$R4" feature/one id_pu; git -C "$R4" push -q origin feature/one   # the fetch repository has the key; the push repository has no feature/one
git -C "$R4" config remote.origin.pushurl "$P4"
d=$(rev "$P4" develop)
task "$R4" agent/pu1 develop pu1
out=$(QARGI_PROJECT=pu $F merge one agent/pu1 2>&1); rc=$?
[ $rc = 1 ] && refused push-secret-scan "feature merge" "$out" && [ "$(rev "$P4" feature/one)" = none ] \
  && grep -q "sends (${d:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail [0-9]* commits, 0 allowed, 1 not allowed: private-key id_pu " <<<"$out" && nokey "$out" \
  && ok "with a push address that is not the fetch address the push range starts at what the push address has (its develop), so a key the fetch address already has is scanned and refused" \
  || no "pushurl range: rc=$rc $out"
# a push address that cannot be asked: the whole history of the head is scanned
git -C "$R4" config remote.origin.pushurl "$T/no-such.git"
root=$(rev "$R4" master)
task "$R4" agent/pu2 develop pu2
out=$(QARGI_PROJECT=pu $F merge one agent/pu2 2>&1); rc=$?
[ $rc = 1 ] && refused push-secret-scan "feature merge" "$out" && grep -q "sends (${root:0:12}\.\.[0-9a-f]\{12\}) did not pass: .*private-key id_pu " <<<"$out" \
  && ok "a push address that cannot be asked scans the whole history of the head" || no "pushurl unreachable: rc=$rc $out"
# once the push address has the branch with the key, the range starts there: only the new merges are scanned, they pass and the push goes there
git -C "$R4" config remote.origin.pushurl "$P4"
k=$(rev "$O4" feature/one); git -C "$R4" push -q "$P4" "$k:refs/heads/feature/one"
task "$R4" agent/pu3 develop pu3
out=$(QARGI_PROJECT=pu $F merge one agent/pu3 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$P4" feature/one)" = "$(rev "$R4" feature/one)" ] && [ "$(rev "$O4" feature/one)" = "$k" ] \
  && grep -q "^qargi: secret scan of the commits for feature/one (${k:0:12}\.\.[0-9a-f]\{12\}): secret-scan pass " <<<"$out" \
  && ok "the push address's own tip of the branch starts the range, and the clean merges reach the push address only" || no "pushurl clean: rc=$rc $out"

# --- an origin with a second url and no pushurl (git remote set-url --add): fetch and ls-remote ask the first url, a push goes to both, so the
# range starts at what both have; the first url's tip of the branch, which the second lacks, does not start it
R5=$T/two; O5=$T/two-first.git; P5=$T/two-second.git; git init -q -b master "$R5"; git init -q --bare "$O5"; git init -q --bare "$P5"
echo 0.1.0 > "$R5/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R5/CHANGELOG.md"
git -C "$R5" add -A && git -C "$R5" commit -q -m one && git -C "$R5" branch develop && git -C "$R5" remote add origin "$O5" && git -C "$R5" push -q origin master develop
git -C "$R5" push -q "$P5" master develop && git -C "$R5" checkout -q -b parked
project two "$R5" '{"push_features":"always"}'
out=$(QARGI_PROJECT=two $F start one 2>&1) || no "feature start in two: $out"
plant "$R5" feature/one id_two; git -C "$R5" push -q origin feature/one   # the first url has the key on feature/one; the second has no feature/one
git -C "$R5" remote set-url --add origin "$P5"
[ "$(git -C "$R5" remote get-url --push --all origin | wc -l)" = 2 ] && [ -z "$(git -C "$R5" config --get remote.origin.pushurl)" ] || no "origin of two has not two urls"
d=$(rev "$P5" develop)
task "$R5" agent/two1 develop two1
out=$(QARGI_PROJECT=two $F merge one agent/two1 2>&1); rc=$?
[ $rc = 1 ] && refused push-secret-scan "feature merge" "$out" && [ "$(rev "$P5" feature/one)" = none ] \
  && grep -q "sends (${d:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail [0-9]* commits, 0 allowed, 1 not allowed: private-key id_two " <<<"$out" && nokey "$out" \
  && ok "with a second url and no pushurl both urls are push addresses: the second lacks the branch, so the range starts at their develop and the key the first url has is refused" \
  || no "second url range: rc=$rc $out"

# --- the whole history: origin has none of the branches, and the key is in the root commit
R2=$T/fresh; O2=$T/fresh.git; git init -q -b master "$R2"; git init -q --bare "$O2"
keyfile "$R2/id_root"; echo 0.1.0 > "$R2/VERSION"
git -C "$R2" add -A && git -C "$R2" commit -q -m root && git -C "$R2" branch develop && git -C "$R2" remote add origin "$O2" && git -C "$R2" checkout -q -b parked
root=$(rev "$R2" master)
project fresh "$R2" '{"push_features":"always"}'
out=$(QARGI_PROJECT=fresh $F start one 2>&1); rc=$?
[ $rc = 1 ] && refused push-secret-scan "feature start" "$out" && [ -z "$(git -C "$O2" for-each-ref)" ] \
  && grep -q "sends (${root:0:12}\.\.${root:0:12}) did not pass: secret-scan fail 1 commits, 0 allowed, 1 not allowed: private-key id_root $root 1" <<<"$out" \
  && grep -q "The scan again, in .*: qargi secret-scan --project fresh --commit $root" <<<"$out" && nokey "$out" \
  && ok "with no branch on origin the whole history of the head is scanned, its root commit included: a key there refuses the push" || no "root key: rc=$rc $out"

# --- the whole history with a replace ref that makes a commit of the head parentless (git replace --graft): the root that starts the range is read
# with replace objects off, as the scan reads, so the key in the real root, which the push sends, refuses it. With replace objects on the range
# started at the grafted commit and the push went on. The verb runs with GIT_NO_REPLACE_OBJECTS removed, so replace refs are on whatever the caller set.
R6=$T/graft; O6=$T/graft.git; git init -q -b master "$R6"; git init -q --bare "$O6"
keyfile "$R6/id_old"; echo 0.1.0 > "$R6/VERSION"
git -C "$R6" add -A && git -C "$R6" commit -q -m root && git -C "$R6" rm -q id_old && git -C "$R6" commit -q -m "the key out"
echo mid > "$R6/mid.txt"; git -C "$R6" add -A && git -C "$R6" commit -q -m mid
mid=$(rev "$R6" master); root=$(rev "$R6" master~2)
echo top > "$R6/top.txt"; git -C "$R6" add -A && git -C "$R6" commit -q -m top
git -C "$R6" replace --graft "$mid" && git -C "$R6" branch develop && git -C "$R6" remote add origin "$O6" && git -C "$R6" checkout -q -b parked
[ "$(env -u GIT_NO_REPLACE_OBJECTS git -C "$R6" rev-list --max-parents=0 master)" = "$mid" ] || no "the replace ref does not show the mid commit as a root"
project graft "$R6" '{"push_features":"always"}'
out=$(env -u GIT_NO_REPLACE_OBJECTS QARGI_PROJECT=graft $F start one 2>&1); rc=$?
[ $rc = 1 ] && refused push-secret-scan "feature start" "$out" && [ -z "$(git -C "$O6" for-each-ref)" ] \
  && grep -q "sends (${root:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail 1 commits, 0 allowed, 1 not allowed: private-key id_old $root 1" <<<"$out" \
  && grep -q "The scan again, in .*: qargi secret-scan --project graft --commit $root" <<<"$out" && nokey "$out" \
  && ok "a replace ref that makes a commit of the head parentless does not start the whole history there: the key in the real root refuses the push" \
  || no "grafted root: rc=$rc $out"

# --- release push: the release branch is scanned from origin's tip of it, else from origin's master
R3=$T/rel; O3=$T/rel.git; git init -q -b master "$R3"; git init -q --bare "$O3"
echo 0.1.0 > "$R3/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a thing\n' > "$R3/CHANGELOG.md"
git -C "$R3" add -A && git -C "$R3" commit -q -m one && git -C "$R3" branch develop && git -C "$R3" remote add origin "$O3" && git -C "$R3" push -q origin master develop
git -C "$R3" checkout -q -b parked
project rel "$R3"
export QARGI_PROJECT=rel
REL="$DA release"
rstart() { local t; $REL verify "$1" >/dev/null 2>&1; t=$($REL start "$1" 2>&1 | tok); [ -n "$t" ] && $REL start "$1" --plan "$t" --approved go >/dev/null 2>&1; }
rpush() { local t; t=$($REL push "$1" 2>&1 | tok); [ -n "$t" ] || { echo "no plan token for release push $1"; return 1; }; $REL push "$1" --plan "$t" --approved go 2>&1; }
rstart 0.2.0 || no "release start 0.2.0"
plant "$R3" release/0.2.0 id_rel
m=$(rev "$O3" master); h=$(rev "$R3" release/0.2.0)
out=$(rpush 0.2.0); rc=$?
[ $rc = 1 ] && refused push-secret-scan "release push" "$out" && [ "$(rev "$O3" release/0.2.0)" = none ] \
  && grep -q "sends (${m:0:12}\.\.${h:0:12}) did not pass: secret-scan fail [0-9]* commits, 0 allowed, 1 not allowed: private-key id_rel " <<<"$out" \
  && grep -q "^  more: .*nothing was pushed: release/0.2.0 here is at ${h:0:12}; take the secret out of release/0.2.0" <<<"$out" && nokey "$out" \
  && ok "release push: a key on the release branch is refused before the push (push-secret-scan), scanned from origin's master" || no "release key: rc=$rc $out"
git -C "$R3" branch -f release/0.2.0 "$(rev "$R3" release/0.2.0~1)"
out=$(rpush 0.2.0); rc=$?
[ "$(rev "$O3" release/0.2.0)" = "$(rev "$R3" release/0.2.0)" ] && grep -q "^qargi: secret scan of the commits for release/0.2.0 (${m:0:12}\.\.[0-9a-f]\{12\}): secret-scan pass " <<<"$out" \
  && ok "release push: with the key taken out the scan passes and the branch reaches origin" || no "clean release push: rc=$rc $out"
plant "$R3" release/0.2.0 id_fix
o=$(rev "$O3" release/0.2.0)
t=$($REL fix 0.2.0 --push 2>&1 | tok); out=$($REL fix 0.2.0 --push --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused push-secret-scan "release push" "$out" && [ "$(rev "$O3" release/0.2.0)" = "$o" ] \
  && grep -q "sends (${o:0:12}\.\.[0-9a-f]\{12\}) did not pass: .*private-key id_fix " <<<"$out" \
  && ok "release fix --push: a fix with a key is scanned from origin's tip of the branch and refused" || no "fix push: rc=$rc $out"
# a PATH without gitleaks: the scan does not run, which refuses the push (outcome not-run)
git -C "$R3" branch -f release/0.2.0 "$o"; task "$R3" agent/x release/0.2.0 x; git -C "$R3" branch -f release/0.2.0 agent/x
mkdir "$T/nogl"
IFS=: read -ra dirs <<<"$PATH"
for d in "${dirs[@]}"; do for f in "$d"/*; do n=${f##*/}; [ "$n" = gitleaks ] || [ -e "$T/nogl/$n" ] || [ ! -x "$f" ] || ln -s "$f" "$T/nogl/$n"; done; done
t=$($REL push 0.2.0 2>&1 | tok); out=$(PATH=$T/nogl $REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused push-secret-scan "release push" "$out" && grep -q 'outcome=not-run not_allowed=0' <<<"$out" && grep -q 'did not pass: secret-scan fail: gitleaks is not on PATH' <<<"$out" \
  && [ "$(rev "$O3" release/0.2.0)" = "$o" ] && ok "release push without gitleaks on PATH is refused (push-secret-scan, not-run), nothing pushed" || no "no gitleaks: rc=$rc $out"

exit $fail

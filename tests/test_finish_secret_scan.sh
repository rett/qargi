#!/usr/bin/env bash
# feature finish and release finish refuse, before the intent record, a tag, the push or any ref, unless the secret scan of exactly the commits they put on a
# branch passes (lib/gitflow.sh secret_scan_gate, finish-secret-scan): with a push from the tip origin has, asked live, to the new tip; without one from the
# branch before the merge to the merge. A planted key refuses with the verdict line and never its bytes; a PATH without gitleaks refuses (a scan that did not
# run is a failed check); a key that origin holds already is not in the range; with a push address that is not the fetch address (remote.origin.pushurl,
# a second url) the range starts at the tip every push address has, else it is the whole history of the new tip; for a branch origin lacks it starts
# at what origin has on a ref. Every key is made at test time (ssh-keygen): this file holds no secret.
# Hermetic: a scratch HOME and configuration (an empty allowlist), a bare origin. Needs gitleaks on PATH. Run: tests/test_finish_secret_scan.sh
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
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/bin"
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, an approval would be refused as a member's
command -v gitleaks >/dev/null 2>&1 && ok "gitleaks is on PATH" || no "gitleaks is not on PATH: the finishing verbs refuse without it, and this test cannot show a pass"
# a PATH with every command of this one but gitleaks (the hermetic wrappers first)
mkdir "$T/nogl"
IFS=: read -ra dirs <<<"$PATH"
for d in "${dirs[@]}"; do for f in "$d"/*; do n=${f##*/}; [ "$n" = gitleaks ] || [ -e "$T/nogl/$n" ] || [ ! -x "$f" ] || ln -s "$f" "$T/nogl/$n"; done; done
PATH_NOGL=$T/nogl
plant() { # REPO BRANCH FILE: a commit on BRANCH that adds a private key made now (never printed) as FILE
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$1" worktree add -q "$w" "$2"
  ssh-keygen -q -t ed25519 -N '' -C test -f "$T/key.$$" </dev/null && mv "$T/key.$$" "$w/$3" && rm -f "$T/key.$$.pub"
  git -C "$w" add -A; git -C "$w" commit -q -m "add $3"; git -C "$1" worktree remove --force "$w"; task_pass "$1" "$2"
}
task() { # REPO BRANCH FROM NAME: BRANCH with one clean commit, cut from FROM
  git -C "$1" branch "$2" "$3"; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$1" worktree add -q "$w" "$2"
  echo "$4" > "$w/$4.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $4"; git -C "$1" worktree remove --force "$w"; task_pass "$1" "$2"
}
refused() { grep -q "^qargi-refusal/1 {\"code\":\"$1\",\"exit\":1,\"verb\":\"$2\"" <<<"$3"; }   # CODE VERB OUTPUT: the contract line of the refusal
rev() { git -C "$1" rev-parse -q --verify "$2" 2>/dev/null || echo none; }
refs() { { git -C "$R" for-each-ref --format='%(refname) %(objectname)'; [ -z "${O:-}" ] || git -C "$O" for-each-ref --format='origin %(refname) %(objectname)'; } | sort; }
nokey() { ! grep -q 'PRIVATE KEY\|b3BlbnNzaC1rZXk' <<<"$1"; }   # OUTPUT: no part of a key (its armour, the start of its base64 body)

# --- the feature: a repository with an origin, develop pushed
R=$T/app; O=$T/origin.git; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
export QARGI_PROJECT=app
F="$DA feature"
feat() { $F start "$1" >/dev/null 2>&1; task "$R" "agent/t$1" develop "t$1"; [ -z "${2:-}" ] || plant "$R" "agent/t$1" "$2"; $F merge "$1" "agent/t$1" >/dev/null 2>&1; $F verify "$1" >/dev/null 2>&1; }
fin() { local t; t=$($F finish --without-review "$1" 2>&1 | tok); [ -n "$t" ] || { echo "no plan token for feature finish $1"; return 1; }; $F finish --without-review "$1" --plan "$t" --approved go 2>&1; }   # NAME [ENV...]

# 1. a clean feature: the scan of origin's develop..the merge passes and the finish lands
feat clean
o0=$(rev "$O" develop)
out=$(fin clean); rc=$?
m=$(rev "$R" develop)
[ $rc = 0 ] && [ "$(rev "$O" develop)" = "$m" ] && grep -q "^qargi: secret scan of the commits for develop (${o0:0:12}\.\.${m:0:12}): secret-scan pass [0-9]* commits, 0 allowed" <<<"$out" \
  && ok "feature finish: the scan of origin's develop to the merge passes (said on standard error) and develop lands here and on origin" || no "clean finish: rc=$rc $out"

# 2. a planted key: refused (finish-secret-scan) with the verdict line and nothing moved, no intent record, never the key
feat leak id_test
before=$(refs)
out=$(fin leak); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "feature finish" "$out" && grep -q '"detail":"branch=sha256:[0-9a-f]* base=[0-9a-f]* tip=[0-9a-f]* outcome=findings not_allowed=1 verdict=sha256:' <<<"$out" \
  && grep -q '^qargi: refused \[finish-secret-scan\] feature finish: the secret scan of the commits for develop (.*) did not pass: secret-scan fail [0-9]* commits, 0 allowed, 1 not allowed: private-key id_test ' <<<"$out" \
  && grep -q '^  more: secret-scan fail .*private-key id_test .*nothing was pushed, develop here was not moved and feature/leak was not deleted. The scan again, in .*: qargi secret-scan --project app --range ' <<<"$out" \
  && ok "feature finish: a planted key is refused (exit 1, finish-secret-scan) with the verdict line in the message and the more: line, its parts in the detail" || no "planted key: rc=$rc $out"
[ "$(refs)" = "$before" ] && [ ! -e "$T/s/finish-intent/app-feature-leak.json" ] && ok "and every ref here and on origin is unchanged, with no intent record" || no "refs moved: $(diff <(echo "$before") <(refs))"
nokey "$out" && ok "and no part of the key is printed" || no "the key reached the output"

# 3. a PATH without gitleaks: a scan that did not run refuses (outcome not-run), nothing moved
feat nogl
before=$(refs)
t=$($F finish --without-review nogl 2>&1 | tok); out=$(PATH=$PATH_NOGL $F finish --without-review nogl --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "feature finish" "$out" && grep -q 'outcome=not-run not_allowed=0' <<<"$out" && grep -q 'did not pass: secret-scan fail: gitleaks is not on PATH' <<<"$out" \
  && [ "$(refs)" = "$before" ] && [ ! -e "$T/s/finish-intent/app-feature-nogl.json" ] \
  && ok "feature finish without gitleaks on PATH is refused (finish-secret-scan, not-run): a missing scan is a failed check, and nothing moved" || no "no gitleaks: rc=$rc $out"
out=$(fin nogl); rc=$?
[ $rc = 0 ] && [ "$(rev "$O" develop)" = "$(rev "$R" develop)" ] && ok "and with gitleaks back the same feature finishes" || no "nogl again: rc=$rc $out"

# 3b. a key that only a merge commit on the feature adds (a merge left open, a key added, then committed): git log -p shows no diff for a merge,
# so the scan reads the merge's remerge diff, and the finish is refused with the merge commit named
feat evil
task "$R" side develop side
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/evil
git -C "$w" merge -q --no-ff --no-commit side
ssh-keygen -q -t ed25519 -N '' -C test -f "$T/key.$$" </dev/null && mv "$T/key.$$" "$w/id_merge" && rm -f "$T/key.$$.pub"
git -C "$w" add id_merge; git -C "$w" commit -q -m "merge side"; evil=$(git -C "$w" rev-parse HEAD); git -C "$R" worktree remove --force "$w"
$F verify evil >/dev/null 2>&1
before=$(refs)
out=$(fin evil); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "feature finish" "$out" && grep -q "did not pass: secret-scan fail [0-9]* commits, 0 allowed, 1 not allowed: private-key id_merge $evil 1" <<<"$out" \
  && [ "$(refs)" = "$before" ] && nokey "$out" \
  && ok "feature finish: a key that only a merge commit on the feature adds is found (its remerge diff) and refused, nothing moved" || no "merge key: rc=$rc $out"

# 4. a finish without a push (branches.push_develop false): the range is develop before the merge..the merge
jq '.branches = {push_develop: false}' "$T/c/projects/app.json" > "$T/p.json" && mv "$T/p.json" "$T/c/projects/app.json"
feat local1 id_local
d0=$(rev "$R" develop); before=$(refs)
out=$(fin local1); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "feature finish" "$out" && grep -q "the secret scan of the commits for develop (${d0:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail [0-9]* commits" <<<"$out" \
  && [ "$(refs)" = "$before" ] && ok "feature finish without a push scans develop before the merge to the merge, and refuses a key there" || no "no push: rc=$rc $out"
jq 'del(.branches)' "$T/c/projects/app.json" > "$T/p.json" && mv "$T/p.json" "$T/c/projects/app.json"

# 5. exactly the commits pushed: a key that origin holds already (pushed by hand) is not in the range, so a clean feature on top finishes
plant "$R" develop id_old; git -C "$R" push -q origin develop
feat later
out=$(fin later); rc=$?
[ $rc = 0 ] && [ "$(rev "$O" develop)" = "$(rev "$R" develop)" ] && grep -q 'secret scan of the commits for develop .*: secret-scan pass [0-9]* commits' <<<"$out" \
  && ok "feature finish scans from the tip origin has: a key origin holds already is not in the range" || no "range from origin: rc=$rc $out"
# and a commit of develop here that origin lacks is in the range: the push would send it, so a key there refuses a clean feature on top
plant "$R" develop id_here
feat last
o0=$(rev "$O" develop); before=$(refs)
out=$(fin last); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "feature finish" "$out" && grep -q "the secret scan of the commits for develop (${o0:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail .*private-key id_here " <<<"$out" \
  && [ "$(refs)" = "$before" ] && ok "and a key on develop here that origin lacks is in the range (it starts at origin's tip, not at develop here): refused" || no "local develop key: rc=$rc $out"

# 6. a push address that is not the fetch address (remote.origin.pushurl): origin's develop (the fetch address) is not where the push goes, so the
# finish scans from the develop the push address has (asked there: the finish names the branch), else the whole history of the new develop; a key the
# fetch repository has and the push repository lacks would be sent, and is refused
R=$T/pu; O=$T/pu-fetch.git; P=$T/pu-push.git; git init -q -b master "$R"; git init -q --bare "$O"; git init -q --bare "$P"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" push -q "$P" master develop && git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"pu", methodology:"gitflow", repo:{url:"https://github.com/acme/pu", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/pu.json"
export QARGI_PROJECT=pu
plant "$R" develop id_pub; git -C "$R" push -q origin develop
git -C "$R" config remote.origin.pushurl "$P"
feat pu1
root=$(rev "$R" master); p0=$(rev "$P" develop); before=$(refs)
out=$(fin pu1); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "feature finish" "$out" && grep -q "the secret scan of the commits for develop (${p0:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail .*private-key id_pub " <<<"$out" \
  && [ "$(refs)" = "$before" ] && [ "$(rev "$P" develop)" = "$p0" ] && nokey "$out" \
  && ok "with a push address that is not the fetch address feature finish scans from the develop the push address has: a key only the fetch repository has is refused, nothing pushed" \
  || no "pushurl finish: rc=$rc $out"
# a push address that cannot be asked: the whole history of the new develop
git -C "$R" config remote.origin.pushurl "$T/no-such.git"
out=$(fin pu1); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "feature finish" "$out" && grep -q "the secret scan of the commits for develop (${root:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail .*private-key id_pub " <<<"$out" \
  && [ "$(refs)" = "$before" ] && nokey "$out" \
  && ok "and with a push address that cannot be asked it scans the whole history of develop" || no "pushurl unreachable finish: rc=$rc $out"
git -C "$R" config remote.origin.pushurl "$P"
# secret_scan_base itself: with the branch named it asks the push address (its develop, which this repository has); without it, nothing (the whole
# history); with origin pushing where it fetches, the fetch address's tip as before
sb() { bash -c '. "$1/lib/lib.sh"; . "$1/lib/gitflow.sh"; REPO=$2; shift 2; secret_scan_base "$@"' sb "${DA%/bin/qargi}" "$R" "$@"; }
o1=$(rev "$O" develop); d1=$(rev "$R" develop)
[ "$(sb found "$o1" "$d1" develop)" = "$p0" ] && [ -z "$(sb found "$o1" "$d1")" ] \
  && ok "secret_scan_base asks the push address for the branch it is given, and gives the whole history without one" || no "secret_scan_base with pushurl: '$(sb found "$o1" "$d1" develop)' '$(sb found "$o1" "$d1")' want $p0"
git -C "$R" config --unset remote.origin.pushurl
# a second url and no pushurl (git remote set-url --add): the push goes to both and the fetch address is the first only, so both are asked and
# the range starts where both have develop (the second's tip, which the first's descends from), not at the first's tip
git -C "$R" remote set-url --add origin "$P"
[ "$(sb found "$o1" "$d1" develop)" = "$p0" ] && [ -z "$(sb found "$o1" "$d1")" ] \
  && ok "secret_scan_base with a second url asks both urls for the branch (the start both have), and gives the whole history without one" \
  || no "secret_scan_base with a second url: '$(sb found "$o1" "$d1" develop)' want $p0"
git -C "$R" remote set-url --delete origin "$P"
[ "$(sb found "$o1" "$d1" develop)" = "$o1" ] && [ "$(sb found "$o1" "$d1")" = "$o1" ] && [ "$(sb none '' "$d1")" = "$d1" ] \
  && [ "$(sb found "$(printf '%040d' 0)" "$d1" develop "$d1")" = "$d1" ] && [ -z "$(sb unchecked '' "$d1" develop "$d1")" ] && [ -z "$(sb absent '' "$d1")" ] \
  && ok "and without a push address of its own it is the tip origin has, else the branch before the merge (a tip not here, no origin), else the whole history (origin not asked, or no new tip)" \
  || no "secret_scan_base without pushurl"

# 7. origin without the branch (the third sign-off review, R4): the push creates develop on origin with every commit of the new develop that origin has on
# no ref, so the finish scans from what origin has (asked live: here its master), not from develop before the merge; a key on develop here, older than
# the feature, is in that range and refused. With an origin that has no ref at all the range is the whole history.
R=$T/fresh; O=$T/fresh.git; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master
git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"fresh", methodology:"gitflow", repo:{url:"https://github.com/acme/fresh", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/fresh.json"
export QARGI_PROJECT=fresh
plant "$R" develop id_fresh
feat f1
m=$(rev "$O" master); d0=$(rev "$R" develop); before=$(refs)
out=$(fin f1); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "feature finish" "$out" && grep -q "the secret scan of the commits for develop (${m:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail .*private-key id_fresh " <<<"$out" \
  && [ "$(refs)" = "$before" ] && [ "$(rev "$O" develop)" = none ] && nokey "$out" \
  && ok "feature finish to an origin without develop scans from what origin has (its master), not from develop before the merge: a key on develop here is refused" \
  || no "origin without develop: rc=$rc $out"
new=$(rev "$R" feature/f1)
[ "$(sb absent '' "$d0" develop "$new")" = "$m" ] && [ -z "$(sb absent '' "$d0" develop)" ] \
  && ok "secret_scan_base for a branch origin lacks starts at the best commit origin has on a ref, and gives the whole history without the new tip" \
  || no "secret_scan_base absent: '$(sb absent '' "$d0" develop "$new")' want $m"
git -C "$O" update-ref -d refs/heads/master
[ -z "$(sb absent '' "$d0" develop "$new")" ] && ok "and with an origin that has no ref it gives the whole history" || no "secret_scan_base empty origin: '$(sb absent '' "$d0" develop "$new")'"

# --- the release: no origin, so the ranges are master and develop before the merges to the merges
unset O
R=$T/rel; git init -q -b master "$R"; echo 0.1.0 > "$R/VERSION"
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"rel", methodology:"gitflow", repo:{url:"https://github.com/acme/rel", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/rel.json"
export QARGI_PROJECT=rel
REL="$DA release"
rstart() { local t; $REL verify "$1" >/dev/null 2>&1; t=$($REL start "$1" 2>&1 | tok); [ -n "$t" ] && $REL start "$1" --plan "$t" --approved go >/dev/null 2>&1; }
rfin() { local t; t=$($REL finish "$1" 2>&1 | tok); [ -n "$t" ] || { echo "no plan token for release finish $1"; return 1; }; $REL finish "$1" --plan "$t" --approved go 2>&1; }
rstart 0.2.0 || no "release start 0.2.0"
plant "$R" release/0.2.0 id_rel
$REL verify 0.2.0 >/dev/null 2>&1
m0=$(rev "$R" master); before=$(refs)
out=$(rfin 0.2.0); rc=$?
[ $rc = 1 ] && refused finish-secret-scan "release finish" "$out" && grep -q "the secret scan of the commits for master (${m0:0:12}\.\.[0-9a-f]\{12\}) did not pass: secret-scan fail .*private-key id_rel " <<<"$out" \
  && grep -q '^  more: .*master and develop here were not moved, and nothing was tagged or pushed' <<<"$out" \
  && [ "$(refs)" = "$before" ] && [ "$(rev "$R" refs/tags/0.2.0)" = none ] && [ ! -e "$T/s/finish-intent/rel-release-0.2.0.json" ] && nokey "$out" \
  && ok "release finish: a key on the release branch is refused (finish-secret-scan) before the tag, the intent record or any ref" || no "release key: rc=$rc $out"
git -C "$R" branch -D release/0.2.0 >/dev/null 2>&1
rstart 0.3.0 || no "release start 0.3.0"
$REL verify 0.3.0 >/dev/null 2>&1
m0=$(rev "$R" master); s0=$(rev "$R" develop)
out=$(rfin 0.3.0); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" 'refs/tags/0.3.0^{commit}')" = "$(rev "$R" master)" ] && grep -q "secret scan of the commits for master (${m0:0:12}\.\.[0-9a-f]\{12\}): secret-scan pass " <<<"$out" \
  && grep -q "secret scan of the commits for develop (${s0:0:12}\.\.[0-9a-f]\{12\}): secret-scan pass " <<<"$out" \
  && ok "release finish: a clean release scans master and develop from before the merges, passes, and is tagged and merged" || no "clean release: rc=$rc $out"

exit $fail

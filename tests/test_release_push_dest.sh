#!/usr/bin/env bash
# The push addresses of origin bound to the approval of the pushes that go to origin by its name: `release push`, the push of `release finish` and of
# `feature finish` (and the deletions of the branch on origin that follow them), and a cut that pushes (`release plan`). The plan shows the addresses a push to
# origin goes to (git remote get-url --push --all origin: remote.origin.pushurl counts), its token covers them, and origin is read again right before each push:
# a push that would go elsewhere is not made, and what the verb made here for it is undone. Every push still names origin. GitHub is a stub ($QARGI_GH), never
# reached; the repositories are temporary. Run: tests/test_release_push_dest.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; ROOT=$PWD; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s"
REL="$DA release"; F="$DA feature"; tok() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
rstart() { local p t; p=$($REL start "$@" 2>&1); t=$(tok <<<"$p"); [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }; $REL start "$@" --plan "$t" --approved go; }
cp "${DA%/bin/qargi}/tests/fixtures/release/gh" "$T/gh"
chmod +x "$T/gh"; export QARGI_GH=$T/gh
RG=$(command -v git)
# a git in front of the real one: with the file FLAG there, it points origin's push address at the other repository when the command is a merge (before it runs:
# after the gate of the verb, before its push) or an atomic push (after it ran: before the deletion of the branch on origin)
mkdir -p "$T/shim"
cat > "$T/shim/git" <<EOF
#!/usr/bin/env bash
case " \$* " in
  *" merge "*) [ ! -f "$T/flag.merge" ] || "$RG" -C "\$(cat "$T/repo")" config remote.origin.pushurl "$T/other.git"
               [ ! -f "$T/flag.bad" ] || "$RG" -C "\$(cat "$T/repo")" config remote.origin.pushurl "$T/bad-\$(printf '\\377').git"
               [ ! -f "$T/flag.fadv" ] || "$RG" -C "\$(cat "$T/repo")" push -q "$T/origin.git" refs/heads/feature/fa:refs/heads/fa-copy \
               && "$RG" -C "$T/origin.git" update-ref refs/heads/develop refs/heads/fa-copy;;
  *" push --porcelain --no-progress --atomic "*) "$RG" "\$@"; rc=\$?; [ ! -f "$T/flag.push" ] || "$RG" -C "\$(cat "$T/repo")" config remote.origin.pushurl "$T/other.git"; exit "\$rc";;
esac
exec "$RG" "\$@"
EOF
chmod +x "$T/shim/git"
has() { [ -n "$("$RG" -C "$1" rev-parse -q --verify "$2" 2>/dev/null)" ]; }   # the repository has the ref
git init -q --bare "$T/other.git"

# --- a repository with a bare origin, released through push and finish
R=$T/pd; echo "$R" > "$T/repo"; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
git clone -q --bare "$R" "$T/origin.git" && git -C "$R" remote add origin "$T/origin.git" && git -C "$R" fetch -q origin
git -C "$R" checkout -q -b parked
# a pre-push hook of the repository that wants the release branch and the tags pushed by their names, as git hands a named source to the hook (the local ref field
# of its standard input): a push of an object name there is refused. Every push of this file's release verbs goes through it
cat > "$R/.git/hooks/pre-push" <<'EOF'
#!/bin/sh
while read -r lref lsha rref rsha; do
  case $rref in refs/heads/release/*|refs/tags/*)
    case $lref in *[!0-9a-f]*) ;; *) echo "pre-push: $rref is pushed as the object $lref, not by its name" >&2; exit 1;; esac;;
  esac
done
exit 0
EOF
chmod +x "$R/.git/hooks/pre-push"
cat > "$T/pre.sh" <<EOF
#!/usr/bin/env bash
[ ! -f "$T/flag.pre" ] || "$RG" -C "$R" config remote.origin.pushurl "$T/other.git"
[ ! -f "$T/flag.adv" ] || "$RG" -C "$R" push -q origin "refs/heads/release/0.2.0~1:refs/heads/release/0.2.0"
[ ! -f "$T/flag.lock" ] || : > "\$(cat "$T/flag.lock")"
[ ! -f "$T/flag.frag" ] || "$RG" -C "$R" config remote.origin.pushurl "\$(cat "$T/flag.frag")"
EOF
jq -n --arg p "$R" --arg s "$T/pre.sh" '{schema:1, project:"pd", methodology:"gitflow", repo:{url:"https://github.com/acme/pd.git", path:$p, long_lived:["master","develop"]},
  test_command:"true", release:{preflight:["bash", $s, "{version}"]}}' > "$T/c/projects/pd.json"
export QARGI_PROJECT=pd
cd "$T" || exit 1   # the lead works outside any run directory
$REL verify 0.2.0 >/dev/null 2>&1 && rstart 0.2.0 --date 2026-01-02 >/dev/null 2>&1 || no "(setup) release 0.2.0 could not start"

# --- release push: the plan names the push addresses and its token covers them
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && grep -qxF "push addresses: '$T/origin.git' (the approval covers these; the push is refused if a push to origin goes elsewhere when it is made)" <<<"$out" \
  && ok "the plan of release push names the push addresses of origin" || no "push plan: $out"
# the account of an ssh address is part of the destination (two users on one host are two repositories), so it is kept, shown and compared; the credentials of
# an address (the password of its user part, the user part of an http address, its query string) are shown and stored redacted, never as they are
git -C "$R" config remote.origin.pushurl "ssh://alice@pd.example.invalid/x.git"
out=$($REL push 0.2.0 2>&1); ta=$(tok <<<"$out")
grep -qxF "push addresses: 'ssh://alice@pd.example.invalid/x.git' (the approval covers these; the push is refused if a push to origin goes elsewhere when it is made)" <<<"$out" \
  || no "ssh account: $out"
git -C "$R" config remote.origin.pushurl "ssh://bob@pd.example.invalid/x.git"
tb=$($REL push 0.2.0 2>&1 | tok)
[ -n "$ta" ] && [ -n "$tb" ] && [ "$ta" != "$tb" ] && ok "the account of an ssh push address is kept: another user is another destination" || no "ssh account tokens: $ta $tb"
git -C "$R" config remote.origin.pushurl "https://someone:secret-tok@pd.example.invalid/x.git?access_token=fixture-only"
out=$($REL push 0.2.0 2>&1); tc=$(tok <<<"$out")
[ -n "$tc" ] && ! grep -q "secret-tok\|fixture-only\|someone" <<<"$out" && grep -qF "'https://pd.example.invalid/x.git?REDACTED'" <<<"$out" && ! grep -q "secret-tok\|fixture-only" "$T/s/plans/$tc.json" \
  && ok "the credentials of an http push address and its query string are neither shown nor stored" || no "credentials of a push address: $out; $(grep -o 'https://[^\"]*' "$T/s/plans/$tc.json" 2>&1)"
git -C "$R" config --unset remote.origin.pushurl
git -C "$R" config remote.origin.pushurl "$T/other.git"
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -q "push-dest" <<<"$out" && ! has "$T/origin.git" refs/heads/release/0.2.0 && ! has "$T/other.git" refs/heads/release/0.2.0 \
  && ok "a push address of origin changed after the plan of release push: refused (plan-stale, push-dest), nothing pushed" || no "push, address changed after the plan: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
# two addresses that read alike once their parts that are not shown are left out (they differ after a literal # of a file:// path, which the plan does not show) are two
# destinations: the approval binds the addresses exactly as git gives them (their fingerprint), not as the plan shows them
git init -q --bare "$T/h#1.git"; git init -q --bare "$T/h#2.git"
git -C "$R" config remote.origin.pushurl "file://$T/h#1.git"
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out")
grep -qxF "push addresses: 'file://$T/h' (the approval covers these; the push is refused if a push to origin goes elsewhere when it is made)" <<<"$out" || no "(setup) the plan with a # in the push address: $out"
git -C "$R" config remote.origin.pushurl "file://$T/h#2.git"
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -q "push-dest" <<<"$out" && ! has "$T/h#1.git" refs/heads/release/0.2.0 && ! has "$T/h#2.git" refs/heads/release/0.2.0 \
  && ok "a push address that differs from the approved one only in a part the plan does not show: release push refused (plan-stale, push-dest), nothing pushed" || no "push, address differing after a #: rc=$rc $out"
git -C "$R" config remote.origin.pushurl "file://$T/h#1.git"
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out"); echo "file://$T/h#2.git" > "$T/flag.frag"
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.frag"
[ $rc = 1 ] && grep -qF "qargi: the plan covered the push of release/0.2.0 to origin at 'file://$T/h', and a push to origin goes to 'file://$T/h' (which reads as the approved addresses: an address differs from them in a part that is not shown" <<<"$out" \
  && ! has "$T/h#1.git" refs/heads/release/0.2.0 && ! has "$T/h#2.git" refs/heads/release/0.2.0 \
  && ok "and changed so right before the push: nothing pushed, and the refusal says the addresses differ in a part that is not shown" || no "push, address differing after a # before the push: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
# changed right before the push (the preflight, which runs after the gate, changes it): nothing is pushed, and the verb says where origin goes now
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out"); touch "$T/flag.pre"
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.pre"
[ $rc = 1 ] && grep -qF "qargi: the plan covered the push of release/0.2.0 to origin at '$T/origin.git', and a push to origin goes to '$T/other.git' now: nothing was pushed" <<<"$out" \
  && grep -qF "release/0.2.0 was not pushed: run qargi release push 0.2.0 again for a plan of the push to origin as it is now" <<<"$out" \
  && ! has "$T/origin.git" refs/heads/release/0.2.0 && ! has "$T/other.git" refs/heads/release/0.2.0 && ! grep -q '"verb":"release:push"' "$T/s/ref-journal.jsonl" 2>/dev/null \
  && ok "a push address of origin changed right before the push of release push: refused with the addresses, nothing pushed or journaled" || no "push, address changed before the push: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
# the journal line of the push is what the push reported: origin's branch, absent when the verb asked, is put at the commit below the head right before the push (the
# preflight does it), and the line starts there, not at the absent branch the question saw
out=$($REL push 0.2.0 2>&1); t=$(tok <<<"$out"); touch "$T/flag.adv"
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.adv"
[ $rc = 0 ] && [ "$("$RG" -C "$T/origin.git" rev-parse refs/heads/release/0.2.0)" = "$(git -C "$R" rev-parse release/0.2.0)" ] && [ "$(git -C "$R" config branch.release/0.2.0.remote)" = origin ] \
  && [ "$(git -C "$R" config branch.release/0.2.0.merge)" = refs/heads/release/0.2.0 ] \
  && ok "with origin as the plan showed it, release push pushes by the remote's name, with its upstream" || no "push: rc=$rc $out"
jq -e --arg o "$(git -C "$R" rev-parse release/0.2.0~1)" --arg n "$(git -C "$R" rev-parse release/0.2.0)" -s \
  'map(select(.verb == "release:push" and .ref == "refs/heads/release/0.2.0" and .remote == "origin")) | length == 1 and .[0].old == $o and .[0].new == $n' "$T/s/ref-journal.jsonl" >/dev/null \
  && ok "the push of release push is journaled from where the push itself found origin's branch to the head it pushed" || no "release push journal: $(grep release:push "$T/s/ref-journal.jsonl")"
# a push that moves nothing (origin has the head already) needs no journal line and warns of none
t=$($REL push 0.2.0 2>&1 | tok); out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q "not journaled" <<<"$out" && [ "$(jq -c 'select(.verb == "release:push")' "$T/s/ref-journal.jsonl" | wc -l)" = 1 ] \
  && ok "a release push that moves nothing journals nothing and does not say a run will not verify" || no "push that moves nothing: rc=$rc $out"
# git's trace on its standard error (GIT_TRACE=2) is not read as the answer of the hold of the branch: the push goes on
t=$($REL push 0.2.0 2>&1 | tok); out=$(GIT_TRACE=2 $REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q "plan-stale" <<<"$out" && grep -q "trace: built-in: git update-ref --stdin" <<<"$out" \
  && ok "a release push with git's trace on standard error holds the branch and pushes (the trace stays on standard error)" || no "push with GIT_TRACE: rc=$rc $out"
# the git update-ref that holds the branch is killed while git pushes it (SIGKILL: a git in front of the real one kills it when the push starts), so it leaves the
# branch's lock file: the run says so, naming the file and the safe step; the next run names it before anything is planned, and never removes it itself
BLK=$R/.git/refs/heads/release/0.2.0.lock; mkdir -p "$T/shimk"
cat > "$T/shimk/git" <<EOF
#!/usr/bin/env bash
case " \$* " in *" push --porcelain --no-progress --no-follow-tags -u origin "*)
  for p in /proc/[0-9]*; do case "\$(tr '\0' ' ' 2>/dev/null < "\$p/cmdline")" in *"git -C $R update-ref --stdin ") kill -9 "\${p#/proc/}";; esac; done 2>/dev/null;;
esac
exec "$RG" "\$@"
EOF
chmod +x "$T/shimk/git"
t=$($REL push 0.2.0 2>&1 | tok); out=$(PATH=$T/shimk:$PATH $REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ -e "$BLK" ] && grep -qF "qargi: warning: the hold of release/0.2.0 ended abnormally and left its lock file '$BLK' (git update-ref, process " <<<"$out" \
  && grep -qF "Stop every git command that writes to $R; then, if the lock file is still there, remove it (rm -- '$BLK')" <<<"$out" \
  && ok "a hold of the release branch whose git is killed: the run says it left the lock file, which, and how to remove it safely" || no "release push, hold killed: rc=$rc $out; lock $(ls "$BLK" 2>&1)"
out=$($REL push 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "release/0.2.0 is locked by '$BLK': a git command running in $R holds it, or one that was killed left it" <<<"$out" \
  && grep -qF "remove it (rm -- '$BLK'), and run qargi release push 0.2.0 again" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ -e "$BLK" ] \
  && ok "the next release push names the lock file the killed hold left and the safe step, before it plans anything, and leaves the file" || no "release push after a killed hold: rc=$rc $out"
rm -f "$BLK"
# the lock file appears after the plan and before the hold (the preflight, which runs after the gate, makes it): the push is refused naming it, not as a moved branch
"$RG" -C "$T/origin.git" update-ref -d refs/heads/release/0.2.0
rm -f "$T/pd.pr"  # deleting the head closed the PR, recreating the branch must not reopen it
t=$($REL push 0.2.0 2>&1 | tok); echo "$BLK" > "$T/flag.lock"
out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.lock"
[ $rc = 1 ] && grep -qF "release/0.2.0 is at $(git -C "$R" rev-parse release/0.2.0 | cut -c1-7), the head the plan showed, and is locked by '$BLK'" <<<"$out" && grep -qF "(rm -- '$BLK'), and run this again" <<<"$out" \
  && ! grep -q "plan-stale" <<<"$out" && ! has "$T/origin.git" refs/heads/release/0.2.0 \
  && ok "a lock file of the release branch taken after the plan: nothing pushed, and the refusal names the file and the safe step" || no "release push, lock taken before the hold: rc=$rc $out"
rm -f "$BLK"
t=$($REL push 0.2.0 2>&1 | tok); $REL push 0.2.0 --plan "$t" --approved go >/dev/null 2>&1 && has "$T/origin.git" refs/heads/release/0.2.0 || no "(setup) the push of release/0.2.0 again"

# --- release finish: the token covers the push addresses (none without an origin), and origin is read again right before the push
M0=$(git -C "$R" rev-parse master); OM0=$("$RG" -C "$T/origin.git" rev-parse refs/heads/master)
# a lock file of the tag (a finish killed while it held the tag leaves one) is named, with the safe step, before anything is planned or an earlier record is dropped
TLK=$R/.git/refs/tags/0.2.0.lock; : > "$TLK"
out=$($REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "0.2.0 is locked by '$TLK': a git command running in $R holds it, or one that was killed left it" <<<"$out" \
  && grep -qF "remove it (rm -- '$TLK'), and run qargi release finish 0.2.0 again" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ -e "$TLK" ] \
  && ok "a lock file of the tag is named with the safe step before release finish plans anything, and left" || no "release finish with a tag lock: rc=$rc $out"
rm -f "$TLK"
out=$($REL finish 0.2.0 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && grep -qxF "push addresses: '$T/origin.git' (the approval covers these; the push, and the deletion of origin/release/0.2.0, are refused if a push to origin goes elsewhere when they are made)" <<<"$out" \
  && ok "the plan of release finish names the push addresses of origin" || no "finish plan: $out"
git -C "$R" config remote.origin.pushurl "$T/other.git"
out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -q "push-dest" <<<"$out" && ! has "$R" refs/tags/0.2.0 && ! has "$T/origin.git" refs/tags/0.2.0 \
  && ok "a push address changed after the plan of release finish: refused (plan-stale, push-dest), nothing tagged" || no "finish, address changed after the plan: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
out=$($REL finish 0.2.0 2>&1); t=$(tok <<<"$out"); touch "$T/flag.merge"
out=$(PATH=$T/shim:$PATH $REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.merge"
[ $rc = 1 ] && grep -qF "qargi: the plan covered the push of master, develop and the tag 0.2.0 to origin at '$T/origin.git', and a push to origin goes to '$T/other.git' now: nothing was pushed" <<<"$out" \
  && grep -qF "nothing was pushed, master and develop here were not moved, and the tag 0.2.0 and the record this run made are removed" <<<"$out" \
  && ! has "$R" refs/tags/0.2.0 && [ "$(git -C "$R" rev-parse master)" = "$M0" ] && [ "$("$RG" -C "$T/origin.git" rev-parse refs/heads/master)" = "$OM0" ] && ! has "$T/origin.git" refs/tags/0.2.0 \
  && ! has "$T/other.git" refs/heads/master && [ -z "$(find "$T/s/finish-intent" -name 'pd-release-0.2.0.json' 2>/dev/null)" ] \
  && [ ! -e "$T/s/conflicts/pd-release-0.2.0-into-develop.master" ] \
  && ok "a push address changed right before the push of release finish: refused, nothing pushed, the tag, the record and the merge bookkeeping of the finish removed, master not moved" || no "finish, address changed before the push: rc=$rc $out; $(ls "$T/s/conflicts" 2>&1)"
git -C "$R" config --unset remote.origin.pushurl
# a push address that cannot be read as the approval spells it (not valid UTF-8) right before the push: the same refusal and the same cleanup, not an exit that leaves them
out=$($REL finish 0.2.0 2>&1); t=$(tok <<<"$out"); touch "$T/flag.bad"
out=$(PATH=$T/shim:$PATH $REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.bad"
[ $rc = 1 ] && grep -q "a push address of origin is not valid UTF-8" <<<"$out" && grep -qF "the tag 0.2.0 and the record this run made are removed" <<<"$out" \
  && ! has "$R" refs/tags/0.2.0 && [ "$(git -C "$R" rev-parse master)" = "$M0" ] && ! has "$T/origin.git" refs/tags/0.2.0 \
  && [ -z "$(find "$T/s/finish-intent" -name 'pd-release-0.2.0.json' 2>/dev/null)" ] && [ ! -e "$T/s/conflicts/pd-release-0.2.0-into-develop.master" ] \
  && ok "a push address that is not valid UTF-8 right before the push of release finish: refused, and the tag, the record and the merge bookkeeping removed" || no "finish, address unreadable before the push: rc=$rc $out; tag $(git -C "$R" tag -l 0.2.0); $(ls "$T/s/finish-intent" "$T/s/conflicts" 2>&1)"
git -C "$R" config --unset remote.origin.pushurl
# the deletion of the released branch on origin goes to origin by its name too: a push address changed after the push of the release leaves origin's branch
out=$($REL finish 0.2.0 2>&1); t=$(tok <<<"$out"); touch "$T/flag.push"
out=$(PATH=$T/shim:$PATH $REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.push"
[ $rc = 0 ] && has "$T/origin.git" refs/tags/0.2.0 && has "$T/origin.git" refs/heads/release/0.2.0 && ! has "$T/other.git" refs/heads/release/0.2.0 \
  && grep -qF "note: origin/release/0.2.0 is not deleted: a push to origin does not go where the plan of the finish showed" <<<"$out" \
  && ok "the release stands, and origin's release branch is not deleted when a push address changed after the push of the release" || no "finish, address changed before the deletion: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl

# --- release finish of a repository that had no origin at the plan: origin added right before the push is not pushed to
git -C "$R" remote remove origin
$REL verify 0.3.0 >/dev/null 2>&1 && rstart 0.3.0 --date 2026-01-03 --allow-empty-notes >/dev/null 2>&1 && $REL verify 0.3.0 >/dev/null 2>&1 || no "(setup) release 0.3.0"
out=$($REL finish 0.3.0 2>&1); t=$(tok <<<"$out"); M1=$(git -C "$R" rev-parse master)
grep -q "^push: no, master and develop stay local" <<<"$out" && ! grep -q "^push addresses:" <<<"$out" || no "(setup) the finish plan with no origin: $out"
mkdir -p "$T/shim2d"
cat > "$T/shim2d/git" <<EOF
#!/usr/bin/env bash
case " \$* " in *" merge "*) "$RG" -C "$R" remote get-url origin >/dev/null 2>&1 || "$RG" -C "$R" remote add origin "$T/origin.git";; esac
exec "$RG" "\$@"
EOF
chmod +x "$T/shim2d/git"
out=$(PATH=$T/shim2d:$PATH $REL finish 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "qargi: the plan covered no push of master, develop and the tag 0.3.0 (the repository had no origin remote), and origin exists now: nothing was pushed" <<<"$out" \
  && ! has "$R" refs/tags/0.3.0 && ! has "$T/origin.git" refs/tags/0.3.0 && [ "$(git -C "$R" rev-parse master)" = "$M1" ] \
  && ok "origin added after the plan of a finish with no origin: nothing pushed, nothing tagged" || no "finish, origin added: rc=$rc $out"
git -C "$R" remote remove origin 2>/dev/null

# --- a cut that pushes records the push addresses it was planned with; push and finish under it compare them
git -C "$R" remote add origin "$T/origin.git"; git -C "$R" fetch -q origin
git -C "$R" branch -D release/0.3.0 >/dev/null 2>&1
CPLAN=$($REL plan 0.3.0 --date 2026-01-03 --allow-empty-notes 2>&1); CT=$(tok <<<"$CPLAN")
grep -qF "   the push and finish steps push to origin at '$T/origin.git' (its push addresses, exactly: the approval records them, and a step is refused if a push to origin goes elsewhere when it runs)" <<<"$CPLAN" \
  || no "cut plan: $CPLAN"
out=$($REL plan 0.3.0 --date 2026-01-03 --allow-empty-notes --plan "$CT" --approved "the cut" 2>&1) || no "(setup) the approval of the cut: $out"
out=$($REL start 0.3.0 --plan "$CT" 2>&1) || no "(setup) start under the cut: $out"
CR=$T/s/release/pd-0.3.0.cut.json
for unavailable in "$T/nogh" false; do
  out=$(QARGI_GH=$unavailable $REL push 0.3.0 --plan "$CT" 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q 'cut-not-covering' <<<"$out" && grep -q 'branch-only push' <<<"$out" \
    && ! has "$T/origin.git" refs/heads/release/0.3.0 && jq -e '.done.push == null' "$CR" >/dev/null \
    && ok "the cut cannot authorize a branch-only push ($unavailable)" || no "cut downgrade: rc=$rc $out"
done
# Redirect during the second list call of apply, after preflight and the scan.
cat > "$T/redirect" <<'EOF'
#!/usr/bin/env bash
t=${QARGI_CONF%/*}
if [ "$3 $4" = "pr list" ]; then
  if [ -e "$t/listed" ]; then git -C "$t/pd" config remote.origin.pushurl "$t/other.git"; fi
  touch "$t/listed"
fi
exec "$t/gh" "$@"
EOF
chmod +x "$T/redirect"
own=$($REL push 0.3.0 | tok)
for approval in "$own" "$CT"; do
  args=(--plan "$approval")
  [ "$approval" = "$CT" ] || args+=(--approved go)
  rm -f "$T/listed"
  out=$(QARGI_GH=$T/redirect $REL push 0.3.0 "${args[@]}" 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q 'plan-stale' <<<"$out" && grep -q 'push-dest' <<<"$out" \
    && ! has "$T/origin.git" refs/heads/release/0.3.0 && ! has "$T/other.git" refs/heads/release/0.3.0 \
    && jq -se 'all(.[]; .ref != "refs/heads/release/0.3.0" or .remote != "origin")' "$T/s/ref-journal.jsonl" >/dev/null \
    && ok "a redirect during the last lookup stops push ($approval) before the journal" || no "last lookup: rc=$rc $out"
  git -C "$R" config --unset remote.origin.pushurl
done
[ "$(jq -c .push_dest "$CR")" = "$(jq -nc --arg o "$T/origin.git" '[$o]')" ] && [ "$(jq -r .push_dest_fp "$CR")" = "sha256:$(printf '%s\n' "$T/origin.git" | sha256sum | cut -c1-64)" ] \
  && ok "the cut record keeps the push addresses of origin (push_dest) and their fingerprint (push_dest_fp)" || no "cut record: $(cat "$CR")"
git -C "$R" config remote.origin.pushurl "$T/other.git"
out=$($REL push 0.3.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "cut-not-covering" <<<"$out" && grep -qF "the cut approved the push to origin at '$T/origin.git', and a push to origin goes to '$T/other.git' now" <<<"$out" && ! has "$T/origin.git" refs/heads/release/0.3.0 \
  && ok "push under the cut: a push address changed since the cut was planned refuses (cut-not-covering), nothing pushed" || no "cut push: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
jq 'del(.push_dest)' "$CR" > "$T/x.json" && mv "$T/x.json" "$CR"
out=$($REL push 0.3.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "cut-not-covering" <<<"$out" && grep -q "does not name the push addresses of origin that the approval covered (push_dest)" <<<"$out" && ! has "$T/origin.git" refs/heads/release/0.3.0 \
  && ok "a cut record without push_dest does not cover a push" || no "cut push without push_dest: rc=$rc $out"
cp "$CR" "$T/cut.keep"; jq --arg o "$T/origin.git" '.push_dest = [$o] | del(.push_dest_fp)' "$CR" > "$T/x.json" && mv "$T/x.json" "$CR"
out=$($REL push 0.3.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "cut-not-covering" <<<"$out" && grep -q "names the push addresses of origin only as its plan showed them (push_dest), not their fingerprint (push_dest_fp)" <<<"$out" && ! has "$T/origin.git" refs/heads/release/0.3.0 \
  && ok "a cut record that names the push addresses only as its plan showed them, without their fingerprint, does not cover a push" || no "cut push without push_dest_fp: rc=$rc $out"
# the check right before the push holds origin to what the cut approved, not to what this run saw first: a push address of the other repository is read when the
# step starts and right before its push, and the approved one only when the gate reads it (a git in front of the real one answers the second question with it)
jq --arg o "$T/origin.git" --slurpfile k "$T/cut.keep" '.push_dest = [$o] | .push_dest_fp = $k[0].push_dest_fp' "$CR" > "$T/x.json" && mv "$T/x.json" "$CR"
mkdir -p "$T/shim5"
cat > "$T/shim5/git" <<EOF
#!/usr/bin/env bash
case " \$* " in *" remote get-url --push --all origin "*)
  n=\$((\$(cat "$T/gurl.n" 2>/dev/null || echo 0) + 1)); echo "\$n" > "$T/gurl.n"
  if [ "\$n" = 2 ]; then echo "$T/origin.git"; exit 0; fi;;
esac
exec "$RG" "\$@"
EOF
chmod +x "$T/shim5/git"
git -C "$R" config remote.origin.pushurl "$T/other.git"; rm -f "$T/gurl.n"
out=$(PATH=$T/shim5:$PATH $REL push 0.3.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -qF "a push to origin goes to '$T/other.git' now" <<<"$out" && ! has "$T/other.git" refs/heads/release/0.3.0 && ! has "$T/origin.git" refs/heads/release/0.3.0 \
  && ok "push under the cut checks origin right before its push against the cut's approval: the approved address seen only at the gate does not let a push to another go" \
  || no "cut push, approved address seen only at the gate: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
out=$($REL push 0.3.0 --plan "$CT" 2>&1) && has "$T/origin.git" refs/heads/release/0.3.0 || no "(setup) the push of 0.3.0 under the cut: $out"
M3=$(git -C "$R" rev-parse master)
git -C "$R" config remote.origin.pushurl "$T/other.git"; rm -f "$T/gurl.n"
out=$(PATH=$T/shim5:$PATH $REL finish 0.3.0 --plan "$CT" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -qF "a push to origin goes to '$T/other.git' now" <<<"$out" && ! has "$T/other.git" refs/heads/master && ! has "$R" refs/tags/0.3.0 \
  && [ "$(git -C "$R" rev-parse master)" = "$M3" ] \
  && ok "finish under the cut checks origin right before its push against the cut's approval, too" || no "cut finish, approved address seen only at the gate: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl

# --- feature finish: the token covers the push addresses, and origin is read again right before the push of develop
git -C "$R" checkout -q parked
task() { git -C "$R" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R" worktree remove --force "$w"; task_pass "$R" "agent/$1"; }
$F start fa >/dev/null 2>&1; task ta; $F merge fa agent/ta >/dev/null 2>&1; $F verify fa >/dev/null 2>&1 || no "(setup) feature fa"
D0=$(git -C "$R" rev-parse develop); OD0=$("$RG" -C "$T/origin.git" rev-parse refs/heads/develop)
out=$($F finish --without-review fa 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && grep -qxF "push addresses: '$T/origin.git' (the plan token covers these; a push to origin is refused if it goes elsewhere when it is made)" <<<"$out" \
  && ok "the plan of feature finish names the push addresses of origin" || no "feature finish plan: $out"
git -C "$R" config remote.origin.pushurl "ssh://alice@pd.example.invalid/x.git"; ta=$($F finish --without-review fa 2>&1 | tok)
git -C "$R" config remote.origin.pushurl "ssh://bob@pd.example.invalid/x.git"; out=$($F finish --without-review fa 2>&1); tb=$(tok <<<"$out")
git -C "$R" config remote.origin.pushurl "https://someone:secret-tok@pd.example.invalid/x.git?access_token=fixture-only"; out2=$($F finish --without-review fa 2>&1); tc=$(tok <<<"$out2")
git -C "$R" config --unset remote.origin.pushurl
[ -n "$ta" ] && [ -n "$tb" ] && [ "$ta" != "$tb" ] && grep -qF "push addresses: 'ssh://bob@pd.example.invalid/x.git'" <<<"$out" \
  && [ -n "$tc" ] && ! grep -q "secret-tok\|fixture-only\|someone" <<<"$out2" && ! grep -q "secret-tok\|fixture-only" "$T/s/plans/$tc.json" \
  && ok "feature finish keeps the ssh account of a push address and neither shows nor stores its credentials" || no "feature finish push address spelling: $ta $tb $out $out2"
git -C "$R" config remote.origin.pushurl "file://$T/h#1.git"; t=$($F finish --without-review fa 2>&1 | tok)
git -C "$R" config remote.origin.pushurl "file://$T/h#2.git"; out=$($F finish --without-review fa --plan "$t" --approved go 2>&1); rc=$?
git -C "$R" config --unset remote.origin.pushurl
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -q "push-dest" <<<"$out" && [ "$(git -C "$R" rev-parse develop)" = "$D0" ] && ! has "$T/h#2.git" refs/heads/develop \
  && ok "a push address that differs from the approved one only in a part the plan does not show: feature finish refused (plan-stale, push-dest), develop not moved" || no "feature finish, address differing after a #: rc=$rc $out"
git -C "$R" config remote.origin.pushurl "$T/other.git"
out=$($F finish --without-review fa --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && grep -q "push-dest" <<<"$out" && [ "$(git -C "$R" rev-parse develop)" = "$D0" ] \
  && ok "a push address changed after the plan of feature finish: refused (plan-stale, push-dest), develop not moved" || no "feature finish, address changed after the plan: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
out=$($F finish --without-review fa 2>&1); t=$(tok <<<"$out"); touch "$T/flag.merge"
out=$(PATH=$T/shim:$PATH $F finish --without-review fa --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.merge"
[ $rc = 1 ] && grep -qF "qargi: the plan covered the push of develop to origin at '$T/origin.git', and a push to origin goes to '$T/other.git' now: nothing was pushed" <<<"$out" \
  && grep -qF "nothing was pushed and develop here was not moved: run qargi feature finish fa again for a plan of the push to origin as it is now" <<<"$out" \
  && [ "$(git -C "$R" rev-parse develop)" = "$D0" ] && [ "$("$RG" -C "$T/origin.git" rev-parse refs/heads/develop)" = "$OD0" ] && ! has "$T/other.git" refs/heads/develop \
  && [ -z "$(find "$T/s/finish-intent" -name 'pd-feature-fa.json' 2>/dev/null)" ] && has "$R" refs/heads/feature/fa \
  && ok "a push address changed right before the push of feature finish: refused, nothing pushed, develop not moved, no record of the finish" || no "feature finish, address changed before the push: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
# origin's develop moves to the feature's head after the fetch of the finish and before its push (a git in front of the real one does it at the merge, in origin
# itself, so no remote-tracking ref here follows): the journal line of the push starts where the push found it, not at the remote-tracking ref of the fetch
FH=$(git -C "$R" rev-parse feature/fa)
out=$($F finish --without-review fa 2>&1); t=$(tok <<<"$out"); touch "$T/flag.fadv"
out=$(PATH=$T/shim:$PATH $F finish --without-review fa --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/flag.fadv"
[ $rc = 0 ] && [ "$("$RG" -C "$T/origin.git" rev-parse refs/heads/develop)" = "$(git -C "$R" rev-parse develop)" ] && [ "$(git -C "$R" rev-parse develop)" != "$D0" ] \
  && ok "with origin as the plan showed it, feature finish pushes develop" || no "feature finish: rc=$rc $out"
jq -e --arg o "$FH" --arg n "$(git -C "$R" rev-parse develop)" -s \
  'map(select(.verb == "feature:finish" and .ref == "refs/heads/develop" and .remote == "origin")) | length == 1 and .[0].old == $o and .[0].new == $n' "$T/s/ref-journal.jsonl" >/dev/null \
  && ok "the push of feature finish is journaled from where the push itself found origin's develop" || no "feature finish journal: $(grep feature:finish "$T/s/ref-journal.jsonl")"

# a feature finish that pushes nothing and deletes nothing on origin (branches.push_develop false, --keep) does not read the push addresses: its token and its basis
# are what they were before the push addresses were bound, whatever origin's push address is
jq '.branches = {push_develop: false}' "$T/c/projects/pd.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/pd.json"
$F start fb >/dev/null 2>&1; task tb; $F merge fb agent/tb >/dev/null 2>&1; $F verify fb >/dev/null 2>&1 || no "(setup) feature fb"
t1=$($F finish fb --keep 2>&1 | tok); git -C "$R" config remote.origin.pushurl "$T/other.git"; t2=$($F finish fb --keep 2>&1 | tok); git -C "$R" config --unset remote.origin.pushurl
lb=$($DA plan show "$t1" --json 2>/dev/null | jq -r '[.lines[].label] | join(" ")')
[ -n "$t1" ] && [ "$t1" = "$t2" ] && [ "$lb" = "project branch head develop keep delete-merged origin-branch push proof" ] && ! $F finish fb --keep 2>&1 | grep -q '^push addresses:' \
  && ok "a local-only feature finish does not read the push addresses: the same token whatever they are, and the basis without push-dest" || no "local-only feature finish: $t1 $t2 [$lb]"
t=$($F finish --without-review fb --keep 2>&1 | tok); git -C "$R" config remote.origin.pushurl "$T/other.git"
out=$($F finish --without-review fb --keep --plan "$t" --approved go 2>&1); rc=$?; git -C "$R" config --unset remote.origin.pushurl
[ $rc = 0 ] && ! grep -q "push-dest" <<<"$out" && ok "and its apply goes on with another push address, as it pushes nothing" || no "local-only feature finish apply: rc=$rc $out"

# --- a push address that the ref journal spells as it spells the fetch address (it drops .git) is still another repository: $T/twin and $T/twin.git are two, so
# the push of feature finish to the one is not journaled as a move of the other
jq 'del(.branches)' "$T/c/projects/pd.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/pd.json"
git clone -q --bare "$T/origin.git" "$T/twin.git"; git clone -q --bare "$T/origin.git" "$T/twin"
git -C "$R" remote set-url origin "$T/twin.git"; git -C "$R" config remote.origin.pushurl "$T/twin"; git -C "$R" fetch -q origin
$F start fj >/dev/null 2>&1; task tj; $F merge fj agent/tj >/dev/null 2>&1; $F verify fj >/dev/null 2>&1 || no "(setup) feature fj"
TD0=$("$RG" -C "$T/twin.git" rev-parse refs/heads/develop)
jn0=$(jq -c 'select(.verb == "feature:finish" and .ref == "refs/heads/develop" and has("remote"))' "$T/s/ref-journal.jsonl" | wc -l)
t=$($F finish --without-review fj 2>&1 | tok); out=$($F finish --without-review fj --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$("$RG" -C "$T/twin" rev-parse refs/heads/develop)" = "$(git -C "$R" rev-parse develop)" ] && [ "$("$RG" -C "$T/twin.git" rev-parse refs/heads/develop)" = "$TD0" ] \
  && [ "$(jq -c 'select(.verb == "feature:finish" and .ref == "refs/heads/develop" and has("remote"))' "$T/s/ref-journal.jsonl" | wc -l)" = "$jn0" ] \
  && grep -q "the push of refs/heads/develop is not journaled (origin's push address is not its fetch address" <<<"$out" \
  && ok "a push address that differs from the fetch address only by .git is another repository: the push is not journaled as a move of the fetch address" || no "push address and fetch address alike in the journal: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl; git -C "$R" remote set-url origin "$T/origin.git"; git -C "$R" fetch -q origin

# --- origin with two push addresses: the push of feature finish goes to both and succeeds, and no journal line is written for it (one line names one repository),
# and it says so
jq 'del(.branches)' "$T/c/projects/pd.json" > "$T/x.json" && mv "$T/x.json" "$T/c/projects/pd.json"
git init -q --bare "$T/other2.git"
git -C "$R" config remote.origin.pushurl "$T/origin.git"; git -C "$R" config --add remote.origin.pushurl "$T/other2.git"
$F start fc >/dev/null 2>&1; task tc; $F merge fc agent/tc >/dev/null 2>&1; $F verify fc >/dev/null 2>&1 || no "(setup) feature fc"
jn0=$(jq -c 'select(.verb == "feature:finish" and .ref == "refs/heads/develop" and has("remote"))' "$T/s/ref-journal.jsonl" | wc -l)
t=$($F finish --without-review fc 2>&1 | tok); out=$($F finish --without-review fc --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$("$RG" -C "$T/other2.git" rev-parse refs/heads/develop)" = "$(git -C "$R" rev-parse develop)" ] && [ "$("$RG" -C "$T/origin.git" rev-parse refs/heads/develop)" = "$(git -C "$R" rev-parse develop)" ] \
  && [ "$(jq -c 'select(.verb == "feature:finish" and .ref == "refs/heads/develop" and has("remote"))' "$T/s/ref-journal.jsonl" | wc -l)" = "$jn0" ] \
  && grep -q "the push of refs/heads/develop is not journaled (the push went to 2 push addresses of origin, and a journal line names one repository)" <<<"$out" \
  && ok "a push to two push addresses is not journaled, and the finish says why" || no "two push addresses: rc=$rc $out"
# one of the two refuses the push of the next finish: it stops with its record; the next run finds origin's fetch address holding the merge, but the finish is not
# taken as complete until every push address holds it
git init -q --bare "$T/other3.git"; printf '#!/bin/sh\necho "this repository refuses the push" >&2\nexit 1\n' > "$T/other3.git/hooks/pre-receive"; chmod +x "$T/other3.git/hooks/pre-receive"
git -C "$R" config --unset-all remote.origin.pushurl
git -C "$R" config remote.origin.pushurl "$T/origin.git"; git -C "$R" config --add remote.origin.pushurl "$T/other3.git"
$F start fd >/dev/null 2>&1; task td; $F merge fd agent/td >/dev/null 2>&1; $F verify fd >/dev/null 2>&1 || no "(setup) feature fd"
D3=$(git -C "$R" rev-parse develop)
t=$($F finish --without-review fd 2>&1 | tok); out=$($F finish --without-review fd --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && [ -f "$T/s/finish-intent/pd-feature-fd.json" ] && [ "$("$RG" -C "$T/origin.git" rev-parse refs/heads/develop)" != "$D3" ] || no "(setup) the finish of fd stopped at the refusing address: rc=$rc $out"
out=$($F finish --without-review fd 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "is not complete at every push address of origin: the push address $T/other3.git has refs/heads/develop at nothing" <<<"$out" && ! grep -q "plan token" <<<"$out" \
  && [ "$(git -C "$R" rev-parse develop)" = "$D3" ] && [ -f "$T/s/finish-intent/pd-feature-fd.json" ] \
  && ok "a finish cut short with one push address refusing is not completed from the answer of origin's fetch address: every push address must hold the push" || no "resume with a refusing push address: rc=$rc $out"
git -C "$R" config --unset-all remote.origin.pushurl

# --- the deletion of the released branch on origin is leased to the tip the finish fetched: a commit another writer put on origin's release branch after that
# fetch (a git in front of the real one does it in origin itself right after the push of the release) is not deleted, and no deletion is journaled
R2=$T/pl; O2=$T/pl-origin.git; git init -q -b master "$R2"
echo 0.1.0 > "$R2/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a change\n' > "$R2/CHANGELOG.md"
git -C "$R2" add -A && git -C "$R2" commit -q -m one && git -C "$R2" branch develop
git clone -q --bare "$R2" "$O2" && git -C "$R2" remote add origin "$O2" && git -C "$R2" fetch -q origin && git -C "$R2" checkout -q -b parked
jq -n --arg p "$R2" '{schema:1, project:"pl", methodology:"gitflow", repo:{url:"https://github.com/acme/pl.git", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/pl.json"
export QARGI_PROJECT=pl
$REL verify 0.2.0 >/dev/null 2>&1 && rstart 0.2.0 --date 2026-01-02 >/dev/null 2>&1 || no "(setup) release 0.2.0 of pl"
t=$($REL push 0.2.0 2>&1 | tok); $REL push 0.2.0 --plan "$t" --approved go >/dev/null 2>&1 || no "(setup) the push of pl"
mkdir -p "$T/shim4"
cat > "$T/shim4/git" <<EOF
#!/usr/bin/env bash
case " \$* " in *" --atomic "*) "$RG" "\$@"; rc=\$?
  c=\$("$RG" -C "$O2" rev-parse refs/heads/release/0.2.0); n=\$("$RG" -C "$O2" commit-tree -p "\$c" -m "a later commit" "\$c^{tree}")
  "$RG" -C "$O2" update-ref refs/heads/release/0.2.0 "\$n" "\$c"; echo "\$n" > "$T/late"; exit "\$rc";;
esac
exec "$RG" "\$@"
EOF
chmod +x "$T/shim4/git"
t=$($REL finish 0.2.0 2>&1 | tok)
out=$(PATH=$T/shim4:$PATH $REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && has "$O2" refs/tags/0.2.0 && [ -s "$T/late" ] && [ "$("$RG" -C "$O2" rev-parse refs/heads/release/0.2.0)" = "$(cat "$T/late")" ] \
  && grep -q "note: could not delete origin/release/0.2.0" <<<"$out" \
  && [ "$(jq -c 'select(.project == "pl" and .ref == "refs/heads/release/0.2.0" and has("remote") and (.new | test("^0+$")))' "$T/s/ref-journal.jsonl" | wc -l)" = 0 ] \
  && ok "the deletion of origin's release branch is leased: a commit pushed there after the fetch of the finish is not deleted, and no deletion is journaled" \
  || no "leased deletion: rc=$rc $out; origin release/0.2.0 $("$RG" -C "$O2" rev-parse -q --verify refs/heads/release/0.2.0)"

cd "$ROOT" || exit 1
shellcheck -x -S warning tests/test_release_push_dest.sh lib/release.sh lib/feature.sh >/dev/null 2>&1 && ok "shellcheck clean" || no "shellcheck"
rm -rf "$T"; exit $fail

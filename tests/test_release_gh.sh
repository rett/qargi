#!/usr/bin/env bash
# `qargi release` talks to GitHub only through $QARGI_GH (a stub here), names the repository without a trailing .git, titles the
# pull request like the release, refuses to start a version whose tag exists, and leaves no temporary file behind.
# Run: tests/test_release_gh.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s TMPDIR=$T/tmp GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/tmp"
REL="$DA release"; tok() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
# rstart ARGS: release start through its plan (a token) and the approval; a refusal of the plan is printed and fails
rstart() { local p t; p=$($REL start "$@" 2>&1); t=$(tok <<<"$p"); [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }; $REL start "$@" --plan "$t" --approved go; }
cp "${DA%/bin/qargi}/tests/fixtures/release/gh" "$T/gh"
chmod +x "$T/gh"; export QARGI_GH=$T/gh
R=$T/relgh; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
git clone -q --bare "$R" "$T/origin.git" && git -C "$R" remote add origin "$T/origin.git" && git -C "$R" fetch -q origin
git -C "$R" checkout -q -b parked   # the main checkout is on neither long-lived branch
jq -n --arg p "$R" '{schema:1, project:"relgh", methodology:"gitflow", repo:{url:"https://github.com/acme/relgh.git", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/relgh.json"
export QARGI_PROJECT=relgh

# start refuses a version whose tag exists, before it asks anything else
git -C "$R" tag -a 0.9.0 -m 0.9.0 master
out=$(rstart 0.9.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the tag 0.9.0 exists already" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.9.0 >/dev/null && ok "release start refuses a version whose tag exists" || no "start with a tag: rc=$rc $out"
out=$(rstart 0.9.0 --hotfix 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the tag 0.9.0 exists already" <<<"$out" && ok "and so does a hotfix start" || no "hotfix start with a tag: rc=$rc $out"

# push and finish name the repository without .git, go through the stub, and title the pull request like the release
$REL verify 0.2.0 >/dev/null 2>&1 && rstart 0.2.0 --date 2026-01-02 >/dev/null 2>&1 && ok "a release starts" || no "start 0.2.0"
: > "$T/gh.log"
t=$($REL push 0.2.0 | tok); out=$($REL push 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && grep -q -- "pr create --base master --head release/0.2.0 --title relgh 0.2.0 " "$T/gh.log" && ok "the pull request is titled like the release: project and version" || no "push rc=$rc: $out $(cat "$T/gh.log")"
t=$($REL finish 0.2.0 | tok); out=$($REL finish 0.2.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && grep -qx -- "-R github.com/acme/relgh pr checks 1 --json name,bucket,link" "$T/gh.log" && ok "finish asks for the checks by number in the configured repository" || no "finish rc=$rc: $out $(cat "$T/gh.log")"

# a gh that is not there is looked for as $QARGI_GH, not as gh on the path: the branch is pushed, the pull request is left to you
$REL verify 0.3.0 >/dev/null 2>&1 && rstart 0.3.0 --allow-empty-notes >/dev/null 2>&1 || no "start 0.3.0"
t=$($REL push 0.3.0 | tok); out=$(QARGI_GH=$T/nogh $REL push 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && ! git -C "$T/origin.git" rev-parse -q --verify refs/heads/release/0.3.0 >/dev/null \
  && ok "losing gh after the plan requires a fresh branch-only approval" || no "lost gh: rc=$rc $out"
t=$(QARGI_GH=$T/nogh $REL push 0.3.0 | tok); out=$(QARGI_GH=$T/nogh $REL push 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "pushed release/0.3.0, but gh is not installed" <<<"$out" && git -C "$T/origin.git" rev-parse -q --verify refs/heads/release/0.3.0 >/dev/null && ok "push without the stub's gh pushes and says gh is missing" || no "push without gh: rc=$rc $out"
t=$(QARGI_GH=$T/nogh $REL finish 0.3.0 | tok); out=$(QARGI_GH=$T/nogh $REL finish 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "gh is needed to read the pull request's checks" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/tags/0.3.0 >/dev/null && ok "finish without gh refuses and tags nothing" || no "finish without gh: rc=$rc $out"

# a caller that is itself approved (QARGI_NESTED) has not approved this plan: start and push still need the token
$REL verify 0.4.0 >/dev/null 2>&1
out=$(QARGI_NESTED=1 $REL start 0.4.0 --allow-empty-notes --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.4.0 >/dev/null && ok "release start applies with no token even when QARGI_NESTED is set: refused, nothing created" || no "nested start, no token: rc=$rc $out"
out=$(QARGI_NESTED=1 $REL start 0.4.0 --allow-empty-notes --plan 000000000000 --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && ! git -C "$R" rev-parse -q --verify refs/heads/release/0.4.0 >/dev/null && ok "and a wrong token is refused under QARGI_NESTED too" || no "nested start, wrong token: rc=$rc $out"
t=$($REL start 0.4.0 --allow-empty-notes | tok); out=$(QARGI_NESTED=1 $REL start 0.4.0 --allow-empty-notes --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && git -C "$R" rev-parse -q --verify refs/heads/release/0.4.0 >/dev/null && ok "the right token still applies under QARGI_NESTED" || no "nested start, right token: rc=$rc $out"
out=$(QARGI_NESTED=1 $REL push 0.4.0 --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && ! git -C "$T/origin.git" rev-parse -q --verify refs/heads/release/0.4.0 >/dev/null && ok "release push with no token under QARGI_NESTED is refused, nothing pushed" || no "nested push, no token: rc=$rc $out"
# publish leaves no notes file behind: on a plan, after a refused token, after a refusal before the plan
git -C "$R" tag -a 0.8.0 -m x master
$REL publish 0.2.0 >/dev/null 2>&1; $REL publish 0.8.0 >/dev/null 2>&1; $REL publish 0.2.0 --plan 000000000000 --approved go >/dev/null 2>&1
[ -z "$(find "$T/s" "$T/tmp" -name '.release-notes.*' 2>/dev/null)" ] && ok "release publish removes its notes file whatever way it ends" || no "a notes file is left: $(find "$T/s" "$T/tmp" -name '.release-notes.*')"
# --- release sign: the list of the release files (relgh-0.2.0.SHA256SUMS) is signed by the key tool on the person's terminal, from the tag only, through
# lib/owner_sig.py sign(), which takes ssh-keygen from a fixed system path, never from PATH. The key tool here is the stand-in of tests/owner_sig_harness.py (it records each `-Y sign` and signs with an unencrypted
# copy of a software ed25519 test key), listed for qargi-release-file/1 in an owner signers file below a scratch root. A python3 first on PATH runs
# release_sign.py sign-list through a driver that calls its main() with the harness's sign context (a terminal, this checkout as the installed code)
# and the scratch trust root, by function argument: no variable of qargi relocates anything. The driver makes the stand-in fail while $T/keytool.fail exists.
# The run is under a pseudo-terminal (tests/pty_run.py), because the verb refuses a stdin that is no terminal; nothing is ever typed to it.
ROOT=$PWD; PYREAL=$(command -v python3); mkdir -p "$T/fakebin" "$T/standin" "$R/dist"
"$PYREAL" -I - "$ROOT" "$T" <<'PY' || no "(setup) the owner's test key and signers file"
import os, sys
sys.path[:0] = [os.path.join(sys.argv[1], "lib"), os.path.join(sys.argv[1], "tests")]
import owner_sig_harness as H
T = sys.argv[2]
k = os.path.join(T, "keys")
os.makedirs(k, mode=0o700)
priv, pub = H.software_key(k)
H.decrypted_copy(priv, os.path.join(k, "owner.plain"))
H.signers(os.path.join(T, "root"), ['owner@test.invalid namespaces="qargi-release-file/1" ' + pub])
PY
cat > "$T/driver.py" <<PY
import os, sys
T, TOOL = $(printf '%s' "$T" | jq -Rr '@json'), $(printf '%s' "$ROOT" | jq -Rr '@json')
sys.path[:0] = [os.path.join(TOOL, "lib"), os.path.join(TOOL, "tests")]
import owner_sig_harness as H
import release_sign
standin = H.StandIn(os.path.join(T, "standin"))
if os.path.exists(os.path.join(T, "keytool.fail")):
    standin.fail(1)
else:
    standin.twin(os.path.join(T, "keys", "owner.plain"))
ctx = H.context(keygen=standin.path, out=sys.stderr)
trust = {"root": os.path.join(T, "root"), "home": os.path.join(T, "root", "qargi-home"), "root_uid": os.geteuid()}
sys.exit(release_sign.main(sys.argv[3:], trust=trust, sign_context=ctx))
PY
cat > "$T/fakebin/python3" <<P
#!/bin/sh
if [ "\$1" = -I ] && [ "\${2##*/}" = release_sign.py ] && [ "\${3:-}" = sign-list ]; then exec "$PYREAL" -I "$T/driver.py" "\$@"; fi
exec "$PYREAL" "\$@"
P
chmod +x "$T/fakebin/python3"; export PATH=$T/fakebin:$PATH
KREC=$T/standin/standin-record.json; asked() { [ -e "$KREC" ]; }   # the stand-in's record of its last `-Y sign`: the key tool was asked to sign
echo "binary" > "$R/dist/a.tar.gz"; LIST=$R/relgh-0.2.0.SHA256SUMS
SIGN=$DA' release sign 0.2.0'
PTYRUN=$PWD/tests/pty_run.py; pty() { python3 "$PTYRUN" "$@"; }
cd "$T" || exit 1   # the lead works outside any run directory (a checkout inside one is taken for a member run, where sign refuses)
out=$($REL sign 0.2.0 2>&1 </dev/null); rc=$?
[ $rc = 2 ] && grep -q "signing is not enabled for this project (set release.sign in the project answers)" <<<"$out" && ok "sign exits 2 for a project with no release.sign: signing is opt-in" || no "sign without answers: rc=$rc $out"
out=$(pty $SIGN 2>&1); rc=$?
[ $rc = 2 ] && grep -q "signing is not enabled for this project" <<<"$out" && ! asked && ok "and on a terminal too, without reaching ssh-keygen" || no "sign without answers on a tty: rc=$rc $out"
setans() { jq "$1" "$T/c/projects/relgh.json" > "$T/ans.tmp" && mv "$T/ans.tmp" "$T/c/projects/relgh.json"; }   # the answers of the fixture are not a whole project: edit the file
# verify_command: a list of words (the second argument has a space, which a command line would split), run in the repository, where the signature is
setans ".owner={principal:\"owner@test.invalid\", application:\"ssh:relgh-owner\"} | .release.assets=[\"dist/a.tar.gz\"] | .release.sign={key:\"$T/keys/owner\", verify_command:[\"sh\",\"-c\",\"test -s relgh-0.2.0.SHA256SUMS.sig && echo \\\"verified: \$1\\\"\",\"verify\",\"two words\"]}" \
  && ok "release.sign is stored as an answer" || no "set release.sign"
git -C "$R" checkout -q parked
out=$(pty $SIGN 2>&1); rc=$?
[ $rc = 1 ] && grep -q "not the tag 0.2.0" <<<"$out" && ok "sign is refused off the tag (a parked branch)" || no "sign off tag: rc=$rc $out"
git -C "$R" checkout -q develop
out=$(pty $SIGN 2>&1); rc=$?
[ $rc = 1 ] && grep -q "not the tag 0.2.0" <<<"$out" && ok "sign is refused on develop" || no "sign on develop: rc=$rc $out"
git -C "$R" checkout -q -b other 0.2.0
out=$(pty $SIGN 2>&1); rc=$?
[ $rc = 1 ] && grep -q "is on branch other" <<<"$out" && ok "sign is refused on another branch even at the tag's commit" || no "sign on other: rc=$rc $out"
git -C "$R" checkout -q --detach 0.2.0
out=$($SIGN 2>&1 </dev/null); rc=$?
[ $rc = 1 ] && grep -q "needs a terminal on stdin" <<<"$out" && ok "sign is refused when stdin is no terminal" || no "sign no tty: rc=$rc $out"
out=$(QARGI_NESTED=1 pty $SIGN 2>&1); rc=$?
[ $rc = 2 ] && grep -q "not available in a member run or a nested call" <<<"$out" && ok "sign is refused when QARGI_NESTED is set" || no "sign nested: rc=$rc $out"
mkdir -p "$T/run/clone"; : > "$T/run/ability"; : > "$T/run/refs.before"
out=$(cd "$T/run/clone" && pty $SIGN 2>&1); rc=$?
[ $rc = 2 ] && grep -q "not available in a member run" <<<"$out" && ok "sign is refused in a member run" || no "sign member: rc=$rc $out"
echo "x" >> "$R/VERSION"
out=$(pty $SIGN 2>&1); rc=$?
git -C "$R" checkout -q -- VERSION
[ $rc = 1 ] && grep -q "tracked files of .* are modified" <<<"$out" && ok "sign is refused when a tracked file is modified" || no "sign dirty: rc=$rc $out"
mv "$R/dist/a.tar.gz" "$T/a.away"
out=$(pty $SIGN 2>&1); rc=$?
mv "$T/a.away" "$R/dist/a.tar.gz"
[ $rc = 1 ] && grep -q "the list of the release files cannot be made in .*dist/a.tar.gz: not a file (build it first)" <<<"$out" && ok "sign is refused when a file of release.assets is not built" || no "sign missing file: rc=$rc $out"
! asked && ok "none of those refusals reached ssh-keygen" || no "ssh-keygen ran: $(cat "$KREC")"
out=$(SSH_AUTH_SOCK=/nowhere SSH_ASKPASS=/bin/false pty $SIGN 2>&1); rc=$?
rec=$T/s/release/relgh-0.2.0.sign.json
# the key tool's arguments are -Y sign -f KEY -n qargi-release-file/1 FILE, KEY and FILE private copies of the owner's key file and of the list written
# beside the files; its stdin is the terminal and its environment has no agent or askpass
[ $rc = 0 ] && "$PYREAL" -I - "$KREC" "$T/keys/owner" "$LIST" <<'PY' && ok "sign runs ssh-keygen -Y sign -f KEY -n qargi-release-file/1 LIST on the terminal, with no agent or askpass" || no "sign: rc=$rc $out | $(cat "$KREC" 2>&1)"
import json, sys
r = json.load(open(sys.argv[1]))
a = r["argv"]
key, payload = (open(p, "rb").read().decode("latin-1") for p in sys.argv[2:4])
sys.exit(not (len(a) == 7 and a[:3] == ["-Y", "sign", "-f"] and a[4:6] == ["-n", "qargi-release-file/1"] and r["key"] == key and r["payload"] == payload
              and r["stdin_tty"] is True and not any(k.startswith("SSH_") for k in r["env"])))
PY
grep -q "^  | verified: two words\$" <<<"$out" && [ -f "$LIST.sig" ] && ok "verify_command ran in the repository as an argv" || no "verify did not run: $out $(ls "$R" "$R/dist")"
# the list: its six header lines exactly (the tag object, its commit), then the file of release.assets by name and sha256; sha256sum -c passes on it
TOID=$(git -C "$R" rev-parse refs/tags/0.2.0); TCID=$(git -C "$R" rev-parse "0.2.0^{commit}")
[ "$(head -n 5 "$LIST")" = "$(printf '# qargi-release-files/1\n# project relgh\n# version 0.2.0\n# tag %s\n# commit %s' "$TOID" "$TCID")" ] && grep -Eq '^# created [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z$' "$LIST" \
  && [ "$(tail -n +7 "$LIST")" = "$(cd "$R/dist" && sha256sum a.tar.gz)" ] && (cd "$R" && cp "$LIST" dist/check.sums && cd dist && sha256sum -c --quiet check.sums && rm -f check.sums) \
  && grep -q "the list names 1 file(s), each by its name and sha256:" <<<"$out" && ok "the list names the tag object, its commit and every file of release.assets, it is shown before the key is asked, and sha256sum -c passes on it" || no "list: $(cat "$LIST")"
[ "$(jq -r '.result' "$rec")" = ok ] && [ "$(jq -r '.commit' "$rec")" = "$TCID" ] && [ "$(jq -r '.tag_oid' "$rec")" = "$TOID" ] && [ "$(jq -r '.origin' "$rec")" = key ] \
  && [ "$(jq -r '.files["relgh-0.2.0.SHA256SUMS"].sha256' "$rec")" = "$(sha256sum < "$LIST" | cut -d' ' -f1)" ] && [ "$(jq -r '.listed["a.tar.gz"]' "$rec")" = "$(sha256sum < "$R/dist/a.tar.gz" | cut -d' ' -f1)" ] \
  && [ "$(stat -c %a "$rec")" = 600 ] && ok "the result is recorded under the state: tag object, commit, the list's hashes and what it lists, ok" || no "record: $(cat "$rec" 2>/dev/null)"
grep -q '"verb":"release:sign"' "$T/s/audit.log" && grep -q 'relgh 0.2.0 ok' "$T/s/audit.log" && ok "the signing is audited" || no "audit: $(tail -2 "$T/s/audit.log")"
rm -f "$KREC"
setans '.release.sign.verify_command=["false"]'
out=$(pty $SIGN 2>&1); rc=$?
[ $rc = 1 ] && grep -q "verify_command exited 1" <<<"$out" && [ "$(jq -r '.result' "$rec")" = verify-failed ] && ok "a failing verify_command is recorded as verify-failed and exits 1" || no "verify fail: rc=$rc $out $(cat "$rec")"
: > "$T/keytool.fail"; rm -f "$KREC"
out=$(pty $SIGN 2>&1); rc=$?
rm -f "$T/keytool.fail"
[ $rc = 1 ] && asked && grep -q "the owner signature is refused \[sign-failed\]: ssh-keygen -Y sign exited 1" <<<"$out" && grep -q "signing failed: nothing is recorded as signed" <<<"$out" \
  && [ "$(jq -r '.result' "$rec")" = sign-failed ] && [ ! -e "$LIST.sig" ] && ok "a failed ssh-keygen is recorded as sign-failed and leaves no stale signature" || no "sign fail: rc=$rc $out $(cat "$rec")"
git -C "$R" checkout -q parked
rm -rf "$T"
exit $fail

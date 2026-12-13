#!/usr/bin/env bash
# `qargi release status|verify` flag a tag with no GitHub release and a tagged commit without the release workflow, and
# `qargi release publish TAG` creates the GitHub release behind a plan token. gh is a stub (QARGI_GH); GitHub is never contacted.
# Run: tests/test_release_publish.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects"
REL="$DA release"
# the stub: logs its arguments; answers `release view` by the mode in $T/mode and copies the notes file of `release create`
cat > "$T/gh" <<G
#!/usr/bin/env bash
echo "\$*" >> "$T/gh.log"
case "\$*" in
  *"release view"*)
    case \$(cat "$T/mode") in
      found) echo "title: x"; exit 0;;
      missing) echo "release not found" >&2; exit 1;;
      unauth) echo "To get started with GitHub CLI, please run:  gh auth login" >&2; exit 4;;
    esac;;
  *"release create"*)
    : > "$T/upload.sha"
    while [ \$# -gt 0 ]; do case "\$1" in --notes-file) cp "\$2" "$T/notes.copy"; shift;; */.release-upload.*/*) (cd "\${1%/*}" && sha256sum "\${1##*/}") >> "$T/upload.sha";; esac; shift; done
    echo "https://github.com/acme/relpub/releases/tag/0.1.0"; exit 0;;
esac
G
chmod +x "$T/gh"; export QARGI_GH=$T/gh
mode() { echo "$1" > "$T/mode"; : > "$T/gh.log"; }
# a repository: 0.1.0 is tagged on a commit without the workflow; develop later gains it; 0.3.0's changelog section is empty
R=$T/relpub; git init -q -b master "$R"; echo 0.1.0 > "$R/VERSION"
printf '# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2026-01-01\n\n### Added\n- first thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" tag -a 0.1.0 -m 0.1.0 && git -C "$R" branch develop
git -C "$R" checkout -q develop && mkdir -p "$R/.github/workflows" && echo "name: release" > "$R/.github/workflows/release.yml"
printf '# Changelog\n\n## [0.3.0] - 2026-02-01\n\n## [0.1.0] - 2026-01-01\n- first thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m two && git -C "$R" tag -a 0.3.0 -m 0.3.0 && git -C "$R" tag -a 0.2.0 -m 0.2.0
git -C "$R" checkout -q master
git init -q --bare "$T/origin.git"; git -C "$R" remote add origin "$T/origin.git"
jq -n --arg p "$R" '{schema:1, project:"relpub", methodology:"gitflow", repo:{url:"https://github.com/acme/relpub", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/relpub.json"
export QARGI_PROJECT=relpub

# --- status and verify: the two warnings
mode missing; out=$($REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^warning: tag 0.1.0 has no GitHub release" <<<"$out" && ok "status warns about a tag without a GitHub release" || no "status missing: rc=$rc $out"
grep -q "^warning: tag 0.1.0 .* lacks .github/workflows/release.yml" <<<"$out" && ok "status warns about a tagged commit without the release workflow" || no "status workflow: $out"
grep -qx -- "-R acme/relpub release view 0.1.0" "$T/gh.log" && [ "$(wc -l < "$T/gh.log")" = 1 ] && ok "the only gh call is the read-only release view" || no "gh log: $(cat "$T/gh.log")"
mode found; out=$($REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q "no GitHub release" <<<"$out" && grep -q "lacks .github/workflows/release.yml" <<<"$out" && ok "a tag with its release is not flagged (the workflow warning stays)" || no "status found: rc=$rc $out"
mode unauth; out=$($REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^note: gh is not authenticated" <<<"$out" && ! grep -q "has no GitHub release" <<<"$out" && ok "an unauthenticated gh is a note, not a failure" || no "status unauth: rc=$rc $out"
mode missing; out=$(QARGI_GH=$T/nogh $REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^note: gh is not installed" <<<"$out" && ok "a missing gh is a note, not a failure" || no "status no gh: rc=$rc $out"
mode missing; out=$($REL status 0.2.0 2>&1); rc=$?
! grep -q "lacks .github/workflows" <<<"$out" && grep -q "^warning: tag 0.2.0 has no GitHub release" <<<"$out" && ok "a tagged commit that has the workflow is not flagged for it" || no "status 0.2.0: rc=$rc $out"
mode missing; out=$($REL status 0.9.0 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q "warning:\|note:" <<<"$out" && [ ! -s "$T/gh.log" ] && ok "without a tag nothing is checked and GitHub is not asked" || no "status no tag: rc=$rc $out"
mode missing; out=$($REL verify 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^full suite: pass" <<<"$out" && grep -q "^warning: tag 0.1.0 has no GitHub release" <<<"$out" && grep -q "lacks .github/workflows/release.yml" <<<"$out" && ok "verify reports both warnings and keeps its exit status" || no "verify: rc=$rc $out"
R2=$T/norigin; git init -q -b master "$R2"; echo 0.1.0 > "$R2/VERSION"; git -C "$R2" add -A && git -C "$R2" commit -q -m one && git -C "$R2" tag -a 0.1.0 -m 0.1.0 && git -C "$R2" branch develop
jq -n --arg p "$R2" '{schema:1, project:"norigin", methodology:"gitflow", repo:{url:"https://github.com/acme/norigin", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/norigin.json"
mode missing; out=$(QARGI_PROJECT=norigin $REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && [ ! -s "$T/gh.log" ] && ok "a repository without origin is not asked about GitHub" || no "no origin: rc=$rc $out $(cat "$T/gh.log")"

# --- publish
mode missing; out=$($REL publish 0.1.0 2>&1); rc=$?; t=$(tok <<<"$out")
c=$(git -C "$R" rev-parse --short "0.1.0^{commit}")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "$c" <<<"$out" && grep -q -- "- first thing" <<<"$out" && grep -q 'release create 0.1.0 --verify-tag --title "relpub 0.1.0" --notes-file' <<<"$out" && ok "the plan shows the tag, its commit, the notes and the command" || no "plan: rc=$rc $out"
! grep -q "release create" "$T/gh.log" && ok "planning creates nothing" || no "plan created: $(cat "$T/gh.log")"
$REL publish 0.1.0 --plan 000000000000 --approved go >/dev/null 2>&1 && no "a wrong token was accepted" || { ! grep -q "release create" "$T/gh.log" && ok "a wrong plan token refuses" || no "wrong token created"; }
$REL publish 0.1.0 --plan "$t" --approved "go ahead" > "$T/o" 2>&1; rc=$?
grep -q "release create 0.1.0 --verify-tag --title relpub 0.1.0 --notes-file" "$T/gh.log" && [ "$(cat "$T/notes.copy")" = "$(printf '### Added\n- first thing')" ] && [ $rc = 0 ] && grep -q "releases/tag/0.1.0" "$T/o" && ok "applied: gh release create runs with the changelog section as notes" || no "apply: rc=$rc $(cat "$T/o") $(cat "$T/gh.log")"
grep -q '"verb":"release:publish"' "$T/s/audit.log" && grep -q '"approved":"go ahead"' "$T/s/audit.log" && ok "the apply is audited" || no "audit: $(cat "$T/s/audit.log" 2>/dev/null)"
mode found; out=$($REL publish 0.1.0 2>&1) && no "published over an existing release" || { grep -q "already has a GitHub release" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "refuses when the release exists" || no "exists: $out"; }
mode missing; out=$($REL publish 0.9.0 2>&1) && no "published a missing tag" || { grep -q "no tag 0.9.0" <<<"$out" && ok "refuses when the tag is missing" || no "no tag: $out"; }
out=$($REL publish 0.3.0 2>&1) && no "published an empty section" || { grep -q "no changelog section for 0.3.0" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "refuses when the changelog section is empty" || no "empty: $out"; }
out=$(QARGI_GH=$T/nogh $REL publish 0.1.0 2>&1); t2=$(tok <<<"$out")
grep -q "^note: gh is not installed" <<<"$out" && [ -n "$t2" ] && ok "the plan is shown without gh, with a note" || no "plan no gh: $out"
QARGI_GH=$T/nogh $REL publish 0.1.0 --plan "$t2" --approved go >/dev/null 2>&1 && no "applied without gh" || ok "applying without gh refuses"
mode unauth; out=$($REL publish 0.1.0 --plan "$t" --approved go 2>&1) && no "applied unauthenticated" || ok "applying with an unauthenticated gh refuses"

# --- publish: the notes follow the answer release.changelog.released (a project that does not use Keep a Changelog headings)
R3=$T/reltpl; git init -q -b master "$R3"
printf '# Changes\n\n## v0.4.0 (2026-02-02)\n\n- the templated thing\n\n## v0.3.0 (2026-01-02)\n- older\n' > "$R3/CHANGELOG.md"
git -C "$R3" add -A && git -C "$R3" commit -q -m one && git -C "$R3" tag -a 0.4.0 -m 0.4.0 && git -C "$R3" tag -a 0.3.0 -m 0.3.0 && git -C "$R3" branch develop
jq -n --arg p "$R3" '{schema:1, project:"reltpl", methodology:"gitflow", repo:{url:"https://github.com/acme/reltpl", path:$p, long_lived:["master","develop"]}, test_command:"true", release:{changelog:{released:"## v{version} ({date})"}}}' > "$T/c/projects/reltpl.json"
mode missing; out=$(QARGI_PROJECT=reltpl $REL publish 0.4.0 2>&1)
grep -q -- "- the templated thing" <<<"$out" && ! grep -q -- "- older" <<<"$out" && ok "the notes are the section whose heading follows release.changelog.released" || no "templated notes: $out"
out=$(QARGI_PROJECT=reltpl $REL publish 0.5.0 2>&1) && no "published a version with no tag" || ok "a version the templated changelog lacks is not published"

# --- publish: assets in the same create call, a notes file, and the signature gate
ROOT=$PWD; cd "$T" || exit 1   # the lead works outside any run directory (inside one, release sign is refused as a member's)
mkdir -p "$R/dist" "$T/fakebin"
echo "binary" > "$R/dist/a.tar.gz"; echo "other" > "$R/dist/b.zip"; printf 'Notes of 0.1.0.\n\n- the file notes\n' > "$R/dist/NOTES-0.1.0.md"; : > "$R/dist/EMPTY.md"
echo "abc  a.tar.gz" > "$R/dist/SHA256SUMS"
setans() { jq "$1" "$T/c/projects/relpub.json" > "$T/ans.tmp" && mv "$T/ans.tmp" "$T/c/projects/relpub.json"; }   # the fixture's answers are not a whole project
creates() { grep -c "release create" "$T/gh.log"; }
mode missing
out=$($REL publish 0.1.0 --asset dist/a.tar.gz 2>&1); t=$(tok <<<"$out")
sum=$(sha256sum < "$R/dist/a.tar.gz" | cut -d' ' -f1)
grep -q "^assets (1), attached by the same gh release create from a private snapshot of them" <<<"$out" && grep -q "| $sum  dist/a.tar.gz" <<<"$out" && grep -q "^run: .*--notes-file NOTES [^ ]*/\.release-upload\.[^/ ]*/a.tar.gz\$" <<<"$out" && ok "the plan lists the asset with its hash and the command that attaches its snapshot copy" || no "asset plan: $out"
$REL publish 0.1.0 --asset dist/a.tar.gz --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(creates)" = 1 ] && grep -Eq "release create 0.1.0 --verify-tag --title relpub 0.1.0 --notes-file [^ ]+ [^ ]*/\.release-upload\.[^/ ]*/a.tar.gz\$" "$T/gh.log" && [ "$(cat "$T/upload.sha")" = "$sum  a.tar.gz" ] \
  && [ -z "$(find "$T/s" -name '.release-upload.*')" ] && ok "the snapshot copy of the asset, the bytes the plan hashed, is attached in the one gh release create call, and the snapshot is removed" || no "asset apply: rc=$rc $(cat "$T/o") $(cat "$T/gh.log")"
mode missing
out=$($REL publish 0.1.0 --asset dist/a.tar.gz 2>&1); t=$(tok <<<"$out"); echo "changed" >> "$R/dist/a.tar.gz"
$REL publish 0.1.0 --asset dist/a.tar.gz --plan "$t" --approved go >/dev/null 2>&1 && no "applied a plan whose asset changed" || { [ "$(creates)" = 0 ] && ok "an asset that changed since the plan refuses the token" || no "changed asset created"; }
for bad in ../x.zip /etc/passwd dist/missing.bin dist; do
  out=$($REL publish 0.1.0 --asset "$bad" 2>&1) && no "accepted the asset $bad" || { ! grep -q "plan token" <<<"$out" && ok "the asset $bad is refused" || no "asset $bad: $out"; }
done
setans '.release.assets=["dist/b.zip"]'
out=$($REL publish 0.1.0 --asset dist/b.zip --asset dist/a.tar.gz 2>&1); t=$(tok <<<"$out")
grep -q "^assets (2)," <<<"$out" && ok "release.assets and --asset are joined, a file named twice once" || no "assets join: $out"
out=$($REL status 0.1.0 --asset dist/a.tar.gz 2>&1) && no "status took --asset" || { grep -q "belong to release publish" <<<"$out" && ok "--asset belongs to publish only" || no "status --asset: $out"; }
setans 'del(.release.assets)'
mode missing
out=$($REL publish 0.1.0 --notes-file dist/NOTES-0.1.0.md 2>&1); t=$(tok <<<"$out")
grep -q "^notes (the file dist/NOTES-0.1.0.md):" <<<"$out" && grep -q -- "- the file notes" <<<"$out" && ! grep -q "first thing" <<<"$out" && ok "--notes-file replaces the changelog section in the plan" || no "notes plan: $out"
$REL publish 0.1.0 --notes-file dist/NOTES-0.1.0.md --plan "$t" --approved go >/dev/null 2>&1
[ "$(cat "$T/notes.copy")" = "$(cat "$R/dist/NOTES-0.1.0.md")" ] && ok "gh release create gets the notes file's text" || no "notes copy: $(cat "$T/notes.copy")"
setans '.release.notes_file="dist/NOTES-{version}.md"'
mode missing; rm -f "$T/notes.copy"
out=$($REL publish 0.1.0 2>&1); t=$(tok <<<"$out"); $REL publish 0.1.0 --plan "$t" --approved go >/dev/null 2>&1
grep -q "^notes (the file dist/NOTES-0.1.0.md):" <<<"$out" && [ "$(cat "$T/notes.copy")" = "$(cat "$R/dist/NOTES-0.1.0.md")" ] && ok "release.notes_file with {version} is the notes without --notes-file" || no "answer notes: $out"
out=$($REL publish 0.1.0 --notes-file dist/EMPTY.md 2>&1) && no "an empty notes file was accepted" || { grep -q "notes file dist/EMPTY.md is empty" <<<"$out" && ok "an empty notes file is refused" || no "empty notes: $out"; }
out=$($REL publish 0.1.0 --notes-file /etc/passwd 2>&1) && no "a notes file outside the repository was accepted" || ok "a notes file outside the repository is refused"
setans 'del(.release.notes_file)'
# signing is opt-in: with no release.sign (the default) status has no signing line and publish waits for nothing
mode missing; out=$($REL status 0.1.0 2>&1)
! grep -qi "signature\|signing\|awaiting" <<<"$out" && ok "without release.sign, status has no signing line" || no "status without sign: $out"
out=$($REL publish 0.1.0 --asset dist/b.zip 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && ! grep -qi "signature\|awaiting" <<<"$out" && ok "without release.sign, the publish plan has no signature line and no gate" || no "plan without sign: $out"
$REL publish 0.1.0 --asset dist/b.zip --plan "$t" --approved go >/dev/null 2>&1 && [ "$(creates)" = 1 ] && ok "without release.sign, publish applies with no signature" || no "apply without sign: $(cat "$T/gh.log")"
mode missing
# the signature gate. release sign signs through lib/owner_sig.py sign() with the owner's key: here a software ed25519 test key (passphrase-encrypted;
# the stand-in key tool of tests/owner_sig_harness.py signs with an unencrypted copy), listed for qargi-release-file/1 in an owner signers file below a
# scratch root. A python3 first on PATH runs release_sign.py sign-files and check (the owner's signature of each file verified again by status and
# publish) through a driver that calls its main() with the harness's sign context (a terminal, this checkout as the installed code) and the scratch
# trust root, by function argument: no variable of qargi relocates anything.
PYREAL=$(command -v python3); mkdir -p "$T/standin"
"$PYREAL" -I - "$ROOT" "$T" <<'PY' || no "(setup) the owner's test key and signers file"
import os, sys
sys.path[:0] = [os.path.join(sys.argv[1], "lib"), os.path.join(sys.argv[1], "tests")]
import owner_sig_harness as H
T = sys.argv[2]
k = os.path.join(T, "keys")
os.makedirs(k, mode=0o700)
priv, pub = H.software_key(k)
H.decrypted_copy(priv, os.path.join(k, "owner.plain"))
stranger, _ = H.software_key(k, name="stranger")
H.decrypted_copy(stranger, os.path.join(k, "stranger.plain"))
H.signers(os.path.join(T, "root"), ['owner@test.invalid namespaces="qargi-release-file/1" ' + pub])
PY
cat > "$T/driver.py" <<PY
import os, sys
T, TOOL = $(printf '%s' "$T" | jq -Rr '@json'), $(printf '%s' "$ROOT" | jq -Rr '@json')
sys.path[:0] = [os.path.join(TOOL, "lib"), os.path.join(TOOL, "tests")]
import owner_sig_harness as H
import release_sign
standin = H.StandIn(os.path.join(T, "standin"))
standin.twin(os.path.join(T, "keys", "owner.plain"))
ctx = H.context(keygen=standin.path, out=sys.stderr)
trust = {"root": os.path.join(T, "root"), "home": os.path.join(T, "root", "qargi-home"), "root_uid": os.geteuid()}
sys.exit(release_sign.main(sys.argv[3:], trust=trust, sign_context=ctx))
PY
cat > "$T/fakebin/python3" <<P
#!/bin/sh
if [ "\$1" = -I ] && [ "\${2##*/}" = release_sign.py ] && { [ "\${3:-}" = sign-files ] || [ "\${3:-}" = check ]; }; then exec "$PYREAL" -I "$T/driver.py" "\$@"; fi
exec "$PYREAL" "\$@"
P
chmod +x "$T/fakebin/python3"; PATH=$T/fakebin:$PATH
setans ".owner={principal:\"owner@test.invalid\", application:\"ssh:relpub-owner\"} | .release.sign={key:\"$T/keys/owner\", files:[\"dist/SHA256SUMS\"], verify_command:[\"test\",\"-s\",\"dist/SHA256SUMS.sig\"]}"
mode missing
out=$($REL publish 0.1.0 --asset dist/b.zip 2>&1); rc=$?
[ $rc = 1 ] && grep -q "awaiting signature: no signature is recorded" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ "$(creates)" = 0 ] && ok "publish refuses until the tag is signed" || no "unsigned: rc=$rc $out"
out=$($REL status 0.1.0 2>&1)
grep -q "^awaiting signature: no signature is recorded" <<<"$out" && grep -q "^0.1.0 is ready for signing: qargi release sign 0.1.0\$" <<<"$out" && ok "status says awaiting signature and that the release is ready for signing" || no "status unsigned: $out"
git -C "$R" checkout -q --detach 0.3.0
out=$($REL status 0.1.0 2>&1)
grep -q "^awaiting signature: " <<<"$out" && ! grep -q "is ready for signing" <<<"$out" && grep -q "^  not ready for signing: HEAD of .* not the tag 0.1.0" <<<"$out" && ok "status does not say ready when the repository is not at the tag" || no "status off tag: $out"
git -C "$R" checkout -q master
mode found; out=$($REL status 0.1.0 2>&1); ! grep -q "awaiting signature" <<<"$out" && ok "status is silent about signing once GitHub has the release" || no "status found: $out"
mode missing
SIGN="python3 $ROOT/tests/pty_run.py $ROOT/bin/qargi release sign 0.1.0"
out=$($SIGN 2>&1); rc=$?; rec=$T/s/release/relpub-0.1.0.sign.json
[ $rc = 0 ] && grep -q "an owner signature is asked for" <<<"$out" && grep -q "namespace   qargi-release-file/1" <<<"$out" && grep -q "file        dist/SHA256SUMS" <<<"$out" \
  && [ "$(jq -c '.argv | index("-n") as $i | .[$i + 1]' "$T/standin/standin-record.json")" = '"qargi-release-file/1"' ] \
  && "$PYREAL" -c 'import json, sys; e = json.load(open(sys.argv[1]))["env"]; sys.exit(any(k.startswith(("SSH_", "GIT_", "LD_")) for k in e))' "$T/standin/standin-record.json" \
  && ssh-keygen -Y verify -f "$T/root/qargi-home/owner_signers" -I owner@test.invalid -n qargi-release-file/1 -s "$R/dist/SHA256SUMS.sig" < "$R/dist/SHA256SUMS" >/dev/null 2>&1 \
  && [ "$(jq -r '.owner.principal' "$rec")" = owner@test.invalid ] && [ "$(jq -r '.owner.software_key' "$rec")" = true ] && [ "$(jq -r '.result' "$rec")" = ok ] \
  && ok "release sign signs the file through the owner signing helper (namespace qargi-release-file/1, shown first, a clean environment); the signature verifies and the record names the owner key" || no "sign: rc=$rc $out | $(cat "$rec" 2>&1)"
out=$($REL status 0.1.0 2>&1)
grep -q "^signature: signed and verified at" <<<"$out" && ! grep -q "awaiting signature" <<<"$out" && ok "status shows the recorded signature" || no "status signed: $out"
out=$($REL publish 0.1.0 --asset dist/b.zip --asset dist/SHA256SUMS 2>&1); t=$(tok <<<"$out")
grep -q "^signature: signed and verified at .*dist/SHA256SUMS" <<<"$out" && grep -q "note: dist/SHA256SUMS.sig is not among the assets" <<<"$out" && ok "the plan shows the signature and warns about an unattached .sig" || no "signed plan: $out"
$REL publish 0.1.0 --asset dist/b.zip --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig --plan "$(tok <<<"$($REL publish 0.1.0 --asset dist/b.zip --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig)")" --approved go > "$T/o" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(creates)" = 1 ] && grep -q "[^ ]*/\.release-upload\.[^/ ]*/b.zip [^ ]*/\.release-upload\.[^/ ]*/SHA256SUMS [^ ]*/\.release-upload\.[^/ ]*/SHA256SUMS.sig\$" "$T/gh.log" && ok "signed: publish attaches the files and the signature" || no "signed apply: rc=$rc $(cat "$T/o") $(cat "$T/gh.log")"
# publish (and status) verify the owner's signature of every signed file again, now, from what is uploaded (lib/owner_sig.py verify(), namespace
# qargi-release-file/1, the owner signers file read at that moment): the record and matching digests are not enough. forge FILE SIG|none puts FILE and
# SIG in place of the signed file and its signature and rewrites the record to their digests, as anything that runs as this user could
SG=$T/root/qargi-home/owner_signers; keep=$T/keep; mkdir -p "$keep" "$T/forge"
# the owner signers file here is the fallback of the qargi home (the harness's scratch root has no etc/qargi/owner_signers): sign, status and publish say,
# once each, that it is unprotected
UNPROT="^warning: the owner signers file $SG is unprotected: not protected from this user (the file of the qargi home"
out=$($SIGN 2>&1); rc=$?
[ $rc = 0 ] && [ "$(grep -c "$UNPROT" <<<"$out")" = 1 ] && ok "release sign says once that the owner signers file is unprotected" || no "sign unprotected: rc=$rc $out"
out=$($REL status 0.1.0 2>&1)
grep -q "^signature: signed and verified at" <<<"$out" && [ "$(grep -c "$UNPROT" <<<"$out")" = 1 ] && ok "release status says once that the owner signers file is unprotected" || no "status unprotected: $out"
mode missing; out=$($REL publish 0.1.0 --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig 2>&1); rc=$?
[ $rc = 0 ] && [ "$(grep -c "$UNPROT" <<<"$out")" = 1 ] && ok "the publish plan says once that the owner signers file is unprotected" || no "publish unprotected: rc=$rc $out"
t=$(tok <<<"$out"); out=$($REL publish 0.1.0 --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(creates)" = 1 ] && grep -q "$UNPROT" <<<"$out" && ok "the publish apply says it too, and publishes" || no "publish apply unprotected: rc=$rc $out"
cp -p "$R/dist/SHA256SUMS" "$R/dist/SHA256SUMS.sig" "$rec" "$SG" "$keep/"
forge() {
  local s=null
  cp "$1" "$R/dist/SHA256SUMS"
  if [ "$2" = none ]; then rm -f "$R/dist/SHA256SUMS.sig"; else cp "$2" "$R/dist/SHA256SUMS.sig"; s="\"$(sha256sum < "$2" | cut -d' ' -f1)\""; fi
  jq --arg h "$(sha256sum < "$1" | cut -d' ' -f1)" --argjson s "$s" '.files["dist/SHA256SUMS"] = {sha256: $h, sig_sha256: $s}' "$keep/${rec##*/}" > "$rec"
}
unforge() { cp "$keep/SHA256SUMS" "$keep/SHA256SUMS.sig" "$R/dist/"; cp "$keep/${rec##*/}" "$rec"; cat "$keep/owner_signers" > "$SG"; setans '.owner.application="ssh:relpub-owner"'; }
keysign() { # KEY NAMESPACE FILE: a signature by the plain test key KEY over FILE in NAMESPACE, made with the real ssh-keygen (no agent); prints FILE.sig
  rm -f "$3.sig"; ssh-keygen -q -Y sign -f "$1" -n "$2" "$3" >/dev/null 2>&1 && echo "$3.sig"
}
refused_publish() { # WHAT PATTERN [ASSET...]: publish refuses with PATTERN in its words, before any plan token, and nothing is uploaded
  local what=$1 pat=$2; shift 2
  mode missing; out=$($REL publish 0.1.0 "$@" 2>&1); rc=$?
  [ $rc = 1 ] && grep -q "awaiting signature: .*$pat" <<<"$out" && grep -q "nothing was published" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ "$(creates)" = 0 ] \
    && ok "publish refuses $what: nothing is uploaded" || no "$what: rc=$rc $out"
}
mode missing; out=$($REL publish 0.1.0 --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig 2>&1); rc=$?
fp=$(ssh-keygen -l -f "$T/keys/owner.pub" | cut -d' ' -f2)
[ $rc = 0 ] && grep -qF "the owner signature of each verified now: ssh-ed25519 $fp (software key: no touch or PIN), against $SG (sha256 $(sha256sum < "$SG" | cut -d' ' -f1))" <<<"$out" \
  && ok "the publish plan says the owner signature of the file was verified now, by which key, against which signers file" || no "verified now: rc=$rc $out"
cp "$keep/SHA256SUMS" "$T/forge/sums"
forge "$T/forge/sums" none
refused_publish "a signed file whose signature is missing (the record says there is none)" "dist/SHA256SUMS.sig is missing" --asset dist/b.zip
out=$($REL status 0.1.0 2>&1); grep -q "^awaiting signature: the owner signature is not verified: dist/SHA256SUMS.sig is missing" <<<"$out" && ok "status says awaiting signature when the signature is missing" || no "status missing sig: $out"
echo "other bytes" > "$T/forge/other"; forge "$T/forge/sums" "$(keysign "$T/keys/owner.plain" qargi-release-file/1 "$T/forge/other")"
refused_publish "a forged signature (the owner key's signature over other bytes)" "dist/SHA256SUMS: the owner signature is refused \[sig-invalid\]" --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig
printf 'not a signature\n' > "$T/forge/junk.sig"; forge "$T/forge/sums" "$T/forge/junk.sig"
refused_publish "a signature file that is no SSH signature" "dist/SHA256SUMS: the owner signature is refused \[sig-armor\]" --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig
forge "$T/forge/sums" "$(keysign "$T/keys/owner.plain" git "$T/forge/sums")"
refused_publish "a signature of the owner key in another namespace (git)" "dist/SHA256SUMS: the owner signature is refused \[sig-namespace\]" --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig
forge "$T/forge/sums" "$(keysign "$T/keys/stranger.plain" qargi-release-file/1 "$T/forge/sums")"
refused_publish "a signature by a key the owner signers file does not list" "dist/SHA256SUMS: the owner signature is refused \[sig-key\]" --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig
unforge
printf 'owner@test.invalid namespaces="qargi-release-file/1" %s\n' "$(cut -d' ' -f1,2 "$T/keys/stranger.pub")" > "$SG"
refused_publish "the owner's own signature once its key's line is removed from the signers file (the file is read at publish)" "\[sig-key\]: the key $fp is not listed" --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig
out=$($REL status 0.1.0 2>&1); grep -q "^awaiting signature: dist/SHA256SUMS: the owner signature is refused \[sig-key\]" <<<"$out" && ok "status says awaiting signature when the key is no longer listed" || no "status unlisted: $out"
unforge
# a security key's signature of a release file must report the touch and the PIN: the fixed vectors of tests/fixtures/owner-sig (the file is their message)
"$PYREAL" -I - "$ROOT/tests/fixtures/owner-sig/vectors.json" "$T/forge" <<'PY' || no "(setup) the security key vectors"
import json, os, sys
v = json.load(open(sys.argv[1]))
d = sys.argv[2]
open(os.path.join(d, "message"), "w").write(v["message"])
open(os.path.join(d, "ske.line"), "w").write('%s namespaces="qargi-release-file/1" %s\n' % (v["principal"], v["keys"]["ske-owner"]["public"]))
open(os.path.join(d, "application"), "w").write(v["applications"]["owner"])
for x in v["vectors"]:
    if x["name"] in ("ske-owner-file-00", "ske-owner-file-05"):
        open(os.path.join(d, x["name"] + ".sig"), "w").write(x["armored"])
PY
cat "$T/forge/ske.line" > "$SG"; setans ".owner.application=\"$(cat "$T/forge/application")\""
forge "$T/forge/message" "$T/forge/ske-owner-file-05.sig"
mode missing; out=$($REL publish 0.1.0 --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig 2>&1); rc=$?
[ $rc = 0 ] && grep -q "the owner signature of each verified now: sk-ssh-ed25519@openssh.com SHA256:[^ ]* (touch and PIN)" <<<"$out" && ok "a security key's signature with the touch and the PIN verifies" || no "sk 05: rc=$rc $out"
forge "$T/forge/message" "$T/forge/ske-owner-file-00.sig"
refused_publish "a security key's signature without the touch and the PIN (no flag)" "dist/SHA256SUMS: the owner signature is refused \[sig-flags\]" --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig
unforge
mode missing; out=$($REL publish 0.1.0 --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig 2>&1); rc=$?
[ $rc = 0 ] && grep -q "plan token" <<<"$out" && ok "with the signature as it was made, publish plans again" || no "restored: rc=$rc $out"
mode missing
echo "tampered" >> "$R/dist/SHA256SUMS"
out=$($REL publish 0.1.0 --asset dist/b.zip 2>&1); rc=$?
[ $rc = 1 ] && grep -q "dist/SHA256SUMS changed since it was signed" <<<"$out" && [ "$(creates)" = 0 ] && ok "publish refuses when a signed file changed after the signature" || no "tampered: rc=$rc $out"
out=$($REL status 0.1.0 2>&1); grep -q "^awaiting signature: dist/SHA256SUMS changed since it was signed" <<<"$out" && ok "status says awaiting signature again after a signed file changed" || no "status tampered: $out"
sed -i '$d' "$R/dist/SHA256SUMS"; echo "forged" > "$R/dist/SHA256SUMS.sig"
out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "dist/SHA256SUMS.sig changed since it was recorded" <<<"$out" && ok "publish refuses when a signature file changed" || no "forged sig: rc=$rc $out"
# a key the owner signers file does not list for qargi-release-file/1 signs nothing: refused before the key tool is asked, nothing recorded as signed
setans ".release.sign.key=\"$T/keys/stranger\""; rm -f "$T/standin/standin-record.json"
out=$($SIGN 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the owner signature is refused \[" <<<"$out" && grep -q "signing failed: nothing is recorded as signed" <<<"$out" && [ ! -e "$T/standin/standin-record.json" ] \
  && [ ! -e "$R/dist/SHA256SUMS.sig" ] && [ "$(jq -r '.result' "$rec")" = sign-failed ] && ok "a key that is not the owner's listed key is refused: no signature, nothing recorded as signed" || no "stranger key: rc=$rc $out"
setans ".release.sign.key=\"$T/keys/owner\""
# release.sign.verify_command runs after the signing, confined: a minimal environment (no agent socket, no HOME of this user), stdin not a terminal, its output
# shown through a pipe; with bwrap on the host also no device but the standard ones and the signed files read-only
setans '.release.sign.verify_command=["sh","-c","env; [ -t 0 ] && echo stdin-tty || echo stdin-no-tty; ls /dev; (: > dist/written) 2>/dev/null && echo files-writable || echo files-read-only"]'
out=$(SSH_AUTH_SOCK=$T/agent.sock SSH_ASKPASS=/bin/false $SIGN 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^  | PATH=/usr/bin:/bin" <<<"$out" && ! grep -q "^  | SSH_\|^  | GIT_\|^  | QARGI_\|^  | HOME=$HOME" <<<"$out" && grep -q "^  | stdin-no-tty" <<<"$out" \
  && [ "$(jq -r '.result' "$rec")" = ok ] && ok "verify_command runs with a minimal environment and no terminal, its output shown" || no "verify confined: rc=$rc $out"
if grep -q "verify_command runs in a sandbox (bwrap)" <<<"$out"; then
  grep -q "^  | files-read-only" <<<"$out" && [ ! -e "$R/dist/written" ] && ! grep -qx "  | hidraw[0-9]*" <<<"$out" && ok "under bwrap the signed files are read-only and no security key device is there" || no "sandboxed verify: $out"
else
  grep -q "without a sandbox" <<<"$out" && grep -q "reach the device nodes" <<<"$out" && ok "without bwrap the output says that verify_command can still reach this user's files and the device nodes" || no "unsandboxed verify: $out"
  rm -f "$R/dist/written"
fi
# with a signed checksum manifest (sha256sum's lines) every other asset must be listed in it by its name and sha256, and nothing else is uploaded
(cd "$R/dist" && sha256sum a.tar.gz) > "$R/dist/SHA256SUMS"
setans '.release.sign.verify_command=["test","-s","dist/SHA256SUMS.sig"]'
$SIGN >/dev/null 2>&1 || no "(setup) sign the checksum manifest"
mode missing
out=$($REL publish 0.1.0 --asset dist/a.tar.gz --asset dist/SHA256SUMS --asset dist/SHA256SUMS.sig 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && grep -q "^signature: signed and verified at .*; 1 asset(s) covered by the signed checksum manifest dist/SHA256SUMS, name and sha256" <<<"$out" \
  && ok "an asset the signed manifest lists with its sha256 is covered, and the plan says so" || no "covered: $out"
out=$($REL publish 0.1.0 --asset dist/a.tar.gz --asset dist/b.zip 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the asset b.zip is in no signed checksum manifest (dist/SHA256SUMS)" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ "$(creates)" = 0 ] \
  && ok "an asset the signed manifest does not list is refused: nothing else is uploaded" || no "not listed: rc=$rc $out"
cp "$R/dist/a.tar.gz" "$T/a.keep"; echo "other bytes" >> "$R/dist/a.tar.gz"
out=$($REL publish 0.1.0 --asset dist/a.tar.gz 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the asset a.tar.gz has sha256 [0-9a-f]*, and the signed manifest dist/SHA256SUMS lists" <<<"$out" && ! grep -q "plan token" <<<"$out" \
  && ok "an asset whose bytes are not the ones the signed manifest lists is refused, though the manifest and its signature are unchanged" || no "digest differs: rc=$rc $out"
cp "$T/a.keep" "$R/dist/a.tar.gz"; echo "not the signed one" > "$T/SHA256SUMS"; mkdir -p "$R/other"; cp "$T/SHA256SUMS" "$R/other/SHA256SUMS"
out=$($REL publish 0.1.0 --asset dist/a.tar.gz --asset other/SHA256SUMS 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the asset SHA256SUMS (sha256 [0-9a-f]*) is not the file that was signed" <<<"$out" && ok "an asset named as the signed file must be that file" || no "same name: rc=$rc $out"
rm -rf "$R/other"
cd "$ROOT" || exit 1
shellcheck -x -S warning tests/test_release_publish.sh >/dev/null 2>&1 && ok "shellcheck clean" || no "shellcheck"
rm -rf "$T"; exit $fail

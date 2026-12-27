#!/usr/bin/env bash
# The tag lines of release plan (the cut), release finish (its plan) and release status: shown only. A tag still to be made reads unsigned (release.tag_sign
# off), signed by the owner with the keys this host's owner signers file lists, or no key in use on this host; an existing tag reads what its signature is here
# (lib/release_sign.py tag-state on the id the ref holds), then the setting. The plan tokens are the same whatever the line says, and publish refuses as before.
# Offline, no origin. The owner's key is a software test key; a python3 first on PATH gives lib/release_sign.py's signing-state, tag-state and verify-tag the
# scratch trust root by function argument (no variable of qargi relocates anything); with $T/broken the two helpers fail. Run: tests/test_release_tag_line.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; TOOL=$PWD
# shellcheck source=fixtures.sh
. tests/fixtures.sh
trap 'rm -rf "$T" "$HERMETIC"' EXIT
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/bin" "$T/kept"
PYREAL=$(command -v python3); SG=$T/root/qargi-home/owner_signers
"$PYREAL" -I - "$TOOL" "$T" <<'PY' || { echo "FAIL (setup) the owner's test key and signers file"; exit 1; }
import os, sys
sys.path[:0] = [os.path.join(sys.argv[1], "lib"), os.path.join(sys.argv[1], "tests")]
import owner_sig_harness as H
T = sys.argv[2]
k = os.path.join(T, "keys")
os.makedirs(k, mode=0o700)
priv, pub = H.software_key(k)
H.decrypted_copy(priv, os.path.join(k, "owner.plain"))
with open(os.path.join(k, "owner.line"), "w") as f:
    f.write(pub + "\n")
H.signers(os.path.join(T, "root"), ['owner@test.invalid namespaces="git,qargi-release-file/1" ' + pub])
PY
cp -p "$SG" "$T/kept/signers"; KEY=$(cat "$T/keys/owner.line"); FP=$(ssh-keygen -lf "$T/keys/owner.line" | cut -d' ' -f2)
cat > "$T/driver.py" <<PY
import os, sys
T, TOOL = $(printf '%s' "$T" | jq -Rr '@json'), $(printf '%s' "$TOOL" | jq -Rr '@json')
sys.path[:0] = [os.path.join(TOOL, "lib")]
import release_sign
sys.exit(release_sign.main(sys.argv[3:], trust={"root": os.path.join(T, "root"), "home": os.path.join(T, "root", "qargi-home"), "root_uid": os.geteuid()}))
PY
cat > "$T/bin/python3" <<P
#!/bin/sh
if [ "\$1" = -I ] && [ "\${2##*/}" = release_sign.py ]; then
  case "\${3:-}" in
    signing-state|tag-state) [ ! -e "$T/broken" ] || exit 1; exec "$PYREAL" -I "$T/driver.py" "\$@";;
    verify-tag) exec "$PYREAL" -I "$T/driver.py" "\$@";;
  esac
fi
exec "$PYREAL" "\$@"
P
chmod +x "$T/bin/python3"; export PATH=$T/bin:$PATH
R=$T/app; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true",
  owner:{principal:"owner@test.invalid", application:"ssh:app-owner"}}' > "$T/c/projects/app.json"
REL() { (cd "$R" && "$DA" release "$@"); }
answers() { jq "$1" "$T/c/projects/app.json" > "$T/a.tmp" && mv "$T/a.tmp" "$T/c/projects/app.json"; }
setup() { local log; log=$("$@" 2>&1) || { no "(setup) $*: rc=$? $log"; exit 1; }; }
apply_plan() { local t; t=$(REL "$@" 2>&1 | tok); [ -n "$t" ] && REL "$@" --plan "$t" --approved go; }
signers() { case $1 in kept) cp -p "$T/kept/signers" "$SG";; none) rm -f "$SG";; *) printf '%s\n' "$1" > "$SG";; esac; }
retag() { git -C "$R" update-ref -d refs/tags/0.2.0; git -C "$R" "$@" >/dev/null 2>&1 || no "(setup) $*"; O=$(git -C "$R" rev-parse refs/tags/0.2.0); }
# is LABEL TEXT WANT: the lines of TEXT that begin with tag: or tag_sign: (white space or warning: before it) are exactly the one line WANT
is() { local got; got=$(grep -E '^( *|warning: )(tag|tag_sign): ' <<<"$2"); if [ "$got" = "$3" ]; then ok "$1"; else no "$1: got [$got] want [$3]"; fi; }
status_is() { is "$1" "$(REL status 0.2.0 2>&1)" "$2"; }
tool_status_is() { ! owner_tools "$1" || status_is "$@"; }
UNPROT="$SG is unprotected: this user can rewrite it"
CUT=(plan 0.2.0 --date 2026-01-02); C3=(plan 0.3.0 --date 2026-01-03 --allow-empty-notes)
UNSIGNED="tag: unsigned: release.tag_sign is not true for app, so finish makes an annotated tag with no signature"
OFF="(release.tag_sign is not true for app)"

# --- release.tag_sign off: the cut plan, the finish plan, and the tag that finish makes
setup REL verify 0.2.0
is "the plan of the cut says once that the tag will be unsigned, below the finish step" "$(REL "${CUT[@]}" 2>&1)" "   $UNSIGNED"
setup apply_plan start 0.2.0 --date 2026-01-02; setup REL verify 0.2.0
out=$(REL finish 0.2.0 2>&1); is "the plan of finish says so once" "$out" "$UNSIGNED"
signers none; [ -n "$(tok <<<"$out")" ] && [ "$(REL finish 0.2.0 2>&1 | tok)" = "$(tok <<<"$out")" ] && ok "its token does not read the owner signers file" || no "finish token without a signers file"
status_is "status says nothing of a tag that does not exist" ""
setup apply_plan finish 0.2.0
O=$(git -C "$R" rev-parse refs/tags/0.2.0); C=$(git -C "$R" rev-parse 'refs/tags/0.2.0^{commit}')
tool_status_is "status: the tag finish made is unsigned, then the setting" "tag_sign: the tag 0.2.0 (${O:0:12}) is unsigned: an annotated tag with no signature $OFF"
retag tag 0.2.0 "$C"
tool_status_is "status: a lightweight tag is unsigned" "tag_sign: the tag 0.2.0 (${O:0:12}) is unsigned: a lightweight tag (no tag object, so no signature) $OFF"

# --- release.tag_sign off, and a tag the owner signed (while it was on): the state is read from the tag object the ref holds, never from the commit it peels to
retag -c gpg.format=ssh -c user.signingkey="$T/keys/owner.plain" tag -s -m 0.2.0 0.2.0 "$C"
P="tag_sign: the tag 0.2.0 (${O:0:12})"
NOFILE="no key in use on this host ([signers-missing] no owner signers file: neither $T/root/etc/qargi/owner_signers nor $SG)"
tool_status_is "status: a signed tag on a host with no owner signers file cannot be checked here" "$P cannot be checked here: $NOFILE $OFF"
signers kept
tool_status_is "status: with the key listed it is signed, by whom, and the setting is said as of now" "$P is signed by owner@test.invalid (ssh-ed25519 $FP; $UNPROT) (release.tag_sign is not true for app now)"
answers 'del(.owner)'
tool_status_is "status: without owner answers the line says that the principal is the one of the signers file's line" \
  "$P is signed by owner@test.invalid (ssh-ed25519 $FP; the principal is the one of line 1 of $SG, which lists the key for git: the project has no owner.principal and owner.application; $UNPROT) (release.tag_sign is not true for app now)"
answers '.owner = {principal:"owner@test.invalid", application:"ssh:app-owner"}'
ssh-keygen -q -t ed25519 -N '' -C other -f "$T/keys/other"; signers "owner@test.invalid namespaces=\"git\" $(cut -d' ' -f1,2 "$T/keys/other.pub")"
out=$(REL status 0.2.0 2>&1)
if owner_tools "a signature by a key that is not listed"; then
grep -qF "$P does not verify: [sig-key] " <<<"$out" && grep -qF "$OFF" <<<"$out" && ok "status: a signature by a key that is not listed does not verify" || no "unlisted key: $out"
fi
B=$(printf 'no commit\n' | git -C "$R" hash-object -w --stdin); retag tag -a -m 0.2.0 0.2.0 "$B"
status_is "status: a tag that points at no commit is not checked" "tag_sign: the tag 0.2.0 (${O:0:12}) is not checked: it points at no commit $OFF"
out=$(REL status 0.2.0 2>&1); ! grep -qE '^(error|fatal): |expected commit type' <<<"$out" && ok "status: git's own error for that tag is not shown" || no "git's error reaches the user: $out"
answers '.release = {tag_sign: true}'
status_is "the same with tag_sign on" "warning: tag_sign: the tag 0.2.0 ($O) is not the owner's signed tag: it points at no commit; assets, sign, site and publish refuse it"
# --- an object that git cannot read is said to be that, with git's own reason: never a tag that is not there, or one that points at no commit
loose() { printf '%s/%s' "${1:0:2}" "${1:2}"; }
NC=$(git -C "$R" commit-tree -m 'only the tag has it' -p "$C" "$C^{tree}"); OBJ=$R/.git/objects
SIGNS='.release = {sign: {key: "/nonexistent/key"}, assets: ["VERSION"]}'
for bad in tag commit gone; do
  answers 'del(.release)'; retag tag -a -m 0.2.0 0.2.0 "$NC"
  case $bad in commit) id=$NC;; *) id=$O;; esac
  cp -f "$OBJ/$(loose "$id")" "$T/kept/object"; chmod u+w "$OBJ/$(loose "$id")"
  if [ "$bad" = gone ]; then rm "$OBJ/$(loose "$id")"; WHY="cannot be read: Not a valid object name $id"
  else echo garbage > "$OBJ/$(loose "$id")"; WHY="cannot be read: loose object $id (stored in .git/objects/$(loose "$id")) is corrupt"; fi
  L="the tag 0.2.0 (${O:0:12}) $WHY"
  status_is "status, $bad: the tag cannot be read, with git's reason" "tag_sign: $L $OFF"
  out=$(REL status 0.2.0 2>&1)
  grep -qxF "warning: $L; its release workflow and its GitHub release were not checked" <<<"$out" && grep -qxF "after the release 0.2.0: not checked: $L" <<<"$out" && ! grep -qE 'points at no commit|no tag 0\.2\.0|^(error|fatal): ' <<<"$out" \
    && ok "status, $bad: what was not checked is said, and nothing of a missing tag" || no "status, $bad: $out"
  answers "$SIGNS"; out=$(REL status 0.2.0 2>&1)
  grep -qxF "signature: not checked: $L" <<<"$out" && ok "status, $bad: the signature of the release is not checked" || no "sign status, $bad: $out"
  out=$(REL sign 0.2.0 --request 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -qxF "qargi: $L: the release files are signed from the tag, so nothing is signed" <<<"$out" && ok "sign, $bad: refused with that reason, not with a tag still to be made" || no "sign, $bad: rc=$rc $out"
  out=$(REL publish 0.2.0 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -qF "qargi: $L" <<<"$out" && ! grep -q 'no tag 0' <<<"$out" && ok "publish, $bad: the same" || no "publish, $bad: rc=$rc $out"
  answers '.release = {tag_sign: true}'
  status_is "status with tag_sign on, $bad" "warning: tag_sign: the tag 0.2.0 ($O) $WHY; assets, sign, site and publish refuse it"
  out=$(REL sign 0.2.0 2>&1); [ $? != 0 ] || no "sign with tag_sign on, $bad: $out"
  cp -f "$T/kept/object" "$OBJ/$(loose "$id")"
done
answers 'del(.release)'; tool_status_is "the object is back: the tag is read again" "tag_sign: the tag 0.2.0 (${O:0:12}) is unsigned: an annotated tag with no signature $OFF"
cp "$R/.git/refs/tags/0.2.0" "$T/kept/ref" && echo garbage > "$R/.git/refs/tags/0.2.0"
out=$(REL status 0.2.0 2>&1); grep -qxF "warning: tag_sign: the tag 0.2.0 cannot be read: ignoring broken ref refs/tags/0.2.0" <<<"$out" && ok "status: a tag ref that git cannot read is not a tag that is not there" || no "broken ref: $out"
rm "$R/.git/refs/tags/0.2.0"; status_is "status: no tag at all has no line, as before" ""
answers "$SIGNS"; out=$(REL sign 0.2.0 --request 2>&1); grep -qxF "qargi: no tag 0.2.0 yet (qargi release finish 0.2.0 makes it): sign from the tag, after finish and before publish" <<<"$out" && ok "sign without a tag says so, as before" || no "sign, no tag: $out"
cp "$T/kept/ref" "$R/.git/refs/tags/0.2.0"
answers 'del(.release)'; retag -c gpg.format=ssh -c user.signingkey="$T/keys/owner.plain" tag -s -m 0.2.0 0.2.0 "$C"; P="tag_sign: the tag 0.2.0 (${O:0:12})"
: > "$T/broken"; status_is "status: a helper that fails is not checked, never one of the states" "$P is not checked: the helper gave no answer $OFF"; rm "$T/broken"

# --- release.tag_sign on, the same tag: a host with no key in use cannot check it, and the verbs refuse it as before
answers '.release = {tag_sign: true}'; signers none
W="warning: tag_sign: the tag 0.2.0 ($O)" E="; assets, sign, site and publish refuse it"
status_is "status, tag_sign on, no owner signers file: cannot be checked here" "$W cannot be checked here: $NOFILE$E"
out=$(REL publish 0.2.0 2>&1); rc=$?
[ "$rc" = 1 ] && grep -qF "the tag 0.2.0 ($O) does not verify as the owner's signed tag of 0.2.0" <<<"$out" && grep -qF "[signers-missing]" <<<"$out" && ok "publish refuses it as before" || no "publish: rc=$rc $out"
: > "$T/broken"; status_is "the same when the helper fails: the refusal of the signers file says it" "$W cannot be checked here: $NOFILE$E"; rm "$T/broken"
signers "someone@test.invalid namespaces=\"git\" $KEY"
tool_status_is "a signers file with no key for git for owner.principal: cannot be checked here" "$W cannot be checked here: no key in use on this host ([no-git-key] the owner signers file $SG lists no key for git for owner@test.invalid)$E"
signers "owner@test.invalid namespaces=\"git\" $(cut -d' ' -f1,2 "$T/keys/other.pub")"
if owner_tools "a key in use that did not sign the tag"; then
out=$(REL status 0.2.0 2>&1); grep -qF "$W is not the owner's signed tag: the owner signature is refused [sig-key]: " <<<"$out" && ok "a key in use that did not sign it: the warning is as before" || no "tag_sign on, unlisted: $out"
fi
retag tag -a -m 0.2.0 0.2.0 "$C"; signers none; W="warning: tag_sign: the tag 0.2.0 ($O)"
tool_status_is "an unsigned tag needs no key to be told: it is not the owner's signed tag" "$W is not the owner's signed tag: [annotated] an annotated tag with no signature$E"

# --- release.tag_sign on: the plans of the next release, with the keys of this host; the tokens do not depend on them
signers kept; setup REL verify 0.3.0
cut_tag() { grep '^   tag: ' <<<"$1"; }
S="   tag: signed by the owner (release.tag_sign, principal owner@test.invalid)"
REFUSE="and the push of finish refuse here until its owner signers file lists an accepted key for git for owner@test.invalid (qargi owner signers status --project app); sign-tag --request still writes a request"
ONE="this host's owner signers file $SG lists 1 key for git for owner@test.invalid accepted now (the file is unprotected: this user can rewrite it)"
out=$(REL "${C3[@]}" 2>&1); t=$(tok <<<"$out"); is "the plan of the cut: signed by the owner, with the key this host lists" "$out" "$S; $ONE"
signers none; out=$(REL "${C3[@]}" 2>&1)
is "the plan of the cut without a signers file: no key in use on this host, and what refuses here" "$out" "$S, but $NOFILE: release sign-tag --key or --signature $REFUSE"
[ -n "$t" ] && [ "$(tok <<<"$out")" = "$t" ] && ok "the token of the cut is the same with and without a key" || no "cut token: $t / $(tok <<<"$out")"
signers "owner@test.invalid namespaces=\"git\",valid-before=\"20000101\" $KEY"; out=$(REL "${C3[@]}" 2>&1)
grep -qF "$S, but no key in use on this host ([no-key-accepted] this host's owner signers file $SG lists 1 key for git for owner@test.invalid, none accepted now (line 1: " <<<"$(cut_tag "$out")" && [ "$(tok <<<"$out")" = "$t" ] \
  && ok "a key listed and not accepted now is said as that" || no "expired line: $(cut_tag "$out")"
: > "$T/broken"; out=$(REL "${C3[@]}" 2>&1); rm "$T/broken"
is "a helper that fails: not checked, and the plan goes on" "$out" "$S; whether an owner key is in use on this host is not checked (the helper gave no answer)"
answers '.owner.signing = "request"'; signers none; out=$(REL "${C3[@]}" 2>&1); answers 'del(.owner.signing)'
grep -qF ": release sign-tag --signature and the push" <<<"$(cut_tag "$out")" && ! grep -q -- '--key' <<<"$out" && ok "with owner.signing request the line names no key on this host" || no "owner.signing request: $(cut_tag "$out")"
# the owner answers: text that is not printable ASCII is filtered; with one missing sign-tag refuses, so no line says that the tag will be signed
keep() { cp "$T/c/projects/app.json" "$T/kept/app.json"; }; back() { cp "$T/kept/app.json" "$T/c/projects/app.json"; }
ODD=$'own\e[31mer\u202e@test.invalid' ODDA=$'ssh:app\e[2J-owner'
odd() { jq --arg p "$ODD" --arg a "$ODDA" '.owner.principal = $p | .owner.application = $a' "$T/c/projects/app.json" > "$T/a.tmp" && mv "$T/a.tmp" "$T/c/projects/app.json"; }
plain() { ! LC_ALL=C grep -q '[^ -~]' <<<"$(grep -E '^ *tag: ' <<<"$1")"; }
MISSING="release.tag_sign is true, but the owner answers are incomplete (owner.principal and owner.application are both needed): release sign-tag refuses until they are set (qargi project validate app names what is missing)"
signers kept; keep; odd; out=$(REL "${C3[@]}" 2>&1); back
plain "$out" && grep -qF "tag: signed by the owner (release.tag_sign, principal own?[31mer?@test.invalid), but " <<<"$out" && [ "$(tok <<<"$out")" = "$t" ] \
  && ok "the plan of the cut prints the principal as printable ASCII, under the same token" || no "odd principal: $(cut_tag "$out" | cat -v)"
for gone in principal application; do
  answers "del(.owner.$gone)"; out=$(REL "${C3[@]}" 2>&1); back
  is "the plan of the cut without owner.$gone: the answers are incomplete and sign-tag refuses" "$out" "   tag: $MISSING"
  [ "$(tok <<<"$out")" = "$t" ] && ok "its token is the same" || no "cut token without owner.$gone: $(tok <<<"$out")"
done
answers 'del(.owner.principal)'; : > "$T/broken"; out=$(REL "${C3[@]}" 2>&1); rm "$T/broken"; back
is "the same when the helper fails" "$out" "   tag: $MISSING"
signers kept; setup apply_plan start 0.3.0 --date 2026-01-03 --allow-empty-notes; setup REL verify 0.3.0
out=$(REL finish 0.3.0 2>&1); t=$(tok <<<"$out"); line=$(grep '^tag: ' <<<"$out")
[ "$(grep -c '^tag: ' <<<"$out")" = 1 ] && [[ $line == "tag: signed by the owner (release.tag_sign, principal owner@test.invalid, application ssh:app-owner): "*"this token does not cover the push; $ONE" ]] \
  && ok "the plan of finish has one tag line, extended with the key this host lists" || no "finish plan: $line"
keep; odd; out=$(REL finish 0.3.0 2>&1); back
plain "$out" && grep -qF "tag: signed by the owner (release.tag_sign, principal own?[31mer?@test.invalid, application ssh:app?[2J-owner): " <<<"$out" && [ "$(tok <<<"$out")" = "$t" ] \
  && ok "the plan of finish prints the principal and the application as printable ASCII, under the same token" || no "odd answers, finish: $(grep '^tag: ' <<<"$out" | cat -v)"
answers 'del(.owner.application)'; out=$(REL finish 0.3.0 2>&1); line=$(grep '^tag: ' <<<"$out"); back
[[ $line == "tag: $MISSING; applying this plan builds the merges"*"this token does not cover the push" ]] && ! grep -q 'signed by the owner (' <<<"$line" && [ "$(tok <<<"$out")" = "$t" ] \
  && ok "the plan of finish without owner.application: the answers are incomplete and sign-tag refuses" || no "finish plan without owner.application: $line"
signers none; out=$(REL finish 0.3.0 2>&1); line=$(grep '^tag: ' <<<"$out")
[ "$(grep -c '^tag: ' <<<"$out")" = 1 ] && [[ $line == *"this token does not cover the push; $NOFILE: release sign-tag --key or --signature $REFUSE" ]] && [ -n "$t" ] && [ "$(tok <<<"$out")" = "$t" ] \
  && ok "without a signers file it says no key in use, in the same line and under the same token" || no "finish plan without a key: $line"

exit $fail

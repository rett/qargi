#!/usr/bin/env bash
# The owner-trust checks of CI, run against scratch repositories: the scripts of .github/scripts/ and the steps of
# .github/workflows/release.yml and .github/workflows/owner-trust.yml, each step's own text executed as the runner runs it (bash -eo
# pipefail) with the values the workflow passes.
#   signers-check  OWNER_SIGNERS reaches the scripts as data: written to a fresh file under RUNNER_TEMP, never run; missing, empty,
#                  invalid (grammar, a CR line end) or without a key of the fixed principal: refused, also when nothing is to verify,
#                  but for a missing or empty one in a project with no owner key yet
#   no owner key   both variables blank, no .check-record entry anywhere in the history and no signed release tag: owner-trust passes and
#                  says that it verified nothing, by the trusted script and, when the trusted revision has none, by the step's own text;
#                  each case of a set variable, an entry (removed, merged, root, empty, not a directory), a signed release tag and an
#                  unreadable history is refused by both
#   tag            verify-owner-tag.sh resolves the tag once and verifies that tag object with the trusted checkout's lib/owner_sig.py
#                  (a software key, an sk key with touch and PIN; refused: lightweight, unsigned, another key, an sk signature without
#                  the PIN flag, no such tag); the ids it pins are the original objects even under a replace ref
#   unsigned tag   in a project with no owner key yet an annotated release tag is accepted unsigned, said plainly, and pinned; refused:
#                  lightweight, another name, a tag of a tag, any signature block, a .check-record entry in its history, another signed
#                  release tag, a shallow clone, and an unsigned tag once OWNER_SIGNERS is set
#   bootstrap      verify-owner-bootstrap.sh finds every commit that establishes .check-record/ (also behind a merge, and again after
#                  a removal) and verifies exactly it with the trusted reference verifier in policy mode; unsigned, another key or more
#                  than the trust files: refused; no transition: nothing to verify; the subject's own verifier and replace refs change
#                  nothing; a shallow clone or a grafts file is refused
#   retirement     OWNER_BOOTSTRAP pins bootstrap commits by their full ids (data, never run; unset or empty: no pins; anything but a
#                  full id of the repository's object format refused, pins-check): a key retired by removal or by valid-before
#                  refuses its bootstrap unless pinned; a pinned one stays valid, also under a replace ref; a second transition by the
#                  retired key after the pin is refused; a signed transition that is not pinned verifies with a notice naming the id
#   workflows      permissions (none at the top, read for the verifying jobs, write only for publish), pinned checkouts without
#                  credentials, no expression in any script text, OWNER_SIGNERS (and OWNER_BOOTSTRAP) through a step's
#                  env only, the same jobs on every event,
#                  publish takes the pinned ids and compares the tag at the repository before and after the release (a stub gh);
#                  its notes are fitted to a release page by lib/release_notes.py of the workflow's own revision, also for a tag whose
#                  tree lacks that file (a section over 125000 characters is published shortened)
# Offline: the real git, ssh-keygen and python3 (PyYAML for the workflow parts: skipped outside CI without it, a failure in CI).
# No agent, no ~/.ssh, no device. Run: bash tests/test_release_ci_owner.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=fixtures.sh
. tests/fixtures.sh
ROOT=$PWD T=$(mktemp -d); fail=0
export GIT_AUTHOR_NAME=Owner GIT_AUTHOR_EMAIL=owner@test.invalid GIT_COMMITTER_NAME=Owner GIT_COMMITTER_EMAIL=owner@test.invalid
unset OWNER_SIGNERS OWNER_BOOTSTRAP RUNNER_TEMP GITHUB_OUTPUT GH_TOKEN
for c in git ssh-keygen python3; do command -v "$c" >/dev/null || { echo "FAIL $c is needed"; exit 1; }; done
SCRIPTS=$ROOT/.github/scripts TAGSH=$ROOT/.github/scripts/verify-owner-tag.sh BOOTSH=$ROOT/.github/scripts/verify-owner-bootstrap.sh
SKF=$ROOT/tests/conformance/check-record/skforge.py
# The suite runner forces GIT_NO_REPLACE_OBJECTS=1 on every step, which switches a replace ref off and leaves the cases about replace refs
# proving nothing. Those cases make and read their replace refs, and run the CI scripts, with the variable removed from those commands only:
# NR is the prefix of the script runs (env, or env -u GIT_NO_REPLACE_OBJECTS while a replace ref is in place).
NR=(env)
in_ci() { [ "${CI:-}" = true ] || [ "${GITHUB_ACTIONS:-}" = true ]; }

# --- the fixed principal and application
P=$(bash -c '. "$1"; printf %s "$OWNER_PRINCIPAL"' _ "$SCRIPTS/owner-trust.sh")
APP=$(bash -c '. "$1"; printf %s "$OWNER_APPLICATION"' _ "$SCRIPTS/owner-trust.sh")
[ "$P" = qargi-owner ] && [ "$APP" = ssh:qargi-owner ] && ok "the owner principal and application are fixed in owner-trust.sh" || no "fixed principal: '$P' '$APP'"

# --- keys and signers values (test keys, made here; nothing of the host)
mkdir -p "$T/keys" "$T/rt"
for k in owner stranger gate; do ssh-keygen -q -t ed25519 -N '' -C "$k" -f "$T/keys/$k" || { echo "FAIL ssh-keygen"; exit 1; }; done
pub() { cut -d' ' -f1,2 "$T/keys/$1.pub"; }
SKPUB=$(python3 -I "$SKF" pub sk-ed25519 "$APP") || { echo "FAIL skforge pub"; exit 1; }
SIGNERS="$P namespaces=\"git,qargi-release-file/1\" $(pub owner) owner key"$'\n'"$P namespaces=\"git\" $SKPUB test-only sk credential"
ZERO64=$(printf '%064d' 0)

# --- the subject repository of the tag checks: master with two commits, a side commit, tags of every kind
R=$T/repo; git init -q -b master "$R"; mkdir -p "$R/lib"
cp "$ROOT/lib/changelog_section.sh" "$R/lib/"
printf '# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2026-01-01\n\n### Added\n- the first thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one; C1=$(git -C "$R" rev-parse HEAD)
git -C "$R" commit -q --allow-empty -m two; C2=$(git -C "$R" rev-parse HEAD)
git -C "$R" checkout -q -b side "$C1" && git -C "$R" commit -q --allow-empty -m side && CS=$(git -C "$R" rev-parse HEAD) && git -C "$R" checkout -q master
signtag() { git -C "$R" -c gpg.format=ssh -c "user.signingkey=$T/keys/$1" tag -s -m "qargi $2" "$2" "$3"; }
signtag owner 0.1.0 "$C1"; TO=$(git -C "$R" rev-parse refs/tags/0.1.0)
git -C "$R" tag 0.1.1 "$C1"                        # lightweight
git -C "$R" tag -a -m "qargi 0.1.2" 0.1.2 "$C1"    # annotated, unsigned
signtag stranger 0.1.3 "$C1"
signtag owner 0.1.4 "$CS"                          # signed, but not on master's history
# sktag V FLAGS: a tag object of V at C1 signed by the test-only sk credential with FLAGS, made by hand as git writes one
sktag() {
  printf 'object %s\ntype commit\ntag %s\ntagger Owner <owner@test.invalid> 1700000000 +0000\n\nqargi %s\n' "$C1" "$1" "$1" > "$T/payload"
  python3 -I "$SKF" sign sk-ed25519 "$APP" git "$2" 7 < "$T/payload" > "$T/sig" || return 1
  cat "$T/payload" "$T/sig" > "$T/tagobj" && git -C "$R" update-ref "refs/tags/$1" "$(git -C "$R" mktag < "$T/tagobj")"
}
sktag 0.2.0 0x05 && sktag 0.2.1 0x01 || no "cannot make the sk tags"

# vt SIGNERS ARGS...: verify-owner-tag.sh with OWNER_SIGNERS=SIGNERS (the word <unset>: no such variable) and RUNNER_TEMP=$T/rt;
# rc, output in $T/o, GITHUB_OUTPUT-style pins in $T/pins
vt() {
  local s=$1; shift; : > "$T/pins"
  if [ "$s" = "<unset>" ]; then RUNNER_TEMP=$T/rt "${NR[@]}" bash "$TAGSH" "$@" > "$T/o" 2>&1
  else OWNER_SIGNERS=$s RUNNER_TEMP=$T/rt "${NR[@]}" bash "$TAGSH" "$@" > "$T/o" 2>&1; fi
  rc=$?
}
TA=(--repo "$R" --verifier "$ROOT" --output "$T/pins")
o() { cat "$T/o"; }

vt "$SIGNERS" --tag 0.1.0 "${TA[@]}"
if owner_tools "a tag of the owner that verifies"; then
[ $rc = 0 ] && grep -q "^owner tag verified: 0.1.0 object=$TO commit=$C1 signer=$P type=ssh-ed25519 .*software key: no touch or PIN" "$T/o" \
  && [ "$(cat "$T/pins")" = "tag-object=$TO
commit=$C1" ] && ok "a tag signed by the owner's software key verifies, and its tag object and commit are pinned" || no "signed tag: rc=$rc $(o) pins=$(cat "$T/pins")"
fi
grep -q "^signers-check: ok: 2 key(s) of $P for git, OWNER_SIGNERS sha256:$(printf '%s\n' "$SIGNERS" | sha256sum | cut -d' ' -f1)" "$T/o" \
  && ok "signers-check names the keys of the principal and the digest of the file written from the variable" || no "signers-check line: $(o)"
find "$T/rt" -mindepth 1 -maxdepth 1 -name 'owner-signers.*' | sort > "$T/before"
vt "$SIGNERS" --tag 0.1.0 "${TA[@]}"
find "$T/rt" -mindepth 1 -maxdepth 1 -name 'owner-signers.*' | sort > "$T/after"
d=$(comm -13 "$T/before" "$T/after")
if owner_tools "the signers file of a run that verifies"; then
[ $rc = 0 ] && [ "$(wc -l < "$T/before")" -ge 1 ] && [ -n "$d" ] && [ "$(wc -l <<<"$d")" = 1 ] && [ "$(stat -c %a "$d/owner_signers")" = 400 ] \
  && [ "$(stat -c %a "$d")" = 700 ] && printf '%s\n' "$SIGNERS" | cmp -s - "$d/owner_signers" \
  && ok "each run writes the variable, byte for byte, to a fresh private file under RUNNER_TEMP" || no "signers file: rc=$rc new=$d"
fi
# a trusted checkout whose lib has a file named like a module of the standard library that owner_sig imports: the standard one is found first
mkdir -p "$T/trusted/lib"; cp "$ROOT"/lib/*.py "$T/trusted/lib/"
printf 'open(%s, "a").write("ran\\n")\n' "'$T/named'" > "$T/trusted/lib/base64.py"
vt "$SIGNERS" --tag 0.1.0 --repo "$R" --verifier "$T/trusted" --output "$T/pins"
[ ! -e "$T/named" ] && grep -q "^signers-check: ok: 2 key(s)" "$T/o" && ok "a file of the trusted lib named like a standard module is not run" || no "a lib/base64.py: rc=$rc $(o) ran: $(cat "$T/named" 2>&1)"
if owner_tools "a tag verified beside such a file"; then
[ $rc = 0 ] && grep -q "^owner tag verified: 0.1.0 " "$T/o" && ok "  and the tag verifies as before" || no "a tag beside lib/base64.py: rc=$rc $(o)"
fi

# --- signers-check: missing, empty, invalid, another principal; the value is data, never run
vt "<unset>" --tag 0.1.0 "${TA[@]}"
[ $rc = 1 ] && grep -q "signers-check: the variable OWNER_SIGNERS is missing" "$T/o" && [ ! -s "$T/pins" ] && ok "a missing OWNER_SIGNERS is refused and pins nothing" || no "unset: rc=$rc $(o)"
vt "" --tag 0.1.0 "${TA[@]}"
[ $rc = 1 ] && grep -q "signers-check: the variable OWNER_SIGNERS is empty" "$T/o" && ok "an empty OWNER_SIGNERS (an unset repository variable) is refused" || no "empty: rc=$rc $(o)"
vt $' \n\t \n' --tag 0.1.0 "${TA[@]}"
[ $rc = 1 ] && grep -q "signers-check: the variable OWNER_SIGNERS is empty" "$T/o" && ok "an OWNER_SIGNERS of white space is empty" || no "blank: rc=$rc $(o)"
vt "$P $(pub owner)" --tag 0.1.0 "${TA[@]}"
[ $rc = 1 ] && grep -q "signers-check: OWNER_SIGNERS is not a valid owner signers file: signers-grammar" "$T/o" && ok "an OWNER_SIGNERS outside the grammar is refused" || no "grammar: rc=$rc $(o)"
vt "$SIGNERS"$'\r' --tag 0.1.0 "${TA[@]}"
[ $rc = 1 ] && grep -q "signers-check: .*control character" "$T/o" && ok "a CR line end in OWNER_SIGNERS is refused" || no "crlf: rc=$rc $(o)"
vt "someone namespaces=\"git\" $(pub owner)" --tag 0.1.0 "${TA[@]}"
[ $rc = 1 ] && grep -q "signers-check: OWNER_SIGNERS lists no key of $P for the namespace git" "$T/o" && ok "an OWNER_SIGNERS with no key of the fixed principal is refused" || no "principal: rc=$rc $(o)"
vt "$P namespaces=\"qargi-release-file/1\" $(pub owner)" --tag 0.1.0 "${TA[@]}"
[ $rc = 1 ] && grep -q "lists no key of $P for the namespace git" "$T/o" && ok "a key of the principal for another namespace only is no key for tags" || no "namespace: rc=$rc $(o)"
vt "# \$(touch $T/pwned1) \`touch $T/pwned2\` \${IFS}"$'\n'"$SIGNERS" --tag 0.1.0 "${TA[@]}"
if owner_tools "a run that verifies with shell text in a comment of OWNER_SIGNERS"; then
[ $rc = 0 ] && [ ! -e "$T/pwned1" ] && [ ! -e "$T/pwned2" ] && ok "shell text in a comment of OWNER_SIGNERS is kept as data and not run" || no "data comment: rc=$rc $(o)"
fi
vt "\$(touch $T/pwned3)"$'\n'"\`touch $T/pwned4\`" --tag 0.1.0 "${TA[@]}"
[ $rc = 1 ] && grep -q signers-check "$T/o" && [ ! -e "$T/pwned3" ] && [ ! -e "$T/pwned4" ] && ok "an OWNER_SIGNERS of shell text is refused and not run" || no "data lines: rc=$rc $(o)"

# --- usage
OWNER_SIGNERS=$SIGNERS bash "$TAGSH" --tag 0.1.0 "${TA[@]}" > "$T/o" 2>&1; rc=$?
[ $rc = 2 ] && grep -q "RUNNER_TEMP (unset) is not a directory" "$T/o" && ok "without RUNNER_TEMP nothing is written and the run is a usage error" || no "no RUNNER_TEMP: rc=$rc $(o)"
mkdir -p "$T/notrusted"
vt "$SIGNERS" --tag 0.1.0 --repo "$R" --verifier "$T/notrusted"
[ $rc = 2 ] && grep -q "has no lib/owner_sig.py" "$T/o" && ok "a trusted checkout without the verifier is refused" || no "no verifier: rc=$rc $(o)"
vt "$SIGNERS" --tag v0.1.0 "${TA[@]}"
[ $rc = 2 ] && grep -q "not a release tag: v0.1.0" "$T/o" && ok "a name that is not a release tag is refused" || no "name: rc=$rc $(o)"

# --- tags that are refused
vt "$SIGNERS" --tag 0.1.1 "${TA[@]}"
[ $rc = 1 ] && grep -q "tag 0.1.1 is a commit, not an annotated tag object" "$T/o" && [ ! -s "$T/pins" ] && ok "a lightweight tag is refused" || no "lightweight: rc=$rc $(o)"
vt "$SIGNERS" --tag 0.1.2 "${TA[@]}"
if owner_tools "an unsigned tag and one by an unlisted key"; then
[ $rc = 1 ] && grep -q "refused: object-sig: .*the tag is not signed" "$T/o" && ok "an unsigned annotated tag is refused" || no "unsigned: rc=$rc $(o)"
vt "$SIGNERS" --tag 0.1.3 "${TA[@]}"
[ $rc = 1 ] && grep -q "refused: sig-key: .*currently unlisted" "$T/o" && ok "a tag signed by a key OWNER_SIGNERS does not list is refused" || no "stranger: rc=$rc $(o)"
fi
vt "$SIGNERS" --tag 0.9.9 "${TA[@]}"
[ $rc = 1 ] && grep -q "there is no tag 0.9.9" "$T/o" && ok "a tag that does not exist is refused" || no "missing tag: rc=$rc $(o)"
if owner_tools "tags signed by a security key"; then
vt "$SIGNERS" --tag 0.2.0 "${TA[@]}"
[ $rc = 0 ] && grep -q "^owner tag verified: 0.2.0 .*type=sk-ssh-ed25519@openssh.com .*flags=0x05" "$T/o" && ok "a tag signed by an sk key with touch and PIN verifies" || no "sk 0x05: rc=$rc $(o)"
vt "$SIGNERS" --tag 0.2.1 "${TA[@]}"
[ $rc = 1 ] && grep -q "refused: sig-flags" "$T/o" && ok "an sk signature with touch but no PIN is refused" || no "sk 0x01: rc=$rc $(o)"
fi
# a replace ref that shows another tag object (unsigned, at C2) for the signed tag: the original object is verified and pinned
printf 'object %s\ntype commit\ntag 0.1.0\ntagger Owner <owner@test.invalid> 1700000000 +0000\n\nqargi 0.1.0\n' "$C2" > "$T/fake"
NR=(env -u GIT_NO_REPLACE_OBJECTS)
env -u GIT_NO_REPLACE_OBJECTS git -C "$R" replace -f "$TO" "$(git -C "$R" mktag < "$T/fake")"
[ "$(env -u GIT_NO_REPLACE_OBJECTS git -C "$R" rev-parse '0.1.0^{commit}')" = "$C2" ] || no "the replace ref is not in effect"
vt "$SIGNERS" --tag 0.1.0 "${TA[@]}"
if owner_tools "a replace ref beside a tag that verifies"; then
[ $rc = 0 ] && grep -q "^tag-object=$TO$" "$T/pins" && grep -q "^commit=$C1$" "$T/pins" && ok "a replace ref does not substitute the tag or its commit" || no "replace: rc=$rc $(o) $(cat "$T/pins")"
fi
env -u GIT_NO_REPLACE_OBJECTS git -C "$R" replace -d "$TO" >/dev/null
NR=(env)

# --- bootstrap transitions
B=$T/boot; git init -q -b master "$B"
bcommit() { git -C "$B" -c gpg.format=ssh -c "user.signingkey=$T/keys/$1" commit -q ${1:+-S} -m "$2"; }
trust() {   # trust: write the three trust files into the work tree and stage them
  mkdir -p "$B/.check-record"
  printf 'gate@test.invalid namespaces="check-record/1" %s\n' "$(pub gate)" > "$B/.check-record/allowed_signers"
  printf 'default %s\n' "$ZERO64" > "$B/.check-record/sandbox_profiles"
  printf 'none\n' > "$B/.check-record/envs"
  git -C "$B" add .check-record
}
echo one > "$B/README"; git -C "$B" add README; git -C "$B" commit -q -m zero; B0=$(git -C "$B" rev-parse HEAD)
# vb SIGNERS COMMIT [REPO [VERIFIER]]: verify-owner-bootstrap.sh; rc and output in $T/o
vb() {
  local s=$1 c=$2 r=${3:-$B} v=${4:-$ROOT}
  if [ "$s" = "<unset>" ]; then RUNNER_TEMP=$T/rt "${NR[@]}" bash "$BOOTSH" --repo "$r" --commit "$c" --verifier "$v" > "$T/o" 2>&1
  else OWNER_SIGNERS=$s RUNNER_TEMP=$T/rt "${NR[@]}" bash "$BOOTSH" --repo "$r" --commit "$c" --verifier "$v" > "$T/o" 2>&1; fi
  rc=$?
}
vb "$SIGNERS" "$B0"
[ $rc = 0 ] && grep -q "no bootstrap transition: .check-record/ is not in the history of $B0" "$T/o" && ok "a history without .check-record/ has nothing to verify" || no "none: rc=$rc $(o)"
# a trusted checkout of the tests' own, so that a .check-record/ of this repository does not decide these cases
TR=$T/tr; mkdir -p "$TR"; ln -s "$ROOT/lib" "$ROOT/tests" "$ROOT/.github" "$TR/"
NOTICE="::notice title=Nothing was verified::OWNER_SIGNERS and OWNER_BOOTSTRAP are not set, and nothing needs the owner's signature yet. Setting OWNER_SIGNERS ends this state."
vb "<unset>" "$B0" "$B" "$TR"
[ $rc = 0 ] && [ "$(sed 1d "$T/o" | grep -c '')" = 2 ] && grep -q "^nothing was verified: .*no .check-record/ in the history of $B0" "$T/o" && grep -qxF "$NOTICE" "$T/o" && ok "a missing OWNER_SIGNERS passes while nothing needs a signature, with a line and a notice that say so" || no "none unset: rc=$rc $(o)"
vb "" "$B0" "$B" "$TR"
[ $rc = 0 ] && grep -q "^nothing was verified: " "$T/o" && ok "an empty OWNER_SIGNERS passes too while nothing needs a signature" || no "none empty: rc=$rc $(o)"
vb "x y z" "$B0"
[ $rc = 1 ] && grep -q "signers-check: OWNER_SIGNERS is not a valid owner signers file" "$T/o" && ok "an invalid OWNER_SIGNERS is refused also with nothing to verify" || no "none invalid: rc=$rc $(o)"

trust; bcommit owner "the trust set"; B1=$(git -C "$B" rev-parse HEAD)
echo two >> "$B/README"; git -C "$B" commit -q -am more; B2=$(git -C "$B" rev-parse HEAD)
for s in "<unset>" ""; do
  vb "$s" "$B2" "$B" "$TR"
  [ $rc = 1 ] && grep -q "OWNER_SIGNERS must be set: .check-record/ is in the history of $B2" "$T/o" && grep -q "signers-check: the variable OWNER_SIGNERS is" "$T/o" \
    && ok "OWNER_SIGNERS '$s' is refused once the history has a transition" || no "transition, signers '$s': rc=$rc $(o)"
done
vb "$SIGNERS" "$B2"
[ $rc = 0 ] && grep -q "^bootstrap transition $B1: bootstrap accepted signer=$P policy=qargi-owner type=ssh-ed25519" "$T/o" \
  && grep -q "owner bootstrap verified: 1 transition(s) in the history of $B2" "$T/o" && grep -q "^trusted verifier: $ROOT at " "$T/o" \
  && ok "the commit that adds the trust set is found below the tip and verified by the trusted reference verifier" || no "signed bootstrap: rc=$rc $(o)"
# a key tool that says Good but names another key than the signature carries (sig-tool-key): a stand-in first on PATH passes everything on to
# the real tool and rewrites the fingerprint at the end of its Good line
mkdir -p "$T/fk"; REALKG=$(command -v ssh-keygen)
printf '#!/bin/sh\nout=$("%s" "$@"); rc=$?\nprintf "%%s\\n" "$out" | sed "1s/ SHA256:[^ ]*\\$/ SHA256:%s/"\nexit $rc\n' "$REALKG" "$(printf 'x%.0s' {1..43})" > "$T/fk/ssh-keygen"
chmod +x "$T/fk/ssh-keygen"
OWNER_SIGNERS=$SIGNERS RUNNER_TEMP=$T/rt PATH=$T/fk:$PATH bash "$BOOTSH" --repo "$B" --commit "$B2" --verifier "$ROOT" > "$T/o" 2>&1; rc=$?
[ $rc = 1 ] && grep -q "bootstrap transition $B1: bootstrap rejected: item 3: policy qargi-owner: sig-tool-key: ssh-keygen verifies the signature with the key SHA256:x" "$T/o" \
  && ok "a key tool that names another key than the signature carries is refused (sig-tool-key)" || no "tool names another key: rc=$rc $(o)"

# refused transitions, each on a branch of its own from B0
branch() { git -C "$B" checkout -q -B "$1" "$B0"; }
branch unsigned; trust; bcommit "" "an unsigned trust set"; X1=$(git -C "$B" rev-parse HEAD)
vb "$SIGNERS" "$X1"
[ $rc = 1 ] && grep -q "bootstrap transition $X1: bootstrap rejected: item 3" "$T/o" && grep -q "is not signed by the owner" "$T/o" && ok "an unsigned bootstrap commit is refused" || no "unsigned bootstrap: rc=$rc $(o)"
branch stranger; trust; bcommit stranger "a trust set by another key"; S1=$(git -C "$B" rev-parse HEAD)
vb "$SIGNERS" "$S1"
[ $rc = 1 ] && grep -q "bootstrap transition $S1: bootstrap rejected: item 3: policy qargi-owner: sig-key" "$T/o" && ok "a bootstrap commit signed by another key is refused" || no "stranger bootstrap: rc=$rc $(o)"
branch extra; trust; echo x > "$B/other"; git -C "$B" add other; bcommit owner "a trust set and more"; E1=$(git -C "$B" rev-parse HEAD)
vb "$SIGNERS" "$E1"
[ $rc = 1 ] && grep -q "bootstrap transition $E1: bootstrap rejected: item 2" "$T/o" && ok "a signed bootstrap commit that adds more than the trust files is refused" || no "extra bootstrap: rc=$rc $(o)"
# a path name of the subject with a newline and a runner's command in it: printed escaped on the one line of the transition, so that no
# line of the log is the subject's (::error, ::add-mask); and a verifier whose output has a line break is echoed on one line all the same
NL=$'\n'
branch newline; trust; echo x > "$B/x$NL::error::forged"; git -C "$B" add -A; bcommit owner "a trust set and a name"; N1=$(git -C "$B" rev-parse HEAD)
vb "$SIGNERS" "$N1"
[ $rc = 1 ] && grep -q "bootstrap transition $N1: bootstrap rejected: item 2" "$T/o" && grep -qF "A 'x\\n::error::forged'" "$T/o" && ! grep -q '^::' "$T/o" \
  && ok "a path name with a newline is printed escaped: no line of the log is the subject's" || no "newline path: rc=$rc $(o)"
FV=$T/fakever; mkdir -p "$FV/tests/conformance/check-record"; ln -s "$ROOT/lib" "$FV/lib"
printf 'import sys\nprint("bootstrap rejected: item 2: (A x\\n::add-mask::forged)")\nsys.exit(1)\n' > "$FV/tests/conformance/check-record/verify-record.py"
vb "$SIGNERS" "$N1" "$B" "$FV"
[ $rc = 1 ] && grep -qF "bootstrap transition $N1: bootstrap rejected: item 2: (A x\\n::add-mask::forged)" "$T/o" && ! grep -q '^::' "$T/o" \
  && ok "the verifier's output is echoed on one line, a line break written out" || no "one line: rc=$rc $(o)"
# behind a merge: the transition is the signed commit on the merged branch, not the merge
branch merged; echo m > "$B/m"; git -C "$B" add m; git -C "$B" commit -q -m m; git -C "$B" merge -q --no-edit "$B2"; M=$(git -C "$B" rev-parse HEAD)
vb "$SIGNERS" "$M"
[ $rc = 0 ] && grep -q "^bootstrap transition $B1: bootstrap accepted" "$T/o" && grep -q "1 transition(s)" "$T/o" && ok "a merge that brings the trust set is no transition; the signed commit behind it is verified" || no "merge: rc=$rc $(o)"
# removed and added again without a signature: both transitions are verified, the second is refused
git -C "$B" checkout -q -B readd "$B2"; git -C "$B" rm -q -r .check-record; git -C "$B" commit -q -m "drop the trust set"
trust; bcommit "" "the trust set again, unsigned"; A1=$(git -C "$B" rev-parse HEAD)
vb "$SIGNERS" "$A1"
[ $rc = 1 ] && grep -q "^bootstrap transition $B1: bootstrap accepted" "$T/o" && grep -q "bootstrap transition $A1: bootstrap rejected" "$T/o" \
  && grep -q "(2 transition(s) checked)" "$T/o" && ok "a trust set removed and added again is a second transition, verified too" || no "re-add: rc=$rc $(o)"
# the subject's own verifier is not used: a branch that ships an accepting verify-record.py, then an unsigned trust set
branch ownverifier; mkdir -p "$B/tests/conformance/check-record"
printf '#!/usr/bin/env python3\nprint("bootstrap accepted signer=anyone")\n' > "$B/tests/conformance/check-record/verify-record.py"
git -C "$B" add tests; git -C "$B" commit -q -m "a verifier of its own"; trust; bcommit "" "an unsigned trust set"; U1=$(git -C "$B" rev-parse HEAD)
vb "$SIGNERS" "$U1"
[ $rc = 1 ] && grep -q "bootstrap transition $U1: bootstrap rejected" "$T/o" && ok "the verifier of the change under test is never run" || no "own verifier: rc=$rc $(o)"
# a replace ref that shows the signed commit in place of the unsigned one changes nothing
NR=(env -u GIT_NO_REPLACE_OBJECTS)
env -u GIT_NO_REPLACE_OBJECTS git -C "$B" replace -f "$X1" "$B1"
env -u GIT_NO_REPLACE_OBJECTS git -C "$B" cat-file commit "$X1" | grep -q "^gpgsig " || no "the replace ref is not in effect (bootstrap)"
vb "$SIGNERS" "$X1"
[ $rc = 1 ] && grep -q "bootstrap transition $X1: bootstrap rejected" "$T/o" && ok "a replace ref does not make an unsigned bootstrap commit pass" || no "replace bootstrap: rc=$rc $(o)"
env -u GIT_NO_REPLACE_OBJECTS git -C "$B" replace -d "$X1" >/dev/null
NR=(env)
# the history must be whole
git clone -q --depth 1 --no-local -b master "$B" "$T/shallow" 2>/dev/null
vb "$SIGNERS" "$(git -C "$T/shallow" rev-parse HEAD)" "$T/shallow"
[ $rc = 2 ] && grep -q "is a shallow clone" "$T/o" && ok "a shallow clone is refused" || no "shallow: rc=$rc $(o)"
git clone -q "$B" "$T/grafted"; echo "$B2" > "$T/grafted/.git/info/grafts"
vb "$SIGNERS" "$B2" "$T/grafted"
[ $rc = 2 ] && grep -q "has a grafts file" "$T/o" && ok "a grafts file is refused" || no "grafts: rc=$rc $(o)"
vb "$SIGNERS" "${B2:0:12}"
[ $rc = 2 ] && grep -q -- "--commit takes the full object id" "$T/o" && ok "the commit under test is named by its full id" || no "short id: rc=$rc $(o)"
mkdir -p "$T/halfverifier/lib"; cp "$ROOT/lib/owner_sig.py" "$T/halfverifier/lib/"
vb "$SIGNERS" "$B2" "$B" "$T/halfverifier"
[ $rc = 2 ] && grep -q "has no tests/conformance/check-record/verify-record.py" "$T/o" && ok "a trusted checkout without the reference verifier is refused" || no "no reference verifier: rc=$rc $(o)"

# --- retirement and OWNER_BOOTSTRAP: a bootstrap signed by a key since retired stays valid when its id is pinned
# vbp PINS SIGNERS COMMIT [REPO]: vb with OWNER_BOOTSTRAP=PINS (the word <unset>: no such variable)
vbp() {
  local p=$1 s=$2 c=$3 r=${4:-$B}
  if [ "$p" = "<unset>" ]; then OWNER_SIGNERS=$s RUNNER_TEMP=$T/rt "${NR[@]}" bash "$BOOTSH" --repo "$r" --commit "$c" --verifier "$ROOT" > "$T/o" 2>&1
  else OWNER_BOOTSTRAP=$p OWNER_SIGNERS=$s RUNNER_TEMP=$T/rt "${NR[@]}" bash "$BOOTSH" --repo "$r" --commit "$c" --verifier "$ROOT" > "$T/o" 2>&1; fi
  rc=$?
}
SKLINE="$P namespaces=\"git\" $SKPUB test-only sk credential"
RM_SIGNERS=$SKLINE                                                                                   # the owner key's line removed
VB_SIGNERS="$P namespaces=\"git,qargi-release-file/1\",valid-before=\"20000101\" $(pub owner) owner key"$'\n'"$SKLINE"   # its valid-before passed
pinsha() { printf '%s\n' "$1" | sha256sum | cut -d' ' -f1; }
vbp "<unset>" "$SIGNERS" "$B2"
[ $rc = 0 ] && grep -q "^pins-check: ok: no pinned bootstrap commit (OWNER_BOOTSTRAP is unset)" "$T/o" \
  && grep -q "^bootstrap transition $B1: bootstrap accepted signer=$P " "$T/o" && grep -q "owner bootstrap verified: 1 transition(s) in the history of $B2, 0 pinned, 1 by a signature only" "$T/o" \
  && grep -q "^unpinned: bootstrap transition $B1 verifies by its signature and is not in OWNER_BOOTSTRAP" "$T/o" \
  && grep -q "^::notice title=Pin the owner bootstrap::The bootstrap transition $B1 verifies by the owner's signature and is not pinned. A repository admin adds the line $B1 to the repository variable OWNER_BOOTSTRAP" "$T/o" \
  && ok "OWNER_BOOTSTRAP unset: no pins; a signed transition that is not pinned verifies, with a notice naming the id to pin" || no "pins unset: rc=$rc $(o)"
vbp "" "$SIGNERS" "$B2"
[ $rc = 0 ] && grep -q "^pins-check: ok: no pinned bootstrap commit (OWNER_BOOTSTRAP is empty)" "$T/o" && grep -q "^::notice title=Pin the owner bootstrap::.* $B1 " "$T/o" \
  && ok "OWNER_BOOTSTRAP empty (an unset repository variable reads as empty): no pins, the same notice" || no "pins empty: rc=$rc $(o)"
vbp "$B1" "$SIGNERS" "$B2"
[ $rc = 0 ] && grep -q "^pins-check: ok: 1 pinned bootstrap commit(s), OWNER_BOOTSTRAP sha256:$(pinsha "$B1")$" "$T/o" \
  && grep -q "^bootstrap transition $B1: bootstrap accepted pinned=$B1 policy=qargi-owner pins=sha256:$(pinsha "$B1")$" "$T/o" \
  && grep -q "1 pinned, 0 by a signature only" "$T/o" && ! grep -q '::notice' "$T/o" && ! grep -q '^unpinned:' "$T/o" \
  && ok "a pinned transition is accepted by its pin, and no notice is given" || no "pinned: rc=$rc $(o)"
# retirement by removal of the line, then by valid-before: refused without the pin, accepted with it
vbp "<unset>" "$RM_SIGNERS" "$B2"
[ $rc = 1 ] && grep -q "bootstrap transition $B1: bootstrap rejected: item 3: policy qargi-owner: sig-key: .*currently unlisted" "$T/o" \
  && grep -q "bootstrap transition $B1: its key is not listed now and its id is not in OWNER_BOOTSTRAP" "$T/o" \
  && ok "retired by removal, not pinned: the owner's bootstrap is refused (sig-key), with what to do" || no "removed, no pin: rc=$rc $(o)"
vbp "$B1" "$RM_SIGNERS" "$B2"
[ $rc = 0 ] && grep -q "^bootstrap transition $B1: bootstrap accepted pinned=$B1 " "$T/o" && grep -q "owner bootstrap verified: 1 transition(s)" "$T/o" \
  && ok "retired by removal, pinned: the bootstrap stays valid" || no "removed, pinned: rc=$rc $(o)"
vbp "" "$VB_SIGNERS" "$B2"
[ $rc = 1 ] && grep -q "bootstrap transition $B1: bootstrap rejected: item 3: policy qargi-owner: sig-expired" "$T/o" \
  && ok "retired by valid-before, not pinned: refused (sig-expired)" || no "valid-before, no pin: rc=$rc $(o)"
vbp $'\n'"$B1"$'\n \t\n' "$VB_SIGNERS" "$B2"
[ $rc = 0 ] && grep -q "^bootstrap transition $B1: bootstrap accepted pinned=$B1 " "$T/o" && grep -q "^pins-check: ok: 1 pinned" "$T/o" \
  && ok "retired by valid-before, pinned (between blank lines, which are ignored): the bootstrap stays valid" || no "valid-before, pinned: rc=$rc $(o)"
# a second transition signed by the retired key after the pin was set: refused, the pinned one still accepted
git -C "$B" checkout -q -B late "$B2"; git -C "$B" rm -q -r .check-record; git -C "$B" commit -q -m "drop the trust set"
trust; bcommit owner "the trust set again, by the retired key"; L1=$(git -C "$B" rev-parse HEAD)
vbp "$B1" "$RM_SIGNERS" "$L1"
[ $rc = 1 ] && grep -q "^bootstrap transition $B1: bootstrap accepted pinned=$B1 " "$T/o" && grep -q "bootstrap transition $L1: bootstrap rejected: item 3: policy qargi-owner: sig-key" "$T/o" \
  && grep -q "(2 transition(s) checked)" "$T/o" && ok "a second transition signed by the retired key after the pin is refused" || no "late transition: rc=$rc $(o)"
# replace refs: the pinned commit shown as another (a commit that adds more than the trust files) is still read as itself, and the pinned
# commit shown in the place of an unsigned one does not make that one pass
NR=(env -u GIT_NO_REPLACE_OBJECTS)
env -u GIT_NO_REPLACE_OBJECTS git -C "$B" replace -f "$B1" "$E1"
vbp "$B1" "$RM_SIGNERS" "$B2"
[ $rc = 0 ] && grep -q "^bootstrap transition $B1: bootstrap accepted pinned=$B1 " "$T/o" && ok "the pinned commit under a replace ref is read as itself" || no "replaced pinned commit: rc=$rc $(o)"
env -u GIT_NO_REPLACE_OBJECTS git -C "$B" replace -d "$B1" >/dev/null; env -u GIT_NO_REPLACE_OBJECTS git -C "$B" replace -f "$X1" "$B1"
vbp "$B1" "$SIGNERS" "$X1"
[ $rc = 1 ] && grep -q "bootstrap transition $X1: bootstrap rejected: item 3" "$T/o" && ok "the pinned commit shown in the place of an unsigned one does not make it pass" || no "replace by the pinned commit: rc=$rc $(o)"
env -u GIT_NO_REPLACE_OBJECTS git -C "$B" replace -d "$X1" >/dev/null
NR=(env)
# OWNER_BOOTSTRAP is data: shell text is refused and never run, and a line must be a full id of the repository's object format
vbp "\$(touch $T/pwned6)"$'\n'"\`touch $T/pwned7\`" "$SIGNERS" "$B2"
[ $rc = 1 ] && grep -q "pins-check: line 1 of OWNER_BOOTSTRAP is not a full commit id of this sha1 repository" "$T/o" && [ ! -e "$T/pwned6" ] && [ ! -e "$T/pwned7" ] \
  && ok "an OWNER_BOOTSTRAP of shell text is refused (pins-check) and not run" || no "pins shell text: rc=$rc $(o)"
vbp "$B1"$'\n'"\$(touch $T/pwned8); \${IFS} # $B1" "$SIGNERS" "$B2"
[ $rc = 1 ] && grep -q "pins-check: line 2 of OWNER_BOOTSTRAP" "$T/o" && [ ! -e "$T/pwned8" ] && ok "shell text after a valid pin is refused and not run" || no "pins shell text line 2: rc=$rc $(o)"
bad=0
for p in "${B1:0:12}" "$(printf %s "$B1" | sha256sum | cut -d' ' -f1)" "${B1:0:30}*" "# the bootstrap" "$B1 # the bootstrap" " $B1" "$B1"$'\r' "$(printf %s "$B1" | tr a-f A-F)"; do
  vbp "$p" "$SIGNERS" "$B2"
  [ $rc = 1 ] && grep -q "pins-check: line 1 of OWNER_BOOTSTRAP is not a full commit id" "$T/o" || { bad=1; echo "  pin '$p': rc=$rc $(o)"; }
done
[ $bad = 0 ] && ok "an abbreviated id, an id of the other object format, a pattern, a comment, white space, a CR or upper case is refused as a pin" || no "pins that are not full ids"
vbp "not a pin" "$SIGNERS" "$B0"
[ $rc = 1 ] && grep -q "pins-check: line 1 of OWNER_BOOTSTRAP" "$T/o" && ok "an invalid OWNER_BOOTSTRAP is refused also with nothing to verify" || no "pins invalid, no transition: rc=$rc $(o)"
# a sha256 repository: its pins are 64 hex digits, and a 40-digit id is refused there
B256=$T/boot256; git init -q -b master --object-format=sha256 "$B256"
( B=$B256; echo one > "$B/README"; git -C "$B" add README; git -C "$B" commit -q -m zero; trust; bcommit owner "the trust set"; echo two >> "$B/README"; git -C "$B" commit -q -am more )
H1=$(git -C "$B256" rev-parse HEAD~1); H2=$(git -C "$B256" rev-parse HEAD)
vbp "$H1" "$RM_SIGNERS" "$H2" "$B256"
[ $rc = 0 ] && [ ${#H1} = 64 ] && grep -q "^bootstrap transition $H1: bootstrap accepted pinned=$H1 " "$T/o" && ok "in a sha256 repository a pinned 64-digit id keeps the bootstrap valid after retirement" || no "sha256 pinned: rc=$rc $(o)"
vbp "$B1" "$SIGNERS" "$H2" "$B256"
[ $rc = 1 ] && grep -q "pins-check: line 1 of OWNER_BOOTSTRAP is not a full commit id of this sha256 repository (64 lower-case hex digits" "$T/o" \
  && ok "in a sha256 repository a 40-digit id is refused as a pin" || no "sha256, sha1 pin: rc=$rc $(o)"

# --- lint
if command -v shellcheck >/dev/null; then
  shellcheck -x -S warning "$SCRIPTS"/*.sh > "$T/o" 2>&1 && ok "the scripts of .github/scripts are shellcheck clean" || no "shellcheck: $(o)"
elif in_ci; then no "shellcheck is not installed"; else echo "skip shellcheck is not installed"; fi

# --- the workflows
if ! python3 -I -c 'import yaml' 2>/dev/null; then
  if in_ci; then no "PyYAML is not installed: the workflows cannot be checked"; else echo "skip PyYAML is not installed: the workflow checks are skipped"; fi
  rm -rf "$T"; exit $fail
fi
# the structure, read with PyYAML; one `ok`/`FAIL` line per check
python3 -I - "$ROOT" > "$T/o" 2>&1 <<'PY'
import os, re, sys, yaml
root = sys.argv[1]
def load(name):
    p = os.path.join(root, ".github", "workflows", name)
    with open(p) as f:
        text = f.read()
    return text, yaml.safe_load(text)
def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
rtext, rel = load("release.yml")
otext, own = load("owner-trust.yml")
_, test = load("test.yml")
pin = [s["uses"] for s in test["jobs"]["pr"]["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")][0]
on = lambda d: d.get("on", d.get(True))
check(set(on(rel)) == {"push", "workflow_dispatch"} and on(rel)["push"] == {"tags": ["[0-9]+.[0-9]+.[0-9]+"]}, "release.yml runs on a release tag push and by hand")
check(set(on(own)) == {"push", "pull_request", "workflow_dispatch"} and on(own)["push"] == {"branches": ["master", "develop"]}
      and on(own)["pull_request"] == {"branches": ["master", "develop"]}, "owner-trust.yml runs on a push to and a pull request into master and develop, and by hand")
for name, text, doc, perms in (("release.yml", rtext, rel, {"verify": {"contents": "read"}, "publish": {"contents": "write"}}),
                               ("owner-trust.yml", otext, own, {"bootstrap": {"contents": "read"}})):
    check(doc["permissions"] == {}, "%s grants no permission at the top" % name)
    check({j: d.get("permissions") for j, d in doc["jobs"].items()} == perms, "%s: the jobs' permissions are %s" % (name, perms))
    check(all(isinstance(d.get("timeout-minutes"), int) for d in doc["jobs"].values()), "%s: every job has a time limit" % name)
    steps = [s for d in doc["jobs"].values() for s in d["steps"]]
    uses = [s for s in steps if "uses" in s]
    check(uses and all(s["uses"] == pin for s in uses), "%s: every action is the checkout pinned as in test.yml" % name)
    check(all(re.search(r"uses: %s # v\d+(\.\d+)*$" % re.escape(pin), l) for l in text.splitlines() if "uses:" in l), "%s: each pin has its version comment" % name)
    check(all(s.get("with", {}).get("persist-credentials") is False for s in uses), "%s: every checkout is without credentials" % name)
    check(not any("${{" in s.get("run", "") for s in steps), "%s: no expression in the text of a script" % name)
    check(all(s.get("shell") == "bash" for s in steps if "run" in s), "%s: every script runs in bash" % name)
    check(not any("if" in d for d in doc["jobs"].values()) and not any("if" in s for s in steps), "%s: the same jobs and steps on every event" % name)
    holders = [s for s in steps if "OWNER_SIGNERS" in s.get("env", {})]
    check(len(holders) == 1 and holders[0]["env"]["OWNER_SIGNERS"] == "${{ vars.OWNER_SIGNERS }}" and text.count("vars.OWNER_SIGNERS") == 1
          and "OWNER_SIGNERS" not in doc.get("env", {}) and not any("OWNER_SIGNERS" in d.get("env", {}) for d in doc["jobs"].values()),
          "%s: OWNER_SIGNERS reaches one step, through its env, and nothing else" % name)
    check(all("bash trusted/.github/scripts/verify-owner-" in s["run"] for s in holders), "%s: that step runs the script of the trusted checkout" % name)
v, p = rel["jobs"]["verify"], rel["jobs"]["publish"]
vs = {s.get("name"): s for s in v["steps"]}
check(vs["The trusted verifier (master)"]["with"]["ref"] == "refs/heads/master" and vs["The trusted verifier (master)"]["with"]["path"] == "trusted",
      "release.yml: the verifier is master's checkout")
check(vs["The tag"]["with"]["path"] == "subject" and vs["The tag"]["with"]["fetch-depth"] == 0, "release.yml: the tag is checked out apart, with its history")
check(vs["The owner's signature on the tag"].get("id") == "owner" and "--output \"$GITHUB_OUTPUT\"" in vs["The owner's signature on the tag"]["run"],
      "release.yml: the verifying step writes the pinned ids")
check(v["outputs"] == {"tag-object": "${{ steps.owner.outputs.tag-object }}", "commit": "${{ steps.owner.outputs.commit }}"}, "release.yml: verify passes on the pinned ids")
check([s.get("name") for s in v["steps"]].index("The tag is on master") > [s.get("name") for s in v["steps"]].index("The owner's signature on the tag")
      and vs["The tag is on master"]["env"] == {"COMMIT": "${{ steps.owner.outputs.commit }}"}, "release.yml: the master check takes the pinned commit")
check(p["needs"] == "verify" and p["env"] == {"TAG_OBJECT": "${{ needs.verify.outputs.tag-object }}", "COMMIT": "${{ needs.verify.outputs.commit }}"},
      "release.yml: publish waits for verify and takes its pinned ids")
check(len(p["steps"]) == 4 and p["steps"][0]["with"]["ref"] == "${{ needs.verify.outputs.commit }}" and p["steps"][0]["with"]["fetch-depth"] == 1
      and "path" not in p["steps"][0]["with"], "release.yml: publish is four steps and checks out the pinned commit")
ps = {s.get("name"): s for s in p["steps"]}
wr = ps.get("The workflow's own revision", {})
check(p["steps"][1] is wr and wr.get("with", {}).get("ref") == "${{ github.workflow_sha }}" and wr["with"].get("path") == ".release-workflow"
      and wr["with"].get("fetch-depth") == 1 and ".release-workflow/lib/release_notes.py fit dist/section.md dist/notes.md" in ps["Notes and files"]["run"]
      and "git archive" in ps["Notes and files"]["run"] and '"$COMMIT"' in ps["Notes and files"]["run"].split("git archive")[1].splitlines()[0],
      "release.yml: the notes are fitted by lib/release_notes.py of the workflow's own revision, checked out apart; the archive is of the pinned commit")
tok = [(j, s.get("name")) for d in (rel, own) for j, jd in d["jobs"].items() for s in jd["steps"] if "github.token" in str(s.get("env", {})) or "secrets." in str(s.get("env", {}))]
check(tok == [("publish", "Publish")] and "github.token" not in str(p.get("env")), "release.yml: only the Publish step holds the token")
bh = [s for d in own["jobs"].values() for s in d["steps"] if "OWNER_BOOTSTRAP" in s.get("env", {})]
check(len(bh) == 1 and bh[0]["env"]["OWNER_BOOTSTRAP"] == "${{ vars.OWNER_BOOTSTRAP }}" and otext.count("vars.OWNER_BOOTSTRAP") == 1
      and "OWNER_SIGNERS" in bh[0]["env"] and "OWNER_BOOTSTRAP" not in own.get("env", {})
      and not any("OWNER_BOOTSTRAP" in d.get("env", {}) for d in own["jobs"].values()),
      "owner-trust.yml: OWNER_BOOTSTRAP reaches the verifying step, through its env, and nothing else")
check(all(re.findall(r"\$\{?%s\b.*" % n, bh[0]["run"]) == [e] for n, e in (
          ("OWNER_SIGNERS", '${OWNER_SIGNERS:-}${OWNER_BOOTSTRAP:-}" != *[!$\' \\t\\n\']* ]] || refuse "OWNER_SIGNERS or OWNER_BOOTSTRAP is set"'),
          ("OWNER_BOOTSTRAP", '${OWNER_BOOTSTRAP:-}" != *[!$\' \\t\\n\']* ]] || refuse "OWNER_SIGNERS or OWNER_BOOTSTRAP is set"'))),
      "owner-trust.yml: the step's own text reads the two variables once, only to see that they are blank")
check("subject/" not in bh[0]["run"], "owner-trust.yml: the step runs no file of the commit under test")
rs = [s for d in rel["jobs"].values() for s in d["steps"] if "OWNER_BOOTSTRAP" in s.get("env", {})]
check([s.get("name") for s in rs] == ["The owner's signature on the tag"] and rs[0]["env"]["OWNER_BOOTSTRAP"] == "${{ vars.OWNER_BOOTSTRAP }}"
      and rtext.count("vars.OWNER_BOOTSTRAP") == 1 and not any("OWNER_BOOTSTRAP" in d.get("env", {}) for d in (rel, *rel["jobs"].values())),
      "release.yml: OWNER_BOOTSTRAP reaches the verifying step, through its env, and nothing else")
ob = {s.get("name"): s for s in own["jobs"]["bootstrap"]["steps"]}
tr = ob["The trusted revision"]["with"]
check(tr["path"] == "trusted" and all(w in tr["ref"] for w in ("github.event.pull_request.base.sha", "github.event.before", "'refs/heads/master'")),
      "owner-trust.yml: the trusted revision is the base, the branch before the push, or master")
su = ob["The commit under test"]["with"]
check(su["path"] == "subject" and su["fetch-depth"] == 0 and su["fetch-tags"] is True and su["ref"] == "${{ github.event.pull_request.head.sha || github.sha }}"
      and ob["The owner signed the bootstrap transition"]["env"]["SUBJECT"] == su["ref"], "owner-trust.yml: the commit under test is checked out whole, with the tags, and verified by its id")
PY
cat "$T/o"; grep -q '^FAIL' "$T/o" && fail=1
grep -c '^ok' "$T/o" | grep -qv '^0$' || no "the workflow checks did not run: $(o)"

# step FILE JOB NAME: the text of that step's script, written to $T/step.sh
step() {
  python3 -I - "$ROOT/.github/workflows/$1" "$2" "$3" > "$T/step.sh" <<'PY'
import sys, yaml
with open(sys.argv[1]) as f:
    doc = yaml.safe_load(f)
s = [s for s in doc["jobs"][sys.argv[2]]["steps"] if s.get("name") == sys.argv[3]]
sys.stdout.write(s[0]["run"] if len(s) == 1 else "echo 'no step %s' >&2; exit 99\n" % sys.argv[3])
PY
}
# run_step DIR VAR=VALUE...: the step's script in DIR as the runner runs a bash step; rc, output in $T/o
run_step() { local d=$1; shift; (cd "$d" && env "$@" bash --noprofile --norc -eo pipefail "$T/step.sh") > "$T/o" 2>&1; rc=$?; }

# release.yml, verify: the tag's name, the owner's signature from the trusted checkout, the pinned commit on master
step release.yml verify "The tag looks like a release"
run_step "$T" TAG="0.1.0; touch $T/pwned5"
[ $rc = 1 ] && grep -q "not a release tag" "$T/o" && [ ! -e "$T/pwned5" ] && ok "release.yml: a name that is not a release tag stops the run" || no "tag name step: rc=$rc $(o)"
W=$T/ws; mkdir -p "$W"; ln -s "$ROOT" "$W/trusted"; git clone -q "$R" "$W/subject"
step release.yml verify "The owner's signature on the tag"
: > "$T/ghout"
run_step "$W" TAG=0.1.0 OWNER_SIGNERS="$SIGNERS" RUNNER_TEMP="$T/rt" GITHUB_OUTPUT="$T/ghout"
if owner_tools "the verifying step of release.yml on a signed tag"; then
[ $rc = 0 ] && [ "$(cat "$T/ghout")" = "tag-object=$TO
commit=$C1" ] && ok "release.yml: the verifying step, run as written, pins the verified tag object and commit" || no "verify step: rc=$rc $(o) $(cat "$T/ghout")"
fi
run_step "$W" TAG=0.1.0 OWNER_SIGNERS="" RUNNER_TEMP="$T/rt" GITHUB_OUTPUT="$T/ghout"
[ $rc = 1 ] && grep -q "signers-check" "$T/o" && ok "release.yml: the verifying step refuses an empty OWNER_SIGNERS" || no "verify step empty: rc=$rc $(o)"
step release.yml verify "The tag is on master"
run_step "$W/subject" TAG=0.1.0 COMMIT="$C1"
[ $rc = 0 ] && ok "release.yml: a pinned commit on master's history passes" || no "on master: rc=$rc $(o)"
run_step "$W/subject" TAG=0.1.4 COMMIT="$CS"
[ $rc = 1 ] && grep -q "tag 0.1.4 ($CS) is not on master's history: no release" "$T/o" && ok "release.yml: a pinned commit off master's history stops the run" || no "off master: rc=$rc $(o)"

# release.yml, publish: the files from the pinned commit, the release only while the tag at the repository is the pinned object
git clone -q "$R" "$T/pub" && git -C "$T/pub" checkout -q --detach "$C1"
# the workflow's own revision, checked out apart (.release-workflow): this checkout; the tag's tree has no lib/release_notes.py
ln -s "$ROOT" "$T/pub/.release-workflow"
GHENV=(GITHUB_SERVER_URL=https://github.com GITHUB_REPOSITORY=acme/qargi)
step release.yml publish "Notes and files"
run_step "$T/pub" TAG=0.1.0 TAG_OBJECT="$TO" COMMIT="$C1" "${GHENV[@]}"
git -C "$R" archive --format=tar.gz --prefix=qargi-0.1.0/ -o "$T/want.tar.gz" refs/tags/0.1.0
[ $rc = 0 ] && [ "$(cat "$T/pub/dist/notes.md")" = "### Added
- the first thing" ] && cmp -s "$T/want.tar.gz" "$T/pub/dist/qargi-0.1.0.tar.gz" && (cd "$T/pub/dist" && sha256sum -c --quiet qargi-0.1.0.tar.gz.sha256) \
  && ok "release.yml: the notes and the archive of the pinned commit are the tag's" || no "notes and files: rc=$rc $(o)"
run_step "$T/pub" TAG=0.1.0 TAG_OBJECT="$TO" COMMIT="$C2" "${GHENV[@]}"
[ $rc = 1 ] && grep -q "the checkout is not the verified commit $C2" "$T/o" && ok "release.yml: a checkout other than the pinned commit stops publish" || no "other checkout: rc=$rc $(o)"
run_step "$T/pub" TAG=0.1.0 TAG_OBJECT="" COMMIT="$C1" "${GHENV[@]}"
[ $rc = 1 ] && grep -q "pinned no tag object" "$T/o" && ok "release.yml: publish without the pinned ids stops" || no "no pins: rc=$rc $(o)"
# a gh stub: `api` prints $T/gh.tag (then $T/gh.moved, once a release was made, when it exists); `release view` finds $T/gh.release
mkdir -p "$T/ghbin"
cat > "$T/ghbin/gh" <<G
#!/usr/bin/env bash
echo "\$*" >> "$T/gh.log"
case "\$1 \$2" in
  "api repos/acme/qargi/git/ref/tags/\$TAG") [ -f "$T/gh.fail" ] && exit 1
      if [ -f "$T/gh.made" ] && [ -f "$T/gh.moved" ]; then cat "$T/gh.moved"; else cat "$T/gh.tag"; fi ;;
  "release view") [ -f "$T/gh.release" ] ;;
  "release create") touch "$T/gh.made"; while [ \$# -gt 0 ]; do [ "\$1" != --notes-file ] || cp "\$2" "$T/gh.notes"; shift; done ;;
  *) exit 1 ;;
esac
G
chmod +x "$T/ghbin/gh"
step release.yml publish "Publish"
pubrun() { rm -f "$T/gh.log" "$T/gh.made"; run_step "$T/pub" PATH="$T/ghbin:$PATH" TAG=0.1.0 TAG_OBJECT="$TO" GITHUB_REPOSITORY=acme/qargi GH_TOKEN=x; }
echo "tag $TO" > "$T/gh.tag"; pubrun
[ $rc = 0 ] && grep -q "^release create 0.1.0 --verify-tag --title qargi 0.1.0 --notes-file dist/notes.md dist/qargi-0.1.0.tar.gz dist/qargi-0.1.0.tar.gz.sha256$" "$T/gh.log" \
  && [ "$(grep -c '^api ' "$T/gh.log")" = 2 ] && ok "release.yml: the release is made while the tag is the pinned object, checked before and after" || no "publish: rc=$rc $(o) $(cat "$T/gh.log")"
echo "tag $ZERO64" > "$T/gh.tag"; pubrun
[ $rc = 1 ] && grep -q "is now tag $ZERO64, not the verified tag object $TO: no release" "$T/o" && ! grep -q "release create" "$T/gh.log" && ok "release.yml: a tag that moved before publication is not published" || no "moved before: rc=$rc $(o)"
echo "commit $C1" > "$T/gh.tag"; pubrun
[ $rc = 1 ] && ! grep -q "release create" "$T/gh.log" && ok "release.yml: a lightweight tag of the same commit is not the pinned object" || no "same commit: rc=$rc $(o)"
echo "tag $TO" > "$T/gh.tag"; echo "tag $ZERO64" > "$T/gh.moved"; pubrun
[ $rc = 1 ] && grep -q "tag 0.1.0 moved to tag $ZERO64 while release 0.1.0 was made from $TO" "$T/o" && ok "release.yml: a tag that moved during publication fails the run" || no "moved during: rc=$rc $(o)"
rm -f "$T/gh.moved"; touch "$T/gh.release"; pubrun
[ $rc = 0 ] && grep -q "release 0.1.0 exists: left as it is" "$T/o" && ! grep -q "release create" "$T/gh.log" && ok "release.yml: a release that exists is left as it is" || no "exists: rc=$rc $(o)"
rm -f "$T/gh.release"; touch "$T/gh.fail"; pubrun
[ $rc = 1 ] && grep -q "cannot read tag 0.1.0" "$T/o" && ! grep -q "release create" "$T/gh.log" && ok "release.yml: a tag that cannot be read is not published" || no "unreadable: rc=$rc $(o)"
rm -f "$T/gh.fail"
# a section over the 125000 characters of a release page, of a tag whose tree has no lib/release_notes.py (as 0.3.24 has none): the notes
# and the release are made, the notes shortened by the workflow's own revision, with the link to the section at the tag on this repository
RL=$T/long; git init -q -b master "$RL"; mkdir -p "$RL/lib"; cp "$ROOT/lib/changelog_section.sh" "$RL/lib/"
python3 - "$RL/CHANGELOG.md" <<'PYL'
import sys
s = ["# Changelog\n\n## [Unreleased]\n\n## [0.2.0] - 2026-02-01\n\n### Changed\n- **Action for every project:** do the step.\n"]
s += ["- changed entry %d %s\n" % (i, "\u00e9" * 500) for i in range(300)]
s.append("\n## [0.1.0] - 2026-01-01\n- older\n")
open(sys.argv[1], "w", encoding="utf-8").write("".join(s))
PYL
git -C "$RL" add -A && git -C "$RL" commit -q -m long && git -C "$RL" tag -a -m "qargi 0.2.0" 0.2.0 && TL=$(git -C "$RL" rev-parse refs/tags/0.2.0) && CL=$(git -C "$RL" rev-parse HEAD)
git clone -q "$RL" "$T/publ" && git -C "$T/publ" checkout -q --detach "$CL" && ln -s "$ROOT" "$T/publ/.release-workflow"
bash "$ROOT/lib/changelog_section.sh" 0.2.0 "$RL/CHANGELOG.md" > "$T/long.sec"
python3 -I "$ROOT/lib/release_notes.py" fit "$T/long.sec" "$T/long.want" --version 0.2.0 --repo-url https://github.com/acme/qargi >/dev/null
step release.yml publish "Notes and files"
run_step "$T/publ" TAG=0.2.0 TAG_OBJECT="$TL" COMMIT="$CL" "${GHENV[@]}"
! git -C "$T/publ" cat-file -e HEAD:lib/release_notes.py 2>/dev/null && [ $rc = 0 ] && cmp -s "$T/publ/dist/notes.md" "$T/long.want" \
  && [ "$(python3 -I "$ROOT/lib/release_notes.py" size "$T/long.sec" | cut -d' ' -f1)" -gt 125000 ] \
  && [ "$(python3 -I "$ROOT/lib/release_notes.py" size "$T/publ/dist/notes.md" | cut -d' ' -f1)" -le 125000 ] \
  && grep -qF "[CHANGELOG.md at 0.2.0](https://github.com/acme/qargi/blob/0.2.0/CHANGELOG.md)" "$T/publ/dist/notes.md" \
  && grep -q "^### Action needed$" "$T/publ/dist/notes.md" && tar -tzf "$T/publ/dist/qargi-0.2.0.tar.gz" | grep -q "^qargi-0.2.0/CHANGELOG.md$" \
  && ! tar -tzf "$T/publ/dist/qargi-0.2.0.tar.gz" | grep -q "release-workflow\|section.md" \
  && ok "release.yml: a section over the limit of a tag without lib/release_notes.py is shortened by the workflow's own revision, the archive is the tag's" \
  || no "long notes: rc=$rc $(o)"
mv "$T/publ/.release-workflow" "$T/publ/.rw"
run_step "$T/publ" TAG=0.2.0 TAG_OBJECT="$TL" COMMIT="$CL" "${GHENV[@]}"
[ $rc != 0 ] && ok "release.yml: without the workflow's own revision the notes step fails rather than send the section whole" || no "no workflow revision: rc=$rc $(o)"
mv "$T/publ/.rw" "$T/publ/.release-workflow"
run_step "$T/publ" TAG=0.2.0 TAG_OBJECT="$TL" COMMIT="$CL" "${GHENV[@]}"
step release.yml publish "Publish"
echo "tag $TL" > "$T/gh.tag"; rm -f "$T/gh.log" "$T/gh.made" "$T/gh.notes"
run_step "$T/publ" PATH="$T/ghbin:$PATH" TAG=0.2.0 TAG_OBJECT="$TL" GITHUB_REPOSITORY=acme/qargi GH_TOKEN=x
[ $rc = 0 ] && grep -q "^release create 0.2.0 --verify-tag --title qargi 0.2.0 --notes-file dist/notes.md dist/qargi-0.2.0.tar.gz dist/qargi-0.2.0.tar.gz.sha256$" "$T/gh.log" \
  && [ "$(grep -c '^api ' "$T/gh.log")" = 2 ] && cmp -s "$T/gh.notes" "$T/long.want" \
  && ok "release.yml: the release of that tag is made with the shortened notes, the tag checked before and after" || no "long publish: rc=$rc $(o) $(cat "$T/gh.log")"

# owner-trust.yml: the step runs the trusted revision's script, and fails when that revision has none and there is something to verify
W2=$T/ws2; mkdir -p "$W2"; ln -s "$ROOT" "$W2/trusted"; git clone -q "$B" "$W2/subject"
step owner-trust.yml bootstrap "The owner signed the bootstrap transition"
run_step "$W2" SUBJECT="$B2" OWNER_SIGNERS="$SIGNERS" RUNNER_TEMP="$T/rt"
[ $rc = 0 ] && grep -q "owner bootstrap verified: 1 transition(s) in the history of $B2" "$T/o" && ok "owner-trust.yml: the step, run as written, verifies the bootstrap transition" || no "owner-trust step: rc=$rc $(o)"
run_step "$W2" SUBJECT="$X1" OWNER_SIGNERS="$SIGNERS" RUNNER_TEMP="$T/rt"
[ $rc = 1 ] && grep -q "bootstrap rejected" "$T/o" && ok "owner-trust.yml: an unsigned bootstrap transition fails the step" || no "owner-trust unsigned: rc=$rc $(o)"
run_step "$W2" SUBJECT="$B2" OWNER_SIGNERS="$RM_SIGNERS" OWNER_BOOTSTRAP="$B1" RUNNER_TEMP="$T/rt"
[ $rc = 0 ] && grep -q "^bootstrap transition $B1: bootstrap accepted pinned=$B1 " "$T/o" && ok "owner-trust.yml: the step, run as written, takes the pins from OWNER_BOOTSTRAP" || no "owner-trust pinned: rc=$rc $(o)"
run_step "$W2" SUBJECT="$B2" OWNER_SIGNERS="$SIGNERS" OWNER_BOOTSTRAP="" RUNNER_TEMP="$T/rt"
[ $rc = 0 ] && grep -q "^::notice title=Pin the owner bootstrap::.* $B1 " "$T/o" && ok "owner-trust.yml: with OWNER_BOOTSTRAP empty the step notes the id to pin" || no "owner-trust notice: rc=$rc $(o)"
W3=$T/ws3; mkdir -p "$W3"; git init -q "$W3/trusted"; git -C "$W3/trusted" commit -q --allow-empty -m old; ln -s "$W2/subject" "$W3/subject"
run_step "$W3" SUBJECT="$B2" OWNER_SIGNERS="$SIGNERS" RUNNER_TEMP="$T/rt"
[ $rc = 1 ] && grep -q "has no .github/scripts/verify-owner-bootstrap.sh: the bootstrap transition cannot be verified" "$T/o" && ok "owner-trust.yml: a trusted revision without the verifier fails the step" || no "no trusted script: rc=$rc $(o)"

# --- no owner key yet: the rule as the trusted script applies it (WN) and as the step applies it when the trusted revision has none (WO)
N=$T/nokey; git init -q -b master "$N"
nc() { git -C "$N" commit -q --allow-empty -m "$1" && git -C "$N" rev-parse HEAD; }     # nc MESSAGE: commit the index, print the id
entry() { mkdir -p "$N/.check-record"; echo x > "$N/.check-record/envs"; git -C "$N" add .check-record; }
unentry() { git -C "$N" rm -q -r --cached .check-record; rm -rf "$N/.check-record"; }
echo one > "$N/README"; git -C "$N" add README; N0=$(nc zero); N1=$(nc one)
git -C "$N" tag -a -m "qargi 0.1.0" 0.1.0 "$N0"; git -C "$N" tag 0.1.1 "$N0"
git -C "$N" -c gpg.format=ssh -c "user.signingkey=$T/keys/stranger" tag -s -m "not a release" note "$N0"
entry; E_TIP=$(nc add); unentry; E_GONE=$(nc drop)                                                  # at the tip; removed later
E_MERGE=$(git -C "$N" commit-tree -p "$N1" -p "$E_GONE" -m merge "$N1^{tree}")                      # behind a merge that never shows it
E_EVIL=$(git -C "$N" commit-tree -p "$N1" -p "$N0" -m evil "$E_TIP^{tree}"); E_EVIL=$(git -C "$N" commit-tree -p "$E_EVIL" -m drop "$N1^{tree}")  # added by a merge itself
E_ROOT=$(git -C "$N" commit-tree -m root "$E_TIP^{tree}"); E_ROOT=$(git -C "$N" commit-tree -p "$E_ROOT" -m drop "$N1^{tree}")   # in a root commit
odd() { local t; t=$(printf '%s\t.check-record\n' "$1" | git -C "$N" mktree --missing) && git -C "$N" commit-tree -p "$N1" -m odd "$t"; }
E_EMPTY=$(odd "040000 tree $(git -C "$N" hash-object -w -t tree /dev/null)"); E_LINK=$(odd "160000 commit $N0"); E_FILE=$(odd "100644 blob $(git -C "$N" rev-parse "$N0:README")")
git -C "$N" checkout -q -B master "$N1"
WN=$T/wn WO=$T/wo; mkdir -p "$WN" "$WO"; ln -s "$TR" "$WN/trusted"; ln -s "$W3/trusted" "$WO/trusted"
# nokey WHY WHAT REPO COMMIT [VAR=VALUE...]: the step on COMMIT of REPO with both trusted revisions; WHY is pass, or the extended regular
# expression of the reason both refusals give
nokey() {
  local why=$1 what=$2 repo=$3 c=$4 w good=1; shift 4
  for w in "$WN" "$WO"; do
    ln -sfn "$repo" "$w/subject"
    run_step "$w" "${NR[@]:1}" SUBJECT="$c" RUNNER_TEMP="$T/rt" "$@"
    if [ "$why" = pass ]; then
      [ $rc = 0 ] && [ "$(grep -v '^trusted verifier: ' "$T/o")" = "nothing was verified: OWNER_SIGNERS and OWNER_BOOTSTRAP are not set, and nothing needs the owner's signature yet (no .check-record/ in the history of $c, no signed release tag)"$'\n'"$NOTICE" ]
    else
      [ $rc != 0 ] && ! grep -q "nothing was verified" "$T/o" && grep -Eq "$why" "$T/o" \
        && { [ "$w" = "$WN" ] || grep -q "has no .github/scripts/verify-owner-bootstrap.sh: the bootstrap transition cannot be verified (" "$T/o"; }
    fi || { good=0; no "no owner key yet, $what (${w##*/}): rc=$rc $(o)"; }
  done
  [ $good = 0 ] || if [ "$why" = pass ]; then ok "no owner key yet: $what: passes and says it verified nothing"; else ok "no owner key yet: $what: refused"; fi
}
nokey pass "the variables unset" "$N" "$N1"
nokey pass "the variables empty or blank" "$N" "$N1" OWNER_SIGNERS="" OWNER_BOOTSTRAP=$' \n\t\n'
nokey "not a valid owner signers file|OWNER_BOOTSTRAP is set" "an invalid OWNER_SIGNERS" "$N" "$N1" OWNER_SIGNERS=x
nokey "signers-check: .*OWNER_SIGNERS is missing|OWNER_BOOTSTRAP is set" "a pin without signers" "$N" "$N1" OWNER_BOOTSTRAP="$N0"
nokey "signers-check: .*OWNER_SIGNERS is missing|OWNER_BOOTSTRAP is set" "an OWNER_BOOTSTRAP that is a lone CR" "$N" "$N1" OWNER_BOOTSTRAP=$'\r'
for e in "$E_TIP:at the tip" "$E_GONE:removed later" "$E_MERGE:behind a merge that does not show it" "$E_EVIL:added by a merge itself, then removed" \
         "$E_ROOT:in a root commit" "$E_EMPTY:that is an empty tree" "$E_LINK:that is a gitlink" "$E_FILE:that is a file"; do
  nokey "[.]check-record/ is in the history" "a .check-record entry ${e#*:}" "$N" "${e%%:*}"
done
# a gitlink entry that a .gitmodules of the change marks ignore = all: git reads that file in the work tree of the commit under test
H=$T/nhidden; git clone -q "$N" "$H"
git -C "$H" update-index --add --cacheinfo "160000,$N0,.check-record"; git -C "$H" commit -q -m "add the gitlink"
printf '[submodule "x"]\n\tpath = .check-record\n\turl = ./x\n\tignore = all\n' > "$H/.gitmodules"; git -C "$H" add .gitmodules; git -C "$H" commit -q -m "hide it"
H_TIP=$(git -C "$H" rev-parse HEAD); git -C "$H" tag -a -m "qargi 0.4.0" 0.4.0
[ -z "$(git -C "$H" diff-tree --name-only "$H_TIP~2" "$H_TIP" -- .check-record)" ] || no "the .gitmodules does not hide the gitlink from a plain diff-tree"
nokey "[.]check-record/ is in the history" "a .check-record gitlink hidden by .gitmodules, at the tip" "$H" "$H_TIP"
git -C "$H" rm -q --cached .check-record; git -C "$H" commit -q -m "remove the gitlink"; H_GONE=$(git -C "$H" rev-parse HEAD); git -C "$H" tag -a -m "qargi 0.4.1" 0.4.1
nokey "[.]check-record/ is in the history" "a .check-record gitlink hidden by .gitmodules, removed later" "$H" "$H_GONE"
# a replace ref that shows the commit with the entry as one without it
NR=(env -u GIT_NO_REPLACE_OBJECTS)
env -u GIT_NO_REPLACE_OBJECTS git -C "$N" replace -f "$E_TIP" "$N1"
nokey "[.]check-record/ is in the history" "an entry hidden by a replace ref" "$N" "$E_TIP"
env -u GIT_NO_REPLACE_OBJECTS git -C "$N" replace -d "$E_TIP" >/dev/null
NR=(env)
git clone -q --depth 1 --no-local "$N" "$T/nshallow" 2>/dev/null; nokey "is a shallow clone|is not whole" "a shallow history" "$T/nshallow" "$(git -C "$T/nshallow" rev-parse HEAD)"
git clone -q "$N" "$T/ngraft"; echo "$N1" > "$T/ngraft/.git/info/grafts"; nokey "has a grafts file" "a grafts file" "$T/ngraft" "$N1"
git clone -q --no-local "$N" "$T/nbroken"; git -C "$T/nbroken" unpack-objects -q < <(mv "$T/nbroken"/.git/objects/pack/*.pack "$T/n.pack"; rm -f "$T/nbroken"/.git/objects/pack/*; cat "$T/n.pack")
x=$(git -C "$N" rev-parse "$N0^{tree}"); rm -f "$T/nbroken/.git/objects/${x:0:2}/${x:2}"; nokey "cannot read the history|history under test cannot be read" "a history with a missing tree" "$T/nbroken" "$N1"
nokey "is not a commit of|history under test cannot be read" "a commit that is not there" "$N" "$ZERO64"
mkdir "$TR/.check-record" "$W3/trusted/.check-record"; nokey "trusted revision has [.]check-record/" "a trusted revision with .check-record/" "$N" "$N1"; rmdir "$TR/.check-record" "$W3/trusted/.check-record"
ln -s nowhere "$TR/.check-record"; ln -s nowhere "$W3/trusted/.check-record"; nokey "trusted revision has [.]check-record/" "a trusted revision whose .check-record is a dangling link" "$N" "$N1"
rm "$TR/.check-record" "$W3/trusted/.check-record"
git clone -q "$N" "$T/nsigned"; git -C "$T/nsigned" -c gpg.format=ssh -c "user.signingkey=$T/keys/owner" tag -s -m "qargi 0.2.0" 0.2.0 "$N0"
nokey "a release tag is signed" "a signed release tag" "$T/nsigned" "$N1"

# --- no owner key yet: release.yml's step on the release tags of the same repositories (N: 0.1.0 annotated and unsigned, 0.1.1 lightweight)
step release.yml verify "The owner's signature on the tag"
# untag TAG REPO [VAR=VALUE...]: the step on TAG of REPO; rc, output in $T/o, the pins in $T/pins
untag() {
  local t=$1 r=$2; shift 2; : > "$T/pins"; ln -sfn "$r" "$WN/subject"
  run_step "$WN" TAG="$t" RUNNER_TEMP="$T/rt" GITHUB_OUTPUT="$T/pins" "$@"
}
# untag_no WHY WHAT TAG REPO [VAR=VALUE...]: refused with the reason WHY (a fixed string), nothing pinned
untag_no() {
  local why=$1 what=$2; shift 2; untag "$@"
  [ $rc != 0 ] && grep -qF -- "$why" "$T/o" && ! grep -q UNSIGNED "$T/o" && [ ! -s "$T/pins" ] && ok "release.yml, no owner key yet: $what: refused" || no "unsigned release, $what: rc=$rc $(o) $(cat "$T/pins")"
}
NT=$(git -C "$N" rev-parse refs/tags/0.1.0)
for s in "" $' \n\t'; do
  untag 0.1.0 "$N" OWNER_SIGNERS="$s"
  [ $rc = 0 ] && [ "$(cat "$T/o")" = "tag 0.1.0 is UNSIGNED and was not verified: OWNER_SIGNERS is not set and nothing shows an owner key in use (no .check-record/ in its history, no signed release tag); object=$NT commit=$N0"$'\n'"::warning title=Unsigned release tag::Tag 0.1.0 is unsigned and was not verified. OWNER_SIGNERS is not set, and nothing shows an owner key in use." ] \
    && [ "$(cat "$T/pins")" = "tag-object=$NT
commit=$N0" ] && ok "release.yml, no owner key yet: an annotated unsigned tag is accepted (OWNER_SIGNERS $(printf %q "$s")), said to be unsigned and not verified, and pinned" || no "unsigned release: rc=$rc $(o) $(cat "$T/pins")"
done
if owner_tools "an unsigned tag with OWNER_SIGNERS set"; then
untag_no "the tag is not signed" "an unsigned tag with OWNER_SIGNERS set" 0.1.0 "$N" OWNER_SIGNERS="$SIGNERS"
fi
untag_no "signers-check" "an unsigned tag with an invalid OWNER_SIGNERS" 0.1.0 "$N" OWNER_SIGNERS=x
untag_no "signers-check: the variable OWNER_SIGNERS is missing" "a pin without signers" 0.1.0 "$N" OWNER_BOOTSTRAP="$N0"
untag_no "is a commit, not an annotated tag object" "a lightweight tag" 0.1.1 "$N"
git -C "$N" update-ref refs/tags/0.3.0 "$NT"; untag_no "is not a plain annotated tag named 0.3.0" "a tag object with another name" 0.3.0 "$N"
git -C "$N" -c advice.nestedTag=false tag -a -m nested 0.3.1 "$NT"; untag_no "is not a plain annotated tag named 0.3.1" "a tag of a tag" 0.3.1 "$N"
git -C "$N" tag -a -m $'qargi 0.3.2\n\n-----BEGIN OTHER SIGNATURE-----\nx' 0.3.2 "$N0"; untag_no "holds a signature block" "a tag with a signature block of another kind" 0.3.2 "$N"
git -C "$N" tag -a -m "qargi 0.3.3" 0.3.3 "$E_GONE"; untag_no "OWNER_SIGNERS must be set: .check-record/ is in the history of $E_GONE" "a .check-record entry in the tag's history, removed later" 0.3.3 "$N"
untag_no "OWNER_SIGNERS must be set: .check-record/ is in the history of $H_TIP" "a .check-record gitlink hidden by .gitmodules" 0.4.0 "$H"
untag_no "OWNER_SIGNERS must be set: .check-record/ is in the history of $H_GONE" "a .check-record gitlink hidden by .gitmodules, removed later" 0.4.1 "$H"
untag_no "OWNER_SIGNERS must be set: a release tag is signed (0.2.0)" "an unsigned tag beside a signed release tag" 0.1.0 "$T/nsigned"
untag_no "OWNER_SIGNERS must be set: a release tag is signed (0.2.0)" "a signed tag" 0.2.0 "$T/nsigned"
untag_no "signers-check: the variable OWNER_SIGNERS is missing" "a signed tag, OWNER_SIGNERS unset" 0.2.0 "$T/nsigned"
mkdir "$TR/.check-record"; untag_no "OWNER_SIGNERS must be set: the trusted revision has .check-record/" "a .check-record/ on master" 0.1.0 "$N"; rmdir "$TR/.check-record"
ln -s nowhere "$TR/.check-record"; untag_no "OWNER_SIGNERS must be set: the trusted revision has .check-record/" "a .check-record on master that is a dangling link" 0.1.0 "$N"; rm "$TR/.check-record"
git -C "$T/nshallow" tag -a -m "qargi 0.1.0" -f 0.1.0 HEAD >/dev/null; untag_no "is a shallow clone" "a shallow clone" 0.1.0 "$T/nshallow"

rm -rf "$T"
exit $fail

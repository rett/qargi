# shellcheck shell=bash source=../lib.sh
# Group Y of the check-record/1 conformance suite: the bootstrap rule (spec 10.4), fixtures-plan section 15. The rule is applied by
# CI, so these fixtures run the reference verifier in bootstrap and ci modes; Y01 also uses the implementation, to write the pass
# that CI must refuse.
#
# R0 is a root commit with no .check-record/ entry. The owner key is keys/owner (copied to the scratch keys directory at mode 0600,
# since ssh-keygen refuses a private key that others can read), and the owner signers file is keys/owner.signers, copied out of the
# repository (spec 10.4 item 3: CI holds it outside the repository). A bootstrap commit is signed as git signs a commit with an
# ssh key (gpg.format ssh, namespace git), which is what the verifier's bootstrap mode checks.
# Helper functions are named y_* and only used here.
#
# Y08 to Y28 are not in the frozen plan: they test the reference verifier's policy mode, `bootstrap --policy qargi-owner` (ERRATA.md
# E2; Y25 to Y28 its pins, `--pins FILE`, rev 3 D9), which CI runs on the commit that first establishes .check-record/. Item 3 there takes one fixed principal (check-record-test-owner),
# the application ssh:qargi-owner, owner keys of three types (sk-ed25519 and sk-ecdsa with touch and PIN, flags 0x05; software
# ssh-ed25519) and the strict grammar of the owner signers file. The sk signatures are made by skforge.py (test-only credentials derived
# from public labels: no device, no private key in the repository); ssh-keygen authenticates them. The mode without --policy is the
# spec's and stays as Y02 to Y07 test it; Y12, Y15 and Y22 show commits it accepts and the policy refuses. Y29 and later test
# ERRATA.md E4 in both modes.

# ---- helpers ------------------------------------------------------------------------------------------------------------------------

# y_setup: the repository, R0, the owner key and signers file, and Y_TRUST (the three trust files of B0, as arguments of mkc).
y_setup() {
  need_cmds ssh-keygen
  mkfixrepo
  [ -f "$CR_KEYS/owner" ] && [ -f "$CR_KEYS/owner.signers" ] || fail "the owner key or keys/owner.signers is missing"
  cp "$CR_KEYS/owner" "$KEYDIR/owner" && chmod 600 "$KEYDIR/owner" || fail "cannot copy the owner key"
  cp "$CR_KEYS/owner.signers" "$FX/owner.signers" || fail "cannot copy the owner signers file"
  R0=$(mkc "$REPO" - 'no trust set' '.gitignore=build/\nout.txt\n*.tmp\n' 'tracked.txt=tracked\n') || fail "cannot make R0"
  Y_TRUST=(".check-record/allowed_signers=$(cr_signers_line k-good)\n"
           ".check-record/sandbox_profiles=none $SHA_NONE\ndefault $SHA_DEFAULT\nfix $SHA_FIX\n"
           '.check-record/envs=none\nabc123def456\n')
}
# y_commit PARENT MESSAGE SIGNING_KEY|- [PATH=CONTENT]...: a commit on PARENT with the files set (as mkc), signed with the ssh key
# SIGNING_KEY the way git signs commits, or unsigned for "-". Prints its oid.
y_commit() {
  local parent=$1 msg=$2 key=$3 c; shift 3
  c=$(mkc "$REPO" "$parent" "$msg" "$@") || fail "cannot make the commit $msg"
  if [ "$key" = - ]; then printf '%s\n' "$c"; return 0; fi
  cr_git -C "$REPO" -c gpg.format=ssh -c "user.signingkey=$key" commit-tree -S "$(treeof "$c")" -p "$parent" -m "$msg" 2>"$FX/y-sign.err" ||
    fail "cannot sign the commit $msg: $(cr_tail "$FX/y-sign.err")"
}
# y_target COMMIT: the target the helpers below name: $Y_TARGET, else the first parent of COMMIT (a target that has not moved).
y_target() {
  if [ -n "${Y_TARGET:-}" ]; then printf '%s' "$Y_TARGET"; else cr_git -C "$REPO" --no-replace-objects rev-parse -q --verify "$1^1" || printf '%s' "$1"; fi
}
# y_bootstrap COMMIT: the verifier's bootstrap decision on COMMIT with the owner signers file. Sets Y_RC and Y_OUT (a file); a
# verifier that cannot decide (exit 2) fails the fixture.
y_bootstrap() {
  Y_OUT=$FX/y-bootstrap.out
  python3 -I "$CR_VERIFY" bootstrap --repo "$REPO" --commit "$1" --target "$(y_target "$1")" --owner-signers "$FX/owner.signers" >"$Y_OUT" 2>&1 </dev/null
  Y_RC=$?
  [ "$Y_RC" != 2 ] || fail "the bootstrap verifier could not decide (exit 2, a usage error): $(cr_tail "$Y_OUT")"
}
# y_expect accepted|rejected: the last bootstrap decision.
y_expect() {
  case $1 in
    accepted) [ "$Y_RC" = 0 ] && grep -q '^bootstrap accepted' "$Y_OUT" || fail "bootstrap: not accepted (exit $Y_RC): $(cr_tail "$Y_OUT")" ;;
    *) [ "$Y_RC" = 1 ] && grep -q '^bootstrap rejected' "$Y_OUT" || fail "bootstrap: not rejected (exit $Y_RC): $(cr_tail "$Y_OUT")" ;;
  esac
}

# y_raw_sign COMMIT SIGFILE: COMMIT with SIGFILE (an armoured signature) as its commit signature header (gpgsig, or gpgsig-sha256 in a
# sha256 repository), as git writes one: after the other headers, its lines after the first indented by one space. Prints the oid.
y_raw_sign() {
  cr_git -C "$REPO" cat-file commit "$1" > "$FX/y-raw" || fail "cannot read the commit $1"
  python3 -I -c '
import sys
raw, sig, fmt = open(sys.argv[1], "rb").read(), open(sys.argv[2], "rb").read().rstrip(b"\n").split(b"\n"), sys.argv[3]
head, body = raw.split(b"\n\n", 1)
name = b"gpgsig" if fmt == "sha1" else b"gpgsig-sha256"
sys.stdout.buffer.write(head + b"\n" + name + b" " + b"\n ".join(sig) + b"\n\n" + body)' "$FX/y-raw" "$2" \
    "$(cr_git -C "$REPO" rev-parse --show-object-format)" > "$FX/y-obj" || fail "cannot add the signature header"
  cr_git -C "$REPO" hash-object -t commit -w "$FX/y-obj" || fail "cannot write the signed commit"
}
# y_sk_commit KIND APPLICATION FLAGS [--namespace NS] [SKFORGE-OPTION...]: the bootstrap commit on R0 (adding the three trust files of
# Y_TRUST), signed by the test-only credential KIND (sk-ed25519 or sk-ecdsa) under APPLICATION in namespace git (or NS) as the
# authenticator reports FLAGS. Prints the oid.
y_sk_commit() {
  local kind=$1 app=$2 flags=$3 ns=git c; shift 3
  if [ "${1:-}" = --namespace ]; then ns=$2; shift 2; fi
  c=$(y_commit "$R0" 'bootstrap the trust set' - "${Y_TRUST[@]}")
  cr_git -C "$REPO" cat-file commit "$c" > "$FX/y-payload" || fail "cannot read the commit $c"
  python3 -I "$CR_DIR/skforge.py" sign "$kind" "$app" "$ns" "$flags" 7 "$@" < "$FX/y-payload" > "$FX/y-sk.sig" 2>"$FX/y-sk.err" ||
    fail "skforge.py cannot sign: $(cr_tail "$FX/y-sk.err")"
  y_raw_sign "$c" "$FX/y-sk.sig"
}
# y_line KIND|software [APPLICATION] [PRINCIPAL] [OPTIONS]: an owner signers line for the test-only credential KIND under APPLICATION
# (default ssh:qargi-owner), or for keys/owner.pub (software); PRINCIPAL defaults to check-record-test-owner, OPTIONS to namespaces="git".
y_line() {
  local kind=$1 app=${2:-ssh:qargi-owner} who=${3:-check-record-test-owner} opts=${4:-namespaces=\"git\"} pub typ key rest
  if [ "$kind" = software ]; then
    read -r typ key rest < "$CR_KEYS/owner.pub" || fail "cannot read keys/owner.pub"
    pub="$typ $key"
  else
    pub=$(python3 -I "$CR_DIR/skforge.py" pub "$kind" "$app") || fail "skforge.py pub $kind failed"
  fi
  printf '%s %s %s %s\n' "$who" "$opts" "$pub" "$kind"
}
# y_signers LINE...: the owner signers file $FX/owner.signers, one line each.
y_signers() { printf '%s\n' "$@" > "$FX/owner.signers" || fail "cannot write the owner signers file"; }
# y_policy COMMIT: the verifier's decision under --policy qargi-owner, principal check-record-test-owner, application ssh:qargi-owner.
# Sets Y_RC and Y_OUT; exit 2 fails the fixture (y_usage expects a usage error).
y_policy() {
  Y_OUT=$FX/y-policy.out
  python3 -I "$CR_VERIFY" bootstrap --repo "$REPO" --commit "$1" --target "$(y_target "$1")" --owner-signers "$FX/owner.signers" --policy qargi-owner \
    --principal check-record-test-owner --application ssh:qargi-owner >"$Y_OUT" 2>&1 </dev/null
  Y_RC=$?
  [ "$Y_RC" != 2 ] || fail "the bootstrap verifier could not decide (exit 2): $(cr_tail "$Y_OUT")"
}
# y_refused CODE [WHAT]: the last policy decision rejects item 3 with the refusal code CODE.
y_refused() {
  [ "$Y_RC" = 1 ] && grep -q "^bootstrap rejected: item 3: policy qargi-owner: $1: " "$Y_OUT" ||
    fail "${2:+$2: }not refused with $1 (exit $Y_RC): $(cr_tail "$Y_OUT")"
}
# y_accepted PATTERN: the last policy decision accepts, and the rest of its line matches the grep pattern PATTERN.
y_accepted() {
  [ "$Y_RC" = 0 ] && grep -q "^bootstrap accepted signer=check-record-test-owner policy=qargi-owner $1" "$Y_OUT" ||
    fail "policy: not accepted as '$1' (exit $Y_RC): $(cr_tail "$Y_OUT")"
}
# y_pins LINE...: the pins file $FX/pins (rev 3 D9), one line each; with no LINE an empty file.
y_pins() {
  if [ $# -eq 0 ]; then : > "$FX/pins"; else printf '%s\n' "$@" > "$FX/pins"; fi || fail "cannot write the pins file"
}
# y_pinned COMMIT: y_policy with --pins $FX/pins. Sets Y_RC and Y_OUT; exit 2 fails the fixture.
y_pinned() {
  Y_OUT=$FX/y-policy.out
  python3 -I "$CR_VERIFY" bootstrap --repo "$REPO" --commit "$1" --target "$(y_target "$1")" --owner-signers "$FX/owner.signers" --policy qargi-owner \
    --principal check-record-test-owner --application ssh:qargi-owner --pins "$FX/pins" >"$Y_OUT" 2>&1 </dev/null
  Y_RC=$?
  [ "$Y_RC" != 2 ] || fail "the bootstrap verifier could not decide with --pins (exit 2): $(cr_tail "$Y_OUT")"
}
# y_pin_accepted COMMIT [WHAT]: the last decision accepts COMMIT by its pin, naming the sha256 of the pins file.
y_pin_accepted() {
  [ "$Y_RC" = 0 ] && grep -qx "bootstrap accepted pinned=$1 policy=qargi-owner pins=sha256:$(sha256_file "$FX/pins")" "$Y_OUT" ||
    fail "${2:+$2: }not accepted by the pin of $1 (exit $Y_RC): $(cr_tail "$Y_OUT")"
}
# y_usage WHAT ARG...: the verifier's bootstrap mode with ARGS exits 2 (a usage error) and prints no decision.
y_usage() {
  local what=$1; shift
  python3 -I "$CR_VERIFY" bootstrap "$@" >"$FX/y-usage.out" 2>&1 </dev/null
  RC=$?
  [ "$RC" = 2 ] && ! grep -q '^bootstrap ' "$FX/y-usage.out" || fail "$what: exit $RC, wanted 2: $(cr_tail "$FX/y-usage.out")"
}

# ---- fixtures -------------------------------------------------------------------------------------------------------------------------

# Y01 no trust set, no acceptance: C on R0, with a mirror holding a valid-looking pass (written by the implementation under
# --trust D, D holding B0's trust set, and pushed to rem.git). CI rejects: the trusted revision R0 holds no trust set, and only the
# bootstrap rule could accept C (spec 10.4, 11.4 item 1).
fx_Y01() {
  local c d d0 ci fmt line f
  y_setup
  mkremote || fail "mkremote failed"
  d0=$FX/trust; mkdir -p "$d0" || fail "cannot make $d0"
  for f in allowed_signers sandbox_profiles envs; do
    cr_git -C "$REPO" cat-file blob "$B0:.check-record/$f" > "$d0/$f" || fail "cannot copy B0's $f"
  done
  # shellcheck disable=SC2034  # FX_TRUST is read by the record hooks of lib.sh (R0 holds no trust set to verify against)
  FX_TRUST=$d0
  c=$(y_commit "$R0" 'a subject on R0' - 'c.txt=c\n')
  mkchecks 'a true\n'; d=$(digest "$CHECKS")
  gate run --commit "$c" --checks "$CHECKS" --trust "$d0" --remote "$REM"
  expect_status 0 pass
  cr_git -C "$REM" cat-file -e "refs/check-record/1/$(treeof "$c"):$R0/$d/none/qargi-00000000000000a1/0001.pass.json" ||
    fail "the mirror holds no pass record for C"
  ci=$FX/ci.git
  fmt=$(cr_git -C "$REPO" rev-parse --show-object-format) || fail "cannot read the object format"
  cr_git init -q --bare --object-format="$fmt" "$ci" &&
    cr_git -C "$REPO" -c core.hooksPath=/dev/null push -q "$ci" "$c:refs/ci/1" &&
    cr_git -C "$ci" fetch -q "$REM" '+refs/check-record/1/*:refs/check-record/1/*' || fail "cannot make the CI repository"
  python3 -I "$CR_VERIFY" ci --repo "$ci" --commit "$c" --target "$R0" --digest "$d" --env none --require-objects >"$FX/y-ci.out" 2>&1 </dev/null
  RC=$?
  [ "$RC" != 2 ] || fail "the CI verifier could not decide (exit 2, a usage error): $(cr_tail "$FX/y-ci.out")"
  line=$(grep '^ci \(accepted\|rejected\) ' "$FX/y-ci.out" | tail -n 1)
  case $line in "ci rejected "*) ;; *) fail "CI did not reject C (exit $RC): ${line:-no decision}: $(cr_tail "$FX/y-ci.out")" ;; esac
  expect_eq "$RC" 1 "the exit of the CI verifier"
}

# Y02 owner-signed bootstrap: C on R0 adds exactly the three valid trust files and is signed by the owner key: accepted.
fx_Y02() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  y_bootstrap "$c"
  y_expect accepted
}

# Y03 unsigned: as Y02, with no signature: rejected.
fx_Y03() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' - "${Y_TRUST[@]}")
  y_bootstrap "$c"
  y_expect rejected
}

# Y04 wrong signer: as Y02, signed by k-good, which is not in owner.signers: rejected.
fx_Y04() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEY" "${Y_TRUST[@]}")
  y_bootstrap "$c"
  y_expect rejected
}

# Y05 other changes: as Y02, also changing tracked.txt: rejected (spec 10.4 item 2).
fx_Y05() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}" 'tracked.txt=changed\n')
  y_bootstrap "$c"
  y_expect rejected
}

# Y06 trust set already present: as Y02, on B0, whose tree already holds a trust set. The commit (owner-signed, and listing k-other
# beside k-good so that it changes the trust set) is rejected as a bootstrap: it must go through the gate (spec 10.4 item 1).
fx_Y06() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$B0" 'bootstrap the trust set again' "$KEYDIR/owner" "${Y_TRUST[@]}" \
    ".check-record/allowed_signers=$(cr_signers_line k-good)\n$(cr_signers_line k-other)\n")
  y_bootstrap "$c"
  y_expect rejected
}

# Y07 invalid trust file: as Y02, with an envs file whose line is not an env id: rejected (spec 10.4 item 2, 10.3).
fx_Y07() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}" '.check-record/envs=none\nnot an env id\n')
  y_bootstrap "$c"
  y_expect rejected
}

# ---- the qargi-owner policy (ERRATA.md E2) -------------------------------------------------------------------------------------------

# Y08 software owner key: Y02's commit (keys/owner, ssh-ed25519) under the policy, with keys/owner.signers: accepted, and the line says
# that the key shows no touch or PIN.
fx_Y08() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  y_policy "$c"
  y_accepted 'type=ssh-ed25519 key=SHA256:[^ ]* flags=none signers=sha256:[0-9a-f]\{64\} (software key: no touch or PIN)$'
}

# Y09 sk-ed25519 with touch and PIN (flags 0x05) and the owner application: accepted.
fx_Y09() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ed25519)"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  y_policy "$c"
  y_accepted 'type=sk-ssh-ed25519@openssh.com key=SHA256:[^ ]* flags=0x05 .*(touch and PIN)$'
}

# Y10 sk-ecdsa with touch and PIN, r a 33-byte mpint (a leading zero) and s of 31 bytes or fewer: accepted (ECDSA integers have no
# fixed length on the wire).
fx_Y10() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ecdsa)"
  c=$(y_sk_commit sk-ecdsa ssh:qargi-owner 0x05 --lens 33,31)
  y_policy "$c"
  y_accepted 'type=sk-ecdsa-sha2-nistp256@openssh.com key=SHA256:[^ ]* flags=0x05 '
}

# Y11 sk-ecdsa as Y10 with r of 31 bytes or fewer and s a 33-byte mpint, and flags 0x85 (touch, PIN and an unrelated high bit: the
# mask decides): accepted.
fx_Y11() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ecdsa)"
  c=$(y_sk_commit sk-ecdsa ssh:qargi-owner 0x85 --lens 31,33)
  y_policy "$c"
  y_accepted 'type=sk-ecdsa-sha2-nistp256@openssh.com key=SHA256:[^ ]* flags=0x85 .*(touch and PIN)$'
}

# Y12 touch only (flags 0x01): refused (sig-flags: the bootstrap needs the PIN too). The mode without --policy accepts the same commit,
# since OpenSSH does not read the flags.
fx_Y12() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ed25519)" "$(y_line sk-ecdsa)"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x01)
  y_policy "$c"
  y_refused sig-flags
  y_bootstrap "$c"
  y_expect accepted
}

# Y13 PIN without touch (0x04), and no flag at all (0x00), from sk-ecdsa: refused (sig-flags).
fx_Y13() {
  local c f
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ecdsa)"
  for f in 0x04 0x00; do
    c=$(y_sk_commit sk-ecdsa ssh:qargi-owner "$f")
    y_policy "$c"
    y_refused sig-flags "flags $f"
  done
}

# Y14 another application: the grant credential (application ssh:qargi-grant), listed for git, signs with touch and PIN: refused
# (sig-application).
fx_Y14() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ed25519 ssh:qargi-grant)"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-grant 0x05)
  y_policy "$c"
  y_refused sig-application
}

# Y15 one fixed principal: the key is listed, for another principal only: refused (sig-principal). The mode without --policy, which tries
# every principal the file lists, accepts it.
fx_Y15() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ed25519 ssh:qargi-owner someone-else)"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  y_policy "$c"
  y_refused sig-principal
  y_bootstrap "$c"
  y_expect accepted
}

# Y16 an unlisted key: the file lists sk-ecdsa and the software key for the principal, and sk-ed25519 signs: refused (sig-key).
fx_Y16() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ecdsa)" "$(y_line software)"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  y_policy "$c"
  y_refused sig-key
}

# Y17 namespaces: a signature in qargi-release-file/1 (the namespace of release files) on the commit is refused (sig-namespace), and so is
# a signature in git by a key listed for qargi-release-file/1 only.
fx_Y17() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ed25519 ssh:qargi-owner '' 'namespaces="git,qargi-release-file/1"')"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05 --namespace qargi-release-file/1)
  y_policy "$c"
  y_refused sig-namespace "signed in qargi-release-file/1"
  y_signers "$(y_line sk-ed25519 ssh:qargi-owner '' 'namespaces="qargi-release-file/1"')"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  y_policy "$c"
  y_refused sig-namespace "listed for qargi-release-file/1 only"
}

# Y18 literal principals and namespaces: a line whose principal or namespace is a pattern, or whose namespace is not an owner namespace,
# refuses the whole file, also beside a valid line for the signing key (signers-grammar).
fx_Y18() {
  local c bad
  fx_unsandboxed
  y_setup
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  for bad in "$(y_line sk-ecdsa ssh:qargi-owner '*')" "$(y_line sk-ecdsa ssh:qargi-owner 'check-record-test-*')" \
             "$(y_line sk-ecdsa ssh:qargi-owner '!someone')" "$(y_line sk-ecdsa ssh:qargi-owner 'a,b')" \
             "$(y_line sk-ecdsa ssh:qargi-owner '' 'namespaces="*"')" "$(y_line sk-ecdsa ssh:qargi-owner '' 'namespaces="gi?"')" \
             "$(y_line sk-ecdsa ssh:qargi-owner '' 'namespaces="check-record/1"')"; do
    y_signers "$(y_line sk-ed25519)" "$bad"
    y_policy "$c"
    y_refused signers-grammar "$bad"
  done
}

# Y19 the options field and the key: options separated by a space, cert-authority, an option other than namespaces and valid-before, a
# key listed twice, a software key listed for grants and an impossible date each refuse the whole file (signers-grammar).
fx_Y19() {
  local c bad
  fx_unsandboxed
  y_setup
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  for bad in "$(y_line sk-ecdsa ssh:qargi-owner '' 'namespaces="git" valid-before="20991231"')" \
             "$(y_line sk-ecdsa ssh:qargi-owner '' 'namespaces="git";valid-before="20991231"')" \
             "$(y_line sk-ecdsa ssh:qargi-owner '' 'cert-authority,namespaces="git"')" \
             "$(y_line sk-ecdsa ssh:qargi-owner '' 'namespaces="git",valid-after="20200101"')" \
             "$(y_line sk-ecdsa ssh:qargi-owner '' 'namespaces="git",verify-required')" \
             "$(y_line sk-ed25519 ssh:qargi-owner '' 'namespaces="qargi-release-file/1"')" \
             "$(y_line software ssh:qargi-owner '' 'namespaces="qargi-grant/1"')" \
             "$(y_line sk-ecdsa ssh:qargi-owner '' 'namespaces="git",valid-before="20270230"')"; do
    y_signers "$(y_line sk-ed25519)" "$bad"
    y_policy "$c"
    y_refused signers-grammar "$bad"
  done
}

# Y20 valid-before: a line that ended on 2000-01-01 is refused (sig-expired); the same key valid before 9999-12-31 is accepted.
fx_Y20() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  y_signers "$(y_line sk-ed25519 ssh:qargi-owner '' 'namespaces="git",valid-before="20000101"')"
  y_policy "$c"
  y_refused sig-expired
  y_signers "$(y_line sk-ed25519 ssh:qargi-owner '' 'valid-before="99991231",namespaces="git"')"
  y_policy "$c"
  y_accepted 'type=sk-ssh-ed25519@openssh.com '
}

# Y21 the wire: a WebAuthn signature algorithm and a certificate key type are refused by name (sig-kind), an algorithm that is not the
# key's type is refused (sig-mismatch), and so is a byte after the counter (sig-malformed).
fx_Y21() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ecdsa)" "$(y_line sk-ed25519)"
  c=$(y_sk_commit sk-ecdsa ssh:qargi-owner 0x05 --alg webauthn-sk-ecdsa-sha2-nistp256@openssh.com)
  y_policy "$c"; y_refused sig-kind "webauthn"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05 --key-type sk-ssh-ed25519-cert-v01@openssh.com)
  y_policy "$c"; y_refused sig-kind "certificate"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05 --alg sk-ecdsa-sha2-nistp256@openssh.com)
  y_policy "$c"; y_refused sig-mismatch "algorithm"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05 --trailing 00)
  y_policy "$c"; y_refused sig-malformed "trailing byte"
}

# Y22 an owner key is never an automated key: the bootstrap commit lists keys/owner in its own allowed_signers (beside k-good) and is
# signed by it: the policy refuses it (signers-not-distinct); the mode without --policy accepts it.
fx_Y22() {
  local c typ key rest
  fx_unsandboxed
  y_setup
  read -r typ key rest < "$CR_KEYS/owner.pub" || fail "cannot read keys/owner.pub"
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}" \
    ".check-record/allowed_signers=$(cr_signers_line k-good)\ncheck-record-test-owner namespaces=\"check-record/1\" $typ $key\n")
  y_policy "$c"
  y_refused signers-not-distinct
  y_bootstrap "$c"
  y_expect accepted
}

# Y23 the exact commit: with a replacement ref that puts an owner-signed commit in the place of the unsigned C, both modes read C's own
# bytes and reject it (item 3: no signature). A commit named by a ref instead of its object id, and a repository with a grafts file,
# are usage errors (exit 2).
fx_Y23() {
  local c s grafts
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' - "${Y_TRUST[@]}")
  s=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  cr_git -C "$REPO" replace "$c" "$s" || fail "cannot make the replacement ref"
  y_bootstrap "$c"
  y_expect rejected
  y_policy "$c"
  [ "$Y_RC" = 1 ] && grep -q '^bootstrap rejected: item 3: the commit carries no single commit signature' "$Y_OUT" ||
    fail "the policy did not read the commit's own bytes (exit $Y_RC): $(cr_tail "$Y_OUT")"
  cr_git -C "$REPO" replace -d "$c" >/dev/null || fail "cannot remove the replacement ref"
  cr_git -C "$REPO" update-ref refs/heads/boot "$s" || fail "cannot make the ref boot"
  y_usage 'a ref for --commit' --repo "$REPO" --commit boot --target "$R0" --owner-signers "$FX/owner.signers" --policy qargi-owner \
    --principal check-record-test-owner --application ssh:qargi-owner
  y_policy "$s"
  y_accepted 'type=ssh-ed25519 '
  grafts=$(cr_git -C "$REPO" rev-parse --path-format=absolute --git-path info/grafts) || fail "cannot find the grafts file"
  mkdir -p "${grafts%/*}" && printf '%s\n' "$s" > "$grafts" || fail "cannot write the grafts file"
  y_usage 'a grafts file' --repo "$REPO" --commit "$s" --target "$R0" --owner-signers "$FX/owner.signers" --policy qargi-owner \
    --principal check-record-test-owner --application ssh:qargi-owner
}

# Y24 usage: another policy name, --principal or --application without --policy, --policy without either, and a principal that is a
# pattern: exit 2.
fx_Y24() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  set -- --repo "$REPO" --commit "$c" --target "$R0" --owner-signers "$FX/owner.signers"
  y_usage 'another policy' "$@" --policy other --principal check-record-test-owner --application ssh:qargi-owner
  y_usage '--principal alone' "$@" --principal check-record-test-owner
  y_usage '--application alone' "$@" --application ssh:qargi-owner
  y_usage 'no --application' "$@" --policy qargi-owner --principal check-record-test-owner
  y_usage 'no --principal' "$@" --policy qargi-owner --application ssh:qargi-owner
  y_usage 'a pattern principal' "$@" --policy qargi-owner --principal 'check-record-*' --application ssh:qargi-owner
}

# ---- the pins of the policy (rev 3 D9) ------------------------------------------------------------------------------------------

# Y25 a pinned commit after its key was retired: Y08's commit (keys/owner) with an empty pins file, and one of blank lines, is decided by
# its signature (accepted, as without --pins). With the owner's line removed (the file lists another key) it is refused (sig-key), and
# accepted when its full id is pinned; with the line's valid-before passed it is refused (sig-expired), and accepted when pinned.
fx_Y25() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  y_pins
  y_pinned "$c"
  y_accepted 'type=ssh-ed25519 '
  y_pins '' ' ' $'\t' ''
  y_pinned "$c"
  y_accepted 'type=ssh-ed25519 '
  y_signers "$(y_line sk-ecdsa)"
  y_pins
  y_pinned "$c"
  y_refused sig-key "the line removed, no pin"
  y_pins '' "$c" ''
  y_pinned "$c"
  y_pin_accepted "$c" "the line removed, the commit pinned"
  y_signers "$(y_line software ssh:qargi-owner '' 'namespaces="git",valid-before="20000101"')"
  y_policy "$c"
  y_refused sig-expired "valid-before passed, no --pins"
  y_pinned "$c"
  y_pin_accepted "$c" "valid-before passed, the commit pinned"
}

# Y26 a pin does not lift items 1 and 2: a pinned owner-signed commit that also changes tracked.txt is rejected at item 2, and a pinned
# owner-signed commit on B0, whose tree already holds a trust set, at item 1. The path names of item 2's line are the subject's data: one
# that holds a newline and a runner's command is printed escaped (ascii()), so the rejection stays one line and no line starts with ::.
fx_Y26() {
  local c d e nl=$'\n'
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}" 'tracked.txt=changed\n')
  d=$(y_commit "$B0" 'bootstrap the trust set again' "$KEYDIR/owner" "${Y_TRUST[@]}" \
    ".check-record/allowed_signers=$(cr_signers_line k-good)\n$(cr_signers_line k-other)\n")
  e=$(y_commit "$R0" 'bootstrap the trust set, and a name' "$KEYDIR/owner" "${Y_TRUST[@]}" "x$nl::error::forged=y\n")
  y_pins "$c" "$d" "$e"
  y_pinned "$c"
  [ "$Y_RC" = 1 ] && grep -q '^bootstrap rejected: item 2: ' "$Y_OUT" || fail "a pinned commit that changes more: not rejected at item 2 (exit $Y_RC): $(cr_tail "$Y_OUT")"
  y_pinned "$e"
  { [ "$Y_RC" = 1 ] && [ "$(wc -l < "$Y_OUT")" = 1 ] && grep -qF "A 'x\\n::error::forged')" "$Y_OUT" && ! grep -q '^::' "$Y_OUT"; } ||
    fail "a path name with a newline: not rejected at item 2 on one line with the name escaped (exit $Y_RC): $(cr_tail "$Y_OUT")"
  y_pinned "$d"
  [ "$Y_RC" = 1 ] && grep -q '^bootstrap rejected: item 1: ' "$Y_OUT" || fail "a pinned commit on a trust set: not rejected at item 1 (exit $Y_RC): $(cr_tail "$Y_OUT")"
}

# Y27 a pin is of one commit: A and B each establish the trust set on R0, both signed by keys/owner, whose line is then removed. A is
# pinned and accepted; B is refused (sig-key). With a replacement ref that shows A in B's place, B is still read as itself and refused.
fx_Y27() {
  local a b
  fx_unsandboxed
  y_setup
  a=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  b=$(y_commit "$R0" 'bootstrap the trust set, later' "$KEYDIR/owner" "${Y_TRUST[@]}")
  y_signers "$(y_line sk-ecdsa)"
  y_pins "$a"
  y_pinned "$a"
  y_pin_accepted "$a" "the pinned commit"
  y_pinned "$b"
  y_refused sig-key "another commit than the pinned one"
  cr_git -C "$REPO" replace "$b" "$a" || fail "cannot make the replacement ref"
  y_pinned "$b"
  y_refused sig-key "the pinned commit shown in its place by a replacement ref"
  cr_git -C "$REPO" replace -d "$b" >/dev/null || fail "cannot remove the replacement ref"
}

# Y28 what a pins file holds: beside the full id of the commit, an abbreviated id, an id of the other object format (64 hex digits in
# this sha1 repository), a pattern, a comment, an id in upper case, with white space around it or with a CR line end is a usage error
# (exit 2); so are --pins without --policy and a pins file that does not exist.
fx_Y28() {
  local c bad
  fx_unsandboxed
  y_setup
  [ "$(cr_git -C "$REPO" rev-parse --show-object-format)" = sha1 ] || fail "the fixture repository is not sha1"
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  set -- --repo "$REPO" --commit "$c" --target "$R0" --owner-signers "$FX/owner.signers" --policy qargi-owner --principal check-record-test-owner \
    --application ssh:qargi-owner --pins "$FX/pins"
  for bad in "${c:0:12}" "${c:0:39}" "$(sha256_str "$c")" "${c:0:30}*" '*' '# the bootstrap' "$c # the bootstrap" \
             "$(printf '%s' "$c" | tr a-f A-F)" " $c" "$c " "$c"$'\r'; do
    y_pins "$c" "$bad"
    y_usage "the pin '$bad'" "$@"
  done
  y_pins "$c"
  y_usage '--pins without --policy' --repo "$REPO" --commit "$c" --target "$R0" --owner-signers "$FX/owner.signers" --pins "$FX/pins"
  rm -f "$FX/pins" || fail "cannot remove the pins file"
  y_usage 'a pins file that does not exist' "$@"
}

# ---- ERRATA.md E4 --------------------------------------------------------------------------------------------------------------------

# Y29 (E4 condition 1) an env id is no `.` or `..`: a bootstrap commit whose envs lists either is rejected (item 2, an invalid trust
# file), and the ci mode takes neither as --env.
fx_Y29() {
  local c id
  fx_unsandboxed
  y_setup
  for id in . ..; do
    c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}" ".check-record/envs=none\n$id\n")
    y_bootstrap "$c"
    y_expect rejected
    grep -q '^bootstrap rejected: item 2: ' "$Y_OUT" || fail "the env id '$id' is not rejected by item 2: $(cr_tail "$Y_OUT")"
    python3 -I "$CR_VERIFY" ci --repo "$REPO" --commit "$S1" --target "$B0" --digest "$SHA_NONE" --env "$id" --require-objects >"$FX/y-ci.out" 2>&1 </dev/null
    RC=$?
    expect_eq "$RC" 2 "the exit of the ci mode with --env $id"
  done
}

# Y30 (E4 condition 3) the mode without --policy reads the objects as stored too: an unsigned bootstrap commit is rejected although a
# replacement ref shows the owner-signed one in its place, and a graft file is a usage error.
fx_Y30() {
  local a b grafts
  fx_unsandboxed
  y_setup
  a=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  b=$(y_commit "$R0" 'bootstrap the trust set, unsigned' - "${Y_TRUST[@]}")
  cr_git -C "$REPO" replace "$b" "$a" || fail "cannot make the replacement ref"
  y_bootstrap "$b"
  y_expect rejected
  y_bootstrap "$a"
  y_expect accepted
  grafts=$(cr_git -C "$REPO" rev-parse --path-format=absolute --git-path info/grafts) || fail "cannot find the graft file"
  mkdir -p "${grafts%/*}" && printf '%s %s\n' "$a" "$R0" > "$grafts" || fail "cannot write the graft file"
  y_usage 'a graft file' --repo "$REPO" --commit "$a" --target "$R0" --owner-signers "$FX/owner.signers"
  rm -f "$grafts"
}

# Y31 (E4 condition 5) a submodule that .gitmodules hides: the parent R1 has a .gitmodules whose entry for `sub` says `ignore = all`, and
# it is checked out. The bootstrap commit adds the three trust files and a submodule (mode 160000) at `sub`, signed by the owner key.
# Item 2 rejects it without --policy, with it, and with the commit pinned; the same commit without the submodule is accepted.
fx_Y31() {
  local r1 c g t idx=$FX/y-index gm='[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = all\n'
  fx_unsandboxed
  y_setup
  r1=$(mkc "$REPO" "$R0" 'a submodule entry, no submodule' ".gitmodules=$gm") || fail "cannot make R1"
  cr_git -C "$REPO" checkout -q --detach "$r1" || fail "cannot check out R1"
  c=$(y_commit "$r1" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  y_bootstrap "$c"
  y_expect accepted
  rm -f "$idx"
  t=$(GIT_INDEX_FILE=$idx cr_git -C "$REPO" read-tree "$c" &&
    GIT_INDEX_FILE=$idx cr_git -C "$REPO" update-index --add --cacheinfo "160000,$S1,sub" &&
    GIT_INDEX_FILE=$idx cr_git -C "$REPO" write-tree) || fail "cannot make the tree with a submodule"
  g=$(cr_git -C "$REPO" -c gpg.format=ssh -c "user.signingkey=$KEYDIR/owner" commit-tree -S "$t" -p "$r1" -m 'bootstrap the trust set' 2>"$FX/y-sign.err") ||
    fail "cannot sign the commit with a submodule: $(cr_tail "$FX/y-sign.err")"
  [ "$(cr_git -C "$REPO" diff-tree -r --name-only "$r1" "$g" | grep -c '^sub$')" = 0 ] || fail "the setup does not hide the submodule from a plain comparison"
  y_bootstrap "$g"
  y_expect rejected
  grep -q "^bootstrap rejected: item 2: .*A 'sub'" "$Y_OUT" || fail "item 2 does not name the submodule: $(cr_tail "$Y_OUT")"
  y_policy "$g"
  y_expect rejected
  y_pins "$g"
  y_pinned "$g"
  y_expect rejected
}

# Y32 (E4 condition 11) the bootstrap commit lands on the target: C is signed by the owner on R1, an ungated child of R0. With the target
# R0 item 1 rejects it (R1 would land with it), and so it does when the branch has moved on past R1. The same holds under the policy and
# for a pinned commit. With the target R1 it is accepted.
fx_Y32() {
  local r1 r2 c
  fx_unsandboxed
  y_setup
  r1=$(mkc "$REPO" "$R0" 'not gated' 'evil.txt=evil\n') && r2=$(mkc "$REPO" "$r1" 'the branch moved on' 'more.txt=more\n') || fail "cannot make the commits"
  c=$(y_commit "$r1" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  y_pins "$c"
  for Y_TARGET in "$R0" "$r2" "$c"; do
    y_bootstrap "$c"
    y_expect rejected
    grep -q "^bootstrap rejected: item 1: the commit's one parent $r1 is not the target $Y_TARGET" "$Y_OUT" || fail "item 1 does not name the target: $(cr_tail "$Y_OUT")"
    y_policy "$c"
    y_expect rejected
    y_pinned "$c"
    y_expect rejected
  done
  Y_TARGET=$r1
  y_bootstrap "$c"
  y_expect accepted
  y_policy "$c"
  y_expect accepted
  y_pinned "$c"
  y_expect accepted
}

# Y33 (E4 condition 11) --target is required: a call without it, or with one that is no commit, is a usage error with no decision, with and
# without --policy.
fx_Y33() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  set -- --repo "$REPO" --commit "$c" --owner-signers "$FX/owner.signers"
  y_usage 'no --target' "$@"
  grep -q -e '--target is missing' "$FX/y-usage.out" || fail "the message does not name --target: $(cr_tail "$FX/y-usage.out")"
  y_usage 'an empty --target' "$@" --target ''
  y_usage 'a target that is no commit' "$@" --target refs/heads/no-such-branch
  y_usage 'no --target under the policy' "$@" --policy qargi-owner --principal check-record-test-owner --application ssh:qargi-owner
  grep -q -e '--target is missing' "$FX/y-usage.out" || fail "the message does not name --target: $(cr_tail "$FX/y-usage.out")"
}

# Y34 (E4 condition 13) a first trust set that lists no signer, no env or no profile but none is no valid one: the owner's signature or a pin
# would put a set in place under which nothing can be gated for CI, and which no later bootstrap commit can replace.
fx_Y34() {
  local c i
  fx_unsandboxed
  y_setup
  for i in "allowed_signers=" "allowed_signers=# nobody\n" "envs=# none\n" "sandbox_profiles=" "sandbox_profiles=none $SHA_NONE\n"; do
    c=$(y_commit "$R0" "bootstrap without ${i%%=*}" "$KEYDIR/owner" "${Y_TRUST[@]}" ".check-record/$i")
    y_bootstrap "$c"
    y_expect rejected
    grep -q "^bootstrap rejected: item 2: .check-record/${i%%=*} lists no " "$Y_OUT" || fail "item 2 does not name ${i%%=*}: $(cr_tail "$Y_OUT")"
    y_policy "$c"
    y_expect rejected
    y_pins "$c"
    y_pinned "$c"
    y_expect rejected
  done
}

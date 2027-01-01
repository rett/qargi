# shellcheck shell=bash source=../lib.sh
# Group Y of the check-record/1 suite: the bootstrap rule (spec 10.4) and the qargi-owner policy (ERRATA.md E2, E4). y_* helpers are used only here.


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
# y_commit PARENT MESSAGE SIGNING_KEY|- [PATH=CONTENT]...: prints the oid; signed as git signs a commit with an ssh key.
y_commit() {
  local parent=$1 msg=$2 key=$3 c; shift 3
  c=$(mkc "$REPO" "$parent" "$msg" "$@") || fail "cannot make the commit $msg"
  if [ "$key" = - ]; then printf '%s\n' "$c"; return 0; fi
  cr_git -C "$REPO" -c gpg.format=ssh -c "user.signingkey=$key" commit-tree -S "$(treeof "$c")" -p "$parent" -m "$msg" 2>"$FX/y-sign.err" ||
    fail "cannot sign the commit $msg: $(cr_tail "$FX/y-sign.err")"
}

y_target() {
  if [ -n "${Y_TARGET:-}" ]; then printf '%s' "$Y_TARGET"; else cr_git -C "$REPO" --no-replace-objects rev-parse -q --verify "$1^1" || printf '%s' "$1"; fi
}
# y_bootstrap COMMIT: sets Y_RC and Y_OUT; exit 2 fails the fixture.
y_bootstrap() {
  Y_OUT=$FX/y-bootstrap.out
  python3 -I "$CR_VERIFY" bootstrap --repo "$REPO" --commit "$1" --target "$(y_target "$1")" --owner-signers "$FX/owner.signers" >"$Y_OUT" 2>&1 </dev/null
  Y_RC=$?
  [ "$Y_RC" != 2 ] || fail "the bootstrap verifier could not decide (exit 2, a usage error): $(cr_tail "$Y_OUT")"
}

y_expect() {
  case $1 in
    accepted) [ "$Y_RC" = 0 ] && grep -q '^bootstrap accepted' "$Y_OUT" || fail "bootstrap: not accepted (exit $Y_RC): $(cr_tail "$Y_OUT")" ;;
    *) [ "$Y_RC" = 1 ] && grep -q '^bootstrap rejected' "$Y_OUT" || fail "bootstrap: not rejected (exit $Y_RC): $(cr_tail "$Y_OUT")" ;;
  esac
}

# y_raw_sign COMMIT SIGFILE: COMMIT with SIGFILE as its gpgsig header, written as git writes one; prints the oid.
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
# y_sk_commit KIND APPLICATION FLAGS [--namespace NS] [SKFORGE-OPTION...]: bootstrap commit on R0 signed by a test-only credential; prints the oid.
y_sk_commit() {
  local kind=$1 app=$2 flags=$3 ns=git c; shift 3
  if [ "${1:-}" = --namespace ]; then ns=$2; shift 2; fi
  c=$(y_commit "$R0" 'bootstrap the trust set' - "${Y_TRUST[@]}")
  cr_git -C "$REPO" cat-file commit "$c" > "$FX/y-payload" || fail "cannot read the commit $c"
  python3 -I "$CR_DIR/skforge.py" sign "$kind" "$app" "$ns" "$flags" 7 "$@" < "$FX/y-payload" > "$FX/y-sk.sig" 2>"$FX/y-sk.err" ||
    fail "skforge.py cannot sign: $(cr_tail "$FX/y-sk.err")"
  y_raw_sign "$c" "$FX/y-sk.sig"
}
# y_line KIND|software [APPLICATION] [PRINCIPAL] [OPTIONS]: one owner signers line.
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

y_signers() { printf '%s\n' "$@" > "$FX/owner.signers" || fail "cannot write the owner signers file"; }
# y_policy COMMIT: sets Y_RC and Y_OUT; exit 2 fails the fixture.
y_policy() {
  Y_OUT=$FX/y-policy.out
  python3 -I "$CR_VERIFY" bootstrap --repo "$REPO" --commit "$1" --target "$(y_target "$1")" --owner-signers "$FX/owner.signers" --policy qargi-owner \
    --principal check-record-test-owner --application ssh:qargi-owner >"$Y_OUT" 2>&1 </dev/null
  Y_RC=$?
  [ "$Y_RC" != 2 ] || fail "the bootstrap verifier could not decide (exit 2): $(cr_tail "$Y_OUT")"
}

y_refused() {
  [ "$Y_RC" = 1 ] && grep -q "^bootstrap rejected: item 3: policy qargi-owner: $1: " "$Y_OUT" ||
    fail "${2:+$2: }not refused with $1 (exit $Y_RC): $(cr_tail "$Y_OUT")"
}

y_accepted() {
  [ "$Y_RC" = 0 ] && grep -q "^bootstrap accepted signer=check-record-test-owner policy=qargi-owner $1" "$Y_OUT" ||
    fail "policy: not accepted as '$1' (exit $Y_RC): $(cr_tail "$Y_OUT")"
}

y_pins() {
  if [ $# -eq 0 ]; then : > "$FX/pins"; else printf '%s\n' "$@" > "$FX/pins"; fi || fail "cannot write the pins file"
}

y_pinned() {
  Y_OUT=$FX/y-policy.out
  python3 -I "$CR_VERIFY" bootstrap --repo "$REPO" --commit "$1" --target "$(y_target "$1")" --owner-signers "$FX/owner.signers" --policy qargi-owner \
    --principal check-record-test-owner --application ssh:qargi-owner --pins "$FX/pins" >"$Y_OUT" 2>&1 </dev/null
  Y_RC=$?
  [ "$Y_RC" != 2 ] || fail "the bootstrap verifier could not decide with --pins (exit 2): $(cr_tail "$Y_OUT")"
}

y_pin_accepted() {
  [ "$Y_RC" = 0 ] && grep -qx "bootstrap accepted pinned=$1 policy=qargi-owner pins=sha256:$(sha256_file "$FX/pins")" "$Y_OUT" ||
    fail "${2:+$2: }not accepted by the pin of $1 (exit $Y_RC): $(cr_tail "$Y_OUT")"
}

y_usage() {
  local what=$1; shift
  python3 -I "$CR_VERIFY" bootstrap "$@" >"$FX/y-usage.out" 2>&1 </dev/null
  RC=$?
  [ "$RC" = 2 ] && ! grep -q '^bootstrap ' "$FX/y-usage.out" || fail "$what: exit $RC, wanted 2: $(cr_tail "$FX/y-usage.out")"
}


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

fx_Y02() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  y_bootstrap "$c"
  y_expect accepted
}

fx_Y03() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' - "${Y_TRUST[@]}")
  y_bootstrap "$c"
  y_expect rejected
}

fx_Y04() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEY" "${Y_TRUST[@]}")
  y_bootstrap "$c"
  y_expect rejected
}

fx_Y05() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}" 'tracked.txt=changed\n')
  y_bootstrap "$c"
  y_expect rejected
}

fx_Y06() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$B0" 'bootstrap the trust set again' "$KEYDIR/owner" "${Y_TRUST[@]}" \
    ".check-record/allowed_signers=$(cr_signers_line k-good)\n$(cr_signers_line k-other)\n")
  y_bootstrap "$c"
  y_expect rejected
}

fx_Y07() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}" '.check-record/envs=none\nnot an env id\n')
  y_bootstrap "$c"
  y_expect rejected
}

# --- the qargi-owner policy (ERRATA.md E2)

fx_Y08() {
  local c
  fx_unsandboxed
  y_setup
  c=$(y_commit "$R0" 'bootstrap the trust set' "$KEYDIR/owner" "${Y_TRUST[@]}")
  y_policy "$c"
  y_accepted 'type=ssh-ed25519 key=SHA256:[^ ]* flags=none signers=sha256:[0-9a-f]\{64\} (software key: no touch or PIN)$'
}

fx_Y09() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ed25519)"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  y_policy "$c"
  y_accepted 'type=sk-ssh-ed25519@openssh.com key=SHA256:[^ ]* flags=0x05 .*(touch and PIN)$'
}

fx_Y10() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ecdsa)"
  c=$(y_sk_commit sk-ecdsa ssh:qargi-owner 0x05 --lens 33,31)
  y_policy "$c"
  y_accepted 'type=sk-ecdsa-sha2-nistp256@openssh.com key=SHA256:[^ ]* flags=0x05 '
}

fx_Y11() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ecdsa)"
  c=$(y_sk_commit sk-ecdsa ssh:qargi-owner 0x85 --lens 31,33)
  y_policy "$c"
  y_accepted 'type=sk-ecdsa-sha2-nistp256@openssh.com key=SHA256:[^ ]* flags=0x85 .*(touch and PIN)$'
}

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

fx_Y14() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ed25519 ssh:qargi-grant)"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-grant 0x05)
  y_policy "$c"
  y_refused sig-application
}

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

fx_Y16() {
  local c
  fx_unsandboxed
  y_setup
  y_signers "$(y_line sk-ecdsa)" "$(y_line software)"
  c=$(y_sk_commit sk-ed25519 ssh:qargi-owner 0x05)
  y_policy "$c"
  y_refused sig-key
}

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

# --- the pins of the policy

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

# --- ERRATA.md E4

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

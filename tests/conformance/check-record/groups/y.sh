# shellcheck shell=bash source=../lib.sh
# Group Y of the check-record/1 conformance suite: the bootstrap rule (spec 10.4), fixtures-plan section 15. The rule is applied by
# CI, so these fixtures run the reference verifier in bootstrap and ci modes; Y01 also uses the implementation, to write the pass
# that CI must refuse.
#
# R0 is a root commit with no .check-record/ entry. The owner key is keys/owner (copied to the scratch keys directory at mode 0600,
# since ssh-keygen refuses a private key that others can read), and the owner signers file is keys/owner.signers, copied out of the
# repository (spec 10.4 item 3: CI holds it outside the repository). A bootstrap commit is signed as git signs a commit with an
# ssh key (gpg.format ssh, namespace git), which is what the verifier's bootstrap mode checks.
# The ci call passes --require-objects (rev 3 delta D4). Helper functions are named y_* and only used here.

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
# y_bootstrap COMMIT: the verifier's bootstrap decision on COMMIT with the owner signers file. Sets Y_RC and Y_OUT (a file); a
# verifier that cannot decide (exit 2) fails the fixture.
y_bootstrap() {
  Y_OUT=$FX/y-bootstrap.out
  python3 -I "$CR_VERIFY" bootstrap --repo "$REPO" --commit "$1" --owner-signers "$FX/owner.signers" >"$Y_OUT" 2>&1 </dev/null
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

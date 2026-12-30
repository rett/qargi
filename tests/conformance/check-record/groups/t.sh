# shellcheck shell=bash source=../lib.sh
# Group T of the check-record/1 conformance suite: the trust set and profiles (spec 6.4, 10.3; fixtures-plan section 11).
#
# Unless a fixture says otherwise the call is run on SZ, whose base BZ lists the scratch-path profiles of group Z (mkz), with the
# checks file "a true". A refused call is exit 2 with no status line and no ledger change (no directory, no log, no lock). The
# profiles a fixture writes are listed, when the row says "listed", in TB, a child of BZ whose sandbox_profiles is BZ's plus their
# lines; TS is a child of TB. Every expected result is read from the spec, never from an implementation.

# ---- helpers of group T ---------------------------------------------------------------------------------------------------------------

# t_setup: the repository with BZ and SZ, and the checks file "a true".
t_setup() {
  mkfixrepo
  mkz || fail "mkz failed"
  mkchecks 'a true\n'
}
# t_list ID SHA [ID SHA]...: TB, a child of BZ whose allowlist is BZ's plus these lines, and TS, a child of TB.
t_list() {
  local lines
  lines=$(cr_git -C "$REPO" show "$BZ:.check-record/sandbox_profiles") || fail "cannot read the allowlist of BZ"
  while [ $# -ge 2 ]; do lines+=$'\n'"$1 $2"; shift 2; done
  TB=$(mkc "$REPO" "$BZ" 'base listing more profiles' ".check-record/sandbox_profiles=$lines\n") || fail "cannot make the base TB"
  TS=$(mkc "$REPO" "$TB" 'subject t' 'st.txt=subject t\n') || fail "cannot make the subject TS"
}
# t_b0_with FILE=CONTENT...: a child of B0 with the trust files changed (as mkc), and a subject on it; prints the subject's oid.
t_b0_with() {
  local b
  b=$(mkc "$REPO" "$B0" 'base with another trust set' "$@") || return 1
  mkc "$REPO" "$b" 'subject on another trust set' 'su.txt=subject\n'
}
# t_refused LABEL ARGS...: gate run ARGS is refused: exit 2, no status line, no ledger change.
t_refused() {
  local label=$1 now; shift
  snap_ledger
  gate run "$@"
  [ "$RC" = 2 ] || fail "$label: exit $RC, wanted 2 (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  [ -z "$WORD" ] || fail "$label: a status line '$STATUS' was printed, wanted none on exit 2"
  now=$(cr_ledger_entries "$L")
  [ "$now" = "$SNAP" ] || fail "$label: the ledger changed: now [$(printf '%s' "$now" | tr '\n' ' ')]"
}
# t_profile ID OPTIONS...: profile ID OPTIONS, failing the fixture when it cannot be written; prints the sha256.
t_profile() { profile "$@" || fail "cannot write the profile $1"; }

# ---- the fixtures ---------------------------------------------------------------------------------------------------------------------

# T01 profile not on the allowlist: P/other.json is a valid profile that BZ does not list.
fx_T01() {
  t_setup
  t_profile other --pass-fix >/dev/null
  t_refused "an unlisted profile" --commit "$SZ" --checks "$CHECKS" --sandbox other
}

# T02 listed id, other sha256: P/default.json replaces the built-in with one extra ro bind; BZ lists only the built-in default.
fx_T02() {
  t_setup
  local sha
  sha=$(t_profile default --bind "ro:$HOME/tool")
  [ "$sha" != "$SHA_DEFAULT" ] || fail "the replacement default.json has the built-in sha256"
  t_refused "a default.json other than the listed one" --commit "$SZ" --checks "$CHECKS" --sandbox default
}

# T03 unknown env id: --env 0123456789ab has the valid form but is not in envs; run S1, then check S1, are both refused.
fx_T03() {
  t_setup
  t_refused "run with an unlisted env id" --commit "$S1" --checks "$CHECKS" --env 0123456789ab
  snap_ledger
  gate check --commit "$S1" --checks "$CHECKS" --env 0123456789ab
  expect_status 2 -
  expect_ledger_unchanged
}

# T04 env list missing: the base has no .check-record/envs.
fx_T04() {
  t_setup
  local s
  s=$(t_b0_with '.check-record/envs=-') || fail "cannot make the base"
  t_refused "a base without envs" --commit "$s" --checks "$CHECKS"
}

# T05 profile allowlist missing: the base has no .check-record/sandbox_profiles.
fx_T05() {
  t_setup
  local s
  s=$(t_b0_with '.check-record/sandbox_profiles=-') || fail "cannot make the base"
  t_refused "a base without sandbox_profiles" --commit "$s" --checks "$CHECKS"
}

# T06 invalid trust file: the base's sandbox_profiles holds a line with 63 hex digits.
fx_T06() {
  t_setup
  local s hex63
  hex63=$(sha256_str t06); hex63=${hex63:0:63}
  s=$(t_b0_with ".check-record/sandbox_profiles=none $SHA_NONE\ndefault $SHA_DEFAULT\nfix $SHA_FIX\nshort $hex63\n") || fail "cannot make the base"
  t_refused "a sandbox_profiles line with 63 hex digits" --commit "$s" --checks "$CHECKS"
}

# T07 none with a wrong sha256: the base lists none with another hex64 (spec 10.3 makes the file invalid).
fx_T07() {
  fx_unsandboxed
  t_setup
  local s
  s=$(t_b0_with ".check-record/sandbox_profiles=none $(sha256_str t07)\ndefault $SHA_DEFAULT\nfix $SHA_FIX\n") || fail "cannot make the base"
  t_refused "none listed with another sha256" --commit "$s" --checks "$CHECKS" --sandbox none
}

# T08 allowlist from the base, not the subject: S4 (a child of BZ) adds other to its own sandbox_profiles.
fx_T08() {
  t_setup
  local sha lines s4
  sha=$(t_profile other --pass-fix)
  lines=$(cr_git -C "$REPO" show "$BZ:.check-record/sandbox_profiles") || fail "cannot read the allowlist of BZ"
  s4=$(mkc "$REPO" "$BZ" 'subject listing other' ".check-record/sandbox_profiles=$lines\nother $sha\n") || fail "cannot make S4"
  t_refused "a profile listed only by the subject" --commit "$s4" --checks "$CHECKS" --sandbox other
}

# T09 trust override: --trust D, where D lists other beside BZ's trust set; the run passes under other.
fx_T09() {
  t_setup
  local sha d f k
  sha=$(t_profile other --pass-fix)
  d=$FX/trust
  mkdir "$d" || fail "cannot make the trust directory"
  for f in allowed_signers sandbox_profiles envs; do
    cr_git -C "$REPO" show "$BZ:.check-record/$f" > "$d/$f" || fail "cannot read $f of BZ"
  done
  printf 'other %s\n' "$sha" >> "$d/sandbox_profiles"
  # The record hooks of lib.sh read FX_TRUST: they verify against the same trust set (BZ does not list other).
  # shellcheck disable=SC2034
  FX_TRUST=$d
  gate run --commit "$SZ" --checks "$CHECKS" --sandbox other --trust "$d"
  expect_status 0 pass
  k=$(keydir "$(treeof "$SZ")" "$BZ" "$(digest "$CHECKS")" none)
  expect_file "$k/0001.pass.json" "the pass record"
  expect_eq "$(jget "$k/0001.pass.json" /runner/sandbox/id)" other "/runner/sandbox/id"
  expect_eq "$(jget "$k/0001.pass.json" /runner/sandbox/sha256)" "$sha" "/runner/sandbox/sha256"
}

# T10 profile recorded: K01 (run S1, "a true") under default; both records name the built-in default.
fx_T10() {
  mkfixrepo
  mkchecks 'a true\n'
  gate run --commit "$S1" --checks "$CHECKS" --sandbox default
  expect_status 0 pass
  local k r
  k=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none)
  for r in 0000.pending.json 0001.pass.json; do
    expect_file "$k/$r"
    expect_eq "$(jget "$k/$r" /runner/sandbox)" "{\"id\":\"default\",\"sha256\":\"$SHA_DEFAULT\"}" "/runner/sandbox of $r"
  done
}

# T11 non-canonical profile file: P/sp.json has a space after a ":", and is listed by the sha256 of those bytes.
fx_T11() {
  t_setup
  local sha
  t_profile sp --pass-fix >/dev/null
  sed -i 's/^{"binds":/{"binds": /' "$P/sp.json" || fail "cannot edit sp.json"
  ! is_canonical "$P/sp.json" || fail "sp.json is still canonical"
  sha=$(sha256_file "$P/sp.json")
  t_list sp "$sha"
  t_refused "a non-canonical profile" --commit "$TS" --checks "$CHECKS" --sandbox sp
}

# T12 pid not unshared: a listed profile whose unshare is ["ipc","net"].
fx_T12() {
  t_setup
  local sha
  sha=$(t_profile nopid --pass-fix --unshare ipc,net)
  t_list nopid "$sha"
  t_refused "a profile without pid in unshare" --commit "$TS" --checks "$CHECKS" --sandbox nopid
}

# T13 net and network disagree: network loopback with no net in unshare; and network host with net. Rev 3 D1 refuses every profile
# that asks for host network, so the second case is refused for two reasons; the expectation (exit 2) is the same under rev 2.
fx_T13() {
  t_setup
  local a b
  a=$(t_profile lonet --pass-fix --unshare ipc,pid)
  b=$(t_profile hostnet --pass-fix --network host --unshare ipc,net,pid)
  t_list lonet "$a" hostnet "$b"
  t_refused "loopback without net" --commit "$TS" --checks "$CHECKS" --sandbox lonet
  t_refused "host with net" --commit "$TS" --checks "$CHECKS" --sandbox hostnet
}

# T14 forbidden bind: listed profiles binding, each in turn, the ledger, the key's directory, the parent of $HOME, $XDG_RUNTIME_DIR and
# the real repository. Each path exists, so the refusal is the protected-path rule, not a missing bind directory.
fx_T14() {
  t_setup
  mkdir -p "$L" || fail "cannot make the ledger directory"
  local -a ids=(b-ledger b-keydir b-homeparent b-xdg b-repo)
  local -a paths=("$L" "$(dirname "$KEY")" "$(dirname "$HOME")" "$XDG_RUNTIME_DIR" "$REPO")
  local -a lines=()
  local i
  for i in "${!ids[@]}"; do
    lines+=("${ids[$i]}" "$(t_profile "${ids[$i]}" --pass-fix --bind "ro:${paths[$i]}")")
  done
  t_list "${lines[@]}"
  for i in "${!ids[@]}"; do
    t_refused "a bind of ${paths[$i]} (${ids[$i]})" --commit "$TS" --checks "$CHECKS" --sandbox "${ids[$i]}"
  done
}

# T15 bad bind paths: listed profiles with a relative path, /, a trailing /, a .. component, and two nested paths.
fx_T15() {
  t_setup
  mkdir -p "$W/rel/dir" "$FIX_CACHE/sub" || fail "cannot make the bind directories"
  local -a lines=()
  lines+=(p-rel "$(t_profile p-rel --pass-fix --bind ro:rel/dir)")
  lines+=(p-root "$(t_profile p-root --pass-fix --bind ro:/)")
  lines+=(p-slash "$(t_profile p-slash --pass-fix --bind "ro:$FIX_CACHE/")")
  lines+=(p-dotdot "$(t_profile p-dotdot --pass-fix --bind "ro:$FIX_CACHE/../cache")")
  lines+=(p-nested "$(t_profile p-nested --pass-fix --bind "ro:$FIX_CACHE" --bind "ro:$FIX_CACHE/sub")")
  t_list "${lines[@]}"
  local id
  for id in p-rel p-root p-slash p-dotdot p-nested; do
    t_refused "bad bind paths ($id)" --commit "$TS" --checks "$CHECKS" --sandbox "$id"
  done
}

# T16 none.json: P/none.json holds the built-in bytes of none; a file none.json is refused (spec 6.4).
fx_T16() {
  fx_unsandboxed
  t_setup
  local sha
  sha=$(t_profile none --network host --unshare '')
  expect_eq "$sha" "$SHA_NONE" "the sha256 of none.json"
  t_refused "a file none.json" --commit "$SZ" --checks "$CHECKS" --sandbox none
}

# T17 id differs from the file name: P/a.json whose id is b, listed under both names.
fx_T17() {
  t_setup
  local sha
  sha=$(t_profile b --pass-fix --out "$P/a.json")
  t_list a "$sha" b "$sha"
  t_refused "a.json whose id is b" --commit "$TS" --checks "$CHECKS" --sandbox a
}

# T18 unknown profile id: --sandbox nosuch with no file; also where nosuch is listed (with the sha256 of fix), so that only the
# missing file can refuse it.
fx_T18() {
  t_setup
  t_refused "an unknown profile" --commit "$SZ" --checks "$CHECKS" --sandbox nosuch
  t_list nosuch "$SHA_FIX"
  t_refused "a listed profile with no file" --commit "$TS" --checks "$CHECKS" --sandbox nosuch
}

# T19 sandbox unavailable (implementation-defined, reported and never scored). The way used here does not depend on the
# implementation: on a host without namespaces the run itself is the test; otherwise the implementation runs inside a user namespace
# that cannot make another one (bwrap --disable-userns), so no sandbox can be set up. Expected: exit 2 and no ledger change, so no
# fallback to none either (no record whose /runner/sandbox/id is none). gate_raw, because gate would skip without namespaces.
fx_T19() {
  mkfixrepo
  mkchecks 'a true\n'
  cr_probe
  local how
  if [ "$CR_NS_OK" != 1 ] && [ -z "${CR_FORCE_NS:-}" ]; then
    how="this host has no namespaces ($CR_NS_WHY)"
  elif command -v bwrap >/dev/null 2>&1 && bwrap --unshare-user --disable-userns --dev-bind / / true >/dev/null 2>&1 </dev/null; then
    GATE_IMPL="bwrap --unshare-user --disable-userns --dev-bind / / -- $GATE_IMPL"
    how="the implementation ran under bwrap --disable-userns"
  else
    unscored "no way to make namespaces unavailable here (namespaces work and bwrap --disable-userns does not)"
  fi
  snap_ledger
  cr_build_args run --commit "$S1" --checks "$CHECKS"
  gate_raw "${GA[@]}"
  expect_status 2 -
  expect_ledger_unchanged
  unscored "refused with exit 2 and no ledger change; $how"
}

# T20 none allowed when listed: B0 lists none; run S1 under none passes, records the sha256 of none, and check S1 gives pass.
fx_T20() {
  fx_unsandboxed
  mkfixrepo
  mkchecks 'a true\n'
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  expect_status 0 pass
  local k
  k=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none)
  expect_file "$k/0001.pass.json" "the pass record"
  expect_eq "$(jget "$k/0001.pass.json" /runner/sandbox/sha256)" "$SHA_NONE" "/runner/sandbox/sha256"
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

# T21 env is covered by the sha256: P/e.json with env.set X=1 is listed; the same id with X=2 replaces it and is not listed.
fx_T21() {
  t_setup
  local a b
  a=$(t_profile e --pass-fix --set X=1)
  t_list e "$a"
  b=$(t_profile e --pass-fix --set X=2)
  [ "$a" != "$b" ] || fail "the two e.json files have the same sha256"
  t_refused "an env change outside the listed sha256" --commit "$TS" --checks "$CHECKS" --sandbox e
}

# T22 forbidden env names: listed profiles that, each in turn, set HOME, set TMPDIR, set GATE_X, pass GIT_DIR, pass CHECK_RECORD_KEY,
# pass SSH_AUTH_SOCK, pass PATH, or name one variable in both pass and set. They pass no FIX_* name, so the 16-name cap plays no part.
fx_T22() {
  t_setup
  local -a ids=(e-home e-tmpdir e-gate e-gitdir e-crkey e-sshsock e-path e-both)
  local -a lines=()
  lines+=(e-home "$(t_profile e-home --set HOME=/nonexistent)")
  lines+=(e-tmpdir "$(t_profile e-tmpdir --set TMPDIR=/nonexistent)")
  lines+=(e-gate "$(t_profile e-gate --set GATE_X=1)")
  lines+=(e-gitdir "$(t_profile e-gitdir --pass GIT_DIR)")
  lines+=(e-crkey "$(t_profile e-crkey --pass CHECK_RECORD_KEY)")
  lines+=(e-sshsock "$(t_profile e-sshsock --pass SSH_AUTH_SOCK)")
  lines+=(e-path "$(t_profile e-path --pass PATH)")
  lines+=(e-both "$(t_profile e-both --pass Y --set Y=1)")
  t_list "${lines[@]}"
  local id
  for id in "${ids[@]}"; do
    t_refused "a forbidden env entry ($id)" --commit "$TS" --checks "$CHECKS" --sandbox "$id"
  done
}

# T23 too many pass-through names: a listed profile whose env.pass holds 17 names (the 16 FIX_* names and one more).
fx_T23() {
  t_setup
  local sha
  sha=$(t_profile many --pass-fix --pass EXTRA_NAME)
  expect_eq "$(jget "$P/many.json" /env/pass | python3 -I -c 'import json, sys; print(len(json.load(sys.stdin)))')" 17 "the names in env.pass"
  t_list many "$sha"
  t_refused "17 pass-through names" --commit "$TS" --checks "$CHECKS" --sandbox many
}

# T24 caller is root: only as uid 0 ("skipped otherwise"; C02 and T24 are the one exclusive pair, rev 3 D6). A sandboxed run of S1
# is refused, and run S1 under none is not refused. The first call is gate_raw: the uid refusal does not wait for namespaces.
fx_T24() {
  is_root || skip_na "skipped otherwise: T24 needs uid 0"
  mkfixrepo
  mkchecks 'a true\n'
  snap_ledger
  cr_build_args run --commit "$S1" --checks "$CHECKS"
  gate_raw "${GA[@]}"
  expect_status 2 -
  expect_ledger_unchanged
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  expect_status 0 pass
}

# T25 unusable private root: --private-root naming, each in turn, a missing directory, a file, a directory inside L and a directory
# inside the real repository's working tree.
fx_T25() {
  t_setup
  : > "$FX/afile" || fail "cannot make the file"
  mkdir -p "$L/pr" "$REPO/prdir" || fail "cannot make the directories"
  t_refused "a missing private root" --commit "$SZ" --checks "$CHECKS" --private-root "$FX/nope"
  t_refused "a private root that is a file" --commit "$SZ" --checks "$CHECKS" --private-root "$FX/afile"
  t_refused "a private root inside the ledger" --commit "$SZ" --checks "$CHECKS" --private-root "$L/pr"
  t_refused "a private root inside the real repository" --commit "$SZ" --checks "$CHECKS" --private-root "$REPO/prdir"
}

# T26 missing bind directory: a listed profile whose ro bind names a directory that does not exist.
fx_T26() {
  t_setup
  local sha
  sha=$(t_profile gonebind --pass-fix --bind "ro:$FX/missing")
  [ ! -e "$FX/missing" ] || fail "$FX/missing exists"
  t_list gonebind "$sha"
  t_refused "a bind of a missing directory" --commit "$TS" --checks "$CHECKS" --sandbox gonebind
}

# T27 every working tree of the repository is protected (ERRATA.md E4 condition 9): a private root inside a linked worktree is refused, and so
# is a listed profile that binds a directory in one, the worktree itself or the directory above it.
fx_T27() {
  t_setup
  local wt=$FX/t27/wt i
  mkdir "$FX/t27" && cr_git -C "$REPO" worktree add -q --detach "$wt" "$S1" && mkdir "$wt/dir" || fail "cannot make the linked worktree"
  t_refused "a private root inside a linked worktree" --commit "$SZ" --checks "$CHECKS" --private-root "$wt/dir"
  local -a paths=("$wt/dir" "$wt" "$FX/t27") lines=()
  for i in "${!paths[@]}"; do lines+=("wt$i" "$(t_profile "wt$i" --pass-fix --bind "ro:${paths[$i]}")"); done
  t_list "${lines[@]}"
  for i in "${!paths[@]}"; do
    t_refused "a bind of ${paths[$i]}" --commit "$TS" --checks "$CHECKS" --sandbox "wt$i"
  done
}

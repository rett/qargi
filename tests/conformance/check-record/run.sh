#!/usr/bin/env bash
# Driver of the check-record/1 conformance suite (fixtures-plan.md; README.md here). It runs the fixtures of groups/*.sh against the
# implementation named by GATE_IMPL, the command prefix that takes the verbs of spec section 13 (for example "qargi gate", or
# "sh /path/gate.sh"), and prints one line per fixture:
#   ok ID                 the fixture holds
#   skip ID: why          it could not run here
#   not ok ID: why        it does not hold (the last lines of its log follow, each starting with "# ")
# and, last, one of:
#   result: conformant | result: conformant without sandbox | result: not conformant (N)
# The exit status is 0 for the first two and 1 for the third; 2 is a usage error or an empty selection. "Without sandbox" is the result
# when any fixture was skipped for want of the sandbox (a capability skip; any skip in groups Z and T, and in a fixture that runs under a
# sandbox profile; see ERRATA.md): it does not qualify an implementation to write records that CI accepts.
#
# usage: run.sh [--group C,D,...] [--only ID[,ID...]] [-j N] [--list] [--selftest]
#   --group    run the fixtures of these groups (letters of fixtures-plan.md); without it, every group (all groups/*.sh must exist)
#   --only     run only these fixtures
#   -j N       run N fixtures at the same time (default 1)
#   --list     print the selected fixture ids, one per line, and exit
#   --selftest check the harness itself (oids stable, the digest and profile hashes of the spec, the engine) without GATE_IMPL
# Environment: GATE_IMPL (required, except for --list and --selftest); CR_TIMEOUT (60, seconds per fixture); CR_KILL_AFTER (5);
# CR_PASS_ENV (names of environment variables to pass through to the fixtures; the rest of the environment is dropped);
# CR_GROUPS_DIR, CR_KEYS, CR_VERIFY (where the groups, the test keys and the reference verifier are); CR_NO_HOOKS (skip the
# post-fixture hooks); CR_FORCE_NS and CR_FORCE_OVERLAY (0 or 1: override the capability probes); CR_SCRATCH_BASE (where the
# per-fixture scratch directories are made, default $TMPDIR or /tmp).
set -u
CR_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export CR_DIR
# shellcheck source=lib.sh
. "$CR_DIR/lib.sh"

ALL_GROUPS="C D K R P W G L S T Z N O Y V M X Q"
UNSCORED=" P04 T19 X05 "      # reported, never scored (fixtures-plan section 19)
NA_SKIPS=" C02 T24 "          # skipped by design for one kind of uid ("skipped as root", "skipped otherwise"): never a sandbox skip
GROUPS_DIR=${CR_GROUPS_DIR:-$CR_DIR/groups}
TIMEOUT=${CR_TIMEOUT:-60}
KILL_AFTER=${CR_KILL_AFTER:-5}
RES=

drv_usage() { sed -n '/^# usage:/,/^# Environment:/p' "$CR_DIR/run.sh" | sed 's/^# \{0,1\}//' | sed '$d' >&2; }
drv_die() { echo "run.sh: $*" >&2; exit 2; }
drv_group_file() { local g=$1; printf '%s/%s.sh' "$GROUPS_DIR" "${g,,}"; }

# drv_load_group LETTER: sets GROUP_IDS to the fixture ids defined by groups/<letter>.sh, sorted bytewise. The file is sourced in a
# subshell (after lib.sh) and must only define functions: anything it prints is an error. Returns 2 after printing the reason.
drv_load_group() {
  local g=$1 f names err n id rc
  GROUP_IDS=()
  f=$(drv_group_file "$g")
  err=$RES/load.$g
  # shellcheck disable=SC1090
  names=$( ( . "$CR_DIR/lib.sh" && . "$f" >"$err" 2>&1 && compgen -A function ) 2>>"$err" ); rc=$?
  if [ "$rc" != 0 ] || [ -s "$err" ]; then
    echo "run.sh: $f does not load cleanly (it must only define functions): $(head -n 3 "$err" | tr '\n' ' ')" >&2
    return 2
  fi
  for n in $names; do
    case $n in
      fx_[A-Za-z][0-9]*)
        id=${n#fx_}
        [[ $id =~ ^[A-Z][0-9]{2}[a-z]?$ ]] || { echo "run.sh: $f: the function $n is not named fx_<ID> (a letter, two digits, an optional lower-case letter)" >&2; return 2; }
        [ "${id:0:1}" = "$g" ] || { echo "run.sh: $f: the fixture $id does not belong to group $g" >&2; return 2; }
        GROUP_IDS+=("$id") ;;
    esac
  done
  [ "${#GROUP_IDS[@]}" -gt 0 ] || return 0
  mapfile -t GROUP_IDS < <(printf '%s\n' "${GROUP_IDS[@]}" | LC_ALL=C sort)
}

# ---- one fixture, in its own process ---------------------------------------------------------------------------------------------

# drv_fixture ID SCRATCH RESULTFILE: runs inside "run.sh --fixture", in a fresh bash that is the leader of its own session.
drv_fixture() {
  local id=$1 scr=$2 rc f
  CR_RESFILE=$3; FX_ID=$id; FX_PID=$$
  export CR_RESFILE FX_ID FX_PID
  trap 'exit 143' TERM
  trap 'exit 130' INT
  echo "$$" > "$scr/.sid"
  f=$(drv_group_file "${id:0:1}")
  # shellcheck disable=SC1090
  . "$f" || fail "cannot load $f"
  declare -F "fx_$id" >/dev/null || fail "no function fx_$id in $f"
  fx_init "$scr"
  "fx_$id"; rc=$?
  [ "$rc" = 0 ] || fail "the fixture returned status $rc without calling fail (its last command failed)"
  fx_hooks
  fx_result ok - ""
  exit 0
}

# drv_job ID: run one fixture under a timeout, in its own session; print its line; leave the class of the result in $RES/ID.sum.
drv_job() {
  local id=$1 scr res log rc sid state kind text line grp p
  scr=$(mktemp -d "$SCRATCH_BASE/crfx.$id.XXXXXX") || { printf 'not ok %s: cannot make a scratch directory under %s\n' "$id" "$SCRATCH_BASE"; echo notok > "$RES/$id.sum"; return; }
  res=$RES/$id.res; log=$RES/$id.log
  echo "$scr" > "$RES/$id.scr"
  "${FXENV[@]}" timeout -k "$KILL_AFTER" "$TIMEOUT" setsid bash "$CR_DIR/run.sh" --fixture "$id" --scratch "$scr" --result "$res" >"$log" 2>&1 </dev/null
  rc=$?
  drv_sweep "$scr"
  if [ -s "$res" ]; then
    IFS=$'\t' read -r state kind text < "$res"
  else
    kind=-
    case $rc in
      124|137) state=notok; text="timeout: no result within $TIMEOUT s" ;;
      *) state=notok; text="the fixture ended without a result (exit $rc)" ;;
    esac
  fi
  grp=${id:0:1}
  if [[ $UNSCORED == *" $id "* ]]; then
    case $state in
      ok) line="ok $id${text:+: $text}" ;;
      skip) line="ok $id: not scored (skip: $text)" ;;
      *) line="ok $id: not scored (not ok: $text)" ;;
    esac
    echo ok > "$RES/$id.sum"
  else
    case $state in
      ok) line="ok $id${text:+: $text}"; echo ok > "$RES/$id.sum" ;;
      skip)
        line="skip $id: $text"
        case $kind in
          cap) echo skipc > "$RES/$id.sum" ;;
          plain) if [[ $NA_SKIPS == *" $id "* ]]; then echo skipn > "$RES/$id.sum"; else echo skipc > "$RES/$id.sum"; fi ;;
          plain0) if [ "$grp" = Z ] || [ "$grp" = T ]; then echo skipc > "$RES/$id.sum"; else echo skipn > "$RES/$id.sum"; fi ;;
          *) echo skipn > "$RES/$id.sum" ;;
        esac ;;
      *)
        line="not ok $id: $text"
        echo notok > "$RES/$id.sum"
        if [ -s "$log" ]; then p=$(tail -n 12 "$log" | sed 's/^/# /'); line+=$'\n'"$p"; fi ;;
    esac
  fi
  printf '%s\n' "$line"
}

# drv_sweep SCRATCH: kill what the fixture left in its session, remove what it asked to remove, remove the scratch directory.
drv_sweep() {
  local scr=$1 sid p
  sid=$(cat "$scr/.sid" 2>/dev/null) || sid=
  [ -z "$sid" ] || cr_kill_session "$sid"
  if [ -f "$scr/.cleanup" ]; then
    while IFS= read -r p; do
      case $p in /tmp/?*|/var/tmp/?*|/dev/shm/?*) rm -rf -- "$p" ;; esac
    done < "$scr/.cleanup"
  fi
  chmod -R u+rwX "$scr" 2>/dev/null || :
  rm -rf "$scr"
}

drv_abort() {
  local f
  trap '' INT TERM
  # shellcheck disable=SC2046
  kill $(jobs -p) 2>/dev/null
  if [ -n "$RES" ]; then
    for f in "$RES"/*.scr; do [ -f "$f" ] && [ -d "$(cat "$f")" ] && drv_sweep "$(cat "$f")"; done
    rm -rf "$RES"
  fi
  exit 130
}

# ---- the selftest ---------------------------------------------------------------------------------------------------------------------

drv_selftest() {
  local T bad=0 d
  T=$(mktemp -d) || drv_die "cannot make a temporary directory"
  trap 'chmod -R u+rwX "$T" 2>/dev/null; rm -rf "$T"' EXIT
  st_ok() { echo "selftest ok: $1"; }
  st_fail() { echo "selftest FAIL: $1" >&2; bad=1; }
  st_eq() { if [ "$1" = "$2" ]; then st_ok "$3"; else st_fail "$3: got '$1', wanted '$2'"; fi; }

  # the hashes of the spec
  printf '# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n' > "$T/checks"
  printf '#!/bin/sh\nexec make test\n' > "$T/run-tests.sh"
  st_eq "$(sha256_file "$T/checks")" 1c79dfe7a1e8e76f93c656fde8968a1800f711514e18567ce11d66d92cf46667 "spec 5: sha256 of the example checks file"
  st_eq "$(sha256_file "$T/run-tests.sh")" 4ce958798e7a2b471a52ec3041c1e854f38ea0a17a9ee864d9ae1fef0e767347 "spec 5: sha256 of the example pin"
  st_eq "$(digest "$T/checks" "$T/run-tests.sh")" 06615fd79b78743f733b9cacb358ddf0b4740562cfba7776a8408cfd85ad9dfb "digest.py: the worked digest of spec 5"
  printf 'x\n' > "$T/b.sh"; printf 'y\n' > "$T/a.sh"
  st_eq "$(digest "$T/checks" "$T/b.sh" "$T/a.sh")" "$(digest "$T/checks" "$T/a.sh" "$T/b.sh")" "digest.py: pin order does not matter (D02)"
  st_eq "$(python3 -I "$CR_DIR/digest.py" --bytes "$T/checks")" '{"file_sha256":"1c79dfe7a1e8e76f93c656fde8968a1800f711514e18567ce11d66d92cf46667","pins":[],"schema":"check-record/1"}' "digest.py: the canonical bytes with no pins"
  python3 -I "$CR_DIR/digest.py" "$T/nosuchfile" 2>/dev/null; st_eq "$?" 2 "digest.py: a missing file is exit 2"
  d=$T/prof; mkdir "$d"
  st_eq "$(python3 -I "$CR_DIR/profile.py" write none --network host --unshare '' --out "$d/none.json")" e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe "profile.py: none"
  st_eq "$(python3 -I "$CR_DIR/profile.py" write default --out "$d/default.json")" aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac "profile.py: default"
  st_eq "$(python3 -I "$CR_DIR/profile.py" write build --bind ro:/opt/toolchain --bind overlay:/var/cache/build --pass TZ --set LANG=C.UTF-8 --out "$d/build.json")" 24a3a036f40cea409ca9b8ce1ddba58e15a205555a601772fb181381109fe036 "profile.py: the build example of spec 6.4"
  st_eq "$(python3 -I "$CR_DIR/profile.py" write fix --pass-fix --out "$d/fix.json")" 569d11e4ea606c12f78748ccbcaf9352c45a6117594cdbc477d2d0b42c8674a3 "profile.py: the fix profile of the harness"
  st_eq "$(cat "$d/fix.json")" '{"binds":[],"env":{"pass":["FIX_CACHE","FIX_GID","FIX_GONE","FIX_HARNESS_PID","FIX_HOME","FIX_KEY","FIX_LEDGER","FIX_PORT","FIX_PROFILES","FIX_REPO","FIX_SECRET","FIX_SOCK","FIX_T1","FIX_T2","FIX_T3","FIX_UID"],"set":[]},"id":"fix","network":"loopback","schema":"check-record-sandbox/1","unshare":["ipc","net","pid"]}' "profile.py: the bytes of fix.json"
  st_eq "$(python3 -I "$CR_DIR/profile.py" builtin fix)" "$SHA_FIX" "profile.py builtin: fix"
  st_eq "$(python3 -I "$CR_DIR/profile.py" builtin none)" "$SHA_NONE" "profile.py builtin: none"
  st_eq "$(python3 -I "$CR_DIR/profile.py" builtin default)" "$SHA_DEFAULT" "profile.py builtin: default"
  python3 -I "$CR_DIR/profile.py" canonical "$d/build.json"; st_eq "$?" 0 "profile.py: a written profile is canonical"
  printf '{"a": 1}' > "$d/sp.json"; python3 -I "$CR_DIR/profile.py" canonical "$d/sp.json"; st_eq "$?" 1 "profile.py: a space after a colon is not canonical"
  # rev 3 D1: expose is in the canonical bytes only when it names a path, sorted bytewise; "expose":[] is not canonical
  python3 -I "$CR_DIR/profile.py" write fix --pass-fix --expose /tmp/z --expose /run/a --out "$d/expose.json" >/dev/null
  st_eq "$(sed 's/.*"expose":\(\[[^]]*\]\).*/\1/' "$d/expose.json")" '["/run/a","/tmp/z"]' "profile.py: expose is sorted"
  python3 -I "$CR_DIR/profile.py" canonical "$d/expose.json"; st_eq "$?" 0 "profile.py: a profile with expose is canonical"
  st_eq "$(python3 -I "$CR_DIR/profile.py" write fix --pass-fix --out "$d/fix2.json")" "$SHA_FIX" "profile.py: no --expose leaves the bytes of fix unchanged"
  case $(cat "$d/fix2.json") in *expose*) st_fail "profile.py: an empty expose is written" ;; esac
  sed 's/"env"/"expose":[],"env"/' "$d/fix.json" > "$d/empty-expose.json"
  python3 -I "$CR_DIR/profile.py" canonical "$d/empty-expose.json"; st_eq "$?" 1 "profile.py: \"expose\":[] is not canonical"
  st_eq "$(python3 -I "$CR_DIR/profile.py" write terminal --terminal)" '{"binds":[],"env":{"pass":[],"set":[]},"id":"terminal","network":"loopback","schema":"check-record-sandbox/1","terminal":"private","unshare":["ipc","net","pid"]}' "profile.py: --terminal adds the field"

  # the errata record
  ( cd "$CR_DIR" && sha256sum -c --quiet ERRATA.sha256 >/dev/null 2>&1 ); st_eq "$?" 0 "ERRATA.sha256 holds the sha256 of ERRATA.md"

  # test keys: the committed ones, or throwaway ones when the cr-verifier task has not committed them yet (the oids then differ)
  if [ ! -f "$CR_KEYS/k-good.pub" ] || [ ! -f "$CR_KEYS/k-other.pub" ]; then
    echo "selftest note: $CR_KEYS holds no test keys yet; throwaway keys are used and the oids below are not the committed ones"
    CR_KEYS=$T/keys; mkdir "$CR_KEYS"
    ssh-keygen -q -t ed25519 -N '' -C qargi-00000000000000a1 -f "$CR_KEYS/k-good" >/dev/null || st_fail "ssh-keygen"
    ssh-keygen -q -t ed25519 -N '' -C qargi-00000000000000b2 -f "$CR_KEYS/k-other" >/dev/null || st_fail "ssh-keygen"
  fi

  # mkrepo: equal oids in two runs, for both object formats, and what B0 and S1 hold
  local fmt a b hexlen re
  for fmt in sha1 sha256; do
    a=$( (mkrepo "$T/ra-$fmt" "$fmt" && mkbk && echo "$B0 $S1 $TREE_B0 $TREE_S1 $BK $SK") 2>&1 )
    b=$( (mkrepo "$T/rb-$fmt" "$fmt" && mkbk && echo "$B0 $S1 $TREE_B0 $TREE_S1 $BK $SK") 2>&1 )
    st_eq "$a" "$b" "mkrepo $fmt: two runs give equal oids"
    echo "selftest info: $fmt B0 S1 = $(echo "$a" | cut -d' ' -f1-2)"
    hexlen=40; [ "$fmt" = sha256 ] && hexlen=64
    re="^[0-9a-f]{$hexlen} [0-9a-f]{$hexlen} "
    if [[ $a =~ $re ]]; then st_ok "mkrepo $fmt: oids of the right length"; else st_fail "mkrepo $fmt: oids of the wrong length: $a"; fi
    st_eq "$(cr_git -C "$T/ra-$fmt" for-each-ref --format='%(refname)')" refs/heads/main "mkrepo $fmt: one ref, main"
    st_eq "$(cr_git -C "$T/ra-$fmt" status --porcelain)" "" "mkrepo $fmt: a clean working tree"
    st_eq "$(cr_git -C "$T/ra-$fmt" show "$(echo "$a" | cut -d' ' -f1):.check-record/envs")" "$(printf 'none\nabc123def456')" "mkrepo $fmt: B0 lists the envs"
  done
  st_eq "$(cr_git -C "$T/ra-sha1" show "$(cr_git -C "$T/ra-sha1" rev-parse main~1):.check-record/sandbox_profiles")" "$(printf 'none %s\ndefault %s\nfix %s' "$SHA_NONE" "$SHA_DEFAULT" "$SHA_FIX")" "mkrepo: B0 lists none, default and fix by the spec hashes"
  st_eq "$(cr_git -C "$T/ra-sha1" show "$(cr_git -C "$T/ra-sha1" rev-parse main~1):.check-record/allowed_signers" | cut -d' ' -f1-3)" "$(cr_signers_line k-good | cut -d' ' -f1-3)" "mkrepo: B0 lists k-good"

  # the engine, on generated groups and a stub implementation
  drv_selftest_engine "$T"
  [ "$bad" = 0 ] || { echo "selftest: FAILED" >&2; exit 1; }
  echo "selftest: all checks passed"
  exit 0
}

# drv_selftest_engine TMP: run.sh on generated groups, with a stub as the implementation.
drv_selftest_engine() {
  local T=$1 g=$1/g out rc
  mkdir -p "$g" "$T/scratch"
  cat > "$T/stub.sh" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >> "$TMPDIR/stub.args"
env > "$TMPDIR/stub.env"
case "$1" in
  run) echo "check-record/1 pass tree=aaaa base=bbbb digest=cccc env=none"; exit 0 ;;
  check) echo "check-record/1 none tree=aaaa base=root digest=cccc env=none"; exit 1 ;;
  *) echo "usage" >&2; exit 2 ;;
esac
EOF
  cat > "$T/vstub.py" <<'EOF'
import os, sys
w = os.environ.get("VSTUB_WORD", "pass")
if sys.argv[1] == "audit":
    print("audit intact 0")
    sys.exit(0)
if w == "usage":
    print("verify-record.py: a trust set that is missing", file=sys.stderr)
    sys.exit(2)
if w == "silent":
    print("check-record/1 pass tree=x")
    sys.exit(0)
print("ok 0000.pending.json" if w != "invalid" else "invalid 0000.pending.json: stub")
print("verdict " + ("pass" if w == "exit1" else w))
sys.exit(1 if w in ("invalid", "exit1") else 0)
EOF
  cat > "$g/c.sh" <<'EOF'
fx_C01() { return 0; }
fx_C02() { skip "caller is root"; }
EOF
  cat > "$g/k.sh" <<'EOF'
fx_K01() {
  mkfixrepo
  mkchecks 'a true\n'
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  expect_status 0 pass
  expect_eq "$ST_BASE" bbbb "base field"
  grep -q -- "--repo $REPO " "$FX/stub.args" || fail "--repo is not added: $(cat "$FX/stub.args")"
  grep -q -- "--ledger $L " "$FX/stub.args" || fail "--ledger is not added"
  grep -q -- "--sandbox none" "$FX/stub.args" || fail "--sandbox none is lost"
  ! grep -q -- "--sandbox fix" "$FX/stub.args" || fail "--sandbox fix is added over --sandbox none"
  ! grep -q '^GATE_SECOND_IMPL=' "$FX/stub.env" || fail "GATE_SECOND_IMPL reaches the implementation"
  ! grep -q '^GIT_CONFIG_GLOBAL=' "$FX/stub.env" || fail "GIT_CONFIG_GLOBAL reaches the implementation"
  grep -q "^HOME=$FX/home\$" "$FX/stub.env" || fail "HOME is not the scratch home"
  test -f "$FIX_SECRET" || fail "no secret.txt"
  expect_eq "${#FIX_NAMES[@]}" 16 "FIX names"
  local v; for v in "${FIX_NAMES[@]}"; do [ -n "${!v-}" ] || fail "$v is not exported"; done
  [ "$(stat -c %a "$XDG_RUNTIME_DIR")" = 700 ] || fail "XDG_RUNTIME_DIR is not 0700"
  [ "$(stat -c %a "$KEY")" = 600 ] || fail "the key is not 0600"
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 none
  grep -q -- "check --repo $REPO --ledger $L --private-root $PR --commit" "$FX/stub.args" || fail "check args: $(tail -n 1 "$FX/stub.args")"
}
fx_K02() { gate_raw frob; expect_status 2 -; }
fx_K05() {
  mkfixrepo; mkbk; mkz; mkremote
  expect_eq "$(cr_git -C "$REM" for-each-ref --format='%(refname)' | tr '\n' ' ')" "refs/heads/main refs/tags/t0 " "remote refs"
  expect_eq "$(cr_git -C "$REPO" show "$BZ:.check-record/sandbox_profiles" | wc -l | tr -d ' ')" 10 "BZ lists ten profiles"
  expect_eq "$(cr_git -C "$REPO" rev-parse "$SZ^")" "$BZ" "SZ is a child of BZ"
  expect_eq "$(cr_git -C "$REPO" rev-parse "$SK^^")" "$B0" "SK is a grandchild of B0"
  local id sha
  while read -r id sha; do
    case $id in none|default) continue ;; esac
    expect_eq "$(sha256_file "$P/$id.json")" "$sha" "the sha256 listed for $id"
  done < <(cr_git -C "$REPO" show "$BZ:.check-record/sandbox_profiles")
  expect_eq "$(jget "$P/envp.json" /env/pass | python3 -c 'import json, sys; print(len(json.load(sys.stdin)))')" 16 "envp passes 16 names"
  # rev 3 D1: net-host is not a usable profile any more; it exists so that Z15 can show that an implementation refuses it
  expect_eq "$(jget "$P/net-host.json" /network)" host "net-host asks for the host network (Z15 expects its refusal)"
  expect_eq "$(jget "$P/net-host.json" /unshare | tr -d ' \n')" '["ipc","pid"]' "net-host does not unshare the network"
  expect_eq "$(jget "$P/fix.json" /network)" loopback "fix keeps the loopback network"
  expect_eq "$(jget "$P/cache-ov.json" /binds/0/mode)" overlay "cache-ov"
  expect_eq "$(treeof "$S1")" "$TREE_S1" "treeof"
  [ -x "$HOME/tool/t.sh" ] || fail "no tool/t.sh"
}
fx_K06() {
  mkchecks 'a true\n'
  printf '{"a":{"b":[1,"x"]},"n":null}' > "$W/j.json"
  expect_eq "$(jget "$W/j.json" /a/b/1)" x "jget string"
  expect_eq "$(jget "$W/j.json" /a/b/0)" 1 "jget number"
  expect_eq "$(jget "$W/j.json" /n)" null "jget null"
  expect_eq "$(jget "$W/j.json" /a)" '{"b":[1,"x"]}' "jget object"
  jget "$W/j.json" /zz >/dev/null && fail "a missing pointer is found"
  is_canonical "$W/j.json" || fail "not canonical"
  printf '{ "a":1}' > "$W/k.json"; is_canonical "$W/k.json" && fail "a spaced file is canonical"
  expect_eq "$(keydir t b d e)" "$L/check-record-1/t/b/d/e" "keydir"
  local k; k=$(keydir t b d e); mkdir -p "$k"
  : > "$k/0000.pending.json"; : > "$k/0000.pending.json.sig"; : > "$k/lock"; : > "$k/0000.log"; : > "$k/.tmp.x"; : > "$L/check-record-1/HEAD"; : > "$L/check-record-1/append.lock"
  expect_eq "$(ledger_files | tr '\n' ' ')" "t/b/d/e/0000.pending.json t/b/d/e/0000.pending.json.sig " "ledger_files"
  snap_ledger; ( expect_ledger_unchanged ) || fail "an unchanged ledger is reported as changed"
  expect_eq "$(sha256_str abc)" ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad "sha256_str"
  listener_start net tcp "127.0.0.1:$FIX_PORT"
  bash -c "exec 3<>/dev/tcp/127.0.0.1/$FIX_PORT" || fail "cannot connect to the listener"
  count1() { [ "$(listener_count net)" = 1 ]; }
  wait_until 3 count1 || fail "the listener saw no connection"
  listener_stop net
  mkfixrepo
  gate_bg one run --commit "$S1" --checks "$CHECKS" --sandbox none
  expect_eq "$(cat "$FX/bg.one.pid")" "$BG_PID" "BG_PID"
  gate_wait one
  expect_status 0 pass
  wait_for "$FX/bg.one.out" 2 || fail "wait_for"
  alive 'no such process string here' && fail "alive finds a process that is not there"
  fx_track "/tmp/crfx-selftest-tracked"; : > "/tmp/crfx-selftest-tracked"
}
fx_K07() { local x; x=$(fail "from a subshell"); : > "$FX/reached"; }
fx_K08() { sleep 77 & return 0; }
fx_K03() { sleep 30; }
fx_K04() { fail "on purpose"; }
EOF
  cat > "$g/p.sh" <<'EOF'
fx_P04() { fail "an unscored fixture that fails"; }
fx_P05() { unscored "saw it"; }
EOF
  cat > "$g/z.sh" <<'EOF'
fx_Z01() { skip_cap "no namespaces (probe: test)"; }
fx_Z02() { fx_unsandboxed; skip "needs python3"; }
fx_Z03() { need_overlay; }
EOF
  cat > "$g/x.sh" <<'EOF'
fx_X01() { fx_unsandboxed; skip "plain skip, unsandboxed"; }
fx_X02() { mkdir -p "$L2/check-record-1/t/b/d/none"; : > "$L2/check-record-1/t/b/d/none/0000.pending.json"; }
fx_X03() { nohook all; mkdir -p "$L2/check-record-1/t/b/d/none"; : > "$L2/check-record-1/t/b/d/none/0000.pending.json"; }
EOF
  cat > "$g/v.sh" <<'EOF'
fx_V01() { mkdir -p "$L/check-record-1/t/b/d/none"; : > "$L/check-record-1/t/b/d/none/0000.pending.json"; }
EOF
  # A real ledger for the hooks against the real verify-record.py (no qargi gate: the records are written by this independent helper,
  # which signs a pending and a pass record of the subject S1 with the test key, the ledger chain and HEAD of spec 9 included).
  cat > "$T/mkrec.py" <<'EOF'
import hashlib, json, os, shutil, subprocess, sys, tempfile
ledger, keyfile, tree, base, commit, checks, sandbox_sha = sys.argv[1:8]
principal = 'qargi-00000000000000a1'
def canon(o): return json.dumps(o, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
def sha(b): return hashlib.sha256(b).hexdigest()
data = open(checks, 'rb').read()
dig = sha(canon({'file_sha256': sha(data), 'pins': [], 'schema': 'check-record/1'}))
log = b'log of the run\n'
root = os.path.join(ledger, 'check-record-1')
kd = os.path.join(root, tree, base, dig, 'none')
os.makedirs(kd)
with open(os.path.join(kd, '0000.log'), 'wb') as f:
    f.write(log)
def record(seq, result, prev):
    return {'schema': 'check-record/1', 'seq': seq, 'prev': prev, 'ledger_seq': seq, 'ledger_prev': prev, 'tree_prev': prev,
            'run_id': '%032x' % 7, 'result': result,
            'key': {'tree': tree, 'base': base, 'checks_digest': dig, 'env': 'none'},
            'subject': {'commit': commit, 'parents': [base], 'object_format': 'sha1'},
            'checks': {'file_sha256': sha(data), 'pins': [], 'ignored_paths': []},
            'steps': [{'name': 'a', 'command': 'true', 'result': 'pass' if result == 'pass' else 'not-run',
                       'exit': 0 if result == 'pass' else None, 'seconds': 1 if result == 'pass' else None, 'reason': None}],
            'failed_step': None, 'reason': None, 'ignored': [],
            'runner': {'host': 'test-host-1', 'sandbox': {'id': 'default', 'sha256': sandbox_sha},
                       'shell': 'bash -e -o pipefail -c', 'signer': principal, 'tool': 'selftest-builder/1'},
            'started': '2026-01-01T00:00:00Z', 'ended': '2026-01-01T00:00:05Z' if result == 'pass' else None,
            'log': {'sha256': sha(log), 'bytes': len(log)} if result == 'pass' else None}
prev = None
for seq, result in ((0, 'pending'), (1, 'pass')):
    name = '%04d.%s.json' % (seq, result)
    body = canon(record(seq, result, prev))
    with open(os.path.join(kd, name), 'wb') as f:
        f.write(body)
    tmp = tempfile.mkdtemp()
    msg = os.path.join(tmp, 'm')
    with open(msg, 'wb') as f:
        f.write(body)
    subprocess.run(['ssh-keygen', '-q', '-Y', 'sign', '-n', 'check-record/1', '-f', keyfile, msg], check=True)
    os.replace(msg + '.sig', os.path.join(kd, name + '.sig'))
    shutil.rmtree(tmp)
    prev = sha(body)
    with open(os.path.join(root, 'HEAD'), 'w') as f:
        f.write('%d %s %s\n' % (seq, prev, os.path.relpath(os.path.join(kd, name), root)))
print(dig)
EOF
  cat > "$g/r.sh" <<'EOF'
# r_ledger: a valid ledger in $L (a pending and a pass record of S1); sets RDIG and RKD (the key directory).
r_ledger() {
  mkfixrepo
  mkchecks 'a true\n'
  RDIG=$(python3 -I "$CR_GROUPS_DIR/../mkrec.py" "$L" "$KEY" "$TREE_S1" "$B0" "$S1" "$CHECKS" "$SHA_DEFAULT") || fail "the record helper failed"
  RKD=$(keydir "$TREE_S1" "$B0" "$RDIG" none)
  expect_file "$RKD/0001.pass.json"
}
fx_R01() { r_ledger; }
fx_R02() { r_ledger; printf ' ' >> "$RKD/0001.pass.json"; }
fx_R03() { r_ledger; rm "$L/check-record-1/HEAD"; }
fx_R04() { mkfixrepo; mkdir -p "$L/check-record-1/$TREE_S1/root/$(printf 'ab%.0s' $(seq 32))/none"; : > "$L/check-record-1/$TREE_S1/root/$(printf 'ab%.0s' $(seq 32))/none/0000.pending.json"; }
fx_R05() { r_ledger; FX_TRUST=$FX/gone-trust; }
EOF
  cat > "$g/bad.sh" <<'EOF'
echo "output at load time"
EOF
  local -a ev=(env CR_GROUPS_DIR="$g" CR_KEYS="$CR_KEYS" GATE_IMPL="sh $T/stub.sh" CR_FORCE_NS=1 CR_FORCE_OVERLAY=1 CR_SCRATCH_BASE="$T/scratch" CR_TIMEOUT=6 CR_KILL_AFTER=1 \
               GATE_SECOND_IMPL=leak CR_PASS_ENV=GATE_SECOND_IMPL CR_VERIFY="$T/vstub.py" bash "$CR_DIR/run.sh")
  st_run() { out=$("${ev[@]}" "$@" 2>"$T/stderr"); rc=$?; }

  st_run --list --group K,C
  st_eq "$(echo "$out" | tr '\n' ' ')" "C01 C02 K01 K02 K03 K04 K05 K06 K07 K08 " "--list prints the ids of the groups, sorted"
  st_run --list --only K02,C01
  st_eq "$(echo "$out" | tr '\n' ' ')" "C01 K02 " "--list --only"
  st_run --only C01 --list; st_eq "$rc" 0 "--list exits 0 without GATE_IMPL"
  st_run --group C
  st_eq "$(echo "$out" | grep -c '^ok C01$')" 1 "run: ok line"
  st_eq "$(echo "$out" | grep -c '^skip C02: caller is root$')" 1 "run: skip line"
  st_eq "$(echo "$out" | tail -n 1)" "result: conformant" "run: a skip of C02 (not applicable) leaves the result conformant"
  st_eq "$rc" 0 "run: conformant exits 0"
  st_run --only K01,K02
  st_eq "$(echo "$out" | grep -c '^ok K0[12]$')" 2 "gate and gate_raw plumbing (K01, K02)"
  [ "$(echo "$out" | grep -c '^not ok')" = 0 ] || st_fail "K01 or K02 failed: $out"
  st_run --only K05,K06
  st_eq "$(echo "$out" | grep -c '^ok K0[56]$')" 2 "the helpers of lib.sh (K05, K06)"
  [ "$(echo "$out" | grep -c '^not ok')" = 0 ] || st_fail "K05 or K06 failed: $out"
  [ ! -e "/tmp/crfx-selftest-tracked" ] || st_fail "a path given to fx_track is not removed"
  st_run --group K -j 2
  st_eq "$(echo "$out" | grep -c '^not ok K04: on purpose$')" 1 "run: a fail is a not ok line with its reason"
  st_eq "$(echo "$out" | grep -c '^not ok K03: timeout')" 1 "run: a fixture past the timeout is not ok"
  st_eq "$(echo "$out" | grep -c '^not ok K07: from a subshell$')" 1 "run: fail inside \$(...) ends the fixture with that reason"
  st_eq "$(echo "$out" | grep -c '^ok K08$')" 1 "run: a fixture that leaves a process behind is ok"
  if alive 'sleep 77'; then st_fail "a process left by a fixture is still running"; else st_ok "run: what a fixture leaves running is killed"; fi
  st_eq "$(echo "$out" | tail -n 1)" "result: not conformant (3)" "run: the count of not ok fixtures"
  st_eq "$rc" 1 "run: not conformant exits 1"
  st_run --group P
  st_eq "$(echo "$out" | grep -c '^ok P04: not scored (not ok: an unscored fixture that fails)$')" 1 "an unscored fixture never fails the run (P04)"
  st_eq "$(echo "$out" | grep -c '^ok P05: not scored: saw it$')" 1 "unscored WHY (P05)"
  st_eq "$(echo "$out" | tail -n 1)" "result: conformant" "unscored fixtures leave the result conformant"
  st_run --only Z01,Z02
  st_eq "$(echo "$out" | tail -n 1)" "result: conformant without sandbox" "a capability skip, and any skip in group Z, give conformant without sandbox"
  st_eq "$rc" 0 "conformant without sandbox exits 0"
  st_run --only X01
  st_eq "$(echo "$out" | tail -n 1)" "result: conformant" "a plain skip in an unsandboxed fixture outside Z and T does not count"
  st_run --only Z03
  st_eq "$(echo "$out" | tail -n 1)" "result: conformant" "need_overlay passes when the probes are forced to pass"
  out=$(env CR_GROUPS_DIR="$g" CR_KEYS="$CR_KEYS" GATE_IMPL=true CR_FORCE_NS=1 CR_FORCE_OVERLAY=0 bash "$CR_DIR/run.sh" --only Z03 2>&1); rc=$?
  st_eq "$(echo "$out" | grep -c '^skip Z03: bwrap cannot overlay (probe: forced by CR_FORCE_OVERLAY=0)$')" 1 "need_overlay: the skip line names the probe (R1 erratum)"
  st_eq "$(echo "$out" | tail -n 1)" "result: conformant without sandbox" "an overlay skip gives conformant without sandbox"
  st_run --only X02
  st_eq "$(echo "$out" | grep -c '^not ok X02:.*reference verifier')" 0 "hooks: a verifier that accepts the records passes the fixture"
  out=$(env VSTUB_WORD=invalid CR_PASS_ENV=VSTUB_WORD CR_GROUPS_DIR="$g" CR_KEYS="$CR_KEYS" GATE_IMPL=true CR_FORCE_NS=1 CR_FORCE_OVERLAY=1 CR_VERIFY="$T/vstub.py" bash "$CR_DIR/run.sh" --only X02,X03,V01 2>&1)
  st_eq "$(echo "$out" | grep -c '^not ok X02: the reference verifier does not accept')" 1 "hooks: an invalid verdict makes the fixture not ok"
  st_eq "$(echo "$out" | grep -c '^ok X03$')" 1 "hooks: nohook all skips them"
  st_eq "$(echo "$out" | grep -c '^ok V01$')" 1 "hooks: group V is not hooked"
  out=$(env VSTUB_WORD=usage CR_PASS_ENV=VSTUB_WORD CR_GROUPS_DIR="$g" CR_KEYS="$CR_KEYS" GATE_IMPL=true CR_FORCE_NS=1 CR_FORCE_OVERLAY=1 CR_VERIFY="$T/vstub.py" bash "$CR_DIR/run.sh" --only X02 2>&1)
  st_eq "$(echo "$out" | grep -c '^not ok X02: the reference verifier cannot check the records.*exit 2')" 1 "hooks: exit 2 of the verifier is a loud failure"
  out=$(env VSTUB_WORD=silent CR_PASS_ENV=VSTUB_WORD CR_GROUPS_DIR="$g" CR_KEYS="$CR_KEYS" GATE_IMPL=true CR_FORCE_NS=1 CR_FORCE_OVERLAY=1 CR_VERIFY="$T/vstub.py" bash "$CR_DIR/run.sh" --only X02 2>&1)
  st_eq "$(echo "$out" | grep -c "^not ok X02: the reference verifier does not accept.*verdict 'none printed'")" 1 "hooks: no verdict line is not ok"
  out=$(env VSTUB_WORD=exit1 CR_PASS_ENV=VSTUB_WORD CR_GROUPS_DIR="$g" CR_KEYS="$CR_KEYS" GATE_IMPL=true CR_FORCE_NS=1 CR_FORCE_OVERLAY=1 CR_VERIFY="$T/vstub.py" bash "$CR_DIR/run.sh" --only X02 2>&1)
  st_eq "$(echo "$out" | grep -c '^not ok X02: the reference verifier does not accept.*exit 1')" 1 "hooks: a pass verdict with exit 1 (an invalid record beside it) is not ok"
  out=$(env CR_GROUPS_DIR="$g" CR_KEYS="$CR_KEYS" GATE_IMPL=true CR_FORCE_NS=1 CR_FORCE_OVERLAY=1 CR_VERIFY="$T/absent.py" bash "$CR_DIR/run.sh" --only X02 2>&1)
  st_eq "$(echo "$out" | grep -c '^ok X02$')" 1 "hooks: a missing verify-record.py is skipped cleanly"
  # the hooks against the real verify-record.py, on a real signed ledger
  if command -v ssh-keygen >/dev/null 2>&1; then
    out=$(env -u CR_VERIFY CR_GROUPS_DIR="$g" CR_KEYS="$CR_KEYS" GATE_IMPL=true CR_FORCE_NS=1 CR_FORCE_OVERLAY=1 CR_SCRATCH_BASE="$T/scratch" bash "$CR_DIR/run.sh" --only R01,R02,R03,R04,R05 2>&1)
    st_eq "$(echo "$out" | grep -c '^ok R01$')" 1 "real verifier: a valid ledger passes the key hook and the audit"
    st_eq "$(echo "$out" | grep -c '^not ok R02: the reference verifier does not accept the records of .*verdict .invalid., exit 1')" 1 "real verifier: a damaged record is not ok (verdict invalid, exit 1)"
    st_eq "$(echo "$out" | grep -c '^not ok R03: the ledger audit reports a broken ledger (exit 1)')" 1 "real verifier: a broken ledger chain is not ok (audit exit 1)"
    st_eq "$(echo "$out" | grep -c '^not ok R04: the reference verifier cannot check the records of .*exit 2, a usage or trust error.*root key needs --trust')" 1 "real verifier: a root key without --trust is a loud failure (exit 2)"
    st_eq "$(echo "$out" | grep -c '^not ok R05: the reference verifier cannot check the records of .*exit 2')" 1 "real verifier: FX_TRUST reaches the verifier as --trust (a missing trust directory is exit 2)"
  else
    echo "selftest note: ssh-keygen is absent; the hooks are not run against the real verifier"
  fi
  st_run --only NOSUCH1; st_eq "$rc" 2 "an unknown id is a usage error"
  st_run --group Q; st_eq "$rc" 2 "a group with no file is a usage error"
  st_run --group B; st_eq "$rc" 2 "an unknown group is a usage error"
  st_run; st_eq "$rc" 2 "a full run with missing group files is a usage error"
  mkdir -p "$T/empty"; : > "$T/empty/c.sh"
  out=$(env CR_GROUPS_DIR="$T/empty" GATE_IMPL=true bash "$CR_DIR/run.sh" --group C 2>&1); rc=$?
  st_eq "$rc" 2 "an empty selection is a usage error, never a pass"
  mv "$g/bad.sh" "$g/d.sh"
  st_run --group D; st_eq "$rc" 2 "a group file that prints while loading is refused"
  out=$(env CR_GROUPS_DIR="$g" bash "$CR_DIR/run.sh" --group C 2>&1); rc=$?
  st_eq "$rc" 2 "a run without GATE_IMPL is a usage error"
  st_run --frob; st_eq "$rc" 2 "an unknown option is a usage error"
  st_run -j 0 --group C; st_eq "$rc" 2 "-j 0 is a usage error"
  st_eq "$(ls -A "$T/scratch" | wc -l | tr -d ' ')" 0 "no scratch directory is left behind, a timeout included"
}

# ---- main ----------------------------------------------------------------------------------------------------------------------

GROUP_ARG=; ONLY_ARG=; JOBS=1; LIST=0; SELFTEST=0; FIXTURE=; SCR=; RESF=
while [ $# -gt 0 ]; do
  case $1 in
    --group) [ $# -ge 2 ] || { drv_usage; exit 2; }; GROUP_ARG=$2; shift 2 ;;
    --only) [ $# -ge 2 ] || { drv_usage; exit 2; }; ONLY_ARG=$2; shift 2 ;;
    -j) [ $# -ge 2 ] || { drv_usage; exit 2; }; JOBS=$2; shift 2 ;;
    --list) LIST=1; shift ;;
    --selftest) SELFTEST=1; shift ;;
    --fixture) FIXTURE=$2; SCR=$4; RESF=$6; shift 6 ;;
    -h|--help) drv_usage; exit 0 ;;
    *) drv_usage; exit 2 ;;
  esac
done
case $JOBS in ''|*[!0-9]*|0) echo "run.sh: -j takes a number of 1 or more" >&2; exit 2 ;; esac

if [ -n "$FIXTURE" ]; then drv_fixture "$FIXTURE" "$SCR" "$RESF"; exit 0; fi
if [ "$SELFTEST" = 1 ]; then drv_selftest; fi

RES=$(mktemp -d) || drv_die "cannot make a temporary directory"
trap 'rm -rf "$RES"' EXIT

# the selection
declare -a GROUPS_SEL=() IDS=()
if [ -n "$GROUP_ARG" ]; then
  IFS=, read -r -a want <<<"${GROUP_ARG^^}"
  for g in "${want[@]}"; do
    [[ " $ALL_GROUPS " == *" $g "* ]] || drv_die "unknown group '$g' (groups: $ALL_GROUPS)"
    GROUPS_SEL+=("$g")
  done
elif [ -n "$ONLY_ARG" ]; then
  IFS=, read -r -a want <<<"$ONLY_ARG"
  for id in "${want[@]}"; do
    [[ $id =~ ^[A-Z][0-9]{2}[a-z]?$ ]] && [[ " $ALL_GROUPS " == *" ${id:0:1} "* ]] || drv_die "'$id' is not a fixture id"
    [[ " ${GROUPS_SEL[*]:-} " == *" ${id:0:1} "* ]] || GROUPS_SEL+=("${id:0:1}")
  done
else
  # shellcheck disable=SC2206
  GROUPS_SEL=($ALL_GROUPS)
fi
missing=
for g in "${GROUPS_SEL[@]}"; do
  [ -f "$(drv_group_file "$g")" ] || missing+=" ${g,,}.sh"
done
[ -z "$missing" ] || drv_die "no group file in $GROUPS_DIR:$missing"
for g in $ALL_GROUPS; do
  [[ " ${GROUPS_SEL[*]} " == *" $g "* ]] || continue
  drv_load_group "$g" || exit 2
  for id in "${GROUP_IDS[@]}"; do
    if [ -n "$ONLY_ARG" ]; then [[ ",$ONLY_ARG," == *",$id,"* ]] || continue; fi
    IDS+=("$id")
  done
done
if [ -n "$ONLY_ARG" ]; then
  for id in "${want[@]}"; do
    [[ " ${IDS[*]:-} " == *" $id "* ]] || drv_die "no fixture $id in $GROUPS_DIR"
  done
fi
[ "${#IDS[@]}" -gt 0 ] || drv_die "no fixture selected (an empty selection is never a pass)"

if [ "$LIST" = 1 ]; then printf '%s\n' "${IDS[@]}"; exit 0; fi

[ -n "${GATE_IMPL:-}" ] || drv_die "GATE_IMPL is not set (the command prefix of the implementation, for example 'qargi gate')"
SCRATCH_BASE=${CR_SCRATCH_BASE:-${TMPDIR:-/tmp}}
[ -d "$SCRATCH_BASE" ] && [ -w "$SCRATCH_BASE" ] || drv_die "$SCRATCH_BASE is not a writable directory"
for tool in git python3 ssh-keygen timeout setsid; do command -v "$tool" >/dev/null 2>&1 || drv_die "$tool is not installed"; done

cr_probe
# the environment of a fixture: nothing of the caller's but what is named here
FXENV=(env -i "PATH=$PATH" LC_ALL=C LANG=C TERM=dumb TZ=UTC "GATE_IMPL=$GATE_IMPL")
for v in $(compgen -e); do
  case $v in CR_*) FXENV+=("$v=${!v}") ;; esac
done
for v in ${CR_PASS_ENV:-}; do
  [ -n "${!v+x}" ] && FXENV+=("$v=${!v}")
done
export CR_NS_OK CR_NS_WHY CR_OVL_OK CR_OVL_WHY
FXENV+=("CR_NS_OK=$CR_NS_OK" "CR_NS_WHY=$CR_NS_WHY" "CR_OVL_OK=$CR_OVL_OK" "CR_OVL_WHY=$CR_OVL_WHY")

trap drv_abort INT TERM
echo "# ${#IDS[@]} fixtures, GATE_IMPL=$GATE_IMPL, namespaces: $([ "$CR_NS_OK" = 1 ] && echo yes || echo "no ($CR_NS_WHY)"), overlay: $([ "$CR_OVL_OK" = 1 ] && echo yes || echo "no ($CR_OVL_WHY)")"
case " ${GROUPS_SEL[*]} " in *" W "*) [ -z "$ONLY_ARG" ] && echo "# W17 withdrawn: the private clone runs no filter driver (R15); the infrastructure case is N04" ;; esac

running=0
for id in "${IDS[@]}"; do
  while [ "$running" -ge "$JOBS" ]; do wait -n; running=$((running - 1)); done
  drv_job "$id" &
  running=$((running + 1))
done
wait

nok=0; nskipc=0; nskipn=0; nbad=0; skipids=
for id in "${IDS[@]}"; do
  case $(cat "$RES/$id.sum" 2>/dev/null) in
    ok) nok=$((nok + 1)) ;;
    skipc) nskipc=$((nskipc + 1)); skipids+=" $id" ;;
    skipn) nskipn=$((nskipn + 1)) ;;
    *) nbad=$((nbad + 1)) ;;
  esac
done
echo "# $nok ok, $((nskipc + nskipn)) skipped, $nbad not ok"
[ "$nskipc" = 0 ] || echo "# sandbox skips ($nskipc):$skipids"
if [ "$nbad" -gt 0 ]; then
  echo "result: not conformant ($nbad)"; exit 1
elif [ "$nskipc" -gt 0 ]; then
  echo "result: conformant without sandbox"; exit 0
fi
echo "result: conformant"
exit 0

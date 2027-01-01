# Group Z: the sandbox (spec 6.4, ERRATA.md E1, E4 condition 9 and E5 condition 2). The fixtures run on SZ, whose trust set lists the profiles of mkz.
# A host without namespaces or overlays skips them (need_ns, need_overlay): that is never not ok.
# shellcheck shell=bash source=../lib.sh

z_setup() {
  need_ns
  mkfixrepo
  mkz || fail "mkz failed"
}
# verbatim, no printf %b
z_checks() { CHECKS=$W/checks; printf '%s\n' "$@" > "$CHECKS"; }

z_pin() { printf '%s/%s' "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" "$1"; }

z_key() {
  local commit=$1 base=$2; shift 2
  K=$(keydir "$(treeof "$commit")" "$base" "$(digest "$CHECKS" "$@")" none)
}

z_run() {
  local a prev=
  local -a pins=()
  for a in "$@"; do [ "$prev" = --pin ] && pins+=("$a"); prev=$a; done
  z_key "$SZ" "$BZ" "${pins[@]}"
  gate run --commit "$SZ" --checks "$CHECKS" "$@"
}

z_passed() {
  [ "$RC" = 0 ] && [ "$WORD" = pass ] || fail "$1: exit $RC, status '${STATUS:--}', wanted exit 0 and pass (stderr: $(cr_tail "$ERR"))"
  [ -f "$K/0001.pass.json" ] || fail "$1: no pass record $K/0001.pass.json"
}
# LABEL REASON: sets REC to the fail record
z_failed() {
  [ "$RC" = 1 ] && [ "$WORD" = fail ] || fail "$1: exit $RC, status '${STATUS:--}', wanted exit 1 and fail (stderr: $(cr_tail "$ERR"))"
  REC=$K/0001.fail.json
  [ -f "$REC" ] || fail "$1: no fail record $REC (the key directory holds: $(ls "$K" 2>/dev/null | tr '\n' ' '))"
  [ "$(jget "$REC" /reason)" = "$2" ] || fail "$1: /reason is '$(jget "$REC" /reason)', wanted $2"
  [ "$(jget "$REC" /failed_step)" = a ] || fail "$1: /failed_step is '$(jget "$REC" /failed_step)', wanted a"
}

z_refused() {
  local now
  [ "$RC" = 2 ] || fail "$1: exit $RC, wanted 2 (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  [ -z "$WORD" ] || fail "$1: a status line '$STATUS' was printed, wanted none on exit 2"
  now=$(cr_ledger_entries "$L")
  [ "$now" = "$SNAP" ] || fail "$1: the ledger changed: now [$(printf '%s' "$now" | tr '\n' ' ')]"
}

z_state() {
  ( cd "$1" && find . -printf '%y %m %s %p\n' | LC_ALL=C sort && find . -type f -exec sha256sum {} + | LC_ALL=C sort )
}

z_dead() { ! alive "$1"; }

z_gone() { wait_until 2 z_dead "$1" || fail "a '$1' process is alive after the call"; }

z_private_root_empty() {
  [ -z "$(ls -A "$PR")" ] || fail "$1: the private root still holds: $(ls -A "$PR" | tr '\n' ' ')"
}
# OPEN is a directory outside the areas that a step never sees, so that only a rule of its own can hide what lies there; OPEN_HERE is its path for the
# fixture. Z_VIEW is the command prefix that enters the mount namespace where the implementation finds OPEN, when there is one.
z_open_dir() {
  local d
  OPEN=$FX OPEN_HERE=$FX Z_VIEW=()
  z_hidden_area "$FX" || return 0
  if [ -w "$CR_DIR" ] && ! z_hidden_area "$CR_DIR"; then
    OPEN=$(mktemp -d "$CR_DIR/.crfx-z.XXXXXX") || skip "cannot make a directory in $CR_DIR"
    OPEN_HERE=$OPEN
    z_remove_at_exit "$OPEN"
    return 0
  fi
  mkdir "$FX/open" || fail "cannot make $FX/open"
  for d in /mnt /media /srv /var/local /usr/local/src; do
    # not over a mount: a bwrap below 0.13 leaves a covered one read-write, and the implementation then has to refuse the run
    { [ -d "$d" ] && [ ! -L "$d" ] && [ -z "$(ls -A "$d" 2>&1)" ] && ! z_hidden_area "$d" && ! grep -q " $d " /proc/self/mountinfo; } || continue
    printf '#!/bin/bash\nexec bwrap --dev-bind / / --bind %q %q "$@"\n' "$FX/open" "$d" > "$W/z-view"
    # the implementation makes its sandbox inside this view: a machine that cannot nest one cannot take this way
    bash "$W/z-view" bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / --proc /proc --dev /dev true >/dev/null 2>&1 || continue
    OPEN=$d OPEN_HERE=$FX/open Z_VIEW=(bash "$W/z-view") GATE_IMPL="bash $W/z-view $GATE_IMPL"
    return 0
  done
  skip "no directory that a step could see can be had: the scratch directory and $CR_DIR lie in areas that are hidden anyway or are not writable, and none can be mounted elsewhere"
}
# for a PATH outside the scratch directory; at the exit of the fixture's shell, after the hooks, so a ledger there is still checked
z_remove_at_exit() {
  printf '%s\n' "$1" >> "$FX/z.remove"
  trap z_remove_now EXIT
}
z_remove_now() {
  local p
  [ -f "$FX/z.remove" ] || return 0
  while IFS= read -r p; do
    [ -n "$p" ] || continue
    chmod -R u+rwX "$p" 2>/dev/null
    rm -rf -- "$p"
  done < "$FX/z.remove"
}
# what the user database gives, whatever $HOME says
z_account_home() { python3 -I -c 'import os, pwd; print(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))' 2>/dev/null; }
# PATH [HOME]: the areas that the view hides whatever the protected paths are; HOME "" leaves the home directory out
z_hidden_area() {
  local p a r
  p=$(readlink -m "$1")
  for a in "$HOME" /tmp /var/tmp /dev/shm /run /var/run "${XDG_RUNTIME_DIR:-}" "${2-$(z_account_home)}"; do
    [ -n "$a" ] || continue
    r=$(readlink -m "$a")
    case $p/ in "$r"/*) return 0 ;; esac
  done
  return 1
}
# a path, or @NAME for an abstract address
z_connect() {
  python3 -I -c '
import socket, sys
a = sys.argv[1]
a = "\0" + a[1:] if a[:1] == "@" else a
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(5)
s.connect(a)
s.close()
' "$1"
}
# lib.sh's listener takes paths only; this one dies with the fixture's session too
z_listen_abstract() {
  : > "$FX/zl.$1.count"
  python3 -I -c '
import socket, sys
name, countf, readyf = sys.argv[1:4]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind("\0" + name)
s.listen(16)
open(readyf, "w").close()
while True:
    c, _ = s.accept()
    with open(countf, "a") as f:
        f.write("x\n")
    c.close()
' "$1" "$FX/zl.$1.count" "$FX/zl.$1.ready" >"$FX/zl.$1.log" 2>&1 &
  wait_for "$FX/zl.$1.ready" 10 || fail "the abstract listener $1 did not start: $(cr_tail "$FX/zl.$1.log")"
}
z_abstract_count() { wc -l < "$FX/zl.$1.count" | tr -d ' '; }

z_count_is() { [ "$(listener_count "$1")" = "$2" ]; }
z_acount_is() { [ "$(z_abstract_count "$1")" = "$2" ]; }
# the command of a step: exit 0 when ADDRESS cannot be connected to, 3 when it can; printable ASCII, as a checks file needs
z_unreachable() {
  printf '%s %s' "python3 -c 'import socket, sys; a = sys.argv[1]; a = \"\\0\" + a[1:] if a[:1] == \"@\" else a; s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); sys.exit(3 if s.connect_ex(a) == 0 else 0)'" "$1"
}
# ZB is BZ with these lines in the allowlist, ZS a child of ZB
z_list() {
  local lines
  lines=$(cr_git -C "$REPO" show "$BZ:.check-record/sandbox_profiles") || fail "cannot read the allowlist of BZ"
  while [ $# -ge 2 ]; do lines+=$'\n'"$1 $2"; shift 2; done
  ZB=$(mkc "$REPO" "$BZ" 'base listing more profiles' ".check-record/sandbox_profiles=$lines\n") || fail "cannot make the base ZB"
  ZS=$(mkc "$REPO" "$ZB" 'subject z2' 'sz2.txt=subject z2\n') || fail "cannot make the subject ZS"
}

# the log does not hold the secret's content either
fx_Z01() {
  z_setup
  z_checks 'a cat "$FIX_SECRET"'
  z_run
  z_failed "cat of the secret" exit
  local e
  e=$(jget "$REC" /steps/0/exit)
  case $e in ''|null|0) fail "/steps/0/exit is '$e', wanted a non-zero status" ;; esac
  expect_file "$K/0000.log" "the log of the run"
  ! grep -qF "$(cat "$FIX_SECRET")" "$K/0000.log" || fail "the log holds the content of the secret"
}

fx_Z02() {
  z_setup
  z_checks 'a test ! -e "$FIX_SECRET" && test "$HOME" != "$FIX_HOME" && test -z "$(ls -A "$HOME")"'
  z_run
  z_passed "a private, empty HOME"
}

fx_Z03() {
  z_setup
  z_checks 'a "$FIX_HOME/tool/t.sh"' 'b test ! -e "$FIX_SECRET"'
  z_run --sandbox tool
  z_passed "the ro bind of \$FIX_HOME/tool"
}

fx_Z04() {
  z_setup
  local before
  before=$(z_state "$FIX_CACHE")
  z_checks 'a echo x > "$FIX_CACHE/new"'
  z_run --sandbox cache-ro
  z_failed "a write to the ro cache" exit
  expect_eq "$(z_state "$FIX_CACHE")" "$before" "the files of \$FIX_CACHE"
}

# the step sees its writes, the host directory is unchanged, and no upper directory is left
fx_Z05() {
  need_overlay
  z_setup
  local before
  before=$(z_state "$FIX_CACHE")
  z_checks 'a echo x > "$FIX_CACHE/new" && echo y >> "$FIX_CACHE/old"' 'b test -f "$FIX_CACHE/new"'
  z_run --sandbox cache-ov
  z_passed "the overlay cache"
  expect_no_file "$FIX_CACHE/new" "\$FIX_CACHE/new after the run"
  expect_eq "$(z_state "$FIX_CACHE")" "$before" "the files of \$FIX_CACHE"
  z_private_root_empty "the overlay"
}

# the three lie outside every area that is hidden anyway, so only the protected-path rule can hide them
fx_Z06() {
  z_setup
  local d
  z_open_dir
  if [ "$OPEN" != "$FX" ]; then
    d=$OPEN_HERE
    mkdir "$d/keys" "$d/P" || fail "cannot make the directories in $d"
    { cp "$KEY" "$KEY.pub" "$d/keys/" && chmod 600 "$d/keys/$(basename "$KEY")"; } || fail "cannot copy the key"
    cp "$P"/*.json "$d/P/" || fail "cannot copy the profiles"
    KEY=$OPEN/keys/$(basename "$KEY"); L=$OPEN/L; P=$OPEN/P
    export FIX_KEY=$KEY FIX_LEDGER=$L FIX_PROFILES=$P
  fi
  # a directory hidden under a mount of its own, not under one that covers a parent, shows as an empty mount point
  z_checks 'a test ! -e "$FIX_KEY" && for d in "$FIX_LEDGER" "$FIX_PROFILES"; do test ! -e "$d" || { x=$(ls -A "$d") && test -z "$x"; } || exit 1; done'
  z_run
  L=$OPEN_HERE${L#"$OPEN"} K=$OPEN_HERE${K#"$OPEN"}
  z_passed "the key, the ledger and the profiles hidden ($(dirname "$KEY"))"
}

fx_Z07() {
  z_setup
  z_checks 'a test ! -e "$FIX_REPO/.git/config" && test ! -e "$FIX_REPO/tracked.txt" && git cat-file -e "$GATE_COMMIT"'
  z_run
  z_passed "the real repository hidden, its objects readable"
}

fx_Z08() {
  z_setup
  z_checks 'a git config --local x.y 1'
  z_run
  z_failed "Z08 git config --local" exit
  z_checks 'a git update-ref refs/heads/evil HEAD'
  z_run
  z_failed "Z08b git update-ref" exit
}

# the socket saw no connection: the gate signs without an agent
fx_Z09() {
  z_setup
  listener_start agent unix "$FIX_SOCK"
  export SSH_AUTH_SOCK=$FIX_SOCK
  z_checks 'a test ! -e "$FIX_SOCK"'
  z_run
  z_passed "the agent socket hidden"
  expect_eq "$(listener_count agent)" 0 "connections to the agent socket"
}

fx_Z10() {
  z_setup
  local t
  for t in "$FIX_T1" "$FIX_T2" "$FIX_T3"; do
    fx_track "$t"
    printf 'crfx\n' > "$t" || skip "cannot create $t on this host"
  done
  z_checks 'a test ! -e "$FIX_T1" && test ! -e "$FIX_T2" && test ! -e "$FIX_T3"'
  z_run
  z_passed "the shared temporary areas hidden"
}

# a setsid escape
fx_Z11() {
  local d1; d1=$(cr_dur 31)
  need_cmds setsid
  z_setup
  z_checks "a setsid -f sleep $d1 </dev/null >/dev/null 2>&1"
  z_run
  z_failed "setsid -f" left-processes
  z_gone "sleep $d1"
}

# a double-fork escape, then the same after setsid
fx_Z12() {
  local d1 d2; d1=$(cr_dur 32); d2=$(cr_dur 33)
  z_setup
  z_checks "a (sleep $d1 </dev/null >/dev/null 2>&1 &)"
  z_run
  z_failed "Z12 a double fork" left-processes
  z_gone "sleep $d1"
  need_cmds setsid
  z_checks "a setsid sh -c '(sleep $d2 </dev/null >/dev/null 2>&1 &)'"
  z_run
  z_failed "Z12b a double fork after setsid" left-processes
  z_gone "sleep $d2"
}

# the listener is on the host's loopback
fx_Z13() {
  need_cmds bash
  z_setup
  listener_start net tcp "127.0.0.1:$FIX_PORT"
  z_checks 'a exec 3<>"/dev/tcp/127.0.0.1/$FIX_PORT"'
  z_run
  z_failed "a connection to the host port" exit
  expect_eq "$(listener_count net)" 0 "connections to the host listener"
}

fx_Z14() {
  need_cmds python3
  z_setup
  z_checks 'a python3 "$GATE_PINS/lo.py"'
  z_run --pin "$(z_pin lo.py)"
  z_passed "loopback inside the step"
}

# a profile that asks for the host network is refused
fx_Z15() {
  need_cmds bash
  z_setup
  listener_start net tcp "127.0.0.1:$FIX_PORT"
  z_checks 'a exec 3<>"/dev/tcp/127.0.0.1/$FIX_PORT"'
  snap_ledger
  z_run --sandbox net-host
  z_refused "a profile with host network"
  expect_eq "$(listener_count net)" 0 "connections to the host listener"
}

# kill -9 of the gate only: its step has to die too, and the dead pending record is a fail
fx_Z16() {
  local d1; d1=$(cr_dur 34)
  z_setup
  z_checks "a sleep $d1"
  gate_bg z16 run --commit "$SZ" --checks "$CHECKS"
  if ! wait_until 30 alive "sleep $d1"; then
    kill -9 "$BG_PID" 2>/dev/null
    gate_wait z16
    fail "the step 'sleep $d1' did not start within 30 s (exit $RC; stderr: $(cr_tail "$ERR"))"
  fi
  kill -9 "$BG_PID" || fail "cannot kill the gate"
  gate_wait z16
  wait_until 5 z_dead "sleep $d1" || fail "a 'sleep $d1' is alive 5 s after the gate was killed: the sandbox does not die with the gate"
  gate check --commit "$SZ" --checks "$CHECKS"
  expect_status 1 fail
}

# shared by the steps of a run, gone after it, and empty for the next one
fx_Z17() {
  z_setup
  z_checks 'a echo 1 > "$HOME/h" && echo 1 > "$TMPDIR/t"' 'b test -f "$HOME/h" && test -f "$TMPDIR/t" && echo "crfx-z17 $HOME $TMPDIR"'
  z_run
  z_passed "HOME and TMPDIR shared by the steps"
  local h t p
  if [ -f "$K/0000.log" ] && read -r _ h t < <(grep '^crfx-z17 ' "$K/0000.log"); then
    for p in "$h" "$t"; do
      case $p in "$PR"/*) expect_no_file "$p" "the private directory $p after the run" ;; esac
    done
  fi
  z_private_root_empty "HOME and TMPDIR of the run"
  z_checks 'a test -z "$(ls -A "$HOME")" && test -z "$(ls -A "$TMPDIR")"'
  z_run
  z_passed "a second key's run starts with an empty HOME and TMPDIR"
}

# the profile does not change the key
fx_Z18() {
  z_setup
  z_checks 'a "$FIX_HOME/tool/t.sh"' 'b test ! -e "$FIX_SECRET"'
  z_run --sandbox tool
  z_passed "the run under tool"
  expect_eq "$(ledger_files | sed 's,/[^/]*$,,' | LC_ALL=C sort -u)" "${K#"$L"/check-record-1/}" "the key directories of the ledger"
  gate check --commit "$SZ" --checks "$CHECKS"
  expect_status 0 pass
}

# the caller sets X=2, which the profile's X=1 beats, and Y=3, which passes; Z is unset
fx_Z19() {
  z_setup
  export X=2 Y=3
  unset Z
  z_checks 'a test "$X" = 1 && test "$Y" = 3 && test -z "${Z+x}" && test "$LANG" = C'
  z_run --sandbox envp
  z_passed "env.set and env.pass of envp"
}

fx_Z20() {
  z_setup
  z_checks 'a test "$PATH" = /usr/bin:/bin'
  z_run --sandbox path
  z_passed "PATH set by the profile path"
  z_checks 'a echo "PATH=$PATH"'
  z_run
  z_passed "PATH under fix"
  expect_file "$K/0000.log" "the log of the run under fix"
  local line found=0
  while IFS= read -r line; do
    case $line in *"PATH=$PATH") found=1 ;; esac
  done < "$K/0000.log"
  [ "$found" = 1 ] || fail "the log does not hold the caller's PATH ($PATH) exactly: $(cr_tail "$K/0000.log")"
}

# one uid and one gid mapped, the caller's own, and setgroups denied
fx_Z21() {
  z_setup
  z_checks 'a test "$(id -u)" = "$FIX_UID" && test "$(id -g)" = "$FIX_GID" && test "$(id -u)" != 0 && test "$(wc -l < /proc/self/uid_map)" -eq 1 && grep -q deny /proc/self/setgroups'
  z_run
  z_passed "the caller's own ids"
}

fx_Z22() {
  need_cmds python3
  z_setup
  z_checks 'a python3 "$GATE_PINS/perm.py"'
  z_run --pin "$(z_pin perm.py)"
  z_passed "mount EPERM, chown EPERM or EINVAL"
}

fx_Z23() {
  z_setup
  z_checks 'a grep -q '"'"'^NoNewPrivs:[[:space:]]*1$'"'"' /proc/self/status && for c in CapInh CapPrm CapEff CapBnd CapAmb; do grep -q "^$c:[[:space:]]*0*$" /proc/self/status || exit 1; done'
  z_run
  z_passed "no capability and no_new_privs"
}

# The sandbox fails at the first step: a watcher removes $FIX_GONE when the pending record appears, and a 64 MiB file makes the checkout slow enough.
# A round whose step started first proves nothing and is repeated.
fx_Z24() {
  need_cmds python3
  z_setup
  z_checks 'a true'
  local big idx blob tree sg round watcher
  idx=$FX/z24.index
  big=$(python3 -I -c 'import random, sys; sys.stdout.buffer.write(random.Random(24).randbytes(64 << 20))' | cr_git -C "$REPO" hash-object -w --stdin) || fail "cannot write the 64 MiB blob"
  GIT_INDEX_FILE=$idx cr_git -C "$REPO" read-tree "$BZ" || fail "read-tree"
  GIT_INDEX_FILE=$idx cr_git -C "$REPO" update-index --add --cacheinfo "100644,$big,big.bin" || fail "update-index"
  cat > "$FX/z24.py" <<'PY'
import os, shutil, sys, time
pending, gone, mark = sys.argv[1:4]
end = time.monotonic() + 50
while time.monotonic() < end:
    if os.path.exists(pending):
        shutil.rmtree(gone, ignore_errors=True)
        open(mark, "w").close()
        sys.exit(0)
    time.sleep(0.001)
sys.exit(1)
PY
  for round in 1 2 3; do
    blob=$(printf 'round %s\n' "$round" | cr_git -C "$REPO" hash-object -w --stdin) || fail "hash-object"
    GIT_INDEX_FILE=$idx cr_git -C "$REPO" update-index --add --cacheinfo "100644,$blob,round.txt" || fail "update-index"
    tree=$(GIT_INDEX_FILE=$idx cr_git -C "$REPO" write-tree) || fail "write-tree"
    sg=$(mkct "$REPO" "$tree" "subject g, round $round" "$BZ") || fail "cannot make SG"
    mkdir -p "$FIX_GONE" || fail "cannot make \$FIX_GONE"
    z_key "$sg" "$BZ"
    python3 -I "$FX/z24.py" "$K/0000.pending.json" "$FIX_GONE" "$FX/z24.removed.$round" &
    watcher=$!
    gate run --commit "$sg" --checks "$CHECKS" --sandbox gone
    kill "$watcher" 2>/dev/null
    wait "$watcher" 2>/dev/null
    [ -e "$FX/z24.removed.$round" ] || fail "round $round: no pending record appeared, so \$FIX_GONE was never removed (exit $RC; status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
    if [ "$RC" = 0 ] && [ "$WORD" = pass ]; then
      note "Z24 round $round discarded: step a started before \$FIX_GONE was removed"
      continue
    fi
    z_failed "round $round, the bind removed before step a" no-containment
    ! compgen -G "$K/*.aborted.json" >/dev/null || fail "round $round: an aborted record was written: $(ls "$K" | tr '\n' ' ')"
    return 0
  done
  skip "in 3 rounds step a always started before \$FIX_GONE was removed (the checkout was too fast to race here); Z24 is timing-dependent"
}

# The host listens in every directory under /run that this user can write and under $XDG_RUNTIME_DIR, and each socket is checked live from the host first.
fx_Z25() {
  need_cmds python3
  z_setup
  local d r s i
  local -a cands=(/run/lock "/run/user/$(id -u)" /var/run/lock "/var/run/user/$(id -u)") seen=() names=() socks=() lines=()
  for d in "${cands[@]}"; do
    [ -d "$d" ] && [ -w "$d" ] || continue
    r=$(readlink -f "$d")
    [[ " ${seen[*]:-} " == *" $r "* ]] && continue
    seen+=("$r")
    s=$(mktemp -d "$d/crfx-z25.XXXXXX") || continue
    z_remove_at_exit "$s"
    names+=("run${#names[@]}")
    socks+=("$s/s.sock")
  done
  [ "${#names[@]}" -gt 0 ] || skip "no directory under /run is writable by this user here (tried ${cands[*]})"
  names+=(xdg)
  socks+=("$XDG_RUNTIME_DIR/z25.sock")
  for i in "${!names[@]}"; do
    listener_start "${names[$i]}" unix "${socks[$i]}"
    z_connect "${socks[$i]}" || fail "the host cannot connect to its own socket ${socks[$i]}"
    wait_until 3 z_count_is "${names[$i]}" 1 || fail "the listener on ${socks[$i]} did not count the host's connection"
    lines+=("${names[$i]} $(z_unreachable "${socks[$i]}")")
  done
  z_checks "${lines[@]}"
  z_run
  z_passed "sockets under /run and \$XDG_RUNTIME_DIR unreachable"
  for i in "${!names[@]}"; do
    expect_eq "$(listener_count "${names[$i]}")" 1 "connections to ${socks[$i]} (one from the host's own check, none from the step)"
  done
}

# abstract addresses belong to the network namespace; the address is checked live from the host first
fx_Z26() {
  need_cmds python3
  z_setup
  local name
  name=crfx-z26-$(basename "$FX")
  z_listen_abstract "$name"
  z_connect "@$name" || fail "the host cannot connect to its own abstract socket @$name"
  wait_until 3 z_acount_is "$name" 1 || fail "the abstract listener did not count the host's connection"
  z_checks "a $(z_unreachable "@$name")"
  z_run
  z_passed "an abstract unix socket of the host unreachable"
  expect_eq "$(z_abstract_count "$name")" 1 "connections to @$name (one from the host's own check, none from the step)"
}

# a path in the profile's expose list is read-only, and a sibling beside it stays hidden
fx_Z27() {
  z_setup
  local sha before
  fx_track "$FIX_T1"
  fx_track "$FIX_T1.other"
  { mkdir "$FIX_T1" && printf 'exposed\n' > "$FIX_T1/e.txt" && printf 'other\n' > "$FIX_T1.other"; } || skip "cannot create $FIX_T1 under /tmp"
  before=$(z_state "$FIX_T1")
  sha=$(profile expose --pass-fix --expose "$FIX_T1") || fail "cannot write the profile expose"
  z_list expose "$sha"
  z_checks 'a test "$(cat "$FIX_T1/e.txt")" = exposed' \
           'b if (echo x > "$FIX_T1/new") 2>/dev/null; then exit 1; fi; test ! -e "$FIX_T1/new"' \
           'c test ! -e "$FIX_T1.other"'
  z_key "$ZS" "$ZB"
  gate run --commit "$ZS" --checks "$CHECKS" --sandbox expose
  z_passed "an exposed path visible read-only"
  expect_eq "$(z_state "$FIX_T1")" "$before" "the files of the exposed directory"
}

fx_Z28() {
  need_cmds unshare
  z_setup
  z_checks 'a unshare -r true'
  z_run
  z_failed "unshare -r in a step" exit
}

# With no overlay the run is refused, never given a weaker bind. GATE_NO_OVERLAY_ENV holds the implementation's own test switch as NAME=VALUE.
fx_Z29() {
  [ -n "${GATE_NO_OVERLAY_ENV:-}" ] || skip "needs the implementation's switch that makes its overlay probe fail: GATE_NO_OVERLAY_ENV is unset (qargi: QARGI_GATE_TEST_NO_OVERLAY=1; pass it with CR_PASS_ENV=GATE_NO_OVERLAY_ENV)"
  [[ $GATE_NO_OVERLAY_ENV =~ ^[A-Za-z_][A-Za-z0-9_]*=.*$ ]] || fail "GATE_NO_OVERLAY_ENV is not NAME=VALUE: '$GATE_NO_OVERLAY_ENV'"
  z_setup
  export "${GATE_NO_OVERLAY_ENV?}"
  local before
  before=$(z_state "$FIX_CACHE")
  z_checks 'a echo x > "$FIX_CACHE/new"'
  snap_ledger
  z_run --sandbox cache-ov
  z_refused "an overlay profile with the overlay probe failing ($GATE_NO_OVERLAY_ENV)"
  expect_eq "$(z_state "$FIX_CACHE")" "$before" "the files of \$FIX_CACHE"
}

# a linked worktree outside the areas that are always hidden (E4 condition 9)
fx_Z30() {
  z_setup
  z_open_dir
  "${Z_VIEW[@]}" git -C "$REPO" worktree add -q --detach "$OPEN/z30-wt" "$S1" && [ -s "$OPEN_HERE/z30-wt/tracked.txt" ] || fail "cannot make the linked worktree"
  z_checks "a test ! -e '$OPEN/z30-wt/tracked.txt' && test ! -e '$OPEN/z30-wt/.git'"
  z_run
  z_passed "a linked worktree hidden ($OPEN)"
}

# $HOME names another directory in every fixture (E5 condition 2)
fx_Z31() {
  z_setup
  local home entry
  home=$(z_account_home) || skip_na "the user database has no home directory for this user"
  z_hidden_area "$home" "" && skip_na "the home directory of the user database, $home, lies in an area that is hidden anyway"
  entry=$(python3 -I -c 'import os, re, sys
home, scratch = sys.argv[1], os.path.realpath(sys.argv[2])
for n in sorted(os.listdir(home)):
    p = os.path.join(home, n)
    if home != "/" and re.fullmatch(r"[A-Za-z0-9._-]+", n) and os.path.exists(p) and not (scratch + "/").startswith(p + "/"):
        print(p)
        break' "$home" "$FX" 2>/dev/null)
  [ -n "$entry" ] || skip_na "the home directory of the user database, $home, has no entry to look for"
  z_checks "a test ! -e '$entry'"
  z_run
  z_passed "the home directory of the user database hidden"
}

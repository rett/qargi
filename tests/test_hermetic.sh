#!/usr/bin/env bash
# The tests' temporary directory can disappear while they run: logind removes every file of the user in /dev/shm when the user's
# last session ends (RemoveIPC, on by default), and a member's TMPDIR lives there. A test must then stop, not go on with an empty
# T=$(mktemp -d) or w=$(mktemp -d "$T/w.XXXXXX") and run git in the checkout it was started from. tests/hermetic.sh stops a shell
# test whose mktemp fails and refuses a TMPDIR that is not a writable directory; tests/hermetic.py refuses that TMPDIR too. A test
# that runs normally leaves its TMPDIR and what lies beside it alone.
# The same file holds the other checks of a hermetic suite: the environment hermetic.sh and hermetic.py build, spawn_bg and kill_bg, the helpers that wait for a writer blocked on a lock (lock_waiters, wait_lock_waiters, hold_lock, release_lock), and the
# lint (tests/hermetic_lint.py) that fails when a test file does not source tests/hermetic.sh (or import hermetic), names a literal /tmp,
# /dev/shm or /run path, kills by pattern (pkill, killall, pgrep -f), waits with a bare sleep outside a poll loop, removes a directory it
# did not make, binds a fixed TCP port, keeps a lock or socket outside its directory, compares a wall-clock difference with a constant, or
# asserts that a short token (under six characters, not a whole word or anchored) is absent from output that holds a random temporary path.
# A justified case carries `hermetic: allow RULE (reason)` on its line or the line above.
# Run: tests/test_hermetic.sh
set -u
cd "$(dirname "$0")/.." || exit 1
SRC=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh

# a probe test: sources hermetic.sh, makes T, (wipe) removes its TMPDIR as logind would, then does what test_flow.sh does with a
# worktree directory: git -C "$w", which with an empty w runs in the current directory (the checkout)
cat > "$T/probe.sh" <<EOF
#!/usr/bin/env bash
set -u
. "$SRC/tests/hermetic.sh"
T=\$(mktemp -d)
trap 'rm -rf "\$T" "\$HERMETIC"; : > "$T/trap-ran"' EXIT
[ "\${1:-}" != wipe ] || rm -rf "\$TMPDIR"
w=\$(mktemp -d "\$T/w.XXXXXX")
git -C "\$w" init -q
: > "$T/went-on"
EOF
mkdir -p "$T/checkout"

# 1. a TMPDIR that is gone: the test does not run
rm -rf "$T/qargi-run.gone00"
out=$(cd "$T/checkout" && TMPDIR=$T/qargi-run.gone00 bash "$T/probe.sh" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'TMPDIR=.*qargi-run.gone00 is not a writable directory' <<<"$out" && [ ! -e "$T/went-on" ] && [ ! -e "$T/checkout/.git" ] \
  && ok "a TMPDIR that does not exist: the test stops at once (exit 1) and writes nothing" || no "missing TMPDIR: rc=$rc $out"
rm -f "$T/trap-ran" "$T/went-on"

# 2. the TMPDIR is removed while the test runs: the next mktemp stops the test, its EXIT trap runs, git never runs in the checkout
mkdir -p "$T/qargi-run.wipe00"
out=$(cd "$T/checkout" && TMPDIR=$T/qargi-run.wipe00 bash "$T/probe.sh" wipe 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'hermetic test: mktemp .* failed' <<<"$out" && [ ! -e "$T/went-on" ] && [ ! -e "$T/checkout/.git" ] \
  && ok "TMPDIR removed under a running test: the failed mktemp stops it (exit $rc), nothing is done in the checkout" || no "wiped TMPDIR: rc=$rc went-on=$([ -e "$T/went-on" ] && echo yes) checkout-git=$([ -e "$T/checkout/.git" ] && echo yes) $out"
[ -e "$T/trap-ran" ] && ok "the stopped test's EXIT trap still runs (its cleanup)" || no "the EXIT trap did not run: $out"
rm -f "$T/trap-ran" "$T/went-on"

# 3. a normal run leaves its TMPDIR (named like a run's) and what lies beside it alone, and removes only what it made
mkdir -p "$T/qargi-run.keep00" "$T/qargi-run.other0"; : > "$T/qargi-run.keep00/precious"; : > "$T/qargi-run.other0/precious"
out=$(cd "$T/checkout" && TMPDIR=$T/qargi-run.keep00 bash "$T/probe.sh" 2>&1); rc=$?
left=$(find "$T/qargi-run.keep00" -mindepth 1 | sed "s|^$T/||" | sort | tr '\n' ' ')
[ "$rc" = 0 ] && [ -e "$T/went-on" ] && [ "$left" = "qargi-run.keep00/precious " ] && [ -f "$T/qargi-run.other0/precious" ] && [ ! -e "$T/checkout/.git" ] \
  && ok "a normal run: its TMPDIR and the directory beside it are untouched, its own directories are gone" || no "normal run: rc=$rc left=$left $out"

# 4. the Python tests: hermetic.py refuses a TMPDIR that is gone instead of falling back to /tmp
out=$(cd / && TMPDIR=$T/qargi-run.gone00 python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import hermetic' "$SRC/tests" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'TMPDIR=.*qargi-run.gone00 is not a writable directory' <<<"$out" && ok "hermetic.py: a TMPDIR that is gone stops the test" || no "hermetic.py missing TMPDIR: rc=$rc $out"
out=$(cd / && TMPDIR=$T/qargi-run.keep00 python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import hermetic; print(hermetic.ROOT)' "$SRC/tests" 2>&1); rc=$?
[ "$rc" = 0 ] && [ "${out#"$T"/qargi-run.keep00/}" != "$out" ] && ok "hermetic.py: a usable TMPDIR is where its directory goes" || no "hermetic.py TMPDIR: rc=$rc $out"


# 5. the environment of a hermetic shell test: one directory holds HOME, TMPDIR, config and state; git reads no host configuration; the
#    time zone, locale and umask are fixed; what the caller had in its environment does not get through
cat > "$T/env.sh" <<EOF
#!/usr/bin/env bash
set -u
. "$SRC/tests/hermetic.sh"
printf 'home=%s tmp=%s tz=%s lang=%s umask=%s gcg=%s nosys=%s branch=%s maint=%s py=%s%s term=%s\n' "\$HOME" "\$TMPDIR" "\$TZ" "\$LANG" "\$(umask)" \
  "\$GIT_CONFIG_GLOBAL" "\$GIT_CONFIG_NOSYSTEM" "\$(git config init.defaultBranch)" "\$(git config maintenance.auto)" "\$PYTHONNOUSERSITE" "\$PYTHONDONTWRITEBYTECODE" "\$TERM"
printf 'leak=%s%s%s%s%s\n' "\${GIT_DIR-} " "\${SSH_AUTH_SOCK-} " "\${PYTHONPATH-} " "\${QARGI_PROJECT-}" "\${ANTHROPIC_API_KEY-}\${XDG_CACHE_HOME-}"
printf 'session=%s%s%s%s%s\n' "\${CLAUDECODE-}" "\${CLAUDE_CONFIG_DIR-}" "\${CLAUDE_CODE_SHELL-}" "\${CLAUDE_CODE_SHELL_PREFIX-}" "\${CLAUDE_ENV_FILE-}"
printf 'stubs=%s%s%s%s%s%s%s%s\n' "\${PR_TEST_NUM-}" "\${PR_TEST_RUN-}" "\${DIE_BEFORE-}" "\${DIE_AFTER-}" "\${DIE_ARM-}" "\${DIE_FLAG-}" "\${LOSE_PUSH-}" "\${TIP_OUTAGE-}"
printf 'root=%s\n' "\$HERMETIC"
EOF
mkdir -p "$T/outer"
out=$(cd "$T/outer" && env TMPDIR="$T/outer" XDG_CACHE_HOME=/nowhere GIT_DIR=/nowhere SSH_AUTH_SOCK=/nowhere PYTHONPATH=/nowhere ANTHROPIC_API_KEY=k QARGI_PROJECT=leaky TZ=Asia/Tokyo LC_ALL=de_DE.UTF-8 \
  CLAUDECODE=1 CLAUDE_CONFIG_DIR=/nowhere/config CLAUDE_CODE_SHELL=/nowhere/sh CLAUDE_CODE_SHELL_PREFIX=/nowhere/prefix CLAUDE_ENV_FILE=/nowhere/env \
  PR_TEST_NUM=9 PR_TEST_RUN=bad DIE_BEFORE=a DIE_AFTER=b DIE_ARM=c DIE_FLAG=/nowhere/flag LOSE_PUSH=/nowhere/lost TIP_OUTAGE=1 bash "$T/env.sh" 2>&1)
root=$(sed -n 's/^root=//p' <<<"$out")
case $root in "$T"/outer/*) in_outer=1;; *) in_outer=;; esac
grep -q "^home=$root/home tmp=$root/tmp tz=UTC lang=C\.UTF-8 umask=0022 gcg=/dev/null nosys=1 branch=master maint=false py=11 term=dumb\$" <<<"$out" \
  && ok "the environment: HOME and TMPDIR under one directory, UTC, C.UTF-8, umask 022, git without host configuration, a default branch, no maintenance in the background" || no "environment: $out"
grep -q '^leak= *$' <<<"$out" && ok "the environment: GIT_DIR, SSH_AUTH_SOCK, PYTHONPATH, XDG_CACHE_HOME and the caller's ANTHROPIC_* do not get through" || no "leaks: $out"
grep -qx 'session=' <<<"$out" && ok "the environment: the variables a runtime's session sets (CLAUDECODE, CLAUDE_CONFIG_DIR, CLAUDE_CODE_SHELL, CLAUDE_CODE_SHELL_PREFIX, CLAUDE_ENV_FILE) do not get through" \
  || no "session variables: $out"
grep -qx 'stubs=' <<<"$out" && ok "the environment: the variables the release tests' stubs read (PR_TEST_*, DIE_BEFORE, DIE_AFTER, DIE_ARM, DIE_FLAG, LOSE_PUSH, TIP_OUTAGE) do not get through" \
  || no "stub variables: $out"
[ -n "$in_outer" ] && [ ! -e "$root" ] && [ -z "$(ls -A "$T/outer")" ] && ok "the directory of the test is made in the caller's TMPDIR and gone when the test ends, which is left empty" || no "root $root: $(ls -A "$T/outer")"

# 6. the python tests have the same environment, and what tempfile makes goes into their directory
out=$(cd / && env TMPDIR="$T/outer" GIT_DIR=/nowhere PYTHONPATH=/nowhere TZ=Asia/Tokyo python3 -I -c '
import sys, os, tempfile
sys.path.insert(0, sys.argv[1]); import hermetic
d = tempfile.mkdtemp()
print(os.path.dirname(d) == os.path.join(hermetic.ROOT, "tmp"), os.environ["TZ"], os.environ["LANG"], oct(os.umask(0o022)), os.environ["GIT_CONFIG_GLOBAL"],
      "GIT_DIR" in os.environ, "PYTHONPATH" in os.environ, os.environ["PYTHONDONTWRITEBYTECODE"], os.environ["TERM"], os.environ["HOME"].startswith(hermetic.ROOT),
      __import__("subprocess").run(["git", "config", "maintenance.auto"], capture_output=True, text=True).stdout.strip())' "$SRC/tests" 2>&1)
[ "$out" = "True UTC C.UTF-8 0o22 /dev/null False False 1 dumb True false" ] && ok "hermetic.py: the same environment, and tempfile works in the test's own directory" || no "hermetic.py environment: $out"
[ -z "$(ls -A "$T/outer")" ] && ok "hermetic.py: nothing is left in the caller's TMPDIR" || no "hermetic.py left: $(ls -A "$T/outer")"
out=$(cd / && env TMPDIR="$T/outer" XDG_CACHE_HOME=/nowhere PR_TEST_NUM=9 PR_TEST_RUN=bad DIE_BEFORE=a DIE_AFTER=b DIE_ARM=c DIE_FLAG=/nowhere/flag LOSE_PUSH=/nowhere/lost TIP_OUTAGE=1 python3 -I -c '
import sys, os
sys.path.insert(0, sys.argv[1]); import hermetic
print(sorted(k for k in os.environ if k.startswith(("PR_TEST_", "DIE_")) or k in ("LOSE_PUSH", "TIP_OUTAGE", "XDG_CACHE_HOME")))' "$SRC/tests" 2>&1)
[ "$out" = "[]" ] && ok "hermetic.py: XDG_CACHE_HOME and the variables the release tests' stubs read do not get through either" || no "hermetic.py stub variables: $out"

# 6b. the native stops: the first program on PATH named after a runtime's client is a native program of HERMETIC/stop, right after HERMETIC/bin,
# that says the real tool is not available and exits 127. A local run's ladder passes over a script first on PATH and follows a plain launcher
# further down: with the stop in place it stops there and never reaches a host client (here a launcher of a copy of false, which exits 1).
names=$(python3 -I -c 'import json, glob, sys
n = {"ant", "claude", "codex", "gemini", "grok"}
for p in glob.glob(sys.argv[1] + "/lib/providers/*.json"):
    d = json.load(open(p)); a = (d.get("dispatch") or {}).get("argv") or [None]
    n.update(w for w in (d.get("provider"), a[0]) if isinstance(w, str) and "/" not in w)
print(" ".join(sorted(n)))' "$SRC")
[ "$(ls "$HERMETIC/stop" | tr '\n' ' ')" = "$names " ] && ok "native stops: one for each client and each runtime and command word of lib/providers ($names)" \
  || no "native stops: have $(ls "$HERMETIC/stop" | tr '\n' ' '), want $names"
case ":$PATH:" in
  ":$HERMETIC/bin:$HERMETIC/stop:"*) ok "native stops: their directory is on PATH right after HERMETIC/bin";;
  *) no "native stops: PATH does not start with HERMETIC/bin and HERMETIC/stop: $PATH";;
esac
bad=''
for n in $names; do
  out=$("$n" exec --json -C /nowhere 2>&1); rc=$?
  if [ "$(uname -sm)" = "Linux x86_64" ]; then
    [ "$rc" = 127 ] && [ "$out" = "hermetic test: the real $n is not available; put a fake first on PATH (a native stop of tests/hermetic.py)" ] || bad="$bad $n:$rc:$out"
  else
    [ "$rc" != 0 ] || bad="$bad $n:$rc"
  fi
  [ "$(head -c 4 "$HERMETIC/stop/$n" | od -An -tx1 | tr -d ' \n')" = 7f454c46 ] || bad="$bad $n:not-native"
done
[ -z "$bad" ] && ok "native stops: each is a native program that prints that the real tool is not available and exits 127, whatever its arguments" || no "native stops:$bad"
mkdir -p "$T/stop/script" "$T/stop/host" "$T/stop/real"
printf '#!/bin/sh\necho a script stub\n' > "$T/stop/script/codex"
cp "$(readlink -f "$(type -P false)")" "$T/stop/real/codex"
printf '#!/bin/sh\nexec %s "$@"\n' "$T/stop/real/codex" > "$T/stop/host/codex"
chmod 755 "$T/stop/script/codex" "$T/stop/host/codex" "$T/stop/real/codex"
out=$(PATH="$T/stop/script:$PATH:$T/stop/host" python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import runtime_exec as R
r = R.resolve("codex"); print(r["program"], r["source"], len(r["passed"]))' "$SRC/lib" 2>&1)
[ "$out" = "$HERMETIC/stop/codex path 1" ] && ok "native stops: the ladder passes over a script stub and stops at the native stop, before a host client's launcher further down PATH" \
  || no "native stops: the ladder resolved $out"
out=$(cd / && env TMPDIR="$T/outer" python3 -I -c 'import os, subprocess, sys
sys.path.insert(0, sys.argv[1]); import hermetic
p = os.environ["PATH"].split(os.pathsep)
r = subprocess.run(["codex", "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
print(p[:2] == [os.path.join(hermetic.ROOT, "bin"), os.path.join(hermetic.ROOT, "stop")], sorted(os.listdir(p[1])) == hermetic.stop_names(), r.returncode != 0)' "$SRC/tests" 2>&1)
[ "$out" = "True True True" ] && ok "hermetic.py: the same native stops, right after ROOT/bin on PATH" || no "hermetic.py native stops: $out"

# 6c. a qargi of the host is not on PATH, and what lies beside it still is
mkdir -p "$T/host bin"; printf '#!/bin/sh\necho host\n' > "$T/host bin/qargi"; cp "$T/host bin/qargi" "$T/host bin/beside"; chmod 755 "$T/host bin/"*
out=$(cd / && env TMPDIR="$T/outer" PATH="$T/host bin:$PATH" bash -c 'set -u; . "$1/tests/hermetic.sh"; echo "[$(type -P qargi)] $(beside) ${_path-unset}"' _ "$SRC" 2>&1)
[ "$out" = "[] host unset" ] && ok "hermetic.sh: the qargi of the host is hidden, the program beside it is not" || no "hermetic.sh hides qargi: $out"
out=$(cd / && env TMPDIR="$T/outer" PATH="$T/host bin:$PATH" python3 -I -c 'import shutil, subprocess, sys
sys.path.insert(0, sys.argv[1]); import hermetic
print(shutil.which("qargi"), subprocess.run(["beside"], stdout=subprocess.PIPE, text=True).stdout.strip())' "$SRC/tests" 2>&1)
[ "$out" = "None host" ] && ok "hermetic.py: the same" || no "hermetic.py hides qargi: $out"

# 7. spawn_bg records the pid of a background process and kill_bg (the EXIT trap of hermetic.sh) kills it by pid
cat > "$T/bg.sh" <<EOF
#!/usr/bin/env bash
set -u
. "$SRC/tests/hermetic.sh"
spawn_bg sleep 300
echo "\$SPAWNED_PID" > "$T/bg.pid"
[ "\$(cat "\$HERMETIC/pids")" = "\$SPAWNED_PID" ] || exit 7
kill -0 "\$SPAWNED_PID" || exit 8
EOF
bash "$T/bg.sh"; rc=$?
pid=$(cat "$T/bg.pid" 2>/dev/null)
for _ in $(seq 1 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
[ "$rc" = 0 ] && [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null && ok "spawn_bg: the process it started is killed by pid when the test ends" || { no "spawn_bg: rc=$rc pid=$pid"; kill "$pid" 2>/dev/null; }

# 7a. waiting for a writer that is blocked on a lock, without a fixed sleep: the helpers read the kernel's lock table (/proc/locks, a "->" line).
#     lock_waiters counts the blocked writers of a lock file, wait_lock_waiters polls for a number of them with a deadline and stops at once
#     when a watched writer ended (it never blocked), hold_lock and release_lock hold a lock for a test and let go. Shell first, then python.
cat > "$T/lk.sh" <<'EOF'
#!/usr/bin/env bash
set -u
. "$1/tests/hermetic.sh"
L=$HERMETIC/lockfile
# count N: the number of waiters, read again for up to 2 s until it is N: one reading of a long table can miss a line while other locks change
count() { local n i; for ((i = 0; i < 40; i++)); do n=$(lock_waiters "$L"); [ "$n" != "$1" ] || break; sleep 0.05; done; echo "$n"; }
hold_lock "$L" || exit 10
echo "held=$(lock_waiters "$L")"
flock -n "$L" true && echo "free-while-held" || echo "busy-while-held"
tr '\0' ' ' < "/proc/$HOLD_PID/cmdline" | grep -q '^timeout 60 ' && echo "bounded"
flock -x "$L" true & w1=$!
wait_lock_waiters "$L" 1 $w1 && echo "one-waiter=$(count 1)" || echo "one-waiter-failed"
flock -x "$L" true & w2=$!
wait_lock_waiters "$L" 2 $w1 $w2 && echo "two-waiters=$(count 2)" || echo "two-waiters-failed"
release_lock
wait $w1 $w2
echo "after=$(lock_waiters "$L")"
flock -n "$L" true && echo "free-after-release" || echo "busy-after-release"
kill -0 "$HOLD_PID" 2>/dev/null && echo "holder-alive" || echo "holder-gone"
# a writer that ends before it blocks: the wait stops at once (with the deadline 600 s away, the caller's timeout would end the run first)
hold_lock "$L" || exit 11
true & w3=$!
wait $w3
LOCK_WAIT_SECS=600 wait_lock_waiters "$L" 1 $w3; echo "ended-writer-rc=$?"
# a live writer that never blocks (it does not use the lock): the deadline ends the wait
spawn_bg sleep 300; w4=$SPAWNED_PID
LOCK_WAIT_SECS=1 wait_lock_waiters "$L" 1 $w4; echo "deadline-rc=$?"
release_lock
lock_waiters "$HERMETIC/nosuchfile" 2>/dev/null; echo "missing-rc=$?"
EOF
out=$(timeout 120 bash "$T/lk.sh" "$SRC" 2>&1); rc=$?
want='held=0
busy-while-held
bounded
one-waiter=1
two-waiters=2
after=0
free-after-release
holder-gone
ended-writer-rc=1
deadline-rc=1
0
missing-rc=1'
[ "$rc" = 0 ] && [ "$out" = "$want" ] \
  && ok "lock helpers (shell): lock_waiters counts the writers blocked on a held lock, wait_lock_waiters returns when they are there, at once when a watched writer ended and at its deadline, hold_lock holds (bounded to 60 s) and release_lock lets go" \
  || no "lock helpers (shell): rc=$rc $out"
# a lock whose taker has ended (`flock FD`), and a caller whose supplementary group is not mapped: the same answers in a pid and user namespace of its own
cat > "$T/ns.sh" <<'EOF'
#!/usr/bin/env bash
set -u
. "$1/tests/hermetic.sh"
L=$HERMETIC/lockfile; exec 8>"$L"; flock 8
flock -x "$L" true 8>&- & w1=$!
flock -x "$L" true 8>&- & w2=$!
wait_lock_waiters "$L" 2 $w1 $w2; echo "waiters-rc=$?"
sleep 300 & w3=$!; LOCK_WAIT_SECS=1 wait_lock_waiters "$L" 3 $w3; echo "deadline-rc=$?"; kill $w3
exec 8>&-; wait $w1 $w2; echo "after=$(lock_waiters "$L")"
g=$(other_group); : > "$HERMETIC/g"; [ -z "$g" ] || chgrp "$g" "$HERMETIC/g" || echo "other_group gave $g"
EOF
want=$'waiters-rc=0\ndeadline-rc=1\nafter=0'
out=$(timeout 120 bash "$T/ns.sh" "$SRC" 2>&1)
[ "$out" = "$want" ] && ok "lock helpers (shell): the writers blocked on a lock whose taker has ended are counted" || no "a taker that ended: $out"
ns=(bwrap --unshare-user --unshare-pid --dev-bind / / --proc /proc --)
if "${ns[@]}" true 2>/dev/null; then
  out=$(timeout 120 "${ns[@]}" bash "$T/ns.sh" "$SRC" 2>&1)
  [ "$out" = "$want" ] && ok "lock helpers (shell): they are counted in a pid namespace of its own too, where /proc/locks leaves that lock out" || no "a taker that ended, in a namespace: $out"
else echo "skip: a pid namespace of its own cannot be made here (bwrap)"; fi
cat > "$T/lk.py" <<'EOF'
import sys, os, fcntl, subprocess, time
sys.path.insert(0, sys.argv[1]); import hermetic
L = os.path.join(hermetic.ROOT, "lockfile")
fd = os.open(L, os.O_WRONLY | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
out = ["held=%d" % hermetic.lock_waiters(L)]
w = [subprocess.Popen(["flock", "-x", L, "true"]) for _ in range(2)]
out.append("two=%s" % hermetic.wait_lock_waiters(L, 2, w))
for _ in range(40):   # one reading of a long table can miss a line while other locks change
    n = hermetic.lock_waiters(L)
    if n == 2:
        break
    time.sleep(0.05)
out.append("count=%d" % n)
quick = subprocess.Popen(["true"]); quick.wait()
out.append("ended=%s" % hermetic.wait_lock_waiters(L, 3, [quick], timeout=600))
idle = subprocess.Popen(["sleep", "300"])
out.append("deadline=%s" % hermetic.wait_lock_waiters(L, 3, [idle], timeout=1))
idle.kill(); idle.wait()
os.close(fd)
for p in w:
    p.wait()
out.append("after=%d" % hermetic.lock_waiters(L))
try:
    hermetic.lock_waiters(os.path.join(hermetic.ROOT, "nosuchfile"))
    out.append("missing=no error")
except OSError:
    out.append("missing=OSError")
print(" ".join(out))
EOF
out=$(cd / && timeout 120 python3 -I "$T/lk.py" "$SRC/tests" 2>&1)
[ "$out" = "held=0 two=True count=2 ended=False deadline=False after=0 missing=OSError" ] \
  && ok "lock helpers (python): lock_waiters and wait_lock_waiters count the blocked writers, stop at once for a writer that ended and at the deadline, and a missing lock file is an error" || no "lock helpers (python): $out"

# 7a2. which lines of the lock table are a file's: the device decides when a line has it exactly, the inode alone only when no line does. The table
#      is a file in the format of /proc/locks, with one inode number per case so that one table serves all (a holder's line has FLOCK in the second
#      field, a waiter's has "->"). tmpfs, btrfs and overlay report an anonymous device (major 0), and a lock of another filesystem can have the inode
#      number of ours. Shell and python read the same table and must give the same numbers.
cat > "$T/locks.table" <<'EOF'
1: FLOCK  ADVISORY  WRITE 100 00:2b:500 0 EOF
1: -> FLOCK  ADVISORY  WRITE 101 00:2b:500 0 EOF
2: -> FLOCK  ADVISORY  WRITE 102 00:2c:500 0 EOF
3: -> FLOCK  ADVISORY  WRITE 103 08:01:500 0 EOF
4: FLOCK  ADVISORY  WRITE 200 00:2c:600 0 EOF
4: -> FLOCK  ADVISORY  WRITE 201 00:2c:600 0 EOF
4: -> FLOCK  ADVISORY  WRITE 202 00:2c:600 0 EOF
5: FLOCK  ADVISORY  WRITE 300 08:01:700 0 EOF
5: -> FLOCK  ADVISORY  WRITE 301 08:01:700 0 EOF
6: -> FLOCK  ADVISORY  WRITE 302 00:2b:700 0 EOF
7: -> FLOCK  ADVISORY  WRITE 400 08:02:800 0 EOF
8: FLOCK  ADVISORY  WRITE 500 00:2b:900 0 EOF
9: -> FLOCK  ADVISORY  WRITE 600 00:2c:901 0 EOF
10: FLOCK  ADVISORY  WRITE 700 08:01:902 0 EOF
10: -> FLOCK  ADVISORY  WRITE 701 08:01:902 0 EOF
10: -> FLOCK  ADVISORY  WRITE 702 08:01:902 0 EOF
11: FLOCK  ADVISORY  WRITE 700 08:01:902 0 EOF
11: -> FLOCK  ADVISORY  WRITE 701 08:01:902 0 EOF
11: -> FLOCK  ADVISORY  WRITE 702 08:01:902 0 EOF
12: -> FLOCK  ADVISORY  WRITE 801 00:2c:903 0 EOF
13: -> FLOCK  ADVISORY  WRITE 801 00:2c:903 0 EOF
14: -> FLOCK  ADVISORY  WRITE -1 00:2b:904 0 EOF
15: -> FLOCK  ADVISORY  WRITE -1 00:2b:904 0 EOF
EOF
# DEV:INO=WANT. 00:2b:500 has one waiter: the lines of 00:2c and of 08:01 with the same inode number are other files (the old rule counted all three).
# 00:2c:500 is the one line of that device. 00:2b:600: stat says 00:2b and the table 00:2c (what btrfs does): no line has the device exactly, so the inode
# alone decides, two waiters. 08:01:700: the anonymous line of the same inode number is not this file's. 08:01:800: another real device, not a match.
# 00:2b:900: a holder and no waiter. 00:2b:901: no line has the device, the inode alone, one waiter. 00:2b:999: no line at all.
# 08:01:902 and 00:2b:903: the table shows the same processes twice, two waiters and one. 00:2b:904: two lines without a process are two waiters.
cases="00:2b:500=1 00:2c:500=1 00:2b:600=2 08:01:700=1 08:01:800=0 00:2b:900=0 00:2b:901=1 00:2b:999=0 08:01:902=2 00:2b:903=1 00:2b:904=2"
sh_got=''
for c in $cases; do
  spec=${c%%=*}
  sh_got="$sh_got${sh_got:+ }$spec=$(lock_table_waiters "${spec%:*}" "${spec##*:}" < "$T/locks.table")"
done
[ "$sh_got" = "$cases" ] \
  && ok "lock table (shell): the device decides when a line has it exactly (a file of another device with the same inode number is not counted), the inode alone only when no line has it" || no "lock table (shell): got '$sh_got', want '$cases'"
cat > "$T/lt.py" <<'EOF'
import sys, os
sys.path.insert(0, sys.argv[1]); import hermetic
lines = open(sys.argv[2]).read().splitlines()
out = []
for c in sys.argv[3:]:
    spec = c.split("=")[0]
    major, minor, ino = spec.split(":")
    out.append("%s=%d" % (spec, hermetic.lock_table_waiters(lines, os.makedev(int(major, 16), int(minor, 16)), int(ino))))
print(" ".join(out))
EOF
# shellcheck disable=SC2086
py_got=$(cd / && python3 -I "$T/lt.py" "$SRC/tests" "$T/locks.table" $cases 2>&1)
[ "$py_got" = "$cases" ] && ok "lock table (python): the same table gives the same numbers as the shell helper" || no "lock table (python): got '$py_got', want '$cases'"

# 7b. python writes no bytecode into the source tree: python3 -I ignores PYTHONDONTWRITEBYTECODE, so the python3 first on PATH is a wrapper
#     that adds -B. A copy of bin/ and lib/ is run through qargi verbs that import lib modules (the help preamble); nothing may appear in it.
#     The control runs the same verb with the real python3 (the caller's PATH, the variable set as the suite sets it): it does write, so the
#     check can fail. python tests: the same in hermetic.py, started as tests/run.sh starts a step (PYTHONDONTWRITEBYTECODE=1, which lets the
#     python3 that imports hermetic.py skip its own bytecode; started by hand it writes tests/__pycache__, which git ignores).
copy_tool "$SRC" "$T/pyc" bin lib
find "$T/pyc" -name __pycache__ -prune -exec rm -rf {} +
"$T/pyc/bin/qargi" role list >/dev/null 2>&1; "$T/pyc/bin/qargi" project list >/dev/null 2>&1
n=$(find "$T/pyc" -name '*.pyc' | wc -l)
[ "$n" = 0 ] && [ "$(command -v python3)" = "$HERMETIC/bin/python3" ] && ok "no bytecode: running qargi verbs through the hermetic python3 writes no __pycache__" || no "bytecode: $n files, python3 is $(command -v python3): $(find "$T/pyc" -name '*.pyc' | head -3)"
PATH=${PATH#"$HERMETIC/bin:"} PYTHONDONTWRITEBYTECODE=1 "$T/pyc/bin/qargi" role list >/dev/null 2>&1
n=$(find "$T/pyc" -name '*.pyc' | wc -l)
[ "$n" -gt 0 ] && ok "no bytecode: the control (the real python3 with PYTHONDONTWRITEBYTECODE=1 under -I) does write, so the check can fail" || no "control wrote no bytecode: the check proves nothing"
rm -rf "$T/pyc"; copy_tool "$SRC" "$T/pyc" bin lib tests; find "$T/pyc" -name __pycache__ -prune -exec rm -rf {} +
out=$(cd / && env -i PATH="${PATH#"$HERMETIC/bin:"}" HOME="$T" PYTHONDONTWRITEBYTECODE=1 python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import hermetic, subprocess; subprocess.run(["python3", "-I", "-c", "import sys; sys.path.insert(0, sys.argv[2]); import help", "x", sys.argv[2]])' "$T/pyc/tests" "$T/pyc/lib" 2>&1)
[ "$(find "$T/pyc" -name '*.pyc' | wc -l)" = 0 ] && ok "no bytecode: a python test (hermetic.py) and what it starts with python3 -I write no __pycache__" || no "hermetic.py bytecode: $(find "$T/pyc" -name '*.pyc' | head -3) $out"
# the conformance suite starts the adapters and the guard again with sys.executable -I (lib/providers/*/adapter, lib/conformance/cases.py): they pass -B on when the
# process that starts them has it, so the suite, run here through the hermetic python3, leaves no bytecode in lib/. The control is the same suite with -B taken
# from the process (the real python3 under -I), which does write: the check can fail.
rm -rf "$T/pyc"; copy_tool "$SRC" "$T/pyc" bin lib tests agents; find "$T/pyc" -name __pycache__ -prune -exec rm -rf {} +
for p in claude-code claude-platform; do (cd "$T/pyc" && bash lib/conformance/run.sh "$p" >"$T/conf-$p.txt" 2>&1); done
[ "$(find "$T/pyc/lib" -name '*.pyc' | wc -l)" = 0 ] && grep -q '^ok' "$T/conf-claude-code.txt" && ok "no bytecode: the conformance suite of the shipped runtimes writes no __pycache__ under lib/" || no "conformance bytecode: $(find "$T/pyc/lib" -name '*.pyc' | head -3) $(grep -c '^FAIL' "$T"/conf-*.txt)"

# 8. the lint: the tests pass it; every rule finds its sample, and a clean sample is left alone
lint=$(python3 -I tests/hermetic_lint.py tests 2>&1); rc=$?
[ "$rc" = 0 ] && [ -z "$lint" ] && ok "lint: no test file breaks a rule" || no "lint of the tests: $lint"
lint=$(python3 -I tests/hermetic_lint.py tests/fixtures/hermetic-lint 2>&1)
for want in test_nosource.sh:source test_py.py:source test_tmp.sh:tmp test_pgrep.sh:pgrep test_sleep.sh:sleep test_py.py:sleep test_rm.sh:rm \
            test_port.sh:port test_lock.sh:lock test_clock.sh:clock test_py.py:clock test_absent.sh:absent; do
  grep -q "^${want%%:*}:[0-9]*: ${want##*:}:" <<<"$lint" && ok "lint: ${want%%:*} breaks rule ${want##*:}" || no "lint misses ${want%%:*} / ${want##*:}: $lint"
done
[ "$(grep -c '^test_tmp.sh:' <<<"$lint")" = 3 ] && [ "$(grep -c '^test_pgrep.sh:' <<<"$lint")" = 3 ] && [ "$(grep -c '^test_rm.sh:' <<<"$lint")" = 3 ] \
  && ok "lint: each line of a sample is found (three shared places, three ways to kill by pattern, three directories not made by the test)" || no "lint: lines found: $lint"
[ "$(grep -c '^test_absent.sh:' <<<"$lint")" = 7 ] && ok "lint: each of the seven short absent tokens of a sample is found (! grep, && no, a count of 0, an empty capture, one alternative of a pattern)" || no "lint: absent lines found: $lint"
# a fixed wait after a poll loop that is already closed (the loop before it does not enclose it: the old lint looked three lines back for a loop word and let each of the
# first three pass), and after a line whose trailing comment or message holds the word do (it opens no loop: the last two), and waits inside loops that are still open, in every shape a poll takes (none is a finding, also after a closed loop). The samples are written here, with SLEEP
# for the word, so that this file holds no wait of its own for the lint to read
mkdir -p "$T/lintsleep"
sed 's/SLEEP/sleep/g' > "$T/lintsleep/test_closed.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a fixed wait that comes after a poll loop that is already closed. Not run.
. tests/hermetic.sh
for _ in $(seq 1 50); do [ -e "$T/ready" ] && break; SLEEP 0.1; done
start_it & p=$!; SLEEP 1.5
for _ in $(seq 1 50); do [ -e "$T/ready" ] && break; SLEEP 0.1; done; SLEEP 1.5
while [ ! -e "$T/ready" ]; do
  step_it
done
SLEEP 2
start_it    # it starts the job; do not wait here
SLEEP 1
no "the step failed (do it again)"
SLEEP 1
check_it
EOF
sed 's/SLEEP/sleep/g' > "$T/lintsleep/test_open.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a wait inside a loop that is still open where the wait is, after a loop that is closed. Not run.
. tests/hermetic.sh
for _ in $(seq 1 3); do step_it; done
for _ in $(seq 1 50); do [ -e "$T/ready" ] && break; SLEEP 0.1; done
while [ ! -e "$T/ready" ]; do
  step_it
  SLEEP 0.1
done
for _ in $(seq 1 50)
do
  [ -e "$T/ready" ] && break
  if step_it; then
    SLEEP 0.2
  fi
done
until [ -e "$T/ready" ] || SLEEP 0.1; do :; done
for _ in $(seq 1 50); do [ -e "$T/ready" ] && break; for _ in 1 2; do SLEEP 0.1; done; done
echo 'for _ in $(seq 100); do [ -e "$1" ] && break; SLEEP 0.02; done' > "$T/fake.sh"
for _ in $(seq 1 5); do    # polls until it is ready; done when it is
  echo "step; done"        # a done in a message or a comment closes nothing
  SLEEP 0.1
done
EOF
lint=$(python3 -I tests/hermetic_lint.py "$T/lintsleep" 2>&1)
[ "$(grep -c '^test_closed.sh:[0-9]*: sleep:' <<<"$lint")" = 5 ] && [ "$(grep -c : <<<"$lint")" = 5 ] \
  && ok "lint: a fixed wait after a poll loop that is already closed (on the same line, on the line above, with a loop of several lines before it) or after a line whose comment or message says do (\"; do not\", \"(do it again)\") is found, five of five" || no "lint: closed-loop waits found: $lint"
grep -q '^test_open.sh' <<<"$lint" && no "lint flags a wait inside a loop that is still open: $(grep '^test_open' <<<"$lint")" \
  || ok "lint: a wait inside a loop that is still open (one line, many lines, the do on a line of its own, an until whose condition waits, a loop in a loop, the text of a fake, a done in a comment or a message) is not a finding, after a closed loop too"
grep -q '^test_clean.sh\|^test_pyclean.py' <<<"$lint" && no "lint flags a clean sample: $(grep '^test_clean\|^test_pyclean' <<<"$lint")" \
  || ok "lint: a poll loop, an allowed line, a comment, a quoted command and a short token that is present, whole-word, anchored, hyphenated or long are not findings"

# a `do` at the head of a line of a here-document, or of a line inside a quoted string of several lines, is text: it opens no loop, so the fixed wait after it is
# still found (the old lint counted every `do` from the top of the file, and the wait of each later line passed). Each of the four forms of a here-document (<<WORD,
# <<-WORD with a tab before the closing line, <<'WORD', <<"WORD") and both quotes of a string are a sample. A `do` that the reader took for a loop and never
# meets a `done` counts only for the next hundred lines. The waits that a fake holds in its own loop, in a here-document or in a string, are not findings, and
# nor is a wait in a loop that encloses a here-document. The samples are written with SLEEP for the word, as above.
mkdir -p "$T/lintdo"
sed 's/SLEEP/sleep/g' > "$T/lintdo/test_heredoc.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a `do` at the head of a line of a here-document, then a fixed wait. Not run.
. tests/hermetic.sh
cat > "$T/fake.sh" <<TXT
for _ in 1 2 3
do
  step_it
TXT
SLEEP 1
cat > "$T/fake.sh" <<'TXT'
while true
do
TXT
SLEEP 1
cat > "$T/fake.sh" <<"TXT"
do
TXT
SLEEP 1
cat > "$T/fake.sh" <<-TXT
	until false
	do
	TXT
SLEEP 1
cat <<TXT | grep -q fake; SLEEP 1
do
TXT
cat <<A > "$T/one"; cat <<B > "$T/two"
do
A
do
B
SLEEP 1
EOF
sed 's/SLEEP/sleep/g' > "$T/lintdo/test_string.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a `do` at the head of a line inside a quoted string of several lines, then a fixed wait. Not run.
. tests/hermetic.sh
echo "for _ in 1 2 3
do
  step_it" > "$T/fake.sh"
SLEEP 1
printf '%s\n' 'while true
do' > "$T/fake.sh"
SLEEP 1
msg="the first line of a message
do it again
and again"; SLEEP 1
EOF
{
  echo '#!/usr/bin/env bash'
  echo '# A sample for tests/test_hermetic.sh: a do that never meets a done counts for a hundred lines, not for the rest of the file. Not run.'
  echo '. tests/hermetic.sh'
  echo 'step_it; do'
  echo 'SLEEP 1'
  for _ in $(seq 1 120); do echo 'step_it'; done
  echo 'SLEEP 1'
} | sed 's/SLEEP/sleep/g' > "$T/lintdo/test_far.sh"
sed 's/SLEEP/sleep/g' > "$T/lintdo/test_open.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: waits that a loop encloses, with here-documents and strings of several lines around them. Not run.
. tests/hermetic.sh
cat > "$T/fake.sh" <<TXT
while [ ! -e "$T/ready" ]
do
  SLEEP 0.1
done
TXT
cat > "$T/fake.sh" <<'TXT'
for _ in 1 2 3; do
  step_it
  SLEEP 0.1
done
TXT
for _ in $(seq 1 5); do
  cat <<TXT > "$T/note"
a line of the note
TXT
  SLEEP 0.1
done
echo "for _ in 1 2 3
do
  SLEEP 0.1
done" > "$T/fake.sh"
for _ in $(seq 1 5); do echo "a message
that goes on"; SLEEP 0.1; done
EOF
# a quote inside a `$( )` that is inside a string is a quote of its own (the first line below pairs its double quotes with nothing that comes later), so no
# string of several lines starts there that would hide the comment on the next line from the lint: the wait after it is found; and `<<` inside arithmetic
# opens no here-document
sed 's/SLEEP/sleep/g' > "$T/lintdo/test_nested.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a quote nested in a command substitution, a comment that says do, a fixed wait. Not run.
. tests/hermetic.sh
printf x > "$D/$(printf 'q"uote')"; finish
start_it   # it starts the job; do not wait here
SLEEP 1
echo 'done'
EOF
sed 's/SLEEP/sleep/g' > "$T/lintdo/test_arith.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: `<<` in arithmetic is no here-document. Not run.
. tests/hermetic.sh
x=$(( 1 << EOT )); y=$((n<<EOT)); (( z << EOT ))
SLEEP 1
EOT
EOF
# a here-document inside a string (`"$(cat <<EOF ... EOF)"`) is a here-document: its body is skipped, whatever quote it holds (the apostrophe of the second line below),
# so the string ends at the `)"` line, not at the end of the file, and the wait after the loop is found; and `$'it\'s'` is one quoted word, with the backslash escape
{
  sed 's/SLEEP/sleep/g' <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a here-document in a command substitution in a string, with an apostrophe in its body. Not run.
. tests/hermetic.sh
while step_it; do
  v="$(cat <<TXT
it's a note
TXT
)"
done
SLEEP 1
echo 'done'
EOF
  for _ in $(seq 1 300); do echo 'step_it'; done
} > "$T/lintdo/test_hdq.sh"
sed 's/SLEEP/sleep/g' > "$T/lintdo/test_ansic.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: an ANSI-C quote with an escaped apostrophe in a loop, then a fixed wait after the loop. Not run.
. tests/hermetic.sh
for _ in 1 2; do
  printf %s $'it\'s' > "$T/note"
  step_it
done
SLEEP 1
echo 'done'
EOF
{
  echo '#!/usr/bin/env bash'
  echo '# A sample for tests/test_hermetic.sh: a quoted string that no line closes within the limit is not followed. Not run.'
  echo '. tests/hermetic.sh'
  echo 'msg="the first line of a long message'
  for _ in $(seq 1 150); do echo 'one more line of the message'; done
  echo 'the last line"'
  echo 'SLEEP 1'
} | sed 's/SLEEP/sleep/g' > "$T/lintdo/test_cap.sh"
lint=$(python3 -I tests/hermetic_lint.py "$T/lintdo" 2>&1)
[ "$(grep -c '^test_hdq.sh:[0-9]*: sleep:' <<<"$lint")" = 1 ] && grep -q '^test_hdq.sh:10: sleep:' <<<"$lint" && grep -q '^test_ansic.sh:8: sleep:' <<<"$lint" \
  && ok "lint: a fixed wait after a loop, after a here-document in a string with an apostrophe in its body, and one after a loop with \$'it\\'s' in it, are found" || no "lint: here-document in a string, ANSI-C quote: $lint"
[ "$(grep -c '^test_cap.sh:[0-9]*: sleep:' <<<"$lint")" = 1 ] \
  && ok "lint: a wait after a quoted string that no line closes within the limit is found" || no "lint: long string: $lint"
# the reading of a file (layout): the longest run of lines that go on with a string, and the lines of here-document bodies
for f in test_hdq.sh test_cap.sh; do
  longest_string=$(python3 -I -c '
import sys
sys.path.insert(0, "tests")
import hermetic_lint as h
region = h.layout(open(sys.argv[1]).read().split("\n"))[1]
print(max([region.count(r) for r in region if r and r[0] == "s"] or [0]), h.MAX_STRING_LINES)
' "$T/lintdo/$f")
  read -r len limit <<<"$longest_string"
  [ "$len" -lt "$limit" ] && [ "$len" -lt 10 ] && ok "lint: $f holds no string of several lines longer than $len lines (the limit is $limit)" || no "lint: a string of $len lines in $f (the limit is $limit)"
done
[ "$(grep -c '^test_nested.sh:[0-9]*: sleep:' <<<"$lint")" = 1 ] && grep -q '^test_nested.sh:6: sleep:' <<<"$lint" \
  && ok "lint: a fixed wait after a comment that says do, after a line with a quote nested in a command substitution, is found" || no "lint: nested quote wait found: $lint"
# the reading of a file (layout): the lines that are a here-document body or go on with a string, per file
longest_string=$(python3 -I -c '
import sys
sys.path.insert(0, "tests")
import hermetic_lint as h
region = h.layout(open(sys.argv[1]).read().split("\n"))[1]
print(sum(1 for r in region if r and r[0] == "h"), max([region.count(r) for r in region if r and r[0] == "s"] or [0]))
' "$T/lintdo/test_arith.sh")
[ "$longest_string" = "0 0" ] && ok "lint: << in arithmetic (( )) and \$(( )) starts no here-document" || no "lint: arithmetic read as a here-document: $longest_string"
longest_string=$(python3 -I -c '
import sys
sys.path.insert(0, "tests")
import hermetic_lint as h
region = h.layout(open(sys.argv[1]).read().split("\n"))[1]
print(max([region.count(r) for r in region if r and r[0] == "s"] or [0]))
' tests/test_packs_claude_hostile.sh)
[ "$longest_string" -lt 20 ] && ok "lint: the quotes nested in a command substitution of test_packs_claude_hostile.sh start no string of several lines (the longest is $longest_string lines)" || no "lint: a string of $longest_string lines in test_packs_claude_hostile.sh"
[ "$(grep -c '^test_heredoc.sh:[0-9]*: sleep:' <<<"$lint")" = 6 ] \
  && ok "lint: a fixed wait after a here-document whose line begins with do (<<WORD, <<'WORD', <<\"WORD\", <<-WORD, one that ends a line with a command, two on a line) is found, six of six" || no "lint: here-document waits found: $lint"
[ "$(grep -c '^test_string.sh:[0-9]*: sleep:' <<<"$lint")" = 3 ] \
  && ok "lint: a fixed wait after a quoted string of several lines with a do at the head of a line (double quotes, single quotes, a message) is found, three of three" || no "lint: string waits found: $lint"
[ "$(grep -c '^test_far.sh:[0-9]*: sleep:' <<<"$lint")" = 1 ] && grep -q '^test_far.sh:126: sleep:' <<<"$lint" \
  && ok "lint: a do that never meets a done counts for a hundred lines (the wait after it is not a finding, the wait a hundred and twenty lines on is)" || no "lint: far wait found: $lint"
[ "$(grep -c : <<<"$lint")" = 15 ] && ! grep -q '^test_open.sh' <<<"$lint" \
  && ok "lint: the waits of a fake's own loop (in a here-document, in a string) and a wait in a loop around a here-document are not findings" || no "lint: here-document samples: $lint"

# the delimiter of a here-document is the whole shell word (`true-data` is not `true`; a quoted or escaped word is the word without its quotes). Each sample is a loop
# that the word closes (its body ends at the whole word, and the `done` after it is code), then a fixed wait that must be found; the line that follows it is the word
# that a reader of its first letters would take, which would then hide the `done` and the wait. The samples are written with SLEEP for the word.
mkdir -p "$T/lintcont"
sed 's/SLEEP/sleep/g' > "$T/lintcont/test_word.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: the delimiter of a here-document is the whole word, so its body ends at that word and the done after it closes the loop. Not run.
. tests/hermetic.sh
for item in one; do
  cat <<true-data
sample
true-data
done
SLEEP 1
true
for item in one; do
  cat <<x.y
sample
x.y
done
SLEEP 1
x
for item in one; do
  cat <<7z
sample
7z
done
SLEEP 1
7
for item in one; do
  cat <<a\ b
sample
a b
done
SLEEP 1
a
for item in one; do
  cat <<"q r"
sample
q r
done
SLEEP 1
q
for item in one; do
  cat <<'s'-t
sample
s-t
done
SLEEP 1
s
EOF
lint=$(python3 -I tests/hermetic_lint.py "$T/lintcont" 2>&1)
[ "$(grep -c '^test_word.sh:[0-9]*: sleep:' <<<"$lint")" = 6 ] && [ "$(grep -c : <<<"$lint")" = 6 ] \
  && ok "lint: a fixed wait after a here-document whose delimiter is a whole word that begins like a shorter one (true-data, x.y, 7z, a\\ b, \"q r\", 's'-t) is found, six of six" || no "lint: delimiter word waits found: $lint"
python3 -I - <<'PY' && ok "lint: heredoc_word reads the whole word, removes its quotes, and declines a word it cannot read" || no "lint: heredoc_word"
import sys
sys.path.insert(0, "tests")
import hermetic_lint as h
for text, want in (("true-data", ("true-data", 9)), ("EOF;", ("EOF", 3)), ("'a b'c; x", ("a bc", 6)), ('"q r")', ("q r", 5)), ("a\\ b x", ("a b", 4)),
                   ('""', ("", 2)), ("A|B", ("A", 1)), ("", None), (" x", None), ("'open", None), ('"open', None), ("a\\", None), ("$'a'", None), ("a`b`", None)):
    got = h.heredoc_word(text, 0)
    assert got == want, (text, got, want)
PY

# a command can go on past the line that starts a here-document (a backslash at the end of the line), and the body then begins after its last line: a `done` of the
# continuation is code that closes the loop, and the body that follows it is text. The first sample is a loop that the continuation closes, then a fixed wait that must
# be found (the previous lint reads the body from the next physical line and hides that `done`); the second is a loop that a `done` in such a body must not close.
sed 's/SLEEP/sleep/g' > "$T/lintcont/test_cont.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a command that goes on past the line of its here-document closes the loop there, then a fixed wait. Not run.
. tests/hermetic.sh
for item in one; do
  cat <<DATA \
    >/dev/null; done
sample
DATA
SLEEP 1
for item in one; do
  cat <<ONE \
    | cat <<TWO \
    >/dev/null; done
first
ONE
second
TWO
SLEEP 1
EOF
sed 's/SLEEP/sleep/g' > "$T/lintcont/test_contopen.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: the body of a here-document that a continued command starts holds a done, which closes no loop. Not run.
. tests/hermetic.sh
for item in one; do
  cat <<DATA \
    >/dev/null
a line of the body
done
DATA
  SLEEP 0.1
done
for item in one; do
  step_it # a comment that ends with a backslash \
  cat <<DATA
done
DATA
  SLEEP 0.1
done
EOF
lint=$(python3 -I tests/hermetic_lint.py "$T/lintcont" 2>&1)
[ "$(grep -c '^test_cont.sh:[0-9]*: sleep:' <<<"$lint")" = 2 ] && grep -q '^test_cont.sh:9: sleep:' <<<"$lint" && grep -q '^test_cont.sh:18: sleep:' <<<"$lint" \
  && ok "lint: a fixed wait after a loop that a command closes past the line of its here-document (one here-document, two) is found, two of two" || no "lint: continued here-document waits found: $lint"
grep -q '^test_contopen.sh' <<<"$lint" && no "lint flags a wait in a loop that a continued here-document holds open: $(grep '^test_contopen' <<<"$lint")" \
  || ok "lint: a done in the body of a here-document that a continued command starts, and a comment that ends with a backslash, close no loop: the wait in the loop is not a finding"

# a quote that the command of a here-document opens (on its line, outside any string) and leaves open does not end the command at its newline: the body begins after
# the line that closes it, and a `done` there is code. The first two samples are a loop that the closing line ends, with the here-document first and then with a
# continuation between them, then a fixed wait that must be found; the third holds a `done` in the body, which closes no loop. (A here-document inside a string,
# `"$(cat <<EOF`, still has its body on the next line: test_hdq.sh above.)
sed 's/SLEEP/sleep/g' > "$T/lintcont/test_quote.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a here-document, then a string of several lines that the command goes on with and a done that closes the loop, then a fixed wait. Not run.
. tests/hermetic.sh
for item in one; do
  cat <<D; echo "x
y"; done
body
D
SLEEP 1
EOF
sed 's/SLEEP/sleep/g' > "$T/lintcont/test_quotecont.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: a here-document, a continuation, then a string of several lines and a done that closes the loop, then a fixed wait. Not run.
. tests/hermetic.sh
for item in one; do
  cat <<D \
    ; echo "a
b"; done
body
D
SLEEP 1
EOF
sed 's/SLEEP/sleep/g' > "$T/lintcont/test_quoteopen.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: the body of a here-document that starts before a string of several lines holds a done, which closes no loop. Not run.
. tests/hermetic.sh
for item in one; do
  cat <<D; echo "x
y"
done
D
  SLEEP 0.1
done
EOF
lint=$(python3 -I tests/hermetic_lint.py "$T/lintcont" 2>&1)
[ "$(grep -c '^test_quote\(cont\)\?.sh:[0-9]*: sleep:' <<<"$lint")" = 2 ] && grep -q '^test_quote.sh:9: sleep:' <<<"$lint" && grep -q '^test_quotecont.sh:10: sleep:' <<<"$lint" \
  && ok "lint: a fixed wait after a loop that a string of several lines closes on the line of a here-document's command (the body after that line; with a continuation too) is found, two of two" || no "lint: quoted here-document waits found: $lint"
grep -q '^test_quoteopen.sh' <<<"$lint" && no "lint flags a wait in a loop that a here-document before a string holds open: $(grep '^test_quoteopen' <<<"$lint")" \
  || ok "lint: a done in the body of a here-document that starts before a string of several lines closes no loop: the wait in the loop is not a finding"

# Bash folds a backslash at the end of a line of an unquoted here-document before it compares the line with the delimiter, so the two lines `tr\` and `ue` close a
# here-document that `<<true` opens; a quoted delimiter (<<'true', <<\true) reads the body as it is, and an even run of backslashes folds nothing. The first sample
# is a loop whose here-document the folded lines close, then the real `done`, a `true` command and a fixed wait that must be found (the physical-line search used
# `true` for the delimiter and took the real `done` for text), and the same with <<- (the tabs at the start of the folded line are stripped); the second has the lines
# of a quoted body, of a body with two backslashes, and of a <<- body whose second line has tabs (not stripped, so no fold makes the delimiter), where a `done` is text and
# the wait in the loop is not a finding.
mkdir -p "$T/lintfold"
sed 's/SLEEP/sleep/g' > "$T/lintfold/test_fold.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: an unquoted here-document that two lines of a folded delimiter close, the done of the loop, then a fixed wait. Not run.
. tests/hermetic.sh
for item in one; do
  cat <<true
tr\
ue
done
true
SLEEP 1
for item in one; do
  cat <<-true
	tr\
ue
done
SLEEP 1
EOF
sed 's/SLEEP/sleep/g' > "$T/lintfold/test_foldquoted.sh" <<'EOF'
#!/usr/bin/env bash
# A sample for tests/test_hermetic.sh: quoted or unfolded here-document bodies hold a done that closes no loop. Not run.
. tests/hermetic.sh
for item in one; do
  cat <<'true'
tr\
ue
done
true
  cat <<\true
tr\
ue
done
true
  cat <<true
tr\\
ue
done
true
  SLEEP 0.1
done
for item in one; do
  cat <<-true
	tr\
		ue
x\
	true
done
	true
  SLEEP 0.1
done
EOF
lint=$(python3 -I tests/hermetic_lint.py "$T/lintfold" 2>&1)
[ "$(grep -c '^test_fold.sh:[0-9]*: sleep:' <<<"$lint")" = 2 ] && grep -q '^test_fold.sh:10: sleep:' <<<"$lint" && grep -q '^test_fold.sh:16: sleep:' <<<"$lint" \
  && ok "lint: a fixed wait after a loop that the folded lines of an unquoted here-document delimiter (tr\\ ue, and with <<-) leave to a real done is found, two of two" || no "lint: folded here-document waits found: $lint"
grep -q '^test_foldquoted.sh' <<<"$lint" && no "lint flags a wait in a loop whose quoted or unfolded here-document body holds a done: $(grep '^test_foldquoted' <<<"$lint")" \
  || ok "lint: a quoted delimiter, an even run of backslashes and a <<- line that went on read the body as bash does: no fold, the done in the body closes no loop"
python3 -I - <<'PY' && ok "lint: heredoc_bodies ends a body at the folded delimiter and keeps the physical line where it ended" || no "lint: heredoc_bodies folding"
import sys
sys.path.insert(0, "tests")
import hermetic_lint as h
lines = ["a", "tr\\", "ue", "z", "true"]
assert h.heredoc_bodies(lines, 0, [(False, "true", False, True)]) == ([(0, 1)], 3)
assert h.heredoc_bodies(lines, 0, [(False, "true", False, False)]) == ([(0, 4)], 5)
PY

# CONTRIBUTING.md lists the rules of the lint and the legacy lint: a rule added to the code must be named there
missing=''
for r in $(python3 -I -c 'import sys; sys.path.insert(0, "tests"); import hermetic_lint; print(*hermetic_lint.RULES)'); do
  grep -q "\`$r\` (" CONTRIBUTING.md || missing="$missing $r"
done
grep -q 'tests/test_legacy_lint.py' CONTRIBUTING.md || missing="$missing legacy-lint"
[ -z "$missing" ] && ok "CONTRIBUTING.md names every rule of the hermetic lint and the legacy lint" || no "CONTRIBUTING.md does not name:$missing"

[ $fail = 0 ] && echo "hermetic: all passed"
exit $fail

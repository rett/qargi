# shellcheck shell=bash
# Sourced by every shell test, right after `set -u`. Makes the test independent of the caller. The environment is the caller's with an
# allowlist applied as explicit exports and unsets (a full `env -i` would drop what the tests need to find their tools, the PATH
# search for git, jq and python3 and the shell's own variables, and every test would then have to rebuild it): no ANTHROPIC_* or QARGI_*
# variable gets through, nor the variables a session of the first runtime sets (CLAUDECODE; CLAUDE_CONFIG_DIR, its sign-in
# and settings; CLAUDE_CODE_SHELL and CLAUDE_CODE_SHELL_PREFIX, the shell and the wrapper of its commands; CLAUDE_ENV_FILE, a file its
# hooks append to; and the variables the release tests' stubs read, which a test gives to one command: PR_TEST_*, DIE_BEFORE, DIE_AFTER, DIE_ARM,
# DIE_FLAG, LOSE_PUSH and TIP_OUTAGE, so a caller that has one set does not bend a stub that was given none; and SUITE_SKIPS, the skip report of the step: what a
# shell test prints with the word skip is read from its log, tests/run.sh, and nothing it starts writes there); HOME, TMPDIR, qargi's config and state are fresh directories under one temporary directory (HERMETIC); the
# first program on PATH named after a runtime's client (ant, claude, codex, grok, gemini and each runtime and command word of
# lib/providers/*.json) is a native stop in HERMETIC/stop, right after HERMETIC/bin, made by tests/hermetic.py (read it there): it prints
# that the real tool is not available and exits 127, so a test that did not bring its own fake cannot reach the real tools, not even through
# a local run's ladder, which passes over a script and would go on down PATH to the host's client; an installed qargi of the host is not on PATH
# (hide_tool of tests/hermetic.py), so a step that relies on one fails here as on a host without; the
# locale, time zone and umask are fixed (LANG=C.UTF-8, TZ=UTC, umask 022); git reads no configuration of the host or the user
# (GIT_CONFIG_GLOBAL=/dev/null, GIT_CONFIG_NOSYSTEM=1), has a default branch name and starts no maintenance in the background after a commit (a repository that is pushed to needs maintenance.auto=false of its own), both from the environment (no identity: a test that commits sets
# its own, in the repository or in GIT_AUTHOR_*, as it did when HOME was a fresh directory); no
# GIT_DIR, GIT_WORK_TREE, SSH_AUTH_SOCK, SSH_ASKPASS, PYTHONPATH or PYTHONSTARTUP; python writes no bytecode into the source tree
# (PYTHONDONTWRITEBYTECODE is ignored under `python3 -I`, which qargi's scripts and the tests use throughout, so the first `python3` on PATH
# is a wrapper that adds -B; tests/test_hermetic.sh checks that a run, the conformance suite included, leaves no __pycache__: the provider adapters, the
# guard command they run and lib/conformance/cases.py start python again with sys.executable -I and pass -B on when the process that starts them has it;
# in a suite run the wrapper also reads the run's bytecode cache, tests/bytecode.py: QARGI_TEST_PYC is the one QARGI_* variable read here, before it is
# cleared; a test started by hand has no cache and the plain wrapper)
# and reads no user site; output has no colour, 80 columns, a dumb terminal. A test overrides any of this after sourcing (most set their
# own QARGI_CONF, QARGI_STATE, HOME and a fake ant). The temporary directory is removed when the test exits. tests/hermetic.py is the
# same environment for the python tests.
# A test stops when mktemp fails (exit status 1, or 143 when the call is inside $(...)): the directory it makes its files in is gone
# (TMPDIR removed under it, as logind does to /dev/shm when the user's last session ends and RemoveIPC is on). Without the stop,
# T=$(mktemp -d) and w=$(mktemp -d "$T/w.XXXXXX") come back empty and the test goes on in /, in $HOME or in the checkout it runs from.
_pyc=${QARGI_TEST_PYC:-}   # the bytecode cache of the suite run (tests/run.sh), or empty
for _v in $(compgen -e); do case $_v in ANTHROPIC_*|QARGI_*|PR_TEST_*) unset "$_v";; esac; done
unset _v CLAUDECODE CLAUDE_CONFIG_DIR CLAUDE_CODE_MANAGED_SETTINGS_PATH CLAUDE_CODE_SAFE_MODE CLAUDE_CODE_SIMPLE CLAUDE_CODE_SHELL CLAUDE_CODE_SHELL_PREFIX CLAUDE_ENV_FILE DIE_BEFORE DIE_AFTER DIE_ARM DIE_FLAG LOSE_PUSH TIP_OUTAGE SUITE_SKIPS XDG_CACHE_HOME
mktemp() {
  command mktemp "$@" && return 0
  printf 'hermetic test: mktemp %s failed (TMPDIR=%s): the test stops before it works outside its temporary directory\n' "$*" "${TMPDIR:-unset}" >&2
  kill -TERM "$$"; exit 1
}
if [ -n "${TMPDIR:-}" ] && { [ ! -d "$TMPDIR" ] || [ ! -w "$TMPDIR" ]; }; then
  printf 'hermetic test: TMPDIR=%s is not a writable directory: the test does not run\n' "$TMPDIR" >&2; exit 1
fi
HERMETIC=$(command mktemp -d) || { echo "hermetic test: cannot make a temporary directory" >&2; exit 1; }
mkdir -p "$HERMETIC/home" "$HERMETIC/bin" "$HERMETIC/tmp"
# the native stops (tests/hermetic.py): a test does not run without them
_path=$(python3 -I "$(dirname "${BASH_SOURCE[0]}")/hermetic.py" stop "$HERMETIC/stop" "$HERMETIC/path") \
  || { echo "hermetic test: cannot make the native stops in $HERMETIC/stop" >&2; rm -rf "$HERMETIC"; exit 1; }
# the wrapper: the real python3 with -B. `python3 -I` ignores PYTHONDONTWRITEBYTECODE, and every qargi script and test starts that way.
# In a suite run it also names the bytecode cache of the run (tests/bytecode.py), through HERMETIC/pyc: a directory of the test's own that links the parts of
# the cache to the paths python looks for them under (the source's path below the prefix), so that a copy of the tool gets a link of its own (link_bytecode)
# and nothing is written to the cache, which every test shares. A cache this test could write to is not used (it is not finished, or the user is root, whom
# no mode stops), nor one of another user, who could change it. compileall is started without it: what it compiles belongs beside the source (install.sh), not in a cache.
# So are lib/prepared_request.py and lib/local_run.py: `agent for` knows them by the command line of the process that asks it (request_lookup of lib/agent.sh,
# which takes no option but -B and -I before the script), and would answer them as a call from outside a run; what these two start reads the cache.
HERMETIC_PYC=
if [ -n "$_pyc" ] && [ -f "$_pyc/roots" ] && [ -O "$_pyc" ] && [ ! -w "$_pyc" ] && [ ! -w "$_pyc/lib" ]; then HERMETIC_PYC=$_pyc; fi
# link_bytecode DIR: python3 finds the compiled modules of DIR/lib, a checkout or a copy of the tool, in the cache; a module of DIR that was edited is
# compiled from its source (the cache is checked by hash). Does nothing without a cache.
link_bytecode() {
  local d
  [ -n "$HERMETIC_PYC" ] && d=$(cd "$1" 2>/dev/null && pwd -P) || return 0
  mkdir -p "$HERMETIC/pyc$d/bin" "$HERMETIC/pyc$d/tests" && ln -sfn "$HERMETIC_PYC/lib" "$HERMETIC/pyc$d/lib"   # bin and tests: for a path spelled bin/../lib
}
if [ -n "$HERMETIC_PYC" ]; then
  while IFS= read -r _d; do mkdir -p "$HERMETIC/pyc${_d%/*}" && ln -sfn "$HERMETIC_PYC/std$_d" "$HERMETIC/pyc$_d"; done < "$HERMETIC_PYC/roots"
  link_bytecode "$(dirname "${BASH_SOURCE[0]}")/.."
fi
if _py=$(command -v python3); then
  if [ -n "$HERMETIC_PYC" ]; then
    printf '#!/bin/sh\ncase "$*" in *compileall*|*/lib/prepared_request.py*|*/lib/local_run.py*) exec %s -B "$@";; esac\nexec %s -B -X pycache_prefix=%s "$@"\n' "'$_py'" "'$_py'" "'$HERMETIC/pyc'" > "$HERMETIC/bin/python3"
  else
    printf '#!/bin/sh\nexec %s -B "$@"\n' "'$_py'" > "$HERMETIC/bin/python3"
  fi
  chmod 755 "$HERMETIC/bin/python3"
fi
unset _py _pyc _d
export HOME=$HERMETIC/home QARGI_CONF=$HERMETIC/conf QARGI_STATE=$HERMETIC/state PATH=$HERMETIC/bin:$HERMETIC/stop:$_path
unset _path
export XDG_CONFIG_HOME=$HERMETIC/home/.config XDG_STATE_HOME=$HERMETIC/home/.local/state
# what the test and the verbs it runs make with mktemp goes into the test's own temporary directory (HERMETIC), removed with it; the
# directory of the caller (HERMETIC's parent) is left as it was
export TMPDIR=$HERMETIC/tmp
if locale -a 2>/dev/null | grep -qix 'c\.utf-\?8'; then export LANG=C.UTF-8; else export LANG=C; fi
unset LC_ALL LANGUAGE
export TZ=UTC NO_COLOR=1 COLUMNS=80 TERM=dumb PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE SSH_AUTH_SOCK SSH_ASKPASS PYTHONPATH PYTHONSTARTUP
umask 022
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0
export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=init.defaultBranch GIT_CONFIG_VALUE_0=master
export GIT_CONFIG_KEY_1=maintenance.auto GIT_CONFIG_VALUE_1=false   # a commit starts no maintenance in the background, whose lock file comes and goes while a test copies the repository
trap 'kill_bg; rm -rf "$HERMETIC"' EXIT

# spawn_bg CMD [ARG...] [REDIRECTIONS]: starts CMD in the background, writes its pid to HERMETIC/pids and leaves it in SPAWNED_PID.
# kill_bg kills every pid spawn_bg recorded, by pid (never by a pattern over the command lines, which also finds the processes of other
# runs). The EXIT trap of this file calls kill_bg; a test that sets its own EXIT trap calls kill_bg in it.
spawn_bg() { "$@" & SPAWNED_PID=$!; echo "$SPAWNED_PID" >> "$HERMETIC/pids"; }
kill_bg() {
  local p
  [ -f "$HERMETIC/pids" ] || return 0
  while read -r p; do kill "$p" 2>/dev/null; done < "$HERMETIC/pids"
  : > "$HERMETIC/pids"
}

# Waiting for a writer that is blocked on a lock. A fixed `sleep` guesses how long the writer takes to reach the lock: too short on a slow host
# (the test then looks at a writer that has not blocked yet), too long on a fast one. The kernel knows: a process blocked on a lock is a line
# of /proc/locks that begins "N: ->" and carries the device and inode of the lock file (Linux only, as flock and the rest of the suite).
# lock_table_waiters DEV INO: reads a lock table (the format of /proc/locks) on its standard input and prints the number of processes blocked on a
# lock of the file DEV:INO (DEV as stat gives it, "MM:mm" in hex). A line names the file by device and inode. The device decides, and the inode
# with it: the lines of the table with this device and inode (a holder's or a waiter's) are the file's. Only when no line of the table has this
# device exactly is the inode alone taken, and only for a line with an anonymous device (major number 0), or when stat reports one: btrfs and an
# overlay report one device to stat and another to /proc/locks. With an exact match, the file of another filesystem that has the same inode
# number (a tmpfs, a btrfs subvolume) is not counted. A process counts once: the kernel hands out a long table in parts, and a lock taken
# elsewhere between two parts can show the same waiter again. A line without a process (0 or -1, one the reader cannot see) counts as it is.
lock_table_waiters() {
  awk -v dev="$1" -v ino="$2" '
    function fresh(kind, pid) { return pid + 0 <= 0 || !seen[kind, pid]++ }
    { for (i = 3; i <= NF; i++) {
        if (split($i, q, ":") != 3 || q[3] != ino) continue
        if (q[1] ":" q[2] == dev) { exact = 1; if ($2 == "->" && fresh("e", $(i - 1))) ne++ }
        else if ($2 == "->" && (q[1] ~ /^0+$/ || dev ~ /^00:/) && fresh("l", $(i - 1))) nl++
        break } }
    END { print (exact ? ne : nl) + 0 }'
}
# flock_waiters FILE: prints the number of `flock` commands that sleep with FILE open, which they do only while they wait for its lock.
flock_waiters() {
  local d s f n=0
  for d in /proc/[0-9]*; do
    { read -r s < "$d/comm"; } 2>/dev/null && [ "$s" = flock ] && { read -r s < "$d/stat"; } 2>/dev/null && [[ ${s##*) } = S* ]] || continue
    for f in "$d"/fd/*; do [ ! "$f" -ef "$1" ] || { n=$((n + 1)); break; }; done
  done
  echo "$n"
}
# lock_waiters FILE: prints the number of processes blocked on a lock of FILE (lock_table_waiters over /proc/locks); fails (and prints 0) when
# FILE does not exist. Outside the initial pid namespace the table leaves out a lock whose taker has ended (`flock FD`), and with it its
# waiters: the flock commands that wait are counted instead when they are more (lib/lane.py lists_every_lock).
lock_waiters() {
  local dev ino
  dev=$(printf '%02x:%02x' "$(stat -c %Hd "$1")" "$(stat -c %Ld "$1")") && ino=$(stat -c %i "$1") || { echo 0; return 1; }
  local n m=0
  n=$(lock_table_waiters "$dev" "$ino" < /proc/locks)
  [ "$(stat -Lc %i /proc/self/ns/pid 2>/dev/null)" = 4026531836 ] || m=$(flock_waiters "$1")
  echo $((n > m ? n : m))
}
# other_group: prints a group of the caller that is not its first, or nothing. The overflow group is none: it stands for every group that is
# not mapped in this user namespace, and chgrp to it fails.
other_group() { id -G | tr ' ' '\n' | grep -vx -e "$(id -g)" -e "$(cat /proc/sys/kernel/overflowgid 2>/dev/null || echo 65534)" | head -1; }
# wait_lock_waiters FILE N [PID...]: polls (50 ms) until at least N processes are blocked on a lock of FILE (status 0). Stops at once with
# status 1 when one of the PIDs (the writers the test started) has ended before that, since a writer that ended did not block, and with
# status 1 after LOCK_WAIT_SECS seconds (60). The test asserts the status: a writer that never blocks fails it.
wait_lock_waiters() {
  local f=$1 n=$2 p end
  shift 2
  end=$((SECONDS + ${LOCK_WAIT_SECS:-60}))
  while :; do
    [ "$(lock_waiters "$f")" -ge "$n" ] && return 0
    for p in "$@"; do kill -0 "$p" 2>/dev/null || return 1; done
    [ "$SECONDS" -lt "$end" ] || return 1
    sleep 0.05
  done
}
# hold_lock FILE: takes an exclusive flock on FILE (made if missing) in a background process and returns once it holds it; the process
# is in HOLD_PID. release_lock lets go and waits for it; the process lets go on its own after 60 seconds, and kill_bg ends it with the
# test. One lock at a time.
hold_lock() {
  HOLD_DIR=$(mktemp -d "$HERMETIC/tmp/hold.XXXXXX")
  spawn_bg flock -x -F "$1" timeout 60 sh -c ': > "$1/held"; until [ -e "$1/release" ]; do sleep 0.05; done' sh "$HOLD_DIR"
  HOLD_PID=$SPAWNED_PID
  local end=$((SECONDS + 30))
  until [ -e "$HOLD_DIR/held" ]; do
    kill -0 "$HOLD_PID" 2>/dev/null && [ "$SECONDS" -lt "$end" ] || { echo "hermetic test: could not take the lock $1" >&2; return 1; }
    sleep 0.05
  done
}
release_lock() {
  : > "$HOLD_DIR/release"
  wait "$HOLD_PID" 2>/dev/null
  rm -rf "$HOLD_DIR"
}

# done_arg ARGS... -> DONE_ARG, what `local prepare ARGS` needs besides: the --done of a role that writes, nothing when ARGS name one or the role review
# shellcheck disable=SC2034  # read by the caller
done_arg() {
  DONE_ARG=(--done true)
  case " $* " in *" --done "*|*" review "*) DONE_ARG=();; esac
}

# What a test copies to run a modified copy of the tool: the top-level directories and files below, whichever exist in the source. A new
# top-level directory of the repository is added here once (tests/test_tool_copy.sh fails until it is, or is named there as not needed);
# tests/hermetic.py reads this line.
TOOL_DIRS="agents bin lib roles skills provision contract canon methodologies packs catalog VERSION"
# no_managed_settings TOOL: the definition of claude-code in this copy of the tool looks for the administrator's settings in a directory that is not there, so
# that those of the host decide no answer of `agent for`, `local prepare` or doctor.
no_managed_settings() {
  local f=$1/lib/providers/claude-code.json
  jq --arg none "$HERMETIC/none" '.barrier.hook_settings.sources.managed |= map(if (.path // .dir // "") | startswith("/") then with_entries(if .key == "path" or .key == "dir" then .value = $none + .value else . end) else . end)' \
    "$f" > "$f.new" && mv "$f.new" "$f"
}
# copy_tool SRC DEST [NAME...]: copies the entries of TOOL_DIRS that exist in SRC (or only the NAMEs given) into DEST, made if missing, and lets the copy
# use the bytecode cache of the suite run (link_bytecode).
copy_tool() {
  local src=$1 dest=$2 d; shift 2
  local -a names=("$@")
  [ ${#names[@]} -gt 0 ] || read -ra names <<<"$TOOL_DIRS"
  mkdir -p "$dest"
  link_bytecode "$dest"
  for d in "${names[@]}"; do [ ! -e "$src/$d" ] || cp -r "$src/$d" "$dest/"; done
}

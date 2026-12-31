"""Imported first by every Python test (the tests directory is on sys.path when a test runs as a script).
It makes the test independent of the caller, with the environment of tests/hermetic.sh (read its header for the reasons): no ANTHROPIC_*
or QARGI_* variable gets through, nor the shell variables of the runtime that may run the test (its configuration directory and environment
file, through which the guard would read the session's real ones, its shell and shell prefix), HOME, TMPDIR and qargi's config and state are
fresh directories under one temporary directory (ROOT,
removed at exit; what tempfile makes goes into ROOT/tmp), and the first program on PATH named after a runtime's client (ant, claude, codex,
grok, gemini and each runtime and command word of lib/providers/*.json) is a native stop in ROOT/stop (native_stop below), so a test that
did not bring its own fake cannot reach the real tools, not even through a local run's ladder, which passes over scripts. An installed qargi of the host is not on PATH (hide_tool). The locale, time zone and umask are fixed, git reads no configuration of the
host or the user and has a default branch name (no identity: a test that commits sets its own), and python writes no bytecode (the first
`python3` on PATH is a wrapper that adds -B, because PYTHONDONTWRITEBYTECODE is ignored under `python3 -I`, which qargi's scripts use). A test can still build its own
environment from os.environ and override any of it.
In a run that keeps a skip report (SUITE_SKIPS names the step's file, tests/run.sh) every skip of unittest is also a line `TEST ID<TAB>REASON` of that file."""
import atexit
import glob
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

# The native stop. A local run starts a native program (lib/runtime_exec.py): it passes over a script first on PATH and goes on down PATH,
# where the host's real client may be (a plain launcher of it is followed). So the stop of a runtime's client is a native program, first on
# PATH after ROOT/bin: whatever starts it, the ladder of a run or a test by name, it prints STOP_MESSAGE on its standard error and exits
# STOP_EXIT, and nothing further down PATH is reached. It is made here, byte by byte (a static program with no interpreter, no compiler
# needed), for x86_64 Linux; on another machine it is a copy of the host's false (exit 1, silent), a native program all the same.
# tests/hermetic.sh makes the same directory by running this file (`python3 -I tests/hermetic.py stop DIR LINKS`).
STOP_CLIENTS = ("ant", "claude", "codex", "gemini", "grok")
STOP_MESSAGE = "hermetic test: the real %s is not available; put a fake first on PATH (a native stop of tests/hermetic.py)\n"
STOP_EXIT = 127
_RUNTIME_WORD = re.compile(r"[a-z][a-z0-9-]{0,40}\Z")


def stop_names(src=None):
    """The names that get a native stop: STOP_CLIENTS, and the runtime name (provider) and plain command word (dispatch.argv[0]) of each
    runtime of lib/providers/*.json of the checkout src (this file's)."""
    src = src or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    names = set(STOP_CLIENTS)
    for path in glob.glob(os.path.join(src, "lib", "providers", "*.json")):
        try:
            with open(path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        argv = (d.get("dispatch") or {}).get("argv") if isinstance(d, dict) else None
        for w in (d.get("provider") if isinstance(d, dict) else None, argv[0] if isinstance(argv, list) and argv else None):
            if isinstance(w, str) and _RUNTIME_WORD.match(w):
                names.add(w)
    return sorted(names)


def _stop_x86_64(name):
    """A static x86_64 Linux program: write(2, STOP_MESSAGE % name), exit(STOP_EXIT)."""
    base, head = 0x400000, 64 + 56
    msg = (STOP_MESSAGE % name).encode()
    code_len = 34
    code = (b"\xb8\x01\x00\x00\x00" + b"\xbf\x02\x00\x00\x00"                        # mov eax, 1 (write); mov edi, 2
            + b"\xbe" + struct.pack("<I", base + head + code_len)                     # mov esi, the message
            + b"\xba" + struct.pack("<I", len(msg)) + b"\x0f\x05"                     # mov edx, its length; syscall
            + b"\xb8\x3c\x00\x00\x00" + b"\xbf" + struct.pack("<I", STOP_EXIT)        # mov eax, 60 (exit); mov edi, STOP_EXIT
            + b"\x0f\x05")                                                             # syscall
    assert len(code) == code_len
    size = head + code_len + len(msg)
    ehdr = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 2, 62, 1, base + head, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    phdr = struct.pack("<IIQQQQQQ", 1, 5, 0, base, base, size, size, 0x1000)
    return ehdr + phdr + code + msg


def native_stop(directory, names=None):
    """Makes directory (if missing) and in it a native stop for each of names (stop_names() when None); returns directory."""
    os.makedirs(directory, exist_ok=True)
    false = None
    for name in names or stop_names():
        dest = os.path.join(directory, name)
        if sys.platform.startswith("linux") and platform.machine() == "x86_64":
            with open(dest, "wb") as f:
                f.write(_stop_x86_64(name))
        else:
            false = false or os.path.realpath(shutil.which("false") or "/bin/false")
            shutil.copyfile(false, dest)
        os.chmod(dest, 0o755)
    return directory


def hide_tool(directory, path, names=("qargi",)):
    """The search path PATH without the programs NAMES (a qargi of the host): a directory of it that has one is replaced by a directory below DIRECTORY that links everything else in it.
    So a step that relies on an installed qargi fails on every host as it does on one without; a decoy that fails when it is called would still be found by a lookup."""
    out = []
    for i, d in enumerate(path.split(os.pathsep)):
        if os.path.isabs(d) and any(os.path.lexists(os.path.join(d, n)) for n in names):
            links = os.path.join(directory, str(i))
            os.makedirs(links)
            for name in os.listdir(d):
                if name not in names:
                    os.symlink(os.path.join(d, name), os.path.join(links, name))
            d = links
        out.append(d)
    return os.pathsep.join(out)


if __name__ == "__main__":
    # python3 -I tests/hermetic.py hide DIR NAME...: PATH without those programs, the stops of them included
    if sys.argv[1:2] == ["hide"] and len(sys.argv) > 3:
        print(hide_tool(sys.argv[2], os.environ.get("PATH", ""), tuple(sys.argv[3:])))
        raise SystemExit(0)
    # python3 -I tests/hermetic.py stop DIR LINKS: the native stops of tests/hermetic.sh, and PATH without the host's qargi on standard output; nothing else of this file runs
    if sys.argv[1:2] != ["stop"] or len(sys.argv) != 4:
        raise SystemExit("usage: hermetic.py stop DIR LINKS")
    native_stop(sys.argv[2])
    print(hide_tool(sys.argv[3], os.environ.get("PATH", "")))
    raise SystemExit(0)

_pyc = os.environ.get("QARGI_TEST_PYC", "")   # the bytecode cache of the suite run (tests/run.sh, tests/bytecode.py), or empty
for _k in [k for k in os.environ if k.startswith(("ANTHROPIC_", "QARGI_", "PR_TEST_"))]:
    del os.environ[_k]
# the runtime's shell variables, named here (tests only, never in lib/): a session that sets its configuration directory would make the guard read the real one;
# and the variables the release tests' stubs read (tests/fixtures/release/gh, tests/test_release_tag_sign.sh), as in tests/hermetic.sh
for _k in ("CLAUDECODE", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_MANAGED_SETTINGS_PATH", "CLAUDE_CODE_SAFE_MODE", "CLAUDE_CODE_SIMPLE", "CLAUDE_CODE_SHELL", "CLAUDE_ENV_FILE", "CLAUDE_CODE_SHELL_PREFIX",
           "DIE_BEFORE", "DIE_AFTER", "DIE_ARM", "DIE_FLAG", "LOSE_PUSH", "TIP_OUTAGE", "XDG_CACHE_HOME"):
    os.environ.pop(_k, None)
# the skip report of the step: the variable is taken out of the environment, so that nothing the test starts writes there, and each skip unittest counts is a line
_skips = os.environ.pop("SUITE_SKIPS", "")
if _skips:
    import unittest

    def _reported(add_skip, path):
        def addSkip(self, test, reason):
            with open(path, "a", encoding="utf-8", errors="backslashreplace") as f:
                f.write("%s\t%s\n" % (" ".join(test.id().split()), " ".join(str(reason).split())))
            return add_skip(self, test, reason)
        return addSkip
    unittest.TestResult.addSkip = _reported(unittest.TestResult.addSkip, _skips)
# A TMPDIR that is gone (removed under the test) is not replaced by another directory: tempfile would quietly fall back to /tmp,
# outside the temporary root the caller gave the test. The test does not run (the same rule as tests/hermetic.sh).
if os.environ.get("TMPDIR") and not (os.path.isdir(os.environ["TMPDIR"]) and os.access(os.environ["TMPDIR"], os.W_OK)):
    raise SystemExit("hermetic test: TMPDIR=%s is not a writable directory: the test does not run" % os.environ["TMPDIR"])
ROOT =tempfile.mkdtemp(prefix="hermetic.")
atexit.register(shutil.rmtree, ROOT, True)
for _d in ("home", "bin", "tmp"):
    os.makedirs(os.path.join(ROOT, _d))
native_stop(os.path.join(ROOT, "stop"))
# the bytecode cache of a suite run, read through ROOT/pyc as in tests/hermetic.sh (the reasons are there); "" when there is none, one this test could write to, or one of another user
PYC = _pyc if _pyc and os.path.isfile(os.path.join(_pyc, "roots")) and os.stat(_pyc).st_uid == os.geteuid() and not any(os.access(d, os.W_OK) for d in (_pyc, os.path.join(_pyc, "lib"))) else ""


def link_bytecode(tool):
    """python3 (the wrapper below) finds the compiled modules of tool/lib, a checkout or a copy of the tool, in the cache; a module of it that was
    edited is compiled from its source (the cache is checked by hash). Does nothing without a cache."""
    if not PYC:
        return
    at = ROOT + "/pyc" + os.path.realpath(tool)
    for d in ("bin", "tests"):          # for a path spelled bin/../lib
        os.makedirs(os.path.join(at, d), exist_ok=True)
    if not os.path.lexists(os.path.join(at, "lib")):
        os.symlink(os.path.join(PYC, "lib"), os.path.join(at, "lib"))


if PYC:
    with open(os.path.join(PYC, "roots")) as _f:
        for _d in _f.read().splitlines():
            os.makedirs(os.path.dirname(ROOT + "/pyc" + _d), exist_ok=True)
            os.symlink(PYC + "/std" + _d, ROOT + "/pyc" + _d)
    os.symlink(PYC + "/py", ROOT + "/py")
    link_bytecode(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# the wrapper: the real python3 with -B (`python3 -I` ignores PYTHONDONTWRITEBYTECODE, and every qargi script starts that way), and with the cache when there is one
_py = shutil.which("python3")
if _py:
    with open(os.path.join(ROOT, "bin", "python3"), "w") as _f:
        if PYC:
            _f.write("#!/bin/sh\ncase \"$*\" in *compileall*) exec '%s' -B \"$@\";; */lib/prepared_request.py*|*/lib/local_run.py*) exec '%s/py/bin/python3' -B \"$@\";; esac\nexec '%s' -B -X pycache_prefix='%s/pyc' \"$@\"\n" % (_py, ROOT, _py, ROOT))
        else:
            _f.write("#!/bin/sh\nexec '%s' -B \"$@\"\n" % _py)
    os.chmod(os.path.join(ROOT, "bin", "python3"), 0o755)
os.environ.update(HOME=os.path.join(ROOT, "home"), QARGI_CONF=os.path.join(ROOT, "conf"), QARGI_STATE=os.path.join(ROOT, "state"),
                  XDG_CONFIG_HOME=os.path.join(ROOT, "home", ".config"), XDG_STATE_HOME=os.path.join(ROOT, "home", ".local", "state"),
                  PATH=os.pathsep.join((os.path.join(ROOT, "bin"), os.path.join(ROOT, "stop"), hide_tool(os.path.join(ROOT, "path"), os.environ.get("PATH", "")))))
# the temporary files of the test and of what it runs go into ROOT: tempfile has cached the caller's directory by now
os.environ["TMPDIR"] = tempfile.tempdir = os.path.join(ROOT, "tmp")
for _k in ("LC_ALL", "LANGUAGE", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "SSH_AUTH_SOCK", "SSH_ASKPASS", "PYTHONPATH", "PYTHONSTARTUP"):
    os.environ.pop(_k, None)
os.environ.update(LANG="C.UTF-8" if any(l.lower().replace("-", "") == "c.utf8" for l in subprocess.run(
                      ["locale", "-a"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True).stdout.split()) else "C",
                  TZ="UTC", NO_COLOR="1", COLUMNS="80", TERM="dumb", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
                  GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                  GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="init.defaultBranch", GIT_CONFIG_VALUE_0="master",
                  GIT_CONFIG_KEY_1="maintenance.auto", GIT_CONFIG_VALUE_1="false")   # as in tests/hermetic.sh
os.umask(0o022)
sys.dont_write_bytecode = True

# The directories and files a test copies to run a modified copy of the tool: the one list of tests/hermetic.sh (TOOL_DIRS).
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hermetic.sh")) as _f:
    TOOL_DIRS = tuple(re.search(r'^TOOL_DIRS="([^"]*)"', _f.read(), re.M).group(1).split())


def copy_tool(dest):
    """Copies the entries of TOOL_DIRS of this checkout into dest, made if missing, as copy_tool of tests/hermetic.sh does; returns dest."""
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(dest, exist_ok=True)
    link_bytecode(dest)
    for name in TOOL_DIRS:
        at = os.path.join(src, name)
        if os.path.isdir(at):
            shutil.copytree(at, os.path.join(dest, name), symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        elif os.path.exists(at):
            shutil.copy2(at, os.path.join(dest, name))
    return dest


def managed_settings_below(tool, base):
    """The definition of claude-code in this copy of the tool looks for the administrator's settings below base and not at the root of the host, so that
    those of the host decide no answer; no_managed_settings of tests/hermetic.sh does the same with a directory that is not there."""
    path = os.path.join(tool, "lib", "providers", "claude-code.json")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    for source in doc["barrier"]["hook_settings"]["sources"]["managed"]:
        for key in ("path", "dir"):
            if source.get(key, "").startswith("/"):
                source[key] = base + source[key]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f)


# Waiting for a writer that is blocked on a lock. A fixed sleep guesses how long the writer takes to reach the lock: too short on a slow host
# (the test then looks at a writer that has not blocked yet and passes or fails by chance), too long on a fast one. The kernel knows: a
# process blocked on a lock is a line of /proc/locks that begins "N: ->" and carries the device and inode of the lock file.
def lock_table_waiters(lines, st_dev, st_ino):
    """The number of processes blocked on a lock of the file with device st_dev and inode st_ino (as os.stat gives them), read from the lines of
    a lock table in the format of /proc/locks. A line names the file by device and inode. The device decides, and the inode with it: the lines
    of the table with this device and inode (a holder's or a waiter's) are the file's. Only when no line of the table has this device exactly is
    the inode alone taken, and only for a line with an anonymous device (major number 0), or when stat reports one: btrfs and an overlay report
    one device to stat and another to /proc/locks, as lib/lane.py match_flock reads it. With an exact match, the file of another filesystem that
    has the same inode number (a tmpfs, a btrfs subvolume) is not counted. A process counts once: the kernel hands out a long table in parts, and a
    lock taken elsewhere between two parts can show the same waiter again. A line without a process (0 or -1, one the reader cannot see) counts as it
    is. The same rule as lock_table_waiters of tests/hermetic.sh."""
    exact, exact_n, loose_n, seen = False, 0, 0, set()
    for line in lines:
        parts = line.split()
        for i, part in enumerate(parts[2:], 2):
            q = part.split(":")
            if len(q) != 3 or not q[2].isdigit() or int(q[2]) != st_ino:
                continue
            try:
                dev = os.makedev(int(q[0], 16), int(q[1], 16))
            except ValueError:
                continue
            kind = "exact" if dev == st_dev else "loose" if os.major(dev) == 0 or os.major(st_dev) == 0 else None
            exact = exact or kind == "exact"
            if kind and parts[1] == "->" and (kind, parts[i - 1]) not in seen:
                if parts[i - 1] not in ("0", "-1"):
                    seen.add((kind, parts[i - 1]))
                exact_n += kind == "exact"
                loose_n += kind == "loose"
            break
    return exact_n if exact else loose_n


def lock_waiters(path):
    """The number of processes blocked on a lock of the file at path (an flock or a POSIX lock another process holds), by lock_table_waiters over
    /proc/locks. Linux only: it raises OSError when that cannot be read or the file is not there."""
    st = os.stat(path)
    with open("/proc/locks") as f:
        return lock_table_waiters(f, st.st_dev, st.st_ino)


def wait_lock_waiters(path, n, procs=(), timeout=60):
    """Polls (50 ms) until at least n processes are blocked on a lock of the file at path; True then. Stops at once with False when one of
    procs (the writers the test started, Popen objects) has ended before that, since a writer that ended did not block, and with False when
    timeout seconds have passed. The test asserts the result: a writer that never blocks fails it."""
    end = time.monotonic() + timeout
    while True:
        if lock_waiters(path) >= n:
            return True
        if any(p.poll() is not None for p in procs) or time.monotonic() >= end:
            return False
        time.sleep(0.05)


def other_group():
    """A group of the caller that is not its first, or None. The overflow group is none, as in tests/hermetic.sh."""
    try:
        with open("/proc/sys/kernel/overflowgid") as f:
            none = int(f.read())
    except (OSError, ValueError):
        none = 65534
    return next((g for g in os.getgroups() if g not in (os.getgid(), none)), None)

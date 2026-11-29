"""Imported first by every Python test (the tests directory is on sys.path when a test runs as a script).
It makes the test independent of the caller, with the environment of tests/hermetic.sh (read its header for the reasons): no ANTHROPIC_*
or QARGI_* variable gets through, HOME, TMPDIR and qargi's config and state are fresh directories under one temporary directory (ROOT,
removed at exit; what tempfile makes goes into ROOT/tmp), and the first `ant`, `claude` and `codex` on PATH are stubs that fail, so a
test that did not bring its own fake cannot reach the real tools. The locale, time zone and umask are fixed, git reads no configuration of the
host or the user and has a default branch name (no identity: a test that commits sets its own), and python writes no bytecode (the first
`python3` on PATH is a wrapper that adds -B, because PYTHONDONTWRITEBYTECODE is ignored under `python3 -I`, which qargi's scripts use). A test can still build its own
environment from os.environ and override any of it."""
import atexit
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

for _k in [k for k in os.environ if k.startswith(("ANTHROPIC_", "QARGI_"))]:
    del os.environ[_k]
# A TMPDIR that is gone (removed under the test) is not replaced by another directory: tempfile would quietly fall back to /tmp,
# outside the temporary root the caller gave the test. The test does not run (the same rule as tests/hermetic.sh).
if os.environ.get("TMPDIR") and not (os.path.isdir(os.environ["TMPDIR"]) and os.access(os.environ["TMPDIR"], os.W_OK)):
    raise SystemExit("hermetic test: TMPDIR=%s is not a writable directory: the test does not run" % os.environ["TMPDIR"])
ROOT =tempfile.mkdtemp(prefix="hermetic.")
atexit.register(shutil.rmtree, ROOT, True)
for _d in ("home", "bin", "tmp"):
    os.makedirs(os.path.join(ROOT, _d))
for _t in ("ant", "claude", "codex"):
    _p = os.path.join(ROOT, "bin", _t)
    with open(_p, "w") as _f:
        _f.write('#!/bin/sh\necho "hermetic test: the real %s is not available; put a fake first on PATH" >&2\nexit 127\n' % _t)
    os.chmod(_p, 0o755)
# the wrapper: the real python3 with -B (`python3 -I` ignores PYTHONDONTWRITEBYTECODE, and every qargi script starts that way)
_py = shutil.which("python3")
if _py:
    with open(os.path.join(ROOT, "bin", "python3"), "w") as _f:
        _f.write("#!/bin/sh\nexec '%s' -B \"$@\"\n" % _py)
    os.chmod(os.path.join(ROOT, "bin", "python3"), 0o755)
os.environ.update(HOME=os.path.join(ROOT, "home"), QARGI_CONF=os.path.join(ROOT, "conf"), QARGI_STATE=os.path.join(ROOT, "state"),
                  XDG_CONFIG_HOME=os.path.join(ROOT, "home", ".config"), XDG_STATE_HOME=os.path.join(ROOT, "home", ".local", "state"),
                  PATH=os.path.join(ROOT, "bin") + os.pathsep + os.environ.get("PATH", ""))
# the temporary files of the test and of what it runs go into ROOT: tempfile has cached the caller's directory by now
os.environ["TMPDIR"] = tempfile.tempdir = os.path.join(ROOT, "tmp")
for _k in ("LC_ALL", "LANGUAGE", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "SSH_AUTH_SOCK", "SSH_ASKPASS", "PYTHONPATH", "PYTHONSTARTUP"):
    os.environ.pop(_k, None)
os.environ.update(LANG="C.UTF-8" if any(l.lower().replace("-", "") == "c.utf8" for l in subprocess.run(
                      ["locale", "-a"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True).stdout.split()) else "C",
                  TZ="UTC", NO_COLOR="1", COLUMNS="80", TERM="dumb", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
                  GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                  GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="init.defaultBranch", GIT_CONFIG_VALUE_0="master")
os.umask(0o022)
sys.dont_write_bytecode = True

# The directories and files a test copies to run a modified copy of the tool: the one list of tests/hermetic.sh (TOOL_DIRS).
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hermetic.sh")) as _f:
    TOOL_DIRS = tuple(re.search(r'^TOOL_DIRS="([^"]*)"', _f.read(), re.M).group(1).split())


# Waiting for a writer that is blocked on a lock. A fixed sleep guesses how long the writer takes to reach the lock: too short on a slow host
# (the test then looks at a writer that has not blocked yet and passes or fails by chance), too long on a fast one. The kernel knows: a
# process blocked on a lock is a line of /proc/locks that begins "N: ->" and carries the device and inode of the lock file.
def lock_waiters(path):
    """The number of processes blocked on a lock of the file at path (an flock or a POSIX lock another process holds). Linux only: it reads
    /proc/locks, and raises OSError when that cannot be read or the file is not there. A line names the file by device and inode: the
    inode must be equal, and the device too, except where one side is an anonymous device (major number 0, which btrfs and an overlay
    report to stat and not to /proc/locks, as lib/lane.py match_flock reads it): the inode alone decides then."""
    st = os.stat(path)
    n = 0
    with open("/proc/locks") as f:
        for line in f:
            parts = line.split()
            if parts[1:2] != ["->"]:
                continue
            for part in parts:
                q = part.split(":")
                if len(q) != 3 or not q[2].isdigit() or int(q[2]) != st.st_ino:
                    continue
                try:
                    dev = os.makedev(int(q[0], 16), int(q[1], 16))
                except ValueError:
                    continue
                if dev == st.st_dev or os.major(dev) == 0 or os.major(st.st_dev) == 0:
                    n += 1
                break
    return n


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

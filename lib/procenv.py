#!/usr/bin/env python3
"""Small helpers to start a child process or write a line of the audit log; a library."""
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time

DEFAULT_PATH = "/usr/local/bin:/usr/bin:/bin"
BASE_KEEP = ("HOME", "USER", "LOGNAME", "TMPDIR")


def clean_path():
    """Without empty and relative entries: a command is never looked up in the working directory."""
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p.startswith("/")]
    return os.pathsep.join(parts) or DEFAULT_PATH


EXTENSION = re.compile(r"[A-Za-z0-9]+\Z")
SUFFIX = re.compile(r"[A-Za-z0-9_.-]+\Z")


def program_named(real, exe):
    """Its name is exe, exe with an extension (NAME.js), or exe with a suffix after a dash (a release binary). A multi-call shim of another name is not the program."""
    b = os.path.basename(real)
    return b == exe or (b.startswith(exe + ".") and bool(EXTENSION.match(b[len(exe) + 1:]))) \
        or (b.startswith(exe + "-") and bool(SUFFIX.match(b[len(exe) + 1:])))


def resolve_on_path(exe):
    """(real path or None, [(path, why)] passed over). Only what runs as argv[0] is chosen here; the member's PATH stays."""
    passed, seen = [], set()
    for d in clean_path().split(os.pathsep):
        if d in seen:
            continue
        seen.add(d)
        cand = os.path.join(d, exe)
        if not os.path.lexists(cand):
            continue
        real = os.path.realpath(cand)
        if not os.path.exists(real):
            passed.append((cand, "a link to nothing"))
        elif not os.path.isfile(real):
            passed.append((cand, "not a regular file"))
        elif not os.access(real, os.X_OK):
            passed.append((cand, "not executable"))
        elif not program_named(real, exe):
            passed.append((cand, "it resolves to %s, a program named %s, not %s: a wrapper or a shim, which under the run's home would look for "
                                 "the tool there" % (real, os.path.basename(real), exe)))
        else:
            return real, passed
    return None, passed


def query_version(exe, args, timeout=60, *, cwd=None, env=None):
    """A timeout stops the probe and any child holding the pipe."""
    with subprocess.Popen([exe, *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, start_new_session=True) as proc:
        try:
            output, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
    lines = output.decode("utf-8", "replace").splitlines()
    return proc.returncode, next((line.strip() for line in lines if line.strip()), "")


def pass_env(names):
    return {k: os.environ[k] for k in names if os.environ.get(k)}


def child_env(keep=(), inherit=True):
    """inherit=False: of the caller's environment only the clean PATH, for a child that must not see the caller's home, configuration or credentials."""
    env = {"PATH": clean_path(), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "dumb", "GIT_TERMINAL_PROMPT": "0"}
    if inherit:
        env.update(pass_env(BASE_KEEP + tuple(keep)))
    return env


def now(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def plan_token(*parts):
    """The first 12 hex digits of the sha256 of the parts joined by newlines."""
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:12]


def audit(verb, detail, *, asked="", approved="", origin=None, ts=None, state=None):
    """One write under an exclusive lock, so that lines of two processes do not mix; the same line as lib.sh's audit_log."""
    if state is None:
        import paths
        state = paths.state()
    line = {"ts": ts or now(), "verb": verb, "detail": detail, "asked": asked, "approved": approved, "nested": False}
    if origin:
        line["origin"] = origin
    os.makedirs(state, exist_ok=True)
    append_locked(os.path.join(state, "audit.log"), (json.dumps(line) + "\n").encode())


def append_locked(path, data):
    """The lock is path + ".lock", shared with lib.sh's audit_log, lib/transfer.py and the pack library. A lock that cannot be had ends the process: nothing is written without it."""
    lock = path + ".lock"
    try:
        import fcntl
    except ImportError:
        die("could not take the lock %s: flock (the fcntl module) is not available here, so two writers could not be kept apart; nothing was written" % lock)
    try:
        lfd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
    except OSError as e:
        die("could not take the lock %s: the lock file cannot be opened (%s); nothing was written" % (lock, e.strerror or e))
    try:
        try:
            fcntl.flock(lfd, fcntl.LOCK_EX)
        except OSError as e:
            die("could not take the lock %s: flock failed (%s; does that directory's file system support locks?); nothing was written" % (lock, e.strerror or e))
        try:
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                rest = memoryview(data)
                while rest:
                    rest = rest[os.write(fd, rest):]
            finally:
                os.close(fd)
        except OSError as e:
            die("could not append to %s: %s" % (path, e.strerror or e))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        os.close(lfd)


def die(msg, code=1):
    print("qargi: " + msg, file=sys.stderr)
    raise SystemExit(code)


def git(*args, repo=None, cwd=None, git_dir=None, config=(), timeout=30, env=None):
    """(exit, stdout, stderr); (None, "", the reason) when git cannot be run or is too slow. No prompt, no optional lock, no fsmonitor."""
    cmd = ["git", "-c", "core.fsmonitor=false"]
    for c in config:
        cmd += ["-c", c]
    if repo:
        cmd += ["-C", repo]
    if git_dir:
        cmd += ["--git-dir", git_dir]
    try:
        r = subprocess.run(cmd + list(args), cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout,
                           env=env if env is not None else dict(child_env(), GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", str(e)
    return r.returncode, r.stdout, r.stderr

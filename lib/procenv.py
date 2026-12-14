#!/usr/bin/env python3
"""The small helpers that several qargi modules need to start a child process or write a line of the record, in one place.

A library; it does nothing when run. Modules import it by its sibling name once lib/ is on sys.path (every module that does puts its own
directory there first, so it works as a script and as a module):

  clean_path()          the caller's PATH with empty and relative entries dropped (a command is never looked up in the working directory);
                        DEFAULT_PATH when nothing is left
  resolve_on_path(exe)  the real path a command run can start and the entries it passed over
  query_version(exe, args, ...)  the exit status and first nonblank line of the client's version output
  pass_env(names)       {name: value} of the names that are set and not empty in the caller's environment
  now(t=None)           the time stamp of the record, UTC, `2026-01-02T03:04:05Z`, of the epoch seconds t or of now
  plan_token(*parts)    the token of a plan: the first 12 hex digits of the sha256 of the parts joined by newlines
  audit(verb, detail, ...)  one line in STATE/audit.log: ts, verb, detail, asked, approved, nested (and origin when given)
  die(msg, code=1)      `qargi: MSG` on standard error and the exit status code
  git(*args, repo=, cwd=, git_dir=, config=, timeout=, env=)
                        (exit, stdout, stderr) of a git command with no prompt, no optional lock and no fsmonitor; the exit is None when git did not run
  child_env(keep=(), inherit=True)
                        the base environment of a child: PATH (clean_path), LANG and LC_ALL C.UTF-8, TERM dumb, GIT_TERMINAL_PROMPT 0, and
                        HOME, USER, LOGNAME, TMPDIR and the names in keep when the caller has them; with inherit=False it is built from
                        nothing: no name of the caller's environment but the clean PATH (keep is not read)
"""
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
    """The caller's PATH without empty and relative entries: a command is never looked up in the working directory."""
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p.startswith("/")]
    return os.pathsep.join(parts) or DEFAULT_PATH


EXTENSION = re.compile(r"[A-Za-z0-9]+\Z")
SUFFIX = re.compile(r"[A-Za-z0-9_.-]+\Z")


def program_named(real, exe):
    """Is the file at the real path real the program exe names: its name is exe, exe with an extension (a launcher NAME.js or NAME.py
    that a package manager links as NAME) or exe with a suffix after a dash (a release binary NAME-x86_64-unknown-linux-musl linked as NAME)?
    A wrapper or a shim that is a link to a program of another name (a version manager's multi-call program) is not."""
    b = os.path.basename(real)
    return b == exe or (b.startswith(exe + ".") and bool(EXTENSION.match(b[len(exe) + 1:]))) \
        or (b.startswith(exe + "-") and bool(SUFFIX.match(b[len(exe) + 1:])))


def resolve_on_path(exe):
    """(real path or None, passed over): the first entry of the lead's PATH, in order, that holds a regular executable file named exe whose real
    path is the program exe names (program_named), as that real path; passed over is [(path, why)] for each entry before it that holds
    something named exe and is not that. The member's own PATH is not changed by this: only what runs as argv[0] is."""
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
    """Read the first nonblank line. A timeout stops the probe and any child holding the pipe."""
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
    """{name: value} for each of names that the caller's environment sets to a non-empty value."""
    return {k: os.environ[k] for k in names if os.environ.get(k)}


def child_env(keep=(), inherit=True):
    """The base environment of a child process: a clean PATH, a fixed locale and terminal, no git prompt, and only the names listed above
    (and in keep) from the caller's environment. inherit=False builds it from nothing: of the caller's environment only the clean PATH,
    for a child that must not see the caller's home, configuration or credentials (lib/packs_origin.py starts git on an untrusted source)."""
    env = {"PATH": clean_path(), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "dumb", "GIT_TERMINAL_PROMPT": "0"}
    if inherit:
        env.update(pass_env(BASE_KEEP + tuple(keep)))
    return env


def now(t=None):
    """The time stamp qargi writes in its records: UTC, to the second, `2026-01-02T03:04:05Z`; of the epoch seconds t, else of now."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def plan_token(*parts):
    """The token that names a plan: the first 12 hex digits of the sha256 of the parts (text) joined by newlines."""
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:12]


def audit(verb, detail, *, asked="", approved="", origin=None, ts=None, state=None):
    """Append one line to audit.log in the state directory (state, else the one qargi uses; mode 600; the directory is made when it is not
    there): {"ts", "verb", "detail", "asked", "approved", "nested": false} and, for a line written by the supervisor, "origin". One write under an exclusive
    lock on audit.log.lock (append_locked), so lines of two processes do not mix."""
    if state is None:
        import paths
        state = paths.state()
    line = {"ts": ts or now(), "verb": verb, "detail": detail, "asked": asked, "approved": approved, "nested": False}
    if origin:
        line["origin"] = origin
    os.makedirs(state, exist_ok=True)
    append_locked(os.path.join(state, "audit.log"), (json.dumps(line) + "\n").encode())


def append_locked(path, data):
    """Append data (bytes: whole lines) to path, mode 600, under an exclusive flock on path + ".lock" in the same directory, so the lines of
    several processes (this module's, lib/transfer.py's, the pack library's, lib.sh's audit_log) never run into each other. A flock that cannot
    be had (no fcntl, the lock file or the lock refused) ends the process with a message naming the cause: nothing is written without it."""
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
    """Say `qargi: MSG` on standard error and leave with the exit status code."""
    print("qargi: " + msg, file=sys.stderr)
    raise SystemExit(code)


def git(*args, repo=None, cwd=None, git_dir=None, config=(), timeout=30, env=None):
    """(exit, stdout, stderr) of `git ARGS`, the output as git wrote it: standard input closed, no prompt (child_env), no optional lock, no
    fsmonitor; repo is `-C repo`, git_dir is `--git-dir`, config a list of `key=value` for `-c`, env replaces the environment. A git that
    cannot be run or is too slow is (None, "", the reason)."""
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

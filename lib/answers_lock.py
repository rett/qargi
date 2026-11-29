#!/usr/bin/env python3
"""The lock of the stored answers of a project, for the Python writers of them.

Every change of the answers file of a project reads it, changes it and writes the whole file back. Two of them at once would each write back a copy that
lacks what the other stored, and the project id (made once, never changed) could be lost. So each takes an exclusive flock on
CONF/projects/.NAME.lock (mode 600) before it reads, and keeps it past the write: this is the lock of lib/project.sh answers_lock (the same file); lib/transfer.py
lock_answers takes it through this module too. When a verb takes more than one lock this one comes first (then the lock of verify.environment, lib/project.sh verify_env_lock).

    import answers_lock
    with answers_lock.held(conf, "alpha"):
        ...read the answers, change them, write them...

`import_held` is the one machine-wide lock of the archive import (CONF/projects/.import-ids.lock, mode 600): it serialises the imports of one machine, so the check of
the project ids and the writes that follow it are one step. Its name cannot be the lock file of a project (a project name has no hyphen). The order of the locks
of an import: this one first, then the answers locks of the names it writes, in name order. No other verb takes it, and every other verb takes one answers lock and
then, at most, the lock of verify.environment, so no wait can run in a circle. Neither kind of lock file travels in an export (the export reads the answers files
by name, and an archive item named for a lock file is refused as not valid).

The lock file stays when the project is removed: a waiter that holds a descriptor of a deleted lock file and one that creates the file anew would hold
"the same lock" at once, and not every locker checks for it. An empty file named .NAME.lock is all that stays."""
import contextlib
import fcntl
import os
import re


class LockError(OSError):
    """The lock could not be taken; nothing was changed."""


@contextlib.contextmanager
def held(conf, project):
    """An exclusive lock on the answers of project (a name of the project rules) under the configuration directory conf, until the block ends."""
    if not re.fullmatch(r"[a-z][a-z0-9]{0,23}", project or ""):
        raise LockError("no project named %r" % (project,))
    d = os.path.join(conf, "projects")
    f = os.path.join(d, ".%s.lock" % project)
    fd = None
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError as e:
        if fd is not None:
            os.close(fd)
        raise LockError("could not take the lock of the answers of %s (flock on %s: %s); nothing was changed" % (project, f, e))
    try:
        yield
    finally:
        os.close(fd)


IMPORT_LOCK = ".import-ids.lock"


@contextlib.contextmanager
def import_held(conf):
    """The exclusive machine-wide lock of an import, under the configuration directory conf, until the block ends. Taken before any answers lock."""
    d = os.path.join(conf, "projects")
    f = os.path.join(d, IMPORT_LOCK)
    fd = None
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError as e:
        if fd is not None:
            os.close(fd)
        raise LockError("could not take the lock of the import (flock on %s: %s); nothing was changed" % (f, e))
    try:
        yield
    finally:
        os.close(fd)

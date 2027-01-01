#!/usr/bin/env python3
"""The lock of a project's stored answers, for the Python writers: an exclusive flock on CONF/projects/.NAME.lock (as lib/project.sh answers_lock), taken before the read
and kept past the write. Lock order: the import lock, the answers locks in name order, then the lock of verify.environment.
Never delete the lock file: a waiter on the deleted file and one that creates it anew would both hold "the same lock"."""
import contextlib
import fcntl
import os
import re


class LockError(OSError):
    pass


@contextlib.contextmanager
def held(conf, project):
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


IMPORT_LOCK = ".import-ids.lock"  # the hyphen keeps it from being the lock of a project: a project name has none


@contextlib.contextmanager
def import_held(conf):
    """The machine-wide lock of an import; taken before any answers lock."""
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

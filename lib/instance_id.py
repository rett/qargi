#!/usr/bin/env python3
"""The instance id: an opaque id for one qargi state directory on one machine. A shared marshal record names its lead by the lead id and
by this id, in place of an OS user and a host name; "this record is mine" means the same instance id and the same lead id.

It is an identifier, not a credential: it is published, and anyone who can push to the remote can write a record that names it. Only
signing says who wrote a record.

The file is $QARGI_STATE/marshal/instance.json, never pushed:
  {"instance": 1, "id": "<32 lowercase hex>", "made_at": "YYYY-MM-DDTHH:MM:SSZ", "salt": "<64 lowercase hex>", "bind": "<16 hex or none>"}
  id    16 random bytes. The work tree key of a lead is sha256(salt + "\\0" + real path)[:16] (worktree_key), so a common path cannot be
        guessed from it.
  bind  sha256("qargi-instance-bind\\0" + fingerprint + "\\0" + uid)[:16]: the machine and the OS user the file was made for, or "none"
        when no file of FINGERPRINT_FILES is readable and not empty (a sandbox). A copied home or a cloned machine that has another
        fingerprint or user reads `moved`. With "none" the detection is off: read() returns the stored word, "machine" or "none".

  read(state)    -> Read(id, state, bind)   never makes the file. state is "ok", "none" (no file and no QARGI_INSTANCE) or "moved" (the
                    stored bind is not the current one); id is None unless ok; bind is "machine" or "none", None when there is no file
  ensure(state)  -> id                      makes the file when it is missing; refuses a moved one. Under QARGI_DRY=1 it makes nothing, raises
                    nothing for a moved file and returns what read() returns (None without an instance)
  salt(state), worktree_key(state, path), principal(state)   from the file, None when it is missing or moved

QARGI_INSTANCE, when set and not empty, replaces only the id that read() and ensure() return. It must match ID_RE and is never written;
the file, its bind check, the salt and the principal come from the file as without it.

A malformed file or an invalid QARGI_INSTANCE raises InstanceInvalid, a moved file InstanceMoved from ensure(); str() of either is the
sentence to show. qargi never repairs the file: the owner removes it. Standard library only; runs with python3 -I.
"""
import collections
import hashlib
import json
import os
import re
import stat
import sys
import time

FINGERPRINT_FILES = ("/etc/machine-id", "/var/lib/dbus/machine-id")   # the first readable, non-empty one is the machine's fingerprint (tests replace the tuple)
ID_RE = re.compile(r"^[A-Za-z0-9._@:+-]{1,128}$")
FILE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SALT_RE = re.compile(r"^[0-9a-f]{64}$")
BIND_RE = re.compile(r"^(?:[0-9a-f]{16}|none)$")
BIND_NONE = "none"
MAX_BYTES = 4096                      # the file is under 300 bytes; a larger one is not ours
ENV = "QARGI_INSTANCE"

Read = collections.namedtuple("Read", "id state bind")


def uid():
    """The OS user the bind covers (tests replace the function)."""
    return os.getuid()


class InstanceInvalid(Exception):
    """The instance file is malformed, QARGI_INSTANCE is not an id, or the directory is wider than 700 (refusal marshal-instance-invalid)."""


class InstanceMoved(Exception):
    """The instance file was made for another machine or OS user (refusal marshal-instance-moved)."""


def path(state):
    return os.path.join(state, "marshal", "instance.json")


def invalid_text(file, why):
    return "the instance id file %s is not valid (%s): remove %s yourself; the next verb that writes a record makes a new one" % (file, why, file)


def moved_text(file):
    return ("this qargi state was made on another machine (or another OS user): its instance id would make two machines one lead. Remove %s yourself; "
            "the next verb makes a new id. Features this copy led are then led by the original machine's id: take them over with "
            "qargi marshal takeover NAME --approved WORDS" % file)


def fingerprint():
    for f in FINGERPRINT_FILES:
        try:
            fd = os.open(f, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            continue
        try:
            data = os.read(fd, 4096)
        except OSError:
            continue
        finally:
            os.close(fd)
        data = data.strip()
        if data:
            return data
    return None


def bind_now():
    """The bind of this machine and OS user, or "none" when it has no fingerprint."""
    fp = fingerprint()
    if fp is None:
        return BIND_NONE
    return hashlib.sha256(b"qargi-instance-bind\0" + fp + b"\0" + str(uid()).encode()).hexdigest()[:16]


def env_id():
    """The id QARGI_INSTANCE gives, None when it is unset or empty; InstanceInvalid when it is not an id."""
    v = os.environ.get(ENV)
    if not v:
        return None
    if not ID_RE.match(v):
        raise InstanceInvalid("%s is not an instance id (1 to 128 characters of A-Z a-z 0-9 . _ @ : + -): unset it or set a valid one" % ENV)
    return v


def dry():
    return os.environ.get("QARGI_DRY") == "1"


def load(file):
    """The validated record of the file, None when there is none; InstanceInvalid on anything else (a symlink, a special file, a malformed one)."""
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise InstanceInvalid(invalid_text(file, "cannot open it: %s" % (e.strerror or e.__class__.__name__)))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise InstanceInvalid(invalid_text(file, "it is not a regular file"))
        try:
            data = os.read(fd, MAX_BYTES + 1)
        except OSError as e:
            raise InstanceInvalid(invalid_text(file, "cannot read it: %s" % (e.strerror or e.__class__.__name__)))
    finally:
        os.close(fd)
    if len(data) > MAX_BYTES:
        raise InstanceInvalid(invalid_text(file, "it is too large"))
    try:
        rec = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise InstanceInvalid(invalid_text(file, "it is not JSON"))
    if not isinstance(rec, dict):
        raise InstanceInvalid(invalid_text(file, "it is not an object"))
    if type(rec.get("instance")) is not int or rec["instance"] != 1:
        raise InstanceInvalid(invalid_text(file, "instance is not 1"))
    for key, rx, what in (("id", FILE_ID_RE, "32 lowercase hex"), ("salt", SALT_RE, "64 lowercase hex"), ("bind", BIND_RE, "16 lowercase hex or none")):
        v = rec.get(key)
        if not isinstance(v, str) or not rx.match(v):
            raise InstanceInvalid(invalid_text(file, "%s is not %s" % (key, what)))
    return rec


def checked(state):
    """(record, word): the record of the file and "ok" or "moved" (the stored bind is not the current one), (None, "none") with no file."""
    rec = load(path(state))
    if rec is None:
        return None, "none"
    return rec, ("ok" if rec["bind"] == bind_now() else "moved")


def read(state):
    """Read(id, state, bind): see the module docstring. Never makes the file."""
    over = env_id()
    rec, word = checked(state)
    if rec is None:
        return Read(over, "ok", None) if over else Read(None, "none", None)
    if word == "moved":
        return Read(None, "moved", BIND_NONE if rec["bind"] == BIND_NONE else "machine")
    return Read(over or rec["id"], "ok", BIND_NONE if rec["bind"] == BIND_NONE else "machine")


def ensure(state):
    """The instance id; the file is made when it is missing (not under QARGI_DRY=1, where the answer is read()'s id)."""
    if dry():
        return read(state).id
    over = env_id()
    rec, word = checked(state)
    if rec is None:
        rec, word = make(state)
    if word == "moved":
        raise InstanceMoved(moved_text(path(state)))
    return over or rec["id"]


def make(state):
    """Make the file: a temporary file of mode 600 in the directory (mode 700), synced, linked to the final name (a rename would replace one that
    another process made first). EEXIST means another process won: its file is read."""
    final = path(state)
    d = os.path.dirname(final)
    os.makedirs(d, mode=0o700, exist_ok=True)
    mode = stat.S_IMODE(os.stat(d).st_mode)
    if mode & 0o077:
        raise InstanceInvalid("the directory %s has the mode %o, wider than 700, and the instance id file is not made in it: run chmod 700 %s yourself" % (d, mode, d))
    rec = {"instance": 1, "id": os.urandom(16).hex(), "made_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "salt": os.urandom(32).hex(), "bind": bind_now()}
    tmp = os.path.join(d, ".instance.json.%s" % os.urandom(6).hex())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write((json.dumps(rec, sort_keys=True) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, final)
        except FileExistsError:
            got, word = checked(state)
            if got is None:
                raise InstanceInvalid(invalid_text(final, "it is not a regular file"))
            return got, word
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
    try:
        dfd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    return rec, "ok"


def record(state):
    """The record of the file when it is valid and not moved, else None."""
    rec, word = checked(state)
    return rec if word == "ok" else None


def salt(state):
    rec = record(state)
    return rec["salt"] if rec else None


def worktree_key(state, real_path):
    """sha256(salt + "\\0" + real path)[:16], None without a usable instance file."""
    s = salt(state)
    if s is None:
        return None
    return hashlib.sha256(s.encode() + b"\0" + os.fsencode(real_path)).hexdigest()[:16]


def principal(state):
    """The default signing principal, "qargi-" + the first 16 characters of the file's id (never QARGI_INSTANCE's), None without a usable file."""
    rec = record(state)
    return "qargi-" + rec["id"][:16] if rec else None


def main(argv):
    """python3 -I instance_id.py read|ensure --state DIR: print the id (read: also the state and the bind word), for a shell or a test."""
    if len(argv) != 3 or argv[0] not in ("read", "ensure") or argv[1] != "--state":
        sys.stderr.write("usage: instance_id.py read|ensure --state DIR\n")
        return 2
    try:
        if argv[0] == "ensure":
            print(ensure(argv[2]) or "")
        else:
            r = read(argv[2])
            print(r.id or "", r.state, r.bind or "")
    except (InstanceInvalid, InstanceMoved) as e:
        sys.stderr.write("qargi: %s\n" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

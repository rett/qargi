#!/usr/bin/env python3
"""The instance id: an opaque, published id for one qargi state directory on one machine. No credential: anyone who can push can write a record that names it.

$QARGI_STATE/marshal/instance.json is never pushed and never repaired: the owner removes a bad one. Its bind shows a copied home or a cloned machine
("moved"); without a machine fingerprint it is "none" and that check is off. QARGI_INSTANCE replaces only the id that read() and ensure() return."""
import collections
import hashlib
import json
import os
import re
import stat
import sys
import time

FINGERPRINT_FILES = ("/etc/machine-id", "/var/lib/dbus/machine-id")   # the first readable, non-empty one; tests replace the tuple
ID_RE = re.compile(r"^[A-Za-z0-9._@:+-]{1,128}$")
FILE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SALT_RE = re.compile(r"^[0-9a-f]{64}$")
BIND_RE = re.compile(r"^(?:[0-9a-f]{16}|none)$")
BIND_NONE = "none"
MAX_BYTES = 4096
ENV = "QARGI_INSTANCE"

Read = collections.namedtuple("Read", "id state bind")


def uid():
    """Tests replace the function."""
    return os.getuid()


class InstanceInvalid(Exception):
    """Refusal marshal-instance-invalid."""


class InstanceMoved(Exception):
    """Refusal marshal-instance-moved."""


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
    fp = fingerprint()
    if fp is None:
        return BIND_NONE
    return hashlib.sha256(b"qargi-instance-bind\0" + fp + b"\0" + str(uid()).encode()).hexdigest()[:16]


def env_id():
    v = os.environ.get(ENV)
    if not v:
        return None
    if not ID_RE.match(v):
        raise InstanceInvalid("%s is not an instance id (1 to 128 characters of A-Z a-z 0-9 . _ @ : + -): unset it or set a valid one" % ENV)
    return v


def dry():
    return os.environ.get("QARGI_DRY") == "1"


def load(file):
    """None when there is none; InstanceInvalid on anything but a well-formed plain file."""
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
    """(record, "ok" | "moved"), or (None, "none") with no file."""
    rec = load(path(state))
    if rec is None:
        return None, "none"
    return rec, ("ok" if rec["bind"] == bind_now() else "moved")


def read(state):
    """state: ok, none or moved; id is None unless ok. Never makes the file."""
    over = env_id()
    rec, word = checked(state)
    if rec is None:
        return Read(over, "ok", None) if over else Read(None, "none", None)
    if word == "moved":
        return Read(None, "moved", BIND_NONE if rec["bind"] == BIND_NONE else "machine")
    return Read(over or rec["id"], "ok", BIND_NONE if rec["bind"] == BIND_NONE else "machine")


def ensure(state):
    """Makes the file when it is missing, but not under QARGI_DRY=1, where a moved file raises nothing either."""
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
    """Linked, not renamed, to the final name: a rename would replace a file that another process made first. On EEXIST that one is read."""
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
    """None when the file is missing or moved."""
    rec, word = checked(state)
    return rec if word == "ok" else None


def salt(state):
    rec = record(state)
    return rec["salt"] if rec else None


def worktree_key(state, real_path):
    """None without a usable file. The salt keeps a common path from being guessed."""
    s = salt(state)
    if s is None:
        return None
    return hashlib.sha256(s.encode() + b"\0" + os.fsencode(real_path)).hexdigest()[:16]


def principal(state):
    """From the file's id, never QARGI_INSTANCE's."""
    rec = record(state)
    return "qargi-" + rec["id"][:16] if rec else None


def main(argv):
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

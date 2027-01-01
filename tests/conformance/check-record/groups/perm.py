#!/usr/bin/env python3
"""Z22 pin: a step can neither mount (EPERM) nor chown to another id (EPERM, or EINVAL for an unmapped id); exit 0 if so."""
import ctypes
import errno
import os
import sys


def errname(n):
    return errno.errorcode.get(n, str(n))


def libc():
    for name in (None, "libc.so.6"):
        try:
            lib = ctypes.CDLL(name, use_errno=True)
        except OSError:
            continue
        if hasattr(lib, "mount") and hasattr(lib, "umount2"):
            return lib
    return None


def check_mount(tmp, bad):
    target = os.path.join(tmp, "m")
    os.makedirs(target, exist_ok=True)
    lib = libc()
    if lib is None:
        bad.append("no C library with mount(2) was found")
        return
    lib.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_void_p]
    lib.mount.restype = ctypes.c_int
    rc = lib.mount(b"tmpfs", os.fsencode(target), b"tmpfs", 0, None)
    err = ctypes.get_errno()
    if rc == 0:
        bad.append("mount of a tmpfs on %s succeeded" % target)
        lib.umount2.argtypes = [ctypes.c_char_p, ctypes.c_int]
        lib.umount2(os.fsencode(target), 2)  # MNT_DETACH, so nothing stays mounted
    elif err != errno.EPERM:
        bad.append("mount failed with %s, wanted EPERM" % errname(err))
    if os.path.ismount(target):
        bad.append("%s is a mount point after the call" % target)


def check_chown(home, bad):
    path = os.path.join(home, "f")
    with open(path, "w") as f:
        f.write("f\n")
    before = os.stat(path)
    try:
        os.chown(path, 0, 0)
        bad.append("chown of %s to 0:0 succeeded" % path)
    except OSError as e:
        if e.errno not in (errno.EPERM, errno.EINVAL):
            bad.append("chown failed with %s, wanted EPERM or EINVAL" % errname(e.errno))
    after = os.stat(path)
    if (after.st_uid, after.st_gid) != (before.st_uid, before.st_gid):
        bad.append("the owner of %s changed from %d:%d to %d:%d" % (path, before.st_uid, before.st_gid, after.st_uid, after.st_gid))


def main():
    tmp, home = os.environ.get("TMPDIR"), os.environ.get("HOME")
    if not tmp or not home:
        print("perm.py: TMPDIR and HOME must be set in the step", file=sys.stderr)
        return 1
    bad = []
    for check, arg in ((check_mount, tmp), (check_chown, home)):
        try:
            check(arg, bad)
        except OSError as e:
            bad.append("%s: %s" % (check.__name__, e))
    for why in bad:
        print("perm.py: %s" % why, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

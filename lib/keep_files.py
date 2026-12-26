#!/usr/bin/env python3
"""The operations behind `qargi local clean`'s keeping of side files (keep_side_files in lib/local.sh).

  keep_files.py inventory LIMIT OUT
      Walks OUT without following a link and writes, to standard output, one record for each regular file that is not part
      of the standard set (patches/, manifest.json, series.md, log.txt, run.bundle, report.md, report.md.previous, transcript,
      transcript.err): its path relative to OUT, a NUL, its size in decimal, a NUL, the sha256 of its bytes in hex, a NUL, in
      byte order of the path; then the end of the list, an empty path, the number of records and `end`, each followed by a
      NUL, so that a list cut short is told from a whole one. The bytes are read from the descriptor the size is taken from,
      opened without following a link and without waiting on a FIFO that took the file's place, and never more than LIMIT + 1
      of them: a file that holds more than LIMIT bytes (when it is listed, or once it is read) has `-` for its sha256 and the
      bytes found for its size. Exit 0 when the walk was complete. Exit 1 when something could not be inspected (a directory
      that cannot be read, a size that cannot be taken, a file that cannot be read to its end or is no longer a regular file):
      one line for each is written to standard error, and the records found are still written. Exit 3 when the list could not
      be written to standard output (no room): a line says so. Links, FIFOs and sockets are no files of the member's work and
      are not listed.

  keep_files.py sha LIMIT STATE ID
      Reads paths, each followed by a NUL, from standard input and writes, for each, one line to standard output: the sha256
      in hex of STATE/runs-kept/ID/PATH, or `-` when that is not a regular file that can be read whole within LIMIT bytes. No
      link is followed below STATE (runs-kept, ID, each directory of PATH and the file itself are opened with O_NOFOLLOW) and
      no FIFO is waited on. Exit 0 once every line is written.

  keep_files.py copy LIMIT STATE ID OUT REL [NAME]
      Copies OUT/REL to STATE/runs-kept/ID/REL, or to ID/NAME when another name is given. The source is only read: nothing is
      linked to it, since that would change its ctime, by which clean tells that a run changed after its archive was made.
      Every directory below STATE is opened from the descriptor of its parent with O_NOFOLLOW (a directory that is missing is made, mode 700; one that is a link, or no directory, is refused),
      as is the source. The bytes go to a fresh file in STATE/runs-kept/ID (mode 600, O_EXCL), at most LIMIT of them (a
      file that grows past it while it is read is refused, and no more than LIMIT + 1 bytes of it are read), and a rename publishes the file only when the copy is
      complete: a copy that fails leaves no temporary file, and an earlier copy of the same name is neither truncated nor
      removed. The file is synced before the rename, its directory after it, and the parent of each directory below STATE
      on its way, whether the copy made it or found it (one that is there may have been made by a copy that was killed
      before its sync), so a copy that returned 0 survives a crash. A directory sync that the file system does not do
      (EINVAL, ENOTSUP) is a `warning:` line on standard error and the copy goes on; any other failure of a sync fails
      it. A destination name that is a link or a directory is refused, never followed or replaced. Exit 0 on success
      (with the warnings, if any, on standard error), 1 with the reason on standard error.

  keep_files.py sync LIMIT STATE ID REL SHA
      Makes durable a copy that STATE/runs-kept/ID/REL holds already, which a clean keeps in place of copying it again (a
      copy killed after its rename and before its directory sync left a name whose durability is unproved). Each directory
      below STATE is opened from its parent with O_NOFOLLOW (none is made: one that is missing, a link or no directory is
      refused), and the parent of each is synced on the way, as a copy syncs it; the file is opened without following a
      link or waiting on a FIFO, read (no more than LIMIT + 1 bytes), refused unless it is a regular file whose sha256 is
      SHA, and synced, then the directory that holds it. A directory sync is judged as a copy judges it (a `warning:` line
      for EINVAL or ENOTSUP, a failure for any other error). Exit 0 on success, 1 with the reason on standard error.

Standard library only; start it as `python3 -I`.
"""
import errno
import hashlib
import os
import stat
import sys

STANDARD = {b"manifest.json", b"series.md", b"log.txt", b"run.bundle", b"report.md", b"report.md.previous", b"transcript", b"transcript.err"}
MAX_DEPTH = 200
CHUNK = 1 << 20
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC


class Refused(Exception):
    """A reason, in words, that goes to standard error as one line."""


def show(name):
    """A name as one printable line: a control byte, or a byte that is no character, is written \\xNN."""
    if isinstance(name, bytes):
        name = os.fsdecode(name)
    out = []
    for ch in name:
        o = ord(ch)
        if 0xDC80 <= o <= 0xDCFF:
            out.append("\\x%02x" % (o - 0xDC00))
        elif o < 0x20 or 0x7F <= o <= 0x9F or o > 0x10FFFF or 0xD800 <= o <= 0xDFFF:
            out.append("\\x%02x" % o if o < 0x100 else "\\u%04x" % o)
        else:
            out.append(ch)
    return "".join(out)


def why(e):
    return e.strerror or e.__class__.__name__


def open_dir(parent_fd, name, path):
    """The directory `name` in the directory parent_fd, never through a link. `path` names it in a message."""
    try:
        return os.open(name, DIR_FLAGS, dir_fd=parent_fd)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            try:
                is_link = stat.S_ISLNK(os.lstat(name, dir_fd=parent_fd).st_mode)
            except OSError:
                is_link = False
            raise Refused("%s is a link, so nothing can be kept in it" % show(path) if is_link else "%s is not a directory" % show(path))
        raise


def file_digest(fd, name, limit):
    """(size, sha256 hex) of the regular file `name` in the directory fd, read from one descriptor opened without following a link or
    waiting on a FIFO, never more than limit + 1 bytes of it; the sha256 is `-` for a file that holds more than limit bytes (it is not read
    when its size says so). Refused when it is no longer a regular file."""
    f = os.open(name, FILE_FLAGS, dir_fd=fd)
    try:
        return open_digest(f, limit)
    finally:
        os.close(f)


def open_digest(f, limit):
    """(size, sha256 hex) of the file open at f, as file_digest gives them."""
    st = os.fstat(f)
    if not stat.S_ISREG(st.st_mode):
        raise Refused("is no longer a regular file")
    if st.st_size > limit:
        return st.st_size, "-"
    h, total = hashlib.sha256(), 0
    while True:
        chunk = os.read(f, min(CHUNK, limit + 1 - total))
        if not chunk:
            return total, h.hexdigest()
        total += len(chunk)
        if total > limit:
            return max(total, os.fstat(f).st_size), "-"
        h.update(chunk)


def write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def inventory(limit, out):
    found, errors = [], []

    def walk(fd, prefix, depth):
        if depth > MAX_DEPTH:
            errors.append("%s: nested more than %d directories deep, not inspected" % (show(prefix.rstrip(b"/")), MAX_DEPTH))
            return
        try:
            with os.scandir(fd) as it:
                names = [e.name for e in it]
        except OSError as e:
            errors.append("%s: cannot be read (%s)" % (show(prefix.rstrip(b"/")) or ".", why(e)))
            return
        for name in names:
            rel = prefix + os.fsencode(name)
            try:
                st = os.lstat(name, dir_fd=fd)
            except OSError as e:
                errors.append("%s: cannot be examined (%s)" % (show(rel), why(e)))
                continue
            if stat.S_ISDIR(st.st_mode):
                if rel == b"patches":
                    continue
                try:
                    sub = os.open(name, DIR_FLAGS, dir_fd=fd)
                except OSError as e:
                    errors.append("%s: cannot be opened (%s)" % (show(rel), why(e)))
                    continue
                try:
                    walk(sub, rel + b"/", depth + 1)
                finally:
                    os.close(sub)
            elif stat.S_ISREG(st.st_mode):
                if rel in STANDARD:
                    continue
                try:
                    size, sha = file_digest(fd, name, limit)
                except OSError as e:
                    errors.append("%s: cannot be read (%s)" % (show(rel), why(e)))
                    continue
                except Refused as e:
                    errors.append("%s: %s" % (show(rel), e))
                    continue
                found.append((rel, size, sha))

    try:
        fd = os.open(out, DIR_FLAGS)
    except OSError as e:
        errors.append("%s: cannot be opened (%s)" % (show(out), why(e)))
        fd = None
    if fd is not None:
        try:
            walk(fd, b"", 0)
        finally:
            os.close(fd)
    found.sort()
    data = b"".join(rel + b"\0%d\0" % size + sha.encode() + b"\0" for rel, size, sha in found) + b"\0%d\0end\0" % len(found)
    for line in errors:
        print(line, file=sys.stderr)
    try:
        write_all(1, data)   # unbuffered: a list that cannot be written is said here, never again by a flush at exit
    except OSError as e:
        print("the list could not be written (%s)" % why(e), file=sys.stderr)
        return 3
    return 1 if errors else 0


def kept_digests(limit, state, rid, names):
    """The sha256 (hex) of each STATE/runs-kept/ID/NAME, or `-` (see the sha command)."""
    shas = []
    try:
        top = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return ["-"] * len(names)
    try:
        for rel in names:
            parts = rel.split(b"/")
            opened, sha = [], "-"
            try:
                if rid not in ("", ".", "..") and "/" not in rid and not any(p in (b"", b".", b"..") for p in parts):
                    d = top
                    for p in [b"runs-kept", os.fsencode(rid)] + parts[:-1]:
                        d = os.open(p, DIR_FLAGS, dir_fd=d)
                        opened.append(d)
                    _, sha = file_digest(d, parts[-1], limit)
            except (OSError, Refused):
                sha = "-"
            finally:
                for fd in opened:
                    os.close(fd)
            shas.append(sha)
    finally:
        os.close(top)
    return shas


# a directory sync that the file system does not do (it answers that the call is invalid or not supported for a directory) is a warning; any other failure
# of it (an input/output error) fails the copy, whose result would not survive a crash
NO_DIR_SYNC = (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP)


def sync_dir(fd, path):
    """Sync the directory fd (named path in a message), by the policy of NO_DIR_SYNC."""
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in NO_DIR_SYNC:
            raise
        print("warning: %s was not synced: its file system does not sync a directory (%s)" % (show(path), why(e)), file=sys.stderr)


def make_dir(parent_fd, name, path):
    """The directory `name` in parent_fd, made (mode 700) when it is missing, and durable: the parent is synced whether this made it or found it,
    since one that is there may have been made by a copy that was killed before its sync."""
    try:
        os.mkdir(name, 0o700, dir_fd=parent_fd)
    except FileExistsError:
        pass
    sync_dir(parent_fd, os.path.dirname(path))
    return open_dir(parent_fd, name, path)


def copy(limit, state, rid, out, rel, name=None):
    name = rel if name is None else name
    parts, to = rel.split(b"/"), name.split(b"/")
    if rid in ("", ".", "..") or "/" in rid or any(p in (b"", b".", b"..") for p in parts + to):
        raise Refused("%s is not a name that can be kept" % show(name))
    opened = []

    def keep(fd):
        opened.append(fd)
        return fd

    tmp_fd = tmp_name = idd = None
    try:
        # the source: OUT, then each component of REL, none of them a link, the file opened without blocking on a FIFO that took its place
        d = keep(os.open(out, DIR_FLAGS))
        walked = os.path.join(out, "")
        for p in parts[:-1]:
            walked = os.path.join(walked, os.fsdecode(p))
            d = keep(open_dir(d, p, walked))
        try:
            src = keep(os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC, dir_fd=d))
        except OSError as e:
            raise Refused("%s cannot be read (%s)" % (show(rel), why(e)))
        sst = os.fstat(src)
        if not stat.S_ISREG(sst.st_mode):
            raise Refused("%s is no longer a regular file" % show(rel))
        if sst.st_size > limit:
            raise Refused("%s is %d bytes, over the limit of %d bytes that clean keeps" % (show(rel), sst.st_size, limit))
        # the destination: STATE/runs-kept/ID/NAME, each directory opened from its parent, none of them a link
        dd = keep(os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC))
        base = os.path.join(state, "runs-kept")
        dd = keep(make_dir(dd, "runs-kept", base))
        base = os.path.join(base, rid)
        idd = dd = keep(make_dir(dd, rid, base))
        for p in to[:-1]:
            base = os.path.join(base, os.fsdecode(p))
            dd = keep(make_dir(dd, p, base))
        final = to[-1]
        try:
            dst = os.lstat(final, dir_fd=dd)
        except FileNotFoundError:
            dst = None
        if dst is not None and stat.S_ISLNK(dst.st_mode):
            raise Refused("%s is a link, so nothing can be kept in it" % show(os.path.join(base, os.fsdecode(final))))
        if dst is not None and stat.S_ISDIR(dst.st_mode):
            raise Refused("%s is a directory, so nothing can be kept in it" % show(os.path.join(base, os.fsdecode(final))))
        # the copy: a fresh file beside the others of the directory, published by a rename once every byte is in it
        for _ in range(100):
            tmp_name = ".keep.%s" % os.urandom(6).hex()
            try:
                tmp_fd = os.open(tmp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=idd)
                break
            except FileExistsError:
                tmp_name = None
        if tmp_fd is None:
            raise Refused("no temporary file could be made in %s" % show(os.path.join(state, "runs-kept", rid)))
        total = 0
        while True:
            chunk = os.read(src, min(CHUNK, limit + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise Refused("%s grew past the limit of %d bytes that clean keeps while it was read" % (show(rel), limit))
            view = memoryview(chunk)
            while view:
                view = view[os.write(tmp_fd, view):]
        os.fchmod(tmp_fd, stat.S_IMODE(sst.st_mode) & 0o777)
        os.utime(tmp_fd, ns=(sst.st_atime_ns, sst.st_mtime_ns))
        os.fsync(tmp_fd)
        os.close(tmp_fd)
        tmp_fd = None
        os.rename(tmp_name, final, src_dir_fd=idd, dst_dir_fd=dd)
        tmp_name = None
        # the published name is durable once its directory is synced (and the directory the temporary name left, when it is another)
        sync_dir(dd, base)
        if idd != dd:
            sync_dir(idd, os.path.join(state, "runs-kept", rid))
    finally:
        if tmp_fd is not None:
            os.close(tmp_fd)
        if tmp_name is not None and idd is not None:
            try:
                os.unlink(tmp_name, dir_fd=idd)
            except OSError:
                pass
        for fd in opened:
            try:
                os.close(fd)
            except OSError:
                pass
    return 0


def sync_kept(limit, state, rid, rel, want):
    """The sync command: make STATE/runs-kept/ID/REL, which holds the bytes of sha256 WANT already, as durable as a copy that returned 0."""
    parts = rel.split(b"/")
    if rid in ("", ".", "..") or "/" in rid or any(p in (b"", b".", b"..") for p in parts):
        raise Refused("%s is not a name that can be kept" % show(rel))
    opened = []
    try:
        d = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        opened.append(d)
        base = state
        # each directory below STATE opened from its parent, none of them a link and none made; the parent of each is synced, as a copy syncs it
        for p in [b"runs-kept", os.fsencode(rid)] + parts[:-1]:
            sync_dir(d, base)
            base = os.path.join(base, os.fsdecode(p))
            d = open_dir(d, p, base)
            opened.append(d)
        path = os.path.join(base, os.fsdecode(parts[-1]))
        try:
            f = os.open(parts[-1], FILE_FLAGS, dir_fd=d)
        except OSError as e:
            raise Refused("%s cannot be read (%s)" % (show(path), why(e)))
        opened.append(f)
        try:
            _, sha = open_digest(f, limit)
        except Refused as e:
            raise Refused("%s %s" % (show(path), e))
        if sha != want:
            raise Refused("%s no longer holds the bytes it was kept with" % show(path))
        os.fsync(f)
        sync_dir(d, base)
    finally:
        for fd in opened:
            try:
                os.close(fd)
            except OSError:
                pass
    return 0


def main(argv):
    try:
        if len(argv) == 4 and argv[1] == "inventory":
            return inventory(int(argv[2]), argv[3])
        if len(argv) == 5 and argv[1] == "sha":
            names = [n for n in sys.stdin.buffer.read().split(b"\0")[:-1]]
            write_all(1, "".join(sha + "\n" for sha in kept_digests(int(argv[2]), argv[3], argv[4], names)).encode())
            return 0
        if len(argv) in (7, 8) and argv[1] == "copy":
            return copy(int(argv[2]), argv[3], argv[4], argv[5], *map(os.fsencode, argv[6:]))
        if len(argv) == 7 and argv[1] == "sync":
            return sync_kept(int(argv[2]), argv[3], argv[4], os.fsencode(argv[5]), argv[6])
        print("usage: keep_files.py inventory LIMIT OUT | sha LIMIT STATE ID | copy LIMIT STATE ID OUT REL [NAME] | sync LIMIT STATE ID REL SHA", file=sys.stderr)
        return 2
    except Refused as e:
        print(e, file=sys.stderr)
    except OSError as e:
        print("write failed: %s" % why(e), file=sys.stderr)
    except Exception as e:  # nothing but a one-line reason reaches the lead
        print("failed (%s)" % e.__class__.__name__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

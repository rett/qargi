#!/usr/bin/env python3
"""The archive that `qargi local clean RUN --discard` and `--orphans` make before they remove what nobody merged, and `qargi branch prune` of the files git does not keep.

  run_archive.py run STATE NAME [LIVE] [--gen LABEL OUT]...   archives what is left of the run NAME (qargi.XXXXXX): LIVE, its directory where cleanup has put it (left out when it is
                                                   gone), without OMIT below, and each further copy of its output (--gen: the saved copy, a retained or a staged one). LIVE/clone holds the commits
                                                   and the uncommitted, untracked and ignored files as they are on disk: no git runs in it. The run's registry line comes on standard input
  run_archive.py path STATE NAME PATH              archives one directory or file that no run accounts for
  run_archive.py files STATE NAME DIR              archives the files of the directory DIR that standard input names (relative, each ended by a NUL byte; a directory: all of it)
  run_archive.py stamp [LIVE] [--gen LABEL OUT]... a sha256 over the names, modes, sizes and times (of the content and of the entry) of what `run` would archive; `stamp --path PATH`: of what `path` would
  run_archive.py count DIR                         "FILES BYTES STAMP" of what `files` would archive, with the same standard input; exit 1 with the reason when
                                                   they could not be archived: over the limit, one that cannot be read, a repository with a part elsewhere

`run`, `path` and `files` write STATE/runs-archive/NAME-DIGEST.tar.gz (DIGEST: 12 hex digits of the sha256 of its list of entries) and print
"archive PATH BYTES ENTRIES", then "left out: N ..." for sockets, pipes and devices, which hold no work. They print "nothing" when there is nothing to archive. The last line is
"stamp HEX", taken before anything was read: the caller takes the stamp again directly before the removal, and removes nothing when it is another one, so what was written while
or after the archive was made is not lost. Exit 1, with the reason on standard error, when no archive that can be relied on is there; the caller then removes nothing.

What makes it one that can be relied on: it is written beside its name, read back in full (lib/legacy_runs.py contents: the gzip checksum, each entry, the sha256 of each file), compared
with the list that was made from the files before they were packed, flushed to disk, and only then renamed. An archive is never replaced. A rerun after an interruption finds the
archive of the first call and uses it when it holds everything that is still there, so a clean that was cut off half way goes on.

A clone whose git directory names objects outside the run (alternates, a link, a git directory elsewhere) is not archived, nor is anything that holds a repository with
alternates, a nested one or a submodule: the commits would not come back.

What it never does: follow a link (each name is opened below its open directory, O_NOFOLLOW; a link is packed as a link), or leave the file system a directory is on. The archive
has mode 600 and its directory 700, and its entries carry the owner's permissions only. It writes nothing but the archive. python3 -I, standard library only."""
import hashlib
import io
import json
import os
import re
import stat
import sys
import tarfile
from collections import namedtuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_runs as L  # noqa: E402

# The largest archive that is made without asking: the bytes of the files, and one tar header for each entry. 512 MiB is the bound up to which the clone of a run is inspected at all
# (lib/local_run.py INSPECTION_BYTES_MAX), and a pass over that much takes seconds, not minutes; what is larger is mostly build output, and packing it unasked could fill the disk that
# holds the lead's records. Above it nothing is archived, and the removal takes a plan token and the owner's words.
LIMIT = 512 << 20
HEADER = 512
# what of a run's directory is not packed: the home, which holds copies of sign-ins; the bare copy of the lead's repository, which is there; the credential's path
OMIT = ("home", "bare.git", "cred.path")
# rewritten by each look at the refs, so no part of a stamp
DIAGNOSTICS = ("refs.after", "refs.accepted", "refs.diff")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\Z")
CHUNK = 1 << 20
# one thing to archive: PATH, as ARC below the archive's name; without the names OMIT at its top; ONLY (tree_of) names what is taken, None: everything
Source = namedtuple("Source", "arc path omit only", defaults=((), None))


class Walk:
    """One pass over the sources: rows, the list of entries [(arcname, kind, size, link target, sha256)]; with a tar, each entry is packed as it is read."""

    def __init__(self, tar=None):
        self.rows, self.tar, self.total, self.left = [], tar, 0, 0

    def put(self, arc, kind, st, link="", data=None):
        self.total += HEADER + (st.st_size if kind == "file" else 0)
        if self.total > LIMIT:
            raise OSError("it holds more than %d MiB, the most that is archived without asking" % (LIMIT >> 20))
        ti, sha = tarfile.TarInfo(arc), ""
        ti.mtime = int(st.st_mtime)
        ti.mode = stat.S_IMODE(st.st_mode) & 0o700 | (0o700 if kind == "dir" else 0o400)
        if kind == "dir":
            ti.type = tarfile.DIRTYPE
        elif kind == "link":
            ti.type, ti.linkname = tarfile.SYMTYPE, link
        else:
            ti.size = st.st_size
        if kind == "file":
            src = Reader(data, st.st_size, arc)
            if self.tar is not None:
                self.tar.addfile(ti, src)
            else:
                while src.read(CHUNK):
                    pass
            sha = src.end()
        elif self.tar is not None:
            self.tar.addfile(ti)
        self.rows.append((arc, kind, ti.size, link, sha))

    def add(self, arc, dirfd, name, omit=(), dev=None, only=None):
        """The entry NAME of the open directory DIRFD, and what is below it (ONLY: of that, what the tree names)."""
        st = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
        if stat.S_ISLNK(st.st_mode):
            return self.put(arc, "link", st, os.readlink(name, dir_fd=dirfd))
        if not stat.S_ISDIR(st.st_mode) and not stat.S_ISREG(st.st_mode):
            self.left += 1
            return None
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dirfd)
        try:
            now = os.fstat(fd)
            if (now.st_dev, now.st_ino, stat.S_IFMT(now.st_mode)) != (st.st_dev, st.st_ino, stat.S_IFMT(st.st_mode)):
                raise OSError("%s was replaced while it was read" % arc)
            if stat.S_ISREG(now.st_mode):
                return self.put(arc, "file", now, data=fd)
            if dev is not None and now.st_dev != dev:
                raise OSError("%s is on another file system" % arc)
            self.put(arc, "dir", now)
            for n in sorted(os.listdir(fd)):
                if n not in omit and (only is None or n in only):
                    self.add(arc + "/" + n, fd, n, dev=now.st_dev, only=only[n] if only else None)
        finally:
            os.close(fd)

    def top(self, arc, path, omit=(), only=None):
        """The source at PATH: its directory is resolved, PATH itself is not followed. Nothing when it is not there."""
        up = os.open(os.path.dirname(path) or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            try:
                os.stat(os.path.basename(path), dir_fd=up, follow_symlinks=False)
            except FileNotFoundError:
                return
            self.add(arc, up, os.path.basename(path), omit, only=only)
        finally:
            os.close(up)


class Reader:
    """Exactly SIZE bytes of the open file FD, hashed as they are read; a file that is shorter, or longer at the end, changed."""

    def __init__(self, fd, size, arc):
        self.fd, self.left, self.arc, self.sha = fd, size, arc, hashlib.sha256()

    def read(self, n=-1):
        b = os.read(self.fd, min(CHUNK, self.left if n < 0 else min(n, self.left)))
        got = len(b)
        while b and got < min(n, self.left):
            more = os.read(self.fd, min(CHUNK, min(n, self.left) - got))
            if not more:
                break
            b += more
            got += len(more)
        if self.left and not got:
            raise OSError("%s became shorter while it was read" % self.arc)
        self.left -= got
        self.sha.update(b)
        return b

    def end(self):
        if self.left or os.read(self.fd, 1):
            raise OSError("%s changed while it was read" % self.arc)
        return self.sha.hexdigest()


def passed(name, sources, record, tar=None):
    w = Walk(tar)
    for s in sources:
        w.top(name + "/" + s.arc if s.arc else name, s.path, s.omit, s.only)
    if record and w.rows:
        data = record.encode()
        ti = tarfile.TarInfo(name + "/record.json")
        ti.size, ti.mode = len(data), 0o600
        if tar is not None:
            tar.addfile(ti, io.BytesIO(data))
        w.rows.append((ti.name, "file", len(data), "", hashlib.sha256(data).hexdigest()))
    return w


def private_dir(state):
    path = os.path.join(state, "runs-archive")
    linked = os.path.islink(path)
    path = os.path.realpath(path) if linked else path       # the person's link to a larger disk
    os.makedirs(path, mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if os.fstat(fd).st_uid != os.getuid():
            raise OSError("%s belongs to another user" % path)
        if linked and stat.S_IMODE(os.fstat(fd).st_mode) & 0o077:      # not a directory qargi made, so its mode is not changed
            raise OSError("runs-archive is a link to %s, which others can enter: chmod 700 it" % path)
        os.fchmod(fd, 0o700)
    finally:
        os.close(fd)
    return path


def holds(dest, rows, name):
    """None when the archive DEST reads back in full and holds every entry of ROWS as it is (it may hold more: what was removed since); else the reason. The registry
    line is left out of the comparison: a clean that was cut off may have changed it."""
    st = os.lstat(dest)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
        return "it is no file of this user"
    try:
        got = L.contents(dest)
    except (OSError, tarfile.TarError, EOFError, ValueError) as e:
        return "it cannot be read back: %s" % e
    bad = [arc for arc, *what in rows if arc != name + "/record.json" and got.get(arc) != tuple(what)]
    return "it does not hold %s as it is" % ", ".join(ascii(b) for b in bad[:3]) if bad else None


def elsewhere(name, rows):
    """The first entry that says a part of a repository lies outside what is archived, so that its commits would not come back; None: it is whole. In the clone's git
    directory a link says so (one under hooks holds no commits); alternates do in any repository, also in a nested one or a submodule's."""
    git = name + "/clone/.git"
    for arc, kind, *_ in rows:
        if (arc == git and kind != "dir") or (kind == "link" and arc.startswith(git + "/") and not arc.startswith(git + "/hooks/")) or \
           arc == git + "/commondir" or arc.endswith(("/objects/info/alternates", "/objects/info/http-alternates")):
            return arc
    return None


def archive(state, name, sources, record):
    """(path, bytes, entries, left out) of the archive that holds the sources, or None when there is nothing to archive."""
    if not NAME.match(name):
        raise OSError("%s is no name for an archive" % ascii(name))
    first = passed(name, sources, record)
    if all(kind == "dir" for _, kind, *_ in first.rows):
        return None
    out = elsewhere(name, first.rows)
    if out:
        raise OSError("%s keeps a part of a repository outside of it, so the archive would not hold its commits" % ascii(out))
    adir = private_dir(state)
    old = re.compile(re.escape(name) + r"-[0-9a-f]{12}\.tar\.gz\Z")
    for n in os.listdir(adir):
        m = re.fullmatch(r"\." + re.escape(name) + r"\.([0-9]+)\.tmp", n)
        if m and not os.path.exists("/proc/" + m[1]):          # what a call that was killed left
            os.unlink(os.path.join(adir, n))
    digest = hashlib.sha256(json.dumps(first.rows).encode()).hexdigest()[:12]
    dest = os.path.join(adir, "%s-%s.tar.gz" % (name, digest))
    for n in sorted(os.listdir(adir)):
        have = os.path.join(adir, n)
        if old.match(n):
            why = holds(have, first.rows, name)
            if not why:
                os.chmod(have, 0o600)
                L.sync(have)
                L.sync(adir, os.O_DIRECTORY)
                return have, os.path.getsize(have), len(first.rows), first.left
            if have == dest:
                raise OSError("an archive %s is there already and %s: it is kept" % (dest, why))
    tmp = os.path.join(adir, ".%s.%d.tmp" % (name, os.getpid()))
    fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f, tarfile.open(fileobj=f, mode="w:gz", compresslevel=6) as tar:
            second = passed(name, sources, record, tar)
        if second.rows != first.rows:
            raise OSError("a file of it changed while it was archived")
        why = holds(tmp, first.rows, name)
        if why:
            raise OSError("the archive was not kept: %s" % why)
        L.sync(tmp)
        os.rename(tmp, dest)
        L.sync(adir, os.O_DIRECTORY)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return dest, os.path.getsize(dest), len(first.rows), first.left


def tree_of(data):
    """The NUL separated relative paths DATA as nested {name: tree}, None for a path itself: everything below it."""
    top = {}
    for path in os.fsdecode(data).split("\0"):
        parts = path.rstrip("/").split("/")
        if parts == [""]:
            continue
        if any(p in ("", ".", "..") for p in parts):
            raise ValueError
        at = top
        for p in parts[:-1]:
            at = at.setdefault(p, {})
            if at is None:
                break
        else:
            at[parts[-1]] = None
    return top


def chosen(path, only):
    """The paths ONLY names below PATH."""
    for n in sorted(only):
        if only[n] is None:
            yield os.path.join(path, n)
        else:
            yield from chosen(os.path.join(path, n), only[n])


def stamp(sources, seen=None):
    """The digest of what the sources look like. The time of the entry (ctime) shows a file that was rewritten with its size and its old time put back.
    SEEN, a list, takes (name, mode, size, whether it can be read) of each entry."""
    h = hashlib.sha256()

    def line(p, rel):
        try:
            st = os.lstat(p)
            h.update(b"%s\0%d\0%d\0%d\0%d\n" % (os.fsencode(rel), st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
            if seen is not None:
                need = os.R_OK | os.X_OK if stat.S_ISDIR(st.st_mode) else os.R_OK if stat.S_ISREG(st.st_mode) else 0
                seen.append((rel, st.st_mode, st.st_size, not need or os.access(p, need)))
        except OSError as e:
            h.update(b"%s\0unread %d\n" % (os.fsencode(rel), e.errno or 0))

    for s in sources:
        skip = tuple(s.omit) + (DIAGNOSTICS if s.omit else ())
        for top in [s.path] if s.only is None else chosen(s.path, s.only):
            under = s.arc + "/" + os.path.relpath(top, s.path)
            if not s.omit:                 # the directory of a run itself changes with the diagnostics written into it
                line(top, under)
            if os.path.islink(top):
                continue
            for base, dirs, files in os.walk(top, onerror=lambda e: h.update(b"unlisted %s\n" % os.fsencode(e.filename or ""))):
                dirs[:] = sorted(d for d in dirs if base != top or d not in skip)
                for n in sorted(dirs + [f for f in files if base != top or f not in skip]):
                    line(os.path.join(base, n), under + "/" + os.path.relpath(os.path.join(base, n), top))
    return h.hexdigest()


def sources_of(args):
    """[LIVE] [--gen LABEL OUT]... or --path PATH -> the sources; the generation `live` is part of LIVE."""
    live, gens = None, []
    args = list(args)
    if len(args) == 2 and args[0] == "--path":
        return [Source("", args[1])]
    if args and args[0] != "--gen":
        live = args.pop(0)
    while args:
        if len(args) < 3 or args[0] != "--gen" or not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", args[1]):
            raise ValueError
        if args[1] != "live" or not live:
            gens.append(Source("generations/" + args[1], args[2]))
        args = args[3:]
    return ([Source("", live, OMIT)] if live else []) + gens


def main(argv):
    record = ""
    try:
        cmd, rest = argv[0], argv[1:]
        if cmd == "stamp":
            print(stamp(sources_of(rest)))
            return 0
        if cmd == "count" and len(rest) == 1:
            seen = []
            got = stamp([Source("", rest[0], only=tree_of(sys.stdin.buffer.read()))], seen)
            size = sum(n for _, m, n, _ in seen if stat.S_ISREG(m))
            shut = [rel for rel, _, _, ok in seen if not ok]
            if shut:
                raise OSError("%s cannot be read" % ascii(shut[0].lstrip("/")))
            out = elsewhere("", [(rel, "dir" if stat.S_ISDIR(m) else "link" if stat.S_ISLNK(m) else "file") for rel, m, _, _ in seen])
            if out:
                raise OSError("%s keeps a part of a repository outside of it, so the archive would not hold its commits" % ascii(out.lstrip("/")))
            if size + HEADER * len(seen) > LIMIT:
                raise OSError("they hold more than %d MiB, the most that is archived without asking" % (LIMIT >> 20))
            print("%d %d %s" % (sum(not stat.S_ISDIR(m) for _, m, _, _ in seen), size, got))
            return 0
        if cmd == "path" and len(rest) == 3:
            sources = [Source("", rest[2])]
        elif cmd == "files" and len(rest) == 3:
            sources = [Source("", rest[2], only=tree_of(sys.stdin.buffer.read()))]
        elif cmd == "run" and len(rest) >= 2:
            sources, record = sources_of(rest[2:]), sys.stdin.read()
        else:
            raise ValueError
    except (IndexError, ValueError):
        print("usage: run_archive.py run STATE NAME [LIVE] [--gen LABEL OUT]... | path STATE NAME PATH | files STATE NAME DIR | "
              "stamp [LIVE] [--gen LABEL OUT]... | stamp --path PATH | count DIR", file=sys.stderr)
        return 64
    except OSError as e:
        print("not archived: %s" % ascii(str(e))[1:-1], file=sys.stderr)
        return 1
    before = stamp(sources)          # first: what changes from here on makes another stamp
    try:
        got = archive(rest[0], rest[1], sources, record)
    except (OSError, tarfile.TarError, EOFError, ValueError, RecursionError) as e:
        print("not archived: %s" % (ascii(str(e))[1:-1] if str(e) else type(e).__name__), file=sys.stderr)
        return 1
    if got is None:
        print("nothing")
    else:
        print("archive %s %d %d" % got[:3])
        if got[3]:
            print("left out: %d socket(s), pipe(s) or device(s), which hold no work" % got[3])
    print("stamp " + before)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

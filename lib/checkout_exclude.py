#!/usr/bin/env python3
"""The exclude line of each file qargi writes in a checkout. Standard library only.

Every qargi writer of a file or link in a checkout (the link engine, lib/linker.py, for packs link and project link; agent add, rename,
refresh and remove in lib/agent.sh; install.sh --project) hides it from git with its own line of the repository's exclude file, and
takes that line out again when it removes the file. This module is the one place that line is made, written and removed:

  the file   the one git reads for the checkout: `git rev-parse --git-path info/exclude`, so a linked worktree writes the file of its
             repository (the one every worktree reads), not a file of its own. A file that is a symbolic link is refused, never followed
  the line   the path relative to the top of the checkout, anchored with a leading / and escaped: \\, *, ? and [ get a backslash, and so
             do the trailing spaces git would otherwise drop, so the line matches that one path and no other. A path with a control
             character, an empty, . or .. part, or a first part .git has no line (a caller defect, ValueError)
  add        the missing lines are appended; every other line of the file stays as it is, byte for byte, and a line already there is
             not written twice (a second add changes nothing, not even the file's time)
  remove     every line equal to one of the paths' lines goes; the rest stays as it is
  tracked    a path the repository tracks (the path itself, or a file below it) cannot be hidden: add refuses it with
             checkout-tracked-conflict (exit 1) before anything is written, and so does check, which a writer calls before it writes
             the file itself

The file is locked while it is read and rewritten: an exclusive flock on the open file, taken again when another writer replaced the
file while this one waited, and the new text goes to a temporary file beside it that is renamed over it, so a reader sees the old file
or the new one, never half of it. The file is never opened through a symbolic link, and one that is not a regular file is refused.

  checkout_exclude.py line REL...                                 the line of each path, one per line
  checkout_exclude.py file CHECKOUT                               the exclude file git reads for CHECKOUT (exit 1 outside a work tree)
  checkout_exclude.py check [--verb V] [--project P] CHECKOUT REL...   refuses (exit 1) when the repository tracks one of the paths
  checkout_exclude.py add [--verb V] [--project P] CHECKOUT REL...     the same check, then the missing lines
  checkout_exclude.py remove CHECKOUT REL...                      the lines of the paths go

CHECKOUT is a directory of a work tree (its top, or a directory below it) and each REL a path relative to it; the line is anchored at
the top, so it carries the directory's own path below the top (`line` takes REL relative to the top). Outside a git work tree check, add
and remove do nothing (exit 0): there is no repository to keep the file out of. A failure (a file that cannot be read or written, a lock
another writer holds for longer than LOCK_WAIT seconds) is exit 1 with the reason and nothing written; a usage error exit 2. Library use:
has_line, line_of, locate, exclude_file, lines_of, tracked, check, add, remove and edit."""
import errno
import fcntl
import os
import re
import stat
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import refusal  # noqa: E402

LOCK_WAIT = 10                      # seconds a writer waits for another one to finish with the file
MAX_BYTES = 4 << 20                 # an exclude file is read up to this size
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
SPECIAL = "\\*?["                   # the characters of a pattern that a backslash makes literal


class Failure(Exception):
    """The file could not be read, locked or written: nothing was written."""


def git(checkout, *args):
    """(exit status, stdout bytes) of a git command in checkout, with no repository override from the environment."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_LITERAL_PATHSPECS",
                                                             "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS")}
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", checkout] + list(args), capture_output=True,
                           stdin=subprocess.DEVNULL, env=env)
    except OSError as e:
        raise Failure("cannot run git: %s" % (e.strerror or e))
    return r.returncode, r.stdout


def parts_of(rel):
    """The parts of rel, a path relative to the top of a checkout; ValueError for a path that has no line."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or CTRL_RE.search(rel):
        raise ValueError("not a path relative to the checkout: %r" % (rel,))
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts) or parts[0] == ".git":
        raise ValueError("not a path relative to the checkout: %r" % (rel,))
    return parts


def has_line(rel):
    """True when rel is a path that has a line (see parts_of): a writer hides only those, and a name with a control character in it
    (a stale link a caller removes, say) is left out."""
    try:
        parts_of(rel)
    except ValueError:
        return False
    return True


def line_of(rel):
    """The anchored, escaped line that matches the path rel and nothing else."""
    parts_of(rel)
    body = "".join("\\" + c if c in SPECIAL else c for c in rel)
    tail = len(body) - len(body.rstrip(" "))
    if tail:
        body = body[:-tail] + "\\ " * tail
    return "/" + body


def locate(checkout):
    """(top, exclude file, prefix) of the work tree checkout is in: its top, the absolute path of the exclude file git reads for it and
    the path of checkout below the top ("" at the top, else ending in /), or None when checkout is not in a git work tree."""
    # --git-path without --path-format=absolute: that form resolves symbolic links, and the file's own link must stay visible (it is
    # refused, not written through). A relative answer is relative to the directory git ran in.
    rc, out = git(checkout, "rev-parse", "--show-toplevel", "--git-path", "info/exclude")
    lines = os.fsdecode(out).splitlines() if rc == 0 else []
    if len(lines) != 2 or not os.path.isabs(lines[0]) or not lines[1]:
        return None
    top = os.path.realpath(lines[0])
    path = os.path.normpath(os.path.join(os.path.realpath(checkout), lines[1]))
    here = os.path.relpath(os.path.realpath(checkout), top)
    if here == ".":
        return top, path, ""
    if here == ".." or here.startswith("../"):
        raise Failure("%s is not inside the work tree of %s" % (checkout, top))
    return top, path, here + "/"


def exclude_file(checkout):
    """The absolute path of the exclude file git reads for checkout, or None when checkout is not in a git work tree."""
    where = locate(checkout)
    return where[1] if where else None


def tracked(checkout, rels):
    """The paths of rels (relative to checkout) the repository tracks, the path itself or a file below it, in the order given. A path is
    any relative one without a NUL, .. or an empty part, control characters allowed: git is asked whether it tracks it, whether or not
    the path has a line."""
    if not rels:
        return []
    for r in rels:
        if not isinstance(r, str) or not r or r.startswith("/") or "\0" in r or any(p in ("", "..") for p in r.split("/")):
            raise ValueError("not a path relative to the checkout: %r" % (r,))
    rc, out = git(checkout, "--literal-pathspecs", "ls-files", "-z", "--", *rels)
    if rc != 0:
        raise Failure("cannot ask git which files %s tracks" % checkout)
    files = [os.fsdecode(n) for n in out.split(b"\0") if n]
    return [r for r in rels if any(f == r or f.startswith(r + "/") for f in files)]


def refuse_tracked(path, verb=None, project=None):
    """Print checkout-tracked-conflict for path and exit with its status."""
    pairs = [("path", path)]
    if verb and refusal.VERB_RE.fullmatch(verb) and len(verb) <= 80:
        pairs.insert(0, ("verb", verb))
    sys.exit(refusal.refuse("checkout-tracked-conflict", pairs, verb=verb, project=project))


def check(checkout, rels, verb=None, project=None):
    """Refuse (exit) when the repository tracks one of rels; nothing is written either way."""
    rels = list(rels)
    if lines_of(checkout, rels)[0] is None:
        return
    t = tracked(checkout, rels)
    if t:
        refuse_tracked(t[0], verb, project)


def _open_locked(path, create):
    """A descriptor of the exclude file at path, open and locked, or None when it is absent and create is false. Taken again when the
    file was replaced while this writer waited for the lock (a rename by another writer)."""
    deadline = time.monotonic() + LOCK_WAIT
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | (os.O_CREAT if create else 0)
    while True:
        if create:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            fd = os.open(path, flags, 0o666)
        except FileNotFoundError:
            if create:
                raise
            return None
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise Failure("%s is a symbolic link; qargi does not write through it" % path)
            raise
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise Failure("%s is not a regular file" % path)
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise Failure("another writer holds %s (a lock for longer than %d seconds); try again once it is done" % (path, LOCK_WAIT))
                    time.sleep(0.05)
            try:
                now = os.lstat(path)
            except FileNotFoundError:
                now = None
        except BaseException:
            os.close(fd)
            raise
        if now is not None and (now.st_dev, now.st_ino) == (st.st_dev, st.st_ino):
            return fd
        os.close(fd)


def _read(fd, path):
    chunks, size = [], 0
    while True:
        b = os.read(fd, 65536)
        if not b:
            return b"".join(chunks)
        size += len(b)
        if size > MAX_BYTES:
            raise Failure("%s is larger than %d bytes; it is not read" % (path, MAX_BYTES))
        chunks.append(b)


def _replace(path, fd, data):
    """Write data to a temporary file beside path and rename it over path (the mode of the file stays)."""
    mode = stat.S_IMODE(os.fstat(fd).st_mode)
    tmp = os.path.join(os.path.dirname(path), ".%s.qargi-tmp.%d" % (os.path.basename(path), os.getpid()))
    tfd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(tfd, view):]
            os.fchmod(tfd, mode)
            os.fsync(tfd)
        finally:
            os.close(tfd)
        os.rename(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def edit(path, add=(), remove=()):
    """Append the lines of add that are missing and drop every line equal to one of remove, in the file at path, under its lock.
    (added, removed): the lines that were appended and the lines that were dropped. The file is rewritten only when it changes."""
    add = [a for a in dict.fromkeys(add) if a not in set(remove)]
    if not add and not remove:
        return [], []
    try:
        fd = _open_locked(path, create=bool(add))
        if fd is None:
            return [], []
        try:
            data = _read(fd, path)
            lines = data.split(b"\n")
            drop = {os.fsencode(r) for r in remove}
            gone = [os.fsdecode(l) for l in lines if l in drop]
            kept = [l for l in lines if l not in drop]
            have = set(kept)
            new = [a for a in add if os.fsencode(a) not in have]
            if not new and not gone:
                return [], []
            text = b"\n".join(kept)
            if new:
                if text and not text.endswith(b"\n"):
                    text += b"\n"
                text += b"".join(os.fsencode(a) + b"\n" for a in new)
            _replace(path, fd, text)
            return new, list(dict.fromkeys(gone))
        finally:
            os.close(fd)
    except OSError as e:
        raise Failure("cannot change %s: %s" % (path, e.strerror or e))


def lines_of(checkout, rels):
    """(exclude file, [the line of each path]) for paths relative to checkout, or (None, []) when checkout is not in a git work tree. The
    lines are anchored at the top of the work tree, so a path below a subdirectory of it carries that subdirectory."""
    rels = list(rels)
    for r in rels:
        parts_of(r)
    where = locate(checkout)
    if where is None:
        return None, []
    return where[1], [line_of(where[2] + r) for r in rels]


def add(checkout, rels, verb=None, project=None):
    """Refuse a path the repository tracks (exit), then append the missing lines. (exclude file, lines added); (None, []) outside a
    work tree."""
    rels = list(rels)
    path, lines = lines_of(checkout, rels)
    if path is None:
        return None, []
    t = tracked(checkout, rels)
    if t:
        refuse_tracked(t[0], verb, project)
    return path, edit(path, add=lines)[0]


def remove(checkout, rels):
    """Drop the lines of rels. (exclude file, lines removed); (None, []) outside a work tree."""
    path, lines = lines_of(checkout, rels)
    if path is None:
        return None, []
    return path, edit(path, remove=lines)[1]


USAGE = ("usage: checkout_exclude.py line REL... | file CHECKOUT | check|add [--verb VERB] [--project NAME] CHECKOUT REL... | "
         "remove CHECKOUT REL...")


def main(argv):
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    cmd, rest = argv[0], list(argv[1:])
    opts = {"verb": None, "project": None}
    while cmd in ("check", "add") and rest and rest[0] in ("--verb", "--project"):
        if len(rest) < 2:
            print("checkout_exclude.py: %s needs a value" % rest[0], file=sys.stderr)
            return 2
        opts[rest[0][2:]] = rest[1]
        rest = rest[2:]
    try:
        if cmd == "line" and rest:
            for r in rest:
                print(line_of(r))
            return 0
        if cmd == "file" and len(rest) == 1:
            path = exclude_file(rest[0])
            if path is None:
                print("qargi: %s is not in a git work tree" % rest[0], file=sys.stderr)
                return 1
            print(path)
            return 0
        if cmd in ("check", "add", "remove") and len(rest) >= 2:
            co, rels = rest[0], rest[1:]
            if not os.path.isdir(co):
                print("qargi: %s is not a directory" % co, file=sys.stderr)
                return 1
            if cmd == "check":
                check(co, rels, **opts)
            elif cmd == "add":
                add(co, rels, **opts)
            else:
                remove(co, rels)
            return 0
    except ValueError as e:
        print("checkout_exclude.py: %s" % e, file=sys.stderr)
        return 2
    except Failure as e:
        print("qargi: %s; nothing was written" % e, file=sys.stderr)
        return 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

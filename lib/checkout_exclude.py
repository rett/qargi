#!/usr/bin/env python3
"""The exclude line of each file qargi writes in a checkout. Standard library only.

Every qargi writer of a file or link in a checkout (the link engine, lib/linker.py, for packs link and project link; agent add, rename,
refresh and remove in lib/agent.sh; install.sh --project) hides it from git with its own line of the repository's exclude file, and
takes that line out again when it removes the file. This module is the one place that line is made, written and removed:

  the file   the one git reads for the checkout, info/exclude in the repository's common git directory, so a linked worktree writes
             the file of its repository (the one every worktree reads), not a file of its own. The common directory is taken only once
             the work tree's own registration confirms it (see locate), info/ is opened from it without following a link, and the file
             is read, written and renamed relative to that directory's descriptor: a link at info/ or at the file is refused
  the line   the path relative to the top of the checkout, anchored with a leading / and escaped: \\, *, ? and [ get a backslash, and so
             do the trailing spaces git would otherwise drop, so the line matches that one path and no other. A path with a control
             character, an empty, . or .. part, or a first part .git has no line (a caller defect, ValueError). With core.ignoreCase
             true git matches the line regardless of case: a line is then refused (a failure, nothing written) while another case
             variant of the path, or of a directory on its way, exists in the work tree, as it would hide that one too. A .gitignore
             of the work tree that negates the line still shows the path: git reads those after the exclude file
  add        the missing lines are appended; every other line of the file stays as it is, byte for byte, and with none missing the
             file is not opened for writing
  remove     every line equal to one of the paths' lines goes, unless the path is there in another work tree of the repository (all
             of them read the one file: a link another worktree still has keeps the line it needs); the rest stays as it is. The
             decision is made under the file's lock, from the worktree list git keeps
  restore    a writer whose act failed with nothing changed puts the file back to the exact bytes it had before its edit (order,
             duplicates, a missing last newline), when no one else wrote the file since; otherwise it takes out only the lines it added
  tracked    a path the repository tracks (the path itself, or a file below it) cannot be hidden: add refuses it with
             checkout-tracked-conflict (exit 1) before anything is written, and so does check, which a writer calls before it writes
             the file itself

The file is locked while it is read and rewritten: an exclusive flock on the open file, taken again when another writer replaced the
file while this one waited, and the new text goes to a temporary file beside it that is renamed over it, so a reader sees the old file
or the new one, never half of it. The file is never opened through a symbolic link, and one that is not a regular file is refused.

Not a repository and a failure are told apart: a directory git confirms is in no work tree has no exclude file (check, add and remove do
nothing there), while a work tree whose git directory cannot be resolved or confirmed, or whose info/ or exclude file is unsafe, is a
failure (exit 1) and nothing is written.

  checkout_exclude.py line REL...                                 the line of each path, one per line
  checkout_exclude.py file CHECKOUT                               the exclude file git reads for CHECKOUT, once its git directory is
                                                                  confirmed and info/ and the file are safe to write (nothing is
                                                                  written); exit 3 when CHECKOUT is in no git work tree, 1 on a failure
  checkout_exclude.py check [--verb V] [--project P] CHECKOUT REL...   refuses (exit 1) when the repository tracks one of the paths
  checkout_exclude.py add [--verb V] [--project P] CHECKOUT REL...     the same check, then the missing lines
  checkout_exclude.py remove [--if-gone] CHECKOUT REL...          the lines of the paths go; with --if-gone only those of paths that are
                                                                  not there (a writer that removed its files first)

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
    """The file could not be read, locked or written: nothing was written. `readonly`: the file or its directory cannot be written here."""

    def __init__(self, text, readonly=False):
        super().__init__(text)
        self.readonly = readonly


def _env():
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_LITERAL_PATHSPECS",
                                                             "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS", "GIT_CEILING_DIRECTORIES",
                                                             "GIT_DISCOVERY_ACROSS_FILESYSTEM", "LANGUAGE")}
    env["LC_ALL"] = "C"                                      # git's messages are read below (not a repository)
    return env


def run(checkout, *args):
    """(exit status, stdout bytes, stderr bytes) of a git command in checkout, with no repository override from the environment."""
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", checkout] + list(args), capture_output=True,
                           stdin=subprocess.DEVNULL, env=_env())
    except OSError as e:
        raise Failure("cannot run git: %s" % (e.strerror or e))
    return r.returncode, r.stdout, r.stderr


def git(checkout, *args):
    """(exit status, stdout bytes) of a git command in checkout."""
    rc, out, _ = run(checkout, *args)
    return rc, out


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


class Where(str):
    """The exclude file of a work tree: its path (a str, for messages) with what opening it safely needs: the top of the work tree, the
    confirmed common git directory and the path of the caller's directory below the top ("" at the top, else ending in /)."""

    def __new__(cls, path, top, common, prefix):
        w = str.__new__(cls, path)
        w.top, w.common, w.prefix = top, common, prefix
        return w


def _one_path(checkout, what, *args):
    """The one path a git query prints, read whole: a path with a newline or a NUL in it cannot be told from git's own separators, so it
    is a failure, never cut (splitting on line breaks would also cut at the other line separators a file name may hold)."""
    rc, out, err = run(checkout, *args)
    if rc != 0:
        raise Failure("git cannot tell the %s of %s: %s" % (what, checkout, os.fsdecode(err).strip().splitlines()[-1:] or "no reason given"))
    if not out.endswith(b"\n") or b"\n" in out[:-1] or b"\0" in out or len(out) < 2:
        raise Failure("git reported a %s for %s that qargi cannot read as one path" % (what, checkout))
    return os.fsdecode(out[:-1])


def _read_small(path):
    with open(path, "rb") as f:
        return f.read(65536)


def _confirm(top, gitdir, common):
    """Refuse (Failure) a git directory the work tree at top does not own: top/.git is the directory itself (the main work tree), or a
    file naming gitdir, which then either is a worktree its common directory registers (common/worktrees/NAME, whose gitdir file names
    top/.git back) or records top as its core.worktree. A link at top/.git is refused."""
    dotgit = os.path.join(top, ".git")
    try:
        st = os.lstat(dotgit)
    except OSError:
        raise Failure("%s has no .git of its own, so its git directory cannot be confirmed" % top)
    if stat.S_ISDIR(st.st_mode):
        if os.path.realpath(dotgit) == gitdir == common:
            return
        raise Failure("the git directory git reports for %s is not %s" % (top, dotgit))
    if not stat.S_ISREG(st.st_mode):
        raise Failure("%s is a symbolic link or not a regular file; the git directory it leads to is not trusted" % dotgit)
    try:
        text = os.fsdecode(_read_small(dotgit))
    except OSError as e:
        raise Failure("cannot read %s: %s" % (dotgit, e.strerror or e))
    named = text[len("gitdir: "):].rstrip("\n") if text.startswith("gitdir: ") else ""
    if not named or "\n" in named or os.path.realpath(os.path.join(top, named)) != gitdir:
        raise Failure("%s does not name the git directory git reports for it" % dotgit)
    if gitdir != common:
        try:
            back = os.fsdecode(_read_small(os.path.join(gitdir, "gitdir"))).rstrip("\n")
        except OSError:
            back = ""
        if os.path.dirname(gitdir) != os.path.join(common, "worktrees") or not back or os.path.realpath(back) != os.path.realpath(dotgit):
            raise Failure("the repository at %s does not register the worktree %s" % (common, top))
        return
    rc, out, _ = run(top, "config", "--file", os.path.join(gitdir, "config"), "--get", "core.worktree")
    wt = os.fsdecode(out).rstrip("\n") if rc == 0 else ""
    if not wt or os.path.realpath(os.path.join(gitdir, wt)) != top:
        raise Failure("the git directory %s does not record %s as its work tree" % (gitdir, top))


def locate(checkout):
    """The Where of the work tree checkout is in, or None when git confirms checkout is in no work tree. Any other doubt is a Failure: git
    cannot be asked, checkout is inside a git directory, a reported path cannot be read whole, or the work tree's registration does not
    confirm the git directory (_confirm)."""
    rc, out, err = run(checkout, "rev-parse", "--is-inside-work-tree")
    if rc != 0:
        if b"not a git repository" in err:
            return None
        raise Failure("git cannot tell whether %s is in a work tree: %s" % (checkout, os.fsdecode(err).strip().splitlines()[-1:] or "no reason given"))
    if out != b"true\n":
        raise Failure("%s is inside a git directory, not in a work tree" % checkout)
    here = os.path.realpath(checkout)
    top = os.path.realpath(_one_path(checkout, "top of the work tree", "rev-parse", "--show-toplevel"))
    gitdir = os.path.realpath(_one_path(checkout, "git directory", "rev-parse", "--absolute-git-dir"))
    common = os.path.realpath(os.path.join(here, _one_path(checkout, "common git directory", "rev-parse", "--git-common-dir")))
    _confirm(top, gitdir, common)
    rel = os.path.relpath(here, top)
    if rel == ".." or rel.startswith("../"):
        raise Failure("%s is not inside the work tree of %s" % (checkout, top))
    return Where(os.path.join(common, "info", "exclude"), top, common, "" if rel == "." else rel + "/")


def exclude_file(checkout):
    """The absolute path of the exclude file git reads for checkout, or None when checkout is in no git work tree."""
    return locate(checkout)


DIRFLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _walk(path):
    """A descriptor of the directory path (absolute, already free of links), opened one component at a time without following one."""
    fd = os.open("/", DIRFLAGS)
    try:
        for part in [p for p in path.split("/") if p]:
            nfd = os.open(part, DIRFLAGS, dir_fd=fd)
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd


def _info(where, create):
    """A descriptor of info/ in the common git directory, opened without following a link (made when create), or None when it is absent."""
    try:
        cfd = _walk(where.common)
    except OSError as e:
        raise Failure("cannot open the git directory %s without following a link: %s" % (where.common, e.strerror or e))
    try:
        try:
            return os.open("info", DIRFLAGS, dir_fd=cfd)
        except FileNotFoundError:
            if not create:
                return None
            os.mkdir("info", 0o777, dir_fd=cfd)
            return os.open("info", DIRFLAGS, dir_fd=cfd)
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.ENOTDIR):
                raise Failure("%s is a symbolic link or not a directory; qargi does not write through it" % os.path.join(where.common, "info"))
            raise
    finally:
        os.close(cfd)


def preflight(where):
    """Refuse (Failure) an exclude file that could not be written safely, writing nothing: info/ or the file is a link or of the wrong
    type. Absent ones are fine (add makes them)."""
    try:
        dfd = _info(where, create=False)
    except OSError as e:
        raise Failure("cannot open %s: %s" % (os.path.dirname(where), e.strerror or e))
    if dfd is None:
        return
    try:
        st = os.stat("exclude", dir_fd=dfd, follow_symlinks=False)
    except FileNotFoundError:
        return
    finally:
        os.close(dfd)
    if stat.S_ISLNK(st.st_mode):
        raise Failure("%s is a symbolic link; qargi does not write through it" % where)
    if not stat.S_ISREG(st.st_mode):
        raise Failure("%s is not a regular file" % where)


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
    """Refuse (exit) when the repository tracks one of rels, whatever their names (a name with no line is asked about too); nothing is
    written either way."""
    rels = list(rels)
    if not rels or locate(checkout) is None:
        return
    t = tracked(checkout, rels)
    if t:
        refuse_tracked(t[0], verb, project)


def _open_locked(dfd, label, create):
    """A descriptor of the file exclude in the directory dfd, open and locked, or None when it is absent and create is false. Taken again
    when the file was replaced while this writer waited for the lock (a rename by another writer)."""
    deadline = time.monotonic() + LOCK_WAIT
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | (os.O_CREAT if create else 0)
    while True:
        try:
            fd = os.open("exclude", flags, 0o666, dir_fd=dfd)
        except FileNotFoundError:
            if create:
                raise
            return None
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise Failure("%s is a symbolic link; qargi does not write through it" % label)
            raise
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise Failure("%s is not a regular file" % label)
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise Failure("another writer holds %s (a lock for longer than %d seconds); try again once it is done" % (label, LOCK_WAIT))
                    time.sleep(0.05)
            try:
                now = os.stat("exclude", dir_fd=dfd, follow_symlinks=False)
            except FileNotFoundError:
                now = None
        except BaseException:
            os.close(fd)
            raise
        if now is not None and (now.st_dev, now.st_ino) == (st.st_dev, st.st_ino):
            return fd
        os.close(fd)


def _read(fd, label):
    chunks, size = [], 0
    while True:
        b = os.read(fd, 65536)
        if not b:
            return b"".join(chunks)
        size += len(b)
        if size > MAX_BYTES:
            raise Failure("%s is larger than %d bytes; it is not read" % (label, MAX_BYTES))
        chunks.append(b)


def _replace(dfd, fd, data):
    """Write data to a temporary file beside the exclude file (in the directory dfd) and rename it over it; the mode of the file stays."""
    mode = stat.S_IMODE(os.fstat(fd).st_mode)
    tmp = ".exclude.qargi-tmp.%d" % os.getpid()
    tfd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode, dir_fd=dfd)
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(tfd, view):]
            os.fchmod(tfd, mode)
            os.fsync(tfd)
        finally:
            os.close(tfd)
        os.rename(tmp, "exclude", src_dir_fd=dfd, dst_dir_fd=dfd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except OSError:
            pass
        raise


def path_of(line):
    """The path, relative to the top of the work tree, that a line made by line_of matches: the inverse of line_of."""
    out, i, body = [], 0, line[1:] if line.startswith("/") else line
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body):
            i += 1
        out.append(body[i])
        i += 1
    return "".join(out)


def other_trees(where):
    """The tops of the other work trees of where's repository (git worktree list), read whole."""
    rc, out, _ = run(where.top, "worktree", "list", "--porcelain", "-z")
    if rc != 0:
        raise Failure("git cannot list the work trees of %s" % where.top)
    tops = [os.fsdecode(f[len(b"worktree "):]) for f in out.split(b"\0") if f.startswith(b"worktree ")]
    return [t for t in tops if os.path.realpath(t) != where.top]


class Change:
    """What one edit did: the lines added and removed, and the file's bytes before and after (None: the file was not there)."""

    def __init__(self, added=(), removed=(), before=None, after=None):
        self.added, self.removed, self.before, self.after = list(added), list(removed), before, after


def _locked(where, create, act):
    """Run act(dfd, fd, data) under the exclude file's lock; None when the file (or info/) is absent and create is false."""
    try:
        dfd = _info(where, create=create)
        if dfd is None:
            return None
        try:
            fd = _open_locked(dfd, where, create=create)
            if fd is None:
                return None
            try:
                return act(dfd, fd, _read(fd, where))
            finally:
                os.close(fd)
        finally:
            os.close(dfd)
    except OSError as e:
        raise Failure("cannot change %s: %s" % (where, e.strerror or e), e.errno in (errno.EROFS, errno.EACCES, errno.EPERM))


def _peek(where):
    """The bytes of the exclude file, read without a lock and without opening it for writing (a writer renames a whole file into its place), or None when it is
    absent or cannot be read this way: the locked edit then says why."""
    fd = None
    try:
        dfd = _info(where, create=False)
        if dfd is None:
            return None
        try:
            fd = os.open("exclude", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=dfd)
        finally:
            os.close(dfd)
        return _read(fd, where) if stat.S_ISREG(os.fstat(fd).st_mode) else None
    except OSError:
        return None
    finally:
        if fd is not None:
            os.close(fd)


def ignore_case(where):
    """True when git matches the work tree's ignore rules regardless of case (core.ignoreCase)."""
    rc, out, _ = run(where.top, "config", "--type=bool", "--get", "core.ignorecase")
    return rc == 0 and out.strip() == b"true"


def case_check(where, lines):
    """Refuse (Failure) a line that would hide another case variant of its path: with core.ignoreCase true, a name at any level of the
    path that differs from the path's own name by case only."""
    if not lines or not ignore_case(where):
        return
    for line in lines:
        d = where.top
        for part in path_of(line).split("/"):
            try:
                names = os.listdir(d)
            except OSError:
                break
            other = [n for n in names if n != part and n.casefold() == part.casefold()]
            if other:
                raise Failure("core.ignoreCase is true and %s exists beside %s: the line %s would hide it too; nothing was written"
                              % (os.path.join(d, other[0]), part, line))
            d = os.path.join(d, part)


def edit_tx(where, add=(), remove=(), passing=()):
    """Append the lines of add that are missing and drop every line equal to one of remove, in the exclude file of where (a Where), under
    its lock; a line whose path is there in another work tree of the repository is not dropped. The Change; the file is opened for
    writing only when it has to change. `passing`: lines of add for names that live only while the caller runs, done without where the
    file cannot be written; another missing line is named in the Failure."""
    add = [a for a in dict.fromkeys(add) if a not in set(remove)]
    if not add and not remove:
        return Change()
    case_check(where, add)

    def act(dfd, fd, data):
        lines = data.split(b"\n")
        drop = {os.fsencode(r) for r in remove}
        if drop & set(lines):
            others = other_trees(where)
            drop = {d for d in drop if not any(os.path.lexists(os.path.join(t, path_of(os.fsdecode(d)))) for t in others)}
        gone = [os.fsdecode(l) for l in lines if l in drop]
        kept = [l for l in lines if l not in drop]
        have = set(kept)
        new = [a for a in add if os.fsencode(a) not in have]
        if not new and not gone:
            return Change(before=data, after=data)
        text = b"\n".join(kept)
        if new:
            if text and not text.endswith(b"\n"):
                text += b"\n"
            text += b"".join(os.fsencode(a) + b"\n" for a in new)
        _replace(dfd, fd, text)
        return Change(new, list(dict.fromkeys(gone)), data, text)

    seen = _peek(where)
    have = set((seen or b"").split(b"\n"))
    missing = [a for a in add if os.fsencode(a) not in have]
    if seen is not None and not missing and not any(os.fsencode(r) in have for r in remove):
        return Change(before=seen, after=seen)
    try:
        return _locked(where, bool(add), act) or Change()
    except Failure as e:
        lasting = [a for a in missing if a not in set(passing)]
        if e.readonly and lasting:
            raise Failure("%s; it lacks these lines, to be added where it can be written: %s" % (e, ", ".join(lasting)), True)
        if e.readonly and missing and not remove:
            return Change(before=seen, after=seen)
        raise


def edit(where, add=(), remove=()):
    """edit_tx as (added, removed)."""
    c = edit_tx(where, add, remove)
    return c.added, c.removed


def restore(where, change):
    """Undo change, under the lock: the exact bytes from before it when the file still holds what change wrote (True); otherwise, as
    someone else wrote it since, only the lines change added come out (False). An exclude file change made was absent before is left
    empty rather than removed."""
    if not change.added and not change.removed:
        return True

    def act(dfd, fd, data):
        if data == change.after:
            _replace(dfd, fd, change.before or b"")
            return True
        lines = data.split(b"\n")
        others = other_trees(where)
        drop = {os.fsencode(a) for a in change.added if not any(os.path.lexists(os.path.join(t, path_of(a))) for t in others)}
        _replace(dfd, fd, b"\n".join(l for l in lines if l not in drop))
        return False

    done = _locked(where, False, act)
    return True if done is None else done


def lines_of(checkout, rels):
    """(exclude file, [the line of each path]) for paths relative to checkout, or (None, []) when checkout is not in a git work tree. The
    lines are anchored at the top of the work tree, so a path below a subdirectory of it carries that subdirectory."""
    rels = list(rels)
    for r in rels:
        parts_of(r)
    where = locate(checkout)
    if where is None:
        return None, []
    return where, [line_of(where.prefix + r) for r in rels]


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


def remove(checkout, rels, if_gone=False):
    """Drop the lines of rels; with if_gone only of those that are not there in checkout. (exclude file, lines removed); (None, [])
    outside a work tree."""
    rels = list(rels)
    if if_gone:
        rels = [r for r in rels if not os.path.lexists(os.path.join(checkout, r))]
    path, lines = lines_of(checkout, rels)
    if path is None or not lines:
        return path, []
    return path, edit(path, remove=lines)[1]


USAGE = ("usage: checkout_exclude.py line REL... | file CHECKOUT | check|add [--verb VERB] [--project NAME] CHECKOUT REL... | "
         "remove CHECKOUT REL...")


def main(argv):
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    cmd, rest = argv[0], list(argv[1:])
    opts = {"verb": None, "project": None}
    gone_only = False
    if cmd == "remove" and rest[:1] == ["--if-gone"]:
        gone_only, rest = True, rest[1:]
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
            where = locate(rest[0])
            if where is None:
                print("qargi: %s is not in a git work tree" % rest[0], file=sys.stderr)
                return 3
            preflight(where)
            print(where)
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
                remove(co, rels, if_gone=gone_only)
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

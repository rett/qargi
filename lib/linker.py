#!/usr/bin/env python3
"""The link engine: make a path inside a checkout load a resource that qargi keeps under its state directory (dir-symlink, entry-symlinks or copy; see Link).
Every verb is a plan (plan, show_plan, token_of) and an apply that re-plans and refuses what changed; the caller holds the project's lock. A member's run never applies.
Written: the destination and its missing parents, its backup, temporary names beside what is replaced, and the exclude file (lib/checkout_exclude.py). Only a link or copy
that qargi made is ever deleted, and nothing is overwritten.
Apply works through descriptors opened one component at a time, so a directory swapped for a link after the plan cannot redirect it.
Crash safety, dir-symlink: link makes (1) a temporary link, (2) moves the real directory to the backup, (3) renames the link onto the path; unlink (4) moves the link
aside, (5) moves the backup back, (6) removes the link. After a stop between (2) and (3) the backup holds everything and unlink moves it back.
entry-symlinks and copy: a failed step undoes the ones before it (Journal); copy writes the manifest first, so that a stop leaves it naming at least what was made.
Exclude lines are added before the checkout changes and removed only once their path is gone, so a stop never shows a file of qargi's in git status.
Tests only: QARGI_TEST_FAULT=NAME[,NAME] and QARGI_TEST_HOLD=PATH."""
import ctypes
import errno
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import checkout_exclude
import marshal_refs

NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')   # used with fullmatch: a `$` would let a trailing newline through
KIND_RE = re.compile(r'[a-z][a-z0-9-]{0,39}')
BACKUP_SUFFIX = ".qargi-backup"
COPY_SUFFIX = ".qargi-copy.json"      # the manifest of copy mode, beside the destination
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
MODES = ("dir-symlink", "entry-symlinks", "copy")


def clean(s):
    """Names and paths come from the repository and must not move the cursor, recolour or break a line."""
    return CTRL_RE.sub("", s) if isinstance(s, str) else str(s)


def say(text=""):
    print("\n".join(clean(line) for line in text.split("\n")))


def q(s):
    return shlex.quote(clean(s))


def die(msg):
    print("qargi: " + clean(msg), file=sys.stderr)
    sys.exit(1)


def git(base, *args):
    """(exit status, stdout), with no repository override from the environment."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")}
    r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", base] + list(args), capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, env=env)
    return r.returncode, r.stdout


def linked(path, source):
    return os.path.islink(path) and os.path.realpath(path) == os.path.realpath(source)


def refuse_tracked(lk, verb, base, rels):
    """A path is literal, never a pattern. A failure to ask git refuses too."""
    try:
        t = checkout_exclude.tracked(base, [r for r in rels if r])
    except checkout_exclude.Failure as e:
        die("%s; nothing was changed" % e)
    if t:
        checkout_exclude.refuse_tracked(t[0], verb="%s %s" % (lk.words["cli"], verb), project=lk.project)


def resolve_checkout(repo, cwd=None):
    """The top of the work tree of cwd when it belongs to the repository of repo, else repo."""
    cwd = os.path.realpath(cwd or os.getcwd())
    rc, top = git(cwd, "rev-parse", "--show-toplevel")
    if rc != 0 or not top.strip():
        return repo
    rc1, mine = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    rc2, theirs = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if rc1 == 0 and rc2 == 0 and mine.strip() and os.path.realpath(mine.strip()) == os.path.realpath(theirs.strip()):
        return os.path.realpath(top.strip())
    return repo


class Refused(Exception):
    """The checkout is no longer what the plan saw: nothing is changed, or what was is put back first."""


def fault(name):
    """Tests only."""
    if name in os.environ.get("QARGI_TEST_FAULT", "").split(","):
        raise OSError(errno.EIO, "injected fault " + name)


def hold():
    """Tests only: say PATH.reached and wait (30 s at most) for PATH.go, between the plan and the act."""
    path = os.environ.get("QARGI_TEST_HOLD")
    if not path:
        return
    open(path + ".reached", "w").close()
    end = time.time() + 30
    while not os.path.exists(path + ".go") and time.time() < end:
        time.sleep(0.05)


def renameat2(pfd, old, new, flags):
    """None when it is not available here (libc, kernel or file system)."""
    try:
        fn = ctypes.CDLL(None, use_errno=True).renameat2
    except (OSError, AttributeError):
        return None
    if fn(pfd, os.fsencode(old), pfd, os.fsencode(new), flags) == 0:
        return True
    e = ctypes.get_errno()
    if e in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
        return None
    raise OSError(e, os.strerror(e), new)


def rename_new(pfd, old, new):
    """FileExistsError if new exists. RENAME_NOREPLACE (1) where there is one, else a check right before the rename."""
    if renameat2(pfd, old, new, 1):
        return
    try:
        os.lstat(new, dir_fd=pfd)
    except FileNotFoundError:
        os.rename(old, new, src_dir_fd=pfd, dst_dir_fd=pfd)
        return
    raise FileExistsError(errno.EEXIST, "File exists", new)


def open_parent(base, parts, create):
    """Each component is opened relative to the one before without following a link; Refused when one is a link or not a directory."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(base, flags)
    try:
        walked = base
        for part in parts:
            walked = os.path.join(walked, part)
            try:
                nfd = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise Refused("%s does not exist any more" % walked)
                os.mkdir(part, 0o777, dir_fd=fd)
                nfd = os.open(part, flags, dir_fd=fd)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise Refused("%s is a symbolic link or not a directory now (it was neither when the plan was made)" % walked)
                raise
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd


def kind_of(pfd, name):
    """Nothing is followed."""
    try:
        m = os.lstat(name, dir_fd=pfd).st_mode
    except FileNotFoundError:
        return "absent"
    return "link" if stat.S_ISLNK(m) else "dir" if stat.S_ISDIR(m) else "file" if stat.S_ISREG(m) else "other"


def points_to(pfd, name, source):
    try:
        target = os.readlink(name, dir_fd=pfd)
    except OSError:
        return False
    return os.path.realpath(target) == os.path.realpath(source)


def why_of(e):
    if isinstance(e, Refused):
        return str(e)
    if isinstance(e, OSError):
        return "%s%s" % (e.strerror or type(e).__name__, " (%s)" % e.filename if getattr(e, "filename", None) else "")
    return repr(e)


def token_of(facts):
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:12]


class Link:
    """kind, project, checkout, dest (relative to the checkout), source (below the state directory, reached through no link), mode, state, and the words of the messages.
root: scope user, a link outside every checkout; dest is relative to root and git is asked nothing. source_root: what source lies below, when not the state directory."""

    def __init__(self, kind, project, checkout, dest, source, mode, state, words=None, root=None, source_root=None):
        if not isinstance(kind, str) or not KIND_RE.fullmatch(kind):
            die("not a resource kind: %s" % (kind,))
        if not isinstance(project, str) or not NAME_RE.fullmatch(project) or ".." in project:
            die("not a project name: %s" % (project,))
        if mode not in MODES:
            die("not a link mode: %s (one of %s)" % (mode, ", ".join(MODES)))
        parts = dest.split("/") if isinstance(dest, str) else []
        if not parts or any(p in ("", ".", "..") or CTRL_RE.search(p) for p in parts):
            die("not a path inside a checkout: %s" % (dest,))
        self.kind, self.project, self.checkout, self.dest, self.mode = kind, project, checkout, dest, mode
        self.parts = parts
        self.root = os.path.abspath(root) if root else None     # scope user: the directory dest is relative to
        self.user = self.root is not None
        self.source = os.path.abspath(source)
        self.state = os.path.abspath(source_root or state)      # what source must lie below
        singular = kind[:-1] if kind.endswith("s") else kind
        self.words = {"plural": kind, "singular": singular, "dir": "%s directory" % kind, "source": "this project's %s source" % kind,
                      "source_word": "%s source" % kind, "loads": "the project's %s from the source" % kind, "cli": "packs",
                      "unlink": "qargi packs unlink %s" % project, "place": "the checkout"}
        self.words.update(words or {})

    def source_missing(self):
        """For link only. Must not return."""
        die("there is no %s source for %s yet: %s does not exist" % (self.kind, self.project, self.source))

    def inspect_real(self, path):
        """Added to the plan, so that the token covers it."""
        return {"others": sorted(os.listdir(path))}

    def show_real(self, facts):
        w = self.words
        n = len(facts.get("kids", []))
        say("  %s is a real %s%s; nothing in it is tracked by git" % (facts["rel"], "file" if facts["state"] == "file" else "directory",
                                                                   "" if not n else " with %d %s" % (n, w["singular"] if n == 1 else w["plural"])))
        if facts.get("others"):
            say("    entries moved with it: %s" % ", ".join(clean(o) for o in facts["others"]))

    def real_note(self):
        """A line printed after `apply moves the directory ...`, or None."""
        return None

    def locate(self):
        """(checkout realpath, destination path, backup path)"""
        if self.user:
            if not os.path.isabs(self.root) or not os.path.isdir(self.root):
                die("%s is not a directory; refusing" % self.root)
            base = os.path.realpath(self.root)
            cdir = base
            for part in self.parts[:-1]:
                cdir = os.path.join(cdir, part)
                if os.path.islink(cdir):
                    die("%s is a symbolic link; refusing (the link would be created outside the directory it is meant for)" % cdir)
                if os.path.lexists(cdir) and not os.path.isdir(cdir):
                    die("%s exists and is not a directory; refusing" % cdir)
            link = os.path.join(cdir, self.parts[-1])
            return base, link, link + BACKUP_SUFFIX
        co = self.checkout or ""
        if not co:
            die("project %s has no checkout (repo.path is empty): qargi project set %s repo.path DIR" % (self.project, self.project))
        if not os.path.isabs(co) or not os.path.isdir(co):
            die("the checkout %s of project %s is not a directory" % (co, self.project))
        base = os.path.realpath(co)
        rc, top = git(base, "rev-parse", "--show-toplevel")
        if rc != 0 or os.path.realpath(top.strip()) != base:
            die("%s is not the top of a git work tree; refusing" % co)
        cdir = base
        for part in self.parts[:-1]:
            cdir = os.path.join(cdir, part)
            if os.path.islink(cdir):
                die("%s is a symbolic link; refusing (the link would be created outside the checkout's own files)" % cdir)
            if os.path.lexists(cdir) and not os.path.isdir(cdir):
                die("%s exists and is not a directory; refusing" % cdir)
        link = os.path.join(cdir, self.parts[-1])
        return base, link, link + BACKUP_SUFFIX

    def source_ready(self):
        rel = os.path.relpath(self.source, self.state)
        if rel == "." or rel.startswith(".."):
            die("%s is not below the state directory %s; refusing" % (self.source, self.state))
        p = self.state
        for part in rel.split(os.sep):
            p = os.path.join(p, part)
            if os.path.islink(p):
                die("%s is a symbolic link; refusing" % p)
        if self.mode == "dir-symlink":
            if not os.path.isdir(self.source) and not os.path.isfile(self.source):
                self.source_missing()
        elif not os.path.isdir(self.source):
            self.source_missing()


def classify_dir(verb, lk):
    """Refuses what must not be touched."""
    base, link, backup = lk.locate()
    rel = lk.dest
    w = lk.words
    facts = {"verb": verb, "resource": lk.kind, "mode": lk.mode, "project": lk.project, "checkout": base, "link": link, "source": lk.source,
             "backup": backup, "rel": rel, "kids": []}
    present = os.path.lexists(link)
    if verb == "link":
        lk.source_ready()
        want = "dir" if os.path.isdir(lk.source) else "file"
        facts["source_kind"] = want
        if present and os.path.islink(link):
            if linked(link, lk.source):
                facts["state"] = "linked"
                return facts
            die("%s is a symbolic link to %s, not to %s; refusing to replace it" % (link, os.readlink(link), w["source"]))
        if not lk.user:
            refuse_tracked(lk, verb, base, [rel, rel + BACKUP_SUFFIX])
        if os.path.lexists(backup):
            die("%s already exists; %s (qargi never overwrites or deletes a backup)"
                % (backup, "%s moves it back to %s" % (w["unlink"], link) if not present else "move it away first"))
        if not present:
            facts["state"] = "absent"
        elif want == "dir" and os.path.isdir(link):
            facts["state"] = "dir"
            facts.update(lk.inspect_real(link))
        elif want == "file" and os.path.isfile(link):
            facts["state"] = "file"
        else:
            die("%s exists and is not a %s or a symbolic link; refusing" % (link, "directory" if want == "dir" else "file"))
        return facts
    if present and os.path.islink(link):
        if not linked(link, lk.source):
            die("%s is a symbolic link to %s, not to %s; refusing to remove it" % (link, os.readlink(link), w["source"]))
        facts["state"] = "ours"
        facts["restore"] = os.path.lexists(backup)
        if not lk.user:                    # what unlink removes or moves back must not be the repository's own file
            refuse_tracked(lk, verb, base, [rel] + ([rel + BACKUP_SUFFIX] if facts["restore"] else []))
        return facts
    if present:
        die("%s is not a symbolic link (a real %s has taken its place); refusing to touch it" % (link, rel))
    if os.path.lexists(backup):
        if not os.path.islink(backup) and (os.path.isdir(backup) or os.path.isfile(backup)):
            facts["state"] = "backup"     # a link that stopped half way: what it replaced is in the backup
            facts["restore"] = True
            if not lk.user:
                refuse_tracked(lk, verb, base, [rel, rel + BACKUP_SUFFIX])
            return facts
        die("%s exists and is not a directory; refusing to move it to %s" % (backup, link))
    die("%s is not linked to the %s of %s; nothing to unlink" % (link, w["source_word"], lk.project))


def show_dir(facts, lk):
    p, link, source, backup, rel = (clean(facts[k]) for k in ("project", "link", "source", "backup", "rel"))
    w = lk.words
    if facts["verb"] == "link":
        say("link plan for %s: %s %s loads %s" % (p, clean(w["place"]), clean(facts["checkout"]), w["loads"]))
        say("  link:   %s" % link)
        say("  target: %s" % source)
        if facts["state"] == "absent":
            say("  %s does not exist: create %s (if missing) and the symbolic link" % (rel, os.path.dirname(link)))
        else:
            lk.show_real(facts)
            say("  apply moves the %s to %s (nothing is deleted) and creates the link." % ("directory" if facts["state"] == "dir" else "file", backup))
            note = lk.real_note()
            if note:
                say(note)
        say("  undo: %s" % clean(w["unlink"]))
    elif facts["state"] == "backup":
        say("unlink plan for %s: %s is not linked, but the backup %s exists (a link stopped half way, or the link was removed by hand)" % (p, link, backup))
        say("  move %s back to %s; there is no link to remove" % (backup, link))
    else:
        say("unlink plan for %s: remove the symbolic link %s (it points to %s)" % (p, link, source))
        if facts["restore"]:
            say("  and move %s back to %s" % (backup, link))
        else:
            say("  there is no backup, so %s will not exist afterwards" % rel)


def apply_link(facts, lk, pfd):
    """Steps (1) to (3) of the module docstring; a failure undoes what can be undone and exits 1."""
    leaf = lk.parts[-1]
    bname = leaf + BACKUP_SUFFIX
    tmp = ".qargi-link.%d" % os.getpid()
    link, backup, source = facts["link"], facts["backup"], facts["source"]
    w = lk.words
    real = facts["state"] in ("dir", "file")
    made, moved, rolled = False, False, False
    try:
        now = kind_of(pfd, leaf)
        if real:
            if now != facts["state"]:
                raise Refused("%s is no longer a real %s (it is %s)" % (link, "directory" if facts["state"] == "dir" else "file",
                                                                         "absent" if now == "absent" else "a " + now))
            if kind_of(pfd, bname) != "absent":
                raise Refused("%s exists now; qargi never overwrites or deletes a backup" % backup)
            os.symlink(source, tmp, dir_fd=pfd)
            made = True
            fault("after-tmp-link")
            rename_new(pfd, leaf, bname)
            moved = True
            fault("after-backup")
            rename_new(pfd, tmp, leaf)
            made = False
        else:
            if now != "absent":
                raise Refused("%s exists now (it did not when the plan was made)" % link)
            os.symlink(source, leaf, dir_fd=pfd)
    except BaseException as e:
        why = why_of(e)
        stray = ""
        if made:
            try:
                os.unlink(tmp, dir_fd=pfd)
            except OSError:
                stray = " A temporary symbolic link %s remains beside it; it is ours and can be removed." % os.path.join(os.path.dirname(link), tmp)
        if moved:
            try:
                fault("rollback")
                rename_new(pfd, bname, leaf)
                moved, rolled = False, True
            except OSError:
                pass
        if moved:
            die("cannot link %s: %s. The %s was moved and could not be put back: your %s are in %s and %s does not exist. "
                "Recovery: %s (it plans moving the backup back), or mv %s %s.%s Nothing was deleted."
                % (link, why, w["dir"], w["plural"], backup, link, w["unlink"], q(backup), q(link), stray))
        if real:
            die("cannot link %s: %s. The %s was %s; %s" % (link, why, w["dir"], "moved and put back" if rolled else "not moved",
                                                          "nothing was changed." if not stray else stray.strip()))
        die("cannot link %s: %s. No link was made; nothing else was changed (a missing directory above it may have been created, empty).%s" % (link, why, stray))
    say("linked: %s -> %s" % (link, source))
    if real:
        say("backup: %s (the former %s; %s moves it back)" % (backup, facts["rel"], w["unlink"]))


def apply_unlink(facts, lk, pfd):
    """Steps (4) to (6) of the module docstring, or the move of a backup whose link is already gone."""
    leaf = lk.parts[-1]
    bname = leaf + BACKUP_SUFFIX
    aside = ".qargi-unlink.%d" % os.getpid()
    link, backup, source = facts["link"], facts["backup"], facts["source"]
    w = lk.words
    where = os.path.join(os.path.dirname(link), aside)
    phase = "start"          # start: nothing moved; aside: the link is at `aside`; restored: the backup is at the path, `aside` remains
    try:
        now = kind_of(pfd, leaf)
        if facts["state"] == "backup":
            if now != "absent" or kind_of(pfd, bname) not in ("dir", "file"):
                raise Refused("%s or %s is not as the plan saw it" % (link, backup))
            rename_new(pfd, bname, leaf)
            say("unlinked: %s restored from %s (there was no link)" % (link, backup))
            return
        if now != "link" or not points_to(pfd, leaf, source):
            raise Refused("%s is not a symbolic link to %s any more; it is left alone" % (link, w["source"]))
        has_backup = kind_of(pfd, bname) != "absent"
        if has_backup != facts["restore"] or (has_backup and kind_of(pfd, bname) not in ("dir", "file")):
            raise Refused("%s changed since the plan; nothing is moved" % backup)
        if not has_backup:
            os.unlink(leaf, dir_fd=pfd)
            say("unlinked: %s removed" % link)
            return
        rename_new(pfd, leaf, aside)
        phase = "aside"
        if kind_of(pfd, aside) != "link" or not points_to(pfd, aside, source):   # what was moved is not what was checked: put it back
            raise Refused("%s was replaced while it was being moved; it is put back" % link)
        fault("after-aside")
        rename_new(pfd, bname, leaf)
        phase = "restored"
        fault("after-restore")
        os.unlink(aside, dir_fd=pfd)
        say("unlinked: %s restored from %s" % (link, backup))
    except BaseException as e:
        why = why_of(e)
        if phase == "aside":
            try:
                fault("rollback")
                rename_new(pfd, aside, leaf)
                phase = "start"
            except OSError:
                pass
        if phase == "aside":
            die("cannot unlink %s: %s. The link could not be put back: it is at %s and %s does not exist; your %s are in %s. "
                "Recovery: %s (it plans moving the backup back), or mv %s %s, then remove the link %s if you do not want it. "
                "Nothing was deleted." % (link, why, where, link, w["plural"], backup, w["unlink"], q(backup), q(link), q(where)))
        if phase == "restored":
            die("cannot unlink %s: %s. The %s are back at %s (from %s); a temporary symbolic link %s remains beside it; it is ours and can be removed."
                % (link, why, w["plural"], link, backup, where))
        die("cannot unlink %s: %s. %s" % (link, why, "The link is in place and nothing was changed." if facts["state"] != "backup"
                                           else "The backup is where it was and nothing was changed."))


def source_entries(lk):
    """([[name, "dir"|"file"]], [skipped names]): a name that starts with a dot or holds a control character, and any other type, is skipped."""
    out, skipped = [], []
    for n in sorted(os.listdir(lk.source)):
        m = os.lstat(os.path.join(lk.source, n)).st_mode
        if n.startswith(".") or CTRL_RE.search(n) or not (stat.S_ISDIR(m) or stat.S_ISREG(m)):
            skipped.append(n)
        else:
            out.append([n, "dir" if stat.S_ISDIR(m) else "file"])
    return out, skipped


def real_dest(lk, link):
    if os.path.islink(link):
        die("%s is a symbolic link; refusing (mode %s keeps a real directory and puts the entries inside it)" % (link, lk.mode))
    if os.path.lexists(link) and not os.path.isdir(link):
        die("%s exists and is not a directory; refusing" % link)


def open_dest(pfd, leaf, link, create):
    """Refused if create and it exists by now."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    if create:
        try:
            os.mkdir(leaf, 0o777, dir_fd=pfd)
        except FileExistsError:
            raise Refused("%s exists now (it did not when the plan was made)" % link)
    try:
        return os.open(leaf, flags, dir_fd=pfd)
    except FileNotFoundError:
        raise Refused("%s does not exist any more" % link)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Refused("%s is a symbolic link or not a directory now (it was neither when the plan was made)" % link)
        raise


class Journal:
    """What an apply has changed, each with the step that undoes it."""

    def __init__(self):
        self.ops = []

    def add(self, desc, undo):
        self.ops.append((desc, undo))

    def rollback(self):
        """Returns what could not be undone."""
        try:
            fault("rollback")
        except OSError:
            return [d for d, _ in reversed(self.ops)]
        left = []
        for desc, undo in reversed(self.ops):
            try:
                undo()
            except OSError:
                left.append(desc)
        return left


def failed(verb, lk, facts, e, journal):
    why = why_of(e)
    link = facts["link"]
    n = len(journal.ops)
    left = journal.rollback() if n else []
    above = " (a missing directory above it may have been created, empty)" if verb == "link" and facts["state"] == "absent" else ""
    if not n:
        die("cannot %s %s: %s. Nothing was changed%s." % (verb, link, why, above))
    if not left:
        die("cannot %s %s: %s. %d change%s made and put back; nothing was changed%s." % (verb, link, why, n, " was" if n == 1 else "s were", above))
    die("cannot %s %s: %s. %d of %d changes could not be put back: %s. Run the same command again to finish it, or %s undoes what is linked. "
        "Only links qargi made were removed or replaced; nothing else was deleted."
        % (verb, link, why, len(left), n, "; ".join(left), lk.words["unlink"]))


def own_links(lk, link):
    """The links that point into the source are qargi's own."""
    out = {}
    src, real = os.path.normpath(lk.source), os.path.realpath(lk.source)
    for n in sorted(os.listdir(link)):
        p = os.path.join(link, n)
        if not os.path.islink(p):
            continue
        t = os.readlink(p)
        d = os.path.dirname(os.path.normpath(t if os.path.isabs(t) else os.path.join(link, t)))
        if d == src or os.path.realpath(d) == real:
            out[n] = t
    return out


def is_own(lk, link, target):
    src, real = os.path.normpath(lk.source), os.path.realpath(lk.source)
    d = os.path.dirname(os.path.normpath(target if os.path.isabs(target) else os.path.join(link, target)))
    return d == src or os.path.realpath(d) == real


def classify_entries(verb, lk):
    """Refuses what is not qargi's to touch."""
    base, link, _ = lk.locate()
    rel = lk.dest
    w = lk.words
    facts = {"verb": verb, "resource": lk.kind, "mode": lk.mode, "project": lk.project, "checkout": base, "link": link, "source": lk.source,
             "rel": rel, "entries": [], "skipped": []}
    real_dest(lk, link)
    present = os.path.lexists(link)
    own = own_links(lk, link) if present else {}
    if verb == "unlink":
        if not own:
            die("%s has no entry linked to the %s of %s; nothing to unlink" % (link, w["source_word"], lk.project))
        facts["state"] = "ours"
        facts["entries"] = [[n, "remove", own[n]] for n in sorted(own)]
        if not lk.user:                    # each link unlink removes, whatever its name
            refuse_tracked(lk, verb, base, [rel + "/" + n for n in sorted(own)])
        return facts
    lk.source_ready()
    entries, facts["skipped"] = source_entries(lk)
    names = {n for n, _ in entries}
    for n, t in entries:
        p = os.path.join(link, n)
        want = os.path.join(lk.source, n)
        if not os.path.lexists(p):
            facts["entries"].append([n, "new", want])
        elif os.path.islink(p) and n in own:
            facts["entries"].append([n, "same" if os.path.basename(os.path.normpath(own[n])) == n else "relink", own[n]])
        elif os.path.islink(p):
            die("%s is a symbolic link to %s, not into %s; refusing to replace it" % (p, os.readlink(p), w["source"]))
        else:
            die("%s exists and is a real %s that qargi did not make; refusing to replace it (move it away first)" % (p, "directory" if os.path.isdir(p) else "file"))
    for n in sorted(own):
        if n not in names:
            facts["entries"].append([n, "stale", own[n]])
    facts["entries"].sort(key=lambda e: e[0])
    if not lk.user:
        refuse_tracked(lk, verb, base, [rel + "/" + n for n, _, _ in facts["entries"]])
    facts["state"] = "absent" if not present else "dir"
    if all(a == "same" for _, a, _ in facts["entries"]) and (present or not facts["entries"]):
        facts["state"] = "linked"
    return facts


def show_entries(facts, lk):
    p, link, source, rel = (clean(facts[k]) for k in ("project", "link", "source", "rel"))
    w = lk.words
    acts = facts["entries"]
    if facts["verb"] == "link":
        say("link plan for %s: %s %s loads %s, one link per entry" % (p, clean(w["place"]), clean(facts["checkout"]), w["loads"]))
        say("  directory: %s" % link)
        say("  source:    %s" % source)
        if facts["state"] == "absent":
            say("  %s does not exist: create it (with %s if missing) and the links" % (rel, os.path.dirname(link)))
        else:
            say("  %s is a real directory and stays one; only links that point into the source are ever touched" % rel)
        how = {"new": "create", "same": "keep", "relink": "relink", "stale": "remove"}
        why = {"new": "", "same": "  (already linked)", "relink": "  (points elsewhere in the source; now to its own entry)",
               "stale": "  (a link of ours; the source has no entry of that name)"}
        for n, a, t in acts:
            say("    %-8s %s%s" % (how[a], q(n), why[a]))
        for n in facts["skipped"]:
            say("    skipped  %s  (unusual name or not a file or directory)" % q(n))
        say("  entries that are not qargi's are left alone; nothing is moved or deleted except links qargi made.")
        say("  undo: %s" % clean(w["unlink"]))
    else:
        say("unlink plan for %s: remove the %d link%s in %s that point into %s" % (p, len(acts), "" if len(acts) == 1 else "s", link, source))
        for n, a, t in acts:
            say("    remove   %s" % q(n))
        say("  entries that are not qargi's are left alone; the directory stays.")


def exclude_entries(facts):
    """(paths whose lines a link adds, paths whose lines go)"""
    rel = facts["rel"]
    if facts["verb"] != "link":
        return [], [rel + "/" + n for n, _, _ in facts["entries"]]
    return ([rel + "/" + n for n, a, _ in facts["entries"] if a != "stale"],
            [rel + "/" + n for n, a, _ in facts["entries"] if a == "stale"])


def _verify_entries(dfd, facts, lk):
    link = facts["link"]
    for n, a, target in facts["entries"]:
        cur = kind_of(dfd, n)
        p = os.path.join(link, n)
        if a == "new":
            if cur != "absent":
                raise Refused("%s exists now (it did not when the plan was made)" % p)
        else:
            try:
                now = os.readlink(n, dir_fd=dfd) if cur == "link" else None
            except OSError:
                now = None
            if now is None or not is_own(lk, link, now) or (a != "same" and now != target):
                raise Refused("%s is not the link of qargi's that the plan saw" % p)


def _swap_link(dfd, name, target):
    """Replaces a link of ours atomically."""
    tmp = ".qargi-link.%d" % os.getpid()
    os.symlink(target, tmp, dir_fd=dfd)
    try:
        os.rename(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except OSError:
            pass
        raise


def apply_entries(verb, facts, lk, pfd):
    link = facts["link"]
    journal = Journal()
    dfd = None
    try:
        dfd = open_dest(pfd, lk.parts[-1], link, create=verb == "link" and facts["state"] == "absent")
        if verb == "link" and facts["state"] == "absent":
            journal.add("created the directory %s" % q(link), lambda: os.rmdir(lk.parts[-1], dir_fd=pfd))
        _verify_entries(dfd, facts, lk)
        order = {"stale": 0, "remove": 0, "relink": 1, "new": 2}
        todo = sorted((e for e in facts["entries"] if e[1] != "same"), key=lambda e: (order[e[1]], e[0]))
        done = []
        for i, (n, a, target) in enumerate(todo, 1):
            if a in ("stale", "remove"):
                old = os.readlink(n, dir_fd=dfd)
                os.unlink(n, dir_fd=dfd)
                journal.add("removed the link %s (it pointed to %s)" % (q(n), q(old)), lambda n=n, old=old: os.symlink(old, n, dir_fd=dfd))
            elif a == "relink":
                old = os.readlink(n, dir_fd=dfd)
                _swap_link(dfd, n, os.path.join(lk.source, n))
                journal.add("changed the link %s (it pointed to %s)" % (q(n), q(old)), lambda n=n, old=old: _swap_link(dfd, n, old))
            else:
                os.symlink(target, n, dir_fd=dfd)
                journal.add("created the link %s" % q(n), lambda n=n: os.unlink(n, dir_fd=dfd))
            done.append((n, a))
            fault("after-entry-%d" % i)
    except BaseException as e:
        try:
            failed(verb, lk, facts, e, journal)
        finally:
            if dfd is not None:
                os.close(dfd)
    os.close(dfd)
    if verb == "link":
        say("linked: %s: %d entr%s from %s" % (link, len(done), "y" if len(done) == 1 else "ies", facts["source"]))
        for n, a in done:
            say("  %s %s" % ({"new": "created", "relink": "relinked", "stale": "removed"}[a], q(n)))
    else:
        say("unlinked: %d link%s removed from %s" % (len(done), "" if len(done) == 1 else "s", link))


DIRFLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def hash_at(dfd, name):
    """"" when it, or anything in it, is a link or another type or cannot be read. Nothing is followed; of the mode only the executable bit counts."""
    h = hashlib.sha256()

    def add(*rec):
        h.update((json.dumps(rec, ensure_ascii=True) + "\n").encode())

    def file_hash(fd_dir, n):
        f = hashlib.sha256()
        fd = os.open(n, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd_dir)
        try:
            with os.fdopen(fd, "rb", closefd=False) as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    f.update(chunk)
        finally:
            os.close(fd)
        return f.hexdigest()

    def walk(fd, rel):
        names = sorted(os.listdir(fd))
        if not names and rel:
            add("D", rel)
        for n in names:
            r = rel + "/" + n if rel else n
            st = os.lstat(n, dir_fd=fd)
            if stat.S_ISDIR(st.st_mode):
                sub = os.open(n, DIRFLAGS, dir_fd=fd)
                try:
                    walk(sub, r)
                finally:
                    os.close(sub)
            elif stat.S_ISREG(st.st_mode):
                add("F", r, bool(st.st_mode & 0o111), file_hash(fd, n))
            else:
                raise ValueError(r)

    try:
        st = os.lstat(name, dir_fd=dfd)
        if stat.S_ISDIR(st.st_mode):
            add("T", "dir")
            sub = os.open(name, DIRFLAGS, dir_fd=dfd)
            try:
                walk(sub, "")
            finally:
                os.close(sub)
        elif stat.S_ISREG(st.st_mode):
            add("T", "file")
            add("F", "", bool(st.st_mode & 0o111), file_hash(dfd, name))
        else:
            return ""
    except (OSError, ValueError):
        return ""
    return h.hexdigest()[:32]


def copy_entry(sfd, sname, dfd, dname, made=None):
    """dname is made exclusively, and `made` gets True once it is this call's own: only then may a caller remove it. Links and special files are an error."""
    st = os.lstat(sname, dir_fd=sfd)
    if stat.S_ISDIR(st.st_mode):
        os.mkdir(dname, 0o777, dir_fd=dfd)
        if made is not None:
            made.append(True)
        s2 = os.open(sname, DIRFLAGS, dir_fd=sfd)
        try:
            d2 = os.open(dname, DIRFLAGS, dir_fd=dfd)
            try:
                for n in sorted(os.listdir(s2)):
                    copy_entry(s2, n, d2, n)
            finally:
                os.close(d2)
        finally:
            os.close(s2)
    elif stat.S_ISREG(st.st_mode):
        fin = os.open(sname, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=sfd)
        try:
            fout = os.open(dname, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o777 if st.st_mode & 0o111 else 0o666, dir_fd=dfd)
            if made is not None:
                made.append(True)
            try:
                while True:
                    chunk = os.read(fin, 65536)
                    if not chunk:
                        break
                    os.write(fout, chunk)
            finally:
                os.close(fout)
        finally:
            os.close(fin)
    else:
        raise OSError(errno.EINVAL, "neither a regular file nor a directory", sname)


def remove_entry(dfd, name):
    """Only ever called on a copy qargi made and checked."""
    st = os.lstat(name, dir_fd=dfd)
    if stat.S_ISDIR(st.st_mode):
        sub = os.open(name, DIRFLAGS, dir_fd=dfd)
        try:
            for n in os.listdir(sub):
                remove_entry(sub, n)
        finally:
            os.close(sub)
        os.rmdir(name, dir_fd=dfd)
    else:
        os.unlink(name, dir_fd=dfd)


def read_manifest(lk, path):
    """{name: {type, hash}}, or {} when there is none; dies on one that is not ours."""
    if not os.path.lexists(path):
        return {}
    if os.path.islink(path) or not os.path.isfile(path):
        die("%s is not a regular file; refusing" % path)
    try:
        with open(path) as fh:
            m = json.load(fh)
        ents = m["entries"]
        good = (m["schema"] == 1 and isinstance(ents, dict) and all(isinstance(v, dict) and isinstance(v.get("hash"), str) for v in ents.values())
                and all(isinstance(n, str) and n and "/" not in n and n not in (".", "..") for n in ents))
    except (OSError, ValueError, KeyError, TypeError):
        good = False
    if not good:
        die("%s is not a manifest qargi wrote; refusing to use it" % path)
    if m.get("kind") != lk.kind or m.get("source") != lk.source:
        die("%s belongs to another link (%s from %s); refusing to use it" % (path, m.get("kind"), m.get("source")))
    return ents


def manifest_bytes(lk, ents):
    return (json.dumps({"schema": 1, "kind": lk.kind, "source": lk.source, "entries": ents}, indent=1, sort_keys=True) + "\n").encode()


def write_manifest(pfd, name, data):
    """data None removes it; the new one is renamed onto the old."""
    if data is None:
        os.unlink(name, dir_fd=pfd)
        return
    tmp = ".qargi-manifest.%d" % os.getpid()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o666, dir_fd=pfd)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        os.rename(tmp, name, src_dir_fd=pfd, dst_dir_fd=pfd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=pfd)
        except OSError:
            pass
        raise


def read_file_at(pfd, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=pfd)
    except FileNotFoundError:
        return None
    try:
        return os.read(fd, 1 << 24)
    finally:
        os.close(fd)


def classify_copy(verb, lk):
    """Refuses a copy that was modified and an entry that is not qargi's."""
    base, link, _ = lk.locate()
    rel = lk.dest
    w = lk.words
    mpath = link + COPY_SUFFIX
    facts = {"verb": verb, "resource": lk.kind, "mode": lk.mode, "project": lk.project, "checkout": base, "link": link, "source": lk.source,
             "rel": rel, "manifest": mpath, "entries": [], "skipped": []}
    real_dest(lk, link)
    present = os.path.lexists(link)
    recorded = read_manifest(lk, mpath)
    dfd = os.open(link, DIRFLAGS) if present else None
    try:
        def current(n):
            return hash_at(dfd, n) if dfd is not None and os.path.lexists(os.path.join(link, n)) else None

        def modified(n, cur):
            die("%s was changed since qargi copied it (it is not what %s recorded); refusing to touch it: move it away, or copy your change into the source"
                % (os.path.join(link, n), mpath))

        if verb == "unlink":
            if not recorded:
                die("%s has no copy recorded in %s; nothing to unlink" % (link, mpath))
            for n in sorted(recorded):
                cur = current(n)
                if cur is None:
                    facts["entries"].append([n, "forget", "", recorded[n]["hash"]])
                elif cur != recorded[n]["hash"]:
                    modified(n, cur)
                else:
                    facts["entries"].append([n, "remove", "", cur])
            facts["state"] = "ours"
            if not lk.user:                # each copy unlink removes, and the manifest
                refuse_tracked(lk, verb, base, [rel + "/" + n for n, a, _, _ in facts["entries"] if a == "remove"] + [rel + COPY_SUFFIX])
            return facts
        lk.source_ready()
        entries, facts["skipped"] = source_entries(lk)
        names = {n for n, _ in entries}
        sfd = os.open(lk.source, DIRFLAGS)
        try:
            for n, t in entries:
                hs = hash_at(sfd, n)
                if not hs:
                    die("%s holds a symbolic link or another file that is neither a regular file nor a directory; mode copy does not copy those" % os.path.join(lk.source, n))
                cur = current(n)
                if cur is None:
                    facts["entries"].append([n, "new", hs, ""])
                elif n in recorded:
                    if cur != recorded[n]["hash"]:
                        modified(n, cur)
                    facts["entries"].append([n, "same" if cur == hs else "update", hs, cur])
                else:
                    die("%s exists and qargi did not make it; refusing to replace it (move it away first)" % os.path.join(link, n))
        finally:
            os.close(sfd)
        for n in sorted(recorded):
            if n in names:
                continue
            cur = current(n)
            if cur is None:
                facts["entries"].append([n, "forget", "", recorded[n]["hash"]])
            elif cur != recorded[n]["hash"]:
                modified(n, cur)
            else:
                facts["entries"].append([n, "stale", "", cur])
    finally:
        if dfd is not None:
            os.close(dfd)
    facts["entries"].sort(key=lambda e: e[0])
    if not lk.user:
        refuse_tracked(lk, verb, base, [rel + "/" + n for n, a, _, _ in facts["entries"] if a != "forget"] + [rel + COPY_SUFFIX])
    facts["state"] = "absent" if not present else "dir"
    if all(a == "same" for _, a, _, _ in facts["entries"]) and (present or not facts["entries"]):
        facts["state"] = "linked"
    return facts


def show_copy(facts, lk):
    p, link, source, rel = (clean(facts[k]) for k in ("project", "link", "source", "rel"))
    w = lk.words
    acts = facts["entries"]
    if facts["verb"] == "link":
        say("link plan for %s: %s %s loads %s, as copies (this runtime does not follow links)" % (p, clean(w["place"]), clean(facts["checkout"]), w["loads"]))
        say("  directory: %s" % link)
        say("  source:    %s" % source)
        say("  manifest:  %s (what qargi copied, with its content hash)" % clean(facts["manifest"]))
        if facts["state"] == "absent":
            say("  %s does not exist: create it (with %s if missing) and the copies" % (rel, os.path.dirname(link)))
        else:
            say("  %s is a real directory and stays one; only copies qargi made and that are unmodified are ever replaced or removed" % rel)
        how = {"new": "create", "same": "keep", "update": "update", "stale": "remove", "forget": "forget"}
        why = {"new": "", "same": "  (already copied)", "update": "  (the source changed; the copy is unmodified)",
               "stale": "  (a copy of ours, unmodified; the source has no entry of that name)", "forget": "  (recorded, but gone from the directory)"}
        for n, a, _, _ in acts:
            say("    %-8s %s%s" % (how[a], q(n), why[a]))
        for n in facts["skipped"]:
            say("    skipped  %s  (unusual name or not a file or directory)" % q(n))
        say("  entries that are not qargi's are left alone. A copy is replaced or removed only while it is what the manifest recorded.")
        say("  undo: %s" % clean(w["unlink"]))
    else:
        say("unlink plan for %s: remove the %d cop%s qargi made in %s (all unmodified), and the manifest" % (p, len([a for a in acts if a[1] == "remove"]),
                                                                                                           "y" if len([a for a in acts if a[1] == "remove"]) == 1 else "ies", link))
        for n, a, _, _ in acts:
            say("    %-8s %s%s" % ("remove" if a == "remove" else "forget", q(n), "" if a == "remove" else "  (recorded, but gone from the directory)"))
        say("  entries that are not qargi's are left alone; the directory stays.")


def exclude_copy(facts):
    """(paths whose lines a link adds, paths whose lines go)"""
    rel = facts["rel"]
    gone = [rel + "/" + n for n, a, _, _ in facts["entries"] if a in ("stale", "remove", "forget")]
    stay = [rel + "/" + n for n, a, _, _ in facts["entries"] if a in ("new", "update", "same")] if facts["verb"] == "link" else []
    return (stay + [rel + COPY_SUFFIX], gone) if stay else ([], gone + [rel + COPY_SUFFIX])


def apply_copy(verb, facts, lk, pfd):
    link, leaf = facts["link"], lk.parts[-1]
    mname = leaf + COPY_SUFFIX
    journal, asides, dfd, sfd, done = Journal(), [], None, None, []
    recorded = read_manifest(lk, link + COPY_SUFFIX)
    old_bytes = read_file_at(pfd, mname)
    try:
        dfd = open_dest(pfd, leaf, link, create=verb == "link" and facts["state"] == "absent")
        if verb == "link" and facts["state"] == "absent":
            journal.add("created the directory %s" % q(link), lambda: os.rmdir(leaf, dir_fd=pfd))
        if verb == "link":
            sfd = os.open(lk.source, DIRFLAGS)
        # nothing is changed before every entry is as the plan saw it
        for n, a, hs, old in facts["entries"]:
            cur = hash_at(dfd, n) if kind_of(dfd, n) != "absent" else None
            if a == "new":
                if cur is not None:
                    raise Refused("%s exists now (it did not when the plan was made)" % os.path.join(link, n))
            elif a == "forget":
                if cur is not None:
                    raise Refused("%s exists now (it did not when the plan was made)" % os.path.join(link, n))
            elif cur != old:
                raise Refused("%s is not the copy the plan saw" % os.path.join(link, n))
            if a in ("new", "update", "same") and verb == "link" and hash_at(sfd, n) != hs:
                raise Refused("%s changed in the source since the plan was made" % os.path.join(lk.source, n))
        final = {n: v for n, v in recorded.items() if n not in {e[0] for e in facts["entries"] if e[1] in ("stale", "remove", "forget")}}
        for n, a, hs, _ in facts["entries"]:
            if a in ("new", "update", "same"):
                final[n] = {"hash": hs}
        union = dict(recorded)
        union.update({n: {"hash": hs} for n, a, hs, _ in facts["entries"] if a in ("new", "update")})
        if verb == "link" and union != recorded:
            write_manifest(pfd, mname, manifest_bytes(lk, union))
            journal.add("changed the manifest %s" % q(link + COPY_SUFFIX),
                        lambda: write_manifest(pfd, mname, old_bytes) if old_bytes is not None else write_manifest(pfd, mname, None))
        order = {"stale": 0, "remove": 0, "update": 1, "new": 2}
        todo = sorted((e for e in facts["entries"] if e[1] in order), key=lambda e: (order[e[1]], e[0]))
        for i, (n, a, hs, old) in enumerate(todo, 1):
            if a in ("stale", "remove", "update"):
                aside = ".qargi-old.%d.%d" % (os.getpid(), i)
                rename_new(dfd, n, aside)
                asides.append(aside)
                journal.add("moved the copy %s to %s" % (q(n), q(os.path.join(link, aside))),
                            lambda n=n, aside=aside: rename_new(dfd, aside, n))
            if a in ("update", "new"):
                tmp = ".qargi-copy.%d.%d" % (os.getpid(), i)
                made = []
                try:
                    copy_entry(sfd, n, dfd, tmp, made)
                    fault("after-copy")
                    if hash_at(dfd, tmp) != hs:
                        raise OSError(errno.EIO, "the copy of %s is not what was read" % n)
                    rename_new(dfd, tmp, n)
                except BaseException:
                    if made and kind_of(dfd, tmp) != "absent":        # only what this call made; a name that was there is someone else's
                        try:
                            remove_entry(dfd, tmp)
                        except OSError:
                            pass
                    raise
                journal.add("copied %s" % q(n), lambda n=n, hs=hs: remove_entry(dfd, n) if hash_at(dfd, n) == hs else None)
            done.append((n, a))
            fault("after-entry-%d" % i)
        if final:
            write_manifest(pfd, mname, manifest_bytes(lk, final))
        elif kind_of(pfd, mname) != "absent":
            write_manifest(pfd, mname, None)
    except BaseException as e:
        try:
            failed(verb, lk, facts, e, journal)
        finally:
            for fd in (dfd, sfd):
                if fd is not None:
                    os.close(fd)
    leftovers = []
    for aside in asides:
        try:
            remove_entry(dfd, aside)
        except OSError:
            leftovers.append(aside)
    os.close(dfd)
    if sfd is not None:
        os.close(sfd)
    if verb == "link":
        say("linked: %s: %d cop%s from %s" % (link, len(done), "y" if len(done) == 1 else "ies", facts["source"]))
        for n, a in done:
            say("  %s %s" % ({"new": "created", "update": "updated", "stale": "removed"}[a], q(n)))
    else:
        say("unlinked: %d cop%s removed from %s" % (len(done), "y" if len(done) == 1 else "ies", link))
    if leftovers:
        say("note: %s could not be removed; they are qargi's old copies and can be deleted" % ", ".join(q(os.path.join(link, a)) for a in leftovers))


def apply_dir(verb, facts, lk, pfd):
    (apply_link if verb == "link" else apply_unlink)(facts, lk, pfd)


def exclude_dir(facts):
    """(paths whose lines a link adds, paths whose lines go)"""
    rel, bk = facts["rel"], facts["rel"] + BACKUP_SUFFIX
    if facts["verb"] == "link":
        return ([rel, bk] if facts["state"] in ("dir", "file") else [rel]), []
    return [], ([rel, bk] if facts.get("restore") else [rel])


def temp_paths(facts, lk):
    """The temporary names an apply may make, relative to the checkout."""
    rel = facts["rel"]
    up = rel.rsplit("/", 1)[0] + "/" if "/" in rel else ""
    pid = os.getpid()
    if lk.mode == "dir-symlink":
        return [up + ".qargi-link.%d" % pid] if facts["verb"] == "link" else [up + ".qargi-unlink.%d" % pid]
    if lk.mode == "entry-symlinks":
        return [rel + "/.qargi-link.%d" % pid] if facts["verb"] == "link" else []
    n = len(facts["entries"])
    return ([up + ".qargi-manifest.%d" % pid] + [rel + "/.qargi-old.%d.%d" % (pid, i) for i in range(1, n + 1)]
            + [rel + "/.qargi-copy.%d.%d" % (pid, i) for i in range(1, n + 1)])


# mode -> (classify, show, apply, exclude)
MODE_FUNCS = {"dir-symlink": (classify_dir, show_dir, apply_dir, exclude_dir),
              "entry-symlinks": (classify_entries, show_entries, apply_entries, exclude_entries),
              "copy": (classify_copy, show_copy, apply_copy, exclude_copy)}


def _mode(lk):
    if lk.mode not in MODE_FUNCS:
        die("the link mode %s is not supported by this engine yet" % lk.mode)
    return MODE_FUNCS[lk.mode]


def plan(verb, lk):
    """Refuses what must not be touched."""
    facts = _mode(lk)[0](verb, lk)
    if lk.user:
        facts["user"] = True       # no work tree, so no exclude line
    return facts


def touched_paths(facts, lk):
    """(paths the act makes or keeps, paths it removes), whatever their names; none for scope user."""
    if facts.get("user") or lk.user:
        return [], []
    return _mode(lk)[3](facts)


def exclude_paths(facts, lk):
    """touched_paths without a name that has no line: only a stale link of ours can hold a control character."""
    add, gone = touched_paths(facts, lk)
    return [r for r in add if checkout_exclude.has_line(r)], [r for r in gone if checkout_exclude.has_line(r)]


def show_plan(facts, lk):
    _mode(lk)[1](facts, lk)
    add, gone = exclude_paths(facts, lk)
    try:
        path, lines = checkout_exclude.lines_of(facts["checkout"], add + gone)
    except checkout_exclude.Failure as e:
        die("%s; nothing was changed" % e)
    if not path:
        return
    if add:
        say("  exclude: apply adds the line of each path qargi writes here to %s, if it is not there yet (git status does not show them, "
            "unless a .gitignore of the checkout negates the line; with core.ignoreCase true apply refuses while another case variant "
            "exists):" % path)
        for line in lines[:len(add)]:
            say("    " + line)
    if gone:
        say("  exclude: %s takes %s out of %s:" % ("apply" if not add else "and", "these lines" if len(gone) > 1 else "this line", path))
        for line in lines[len(add):]:
            say("    " + line)
    if add or gone:
        say("  exclude: the temporary names apply makes beside them (.qargi-*.PID) have their lines while it runs; they go with the names")


def cmd_plan(verb, lk, tokenfile):
    facts = plan(verb, lk)
    if facts["state"] == "linked":
        say("already linked: %s -> %s" % (clean(facts["link"]), clean(facts["source"])))
        return
    show_plan(facts, lk)
    with open(tokenfile, "w") as fh:
        fh.write(token_of(facts))


def refuse_member_run(verb, lk):
    if marshal_refs.in_member_run():
        die("%s %s is not available in a member run: only the lead's session changes what a checkout loads; nothing was changed" % (lk.words["cli"], verb))


def cmd_apply(verb, lk, token):
    refuse_member_run(verb, lk)
    facts = plan(verb, lk)
    if facts["state"] == "linked" or token_of(facts) != token:
        die("the plan changed since it was approved; nothing was changed")
    apply_planned(verb, lk, facts)


def footprint(pfd, lk):
    """What an apply can change: equal before and after a failed apply means it put everything back. None when it cannot be read (counted as a change)."""
    def entry(fd, n):
        k = kind_of(fd, n)
        return [n, k, os.readlink(n, dir_fd=fd) if k == "link" else "", hash_at(fd, n) if lk.mode == "copy" and fd != pfd and k in ("file", "dir") else ""]
    try:
        out = [entry(pfd, n) for n in sorted(os.listdir(pfd))]
        leaf = lk.parts[-1]
        if lk.mode != "dir-symlink" and kind_of(pfd, leaf) == "dir":
            dfd = os.open(leaf, DIRFLAGS, dir_fd=pfd)
            try:
                out.append([entry(dfd, n) for n in sorted(os.listdir(dfd))])
            finally:
                os.close(dfd)
        out.append(read_file_at(pfd, leaf + COPY_SUFFIX))
        return out
    except OSError:
        return None


def still_ours(facts, lk, rel):
    """True when rel still holds what this link made, so its line must stay. A copy counts as long as anything is there."""
    p = os.path.join(facts["checkout"], rel)
    if lk.mode == "dir-symlink":
        return linked(p, lk.source) if rel == facts["rel"] else os.path.lexists(p)
    if lk.mode == "entry-symlinks":
        return os.path.islink(p) and is_own(lk, facts["link"], os.readlink(p))
    return os.path.lexists(p)


def finish(facts, lk, where, change, tlines, glines, done):
    """Take out the lines whose paths are gone, only after the act. A temporary name that a stop left keeps its line until it is removed."""
    gone = [line for line, rel in glines.items() if done or not still_ours(facts, lk, rel)]
    gone += [line for line in change.added if line in tlines and not os.path.lexists(os.path.join(facts["checkout"], tlines[line]))]
    if not gone:
        return []
    try:
        return checkout_exclude.edit_tx(where, remove=gone).removed
    except checkout_exclude.Failure as e:
        print("qargi: note: the lines %s stay in %s (%s)" % (", ".join(gone), where, e), file=sys.stderr)
        return []


def apply_planned(verb, lk, facts):
    """The caller has checked the token of facts. Lines are added before the act and removed after it; a failed act that left the checkout as it was restores the exact bytes
of the exclude file, one that changed it keeps the lines of what is still there."""
    hold()
    try:
        pfd = open_parent(facts["checkout"], lk.parts[:-1], create=verb == "link" and facts["state"] == "absent")
    except Refused as e:
        die("%s; nothing was changed" % e)
    every = sum(touched_paths(facts, lk), [])
    add, gone = exclude_paths(facts, lk)
    # only names that are free now: one that is there already is someone else's, and its line is not qargi's to add
    temps = [t for t in temp_paths(facts, lk) if checkout_exclude.has_line(t) and not os.path.lexists(os.path.join(facts["checkout"], t))] \
        if add or gone else []
    where, change, tlines, glines = None, checkout_exclude.Change(), {}, {}
    try:
        if every:
            try:                            # again, just before the first change
                checkout_exclude.check(facts["checkout"], every, verb="%s %s" % (lk.words["cli"], verb), project=lk.project)
                where, lines = checkout_exclude.lines_of(facts["checkout"], add + temps + gone)
                if where:
                    k = len(add) + len(temps)
                    tlines, glines = dict(zip(lines[len(add):k], temps)), dict(zip(lines[k:], gone))
                    change = checkout_exclude.edit_tx(where, add=lines[:k], passing=lines[len(add):k])
            except checkout_exclude.Failure as e:
                die("%s; nothing was changed" % e)
        before = footprint(pfd, lk) if where else None
        try:
            _mode(lk)[2](verb, facts, lk, pfd)
        except BaseException:
            if before is not None and footprint(pfd, lk) == before:
                try:
                    checkout_exclude.restore(where, change)
                except checkout_exclude.Failure as e:
                    print("qargi: note: the exclude file %s was not put back as it was (%s): lines added %s" % (
                        where, e, ", ".join(change.added) or "none"), file=sys.stderr)
            elif where:
                finish(facts, lk, where, change, tlines, glines, done=False)
            raise
        removed = finish(facts, lk, where, change, tlines, glines, done=True) if where else []
    finally:
        os.close(pfd)
    added = [a for a in change.added if a not in tlines]
    removed = [r for r in removed if r not in tlines]
    if added:
        say("excluded: %d line%s added to %s" % (len(added), "" if len(added) == 1 else "s", where))
    if removed:
        say("excluded: %d line%s taken out of %s" % (len(removed), "" if len(removed) == 1 else "s", where))

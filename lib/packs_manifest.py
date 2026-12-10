#!/usr/bin/env python3
"""`qargi packs manifest`: the pack manifest, one record for each pack of the library (or for each pack a role gets), read only.

  packs_manifest.py PACKS [--json] [--scope PROJECT ROLE --conf CONF]
      without --scope every pack of the library; with it the packs the role gets: those linked at a scope that reaches it (PACKS/links.json),
      less its packs_off (CONF/projects/PROJECT.json), less what the compatibility filter of lib/packs_check.py skips, decided from the records
      read here (role_packs, usable): no record is opened by its path, so a pipe at a record's name blocks nothing

For each pack: its name and kind, its compatible_providers, the content hash that approval stores (16 hex digits, lib/packs_check.py), the full
SHA-256 of its files (content_sha256, below), its files, its origin, and its approval as `check` reports it. The document is of the kind
qargi-pack-manifest (lib/kinds/qargi-pack-manifest.json), checked against its registry file before it is printed.

The pack is read once, through descriptors: the library's directory is opened, then `skills` or `tools` from it, the pack from that, and
every directory and file below it from the directory above it, each without following a link (O_NOFOLLOW); nothing is opened again by its
path. That one collection gives the files, their SHA-256 and exec bits, content_sha256 and the content hash that approval stores (the hash
of lib/packs_check.py, computed here from the same bytes and modes, never by a second walk). Every file is read through a descriptor that is
still the entry the listing judged (device and inode), and its fstat before and after the read must agree (inode, mode, links, size, times),
as must the fstat of each directory before and after its walk and the record's: an entry that changed while it was read is refused
(`changed`), and the approval is then `unverified`. A symbolic link is listed as a refused entry and never read, nor is anything it points to;
a special file (a pipe, a socket, a device) is refused and never opened for reading, so a pipe cannot block the verb. A name that is not
valid UTF-8 or holds a control character is refused too (its path is written out with the bytes escaped), as is a directory deeper than
MAX_DEPTH (31, so that no path has more than 32 parts): neither is read, so the content hash, which would need them, is not computed (null, approval `unverified`). The pack is not
modified, no lock is taken, nothing is written, and nothing is printed of a file but its path, its size and its SHA-256: no file content, no
credential, no path outside the library.

content_sha256 is the SHA-256 (64 hex digits) of the text that holds one line for each regular file that was read, sorted by the bytes of its
path, `<exec bit> <sha256 of the file> <path>` and a newline: the exec bit is 1 when the file's mode has an execute bit (user, group or other),
else 0; the path is relative to the pack's directory with `/` between its parts; the top-level .pack.json (the record, which holds the approval)
is left out, as it is in the content hash. For a tool pack the one file is its JSON file, its path the name of that file. A refused entry is
no line of the text; a pack with one is not described whole by its hash, and every reader looks at `refused` before it trusts it.

content_sha256 is superseded by manifest_sha256 and stays as it is for one release. manifest_sha256 is the hash of the shared rule that
manifest_rule names, skill-manifest/1: the SHA-256 of the text with one line `path TAB sha256 TAB exec LF` for each file, sorted by the bytes of
its path, exec being 1 when the OWNER's execute bit of the file's mode (as the descriptor gives it) is set and 0 when it is not (the owner_exec
of a file row; `exec` stays the any-bit that content_sha256 uses). A path is printable ASCII (0x20-0x7e) without a double quote, backslash, `<`,
`>` or `&`, relative, with no empty, `.` or `..` part, and no two paths differ only by ASCII case. A directory name counts too: no two names (a path or a directory above it)
differ only by ASCII case, and none is both a file and a directory (file-dir-conflict); a path has at most 32 parts (too-deep). A file that breaks it is refused as
non-ascii, bad-char, bad-path, case-collision (every file under a colliding name), file-dir-conflict or too-deep, though it was read, keeps its SHA-256 and still has its line in
content_sha256. A pack with no file is refused as empty-pack. A pack with any refused entry, of any reason, has manifest_sha256 null.

Exit status: 0 with the document or the text, 2 for a wrong call, 1 when what the document needs cannot be read (Failure) or standard output
cannot take the text, 70 for a document that breaks its registry file."""
import errno
import hashlib
import json
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import packs_check as C  # noqa: E402
import packs_compat  # noqa: E402
import packs_origin as PO  # noqa: E402

KIND = "qargi-pack-manifest"
SCHEMA = 1
MANIFEST_RULE = "skill-manifest/1"
FORBIDDEN = frozenset('"\\<>&')      # printable ASCII a path of skill-manifest/1 may not hold
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\Z")
MAX_PARTS = 32                       # the most parts (names between slashes) a path of skill-manifest/1 has: a file at the 33rd is refused
MAX_DEPTH = MAX_PARTS - 1            # directories below the pack's own that are entered (a file in one is at most MAX_PARTS parts); deeper is refused, not followed
CHUNK = 1 << 20
RECORD_MAX = 16 << 20                # a record is read whole (the approval hash covers what it declares); a larger one is refused
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
ORIGIN_TYPE = re.compile(r"[a-z][a-z0-9-]{0,39}")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+:/-]{0,199}")


def shown(rel):
    """The path as the document carries it: valid UTF-8 as it is, other bytes and control characters written as \\xNN."""
    text = os.fsencode(rel).decode("utf-8", "backslashreplace")
    return CONTROL.sub(lambda m: "\\x%02x" % ord(m.group()), text)


def safe_name(name):
    try:
        os.fsencode(name).decode("utf-8")
    except UnicodeDecodeError:
        return False
    return not CONTROL.search(name)


def entry(path, sha=None, exec_bit=False, size=None, refused=None, owner_exec=False):
    return {"path": path, "sha256": sha, "exec": exec_bit, "owner_exec": owner_exec, "size": size, "refused": refused}


class Item:
    """One entry of a pack's collection: what the files list shows, and what the content hash needs (its kind, links, link target, entries)."""
    __slots__ = ("rel", "kind", "nlink", "sha", "exec_bit", "size", "refused", "target", "kids", "listed", "owner_exec")

    def __init__(self, rel, kind=b"U", nlink=1, sha=None, exec_bit=False, size=None, refused=None, target=b"", kids=None, listed=True,
                 owner_exec=False):
        self.rel, self.kind, self.nlink, self.sha, self.exec_bit, self.size = rel, kind, nlink, sha, exec_bit, size
        self.refused, self.target, self.kids, self.listed, self.owner_exec = refused, target, kids, listed, owner_exec

    def blocks_hash(self):
        """True when the content hash needs what this entry did not give: its bytes (a file not read), its name (an unsafe one) or what is below it.
        A link, a special file and an empty directory give all it needs (their kind, links, name and a link's target), though they are refused."""
        return self.refused not in (None, "symlink", "not-regular", "empty-dir")

    def row(self):
        return entry(shown(self.rel), self.sha, self.exec_bit, self.size, self.refused, self.owner_exec)


def ident(st):
    """What must not change while an entry is read: the file it is, its type and mode, its links, its size and its times."""
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def same_file(a, b):
    return (a.st_dev, a.st_ino, stat.S_IFMT(a.st_mode)) == (b.st_dev, b.st_ino, stat.S_IFMT(b.st_mode))


def read_at(dir_fd, name, lst, limit=None, one_link=False):
    """Read the regular file NAME below DIR_FD, which lstat saw as LST: (why it is refused or None, its fstat, sha256 hex, size, its bytes when a
    LIMIT is given). The descriptor must still be the entry LST judged, and its fstat after the read must be the one before it. ONE_LINK (a file
    of a pack, or its record): a file with another name too is refused as hard-link and not read, since it can be changed through that name."""
    try:
        fd = os.open(name, FILE_FLAGS, dir_fd=dir_fd)
    except OSError as e:
        return ("changed" if e.errno in (errno.ELOOP, errno.ENOENT, errno.ENXIO) else "unreadable"), None, None, None, None
    try:
        st = os.fstat(fd)
        if not same_file(st, lst):
            return "changed", st, None, None, None
        if not stat.S_ISREG(st.st_mode):
            return "not-regular", st, None, None, None
        if one_link and st.st_nlink != 1:
            return "hard-link", st, None, None, None
        h, n, kept = hashlib.sha256(), 0, ([] if limit is not None else None)
        while True:
            try:
                chunk = os.read(fd, CHUNK)
            except OSError:
                return "unreadable", st, None, None, None
            if not chunk:
                break
            h.update(chunk)
            n += len(chunk)
            if kept is not None:
                if n > limit:
                    return "unreadable", st, None, None, None
                kept.append(chunk)
        if ident(os.fstat(fd)) != ident(st) or n != st.st_size:
            return "changed", st, None, None, None
        return None, st, h.hexdigest(), n, (b"".join(kept) if kept is not None else None)
    finally:
        os.close(fd)


def walk_dir(dfd, prefix, depth, items):
    """Every entry below the open directory DFD into ITEMS, each one by lstat first: a link and a special file are refused, a directory is entered.
    Returns the number of names the directory holds (None when it cannot be listed); a directory whose fstat changed during its walk adds a
    `changed` entry."""
    before = os.fstat(dfd)
    try:
        names = sorted(os.listdir(dfd))
    except OSError:
        items.append(Item(prefix.rstrip("/") or ".", b"d", refused="unreadable"))
        return None
    for name in names:
        rel = prefix + name
        if not prefix and name == ".pack.json":
            continue                 # the record: it holds the approval and is no file of the pack's content (Record reads it)
        if not safe_name(name):
            items.append(Item(rel, refused="unsafe-name"))
            continue
        try:
            st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
        except OSError:
            items.append(Item(rel, refused="unreadable"))
            continue
        kind = C.kind_char(st.st_mode)
        if stat.S_ISLNK(st.st_mode):
            try:
                target = os.readlink(os.fsencode(name), dir_fd=dfd)
            except OSError:
                items.append(Item(rel, kind, st.st_nlink, refused="unreadable"))
                continue
            items.append(Item(rel, kind, st.st_nlink, refused="symlink", target=target))
        elif stat.S_ISDIR(st.st_mode):
            if depth >= MAX_DEPTH:
                items.append(Item(rel, kind, st.st_nlink, refused="too-deep"))
                continue
            try:
                sub = os.open(name, DIR_FLAGS, dir_fd=dfd)
            except OSError:
                items.append(Item(rel, kind, st.st_nlink, refused="unreadable"))
                continue
            try:
                if not same_file(os.fstat(sub), st):
                    items.append(Item(rel, kind, st.st_nlink, refused="changed"))
                    continue
                d = Item(rel, kind, st.st_nlink, listed=False)
                items.append(d)
                d.kids = walk_dir(sub, rel + "/", depth + 1, items)
                if d.kids == 0:              # listed, as the content hash covers it, and refused: qargi takes in no pack with one
                    d.listed, d.refused = True, "empty-dir"
            finally:
                os.close(sub)
        elif stat.S_ISREG(st.st_mode):
            why, fst, sha, size, _ = read_at(dfd, name, st, one_link=True)
            items.append(Item(rel, kind, st.st_nlink, refused=why) if why else
                         Item(rel, kind, fst.st_nlink, sha, bool(fst.st_mode & 0o111), size, owner_exec=bool(fst.st_mode & stat.S_IXUSR)))
        else:
            items.append(Item(rel, kind, st.st_nlink, refused="not-regular"))
    if ident(os.fstat(dfd)) != ident(before):
        items.append(Item(prefix.rstrip("/") or ".", b"d", refused="changed"))
    return len(names)


class Record:
    """The pack's record (.pack.json), read once through the descriptor of the directory that holds it. data is what packs_check._record gives
    for it (MISSING when there is none, BAD when it is no clean JSON document); refused says why it was not read when it is there but no plain
    file, could not be read, or changed."""

    def __init__(self, dir_fd, name, label):
        self.dir_fd, self.name, self.label = dir_fd, name, label
        self.data, self.raw, self.refused, self.lst = C.MISSING, b"", None, None
        try:
            lst = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        except OSError:
            self.refused = "unreadable"
            return
        if stat.S_ISLNK(lst.st_mode):
            self.refused = "symlink"
            return
        if not stat.S_ISREG(lst.st_mode):
            self.refused = "not-regular"
            return
        why, fst, _, _, raw = read_at(dir_fd, name, lst, RECORD_MAX, one_link=True)
        if why:
            self.refused = why
            return
        self.lst, self.raw = fst, raw
        try:
            self.data = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            self.data = C.BAD

    def check_unchanged(self):
        """Refuse the record as `changed` when it is no longer the one read (asked after the pack's walk, so the approval binds the collection it
        was read with)."""
        if self.refused:
            return
        try:
            now = os.stat(self.name, dir_fd=self.dir_fd, follow_symlinks=False)
        except FileNotFoundError:
            now = None
        except OSError:
            self.refused = "unreadable"
            return
        if (now is None) != (self.lst is None) or (now is not None and ident(now) != ident(self.lst)):
            self.refused = "changed"

    def ask(self, args):
        """jq on the record's text, for the values the plain code of packs_check does not read."""
        return C.jq(args, text=self.raw.decode("utf-8", "surrogateescape"))

    def row(self):
        return entry(self.label, refused=self.refused)


def approval_hash(kind, items, rec):
    """The content hash of lib/packs_check.py (content_hash) of the collection ITEMS with the record REC, computed from what was read; None when the
    collection does not hold what the hash needs (a file not read, an unsafe name, an entry below the depth limit, an entry or a record that
    changed or could not be read)."""
    if rec.refused or any(it.blocks_hash() for it in items):
        return None
    regs = [it for it in items if it.kind == b"f" and it.refused is None]
    if kind == "skill":
        by_name = {b"./" + os.fsencode(it.rel): it.sha for it in regs}
        lines = []
        for name in sorted(by_name, key=C.coll):
            esc, name_shown = C.sha256sum_name(name)
            lines.append((b"\\" if esc else b"") + by_name[name].encode() + b"  " + name_shown + b"\n")
        if not lines:                      # sha256sum of nothing read its empty standard input
            lines.append(hashlib.sha256(b"").hexdigest().encode() + b"  -\n")
        h = hashlib.sha256(b"".join(lines)).hexdigest()[:16]
        odd = [it.kind + b" " + str(it.nlink).encode() + b" " + os.fsencode(it.rel) + b" -> " + it.target for it in items
               if it.kind not in (b"f", b"d") or (it.kind == b"d" and it.kids == 0) or (it.kind == b"f" and it.nlink > 1)]
        x = b"".join(o + b"\n" for o in sorted(odd)).rstrip(b"\n")
        if x:
            h = hashlib.sha256(h.encode() + b"\nnon-regular entries\n" + x + b"\n").hexdigest()[:16]
        execs = [C.to_s(r) for r in sorted(os.fsencode(it.rel) for it in regs if it.exec_bit)]
    else:
        h, execs = regs[0].sha[:16], []
    c = C.compat_from(rec.data, rec.ask)
    if c:
        h = hashlib.sha256(("%s\ncompatible_providers=%s\n" % (h, c)).encode("utf-8", "surrogateescape")).hexdigest()[:16]
    t = C.tool_list_from(rec.data, rec.ask) if kind == "tool" else ""
    if t:
        h = hashlib.sha256(("%s\ntool_list=%s\n" % (h, t)).encode("utf-8", "surrogateescape")).hexdigest()[:16]
    if isinstance(rec.data, dict) and "exec" in rec.data:   # the record binds the exec bits: the hash covers the list, an empty one too
        h = hashlib.sha256(("%s\nexec=%s\n" % (h, json.dumps(execs, separators=(",", ":")))).encode("utf-8")).hexdigest()[:16]
    return h


def collect(kind, kind_fd, name):
    """(items, record, whether the pack's own path is refused) of the pack NAME below the open directory KIND_FD (skills or tools), read once;
    None when there is no such entry."""
    base = name if kind == "skill" else name + ".json"
    root = "." if kind == "skill" else base
    try:
        st = os.stat(base, dir_fd=kind_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError:
        return [Item(root, refused="unreadable")], None, True
    if not (stat.S_ISDIR if kind == "skill" else stat.S_ISREG)(st.st_mode):
        return [Item(root, refused="symlink" if stat.S_ISLNK(st.st_mode) else "not-regular")], None, True
    if kind == "tool":
        rec = Record(kind_fd, name + ".pack.json", name + ".pack.json")
        why, fst, sha, size, _ = read_at(kind_fd, base, st, one_link=True)
        items = [Item(base, b"f", st.st_nlink, refused=why) if why else
                 Item(base, b"f", fst.st_nlink, sha, bool(fst.st_mode & 0o111), size, owner_exec=bool(fst.st_mode & stat.S_IXUSR))]
        rec.check_unchanged()
        return items, rec, False
    try:
        dfd = os.open(base, DIR_FLAGS, dir_fd=kind_fd)
    except OSError:
        return [Item(root, refused="unreadable")], None, True
    try:
        if not same_file(os.fstat(dfd), st):
            return [Item(root, refused="changed")], None, True
        rec = Record(dfd, ".pack.json", ".pack.json")
        items = []
        walk_dir(dfd, "", 0, items)
        rec.check_unchanged()
        return items, rec, False
    finally:
        os.close(dfd)


def content_sha256(files):
    lines = b"".join(("%d %s %s\n" % (1 if f["exec"] else 0, f["sha256"], f["path"])).encode("utf-8")
                     for f in files if f["refused"] is None)
    return hashlib.sha256(lines).hexdigest()


def path_problem(path):
    """Why PATH (a file's path, as the document carries it) breaks the path rule of skill-manifest/1, or None: only printable ASCII 0x20-0x7e
    (non-ascii), none of FORBIDDEN (bad-char), and relative with `/` between its parts and no empty, `.` or `..` part, so that nothing a path
    normalisation would change is left (bad-path), and at most MAX_PARTS parts (too-deep). A control character is `unsafe-name`, found where the directory is listed."""
    if not all(0x20 <= ord(c) <= 0x7e for c in path):
        return "non-ascii"
    if any(c in FORBIDDEN for c in path):
        return "bad-char"
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "bad-path"
    return "too-deep" if len(parts) > MAX_PARTS else None


def ascii_fold(path):
    return path.translate({c: c + 32 for c in range(ord("A"), ord("Z") + 1)})


def names_of(path):
    """The path and each directory name above it (its prefixes): `a/b/c` is a/b/c, a/b and a."""
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]


def apply_manifest_rule(files):
    """Mark in FILES (rows, in place) the files that were read but break the rule of skill-manifest/1: path_problem; a name that is a file and a
    directory (file-dir-conflict: `a` and `a/b`, every file concerned); and names, a file's path or a directory name above it, that differ only by
    ASCII case (case-collision, every file under any of them: `Docs/a` with `docs/b`, the file `A` with `a/x`; none is the one to keep). A pack with
    no entry at all is refused as empty-pack. The row keeps what was read (SHA-256, exec bits, size); only `refused` says why the manifest does not
    take it. Returns the skill-manifest/1 hash: None when any entry is refused, for any reason, else the SHA-256 of the lines
    `path TAB sha256 TAB exec LF`, sorted by the bytes of the path, exec being 1 when the owner's execute bit is set and 0 when it is not."""
    for f in files:
        if f["refused"] is None:
            f["refused"] = path_problem(f["path"])
    live = [f for f in files if f["refused"] is None]
    dirs = {n for f in live for n in names_of(f["path"])[:-1]}
    both = {f["path"] for f in live} & dirs
    for f in live:
        if any(n in both for n in names_of(f["path"])):
            f["refused"] = "file-dir-conflict"
    live = [f for f in live if f["refused"] is None]
    groups = {}
    for f in live:
        for n in names_of(f["path"]):
            groups.setdefault(ascii_fold(n), set()).add(n)
    clash = {n for g in groups.values() if len(g) > 1 for n in g}
    for f in live:
        if any(n in clash for n in names_of(f["path"])):
            f["refused"] = "case-collision"
    if not files:
        files.append(entry(".", refused="empty-pack"))
    if any(f["refused"] for f in files):
        return None
    lines = b"".join(("%s\t%s\t%d\n" % (f["path"], f["sha256"], 1 if f["owner_exec"] else 0)).encode("ascii")
                     for f in sorted(files, key=lambda e: e["path"].encode("ascii")))
    return hashlib.sha256(lines).hexdigest()


def checked(check, v):
    """V when the validator of lib/packs_origin.py CHECK takes it as it is (an import refuses anything else), else None."""
    try:
        got = check(v, "manifest")
    except PO.Refused:
        return None
    return v if (got.url if check is PO.check_url else got) == v else None


def token(v):
    """V when it is a plain token (an id or a version), else None."""
    return v if isinstance(v, str) and TOKEN.fullmatch(v) else None


def origin_of(rec):
    """The origin the record names, or None when it names none. Only the fields of its type are given, and only values that the validators
    of an import (lib/packs_origin.py) take: an https URL with no user, password, query or fragment, a strict ref, a 40-hex commit, a
    relative path in the source; an id or a version is a plain token. Anything else is null, so no credential, no absolute local path (the
    `source` of a dir origin is never given) and no line break reaches the document. A type that is no word is `unknown`."""
    d = rec.data
    if not (isinstance(d, dict) and "origin" in d):
        return None
    o = d["origin"]
    res = {"type": "unknown", "url": None, "ref": None, "commit": None, "path": None, "id": None, "version": None, "restored": False}
    if not (isinstance(o, dict) and isinstance(o.get("type"), str) and ORIGIN_TYPE.fullmatch(o["type"])):
        return res
    t, res["type"], res["restored"] = o["type"], o["type"], o.get("restored") is True
    if t == "git":
        res.update(url=checked(PO.check_url, o.get("url")), ref=checked(PO.check_ref, o.get("ref")),
                   commit=checked(PO.check_commit, o.get("commit")), path=checked(PO.check_path, o.get("path")) or None)
    elif t == "registry":
        res.update(url=checked(PO.check_url, o.get("remote_url")), id=token(o.get("id")), version=token(o.get("version")))
    elif t == "dir":
        res["path"] = checked(PO.check_path, o.get("path")) or None
    elif t == "baseline":
        res["version"] = token(o.get("version"))
    return res


def compat_of(rec):
    """The record's compatible_providers when packs_compat takes it as a declaration (runtime or family names, or any), else None."""
    try:
        v = json.loads(C.compat_from(rec.data, rec.ask) or "null")
    except (ValueError, RecursionError):
        return None
    return v if packs_compat.problem(v) is None else None


def pack_of(kind_fd, kind, name):
    """The row of the pack, or None when the library holds no such pack. Everything in it comes from one collection (collect)."""
    got = collect(kind, kind_fd, name) if kind_fd is not None else None
    if got is None:
        return None
    items, rec, root_refused = got
    files = [it.row() for it in items if it.listed]
    if rec is not None and rec.refused:
        files.append(rec.row())
    files.sort(key=lambda e: e["path"].encode("utf-8"))
    content = content_sha256(files)        # before the manifest rule: it is what it was, a line for each file that was read
    manifest = apply_manifest_rule(files)
    record_ok = rec is not None and not rec.refused
    have = None if root_refused or rec is None else approval_hash(kind, items, rec)
    want = C.approved_from(rec.data, rec.ask) if record_ok else ""
    if not record_ok:
        approval = "unverified"          # the pack's own path or its record is there but was not read: whether it is approved is not known
    elif not want:
        approval = "unapproved"
    else:
        approval = "unverified" if have is None else "approved" if want == have else "drift"
    return {"name": name, "pack_kind": kind, "compatible_providers": compat_of(rec) if record_ok else None, "content_hash": have,
            "content_sha256": content, "manifest_sha256": manifest, "manifest_rule": MANIFEST_RULE, "files": files,
            "origin": origin_of(rec) if record_ok else None, "approval": approval,
            "drift": approval == "drift", "exec_bound": record_ok and isinstance(rec.data, dict) and "exec" in rec.data}


class Failure(Exception):
    """What the manifest cannot be made without: the verb fails (exit 1) with this sentence, and prints no document."""


class Library:
    """The library's directory, opened once as the configuration names it (the trusted anchor), and its skills and tools directories opened from
    it without following a link. A part that is not there is None: an empty library is one whose parts are missing or empty, nothing else.
    A part that is there but cannot be opened or listed (no permission, a link, no directory) is a Failure, never an empty list."""

    def __init__(self, packs):
        self.fds = {"skill": None, "tool": None}
        self.root = None
        try:
            self.root = os.open(packs, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        except FileNotFoundError:
            return
        except OSError as e:
            raise Failure("the pack library cannot be read (%s)" % e.strerror) from None
        for kind, sub in (("skill", "skills"), ("tool", "tools")):
            try:
                self.fds[kind] = os.open(sub, DIR_FLAGS, dir_fd=self.root)
            except FileNotFoundError:
                pass
            except OSError as e:
                why = "it is a link, which is not followed" if e.errno == errno.ELOOP else e.strerror
                raise Failure("the %s directory of the pack library cannot be read (%s)" % (sub, why)) from None

    def names(self):
        """[(kind, name)] of the library, skills then tools, each in the order of their names."""
        res = []
        for kind in ("skill", "tool"):
            if self.fds[kind] is None:
                continue
            try:
                names = os.listdir(self.fds[kind])
            except OSError as e:
                raise Failure("the %ss directory of the pack library cannot be listed (%s)" % (kind, e.strerror)) from None
            for n in sorted(names):
                n = n[:-5] if kind == "tool" and n.endswith(".json") and not n.endswith(".pack.json") else (None if kind == "tool" else n)
                if n is not None and SLUG.match(n):
                    res.append((kind, n))
        return res


def read_json_at(dir_fd, name, what):
    """The JSON document NAME below DIR_FD, read once through a descriptor without following a link or blocking; None when there is none. Failure
    when it is no plain file, cannot be read, changed while it was read or is no JSON document."""
    try:
        lst = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Failure("%s cannot be read (%s)" % (what, e.strerror))
    if not stat.S_ISREG(lst.st_mode):
        raise Failure("%s is no plain file" % what)
    why, _, _, _, raw = read_at(dir_fd, name, lst, RECORD_MAX)
    if why:
        raise Failure("%s cannot be read (%s)" % (what, why))
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise Failure("%s is no JSON document" % what) from None


def project_answers(conf, project):
    """The project's stored answers (CONF/projects/PROJECT.json), read through a descriptor; None when there are none."""
    try:
        fd = os.open(os.path.join(conf, "projects"), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Failure("the projects' answers cannot be read (%s)" % e.strerror)
    try:
        d = read_json_at(fd, project + ".json", "the answers of project %s" % project)
    finally:
        os.close(fd)
    if d is not None and not isinstance(d, dict):
        raise Failure("the answers of project %s are no JSON object" % project)
    return d


def role_packs(lib, answers, project, role):
    """[(kind, name)] of the packs the role gets: what `effective` of lib/packs.sh prints (every pack linked at a scope that reaches the role, less
    the role's packs_off), read from links.json through the library's descriptor. A link whose pack is no KIND:NAME is validated before anything
    is looked up, and fails the verb, as does a links.json that is not the document qargi writes."""
    links = read_json_at(lib.root, "links.json", "the links of the pack library (links.json)") if lib.root is not None else None
    if links is None:
        return []
    damaged = "the links of the pack library (links.json) are not what qargi writes"
    if not (isinstance(links, dict) and isinstance(links.get("links"), list)):
        raise Failure(damaged)
    off = []
    roles = answers.get("roles") if answers else None
    r = roles.get(role) if isinstance(roles, dict) else None
    if roles is not None and not isinstance(roles, dict) or r is not None and not isinstance(r, dict):
        raise Failure("the answers of project %s hold no roles object" % project)
    v = r.get("packs_off") if r else None
    if v not in (None, False):
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            raise Failure("packs_off of role %s of project %s is no list of packs" % (role, project))
        off = v
    picked = set()
    for x in links["links"]:
        if not (isinstance(x, dict) and isinstance(x.get("scope"), str)):
            raise Failure(damaged)
        s = x["scope"]
        if (s == "user" or (s == "user-role" and x.get("role") == role) or (s == "project" and x.get("project") == project)
                or (s == "project-role" and x.get("project") == project and x.get("role") == role)):
            k = x.get("pack")
            if not isinstance(k, str):
                raise Failure(damaged)
            if k not in off:
                picked.add(k)
    wanted = []
    for k in sorted(picked):
        kind, _, name = k.partition(":")
        if kind not in ("skill", "tool") or not SLUG.match(name):
            raise Failure("the links of the pack library (links.json) name %s, which is no pack (KIND:NAME)" % C.esc(k))
        wanted.append((kind, name))
    return wanted


def usable(row, answers, project):
    """True unless the compatibility filter of lib/packs_check.py (usable) skips the pack for the role: only a pack whose record declares a valid
    list other than "any", which is approved or has no approval (a drifted or unverified one stays, to fail loudly where it is used), and that names
    no provider of the project on the local or the cloud surface, is skipped. Decided from the record the manifest read, never by its path."""
    declared = row["compatible_providers"]
    if not declared or declared == ["any"] or row["approval"] not in ("approved", "unapproved") or packs_compat.problem(declared) is not None:
        return True
    try:
        ok, _ = packs_compat.evaluate(declared, answers, project, list(packs_compat.SURFACES))
    except Exception:  # noqa: BLE001  the filter's own script fails then, which skips nothing it would keep: the pack is not usable
        return False
    return ok


def missing_row(kind, name):
    """The row of a pack that is linked (or was listed) but is not in the library: approval `missing`, nothing else known."""
    return {"name": name, "pack_kind": kind, "compatible_providers": None, "content_hash": None, "content_sha256": None, "manifest_sha256": None, "manifest_rule": MANIFEST_RULE,
            "files": [], "origin": None,
            "approval": "missing", "drift": False, "exec_bound": False}


def build(lib, wanted, project, role, answers=None):
    """The document; a pack in WANTED that the library does not hold is a row of its own (missing_row), never left out."""
    rows = []
    for kind, name in wanted:
        row = pack_of(lib.fds[kind], kind, name)
        if row is None:
            rows.append(missing_row(kind, name))
        elif project is None or usable(row, answers, project):
            rows.append(row)
    return {"schema": SCHEMA, "kind": KIND, "scope": "library" if project is None else "role", "project": project, "role": role, "packs": rows}


def checked_text(doc):
    import jsonkind as K
    try:
        text = json.dumps(doc, sort_keys=True, ensure_ascii=True, indent=1, allow_nan=False) + "\n"
    except (ValueError, TypeError) as e:
        return None, "the document of %s cannot be written as JSON (%s)" % (KIND, e)
    try:
        found = K.validate(K.registry_path(KIND), text)
    except K.RegistryError as e:
        return None, "the document of %s cannot be checked: %s" % (KIND, e)
    if found:
        return None, "the document of %s breaks its registry file at %s %s: %s" % (KIND, found[0].rule, found[0].path, found[0].message)
    return text, None


def origin_text(o):
    if o is None:
        return "none"
    parts = [o["type"]] + [v for v in (o["url"], o["id"]) if v]
    parts += ["%s %s" % (k, o[k]) for k in ("ref", "commit", "path", "version") if o[k]]
    return " ".join(parts) + (" (restored)" if o["restored"] else "")


def text_of(doc):
    lines = []
    for r in doc["packs"]:
        c = r["compatible_providers"]
        if r["approval"] == "missing":
            lines.append("%s %s: missing (linked, but the library holds no such pack)" % (r["pack_kind"], C.esc(r["name"])))
            continue
        lines.append("%s %s: %s, manifest sha256 %s, content sha256 %s, hash %s, exec bits %s, compatible %s, origin %s, %d file%s" % (
            r["pack_kind"], C.esc(r["name"]), r["approval"], r["manifest_sha256"] or "none", r["content_sha256"], r["content_hash"] or "none", "bound" if r["exec_bound"] else "not bound",
            C.esc(", ".join(c)) if c else "not declared", C.esc(origin_text(r["origin"])), len(r["files"]), "" if len(r["files"]) == 1 else "s"))
        for f in r["files"]:
            if f["refused"]:
                lines.append("  refused %s %s" % (f["refused"], C.esc(f["path"])))
            else:
                lines.append("  %d %s %d %s" % (1 if f["exec"] else 0, f["sha256"], f["size"], C.esc(f["path"])))
    return "\n".join(lines) + "\n" if lines else "no packs\n"


def main(argv):
    args = list(argv)
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    project = role = conf = None
    if "--scope" in args:
        i = args.index("--scope")
        if len(args) < i + 5 or args[i + 3] != "--conf":
            return usage()
        project, role, conf = args[i + 1], args[i + 2], args[i + 4]
        del args[i:i + 5]
    if len(args) != 1:
        return usage()
    answers = None
    try:
        lib = Library(args[0])
        if project is None:
            wanted = lib.names()
        else:
            answers = project_answers(conf, project)
            wanted = role_packs(lib, answers, project, role)
        doc = build(lib, wanted, project, role, answers)
    except Failure as e:
        print("qargi: %s; no manifest is printed" % e, file=sys.stderr)
        return 1
    text, why = checked_text(doc)
    if text is None:
        print("qargi: %s; this is a defect of qargi, not of a pack" % why, file=sys.stderr)
        return 70
    try:
        sys.stdout.write(text if as_json else text_of(doc))
        sys.stdout.flush()
    except (OSError, ValueError) as e:
        print("qargi: cannot write the manifest: %s" % (getattr(e, "strerror", None) or e), file=sys.stderr)
        return 1
    return 0


def usage():
    print("usage: packs_manifest.py PACKS [--json] [--scope PROJECT ROLE --conf CONF]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

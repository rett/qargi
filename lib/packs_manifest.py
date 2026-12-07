#!/usr/bin/env python3
"""`qargi packs manifest`: the pack manifest, one record for each pack of the library (or for each pack a role gets), read only.

  packs_manifest.py PACKS [--json] [--scope PROJECT ROLE]     stdin with --scope: the KIND:NAME lines of the packs the role gets (lib/packs.sh
                                                               asks `effective` and the compatibility filter); without it every pack of the library

For each pack: its name and kind, its compatible_providers, the content hash that approval stores (16 hex digits, lib/packs_check.py), the full
SHA-256 of its files (content_sha256, below), its files, its origin, and its approval as `check` reports it. The document is of the kind
qargi-pack-manifest (lib/kinds/qargi-pack-manifest.json), checked against its registry file before it is printed.

The files are read as bytes, below the pack's directory and no further: every directory is opened without following a link (O_NOFOLLOW from the
directory above it), so a symbolic link is listed as a refused entry and never read, nor is anything it points to; a special file (a pipe, a
socket, a device) is refused and never opened for reading, so a pipe cannot block the verb. A name that is not valid UTF-8 or holds a control
character is refused too (its path is written out with the bytes escaped). The pack is not modified, no lock is taken, nothing is written,
and nothing is printed of a file but its path, its size and its SHA-256: no file content, no credential, no path outside the library.

content_sha256 is the SHA-256 (64 hex digits) of the text that holds one line for each regular file that was read, sorted by the bytes of its
path, `<exec bit> <sha256 of the file> <path>` and a newline: the exec bit is 1 when the file's mode has an execute bit (user, group or other),
else 0; the path is relative to the pack's directory with `/` between its parts; the top-level .pack.json (the record, which holds the approval)
is left out, as it is in the content hash. For a tool pack the one file is its JSON file, its path the name of that file. A refused entry is
no line of the text; a pack with one is not described whole by its hash, and every reader looks at `refused` before it trusts it.

Exit status: 0 with the document or the text, 2 for a wrong call, 70 for a document that breaks its registry file, 1 when standard output cannot
take the text."""
import hashlib
import json
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import packs_check as C  # noqa: E402

KIND = "qargi-pack-manifest"
SCHEMA = 1
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\Z")
MAX_DEPTH = 32                       # directories below the pack's own; deeper is refused, not followed
CHUNK = 1 << 20
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
ORIGIN_STRINGS = ("type", "url", "ref", "commit", "path", "id", "version")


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


def entry(path, sha=None, exec_bit=False, size=None, refused=None):
    return {"path": path, "sha256": sha, "exec": exec_bit, "size": size, "refused": refused}


def read_file(name, dir_fd, rel):
    """The entry of the regular file NAME below the directory DIR_FD: its SHA-256, exec bit and size; a refused entry when it is no regular file."""
    try:
        fd = os.open(name, FILE_FLAGS, dir_fd=dir_fd)
    except OSError:
        return entry(rel, refused="unreadable")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return entry(rel, refused="not-regular")
        h, n = hashlib.sha256(), 0
        while True:
            try:
                chunk = os.read(fd, CHUNK)
            except OSError:
                return entry(rel, refused="unreadable")
            if not chunk:
                break
            h.update(chunk)
            n += len(chunk)
        return entry(rel, h.hexdigest(), bool(st.st_mode & 0o111), n)
    finally:
        os.close(fd)


def walk_dir(dfd, prefix, depth, out):
    """Every entry below the open directory DFD into OUT, each one by lstat first: a link and a special file are refused, a directory is entered."""
    try:
        with os.scandir(dfd) as it:
            names = sorted(e.name for e in it)
    except OSError:
        out.append(entry(shown(prefix.rstrip("/")) or ".", refused="unreadable"))
        return
    for name in names:
        rel = prefix + name
        if not safe_name(name):
            out.append(entry(shown(rel), refused="unsafe-name"))
            continue
        try:
            st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
        except OSError:
            out.append(entry(rel, refused="unreadable"))
            continue
        if not prefix and name == ".pack.json" and stat.S_ISREG(st.st_mode):
            continue                 # the record: it holds the approval and is no file of the pack's content (a link or a special file here is refused below)
        if stat.S_ISLNK(st.st_mode):
            out.append(entry(rel, refused="symlink"))
        elif stat.S_ISDIR(st.st_mode):
            if depth >= MAX_DEPTH:
                out.append(entry(rel, refused="too-deep"))
                continue
            try:
                sub = os.open(name, DIR_FLAGS, dir_fd=dfd)
            except OSError:
                out.append(entry(rel, refused="unreadable"))
                continue
            try:
                walk_dir(sub, rel + "/", depth + 1, out)
            finally:
                os.close(sub)
        elif stat.S_ISREG(st.st_mode):
            out.append(read_file(name, dfd, rel))
        else:
            out.append(entry(rel, refused="not-regular"))


def files_of(kind, p):
    """(entries sorted by path, whether the pack's own path is itself refused) of the pack at P."""
    out = []
    parent, base = os.path.split(p)
    try:
        st = os.lstat(p)
    except OSError:
        return [entry(shown(base), refused="unreadable")], True
    if kind == "skill":
        if not stat.S_ISDIR(st.st_mode):
            return [entry(".", refused="symlink" if stat.S_ISLNK(st.st_mode) else "not-regular")], True
        try:
            dfd = os.open(p, DIR_FLAGS)
        except OSError:
            return [entry(".", refused="unreadable")], True
        try:
            walk_dir(dfd, "", 0, out)
        finally:
            os.close(dfd)
    else:
        if not stat.S_ISREG(st.st_mode):
            return [entry(base, refused="symlink" if stat.S_ISLNK(st.st_mode) else "not-regular")], True
        try:
            pfd = os.open(parent, DIR_FLAGS)
        except OSError:
            return [entry(base, refused="unreadable")], True
        try:
            out.append(read_file(base, pfd, base))
        finally:
            os.close(pfd)
    out.sort(key=lambda e: e["path"].encode("utf-8"))
    return out, False


def content_sha256(files):
    lines = b"".join(("%d %s %s\n" % (1 if f["exec"] else 0, f["sha256"], f["path"])).encode("utf-8")
                     for f in files if f["refused"] is None)
    return hashlib.sha256(lines).hexdigest()


def origin_of(p):
    """The origin the record names, as strings only (a URL with a user or a password in it is left out), or None."""
    d = C._record(p)
    o = d.get("origin") if isinstance(d, dict) else None
    if not (isinstance(o, dict) and isinstance(o.get("type"), str) and o["type"]):
        return None
    res = {"type": o["type"], "url": None, "ref": None, "commit": None, "path": None, "id": None, "version": None, "restored": bool(o.get("restored"))}
    for k in ORIGIN_STRINGS[1:]:
        v = o.get(k)
        if isinstance(v, str) and len(v) <= 1024:
            res[k] = v
    if res["url"] and re.match(r"[A-Za-z][A-Za-z0-9+.-]*://[^/]*@", res["url"]):
        res["url"] = None
    return res


def compat_of(p):
    try:
        v = json.loads(C.compat_of(p) or "null")
    except (ValueError, RecursionError):
        return None
    return v if isinstance(v, list) and all(isinstance(x, str) for x in v) else None


def pack_of(packs, kind, name):
    """The record of the pack, or None when the library holds no such pack."""
    p = C.item_path(packs, kind, name)
    if not os.path.lexists(p):
        return None
    files, root_refused = files_of(kind, p)
    try:                     # a record that is a link or no plain file is not read, as no file of the pack is: the pack has no approval then
        record_ok = stat.S_ISREG(os.lstat(C.record_of(p)).st_mode)
    except OSError:
        record_ok = False
    want = C.approved_of(p) if record_ok else ""
    have = None if root_refused or not record_ok else C.content_hash(p)
    approval = "unapproved" if not want else ("approved" if want == have else "drift")
    return {"name": name, "pack_kind": kind, "compatible_providers": compat_of(p) if record_ok else None, "content_hash": have,
            "content_sha256": content_sha256(files), "files": files, "origin": origin_of(p) if record_ok else None, "approval": approval,
            "drift": approval == "drift"}


def library_names(packs):
    """[(kind, name)] of the library, skills then tools, each in the order of their names."""
    res = []
    for kind, sub in (("skill", "skills"), ("tool", "tools")):
        try:
            names = os.listdir(os.path.join(packs, sub))
        except OSError:
            continue
        for n in sorted(names):
            n = n[:-5] if kind == "tool" and n.endswith(".json") and not n.endswith(".pack.json") else (None if kind == "tool" else n)
            if n is not None and SLUG.match(n):
                res.append((kind, n))
    return res


def build(packs, wanted, project, role):
    rows, missing = [], []
    for kind, name in wanted:
        row = pack_of(packs, kind, name)
        if row is None:
            missing.append("%s:%s" % (kind, name))
        else:
            rows.append(row)
    return {"schema": SCHEMA, "kind": KIND, "scope": "library" if project is None else "role", "project": project, "role": role, "packs": rows}, missing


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
        lines.append("%s %s: %s, content sha256 %s, hash %s, compatible %s, origin %s, %d file%s" % (
            r["pack_kind"], C.esc(r["name"]), r["approval"], r["content_sha256"], r["content_hash"] or "none",
            ", ".join(c) if c else "not declared", C.esc(origin_text(r["origin"])), len(r["files"]), "" if len(r["files"]) == 1 else "s"))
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
    project = role = None
    if "--scope" in args:
        i = args.index("--scope")
        if len(args) < i + 3:
            return usage()
        project, role = args[i + 1], args[i + 2]
        del args[i:i + 3]
    if len(args) != 1:
        return usage()
    packs = args[0]
    if project is None:
        wanted = library_names(packs)
    else:
        wanted = []
        for line in sys.stdin.read().split("\n"):
            k, _, n = line.strip().partition(":")
            if k in ("skill", "tool") and SLUG.match(n):
                wanted.append((k, n))
        wanted = sorted(set(wanted), key=lambda e: (e[0], e[1]))
    doc, missing = build(packs, wanted, project, role)
    for m in missing:
        sys.stderr.write("note: %s is linked but not in the library\n" % C.esc(m))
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
    print("usage: packs_manifest.py PACKS [--json] [--scope PROJECT ROLE]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

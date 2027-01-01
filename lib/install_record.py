#!/usr/bin/env python3
"""The install records of install.sh (CONF/install.d/*.manifest, install.json, install.lock): --uninstall removes exactly what an install made.
A manifest is a header "#qargi-manifest", "2", KEY=VALUE..., then a tab-separated line per path: L PATH TARGET a link, C the root of a copy, f and d what is inside it
(a copied file, f or C, has the digest of what was written as a third field; in the record of an older version it has none),
P a directory the install made, c the configuration directory or a parent. One bad line refuses the whole manifest.
The complete manifest is written before anything changes, so an interrupted run lists more than is there, never less; an uninstall removes the manifest last.
CONF/install.d/.compiled has the bytecode that an install wrote beside its sources, DIGEST<TAB>PATH; the last uninstall removes what is still bytecode of them.
Verbs: state, apply, programs, compile, uninstall, excludes, record; status 1 is a refusal, its reason on stderr.
PLAN on standard input, tab-separated: "M FILE KEY=VALUE..." starts a part; "D DIR"; "L PATH TARGET"; "C PATH SRC [NAME...]"; "c DIR"."""
import contextlib, hashlib, importlib.util, json, os, re, shutil, struct, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_layout as RL

MAGIC, SCHEMA = "#qargi-manifest", "2"
KINDS = ("L", "C", "f", "d", "P", "c")
SINGLE, MULTI = ("kind", "name", "project", "unfinished"), ("root", "data", "slot")
SLOT_NAMES = ("qargi", "qargi.1", "_qargi", "qargi.fish")     # the command and the bash completion, the man page, zsh, fish
RUNTIME_FILE = re.compile(r"^runtime-([a-z0-9-]+)\.manifest$")
PROJECT_FILE = re.compile(r"^project-([0-9]+)-([a-z0-9-]+)\.manifest$")
NAME = re.compile(r"^[a-z0-9-]+$")
TOOL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIGEST = re.compile(r"^(sha256|link):[0-9a-f]{64}$")


class Refused(Exception):
    pass


def clean(p):
    return (isinstance(p, str) and p.startswith("/") and not p.startswith("//") and p != "/" and os.path.normpath(p) == p
            and ".." not in p.split("/") and not any(ord(ch) < 32 or ord(ch) == 127 for ch in p))


def under(p, d):
    return p.startswith(d.rstrip("/") + "/")


def at_or_above(p, d):
    return p == d or under(d, p)


def norm(p):
    return os.path.normpath(p) if p.startswith("/") else p


def told(line, to=None):
    """Print without ever stopping the run: an output that is full or closed must not leave an install half replaced."""
    to = to or sys.stdout
    try:
        print(line, file=to, flush=True)
    except UnicodeError:                                 # a file name that is no text
        told(line.encode("ascii", "backslashreplace").decode(), to)
    except OSError:
        with open(os.devnull, "w") as null:
            os.dup2(null.fileno(), to.fileno())          # python writes the rest at its exit, and would fail there


def warn(line):
    if sys.stderr:
        told("qargi: " + line, sys.stderr)


@contextlib.contextmanager
def before_any_change():
    try:
        yield
    except OSError as e:
        raise Refused("cannot read %s, so whether it is yours cannot be told (%s); nothing was changed: make it readable for you or move it aside, "
                      "and run this again" % (e.filename, e.strerror))


def on_the_way(d):
    """Every path that leads to D: its parents, the links among them and what those lead to."""
    out, todo, cur, links = set(), d.split("/"), "/", 0
    while todo:
        name = todo.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            cur = os.path.dirname(cur)
            continue
        here = os.path.join(cur, name)
        out.add(here)
        if os.path.islink(here) and links < 40:
            links += 1
            to = os.readlink(here)
            todo = to.split("/") + todo
            if to.startswith("/"):
                cur = "/"
        else:
            cur = here
    return out


def refuse_own(conf, kept, paths):
    """qargi's own data must not lie in what the run replaces or removes: the records and the saved copies would go with it."""
    own = [("configuration directory", conf, "QARGI_CONF"), ("state directory", os.path.dirname(kept), "QARGI_STATE"),
           ("directory for saved copies", kept, "QARGI_STATE")]
    ways = [(what, d, var, on_the_way(d)) for what, d, var in own]
    for p in paths:
        place = os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p))
        for what, d, var, way in ways:
            if place in way:
                raise Refused("refusing: the %s %s lies at or below %s, which this run would replace or remove; nothing was changed: move it out of "
                              "there, set %s to its new place (or QARGI_HOME, when both are there), and run this again" % (what, d, p, var))


def recorded_there(m):
    """The recorded links and copies that a run would take away."""
    return [p for k, p, t in m.lines if k == "L" and os.path.islink(p) and os.readlink(p) == t or k == "C" and not os.path.islink(p)]


def depth(p):
    return (p.count("/"), p)


class Manifest:
    def __init__(self, path, header, lines):
        self.path, self.header, self.lines = path, header, lines

    def paths(self):
        return {p for _, p, _ in self.lines}


def header_text(h):
    f = [MAGIC, SCHEMA, "kind=" + h["kind"]]
    f += ["%s=%s" % (k, h[k]) for k in ("name", "project", "unfinished") if h.get(k)]
    for k in MULTI:
        f += ["%s=%s" % (k, v) for v in h.get(k, [])]
    return "\t".join(f)


def parse_header(line, where):
    f = line.split("\t")
    if f[:2] != [MAGIC, SCHEMA]:
        raise Refused("%s: not an install manifest of this qargi (its first line is not '%s<TAB>%s ...')" % (where, MAGIC, SCHEMA))
    h = {k: [] for k in MULTI}
    for x in f[2:]:
        k, sep, v = x.partition("=")
        if not sep or k not in SINGLE + MULTI:
            raise Refused("%s: an unknown header field %r" % (where, x[:60]))
        if k in SINGLE:
            if k in h:
                raise Refused("%s: the header names %s twice" % (where, k))
            h[k] = v
        elif v not in h[k]:
            h[k].append(v)
    return h


def check_header(h, fname, where):
    kind, bad = h.get("kind"), None
    paths = h["root"] + h["data"] + h["slot"] + ([h["project"]] if "project" in h else [])
    if kind == "shared":
        if fname != "shared.manifest" or "name" in h or "project" in h or h["root"]:
            bad = "a shared header in a file not named shared.manifest, or with a name, project or root"
        elif not h["data"] or not h["slot"]:
            bad = "a shared header with no data or no slot"
        elif any(os.path.basename(d) != "qargi" for d in h["data"]) or any(os.path.basename(s) not in SLOT_NAMES for s in h["slot"]):
            bad = "a data directory not named qargi or a slot not named %s" % ", ".join(SLOT_NAMES)
    elif kind in ("runtime", "project"):
        m = (RUNTIME_FILE if kind == "runtime" else PROJECT_FILE).match(fname)
        if not m or h.get("name") != m.groups()[-1]:
            bad = "the file name %s does not name the runtime of the header (%s)" % (fname, h.get("name"))
        elif not h["root"] or h["data"] or h["slot"]:
            bad = "a %s header with no root, or with data or slot" % kind
        elif kind == "runtime" and "project" in h:
            bad = "a runtime header with a project"
        elif kind == "project" and ("project" not in h or not all(under(r, h["project"]) for r in h["root"] if clean(h["project"]))):
            bad = "a project header whose roots are not inside its project"
    else:
        bad = "an unknown kind %r" % kind
    if h.get("unfinished", "yes") != "yes":
        bad = "an unfinished field that is not yes"
    if not bad:
        bad = next(("%r is not an absolute normalized path" % p for p in paths if not clean(p)), None)
    if bad:
        raise Refused("%s: %s" % (where, bad))


def check_line(h, conf, k, p, t):
    """The reason, or None."""
    if k not in KINDS:
        return "an unknown kind %r" % k
    if not clean(p):
        return "%r is not an absolute normalized path" % p
    if k == "L" and not clean(t):
        return "a link line with no absolute normalized target"
    if k != "L" and t is not None and not (k in "fC" and DIGEST.match(t)):
        return "a %s line with a third field" % k
    kind = h["kind"]
    if k == "c":
        if kind == "runtime":
            return "a configuration directory in a runtime manifest"
        return None if at_or_above(p, conf) else "%s is not the configuration directory %s or a parent of it" % (p, conf)
    if kind == "shared":
        slots, data = h["slot"], h["data"]
        ok = {"L": lambda: p in slots, "C": lambda: p in slots or p in data, "f": lambda: any(under(p, x) for x in data),
              "d": lambda: any(under(p, x) for x in data),
              "P": lambda: any(at_or_above(p, os.path.dirname(x)) for x in slots + data)}[k]()
        return None if ok else "%s %s is not a place a shared manifest records" % (k, p)
    roots = h["root"]
    if k in "LC":
        ok = os.path.dirname(p) in roots and os.path.basename(p).startswith("qargi-")
    elif k in "fd":
        ok = any(under(p, r) and "/" in p[len(r) + 1:] and p[len(r) + 1:].startswith("qargi-") for r in roots)
    else:
        ok = any(at_or_above(p, r) for r in roots) and (kind != "project" or under(p, h["project"]))
    return None if ok else "%s %s is not a place a %s manifest of %s records" % (k, p, kind, ", ".join(roots))


def parse(text, path):
    """One bad line refuses the whole manifest."""
    where, fname = path, os.path.basename(path)
    conf = os.path.dirname(os.path.dirname(os.path.abspath(path)))
    if not text.endswith("\n"):
        raise Refused("%s: empty, or its last line is not complete" % where)
    rows = text[:-1].split("\n")
    h = parse_header(rows[0], where)
    check_header(h, fname, where)
    lines = []
    for n, row in enumerate(rows[1:], 2):
        f = row.split("\t")
        if len(f) not in (2, 3):
            raise Refused("%s line %d: not KIND<TAB>PATH[<TAB>TARGET]" % (where, n))
        k, p, t = f[0], f[1], (f[2] if len(f) == 3 else None)
        why = check_line(h, conf, k, p, t)
        if why:
            raise Refused("%s line %d: %s" % (where, n, why))
        lines.append((k, p, t))
    return Manifest(path, h, lines)


def read(path):
    if os.path.islink(path) or not os.path.isfile(path):
        raise Refused("%s: not a regular file" % path)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise Refused("%s: cannot be read (%s)" % (path, e))
    try:
        return parse(text, path)
    except Refused as e:
        raise Refused("%s; the record is not used (nothing was changed): move it aside, then remove by hand what it lists" % e)


def fsync_dir(d):
    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_whole(path, text):
    """The new file keeps owner, group, mode and extended attributes of the old one, or the write is refused before anything is replaced; a new path gets mode 600."""
    d = os.path.dirname(path)
    try:
        st, xattrs = os.stat(path), RL.xattrs_of(path)
    except FileNotFoundError:
        st = xattrs = None
    fd, tmp = tempfile.mkstemp(prefix=".qargi-", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if st is not None:
                RL.keep_metadata(f.fileno(), st, xattrs)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    fsync_dir(d)


def unique(lines):
    seen, out = set(), []
    for x in lines:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def write(path, h, lines):
    """Read back first: nothing is written that a later run would refuse."""
    text = header_text(h) + "\n" + "".join("\t".join(x for x in line if x is not None) + "\n" for line in unique(lines))
    parse(text, path)
    write_whole(path, text)


def copy_tops(m):
    tops = {p for k, p, _ in m.lines if k == "C"} | set(m.header.get("data", []))
    for r in m.header.get("root", []):
        tops |= {r + "/" + p[len(r) + 1:].split("/")[0] for k, p, _ in m.lines if k in "fd" and under(p, r)}
    return tops


def linked_ancestor(p, tops):
    """The first link from the copy root that holds p down to the parent of p, or None: the checks of a line are lexical, so a directory you replaced with a link must not be followed."""
    base = max((t for t in tops if under(p, t)), key=len, default=None)
    if base is None:
        return None
    q = base
    if os.path.islink(q):
        return q
    for part in p[len(base) + 1:].split("/")[:-1]:
        q += "/" + part
        if os.path.islink(q):
            return q
    return None


def refuse_tracked(project, paths):
    """Exits before anything changes: an install never removes or replaces a file the repository tracks."""
    if not project or not os.path.isdir(project):
        return
    import checkout_exclude as CE
    rels = [os.path.relpath(p, project) for p in paths if under(p, project)]
    if not rels:
        return
    try:
        if CE.locate(project) is None:
            return
        t = CE.tracked(project, rels)
    except (CE.Failure, ValueError) as e:
        raise Refused("%s; nothing was changed" % e)
    if t:
        CE.refuse_tracked(t[0])


def digest(p):
    """Of a file's bytes or a link's target; None for anything else."""
    if os.path.islink(p):
        return "link:" + hashlib.sha256(os.fsencode(os.readlink(p))).hexdigest()
    if not os.path.isfile(p):
        return None
    with open(p, "rb") as f:
        return "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()


def tool_copy(conf):
    """The tool of a --copy user install, or None. Every --copy run rewrites it with the skills, so it is what they were copied from."""
    try:
        with open(os.path.join(conf, "install.json"), encoding="utf-8") as f:
            j = json.load(f)
        return j["tool_root"] if j.get("source") == "copy" and clean(j["tool_root"]) else None
    except (OSError, ValueError, KeyError, AttributeError):
        return None


def source_at(tool, m, p):
    """The file of TOOL that an install copies to p, or None."""
    for d in m.header["data"]:
        if under(p, d):
            return os.path.join(tool, p[len(d) + 1:])
    for r in m.header["root"]:
        if under(p, r):
            return os.path.join(tool, "skills", p[len(r) + 1:])
    slots = {"qargi": "completions/qargi.bash", "qargi.1": "man/qargi.1", "_qargi": "completions/_qargi", "qargi.fish": "completions/qargi.fish"}
    return os.path.join(tool, slots[os.path.basename(p)]) if p in m.header["slot"] else None


def source_in(tool, m, p):
    """The file of the tool copy that p was copied from, or None: a project's copy may be of another version."""
    return None if tool is None or under(p, tool) or m.header["kind"] == "project" else source_at(tool, m, p)


def compare(m, tool):
    """(changed, unknown): the recorded files that are not what an install wrote, and those nothing can be compared with.
    A path has the digests of two installs while a run is unfinished; either counts."""
    known, links, changed, unknown = {}, set(), set(), set()
    tops = copy_tops(m)
    for k, p, t in m.lines:
        if k == "L":
            links.add((p, t))
        elif k in "fC":
            known.setdefault(p, set()).add(t)
    for p, ts in known.items():
        # the install compiles the bytecode again once it has copied it
        if os.path.basename(os.path.dirname(p)) == "__pycache__" or linked_ancestor(p, tops) or os.path.islink(p) and (p, os.readlink(p)) in links:
            continue
        have = digest(p)
        if have is None or have in ts:
            continue
        if None in ts and (p not in tops or p in m.header["slot"]):          # any other top is a directory, never a file
            src = source_in(tool, m, p)
            want = digest(src) if src else None
            if want is None:
                own = source_at(TOOL, m, p)
                if own is None or os.path.realpath(own) == os.path.realpath(p) or have != digest(own):
                    unknown.add(p)
                continue
            if have == want:
                continue
        changed.add(p)
    return changed, unknown


def blind(found, replaced=()):
    """The files that remove() takes away although nothing told whether they are yours: the caller saves them first."""
    return sorted(p for p in found[1] if not any(at_or_above(r, p) for r in replaced))


def remove(m, say, found, base, keep=frozenset(), replaced=(), tell=None):
    """A link goes only while it points at a recorded target, a directory only once it is empty, a copied file unless FOUND, the answer of
    compare(), has it as changed; below a path in REPLACED, which the caller has saved and writes again, it goes all the same.
    What stays is said; BASE has the saved copies of blind(); TELL (SAY without it) gets the lines on copied files. c lines are left to the caller."""
    tell = tell or say
    changed, unsure, gone = found[0], set(blind(found, replaced)), {}
    again = {p for p in changed if any(at_or_above(r, p) for r in replaced)}
    targets = {}
    for k, p, t in m.lines:
        if k == "L":
            targets.setdefault(p, set()).add(t)
    dirs, links, files, tops, through = set(), set(), set(), copy_tops(m), set()
    for k, p, t in m.lines:
        if (k, p) in keep:
            continue
        if k in "fd":
            a = linked_ancestor(p, tops)
            if a:
                if a not in through:
                    through.add(a)
                    say("kept what the record lists under %s (a link now, not the directory the install made; not followed)" % a)
                continue
        if k == "L":
            if p in links:
                continue
            links.add(p)
            if os.path.islink(p):
                if os.readlink(p) in targets[p]:
                    os.unlink(p)
                    say("removed " + p)
                else:
                    say("kept %s (a link to %s, not the one the install made)" % (p, os.readlink(p)))
            elif os.path.lexists(p):
                say("kept %s (no longer the link the install made)" % p)
        elif k == "C" and os.path.isdir(p) and not os.path.islink(p):
            dirs.add((p, k))
        elif k in "fC":
            if p in files or not (os.path.islink(p) or os.path.isfile(p)):
                continue
            files.add(p)
            if p in changed and p not in again:
                tell("kept %s (it is not what the install wrote)" % p)
                continue
            os.unlink(p)
            if p in unsure:
                top = max((x for x in tops if at_or_above(x, p)), key=len, default=p)
                gone[top] = gone.get(top, 0) + 1
            if k == "C":
                say("removed " + p)
        elif k in "dP":
            dirs.add((p, k))
    for top, n in sorted(gone.items()):
        tell("removed %d file%s of %s that could not be compared, since the record has no digests; saved: %s%s" % (n, "" if n == 1 else "s", top, base, top))
    for d, k in sorted(dirs, key=lambda x: depth(x[0]), reverse=True):
        if not os.path.isdir(d) or os.path.islink(d):
            continue
        if k != "P":
            pyc = os.path.join(d, "__pycache__")
            if os.path.islink(pyc):
                os.unlink(pyc)
            elif os.path.isdir(pyc):
                shutil.rmtree(pyc, ignore_errors=True)
        try:
            os.rmdir(d)
            if k == "C":
                say("removed " + d)
        except OSError:
            if k == "C":
                say("kept %s (it holds files the install did not write)" % d)


def tree(p):
    yield p
    if os.path.isdir(p) and not os.path.islink(p):
        def fail(e):
            raise e
        for dp, dns, fns in os.walk(p, onerror=fail):
            for n in dns + fns:
                yield os.path.join(dp, n)


def ours(p, m):
    """Whether nothing in p is yours: a recorded directory that is a link now is not ours."""
    rec = {}
    for k, q, _ in m.lines:
        if k != "c":
            rec.setdefault(q, set()).add(k)
    copied = {q for k, q, _ in m.lines if k in "Cd"}
    try:
        for x in tree(p):
            if x in rec:
                if os.path.islink(x):
                    fits = "fL"
                elif os.path.isdir(x):
                    fits = "Cd"
                else:
                    fits = "Cf"
                if rec[x] & set(fits):
                    continue
                return False
            parts = x.split("/")
            if "__pycache__" in parts and "/".join(parts[:parts.index("__pycache__")]) in copied:
                continue
            return False
    except OSError:
        return False
    return True


class Part:
    def __init__(self, path, header):
        self.path, self.header = path, header
        self.dirs, self.links, self.copies, self.cdirs = [], [], [], []
        self.old = None


def parse_plan(text, records):
    parts = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        f = line.split("\t")
        k = f[0]
        if k == "M" and len(f) >= 3:
            fields = []
            for x in f[2:]:
                key, _, v = x.partition("=")
                fields.append("%s=%s" % (key, norm(v)) if key in MULTI + ("project",) else x)
            h = parse_header("\t".join([MAGIC, SCHEMA] + fields), "plan line %d" % n)
            path = norm(f[1])
            if os.path.dirname(path) != records:
                raise Refused("plan line %d: %s is not in %s" % (n, path, records))
            check_header(h, os.path.basename(path), "plan line %d" % n)
            parts.append(Part(path, h))
        elif not parts or k not in ("D", "L", "C", "c"):
            raise Refused("plan line %d: not an item of a part: %r" % (n, line[:80]))
        elif k in ("D", "c") and len(f) == 2:
            (parts[-1].dirs if k == "D" else parts[-1].cdirs).append(norm(f[1]))
        elif k == "L" and len(f) == 3:
            parts[-1].links.append((norm(f[1]), norm(f[2])))
        elif k == "C" and len(f) >= 3 and all(x and not {"", ".", ".."} & set(x.split("/")) for x in f[3:]):
            parts[-1].copies.append((norm(f[1]), norm(f[2]), f[3:]))
        else:
            raise Refused("plan line %d: a malformed %s item" % (n, k))
    return parts


def contents(src, dest):
    """As cp -r: a link is copied as a link (f). A file has its digest."""
    out = []

    def fail(e):
        raise e
    for dp, dns, fns in os.walk(src, onerror=fail):
        rel = os.path.relpath(dp, src)
        base = dest if rel == "." else os.path.join(dest, rel)
        for n in sorted(dns):
            s = os.path.join(dp, n)
            out.append(("f", os.path.join(base, n), digest(s)) if os.path.islink(s) else ("d", os.path.join(base, n), None))
        for n in sorted(fns):
            out.append(("f", os.path.join(base, n), digest(os.path.join(dp, n))))
    return out


def copy_lines(path, src, names):
    """From the source tree: known before anything is copied."""
    out = [("C", path, None if names else digest(src))]
    for n in names:
        s = os.path.join(src, n)
        if not os.path.lexists(s):
            raise Refused("cannot copy %s: it is not there" % s)
        for i in (i for i, c in enumerate(n) if c == "/"):
            out.append(("d", os.path.join(path, n[:i]), None))
        if os.path.isdir(s) and not os.path.islink(s):
            out += [("d", os.path.join(path, n), None)] + contents(s, os.path.join(path, n))
        else:
            out.append(("f", os.path.join(path, n), digest(s)))
    if not names:
        if not os.path.lexists(src):
            raise Refused("cannot copy %s: it is not there" % src)
        if os.path.isdir(src) and not os.path.islink(src):
            out += contents(src, path)
    return out


def to_make(d):
    """What mkdir -p would make, the top first."""
    made = []
    while not os.path.isdir(d) and d not in ("/", "."):
        made.insert(0, d)
        d = os.path.dirname(d)
    return made


def slot_state(p, target, old, force):
    """new, keep, ours or force; refuses anything else. A recorded link that is now a file or a directory is yours."""
    if not os.path.lexists(p):
        return "new"
    if os.path.islink(p):
        to = os.readlink(p)
        if target is not None and to == target:
            return "keep"
        if old and any(k == "L" and q == p and t == to for k, q, t in old.lines):
            return "ours"
        if force:
            return "force"
        raise Refused("refusing to replace %s, a link to %s that no install recorded (use --force)" % (p, to))
    copied = old is not None and any(k == "C" and q == p for k, q, _ in old.lines)
    if copied and ours(p, old):
        return "ours"
    if force:
        return "force"
    if old and not copied and p in old.paths():
        raise Refused("refusing to replace %s: the install recorded a link there and it is now a %s, which is yours; nothing was changed: "
                      "move it aside and install again, or install with --force to replace it" % (p, "directory" if os.path.isdir(p) else "file"))
    raise Refused("refusing to replace existing %s (use --force)" % p)


def check_overlap(records, parts):
    """One skills directory holds the skills of one runtime, compared by real path."""
    seen, planned = {}, {p.path for p in parts}
    names = sorted(os.listdir(records)) if os.path.isdir(records) else []
    owners = [read(os.path.join(records, n)) for n in names
              if (RUNTIME_FILE.match(n) or PROJECT_FILE.match(n)) and os.path.join(records, n) not in planned]
    owners += [Manifest(p.path, p.header, []) for p in parts if p.header["kind"] != "shared"]
    for m in owners:
        for r in m.header["root"]:
            rr = os.path.realpath(r)
            other = seen.get(rr)
            if other and other[1] != m.path:
                raise Refused("refusing: %s (%s) is the skills directory %s of %s (%s) too; one skills directory holds the skills of one runtime"
                              % (r, os.path.basename(m.path), other[0], os.path.basename(other[1]), rr))
            seen[rr] = (r, m.path)


def half_copied(p, new):
    """Whether p is a regular file that holds the start of NEW and no more: what a copy that was stopped leaves."""
    if os.path.islink(p) or not os.path.isfile(p) or not os.path.isfile(new):
        return False
    with open(p, "rb") as f, open(new, "rb") as g:
        while True:
            a = f.read(1 << 20)
            if not a:
                return True
            if g.read(len(a)) != a:
                return False


def yours(part):
    """[(path, top, why)]: what the run would destroy and no install wrote, as far as can be told. A link is listed itself, never followed."""
    lines = part.old.lines if part.old else []
    files, dirs = {p for k, p, _ in lines if k in "fC"}, {p for k, p, _ in lines if k in "Cd"}
    links = {(p, t) for k, p, t in lines if k == "L"}
    changed, unknown = part.found
    sources, out = part.links + [(p, src) for p, src, _ in part.copies], []
    for top, src in sources:
        if top not in part.replaced or not os.path.lexists(top):
            continue
        for x in tree(top):
            if os.path.isdir(x) and not os.path.islink(x):
                continue
            if x in changed or x in unknown:
                why = "changed" if x in changed else "unknown"
            elif x in files or os.path.islink(x) and (x, os.readlink(x)) in links:
                continue
            elif os.path.basename(os.path.dirname(x)) == "__pycache__" and os.path.dirname(os.path.dirname(x)) in dirs:
                continue
            else:
                why = "other"
            new = src + x[len(top):]
            have = digest(x)
            if have is not None and have == digest(new) or why != "other" and part.old.header.get("unfinished") and half_copied(x, new):
                continue
            out.append((x, top, why))
    return out


def save(kept, paths):
    """Copy PATHS below a new directory of KEPT, each at its whole path, before anything is replaced; the directory, or None without PATHS.
    It is said at once: a run that stops later has already replaced files."""
    if not paths:
        return None
    name, n, base, p = "%s-%d" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), os.getpid()), 1, None, paths[0]
    try:
        for d in to_make(kept):
            os.mkdir(d, 0o700)
        while base is None:
            try:
                os.mkdir(os.path.join(kept, name + (".%d" % n if n > 1 else "")), 0o700)
                base = os.path.join(kept, name + (".%d" % n if n > 1 else ""))
            except FileExistsError:
                n += 1
        for p in paths:
            to = base + p
            for d in to_make(os.path.dirname(to)):
                os.mkdir(d, 0o700)
            shutil.copy2(p, to, follow_symlinks=False)
            if digest(to) != digest(p):
                raise OSError("the copy differs")
    except (OSError, shutil.Error) as e:
        if base:
            shutil.rmtree(base, ignore_errors=True)
        raise Refused("cannot save your version of %s below %s (%s); nothing was replaced or removed" % (p, kept, e))
    warn("saved %d file%s of yours, or that could not be compared, below %s" % (len(paths), "" if len(paths) == 1 else "s", base))
    return base


def unfinished_note(kept):
    try:
        last = max(os.listdir(kept), default=None)
    except OSError:
        return
    if last:
        warn("an earlier install did not finish; the newest copies saved of your files are below %s" % os.path.join(kept, last))


def replaced_lines(items, base):
    out, unknown, others = [], {}, []
    for p, top, why in items:
        if why == "changed":
            out.append("replaced %s (it was not what the install wrote); your version is saved: %s%s" % (p, base, p))
        elif why == "unknown":
            unknown[top] = unknown.get(top, 0) + 1
        elif top not in others:
            others.append(top)
    out += ["replaced %d file%s of %s that could not be compared, since the record has no digests; saved: %s%s" % (n, "" if n == 1 else "s", t, base, t)
            for t, n in unknown.items()]
    return out + ["replaced %s (it held what no install wrote); that is saved: %s%s" % (t, base, t) for t in others]


def records_dir(conf):
    d = os.path.join(conf, "install.d")
    if os.path.lexists(d) and (os.path.islink(d) or not os.path.isdir(d)):
        raise Refused("%s is not a directory; nothing was changed" % d)
    return d


def apply(conf, text, force, kept, say=None):
    """With say, every check is made and nothing is written. Without it, prints which files of yours were kept or replaced; those replaced are
    saved below KEPT first."""
    records = records_dir(conf)
    if not say:
        tidy(conf)
    parts = parse_plan(text, records)
    for part in parts:
        part.old = read(part.path) if os.path.lexists(part.path) else None
    check_overlap(records, parts)
    # every check of every part comes before the first change
    for part in parts:
        made = [("P", d, None) for x in part.dirs for d in to_make(x)]
        if say and part.header.get("project"):     # a run makes the project directory before this: it and its parents are not recorded
            made = [x for x in made if under(x[1], part.header["project"])]
        old = part.old.lines if part.old else []
        part.carried = [("P", p, None) for k, p, _ in old if k == "P" and os.path.isdir(p) and any(at_or_above(p, x) for x in part.dirs)]
        entries = [("L", p, t) for p, t in part.links]
        for p, src, names in part.copies:
            entries += copy_lines(p, src, names)
        cl = [("c", d, None) for d in part.cdirs] + [x for x in old if x[0] == "c"]
        part.final = unique(made + part.carried + entries + cl)
        parse(header_text(part.header) + "\n" + "".join("\t".join(x for x in line if x is not None) + "\n" for line in part.final), part.path)
    refuse_own(conf, kept, [p for part in parts for p, t in part.links if not (os.path.islink(p) and os.readlink(p) == t)]
               + [p for part in parts for p, _, _ in part.copies]
               + [p for part in parts if part.old for p in recorded_there(part.old) if p not in dict(part.links)])
    for part in parts:
        part.state = {p: slot_state(p, t, part.old, force) for p, t in part.links}
        part.state.update({p: slot_state(p, None, part.old, force) for p, _, _ in part.copies})
    tool = tool_copy(conf)
    for part in parts:                             # before the first change: one part's files are compared with another's
        with before_any_change():
            part.found = compare(part.old, tool) if part.old else (set(), set())
        part.replaced = [p for p, s in part.state.items() if s != "keep"]
    # what the repository tracks is never written over or removed, --force or not
    for part in parts:
        if part.header.get("kind") == "project":
            old = [p for k, p, _ in (part.old.lines if part.old else []) if k in "LCfd"]
            refuse_tracked(part.header.get("project"), list(part.state) + old)
    for part in parts:
        with before_any_change():
            part.yours = yours(part)
        part.blind = blind(part.found, part.replaced)
    if say:
        would(conf, records, parts, say)
        for part in parts:
            for p in [p for p, _, _ in part.yours] + part.blind:
                say("would save your version of %s below %s" % (p, kept))
        return
    if any(part.old and part.old.header.get("unfinished") for part in parts):
        unfinished_note(kept)
    base = save(kept, [p for part in parts for p in [x for x, _, _ in part.yours] + part.blind])
    if not os.path.isdir(records):
        os.mkdir(records, 0o700)
    os.chmod(records, 0o700)
    for part in parts:
        h = dict(part.header)
        if part.old:
            for k in MULTI:
                h[k] = unique(part.header[k] + part.old.header[k])
        if part.copies:
            h["unfinished"] = "yes"
        write(part.path, h, (part.old.lines if part.old else []) + part.final)
        keep = {("L", p) for p, s in part.state.items() if s == "keep"} | {(k, p) for k, p, _ in part.carried}
        if part.old:
            remove(part.old, lambda _: None, part.found, base, keep, part.replaced, told)
        for p, s in part.state.items():
            if s != "keep" and os.path.lexists(p):
                if not force:
                    raise Refused("%s is still there once what the earlier install wrote is removed (something changed it during this run); "
                                  "the record lists it, so install with --force to replace it" % p)
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                else:
                    os.unlink(p)
        for line in replaced_lines(part.yours, base):
            told(line)
        for d in part.dirs:
            os.makedirs(d, exist_ok=True)
        for p, t in part.links:
            if part.state[p] != "keep":
                os.symlink(t, p)
        for p, src, names in part.copies:
            if names:
                os.mkdir(p)
                run(["cp", "-r", "--parents", "--"] + names + [p + "/"], cwd=src)
            else:
                run(["cp", "-r", "--", src, p])
        write(part.path, part.header, part.final)


def would(conf, records, parts, say):
    write_paths, gone = [], []
    for part in parts:
        write_paths += [d for k, d, _ in part.final if k == "c" and not os.path.isdir(d)]
    write_paths += [p for p in (os.path.join(conf, "install.lock"), records) if not os.path.lexists(p)]
    for part in parts:
        write_paths.append(part.path)
        new = {p for _, p, _ in part.final}
        keep = {p for p, s in part.state.items() if s == "keep"}
        stay = [p for p in part.found[0] if not any(at_or_above(r, p) for r in part.replaced)]
        write_paths += [p for k, p, _ in part.final if (k in "LCfd" and p not in keep) or (k == "P" and not os.path.isdir(p))]
        for k, p, _ in (part.old.lines if part.old else []):
            if k in "LCfd" and p not in new and os.path.lexists(p):
                if not any(at_or_above(p, x) for x in stay):
                    gone.append(p)
                pyc = os.path.join(p, "__pycache__")          # remove() takes a copied directory's bytecode with it
                if k in "Cd" and os.path.isdir(pyc) and not os.path.islink(pyc):
                    gone += list(tree(pyc))
    for p in unique(gone):
        say("would remove " + p)
    for p in unique(write_paths):
        say("would write " + p)


def compiled(source, pyc):
    """compileall's own test"""
    try:
        want = struct.pack("<4sLL", importlib.util.MAGIC_NUMBER, 0, int(os.stat(source).st_mtime) & 0xFFFFFFFF)
        with open(pyc, "rb") as f:
            return f.read(12) == want
    except OSError:
        return False


NOT_YET = "sha256:" + "0" * 64  # the digest of a file that the run is about to write: remove_compiled() then goes by its source alone


def compiled_record(conf):
    """{path: digest}; a line that is not one of a .pyc file in a __pycache__ is passed over, so a broken record removes nothing else."""
    try:
        with open(os.path.join(records_dir(conf), ".compiled"), encoding="utf-8", errors="surrogateescape") as f:
            lines = [x.rstrip("\n").split("\t") for x in f]
    except OSError:
        return {}
    return {x[1]: x[0] for x in lines if len(x) == 2 and DIGEST.match(x[0]) and clean(x[1]) and x[1].endswith(".pyc") and os.path.basename(os.path.dirname(x[1])) == "__pycache__"}


def compile_tool(conf, tool, keep):
    """False when it could not be compiled. With KEEP only what this run writes is added to the record: what was there before is not the installer's."""
    have = compiled_record(conf)
    due = [p for p in would_compile(tool, tool) if p.endswith(".pyc") and p.isprintable() and (p in have or not os.path.lexists(p))]
    path = os.path.join(records_dir(conf), ".compiled")
    store = lambda rows: write_whole(path, "".join("%s\t%s\n" % (rows[p], p) for p in sorted(rows)))
    if keep and due:  # before the first file, so that a run that is cut off leaves none that no uninstall knows
        have = {**dict.fromkeys(due, NOT_YET), **have}
        store(have)
    # in a python of its own: the tests keep the bytecode of any other out of the checkout
    done = subprocess.run(["python3", "-I", "-m", "compileall", "-q", os.path.join(tool, "lib")], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0
    if keep and (due or NOT_YET in have.values()):
        wrote = {p: digest(p) for p in have if (p in due or have[p] == NOT_YET) and os.path.isfile(p) and compiled(source_of(p), p)}
        have = {p: d for p, d in {**have, **wrote}.items() if os.path.lexists(p)}
        if have:
            store(have)
        else:
            os.unlink(path)
    return done


def source_of(pyc):
    return os.path.join(os.path.dirname(os.path.dirname(pyc)), os.path.basename(pyc).split(".")[0] + ".py")


def remove_compiled(conf):
    """What the installer wrote, or python wrote again at the same path from the same source."""
    for p, d in compiled_record(conf).items():
        with contextlib.suppress(OSError):
            if not os.path.islink(os.path.dirname(p)) and not os.path.islink(p) and (digest(p) == d or compiled(source_of(p), p)):
                os.unlink(p)
                os.rmdir(os.path.dirname(p))
    with contextlib.suppress(FileNotFoundError):
        os.unlink(os.path.join(records_dir(conf), ".compiled"))


def would_compile(src, dest):
    out = []
    for dp, dns, fns in os.walk(os.path.join(src, "lib")):
        dns.sort()
        there = os.path.join(dest, os.path.relpath(dp, src))
        for n in sorted(fns):
            if n.endswith(".py"):
                pyc = os.path.join(there, "__pycache__", "%s.%s.pyc" % (n[:-3], sys.implementation.cache_tag))
                if src != dest or not compiled(os.path.join(dp, n), pyc):     # a copy run replaces the sources and their bytecode
                    out += [os.path.dirname(pyc), pyc]
    return out


def summed(lines):
    out, groups = [], {}
    for x in lines:
        verb, path = x.split(" ", 2)[1:]
        d, n = os.path.split(path)
        if os.path.basename(d) == "__pycache__" and n.endswith(".pyc"):
            if verb not in groups:
                groups[verb] = (len(out), [])
                out.append("")
            groups[verb][1].append(d)
        else:
            out.append(x)
    for verb, (at, dirs) in groups.items():
        out[at] = "would %s %d compiled copies of qargi's own Python files (.pyc, which make it start faster) in %s; --verbose lists each" % (verb, len(dirs), ", ".join(unique(dirs)))
    named = {"would %s %s" % (verb, d) for verb, (_, dirs) in groups.items() for d in dirs}
    return [x for x in out if x not in named]


def would_seed(ship, conf, state):
    with open(os.path.join(ship, "baseline.json"), encoding="utf-8") as f:
        packs = json.load(f)["packs"]
    lib, subs = os.path.join(conf, "packs"), {"skill": "skills", "medium": "media", "generator": "generators"}
    first = [conf, state] + [os.path.join(conf, n) for n in ("agents.json", "instances.json")] + [os.path.join(state, "sessions.json")]
    first += [lib] + [os.path.join(lib, n) for n in ("skills", "tools", "links.json", ".lock", ".txn")]
    added = []
    for e in packs:
        name, sub = e["name"], subs[e["kind"]]
        if os.path.exists(os.path.join(lib, "tools", name + ".json")) or any(os.path.exists(os.path.join(lib, s, name)) for s in subs.values()):
            continue
        src, dest = os.path.join(ship, sub, name), os.path.join(lib, sub, name)
        added += [os.path.join(lib, sub), dest] + [p for _, p, _ in contents(src, dest)] + [os.path.join(dest, ".pack.json")]
    out = [p for p in first if not os.path.exists(p)] + [p for p in added if not os.path.isdir(p)]
    if added:
        out += [os.path.join(state, "audit.log")] + [p for p in [os.path.join(state, "audit.log.lock")] if not os.path.exists(p)]
    return out


def programs(definitions):
    out = []
    for n in sorted(os.listdir(definitions)):
        if not n.endswith(".json"):
            continue
        with open(os.path.join(definitions, n), encoding="utf-8") as f:
            d = json.load(f)
        if d.get("kind") != "provider" or d.get("surface") != "local" or not ((d.get("resources") or {}).get("skills") or {}).get("user_dir"):
            continue
        for p in (d.get("lead_session") or {}).get("programs") or []:
            out.append((n[:-5], p, shutil.which(p) is not None))
    return out


def run(argv, cwd=None):
    r = subprocess.run(argv, capture_output=True, text=True, cwd=cwd)
    if r.returncode:
        raise Refused("%s failed: %s" % (" ".join(argv[:3]), r.stderr.strip()))


def manifests(conf, key=None):
    records = records_dir(conf)
    out = []
    for n in sorted(os.listdir(records)) if os.path.isdir(records) else []:
        p = os.path.join(records, n)
        m, pm = RUNTIME_FILE.match(n), PROJECT_FILE.match(n)
        if n == "shared.manifest":
            out.append(("shared", "", p))
        elif m:
            out.append(("runtime", m.group(1), p))
        elif pm and pm.group(1) == key:
            out.append(("project", pm.group(2), p))
    return out


def state(conf, data, key):
    rows = []
    for kind, name, p in manifests(conf, key):
        read(p)
        rows.append("\t".join(x for x in (kind, name, p) if x))
    rec = os.path.join(conf, "install.json")
    try:
        with open(rec) as f:
            j = json.load(f)
        root = j.get("tool_root")
        if isinstance(root, str) and root:
            src = j.get("source")
            if src not in ("link", "copy"):
                src = "copy" if data and os.path.realpath(root) == os.path.realpath(data) else "link"
            rows.append("record\t%s\t%s" % (root, src))
    except (OSError, ValueError, AttributeError):
        pass
    return rows


def uninstall(conf, files, drop_record, say, kept):
    tidy(conf)
    ms = [read(norm(os.path.abspath(f))) for f in files]      # every one is checked before anything is removed
    for m in ms:
        if m.header.get("kind") == "project":
            refuse_tracked(m.header.get("project"), [p for k, p, _ in m.lines if k in "LCfd"])
    refuse_own(conf, kept, [p for m in ms for p in recorded_there(m)])
    created, tool = set(), tool_copy(conf)
    with before_any_change():
        found = [compare(m, tool) for m in ms]     # before the first change: the skills are compared with the tool copy
    base = save(kept, [p for f in found for p in blind(f)])
    records, going = records_dir(conf), {os.path.basename(m.path) for m in ms}
    if not any(n.endswith(".manifest") and n not in going for n in os.listdir(records)):
        remove_compiled(conf)  # before the last manifest: without one, no later uninstall looks for them
    for m, f in zip(ms, found):
        created |= {p for k, p, _ in m.lines if k == "c"}
        remove(m, say, f, base)
        os.unlink(m.path)
    rec = os.path.join(conf, "install.json")
    if drop_record and os.path.lexists(rec):
        os.unlink(rec)
        say("removed " + rec)
    if os.path.isdir(records) and not any(n.endswith(".manifest") for n in os.listdir(records)):
        for n in os.listdir(records):
            if n.startswith(".") and n.endswith(".tmp"):
                os.unlink(os.path.join(records, n))
        try:
            os.rmdir(records)
            lock = os.path.join(conf, "install.lock")
            if os.path.isfile(lock) and not os.path.islink(lock):
                os.unlink(lock)
        except OSError:
            pass
    # once nothing is left in it: another record, answers or packs keep it
    for d in sorted(created, key=depth, reverse=True):
        if os.path.isdir(d) and not os.path.islink(d):
            try:
                os.rmdir(d)
                say("removed " + d)
            except OSError:
                pass


def excludes(path):
    m = read(path)
    if m.header["kind"] != "project":
        raise Refused("%s is not a project manifest" % path)
    proj = m.header["project"]
    return ["/" + os.path.relpath(p, proj) for k, p, _ in m.lines if k in "LC" and os.path.dirname(p) in m.header["root"]]


def tidy(conf):
    """A temporary manifest is never read as a record."""
    records = records_dir(conf)
    for n in sorted(os.listdir(records)) if os.path.isdir(records) else []:
        if n.startswith(".") and n.endswith(".tmp"):
            os.unlink(os.path.join(records, n))


def record(conf, root, version, source):
    j = {"tool_root": root, "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "version": version, "source": source}
    write_whole(os.path.join(conf, "install.json"), json.dumps(j) + "\n")


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="install_record.py")
    sub = ap.add_subparsers(dest="verb", required=True)
    s = sub.add_parser("state")
    s.add_argument("--conf", required=True)
    s.add_argument("--data", default="")
    s.add_argument("--project-key")
    a = sub.add_parser("apply")
    a.add_argument("--conf", required=True)
    a.add_argument("--force", action="store_true")
    a.add_argument("--kept", required=True, help="STATE/install-kept, where your versions of replaced files are saved")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--from", dest="here", help="with --dry-run: the checkout installed from")
    a.add_argument("--tool", help="with --dry-run: the tool the install runs from")
    a.add_argument("--verbose", action="store_true", help="with --dry-run: list each bytecode file, not their number")
    a.add_argument("--state", help="with --dry-run of a user install: the state directory qargi uses")
    g = sub.add_parser("programs")
    g.add_argument("--definitions", required=True)
    b = sub.add_parser("compile")
    b.add_argument("--conf", required=True)
    b.add_argument("--tool", required=True)
    b.add_argument("--record", action="store_true", help="keep in CONF which files this run wrote")
    u = sub.add_parser("uninstall")
    u.add_argument("--conf", required=True)
    u.add_argument("--kept", required=True, help="as for apply")
    u.add_argument("--drop-record", action="store_true")
    u.add_argument("files", nargs="+")
    e = sub.add_parser("excludes")
    e.add_argument("file")
    r = sub.add_parser("record")
    r.add_argument("--conf", required=True)
    r.add_argument("--tool-root", required=True)
    r.add_argument("--version", required=True)
    r.add_argument("--source", required=True, choices=("link", "copy"))
    o = ap.parse_args(argv)
    conf = norm(os.path.abspath(getattr(o, "conf", None) or "."))
    try:
        if o.verb == "state":
            for row in state(conf, o.data, o.project_key):
                print(row)
        elif o.verb == "apply" and o.dry_run:
            listed = []
            apply(conf, sys.stdin.read(), o.force, norm(os.path.abspath(o.kept)), listed.append)
            more = would_compile(o.here, o.tool)
            if o.here == o.tool and (more or NOT_YET in compiled_record(conf).values()):
                more.append(os.path.join(records_dir(conf), ".compiled"))
            if o.state:                                # a project install records no tool and seeds no packs
                more += [os.path.join(conf, "install.json")] + would_seed(os.path.join(o.here, "packs"), conf, norm(os.path.abspath(o.state)))
            lines = unique(listed + ["would write " + p for p in more])
            for x in lines if o.verbose else summed(lines):
                print(x)
        elif o.verb == "apply":
            apply(conf, sys.stdin.read(), o.force, norm(os.path.abspath(o.kept)))
        elif o.verb == "programs":
            for name, program, found in programs(o.definitions):
                print("%s\t%s\t%s" % (name, program, "yes" if found else "no"))
        elif o.verb == "compile":
            return 0 if compile_tool(conf, o.tool, o.record) else 1
        elif o.verb == "uninstall":
            uninstall(conf, o.files, o.drop_record, told, norm(os.path.abspath(o.kept)))
        elif o.verb == "excludes":
            for x in excludes(norm(os.path.abspath(o.file))):
                print(x)
        elif o.verb == "record":
            record(conf, o.tool_root, o.version, o.source)
    except Refused as e:
        warn(str(e))
        return 1
    except OSError as e:
        warn("install record: %s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

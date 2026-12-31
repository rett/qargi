#!/usr/bin/env python3
"""The per-pack work of `skill check`, `tool check`, `packs check` and `skill|tool list` in one process: hash, approval, review.

  packs_check.py check|list|filter|rows|audit|hash|review|exec|toolmsgs|skillmsgs|stale|toollist ARGUMENTS (called by lib/packs.sh)
  packs_check.py shipped SHIP PACKS   stdin "KIND<TAB>NAME<TAB>COMPAT" lines of the packs of the baseline SHIP; a line for each: "ok HASH OLD" (OLD: the hash of
                                      the copy in the library PACKS, or -), else "no": the caller then asks one by one, for the message
A pack's content hash is its stored approval, so it may not change by a bit. Order follows strcoll, as sort does; an unexpected JSON value goes to jq."""
import hashlib
import json
import locale
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


class _Lazy:
    """Imported at first use: most verbs need only part of the modules."""

    def __init__(self, name):
        self._name, self._mod = name, None

    def __getattr__(self, attr):
        if self._mod is None:
            self._mod = __import__(self._name, fromlist=["x"])
        return getattr(self._mod, attr)


packs_compat = _Lazy("packs_compat")
R = _Lazy("conformance.review")
skill_meta = _Lazy("skill_meta")
subprocess = _Lazy("subprocess")

try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    pass

SECRET_SKILL = (rb"sk-ant-|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY")
SECRET_TOOL = (rb"sk-ant-|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|Bearer [A-Za-z0-9._-]{20,}")
SCRIPT_SUFFIX = (b".sh", b".py", b".js", b".rb")
SKILL_ENTRY = "SKILL.md"            # resources.skills.entry of lib/providers/*.json
SIMPLE = r"[A-Za-z0-9._-]*"
POLICY_WORDS = ("always_allow", "always_ask", "auto")
UNATTENDED = ("always_allow", "auto")                             # a tool under one of these runs with nobody asked
TOOL_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\Z")
VAULT_ID = r"vlt_[A-Za-z0-9]+$"
MISSING = object()
BAD = object()

# the server's own tool names; no blank, quote or wildcard, since the name goes into a permission rule and into the lines a person approves
TOOL_KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,127}\Z")
# a word that STARTS with a write word makes a tool write-like, wherever it stands (deleteall, sendmail); READ_ALIKE lists the ordinary exceptions. When in doubt
# it counts: a tool taken for a write is asked about, one taken for a read is not
WRITE_WORDS = ("create", "update", "delete", "remove", "post", "push", "write", "merge", "send", "set", "add", "edit", "close", "comment")
READ_ALIKE = frozenset(("settings", "setting", "address", "addresses", "postal", "postcode", "postcodes", "additional", "closest"))
NAME_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
CAPITALS = re.compile(r"[A-Z]{2,}(?=[a-z])")                      # HTTPPost is HTTP and Post, DELETEitem is DELETE and item: both readings are tried


def name_words(name):
    if not isinstance(name, str):
        return []
    return [w.lower() for w in NAME_WORD.findall(name) + CAPITALS.findall(name)]


def write_like(name):
    return any(w.startswith(WRITE_WORDS) and w not in READ_ALIKE for w in name_words(name))


def shown_key(k):
    """A newline or a quote in a bad key stays on its line."""
    return k if isinstance(k, str) and TOOL_KEY.match(k) else json.dumps(k, ensure_ascii=True)


# tool_list, {"sha256", "tools": {name: hint}}, is part of the content hash. A tool the listing names without readOnlyHint is a write, one with
# destructiveHint is destructive whatever else is said; one it does not name has no entry
HINTS = ("read-only", "write", "destructive")
MAX_LISTING = 4 * 1024 * 1024
SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class ListingError(Exception):
    pass


def listing_problem(tl):
    """None when nothing is."""
    if not isinstance(tl, dict) or set(tl) != {"sha256", "tools"}:
        return "it is not an object with sha256 and tools"
    if not isinstance(tl["sha256"], str) or not SHA256.match(tl["sha256"]):
        return "its sha256 is not the sha256 of a file"
    if not isinstance(tl["tools"], dict) or not all(TOOL_KEY.match(k) and isinstance(v, str) and v in HINTS for k, v in tl["tools"].items()):
        return "its tools is not a map of tool names to read-only, write or destructive"
    return None


def parse_tool_list(text):
    """None for no text, BAD when it is not what this file writes."""
    if not text.strip():
        return None
    try:
        v = json.loads(text)
    except (ValueError, RecursionError):
        return BAD
    return v if listing_problem(v) is None else BAD


def read_listing(path, pack):
    """(tool_list, notes). Takes a tools/list result or the JSON-RPC response that holds it."""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_LISTING + 1)
    except OSError as e:
        raise ListingError("the tool listing %s cannot be read (%s)" % (path, e.strerror or type(e).__name__))
    if len(raw) > MAX_LISTING:
        raise ListingError("the tool listing %s is larger than %d bytes" % (path, MAX_LISTING))
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ListingError("the tool listing %s is not JSON" % path)
    if isinstance(doc, dict) and "tools" not in doc and isinstance(doc.get("result"), dict):
        doc = doc["result"]
    tools = doc.get("tools") if isinstance(doc, dict) else None
    if not isinstance(tools, list):
        raise ListingError("the tool listing %s is not an MCP tools/list result: an object with a tools list, or the response that holds one as result" % path)
    hints = {}
    for i, t in enumerate(tools):
        name = t.get("name") if isinstance(t, dict) else None
        if not isinstance(name, str) or not name:
            raise ListingError("the tool listing %s: tools[%d] has no name" % (path, i))
        if name in hints:
            raise ListingError("the tool listing %s names the tool %s twice" % (path, shown_key(name)))
        ann = t["annotations"] if isinstance(t.get("annotations"), dict) else {}
        hints[name] = "destructive" if ann.get("destructiveHint") is True else "read-only" if ann.get("readOnlyHint") is True else "write"
    d = read_tool(pack)
    keys = [k for k in d["tools"] if TOOL_KEY.match(k)] if isinstance(d, dict) and isinstance(d.get("tools"), dict) else []
    notes = []
    if isinstance(doc.get("nextCursor"), str) and doc["nextCursor"]:
        notes.append("the tool listing has a nextCursor: it is one page of the server's tools, and a tool on another page counts as not listed")
    return {"sha256": hashlib.sha256(raw).hexdigest(), "tools": {k: hints[k] for k in keys if k in hints}}, notes


JQ_TOOLS_LINE = r'"tools: " + ((.tools // {}) | to_entries | map(.key + "=" + (.value|tostring)) | join(", "))'
JQ_VAULT = r'(.vault_ids // []) | all(test("^vlt_[A-Za-z0-9]+$"))'


# flushed before anything goes to stderr, so that the two come out in order
def out(text):
    sys.stdout.write(text)


def warn(text):
    sys.stdout.flush()
    sys.stderr.write(text)
    sys.stderr.flush()


def coll(b):
    try:
        return (locale.strxfrm(b.decode("utf-8")), b)
    except (UnicodeDecodeError, ValueError, OSError):
        return (locale.strxfrm(b.decode("utf-8", "replace")), b)


def to_b(p):
    return os.fsencode(p)


def to_s(b):
    return b.decode("utf-8", "surrogateescape")


def jq(args, path=None, text=None):
    """(status, stdout without trailing newlines)."""
    cmd = ["jq"] + list(args) + ([path] if path is not None else [])
    try:
        p = subprocess.run(cmd, input=None if text is None else text.encode("utf-8", "surrogateescape"), stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, check=False)
    except OSError:
        return 127, ""
    return p.returncode, to_s(p.stdout).rstrip("\n")


def item_path(packs, kind, name):
    if kind == "medium":
        return os.path.join(packs, "media", name)
    if kind == "generator":
        return os.path.join(packs, "generators", name)
    return os.path.join(packs, "skills", name) if kind == "skill" else os.path.join(packs, "tools", name + ".json")


def record_of(p):
    if os.path.isdir(p):
        return os.path.join(p, ".pack.json")
    return (p[:-5] if p.endswith(".json") else p) + ".pack.json"


def _record(p):
    """MISSING when it cannot be read, BAD when it is not one clean JSON document."""
    try:
        with open(record_of(p), "rb") as f:
            raw = f.read()
    except OSError:
        return MISSING
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return BAD


def compat_of(p):
    """Compact sorted JSON, empty when there is none."""
    return compat_from(_record(p), lambda args: jq(args, record_of(p)))


def compat_from(d, ask):
    """d as _record returns it; ask(jq arguments) runs jq on the record's text. For lib/packs_manifest.py, which reads the record once."""
    if d is MISSING:
        return ""
    if isinstance(d, dict):
        v = d.get("compatible_providers")
        if v is None:
            return ""
        if isinstance(v, list) and all(isinstance(x, str) and re.fullmatch(SIMPLE, x) for x in v):
            return json.dumps(sorted(set(v)), separators=(",", ":"))
    return ask(["-cS", '.compatible_providers | select(. != null) | if type == "array" then unique else . end'])[1]


def approved_of(p):
    """Empty when there is none."""
    return approved_from(_record(p), lambda args: jq(args, record_of(p)))


def approved_from(d, ask):
    if d is MISSING:
        return ""
    if isinstance(d, dict):
        v = d.get("sha256")
        if v is None or v is False:
            return ""
        if isinstance(v, str):
            return v.rstrip("\n")
    return ask(["-r", '.sha256 // ""'])[1]


def tool_list_text(p):
    """The exact text the content hash covers; empty when there is none."""
    if os.path.isdir(p):
        return ""
    return tool_list_from(_record(p), lambda args: jq(args, record_of(p)))


def tool_list_from(d, ask):
    if d is MISSING:
        return ""
    if isinstance(d, dict):
        v = d.get("tool_list")
        if v is None:
            return ""
        if listing_problem(v) is None:               # names and words are ASCII, so this is the text `jq -cS` prints
            return json.dumps(v, sort_keys=True, separators=(",", ":"))
    return ask(["-cS", ".tool_list | select(. != null)"])[1]


def tool_list_of(p):
    """None when there is none, BAD when it is malformed."""
    return parse_tool_list(tool_list_text(p))


def walk(root):
    """In the order `find` lists them, nothing followed: [relative path (bytes), lstat, number of entries of a readable directory]."""
    res = []

    def opened(path):
        try:
            with os.scandir(path) as it:
                return list(it)
        except OSError:
            return None
    top = opened(root)
    if top is None:
        return res
    stack = [(iter(top), b"")]
    while stack:
        it, prefix = stack[-1]
        e = next(it, None)
        if e is None:
            stack.pop()
            continue
        rel = prefix + e.name
        try:
            st = e.stat(follow_symlinks=False)
        except OSError:
            continue
        rec = [rel, st, None]
        res.append(rec)
        if stat.S_ISDIR(st.st_mode):
            kids = opened(e.path)
            if kids is not None:
                rec[2] = len(kids)
                stack.append((iter(kids), rel + b"/"))
    return res


def nested_skill_md(rels):
    """The one rule for import, seal, review, render and snapshot: a client lists a SKILL.md below the top folder as a skill of its own, and a case-insensitive
one opens skill.md for it, so either would show a skill that no qargi list names."""
    want = SKILL_ENTRY.casefold()
    found = []
    for r in rels:
        s = to_s(r) if isinstance(r, bytes) else r
        if s != SKILL_ENTRY and s.rsplit("/", 1)[-1].casefold() == want:
            found.append(s)
    return sorted(found, key=lambda s: s.encode("utf-8", "surrogateescape"))


def nested_skill_md_at(root):
    return nested_skill_md(r for r, st, _ in walk(to_b(root)) if not stat.S_ISDIR(st.st_mode))


def nested_skill_text(found):
    """The path-list field of the refusal skill-md-nested: comma-separated, a comma in a path as %2C."""
    return ",".join(re.sub(r"[\x00-\x1f\x7f]", "?", esc(s).replace(",", "%2C"))[:200] for s in found)


def kind_char(mode):
    for test, c in ((stat.S_ISREG, b"f"), (stat.S_ISDIR, b"d"), (stat.S_ISLNK, b"l"), (stat.S_ISFIFO, b"p"), (stat.S_ISSOCK, b"s"),
                    (stat.S_ISBLK, b"b"), (stat.S_ISCHR, b"c")):
        if test(mode):
            return c
    return b"U"


def sha256sum_name(name):
    """(escaped, name): sha256sum escapes a backslash and a line break, and starts the line with a backslash."""
    if b"\\" in name or b"\n" in name or b"\r" in name:
        return True, name.replace(b"\\", b"\\\\").replace(b"\n", b"\\n").replace(b"\r", b"\\r")
    return False, name


def content_hash(p, quiet=True, compat=None, bind_exec=None):
    """compat, bind_exec: hash as a new approval would, instead of by the pack's record."""
    pb = to_b(p)
    if os.path.isdir(p):
        recs = walk(pb)
        names = sorted((b"./" + r for r, st, _ in recs if stat.S_ISREG(st.st_mode) and r != b".pack.json"), key=coll)
        lines = []
        for name in names:
            try:
                with open(os.path.join(pb, name[2:]), "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
            except OSError as e:
                if not quiet:
                    warn("sha256sum: %s: %s\n" % (to_s(name), os.strerror(e.errno or 0)))
                continue
            esc, shown = sha256sum_name(name)
            lines.append((b"\\" if esc else b"") + digest.encode() + b"  " + shown + b"\n")
        if not names:                      # the stored hashes come from xargs, which ran sha256sum once on empty input when there was no file
            lines.append(hashlib.sha256(b"").hexdigest().encode() + b"  -\n")
        h = hashlib.sha256(b"".join(lines)).hexdigest()[:16]
        odd = []
        for r, st, kids in recs:
            if r == b".pack.json":
                continue
            c = kind_char(st.st_mode)
            if (c not in (b"f", b"d")) or (c == b"d" and kids == 0) or (c == b"f" and st.st_nlink > 1):
                target = os.readlink(os.path.join(pb, r)) if c == b"l" else b""
                odd.append(c + b" " + str(st.st_nlink).encode() + b" " + r + b" -> " + target)
        x = b"".join(o + b"\n" for o in sorted(odd)).rstrip(b"\n")
        if x:
            h = hashlib.sha256(h.encode() + b"\nnon-regular entries\n" + x + b"\n").hexdigest()[:16]
    else:
        try:
            with open(pb, "rb") as f:
                h = hashlib.sha256(f.read()).hexdigest()[:16]
        except OSError:
            h = ""
    c = compat_of(p) if compat is None else compat
    if c:
        h = hashlib.sha256(("%s\ncompatible_providers=%s\n" % (h, c)).encode("utf-8", "surrogateescape")).hexdigest()[:16]
    t = tool_list_text(p)                            # a pack with no tool_list keeps the hash without it
    if t:
        h = hashlib.sha256(("%s\ntool_list=%s\n" % (h, t)).encode("utf-8", "surrogateescape")).hexdigest()[:16]
    if exec_bound(p) if bind_exec is None else bind_exec:  # the empty list too: an approval that binds the bit never hashes as one that does not
        h = hashlib.sha256(("%s\nexec=%s\n" % (h, json.dumps(exec_files(p), separators=(",", ":")))).encode("utf-8")).hexdigest()[:16]
    return h


# the executable bit decides what counts as a script and the delivered mode, so an approval binds it (`exec`). A record without the field was approved without it
# and is only noted (exec-unbound); a record that lost the field no longer matches its approval, which is drift
def exec_files(p):
    """Sorted by their bytes, no locale; [] for a tool pack."""
    if not os.path.isdir(p):
        return []
    return [to_s(r) for r in sorted(r for r, st, _ in walk(to_b(p)) if stat.S_ISREG(st.st_mode) and r != b".pack.json" and st.st_mode & 0o111)]


def exec_bound(p):
    d = _record(p)
    return isinstance(d, dict) and "exec" in d


# the cloud skills API answers 400 to such a skill, and only at the upload, after the plan was approved
RULES_FILE = os.path.join(os.path.dirname(HERE), "packs", "skill-rules.json")
_rules = []


def field_rules():
    """(field, compiled pattern, what) rows; ValueError when the file is malformed."""
    if not _rules:
        try:
            with open(RULES_FILE, encoding="utf-8") as f:
                doc = json.load(f)
            rows = [(r["field"], re.compile(r["pattern"], re.I), r["what"]) for r in doc["rules"]]
            if doc["schema"] != 1 or not rows or any(f not in FRONT_FIELDS or not isinstance(w, str) for f, _, w in rows):
                raise ValueError("not schema 1 with rules on name or description")
        except (OSError, ValueError, KeyError, TypeError, re.error) as e:
            raise ValueError("%s: %s" % (RULES_FILE, e))
        _rules.extend(rows)
    return _rules


FRONT_FIELDS = ("name", "description")


def front_fields(text):
    """As the file writes them: the first key of a name wins. An unclosed front matter ends with the file."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    found, key = {}, None
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        m = re.match(r"^([A-Za-z_-]+)[ \t]*:[ \t]*(.*)$", ln)
        if m:
            key = m.group(1) if m.group(1) in FRONT_FIELDS and m.group(1) not in found else None
            if key:
                found[key] = m.group(2).strip()
        elif key and ln[:1] in (" ", "\t"):
            found[key] += " " + ln.strip()
        else:
            key = None
    out_ = {}
    for k, v in found.items():
        v = re.sub(r"^[>|][+-]?[ \t]*", "", v) if v[:1] in (">", "|") else v
        out_[k] = v.strip().strip("'\"")
    return out_


def skill_field_msgs(text):
    try:
        rules = field_rules()
    except ValueError as e:                  # a review that cannot read its rules fails: a skill the API refuses must not pass for want of them
        return ["FAIL: the rules for the front matter of a skill could not be read (%s)" % R.vis(str(e)).rstrip("\n")]
    fields = front_fields(text)
    return ["FAIL: SKILL.md %s holds %s, which the cloud skills API refuses (the upload would fail with a 400)" % (f, what)
            for f, pat, what in rules if f in fields and pat.search(fields[f])]


def stale(shipped, packs):
    """Reads only; the library is changed by `packs seed` and `skill remove`."""
    try:
        with open(os.path.join(shipped, "baseline.json"), encoding="utf-8") as f:
            entries = json.load(f)["packs"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    lines = []
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict) or e.get("kind") != "skill" or not isinstance(e.get("name"), str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", e["name"]):
            continue
        n, c = e["name"], e.get("compatible_providers")
        mine, theirs = item_path(packs, "skill", n), os.path.join(shipped, "skills", n)
        if not isinstance(c, list) or not all(isinstance(x, str) and re.fullmatch(SIMPLE, x) for x in c):
            continue
        if not os.path.isdir(mine) or os.path.islink(mine) or not os.path.isfile(os.path.join(theirs, "SKILL.md")) or os.path.exists(item_path(packs, "tool", n)):
            continue
        # hashed as the copy's record hashes it, with the executable files when that record binds them
        want = content_hash(theirs, compat=json.dumps(sorted(set(c)), separators=(",", ":")), bind_exec=exec_bound(mine))
        have = content_hash(mine)
        if have == want:
            continue
        rec = _record(mine)
        untouched = isinstance(rec, dict) and str(rec.get("source", "")).startswith("qargi-baseline") and rec.get("sha256") == have and rec.get("shipped") == have
        if untouched:
            how = "it is an older shipped copy; to replace it with the shipped text: qargi packs seed (a plan, then --approved)"
        else:
            how = ("it was edited, or the name is your own pack; to take the shipped text instead: qargi skill unlink %s (at each scope it is linked), "
                   "qargi skill remove %s, then qargi packs seed" % (n, n))
        lines.append("stale skill %s: the library copy (content %s) differs from the shipped one (content %s); %s" % (n, have, want, how))
    return lines


def cmdsub(text):
    return text.rstrip("\n")


def esc(text):
    """An untrusted field stays on its line: control, escape and bidi characters and newlines are written out."""
    return R.vis(text).replace("\n", "\\n")


def find_lines(rels):
    return ["  " + esc(to_s(r)) for r in rels]


def policy_text(p):
    try:
        found = R.policy(p) if os.path.isdir(p) else R._policy_file(p, "the tool file")
    except Exception as e:           # as the script would: a traceback is a failure
        return 1, "Traceback: %s: %s" % (type(e).__name__, e)
    text = "".join("FAIL: %s\n" % esc(m) for m in found)
    return (1 if found else 0), text


def declared_of(c):
    try:
        return json.loads(c) if c.strip() else None
    except (ValueError, RecursionError):
        return "not JSON"


def readable(path):
    try:
        with open(path, "rb"):
            return True
    except OSError:
        return False


def regular_files(root, root_link=False):
    """As `find` counts, which does not enter a symbolic link given as root."""
    if root_link:
        return 0, 0
    n = size = 0
    for r, st, _ in walk(to_b(root)):
        if stat.S_ISREG(st.st_mode) and r != b".pack.json":
            n += r.count(b"\n") + 1                       # wc -l counts lines: a name with a newline is more than one
            try:
                with open(os.path.join(to_b(root), r), "rb") as f:
                    size += len(f.read())
            except OSError:
                pass
    return n, size


def secret_in(root, pattern):
    """The record is searched too."""
    pb = to_b(root)
    if os.path.isfile(pb):
        files = [pb]
    else:
        files = [os.path.join(pb, r) for r, st, _ in walk(pb) if stat.S_ISREG(st.st_mode)]
    for f in files:
        try:
            with open(f, "rb") as fh:
                if re.search(pattern, fh.read()):
                    return True
        except OSError:
            pass
    return False


def skill_review(p, c, name=None):
    """(lines, status). name: the pack's name when p is a staged copy."""
    o = []
    rc = 0
    pb = to_b(p)
    skill_md = os.path.join(pb, b"SKILL.md")
    if not os.path.isfile(skill_md):
        return "FAIL: no SKILL.md\n", 1
    try:
        with open(skill_md, "rb") as f:
            data = f.read()
    except OSError:
        data = None
    first = data.split(b"\n", 1)[0] if data is not None else None
    if first != b"---":
        o.append("FAIL: SKILL.md has no front matter\n")
        rc = 1
    text = data.decode("utf-8", "surrogateescape") if data is not None else ""
    if not re.search(r"^name: *[a-z0-9]", text, re.M):
        o.append("FAIL: SKILL.md front matter has no name\n")
        rc = 1
    if not re.search(r"^description: *[^< \n\ud800-\udfff]", text, re.M):
        o.append("FAIL: SKILL.md front matter has no real description\n")
        rc = 1
    for m in skill_field_msgs(text):
        o.append(m + "\n")
        rc = 1
    for m in meta_lines(p, os.path.basename(os.path.abspath(p)) if name is None else name):
        o.append(esc(m) + "\n")
        if m.startswith("FAIL"):
            rc = 1
    prc, pol = policy_text(p)
    if prc:
        o.append(cmdsub(pol) + "\n")
        rc = 1
    n, size = regular_files(p, os.path.islink(p))
    nested = sorted(find_lines(r for r, st, _ in walk(pb) if r.count(b"/") >= 1 and os.path.basename(r) == b".pack.json"), key=lambda s: coll(s.encode("utf-8", "surrogateescape")))
    nested = cmdsub("\n".join(nested))
    if nested:
        o.append("FAIL: .pack.json is qargi's own record and only the top level of a library pack holds it; remove or rename these:\n")
        o.append(nested + "\n")
        rc = 1
    for r in nested_skill_md_at(p):
        o.append("FAIL: [skill-md-nested] %s: a skill pack holds one SKILL.md, at its top folder; a client would list this one as a skill that "
                 "no qargi list names: remove or rename it\n" % esc(r))
        rc = 1
    o.append("files: %d, %d bytes\n" % (n, size))
    if not (n <= 100 and size <= 2000000):
        o.append("FAIL: more than 100 files or 2 MB\n")
        rc = 1
    recs = walk(pb)
    listed = sorted(find_lines(r for r, st, _ in recs if stat.S_ISREG(st.st_mode) and r != b".pack.json"), key=lambda s: coll(s.encode("utf-8", "surrogateescape")))[:40]
    if listed:
        o.append("\n".join(listed) + "\n")
    scripts = find_lines(r for r, st, _ in recs if stat.S_ISREG(st.st_mode) and r != b".pack.json"
                         and (st.st_mode & 0o111 or os.path.basename(r).endswith(SCRIPT_SUFFIX)))
    scripts = cmdsub("\n".join(scripts))
    if scripts:
        o.append("executable or script files (the agent may run these):\n")
        o.append(scripts + "\n")
    details = script_details(pb, recs)
    if details:
        o.append("script files (sha256, lines):\n")
        o.append("\n".join(details) + "\n")
    x = exec_files(p)
    if x:
        o.append("executable files (delivered with mode 755):\n")
        o.append("".join("  %s\n" % esc(f) for f in x))
    urls = urls_mentioned(p)
    if urls:
        o.append("URLs mentioned:\n")
        o.append("".join("  %s\n" % esc(u) for u in urls))
    net = network_mentioned(p)
    if net:
        o.append("network commands mentioned:\n")
        o.append("".join("  %s\n" % esc(ln) for ln in net))
    if secret_in(p, SECRET_SKILL):
        o.append("FAIL: looks like a secret\n")
        rc = 1
    return "".join(o), rc


# as grep -r prints: nothing of a file with a NUL byte, no output line that is not UTF-8
URL_RE = re.compile(rb"https?://[A-Za-z0-9._~:/?#@!$&*+,;=%-]+")
NET_RE = re.compile(r"\b(curl|wget|ssh|scp|nc|ncat)\b")
MAX_URLS, MAX_NET, NET_CUT = 15, 8, 150


def grep_texts(p):
    """[(path, bytes)] in the directory's order."""
    pb = to_b(p)
    if os.path.isdir(p):
        items = [(pb + b"/" + r, os.path.join(pb, r)) for r, st, _ in walk(pb) if stat.S_ISREG(st.st_mode)]
    else:
        items = [(pb, pb)]
    res = []
    for shown, path in items:
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            continue
        if b"\0" not in data:
            res.append((shown, data))
    return res


def urls_mentioned(p):
    found = {u for _, data in grep_texts(p) for u in URL_RE.findall(data)}
    return [to_s(u) for u in sorted(found, key=coll)[:MAX_URLS]]


def network_mentioned(p):
    res = []
    for shown, data in grep_texts(p):
        lines = data.split(b"\n")
        if lines and lines[-1] == b"":
            lines.pop()
        for n, line in enumerate(lines, 1):
            try:
                text = line.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if NET_RE.search(text):
                res.append((to_s(shown) + ":%d:" % n + text)[:NET_CUT])
                if len(res) == MAX_NET:
                    return res
    return res


def script_details(pb, recs):
    res = []
    for r in sorted(r for r, st, _ in recs if stat.S_ISREG(st.st_mode) and r != b".pack.json"
                    and (st.st_mode & 0o111 or os.path.basename(r).endswith(SCRIPT_SUFFIX))):
        try:
            with open(os.path.join(pb, r), "rb") as f:
                data = f.read()
        except OSError:
            continue
        lines = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
        res.append("  %s  sha256 %s  %d line%s" % (esc(to_s(r)), hashlib.sha256(data).hexdigest(), lines, "" if lines == 1 else "s"))
    return res


# the review says these two itself. The rules of packs/skill-rules.json are applied here again, to the value a YAML reader decodes
META_SAID = ("no-front-matter", "size")


def meta_lines(p, name):
    try:
        found = skill_meta.check(p, name)
    except Exception as e:                   # a review that cannot read the front matter fails
        return ["FAIL: [skill-meta-invalid] the front matter of SKILL.md could not be read (%s: %s)" % (type(e).__name__, e)]
    res = []
    for f in found:
        if f["rule"] in META_SAID:
            continue
        where = f["file"] if f["line"] is None else "%s line %d" % (f["file"], f["line"])
        if f["severity"] == "fail":
            res.append("FAIL: [skill-meta-invalid] %s breaks %s: %s" % (where, f["rule"], f["text"]))
        else:
            res.append("NOTE: %s, %s: %s" % (where, f["rule"], f["text"]))
    return res


def tool_msgs(d, tl=None):
    """One line each: FAIL fails the review, NOTE is for the person who approves. tl: the tool_list, or BAD."""
    if not isinstance(d, dict):
        return ["FAIL: not a JSON object: a tool pack is one object with name, url and tools"]
    msgs = []
    name = d.get("name")
    if not isinstance(name, str) or not TOOL_NAME.match(name):
        msgs.append("FAIL: name: lower-case letters, digits, -")
    url = d.get("url")
    if not isinstance(url, str) or not url.startswith("https://") or re.search(r"example\.invalid|OWNER|<", url):
        msgs.append("FAIL: url: a real https URL")
    tools = d.get("tools")
    if not isinstance(tools, dict) or len(tools) == 0:
        msgs.append("FAIL: tools: an explicit allowlist of tool names with a policy each")
        return msgs
    named = [k for k in tools if TOOL_KEY.match(k)]
    for k in tools:
        if not TOOL_KEY.match(k):
            msgs.append("FAIL: tools.%s: not a tool name (letters, digits, _ . - /, at most 128 characters, no blank)" % shown_key(k))
    for k in named:
        if not (isinstance(tools[k], str) and tools[k] in POLICY_WORDS):
            msgs.append("FAIL: tools." + k + ": policy must be always_allow, always_ask or auto")
    for k in named:
        if write_like(k) and tools[k] in UNATTENDED and d.get("write_ok") is not True:
            msgs.append("FAIL: tools." + k + ": a write-like tool may not run unattended (use always_ask) unless write_ok is true on the pack, on purpose")
    if tl is BAD:
        msgs.append("FAIL: tool_list: what the pack's record keeps of the server's tool listing is not what qargi wrote; seal the pack again with --tool-list FILE")
    elif tl is not None:
        hints = tl["tools"]
        for k in named:                              # a tool the name check failed is not failed twice
            if tools[k] in UNATTENDED and hints.get(k) != "read-only" and d.get("write_ok") is not True and not write_like(k):
                msgs.append("FAIL: tools." + k + ": the server's tool listing does not mark it read-only (readOnlyHint), so it may not run unattended "
                            "(use always_ask) unless write_ok is true on the pack, on purpose")
        for k in named:
            if hints.get(k) == "destructive":
                msgs.append("NOTE: tools." + k + ": the server's tool listing marks it destructive (destructiveHint)")
        for k in named:
            if k not in hints:
                msgs.append("NOTE: tools." + k + ": not in the server's tool listing")
        msgs.append("NOTE: tool listing %s: it marks %d of the pack's %d tools read-only" % (tl["sha256"][:16], sum(1 for k in named if hints.get(k) == "read-only"), len(named)))
    return msgs


def read_tool(p):
    """BAD when it cannot be read as one JSON value."""
    try:
        with open(p, "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return BAD


def shown_value(v):
    return esc(v) if isinstance(v, str) else json.dumps(v, ensure_ascii=True)


def vault_id(x):
    return isinstance(x, str) and re.fullmatch(r"vlt_[A-Za-z0-9]+", x) is not None


def tool_facts(d, tl):
    """A binding that is not a vault id may be a credential in the wrong field: only its index is printed."""
    v = d.get("vault_ids")
    if v is None or v is False or v == []:
        bindings = "none"
    elif isinstance(v, list):
        bindings = ", ".join(x if vault_id(x) else "#%d (not a vault id; its value is not shown)" % i for i, x in enumerate(v, 1))
    else:
        bindings = "not a list of vault ids (its value is not shown)"
    if tl is None:
        listing = "none recorded"
    elif tl is BAD:
        listing = "not what qargi wrote"
    else:
        listing = "recorded (%s, %d tools)" % (tl["sha256"][:16], len(tl["tools"]))
    return ["endpoint: %s" % shown_value(d.get("url")), "vault bindings: %s" % bindings, "tool listing: %s" % listing]


def origin_of(p):
    """None without the field, `unknown` when malformed, `restored` when an import marked it so: nobody here confirmed that origin."""
    d = _record(p)
    if not isinstance(d, dict) or "origin" not in d:
        return None
    o = d["origin"]
    if not (isinstance(o, dict) and isinstance(o.get("type"), str) and o["type"]):
        return "unknown"
    return "restored" if o.get("restored") else o["type"]


def tool_pack_name(p, d):
    n = d.get("name")
    return n if isinstance(n, str) and TOOL_NAME.match(n) else os.path.basename(p)[:-5] if p.endswith(".json") else os.path.basename(p)


def unlisted_msgs(d, tl, origin, name):
    """Somebody must have seen what the server offers, unless the owner made the pack; a record without an origin is no exception."""
    tools = d.get("tools")
    if tl is not None or not isinstance(tools, dict) or origin == "created":
        return []
    shown = "not recorded" if origin is None else esc(origin)
    return ["FAIL: [tool-unlisted-unattended] tools.%s: its policy is %s, the pack's origin is %s and no tool listing is recorded; record it with "
            "qargi tool seal %s --tool-list FILE, or set the policy to always_ask" % (k, tools[k], shown, esc(name))
            for k in tools if TOOL_KEY.match(k) and tools[k] in UNATTENDED]


def tool_review(p, c, tl=MISSING, origin=MISSING, name=None):
    """tl None: none, BAD: malformed; origin None: none recorded. Left out, both come from the record."""
    o = []
    rc = 0
    if tl is MISSING:
        tl = tool_list_of(p)
    prc, pol = policy_text(p)
    if prc:
        o.append(cmdsub(pol) + "\n")
        rc = 1
    d = read_tool(p)
    if not isinstance(d, dict):                      # jq -e decides the cases that are not an object
        if jq(["-e", "."], p)[0] != 0:
            o.append("FAIL: not valid JSON\n")
            return "".join(o), 1
    msgs = tool_msgs(d, tl)
    if msgs:
        o.append("".join(esc(m) + "\n" for m in msgs))
        if any(m.startswith("FAIL") for m in msgs):
            rc = 1
    wo = d.get("write_ok") if isinstance(d, dict) else MISSING
    if wo is True or wo == "true":
        o.append("NOTE: write_ok is set: write-like tools may run unattended\n")
    if isinstance(d, dict) and isinstance(d.get("tools"), dict) and all(isinstance(v, str) and isinstance(k, str) for k, v in d["tools"].items()):
        line = "tools: " + ", ".join("%s=%s" % (esc(k), esc(v)) for k, v in d["tools"].items())
    else:
        line = esc(jq(["-r", JQ_TOOLS_LINE], p)[1])
    if line:
        o.append(line + "\n")
    if isinstance(d, dict):
        o.append("".join(ln + "\n" for ln in tool_facts(d, tl)))
        unlisted = unlisted_msgs(d, tl, origin_of(p) if origin is MISSING else origin, name or tool_pack_name(p, d))
        if unlisted:
            o.append("\n".join(unlisted) + "\n")
            if any(m.startswith("FAIL") for m in unlisted):
                rc = 1
    vault_ok = None
    if isinstance(d, dict):
        v = d.get("vault_ids")
        if v is None or v is False:
            vault_ok = True
        elif isinstance(v, list) and all(isinstance(x, str) and "\n" not in x for x in v):
            vault_ok = all(re.match(VAULT_ID, x) for x in v)
    if vault_ok is None:
        vault_ok = jq(["-e", JQ_VAULT], p)[0] == 0
    if not vault_ok:
        o.append("FAIL: vault_ids must be vault ids (vlt_...), never secrets\n")
        rc = 1
    if secret_in(p, SECRET_TOOL):
        o.append("FAIL: looks like a secret (credentials belong in a vault)\n")
        rc = 1
    return "".join(o), rc


def review(kind, p, c=None, tl=MISSING, name=None, origin=MISSING):
    """(text, status): the canonical review, for every path that takes a pack in or delivers it. Arguments left out come from the pack's record; name is needed when
p is a staged copy."""
    if c is None:
        c = compat_of(p)
    declared = declared_of(c)
    bad = packs_compat.problem(declared)
    if bad:
        head, rc = "FAIL: compatible_providers: %s\n" % esc(bad), 1
    else:
        head, rc = "compatible_providers: %s\n" % ", ".join(declared), 0
    if kind == "medium":
        body, brc = medium_review(p, name)
    elif kind == "generator":
        body, brc = generator_review(p, name)
    else:
        body, brc = skill_review(p, c, name) if kind == "skill" else tool_review(p, c, tl, origin, name)
    return head + body, 1 if (rc or brc) else 0


def medium_review(p, name=None):
    import medium
    found, _ = medium.lint(p, os.path.basename(os.path.abspath(p)) if name is None else name)
    o = ["FAIL: [medium-invalid] %s [%s] %s\n" % (esc(f["file"]), f["rule"], esc(f["text"])) for f in found]
    n, size = regular_files(p, os.path.islink(p))
    o.append("files: %d, %d bytes\n" % (n, size))
    x = exec_files(p)
    if x:
        o.append("executable files (the checks it runs, with no network):\n")
        o.append("".join("  %s\n" % esc(f) for f in x))
    return "".join(o), 1 if found else 0


def generator_review(p, name=None):
    import generator
    found, _ = generator.lint(p, os.path.basename(os.path.abspath(p)) if name is None else name)
    o = ["FAIL: [generator-invalid] %s [%s] %s\n" % (esc(f["file"]), f["rule"], esc(f["text"])) for f in found]
    n, size = regular_files(p, os.path.islink(p))
    o.append("files: %d, %d bytes\n" % (n, size))
    return "".join(o), 1 if found else 0


def check(kind, packs, names):
    rc = 0
    for n in names:
        e = esc("%s:%s" % (kind, n))
        p = item_path(packs, kind, n)
        if not os.path.exists(p):
            out("FAIL %s: linked but not in the library\n" % e)
            rc = 1
            continue
        want = approved_of(p)
        have = content_hash(p, quiet=False)
        approved = False
        if not want:                                 # nothing proves that what the pack holds is what was reviewed
            out("FAIL %s: [library-unapproved] no approval is recorded; review it and approve it: qargi %s seal %s\n" % (e, kind, esc(n)))
        elif want != have:
            out("FAIL %s: content changed since it was approved (drift: %s -> %s); review it and re-import\n" % (e, esc(want), have))
        else:
            approved = True
        if not approved:
            rc = 1
        text, brc = review(kind, p)
        if brc == 0:
            if approved:                             # only when approval and review both pass
                out("ok   %s\n" % e)
        else:
            for ln in cmdsub(text).split("\n"):
                if ln.startswith("FAIL"):
                    out("%s: %s\n" % (e, ln))
            rc = 1
        x = [] if exec_bound(p) or not approved else exec_files(p)
        if x:                                        # its modes are delivered as the library has them
            shown = ", ".join(esc(f) for f in x[:3]) + (", +%d" % (len(x) - 3) if len(x) > 3 else "")
            out("NOTE %s: exec-unbound: the approval does not cover which files are executable (%s); seal it to bind them: qargi %s seal %s\n"
                % (e, shown, kind, esc(n)))
    return rc


def cl_of(c):
    text = c if c else "null"
    try:
        v = json.loads(text)
    except (ValueError, RecursionError):
        v = BAD
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return ", ".join(v)
    if v is None:
        return "NOT DECLARED"
    if v is not BAD and not isinstance(v, list):
        return "invalid"
    st, res = jq(["-r", 'if type == "array" then join(", ") elif . == null then "NOT DECLARED" else "invalid" end'], text=text)
    return res if st == 0 else "invalid"


def links_of(links_file, key):
    def unset(v):
        return v is None or v is False
    try:
        with open(links_file, "rb") as f:
            items = json.loads(f.read().decode("utf-8"))["links"]
        plain = isinstance(items, list) and all(isinstance(x, dict) for x in items) and all(
            isinstance(x.get("scope"), str) and all(unset(x.get(f)) or isinstance(x.get(f), str) for f in ("project", "role"))
            for x in items if x.get("pack") == key)
    except (OSError, ValueError, RecursionError, KeyError, TypeError):
        plain = False
    if not plain:
        return jq(["-r", "--arg", "k", key, '[.links[] | select(.pack==$k) | .scope + (if .project then ":"+.project else "" end) + (if .role then "/"+.role else "" end)] | join(", ")'],
                  links_file)[1]
    return ", ".join(x["scope"] + ("" if unset(x.get("project")) else ":" + x["project"]) + ("" if unset(x.get("role")) else "/" + x["role"])
                     for x in items if x.get("pack") == key)


def listing(kind, packs, attached, label):
    d = os.path.join(packs, kind + "s")
    try:
        names = [n for n in os.listdir(to_b(d)) if not n.startswith(b".")]
    except OSError:
        return 0
    names.sort(key=lambda n: coll(os.path.join(to_b(d), n)))
    links_file = os.path.join(packs, "links.json")
    on = set(attached.split("\n")) if attached else set()
    for nb in names:
        f = os.path.join(d, to_s(nb))
        if not os.path.exists(f) or nb.endswith(b".pack.json"):
            continue
        n = to_s(nb)
        if n.endswith(".json") and n != ".json":
            n = n[:-5]
        mark = ""
        if label is not None and "%s:%s" % (kind, n) in on:
            mark = "  [attached to %s]" % label
        lk = links_of(links_file, "%s:%s" % (kind, n))
        out("%s   links: %s   compatible: %s%s\n" % (n, lk or "none", cl_of(compat_of(f)), mark))
    return 0


def usable(entries, project, surfaces, packs, conf):
    """(entry, kind, name, why); why is None for a usable pack and also for a missing or changed one, which fails loudly where it is used."""
    answers = MISSING
    surf = [s for s in surfaces.split(",") if s]
    valid_surfaces = bool(surf) and all(s in packs_compat.SURFACES for s in surf)
    for e in entries:
        k, n = e.split(":", 1) if ":" in e else (e, e)
        p = item_path(packs, k, n)
        c = compat_of(p) if os.path.exists(p) else ""
        why = None
        if c and c != '["any"]' and valid_surfaces:
            want = approved_of(p)
            if not (want and want != content_hash(p)):
                declared = declared_of(c)
                if packs_compat.problem(declared) is None:
                    if answers is MISSING:
                        answers = packs_compat._provider().project_answers(project, conf)
                    try:
                        ok, said = packs_compat.evaluate(declared, answers, project, surf)
                    except Exception as ex:             # as the script would: a traceback is a failure
                        ok, said = False, "%s: %s" % (type(ex).__name__, ex)
                    if not ok:
                        why = said.rstrip("\n")
        yield e, k, n, why


def filt(project, surfaces, packs, conf):
    entries = [e for e in (line.strip(" \t") for line in sys.stdin.read().split("\n")) if e]
    for e, k, n, why in usable(entries, project, surfaces, packs, conf):
        out("ok\t%s\n" % e if why is None else "skip\t%s\t%s\t%s\n" % (k, n, why))
    return 0


def unreadable(p):
    if not os.access(p, os.R_OK):
        return True
    return any(not os.access(os.path.join(to_b(p), r), os.R_OK) for r, _, _ in walk(to_b(p)))


def rows(packs, outfile):
    res = []
    for line in sys.stdin.read().split("\n"):
        parts = line.strip().split(None, 1)
        if len(parts) < 2:
            continue
        r, e = parts
        k, n = e.split(":", 1) if ":" in e else (e, e)
        p = item_path(packs, k, n)
        if os.path.exists(p):
            cpj = compat_of(p)
            try:
                cv = json.loads(cpj) if cpj else None
            except (ValueError, RecursionError):
                continue
            rv = (not unreadable(p)) and review(k, p, cpj)[1] == 0
            row = {"kind": k, "name": n, "path": p, "sha256": content_hash(p), "approved": approved_of(p), "review_ok": rv, "exists": True,
                   "role": r, "compatible_providers": cv}
        else:
            row = {"kind": k, "name": n, "path": "", "sha256": "", "approved": "", "review_ok": False, "exists": False, "role": r,
                   "compatible_providers": None}
        res.append(json.dumps(row, separators=(",", ":"), ensure_ascii=False))
    with open(outfile, "a", encoding="utf-8", errors="surrogateescape") as f:
        for r in res:
            f.write(r + "\n")
    return 0


def shipped(ship, packs):
    """The facts `packs seed` needs of each pack of the baseline, in one process (the docstring of the file: shipped)."""
    dirs = {"skill": "skills", "medium": "media", "generator": "generators"}
    for line in sys.stdin:
        answer = "no"
        try:
            kind, name, compat = line.rstrip("\n").split("\t")
            d, lib = (os.path.join(top, dirs[kind], name) for top in (ship, packs))
            if re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) and review(kind, d, compat)[1] == 0:
                answer = "ok %s %s" % (content_hash(d, quiet=False, compat=compat, bind_exec=True), content_hash(lib) if os.path.exists(lib) else "-")
        except Exception:                    # whatever it was: the caller's own question about this pack says it
            answer = "no"
        out(answer + "\n")
    return 0


def audit(packs, cc, scan, outfile):
    with open(scan, encoding="utf-8", errors="surrogateescape") as f:
        found = json.load(f)
    skills = []
    for e in found:
        n = e["name"].rstrip("\n") if isinstance(e.get("name"), str) else ""
        lib = None
        d = packs + "/skills/" + n
        if os.path.isdir(d) and not os.path.islink(d):
            lib = {"hash": content_hash(d), "approved": approved_of(d)}
        skills.append(dict(e, lib=lib))
    with open(cc, encoding="utf-8", errors="surrogateescape") as f:
        doc = json.load(f)
    doc.update({"skills": skills, "accepted": os.path.join(packs, "accepted.json")})
    with open(outfile, "w", encoding="utf-8", errors="surrogateescape") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return 0


def main(argv):
    try:
        verb = argv[0]
        if verb == "check" and len(argv) >= 3:
            return check(argv[1], argv[2], argv[3:])
        if verb == "list" and len(argv) >= 3:
            attached, label, i = "", None, 3
            while i < len(argv):
                if argv[i] == "--attached" and i + 1 < len(argv):
                    attached, i = argv[i + 1], i + 2
                elif argv[i] == "--label" and i + 1 < len(argv):
                    label, i = argv[i + 1], i + 2
                else:
                    raise IndexError
            return listing(argv[1], argv[2], attached, label)
        if verb == "filter" and len(argv) == 5:
            return filt(*argv[1:])
        if verb == "rows" and len(argv) == 3:
            return rows(*argv[1:])
        if verb == "shipped" and len(argv) == 3:
            return shipped(*argv[1:])
        if verb == "audit" and len(argv) == 5:
            return audit(*argv[1:])
        if verb == "hash" and (len(argv) == 2 or (len(argv) == 3 and argv[2] == "--bind-exec")):
            out(content_hash(argv[1], quiet=False, bind_exec=True if len(argv) == 3 else None) + "\n")
            return 0
        if verb == "review" and len(argv) >= 3 and argv[1] in ("skill", "tool", "medium", "generator"):
            opts, i = {}, 3
            while i < len(argv):
                if argv[i] in ("--compat", "--tool-list", "--name", "--origin") and i + 1 < len(argv) and argv[i] not in opts:
                    opts[argv[i]], i = argv[i + 1], i + 2
                else:
                    raise IndexError
            tl = parse_tool_list(opts["--tool-list"]) if "--tool-list" in opts else MISSING
            origin = opts.get("--origin", MISSING)
            text, rc = review(argv[1], argv[2], opts.get("--compat"), tl, opts.get("--name"), None if origin == "none" else origin)
            out(text)
            return rc
        if verb == "exec" and len(argv) == 2:
            out(json.dumps(exec_files(argv[1]), separators=(",", ":")) + "\n")
            return 0
        if verb == "toolmsgs" and len(argv) in (2, 3):
            tl = tool_list_of(argv[1]) if len(argv) == 2 else parse_tool_list(argv[2])
            out("".join(m + "\n" for m in tool_msgs(read_tool(argv[1]), tl)))
            return 0
        if verb == "stale" and len(argv) == 3:
            out("".join(ln + "\n" for ln in stale(argv[1], argv[2])))
            return 0
        if verb == "skillmsgs" and len(argv) == 2:
            try:
                with open(to_b(argv[1]), "rb") as f:
                    text = f.read().decode("utf-8", "surrogateescape")
            except OSError:
                return 0                     # the review says itself that there is no SKILL.md
            out("".join(m + "\n" for m in skill_field_msgs(text)))
            return 0
        if verb == "toollist" and len(argv) == 3:
            try:
                tl, notes = read_listing(argv[1], argv[2])
            except ListingError as e:
                warn("qargi: %s\n" % R.vis(str(e)))
                return 1
            for n in notes:
                warn("note: %s\n" % n)
            out(json.dumps(tl, sort_keys=True, separators=(",", ":")) + "\n")
            return 0
    except IndexError:
        pass
    print("usage: packs_check.py check KIND PACKS NAME... | list KIND PACKS [--attached TEXT --label P/R] | filter PROJECT SURFACES PACKS CONF | "
          "rows PACKS OUTFILE | audit PACKS CCINPUTS SCAN OUTFILE | hash PATH [--bind-exec] | exec PATH | review KIND PATH [OPTIONS] | toolmsgs PATH [TOOL_LIST] | skillmsgs PATH | stale SHIPPED PACKS | shipped SHIP PACKS | toollist LISTING PATH", file=sys.stderr)
    return 2


if __name__ == "__main__":
    code = main(sys.argv[1:])
    sys.stdout.flush()
    sys.exit(code)

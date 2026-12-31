#!/usr/bin/env python3
"""Medium packs: one kind of output beside code, described as data; the verbs of `qargi medium` and the one validator of the format
(docs/skills-tools-and-memory/media.md).

  medium.py list | show NAME | check NAME SPEC_FILE [--json] | lint DIR [--name NAME] | judge | judge-record | judged
Exit status: 0; 1 when a spec is not checked or a pack breaks a rule; 2 usage. `check` decides `checked` alone, never `judged` or `accepted`.
A keyword outside the schema subset is refused, so a schema never says more than this validator reads."""
import hashlib
import json
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import packs_check as C

SCHEMA_FILE = os.path.join(HERE, "medium-schema.json")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\Z")
PATH_RE = re.compile(r"[a-z_][a-z0-9_]*(\[\])?(\.[a-z_][a-z0-9_]*(\[\])?)*\Z")
MAX_FILES, MAX_BYTES, MAX_JSON, MAX_SPEC = 200, 2000000, 262144, 1 << 20
MAX_FINDINGS = 20                     # per check
EXEC_SECONDS = 60
SYSTEM_PATH = "/usr/bin:/bin"
EXEC_TAIL = 4096                     # the last bytes of its output
# a network namespace alone is not enough: the check would still read and write the host with the caller's permissions, its own pack and spec included
NO_RUNNER = ("no runner here gives an executable check only the approved inputs, read only, a writable scratch of its own and no file or socket "
             "of the host, so executable checks are not run in this stage")
TOP = {"medium.json", "spec.schema.json", "rubrics", "checks", "review", ".pack.json"}
BUILTINS = ("count", "words", "derived-text", "reading-level", "names-consistent", "plain-text")
SCHEMA_KEYS = {"type", "enum", "const", "pattern", "required", "properties", "additionalProperties", "items", "minItems", "maxItems", "uniqueItems",
               "minLength", "maxLength", "minimum", "maximum", "$ref", "$defs"}
SCHEMA_NOTES = {"$schema", "$id", "title", "description", "$comment"}
TYPES = ("object", "array", "string", "integer", "number", "boolean", "null")

# the schema refuses unknown keys anyway; these come first, so that the finding says why no pack may hold the key
CREDENTIAL_KEY = re.compile(r"(^|[_-])(api[_-]?keys?|apikeys?|tokens?|secrets?|passwords?|passwd|credentials?|vault[_-]?ids?|auth|authorization|bearer|cookies?|"
                            r"private[_-]?keys?|access[_-]?keys?)([_-]|$)", re.I)
CAP_KEY = re.compile(r"(^|[_-])(cap|caps|budget|budgets|spend|spending|cents|cost|costs|price|prices)([_-]|$)|^max[_-]?units$", re.I)
ACCEPT_KEY = re.compile(r"(^|[_-])(auto[_-]?accept\w*|self[_-]?accept\w*|accept(s|ed)?[_-](above|below|at|if|when|by))([_-]|$)", re.I)
SECRET_TEXT = re.compile(C.SECRET_SKILL.decode("ascii") + r"|Bearer [A-Za-z0-9._-]{20,}|\bvlt_[A-Za-z0-9]{8,}")
# characters that can change what a reader sees: control, format (bidi, zero width), surrogate, line and paragraph separators
BAD_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Zl", "Zp"))
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
TAG = re.compile(r"<[A-Za-z/!?]")
PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")


class Usage(Exception):
    pass


def esc(text):
    return C.esc(text if isinstance(text, str) else str(text))


def finding(rule, file, text):
    return {"rule": rule, "file": file, "text": text}


def bad_char(text, newline=False):
    for ch in text:
        if unicodedata.category(ch) in BAD_CATEGORIES and not (newline and ch == "\n"):
            return ch
    return None


def load_json(raw, what):
    """(document, problem); no duplicate key, no NaN or Infinity."""
    def pairs(items):
        d = {}
        for k, v in items:
            if k in d:
                raise ValueError("the key %r appears twice" % k)
            d[k] = v
        return d

    def constant(name):
        raise ValueError("%s is not JSON" % name)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "%s is not UTF-8" % what
    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=constant), None
    except (ValueError, RecursionError) as e:
        return None, "%s is not one JSON document (%s)" % (what, e)


def resolve(node, root):
    """None when the reference does not resolve, or not within 33 steps."""
    seen = 0
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        m = re.fullmatch(r"#/\$defs/([A-Za-z0-9_-]+)", ref) if isinstance(ref, str) else None
        target = (root.get("$defs") or {}).get(m.group(1)) if m and isinstance(root.get("$defs"), dict) else None
        if not isinstance(target, dict) or seen > 32:
            return None
        merged = dict(target)
        merged.update({k: v for k, v in node.items() if k != "$ref"})
        node, seen = merged, seen + 1
    return node


def schema_problems(s, root, where="", depth=0):
    out = []
    if depth > 48:
        return ["%s: the schema nests too deep" % (where or "the schema")]
    if not isinstance(s, dict):
        return ["%s: a schema is a JSON object" % (where or "the schema")]
    at = where or "the schema"
    beside = sorted(set(s) - {"$ref", "$defs"} - SCHEMA_NOTES) if "$ref" in s else []
    if beside:                                    # resolve() would let them replace the referenced schema's own, so a check could only weaken
        out.append("%s: %s beside $ref: a schema with $ref holds only $defs and annotations (%s), as this validator reads one schema there, not two"
                   % (at, ", ".join(esc(k) for k in beside), ", ".join(sorted(SCHEMA_NOTES))))
    for k, v in s.items():
        if k in SCHEMA_NOTES:
            if k != "$schema" and k != "$id" and not isinstance(v, str):
                out.append("%s: %s is text" % (at, k))
            continue
        if k not in SCHEMA_KEYS:
            out.append("%s: the keyword %s is not one this validator reads (the subset is %s)" % (at, esc(k), ", ".join(sorted(SCHEMA_KEYS))))
            continue
        if k == "type":
            ts = v if isinstance(v, list) else [v]
            if not ts or not all(t in TYPES for t in ts):
                out.append("%s: type is one of %s or a list of them" % (at, ", ".join(TYPES)))
        elif k == "enum" and not (isinstance(v, list) and v):
            out.append("%s: enum is a list with an item" % at)
        elif k == "pattern":
            try:
                re.compile(v) if isinstance(v, str) else None
            except re.error:
                v = None
            if not isinstance(v, str):
                out.append("%s: pattern is a regular expression" % at)
        elif k == "required" and not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            out.append("%s: required is a list of names" % at)
        elif k in ("properties", "$defs"):
            if not isinstance(v, dict):
                out.append("%s: %s is an object" % (at, k))
            else:
                for n, sub in v.items():
                    out += schema_problems(sub, root, "%s.%s.%s" % (where, k, n) if where else "%s.%s" % (k, n), depth + 1)
        elif k == "additionalProperties":
            if v is not False and v is not True:
                out += schema_problems(v, root, (where + "." if where else "") + k, depth + 1)
        elif k == "items":
            out += schema_problems(v, root, (where + "." if where else "") + k, depth + 1)
        elif k in ("minItems", "maxItems", "minLength", "maxLength"):
            if not (isinstance(v, int) and not isinstance(v, bool) and v >= 0):
                out.append("%s: %s is a whole number" % (at, k))
        elif k in ("minimum", "maximum"):
            if not (isinstance(v, (int, float)) and not isinstance(v, bool)):
                out.append("%s: %s is a number" % (at, k))
        elif k == "uniqueItems" and not isinstance(v, bool):
            out.append("%s: uniqueItems is true or false" % at)
        elif k == "$ref" and resolve({"$ref": v}, root) is None:
            out.append("%s: $ref %s does not name an entry of $defs" % (at, esc(v)))
    return out


def type_ok(v, t):
    if t == "null":
        return v is None
    if t == "boolean":
        return isinstance(v, bool)
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, {"object": dict, "array": list, "string": str}[t])


def shown(v):
    """Never a value the secret scan flags, judged before it is shortened."""
    if SECRET_TEXT.search(json.dumps(v, ensure_ascii=False)):
        return "(a value that looks like a credential)"
    t = json.dumps(v, ensure_ascii=True)
    return esc(t if len(t) <= 60 else t[:57] + "...")


def validate(v, s, root, path, out):
    """Appends (path, message) to out."""
    s = resolve(s, root)
    if s is None:
        out.append((path, "the schema does not resolve here"))
        return
    if "type" in s:
        ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if not any(type_ok(v, t) for t in ts):
            out.append((path, "%s is not of type %s" % (shown(v), " or ".join(ts))))
            return
    if "const" in s and not (type(v) is type(s["const"]) and v == s["const"]):
        out.append((path, "%s is not the required value %s" % (shown(v), shown(s["const"]))))
        return
    if "enum" in s and not any(type(v) is type(e) and v == e for e in s["enum"]):
        out.append((path, "%s is not one of %s" % (shown(v), ", ".join(shown(e) for e in s["enum"]))))
        return
    if isinstance(v, str):
        if "pattern" in s and not re.search(s["pattern"], v):
            out.append((path, "%s does not match %s" % (shown(v), esc(s["pattern"]))))
        if "minLength" in s and len(v) < s["minLength"]:
            out.append((path, "is shorter than %d characters" % s["minLength"]))
        if "maxLength" in s and len(v) > s["maxLength"]:
            out.append((path, "is longer than %d characters" % s["maxLength"]))
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in s and v < s["minimum"]:
            out.append((path, "%s is less than %s" % (shown(v), shown(s["minimum"]))))
        if "maximum" in s and v > s["maximum"]:
            out.append((path, "%s is more than %s" % (shown(v), shown(s["maximum"]))))
    if isinstance(v, dict):
        props = s.get("properties", {})
        for k in s.get("required", []):
            if k not in v:
                out.append((path, "the field %s is missing" % esc(k)))
        extra = s.get("additionalProperties", True)
        for k, x in v.items():
            sub = (path + "." if path else "") + k
            if k in props:
                validate(x, props[k], root, sub, out)
            elif extra is False:
                out.append((esc(sub), "an unknown field (the schema allows no other)"))
            elif isinstance(extra, dict):
                validate(x, extra, root, sub, out)
    if isinstance(v, list):
        if "minItems" in s and len(v) < s["minItems"]:
            out.append((path, "has %d items, fewer than %d" % (len(v), s["minItems"])))
        if "maxItems" in s and len(v) > s["maxItems"]:
            out.append((path, "has %d items, more than %d" % (len(v), s["maxItems"])))
        if s.get("uniqueItems") and len(set(json.dumps(x, sort_keys=True) for x in v)) != len(v):
            out.append((path, "has an item twice"))
        if "items" in s:
            for i, x in enumerate(v):
                validate(x, s["items"], root, "%s[%d]" % (path, i), out)


def schema_at(root, path):
    """None when the spec schema has no such field."""
    node = resolve(root, root)
    for part in path.split("."):
        many = part.endswith("[]")
        key = part[:-2] if many else part
        props = node.get("properties") if isinstance(node, dict) else None
        if not isinstance(props, dict) or key not in props:
            return None
        node = resolve(props[key], root)
        if many:
            if not isinstance(node, dict) or "items" not in node:
                return None
            node = resolve(node["items"], root)
        if node is None:
            return None
    return node


def node_types(node):
    t = node.get("type") if isinstance(node, dict) else None
    return set(t if isinstance(t, list) else [t]) if t else set()


def path_values(doc, path):
    """pages[].text gives one value per page."""
    cur = [("", doc)]
    for part in path.split("."):
        many = part.endswith("[]")
        key = part[:-2] if many else part
        nxt = []
        for where, v in cur:
            if isinstance(v, dict) and key in v:
                w = (where + "." if where else "") + key
                x = v[key]
                if many:
                    if isinstance(x, list):
                        nxt += [("%s[%d]" % (w, i), y) for i, y in enumerate(x)]
                else:
                    nxt.append((w, x))
        cur = nxt
    return cur


def key_findings(doc, file):
    out = []

    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items():
                here = "%s.%s" % (path, k) if path else str(k)
                if CREDENTIAL_KEY.search(k):
                    out.append(finding("credential-field", file, "%s: a pack never holds a credential, nor a field for one (the credential is resolved on the trusted side, "
                                                               "never named by a pack)" % esc(here)))
                elif CAP_KEY.search(k):
                    out.append(finding("own-cap", file, "%s: a pack never sets its own cap or price (a cap is a line of the owner's approved plan)" % esc(here)))
                elif ACCEPT_KEY.search(k):
                    out.append(finding("own-acceptance", file, "%s: a pack never accepts its own output (acceptance is the owner's decision)" % esc(here)))
                walk(v, here)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, "%s[%d]" % (path, i))
        elif isinstance(x, str) and SECRET_TEXT.search(x):
            out.append(finding("credential-field", file, "%s: the value looks like a credential" % esc(path or "the document")))
    walk(doc, "")
    return out


READ_WHY = {"changed": "changed while it was read", "unreadable": "cannot be read", "not-regular": "is not a regular file, which a pack may not hold",
            "hard-link": "has a second name (a hard link), which a pack may not hold"}
MAX_DEPTH = 8                         # directories below a pack's own


class Tree:
    """A pack directory read once, through descriptors and without following a link; nothing is opened again by its path. What is refused becomes a finding, and
after the first file past MAX_FILES or MAX_BYTES nothing more is read."""

    def __init__(self, root):
        import packs_manifest as PM
        self.PM, self.files, self.dirs, self.record, self.findings, self.total, self.full = PM, {}, [], None, [], 0, False
        try:
            st = os.lstat(root)
        except OSError as e:
            self.findings.append(finding("entry", ".", "the pack cannot be read (%s)" % (e.strerror or e)))
            return
        if not stat.S_ISDIR(st.st_mode):
            self.findings.append(finding("entry", ".", "a medium pack is a directory, and this is %s" % ("a symbolic link" if stat.S_ISLNK(st.st_mode) else "not one")))
            return
        try:
            fd = os.open(root, PM.DIR_FLAGS)
        except OSError as e:
            self.findings.append(finding("entry", ".", "the pack cannot be read (%s)" % (e.strerror or e)))
            return
        try:
            if not PM.same_file(os.fstat(fd), st):
                self.findings.append(finding("entry", ".", READ_WHY["changed"]))
                return
            self.walk(fd, "", 0)
        finally:
            os.close(fd)

    def walk(self, dfd, prefix, depth):
        PM = self.PM
        before = os.fstat(dfd)
        try:
            names = sorted(os.listdir(dfd))
        except OSError as e:
            self.findings.append(finding("entry", prefix.rstrip("/") or ".", "cannot be read (%s)" % (e.strerror or e)))
            return
        if prefix and not names:
            self.findings.append(finding("entry", prefix.rstrip("/"), "an empty directory"))
        for n in names:
            if self.full:
                return
            rel = prefix + n
            if not PM.safe_name(n):
                self.findings.append(finding("entry", PM.shown(rel), "has a name that is not UTF-8 or holds a control character"))
                continue
            try:
                lst = os.stat(n, dir_fd=dfd, follow_symlinks=False)
            except OSError:
                self.findings.append(finding("entry", rel, READ_WHY["unreadable"]))
                continue
            if rel == ".pack.json":
                why, _, _, _, data = PM.read_at(dfd, n, lst, limit=PM.RECORD_MAX, one_link=True) if stat.S_ISREG(lst.st_mode) else ("not-regular",) + (None,) * 4
                if why:
                    self.findings.append(finding("entry", rel, READ_WHY[why]))
                else:
                    self.record = data
            elif stat.S_ISDIR(lst.st_mode):
                if depth >= MAX_DEPTH:
                    self.findings.append(finding("entry", rel, "is more than %d directories deep" % MAX_DEPTH))
                    continue
                try:
                    sub = os.open(n, PM.DIR_FLAGS, dir_fd=dfd)
                except OSError:
                    self.findings.append(finding("entry", rel, READ_WHY["changed"]))
                    continue
                try:
                    if not PM.same_file(os.fstat(sub), lst):
                        self.findings.append(finding("entry", rel, READ_WHY["changed"]))
                        continue
                    self.dirs.append(rel)
                    self.walk(sub, rel + "/", depth + 1)
                finally:
                    os.close(sub)
            elif not stat.S_ISREG(lst.st_mode):
                self.findings.append(finding("entry", rel, "is %s, which a pack may not hold" % ("a symbolic link" if stat.S_ISLNK(lst.st_mode) else "not a regular file")))
            elif lst.st_nlink != 1:
                self.findings.append(finding("entry", rel, READ_WHY["hard-link"]))
            elif len(self.files) >= MAX_FILES or self.total + lst.st_size > MAX_BYTES:
                self.findings.append(finding("size", rel, "the pack holds more than %d files or %d bytes" % (MAX_FILES, MAX_BYTES)))
                self.full = True
                return
            else:
                why, fst, _, size, data = PM.read_at(dfd, n, lst, limit=MAX_BYTES - self.total, one_link=True)
                if why:
                    self.findings.append(finding("entry", rel, READ_WHY[why]))
                    continue
                self.files[rel] = (data, bool(fst.st_mode & 0o111))
                self.total += size
        if not self.full and PM.ident(os.fstat(dfd)) != PM.ident(before):
            self.findings.append(finding("entry", prefix.rstrip("/") or ".", READ_WHY["changed"]))


def read_tree(root):
    """(files, findings), without the library's record."""
    t = Tree(root)
    return t.files, t.findings


def text_of(files, rel, out, rule="layout"):
    if rel not in files:
        out.append(finding(rule, rel, "is missing"))
        return None
    raw = files[rel][0]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        out.append(finding("plain-text", rel, "is not UTF-8 text"))
        return None
    if not text.strip():
        out.append(finding(rule, rel, "is empty"))
        return None
    return text


def check_params(c, spec_root):
    b, p = c["builtin"], c.get("params") or {}
    out = []
    allowed = {"count": {"path", "min", "max"}, "words": {"path", "min", "max"}, "derived-text": {"items", "field", "from", "rule"},
               "reading-level": {"path", "formula", "min", "max"}, "names-consistent": {"names", "texts"}, "plain-text": {"allow_newline"}}[b]
    required = {"count": {"path", "min", "max"}, "words": {"path", "min", "max"}, "derived-text": {"items", "field", "from", "rule"},
                "reading-level": {"path", "formula"}, "names-consistent": {"names", "texts"}, "plain-text": set()}[b]
    for k in sorted(set(p) - allowed):
        out.append("the parameter %s is not one of %s" % (esc(k), ", ".join(sorted(allowed))))
    for k in sorted(required - set(p)):
        out.append("the parameter %s is missing" % k)
    if out:
        return out

    def whole(k, low=0):
        v = p.get(k)
        if k in p and not (isinstance(v, int) and not isinstance(v, bool) and v >= low):
            out.append("%s is a whole number of at least %d" % (k, low))
            return False
        return True

    def field(k, want, value=None):
        v = p.get(k) if value is None else value
        if not (isinstance(v, str) and PATH_RE.match(v)):
            out.append("%s is a field of the spec (names joined by dots, [] for each item of an array)" % k)
            return
        node = schema_at(spec_root, v)
        if node is None:
            out.append("%s %s is not a field of spec.schema.json" % (k, esc(v)))
        elif want not in node_types(node):
            out.append("%s %s is not of type %s in spec.schema.json" % (k, esc(v), want))
    if b in ("count", "words", "reading-level"):
        field("path", "array" if b == "count" else "string")
        if whole("min") and whole("max") and "min" in p and "max" in p and p["min"] > p["max"]:
            out.append("min is more than max")
    if b == "reading-level":
        if p.get("formula") != "flesch-kincaid-grade":
            out.append("formula is flesch-kincaid-grade (the one formula this stage computes)")
        if c.get("gate") and "min" not in p and "max" not in p:
            out.append("a reading level that gates needs min or max")
    if b == "derived-text":
        field("items", "array")
        node = schema_at(spec_root, p["items"] + "[]") if isinstance(p.get("items"), str) and PATH_RE.match(p["items"]) and not p["items"].endswith("[]") else None
        if isinstance(p.get("items"), str) and p["items"].endswith("[]"):
            out.append("items names the array itself (pages), without []")
        for k in ("field", "from"):
            v = p.get(k)
            if not (isinstance(v, str) and re.fullmatch(r"[a-z_][a-z0-9_]*", v)):
                out.append("%s is the name of a field of each item" % k)
            elif node is not None and "string" not in node_types(schema_at(spec_root, p["items"] + "[]." + v) or {}):
                out.append("%s %s is not a text field of each item of %s" % (k, esc(v), esc(p["items"])))
        if p.get("rule") not in ("equal", "normalized", "words-of"):
            out.append("rule is equal, normalized or words-of")
    if b == "names-consistent":
        field("names", "string")
        t = p.get("texts")
        if not (isinstance(t, list) and t):
            out.append("texts is a list of fields of the spec")
        else:
            for v in t:
                field("texts", "string", v if isinstance(v, str) else "")
    if b == "plain-text" and "allow_newline" in p and not isinstance(p["allow_newline"], bool):
        out.append("allow_newline is true or false")
    return out


REQUEST_FIELD = re.compile(r"[a-z][a-z0-9_]{0,40}\Z")      # lib/generator.py FIELD_NAME


def under(path, allowed):
    return any(path == a or path.startswith(a + ".") or path.startswith(a + "[]") for a in allowed)


def scalar_field(node):
    ts = node_types(node)
    if ts:
        return ts <= {"string", "integer"}
    vals = node.get("enum") if isinstance(node.get("enum"), list) else [node["const"]] if "const" in node else None
    return bool(vals) and all(isinstance(v, str) or (isinstance(v, int) and not isinstance(v, bool)) for v in vals)


def render_findings(medium, spec_root):
    """What the schema cannot say of a render section. spec_root None skips the checks against the spec."""
    out = []
    r = medium["render"]
    items, req = r["items"], r["request"]
    bounds = (medium.get("generator_needs") or {}).get("constraints") or {}
    if "[]" in items:
        out.append(finding("render-request", "medium.json", "render.items %s goes through an array: it names the array whose entries are the items, as a path of objects" % esc(items)))
    elif spec_root is not None:
        node = schema_at(spec_root, items)
        if node is None:
            out.append(finding("spec-path", "medium.json", "render.items names %s, which is not a field of spec.schema.json" % esc(items)))
        elif "array" not in node_types(node):
            out.append(finding("render-request", "medium.json", "render.items %s is not an array field of the spec" % esc(items)))
    if not req:
        out.append(finding("render-request", "medium.json", "render.request maps no field: a render sends at least one"))
    for name in sorted(req):
        src, where = req[name], "render.request.%s" % esc(name)
        if not REQUEST_FIELD.match(name):
            out.append(finding("render-request", "medium.json", "%s: a request field is named with lowercase letters, digits and underscores, starting with a letter" % where))
        if ("from" in src) == ("const" in src):
            out.append(finding("render-request", "medium.json", "%s: a source is either from (a spec field) or const (a value of the pack's own), one of the two" % where))
            continue
        if "const" in src:
            v = src["const"]
            if name in bounds and (not isinstance(v, int) or not bounds[name]["min"] <= v <= bounds[name]["max"]):
                out.append(finding("render-request", "medium.json", "%s: the const %s is outside generator_needs.constraints.%s (%d to %d)"
                                   % (where, shown(v), name, bounds[name]["min"], bounds[name]["max"])))
            continue
        p = src["from"]
        if not under(p, medium["egress"]["allowed"]):
            out.append(finding("render-egress", "medium.json", "%s: %s may not leave the machine (egress.allowed lists %s), and a render sends it to a generator"
                               % (where, esc(p), ", ".join(esc(a) for a in medium["egress"]["allowed"]) or "nothing")))
        if "[]" in p and (not p.startswith(items + "[].") or p.count("[]") != 1):
            out.append(finding("render-request", "medium.json", "%s: %s goes through an array other than the items (%s[]), so it is not one value of an item"
                               % (where, esc(p), esc(items))))
        if spec_root is not None:
            node = schema_at(spec_root, p)
            if node is None:
                out.append(finding("spec-path", "medium.json", "%s names %s, which is not a field of spec.schema.json" % (where, esc(p))))
            elif not scalar_field(node):
                out.append(finding("render-request", "medium.json", "%s: %s is not a string or integer field of the spec" % (where, esc(p))))
    return out


def lint(root, name=None):
    """(findings, pack): None when the directory or medium.json cannot be used; its spec_root is None when spec.schema.json cannot."""
    out = []
    files, tree = read_tree(root)
    out += tree
    if any(f["rule"] in ("entry", "size") and f["file"] == "." for f in tree):
        return out, None
    if name is None:
        name = os.path.basename(os.path.abspath(root))
    for rel in sorted(files):
        parts = rel.split("/")
        ok = ((len(parts) == 1 and parts[0] in ("medium.json", "spec.schema.json"))
              or (parts[0] == "review" and parts[1:] == ["template"])
              or (parts[0] == "checks" and len(parts) == 2)
              or (parts[0] == "rubrics" and len(parts) == 3 and parts[2] in ("rubric.md", "judge-prompt.md"))
              or (parts[0] == "rubrics" and len(parts) == 4 and parts[2] == "anchors" and parts[3].endswith(".json")))
        if not ok:
            out.append(finding("layout", rel, "is not part of a medium pack (medium.json, spec.schema.json, rubrics/ID/{rubric.md, judge-prompt.md, anchors/*.json}, "
                                              "checks/NAME, review/template)"))
        if files[rel][1] and parts[0] != "checks":
            out.append(finding("undeclared-exec", rel, "is executable outside checks/: only a declared check may be"))
    for rel in sorted(files):
        raw = files[rel][0]
        if files[rel][1]:
            if SECRET_TEXT.search(raw.decode("utf-8", "replace")):
                out.append(finding("credential-field", rel, "holds text that looks like a credential"))
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            out.append(finding("plain-text", rel, "is not UTF-8 text"))
            continue
        for n, line in enumerate(text.split("\n"), 1):
            ch = bad_char(line)
            if ch:
                out.append(finding("plain-text", rel, "line %d has a control, bidi or invisible formatting character (U+%04X), which can change what a reader sees"
                                   % (n, ord(ch))))
                break
        if SECRET_TEXT.search(text):
            out.append(finding("credential-field", rel, "holds text that looks like a credential"))
    if "medium.json" not in files:
        out.append(finding("layout", "medium.json", "is missing"))
        return out, None
    if len(files["medium.json"][0]) > MAX_JSON:
        out.append(finding("size", "medium.json", "is larger than %d bytes" % MAX_JSON))
        return out, None
    medium, why = load_json(files["medium.json"][0], "medium.json")
    if why:
        out.append(finding("schema", "medium.json", why))
        return out, None
    keys = key_findings(medium, "medium.json")
    out += keys
    with open(SCHEMA_FILE, encoding="utf-8") as f:
        mschema = json.load(f)
    found = []
    validate(medium, mschema, mschema, "", found)
    for path, msg in found:
        out.append(finding("schema", "medium.json", "%s: %s" % (path or "the document", msg)))
    if found or not isinstance(medium, dict):
        return out, None
    if medium["name"] != name:
        out.append(finding("name", "medium.json", "the name is %s, and the pack is %s" % (esc(medium["name"]), esc(name))))
    mode = medium["produce"]["mode"]
    if mode == "render" and "generator_needs" not in medium:
        out.append(finding("render-needs-generator", "medium.json", "mode render needs generator_needs: what the trusted side's generator must offer"))
    if mode == "patch" and "generator_needs" in medium and "render" not in medium:
        out.append(finding("patch-has-generator", "medium.json", "mode patch produces text through the patch chain and names no generator; generator_needs goes with mode render, "
                                                                 "or with a render section that says how the lead renders the items of the spec"))
    if "render" in medium and "generator_needs" not in medium:
        out.append(finding("render-needs-generator", "medium.json", "a render section needs generator_needs: what the trusted side's generator must offer"))
    renders = "render" in medium or mode == "render"
    if renders and "output_media_types" not in medium["produce"]:
        out.append(finding("render-output-types", "medium.json", "a medium that renders (a render section, or mode render) names the media types of what it renders in "
                                                                 "produce.output_media_types (image/png); media_types is the spec's"))
    if not renders and "output_media_types" in medium["produce"]:
        out.append(finding("render-output-types", "medium.json", "produce.output_media_types are the media types of the items a medium renders: they go with a render "
                                                                 "section or mode render"))
    for k, b in sorted(((medium.get("generator_needs") or {}).get("constraints") or {}).items()):     # the bounds qargi artifact check --medium reads
        if b["min"] > b["max"]:
            out.append(finding("schema", "medium.json", "generator_needs.constraints.%s: min %d is above max %d" % (k, b["min"], b["max"])))
    spec_root = None
    if "spec.schema.json" not in files:
        out.append(finding("spec-schema", "spec.schema.json", "is missing"))
    elif len(files["spec.schema.json"][0]) > MAX_JSON:
        out.append(finding("size", "spec.schema.json", "is larger than %d bytes" % MAX_JSON))
    else:
        spec_root, why = load_json(files["spec.schema.json"][0], "spec.schema.json")
        if why:
            out.append(finding("spec-schema", "spec.schema.json", why))
            spec_root = None
        else:
            out += key_findings(spec_root, "spec.schema.json")
            probs = schema_problems(spec_root, spec_root)
            if not probs and "object" not in node_types(resolve(spec_root, spec_root) or {}):
                probs = ["the spec is a JSON object: the top of the schema has type object"]
            for p in probs[:MAX_FINDINGS]:
                out.append(finding("spec-schema", "spec.schema.json", p))
            if probs:
                spec_root = None
    if spec_root is not None:
        for where, paths in (("egress.allowed", medium["egress"]["allowed"]), ("egress.judge", medium["egress"].get("judge", [])), ("review.fields", medium["review"]["fields"]),
                             ("evidence.previews", [p["from"] for p in medium["evidence"]["previews"]])):
            for p in paths:
                if schema_at(spec_root, p) is None:
                    out.append(finding("spec-path", "medium.json", "%s names %s, which is not a field of spec.schema.json" % (where, esc(p))))
    if "render" in medium:
        out += render_findings(medium, spec_root)
    names, runs = set(), set()
    for i, c in enumerate(medium["evidence"]["checks"]):
        where = "evidence.checks[%d] (%s)" % (i, esc(c["name"]))
        if c["name"] in names or c["name"] == "schema":
            out.append(finding("check-name", "medium.json", "%s: the name is %s" % (where, "used twice" if c["name"] in names else "the schema check's, which always runs first")))
        names.add(c["name"])
        if ("builtin" in c) == ("run" in c):
            out.append(finding("check-kind", "medium.json", "%s: a check is either builtin (a name of %s) or run (an executable under checks/)" % (where, ", ".join(BUILTINS))))
            continue
        if "run" in c:
            if "params" in c:
                out.append(finding("check-params", "medium.json", "%s: an executable check takes no params (it gets the spec file and nothing else)" % where))
            if c.get("gate") is False:
                out.append(finding("check-params", "medium.json", "%s: an executable check always gates (its exit status decides)" % where))
            runs.add(c["run"])
            if c["run"] not in files:
                out.append(finding("check-exec", c["run"], "%s: the executable is missing" % where))
            elif not files[c["run"]][1]:
                out.append(finding("check-exec", c["run"], "%s: the file is not executable" % where))
        elif spec_root is not None:
            for p in check_params(c, spec_root):
                out.append(finding("check-params", "medium.json", "%s: %s" % (where, p)))
    for rel in sorted(files):
        if rel.startswith("checks/") and rel not in runs:
            out.append(finding("undeclared-exec", rel, "no check of medium.json runs it: every file of checks/ is a declared check, approved by its name"))
    rubrics = sorted({rel.split("/")[1] for rel in files if rel.startswith("rubrics/") and len(rel.split("/")) >= 3})
    judged = set()
    for i, j in enumerate(medium["evidence"]["judges"]):
        rid = j["rubric"]
        where = "evidence.judges[%d] (%s)" % (i, esc(rid))
        if rid in judged:
            out.append(finding("judge-rubric", "medium.json", "%s: two judges name the rubric" % where))
        judged.add(rid)
        lo, hi = j["scale"]
        if not lo < hi or not lo <= j["blocks_below"] <= hi:
            out.append(finding("judge-scale", "medium.json", "%s: the scale is low to high, and blocks_below is within it" % where))
        base = "rubrics/%s/" % rid
        if not any(rel.startswith(base) for rel in files):
            out.append(finding("judge-rubric", base, "%s: the rubric directory is missing" % where))
            continue
        text_of(files, base + "rubric.md", out, "judge-rubric")
        prompt = text_of(files, base + "judge-prompt.md", out, "judge-rubric")
        for c in j["criteria"] if prompt is not None else []:      # a criterion is a field of the judge's answer: the prompt names it by that word
            if not re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(c), prompt):
                out.append(finding("judge-rubric", base + "judge-prompt.md", "%s: the judge prompt never names the criterion %s, which the judge's answer scores" % (where, c)))
        verdicts = {"pass": 0, "block": 0}
        for rel in sorted(r for r in files if r.startswith(base + "anchors/")):
            a, why = load_json(files[rel][0], rel)
            if why or not isinstance(a, dict) or set(a) != {"expect", "why", "item"} or a.get("expect") not in verdicts or not isinstance(a.get("why"), str) or not a["why"].strip():
                out.append(finding("judge-anchors", rel, why or "an anchor is one object {expect: pass or block, why: the reason in a sentence, item: a spec}"))
                continue
            verdicts[a["expect"]] += 1
            if spec_root is not None:
                bad = []
                validate(a["item"], spec_root, spec_root, "item", bad)
                for path, msg in bad[:3]:
                    out.append(finding("judge-anchors", rel, "%s: %s (an anchor's item is a spec the schema accepts)" % (path, msg)))
        if not verdicts["pass"] or not verdicts["block"]:
            out.append(finding("judge-anchors", base + "anchors/", "%s: a judge needs anchors of both verdicts, at least one pass and one block (it has %d and %d), so it "
                                                                    "can be proved before its scores count" % (where, verdicts["pass"], verdicts["block"])))
    for rid in rubrics:
        if rid not in judged:
            out.append(finding("judge-rubric", "rubrics/%s/" % rid, "no judge of medium.json names this rubric"))
    t = text_of(files, "review/template", out, "review-template")
    if t is not None:
        if TAG.search(t):
            out.append(finding("review-template", "review/template", "holds markup (a < followed by a letter, / ! or ?): a template is plain text, never a page that runs or loads anything"))
        if re.search(r"[A-Za-z][A-Za-z0-9+.-]*://", t):
            out.append(finding("review-template", "review/template", "names an address: a review page loads nothing remote"))
        for m in PLACEHOLDER.finditer(t):
            p = m.group(1)
            if not PATH_RE.match(p) or (spec_root is not None and schema_at(spec_root, p) is None):
                out.append(finding("review-template", "review/template", "the placeholder {{%s}} is not a field of spec.schema.json" % esc(p)))
    return out, {"medium": medium, "spec_root": spec_root, "files": files}


def words(text):
    return WORD.findall(unicodedata.normalize("NFKC", text))


def norm_words(text):
    return [w.replace("’", "'") for w in WORD.findall(unicodedata.normalize("NFKC", text).casefold())]


def syllables(word):
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 1
    n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and not w.endswith(("le", "ee")) and n > 1:
        n -= 1
    return max(1, n)


def sentences(text):
    return max(1, len(re.findall(r"[.!?]+(?=[\s\"'”’)]|$)", text))) if text.strip() else 0


def distance(a, b, limit):
    """limit + 1 when it is more than limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def run_builtin(c, spec):
    """The spec must have matched its schema."""
    b, p = c["builtin"], c.get("params") or {}
    f = []
    if b == "count":
        for where, v in path_values(spec, p["path"]) or [(p["path"], [])]:   # a path that selects no array counts as no items
            n = len(v) if isinstance(v, list) else 0
            if not p["min"] <= n <= p["max"]:
                f.append({"where": where, "text": "%d items, outside %d to %d" % (n, p["min"], p["max"])})
        return ("fail" if f else "pass"), None, f[:MAX_FINDINGS]
    if b == "words":
        for where, v in path_values(spec, p["path"]):
            n = len(words(v)) if isinstance(v, str) else 0
            if not p["min"] <= n <= p["max"]:
                f.append({"where": where, "text": "%d words, outside %d to %d" % (n, p["min"], p["max"])})
        return ("fail" if f else "pass"), None, f
    if b == "derived-text":
        for where, item in path_values(spec, p["items"] + "[]"):
            a, s = item.get(p["field"]) if isinstance(item, dict) else None, item.get(p["from"]) if isinstance(item, dict) else None
            if not isinstance(a, str) or not isinstance(s, str):
                f.append({"where": where, "text": "%s or %s is missing" % (p["field"], p["from"])})
                continue
            if p["rule"] == "equal":
                ok = a == s
            elif p["rule"] == "normalized":
                ok = norm_words(a) == norm_words(s)
            else:
                it = iter(norm_words(s))
                aw = norm_words(a)
                ok = bool(aw) and all(w in it for w in aw)
            if not ok:
                f.append({"where": "%s.%s" % (where, p["field"]), "text": "is not %s %s (rule %s)" % (
                    {"equal": "equal to", "normalized": "the same words as", "words-of": "made of the words, in order, of"}[p["rule"]], p["from"], p["rule"])})
        return ("fail" if f else "pass"), None, f
    if b == "reading-level":
        texts = [v for _, v in path_values(spec, p["path"]) if isinstance(v, str)]
        ws = [w for t in texts for w in words(t)]
        if not ws:
            return ("fail" if c.get("gate") else "report"), None, [{"where": p["path"], "text": "no words to measure"}]
        grade = 0.39 * len(ws) / sum(sentences(t) for t in texts) + 11.8 * sum(syllables(w) for w in ws) / len(ws) - 15.59
        measure = int(round(grade * 100))
        if c.get("gate"):
            if ("min" in p and grade < p["min"]) or ("max" in p and grade > p["max"]):
                f.append({"where": p["path"], "text": "grade %.2f, outside %s to %s" % (grade, p.get("min", "any"), p.get("max", "any"))})
            return ("fail" if f else "pass"), measure, f
        return "report", measure, f
    if b == "names-consistent":
        names = [v for _, v in path_values(spec, p["names"]) if isinstance(v, str)]
        seen = {}
        for n in names:
            k = n.casefold()
            if k in seen:
                f.append({"where": p["names"], "text": "the name %s is given twice" % esc(n)})
            seen[k] = n
        texts = [(w, v) for t in p["texts"] for w, v in path_values(spec, t) if isinstance(v, str)]
        for n in names:
            first = (words(n) or [""])[0]
            pat = re.compile(r"(?<![^\W_])(%s|%s)(?![^\W_])" % (re.escape(n), re.escape(first)))
            if first and not any(pat.search(v) for _, v in texts):
                f.append({"where": p["names"], "text": "%s is never named in %s" % (esc(n), ", ".join(p["texts"]))})
        name_words = {w for n in names for w in words(n)}
        folded = {w.casefold(): w for w in name_words}
        proper = set()
        for where, v in texts:                     # a capitalised word inside a sentence is a name; at the start of one only when it is one elsewhere
            for m in WORD.finditer(v):
                start = not v[:m.start()].strip() or re.search(r"[.!?][\"'”’)]*\s*$", v[:m.start()])
                if m.group()[0].isupper() and not start:
                    proper.add(m.group())
        for where, v in texts:
            for m in WORD.finditer(v):
                t = m.group()
                if t in name_words:
                    continue
                if t.casefold() in folded:
                    f.append({"where": where, "text": "%s is written %s" % (esc(folded[t.casefold()]), esc(t))})
                    continue
                if t not in proper or len(t) < 3:
                    continue
                for nw in sorted(name_words):
                    limit = 1 if len(nw) <= 6 else 2
                    if len(nw) >= 3 and 0 < distance(t.casefold(), nw.casefold(), limit) <= limit:
                        f.append({"where": where, "text": "%s looks like the name %s spelled another way" % (esc(t), esc(nw))})
                        break
        return ("fail" if f else "pass"), None, f[:MAX_FINDINGS]
    if b == "plain-text":
        newline = bool(p.get("allow_newline"))

        def walk(x, path):
            if isinstance(x, dict):
                for k, v in x.items():
                    here = "%s.%s" % (path, k) if path else str(k)
                    ch = bad_char(k)
                    if ch:
                        f.append({"where": esc(here), "text": "the key has a control, bidi or invisible formatting character (U+%04X)" % ord(ch)})
                    walk(v, here)
            elif isinstance(x, list):
                for i, v in enumerate(x):
                    walk(v, "%s[%d]" % (path, i))
            elif isinstance(x, str):
                ch = bad_char(x, newline)
                if ch:
                    f.append({"where": esc(path), "text": "has a control, bidi or invisible formatting character (U+%04X), which can change what a reader sees"
                              % ord(ch)})
        walk(spec, "")
        return ("fail" if f else "pass"), None, f[:MAX_FINDINGS]
    raise ValueError(b)


def no_network():
    """(argv prefix, None) or (None, why). Not a runner on its own (NO_RUNNER). unshare never comes from the caller's PATH: the probe's exit is the evidence."""
    u, true = shutil.which("unshare", path=SYSTEM_PATH), shutil.which("true", path=SYSTEM_PATH)
    if not u or not true:
        return None, "unshare or true is not in %s" % SYSTEM_PATH
    why = ""
    for mapping in ("--map-current-user", "--map-root-user"):
        pre = [u, "--user", mapping, "--net", "--"]
        try:
            r = subprocess.run(pre + [true], env={"PATH": SYSTEM_PATH, "LANG": "C.UTF-8"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, timeout=10)
        except (OSError, subprocess.SubprocessError) as e:
            why = str(e)
            continue
        if r.returncode == 0:
            return pre, None
        why = r.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["exit %d" % r.returncode]
        why = why[0]
    return None, "a user and network namespace cannot be made here (unshare: %s)" % esc(why)


def exec_runner():
    return None, NO_RUNNER


def kill_group(pgid):
    try:
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        pass


def run_exec(c, copy, spec_file, work, prefix):
    """In a process group of its own, which is killed as a whole when the time is up and after the check exits."""
    if prefix is None:
        return "not-run", []
    env = {"PATH": SYSTEM_PATH, "LANG": "C.UTF-8", "HOME": work, "TMPDIR": work}
    try:
        proc = subprocess.Popen(prefix + [os.path.join(copy, c["run"]), spec_file], cwd=work, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        return "not-run", [{"where": c["run"], "text": "could not be started (%s)" % esc(e.strerror or e)}]
    deadline, tail, late = time.monotonic() + EXEC_SECONDS, b"", False
    try:
        fd = proc.stdout.fileno()
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                late = True
                break
            if not select.select([fd], [], [], left)[0]:
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            tail = (tail + chunk)[-EXEC_TAIL:]
        if not late:
            try:
                proc.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                late = True
    finally:
        kill_group(proc.pid)                      # whatever the check left running too
        proc.stdout.close()
        proc.wait()
    if late:
        return "fail", [{"where": c["run"], "text": "did not finish in %d seconds" % EXEC_SECONDS}]
    if proc.returncode == 0:
        return "pass", []
    lines = tail.decode("utf-8", "replace").splitlines()[-8:]
    return "fail", [{"where": c["run"], "text": "exit %d" % proc.returncode}] + [{"where": c["run"], "text": esc(ln)} for ln in lines]


def media_dir():
    import paths
    return os.path.join(paths.conf(), "packs", "media")


def member_run():
    """A member's run can name a library it filled itself, whose approval record vouches for itself: so `check` refuses it any medium with an executable check."""
    try:
        import marshal_refs
        return marshal_refs.in_member_run()
    except Exception:  # a test that cannot be made counts as a member's run
        return True


def library_names():
    d = media_dir()
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    return [n for n in names if SLUG.match(n) and stat.S_ISDIR(os.lstat(os.path.join(d, n)).st_mode)]


def approval(p):
    """(state, approved hash, content hash)."""
    want, have = C.approved_of(p), C.content_hash(p)
    return ("unapproved" if not want else "approved" if want == have else "drift"), want, have


def record(p):
    try:
        with open(os.path.join(p, ".pack.json"), "rb") as f:
            d = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def copy_pack(src, dst):
    """Read once by descriptor; nothing is written when the read has a finding."""
    t = Tree(src)
    if t.findings:
        return t.findings[0]
    os.mkdir(dst, 0o700)
    for r in t.dirs:                              # in walk order: a directory before what is below it
        os.mkdir(os.path.join(dst, r), 0o700)
    out = [(r, data, 0o700 if x else 0o600) for r, (data, x) in t.files.items()]
    if t.record is not None:
        out.append((".pack.json", t.record, 0o600))
    for r, data, mode in out:
        fd = os.open(os.path.join(dst, r), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    return None


def refuse_invalid(verb, name, f):
    import refusal
    pairs = [("verb", verb), ("name", name if refusal.clean_text(name) else "?"), ("rule", f["rule"])]
    if refusal.clean_text(f["file"]):
        pairs.append(("file", f["file"]))
    return refusal.refuse("medium-invalid", pairs)


def pack_of(verb, name):
    """The path, or None after the message."""
    if not SLUG.match(name):
        raise Usage("%s: %s is not a pack name" % (verb, esc(name)))
    p = os.path.join(media_dir(), name)
    try:
        st = os.lstat(p)
    except OSError:
        sys.stderr.write("qargi: %s: no medium %s in the library (qargi medium list; qargi packs seed adds the shipped ones)\n" % (verb, name))
        return None
    if not stat.S_ISDIR(st.st_mode):
        sys.stderr.write("qargi: %s: the library's media/%s is not a directory; nothing was read\n" % (verb, name))
        return None
    return p


def cmd_list(args):
    if args:
        raise Usage("usage: qargi medium list")
    names = library_names()
    if not names:
        print("no medium packs in the library (qargi packs seed adds the shipped ones)")
        return 0
    for n in names:
        p = os.path.join(media_dir(), n)
        state = approval(p)[0]
        found, pack = lint(p, n)
        if found:                                 # no field of a pack that breaks a rule is printed: it may be one the secret scan flags
            print("%-20s %-8s %-6s %-10s invalid: %d finding%s (qargi medium show %s)" % (n, "?", "?", state, len(found), "" if len(found) == 1 else "s", n))
            continue
        m = pack["medium"]
        print(esc("%-20s %-8s %-6s %-10s %s" % (n, m["version"], m["produce"]["mode"], state, m["description"])))
    return 0


def finding_line(head, f):
    """Without the file and text when the secret scan flags them."""
    line = "%s %s [%s] %s" % (head, f["file"], f["rule"], f["text"])
    if SECRET_TEXT.search(line):
        line = "%s (a file name) [%s] (a finding that quotes text that looks like a credential)" % (head, f["rule"])
    return esc(line)


def describe_check(c):
    if "run" in c:
        return "executable %s, not run in this stage (no runner hides the host from it), so the spec is not checked" % c["run"]
    p = c.get("params") or {}
    b = c["builtin"]
    if b == "count":
        what = "%s has %d to %d items" % (p["path"], p["min"], p["max"])
    elif b == "words":
        what = "each %s has %d to %d words" % (p["path"], p["min"], p["max"])
    elif b == "derived-text":
        what = "each %s[].%s from its %s (rule %s)" % (p["items"], p["field"], p["from"], p["rule"])
    elif b == "reading-level":
        what = "%s of %s" % (p["formula"], p["path"])
    elif b == "names-consistent":
        what = "the names of %s, as written in %s" % (p["names"], ", ".join(p["texts"]))
    else:
        what = "no control, bidi or invisible formatting character in any key or text%s" % (" (a newline allowed)" if p.get("allow_newline") else "")
    return "built in %s: %s" % (b, what)


def gates(c):
    return c.get("gate", c.get("builtin") != "reading-level")


def cmd_show(args):
    if len(args) != 1:
        raise Usage("usage: qargi medium show NAME")
    p = pack_of("medium show", args[0])
    if p is None:
        return 1
    state, want, have = approval(p)
    found, pack = lint(p)
    rec = record(p)
    origin = rec.get("origin") if isinstance(rec.get("origin"), dict) else {}
    m = pack["medium"] if pack and not found else None
    if m:
        print(esc("medium %s %s: %s" % (m["name"], m["version"], m["description"])))
    else:
        print("medium %s" % args[0])
    print("approval: %s (content %s%s%s)" % (state, have, ", approved %s" % want if want and want != have else "",
                                               "; origin %s" % esc(origin.get("type")) + (" %s" % esc(origin.get("version")) if origin.get("version") else "") if origin.get("type") else ""))
    if found:                                     # no field of the pack: it may hold what the secret scan flags
        for f in found:
            print(finding_line("invalid:", f))
        return 1
    if m:
        pr = m["produce"]
        print("produce: mode %s, modality %s, spec %s, roles %s; requires skills: %s" % (pr["mode"], pr["modality"], pr["spec"], ", ".join(pr["roles"]),
                                                                                           ", ".join(pr["requires_skills"]) or "none"))
        print("media types: %s" % ", ".join(m["media_types"]))
        if "output_media_types" in pr:
            print("rendered media types: %s" % ", ".join(pr["output_media_types"]))
        if "generator_needs" in m:
            g = m["generator_needs"]
            print(esc("generator needs: modality %s, unit %s, constraints %s" % (g["modality"], g["unit"], json.dumps(g["constraints"], sort_keys=True))))
        if "render" in m:
            rq = m["render"]["request"]
            print(esc("render (qargi render launch, the lead's): one item of %s[] at a time; the request takes %s" % (
                m["render"]["items"], "; ".join("%s from %s" % (k, rq[k]["from"]) if "from" in rq[k] else "%s = %s" % (k, json.dumps(rq[k]["const"]))
                                                for k in sorted(rq)))))
        ev = m["evidence"]
        print("checks, in order (state checked: every check that gates passed; a check marked report only reports):")
        print("  %-20s %-6s %s" % ("schema", "gate", "built in: the spec matches spec.schema.json (always first)"))
        for c in ev["checks"]:
            print(esc("  %-20s %-6s %s" % (c["name"], "gate" if gates(c) else "report", describe_check(c))))
        print("judges (qargi medium judge runs one as a read-only review; a judge may block an item, never accept it):")
        if not ev["judges"]:
            print("  none")
        for j in ev["judges"]:
            base = "rubrics/%s/anchors/" % j["rubric"]
            counts = {"pass": 0, "block": 0}
            for rel, (raw, _) in pack["files"].items():
                if rel.startswith(base):
                    a, _ = load_json(raw, rel)
                    if isinstance(a, dict) and a.get("expect") in counts:
                        counts[a["expect"]] += 1
            print("  %-20s scale %d to %d, blocks below %d, anchors %d pass and %d block, anchor pass rate %d%%, independence %s, criteria %s"
                  % (j["rubric"], j["scale"][0], j["scale"][1], j["blocks_below"], counts["pass"], counts["block"], j["anchors_pass_rate"], j["independence"],
                     ", ".join(j["criteria"])))
        pv = ev["provenance"]
        print("provenance: embedded %s, sidecar %s, signature %s; hashes %s" % (pv["embedded"], pv["sidecar"], pv["signature"], ev["hashes"]))
        rv = m["review"]
        print("review: fields %s; decisions %s; template %s" % (", ".join(rv["fields"]), ", ".join(rv["decisions"]), rv["template"]))
        ac = m["acceptance"]
        print("acceptance: by the owner only, %s, once the item is %s" % ("each item on its own" if ac["grain"] == "single" else "as a set", " and ".join(ac["requires"])))
        eg = m["egress"]
        print("egress (a later stage): only %s may leave the machine; everything else stays" % (", ".join(eg["allowed"]) or "nothing"))
        print("egress to a judge: %s" % ("a judge, whose runtime sends its brief to a hosted model, may receive %s; a candidate with another field is not judged"
                                         % ", ".join(eg["judge"]) if eg.get("judge") else "none declared: no hosted judge receives a candidate of this medium"))
        rt = m["rights"]
        print(esc("rights: terms %s, dated %s; recorded per item: %s; consent required for: %s" % (rt["terms_ref"] or "none", rt["terms_date"] or "none",
                                                                                              ", ".join(rt["record"]) or "nothing", ", ".join(rt["consent_required_for"]) or "nothing")))
        print("states: checked (qargi medium check), judged (qargi medium judge, then judge-record; qargi medium judged lists them), accepted (the owner's decision, a later stage)")
    return 0


def cmd_lint(args):
    name, rest = None, []
    while args:
        a = args.pop(0)
        if a == "--name":
            if not args or name is not None:
                raise Usage("usage: qargi medium lint DIR [--name NAME]")
            name = args.pop(0)
        elif a.startswith("-"):
            raise Usage("usage: qargi medium lint DIR [--name NAME]")
        else:
            rest.append(a)
    if len(rest) != 1 or name == "":
        raise Usage("usage: qargi medium lint DIR [--name NAME]")
    found, _ = lint(rest[0], name)
    for f in found:
        print(finding_line("FAIL", f))
    print("medium lint: %s" % ("fail (%d)" % len(found) if found else "ok"))
    sys.stdout.flush()
    if found:
        refuse_invalid("medium lint", name or os.path.basename(os.path.abspath(rest[0])), found[0])
        return 1
    return 0


def read_spec(path):
    """No part of the path may be a link; a pipe or a device is never opened. OSError with the reason."""
    import packs_manifest as PM
    parts = [x for x in path.split("/") if x not in ("", ".")]
    if not parts:
        raise OSError(0, "it names no file")
    dfd = os.open("/" if path.startswith("/") else ".", PM.DIR_FLAGS)
    try:
        for part in parts[:-1]:
            try:
                nfd = os.open(part, PM.DIR_FLAGS, dir_fd=dfd)
            except OSError as e:
                try:
                    link = stat.S_ISLNK(os.stat(part, dir_fd=dfd, follow_symlinks=False).st_mode)
                except OSError:
                    link = False
                raise OSError(0, "its path goes through %s, a symbolic link" % esc(part) if link else (e.strerror or str(e))) from None
            os.close(dfd)
            dfd = nfd
        lst = os.stat(parts[-1], dir_fd=dfd, follow_symlinks=False)
        if stat.S_ISLNK(lst.st_mode):
            raise OSError(0, "it is a symbolic link")
        if not stat.S_ISREG(lst.st_mode):
            raise OSError(0, "not a regular file")
        if lst.st_size > MAX_SPEC:
            raise OSError(0, "larger than %d bytes" % MAX_SPEC)
        why, _, _, _, raw = PM.read_at(dfd, parts[-1], lst, limit=MAX_SPEC, one_link=True)
        if why:
            raise OSError(0, {"hard-link": "it has a second name (a hard link)", "not-regular": "not a regular file",
                              "changed": "it changed while it was read"}.get(why, "it cannot be read"))
        return raw
    finally:
        os.close(dfd)


def cmd_check(args):
    as_json = "--json" in args
    rest = [a for a in args if a != "--json"]
    if len(rest) != 2 or args.count("--json") > 1 or any(a.startswith("-") and a != "-" for a in rest):
        raise Usage("usage: qargi medium check NAME SPEC_FILE [--json]")
    name, spec_file = rest
    verb = "medium check"
    p = pack_of(verb, name)
    if p is None:
        return 1
    try:
        raw = read_spec(spec_file)
    except OSError as e:
        sys.stderr.write("qargi: %s: the spec file %s cannot be read (%s)\n" % (verb, esc(spec_file), esc(e.strerror or e)))
        return 1
    work = tempfile.mkdtemp(prefix="qargi-medium.")
    try:
        copy = os.path.join(work, "pack")
        bad = copy_pack(p, copy)
        if bad:
            return refuse_invalid(verb, name, bad)
        return check_copy(verb, name, copy, raw, spec_file, as_json)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check_copy(verb, name, copy, raw, spec_file, as_json=False):
    """Everything is read from copy, a private copy of the pack, never from the library again. Returns the exit status of `medium check`."""
    import refusal
    work = os.path.dirname(copy)
    want, have = C.approved_of(copy), C.content_hash(copy)
    if not want or want != have:
        return refusal.refuse("medium-unapproved", [("verb", verb), ("name", name), ("approval", "drift" if want else "unapproved")])
    found, pack = lint(copy, name)
    if found:
        return refuse_invalid(verb, name, found[0])
    m, spec_root = pack["medium"], pack["spec_root"]
    if any("run" in c for c in m["evidence"]["checks"]) and member_run():
        return refusal.refuse("medium-member-exec", [("verb", verb), ("name", name)])
    approved_exec = set(record(copy).get("exec") or [])
    results = []
    spec, why = load_json(raw, "the spec")
    bad = []
    if why:
        bad.append(("", why))
    else:
        validate(spec, spec_root, spec_root, "", bad)
    results.append({"name": "schema", "source": "schema", "builtin": None, "gate": True, "result": "fail" if bad else "pass", "measure": None,
                    "findings": [{"where": esc(w) or "the spec", "text": t} for w, t in bad[:MAX_FINDINGS]]})
    prefix, why_not = (None, None)
    if any("run" in c for c in m["evidence"]["checks"]) and not bad:
        prefix, why_not = exec_runner()
    spec_copy = os.path.join(work, m["produce"]["spec"])
    with open(spec_copy, "wb") as f:
        f.write(raw)
    os.chmod(spec_copy, 0o400)
    for c in m["evidence"]["checks"]:
        row = {"name": c["name"], "source": "exec" if "run" in c else "builtin", "builtin": c.get("builtin"), "gate": gates(c), "measure": None, "findings": []}
        if bad:
            row["result"] = "not-run"
            row["findings"] = [{"where": "the spec", "text": "not run: the spec does not match spec.schema.json"}]
        elif "run" in c:
            if c["run"] not in approved_exec:
                row["result"], row["findings"] = "not-run", [{"where": c["run"], "text": "the pack's approval does not name this executable"}]
            else:
                row["result"], row["findings"] = run_exec(c, copy, spec_copy, work, prefix)
                if prefix is None:
                    row["findings"] = [{"where": c["run"], "text": "not run: %s" % why_not}]
        else:
            row["result"], row["measure"], row["findings"] = run_builtin(c, spec)
        if not row["gate"] and row["result"] == "fail":
            row["result"] = "report"                  # a check that does not gate decides nothing
        results.append(row)
    checked = all(r["result"] in ("pass", "report") for r in results)
    doc = {"schema": 1, "kind": "qargi-medium-check",
           "medium": {"name": m["name"], "version": m["version"], "content": have, "approval": "approved"},
           "spec": {"path": spec_file, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)},
           "checks": results, "checked": checked, "judged": False, "accepted": False}
    if as_json:
        sys.stdout.write(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        return 0 if checked else 1
    print(esc("medium %s %s (content %s, approved)" % (m["name"], m["version"], have)))
    print(esc("spec %s sha256 %s (%d bytes)" % (spec_file, doc["spec"]["sha256"], len(raw))))
    for r in results:
        extra = ""
        if r["measure"] is not None:
            extra = "  %s %.2f" % (c_formula(m, r["name"]), r["measure"] / 100)
        print(("%-20s %s%s%s" % (esc(r["name"]), r["result"], "" if r["gate"] else " (gates nothing)", extra)).rstrip())
        for x in r["findings"]:
            print(esc("  %s: %s" % (x["where"], x["text"])))
    failed = sum(1 for r in results if r["gate"] and r["result"] != "pass")
    print("state: %s; judged: no (a judge's record is apart from the checks: qargi medium judged NAME); accepted: no (the owner's decision)"
          % ("checked" if checked else "not checked (%d of %d gating checks did not pass)" % (failed, sum(1 for r in results if r["gate"]))))
    return 0 if checked else 1


def c_formula(m, name):
    for c in m["evidence"]["checks"]:
        if c["name"] == name:
            return (c.get("params") or {}).get("formula", "")
    return ""


VERBS = {"list": cmd_list, "show": cmd_show, "check": cmd_check, "lint": cmd_lint}
JUDGE_VERBS = ("judge", "judge-record", "judged")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or (argv[0] not in VERBS and argv[0] not in JUDGE_VERBS):
        sys.stderr.write("usage: qargi medium list | show NAME | check NAME SPEC_FILE [--json] | lint DIR [--name NAME] | judge NAME SPEC_FILE --rubric ID --scratch DIR "
                         "| judge-record RUN [--json] | judged NAME [SPEC_SHA]\n")
        return 2
    try:
        if argv[0] in JUDGE_VERBS:
            import medium_judge
            return medium_judge.VERBS[argv[0]](argv[1:])
        return VERBS[argv[0]](argv[1:])
    except Usage as e:
        sys.stderr.write("qargi: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())

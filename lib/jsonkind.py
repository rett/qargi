#!/usr/bin/env python3
"""The kinds of the JSON documents qargi prints for a program to read: the registry files of lib/kinds/ and the checker of a document against one.

  jsonkind.py check                    every file of lib/kinds/ is a well-formed registry file, and the kinds are unique
  jsonkind.py check FILE|-             one registry file (- reads standard input)
  jsonkind.py validate KIND FILE|-     a document against the registry file lib/kinds/KIND.json (- reads standard input)
  jsonkind.py manifest                 the manifest of the registry files (what lib/kinds/MANIFEST.json holds) on standard output
  jsonkind.py manifest --check         exit 0 when lib/kinds/MANIFEST.json is what `manifest` prints now, 1 when it is not

The manifest (lib/kinds/MANIFEST.json, format 1) lists each kind with its status, its schema integer, the sha256 of its registry file and, as `frozen`,
the sha256 of each frozen copy of it (tests/fixtures/json/KIND/vN/registry.json, keyed by N), sorted by kind, so that a program that pins the sha256 of the
manifest pins every registry file, every frozen copy and every integer at once. The live file of a kind may differ from the frozen copy of its integer in its
envelope (a registry format that adds a key, `writes` and `forms` of format 2), and the two hashes say so. It is not a registry file: the directory check
leaves it alone, and tests/test_json_registry.py fails when the committed file is not what `manifest` prints now.

`writes` says what each form of a verb writes: an object with one entry for each string of `verbs`, either an array of {target, when} (target one of
WRITE_TARGETS, in the order of that table, each at most once; `when` one line saying under what condition the target may be written; the list is an upper
bound, and [] means the form writes nothing) or the string "emitter" (the string is not a form of its own: the document is printed by other verbs, and what was
written is theirs; only for a `verbs` entry that is no command line). `forms` says how a call is mapped to its entry: {ignore: [options], precedence:
[options]}; a consumer drops every option of `ignore` with its value, keeps of the options of `precedence` that the call carries the first one in `precedence`
and drops the rest, and what is left is the key. A frozen copy is judged by its `document` alone (check_shape): its envelope is the format of its day.

A registry file (format 2) has an envelope of qargi's own keys (registry, kind, schema, status, since, stream (stdout, stderr, or none for a
draft that a verb reads and never prints), verbs, about, writes, forms, history) and `document`, the shape of the document in the keyword subset that lib/provider.py reads for provider definitions: type, enum,
const, pattern, required, properties, items, additionalProperties (a shape for a map, never false) and a local $ref to $defs of the
document. The format check adds what the subset cannot say: the type `number` does not exist (every number is an integer), a document
names its two markers `schema` and `kind`, a field added after the pin is never required, and a reserved field may be null. The
annotations x-text, x-since, x-when, x-reserved, x-open, x-ordered and x-bound, and description, are ignored by a tool that does not know
them.

A document is checked as the rules R-J1 to R-J6 say: one JSON object with `schema` (an integer) and `kind` (a string) equal to the
registry's, no number but an integer within plus or minus 2^53 - 1 (a fraction, an exponent, NaN and Infinity are findings), no
duplicate key, and the shape of `document`. The parser's hooks find what a parsed value no longer shows (a float, a non-finite constant,
a duplicate key), so the text is parsed here and never by the caller.

Each finding is a pair (rule, path) with a sentence: the rule is one of RULES, the path is JSONPath-like ($.features[0].lead). The
command line prints one line per finding on standard error, `LABEL: RULE PATH: sentence`, at most MAX_FINDINGS.

Exit status: 0 valid, 1 invalid (a finding per line on stderr), 2 usage, an unreadable input, an unknown kind or a registry file that is
not well formed. Run as python3 -I lib/jsonkind.py, standard library only."""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
KINDS_DIR = os.path.join(HERE, "kinds")
REGISTRY_FORMAT = 2
MANIFEST_NAME = "MANIFEST.json"
MANIFEST_FORMAT = 1
MAX_INT = 2 ** 53 - 1                 # R-J5: a reader that holds numbers as 64-bit floats loses nothing
MAX_FINDINGS = 100
MAX_DEPTH = 64                        # nesting of a registry shape

KIND_RE = re.compile(r"^qargi-[a-z0-9]+(-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
REF_RE = re.compile(r"^#/\$defs/([A-Za-z0-9_-]+)$")
KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")

ENVELOPE = ("registry", "kind", "schema", "status", "since", "stream", "verbs", "about", "writes", "forms", "history", "document")
STATUSES = ("pinned", "draft")
STREAMS = ("stdout", "stderr", "none")        # none: a draft kind that a verb reads and no verb prints
TYPES = ("object", "array", "string", "integer", "boolean", "null")      # no `number`: R-J5
SHAPE_KEYS = ("type", "enum", "const", "pattern", "required", "properties", "items", "additionalProperties", "$ref")
ANNOTATIONS = ("description", "x-text", "x-since", "x-when", "x-reserved", "x-open", "x-ordered", "x-bound")
EMITTER = "emitter"
COMMAND_LINE_RE = re.compile(r"^[a-z][a-z0-9-]*( ([a-z][a-z0-9-]*|[A-Z][A-Z0-9_]*|--[a-z][a-z0-9-]*))*$")      # a verb string that is a command line (NAME, FILE: a place for an argument)
OPTION_RE = re.compile(r"^--[a-z][a-z0-9-]*$")

# What a form of a verb may write: the closed vocabulary of the targets of `writes`, in the order a list holds them (also the table of
# docs/reference/json-output.md). Each word says what is written; the `when` of an entry says under which condition.
WRITE_TARGETS = {
    "marshal-record": "$QARGI_STATE/features/PROJECT-NAME.json and its .lock (local backend)",
    "refs-cache": "the repository's local refs under refs/qargi/ that a fetch updates, and the stamp $QARGI_STATE/marshal/PROJECT.remote after a fetch that worked",
    "observation-cache": "$QARGI_STATE/features/.observed-PROJECT.json and the lock file $QARGI_STATE/features/.refs-PROJECT.lock",
    "acceptance-marks": "$QARGI_STATE/features/.accepted-r2-PROJECT.json (integrity advisory or strict)",
    "audit-log": "one line of qargi's audit log",
    "named-file": "the file the form names (FILE): mode 600, never overwritten",
    "handoff-stamp": "$QARGI_STATE/handoff/PROJECT.json",
    "qargi-setup": "what qargi's setup makes when it is missing: the first load of lib/lib.sh makes the directories $QARGI_CONF and $QARGI_STATE (and the qargi root when "
                   "neither is set), mode 700, and the files $QARGI_CONF/instances.json, $QARGI_STATE/sessions.json and $QARGI_CONF/agents.json, mode 600; project_load makes the directory "
                   "$QARGI_STATE/releases (not under QARGI_DRY=1); the first run of a packs verb makes the packs library $QARGI_CONF/packs (skills/, tools/ and links.json), which the render check of a handoff runs",
    "temp-file": "a temporary file under $QARGI_STATE that the verb removes before it exits (for example .marshal-override.XXXXXX of --assume-unreachable-ok)",
    "capability-record": "$QARGI_STATE/capabilities/PROJECT.jsonl (mode 600, in a directory of mode 700, written whole beside itself and renamed over) and its lock file $QARGI_STATE/capabilities/.PROJECT.lock",
    "noticed-events": "a disposition line appended to $QARGI_STATE/events.jsonl, the events of the noticed notes",
    "research-cache": "$QARGI_STATE/research/cache/ (the typed values of each page fetched) and the request log $QARGI_STATE/research/fetch.log, mode 600 in directories of mode 700",
    "judge-log": "one line appended to $QARGI_STATE/media/judge/judged.jsonl, the lead's judge log (mode 600, in directories of mode 700)",
    "artifact-store": "an object of the artifact store $QARGI_STATE/artifacts (mode 400, linked into place, never over a file) and one line appended to its index, index.jsonl",
    "render-gate": "the render gate's state: its key $QARGI_STATE/render-gate/gate_ed25519 (made on first use, mode 600) and, under $QARGI_STATE/render-gate/envelopes, an envelope's directory, its intent journal and its held receipts (mode 600, in directories of mode 700)",
    "render-files": "the pointer DIR/SLOT.EXT.pointer.json and the production record DIR/SLOT.EXT.production.json of a fetched output, never written over another file",
    "lead-state-bundle": "the bundle of the lead's state in DIR (made new or empty, outside every repository and the qargi directories): manifest.json, the handoff note, config/, records/, memory/ and repo.bundle, mode 600 in directories of mode 700",
    "lead-state-import": "the record of an import $QARGI_STATE/lead-state/import-DIGEST.json and its lock, the files of the bundle's manifest at their places below QARGI_HOME (written where none is, merged as the plan says, never over another file), the records of the releases below $QARGI_STATE/lead-state/imported/, the lines of the history this seat lacks, and the refs of repo.bundle in the repository (created, or moved forward)",
}

# Every rule a finding can name, with its sentence. The first group is the rules of a document (R-J1 to R-J6 and section 5.2 of the design),
# the second the rules of the registry format.
RULES = {
    "invalid-json": "the text is not JSON (or not UTF-8)",
    "truncated": "the text ends before the object closes",
    "two-documents": "a second value follows the first",
    "not-an-object": "the document is not one JSON object",
    "schema-missing": "no `schema`",
    "schema-string": "`schema` is a string",
    "schema-float": "`schema` is written with a fraction or an exponent",
    "schema-unknown": "`schema` is an integer the kind does not have",
    "kind-missing": "no `kind`",
    "kind-wrong": "`kind` names another kind",
    "required-missing": "a required field is absent",
    "type-wrong": "a value of another type than declared",
    "integer-string": "an integer field written as a string",
    "enum-unknown": "a word outside the enum",
    "null-not-allowed": "null in a field that is not nullable",
    "const-wrong": "a value other than the declared constant",
    "pattern-mismatch": "a string that does not match the declared pattern",
    "integer-float": "a number with a fraction or an exponent (every number is an integer)",
    "non-finite": "NaN or Infinity",
    "integer-range": "an integer beyond plus or minus 9007199254740991",
    "duplicate-key": "a key written twice in one object",
    "too-deep": "the document is nested too deeply to be read",
    "registry-not-object": "a registry file is one JSON object",
    "registry-version": "`registry` is not the format number 2",
    "envelope-missing": "a key of the envelope is absent",
    "envelope-unknown": "a key the envelope does not have",
    "envelope-type": "an envelope key of the wrong type or form",
    "kind-name": "`kind` is not qargi- and a lower-case name",
    "schema-number": "`schema` is not an integer of 1 or more",
    "status-value": "`status` is not pinned or draft",
    "since-form": "`since` is not a version of the form N.N.N",
    "stream-value": "`stream` is not stdout, stderr or none",
    "stream-none-pinned": "a pinned kind has `stream` stdout or stderr: none is for a draft that a verb reads and never prints",
    "writes-forms": "the keys of `writes` are not exactly `verbs`, or `forms` does not map a call to them (an option in a key that is not in `precedence`, an option of `ignore` in a key, "
                    "an option in both lists, a key with two options of `precedence`)",
    "writes-entry": "an entry of `writes` is not an array of {target, when} with `when` one line of text (or the string emitter)",
    "writes-target": "a target outside the vocabulary of WRITE_TARGETS",
    "writes-order": "a target is repeated within one form, or the targets are not in the order of the vocabulary",
    "writes-emitter": "the string emitter on a form that is a command line: it is for a kind whose document other verbs print",
    "history-entry": "an entry of `history` is not {schema, since, change}",
    "history-order": "`history` is not one entry per integer, ascending, ending at `schema`",
    "history-since": "`since` is not the version of the first entry of `history`",
    "document-not-object": "`document` is not a shape of type object",
    "document-markers": "`document` does not require and fix `schema` and `kind` as the envelope has them",
    "node-not-object": "a shape node is not an object",
    "keyword-unknown": "a keyword outside the subset and the annotations",
    "keyword-needs-type": "a keyword that needs a type the node does not declare",
    "type-number": "the type `number` is not allowed: every number is an integer",
    "type-unknown": "a type outside object, array, string, integer, boolean and null",
    "enum-shape": "`enum` is not a non-empty list of distinct scalars",
    "const-shape": "`const` is not a scalar",
    "value-type-mismatch": "a `const` or `enum` word that the declared type excludes",
    "pattern-invalid": "`pattern` is not a regular expression",
    "required-shape": "`required` is not a list of distinct names",
    "required-unknown": "`required` names a field that `properties` does not declare",
    "required-after-pin": "a field added after the pin (x-since later than `since`) is required",
    "properties-shape": "`properties` is not an object of shape nodes",
    "items-shape": "`items` is not one shape node",
    "additional-shape": "`additionalProperties` is not a shape node (false is never written: a reader must accept unknown fields)",
    "ref-form": "`$ref` is not #/$defs/NAME",
    "ref-unresolved": "`$ref` names a definition that `$defs` does not hold",
    "ref-cycle": "`$ref` leads back to itself without a shape in between",
    "ref-siblings": "a node with `$ref` carries a keyword of the subset: only annotations may stand beside it",
    "defs-shape": "`$defs` is not an object of shape nodes, or stands below the root of the document",
    "annotation-type": "an annotation of the wrong type",
    "annotation-misplaced": "an annotation on a node it does not fit (x-text needs string, x-open an enum, x-ordered an array)",
    "reserved-not-null": "a reserved field whose type excludes null",
    "too-nested": "the shape is nested too deeply",
    "directory-entry": "a file in lib/kinds/ that is not a plain .json file",
    "directory-empty": "the registry directory holds no file",
    "directory-unreadable": "the registry directory cannot be read",
    "file-name": "the file is not named after its kind",
    "kind-duplicate": "two files name the same kind",
}


class Finding(tuple):
    """(rule, path) with a sentence (message) and, from a directory check, the file (where)."""
    def __new__(cls, rule, path, message, where=""):
        self = tuple.__new__(cls, (rule, path))
        self.message, self.where = message, where
        return self

    rule = property(lambda self: self[0])
    path = property(lambda self: self[1])

    def line(self, label=""):
        return "%s: %s %s: %s" % (self.where or label, self[0], self[1], self.message)


class RegistryError(Exception):
    """A registry file that is not well formed: findings holds why."""
    def __init__(self, label, findings):
        Exception.__init__(self, "the registry file %s is not well formed (%s)" % (label, "; ".join("%s %s" % (f[0], f[1]) for f in findings[:3])))
        self.label, self.findings = label, findings


# ---- the parser -----------------------------------------------------------------------------------------------------------

class Flt(float):
    """A number written with a fraction or an exponent: the parser hook for floats gives this, so the value is found where it stands."""


class NonFinite(str):
    """NaN, Infinity or -Infinity: the parser hook for constants gives this."""


class Obj(dict):
    """An object; dups holds the keys that were written more than once (the last value stays)."""
    dups = ()


def _pairs(items):
    o, dups = Obj(), []
    for k, v in items:
        if k in o:
            dups.append(k)
        o[k] = v
    o.dups = tuple(dups)
    return o


def q(v, n=60):
    """A value for a sentence: JSON, plain ASCII, cut."""
    s = json.dumps(v if isinstance(v, (str, int, bool, type(None))) else str(v), ensure_ascii=True)
    return s if len(s) <= n else s[:n - 3] + "..."


def p_key(path, key):
    return path + ("." + key if KEY_RE.match(key) else "[%s]" % json.dumps(key, ensure_ascii=True))


def parse(text):
    """-> (value, None) or (None, Finding). text is str or bytes. The hooks: floats, constants and duplicate keys stay visible in the value."""
    if isinstance(text, (bytes, bytearray)):
        try:
            text = bytes(text).decode("utf-8")
        except UnicodeError:
            return None, Finding("invalid-json", "$", "the text is not UTF-8")
    if not text.strip():
        return None, Finding("truncated", "$", "the text is empty")
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_float=Flt, parse_constant=NonFinite), None
    except json.JSONDecodeError as e:
        if e.msg.startswith("Extra data"):
            return None, Finding("two-documents", "$", "a second value follows the document (character %d)" % e.pos)
        if e.pos >= len(text.rstrip()) or e.msg.startswith("Unterminated string"):
            return None, Finding("truncated", "$", "the text ends before the object closes: %s" % e.msg)
        return None, Finding("invalid-json", "$", "%s (character %d)" % (e.msg, e.pos))
    except RecursionError:
        return None, Finding("too-deep", "$", "the document is nested too deeply")
    except ValueError as e:
        return None, Finding("invalid-json", "$", str(e)[:100])


def scan(v, path, out):
    """The findings the hooks make possible: a float, a non-finite constant, an integer out of range, a duplicate key, anywhere in the value."""
    if isinstance(v, Obj):
        for k in v.dups:
            out.append(Finding("duplicate-key", p_key(path, k), "the key %s is written twice" % q(k)))
        for k, x in v.items():
            scan(x, p_key(path, k), out)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            scan(x, "%s[%d]" % (path, i), out)
    elif isinstance(v, Flt):
        out.append(Finding("schema-float" if path == "$.schema" else "integer-float", path, "a number with a fraction or an exponent: every number is an integer"))
    elif isinstance(v, NonFinite):
        out.append(Finding("non-finite", path, "%s is not a JSON value" % str(v)))
    elif isinstance(v, int) and not isinstance(v, bool) and abs(v) > MAX_INT:
        out.append(Finding("integer-range", path, "%s is beyond plus or minus %d" % (q(v), MAX_INT)))


def checked_parse(text):
    """-> (value, findings): the parse and the scan of the hooks."""
    v, f = parse(text)
    if f:
        return None, [f]
    out = []
    try:
        scan(v, "$", out)
    except RecursionError:
        out.append(Finding("too-deep", "$", "the document is nested too deeply"))
    return v, out


# ---- the registry format --------------------------------------------------------------------------------------------------

def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def version_of(s):
    return tuple(int(x) for x in s.split(".")) if isinstance(s, str) and VERSION_RE.match(s) else None


def scalar(v):
    return v is None or isinstance(v, (str, bool)) or (is_int(v) and abs(v) <= MAX_INT)


def types_of(node):
    t = node.get("type")
    return None if t is None else ([t] if isinstance(t, str) else (t if isinstance(t, list) else None))


def type_name(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, str):
        return "string"
    if isinstance(v, dict):
        return "object"
    if isinstance(v, list):
        return "array"
    return None


_PATTERNS = {}


def pattern_matches(pattern, value):
    """True when the pattern of a registry file matches the string as JSON Schema reads a pattern (ECMA-262, unanchored, no multiline): a `$`
    outside a character class ends the string itself. Python's `$` also matches before a final newline, so each such `$` is read as `\\Z`, and
    "a\\n" never matches ^a$."""
    rx = _PATTERNS.get(pattern)
    if rx is None:
        out, i, cls = [], 0, False
        while i < len(pattern):
            c = pattern[i]
            if c == "\\" and i + 1 < len(pattern):
                out.append(pattern[i:i + 2])
                i += 2
                continue
            if cls:
                cls = c != "]"
            elif c == "[":
                cls = True
                if pattern[i + 1:i + 2] == "]":            # a ] right after [ is a member of the class
                    out.append("[]")
                    i += 2
                    continue
            elif c == "$":
                c = r"\Z"
            out.append(c)
            i += 1
        rx = _PATTERNS[pattern] = re.compile("".join(out))
    return rx.search(value) is not None


def same(a, b):
    return type(a) is type(b) and a == b


def line_text(v):
    """One non-empty line of text, with nothing around it."""
    return isinstance(v, str) and bool(v.strip()) and v == v.strip() and "\n" not in v


class Format:
    """The format check of one registry file."""
    def __init__(self, reg):
        self.reg, self.out = reg, []
        self.defs = set()
        self.since = None

    def add(self, rule, path, message):
        self.out.append(Finding(rule, path, message))

    def run(self):
        reg = self.reg
        if not isinstance(reg, dict):
            self.add("registry-not-object", "$", "a registry file is one JSON object")
            return self.out
        for k in reg:
            if k not in ENVELOPE:
                self.add("envelope-unknown", p_key("$", k), "the envelope has no key %s" % q(k))
        for k in ENVELOPE:
            if k not in reg:
                self.add("envelope-missing", p_key("$", k), "the envelope needs %s" % q(k))
        if "registry" in reg and not (is_int(reg["registry"]) and reg["registry"] == REGISTRY_FORMAT):
            self.add("registry-version", "$.registry", "the format number is %d, not %s" % (REGISTRY_FORMAT, q(reg["registry"])))
        if "kind" in reg and not (isinstance(reg["kind"], str) and KIND_RE.match(reg["kind"])):
            self.add("kind-name", "$.kind", "%s is not qargi- and a lower-case name of digits and single hyphens" % q(reg["kind"]))
        if "schema" in reg and not (is_int(reg["schema"]) and 1 <= reg["schema"] <= MAX_INT):
            self.add("schema-number", "$.schema", "%s is not an integer of 1 or more" % q(reg["schema"]))
        if "status" in reg and reg["status"] not in STATUSES:
            self.add("status-value", "$.status", "%s is not pinned or draft" % q(reg["status"]))
        if "since" in reg:
            self.since = version_of(reg["since"])
            if self.since is None:
                self.add("since-form", "$.since", "%s is not a version of the form N.N.N" % q(reg["since"]))
        if "stream" in reg and reg["stream"] not in STREAMS:
            self.add("stream-value", "$.stream", "%s is not stdout, stderr or none" % q(reg["stream"]))
        elif reg.get("stream") == "none" and reg.get("status") == "pinned":
            self.add("stream-none-pinned", "$.stream", "a pinned kind is printed on stdout or stderr: `none` is for a draft that a verb reads and never prints")
        verbs = reg.get("verbs", [])
        if "verbs" in reg and not (isinstance(verbs, list) and verbs and all(isinstance(x, str) and x.strip() and x == x.strip() for x in verbs)
                                   and len(set(verbs)) == len(verbs)):
            self.add("envelope-type", "$.verbs", "`verbs` is a non-empty list of distinct, non-empty strings")
        if "about" in reg and not line_text(reg["about"]):
            self.add("envelope-type", "$.about", "`about` is one non-empty line of text")
        self.writes(reg)
        self.history(reg)
        if "document" in reg:
            self.document(reg)
        return self.out

    def writes(self, reg):
        """`writes` (one entry for each string of `verbs`) and `forms` (how a call maps to its key)."""
        verbs = reg.get("verbs") if isinstance(reg.get("verbs"), list) and all(isinstance(x, str) for x in reg.get("verbs")) else None
        forms = self.forms(reg)
        if "writes" not in reg:
            return
        w = reg["writes"]
        if not isinstance(w, dict):
            self.add("envelope-type", "$.writes", "`writes` is an object with one entry for each string of `verbs`")
            return
        if verbs is not None and set(w) != set(verbs):
            missing, extra = [v for v in verbs if v not in w], [k for k in w if k not in verbs]
            self.add("writes-forms", "$.writes", "the keys of `writes` are exactly the strings of `verbs`%s%s" % (
                "; missing: %s" % ", ".join(q(m, 50) for m in missing[:3]) if missing else "", "; not a verb: %s" % ", ".join(q(m, 50) for m in extra[:3]) if extra else ""))
        for key, val in w.items():
            here = p_key("$.writes", key)
            if val == EMITTER:
                if COMMAND_LINE_RE.match(key):
                    self.add("writes-emitter", here, "%s is a command line, whose own writes are listed: emitter is for a verb string that is no command line" % q(key, 50))
                continue
            if not isinstance(val, list):
                self.add("writes-entry", here, "an array of {target, when}, or the string emitter")
                continue
            seen, ok = [], True
            for i, e in enumerate(val):
                at = "%s[%d]" % (here, i)
                if not (isinstance(e, dict) and set(e) == {"target", "when"} and isinstance(e["target"], str) and line_text(e["when"])):
                    self.add("writes-entry", at, "an entry is {target, when} with `when` one line of text")
                    ok = False
                elif e["target"] not in WRITE_TARGETS:
                    self.add("writes-target", at + ".target", "%s is not a target of the vocabulary (%s)" % (q(e["target"]), ", ".join(WRITE_TARGETS)))
                    ok = False
                else:
                    seen.append(e["target"])
            order = [t for t in WRITE_TARGETS if t in seen]
            if ok and (len(set(seen)) != len(seen) or seen != order):
                self.add("writes-order", here, "the targets are distinct and in the order of the vocabulary (%s)" % ", ".join(WRITE_TARGETS))
            if forms is not None and COMMAND_LINE_RE.match(key):
                self.key_form(key, here, forms)

    def forms(self, reg):
        """The shape of `forms`: -> (ignore, precedence) when it is {ignore: [options], precedence: [options]}, else None (a finding says why)."""
        if "forms" not in reg:
            return None
        f = reg["forms"]
        if not (isinstance(f, dict) and set(f) == {"ignore", "precedence"} and all(isinstance(f[k], list) and all(isinstance(o, str) and OPTION_RE.match(o) for o in f[k]) and len(set(f[k])) == len(f[k]) for k in f)):
            self.add("envelope-type", "$.forms", "`forms` is {ignore: [options], precedence: [options]}: each a list of distinct options written --like-this")
            return None
        if set(f["ignore"]) & set(f["precedence"]):
            self.add("writes-forms", "$.forms", "an option is in both `ignore` and `precedence`: %s" % ", ".join(sorted(set(f["ignore"]) & set(f["precedence"]))))
        return f["ignore"], f["precedence"]

    def key_form(self, key, here, forms):
        """A key of `writes` that is a command line is its own normal form: it carries no option of `ignore`, at most one of `precedence`, and no other option
        than --json, which every call of a form of a document carries."""
        ignore, precedence = forms
        opts = [t for t in key.split() if t.startswith("--") and t != "--json"]
        bad = [o for o in opts if o in ignore]
        if bad:
            self.add("writes-forms", here, "the key carries %s, which `ignore` drops: it is not its own normal form" % bad[0])
        elif [o for o in opts if o not in precedence]:
            self.add("writes-forms", here, "the key carries %s, which is not in `precedence`" % [o for o in opts if o not in precedence][0])
        elif len(opts) > 1:
            self.add("writes-forms", here, "the key carries %s and %s, and `precedence` keeps one: it is not its own normal form" % (opts[0], opts[1]))

    def history(self, reg):
        h = reg.get("history")
        if "history" not in reg:
            return
        if not (isinstance(h, list) and h):
            self.add("envelope-type", "$.history", "`history` is a non-empty list")
            return
        seen, ok = [], True
        for i, e in enumerate(h):
            here = "$.history[%d]" % i
            if not (isinstance(e, dict) and set(e) == {"schema", "since", "change"} and is_int(e["schema"]) and 1 <= e["schema"] <= MAX_INT
                    and version_of(e["since"]) and isinstance(e["change"], str) and e["change"].strip()):
                self.add("history-entry", here, "an entry is {schema: integer of 1 or more, since: N.N.N, change: text}")
                ok = False
            else:
                seen.append(e["schema"])
        if ok and (seen != sorted(set(seen)) or seen[0] != 1 or seen != list(range(1, len(seen) + 1)) or seen[-1] != reg.get("schema")):
            self.add("history-order", "$.history", "the entries are the integers 1, 2, ... in order, and the last is `schema` (%s)" % q(reg.get("schema")))
        elif ok and self.since is not None and version_of(h[0]["since"]) != self.since:
            self.add("history-since", "$.since", "`since` is %s and the first entry of `history` says %s" % (q(reg.get("since")), q(h[0]["since"])))

    def document(self, reg):
        doc = reg["document"]
        if not (isinstance(doc, dict) and doc.get("type") == "object"):
            self.add("document-not-object", "$.document", "`document` is a shape with the type object")
            return
        defs = doc.get("$defs", {})
        self.defs = set(defs) if isinstance(defs, dict) else set()
        self.node(doc, "$.document", 0, root=True)
        props = doc.get("properties") if isinstance(doc.get("properties"), dict) else {}
        req = doc.get("required") if isinstance(doc.get("required"), list) else []
        for name in ("schema", "kind"):
            node, want = props.get(name), reg.get(name)
            if name not in req or not (isinstance(node, dict) and "const" in node and same(node["const"], want) and not (set(node) & {"type", "enum", "pattern", "$ref"})):
                self.add("document-markers", p_key("$.document.properties", name), "`%s` is required and has the const %s, as the envelope has it" % (name, q(want)))

    def node(self, node, path, depth, root=False):
        if depth > MAX_DEPTH:
            self.add("too-nested", path, "the shape is nested more than %d levels" % MAX_DEPTH)
            return
        if not isinstance(node, dict):
            self.add("node-not-object", path, "a shape node is an object")
            return
        allowed = SHAPE_KEYS + ANNOTATIONS + (("$defs",) if root else ())
        for k in node:
            if k not in allowed:
                self.add("keyword-unknown" if k != "$defs" else "defs-shape", p_key(path, k), "the keyword %s is not in the subset" % q(k))
        if "$ref" in node:
            self.ref(node, path)
        else:
            self.keywords(node, path, depth)
        self.annotations(node, path)
        if root and "$defs" in node:
            d = node["$defs"]
            if not isinstance(d, dict):
                self.add("defs-shape", path + ".$defs", "`$defs` is an object of shape nodes")
            else:
                for name, sub in d.items():
                    self.node(sub, p_key(path + ".$defs", name), depth + 1)
                for name in d:
                    self.cycle(name, d)

    def ref(self, node, path):
        r = node["$ref"]
        m = REF_RE.match(r) if isinstance(r, str) else None
        if not m:
            self.add("ref-form", path + ".$ref", "%s is not #/$defs/NAME" % q(r))
        elif m.group(1) not in self.defs:
            self.add("ref-unresolved", path + ".$ref", "$defs has no %s" % q(m.group(1)))
        for k in node:
            if k in SHAPE_KEYS and k != "$ref":
                self.add("ref-siblings", p_key(path, k), "%s stands beside $ref" % q(k))

    def cycle(self, name, defs):
        seen, cur = {name}, defs.get(name)
        while isinstance(cur, dict) and isinstance(cur.get("$ref"), str):
            m = REF_RE.match(cur["$ref"])
            if not m or m.group(1) not in defs:
                return
            if m.group(1) in seen:
                self.add("ref-cycle", "$.document.$defs." + name, "the definition leads back to itself through $ref alone")
                return
            seen.add(m.group(1))
            cur = defs[m.group(1)]

    def keywords(self, node, path, depth):
        types = types_of(node)
        if "type" in node:
            ts = node["type"]
            if not (isinstance(ts, str) or (isinstance(ts, list) and ts and all(isinstance(x, str) for x in ts) and len(set(ts)) == len(ts))):
                self.add("type-unknown", path + ".type", "`type` is a type name or a list of distinct type names")
                types = None
            else:
                for t in types:
                    if t == "number":
                        self.add("type-number", path + ".type", "every number is an integer: declare integer")
                    elif t not in TYPES:
                        self.add("type-unknown", path + ".type", "%s is not a type of the subset" % q(t))
        for kw, need in (("properties", "object"), ("required", "object"), ("additionalProperties", "object"), ("items", "array"), ("pattern", "string")):
            if kw in node and not (types and need in types):
                self.add("keyword-needs-type", p_key(path, kw), "%s needs the type %s" % (q(kw), need))
        if "const" in node:
            if not scalar(node["const"]):
                self.add("const-shape", path + ".const", "`const` is a string, an integer, a boolean or null")
            elif types and type_name(node["const"]) not in types:
                self.add("value-type-mismatch", path + ".const", "%s is not of the declared type" % q(node["const"]))
        if "enum" in node:
            e = node["enum"]
            if not (isinstance(e, list) and e and all(scalar(x) for x in e) and not any(same(a, b) for i, a in enumerate(e) for b in e[i + 1:])):
                self.add("enum-shape", path + ".enum", "`enum` is a non-empty list of distinct scalars")
            elif types:
                for x in e:
                    if type_name(x) not in types:
                        self.add("value-type-mismatch", path + ".enum", "%s is not of the declared type" % q(x))
        if "pattern" in node:
            try:
                if not isinstance(node["pattern"], str):
                    raise re.error("not a string")
                re.compile(node["pattern"])
            except re.error as e:
                self.add("pattern-invalid", path + ".pattern", "not a regular expression: %s" % e)
        props = node.get("properties")
        if "properties" in node:
            if not isinstance(props, dict):
                self.add("properties-shape", path + ".properties", "`properties` is an object of shape nodes")
                props = None
            else:
                for k, sub in props.items():
                    self.node(sub, p_key(path + ".properties", k), depth + 1)
        if "required" in node:
            r = node["required"]
            if not (isinstance(r, list) and all(isinstance(x, str) for x in r) and len(set(r)) == len(r)):
                self.add("required-shape", path + ".required", "`required` is a list of distinct names")
            elif isinstance(props, dict):
                for k in r:
                    if k not in props:
                        self.add("required-unknown", path + ".required", "%s is not declared in `properties`" % q(k))
                    elif self.since is not None and isinstance(props[k], dict) and version_of(props[k].get("x-since")) and version_of(props[k]["x-since"]) > self.since:
                        self.add("required-after-pin", path + ".required", "%s was added in %s, after the pin: it is optional for good" % (q(k), props[k]["x-since"]))
            elif props is None and "properties" not in node and r:
                self.add("required-unknown", path + ".required", "`required` without `properties`")
        if "items" in node:
            if not isinstance(node["items"], dict):
                self.add("items-shape", path + ".items", "`items` is one shape node")
            else:
                self.node(node["items"], path + ".items", depth + 1)
        if "additionalProperties" in node:
            if not isinstance(node["additionalProperties"], dict):
                self.add("additional-shape", path + ".additionalProperties", "a map is `additionalProperties` with a shape; false is never written")
            else:
                self.node(node["additionalProperties"], path + ".additionalProperties", depth + 1)

    def annotations(self, node, path):
        types = types_of(node) or []
        for k in ("x-text", "x-reserved", "x-open", "x-ordered", "x-bound"):
            if k in node and node[k] is not True:
                self.add("annotation-type", p_key(path, k), "%s is true when it is written" % q(k))
        for k in ("x-since", "x-when", "description"):
            if k in node and not (isinstance(node[k], str) and node[k].strip() and (k != "x-since" or version_of(node[k]))):
                self.add("annotation-type", p_key(path, k), "%s is %s" % (q(k), "a version N.N.N" if k == "x-since" else "non-empty text"))
        if "$ref" in node:
            return
        if node.get("x-text") is True and "string" not in types:
            self.add("annotation-misplaced", path + ".x-text", "x-text is for a node of the type string")
        if node.get("x-open") is True and "enum" not in node:
            self.add("annotation-misplaced", path + ".x-open", "x-open is for a node with an enum")
        if node.get("x-ordered") is True and "array" not in types:
            self.add("annotation-misplaced", path + ".x-ordered", "x-ordered is for a node of the type array")
        if node.get("x-reserved") is True:
            if (types and "null" not in types) or ("enum" in node and isinstance(node["enum"], list) and None not in node["enum"]) \
                    or ("const" in node and node["const"] is not None):
                self.add("reserved-not-null", path, "a reserved field may be null")


def check_registry(reg):
    """The findings of the format check of a parsed registry file (an empty list: well formed)."""
    return Format(reg).run()


def check_shape(reg):
    """The findings for `kind`, `schema`, `since` and `document` of a parsed registry file, and for nothing else: the check of a frozen copy
    (tests/fixtures/json/KIND/vN/registry.json), which is judged by its document alone because its envelope is the registry format of the day it was
    frozen. validate_doc and the rest of the document check read only these keys."""
    f = Format(reg)
    if not isinstance(reg, dict):
        f.add("registry-not-object", "$", "a registry file is one JSON object")
        return f.out
    for k in ("kind", "schema", "since", "document"):
        if k not in reg:
            f.add("envelope-missing", p_key("$", k), "the envelope needs %s" % q(k))
    if "kind" in reg and not (isinstance(reg["kind"], str) and KIND_RE.match(reg["kind"])):
        f.add("kind-name", "$.kind", "%s is not qargi- and a lower-case name of digits and single hyphens" % q(reg["kind"]))
    if "schema" in reg and not (is_int(reg["schema"]) and 1 <= reg["schema"] <= MAX_INT):
        f.add("schema-number", "$.schema", "%s is not an integer of 1 or more" % q(reg["schema"]))
    if "since" in reg:
        f.since = version_of(reg["since"])
        if f.since is None:
            f.add("since-form", "$.since", "%s is not a version of the form N.N.N" % q(reg["since"]))
    if "document" in reg:
        f.document(reg)
    return f.out


def load_shape(path):
    """-> (registry, findings): a frozen copy read, parsed with the hooks of the parser and checked by its document alone (check_shape)."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        return None, [Finding("invalid-json", "$", "cannot read: %s" % (e.strerror or "error"))]
    reg, fs = checked_parse(raw)
    if fs:
        return None, fs
    fs = check_shape(reg)
    return (None if fs else reg), fs


def load_registry(path):
    """-> (registry, findings): the file read, parsed with the hooks of the parser and format-checked."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        return None, [Finding("invalid-json", "$", "cannot read: %s" % (e.strerror or "error"))]
    return check_text(raw)


def check_text(raw):
    reg, fs = checked_parse(raw)
    if fs:
        return None, fs
    fs = check_registry(reg)
    return (None if fs else reg), fs


def check_dir(d=KINDS_DIR):
    """-> findings of every file of d, each with where set, and of the set: one kind per file, named after it."""
    out = []
    try:
        names = sorted(os.listdir(d))
    except OSError as e:
        return [Finding("directory-unreadable", "$", "cannot read %s: %s" % (d, e.strerror or "error"))]
    if not names:
        return [Finding("directory-empty", "$", "%s holds no registry file" % d)]
    kinds = {}
    for n in names:
        p = os.path.join(d, n)
        if n == MANIFEST_NAME and not os.path.islink(p) and os.path.isfile(p):      # the manifest of the registry files, no registry file itself
            continue
        if not n.endswith(".json") or n.startswith(".") or os.path.islink(p) or not os.path.isfile(p):
            out.append(Finding("directory-entry", "$", "%s is not a plain .json file" % q(n), n))
            continue
        try:
            with open(p, "rb") as f:
                reg, fs = checked_parse(f.read())
        except OSError as e:
            reg, fs = None, [Finding("invalid-json", "$", "cannot read: %s" % (e.strerror or "error"))]
        if reg is not None:
            fs = check_registry(reg)
        for f in fs:
            f.where = n
        out += fs
        kind = reg.get("kind") if isinstance(reg, dict) else None
        if isinstance(kind, str) and KIND_RE.match(kind):
            if n != kind + ".json":
                out.append(Finding("file-name", "$.kind", "the file holds the kind %s: it is named %s" % (q(kind), kind + ".json"), n))
            if kind in kinds:
                out.append(Finding("kind-duplicate", "$.kind", "%s is also the kind of %s" % (q(kind), kinds[kind]), n))
            kinds.setdefault(kind, n)
    return out


def fixtures_dir(d=KINDS_DIR):
    """tests/fixtures/json of the checkout that holds the registry directory d (lib/kinds): where the frozen copies of the registry files are."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(d))), "tests", "fixtures", "json")


def frozen_hashes(kind, d=KINDS_DIR):
    """{"N": sha256 of the bytes of KIND/vN/registry.json} of the frozen copies of a kind, N ascending as a number; {} for a kind with none (a draft)."""
    base = os.path.join(fixtures_dir(d), kind)
    try:
        versions = sorted((int(m.group(1)), n) for n in os.listdir(base) for m in [re.match(r"^v([0-9]+)$", n)] if m)
    except OSError:
        return {}
    out = {}
    for number, n in versions:
        try:
            with open(os.path.join(base, n, "registry.json"), "rb") as f:
                out[str(number)] = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            continue
    return out


def frozen_missing(d=KINDS_DIR):
    """The findings for each pinned kind of d whose frozen copy of its live integer is not where the fixtures belong (tests/fixtures/json/KIND/vN/registry.json next to
    lib/kinds): the manifest of such a tree would say `frozen: {}` for a pinned kind and `manifest --check` would call the committed file different with no reason, as
    in an install made with `install.sh --copy`, which leaves tests/ out. [] when every pinned kind has it."""
    out = []
    for kind in kind_names(d):
        try:
            with open(registry_path(kind, d), "rb") as f:
                reg, fs = check_text(f.read())
        except OSError:
            continue
        if reg is not None and reg["status"] == "pinned" and str(reg["schema"]) not in frozen_hashes(kind, d):
            out.append(Finding("directory-unreadable", "$", "the frozen copy of %s schema %d is not at %s (a tree without tests/, such as an install made with --copy, cannot make or check the manifest)" % (
                kind, reg["schema"], os.path.join(fixtures_dir(d), kind, "v%d" % reg["schema"], "registry.json")), kind + ".json"))
    return out


def manifest(d=KINDS_DIR):
    """-> (text, findings): the manifest of the registry files of d as the file lib/kinds/MANIFEST.json holds it (text is None when a registry file is
    not well formed or d holds none: the findings say which). One entry for each kind, sorted by kind: {kind, status, schema, sha256 of the file's bytes,
    frozen: {N: sha256 of the frozen copy of integer N}}."""
    fs = check_dir(d)
    if fs:
        return None, fs
    entries = []
    for kind in kind_names(d):
        with open(registry_path(kind, d), "rb") as f:
            raw = f.read()
        reg, _ = check_text(raw)
        entries.append({"kind": kind, "status": reg["status"], "schema": reg["schema"], "sha256": hashlib.sha256(raw).hexdigest(), "frozen": frozen_hashes(kind, d)})
    return json.dumps({"manifest": MANIFEST_FORMAT, "kinds": entries}, indent=1) + "\n", []


def manifest_digest(d=KINDS_DIR):
    """The sha256 of the committed manifest file of d, or None when there is none: the value a consumer pins."""
    try:
        with open(os.path.join(d, MANIFEST_NAME), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def kind_names(d=KINDS_DIR):
    try:
        return sorted(n[:-5] for n in os.listdir(d) if n.endswith(".json") and KIND_RE.match(n[:-5]))
    except OSError:
        return []


def registry_path(kind, d=KINDS_DIR):
    return os.path.join(d, kind + ".json")


# ---- a document against a kind --------------------------------------------------------------------------------------------

def resolve(node, defs):
    while isinstance(node, dict) and "$ref" in node:
        node = defs[REF_RE.match(node["$ref"]).group(1)]
    return node


def walk(v, node, defs, path, out, top=False):
    """The findings of v against the shape node. Values the scan already named (a float, a constant) are not named again."""
    if isinstance(v, (Flt, NonFinite)):
        return
    node = resolve(node, defs)
    t = type_name(v)
    types = types_of(node)
    if types and t not in types:
        if v is None:
            out.append(Finding("null-not-allowed", path, "null where %s is declared" % "/".join(types)))
        elif "integer" in types and t == "string":
            out.append(Finding("integer-string", path, "%s is a string where an integer is declared" % q(v)))
        else:
            out.append(Finding("type-wrong", path, "a value of type %s where %s is declared" % (t, "/".join(types))))
        return
    if "const" in node and not same(v, node["const"]):
        out.append(Finding("const-wrong", path, "%s is not the constant %s" % (q(v), q(node["const"]))))
        return
    if "enum" in node and not any(same(v, e) for e in node["enum"]):
        if v is None:
            out.append(Finding("null-not-allowed", path, "null is not one of %s" % ", ".join(q(e) for e in node["enum"])))
        else:
            out.append(Finding("enum-unknown", path, "%s is not one of %s" % (q(v), ", ".join(q(e) for e in node["enum"]))))
        return
    if "pattern" in node and isinstance(v, str) and not pattern_matches(node["pattern"], v):
        out.append(Finding("pattern-mismatch", path, "%s does not match %s" % (q(v), q(node["pattern"], 80))))
    if isinstance(v, dict):
        props = node.get("properties", {})
        for k in node.get("required", []):
            if k not in v and not (top and k in ("schema", "kind")):
                out.append(Finding("required-missing", p_key(path, k), "the required field %s is absent" % q(k)))
        extra = node.get("additionalProperties")
        for k, x in v.items():
            if top and k in ("schema", "kind"):
                continue
            if k in props:
                walk(x, props[k], defs, p_key(path, k), out)
            elif isinstance(extra, dict):
                walk(x, extra, defs, p_key(path, k), out)
    elif isinstance(v, list) and isinstance(node.get("items"), dict):
        for i, x in enumerate(v):
            walk(x, node["items"], defs, "%s[%d]" % (path, i), out)


def markers(doc, reg, out):
    """R-J1: `schema` and `kind` of the document are the registry's."""
    if "schema" not in doc:
        out.append(Finding("schema-missing", "$.schema", "the document has no `schema`"))
    else:
        s = doc["schema"]
        if isinstance(s, str) and not isinstance(s, NonFinite):
            out.append(Finding("schema-string", "$.schema", "%s is a string: `schema` is an integer" % q(s)))
        elif is_int(s) and abs(s) <= MAX_INT and s != reg["schema"]:
            out.append(Finding("schema-unknown", "$.schema", "the schema %d is not the one of %s (%d)" % (s, reg["kind"], reg["schema"])))
        elif not is_int(s) and not isinstance(s, (Flt, NonFinite)):
            out.append(Finding("type-wrong", "$.schema", "`schema` is an integer"))
    if "kind" not in doc:
        out.append(Finding("kind-missing", "$.kind", "the document has no `kind`"))
    else:
        k = doc["kind"]
        if not isinstance(k, str) or isinstance(k, NonFinite):
            out.append(Finding("type-wrong", "$.kind", "`kind` is a string"))
        elif k != reg["kind"]:
            out.append(Finding("kind-wrong", "$.kind", "%s is not %s" % (q(k), q(reg["kind"]))))


def validate_doc(reg, text):
    """The findings of the document text against the parsed, well-formed registry reg (an empty list: valid)."""
    doc, out = checked_parse(text)
    if doc is None and out:
        return out
    if not isinstance(doc, dict):
        return [Finding("not-an-object", "$", "the document is %s, not one JSON object" % type_name(doc))]
    markers(doc, reg, out)
    try:
        walk(doc, reg["document"], reg["document"].get("$defs", {}), "$", out, top=True)
    except RecursionError:
        out.append(Finding("too-deep", "$", "the document is nested too deeply"))
    return out


def validate(kind_file, text):
    """The findings of the document text (str or bytes) against the registry file kind_file: [] when it is valid. A registry file that is not
    well formed raises RegistryError. This is what a writer calls before it prints (R-J9)."""
    reg, fs = load_registry(kind_file)
    if reg is None:
        raise RegistryError(kind_file, fs)
    return validate_doc(reg, text)


# ---- the command line -----------------------------------------------------------------------------------------------------

USAGE = "usage: jsonkind.py check | check FILE|- | validate KIND FILE|- | manifest [--check]"


def say(*a):
    print("jsonkind: " + " ".join(a), file=sys.stderr)


def read_input(name):
    if name == "-":
        return sys.stdin.buffer.read()
    with open(name, "rb") as f:
        return f.read()


def report(findings, label):
    for f in findings[:MAX_FINDINGS]:
        print(f.line(label), file=sys.stderr)
    if len(findings) > MAX_FINDINGS:
        print("%s: and %d more findings" % (label, len(findings) - MAX_FINDINGS), file=sys.stderr)


def main(argv):
    try:
        if argv == ["check"]:
            fs = check_dir()
            report(fs, "lib/kinds")
            if not fs:
                print("ok: %d registry files in %s" % (len(kind_names()), KINDS_DIR))
            return 1 if fs else 0
        if len(argv) == 2 and argv[0] == "check":
            reg, fs = check_text(read_input(argv[1]))
            report(fs, argv[1])
            return 1 if fs else 0
        if argv in (["manifest"], ["manifest", "--check"]):
            text, fs = manifest()
            if text is None:
                report(fs, "lib/kinds")
                return 1
            fs = frozen_missing()
            if fs:
                report(fs, "lib/kinds")
                return 1
            if argv == ["manifest"]:
                sys.stdout.write(text)
                return 0
            try:
                with open(os.path.join(KINDS_DIR, MANIFEST_NAME), encoding="utf-8", newline="") as f:
                    held = f.read()
            except OSError as e:
                say("cannot read %s: %s" % (MANIFEST_NAME, e.strerror or "error"))
                return 1
            if held != text:
                say("%s is not what `manifest` prints now: python3 lib/jsonkind.py manifest > MANIFEST.new && mv MANIFEST.new lib/kinds/%s (from the top of the checkout, never with the new file inside lib/kinds)" % (MANIFEST_NAME, MANIFEST_NAME))
                return 1
            return 0
        if len(argv) == 3 and argv[0] == "validate":
            kind, name = argv[1], argv[2]
            if not KIND_RE.match(kind) or not os.path.isfile(registry_path(kind)):
                say("no kind %s (the kinds: %s)" % (q(kind), " ".join(kind_names()) or "none"))
                return 2
            reg, fs = load_registry(registry_path(kind))
            if reg is None:
                report(fs, "%s.json" % kind)
                say("the registry file of %s is not well formed" % kind)
                return 2
            fs = validate_doc(reg, read_input(name))
            report(fs, name)
            return 1 if fs else 0
    except OSError as e:
        say("cannot read %s: %s" % (q(argv[-1]), e.strerror or "error"))
        return 2
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""The one strict reader of a skill's front matter, and the check of a skill directory built on it.

  skill_meta.py check DIR [--name NAME] [--json]

checks the skill in DIR under the intended pack name NAME (default: the base name of DIR; an import stages a pack under another directory name, so
it names the pack). It prints one line per finding, `FAIL FILE:LINE [RULE] text` or `NOTE ...`, and a last line with the counts; with --json it
prints the document of the kind qargi-skill-check instead. Exit 0 when no finding fails (a NOTE is no failure), 1 when one does, 2 on a usage error.

The front matter is the block between the first line of SKILL.md, which is `---`, and the next line that is `---`; no closing line fails. The
reader takes a portable subset of YAML and fails anything else with its file and line, so that every reader, strict or lenient, reads the same
values from an accepted file:

- top-level `key: value` lines, a key being a plain name;
- a value on its key's line: a single-quoted or double-quoted scalar closed on that line, a block scalar (`|` or `>`, with an optional chomping
  indicator and indentation digit) on the lines below it, or a plain scalar that holds no `: ` and no ` #`, does not end with `:`, does not start
  with an indicator character, and is no value a full reader would type (true, no, null, ~, a number, a date): such a value must be quoted;
- one map of strings under `metadata` and one list of strings under `allowed-tools`, on the lines below the key;
- blank lines and comment lines.

Tabs, anchors, aliases, tags, flow collections, document markers, directives, a value continued on a further line, a key with no value, a control
character and duplicate keys fail. Then the values: `name` equals NAME and fits the portable form (lower-case letters and digits in words joined by
single hyphens, at most 64 characters), `description` is a string that is not blank, of at most 1024 characters, and both pass the rules of
packs/skill-rules.json. A key outside the portable set (name, description, license, compatibility, metadata, allowed-tools) is a NOTE, not a
failure. In the body of SKILL.md every relative link resolves to a file or directory inside the skill directory, and the directory holds at most
100 files and 2000000 bytes (its top-level .pack.json, qargi's own record, not counted).

Standard library only; run as python3 -I."""
import json
import os
import re
import sys
from urllib.parse import unquote

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_FILE = os.path.join(os.path.dirname(HERE), "packs", "skill-rules.json")

PORTABLE = ("name", "description", "license", "compatibility", "metadata", "allowed-tools")
NAME_FORM = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_FILES = 100
MAX_BYTES = 2000000
RECORD = ".pack.json"

KEY_LINE = re.compile(r"([^\s:][^:]*?):(?: (.*))?\Z")
KEY_FORM = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
META_KEY_FORM = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")
BLOCK_HEADER = re.compile(r"([|>])(?:([1-9])([+-]?)|([+-])([1-9]?))?\Z")
# Values a full reader types (a boolean, null, a number, a date, the merge and value keys): a plain scalar that looks like one must be quoted.
# The patterns take more than any one reader types, so that no reader types an accepted value.
TYPED = (
    re.compile(r"(?:~|null|true|false|yes|no|on|off|y|n)\Z", re.I),
    re.compile(r"[-+]?(?:[0-9][0-9_:,.]*(?:e[-+]?[0-9]+)?|\.[0-9][0-9_]*(?:e[-+]?[0-9]+)?|\.(?:inf|nan)|0[xob][0-9a-f_]+)\Z", re.I),
    re.compile(r"[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}(?:(?:t|[ ]+)[0-9]{1,2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]*)?(?:[ ]*(?:z|[-+][0-9]{1,2}(?::[0-9]{2})?))?)?\Z", re.I),
    re.compile(r"(?:<<|=)\Z"),
)
INDICATORS = "-?:,[]{}#&*!|>'\"%@`"
DQ_ESCAPES = {"0": "\0", "a": "\x07", "b": "\x08", "t": "\t", "n": "\n", "v": "\x0b", "f": "\x0c", "r": "\r", "e": "\x1b", " ": " ",
              '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029"}
DQ_HEX = {"x": 2, "u": 4, "U": 8}
# Characters no front matter holds: what YAML calls non-printable, the line breaks other than LF, and a byte order mark past the start.
BAD_CHAR = re.compile("[^\n\x20-\x7e\xa0-\u2027\u202a-\ud7ff\ue000-\ufefe\uff00-\ufffd\U00010000-\U0010ffff]")
BAD_VALUE_CHAR = re.compile("[^\n\t\x20-\x7e\xa0-\u2027\u202a-\ud7ff\ue000-\ufefe\uff00-\ufffd\U00010000-\U0010ffff]")
MISSING = object()


def finding(severity, file, line, rule, text):
    return {"severity": severity, "file": file, "line": line, "rule": rule, "text": text}


def show(s, width=48):
    """A value quoted for a finding: control characters escaped, cut at WIDTH characters."""
    t = "".join(c if c.isprintable() else "\\x%02x" % ord(c) if ord(c) < 0x100 else "\\u%04x" % ord(c) for c in s)
    return "'%s'" % (t if len(t) <= width else t[:width] + "...")


def typed(s):
    return any(p.match(s) for p in TYPED)


def lead(line):
    return len(line) - len(line.lstrip(" "))


def blank(line):
    return line.strip(" ") == ""


def comment(line):
    return line.lstrip(" ").startswith("#")


def double_quoted(s):
    """(value, rest of the line) of the double-quoted scalar that S starts with; (None, problem) when it is not closed or holds a bad escape."""
    out, i = [], 1
    while i < len(s):
        c = s[i]
        if c == '"':
            return "".join(out), s[i + 1:]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        e = s[i + 1:i + 2]
        if e == "":
            return None, "unclosed"
        if e in DQ_ESCAPES:
            out.append(DQ_ESCAPES[e])
            i += 2
        elif e in DQ_HEX:
            digits = s[i + 2:i + 2 + DQ_HEX[e]]
            if not re.fullmatch(r"[0-9A-Fa-f]{%d}" % DQ_HEX[e], digits) or int(digits, 16) > 0x10FFFF:
                return None, "the escape \\%s%s is not %d hexadecimal digits of a character" % (e, digits, DQ_HEX[e])
            out.append(chr(int(digits, 16)))
            i += 2 + DQ_HEX[e]
        else:
            return None, "\\%s is no escape of a double-quoted scalar" % e
    return None, "unclosed"


def single_quoted(s):
    out, i = [], 1
    while i < len(s):
        if s[i] == "'":
            if s[i + 1:i + 2] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), s[i + 1:]
        out.append(s[i])
        i += 1
    return None, "unclosed"


class Reader:
    """Reads the lines of one front matter (between the two --- lines; FIRST is the file line of the first of them)."""

    def __init__(self, lines, file="SKILL.md", first=2):
        self.lines, self.file, self.first = lines, file, first
        self.findings = []
        self.values = {}
        self.key_line = {}

    def fail(self, i, rule, text):
        self.findings.append(finding("fail", self.file, None if i is None else i + self.first, rule, text))

    def note(self, i, rule, text):
        self.findings.append(finding("note", self.file, None if i is None else i + self.first, rule, text))

    def next_content(self, i):
        """The index of the first line from I on that is neither blank nor a comment (len(lines) when there is none)."""
        while i < len(self.lines) and (blank(self.lines[i]) or comment(self.lines[i])):
            i += 1
        return i

    def skip_deeper(self, i, indent):
        """The index past the lines from I on that are blank, comments or indented deeper than INDENT."""
        while i < len(self.lines) and (blank(self.lines[i]) or comment(self.lines[i]) or lead(self.lines[i]) > indent):
            i += 1
        return i

    def check_chars(self):
        ok = True
        for i, line in enumerate(self.lines):
            if "\t" in line:
                self.fail(i, "tab", "a tab character; YAML indents with spaces, and a strict reader refuses a tab where a lenient one takes it")
                ok = False
            m = BAD_CHAR.search(line.replace("\t", " "))
            if m:
                c = m.group(0)
                what = "a line break other than LF" if c in "\r\x85\u2028\u2029" else "a control character"
                self.fail(i, "line-break" if c in "\r\x85\u2028\u2029" else "control-char", "%s (U+%04X)" % (what, ord(c)))
                ok = False
        return ok

    def read(self):
        """The values of the front matter, or {} with the findings when a character makes the lines unsafe to read."""
        if not self.check_chars():
            return {}
        i, n = 0, len(self.lines)
        while i < n:
            line = self.lines[i]
            if blank(line) or comment(line):
                i += 1
                continue
            if line[0] == " ":
                self.fail(i, "continued", "an indented line where a key goes: a value is written on its key's line, quoted, or in a block scalar (| or >), and a plain "
                          "value does not go on over lines")
                i = self.skip_deeper(i + 1, 0)
                continue
            if re.match(r"(?:---|\.\.\.)(?: |\Z)", line):
                self.fail(i, "document-marker", "a document marker inside the front matter; it holds one mapping, closed by a line that is --- alone")
                i += 1
                continue
            if line[0] == "%":
                self.fail(i, "directive", "a directive; the front matter holds `key: value` lines only")
                i += 1
                continue
            m = KEY_LINE.match(line)
            if not m:
                self.fail(i, "syntax", "not a `key: value` line: %s" % show(line))
                i += 1
                continue
            key, rest = m.group(1), (m.group(2) or "").lstrip(" ")
            if not KEY_FORM.match(key) or typed(key):
                self.fail(i, "key-form", "the key %s is not a plain name (a letter, then letters, digits, - and _)" % show(key))
                i = self.skip_deeper(i + 1, 0)
                continue
            dup = key in self.key_line
            if dup:
                self.fail(i, "duplicate-key", "the key %s is given again (first at line %d); readers disagree on which value wins" % (key, self.key_line[key]))
            else:
                self.key_line[key] = i + self.first
            value, i = self.value(key, rest, i, 0, "top")
            if not dup and value is not MISSING:
                self.values[key] = value
        return self.values

    def value(self, key, rest, i, indent, where):
        """(value, next index) of the value REST on line I of KEY, whose key sits at column INDENT; WHERE is top, metadata or item. The value is
        MISSING when it fails."""
        what = "the value of %s" % key if key else "the list item"
        if rest == "" or rest.startswith("#"):
            j = self.next_content(i + 1)
            nested = j < len(self.lines) and (lead(self.lines[j]) > indent or (where == "top" and re.match(r"-(?: |\Z)", self.lines[j])))
            if not nested:
                self.fail(i, "empty-value", "%s is empty, which a reader takes as null: write the value on this line (quoted if need be)" % what)
                return MISSING, i + 1
            if where == "top" and key == "metadata" and lead(self.lines[j]) > 0:
                return self.mapping(j, lead(self.lines[j]))
            if where == "top" and key == "allowed-tools":
                return self.sequence(j, lead(self.lines[j]))
            body = self.lines[j].lstrip(" ")
            if re.match(r"-(?: |\Z)", body) or KEY_LINE.match(body):
                self.fail(j, "nesting", "%s is a list or a map; only metadata holds a map (of strings) and only allowed-tools a list (of strings)" % what)
            else:
                self.fail(j, "continued", "%s starts on the line below its key: put it on the key's line, quoted, or in a block scalar (| or >)" % what)
            return MISSING, self.skip_deeper(j, indent) if where != "top" or lead(self.lines[j]) > 0 else self.skip_items(j)
        c = rest[0]
        if c in "\"'":
            v, tail = (double_quoted if c == '"' else single_quoted)(rest)
            if v is None:
                if tail == "unclosed":
                    self.fail(i, "quoted-unclosed", "%s opens a quote that this line does not close: close it here, or use a block scalar (| or >)" % what)
                else:
                    self.fail(i, "quoted-escape", "%s: %s" % (what, tail))
                return MISSING, self.skip_deeper(i + 1, indent)
            if tail.strip(" ") and not re.match(r" +#", tail):
                self.fail(i, "quoted-trailing", "text after the closing quote of %s: %s" % (what, show(tail.strip(" "))))
                return MISSING, i + 1
            if c == '"' and BAD_VALUE_CHAR.search(v):
                self.fail(i, "control-char", "an escape in %s gives a control character" % what)
                return MISSING, i + 1
            return v, i + 1
        if c in "|>":
            m = BLOCK_HEADER.match(rest.rstrip(" "))
            if not m or where == "item":
                self.fail(i, "block-header", "a list item takes no block scalar; quote the item" if where == "item" else
                          "the block scalar header %s is not | or > with an optional chomping indicator (+ or -) and indentation digit, alone on "
                          "the line" % show(rest))
                return MISSING, self.skip_deeper(i + 1, indent)
            chomp = m.group(3) or m.group(4) or ""
            incr = int(m.group(2) or m.group(5) or 0)
            return self.block(i + 1, m.group(1) == ">", chomp, incr, indent)
        if c in INDICATORS:
            rule, why = {"&": ("anchor", "an anchor"), "*": ("alias", "an alias"), "!": ("tag", "a tag"), "[": ("flow", "a flow collection"),
                         "{": ("flow", "a flow collection")}.get(c, ("indicator", "the indicator character %s" % c))
            if c == "-" and re.match(r"-(?: |\Z)", rest):
                rule, why = "nesting", "a list"
            self.fail(i, rule, "%s starts with %s; quote the value if it is text" % (what, why))
            return MISSING, i + 1
        v = rest.rstrip(" ")
        if ": " in v or v.endswith(":"):
            self.fail(i, "plain-colon", "%s holds ': ' (or ends with ':') unquoted, which a reader takes for a mapping: quote the value" % what)
            return MISSING, i + 1
        if " #" in v:
            self.fail(i, "plain-comment", "%s holds ' #' unquoted, where a reader ends the value and starts a comment: quote the value" % what)
            return MISSING, i + 1
        if typed(v):
            self.fail(i, "plain-typed", "%s %s is a value a reader types (a boolean, null, a number or a date), not a string: quote it" % (what, show(v)))
            return MISSING, i + 1
        return v, i + 1

    def skip_items(self, j):
        """Past the list items at column 0 from J on (a list that is refused), with their blank and deeper lines."""
        while j < len(self.lines) and (blank(self.lines[j]) or comment(self.lines[j]) or lead(self.lines[j]) > 0 or re.match(r"-(?: |\Z)", self.lines[j])):
            j += 1
        return j

    def mapping(self, i, indent):
        """The map of strings under metadata, whose keys sit at column INDENT from line I on."""
        out, first = {}, {}
        while i < len(self.lines):
            line = self.lines[i]
            if blank(line) or comment(line):
                i += 1
                continue
            d = lead(line)
            if d == 0:
                break
            if d != indent:
                self.fail(i, "continued" if d > indent else "indent",
                          "a line of metadata indented %d where its keys are indented %d" % (d, indent))
                i = self.skip_deeper(i + 1, indent)
                continue
            m = KEY_LINE.match(line[indent:])
            if not m:
                self.fail(i, "syntax", "not a `key: value` line of metadata: %s" % show(line[indent:]))
                i += 1
                continue
            key, rest = m.group(1), (m.group(2) or "").lstrip(" ")
            if not META_KEY_FORM.match(key) or typed(key):
                self.fail(i, "key-form", "the metadata key %s is not a plain name (a letter or _, then letters, digits, _, . and -)" % show(key))
                i = self.skip_deeper(i + 1, indent)
                continue
            dup = key in first
            if dup:
                self.fail(i, "duplicate-key", "the metadata key %s is given again (first at line %d)" % (key, first[key]))
            else:
                first[key] = i + self.first
            v, i = self.value("metadata." + key, rest, i, indent, "metadata")
            if not dup and v is not MISSING:
                out[key] = v
        return out, i

    def sequence(self, i, indent):
        """The list of strings under allowed-tools, whose items start with '- ' at column INDENT from line I on."""
        out = []
        while i < len(self.lines):
            line = self.lines[i]
            if blank(line) or comment(line):
                i += 1
                continue
            d = lead(line)
            if d < indent:
                break
            item = d == indent and re.match(r"-(?: |\Z)", line[indent:])
            if d == indent and not item:
                if indent == 0:
                    break
                self.fail(i, "syntax", "a line of allowed-tools that is no list item: %s" % show(line[indent:]))
                i += 1
                continue
            if d > indent:
                self.fail(i, "continued", "an item of allowed-tools goes on one line, quoted if need be")
                i = self.skip_deeper(i + 1, indent)
                continue
            v, i = self.value(None, line[indent + 1:].lstrip(" "), i, indent, "item")
            if v is not MISSING:
                out.append(v)
        return out, i

    def breaks(self, i, indent):
        """The empty lines of a block scalar from line I on: those of spaces only, no longer than INDENT."""
        n = 0
        while i < len(self.lines) and blank(self.lines[i]) and len(self.lines[i]) <= indent:
            n += 1
            i += 1
        return ["\n"] * n, i

    def block(self, i, folded, chomp, incr, parent):
        """(value, next index) of a block scalar whose content starts at line I, under a key at column PARENT: the indentation (given by
        the header's digit, or that of the first line with text and of the empty lines before it), then the lines indented that far, folded
        or kept, and the final line breaks clipped, stripped (-) or kept (+), as YAML 1.1 reads them."""
        lines, n = self.lines, len(self.lines)
        if incr:
            indent = parent + incr
            brk, i = self.breaks(i, indent)
        else:
            brk, most = [], 0
            while i < n and blank(lines[i]):
                most = max(most, len(lines[i]))
                brk.append("\n")
                i += 1
            if i < n:
                most = max(most, lead(lines[i]))
            indent = max(parent + 1, most)
        chunks, line_break = [], ""
        while i < n and lead(lines[i]) >= indent:
            chunks.extend(brk)
            text = lines[i][indent:]
            leading_non_space = text[:1] not in (" ", "\t")
            chunks.append(text)
            line_break = "\n"
            brk, i = self.breaks(i + 1, indent)
            if i < n and lead(lines[i]) >= indent:
                if folded and leading_non_space and lines[i][indent] not in " \t":
                    if not brk:
                        chunks.append(" ")
                else:
                    chunks.append(line_break)
            else:
                break
        if chomp != "-":
            chunks.append(line_break)
        if chomp == "+":
            chunks.extend(brk)
        return "".join(chunks), i


def split(text):
    """(front matter lines, the index of the closing line) of the text of a SKILL.md; (None, None) without a first --- line, (lines, None) when it
    does not close."""
    lines = text.split("\n")
    if lines[0] != "---":
        return None, None
    for j in range(1, len(lines)):
        if lines[j] == "---":
            return lines[1:j], j
    return lines[1:], None


def field_rules():
    """The rules of packs/skill-rules.json as (field, compiled pattern, what) rows; ValueError when the file is not what this reads."""
    try:
        with open(RULES_FILE, encoding="utf-8") as f:
            doc = json.load(f)
        rows = [(r["field"], re.compile(r["pattern"], re.I), r["what"]) for r in doc["rules"]]
        if doc["schema"] != 1 or not rows or any(f not in ("name", "description") or not isinstance(w, str) for f, _, w in rows):
            raise ValueError("not schema 1 with rules on name or description")
    except (OSError, ValueError, KeyError, TypeError, re.error) as e:
        raise ValueError("%s: %s" % (RULES_FILE, e))
    return rows


def front_matter(text, file="SKILL.md"):
    """(values, findings, keys, index of the first body line or None) of the text of a SKILL.md. The values are those of the portable subset
    that were read (a key whose value failed is left out); KEYS maps each top-level key given to the line of its first occurrence, a key whose
    value failed included. The findings are about the form of the front matter only (check() adds those about the values)."""
    fm, close = split(text)
    if fm is None:
        return {}, [finding("fail", file, 1, "no-front-matter", "%s does not start with a line that is --- alone" % file)], {}, None
    if close is None:
        return {}, [finding("fail", file, 1, "unclosed", "the front matter opened at line 1 has no closing line that is --- alone")], {}, None
    r = Reader(fm, file)
    values = r.read()
    return values, r.findings, r.key_line, close + 1


def check_values(values, keys, name, file="SKILL.md"):
    """The findings about the values read: name, description, the rules of packs/skill-rules.json, the form of metadata and the keys outside
    the portable set. KEYS maps each key given to its line (a key that failed to read included)."""
    out = []

    def fail(key, rule, text):
        out.append(finding("fail", file, keys.get(key), rule, text))
    for key in ("name", "description"):
        if key not in keys:
            fail(key, key + "-missing", "the front matter has no %s" % key)
    v = values.get("name")
    if isinstance(v, str):
        if v != name:
            fail("name", "name-mismatch", "the name %s is not the name of the pack, %s" % (show(v), show(name)))
        if not NAME_FORM.match(v) or len(v) > MAX_NAME:
            fail("name", "name-form", "the name %s is not lower-case letters and digits in words joined by single hyphens, at most %d characters"
                 % (show(v), MAX_NAME))
    v = values.get("description")
    if isinstance(v, str):
        if not v.strip():
            fail("description", "description-empty", "the description is blank")
        elif len(v) > MAX_DESCRIPTION:
            fail("description", "description-long", "the description has %d characters, more than %d" % (len(v), MAX_DESCRIPTION))
    if "metadata" in values and not isinstance(values["metadata"], dict):
        fail("metadata", "metadata-form", "metadata is a map of strings, on the lines below the key")
    try:
        rules = field_rules()
    except ValueError as e:
        out.append(finding("fail", file, None, "rules-unreadable", "the rules for the front matter of a skill could not be read (%s)" % e))
        rules = []
    for field, pat, what in rules:
        if isinstance(values.get(field), str) and pat.search(values[field]):
            fail(field, "field-rule", "the %s holds %s, which the skills API of a cloud runtime refuses" % (field, what))
    for key in keys:
        if key not in PORTABLE:
            out.append(finding("note", file, keys[key], "key-not-portable",
                               "the key %s is outside the portable set (%s): a runtime that does not know it ignores it" % (key, ", ".join(PORTABLE))))
    return out


FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
INLINE_LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*(<[^<>\n]*>|[^\s()<>]+)(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^()]*\)))?\s*\)")
REF_DEF = re.compile(r"^ {0,3}\[[^\]\n]+\]:[ ]*(<[^<>\n]*>|\S+)", re.M)
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")


def prose(lines):
    """The body lines with fenced code blocks and code spans blanked (lengths and line breaks kept), joined into one text."""
    kept, fence = [], None
    for line in lines:
        m = FENCE.match(line)
        if fence is None and m:
            fence = m.group(1)
            kept.append("")
        elif fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and line.strip() == m.group(1):
                fence = None
            kept.append("")
        else:
            kept.append(line)
    text = "\n".join(kept)
    return re.sub(r"(`+)[\s\S]*?(?<!`)\1(?!`)", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def check_links(root, body, first, file="SKILL.md"):
    """The findings about the relative links of BODY (the lines of SKILL.md after its front matter, the first being line FIRST): each one
    resolves to a file or directory inside ROOT."""
    out = []
    text = prose(body)
    real_root = os.path.realpath(root)
    targets = [(m.start(1), m.group(1)) for m in INLINE_LINK.finditer(text)] + [(m.start(1), m.group(1)) for m in REF_DEF.finditer(text)]
    for pos, target in sorted(targets):
        line = first + text.count("\n", 0, pos)
        t = target[1:-1] if target.startswith("<") else target
        if not t or t.startswith(("#", "//")) or SCHEME.match(t):
            continue
        path = unquote(re.split(r"[#?]", t, maxsplit=1)[0])
        if not path:
            continue
        if path.startswith("/") or "\0" in path:
            out.append(finding("fail", file, line, "link-outside", "the link %s is an absolute path; a link in a pack is relative to it" % show(t)))
            continue
        full = os.path.normpath(os.path.join(root, path))
        inside = os.path.commonpath([os.path.abspath(root), os.path.abspath(full)]) == os.path.abspath(root)
        if inside and os.path.lexists(full):
            inside = os.path.commonpath([real_root, os.path.realpath(full)]) == real_root
        if not inside:
            out.append(finding("fail", file, line, "link-outside", "the link %s leads outside the pack" % show(t)))
        elif not os.path.exists(full):
            out.append(finding("fail", file, line, "link-missing", "the link %s names nothing in the pack" % show(t)))
    return out


def check_size(root):
    """The finding when the regular files of ROOT (its top-level .pack.json not counted) are more than MAX_FILES or MAX_BYTES."""
    n = size = 0
    for d, dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            if d == root and f == RECORD:
                continue
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if os.path.isfile(p) and not os.path.islink(p):
                n += 1
                size += st.st_size
    if n > MAX_FILES or size > MAX_BYTES:
        return [finding("fail", ".", None, "size", "the pack holds %d files and %d bytes, more than %d files or %d bytes" % (n, size, MAX_FILES, MAX_BYTES))]
    return []


def check(root, name=None):
    """The findings of the check of the skill directory ROOT under the pack name NAME (default: the base name of ROOT), in the order of the
    files and lines."""
    root = root.rstrip("/") or "/"
    if name is None:
        name = os.path.basename(os.path.abspath(root))
    path = os.path.join(root, "SKILL.md")
    if os.path.islink(path) or not os.path.isfile(path):
        what = "a symbolic link" if os.path.islink(path) else "missing or not a regular file"
        return [finding("fail", "SKILL.md", None, "skill-md", "SKILL.md is %s" % what)]
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError as e:
        return [finding("fail", "SKILL.md", None, "skill-md", "SKILL.md cannot be read (%s)" % e.strerror)]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        return [finding("fail", "SKILL.md", data.count(b"\n", 0, e.start) + 1, "encoding", "SKILL.md is not UTF-8")] + check_size(root)
    values, out, keys, body_at = front_matter(text)
    if body_at is not None:
        if not any(f["rule"] in ("tab", "control-char", "line-break") for f in out):     # the lines were not read
            out += check_values(values, keys, name)
        out.sort(key=lambda f: f["line"] or 0)
        out += check_links(root, text.split("\n")[body_at:], body_at + 1)
    return out + check_size(root)


def document(name, findings):
    return {"schema": 1, "kind": "qargi-skill-check", "name": name, "ok": not any(f["severity"] == "fail" for f in findings), "findings": findings}


USAGE = "usage: skill_meta.py check DIR [--name NAME] [--json]\n"


def main(argv):
    if not argv or argv[0] != "check":
        sys.stderr.write(USAGE)
        return 2
    args, name, as_json = argv[1:], None, False
    rest = []
    while args:
        a = args.pop(0)
        if a == "--name" and args:
            name = args.pop(0)
        elif a == "--json":
            as_json = True
        elif a.startswith("-") and a != "-":
            sys.stderr.write(USAGE)
            return 2
        else:
            rest.append(a)
    if len(rest) != 1 or name == "":
        sys.stderr.write(USAGE)
        return 2
    root = rest[0]
    if name is None:
        name = os.path.basename(os.path.abspath(root))
    findings = check(root, name)
    doc = document(name, findings)
    if as_json:
        sys.stdout.write(json.dumps(doc, indent=2) + "\n")
    else:
        for f in findings:
            where = f["file"] if f["line"] is None else "%s:%d" % (f["file"], f["line"])
            sys.stdout.write("%s %s [%s] %s\n" % (f["severity"].upper(), where, f["rule"], f["text"]))
        fails = sum(f["severity"] == "fail" for f in findings)
        sys.stdout.write("skill %s: %d fail, %d note\n" % (name, fails, len(findings) - fails))
    return 0 if doc["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

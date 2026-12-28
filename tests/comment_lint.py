#!/usr/bin/env python3
"""The comments of the shell and Python files against the caps below and tests/comment-budget.txt (CONTRIBUTING.md, Changes).

usage: comment_lint.py [--lower]
Prints the problems and exits 1 when there are any. A number above its file is a note, not a problem: branches that cut comments leave the budget alone, so
they do not conflict in it, and the lead runs --lower after the merges. It takes what shrank into the budget, never raises a number, and with no budget file
writes today's numbers."""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUDGET = os.path.join(ROOT, "tests", "comment-budget.txt")
ROOTS = ("lib", "bin", "tests", ".github", "install.sh")
# SHARE: percent of a file, asked from HEADER characters of comment on. HEADER: characters of the comment a file starts with. BLOCK: of any other.
SHARE, HEADER, BLOCK = 10, 800, 480
KEYS = ("share", "header", "long", "history")
ADVICE = {"share": "keep only what the code cannot show, or move reference text to docs/", "header": "shorten the file header, or move it to docs/",
          "long": "shorten the comments named", "history": "say what holds now; what changed belongs in the commit message"}

# Docstrings, or a part of one, that a test takes as its data.
READ_BY_TESTS = {
    "lib/owner_sig.py": re.compile(r"Refusal codes \(OwnerSigError\.code\):.*", re.S),
    "tests/test_seat_contract.py": re.compile(r'\A"""R\d+:.*', re.S),
}
DIRECTIVE = re.compile(r"#\s*(?:shellcheck\s.*|noqa\b(?::\s*[A-Z]+\d+(?:[, ]+[A-Z]+\d+)*)?|type:\s*ignore\S*|pragma:.*|-\*-.*|hermetic: allow \w+(?: \([^)]*\))?)")
HISTORY = re.compile(r"\b(?:(?:it|what|which|that) used to|formerly|until now|an earlier version|before this (?:change|fix)|instead of the old|once had|review round|round \d+"
                     r"|finding [A-Z]?\d+|20\d\d-\d\d-\d\d|(?=[0-9]*[a-f]+[0-9])(?!ed25519|0123)[0-9a-f]{7,10})\b", re.I)
STRING = r'"""(?:\\.|[^\\])*?"""|\'\'\'(?:\\.|[^\\])*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\''
PY = re.compile(r"(?P<s>%s)|(?P<c>#[^\n]*)|\b(?P<d>def|class)[ \t]+\w+[ \t]*[(:\[]" % STRING, re.S)
PY_HEAD = re.compile(r"(?:%s)|#[^\n]*|[()\[\]{}:]" % STRING, re.S)
DOC = re.compile(r"(?:\s|#[^\n]*\n)*[rRuU]?(?P<s>%s)[ \t]*(?=[;#\n]|\Z)" % STRING, re.S)
# Text passed over in one step: outside double quotes, the same up to a line's end (a here-document waits), inside them.
PLAIN, LINE = (re.compile(r"""(?:[^\\'"$()<#%s]|\\.|'[^']*'|\$'(?:\\.|[^'\\])*'|\$(?!['(])|<<<|<(?!<)|(?<=[^\s;|&()`])#)*+""" % x, re.S) for x in ("", "\n"))
QUOTED = re.compile(r'(?:[^\\"$]|\\.|\$(?!\())*+', re.S)
HEREDOC = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]+)'|\"([^\"\n]+)\"|\\?([A-Za-z_]\w*))")


def python_comments(text):
    """-> [(offset, comment or docstring, is a docstring)]. Regexes: ast and tokenize take over 7 s."""
    out, docs, at = [], set(), 0

    def docstring(pos):
        m = DOC.match(text, pos)
        if m:
            docs.add(m.start("s"))
    docstring(0)
    while True:
        m = PY.search(text, at)
        if not m:
            return out
        at = m.end()
        if m.group("d"):
            depth, at = 0, at - 1
            for h in PY_HEAD.finditer(text, at):
                depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(h.group(), 0)
                if h.group() == ":" and not depth:
                    docstring(h.end())
                    break
        elif m.group("c"):
            out.append((m.start(), m.group("c"), False))
        elif m.start("s") in docs:
            out.append((m.start(), m.group("s"), True))


def shell_comments(text):
    """-> [(offset, comment, False)]."""
    out, stack, pending, i, n = [], [], [], 0, len(text)
    while True:
        quoted = stack and stack[-1] == '"'
        i = (QUOTED if quoted else LINE if pending else PLAIN).match(text, i).end()
        if i >= n:
            return out
        c = text[i]
        if c == '"':
            stack.pop() if quoted else stack.append(c)
        elif c == "$" or c == "(":
            stack.append("(")
            i += c == "$"
        elif c == ")":
            stack and stack.pop()
        elif c == "#":
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append((i, text[i:j], False))
            i = j
            continue
        elif c == "<":
            h = HEREDOC.match(text, i)
            if h:
                pending.append((h.group(1), h.group(2) or h.group(3) or h.group(4)))
            i = h.end() if h else i + 2
            continue
        elif c == "\n":
            i += 1
            for strip, end in pending:
                m = re.compile(r"^%s%s$" % ("\t*" if strip else "", re.escape(end)), re.M).search(text, i)
                i = min(m.end() + 1, n) if m else n
            pending = []
            continue
        i += 1


def is_python(rel, text):
    return rel.endswith(".py") or text.startswith("#!") and "python" in text.split("\n", 1)[0]


def counted(rel, body, doc, usage):
    if not doc:
        return DIRECTIVE.sub("", body)
    if usage:
        return ""
    return READ_BY_TESTS[rel].sub("", body) if rel in READ_BY_TESTS else body


def measure(rel, text):
    """-> ({share, header, long, history}, [(which of them, line, characters or the marker)]). long sums the characters
    beyond BLOCK, so neither a new long comment nor a longer one fits an old number."""
    python = is_python(rel, text)
    printed = python and re.search(r"(?<![.\w])__doc__", text)
    blocks, code_seen, total, end = [], False, len(text), 0      # blocks: [offset, text, stands at the top, can be continued by the next line]
    for at, body, doc in (python_comments if python else shell_comments)(text):
        gap, line = text[end:at], text[text.rfind("\n", 0, at) + 1:at]
        end = at + len(body)
        if at == 0 and body.startswith("#!"):
            continue
        top = not code_seen and not gap.strip().strip("rRuU")
        code_seen = doc or not top
        kept = counted(rel, body, doc, printed and top)
        total += len(kept) - len(body)
        if not kept.strip("# "):
            continue
        alone = not doc and not line.strip()
        if alone and blocks and blocks[-1][3] and gap.count("\n") == 1 and not gap.strip():
            blocks[-1][1] += "\n" + kept
        else:
            blocks.append([at, kept, top, alone])
    size, where, chars = dict.fromkeys(KEYS, 0), [], sum(len(b[1]) for b in blocks)
    for at, body, top, _ in blocks:
        key, cap = ("header", HEADER) if top else ("long", BLOCK)
        if len(body) > cap:
            size[key] += len(body) if top else len(body) - cap
            where.append((key, text.count("\n", 0, at) + 1, len(body)))
        for m in HISTORY.finditer(body):
            size["history"] += 1
            where.append(("history", text.count("\n", 0, at + m.start()) + 1, m.group()))
    if chars > HEADER:
        size["share"] = -(-100 * chars // total)
    return size, where


def files(root):
    for top in ROOTS:
        path = os.path.join(root, top)
        for d, dirs, names in os.walk(path) if os.path.isdir(path) else [(root, [], [top])]:
            dirs[:] = sorted(x for x in dirs if x != "__pycache__")
            for name in sorted(names):
                p = os.path.join(d, name)
                if os.path.islink(p) or not os.path.isfile(p) or ("." in name.strip(".") and not name.endswith((".py", ".sh"))):
                    continue
                try:
                    with open(p, encoding="utf-8") as f:
                        text = f.read()
                except UnicodeDecodeError:
                    continue
                if name.endswith((".py", ".sh")) or re.match(r"#!.*(?:sh|python3?)\b", text):
                    yield os.path.relpath(p, root), text


def cap(key):
    return SHARE if key == "share" else 0


def read_budget(text):
    """-> ({file: {key: number}}, [problems]) of lines `FILE KEY=NUMBER ...`."""
    out, bad = {}, []
    for n, line in enumerate(text.split("\n"), 1):
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        pairs = [re.fullmatch(r"(%s)=(\d+)" % "|".join(KEYS), w) for w in words[1:]]
        if not pairs or None in pairs or words[0] in out:
            bad.append("line %d is not `FILE KEY=NUMBER ...` with the keys %s, or names a file twice: %s" % (n, ", ".join(KEYS), line))
            continue
        out[words[0]] = {m.group(1): int(m.group(2)) for m in pairs}
    return out, bad


def problems(sizes, budget):
    """-> [message]. sizes: {file: what measure returns}."""
    out = []
    for rel, (size, where) in sorted(sizes.items()):
        for key in KEYS:
            limit = max(budget.get(rel, {}).get(key, 0), cap(key))
            if size[key] > limit:
                places = ", ".join("line %d (%s)" % (line, what) for k, line, what in where if k == key)
                out.append("%s: %s is %d, at most %d: %s%s" % (rel, key, size[key], limit, ADVICE[key], ": " + places if places else ""))
    return out


def note(sizes, budget):
    n = sum(any(number > (sizes[rel][0][key] if rel in sizes else 0) for key, number in numbers.items()) for rel, numbers in budget.items())
    return "%d in the budget have less than their numbers: the lead lowers it after the merges (python3 tests/comment_lint.py --lower)" % n if n else ""


def raised(old, new):
    return ["%s: %s %s -> %d" % (rel, key, old.get(rel, {}).get(key, "none"), number) for rel, numbers in sorted(new.items())
            for key, number in numbers.items() if number > old.get(rel, {}).get(key, 0)]


def lowered(sizes, budget):
    """The text of the budget; budget None: today's numbers."""
    lines = ["# The files whose comments are over the caps of tests/comment_lint.py, with the most each may have. Numbers only shrink.",
             "# A branch that cuts comments leaves this file alone; after the merges the lead runs `python3 tests/comment_lint.py --lower`.",
             "# A file that is not here keeps the caps.",
             "# share: percent of the file that is comment. header: characters of the file header. long: characters beyond the cap, summed over the",
             "# other comments. history: words that tell history."]
    for rel, (size, _) in sorted(sizes.items()):
        top = size if budget is None else budget.get(rel, {})
        pairs = [(k, min(size[k], top.get(k, 0))) for k in KEYS]
        pairs = ["%s=%d" % (k, n) for k, n in pairs if n > cap(k)]
        if pairs:
            lines.append(" ".join([rel] + pairs))
    return "\n".join(lines) + "\n"


def main(argv):
    if argv not in ([], ["--lower"]):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    sizes = {rel: measure(rel, text) for rel, text in files(ROOT)}
    budget, bad = None, []
    if os.path.exists(BUDGET):
        with open(BUDGET, encoding="utf-8") as f:
            budget, bad = read_budget(f.read())
    if argv and not bad:
        with open(BUDGET, "w", encoding="utf-8") as f:
            f.write(lowered(sizes, budget))
        with open(BUDGET, encoding="utf-8") as f:
            budget, bad = read_budget(f.read())
    bad += problems(sizes, budget or {})
    print("\n".join(bad) or "comments: %d files, %d in the budget, 0 problems" % (len(sizes), len(budget or {})))
    more = note(sizes, budget or {})
    if more:
        print(more)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

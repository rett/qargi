#!/usr/bin/env python3
"""Static lint of what makes a test unsafe beside another: `hermetic_lint.py [TESTS_DIR]` prints `FILE:LINE: RULE: text`, exit 1 on any.
Allow with `hermetic: allow RULE[,RULE] (reason)` on the line or above; `allow-file` in the first 40 lines."""
import os
import re
import sys

RULES = ("source", "tmp", "pgrep", "sleep", "rm", "port", "lock", "clock", "absent", "skip")
ALLOW = re.compile(r"hermetic: allow(-file)? ([a-z,]+)")


def files(d):
    return sorted(f for f in os.listdir(d)
                  if (f.startswith("test_") and f.endswith((".sh", ".py"))) or f in ("conformance.sh", "role_seed_sim.py"))


def comment(line):
    return line.lstrip().startswith("#")


def indent(line):
    return len(line) - len(line.lstrip())


def in_loop_py(lines, i):
    """True when the statement at line i sits inside a for/while block (an enclosing line with less indentation)."""
    want = indent(lines[i])
    for j in range(i - 1, -1, -1):
        s = lines[j]
        if not s.strip() or comment(s):
            continue
        if indent(s) < want:
            if re.match(r"\s*(for|while)\b", s):
                return True
            want = indent(s)
            if want == 0:
                return False
    return False


# shell loop words at a command head, also in the text of a fake a test writes (its sleep is the fake's wait)
LOOP_WORD = re.compile(r"(?:^|[;&|({)}])\s*(for|while|until|done|do)\b(?![-\w./])")


HEREDOC = re.compile(r"<<(-?)[ \t]*")
# what ends a shell word outside quotes
WORD_END = " \t\n;&|()<>"
# a `do` this many lines back with no `done` is ignored: a misread word must not open a loop for the rest of the file
MAX_LOOP_LINES = 100
# a quoted string not closed within this many lines is not followed: a wrong pairing cannot swallow the file
MAX_STRING_LINES = 100


def heredoc_word(text, k):
    """(word, end) of the here-document delimiter at column k, quotes removed; None when the line does not say what it is."""
    word, i, quoted = [], k, False
    while i < len(text) and text[i] not in WORD_END:
        c = text[i]
        if c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                return None
            word.append(text[i + 1:j])
            i, quoted = j + 1, True
        elif c == '"':
            i, quoted = i + 1, True
            while i < len(text) and text[i] != '"':
                if text[i] == "\\" and text[i + 1:i + 2] in ("$", "`", '"', "\\"):
                    i += 1
                word.append(text[i])
                i += 1
            if i >= len(text):
                return None
            i += 1
        elif c == "\\":
            if i + 1 >= len(text):
                return None
            word.append(text[i + 1])
            i, quoted = i + 2, True
        elif c == "`" or (c == "$" and text[i + 1:i + 2] in ("'", '"')):
            return None
        else:
            word.append(c)
            i += 1
    return ("".join(word), i) if i > k and (word or quoted) else None


# characters that scan_line takes as they are: outside a single-quoted string, and in one
PLAIN = re.compile(r"""[^\\'"$`()#<]+""")
PLAIN_SINGLE = re.compile(r"[^\\']+")


def scan_line(text, q=""):
    """Returns (code, tail, q, qcol, closed, heredocs, cont) for one line, read from the open quote stack q.
q has one character per open thing: ' " quotes, $ for $'...', ( for $( ) or a group, ` a backtick, a arithmetic. heredocs holds (strip tabs, word,
inner: started inside a string, fold: no part of the word quoted); cont: a backslash continues the command.
A quote inside `$( )` inside a string is its own quote; comments and closed strings are blanked out of code."""
    out, buf, docs, st = [], [], [], q
    closed = opened = cont = False
    qcol, k = -1, 0

    def quoted():
        return "'" in st or '"' in st or "$" in st

    def put(chunk):
        (buf if quoted() else out).append(chunk)

    def head(pos):
        before = text[:pos].rstrip()
        return not before or before[-1] in ";&|({"

    while k < len(text):
        c = text[k]
        top = st[-1] if st else ""
        m = (PLAIN_SINGLE if top and top in "'$" else PLAIN).match(text, k)
        if m:
            put(m.group())
            k = m.end()
            continue
        if top in ("'", "$"):
            if top == "$" and c == "\\" and k + 1 < len(text):
                buf.append(text[k:k + 2])
                k += 2
                continue
            if c == "'":
                st = st[:-1]
                if not quoted():
                    out.append(" ")
                    closed = closed or not opened
            else:
                buf.append(c)
        else:
            if c == "\\":
                if k + 1 < len(text):
                    put(text[k:k + 2])
                    k += 2
                    continue
                cont = True    # a backslash that ends the line: the command goes on with the next line
            if c == "'" and top != '"':
                if not quoted():
                    buf, opened, qcol = [], True, k
                st += c
            elif c == "$" and top != '"' and text.startswith("$'", k):
                if not quoted():
                    buf, opened, qcol = [], True, k
                st += "$"
                put("$'")
                k += 2
                continue
            elif c == '"':
                if top == '"':
                    st = st[:-1]
                    if not quoted():
                        out.append(" ")
                        closed = closed or not opened
                else:
                    if not quoted():
                        buf, opened, qcol = [], True, k
                    st += c
            elif c == "$" and text.startswith("$((", k):
                put("$((")
                st += "aa"
                k += 3
                continue
            elif c == "$" and text.startswith("$(", k):
                put("$(")
                st += "("
                k += 2
                continue
            elif c == "`":
                put(c)
                st = st[:-1] if top == "`" else st + "`"
            elif top == '"':
                buf.append(c)
            elif c == "(" and text.startswith("((", k) and head(k):
                put("((")
                st += "aa"
                k += 2
                continue
            elif c == "(" and top in ("(", "a"):
                put(c)
                st += top
            elif c == ")" and top in ("(", "a"):
                put(c)
                st = st[:-1]
            elif c == "#" and (k == 0 or text[k - 1] in " \t;&|(") and not quoted():
                break
            elif (c == "<" and text.startswith("<<", k) and text[k:k + 3] != "<<<" and (k == 0 or text[k - 1] != "<")
                  and "a" not in st):
                m = HEREDOC.match(text, k)
                w = heredoc_word(text, m.end())
                if w:
                    docs.append((m.group(1) == "-", w[0], quoted(), not any(ch in text[m.end():w[1]] for ch in "'\"\\")))
                    out.append(" ")
                    k = w[1]
                    continue
                out.append(c)
            else:
                put(c)
        k += 1
    left = st if quoted() else ""
    return "".join(out), "".join(buf) if left else "", left, qcol if left and opened else -1, closed, docs, cont


def code_text(text):
    """The code of a line, with the text of a quote still open at its end kept: the text of a fake the test writes."""
    code, tail, q, _, _, _, _ = scan_line(text)
    return code + (" " + tail if q else "")


def heredoc_bodies(lines, j, docs):
    """([(first, end)], next) of the here-documents started on a line; an unquoted body folds a trailing backslash before the delimiter compare."""
    found = []
    for strip, word, _, fold in docs:
        end, k = None, j
        while k < len(lines):
            logical, last = lines[k], k
            while fold and last + 1 < len(lines) and (len(logical) - len(logical.rstrip("\\"))) % 2:
                logical, last = logical[:-1] + lines[last + 1], last + 1
            if (logical.lstrip("\t") if strip else logical) == word:
                end = k
                break
            k = last + 1
        if end is None:
            continue
        found.append((j, end))
        j = last + 1
    return found, j


def deferred(q, docs, cont):
    """True when the here-document bodies do not begin on the next line because the command goes on with it. The string a here-document is itself in does not defer it."""
    return cont or bool(q) and any(not inner for _, _, inner, _ in docs)


def string_closes(lines, j, q, docs, cont):
    """True when a later line closes the quote; lines are read in order: one read alone can seem to close what stays open."""
    k, last, pending = j + 1, min(len(lines), j + 1 + MAX_STRING_LINES), list(docs)
    while True:
        if not deferred(q, pending, cont):
            k, pending = heredoc_bodies(lines, k, pending)[1], []
        if k >= last:
            return False
        _, _, q, _, closed, docs, cont = scan_line(lines[k], q)
        if closed:
            return True
        k, pending = k + 1, pending + docs


def layout(lines):
    """(main, region, qstate) of a shell file: main[j] is the script's own code; region[j] is None, ("h", first) or ("s", line, col)."""
    n = len(lines)
    main, region, qstate = [""] * n, [None] * n, [""] * n
    j, q, qs, pending = 0, "", None, []
    while j < n:
        code, tail, qe, qcol, closed, docs, cont = scan_line(lines[j], q)
        qstate[j] = q
        if q:
            region[j] = ("s",) + qs
        if qe and (not q or closed):
            # a quote left open at the end of the line: followed only when a later line, not too far on, closes it
            if string_closes(lines, j, qe, pending + docs, cont):
                qs = (j, qcol)
            else:
                code, qe = code + " " + tail, ""
        if not qe or j - qs[0] >= MAX_STRING_LINES:
            qe, qs = "", None
        main[j] = code
        q = qe
        pending += docs
        if deferred(qe, pending, cont):
            # the command goes on with the next line (a backslash at the end of this one, or a quote of the command that is still open): the here-documents it has
            # started begin after its last line
            j += 1
            continue
        found, j = heredoc_bodies(lines, j + 1, pending)
        pending = []
        for first, end in found:
            for k in range(first, end):
                region[k] = ("h", first)
    return main, region, qstate


def open_loops(texts, i):
    """(loops still open, whether a for/while/until on line i has not met its `do` yet)."""
    stack, header = [], False
    for j, text in texts:
        for m in LOOP_WORD.finditer(text):
            word = m.group(1)
            if word == "do":
                stack.append(j)
                header = False
            elif word == "done":
                if stack:
                    stack.pop()
            elif j == i:
                header = True
    return sum(1 for j in stack if i - j < MAX_LOOP_LINES), header


def in_loop_sh(lines, i, upto, lay=None):
    """True when a loop is still open where the command at column upto of line i begins."""
    main, region, qstate = lay or layout(lines)
    code, tail, qe, _, _, _, _ = scan_line(lines[i][:upto], qstate[i])
    texts = [(j, main[j]) for j in range(i)]
    if region[i] is None or region[i][0] == "s" and not qe:
        # code of the script: the line up to the command, the text of a quote still open there kept (a fake's loop before its wait)
        texts.append((i, code + (" " + tail if qe else "")))
        depth, header = open_loops(texts, i)
        return depth > 0 or header
    # the command of a script's line that closes a string, or a line of a here-document or a string: also what the text around it holds
    texts.append((i, code))
    depth, header = open_loops(texts, i)
    if region[i][0] == "h":
        local = [(j, code_text(lines[j])) for j in range(region[i][1], i)] + [(i, code_text(lines[i][:upto]))]
    else:
        _, s, col = region[i]
        local = [(s, lines[s][col + 1:])] + [(j, code_text(lines[j])) for j in range(s + 1, i)] + [(i, code_text(lines[i][:upto]))]
    ldepth, lheader = open_loops(local, i)
    return depth > 0 or header or ldepth > 0 or lheader


TMP = re.compile(r"(?<![\w}\]$.-])(/tmp|/dev/shm|/run)(?![\w.-])")
PORT = re.compile(r"""(?:(?:127\.0\.0\.1|localhost|0\.0\.0\.0|\[::1\]):[1-9][0-9]{1,4}\b|--port[ =][1-9][0-9]*|\bport\s*=\s*[1-9][0-9]{2,4}\b|\bbind\(\(\s*["'][^"']*["']\s*,\s*[1-9])""")
LOCK = re.compile(r"""/var/(?:lock|run)\b|XDG_RUNTIME_DIR|\bflock\s+(?:-\S+\s+)*["']?/|\.bind\(\s*["']/""")
CLOCK_SH = re.compile(r"\$\(\(\s*(?:\$\(date[^)]*\)|\$?\{?SECONDS\}?)\s*-[^)]*\)\)\s*-(?:lt|le|gt|ge|eq)\s+\$?[0-9]+")
CLOCK_PY = re.compile(r"time\.(?:time|monotonic|perf_counter)\(\)\s*-\s*\w+\s*(?:<|<=|>|>=)\s*[0-9]|assert(?:Less|Greater)(?:Equal)?\(\s*(?:time\.(?:time|monotonic|perf_counter)\(\)\s*-\s*\w+|\w*(?:elapsed|took|duration)\w*)\s*,\s*[0-9]""")
SLEEP_SH = re.compile(r"(?:^|[;&|(]|\bthen\b|\bdo\b|\belse\b)\s*sleep\s+([0-9][0-9.]*)")
SLEEP_PY = re.compile(r"^\s*time\.sleep\(([0-9][0-9.]*)\)")
PGREP = re.compile(r"\b(pkill|pgrep)\b[^|;&\n]*?\s-[A-Za-z]*f")
RM = re.compile(r"""(?:^|[;&|(]|\bthen\b|\bdo\b)\s*rm\s+((?:-[A-Za-z]+\s+)+)([^;&|<>)]*)""")
RM_BAD = re.compile(r"""^["']?(\$\{?TMPDIR\}?|\$\{?HOME\}?|~|/[^$"']*)["']?/?$""")


GREP = re.compile(r"""\bgrep\b(?P<opts>(?:\s+-[A-Za-z0-9]+|\s+--[a-z-]+(?:=\S+)?)*)\s+(?:-e\s+)?(?:(?P<q>["'])(?P<pat>(?:\\.|(?!(?P=q)).)*)(?P=q)|(?P<bare>[^\s"'|;&<>()$-][^\s|;&<>()]*))""")
SEGMENT = re.compile(r"&&|\|\||;|\{|\(|\bthen\b|\bdo\b")
NEGATED = re.compile(r"^\s*(?:(?:if|elif|while|until)\s+)?!")
AND_NO = re.compile(r"^[^;|]*?&&\s*(?:no|fail)\b")
COUNT_ZERO = re.compile(r"""^[^)]*\)"?\s*(?:=|==|-eq)\s*"?0\b""")
EMPTY_CAPTURE = re.compile(r"""-z\s+"?\$\([^)]*$""")


def alternatives(pat):
    """The alternatives of a grep pattern, split at the top level of its groups (`a|b`, `a\\|b`, `(a|b)`): each one is a token that must not occur."""
    parts, cur, depth, i = [], "", 0, 0
    while i < len(pat):
        c = pat[i]
        two = pat[i:i + 2]
        if two in ("\\|", "\\(", "\\)"):
            if two == "\\|" and depth == 0:
                parts.append(cur)
                cur = ""
            else:
                cur += two
                depth += (two == "\\(") - (two == "\\)")
            i += 2
            continue
        if c == "[":    # a bracket expression is one item
            j = pat.find("]", i + 2)
            j = len(pat) - 1 if j < 0 else j
            cur += pat[i:j + 1]
            i = j + 1
            continue
        if c == "|" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += c
            depth += (c == "(") - (c == ")")
        i += 1
    parts.append(cur)
    out = []
    for a in parts:
        g = re.fullmatch(r"\\?\((.*)\\?\)", a)
        if g and g.group(1).count("(") == g.group(1).count(")"):
            out += alternatives(g.group(1))    # a whole alternative that is one group: its own alternatives
        else:
            out.append(a)
    return out


def short_absent(line):
    """The short, indistinctive literal patterns of the greps in line that assert something is absent."""
    found = []
    for m in GREP.finditer(line):
        pre = line[:m.start()]
        post = line[m.end():]
        opts = m.group("opts")
        absent = (NEGATED.match(SEGMENT.split(pre)[-1]) or AND_NO.match(post) or EMPTY_CAPTURE.search(pre)
                  or ("c" in opts.replace("--", "") and COUNT_ZERO.match(post)))
        if not absent:
            continue
        pat = m.group("pat") if m.group("q") else m.group("bare")
        if m.group("q") == '"':
            pat = pat.replace("\\$", "$")    # inside double quotes \$ is a plain $ for grep: an end anchor
        if re.search(r"(?<!\\)\$[\w{(]", pat):
            continue    # a variable: its length is not known here
        if re.search(r"\s-[A-Za-z]*[wx]", opts) or re.search(r"(?<!\\)[\^$]", pat):
            continue    # a whole word or line, or an anchor: nothing in a path's random part matches
        for alt in alternatives(pat):
            lit = alt.replace("\\", "")
            if len(lit) >= 6 or re.search(r"[ ,:=!@#%&~<>'\"]", lit) or not re.search(r"[A-Za-z0-9]", lit) or (len(lit) >= 4 and re.search(r"[_-]", lit)):
                continue
            found.append(alt)
    return found


def tmp_hit(line):
    for m in TMP.finditer(line):
        i = m.start()
        # "$VAR"/tmp: a quoted variable followed by a path is not a literal /tmp
        if i >= 2 and line[i - 1] in "\"'" and (line[i - 2].isalnum() or line[i - 2] in "}_"):
            continue
        return True
    return False


# An `ok` that starts a command, or one behind && or || in a statement with no `no` call and no || after it, or an echo or printf of a line that
# begins with ok, stands for a case left out. A name in a variable or in a printf argument is not seen.
LEFT_OUT = re.compile(r"""(?:^|[;{(]|\b(?:else|then|do))\s*ok\s+(["'])(?!\()(?:(?!\1).)*skip""", re.I)
AFTER_AND_OR = re.compile(r"""(?:&&|\|\|)\s*ok\s+(["'])(?!\()(?:(?!\1).)*skip""", re.I)
PRINTED = re.compile(r"""\b(?:echo|printf)\b[^|;&]*?(["'])ok(?:\s+|\s*-\s+)(?![\s(\[])(?:(?!\1).)*skip""", re.I)
KEPT = re.compile(r"#\s*skip|\(skip[a-z]*:", re.I)   # the forms the skip report keeps whatever the name
FAIL_CALL = re.compile(r"""(?:^|[\s;&|{(])no\s+["'$]""")


def statement(lines, i):
    j, k = i, i
    while j > 0 and lines[j - 1].rstrip().endswith("\\"):
        j -= 1
    while lines[k].rstrip().endswith("\\") and k + 1 < len(lines):
        k += 1
    return " ".join(lines[j:k + 1])


def left_out(lines, i):
    line = lines[i]
    if LEFT_OUT.search(line):
        return True
    m = AFTER_AND_OR.search(line)
    if m:
        whole = statement(lines, i)
        return not FAIL_CALL.search(whole) and "||" not in whole[whole.find(line.strip()) + m.end():]
    m = PRINTED.search(line)
    return bool(m) and not KEPT.search(line[m.start():])
# every rule of lint but absent and skip needs one of these in the line
HINT = re.compile(r"/tmp|/var/lock|/dev/shm|/run|port|127\.|localhost|0\.0\.0\.0|::1|bind|XDG_RUNTIME_DIR|flock|SECONDS|date|time\.|assert(?:Less|Greater)|pkill|pgrep|killall|rm|sleep")


def lint(path):
    name = os.path.basename(path)
    py = name.endswith(".py")
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().split("\n")
    lay = None if py else layout(lines)
    file_allow = set()
    for ln in lines[:40]:
        m = ALLOW.search(ln)
        if m and m.group(1):
            file_allow.update(m.group(2).split(","))
    out = []

    def add(i, rule, why):
        if rule in file_allow:
            return
        for j in (i, i - 1):
            if j >= 0:
                m = ALLOW.search(lines[j])
                if m and not m.group(1) and rule in m.group(2).split(","):
                    return
        out.append("%s:%d: %s: %s" % (name, i + 1, rule, why))

    text = "\n".join(lines)
    if py:
        has = re.search(r"^\s*(import hermetic|from hermetic import)", text, re.M)
    else:
        has = re.search(r"^\s*(\.|source)\s+\S*hermetic\.sh", text, re.M)
    if not has and "source" not in file_allow:
        out.append("%s:1: source: does not %s" % (name, "import hermetic" if py else "source tests/hermetic.sh"))
    for i, line in enumerate(lines):
        if not py and not comment(line) and left_out(lines, i):
            add(i, "skip", "a case left out is said as `ok \"(reason: the case is skipped)\"`, or the skip report takes it for the name of a passing one: " + line.strip()[:100])
        if not HINT.search(line) and "grep" not in line or comment(line):
            continue
        if tmp_hit(line):
            add(i, "tmp", "a literal /tmp, /dev/shm or /run path: " + line.strip()[:100])
        if PORT.search(line):
            add(i, "port", "a fixed TCP port: " + line.strip()[:100])
        if LOCK.search(line):
            add(i, "lock", "a lock or socket path outside the test's directory: " + line.strip()[:100])
        if (CLOCK_PY if py else CLOCK_SH).search(line):
            add(i, "clock", "a wall-clock difference against a constant: " + line.strip()[:100])
        if not py and "grep" in line:
            for pat in short_absent(line):
                add(i, "absent", "a short pattern (%s) asserted absent: a random temporary path in the output can hold it: %s" % (pat, line.strip()[:100]))
        if PGREP.search(line) or re.search(r"\b(pkill|killall)\b", line):
            add(i, "pgrep", "pkill/pgrep with -f matches other runs' processes: " + line.strip()[:100])
        m = RM.search(line)
        if m and re.search(r"[rR]", m.group(1)) and any(RM_BAD.match(a) for a in m.group(2).split()):
            add(i, "rm", "removes a directory the test did not make: " + line.strip()[:100])
        if py:
            m = SLEEP_PY.match(line)
            if m and float(m.group(1)) < 10 and not in_loop_py(lines, i):
                add(i, "sleep", "a fixed wait outside a poll loop: " + line.strip()[:100])
        else:
            for m in SLEEP_SH.finditer(line):
                if float(m.group(1).rstrip(".") or 0) < 10 and not in_loop_sh(lines, i, m.start(1), lay):
                    add(i, "sleep", "a fixed wait outside a poll loop: " + line.strip()[:100])
                    break
    return out


def main(argv):
    d = argv[0] if argv else os.path.dirname(os.path.abspath(__file__))
    found = []
    for f in files(d):
        found += lint(os.path.join(d, f))
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

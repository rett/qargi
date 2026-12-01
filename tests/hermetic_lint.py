#!/usr/bin/env python3
"""Static lint over the tests: what makes a test unsafe to run next to other tests, or next to another whole suite.
Run by tests/test_hermetic.sh. Usage: hermetic_lint.py [TESTS_DIR]; prints one `FILE:LINE: RULE: text` per finding, exits 1 on any.

The rules (each test file: tests/test_*.sh, tests/test_*.py, tests/conformance.sh, tests/role_seed_sim.py):
  source  the file does not source tests/hermetic.sh (shell) or import hermetic (python): a caller's variables, HOME, config and the
          real ant, claude and codex reach the test.
  tmp     a literal /tmp, /dev/shm or /run path in code: the test works in a place that every other run shares. Make a directory with
          mktemp (it follows TMPDIR) and work under it.
  pgrep   pkill, killall, or pgrep with -f (a pattern over every process's command line): it finds, and kills, the processes of other
          runs. Keep the pid of what the test started (spawn_bg and kill_bg of tests/hermetic.sh), or kill the child's process group.
  sleep   a `sleep N` (N under 10) that is a command of its own and not inside a for/while/until loop that is still open there (a loop
          that an earlier `done` closed, on the same line or above, does not count; the body of a here-document and the inner lines
          of a quoted string of several lines are text, not code, and a `do` with no `done` counts for MAX_LOOP_LINES lines at most): a
          fixed wait, too short on a slow host and too long on a fast one. Poll for the condition with a deadline. A sleep inside a
          quoted command (the work of a fake) or `exec sleep` is not a wait of the test, and a sleep of 10 seconds or more is a
          simulated hang that a deadline kills.
  rm      rm -r of a directory the test did not make: "$TMPDIR", "$HOME" (alone), "~", a literal absolute path.
  port    a fixed TCP port (a host:NNNN address, --port NNNN, a bind to a number): two runs at once collide. Bind port 0 and read the
          port back.
  lock    a lock or socket path outside the test's directory (/var/lock, /var/run, $XDG_RUNTIME_DIR, flock or bind on an absolute path).
  clock   a difference of two readings of the wall clock ($SECONDS, date +%s, time.time()) compared with a constant: it fails on a slow
          host. Wait for a condition with a deadline, or use the deadline hook of the code under test.
  absent  a grep used as an absence assertion (`! grep`, `grep ... && no`, `[ "$(grep -c ...)" = 0 ]`, `[ -z "$(... | grep ...)" ]`) whose
          literal pattern is shorter than six characters and has nothing that makes it distinctive. The output searched usually
          holds a random temporary path (mktemp makes letters and digits), and any short token can occur in it: the test then fails
          now and then, and only when it should pass. Distinctive: six or more characters, -w or -x, an anchor (^ or $), a character
          that a path does not hold (a space, a colon, a quote, a bracket, an equals sign), or a hyphen or underscore in four or more
          characters. Otherwise assert on a longer value, with -w, or on the structure (jq, a field).
A justified case is allowed with a comment on the line or the line above: `hermetic: allow RULE[,RULE] (the reason)`; a whole file with
`hermetic: allow-file RULE[,RULE] (the reason)` in its first 40 lines (for data that only looks like a path, such as the commands a
guard test judges)."""
import os
import re
import sys

RULES = ("source", "tmp", "pgrep", "sleep", "rm", "port", "lock", "clock", "absent")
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


# the words that open and close a loop, as shell reads them: at the head of a command (line start, or after ; & | ( { ) }), in a script or in the text of
# a fake that a test writes (a sleep in that text is a wait of the fake, not of the test, when a loop encloses it there)
LOOP_WORD = re.compile(r"(?:^|[;&|({)}])\s*(for|while|until|done|do)\b(?![-\w./])")


HEREDOC = re.compile(r"<<(-?)[ \t]*")
# the characters that end a shell word when no quote is open
WORD_END = " \t\n;&|()<>"
# a `do` that opened this many lines back or more and has no `done` yet counts for nothing: the longest loop of the tests is under forty lines, and
# a `do` that the reader took for a loop but is not (a word in text it did not understand) must not open one for the rest of the file
MAX_LOOP_LINES = 100
# a quoted string of several lines that is not closed within this many lines is not followed (the longest of the tests is far shorter): a quote that the reader
# paired wrongly cannot swallow the rest of the file
MAX_STRING_LINES = 100


def heredoc_word(text, k):
    """The delimiter word of a here-document that begins at column k of text, as (word, end): the whole shell word, up to a space or one of ; & | ( ) < >, with
    its quotes and backslashes removed as the shell removes them (`true-data` is one word, `"a b"` and `a\\ b` are the word `a b`, `'x'y` is `xy`); end is the column after
    it. None when the line does not say what the word is (no word, a quote that does not close on the line, a backslash at the end of the line, a `$'` or `$"`
    quote, a backtick): the line is then read without a here-document, as before."""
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


def scan_line(text, q=""):
    """Reads one shell line, from inside the quotes q when the line goes on with a string of an earlier line (q is a stack of what is open, one character each:
    ' or " a quote, $ an ANSI-C quote `$'it\\'s'`, ( a command substitution `$( )` or a group, ` a backtick one, a an arithmetic `$(( ))` or `(( ))`: a quote inside a `$( )` that is inside
    a string is a quote of its own, which `"$D/$(printf 'q"uote')"` shows, and only the outermost quote ends the string). Returns (code, tail, q, qcol, closed,
    heredocs): code is the code of the line (a trailing unquoted `# ...` comment cut off, the text of each quoted string that closes blanked, so a `do`,
    `done` or `for` in a comment (`start_it   # it starts the job; do not wait here`) or in a message (`no "the step failed (do it again)"`) opens and
    closes nothing); tail is the text of the quote still open at the end, q the stack that is still open there (empty when no quote is), qcol the column of
    the quote that opened it (-1 when it opened on an earlier line); closed is whether the quote that was open at the start closes on this line; heredocs
    the (strip tabs, word, inner, fold) of each here-document the line starts (not inside arithmetic or directly inside a quote: one in a `$( )` that is in a string is one,
    and has inner true, its body begins on the next line, where the others' begins after the line the command ends on, see deferred;
    the word is the whole delimiter word, see heredoc_word, and a here-document whose word cannot be read is none; fold is true when no part of the word is quoted, see
    heredoc_bodies); cont whether the line ends with a backslash
    that continues the command on the next line (not one in a comment or in single quotes)."""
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
    """The code of a shell line as scan_line reads it, and the text of a quote that is still open at its end, kept as it is (a space before it): it is the text of
    a fake that a test writes, where a loop encloses a wait."""
    code, tail, q, _, _, _, _ = scan_line(text)
    return code + (" " + tail if q else "")


def heredoc_bodies(lines, j, docs):
    """The here-documents that a line starts, the bodies from line j on: ([(first, end)], next) with the body of each the lines first to end - 1 (end is the first
    physical line of its closing line) and next the line after the last closing line; a here-document with no closing line is no here-document. Bash folds a backslash
    at the end of a line of an unquoted body (fold true) with the line that follows before it compares the line with the delimiter (the lines `tr\\` and `ue` close
    `<<true`; two backslashes at the end fold nothing), so the closing line of such a body may be several physical lines, and next is the one after the last of
    them. With <<-, the tabs at the start of the folded line are stripped, not those of the lines that went on."""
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
    """True when the bodies of the here-documents docs, started on lines up to the one that ends with the quote stack q open, do not begin on the next line: the
    command goes on with it, because the line ends with a backslash (cont), or because a quote that the command opened outside any string is still open (a newline in
    a quote does not end a command). A here-document that is itself inside a string (`"$(cat <<EOF`) is not deferred by the string it is in."""
    return cont or bool(q) and any(not inner for _, _, inner, _ in docs)


def string_closes(lines, j, q, docs, cont):
    """True when the quote stack q, open at the end of line j (which starts the here-documents docs; cont is whether the command goes on with line j + 1), is closed by a line within MAX_STRING_LINES lines. The lines are read one after the other,
    from the stack the one before left, with the bodies of the here-documents skipped, as layout() reads them: a line read alone can seem to close
    what the lines in between leave open."""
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
    """Reads the structure of a shell file: (main, region, qstate). main[j] is what line j holds of the code of the script itself: the body of a
    here-document (<<WORD, <<-WORD, <<'WORD', <<"WORD"; one with no closing line is not read as one) and the inner lines of a quoted string of several lines
    are not, because a `do` or `done` there is text, not a loop of the script. region[j] is None for a line of the script, ("h", first) for a line of the body of a
    here-document that begins at line first, ("s", line, col) for a line that goes on with a quoted string that opened at that line and column; qstate[j] is the
    quote that is open where line j starts. A quote that no line closes within MAX_STRING_LINES lines is the old reading: its text stays on its line, which is
    the code; and a string is never followed further than that."""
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
    """The number of loops still open after the lines texts, a list of (line number, text): the `do` with no `done` for it, not counting one that opened
    MAX_LOOP_LINES lines or more before line i; and whether a for/while/until on line i has not met its `do` yet (a wait in the condition)."""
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
    """True when a loop is still open where the command at column upto of line i begins: a `do` with no `done` for it before that point, or a
    for/while/until on this line whose `do` has not come yet (a wait in the condition: `until [ -e f ] || sleep 1; do :; done`).
    A loop already closed (`... ; done` on this line or on an earlier one) does not enclose the command, however close it is. A for/while/until
    is read on this line only: on an earlier line the `do` of its own decides, so a word of a message that begins like a loop opens nothing. Comments,
    the text of closed quoted strings, the bodies of here-documents and the inner lines of strings of several lines are not read of the script (layout),
    so a `do` at the head of a line of such text opens no loop that never closes, and a `do` that never meets a `done` counts only MAX_LOOP_LINES lines
    on. A wait that is itself in a here-document or a string of several lines (the work of a fake) is read in that text, from where it begins, as well,
    with the comments and closed strings of its inner lines stripped as in the script (the text that follows the quote on the line it opens on is kept as it is: it is
    the text of a fake, like the text of a quote that opens and stays open on the line of the wait)."""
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
        if comment(line):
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

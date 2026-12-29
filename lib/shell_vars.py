"""Which variable of a shell command line has a value only the member's shell knows (lib/guard.py, unseen_variable).

A name counts as set only where the line surely gives it a value before the use: not by a mention, not in a subshell, not on a path that may not run. What this
reader cannot follow counts as not set, so a mistake refuses. It is no barrier: ${!x} through a builtin, printenv, envsubst and other programs read the
environment in ways no text shows."""
import os
import re

NAME = re.compile(r"[A-Za-z_]\w*")
MENTION = re.compile(r"\$\{?[#!]?([A-Za-z_]\w*)")
ASSIGN = re.compile(r"([A-Za-z_]\w*)(\[[^\]]*\])?(\+?)=")
PLAIN = re.compile(r"[^\s;&|<>()\\'\"$`]+(?=[\s;&|<>()]|\Z)")
REDIR = re.compile(r"(?:\d+|\{\w+\})?(<<<|<<-|<<|<>|>>|>\||>&|<&|&>>|&>|>|<)")
FUNCTION = re.compile(r"[^\s;&|<>()\\'\"$`={}]+[ \t]*\([ \t]*\)")
ARITH_SET = re.compile(r"\s*([A-Za-z_]\w*)\s*=(?!=)")
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
# They may run text that is printed or written elsewhere on the line, or open the names it holds.
RUNS_TEXT = SHELLS | {"eval", "source", ".", "xargs", "parallel", "at", "batch", "crontab", "ssh", "envsubst", "trap", "su", "script", "watch", "tmux", "screen", "systemd-run"}
ANYWHERE = SHELLS | {"eval", "xargs", "envsubst"}                        # also as the argument of a program that runs another one
PRINTS = {"echo", "printf", "test", "[", ":", "true", "false"}           # they open no file that an argument names
READS_TEXT = PRINTS | {"cat", "tee", "grep", "egrep", "fgrep", "rg", "jq", "awk", "gawk", "mawk", "sed", "perl"}     # a $ that the shell leaves is no variable of the environment to them
PROGRAMS = {"awk", "gawk", "mawk", "sed", "perl"}                        # but their program can run a command
READERS = {"read", "mapfile", "readarray"}
BUILTINS = {"export", "declare", "typeset", "local", "readonly"}
MAX_DEPTH = 40


class Unseen(Exception):
    pass


class Lost(Exception):
    """The text is not the shell this reads."""


class Scope:
    def __init__(self, parent=None, names=()):
        self.parent, self.names = parent, set(names)

    def has(self, name):
        s = self
        while s:
            if name in s.names:
                return True
            s = s.parent
        return False

    def now(self):
        """The names set so far: a heredoc is expanded when its command runs, and its body is read after the rest of the line."""
        names, s = set(), self
        while s:
            names |= s.names
            s = s.parent
        return Scope(None, names)


class Line:
    """What the texts of one command line have in common. printed and quoted: names that harm only when something on the line runs or opens the text."""

    def __init__(self, known, skip, programs, tick):
        self.known, self.skip, self.programs, self.tick = known, skip, programs, tick
        self.printed, self.quoted, self.runs, self.pipes = None, None, False, False


class Word:
    def __init__(self):
        self.text, self.names, self.src = "", [], ""                    # names: those the shell expands in it, in order; a $ in text is one it does not expand


class Reader:
    def __init__(self, text, line, depth=0, func=False):
        if depth > MAX_DEPTH:
            raise Lost()
        self.t, self.n, self.i, self.line, self.depth, self.func, self.inner, self.docs = text, len(text), 0, line, depth, func, 0, []

    # --- characters
    def at(self, s):
        return self.t.startswith(s, self.i)

    def blank(self, lines=False):
        while self.i < self.n:
            c = self.t[self.i]
            if c in " \t" or self.at("\\\n"):
                self.i += 1 if c != "\\" else 2
            elif c == "#":
                end = self.t.find("\n", self.i)
                self.i = self.n if end < 0 else end
            elif c == "\n" and lines:
                self.newline()
            else:
                return

    def newline(self):
        self.i += 1
        self.line.tick()
        docs, self.docs = self.docs, []
        for word, dash, quoted, scope, kind in docs:
            body = []
            while self.i < self.n:
                end = self.t.find("\n", self.i)
                end = self.n if end < 0 else end
                row, self.i = self.t[self.i:end], min(self.n, end + 1)
                if (row.lstrip("\t") if dash else row) == word:
                    break
                body.append(row)
            self.heredoc("\n".join(body), quoted, scope, kind)

    def heredoc(self, body, quoted, scope, kind):
        w = Word()
        if quoted:
            w.text = body
        else:
            r = self.sub(body)
            r.region(w, None, scope, True)
        if kind == "print":
            self.keep(w.names, scope)
        else:
            self.check(w.names, scope)
        self.literal(w, scope, kind)

    def sub(self, text, func=None):
        r = Reader(text, self.line, self.depth + 1, self.func if func is None else func)
        r.inner = self.inner
        return r

    # --- names
    def check(self, names, scope):
        for name in names:
            if not self.seen(name, scope):
                raise Unseen(name)

    def seen(self, name, scope):
        return not name.startswith("!") and (scope.has(name) or self.line.known(name))

    def keep(self, names, scope):
        """The names only a print expands."""
        if self.inner:
            return self.check(names, scope)
        self.line.printed = self.line.printed or next((n for n in names if not self.seen(n, scope)), None)

    def literal(self, w, scope, kind):
        """The $ of a word that the shell leaves as they are. kind: "print" for a program that takes the word as text, "shell" for one that runs it."""
        if "$" not in w.text:
            return
        if kind == "shell":
            if w.names:
                raise Unseen(w.names[0])
            self.sub(w.text).whole(Scope(scope))
            return
        names = [n for n in MENTION.findall(w.text) if not self.seen(n, scope)]
        if names and kind != "print":
            raise Unseen(names[0])
        self.line.quoted = self.line.quoted or (names[0] if names else None)

    # --- words
    def word(self, scope):
        w, start = Word(), self.i
        while self.i < self.n:
            c = self.t[self.i]
            if c in " \t\n;&|":
                break
            if c in "<>":
                if not self.at(c + "("):
                    break
                self.i += 2
                self.command_text(scope)
                w.text += "\0"
            elif c == ")":
                break
            elif c == "(":
                before = self.t[start:self.i]
                if ASSIGN.match(before) and before.endswith("="):
                    self.i += 1
                    self.array(w, scope)
                elif before[-1:] and before[-1] in "?*+@!":
                    self.i += 1
                    self.region(w, ")", scope, False)
                else:
                    break
            elif c == "\\":
                w.text += "" if self.at("\\\n") else self.t[self.i + 1:self.i + 2]
                self.i += 2
            elif c == "'":
                self.single(w)
            elif c == '"':
                self.i += 1
                self.region(w, '"', scope, True)
            elif c == "$":
                self.dollar(w, scope, False)
            elif c == "`":
                self.backticks(w, scope)
            else:
                w.text += c
                self.i += 1
        w.src = self.t[start:self.i]
        return w

    def array(self, w, scope):
        while True:
            self.blank(True)
            if self.i >= self.n:
                raise Lost()
            if self.t[self.i] == ")":
                self.i += 1
                return
            one = self.word(scope)
            if not one.src:
                raise Lost()
            w.names += one.names
            w.text += " " + one.text

    def single(self, w):
        end = self.t.find("'", self.i + 1)
        if end < 0:
            raise Lost()
        w.text += self.t[self.i + 1:end]
        self.i = end + 1

    def ansi(self, w):
        k = self.i + 2
        while k < self.n and self.t[k] != "'":
            k += 2 if self.t[k] == "\\" else 1
        if k >= self.n:
            raise Lost()
        raw, self.i = self.t[self.i + 2:k], k + 1
        if re.search(r"\\[xuU0-7c]", raw):                              # it may spell a $
            raise Lost()
        w.text += re.sub(r"\\(.)", r"\1", raw, flags=re.S)

    def region(self, w, close, scope, quoted):
        """To the closing character (None: to the end), its text with the expansions read. quoted: a single quote is a character like any other."""
        opens, deep = {")": "(", "]": "["}.get(close), 0
        while self.i < self.n:
            c = self.t[self.i]
            if c == close and not deep:
                self.i += 1
                return
            if c == "\\":
                nxt = self.t[self.i + 1:self.i + 2]
                w.text += "" if nxt == "\n" else nxt if nxt in ("$", "`", '"', "\\") else c + nxt
                self.i += 2
            elif c == "$":
                self.dollar(w, scope, quoted)
            elif c == "`":
                self.backticks(w, scope)
            elif c == "'" and not quoted:
                self.single(w)
            elif c == '"' and close not in ('"', None):
                self.i += 1
                self.region(w, '"', scope, True)
            else:
                deep += (c == opens) - (c == close)
                w.text += c
                self.i += 1
        if close is not None:
            raise Lost()

    def dollar(self, w, scope, quoted):
        nxt = self.t[self.i + 1:self.i + 2]
        m = NAME.match(self.t, self.i + 1)
        if self.t.startswith("\\\n", m.end() if m else self.i + 1):         # the name goes on in the next line
            raise Lost()
        if m:
            w.names.append(m.group())
            self.i = m.end()
        elif nxt == "(":
            end = self.arithmetic() if self.at("$((") else None
            if end:
                r = self.sub(self.t[self.i + 3:end - 2])
                r.region(w, None, scope, True)
                self.i = end
            else:
                self.i += 2
                self.command_text(scope)
        elif nxt == "{":
            self.brace(w, scope, quoted)
        elif nxt == "[":
            self.i += 2
            self.region(w, "]", scope, True)
        elif nxt == "'" and not quoted:
            return self.ansi(w)
        elif nxt == '"' and not quoted:
            self.i += 1
            return
        elif nxt and nxt in "?!$#@*-0123456789":
            self.i += 2
        else:
            w.text += "$"
            self.i += 1
            return
        w.text += "\0"

    def brace(self, w, scope, quoted):
        m = re.compile(r"\$\{([#!]?)([A-Za-z_]\w*)?").match(self.t, self.i)
        self.i = m.end()
        if self.at("\\\n"):
            raise Lost()
        if m.group(2):
            lists = re.compile(r"\[[@*]\]\}|[@*]\}").match(self.t, self.i)          # ${!a[@]}, ${!prefix*}: the keys, the names
            w.names.append(("!" if m.group(1) == "!" and not lists else "") + m.group(2))
        elif self.t[self.i:self.i + 1] not in ("}", "") and self.t[self.i] in "?!$#@*-0123456789":
            self.i += 1
        self.region(w, "}", scope, quoted)

    def arithmetic(self):
        """The end of the $(( )) or (( )) that starts here, or None when the parentheses do not close as one."""
        k = self.t.index("((", self.i) + 2
        deep = 2
        while k < self.n:
            deep += (self.t[k] == "(") - (self.t[k] == ")")
            k += 1
            if deep == 0:
                return k if self.t[k - 2] == ")" else None
        return None

    def command_text(self, scope):
        self.inner += 1
        if self.inner > MAX_DEPTH:
            raise Lost()
        self.run({")"}, Scope(scope))
        self.inner -= 1

    def backticks(self, w, scope):
        k = self.i + 1
        while k < self.n and self.t[k] != "`":
            k += 2 if self.t[k] == "\\" else 1
        if k >= self.n:
            raise Lost()
        r = self.sub(re.sub(r"\\([`$\\])", r"\1", self.t[self.i + 1:k]))
        r.inner += 1
        r.whole(Scope(scope))
        self.i = k + 1
        w.text += "\0"

    # --- commands: each gives (the names it surely sets, those it sets when it succeeds)
    def whole(self, scope):
        self.run(set(), scope)
        return scope

    def ahead(self):
        m = PLAIN.match(self.t, self.i)
        return m.group() if m else ""

    def run(self, until, scope):
        """The list of commands up to one of until, which is consumed: (it, the names set when the last command of the list succeeded)."""
        chain, op = Scope(scope), ";"
        while True:
            self.blank(True)
            if self.i >= self.n:
                if until:
                    raise Lost()
                return "", chain
            if self.t[self.i] == ")":
                if ")" not in until:
                    raise Lost()
                self.i += 1
                return ")", chain
            if self.ahead() in until:
                word = self.ahead()
                self.i += len(word)
                return word, chain
            if op != "&&":
                chain = Scope(scope)
            sure, won = self.pipeline(Scope(chain))
            before, op = op, self.operator()
            if op != "&":
                if before == ";":
                    scope.names |= sure
                if before != "||":
                    chain.names |= sure | won
            if op in (";;", ";&", ";;&"):
                if ";;" not in until:
                    raise Lost()
                return ";;", chain
            if op == "&":
                op = ";"

    def operator(self):
        self.blank()
        for op in (";;&", ";;", ";&", "&&", "||", "&", ";"):
            if self.at(op):
                self.i += len(op)
                return op
        if self.i < self.n and self.t[self.i] not in "\n)":
            raise Lost()
        return ";"

    def pipeline(self, scope):
        got, single = self.command(scope), True
        while True:
            self.blank()
            if not self.at("|") or self.at("||"):
                return got if single else (set(), set())
            self.i += 2 if self.at("|&") else 1
            single, self.line.pipes = False, True
            self.blank(True)
            self.command(scope)

    def command(self, scope):
        self.line.tick()
        self.blank()
        negated = False
        while self.ahead() in ("!", "time"):
            negated = negated or self.ahead() == "!"
            self.i += len(self.ahead())
            self.blank()
        word, start = self.ahead(), self.i
        named = FUNCTION.match(self.t, self.i)
        if word in self.COMPOUND:
            self.i += len(word)
            sure = self.COMPOUND[word](self, scope)
        elif self.at("(("):
            end = self.arithmetic()
            if end is None:
                raise Lost()
            text, self.i = self.t[self.i + 2:end - 2], end
            sure = self.numbers(text, scope)
        elif self.at("("):
            self.i += 1
            self.run({")"}, Scope(scope))
            sure = set()
        elif named or word == "function":
            self.i = named.end() if named else start + len(word)
            if not named:
                self.blank()
                self.word(scope)
                self.blank()
                self.i += 2 if self.at("()") else 0
            self.blank(True)
            func, self.func = self.func, True
            self.command(Scope(scope))
            self.func = func
            return set(), set()
        else:
            sure, won = self.simple(scope)
            return sure, (set() if negated else won)
        words, safe, fed = self.words(scope)
        if words:
            raise Lost()
        self.feed(fed, scope, "other")
        return (sure if safe else set()), set()

    def numbers(self, text, scope):
        w = Word()
        self.sub(text).region(w, None, scope, True)
        self.check(w.names, scope)
        m = ARITH_SET.match(text)
        return {m.group(1)} if m else set()

    def group(self, scope):
        inside = Scope(scope)
        self.run({"}"}, inside)
        return inside.names

    def choice(self, scope):
        first = always = None
        inside = Scope(scope)
        while True:
            _, chain = self.run({"then"}, inside)
            first = first if first is not None else set(inside.names)     # only the first condition surely runs
            branch = Scope(chain)
            word, _ = self.run({"elif", "else", "fi"}, branch)
            always = branch.names if always is None else always & branch.names
            if word == "elif":
                inside = Scope(inside)
                continue
            if word == "else":
                branch = Scope(inside)
                self.run({"fi"}, branch)
                return first | (always & branch.names)
            return first

    def loop(self, scope, until=False):
        inside = Scope(scope)
        _, chain = self.run({"do"}, inside)
        self.run({"done"}, Scope(inside if until else chain))
        return inside.names

    def each(self, scope):
        self.blank()
        if self.at("(("):
            end = self.arithmetic()
            if end is None:
                raise Lost()
            text, self.i = self.t[self.i + 2:end - 2], end
            sure = self.numbers(text, Scope(scope))
            names = set(sure)
        else:
            m = NAME.match(self.t, self.i)
            if not m:
                raise Lost()
            self.i, sure, names = m.end(), set(), {m.group()}
            self.blank(True)
            if self.ahead() == "in":
                self.i += 2
                while True:
                    self.blank()
                    if self.i >= self.n or self.t[self.i] in ";\n":
                        break
                    w = self.word(scope)
                    if not w.src:
                        raise Lost()
                    self.check(w.names, scope)
                    self.literal(w, scope, "print")
        self.blank()
        if self.at(";"):
            self.i += 1
        self.blank(True)
        if self.ahead() != "do":
            raise Lost()
        self.i += 2
        self.run({"done"}, Scope(scope, names))
        return sure

    def case(self, scope):
        self.blank()
        w = self.word(scope)
        self.keep(w.names, scope)
        self.blank(True)
        if self.ahead() != "in":
            raise Lost()
        self.i += 2
        while True:
            self.blank(True)
            if self.ahead() == "esac":
                self.i += 4
                return set()
            self.i += 1 if self.at("(") else 0
            pattern = Word()
            self.region(pattern, ")", scope, False)
            self.keep(pattern.names, scope)
            word, _ = self.run({";;", "esac"}, Scope(scope))
            if word == "esac":
                return set()

    def condition(self, scope):
        while True:
            self.blank(True)
            if self.i >= self.n:
                raise Lost()
            if self.ahead() == "]]":
                self.i += 2
                return set()
            if self.t[self.i] in "()<>|&;":
                self.i += 1
                continue
            self.keep(self.word(scope).names, scope)

    COMPOUND = {"{": group, "if": choice, "while": loop, "until": lambda self, scope: self.loop(scope, True), "for": each, "select": each, "case": case, "[[": condition}

    def words(self, scope):
        """(words, True when no redirection can keep the command from running, the heredocs and here-strings: [word, dash, quoted] or the word)."""
        words, safe, fed = [], True, []
        while True:
            self.blank()
            if self.i >= self.n or self.t[self.i] in ";\n|)" or (self.at("&") and not self.at("&>")):
                return words, safe, fed
            m = REDIR.match(self.t, self.i)
            if m and not (m.group(1) in "<>" and self.t[m.end():m.end() + 1] == "("):
                self.i, op = m.end(), m.group(1)
                self.blank()
                w = self.word(scope)
                if not w.src:
                    raise Lost()
                if op in ("<<", "<<-"):
                    fed.append([w.text, op == "<<-", bool(re.search(r"['\"\\]", w.src))])
                    continue
                self.check(w.names, scope)
                if op == "<<<":
                    fed.append(w)
                elif not (w.text == "/dev/null" or op in (">&", "<&") and re.fullmatch(r"\d+", w.text) or op == "<" and w.src.startswith("<(")):
                    safe = False
                continue
            w = self.word(scope)
            if not w.src:
                raise Lost()
            words.append(w)

    def simple(self, scope):
        start = self.i
        words, safe, fed = self.words(scope)
        text, given, k = self.t[start:self.i], Scope(scope), 0
        while k < len(words) and ASSIGN.match(words[k].src):
            m, w = ASSIGN.match(words[k].src), words[k]
            self.check(w.names + ([m.group(1)] if m.group(3) else []), given)
            if "$" in w.text:                                            # a $ alone is a piece for an eval to join
                self.literal(w, given, "print")
                self.line.quoted = self.line.quoted or m.group(1)
            if not m.group(2):
                given.names.add(m.group(1))
            k += 1
        if k == len(words):
            self.feed(fed, scope, "print")
            return (given.names if safe else set()), set()
        texts = [w.text for w in words]
        j = min(self.line.skip(list(texts)), len(words) - 1)
        prog, bases = os.path.basename(texts[j]), {os.path.basename(t) for t in texts}
        plain = j == k                                                   # no wrapper: a builtin sets the variable of this shell
        self.line.runs = self.line.runs or prog in RUNS_TEXT or bool(bases & ANYWHERE)
        if prog == "eval" and plain:
            return self.evaluated(words[j + 1:], scope, safe)
        kind = "shell" if bases & SHELLS else "print" if prog in READS_TEXT else "other"
        git = prog == "git" and texts[j + 1:j + 2] in (["commit"], ["tag"], ["log"], ["show"], ["diff"])
        for n, w in enumerate(words[k:], k):
            message = git and (texts[n - 1] in ("-m", "-am", "--message") or w.src.startswith("--message="))
            if n > j and (message or prog in PRINTS and texts[j + 1:j + 2] != ["-v"]):
                self.keep(w.names, scope)
            else:
                self.check(w.names, scope)
            self.literal(w, scope, "print" if git else kind)
        if prog in PROGRAMS and any("$" in t for t in texts):
            for body, readable, _what in self.line.programs(text):
                if not readable:
                    self.check(MENTION.findall(" ".join(texts)), scope)
                elif "$" in body:
                    self.sub(body).whole(Scope(scope))
        self.feed(fed, scope, kind)
        sets = self.setter(prog, words[j + 1:], texts[j + 1:]) if plain else set()
        sure = safe and not (prog in READERS and any(t.startswith("-") and "u" in t for t in texts))     # -u FD: it may not be open
        return (sets if sure else set()), sets

    def feed(self, fed, scope, kind):
        for f in fed:
            if isinstance(f, Word):
                self.literal(f, scope, kind)
            else:
                self.docs.append((*f, scope.now(), kind))

    def evaluated(self, words, scope, safe):
        text = " ".join(w.text for w in words)
        names = [n for w in words for n in w.names]
        self.check(names, scope)
        if "$" not in text:
            return set(), set()
        if names:
            raise Unseen(names[0])
        inside = self.sub(text).whole(Scope(scope))
        return (inside.names if safe else set()), set()

    def setter(self, prog, words, texts):
        if prog in BUILTINS:
            if any(t.startswith("-") and re.search(r"[npfF]", t) for t in texts) or prog == "local" and not self.func:
                return set()
            return {m.group(1) for m in (ASSIGN.match(w.src) for w in words) if m and not m.group(2) and not m.group(3)}
        if prog in READERS:
            k, valued = 0, "adinNptu" if prog == "read" else "dnOsuCc"       # the letters that take a value
            while k < len(texts) and re.match(r"-.", texts[k]):
                at = next((n for n, c in enumerate(texts[k]) if n and c in valued), None)
                if prog == "read" and at and texts[k][at] == "t":
                    return set()
                k += 2 if at == len(texts[k]) - 1 else 1
            args = texts[k:]
            if not all(NAME.fullmatch(t) for t in args):
                return set()                                             # it stops at the first that is no name
            return set(args) or {"REPLY" if prog == "read" else "MAPFILE"}
        if prog == "getopts" and len(texts) > 1 and NAME.fullmatch(texts[1]):
            return {texts[1], "OPTARG", "OPTIND"}
        if prog == "printf" and len(texts) > 1 and texts[0] == "-v" and NAME.fullmatch(texts[1]):
            return {texts[1]}
        return set()


def unseen(command, known, skip, programs, tick=lambda: None):
    """The name of a variable the command expands whose value cannot be told, or None. known(name): the caller has its value. skip(words): the index of the
    program past the wrappers. programs(text): guard.command_program."""
    line = Line(known, skip, programs, tick)
    try:
        Reader(command, line).whole(Scope())
    except Unseen as e:
        return str(e).lstrip("!")
    except (Lost, RecursionError):
        return next((n for text in (command, command.replace("\\\n", "")) for n in MENTION.findall(text) if not known(n)), None)
    if line.runs and line.quoted:
        return line.quoted
    return line.printed if line.runs or line.pipes else None

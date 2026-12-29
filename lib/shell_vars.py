"""Which variable of a shell command line has a value only the member's shell knows (lib/guard.py, unseen_variable).

A name counts as set only where the line surely gives it a value before the use: not by a mention, not in a subshell, not on a path that may not run. A name that
the line only prints, or that stands in text the shell does not expand, is free only when every command of the line is one that can neither run nor open what
it is given (harmless), and a printed one only when no output of a substitution becomes a word that is more than printed. What this reader cannot follow counts as not set. It is no barrier: printenv, envsubst and `x=K; $((x))` read the environment with no $."""
import os
import re

NAME = re.compile(r"[A-Za-z_]\w*")
MENTION = re.compile(r"\$\{?[#!]?([A-Za-z_]\w*)")
ASSIGN = re.compile(r"([A-Za-z_]\w*)(\[[^\]]*\])?(\+?)=")
PLAIN = re.compile(r"[^\s;&|<>()\\'\"$`]+(?=[\s;&|<>()]|\Z)")
REDIR = re.compile(r"(?:\d+|\{\w+\})?(<<<|<<-|<<|<>|>>|>\||>&|<&|&>>|&>|>|<)")
FUNCTION = re.compile(r"[^\s;&|<>()\\'\"$`={}]+[ \t]*\([ \t]*\)")
ARITH_SET = re.compile(r"\s*([A-Za-z_]\w*)\s*=\s*(?:0|[1-9]\d*)\s*(?=[;,]|\Z)")        # another value can be an error (08, 1/0), which leaves the old one
LEAVES = re.compile(r"(exit|return)(?:[ \t]+\d{1,3})?[ \t]*(?=[;\n)]|\Z)")
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
RUNS_TEXT = SHELLS | {"eval", "source", ".", "xargs", "parallel", "at", "batch", "crontab", "ssh", "envsubst", "trap", "su", "script", "watch", "tmux", "screen", "systemd-run"}
ANYWHERE = SHELLS | {"eval", "xargs", "envsubst"}                        # also as the argument of a program that runs another one
PRINTS = {"echo", "printf", "test", "[", ":", "true", "false"}
AWKS = {"awk", "gawk", "mawk"}
READS_TEXT = PRINTS | AWKS | {"cat", "tee", "grep", "egrep", "fgrep", "rg", "jq", "sed"}     # a $ that the shell leaves is no variable of the environment to them
PROGRAMS = AWKS | {"sed"}
READERS = {"read", "mapfile", "readarray"}
BUILTINS = {"export", "declare", "typeset", "local", "readonly"}
SETTERS = READERS | BUILTINS | {"printf", "getopts", "let", "exit", "return"}
READONLY = {"UID", "EUID", "PPID", "BASHOPTS", "SHELLOPTS", "BASH_VERSINFO"}
# A value of these decides which program a name starts, or what a listed program runs or reads.
STEERS = re.compile(r"(?:PATH|ENV|PS4|IFS|SHELLOPTS|PROMPT_COMMAND|PAGER|EDITOR|VISUAL|POSIXLY_CORRECT)\Z|BASH|LD_|GIT_|AWK|JQ|RIPGREP|GREP")
FREE = PRINTS | {"cat", "grep", "egrep", "fgrep", "head", "tail", "cut", "tr", "nl", "basename", "dirname", "seq", "ls", "mkdir", "cd", "pwd", "exit"}
JQ_VALUES = {"--arg": 2, "--argjson": 2, "--indent": 1}
JQ_FLAGS = {"--raw-output", "--compact-output", "--null-input", "--slurp", "--sort-keys", "--exit-status", "--tab", "--raw-input", "--join-output"}
GIT_VERBS = {"commit", "tag", "log", "show", "diff", "add", "status"}
GIT_LONG = {"--message", "--amend", "--no-edit", "--all", "--quiet", "--signoff", "--allow-empty", "--format", "--pretty", "--oneline", "--stat", "--name-only", "--name-status",
            "--annotate", "--short", "--cached", "--staged", "--graph", "--date", "--author", "--porcelain", "--no-color", "--update", "--", "--branch", "--shortstat", "--numstat"}
SED_AT = r"(?:\d+|\$|/(?:\\[^\n]|[^/\\\n])*/)"
SED_ONE = SED_AT.join(["(?:", "(?:,", ")?)?"]) + r"[ \t]*(?:![ \t]*)?(?:[pdqQnNhHgGxPD=]|s([/|#,@:])(?:\\[^\n]|(?!\1)[^\\\n])*\1(?:\\[^\n]|(?!\1)[^\\\n])*\1[gpI0-9]*)[ \t]*"
SED_STEP = re.compile(SED_ONE + r"(?:[;\n]\s*|\Z)")
OUTPUT = "\0"                                                            # in the names of a word: a substitution
MAX_DEPTH = 40


def sed_filters(script):
    at = 0
    while at < len(script):
        m = SED_STEP.match(script, at)
        if not m or m.end() == at:
            return False
        at = m.end()
    return True


def harmless(prog, args):
    """Whether the program, given these words, can neither run nor open what the line prints, quotes or hands it on standard input. What is not known is no."""
    if prog == "printf" and args[:1] and args[0][:1] in ("-", "\0"):       # -v, or a word that may turn out to be it
        return False
    if prog in ("test", "["):
        said = args[:-1] if prog == "[" else args
        return not {"-v", "-R"} & set(said) and (len(said) in (0, 1, 3) and said[:1] != ["!"] or not any(a[:1] == "\0" for a in said[:-1]))
    if prog in FREE:
        return True
    if any(re.match(r"[\0{*?\[~]", a) for a, before in zip(args, ["", *args]) if not (prog == "git" and before in ("-m", "-am", "--message") or prog in AWKS | {"sed", "jq"} and a[:1] in "{[~")):    # a word that may turn out to be an option
        return False
    if prog in ("wc", "rg", "tee"):
        return not any(a.startswith("--") for a in args)
    if prog == "sort":
        return all(re.match(r"-(?:[bdfghinrsuVzMcC]+\Z|[kt])|[^-]", a) for a in args)
    if prog == "uniq":
        return sum(not a.startswith("-") for a in args) < 2 and not any(a.startswith("--") for a in args)
    if prog == "git":
        return args[:1] != [] and args[0] in GIT_VERBS and all(not a.startswith("--") or a.split("=")[0] in GIT_LONG for a in args[1:])
    k, scripts = 0, []
    if prog in AWKS:
        while k < len(args) and re.match(r"-[Fv]", args[k]):
            k += 2 if len(args[k]) == 2 else 1
        body = args[k].replace(">=", "").replace("||", "") if k < len(args) else "-"
        return not body.startswith("-") and not re.search(r"[\0>|@]|\\\n|system|getline|ARG|ENVIRON|PROCINFO|SYMTAB|FUNCTAB", body)
    if prog == "sed":
        operands = []
        while k < len(args):
            if re.fullmatch(r"-[nErsuz]*e", args[k]):
                scripts += args[k + 1:k + 2]
                k += 1
            elif not args[k].startswith("-"):
                operands.append(args[k])
            elif not re.fullmatch(r"-[nErsuz]+", args[k]):
                return False
            k += 1
        return all(sed_filters(s) for s in scripts or operands[:1])
    if prog == "jq":
        while k < len(args):
            if "$ENV" in args[k] or args[k].startswith("-") and not (args[k] in JQ_FLAGS or args[k] in JQ_VALUES or re.fullmatch(r"-[rcnsSMCajeR]+", args[k])):
                return False
            k += 1 + JQ_VALUES.get(args[k], 0)
        return True
    return False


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
    """What the texts of one command line have in common. printed and quoted: names that are free only when the line is harmless (busy says it is not)."""

    def __init__(self, known, skip, programs, tick):
        self.known, self.skip, self.programs, self.tick = known, skip, programs, tick
        self.printed = self.quoted = self.pieces = None                  # pieces: a variable that holds a lone $, for an eval to join
        self.runs = self.busy = self.inside = self.parallel = self.git = self.returns = False
        self.given = set()
        self.commands = self.loops = self.jumps = 0
        self.writes, self.frozen = [], set(READONLY)

    def write(self):
        self.writes.append(self.commands)
        self.busy = self.busy or self.loops > 0

    def hides(self):
        """The name that something on the line could pick up again, or None. The last command may write one file when nothing beside it reads that back."""
        wrote = self.writes and (self.writes != [self.commands] or self.inside or self.parallel or self.git)
        return self.quoted or self.printed if self.busy or wrote else self.printed if self.returns else None

    def set(self, names):
        """The names a command sets. One that is read-only keeps its value, and the rest of the text line does not run."""
        if self.frozen & set(names):
            raise Lost()
        self.given |= set(names)
        self.busy = self.busy or any(STEERS.match(n) for n in names)
        return set(names)


class Word:
    def __init__(self):
        self.text, self.names, self.src, self.brace = "", [], "", False                    # names: those the shell expands in it, in order; a $ in text is one it does not expand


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
            w.text = "" if kind == "print" and self.complete(body) else body
        else:
            r = self.sub(body)
            r.region(w, None, scope, True)
        if kind == "print":
            self.keep(w.names, scope)
        else:
            self.check(w.names, scope)
        self.literal(w, scope, kind)

    def complete(self, text):
        """Whether the text is a script that sets every variable it names, printed ones too: the line may run it and catch what it prints."""
        line = Line(self.line.known, self.line.skip, self.line.programs, self.line.tick)
        try:
            Reader(text, line, self.depth + 1).whole(Scope())
        except (Unseen, Lost):
            return False
        return not (line.printed or line.quoted or line.pieces) and all(n in line.given or line.known(n) for n in MENTION.findall(text))

    def sub(self, text, func=None):
        r = Reader(text, self.line, self.depth + 1, self.func if func is None else func)
        r.inner = self.inner
        return r

    # --- names
    def check(self, names, scope):
        for name in names:
            self.line.returns = self.line.returns or name == OUTPUT
            if not self.seen(name, scope):
                raise Unseen(name)

    def seen(self, name, scope):
        if name == OUTPUT:
            return True
        if name == "_":
            self.line.busy = True
            return self.line.commands > 1
        return not name.startswith("!") and (scope.has(name) or self.line.known(name))

    def unexpanded(self, names):
        for name in names:
            if name != OUTPUT:
                raise Unseen(name)

    def keep(self, names, scope):
        if self.inner or any(n.startswith("!") for n in names):           # ${!K} evaluates the value of K
            return self.check(names, scope)
        self.line.printed = self.line.printed or next((n for n in names if not self.seen(n, scope)), None)

    def literal(self, w, scope, kind):
        """The $ that the shell leaves in a word. kind: "print" for a program that takes the word as text, "shell" for one that runs it."""
        if "$" not in w.text:
            return
        if kind == "shell":
            self.unexpanded(w.names)
            self.sub(w.text).whole(Scope(scope))
            return
        names = [n for n in MENTION.findall(w.text) if n != "_" and not self.seen(n, scope)]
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
                w.names.append(OUTPUT)
                w.text += "\0"
            elif c == ")":
                break
            elif c == "(":
                before = self.t[self.i - 1:self.i] if self.i > start else ""
                if before == "=" and ASSIGN.match(self.t[start:self.i]):
                    self.i += 1
                    self.array(w, scope)
                elif before and before in "?*+@!":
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
                w.brace = w.brace or c == "{"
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
        if self.t.startswith("\\\n", m.end() if m else self.i + 1):
            raise Lost()
        if m:
            w.names.append(m.group())
            self.i = m.end()
        elif nxt == "(":
            end = self.arithmetic() if self.at("$((") else None
            if end:
                self.strict(self.sub(self.t[self.i + 3:end - 2]), None, scope, True)
                self.i = end
            else:
                self.i += 2
                self.command_text(scope)
                w.names.append(OUTPUT)
        elif nxt == "{":
            self.brace(w, scope, quoted)
        elif nxt == "[":
            self.i += 2
            self.strict(self, "]", scope, True)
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
        if re.compile(r":?[-+]|[#%/}]").match(self.t, self.i):
            self.region(w, "}", scope, quoted)
        else:                                                            # it is assigned (:=), evaluated ([..], :N) or expanded once more (@P)
            start = self.i
            self.strict(self, "}", scope, quoted)
            again = bool(re.search(r"@\w\}\Z", self.t[start:self.i]))
            self.line.runs, self.line.busy = self.line.runs or again, self.line.busy or again

    def strict(self, reader, close, scope, quoted):
        w = Word()
        reader.region(w, close, scope, quoted)
        self.evaluated_word(w, scope)

    def evaluated_word(self, w, scope):
        self.check(w.names, scope)
        self.literal(w, scope, "other")
        self.line.busy = self.line.busy or bool(NAME.search(w.text))     # a sum reads a name without a $, and runs the subscript in its value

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
        self.line.inside = True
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
        self.line.inside = True
        r.whole(Scope(scope))
        self.i = k + 1
        w.names.append(OUTPUT)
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
        chain, op, kept = Scope(scope), ";", set()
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
            scope.names |= kept                                          # A || exit: past it A has succeeded
            before, op = op, self.operator()
            if op != "&":
                if before == ";":
                    scope.names |= sure
                if before != "||":
                    chain.names |= sure | won
            self.blank()
            leaves = LEAVES.match(self.t, self.i) if op == "||" and before != "||" else None
            kept = set(chain.names) if leaves and (leaves.group(1) == "exit" or self.func) else set()
            if op in (";;", ";&", ";;&"):
                if ";;" not in until:
                    raise Lost()
                return ";;", chain
            if op == "&":
                op, self.line.parallel = ";", True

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
            single = False
            self.blank(True)
            self.command(scope)

    def command(self, scope):
        self.line.tick()
        self.line.commands += 1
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
            self.i, self.line.busy = named.end() if named else start + len(word), True
            name = named.group().rstrip("() \t") if named else ""
            if not named:
                self.blank()
                name = self.word(scope).text
                self.blank()
                self.i += 2 if self.at("()") else 0
            if name in SETTERS:
                raise Lost()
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
        self.evaluated_word(w, scope)
        m = ARITH_SET.match(text)
        return self.line.set({m.group(1)}) if m else set()

    def group(self, scope):
        inside = Scope(scope)
        self.run({"}"}, inside)
        return inside.names

    def choice(self, scope):
        first = always = None
        inside = Scope(scope)
        while True:
            _, chain = self.run({"then"}, inside)
            first = first if first is not None else set(inside.names)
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
        inside, jumps = Scope(scope), self.line.jumps
        self.line.loops += 1
        _, chain = self.run({"do"}, inside)
        jumps = self.line.jumps - jumps
        self.run({"done"}, Scope(inside if until else chain))
        self.line.loops -= 1
        return set() if jumps else inside.names

    def each(self, scope, picks=False):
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
            self.i, sure, names = m.end(), set(), self.line.set({m.group()})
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
                    self.literal(w, scope, "other")
                    if not picks and re.fullmatch(r"[\w./:@%+-]+", w.src):
                        sure = set(names)
        self.blank()
        if self.at(";"):
            self.i += 1
        self.blank(True)
        if self.ahead() != "do":
            raise Lost()
        self.i += 2
        self.line.loops += 1
        self.run({"done"}, Scope(scope, names))
        self.line.loops -= 1
        return sure

    def case(self, scope):
        self.blank()
        w = self.word(scope)
        self.keep(w.names, scope)
        self.literal(w, scope, "other")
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
            self.literal(pattern, scope, "other")
            word, _ = self.run({";;", "esac"}, Scope(scope))
            if word == "esac":
                return set()

    def condition(self, scope):
        words = []
        while True:
            self.blank(True)
            if self.i >= self.n:
                raise Lost()
            if self.ahead() == "]]":
                self.i += 2
                evaluates = any(re.fullmatch(r"-(?:eq|ne|l[te]|g[te]|v|R)", w.text) for w in words)
                for w in words:
                    (self.check if evaluates else self.keep)(w.names, scope)
                    self.literal(w, scope, "other")
                return set()
            if self.t[self.i] in "()<>|&;":
                self.i += 1
                continue
            words.append(self.word(scope))

    COMPOUND = {"{": group, "if": choice, "while": loop, "until": lambda self, scope: self.loop(scope, True), "for": each,
                "select": lambda self, scope: self.each(scope, True), "case": case, "[[": condition}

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
                    if "$" in w.src or "`" in w.src:
                        raise Lost()
                    fed.append([w.text, op == "<<-", bool(re.search(r"['\"\\]", w.src))])
                    continue
                self.check(w.names, scope)
                if op == "<<<":
                    fed.append(w)
                elif not (w.text == "/dev/null" or op in (">&", "<&") and w.text in ("0", "1", "2") or op == "<" and w.src.startswith("<(")):
                    safe = False
                    if op != "<" and not (op in (">&", "<&") and re.fullmatch(r"\d+-?|-", w.text)):
                        self.line.write()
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
            if "$" in w.text:
                self.literal(w, given, "other")
                self.line.pieces = self.line.pieces or m.group(1)
            self.line.set({m.group(1)})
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
        braces = any(w.brace for w in words)                             # {-f,g} is two words
        self.line.busy = self.line.busy or braces or not (plain and words[j].src == prog and harmless(prog, texts[j + 1:]))
        self.line.git = self.line.git or prog == "git"
        self.line.jumps += prog in ("break", "continue")
        if prog == "tee" and any(not t.startswith("-") and t != "/dev/null" for t in texts[j + 1:]):
            self.line.write()
        if prog in ("enable", "alias") or prog == "unset" and self.func:  # the builtins are others then, or an outer variable is back
            raise Lost()
        if prog == "eval" and plain:
            return self.evaluated(words[j + 1:], scope, safe)
        kind = "shell" if bases & SHELLS else "print" if prog in READS_TEXT else "other"
        git = prog == "git" and texts[j + 1:j + 2] in (["commit"], ["tag"], ["log"], ["show"], ["diff"])
        for n, w in enumerate(words[k:], k):
            message = git and texts[j + 1] in ("commit", "tag") and (texts[n - 1] in ("-m", "-am", "--message") or w.src.startswith("--message="))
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
        sets = self.line.set(self.setter(prog, words[j + 1:], texts[j + 1:])) if plain else set()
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
        self.unexpanded(names)
        inside = self.sub(text).whole(Scope(scope))
        return (inside.names if safe else set()), set()

    def setter(self, prog, words, texts):
        if prog in BUILTINS:
            options = [t for t in texts if t[:1] in ("-", "+")]
            if prog == "readonly" or any("r" in t for t in options):
                names = {m.group() for m in (NAME.match(w.src) for w in words) if m}
                self.line.set(names)
                self.line.frozen |= names
            if not all(re.fullmatch(r"--|[-+][aAglrtux]+" if prog != "export" else "--", t) for t in options) or prog == "local" and not self.func:
                return set()                                             # not every option is one: -n names another variable, -i reads the value as a sum
            return {m.group(1) for m in (ASSIGN.match(w.src) for w in words) if m and not m.group(2) and not m.group(3)}
        if prog in READERS:
            array = None
            k, valued, flags = 0, "adinNptu" if prog == "read" else "dnOsuCc", "ers" if prog == "read" else "t"
            while k < len(texts) and re.match(r"-.", texts[k]):
                at = next((n for n, c in enumerate(texts[k]) if n and c in valued), None)
                if texts[k] != "--" and texts[k][1:at].strip(flags):
                    return set()
                value = (texts[k][at + 1:] or "".join(texts[k + 1:k + 2])) if at else "0"
                if at and prog == "read" and texts[k][at] == "a":
                    array = value
                elif at and (texts[k][at] == "t" and prog == "read" or texts[k][at] not in "dip" and not value.isdigit()):
                    return set()                                         # -t may give up, no number is an error
                last, k = texts[k] == "--", k + (2 if at == len(texts[k]) - 1 else 1)
                if last:
                    break
            args = texts[k:] if array is None else [array]
            if not all(NAME.fullmatch(t) for t in args) or prog != "read" and len(args) > 1:
                return set()
            return set(args)
        if prog == "getopts" and len(texts) > 1 and NAME.fullmatch(texts[1]):
            return {texts[1]}
        if prog == "let" and texts and ARITH_SET.fullmatch(texts[0]):
            return {ARITH_SET.fullmatch(texts[0]).group(1)}
        if prog == "printf" and len(texts) > 2 and texts[0] == "-v" and NAME.fullmatch(texts[1]):
            return {texts[1]}
        return set()


def unseen(command, known, skip, programs, tick=lambda: None):
    """The name of a variable the command expands whose value cannot be told, or None. known(name): the caller has its value. skip(words): the index of the
    program past the wrappers. programs(text): guard.command_program."""
    line = Line(known, skip, programs, tick)
    unread = lambda: next((n for text in (command, command.replace("\\\n", "")) for n in MENTION.findall(text) if not known(n)), None)
    try:
        Reader(command, line).whole(Scope())
    except Unseen as e:
        return str(e).lstrip("!")
    except (Lost, RecursionError):
        return unread()
    return (line.pieces if line.runs else None) or line.hides()

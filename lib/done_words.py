#!/usr/bin/env python3
"""The command words of a DONE line, for lib/lib.sh done_check and lib/run_plan.py. done_words.py [--joined|--piped] LINE: exit 0 when a `;` or a
pipe loses a failure. At what the scanner cannot read (case, function, select, `((`, an array) it reports the words before that point and stops:
a line is let through, never refused."""
import re
import sys

OPS = ";&|<>"
KEEP = {"!", "{", "if", "then", "else", "elif", "do", "while", "until", "time"}
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*[+]?=")


def tokens(s):
    toks = []
    cur, has, i, n = "", False, 0, len(s)

    def flush():
        nonlocal cur, has
        if has:
            toks.append(("w", cur))
        cur, has = "", False

    while i < n:
        c = s[i]
        if c in " \t":
            flush()
            i += 1
        elif c == "#" and not has:
            break
        elif c == "\\":
            cur += s[i + 1:i + 2]
            has = True
            i += 2
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            cur += s[i + 1:j]
            has = True
            i = j + 1
        elif c == '"':
            j = i + 1
            while j < n and s[j] != '"':
                j += 2 if s[j] == "\\" else 1
            cur += s[i + 1:j]
            has = True
            i = j + 1
        elif c == "`":
            j = s.find("`", i + 1)
            j = n if j < 0 else j
            cur += s[i:j + 1]
            has = True
            i = j + 1
        elif s.startswith("$((", i) or s.startswith("${", i):
            e = "))" if s[i + 1] == "(" else "}"
            j = s.find(e, i)
            j = n if j < 0 else j + len(e)
            cur += s[i:j]
            has = True
            i = j
        elif c == "$" and s.startswith("(", i + 1):
            cur += "$"
            has = True
            flush()
            i += 1
        elif c in OPS:
            if has and cur.isdigit() and c in "<>":
                cur, has = "", False
            flush()
            j = i
            while j < n and s[j] in OPS:
                j += 1
            run = s[i:j]
            i = j
            toks.append(("redir",) if ("<" in run or ">" in run) else ("sep", run))
        elif c == "(" and (s.startswith("(", i + 1) or cur.endswith("=")):
            flush()
            toks.append(("stop",))
            break
        elif c == "(":
            flush()
            toks.append(("open",))
            i += 1
        elif c == ")":
            flush()
            toks.append(("close",))
            i += 1
        else:
            cur += c
            has = True
            i += 1
    flush()
    return toks


def command_words(s):
    toks = tokens(s)
    out, cmd, pend, defined, k = [], True, False, set(), 0
    while k < len(toks):
        t = toks[k]
        k += 1
        if t[0] == "redir":
            pend = True
        elif t[0] == "w":
            w = t[1]
            if pend:
                pend = False
            elif cmd and not ASSIGN.match(w) and w not in KEEP:
                if w in ("case", "function", "select"):
                    out.append(w)
                    break
                if w == "[[":
                    out.append(w)
                    while k < len(toks) and toks[k] != ("w", "]]"):
                        k += 1
                    cmd = False
                    continue
                if k + 1 < len(toks) and toks[k][0] == "open" and toks[k + 1][0] == "close":
                    defined.add(w)
                elif w and w not in defined:
                    out.append(w)
                cmd = False
        elif t[0] == "stop":
            out.append(":")
            break
        else:
            pend = False
            cmd = t[0] in ("sep", "open")
    return out


def joined(s):
    """False with a `set -e` in the line."""
    toks = tokens(s)
    words = [t[1] if t[0] == "w" else None for t in toks]
    if any(a == "set" and re.fullmatch(r"-[a-z]*e[a-z]*", b or "") for a, b in zip(words, words[1:])):
        return False
    inner = ("then", "do", "else", "elif", "fi", "done", "}", "esac")
    return any(t[0] == "sep" and t[1] in (";", "&") and nxt[0] in ("w", "open") and nxt[1:] not in [(w,) for w in inner]
               for t, nxt in zip(toks, toks[1:]))


def piped(s):
    toks = tokens(s)
    return ("w", "pipefail") not in toks and any(t[0] == "sep" and t[1] in ("|", "|&") for t in toks)


def main(argv):
    if len(argv) == 2 and argv[0] in ("--joined", "--piped"):
        return 0 if (joined if argv[0] == "--joined" else piped)(argv[1]) else 1
    if len(argv) != 1:
        print("usage: done_words.py [--joined|--piped] LINE", file=sys.stderr)
        return 2
    print("\n".join(command_words(argv[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

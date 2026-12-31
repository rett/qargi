#!/usr/bin/env python3
"""The notes of a GitHub release, made to fit the page. The release workflow runs it from its own checkout, for a tag whose tree may lack this file.

release_notes.py size FILE prints "CHARS LIMIT". release_notes.py fit IN OUT --version V [...] writes IN byte for byte ("whole LIMIT CHARS") or shortened
("shortened LIMIT CHARS ORIGINAL SHOWN HIDDEN TOTAL"), never cut inside an entry, "**Action" entries first; exit 2 with nothing written when the limit cannot hold the notice."""
import argparse
import os
import re
import sys
import urllib.parse

LIMIT = 125000   # characters (not bytes) GitHub.com takes for the body of a release

ITEM = re.compile(r"(?:[-*+]|\d{1,9}[.)])[ \t]")
HEAD = re.compile(r"(#{1,6})[ \t]")
FENCE = re.compile(r"[ \t]*(```|~~~)")
ACTION = re.compile(r"(?:[-*+]|\d{1,9}[.)])[ \t]+\*\*Action")


def read(path):
    with open(path, "rb") as f:
        data = f.read()
    return data, data.decode("utf-8", "surrogateescape")


def blocks(text):
    """[kind, level, lines]: head (a heading with the text before its first entry), entry, or text (before any heading)."""
    out, fence = [], None
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        if fence is None:
            h, i = HEAD.match(bare), ITEM.match(bare)
            if h:
                out.append(["head", len(h.group(1)), [line]])
            elif i:
                out.append(["entry", 0, [line]])
            elif out:
                out[-1][2].append(line)
            else:
                out.append(["text", 0, [line]])
            f = FENCE.match(bare)
            if f and not h:
                fence = f.group(1)
        else:
            out[-1][2].append(line)
            if bare.strip().startswith(fence):
                fence = None
    return out


def tidy(lines):
    lines = list(lines)
    while lines and not lines[-1].strip():
        lines.pop()
    s = "".join(lines)
    return s if s.endswith("\n") or not s else s + "\n"


def fit(text, version, tag, url, name, limit):
    """(notes, shown, hidden, total); ValueError when the limit cannot hold the notice."""
    bl = blocks(text)
    entries = [i for i, b in enumerate(bl) if b[0] == "entry"]
    total = len(entries)
    actions = [i for i in entries if ACTION.match(bl[i][2][0])]
    levels = [b[1] for b in bl if b[0] == "head"]
    hlevel = min(levels) if levels else 3
    where = "[%s at %s](%s/blob/%s/%s)" % (name, tag, url, tag, name) if url else "`%s` at the tag %s" % (name, tag)
    intro = ("This list is shortened: a release page on GitHub holds at most %d characters, and the changes of %s take %d. "
             "The full list is the section %s of %s.\n" % (limit, version, len(text), version, where))
    aheading = "#" * hlevel + " Action needed\n"

    def footer(hidden, hidden_actions):
        if hidden == 0:
            return "The rest of the section is not shown here: see %s.\n" % where
        among = ", %d of them asking the reader to act" % hidden_actions if hidden_actions else ""
        return "%d of %d entries are not shown here%s: see %s.\n" % (hidden, total, among, where)

    # the last line has the counts at their most digits, or none when every entry is shown: the room kept is that of the longer form
    widest = max(len(footer(10 ** len(str(total)) - 1, 10 ** len(str(len(actions))) - 1 if actions else 0)), len(footer(0, 0)))
    budget = limit - len(intro) - widest - 3 - (len(aheading) if actions else 0)
    if budget < 0:
        raise ValueError("a limit of %d characters cannot hold the notice of the shortened notes" % limit)
    shown_actions = []
    for i in actions:
        t = tidy(bl[i][2])
        if len(t) > budget:
            break
        shown_actions.append(t)
        budget -= len(t)
    if len(shown_actions) < len(actions):
        budget = -1   # the action entries come first: while one of them is not shown, no other entry is
    body, stack, shown_body = [], [], 0
    for i, b in enumerate(bl):
        if b[0] == "head":
            while stack and stack[-1][0] >= b[1]:
                stack.pop()
            stack.append([b[1], "".join(b[2]), False])
            continue
        if i in actions:
            continue
        cost = sum(len(s[1]) for s in stack if not s[2]) + len("".join(b[2]))
        if cost > budget:
            break
        for s in stack:
            if not s[2]:
                body.append(s[1])
                s[2] = True
        body.append("".join(b[2]))
        shown_body += b[0] == "entry"
        budget -= cost
    shown = len(shown_actions) + shown_body
    parts = [intro]
    if shown_actions:
        parts.append(aheading + "".join(shown_actions))
    if body:
        parts.append(tidy("".join(body).splitlines(keepends=True)))
    parts.append(footer(total - shown, len(actions) - len(shown_actions)))
    out = "\n".join(parts)
    if len(out) > limit:   # the accounting above keeps it under; never send more than the page holds
        raise AssertionError("shortened notes of %d characters over the limit %d" % (len(out), limit))
    return out, shown, total - shown, total


def base(raw):
    """https://SERVER[:PORT]/OWNER/REPO, or "": no user, password, query or fragment reaches the notes."""
    try:
        u = urllib.parse.urlsplit(raw)
        port = u.port
    except ValueError:
        return ""
    path = re.sub(r"\.git$", "", u.path.rstrip("/"))
    if u.scheme != "https" or not u.hostname or not re.fullmatch(r"(/[^\s/]+){2,}", path):
        return ""
    return "https://%s%s%s" % (u.hostname, ":%d" % port if port else "", path)


def main(argv):
    ap = argparse.ArgumentParser(prog="release_notes.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("size")
    s.add_argument("file")
    s.add_argument("--limit", type=int, default=LIMIT)
    f = sub.add_parser("fit")
    f.add_argument("inp")
    f.add_argument("out")
    f.add_argument("--version", required=True)
    f.add_argument("--tag")
    f.add_argument("--repo-url", default="")
    f.add_argument("--file", default="CHANGELOG.md")
    f.add_argument("--limit", type=int, default=LIMIT)
    a = ap.parse_args(argv)
    if a.cmd == "size":
        print("%d %d" % (len(read(a.file)[1]), a.limit))
        return 0
    data, text = read(a.inp)
    if len(text) <= a.limit:   # whatever the address: it is only read for the link of shortened notes
        with open(a.out, "wb") as w:
            w.write(data)
        print("whole %d %d" % (a.limit, len(text)))
        return 0
    url = base(a.repo_url) if a.repo_url else ""
    if a.repo_url and not url:
        print("release_notes.py: --repo-url is not https://SERVER/OWNER/REPO: the notes name the file and the tag instead of a link", file=sys.stderr)
    try:
        out, shown, hidden, total = fit(text, a.version, a.tag or a.version, url, a.file, a.limit)
    except ValueError as e:
        print("release_notes.py: %s" % e, file=sys.stderr)
        return 2
    tmp = a.out + ".part"
    with open(tmp, "wb") as w:
        w.write(out.encode("utf-8", "surrogateescape"))
    os.replace(tmp, a.out)
    print("shortened %d %d %d %d %d %d" % (a.limit, len(out), len(text), shown, hidden, total))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

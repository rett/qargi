#!/usr/bin/env python3
"""Refs a runtime or harness creates in the repository, declared by the lead: the project answer runs.owned_refs, a list of glob patterns.

owned_refs.py match ANSWERS_FILE REFNAME [--base BRANCH]...: exit 0 and the pattern, 1 no match (with --explicit "no" and 0), 3 unreadable answers, 64 usage.
owned_refs.py declared: yes or no for the answers on standard input. A pattern must never become a way round the ref check."""
import fnmatch, json, re, sys

CHARS = re.compile(r"[A-Za-z0-9._/*?-]+")
GLOBS = "*?"
MIN_LITERAL = 3
MAX_PATTERNS = 32
ALWAYS = ("develop", "master")
FLOW_PREFIXES = ("agent/", "feature/", "release/", "hotfix/")
# the names no pattern may reach
RESERVED = tuple("refs/heads/" + p for p in FLOW_PREFIXES) + ("refs/tags/",)
BRIDGE = "refs/heads/worktree-bridge-"


def reaches(pat, prefix):
    """Tested on the pattern itself, not on a sample name: refs/heads/rel*/0* reaches release/ too. The glob runs as an automaton over PREFIX; what is left of
    it can always be completed."""
    def close(states):
        out = set(states)
        for i in sorted(states):
            while i < len(pat) and pat[i] == "*":
                i += 1
                out.add(i)
        return out
    cur = close({0})
    for c in prefix:
        nxt = set()
        for i in cur:
            if i >= len(pat):
                continue
            if pat[i] == "*":
                nxt.add(i)
            elif pat[i] == "?" or pat[i] == c:
                nxt.add(i + 1)
        cur = close(nxt)
        if not cur:
            return False
    return True


def protected_refs(protected=()):
    names = list(ALWAYS) + [b for b in protected if isinstance(b, str) and b]
    return ["refs/heads/" + b for b in dict.fromkeys(names)]


def pattern_problem(pat, protected=()):
    """'' when it is fine."""
    if not isinstance(pat, str) or not pat:
        return "must be a non-empty string"
    if not CHARS.fullmatch(pat):
        return "may hold only letters, digits, . _ - / and the globs * and ?"
    if not pat.startswith("refs/") or ".." in pat or "//" in pat or pat.endswith(("/", ".", ".lock")):
        return "must be a full ref name such as refs/heads/foo-* (no .., //, or trailing / . .lock)"
    parts = pat.split("/")
    if len(parts) < 3 or any(c in parts[1] for c in GLOBS):
        return "must be refs/NAMESPACE/NAME... with a literal NAMESPACE (refs/heads/foo-*)"
    rest = "/".join(parts[2:])
    literal = re.split(r"[*?]", rest, maxsplit=1)[0]
    if len(literal) < MIN_LITERAL:
        return "must start (after refs/%s/) with a literal prefix of at least %d characters, not %r" % (parts[1], MIN_LITERAL, literal)
    for ns in RESERVED:
        if reaches(pat, ns):
            return "would match inside %s*, which a run's ref check is for (the git-flow branches and the tags)" % ns
    for ref in protected_refs(protected):
        if fnmatch.fnmatchcase(ref, pat):
            return "would match %s, which no run may touch" % ref
    return ""


def problems(value, protected=()):
    if not isinstance(value, list):
        return ["runs.owned_refs: a list of ref patterns such as [\"refs/heads/foo-*\"]"]
    out = []
    if len(value) > MAX_PATTERNS:
        out.append("runs.owned_refs: at most %d patterns" % MAX_PATTERNS)
    if len(set(x for x in value if isinstance(x, str))) != len([x for x in value if isinstance(x, str)]):
        out.append("runs.owned_refs: a pattern is listed twice")
    for i, pat in enumerate(value):
        why = pattern_problem(pat, protected)
        if why:
            out.append("runs.owned_refs[%d]: %s" % (i, why))
    return out


def match(patterns, name, protected=(), bases=()):
    """Never a protected ref, a git-flow branch, a tag, a bridge branch or the base of an open run, whatever the validation let through."""
    if not isinstance(patterns, list) or not isinstance(name, str) or not name.startswith("refs/"):
        return None
    if name.startswith(RESERVED) or name.startswith(BRIDGE):
        return None
    forbidden = set(protected_refs(protected))
    for b in bases:
        if isinstance(b, str) and b:
            forbidden.add(b if b.startswith("refs/") else "refs/heads/" + b)
    if name in forbidden:
        return None
    for pat in patterns[:MAX_PATTERNS]:
        if not pattern_problem(pat, protected) and fnmatch.fnmatchcase(name, pat):
            return pat
    return None


def answers(path):
    if path == "-":
        if sys.stdin is None:
            raise OSError("closed input")
        d = json.load(sys.stdin.buffer)
    else:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    if not isinstance(d, dict):
        raise ValueError("expected an answers object")
    # Prepare writes null for absent settings; unsafe patterns are left to match().
    for section, key in (("runs", "owned_refs"), ("repo", "long_lived")):
        obj = d.get(section)
        if obj is None:
            continue
        if not isinstance(obj, dict):
            raise ValueError("expected an object for " + section)
        value = obj.get(key)
        if value is not None and (not isinstance(value, list) or not all(isinstance(x, str) for x in value)):
            raise ValueError("expected a string list for " + section + "." + key)
    return from_answers(d)


def from_answers(d):
    """(runs.owned_refs, repo.long_lived)"""
    d = d if isinstance(d, dict) else {}
    runs = d.get("runs") if isinstance(d.get("runs"), dict) else {}
    repo = d.get("repo") if isinstance(d.get("repo"), dict) else {}
    ll = repo.get("long_lived")
    return runs.get("owned_refs"), (ll if isinstance(ll, list) else [])


def query(argv):
    if argv == ["declared"]:
        pats, _ = answers("-")
        print("yes" if pats else "no")
        return 0
    if len(argv) < 3 or argv[0] != "match":
        print("usage: owned_refs.py match ANSWERS_FILE REFNAME [--explicit] [--base BRANCH]...", file=sys.stderr)
        return 64
    bases, rest = [], argv[1:]
    while "--base" in rest:
        i = rest.index("--base")
        if i + 1 >= len(rest):
            return 64
        bases.append(rest[i + 1])
        rest = rest[:i] + rest[i + 2:]
    explicit = rest[2:] == ["--explicit"]
    if len(rest) != 2 and not explicit:
        return 64
    pats, ll = answers(rest[0])
    hit = match(pats, rest[1], ll, bases)
    if hit is None and not explicit:
        return 1
    print(hit if hit is not None else "no")
    return 0


def main(argv):
    try:
        return query(argv)
    except (OSError, ValueError, RecursionError):
        print("qargi: cannot read ownership answers", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

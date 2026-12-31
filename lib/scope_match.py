"""What a scope entry accepts, for the review of a member's paths and the run plan. An entry with `*`, `?` or `[` is a glob in which `*` and `?` match a `/` as well
(`lib/*.py` accepts `lib/sub/a.py`); any other accepts itself and everything beneath it. One leading `./` is dropped."""
import fnmatch
import functools

WILD = "*?["
MAX_WORK = 1 << 16      # positions of two entries can_meet compares; a pair with more is not decided, so it meets


def bare(entry):
    return entry[2:] if entry.startswith("./") else entry


def is_glob(entry):
    return any(c in entry for c in WILD)


def in_scope(path, scope):
    for entry in map(bare, scope):
        if is_glob(entry):
            if fnmatch.fnmatchcase(path, entry):
                return True
        elif path == entry.rstrip("/") or path.startswith(entry.rstrip("/") + "/"):
            return True
    return False


@functools.lru_cache(maxsize=4096)
def forms(entry):
    """Tuples of parts: a `*`, or a part that matches one character. A path is two patterns, itself and what lies beneath it."""
    entry = bare(entry)
    if not is_glob(entry):
        path = tuple(entry.rstrip("/"))
        return path, path + ("/", "*")
    parts, i = [], 0
    while i < len(entry):
        end = i + 1
        if entry[i] == "[":                 # as fnmatch reads a class: a `]` right after `[` or `[!` is in it, and a `[` nothing closes is a character
            k = i + 2 if entry[i + 1:i + 2] == "!" else i + 1
            close = entry.find("]", k + 1 if entry[k:k + 1] == "]" else k)
            end = close + 1 if close >= 0 else end
        part = entry[i:end]
        if part != "*" or parts[-1:] != ["*"]:
            parts.append(part)
        i = end
    return (tuple(parts),)


def plain(part):
    return len(part) == 1 and part not in "*?"


def share_character(a, b):
    """Two parts that are both `?` or a class are taken to share one."""
    if plain(a):
        return a == b or fnmatch.fnmatchcase(a, b)
    return not plain(b) or fnmatch.fnmatchcase(b, a)


def patterns_meet(a, b):
    """A search over (position in a, position in b)."""
    for x, y in zip(reversed(a), reversed(b)):      # two fixed ends that differ decide most pairs
        if not (plain(x) and plain(y)):
            break
        if x != y:
            return False
    if len(a) * len(b) > MAX_WORK:
        return True
    seen, todo = set(), [(0, 0)]
    while todo:
        at = todo.pop()
        if at in seen:
            continue
        seen.add(at)
        i, j = at
        if i == len(a) and j == len(b):
            return True
        x, y = a[i] if i < len(a) else None, b[j] if j < len(b) else None
        if x == "*" or y == "*":
            if x is not None:                       # a `*` of a ends here, or the `*` of b takes this part of a
                todo.append((i + 1, j))
            if y is not None:
                todo.append((i, j + 1))
        elif x is not None and y is not None and share_character(x, y):
            todo.append((i + 1, j + 1))
    return False


def can_meet(a, b):
    """False only when no text can match both; a pair that is not decided meets."""
    return any(patterns_meet(x, y) for x in forms(a) for y in forms(b))

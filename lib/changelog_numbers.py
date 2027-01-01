#!/usr/bin/env python3
"""Numbered changelog items: renumbers duplicated numbers and the "(item N)" references to them.

changelog_numbers.py renumber FILE AF [--check]     FILE is the changelog, AF the project's answers file; --check writes nothing
Exit 0: no duplicate (or renumbered); 1: --check found duplicates; 2: usage; 3: no such file, no unreleased heading, or not written (FILE is as it was)."""
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_layout as RL

ITEM_RE = re.compile(r"^(- )?(\d+)\. ")
REF_RE = re.compile(r"\(item (\d+)\)")


def write_whole(path, text):
    """Replaces the file whole (a symbolic link is followed), keeping owner, group, mode and extended attributes; on any failure the file is as it was and the error is raised."""
    real = os.path.realpath(path)
    os.close(os.open(real, os.O_WRONLY))
    st, xattrs = os.stat(real), RL.xattrs_of(real)
    fd, tmp = tempfile.mkstemp(prefix=".qargi-", suffix=".tmp", dir=os.path.dirname(real))   # a bounded name: the file's own may be 255 bytes long
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            RL.keep_metadata(f.fileno(), st, xattrs)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def section(text, template):
    """(heading, start, end) of the unreleased section, or None."""
    m = RL.find_unreleased(text, template)
    if not m:
        return None
    start = m.end()
    return m.group(0).strip(), start, start + RL.section_end(text[start:], RL.level(template))


def items(lines):
    at, pos = {}, 0
    for i, l in enumerate(lines):
        at[pos] = i
        pos += len(l) + 1
    out = []
    for line in RL.lines_outside_fences("\n".join(lines)):
        i = at[line.start()]
        m = ITEM_RE.match(lines[i])
        if m:
            out.append((i, int(m.group(2))))
    return out


def duplicates(its):
    seen = {}
    for i, n in its:
        seen.setdefault(n, []).append(i)
    return {n: ix for n, ix in seen.items() if len(ix) > 1}


def renumbered(lines, its):
    """(new lines, [(line index, old, new)], number of references rewritten). A reference follows the nearest item of its number at or before it, else after it."""
    start = its[0][1]
    new_of = {i: start + k for k, (i, _) in enumerate(its)}
    by_num = {}
    for i, n in its:
        by_num.setdefault(n, []).append(i)
    refs = [0]

    def target(n, at):
        ix = by_num.get(n)
        if not ix:
            return None
        before = [i for i in ix if i <= at]
        return before[-1] if before else ix[0]

    def fix_refs(s, at):
        def one(m):
            t = target(int(m.group(1)), at)
            if t is None or new_of[t] == int(m.group(1)):
                return m.group(0)
            refs[0] += 1
            return "(item %d)" % new_of[t]
        return REF_RE.sub(one, s)

    out, changed = [], []
    for i, l in enumerate(lines):
        m = ITEM_RE.match(l) if i in new_of else None
        if m:
            if new_of[i] != int(m.group(2)):
                changed.append((i, int(m.group(2)), new_of[i]))
            out.append("%s%d. %s" % (m.group(1) or "", new_of[i], fix_refs(l[m.end():], i)))
        else:
            out.append(fix_refs(l, i))
    return out, changed, refs[0]


def cmd_renumber(args):
    check = "--check" in args
    args = [a for a in args if a != "--check"]
    if len(args) != 2:
        print("usage: changelog_numbers.py renumber FILE AF [--check]", file=sys.stderr)
        return 2
    path, af = args
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print("qargi: %s: %s" % (path, e.strerror or e), file=sys.stderr)
        return 3
    unrel, _ = RL.templates(RL.load_release(af))
    sec = section(text, unrel)
    if not sec:
        print("qargi: %s has no '%s' section (release.changelog.unreleased) to number the items of" % (os.path.basename(path), unrel), file=sys.stderr)
        return 3
    head, a, b = sec
    lines = text[a:b].split("\n")
    its = items(lines)
    dups = duplicates(its)
    base = text[:a].count("\n")
    if not dups:
        print("no duplicate item numbers under '%s' (%d item(s))" % (head, len(its)))
        return 0
    if check:
        print("%s: duplicate item numbers under '%s':" % (os.path.basename(path), head))
        for n in sorted(dups):
            print("  %d: lines %s" % (n, ", ".join(str(base + i + 1) for i in dups[n])))
        print("Fix: qargi changelog renumber in the checkout that holds the file, commit it, and run the whole suite again.")
        return 1
    new, changed, nrefs = renumbered(lines, its)
    try:
        write_whole(path, text[:a] + "\n".join(new) + text[b:])
    except OSError as e:
        print("qargi: cannot write %s: %s; it is unchanged" % (path, e.strerror or e), file=sys.stderr)
        return 3
    print("renumbered %d item(s) under '%s' in %s, %d cross-reference(s) rewritten:" % (len(changed), head, os.path.basename(path), nrefs))
    for i, old, nw in changed:
        print("  line %d: item %d -> %d" % (base + i + 1, old, nw))
    print("%s is changed and not committed: review it, commit it, and run the whole suite again before a finish" % path)
    return 0


def main(argv):
    if argv and argv[0] == "renumber":
        return cmd_renumber(argv[1:])
    print("usage: changelog_numbers.py renumber FILE AF [--check]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

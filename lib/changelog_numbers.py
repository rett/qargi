#!/usr/bin/env python3
"""Numbered changelog items (the part of `qargi changelog` and of the feature verbs that reads and rewrites them).

A project opts in with the answer release.changelog.numbered: true. Under the unreleased heading of its changelog (the answer
release.changelog.unreleased, default "## [Unreleased]"; the section runs to the next heading of that level or above), an item is a line that
starts with a number, a dot and a space ("12. text") or with "- ", the number, a dot and a space ("- 12. text"); its continuation lines are the
lines up to the next item. Lines inside a fenced code block (read as the headings are: release_layout.lines_outside_fences) and indented lines
are not items. Two branches that each add "item 5" leave two items numbered 5 after they are merged: that is a duplicate.

Renumbering gives the items consecutive numbers in file order, starting at the number of the first item, and only when a number is duplicated. A
cross-reference "(item N)" inside the section follows the item it means: with a duplicated N, the nearest item numbered N at or before the line that
holds the reference (an item's own lines count), else the nearest after it. A reference to a number no item has is left as it is.

  changelog_numbers.py renumber FILE AF [--check]
      FILE is the changelog, AF the project's answers file. Without --check the duplicates are renumbered and FILE is rewritten. With --check
      nothing is written. Exit 0: no duplicate (or renumbered); 1: --check found duplicates (listed); 2: usage; 3: no such file, no unreleased heading,
      or the rewrite could not be written (FILE is then as it was).

The rewrite is whole (write_whole): a temporary file beside FILE with its owner, group, mode and extended attributes (its access ACL among them), flushed
and synced, then renamed over it; a FILE the caller may not write, or whose owner, group or extended attributes it cannot keep, is refused, and a failed
write leaves FILE as it was.
"""
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_layout as RL  # noqa: E402

ITEM_RE = re.compile(r"^(- )?(\d+)\. ")
REF_RE = re.compile(r"\(item (\d+)\)")


def write_whole(path, text):
    """Replace the file at path (a symbolic link is followed) with text as a write in place would, but whole: the file must be one the caller may
    write (it is opened for writing, not truncated); a temporary file in the same directory takes its owner, group, mode and extended attributes, the
    access ACL among them (RL.keep_metadata: one the caller may not give or that is not there after refuses the rewrite before anything is replaced),
    is written, flushed, synced and closed with each step checked, then renamed over it. On any failure the temporary file is removed, the file is as
    it was, and the error is raised."""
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
    """(heading, start, end): the unreleased heading line as written and the character range of the section below it, or None."""
    m = RL.find_unreleased(text, template)
    if not m:
        return None
    start = m.end()
    return m.group(0).strip(), start, start + RL.section_end(text[start:], RL.level(template))


def items(lines):
    """[(line index, number)] of the items in the lines of a section. Only the lines outside fenced code blocks count, read as the changelog's headings
    are read (RL.lines_outside_fences: a fence is closed only by the same character, at least as many, and one opened in a list item or block quote
    ends with it)."""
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
    """{number: [line indexes]} of the numbers more than one item has."""
    seen = {}
    for i, n in its:
        seen.setdefault(n, []).append(i)
    return {n: ix for n, ix in seen.items() if len(ix) > 1}


def renumbered(lines, its):
    """(new lines, [(line index, old, new)] of the items whose number changed, number of references rewritten)."""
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
    base = text[:a].count("\n")                    # the section's first line is line base + 1 of the file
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
